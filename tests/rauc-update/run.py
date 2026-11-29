#!/usr/bin/env python3
"""Exercise the only product update entry point with bounded local fixtures."""

import fcntl
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "board/cardputerzero/rootfs-overlay"
ENTRY = OVERLAY / "usr/sbin/msd-rauc-update"
LIBEXEC = OVERLAY / "usr/libexec/msd"


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / "bin"
        self.lib = self.root / "lib"
        self.bin.mkdir()
        self.lib.mkdir()
        self.run = self.root / "run"
        self.bundle = self.root / "local.raucb"
        self.bundle.write_text("original bundle")
        self.partition = self.root / "partition"
        self.partition.write_text("old inactive slot")
        self.log = self.root / "calls"
        self.log.touch()
        self.info = self.root / "info.json"
        self.metadata = {"version": "101", "images": [
            {"boot": {"size": 8, "checksum": "a" * 64}},
            {"rootfs": {"size": 8, "checksum": "b" * 64}}]}
        self.write_info()
        self.version = self.root / "version"
        self.version.write_text("100\n")
        self.floor = self.root / "floor"
        self.floor.mkdir()
        (self.floor / "min-version").write_text("format=1\nversion=100\n")
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        MSD_RAUC_LIBEXEC_DIR=str(self.lib), MSD_RAUC_RUN_DIR=str(self.run),
                        MSD_RAUC_VERSION_PATH=str(self.version), MSD_RAUC_STATE_DIR=str(self.floor),
                        TEST_LOG=str(self.log), TEST_INFO=str(self.info),
                        TEST_PARTITION=str(self.partition), TEST_SOURCE=str(self.bundle))
        for name in ("rauc-version", "rauc-common.sh", "rauc-image-info.awk"):
            (self.lib / name).symlink_to(LIBEXEC / name)
        self.shim(self.lib / "msd-boot-info", """
printf 'boot-info\\n' >> "$TEST_LOG"
[ "${TEST_FAIL:-}" != boot-info ] || exit 12
printf 'slot=%s\\ntryboot=%s\\n' "${TEST_SLOT:-A}" "${TEST_TRIAL:-0}"
""")
        for name, operation in (("rauc-readback", "readback"), ("rauc-bootloader", "primary")):
            self.shim(self.lib / name, f"""
printf '{operation} %s\\n' "$*" >> "$TEST_LOG"
[ "${{TEST_FAIL:-}}" != {operation} ] || exit 13
""")
        self.shim(self.bin / "rauc", """
printf 'rauc %s\\n' "$*" >> "$TEST_LOG"
operation=
for arg do
    case "$arg" in info|install) operation=$arg ;; esac
done
[ "${TEST_FAIL:-}" != "$operation" ] || exit 14
case "$operation" in
    info)
        sleep "${TEST_DELAY:-0}"
        if [ "${TEST_CHANGE_SOURCE:-0}" = 1 ]; then
            printf 'changed source' > "$TEST_SOURCE"
        fi
        cat "$TEST_INFO"
        ;;
    install)
        for arg do bundle=$arg; done
        cp "$bundle" "$TEST_PARTITION"
        ;;
    *) exit 15 ;;
esac
""")
        self.shim(self.bin / "reboot", """
printf 'reboot %s\\n' "$*" >> "$TEST_LOG"
[ "${TEST_FAIL:-}" != reboot ]
""")

    @staticmethod
    def shim(path, content):
        path.write_text("#!/bin/sh\nset -eu\n" + content)
        path.chmod(0o755)

    def write_info(self):
        self.info.write_text(json.dumps(self.metadata))

    def invoke(self, *args, success=False, confirm=True):
        command = ["sh", str(ENTRY), "install"]
        if confirm:
            command.append("--test-confirm")
        command.extend(str(arg) for arg in (args or (self.bundle,)))
        result = subprocess.run(command, env=self.env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def assert_not_installed(self):
        self.assertEqual(self.partition.read_text(), "old inactive slot")
        log = self.log.read_text()
        self.assertNotIn(" install ", log)
        self.assertNotIn("primary ", log)
        self.assertNotIn("reboot ", log)

    def test_success_both_directions_and_fixed_configuration(self):
        for slot, target in (("A", "B"), ("B", "A")):
            with self.subTest(slot=slot):
                self.env["TEST_SLOT"] = slot
                self.log.write_text("")
                result = self.invoke(success=True)
                log = self.log.read_text()
                self.assertIn("rauc --conf=/usr/lib/rauc/system.conf --keyring=/usr/lib/rauc/ca.pem ", log)
                self.assertIn(f"--confopt=system:data-directory={self.run}/.update.", log)
                self.assertIn("rauc --conf=/usr/lib/rauc/system.conf install ", log)
                self.assertIn(f"readback {target} ", log)
                self.assertIn(f"primary set-primary {target}", log)
                self.assertIn("reboot 0 tryboot", log)
                self.assertLess(log.index("readback "), log.index("primary "))
                self.assertEqual(self.partition.read_text(), "original bundle")
                self.assertIn("Do not interrupt or power off", result.stdout)
                self.assertIn("中断・電源断をしないでください", result.stdout)
                self.assertIn("100%", result.stdout)
                self.assertFalse(list(self.run.glob(".update.*")))

    def test_lock_rejection_precedes_boot_checks(self):
        self.run.mkdir()
        with (self.run / "update.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.invoke()
        self.assertEqual(self.log.read_text(), "")
        self.assert_not_installed()

    def test_noninteractive_confirmation_is_rejected(self):
        self.invoke(confirm=False)
        self.assert_not_installed()
        self.assertNotIn("rauc ", self.log.read_text())

    def test_interactive_yes_and_no(self):
        for answer in ("n", "y"):
            with self.subTest(answer=answer):
                master, slave = pty.openpty()
                try:
                    process = subprocess.Popen(["sh", str(ENTRY), "install", str(self.bundle)],
                                               env=self.env, stdin=slave, stdout=slave, stderr=slave)
                    os.close(slave)
                    slave = None
                    transcript = b""
                    while b"[y/N] " not in transcript:
                        self.assertTrue(select.select([master], [], [], 10)[0])
                        transcript += os.read(master, 8192)
                    os.write(master, (answer + "\n").encode())
                    self.assertEqual(process.wait(timeout=20) == 0, answer == "y")
                finally:
                    os.close(master)
                    if slave is not None:
                        os.close(slave)
                if answer == "n":
                    self.assert_not_installed()

    def test_trial_and_invalid_slot_are_rejected_before_info(self):
        for key, value in (("TEST_TRIAL", "1"), ("TEST_SLOT", "C")):
            with self.subTest(key=key):
                self.env[key] = value
                self.invoke()
                del self.env[key]
                self.assert_not_installed()
                self.assertNotIn("rauc ", self.log.read_text())

    def test_old_same_and_malformed_versions_do_not_write_slots(self):
        for version in ("99", "100", "0", "01", "", " 101", "101\n", 101, None):
            with self.subTest(version=version):
                self.metadata["version"] = version
                self.write_info()
                self.invoke()
                self.assert_not_installed()

    def test_missing_and_corrupt_floor_fail_closed(self):
        for contents in (None, "", "format=1\nversion=0\n", "format=2\nversion=100\n"):
            with self.subTest(contents=contents):
                path = self.floor / "min-version"
                if contents is None:
                    path.unlink()
                else:
                    path.write_text(contents)
                self.invoke()
                self.assert_not_installed()

    def test_floor_above_bundle_rejects_before_install(self):
        (self.floor / "min-version").write_text("format=1\nversion=102\n")
        self.invoke()
        self.assert_not_installed()

    def test_empty_and_duplicate_metadata_are_rejected(self):
        for text in ("", "{}", self.info.read_text().replace('"version":', '"version":"102","version":')):
            with self.subTest(metadata=text):
                self.info.write_text(text)
                self.invoke()
                self.assert_not_installed()

    def test_ram_copy_failure_prevents_info_and_install(self):
        self.shim(self.bin / "cp", "exit 19\n")
        self.invoke()
        self.assert_not_installed()
        self.assertNotIn("rauc ", self.log.read_text())

    def test_nonfiles_old_format_and_unsupported_options(self):
        symlink = self.root / "symlink.raucb"
        symlink.symlink_to(self.bundle)
        fifo = self.root / "fifo.raucb"
        os.mkfifo(fifo)
        for args in ((symlink,), (fifo,), (self.root,), ("-",), ("https://example.com/a.raucb",),
                     ("old.tar",), ("--allow-downgrade", self.bundle), ()):
            with self.subTest(args=args):
                if args:
                    self.invoke(*args)
                else:
                    result = subprocess.run(["sh", str(ENTRY)], env=self.env, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                self.assert_not_installed()

    def test_each_stage_failure_stops_before_activation_or_reboot(self):
        for failed in ("boot-info", "info", "install", "readback", "primary", "reboot"):
            with self.subTest(stage=failed):
                self.env["TEST_FAIL"] = failed
                self.log.write_text("")
                self.partition.write_text("old inactive slot")
                result = self.invoke()
                self.assertIn(" / ", result.stderr)
                log = self.log.read_text()
                if failed in ("boot-info", "info"):
                    self.assert_not_installed()
                if failed == "install":
                    self.assertEqual(self.partition.read_text(), "old inactive slot")
                    self.assertNotIn("readback ", log)
                if failed == "readback":
                    self.assertNotIn("primary ", log)
                if failed != "reboot":
                    self.assertNotIn("reboot ", log)

    def test_same_private_snapshot_is_used_after_source_changes(self):
        self.env["TEST_CHANGE_SOURCE"] = "1"
        self.invoke(success=True)
        self.assertEqual(self.bundle.read_text(), "changed source")
        self.assertEqual(self.partition.read_text(), "original bundle")

    def test_long_stage_has_elapsed_bilingual_progress(self):
        self.env["TEST_DELAY"] = "2"
        result = self.invoke(success=True)
        self.assertIn("elapsed=1s / 経過=1秒", result.stdout)


if __name__ == "__main__":
    unittest.main()
