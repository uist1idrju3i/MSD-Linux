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

    def test_eap_macros_map_options_to_nested_members(self):
        text = ("ssid_fields[] = {{ INTe(fragment_size, fragment_size) },"
                "{ INTe(sim_num, sim_num) }, { STRe(engine_id, cert.engine_id) },"
                "{ STR_LENe(anonymous_identity, anonymous_identity) },"
                "{ STR_KEYe(pin, cert.pin) }, { BOOLe(enabled, enabled) },"
                "{ INT(direct) }};")
        members = POWER.eap_members(text)
        self.assertEqual(members, {"fragment_size": "eap.fragment_size",
                                   "sim_num": "eap.sim_num",
                                   "engine_id": "eap.cert.engine_id",
                                   "anonymous_identity": "eap.anonymous_identity",
                                   "pin": "eap.cert.pin", "enabled": "eap.enabled"})
        initial = {"eap.fragment_size": "DEFAULT_FRAGMENT_SIZE",
                   "eap.sim_num": "DEFAULT_USER_SELECTED_SIM"}
        self.assertEqual(initial[members["fragment_size"]], "DEFAULT_FRAGMENT_SIZE")
        self.assertEqual(initial[members["sim_num"]], "DEFAULT_USER_SELECTED_SIM")
        self.assertEqual(POWER.eap_members("ssid_fields[] = {};"), {})
        with self.assertRaisesRegex(ValueError, "missing parser"):
            POWER.eap_members("other[] = {};")

    def test_missing_parser_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing parser"):
            POWER.fields("other[] = {};", "x")

    def test_undocumented_dhcpcd_options_are_file_settings(self):
        code = 'cf_options[] = {{"noconfigure", 0}, {"metric", 1}};'
        manual = ".It Ic metric Ar metric\nUse this metric.\n.It Ic interface Ar interface\n"
        rows = POWER.dhcpcd_settings(code, manual)
        self.assertEqual(set(rows), {"noconfigure", "metric", "interface"})
        source, evidence = rows["noconfigure"]
        self.assertTrue(source.endswith("src/if-options.c"))
        self.assertIn("設定file", evidence)
        self.assertIn("parse_config_line", evidence)
        self.assertNotIn("CLI/control", evidence)
        self.assertTrue(rows["metric"][0].endswith("src/dhcpcd.conf.5.in"))
        self.assertIn("Use this metric.", rows["metric"][1])

    def test_empty_dhcpcd_settings(self):
        self.assertEqual(POWER.dhcpcd_settings("cf_options[] = {};", ""), {})

    def test_missing_dhcpcd_parser_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing parser"):
            POWER.dhcpcd_settings("other[] = {};", ".It Ic metric\n")

    def test_kconfig_keeps_conditional_defaults(self):
        rows = POWER.kconfigs("config FOO\n bool\n default y if BAR\nconfig BAZ\n tristate\n")
        self.assertEqual([r[0] for r in rows], ["FOO", "BAZ"])
        self.assertIn("default y if BAR", rows[0][1])

    def test_assignment_comments_are_not_defaults(self):
        self.assertEqual(POWER.assignments("#CONFIG_FOO=y\nCONFIG_BAR=n\n"), {"CONFIG_BAR": "n"})

    def test_explicit_disabled_is_distinct_from_absent(self):
        values = POWER.assignments("# CONFIG_OFF is not set\n# BR2_OFF is not set\n"
                                   "# CONFIG_COMMENT=y\n# CONFIG_TRAILING is not set extra\n"
                                   "CONFIG_ON=y\nCONFIG_MODULE=m\n")
        self.assertEqual(values, {"CONFIG_OFF": "n", "BR2_OFF": "n",
                                  "CONFIG_ON": "y", "CONFIG_MODULE": "m"})
        self.assertNotIn("CONFIG_ABSENT", values)
        self.assertEqual(POWER.assignments(""), {})

    def test_assignment_last_entry_wins(self):
        self.assertEqual(POWER.assignments("# CONFIG_X is not set\nCONFIG_X=y\n"),
                         {"CONFIG_X": "y"})
        self.assertEqual(POWER.assignments("CONFIG_X=y\n# CONFIG_X is not set\n"),
                         {"CONFIG_X": "n"})

    def test_kconfig_help_and_continued_condition_are_not_boundaries(self):
        text = ("config FOO\n\tbool \"Foo\" \\\n\t\tif BAR\n"
                "\tdefault y\n\thelp\n\t  if unsure, say Y.\n"
                "\t  config EXAMPLE\n\t  source code is available.\n\n"
                "config BAR\n\tbool\n")
        rows = POWER.kconfigs(text)
        self.assertEqual([r[0] for r in rows], ["FOO", "BAR"])
        self.assertIn("default y", rows[0][1])
        self.assertIn("config EXAMPLE", rows[0][1])
        self.assertEqual(POWER.kconfigs(""), [])

    def test_indented_choice_symbols_and_block_boundaries(self):
        text = ("choice\n\tprompt \"Timer frequency\"\n\tdefault HZ_250\n"
                "\tconfig HZ_100\n\t\tbool \"100\"\n"
                "\tconfig HZ_250\n\t\tbool \"250\"\n"
                "  config HZ_300\n    bool \"300\"\n"
                "\tconfig HZ_1000\n\t\tbool \"1000\"\n"
                "\tendchoice\nconfig HZ\n\tint\n\tdefault 250 if HZ_250\n")
        rows = POWER.kconfigs(text)
        self.assertEqual([r[0] for r in rows], ["HZ_100", "HZ_250", "HZ_300", "HZ_1000", "HZ"])
        self.assertNotIn("config HZ_250", rows[0][1])
        self.assertNotIn("endchoice", rows[-2][1])
        self.assertIn("default 250 if HZ_250", rows[-1][1])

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
