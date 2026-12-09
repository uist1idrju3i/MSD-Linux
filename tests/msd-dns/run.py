#!/usr/bin/env python3
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import unittest

from pcap import counts

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / 'board/cardputerzero/rootfs-overlay'


class DNS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(cls.base / 'key'), '-out', str(cls.base / 'ca'),
                        '-days', '1', '-subj', '/CN=dot.test', '-addext', 'subjectAltName=DNS:dot.test'],
                       check=True, capture_output=True)
        cls.unit = cls.base / 'unit'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                        f'-DDNS_CA_BUNDLE="{cls.base / "ca"}"', str(ROOT / 'tests/msd-dns/unit.c'),
                        '-o', str(cls.unit), '-lssl', '-lcrypto'], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def config(self, minimum='TLSv1.3', groups='X25519:secp384r1'):
        path = self.base / 'openssl.cnf'
        path.write_text('openssl_conf=init\nconfig_diagnostics=1\n[init]\nssl_conf=tls\n'
                        '[tls]\nsystem_default=policy\n[policy]\n'
                        f'MinProtocol={minimum}\nCipherString=DEFAULT:@SECLEVEL=2\nGroups={groups}\n')
        return dict(os.environ, OPENSSL_CONF=str(path))

    def probe(self, maximum=ssl.TLSVersion.TLSv1_3, authname='dot.test', respond=True, wrong_ca=False):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.maximum_version = maximum
        certificate, key = self.base / 'ca', self.base / 'key'
        if wrong_ca:
            certificate, key = self.base / 'other-ca', self.base / 'other-key'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-keyout', str(key), '-out', str(certificate), '-days', '1',
                            '-subj', '/CN=dot.test', '-addext', 'subjectAltName=DNS:dot.test'],
                           check=True, capture_output=True)
        context.load_cert_chain(str(certificate), str(key))
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        listener.settimeout(5)
        port = listener.getsockname()[1]
        errors = []

        def serve():
            try:
                with listener.accept()[0] as connection:
                    connection.settimeout(4)
                    with context.wrap_socket(connection, server_side=True) as tls:
                        data = tls.recv(4096)
                        if respond:
                            packet = bytearray(data)
                            packet[4] |= 0x80
                            tls.sendall(packet)
            except (ssl.SSLError, OSError) as error:
                errors.append(str(error))
            finally:
                listener.close()

        worker = threading.Thread(target=serve)
        worker.start()
        result = subprocess.run([self.unit, authname, '127.0.0.1', str(port)],
                                env=self.config(), capture_output=True, text=True, timeout=10)
        worker.join(timeout=6)
        self.assertFalse(worker.is_alive())
        return result

    def test_protected_paths_and_bilingual_status(self):
        result = subprocess.run([self.unit, 'paths'], check=True, capture_output=True, text=True)
        self.assertIn('DNS unavailable / DNSを利用できません', result.stdout)

    def test_packet_counter_positive_empty_and_error(self):
        header = b'\xd4\xc3\xb2\xa1' + bytes(16) + struct.pack('<I', 1)
        self.assertEqual(counts(header), dict(packets=0, plaintext53=0, dot853=0))
        capture = header
        for family, transport, port in ((4, 17, 53), (4, 6, 53), (6, 6, 853), (6, 17, 53)):
            ethernet = bytes(12) + struct.pack('!H', 0x800 if family == 4 else 0x86dd)
            ip = bytearray(20 if family == 4 else 40)
            ip[0] = 0x45 if family == 4 else 0x60
            ip[9 if family == 4 else 6] = transport
            packet = ethernet + ip + struct.pack('!HH', 12345, port)
            capture += struct.pack('<IIII', 0, 0, len(packet), len(packet)) + packet
        self.assertEqual(counts(capture), dict(packets=4, plaintext53=3, dot853=1))
        for malformed in (b'', header + b'x', capture[:-1]):
            with self.assertRaises(ValueError):
                counts(malformed)

    def test_authenticated_tls13_dot(self):
        result = self.probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DOT_PROBE=1', result.stdout)

    def test_qemu_process_match_excludes_kernel_worker(self):
        expression = '^Name:[[:space:]]*unbound$'
        self.assertIn(expression, (ROOT / 'tests/msd-dns/qemu.py').read_text())
        for text, expected in (('Name:\tunbound\n', 0), ('', 1),
                               ('Name:\tkworker/u16:2-events_unbound\n', 1)):
            result = subprocess.run(['grep', '-q', expression], input=text, text=True,
                                    capture_output=True)
            self.assertEqual(result.returncode, expected)

    def test_evidence_requires_complete_results_and_new_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'evidence.tar.gz'
            command = [os.sys.executable, str(ROOT / 'tests/msd-dns/evidence.py'),
                       '--work', str(root), '--build', str(root), '--archive', str(archive)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('successful fresh A/B evidence required', result.stderr)
            self.assertFalse(archive.exists())
            archive.write_bytes(b'preserve')
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('FileExistsError', result.stderr)
            self.assertEqual(archive.read_bytes(), b'preserve')
    def test_wrong_hostname_rejected(self):
        result = self.probe(authname='wrong.test')
        self.assertEqual(result.returncode, 1)
        self.assertIn('DOT_PROBE=0', result.stdout)

    def test_tls12_rejected(self):
        self.assertEqual(self.probe(maximum=ssl.TLSVersion.TLSv1_2).returncode, 1)

    def test_wrong_ca_rejected(self):
        self.assertEqual(self.probe(wrong_ca=True).returncode, 1)

    def test_no_dns_response_rejected(self):
        self.assertEqual(self.probe(respond=False).returncode, 1)

    def test_missing_or_weakened_tls_policy_rejected(self):
        for env in (self.config(minimum='TLSv1.2'), dict(os.environ, OPENSSL_CONF='/no-such-dns-config')):
            result = subprocess.run([self.unit, 'dot.test', '127.0.0.1', '9'],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('DNS TLS policy', result.stderr)

    def test_invalid_groups_fail_closed(self):
        result = subprocess.run([self.unit, 'dot.test', '127.0.0.1', '9'],
                                env=self.config(groups='not-a-group'), capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)

    def test_immutable_config_and_single_profile(self):
        config = (OVERLAY / 'etc/unbound/unbound.conf').read_text()
        for option in ('val-sig-skew-min:', 'val-sig-skew-max:', 'auto-trust-anchor-file:'):
            self.assertNotIn(option, config)
        for option in ('serve-expired: no', 'chroot: ""', 'username: ""', 'control-enable: no',
                       'interface: 127.0.0.1', 'interface: ::1'):
            self.assertIn(option, config)
        profile = (OVERLAY / 'etc/unbound/quad9-853.conf').read_text()
        self.assertEqual(profile.count('forward-addr:'), 4)
        self.assertEqual(profile.count('@853#dns.quad9.net'), 4)
        self.assertIn('forward-first: no', profile)
        self.assertNotIn('8853', profile)
        self.assertIn('unbound;', (OVERLAY / 'etc/init.d/S03msd-etc-overlay').read_text())

    def test_gate_order_and_no_nts_sync_dependency(self):
        source = (ROOT / 'package/msd-dns/launch.c').read_text()
        self.assertNotIn('sync-state', source)
        self.assertLess(source.index('time-known'), source.index('SSL_CTX *ctx = tls_context();'))
        self.assertLess(source.index('drop_privileges(1);'), source.index('execl("/usr/sbin/unbound"'))
        self.assertNotIn('/data', source)
        self.assertIn('PR_CAPBSET_DROP', source)

    def init_script(self, blocked):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            commands = root / 'bin'
            commands.mkdir()
            daemon = commands / 'start-stop-daemon'
            daemon.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n'
                              'case " $* " in *" -t "*) exit 1 ;; esac\n')
            daemon.chmod(0o755)
            gate = root / 'firewall'
            gate.write_text(f'#!/bin/sh\nexit {int(blocked)}\n')
            gate.chmod(0o755)
            script = root / 'init'
            script.write_text((OVERLAY / 'etc/init.d/S48msd-dns').read_text().replace(
                '/usr/libexec/msd/msd-firewall', str(gate)).replace(
                '/run/msd-dns', str(root / 'runtime')).replace(
                '/etc/unbound', str(OVERLAY / 'etc/unbound')))
            calls = root / 'calls'
            result = subprocess.run(['/bin/sh', script, 'start'], text=True, capture_output=True,
                                    env=dict(os.environ, PATH=str(commands) + ':' + os.environ['PATH'],
                                             CALLS=str(calls)))
            self.assertEqual(result.returncode, 0, result.stderr)
            if blocked:
                self.assertNotIn(' -S ', ' ' + calls.read_text())
                self.assertFalse((root / 'runtime').exists())
                self.assertIn('DNS unavailable / DNSを利用できません', result.stderr)
            else:
                self.assertIn('-S ', calls.read_text())
                self.assertEqual((root / 'runtime/forward.conf').read_bytes(),
                                 (OVERLAY / 'etc/unbound/quad9-853.conf').read_bytes())
                self.assertEqual((root / 'runtime/forward.conf').stat().st_mode & 0o777, 0o644)

    def test_firewall_failure_prevents_start_and_ram_writes(self):
        self.init_script(True)

    def test_firewall_success_publishes_single_root_profile(self):
        self.init_script(False)


if __name__ == '__main__':
    unittest.main()
