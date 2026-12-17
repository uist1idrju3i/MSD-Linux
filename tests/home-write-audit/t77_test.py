import unittest

from t77_report import check, DELTAS


class TerminalRetry(unittest.TestCase):
    def test_normal_and_ram_only_trials(self):
        for tty in (False, True):
            row = dict(status=0, tty_observer=tty, inject_write_eagain=tty,
                injected=int(tty), retry_success=int(tty), scan_zero=tty,
                **dict.fromkeys(DELTAS, 0))
            check(row, dict(reaped=True, qmp_quit=True, returncode=0))

    def test_empty_error_and_missing_or_nonzero_counters(self):
        process = dict(reaped=True, qmp_quit=True, returncode=0)
        row = dict(status=0, tty_observer=True, inject_write_eagain=True,
            injected=1, retry_success=1, scan_zero=True, **dict.fromkeys(DELTAS, 0))
        for changed in ({}, {**row, "status": 1}, {**row, "retry_success": 0},
                        {**row, "scan_zero": False}, {**row, "login_p7": 1},
                        {k: v for k, v in row.items() if k != "commits_after"}):
            with self.assertRaises(ValueError):
                check(changed, process)
        for changed in ({}, {**process, "reaped": False}, {**process, "fallback": ["SIGKILL"]},
                        {**process, "error": "EOF"}, {**process, "interrupted": 15}):
            with self.assertRaises(ValueError):
                check(row, changed)
