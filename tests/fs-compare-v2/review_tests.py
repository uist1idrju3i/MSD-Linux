"""PR338 regression checks using only host fixtures and fake drivers."""

import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import seed
import preflight
from seed_tests import SeedFixture


HERE = Path(__file__).resolve().parent
V2 = seed.HERE


class ReviewPreflight(SeedFixture):
    def setUp(self):
        super().setUp()
        self.patches[3].stop()
        for relative in ("host/bin/fdtput", "host/bin/unsquashfs", "host/bin/mksquashfs", "host/sbin/sfdisk"):
            path = self.output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("host tool fixture, never executed")
            path.chmod(0o700)
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text("{}\n")

    def inspect(self, logs, matrix=False, archive=None, private=None, fallback=False):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("FSCMP_", "QEMU_"))}
        env.update(FSCMP_SEED_CATALOG=str(self.catalog),
                   FSCMP_SEED_CREDENTIAL_STORE=str(private or self.master))
        if matrix:
            env["FSCMP_MATRIX_DIR"] = str(logs / "matrix")
        elif not fallback:
            env["QEMU_LOG_DIR"] = str(logs)
        if archive is not None:
            env["FSCMP_ARCHIVE_DIR"] = str(archive)

        def selected(catalog, profile, output):
            return (dict(directory=str(self.store / profile), manifest_sha256="a" * 64),
                    dict(id="b" * 32, image=dict(sha256="c" * 64, bytes=4096)))

        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="host fixture version\n", stderr="")

        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(seed, "select", side_effect=selected), \
                mock.patch.object(preflight, "require_symbols"), \
                mock.patch.object(preflight.shutil, "which", return_value=str(self.output / "host/bin/fdtput")):
            options = dict(run_directory=logs / "probe") if fallback else {}
            return preflight.environment(self.output, runner=runner, **options)

    def test_temporary_build_output_accepts_persistent_single_and_matrix_logs(self):
        with tempfile.TemporaryDirectory(dir=seed.ROOT, prefix="output-review4-host-") as temporary:
            logs = Path(temporary) / "runs"
            logs.mkdir()
            for matrix in (False, True):
                for archive in (None, Path(temporary) / "archive"):
                    with self.subTest(matrix=matrix, archive=archive):
                        result = self.inspect(logs, matrix=matrix, archive=archive)
                        self.assertIn("seed", result)
            self.assertIn("seed", self.inspect(logs, fallback=True))

    def test_missing_run_location_is_not_inferred_from_build_output(self):
        env = dict(FSCMP_SEED_CATALOG=str(self.catalog), FSCMP_SEED_CREDENTIAL_STORE=str(self.master))
        with mock.patch.dict(os.environ, env, clear=True), self.assertRaisesRegex(ValueError, "seed_run_directory_required"):
            preflight.environment(self.output)

    def test_temporary_archive_and_log_roots_remain_rejected(self):
        with tempfile.TemporaryDirectory(dir=seed.ROOT, prefix="output-review4-host-") as temporary:
            logs = Path(temporary) / "runs"
            logs.mkdir()
            with self.assertRaisesRegex(ValueError, "persistent"):
                self.inspect(logs, archive=self.root / "archive")
            with self.assertRaisesRegex(ValueError, "persistent"):
                self.inspect(self.root / "logs", archive=Path(temporary) / "archive")


