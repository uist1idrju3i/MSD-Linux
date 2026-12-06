"""PR338 regression checks using only host fixtures and fake drivers."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import seed


class ReviewTools(unittest.TestCase):
    def test_tool_symlinks_record_resolved_paths_and_target_hashes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            targets = root / "targets"
            targets.mkdir()
            host = root / "output/host/bin"
            host.mkdir(parents=True)
            qemu = targets / "qemu"
            fdtput = targets / "fdtput"
            qemu.write_bytes(b"fake qemu binary, never executed")
            fdtput.write_bytes(b"fake fdtput binary, never executed")
            link = root / "qemu-system-aarch64"
            link.symlink_to(qemu)
            (host / "fdtput").symlink_to(fdtput)
            with mock.patch.object(seed.shutil, "which", return_value=str(link)):
                record = seed.tools(root / "output")
                for name, target in (("qemu", qemu), ("fdtput", fdtput)):
                    self.assertEqual(record[name], dict(path=str(target.resolve()),
                                     sha256=hashlib.sha256(target.read_bytes()).hexdigest()))
                qemu.write_bytes(b"changed fake binary")
                self.assertNotEqual(seed.tools(root / "output"), record)
                qemu.unlink()
                with self.assertRaises(OSError):
                    seed.tools(root / "output")
            with self.assertRaises(OSError):
                with seed.regular(host / "fdtput", 0o400):
                    self.fail("artifact symlink must not be followed")
