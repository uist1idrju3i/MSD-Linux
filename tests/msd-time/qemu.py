#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/msd-network'))
from capture_diagnostics import instrument


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


PROBE = r'''
set -eu
id ntp
test ! -e /usr/bin/python3
test ! -e /usr/bin/ntpq
test ! -e /etc/init.d/S49ntpd
test ! -e /dev/rtc0
awk '$5=="/etc/msd-time.conf" && $6 ~ /(^|,)ro(,|$)/ {found=1} END {exit !found}' /proc/self/mountinfo
start-stop-daemon -K -t -q -x /usr/libexec/msd/msd-time-launch
for executable in /proc/[0-9]*/exe; do
    if [ "$(readlink "$executable")" = /usr/libexec/msd/msd-time-launch ]; then
        process=${executable%/exe}
        printf 'NTS_MONITOR_SCAN uptime=%s pid=%s\n' "$(cut -d' ' -f1 /proc/uptime)" "${process##*/}"
        cat "$process/stat" "$process/status"
        ls -l "$process/fd"
    fi
done
if start-stop-daemon -K -t -q -x /usr/sbin/ntpd; then exit 1; fi
printf 'NTS_RTC_ABSENT_WAIT=1\n'
modprobe cdc_ether
i=0
while ! ip -4 addr show usb0 | grep -q 'inet 10.0.2.'; do
    test "$i" -lt 60
    sleep 1
    i=$((i+1))
done
cat /run/resolv.conf
/usr/sbin/msd-syncfs /data
for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
    printf '%s ' "$part"
    awk '{print $5, $7}' /sys/class/block/$part/stat
done > /run/nts-writes-before
date -u -s '@APPROXIMATE@'
wait_ntpd() {
    i=0
    while ! start-stop-daemon -K -t -q -x /usr/sbin/ntpd -u ntp; do
        if [ "$i" -ge 30 ]; then
            printf 'NTS_FAILURE phase=daemon-start\n'
            cat /run/msd-time/launcher.log /run/msd-time/ntp/ntpd.log || :
            return 1
        fi
        sleep 1
        i=$((i+1))
    done
}
wait_ntpd
i=0
while ! grep -q '^available=1$' /run/msd-dns/status 2>/dev/null && [ "$i" -lt 90 ]; do
    sleep 1
    i=$((i+1))
done
if grep -q '^available=1$' /run/msd-dns/status 2>/dev/null; then
    printf 'NTS_DNS_READY=1 uptime=%s\n' "$(cut -d' ' -f1 /proc/uptime)"
    cat /run/msd-dns/status /run/msd-time/ntp/ntpd.log
    if grep -q 'DNS error trying to contact' /run/msd-time/ntp/ntpd.log; then
        printf 'NTS_RETRY phase=dns-ready\n'
        mv /run/msd-time/ntp/ntpd.log /run/nts-before-dns.log
        /etc/init.d/S47msd-time restart
        wait_ntpd
    fi
else
    printf 'NTS_DNS_READY=0 uptime=%s\n' "$(cut -d' ' -f1 /proc/uptime)"
    cat /run/msd-dns/status /run/msd-dns/launcher.log || :
fi
pid=$(cat /run/msd-time/ntpd.pid)
printf 'NTS_DAEMON_SCAN uptime=%s pid=%s\n' "$(cut -d' ' -f1 /proc/uptime)" "$pid"
cat "/proc/$pid/stat"
ls -l "/proc/$pid/fd"
cat /proc/$pid/status
awk '/^Uid:/ {if($2!=204 || $3!=204 || $4!=204 || $5!=204) bad=1; n++}
     /^Gid:/ {if($2!=204 || $3!=204 || $4!=204 || $5!=204) bad=1; n++}
     /^Groups:/ {for(i=2;i<=NF;i++) if($i!=204) bad=1; n++}
     /^CapEff:/ {if($2!="0000000002000400") bad=1; n++}
     /^CapPrm:/ {if($2!="0000000002000400") bad=1; n++}
     /^CapBnd:/ {if(want!="any" && $2!=want) bad=1; n++}
     /^CapAmb:/ {if($2!="0000000000000000") bad=1; n++}
     /^NoNewPrivs:/ {if($2!=1) bad=1; n++}
     /^Seccomp:/ {if($2!=2) bad=1; n++}
     END {exit bad || n!=9}' want=@CAP_BND@ /proc/$pid/status
cat /run/msd-time/launcher.log
cat /run/msd-time/ntp/ntpd.log
synced=0
i=0
while [ "$i" -lt 120 ]; do
    if /run/nts-query > /run/nts-status && grep -q 'STA_UNSYNC=0' /run/nts-status; then synced=1; break; fi
    sleep 5
    i=$((i+1))
done
cat /run/nts-status
printf 'NTS_QEMU_SYNCHRONIZED=%s\n' "$synced"
if [ "$synced" -eq 0 ]; then
    printf 'NTS_UNCONFIRMED phase=upstream-sync\n'
fi
cat /run/msd-time/ntp/ntpd.log
test "$(awk '/Max file size/ {print $4 ":" $5}' /proc/$pid/limits)" = 65536:65536
awk '$3=="squashfs" && $4 ~ /(^|,)ro(,|$)/ {found=1} END {exit !found}' /proc/mounts
for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
    printf '%s ' "$part"
    awk '{print $5, $7}' /sys/class/block/$part/stat
done > /run/nts-writes-after
cat /run/nts-writes-before /run/nts-writes-after
cmp /run/nts-writes-before /run/nts-writes-after
printf 'NTS_CREDS_AND_ZERO_SD_WRITES=1\n'
'''

