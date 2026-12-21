#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

import dot_fixture
from pcap import counts

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/msd-network'))
from privacy_trace import instrument


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


STARTUP_DIAGNOSTICS = r'''
dns_phase=preflight
dns_exit() {
    dns_status=$?
    trap - EXIT
    if test "$dns_status" -ne 0; then
        set +e
        printf 'DNS_FAILURE phase=%s status=%s\n' "$dns_phase" "$dns_status"
        date -u
        cat /proc/uptime
        ls -ln /run/msd-time /run/msd-dns /run/msd-dns/anchor
        cat /run/msd-dns/status /run/msd-dns/forward.conf /run/msd-dns/anchor/root.key
        cat /run/msd-time/launcher.log /run/msd-dns/launcher.log
        for file in /proc/[0-9]*/status; do
            test -r "$file" || continue
            if grep -qE '^Name:[[:space:]]*(msd-time-launch|msd-dns-launch|unbound|ntpd)$' "$file"; then
                cat "$file"
                pid=${file#/proc/}; pid=${pid%/status}
                cat /proc/$pid/fdinfo/*
            fi
        done
        printf 'DNS_FAILURE_DIAGNOSTICS_DONE=1\n'
    fi
    exit "$dns_status"
}
trap dns_exit EXIT
'''


QUERY_CHECKS = r'''
dns_wait_for_profile() {
    dns_phase=upstream-readiness
    i=0
    while ! grep -q '^available=1$' /run/msd-dns/status 2>/dev/null; do
        if test "$i" -ge 90; then
            printf 'DNS_UPSTREAM_READY=0\n'
            return 1
        fi
        sleep 1
        i=$((i+1))
    done
    printf 'DNS_UPSTREAM_READY=1 uptime=%s\n' "$(cut -d' ' -f1 /proc/uptime)"
    cat /run/msd-dns/status /run/msd-dns/forward.conf
}

dns_query() {
    dns_phase=$1
    if /run/dns-query "$2" "$3" > "$4"; then
        cat "$4"
    else
        dns_query_status=$?
        cat "$4"
        return "$dns_query_status"
    fi
    grep -q "$5" "$4"
}
'''

PROCESS_CHECKS = r'''
process_stamp() {
    stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 1
    set -- ${stat##*) }
    test "$#" -ge 20 && test "$1" != Z && printf '%s\n' "${20}"
}

dns_snapshot() {
    launcher=$(cat /run/msd-dns/launcher.pid 2>/dev/null) || return 1
    case $launcher in ''|*[!0-9]*) return 1 ;; esac
    before=$(process_stamp "$launcher") || return 1
    monitor_status=$(cat "/proc/$launcher/status" 2>/dev/null) || return 1
    children=$(cat "/proc/$launcher/task/$launcher/children" 2>/dev/null) || return 1
    printf 'DNS_SCAN uptime=%s launcher=%s start=%s children=%s\n' \
        "$(cut -d' ' -f1 /proc/uptime)" "$launcher" "$before" "$children"
    count=0
    for pid in $children; do
        begin=$(process_stamp "$pid") || continue
        status=$(cat "/proc/$pid/status" 2>/dev/null) || continue
        if ! printf '%s\n' "$status" | grep -q '^Name:[[:space:]]*unbound$'; then continue; fi
        limits=$(cat "/proc/$pid/limits" 2>/dev/null) || continue
        end=$(process_stamp "$pid") || continue
        test "$begin" = "$end" || continue
        printf 'DNS_SCAN_CHILD uptime=%s pid=%s start=%s\n' \
            "$(cut -d' ' -f1 /proc/uptime)" "$pid" "$begin"
        unbound_status=$status
        unbound_limits=$limits
        count=$((count+1))
    done
    test "$count" = 1 && test "$(process_stamp "$launcher")" = "$before"
}

dns_process_checks() {
    attempt=0
    while ! dns_snapshot; do
        attempt=$((attempt+1))
        printf 'DNS_SCAN_RETRY uptime=%s attempt=%s\n' "$(cut -d' ' -f1 /proc/uptime)" "$attempt"
        test "$attempt" -lt 30 || return 1
        sleep 1
    done
    printf '%s\n' "$unbound_status"
    printf '%s\n' "$unbound_status" |
        awk '/^(Uid|Gid):/ {if($2!=205 || $3!=205 || $4!=205 || $5!=205) bad=1; n++}
             /^Groups:/ {if(NF!=1) bad=1; n++}
             /^Cap(Eff|Prm|Bnd|Amb):/ {if($2!="0000000000000400") bad=1; n++}
             /^NoNewPrivs:/ {if($2!=1) bad=1; n++}
             /^VmRSS:/ {if($2>32768) bad=1; print "DNS_RSS_KIB=" $2}
             END {exit bad || n!=8}' || return 1
    test "$(printf '%s\n' "$unbound_limits" | awk '/Max file size/ {print $4 ":" $5}')" = 65536:65536 || return 1
    test "$(printf '%s\n' "$unbound_limits" | awk '/Max core file size/ {print $5 ":" $6}')" = 0:0 || return 1
    dns_phase=launcher-process
    printf '%s\n' "$monitor_status"
    printf '%s\n' "$monitor_status" |
        awk -v baseline=@BASELINE_PRIVILEGES@ '
             /^Name:/ {if($2!="msd-dns-launch") bad=1; n++}
             /^(Uid|Gid):/ {if($2!=0 || $3!=0 || $4!=0 || $5!=0) bad=1; n++}
             /^Cap(Eff|Prm|Bnd):/ {if(!baseline && $2!="00000000000015e0") bad=1; n++}
             /^Cap(Inh|Amb):/ {if(!baseline && $2!="0000000000000000") bad=1; n++}
             /^NoNewPrivs:/ {if(!baseline && $2!=1) bad=1; n++}
             /^VmRSS:/ {print "DNS_MONITOR_RSS_KIB=" $2}
             END {exit bad || n!=9}'
}
'''

