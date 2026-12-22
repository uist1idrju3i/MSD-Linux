"""Twelve host-only contract groups for immutable seed lifecycles."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import seed
import seed_vm
import rootfs_cache
from seed_fixture import fields, frames, PIN_RECOVERY


HERE = Path(__file__).resolve().parent
NONCE = "d" * 32


class SeedFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.output = self.root / "output"
        for name in (*seed.REQUIRED_INPUTS, "build/linux-test/.config",
                     "build/linux-test/include/config/kernel.release", "build/busybox-test/.config",
                     "host/bin/fdtput"):
            path = self.output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test-kernel\n" if name.endswith("kernel.release") else name)
        (self.output / ".config").write_text("BR2_MSD_DEVELOPMENT_IMAGE=y\n")
        self.store = self.root / "store"
        self.master = self.root / "master"
        self.work = self.root / "credentials"
        self.run = self.root / "run"
        for path in (self.store, self.master, self.work, self.run):
            path.mkdir(mode=0o700)
        self.identity = dict(commit="a" * 40, buildroot=dict(commit="b" * 40, version="2026.08"))
        self.tools = dict(qemu=dict(path="/fake/qemu", sha256="f" * 64),
                          fdtput=dict(path="/fake/fdtput", sha256="e" * 64))
        self.patches = [mock.patch.object(seed, "IMAGE_BYTES", 4096),
                        mock.patch.object(seed, "source_identity", return_value=self.identity),
                        mock.patch.object(seed, "tools", return_value=self.tools),
                        mock.patch("storage.persistent", side_effect=Path)]
        for patch in self.patches:
            patch.start()
        self.build = self.output / "fs-compare/build-provenance.json"
        seed.write(self.build, dict(schema=seed.BUILD_SCHEMA, source=self.identity, files=seed.inputs(self.output)))
        self.plan = self.root / "plan.json"
        self.approval = seed.plan(self.output, self.build, "full", self.store, self.master, self.plan)
        self.facts = seed_vm.parse(frames(NONCE), NONCE)
        self.boots = []

    def tearDown(self):
        for path in self.root.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)
        for patch in reversed(self.patches):
            patch.stop()
        self.temporary.cleanup()

    def fake_boot(self, image, output, credential, fresh, log, dtb):
        self.boots.append((Path(image), fresh))
        if fresh:
            seed.write(credential, dict(pin="0123456789abcdef01234567", recovery=PIN_RECOVERY))
        log.write_text("fake serial: authenticated, unmounted, reaped\n")
        log.with_suffix(".log.diagnostic.json").write_text("[]\n")
        return copy.deepcopy(self.facts)

    def make_seed(self):
        with mock.patch.object(seed, "profile_dtb", side_effect=lambda out, profile, dst:
                               dst.write_bytes(b"fake dtb")):
            result = seed.create(self.plan, self.approval, boot=self.fake_boot)
        return self.store / result["id"], result["manifest_sha256"]

    def verify(self, directory, expected):
        return seed.verify(directory, expected, self.output)

    def edit_manifest(self, directory, change):
        path = directory / "manifest.json"
        value = seed.load(path)
        change(value)
        path.chmod(0o600)
        path.write_bytes(seed.canonical(value))
        path.chmod(0o400)
        return seed.digest(path)


class SeedContracts(SeedFixture):
    def test_product_build_is_rejected_before_reuse_or_seed_plan(self):
        config = self.output / ".config"
        for contents in ("", "# BR2_MSD_DEVELOPMENT_IMAGE is not set\n", None):
            with self.subTest(contents=contents):
                if contents is None:
                    config.unlink()
                else:
                    config.write_text(contents)
                    self.build.unlink()
                    seed.write(self.build, dict(schema=seed.BUILD_SCHEMA, source=self.identity,
                                                files=seed.inputs(self.output)))
                self.plan.unlink(missing_ok=True)
                with mock.patch.object(seed, "tools") as tools:
                    with self.assertRaisesRegex(ValueError, "development profile required"):
                        seed.plan(self.output, self.build, "full", self.store, self.master, self.plan)
                    tools.assert_not_called()
                with self.assertRaisesRegex(ValueError, "development profile required"):
                    rootfs_cache.reuse_build(self.output)
                self.assertFalse(self.plan.exists())


    def test_01_manifest_normal_empty_malformed_schema_required_and_duplicate(self):
        directory, expected = self.make_seed()
        original = (directory / "manifest.json").read_bytes()
        self.assertEqual(self.verify(directory, expected)["schema"], seed.SCHEMA)
        for payload in (b"", b"{", b"[]", b'{"schema":1,"schema":2}'):
            with self.subTest(payload=payload):
                path = directory / "manifest.json"
                path.chmod(0o600)
                path.write_bytes(payload)
                path.chmod(0o400)
                with self.assertRaises(ValueError):
                    self.verify(directory, seed.digest(path))
        (directory / "manifest.json").chmod(0o600)
        (directory / "manifest.json").write_bytes(original)
        (directory / "manifest.json").chmod(0o400)
        value = seed.load(directory / "manifest.json")
        for field in value:
            with self.subTest(field=field), self.assertRaises(ValueError):
                seed.manifest_valid({key: item for key, item in value.items() if key != field})
        expected = self.edit_manifest(directory, lambda item: item.update(schema="unknown"))
        with self.assertRaisesRegex(ValueError, "seed_schema_mismatch"):
            self.verify(directory, expected)

    def test_manifest_field_types_are_rejected_before_use(self):
        directory, expected = self.make_seed()
        original = seed.load(directory / "manifest.json")
        for field in original:
            with self.subTest(field=field):
                value = copy.deepcopy(original)
                value[field] = None
                path = directory / "manifest.json"
                path.chmod(0o600)
                path.write_bytes(seed.canonical(value))
                path.chmod(0o400)
                with self.assertRaises(ValueError):
                    self.verify(directory, seed.digest(path))

    def test_02_all_artifact_and_harness_mismatches(self):
        directory, expected = self.make_seed()
        for relative in seed.inputs(self.output):
            path = self.output / relative
            original = path.read_bytes()
            path.write_bytes(original + b"changed")
            with self.subTest(path=relative), self.assertRaisesRegex(ValueError, "artifact_mismatch"):
                self.verify(directory, expected)
            path.write_bytes(original)
        with mock.patch.object(seed, "harness", return_value={}):
            with self.assertRaisesRegex(ValueError, "harness_mismatch"):
                self.verify(directory, expected)
        self.build.unlink()
        with self.assertRaises(ValueError):
            self.verify(directory, expected)

    def test_03_ready_pending_unknown_keyslots_uuid_and_partition(self):
        changes = [lambda x: x["luks"].update(label="pending"),
                   lambda x: x["luks"].update(label="unknown"),
                   lambda x: x["luks"].update(type="LUKS1"),
                   lambda x: x["luks"].update(keyslots=[1]),
                   lambda x: x["luks"].update(keyslots=[0, 1, 2]),
                   lambda x: x["luks"].update(uuid="wrong"),
                   lambda x: x["btrfs"].update(uuid="wrong"),
                   lambda x: x["btrfs"].update(checksum="crc32c"),
                   lambda x: x["btrfs"].update(data="single"),
                   lambda x: x["btrfs"].update(metadata="single"),
                   lambda x: x.update(mount=["rw"]),
                   lambda x: x.update(partitions=[]),
                   lambda x: x["version"].update(floor="format=1\nversion=999\n"),
                   lambda x: x["slots"].update(trying="B"),
                   lambda x: x["slots"].update(tryboot=1)]
        for change in changes:
            value = copy.deepcopy(self.facts)
            change(value)
            with self.subTest(change=change), self.assertRaises(ValueError):
                seed.facts_valid(value)

    def test_04_clean_seed_and_previous_trial_rejection(self):
        value = copy.deepcopy(self.facts)
        value["clean"] = False
        with self.assertRaisesRegex(ValueError, "previous_trial_data"):
            seed.facts_valid(value)
        session = mock.Mock(text=frames(NONCE))
        expected = dict(self.facts, clean=False)
        self.assertTrue(seed_vm.gate(session, NONCE, expected, "verify"))
        session.send.assert_called_once_with(f"msd.seed.accept:{NONCE}".encode())

    def test_05_creation_always_cold_clones_and_requires_matching_state(self):
        directory, expected = self.make_seed()
        self.assertEqual([fresh for image, fresh in self.boots], [True, False])
        self.assertTrue(all(image != directory / "sdcard.img" for image, _ in self.boots))
        self.assertNotEqual(self.boots[0][0], self.boots[1][0])
        self.assertFalse(list(directory.glob("*.diagnostic.json")))
        self.verify(directory, expected)
        secret = seed.load(self.master / (directory.name + ".json"))
        self.assertEqual(secret["recovery"], PIN_RECOVERY)
        self.assertEqual(seed.load(directory / "manifest.json")["credential_ref"], directory.name)

    def test_06_credential_privacy_permissions_missing_format_and_working_copy(self):
        directory, expected = self.make_seed()
        manifest = self.verify(directory, expected)
        destination = self.work / "credential.json"
        master = self.master / (directory.name + ".json")
        for mode in (0o644, 0o400):
            master.chmod(mode)
            with self.assertRaisesRegex(ValueError, "credential_permissions"):
                seed.working_credentials(directory, manifest, self.master, destination, [self.run])
        master.chmod(0o600)
        seed.working_credentials(directory, manifest, self.master, destination, [self.run])
        self.assertEqual(master.read_bytes(), destination.read_bytes())
        destination.unlink()
        self.assertTrue(master.exists())
        for path in directory.iterdir():
            self.assertNotIn(b"0123456789abcdef01234567", path.read_bytes())
            self.assertNotIn(PIN_RECOVERY.encode(), path.read_bytes())
        master.unlink()
        with self.assertRaisesRegex(ValueError, "credential_missing"):
            seed.working_credentials(directory, manifest, self.master, destination, [])
        seed.write(master, dict(pin="bad", recovery=None))
        with self.assertRaisesRegex(ValueError, "credential_invalid"):
            seed.working_credentials(directory, manifest, self.master, destination, [])
        with self.assertRaisesRegex(ValueError, "private_store_in_archive"):
            seed.working_credentials(directory, manifest, self.master, destination, [self.master.parent])

    def test_07_unapproved_interrupted_and_failed_generation_do_not_publish(self):
        with self.assertRaisesRegex(ValueError, "not_approved"):
            seed.create(self.plan, "0" * 64, boot=self.fake_boot)
        for error in (InterruptedError("signal"), TimeoutError("deadline"), ValueError("unmount")):
            with mock.patch.object(seed, "profile_dtb", side_effect=lambda out, profile, dst:
                                   dst.write_bytes(b"fake dtb")):
                with self.assertRaises(type(error)):
                    seed.create(self.plan, self.approval, boot=mock.Mock(side_effect=error))
            self.assertEqual(list(self.master.iterdir()), [])
            self.assertFalse(any(path.name[0] != "." for path in self.store.iterdir()))

    def test_cold_clone_mismatch_and_interruption_do_not_publish(self):
        for fail in (False, True):
            def boot(image, output, credential, fresh, log, dtb):
                facts = self.fake_boot(image, output, credential, fresh, log, dtb)
                if not fresh:
                    if fail:
                        raise ValueError("seed_serial_pin_rejected")
                    facts["luks"]["uuid"] = "33333333-3333-3333-3333-333333333333"
                return facts

            with mock.patch.object(seed, "profile_dtb", side_effect=lambda out, profile, dst:
                                   dst.write_bytes(b"fake dtb")):
                with self.assertRaisesRegex(ValueError, "seed_(cold_state_mismatch|serial_pin_rejected)"):
                    seed.create(self.plan, self.approval, boot=boot)
            self.assertEqual(list(self.master.iterdir()), [])
            self.assertFalse(any(path.name[0] != "." for path in self.store.iterdir()))

    def test_publication_directory_sync_failure_does_not_leave_ready_seed(self):
        real_sync = seed.sync_directory

        def sync(path):
            if Path(path) == self.store and any(not member.name.startswith(".") for member in self.store.iterdir()):
                raise OSError("injected directory fsync failure")
            real_sync(path)

        with mock.patch.object(seed, "sync_directory", side_effect=sync), self.assertRaises(OSError):
            self.make_seed()
        self.assertEqual(list(self.master.iterdir()), [])
        self.assertFalse(any(not path.name.startswith(".") for path in self.store.iterdir()))

    def test_08_clone_independence_copy_modes_and_original_hash(self):
        directory, expected = self.make_seed()
        original = (directory / "sdcard.img").read_bytes()
        targets = []
        for mode in ("auto", "never"):
            image = self.run / (mode + ".img")
            seed.clone(directory, expected, self.output, image, self.run / (mode + ".json"), mode)
            targets.append(image)
            self.assertNotEqual(image.stat().st_ino, (directory / "sdcard.img").stat().st_ino)
        targets[0].write_bytes(b"independent write")
        self.assertEqual(targets[1].read_bytes(), original)
        self.assertEqual((directory / "sdcard.img").read_bytes(), original)
        for target in (targets[1], directory / "sdcard.img"):
            with self.assertRaises(ValueError):
                seed.clone(directory, expected, self.output, target, self.run / "exists.json")
        link = self.run / "link.img"
        link.symlink_to(self.run / "missing")
        with self.assertRaises(ValueError):
            seed.clone(directory, expected, self.output, link, self.run / "link.json")
        with mock.patch.object(seed.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "cp")):
            with self.assertRaises(subprocess.CalledProcessError):
                seed.clone(directory, expected, self.output, self.run / "failed.img", self.run / "failed.json")
        self.assertFalse((self.run / "failed.img").exists())

    def test_09_seed_permissions_aliases_and_drive_overrides(self):
        directory, expected = self.make_seed()
        image = directory / "sdcard.img"
        for mode in (0o400, 0o444):
            image.chmod(mode)
            self.verify(directory, expected)
        for mode in (0o600, 0o644):
            image.chmod(mode)
            with self.assertRaisesRegex(ValueError, "seed_permissions"):
                self.verify(directory, expected)
        image.chmod(0o400)
        os.link(image, self.run / "hardlink")
        with self.assertRaisesRegex(ValueError, "seed_permissions"):
            self.verify(directory, expected)
        for name in ("QEMU_DRIVE_FILE", "QEMU_DRIVE_FORMAT", "QEMU_EXTRA_ARGS", "QEMU_BIN", "QEMU_ICOUNT", "LD_PRELOAD"):
            with mock.patch.dict(os.environ, {name: str(image)}), self.assertRaisesRegex(ValueError, "override"):
                seed.safe_environment(self.output)

    def test_10_phase_gate_normal_missing_and_mismatch(self):
        session = mock.Mock(text=frames(NONCE))
        self.assertTrue(seed_vm.gate(session, NONCE, self.facts, "run"))
        self.assertFalse(seed_vm.gate(mock.Mock(text=b""), NONCE, self.facts, "run"))
        wrong = copy.deepcopy(self.facts)
        wrong["luks"]["uuid"] = "33333333-3333-3333-3333-333333333333"
        with self.assertRaisesRegex(ValueError, "guest_state_mismatch"):
            seed_vm.gate(session, NONCE, wrong, "run")

    def test_11_plan_verify_and_clone_do_not_launch_vm_and_profiles_are_bound(self):
        directory, expected = self.make_seed()
        with mock.patch.object(seed_vm, "boot_seed", side_effect=AssertionError("VM must not start")):
            self.verify(directory, expected)
            seed.clone(directory, expected, self.output, self.run / "clone.img", self.run / "origin.json")
        catalog = self.root / "catalog.json"
        entry = dict(directory=str(directory), manifest_sha256=expected)
        seed.write(catalog, dict(schema=seed.SCHEMA, profiles=dict(full=entry, smoke=entry)))
        seed.select(catalog, "full", self.output)
        with self.assertRaisesRegex(ValueError, "profile_mismatch"):
            seed.select(catalog, "smoke", self.output)
        import preflight
        environment = dict(seed=dict(catalog_sha256=seed.digest(catalog),
                                     profiles=dict(full=entry, smoke=entry)))
        before = preflight.identity(environment, [])
        changed = copy.deepcopy(environment)
        changed["seed"]["profiles"]["full"]["manifest_sha256"] = "0" * 64
        self.assertNotEqual(before, preflight.identity(changed, []))

    def test_12_archive_exclusion_and_conservative_capacity(self):
        import storage
        with mock.patch.dict(os.environ, FSCMP_SEED_CREDENTIAL_STORE=str(self.run / "keys")):
            with self.assertRaisesRegex(ValueError, "private_store_in_archive"):
                storage.inventory(self.run)
        devices = lambda _: ("device", 1024 ** 5)
        amounts = storage.estimate({"output": self.root, "temp": self.root, "archive": self.root},
                                   1, 1, 1, 1, probe=devices)
        self.assertGreaterEqual(amounts["device"]["estimate"], 8 * storage.GIB)

    def test_build_provenance_requires_fresh_or_matching_output(self):
        seed.provenance_start(self.root / "start.json", self.output)
        seed.provenance_finish(self.root / "start.json", self.output)
        self.build.unlink()
        with self.assertRaisesRegex(ValueError, "missing_or_invalid"):
            seed.provenance_start(self.root / "untrusted.json", self.output)

    def test_disposal_deletes_seed_and_master_only_with_approval(self):
        directory, expected = self.make_seed()
        with self.assertRaisesRegex(ValueError, "not_approved"):
            seed.dispose(directory, expected, self.master, "wrong")
        seed.dispose(directory, expected, self.master, directory.name)
        self.assertFalse(directory.exists())
        self.assertEqual(list(self.master.iterdir()), [])

    def test_clone_corruption_and_required_reflink_fail_without_fallback(self):
        directory, expected = self.make_seed()
        image = self.run / "bad.img"

        def corrupt(command, **kwargs):
            os.write(kwargs["pass_fds"][1], b"corrupt")

        with mock.patch.object(seed.subprocess, "run", side_effect=corrupt):
            with self.assertRaisesRegex(ValueError, "clone_hash"):
                seed.clone(directory, expected, self.output, image, self.run / "bad.json")
        self.assertFalse(image.exists())
        with mock.patch.object(seed.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "cp")) as cp:
            with self.assertRaises(subprocess.CalledProcessError):
                seed.clone(directory, expected, self.output, image, self.run / "bad.json", "always")
        self.assertEqual(cp.call_count, 1)

    def test_missing_incomplete_tampered_and_mismatched_proofs(self):
        directory, expected = self.make_seed()
        with self.assertRaisesRegex(ValueError, "manifest_hash_mismatch"):
            self.verify(directory, "0" * 64)
        proof = directory / "cold.json"
        proof.chmod(0o600)
        proof.write_bytes(b"{}")
        proof.chmod(0o400)
        with self.assertRaisesRegex(ValueError, "proof_hash_mismatch"):
            self.verify(directory, expected)

    def test_credential_owner_directory_and_symlinks_are_rejected(self):
        directory, expected = self.make_seed()
        manifest = self.verify(directory, expected)
        destination = self.work / "credential.json"
        self.master.chmod(0o755)
        with self.assertRaises(ValueError):
            seed.working_credentials(directory, manifest, self.master, destination, [])
        self.master.chmod(0o700)
        master = self.master / (directory.name + ".json")
        actual_fstat = os.fstat
        inode = master.stat().st_ino

        def other_owner(fd):
            info = actual_fstat(fd)
            if info.st_ino == inode:
                row = list(info)
                row[4] = os.getuid() + 1
                return os.stat_result(row)
            return info

        with mock.patch.object(os, "fstat", side_effect=other_owner), self.assertRaisesRegex(ValueError, "credential_permissions"):
            seed.working_credentials(directory, manifest, self.master, destination, [])
        saved = master.with_suffix(".saved")
        master.rename(saved)
        master.symlink_to(saved)
        with self.assertRaises(ValueError):
            seed.working_credentials(directory, manifest, self.master, destination, [])


class SeedSerial(SeedFixture):
    def boot(self, mode="normal", fresh=True, timeout=1.5):
        credential = self.master / "serial.json"
        if not fresh:
            seed.write(credential, dict(pin="0123456789abcdef01234567", recovery=PIN_RECOVERY))
        pid = self.root / "vm.pid"
        dtb = self.root / "boot.dtb"
        dtb.write_bytes(b"fixture dtb")
        command = [sys.executable, str(HERE / "fake-seed-vm.py"), mode,
                   "fresh" if fresh else "ready", str(credential), str(pid)]
        try:
            return seed_vm.boot_seed(self.run / "fixture.img", self.output, credential, fresh,
                                     self.run / "serial.log", dtb,
                                     timeouts=dict.fromkeys(seed_vm.STAGE_TIMEOUTS, timeout),
                                     grace=0.2, launcher=command)
        finally:
            if pid.exists():
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(pid.read_text()), 0)

    def test_serial_fresh_and_ready(self):
        self.assertEqual(self.boot(), self.facts)
        (self.master / "serial.json").unlink()
        self.assertEqual(self.boot(fresh=False), self.facts)

    def test_serial_pending_unknown_eof_pin_disabled_wrong_pin(self):
        for mode in ("pending", "unknown", "eof", "recovery-only", "wrong-pin", "bad-slot"):
            with self.subTest(mode=mode), self.assertRaises((OSError, ValueError, TimeoutError)):
                self.boot(mode, fresh=False)
            (self.master / "serial.json").unlink(missing_ok=True)

    def test_serial_timeout_unmount_failure_nonzero_and_secret_disclosure(self):
        for mode in ("hang", "ignore-term", "busy-unmount", "bad-exit", "late-leak", "split-notice", "missing-field", "signal-parent"):
            with self.subTest(mode=mode), self.assertRaises((OSError, ValueError, TimeoutError)):
                self.boot(mode)
            log = (self.run / "serial.log").read_bytes()
            secret = seed.load(self.master / "serial.json")
            self.assertNotIn(secret["pin"].encode(), log)
            self.assertNotIn(PIN_RECOVERY.encode(), log)
            (self.master / "serial.json").unlink(missing_ok=True)

    def test_serial_stage_failures(self):
        for mode, error in (("hang", "timeout_boot"), ("setup-hang", "timeout_setup"),
                            ("setup-exit", "setup_exit"), ("residue", "timeout_probe"),
                            ("probe-exit", "probe_exit"), ("busy-unmount", "freeze_exit")):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "^seed_" + error + "$"):
                self.boot(mode)
            (self.master / "serial.json").unlink(missing_ok=True)

    def test_freeze_unmounts_children_deepest_first(self):
        mounts = self.root / "mountinfo"
        mounts.write_text(
            "1 0 0:1 / /etc rw - tmpfs tmpfs rw\n"
            "2 1 0:1 / /etc/a rw - tmpfs tmpfs rw\n"
            "3 1 0:1 / /etc/with\\040space rw - tmpfs tmpfs rw\n"
            "4 2 0:1 / /etc/a/deep rw - tmpfs tmpfs rw\n"
            "5 0 0:1 / /etc-other rw - tmpfs tmpfs rw\n")
        script = (seed.HERE / "fs-compare-seed-probe").read_text()
        script = script.replace("/proc/self/mountinfo", '"$TEST_MOUNTS"')
        script = script.replace("/usr/sbin/msd-syncfs", "msd_syncfs")
        script = script.replace("export LC_ALL=C", """export LC_ALL=C
