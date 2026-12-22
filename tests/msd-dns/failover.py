#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess

from failover_fixture import Fixtures
from pcap import counts
from qemu import ROOT, instrument, module


SETUP = r'''
set -eu
/etc/init.d/S48msd-dns stop
/etc/init.d/S47msd-time stop
modprobe cdc_ether
uname -a
sha256sum /usr/sbin/unbound /usr/libexec/msd/msd-dns-launch
i=0
while ! ip -4 addr show usb0 | grep -q 'inet 10.0.2.'; do
    test "$i" -lt 60; sleep 1; i=$((i+1))
done
cp /etc/unbound/unbound.conf /run/failover-unbound.conf
sed -i 's|tls-cert-bundle: .*|tls-cert-bundle: "/run/failover-ca.pem"|;s|module-config: .*|module-config: "iterator"|' /run/failover-unbound.conf
chmod 644 /run/failover-unbound.conf
mount --bind /run/failover-unbound.conf /etc/unbound/unbound.conf
mount --bind /run/failover-launch /usr/libexec/msd/msd-dns-launch
mkdir -p /run/msd-time
chmod 755 /run/msd-time
touch /run/msd-time/time-known
chmod 644 /run/msd-time/time-known
date -u -s '@APPROXIMATE@'
/usr/sbin/msd-syncfs /data
snapshot() {
    for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
        printf '%s ' "$part"; awk '{print $5, $7}' /sys/class/block/$part/stat
    done
}
snapshot > /run/failover-before
control() { wget -q -O /run/control-result 'http://10.0.2.2:@CONTROL@/'"$1"; }
wait_profile() {
    i=0
    while ! grep -q "^profile=$1$" /run/msd-dns/status || ! grep -q '^available=1$' /run/msd-dns/status; do
        test "$i" -lt 150; sleep 1; i=$((i+1))
    done
    cat /run/msd-dns/status
    test "$(stat -c '%u:%a' /run/msd-dns/forward.conf)" = 0:644
    test "$(grep -c 'forward-addr:' /run/msd-dns/forward.conf)" = 4
}
daemon_pid() { pidof unbound; }
query_cache() {
    for address in 127.0.0.1 ::1; do
        /run/dns-query "$address" cache.example.org > /run/cache-result
        cat /run/cache-result
        grep -q 'rcode=0 .*answers=1' /run/cache-result
        printf 'DNS_PROFILE_QUERY profile=%s address=%s result=ok\n' \
            "$(sed -n 's/^profile=//p' /run/msd-dns/status)" "$address"
    done
}
/etc/init.d/S48msd-dns start
wait_profile quad9-853
/usr/sbin/unbound-checkconf
query_cache
'''

PROBE = SETUP + r'''
before=$(daemon_pid)
control blocked853
wait_profile quad9-8853
test "$before" != "$(daemon_pid)"
query_cache
printf 'DNS_FAILOVER=blocked853:passed\n'
before=$(daemon_pid)
control cloudflare
wait_profile cloudflare-853
test "$before" != "$(daemon_pid)"
query_cache
grep -q 'DNS filtering provider: Cloudflare / DNSのfiltering提供者: Cloudflare' /run/msd-dns/launcher.log
printf 'DNS_FAILOVER=cloudflare:passed\n'
control good
sleep 35
grep -q '^profile=cloudflare-853$' /run/msd-dns/status
wait_profile quad9-853
printf 'DNS_FAILOVER=recovery:passed\n'
for scenario in nxdomain servfail; do
    control "$scenario"
    before=$(daemon_pid)
    sleep 16
    grep -q '^profile=quad9-853$' /run/msd-dns/status
    test "$before" = "$(daemon_pid)"
    printf 'DNS_FAILOVER=%s:no-switch\n' "$scenario"
done
control badcert
wait_profile quad9-8853
printf 'DNS_FAILOVER=badcert:passed\n'
control good
wait_profile quad9-853
control refused
wait_profile quad9-8853
printf 'DNS_FAILOVER=refused:passed\n'
control down
i=0
while ! grep -q '^profile=unavailable$' /run/msd-dns/status; do
    test "$i" -lt 90; sleep 1; i=$((i+1))
done
test -z "$(pidof unbound || :)"
grep -q '^available=0$' /run/msd-dns/status
printf 'DNS_FAILOVER=all-down:passed\n'
control good
wait_profile quad9-853
seen=0
i=0
while test "$seen" -eq 0; do
    test "$i" -lt 30
    for pid in $(pidof msd-dns-launch); do
        if cat /proc/$pid/status > /run/failover-worker &&
            grep -q '^Uid:[[:space:]]*205' /run/failover-worker &&
            { test '@PROBE_SECCOMP@' = 0 || grep -q '^Seccomp:[[:space:]]*2$' /run/failover-worker; }; then
            seen=1
            break
        fi
    done
    sleep 1; i=$((i+1))
done
printf 'DNS_PROBE_STATUS_BEGIN\n'
cat /run/failover-worker
printf 'DNS_PROBE_STATUS_END\n'
printf 'DNS_FAILOVER_PROBE_UID_CAPS=1\n'
/run/dns-unit tamper
pid=$(daemon_pid)
awk '/^Uid:/ {if($2!=205 || $3!=205 || $4!=205 || $5!=205) bad=1; n++}
     /^Cap(Eff|Prm|Bnd|Amb):/ {if($2!="0000000000000400") bad=1; n++}
     /^NoNewPrivs:/ {if($2!=1) bad=1; n++} END {exit bad || n!=6}' /proc/$pid/status
printf 'DNS_FAILOVER_DAEMON_UID_CAPS=1\n'
snapshot > /run/failover-after
cat /run/failover-before /run/failover-after
cmp /run/failover-before /run/failover-after
test "$(stat -c %s /run/msd-dns/launcher.log)" -le 65536
cat /run/msd-dns/launcher.log
printf 'DNS_FAILOVER_ZERO_SD_WRITES=1\nDNS_FAILOVER_DONE=1\n'
'''

