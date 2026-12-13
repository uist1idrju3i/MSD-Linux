#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess

import qemu


COMMAND = r'''
set -eu
trap 'status=$?; if test "$status" -ne 0; then date -u; ls -ln /run/msd-time /run/msd-dns; cat /run/msd-time/launcher.log /run/msd-dns/launcher.log; fi; exit "$status"' EXIT
@HASHES@
/etc/init.d/S48msd-dns stop
/etc/init.d/S47msd-time stop
rm -f /run/msd-time/time-known
date -u -s '1971-01-01 00:00:00'
/etc/init.d/S47msd-time start
test ! -e /run/msd-time/time-known
/etc/init.d/S48msd-dns start
date -u -s '@NOW@'
i=0
while test ! -f /run/msd-time/time-known; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
test "$(stat -c '%u:%a' /run/msd-time/time-known)" = 0:600
i=0
while ! start-stop-daemon -K -t -q -x /usr/sbin/unbound -u msd-dns; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
if grep -q 'time change notification:' /run/msd-time/launcher.log; then exit 1; fi
unbound-checkconf /etc/unbound/unbound.conf
printf 'TIME_CANCEL_TIME_KNOWN_DNS_STARTED=1
'
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--boots', type=int, default=10)
    args = parser.parse_args()
    if args.boots < 10:
        parser.error('at least 10 boots required')
    args.out.mkdir(parents=True, exist_ok=False)
    build = args.build.resolve()
    expected = {}
    for name in ('usr/libexec/msd/msd-time-launch', 'usr/libexec/msd/msd-dns-launch', 'bin/busybox'):
        expected[name] = hashlib.sha256((build / 'target' / name).read_bytes()).hexdigest()
    hashes = '\n'.join(f"printf '{digest}  /{name}\\n' | sha256sum -c -" for name, digest in expected.items())
    image = args.out / 'disk.img'
    subprocess.run(['cp', '--sparse=always', '--', str(build / 'images/sdcard.img'), str(image)], check=True)
    with image.open('r+b') as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    boot = qemu.module('time_cancel_boot', qemu.ROOT / 'board/cardputerzero/qemu/boot-test.py')
    original = boot.serial_helpers
    boot.serial_helpers = lambda: qemu.instrument(original(), args.out / 'privacy.json')
    credentials = boot.serial_helpers().Credentials()
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE='0',
               ROOT_DEVICE='/dev/mmcblk0p5', QEMU_EXTRA_APPEND='quiet',
               QEMU_EXTRA_ARGS='-device usb-net,netdev=time -netdev user,id=time,restrict=off,ipv4=on,ipv6=on')
    results = []
    for number in range(args.boots):
        phase = 'fresh' if number == 0 else f'restart-{number:02d}'
        command = COMMAND.replace('@HASHES@', hashes).replace(
            '@NOW@', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))

        def inspect(session, _qmp):
            output = session.admin('time-cancel', timeout=150)
            if b'TIME_CANCEL_TIME_KNOWN_DNS_STARTED=1\r\n' not in output:
                raise ValueError('time cancellation evidence missing')

        status, seconds = boot.supervise(
            args.out / f'{phase}.log', args.out / f'{phase}.qmp',
            [str(qemu.ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
            1500, 10, env, credentials=credentials, fresh=number == 0,
            inspector=inspect, login_mode='user', preserve_evidence=True,
            admin_commands={'time-cancel': ('/bin/sh', '-c', command)})
        results.append(dict(phase=phase, status=status, seconds=seconds))
        (args.out / 'results.json').write_text(json.dumps(dict(
            expected_hashes=expected, results=results), indent=2) + '\n')
        print(f'TIME_CANCEL_QEMU phase={phase} status={status} seconds={seconds}', flush=True)
        if status:
            raise SystemExit(status)
    print(f'TIME_CANCEL_QEMU boots={len(results)} status=0', flush=True)


if __name__ == '__main__':
    main()
