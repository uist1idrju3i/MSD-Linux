#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/msd-network'))
from capture_diagnostics import instrument


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--restarts', type=int, default=20)
    args = parser.parse_args()
    if args.restarts < 20:
        parser.error('at least 20 restarts required')
    args.out.mkdir(parents=True, exist_ok=False)
    build, out = args.build.resolve(), args.out.resolve()
    expected = hashlib.sha256((build / 'target/bin/busybox').read_bytes()).hexdigest().encode()
    image = out / 'disk.img'
    subprocess.run(['cp', '--sparse=always', '--', str(build / 'images/sdcard.img'),
                    str(image)], check=True)
    with image.open('r+b') as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    spec = importlib.util.spec_from_file_location(
        'noecho_boot', ROOT / 'board/cardputerzero/qemu/boot-test.py')
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    original_serial = boot.serial_helpers
    boot.serial_helpers = lambda: instrument(original_serial(), out / 'privacy.json')
    credentials = boot.serial_helpers().Credentials()
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE='0',
               ROOT_DEVICE='/dev/mmcblk0p5', QEMU_EXTRA_APPEND='quiet',
               QEMU_EXTRA_ARGS='-device usb-net,netdev=dns -netdev user,id=dns,restrict=off,ipv4=on,ipv6=on')

    def inspect(session, _qmp):
        text = session.admin('noecho-binary')
        if expected + b'  /bin/busybox' not in text:
            raise ValueError('guest BusyBox hash differs from target')

    results = []
    for number in range(args.restarts + 1):
        name = 'fresh' if number == 0 else f'restart-{number:02d}'
        status, seconds = boot.supervise(
            out / (name + '.log'), out / (name + '.qmp'),
            [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(image)],
            1200, 10, env, credentials=credentials, fresh=number == 0,
            login_mode='user', inspector=inspect,
            admin_commands={'noecho-binary': ('/usr/bin/sha256sum', '/bin/busybox')},
            preserve_evidence=True)
        results.append(dict(phase=name, status=status, seconds=seconds))
        (out / 'results.json').write_text(json.dumps(results, indent=2) + '\n')
        print(f'NOECHO_QEMU phase={name} status={status} seconds={seconds}', flush=True)
        if status:
            raise SystemExit(status)
    print(f'NOECHO_QEMU restarts={args.restarts} password_echo=0 status=0', flush=True)


if __name__ == '__main__':
    main()
