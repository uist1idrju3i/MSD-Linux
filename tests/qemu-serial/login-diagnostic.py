#!/usr/bin/env python3
"""Repeat login against a frozen test-only image without changing the guest."""
import argparse
import ast
import concurrent.futures
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def worker(out, seed, build, fixture, number):
    out.mkdir(exist_ok=False)
    disk = out / "disk.img"
    subprocess.run(["cp", "--sparse=always", seed, disk], check=True)
    boot = module("diagnostic_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    serial = boot.serial_helpers()
    credentials = serial.Credentials()
    tree = ast.parse((ROOT / "tests/msd-network/hwsim_qemu.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and
                        target.value.id == "credentials" and target.attr in ("password", "pin") and
                        isinstance(node.value, ast.Constant)):
                    setattr(credentials, target.attr, ast.literal_eval(node.value))
    credentials.passwords = [credentials.password]
    credentials.pins = [credentials.pin]
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p5", QEMU_EXTRA_APPEND="quiet",
               QEMU_EXTRA_ARGS=("-device usb-hub,id=diagnostic-hub "
                   f"-drive file={fixture},if=none,id=hwsim,format=raw,readonly=on "
                   "-device usb-storage,drive=hwsim -netdev user,id=wired,restrict=on,ipv6=off"))
    result = {"run": number}

    def inspect(session, _qmp):
        result["login_completed"] = True
        text = session.admin("echo-bits", timeout=90)
        result["post_login_echo_off"] = b"ECHO_OFF=1" in text.splitlines()

    status, seconds = boot.supervise(out / "serial.log", out / "qmp.sock",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 900, 10, env,
        credentials=credentials, fresh=False, login_mode="user", inspector=inspect,
        preserve_evidence=True, admin_commands={"echo-bits": ("/bin/sh", "-c",
            "stty -a | tr ';' '\n' | grep -Eq '(^|[[:space:]])-echo([[:space:]]|$)' && printf 'ECHO_OFF=1\n'")})
    result.update(status=status, seconds=seconds)
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--worker", type=int)
    args = parser.parse_args()
    out, seed, build = args.out.resolve(), args.seed.resolve(), args.build.resolve()
    if args.worker is not None:
        worker(out, seed, build, args.fixture.resolve(), args.worker)
        return
    if args.count < 20 or not 1 <= args.jobs <= 8:
        parser.error("at least 20 logins and 1..8 workers required")
    out.mkdir(exist_ok=False)
    frozen = out / "frozen.img"
    subprocess.run(["cp", "--sparse=always", seed, frozen], check=True)
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    metadata = {"count": args.count, "jobs": args.jobs, "seed_sha256": digest(frozen),
                "kernel_sha256": digest(build / "images/Image"),
                "fixture_sha256": digest(args.fixture.resolve()),
                "serial_sha256": digest(ROOT / "board/cardputerzero/qemu/serial-session.py"),
                "runner_sha256": digest(Path(__file__))}
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    def run(number):
        path = out / f"run-{number:02d}"
        with (out / f"run-{number:02d}.log").open("xb") as log:
            completed = subprocess.run([sys.executable, __file__, "--out", str(path),
                "--seed", str(frozen), "--build", str(build), "--worker", str(number),
                "--fixture", str(args.fixture.resolve())],
                stdout=log, stderr=subprocess.STDOUT)
        print(f"LOGIN_RUN={number} worker_status={completed.returncode}", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(run, range(1, args.count + 1)))
    assert digest(frozen) == metadata["seed_sha256"]


if __name__ == "__main__":
    main()
