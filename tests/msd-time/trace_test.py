#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('time_qemu', Path(__file__).with_name('qemu.py'))
qemu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qemu)


class TraceTests(unittest.TestCase):
    def test_stock_trace_uses_ram_and_complete_window(self):
        probe = qemu.trace_probe(qemu.PROBE, 1200, None, None)
        self.assertIn('[ "$elapsed" -ge 1200 ]', probe)
        self.assertIn('sleep 30', probe)
        self.assertIn('/run/nts-query --trace', probe)
        self.assertIn('NTP_DRIFT_PRESENT=0', probe)
        self.assertIn('NTS_TRACE_KERNEL_LOG', probe)
        self.assertIn('dmesg | grep -Ei', probe)
        self.assertNotIn('mount --bind', probe)
        self.assertNotIn('break; fi', probe)

    def test_instrumented_binary_checked_before_exec(self):
        probe = qemu.trace_probe(qemu.PROBE, 180, 1234, 'a' * 64)
        self.assertIn('http://10.0.2.2:1234/ntpd', probe)
        self.assertLess(probe.index('sha256sum -c'), probe.index('mount --bind'))
        self.assertLess(probe.index('mount --bind'), probe.index('date -u -s'))
        self.assertIn('NTS_CREDS_AND_ZERO_SD_WRITES=1', probe)

    def test_invalid_window(self):
        for seconds in (-30, 1):
            with self.assertRaises(ValueError):
                qemu.trace_probe(qemu.PROBE, seconds, None, None)


if __name__ == '__main__':
    unittest.main()
