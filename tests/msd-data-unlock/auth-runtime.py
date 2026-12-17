#!/usr/bin/env python3
"""Exercise the real helper with test-only path, UID and mount wrappers."""

import ctypes
import errno
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[2]
PASSWORD = b"fixture secret 72!"
NEW = b"replacement secret 74!"
SHADOW = b"root:*:0:0:99999:7:::\nmuromi:*:0:0:99999:7:::\n"


class AuthRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.build.name) / "auth-driver"
        source = ROOT / "package/msd-data-unlock"
        subprocess.run([os.environ.get("CC", "cc"), "-Wall", "-Wextra", "-Werror", "-pthread",
                        str(ROOT / "tests/msd-data-unlock/auth-driver.c"),
                        str(source / "auth-state.c"), str(source / "terminal.c"), str(source / "unlock.c"),
                        "-Wl,--wrap=open,--wrap=openat,--wrap=getuid,--wrap=geteuid,--wrap=fstat,--wrap=fchown,--wrap=mount,--wrap=umount2",
                        "-Wl,--wrap=fsync,--wrap=syncfs,--wrap=renameat,--wrap=unlinkat,--wrap=msd_terminal_open",
                        "-lcrypt", "-o", str(cls.binary)], check=True)
        cls.crypt = ctypes.CDLL("libcrypt.so.1")
        cls.crypt.crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        cls.crypt.crypt.restype = ctypes.c_char_p

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        (self.root / "data").mkdir(mode=0o700)
        (self.root / "runtime").mkdir(mode=0o700)
        (self.root / "readonly-shadow").write_bytes(SHADOW)
        (self.root / "readonly-shadow").chmod(0o600)
        self.hash = self.root / "data/etc/msd-auth/muromi.hash"

    def run_helper(self, mode, answers=(), uid=0, expected=0):
        pid, fd = pty.fork()
        if not pid:
            if mode == "native":
                os.setgroups([])
                os.setresgid(uid, uid, uid)
                os.setresuid(uid, uid, uid)
                os.environ.update(LD_PRELOAD=str(self.build.name + "/poison.so"),
                                  LD_AUDIT=str(self.build.name + "/poison.so"),
                                  LD_LIBRARY_PATH="/untrusted", LC_ALL="untrusted", LOCPATH="/untrusted")
            os.execl(str(self.binary), str(self.binary), str(self.root), mode, str(uid))
        transcript = b""
        complete = b""
        pending = list(answers)
        deadline = time.monotonic() + 15
        status = None
        try:
            while time.monotonic() < deadline:
                if select.select([fd], [], [], 0.05)[0]:
                    try:
                        chunk = os.read(fd, 8192)
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        chunk = b""
                    transcript += chunk
                    complete += chunk
                for secret in (PASSWORD, NEW):
                    self.assertNotIn(secret, transcript, "password disclosure")
                if pending and pending[0][0] in transcript:
                    prompt, answer = pending.pop(0)
                    transcript = transcript[transcript.index(prompt) + len(prompt):]
                    if isinstance(answer, int):
                        os.kill(pid, answer)
                    else:
                        os.write(fd, answer + b"\n")
                child, status = os.waitpid(pid, os.WNOHANG)
                if child:
                    self.assertEqual(os.waitstatus_to_exitcode(status), expected,
                                     transcript.decode(errors="replace"))
                    self.assertFalse(pending, "helper exited before prompts")
                    return complete
            self.fail("helper did not finish")
        finally:
            os.close(fd)
            if status is None or child == 0:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)

    def initialize(self):
        self.run_helper("initialize", [(b"Set a new password for muromi:", PASSWORD),
                                       (b"Enter the new password again:", PASSWORD)])

    def events(self):
        path = self.root / "events"
        lines = path.read_text().splitlines() if path.exists() else []
        path.unlink(missing_ok=True)
        return lines

    def test_sync_order_and_no_sync_on_read_paths(self):
        self.initialize()
        events = self.events()
        store = events.index("store")
        directory = events.index("dir-fsync", store)
        self.assertLess(directory, events.index("syncfs"))
        self.assertLess(events.index("syncfs"), events.index("progress-end"))
        self.assertEqual(events.count("syncfs"), 1)
        for mode, answers, uid, expected in (
            ("compose", [], 0, 0), ("initialize", [], 0, 0),
            ("passwd", [(b"Current password", NEW)], 1000, 1),
        ):
            self.run_helper(mode, answers, uid=uid, expected=expected)
            self.assertNotIn("syncfs", self.events())

    def test_sync_failure_retry_and_signal(self):
        for fault, expected, attempts in (("sync-fail", 1, 1), ("sync-eintr", 0, 2),
                                           ("sync-interrupt", 1, 1)):
            with self.subTest(fault=fault):
                (self.root / "runtime/recovery-used").touch(mode=0o600)
                transcript = self.run_helper("initialize-" + fault, [
                    (b"Set a new password for muromi:", PASSWORD),
                    (b"Enter the new password again:", PASSWORD)], expected=expected)
                events = self.events()
                self.assertEqual(events.count("syncfs"), attempts)
                self.assertLess(events.index("syncfs"), events.index("progress-end"))
                self.assertEqual(b"Password saved." in transcript, not expected)

    def test_sync_after_partial_store_cleanup_and_home_failure(self):
        transcript = self.run_helper("initialize-file-fail", [
            (b"Set a new password for muromi:", PASSWORD),
            (b"Enter the new password again:", PASSWORD)], expected=1)
        events = self.events()
        self.assertLess(events.index("cleanup"), events.index("syncfs"))
        self.assertLess(events.index("syncfs"), events.index("progress-end"))
        self.assertFalse(self.hash.exists())
        self.assertEqual(list(self.hash.parent.glob(".muromi.hash.*")), [])
        self.assertNotIn(b"Password saved.", transcript)
        (self.root / "data/home/muromi").rmdir()
        (self.root / "data/home/muromi").symlink_to(self.root / "readonly-shadow")
        self.run_helper("initialize", [(b"Set a new password for muromi:", PASSWORD),
                                       (b"Enter the new password again:", PASSWORD)], expected=1)
        events = self.events()
        self.assertEqual(events.count("syncfs"), 1)
        self.assertLess(events.index("syncfs"), events.index("progress-end"))

    def test_first_password_persists_and_restart_does_not_write(self):
        self.initialize()
        value = self.hash.read_bytes().strip()
        self.assertEqual(self.crypt.crypt(PASSWORD, value), value)
        self.assertNotEqual(self.crypt.crypt(NEW, value), value)
        self.assertEqual(self.hash.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "data/home/muromi").stat().st_mode & 0o777, 0o700)
        before = {p: (p.stat().st_mtime_ns, p.stat().st_ctime_ns)
                  for p in (self.root / "data").rglob("*")}
        self.run_helper("initialize")
        self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.stat().st_ctime_ns) for p in before})
        self.assertEqual((self.root / "runtime/shadow").read_bytes().splitlines()[0], SHADOW.splitlines()[0])

    def test_password_change_authenticates_and_uses_atomic_writer(self):
        self.initialize()
        self.events()
        old = self.hash.read_bytes()
        self.run_helper("passwd", [(b"Current password", NEW)], uid=1000, expected=1)
        self.assertEqual(self.hash.read_bytes(), old)
        self.assertNotIn("syncfs", self.events())
        self.run_helper("passwd", [(b"Current password", PASSWORD),
                                   (b"Set a new password for muromi", NEW),
                                   (b"Enter the new password again", NEW)], uid=1000)
        value = self.hash.read_bytes().strip()
        self.assertEqual(self.crypt.crypt(NEW, value), value)
        self.assertNotEqual(value, old.strip())
        events = self.events()
        self.assertEqual(events.count("syncfs"), 1)
        self.assertLess(events.index("syncfs"), events.index("progress-end", events.index("syncfs")))

    def test_empty_mismatch_and_interruption_do_not_commit(self):
        self.run_helper("initialize", [(b"Set a new password for muromi:", b""),
                                       (b"Set a new password for muromi:", PASSWORD),
                                       (b"Enter the new password again:", NEW),
                                       (b"Set a new password for muromi:", signal.SIGTERM)], expected=1)
        self.assertFalse(self.hash.exists())

    def test_recovery_forces_reset(self):
        self.initialize()
        self.events()
        (self.root / "runtime/recovery-used").touch(mode=0o600)
        self.run_helper("initialize", [(b"Set a new password for muromi:", NEW),
                                       (b"Enter the new password again:", NEW)])
        self.assertFalse((self.root / "runtime/recovery-used").exists())
        value = self.hash.read_bytes().strip()
        self.assertEqual(self.crypt.crypt(NEW, value), value)
        events = self.events()
        self.assertEqual(events.count("syncfs"), 1)
        self.assertLess(events.index("syncfs"), events.index("progress-end"))

    def test_invalid_boot_password_explains_length_and_charset_in_english(self):
        transcript = self.run_helper("initialize", [
            (b"Set a new password for muromi:", b"x" * 65),
            (b"Set a new password for muromi:", b"\xc3\xa9"),
            (b"Set a new password for muromi:", PASSWORD),
            (b"Enter the new password again:", PASSWORD)])
        self.assertEqual(transcript.count(b"Password must contain 1-64 printable ASCII characters. Try again."), 2)
        transcript.decode("ascii")

    def test_invalid_passwd_password_explains_length_and_charset_bilingually(self):
        self.initialize()
        transcript = self.run_helper("passwd", [
            (b"Current password", PASSWORD),
            (b"Set a new password for muromi", b"x" * 65),
            (b"Set a new password for muromi", b"\xc3\xa9"),
            (b"Set a new password for muromi", NEW),
            (b"Enter the new password again", NEW)], uid=1000)
        self.assertEqual(transcript.count(b"Password must contain 1-64 printable ASCII characters /"), 2)
        self.assertEqual(transcript.count("passwordは印字可能なASCIIの1-64文字で入力してください。".encode()), 2)

    def test_missing_invalid_and_unknown_state_do_not_override_root(self):
        self.run_helper("compose")
        self.assertEqual((self.root / "runtime/shadow").read_bytes(), SHADOW)
        self.hash.parent.mkdir(parents=True)
        self.hash.write_bytes(b"$6$invalid")
        (self.root / "data/etc/shadow").write_bytes(b"root:$6$stale:0:0:99999:7:::\n")
        (self.root / "data/etc/sudoers").write_bytes(b"muromi ALL=NOPASSWD: ALL")
        self.run_helper("compose")
        self.assertEqual((self.root / "runtime/shadow").read_bytes(), SHADOW)
        self.hash.unlink()
        self.hash.symlink_to(self.root / "readonly-shadow")
        self.run_helper("compose")
        self.assertEqual((self.root / "runtime/shadow").read_bytes(), SHADOW)
        self.initialize()
        self.assertFalse(self.hash.is_symlink())

    def test_refuses_root_password_unknown_accounts_and_secret_arguments(self):
        for mode, uid in (("passwd", 0), ("root", 0), ("root", 1000), ("inject", 0),
                          ("compose", 1000), ("passwd", 1001), ("target", 0),
                          ("target", 1000), ("option", 1000)):
            with self.subTest(mode=mode, uid=uid):
                self.run_helper(mode, uid=uid, expected=2)
        self.assertFalse(self.hash.exists())

    def test_closed_standard_fds_are_replaced_and_bad_null_is_rejected(self):
        self.initialize()
        old = self.hash.read_bytes()
        for mode, old_password, new_password in (("closed-fds", PASSWORD, NEW),
                                                  ("redirect-fds", NEW, PASSWORD)):
            self.run_helper(mode, [(b"Current password", old_password),
                                   (b"Set a new password for muromi", new_password),
                                   (b"Enter the new password again", new_password)], uid=1000)
        current = self.hash.read_bytes()
        self.assertNotEqual(old, current)
        self.run_helper("bad-null", uid=1000, expected=1)
        self.assertEqual(self.hash.read_bytes(), current)
        self.assertEqual((self.root / "readonly-shadow").read_bytes(), SHADOW)

    @unittest.skipUnless(os.environ.get("MSD_TEST_SETUID") == "1", "requires isolated setuid-capable container")
    def test_native_setuid_loader_and_real_uid(self):
        self.initialize()
        poison = Path(self.build.name) / "poison.so"
        subprocess.run(["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(poison)],
                       input='#include <unistd.h>\n__attribute__((constructor)) static void probe(void) { _exit(99); }\n',
                       text=True, check=True)
        negative = subprocess.run([str(self.binary)], env=dict(os.environ, LD_PRELOAD=str(poison)))
        self.assertEqual(negative.returncode, 99)
        self.binary.chmod(0o4755)
        Path(self.build.name).chmod(0o755)
        self.root.chmod(0o755)
        try:
            self.run_helper("native", [(b"Current password", PASSWORD),
                                       (b"Set a new password for muromi", NEW),
                                       (b"Enter the new password again", NEW)], uid=1000)
            self.run_helper("native", uid=1001, expected=2)
            value = self.hash.read_bytes().strip()
            self.assertEqual(self.crypt.crypt(NEW, value), value)
        finally:
            self.binary.chmod(0o755)

    def test_state_directory_swap_never_follows_the_replacement_symlink(self):
        self.initialize()
        old = self.hash.read_bytes()
        outside = self.root / "outside"
        outside.mkdir(mode=0o700)
        (outside / "muromi.hash").write_bytes(old)
        (outside / "muromi.hash").chmod(0o600)
        self.run_helper("race", [(b"Current password", PASSWORD),
                                 (b"Set a new password for muromi", NEW),
                                 (b"Enter the new password again", NEW)], uid=1000, expected=1)
        self.assertEqual((outside / "muromi.hash").read_bytes(), old)
        self.assertEqual((self.root / "data/etc/held/muromi.hash").read_bytes(), old)

    def test_invalid_readonly_shadow_is_not_published(self):
        (self.root / "readonly-shadow").chmod(0o644)
        self.run_helper("compose", expected=1)
        self.assertFalse((self.root / "runtime/shadow").exists())

    def test_symlink_home_is_not_followed(self):
        (self.root / "data/home").mkdir()
        outside = self.root / "outside"
        outside.mkdir(mode=0o755)
        (self.root / "data/home/muromi").symlink_to(outside)
        self.run_helper("initialize", [(b"Set a new password for muromi:", PASSWORD),
                                       (b"Enter the new password again:", PASSWORD)], expected=1)
        self.assertFalse(self.hash.exists())
        self.assertEqual(outside.stat().st_mode & 0o777, 0o755)

    def test_init_policy_and_development_skip(self):
        directory = ROOT / "board/cardputerzero/rootfs-overlay/etc/init.d"
        overlay = (directory / "S03msd-etc-overlay").read_text()
        self.assertNotIn("lowerdir=/data", overlay)
        self.assertIn("lowerdir=/run/msd-auth/readonly,", overlay)
        for policy in ("passwd", "group", "sudoers", "sudoers.d", "sudo.conf", "nsswitch.conf",
                       "pam.d", "securetty", "inittab", "init.d", "ssl", "rauc"):
            self.assertIn(policy, overlay.split("for policy in ", 1)[1].split("; do", 1)[0].split())
        self.assertIn('mount -o remount,bind,ro "/etc/$policy" || stop_boot', overlay)
        self.assertIn("/usr/sbin/msd-auth compose || stop_boot", overlay)
        first = (directory / "S04msd-auth").read_text()
        self.assertLess(first.index("VARIANT_ID=dev"), first.index("/usr/sbin/msd-auth initialize"))
        self.assertIn('/usr/sbin/msd-auth initialize "$mode" || stop_boot', first)


if __name__ == "__main__":
    unittest.main()
