import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


class Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix="msd-store-", dir="/run")
        cls.root = Path(cls.work.name)
        cls.data = cls.root / "data"
        cls.binary = cls.root / "store-test"
        cls.fault = cls.root / "fault.so"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2",
                        f'-DWIFI_DATA="{cls.data}"', str(HERE / "store-test.c"),
                        "-lcrypto", "-o", cls.binary], check=True)
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                        str(HERE / "store-fault.c"), "-ldl", "-o", cls.fault], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.data.mkdir(mode=0o700)
        (self.data / "etc").mkdir(mode=0o755)
        self.directory = self.data / "etc/msd-network"
        self.profile = self.directory / "profile"

    def tearDown(self):
        shutil.rmtree(self.data)

    def command(self, operation, expected=0, fault=""):
        result = subprocess.run([self.binary, operation], capture_output=True,
                                env=dict(os.environ, LD_PRELOAD=str(self.fault), STORE_FAULT=fault), check=True)
        self.assertEqual(result.stdout, f"store_result={expected}\n".encode(), result.stderr)
        self.assertNotIn(b"test-secret!", result.stdout + result.stderr)

    def test_save_replace_identical_erase(self):
        self.command("load", 1)
        self.assertFalse(self.directory.exists())
        self.command("save")
        old = self.profile.read_bytes()
        inode = self.profile.stat().st_ino
        self.assertEqual(self.directory.stat().st_mode & 0o7777, 0o700)
        self.assertEqual(self.profile.stat().st_mode & 0o7777, 0o600)
        self.command("load")
        self.command("save")
        self.assertEqual(self.profile.stat().st_ino, inode)
        self.command("replace")
        self.assertNotEqual(self.profile.read_bytes(), old)
        self.command("erase")
        self.command("load", 1)
        self.command("erase")

    def test_erase_invalid_saved_file_without_following_symlink(self):
        self.command("save")
        self.profile.write_bytes(b"invalid")
        self.command("load", -1)
        self.command("erase")
        self.assertFalse(self.profile.exists())
        other = self.directory / "other"
        other.write_bytes(b"keep")
        self.profile.symlink_to(other)
        self.command("erase")
        self.assertFalse(self.profile.is_symlink())
        self.assertEqual(other.read_bytes(), b"keep")

    def test_invalid_schema_size_and_version(self):
        self.command("save")
        good = self.profile.read_bytes()
        for bad in (b"", good[:-1], good + b"x", b"bad!" + good[4:],
                    good[:7] + b"\x02" + good[8:], good[:8] + b"\x00" + good[9:],
                    good[:9] + b"\x40" + good[10:], good[:-1] + b"x"):
            self.profile.write_bytes(bad)
            self.command("load", -1)
        self.assertFalse((self.directory / "profile.tmp").exists())

    def test_permissions_links_and_parent_symlinks(self):
        self.command("save")
        for path in (self.profile, self.directory):
            good = path.stat().st_mode & 0o7777
            for mode in (0o644, 0o777, good | 0o2000):
                path.chmod(mode)
                self.command("load", -1)
            path.chmod(good)
        for fault in ("owner-file", "owner-dir"):
            self.command("load", -1, fault)
        link = self.directory / "link"
        os.link(self.profile, link)
        self.command("load", -1)
        link.unlink()
        self.profile.rename(link)
        self.profile.symlink_to(link)
        self.command("load", -1)
        self.profile.unlink()
        link.rename(self.profile)
        for path in (self.directory, self.data / "etc"):
            other = path.with_name(path.name + "-real")
            path.rename(other)
            path.symlink_to(other, target_is_directory=True)
            self.command("load", -1)
            path.unlink()
            other.rename(path)

    def test_faults_before_and_after_rename(self):
        self.command("save")
        old = self.profile.read_bytes()
        for fault in ("enospc", "eio", "file-fsync", "rename"):
            self.command("replace", -1, fault)
            self.assertEqual(self.profile.read_bytes(), old)
            self.assertFalse((self.directory / "profile.tmp").exists())
        for fault in ("short", "eintr"):
            self.command("replace", 0, fault)
            self.command("save")
        self.command("replace", -2, "dir-fsync")
        self.assertNotEqual(self.profile.read_bytes(), old)
        self.command("save")
        self.command("replace", -2, "syncfs")
        self.command("erase", -2, "dir-fsync")
        self.assertFalse(self.profile.exists())

    def test_loader_never_cleans_temp(self):
        self.command("save")
        temporary = self.directory / "profile.tmp"
        temporary.write_bytes(b"incomplete")
        self.command("load")
        self.assertEqual(temporary.read_bytes(), b"incomplete")
        self.command("save")
        self.assertFalse(temporary.exists())
