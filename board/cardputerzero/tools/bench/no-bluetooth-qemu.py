#!/usr/bin/env python3
"""Check Task 79 on disposable copies of a product SD image."""

import argparse
import os
from pathlib import Path
import re
import runpy
import subprocess


QEMU = Path(__file__).resolve().parents[2] / "qemu"
GUEST = r"""
set -eu
for serial in 7e201000 7e215040; do
    status="/sys/firmware/devicetree/base/soc/serial@$serial/bluetooth/status"
    test "$(tr -d '\000' < "$status")" = disabled
done
test ! -d /sys/class/bluetooth
if grep -Eq '^(bluetooth|hci_uart|btbcm) ' /proc/modules; then
    exit 1
fi
for compatible in /sys/bus/serial/devices/*/of_node/compatible; do
    if test -e "$compatible" && tr '\000' '\n' < "$compatible" | grep -q -- '-bt$'; then
        exit 1
    fi
done
echo BT_HCI_ABSENT

sample() {
    printf 'BT_SD_%s' "$1"
    for n in mmcblk0 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
        printf ' %s' "$(awk '{print $7}' "/sys/class/block/$n/stat")"
    done
    printf '\n'
}
sample BEFORE
sleep 60
sample IDLE
test ! -e /data/.t79-write-control
dd if=/dev/zero of=/data/.t79-write-control bs=1048576 count=1 conv=fsync
rm /data/.t79-write-control
sync
sample CONTROL
"""


def check_probe(text):
    if not re.search(rb"(?m)^BT_HCI_ABSENT\r?$", text):
        raise ValueError("Bluetooth absence marker missing")
    rows = re.findall(rb"(?m)^BT_SD_(BEFORE|IDLE|CONTROL)((?: \d+){4})\r?$", text)
    if [label for label, _ in rows] != [b"BEFORE", b"IDLE", b"CONTROL"]:
        raise ValueError("missing or out-of-order SD samples")
    before, idle, control = [list(map(int, row.split())) for _, row in rows]
    delta = [after - start for start, after in zip(idle, control)]
    if before != idle or delta[0] <= 0 or delta[1:3] != [0, 0] or delta[3] <= 0:
        raise ValueError("unexpected idle or positive-control writes")
    return delta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--slot", choices=("A", "B"), required=True)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir()
    disk = out / "sdcard.img"
    subprocess.run(["cp", "--sparse=always", build / "images/sdcard.img", disk], check=True)
    disk_size = disk.stat().st_size
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk_size - 1).bit_length())
    boot = runpy.run_path(str(QEMU / "boot-test.py"))
    credentials = boot["serial_helpers"]().Credentials()
    old_password = credentials.password
    modules = "usbnet,bcm2835-unicam,imx219"
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw", QEMU_DTB_BLUETOOTH="1",
               QEMU_EXTRA_APPEND=f"msd.module-test={modules}",
               ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"))

    def inspect(session, _socket):
        session.upload_fixture("/run/t79-bt-probe", GUEST.encode())
        text = session.admin("bt-probe", timeout=120)
        (out / "guest.log").write_bytes(text)
        print(f"slot={args.slot} idle=[0, 0, 0, 0] control={check_probe(text)}", flush=True)

    for phase in ("fresh", "recovery", "restart"):
        if phase == "recovery":
            credentials.password = credentials.replacement_password()
            credentials.replace_pin()
        restart = phase == "restart"
        status, seconds = boot["supervise"](
            out / f"{phase}.log", out / "qmp.sock", [str(QEMU / "run-qemu.sh"), str(disk)],
            900, 10, env, credentials=credentials, fresh=phase == "fresh", login_mode="user",
            recovery_unlock=phase == "recovery", rejected_password=old_password if restart else None,
            inspector=inspect if restart else None, preserve_evidence=True,
            admin_commands={"bt-probe": ("/bin/sh", "/run/t79-bt-probe")} if restart else None)
        print(f"slot={args.slot} phase={phase} status={status} seconds={seconds}", flush=True)
        if status:
            return status
        if not boot["check_boot_log"](out / f"{phase}.log", env["ROOT_DEVICE"], modules):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
