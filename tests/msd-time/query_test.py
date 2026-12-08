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
        self.assertEqual(self.query(b'leap=11, stratum=16, peer=0').returncode, 1)

    def test_empty_variables(self):
        self.assertEqual(self.query(b'').returncode, 2)

    def test_control_error(self):
        self.assertEqual(self.query(b'', error=True).returncode, 2)


if __name__ == '__main__':
    unittest.main()
