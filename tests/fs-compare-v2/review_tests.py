"""PR338 regression checks using only host fixtures and fake drivers."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import seed


HERE = Path(__file__).resolve().parent
V2 = seed.HERE


class ReviewMatrix(unittest.TestCase):
    def test_unbound_history_cannot_be_relabelled_as_seed_or_fresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            matrix = root / "old-id"
            matrix.mkdir()
            (matrix / "plan.tsv").write_text("E1\tsmoke\t1\n")
            catalog = root / "catalog.json"
            catalog.write_text('{"fixture_seed":"A"}\n')
            with self.assertRaisesRegex(ValueError, "seed_matrix_identity_missing"):
                seed.matrix_identity(matrix, catalog)
            seed.matrix_identity(matrix, None)
            (matrix / "seed-identity.json").unlink()
            source = root / "old-id-smoke-E1-r1-old"
            source.mkdir()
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
