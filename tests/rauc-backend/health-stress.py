#!/usr/bin/env python3
"""Check the published load runner with short synthetic commands."""

import csv
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "docs/experiments/2026-11-30-health-progress-stop/run.py"


class StressRunner(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "results"

    def args(self, *options, command=None):
        result = [sys.executable, str(RUNNER), "--output-dir", str(self.output),
                  "--count", "1", "--jobs", "1", "--busy-loops", "0", "--cpus", "1",
                  "--deadline", "2", "--snapshot-interval", "0.1", "--image-id", "synthetic-test",
                  "--source-head", "synthetic-test", *options]
        return [*result, "--command", *(command or [sys.executable, "-c", "pass"])]

    def invoke(self, *options, command=None):
        return subprocess.run(self.args(*options, command=command), capture_output=True, text=True, timeout=10)

    def waiting_command(self):
        self.pids = self.root / "pids"
        code = ("import os,pathlib,subprocess,time; "
                "p=subprocess.Popen(['/bin/sleep','60'],start_new_session=True); "
                f"pathlib.Path({str(self.pids)!r}).write_text(f'{{os.getpid()}} {{p.pid}}'); "
                "time.sleep(60)")
        return [sys.executable, "-c", code]

    def assert_reaped(self):
        for pid in self.pids.read_text().split():
            self.assertFalse(Path(f"/proc/{pid}").exists(), pid)
        report = json.loads((self.output / "trial-001.processes.json").read_text())
        self.assertTrue(report["cleanup_ok"])

    def test_parallel_trials_and_load(self):
        result = self.invoke("--count", "2", "--jobs", "2", "--busy-loops", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads((self.output / "summary.json").read_text())
        self.assertEqual((summary["trials"], summary["passed"]), (2, 2))
        self.assertTrue(json.loads((self.output / "busy-processes.json").read_text())["cleanup_ok"])
        with (self.output / "results.csv").open() as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 2)

    def test_failed_command_is_preserved(self):
        result = self.invoke(command=[sys.executable, "-c", "raise SystemExit(7)"])
        self.assertEqual(result.returncode, 1, result.stderr)
        with (self.output / "results.csv").open() as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual((row["status"], row["exit_code"]), ("failed", "7"))
        self.assertIsNone(json.loads((self.output / "summary.json").read_text())["successful_median_seconds"])

    def test_command_125_is_recorded_as_a_trial_failure(self):
        result = self.invoke(command=[sys.executable, "-c", "raise SystemExit(125)"])
        self.assertEqual(result.returncode, 1, result.stderr)
        with (self.output / "results.csv").open() as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual((row["status"], row["exit_code"]), ("failed", "125"))
        summary = json.loads((self.output / "summary.json").read_text())
        self.assertEqual((summary["failed"], summary["error"]), (1, 0))

    def test_timeout_captures_proc_and_reaps_detached_timer(self):
        result = self.invoke("--deadline", "1", command=self.waiting_command())
        self.assertEqual(result.returncode, 1, result.stderr)
        snapshot = json.loads(next(self.output.glob("trial-001-snapshot-*.json")).read_text())
        self.assertGreaterEqual(len(snapshot), 3)
        for row in snapshot.values():
            self.assertTrue({"stat", "status", "stack", "wchan", "syscall", "fds"} <= row.keys())
            self.assertTrue(all("info" in fd for fd in row["fds"].values()))
        self.assertEqual(json.loads((self.output / "summary.json").read_text())["timeout"], 1)
        self.assert_reaped()

    def test_sigterm_stops_matrix_and_reaps_timer(self):
        process = subprocess.Popen(self.args("--deadline", "60", command=self.waiting_command()),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 5
            while not self.pids.exists():
                self.assertLess(time.monotonic(), deadline, "waiting fixture did not start")
                time.sleep(0.01)
            process.send_signal(signal.SIGTERM)
            _, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 130, stderr)
            self.assertEqual(json.loads((self.output / "summary.json").read_text())["interrupted"], 1)
            self.assert_reaped()
        finally:
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=7)

    def test_empty_trials_and_invalid_deadline_are_rejected(self):
        for options in (("--count", "0"), ("--deadline", "nan"), ("--deadline", "0")):
            with self.subTest(options=options):
                self.assertEqual(self.invoke(*options).returncode, 2)
                self.assertFalse(self.output.exists())

    def test_existing_output_is_not_overwritten(self):
        self.assertEqual(self.invoke().returncode, 0)
        metadata = self.output / "metadata.json"
        before = hashlib.sha256(metadata.read_bytes()).hexdigest()
        self.assertEqual(self.invoke().returncode, 2)
        self.assertEqual(hashlib.sha256(metadata.read_bytes()).hexdigest(), before)


if __name__ == "__main__":
    unittest.main()
