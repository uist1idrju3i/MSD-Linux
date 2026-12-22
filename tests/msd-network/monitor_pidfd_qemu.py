#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import qemu

HERE = Path(__file__).resolve().parent
ROOT = qemu.ROOT
BOOT = ROOT / "board/cardputerzero/qemu"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def make_rootfs(build, work, source):
    host = build / "host/bin"
    root = work / "root"
    subprocess.run([host / "unsquashfs", "-no-progress", "-processors", "2",
                    "-d", root, build / "images/rootfs.squashfs"], check=True)
    binary = root / "usr/libexec/msd/msd-firewall-monitor"
    subprocess.run([host / "aarch64-linux-gcc", "-Os", "-Wall", "-Wextra", "-Werror",
                    source, HERE / "monitor-qemu-fault.c", "-Wl,--wrap=recvmsg", "-o", binary],
                   check=True)
    squash = work / "fixture.squashfs"
    mksquashfs = host / "mksquashfs.orig"
    if not mksquashfs.exists():
        mksquashfs = host / "mksquashfs"
    subprocess.run([mksquashfs, root, squash, "-noappend", "-comp", "zstd", "-b", "131072",
                    "-no-progress", "-processors", "2"], check=True)
    return squash, binary


def make_disk(source, disk, squash, part):
    if squash.stat().st_size > part["size"] * 512:
        raise ValueError("fixture rootfs exceeds partition")
    subprocess.run(["cp", "--sparse=always", source, disk], check=True)
    with disk.open("r+b") as stream, squash.open("rb") as filesystem:
        size = disk.stat().st_size
        stream.truncate(1 << (size - 1).bit_length())
        stream.seek(part["start"] * 512)
        shutil.copyfileobj(filesystem, stream)


def assess(text, variant):
    locks = re.findall(rb"(?m)^PIDFD_SAMPLE ([1-6]) (begin|end) (\d+\.\d+) ((?:\d+ ){5})\r?$", text)
    expected = [(str(i).encode(), point) for i in range(1, 7) for point in (b"begin", b"end")]
    if [row[:2] for row in locks] != expected:
        raise ValueError("missing or out-of-order IDLE/control samples")
    rows = []
    for begin, end in zip(locks[::2], locks[1::2]):
        before = list(map(int, begin[3].split()))
        after = list(map(int, end[3].split()))
        elapsed = float(end[2]) - float(begin[2])
        switches, sd, p5, p6, p7 = [last - first for first, last in zip(before, after)]
        row = dict(trial=int(begin[0]), start=float(begin[2]), end=float(end[2]),
                   before=before, after=after, switches=switches, sectors=[sd, p5, p6, p7])
        if row["trial"] == 6:
            if sd <= 0 or p7 <= 0 or p5 or p6:
                raise ValueError("SD write-positive control failed")
        elif elapsed < 10 or any(row["sectors"]) or switches < 0:
            raise ValueError("invalid idle interval or unexpected write")
        elif (variant == "baseline" and switches < 100) or (variant == "pidfd" and switches > 10):
            raise ValueError("unexpected voluntary context-switch count")
        rows.append(row)
    faults = re.findall(rb"(?m)^PIDFD_FAULT (\w+) (\d+\.\d+) (\d+\.\d+) (PASS|FAIL)\r?$", text)
    if [(mode, status) for mode, _, _, status in faults] != [
        (b"child", b"PASS"), (b"loss", b"PASS"), (b"rules", b"PASS")
    ]:
        raise ValueError("fault controls incomplete")
    return rows, [(name.decode(), float(start), float(end)) for name, start, end, _ in faults]


def phase_environment(build, work, disk):
    return dict(os.environ, OUTPUT_DIR=str(build), ROOT_DEVICE="/dev/mmcblk0p5",
                QEMU_COPY_IMAGE="0", QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw",
                QEMU_EXTRA_APPEND="quiet", QEMU_EXTRA_ARGS=qemu.network_arguments(work, "wired"))


def main():
    parser = argparse.ArgumentParser(description="Measure firewall monitor idle behavior and fail-closed cleanup.")
    for name in ("build", "baseline", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    build, baseline, out = (p.resolve() for p in (args.build, args.baseline, args.out))
    out.mkdir()
    monitor = Path("package/msd-network/monitor.c")
    sd = build / "images/sdcard.img"
    module = qemu.module("pidfd_parts", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    part = module.partitions(sd)[5]
    boot = qemu.module("pidfd_boot", BOOT / "boot-test.py")
    creds = boot.serial_helpers().Credentials()

    def phase(work, disk, fresh=False, **kwargs):
        status, seconds = boot.supervise(work / "serial.log", work / "qmp.sock",
            [str(BOOT / "run-qemu.sh"), str(disk)], 1800, 10, phase_environment(build, work, disk),
            credentials=creds, fresh=fresh, login_mode="user", preserve_evidence=True, **kwargs)
        (work / "exit.json").write_text(json.dumps(dict(status=status, seconds=seconds)) + "\n")
        print(f"PIDFD_QEMU variant={work.name} status={status} seconds={seconds}", flush=True)
        if status:
            raise SystemExit(status)

    fixtures = {}
    inputs = {str(p): digest(p) for p in (sd, build / "images/Image", build / "images/rootfs.squashfs",
                                         HERE / "monitor-qemu-fault.c", HERE / "monitor-pidfd-guest.sh")}
    for variant, source in (("baseline", baseline / monitor), ("pidfd", ROOT / monitor)):
        work = out / variant
        work.mkdir()
        squash, binary = make_rootfs(build, work, source)
        fixtures[variant] = squash
        inputs.update({str(p): digest(p) for p in (source, squash, binary)})
    (out / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")

    seed = out / "seed"
    seed.mkdir()
    seed_disk = seed / "disk.img"
    make_disk(sd, seed_disk, fixtures["baseline"], part)
    phase(seed, seed_disk, fresh=True)
    for variant, squash in fixtures.items():
        work = out / variant
        disk = work / "disk.img"
        make_disk(seed_disk, disk, squash, part)

        def inspect(session, _socket):
            output = session.admin("pidfd", 460)
            (work / "samples.log").write_bytes(output)
            idle, faults = assess(output, variant)
            (work / "result.json").write_text(json.dumps(dict(samples=idle, faults=faults)) + "\n")
            print(f"PIDFD_RESULT {variant} idle={[row['switches'] for row in idle[:-1]]} "
                  f"control={idle[-1]['sectors']} faults={len(faults)}", flush=True)

        phase(work, disk, inspector=inspect, admin_commands={
            "pidfd": ("/bin/sh", "-ec", (HERE / "monitor-pidfd-guest.sh").read_text())})


if __name__ == "__main__":
    main()