PUBLIC_QUERIES = r'''
dns_query query-ipv4 127.0.0.1 cloudflare.com /run/dns-valid 'rcode=0 ad=1 answers=[1-9]'
dns_query query-ipv6 ::1 cloudflare.com /run/dns-v6 'rcode=0 ad=1 answers=[1-9]'
dns_query query-bogus 127.0.0.1 dnssec-failed.org /run/dns-bogus 'rcode=2 ad=0 answers=0'
printf 'DNS_DOT_DNSSEC=1\n'
'''

USB_NETWORK_WAIT = r'''
modprobe cdc_ether
i=0
while ! ip -4 addr show usb0 | grep -q 'inet 10.0.2.'; do
    test "$i" -lt 60
    sleep 1
    i=$((i+1))
done
'''

PROBE = STARTUP_DIAGNOSTICS + QUERY_CHECKS + PROCESS_CHECKS + r'''
set -eu
uname -a
sha256sum /usr/sbin/unbound /usr/libexec/msd/msd-dns-launch /usr/sbin/ntpd
test ! -e /dev/rtc0
test ! -e /run/msd-time/time-known
if start-stop-daemon -K -t -q -x /usr/sbin/unbound; then exit 1; fi
printf 'DNS_RTC_ABSENT_WAIT=1\n'
@FIXTURE_SETUP@
@VERBOSE_SETUP@
''' + USB_NETWORK_WAIT + r'''
ip -4 addr show usb0
ip -6 addr show usb0 | grep 'inet6 fec0::'
test -f /run/msd-network/dhcpcd/db/duid
printf 'DNS_DHCP4_RA_STATE=1\n'
test "$(cat /etc/resolv.conf)" = "$(printf 'nameserver 127.0.0.1\nnameserver ::1')"
/usr/sbin/msd-syncfs /data
for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
    printf '%s ' "$part"
    awk '{print $5, $7}' /sys/class/block/$part/stat
done > /run/dns-writes-before
date -u -s '@APPROXIMATE@'
dns_wait_for_profile
dns_phase=unbound-start
i=0
while ! start-stop-daemon -K -t -q -x /usr/sbin/unbound -u msd-dns; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
sleep 3
dns_phase=checkconf
/usr/sbin/unbound-checkconf
dns_phase=unbound-version
/usr/sbin/unbound -V
dns_phase=readonly-policy
awk '$5=="/etc/unbound" && $6 ~ /(^|,)ro(,|$)/ {found=1} END {exit !found}' /proc/self/mountinfo
dns_phase=unbound-identity
id msd-dns
dns_phase=unbound-process
dns_process_checks
dns_phase=network-state
cat /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6
cat /run/msd-dns/launcher.log
''' + PUBLIC_QUERIES + r'''
@QUERY_REBOOT_ONLY@
dns_phase=ipv6-repeat
@IPV6_REPEAT@
dns_phase=nts-sync
i=0
while ! /usr/libexec/msd/msd-time-state; do
    test "$i" -lt 180
    sleep 5
    i=$((i+1))
done
printf 'DNS_NTS_SYS_SYNC=1\n'
dns_phase=runtime-budget
pid=$(pidof unbound)
awk '/^VmRSS:/ {if($2>32768) exit 1; print "DNS_RSS_AFTER_NTS_KIB=" $2}
     /^VmHWM:/ {print "DNS_PEAK_RSS_KIB=" $2}' /proc/$pid/status
dns_phase=sd-writes
for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
    printf '%s ' "$part"
    awk '{print $5, $7}' /sys/class/block/$part/stat
done > /run/dns-writes-after
cat /run/dns-writes-before /run/dns-writes-after
cmp /run/dns-writes-before /run/dns-writes-after
printf 'DNS_CREDS_AND_ZERO_SD_WRITES=1\n'
'''

