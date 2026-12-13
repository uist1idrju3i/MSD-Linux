#!/usr/bin/env python3
import os
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import pty
import secrets
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


class NoEcho(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        directory = Path(cls.temporary.name)
        (directory / 'libbb').mkdir()
        upstream = HERE / 'bb_askpass.upstream.c'
        if hashlib.sha256(upstream.read_bytes()).hexdigest() != '9c94a211f65e7daf3fd17429b705b09e0db65a4389a202be9b5e9cd089db2d33':
            raise ValueError('BusyBox 1.38.0 upstream fixture changed')
        fixed = directory / 'libbb/bb_askpass.c'
        shutil.copyfile(upstream, fixed)
        subprocess.run(['patch', '-p1', '-i', str(ROOT / 'board/cardputerzero/patches/busybox/0001-askpass-disable-echo-before-prompt.patch')],
                       cwd=directory, check=True, capture_output=True)
        cls.binaries = {}
        draining = directory / 'draining.c'
        draining.write_text(fixed.read_text().replace('TCSANOW', 'TCSAFLUSH'))
        for name, source in [('old', upstream), ('fixed', fixed), ('draining', draining)]:
            binary = directory / name
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2',
                            '-I', str(HERE), '-DBB_SOURCE="' + str(source) + '"',
                            str(HERE / 'harness.c'), '-o', str(binary)], check=True)
            cls.binaries[name] = binary

    def run_case(self, version='fixed', fault='', interrupt=None, timeout=0,
                 prefill=False, input_data=None, flow_stop=False,
                 stop_before_prompt=False, separate_output=False):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        original = termios.tcgetattr(slave)
        stdout = slave
        if separate_output:
            stdout = os.open(os.ttyname(slave), os.O_RDWR)
            self.addCleanup(os.close, stdout)
        self.assertTrue(original[0] & termios.IXON)
        drain_read, drain_write = os.pipe()
        self.addCleanup(os.close, drain_read)
        self.addCleanup(os.close, drain_write)
        if stop_before_prompt:
            os.write(slave, b'queued output\n')
            termios.tcflow(slave, termios.TCOOFF)
        if prefill:
            os.write(master, b'stale\n')
        process = subprocess.Popen([str(self.binaries[version]), str(timeout)],
                                   stdin=slave, stdout=stdout, stderr=subprocess.PIPE,
                                   env=dict(os.environ, NOECHO_FAULT=fault,
                                            NOECHO_DRAIN_FD=str(drain_read)),
                                   pass_fds=(drain_read,))
        self.addCleanup(lambda: process.poll() is None and process.kill())
        output = bytearray()
        deadline = time.monotonic() + 5
        while b'Password: ' not in output and process.poll() is None:
            if stop_before_prompt and fault == 'drain-setup':
                break
            if time.monotonic() > deadline:
                self.fail('prompt deadline exceeded')
            if select.select([master], [], [], .05)[0]:
                output.extend(os.read(master, 65536))
        prompted = b'Password: ' in output
        secret = secrets.token_hex(24).encode()
        if prompted:
            if flow_stop:
                os.write(slave, b'queued output\n')
                os.write(master, b'\x13')
                termios.tcflow(slave, termios.TCOOFF)
            if interrupt:
                os.kill(process.pid, interrupt)
            elif not timeout or fault in ('flush-read', 'flush-blocking'):
                os.write(master, secret + b'\n' if input_data is None else input_data)
        try:
            _, errors = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            termios.tcflow(slave, termios.TCOON)
            if fault.startswith('drain-'):
                os.write(drain_write, b'1')
                _, errors = process.communicate(timeout=2)
                self.assertIn(b'MODELED_DRAIN_WAIT=1', errors)
                self.assertIn(b'DRAIN_SIGNALS_PENDING=1', errors)
                self.assertIn(b'MODELED_DRAIN_RESUMED=1', errors)
            else:
                process.kill()
                _, errors = process.communicate()
            termios.tcsetattr(slave, termios.TCSANOW, original)
            if fault == 'flush-blocking':
                self.assertIn(b'RACE_BEFORE_READ=1', errors)
            raise
        termios.tcflow(slave, termios.TCOON)
        while select.select([master], [], [], .02)[0]:
            output.extend(os.read(master, 65536))
        restored = termios.tcgetattr(slave) == original
        termios.tcsetattr(slave, termios.TCSANOW, original)
        if process.returncode >= 0:
            self.assertIn(b'SIGNALS_RESTORED=1', errors)
            self.assertIn(b'FLAGS_RESTORED=1', errors)
            self.assertIn(b'OUTPUT_FLAGS_RESTORED=1', errors)
        return dict(code=process.returncode, echo=secret in output,
                    prompted=prompted, restored=restored, errors=errors)

    def test_prompt_race_negative_control(self):
        old = self.run_case('old', 'delay-get')
        self.assertTrue(old['echo'], 'upstream race was not exercised')
        fixed = self.run_case(fault='delay-get')
        self.assertFalse(fixed['echo'], 'secret echoed after prompt')
        self.assertEqual(fixed['code'], 0)
        self.assertTrue(fixed['restored'])

    def test_prompt_immediate_input_and_flush(self):
        for prefill in (False, True):
            with self.subTest(prefill=prefill):
                result = self.run_case(prefill=prefill)
                self.assertEqual(result['code'], 0)
                self.assertFalse(result['echo'], 'secret echoed')
                self.assertTrue(result['restored'])
                self.assertIn(b'SET_ACTION=0', result['errors'])
                self.assertIn(b'FLUSH_ACTION=0', result['errors'])

    def test_termios_failures_do_not_prompt_or_read(self):
        for fault in ('get', 'set', 'flush'):
            with self.subTest(fault=fault):
                result = self.run_case(fault=fault)
                self.assertEqual(result['code'], 2)
                self.assertFalse(result['prompted'])
                self.assertIn(b'READS=0', result['errors'])
                self.assertTrue(result['restored'])

    def test_timeout_restores_terminal(self):
        result = self.run_case(timeout=1)
        self.assertEqual(result['code'], 2)
        self.assertTrue(result['restored'])

    def test_input_flushed_between_poll_and_read(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_case(fault='flush-blocking', timeout=1)
        result = self.run_case(fault='flush-read')
        self.assertEqual(result['code'], 2)
        self.assertTrue(result['restored'])
        self.assertIn(b'READS=1', result['errors'])

    def test_fd_flag_setup_errors_fail_closed(self):
        for fault in ('flags-get', 'flags-set', 'output-get', 'output-set'):
            with self.subTest(fault=fault):
                result = self.run_case(fault=fault)
                self.assertEqual(result['code'], 2)
                self.assertFalse(result['prompted'])
                self.assertIn(b'READS=0', result['errors'])
                self.assertTrue(result['restored'])

    def test_output_stop_timeout_and_signals(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_case('old', timeout=1, flow_stop=True)
        result = self.run_case(timeout=1, flow_stop=True)
        self.assertEqual(result['code'], 2)
        self.assertTrue(result['restored'])
        for number in (signal.SIGINT, signal.SIGALRM, signal.SIGTERM):
            with self.subTest(signal=number):
                result = self.run_case(interrupt=number, flow_stop=True,
                                       separate_output=True)
                self.assertEqual(result['code'], 2 if number == signal.SIGINT else -number)
                self.assertTrue(result['restored'])

    def test_output_stop_after_successful_input(self):
        result = self.run_case(flow_stop=True, separate_output=True)
        self.assertEqual(result['code'], 0)
        self.assertFalse(result['echo'])
        self.assertTrue(result['restored'])

    def test_output_stopped_before_prompt_fails_closed(self):
        for separate in (False, True):
            with self.subTest(separate=separate):
                result = self.run_case(stop_before_prompt=True, separate_output=separate)
                self.assertEqual(result['code'], 2)
                self.assertFalse(result['prompted'])
                self.assertIn(b'READS=0', result['errors'])
                self.assertTrue(result['restored'])

    def test_serial_drain_setup_ignores_output_stop(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_case('draining', fault='drain-setup', stop_before_prompt=True)
        result = self.run_case(fault='drain-setup', stop_before_prompt=True)
        self.assertEqual(result['code'], 2)
        self.assertFalse(result['prompted'])
        self.assertIn(b'READS=0', result['errors'])
        self.assertNotIn(b'MODELED_DRAIN_WAIT=1', result['errors'])
        self.assertTrue(result['restored'])

    def test_serial_drain_restore_ignores_output_stop(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_case('draining', fault='drain-restore', flow_stop=True, timeout=1)
        result = self.run_case(fault='drain-restore', flow_stop=True, timeout=1)
        self.assertEqual(result['code'], 2)
        self.assertNotIn(b'MODELED_DRAIN_WAIT=1', result['errors'])
        self.assertTrue(result['restored'])

    def test_empty_and_eof(self):
        for data, returned in ((b'\n', b'1'), (b'\x04', b'0')):
            with self.subTest(eof=data == b'\x04'):
                result = self.run_case(input_data=data)
                self.assertEqual(result['code'], 2)
                self.assertIn(b'RETURNED=' + returned, result['errors'])
                self.assertTrue(result['restored'])

    def test_signals_restore_terminal(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP,
                       signal.SIGQUIT, signal.SIGPIPE, signal.SIGALRM):
            with self.subTest(signal=number):
                result = self.run_case(interrupt=number)
                self.assertTrue(result['restored'])
                self.assertFalse(result['echo'], 'secret echoed')
                self.assertEqual(result['code'], 2 if number == signal.SIGINT else -number)

    def test_restore_failure_does_not_return_secret(self):
        for fault in ('restore', 'flush-restore'):
            with self.subTest(fault=fault):
                result = self.run_case(fault=fault)
                self.assertEqual(result['code'], 2)
                self.assertIn(b'RETURNED=0', result['errors'])
                if fault == 'flush-restore':
                    self.assertTrue(result['restored'])


class QemuRunner(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('noecho_qemu', HERE / 'qemu.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.build, self.out = self.root / 'build', self.root / 'result'
        (self.build / 'target/bin').mkdir(parents=True)
        (self.build / 'images').mkdir()
        (self.build / 'target/bin/busybox').write_bytes(b'test-binary')
        (self.build / 'images/sdcard.img').write_bytes(b'disk')

    def invoke(self, failure=None, restarts=20):
        calls = []
        digest = hashlib.sha256(b'test-binary').hexdigest().encode()

        def supervise(*args, **kwargs):
            calls.append(kwargs)
            kwargs['inspector'](SimpleNamespace(admin=lambda name: digest + b'  /bin/busybox'), None)
            return (1 if failure == len(calls) else 0), 1

        boot = SimpleNamespace(serial_helpers=lambda: SimpleNamespace(Credentials=lambda: object()),
                               supervise=supervise)
        spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda module: None))
        argv = ['qemu.py', '--build', str(self.build), '--out', str(self.out),
                '--restarts', str(restarts)]
        with patch.object(sys, 'argv', argv), \
                patch.object(self.module.importlib.util, 'spec_from_file_location', return_value=spec), \
                patch.object(self.module.importlib.util, 'module_from_spec', return_value=boot), \
                patch.object(self.module, 'instrument', side_effect=lambda serial, path: serial), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                self.module.main()
            finally:
                self.calls = calls

    def test_twenty_restarts_after_fresh(self):
        self.invoke()
        self.assertEqual(len(self.calls), 21)
        self.assertEqual([call['fresh'] for call in self.calls], [True] + [False] * 20)
        self.assertTrue(all(call['preserve_evidence'] for call in self.calls))
        records = json.loads((self.out / 'results.json').read_text())
        self.assertEqual(records[-1]['phase'], 'restart-20')

    def test_failure_stops_sequence_and_keeps_result(self):
        with self.assertRaises(SystemExit):
            self.invoke(failure=2)
        self.assertEqual(len(self.calls), 2)
        records = json.loads((self.out / 'results.json').read_text())
        self.assertEqual(records[-1]['status'], 1)

    def test_five_restart_review_sequence(self):
        self.invoke(restarts=5)
        self.assertEqual(len(self.calls), 6)
        records = json.loads((self.out / 'results.json').read_text())
        self.assertEqual(records[-1]['phase'], 'restart-05')

    def test_short_sequence_rejected(self):
        with self.assertRaises(SystemExit):
            self.invoke(restarts=0)
        self.assertFalse(self.out.exists())

    def test_existing_evidence_not_overwritten(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            self.invoke()
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
