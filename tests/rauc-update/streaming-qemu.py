#!/usr/bin/env python3
"""Host controls for the streaming QEMU meter and its private HTTPS fixture."""

import importlib.util
import csv
from http.client import IncompleteRead
import json
from pathlib import Path
import ssl
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "streaming_qemu", ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def transcript(success=True):
    def sample(t, extra):
        return (f"used_bytes=12345\nuptime_seconds={t}\nrx_bytes={1000+extra}\n"
                f"sd_write_sectors={100+extra}\n" + "".join(
                    f"p{p}_write_sectors={100+(extra if p in (3, 6, 7) else 0)}\n"
                    for p in (1, 2, 3, 5, 6, 7)))
    return ("MSD_SAMPLE_BEFORE\n" + sample(10, 0) + "MSD_SAMPLE_AFTER\n" + sample(20, 20) +
            "peak_used_bytes=23456\n" + f"MSD_UPDATE_RC={0 if success else 1}\n" +
            "MSD_BOOTSTATE_BEGIN\nversion=100\n" + f"trying={'B' if success else ''}\n" +
            "MSD_BOOTSTATE_END\nMSD_PRIMARY=A\nMSD_LOCK=free\nMSD_MOUNTS_BEGIN\n"
            "MSD_MOUNTS_END\nMSD_RESOURCES=clear\n" +
            ("slot=B\nMSD_TRYBOOT_REQUEST=0 tryboot\n" if success else
             "Check the error above and retry explicitly\n") +
            f"MSD_RUN_RC={0 if success else 1}\n")


