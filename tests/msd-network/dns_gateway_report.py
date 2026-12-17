#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path
import re


STATE = re.compile(r'T72_STATE uptime=(\d+(?:\.\d+)?) pid=(\d+) profile=([\w-]+) available=(-?\d+) udp53=(\d+) sectors=(\d+)$')
QUERY = re.compile(r'T72_QUERY phase=(\w+) elapsed_ms=(\d+) status=(\d+)$')
EVENT = re.compile(r'T72_EVENT phase=(\w+) uptime=(\d+(?:\.\d+)?)$')
FIELDS = ('line', 'kind', 'uptime_s', 'pid', 'profile', 'available', 'udp53',
          'sectors', 'phase', 'elapsed_ms', 'status', 'raw')


def observations(text):
    rows = []
    for line, raw in enumerate(text.split('\n'), 1):
        raw = raw.rstrip('\r')
        if raw.startswith('T72_STATE'):
            match = STATE.fullmatch(raw)
            if not match:
                raise ValueError(f'malformed state at line {line}')
            row = dict(zip(('uptime_s', 'pid', 'profile', 'available', 'udp53', 'sectors'), match.groups()))
            row.update(line=line, kind='state', raw=raw)
        elif raw.startswith('T72_QUERY'):
            match = QUERY.fullmatch(raw)
            if not match:
                raise ValueError(f'malformed query at line {line}')
            row = dict(zip(('phase', 'elapsed_ms', 'status'), match.groups()))
            row.update(line=line, kind='query', raw=raw)
        elif raw.startswith('T72_EVENT') and ' uptime=' in raw:
            match = EVENT.fullmatch(raw)
            if not match:
                raise ValueError(f'malformed event at line {line}')
            row = dict(zip(('phase', 'uptime_s'), match.groups()))
            row.update(line=line, kind='event', raw=raw)
        else:
            continue
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('log', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    with args.log.open(newline='') as stream:
        rows = observations(stream.read())
    if not rows:
        raise ValueError('no observations')
    with args.out.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(f'T72_REPORT rows={len(rows)}')


if __name__ == '__main__':
    main()
