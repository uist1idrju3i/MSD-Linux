#!/usr/bin/env python3
import unittest
import json
from pathlib import Path
import tempfile
import struct

import dual_qemu as dual
import dual_report as report
import dual_restore_qemu as restore


class RestoreTests(unittest.TestCase):
    def test_completed_saved_seed(self):
        self.assertIsNone(restore.require_saved_run(dict(status=0, reusable_account=True, auth="sae"), "sae"))

    def test_empty_failed_or_wrong_seed_is_rejected(self):
        for previous in ({}, dict(status=1, reusable_account=True, auth="sae"),
                         dict(status=0, reusable_account=False, auth="sae"),
                         dict(status=0, reusable_account=True, auth="wpa2")):
            with self.subTest(previous=previous), self.assertRaises(ValueError):
                restore.require_saved_run(previous, "sae")


class CandidateTests(unittest.TestCase):
    def test_monitor_keeps_firewall_gate(self):
        original = (dual.ROOT / "package/msd-network/monitor.c").read_text()
        candidate = dual.candidate(original, "monitor.c")
        self.assertIn("result ? CHECK_DENIED : CHECK_ALLOWED", candidate)
        self.assertIn("check() || wired_refresh()", candidate)
        self.assertIn("events_check(events)", candidate)
        self.assertIn('children[0] = launch("wifi", &links[0]);', candidate)
        self.assertIn("if (false && previous != wired.ready)", candidate)

    def test_manager_changes_only_wired_policy(self):
        original = (dual.ROOT / "package/msd-network/wifi.c").read_text()
        candidate = dual.candidate(original, "wifi.c")
        before, after = original.split("static int sync_policy(", 1)
        suffix = after[after.index("static void erase_profile("):]
        self.assertTrue(candidate.startswith(before))
        self.assertTrue(candidate.endswith(suffix))
        self.assertIn("if (policy_query(&policy)) return -1;", candidate)
        self.assertIn("manager->policy_generation = policy.generation;", candidate)
        self.assertIn("if (manager->resume && manager->profile.present)", candidate)
        self.assertIn("manager->resume_pending = true;", candidate)
        self.assertIn("manager->resume_deadline = manager->started + 300 * WIFI_SECOND;", candidate)
        self.assertIn("manager->status.attempt >= 3", candidate)
        self.assertEqual(len(original.splitlines()), len(candidate.splitlines()))
        self.assertEqual(sum(left != right for left, right in zip(original.splitlines(), candidate.splitlines())), 2)

    def test_empty_source_fails_closed(self):
        with self.assertRaises(ValueError):
            dual.candidate("", "monitor.c")
        with self.assertRaises(ValueError):
            dual.candidate("", "wifi.c")

    def test_source_drift_rejected(self):
        with self.assertRaises(ValueError):
            dual.replace_once("match match", "match", "replacement")
        with self.assertRaises(ValueError):
            dual.candidate("", "unexpected.c")


class ReportTests(unittest.TestCase):
    def test_ra_capture_and_truncation(self):
        header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        ipv6 = bytes([0x60, 0, 0, 0, 0, 16, 58, 255]) + bytes(32)
        ra = bytes([134, 0, 0, 0, 64, 8, 1, 44]) + bytes(8)
        packet = bytes(12) + b"\x86\xdd" + ipv6 + ra
        capture = header + struct.pack("<4I", 1, 123, len(packet), len(packet)) + packet
        rows = list(report.router_advertisements(capture))
        self.assertEqual(rows[0]["value"], 300)
        self.assertIn("preference=high", rows[0]["raw"])
        self.assertEqual(list(report.router_advertisements(header)), [])
        with self.assertRaises(ValueError):
            list(report.router_advertisements(b""))
        with self.assertRaises(ValueError):
            list(report.router_advertisements(capture[:-1]))

    def test_normal_observations_preserve_sources_and_time(self):
        text = ("DUAL_SNAPSHOT phase=up uptime=20.0\n"
                "inet6 2001:db8::5/64 scope global\n"
                "default via fe80::2 dev usb0 metric 100\n"
                "DUAL_TCP family=6 source=2001:db8::5 path=wired peer=::1\n"
                "DUAL_SWITCH phase=link-off path=wifi elapsed_ms=590 status=pass\n")
        rows = list(report.observations(text))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1]["phase"], "up")
        self.assertIn("source=2001:db8::5", rows[3]["raw"])
        self.assertEqual((rows[4]["value"], rows[4]["unit"]), ("590", "ms"))

    def test_empty_and_incomplete_run_are_not_passes(self):
        self.assertEqual(list(report.observations("")), [])
        with tempfile.TemporaryDirectory() as directory:
            rows = report.load_run(Path(directory))
        self.assertEqual(rows[0]["run_status"], "incomplete")
        self.assertEqual(rows[0]["status"], "failed")

    def test_late_failure_is_retained_after_success_markers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "result.json").write_text(json.dumps(dict(status=1, seconds=100)))
            (path / "guest.log").write_text("DUAL_SWITCH elapsed_ms=500 status=pass\n")
            rows = report.load_run(path)
        self.assertEqual(rows[0]["status"], "failed")
        self.assertEqual(rows[1]["status"], "pass")
        self.assertEqual(rows[1]["run_status"], 1)

    def test_invalid_result_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "result.json").write_text("{broken")
            with self.assertRaises(json.JSONDecodeError):
                report.load_run(path)


if __name__ == "__main__":
    unittest.main()
