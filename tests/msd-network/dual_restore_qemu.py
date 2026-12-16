#!/usr/bin/env python3
"""Reboot a saved test disk, applying the policy copy before the normal loader."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import threading

import dual_qemu as dual


def require_saved_run(previous, auth):
    if previous.get("status") != 0 or not previous.get("reusable_account") or previous.get("auth") != auth:
        raise ValueError("require a completed, saved dual test disk of the same authentication mode")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "fixture", "seed", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--auth", choices=("wpa2", "sae"), required=True)
    parser.add_argument("--mode", choices=("candidate", "product"), default="product")
    parser.add_argument("--scenario", choices=("normal", "deadline"), default="normal")
    args = parser.parse_args()
    build, fixture, seed, out = (path.resolve() for path in (args.build, args.fixture, args.seed, args.out))
    dual.qemu.require_local_patches(build)
    previous = json.loads((seed.parent / "result.json").read_text())
    require_saved_run(previous, args.auth)
    out.mkdir(parents=True, exist_ok=False)
    endpoint = socket.gethostbyname(socket.gethostname())
    if not ipaddress.ip_address(endpoint).is_private or ipaddress.ip_address(endpoint).is_loopback:
        raise ValueError("fixture requires a private container address")
    fixture_image = dual.prepare(build, fixture, out, args.mode, endpoint)
    disk = out / "disk.img"
    dual.hwsim.run(["cp", "--sparse=always", seed, disk])
    root = out / "root"
    dual.hwsim.run([build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs", "-d", root,
                    build / "images/rootfs.squashfs"])
    early = dual.guest_prefix(build, args.mode) + f'''
modprobe cdc_ether
ip link set usb0 name uplink0
ip link set usb1 name usb0
ip link set usb0 up
ip addr add 10.0.2.15/24 dev usb0
ip route add default via 10.0.2.2 dev usb0 metric 100
if test -f /run/hwsim/msd-monitor; then
    mount --bind /run/hwsim/msd-monitor /usr/libexec/msd/msd-firewall-monitor
    mount --bind /run/hwsim/msd-wifi /usr/sbin/msd-wifi
fi
/run/hwsim/helper config {args.auth}
touch /run/hwsim/limits
/run/hwsim/helper ap /run/hwsim/hostapd /run/hwsim/ap.conf dhcp > /run/hwsim/ap.log 2>&1 &
sleep 8
awk '{{print $7}}' /sys/class/block/mmcblk0/stat > /run/hwsim/write-baseline
'''
    init = root / "etc/init.d/S44dual-fixture"
    init.write_text("#!/bin/sh\n" + early)
    init.chmod(0o755)
    if args.scenario == "deadline":
        service = root / "etc/init.d/S45msd-network"
        inject = '''
        i=0
        while ! test -S /run/msd-network/wifi/ctrl/wlan0; do
            i=$((i+1)); test "$i" -lt 30 || exit 1; sleep 1
        done
        mv /run/msd-network/wifi/ctrl/wlan0 /run/msd-network/wifi/ctrl/hidden
        awk '{printf "%.0f", $1*1000}' /proc/uptime > /run/hwsim/deadline-start
'''
        service.write_text(dual.replace_once(service.read_text(), '\t\t/usr/sbin/msd-wifi restore',
                                             inject + '\t\t/usr/sbin/msd-wifi restore'))
    squash = out / "rootfs.squashfs"
    mksquashfs = build / "host/bin/mksquashfs.orig"
    if not mksquashfs.exists():
        mksquashfs = build / "host/bin/mksquashfs"
    dual.hwsim.run([mksquashfs, root, squash, "-noappend", "-comp", "zstd", "-b", "131072",
                    "-no-progress", "-processors", "2"])
    external = dual.qemu.module("dual_restore_image", dual.ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    partitions = external.partitions(disk)
    for number in (5, 6):
        if squash.stat().st_size > partitions[number]["size"] * 512:
            raise ValueError("test rootfs exceeds partition")
        with disk.open("r+b") as target, squash.open("rb") as source:
            target.seek(partitions[number]["start"] * 512)
            shutil.copyfileobj(source, target)
    servers = [dual.EchoServer(("127.0.0.1", 18080), dual.Echo),
               dual.EchoServer((endpoint, 18080), dual.Echo), dual.Echo6(("::1", 18080), dual.Echo)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    boot = dual.qemu.module("dual_restore_boot", dual.ROOT / "board/cardputerzero/qemu/boot-test.py")
    credentials = dual.hwsim.serial_with_diagnostics(boot, {}).Credentials()
    credentials.pin = b"Hwsim-only-PIN-2026"
    credentials.password = b"Hwsim-only-password-2026"
    credentials.pins = [credentials.pin]
    credentials.passwords = [credentials.password]
    script = (dual.HERE / "dual-guest.sh").read_text()
    restored = script.split('case "$1" in')[0] + '''
i=0
while ! msd-wifi status | grep -q '^Ready /'; do i=$((i+1)); test "$i" -lt 90; sleep 1; done
msd-wifi status | grep '^Wired ready /'
snapshot restored-boot
probe
echo 'DUAL_RESTORE status=ready'
msd-wifi disconnect
/etc/init.d/S45msd-network restart
sleep 10
msd-wifi status | grep '^Offline /'
snapshot saved-suppressed
echo 'DUAL_SAVED_SUPPRESSION status=offline'
'''
    if args.scenario == "deadline":
        restored = script.split('case "$1" in')[0] + '''
started=$(cat /run/hwsim/deadline-start)
while :; do
    msd-wifi status > /run/hwsim/deadline-status
    now=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    elapsed=$((now-started))
    if grep -q '^Control unavailable /' /run/hwsim/deadline-status; then break; fi
    if test "$elapsed" -gt 330000; then cat /run/hwsim/deadline-status; exit 1; fi
    sleep 1
done
cat /run/hwsim/deadline-status
test "$elapsed" -ge 299000
test "$elapsed" -le 310000
mv /run/msd-network/wifi/ctrl/hidden /run/msd-network/wifi/ctrl/wlan0
sleep 5
msd-wifi status | grep '^Control unavailable /'
snapshot deadline
echo "DUAL_DEADLINE phase=deadline elapsed_ms=$elapsed status=pass"
'''
    commands = {"restore": ("/bin/sh", "-c", restored),
                "diagnostics": ("/bin/sh", "-c", script, "dual", "diagnostics", args.auth)}

    def inspect(session, _):
        offset = len(session.text)
        try:
            session.admin("restore", timeout=400)
        finally:
            session.admin("diagnostics", timeout=120)
            (out / "guest.log").write_bytes(session.text[offset:])

    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0", ROOT_DEVICE="/dev/mmcblk0p5",
               QEMU_EXTRA_APPEND="quiet", QEMU_EXTRA_ARGS=(
                   f"-device usb-hub -drive file={fixture_image},if=none,id=hwsim,format=raw,readonly=on -device usb-storage,drive=hwsim "
                   "-netdev user,id=ap-uplink,restrict=off,net=10.78.0.0/24,ipv6-prefix=fec0:78::,ipv6-prefixlen=64 "
                   "-device usb-net,netdev=ap-uplink,mac=02:00:00:00:78:01 "
                   "-netdev user,id=wired,restrict=off,ipv6-prefix=2001:db8:88::,ipv6-prefixlen=64 "
                   "-device usb-net,netdev=wired,mac=02:00:00:00:07:01 "))
    metadata = dict(mode=args.mode + "-restore", auth=args.auth, scenario=args.scenario, seed=str(args.seed),
                    wpa_supplicant="2.12.2", wpa_update_commit="27d6919a22d41d9be96d251caa0da569c764ad7e",
                    sha256={str(path.relative_to(dual.ROOT)): dual.hwsim.digest(path) for path in
                            (seed, squash, fixture_image, Path(__file__).resolve(), dual.HERE / "dual_qemu.py")})
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    try:
        status, seconds = boot.supervise(out / "serial.log", out / "qmp.log",
            [str(dual.ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 1000, 10, env,
            credentials=credentials, fresh=False, inspector=inspect, login_mode="user",
            preserve_evidence=True, admin_commands=commands)
    finally:
        for server in servers:
            server.shutdown(); server.server_close()
    metadata.update(status=status, seconds=seconds)
    (out / "result.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(f"DUAL_RESTORE_QEMU auth={args.auth} status={status} seconds={seconds}")
    raise SystemExit(status)


if __name__ == "__main__":
    main()
