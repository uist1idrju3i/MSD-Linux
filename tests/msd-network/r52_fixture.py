"""Disposable firewall cost instrumentation; no product files are modified."""
from pathlib import Path

import dual_qemu as dual

HERE = Path(__file__).resolve().parent
FIREWALL = dual.ROOT / "tests/msd-firewall/firewall-shell-reference"


def staged(source):
    source = dual.replace_once(source, "verify() (", r'''r52_note() {
    read -r uptime rest < /proc/uptime
    printf 'R52_SHELL id=%s phase=%s uptime_s=%s\n' "$R52_ID" "$1" "$uptime" >> /run/hwsim/r52-stage.log
}
r52_note entry
verify() (
    r52_note verify''')
    source = dual.replace_once(source, "trap 'rm -f \"$snapshot\"' 0",
        '''trap 'status=$?; rm -f "$snapshot"; r52_note cleanup; exit "$status"' 0''')
    source = dual.replace_once(source,
        'timeout 10 /usr/sbin/nft -s list ruleset > "$snapshot" || exit 1',
        'r52_note prep\n\tstatus=0\n\ttimeout 10 /usr/sbin/nft -s list ruleset > "$snapshot" || status=$?\n'
        '\tr52_note nft\n\t[ "$status" = 0 ] || exit 1')
    return dual.replace_once(source,
        'awk -f /usr/libexec/msd/firewall-policy.awk "$snapshot"',
        'status=0\n\tawk -f /usr/libexec/msd/firewall-policy.awk "$snapshot" || status=$?\n'
        '\tr52_note policy\n\texit "$status"')


def prepare(build, out, image):
    source = FIREWALL.read_text()
    for name, text in (("original", source), ("staged", staged(source))):
        (out / ("r52-" + name)).write_text(dual.replace_once(text,
            "/usr/libexec/msd/firewall-policy.awk", "/run/hwsim/r52-policy.awk"))
    (out / "r52-policy.awk").write_bytes(FIREWALL.with_name("firewall-policy.awk").read_bytes())
    cc = build / "host/bin/aarch64-linux-gcc"
    for source, name, libs in (("r52-check.c", "r52-candidate", ["-lnftables"]),
                               ("r52-bench.c", "r52-bench", [])):
        dual.hwsim.run([cc, "-Wall", "-Wextra", "-Werror", "-O2", HERE / source,
                        *libs, "-o", out / name])
    for name in ("r52-original", "r52-staged", "r52-candidate", "r52-bench", "r52-policy.awk"):
        dual.hwsim.run(["mcopy", "-i", image, out / name, "::/" + name])


def guest_script(script):
    return dual.replace_once(script, '        /run/hwsim/helper manage "$2"\n        sleep 8', r'''        for name in original staged candidate bench; do
            chmod 755 "/run/hwsim/r52-$name"
        done
        /run/hwsim/r52-bench
        /usr/sbin/nft -s list ruleset > /run/hwsim/r52-cli-dump
        /run/hwsim/r52-candidate dump > /run/hwsim/r52-lib-dump
        cmp /run/hwsim/r52-cli-dump /run/hwsim/r52-lib-dump
        echo R52_DUMP_EQUAL
        mount --bind /run/hwsim/r52-candidate /usr/libexec/msd/msd-firewall
        /run/hwsim/helper manage "$2"
        sleep 8''')


def faults():
    return r'''set -eu
for fault in policy flush kill; do
    pidof wpa_supplicant
    pidof dhcpcd
    /usr/libexec/msd/msd-firewall check
    printf 'R52_FAULT_BEGIN fault=%s uptime=' "$fault"; cat /proc/uptime
    case "$fault" in
        policy) nft 'add chain inet msd_firewall input { policy accept; }' ;;
        flush) nft flush ruleset ;;
        kill) kill -KILL "$(cat /run/msd-network/monitor.pid)" ;;
    esac
    sleep 8
    if pidof wpa_supplicant || pidof dhcpcd; then exit 1; fi
    if test "$fault" != kill; then
        if /run/hwsim/r52-original check; then exit 1; fi
        if /run/hwsim/r52-candidate check; then exit 1; fi
    fi
    ip -4 addr; ip -6 addr
    printf 'R52_GATE fault=%s status=closed uptime=' "$fault"; cat /proc/uptime
    if test "$fault" != kill; then
        /etc/init.d/S45msd-network stop || true
        /etc/init.d/S35nftables start
        /etc/init.d/S45msd-network start
        sleep 3
        /run/hwsim/helper manage wpa2
        sleep 3
    fi
done
'''
