#!/usr/bin/env python3
"""Test-only early hwsim AP, real /data save/reboot, and post-operation counters."""
import argparse
import json
import os
from pathlib import Path
import shutil

import hwsim_qemu as hwsim
import qemu

ROOT = hwsim.ROOT
HERE = Path(__file__).resolve().parent


def early(mode):
    return f'''#!/bin/sh
set -eu
mkdir -p /run/hwsim /run/hwsim-input /run/hwsim-control
chmod 0711 /run/hwsim-control
mount -t tmpfs -o mode=0700,size=32m,exec tmpfs /run/hwsim
modprobe usb_storage
i=0
while ! test -b /dev/sda; do i=$((i+1)); test "$i" -lt 30; sleep 1; done
mount -t vfat -o ro /dev/sda /run/hwsim-input
cp /run/hwsim-input/hostapd /run/hwsim-input/helper /run/hwsim-input/busybox /run/hwsim-input/store-interact /run/hwsim/
chmod 700 /run/hwsim/*
umount /run/hwsim-input
modprobe mac80211_hwsim radios=2
mkdir -p /run/hwsim/ap
/run/hwsim/helper config {mode}
/run/hwsim/helper ap /run/hwsim/hostapd /run/hwsim/ap.conf dhcp > /run/hwsim/ap.log 2>&1 &
i=0
while ! grep -q AP-ENABLED /run/hwsim/ap.log; do i=$((i+1)); test "$i" -lt 30; sleep 1; done
/usr/sbin/msd-syncfs /data
awk '{{print $7}}' /sys/class/block/mmcblk0/stat > /run/hwsim/calibration-before
dd if=/dev/zero of=/data/.persist-calibration bs=4096 count=1 conv=fsync
/usr/sbin/msd-syncfs /data
awk '{{print $7}}' /sys/class/block/mmcblk0/stat > /run/hwsim/calibration-after
test "$(cat /run/hwsim/calibration-after)" -gt "$(cat /run/hwsim/calibration-before)"
rm /data/.persist-calibration
/usr/sbin/msd-syncfs /data
for file in /sys/class/block/mmcblk0*/stat; do printf '%s ' "$file"; awk '{{print $7}}' "$file"; done > /run/hwsim/boot-before
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build, fixture, seed, out = (p.resolve() for p in (args.build, args.prepared, args.seed, args.out))
    qemu.require_local_patches(build)
    if not json.loads((seed.parent / "result.json").read_text()).get("reusable_account"):
        raise ValueError("explicit test-only reusable seed required")
    out.mkdir(exist_ok=False, parents=True)
    previous = json.loads((fixture / "metadata.json").read_text())["sha256"]
    for name in ("fixture.img", "hostapd", "helper", "busybox"):
        path = fixture / name
        if previous[str(path.relative_to(ROOT))] != hwsim.digest(path):
            raise ValueError("prepared fixture changed")
    run = hwsim.run
    interact = out / "store-interact"
    run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror", "-O2",
         HERE / "store-interact.c", "-lutil", "-o", interact])
    runtime = out / "fixture.img"
    shutil.copyfile(fixture / "fixture.img", runtime)
    run(["mcopy", "-i", runtime, interact, "::store-interact"])
    disk = out / "disk.img"
    run(["cp", "--sparse=always", seed, disk])
    external = qemu.module("persist_image", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    parts = external.partitions(disk)
    root = out / "root"
    run([build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs", "-d", root,
         build / "images/rootfs.squashfs"])
    (root / "etc/init.d/S46persist-counter").write_text(
        "#!/bin/sh\nfor file in /sys/class/block/mmcblk0*/stat; do "
        "printf '%s ' \"$file\"; awk '{print $7}' \"$file\"; done > /run/hwsim/boot-after\n")
    (root / "etc/init.d/S46persist-counter").chmod(0o755)
    metadata = dict(seed_sha256=hwsim.digest(seed), baseline=hwsim.digest(build / "images/rootfs.squashfs"),
                    wifi_sha256=hwsim.digest(build / "target/usr/sbin/msd-wifi"),
                    test_only_rootfs_changes=["S44persist-ap", "S46persist-counter"], runs=[])
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    boot = qemu.module("persist_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    for mode in ("wpa2", "sae"):
        init = root / "etc/init.d/S44persist-ap"
        init.write_text(early(mode)); init.chmod(0o755)
        squash = out / (mode + ".squashfs")
        mksquashfs = build / "host/bin/mksquashfs.orig"
        if not mksquashfs.exists():
            mksquashfs = build / "host/bin/mksquashfs"
        run([mksquashfs, root, squash, "-noappend", "-comp", "zstd", "-b", "131072",
             "-no-progress", "-processors", "2"])
        for number in (5, 6):
            if squash.stat().st_size > parts[number]["size"] * 512:
                raise ValueError("test rootfs exceeds partition")
            with disk.open("r+b") as target, squash.open("rb") as source:
                target.seek(parts[number]["start"] * 512)
                shutil.copyfileobj(source, target)
        for phase in ("save", "restore"):
            work = out / (mode + "-" + phase)
            work.mkdir()
            credentials = boot.serial_helpers().Credentials()
            credentials.pin = b"Hwsim-only-PIN-2026"
            credentials.password = b"Hwsim-only-password-2026"
            credentials.pins = [credentials.pin]
            credentials.passwords = [credentials.password]
            env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0", ROOT_DEVICE="/dev/mmcblk0p5",
                       QEMU_EXTRA_APPEND="quiet", QEMU_EXTRA_ARGS=f"-drive file={runtime},if=none,id=hwsim,format=raw,readonly=on -device usb-storage,drive=hwsim")
            script = (HERE / "persist-guest.sh").read_text()

            def inspect(session, _qmp):
                text = session.admin("persist", timeout=300)
                (work / "guest.log").write_bytes(text)
                marker = b"PERSIST_SAVED=PASS" if phase == "save" else b"PERSIST_RESTORED=PASS"
                if marker not in text:
                    raise ValueError("persistence acceptance marker missing")
                if phase == "restore":
                    text = session.admin("delete", timeout=300)
                    (work / "delete.log").write_bytes(text)
                    if b"PERSIST_DELETED=PASS" not in text:
                        raise ValueError("deletion acceptance marker missing")

            status, seconds = boot.supervise(work / "serial.log", work / "qmp.log",
                [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 700, 10, env,
                credentials=credentials, fresh=False, inspector=inspect, login_mode="user", preserve_evidence=True,
                admin_commands={"persist": ("/bin/sh", "-c", script, "persist", phase, mode),
                                "delete": ("/bin/sh", "-c", script, "persist", "delete", mode)})
            metadata["runs"].append(dict(mode=mode, phase=phase, status=status, seconds=seconds))
            (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
            print(f"PERSIST_QEMU mode={mode} phase={phase} status={status} seconds={seconds}", flush=True)
            if status:
                raise SystemExit(status)


if __name__ == "__main__":
    main()