REBOOT_CHECK = STARTUP_DIAGNOSTICS + r'''
set -eu
dns_phase=checkpoint-reboot
printf '@CHECKPOINT@  /data/msd-dns/root.key\n' | sha256sum -c -
test ! -e /run/msd-time/time-known
date -u -s '@APPROXIMATE@'
i=0
while ! start-stop-daemon -K -t -q -x /usr/sbin/unbound -u msd-dns; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
grep '^DNS_ANCHOR_SEED=checkpoint$' /run/msd-dns/launcher.log
test "$(stat -c '%u:%a' /run/msd-dns/anchor/root.key)" = 205:600
/usr/sbin/unbound-checkconf
printf 'DNS_ANCHOR_REAL_REBOOT_ADOPTION=1\n'
'''

QUERY_REBOOT_CHECK = STARTUP_DIAGNOSTICS + QUERY_CHECKS + r'''
set -eu
sha256sum /usr/sbin/unbound /usr/libexec/msd/msd-dns-launch
''' + USB_NETWORK_WAIT + r'''
date -u -s '@APPROXIMATE@'
dns_wait_for_profile
''' + PUBLIC_QUERIES + "printf 'DNS_QUERY_REBOOT_DONE=1\\n'\n"


def checkpoint_hash(text):
    matches = re.findall(rb'^DNS_CHECKPOINT_REBOOT_SHA256=([0-9a-f]{64})\r?$', text, re.M)
    if len(matches) != 1:
        raise ValueError('exactly one checkpoint hash required before reboot')
    return matches[0].decode('ascii')


