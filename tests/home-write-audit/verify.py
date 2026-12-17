#!/usr/bin/env python3
"""Tie the measured disk to the rootfs inventory and relevant local sources."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    table = json.loads(subprocess.check_output(
        ["sfdisk", "--json", str(args.build / "images/sdcard.img")]))["partitiontable"]
    if table["unit"] != "sectors":
        raise ValueError("unsupported partition units")
    offset = table["partitions"][4]["start"] * table.get("sectorsize", 512)
    checks, sources = {}, {}
    with tarfile.open(args.build / "images/rootfs.tar") as archive:
        for path in ("bin/busybox", "usr/bin/sudo", "usr/sbin/msd-auth",
                     "etc/passwd", "etc/sudoers", "etc/profile"):
            content = archive.extractfile("./" + path).read()
            disk = subprocess.check_output(["unsquashfs", "-cat", "-o", str(offset),
                str(args.build / "images/sdcard.img"), path], stderr=subprocess.DEVNULL)
            if content != disk:
                raise ValueError("disk/inventory mismatch: " + path)
            checks[path] = digest(disk)
    for path in (ROOT / "package/msd-data-unlock").glob("*.[ch]"):
        built = args.build / "build/msd-data-unlock-1" / path.name
        if path.read_bytes() != built.read_bytes():
            raise ValueError("auth source mismatch: " + path.name)
        sources[str(path.relative_to(ROOT))] = digest(path.read_bytes())
    configs = {}
    for name, pattern in (("buildroot", ".config"), ("busybox", "build/busybox-*/.config"),
                          ("sudo", "build/sudo-*/config.h"), ("sudo_paths", "build/sudo-*/pathnames.h"),
                          ("lvm", "build/lvm2-*/include/configure.h")):
        paths = list(args.build.glob(pattern))
        if len(paths) != 1:
            raise ValueError("ambiguous configuration: " + name)
        configs[name] = digest(paths[0].read_bytes())
    result = dict(disk_tar_match=checks, auth_sources=sources, config_sha256=configs)
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(f"T59_IMAGE_VERIFY=PASS files={len(checks)} auth_sources={len(sources)}")


if __name__ == "__main__":
    main()
