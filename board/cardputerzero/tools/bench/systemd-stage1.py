#!/usr/bin/env python3
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess


QEMU = Path(__file__).resolve().parents[2] / "qemu"

COMMON = r"""
set -eu
printf 'PID1=%s\n' "$(readlink /proc/1/exe)"
printf 'UPTIME='; cat /proc/uptime
printf 'RAM_MIB\n'; free -m
printf 'ROOT_AND_RUN_MOUNTS\n'
awk '$2=="/" || $2=="/run" || $2=="/var" {print}' /proc/mounts
/usr/sbin/msd-syncfs /data
snapshot() {
    for stat in /sys/class/block/mmcblk0/stat /sys/class/block/mmcblk0p*/stat; do
        printf '%s ' "$stat"
        awk '{print $5, $7, $12, $14, $16}' "$stat"
    done
}
before=$(snapshot)
sleep 30
after=$(snapshot)
printf 'SD_BEFORE\n%s\nSD_AFTER\n%s\n' "$before" "$after"
if [ "$before" = "$after" ]; then
    printf 'MSD_ZERO_IDLE_SD_WRITES=1\n'
else
    printf 'MSD_ZERO_IDLE_SD_WRITES=0\n'
fi
"""

SYSTEMD = r"""
export SYSTEMD_PAGER=cat SYSTEMD_COLORS=0
systemctl is-system-running --wait || :
systemctl --failed --no-legend --no-pager
if [ -z "$(systemctl --failed --no-legend --no-pager)" ]; then
    printf 'MSD_NO_FAILED_UNITS=1\n'
else
    printf 'MSD_NO_FAILED_UNITS=0\n'
fi
systemd-analyze time
systemctl show msd-ready.service -p ActiveEnterTimestampMonotonic
systemd-analyze --man=no --recursive-errors=no verify /usr/lib/systemd/system/msd-*.service /usr/lib/systemd/system/msd-boot.target
printf 'MSD_UNIT_VERIFY_OK=1\n'
systemd-analyze --no-pager security $(systemctl list-unit-files 'msd-*.service' --no-legend --no-pager | awk '{print $1}')
journalctl --disk-usage
systemd-analyze cat-config systemd/journald.conf | grep -E '^(Storage|RuntimeMaxUse)='
if test -d /run/log/journal && ! test -e /var/log/journal &&
        awk '$2=="/run" && $3=="tmpfs" {n++} END {exit n!=1}' /proc/mounts; then
    printf 'MSD_VOLATILE_JOURNAL=1\n'
else
    printf 'MSD_VOLATILE_JOURNAL=0\n'
fi
for setting in fs.protected_hardlinks fs.protected_symlinks fs.protected_fifos fs.protected_regular kernel.hardlockup_panic; do
    sysctl "$setting"
done
/usr/libexec/msd/msd-firewall check && printf 'MSD_FIREWALL_ACTIVE=1\n'
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--busybox", action="store_true")
    parser.add_argument("--timeout", default=1800, type=int)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("msd_boot_test", QEMU / "boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    probe = COMMON if args.busybox else COMMON + SYSTEMD
    credentials = boot.serial_helpers().Credentials()
    facts = {"rootfs_bytes": (build / "images/rootfs.squashfs").stat().st_size,
             "kernel_bytes": (build / "images/Image").stat().st_size, "runs": []}
    env = dict(os.environ, OUTPUT_DIR=str(build), ROOT_DEVICE="/dev/mmcblk0p5", QEMU_COPY_IMAGE="0")
    disk = out / "sdcard.img"
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", build / "images/sdcard.img", disk], check=True)
    length = disk.stat().st_size
    with disk.open("r+b") as stream:
        stream.truncate(1 << (length - 1).bit_length())
    for label, fresh in (("fresh", True), ("restart", False)):
        def inspect(session, _qmp):
            result = session.admin("systemd-stage1", timeout=120)
            (out / f"{label}-metrics.log").write_bytes(result)
            lines = set(result.splitlines())
            required = {b"MSD_ZERO_IDLE_SD_WRITES=1"}
            if not args.busybox:
                required.update({b"MSD_NO_FAILED_UNITS=1", b"MSD_VOLATILE_JOURNAL=1", b"MSD_UNIT_VERIFY_OK=1",
                                 b"MSD_FIREWALL_ACTIVE=1", b"fs.protected_hardlinks = 1",
                                 b"fs.protected_symlinks = 1", b"fs.protected_fifos = 2",
                                 b"fs.protected_regular = 2", b"kernel.hardlockup_panic = 1"})
                if lines.isdisjoint({b"PID1=/lib/systemd/systemd", b"PID1=/usr/lib/systemd/systemd"}):
                    raise ValueError("guest did not start systemd as PID 1")
            if not required <= lines:
                raise ValueError("guest measurement did not satisfy the Stage 1 checks")

        status, seconds = boot.supervise(
            out / f"{label}.log", out / "guest.qmp",
            [str(QEMU / "run-qemu.sh"), str(disk)], args.timeout, 10, env,
            credentials=credentials, fresh=fresh, login_mode="user",
            admin_commands={"systemd-stage1": ("/bin/sh", "-c", probe)}, inspector=inspect,
            preserve_evidence=True,
        )
        facts["runs"].append(dict(label=label, status=status, seconds_including_probe=seconds))
        (out / "result.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
        print(f"MSD_STAGE1 label={label} status={status} seconds_including_probe={seconds}", flush=True)
        if status:
            raise SystemExit(status)


if __name__ == "__main__":
    main()