BLOCKED = r'''
set -eu
test -e /run/msd-firewall/blocked
if /usr/libexec/msd/msd-firewall check; then exit 1; fi
if start-stop-daemon -K -t -q -x /usr/libexec/msd/msd-time-launch; then exit 1; fi
if start-stop-daemon -K -t -q -x /usr/sbin/ntpd; then exit 1; fi
/etc/init.d/S47msd-time start
if start-stop-daemon -K -t -q -x /usr/libexec/msd/msd-time-launch; then exit 1; fi
if start-stop-daemon -K -t -q -x /usr/sbin/ntpd; then exit 1; fi
printf 'NTS_FIREWALL_REFUSED=1\n'
'''

NO_LANDLOCK = r'''
set -eu
if grep -qw landlock /sys/kernel/security/lsm; then exit 1; fi
if start-stop-daemon -K -t -q -x /usr/libexec/msd/msd-time-launch ||
   start-stop-daemon -K -t -q -x /usr/sbin/ntpd; then exit 1; fi
if /etc/init.d/S47msd-time start >/run/nts-no-landlock 2>&1; then exit 1; fi
cat /run/nts-no-landlock
grep -q 'NTS isolation failed' /run/nts-no-landlock
printf 'NTS_LANDLOCK_REFUSED=1\n'
'''

SANDBOX_CONTROL = r'''
mkdir /run/nts-allowed /run/nts-denied
printf 'known\n' > /run/nts-denied/known
chown 204:204 /run/nts-allowed /run/nts-denied /run/nts-denied/known
/run/nts-sandbox confined /run/nts-allowed /run/nts-denied
/run/nts-sandbox unconfined /run/nts-allowed /run/nts-denied
printf 'NTS_SANDBOX_CONTROL=1\n'
'''


