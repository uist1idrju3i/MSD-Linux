#!/usr/bin/env python3
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

ROOT = Path(__file__).resolve().parents[2]


def aggregate(work):
    rows = []
    for directory in sorted(work.glob('public-*')):
        if not directory.is_dir():
            continue
        for case in sorted(p for p in directory.iterdir() if p.is_dir()):
            path = case / 'result.json'
            if not path.exists():
                rows.append([directory.name + '-' + case.name, case.name, 1, 'fixture_completed', 0,
                             'boolean', 0, 'fixture異常。raw consoleとtracebackを参照'])
                continue
            result = json.loads(path.read_text())
            for metric in ('selected', 'nts_ke_good', 'nts_ke_bad', 'cookie_peers', 'plain_requests'):
                value = result.get(metric)
                if value is not None:
                    rows.append([directory.name + '-' + case.name, case.name, 1, metric,
                                 int(value), 'boolean' if metric == 'selected' else 'count',
                                 int(result['status'] == 'passed'), result['status']])
    for directory in sorted(work.glob('qemu-*')):
        if not directory.is_dir():
            continue
        path = directory / 'result.json'
        if not path.exists():
            rows.append([directory.name, directory.name, 1, 'fixture_completed', 0, 'boolean', 0,
                         'image準備失敗。VMは未起動'])
            continue
        result = json.loads(path.read_text())
        for phase in result['phases']:
            log = (directory / (phase['phase'] + '.log')).read_bytes()
            name = directory.name + '-' + phase['phase']
            if not result['broken']:
                valid_query = b'NTP_SYSTEM=' in log and b'Segmentation fault' not in log
                rows.append([name, directory.name, 1, 'synchronized', int(phase['synchronized']),
                             'boolean', int(valid_query), 'mode6照会' if valid_query else '照会helperの測定不成立'])
            rows.append([name, directory.name, 1, 'acceptance_status', phase['status'], 'exit',
                         int(phase['status'] == 0), '資格情報・SD write・RTC待機またはfirewall拒否'])
    return rows


def create(work, output):
    suffixes = {'.log', '.json', '.csv', '.py', '.c', '.config'}
    raw = [p for p in work.iterdir() if p.is_file() and p.suffix in suffixes]
    for pattern in ('public-*', 'qemu-*', 'baseline', 'patch-context'):
        for directory in work.glob(pattern):
            if directory.is_dir():
                raw += [p for p in directory.rglob('*') if p.is_file() and not p.is_symlink()
                        and p.suffix in suffixes | {'.pcap', '.conf', '.sha256', '.patch'}
                        and 'fault-root' not in p.relative_to(directory).parts]
    if not raw:
        raise ValueError('no evidence selected')
    source = list((ROOT / 'tests/msd-time').glob('*'))
    source += list((ROOT / 'package/msd-time').glob('*')) + list((ROOT / 'package/msd-ntpsec').glob('*'))
    source += list((ROOT / 'board/cardputerzero/patches/msd-ntpsec').glob('*'))
    source += list((ROOT / 'board/cardputerzero/patches/libseccomp').glob('*'))
    source += [ROOT / name for name in ('Config.in', 'configs/msd_cardputerzero_defconfig',
               'board/cardputerzero/linux.fragment', 'board/cardputerzero/users.txt',
               'board/cardputerzero/rootfs-overlay/etc/msd-time.conf',
               'board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay',
               'board/cardputerzero/rootfs-overlay/etc/init.d/S47msd-time',
               'board/cardputerzero/qemu/serial-session.py', 'board/cardputerzero/qemu/boot-test.py',
               'board/cardputerzero/qemu/run-qemu.sh', 'tests/msd-network/capture_diagnostics.py',
               'tests/msd-firewall/qemu.py', 'docs/research/component-options/nts-build-options.csv')]
    entries = [(p, 'raw/' + str(p.relative_to(work))) for p in raw]
    entries += [(p, 'source/' + str(p.relative_to(ROOT))) for p in source if p.is_file()]
    contents = {}
    for path, name in sorted(set(entries), key=lambda entry: entry[1]):
        if path.is_symlink():
            raise ValueError('symlink evidence refused')
        data = path.read_bytes()
        if re.search(rb'(?m)^-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\r?$', data):
            raise ValueError('private key in selected evidence')
        contents[name] = data
    manifest = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()}
    contents['manifest.json'] = json.dumps(manifest, indent=2).encode()
    with output.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as archive:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            archive.addfile(info, io.BytesIO(data))
    with tarfile.open(output) as archive:
        assert set(archive.getnames()) == set(manifest) | {'manifest.json'}
        for name, digest in manifest.items():
            assert hashlib.sha256(archive.extractfile(name).read()).hexdigest() == digest
    print('NTS_ARCHIVE_VERIFIED=' + str(len(manifest)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--csv', type=Path, required=True)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    rows = aggregate(args.work)
    if args.csv.exists():
        with args.csv.open() as stream:
            actual = list(csv.reader(stream))[1:]
        assert actual == [[str(value) for value in row] for row in rows]
    else:
        with args.csv.open('x', newline='') as stream:
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerow(['run_id', 'variant', 'repeat', 'metric', 'value', 'unit', 'valid', 'note'])
            writer.writerows(rows)
    print('NTS_CSV_MATCHES_RAW_ROWS=' + str(len(rows)))
    if args.archive:
        create(args.work, args.archive)


if __name__ == '__main__':
    main()