msd_syncfs() { printf 'sync:%s\n' "$*"; }
umount() { printf 'unmount:%s\n' "$*"; [ "$1" != "$TEST_FAIL" ]; }
cryptsetup() { printf 'cryptsetup:%s\n' "$*"; }
""")
        expected = ["sync:/data", "unmount:/etc/a/deep", "unmount:/etc/a", "unmount:/etc/with space",
                    "unmount:/etc", "unmount:/run/etc-overlay/merged", "unmount:/data",
                    "cryptsetup:close msd-data", f"msd.seed: {NONCE} unmounted"]
        for fail, lines in (("", expected), ("/etc/a", expected[:3]), ("/data", expected[:7])):
            with self.subTest(fail=fail):
                result = subprocess.run(
                    ["sh", "-s", "freeze", NONCE, "test-kernel"], input=script,
                    env={**os.environ, "TEST_MOUNTS": str(mounts), "TEST_FAIL": fail},
                    text=True, capture_output=True)
                self.assertEqual(result.returncode, int(bool(fail)), result.stderr)
                self.assertEqual(result.stdout.splitlines(), lines)

    def test_seed_run_verify_and_cut_use_ready_authentication(self):
        shared = seed_vm.supervisor
        for test in ("smoke", "T2", "T3"):
            directory = self.run / test
            directory.mkdir(mode=0o700)
            credential = self.master / (test + ".json")
            seed.write(credential, dict(pin="0123456789abcdef01234567", recovery=PIN_RECOVERY))
            before = credential.read_bytes()
            dtb = self.root / (test + ".dtb")
            dtb.write_bytes(b"fake dtb")
            contract = directory / "seed-contract.json"
            seed.write(contract, dict(schema=seed.SCHEMA, nonce=NONCE, facts=self.facts,
                                      boot=dict(dtb_sha256=seed.digest(dtb))))
            phases = ("run", "verify") if test in ("T2", "T3") else ("run",)
            for phase in phases:
                command = [sys.executable, str(HERE / "fake-seed-vm.py"), "normal",
                           f"trial:{phase}:{test}", str(credential), str(directory / (phase + ".pid"))]
                marker = shared.CUT_MARKERS[test] if phase == "run" and test in ("T2", "T3") else shared.MARKERS[phase]
                mode = "cut" if phase == "run" and test in ("T2", "T3") else "normal"

                def stop():
                    log = directory / f"qemu-{phase}.log"
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        if log.exists() and marker in log.read_text():
                            shared.write_json(directory / f"request-{phase}.json", dict(mode=mode))
                            return
                        time.sleep(0.01)

                controller = threading.Thread(target=stop)
                controller.start()
                with mock.patch.dict(os.environ, DTB_IMAGE=str(dtb)):
                    result = shared.supervise(directory, phase, test, command, timeout=4, grace=0.3,
                                              credential_path=credential, seed_contract=contract)
                controller.join()
                self.assertTrue(shared.phase_ok(result, test, phase), result)
                self.assertEqual(credential.read_bytes(), before)
