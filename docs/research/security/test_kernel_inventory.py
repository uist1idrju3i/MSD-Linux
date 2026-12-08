import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("inventory", Path(__file__).with_name("kernel_inventory.py"))
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)


class InventoryTests(unittest.TestCase):
    def test_config_keeps_disabled_and_empty_and_escaped_strings(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config"
            path.write_text('CONFIG_ON=y\n# CONFIG_OFF is not set\nCONFIG_EMPTY=""\nCONFIG_TEXT="a\\"b"\n')
            self.assertEqual(inventory.config_values(path, "CONFIG_"), {
                "CONFIG_ON": "y", "CONFIG_OFF": "n", "CONFIG_EMPTY": "", "CONFIG_TEXT": 'a"b'})

    def test_config_missing_file_is_error_not_empty_inventory(self):
        with self.assertRaises(FileNotFoundError):
            inventory.config_values(Path("/nonexistent/msd-inventory"), "CONFIG_")

    def test_coverage_accepts_unrecorded_dependency_disabled_symbol(self):
        inventory.coverage({"A": {"value": "y"}, "B": {"value": "n"}}, {"A": "y"})

    def test_coverage_rejects_missing(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            inventory.coverage({}, {"A": "y"})

    def test_coverage_rejects_changed_value(self):
        with self.assertRaisesRegex(ValueError, "mismatches"):
            inventory.coverage({"A": {"value": "n"}}, {"A": "y"})

    def test_empty_native_inventory_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "native.csv"
            path.write_text("symbol,value\n")
            with self.assertRaisesRegex(ValueError, "empty"):
                inventory.native_rows(path, "CONFIG_")

    def test_duplicate_native_symbols_are_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "native.csv"
            path.write_text("symbol,value\nA,n\nA,y\n")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                inventory.native_rows(path, "CONFIG_")

    def test_all_named_candidates_have_individual_security_reasons(self):
        for name, (decision, reason) in inventory.OVERRIDES.items():
            with self.subTest(name=name):
                self.assertTrue(inventory.classify(name, "", {})[1])
                self.assertIn(decision, ("keep", "candidate-change", "needs-user-decision"))
                self.assertGreater(len(reason), 25)

    def test_checker_marks_individual_symbol_security_relevant(self):
        self.assertTrue(inventory.classify("CONFIG_EXAMPLE", "lib/Kconfig", {"CONFIG_EXAMPLE": {}})[1])
        self.assertFalse(inventory.classify("CONFIG_EXAMPLE", "drivers/example/Kconfig", {})[1])

    def test_export_preserves_existing_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            checker = root / "checker.json"
            checker.write_text("[]")
            with self.assertRaises(FileExistsError):
                inventory.export(root, checker, root, root, root / "defconfig")


if __name__ == "__main__":
    unittest.main()
