#!/usr/bin/env python3
"""Validate complete acceptance evidence, including negative controls and reaping."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

PHASES = ('login', 'idle', 'substitution', 'inherited', 'sudo', 'empty',
          'logout-login', 'diagnostic-sync', 'cleared-environment', 'residual-sync')
MARKERS = ('T59H_INHERITED=', 'T59H_ROOT HOME=/root HISTFILE=/root/.ash_history',
           'T59H_EMPTY_NO_HISTORY_FILE', 'T59H_SAME_BOOT_RETAINED', 'T59H_RESIDUAL_DATA_HISTORY')


def validate(result, logs, processes):
    if [r['boot'] for r in result['results']] != ['fresh', 'reboot']:
        raise ValueError('incomplete boots')
    if any(r['status'] != 0 for r in result['results']):
        raise ValueError('failed boot')
    for name in ('fresh', 'reboot'):
        process = processes[name]
        if not process['reaped'] or not process['qmp_quit'] or process['returncode'] != 0 or process['fallback']:
            raise ValueError('unclean process exit')
    for marker in MARKERS:
        if marker not in logs['fresh']:
            raise ValueError('missing marker: ' + marker)
    if 'T59H_REBOOT_RAM_ABSENT_DATA_RETAINED' not in logs['reboot']:
        raise ValueError('missing reboot proof')
    points = result['points']
    rows = []
    for name in ('fresh', 'reboot'):
        selected = [p for p in points if p['boot'] == name]
        expected = PHASES if name == 'fresh' else ('login', 'idle')
        if tuple(p['phase'] for p in selected) != expected:
            raise ValueError('missing or duplicate phases')
        previous = selected[0]
        for point in selected:
            if point['uptime'] < previous['uptime']:
                raise ValueError('time reversed')
            delta = {key: point[key] - previous[key] for key in ('p7', 'dm0')}
            if any(v < 0 for v in delta.values()):
                raise ValueError('counter reversed')
            if point['phase'] not in ('cleared-environment', 'residual-sync') and any(delta.values()):
                raise ValueError('unexpected write')
            if point['phase'] == 'cleared-environment' and not all(v > 0 for v in delta.values()):
                raise ValueError('negative control did not write')
            rows.append(dict(point, delta_p7=delta['p7'], delta_dm0=delta['dm0']))
            previous = point
        ticks = re.findall(r'T59F_POINT phase=tick uptime=([\d.]+) p7=(\d+) dm0=(\d+)', logs[name])
        end = selected[-3]['uptime'] if name == 'fresh' else selected[-1]['uptime']
        start = selected[0]['uptime']
        events = re.findall(r'T59F_AUTH event=progress-ended uptime=([\d.]+)', logs[name])
        if name == 'fresh':
            if len(events) != 1:
                raise ValueError('missing progress boundary')
            start = float(events[0])
        relevant = [(float(t), int(p), int(d)) for t, p, d in ticks if start <= float(t) <= end]
        if len(relevant) < 35:
            raise ValueError('missing RAM observer samples')
        if any((p, d) != (selected[0]['p7'], selected[0]['dm0']) for _, p, d in relevant):
            raise ValueError('observer detected delayed write')
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--json-out', type=Path)
    parser.add_argument('runs', nargs='+', type=Path)
    args = parser.parse_args()
    if args.out.exists() or (args.json_out and args.json_out.exists()):
        raise FileExistsError('refusing to overwrite evidence')
    rows, failures, records = [], [], []
    for path in args.runs:
        result = {}
        try:
            result = json.loads((path / 'result.json').read_text())
            logs = {name: (path / f'{name}.log').read_text() for name in ('fresh', 'reboot')}
            processes = {name: json.loads((path / f'{name}.process.json').read_text()) for name in ('fresh', 'reboot')}
            rows.extend(dict(run=path.name, state='passed', error='', **row)
                        for row in validate(result, logs, processes))
        except (OSError, ValueError, KeyError) as error:
            failures.append(path.name)
            partial = result.get('points', [])
            if partial:
                rows.extend(dict(run=path.name, state='failed', error=str(error), **point) for point in partial)
            else:
                rows.append(dict(run=path.name, state='failed', error=str(error)))
        files = [*path.glob('*.log'), *path.glob('*.json'), path / 'fixture.py', path.with_suffix('.log')]
        records.append(dict(run=path.name, result=result,
            inputs=json.loads((path / 'inputs.json').read_text()) if (path / 'inputs.json').exists() else None,
            processes={p.name: json.loads(p.read_text()) for p in path.glob('*.process.json')},
            sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.exists()}))
    fields = ('run', 'state', 'error', 'boot', 'phase', 'uptime', 'p7', 'dm0', 'delta_p7', 'delta_dm0')
    with args.out.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    if args.json_out:
        with args.json_out.open('x') as stream:
            json.dump(dict(passed=len(args.runs) - len(failures), failed=failures, runs=records), stream, indent=2)
            stream.write('\n')
    print(f'T59H_REPORT passed={len(args.runs) - len(failures)} failed={len(failures)} rows={len(rows)}')
    if failures:
        print('T59H_FAILED ' + ','.join(failures))


if __name__ == '__main__':
    main()