SANDBOX_CONTROL = r'''
mkdir -m 700 /run/dns-controls
for file in allowed known; do echo "$file" > "/run/dns-controls/$file"; done
chown -R 205:205 /run/dns-controls
read device < /sys/class/block/mmcblk0/dev
block=/dev/dns-control-block
mknod -m 0400 "$block" b "${device%:*}" "${device#*:}"
trap 'rm -f "$block"' EXIT
chown 205:205 "$block"
/run/dns-unit sandbox-control guest-confined /run/dns-controls "$block"
/run/dns-unit sandbox-control guest-unconfined /run/dns-controls "$block"
printf 'DNS_SANDBOX_CONTROL_DONE=1\n'
'''

RESTART = SETUP + r'''
printf 'DNS_FAILOVER_RESTART_DONE=1\n'
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--slot', choices=('A', 'B'), required=True)
    parser.add_argument('--restart', action='store_true')
    parser.add_argument('--sandbox-control', action='store_true')
    parser.add_argument('--probe-seccomp', action='store_true')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    build = args.build.resolve()
    os.environ['PATH'] = str(build / 'host/bin') + os.pathsep + os.environ['PATH']
    for name in ('fixture', 'bad'):
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(args.out / (name + '.key')), '-out', str(args.out / (name + '.pem')),
                        '-days', '1', '-subj', '/CN=dns.quad9.net', '-addext',
                        'subjectAltName=DNS:dns.quad9.net,DNS:security.cloudflare-dns.com'],
                       check=True, capture_output=True)
    fixture = Fixtures(args.out / 'fixture.pem', args.out / 'fixture.key',
                       args.out / 'bad.pem', args.out / 'bad.key')
    control = fixture.control()
    header = args.out / 'profiles.h'
    names = ['dns.quad9.net', 'dns.quad9.net', 'security.cloudflare-dns.com']
    header.write_text('#define DNS_PROFILE_TABLE {' + ','.join(
        '{"' + name + '",{"10.0.2.2","10.0.2.2","10.0.2.2","10.0.2.2"},' + str(port) + '}'
        for name, port in zip(names, fixture.ports)) + '}\n')
    compiler = str(build / 'host/bin/aarch64-linux-gcc')
    launcher, query, unit = args.out / 'fixture-launch', args.out / 'dns-query', args.out / 'dns-unit'
    subprocess.run([compiler, '-Wall', '-Wextra', '-Werror', '-O2', '-s', '-include', str(header),
                    '-DDNS_CA_BUNDLE="/run/failover-ca.pem"', str(ROOT / 'package/msd-dns/launch.c'),
                    '-o', str(launcher), '-lssl', '-lcrypto'], check=True)
    subprocess.run([compiler, '-Wall', '-Wextra', '-Werror', '-O2', '-s',
                    str(ROOT / 'tests/msd-dns/query.c'), '-o', str(query)], check=True)
    subprocess.run([compiler, '-Wall', '-Wextra', '-Werror', '-O2', '-s',
                    str(ROOT / 'tests/msd-dns/unit.c'), '-o', str(unit), '-lssl', '-lcrypto'], check=True)
    def guest_command(script):
        return script.replace('@CONTROL@', str(control.server_address[1])).replace(
            '@APPROXIMATE@', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))

    command = guest_command(PROBE.replace('@PROBE_SECCOMP@', str(int(args.probe_seccomp))) +
                            (SANDBOX_CONTROL if args.sandbox_control else '') +
                            ('/run/dns-unit probe-seccomp\n' if args.probe_seccomp else ''))
    image = args.out / 'disk.img'
    subprocess.run(['cp', '--sparse=always', str(build / 'images/sdcard.img'), str(image)], check=True)
    with image.open('r+b') as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    boot = module('failover_boot', ROOT / 'board/cardputerzero/qemu/boot-test.py')
    original = boot.serial_helpers
    boot.serial_helpers = lambda: instrument(original(), args.out / 'privacy.json')
    credentials = boot.serial_helpers().Credentials()
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE='0',
               ROOT_DEVICE='/dev/mmcblk0p' + ('5' if args.slot == 'A' else '6'),
               QEMU_EXTRA_APPEND='quiet', QEMU_EXTRA_ARGS=(
                   '-device usb-net,netdev=dns -netdev user,id=dns,restrict=off,ipv4=on,ipv6=on '
                   f'-object filter-dump,id=trace,netdev=dns,queue=all,file={args.out.resolve() / "fresh.pcap"}'))

    def run_guest(session, script):
        session.upload_fixture('/run/failover-ca.pem', (args.out / 'fixture.pem').read_bytes(), '644')
        session.upload_fixture('/run/failover-launch', launcher.read_bytes())
        session.upload_fixture('/run/dns-query', query.read_bytes())
        session.upload_fixture('/run/dns-unit', unit.read_bytes())
        session.admin_commands['failover'] = ('/bin/sh', '-c', script)
        return session.admin('failover', timeout=1800)

    def inspect(session, _qmp):
        text = run_guest(session, command)
        if b'DNS_FAILOVER_DONE=1\r\n' not in text:
            raise ValueError('failover acceptance evidence missing')
        worker = text.split(b'DNS_PROBE_STATUS_BEGIN\r\n')[-1].split(b'DNS_PROBE_STATUS_END\r\n')[0]
        fields = dict(line.split(b':', 1) for line in worker.splitlines() if b':' in line)
        for key in (b'Uid', b'Gid'):
            if fields[key].split() != [b'205'] * 4:
                raise ValueError('probe credentials')
        for key in (b'CapInh', b'CapPrm', b'CapEff', b'CapBnd', b'CapAmb'):
            if int(fields[key].strip(), 16):
                raise ValueError('probe capabilities')
        if fields[b'NoNewPrivs'].strip() != b'1':
            raise ValueError('probe privilege gate')
        if args.probe_seccomp and (fields[b'Seccomp'].strip() != b'2' or
                                  b'DNS_PROBE_SECCOMP_CONTROLS=1\r\n' not in text):
            raise ValueError('probe seccomp controls or runtime filter missing')
        if args.sandbox_control and b'DNS_SANDBOX_CONTROL_DONE=1\r\n' not in text:
            raise ValueError('DNS sandbox control evidence missing')

    def inspect_restart(session, _qmp):
        text = run_guest(session, guest_command(RESTART))
        if b'DNS_FAILOVER_RESTART_DONE=1\r\n' not in text:
            raise ValueError('DNS restart query evidence missing')

    try:
        status, seconds = boot.supervise(args.out / 'fresh.log', args.out / 'fresh.qmp',
            [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)], 2200, 10, env,
            credentials=credentials, fresh=True, inspector=inspect, login_mode='user',
            admin_commands={'failover': ('/bin/sh', '-c', command)}, preserve_evidence=True)
        if not status and args.restart:
            restarted = dict(env, QEMU_EXTRA_ARGS=env['QEMU_EXTRA_ARGS'].replace('fresh.pcap', 'restart.pcap'))
            status, restart_seconds = boot.supervise(
                args.out / 'restart.log', args.out / 'restart.qmp',
                [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)], 1200, 10, restarted,
                credentials=credentials, fresh=False, inspector=inspect_restart, login_mode='user',
                admin_commands={'failover': ('/bin/sh', '-c', guest_command(RESTART))}, preserve_evidence=True)
            print(f'DNS_FAILOVER_RESTART slot={args.slot} status={status} seconds={restart_seconds}', flush=True)
    finally:
        control.shutdown()
        control.server_close()
        fixture.close()
        (args.out / 'events.json').write_text(json.dumps(fixture.events, indent=2) + '\n')
    packets = counts((args.out / 'fresh.pcap').read_bytes())
    (args.out / 'packets.json').write_text(json.dumps(packets, indent=2) + '\n')
    if packets['plaintext53'] or (args.out / 'restart.pcap').exists() and counts(
            (args.out / 'restart.pcap').read_bytes())['plaintext53']:
        status = 1
    cache = {event['profile'] for event in fixture.events if 'query' in event and
             bytes.fromhex(event['query'])[12:31] == b'\x05cache\x07example\x03org\0'}
    if cache != {0, 1, 2}:
        status = 1
    print('DNS_FAILOVER_CACHE_PROVIDERS=' + json.dumps(sorted(cache)), flush=True)
    (args.out / 'result.json').write_text(json.dumps(dict(slot=args.slot, status=status, seconds=seconds,
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        product_launcher_sha256=hashlib.sha256((build / 'target/usr/libexec/msd/msd-dns-launch').read_bytes()).hexdigest(),
        fixture_launcher_sha256=hashlib.sha256(launcher.read_bytes()).hexdigest()), indent=2) + '\n')
    print(f'DNS_FAILOVER_QEMU slot={args.slot} status={status} seconds={seconds} packets={packets}', flush=True)
    raise SystemExit(status)


if __name__ == '__main__':
    main()
