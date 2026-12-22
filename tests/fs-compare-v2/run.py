#!/usr/bin/env python3
"""Host tests for the v2 judge, supervisor and matrix; no QEMU or network."""

import csv
import errno
import fcntl
import gzip
import io
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import tarfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
V2 = ROOT / "board/cardputerzero/tools/bench/fs-compare-v2"
sys.path.insert(0, str(V2))
SPEC = importlib.util.spec_from_file_location("supervisor", V2 / "supervisor.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
PREFLIGHT_SPEC = importlib.util.spec_from_file_location("preflight", V2 / "preflight.py")
P = importlib.util.module_from_spec(PREFLIGHT_SPEC)
PREFLIGHT_SPEC.loader.exec_module(P)
S = P.storage
import attempt_identity as AI
T7_BTRFS_OK = "msd.fscmp: T7_STEP command=btrfs found 147456 bytes used, no error found"
T6_SCRUB_OK = """msd.fscmp: mounted config=B2 base_config=B2 variant_id=none test=T6
msd.fscmp: expected_errors_begin kind=T6_corruption
msd.fscmp: T6_SCRUB Error summary:    csum=1
msd.fscmp: T6_SCRUB_RESULT corrected=1 uncorrectable=0
msd.fscmp: T6_SCRUB_METRICS corrected=1 uncorrectable=0 repaired=yes
msd.fscmp: expected_errors_end kind=T6_corruption
msd.fscmp: finished
"""


def phase_result(test="smoke", phase="run", **overrides):
    result = dict(schema=M.SCHEMA, phase=phase, test=test, reaped=True,
                  returncode=0, mode="normal", qmp_quit=True, fallback=[],
                  cut_intent=False, cut_sent=False, marker=True, error=None)
    result.update(overrides)
    return result


def fixture(directory, test="smoke", text=None, identity=None, **overrides):
    directory.mkdir(exist_ok=True)
    (directory / "host.log").write_text("")
    phases = ["run", "verify"] if test in M.CUT_MARKERS else ["run"]
    for phase in phases:
        content = text if text is not None else M.MARKERS[phase] + "\n"
        if phase == "run" and test in M.CUT_MARKERS:
            content = M.CUT_MARKERS[test] + "\n"
        path = directory / f"qemu-{phase}.log"
        path.write_text(content)
        result = phase_result(test, phase)
        if phase == "run" and test in M.CUT_MARKERS:
            result.update(mode="cut", returncode=-9, qmp_quit=False,
                          cut_intent=True, cut_sent=True, marker=False)
            M.write_json(directory / "cut-intent.json", dict(test=test, phase=phase,
                         marker=M.CUT_MARKERS[test], schema=M.SCHEMA))
        result.update(overrides)
        result["log_sha256"] = M.hashlib.sha256(path.read_bytes()).hexdigest()
        M.write_json(directory / f"phase-{phase}.json", result)
    header = next(line.split("=", 1)[1].strip("'") for line in
                  (V2 / "fs-compare-matrix.sh").read_text().splitlines()
                  if line.startswith("SUMMARY_HEADER="))
    values = {key: "" for key in header.split(",")}
    values.update(run_id=directory.name, config="E1", test=test, status="ok", wall_seconds="1")
    values.update(identity if identity is not None else AI.actual(directory))
    with (directory / "summary.pending.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=values, lineterminator="\n")
        writer.writeheader()
        writer.writerow(values)


class Judge(unittest.TestCase):
    def test_pinctrl_debugfs_diagnostics_are_exact_and_boot_only(self):
        rules = M.load_json(V2 / "boot-diagnostics.json")
        header = (f"run-qemu: version={rules['qemu']}\n{rules['machine']}\n"
                  f"[ 0.000000] Linux version {rules['kernel']} fixture\n"
                  "[ 0.000000] Machine model: Raspberry Pi 3 Model B\n")
        root = "[ 0.838941] pinctrl core: failed to create debugfs directory\n"
        gpio = "[ 3.113521] pinctrl core: failed to create debugfs directory for 3f200000.gpio\n"
        profile = f"msd.fscmp: SMOKE_PROFILE sha256={'a' * 64}\n"
        regdb = ("[ 46.339213] faux_driver regulatory: Direct firmware load for regulatory.db "
                 "failed with error -2\n"
                 "[ 46.382087] cfg80211: failed to load regulatory.db\n")
        for boot, later, expected in (
                (root + gpio, "", ["pinctrl-debugfs-root", "pinctrl-debugfs-gpio"]),
                (gpio.replace("3f200000", "3f200001"), "", [None]),
                (gpio.replace(".gpio", "Xgpio"), "", [None]),
                (root + gpio, root + gpio, ["pinctrl-debugfs-root", "pinctrl-debugfs-gpio", None, None]),
                (regdb, "", [None, None])):
            with self.subTest(boot=boot, later=later), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                fixture(directory, text=header + boot + profile + later + "msd.fscmp: finished\n")
                result = M.finalize(directory, "smoke", 0)
                self.assertEqual(result["fatal_errors"], expected.count(None))
                self.assertEqual(result["status"], "fail:final_judge" if None in expected else "ok")
                records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
                self.assertEqual([r.get("known_boot") for r in records], expected)
                self.assertEqual([r["expected"] for r in records], [key is not None for key in expected])

    def test_legacy_grow_marker_is_retained_in_attempt_09_evidence(self):
        payload = gzip.decompress(
            (ROOT / "tests/fs-compare-v2/fixtures/attempt-09-e1-run.log.gz").read_bytes())
        self.assertIn(M.GROW_COMPLETE_MARKERS[0], payload.decode().splitlines())

    def test_attempt_09_e1_log_passes_final_judge(self):
        payload = gzip.decompress((ROOT / "tests/fs-compare-v2/fixtures/attempt-09-e1-run.log.gz").read_bytes())
        self.assertEqual(M.hashlib.sha256(payload).hexdigest(),
                         "9d9f48d3ee4204a87f629c0fd324aee43d98a53ad404d3d7b76a5a1a112e3b09")
        text = payload.decode()
        self.assertIn("msd-data: setup synchronized", text.splitlines())
        self.assertIn("T1_NEGATIVE_CONTROL loss_detected=yes", text)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory, "T1-negative-final", text=text)
            load = M.load_json
            rules = load(V2 / "boot-diagnostics.json")
            rules.update(qemu="QEMU emulator version 11.1.3", kernel="6.18.64-v8")
            with mock.patch.object(M, "load_json", side_effect=lambda path:
                                   rules if Path(path).name == "boot-diagnostics.json" else load(path)):
                result = M.finalize(directory, "T1-negative-final", 0)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["fatal_errors"], 0)

    def grow_log(self, marker):
        rules = M.load_json(V2 / "boot-diagnostics.json")
        return (f"run-qemu: version={rules['qemu']}\n{rules['machine']}\n"
                f"[ 0.000000] Linux version {rules['kernel']} fixture\n"
                "[ 0.000000] Machine model: Raspberry Pi 3 Model B\n"
                "msd-data-grow: extending partition 4 to the end of /dev/mmcblk0\n"
                "Re-reading the partition table failed.: Device or resource busy\n"
                "msd-data-grow: extending partition 7 to the end of /dev/mmcblk0\n"
                "Re-reading the partition table failed.: Device or resource busy\n"
                f"{marker}\nmsd.fscmp: SMOKE_PROFILE sha256={'a' * 64}\n"
                "msd.fscmp: finished\n")

    def test_grow_current_and_legacy_markers_pass_final_judge(self):
        for marker in ("msd-data: setup synchronized",
                       "msd-data: setup synchronized / 初期設定の同期が完了しました。"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                fixture(directory, "T1-negative-final", text=self.grow_log(marker))
                result = M.finalize(directory, "T1-negative-final", 0)
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["fatal_errors"], 0)
                records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
                self.assertEqual(len(records), 2)
                self.assertTrue(all(row["expected"] and row["known_boot"] == "grow-reread-busy"
                                    for row in records))

    def test_grow_failure_before_completion_remains_fatal(self):
        for marker in ("msd-data: setup synchronized",
                       "msd-data: setup synchronized / 初期設定の同期が完了しました。"):
            for error in ("resize2fs: Input/output error while trying to resize /dev/mmcblk0p7",
                          "msd-data-grow failed; keeping /data mounted."):
                with self.subTest(marker=marker, error=error), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary) / "run"
                    text = self.grow_log(marker).replace(marker, error + "\n" + marker)
                    fixture(directory, "T1-negative-final", text=text)
                    result = M.finalize(directory, "T1-negative-final", 0)
                    self.assertEqual(result["status"], "fail:final_judge")
                    self.assertEqual(result["fatal_errors"], 1)
                    records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
                    self.assertEqual([row["text"] for row in records if not row["expected"]], [error])
                    self.assertEqual(sum(row["expected"] for row in records), 2)

    def test_grow_marker_does_not_hide_failures(self):
        marker = "msd-data: setup synchronized"
        for mutation in ("missing-completion", "prefix", "suffix", "missing-grow", "wrong-partition",
                         "userspace-between", "grow-error", "missing-finished", "phase-nonzero",
                         "driver-nonzero", "changed-hash", "wrong-environment", "after-boot", "empty"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                text = self.grow_log(marker)
                if mutation == "missing-completion":
                    text = text.replace(marker, "")
                elif mutation == "prefix":
                    text = text.replace(marker, "prefix " + marker)
                elif mutation == "suffix":
                    text = text.replace(marker, marker + " unexpected")
                elif mutation == "missing-grow":
                    text = text.replace("msd-data-grow: extending partition ", "unrelated: extending partition ")
                elif mutation == "wrong-partition":
                    text = text.replace("partition 4", "partition 5").replace("partition 7", "partition 6")
                elif mutation == "userspace-between":
                    text = text.replace("Re-reading", "unrelated userspace operation\nRe-reading")
                elif mutation == "grow-error":
                    text += "msd-data-grow failed; keeping /data mounted.\n"
                elif mutation == "missing-finished":
                    text = text.replace("msd.fscmp: finished", "")
                elif mutation == "wrong-environment":
                    text = text.replace("Machine model: Raspberry Pi 3 Model B", "Machine model: unknown")
                elif mutation == "after-boot":
                    text = "msd.fscmp: environment_ok\n" + text
                elif mutation == "empty":
                    text = ""
                fixture(directory, "T1-negative-final", text=text,
                        returncode=1 if mutation == "phase-nonzero" else 0)
                if mutation == "changed-hash":
                    with (directory / "qemu-run.log").open("a") as stream:
                        stream.write("extra\n")
                result = M.finalize(directory, "T1-negative-final", int(mutation == "driver-nonzero"))
                self.assertEqual(result["status"], "fail:final_judge")

    def test_t6_repaired_csum_summary_passes_final_judge(self):
        for config in ("B2",):
            for count in ("1", "12"):
                with self.subTest(config=config, count=count), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary) / "run"
                    fixture(directory, "T6", text=T6_SCRUB_OK.replace("B2", config).replace("=1", "=" + count))
                    result = M.finalize(directory, "T6", 0)
                    self.assertEqual(result["status"], "ok")
                    self.assertEqual(result["fatal_errors"], 0)
                    records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
                    self.assertEqual(len(records), 1)
                    self.assertTrue(records[0]["expected"])

    def test_saved_attempt_11_t6_log_passes_final_judge(self):
        content = gzip.decompress((ROOT / "tests/fs-compare-v2/fixtures/attempt-11-b2-t6-run.log.gz").read_bytes())
        self.assertIn(b"msd.fscmp: T6_SCRUB Error summary:    csum=1", content)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory, "T6", text=content.decode())
            result = M.finalize(directory, "T6", 0)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["fatal_errors"], 0)

    def test_product_grow_does_not_inherit_legacy_reread_exception(self):
        for marker in ("msd-data-partition-grow: extending partition 7 to the end of /dev/mmcblk0",
                       "msd-data: /data btrfs noatime,nodev,nosuid,compress=zstd:3"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                text = self.grow_log("msd-data: setup synchronized")
                text = text.replace("msd-data-grow: extending partition 4", marker + "\nmsd-data-grow: extending partition 4")
                fixture(directory, "smoke", text=text)
                self.assertNotEqual(M.finalize(directory, "smoke", 0)["status"], "ok")
                text = text.replace("Re-reading the partition table failed.: Device or resource busy\n", "")
                directory = Path(temporary) / "normal"
                fixture(directory, "smoke", text=text)
                self.assertEqual(M.finalize(directory, "smoke", 0)["status"], "ok")

    def test_t6_repaired_summary_uses_base_config_for_variants(self):
        for config in ("P080", "P082", "P083"):
            with self.subTest(config=config), tempfile.TemporaryDirectory() as temporary:
                text = T6_SCRUB_OK.replace("config=B2 base_config=B2",
                                          f"config={config} base_config=B2")
                text = text.replace("variant_id=none", f"variant_id={config}")
                directory = Path(temporary) / "run"
                fixture(directory, "T6", text=text)
                self.assertEqual(M.finalize(directory, "T6", 0)["status"], "ok")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "qemu-run.log"
            path.write_text(T6_SCRUB_OK.replace("base_config=B2", "base_config=E1"))
            self.assertTrue(any(not row["expected"] for row in
                                M.aggregate_errors([("run", path)], "T6")))

    def test_t6_scrub_evidence_splits_joined_kernel_output(self):
        for marker in ("begin", "end"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as temporary:
                text = T6_SCRUB_OK.replace(
                    f"expected_errors_{marker} kind=T6_corruption\n",
                    f"expected_errors_{marker} kind=T6_corruption[ 1.000000] harmless kernel output\n")
                directory = Path(temporary) / "run"
                fixture(directory, "T6", text=text)
                self.assertEqual(M.finalize(directory, "T6", 0)["status"], "ok")
        text = T6_SCRUB_OK.replace("csum=1\n", "csum=1[ 1.000000] unrelated error\n")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "qemu-run.log"
            path.write_text(self.grow_log(M.GROW_COMPLETE_MARKERS[0]) + text)
            records = M.aggregate_errors([("run", path)], "T6")
            self.assertTrue(any(row["expected"] and "csum=1" in row["text"] for row in records))
            self.assertTrue(any(not row["expected"] and "unrelated error" in row["text"]
                                for row in records))

    def test_t6_normal_measurement_uses_same_split_for_evidence_and_classification(self):
        for kernel in ("harmless kernel output", "unrelated error", "Kernel panic - test"):
            with self.subTest(kernel=kernel), tempfile.TemporaryDirectory() as temporary:
                text = T6_SCRUB_OK.replace("csum=1\n", f"csum=1[ 1.000000] {kernel}\n")
                self.assertNotIn("SMOKE_PROFILE", text)
                directory = Path(temporary) / "run"
                fixture(directory, "T6", text=text)
                result = M.finalize(directory, "T6", 0)
                self.assertEqual(result["status"], "ok" if kernel == "harmless kernel output"
                                 else "fail:final_judge")
                records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
                summary = next(row for row in records if "csum=1" in row["text"])
                self.assertTrue(summary["expected"])
                self.assertEqual(summary["text"], "msd.fscmp: T6_SCRUB Error summary:    csum=1")
                self.assertEqual(result["fatal_errors"], int(kernel != "harmless kernel output"))

    def test_t6_repaired_csum_summary_is_fully_scoped(self):
        mutations = {
            "no-result": T6_SCRUB_OK.replace("msd.fscmp: T6_SCRUB_RESULT corrected=1 uncorrectable=0\n", ""),
            "no-metrics": T6_SCRUB_OK.replace("msd.fscmp: T6_SCRUB_METRICS corrected=1 uncorrectable=0 repaired=yes\n", ""),
            "uncorrectable": T6_SCRUB_OK.replace("uncorrectable=0", "uncorrectable=1"),
            "result-uncorrectable": T6_SCRUB_OK.replace("RESULT corrected=1 uncorrectable=0", "RESULT corrected=1 uncorrectable=1"),
            "metrics-uncorrectable": T6_SCRUB_OK.replace("METRICS corrected=1 uncorrectable=0", "METRICS corrected=1 uncorrectable=1"),
            "no-correction": T6_SCRUB_OK.replace("corrected=1", "corrected=0"),
            "mismatched-counts": T6_SCRUB_OK.replace("METRICS corrected=1", "METRICS corrected=2"),
            "not-repaired": T6_SCRUB_OK.replace("repaired=yes", "repaired=no"),
            "missing-context": T6_SCRUB_OK.replace("msd.fscmp: expected_errors_begin kind=T6_corruption\n", ""),
            "unclosed-context": T6_SCRUB_OK.replace("msd.fscmp: expected_errors_end kind=T6_corruption\n", ""),
            "other-context": T6_SCRUB_OK.replace("kind=T6_corruption", "kind=T1_replay"),
            "no-config": "\n".join(T6_SCRUB_OK.splitlines()[1:]) + "\n",
            "wrong-base": T6_SCRUB_OK.replace("base_config=B2", "base_config=E1"),
            "trailing-error": T6_SCRUB_OK.replace("csum=1", "csum=1 ERROR: bad tree"),
            "prefix": T6_SCRUB_OK.replace("msd.fscmp: T6_SCRUB Error", "prefix msd.fscmp: T6_SCRUB Error"),
            "duplicate-result": T6_SCRUB_OK.replace("msd.fscmp: T6_SCRUB_RESULT", "msd.fscmp: T6_SCRUB_RESULT corrected=1 uncorrectable=0\nmsd.fscmp: T6_SCRUB_RESULT"),
            "another-execution": T6_SCRUB_OK.replace("msd.fscmp: T6_SCRUB_RESULT",
                "msd.fscmp: expected_errors_end kind=T6_corruption\n"
                "msd.fscmp: expected_errors_begin kind=T6_corruption\nmsd.fscmp: T6_SCRUB_RESULT"),
        }
        for kind in ("read", "super", "verify", "malloc", "uncorrectable"):
            mutations[kind] = T6_SCRUB_OK.replace("csum=1", kind + "=1")
            mutations["mixed-" + kind] = T6_SCRUB_OK.replace("csum=1", "csum=1 " + kind + "=1")
        for config in ("B1", "E1", "F1", "B3", "B4", "X1"):
            mutations[config] = T6_SCRUB_OK.replace("B2", config)
        for name, text in mutations.items():
            with self.subTest(mutation=name), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "qemu-run.log"
                path.write_text(text)
                records = M.aggregate_errors([("run", path)], "T6")
                self.assertTrue(any(row["category"] == "diagnostic" and not row["expected"]
                                    for row in records))
        for test, phase, filename in (("T7", "run", "qemu-run.log"),
                                      ("T6", "verify", "qemu-verify.log"),
                                      ("T6", "host", "host.log"),
                                      ("T6", "run", "other.log")):
            with self.subTest(test=test, phase=phase), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / filename
                path.write_text(T6_SCRUB_OK)
                self.assertTrue(any(not row["expected"] for row in M.aggregate_errors([(phase, path)], test)))

    def test_t6_repaired_summary_does_not_hide_failed_execution(self):
        for mutation in ("guest-error", "missing-marker", "phase-nonzero", "driver-nonzero", "changed-hash", "empty-log"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                text = T6_SCRUB_OK
                if mutation == "guest-error":
                    text += "msd.fscmp: error=unrelated\n"
                elif mutation == "missing-marker":
                    text = text.replace("msd.fscmp: finished", "")
                elif mutation == "empty-log":
                    text = ""
                fixture(directory, "T6", text=text, returncode=int(mutation == "phase-nonzero"))
                if mutation == "changed-hash":
                    with (directory / "qemu-run.log").open("a") as stream:
                        stream.write("extra\n")
                self.assertEqual(M.finalize(directory, "T6", int(mutation == "driver-nonzero"))["status"],
                                 "fail:final_judge")

    def test_t6_scrub_evidence_cannot_cross_log_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first, second = directory / "qemu-run.log", directory / "host.log"
            first.write_text(T6_SCRUB_OK.replace("msd.fscmp: T6_SCRUB_RESULT corrected=1 uncorrectable=0\n", ""))
            second.write_text("msd.fscmp: T6_SCRUB_RESULT corrected=1 uncorrectable=0\n")
            self.assertTrue(any(not row["expected"] for row in
                                M.aggregate_errors([("run", first), ("host", second)], "T6")))

    def test_t6_guest_scrub_gate_matches_judge_scope(self):
        guest = (V2 / "fs-compare-guest").read_text()
        gate = '\tif [ "$FS_TYPE" = btrfs ] && [ "$BASE_CONFIG" = B2 ]; then\n'
        block = gate + guest.split(gate, 1)[1].split("\n\tfi", 1)[0] + "\n\tfi\n"
        stubs = """
mount() { :; }
mkdir() { :; }
umount() { :; }
btrfs() { printf 'corrected_errors 1\\nuncorrectable_errors 0\\n'; }
console() { printf '%s\\n' "$*"; }
fail() { exit 1; }
"""
        for base in ("B1", "B2", "E1"):
            with self.subTest(base=base), tempfile.TemporaryDirectory() as temporary:
                command = (stubs + f"\nFS_TYPE=btrfs\nBASE_CONFIG={base}\n"
                           + 'RUN_PATH="$1"\nMOUNTPOINT=/test\n' + block)
                result = subprocess.run(["sh", "-eu", "-c", command, "scrub-gate", temporary],
                                        capture_output=True, text=True, check=True)
                self.assertEqual("T6_SCRUB_RESULT" in result.stdout, base == "B2")

    def test_t7_btrfs_success_line_passes_final_judge(self):
        for count in ("147456", "0", "294912"):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                fixture(directory, "T7", text=T7_BTRFS_OK.replace("147456", count) +
                        "\nmsd.fscmp: finished\n")
                result = M.finalize(directory, "T7", 0)
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["fatal_errors"], 0)
                records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
                self.assertEqual(len(records), 1)
                self.assertTrue(records[0]["expected"])

    def test_t7_btrfs_success_allowance_is_fully_scoped(self):
        for test, phase, text in [
                ("T6", "run", T7_BTRFS_OK),
                ("T7", "verify", T7_BTRFS_OK),
                ("T7", "host", T7_BTRFS_OK),
                ("T7", "run", T7_BTRFS_OK.replace("command=btrfs", "command=e2fsck")),
                ("T7", "run", T7_BTRFS_OK.replace("T7_STEP", "T6_STEP")),
                ("T7", "run", T7_BTRFS_OK.replace("147456", "-1")),
                ("T7", "run", T7_BTRFS_OK.replace("147456", "")),
                ("T7", "run", "prefix " + T7_BTRFS_OK),
                ("T7", "run", T7_BTRFS_OK + " ERROR: bad tree block"),
                ("T7", "run", "msd.fscmp: no error found")]:
            with self.subTest(test=test, phase=phase, text=text), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / f"qemu-{phase}.log"
                path.write_text(text + "\n")
                records = M.aggregate_errors([(phase, path)], test)
                self.assertEqual(len(records), 1)
                self.assertFalse(records[0]["expected"])

    def test_t7_btrfs_success_does_not_hide_failed_execution(self):
        error = "msd.fscmp: T7_STEP command=btrfs ERROR: bad tree block"
        for mutation in ("btrfs-error", "mixed", "guest-error", "missing-marker", "phase-marker",
                         "phase-nonzero", "driver-nonzero", "changed-hash", "empty-log"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                text = T7_BTRFS_OK + "\nmsd.fscmp: finished\n"
                if mutation == "btrfs-error":
                    text = error + "\nmsd.fscmp: finished\n"
                elif mutation == "mixed":
                    text = error + "\n" + text
                elif mutation == "guest-error":
                    text += "msd.fscmp: error=T7_step_failed_command=btrfs status=1\n"
                elif mutation == "missing-marker":
                    text = T7_BTRFS_OK + "\n"
                elif mutation == "empty-log":
                    text = ""
                fixture(directory, "T7", text=text,
                        marker=mutation != "phase-marker", returncode=1 if mutation == "phase-nonzero" else 0)
                if mutation == "changed-hash":
                    path = directory / "qemu-run.log"
                    path.write_text(path.read_text() + "changed\n")
                result = M.finalize(directory, "T7", 1 if mutation == "driver-nonzero" else 0)
                self.assertEqual(result["status"], "fail:final_judge")

    def test_only_complete_reaped_normal_phase_passes(self):
        self.assertTrue(M.phase_ok(phase_result(), "smoke", "run"))
        for overrides in [dict(returncode=-9), dict(returncode=1), dict(returncode=None),
                          dict(marker=False), dict(reaped=False), dict(qmp_quit=False),
                          dict(fallback=["SIGTERM"]), dict(fallback=["SIGKILL"]),
                          dict(mode=None), dict(error="timeout"), dict(schema="old")]:
            with self.subTest(overrides=overrides):
                self.assertFalse(M.phase_ok(phase_result(**overrides), "smoke", "run"))
        self.assertFalse(M.phase_ok({}, "smoke", "run"))
        self.assertFalse(M.phase_ok(None, "smoke", "run"))

    def test_cut_is_not_recovery_success(self):
        cut = phase_result("T2", mode="cut", returncode=-9, qmp_quit=False,
                           cut_intent=True, cut_sent=True, marker=False)
        self.assertTrue(M.phase_ok(cut, "T2", "run"))
        for change in [dict(cut_intent=False), dict(cut_sent=False), dict(returncode=0)]:
            self.assertFalse(M.phase_ok(dict(cut, **change), "T2", "run"))
        self.assertFalse(M.phase_ok(cut, "T2", "verify"))
        self.assertFalse(M.phase_ok(dict(cut, test="smoke"), "smoke", "run"))

    def test_atomic_replace_failure_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "result.json"
            path.write_bytes(b"old")
            with mock.patch.object(M.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    M.atomic_write(path, b"new")
            self.assertEqual(path.read_bytes(), b"old")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_final_publication_and_matrix_gate(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory)
            self.assertFalse(M.matrix_ok(directory / "summary.csv", 0))
            result = M.finalize(directory, "smoke", 0)
            self.assertEqual(result["status"], "ok")
            self.assertEqual((directory / "errors.jsonl").read_text(), "")
            M.write_json(directory / "matrix-child.json", {"status": 0})
            self.assertTrue(M.matrix_ok(directory / "summary.csv", 0))
            for status in [1, 137, -9, None]:
                self.assertFalse(M.matrix_ok(directory / "summary.csv", status))
            M.write_json(directory / "matrix-child.json", {"status": 7})
            self.assertFalse(M.matrix_ok(directory / "summary.csv", 0))
            with self.assertRaises(FileExistsError):
                M.finalize(directory, "smoke", 0)

    def test_missing_invalid_changed_and_old_evidence_fail(self):
        for mutation in ("missing-phase", "bad-json", "changed-log", "empty-log", "missing-summary",
                         "missing-marker", "driver-nonzero", "old-schema", "wrong-run"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "run"
                fixture(directory)
                phase = directory / "phase-run.json"
                if mutation == "missing-phase":
                    phase.unlink()
                elif mutation == "bad-json":
                    phase.write_text("[")
                elif mutation == "changed-log":
                    (directory / "qemu-run.log").write_text("changed")
                elif mutation == "empty-log":
                    fixture(directory, text="")
                elif mutation == "missing-summary":
                    (directory / "summary.pending.csv").unlink()
                elif mutation == "missing-marker":
                    value = M.load_json(phase)
                    value["marker"] = False
                    M.write_json(phase, value)
                elif mutation == "old-schema":
                    value = M.load_json(phase)
                    value["schema"] = "old"
                    M.write_json(phase, value)
                elif mutation == "wrong-run":
                    path = directory / "summary.pending.csv"
                    path.write_text(path.read_text().replace("run,E1", "other,E1"))
                result = M.finalize(directory, "smoke", 1 if mutation == "driver-nonzero" else 0)
                self.assertNotEqual(result["status"], "ok")
                self.assertFalse(M.matrix_ok(directory / "summary.csv", 0))

    def test_planned_cut_needs_intent_and_normal_recovery(self):
        for test in ("T2", "T3"):
            for mutation in ("none", "missing-intent", "recovery-killed"):
                with self.subTest(test=test, mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary) / "run"
                    fixture(directory, test)
                    if mutation == "missing-intent":
                        (directory / "cut-intent.json").unlink()
                    elif mutation == "recovery-killed":
                        path = directory / "phase-verify.json"
                        value = M.load_json(path)
                        value["returncode"] = -9
                        M.write_json(path, value)
                    result = M.finalize(directory, test, 0)
                    self.assertEqual(result["status"] == "ok", mutation == "none")

    def test_post_marker_errors_are_rescanned_with_location(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory)
            log = directory / "qemu-run.log"
            self.assertEqual(M.aggregate_errors([("run", log)], "smoke"), [])
            log.write_text(log.read_text() + "msd.fscmp: error=late\n")
            path = directory / "phase-run.json"
            value = M.load_json(path)
            value["log_sha256"] = M.hashlib.sha256(log.read_bytes()).hexdigest()
            M.write_json(path, value)
            self.assertNotEqual(M.finalize(directory, "smoke", 0)["status"], "ok")
            error = json.loads((directory / "errors.jsonl").read_text().splitlines()[0])
            self.assertEqual((error["file"], error["line"], error["phase"]), ("qemu-run.log", 2, "run"))
            self.assertIn("error=late", (directory / "errors.txt").read_text())

    def test_error_publication_failure_never_commits_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory)
            with mock.patch.object(M, "atomic_write", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    M.finalize(directory, "smoke", 0)
            self.assertFalse((directory / "result.json").exists())
            self.assertFalse(M.matrix_ok(directory / "summary.csv", 0))

    def test_final_commit_follows_errors_and_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory)
            original = M.atomic_write
            order = []

            def observe(path, content):
                order.append(Path(path).name)
                if Path(path).name == "result.json":
                    self.assertTrue((directory / "errors.jsonl").exists())
                    self.assertTrue((directory / "errors.txt").exists())
                    self.assertTrue((directory / "summary.csv").exists())
                return original(path, content)

            with mock.patch.object(M, "atomic_write", side_effect=observe):
                self.assertEqual(M.finalize(directory, "smoke", 0)["status"], "ok")
            self.assertEqual(order[-1], "result.json")

    def test_summary_tampering_and_missing_final_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory)
            M.finalize(directory, "smoke", 0)
            path = directory / "summary.csv"
            path.write_text(path.read_text() + "extra\n")
            self.assertFalse(M.matrix_ok(path, 0))
            (directory / "result.json").unlink()
            self.assertFalse(M.matrix_ok(path, 0))


class Errors(unittest.TestCase):
    def test_boot_serial_fragments(self):
        first = "Re-reading the partition table failed."
        kernel = "[   16.000491] mmc1: Timeout waiting for hardware interrupt."
        continuation = ": Device or resource busy"
        self.assertEqual(list(M.boot_serial_lines([], lambda: True)), [])
        self.assertEqual(list(M.boot_serial_lines([first + kernel, continuation], lambda: True)),
                         [(1, kernel), (1, first + continuation)])
        self.assertEqual(list(M.boot_serial_lines([first + kernel, continuation], lambda: False)),
                         [(1, first + kernel), (2, continuation)])
        self.assertEqual(list(M.boot_serial_lines([first + kernel], lambda: True)),
                         [(1, kernel), (1, first)])
        self.assertEqual(list(M.boot_serial_lines(
            [first + kernel, "msd.fscmp: finished"], lambda: True)),
            [(1, kernel), (1, first), (2, "msd.fscmp: finished")])

    def test_real_inline_boot_fragments_are_judged_independently(self):
        text = "\n".join(gzip.decompress(
            (ROOT / "tests/fs-compare-v2/fixtures/raspi3b-first-run.log.gz").read_bytes()
        ).decode().splitlines())
        grow = "msd-data-grow: extending partition 7 to the end of /dev/mmcblk0\n"
        warning = "Re-reading the partition table failed.: Device or resource busy"
        kernel = "[   16.000491] mmc1: Timeout waiting for hardware interrupt."
        split = "Re-reading the partition table failed." + kernel + "\n: Device or resource busy"
        self.assertIn(grow + warning, text)
        modified = text.replace(grow + warning, grow + split)
        records = self.boot_scan(modified)
        self.assertEqual(sum(r["expected"] for r in records), 19)
        self.assertEqual(sum(not r["expected"] for r in records), 5)
        self.assertEqual(self.boot_scan(kernel), [])
        for fragment in ("unknown driver: failed", "Kernel panic", "Oops:", "BUG:", "EIO", "ENOSPC"):
            changed = modified.replace(kernel, "[   16.000491] " + fragment)
            self.assertTrue(any(not r["expected"] and fragment in r["text"]
                                for r in self.boot_scan(changed)))
        for changed in (modified.replace(": Device or resource busy", ": Input/output error"),
                        modified.replace(grow, "unrelated userspace operation\n"),
                        modified.replace("msd-data: setup synchronized / 初期設定の同期が完了しました。",
                                         "setup incomplete")):
            self.assertTrue(any(not r["expected"] and "Re-reading" in r["text"]
                                for r in self.boot_scan(changed)))
        self.assertTrue(any(not r["expected"] and "Re-reading" in r["text"]
                            for r in self.boot_scan(modified, "host")))
        self.assertTrue(any(not r["expected"] and "Re-reading" in r["text"]
                            for r in self.boot_scan(text + "\n" + split)))

    def boot_scan(self, text, phase="run"):
        # fixtureの起動logはQEMU 11.1.2・kernel 6.18.59-v8で記録した実測値。
        # 版条件は記録時の版を注入して照合する（生の記録を新版に書き換えない）。
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / f"qemu-{phase}.log"
            path.write_text(text)
            rules = M.load_json(V2 / "boot-diagnostics.json")
            rules["qemu"] = "QEMU emulator version 11.1.2"
            rules["kernel"] = "6.18.59-v8"
            with mock.patch.object(M, "load_json", return_value=rules):
                return M.aggregate_errors([(phase, path)], "smoke")

    def test_actual_boot_diagnostics_keep_camera_eio_and_unresolved_uart_fatal(self):
        text = gzip.decompress((ROOT / "tests/fs-compare-v2/fixtures/raspi3b-first-run.log.gz").read_bytes()).decode()
        for phase in ("run", "verify"):
            records = self.boot_scan(text, phase)
            self.assertEqual(len(records), 24)
            expected = [r for r in records if r["expected"]]
            self.assertEqual(len(expected), 19)
            self.assertTrue(all(r.get("source") and r.get("reason") for r in expected))
            fatal = [r for r in records if not r["expected"]]
            self.assertEqual(len(fatal), 5)
            self.assertTrue(all("cam1_regulator" in r["text"] or "bcm2835-aux-uart" in r["text"]
                                for r in fatal))

    def test_known_boot_entries_reject_near_misses_and_wrong_scope(self):
        text = gzip.decompress((ROOT / "tests/fs-compare-v2/fixtures/raspi3b-first-run.log.gz").read_bytes()).decode()
        records = self.boot_scan(text)
        expected = [r for r in records if r["expected"]]
        for row in expected:
            with self.subTest(line=row["text"]):
                changed = text.replace(row["text"], row["text"] + " unexpected", 1)
                self.assertTrue(any(not r["expected"] and r["text"].endswith(" unexpected")
                                    for r in self.boot_scan(changed)))
                self.assertFalse(self.boot_scan(row["text"])[0]["expected"])
                self.assertFalse(self.boot_scan(row["text"], "host")[0]["expected"])
        for prefix in ("run-qemu: machine=raspi3b", "run-qemu: version=QEMU emulator version 11.1.2",
                       "Linux version 6.18.59-v8", "Machine model: Raspberry Pi 3 Model B",
                       "msd.fscmp: SMOKE_PROFILE"):
            self.assertFalse(any(r["expected"] for r in self.boot_scan(text.replace(prefix, "unknown"))))
        line = next(r["text"] for r in expected if r["known_boot"] == "no-uefi")
        self.assertFalse(self.boot_scan(text + "\n" + line)[-1]["expected"])
        for suffix in (" EIO", " ENOSPC", " BUG: fatal", " Kernel panic", " Oops:"):
            self.assertFalse(self.boot_scan(text.replace(line, line + suffix, 1))[0]["expected"])

    def test_reread_busy_requires_known_grow_step_and_success(self):
        text = gzip.decompress((ROOT / "tests/fs-compare-v2/fixtures/raspi3b-first-run.log.gz").read_bytes()).decode()
        for modified in (
                text.replace("msd-data-grow: extending partition ", "unrelated: extending partition "),
                text.replace("msd-data: setup synchronized / 初期設定の同期が完了しました。", "setup incomplete"),
                text.replace("Device or resource busy", "Input/output error")):
            records = self.boot_scan(modified)
            self.assertTrue(any(not r["expected"] and "Re-reading" in r["text"] for r in records))
        records = self.boot_scan(text.replace("mmc1: Failed", "mmc0: Failed"))
        self.assertTrue(any(not r["expected"] and "mmc0: Failed" in r["text"] for r in records))
        self.assertEqual(self.boot_scan(""), [])

    def test_wifi_sdio_once_before_and_after_userspace_markers(self):
        header = ("run-qemu: version=QEMU emulator version 11.1.2\n"
                  "run-qemu: machine=raspi3b memory=1G icount=off\n"
                  "[ 0.000000] Linux version 6.18.59-v8 fixture\n"
                  "[ 0.000000] Machine model: Raspberry Pi 3 Model B\n")
        profile = "msd.fscmp: SMOKE_PROFILE sha256=" + "a" * 64 + "\n"
        environment = "msd.fscmp: environment_ok kernel=6.18.59-v8\n"
        wifi = "[ 26.439258] mmc1: Failed to initialize a non-removable card"
        for phase in ("run", "verify"):
            for prefix, suffix in (("", profile), (profile, ""), (profile + environment, "")):
                with self.subTest(phase=phase, prefix=prefix):
                    records = self.boot_scan(header + prefix + wifi + "\n" + suffix, phase)
                    self.assertEqual(len(records), 1)
                    self.assertTrue(records[0]["expected"])
                    self.assertEqual(records[0]["text"], wifi)
                    self.assertEqual(records[0]["known_boot"], "wifi-sdio")
                    self.assertIn("once per phase", records[0]["reason"])
                    self.assertTrue(records[0]["source"])
        base = header + profile + environment
        for changed in (wifi.replace("mmc1", "mmc0"), wifi.replace("mmc1", "mmc2"),
                        wifi + " unexpected", wifi.replace("non-removable card", "other device"),
                        "[ 26.439258] mmc1: I/O error, dev mmcblk0"):
            self.assertTrue(any(not r["expected"] for r in self.boot_scan(base + changed)))
        for old in ("11.1.2", "6.18.59-v8", "raspi3b", "Raspberry Pi 3 Model B", "SMOKE_PROFILE"):
            self.assertFalse(self.boot_scan((base + wifi).replace(old, "unknown"))[0]["expected"])
        self.assertFalse(self.boot_scan(base + wifi, "host")[0]["expected"])
        for prefix in ("", profile, profile + environment):
            records = self.boot_scan(header + prefix + wifi + "\n" + wifi + "\n" + profile)
            self.assertEqual([r["expected"] for r in records], [True, False])
        for phase in ("run", "verify"):
            mixed = self.boot_scan(header + profile + environment.rstrip() + wifi, phase)
            self.assertEqual(len(mixed), 1)
            self.assertTrue(mixed[0]["expected"])
            for error in ("unknown driver: failed", "Kernel panic", "EIO", "ENOSPC"):
                records = self.boot_scan(base + wifi + "[ 27.000000] " + error, phase)
                self.assertEqual([r["expected"] for r in records], [True, False])
            records = self.boot_scan(base + wifi + wifi, phase)
            self.assertEqual([r["expected"] for r in records], [True, False])
            records = self.boot_scan(base + "unknown driver: fail" + wifi + "\ned", phase)
            self.assertTrue(any(not r["expected"] and "failed" in r["text"] for r in records))
        other = "[ 27.000000] efi: UEFI not found."
        self.assertFalse(self.boot_scan(base + other)[0]["expected"])

    def test_wifi_sdio_occurrence_limit_is_per_phase(self):
        rules = M.load_json(V2 / "boot-diagnostics.json")
        text = ("run-qemu: version=" + rules["qemu"] + "\n" + rules["machine"] + "\n"
                "[ 0.000000] Linux version " + rules["kernel"] + " fixture\n"
                "[ 0.000000] Machine model: Raspberry Pi 3 Model B\n"
                "msd.fscmp: SMOKE_PROFILE sha256=" + "a" * 64 + "\n"
                "[ 26.439258] mmc1: Failed to initialize a non-removable card\n")
        with tempfile.TemporaryDirectory() as temporary:
            paths = []
            for phase in ("run", "verify"):
                path = Path(temporary) / f"qemu-{phase}.log"
                path.write_text(text)
                paths.append((phase, path))
            self.assertEqual([r["expected"] for r in M.aggregate_errors(paths, "T3")], [True, True])
            self.assertEqual([r["expected"] for r in M.aggregate_errors(paths[:1] * 2, "T3")],
                             [True, False])

    def test_wifi_sdio_interleaved_with_smoke_profile_and_other_markers(self):
        header = ("run-qemu: version=QEMU emulator version 11.1.2\n"
                  "run-qemu: machine=raspi3b memory=1G icount=off\n"
                  "[ 0.000000] Linux version 6.18.59-v8 fixture\n"
                  "[ 0.000000] Machine model: Raspberry Pi 3 Model B\n")
        profile = "msd.fscmp: SMOKE_PROFILE sha256=" + "a" * 64
        wifi = "[ 26.439258] mmc1: Failed to initialize a non-removable card"
        for phase in ("run", "verify"):
            for marker in (profile, "msd.fscmp: environment_ok kernel=6.18.59-v8",
                           "msd.fscmp: T3_READY seq=1", "msd.fscmp: finished"):
                with self.subTest(phase=phase, marker=marker):
                    prefix = "" if marker == profile else profile + "\n"
                    records = self.boot_scan(header + prefix + marker + wifi + "\n", phase)
                    self.assertEqual(len(records), 1)
                    self.assertTrue(records[0]["expected"])
                    self.assertEqual(records[0]["text"], wifi)
                    self.assertEqual(records[0]["known_boot"], "wifi-sdio")
                    self.assertEqual(records[0]["line"], 5 if marker == profile else 6)
            mixed = header + profile + wifi
            records = self.boot_scan(mixed + wifi, phase)
            self.assertEqual([r["expected"] for r in records], [True, False])
            for error in ("unknown driver: failed", "EIO", "Kernel panic"):
                records = self.boot_scan(mixed + "[ 27.000000] " + error, phase)
                self.assertEqual([r["expected"] for r in records], [True, False])
            for old in ("11.1.2", "6.18.59-v8", "raspi3b", "Raspberry Pi 3 Model B",
                        "SMOKE_PROFILE", "a" * 64):
                with self.subTest(phase=phase, unknown=old):
                    records = self.boot_scan(mixed.replace(old, "unknown"), phase)
                    self.assertTrue(records)
                    self.assertFalse(any(r["expected"] for r in records))
            records = self.boot_scan(header + profile + "[ 27.000000] efi: UEFI not found.", phase)
            self.assertEqual([r["expected"] for r in records], [False])
        self.assertFalse(self.boot_scan(header + profile + wifi, "host")[0]["expected"])

    def test_grow_reread_allows_kernel_interleaving_not_unknown_errors_or_userspace(self):
        text = gzip.decompress((ROOT / "tests/fs-compare-v2/fixtures/raspi3b-first-run.log.gz").read_bytes()).decode()
        grow = "msd-data-grow: extending partition 7 to the end of /dev/mmcblk0"
        led = "[   16.238832] platform leds: deferred probe pending: leds-gpio: Failed to get GPIO '/leds/led-act'"
        records = self.boot_scan(text.replace(grow, grow + "\n" + led))
        self.assertTrue(all(r["expected"] for r in records if "Re-reading" in r["text"]))
        for message in ("unrelated userspace operation", "[   16.238832] unknown driver: failed"):
            records = self.boot_scan(text.replace(grow, grow + "\n" + message))
            self.assertTrue(any(not r["expected"] and (
                "Re-reading" in r["text"] if "userspace" in message else r["text"] == message)
                                for r in records))

    def test_real_launcher_provenance_is_not_a_qemu_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            fake = directory / "qemu-system-aarch64"
            fake.write_text(f"#!{sys.executable}\nimport sys\n"
                            "if '--version' in sys.argv: print('QEMU emulator version fixture')\n"
                            "elif 'fatal' in __import__('os').environ.get('FIXTURE_MODE', ''):\n"
                            " print('qemu-system-aarch64: fatal: fixture', file=sys.stderr)\n"
                            " sys.exit(1)\n")
            fake.chmod(0o755)
            image, kernel, dtb = [directory / name for name in ("sd.img", "Image", "board.dtb")]
            for path in (image, kernel, dtb):
                path.write_bytes(b"fixture")
            subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(dtb)],
                           input=b"/dts-v1/; / {};", check=True, capture_output=True)
            environment = dict(os.environ, QEMU_SYSTEM_AARCH64=str(fake), QEMU_COPY_IMAGE="0",
                               QEMU_DTB_BLUETOOTH="1", KERNEL_IMAGE=str(kernel), DTB_IMAGE=str(dtb))
            log = directory / "qemu-run.log"
            for mode in ("normal", "fatal"):
                result = subprocess.run([str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(image)],
                                        env=dict(environment, FIXTURE_MODE=mode), capture_output=True)
                log.write_bytes(result.stdout + result.stderr)
                self.assertIn(b"run-qemu: version=", log.read_bytes())
                self.assertIn(b"run-qemu: sha256 ", log.read_bytes())
                errors = M.aggregate_errors([("run", log)], "smoke")
                self.assertEqual(len(errors), 0 if mode == "normal" else 1)
                self.assertEqual(result.returncode, 0 if mode == "normal" else 1)

    def scan(self, text, test="smoke", phase="run"):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "test.log"
            path.write_text(text)
            return M.aggregate_errors([(phase, path)], test)

    def test_empty_normal_and_multiple_errors(self):
        self.assertEqual(self.scan(""), [])
        self.assertEqual(self.scan("msd.fscmp: finished\n"), [])
        errors = self.scan("Kernel panic - not syncing\nqemu-system-aarch64: fatal\nI/O error, dev mmcblk0\n")
        self.assertEqual(len(errors), 3)
        self.assertFalse(any(item["expected"] for item in errors))

    def test_multiple_logs_keep_each_occurrence_without_combined_log_duplicates(self):
        with tempfile.TemporaryDirectory() as temporary:
            first, second = Path(temporary) / "host.log", Path(temporary) / "qemu-run.log"
            first.write_text("build failed\nbuild failed\nRequired file not found: missing\n")
            second.write_text("msd.fscmp: error=bad\n")
            errors = M.aggregate_errors([("host", first), ("run", second)], "smoke")
            self.assertEqual([(item["file"], item["line"]) for item in errors],
                             [("host.log", 1), ("host.log", 2), ("host.log", 3), ("qemu-run.log", 1)])

    def test_expected_errors_are_retained_and_scoped(self):
        text = ("msd.fscmp: expected_errors_begin kind=T6_corruption\n"
                "I/O error, dev dm-1\nmsd.fscmp: T6_READCHECK exit=3\n"
                "msd.fscmp: expected_errors_end kind=T6_corruption\n")
        self.assertTrue(all(item["expected"] for item in self.scan(text, "T6")))
        for test, phase in [("T6", "verify"), ("smoke", "run")]:
            self.assertTrue(any(not item["expected"] for item in self.scan(text, test, phase)))
        for line in ["Kernel panic", "msd.fscmp: error=bad", "I/O error, dev mmcblk0"]:
            errors = self.scan(text.replace("I/O error, dev dm-1", line), "T6")
            self.assertTrue(any(not item["expected"] for item in errors))
        self.assertTrue(any(not item["expected"] for item in self.scan(text + "I/O error, dev dm-1", "T6")))
        self.assertTrue(any(not item["expected"] for item in self.scan(text.split("msd.fscmp: expected_errors_end")[0], "T6")))

    def test_replay_markers_split_concatenated_kernel_fragments(self):
        begin = "msd.fscmp: expected_errors_begin kind=T1_replay"
        end = "msd.fscmp: expected_errors_end kind=T1_replay"
        kernel = "[  276.732017] EXT4-fs (dm-1): recovery complete"
        observed = begin + kernel
        self.assertEqual(list(M.boot_serial_lines([observed, end], lambda: False)),
                         [(1, begin), (1, kernel), (2, end)])
        self.assertEqual(self.scan(observed + "\n" + end + "\n", "T1"), [])
        for kind, test in [("T1_replay", "T1"), ("T6_corruption", "T6")]:
            begin = f"msd.fscmp: expected_errors_begin kind={kind}"
            end = f"msd.fscmp: expected_errors_end kind={kind}"
            inside = "[  276.732017] EXT4-fs error (device dm-1): fixture"
            outside = "[  277.120499] EXT4-fs error (device dm-1): after"
            text = begin + inside + "\n" + end + outside + "\n"
            errors = self.scan(text, test)
            self.assertEqual([(row["line"], row["expected"], row["text"]) for row in errors],
                             [(1, True, inside), (2, False, outside)])
            fatal = "[  276.732017] Kernel panic - not syncing"
            errors = self.scan(begin + fatal + "\n" + end + "\n", test)
            self.assertEqual(len(errors), 1)
            self.assertEqual(errors[0]["category"], "kernel-fatal")
            self.assertFalse(errors[0]["expected"])
            for unknown in ("unknown", kind + "_unknown", kind + "[bad]"):
                with self.subTest(kind=unknown):
                    errors = self.scan(text.replace(kind, unknown), test)
                    self.assertEqual(sum(row["category"] == "context" for row in errors), 2)
                    self.assertFalse(any(row["expected"] for row in errors))
            for wrong_test, phase in [("smoke", "run"), (test, "verify")]:
                errors = self.scan(text, wrong_test, phase)
                self.assertEqual(sum(row["category"] == "context" for row in errors), 2)
                self.assertFalse(any(row["expected"] for row in errors))
            errors = self.scan(begin + inside + "\n", test)
            self.assertTrue(any(row["category"] == "context" and not row["expected"]
                                for row in errors))
            errors = self.scan(end + outside + "\n", test)
            self.assertFalse(any(row["expected"] for row in errors))

    def test_t1_negative_manifest_is_an_expected_measurement(self):
        errors = self.scan("msd.fscmp: expected_errors_begin kind=T1_replay\n"
                           "msd.fscmp: T1_MANIFEST_FAIL entry=1\n"
                           "msd.fscmp: expected_errors_end kind=T1_replay\n", "T1-negative")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0]["expected"])

    def test_t1_printed_mount_and_fsck_diagnostics_are_scoped(self):
        text = ("msd.fscmp: expected_errors_begin kind=T1_replay\n"
                "msd.fscmp: T1_MOUNT_ERR entry=1 mount: wrong fs type\n"
                "msd.fscmp: T1_FSCK_ERR entry=1 unexpected filesystem error\n"
                "msd.fscmp: expected_errors_end kind=T1_replay\n")
        self.assertTrue(all(item["expected"] for item in self.scan(text, "T1-negative")))
        self.assertTrue(any(not item["expected"] for item in self.scan(text, "smoke")))
        errors = self.scan(text.replace("mount: wrong fs type", "I/O error, dev mmcblk0"), "T1-negative")
        self.assertTrue(any(not item["expected"] for item in errors))