NEGATIVES = r'''
set -eu
/etc/init.d/S48msd-dns stop
cp /etc/unbound/unbound.conf /run/dns-test.conf
cp /etc/unbound/quad9-853.conf /run/dns-test-profile.conf
chmod 644 /run/dns-test.conf /run/dns-test-profile.conf
mount --bind /run/dns-test.conf /etc/unbound/unbound.conf
mount --bind /run/dns-test-profile.conf /etc/unbound/quad9-853.conf
for scenario in wrong-ca fixture-valid wrong-authname tls12; do
    /etc/init.d/S48msd-dns stop
    port=@TLS13_PORT@
    authname=dot.test
    bundle=/run/dns-fixture-ca.pem
    if test "$scenario" = wrong-ca; then bundle=/etc/ssl/certs/ca-certificates.crt; fi
    if test "$scenario" = wrong-authname; then authname=wrong.test; fi
    if test "$scenario" = tls12; then port=@TLS12_PORT@; fi
    sed "s|tls-cert-bundle: .*|tls-cert-bundle: \"$bundle\"|;s|/run/msd-dns/forward.conf|/run/dns-test-profile.conf|" /run/dns-original.conf > /run/dns-test.conf
    printf 'forward-zone:\n  name: "."\n  forward-first: no\n  forward-tls-upstream: yes\n  forward-addr: 10.0.2.2@%s#%s\n' "$port" "$authname" > /run/dns-test-profile.conf
    /etc/init.d/S48msd-dns start
    sleep 5
    /run/dns-query 127.0.0.1 cloudflare.com > /run/dns-negative-answer || :
    cat /run/dns-negative-answer
    cat /run/msd-dns/launcher.log
    if test "$scenario" = fixture-valid; then
        grep -q 'rcode=0 ad=1 answers=' /run/dns-negative-answer
    else
        if grep -q 'rcode=0 .*answers=[1-9]' /run/dns-negative-answer; then exit 1; fi
    fi
    printf 'DNS_TLS_SCENARIO=%s:passed\n' "$scenario"
done
/etc/init.d/S48msd-dns stop
umount /etc/unbound/unbound.conf
umount /etc/unbound/quad9-853.conf
if grep -q ' /usr/libexec/msd/msd-dns-launch ' /proc/mounts; then
    umount /usr/libexec/msd/msd-dns-launch
fi
/etc/init.d/S48msd-dns start
printf 'DNS_QEMU_DONE=1\n'
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--slot', choices=('A', 'B'), required=True)
    parser.add_argument('--public-only', action='store_true')
    parser.add_argument('--fixture', action='store_true')
    parser.add_argument('--ipv6-fixture', action='store_true')
    parser.add_argument('--checkpoint-reboot', action='store_true')
    parser.add_argument('--query-reboot', action='store_true')
    parser.add_argument('--baseline-privileges', action='store_true')
    parser.add_argument('--verbose-unbound', action='store_true')
    args = parser.parse_args()
    if args.verbose_unbound and not args.public_only:
        parser.error('--verbose-unbound requires --public-only')
    if args.query_reboot and (not args.public_only or args.checkpoint_reboot or args.verbose_unbound):
        parser.error('--query-reboot requires --public-only without the checkpoint or verbose modes')
    args.out.mkdir(parents=True, exist_ok=False)
    build = args.build.resolve()
    os.environ['PATH'] = str(build / 'host/bin') + os.pathsep + os.environ['PATH']
    query = args.out / 'dns-query'
    subprocess.run([str(build / 'host/bin/aarch64-linux-gcc'), '-Wall', '-Wextra', '-Werror',
                    '-O2', '-s', str(ROOT / 'tests/msd-dns/query.c'), '-o', str(query)], check=True)
    if args.public_only and args.fixture:
        parser.error('--public-only and --fixture are incompatible')
    if args.ipv6_fixture and not args.fixture:
        parser.error('--ipv6-fixture requires --fixture')
    uploads = [('/run/dns-query', query.read_bytes(), '700')]
    command = ''
    servers = []
    fixture_setup = ''
    if not args.public_only:
        certificate, key = args.out / 'fixture-ca.pem', args.out / 'fixture.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(key), '-out', str(certificate), '-days', '1',
                        '-subj', '/CN=dot.test', '-addext', 'subjectAltName=DNS:dot.test'],
                       check=True, capture_output=True)
        import ssl
        for maximum in (ssl.TLSVersion.TLSv1_3, ssl.TLSVersion.TLSv1_2):
            server = dot_fixture.create(certificate, key, maximum)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            servers.append(server)
        uploads.append(('/run/dns-fixture-ca.pem', certificate.read_bytes(), '644'))
        command += 'cp /etc/unbound/unbound.conf /run/dns-original.conf\n'
        if args.fixture:
            positive = servers[0]
            address = '10.0.2.2'
            if args.ipv6_fixture:
                positive = dot_fixture.create(certificate, key, ipv6=True)
                threading.Thread(target=positive.serve_forever, daemon=True).start()
                servers.append(positive)
                address = 'fec0::2'
            header = args.out / 'fixture-profiles.h'
            profile = '{"dot.test",{' + ','.join(['"' + address + '"'] * 4) + '},' + str(positive.server_address[1]) + '}'
            header.write_text('#define DNS_PROFILE_TABLE {' + ','.join([profile] * 3) + '}\n')
            launcher = args.out / 'fixture-launch'
            subprocess.run([str(build / 'host/bin/aarch64-linux-gcc'), '-Wall', '-Wextra', '-Werror',
                            '-O2', '-s', '-include', str(header),
                            '-DDNS_CA_BUNDLE="/run/dns-fixture-ca.pem"',
                            str(ROOT / 'package/msd-dns/launch.c'), '-o', str(launcher),
                            '-lssl', '-lcrypto'], check=True)
            uploads.append(('/run/dns-fixture-launch', launcher.read_bytes(), '700'))
            fixture_setup = r'''
