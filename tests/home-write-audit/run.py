#!/usr/bin/env python3
import io
import csv
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
import subprocess
import sys
from types import SimpleNamespace
import shlex

from inventory import inventory
from report import parse
from qemu import login_user, split_sudo_prompt
from first_test import FirstSetup
from r54_test import R54
from r54_post_progress import assess, samples
from t77_test import TerminalRetry
from history_test import HistoryProfile, HistoryEvidence


class Audit(unittest.TestCase):
    def test_credential_progress_counts_boundary_and_idle_writes(self):
        result = samples(b"\r\nR54_BOUND change 10.000 2 1 1\r\n", b"R54_BOUND change")
        self.assertEqual(result, [(10.0, (2, 1, 1))])
        boundary, = result
        before, first, last = (9.0, (2, 1, 1)), (15.0, (2, 1, 1)), (76.0, (2, 1, 1))
        self.assertEqual(assess(before, boundary, first, last), "zero")
        self.assertEqual(assess((9.0, (1, 1, 1)), boundary, first, last), "boundary-write")
        self.assertEqual(assess(before, boundary, first, (76.0, (3, 1, 1))), "post-progress-write")
        with self.assertRaisesRegex(ValueError, "counter reset"):
            assess(before, boundary, first, (76.0, (1, 1, 1)))
        with self.assertRaisesRegex(ValueError, "interval"):
            assess(before, boundary, first, (69.99, (2, 1, 1)))

    def test_echoed_sudo_command_cannot_match_password_prompt(self):
        prompt = b"[msd-sudo] Password: "
        value = b"sudo -k -p '" + prompt + b"' -- /usr/bin/id -u"
        safe = split_sudo_prompt(value, prompt)
        self.assertNotIn(prompt, safe)
        self.assertEqual(shlex.split(safe.decode()), shlex.split(value.decode()))
        self.assertEqual(split_sudo_prompt(b"fixture-password", prompt), b"fixture-password")
        self.assertEqual(split_sudo_prompt(b"", prompt), b"")

    def test_report_cli_preserves_failed_exit_without_samples_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "result.json").write_text(json.dumps({"status": 1}))
            (path / "inputs.json").write_text(json.dumps({"repeats": 5}))
            (path / "guest.log").write_text("")
            output = path / "result.csv"
            command = [sys.executable, str(Path(__file__).with_name("report.py")), str(path), str(output)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            with output.open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["kind"], rows[0]["status"], rows[0]["state"]), ("run", "1", "failed"))
            original = output.read_bytes()
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(output.read_bytes(), original)

    def test_login_preserves_editing_and_does_not_run_substitution(self):
        sent = []
        session = SimpleNamespace(data_auth_done=True, account_setup_done=True,
            capture=SimpleNamespace(credentials=SimpleNamespace(password=b"fixture-password")),
            _send=sent.append, receive=lambda *args: None)
        login_user(session, "user")
        self.assertEqual(sent, [b"muromi", b"fixture-password", b"id -u", b"id -g"])
        self.assertEqual(session.login_mode, "user")
        with self.assertRaises(ValueError):
            login_user(session, "root-dev")
        session.data_auth_done = False
        with self.assertRaises(ValueError):
            login_user(session, "user")

    def test_complete_trial(self):
        phases = ["baseline", "positive", "cleanup", "bootstrap", "exit-bootstrap"]
        for mode, i in (("default", 0), ("ram", 1)):
            phases += [f"{p}-{mode}-{i}" for p in ("login", "idle", "commands", "sudo", "less", "substitution")]
            phases += ["exit-default-0" if mode == "default" else "exit-ram-final"]
        text, sector = [], 10
        for i, phase in enumerate(phases):
            text.append(f"T59_POINT phase={phase} state=raw uptime={2*i} p7={sector} dm0={sector} history=absent\n")
            sector += 8 if phase == "positive" else 0
            text.append(f"T59_POINT phase={phase} state=done uptime={2*i+1} p7={sector} dm0={sector} history=absent\n")
        text.append(f"T59_SAMPLE phase=final uptime=100 p7={sector} dm0={sector} history=absent\n")
        self.assertEqual(len(parse("".join(text), 0, 1)), 2 * len(phases) + 1)
        with self.assertRaises(ValueError):
            parse("".join(text).replace("p7=18", "p7=10").replace("dm0=18", "dm0=10"), 0, 1)

    def test_invalid_repeat_is_rejected_before_creating_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "never-created"
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("qemu.py")),
                "--build", directory, "--out", str(output), "--repeats", "0"],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(output.exists())

    def test_empty_success_is_rejected_and_failed_run_retained(self):
        with self.assertRaises(ValueError):
            parse("", 0, 5)
        self.assertEqual(parse("", 1, 5), [])

    def test_partial_failure_keeps_natural_and_flushed_values(self):
        text = ("$ T59_POINT phase=baseline state=raw uptime=1 p7=10 dm0=10 history=absent\n"
                "msd login: T59_POINT phase=baseline state=done uptime=2 p7=10 dm0=10 history=absent\n"
                "T59_POINT phase=positive state=raw uptime=3 p7=10 dm0=10 history=4\n"
                "T59_POINT phase=positive state=done uptime=4 p7=18 dm0=18 history=4\n"
                "T59_SAMPLE phase=positive uptime=4 p7=18 dm0=18 history=4\n")
        rows = parse(text, 1, 5)
        self.assertEqual([r["delta_p7"] for r in rows[2:4]], [0, 8])
        self.assertEqual(rows[-1]["kind"], "sample")
        with self.assertRaises(ValueError):
            parse(text + text, 1, 5)
        with self.assertRaises(ValueError):
            parse(text.replace("p7=18", "p7=1"), 1, 5)

    def test_inventory_distinguishes_links_candidates_and_nonexecutables(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rootfs.tar"
            with tarfile.open(path, "w") as archive:
                for name, content, mode in (("./bin/busybox", b"\x7fELF\0HOME\0.ash_history\0", 0o755),
                                            ("./bin/data", b"HOME", 0o644)):
                    entry = tarfile.TarInfo(name)
                    entry.mode, entry.size = mode, len(content)
                    archive.addfile(entry, io.BytesIO(content))
                entry = tarfile.TarInfo("./bin/sh")
                entry.type, entry.linkname = tarfile.SYMTYPE, "busybox"
                archive.addfile(entry)
            result = inventory(path)
            self.assertEqual(len(result["entries"]), 3)
            self.assertEqual(set(result["string_candidates"]), {"./bin/busybox"})
            self.assertEqual(result["entries"][-1]["target"], "busybox")


if __name__ == "__main__":
    unittest.main()
