"""Compare current Buildroot and OCI inventories with the earlier snapshots."""

import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import sys

from collect import read_json


FIELDS = ("domain", "component", "kind", "selected_version", "source",
          "source_archives", "dependencies", "legacy_version", "delta")
ADOPTION_FIELDS = ("component", "kind", "selected_version", "alternatives",
                   "build_options", "runtime_settings", "decision_reason", "evidence")
ROOT = Path(__file__).resolve().parents[3]


def buildroot_inventory(path):
    records = read_json(path)
    if not isinstance(records, dict) or not records:
        raise ValueError(f"empty or invalid show-info input: {path}")
    rows = {}
    for name, record in records.items():
        kind = record["type"]
        if kind not in ("host", "target", "rootfs"):
            raise ValueError(f"unexpected show-info type: {name}: {kind}")
        if record.get("virtual"):
            kind += "-virtual"
        directory = record.get("package_dir", "")
        if directory.startswith("/work/"):
            source = directory.removeprefix("/work/")
        elif directory:
            source = f"vendor/buildroot/{directory}"
        else:
            source = "vendor/buildroot/fs"
        dependencies = set(record["dependencies"])
        if missing := dependencies - records.keys():
            raise ValueError(f"unknown dependencies for {name}: {', '.join(sorted(missing))}")
        archives = {entry["source"] for entry in record.get("downloads", [])}
        rows[name] = (kind, record.get("version", ""), source, ";".join(sorted(archives)),
                      ";".join(sorted(dependencies)))
    return rows


def apt_inventory(path):
    rows = {}
    with path.open(encoding="utf-8") as stream:
        for name, version in csv.reader(stream, delimiter="\t"):
            if name in rows or not name or not version:
                raise ValueError(f"duplicate or incomplete APT record: {name}")
            rows[name] = ("apt", version, "docker/msd-dev.Dockerfile", "", "")
    if not rows:
        raise ValueError(f"empty APT input: {path}")
    return rows


def prior_inventory(path, component_column, version_column):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = {}
        for row in csv.DictReader(stream):
            name = row[component_column].split(":", 1)[0]
            if name in rows or not name:
                raise ValueError(f"duplicate or incomplete legacy record: {name}")
            rows[name] = row[version_column]
    if not rows:
        raise ValueError(f"empty legacy inventory: {path}")
    return rows


def ci_inventory(root):
    rows = {}
    manifests = sorted((root / ".github/workflows").glob("*.y*ml"))
    for path in manifests + sorted((root / ".github/actions").glob("*/action.y*ml")):
        for field, value in re.findall(
                r"^\s*(?:-\s+)?(uses|runs-on|runner):[ \t]*([^\n#]+)",
                path.read_text(encoding="utf-8"), re.MULTILINE):
            value = value.strip().strip("\"'")
            if field == "uses":
                name, _, version = value.partition("@")
                record = ("action", version)
                if rows.setdefault(name, record) != record:
                    raise ValueError(f"multiple CI revisions for {name}")
            elif value.startswith("ubuntu-"):
                rows[value] = ("runner", value)
            elif value != "${{ matrix.runner }}":
                raise ValueError(f"unsupported runner expression: {value}")
    if not rows:
        raise ValueError("no CI references found")
    pins = {
        "actionlint": ("docker/msd-dev.Dockerfile", "ARG ACTIONLINT_VERSION="),
        "QEMU": ("docker/msd-dev.Dockerfile", "ARG QEMU_VERSION="),
        "ShellCheck": ("docker/msd-dev.Dockerfile", "ARG SHELLCHECK_VERSION="),
        "zizmor": (".github/zizmor-requirements.txt", "zizmor=="),
        "hadolint": (".github/workflows/lint.yml", "HADOLINT_VERSION: "),
        "Trivy": (".github/workflows/dev-image-scan.yml", "TRIVY_VERSION: "),
        "kernel-hardening-checker": (".github/workflows/build.yml", "KHC_COMMIT: "),
    }
    for name, (path, prefix) in pins.items():
        versions = re.findall(r"^[ \t]*" + re.escape(prefix) + r"(\S+)",
                              (root / path).read_text(encoding="utf-8"), re.MULTILINE)
        versions = {value.strip('"') for value in versions}
        if len(versions) != 1:
            raise ValueError(f"missing or inconsistent CI pin: {name}")
        rows[name] = ("tool", versions.pop())
    return rows


def compare(domain, selected, old):
    for name in sorted(selected.keys() | old.keys()):
        kind, version, source, archives, dependencies = selected.get(name, ("", "", "", "", ""))
        previous = old.get(name, "")
        if name not in selected:
            delta = "removed"
        elif kind == "rootfs" or kind.endswith("-virtual"):
            delta = "structural"
        elif name not in old:
            delta = "added"
        elif version != previous:
            delta = "version-changed"
        elif version in ("", "custom"):
            delta = "version-not-comparable"
        else:
            delta = "same-version"
        yield (domain, name, kind, version, source, archives, dependencies, previous, delta)


def adoption_errors(selected, path):
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != ADOPTION_FIELDS:
            raise ValueError(f"unexpected adoption columns: {path}")
        rows = list(reader)
    counts = Counter(row["component"] or "" for row in rows)
    invalid = set()
    required = set(ADOPTION_FIELDS) - {"selected_version"}
    for row in rows:
        name = row["component"] or ""
        if None in row or None in row.values() or any(not row[field].strip() for field in required):
            invalid.add(name)
        if name in selected and (row["kind"], row["selected_version"]) != selected[name][:2]:
            invalid.add(name)
    return {
        "missing": sorted(selected.keys() - counts.keys()),
        "extra": sorted(counts.keys() - selected.keys()),
        "duplicate": sorted(name for name, count in counts.items() if count > 1),
        "invalid": sorted(invalid),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--development", type=Path, required=True)
    parser.add_argument("--apt", type=Path, required=True)
    parser.add_argument("--legacy-buildroot", type=Path)
    parser.add_argument("--legacy-apt", type=Path)
    parser.add_argument("--check", type=Path, metavar="TABLE_DIRECTORY")
    args = parser.parse_args()
    product = buildroot_inventory(args.product)
    development = buildroot_inventory(args.development)
    apt = apt_inventory(args.apt)
    if args.check:
        status = 0
        for label, selected, table in (
                ("product", product, "stage1-buildroot.csv"),
                ("development", development, "stage1-buildroot.csv"),
                ("oci-final-amd64", apt, "stage1-apt.csv"),
                ("ci-entrypoints", ci_inventory(ROOT), "stage1-ci.csv")):
            errors = adoption_errors(selected, args.check / table)
            summary = " ".join(f"{key}={len(names)}" for key, names in errors.items())
            print(f"STAGE1_COMPONENT_COVERAGE {label} components={len(selected)} {summary}")
            for key, names in errors.items():
                if names:
                    print(key, names)
                    status = 1
        return status
    if not args.legacy_buildroot or not args.legacy_apt:
        parser.error("provide --check or both legacy inventories")
    old_buildroot = prior_inventory(args.legacy_buildroot, "component", "show_info_version")
    old_apt = prior_inventory(args.legacy_apt, "package", "version")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(FIELDS)
    for domain, current, old in (
            ("product", product, old_buildroot),
            ("development", development, old_buildroot),
            ("oci-final-amd64", apt, old_apt)):
        writer.writerows(compare(domain, current, old))


if __name__ == "__main__":
    raise SystemExit(main())
