#!/usr/bin/env python3
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import boot_write_qemu as boot


class BootWriteTests(unittest.TestCase):
    def test_trial_requires_restart_before_any_input_is_used(self):
        result = subprocess.run(["python3", str(boot.HERE / "boot_write_qemu.py"),
                                 "--build", "missing", "--seed", "missing",
                                 "--reference", "missing", "--out", "missing",
                                 "--boots", "1", "--trial"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--trial requires --boots 2", result.stderr)

    def test_sector_field_with_padding(self):
        for text, expected in (("1 2 3 4 5 6 272 8\n", "272\n"),
                               ("    1    2  3    4 5  6   608  8\n", "608\n"),
                               ("", "")):
            with self.subTest(text=text):
                result = subprocess.run(["sh", "-c", boot.SECTORS], input=text,
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout, expected)

    def test_extract_rootfs(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            image, target = root / "disk", root / "rootfs"
            payload = bytearray(4096)
            struct.pack_into("<I", payload, 0, 0x73717368)
            struct.pack_into("<Q", payload, 40, 1000)
            image.write_bytes(b"\0" * 512 + payload)
            boot.extract_rootfs(image, dict(start=1, size=8), target)
            self.assertEqual(target.read_bytes(), payload)
            for data, size in ((b"", 8), (b"\0" * 96, 8), (payload, 1), (payload[:96], 8)):
                image.write_bytes(b"\0" * 512 + data)
                with self.subTest(size=size, length=len(data)), self.assertRaises(ValueError):
                    boot.extract_rootfs(image, dict(start=1, size=size), target)

    def test_instrumentation_and_source_drift(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            library = root / "usr/libexec/msd"
            library.mkdir(parents=True)
            (root / "etc/init.d").mkdir(parents=True)
            version = library / "rauc-version"
            source = (boot.ROOT / "board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-version").read_text()
            version.write_text(source)
            boot.instrument(root)
            self.assertIn('set -eux', version.read_text())
            self.assertIn('floor-before', version.read_text())
            self.assertIn('floor-after', version.read_text())
            self.assertLess(version.read_text().index('msd-syncfs /data'),
                            version.read_text().index(' floor-after'))
            self.assertEqual(len(list((root / "etc/init.d").iterdir())), 4)
            for script in [version, library / "t73-snapshot", *(root / "etc/init.d").iterdir()]:
                self.assertEqual(subprocess.run(["sh", "-n", str(script)]).returncode, 0)
            version.write_text(source.replace('\tmsd-syncfs /data || die "cannot sync data filesystem"\n', ''))
            boot.instrument(root)
            self.assertIn('floor-after', version.read_text())
            version.write_text("")
            with self.assertRaisesRegex(ValueError, "source drift"):
                boot.instrument(root)


if __name__ == "__main__":
    unittest.main()
