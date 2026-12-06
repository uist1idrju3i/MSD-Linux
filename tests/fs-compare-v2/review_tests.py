"""PR338 regression checks using only host fixtures and fake drivers."""

import hashlib
import csv
import json
import os
from pathlib import Path
import signal
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import seed
import attempt_identity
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
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.runs = self.root / "runs"
        self.runs.mkdir()
        self.plan = self.root / "plan.tsv"
        self.plan.write_text("E1\tsmoke\t1\n")
        self.catalog = self.root / "catalog.json"
        self.launches = self.root / "launches"
        self.driver = self.root / "fake-driver"
        self.driver.write_text(f"#!{sys.executable}\nimport os,runpy,sys,json,shutil\nfrom pathlib import Path\n"
                               f"suite=runpy.run_path({str(HERE / 'run.py')!r})\n"
                               f"with open({str(self.launches)!r},'a') as log: log.write('fake launch\\n')\n"
                               "d=Path(os.environ['QEMU_LOG_DIR'])/sys.argv[3];d.mkdir()\n"
                               "if os.environ.get('FSCMP_SEED_CATALOG'):\n"
                               "    c=json.load(open(os.environ['FSCMP_SEED_CATALOG']))\n"
                               "    shutil.copyfile(Path(c['profiles']['full']['directory'])/'manifest.json',d/'seed-manifest.json')\n"
                               "suite['fixture'](d);suite['M'].finalize(d,sys.argv[2],0)\n")
        self.driver.chmod(0o700)
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("FSCMP_", "FS_COMPARE_", "QEMU_"))}
        self.env["FS_COMPARE_V2_DRIVER"] = str(self.driver)
        self.suite = runpy.run_path(str(HERE / "run.py"))

    def tearDown(self):
        self.temporary.cleanup()

    def catalog_for(self, label):
        profiles = {}
        for profile in seed.PROFILES:
            directory = self.root / (label + "-" + profile)
            directory.mkdir(exist_ok=True)
            manifest = directory / "manifest.json"
            manifest.write_text(json.dumps(dict(profile=profile, fixture=label)))
            profiles[profile] = dict(directory=str(directory), manifest_sha256=seed.digest(manifest))
        self.catalog.write_text(json.dumps(dict(schema=seed.SCHEMA, profiles=profiles)))
        return profiles

    def run_matrix(self, profile=None, matrix_id="trial"):
        options = []
        if profile is not None:
            self.catalog_for(profile)
            options = ["--seed-catalog", str(self.catalog), "--seed-credentials", str(self.root / "private")]
        return subprocess.run([str(V2 / "fs-compare-matrix.sh"), "--matrix-id", matrix_id,
                               "--runs-dir", str(self.runs), "-j", "1", str(self.plan)] + options,
                              env=self.env, capture_output=True, text=True, timeout=15)

    def test_seed_and_fresh_switches_cannot_reuse_success(self):
        first = self.run_matrix()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        count = self.launches.read_bytes()
        same = self.run_matrix()
        self.assertEqual(same.returncode, 0, same.stdout + same.stderr)
        self.assertEqual(self.launches.read_bytes(), count)
        changed = self.run_matrix("A")
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn("identity", changed.stdout + changed.stderr)
        self.assertEqual(self.launches.read_bytes(), count)

    def test_seed_switch_cannot_reuse_success(self):
        first = self.run_matrix("A")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        same = self.run_matrix("A")
        self.assertEqual(same.returncode, 0, same.stdout + same.stderr)
        count = self.launches.read_bytes()
        for label in ("B", None):
            with self.subTest(label=label):
                changed = self.run_matrix(label)
                self.assertNotEqual(changed.returncode, 0)
                self.assertIn("identity", changed.stdout + changed.stderr)
                self.assertEqual(self.launches.read_bytes(), count)

    def test_trial_baseline_is_not_history_of_trial(self):
        (self.runs / "trial-baseline").mkdir()
        (self.runs / "trial-baseline-smoke-E1-r1-1700000000").mkdir()
        result = self.run_matrix("A")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launches.read_text().count("fake launch"), 1)

    def test_matching_identity_is_reusable_without_a_matching_directory_prefix(self):
        source = self.runs / "independent-result"
        context = attempt_identity.make("trial", seed.digest(self.plan))
        self.suite["fixture"](source, identity=attempt_identity.expected(context))
        self.suite["M"].finalize(source, "smoke", 0)
        self.suite["M"].write_json(source / "matrix-child.json", dict(status=0))
        result = self.run_matrix()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.launches.exists())

    def test_repetitions_are_recorded_in_summaries(self):
        self.plan.write_text("E1\tsmoke\t1\nE1\tsmoke\t2\n")
        result = self.run_matrix()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        count = self.launches.read_bytes()
        self.assertEqual(count.count(b"fake launch"), 2)
        with (self.runs / "trial/matrix-summary.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual({row["plan_repetition"] for row in rows}, {"1", "2"})
        self.assertTrue(all(row["plan_repetition"] == row["repetition"] for row in rows))
        resumed = self.run_matrix()
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertEqual(self.launches.read_bytes(), count)

    def test_resume_builds_one_index_instead_of_spawning_python_per_plan_result_pair(self):
        self.plan.write_text("E1\tsmoke\t1\nE1\tsmoke\t2\nE1\tsmoke\t3\n")
        first = self.run_matrix()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        launches = self.launches.read_bytes()
        commands = self.root / "python-calls"
        binary = self.root / "bin"
        binary.mkdir()
        wrapper = binary / "python3"
        wrapper.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >>"{commands}"\nexec "{sys.executable}" "$@"\n')
        wrapper.chmod(0o755)
        self.env["PATH"] = str(binary) + os.pathsep + self.env["PATH"]
        resumed = self.run_matrix()
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertEqual(self.launches.read_bytes(), launches)
        calls = commands.read_text().splitlines()
        self.assertLessEqual(len(calls), 4, calls)
        self.assertEqual(sum("attempt_identity.py index " in call for call in calls), 1)

    def test_symlink_plan_uses_the_same_resolved_input_in_preflight_and_binding(self):
        target = self.root / "real-plan.tsv"
        self.plan.rename(target)
        self.plan.symlink_to(target.name)
        self.assertEqual(preflight.read_plan(self.plan), [("E1", "smoke", "1")])
        result = self.run_matrix()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        context = json.loads((self.runs / "trial/attempt-context.json").read_text())
        self.assertEqual(context["plan_sha256"], preflight.plan_digest(self.plan))
        self.assertEqual(context["plan_sha256"], preflight.plan_digest(target))

    def test_commented_plan_identity_matches_saved_normalized_bytes(self):
        self.plan.write_bytes(b"# input comment\r\n\r\nE1\tsmoke\t1")
        result = self.run_matrix()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        saved = (self.runs / "trial/plan.tsv").read_bytes()
        self.assertEqual(saved, preflight.plan_bytes(preflight.read_plan(self.plan)))
        expected = hashlib.sha256(saved).hexdigest()
        context = json.loads((self.runs / "trial/attempt-context.json").read_text())
        self.assertEqual(context["plan_sha256"], expected)
        self.assertEqual(preflight.plan_digest(self.plan), expected)
        count = self.launches.read_bytes()
        self.plan.write_text("# changed comment\nE1\tsmoke\t1\n\n")
        resumed = self.run_matrix()
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertEqual(self.launches.read_bytes(), count)

    def test_empty_and_malformed_plans_cannot_be_bound(self):
        for number, text in enumerate(("", "# comment only\n", "not a TSV plan\n")):
            with self.subTest(text=text):
                self.plan.write_text(text)
                directory = self.runs / f"invalid-{number}"
                directory.mkdir()
                with self.assertRaises(ValueError):
                    attempt_identity.bind(directory, self.plan, None)
                self.assertFalse((directory / "attempt-context.json").exists())

    def standalone(self, legacy=False):
        source = self.runs / "trial-smoke-E1-r1-standalone"
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.suite["fixture"](source)
        if legacy:
            path = source / "summary.pending.csv"
            with path.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            for row in rows:
                for key in attempt_identity.FIELDS:
                    row.pop(key)
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
        self.suite["M"].finalize(source, "smoke", 0)
        self.suite["M"].write_json(source / "matrix-child.json", dict(status=0))

    def test_prefix_matching_standalone_success_is_not_matrix_completion(self):
        self.standalone()
        result = self.run_matrix("A")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launches.read_text().count("fake launch"), 1)

    def test_other_matrix_with_matching_prefix_and_nonnumeric_suffix_is_not_completion(self):
        first = self.run_matrix(matrix_id="trial-smoke-E1-r1-standalone")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        count = self.launches.read_bytes()
        result = self.run_matrix("A")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(self.launches.read_bytes(), count, "another matrix success skipped all requested trials")

    def test_legacy_summary_is_not_matrix_completion(self):
        self.standalone(legacy=True)
        result = self.run_matrix()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launches.read_text().count("fake launch"), 1)

    def test_context_is_written_only_after_catalog_matches_preflight(self):
        matrix = self.runs / "trial"
        matrix.mkdir()
        approved = self.root / "environment.json"
        profiles = self.catalog_for("A")
        seed.write(approved, dict(seed=dict(catalog_sha256=seed.digest(self.catalog), profiles=profiles)))
        attempt_identity.bind(matrix, self.plan, self.catalog, approved)
        path = matrix / "attempt-context.json"
        original = path.read_bytes()
        self.catalog_for("B")
        with self.assertRaisesRegex(ValueError, "changed_after_preflight"):
            attempt_identity.bind(matrix, self.plan, self.catalog, approved)
        self.assertEqual(path.read_bytes(), original)
        context = seed.load(path)
        row = attempt_identity.expected(context)
        self.assertTrue(attempt_identity.matches(row, context))
        for key in attempt_identity.FIELDS:
            with self.subTest(key=key):
                self.assertFalse(attempt_identity.matches({**row, key: "different"}, context))
                self.assertFalse(attempt_identity.matches({k: v for k, v in row.items() if k != key}, context))

    def test_empty_invalid_catalogs_do_not_publish_context(self):
        matrix = self.runs / "trial"
        matrix.mkdir()
        for payload in ("", "{", "{}", '{"profiles":{}}'):
            self.catalog.write_text(payload)
            with self.subTest(payload=payload), self.assertRaises((ValueError, KeyError)):
                attempt_identity.bind(matrix, self.plan, self.catalog)
            self.assertFalse((matrix / "attempt-context.json").exists())

    def test_rejected_preflight_catalog_can_be_corrected_with_same_matrix_id(self):
        tools = self.root / "tools"
        tools.mkdir()
        script = tools / "fs-compare-matrix.sh"
        script.write_bytes((V2 / script.name).read_bytes())
        (tools / "preflight.py").write_text(
            "import os,sys\nfrom pathlib import Path\n"
            "if sys.argv[1] == 'gate':\n"
            "    state=Path(os.environ['FSCMP_SEED_CATALOG']).read_text().strip()\n"
            "    print('fake preflight reached: '+state)\n"
            "    sys.exit(41 if state == 'bad' else 42)\n")
        command = ["bash", str(script), "--matrix-id", "trial", "--runs-dir", str(self.runs),
                   "--seed-catalog", str(self.catalog), "--seed-credentials", str(self.root / "private"), str(self.plan)]
        env = {k: v for k, v in self.env.items() if k != "FS_COMPARE_V2_DRIVER"}
        for state, code in (("bad", 41), ("good", 42)):
            self.catalog.write_text(state)
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            self.assertIn("fake preflight reached: " + state, result.stdout)
            self.assertFalse((self.runs / "trial/attempt-context.json").exists())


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
