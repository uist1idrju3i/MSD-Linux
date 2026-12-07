#!/usr/bin/env python3
"Collect immutable image inventories and compare Debian source maintenance entries."

import argparse
import csv
import json
from pathlib import Path
import re
import subprocess


COLLECT = r'''
import hashlib,json,pathlib,subprocess
rows=[]
data=subprocess.check_output(["dpkg-query","-W","-f=${binary:Package}\t${Version}\t${Architecture}\t${source:Package}\t${source:Version}\n"],text=True)
for line in data.splitlines():
    name,version,arch,source,source_version=line.split("\t")
    copyright=pathlib.Path("/usr/share/doc")/name.split(":")[0]/"copyright"
    rows.append(dict(name=name,version=version,architecture=arch,source=source,
                     source_version=source_version,copyright_sha256=hashlib.sha256(copyright.read_bytes()).hexdigest() if copyright.exists() else None))
print(json.dumps(rows))
'''

CHANGELOG = r'''
import gzip,pathlib,sys
directory=pathlib.Path("/usr/share/doc")/sys.argv[1].split(":")[0]
for name in ("changelog.Debian.gz","changelog.gz"):
    path=directory/name
    if path.exists():
        sys.stdout.write(gzip.decompress(path.read_bytes()).decode())
        break
else:
    raise SystemExit("missing Debian changelog: "+str(directory))
'''

FIELDS = ("name", "version", "architecture", "source", "source_version", "copyright_sha256")


def command(*args):
    return subprocess.check_output(args, text=True)


def collect(image, output):
    output.mkdir(parents=True, exist_ok=False)
    identity = json.loads(command("docker", "image", "inspect", image))[0]
    packages = json.loads(command("docker", "run", "--rm", "--entrypoint", "python3",
                                  identity["Id"], "-c", COLLECT))
    (output / "inventory.json").write_text(json.dumps({
        "image": image, "image_id": identity["Id"], "image_bytes": identity["Size"],
        "packages": packages,
    }, ensure_ascii=False, indent=2) + "\n")
    with (output / "inventory.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(packages)
    print(f"inventory: image={identity['Id']} packages={len(packages)}")


def compare(before, after, output, changelog_dir=None):
    output.mkdir(parents=True, exist_ok=False)
    old, new = (json.loads((path / "inventory.json").read_text()) for path in (before, after))
    old_packages = {row["name"]: row for row in old["packages"]}
    old_sources = {row["source"]: row["source_version"] for row in old["packages"]}
    new_names = {row["name"] for row in new["packages"]}
    changes = []
    sources = {}
    for row in new["packages"]:
        previous = old_packages.get(row["name"], {})
        if previous.get("version") == row["version"]:
            continue
        changes.append({
            "package": row["name"], "before": previous.get("version", "absent"),
            "after": row["version"], "source": row["source"],
            "copyright_before": previous.get("copyright_sha256"),
            "copyright_after": row["copyright_sha256"],
        })
        if old_sources.get(row["source"]) != row["source_version"]:
            sources.setdefault(row["source"], row)
    for name, row in old_packages.items():
        if name not in new_names:
            changes.append({"package": name, "before": row["version"], "after": "absent",
                            "source": row["source"], "copyright_before": row["copyright_sha256"],
                            "copyright_after": None})
    with (output / "changes.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "package", "before", "after", "source", "copyright_before", "copyright_after",
        ], lineterminator="\n")
        writer.writeheader()
        writer.writerows(changes)
    for source, row in sources.items():
        if changelog_dir is not None:
            text = (changelog_dir / (source + ".txt")).read_text()
        else:
            text = command("docker", "run", "--rm", "--entrypoint", "python3", new["image_id"],
                           "-c", CHANGELOG, row["name"])
        entries = re.split(r"(?m)(?=^\S+ \([^)]+\) )", text)
        selected = []
        previous = old_sources.get(source)
        for entry in entries:
            match = re.match(r"\S+ \(([^)]+)\) ", entry)
            if not match:
                continue
            if previous and subprocess.run(["dpkg", "--compare-versions", match[1], "gt",
                                            previous]).returncode != 0:
                continue
            selected.append(entry)
        if not selected:
            raise ValueError(f"no maintenance entries found for {source}")
        (output / (source + ".txt")).write_text("".join(selected))
        print(f"changelog: {source} {previous} -> {row['source_version']} entries={len(selected)}")
    print(f"comparison: changed_packages={len(changes)} changed_sources={len(sources)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)
    collector = subparsers.add_parser("collect")
    collector.add_argument("image")
    collector.add_argument("output", type=Path)
    comparator = subparsers.add_parser("compare")
    comparator.add_argument("before", type=Path)
    comparator.add_argument("after", type=Path)
    comparator.add_argument("output", type=Path)
    comparator.add_argument("--changelog-dir", type=Path)
    args = parser.parse_args()
    if args.mode == "collect":
        collect(args.image, args.output)
    else:
        compare(args.before, args.after, args.output, args.changelog_dir)


if __name__ == "__main__":
    main()
