#!/usr/bin/env python3
"""Collect immutable build measurements and check RAUC's adopted Meson values."""

import argparse
import csv
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
TABLE = ROOT / "docs/research/component-options/rauc-options.csv"
IMAGES = ("Image", "rootfs.squashfs", "sdcard.img")


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def snapshot(build):
    info = json.loads((build / "images/buildroot-show-info.json").read_text())
    if not isinstance(info, dict) or not info:
        raise ValueError("empty package inventory")
    images = {}
    for name in IMAGES:
        path = build / "images" / name
        stat = path.stat()
        if stat.st_size <= 0:
            raise ValueError(f"empty image: {name}")
        images[name] = {"bytes": stat.st_size, "allocated_bytes": stat.st_blocks * 512,
                        "sha256": digest(path)}
    target = build / "target"
    if not target.is_dir():
        raise ValueError("missing target tree")
    files = [path for path in target.rglob("*") if path.is_file() and not path.is_symlink()]
    if not files:
        raise ValueError("empty target tree")
    return {"images": images, "target_regular_bytes": sum(path.stat().st_size for path in files),
            "target_regular_files": len(files), "packages": info,
            "kernel_release": (build / "build/linux-custom/include/config/kernel.release").read_text().strip()}


def adopted_options(host=False, table=TABLE):
    result = {}
    with table.open() as stream:
        for row in csv.DictReader(stream):
            if row["surface"] != "meson":
                continue
            name, value = row["option"], row["msd_value"]
            if name in result:
                raise ValueError(f"duplicate adoption: {name}")
            if "target=" in value:
                choices = dict(part.strip().split("=", 1) for part in value.split("/"))
                value = choices["host" if host else "target"]
            if name == "tests" and value == "製品false / 検証用別build":
                value = "false"
            if host and name in ("network", "streaming"):
                value = "false"
            values = {"true": True, "false": False, "enabled": "enabled", "disabled": "disabled",
                      "nobody": "nobody", "msd-fetch": "msd-fetch", "未設定": ""}
            if value not in values:
                raise ValueError(f"unrecognized adoption: {name}={value}")
            result[name] = values[value]
    if not result:
        raise ValueError("empty Meson adoption table")
    return result


def check_options(build):
    result = {}
    for scope, host in (("target", False), ("host", True)):
        prefix = "host-rauc" if host else "rauc"
        paths = list(build.glob(f"build/{prefix}-*/buildroot-build/meson-info/intro-buildoptions.json"))
        if len(paths) != 1:
            raise ValueError(f"expected one {scope} Meson result, found {len(paths)}")
        entries = json.loads(paths[0].read_text())
        if not isinstance(entries, list):
            raise ValueError(f"invalid {scope} Meson result")
        options = {}
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or "value" not in entry:
                raise ValueError(f"invalid {scope} Meson option")
            if entry.get("machine") == "build":
                continue
            name = entry["name"]
            if name in options:
                raise ValueError(f"duplicate {scope} Meson option: {name}")
            options[name] = entry["value"]
        expected = adopted_options(host)
        project_options = {entry["name"] for entry in entries
                           if entry.get("section") == "user" and entry.get("machine") != "build"}
        if project_options != set(expected):
            raise ValueError(f"{scope} project options differ from the adoption table")
        for name, value in expected.items():
            if (name not in options or type(options[name]) is not type(value)
                    or options[name] != value):
                raise ValueError(f"{scope} {name}: expected {value!r}, got {options.get(name)!r}")
        result[scope] = {"adopted": {name: options[name] for name in expected}, "all": options}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("snapshot", "options"))
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists")
    try:
        result = snapshot(args.build_dir) if args.mode == "snapshot" else check_options(args.build_dir)
        with args.output.open("x") as stream:
            json.dump(result, stream, indent=2, sort_keys=True)
            stream.write("\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"RAUC measurement failed: {error}\n")
    print(f"RAUC {args.mode}: saved {args.output}")


if __name__ == "__main__":
    main()