class Processes(unittest.TestCase):
    def exercise(self, mode, stop="normal", test="smoke"):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            command = [sys.executable, str(V2 / "supervisor.py"), "run", "--grace", "0.15",
                       "--timeout", "3", str(directory), "run", test, sys.executable,
                       str(Path(__file__).with_name("fake-vm.py")), mode]
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                try:
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        path = directory / "qemu-run.log"
                        if path.exists() and "fake-ready" in path.read_text():
                            break
                        if process.poll() is not None:
                            break
                        time.sleep(0.01)
                    M.write_json(directory / "request-run.json", {"mode": stop})
                    stdout, stderr = process.communicate(timeout=6)
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
                result = M.load_json(directory / "phase-run.json")
                return process.returncode, result, stdout + stderr + (directory / "qemu-run.log").read_bytes()

    def test_qmp_quit_reaps_normal_process_and_ignores_events(self):
        code, result, output = self.exercise("normal")
        self.assertEqual(code, 0, output)
        self.assertTrue(result["reaped"])
        self.assertTrue(result["qmp_quit"])
        self.assertEqual(result["fallback"], [])

    def test_nonzero_missing_marker_early_exit_and_fallback_fail(self):
        for mode in ("nonzero", "no-marker", "early", "hang", "reject"):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode)
                self.assertNotEqual(code, 0, output)
                self.assertTrue(result["reaped"])
                if mode == "hang":
                    self.assertEqual(result["fallback"], ["SIGTERM", "SIGKILL"])

    def test_cut_allowed_only_in_planned_t2_phase(self):
        code, result, output = self.exercise("cut", "cut", "T2")
        self.assertEqual(code, 0, output)
        self.assertTrue(result["cut_intent"])
        self.assertEqual(result["returncode"], -signal.SIGKILL)
        self.assertNotEqual(self.exercise("normal", "cut")[0], 0)

    def test_late_log_error_survives_process_reaping(self):
        code, result, output = self.exercise("late-error")
        self.assertEqual(code, 0, output)
        self.assertTrue(result["marker"])
        self.assertIn(b"msd.fscmp: error=after_marker", output)
        self.assertFalse(M.phase_ok(dict(result, returncode=-9), "smoke", "run"))


