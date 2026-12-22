#!/usr/bin/env python3
"""Host controls for the streaming QEMU meter and its private HTTPS fixture."""

import importlib.util
import csv
from contextlib import nullcontext
from http.client import IncompleteRead
import json
import os
import queue
import selectors
import signal
from pathlib import Path
import ssl
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "streaming_qemu", ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
EXTERNAL = M.load("external_acceptance", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")


def assert_process_exited(test, pid, timeout=1):
    stat = Path(f"/proc/{pid}/stat")
    deadline = time.monotonic() + timeout
    while True:
        try:
            state = stat.read_text().rsplit(") ", 1)[1][0]
        except FileNotFoundError:
            return
        if state == "Z":
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            test.fail(f"process {pid} did not exit within {timeout}s (last state: {state})")
        time.sleep(min(0.01, remaining))


class ExternalAcceptanceTest(unittest.TestCase):
    def test_reboot_replacement_preserves_link_target_and_rejects_escaped_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            (root / "sbin").mkdir(parents=True)
            outside = Path(temporary) / "outside"
            outside.mkdir()
            busybox = outside / "reboot"
            busybox.write_text("unchanged executable")
            (root / "sbin/reboot").hardlink_to(busybox)
            EXTERNAL.replace_reboot(root)
            self.assertIn("MSD_TRYBOOT_REQUEST", (root / "sbin/reboot").read_text())
            self.assertEqual(busybox.read_text(), "unchanged executable")
            (root / "sbin/reboot").unlink()
            with self.assertRaises(FileNotFoundError):
                EXTERNAL.replace_reboot(root)
            (root / "sbin").rmdir()
            (root / "sbin").symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "escapes"):
                EXTERNAL.replace_reboot(root)
            self.assertEqual(busybox.read_text(), "unchanged executable")

    def test_image_files_reject_missing_symlinks_and_escaped_parent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            (root / "file").write_text("public CA")
            (Path(temporary) / "external").write_text("outside image")
            self.assertEqual(EXTERNAL.image_file(root, "file"), root / "file")
            (root / "link").symlink_to(root / "file")
            (root / "outside").symlink_to(Path(temporary), target_is_directory=True)
            for name in ("missing", "link", "outside/external"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    EXTERNAL.image_file(root, name)

    def test_initial_version_is_strictly_older_without_weakening_floor(self):
        self.assertEqual(EXTERNAL.initial_version("100", None), (100, 99))
        self.assertEqual(EXTERNAL.initial_version("100", 50), (100, 50))
        for version, initial in (("", None), ("00100", 99), ("1", None), ("100", 100),
                                 ("100", 101), ("100", 0), ("100", -1), ("x", None)):
            with self.subTest(version=version, initial=initial), self.assertRaises(ValueError):
                EXTERNAL.initial_version(version, initial)

    def test_partition_copy_and_comparison_reject_empty_truncated_or_mismatched_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image, payload, copied = root / "image", root / "payload", root / "copied"
            image.write_bytes(b"a" * 512 + b"b" * 512)
            entry = {"start": 1, "size": 1}
            EXTERNAL.copy_partition(image, entry, copied)
            self.assertEqual(copied.read_bytes(), b"b" * 512)
            for data, expected in ((b"b" * 512, True), (b"a", False), (b"", False), (b"b" * 513, False)):
                payload.write_bytes(data)
                self.assertEqual(EXTERNAL.matches(image, entry, payload), expected)
            with self.assertRaises(ValueError):
                EXTERNAL.copy_partition(image, {"start": 2, "size": 1}, root / "truncated")
            self.assertEqual(image.read_bytes(), b"a" * 512 + b"b" * 512)

    def test_partition_map_rejects_missing_overlapping_and_outside_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "image"
            image.write_bytes(bytes(512 * 100))
            entries = [{"node": str(image) + str(number), "start": (index + 1) * 10, "size": 5}
                       for index, number in enumerate((1, 2, 3, 5, 6, 7))]
            def check(items):
                data = {"partitiontable": {"label": "dos", "sectorsize": 512, "partitions": items}}
                with patch.object(EXTERNAL, "command", return_value=json.dumps(data)):
                    return EXTERNAL.partitions(image)
            self.assertEqual(set(check(entries)), {1, 2, 3, 5, 6, 7})
            for items in ([], entries[:-1], entries + [entries[0]],
                          entries[:-1] + [dict(entries[-1], start=10)],
                          entries[:-1] + [dict(entries[-1], start=99)]):
                with self.subTest(items=items), self.assertRaises(ValueError):
                    check(items)

    def test_kill_requires_positive_unambiguous_write_observation(self):
        with tempfile.TemporaryDirectory() as temporary:
            for output in ("", "MSD_EXTERNAL_MIDWRITE=0\n", "MSD_EXTERNAL_MIDWRITE=1\n" * 2):
                probe = EXTERNAL.Probe(Path(temporary), "cut", "A", 99, 99, "interrupt", 10)
                with patch.object(probe, "call", side_effect=["", output]), patch.object(
                        EXTERNAL.os, "killpg") as kill, self.assertRaises(ValueError):
                    probe(MagicMock(), None)
                kill.assert_not_called()
            probe = EXTERNAL.Probe(Path(temporary), "cut", "A", 99, 99, "interrupt", 10)
            session = MagicMock()
            session.process.pid = 123
            with patch.object(probe, "call", side_effect=["", "MSD_EXTERNAL_MIDWRITE=512\n"]), patch.object(
                    EXTERNAL.os, "killpg") as kill, self.assertRaises(EXTERNAL.CutComplete):
                probe(session, None)
            kill.assert_called_once_with(123, signal.SIGKILL)
            self.assertTrue(probe.cut)
            self.assertEqual(probe.receipt["status"], "injected")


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


def network_transcript(variant):
    reasons = {
        "403": "request failed (HTTP 403, Retry-After 0, limit 30s)",
        "200": "request failed (HTTP 200, Retry-After 0, limit 30s)",
        "429": "request failed: The requested URL returned error: 429 (retrying 5/5)\nrequest failed (no more retries)",
        "disconnect": "request failed: end of response with 4096 bytes missing (retrying 5/5)\nrequest failed (no more retries)",
    }
    diagnostic = f"MSD_NETWORK_FAULT_READY={variant}; p3=120; p6=100\n{reasons[variant]}\n"
    return transcript(False).replace("MSD_SAMPLE_AFTER", diagnostic + "MSD_SAMPLE_AFTER")


def adaptive_transcript():
    diagnostic = ("MSD_ADAPTIVE_LOG_BEGIN\n" + "access stats for zero chunk: count=0\n" * 2 +
                  "MSD_ADAPTIVE_LOG_END\n")
    return transcript().replace("MSD_SAMPLE_AFTER", diagnostic + "MSD_SAMPLE_AFTER")


def retry_events(variant="429", interval=3.1, baseline=0, body_seconds=0):
    if variant != "429":
        return []
    event = dict(path="/bundle", range="bytes=0-4095", mode="429", status=429,
                 fault_applied=True, retry_after=3, complete=True)
    normal = dict(event, mode="range", status=206, fault_applied=False, retry_after=None)
    origin = body_seconds * 2 + baseline
    return [dict(normal, seconds=0, response_headers_end_seconds=0, response_end_seconds=body_seconds),
            dict(normal, seconds=body_seconds + baseline, response_headers_end_seconds=body_seconds + baseline,
                 response_end_seconds=origin),
            dict(event, seconds=origin + 0.1, response_headers_end_seconds=origin + 0.2, response_end_seconds=origin + 0.2),
            dict(event, seconds=origin + 0.2 + interval, response_headers_end_seconds=origin + 0.3 + interval,
                 response_end_seconds=origin + 0.3 + interval)]


class MeterTests(unittest.TestCase):
    def test_fixture_extracts_built_rootfs_and_checks_shadow_mode(self):
        for mode in (0o600, 0o644):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                build = Path(temporary) / "build"
                tree = Path(temporary) / "root"
                shadow = tree / "etc/shadow"

                def extract(*_):
                    shadow.parent.mkdir(parents=True)
                    shadow.touch(mode=mode)
                    shadow.chmod(mode)

                with patch.object(M, "command", side_effect=extract) as command:
                    if mode == 0o600:
                        M.extract_rootfs(build, tree)
                    else:
                        with self.assertRaisesRegex(ValueError, "0600 mode of /etc/shadow"):
                            M.extract_rootfs(build, tree)
                command.assert_called_once_with(build / "host/bin/fakeroot", "--",
                                                build / "host/bin/unsquashfs", "-no-progress",
                                                "-d", tree, build / "images/rootfs.squashfs")

    def test_complete_worker_messages_include_empty_and_large_bundle_payloads(self):
        for size in (0, 1024 * 1024):
            with self.subTest(size=size):
                self.assertEqual(M.bounded_call(time.monotonic() + 5, bytes, size), bytes(size))

    def test_run_keeps_primary_error_and_records_secondary_verification_errors(self):
        cases = ((None, None, 0), (None, M.MeasurementTimeout("verification deadline"), 124),
                 (M.QemuShutdownError("quit grace"), M.MeasurementTimeout("verification deadline"), 1),
                 (M.QemuShutdownError("quit grace"), OSError("verification read"), 1),
                 (M.QemuShutdownError("quit grace"), "changed", 1),
                 (M.MeasurementTimeout("update deadline"), OSError("verification read"), 124))
        for primary, verification, status in cases:
            with self.subTest(primary=primary, verification=verification), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                root = Path(temporary)
                source, fixtures, output = root / "disk.img", root / "fixtures", root / "trial"
                fixtures.mkdir()
                source.write_bytes(b"source")
                (root / "pin").write_bytes(b"1234")
                (fixtures / "full.raucb").write_bytes(b"bundle")
                server = SimpleNamespace(lock=threading.Lock(), events=[], fault_counts={}, server_port=12345)
                session = MagicMock(text=b"")
                session.receive.side_effect = lambda *_args: setattr(session, "text", transcript().encode())
                hashes = 0

                def digest(path):
                    nonlocal hashes
                    if path == source:
                        hashes += 1
                        if hashes == 2 and verification is not None:
                            if isinstance(verification, BaseException):
                                raise verification
                            return verification
                    return "original"

                def boot(*args):
                    if primary is not None:
                        raise primary
                    args[4](session, None)
                    return 1

                def action():
                    M.run(ROOT, fixtures, source, output, "full", 5)
                    return 0

                with patch.object(M, "bounded_call", side_effect=lambda _deadline, function, *args: function(*args)), \
                        patch.object(M, "command"), patch.object(M.PRIOR, "digest", side_effect=digest), \
                        patch.object(M.HTTPS, "serving", return_value=nullcontext(server)), \
                        patch.object(M, "boot", side_effect=boot), patch.object(M, "network"), \
                        patch.object(M, "guest", return_value="p7_write_sectors=1\n"), \
                        patch.object(M, "precondition", return_value="ready"), \
                        patch.object(M, "receive_any", side_effect=lambda _session, markers, _timeout: markers[0]), \
                        patch.object(M, "main", side_effect=action):
                    self.assertEqual(M.cli(), status)
                result = json.loads((output / "result.json").read_text())
                self.assertTrue((output / "http.json").exists())
                expected = primary or verification
                self.assertEqual(result["status"], "failed" if expected else "passed")
                if expected:
                    self.assertEqual(result["error"], f"{type(expected).__name__}: {expected}")
                else:
                    self.assertNotIn("error", result)
                if primary is not None and verification is not None:
                    secondary = result["secondary_errors"]
                    self.assertEqual(len(secondary), 1)
                    self.assertEqual(secondary[0]["stage"], "source-verification")
                    self.assertIn("source snapshot changed" if verification == "changed" else str(verification),
                                  secondary[0]["error"])
                else:
                    self.assertNotIn("secondary_errors", result)

    def test_partial_worker_message_can_be_cancelled_and_deadline_bounded(self):
        script = ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu.py"
        code = f"""import importlib.util,multiprocessing.connection,os,signal,struct,sys,time,threading
spec=importlib.util.spec_from_file_location('meter', {str(script)!r})
meter=importlib.util.module_from_spec(spec)
spec.loader.exec_module(meter)
original=multiprocessing.connection.Connection.recv
def receiving(connection):
    print('RECEIVING', flush=True)
    return original(connection)
multiprocessing.connection.Connection.recv=receiving
def partial(connection, function, args):
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.write(connection.fileno(), struct.pack('!i', 65536)+b'partial')
    print('WORKER='+str(os.getpid()), flush=True)
    time.sleep(30)
meter.stage_worker=partial
try:
    meter.bounded_call(time.monotonic()+float(sys.argv[1]), len, [])
except (KeyboardInterrupt, meter.MeasurementTimeout) as error:
    print('THREADS='+str(threading.active_count()), flush=True)
    sys.exit(130 if isinstance(error, KeyboardInterrupt) else 124)
"""
        for number in (signal.SIGTERM, None):
            with self.subTest(signal=number):
                process = subprocess.Popen([sys.executable, "-c", code, "30" if number else "1"],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                worker = None
                try:
                    ready = b""
                    until = time.monotonic() + 5
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout, selectors.EVENT_READ)
                        while b"RECEIVING\n" not in ready or b"WORKER=" not in ready:
                            self.assertTrue(selector.select(max(0, until - time.monotonic())))
                            chunk = os.read(process.stdout.fileno(), 4096)
                            self.assertTrue(chunk, "owner exited before receiving a partial message")
                            ready += chunk
                    worker = int(next(line.split(b"=")[1] for line in ready.splitlines()
                                      if line.startswith(b"WORKER=")))
                    if number is not None:
                        process.send_signal(number)
                    output, error = process.communicate(timeout=4)
                    self.assertEqual(process.returncode, 130 if number else 124, error.decode())
                    self.assertIn(b"THREADS=1", output)
                    self.assertFalse(Path(f"/proc/{worker}").exists())
                finally:
                    if worker is not None:
                        try:
                            os.killpg(worker, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    try:
                        process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate(timeout=2)

    def test_cleanup_defers_but_does_not_drop_a_termination_signal(self):
        receiver, sender, process = MagicMock(), MagicMock(), MagicMock(pid=999999)
        receiver.recv.return_value = (True, None)
        process.join.side_effect = lambda *_args: os.kill(os.getpid(), signal.SIGTERM)
        context = SimpleNamespace(Pipe=lambda **_kwargs: (receiver, sender), Process=lambda **_kwargs: process)
        with patch.object(M.multiprocessing, "get_context", return_value=context), patch.object(M.os, "killpg"):
            with self.assertRaises(KeyboardInterrupt):
                M.bounded_call(time.monotonic() + 2, len, [])
        self.assertEqual(process.join.call_count, 3)
        receiver.close.assert_called_once()

    def test_cleanup_defers_a_signal_delivered_to_another_thread(self):
        receiver, sender, process = MagicMock(), MagicMock(), MagicMock(pid=999999)
        receiver.recv.return_value = (True, None)
        gate = threading.Event()

        def send_signal():
            gate.wait()
            signal.pthread_kill(threading.get_ident(), signal.SIGTERM)

        thread = threading.Thread(target=send_signal)
        thread.start()

        def joined(*_args):
            gate.set()
            thread.join()

        process.join.side_effect = joined
        context = SimpleNamespace(Pipe=lambda **_kwargs: (receiver, sender), Process=lambda **_kwargs: process)
        try:
            with patch.object(M.multiprocessing, "get_context", return_value=context), patch.object(M.os, "killpg"):
                with self.assertRaises(KeyboardInterrupt):
                    M.bounded_call(time.monotonic() + 2, len, [])
        finally:
            gate.set()
            thread.join()
        self.assertEqual(process.join.call_count, 3)

    def test_stage_interrupts_reap_worker_and_stop_its_process_group(self):
        self.check_stage_interrupts()

    def check_stage_interrupts(self, cert=None, key=None):
        script = ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu.py"
        child = ("import os,signal,sys,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                 "print(f'WORKER={os.getppid()} CHILD={os.getpid()} THREADS={sys.argv[1]} PORT={sys.argv[2]}', flush=True); "
                 "time.sleep(30)")
        code = f"""import importlib.util,signal,subprocess,sys,time,threading
from contextlib import nullcontext
from pathlib import Path
spec=importlib.util.spec_from_file_location('meter', {str(script)!r})
meter=importlib.util.module_from_spec(spec)
spec.loader.exec_module(meter)
def work():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    subprocess.run([sys.executable, '-c', {child!r}, str(threads), str(port)], check=True)
previous=signal.getsignal(signal.SIGTERM)
server=None
try:
    with meter.interruption_signals():
        context=(meter.HTTPS.serving(b'thread-live', Path({str(cert)!r}), Path({str(key)!r}))
                 if {cert is not None!r} else nullcontext())
        with context as server:
            threads=threading.active_count()
            port=server.server_address[1] if server else 0
            meter.bounded_call(time.monotonic()+float(sys.argv[1]), work)
except (KeyboardInterrupt, meter.MeasurementTimeout) as error:
    print('RESTORED='+str(signal.getsignal(signal.SIGTERM)==previous), flush=True)
    print('CLOSED='+str(server is None or server.socket.fileno()==-1), flush=True)
    sys.exit(130 if isinstance(error, KeyboardInterrupt) else 124)
"""
        for number in (signal.SIGINT, signal.SIGTERM, None):
            with self.subTest(number=number):
                process = subprocess.Popen([sys.executable, "-c", code, "2" if number is None else "30"],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                worker = None
                try:
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout, selectors.EVENT_READ)
                        self.assertTrue(selector.select(5), "worker did not start")
                        ready = os.read(process.stdout.fileno(), 4096).decode()
                    fields = dict(item.split("=") for item in ready.split())
                    worker, child_pid = int(fields["WORKER"]), int(fields["CHILD"])
                    if cert is not None:
                        self.assertGreater(int(fields["THREADS"]), 1)
                        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=cert)))
                        url = (f"https://127.0.0.1:{fields['PORT']}/uist1idrju3i/MSD-Linux/"
                               "releases/download/fixture/update.raucb")
                        with opener.open(Request(url, headers={"Range": "bytes=0-10"}), timeout=2) as response:
                            self.assertEqual(response.read(), b"thread-live")
                    if number is not None:
                        process.send_signal(number)
                    output, error = process.communicate(timeout=5)
                    self.assertEqual(process.returncode, 124 if number is None else 130, error.decode())
                    self.assertIn(b"RESTORED=True", output)
                    self.assertIn(b"CLOSED=True", output)
                    self.assertFalse(Path(f"/proc/{worker}").exists())
                    assert_process_exited(self, child_pid)
                finally:
                    if worker is not None:
                        try:
                            os.killpg(worker, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    if process.poll() is None:
                        process.kill()
                    process.communicate(timeout=5)

    def test_boot_deadline_uses_dedicated_exception_not_generic_failure(self):
        for status, error in ((124, None), (1, "TimeoutError"), (1, None)):
            with self.subTest(status=status, error=error), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)

                def supervise(*_args, **_kwargs):
                    (root / "serial.process.json").write_text(json.dumps(dict(error=error, interrupted=None)))
                    return status, 0

                with patch.object(M.BACKEND, "dtb_for"), patch.object(M.BACKEND, "environment", return_value={}), \
                        patch.object(M, "bounded_call", side_effect=lambda _deadline, function, *args: function(*args)), \
                        patch.object(M.BOOT, "supervise", side_effect=supervise):
                    with self.assertRaises(M.MeasurementTimeout if error or status == 124 else ValueError):
                        M.boot(ROOT, ROOT, root / "disk", root, None, False, 2, object())

    def test_supervisor_shutdown_grace_is_not_a_measurement_deadline(self):
        shared = M.BOOT.helpers()

        def session(process, *_args):
            value = MagicMock(text=b"MSD/Linux ready\n", auth=1)
            value.save.side_effect = lambda path: path.write_text("host-only shutdown fixture\n")
            value.close.side_effect = lambda: (process.stdout.close(), process.stderr.close())
            return value

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with patch.object(M.BOOT, "serial_helpers", return_value=SimpleNamespace(Session=session)), \
                    patch.object(M.BOOT, "login"), \
                    patch.object(M.BOOT, "inspect_data"), patch.object(M.BOOT, "helpers", return_value=shared), \
                    patch.object(shared, "qmp_quit"):
                status, _ = M.BOOT.supervise(directory / "serial.log", directory / "qmp.sock",
                    [sys.executable, "-c", "import time; time.sleep(30)"], 10, 0.05, dict(os.environ),
                    credentials=object(), fresh=False, deadline=time.monotonic() + 10, login_mode="root-dev")
            self.assertEqual(status, 1)
            result = json.loads((directory / "serial.process.json").read_text())
            self.assertEqual(result["error"], "TimeoutError")
            self.assertEqual(result["failure_phase"], "shutdown")
            self.assertTrue(result["reaped"])
            with patch.object(M.BACKEND, "dtb_for", return_value=directory / "fake.dtb"), \
                    patch.object(M.BACKEND, "environment", return_value={}), \
                    patch.object(M.BOOT, "supervise", return_value=(status, 0)):
                with self.assertRaises(M.QemuShutdownError):
                    M.boot(ROOT, ROOT, directory / "disk", directory, None, False, 10, object())

    def test_cli_uses_different_exit_codes_for_deadline_and_shutdown_failure(self):
        for error, status in ((M.MeasurementTimeout("deadline"), 124), (M.QemuShutdownError("shutdown"), 1)):
            with self.subTest(error=error), patch.object(M, "main", side_effect=error):
                self.assertEqual(M.cli(), status)

    def test_copy_is_inside_seed_and_trial_deadlines(self):
        for action in ("seed", "run"):
            with self.subTest(action=action), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                root = Path(temporary)
                marker = root / "copy-started"

                def copy(*_args):
                    marker.write_text("copy entered")
                    time.sleep(30)

                began = time.monotonic()
                with patch.object(M.BACKEND, "prepare_disk", side_effect=copy), \
                        patch.object(M, "command", side_effect=copy), patch.object(M, "boot") as boot:
                    with self.assertRaises(TimeoutError):
                        if action == "seed":
                            M.seed(ROOT, ROOT, root / "seed", 0.2)
                        else:
                            M.run(ROOT, ROOT, root / "source.img", root / "trial", "full", 0.2)
                    boot.assert_not_called()
                self.assertTrue(marker.exists())
                self.assertLess(time.monotonic() - began, 3)

    def test_process_exit_wait_rejects_a_live_process(self):
        with self.assertRaisesRegex(AssertionError, "did not exit within 0s"):
            assert_process_exited(self, os.getpid(), timeout=0)

    def test_bounded_stage_terminates_a_stalled_external_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "started"
            code = "import os,pathlib,sys,time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)"
            began = time.monotonic()
            with self.assertRaises(TimeoutError):
                M.bounded_call(began + 0.2, M.command, sys.executable, "-c", code, marker)
            self.assertTrue(marker.exists())
            self.assertLess(time.monotonic() - began, 3)
            assert_process_exited(self, int(marker.read_text()))
        self.assertEqual(M.bounded_call(time.monotonic() + 2, len, [1, 2]), 2)
        with self.assertRaises(ValueError):
            M.bounded_call(time.monotonic() + 2, int, "invalid")
        with self.assertRaises(TimeoutError):
            M.bounded_call(time.monotonic() - 1, len, [])

    def test_boot_propagates_supervisor_interrupt_after_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def supervise(*_args, **_kwargs):
                (root / "serial.process.json").write_text(json.dumps(dict(interrupted=2, reaped=True)))
                return 1, 0

            with patch.object(M.BACKEND, "dtb_for"), patch.object(M.BACKEND, "environment", return_value={}), \
                    patch.object(M, "bounded_call", side_effect=lambda _deadline, function, *args: function(*args)), \
                    patch.object(M.BOOT, "supervise", side_effect=supervise):
                with self.assertRaises(KeyboardInterrupt):
                    M.boot(ROOT, ROOT, root / "disk", root, None, False, 2, object())

    def test_retry_body_transfer_time_does_not_change_three_second_wait_verdict(self):
        text = network_transcript("429")
        for body_seconds in (0, 120):
            result = M.validate(text, "429", {"429": 2},
                                retry_events(interval=4, baseline=1, body_seconds=body_seconds))
            self.assertEqual(result["retry_after_baseline_max_seconds"], 1)
            self.assertEqual(result["retry_after_margin_seconds"], 3)
            with self.assertRaisesRegex(ValueError, "indistinguishable"):
                M.validate(text, "429", {"429": 2},
                           retry_events(interval=2, baseline=1, body_seconds=body_seconds))
        events = retry_events()
        del events[0]["response_end_seconds"]
        with self.assertRaises(ValueError):
            M.validate(text, "429", {"429": 2}, events)
        events = retry_events()
        del events[2]["response_headers_end_seconds"]
        with self.assertRaises(ValueError):
            M.validate(text, "429", {"429": 2}, events)

    def test_matrix_rejects_legacy_seed_before_pilot_or_any_qemu(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            source = root / "disk.img"
            source.write_bytes(b"legacy")
            M.record(root / "seed.json", {"disk_sha256": M.PRIOR.digest(source)})
            output = root / "matrix"
            with patch.object(M, "run") as run, patch.object(M, "boot") as boot, \
                    patch.object(M, "estimate") as estimate, patch.object(M, "save_rows") as save:
                with self.assertRaisesRegex(ValueError, "new seed"):
                    M.matrix(ROOT, ROOT, source, output, root / "missing-pilot.json", 0, 0, 10)
                for tool in (run, boot, estimate, save):
                    tool.assert_not_called()
                self.assertFalse(output.exists())

    def test_retry_after_subtracts_largest_same_trial_baseline_delay(self):
        text = network_transcript("429")
        result = M.validate(text, "429", {"429": 2}, retry_events(interval=4, baseline=1))
        self.assertEqual(result["retry_after_baseline_max_seconds"], 1)
        self.assertEqual(result["retry_after_margin_seconds"], 3)
        for events in (retry_events(interval=3.5, baseline=2.5),
                       retry_events(interval=1, baseline=0),
                       retry_events(interval=4, baseline=2), retry_events()[2:],
                       retry_events(baseline=float("nan"))):
            with self.assertRaisesRegex(ValueError, "indistinguishable"):
                M.validate(text, "429", {"429": 2}, events)
        events = retry_events(interval=4, baseline=1)
        events.insert(2, dict(events[1], seconds=2.5, response_headers_end_seconds=2.5, response_end_seconds=2.5))
        for event in events[3:]:
            event["seconds"] += 1.5
            event["response_headers_end_seconds"] += 1.5
            event["response_end_seconds"] += 1.5
        with self.assertRaisesRegex(ValueError, "baseline_max=1.5"):
            M.validate(text, "429", {"429": 2}, events)

    def test_seed_uses_remaining_budget_and_never_records_late_success(self):
        for mode in ("normal", "late", "no-capability"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "seed"
                clock = [100.0]
                budgets = []

                def boot(_build, _fixtures, disk, _output, inspector, _fresh, _timeout, _credentials):
                    disk.write_bytes(b"seed")
                    clock[0] += 2
                    inspector(None, None)
                    if mode == "late":
                        clock[0] += 20
                    return 0

                def guest(_session, _command, timeout, label):
                    budgets.append(timeout)
                    clock[0] += 1
                    if label == "CAPABILITIES":
                        return "" if mode == "no-capability" else "MSD_CAPABILITY=adaptive-log-v1\n"
                    return "MSD_IDLE_AFTER\nsd_write_sectors=20\n"

                with patch.object(M.BACKEND, "prepare_disk", return_value=None), patch.object(M, "boot", side_effect=boot), \
                        patch.object(M, "guest", side_effect=guest), \
                        patch.object(M, "samples", return_value=({"p3_write_sectors": 10},
                                     {"p3_write_sectors": 20, "sd_write_sectors": 20})), \
                        patch.object(M.time, "monotonic", side_effect=lambda: clock[0]):
                    if mode == "normal":
                        M.seed(ROOT, ROOT, output, 10)
                        manifest = json.loads((output / "seed.json").read_text())
                        self.assertEqual(manifest["capabilities"], [M.CAPTURE_CAPABILITY])
                        self.assertEqual(budgets, [8, 7, 6])
                    else:
                        with self.assertRaises((TimeoutError, ValueError)):
                            M.seed(ROOT, ROOT, output, 10)
                        self.assertFalse((output / "seed.json").exists())

    def test_supervisor_rejects_inspector_returning_after_deadline(self):
        called = []

        def session(process, *_args):
            value = MagicMock(text=b"MSD/Linux ready\n", auth=1)
            value.save.side_effect = lambda path: path.write_text("host-only fixture\n")
            value.close.side_effect = lambda: (process.stdout.close(), process.stderr.close())
            return value

        def inspector(*_args):
            called.append(True)
            time.sleep(0.3)

        shared = M.BOOT.helpers()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with patch.object(M.BOOT, "serial_helpers", return_value=SimpleNamespace(Session=session)), \
                    patch.object(M.BOOT, "login"), \
                    patch.object(M.BOOT, "inspect_data"), patch.object(M.BOOT, "helpers", return_value=shared), \
                    patch.object(shared, "qmp_quit") as quit_qmp:
                status, _ = M.BOOT.supervise(directory / "serial.log", directory / "qmp.sock",
                    [sys.executable, "-c", "import time; time.sleep(30)"], 2, 0.2, dict(os.environ),
                    credentials=object(), fresh=False, inspector=inspector, deadline=time.monotonic() + 0.2,
                    login_mode="root-dev")
                quit_qmp.assert_not_called()
            self.assertTrue(called)
            self.assertNotEqual(status, 0)
            result = json.loads((directory / "serial.process.json").read_text())
            self.assertEqual(result["error"], "TimeoutError")
            self.assertTrue(result["reaped"])

    def test_adaptive_rejects_old_missing_or_mismatched_seed_before_trial(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            directory = Path(temporary)
            source = directory / "disk.img"
            source.write_bytes(b"seed")
            digest = M.PRIOR.digest(source)
            for manifest in (None, {}, {"disk_sha256": digest},
                             {"capabilities": [M.CAPTURE_CAPABILITY], "disk_sha256": "wrong"}):
                if manifest is not None:
                    M.record(directory / "seed.json", manifest)
                for variant in ("cold", "warm", "corrupt"):
                    with patch.object(M, "boot") as boot, patch.object(M, "command") as command:
                        with self.assertRaises(ValueError):
                            M.run(ROOT, ROOT, source, directory / "trial", variant, 10)
                        self.assertFalse((directory / "trial").exists())
                        boot.assert_not_called()
                        command.assert_not_called()
            M.record(directory / "seed.json", {"capabilities": [M.CAPTURE_CAPABILITY], "disk_sha256": digest})
            M.require_seed_capture(source, "cold")
            (directory / "seed.json").unlink()
            M.require_seed_capture(source, "full")

    def test_sample_precedes_adaptive_log_dump(self):
        guest = (ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu-guest.sh").read_text()
        end = guest.index("printf 'MSD_SAMPLE_AFTER")
        sample = guest.index("\n\t\tsample", end)
        log = guest.index("printf 'MSD_ADAPTIVE_LOG_BEGIN")
        self.assertLess(end, sample)
        self.assertLess(sample, log)

    def test_retry_after_must_exceed_default_delay_and_be_observed(self):
        text = network_transcript("429")
        for interval in (3, 4):
            result = M.validate(text, "429", {"429": 2}, retry_events(interval=interval))
            self.assertAlmostEqual(result["retry_after_min_seconds"], interval)
        for events in ([], retry_events()[:1], retry_events(interval=1), retry_events(interval=2.99),
                       retry_events(interval=float("nan"))):
            with self.assertRaises(ValueError):
                M.validate(text, "429", {"429": 2}, events)

    def test_output_directory_is_rejected_before_run_or_any_vm(self):
        self.assertEqual(M.evidence_directory(ROOT / "unused-output"), "unused-output")
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory(dir=ROOT) as inside:
            outside = Path(temporary) / "new"
            with patch.object(M, "command") as command, patch.object(M, "boot") as boot:
                with self.assertRaisesRegex(ValueError, "inside the repository"):
                    M.run(ROOT, ROOT, ROOT / "missing-seed", outside, "full", 1)
                command.assert_not_called()
                boot.assert_not_called()
            self.assertFalse(outside.exists())
            link = Path(inside) / "escape"
            link.symlink_to(temporary, target_is_directory=True)
            with self.assertRaises(ValueError):
                M.evidence_directory(link / "new")
            result = subprocess.run([sys.executable, str(ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu.py"),
                                     "run", "--build", "/missing", "--fixtures", "/missing", "--seed", "/missing",
                                     "--output-dir", str(outside)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn("output-dir must be inside the repository", result.stderr)
            self.assertFalse(outside.exists())

    def test_data_inspection_shares_boot_deadline_and_reaps_host_child(self):
        received = []

        class Session:
            def __init__(self, process, *_args):
                self.process = process
                self.text = b"MSD/Linux ready\nlogin:"
                self.auth = 1

            def send(self, _text):
                pass

            def receive(self, marker, timeout):
                received.append((marker, timeout))
                if marker == b"MSD_DATA_INSPECT_OK\r\n":
                    time.sleep(timeout + 0.01)
                    raise TimeoutError("host-only data inspection stall")
                time.sleep(0.02)

            def drain(self):
                pass

            def save(self, path):
                path.write_text("host-only supervision fixture\n")

            def close(self):
                self.process.stdout.close()
                self.process.stderr.close()

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            started = time.monotonic()
            with patch.object(M.BOOT, "serial_helpers", return_value=SimpleNamespace(Session=Session)), \
                    patch.object(M.BOOT, "login"):
                status, _ = M.BOOT.supervise(
                    directory / "serial.log", directory / "qmp.sock",
                    [sys.executable, "-c", "import time; time.sleep(30)"], 2, 0.2, dict(os.environ),
                    credentials=object(), fresh=False, deadline=started + 0.25, login_mode="root-dev")
            elapsed = time.monotonic() - started
            result = json.loads((directory / "serial.process.json").read_text())
            self.assertNotEqual(status, 0)
            self.assertLess(elapsed, 1.5)
            self.assertEqual(result["error"], "TimeoutError")
            self.assertTrue(result["reaped"])
            self.assertIn("SIGTERM", result["fallback"])
            self.assertEqual(received[-1][0], b"MSD_DATA_INSPECT_OK\r\n")
            self.assertLess(received[-1][1], received[0][1])
            with self.assertRaises(ProcessLookupError):
                os.kill(result["pid"], 0)

    def test_shared_deadline_default_remaining_and_expired(self):
        self.assertEqual(M.BOOT.remaining_timeout(2), 2)
        self.assertLessEqual(M.BOOT.remaining_timeout(2, time.monotonic() + 0.1), 0.1)
        with self.assertRaises(TimeoutError):
            M.BOOT.remaining_timeout(2, time.monotonic() - 1)
        with self.assertRaises(TimeoutError):
            M.BOOT.remaining_timeout(0, time.monotonic() + 1)

    def test_boot_passes_absolute_deadline_to_supervisor(self):
        with tempfile.TemporaryDirectory() as temporary:
            started = time.monotonic()
            with patch.object(M.BACKEND, "dtb_for", return_value=ROOT / "fake.dtb"), \
                    patch.object(M.BACKEND, "environment", return_value={}), \
                    patch.object(M.BOOT, "supervise", return_value=(0, 0)) as supervise:
                M.boot(ROOT, ROOT, ROOT / "fake.img", Path(temporary), None, False, 0.5, object())
            self.assertGreater(supervise.call_args.kwargs["deadline"], started)
            self.assertLessEqual(supervise.call_args.kwargs["deadline"], started + 0.6)

    def test_fault_requires_applied_request_and_matching_terminal_reason(self):
        for variant in ("403", "429", "200", "disconnect"):
            text = network_transcript(variant)
            self.assertEqual(M.validate(text, variant, {variant: 2}, retry_events(variant))["injected_fault_requests"], 2)
            for counts in (None, {}, {variant: 0}, {variant: -1}, {variant: float("nan")}):
                with self.subTest(variant=variant, counts=counts), self.assertRaises(ValueError):
                    M.validate(text, variant, counts)
            with self.assertRaisesRegex(ValueError, "injected network fault"):
                M.validate(transcript(False) + f"MSD_NETWORK_FAULT_READY={variant};\ndisk failure\n", variant, {variant: 1})
            with self.assertRaises(ValueError):
                M.validate(text.replace("MSD_NETWORK_FAULT_READY=", "NOT_ARMED="), variant, {variant: 1})
            if variant in ("429", "disconnect"):
                with self.assertRaises(ValueError):
                    M.validate(text.replace("request failed (no more retries)", ""), variant, {variant: 1})

    def test_adaptive_requires_two_completed_images_without_fallback(self):
        for variant in ("cold", "warm", "corrupt"):
            self.assertEqual(M.validate(adaptive_transcript(), variant)["adaptive_completed_images"], 2)
            for text in (transcript(), adaptive_transcript().replace("access stats for zero chunk", "missing", 1),
                         adaptive_transcript().replace("MSD_ADAPTIVE_LOG_END", "Continuing after adaptive mode error: bad index\nMSD_ADAPTIVE_LOG_END"),
                         adaptive_transcript().replace("MSD_ADAPTIVE_LOG_END", "Ignoring adaptive method since 'data-directory' is not configured\nMSD_ADAPTIVE_LOG_END"),
                         adaptive_transcript().replace("MSD_ADAPTIVE_LOG_END", "No compatible adaptive method found\nMSD_ADAPTIVE_LOG_END")):
                with self.subTest(variant=variant), self.assertRaises(ValueError):
                    M.validate(text, variant)
        guest = (ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu-guest.sh").read_text()
        self.assertIn("cold|warm|corrupt) export MSD_STREAMING_ADAPTIVE=1", guest)

    def test_capture_runs_before_product_removes_stage_logs_and_preserves_status(self):
        capture = ROOT / "board/cardputerzero/tools/bench/rauc-streaming-capture.sh"
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            original = directory / "progress.sh"
            original.write_text('#!/bin/sh\nprintf "completed\\n" >> "$1"\nexit "${PROGRESS_RC:-0}"\n')
            stage = directory / "stage.out"
            (directory / "stage.err").write_text("adaptive stats\n")
            env = dict(os.environ, MSD_STREAMING_ORIGINAL_PROGRESS=str(original),
                       MSD_STREAMING_CAPTURE_DIR=temporary, MSD_STREAMING_ADAPTIVE="1")
            args = ["sh", str(capture), str(stage), "install", "install", "safe", "1", temporary]
            for code in ("0", "3"):
                stage.write_text("")
                log = directory / "adaptive.log"
                log.unlink(missing_ok=True)
                result = subprocess.run(args, env=dict(env, PROGRESS_RC=code), capture_output=True, timeout=5)
                self.assertEqual(result.returncode, int(code), result.stderr)
                self.assertEqual(log.read_text(), "completed\nadaptive stats\n")
            log.unlink()
            result = subprocess.run(args, env=dict(env, MSD_STREAMING_ADAPTIVE="0"), capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0)
            self.assertFalse(log.exists())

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
            text = adaptive_transcript() if variant in ("cold", "warm", "corrupt") else transcript()
            self.assertEqual(M.validate(text, variant)["p3_write_bytes"], 20 * 512)
        for variant in ("403", "429", "200", "disconnect"):
            self.assertEqual(M.validate(network_transcript(variant), variant, {variant: 1}, retry_events(variant))["uptime_seconds"], 10)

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
        M.validate(network_transcript("403").replace("trying=\n", "MSD_BOOTSTATE=absent\n"), "403", {"403": 1})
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

    def test_stage_signals_and_deadline_with_live_https_thread(self):
        MeterTests.check_stage_interrupts(self, self.root / "cert", self.root / "key")

    def test_https_cleanup_defers_termination_until_socket_and_thread_close(self):
        shutdown = M.HTTPS.Server.shutdown
        threads_before = set(threading.enumerate())

        def interrupted_shutdown(server):
            os.kill(os.getpid(), signal.SIGTERM)
            return shutdown(server)

        server = None
        try:
            with patch.object(M.HTTPS.Server, "shutdown", interrupted_shutdown):
                with self.assertRaises(KeyboardInterrupt), M.interruption_signals():
                    with M.HTTPS.serving(b"thread-live", self.root / "cert", self.root / "key") as server:
                        self.assertGreater(len(set(threading.enumerate()) - threads_before), 0)
            self.assertEqual(server.socket.fileno(), -1)
            self.assertEqual(set(threading.enumerate()), threads_before)
        finally:
            if server is not None and server.socket.fileno() != -1:
                shutdown(server)
                server.server_close()

    def test_429_client_closing_before_body_remains_eligible(self):
        context = ssl.create_default_context(cafile=self.root / "cert")
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        completed, closed = queue.Queue(), queue.Queue()
        original_get = M.HTTPS.Handler.do_GET
        original_headers = M.HTTPS.Handler.end_headers

        def track_request(handler):
            try:
                original_get(handler)
            finally:
                completed.put(True)

        def headers_then_closed_body(handler):
            if handler.server.mode != "429":
                return original_headers(handler)
            gate = threading.Event()
            closed.put(gate)
            original_headers(handler)
            writer = handler.wfile

            class ClosedBody:
                def __getattr__(self, name):
                    return getattr(writer, name)

                def write(self, _data):
                    if not gate.wait(5):
                        raise TimeoutError("header-only client did not close")
                    raise BrokenPipeError("client closed before response body")

            handler.wfile = ClosedBody()

        with M.HTTPS.serving(b"payload", self.root / "cert", self.root / "key") as server:
            url = (f"https://127.0.0.1:{server.server_port}"
                   "/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb")
            with patch.object(M.HTTPS.Handler, "do_GET", track_request), \
                    patch.object(M.HTTPS.Handler, "end_headers", headers_then_closed_body):
                for _ in range(2):
                    with opener.open(Request(url, headers={"Range": "bytes=0-3"}), timeout=5) as reply:
                        reply.read()
                    completed.get(timeout=5)
                baseline = server.events[1]["seconds"] - server.events[0]["response_end_seconds"]
                server.mode = "429"
                for attempt in range(2):
                    if attempt:
                        time.sleep(M.HTTPS.RETRY_AFTER_SECONDS + baseline + 0.1)
                    with self.assertRaises(HTTPError) as caught:
                        opener.open(Request(url, headers={"Range": "bytes=0-3"}), timeout=5)
                    self.assertEqual(caught.exception.code, 429)
                    caught.exception.close()
                    closed.get(timeout=5).set()
                    completed.get(timeout=5)
            for event in server.events[2:]:
                self.assertFalse(event["complete"])
                self.assertEqual(event["body_bytes"], 0)
                self.assertEqual(event["error"], "BrokenPipeError")
                self.assertIn("response_headers_end_seconds", event)
            result = M.validate(network_transcript("429"), "429", server.fault_counts, server.events)
            self.assertGreaterEqual(result["retry_after_margin_seconds"], 3)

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
                if mode == "429":
                    self.assertEqual(caught.exception.headers["Retry-After"], "3")
                caught.exception.close()
            server.mode = "200"
            with opener.open(Request(url, headers={"Range": "bytes=3-13"}), timeout=5) as reply:
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.read(), payload)
            with self.assertRaises(URLError):
                build_opener(ProxyHandler({})).open(url, timeout=5)
            self.assertEqual(server.events[0]["body_bytes"], 11)
        self.assertEqual(server.fault_counts, {"403": 1, "429": 1, "200": 1})
        for event in server.events[:2]:
            self.assertTrue(event["complete"])
            self.assertGreaterEqual(event["response_end_seconds"], event["response_headers_end_seconds"])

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
        self.assertTrue(server.events[-1]["fault_applied"])
        self.assertEqual(server.fault_counts, {"disconnect": 1})

    def test_armed_fault_does_not_count_unrelated_or_unaffected_requests(self):
        context = ssl.create_default_context(cafile=self.root / "cert")
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        with M.HTTPS.serving(b"payload", self.root / "cert", self.root / "key") as server:
            server.mode = "200"
            server.indexes["/index"] = b"index"
            with opener.open(Request(f"https://127.0.0.1:{server.server_port}/index", headers={"Range": "bytes=0-1"}), timeout=5) as reply:
                self.assertEqual(reply.read(), b"index")
            self.assertFalse(server.events[-1]["fault_applied"])
            self.assertEqual(server.fault_counts, {})

    def test_request_uses_one_mode_snapshot(self):
        path = "/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb"
        context = ssl.create_default_context(cafile=self.root / "cert")
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        with M.HTTPS.serving(b"payload", self.root / "cert", self.root / "key") as server:
            original = M.HTTPS.Handler.end_headers

            def arm_during_response(handler):
                server.mode = "403"
                original(handler)

            with patch.object(M.HTTPS.Handler, "end_headers", arm_during_response):
                with opener.open(Request(f"https://127.0.0.1:{server.server_port}{path}",
                                         headers={"Range": "bytes=0-2"}), timeout=5) as reply:
                    self.assertEqual(reply.status, 206)
                    self.assertEqual(reply.read(), b"pay")
            self.assertEqual(server.events[0]["mode"], "range")
            self.assertFalse(server.events[0]["fault_applied"])
            self.assertEqual(server.fault_counts, {})
            with self.assertRaises(HTTPError) as caught:
                opener.open(Request(f"https://127.0.0.1:{server.server_port}{path}",
                                    headers={"Range": "bytes=0-2"}), timeout=5)
            caught.exception.close()
        self.assertEqual(server.fault_counts, {"403": 1})

    def test_preexisting_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with self.assertRaises(FileExistsError):
                M.prepare(directory, directory)


class ReadbackReaderTests(unittest.TestCase):
    def check_reader(self, *, count="2097152", fifo=True, device="/dev/mmcblk0p3", io=True):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reader = root / "proc/123/fd"
            reader.mkdir(parents=True)
            (reader / "0").symlink_to(device)
            (reader.parent / "cmdline").write_bytes(b"/bin/busybox\0dd\0")
            if io:
                (reader.parent / "io").write_text(f"rchar: {count}\n")
            marker = root / "run/.readback.test/hash-input"
            marker.parent.mkdir(parents=True)
            if fifo:
                os.mkfifo(marker)
            return subprocess.run(["sh", str(ROOT / "board/cardputerzero/tools/bench/rauc-streaming-qemu-guest.sh"),
                                   "readback-reader", str(root / "proc"), str(root / "run")],
                                  capture_output=True, text=True, timeout=5)

    def test_reader_does_not_depend_on_argv_spelling(self):
        result = self.check_reader()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rchar=2097152; fd=", result.stdout)

    def test_no_readback_or_insufficient_read_is_not_a_match(self):
        for options in ({"fifo": False}, {"device": "/dev/mmcblk0p6"}, {"count": "1048576"}):
            with self.subTest(options=options):
                result = self.check_reader(**options)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_missing_or_invalid_io_is_not_a_match(self):
        for options in ({"io": False}, {"count": "invalid"}):
            with self.subTest(options=options):
                result = self.check_reader(**options)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
