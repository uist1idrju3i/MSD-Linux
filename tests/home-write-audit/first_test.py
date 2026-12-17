#!/usr/bin/env python3
from pathlib import Path
import csv
import json
import subprocess
import sys
import tempfile
import unittest

from first_qemu import auth_source, instrument, ROOT
from first_report import parse, PHASES, EVENTS, number


class FirstSetup(unittest.TestCase):
    def test_periodic_observer_is_ram_only_and_ticks_are_collected_after_idle(self):
        observer = (ROOT / "tests/home-write-audit/first-observer.sh").read_text()
        snapshot, dispatch = observer.split('case "$1" in')
        self.assertIn(">> /run/t59-first/samples", snapshot)
        self.assertNotIn("/dev/tty", snapshot)
        self.assertIn("snapshot tick", dispatch)
        source = (ROOT / "tests/home-write-audit/first_qemu.py").read_text()
        self.assertIn("sed -n '/^T59F_POINT phase=tick /p' /run/t59-first/samples", source)
        self.assertLess(source.index("point synced-idle-ended"), source.index("{collect}"))
        self.assertNotIn('self.receive(b"T59F_POINT phase=tick "', source)

    def test_auth_diagnostics_preserve_operations_and_never_log_secrets(self):
        original = (ROOT / "package/msd-data-unlock/auth-main.c").read_text()
        changed = auth_source(original)
        for operation in ("r = home(data);", "r = msd_auth_store(data, hash);", "r = publish(data, runtime);"):
            self.assertEqual(changed.count(operation), original.count(operation))
        for label in EVENTS:
            self.assertEqual(changed.count(f't59_event("{label}"'), 1)
        self.assertEqual(changed.count("syncfs(data)"), original.count("syncfs(data)"))
        self.assertIn('t59_event("saving-start", 0)', changed)
        self.assertNotIn("syncfs(data)", auth_source(original, skip_sync=True))
        self.assertIn("event, (long long)now.tv_sec", changed)
        for source in ("", original + original, original.replace("r = home(data);", "r = 0;")):
            with self.assertRaises(ValueError):
                auth_source(source)

    def test_init_diagnostics_only_add_ram_observer_and_pause(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "usr/libexec/msd").mkdir(parents=True)
            (root / "etc/init.d").mkdir(parents=True)
            instrument(root, 45, 50)
            self.assertIn("sleep 45", (root / "etc/init.d/S04zz-t59-first").read_text())
            self.assertIn("sleep 50", (root / "etc/init.d/S03zz-t59-first").read_text())
            self.assertEqual(len(list((root / "etc/init.d").iterdir())), 5)
            self.assertNotIn("syncfs", "\n".join(p.read_text() for p in (root / "etc/init.d").iterdir()))
            instrument(root, 45, 50, tty_observer=True)
            observer = (root / "usr/libexec/msd/t59-first-observer").read_text()
            snapshot, _ = observer.split('case "$1" in')
            self.assertIn('> /dev/ttyAMA1', snapshot)
            self.assertEqual(observer.count('> /dev/ttyAMA1'), 1)

    def test_empty_failed_and_empty_success(self):
        self.assertEqual(parse("", 1), [])
        with self.assertRaises(ValueError):
            parse("", 0)
        for value in ("absent", "nan", "inf", "-1", "1" + "0" * 400):
            with self.assertRaises((ValueError, OverflowError)):
                number(value, True)

    def test_complete_and_invalid_observations(self):
        text = ""
        for i, phase in enumerate(sorted(PHASES) + ["tick"]):
            text += f"T59F_POINT phase={phase} uptime={i} p7={i} dm0={i} generation=8 commits=2\n"
        for event in EVENTS:
            text += f"T59F_AUTH event={event} uptime=20.001 result=0 pid=3\n"
        self.assertEqual(len(parse(text, 0)), len(PHASES) + 1 + len(EVENTS))
        self.assertEqual(len(parse(text + "T59F_AUTH event=saving-start uptime=0 result=0 pid=3\n", 0)),
                         len(PHASES) + 2 + len(EVENTS))
        for invalid in (text + text, text.replace("result=0", "result=-5"),
                        text.replace("uptime=0 ", "uptime=nan "),
                        text.replace("p7=1 ", "p7=0 ").replace("p7=2 ", "p7=0 ").replace("p7=3 ", "p7=-1 ")):
            with self.assertRaises(ValueError):
                parse(invalid, 0)

    def test_cli_preserves_empty_failure_rejects_duplicates_and_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            run = path / "failed"
            run.mkdir()
            for name, value in (("inputs.json", {}), ("result.json", {"status": 1})):
                (run / name).write_text(json.dumps(value))
            (run / "guest.log").write_text("")
            out = path / "data.csv"
            command = [sys.executable, str(Path(__file__).with_name("first_report.py")), "--out", str(out)]
            self.assertNotEqual(subprocess.run(command + [str(run), str(run)], capture_output=True).returncode, 0)
            self.assertFalse(out.exists())
            result = subprocess.run(command + [str(run)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(b"\r", out.read_bytes())
            with out.open() as stream:
                self.assertEqual(list(csv.DictReader(stream))[0]["status"], "1")
            original = out.read_bytes()
            self.assertNotEqual(subprocess.run(command + [str(run)], capture_output=True).returncode, 0)
            self.assertEqual(out.read_bytes(), original)
            incomplete = path / "incomplete.csv"
            result = subprocess.run(command[:3] + [str(incomplete), "--minimum-success", "1", str(run)],
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"insufficient successful trials", result.stderr)
            self.assertTrue(incomplete.exists())


if __name__ == "__main__":
    unittest.main()
