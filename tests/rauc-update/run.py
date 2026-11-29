#!/usr/bin/env python3
"""Exercise the only product update entry point with bounded local fixtures."""

import fcntl
import importlib.util
import json
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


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
                for label in ("Acquiring update lock / 更新lockの取得",
                              "Validating running slot / 実行slotの照合",
                              "Confirming user consent / 利用者の同意確認"):
                    for percent in (0, 100):
                        self.assertIn(f"{label}: {percent}%; Safe to cancel / 中断できます",
                                      result.stdout)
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


class QemuHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "writer_measure", ROOT / "board/cardputerzero/tools/bench/rauc-writer-qemu.py")
        cls.measure = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.measure)

    def test_partition_counter_and_byte_delta(self):
        before = self.measure.partition_counters(
            "\n".join(f"MSD_PART_{p}={p}" for p in (2, 3, 5, 6)))
        after = dict(before, **{})
        after[3] += 1
        self.assertEqual(self.measure.deltas(before, after), {2: 0, 3: 512, 5: 0, 6: 0})

    def test_missing_duplicate_and_negative_counters_fail_closed(self):
        valid = "\n".join(f"MSD_PART_{p}=1" for p in (2, 3, 5, 6))
        for text in ("", "MSD_PART_2=1", valid + "\nMSD_PART_2=1", valid.replace("2=1", "2=-1")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.measure.partition_counters(text)
        with self.assertRaises(ValueError):
            self.measure.deltas({p: 1 for p in (2, 3, 5, 6)}, {p: 0 for p in (2, 3, 5, 6)})
        with self.assertRaises(ValueError):
            self.measure.deltas({}, {})

    def test_command_separates_prompt_from_counter_lines(self):
        class Session:
            text = b"# "

            def send(self, value):
                self.sent = value

            def receive(self, _marker, _timeout):
                self.text += (b"\r\nMSD_WRITER_0_BEGIN\r\n"
                              b"MSD_PART_2=0\r\nMSD_PART_3=8\r\n"
                              b"MSD_PART_5=0\r\nMSD_PART_6=0\r\n"
                              b"MSD_WRITER_0_STATUS=0\r\nMSD_WRITER_0_END\r\n# ")

        session = Session()
        probe = self.measure.Probe("test", 100, "A", None, [], 1)
        reply = probe.command(session, "counter command")
        self.assertTrue(session.sent.startswith(b"printf '\\nMSD_WRITER_0_BEGIN\\n'; "))
        self.assertEqual(self.measure.partition_counters(reply), {2: 0, 3: 8, 5: 0, 6: 0})

    def test_failed_preflight_is_preserved_without_starting_qemu(self):
        m = self.measure
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "build/images").mkdir(parents=True)
            (root / "build/images/sdcard.img").write_bytes(b"source image")
            args = m.argparse.Namespace(build=root / "build", output_dir=root / "out", boot_timeout=1)
            with mock.patch.object(m.argparse.ArgumentParser, "parse_args", return_value=args), \
                    mock.patch.object(m.subprocess, "check_output",
                                      side_effect=["fixture\n", FileNotFoundError("compiler")]), \
                    mock.patch.object(m.BOOT, "supervise") as supervise:
                with self.assertRaises(FileNotFoundError):
                    m.main()
            supervise.assert_not_called()
            result = json.loads((root / "out/result.json").read_text())
            self.assertEqual(result["status"], "failed")
            self.assertIn("FileNotFoundError", result["error"])
            self.assertTrue(result["input_unchanged"])

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("mcopy", "mformat", "mtype")),
                         "mtools are needed for real FAT fixtures")
    def test_boot_fixtures_are_distinct_and_leave_source_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "base.fat"
            with source.open("wb") as stream:
                stream.truncate(1440 * 1024)
            subprocess.run(["mformat", "-i", str(source), "-f", "1440", "::"], check=True)
            before = source.read_bytes()
            results = []
            for version in (200, 300):
                folder = root / str(version)
                folder.mkdir()
                image = folder / "boot.img"
                self.measure.boot_fixture(source, image, version)
                self.assertEqual(subprocess.check_output([
                    "mtype", "-i", str(image), "::/msd-writer-fixture-version.txt"]),
                    f"format=1\nversion={version}\n".encode())
                self.assertEqual(list(folder.iterdir()), [image])
                results.append(image.read_bytes())
            self.assertNotEqual(*results)
            self.assertEqual(source.read_bytes(), before)

    def test_boot_fixture_copy_error_aborts_without_modifying_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "base.fat"
            source.write_bytes(b"original FAT image")
            with mock.patch.object(self.measure.subprocess, "run",
                                   side_effect=subprocess.CalledProcessError(1, "mcopy")):
                with self.assertRaises(subprocess.CalledProcessError):
                    self.measure.boot_fixture(source, root / "boot.img", 200)
            self.assertEqual(source.read_bytes(), b"original FAT image")
            self.assertEqual({p.name for p in root.iterdir()}, {"base.fat", "boot.img"})


if __name__ == "__main__":
    unittest.main()
