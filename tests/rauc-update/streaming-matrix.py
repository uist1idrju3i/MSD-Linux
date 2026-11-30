#!/usr/bin/env python3
"""Host checks for bounded matrix orchestration, without a VM."""

import importlib.util
import json
from pathlib import Path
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


class RecordTests(unittest.TestCase):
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

    def test_empty_or_duplicate_rows_are_rejected_before_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "matrix").mkdir()
            for rows in ([], [dict(run_id="full-1")] * 2):
                (root / "matrix/rows.json").write_text(json.dumps(rows))
                with self.assertRaises(ValueError):
                    R.export(root, root / "public")
                self.assertFalse((root / "public").exists())

    def test_non_finite_raw_values_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-finite"):
            R.finite([dict(metric=float("inf"))])


if __name__ == "__main__":
    unittest.main()
