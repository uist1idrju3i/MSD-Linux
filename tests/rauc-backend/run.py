#!/usr/bin/env python3
"""Host controls for the RAUC custom backend's persistent-state boundaries."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-bootloader"
scope_spec = importlib.util.spec_from_file_location("process_scope", ROOT / "tests/process_scope.py")
scope_module = importlib.util.module_from_spec(scope_spec)
scope_spec.loader.exec_module(scope_module)
ProcessScope = scope_module.ProcessScope


def wait_process_stopped(pid, timeout=2):
    deadline = time.monotonic() + timeout
    while True:
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            return True
        if state == "Z":
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)


class ProcessWait(unittest.TestCase):
    def test_waits_for_zombie(self):
        with mock.patch.object(Path, "read_text", side_effect=["1 (sleep) R 0", "1 (sleep) Z 0"]), \
                mock.patch.object(time, "sleep") as pause:
            self.assertTrue(wait_process_stopped(1))
            pause.assert_called_once()

    def test_disappearance_is_stopped(self):
        for error in (FileNotFoundError(), ProcessLookupError()):
            with self.subTest(error=error), mock.patch.object(Path, "read_text", side_effect=error):
                self.assertTrue(wait_process_stopped(1))

    def test_live_process_reaches_deadline(self):
        with mock.patch.object(Path, "read_text", return_value="1 (sleep) R 0"):
            self.assertFalse(wait_process_stopped(1, timeout=0))


class Backend(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.root.chmod(0o755)
        self.dt = self.root / "dt"
        self.p1 = self.root / "p1"
        self.state = self.root / "state"
        self.markers = self.root / "markers"
        self.sys = self.root / "sys"
        self.bin = self.root / "bin"
        self.logs = self.root / "logs"
        for path in (self.dt, self.p1, self.markers, self.bin, self.logs):
            path.mkdir()
        self.logs.chmod(0o777)
        for part in (5, 6):
            path = self.sys / f"mmcblk0p{part}"
            path.mkdir(parents=True)
            (path / "dev").write_text(f"179:{part}\n")
        self.cmdline = self.root / "cmdline"
        self.env = dict(os.environ, MSD_RAUC_DT_DIR=str(self.dt), MSD_RAUC_P1_DIR=str(self.p1),
                        MSD_RAUC_LIBEXEC_DIR=str(BACKEND.parent),
                        MSD_RAUC_STATE_DIR=str(self.state), MSD_RAUC_READBACK_DIR=str(self.markers),
                        MSD_RAUC_SYS_BLOCK_DIR=str(self.sys), MSD_RAUC_CMDLINE_PATH=str(self.cmdline),
                        MSD_RAUC_ROOT_PATH=str(self.root), PATH=str(self.bin) + ":" + os.environ["PATH"],
                        MSD_RAUC_TEST_LOG=str(self.logs))
        self.write_shim("mkdir", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$MSD_RAUC_TEST_LOG/mkdir"\n'
                        f'exec "{shutil.which("mkdir")}" "$@"\n')
        self.write_shim("fsync", '''#!/bin/sh
printf '%s\n' "$1" >> "$MSD_RAUC_TEST_LOG/fsync"
case "${MSD_RAUC_TEST_FAIL:-}:$1" in
    state-file:*/.bootstate.*|autoboot-file:*/autoboot.txt.new) exit 1 ;;
esac
exit 0
''')
        self.autoboot("A")
        self.current("A", 0)
        self.write_shim("msd-syncfs", '''#!/bin/sh
printf '%s\n' "$*" >> "$MSD_RAUC_TEST_LOG/syncfs"
[ "${MSD_RAUC_TEST_SYNCFS_FAIL:-0}" = 0 ]
''')

    def write_shim(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def autoboot(self, primary):
        default, trial = (2, 3) if primary == "A" else (3, 2)
        (self.p1 / "autoboot.txt").write_text(
            f"[all]\ntryboot_a_b=1\nboot_partition={default}\n[tryboot]\nboot_partition={trial}\n")

    def current(self, slot, trial):
        self.cmdline.write_text(f"root=/dev/untrusted rauc.slot={slot} quiet\n")
        (self.dt / "partition").write_bytes(struct.pack(">I", 2 if slot == "A" else 3))
        (self.dt / "tryboot").write_bytes(struct.pack(">I", trial))
        self.env["MSD_RAUC_ROOT_DEV"] = str(os.makedev(179, 5 if slot == "A" else 6))

    def bootstate(self, trying="", bad=""):
        self.state.mkdir(exist_ok=True)
        text = f"format=1\ntrying={trying}\nbad={bad}\n"
        (self.state / "bootstate").write_text(text)
        return text

    def marker(self, slot):
        (self.markers / f"readback-ok-{slot}").write_text(f"format=1\nslot={slot}\n")

    def snapshot(self):
        result = {}
        for base in (self.p1, self.state):
            for path in (base, *sorted(base.rglob("*"))):
                if not path.exists():
                    result[str(path)] = None
                    continue
                stat = path.lstat()
                result[str(path)] = (stat.st_mode, stat.st_mtime_ns, stat.st_ino,
                                      hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None)
        return result

    def run_backend(self, *args, success=True, unprivileged=False):
        options = {}
        if unprivileged and os.geteuid() == 0:
            caps = int(next(line.split()[1] for line in Path("/proc/self/status").read_text().splitlines()
                            if line.startswith("CapEff:")), 16)
            if caps & (1 << 1):
                self.assertEqual(caps & ((1 << 6) | (1 << 7)), (1 << 6) | (1 << 7),
                                 "Cannot drop root's DAC override for the permission test")
                def drop():
                    os.setgroups([])
                    os.setgid(65534)
                    os.setuid(65534)
                options["preexec_fn"] = drop
        result = subprocess.run(["/bin/sh", str(BACKEND), *args], env=self.env,
                                text=True, capture_output=True, **options)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def unchanged(self, *args, success=True):
        before = self.snapshot()
        result = self.run_backend(*args, success=success)
        self.assertEqual(before, self.snapshot(), result.stderr)
        return result.stdout

    def test_gets_are_read_only_across_empty_pending_bad_and_committed_states(self):
        states = [None, ""] + [f"format=1\ntrying={trying}\nbad={bad}\n"
                               for trying in ("", "A", "B") for bad in ("", "A", "B", "A B")]
        for primary in ("A", "B"):
            self.autoboot(primary)
            for text in states:
                if self.state.exists():
                    shutil.rmtree(self.state)
                if text is not None:
                    self.state.mkdir()
                    (self.state / "bootstate").write_text(text)
                for current, trial in (("A", 0), ("A", 1), ("B", 0), ("B", 1)):
                    self.current(current, trial)
                    with self.subTest(primary=primary, state=text, current=current, trial=trial):
                        self.assertEqual(self.unchanged("get-primary"), primary + "\n")
                        for slot in ("A", "B"):
                            if slot == primary:
                                expected = "good\n"
                            elif not text:
                                expected = "bad\n"
                            else:
                                values = dict(line.split("=", 1) for line in text.splitlines())
                                expected = ("bad\n" if slot == values["trying"] or
                                            slot in values["bad"].split() else "good\n")
                            self.assertEqual(self.unchanged("get-state", slot), expected)
                        pending = (current + "\n" if text and trial == 1 and
                                   dict(line.split("=", 1) for line in text.splitlines())["trying"] == current else "")
                        self.assertEqual(self.unchanged("get-pending"), pending)
        self.assertFalse((self.logs / "mkdir").exists())
        self.assertFalse((self.logs / "fsync").exists())

    def test_missing_empty_and_valid_empty_state_have_distinct_fallback_states(self):
        self.assertEqual(self.unchanged("get-state", "B"), "bad\n")
        self.state.mkdir()
        (self.state / "bootstate").write_text("")
        self.assertEqual(self.unchanged("get-state", "B"), "bad\n")
        self.bootstate()
        self.assertEqual(self.unchanged("get-state", "B"), "good\n")

    def test_corrupt_bootstate_fails_without_repair(self):
        states = ["format=2\ntrying=\nbad=\n", "format=1\ntrying=C\nbad=\n",
                  "format=1\ntrying=\nbad=C\n", "format=1\ntrying=\nbad=A A\n",
                  "format=1\ntrying=\nbad=AA\n", "format=1\ntrying=\n",
                  "format=1\ntrying=\nbad=\nformat=1\n", "format=1\ntrying=\nbad=\nextra=x\n",
                  "format=1\ntrying=\nbad=\n\n", "format=1\ntrying=\nbad=$(touch unsafe)\n"]
        for text in states:
            self.bootstate()
            (self.state / "bootstate").write_text(text)
            with self.subTest(state=text):
                self.assertEqual(self.unchanged("get-primary"), "A\n")
                for slot in ("A", "B"):
                    self.unchanged("get-state", slot, success=False)
                self.unchanged("get-pending", success=False)
                self.unchanged("set-state", "B", "bad", success=False)
        self.assertFalse((self.logs / "mkdir").exists())

    def test_invalid_autoboot_is_not_repaired(self):
        for text in ("", "boot_partition=2\n[tryboot]\nboot_partition=3\n",
                     "tryboot_a_b=1\nboot_partition=2\n[tryboot]\nboot_partition=2\n",
                     "tryboot_a_b=1\nboot_partition=4\n[tryboot]\nboot_partition=3\n",
                     "tryboot_a_b=1\nboot_partition=2\nboot_partition=2\n[tryboot]\nboot_partition=3\n"):
            (self.p1 / "autoboot.txt").write_text(text)
            for command in (("get-primary",), ("get-state", "A"), ("set-primary", "B")):
                self.unchanged(*command, success=False)

    def test_each_identity_mismatch_rejects_all_set_operations_without_writes(self):
        cases = (("cmdline", ""), ("cmdline", "rauc.slot=C"),
                 ("cmdline", "rauc.slot=A rauc.slot=A"), ("cmdline", "rauc.slot=B"),
                 ("partition", struct.pack(">I", 3)), ("partition", b""),
                 ("partition", b"\x00\x00\x02"), ("tryboot", struct.pack(">I", 2)),
                 ("tryboot", b""), ("root", str(os.makedev(179, 6))), ("root", "bad"),
                 ("root", "999999999999999999999"), ("sys", ""), ("sys", "179:6\n"))
        self.marker("B")
        for field, value in cases:
            self.current("A", 0)
            (self.sys / "mmcblk0p5/dev").write_text("179:5\n")
            if field == "cmdline":
                self.cmdline.write_text(value)
            elif field in ("partition", "tryboot"):
                (self.dt / field).write_bytes(value)
            elif field == "root":
                self.env["MSD_RAUC_ROOT_DEV"] = value
            else:
                (self.sys / "mmcblk0p5/dev").write_text(value)
            for command in (("set-primary", "B"), ("set-state", "B", "bad"), ("set-state", "A", "good")):
                with self.subTest(field=field, value=value, command=command):
                    self.unchanged(*command, success=False)
        self.assertFalse((self.logs / "mkdir").exists())
        self.assertFalse((self.logs / "fsync").exists())

    def test_missing_identity_files_reject_without_writes(self):
        for path in (self.cmdline, self.dt / "partition", self.dt / "tryboot",
                     self.sys / "mmcblk0p5/dev", self.sys / "mmcblk0p6/dev"):
            original = path.read_bytes()
            path.unlink()
            self.unchanged("set-state", "B", "bad", success=False)
            path.write_bytes(original)

    def test_actual_stat_and_extended_device_number_decode(self):
        self.env.pop("MSD_RAUC_ROOT_DEV")
        dev = self.root.stat().st_dev
        (self.sys / "mmcblk0p5/dev").write_text(f"{os.major(dev)}:{os.minor(dev)}\n")
        self.run_backend("set-state", "B", "bad")
        self.env["MSD_RAUC_ROOT_DEV"] = str(os.makedev(259, 1297))
        (self.sys / "mmcblk0p5/dev").write_text("259:1297\n")
        self.unchanged("set-state", "B", "bad")

    def test_activation_requires_a_well_formed_target_marker(self):
        marker = self.markers / "readback-ok-B"
        for text in (None, "", "format=2\nslot=B\n", "format=1\nslot=A\n",
                     "format=1\nslot=B\nextra=x\n", "slot=B\nformat=1\n"):
            if text is not None:
                marker.write_text(text)
            self.unchanged("set-primary", "B", success=False)
        marker.unlink()
        marker.symlink_to(self.cmdline)
        self.unchanged("set-primary", "B", success=False)
        self.assertFalse(self.state.exists())

    def test_set_primary_only_saves_trying_and_removes_target_bad(self):
        for primary, target in (("A", "B"), ("B", "A")):
            self.autoboot(primary)
            self.current(primary, 0)
            self.bootstate(trying=primary, bad="B A")
            self.marker(target)
            before = (self.p1 / "autoboot.txt").read_bytes()
            self.run_backend("set-primary", target)
            self.assertEqual((self.p1 / "autoboot.txt").read_bytes(), before)
            self.assertEqual((self.state / "bootstate").read_text(),
                             f"format=1\ntrying={target}\nbad={primary}\n")
            self.unchanged("set-primary", target)

    def test_bad_refuses_current_and_committed_primary(self):
        self.current("B", 1)
        for target in ("A", "B"):
            self.unchanged("set-state", target, "bad", success=False)
            self.unchanged("set-primary", target, success=False)

    def test_bad_clears_trying_and_is_idempotent(self):
        self.bootstate(trying="B", bad="A")
        self.run_backend("set-state", "B", "bad")
        self.assertEqual((self.state / "bootstate").read_text(), "format=1\ntrying=\nbad=A B\n")
        self.unchanged("set-state", "B", "bad")

    def test_good_requires_trial_current_pending_and_firmware_target(self):
        for current, trial, trying in (("A", 0, "B"), ("B", 0, "B"),
                                       ("A", 1, "B"), ("B", 1, ""), ("B", 1, "A")):
            self.current(current, trial)
            self.bootstate(trying=trying)
            self.unchanged("set-state", "B", "good", success=False)
        self.current("B", 1)
        self.bootstate(trying="B")
        self.autoboot("B")
        self.unchanged("set-state", "B", "good", success=False)

    def test_good_commits_then_is_write_free_after_normal_reboot(self):
        self.bootstate(trying="B", bad="B")
        self.current("B", 1)
        self.run_backend("set-state", "B", "good")
        self.assertEqual(self.unchanged("get-primary"), "B\n")
        self.assertEqual((self.state / "bootstate").read_text(), "format=1\ntrying=\nbad=\n")
        calls = (self.logs / "fsync").read_text().splitlines()
        self.assertEqual(calls[:2], [str(self.p1 / "autoboot.txt.new"), str(self.p1)])
        self.assertTrue(calls[2].startswith(str(self.state / ".bootstate.")))
        self.assertEqual(calls[3:], [str(self.state)])
        self.current("B", 0)
        self.unchanged("set-state", "B", "good")
        self.assertEqual((self.logs / "fsync").read_text().splitlines(), calls)

    def test_normal_primary_good_does_not_create_state_directory(self):
        self.unchanged("set-state", "A", "good")
        self.assertFalse(self.state.exists())
        self.assertFalse((self.logs / "mkdir").exists())

    def test_power_cut_after_autoboot_replacement_needs_no_get_reconcile(self):
        old_state = self.bootstate(trying="B", bad="B")
        self.current("B", 1)
        self.env["MSD_RAUC_TEST_FAIL"] = "state-file"
        self.run_backend("set-state", "B", "good", success=False)
        self.assertEqual((self.state / "bootstate").read_text(), old_state)
        for trial in (1, 0):
            self.current("B", trial)
            self.assertEqual(self.unchanged("get-primary"), "B\n")
            self.assertEqual(self.unchanged("get-state", "B"), "good\n")
            self.assertEqual(self.unchanged("get-state", "A"), "good\n")
        self.unchanged("set-state", "B", "good")
        self.assertEqual((self.state / "bootstate").read_text(), old_state)
        self.env.pop("MSD_RAUC_TEST_FAIL")
        self.marker("A")
        self.run_backend("set-primary", "A")
        self.assertEqual((self.state / "bootstate").read_text(), "format=1\ntrying=A\nbad=B\n")

    def test_state_fsync_failure_preserves_old_file(self):
        old_state = self.bootstate()
        self.env["MSD_RAUC_TEST_FAIL"] = "state-file"
        self.run_backend("set-state", "B", "bad", success=False)
        self.assertEqual((self.state / "bootstate").read_text(), old_state)
        self.assertEqual(sorted(p.name for p in self.state.iterdir()), ["bootstate"])

    def test_autoboot_fsync_failure_preserves_both_old_files(self):
        old_state = self.bootstate(trying="B")
        old_autoboot = (self.p1 / "autoboot.txt").read_bytes()
        self.current("B", 1)
        self.env["MSD_RAUC_TEST_FAIL"] = "autoboot-file"
        self.run_backend("set-state", "B", "good", success=False)
        self.assertEqual((self.p1 / "autoboot.txt").read_bytes(), old_autoboot)
        self.assertEqual((self.state / "bootstate").read_text(), old_state)

    def test_unwritable_state_directory_preserves_old_file(self):
        old = self.bootstate()
        self.state.chmod(0o555)
        self.addCleanup(self.state.chmod, 0o755)
        result = self.run_backend("set-state", "B", "bad", success=False, unprivileged=True)
        self.assertIn("cannot create state temporary file", result.stderr)
        self.assertEqual((self.state / "bootstate").read_text(), old)

    def test_unwritable_p1_preserves_old_autoboot(self):
        self.bootstate(trying="B")
        self.current("B", 1)
        old = (self.p1 / "autoboot.txt").read_bytes()
        self.p1.chmod(0o555)
        self.addCleanup(self.p1.chmod, 0o755)
        result = self.run_backend("set-state", "B", "good", success=False, unprivileged=True)
        self.assertIn("cannot write autoboot", result.stderr)
        self.assertEqual((self.p1 / "autoboot.txt").read_bytes(), old)

    def test_unknown_commands_and_wrong_arguments_do_not_write(self):
        for args in ((), ("get-current",), ("unknown",), ("get-primary", "A"), ("get-state",),
                     ("get-pending", "extra"),
                     ("get-state", "C"), ("set-primary",), ("set-primary", "B", "extra"),
                     ("set-state", "B"), ("set-state", "B", "unknown")):
            self.unchanged(*args, success=False)
        self.assertFalse(self.state.exists())

    def test_non_override_reads_mount_read_only_with_ram_mountpoint(self):
        self.env.pop("MSD_RAUC_P1_DIR")
        self.env["MSD_RAUC_P1_MOUNTPOINT"] = str(self.p1)
        self.write_shim("mount", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$MSD_RAUC_TEST_LOG/mount"\n')
        self.write_shim("umount", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$MSD_RAUC_TEST_LOG/umount"\n')
        self.assertEqual(self.unchanged("get-primary"), "A\n")
        self.assertIn("-t vfat -o ro /dev/mmcblk0p1", (self.logs / "mount").read_text())
        self.assertEqual((self.logs / "umount").read_text().strip(), str(self.p1))
        self.assertEqual((self.logs / "mkdir").read_text().strip(), "-p " + str(self.p1))
        self.env["MSD_RAUC_P1_MOUNTPOINT"] = str(self.root / "missing-mountpoint")
        self.unchanged("get-primary", success=False)
        self.assertTrue((self.root / "missing-mountpoint").is_dir())
        self.env["MSD_RAUC_P1_MOUNTPOINT"] = "/"
        self.unchanged("get-primary", success=False)
        self.assertFalse(self.state.exists())

    def test_new_state_directory_syncs_parent_then_file_then_directory(self):
        self.run_backend("set-state", "B", "bad")
        calls = (self.logs / "fsync").read_text().splitlines()
        self.assertEqual(calls[0], str(self.state) + "/..")
        self.assertTrue(calls[1].startswith(str(self.state / ".bootstate.")))
        self.assertEqual(calls[2:], [str(self.state)])

    def test_cmdlines_supply_rauc_slot_without_changing_root_mapping(self):
        for slot, partition in (("a", 5), ("b", 6)):
            text = (ROOT / f"board/cardputerzero/cmdline_rootfs_{slot}.txt").read_text().split()
            self.assertEqual([x for x in text if x.startswith("rauc.slot=")], [f"rauc.slot={slot.upper()}"])
            self.assertIn(f"root=/dev/mmcblk0p{partition}", text)

    def prepare_readback(self, target="B"):
        self.current("A" if target == "B" else "B", 0)
        self.prefix = self.root / "partition"
        self.env["MSD_RAUC_PARTITION_PREFIX"] = str(self.prefix)
        self.bundle = self.root / "bundle.raucb"
        self.bundle.write_bytes(b"verified bundle fixture")
        self.info = self.root / "info.json"
        self.env["MSD_RAUC_TEST_JSON"] = str(self.info)
        self.metadata = {"compatible": "msd_cardputerzero", "images": []}
        for part in (2, 3, 5, 6):
            Path(str(self.prefix) + str(part)).write_bytes(b"untouched partition")
        for name, part in (("rootfs", 6 if target == "B" else 5), ("boot", 3 if target == "B" else 2)):
            data = (name + "-" + target).encode()
            Path(str(self.prefix) + str(part)).write_bytes(data + b"unused partition tail")
            self.metadata["images"].append({name: {
                "filename": name + ' "image".bin', "size": len(data),
                "checksum": hashlib.sha256(data).hexdigest()}})
        self.info.write_text(json.dumps(self.metadata))
        self.write_shim("rauc", '''#!/bin/sh
printf '%s\\n' "$*" >> "$MSD_RAUC_TEST_LOG/rauc"
[ "${MSD_RAUC_TEST_INFO_STATUS:-0}" = 0 ] || exit 1
cat "$MSD_RAUC_TEST_JSON"
''')

    def readback(self, target="B", success=True, bundle=None, metadata=False):
        before = self.snapshot()
        partitions = {path: (path.stat().st_mtime_ns, path.read_bytes())
                      for path in self.root.glob("partition*")}
        result = subprocess.run(["/bin/sh", str(BACKEND.parent / "rauc-readback"), target,
                                 *(["--verified-metadata"] if metadata else []),
                                 str(bundle or self.bundle)], env=self.env, text=True,
                                capture_output=True, timeout=20)
        self.assertEqual(before, self.snapshot(), result.stderr)
        self.assertEqual(partitions, {path: (path.stat().st_mtime_ns, path.read_bytes())
                                     for path in self.root.glob("partition*")})
        marker = self.markers / f"readback-ok-{target}"
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(marker.read_text(), f"format=1\nslot={target}\n")
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertFalse(marker.exists())
        self.assertFalse(list(self.markers.glob(".readback*")))
        return result

    def test_readback_matches_both_slot_mappings_and_ignores_partition_tails(self):
        for target in ("A", "B"):
            self.prepare_readback(target)
            self.readback(target)
        calls = (self.logs / "rauc").read_text().splitlines()
        self.assertEqual(len(calls), 2)
        for call in calls:
            args = call.split()
            self.assertEqual(args[0], "--conf=/usr/lib/rauc/system.conf")
            prefix = "--confopt=system:data-directory="
            self.assertTrue(args[1].startswith(prefix))
            directory = Path(args[1][len(prefix):])
            self.assertEqual(directory.parent.parent, self.markers)
            self.assertTrue(directory.parent.name.startswith(".readback."))
            self.assertEqual(directory.name, "rauc")
            self.assertEqual(args[2:], ["info", "--output-format=json", str(self.bundle)])

    def test_readback_saved_metadata_never_calls_rauc(self):
        self.prepare_readback()
        self.metadata["hash"] = "c" * 64
        self.info.write_text(json.dumps(self.metadata))
        self.env["MSD_RAUC_TEST_INFO_STATUS"] = "1"
        self.readback(bundle=self.info, metadata=True)
        self.assertFalse((self.logs / "rauc").exists())
        for value in ("", "z" * 64, None):
            self.metadata["hash"] = value
            self.info.write_text(json.dumps(self.metadata))
            self.readback(bundle=self.info, metadata=True, success=False)

    def test_real_host_info_override_does_not_create_persistent_directory(self):
        rauc = Path(os.environ.get("MSD_RAUC_HOST_BIN", ROOT / "output/host/bin/rauc"))
        if not rauc.is_file():
            self.skipTest("host RAUC is not available")
        config = ROOT / "board/cardputerzero/rootfs-overlay/usr/lib/rauc/system.conf"
        fixture = self.root / "system.conf"
        fixture.write_text(config.read_text().replace("data-directory=/data/rauc",
                                                     f"data-directory={self.state}"))
        with tempfile.TemporaryDirectory(dir="/dev/shm") as ram:
            directory = Path(ram) / "rauc"
            result = subprocess.run([str(rauc), f"--conf={fixture}",
                                     f"--confopt=system:data-directory={directory}",
                                     "info", "--output-format=json", str(self.root / "missing.raucb")],
                                    text=True, capture_output=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("No such file", result.stderr)
            self.assertTrue(directory.is_dir(), result.stderr)
            self.assertFalse(self.state.exists(), result.stderr)

    def test_readback_mismatch_and_short_read_clear_old_marker(self):
        for part, content in ((3, b"corrupt-content"), (6, b"corrupt-content"), (3, b"x"), (6, b"x")):
            self.prepare_readback()
            self.marker("B")
            Path(str(self.prefix) + str(part)).write_bytes(content)
            self.readback(success=False)

    def test_readback_rejects_short_read_even_if_prefix_hash_matches(self):
        self.prepare_readback()
        data = b"short"
        Path(str(self.prefix) + "3").write_bytes(data)
        boot = self.metadata["images"][1]["boot"]
        boot["size"] = len(data) + 1
        boot["checksum"] = hashlib.sha256(data).hexdigest()
        self.info.write_text(json.dumps(self.metadata))
        self.marker("B")
        self.assertIn("short partition read", self.readback(success=False).stderr)

    def test_readback_propagates_dd_error_even_when_all_bytes_match(self):
        self.prepare_readback()
        self.write_shim("dd", f'#!/bin/sh\n"{shutil.which("dd")}" "$@"\nexit 1\n')
        self.marker("B")
        self.assertIn("partition read failed", self.readback(success=False).stderr)

    def test_readback_propagates_hash_failure(self):
        self.prepare_readback()
        self.write_shim("sha256sum", "#!/bin/sh\nexit 1\n")
        self.marker("B")
        self.readback(success=False)

    def test_readback_rejects_current_slot_identity_errors_and_missing_inputs(self):
        self.prepare_readback()
        self.marker("A")
        self.readback("A", success=False)
        self.readback("C", success=False)
        (self.dt / "partition").write_bytes(struct.pack(">I", 3))
        self.marker("B")
        self.readback(success=False)
        self.current("A", 0)
        self.marker("B")
        self.readback(success=False, bundle=self.root / "absent")
        self.assertFalse((self.logs / "rauc").exists())
        self.env["MSD_RAUC_TEST_INFO_STATUS"] = "1"
        self.marker("B")
        self.readback(success=False)
        self.env.pop("MSD_RAUC_TEST_INFO_STATUS")
        Path(str(self.prefix) + "3").unlink()
        self.marker("B")
        self.readback(success=False)

    def test_readback_rejects_invalid_json_missing_images_and_ambiguous_fields(self):
        self.prepare_readback()
        valid = json.dumps(self.metadata)
        invalid = ["", "{", valid + " garbage", "[]", '{"images":null}', '{"images":[]}',
                   '{"images":' + json.dumps(self.metadata["images"][:1]) + "}",
                   valid.replace('"boot":', '"boot.0":'),
                   valid.replace('"size": 6', '"size": 0'),
                   valid.replace('"size": 6', '"size": -1'),
                   valid.replace('"size": 6', '"size": 6.0'),
                   valid.replace('"size": 6', '"size": "6"'),
                   valid.replace('"size": 6', '"size": 67108865'),
                   valid.replace('"size": 6', '"size": 6, "size": 6'),
                   valid.replace('"checksum":', '"missing-checksum":'),
                   valid.replace('"images":', '"images": [], "images":'),
                   valid.replace('"size": 6', '"size": 6, "s\\u0069ze": 6'),
                   valid.replace('"filename":', '"filename": "\\uD800", "other":')]
        boot_hash = self.metadata["images"][1]["boot"]["checksum"]
        invalid += [valid.replace(boot_hash, "f" * 63), valid.replace(boot_hash, "g" * 64)]
        for text in invalid:
            with self.subTest(json=text):
                self.info.write_text(text)
                self.marker("B")
                self.readback(success=False)

    def test_readback_accepts_pretty_json_escapes_and_reordered_fields(self):
        self.prepare_readback()
        self.metadata["description"] = '日本語 "quote" \\ slash / \n \t'
        self.info.write_text(json.dumps(self.metadata, indent=2).replace('"size"', '"s\\u0069ze"'))
        self.readback()
        self.info.write_text(json.dumps(self.metadata, ensure_ascii=False))
        self.readback()

    def test_readback_rejects_invalid_utf8_and_oversized_json(self):
        self.prepare_readback()
        valid = json.dumps(self.metadata).encode()
        invalid = [valid[:-1] + b',"description":"' + value + b'"}'
                   for value in (b"\xff", b"\xc0\xaf", b"\xed\xa0\x80")]
        for text in (*invalid, valid + b" " * 1048577):
            self.info.write_bytes(text)
            self.marker("B")
            self.readback(success=False)

    def prepare_health(self):
        self.health = self.root / "S99msd-health"
        mounts = self.root / "mounts"
        mounts.write_text("/dev/mmcblk0p6 / squashfs ro 0 0\n")
        self.ready = self.root / "ready"
        self.ready.touch()
        source = (ROOT / "board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health").read_text()
        self.health.write_text(source.replace("/proc/mounts", str(mounts))
                               .replace("/run/msd-ready", str(self.ready))
                               .replace("/usr/sbin/msd-data-boot", str(self.bin / "msd-data-boot"))
                               .replace('"$LIBEXEC_DIR/msd-firewall"', f'"{self.bin / "msd-firewall"}"'))
        self.version = self.root / "image-version"
        self.version.write_text("100\n")
        self.state.mkdir(exist_ok=True)
        (self.state / "min-version").write_text("format=1\nversion=100\n")
        (self.logs / "health").touch()
        self.env.update(MSD_RAUC_TEST_BACKEND=str(BACKEND),
                        MSD_RAUC_VERSION_PATH=str(self.version),
                        MSD_RAUC_RUN_DIR=str(self.root / "run"),
                        MSD_UPDATE_STATE_DIR=str(self.root / "legacy-state"))
        self.write_shim("msd-data-boot", '''#!/bin/sh
printf 'data-health %s\\n' "$*" >> "$MSD_RAUC_TEST_LOG/health"
exit "${MSD_RAUC_TEST_HEALTH_STATUS:-0}"
''')
        self.write_shim("rauc", '''#!/bin/sh
printf 'rauc %s\\n' "$*" >> "$MSD_RAUC_TEST_LOG/health"
[ "${MSD_RAUC_TEST_MARK_STATUS:-0}" = 0 ] || exit 1
exec /bin/sh "$MSD_RAUC_TEST_BACKEND" set-state B good
''')
        self.write_shim("reboot", '#!/bin/sh\nprintf "reboot\\n" >> "$MSD_RAUC_TEST_LOG/health"\n')
        self.write_shim("msd-firewall", '#!/bin/sh\nexit "${MSD_RAUC_TEST_FIREWALL_STATUS:-0}"\n')

    def health_run(self, success=True):
        command = ["/bin/sh", str(self.health)]
        with ProcessScope(command, env=self.env, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, report=self.logs / "process-scope.json") as scope:
            stdout, stderr = scope.process.communicate()
            result = subprocess.CompletedProcess(command, scope.process.returncode, stdout, stderr)
        self.health_result = result
        self.assertNotRegex(result.stdout + result.stderr, r"[\u3040-\u30ff\u3400-\u9fff]")
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        path = self.logs / "health"
        return path.read_text() if path.exists() else ""

    def test_health_rauc_success_reaches_backend_commit(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        self.env["MSD_RAUC_TEST_TRYBOOT"] = "1"
        log = self.health_run()
        self.assertIn("rauc --conf=/usr/lib/rauc/system.conf status mark-good booted", log)
        self.assertNotIn("msd-update commit", log)
        self.assertNotIn("reboot", log)
        self.assertEqual(self.unchanged("get-primary"), "B\n")
        self.assertEqual((self.state / "bootstate").read_text(), "format=1\ntrying=\nbad=\n")

    def test_health_syncfs_failure_stays_inside_failed_progress(self):
        for trial, label in ((0, "Recovering version floor"), (1, "Raising version floor")):
            with self.subTest(trial=trial):
                self.prepare_health()
                self.current("B" if trial else "A", trial)
                if trial:
                    self.bootstate(trying="B")
                (self.state / "min-version").write_text("format=1\nversion=99\n")
                self.env["MSD_RAUC_TEST_SYNCFS_FAIL"] = "1"
                log = self.health_run(success=False)
                self.assertIn(label + ": 0%.", self.health_result.stdout)
                self.assertNotIn(label + ": 100%.", self.health_result.stdout)
                self.assertIn(label, self.health_result.stderr)
                self.assertEqual("reboot" in log, bool(trial))
                self.assertIn("cannot sync data filesystem",
                              (self.root / "run/health.log").read_text())

    def test_health_firewall_failure_prevents_mark_good(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        self.env["MSD_RAUC_TEST_TRYBOOT"] = "1"
        self.env["MSD_RAUC_TEST_FIREWALL_STATUS"] = "1"
        log = self.health_run(success=False)
        self.assertNotIn("status mark-good", log)
        self.assertIn("required firewall policy", self.health_result.stderr)
        self.assertNotIn("reboot", log)

    def test_health_data_failure_with_firewall_failure_reboots(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        self.env["MSD_RAUC_TEST_TRYBOOT"] = "1"
        self.env["MSD_RAUC_TEST_FIREWALL_STATUS"] = "1"
        self.env["MSD_RAUC_TEST_HEALTH_STATUS"] = "1"
        log = self.health_run(success=False)
        self.assertIn("data-health health", log)
        self.assertIn("reboot", log)
        self.assertNotIn("status mark-good", log)
        self.assertIn("root filesystem, data, or readiness health", self.health_result.stderr)
        self.assertNotIn("Boot finalization deferred", self.health_result.stderr)

    def test_health_stops_progress_when_term_is_ignored(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        self.env["MSD_RAUC_TEST_TRYBOOT"] = "1"
        self.write_shim("sleep", '''#!/bin/sh
printf '%s\\n' "$$" >> "$MSD_RAUC_TEST_LOG/sleep-pids"
: > "$MSD_RAUC_TEST_LOG/timer-ready"
exec /bin/sleep 60
''')
        self.write_shim("rauc", '''#!/bin/sh
while [ ! -f "$MSD_RAUC_TEST_LOG/timer-ready" ]; do /bin/sleep 0.01; done
exec /bin/sh "$MSD_RAUC_TEST_BACKEND" set-state B good
''')
        scope = ProcessScope(
            ["/bin/sh", str(self.health)], env=self.env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
            report=self.logs / "process-scope.json",
            preexec_fn=lambda: signal.signal(signal.SIGTERM, signal.SIG_IGN))
        process = scope.process
        try:
            stdout, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr)
            self.assertIn("Raising version floor: 100%.", stdout)
            self.assertTrue((self.logs / "sleep-pids").read_text().strip())
            self.assertEqual((self.state / "bootstate").read_text(), "format=1\ntrying=\nbad=\n")
        finally:
            scope.close()
            path = self.logs / "sleep-pids"
            if path.exists():
                for pid in path.read_text().splitlines():
                    if not wait_process_stopped(int(pid)):
                        try:
                            os.kill(int(pid), signal.SIGKILL)
                        except ProcessLookupError:
                            continue
                        self.fail(f"progress sleeper {pid} survived cleanup")
                forced = json.loads((self.logs / "process-scope.json").read_text())["forced"]
                self.assertFalse(set(map(int, path.read_text().split())) & set(forced),
                                 "progress sleeper needed supervisor cleanup")

    def assert_cleanup_detector(self, method, message):
        prepare = Backend.prepare_health

        def omit_stage_cleanup(test):
            prepare(test)
            source = test.health.read_text()
            calls = [line for line in source.splitlines(keepends=True) if line.strip() == "stop_progress"]
            self.assertTrue(calls)
            for line in set(calls):
                source = source.replace(line, line.replace("stop_progress", ":"))
            test.health.write_text(source)

        result = unittest.TestResult()
        with mock.patch.object(Backend, "prepare_health", omit_stage_cleanup):
            Backend(method).run(result)
        self.assertEqual(len(result.errors), 0, result.errors)
        self.assertEqual(len(result.failures), 1, result.failures)
        self.assertIn(message, result.failures[0][1])

    def test_health_detector_rejects_supervisor_masked_leak(self):
        self.assert_cleanup_detector("test_health_stops_progress_when_term_is_ignored",
                                     "progress sleeper needed supervisor cleanup")

    def test_session_setup_detector_rejects_supervisor_masked_timer(self):
        self.assert_cleanup_detector("test_health_stops_progress_before_session_setup",
                                     "session-setup timer needed supervisor cleanup")

    def test_health_stops_progress_before_session_setup(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        self.env["MSD_RAUC_TEST_TRYBOOT"] = "1"
        self.write_shim("setsid", '''#!/bin/sh
[ ! -e "/proc/$$/fd/9" ] || exit 1
printf '%s\\n' "$$" >> "$MSD_RAUC_TEST_LOG/timer-pid"
exec /bin/sleep 60
''')
        self.write_shim("rauc", '''#!/bin/sh
while [ ! -s "$MSD_RAUC_TEST_LOG/timer-pid" ]; do /bin/sleep 0.01; done
exec /bin/sh "$MSD_RAUC_TEST_BACKEND" set-state B good
''')
        scope = ProcessScope(
            ["/bin/sh", str(self.health)], env=self.env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
            report=self.logs / "process-scope.json")
        process = scope.process
        try:
            stdout, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr)
            self.assertIn("Raising version floor: 100%.", stdout)
        finally:
            scope.close()
            pids = set(map(int, (self.logs / "timer-pid").read_text().split()))
            self.assertTrue(pids)
            forced = json.loads((self.logs / "process-scope.json").read_text())["forced"]
            self.assertFalse(pids & set(forced), "session-setup timer needed supervisor cleanup")

    def test_health_rauc_failures_reboot_without_legacy_commit(self):
        self.prepare_health()
        self.current("B", 1)
        self.env["MSD_RAUC_TEST_TRYBOOT"] = "1"
        for fault in ("root", "data", "ready", "mark", "state", "identity"):
            self.bootstate(trying="B")
            self.current("B", 1)
            self.ready.touch()
            (self.root / "mounts").write_text("/dev/mmcblk0p6 / squashfs ro 0 0\n")
            self.env["MSD_RAUC_TEST_HEALTH_STATUS"] = "1" if fault == "data" else "0"
            self.env["MSD_RAUC_TEST_MARK_STATUS"] = "1" if fault == "mark" else "0"
            if fault == "root":
                (self.root / "mounts").write_text("/dev/mmcblk0p6 / ext4 ro 0 0\n")
            if fault == "ready":
                self.ready.unlink()
            if fault == "state":
                (self.state / "bootstate").write_text("format=2\ntrying=B\nbad=\n")
            if fault == "identity":
                self.env["MSD_RAUC_ROOT_DEV"] = str(os.makedev(179, 5))
            before = self.snapshot()
            log = self.health_run(success=False)
            self.assertIn("reboot", log)
            self.assertNotIn("msd-update commit", log)
            if fault != "mark":
                self.assertNotIn("rauc ", log)
            self.assertEqual(before, self.snapshot())
            (self.logs / "health").unlink()


    def test_health_invalid_boot_only_reboots_for_confirmed_trial_without_writes(self):
        self.prepare_health()
        self.cmdline.write_text("root=/dev/untrusted\n")
        lib = self.root / "libexec"
        lib.mkdir()
        for name in ("rauc-common.sh", "msd-boot-info"):
            (lib / name).symlink_to(BACKEND.with_name(name))
        for name in ("rauc-version", "rauc-bootloader"):
            self.write_shim(name, f'''#!/bin/sh
printf '{name} %s\\n' "$*" >> "$MSD_RAUC_TEST_LOG/health"
exit 1
''')
            (lib / name).symlink_to(self.bin / name)
        self.env["MSD_RAUC_LIBEXEC_DIR"] = str(lib)
        self.write_shim("od", f'''#!/bin/sh
[ "${{MSD_RAUC_TEST_DT_READ_ERROR:-0}}" = 0 ] || exit 1
exec "{shutil.which("od")}" "$@"
''')

        def snapshot():
            result = {}
            for path in (self.root, *sorted(self.root.rglob("*"))):
                if path == self.logs or self.logs in path.parents:
                    continue
                stat = path.lstat()
                result[str(path)] = (stat.st_mode, stat.st_mtime_ns, stat.st_ino,
                                      hashlib.sha256(path.read_bytes()).hexdigest()
                                      if path.is_file() else None)
            return result

        cases = (
            ("normal", struct.pack(">I", 0)),
            ("missing", None),
            ("empty", b""),
            ("short", b"\x00\x00\x01"),
            ("long", struct.pack(">I", 1) + b"\x00"),
            ("nonboolean", struct.pack(">I", 2)),
            ("text", b"0001"),
            ("little-endian", struct.pack("<I", 1)),
            ("unreadable", struct.pack(">I", 1)),
            ("trial", struct.pack(">I", 1)),
        )
        for name, value in cases:
            with self.subTest(flag=name):
                flag = self.dt / "tryboot"
                if value is None:
                    flag.unlink(missing_ok=True)
                else:
                    flag.write_bytes(value)
                self.env["MSD_RAUC_TEST_DT_READ_ERROR"] = "1" if name == "unreadable" else "0"
                (self.logs / "health").write_text("")
                before = snapshot()
                log = self.health_run(success=False)
                self.assertEqual(log, "reboot\n" if name == "trial" else "")
                self.assertIn("Boot finalization failed: running slot validation",
                              self.health_result.stderr)
                self.assertEqual(before, snapshot())
                self.assertFalse(Path(self.env["MSD_RAUC_RUN_DIR"]).exists())
                self.assertFalse((self.logs / "mkdir").exists())
                self.assertFalse((self.logs / "fsync").exists())

    def test_pending_query_never_mounts_or_creates_directories(self):
        self.current("B", 1)
        self.bootstate(trying="B")
        shutil.rmtree(self.p1)
        self.env.pop("MSD_RAUC_P1_DIR")
        self.assertEqual(self.unchanged("get-pending"), "B\n")
        self.assertFalse((self.logs / "mkdir").exists())
        self.assertFalse((self.logs / "fsync").exists())


    def test_legacy_installed_marker_is_ignored_for_rauc_trial(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        legacy = Path(self.env["MSD_UPDATE_STATE_DIR"])
        legacy.mkdir()
        (legacy / "installed").write_text("2\n")
        self.health_run()
        self.assertEqual(self.unchanged("get-primary"), "B\n")
        self.assertEqual((legacy / "installed").read_text(), "2\n")

    def test_normal_health_and_repeated_recovery_are_write_free_when_unneeded(self):
        self.prepare_health()
        before = self.snapshot()
        self.assertEqual(self.health_run(), "")
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.root / "run").exists())
        self.version.write_text("200\n")
        self.health_run()
        self.assertIn("Recovering version floor", self.health_result.stdout)
        self.assertEqual((self.state / "min-version").read_text(), "format=1\nversion=200\n")
        before = self.snapshot()
        self.health_run()
        self.assertEqual(self.health_result.stdout, "")
        self.assertEqual(before, self.snapshot())

    def test_mark_good_precedes_floor_raise_and_normal_boot_recovers_failed_raise(self):
        self.prepare_health()
        self.current("B", 1)
        self.bootstate(trying="B")
        self.version.write_text("200\n")
        self.write_shim("fsync", '#!/bin/sh\ncase "$1" in */.min-version.*) exit 1 ;; esac\n')
        self.health_run(success=False)
        self.assertEqual(self.unchanged("get-primary"), "B\n")
        self.assertEqual((self.state / "bootstate").read_text(), "format=1\ntrying=\nbad=\n")
        self.assertEqual((self.state / "min-version").read_text(), "format=1\nversion=100\n")
        self.current("B", 0)
        self.write_shim("fsync", "#!/bin/sh\nexit 0\n")
        self.health_run()
        self.assertEqual((self.state / "min-version").read_text(), "format=1\nversion=200\n")

    def test_normal_health_skips_stale_and_corrupt_pending_state_without_writes(self):
        self.prepare_health()
        for text in ("format=1\ntrying=A\nbad=\n", "format=2\ntrying=A\nbad=\n"):
            self.bootstate()
            (self.state / "bootstate").write_text(text)
            before = self.snapshot()
            self.assertEqual(self.health_run(), "")
            self.assertEqual(before, self.snapshot())
            (self.logs / "health").unlink(missing_ok=True)

    def test_stat_format_is_enabled_and_checked_for_target(self):
        fragment = (ROOT / "board/cardputerzero/busybox.fragment").read_text().splitlines()
        post_build = (ROOT / "board/cardputerzero/post-build.sh").read_text()
        for option in ("CONFIG_STAT=y", "CONFIG_FEATURE_STAT_FORMAT=y"):
            self.assertIn(option, fragment)
            self.assertIn(option, post_build)


class Measurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / "board/cardputerzero/tools/bench/rauc-backend-qemu.py"
        spec = importlib.util.spec_from_file_location("backend_measurement", path)
        cls.measure = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.measure)

    def test_environment_overrides_inherited_image_root_and_arguments(self):
        with mock.patch.dict(os.environ, QEMU_DRIVE_FILE="/foreign.img", QEMU_EXTRA_ARGS="-drive foreign",
                             QEMU_EXTRA_APPEND="root=/foreign rauc.slot=A", ROOT_DEVICE="/foreign",
                             DTB_IMAGE="/foreign.dtb", KERNEL_IMAGE="/foreign.kernel"):
            env = self.measure.environment(Path("/private.img"), Path("/build"), Path("/private.dtb"), "B")
        self.assertEqual(env["QEMU_DRIVE_FILE"], "/private.img")
        self.assertEqual(env["QEMU_DRIVE_FORMAT"], "raw")
        self.assertEqual(env["ROOT_DEVICE"], "/dev/mmcblk0p6")
        self.assertEqual(env["QEMU_EXTRA_ARGS"], "")
        self.assertEqual(env["QEMU_EXTRA_APPEND"], "rauc.slot=B")
        self.assertEqual(env["DTB_IMAGE"], "/private.dtb")
        self.assertEqual(env["KERNEL_IMAGE"], "/build/images/Image")
        failure = self.measure.environment(Path("/private.img"), Path("/build"), Path("/private.dtb"), "B", True)
        self.assertEqual(failure["QEMU_WATCHDOG"], "1")
        self.assertIn("msd.measure-health-fail=1", failure["QEMU_EXTRA_APPEND"])

    def test_socket_paths_remain_short_with_an_inherited_long_tmpdir(self):
        with mock.patch.dict(os.environ, TMPDIR="/" + "long-path" * 30):
            with self.measure.short_sockets() as directory:
                self.assertEqual(Path(directory).parent, Path("/tmp"))
                self.assertLess(len(str(Path(directory) / "serial.sock").encode()), 104)

    def test_s99_counter_rejects_missing_duplicate_failed_and_decreasing_values(self):
        self.assertEqual(self.measure.health_writes("MSD_HEALTH_BEFORE=1\nMSD_HEALTH_AFTER=1\nMSD_HEALTH_RC=0\n"), 0)
        self.assertEqual(self.measure.health_writes("MSD_HEALTH_BEFORE=1\nMSD_HEALTH_AFTER=3\nMSD_HEALTH_RC=0\n"), 1024)
        for text in ("", "MSD_HEALTH_BEFORE=2\nMSD_HEALTH_AFTER=1\nMSD_HEALTH_RC=0\n",
                     "MSD_HEALTH_BEFORE=1\nMSD_HEALTH_AFTER=1\nMSD_HEALTH_RC=1\n",
                     "MSD_HEALTH_BEFORE=1\nMSD_HEALTH_BEFORE=1\nMSD_HEALTH_AFTER=1\nMSD_HEALTH_RC=0\n"):
            with self.assertRaises(ValueError):
                self.measure.health_writes(text)

    def test_image_preparation_writes_only_its_own_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source, output, squashfs = (directory / name for name in ("source.img", "private.img", "root.squashfs"))
            source.write_bytes(b"s" * 16384)
            squashfs.write_bytes(b"ROOTFS")
            entries = [{"node": str(output) + str(n), "start": n, "size": 1} for n in (5, 6)]
            with mock.patch.object(self.measure.subprocess, "check_output",
                                   return_value=json.dumps({"partitiontable": {"partitions": entries}}).encode()):
                self.measure.prepare_disk(source, output, squashfs)
            self.assertEqual(source.read_bytes(), b"s" * 16384)
            for n in (5, 6):
                self.assertEqual(output.read_bytes()[n * 512:n * 512 + 6], b"ROOTFS")

    def test_failure_run_signals_reap_separate_session_even_during_spawn(self):
        popen = subprocess.Popen
        shared = self.measure.BOOT.helpers()
        for number in (signal.SIGTERM, signal.SIGINT):
            for stage in ("spawn", "session", "receive"):
                with self.subTest(signal=number, stage=stage), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary)
                    children = []
                    handlers = {n: signal.getsignal(n) for n in
                                (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
                    serial = mock.Mock()

                    def interrupt():
                        self.assertIsNot(signal.getsignal(number), handlers[number])
                        os.kill(os.getpid(), number)

                    def start(*args, **kwargs):
                        child = popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                      start_new_session=True)
                        children.append(child)
                        if stage == "spawn":
                            interrupt()
                        return child

                    def session(*args, **kwargs):
                        if stage == "session":
                            interrupt()
                        serial.receive.side_effect = lambda *args: interrupt()
                        return serial

                    def quit_unavailable(*args):
                        self.assertIsNot(signal.getsignal(number), handlers[number])
                        os.kill(os.getpid(), number)
                        raise OSError("no QMP connection")

                    try:
                        with mock.patch.object(self.measure.subprocess, "Popen", side_effect=start), \
                             mock.patch.object(self.measure.BOOT, "helpers", return_value=shared), \
                             mock.patch.object(shared, "qmp_quit", side_effect=quit_unavailable), \
                             mock.patch.object(self.measure.BOOT, "serial_helpers",
                                               return_value=mock.Mock(Session=session)):
                            result = self.measure.failure_run(directory, directory / "disk", directory,
                                                              directory / "dtb", None, 1)
                        self.assertIn("MeasurementInterrupted", result["error"])
                        self.assertEqual(result["interrupted"], number)
                        self.assertFalse(result["qmp_quit"])
                        self.assertEqual(result["returncode"], -signal.SIGTERM)
                        self.assertIsNotNone(children[0].poll())
                        for n, handler in handlers.items():
                            self.assertEqual(signal.getsignal(n), handler)
                        if stage == "receive":
                            serial.close.assert_called_once()
                    finally:
                        for child in children:
                            if child.poll() is None:
                                os.killpg(child.pid, signal.SIGKILL)
                            child.wait(timeout=5)

    def test_failure_run_success_and_spawn_error_restore_handlers(self):
        handlers = {n: signal.getsignal(n) for n in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
        for fails in (False, True):
            with self.subTest(spawn_error=fails), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                shared, serial = mock.Mock(), mock.Mock()
                process = mock.Mock(returncode=0)
                process.poll.return_value = 0
                with mock.patch.object(self.measure.subprocess, "Popen", return_value=process,
                                       side_effect=OSError("spawn failed") if fails else None), \
                     mock.patch.object(self.measure.BOOT, "helpers", return_value=shared), \
                     mock.patch.object(self.measure.BOOT, "serial_helpers", return_value=serial):
                    result = self.measure.failure_run(directory, directory / "disk", directory,
                                                      directory / "dtb", None, 1)
                for n, handler in handlers.items():
                    self.assertEqual(signal.getsignal(n), handler)
                if fails:
                    self.assertIn("spawn failed", result["error"])
                    self.assertIsNone(result["returncode"])
                    shared.qmp_quit.assert_not_called()
                    serial.Session.assert_not_called()
                else:
                    self.assertIsNone(result["error"])
                    self.assertTrue(all(result[key] for key in
                                        ("reboot_requested", "kernel_restart", "guest_restarted", "qmp_quit")))
                    self.assertEqual(result["returncode"], 0)
                    serial.Session.return_value.close.assert_called_once()

    def test_signal_escapes_real_serial_receive_selector(self):
        popen = subprocess.Popen
        shared = self.measure.BOOT.helpers()
        serial = self.measure.BOOT.serial_helpers()
        selector = selectors.SelectSelector
        session_class = serial.Session
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=number), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                children, selects = [], []

                def start(*args, **kwargs):
                    child = popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
                    children.append(child)
                    return child

                def session(*args, **kwargs):
                    instance = session_class(*args, **kwargs)
                    select = instance.selector._select

                    def blocked_select(readers, writers, errors, timeout):
                        if timeout:
                            selects.append(timeout)
                            if len(selects) > 1:
                                raise ValueError("selector swallowed interruption")
                            os.kill(os.getpid(), number)
                        return select(readers, writers, errors, timeout)

                    instance.selector._select = blocked_select
                    return instance

                try:
                    with mock.patch.object(self.measure.subprocess, "Popen", side_effect=start), \
                         mock.patch.object(self.measure.BOOT, "helpers", return_value=shared), \
                         mock.patch.object(shared, "qmp_quit", side_effect=OSError("no QMP connection")), \
                         mock.patch.object(self.measure.BOOT, "serial_helpers", return_value=serial), \
                         mock.patch.object(serial.selectors, "DefaultSelector", selector), \
                         mock.patch.object(serial, "Session", side_effect=session):
                        result = self.measure.failure_run(directory, directory / "disk", directory,
                                                          directory / "dtb", serial.Credentials(), 1)
                    self.assertEqual(len(selects), 1)
                    self.assertEqual(result["interrupted"], number)
                    self.assertIn("MeasurementInterrupted", result["error"])
                    self.assertFalse(result["reboot_requested"])
                    self.assertIsNotNone(children[0].poll())
                finally:
                    for child in children:
                        if child.poll() is None:
                            os.killpg(child.pid, signal.SIGKILL)
                        child.wait(timeout=5)

    def test_cleanup_interruption_cannot_record_success(self):
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=number), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                shared, serial = mock.Mock(), mock.Mock()
                process = mock.Mock(returncode=0)
                process.poll.return_value = 0
                shared.qmp_quit.side_effect = lambda *args: os.kill(os.getpid(), number)
                with mock.patch.object(self.measure.subprocess, "Popen", return_value=process), \
                     mock.patch.object(self.measure.BOOT, "helpers", return_value=shared), \
                     mock.patch.object(self.measure.BOOT, "serial_helpers", return_value=serial):
                    result = self.measure.failure_run(directory, directory / "disk", directory,
                                                      directory / "dtb", None, 1)
                self.assertTrue(result["guest_restarted"])
                self.assertTrue(result["qmp_quit"])
                self.assertEqual(result["returncode"], 0)
                self.assertEqual(result["interrupted"], number)
                self.assertIn("MeasurementInterrupted", result["error"])

    def test_main_records_interruption_and_fails_even_after_guest_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            build, output = directory / "build", directory / "measurement"
            images = build / "images"
            images.mkdir(parents=True)
            for name in ("sdcard.img", "Image", "rootfs.squashfs", "bcm2710-rpi-cm0.dtb"):
                (images / name).write_bytes(b"fixture")

            def prepare(source, disk, squashfs):
                disk.write_bytes(b"fixture")
                return [{"start": 0, "size": 1}]

            failure = {"reboot_requested": True, "kernel_restart": True, "guest_restarted": True,
                       "qmp_quit": True, "returncode": 0, "error": "interrupted", "interrupted": signal.SIGTERM}
            with mock.patch.object(sys, "argv", ["measure", "--build", str(build), "--output-dir", str(output)]), \
                 mock.patch.object(self.measure, "instrument", return_value=directory / "squashfs"), \
                 mock.patch.object(self.measure.PRIOR, "digest", return_value="fixture-hash"), \
                 mock.patch.object(self.measure, "prepare_disk", side_effect=prepare), \
                 mock.patch.object(self.measure, "dtb_for", return_value=images / "bcm2710-rpi-cm0.dtb"), \
                 mock.patch.object(self.measure.BOOT, "supervise", return_value=(0, 0)), \
                 mock.patch.object(self.measure, "failure_run", return_value=failure):
                with self.assertRaises(self.measure.MeasurementInterrupted):
                    self.measure.main()
            receipt = json.loads((output / "result.json").read_text())
            self.assertEqual(receipt["status"], "interrupted")
            self.assertEqual(receipt["failure"]["interrupted"], signal.SIGTERM)

    def exercise_main_phase(self, phase=None, number=None):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            build, output = directory / "build", directory / "measurement"
            images = build / "images"
            images.mkdir(parents=True)
            for name in ("sdcard.img", "Image", "rootfs.squashfs", "bcm2710-rpi-cm0.dtb"):
                (images / name).write_bytes(b"fixture")
            hashes = 0

            def interrupt_at(stage):
                if phase == stage:
                    if number is None:
                        raise ValueError("ordinary failure")
                    os.kill(os.getpid(), number)

            def digest(path):
                nonlocal hashes
                if path == images / "sdcard.img":
                    hashes += 1
                    interrupt_at("input-hash" if hashes == 1 else "final-hash")
                return "fixture-hash"

            def instrument(*args):
                interrupt_at("instrument")
                return directory / "squashfs"

            def prepare(source, disk, squashfs):
                interrupt_at("prepare")
                disk.write_bytes(b"fixture")
                return [{"start": 0, "size": 1}]

            def supervise(log, *args, **kwargs):
                if phase == log.stem:
                    if number is not None:
                        kwargs["on_interrupt"](number)
                    return 1, 0
                return 0, 0

            failure = {"reboot_requested": True, "kernel_restart": True, "guest_restarted": True,
                       "qmp_quit": True, "returncode": 0, "error": None, "interrupted": None}
            if phase == "failure-run":
                failure.update(interrupted=number, error="interrupted" if number is not None else "ordinary failure")
            handlers = {n: signal.getsignal(n) for n in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}
            error = None
            with mock.patch.object(sys, "argv", ["measure", "--build", str(build), "--output-dir", str(output)]), \
                 mock.patch.object(self.measure.PRIOR, "digest", side_effect=digest), \
                 mock.patch.object(self.measure, "instrument", side_effect=instrument), \
                 mock.patch.object(self.measure, "prepare_disk", side_effect=prepare), \
                 mock.patch.object(self.measure, "dtb_for", return_value=images / "bcm2710-rpi-cm0.dtb"), \
                 mock.patch.object(self.measure.BOOT, "supervise", side_effect=supervise), \
                 mock.patch.object(self.measure, "failure_run", return_value=failure):
                try:
                    self.measure.main()
                except Exception as caught:
                    error = caught
            self.assertEqual({n: signal.getsignal(n) for n in handlers}, handlers)
            return json.loads((output / "result.json").read_text()), error

    def test_main_records_interruption_in_every_phase(self):
        for phase in ("input-hash", "instrument", "prepare", "A-normal", "B-tryboot", "B-normal",
                      "failure-run", "final-hash"):
            for number in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(phase=phase, signal=number):
                    receipt, error = self.exercise_main_phase(phase, number)
                    self.assertIsInstance(error, self.measure.MeasurementInterrupted)
                    self.assertEqual(receipt["status"], "interrupted")
                    self.assertEqual(receipt["interrupted"], number)

    def test_main_distinguishes_success_from_ordinary_failure(self):
        receipt, error = self.exercise_main_phase()
        self.assertIsNone(error)
        self.assertEqual(receipt["status"], "passed")
        self.assertTrue(receipt["input_unchanged"])
        for phase in ("input-hash", "instrument", "prepare", "A-normal", "B-tryboot", "B-normal", "failure-run"):
            with self.subTest(phase=phase):
                receipt, error = self.exercise_main_phase(phase)
                self.assertIsInstance(error, ValueError)
                self.assertEqual(receipt["status"], "failed")
                self.assertNotIn("interrupted", receipt)

    def test_boot_supervisor_reports_interruption_and_cleans_up(self):
        boot = self.measure.BOOT
        for stage in ("spawn", "session", "receive", "cleanup"):
            for number in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(stage=stage, signal=number), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary)
                    process = mock.Mock(pid=123, returncode=None)
                    process.poll.side_effect = lambda: process.returncode
                    shared, serial = mock.Mock(), mock.Mock()
                    session = serial.Session.return_value
                    session.text, session.auth = b"MSD/Linux ready", 1
                    observed = []

                    def interrupt_at(where):
                        if stage == where:
                            os.kill(os.getpid(), number)

                    def start(*args, **kwargs):
                        interrupt_at("spawn")
                        return process

                    def connect(*args, **kwargs):
                        interrupt_at("session")
                        return session

                    def reap(*args):
                        if process.returncode is None:
                            process.returncode = 0
                        return process.returncode

                    serial.Session.side_effect = connect
                    session.receive.side_effect = lambda *args: interrupt_at("receive")
                    session.drain.side_effect = lambda: interrupt_at("cleanup")
                    shared.reap.side_effect = reap
                    shared.signal_group.side_effect = lambda _, n: setattr(process, "returncode", -n)
                    with mock.patch.object(boot.subprocess, "Popen", side_effect=start), \
                         mock.patch.object(boot, "helpers", return_value=shared), \
                         mock.patch.object(boot, "serial_helpers", return_value=serial), \
                         mock.patch.object(boot, "inspect_data"):
                        code, _ = boot.supervise(directory / "serial.log", directory / "qmp.sock", ["fake"],
                                                 1, 0.1, {}, credentials=object(), fresh=False,
                                                 on_interrupt=observed.append, login_mode="root-dev")
                    self.assertNotEqual(code, 0)
                    self.assertEqual(observed, [number])
                    self.assertIsNotNone(process.returncode)
                    receipt = json.loads((directory / "serial.process.json").read_text())
                    self.assertEqual(receipt["interrupted"], number)
                    self.assertTrue(receipt["reaped"])

    def test_instrumentation_measures_s99_after_sync_without_idle_delay(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            build, output = directory / "build", directory / "measurement"
            output.mkdir()
            for name in ("usr/bin/rauc", "usr/libexec/msd/rauc-bootloader", "etc/init.d/S99msd-health"):
                path = build / "target" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\nexit 0\n")
            reboot = build / "target/sbin/reboot"
            reboot.parent.mkdir()
            reboot.symlink_to("../bin/busybox")
            with mock.patch.object(self.measure.subprocess, "run") as run:
                self.measure.instrument(build, output)
            run.assert_called_once()
            wrapper = (output / "root/etc/init.d/S99msd-health").read_text()
            self.assertIn("sync\nprintf 'MSD_HEALTH_BEFORE='\n", wrapper)
            self.assertIn("rc=$?\nsync\nprintf 'MSD_HEALTH_AFTER='\n", wrapper)
            self.assertNotIn("sleep", wrapper)


class VersionFloor(unittest.TestCase):
    setUp = Backend.setUp
    write_shim = Backend.write_shim
    autoboot = Backend.autoboot
    current = Backend.current
    snapshot = Backend.snapshot

    def run_helper(self, *args, code=0, boot_info=False, unprivileged=False):
        helper = BACKEND.with_name("msd-boot-info" if boot_info else "rauc-version")
        version = self.root / "target/usr/lib/msd/version"
        if "MSD_RAUC_VERSION_PATH" not in self.env:
            version.parent.mkdir(parents=True)
            version.write_text("100\n")
            self.env["MSD_RAUC_VERSION_PATH"] = str(version)
        options = {}
        if unprivileged and os.geteuid() == 0:
            caps = int(next(line.split()[1] for line in Path("/proc/self/status").read_text().splitlines()
                            if line.startswith("CapEff:")), 16)
            if caps & (1 << 1):
                self.assertEqual(caps & ((1 << 6) | (1 << 7)), (1 << 6) | (1 << 7))
                def drop():
                    os.setgroups([])
                    os.setgid(65534)
                    os.setuid(65534)
                options["preexec_fn"] = drop
        result = subprocess.run(["/bin/sh", str(helper), *args], env=self.env,
                                text=True, capture_output=True, **options)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def floor(self, version):
        self.state.mkdir(exist_ok=True)
        (self.state / "min-version").write_text(f"format=1\nversion={version}\n")

    def image_version(self, value):
        path = self.root / "target/usr/lib/msd/version"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        self.env["MSD_RAUC_VERSION_PATH"] = str(path)

    def test_init_and_raise_are_monotonic_and_idempotent(self):
        self.run_helper("init")
        floor = self.state / "min-version"
        self.assertEqual(floor.read_bytes(), b"format=1\nversion=100\n")
        before = self.snapshot()
        self.run_helper("init")
        self.run_helper("raise", "100")
        self.run_helper("raise", "99", code=2)
        self.assertEqual(before, self.snapshot())
        self.run_helper("raise", "101")
        self.assertEqual(floor.read_bytes(), b"format=1\nversion=101\n")
        self.assertEqual(floor.stat().st_mode & 0o777, 0o600)
        calls = (self.logs / "fsync").read_text().splitlines()
        self.assertEqual(calls[0], str(self.state / ".."))
        self.assertIn("/.min-version.", calls[1])
        self.assertEqual(calls[2], str(self.state))
        self.assertEqual(len(calls), 5)

    def test_all_saves_sync_filesystem_after_directory_and_propagate_failure(self):
        for command in (("init",), ("raise", "100"), ("reconcile",)):
            for fail in (False, True):
                with self.subTest(command=command, fail=fail):
                    self.floor("99")
                    if command == ("init",):
                        (self.state / "min-version").unlink()
                    for name in ("fsync", "syncfs"):
                        (self.logs / name).unlink(missing_ok=True)
                    self.write_shim("msd-syncfs", '''#!/bin/sh
[ "$(tail -n 1 "$MSD_RAUC_TEST_LOG/fsync")" = "$MSD_RAUC_STATE_DIR" ] || exit 3
printf '%s\n' "$*" >> "$MSD_RAUC_TEST_LOG/syncfs"
[ "${MSD_RAUC_TEST_SYNCFS_FAIL:-0}" = 0 ]
''')
                    self.env["MSD_RAUC_TEST_SYNCFS_FAIL"] = str(int(fail))
                    result = self.run_helper(*command, code=2 if fail else 0)
                    self.assertEqual((self.logs / "syncfs").read_text(), "/data\n")
                    self.assertEqual((self.state / "min-version").read_text(),
                                     "format=1\nversion=100\n")
                    if fail:
                        self.assertIn("cannot sync data filesystem", result.stderr)
                    before = (self.logs / "syncfs").read_text()
                    self.run_helper("init")
                    self.run_helper("raise", "100")
                    self.run_helper("reconcile")
                    self.run_helper("reconcile", "--check", code=1)
                    self.run_helper("check", "101")
                    self.assertEqual((self.logs / "syncfs").read_text(), before)

    def test_check_uses_new_image_path_and_accepts_floor_equality(self):
        self.floor("102")
        legacy = self.root / "target/usr/share/msd-update/version"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("999\n")
        before = self.snapshot()
        self.run_helper("check", "102")
        self.run_helper("check", "103")
        for value in ("99", "100", "101"):
            self.run_helper("check", value, code=2)
        self.assertEqual(before, self.snapshot())
        source = BACKEND.with_name("rauc-version").read_text()
        self.assertIn("MSD_RAUC_VERSION_PATH:-/usr/lib/msd/version", source)
        self.assertNotIn("/usr/share/msd-update", source)

    def test_missing_floor_queries_do_not_create_anything(self):
        self.image_version("100\n")
        before = self.snapshot()
        for args in (("check", "101"), ("raise", "101"), ("reconcile", "--check"),
                     ("reconcile",)):
            self.run_helper(*args, code=2)
            self.assertEqual(before, self.snapshot())
        self.assertFalse((self.logs / "mkdir").exists())
        self.assertFalse((self.logs / "fsync").exists())

    def test_invalid_versions_and_floor_bytes_are_rejected_without_writes(self):
        invalid = ("", "0", "00", "01", "-1", "+1", " 1", "1 ", "1\t",
                   "1.0", "1\n2", "1\r", "1\x00")
        self.floor("100")
        for value in invalid:
            for command in ("check", "raise"):
                if "\x00" not in value:
                    before = self.snapshot()
                    self.run_helper(command, value, code=2)
                    self.assertEqual(before, self.snapshot())
            self.floor(value)
            before = self.snapshot()
            for args in (("init",), ("check", "200"), ("raise", "200"),
                         ("reconcile",), ("reconcile", "--check")):
                self.run_helper(*args, code=2)
                self.assertEqual(before, self.snapshot())
        for raw in (b"", b"format=2\nversion=100\n", b"version=100\nformat=1\n",
                    b"format=1\nversion=100", b"format=1\nversion=100\n\n",
                    b"format=1\nversion=100\nextra", b"format=1\nversion=100\nversion=100\n"):
            (self.state / "min-version").write_bytes(raw)
            before = self.snapshot()
            self.run_helper("init", code=2)
            self.assertEqual(before, self.snapshot())

    def test_invalid_image_version_is_rejected(self):
        self.floor("99")
        for value in ("0\n", "01\n", "100", " 100\n", "100 \n", "100\n\n",
                      "", "100\x00\n"):
            self.image_version(value)
            before = self.snapshot()
            for args in (("check", "101"), ("reconcile", "--check")):
                self.run_helper(*args, code=2)
                self.assertEqual(before, self.snapshot())
            self.run_helper("init")
            self.assertEqual(before, self.snapshot())
            (self.state / "min-version").unlink()
            self.run_helper("init", code=2)
            self.assertFalse((self.state / "min-version").exists())
            self.floor("99")

    def test_unreadable_and_symlink_floor_is_not_overwritten(self):
        self.floor("100")
        floor = self.state / "min-version"
        floor.chmod(0)
        self.run_helper("check", "101", code=2, unprivileged=True)
        floor.chmod(0o600)
        floor.unlink()
        floor.symlink_to(self.root / "missing")
        self.run_helper("init", code=2)
        self.assertTrue(floor.is_symlink())
        self.assertFalse((self.root / "missing").exists())

    def test_large_integer_comparison_is_exact(self):
        self.image_version("99999999999999999999999999999999999990\n")
        self.floor("99999999999999999999999999999999999991")
        self.run_helper("check", "99999999999999999999999999999999999991")
        self.run_helper("check", "99999999999999999999999999999999999990", code=2)
        self.run_helper("raise", "99999999999999999999999999999999999992")
        self.run_helper("raise", "99999999999999999999999999999999999991", code=2)
        self.run_helper("raise", "100000000000000000000000000000000000000")

    def test_reconcile_checks_committed_primary_and_trial_without_writes(self):
        self.image_version("100\n")
        self.floor("99")
        before = self.snapshot()
        self.run_helper("reconcile", "--check")
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.logs / "mkdir").exists())
        self.assertFalse((self.logs / "fsync").exists())
        self.current("A", 1)
        self.run_helper("reconcile", "--check", code=1)
        self.run_helper("reconcile")
        self.assertEqual(before, self.snapshot())
        self.current("A", 0)
        self.autoboot("B")
        before = self.snapshot()
        self.run_helper("reconcile", "--check", code=1)
        self.run_helper("reconcile")
        self.assertEqual(before, self.snapshot())
        self.current("B", 0)
        self.run_helper("reconcile", "--check")
        self.run_helper("reconcile")
        self.assertEqual((self.state / "min-version").read_text(), "format=1\nversion=100\n")
        before = self.snapshot()
        self.run_helper("reconcile", "--check", code=1)
        self.run_helper("reconcile")
        self.image_version("99\n")
        self.run_helper("reconcile", "--check", code=1)
        self.run_helper("reconcile")
        self.assertEqual(before, self.snapshot())

    def test_reconcile_refuses_bad_primary_and_slot(self):
        self.floor("99")
        self.cmdline.write_text("rauc.slot=B\n")
        self.run_helper("reconcile", "--check", code=2)
        self.current("A", 0)
        (self.p1 / "autoboot.txt").write_text("boot_partition=2\n")
        self.run_helper("reconcile", "--check", code=2)
        del self.env["MSD_RAUC_ROOT_DEV"]
        self.env["MSD_RAUC_ROOT_PATH"] = str(self.root / "missing-root")
        self.run_helper("reconcile", "--check", code=2)
        self.assertFalse((self.logs / "mkdir").exists())

    def test_boot_info_all_slots_and_rejects_disagreement_without_writes(self):
        self.image_version("100\n")
        for slot in ("A", "B"):
            for trial in (0, 1):
                self.current(slot, trial)
                before = self.snapshot()
                result = self.run_helper(boot_info=True)
                self.assertEqual(result.stdout, f"slot={slot}\ntryboot={trial}\n")
                self.assertEqual(before, self.snapshot())
        self.current("A", 0)
        self.cmdline.write_text("rauc.slot=B\n")
        self.run_helper(boot_info=True, code=1)
        self.current("A", 2)
        self.run_helper(boot_info=True, code=1)
        self.current("A", 0)
        self.env["MSD_RAUC_ROOT_DEV"] = str(os.makedev(179, 6))
        self.run_helper(boot_info=True, code=1)
        self.assertFalse(self.state.exists())
        self.assertFalse((self.logs / "mkdir").exists())
        self.assertFalse((self.logs / "fsync").exists())

    def test_interruption_leaves_old_or_new_complete_floor(self):
        self.image_version("100\n")
        for boundary in ("file", "rename", "directory"):
            self.floor("100")
            self.write_shim("fsync", '''#!/bin/sh
case "$MSD_RAUC_TEST_BOUNDARY:$1" in
file:*/.min-version.*|directory:*/state) kill -KILL "$PPID"; exit 1 ;;
esac
exit 0
''')
            self.write_shim("mv", f'''#!/bin/sh
if [ "$MSD_RAUC_TEST_BOUNDARY" = rename ]; then kill -KILL "$PPID"; exit 1; fi
exec "{shutil.which("mv")}" "$@"
''')
            self.env["MSD_RAUC_TEST_BOUNDARY"] = boundary
            self.run_helper("raise", "101", code=-signal.SIGKILL)
            expected = "101" if boundary == "directory" else "100"
            self.assertEqual((self.state / "min-version").read_text(),
                             f"format=1\nversion={expected}\n")
            before = self.snapshot()
            self.run_helper("check", "102")
            self.assertEqual(before, self.snapshot())
        self.assertTrue(list(self.state.glob(".min-version.*")))

    def test_invalid_commands_do_not_create_state(self):
        for args in ((), ("init", "extra"), ("check",), ("raise",),
                     ("reconcile", "bad"), ("unknown",)):
            self.run_helper(*args, code=2)
        self.assertFalse(self.state.exists())

    def test_read_only_helpers_never_invoke_file_mutators(self):
        self.image_version("100\n")
        self.floor("99")
        for name in ("mkdir", "mktemp", "mv", "rm", "touch", "logger", "fsync"):
            self.write_shim(name, "#!/bin/sh\nprintf 'unexpected mutation\\n' >&2\nexit 97\n")
        before = {str(p.relative_to(self.root)): (p.lstat().st_ino, p.lstat().st_mtime_ns)
                  for p in self.root.rglob("*")}
        self.run_helper("check", "101")
        self.run_helper("reconcile", "--check")
        self.run_helper(boot_info=True)
        after = {str(p.relative_to(self.root)): (p.lstat().st_ino, p.lstat().st_mtime_ns)
                 for p in self.root.rglob("*")}
        self.assertEqual(before, after)

    def test_reconcile_missing_real_mountpoint_does_not_create_it(self):
        self.floor("99")
        del self.env["MSD_RAUC_P1_DIR"]
        mountpoint = self.root / "absent-mountpoint"
        self.env["MSD_RAUC_P1_MOUNTPOINT"] = str(mountpoint)
        self.run_helper("reconcile", "--check", code=2)
        self.assertFalse(mountpoint.exists())
        self.assertFalse((self.logs / "mkdir").exists())

    def mount_stubs(self):
        del self.env["MSD_RAUC_P1_DIR"]
        self.env.pop("MSD_RAUC_P1_DEVICE", None)
        self.env["MSD_RAUC_P1_MOUNTPOINT"] = str(self.p1)
        self.env["MSD_RAUC_TEST_MOUNTPOINT"] = str(self.p1)
        self.env["MSD_RAUC_TEST_MOUNT_CASE"] = "success"
        mountinfo = self.root / "mountinfo"
        mountinfo.write_text("29 23 179:1 / /elsewhere ro - vfat /dev/mmcblk0p1 ro\n")
        self.env["MSD_RAUC_TEST_MOUNTINFO"] = str(mountinfo)
        self.write_shim("awk", f'''#!/bin/sh
if [ "$#" -eq 4 ] && [ "$4" = /proc/self/mountinfo ]; then
    exec "{shutil.which("awk")}" "$1" "$2" "$3" "$MSD_RAUC_TEST_MOUNTINFO"
fi
exec "{shutil.which("awk")}" "$@"
''')
        self.write_shim("ls", f'''#!/bin/sh
if [ "$#" -eq 2 ] && [ "$1" = -A ] && [ "$2" = "$MSD_RAUC_TEST_MOUNTPOINT" ]; then
    if [ "$MSD_RAUC_TEST_MOUNT_CASE" = nonempty ]; then printf 'occupied\n'; fi
    exit 0
fi
exec "{shutil.which("ls")}" "$@"
''')
        self.write_shim("mount", '''#!/bin/sh
printf '%s\n' "$@" > "$MSD_RAUC_TEST_LOG/mount"
printf 'mount\n' >> "$MSD_RAUC_TEST_LOG/mount-events"
[ "$MSD_RAUC_TEST_MOUNT_CASE" != mount-failure ]
''')
        self.write_shim("umount", '''#!/bin/sh
printf '%s\n' "$@" > "$MSD_RAUC_TEST_LOG/umount"
printf 'umount\n' >> "$MSD_RAUC_TEST_LOG/mount-events"
[ "$MSD_RAUC_TEST_MOUNT_CASE" != umount-failure ]
''')
        return mountinfo

    def test_reconcile_mounts_read_only_and_unmounts_for_check_and_raise(self):
        self.mount_stubs()
        for args in (("reconcile", "--check"), ("reconcile",)):
            with self.subTest(args=args):
                self.floor("99")
                (self.logs / "mount-events").unlink(missing_ok=True)
                before = (self.state / "min-version").stat()
                self.run_helper(*args)
                self.assertEqual((self.logs / "mount").read_text().splitlines(),
                                 ["-t", "vfat", "-o", "ro", "/dev/mmcblk0p1", str(self.p1)])
                self.assertEqual((self.logs / "umount").read_text().splitlines(), [str(self.p1)])
                self.assertEqual((self.logs / "mount-events").read_text().splitlines(),
                                 ["mount", "umount"])
                floor = self.state / "min-version"
                if len(args) == 2:
                    self.assertEqual(floor.read_text(), "format=1\nversion=99\n")
                    self.assertEqual((floor.stat().st_ino, floor.stat().st_mtime_ns),
                                     (before.st_ino, before.st_mtime_ns))
                    self.assertFalse((self.logs / "fsync").exists())
                else:
                    self.assertEqual(floor.read_text(), "format=1\nversion=100\n")

    def test_reconcile_default_mount_arguments_and_failed_mount_cleanup(self):
        self.mount_stubs()
        source = BACKEND.with_name("rauc-version").read_text()
        self.assertIn("P1_MOUNT=${MSD_RAUC_P1_DIR:-${MSD_RAUC_P1_MOUNTPOINT:-/mnt}}", source)
        self.env["MSD_RAUC_TEST_MOUNT_CASE"] = "mount-failure"
        self.floor("99")
        before = self.snapshot()
        self.run_helper("reconcile", "--check", code=2)
        self.assertEqual((self.logs / "mount").read_text().splitlines(),
                         ["-t", "vfat", "-o", "ro", "/dev/mmcblk0p1", str(self.p1)])
        self.assertFalse((self.logs / "umount").exists())
        self.assertEqual(before, self.snapshot())

    def test_reconcile_unmounts_after_invalid_primary_and_save_failure(self):
        self.mount_stubs()
        self.floor("99")
        (self.p1 / "autoboot.txt").write_text("boot_partition=2\n")
        self.run_helper("reconcile", "--check", code=2)
        self.assertEqual((self.logs / "umount").read_text().splitlines(), [str(self.p1)])
        self.assertEqual((self.logs / "mount-events").read_text().splitlines(),
                         ["mount", "umount"])
        self.autoboot("A")
        (self.logs / "mount-events").unlink()
        self.write_shim("fsync", "#!/bin/sh\nexit 1\n")
        self.run_helper("reconcile", code=2)
        self.assertEqual((self.logs / "mount-events").read_text().splitlines(),
                         ["mount", "umount"])
        self.assertEqual((self.state / "min-version").read_text(), "format=1\nversion=99\n")

    def test_reconcile_reports_unmount_failure(self):
        self.mount_stubs()
        self.env["MSD_RAUC_TEST_MOUNT_CASE"] = "umount-failure"
        self.floor("99")
        before = self.snapshot()
        self.run_helper("reconcile", "--check", code=2)
        self.assertEqual((self.logs / "mount-events").read_text().splitlines(),
                         ["mount", "umount"])
        self.assertEqual(before, self.snapshot())

    def test_reconcile_rejects_mounted_or_nonempty_mountpoint(self):
        mountinfo = self.mount_stubs()
        self.floor("99")
        mountinfo.write_text(f"29 23 179:1 / {self.p1} ro - vfat /dev/mmcblk0p1 ro\n")
        before = self.snapshot()
        self.run_helper("reconcile", "--check", code=2)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.logs / "mount").exists())
        self.assertFalse((self.logs / "umount").exists())
        mountinfo.write_text("")
        self.env["MSD_RAUC_TEST_MOUNT_CASE"] = "nonempty"
        before = self.snapshot()
        self.run_helper("reconcile", "--check", code=2)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.logs / "mount").exists())
        self.assertFalse((self.logs / "umount").exists())


if __name__ == "__main__":
    unittest.main()
