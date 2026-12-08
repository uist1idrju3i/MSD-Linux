#!/usr/bin/env python3
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', required=True, type=Path)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    old = json.loads(args.baseline.read_text())
    target = args.build / 'target'
    sizes = {str(p.relative_to(target)): p.stat().st_size for p in target.rglob('*')
             if p.is_file() and not p.is_symlink()}
    assert not any('python' in p.lower() for p in sizes)
    assert not (target / 'usr/bin/ntpq').exists()
    assert not (target / 'etc/init.d/S49ntpd').exists()
    def image_file(name):
        return subprocess.check_output([str(args.build / 'host/bin/unsquashfs'), '-cat',
                                        str(args.build / 'images/rootfs.squashfs'), name])
    entries = [line.split(':') for line in image_file('etc/passwd').decode().splitlines()]
    account = next(e for e in entries if e[0] == 'ntp')
    assert account[2:4] == ['204', '204'] and account[5:7] == ['/', '/bin/false']
    assert sum(e[2] == '204' for e in entries) == 1
    password = next(line.split(':')[1] for line in image_file('etc/shadow').decode().splitlines()
                    if line.startswith('ntp:'))
    assert password.startswith(('*', '!'))
    assert (ROOT / 'package/msd-time/launch.c').read_bytes() == (args.build / 'build/msd-time-1/launch.c').read_bytes()
    assert (ROOT / 'board/cardputerzero/rootfs-overlay/etc/msd-time.conf').read_bytes() == (target / 'etc/msd-time.conf').read_bytes()
    images = {}
    for name in ('Image', 'sdcard.img', 'rootfs.squashfs'):
        path = args.build / 'images' / name
        images[name] = dict(bytes=path.stat().st_size, sha256=digest(path),
                            delta_bytes=path.stat().st_size - old['images'][name]['bytes'])
    ntpd = subprocess.check_output([str(args.build / 'host/bin/unsquashfs'), '-cat',
                                   str(args.build / 'images/rootfs.squashfs'), 'usr/sbin/ntpd'])
    assert hashlib.sha256(ntpd).hexdigest() == digest(target / 'usr/sbin/ntpd')
    files = list((ROOT / 'package/msd-time').glob('*')) + list((ROOT / 'package/msd-ntpsec').glob('*'))
    files += list((ROOT / 'tests/msd-time').glob('*'))
    files += [ROOT / 'board/cardputerzero/linux.fragment', ROOT / 'configs/msd_cardputerzero_defconfig',
              ROOT / 'board/cardputerzero/users.txt', ROOT / 'board/cardputerzero/rootfs-overlay/etc/msd-time.conf',
              ROOT / 'board/cardputerzero/rootfs-overlay/etc/init.d/S47msd-time']
    metadata = dict(images=images, target_bytes=sum(sizes.values()),
                    target_delta_bytes=sum(sizes.values()) - sum(old['target_files'].values()),
                    target_files=sizes, target_python_files=0, ntpq_installed=False,
                    ntp_account_locked=True, uid_gid=204, ntpd_image_matches_target=True,
                    source_sha256={str(p.relative_to(ROOT)): digest(p) for p in files if p.is_file()},
                    versions={name: subprocess.check_output(command, text=True, stderr=subprocess.STDOUT).splitlines()[0]
                              for name, command in {
                                  'qemu': ['qemu-system-aarch64', '--version'],
                                  'gcc': [str(args.build / 'host/bin/aarch64-linux-gcc'), '--version'],
                              }.items()})
    args.out.write_text(json.dumps(metadata, indent=2) + '\n')
    print('TARGET_NTP_UID_GID_204_LOCKED=1')
    print('TARGET_PYTHON_FILES=0 NTPQ_INSTALLED=0')
    print('NTPD_BUILT_SOURCE_AND_IMAGE_MATCH=1')
    print('ROOTFS_SQUASHFS_DELTA_BYTES=' + str(images['rootfs.squashfs']['delta_bytes']))


if __name__ == '__main__':
    main()
