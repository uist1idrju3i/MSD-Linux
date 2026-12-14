#!/usr/bin/env python3
"""Test-only hostapd and two simulated radios; never installs into target/."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import urllib.request

import qemu

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
VERSION = "2.12"
SOURCE_HASH = "f43502561c28ba47ab77e18e1a973d07361c68cc8b14178e619bd5796b70eabd"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(command, **kwargs):
    return subprocess.run([str(arg) for arg in command], check=True, **kwargs)


def prepare(build, out):
    archive = out / f"hostapd-{VERSION}.tar.gz"
    with urllib.request.urlopen(f"https://w1.fi/releases/{archive.name}", timeout=60) as response:
        with archive.open("xb") as stream:
            shutil.copyfileobj(response, stream)
    if digest(archive) != SOURCE_HASH:
        raise ValueError("hostapd archive hash mismatch")
    with tarfile.open(archive) as source:
        source.extractall(out, filter="data")
    source = out / f"hostapd-{VERSION}" / "hostapd"
    shutil.copyfile(HERE / "hwsim-hostapd.config", source / ".config")
    staging = (build / "staging").resolve()
    cc = build / "host/bin/aarch64-linux-gcc"
    env = dict(os.environ, PKG_CONFIG_SYSROOT_DIR=str(staging),
               PKG_CONFIG_LIBDIR=str(staging / "usr/lib/pkgconfig"))
    start = time.monotonic()
    with (out / "build.log").open("x") as log:
        run(["make", "-C", source, "-j2", f"CC={cc}",
             f"PKG_CONFIG={build / 'host/bin/pkg-config'}"],
            env=env, stdout=log, stderr=subprocess.STDOUT)
        run([cc, "-Wall", "-Wextra", "-Werror", "-O2",
             "-I" + str(staging / "usr/include/libnl3"), HERE / "hwsim-fixture.c",
             "-lnl-genl-3", "-lnl-3", "-o", out / "helper"], stdout=log, stderr=subprocess.STDOUT)
    shutil.copyfile(source / "hostapd", out / "hostapd")
    image = out / "fixture.img"
    with image.open("xb") as stream:
        stream.truncate(64 * 1024 * 1024)
    run(["mformat", "-i", image, "::"])
    for name in ("hostapd", "helper"):
        run(["mcopy", "-i", image, out / name, "::" + name])
    return time.monotonic() - start


def guest_script(build, fixture):
    checked = {
        "/usr/sbin/wpa_supplicant": build / "target/usr/sbin/wpa_supplicant",
        "/usr/libexec/msd/msd-network-launch": build / "target/usr/libexec/msd/msd-network-launch",
        "/run/hwsim/hostapd": fixture / "hostapd",
        "/run/hwsim/helper": fixture / "helper",
    }
    check = "\n".join(f"printf '%s  %s\\n' '{digest(source)}' '{target}' | sha256sum -c -"
                      for target, source in checked.items())
    return (HERE / "hwsim-guest.sh").read_text().replace("# CHECK_INPUTS", check)


def check_guest(text):
    lines = text.splitlines()
    for case in ("wpa2", "sae", "nonpmf", "wrong"):
        prefix = f"HWSIM_CASE case={case} status=PASS seconds=".encode()
        if not any(line.startswith(prefix) and line[len(prefix):].isdigit() for line in lines):
            raise ValueError(f"missing successful hwsim case: {case}")
    if b"HWSIM_ALL_PASS=1" not in lines or b"HWSIM_GUEST_EXIT=0" not in lines:
        raise ValueError("hwsim acceptance did not complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--prepared", type=Path)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    if any(char.isspace() for char in str(out)):
        parser.error("QEMU fixture path must not contain whitespace")
    out.mkdir(parents=True, exist_ok=False)
    fixture = args.prepared.resolve() if args.prepared else out
    if args.prepared:
        previous = json.loads((fixture / "metadata.json").read_text())["sha256"]
        for path in (fixture / "fixture.img", fixture / "hostapd", fixture / "helper",
                     HERE / "hwsim-fixture.c", HERE / "hwsim-hostapd.config"):
            if previous[str(path.relative_to(ROOT))] != digest(path):
                raise ValueError(f"prepared fixture input changed: {path}")
    result = dict(hostapd_version=VERSION, source_sha256=SOURCE_HASH,
                  baseline=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    if not args.prepared:
        result["build_seconds"] = prepare(build, out)
    files = [fixture / "fixture.img", fixture / "hostapd", fixture / "helper",
             build / "images/sdcard.img", build / "images/Image",
             build / "target/usr/sbin/wpa_supplicant",
             build / "target/usr/libexec/msd/msd-network-launch",
             HERE / "hwsim-fixture.c", HERE / "hwsim-hostapd.config",
             HERE / "hwsim-guest.sh", Path(__file__)]
    result["sha256"] = {str(path.relative_to(ROOT)): digest(path) for path in files}
    for name in ("hwsim-fixture.c", "hwsim-hostapd.config", "hwsim-guest.sh", "hwsim_qemu.py"):
        shutil.copyfile(HERE / name, out / name)
    (out / "metadata.json").write_text(json.dumps(result, indent=2) + "\n")
    if args.prepare_only:
        print("HWSIM_FIXTURE_READY=1", flush=True)
        return
    disk = out / "disk.img"
    shutil.copyfile(build / "images/sdcard.img", disk)
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
    boot = qemu.module("hwsim_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p5", QEMU_EXTRA_APPEND="quiet",
               QEMU_EXTRA_ARGS=f"-drive file={fixture / 'fixture.img'},if=none,id=hwsim,format=raw,readonly=on "
                               "-device usb-storage,drive=hwsim")

    def inspect(session, _qmp):
        text = session.admin("hwsim", timeout=600)
        (out / "guest.log").write_bytes(text)
        check_guest(text)

    status, seconds = boot.supervise(
        out / "serial.log", out / "qmp.log",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)],
        1200, 10, env, credentials=boot.serial_helpers().Credentials(), fresh=True,
        inspector=inspect, login_mode="user", preserve_evidence=True,
        admin_commands={"hwsim": ("/bin/sh", "-c", guest_script(build, fixture))})
    result.update(status=status, seconds=seconds)
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"HWSIM_QEMU status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
