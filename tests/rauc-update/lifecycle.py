#!/usr/bin/env python3
"""Check helper cancellation windows and descendants at entry-point exit."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import process_scope


def child(command, report):
    process_scope.enable_subreaper()
    result = subprocess.call(command)
    remaining = {}
    for pid, row in process_scope.process_tree(os.getpid()).items():
        if pid == os.getpid():
            continue
        directory = Path("/proc") / str(pid)
        try:
            remaining[pid] = dict(
                row, command=(directory / "cmdline").read_bytes().replace(b"\0", b" ").decode(),
                fds={p.name: os.readlink(p) for p in (directory / "fd").iterdir()})
        except FileNotFoundError:
            remaining[pid] = row
    report.write_text(json.dumps(dict(result=result, remaining=remaining)) + "\n")
    return result if result else int(bool(remaining))


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("update_fixture", Path(__file__).with_name("run.py"))
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        source = Path(os.environ.get("MSD_RAUC_LIFECYCLE_ROOT", ROOT))
        update.LIBEXEC = source / "board/cardputerzero/rootfs-overlay/usr/libexec/msd"
        update.ENTRY = source / "board/cardputerzero/rootfs-overlay/usr/sbin/msd-rauc-update"
        self.entry = update.ENTRY
        self.lib = update.LIBEXEC
        self.fixture = update.UpdateTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root

    def run_scoped(self, command, clean=True):
        report = self.root / "at-exit.json"
        cleanup = self.root / "cleanup.json"
        with process_scope.ProcessScope(
                [sys.executable, __file__, "--child", str(report), *map(str, command)],
                report=cleanup, env=self.fixture.env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as scope:
            stdout, stderr = scope.process.communicate(timeout=8)
            code = scope.process.returncode
        snapshot = json.loads(report.read_text())
        if clean:
            self.assertEqual(code, 0, stdout + stderr + json.dumps(snapshot))
            self.assertEqual(snapshot["remaining"], {})
            self.assertEqual(json.loads(cleanup.read_text())["forced"], [])
        return code, stdout, stderr, snapshot

    def helper_command(self, helper=None):
        return ["sh", helper or self.lib / "rauc-network-timeout", "99999999", "1800",
                self.root / "timeout", "0", self.fixture.lib, self.fixture.resource_sys,
                self.fixture.mountinfo, "/run/rauc", self.root / "private"]

    def test_stop_before_setsid_and_no_inherited_watchdog_fds(self):
        source = self.entry.read_text()
        candidates = ['kill -s TERM "$WATCH_PID" 2>/dev/null || :',
                      'kill -s TERM -- "-$WATCH_PID" 2>/dev/null || :']
        hook = next(value for value in candidates if value in source)
        self.assertEqual(source.count(hook), 1)
        entry = self.root / "entry"
        entry.write_text(source.replace(
            hook, 'while [ ! -e "$TEST_WATCH_READY" ]; do sleep 0.001; done\n\t\t\t' +
            hook + '\n\t\t\t: > "$TEST_STOP_SENT"'))
        sent = self.root / "stop-sent"
        observed = self.root / "fds.jsonl"
        self.fixture.env.update(TEST_STOP_SENT=str(sent), TEST_FDS=str(observed),
                                TEST_WATCH_READY=str(self.root / "watch-ready"))
        wrapper = self.fixture.bin / "setsid"
        wrapper.write_text("""#!/usr/bin/python3
import json, os, pathlib, signal, sys, time
args = sys.argv[1:]
if len(args) > 1 and args[1].endswith("/rauc-network-timeout"):
    signal.signal(signal.SIGTERM, lambda *_: None)
    fds = {}
    for fd in ("0", "1", "2", "9"):
        try:
            fds[fd] = os.readlink("/proc/self/fd/" + fd)
        except FileNotFoundError:
            pass
    with open(os.environ["TEST_FDS"], "a") as stream:
        stream.write(json.dumps(fds) + "\\n")
    pathlib.Path(os.environ["TEST_WATCH_READY"]).touch()
    while not pathlib.Path(os.environ["TEST_STOP_SENT"]).exists():
        time.sleep(0.001)
