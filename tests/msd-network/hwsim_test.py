#!/usr/bin/env python3
import unittest
from pathlib import Path
import re
import subprocess
import tempfile

from hwsim_qemu import ROOT, check_guard_trace, check_guest, check_signed_regdb, check_wired, evidence_path, wired_usb_method


class HwsimResult(unittest.TestCase):
    def test_evidence_paths_inside_and_outside_repository(self):
        self.assertEqual(evidence_path(ROOT / "tests"), "tests")
        external = ROOT.parent / "measure" / "fixture.img"
        self.assertEqual((ROOT / evidence_path(external)).resolve(), external)

    def test_guard_trace_requires_signal_and_reaping_in_each_phase(self):
        good = b"".join(
            b"GUARD_TRACE_BEGIN=" + mode + b"\r\n"
            b"kill(-23, SIGKILL) = -1 ESRCH\r\n"
            b"wait4(23, NULL, 0, NULL) = 23\r\n"
            b"GUARD_TRACE_END=" + mode + b"\r\nGUARD_EXIT=" + mode + b":PASS\r\n"
            for mode in (b"abnormal", b"stop")
        )
        check_guard_trace(good)
        for bad in (good.replace(b"wait4", b"waitid", 1),
                    good.replace(b"kill(-23", b"kill(23", 1),
                    good.replace(b"kill(-23", b"kill(-24", 1),
                    good.replace(b"GUARD_EXIT=stop:PASS", b"GUARD_EXIT=stop:FAIL")):
            with self.assertRaises(ValueError):
                check_guard_trace(bad)

    def test_usb_method_normal_empty_and_error(self):
        for method in (b"authorized", b"usb-driver-unbind"):
            self.assertEqual(wired_usb_method(b"WIRED_USB_METHOD=" + method +
                b"\r\nWIRED_USB_REMOVED=PASS\r\n"), method.decode())
        for text in (b"", b"WIRED_USB_METHOD=authorized\n",
                     b"WIRED_USB_METHOD=device_del\nWIRED_USB_REMOVED=PASS\n",
                     b"WIRED_USB_METHOD=authorized\nWIRED_USB_METHOD=authorized\nWIRED_USB_REMOVED=PASS\n"):
            with self.assertRaises(ValueError):
                wired_usb_method(text)

    def test_wired_complete_empty_and_failed(self):
        text = (b"WIRED_UP=PASS\n" * 8 + b"WIRED_RESTORED=PASS\n" * 5 +
                b"WIRED_MANUAL_OFFLINE=PASS\nWIRED_FAIL_CLOSED=PASS\nWIRED_FAIL_CLOSED=PASS\n" +
                b"WIRED_ACCEPTANCE=PASS\nHWSIM_PRODUCT_WRITES=0\nHWSIM_IDLE_WRITES=0\n" +
                b"HWSIM_WRITE_CALIBRATION=PASS\nHWSIM_SECRET_AUDIT=PASS\n")
        check_wired(text)
        for bad in (b"", text.replace(b"WIRED_UP=PASS", b"WIRED_UP=FAIL", 1),
                    text.replace(b"HWSIM_PRODUCT_WRITES=0", b"HWSIM_PRODUCT_WRITES=1"),
                    text + b"fixture-only-4578"):
            with self.assertRaises(ValueError):
                check_wired(bad)

    def valid(self):
        return (b"\r\n".join(f"HWSIM_CASE case={case} status=PASS seconds=3".encode()
                              for case in ("wpa2", "sae", "nonpmf", "wrong", "missing", "noaddr")) +
                b"\r\nHWSIM_FORGET=PASS\r\nHWSIM_SECRET_AUDIT=PASS" * 6 +
                b"\r\nHWSIM_IDLE_WRITES=0\r\nHWSIM_PRODUCT_WRITES=0\r\nHWSIM_WRITE_CALIBRATION=PASS" +
                b"\r\nFIREWALL_MONITOR case=flush status=PASS wait_seconds=1" +
                b"\r\nFIREWALL_MONITOR case=monitor-kill status=PASS wait_seconds=1" +
                b"\r\nDHCP_LIMITS_PRIVACY=PASS\r\nDHCP_LIMITS_UNUSED_OPTIONS=PASS\r\nDHCP_LIMITS_UPSTREAM_MTU=1000" +
                b"\r\nHWSIM_ALL_PASS=1\r\nHWSIM_GUEST_EXIT=0\r\n")

    def test_complete(self):
        check_guest(self.valid())

    def test_empty(self):
        with self.assertRaises(ValueError):
            check_guest(b"")

    def test_signed_regdb_requires_transition_reset_and_no_firmware_error(self):
        good = b"HWSIM_REGDOMAIN=JP\r\nHWSIM_REGDOMAIN=00\r\n"
        check_signed_regdb(good, b"")
        for bad in (b"", good.replace(b"=JP", b"=00"), good.replace(b"=00", b"=JP"),
                    b"echo " + good, good + good,
                    good + b"faux_driver regulatory: Direct firmware load for regulatory.db failed with error -2",
                    good + b"cfg80211: failed to load regulatory.db",
                    good + b"cfg80211: loaded regulatory.db is malformed or signature is missing/invalid"):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                check_signed_regdb(bad, b"")
        with self.assertRaises(ValueError):
            check_signed_regdb(good, b"cfg80211: failed to load regulatory.db")

    def test_rejected_lease_options_fail(self):
        script = Path(__file__).with_name("hwsim-guest.sh").read_text()
        guard = re.search(r"        if grep -E [^\n]+\n", script).group().strip()
        with tempfile.TemporaryDirectory() as directory:
            lease = Path(directory) / "lease"
            for content, expected in (("", 0), ("interface_mtu=1000\n", 0),
                                      ("domain_name=poison.invalid\n", 1), ("unknown_224=01020304\n", 1)):
                lease.write_text(content)
                result = subprocess.run(["sh", "-ec", guard.replace("/run/hwsim/lease.log", str(lease))],
                                        capture_output=True)
                self.assertEqual(result.returncode, expected)

    def test_failed_or_incomplete(self):
        for text in (self.valid().replace(b"case=sae status=PASS", b"case=sae status=FAIL"),
                     self.valid().replace(b"HWSIM_GUEST_EXIT=0", b"HWSIM_GUEST_EXIT=1"),
                     self.valid().replace(b"HWSIM_ALL_PASS=1", b""),
                     self.valid().replace(b"HWSIM_PRODUCT_WRITES=0", b"HWSIM_PRODUCT_WRITES=1"),
                     self.valid().replace(b"HWSIM_FORGET=PASS", b"HWSIM_FORGET=FAIL"),
                     self.valid().replace(b"DHCP_LIMITS_PRIVACY=PASS", b""),
                     self.valid().replace(b"DHCP_LIMITS_UNUSED_OPTIONS=PASS", b""),
                     self.valid().replace(b"DHCP_LIMITS_UPSTREAM_MTU=1000", b""),
                     self.valid().replace(b"case=flush status=PASS", b"case=flush status=FAIL"),
                     self.valid().replace(b"FIREWALL_MONITOR", b"echo FIREWALL_MONITOR"),
                     self.valid() + b"fixture-only-4578",
                     self.valid().replace(b"seconds=3", b"seconds=bad"),
                     self.valid().replace(b"HWSIM_CASE", b"echo HWSIM_CASE")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                check_guest(text)


if __name__ == "__main__":
    unittest.main()
