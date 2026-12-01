#!/usr/bin/env python3
"""Exercise detached-child cleanup without a VM."""

import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("process_scope", ROOT / "tests/process_scope.py")
scope_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope_module)
ProcessScope = scope_module.ProcessScope


class Scopes(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.pids = self.root / "pids"
        self.report = self.root / "report.json"

    def command(self, finish):
        detached = ("import os,pathlib,subprocess,time; "
                    "p=subprocess.Popen(['/bin/sleep','60']); "
                    f"pathlib.Path({str(self.pids)!r}).write_text(f'{{os.getpid()}} {{p.pid}}'); "
                    "time.sleep(60)")
        code = ("import pathlib,subprocess,sys,time\n"
                f"subprocess.Popen([sys.executable,'-c',{detached!r}],start_new_session=True)\n"
                f"p=pathlib.Path({str(self.pids)!r})\n"
                "while not p.exists():\n time.sleep(0.01)\n"
                + (f"raise SystemExit({finish})" if finish is not None else "time.sleep(60)"))
        return [sys.executable, "-c", code]

    def wait_ready(self):
        deadline = time.monotonic() + 3
        while not self.pids.exists():
            self.assertLess(time.monotonic(), deadline, "detached fixture did not start")
            time.sleep(0.01)

    def assert_reaped(self):
        data = json.loads(self.report.read_text())
        self.assertTrue(data["cleanup_ok"])
        self.assertTrue(data["pgids"])
        for pid in self.pids.read_text().split():
            self.assertFalse(Path(f"/proc/{pid}").exists(), f"process {pid} was not reaped")

    def test_normal_and_failed_commands_reap_detached_children(self):
        for code in (0, 17):
            with self.subTest(code=code):
                with ProcessScope(self.command(code), report=self.report) as scope:
                    self.assertEqual(scope.process.wait(timeout=5), code)
                self.assert_reaped()
                self.assertTrue(set(map(int, self.pids.read_text().split())) <=
                                set(json.loads(self.report.read_text())["forced"]))
                self.pids.unlink()

    def test_command_125_is_not_a_cleanup_failure(self):
        for report in (None, self.report):
            with self.subTest(report=report):
                with ProcessScope([sys.executable, "-c", "raise SystemExit(125)"], report=report) as scope:
                    self.assertEqual(scope.process.wait(timeout=5), 125)
                scope.close()
                if report is not None:
                    self.assertTrue(json.loads(report.read_text())["cleanup_ok"])

    def test_cleanup_failure_is_separate_from_command_status(self):
        popen = subprocess.Popen
        bootstrap = '''from pathlib import Path
import sys
path = sys.argv.pop(1)
sys.argv[0] = path
namespace = {'__file__': path, '__name__': 'scope_fixture'}
exec(compile(Path(path).read_text(), path, 'exec'), namespace)
def failed_cleanup(*_):
    raise TimeoutError('injected cleanup failure')
namespace['cleanup'] = failed_cleanup
raise SystemExit(namespace['main']())
'''

        def failing_guard(args, **kwargs):
            return popen([sys.executable, "-c", bootstrap, *args[1:]], **kwargs)

        with mock.patch.object(scope_module.subprocess, "Popen", failing_guard):
            with self.assertRaisesRegex(RuntimeError, "cleanup was not confirmed"):
                with ProcessScope(["/bin/true"], report=self.report,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as scope:
                    _, stderr = scope.process.communicate(timeout=5)
                    self.assertEqual(scope.process.returncode, 125)
                    self.assertIn(b"injected cleanup failure", stderr)
        self.assertFalse(json.loads(self.report.read_text())["cleanup_ok"])

    def test_missing_cleanup_notification_is_not_success(self):
        popen = subprocess.Popen

        def missing_status(args, **kwargs):
            return popen([sys.executable, "-c", "raise SystemExit(125)"], **kwargs)

        with mock.patch.object(scope_module.subprocess, "Popen", missing_status):
            with self.assertRaisesRegex(RuntimeError, "cleanup was not confirmed"):
                with ProcessScope(["/bin/true"]) as scope:
                    self.assertEqual(scope.process.wait(timeout=5), 125)

    def test_guard_start_failure_closes_pipes(self):
        before = set(os.listdir("/proc/self/fd"))
        with mock.patch.object(scope_module.subprocess, "Popen", side_effect=OSError("fixture start failure")):
            with self.assertRaisesRegex(OSError, "fixture start failure"):
                ProcessScope(["/bin/true"])
        self.assertEqual(set(os.listdir("/proc/self/fd")), before)

    def test_timeout_stops_detached_group_and_reaps_it(self):
        with ProcessScope(self.command(None), report=self.report) as scope:
            self.wait_ready()
            with self.assertRaises(subprocess.TimeoutExpired):
                scope.process.wait(timeout=0.05)
        self.assertEqual(scope.process.returncode, 124)
        self.assert_reaped()

    def test_unrelated_non_utf8_name_does_not_break_cleanup(self):
        ready = self.root / "unrelated-ready"
        command = ("import ctypes,pathlib,time; "
                   "assert ctypes.CDLL(None).prctl(15,ctypes.c_char_p(b'bad-\\xff'),0,0,0) == 0; "
                   f"pathlib.Path({str(ready)!r}).touch(); time.sleep(60)")
        unrelated = subprocess.Popen([sys.executable, "-c", command])
        try:
            deadline = time.monotonic() + 3
            while not ready.exists():
                self.assertLess(time.monotonic(), deadline, "non-UTF8 fixture did not start")
                time.sleep(0.01)
            with self.assertRaises(UnicodeDecodeError):
                Path(f"/proc/{unrelated.pid}/stat").read_text()
            with ProcessScope(self.command(None), report=self.report) as scope:
                self.wait_ready()
                self.assertNotIn(unrelated.pid, scope_module.process_tree(scope.process.pid))
            self.assert_reaped()
            self.assertIsNone(unrelated.poll())
        finally:
            if unrelated.poll() is None:
                unrelated.kill()
            unrelated.wait()

    def test_owner_death_still_stops_and_reaps_timer(self):
        scope_module.enable_subreaper()
        guard_pid = self.root / "guard-pid"
        owner = ("import pathlib,runpy,time\n"
                 f"Scope=runpy.run_path({str(ROOT / 'tests/process_scope.py')!r})['ProcessScope']\n"
                 f"scope=Scope({self.command(None)!r},report={str(self.report)!r})\n"
                 f"pathlib.Path({str(guard_pid)!r}).write_text(str(scope.process.pid))\n"
                 f"p=pathlib.Path({str(self.pids)!r})\n"
                 "while not p.exists():\n time.sleep(0.01)\n"
                 "time.sleep(60)\n")
        process = subprocess.Popen([sys.executable, "-c", owner])
        try:
            self.wait_ready()
            os.kill(process.pid, signal.SIGKILL)
            self.assertEqual(process.wait(timeout=5), -signal.SIGKILL)
            pid = int(guard_pid.read_text())
            deadline = time.monotonic() + 5
            while True:
                reaped, status = os.waitpid(pid, os.WNOHANG)
                if reaped:
                    self.assertEqual(os.waitstatus_to_exitcode(status), 124)
                    break
                self.assertLess(time.monotonic(), deadline, "orphan supervisor did not exit")
                time.sleep(0.01)
            self.assert_reaped()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()

    def test_cancel_before_startup(self):
        with ProcessScope(["/bin/sleep", "60"], report=self.report) as scope:
            pass
        self.assertEqual(scope.process.returncode, 124)
        self.assertTrue(json.loads(self.report.read_text())["cleanup_ok"])

    def test_missing_command(self):
        with ProcessScope([str(self.root / "missing")], report=self.report,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as scope:
            _, stderr = scope.process.communicate(timeout=5)
            self.assertEqual(scope.process.returncode, 127)
            self.assertIn(b"Could not start scoped command", stderr)
        self.assertTrue(json.loads(self.report.read_text())["cleanup_ok"])

    def test_empty_command(self):
        with ProcessScope([], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as scope:
            scope.process.communicate(timeout=5)
            self.assertEqual(scope.process.returncode, 2)


if __name__ == "__main__":
    unittest.main()
