#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

from capture_diagnostics import instrument


ROOT = Path(__file__).resolve().parents[2]


def require_local_patches(build, root=ROOT):
    missing = []
    for package in sorted((root / "board/cardputerzero/patches").iterdir()):
        patches = sorted(package.rglob("*.patch")) if package.is_dir() else []
        if not patches:
            continue
        outputs = sorted((build / "build").glob(package.name + "-*"))
        if not outputs:
            missing.append(package.name + ": missing build directory")
        for output in outputs:
            manifest = output / ".applied_patches_list"
            try:
                applied = [Path(line.strip()).parts for line in manifest.read_text().splitlines()]
            except OSError:
                applied = []
            for patch in patches:
                suffix = patch.relative_to(root).parts
                if not any(parts[-len(suffix):] == suffix for parts in applied):
                    missing.append(str(output.relative_to(build)) + ": " + str(patch.relative_to(root)))
    if missing:
        raise ValueError("local patches not applied; rebuild affected packages:\n" + "\n".join(missing))

DEBUG = r'''
set -eu
/etc/init.d/S45msd-network stop
modprobe cdc_ether
ip link set usb0 up
sleep 3
nft -nn list ruleset > /run/original-network-policy
{ printf 'flush ruleset\n'; sed \
    -e 's/udp sport 67 udp dport 68 accept/udp sport 67 udp dport 68 counter accept/' \
    -e 's/ct state invalid drop/ct state invalid counter drop/' \
    /run/original-network-policy; } > /run/counted-network-policy
nft -f /run/counted-network-policy
nft add rule inet msd_firewall input counter comment debug-policy-drop
nft add table inet network_debug
nft 'add chain inet network_debug pre { type filter hook prerouting priority -301; policy accept; }'
nft add rule inet network_debug pre udp sport 67 udp dport 68 counter
printf '#!/bin/sh\nprintf "DEBUG_DHCP_EVENT=%%s IP=%%s DNS=%%s\\n" "$1" "$ip" "$dns"\n' > /run/network-debug-hook
chmod 700 /run/network-debug-hook
for mode in policy no-policy no-rp-filter; do
    printf 'DEBUG_MODE=%s\n' "$mode"
    if test "$mode" = no-policy; then nft delete table inet msd_firewall; fi
    if test "$mode" = no-rp-filter; then
        for interface in all default usb0; do
            echo 0 > "/proc/sys/net/ipv4/conf/$interface/rp_filter"
        done
    fi
    for interface in all default usb0; do
        printf 'RP_FILTER=%s ' "$interface"
        cat "/proc/sys/net/ipv4/conf/$interface/rp_filter"
    done
    status=0
    /sbin/udhcpc -f -n -q -i usb0 -t 3 -T 3 -s /run/network-debug-hook || status=$?
    printf 'DEBUG_DHCP_RESULT=%s:%s\n' "$mode" "$status"
    nft -a -nn list ruleset
done
printf 'MSD_NETWORK_DEBUG_DONE=1\n'
'''


def network_arguments(out, phase, ipv4=True):
    return ("-device usb-net,netdev=fixture "
            f"-netdev user,id=fixture,restrict=on,ipv4={'on' if ipv4 else 'off'},ipv6=on "
            f"-object filter-dump,id=trace,netdev=fixture,queue=all,file={out / (phase + '.pcap')}")


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


