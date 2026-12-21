#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
QEMU = ROOT / "board/cardputerzero/qemu"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--strace", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--work", type=Path, help="optional existing scratch directory for the writable SD copy")
    parser.add_argument("--slot", required=True, choices=["A", "B"])
    args = parser.parse_args()
    out = args.out.resolve()
    build = args.build.resolve()
    out.mkdir(parents=True)
    fixture = out / "fixture.img"
    with fixture.open("xb") as stream:
        stream.truncate(16 << 20)
    subprocess.run(["mformat", "-i", fixture, "::"], check=True)
    guest = HERE / "seccomp-survey-guest.sh"
    for path, name in ((guest, "survey.sh"), (args.strace, "strace")):
        subprocess.run(["mcopy", "-i", fixture, path, "::" + name], check=True)
    source = build / "images/sdcard.img"
    image = args.work.resolve() / f"survey-{args.slot}.img" if args.work else out / "disk.img"
    with image.open("xb"):
        pass
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", source, image], check=True)
    with image.open("r+b") as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    tracer_sha = digest(args.strace)
    inputs = {name: digest(path) for name, path in (
        ("sdcard", source), ("Image", build / "images/Image"), ("strace", args.strace),
        ("guest", guest), ("fixture", fixture), ("runner", Path(__file__)))}
    (out / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    spec = importlib.util.spec_from_file_location("survey_boot", QEMU / "boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"),
               QEMU_EXTRA_APPEND="quiet",
               QEMU_EXTRA_ARGS="-device usb-net,netdev=wired -device usb-hub "
                               f"-drive file={fixture},if=none,id=survey,format=raw,readonly=on "
                               "-device usb-storage,drive=survey "
                               "-netdev user,id=wired,restrict=off,ipv6=on")
    script = (
        "set -eu; umask 077; d=/run/seccomp-survey; mkdir \"$d\"; "
        "mount -t tmpfs -o mode=0700,size=32m,exec tmpfs \"$d\"; "
        "mkdir \"$d/input\"; modprobe usb_storage; "
        "for i in $(seq 1 30); do test ! -b /dev/sda || break; sleep 1; done; "
        "mount -t vfat -o ro /dev/sda \"$d/input\"; "
        "cp \"$d/input/strace\" \"$d/input/survey.sh\" \"$d\"; umount \"$d/input\"; chmod 700 \"$d/strace\"; "
        f"/bin/sh \"$d/survey.sh\" {tracer_sha} {int(time.time())}")

    def inspect(session, _qmp):
        text = session.admin("survey", timeout=500)
        (out / "guest.log").write_bytes(text)
        if b"\nSURVEY_DONE=1\r\n" not in text and b"\nSURVEY_DONE=1\n" not in text:
            raise ValueError("survey completion marker missing")

    status, seconds = boot.supervise(
        out / "serial.log", out / "survey.qmp",
        [str(QEMU / "run-qemu.sh"), str(image)], 1200, 10, env,
        credentials=boot.serial_helpers().Credentials(), fresh=True, inspector=inspect,
        login_mode="user", admin_commands={"survey": ("/bin/sh", "-c", script)},
        preserve_evidence=True)
    print(f"SURVEY_QEMU slot={args.slot} status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
