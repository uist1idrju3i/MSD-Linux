import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location("power_options", Path(__file__).with_name("collect-power-options.py"))
POWER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POWER)


class PowerOptions(unittest.TestCase):
    def test_parser_fields_and_aliases(self):
        self.assertEqual(POWER.fields('x[] = {{ STR(foo), 0 }, { INT_RANGE(bar, 0, 1) }, {"alias", 0}};', "x"),
                         {"foo", "bar", "alias"})

    def test_empty_parser(self):
        self.assertEqual(POWER.fields("x[] = {};", "x"), set())

    def test_missing_parser_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing parser"):
            POWER.fields("other[] = {};", "x")

    def test_kconfig_keeps_conditional_defaults(self):
        rows = POWER.kconfigs("config FOO\n bool\n default y if BAR\nconfig BAZ\n tristate\n")
        self.assertEqual([r[0] for r in rows], ["FOO", "BAZ"])
        self.assertIn("default y if BAR", rows[0][1])

    def test_assignment_comments_are_not_defaults(self):
        self.assertEqual(POWER.assignments("#CONFIG_FOO=y\nCONFIG_BAR=n\n"), {"CONFIG_BAR": "n"})

    def test_empty_comparison(self):
        POWER.compare({}, [])

    def test_missing_extra_duplicate_and_drift(self):
        row = dict.fromkeys(POWER.COLUMNS, "value")
        row.update(surface="surface", option="option")
        actual = {("surface", "option"): row}
        POWER.compare(actual, [row])
        for data, records in ((actual, []), ({}, [row]), (actual, [row, row]),
                              (actual, [dict(row, current="changed")]), (actual, [dict(row, effect="")])):
            with self.subTest(records=records):
                with self.assertRaises(ValueError):
                    POWER.compare(data, records)


if __name__ == "__main__":
    unittest.main()
