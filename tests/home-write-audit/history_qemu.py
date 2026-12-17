#!/usr/bin/env python3
"""Fresh-image history policy acceptance; periodic observer writes RAM only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from qemu import ROOT, HERE, module, login_user, split_sudo_prompt
from first_qemu import auth_source

PRODUCT = (
    'usr/libexec/msd/ash-history.sh',
    'etc/profile.d/msd-ash-history.sh',
    'etc/init.d/S05msd-ash-history',
)


def marked_command(text, marker):
    split = len(marker) // 2
    return text + "; printf '\\n%s:%s\\n' '" + marker[:split] + "''" + marker[split:] + "' \"$?\""


def interactive_child(session, command, entry, body, sudo_prompt=None):
    session.receive(b'$ ', 60)
    session._send(entry)
    if sudo_prompt is not None:
        session.receive(sudo_prompt, 30)
        session._send(session.capture.credentials.password)
    session.receive(b'$ ', 60)
    command(body)
    session.receive(b'$ ', 60)
    session._send(b'exit')
    session.receive(b'$ ', 60)


def prepare(build, out):
    root = out / 'root'
    subprocess.run([build / 'host/bin/unsquashfs', '-no-progress', '-no-xattrs',
                    '-d', root, build / 'images/rootfs.squashfs'], check=True)
    for name in PRODUCT:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'board/cardputerzero/rootfs-overlay' / name, target)
    observer = root / 'usr/libexec/msd/t59-first-observer'
    shutil.copy2(HERE / 'first-observer.sh', observer)
    observer.chmod(0o755)
    init = root / 'etc/init.d/S01t59-history-observer'
    init.write_text('#!/bin/sh\n/usr/libexec/msd/t59-first-observer run </dev/null >/run/t59-history-observer.log 2>&1 &\n')
    init.chmod(0o755)
    source = ROOT / 'package/msd-data-unlock'
    copied = out / 'auth'
    shutil.copytree(source, copied)
    (copied / 'auth-main.c').write_text(auth_source((source / 'auth-main.c').read_text()))
    for binary, names, flags, library in (
        ('msd-auth', ('auth-main.c', 'auth-state.c', 'terminal.c', 'unlock.c'), [], '-lcrypt'),
        ('msd-data-boot', ('boot-main.c', 'boot.c', 'terminal.c', 'unlock.c'),
         ['-DMSD_DATA_INITIAL_BYTES=536870912ULL'], '-lcryptsetup'),
        ('msd-data-unlock', ('main.c', 'unlock.c', 'terminal.c', 'crypt-backend.c'), [], '-lcryptsetup'),
    ):
        subprocess.run([build / 'host/bin/aarch64-linux-gcc', '-Os', '-Wall', '-Wextra', '-Werror',
                        '-pthread', *flags, '-o', root / 'usr/sbin' / binary,
                        *[copied / name for name in names], library], check=True)
    squash = out / 'instrumented.squashfs'
    tool = build / 'host/bin/mksquashfs.orig'
    if not tool.exists():
        tool = build / 'host/bin/mksquashfs'
    subprocess.run([tool, root, squash, '-noappend', '-all-root', '-comp', 'zstd', '-b', '131072',
                    '-no-progress', '-processors', '2'], check=True)
    disk = out / 'disk.img'
    subprocess.run(['cp', '--sparse=always', build / 'images/sdcard.img', disk], check=True)
    external = module('history_external', ROOT / 'board/cardputerzero/tools/bench/rauc-writer-external.py')
    parts = external.partitions(disk)
    with disk.open('r+b') as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
        for number in (5, 6):
            if squash.stat().st_size > parts[number]['size'] * 512:
                raise ValueError('partition overflow')
            stream.seek(parts[number]['start'] * 512)
            with squash.open('rb') as incoming:
                shutil.copyfileobj(incoming, stream)
    inputs = [Path(__file__).resolve(), HERE / 'first-observer.sh', build / 'images/Image',
              build / 'images/rootfs.squashfs', squash, *[root / name for name in PRODUCT],
              *sorted(copied.glob('*.[ch]'))]
    inputs.extend(root / 'usr/sbin' / name for name in ('msd-auth', 'msd-data-boot', 'msd-data-unlock'))
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    (out / 'inputs.json').write_text(json.dumps({'sha256': hashes}, indent=2) + '\n')
    return disk


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    build, out = args.build.resolve(), args.out.resolve()
    disk = prepare(build, out)
    boot = module('history_boot', ROOT / 'board/cardputerzero/qemu/boot-test.py')
    serial = boot.serial_helpers()
    original = serial.Session

    class Session(original):
        def _send(self, value):
            value = split_sudo_prompt(value, serial.SUDO_PROMPT)
            if value.startswith(b'sudo -k -p '):
                value = re.sub(rb'MSD_SUDO_[a-f0-9]{24}',
                               lambda match: match[0][:18] + b"''" + match[0][18:], value)
            super()._send(value)

        def login(self, mode, timeout=30, prompt_seen=False):
            if not self.fresh:
                self.account_setup_done = True
            login_user(self, mode, timeout, prompt_seen)

        def verify_busybox_auth(self, timeout=30):
            pass

        def require_sudo_password(self, timeout=30):
            pass

        def admin(self, operation, timeout=30):
            if operation not in ('history-collect', 'history-sync', 'history-before-empty', 'history-after-empty'):
                return b''
            return super().admin(operation, timeout)

    serial.Session = Session
    boot.serial_helpers = lambda: serial
    credentials = serial.Credentials()
    points = []

    def inspect(session, _socket):
        number = 0

        def command(text):
            nonlocal number
            number += 1
            marker = f'T59H_CMD_{number}'
            start = len(session.text)
            session._send(marked_command(text, marker).encode())
            session.receive(('\r\n' + marker + ':').encode(), 120)
            session.receive(b'\n', 10)
            statuses = re.findall(rb'\r?\n' + marker.encode() + rb':(\d+)\r?\n', session.text[start:])
            if statuses != [b'0']:
                raise ValueError('command failed: ' + marker)
            return session.text[start:]

        def point(label):
            text = command("read -r u rest < /proc/uptime; "
                "read -r a b c d e f p rest < /sys/class/block/mmcblk0p7/stat; "
                "read -r a b c d e f m rest < /sys/class/block/dm-0/stat; "
                f"printf '\\nT59H_POINT phase={label} uptime=%s p7=%s dm0=%s\\n' \"$u\" \"$p\" \"$m\"")
            matches = re.findall(rb'\r?\nT59H_POINT phase=(\S+) uptime=([\d.]+) p7=(\d+) dm0=(\d+)\r?\n', text)
            if len(matches) != 1:
                raise ValueError('missing counter point')
            phase, uptime, p7, dm = matches[0]
            points.append(dict(boot='fresh' if session.fresh else 'reboot', phase=phase.decode(),
                               uptime=float(uptime), p7=int(p7), dm0=int(dm)))

        def child(entry, body, sudo=False):
            interactive_child(session, command, entry, body, serial.SUDO_PROMPT if sudo else None)

        command("test \"$HISTFILE\" = /run/msd-ash-history/1000/history && "
                "printf 'T59H_ENV HOME=%s HISTFILE=%s\\n' \"$HOME\" \"$HISTFILE\"; "
                "stat -c 'T59H_PATH %n %u %a' /run /run/msd-ash-history /run/msd-ash-history/1000; "
                "cat /proc/mounts")
        if session.fresh:
            command('test ! -e "$HISTFILE" && test ! -e "$HOME/.ash_history"')
        else:
            command('test ! -e "$HISTFILE" && test -f "$HOME/.ash_history" && '
                    "printf 'T59H_REBOOT_RAM_ABSENT_DATA_RETAINED\\n'")
        point('login')
        command('sleep 40')
        point('idle')
        if not session.fresh:
            session.admin('history-collect', 90)
            return
        command("printf 'T59_RAM_SENTINEL\\n'; printf 'SUB=%s\\n' \"$(printf probe)\"")
        command('sleep 40')
        point('substitution')
        child(b'/bin/sh', 'test "$HISTFILE" = /run/msd-ash-history/1000/history && '
              "printf 'T59H_INHERITED=%s SUB=%s\\n' \"$HISTFILE\" \"$(printf child)\"")
        command('sleep 40')
        point('inherited')
        child(b"sudo -k -p '" + serial.SUDO_PROMPT + b"' /bin/sh",
              'test "$(id -u)" = 0 && test "$HOME" = /root && test "$HISTFILE" = /root/.ash_history && '
              "printf 'T59H_ROOT HOME=%s HISTFILE=%s SUB=%s\\n' \"$HOME\" \"$HISTFILE\" \"$(printf root)\"", sudo=True)
        command('sleep 40')
        point('sudo')
        session.admin('history-before-empty', 90)
        child(b"HISTFILE='' /bin/sh", 'test "${HISTFILE+x}" = x && test -z "$HISTFILE" && '
              "printf 'T59_EMPTY_SENTINEL SUB=%s\\n' \"$(printf empty)\"")
        session.admin('history-after-empty', 90)
        command("printf 'T59H_EMPTY_NO_HISTORY_FILE\\n'")
        command('sleep 40')
        point('empty')
        session._send(b'exit')
        session.receive(b'login:', 60)
        session.login_mode = None
        session.login('user', 60, prompt_seen=True)
        command("grep -q T59_RAM_SENTINEL \"$HISTFILE\" && printf 'T59H_SAME_BOOT_RETAINED\\n'")
        command('sleep 40')
        point('logout-login')
        session.admin('history-sync', 90)
        point('diagnostic-sync')
        command('test ! -e "$HOME/.ash_history"')
        child(b'env -i HOME=/data/home/muromi PATH=/bin:/usr/bin:/sbin:/usr/sbin /bin/sh',
              'test "$HISTFILE" = /data/home/muromi/.ash_history && '
              "printf 'T59_RESIDUAL_SENTINEL SUB=%s\\n' \"$(printf residual)\"")
        command('sleep 40; test -s "$HOME/.ash_history" && '
                "printf 'T59H_RESIDUAL_DATA_HISTORY\\n'")
        point('cleared-environment')
        session.admin('history-sync', 90)
        point('residual-sync')
        session.admin('history-collect', 90)

    environment = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE='0',
                       ROOT_DEVICE='/dev/mmcblk0p5', QEMU_EXTRA_APPEND='quiet')
    results = []
    for fresh, name in ((True, 'fresh'), (False, 'reboot')):
        status, seconds = boot.supervise(out / f'{name}.log', out / f'{name}.qmp',
            [str(ROOT / 'board/cardputerzero/qemu/run-qemu.sh'), str(disk)], 2400, 10, environment,
            credentials=credentials, fresh=fresh, inspector=inspect, login_mode='user', preserve_evidence=True,
            admin_commands={
                'history-sync': ('/usr/sbin/msd-syncfs', '/data'),
                'history-before-empty': ('/bin/sh', '-c',
                    'find /data /root /tmp /run -name "*history*" -type f -exec stat -c "%n %s" {} \\; '
                    '| sort > /run/t59-first/before-empty'),
                'history-after-empty': ('/bin/sh', '-c',
                    'find /data /root /tmp /run -name "*history*" -type f -exec stat -c "%n %s" {} \\; '
                    '| sort > /run/t59-first/after-empty; '
                    'cmp /run/t59-first/before-empty /run/t59-first/after-empty'),
                'history-collect': ('/bin/sh', '-c', 'cat /run/t59-first/samples; '
                    'find /data -xdev -exec stat -c "T59H_FILE %n %s %Y" {} \\;'),
            })
        results.append(dict(boot=name, status=status, seconds=seconds))
        (out / 'result.json').write_text(json.dumps(dict(results=results, points=points), indent=2) + '\n')
        print(f'T59H_QEMU boot={name} status={status} seconds={seconds}', flush=True)
        if status:
            raise SystemExit(status)
    for boot_name in ('fresh', 'reboot'):
        samples = [p for p in points if p['boot'] == boot_name]
        baseline = samples[0]
        for sample in samples[1:]:
            if sample['phase'] not in ('cleared-environment', 'residual-sync'):
                if any(sample[key] != baseline[key] for key in ('p7', 'dm0')):
                    raise ValueError('unexpected persistent write: ' + str(sample))
    print('T59H_ACCEPTANCE=PASS', flush=True)


if __name__ == '__main__':
    main()
