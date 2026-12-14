#!/usr/bin/env python3
import unittest
from pathlib import Path

import hwsim_test
import qemu
from hwsim_qemu import check_guest, serial_with_diagnostics


class TcpResult(unittest.TestCase):
    def valid(self):
        return (hwsim_test.HwsimResult().valid() +
                b"TCP_MTU_PROBING=1\nTCP_BH_ACCEPTANCE=PASS\n"
                b"TCP_BH mode=0 complete=0 queued=262144 elapsed_ms=30001 initial_mss=948 final_mss=948 retrans=8\n"
                b"TCP_BH mode=1 complete=1 queued=262144 elapsed_ms=7000 initial_mss=948 final_mss=512 retrans=3\n")

    def test_complete(self):
        check_guest(self.valid(), tcp_bh=True)

    def test_empty(self):
        with self.assertRaises(ValueError):
            check_guest(b"", tcp_bh=True)

    def test_privacy_diagnostic_does_not_disable_rejection_or_copy_secret(self):
        boot = qemu.module("tcp_bh_boot", Path(__file__).resolve().parents[2] /
                           "board/cardputerzero/qemu/boot-test.py")
        result = {}
        serial = serial_with_diagnostics(boot, result)
        credentials = serial.Credentials()
        capture = serial.Capture(credentials, fresh=False)
        capture.feed("serial", b"")
        capture.feed("serial", b"safe")
        self.assertEqual(result, {})
        with self.assertRaises(serial.PrivacyError):
            capture.feed("serial", credentials.password)
        self.assertEqual(result, {"privacy_failure_reason": "login password disclosure detected"})
        self.assertNotIn(credentials.password.decode(), str(result))

    def test_failed_or_incomplete(self):
        for old, new in ((b"TCP_MTU_PROBING=1", b"TCP_MTU_PROBING=0"),
                         (b"mode=0 complete=0", b"mode=0 complete=1"),
                         (b"mode=1 complete=1", b"mode=1 complete=0"),
                         (b"elapsed_ms=30001", b"elapsed_ms=30"),
                         (b"final_mss=512", b"final_mss=948"),
                         (b"retrans=8", b"retrans=0"),
                         (b"TCP_BH_ACCEPTANCE=PASS", b"echo TCP_BH_ACCEPTANCE=PASS")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_guest(self.valid().replace(old, new), tcp_bh=True)


if __name__ == "__main__":
    unittest.main()