PROBE = r'''
set -eu
id msd-wifi
id dhcpcd
test ! -e /etc/init.d/S41dhcpcd
test ! -e /etc/network/if-up.d/wpasupplicant
test "$(readlink /etc/resolv.conf)" = ../run/resolv.conf
awk '$5=="/etc/msd-network" && $6 ~ /(^|,)ro(,|$)/ {found=1} END {exit !found}' /proc/self/mountinfo
awk '$3=="squashfs" && $4 ~ /(^|,)ro(,|$)/ {found=1} END {exit !found}' /proc/mounts
/etc/init.d/S45msd-network stop
/usr/sbin/msd-syncfs /data
for part in 5 6 7; do awk '{print $5, $7}' /sys/class/block/mmcblk0p$part/stat; done > /run/network-writes-before
/etc/init.d/S45msd-network start
ps
ls -laR /run/msd-network
modprobe cdc_ether
i=0
while [ "$i" -lt 60 ]; do
    if test -S /run/msd-network/wifi/global &&
       ip -4 addr show usb0 | grep -q 'inet 10.0.2.' &&
       ip -6 addr show usb0 | grep -q 'inet6 fec0::'; then break; fi
    sleep 1
    i=$((i+1))
done
cat /run/msd-network/*.log
ip -4 addr
ip -6 addr
ps
test -S /run/msd-network/wifi/global
cat /run/msd-network/wifi.conf
test "$(grep -c '^network=' /run/msd-network/wifi.conf)" = 0
dhcp4=0
if ip -4 addr show usb0 | grep 'inet 10.0.2.'; then dhcp4=1; fi
printf 'MSD_NETWORK_DHCP4_OBSERVED=%s\n' "$dhcp4"
ip -6 addr show usb0 | grep 'inet6 fec0::'
ip route
ip -6 route
cat /run/resolv.conf
test -f /run/resolv.conf
test -f /run/msd-network/dhcpcd/db/duid
seen_wifi=0
seen_dhcp=0
for file in /proc/[0-9]*/status; do
    test -r "$file" || continue
    case "$(readlink "${file%/status}/exe" || :)" in
        */msd-firewall-monitor|*/msd-wifi|*/wpa_supplicant|*/dhcpcd)
            process=${file%/status}
            printf 'MSD_NETWORK_PROCESS pid=%s cmd=' "${process##*/}"
            tr '\000' ' ' < "$process/cmdline"
            printf '\n'
            awk '/^(Uid|Gid|Groups|Cap(Inh|Prm|Eff|Bnd|Amb)|NoNewPrivs|Seccomp|Seccomp_filters):/' "$file"
            printf 'root='
            readlink "$process/root" || :
            ls -l "$process/fd" || :
            ;;
    esac
    if grep -q '^Name:.*wpa_supplicant' "$file"; then
        cat "$file"
        awk '/^Uid:/ {if($2!=202 || $3!=202 || $4!=202 || $5!=202) bad=1; n++}
             /^Gid:/ {if($2!=202 || $3!=202 || $4!=202 || $5!=202) bad=1; n++}
             /^Groups:/ {if(NF!=1) bad=1; n++}
             /^CapEff:/ {if($2!="0000000000003000") bad=1; n++}
             /^CapAmb:/ {if($2!="0000000000003000") bad=1; n++}
             /^NoNewPrivs:/ {if($2!=1) bad=1; n++}
             /^Seccomp:/ {if($2!=2) bad=1; n++}
             END {exit !(n==7 && !bad)}' "$file"
        seen_wifi=$((seen_wifi+1))
    fi
    if grep -q '^Name:.*dhcpcd' "$file"; then
        cat "$file"
        awk '/^Uid:/ {if($2!=0 && $2!=203) bad=1; n++}
             /^Groups:/ {if(NF>2 || (NF==2 && $2!=203)) bad=1; n++}
             /^NoNewPrivs:/ {if($2!=1) bad=1; n++}
             /^Seccomp:/ {if($2!=2) bad=1; n++}
             /^CapEff:/ {if($2!="00000000000434c0" && $2!="0000000000000000") bad=1; n++}
             END {exit !(n==5 && !bad)}' "$file"
        seen_dhcp=$((seen_dhcp+1))
    fi
done
test "$seen_wifi" = 1
test "$seen_dhcp" -ge 2
for pid in $(pidof msd-network-launch); do
    mode=$(tr '\000' '\n' < "/proc/$pid/cmdline" | tail -n 1)
    printf 'MSD_NETWORK_GUARD pid=%s mode=%s\n' "$pid" "$mode"
    awk '/^(Uid|Gid|Groups|Cap(Inh|Prm|Eff|Bnd|Amb)|NoNewPrivs|Seccomp):/' "/proc/$pid/status"
    ls -l "/proc/$pid/fd"
done
sleep 30
for part in 5 6 7; do awk '{print $5, $7}' /sys/class/block/mmcblk0p$part/stat; done > /run/network-writes-after
cat /run/network-writes-before /run/network-writes-after
cmp /run/network-writes-before /run/network-writes-after
printf 'MSD_NETWORK_RUNNING_AND_ZERO_WRITES=1\n'
if test "$dhcp4" = 0; then
    /etc/init.d/S45msd-network stop
    printf '#!/bin/sh\nprintf "UDHCPC_EVENT=%%s IP=%%s DNS=%%s\\n" "$1" "$ip" "$dns"\n' > /run/udhcpc-probe
    chmod 700 /run/udhcpc-probe
    status=0
    /sbin/udhcpc -f -n -q -i usb0 -t 3 -T 3 -s /run/udhcpc-probe || status=$?
    printf 'MSD_NETWORK_UDHCPC_CONTROL=%s\n' "$status"
    /sbin/dhcpcd -B -d -4 -t 10 --waitip=4 -f /etc/msd-network/dhcpcd.conf usb0 > /run/dhcp-control.log 2>&1 &
    control=$!
    sleep 15
    if ip -4 addr show usb0 | grep -q 'inet 10.0.2.'; then
        printf 'MSD_NETWORK_DHCPCD_CONTROL=1\n'
    else
        printf 'MSD_NETWORK_DHCPCD_CONTROL=0\n'
    fi
    kill "$control" 2>/dev/null || true
    wait "$control" || true
    cat /run/dhcp-control.log
    /etc/init.d/S45msd-network start
fi
'''

