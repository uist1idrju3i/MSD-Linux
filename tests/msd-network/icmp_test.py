#!/usr/bin/env python3
import unittest

import hwsim_test
from hwsim_qemu import check_guest


class IcmpResult(unittest.TestCase):
    def valid(self):
        return (hwsim_test.HwsimResult().valid() +
                b"ICMP_PMTU case=tracked before=1000 after=800 frag_needed=1 echo=0 redirect=0\n"
                b"ICMP_PMTU case=expired before=1000 after=800 frag_needed=1 echo=0 redirect=0\n"
                b"ICMP6_PMTU before=1400 after=1280 packet_too_big=1 echo=0 redirect=0\n"
                b"ICMP_FW_ACCEPTANCE=PASS\n")

    def test_complete(self):
        check_guest(self.valid(), icmp=True)

    def test_empty(self):
        with self.assertRaises(ValueError):
            check_guest(b"", icmp=True)

    def test_failed_or_incomplete(self):
        for old, new in ((b"case=expired", b"case=missing"), (b"after=800", b"after=1000"),
                         (b"packet_too_big=1", b"packet_too_big=0"), (b"echo=0", b"echo=1"),
                         (b"redirect=0", b"redirect=1"),
                         (b"ICMP_FW_ACCEPTANCE=PASS", b"echo ICMP_FW_ACCEPTANCE=PASS")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_guest(self.valid().replace(old, new), icmp=True)


if __name__ == "__main__":
    unittest.main()
