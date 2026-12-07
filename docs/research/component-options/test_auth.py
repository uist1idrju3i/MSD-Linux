"""Keep the grouped authentication inventory complete and unambiguous."""

import csv
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parent


def coverage(help_text, rows):
    expected = set(re.findall(r"--[a-z][a-z0-9-]*", help_text))
    tokens = []
    for row in rows:
        if not all(row.get(key) for key in ("group", "option", "default", "decision", "reason")):
            raise ValueError("incomplete family")
        tokens.extend(row["option"].split())
    if not expected or set(tokens) != expected or len(tokens) != len(set(tokens)):
        raise ValueError("missing, unexpected or duplicate option")
    return len(expected), len(rows)


class AuthOptions(unittest.TestCase):
    def test_complete_grouped_sources(self):
        for component, families in (("sudo", 14), ("libxcrypt", 6)):
            with self.subTest(component=component):
                with (ROOT / f"{component}-auth-options.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                tokens, actual = coverage(
                    (ROOT / f"{component}-auth-configure.txt").read_text(), rows)
                self.assertEqual(actual, families)
                if component == "sudo":
                    self.assertEqual(tokens, 188)

    def test_empty_missing_extra_duplicate_and_undecided(self):
        row = dict(group="fixture", option="--one", default="off", decision="no", reason="fixture")
        self.assertEqual(coverage("--one", [row]), (1, 1))
        for text, rows in (("", []), ("--one", []), ("--two", [row]),
                           ("--one", [row, row]), ("--one", [{**row, "reason": ""}])):
            with self.subTest(text=text, rows=rows):
                with self.assertRaises(ValueError):
                    coverage(text, rows)


if __name__ == "__main__":
    unittest.main()
