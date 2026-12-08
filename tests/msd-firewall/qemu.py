#!/usr/bin/env python3
"""Check the pre-network gate on disposable product SD images."""

import argparse
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
QEMU = ROOT / "board/cardputerzero/qemu"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def partitions(path):
    table = json.loads(subprocess.check_output(
        ["sfdisk", "--json", str(path)], text=True))["partitiontable"]
    if table["unit"] != "sectors":
        raise ValueError("unsupported partition units")
    sector = table.get("sectorsize", 512)
    return [(part["start"] * sector, part["size"] * sector)
            for part in table["partitions"]]


def prepare_fault(source, target, directory):
    if target.exists():
        raise FileExistsError(target)
    root = directory / "fault-root"
    packed = directory / "fault.squashfs"
    parts = partitions(source)
    subprocess.run(["unsquashfs", "-no-progress", "-o", str(parts[4][0]),
                    "-d", str(root), str(source)], check=True)
    (root / "etc/nftables.conf").write_text("deliberately invalid nft ruleset\n")
    subprocess.run(["mksquashfs", str(root), str(packed), "-noappend",
                    "-comp", "zstd", "-Xcompression-level", "15", "-no-progress",
                    "-processors", "2"], check=True)
    shutil.copyfile(source, target)
    with target.open("r+b") as disk:
        for offset, size in parts[4:6]:
            if packed.stat().st_size > size:
                raise ValueError("fault rootfs exceeds slot")
            disk.seek(offset)
            with packed.open("rb") as stream:
                shutil.copyfileobj(stream, disk)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--slot", choices=("A", "B"), default="A")
    parser.add_argument("--broken", action="store_true")
    parser.add_argument("--prepare-fault", type=Path)
    args = parser.parse_args()
    if args.prepare_fault is not None:
        prepare_fault(args.image, args.prepare_fault, args.output)
        return 0
    args.output.mkdir(parents=True, exist_ok=False)
    image = args.output / "disk.img"
    if args.broken:
        subprocess.run(["fakeroot", sys.executable, str(Path(__file__).resolve()),
                        "--image", str(args.image), "--output", str(args.output),
                        "--prepare-fault", str(image)], check=True)
    else:
        shutil.copyfile(args.image, image)
    size = image.stat().st_size
    with image.open("r+b") as stream:
        stream.truncate(1 << max(0, size - 1).bit_length())
    spec = spec_from_file_location("firewall_boot", QEMU / "boot-test.py")
    boot = module_from_spec(spec)
    spec.loader.exec_module(boot)
    environment = dict(os.environ, QEMU_COPY_IMAGE="0",
                       ROOT_DEVICE="/dev/mmcblk0p5" if args.slot == "A" else "/dev/mmcblk0p6")
    readonly = (
        "awk '$5 == \"/etc/nftables.conf\" && $6 ~ /(^|,)ro(,|$)/ { found=1 } "
        "END { exit !found }' /proc/self/mountinfo && "
        "test ! -e /usr/sbin/sshd && test ! -e /usr/sbin/dropbear && ")
    if args.broken:
        probe = (readonly +
                 "test -f /run/msd-firewall/blocked && test ! -e /run/msd-firewall/ready || exit 1; "
                 "rules=$(/usr/sbin/nft list ruleset) || exit 1; test -z \"$rules\" || exit 1; "
                 "if /usr/libexec/msd/msd-firewall check; then exit 1; fi; "
                 "/etc/init.d/S40network start || exit 1; "
                 "for path in /sys/class/net/*/flags; do read -r flags < \"$path\" || exit 1; "
                 "test \"$((flags & 1))\" -eq 0 || exit 1; done && "
                 "printf 'MSD_FIREWALL_BLOCKED_ALL_LINKS_DOWN\\n'")
    else:
        probe = (readonly +
                 "/usr/sbin/nft --version && /usr/sbin/nft -s list ruleset && "
                 "/usr/libexec/msd/msd-firewall check && "
                 "read -r flags < /sys/class/net/lo/flags && "
                 "test \"$((flags & 1))\" -eq 1 && "
                 "printf 'MSD_FIREWALL_ACTIVE_LOOPBACK_UP\\n'")
    commands = {"firewall-evidence": ("/bin/sh", "-c", probe)}
    def inspect(session, _socket):
        text = session.admin("firewall-evidence", timeout=60)
        marker = (b"MSD_FIREWALL_BLOCKED_ALL_LINKS_DOWN" if args.broken
                  else b"MSD_FIREWALL_ACTIVE_LOOPBACK_UP")
        if marker not in text:
            raise ValueError("missing firewall evidence")
        if not args.broken and (text.count(b"policy drop;") != 2 or
                                text.count(b"policy accept;") != 1):
            raise ValueError("missing drop/drop/accept policy")
    credentials = boot.serial_helpers().Credentials()
    manifest = dict(slot=args.slot, broken=args.broken,
                    input_sha256=digest(args.image), test_image_sha256=digest(image),
                    runner_sha256=digest(Path(__file__)), phases=[])
    for fresh in (True, False):
        phase = "fresh" if fresh else "restart"
        status, elapsed = boot.supervise(
            args.output / f"{phase}.log", args.output / "qmp.sock",
            [str(QEMU / "run-qemu.sh"), str(image)], 900, 5, environment,
            credentials=credentials, fresh=fresh, inspector=inspect,
            admin_commands=commands, preserve_evidence=True)
        manifest["phases"].append(dict(phase=phase, status=status, seconds=elapsed))
        (args.output / "result.json").write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"FIREWALL_QEMU slot={args.slot} broken={args.broken} "
              f"phase={phase} status={status} seconds={elapsed}", flush=True)
        if status:
            return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