os.execv("/usr/bin/setsid", ["setsid", *args])
""")
        wrapper.chmod(0o755)
        self.run_scoped(["sh", entry, "install", "--test-confirm",
                         "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/test.raucb"])
        rows = [json.loads(line) for line in observed.read_text().splitlines()]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual({fd: row[fd] for fd in ("0", "1", "2")},
                             {"0": "/dev/null", "1": "/dev/null", "2": "/dev/null"})
            self.assertNotIn("9", row)

    def test_cancel_before_sleep_pid_is_saved_reaps_child(self):
        source = (self.lib / "rauc-network-timeout").read_text()
        hook = 'sleep "$limit" &\n'
        self.assertEqual(source.count(hook), 1)
        helper = self.root / "helper"
        helper.write_text(source.replace(hook, hook + 'kill -s TERM "$$"\n'))
        self.run_scoped(self.helper_command(helper))
        self.assertFalse((self.root / "timeout").exists())

    def test_stop_file_before_start(self):
        (self.root / "timeout.stop").touch()
        self.run_scoped(self.helper_command())
        self.assertFalse((self.root / "timeout").exists())

    def test_cancel_between_stop_check_and_wait(self):
        source = (self.lib / "rauc-network-timeout").read_text()
        hook = 'code=0\nwait "$sleeper"'
        self.assertEqual(source.count(hook), 1)
        helper = self.fixture.lib / "rauc-network-timeout"
        helper.unlink()
        helper.write_text(source.replace(
            hook, ': > "$TEST_WAIT_BOUNDARY"\n'
            'while [ "$cancelled" -eq 0 ]; do sleep 0.001; done\n'
            'if flock -n "$TEST_UPDATE_LOCK" true; then exit 99; fi\n'
            ': > "$TEST_WAIT_CANCELLED"\n' + hook))
        boundary = self.root / "wait-boundary"
        cancelled = self.root / "wait-cancelled"
        self.fixture.env.update(TEST_WAIT_BOUNDARY=str(boundary),
                                TEST_WAIT_CANCELLED=str(cancelled),
                                TEST_UPDATE_LOCK=str(self.fixture.run / "update.lock"))
        rauc = self.fixture.bin / "rauc"
        rauc.write_text(rauc.read_text().replace(
            "set -eu\n", "set -eu\n"
            'while [ ! -e "$TEST_WAIT_BOUNDARY" ]; do sleep 0.001; done\n', 1))
        try:
            self.run_scoped(["sh", self.entry, "install", "--test-confirm",
                             "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/test.raucb"])
        finally:
            self.assertTrue(boundary.exists())
            self.assertTrue(cancelled.exists())

    def test_progress_cancel_before_sleep_pid_is_saved_reaps_child(self):
        source = (self.lib / "rauc-stage-progress").read_text()
        hook = "sleep 1 &\n"
        self.assertEqual(source.count(hook), 1)
        helper = self.root / "progress-helper"
        helper.write_text(source.replace(hook, hook + 'kill -s TERM "$$"\n'))
        output = self.root / "progress-output"
        output.touch()
        self.run_scoped(["sh", helper, output, "Checking", "検査", "Safe", "0", self.fixture.lib])

    def test_progress_stop_file_before_start(self):
        output = self.root / "progress-output"
        output.touch()
        Path(str(output) + ".stop").touch()
        self.run_scoped(["sh", self.lib / "rauc-stage-progress", output,
                         "Checking", "検査", "Safe", "0", self.fixture.lib])

    def test_invalid_arguments_leave_no_children(self):
        code, _, stderr, snapshot = self.run_scoped(
            ["sh", self.lib / "rauc-network-timeout"], clean=False)
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr)
        self.assertEqual(snapshot["remaining"], {})

    def test_detector_rejects_orphan_holding_output(self):
        code, _, _, snapshot = self.run_scoped(
            [sys.executable, "-c", "import subprocess; subprocess.Popen(['sleep', '60'])"],
            clean=False)
        self.assertNotEqual(code, 0)
        self.assertTrue(snapshot["remaining"])
        self.assertTrue(any("sleep 60" in row.get("command", "")
                            for row in snapshot["remaining"].values()))
        self.assertTrue(any(fd.startswith("pipe:") for row in snapshot["remaining"].values()
                            for fd in row.get("fds", {}).values()))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        raise SystemExit(child(sys.argv[3:], Path(sys.argv[2])))
    unittest.main()
