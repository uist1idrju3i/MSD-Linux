#!/usr/bin/env python3
import argparse
import csv
import json
import math
from pathlib import Path
import re


def fields(text):
    return dict(re.findall(r'(\w+)=([^,\s]+)', text))


def leap_value(value):
    return int(value, 2 if value in ('00', '01', '10', '11') else 10)


def parse(text):
    samples = []
    for match in re.finditer(r'NTS_TRACE_SAMPLE elapsed=(\d+)(.*?)(?=NTS_TRACE_SAMPLE elapsed=\d+|NTS_QEMU_SYNCHRONIZED=|\Z)', text, re.S):
        elapsed, body = int(match[1]), match[2]
        system = re.search(r'NTP_SYSTEM=(.*?)(?=KERNEL_TIME_STATE=|\Z)', body, re.S)
        timex = re.search(r'KERNEL_TIMEX ([^\r\n]+)', body)
        loop = re.search(r'NTP_LOOP=(.*?)(?=NTP_PEER |NTP_DRIFT_PRESENT=|\Z)', body, re.S)
        monotonic = re.search(r'NTP_MONOTONIC=(\d+)', body)
        drift = re.search(r'NTP_DRIFT_PRESENT=([01])', body)
        sample = dict(elapsed=elapsed, valid=False, peers=[])
        if drift:
            sample['drift_present'] = int(drift[1])
        if system and timex and loop and monotonic:
            sys, tx = fields(system[1]), fields(timex[1])
            if all(name in sys for name in ('leap', 'stratum', 'peer')):
                sample.update(system=sys, timex=tx, loop=fields(loop[1]), monotonic=int(monotonic[1]))
                sample['ntpd_sync'] = int(0 <= leap_value(sys['leap']) < 3 and
                                          0 < int(sys['stratum']) < 16 and int(sys['peer']) != 0)
                sample['kernel_sync'] = int(not (int(tx['status'], 0) & 0x40))
                sample['valid'] = True
        for peer in re.finditer(r'NTP_PEER id=(\d+) status=([0-9a-f]+) (.*?)(?=NTP_PEER |NTP_DRIFT_PRESENT=|\Z)', body, re.S):
            sample['peers'].append(dict(id=int(peer[1]), status=int(peer[2], 16), **fields(peer[3])))
        samples.append(sample)
    internals = {}
    for match in re.finditer(r'NTS_TRACE (mono=\d+[^\r\n]*)', text):
        values = fields(match[1])
        internals[int(values['mono'])] = values
    return samples, [internals[key] for key in sorted(internals)]


def rows_for(run, variant, samples, internals):
    rows = []

    def add(point, metric, value, unit, valid, note):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError('nonfinite trace value')
        rows.append([run + '-' + point, variant, 1, metric, value, unit, int(valid), note])

    for sample in samples:
        point = 't' + str(sample['elapsed'])
        note = '30秒ごとの観測。経過値はsleepの合計であり実時刻はmonotonicを参照'
        add(point, 'observation_valid', int(sample['valid']), 'boolean', True, note)
        if 'drift_present' in sample:
            add(point, 'drift_present', sample['drift_present'], 'boolean', True, note)
        if not sample['valid']:
            continue
        for key in ('monotonic', 'ntpd_sync', 'kernel_sync'):
            add(point, key, sample[key], 'seconds' if key == 'monotonic' else 'boolean', True, note)
        for key, value in sample['timex'].items():
            add(point, 'timex_' + key, int(value, 0), 'raw', True, note)
        for key, value in sample['loop'].items():
            add(point, 'loop_' + key, float(value), 'raw', True, note)
        for peer in sample['peers']:
            for key in ('offset', 'jitter', 'delay'):
                if key in peer:
                    add(point, 'peer_' + str(peer['id']) + '_' + key, float(peer[key]), 'ms', True,
                        'srcadr=' + peer.get('srcadr', '') + '; status=' + str(peer['status']))
    for state in internals:
        for key, value in state.items():
            add('mono' + state['mono'], 'internal_' + key, float(value), 'raw', True,
                'ntpd試験専用log。state: NSET=1 FSET=2 SPIK=3 FREQ=4 SYNC=5')
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--csv', type=Path, required=True)
    parser.add_argument('--summary', type=Path, required=True)
    args = parser.parse_args()
    rows, summary = [], {}
    for directory in sorted(args.work.glob('qemu-trace-*')):
        if not directory.is_dir():
            continue
        result = json.loads((directory / 'result.json').read_text())
        for phase in result['phases']:
            run = directory.name + '-' + phase['phase']
            text = (directory / (phase['phase'] + '.log')).read_text()
            samples, internals = parse(text)
            if not samples:
                raise ValueError('no samples: ' + run)
            expected = list(range(0, (180 if phase['phase'] == 'fresh' else 1200) + 1, 30))
            if [point['elapsed'] for point in samples] != expected:
                raise ValueError('incomplete window: ' + run)
            rows += rows_for(run, result['slot'] + '-' + phase['phase'], samples, internals)
            rows.append([run, result['slot'] + '-' + phase['phase'], 1, 'acceptance_status',
                         phase['status'], 'exit', int(phase['status'] == 0),
                         'daemon資格情報・RTC待機・block write検査。同期は別metric'])
            summary[run] = dict(status=phase['status'], samples=len(samples), internals=internals,
                               first_ntpd_sync=next((s['elapsed'] for s in samples if s.get('ntpd_sync')), None),
                               first_kernel_sync=next((s['elapsed'] for s in samples if s.get('kernel_sync')), None),
                               observations=samples)
    if not rows:
        raise ValueError('no traces')
    if args.csv.exists():
        with args.csv.open() as stream:
            assert list(csv.reader(stream))[1:] == [[str(value) for value in row] for row in rows]
    else:
        with args.csv.open('x', newline='') as stream:
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerow(['run_id', 'variant', 'repeat', 'metric', 'value', 'unit', 'valid', 'note'])
            writer.writerows(rows)
    args.summary.write_text(json.dumps(summary, indent=2) + '\n')
    print('NTS_TRACE_CSV_MATCHES_RAW_ROWS=' + str(len(rows)))


if __name__ == '__main__':
    main()
