#!/usr/bin/env python3
"""Keep completed, failed and incomplete R47 observations separate."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import statistics


QUERY = re.compile(r'R47_QUERY variant=(\w+) phase=(\w+) iteration=([1-5]) elapsed_ms=(\d+) status=(\d+)\r?$', re.M)
WRITE = re.compile(r'R47_WRITE variant=(\w+) phase=(\w+) sectors=(-?\d+)\r?$', re.M)
DISCARD = re.compile(r'R47_DISCARD variant=(\w+) phase=(\w+) iteration=([1-5]) replies=(\d+)\r?$', re.M)
PID = re.compile(r'R47_(READY|FINISHED) variant=(\w+) phase=(\w+) iteration=([1-5]) pid=(\d+)\r?$', re.M)
IPV6_QUERY = re.compile(r'DNS_IPV6_COLD iteration=([1-5]) elapsed_ms=(\d+) status=(\d+)\r?$', re.M)
IPV6_DOT = re.compile(r'DNS_IPV6_DOT_QUERIES=(\d+)\r?$', re.M)
FIELDS = ('run', 'phase', 'variant', 'iteration', 'metric', 'value', 'unit', 'status', 'raw')


def observations(text):
    seen = set()
    for match in IPV6_QUERY.finditer(text):
        iteration, elapsed, status = match.groups()
        key = 'ipv6', 'cold', iteration
        if key in seen:
            raise ValueError('duplicate IPv6 query')
        seen.add(key)
        yield dict(phase='cold', variant='ipv6', iteration=iteration, metric='query',
                   value=int(elapsed), unit='ms', status='pass' if status == '0' else 'failed',
                   raw=match.group().rstrip())
    for match in IPV6_DOT.finditer(text):
        value = int(match.group(1))
        yield dict(phase='transport', variant='ipv6', iteration='', metric='dot_queries_reported',
                   value=value, unit='queries', status='observed',
                   raw=match.group().rstrip())
    for match in QUERY.finditer(text):
        variant, phase, iteration, elapsed, status = match.groups()
        key = variant, phase, iteration
        if key in seen:
            raise ValueError('duplicate query: ' + str(key))
        seen.add(key)
        yield dict(phase=phase, variant=variant, iteration=iteration, metric='query',
                   value=int(elapsed), unit='ms', status='pass' if status == '0' else 'failed',
                   raw=match.group().rstrip())
    for match in WRITE.finditer(text):
        variant, phase, sectors = match.groups()
        if int(sectors) < 0:
            raise ValueError('block counter regressed')
        yield dict(phase=phase, variant=variant, iteration='', metric='writes',
                   value=int(sectors), unit='sectors', status='pass' if sectors == '0' else 'failed',
                   raw=match.group().rstrip())
    for match in DISCARD.finditer(text):
        variant, phase, iteration, count = match.groups()
        yield dict(phase=phase, variant=variant, iteration=iteration, metric='discarded',
                   value=int(count), unit='replies', status='observed', raw=match.group().rstrip())
    pids = {}
    for match in PID.finditer(text):
        stage, variant, phase, iteration, pid = match.groups()
        pair = pids.setdefault((variant, phase, iteration), {})
        if stage in pair:
            raise ValueError('duplicate PID observation')
        pair[stage] = pid
    for (variant, phase, iteration), pair in pids.items():
        if len(pair) != 2:
            yield dict(phase=phase, variant=variant, iteration=iteration, metric='daemon_restarts',
                       value='', unit='count', status='incomplete', raw=json.dumps(pair, sort_keys=True))
            continue
        changed = pair['READY'] != pair['FINISHED']
        yield dict(phase=phase, variant=variant, iteration=iteration, metric='daemon_restarts',
                   value=int(changed), unit='count', status='failed' if changed else 'pass',
                   raw=json.dumps(pair, sort_keys=True))


def summarize(rows):
    groups = {}
    for row in rows:
        if row['metric'] != 'query':
            continue
        key = row['variant'] + '/' + row['phase']
        group = groups.setdefault(key, dict(total=0, failed=0, successful_ms=[]))
        group['total'] += 1
        group['failed'] += row['status'] != 'pass'
        if row['status'] == 'pass':
            group['successful_ms'].append(row['value'])
    for group in groups.values():
        values = group['successful_ms']
        group.update(min_ms=min(values) if values else None,
                     median_ms=statistics.median(values) if values else None,
                     max_ms=max(values) if values else None)
    return groups


def ipv6_queries(events):
    return sum(event['family'] == 6 and event['size'] > 17 and event['tls'] == 'TLSv1.3'
               for event in events)


def transport_observation(events):
    events = [event for event in events if event['family'] == 6]
    if not events:
        return None
    if not all({'size', 'tls'} <= event.keys() for event in events):
        return dict(phase='transport', variant='ipv6', iteration='', metric='dot_events',
                    value=len(events), unit='events', status='unverified',
                    raw='dot-events.json: historical IPv6 events without size/tls')
    count = ipv6_queries(events)
    return dict(phase='transport', variant='ipv6', iteration='', metric='dot_queries',
                value=count, unit='queries', status='pass' if count else 'failed',
                raw='dot-events.json: family=6 size>17 tls=TLSv1.3')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('runs', type=Path, nargs='+')
    args = parser.parse_args()
    csv_path, json_path = args.out.with_suffix('.csv'), args.out.with_suffix('.json')
    if csv_path.exists() or json_path.exists():
        parser.error('output already exists')
    rows, evidence = [], {}
    for path in args.runs:
        log = path / 'guest.log'
        if not log.exists():
            log = path / 'fresh.log'
        text = log.read_text(errors='replace') if log.exists() else ''
        stdout = path.with_suffix('.log')
        if stdout.exists():
            text += '\n' + stdout.read_text(errors='replace')
        parsed = list(observations(text))
        if (path / 'dot-events.json').exists():
            events = json.loads((path / 'dot-events.json').read_text())
            transport = transport_observation(events)
            if transport is not None:
                parsed.append(transport)
        result = json.loads((path / 'result.json').read_text()) if (path / 'result.json').exists() else {}
        metadata = json.loads((path / 'metadata.json').read_text()) if (path / 'metadata.json').exists() else {}
        rows.append(dict(run=path.name, phase='', variant='', iteration='', metric='run',
                         value=result.get('status', ''), unit='exit',
                         status='pass' if result.get('status') == 0 else 'incomplete' if not result else 'failed',
                         raw=json.dumps(result, sort_keys=True)))
        rows.extend(dict(run=path.name, **row) for row in parsed)
        artifacts = {item.name: hashlib.sha256(item.read_bytes()).hexdigest()
                     for item in path.iterdir() if item.is_file() and item.suffix in ('.log', '.json', '.pcap')}
        if stdout.exists():
            artifacts['../' + stdout.name] = hashlib.sha256(stdout.read_bytes()).hexdigest()
        steps = json.loads((path / 'steps.json').read_text()) if (path / 'steps.json').exists() else []
        evidence[path.name] = dict(metadata=metadata, result=result, steps=steps,
                                   sha256=artifacts, summary=summarize(parsed))
    with csv_path.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    json_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n')
    print(f'R47_REPORT runs={len(evidence)} rows={len(rows)}')


if __name__ == '__main__':
    main()
