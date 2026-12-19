import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/check-kernel-hardening.py"


class KernelHardeningGate(unittest.TestCase):
    def gate(self, *reports):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps([
                ["kconfig", "CONFIG_LSM", "*yama*", True],
                ["kconfig", "CONFIG_LSM", "*lockdown*", False],
            ]))
            paths = [root / f"report-{i}.json" for i in range(len(reports))]
            for path, rows in zip(paths, reports):
                if rows is not None:
                    path.write_text(json.dumps(rows))
            return subprocess.run([sys.executable, SCRIPT, baseline, *paths],
                                  capture_output=True, text=True)

    def check(self, expected, passed):
        return dict(type="kconfig", option_name="CONFIG_LSM", desired_val=expected,
                    check_result_bool=passed)

    def test_existing_failure_and_improvement_pass(self):
        good = self.check("*yama*", True)
        result = self.gate([good, self.check("*lockdown*", False)],
                           [self.check("*lockdown*", True), good])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_regression_is_not_hidden_by_improvement_on_same_option(self):
        result = self.gate([self.check("*yama*", True), self.check("*lockdown*", False)],
                           [self.check("*yama*", False), self.check("*lockdown*", True)])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Regression: `kconfig:CONFIG_LSM` (expected `*yama*`)", result.stdout)

    def test_reports_fail_closed(self):
        good = self.check("*yama*", True)
        other = self.check("*lockdown*", False)
        cases = ((None, "Invalid or missing report"), ([], "Invalid or missing report"),
                 ([good], "Missing check"), ([good, good, other], "duplicate check"),
                 ([self.check("*yama*", "false"), other], "invalid check"),
                 ([good, other, self.check("*extra*", True)], "Unexpected check"))
        for rows, message in cases:
            with self.subTest(rows=rows):
                result = self.gate(rows)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stdout)