class SerialProcesses(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.credential = self.private / "credential.json"
        self.number = 0

    def exercise(self, phase="run", mode="normal", test="smoke", interrupt=None):
        self.number += 1
        directory = self.root / f"phase-{self.number}"
        directory.mkdir()
        ready = directory / "serial-ready"
        command = [sys.executable, str(V2 / "supervisor.py"), "run",
                   "--credentials", str(self.credential), "--timeout", "1.5", "--grace", "0.15",
                   str(directory), phase, test, sys.executable,
                   str(Path(__file__).with_name("fake-serial-vm.py")), mode, phase,
                   str(self.credential), test, str(ready)]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        started = time.monotonic()
        signaled = False
        try:
            while process.poll() is None and time.monotonic() - started < 5:
                log = directory / f"qemu-{phase}.log"
                text = log.read_text() if log.exists() else ""
                marker = M.CUT_MARKERS[test] if phase == "run" and test in M.CUT_MARKERS else M.MARKERS[phase]
                smoke_marker = ("msd.fscmp: W4 bytes=" if test == "T2" else "msd.fscmp: T3_FSYNC_ACK")
                markers_ready = marker in text and (phase != "run" or test not in M.CUT_MARKERS
                                                     or smoke_marker in text)
                if (mode.startswith("unsupported:") or mode == "guest-error") and "msd.fscmp: error=" in text:
                    M.write_json(directory / f"request-{phase}.json", dict(mode="abort"))
                if mode in ("normal", "concatenated", "late-leak") and markers_ready:
                    M.write_json(directory / f"request-{phase}.json",
                                 dict(mode="cut" if phase == "run" and test in M.CUT_MARKERS else "normal"))
                if interrupt and not signaled and ready.exists():
                    process.send_signal(interrupt)
                    signaled = True
                time.sleep(0.01)
            stdout, stderr = process.communicate(timeout=2)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    pidfile = self.private / "vm.pid"
                    if pidfile.exists():
                        try:
                            os.killpg(int(pidfile.read_text()), signal.SIGKILL)
                        except ProcessLookupError:
                            pass
        if interrupt:
            self.assertTrue(signaled, f"serial fixture was not ready: exit={process.returncode}, {stderr!r}")
        result = M.load_json(directory / f"phase-{phase}.json")
        if "pid" in result:
            self.assertTrue(result["reaped"])
            with self.assertRaises(ProcessLookupError):
                os.kill(result["pid"], 0)
        output = stdout + stderr + b"".join(path.read_bytes() for path in directory.iterdir() if path.is_file())
        if self.credential.exists() and self.credential.stat().st_mode & 0o777 == 0o600:
            try:
                secret = M.load_json(self.credential)
                for value in (secret["pin"], secret["recovery"]):
                    if value:
                        self.assertNotIn(value.encode(), output)
            except (ValueError, KeyError):
                pass
        return process.returncode, result, output

    def test_fresh_ready_and_planned_cuts_reuse_private_credentials(self):
        for test in ("smoke", "T2", "T3"):
            with self.subTest(test=test):
                code, result, output = self.exercise(test=test, mode="concatenated")
                self.assertEqual(code, 0, output)
                self.assertTrue(result["authenticated"])
                self.assertEqual(self.credential.stat().st_mode & 0o777, 0o600)
                secret = self.credential.read_bytes()
                code, result, output = self.exercise(phase="verify", test=test, mode="concatenated")
                self.assertEqual(code, 0, output)
                self.assertTrue(result["qmp_quit"])
                self.assertEqual(self.credential.read_bytes(), secret)
                self.credential.unlink()

    def test_supervisor_saves_precreated_serial_log_on_normal_exit(self):
        code, result, output = self.exercise(mode="concatenated")
        self.assertEqual(code, 0, output)
        self.assertIsNone(result["error"])
        self.assertTrue(result["qmp_quit"])
        self.assertTrue((self.root / "phase-1/qemu-run.log").read_bytes())

    def test_rejected_states_eof_deadline_and_disclosures(self):
        for mode, reason in (("pending", "serial_pending_image"), ("unknown", "serial_unknown_image"),
                             ("state", "serial_image_state"), ("eof", "serial_eof"),
                             ("hang", "timeout"), ("leak-pin", "serial_privacy"),
                             ("leak-recovery", "serial_privacy"), ("late-leak", "serial_privacy"),
                             ("guest-error", None)):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode=mode)
                self.assertNotEqual(code, 0, output)
                self.assertEqual(result["error"], reason, output)
                self.credential.unlink(missing_ok=True)

    def test_unsupported_abort_matches_legacy_qmp_supervision(self):
        signatures = {
            "P012": "EXT4-fs (loop0): can't mount with journal_async_commit in data=ordered mode",
            "P085": "mkfs.btrfs: unrecognized option '--enable-simple-quota'",
            "P101": "BTRFS error (device loop0): cannot disable free-space-tree",
            "P133": "cryptsetup: Option --iv-large-sectors is not allowed with luksFormat action.",
        }

        def exclusion(config, phase, log, status=1):
            records = M.aggregate_errors([("run", log)], "smoke")
            records.append(dict(category="process", phase="run", expected=False,
                                text="phase status: " + json.dumps(phase)))
            return P.unsupported(config, records, log.read_text(), status)

        for config, line in signatures.items():
            with self.subTest(config=config):
                mode = "unsupported:" + line
                code, result, output = self.exercise(mode=mode)
                self.assertEqual(code, 1, output)
                log = self.root / f"phase-{self.number}/qemu-run.log"
                self.assertEqual(exclusion(config, result, log), [line])
                legacy_code, legacy, legacy_output = Processes().exercise(mode, stop="abort")
                legacy_log = self.root / f"legacy-{config}.log"
                legacy_log.write_bytes(legacy_output)
                self.assertEqual(legacy_code, 1)
                self.assertEqual(exclusion(config, legacy, legacy_log), [line])
                for key in ("reaped", "mode", "error", "returncode", "fallback"):
                    self.assertEqual(result[key], legacy[key], key)
                self.assertIsNone(exclusion("P001", result, log))
                self.assertIsNone(exclusion(config, result, log, 137))
                self.assertIsNone(exclusion(config, dict(result, error="timeout"), log))
                self.assertIsNone(exclusion(config, dict(result, fallback=["SIGTERM", "SIGKILL"]), log))
                for unexpected in ("Kernel panic", "I/O error, dev mmcblk0", "unrelated failure",
                                   "msd.fscmp: error=environment_error_outer_data_mapper"):
                    original = log.read_text()
                    log.write_text(original + "\n" + unexpected + "\n")
                    self.assertIsNone(exclusion(config, result, log))
                    log.write_text(original)
                self.credential.unlink()

    def test_credentials_inside_archive_are_refused(self):
        archive = self.root / "run"
        archive.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, "credential_in_archive"):
            M.credentials(archive / "credential.json", archive, True, M.serial_helpers())
        self.assertFalse((archive / "credential.json").exists())

    def test_only_exact_serial_wait_notice_is_expected(self):
        socket = "/tmp/fscmp-v2-abcdefgh/serial.sock"
        notice = (f"qemu-system-aarch64: -serial unix:{socket},server=on,wait=on: "
                  f"info: QEMU waiting for connection on: disconnected:unix:{socket},server=on")
        for phase in ("run", "verify"):
            log = self.root / f"qemu-{phase}.log"
            for message, expected in (
                    (notice, True), ("/usr/bin/" + notice, True),
                    (notice.replace("info:", "error:"), False),
                    (notice.replace("info:", "info: unrelated "), False),
                    (notice + " extra", False),
                    (notice.replace("wait=on", "wait=off"), False),
                    (notice.replace("serial.sock", "qmp.sock"), False),
                    (notice.replace("fscmp-v2-", "other-"), False),
                    (notice.replace("disconnected:unix:" + socket,
                                    "disconnected:unix:/tmp/fscmp-v2-xxxxxxxx/serial.sock"), False),
                    ("qemu-system-aarch64: info: unrelated notification", False)):
                with self.subTest(phase=phase, message=message):
                    log.write_text(message + "\n")
                    records = M.aggregate_errors([(phase, log)], "smoke")
                    self.assertEqual(len(records), 1)
                    self.assertEqual(records[0]["expected"], expected)
            log.write_text(notice + "\n")
            self.assertFalse(M.aggregate_errors([("host", log)], "smoke")[0]["expected"])

    def test_interrupted_recovery_notice_never_publishes_unauthenticated_capture(self):
        code, result, output = self.exercise(mode="split-notice")
        self.assertNotEqual(code, 0)
        self.assertFalse(result.get("authenticated", False))
        self.assertNotIn(b"ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567", output)
        self.assertIn(b"transcript withheld", output)

    def test_preflight_capture_limit_is_used_and_invalid_limit_fails_before_vm(self):
        environment = self.root / "environment.json"
        for limit, reason in ((4096, None), (32, "serial_privacy"), (0, "serial_capture_limit")):
            with self.subTest(limit=limit):
                M.write_json(environment, dict(storage=dict(log_limit=limit)))
                with mock.patch.dict(os.environ, {"FSCMP_ENVIRONMENT_FILE": str(environment)}):
                    code, result, output = self.exercise()
                self.assertEqual(result["error"], reason, output)
                self.assertEqual(code == 0, reason is None, output)
                if limit == 0:
                    self.assertNotIn("pid", result)
                self.credential.unlink(missing_ok=True)

    def test_wrong_pin_and_ready_initialization_are_rejected(self):
        self.assertEqual(self.exercise()[0], 0)
        for mode, reason in (("wrong-pin", "serial_pin_rejected"), ("state", "serial_image_state")):
            code, result, output = self.exercise(phase="verify", mode=mode)
            self.assertNotEqual(code, 0, output)
            self.assertEqual(result["error"], reason)

    def test_missing_invalid_and_public_credentials_never_start_vm(self):
        for content, permission, reason in ((None, 0o600, "credential_missing"),
                                             ("{}", 0o600, "credential_invalid"),
                                             ("{}", 0o644, "credential_permissions")):
            with self.subTest(reason=reason):
                if content is not None:
                    self.credential.write_text(content)
                    self.credential.chmod(permission)
                code, result, output = self.exercise(phase="verify")
                self.assertNotEqual(code, 0, output)
                self.assertEqual(result["error"], reason)
                self.assertNotIn("pid", result)
                self.credential.unlink(missing_ok=True)

    def test_signal_reaps_serial_vm(self):
        popen = subprocess.Popen

        def slow_supervisor(command, *args, **kwargs):
            return popen([sys.executable, "-c",
                          "import os, sys, time; time.sleep(0.7); os.execv(sys.argv[1], sys.argv[1:])",
                          *command], *args, **kwargs)

        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number), mock.patch.object(subprocess, "Popen", slow_supervisor):
                code, result, output = self.exercise(mode="hang", interrupt=number)
                self.assertNotEqual(code, 0, output)
                self.assertEqual(result["error"], "interrupted")
                self.assertTrue(result["reaped"])
                self.credential.unlink(missing_ok=True)

    def test_driver_cleanup_removes_credentials_on_exit_and_signal(self):
        text = (V2 / "fs-compare.sh").read_text()
        body = text.split("finalize_run()\n{", 1)[1].split("\ntrap 'exit 130'", 1)[0]
        for ending in ("exit 0", "exit 1", "kill -TERM $$"):
            with self.subTest(ending=ending):
                self.credential.write_text("private fixture")
                script = ('write_summary() { return 0; }; python3() { return 0; };\n'
                          + "finalize_run()\n{" + body
                          + "\ntrap finalize_run EXIT\ntrap 'exit 143' TERM\n" + ending)
                subprocess.run(["bash", "-c", script], check=False, capture_output=True,
                               env=dict(os.environ, CREDENTIAL_DIR=str(self.private), VM_PID="",
                                        LOG_WATCH_PID="", RUN_DIR=str(self.root), QEMU_LOG=""))
                self.assertFalse(self.credential.exists())
                self.assertFalse(self.private.exists())
                self.private.mkdir(mode=0o700)