class ReviewCreationSignals(SeedFixture):
    def test_term_hup_int_during_post_boot_hash_clean_up_and_restore_handlers(self):
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(signal=signal.Signals(number).name):
                pid = os.fork()
                if pid == 0:
                    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                        signal.signal(sig, signal.SIG_DFL)
                    original = {sig: signal.getsignal(sig) for sig in
                                (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
                    digest = seed.digest

                    def interrupt_after_boot(path):
                        if Path(path).name == "sdcard.img" and self.boots:
                            os.kill(os.getpid(), number)
                        return digest(path)

                    try:
                        with mock.patch.object(seed, "digest", side_effect=interrupt_after_boot):
                            self.make_seed()
                    except ValueError as error:
                        restored = all(signal.getsignal(sig) == handler for sig, handler in original.items())
                        os._exit(0 if str(error) == "seed_interrupted" and restored else 2)
                    except BaseException:
                        os._exit(3)
                    os._exit(4)
                _, status = os.waitpid(pid, 0)
                masters = len(list(self.master.iterdir()))
                images = len(list(self.store.glob("*/sdcard.img")))
                self.assertTrue(os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0,
                                f"wait status={status}; master_count={masters}; unpublished_images={images}")
                self.assertEqual(masters, 0)
                self.assertEqual(images, 0)
                self.assertTrue(all(path.name.startswith(".failed-") for path in self.store.iterdir()))


class ReviewMatrix(unittest.TestCase):
    def test_zero_attempt_identity_changes_only_after_approval_and_matches_checked_catalog(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            matrix = root / "trial"
            matrix.mkdir()
            catalog = root / "catalog.json"
            catalog.write_text("A\n")
            seed.matrix_identity(matrix, catalog, commit=False)
            saved = matrix / "seed-identity.json"
            self.assertFalse(saved.exists())
            seed.matrix_identity(matrix, catalog)
            original = saved.read_bytes()
            catalog.write_text("B\n")
            approved = root / "environment.json"
            seed.write(approved, dict(seed=dict(catalog_sha256="0" * 64)))
            seed.matrix_identity(matrix, catalog, commit=False)
            self.assertEqual(saved.read_bytes(), original)
            with self.assertRaisesRegex(ValueError, "seed_matrix_catalog_changed_after_preflight"):
                seed.matrix_identity(matrix, catalog, environment=approved)
            self.assertEqual(saved.read_bytes(), original)
            approved.unlink()
            seed.write(approved, dict(seed=dict(catalog_sha256=seed.digest(catalog))))
            seed.matrix_identity(matrix, catalog, environment=approved)
            self.assertEqual(seed.load(saved)["catalog_sha256"], seed.digest(catalog))

    def test_rejected_preflight_catalog_does_not_pin_zero_attempt_matrix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / "tools"
            tools.mkdir()
            script = tools / "fs-compare-matrix.sh"
            script.write_bytes((V2 / script.name).read_bytes())
            (tools / "seed.py").symlink_to(V2 / "seed.py")
            (tools / "preflight.py").write_text(
                "import os,sys\nfrom pathlib import Path\n"
                f"sys.path.insert(0,{str(V2)!r})\nfrom preflight import registry\n"
                "if __name__ == '__main__' and sys.argv[1] == 'gate':\n"
                "    state=Path(os.environ['FSCMP_SEED_CATALOG']).read_text().strip()\n"
                "    print('fake preflight reached: '+state)\n"
                "    sys.exit(41 if state == 'bad' else 42)\n")
            plan = root / "plan.tsv"
            plan.write_text("E1\tsmoke\t1\n")
            catalog = root / "catalog.json"
            runs = root / "runs"
            command = ["bash", str(script), "--matrix-id", "trial", "--runs-dir", str(runs),
                       "--seed-catalog", str(catalog), "--seed-credentials", str(root / "private"), str(plan)]
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith(("FSCMP_", "FS_COMPARE_", "QEMU_"))}
            catalog.write_text("bad\n")
            bad = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
            pinned = (runs / "trial/seed-identity.json").exists()
            catalog.write_text("good\n")
            corrected = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(bad.returncode, 41, bad.stdout + bad.stderr)
            self.assertFalse(pinned, "preflight-rejected catalog was pinned before any attempt")
            self.assertEqual(corrected.returncode, 42, corrected.stdout + corrected.stderr)
            self.assertIn("fake preflight reached: good", corrected.stdout)
            self.assertFalse((runs / "trial/seed-identity.json").exists())

    def test_prefix_siblings_are_not_attempts_of_a_new_matrix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            matrix = root / "trial"
            matrix.mkdir()
            for name in ("trial-baseline", "trial-baseline-smoke-E1-r1-1700000000"):
                sibling = root / name
                sibling.mkdir()
                (sibling / "seed-origin.json").write_text("{}\n")
            catalog = root / "catalog.json"
            catalog.write_text('{"fixture_seed":"A"}\n')
            seed.matrix_identity(matrix, catalog)

    def test_unbound_history_cannot_be_relabelled_as_seed_or_fresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            matrix = root / "old-id"
            matrix.mkdir()
            (matrix / "plan.tsv").write_text("E1\tsmoke\t1\n")
            source = root / "old-id-smoke-E1-r1-1700000000"
            source.mkdir()
            catalog = root / "catalog.json"
            catalog.write_text('{"fixture_seed":"A"}\n')
            with self.assertRaisesRegex(ValueError, "seed_matrix_identity_missing"):
                seed.matrix_identity(matrix, catalog)
            seed.matrix_identity(matrix, None)
            (matrix / "seed-identity.json").unlink()
            (source / "seed-origin.json").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "seed_matrix_identity_missing"):
                seed.matrix_identity(matrix, None)

    def test_resume_binds_fresh_or_seed_identity_before_reusing_success(self):
        for previous, current in ((None, "A"), ("A", "B"), ("A", None)):
            with self.subTest(previous=previous, current=current), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                runs = root / "runs"
                runs.mkdir()
                plan = root / "plan.tsv"
                plan.write_text("E1\tsmoke\t1\n")
                catalog = root / "catalog.json"
                launches = root / "launches"
                driver = root / "fake-driver"
                driver.write_text(f"#!{sys.executable}\nimport os,runpy,sys\nfrom pathlib import Path\n"
                                  f"suite=runpy.run_path({str(HERE / 'run.py')!r})\n"
                                  f"with open({str(launches)!r},'a') as log: log.write('fake launch\\n')\n"
                                  "d=Path(os.environ['QEMU_LOG_DIR'])/sys.argv[3]\n"
                                  "suite['fixture'](d);suite['M'].finalize(d,sys.argv[2],0)\n")
                driver.chmod(0o700)
                command = [str(V2 / "fs-compare-matrix.sh"), "--matrix-id", "same-id",
                           "--runs-dir", str(runs), "-j", "1", str(plan)]
                env = {key: value for key, value in os.environ.items()
                       if not key.startswith("FSCMP_SEED_")}
                env["FS_COMPARE_V2_DRIVER"] = str(driver)

                def run(profile):
                    options = []
                    if profile is not None:
                        catalog.write_text('{"fixture_seed":"' + profile + '"}\n')
                        options = ["--seed-catalog", str(catalog), "--seed-credentials", str(root / "private")]
                    return subprocess.run(command + options, env=env, capture_output=True, text=True, timeout=15)

                first = run(previous)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                summary = runs / "same-id/matrix-summary.csv"
                before = summary.read_bytes()
                count = launches.read_bytes()
                same = run(previous)
                self.assertEqual(same.returncode, 0, same.stdout + same.stderr)
                self.assertEqual(launches.read_bytes(), count)
                changed = run(current)
                self.assertNotEqual(changed.returncode, 0,
                                    "changed seed reused previous success:\n" + changed.stdout + changed.stderr)
                self.assertIn("seed_matrix_identity", changed.stdout + changed.stderr)
                self.assertEqual(summary.read_bytes(), before)
                self.assertEqual(launches.read_bytes(), count)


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
