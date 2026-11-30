#!/usr/bin/env python3
"""Check packing arguments without building a product image."""

import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "capacity", ROOT / "board/cardputerzero/tools/bench/rauc-streaming-size.py")
CAPACITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPACITY)


class PackingTests(unittest.TestCase):
    def test_all_variants_use_explicit_binary_and_sort(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("rootfs", "rauc", "mksquashfs.orig", "sort", "ca-list"):
                (root / name).write_text(name)
            commands = []

            def run(command, _log):
                command = [str(x) for x in command]
                commands.append(command)
                if command[0].endswith("/unsquashfs"):
                    base = Path(command[2])
                    for name in ("usr/bin/rauc", "etc/ssl/certs/test.pem"):
                        path = base / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text("fixture")
                elif command[0] == "cp":
                    shutil.copytree(command[2].removesuffix("/."), command[3],
                                    dirs_exist_ok=True)
                elif command[0].endswith("mksquashfs.orig"):
                    Path(command[2]).write_bytes(b"same A/A fixture")

            arguments = ["size.py", "--rootfs", str(root / "rootfs"),
                         "--baseline-rauc", str(root / "rauc"), "--host", str(root / "host"),
                         "--ca-file-list", str(root / "ca-list"), "--output", str(root / "out"),
                         "--mksquashfs", str(root / "mksquashfs.orig"),
                         "--sort-file", str(root / "sort")]
            with mock.patch.object(sys, "argv", arguments), mock.patch.object(CAPACITY, "run", run):
                CAPACITY.main()
            facts = json.loads((root / "out/conditions.json").read_text())
            self.assertEqual(facts["sort_file_sha256"], CAPACITY.digest(root / "sort"))
            self.assertEqual(facts["mksquashfs_sha256"],
                             CAPACITY.digest(root / "mksquashfs.orig"))
            self.assertEqual(len(facts["packing_commands"]), 5)
            for command in facts["packing_commands"]:
                self.assertEqual(command[0], str(root / "mksquashfs.orig"))
                self.assertEqual(command[-2:], ["-sort", str(root / "sort")])
                self.assertIn(command, commands)

    def test_missing_sort_is_rejected(self):
        with mock.patch.object(sys, "argv", ["size.py"]), self.assertRaises(SystemExit) as error:
            CAPACITY.main()
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
