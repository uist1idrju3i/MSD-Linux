#!/usr/bin/env python3
import unittest

from hwsim_qemu import check_guest


class HwsimResult(unittest.TestCase):
    def valid(self):
        return (b"\r\n".join(f"HWSIM_CASE case={case} status=PASS seconds=3".encode()
                              for case in ("wpa2", "sae", "nonpmf", "wrong", "missing", "noaddr")) +
                b"\r\nHWSIM_FORGET=PASS\r\nHWSIM_SECRET_AUDIT=PASS" * 6 +
                b"\r\nHWSIM_IDLE_WRITES=0\r\nHWSIM_PRODUCT_WRITES=0\r\nHWSIM_WRITE_CALIBRATION=PASS" +
                b"\r\nFIREWALL_MONITOR case=flush status=PASS wait_seconds=1" +
                b"\r\nFIREWALL_MONITOR case=monitor-kill status=PASS wait_seconds=1" +
                b"\r\nHWSIM_ALL_PASS=1\r\nHWSIM_GUEST_EXIT=0\r\n")

    def test_complete(self):
        check_guest(self.valid())

    def test_empty(self):
        with self.assertRaises(ValueError):
            check_guest(b"")

    def test_failed_or_incomplete(self):
        for text in (self.valid().replace(b"case=sae status=PASS", b"case=sae status=FAIL"),
                     self.valid().replace(b"HWSIM_GUEST_EXIT=0", b"HWSIM_GUEST_EXIT=1"),
                     self.valid().replace(b"HWSIM_ALL_PASS=1", b""),
                     self.valid().replace(b"HWSIM_PRODUCT_WRITES=0", b"HWSIM_PRODUCT_WRITES=1"),
                     self.valid().replace(b"HWSIM_FORGET=PASS", b"HWSIM_FORGET=FAIL"),
                     self.valid().replace(b"case=flush status=PASS", b"case=flush status=FAIL"),
                     self.valid().replace(b"FIREWALL_MONITOR", b"echo FIREWALL_MONITOR"),
                     self.valid() + b"fixture-only-4578",
                     self.valid().replace(b"seconds=3", b"seconds=bad"),
                     self.valid().replace(b"HWSIM_CASE", b"echo HWSIM_CASE")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                check_guest(text)


if __name__ == "__main__":
    unittest.main()
