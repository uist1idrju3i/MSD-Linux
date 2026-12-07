#!/usr/bin/env python3
"""Verify ML-DSA-87/SHA-512 bundles in one isolated authenticated target guest."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[4]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            value.update(chunk)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    base, output = args.base.resolve(), args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    image = base / "images/sdcard.img"
    bundle = base / "images/msd-update.raucb"
    record = {"status": "running", "input_image_sha256": digest(image), "bundle_sha256": digest(bundle)}
    boot = module("pki_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    backend = module("pki_backend", Path(__file__).with_name("rauc-backend-qemu.py"))
    prior = module("pki_prior", Path(__file__).with_name("rauc-buildroot-qemu.py"))
    tree = output / "rootfs"
    shutil.copytree(base / "target", tree, symlinks=True)
    content = tree / "usr/share/rauc-pki-measure"
    content.mkdir()
    shutil.copyfile(bundle, content / "good.raucb")
    data = bytearray(bundle.read_bytes())
    data[-1] ^= 1
    (content / "bad.raucb").write_bytes(data)
    squashfs = output / "instrumented.squashfs"
    subprocess.run([str(base / "host/bin/mksquashfs"), str(tree), str(squashfs), "-noappend",
                            "-all-root", "-comp", "zstd", "-b", "131072", "-processors", "2",
                            "-no-progress", "-p", "dev/console c 0600 0 0 5 1"], check=True)
    disk = output / "disk.img"
    backend.prepare_disk(image, disk, squashfs)
    probe = prior.GuestProbe(1, disk)

    def inspect(session, _socket):
        probe.command(session, "rauc --version && cat /usr/lib/rauc/key-origin && test -s /usr/lib/rauc/ca.pem")
        probe.command(session, "date -u -s '2020-01-01 00:00:00' && test ! -e /data/rauc")
        command = ("rauc --conf=/usr/lib/rauc/system.conf "
                   "--confopt=system:data-directory=/run/rauc-pki-info info --output-format=json ")
        probe.command(session, command + "/usr/share/rauc-pki-measure/good.raucb")
        probe.command(session, command + "/usr/share/rauc-pki-measure/bad.raucb", expected=1)
        probe.command(session, "test ! -e /data/rauc && test -d /run/rauc-pki-info")

    environment = dict(prior.probe_environment(disk), OUTPUT_DIR=str(base))
    try:
        with tempfile.TemporaryDirectory(prefix="pki-qemu-") as temporary:
            status, elapsed = boot.supervise(output / "serial.log", Path(temporary) / "qmp.sock",
                                            [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)],
                                            1800, 5, environment, inspector=inspect)
        record.update(status="passed" if status == 0 else "failed", returncode=status, seconds=elapsed)
        return status
    finally:
        record.update(input_unchanged=digest(image) == record["input_image_sha256"], commands=probe.receipt["commands"])
        if record["status"] == "running":
            record["status"] = "failed"
        (output / "result.json").write_text(json.dumps(record, indent=2) + "\n")
        print(json.dumps({key: value for key, value in record.items() if key != "commands"}, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