/etc/init.d/S48msd-dns stop
mount --bind /run/dns-fixture-launch /usr/libexec/msd/msd-dns-launch
sed 's|tls-cert-bundle: .*|tls-cert-bundle: "/run/dns-fixture-ca.pem"|' /run/dns-original.conf > /run/dns-positive.conf
printf 'forward-zone:\n  name: "."\n  forward-first: no\n  forward-tls-upstream: yes\n  forward-addr: 10.0.2.2@%s#dot.test\n' '@PORT@' > /run/dns-positive-profile.conf
chmod 644 /run/dns-positive.conf /run/dns-positive-profile.conf
mount --bind /run/dns-positive.conf /etc/unbound/unbound.conf
mount --bind /run/dns-positive-profile.conf /etc/unbound/quad9-853.conf
/etc/init.d/S48msd-dns start
printf 'DNS_LOCAL_DOT_FIXTURE=1\n'
'''.replace('@PORT@', str(positive.server_address[1])).replace('forward-addr: 10.0.2.2@', 'forward-addr: ' + address + '@')
        repeated = r'''
for iteration in 1 2 3 4 5; do
    /etc/init.d/S48msd-dns restart
    i=0
    while ! grep -q '^available=1$' /run/msd-dns/status; do
        test "$i" -lt 60
        i=$((i+1))
        sleep 1
    done
    sleep 2
    start=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    /run/dns-query ::1 www.debian.org > /run/dns-ipv6-repeat
    finish=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    cat /run/dns-ipv6-repeat
    grep -q 'rcode=0 ad=1 answers=' /run/dns-ipv6-repeat
    printf 'DNS_IPV6_COLD iteration=%s elapsed_ms=%s status=0\n' "$iteration" "$((finish-start))"
done
''' if args.ipv6_fixture else ''
        command += PROBE.replace('@FIXTURE_SETUP@', fixture_setup).replace('@IPV6_REPEAT@', repeated)
        command += NEGATIVES.replace('@TLS13_PORT@', str(servers[0].server_address[1])).replace(
            '@TLS12_PORT@', str(servers[1].server_address[1]))
    else:
        command += PROBE.replace('@FIXTURE_SETUP@', '').replace('@IPV6_REPEAT@', '')
        command += "printf 'DNS_QEMU_DONE=1\\n'\n"
    verbose_setup = r'''
/etc/init.d/S48msd-dns stop
sed 's/^  verbosity: 1$/  verbosity: 3/;s/^  val-log-level: 0$/  val-log-level: 2/;s/^  log-servfail: no$/  log-servfail: yes/' \
    /etc/unbound/unbound.conf > /run/dns-verbose.conf
