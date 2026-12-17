import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class EnvironmentPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = (ROOT / ".github/workflows/agent-docs.yml").read_text()
        match = re.search(r"if LC_ALL=([A-Za-z0-9_.-]+) git grep -nE '([^']+)' --", workflow)
        cls.locale, cls.pattern = match.groups()

    def matches(self, text):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "probe.txt").write_text(text)
            result = subprocess.run(
                ["git", "grep", "--no-index", "-nE", self.pattern, "--", "probe.txt"],
                cwd=directory, capture_output=True, text=True,
                env=dict(os.environ, LC_ALL=self.locale))
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode == 0

    def test_absolute_home_paths(self):
        for path in ("/home/alice/work/file", "/home/a-b_2/src/"):
            for before, after in (("", ""), ("`", "`"), ('"path": "', '"'),
                                  ("cwd=", ""), ("(", ")"), (": ", ""), ("は", "")):
                with self.subTest(path=path, before=before):
                    self.assertTrue(self.matches(before + path + after))

    def test_tilde_work_paths(self):
        for text in ("~/work/file", "`~/work/file`", 'cwd="~/work/file"', "は~/work/project"):
            with self.subTest(text=text):
                self.assertTrue(self.matches(text))

    def test_nested_and_product_paths(self):
        for text in ("/data/home/muromi/.ash_history", "/srv/home/alice/file",
                     '  "path": "/data/home/muromi/.t59-control",',
                     "relative/home/alice/file", "/data/~/work/file",
                     (ROOT / "docs/experiments/2026-12-17-t59-home-write-audit.json").read_text()):
            with self.subTest(text=text[:80]):
                self.assertFalse(self.matches(text))

    def test_empty_and_mixed_paths(self):
        self.assertFalse(self.matches(""))
        self.assertFalse(self.matches("ordinary text\n"))
        self.assertTrue(self.matches('"/data/home/muromi/file" "/home/alice/work/file"'))


if __name__ == "__main__":
    unittest.main()