BLOCKED = r'''
set -eu
/etc/init.d/S45msd-network start
test -e /run/msd-firewall/blocked
test ! -e /run/msd-firewall/ready
test ! -e /run/msd-network/wifi/global
for file in /proc/[0-9]*/status; do
    test -r "$file" || continue
    if grep -qE '^Name:.*(wpa_supplicant|dhcpcd)' "$file"; then cat "$file"; exit 1; fi
done
printf 'MSD_NETWORK_FIREWALL_REFUSED=1\n'
'''

GUARD_REFUSED = r'''
set -eu
if grep -qw landlock /sys/kernel/security/lsm; then exit 1; fi
/usr/libexec/msd/msd-firewall check
for name in msd-network-launch wpa_supplicant dhcpcd; do
    if pidof "$name"; then exit 1; fi
done
test ! -S /run/msd-network/wifi/global
printf 'MSD_NETWORK_GUARD_REFUSED=1\n'
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--slot", choices=("A", "B"), required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--broken", action="store_true")
    modes.add_argument("--debug-network", action="store_true")
    modes.add_argument("--no-landlock", action="store_true")
    parser.add_argument("--ipv4-debug-off", action="store_true")
    parser.add_argument("--fresh-only", action="store_true")
    parser.add_argument("--prepare-fault", type=Path)
    args = parser.parse_args()
    if args.ipv4_debug_off and not args.debug_network:
        parser.error("--ipv4-debug-off requires --debug-network")
    require_local_patches(args.build.resolve())
    source = args.build.resolve() / "images/sdcard.img"
    if args.prepare_fault:
        firewall = module("firewall_qemu", ROOT / "tests/msd-firewall/qemu.py")
        firewall.prepare_fault(source, args.prepare_fault, args.out)
        return
    args.out.mkdir(parents=True, exist_ok=False)
    image = args.out / "disk.img"
    if args.broken:
        subprocess.run(["fakeroot", sys.executable, str(Path(__file__).resolve()),
                        "--build", str(args.build), "--out", str(args.out),
                        "--slot", args.slot, "--prepare-fault", str(image)], check=True)
    else:
        subprocess.run(["cp", "--sparse=always", source, image], check=True)
    with image.open("r+b") as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    boot = module("network_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    serial_helpers = boot.serial_helpers
    boot.serial_helpers = lambda: instrument(serial_helpers(), args.out / "privacy.json")
    env = dict(os.environ, OUTPUT_DIR=str(args.build.resolve()), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"),
               QEMU_EXTRA_APPEND="quiet")
    expected = b"MSD_NETWORK_FIREWALL_REFUSED=1" if args.broken else b"MSD_NETWORK_RUNNING_AND_ZERO_WRITES=1"
    probe = BLOCKED if args.broken else PROBE
    if args.debug_network:
        expected = b"MSD_NETWORK_DEBUG_DONE=1"
        probe = DEBUG
    if args.no_landlock:
        expected = b"MSD_NETWORK_GUARD_REFUSED=1"
        probe = GUARD_REFUSED
        env["QEMU_EXTRA_APPEND"] += " lsm=capability,yama,bpf"
    def inspect(session, _qmp):
        text = session.admin("network-evidence", timeout=300)
        if expected + b"\r\n" not in text:
            raise ValueError("network evidence missing")
        observations["dhcpv4"] = b"MSD_NETWORK_DHCP4_OBSERVED=1\r\n" in text
        observations["udhcpc_control"] = b"MSD_NETWORK_UDHCPC_CONTROL=0\r\n" in text
        observations["dhcpcd_control"] = b"MSD_NETWORK_DHCPCD_CONTROL=1\r\n" in text
        if probe == PROBE and not observations["dhcpv4"]:
            raise ValueError("product DHCPv4 lease missing")
    results = []
    credentials = boot.serial_helpers().Credentials()
    for phase, fresh in (("fresh", True), ("restart", False)):
        if args.fresh_only and not fresh:
            break
        observations = {}
        env["QEMU_EXTRA_ARGS"] = network_arguments(args.out.resolve(), phase, not args.ipv4_debug_off)
        result, seconds = boot.supervise(
            args.out / (phase + ".log"), args.out / (phase + ".qmp"),
            [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(image)],
            1000, 10, env, credentials=credentials, fresh=fresh, inspector=inspect,
            login_mode="user", admin_commands={
                "network-evidence": ("/bin/sh", "-c", probe)},
            preserve_evidence=True)
        results.append(dict(phase=phase, status=result, seconds=seconds, **observations))
        data = dict(slot=args.slot, broken=args.broken, no_landlock=args.no_landlock, phases=results,
                    runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        (args.out / "result.json").write_text(json.dumps(data, indent=2) + "\n")
        print(f"NETWORK_QEMU slot={args.slot} broken={args.broken} phase={phase} status={result} seconds={seconds}", flush=True)
        if result:
            raise SystemExit(result)


if __name__ == "__main__":
    main()
