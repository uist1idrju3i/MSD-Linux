"""Check stage-1 surfaces using independently collected files and manifests."""

import argparse
import csv
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile

from stage1_inventory import ROOT, adoption_errors, ci_inventory


def add(rows, name, kind, version=""):
    if not name or name in rows:
        raise ValueError(f"empty or duplicate inventory entry: {name}")
    rows[name] = (kind, version)


def dpkg_status(text):
    rows = {}
    for paragraph in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in paragraph.splitlines()
                      if not line.startswith((" ", "\t")) and ": " in line)
        if fields.get("Status") == "install ok installed":
            add(rows, fields["Package"], "apt", fields["Version"])
    return rows


def overlay_inventory(root):
    config = (root / "configs/msd_cardputerzero_defconfig").read_text()
    overlays = re.findall(r'^BR2_ROOTFS_OVERLAY="(.*)"$', config, re.MULTILINE)
    if len(overlays) != 1:
        raise ValueError("expected a single BR2_ROOTFS_OVERLAY setting")
    rows = {}
    for overlay in overlays[0].split():
        if not overlay.startswith("$(BR2_EXTERNAL_MSD_PATH)/"):
            raise ValueError(f"unsupported overlay path: {overlay}")
        relpath = overlay.split("/", 1)[1]
        tracked = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z", "--", relpath])
        for name in tracked.decode().rstrip("\0").split("\0"):
            add(rows, str(PurePosixPath(name).relative_to(relpath)), "overlay")
    return rows


STATIC_PATHS = (
    "usr/local/bin/*", "opt/qemu/*", "opt/zizmor/*",
)


def file_inventory(members, patterns=("*",)):
    rows = {}
    for member in members:
        name = PurePosixPath(member.name).as_posix()
        if member.isdir() or not any(fnmatchcase(name, pattern) for pattern in patterns):
            continue
        if member.issym() or member.islnk():
            kind, metadata = "link", member.linkname
        elif member.isfile():
            kind, metadata = "file", ""
        elif member.isdev() or member.isfifo():
            kind, metadata = (member.type.decode("ascii"),
                              f"{member.devmajor}:{member.devminor}")
        else:
            raise ValueError(f"unsupported tar member: {member.name}")
        add(rows, name, kind, metadata)
    return rows


def squashfs_inventory(path):
    listing = subprocess.check_output(
        ["unsquashfs", "-lln", "-no-progress", str(path)], text=True)
    rows = {}
    for line in listing.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(
            r"([dlbcps-])\S{9}\s+\d+/\d+\s+([\d, ]+)\s+"
            r"\d{4}-\d\d-\d\d \d\d:\d\d (squashfs-root(?:/.*)?)", line)
        if not match:
            raise ValueError(f"unrecognized SquashFS entry: {line}")
        kind, device, name = match.groups()
        if kind == "d":
            continue
        name = name.removeprefix("squashfs-root/")
        metadata = ""
        if kind == "l":
            name, metadata = name.split(" -> ", 1)
        elif kind in "bc":
            metadata = device.strip().replace(" ", "").replace(",", ":")
        add(rows, name, {"l": "link", "-": "file"}.get(kind, kind), metadata)
    return rows


def go_inventory(text):
    rows = {}
    first = text.splitlines()[0] if text else ""
    if not (runtime := re.search(r": (go\S+)$", first)):
        raise ValueError("missing Go runtime in actionlint binary")
    add(rows, "Go", "go-toolchain", runtime[1])
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) >= 4 and fields[1] in ("mod", "dep"):
            add(rows, fields[2], "go-module", fields[3])
    return rows


def runner_inventory(text):
    rows = {}
    section = subsection = ""
    installed = fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if fenced:
            continue
        if line.startswith("## "):
            installed = line == "## Installed Software"
        elif line.startswith("### "):
            section = line[4:]
            subsection = ""
        elif line.startswith("#### "):
            subsection = line[5:]
        elif installed and line.startswith("|") and subsection != "Environment variables":
            name, version, *_ = (value.strip() for value in line.strip("|").split("|"))
            if name not in ("Name", "Package Name", "Version") and not name.startswith("-"):
                if section == "Installed apt packages":
                    add(rows, f"apt/{name}", "runner-apt", version)
                elif section == "Java":
                    add(rows, f"Java/{version}", "runner-tool", name)
                else:
                    add(rows, f"{section}/{name}", "runner-tool", version)
        elif installed and line.startswith("- "):
            item = line[2:].replace("`", "")
            # Retain the complete upstream item, including multi-version lists.
            add(rows, "/".join(part for part in (section, subsection, item) if part), "runner-tool")
    return rows