class Matrix(unittest.TestCase):
    def test_result_without_saved_child_exit_is_incomplete(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "run"
            fixture(directory)
            M.finalize(directory, "smoke", 0)
            self.assertFalse(M.matrix_ok(directory / "summary.csv", 0))
            for payload in ("", "{", "{}", '{"status": null}', '{"status": 7}'):
                (directory / "matrix-child.json").write_text(payload)
                self.assertFalse(M.matrix_ok(directory / "summary.csv", 0))
            M.write_json(directory / "matrix-child.json", {"status": 0})
            self.assertTrue(M.matrix_ok(directory / "summary.csv", 0))

    def test_resume_reruns_published_result_without_saved_child_exit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runs = root / "runs"
            runs.mkdir()
            matrix = runs / "host-test"
            matrix.mkdir()
            (matrix / ".v2").write_text(M.SCHEMA + "\n")
            incomplete = runs / "host-test-smoke-E1-r1-123456"
            fixture(incomplete)
            M.finalize(incomplete, "smoke", 0)
            fake = root / "driver"
            fake.write_text(f"#!{sys.executable}\nimport os,runpy,sys\nfrom pathlib import Path\n"
                            f"suite=runpy.run_path({str(Path(__file__).resolve())!r})\n"
                            "d=Path(os.environ['QEMU_LOG_DIR'])/sys.argv[3]\n"
                            "suite['fixture'](d);suite['M'].finalize(d,sys.argv[2],0)\n")
            fake.chmod(0o755)
            plan = root / "plan.tsv"
            plan.write_text("E1\tsmoke\t1\n")
            result = subprocess.run([str(V2 / "fs-compare-matrix.sh"), "--matrix-id", "host-test",
                                     "--runs-dir", str(runs), "-j", "1", str(plan)],
                                    env=dict(os.environ, FS_COMPARE_V2_DRIVER=str(fake)),
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with (matrix / "matrix-summary.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertNotEqual(rows[0]["run_id"], incomplete.name)
            self.assertTrue((incomplete / "result.json").exists())

    def test_child_nonzero_beats_ok_summary_and_cannot_pass_on_resume(self):
        for child_status in (0, 7):
            with self.subTest(child_status=child_status), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                fake = root / "driver"
                fake.write_text(f"#!{sys.executable}\n"
                                "import sys,os,importlib.util\nfrom pathlib import Path\n"
                                f"spec=importlib.util.spec_from_file_location('suite', {str(Path(__file__).resolve())!r})\n"
                                "suite=importlib.util.module_from_spec(spec);spec.loader.exec_module(suite)\n"
                                "d=Path(os.environ['QEMU_LOG_DIR'])/sys.argv[3]\n"
                                "suite.fixture(d);suite.M.finalize(d,sys.argv[2],0)\n"
                                f"sys.exit({child_status})\n")
                fake.chmod(0o755)
                plan = root / "plan.tsv"
                plan.write_text("E1\tsmoke\t1\n")
                command = [str(V2 / "fs-compare-matrix.sh"), "--matrix-id", "host-test",
                           "--runs-dir", str(root / "runs"), "-j", "1", str(plan)]
                environment = dict(os.environ, FS_COMPARE_V2_DRIVER=str(fake))
                for _attempt in range(2):
                    result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode == 0, child_status == 0, result.stdout + result.stderr)
                with (root / "runs/host-test/matrix-summary.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 1 if child_status == 0 else 2)
                self.assertTrue(all(row["status"] == ("ok" if child_status == 0 else "fail:child_exit_7") for row in rows))


class Storage(unittest.TestCase):
    def test_resume_reserves_only_unfinished_verified_matrix_rows(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            matrix = root / "matrix"
            matrix.mkdir()
            source = root / "matrix-smoke-E1-r1-123"
            rows = [("E1", "smoke", "1"), ("E1", "smoke", "2")]
            identity = AI.make("matrix", M.hashlib.sha256(P.plan_bytes(rows)).hexdigest())
            fixture(source, identity=AI.expected(identity))
            M.write_json(source / "matrix-child.json", dict(status=0))
            M.finalize(source, "smoke", 0)
            with mock.patch.object(S, "archive_root", return_value=root / "archives"):
                S.finish(source, "smoke", 0)
            with mock.patch.object(P, "requirements", return_value=[]), \
                    mock.patch.object(S, "unpacked_size", return_value=1), \
                    mock.patch.object(S, "archive_root", return_value=root / "archives"), \
                    mock.patch.object(S, "filesystem", return_value=("same", 50 * S.GIB)), \
                    mock.patch.dict(os.environ, {"FSCMP_MATRIX_DIR": str(matrix),
                                                "FSCMP_MAX_ATTEMPTS": "2"}):
                P.gate(rows, root / "gate", root, inspect=lambda _: {})
            model = S.load_json(root / "gate/capacity.json")
            self.assertEqual(model["remaining_attempts"], 2)
            self.assertEqual(S.remaining_attempts(rows[:1], matrix, 2, identity), 0)
            (source / S.STATE).write_text('{"complete": false}')
            self.assertEqual(S.remaining_attempts(rows, matrix, 2, identity), 4)
            (matrix / "matrix-summary.csv").write_text(
                "repetition,run_id,config,test,status\n2,failed,E1,smoke,fail:final_judge\n")
            self.assertEqual(S.remaining_attempts(rows, matrix, 2, identity), 4)
            groups = S.estimate(dict(output=root, temp=root, archive=root), 1, 0, 1, 1,
                                lambda _path: ("same", 5 * S.GIB))
            self.assertEqual(groups["same"]["estimate"], 0)
            self.assertEqual(groups["same"]["required"], 5 * S.GIB)

    def test_smoke_reuse_repetitions_and_maximum_attempts_feed_capacity(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            path = dict(path="smoke", test="smoke", phases="run", points="none")
            rows = [("E1", "smoke", "1"), ("E1", "smoke", "2")]

            def probe(attempt, config, selected, _env, _output):
                evidence = attempt / "raw"
                evidence.write_text("fixture")
                return dict(config=config, path=selected["path"], phases=["run"], ok=True,
                            unsupported=None, evidence={str(evidence): P.digest(evidence)})

            with mock.patch.object(P, "run_probe", probe), \
                    mock.patch.object(P, "requirements", return_value=[("E1", path)]), \
                    mock.patch.object(S, "prepare") as prepare, \
                    mock.patch.dict(os.environ, {"FSCMP_MAX_ATTEMPTS": "3"}):
                P.gate(rows, root, root, probe, lambda _: {})
                self.assertEqual(prepare.call_args.args[2], 7)
                self.assertEqual(prepare.call_args.kwargs["counts"]["smoke_probes"], 1)
                P.gate(rows, root, root, probe, lambda _: {})
                self.assertEqual(prepare.call_args.args[2], 6)
                self.assertEqual(prepare.call_args.kwargs["counts"]["smoke_probes"], 0)

    def test_context_archives_sources_generated_configs_command_and_environment(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            output = root / "output"
            Preflight().environment_fixture(output)
            runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "version\n", ""))
            with mock.patch.object(P.shutil, "which", return_value=str(output / "fake-tool")):
                environment = P.environment(output, runner)
            env_file = root / "environment.json"
            S.write_json(env_file, environment)
            source = root / "run"
            source.mkdir()
            with mock.patch.dict(os.environ, {"FSCMP_ENVIRONMENT_FILE": str(env_file)}), \
                    mock.patch.object(S, "archive_root", return_value=root / "archives"):
                S.context(source, "E1", "T1-sample", "run", "7")
            self.assertTrue((source / "evidence/harness/run-qemu.sh").is_file())
            self.assertTrue((source / "evidence/harness/serial-session.py").is_file())
            self.assertTrue((source / "evidence/harness/fs-compare-workload.c").is_file())
            self.assertEqual(len(list((source / "evidence/configs").iterdir())), 4)
            self.assertEqual(S.load_json(source / "evidence/command.json")["command"][-2:],
                             ["--points", "7"])
            self.assertEqual(S.load_json(source / "evidence/environment.json"), environment)

    def test_capacity_same_and_separate_filesystems_parallel_repetitions_retry_and_smoke(self):
        paths = dict(output="/out", temp="/temp", archive="/archive")
        separate = S.estimate(paths, 4, 2 * 3 * 2 + 5, 100, 200,
                              lambda path: (path, 1000 * S.GIB))
        shared = S.estimate(paths, 4, 17, 100, 200, lambda _path: ("same", 1000 * S.GIB))
        self.assertEqual(shared["same"]["estimate"], sum(row["estimate"] for row in separate.values()))
        self.assertEqual(shared["same"]["required"],
                         max((shared["same"]["estimate"] * 6 + 4) // 5, 5 * S.GIB))
        one = S.estimate(paths, 1, 17, 100, 200, lambda path: (path, 1000 * S.GIB))
        self.assertGreater(separate["/out"]["estimate"], one["/out"]["estimate"])
        self.assertEqual(separate["/archive"]["estimate"], one["/archive"]["estimate"])
        self.assertGreater(S.estimate(paths, 4, 18, 100, 200,
                           lambda path: (path, 1000 * S.GIB))["/archive"]["estimate"],
                           separate["/archive"]["estimate"])
        for key, value in (("jobs", 0), ("attempts", -1), ("rootfs", 0), ("limit", 0)):
            options = dict(jobs=1, attempts=1, rootfs=1, limit=1)
            options[key] = value
            with self.assertRaises(ValueError):
                S.estimate(paths, **options)

    def test_capacity_records_deficits_rechecks_and_credits_idempotently(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "capacity.json"
            model = dict(paths=dict(output=temporary, temp=temporary, archive=temporary),
                         jobs=2, attempts=10, rootfs=100, log_limit=200, completed=[])
            free = 1000 * S.GIB
            with mock.patch.object(S, "filesystem", side_effect=lambda _path: ("same", free)):
                S.capacity(path, model)
                free = 1
                with self.assertRaises(OSError) as raised:
                    S.capacity(path)
                self.assertEqual(raised.exception.errno, errno.ENOSPC)
                self.assertEqual(S.load_json(path)["filesystems"]["same"]["free"], 1)
                self.assertFalse((Path(temporary) / "deleted.log").exists())
                with mock.patch.dict(os.environ, {"FSCMP_CAPACITY_FILE": str(path)}):
                    S.credit(Path(temporary) / "run")
                    S.credit(Path(temporary) / "run")
                free = 1000 * S.GIB
                self.assertEqual(S.capacity(path)["remaining_attempts"], 9)
            for value in ("relative", "/tmp/archive", "/dev/shm/archive"):
                with self.assertRaises(ValueError):
                    S.persistent(value)

    def test_rootfs_listing_size_includes_metadata_and_rejects_empty_listing(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0,
            "drwxr-xr-x 0/0 0 2026-01-01 root\n-rwxr-xr-x 0/0 123 2026-01-01 root/tool\n", ""))
        self.assertEqual(S.unpacked_size(Path("/output"), runner), 123 + 2 * 65536)
        runner.return_value.stdout = ""
        with self.assertRaises(ValueError):
            S.unpacked_size(Path("/output"), runner)

    def archive_fixture(self, root):
        source = root / "run"
        (source / "build/rootfs").mkdir(parents=True)
        for name, data in {"host.log": b"raw\n", "empty.log": b"",
                           "build/tool.log": b"build raw\n", "build/events.jsonl": b"{}\n",
                           "build/rootfs/payload": b"unpacked",
                           "sdcard.img": b"image"}.items():
            (source / name).write_bytes(data)
            os.utime(source / name, ns=(1320000000123456789, 1320000000123456789))
        (source / "link").symlink_to("host.log")
        os.link(source / "host.log", source / "hardlink")
        os.mkfifo(source / "fifo")
        return source

    def test_archive_roundtrip_all_members_hash_size_mtime_type_and_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = self.archive_fixture(root)
            original = S.inventory(source)
            receipt = S.archive_attempt(source, root / "archives")
            self.assertEqual(S.verify_archive(receipt["archive"], receipt["manifest_sha256"]), original)
            self.assertEqual((source / "host.log").read_bytes(), b"raw\n")
            self.assertEqual((source / "empty.log").stat().st_size, 0)
            self.assertEqual((source / "host.log").stat().st_mtime_ns, 1320000000123456789)
            self.assertEqual((source / "build/tool.log").read_bytes(), b"build raw\n")
            self.assertEqual((source / "build/events.jsonl").read_bytes(), b"{}\n")
            self.assertFalse((source / "sdcard.img").exists())
            self.assertFalse((source / "build/rootfs/payload").exists())
            S.archive_attempt(source, root / "archives")
            self.assertTrue(S.load_json(source / S.STATE)["cleaned"])

    def test_archive_preserves_and_verifies_hardlink_relations(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = self.archive_fixture(root)
            os.link(source / "empty.log", source / "empty-twin")
            receipt = S.archive_attempt(source, root / "archives")
            manifest = S.verify_archive(receipt["archive"], receipt["manifest_sha256"])
            rows = {row["path"]: row for row in manifest["entries"]}
            self.assertEqual(rows["host.log"]["type"], "hardlink")
            self.assertEqual(rows["host.log"]["link"], "hardlink")
            with tarfile.open(receipt["archive"]) as archive:
                self.assertTrue(archive.getmember("host.log").islnk())
                self.assertEqual(archive.extractfile("host.log").read(), b"raw\n")
                self.assertTrue(archive.getmember("empty.log").islnk())
                self.assertEqual(archive.extractfile("empty.log").read(), b"")
                archive.extractall(root / "restored", members=[
                    archive.getmember("hardlink"), archive.getmember("host.log")], filter="data")
            self.assertEqual((root / "restored/host.log").stat().st_ino,
                             (root / "restored/hardlink").stat().st_ino)
            (source / "host.log").unlink()
            (source / "host.log").write_bytes(b"raw\n")
            os.utime(source / "host.log", ns=(1320000000123456789, 1320000000123456789))
            with self.assertRaisesRegex(ValueError, "source changed"):
                S.archive_attempt(source, root / "archives")

    def test_hardlink_cleanup_can_remove_canonical_payload_but_preserves_log(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = self.archive_fixture(root)
            os.link(source / "build/rootfs/payload", source / "build/rootfs/z.log")
            S.archive_attempt(source, root / "archives")
            self.assertEqual((source / "build/rootfs/z.log").read_bytes(), b"unpacked")
            S.archive_attempt(source, root / "archives")

    def test_hardlink_canonical_order_is_shared_for_nested_and_sibling_paths(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = self.archive_fixture(root)
            (source / "build/a").mkdir()
            (source / "build/a/item.log").write_bytes(b"linked log\n")
            os.link(source / "build/a/item.log", source / "build/a.log")
            manifest = S.inventory(source)
            S.verify_source(source, manifest, cleaned=True)
            receipt = S.archive_attempt(source, root / "archives")
            S.verify_source(source, S.verify_archive(receipt["archive"]), cleaned=True)
            S.archive_attempt(source, root / "archives")
            self.assertEqual((source / "build/a.log").stat().st_ino,
                             (source / "build/a/item.log").stat().st_ino)

    def test_archive_verification_failure_enospc_and_resume_preserve_sources_and_partials(self):
        for error in (ValueError("corrupt"), OSError(errno.ENOSPC, "full"), KeyboardInterrupt()):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary, \
                    mock.patch.dict(os.environ, {}, clear=True):
                root = Path(temporary)
                source = self.archive_fixture(root)
                original = S.inventory(source)
                with mock.patch.object(S, "verify_archive", side_effect=error):
                    with self.assertRaises(type(error)):
                        S.archive_attempt(source, root / "archives")
                self.assertEqual(S.inventory(source), original)
                self.assertFalse(S.load_json(source / S.STATE)["complete"])
                partials = list((root / "archives").glob("*.partial"))
                self.assertEqual(len(partials), 1)
                S.archive_attempt(source, root / "archives")
                self.assertTrue(partials[0].exists())

    def test_archive_creation_enospc_and_changed_source_never_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = self.archive_fixture(root)
            with mock.patch.object(S.tarfile, "open", side_effect=OSError(errno.ENOSPC, "full")):
                with self.assertRaises(OSError):
                    S.archive_attempt(source, root / "archives")
            self.assertTrue((source / "sdcard.img").exists())
            original_verify = S.verify_archive

            def change(*args):
                result = original_verify(*args)
                (source / "host.log").write_text("changed")
                return result

            with mock.patch.object(S, "verify_archive", side_effect=change):
                with self.assertRaisesRegex(ValueError, "source changed"):
                    S.archive_attempt(source, root / "archives")
            with self.assertRaisesRegex(ValueError, "source changed"):
                S.archive_attempt(source, root / "archives")
            self.assertTrue((source / "build/rootfs/payload").exists())
            with self.assertRaises(ValueError):
                S.archive_attempt(source, source / "nested")

    def test_corrupted_payload_and_member_set_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = self.archive_fixture(root)
            receipt = S.archive_attempt(source, root / "archives")
            path = receipt["archive"]
            with tarfile.open(path, "r:gz") as archive:
                members = [(member, archive.extractfile(member).read() if member.isfile() else None)
                           for member in archive.getmembers()]
            with tarfile.open(path, "w:gz") as archive:
                for member, data in members:
                    if member.name == "hardlink":
                        data = b"bad\n"
                    archive.addfile(member, io.BytesIO(data) if data is not None else None)
            with self.assertRaisesRegex(ValueError, "payload mismatch"):
                S.verify_archive(path, receipt["manifest_sha256"])
            with self.assertRaises(ValueError):
                S.archive_attempt(source, root / "archives")
            self.assertEqual((source / "host.log").read_bytes(), b"raw\n")

    def test_log_limit_watcher_fails_without_truncation(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            self.assertIsNone(S.logs_over_limit(source, 4))
            (source / "host.log").write_bytes(b"0123456789")
            parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
            try:
                result = subprocess.run([sys.executable, str(V2 / "storage.py"), "watch",
                                         str(source), str(parent.pid)],
                                        env=dict(os.environ, FSCMP_LOG_LIMIT_BYTES="4"),
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(parent.wait(timeout=5), -signal.SIGTERM)
            finally:
                if parent.poll() is None:
                    parent.terminate()
                    parent.wait()
            self.assertEqual((source / "host.log").read_bytes(), b"0123456789")
            self.assertEqual(S.load_json(source / "log-limit.json")["total"], 10)

    def test_every_attempt_is_archived_and_late_scan_and_unreaped_guards(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            for label, status, test in (("success", 0, "smoke"), ("failed", 1, "T1"),
                                        ("abort", 143, "smoke"), ("smoke", 0, "smoke"),
                                        ("excluded", 1, "smoke"), ("cut", 0, "T3")):
                source = root / label
                fixture(source, test)
                M.finalize(source, test, status)
                with mock.patch.object(S, "archive_root", return_value=root / "archives"):
                    self.assertTrue(S.finish(source, test, status)["complete"])
            source = root / "late"
            fixture(source)
            M.finalize(source, "smoke", 0)
            launcher = root / "launcher"
            launcher.write_text("qemu-system-aarch64: fatal after marker\n")
            with mock.patch.object(S, "archive_root", return_value=root / "archives"):
                S.finish(source, "smoke", 0, launcher)
            self.assertNotEqual(M.published(source / "summary.csv")["status"], "ok")
            self.assertIn("fatal after marker", (source / "errors.txt").read_text())
            source = root / "unreaped"
            fixture(source, reaped=False)
            with self.assertRaisesRegex(ValueError, "not proven reaped"):
                S.finish(source, "smoke", 1)
            self.assertFalse((source / S.STATE).exists())

    def test_cap_exceeded_and_incomplete_archive_cannot_publish_success(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = root / "limit"
            fixture(source)
            M.finalize(source, "smoke", 0)
            original = (source / "qemu-run.log").read_bytes()
            with mock.patch.object(S, "archive_root", return_value=root / "archives"), \
                    mock.patch.dict(os.environ, {"FSCMP_LOG_LIMIT_BYTES": "1"}):
                S.finish(source, "smoke", 0)
            self.assertNotEqual(M.published(source / "summary.csv")["status"], "ok")
            self.assertEqual((source / "qemu-run.log").read_bytes(), original)
            self.assertIn("log size cap", (source / "errors.txt").read_text())
            S.write_json(source / S.STATE, dict(complete=False))
            self.assertIsNone(M.published(source / "summary.csv"))
            self.assertTrue((source / "qemu-run.log").exists())


class Preflight(unittest.TestCase):
    def test_matrix_locks_before_shared_preflight_or_plan_read(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            matrix = root / "runs/same"
            matrix.mkdir(parents=True)
            (matrix / ".v2").write_text("fs-compare-v2/1\n")
            plan = root / "plan.tsv"
            plan.write_text("E1\tsmoke\t1\n")
            binary = root / "python3"
            marker = root / "gate-called"
            binary.write_text(
                f"#!{sys.executable}\nimport os,sys\nfrom pathlib import Path\n"
                f"if sys.argv[2] == 'gate': Path({str(marker)!r}).touch(); sys.exit(1)\n"
                f"os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])\n")
            binary.chmod(0o755)
            environment = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"])
            environment.pop("FS_COMPARE_V2_DRIVER", None)
            with (matrix / ".driver.lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                result = subprocess.run(
                    [str(V2 / "fs-compare-matrix.sh"), "--matrix-id", "same",
                     "--runs-dir", str(root / "runs"), str(plan)],
                    env=environment, capture_output=True, text=True, timeout=15)
            self.assertFalse(marker.exists(), "competing run reached the shared preflight")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("already running", result.stderr)

    def test_registry_covers_dispatch_recovery_selection_and_planned_pairs(self):
        paths, configs, variants = P.registry()
        self.assertEqual(len(configs), 20)
        for config, test, _ in P.generated("all", 1):
            P.validate(config, test)
        for invalid in (("E99", "T1"), ("P999", "T3"), ("E1", "not-a-path")):
            with self.assertRaises(ValueError):
                P.validate(*invalid)
        required = P.requirements([("P001", "T1", "7")])
        keys = {(config, row["path"]) for config, row in required}
        self.assertTrue(all((config, row["path"]) in keys for config in configs for row in paths))
        self.assertIn(("P001", "T1"), keys)
        self.assertIn(("E1", "T1-sample-selected"), keys)
        self.assertTrue(all(row["phases"] == "run,verify" for _, row in required
                            if row["test"] in ("T2", "T3")))
        for config, variant in variants.items():
            self.assertEqual((config, "T6") in keys, variant["tests"] == "std+T6")
        self.assertTrue(all((config, "smoke") in keys for config in variants))

    def test_repetitions_and_legacy_plan_are_distinct_from_attempts(self):
        rows = P.generated("phase2", 3)
        self.assertNotIn("smoke", {row[1] for row in P.generated("all", 3)})
        self.assertEqual([row for row in rows if row[:2] == ("P001", "T3")],
                         [("P001", "T3", str(number)) for number in (1, 2, 3)])
        for count in (0, -1):
            with self.assertRaises(ValueError):
                P.generated("all", count)
        with tempfile.TemporaryDirectory() as temporary:
            plan = Path(temporary) / "plan"
            original = "# fixed repetitions\nE1\tT1-sample\t7\nE1\tT1-sample\t42\n"
            plan.write_text(original)
            self.assertEqual(P.read_plan(plan), [("E1", "T1-sample", "7"), ("E1", "T1-sample", "42")])
            self.assertEqual(plan.read_text(), original)
            for bad in ("", "E1\tT1\n", "E1\tT1\t0\n", "E1\tT1\t1\nE1\tT1\t1\n"):
                plan.write_text(bad)
                with self.assertRaises(ValueError):
                    P.read_plan(plan)
        result = subprocess.run([str(V2 / "fs-compare-matrix.sh"), "--generate-plan"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({line.split("\t")[2] for line in result.stdout.splitlines()}, {"1", "2", "3"})

    def environment_fixture(self, directory):
        files = {
            ".config": (V2 / "fs-compare.buildroot.fragment").read_text(),
            "build/linux-custom/.config": (V2 / "fs-compare.fragment").read_text(),
            "build/linux-custom/include/config/kernel.release": "6.12-fixture\n",
            "build/busybox-1/.config": "CONFIG_CHATTR=y\nCONFIG_BB_SYSCTL=y\n",
            **{f"images/{name}": "fixture" for name in
               ("Image", "bcm2710-rpi-3-b.dtb", "rootfs.squashfs", "sdcard.img")},
            **{f"fs-compare/{name}": "fixture" for name in
               ("replay-log", "replay-log.provenance", "fs-compare-workload")},
            **{name: "#!/bin/sh\nexit 0\n" for name in
               ("host/bin/unsquashfs", "host/bin/mksquashfs", "host/sbin/sfdisk", "fake-tool")},
        }
        for name, content in files.items():
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
            target.chmod(0o755)

    def test_environment_uses_real_configs_hashes_versions_and_fails_before_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.environment_fixture(directory)
            runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "fixture version\n", ""))
            with mock.patch.object(P.shutil, "which", return_value=str(directory / "fake-tool")), \
                    mock.patch.dict(os.environ, {}, clear=True):
                env = P.environment(directory, runner)
                self.assertEqual(env["kernel_release"], "6.12-fixture")
                self.assertIn(str(directory / "build/linux-custom/.config"), env["files"])
                self.assertIn("version", env["tools"]["qemu"])
                with mock.patch.object(P.shutil, "which", return_value=None):
                    with self.assertRaisesRegex(ValueError, "host tool missing"):
                        P.environment(directory, runner)
                runner.return_value = subprocess.CompletedProcess([], 1, "", "bad version")
                with self.assertRaisesRegex(ValueError, "version probe failed"):
                    P.environment(directory, runner)
                runner.side_effect = subprocess.TimeoutExpired("tool", 15)
                with self.assertRaises(subprocess.TimeoutExpired):
                    P.environment(directory, runner)
                for relative in ("build/linux-custom/.config", "build/busybox-1/.config", ".config"):
                    original = (directory / relative).read_text()
                    (directory / relative).write_text("CONFIG_BLK_DEV_LOOP=m\n")
                    with self.assertRaisesRegex(ValueError, "built-in config missing"):
                        P.environment(directory, runner)
                    (directory / relative).write_text(original)
                (directory / "images/Image").unlink()
                runner.side_effect = None
                runner.return_value = subprocess.CompletedProcess([], 0, "version\n", "")
                with self.assertRaises(FileNotFoundError):
                    P.environment(directory, runner)
            self.assertFalse((directory / "run").exists())

    def test_launcher_tools_and_boot_environment_invalidate_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.environment_fixture(directory)
            fdtput = directory / "host/bin/fdtput"
            fdtput.write_text("first")
            fdtput.chmod(0o755)
            runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "version\n", ""))
            with mock.patch.object(P.shutil, "which", return_value=str(directory / "fake-tool")), \
                    mock.patch.dict(os.environ, {}, clear=True):
                baseline = P.identity(P.environment(directory, runner), [])
                for key in ("ROOT_DEVICE", "ROOT_FSTYPE", "TMPDIR", "BASH_ENV", "LD_PRELOAD"):
                    with mock.patch.dict(os.environ, {key: "changed"}):
                        self.assertNotEqual(P.identity(P.environment(directory, runner), []),
                                            baseline, key)
                fdtput.write_text("changed")
                self.assertNotEqual(P.identity(P.environment(directory, runner), []), baseline)
                self.assertIn("fdtput", P.environment(directory, runner)["tools"])
                fdtput.unlink()
                self.assertEqual(P.environment(directory, runner)["tools"]["fdtput"]["path"],
                                 str(directory / "fake-tool"))
                with mock.patch.object(P.shutil, "which", return_value=None):
                    with self.assertRaisesRegex(ValueError, "host tool missing"):
                        P.environment(directory, runner)

    def test_exact_unsupported_only_and_negative_controls(self):
        signatures = {
            "P012": "EXT4-fs (loop0): can't mount with journal_async_commit in data=ordered mode",
            "P085": "mkfs.btrfs: unrecognized option '--enable-simple-quota'",
            "P101": "BTRFS error (device loop0): cannot disable free-space-tree",
            "P133": "cryptsetup: Option --iv-large-sectors is not allowed with luksFormat action.",
        }
        for config, line in signatures.items():
            records = [{"text": line, "expected": False}]
            self.assertEqual(P.unsupported(config, records, line, 1), [line])
            self.assertIsNone(P.unsupported("P001", records, line, 1))
            self.assertIsNone(P.unsupported(config, records, line, 137))
            for error in ("timeout", "ENOSPC", "No space left on device", "EIO", "I/O error",
                          "Kernel panic", "environment_error", "tool_version_error"):
                self.assertIsNone(P.unsupported(config, records, line + "\n" + error, 1))
            self.assertIsNone(P.unsupported(config, records + [{"text": "unrelated failure"}], line, 1))
            self.assertIsNone(P.unsupported(config, [{"text": line, "expected": True}], line, 1))
            self.assertIsNone(P.unsupported(config, [], "", 1))

    def test_gate_coverage_reuse_hash_changes_errors_and_all_excluded(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = {"path": "T3", "test": "T3", "phases": "run,verify", "points": "none"}
            required = [("E1", path)]
            env = {"kernel_release": "fixture", "files": {"kernel": "first"}}
            calls = []

            def probe(attempt, config, selected, _env, _output):
                calls.append(config)
                evidence = attempt / "evidence"
                evidence.write_text("raw fixture")
                return dict(config=config, path=selected["path"], test=selected["test"],
                            phases=["run", "verify"], ok=True, child_status=0, run=str(attempt),
                            evidence={str(evidence): P.digest(evidence)}, unsupported=None)

            inspect = lambda _output: env
            rows = [("E1", "T3", "7")]
            with mock.patch.object(P, "requirements", return_value=required):
                P.gate(rows, directory, directory, probe, inspect)
                P.gate(rows, directory, directory, probe, inspect)
                self.assertEqual(len(calls), 1)
                approved = directory / "approved.json"
                P.write_json(approved, env)
                P.gate(rows, directory, directory, probe, inspect, expected_environment=approved)
                with self.assertRaisesRegex(ValueError, "approved manifest"):
                    P.gate(rows, directory, directory, probe,
                           lambda _output: dict(env, tools={"qemu": {"version": "changed"}}),
                           expected_environment=approved)
                self.assertEqual(len(calls), 1)
                self.assertEqual((directory / "effective-plan.tsv").read_bytes(), P.plan_bytes(rows))
                cert = P.load_json(directory / "smoke-coverage.json")
                fingerprint = cert["identity"]
                self.assertFalse(P.covered({**cert, "probes": []}, fingerprint, required))
                cert["probes"][0]["phases"] = ["run"]
                self.assertFalse(P.covered(cert, fingerprint, required))
                env["files"]["kernel"] = "changed"
                P.gate(rows, directory, directory, probe, inspect)
                self.assertEqual(len(calls), 2)
                cert = P.load_json(directory / "smoke-coverage.json")
                Path(next(iter(cert["probes"][0]["evidence"]))).write_text("changed raw log")
                P.gate(rows, directory, directory, probe, inspect)
                self.assertEqual(len(calls), 3)
                P.gate([("E1", "T3", "8")], directory, directory, probe, inspect)
                self.assertEqual(len(calls), 4)

                def fail_probe(*args):
                    return dict(probe(*args), ok=False)

                with self.assertRaisesRegex(ValueError, "main run not started"):
                    P.gate(rows, directory / "failed", directory, fail_probe, inspect)
                with self.assertRaisesRegex(ValueError, "environment missing"):
                    P.gate(rows, directory / "missing", directory, probe,
                           mock.Mock(side_effect=ValueError("environment missing")))

                def exclude(*args):
                    return dict(probe(*args), ok=False, unsupported=["known unsupported"])

                with self.assertRaisesRegex(ValueError, "nothing to run"):
                    P.gate(rows, directory / "excluded", directory, exclude, inspect)
                self.assertEqual((directory / "excluded/effective-plan.tsv").read_bytes(), b"")
                self.assertEqual(len(P.load_json(directory / "excluded/excluded-options.json")["options"]), 1)

    def test_probe_provenance_and_late_error_are_not_confused(self):
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "qemu-run.log"
            log.write_text("msd.fscmp: environment_dm_target=error            v1.5.0\n"
                           "msd.fscmp: environment_ok kernel=fixture\n"
                           "msd.fscmp: finished\nKernel panic: fixture\n")
            records = M.aggregate_errors([("run", log)], "smoke")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["category"], "kernel-fatal")

    def test_known_unsupported_allows_only_evidenced_abort_sigterm(self):
        line = "mkfs.btrfs: unrecognized option '--enable-simple-quota'"
        phase = dict(reaped=True, mode="abort", error=None, returncode=0,
                     fallback=["SIGTERM"], stop_pid=123)
        diagnostic = "qemu-system-aarch64: terminating on signal 15 from pid 123 (python3)"

        def records(state, message=diagnostic):
            return [{"category": "diagnostic", "phase": "run", "text": line},
                    {"category": "process", "phase": "run",
                     "text": "phase status: " + json.dumps(state)},
                    {"category": "qemu", "phase": "run", "text": message}]

        self.assertEqual(P.unsupported("P085", records(phase), line + "\n" + diagnostic, 1), [line])
        for changes in ({"error": "timeout"}, {"fallback": ["SIGTERM", "SIGKILL"]},
                        {"stop_pid": 999}, {"reaped": False}, {"mode": "normal"},
                        {"returncode": -9}):
            self.assertIsNone(P.unsupported("P085", records(dict(phase, **changes)), line, 1))
        self.assertIsNone(P.unsupported("P085", records(phase, diagnostic.replace("15", "9")), line, 1))

    def test_guest_environment_probe_normal_missing_module_kernel_tool_and_empty_cases(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binaries = root / "bin"
            binaries.mkdir()
            proc = root / "proc"
            proc.mkdir()
            filesystems = "ext4\nf2fs\nbtrfs\n"
            (proc / "filesystems").write_text(filesystems)
            mount = "/dev/mapper/msd-data /data btrfs rw,noatime,nodev,nosuid,compress=zstd:3 0 0\n"
            (proc / "mounts").write_text(mount)
            tools = ("uname", "dmsetup", "mkfs.ext4", "mkfs.f2fs", "mkfs.btrfs", "btrfs",
                     "cryptsetup", "integritysetup", "e2fsck", "fsck.f2fs", "fscryptctl")
            for name in tools:
                script = binaries / name
                script.write_text(
                    f"#!{sys.executable}\nimport os,sys\n"
                    f"name={name!r}\n"
                    "if os.environ.get('FAIL_TOOL') == name: sys.exit(1)\n"
                    "if os.environ.get('EMPTY_TOOL') == name: sys.exit(0)\n"
                    "if name == 'uname': print(os.environ.get('KERNEL','fixture'))\n"
                    "elif name == 'dmsetup' and sys.argv[1] == 'targets':\n"
                    " print(os.environ.get('TARGETS','log-writes v1.0.0\\nsnapshot v1.0.0\\n"
                    "crypt v1.0.0\\nintegrity v1.0.0\\nerror v1.5.0'))\n"
                    "elif name == 'dmsetup': print(os.environ.get('OUTER_UUID','CRYPT-LUKS2-fixture'))\n"
                    "elif name == 'cryptsetup' and sys.argv[1] == 'status':\n"
                    " print(os.environ.get('OUTER_STATUS','  type: LUKS2'))\n"
                    "elif name == 'btrfs' and sys.argv[1] == 'inspect-internal':\n"
                    " print(os.environ.get('OUTER_SUPER','csum_type 1 (xxhash64)'))\n"
                    "elif name == 'btrfs' and sys.argv[1] == 'filesystem':\n"
                    " print(os.environ.get('OUTER_USAGE','Data,DUP: Size:1\\nMetadata,DUP: Size:1'))\n"
                    "else: print('fixture version 1')\n")
                script.chmod(0o755)
            environment = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"])
            command = ["sh", str(V2 / "fs-compare-probe"), "fixture", str(proc)]
            result = subprocess.run(command, env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("environment_ok kernel=fixture", result.stdout)
            self.assertIn("outer_data_ok schema=luks2-btrfs/1", result.stdout)
            for changes, reason in (
                    ({"OUTER_UUID": ""}, "mapper"),
                    ({"OUTER_UUID": "CRYPT-PLAIN-fixture"}, "mapper"),
                    ({"OUTER_STATUS": ""}, "luks2"),
                    ({"OUTER_STATUS": "type: LUKS1"}, "luks2"),
                    ({"OUTER_SUPER": ""}, "checksum"),
                    ({"OUTER_SUPER": "csum_type 0 (crc32c)"}, "checksum"),
                    ({"OUTER_USAGE": ""}, "profile=Data"),
                    ({"OUTER_USAGE": "Metadata,DUP: Size:1"}, "profile=Data"),
                    ({"OUTER_USAGE": "Data,SINGLE: Size:1\nMetadata,DUP: Size:1"}, "profile=Data"),
                    ({"OUTER_USAGE": "Data,DUP: Size:1"}, "profile=Metadata"),
                    ({"OUTER_USAGE": "Data,DUP: Size:1\nMetadata,SINGLE: Size:1"}, "profile=Metadata"),
                    ({"FAIL_TOOL": "cryptsetup"}, "luks2"),
                    ({"FAIL_TOOL": "dmsetup"}, "mapper"),
                    ({"FAIL_TOOL": "btrfs"}, "checksum")):
                with self.subTest(outer=changes):
                    result = subprocess.run(command, env=dict(environment, **changes),
                                            capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("environment_error_outer_data_" + reason, result.stdout)
                    self.assertNotIn("outer_data_ok", result.stdout)
                    self.assertNotIn("environment_ok", result.stdout)
            for content, reason in (
                    ("", "mount"), (mount + mount, "mount"),
                    (mount.replace("btrfs", "ext4"), "filesystem"),
                    *((mount.replace(option, "wrong"), "option=" + option)
                      for option in ("noatime", "nodev", "nosuid", "compress=zstd:3")),
                    *((mount.replace("," + option, ""), "option=" + option)
                      for option in ("noatime", "nodev", "nosuid", "compress=zstd:3"))):
                with self.subTest(mount=content):
                    (proc / "mounts").write_text(content)
                    result = subprocess.run(command, env=environment, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("environment_error_outer_data_" + reason, result.stdout)
            (proc / "mounts").write_text(mount)
            for changes, reason in (({"KERNEL": "wrong"}, "kernel="),
                                    ({"TARGETS": "log-writes v1.0.0"}, "dm_target=snapshot"),
                                    ({"TARGETS": ""}, "dm_target="),
                                    ({"FAIL_TOOL": "mkfs.f2fs"}, "version=f2fs-mkfs"),
                                    ({"EMPTY_TOOL": "mkfs.f2fs"}, "version=f2fs-mkfs"),
                                    ({"TARGETS": "snapshot v1.0.0"}, "dm_target=log-writes")):
                result = subprocess.run(command, env=dict(environment, **changes),
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("environment_error_" + reason, result.stdout)
                self.assertNotIn("environment_ok", result.stdout)
            for content in ("ext4\nbtrfs\n", ""):
                (proc / "filesystems").write_text(content)
                result = subprocess.run(command, env=environment, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("environment_error_filesystem=", result.stdout)

    def test_outer_data_probe_precedes_run_and_verify_directories(self):
        guest = (V2 / "fs-compare-guest").read_text()
        start = guest.index('"${SCRIPT_DIR}/fs-compare-probe"')
        fragment = guest[start:guest.index("\nmake_keyfiles()", start)]
        fragment = fragment.replace("/dev/console", "/dev/stdout")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probe = root / "fs-compare-probe"
            probe.write_text("#!/bin/sh\necho 'msd.fscmp: error=environment_error_outer_data_mapper'\nexit 1\n")
            probe.chmod(0o755)
            for phase in ("run", "verify"):
                env = dict(os.environ, SCRIPT_DIR=str(root), EXPECTED_KERNEL="fixture",
                           phase=phase, RUNS_DIR=str(root / "runs"),
                           RUN_PATH=str(root / "runs/case"),
                           MOUNTPOINT=str(root / "mount"), REPLAY_MOUNT=str(root / "replay"))
                result = subprocess.run(["sh", "-c", 'fail() { echo "$*"; exit 1; };\n' + fragment],
                                        env=env, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("environment_error_outer_data_mapper", result.stdout)
                self.assertFalse((root / "runs").exists())
                self.assertFalse((root / "mount").exists())


class LightSmoke(unittest.TestCase):
    def test_t1_negative_final_manifest_control(self):
        guest = (V2 / "fs-compare-guest").read_text()

        def function(name, opening="{", closing="}"):
            body = guest.split(f"\n{name}()\n{opening}\n", 1)[1].split(f"\n{closing}\n", 1)[0]
            return f"{name}()\n{opening}\n{body}\n{closing}\n"

        negative_dispatch = guest.split('\n\t\tnegative_control=no\n', 1)[1].split(
            '\n\t\tif [ "$mount_ok" = yes ]; then', 1)[0]
        script = (function("check_manifest_at_point") + function("check_t1_manifest")
                  + function("check_t1_negative_manifest", "(", ")")
                  + function("validate_t1_negative_final")
                  + '\nconsole() { echo "$*" >&2; }\n'
                  + 'fail() { console "error=$*"; exit 1; }\n'
                  + 'RUN_PATH=$1\nREPLAY_WORKLOAD_ROOT=$1\nTEST=T1-negative-final\n'
                  + 'tab=$(printf "\\t")\n'
                  + 'entry=147\nmanifest_limit=1\nmount_ok=yes\nfsck_status=0\n'
                  + 'result="$(check_manifest_at_point "$entry" "$manifest_limit" "$mount_ok")"\n'
                  + 'IFS="$tab" read -r ack_count manifest_ok expected_file <<EOF\n$result\nEOF\n'
                  + '[ "${point_entry+x}" != x ]\n'
                  + 'printf "%s\\n" "$result"\n'
                  + 'if [ "$2" = broken ]; then check_t1_manifest() { '
                  + 'ack_count=1; manifest_ok=yes; manifest_hash_mismatch=no; }; fi\n'
                  + 'negative_control=no\n' + negative_dispatch + '\n'
                  + 'echo "control=$negative_control"\n'
                  + 'validate_t1_negative_final\n')
        digest = M.hashlib.sha256(b"data").hexdigest()
        sentinel = ".t1-negative-sentinel"
        sentinel_data = b"sentinel"
        sentinel_hash = M.hashlib.sha256(sentinel_data).hexdigest()
        sentinel_row = f"{sentinel}\t{sentinel_hash}\tnegative-sentinel\tnot_mapped\t0\n"
        w1 = f"1\tW1/file\t{digest}\t0\t1\tw1\n"
        sentinel_invalid = "t1_negative_sentinel_invalid"
        manifest_invalid = "t1_negative_sentinel_manifest_invalid"
        for case, markers, files, manifest, control in [
            ("normal", w1, {"W1/file": b"data"}, "yes", "yes"),
            ("all_unsynced_lost", w1, {}, "no", "yes"),
            ("some_unsynced_remain", w1 + f"2\tW1/other\t{digest}\t0\t1\tw1-other\n",
             {"W1/file": b"data"}, "no", "yes"),
            ("empty", "", {}, "yes", "yes"),
            ("sentinel_missing", w1, {"W1/file": b"data"}, "yes", sentinel_invalid),
            ("sentinel_corrupt", w1, {"W1/file": b"data", sentinel: b"corrupt"}, "yes", sentinel_invalid),
            ("sentinel_manifest_missing", w1, {"W1/file": b"data"}, "yes", manifest_invalid),
            ("sentinel_manifest_empty", w1, {"W1/file": b"data"}, "yes", manifest_invalid),
            ("sentinel_manifest_bad_hash", w1, {"W1/file": b"data"}, "yes", manifest_invalid),
            ("sentinel_manifest_wrong_path", w1, {"W1/file": b"data"}, "yes", manifest_invalid),
            ("sentinel_manifest_no_newline", w1, {"W1/file": b"data"}, "yes", manifest_invalid),
            ("sentinel_manifest_no_newline_missing", w1, {"W1/file": b"data"}, "yes", manifest_invalid),
            ("sentinel_manifest_no_newline_corrupt", w1,
             {"W1/file": b"data", sentinel: b"corrupt"}, "yes", manifest_invalid),
            ("w1_lost_w2_present", w1 + f"2\tW2/target.dat\t{digest}\t1\t1\tw2\n",
             {"W2/target.dat": b"data"}, "no", "yes"),
            ("w1_lost_w3_present", w1 + f"2\tW3/append.log\t{digest}\t1\t1\tw3\n",
             {"W3/append.log": b"data"}, "no", "yes"),
            ("w1_lost_w4_present", w1 + f"2\tW4/file\t{digest}\t1\t1\tw4\n",
             {"W4/file": b"data"}, "no", "yes"),
            ("altered", f"1\tW1/file\t{'f' * 64}\t0\t1\tw1\n",
             {"W1/file": b"data"}, "no", "yes"),
            ("broken", w1, {"W1/file": b"data"}, "yes", "no"),
        ]:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                if case not in ("sentinel_missing", "sentinel_manifest_no_newline_missing"):
                    files.setdefault(sentinel, sentinel_data)
                for path, data in files.items():
                    (directory / path).parent.mkdir(parents=True, exist_ok=True)
                    (directory / path).write_bytes(data)
                (directory / "T1-markers.tsv").write_text(markers)
                sentinel_record = sentinel_row
                if case == "sentinel_manifest_bad_hash":
                    sentinel_record = sentinel_row.replace(sentinel_hash, "")
                elif case == "sentinel_manifest_wrong_path":
                    sentinel_record = sentinel_row.replace(sentinel, "W1/file")
                elif case.startswith("sentinel_manifest_no_newline"):
                    sentinel_record = sentinel_row.rstrip("\n")
                if case != "sentinel_manifest_missing":
                    (directory / "T1-negative-sentinel.tsv").write_text(
                        "" if case == "sentinel_manifest_empty" else sentinel_record)
                result = subprocess.run(["sh", "-eu", "-c", script, "fixture", temporary, case],
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0 if control == "yes" else 1, result.stderr)
                self.assertIn(f"\t{manifest}\t", result.stdout)
                self.assertIn(f"control={control}", result.stdout)
                self.assertEqual((directory / "T1-markers.tsv").read_text(), markers)
                for path, data in files.items():
                    self.assertEqual((directory / path).read_bytes(), data)
                control_rows = (directory / "T1-negative-expected.tsv").read_text()
                for row in control_rows.splitlines():
                    self.assertIn(row.split("\t")[0], files)
                if control.startswith("t1_negative_sentinel_"):
                    self.assertIn("error=" + control, result.stderr)
                    self.assertEqual(control_rows, "")
                if case == "normal":
                    self.assertIn("reason=hash_mismatch", result.stderr)
                    self.assertNotIn("context=recovery", result.stderr)
                    self.assertIn(digest, (directory / "T1-expected.tsv").read_text())
                    self.assertNotIn(sentinel_hash, control_rows)
                    self.assertEqual(control_rows.split("\t")[0], sentinel)
                if case not in ("sentinel_manifest_missing", "sentinel_manifest_empty"):
                    self.assertEqual((directory / "T1-negative-sentinel.tsv").read_text(), sentinel_record)
                diagnostics = [line for line in result.stderr.splitlines()
                               if line.startswith("T1_MANIFEST_FAIL")]
                recovery = [line for line in diagnostics if "context=recovery " in line]
                controls = [line for line in diagnostics if "context=negative_control " in line]
                sentinels = [line for line in diagnostics if "context=negative_sentinel " in line]
                self.assertEqual(len(diagnostics), len(recovery) + len(controls) + len(sentinels))
                self.assertEqual(bool(recovery), manifest == "no")
                self.assertEqual(bool(controls), control == "yes")
                self.assertTrue(all(" entry=147 " in line for line in diagnostics))
                log = directory / "qemu-run.log"
                log.write_text("msd.fscmp: expected_errors_begin kind=T1_replay\n"
                               + "".join(f"msd.fscmp: {line}\n" for line in diagnostics)
                               + "msd.fscmp: expected_errors_end kind=T1_replay\n")
                records = M.aggregate_errors([("run", log)], "T1-negative-final")
                self.assertEqual(len(records), len(diagnostics))
                self.assertTrue(all(row["expected"] for row in records))
                self.assertEqual([row["text"] for row in records],
                                 [f"msd.fscmp: {line}" for line in diagnostics])

    def test_t1_negative_sentinel_syncs_file_and_parent_before_recording_hash(self):
        guest = (V2 / "fs-compare-guest").read_text()
        body = guest.split("\nprepare_t1_negative_sentinel()\n{\n", 1)[1].split("\n}\n", 1)[0]
        script = ('RUN_PATH=$1; WORKLOAD_ROOT=$1/work; TEST=$2; mode=$3\n'
                  'console() { echo "$*"; }\nfail() { echo "error=$*" >&2; exit 1; }\n'
                  'fsync() { printf "%s\\n" "$1" >>"$RUN_PATH/fsync-order"; '
                  '[ -e "$1" ] || return 1; '
                  'if [ "$mode" = file_fail ] && [ -f "$1" ]; then return 1; fi; '
                  'if [ "$mode" = directory_fail ] && [ -d "$1" ]; then return 1; fi; return 0; }\n'
                  'prepare_t1_negative_sentinel() {\n' + body + '\n}\nprepare_t1_negative_sentinel\n')
        for mode in ("normal", "file_fail", "directory_fail", "ordinary"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "work").mkdir()
                result = subprocess.run(["sh", "-eu", "-c", script, "fixture", temporary,
                                         "T1" if mode == "ordinary" else "T1-negative-final", mode],
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 1 if mode.endswith("_fail") else 0, result.stderr)
                expected = root / "T1-negative-sentinel.tsv"
                if mode == "ordinary":
                    self.assertFalse((root / "fsync-order").exists())
                else:
                    order = (root / "fsync-order").read_text().splitlines()
                    self.assertEqual(order, [str(root / "work/.t1-negative-sentinel")]
                                     + ([] if mode == "file_fail" else [str(root / "work")]))
                self.assertEqual(expected.exists(), mode == "normal")
                if mode == "normal":
                    fields = expected.read_text().strip().split("\t")
                    self.assertEqual(fields[1], M.hashlib.sha256((root / "work/.t1-negative-sentinel").read_bytes()).hexdigest())

    def test_t1_negative_final_guard(self):
        guest = (V2 / "fs-compare-guest").read_text()
        body = guest.split("\nvalidate_t1_negative_final()\n{\n", 1)[1].split("\n}\n", 1)[0]
        for mount, fsck, control, expected in [
            ("yes", "0", "yes", 0), ("no", "0", "yes", 1),
            ("yes", "4", "yes", 1), ("yes", "0", "no", 1),
            ("yes", "0", "t1_negative_control_no_present_file", 1),
            ("yes", "0", "t1_negative_sentinel_invalid", 1),
        ]:
            with self.subTest(mount=mount, fsck=fsck, control=control):
                result = subprocess.run(["sh", "-eu", "-c",
                                         'fail() { echo "error=$*"; exit 1; }\n'
                                         + 'mount_ok=$1; fsck_status=$2; negative_control=$3\n' + body,
                                         "fixture", mount, fsck, control], capture_output=True)
                self.assertEqual(result.returncode, expected)
        self.assertNotIn('t1_negative_control_loss_not_detected', guest)

    def test_t1_replay_checks_full_profile_tail_not_last_fsync_marker(self):
        guest = (V2 / "fs-compare-guest").read_text()

        def function(name):
            return name + "()\n{\n" + guest.split("\n" + name + "()\n{\n", 1)[1].split("\n}\n", 1)[0] + "\n}\n"

        replay = function("replay_t1").split("\n\texpected_ack_count=", 1)[0] + "\n}\n"
        script = (function("prepare_w3_expected_file") + function("validate_w3_file") + replay
                  + '\nconsole() { :; }\ncreate_mark_map() { :; }\nwait_for_t1_log_end() { :; }\n'
                  + 'WORKLOAD=profile_query\nprofile_query() { echo "$COUNT"; }\nworkload_profile() { echo fixture; }\n'
                  + 'RUN_PATH=$1\nCOUNT=$3\nW3_RECORD_SIZE=128\nW3_SYNC_INTERVAL=50\nTEST=T1\n'
                  + 'replay_t1\n'
                  + 'prefix=$(printf "%s\\n" "$2" | awk -F - \'{ print ($4 + 0) * 128 }\')\n'
                  + 'hash=$(head -c "$prefix" "$W3_EXPECTED_FILE" | sha256sum | awk \'{ print $1 }\')\n'
                  + 'if validate_w3_file "$RUN_PATH/data.bin" "$hash" "$2"; then echo ok; '
                  + 'else echo "$w3_validation_detail"; fi\n')

        def records(count):
            return b"".join(f"{0:010d} {n:010d}\n".encode() + b"\0" + b" " * 105
                            for n in range(1, count + 1))

        cases = [
            (51, 50, records(51), "ok"),
            (51, 50, records(50), "ok"),
            (51, 50, b"", "file_shorter_than_prefix"),
            (51, 50, records(51)[:-1], "partial_record_tail"),
            (51, 50, records(51)[:-1] + b"x", "invalid_deterministic_tail"),
            (51, 50, records(52), "tail_exceeds_final_record"),
            (1000, 1000, records(1000), "ok"),
            (250, 250, records(250), "ok"),
            (250, 250, records(251), "tail_exceeds_final_record"),
        ]
        for count, synced, data, expected in cases:
            with self.subTest(count=count, expected=expected), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                marker = f"w3-record-000-{synced:04d}"
                (directory / "T1-markers.tsv").write_text(f"1\tW3/append.log\thash\t1\t1\t{marker}\n")
                (directory / "data.bin").write_bytes(data)
                result = subprocess.run(["sh", "-eu", "-c", script, "fixture", temporary,
                                         marker, str(count)], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)

    def test_probe_space_normal_zero_negative_and_error(self):
        with mock.patch.object(S, "filesystem", return_value=("device", 90)):
            self.assertEqual(P.probe_space(Path("."), ("device", 100))["used_delta_bytes"], 10)
            self.assertEqual(P.probe_space(Path("."), ("device", 90))["used_delta_bytes"], 0)
            self.assertEqual(P.probe_space(Path("."), ("device", 80))["used_delta_bytes"], -10)
            with self.assertRaisesRegex(ValueError, "filesystem changed"):
                P.probe_space(Path("."), ("other", 100))
        with mock.patch.object(S, "filesystem", side_effect=OSError("unavailable")):
            with self.assertRaises(OSError):
                P.probe_space(Path("."), ("device", 100))

    def test_profile_normal_empty_invalid_and_environment_isolation(self):
        profile = P.smoke_profile
        data = profile.load()
        self.assertEqual(profile.logical_bytes(data), 84352)
        self.assertIn("SMOKE_W3_RECORDS=51", profile.render("shell"))
        self.assertIn("#define SMOKE_W4_BYTES 65536U", profile.render("header"))
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "profile.json"
            for content in ("", "{}", json.dumps(dict(data, w3_records=50)),
                            json.dumps(dict(data, w1_files=True)),
                            json.dumps(dict(data, unknown=1)),
                            json.dumps(dict(data, archive_mode="full"))):
                path.write_text(content)
                with self.assertRaises(ValueError):
                    profile.load(path)
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                with profile.context():
                    self.assertEqual(S.log_limit(), 8388608)
                    raise RuntimeError("failed probe")
            self.assertNotIn("FSCMP_SMOKE", os.environ)
            self.assertEqual(S.log_limit(), 268435456)

    def test_private_workload_preserves_sync_rename_tail_and_exact_small_w4(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "smoke-profile.h").write_text(P.smoke_profile.render("header"))
            binary = root / "workload"
            subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-std=c11",
                            f"-I{root}", str(V2 / "fs-compare-workload.c"), "-lcrypto", "-o", str(binary)],
                           capture_output=True, text=True, check=True)
            for size, files, updates, records, large in (("smoke", 2, 2, 51, 65536),
                                                        ("t1-reduced", 50, 25, 250, 8388608),
                                                        ("full", 200, 100, 1000, 33554432)):
                work = root / size
                work.mkdir()
                manifest = root / f"{size}.tsv"
                result = subprocess.run([str(binary), "workload", str(work), str(manifest), "-",
                                         "--workload-size", size], capture_output=True, text=True,
                                        timeout=30, check=True)
                self.assertIn(f"W3_records={records}", result.stdout)
                query = subprocess.run([str(binary), "w3-records", size],
                                       capture_output=True, text=True, check=True)
                self.assertEqual(query.stdout.strip(), str(records))
                self.assertEqual(len(list((work / "W1").iterdir())), files)
                self.assertEqual((work / "W2/target.dat").stat().st_size, 2048)
                self.assertEqual((work / "W3/append.log").stat().st_size, records * 128)
                self.assertEqual((work / "W4/large.bin").stat().st_size, large)
                with manifest.open() as stream:
                    rows = list(csv.DictReader(stream, delimiter="\t"))
                self.assertEqual(sum(row["event"] == "atomic_update" for row in rows), updates)
                self.assertEqual(sum(row["event"] == "batch_fsync" for row in rows), records // 50)
            for arguments in ([], ["workload", str(root / "bad"), str(root / "bad.tsv"), "-",
                                    "--workload-size", "unknown"]):
                self.assertNotEqual(subprocess.run([str(binary), *arguments], capture_output=True).returncode, 0)

    def test_shared_evidence_images_hash_only_metadata_dedup_and_corruption(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = Storage().archive_fixture(root)
            image = P.digest(source / "sdcard.img")
            with P.smoke_profile.context():
                state = S.archive_attempt(source, root / "archives")
            manifest = S.verify_archive(state["archive"], state["manifest_sha256"])
            entries = {row["path"]: row for row in manifest["entries"]}
            self.assertEqual(entries["sdcard.img"]["sha256"], image)
            self.assertEqual(entries["host.log"]["type"], "hardlink")
            self.assertEqual(entries["link"]["link"], "host.log")
            self.assertEqual(entries["fifo"]["type"], "fifo")
            self.assertFalse((root / "archives/objects" / image).exists())
            with tarfile.open(state["archive"]) as archive:
                self.assertEqual(archive.getnames(), [S.MANIFEST])
            S.verify_source(source, manifest, cleaned=True)
            self.assertFalse((source / "sdcard.img").exists())
            self.assertTrue((source / "host.log").exists())
            count = len(list((root / "archives/objects").iterdir()))
            second = Storage().archive_fixture(root / "second")
            with P.smoke_profile.context():
                S.archive_attempt(second, root / "archives")
            self.assertEqual(len(list((root / "archives/objects").iterdir())), count)
            payload = root / "archives/objects" / entries["build/rootfs/payload"]["sha256"]
            original = payload.read_bytes()
            payload.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                S.verify_archive(state["archive"], state["manifest_sha256"])
            payload.write_bytes(original)
            payload.unlink()
            with self.assertRaises(ValueError):
                S.archive_attempt(source, root / "archives")

    def test_shared_archive_failure_and_cleanup_resume_fail_closed(self):
        import smoke_storage
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            source = Storage().archive_fixture(root)
            with P.smoke_profile.context(), mock.patch.object(smoke_storage, "store", side_effect=OSError(errno.ENOSPC, "full")):
                with self.assertRaises(OSError):
                    S.archive_attempt(source, root / "archives")
            self.assertTrue((source / "sdcard.img").exists())
            self.assertFalse(S.load_json(source / S.STATE)["complete"])
            with mock.patch.object(S, "cleanup_payload", side_effect=OSError("cleanup interrupted")):
                with self.assertRaises(OSError):
                    S.archive_attempt(source, root / "archives")
            self.assertTrue(S.load_json(source / S.STATE)["complete"])
            self.assertTrue((source / "sdcard.img").exists())
            S.archive_attempt(source, root / "archives")
            self.assertTrue(S.load_json(source / S.STATE)["cleaned"])

    def test_capacity_light_mixed_and_credit_preserves_normal_reservations(self):
        paths = dict(output="/out", temp="/temp", archive="/archive")
        probe = lambda _: ("same", 100000 * S.GIB)
        normal = S.estimate(paths, 1, 851, S.GIB, 268435456, probe)["same"]["required"]
        light = S.estimate(paths, 1, 851, S.GIB, 268435456, probe, smoke=851)["same"]["required"]
        mixed = S.estimate(paths, 1, 852, S.GIB, 268435456, probe, smoke=851)["same"]["required"]
        self.assertLess(light, 100 * S.GIB)
        self.assertGreater(normal, 8000 * S.GIB)
        self.assertGreater(mixed, light + 8 * S.GIB)
        with self.assertRaises(ValueError):
            S.estimate(paths, 1, 1, 1, 1, probe, smoke=2)

    def test_profile_missing_wrong_phase_and_stale_logical_count_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = f"msd.fscmp: SMOKE_PROFILE sha256={P.smoke_profile.fingerprint()}\n"
            for phase in ("run", "verify"):
                (root / f"qemu-{phase}.log").write_text(marker)
            self.assertTrue(P.profile_evidence("smoke", root, ["run", "verify"], marker))
            self.assertFalse(P.profile_evidence("T5", root, ["run"], marker))
            self.assertFalse(P.profile_evidence("T7", root, ["run"], marker + "T7_FINISHED filesystem=ext4 bytes=4294967296"))
            (root / "qemu-verify.log").write_text("")
            self.assertFalse(P.profile_evidence("smoke", root, ["run", "verify"], marker))

    def test_partial_coverage_resume_and_smoke_only_does_not_reserve_main(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            path = dict(path="smoke", test="smoke", phases="run", points="none")
            calls = []
            fail = True

            def probe(attempt, config, selected, _env, _output):
                calls.append(config)
                evidence = attempt / config
                evidence.write_text(config)
                return dict(config=config, path=selected["path"], phases=["run"],
                            ok=not (fail and config == "E2"), unsupported=None,
                            evidence={str(evidence): P.digest(evidence)})

            with mock.patch.object(P, "requirements", return_value=[("E1", path), ("E2", path)]), \
                    mock.patch.object(P, "run_probe", probe), mock.patch.object(S, "prepare") as prepare:
                rows = [("E1", "smoke", "1")]
                with self.assertRaisesRegex(ValueError, "smoke failed"):
                    P.gate(rows, root, root, probe, lambda _: {}, parameters={"smoke_only": True})
                self.assertEqual(prepare.call_args.kwargs["counts"]["remaining_main_attempts"], 0)
                fail = False
                P.gate(rows, root, root, probe, lambda _: {}, parameters={"smoke_only": True})
                self.assertEqual(calls, ["E1", "E2", "E2"])


if __name__ == "__main__":
    from parallel_tests import ParallelComparison, ParallelPlatforms, ParallelResources, ParallelReuse, ParallelRunner
    from timing_judge_tests import EvidenceContracts, OfflineJudgement, TimingContracts
    from review_tests import ReviewCreationSignals, ReviewMatrix, ReviewPreflight, ReviewTools
    from seed_tests import SeedContracts, SeedSerial
    unittest.main(verbosity=2)
