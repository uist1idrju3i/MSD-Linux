#!/usr/bin/env python3
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    if args.archive.exists():
        raise FileExistsError(args.archive)
    results = list(args.work.glob('qemu-*/result.json'))
    passed = {json.loads(path.read_text())['slot'] for path in results
              if json.loads(path.read_text())['status'] == 0}
    if passed != {'A', 'B'}:
        raise ValueError('successful fresh A/B evidence required')
    for path in results:
        result = json.loads(path.read_text())
        if not result['status']:
            assert result['runner_sha256'] == sha(ROOT / 'tests/msd-dns/qemu.py')
    files = {}
    for path in args.work.rglob('*'):
        if path.is_file() and path.suffix in ('.log', '.json', '.pcap', '.xml', '.p7s', '.pem'):
            files['raw/' + str(path.relative_to(args.work))] = path.read_bytes()
    changed = subprocess.check_output(['git', 'diff', 'HEAD', '--name-only'], text=True, cwd=ROOT).splitlines()
    for name in changed:
        if not name.startswith('docs/'):
            files['source/' + name] = (ROOT / name).read_bytes()
    target = args.build / 'target'
    binaries = ('usr/sbin/unbound', 'usr/sbin/unbound-checkconf',
                'usr/libexec/msd/msd-dns-launch', 'usr/sbin/ntpd')
    anchor = 'usr/libexec/msd/msd-dns-anchor'
    if (target / anchor).exists():
        binaries += (anchor,)
    for name in ('etc/unbound/unbound.conf', 'etc/unbound/root.key', 'etc/unbound/openssl.cnf',
                 'etc/unbound/quad9-853.conf', 'etc/init.d/S48msd-dns'):
        files['target/' + name] = (target / name).read_bytes()
    files['build/unbound-config.h'] = (args.build / 'build/unbound-1.26.2/config.h').read_bytes()
    files['build/unbound-configure.txt'] = subprocess.check_output(
        [str((args.build / 'build/unbound-1.26.2/config.status').resolve()), '--config'])
    metadata = dict(
        base=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True, cwd=ROOT).strip(),
        host=subprocess.check_output(['uname', '-sr'], text=True).strip(),
        qemu_binary_sha256=sha(Path(shutil.which('qemu-system-aarch64'))),
        images={name: dict(bytes=(args.build / 'images' / name).stat().st_size,
                           sha256=sha(args.build / 'images' / name))
                for name in ('Image', 'rootfs.squashfs', 'sdcard.img')},
        binaries={name: dict(bytes=(target / name).stat().st_size, sha256=sha(target / name))
                  for name in binaries},
        versions={name: subprocess.check_output(command, text=True).splitlines()[0]
                  for name, command in {
                      'qemu': [shutil.which('qemu-system-aarch64'), '--version'],
                      'gcc': [str(args.build / 'host/bin/aarch64-linux-gcc'), '--version'],
                  }.items()})
    assert (ROOT / 'package/msd-dns/launch.c').read_bytes() == (args.build / 'build/msd-dns-1/launch.c').read_bytes()
    if anchor in binaries:
        assert (ROOT / 'package/msd-dns/anchor.c').read_bytes() == (args.build / 'build/msd-dns-1/anchor.c').read_bytes()
    assert (ROOT / 'package/msd-network/resolv.c').read_bytes() == (args.build / 'build/msd-network-1/resolv.c').read_bytes()
    for result in results:
        if json.loads(result.read_text())['status']:
            continue
        log = result.with_name('fresh.log')
        for name in ('usr/sbin/unbound', 'usr/libexec/msd/msd-dns-launch', 'usr/sbin/ntpd'):
            assert (metadata['binaries'][name]['sha256'] + '  /' + name).encode() in log.read_bytes()
        if anchor in binaries and b'DNS_ANCHOR_RAM_TRACKING=1' in log.read_bytes():
            assert (metadata['binaries'][anchor]['sha256'] + '  /' + anchor).encode() in log.read_bytes()
    (args.work / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    files['raw/metadata.json'] = (args.work / 'metadata.json').read_bytes()
    for name, data in files.items():
        if re.search(rb'-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/]{32}', data):
            raise ValueError('private key in ' + name)
    manifest = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    files['manifest.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    with tarfile.open(args.archive, 'w:gz') as archive:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o644
            archive.addfile(entry, io.BytesIO(data))
    with tarfile.open(args.archive, 'r:gz') as archive:
        for name, digest in manifest.items():
            assert hashlib.sha256(archive.extractfile(name).read()).hexdigest() == digest
    print(f'DNS_EVIDENCE_FILES={len(manifest)} SHA256={sha(args.archive)}')


if __name__ == '__main__':
    main()
