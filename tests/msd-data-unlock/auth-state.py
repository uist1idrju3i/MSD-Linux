#!/usr/bin/env python3
import ctypes
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class AuthState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        library = Path(cls.build.name) / "auth-state.so"
        subprocess.run([
            os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
            "-shared", "-fPIC", "-I" + str(ROOT / "package/msd-data-unlock"),
            str(ROOT / "package/msd-data-unlock/auth-state.c"),
            str(ROOT / "tests/msd-data-unlock/auth-faults.c"),
            "-Wl,--wrap=fsync,--wrap=fstat", "-o", str(library),
        ], check=True)
        cls.lib = ctypes.CDLL(str(library))
        cls.lib.msd_auth_hash_valid.argtypes = [ctypes.c_char_p]
        cls.lib.msd_auth_hash_valid.restype = ctypes.c_bool
        cls.lib.msd_auth_load.argtypes = [ctypes.c_int, ctypes.c_char_p]
        cls.lib.msd_auth_store.argtypes = [ctypes.c_int, ctypes.c_char_p]
        cls.lib.msd_auth_compose.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p]
        crypt = ctypes.CDLL("libcrypt.so.1")
        crypt.crypt_gensalt_rn.argtypes = [
            ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_int,
            ctypes.c_char_p, ctypes.c_int,
        ]
        crypt.crypt_gensalt_rn.restype = ctypes.c_char_p
        crypt.crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        crypt.crypt.restype = ctypes.c_char_p
        cls.crypt = crypt
        cls.hashes = []
        for _ in range(2):
            salt = ctypes.create_string_buffer(128)
            if not crypt.crypt_gensalt_rn(b"$y$", 5, os.urandom(16), 16, salt, 128):
                raise AssertionError("yescrypt salt unavailable")
            value = crypt.crypt(b"fixture password", salt.value)
            if not cls.lib.msd_auth_hash_valid(value):
                raise AssertionError("yescrypt profile differs from expected j9T/22/43")
            cls.hashes.append(value)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        if os.geteuid() != 0:
            self.skipTest("root-owned fixtures require the msd-dev container")
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.data = Path(self.work.name)
        self.auth = self.data / "etc/msd-auth"
        self.auth.mkdir(parents=True, mode=0o700)
        self.path = self.auth / "muromi.hash"
        self.fd = os.open(self.data, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.lib.msd_auth_test_fail_sync(0)
        self.lib.msd_auth_test_wrong_owner(0)

    def load(self):
        out = ctypes.create_string_buffer(74)
        status = self.lib.msd_auth_load(self.fd, out)
        return status, out.value

    def put(self, value=None):
        self.path.write_bytes(self.hashes[0] + b"\n" if value is None else value)
        self.path.chmod(0o600)

    def compose(self, text, value=None):
        source = self.data / "readonly-shadow"
        target = self.data / "temporary-shadow"
        source.write_bytes(text)
        with source.open("rb") as inp, target.open("wb") as out:
            status = self.lib.msd_auth_compose(inp.fileno(), out.fileno(), value)
        return status, target.read_bytes()

    def test_yescrypt_verifies_same_password_only(self):
        value = self.hashes[0]
        self.assertTrue(self.crypt.crypt(b"fixture password", value) == value)
        self.assertTrue(self.crypt.crypt(b"incorrect password", value) != value)

    def test_missing_and_empty(self):
        self.assertEqual(self.load(), (0, b""))
        self.put(b"")
        self.assertEqual(self.load(), (2, b""))

    def test_bad_hash_fields(self):
        for value in (b"root:*", b"$6$wrong", b"$y$jAT$" + b"a" * 66,
                      self.hashes[0] + b"\nroot:*\n", self.hashes[0] + b"\x00",
                      self.hashes[0][:-1] + b":", self.hashes[0][:-1] + b" "):
            with self.subTest(size=len(value)):
                self.put(value)
                self.assertEqual(self.load(), (2, b""))

    def test_file_mode_and_owner(self):
        self.put()
        self.path.chmod(0o644)
        self.assertEqual(self.load()[0], 2)
        self.path.chmod(0o600)
        self.lib.msd_auth_test_wrong_owner(1)
        self.assertEqual(self.load()[0], 2)

    def test_symlink_and_hardlink(self):
        outside = self.data / "outside"
        outside.write_bytes(self.hashes[0])
        outside.chmod(0o600)
        self.path.symlink_to(outside)
        self.assertEqual(self.load()[0], 2)
        self.path.unlink()
        os.link(outside, self.path)
        self.assertEqual(self.load()[0], 2)

    def test_fifo_does_not_block(self):
        os.mkfifo(self.path, 0o600)
        self.assertEqual(self.load()[0], 2)

    def test_directory_symlink_and_writable_parent(self):
        self.auth.rmdir()
        outside = self.data / "outside"
        outside.mkdir()
        self.auth.symlink_to(outside)
        self.assertEqual(self.load()[0], 2)
        self.assertLess(self.lib.msd_auth_store(self.fd, self.hashes[0]), 0)
        self.assertEqual(list(outside.iterdir()), [])
        self.auth.unlink()
        self.auth.mkdir(mode=0o777)
        self.auth.chmod(0o777)
        self.assertEqual(self.load()[0], 2)

    def test_unknown_etc_files_are_not_read(self):
        (self.auth.parent / "shadow").write_text("root:attacker:0:0:99999:7:::\n")
        (self.auth.parent / "sudoers").write_text("ALL ALL=NOPASSWD: ALL\n")
        self.assertEqual(self.load(), (0, b""))
        self.put()
        self.assertEqual(self.load(), (1, self.hashes[0]))

    def test_atomic_store_and_replace(self):
        for value in self.hashes:
            self.assertEqual(self.lib.msd_auth_store(self.fd, value), 0)
            self.assertEqual(self.load(), (1, value))
            self.assertEqual(self.path.stat().st_mode & 0o7777, 0o600)
            self.assertEqual(self.path.stat().st_uid, 0)
            self.assertEqual(list(self.auth.iterdir()), [self.path])

    def test_store_creates_directories(self):
        self.auth.rmdir()
        self.auth.parent.rmdir()
        self.assertEqual(self.lib.msd_auth_store(self.fd, self.hashes[0]), 0)
        self.assertEqual(self.load(), (1, self.hashes[0]))
        self.assertEqual(self.auth.stat().st_mode & 0o777, 0o700)

    def test_invalid_store_has_no_effect(self):
        self.assertLess(self.lib.msd_auth_store(self.fd, b"root:injection"), 0)
        self.assertEqual(list(self.auth.iterdir()), [])

    def test_sync_failure_before_rename_keeps_old_hash(self):
        self.put()
        self.lib.msd_auth_test_fail_sync(3)
        self.assertLess(self.lib.msd_auth_store(self.fd, self.hashes[1]), 0)
        self.assertEqual(self.load(), (1, self.hashes[0]))
        self.assertEqual(list(self.auth.iterdir()), [self.path])

    def test_sync_failure_after_rename_is_not_success(self):
        self.put()
        self.lib.msd_auth_test_fail_sync(4)
        self.assertLess(self.lib.msd_auth_store(self.fd, self.hashes[1]), 0)
        self.assertEqual(self.load(), (1, self.hashes[1]))

    def test_compose_preserves_root_and_other_fields(self):
        original = b"root:*:1:2:3:4:5:6:7\nmuromi:*:8:9:10:11:12:13:14\nother:!:1:2:3:4:5:6:7\n"
        expected = original.replace(b"muromi:*:", b"muromi:" + self.hashes[0] + b":")
        status, text = self.compose(original, self.hashes[0])
        self.assertEqual(status, 0)
        self.assertEqual(text, expected)
        self.assertEqual(self.compose(original), (0, original))

    def test_compose_rejects_missing_duplicate_malformed(self):
        root = b"root:*:1:2:3:4:5:6:7\n"
        user = b"muromi:*:1:2:3:4:5:6:7\n"
        for text in (b"", root, user, root + user + user, root + root + user,
                     root + b"muromi:*\n", root + user[:-1], root + user + b"\x00\n"):
            self.assertLess(self.compose(text, self.hashes[0])[0], 0)


if __name__ == "__main__":
    unittest.main()