class MeterTests(unittest.TestCase):
    def test_csv_keeps_failure_empty_and_incomplete_counts(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            M.save_rows(output, [])
            with (output / "results.csv").open() as stream:
                self.assertEqual(list(csv.DictReader(stream)), [])
            self.assertFalse(json.loads((output / "summary.json").read_text())["full"]["complete"])
            M.save_rows(output, [dict(run_id="full-1", variant="full", status="failed", error="missing samples")])
            with (output / "results.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["valid"], "0")
            self.assertIn("missing samples", rows[0]["note"])

    def test_relay_uses_fresh_connections_and_preserves_bytes_and_eof(self):
        class Echo(socketserver.BaseRequestHandler):
            def handle(self):
                while data := self.request.recv(4096):
                    self.request.sendall(data)
        relay = ROOT / "board/cardputerzero/tools/bench/rauc-streaming-relay.py"
        with socketserver.TCPServer(("127.0.0.1", 0), Echo) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
            thread.start()
            try:
                for payload in (bytes(range(256)) * 400, b"", b"another connection"):
                    reply = subprocess.run([sys.executable, str(relay), "--port", str(server.server_address[1])],
                                           input=payload, capture_output=True, timeout=10)
                    self.assertEqual(reply.returncode, 0, reply.stderr)
                    self.assertEqual(reply.stdout, payload)
            finally:
                server.shutdown()
                thread.join()
        bad = subprocess.run([sys.executable, str(relay), "--port", "0"], capture_output=True, timeout=10)
        self.assertEqual(bad.returncode, 2)

    def test_failed_calibration_time_is_not_forgotten(self):
        pilot = dict(status="passed", variant="full", boot_and_probe_seconds=100)
        self.assertFalse(M.estimate(pilot, 100, 100, 14400)["within_four_hours"])
        with self.assertRaises(ValueError):
            M.estimate(pilot, 100, 100, -1)

    def test_first_marker_wins_and_timeout_is_bounded(self):
        class Session:
            text = b"early end, later stage"
            cursor = 0
            def pump(self):
                pass
        session = Session()
        self.assertEqual(M.receive_any(session, (b"stage", b"end"), 1), b"end")
        self.assertGreater(session.cursor, 0)
        with self.assertRaises(TimeoutError):
            M.receive_any(session, (b"missing",), 0)

    def test_index_inputs_match_real_slot_names_and_corruption_preserves_size(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            disk = root / "disk.img"
            disk.write_bytes(b"".join(bytes([value]) * 4096 for value in range(8)))
            (root / "initial.squashfs").write_bytes(b"x" * 8192)
            table = dict(partitiontable=dict(partitions=[
                dict(node=str(disk) + str(number), start=index * 16, size=16)
                for index, number in enumerate((2, 3, 5, 6))]))
            with patch.object(M.subprocess, "check_output", return_value=json.dumps(table).encode()):
                M.indexes(root, disk)
            manifest = json.loads((root / "indexes.json").read_text())
            self.assertEqual(len(manifest["files"]), 8)
            for name in ("boot.0", "boot.1", "rootfs.0", "rootfs.1"):
                warm = (root / "indexes" / f"warm-{name}.bhi").read_bytes()
                corrupt = (root / "indexes" / f"corrupt-{name}.bhi").read_bytes()
                self.assertEqual(len(warm), 64)
                self.assertEqual(len(corrupt), len(warm))
                self.assertNotEqual(warm, corrupt)
                self.assertEqual(manifest["files"][f"warm-{name}.bhi"]["slot"], "slot." + name)

    def test_normal_units_and_fault(self):
        for variant in M.NORMAL:
            self.assertEqual(M.validate(transcript(), variant)["p3_write_bytes"], 20 * 512)
        for variant in ("403", "429", "200", "disconnect"):
            self.assertEqual(M.validate(transcript(False), variant)["uptime_seconds"], 10)

    def test_empty_and_missing_samples(self):
        for text in ("", "MSD_SAMPLE_BEFORE\nMSD_SAMPLE_AFTER\nMSD_UPDATE_RC=1",
                     transcript().replace("p7_write_sectors", "missing")):
            with self.subTest(text=text), self.assertRaises((ValueError, KeyError)):
                M.validate(text, "full")

    def test_duplicate_and_negative_counters(self):
        for text in (transcript().replace("MSD_SAMPLE_AFTER", "used_bytes=12345\nMSD_SAMPLE_AFTER"),
                     transcript().replace("uptime_seconds=20", "uptime_seconds=9")):
            with self.assertRaises(ValueError):
                M.validate(text, "full")

    def test_success_marker_does_not_hide_late_failure(self):
        with self.assertRaises(ValueError):
            M.validate(transcript().replace("MSD_RUN_RC=0", "MSD_RUN_RC=1"), "full")

    def test_no_activation_on_fault(self):
        for change in ("MSD_PRIMARY=B", "MSD_LOCK=held", "MSD_RESOURCES=remaining"):
            old = change.split("=")[0] + {"MSD_PRIMARY": "=A", "MSD_LOCK": "=free",
                                         "MSD_RESOURCES": "=clear"}[change.split("=")[0]]
            with self.assertRaises(ValueError):
                M.validate(transcript(False).replace(old, change), "403")
        with self.assertRaises(ValueError):
            M.validate(transcript(False) + "MSD_TRYBOOT_REQUEST=0 tryboot\n", "403")

    def test_active_slot_write_and_residual_mount_rejected(self):
        before, after = transcript().split("MSD_SAMPLE_AFTER")
        for text in (before + "MSD_SAMPLE_AFTER" + after.replace("p2_write_sectors=100", "p2_write_sectors=101"),
                     transcript().replace("MSD_MOUNTS_END", "1 2 3:4 / /run/rauc/bundle rw\nMSD_MOUNTS_END")):
            with self.assertRaises(ValueError):
                M.validate(text, "full")

    def test_cancel_requires_measured_stage_and_pending(self):
        with self.assertRaises(ValueError):
            M.validate(transcript(False), "cancel-install")
        text = transcript(False) + ("MSD_CANCEL=install; p3_now=120\n"
                                    "Cancellation pending\nUpdate cancelled at a safe boundary\n")
        M.validate(text, "cancel-install")

    def test_absent_initial_bootstate_is_not_fabricated(self):
        M.validate(transcript(False).replace("trying=\n", "MSD_BOOTSTATE=absent\n"), "403")
        with self.assertRaises(ValueError):
            M.validate(transcript().replace("trying=B", "MSD_BOOTSTATE=absent"), "full")

    def test_budget_requires_real_successful_pilot(self):
        pilot = dict(status="passed", variant="full", boot_and_probe_seconds=100)
        self.assertTrue(M.estimate(pilot, 100, 400)["within_four_hours"])
        self.assertFalse(M.estimate(pilot, 20000, 400)["within_four_hours"])
        for item in ({}, dict(pilot, status="failed"), dict(pilot, boot_and_probe_seconds=float("nan"))):
            with self.assertRaises(ValueError):
                M.estimate(item, 100, 400)

    def test_summary_separates_failed_missing_duplicate_and_nonfinite(self):
        self.assertFalse(M.summarize([])["full"]["complete"])
        metrics = M.measurements(transcript())
        row = dict(metrics, run_id="full-1", variant="full", status="passed", http_body_bytes=10)
        summary = M.summarize([row, dict(run_id="full-2", variant="full", status="failed")])
        self.assertEqual(summary["full"]["passed"], 1)
        self.assertFalse(summary["full"]["complete"])
        with self.assertRaises(ValueError):
            M.summarize([row, row])
        with self.assertRaises(ValueError):
            M.summarize([dict(row, rx_bytes=float("nan"))])


class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(cls.root / "key"), "-out", str(cls.root / "cert")],
                       check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_range_policy_faults_and_tls_are_real(self):
        path = "/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb"
        payload = b"fixture" * 3000
        context = ssl.create_default_context(cafile=self.root / "cert")
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        with M.HTTPS.serving(payload, self.root / "cert", self.root / "key") as server:
            url = f"https://127.0.0.1:{server.server_port}{path}"
            with opener.open(Request(url, headers={"Range": "bytes=3-13"}), timeout=5) as reply:
                self.assertEqual(reply.status, 206)
                self.assertEqual(reply.read(), payload[3:14])
            with opener.open(Request(url, headers={"Range": f"bytes={len(payload)-2}-{len(payload)+99}"}), timeout=5) as reply:
                self.assertEqual(reply.status, 206)
                self.assertEqual(reply.read(), payload[-2:])
            for mode in ("403", "429"):
                server.mode = mode
                with self.assertRaises(HTTPError) as caught:
                    opener.open(Request(url, headers={"Range": "bytes=3-13"}), timeout=5)
                self.assertEqual(caught.exception.code, int(mode))
                caught.exception.close()
            server.mode = "200"
            with opener.open(Request(url, headers={"Range": "bytes=3-13"}), timeout=5) as reply:
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.read(), payload)
            with self.assertRaises(URLError):
                build_opener(ProxyHandler({})).open(url, timeout=5)
            self.assertEqual(server.events[0]["body_bytes"], 11)

    def test_truncated_connection_and_invalid_range(self):
        path = "/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb"
        context = ssl.create_default_context(cafile=self.root / "cert")
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        with M.HTTPS.serving(b"x" * 16384, self.root / "cert", self.root / "key") as server:
            url = f"https://127.0.0.1:{server.server_port}{path}"
            with self.assertRaises(HTTPError) as caught:
                opener.open(url, timeout=5)
            self.assertEqual(caught.exception.code, 416)
            caught.exception.close()
            server.mode = "disconnect"
            with opener.open(Request(url, headers={"Range": "bytes=0-10000"}), timeout=5) as reply:
                with self.assertRaises(IncompleteRead):
                    reply.read()
            self.assertFalse(server.events[-1]["complete"])
            self.assertEqual(server.events[-1]["body_bytes"], 4096)

    def test_preexisting_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with self.assertRaises(FileExistsError):
                M.prepare(directory, directory)


if __name__ == "__main__":
    unittest.main()
