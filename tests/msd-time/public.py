#!/usr/bin/env python3
import argparse
import configparser
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
SERVERS = ('time.cloudflare.com', 'nts.netnod.se', 'ptbtime1.ptb.de', 'ntppool1.time.nl')


def plain_positive_control(address):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.settimeout(2)
        client.sendto(bytes((0x23,)) + bytes(47), (address, 123))
        reply, _ = client.recvfrom(2048)
        assert len(reply) == 48 and reply[0] & 7 == 4 and reply[1] == 2


def snapshot():
    import ntp.packet
    session = ntp.packet.ControlSession()
    session.openhost('127.0.0.1')
    fields = ('srcadr', 'stratum', 'reach', 'flash', 'ntscookies', 'offset')
    peers = []
    for peer in session.readstat():
        values = session.readvar(peer.associd)
        peers.append(dict(assoc=peer.associd, status=peer.status,
                          **{key: values.get(key) for key in fields}))
    system = session.readvar(0)
    probes = session.readvar(0, ['nts_ke_probes_good', 'nts_ke_probes_bad'])
    return dict(peers=peers, system={key: system.get(key) for key in ('leap', 'stratum', 'peer', 'offset')},
                probes=dict(probes))


def number(value):
    return int(value or 0)


def run_case(args, case, blocked, seconds, hosts_original):
    import ntp.packet
    directory = args.out / case
    directory.mkdir()
    config = (ROOT / 'board/cardputerzero/rootfs-overlay/etc/msd-time.conf').read_text()
    config = config.replace('/run/msd-time/ntp', str(directory.resolve()))
    config = config.replace('/etc/ssl/certs/ca-certificates.crt',
                            str((args.build / 'target/etc/ssl/certs/ca-certificates.crt').resolve()))
    plain_before = None
    if case == 'wrong-ca':
        rauc = configparser.ConfigParser()
        rauc.read(args.build / 'target/usr/lib/rauc/system.conf')
        wrong_ca = args.build / 'target' / rauc['keyring']['path'].lstrip('/')
        assert wrong_ca.is_file()
        config = re.sub(r'^nts ca .*$', 'nts ca ' + str(wrong_ca.resolve()), config, flags=re.M)
    if case == 'plain-only':
        plain_positive_control(args.plain_address)
        plain_before = json.loads(args.plain_counts.read_text())['requests']
        config = re.sub(r'^server .*\n', '', config, flags=re.M)
        config = f'server {args.plain_address} nts iburst\n' + config
    config += '\ndisable ntp kernel\n'
    config_path = directory / 'ntp.conf'
    config_path.write_text(config)
    Path('/etc/hosts').write_text(hosts_original + ''.join('\n127.0.0.1 ' + s for s in blocked) + '\n')
    command = [str((args.tools / 'sbin/ntpd').resolve()), '-4', '-n', '-g', '-c',
               str(config_path.resolve()), '-p', str((directory / 'ntpd.pid').resolve()),
               '-l', str((directory / 'ntpd.log').resolve())]
    started = time.monotonic()
    observations = []
    with (directory / 'console.log').open('w') as log:
        daemon = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            while time.monotonic() - started < seconds and daemon.poll() is None:
                time.sleep(5)
                try:
                    observed = snapshot()
                except (ntp.packet.ControlException, OSError, ValueError) as error:
                    observed = dict(query_error=str(error))
                observed['seconds'] = round(time.monotonic() - started, 3)
                observations.append(observed)
                (directory / 'observations.json').write_text(json.dumps(observations, indent=2) + '\n')
                if not blocked and case == 'four' and selected(observed):
                    break
                if len(blocked) == 1 and selected(observed):
                    break
            alive = daemon.poll() is None
            code = daemon.poll()
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait(timeout=5)
            Path('/etc/hosts').write_text(hosts_original)
    last = observations[-1] if observations else {}
    has_selection = any(selected(o) for o in observations)
    good = max((number(o.get('probes', {}).get('nts_ke_probes_good')) for o in observations), default=0)
    bad = max((number(o.get('probes', {}).get('nts_ke_probes_bad')) for o in observations), default=0)
    cookie_peers = max((sum(number(p.get('ntscookies')) > 0 for p in o.get('peers', [])) for o in observations), default=0)
    plain_requests = (json.loads(args.plain_counts.read_text())['requests'] - plain_before
                      if plain_before is not None else None)
    expected = (has_selection if case in ('four', 'one-blocked') else not has_selection)
    if case == 'wrong-ca':
        expected = expected and good == 0 and bad >= 4
    if case == 'plain-only':
        expected = expected and plain_requests == 0 and bad > 0
    result = dict(case=case, blocked=list(blocked), seconds=round(time.monotonic() - started, 3),
                  daemon_alive=alive, daemon_exit=code, selected=has_selection,
                  nts_ke_good=good, nts_ke_bad=bad, cookie_peers=cookie_peers,
                  plain_requests=plain_requests, status='passed' if alive and expected else 'not-observed',
                  command=command, last=last)
    (directory / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('HOST_NTS ' + ' '.join(f'{key}={result[key]}' for key in
          ('case', 'status', 'daemon_alive', 'selected', 'nts_ke_good', 'nts_ke_bad', 'cookie_peers', 'plain_requests')), flush=True)
    return result


def selected(observation):
    return any(((p['status'] >> 8) & 7) in (6, 7) for p in observation.get('peers', []))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--tools', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--cases', nargs='+', default=['four', 'one-blocked', 'two-blocked', 'wrong-ca', 'plain-only'])
    parser.add_argument('--plain-address')
    parser.add_argument('--plain-counts', type=Path)
    args = parser.parse_args()
    if 'plain-only' in args.cases and (not args.plain_address or not args.plain_counts):
        parser.error('plain-only requires a separate private plain.py responder and its counts file')
    args.out.mkdir(parents=True, exist_ok=False)
    status = Path('/proc/self/status').read_text()
    bound = int(re.search(r'^CapBnd:\s*(\w+)', status, re.M)[1], 16)
    assert not bound & (1 << 25), 'Run only in a container without CAP_SYS_TIME'
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    site = next((args.tools / 'lib').glob('python*/site-packages'))
    sys.path.insert(0, str(site.resolve()))
    original = Path('/etc/hosts').read_text()
    records = []
    try:
        for case, blocked, seconds in [('four', (), 120), ('one-blocked', SERVERS[:1], 120),
                                        ('two-blocked', SERVERS[:2], 60), ('wrong-ca', (), 30),
                                        ('plain-only', (), 30)]:
            if case not in args.cases:
                continue
            records.append(run_case(args, case, blocked, seconds, original))
    finally:
        Path('/etc/hosts').write_text(original)
    with (args.out / 'results.csv').open('w', newline='') as stream:
        fields = ('case', 'status', 'daemon_alive', 'selected', 'nts_ke_good', 'nts_ke_bad',
                  'cookie_peers', 'plain_requests', 'seconds')
        writer = csv.DictWriter(stream, fields, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)
    (args.out / 'runner.sha256').write_text(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() + '\n')


if __name__ == '__main__':
    main()
