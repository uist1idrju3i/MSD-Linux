#!/usr/bin/env python3
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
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

WAVE3C = r"""
systemd-analyze --man=no --recursive-errors=no verify /usr/lib/systemd/system/dev-zram0.swap
systemctl is-active --quiet dev-zram0.swap
awk '$1=="/dev/zram0" && $5==100 {active=1} END {exit !active}' /proc/swaps
printf 'MSD_ZRAM_SWAP_ACTIVE=1\n'
awk '$2=="/boot" {mounted=1} END {exit mounted}' /proc/mounts
printf 'MSD_BOOT_UNMOUNTED=1\n'
/usr/libexec/msd/msd-boot-info
"""

GUEST_POWEROFF = r"""
set -e
/usr/bin/systemd-run --on-active=3s --unit=msd-qemu-poweroff /usr/bin/systemctl poweroff
printf 'MSD_GUEST_POWEROFF_REQUESTED=1\n'
"""


def check_security(result):
    entries = re.findall(rb"^(msd-[\w-]+\.service)\s+[0-9]+\.[0-9]+\s+(\w+)", result, re.M)
    expected = {unit.name.encode() for unit in (Path(__file__).resolve().parents[2]
                / "rootfs-overlay-systemd/usr/lib/systemd/system").glob("msd-*.service")}
    if len(entries) != len(expected) or {name for name, _ in entries} != expected:
        raise ValueError("missing or duplicate security scores")
    if any(rating not in {b"MEDIUM", b"OK", b"SAFE", b"PERFECT"} for _, rating in entries):
        raise ValueError("MSD security score exceeds MEDIUM")


def powerfail_dtb(build, out):
    overlay, dtb = (out / name for name in ("powerfail.dtbo", "powerfail.dtb"))
    host = build / "host/bin"
    subprocess.run([host / "dtc", "-@", "-I", "dts", "-O", "dtb", "-o", overlay,
                    QEMU / "powerfail-qemu-overlay.dts"], check=True)
    subprocess.run([host / "fdtoverlay", "-i", build / "images/bcm2710-rpi-cm0.dtb",
                    "-o", dtb, overlay], check=True)
    return dtb


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--busybox", action="store_true")
    parser.add_argument("--wave3c", action="store_true")
    parser.add_argument("--timeout", default=1800, type=int)
    args = parser.parse_args()
    if args.busybox and args.wave3c:
        parser.error("--wave3c requires systemd")
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("msd_boot_test", QEMU / "boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    probe = COMMON if args.busybox else COMMON + SYSTEMD
    if args.wave3c:
        probe += WAVE3C
    credentials = boot.serial_helpers().Credentials()
    facts = {"rootfs_bytes": (build / "images/rootfs.squashfs").stat().st_size,
             "kernel_bytes": (build / "images/Image").stat().st_size, "runs": []}
    env = dict(os.environ, OUTPUT_DIR=str(build), ROOT_DEVICE="/dev/mmcblk0p5", QEMU_COPY_IMAGE="0")
    disk = out / "sdcard.img"
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", build / "images/sdcard.img", disk], check=True)
    length = disk.stat().st_size
    with disk.open("r+b") as stream:
        stream.truncate(1 << (length - 1).bit_length())
    runs = [("fresh", True, "A", False, False), ("restart", False, "A", False, args.wave3c)]
    if args.wave3c:
        runs.append(("slot-b-powerfail", False, "B", True, False))
    for label, fresh, slot, gpio, guest_poweroff in runs:
        run_env = dict(env, ROOT_DEVICE="/dev/mmcblk0p" + ("5" if slot == "A" else "6"))
        if guest_poweroff:
            run_env["QEMU_WATCHDOG"] = "1"
        if gpio:
            run_env["DTB_IMAGE"] = str(powerfail_dtb(build, out))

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
            if args.wave3c:
                check_security(result)
                if not {b"MSD_ZRAM_SWAP_ACTIVE=1", b"MSD_BOOT_UNMOUNTED=1",
                        f"slot={slot}".encode(), b"tryboot=0"} <= lines:
                    raise ValueError("unexpected swap, boot path or root slot")

        admin = {"systemd-stage1": ("/bin/sh", "-c", probe)}
        if guest_poweroff:
            admin["guest-poweroff"] = ("/bin/sh", "-c", GUEST_POWEROFF)
        status, seconds = boot.supervise(
            out / f"{label}.log", out / "guest.qmp",
            [str(QEMU / "run-qemu.sh"), str(disk)], args.timeout, 10, run_env,
            credentials=credentials, fresh=fresh, login_mode="user",
            admin_commands=admin, inspector=inspect, gpio=gpio, guest_poweroff=guest_poweroff,
            preserve_evidence=True,
        )
        serial = (out / f"{label}.log").read_bytes()
        if gpio and (b"cannot resolve /boot for sync:" in serial or
                     b"msd-powerfail: /data remounted read-only" not in serial):
            status = 1
        if guest_poweroff:
            request = re.search(rb"^MSD_GUEST_POWEROFF_REQUESTED=1\r?$", serial, re.M)
            if request is None or re.search(
                    rb"Failed (?:to )?(?:unmount|deactivat|stopp?|finaliz)|Job .* failed|Kernel panic",
                    serial[request.end():]):
                status = 1
        facts["runs"].append(dict(label=label, status=status, seconds_including_probe=seconds))
        (out / "result.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
        print(f"MSD_STAGE1 label={label} status={status} seconds_including_probe={seconds}", flush=True)
        if status:
            raise SystemExit(status)


if __name__ == "__main__":
    main()