def trace_probe(probe, seconds, port, digest):
    if seconds < 0 or seconds % 30:
        raise ValueError('trace duration must be a nonnegative multiple of 30')
    if port is not None:
        install = ('wget -q -O /run/trace-ntpd http://10.0.2.2:' + str(port) + '/ntpd\n'
                   'printf "' + digest + '  /run/trace-ntpd\\n" | sha256sum -c -\n'
                   'chmod 755 /run/trace-ntpd\n'
                   'sha256sum /usr/sbin/ntpd\n'
                   'mount --bind /run/trace-ntpd /usr/sbin/ntpd\n'
                   'sha256sum /usr/sbin/ntpd\n')
        probe = probe.replace("date -u -s '@APPROXIMATE@'", install + "date -u -s '@APPROXIMATE@'")
    start = probe.index('\nsynced=0\n')
    end = probe.index('\ntest "$(awk', start)
    observation = r'''
synced=0
elapsed=0
while :; do
    printf '\nNTS_TRACE_SAMPLE elapsed=%s\n' "$elapsed"
    /run/nts-query --trace > /run/nts-status || :
    cat /run/nts-status
    if grep -q 'STA_UNSYNC=0' /run/nts-status; then synced=1; fi
    if [ -f /run/msd-time/ntp/drift ]; then
        printf 'NTP_DRIFT_PRESENT=1 '
        cat /run/msd-time/ntp/drift
    else
        printf 'NTP_DRIFT_PRESENT=0\n'
    fi
    [ "$elapsed" -ge @SECONDS@ ] && break
    sleep 30
    elapsed=$((elapsed+30))
done
printf 'NTS_QEMU_SYNCHRONIZED=%s\n' "$synced"
cat /run/msd-time/ntp/ntpd.log
printf 'NTS_TRACE_KERNEL_LOG\n'
dmesg | grep -Ei 'landlock|audit.*(ntpd|msd-time)|seccomp.*(ntpd|msd-time)' || :
'''
    return probe[:start] + observation.replace('@SECONDS@', str(seconds)) + probe[end:]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--slot', choices=('A', 'B'), required=True)
    faults = parser.add_mutually_exclusive_group()
    faults.add_argument('--broken', action='store_true')
    faults.add_argument('--no-landlock', action='store_true')
    parser.add_argument('--expect-reduced-bounding', action='store_true')
    parser.add_argument('--sandbox-control', action='store_true')
    parser.add_argument('--fresh-only', action='store_true')
    parser.add_argument('--prepare-fault', type=Path)
    parser.add_argument('--trace', action='store_true')
    parser.add_argument('--trace-ntpd', type=Path)
    parser.add_argument('--trace-seconds', type=int, default=1200)
    parser.add_argument('--fresh-trace-seconds', type=int, default=180)
    args = parser.parse_args()
    if args.trace_ntpd and not args.trace:
        parser.error('--trace-ntpd requires --trace')
    if args.sandbox_control and (args.broken or args.no_landlock):
        parser.error('--sandbox-control requires normal boot')
    port, binary_digest = None, None
    if args.trace_ntpd:
        binary = args.trace_ntpd.read_bytes()
        binary_digest = hashlib.sha256(binary).hexdigest()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != '/ntpd':
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(len(binary)))
                self.end_headers()
                self.wfile.write(binary)

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        port = server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ['PATH'] = str(args.build.resolve() / 'host/bin') + os.pathsep + os.environ['PATH']
    source = args.build.resolve() / 'images/sdcard.img'
    if args.prepare_fault:
        firewall = module('time_firewall_qemu', ROOT / 'tests/msd-firewall/qemu.py')
        firewall.prepare_fault(source, args.prepare_fault, args.out)
        return
    args.out.mkdir(parents=True, exist_ok=False)
    image = args.out / 'disk.img'
    if args.broken:
        subprocess.run(['fakeroot', sys.executable, str(Path(__file__).resolve()), '--build',
                        str(args.build), '--out', str(args.out), '--slot', args.slot,
                        '--prepare-fault', str(image)], check=True)
    else:
        shutil.copyfile(source, image)
    with image.open('r+b') as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    boot = module('time_boot', ROOT / 'board/cardputerzero/qemu/boot-test.py')
    serial_helpers = boot.serial_helpers
    boot.serial_helpers = lambda: instrument(serial_helpers(), args.out / 'privacy.json')
    credentials = boot.serial_helpers().Credentials()
    env = dict(os.environ, OUTPUT_DIR=str(args.build.resolve()), QEMU_COPY_IMAGE='0',
               ROOT_DEVICE='/dev/mmcblk0p' + ('5' if args.slot == 'A' else '6'), QEMU_EXTRA_APPEND='quiet')
    if args.no_landlock:
        env['QEMU_EXTRA_APPEND'] += ' lsm=capability,yama,bpf'
    query = args.out / 'nts-query'
    gcc = [str(args.build.resolve() / 'host/bin/aarch64-linux-gcc'),
           '-Wall', '-Wextra', '-Werror', '-O2', '-s']
    subprocess.run([*gcc, str(ROOT / 'tests/msd-time/query.c'), '-o', str(query)], check=True)
    sandbox = args.out / 'nts-sandbox'
    if args.sandbox_control:
        subprocess.run([*gcc, str(ROOT / 'tests/msd-time/sandbox.c'), '-o', str(sandbox)], check=True)
    results = []
    expected = (b'NTS_FIREWALL_REFUSED=1' if args.broken else
                b'NTS_LANDLOCK_REFUSED=1' if args.no_landlock else b'NTS_CREDS_AND_ZERO_SD_WRITES=1')
    for phase, fresh in (('fresh', True), ('restart', False)):
        if args.fresh_only and not fresh:
            break
        bound = '0000000002000400' if args.expect_reduced_bounding else 'any'
        command = BLOCKED if args.broken else NO_LANDLOCK if args.no_landlock else PROBE
        if args.sandbox_control and fresh:
            command = command.replace('\nset -eu\n', '\nset -eu\n' + SANDBOX_CONTROL, 1)
        trace_seconds = 0
        if args.trace and not (args.broken or args.no_landlock):
            trace_seconds = args.fresh_trace_seconds if fresh else args.trace_seconds
            command = trace_probe(command, trace_seconds, port, binary_digest)
        observations = {}

        def inspect(session, _qmp):
            if not (args.broken or args.no_landlock):
                session.upload_fixture('/run/nts-query', query.read_bytes())
            if args.sandbox_control and fresh:
                session.upload_fixture('/run/nts-sandbox', sandbox.read_bytes())
            session.admin_commands['time-evidence'] = ('/bin/sh', '-c', command.replace(
                '@CAP_BND@', bound).replace(
                '@APPROXIMATE@', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')))
            timeout = max(1000, trace_seconds + 360)
            text = session.admin('time-evidence', timeout=timeout)
            if expected + b'\r\n' not in text:
                raise ValueError('NTS evidence missing')
            if args.sandbox_control and fresh and b'NTS_SANDBOX_CONTROL=1\r\n' not in text:
                raise ValueError('NTS sandbox control evidence missing')
            observations['synchronized'] = b'NTS_QEMU_SYNCHRONIZED=1\r\n' in text

        env['QEMU_EXTRA_ARGS'] = ('-device usb-net,netdev=nts '
                                  '-netdev user,id=nts,restrict=off,ipv4=on,ipv6=on '
                                  f'-object filter-dump,id=trace,netdev=nts,queue=all,file={args.out.resolve() / (phase + ".pcap")}')
        result, seconds = boot.supervise(
            args.out / (phase + '.log'), args.out / (phase + '.qmp'),
            [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
            2000 + trace_seconds, 10, env,
            credentials=credentials, fresh=fresh, inspector=inspect,
            login_mode='user', admin_commands={'time-evidence': ('/bin/sh', '-c', command)},
            preserve_evidence=True)
        results.append(dict(phase=phase, status=result, seconds=seconds, **observations))
        (args.out / 'result.json').write_text(json.dumps(dict(slot=args.slot, broken=args.broken,
              no_landlock=args.no_landlock, reduced_bounding=args.expect_reduced_bounding, phases=results,
              runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), indent=2) + '\n')
        print(f'NTS_QEMU slot={args.slot} broken={args.broken} phase={phase} status={result} seconds={seconds}', flush=True)
        if result:
            raise SystemExit(result)


if __name__ == '__main__':
    main()