chmod 644 /run/dns-verbose.conf
mount --bind /run/dns-verbose.conf /etc/unbound/unbound.conf
/etc/init.d/S48msd-dns start
''' if args.verbose_unbound else ''
    query_reboot_only = "printf 'DNS_QEMU_DONE=1\\n'\nexit 0" if args.query_reboot else ''
    command = command.replace('@QUERY_REBOOT_ONLY@', query_reboot_only)
    command = command.replace('@VERBOSE_SETUP@', verbose_setup)
    command = command.replace('@BASELINE_PRIVILEGES@', str(int(args.baseline_privileges)))
    image = args.out / 'disk.img'
    subprocess.run(['cp', '--sparse=always', '--', str(build / 'images/sdcard.img'), str(image)], check=True)
    with image.open('r+b') as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    boot = module('dns_boot', ROOT / 'board/cardputerzero/qemu/boot-test.py')
    original_serial = boot.serial_helpers
    boot.serial_helpers = lambda: instrument(original_serial(), args.out / 'privacy.json')
    credentials = boot.serial_helpers().Credentials()
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE='0',
               ROOT_DEVICE='/dev/mmcblk0p' + ('5' if args.slot == 'A' else '6'),
               QEMU_EXTRA_APPEND='quiet', QEMU_EXTRA_ARGS=(
                   '-device usb-net,netdev=dns '
                   '-netdev user,id=dns,restrict=off,ipv4=on,ipv6=on '
                   f'-object filter-dump,id=trace,netdev=dns,queue=all,file={args.out.resolve() / "fresh.pcap"}'))

    saved_hash = None

    def inspect(session, _qmp):
        nonlocal saved_hash
        for upload in uploads:
            session.upload_fixture(*upload)
        session.admin_commands['dns-evidence'] = ('/bin/sh', '-c', command.replace(
            '@APPROXIMATE@', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')))
        text = session.admin('dns-evidence', timeout=1500)
        if b'DNS_QEMU_DONE=1\r\n' not in text:
            raise ValueError('DNS acceptance evidence missing')
        if args.checkpoint_reboot:
            saved_hash = checkpoint_hash(text)

    status, seconds = boot.supervise(
        args.out / 'fresh.log', args.out / 'fresh.qmp',
        [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
        2200, 10, env, credentials=credentials, fresh=True, inspector=inspect,
        login_mode='user', admin_commands={'dns-evidence': ('/bin/sh', '-c', command)},
        preserve_evidence=True)
    if not status and args.checkpoint_reboot:
        reboot_command = REBOOT_CHECK.replace('@CHECKPOINT@', saved_hash)

        def inspect_reboot(session, _qmp):
            session.admin_commands['dns-reboot-evidence'] = ('/bin/sh', '-c', reboot_command.replace(
                '@APPROXIMATE@', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')))
            text = session.admin('dns-reboot-evidence', timeout=90)
            if b'DNS_ANCHOR_REAL_REBOOT_ADOPTION=1\r\n' not in text:
                raise ValueError('checkpoint reboot evidence missing')

        reboot_env = dict(env, QEMU_EXTRA_ARGS=env['QEMU_EXTRA_ARGS'].replace('fresh.pcap', 'reboot.pcap'))
        status, reboot_seconds = boot.supervise(
            args.out / 'reboot.log', args.out / 'reboot.qmp',
            [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
            1200, 10, reboot_env, credentials=credentials, fresh=False, inspector=inspect_reboot,
            login_mode='user', admin_commands={'dns-reboot-evidence': ('/bin/sh', '-c', reboot_command)},
            preserve_evidence=True)
        (args.out / 'reboot-result.json').write_text(json.dumps(
            dict(slot=args.slot, status=status, seconds=reboot_seconds, checkpoint_sha256=saved_hash),
            indent=2) + '\n')
        print(f'DNS_CHECKPOINT_REBOOT slot={args.slot} status={status} seconds={reboot_seconds}', flush=True)
    if not status and args.query_reboot:
        def inspect_query_reboot(session, _qmp):
            session.upload_fixture(*uploads[0])
            session.admin_commands['dns-query-reboot'] = ('/bin/sh', '-c', QUERY_REBOOT_CHECK.replace(
                '@APPROXIMATE@', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')))
            text = session.admin('dns-query-reboot', timeout=360)
            if b'DNS_QUERY_REBOOT_DONE=1\r\n' not in text:
                raise ValueError('DNS query reboot evidence missing')

        reboot_env = dict(env, QEMU_EXTRA_ARGS=env['QEMU_EXTRA_ARGS'].replace('fresh.pcap', 'reboot.pcap'))
        status, reboot_seconds = boot.supervise(
            args.out / 'reboot.log', args.out / 'reboot.qmp',
            [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
            1200, 10, reboot_env, credentials=credentials, fresh=False, inspector=inspect_query_reboot,
            login_mode='user', admin_commands={'dns-query-reboot': ('/bin/sh', '-c', QUERY_REBOOT_CHECK)},
            preserve_evidence=True)
        print(f'DNS_QUERY_REBOOT slot={args.slot} status={status} seconds={reboot_seconds}', flush=True)
    for server in servers:
        server.shutdown()
        server.server_close()
    events = [event for server in servers for event in server.events]
    (args.out / 'dot-events.json').write_text(json.dumps(events, indent=2) + '\n')
    ipv6_queries = sum(event['family'] == 6 and event['size'] > 17 and event['tls'] == 'TLSv1.3'
                       for event in events)
    if args.ipv6_fixture and not ipv6_queries:
        status = 1
    if args.ipv6_fixture:
        print('DNS_IPV6_DOT_QUERIES=' + str(ipv6_queries), flush=True)
    if not status:
        packets = counts((args.out / 'fresh.pcap').read_bytes())
        (args.out / 'packets.json').write_text(json.dumps(packets, indent=2) + '\n')
        if (packets['plaintext53'] or not packets['packets'] or (not args.fixture and not packets['dot853']) or
                (args.query_reboot and counts((args.out / 'reboot.pcap').read_bytes())['plaintext53'])):
            status = 1
        print('DNS_PACKET_COUNTS=' + json.dumps(packets, sort_keys=True), flush=True)
    (args.out / 'result.json').write_text(json.dumps(dict(slot=args.slot, status=status, seconds=seconds,
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), indent=2) + '\n')
    print(f'DNS_QEMU slot={args.slot} fresh=1 status={status} seconds={seconds}', flush=True)
    raise SystemExit(status)


if __name__ == '__main__':
    main()
