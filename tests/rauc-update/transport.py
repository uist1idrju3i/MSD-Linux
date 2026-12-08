#!/usr/bin/env python3
# Host streaming checks; no successful install or slot activation.

from contextlib import contextmanager
from email.utils import formatdate
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
BINARY = os.environ.get("MSD_RAUC_NETWORK_HOST")
HOST = Path(os.environ.get("MSD_RAUC_HOST_DIR", ROOT / "output-rauc-backend/host"))


class PolicyTests(unittest.TestCase):
    def test_streaming_groups_are_handle_scoped_and_keep_cipher_policy(self):
        patch = (ROOT / "board/cardputerzero/patches/rauc/"
                 "0004-nbd-prefer-hybrid-tls-groups.patch").read_text()
        additions = "\n".join(line[1:] for line in patch.splitlines()
                              if line.startswith("+") and not line.startswith("+++"))
        self.assertIn("CURLOPT_SSL_EC_CURVES", additions)
        self.assertIn("SecP384r1MLKEM1024:X25519MLKEM768:"
                      "secp384r1:X25519:secp256r1", additions)
        for forbidden in ("CIPHER", "SSL_VERIFY", "SECLEVEL", "SSLVERSION"):
            self.assertNotIn(forbidden, additions)

    def test_group_evidence_uses_negotiated_not_supported_groups(self):
        spec = importlib.util.spec_from_file_location(
            "tls_groups", ROOT / "tests/rauc-update/tls-groups.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.negotiated("Supported groups: SecP384r1MLKEM1024\n"), [])
        self.assertEqual(module.negotiated(""), [])
        self.assertEqual(module.negotiated("SSL alert: handshake failure\n"), [])
        self.assertEqual(module.negotiated("Negotiated TLS1.3 group: SecP384r1MLKEM1024\n"),
                         ["SecP384r1MLKEM1024"])
        self.assertEqual(module.negotiated("Peer Temp Key: ECDH, secp384r1, 384 bits\n"),
                         ["secp384r1"])
        self.assertEqual(module.negotiated("* SSL connection using TLSv1.3 / "
                                          "TLS_AES_256_GCM_SHA384 / "
                                          "SecP384r1MLKEM1024 / RSASSA-PSS\n"),
                         ["SecP384r1MLKEM1024"])
        self.assertEqual(module.negotiated("* SSL connection using TLSv1.3 / "
                                          "TLS_AES_256_GCM_SHA384 / "
                                          "prime256v1 / RSASSA-PSS\n"), ["secp256r1"])
        self.assertEqual(module.negotiated("* SSL connection using TLSv1.3 / "
                                          "TLS_AES_256_GCM_SHA384 / "
                                          "x25519 / RSASSA-PSS\n"), ["X25519"])

    def test_legacy_tools_stop_before_old_writer(self):
        for name in ("openssl-cnf/guest.sh", "openssl-features/guest.sh",
                     "release-signing-qemu/guest.sh", "S97zz-s10test"):
            path = ROOT / "board/cardputerzero/tools/bench" / name
            with self.subTest(path=name):
                result = subprocess.run(["/bin/sh", str(path)], capture_output=True, text=True,
                                        timeout=3, env={"PATH": "/nonexistent"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Historical tool only", result.stderr)
                self.assertIn("現行imageでは動きません", result.stderr)
                self.assertNotIn("not found", result.stderr)


@unittest.skipUnless(BINARY, "set MSD_RAUC_NETWORK_HOST to a patched network-enabled host RAUC")
class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.root.chmod(0o755)
        spec = importlib.util.spec_from_file_location(
            "streaming_fixture", ROOT / "board/cardputerzero/tools/bench/rauc-streaming-poc.py")
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        cls.env = dict(os.environ)
        cls.env["PATH"] = str(HOST / "bin") + ":" + cls.env["PATH"]
        cls.bundle, cls.conf, cls.slots = fixture.prepare(HOST, cls.root, cls.env)
        cls.conf.write_text(cls.conf.read_text().replace(
            "check-purpose=codesign-rauc", "check-purpose=codesign").replace(
            "activate-installed=false", f"activate-installed=false\ndata-directory={cls.root}/data"))
        cls.payload = cls.bundle.read_bytes()
        cls.tls_cert = cls.root / "tls.pem"
        cls.tls_key = cls.root / "private/tls.key"
        subprocess.run([str(HOST / "bin/openssl"), "req", "-x509", "-newkey", "rsa:2048",
                        "-nodes", "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
                        "-keyout", str(cls.tls_key), "-out", str(cls.tls_cert)],
                       env=cls.env, check=True, capture_output=True)
        cls.conf.write_text(cls.conf.read_text() + f"\n[streaming]\ntls-ca={cls.tls_cert}\n")
        cls.original = cls.snapshot()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @classmethod
    def snapshot(cls):
        return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in cls.slots.iterdir()}

    def tearDown(self):
        self.assertEqual(self.original, self.snapshot(), "slot or boot state changed")
        calls = self.root / "backend-calls.log"
        if calls.exists():
            self.assertNotIn("set-primary", calls.read_text())

    @contextmanager
    def server(self, mode="range", retry_after=None, location=None, tls=False):
        events = []
        release = threading.Event()
        payload = self.payload

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                event = {"at": time.monotonic(), "range": self.headers.get("Range")}
                events.append(event)
                status, body, headers = 206, b"", {}
                if location:
                    status, headers = 302, {"Location": location}
                elif mode == "403":
                    status = 403
                elif mode == "200":
                    status, body = 200, payload
                elif mode == "rate-always" or (mode == "rate-once" and len(events) == 1):
                    status = 429
                    if retry_after is not None:
                        headers["Retry-After"] = (retry_after() if callable(retry_after)
                                                  else retry_after)
                else:
                    value = event["range"]
                    if not value or not value.startswith("bytes="):
                        status = 416
                    else:
                        start, end = map(int, value[6:].split("-"))
                        end = min(end, len(payload) - 1)
                        body = payload[start:end + 1]
                        headers["Content-Range"] = f"bytes {start}-{end}/{len(payload)}"
                event.update(status=status, bytes=len(body))
                if mode == "stall-headers":
                    release.wait(90)
                    return
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                try:
                    if mode == "stall-body":
                        self.wfile.write(body[:1])
                        self.wfile.flush()
                        release.wait(90)
                        return
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(self.tls_cert, self.tls_key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"{'https' if tls else 'http'}://127.0.0.1:{server.server_port}/bundle", events
        finally:
            release.set()
            server.shutdown()
            thread.join()
            server.server_close()

    def invoke(self, url, success, arguments=None):
        command = [BINARY, f"--conf={self.conf}", *(arguments or
                   ["info", "--output-format=json"]), url]
        result = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode == 0, success, result.stderr + result.stdout)
        if success:
            self.assertEqual(len(json.loads(result.stdout)["hash"]), 64)
        return result

    def test_stalls_are_bounded_without_activation(self):
        for mode in ("stall-headers", "stall-body"):
            with self.subTest(mode=mode), self.server(mode) as (url, events):
                started = time.monotonic()
                self.invoke(url, False)
                self.assertLess(time.monotonic() - started, 90)
                self.assertGreaterEqual(len(events), 1)
                self.assertLessEqual(len(events), 6)

    def receipt(self, scenario, events):
        path = os.environ.get("MSD_RAUC_TRANSPORT_RECEIPT")
        gaps = [b["at"] - a["at"] for a, b in zip(events, events[1:])]
        record = {"scenario": scenario, "events": events, "gaps_seconds": gaps}
        if path:
            with open(path, "a") as stream:
                stream.write(json.dumps(record) + "\n")
        print("EVENTS " + json.dumps(record), flush=True)
        print(f"{scenario}: requests={len(events)}; statuses="
              f"{[e['status'] for e in events]}; min_gap={min(gaps) if gaps else None}",
              flush=True)

    def test_range_and_https_redirect(self):
        with self.server(tls=True) as (target, target_events):
            with self.server(tls=True, location=target) as (url, source_events):
                self.invoke(url, True)
                self.assertTrue(all(e["status"] == 302 for e in source_events))
                self.assertTrue(all(e["status"] == 206 for e in target_events))
                self.receipt("https-redirect", target_events)

    def test_http_redirect_is_rejected(self):
        with self.server() as (target, target_events):
            with self.server(tls=True, location=target) as (url, events):
                self.invoke(url, False)
                self.assertTrue(events)
                self.assertTrue(all(e["status"] == 302 for e in events))
                self.assertEqual(target_events, [])
                self.receipt("http-redirect-rejected", events)

    def test_403_and_range_200_are_terminal_without_fallback(self):
        for mode in ("403", "200"):
            with self.subTest(mode=mode), self.server(mode=mode) as (url, events):
                self.invoke(url, False)
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["range"], "bytes=0-3")
                self.receipt(mode, events)

    def test_429_seconds_date_empty_and_invalid_retry_after(self):
        for header in ("2", lambda: formatdate(time.time() + 3, usegmt=True), None, "bad"):
            with self.subTest(header=header), self.server(
                    mode="rate-once", retry_after=header) as (url, events):
                self.invoke(url, True)
                gap = events[1]["at"] - events[0]["at"]
                self.assertGreaterEqual(gap, 1.9 if header == "2" or callable(header) else 0.9)
                self.assertEqual(events[0]["status"], 429)
                self.assertEqual(events[1]["range"], events[0]["range"])
                self.receipt("429-once-" + ("date" if callable(header) else str(header)), events)

    def test_429_retry_count_and_excessive_wait_fail_closed(self):
        with self.server(mode="rate-always", retry_after="1") as (url, events):
            self.invoke(url, False)
            self.assertEqual(len(events), 6)
            self.assertTrue(all(b["at"] - a["at"] >= 0.9
                                for a, b in zip(events, events[1:])))
            self.receipt("429-exhausted", events)
        with self.server(mode="rate-always", retry_after="31") as (url, events):
            self.invoke(url, False)
            self.assertEqual(len(events), 1)
            self.receipt("429-over-cap", events)

    def test_tls_wrong_ca_and_manifest_substitution_do_not_write(self):
        with self.server(tls=True) as (url, events):
            self.invoke(url, False, [
                f"--confopt=streaming:tls-ca={self.root}/wrong-ca.pem",
                "info", "--output-format=json"])
            self.assertEqual(events, [])
            self.invoke(url, True)
            result = self.invoke(url, False, [
                "--override-boot-slot=A", "install", "--require-manifest-hash=" + "f" * 64])
            self.assertIn("unexpected hash", result.stderr.lower())
            self.receipt("manifest-substitution", events)


if __name__ == "__main__":
    unittest.main(verbosity=2)
