#!/usr/bin/env python3
"""Host checks for bounded matrix orchestration, without a VM."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("matrix", ROOT / "board/cardputerzero/tools/bench/rauc-streaming-matrix.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
RECORD_SPEC = importlib.util.spec_from_file_location("matrix_record", ROOT / "board/cardputerzero/tools/bench/rauc-matrix-record.py")
R = importlib.util.module_from_spec(RECORD_SPEC)
RECORD_SPEC.loader.exec_module(R)


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(M.shutil, "disk_usage", return_value=SimpleNamespace(free=20 * 1024 ** 3)).start()
        patch.object(M.M, "bounded_call", side_effect=lambda _deadline, function, *args: function(*args)).start()

    def test_plan_counts(self):
        self.assertEqual(len(M.PLAN), 31)
        for variant in M.M.NORMAL:
            self.assertEqual(sum(v == variant for v, _ in M.PLAN), 5)
        for variant in M.M.FAULTS:
            self.assertEqual(sum(v == variant for v, _ in M.PLAN), 1)

    def test_empty_and_insufficient_budget_do_not_boot(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            with patch.object(M.M, "require_seed_capture"), patch.object(M.M, "run") as run:
                with self.assertRaisesRegex(ValueError, "empty"):
                    M.execute(root, root, root, root / "empty", 100, 50, plan=[], clock=lambda: 0)
                self.assertEqual(M.execute(root, root, root, root / "short", 100, 50,
                                 plan=[("full", 1)], clock=lambda: 0), [])
                run.assert_not_called()

    def test_failure_is_preserved_and_next_trial_runs(self):
        def fake_run(_build, _fixtures, _seed, output, variant, _timeout):
            output.mkdir()
            if variant == "full":
                (output / "result.json").write_text(json.dumps(dict(variant=variant, status="failed", error="fixture")))
                raise ValueError("fixture")
            return dict(variant=variant, status="passed", **{key: 1 for key in (
                "uptime_seconds", "http_body_bytes", "rx_bytes", "peak_used_bytes",
                "p3_write_bytes", "p6_write_bytes", "p7_write_bytes")})

        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            with patch.object(M.M, "require_seed_capture"), patch.object(M.M, "run", side_effect=fake_run):
                rows = M.execute(root, root, root, root / "runs", 36000, 1800,
                                 plan=[("full", 1), ("aa", 1)], clock=lambda: 0)
            self.assertEqual([row["status"] for row in rows], ["failed", "passed"])
            self.assertEqual(json.loads((root / "runs/completion.json").read_text())["completed"], 2)

    def test_interrupt_is_not_a_trial_failure_and_stops_the_matrix(self):
        for converted in (False, True):
            def interrupted(_build, _fixtures, _seed, output, _variant, _timeout):
                output.mkdir()
                if converted:
                    (output / "serial.process.json").write_text(json.dumps(dict(interrupted=2)))
                    raise ValueError("QEMU supervision failed: 1")
                raise KeyboardInterrupt()

            with self.subTest(converted=converted), tempfile.TemporaryDirectory(dir=ROOT) as directory:
                root = Path(directory)
                with patch.object(M.M, "require_seed_capture"), patch.object(M.M, "run", side_effect=interrupted) as run:
                    rows = M.execute(root, root, root, root / "runs", 36000, 1800,
                                     plan=[("full", 1), ("aa", 1)], clock=lambda: 0)
                self.assertEqual(run.call_count, 1)
                self.assertEqual(rows[0]["status"], "interrupted")
                self.assertEqual(json.loads((root / "runs/completion.json").read_text())["stopped"], "interrupted")
                self.assertEqual(M.exit_status(rows, 2), 1)

    def test_disk_guard_and_incomplete_exit_status(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            with patch.object(M.M, "require_seed_capture"), patch.object(M.M, "run") as run, \
                    patch.object(M.shutil, "disk_usage", return_value=SimpleNamespace(free=0)):
                rows = M.execute(root, root, root, root / "runs", 36000, 1800,
                                 plan=[("full", 1)], clock=lambda: 0)
                run.assert_not_called()
            self.assertEqual(M.exit_status(rows, 1), 1)
            self.assertGreater(json.loads((root / "runs/completion.json").read_text())["stopped_epoch"], 0)
            self.assertEqual(M.exit_status([dict(status="passed")], 1), 0)
            self.assertEqual(M.exit_status([dict(status="passed")], 1, "interrupted"), 1)
            self.assertEqual(M.exit_status([dict(status="failed")], 1), 0)

    def test_main_returns_nonzero_when_estimate_guard_stops_all_trials(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            output = Path(directory) / "output"
            with patch("sys.argv", ["matrix", "--build", str(ROOT), "--build-source", "test",
                       "--output-dir", str(output), "--budget-seconds", "100"]), \
                    patch.object(M.M, "prepare"), patch.object(M.M, "seed"), patch.object(M.M, "indexes"), \
                    patch.object(M.M, "require_seed_capture"), patch.object(M.M, "run") as run:
                self.assertEqual(M.main(), 1)
                run.assert_not_called()

    def test_preparation_and_indexes_receive_the_same_deadline(self):
        for stage in ("prepare", "indexes"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory(dir=ROOT) as directory:
                output = Path(directory) / "output"
                calls = []

                def bounded(deadline, function, *_args):
                    calls.append((deadline, function))
                    if function is getattr(M.M, stage):
                        raise TimeoutError("host-only stage timeout")

                with patch("sys.argv", ["matrix", "--build", str(ROOT), "--build-source", "test",
                           "--output-dir", str(output)]), patch.object(M.M, "bounded_call", side_effect=bounded), \
                        patch.object(M.M, "seed"), patch.object(M, "execute") as execute:
                    self.assertEqual(M.main(), 124)
                    execute.assert_not_called()
                self.assertEqual(len({deadline for deadline, _function in calls}), 1)
                self.assertEqual(json.loads((output / "termination.json").read_text())["status"], "timeout")

    def test_seed_boot_timeout_records_reason_time_and_nonzero_exit(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            output = Path(directory) / "output"
            with patch("sys.argv", ["matrix", "--build", str(ROOT), "--build-source", "test",
                       "--output-dir", str(output)]), patch.object(M.M, "prepare"), \
                    patch.object(M.M.BACKEND, "prepare_disk", return_value=None), \
                    patch.object(M.M, "boot", side_effect=M.M.MeasurementTimeout("seed boot deadline")), \
                    patch.object(M, "execute") as execute:
                self.assertEqual(M.main(), 124)
                execute.assert_not_called()
            termination = json.loads((output / "termination.json").read_text())
            self.assertEqual(termination["status"], "timeout")
            self.assertEqual(termination["error"], "seed boot deadline")
            self.assertGreater(termination["stopped_epoch"], 0)

    def test_seed_shutdown_failure_is_not_reported_as_measurement_timeout(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            output = Path(directory) / "output"
            with patch("sys.argv", ["matrix", "--build", str(ROOT), "--build-source", "test",
                       "--output-dir", str(output)]), patch.object(M.M, "prepare"), \
                    patch.object(M.M.BACKEND, "prepare_disk", return_value=None), \
                    patch.object(M.M, "boot", side_effect=M.M.QemuShutdownError("QMP exit grace expired")):
                self.assertEqual(M.main(), 1)
            termination = json.loads((output / "termination.json").read_text())
            self.assertEqual(termination["status"], "qemu-shutdown-failed")
            self.assertIn("grace", termination["error"])
            self.assertGreater(termination["stopped_epoch"], 0)

    def test_preparation_sigterm_records_interruption_and_nonzero_exit(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            output = Path(directory) / "output"
            with patch("sys.argv", ["matrix", "--build", str(ROOT), "--build-source", "test",
                       "--output-dir", str(output)]), \
                    patch.object(M.M, "prepare", side_effect=KeyboardInterrupt("received SIGTERM")):
                self.assertEqual(M.main(), 130)
            termination = json.loads((output / "termination.json").read_text())
            self.assertEqual(termination["status"], "interrupted")
            self.assertIn("SIGTERM", termination["error"])
            self.assertGreater(termination["stopped_epoch"], 0)


class RecordTests(unittest.TestCase):
    def test_preparation_termination_and_capacity_stop_are_public(self):
        for status in ("interrupted", "timeout", "capacity"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as temporary:
                source = Path(temporary)
                stop = dict(status=status, error="host-only stop", stopped_epoch=1234.5)
                if status == "capacity":
                    (source / "matrix").mkdir()
                    path = source / "matrix/completion.json"
                    stop = dict(stopped="less than 10 GiB free", stopped_epoch=1234.5)
                else:
                    path = source / "termination.json"
                path.write_text(json.dumps(stop))
                R.export(source, source / "public")
                public = json.loads((source / "public/metadata.json").read_text())
                self.assertEqual(public["completion" if status == "capacity" else "termination"], stop)

    def test_export_values_hashes_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "source", root / "public"
            rows = [dict(run_id="full-1", variant="full", status="passed", wall_seconds=2, **{key: 1 for key in (
                "uptime_seconds", "http_body_bytes", "rx_bytes", "peak_used_bytes",
                "p3_write_bytes", "p6_write_bytes", "p7_write_bytes")})]
            for name, value in {"matrix/rows.json": rows, "session.json": {}, "preparation.json": {},
                                "matrix/completion.json": {}, "fixtures/fixtures.json": {},
                                "fixtures/indexes.json": {}, "seed/seed.json": {},
                                "matrix/429-1/http.json": []}.items():
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value))
            (source / "seed/seed.txt").write_text("control\n")
            trial = source / "matrix/full-1"
            trial.mkdir()
            (trial / "update.txt").write_text("MSD_UPDATE_RC=0\n")
            R.export(source, output)
            self.assertEqual(json.loads((output / "rows.json").read_text()), rows)
            self.assertIn("wall_seconds,2,s,1", (output / "results.csv").read_text())
            self.assertNotIn(b"\r", (output / "results.csv").read_bytes())
            self.assertTrue(all(line == line.rstrip() for line in (output / "results.csv").read_text().splitlines()))
            self.assertEqual(len(json.loads((output / "metadata.json").read_text())["missing_run_ids"]), 30)
            self.assertIn("matrix/full-1/update.txt", json.loads((output / "logs.json").read_text()))
            with self.assertRaises(FileExistsError):
                R.export(source, output)

    def test_duplicate_rows_are_rejected_before_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "matrix").mkdir()
            for rows in ([dict(run_id="full-1")] * 2,):
                (root / "matrix/rows.json").write_text(json.dumps(rows))
                with self.assertRaises(ValueError):
                    R.export(root, root / "public")
                self.assertFalse((root / "public").exists())

    def test_empty_partial_record_without_429_is_exported_as_unstarted(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            output = source / "public"
            R.export(source, output)
            self.assertEqual(len(json.loads((output / "metadata.json").read_text())["missing_run_ids"]), 31)
            self.assertIn("429-1,429,1,completed,0,flag,0,unstarted", (output / "results.csv").read_text())
            self.assertEqual(len((output / "429-timing.csv").read_text().splitlines()), 1)

    def test_failed_export_leaves_no_partial_output_and_can_be_retried(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            output = source / "public"
            with patch.object(R.M, "record", side_effect=OSError("host-only export failure")):
                with self.assertRaisesRegex(OSError, "export failure"):
                    R.export(source, output)
            self.assertFalse(output.exists())
            self.assertEqual(list(source.iterdir()), [])
            R.export(source, output)
            self.assertTrue((output / "metadata.json").exists())

    def test_non_finite_raw_values_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-finite"):
            R.finite([dict(metric=float("inf"))])


if __name__ == "__main__":
    unittest.main()
