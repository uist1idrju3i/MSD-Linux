#!/usr/bin/env python3
"""Inventory shipped commands, not host packages or disabled source features."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile

PATTERN = re.compile(
    rb"HOME|XDG_[A-Z_]+|HISTFILE|RANDFILE|\.ash_history|\.lesshst|\.python_history|"
    rb"\.lvm_history|\.dbus-keyrings|nohup\.out|sudo_as_admin_successful")


def inventory(path):
    entries, hits = [], {}
    with tarfile.open(path) as archive:
        for member in archive:
            if not member.name.startswith(("./bin/", "./sbin/", "./usr/bin/",
                                           "./usr/sbin/", "./usr/libexec/")):
                continue
            entries.append(dict(path=member.name, mode=oct(member.mode),
                                type="link" if member.issym() else "file" if member.isfile() else "other",
                                target=member.linkname))
            if member.isfile() and member.mode & 0o111:
                data = archive.extractfile(member).read()
                if not data.startswith(b"\x7fELF"):
                    continue
                found = sorted({s.decode()[:240] for s in re.findall(rb"[\x20-\x7e]{4,}", data)
                                if PATTERN.search(s)})
                if found:
                    hits[member.name] = found
    return dict(rootfs_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                entries=entries, string_candidates=hits)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    result = inventory(args.rootfs)
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(f"T59_INVENTORY entries={len(result['entries'])} candidates={len(result['string_candidates'])}")


if __name__ == "__main__":
    main()
