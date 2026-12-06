"""PR4A host fixtures: clocks, offline judgement and immutable text evidence."""

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from __main__ import M, P, S, V2, fixture
import evidence as E
import judge as J
import timing as T


@contextmanager
def collector(source):
    trace = T.trace_directory(source)
    process = subprocess.Popen([sys.executable, str(V2 / "timing.py"), str(trace),
                                "--owner", str(os.getpid())],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    address = process.stdout.readline().strip()
    if not address:
        raise AssertionError(process.stderr.read())
    try:
        with mock.patch.dict(os.environ, FSCMP_TIMING_SOCKET=address):
            yield process, trace
    finally:
        if process.poll() is None:
            if not (trace / "receipt.json").exists():
                T.close(source)
            process.wait(timeout=10)
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()


class TimingContracts(unittest.TestCase):
    def test_storage_resumes_after_collector_socket_disappears(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            fixture(source)
            trace = T.trace_directory(source)
            trace.mkdir(parents=True)
            endpoint = trace / "endpoint.json"
            endpoint.write_text(json.dumps(dict(socket=str(Path(temporary) / "gone.sock"))))
            endpoint.chmod(0o600)
            (trace / "events.jsonl").write_text("interrupted journal\n")
            with mock.patch.object(S, "archive_root", return_value=Path(temporary) / "archives"):
                state = S.finish(source, "smoke", 0)
            self.assertTrue(Path(state["archive"]).is_file())
            self.assertEqual((trace / "events.jsonl").read_text(), "interrupted journal\n")

    def test_verify_exposes_ready_before_recovery_finishes(self):
        session = SimpleNamespace(text=b"Enter PIN:\nmsd.fscmp: capture-ready\n",
                                  auth=1, serial_eof=False)
        progress = M.serial_progress(session, "verify")
        self.assertIn(b"msd.fscmp: capture-ready\n", progress)
        self.assertNotIn(b"recovery_finished", progress)
        guest = (V2 / "fs-compare-guest").read_text()
        dispatch = guest[guest.index("dispatch()\n"):]
        self.assertLess(dispatch.index('console "capture-ready"'), dispatch.index("verify_recovery"))

    def test_real_bash_notifier_and_startup_use_the_resident_collector(self):
        text = (V2 / "fs-compare.sh").read_text()
        notifier = re.search(r"timing_mark\(\)\n\{.*?\n\}", text, re.S)[0]
        startup = text[text.index("timing_owner=$PPID"):
                       text.index("export FSCMP_TIMING_PARENT=attempt") + len("export FSCMP_TIMING_PARENT=attempt")]
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            source.mkdir()
            program = ("set -euo pipefail\n" + notifier + "\n" + startup
                       + '\nclock_pid=$FSCMP_CLOCK_PID\n'
                       + 'timing_mark begin clone clone\n'
                       + 'timing_mark end clone ok\n'
                       + 'timing_mark end attempt ok\n'
                       + 'python3 -c \'import sys,timing; timing.close(sys.argv[1])\' "$RUNS_ROOT/$RUN_ID"\n'
                       + 'wait "$clock_pid"\n')
            environment = dict(os.environ, SCRIPT_DIR=str(V2), RUNS_ROOT=temporary, RUN_ID="trial",
                               PYTHONPATH=str(V2))
            result = subprocess.run(["bash"], input=program, env=environment,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads((T.trace_directory(source) / "timing.json").read_text())
            self.assertEqual([row["id"] for row in value["spans"]], ["attempt", "clone"])
            self.assertEqual(value["spans"][1]["parent"], "attempt")

    def test_telemetry_failure_cannot_prevent_reaping_proof(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            command = [sys.executable, "-c", "print('msd.fscmp: finished')"]
            with mock.patch.object(T, "end", side_effect=OSError("collector unavailable")):
                with self.assertRaises(OSError):
                    M.supervise(source, "run", "smoke", command, timeout=2, grace=0.1)
            proof = json.loads((source / "phase-run.json").read_text())
            self.assertTrue(proof["reaped"])
            self.assertEqual(proof["returncode"], 0)

    def test_unfinished_shell_child_is_bounded_by_capture_end(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            source.mkdir()
            with collector(source) as (process, trace):
                for event in ["begin\tattempt\tattempt\thost\n", "begin\trootfs\trootfs\thost\n",
                              "end\tattempt\tfailed\thost\n"]:
                    process.stdin.write(event)
                    process.stdin.flush()
                    self.assertEqual(process.stdout.readline(), "ok\n")
                T.close(source)
                process.wait(timeout=10)
                parent, child = json.loads((trace / "timing.json").read_text())["spans"]
                self.assertEqual(child["parent"], parent["id"])
                self.assertEqual(child["end_ns"], parent["end_ns"])
                self.assertEqual(child["status"], "incomplete")

    def test_collector_native_and_shell_share_clock_and_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            source.mkdir()
            with collector(source) as (process, trace):
                process.stdin.write("begin\trootfs\trootfs\thost\n")
                process.stdin.flush()
                self.assertEqual(process.stdout.readline(), "ok\n")
                with T.span("save", "archive"):
                    with T.span("hash", "payload"):
                        pass
                process.stdin.write("end\trootfs\tok\thost\n")
                process.stdin.flush()
                self.assertEqual(process.stdout.readline(), "ok\n")
                T.close(source, "a" * 64)
                process.wait(timeout=10)
                value = json.loads((trace / "timing.json").read_text())
                receipt = json.loads((trace / "receipt.json").read_text())
                self.assertEqual(value["schema"], T.SCHEMA)
                self.assertEqual(len(value["spans"]), 3)
                self.assertEqual(receipt["manifest_sha256"], "a" * 64)
                self.assertEqual(receipt["timing_sha256"], E.file_hash(trace / "timing.json"))
                self.assertEqual(list(source.iterdir()), [])

    def test_empty_incomplete_interrupted_and_wall_clock_reverse(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.object(T.time, "time_ns", return_value=-100), \
                    mock.patch.object(T.time, "monotonic_ns", return_value=1000):
                clock = T.Collector(root)
                clock.started_ns = 0
                clock.event(dict(action="begin", id="parent", stage="save", monotonic_ns=10))
                clock.event(dict(action="begin", id="child", stage="hash", parent="parent", monotonic_ns=20))
                clock.event(dict(action="end", id="child", status="ok", monotonic_ns=40, bytes_read=12))
                clock.event(dict(action="end", id="parent", status="ok", monotonic_ns=50))
                clock.event(dict(action="begin", id="missing", stage="cleanup", monotonic_ns=60))
                clock.finish("interrupted")
            rows = json.loads((root / "timing.json").read_text())["spans"]
            self.assertEqual(rows[0]["duration_ns"], 40)
            self.assertEqual(rows[0]["exclusive_ns"], 20)
            self.assertEqual(rows[1]["bytes_read"], 12)
            self.assertEqual(rows[2]["status"], "interrupted")
        with tempfile.TemporaryDirectory() as temporary:
            clock = T.Collector(temporary)
            clock.event(dict(action="begin", id="unfinished", stage="cleanup"))
            clock.finish("ok")
            self.assertEqual(json.loads((Path(temporary) / "timing.json").read_text())["spans"][0]["status"],
                             "incomplete")
        with tempfile.TemporaryDirectory() as temporary:
            T.Collector(temporary).finish("ok")
            self.assertEqual(json.loads((Path(temporary) / "timing.json").read_text())["spans"], [])

    def test_invalid_spans_and_byte_counts_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            clock = T.Collector(temporary)
            for message in [dict(action="begin", id="bad", stage="secret"),
                            dict(action="begin", id="../bad", stage="hash"),
                            dict(action="begin", id="bad", stage="hash", parent="absent"),
                            dict(action="begin", id="bad", stage="hash", secret="not-for-the-journal"),
                            dict(action="begin", id="bad", stage="hash", monotonic_ns=-1)]:
                with self.assertRaises(ValueError):
                    clock.event(message)
            clock.event(dict(action="begin", id="one", stage="hash"))
            with self.assertRaises(ValueError):
                clock.event(dict(action="end", id="one", status="ok", bytes_read=-1))
            clock.event(dict(action="end", id="one", status="failed"))
            with self.assertRaises(ValueError):
                clock.event(dict(action="end", id="one", status="ok"))

    def test_signals_finish_inflight_spans_without_touching_payload(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number), tempfile.TemporaryDirectory() as temporary:
                source = Path(temporary) / "trial"
                source.mkdir()
                (source / "payload").write_bytes(b"preserved")
                with collector(source) as (process, trace):
                    identifier = T.begin("workload")
                    self.assertTrue(identifier)
                    process.send_signal(number)
                    process.wait(timeout=10)
                    value = json.loads((trace / "timing.json").read_text())
                    self.assertEqual(value["status"], "interrupted")
                    self.assertEqual(value["spans"][0]["status"], "interrupted")
                    self.assertEqual((source / "payload").read_bytes(), b"preserved")

    def test_storage_unreaped_retains_payload_and_records_failed_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            fixture(source, reaped=False)
            (source / "sdcard.img").write_bytes(b"tiny fake image")
            with collector(source) as (_process, trace):
                with self.assertRaisesRegex(ValueError, "not proven reaped"):
                    S.finish(source, "smoke", 1)
                self.assertTrue((source / "sdcard.img").exists())
                self.assertFalse((source / S.STATE).exists())
                self.assertEqual(json.loads((trace / "receipt.json").read_text())["status"], "failed")


class OfflineJudgement(unittest.TestCase):
    def test_legacy_execution_failures_are_not_overridden_by_pending_ok(self):
        for mode in ("legacy", "inline"):
            for code in (130, 143, 127, -9):
                with self.subTest(mode=mode, code=code), tempfile.TemporaryDirectory() as temporary:
                    source = Path(temporary) / "trial"
                    fixture(source)
                    if mode == "inline":
                        J.capture(source, "smoke", 0)
                    M.finalize(source, "smoke", code)
                    report = J.adjudicate(source, E.inventory(source)["sha256"],
                                          Path(temporary) / "out", "current")
                    self.assertEqual(report["verdict"], "fail")
                    self.assertEqual(report["result"]["driver_status"], code)

    def test_ambiguous_legacy_exit_one_is_not_assumed_to_be_a_judgement(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            fixture(source)
            M.finalize(source, "smoke", 1)
            report = J.adjudicate(source, E.inventory(source)["sha256"],
                                  Path(temporary) / "out", "current")
            self.assertEqual(report["verdict"], "unknown")

    def test_dot_prefixed_run_id_and_traversal_rejection(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / ".trial"
            fixture(source)
            J.capture(source, "smoke", 0, "deferred")
            report = J.adjudicate(source, E.inventory(source)["sha256"], root / "out")
            self.assertEqual(report["verdict"], "pass")
            self.assertEqual(report["run_id"], ".trial")
            for index, invalid in enumerate((".", "..", "../trial", "a/b")):
                pending = source / "summary.pending.csv"
                text = pending.read_text()
                pending.write_text(text.replace(".trial", invalid))
                report = J.adjudicate(source, E.inventory(source)["sha256"], root / f"bad-{index}")
                self.assertEqual(report["verdict"], "unknown")
                pending.write_text(text)

    def test_json_evidence_wrong_types_exit_unknown(self):
        for name, payload in [("phase-run.json", []), ("phase-run.json", None),
                              ("capture.json", []), ("capture-completion.json", []),
                              ("result.json", [])]:
            with self.subTest(name=name, payload=payload), tempfile.TemporaryDirectory() as temporary:
                source = Path(temporary) / "trial"
                fixture(source)
                M.finalize(source, "smoke", 0)
                (source / name).write_text(json.dumps(payload))
                result = subprocess.run([sys.executable, str(V2 / "judge.py"), "--input", str(source),
                                         "--expect-sha256", E.inventory(source)["sha256"],
                                         "--ruleset", "current", "--output", str(Path(temporary) / "out")],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_deferred_single_propagates_storage_log_limit_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def child(command, environment, log):
                source = root / "trial"
                fixture(source)
                J.capture(source, "smoke", 0, "deferred")
                (source / "host.log").write_text("x" * 2048)
                return SimpleNamespace(returncode=0)
            with mock.patch.dict(os.environ, {"QEMU_LOG_DIR": str(root)}, clear=True), \
                    mock.patch.object(sys, "argv", ["preflight.py", "single", "E1", "smoke",
                                                    "trial", "--judgement", "deferred"]), \
                    mock.patch.object(P, "gate", return_value=(None, {"kernel_release": "fixture"})), \
                    mock.patch.object(S, "check_capacity"), mock.patch.object(S, "run_child", side_effect=child), \
                    mock.patch.object(S, "log_limit", return_value=1024), \
                    mock.patch.object(S, "archive_root", return_value=root / "archives"):
                self.assertNotEqual(P.main(), 0)
            self.assertEqual(json.loads((root / "trial" / "capture-completion.json").read_text())["driver_status"], 1)

    def test_deferred_single_preserves_start_failure_without_completion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.dict(os.environ, {"QEMU_LOG_DIR": str(root)}, clear=True), \
                    mock.patch.object(sys, "argv", ["preflight.py", "single", "E1", "smoke",
                                                    "trial", "--judgement", "deferred"]), \
                    mock.patch.object(P, "gate", return_value=(None, {"kernel_release": "fixture"})), \
                    mock.patch.object(S, "check_capacity"), \
                    mock.patch.object(S, "run_child", return_value=SimpleNamespace(returncode=127)), \
                    mock.patch.object(S, "archive_root", return_value=root / "archives"):
                self.assertEqual(P.main(), 127)
            self.assertFalse((root / "trial" / "capture-completion.json").exists())

    def test_legacy_judgement_failure_is_not_an_execution_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            fixture(source)
            with mock.patch.object(M, "aggregate_errors", return_value=[
                    dict(file="host.log", line=1, phase="host", category="diagnostic",
                         expected=False, text="old rule false positive")]):
                M.finalize(source, "smoke", 0)
            M.finalize(source, "smoke", 1, rescan=True)
            expected = E.inventory(source)["sha256"]
            report = J.adjudicate(source, expected, Path(temporary) / "out", "current")
            self.assertEqual(report["verdict"], "pass")
            self.assertEqual(report["previous_status"], "fail:final_judge")
            proof = json.loads((source / "phase-run.json").read_text())
            proof["reaped"] = False
            M.write_json(source / "phase-run.json", proof)
            report = J.adjudicate(source, E.inventory(source)["sha256"], Path(temporary) / "failed", "current")
            self.assertEqual(report["verdict"], "fail")

    def test_failed_capture_metadata_cannot_fall_back_to_inline_judgement(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            fixture(source)
            (source / ".judgement").write_text("deferred\n")
            self.assertEqual(M.finalize(source, "smoke", 1)["status"], "unjudged")
            self.assertFalse((source / "result.json").exists())
            self.assertFalse((source / "summary.csv").exists())

    def test_deferred_storage_and_offline_pass_do_not_publish_or_mutate_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "trial"
            fixture(source)
            J.capture(source, "smoke", 0, "deferred")
            self.assertEqual(M.finalize(source, "smoke", 0)["status"], "unjudged")
            self.assertFalse((source / "result.json").exists())
            self.assertFalse((source / "summary.csv").exists())
            self.assertIsNone(M.published(source / "summary.csv"))
            (source / "sdcard.img").write_bytes(b"tiny fake image")
            with collector(source) as (process, trace), \
                    mock.patch.object(S, "archive_root", return_value=root / "archives"):
                state = S.finish(source, "smoke", 0)
                process.wait(timeout=10)
                self.assertFalse((source / "sdcard.img").exists())
                before = E.inventory(source)
                with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("offline launched a process")), \
                        mock.patch("socket.socket", side_effect=AssertionError("offline contacted a socket")):
                    report = J.adjudicate(source, before["sha256"], root / "judged")
                self.assertEqual(report["schema"], J.SCHEMA)
                self.assertEqual(report["verdict"], "pass")
                self.assertEqual(E.inventory(source), before)
                self.assertEqual(json.loads((trace / "receipt.json").read_text())["manifest_sha256"],
                                 state["manifest_sha256"])
                archive = Path(state["archive"])
                report = J.adjudicate(archive, E.file_hash(archive), root / "archive-judged")
                self.assertEqual(report["verdict"], "pass")

    def test_readonly_source_fail_missing_and_old_rules_are_explicit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "trial"
            fixture(source, text="msd.fscmp: finished\nfatal host error\n")
            J.capture(source, "smoke", 1, "deferred")
            for path in source.iterdir():
                path.chmod(0o400)
            source.chmod(0o500)
            try:
                before = E.inventory(source)
                report = J.adjudicate(source, before["sha256"], root / "fail")
                self.assertEqual(report["verdict"], "fail")
                self.assertEqual(E.inventory(source), before)
            finally:
                source.chmod(0o700)
                for path in source.iterdir():
                    path.chmod(0o600)
            (source / "qemu-run.log").unlink()
            report = J.adjudicate(source, E.inventory(source)["sha256"], root / "missing")
            self.assertEqual(report["verdict"], "unknown")
            (source / "capture.json").unlink()
            with self.assertRaisesRegex(ValueError, "recorded rules"):
                J.adjudicate(source, E.inventory(source)["sha256"], root / "legacy")
            report = J.adjudicate(source, E.inventory(source)["sha256"], root / "legacy", "current")
            self.assertEqual(report["verdict"], "unknown")

    def test_empty_tampered_unknown_schema_and_output_alias(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "trial"
            source.mkdir()
            report = J.adjudicate(source, E.inventory(source)["sha256"], root / "empty", "current")
            self.assertEqual(report["verdict"], "unknown")
            fixture(source)
            J.capture(source, "smoke", 0)
            original = E.inventory(source)["sha256"]
            (source / "host.log").write_text("changed")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                J.adjudicate(source, original, root / "bad")
            with self.assertRaises(ValueError):
                J.adjudicate(source, E.inventory(source)["sha256"], source / "inside")
            with self.assertRaises(FileExistsError):
                J.adjudicate(source, E.inventory(source)["sha256"], root / "empty")
            (source / "phase-run.json").write_text('{"schema":"unknown"}')
            report = J.adjudicate(source, E.inventory(source)["sha256"], root / "schema")
            self.assertEqual(report["verdict"], "unknown")
            (source / "capture.json").write_text('{"schema":"fs-compare-capture/0"}')
            with self.assertRaisesRegex(ValueError, "unknown capture schema"):
                J.adjudicate(source, E.inventory(source)["sha256"], root / "old-schema")

    def test_legacy_text_adapter_does_not_execute_harness(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "trial"
            fixture(source)
            M.finalize(source, "smoke", 0)
            archive = root / "legacy.tar.gz"
            with tarfile.open(archive, "w:gz") as stream:
                stream.add(source, arcname="old/smoke/probe")
            with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("offline execution")):
                report = J.adjudicate(archive, E.file_hash(archive), root / "judged",
                                     "current", "old/smoke/probe")
            self.assertEqual(report["verdict"], "pass")

    def test_shared_smoke_archive_objects_are_verified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "trial"
            fixture(source)
            J.capture(source, "smoke", 0, "deferred")
            (source / "sdcard.img").write_bytes(b"fake")
            (source / "build").mkdir()
            (source / "build/rootfs-fs-compare.squashfs").write_bytes(b"fake")
            with mock.patch.dict(os.environ, FSCMP_SMOKE="1"), \
                    mock.patch.object(S, "archive_root", return_value=root / "archives"):
                state = S.finish(source, "smoke", 0)
            archive = Path(state["archive"])
            report = J.adjudicate(archive, E.file_hash(archive), root / "judged")
            self.assertEqual(report["verdict"], "pass")
            next((archive.parent / "objects").iterdir()).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                J.adjudicate(archive, E.file_hash(archive), root / "bad")


class EvidenceContracts(unittest.TestCase):
    def selection(self, record, names):
        return dict(inventory_sha256=E.digest(E.canonical(record)), members=names)

    def test_text_export_preserves_bytes_and_inventory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            original = b"a,b\r\n001,1.0000000000000001\r\n"
            (source / "summary.csv").write_bytes(original)
            (source / "image").write_bytes(b"\0binary")
            record = E.inventory(source)
            result = E.export_text(record, self.selection(record, ["summary.csv"]), root / "text")
            self.assertTrue(result["complete"])
            self.assertEqual((root / "text/summary.csv").read_bytes(), original)
            self.assertEqual(E.inventory(source), record)
            self.assertIn("image", result["excluded"])
            with self.assertRaises(FileExistsError):
                E.export_text(record, self.selection(record, ["summary.csv"]), root / "text")
            with self.assertRaises(ValueError):
                E.export_text(record, self.selection(record, ["image"]), root / "binary")

    def test_archive_202_coverage_selects_exact_members_not_interrupted_attempt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "fixture.tar.gz"
            probes = []
            with tarfile.open(archive, "w:gz") as stream:
                for index in range(203):
                    name = f"attempt/smoke/probe-{index}/summary.csv"
                    payload = b"status,raw\r\nok,001\r\n" if index < 202 else b"status\r\ninterrupted\r\n"
                    member = tarfile.TarInfo(name)
                    member.size = len(payload)
                    stream.addfile(member, io.BytesIO(payload))
                    if index < 202:
                        probes.append(dict(config=f"P{index}", path="smoke", ok=True,
                                           evidence={"/work/" + name: E.digest(payload)}))
                payload = json.dumps(dict(probes=probes)).encode()
                member = tarfile.TarInfo("attempt/smoke/smoke-coverage.json")
                member.size = len(payload)
                stream.addfile(member, io.BytesIO(payload))
            record = E.inventory(archive)
            selection = E.coverage_selection(record, "attempt/smoke/smoke-coverage.json", "/work/")
            self.assertEqual(selection["coverage"]["count"], 202)
            self.assertEqual(selection["coverage"]["matched_references"], 202)
            self.assertNotIn("attempt/smoke/probe-202/summary.csv", selection["members"])
            E.export_text(record, selection, root / "public")
            self.assertEqual(len(list((root / "public").rglob("summary.csv"))), 202)
            self.assertEqual(E.inventory(archive), record)
            with self.assertRaises(ValueError):
                E.coverage_selection(record, "attempt/smoke/smoke-coverage.json", "/wrong/")

    def test_empty_changed_private_binary_and_alias_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            record = E.inventory(source)
            with self.assertRaises(ValueError):
                E.export_text(record, self.selection(record, []), root / "empty")
            for name, payload in [("secret.txt", b"pin=abcd1234"), ("binary.log", b"\xff"),
                                  ("credentials.json", b"{}")]:
                (source / name).write_bytes(payload)
                record = E.inventory(source)
                with self.assertRaises(ValueError):
                    E.export_text(record, self.selection(record, [name]), root / name)
            (source / "link").symlink_to(source / "secret.txt")
            record = E.inventory(source)
            with self.assertRaises(ValueError):
                E.export_text(record, self.selection(record, ["link"]), root / "link")
            with self.assertRaises(ValueError):
                E.export_text(record, self.selection(record, ["binary.log"]), source / "nested")
            (source / "secret.txt").write_text("changed")
            with self.assertRaises(ValueError):
                E.verify(record)

    def test_tar_traversal_duplicate_and_secret_boundary_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for names in (["../escape"], ["/absolute"], ["same", "same"]):
                archive = root / "unsafe.tar"
                with tarfile.open(archive, "w") as stream:
                    for name in names:
                        member = tarfile.TarInfo(name)
                        member.size = 1
                        stream.addfile(member, io.BytesIO(b"x"))
                with self.assertRaises(ValueError):
                    E.inventory(archive)
            payload = b"x" * (1024 * 1024 - 2) + b"\npin=abcd1234"
            self.assertTrue(E.scan(io.BytesIO(payload))["sensitive"])

    def test_failed_export_never_has_completion_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            (source / "data.csv").write_text("a\n001\n")
            record = E.inventory(source)
            with mock.patch.object(E, "verify", side_effect=[record, ValueError("changed")]):
                with self.assertRaises(ValueError):
                    E.export_text(record, self.selection(record, ["data.csv"]), root / "partial")
            self.assertFalse((root / "partial/_export.json").exists())
