#!/usr/bin/env python3
"""Explicit publication and verified reuse of hash-keyed derived root filesystems."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys
import tempfile
import uuid

from supervisor import load_json, write_json
from parallel_resources import locked
import preflight
import seed
import smoke_profile


HERE = Path(__file__).resolve().parent
SCHEMA = "fs-compare-rootfs-cache/1"


def configuration_row(config):
    _, configs, variants = preflight.registry()
    variant = variants.get(config)
    base = configs[variant["base"] if variant else config]
    setup, mount = base["mkfs/setup commands"], base["mount options"]
    if variant:
        kind, value = variant["kind"], variant["value"]
        if kind in ("setup_replace", "mount_replace"):
            old, new = value.split("=>", 1)
            source = setup if kind == "setup_replace" else mount
            if not old or source.count(old) != 1:
                raise ValueError("variant replacement must match once")
            if kind == "setup_replace":
                setup = source.replace(old, new)
            else:
                mount = source.replace(old, new)
        elif kind == "mount_add":
            mount += "," + value
        elif kind == "mount_remove":
            options = mount.split(",")
            if options.count(value) != 1:
                raise ValueError("variant mount removal must match once")
            mount = ",".join(option for option in options if option != value)
        elif kind not in ("post_mount", "f2fs_sysfs", "queue", "sysctl"):
            raise ValueError("unknown variant")
        return "\t".join((config, setup, mount, variant["base"], kind, value))
    return "\t".join((config, setup, mount))


def digest(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("cache input must be a regular non-symlink file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inputs(rootfs, output, row, image):
    if not image or not (image.startswith("sha256:") or "@sha256:" in image):
        raise ValueError("immutable development image required")
    output = Path(output)
    files = [path for path in HERE.iterdir() if path.is_file() and not path.is_symlink()]
    files += [Path(rootfs), output / "fs-compare/replay-log",
              output / "fs-compare/fs-compare-workload",
              output / "host/bin/unsquashfs", output / "host/bin/mksquashfs"]
    return dict(schema=SCHEMA, image=image, row=row,
                files={str(path.resolve()): digest(path) for path in sorted(files)},
                pack_options=["-noappend", "-all-root", "-no-xattrs", "-no-progress",
                              "compression-and-block-size-from-input-rootfs"])


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def reuse_build(output, provenance=None):
    output = Path(output)
    return seed.provenance(provenance or output / "fs-compare/build-provenance.json", output)


def cached(directory, value):
    directory = Path(directory)
    name = key(value)
    artifact = directory / f"{name}.squashfs"
    record = load_json(directory / f"{name}.json")
    if record.get("inputs") != value or record.get("sha256") != digest(artifact):
        raise ValueError("derived rootfs cache mismatch")
    return artifact


def publish(directory, value, source):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink():
        raise ValueError("symlink cache refused")
    name = key(value)
    with locked(directory / name):
        if (directory / f"{name}.json").exists():
            return cached(directory, value)
        target = directory / f"{name}.squashfs"
        if target.exists() or target.is_symlink():
            raise ValueError("uncommitted cache artifact; no overwrite")
        expected = digest(source)
        temporary = directory / f".{uuid.uuid4().hex}"
        try:
            shutil.copyfile(source, temporary)
            if digest(temporary) != expected:
                raise ValueError("cache copy mismatch")
            with temporary.open("rb") as stream:
                os.fsync(stream.fileno())
            temporary.chmod(0o444)
            os.replace(temporary, target)
            write_json(directory / f"{name}.json", dict(inputs=value, sha256=expected))
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)
    return cached(directory, value)


def prepare(directory, rootfs, output, row, image, runner=subprocess.run):
    value = inputs(rootfs, output, row, image)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    name = key(value)
    with locked(directory / f"prepare-{name}"):
        if (directory / f"{name}.json").exists():
            return cached(directory, value)
        if (directory / f"{name}.squashfs").exists():
            raise ValueError("uncommitted cache artifact; no rebuild")
        output = Path(output)
        unpack = output / "host/bin/unsquashfs"
        pack = output / "host/bin/mksquashfs"
        with tempfile.TemporaryDirectory(dir=directory, prefix=".prepare-") as temporary:
            root = Path(temporary) / "root"
            result = runner([str(unpack), "-no-progress", "-no-xattrs", "-d", str(root), str(rootfs)],
                            capture_output=True, text=True)
            if result.returncode and "failed to change uid and gids" not in result.stdout + result.stderr:
                raise ValueError("rootfs cache extraction failed")
            for child in ("usr/libexec", "usr/share", "etc/init.d"):
                (root / child).mkdir(parents=True, exist_ok=True)
            files = {
                HERE / "S97zz-fs-compare": "etc/init.d/S97zz-fs-compare",
                HERE / "fs-compare-guest": "usr/libexec/fs-compare-guest",
                HERE / "fs-compare-probe": "usr/libexec/fs-compare-probe",
                HERE / "fs-compare-seed-probe": "usr/libexec/fs-compare-seed-probe",
                output / "fs-compare/replay-log": "usr/libexec/replay-log",
                output / "fs-compare/fs-compare-workload": "usr/libexec/fs-compare-workload",
                HERE / "fs-compare-configs.tsv": "usr/share/fs-compare-configs.tsv",
            }
            for source, target in files.items():
                shutil.copyfile(source, root / target)
                (root / target).chmod(0o644 if target.endswith(".tsv") else 0o755)
            (root / "etc/fs-compare-smoke.conf").write_text(smoke_profile.render("shell"))
            if row.split("\t")[0].startswith("P"):
                with (root / "usr/share/fs-compare-configs.tsv").open("a") as stream:
                    stream.write(row + "\n")
            info = runner([str(unpack), "-s", str(rootfs)], capture_output=True, text=True, check=True).stdout
            compression = re.search(r"(?m)^Compression\s+(\S+)", info)
            block = re.search(r"(?m)^Block size\s+([0-9]+)", info)
            if compression is None or block is None:
                raise ValueError("invalid squashfs packing metadata")
            artifact = Path(temporary) / "rootfs.squashfs"
            runner([str(pack), str(root), str(artifact), "-noappend", "-all-root", "-no-xattrs",
                    "-no-progress", "-comp", compression[1], "-b", block[1]],
                   capture_output=True, text=True, check=True)
            if inputs(rootfs, output, row, image) != value:
                raise ValueError("cache inputs changed during preparation")
            return publish(directory, value, artifact)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("get", "publish", "prepare", "reuse-build"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--provenance", type=Path)
    parser.add_argument("--rootfs", type=Path)
    parser.add_argument("--row")
    parser.add_argument("--config")
    parser.add_argument("--image")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--artifact", type=Path)
    args = parser.parse_args()
    if args.config is not None:
        if args.row is not None:
            parser.error("select config or row, not both")
        args.row = configuration_row(args.config)
    if args.action == "reuse-build":
        reuse_build(args.output_dir, args.provenance)
    else:
        if not all((args.rootfs, args.row, args.image, args.cache)):
            parser.error("rootfs, row, image and cache are required")
        value = inputs(args.rootfs, args.output_dir, args.row, args.image)
        if args.action == "prepare":
            artifact = prepare(args.cache, args.rootfs, args.output_dir, args.row, args.image)
        elif args.action == "publish":
            if args.artifact is None:
                parser.error("publish requires an existing derived artifact")
            artifact = publish(args.cache, value, args.artifact)
        else:
            artifact = cached(args.cache, value)
        print(artifact)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print(f"fs-compare-cache: {error}", file=sys.stderr)
        sys.exit(1)
