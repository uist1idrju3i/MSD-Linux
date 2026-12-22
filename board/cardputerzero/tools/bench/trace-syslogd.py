#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
QEMU = HERE.parent.parent / "qemu"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Trace product syslogd in fresh and recovery boots.")
    for name in ("build", "out", "work", "strace"):
        parser.add_argument("--" + name, type=lambda path: Path(path).resolve(), required=True)
    parser.add_argument("--slot", choices=("A", "B"), required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    source = args.build / "images/sdcard.img"
    guest = HERE / "trace-syslogd.sh"
    spec = importlib.util.spec_from_file_location("boot", QEMU / "boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    credentials = boot.serial_helpers().Credentials()
    with TemporaryDirectory(dir=args.work, prefix="syslogd-") as tmp:
        work = Path(tmp)
        fixture = work / "fixture.img"
        with fixture.open("xb") as stream:
            stream.truncate(16 << 20)
        subprocess.run(["mformat", "-i", fixture, "::"], check=True)
        subprocess.run(["mcopy", "-i", fixture, args.strace, "::strace"], check=True)
        disk = work / "disk.img"
        subprocess.run(["cp", "--sparse=always", source, disk], check=True)
        with disk.open("r+b") as stream:
            stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
        env = dict(os.environ, OUTPUT_DIR=str(args.build), QEMU_COPY_IMAGE="0",
                   ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"),
                   QEMU_EXTRA_APPEND="quiet",
                   QEMU_EXTRA_ARGS=f"-drive file={fixture},if=none,id=trace,format=raw,readonly=on "
                                   "-device usb-storage,drive=trace")
        inputs = {name: digest(path) for name, path in (
            ("sdcard", source), ("kernel", args.build / "images/Image"), ("guest", guest),
            ("runner", Path(__file__)), ("strace", args.strace))}
        (args.out / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
        old_password = credentials.password
        for phase in ("fresh", "recovery", "restart"):
            recovery = phase == "recovery"
            if recovery:
                credentials.password = credentials.replacement_password()
                credentials.replace_pin()

            def inspect(session, _qmp):
                evidence = session.admin("trace-syslogd", timeout=240)
                (args.out / f"{phase}.guest.log").write_bytes(evidence)
                if b"SYSLOG_TRACE_DONE=1\r\n" not in evidence:
                    raise ValueError("syslogd trace missing completion marker")

            status, seconds = boot.supervise(
                args.out / f"{phase}.log", work / "qmp.sock",
                [str(QEMU / "run-qemu.sh"), str(disk)], 1800, 10, env,
                credentials, fresh=phase == "fresh", recovery_unlock=recovery,
                rejected_password=old_password if phase == "restart" else None,
                inspector=inspect if phase != "restart" else None, login_mode="user",
                preserve_evidence=True,
                admin_commands={"trace-syslogd": ("/bin/sh", "-c", guest.read_text(),
                                                  "trace-syslogd", inputs["strace"], phase)})
            print(f"SYSLOG_QEMU slot={args.slot} phase={phase} status={status} seconds={seconds}",
                  flush=True)
            if status:
                return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
