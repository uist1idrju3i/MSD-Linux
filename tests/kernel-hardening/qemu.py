#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[2]
PROBE = r'''
set -eu
uname -a
test ! -e /dev/mem
printf 'KERNEL_DEVMEM_ABSENT=1\n'
awk '$1 ~ /^\/dev\/mmcblk0p[123]$/ || $2 ~ /^\/(boot|efi)(\/|$)/ { found=1 }
     END { exit found }' /proc/mounts
printf 'KERNEL_BOOT_PARTITION_NOT_MOUNTED=1\n'
mkdir /run/hardening-debugfs
if mount -t debugfs debugfs /run/hardening-debugfs; then exit 1; fi
printf 'KERNEL_DEBUGFS_MOUNT_REFUSED=1\n'
test "$(cat /proc/sys/kernel/sysrq)" = 32
test "$(stat -c %a /proc/sysrq-trigger)" = 200
printf 'KERNEL_SYSRQ_MASK=32 ROOT_TRIGGER_MODE=200\n'
awk '$2=="/run" && $3=="tmpfs" { ram=1 }
     $2=="/sys/fs/pstore" && $3=="pstore" && $4 ~ /(^|,)ro(,|$)/ { pstore=1 }
     END { exit !ram || !pstore }' /proc/mounts
awk '/^slot=[AB] init=systemd pstore_entries=[0-9]+ kernel_tainted=[0-9]+ mem_avail_kb=[0-9]+ uptime_s=[0-9]+$/ {
        summary=$0
    } END {
        if (NR != 1 || summary == "") exit 1
        print "KERNEL_BOOT_HEALTH: " summary
    }' /run/msd-boot-health.log
cat /proc/mounts
for path in /tmp /dev/shm; do
    awk -v path="$path" '$2==path {n++; split($4,a,","); for(i in a) flags[a[i]]=1}
        END {exit n!=1 || !flags["noexec"] || !flags["nosuid"] || !flags["nodev"]}' /proc/mounts
    cp /run/hardening-probe "$path/hardening-probe"
    chmod 700 "$path/hardening-probe"
    /run/hardening-probe --deny-exec "$path/hardening-probe"
done
for path in /run /data; do
    awk -v path="$path" '$2==path {n++; split($4,a,","); for(i in a) flags[a[i]]=1}
        END {exit n!=1 || flags["noexec"]}' /proc/mounts
done
/run/hardening-probe --payload
/run/hardening-probe
/usr/libexec/msd/msd-firewall check
nft list ruleset
printf 'KERNEL_NFTABLES=1\n'
/usr/sbin/msd-syncfs /data
for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
    printf '%s ' "$part"
    awk '{print $5, $7}' /sys/class/block/$part/stat
done > /run/hardening-before
sleep 30
for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
    printf '%s ' "$part"
    awk '{print $5, $7}' /sys/class/block/$part/stat
done > /run/hardening-after
cat /run/hardening-before /run/hardening-after
cmp /run/hardening-before /run/hardening-after
printf 'KERNEL_ZERO_SD_WRITES=1\nKERNEL_HARDENING_OK=1\n'
'''


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--slot', choices=('A', 'B'), required=True)
    args = parser.parse_args()
    build = args.build.resolve()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    binary = args.out / 'hardening-probe'
    subprocess.run([str(build / 'host/bin/aarch64-linux-gcc'), '-Wall', '-Wextra', '-Werror',
                    '-O2', '-s', str(Path(__file__).with_name('probe.c')), '-o', str(binary)], check=True)
    image = args.out / 'disk.img'
    shutil.copyfile(build / 'images/sdcard.img', image)
    with image.open('r+b') as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    overlay = args.out / 'powerfail.dtbo'
    dtb = args.out / 'powerfail.dtb'
    subprocess.run([str(build / 'host/bin/dtc'), '-@', '-I', 'dts', '-O', 'dtb', '-o', str(overlay),
                    str(ROOT / 'board/cardputerzero/qemu/powerfail-qemu-overlay.dts')], check=True)
    subprocess.run([str(build / 'host/bin/fdtoverlay'), '-i', str(build / 'images/bcm2710-rpi-cm0.dtb'),
                    '-o', str(dtb), str(overlay)], check=True)
    boot = module('hardening_boot', ROOT / 'board/cardputerzero/qemu/boot-test.py')
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE='0', DTB_IMAGE=str(dtb),
               ROOT_DEVICE='/dev/mmcblk0p' + ('5' if args.slot == 'A' else '6'), QEMU_EXTRA_APPEND='loglevel=5')

    def inspect(session, _qmp):
        session.upload_fixture('/run/hardening-probe', binary.read_bytes())
        text = session.admin('kernel-hardening', timeout=120)
        if b'KERNEL_HARDENING_OK=1\r\n' not in text:
            raise ValueError('kernel hardening evidence missing')
        if not any(line.startswith(f'KERNEL_BOOT_HEALTH: slot={args.slot} init=systemd '.encode())
                   for line in text.splitlines()):
            raise ValueError('boot health summary missing or inconsistent with the booted slot')

    status, seconds = boot.supervise(
        args.out / 'fresh.log', args.out / 'fresh.qmp',
        [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
        1200, 10, env, fresh=True, inspector=inspect, gpio=True, login_mode='user',
        admin_commands={'kernel-hardening': ('/bin/sh', '-c', PROBE)}, preserve_evidence=True)
    serial = (args.out / 'fresh.log').read_bytes()
    remounted = b'sysrq: Emergency Remount R/O' in serial
    boot_warning = b'cannot resolve /boot for sync:' in serial
    if boot_warning:
        print('Unexpected /boot sync warning during power-fail handling', flush=True)
    if not remounted or boot_warning:
        status = 1
    result = dict(slot=args.slot, fresh=True, status=status, seconds=seconds,
                  powerfail_remount=remounted,
                  runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  kernel_sha256=hashlib.sha256((build / 'images/Image').read_bytes()).hexdigest(),
                  probe_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
    (args.out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(f'KERNEL_QEMU slot={args.slot} fresh=1 powerfail=1 status={status} seconds={seconds}', flush=True)
    raise SystemExit(status)


if __name__ == '__main__':
    main()
