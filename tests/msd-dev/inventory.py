#!/usr/bin/env python3
"Exercise the inventory collector without Docker or network access."

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "inventory", ROOT / "board/cardputerzero/tools/bench/dev-image-inventory.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class InventoryTests(unittest.TestCase):
    def test_empty_inventory_and_comparison(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            identity = json.dumps([{"Id": "sha256:fixture", "Size": 123}])
            with patch.object(MODULE, "command", side_effect=[identity, "[]"]):
                MODULE.collect("fixture", root / "empty")
            MODULE.compare(root / "empty", root / "empty", root / "comparison")
            self.assertEqual((root / "comparison/changes.csv").read_text().count("\n"), 1)
            self.assertIn("copyright_sha256", (root / "empty/inventory.csv").read_text())

    def test_changed_source_selects_all_intermediate_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for side, version in (("before", "1"), ("after", "3")):
                (root / side).mkdir()
                (root / side / "inventory.json").write_text(json.dumps({
                    "image_id": "sha256:" + side,
                    "packages": [{"name": "fixture", "version": version,
                                  "source": "fixture", "source_version": version,
                                  "copyright_sha256": "unchanged"}],
                }))
            text = "".join(f"fixture ({version}) stable; urgency=low\n\n  * Fix.\n\n"
                           for version in (3, 2, 1))
            with patch.object(MODULE, "command", return_value=text):
                MODULE.compare(root / "before", root / "after", root / "comparison")
            result = (root / "comparison/fixture.txt").read_text()
            self.assertIn("fixture (3)", result)
            self.assertIn("fixture (2)", result)
            self.assertNotIn("fixture (1)", result)
            changelogs = root / "changelogs"
            changelogs.mkdir()
            (changelogs / "fixture.txt").write_text(text)
            MODULE.compare(root / "before", root / "after", root / "external", changelogs)
            self.assertEqual((root / "external/fixture.txt").read_text(), result)
            (changelogs / "fixture.txt").write_text("not a Debian changelog")
            with self.assertRaisesRegex(ValueError, "no maintenance entries"):
                MODULE.compare(root / "before", root / "after", root / "invalid", changelogs)

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(FileExistsError):
                MODULE.collect("fixture", Path(temporary))

    def test_missing_input_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(FileNotFoundError):
                MODULE.compare(root / "missing", root / "missing", root / "out")


if __name__ == "__main__":
    unittest.main()
