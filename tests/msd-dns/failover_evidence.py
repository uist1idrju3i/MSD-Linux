#!/usr/bin/env python3
import argparse
import csv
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
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--csv', type=Path, required=True)
    args = parser.parse_args()
    if args.archive.exists():
        raise FileExistsError(args.archive)
    target = args.build / 'target'
    runner = sha(ROOT / 'tests/msd-dns/failover.py')
    launcher = sha(target / 'usr/libexec/msd/msd-dns-launch')
    current = set()
    rows = []

    def row(run, slot, metric, value, unit, valid, note):
        rows.append([run, slot, 1, metric, value, unit, int(valid), note])

    for path in sorted(args.work.glob('qemu-*/result.json')):
        result = json.loads(path.read_text())
        run, slot = path.parent.name, result['slot']
        valid = not result['status']
        row(run, slot, 'status', result['status'], 'exit', valid, 'fresh disk; local fixture')
        row(run, slot, 'duration', result['seconds'], 's', valid, 'not a performance comparison')
        packets = json.loads(path.with_name('packets.json').read_text())
        for key, value in packets.items():
            row(run, slot, key, value, 'packets', valid, 'Ethernet PCAP; DNS UDP/TCP 53')
        if not valid:
            continue
        assert packets['packets'] > 0 and packets['plaintext53'] == 0, packets
        if result['runner_sha256'] == runner and result['product_launcher_sha256'] == launcher:
            current.add(slot)
        log = path.with_name('fresh.log').read_text(errors='replace')
        for marker in ('blocked853:passed', 'cloudflare:passed', 'recovery:passed',
                       'nxdomain:no-switch', 'servfail:no-switch', 'badcert:passed',
                       'refused:passed', 'all-down:passed'):
            assert 'DNS_FAILOVER=' + marker in log, marker
            row(run, slot, marker, 1, 'boolean', valid, 'guest assertion')
        for marker in ('PROBE_UID_CAPS', 'DAEMON_UID_CAPS', 'PROFILE_TAMPER_DENIED', 'ZERO_SD_WRITES', 'DONE'):
            assert 'DNS_FAILOVER_' + marker + '=1' in log, marker
            row(run, slot, marker.lower(), 1, 'boolean', valid, 'guest assertion')
        devices = {}
        for device, writes, sectors in re.findall(r'^(mmcblk0(?:p[23567])?) (\d+) (\d+)\r?$', log, re.M):
            devices.setdefault(device, []).append((int(writes), int(sectors)))
        assert len(devices) == 6, devices
        for device, samples in devices.items():
            assert len(samples) == 2 and samples[0] == samples[1], (device, samples)
            for index, unit in enumerate(('writes', 'sectors')):
                row(run, slot, device + '_' + unit + '_delta', samples[1][index] - samples[0][index],
                    unit, valid, 'syncfs before initial sample; all scenarios included')
        events = json.loads(path.with_name('events.json').read_text())
        cache = {event['profile'] for event in events if 'query' in event and
                 bytes.fromhex(event['query'])[12:31] == b'\x05cache\x07example\x03org\0'}
        assert cache == {0, 1, 2}, cache
        row(run, slot, 'cache_providers', len(cache), 'profiles', valid,
            'same TTL3600 name reached each upstream after PID changed')
        start = next(i for i, event in enumerate(events) if event.get('case') == 'cloudflare')
        start = next(i for i in range(start + 1, len(events)) if events[i].get('case') == 'good')
        end = next(i for i in range(start + 1, len(events)) if events[i].get('case') == 'nxdomain')
        probes = [event['monotonic'] for event in events[start:end] if event.get('profile') == 0 and
                  bytes.fromhex(event.get('query', ''))[12:13] == b'\0']
        groups = []
        for stamp in sorted(probes):
            if not groups or stamp - groups[-1] > 10:
                groups.append(stamp)
        assert len(groups) >= 3, groups
        for i in range(2):
            gap = groups[i + 1] - groups[i]
            assert gap >= 29, groups
            row(run, slot, 'recovery_gap_' + str(i + 1), round(gap, 3), 's', valid,
                'first three Quad9 higher-priority SOA probe batches')
    assert current == {'A', 'B'}, current
    legacy_valid = 0
    for path in sorted(args.work.glob('legacy-*/result.json')):
        result = json.loads(path.read_text())
        run, slot = path.parent.name, result['slot']
        driver = (args.work / (run + '-driver.log')).read_text()
        valid = not result['status'] and f'DNS_QEMU slot={slot} fresh=1 status=0 ' in driver
        row(run, slot, 'guest_status', result['status'], 'exit', valid, 'before historical packet postcheck')
        row(run, slot, 'runner_status', int(not valid), 'exit', valid, 'completion marker required')
        row(run, slot, 'duration', result['seconds'], 's', valid, 'DNSSEC and NTS regression; not failover')
        packets = json.loads(path.with_name('packets.json').read_text())
        for key, value in packets.items():
            row(run, slot, key, value, 'packets', valid, 'high-port DoT fixture; dot853=0 expected')
        if valid:
            legacy_valid += 1
            assert result['runner_sha256'] == sha(ROOT / 'tests/msd-dns/qemu.py')
            log = path.with_name('fresh.log').read_text()
            for marker in ('DNS_NTS_SYS_SYNC=1', 'DNS_CREDS_AND_ZERO_SD_WRITES=1', 'DNS_QEMU_DONE=1',
                           'DNS_TLS_SCENARIO=wrong-ca:passed', 'DNS_TLS_SCENARIO=fixture-valid:passed',
                           'DNS_TLS_SCENARIO=wrong-authname:passed', 'DNS_TLS_SCENARIO=tls12:passed'):
                assert marker in log, marker
                row(run, slot, marker.split('=')[0] + '_' + marker.split('=')[1], 1, 'boolean', valid,
                    'legacy guest assertion')
    assert legacy_valid, 'successful DNSSEC/NTS regression required'
    for name in ('launch.c', 'policy.h'):
        assert (ROOT / 'package/msd-dns' / name).read_bytes() == (args.build / 'build/msd-dns-1' / name).read_bytes()
    metadata = dict(base=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        host=subprocess.check_output(['uname', '-sr'], text=True).strip(),
        qemu_binary_sha256=sha(Path(shutil.which('qemu-system-aarch64'))),
        versions={key: subprocess.check_output(command, text=True).splitlines()[0] for key, command in {
            'qemu': [shutil.which('qemu-system-aarch64'), '--version'],
            'gcc': [str(args.build / 'host/bin/aarch64-linux-gcc'), '--version'],
            'openssl': ['openssl', 'version']}.items()},
        inputs={name: dict(bytes=(args.build / name).stat().st_size, sha256=sha(args.build / name))
                for name in ('images/Image', 'images/rootfs.squashfs', 'images/sdcard.img',
                             'target/usr/sbin/unbound', 'target/usr/libexec/msd/msd-dns-launch')})
    (args.work / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    with args.csv.open('w', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['run_id', 'variant', 'repeat', 'metric', 'value', 'unit', 'valid', 'note'])
        writer.writerows(rows)
    files = {}
    for path in args.work.rglob('*'):
        if path.is_file() and (path.suffix in ('.log', '.json', '.pcap', '.pem', '.h') or
                               path.name in ('legacy-candidate.py', 'legacy-runner-01.py', 'runner-02.py') or
                               path.name in ('fixture-launch', 'dns-unit', 'dns-query')):
            files['raw/' + str(path.relative_to(args.work))] = path.read_bytes()
    for directory in ('package/msd-dns', 'tests/msd-dns'):
        for path in (ROOT / directory).iterdir():
            if path.suffix in ('.c', '.h', '.py', '.sh', '.mk'):
                files['source/' + str(path.relative_to(ROOT))] = path.read_bytes()
    for name in ('etc/unbound/unbound.conf', 'etc/unbound/root.key', 'etc/unbound/openssl.cnf',
                 'etc/init.d/S48msd-dns'):
        files['target/' + name] = (target / name).read_bytes()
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
    print(f'DNS_FAILOVER_EVIDENCE_FILES={len(manifest)} CSV_ROWS={len(rows)} SHA256={sha(args.archive)}')


if __name__ == '__main__':
    main()
