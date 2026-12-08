#!/usr/bin/env python3
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import threading
import unittest


class QueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cls.server.bind(('127.0.0.1', 0))
        cls.server.settimeout(3)
        cls.binary = Path(cls.temp.name) / 'query'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                        '-DNTP_QUERY_PORT=' + str(cls.server.getsockname()[1]),
                        str(Path(__file__).with_name('query.c')), '-o', str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.temp.cleanup()

    def query(self, body, error=False):
        received = []

        def respond():
            request, address = self.server.recvfrom(2048)
            received.append(request)
            reply = struct.pack('!BBHHHHH', 0x26, 0xc2 if error else 0x82, 1, 0, 0, 0, len(body))
            self.server.sendto(reply + body, address)

        worker = threading.Thread(target=respond)
        worker.start()
        result = subprocess.run([str(self.binary)], capture_output=True, text=True, timeout=4)
        worker.join(timeout=4)
        self.assertEqual(len(received), 1)
        self.assertEqual(len(received[0]) % 4, 0)
        return result

    def test_selected_peer(self):
        result = self.query(b'leap=00, stratum=2, peer=42, nts_ke_probes_good=4, nts_ke_probes_bad=0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('KERNEL_TIME_STATE=', result.stdout)

    def test_unsynchronized(self):
        for leap in (b'3', b'11'):
            self.assertEqual(self.query(b'leap=' + leap + b', stratum=16, peer=0').returncode, 1)

    def test_leap_warning_is_synchronized(self):
        for leap in (b'1', b'2', b'01', b'10'):
            self.assertEqual(self.query(b'leap=' + leap + b', stratum=2, peer=42').returncode, 0)

    def test_invalid_leap(self):
        self.assertEqual(self.query(b'leap=9, stratum=2, peer=42').returncode, 2)

    def test_no_valid_selection(self):
        for body in (b'leap=0, stratum=0, peer=42', b'leap=0, stratum=2, peer=0'):
            self.assertEqual(self.query(body).returncode, 1)

    def test_trace_reads_system_and_peer(self):
        requests = []
        bodies = [b'leap=00, stratum=2, peer=42', b'ss_uptime=600, offset=0.01, tc=6',
                  struct.pack('!HH', 42, 0x961a), b'srcadr=192.0.2.1, offset=0.02, jitter=0.03']

        def respond():
            for body in bodies:
                request, address = self.server.recvfrom(2048)
                requests.append(request)
                reply = struct.pack('!BBHHHHH', 0x26, request[1] | 0x80, 1, 0,
                                    int.from_bytes(request[6:8], 'big'), 0, len(body))
                self.server.sendto(reply + body, address)

        worker = threading.Thread(target=respond)
        worker.start()
        result = subprocess.run([str(self.binary), '--trace'], capture_output=True, text=True, timeout=10)
        worker.join(timeout=4)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([p[1] for p in requests], [2, 2, 1, 2])
        self.assertEqual(int.from_bytes(requests[-1][6:8], 'big'), 42)
        for marker in ('KERNEL_TIMEX status=', 'NTP_MONOTONIC=', 'NTP_LOOP=ss_uptime=600',
                       'NTP_PEER id=42 status=961a'):
            self.assertIn(marker, result.stdout)

    def test_empty_variables(self):
        self.assertEqual(self.query(b'').returncode, 2)

    def test_trace_empty_associations_and_control_error(self):
        bodies = [(b'leap=00, stratum=2, peer=42', False), (b'', True), (b'', False)]

        def respond():
            for body, error in bodies:
                request, address = self.server.recvfrom(2048)
                reply = struct.pack('!BBHHHHH', 0x26, request[1] | (0xc0 if error else 0x80),
                                    1, 0, 0, 0, len(body))
                self.server.sendto(reply + body, address)

        worker = threading.Thread(target=respond)
        worker.start()
        result = subprocess.run([str(self.binary), '--trace'], capture_output=True, text=True, timeout=10)
        worker.join(timeout=4)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('NTP_LOOP_QUERY_ERROR=1', result.stdout)
        self.assertNotIn('NTP_PEER id=', result.stdout)

    def test_control_error(self):
        self.assertEqual(self.query(b'', error=True).returncode, 2)


if __name__ == '__main__':
    unittest.main()
