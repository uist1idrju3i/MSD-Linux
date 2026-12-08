#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('trace_results', Path(__file__).with_name('trace-results.py'))
trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trace)

SAMPLE = '''NTS_TRACE_SAMPLE elapsed=30
NTP_SYSTEM=leap=00, stratum=2, peer=42
KERNEL_TIME_STATE=5 STA_UNSYNC=1
KERNEL_TIMEX status=0x41 offset=0 freq=20 maxerror=100 esterror=50 constant=2 nano=0
NTP_MONOTONIC=123
NTP_LOOP=ss_uptime=31, offset=0.1, frequency=0.2, tc=6
NTP_PEER id=42 status=961a srcadr=192.0.2.1, offset=0.2, jitter=0.3, delay=1
NTP_DRIFT_PRESENT=0
NTS_QEMU_SYNCHRONIZED=0
NTS_TRACE mono=120 uptime=30 state=4 freq_cnt=300 pll=1 kern=1 offset=0.1 jitter=0.2 drift=0.0 poll=6
'''


class ResultsTests(unittest.TestCase):
    def test_protocol_sync_is_not_kernel_sync(self):
        samples, states = trace.parse(SAMPLE)
        self.assertEqual((samples[0]['ntpd_sync'], samples[0]['kernel_sync']), (1, 0))
        self.assertEqual(samples[0]['peers'][0]['offset'], '0.2')
        self.assertEqual(states[0]['freq_cnt'], '300')
        self.assertTrue(trace.rows_for('run', 'A', samples, states))

    def test_kernel_sync_and_leap_warning(self):
        samples, _ = trace.parse(SAMPLE.replace('leap=00', 'leap=10').replace('status=0x41', 'status=0x2001'))
        self.assertEqual((samples[0]['ntpd_sync'], samples[0]['kernel_sync']), (1, 1))

    def test_empty_and_error_capture(self):
        self.assertEqual(trace.parse(''), ([], []))
        samples, _ = trace.parse('NTS_TRACE_SAMPLE elapsed=0\nNTP_LOOP_QUERY_ERROR=1\n')
        self.assertFalse(samples[0]['valid'])

    def test_decimal_unsynchronized_leap(self):
        samples, _ = trace.parse(SAMPLE.replace('leap=00', 'leap=3'))
        self.assertEqual(samples[0]['ntpd_sync'], 0)

    def test_duplicate_log_dump_is_deduplicated(self):
        line = SAMPLE.split('NTS_TRACE mono=')[1]
        _, states = trace.parse(SAMPLE + 'NTS_TRACE mono=' + line)
        self.assertEqual(len(states), 1)

    def test_nonfinite_rejected(self):
        samples, states = trace.parse(SAMPLE.replace('frequency=0.2', 'frequency=nan'))
        with self.assertRaises(ValueError):
            trace.rows_for('run', 'A', samples, states)


if __name__ == '__main__':
    unittest.main()