def action_inventory(root, inputs):
    queue = [f"{name}@{version}" if version else name
             for name, (kind, version) in ci_inventory(root).items() if kind == "action"]
    seen = set()
    rows = {}
    while queue:
        ref = queue.pop()
        if ref in seen:
            continue
        seen.add(ref)
        if ref.startswith("./"):
            path = root / ref / "action.yml"
        else:
            if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref):
                raise ValueError(f"unsupported Action reference: {ref}")
            path = inputs / f"{ref.replace('/', '-')}.yml"
        text = path.read_text(encoding="utf-8")
        using = re.search(r"^  using:\s*['\"]?([\w-]+)", text, re.MULTILINE)
        if not using:
            raise ValueError(f"no Action runtime: {ref}")
        for child in re.findall(r"^[ \t]*(?:-[ \t]+)?uses:[ \t]+([^\n#]+)", text, re.MULTILINE):
            child = child.strip().strip("'\"")
            queue.append(child)
            add(rows, f"{ref} -> {child}", "action-reference")
        for hook, entry in re.findall(r"^  (main|pre|post|image):[ \t]+([^\n#]+)", text, re.MULTILINE):
            entry = entry.strip().strip("'\"")
            if not using[1].startswith("node"):
                raise ValueError(f"unsupported Action entrypoint: {ref}: {hook}")
            bundle = inputs / f"{ref.replace('/', '-')}:{hook}.js"
            digest = sha256(bundle.read_bytes()).hexdigest()
            add(rows, f"{ref}:{hook}", using[1], f"{entry} sha256:{digest}")
    return rows


ROOTFS_METADATA_RULES = {
    "etc/issue": "rootfs-os-identification",
    "etc/os-release": "rootfs-os-identification",
    "usr/lib/os-release": "rootfs-os-identification",
    "usr/lib/msd/version": "rootfs-update-version",
    "usr/lib/rauc/ca.pem": "rootfs-rauc-trust",
    "usr/lib/rauc/key-origin": "rootfs-rauc-trust",
}


def snapshot_errors(rows, snapshot, rules, path_rules=None):
    expected = {}
    duplicates = set()
    with snapshot.open(encoding="utf-8", newline="") as stream:
        for name, kind, version, rule in csv.reader(stream, delimiter="\t"):
            if name in expected:
                duplicates.add(name)
            expected[name] = (kind, version, rule)
    path_rules = path_rules or {}
    reserved_rules = set(path_rules.values())
    invalid = []
    for name in sorted(rows.keys() & expected.keys()):
        kind, version, rule = expected[name]
        if (rows[name] != (kind, version) or rule not in rules
                or ((name in path_rules or rule in reserved_rules) and path_rules.get(name) != rule)):
            invalid.append(name)
    return {
        "missing": sorted(rows.keys() - expected.keys()),
        "extra": sorted(expected.keys() - rows.keys()),
        "duplicate": sorted(duplicates),
        "invalid": invalid,
    }


def check(label, rows, errors):
    if not rows:
        raise ValueError(f"empty inventory: {label}")
    summary = " ".join(f"{key}={len(values)}" for key, values in errors.items())
    print(f"STAGE1_COMPONENT_COVERAGE {label} components={len(rows)} {summary}")
    for key, values in errors.items():
        if values:
            print(key, values[:20])
    return any(errors.values())


def inventories(inputs):
    yield "oci-final-arm64", dpkg_status((inputs / "final-arm64.dpkg").read_text())
    yield from {
        "rootfs-overlay": overlay_inventory(ROOT),
        "runner-amd64": runner_inventory((inputs / "runner-amd64.md").read_text()),
        "runner-arm64": runner_inventory((inputs / "runner-arm64.md").read_text()),
        "action-graph": action_inventory(ROOT, inputs),
    }.items()
    for stage in ("actionlint", "qemu"):
        for arch in ("amd64", "arm64"):
            yield f"oci-{stage}-{arch}", dpkg_status((inputs / f"{stage}-{arch}.dpkg").read_text())
    for arch in ("amd64", "arm64"):
        with tarfile.open(inputs / f"final-{arch}.tar", "r") as archive:
            yield f"oci-static-{arch}", file_inventory(archive, STATIC_PATHS)
        yield f"oci-actionlint-modules-{arch}", go_inventory(
            (inputs / f"final-{arch}.go").read_text())
    yield "rootfs-product", squashfs_inventory(inputs / "rootfs.squashfs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("--tables", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    tables = args.tables
    rules = {}
    failed = False
    for filename, prefix in (("stage1-apt.csv", ""), ("stage1-buildroot.csv", "buildroot:"),
                             ("stage1-surface-adoption.csv", "")):
        table = tables / filename
        with table.open(encoding="utf-8", newline="") as stream:
            selected = {row["component"]: (row["kind"], row["selected_version"])
                        for row in csv.DictReader(stream)}
        failed |= check(filename, selected, adoption_errors(selected, table))
        for name, (kind, version) in selected.items():
            add(rules, prefix + name, kind, version)
    for label, rows in inventories(args.inputs):
        path_rules = ROOTFS_METADATA_RULES if label == "rootfs-product" else None
        errors = snapshot_errors(rows, tables / "stage1-surfaces" / f"{label}.tsv", rules, path_rules)
        failed |= check(label, rows, errors)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
