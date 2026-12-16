#!/usr/bin/env python3
"""Test-only boot snapshots around version-floor recovery and a same-disk restart."""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct

import hwsim_qemu as hwsim
import qemu


HERE = Path(__file__).resolve().parent
ROOT = hwsim.ROOT
SNAPSHOT = "/usr/libexec/msd/t73-snapshot"
SECTORS = "awk '{print $7}'"


def extract_rootfs(disk, partition, target):
    with disk.open("rb") as stream:
        stream.seek(partition["start"] * 512)
        header = stream.read(96)
        if len(header) != 96 or struct.unpack_from("<I", header)[0] != 0x73717368:
            raise ValueError("invalid SquashFS header")
        used = struct.unpack_from("<Q", header, 40)[0]
        size = (used + 4095) // 4096 * 4096
        if used < 96 or size > partition["size"] * 512:
            raise ValueError("invalid SquashFS size")
        stream.seek(partition["start"] * 512)
        data = stream.read(size)
        if len(data) != size:
            raise ValueError("truncated SquashFS")
    target.write_bytes(data)


def instrument(root):
    snapshot = root / SNAPSHOT.lstrip("/")
    shutil.copyfile(HERE / "boot-write-snapshot.sh", snapshot)
    snapshot.chmod(0o755)
    for name, phase in (("S00t73-counter", "early"), ("S03t73-counter", "data-mounted"),
                        ("S98t73-counter", "before-health"), ("S99zz-t73-counter", "after-health")):
        script = root / "etc/init.d" / name
        script.write_text(f"#!/bin/sh\n{SNAPSHOT} {phase} >> /run/t73.log\n")
        script.chmod(0o755)
    version = root / "usr/libexec/msd/rauc-version"
    text = version.read_text().replace("set -eu\n", "set -eux\n", 1)
    before = 'save_floor() {\n'
    after = 'save_floor() {\n\t' + SNAPSHOT + ' floor-before\n\tprintf "T73_WRITER pid=%s command=rauc-version\\n" "$$"\n'
    end = '\tfsync "$STATE_DIR" || die "cannot sync state directory"\n'
    sync = '\tmsd-syncfs /data || die "cannot sync data filesystem"\n'
    if sync in text:
        end += sync
    end += '}'
    if text.count(before) != 1 or text.count(end) != 1:
        raise ValueError("version-floor source drift")
    text = text.replace(before, after).replace(end,
        end[:-1] + '\t' + SNAPSHOT + ' floor-after\n}')
    version.write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "seed", "reference", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--boots", type=int, choices=(1, 2), default=2)
    parser.add_argument("--version-helper", type=Path)
    parser.add_argument("--trial", action="store_true")
    args = parser.parse_args()
    if args.trial and args.boots != 2:
        parser.error("--trial requires --boots 2")
    build, seed, reference, out = (path.resolve() for path in
                                   (args.build, args.seed, args.reference, args.out))
    qemu.require_local_patches(build)
    original = json.loads((reference / "metadata.json").read_text())
    if not json.loads((seed.parent / "result.json").read_text()).get("reusable_account"):
        raise ValueError("explicit reusable test account required")
    expected = original["sha256"]
    for path in (seed, build / "images/Image"):
        if hwsim.digest(path) != expected[str(path.relative_to(ROOT))]:
            raise ValueError("reference input changed: " + str(path))
    out.mkdir(parents=True, exist_ok=False)
    external = qemu.module("boot_write_image", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    parts = external.partitions(reference / "disk.img")
    squash = out / "original.squashfs"
    extract_rootfs(reference / "disk.img", parts[5], squash)
    if hwsim.digest(squash) != expected[str((build / "images/rootfs.squashfs").relative_to(ROOT))]:
        raise ValueError("reference rootfs changed")
    root = out / "root"
    hwsim.run([build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs", "-d", root, squash])
    if args.version_helper:
        shutil.copyfile(args.version_helper, root / "usr/libexec/msd/rauc-version")
    instrument(root)
    traced = out / "instrumented.squashfs"
    tool = build / "host/bin/mksquashfs.orig"
    if not tool.exists():
        tool = build / "host/bin/mksquashfs"
    hwsim.run([tool, root, traced, "-noappend", "-comp", "zstd", "-b", "131072",
               "-no-progress", "-processors", "2"])
    disk = out / "disk.img"
    hwsim.run(["cp", "--sparse=always", seed, disk])
    for number in (5, 6):
        if traced.stat().st_size > parts[number]["size"] * 512:
            raise ValueError("instrumented rootfs exceeds partition")
        with disk.open("r+b") as stream, traced.open("rb") as source:
            stream.seek(parts[number]["start"] * 512)
            shutil.copyfileobj(source, stream)
    metadata = dict(head=hwsim.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        reference=str(reference.relative_to(ROOT)), runs=[],
        sha256={str(path.relative_to(ROOT)): hwsim.digest(path) for path in
                (seed, build / "images/Image", squash, traced, Path(__file__).resolve(),
                 HERE / "boot-write-snapshot.sh")},
        changes=["S00/S03/S98/S99zz RAM snapshots", "rauc-version xtrace and save_floor snapshots"],
        stop="QMP quit after syncfs and idle; no guest shutdown")
    if args.version_helper:
        metadata["version_helper"] = dict(path=str(args.version_helper),
                                          sha256=hwsim.digest(args.version_helper))
    boot = qemu.module("boot_write_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    phases = ("stale-seed", "same-disk-restart")[:args.boots]
    if args.trial:
        phases += ("B-tryboot", "B-normal")
    for phase in phases:
        work = out / phase
        work.mkdir()
        environment = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
                           ROOT_DEVICE="/dev/mmcblk0p6" if phase.startswith("B-") else "/dev/mmcblk0p5",
                           QEMU_EXTRA_APPEND="quiet")
        if phase == "B-tryboot":
            dtb = work / "trial.dtb"
            shutil.copyfile(build / "images/bcm2710-rpi-cm0.dtb", dtb)
            hwsim.run([build / "host/bin/fdtput", "-p", "-c", dtb, "/chosen/bootloader"])
            hwsim.run([build / "host/bin/fdtput", "-t", "x", dtb,
                       "/chosen/bootloader", "tryboot", "1"])
            environment["DTB_IMAGE"] = str(dtb)
        credentials = boot.serial_helpers().Credentials()
        credentials.pin = b"Hwsim-only-PIN-2026"
        credentials.password = b"Hwsim-only-password-2026"
        credentials.pins = [credentials.pin]
        credentials.passwords = [credentials.password]
        fixture = ""
        if args.trial and phase == "same-disk-restart":
            fixture = """printf 'T73_TRIAL_SETUP=begin\\n'
printf 'format=1\\ntrying=B\\nbad=\\n' > /data/rauc/bootstate
printf 'format=1\\nversion=1\\n' > /data/rauc/min-version
/usr/sbin/msd-syncfs /data
printf 'T73_TRIAL_SETUP=done\\n'
"""
        command = f"""set -eu
cat /run/t73.log
test ! -f /run/msd-rauc/health.log || cat /run/msd-rauc/health.log
mount | grep ' on /data '
{SNAPSHOT} login
for tick in $(seq 1 40); do
    printf 'T73_TICK uptime=%s sectors=%s commits=%s\n' "$(cut -d ' ' -f1 /proc/uptime)" "$({SECTORS} /sys/class/block/mmcblk0/stat)" "$(sed -n 's/^commits //p' /sys/fs/btrfs/*/commit_stats)"
    sleep 1
done
{SNAPSHOT} idle
/usr/sbin/msd-syncfs /data
{SNAPSHOT} synced
{fixture}
printf 'T73_DONE=1\n'
"""

        def inspect(session, _qmp):
            text = session.admin("boot-write", timeout=120)
            (work / "guest.log").write_bytes(text)
            if b"T73_DONE=1" not in text.splitlines():
                raise ValueError("boot write collection incomplete")

        status, seconds = boot.supervise(work / "serial.log", work / "qmp.log",
            [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 400, 10,
            environment,
            credentials=credentials, fresh=False, inspector=inspect, login_mode="user",
            preserve_evidence=True, admin_commands={"boot-write": ("/bin/sh", "-c", command)})
        metadata["runs"].append(dict(phase=phase, status=status, seconds=seconds))
        (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        print(f"T73_QEMU phase={phase} status={status} seconds={seconds}", flush=True)
        if status:
            raise SystemExit(status)


if __name__ == "__main__":
    main()
