#!/usr/bin/env python3
import ast
import io
import json
import os
import platform
import qemu
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import patch

import dot_fixture

from failover_fixture import Fixtures, answer as fixture_answer

from pcap import counts
from qemu import checkpoint_hash
from privacy_trace import instrument as trace_instrument, redact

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
        cls.policy = cls.base / 'policy'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                        str(ROOT / 'tests/msd-dns/policy.c'), '-o', str(cls.policy)], check=True)
        cls.recheck = cls.base / 'recheck'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                        str(ROOT / 'tests/msd-dns/recheck.c'), '-o', str(cls.recheck),
                        '-lssl', '-lcrypto'], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_route_notifications_without_new_capabilities(self):
        result = subprocess.run([str(self.unit), 'route-open'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DNS_ROUTE_UNPRIVILEGED=1', result.stdout)

    @unittest.skipIf(platform.machine() == 'aarch64', 'native filter controls require the product guest')
    def test_probe_seccomp_rejects_unsupported_host_architecture(self):
        subprocess.run([str(self.unit), 'probe-seccomp'], check=True)

    def test_landlock_denies_unlisted_paths_with_same_uid_control(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ('allowed', 'known'):
                (Path(directory) / name).write_text(name)
            for mode, error in (('confined', 13), ('unconfined', 0)):
                result = subprocess.run([str(self.unit), 'sandbox-control', mode, directory],
                                        capture_output=True, text=True)
                if result.returncode == 77:
                    self.skipTest('Landlock ABI 5 unavailable on host')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for op in ('opendir', 'read', 'truncate', 'create', 'rename', 'link'):
                    self.assertIn(f'DNS_SANDBOX uid={os.getuid()} op={op} errno={error}', result.stdout)
                fd_error = 9 if mode == 'confined' else 0
                self.assertIn(f'DNS_SANDBOX uid={os.getuid()} op=inherited-fd errno={fd_error}', result.stdout)

    def test_off_wait_coalescing_minimum_interval_and_failure_fallback(self):
        result = subprocess.run([str(self.recheck)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DNS_OFF_RECHECK periodic=10s coalesced=128 minimum=2s', result.stdout)
        self.assertIn('DNS_ROUTE_POLLERR enobufs=retained empty=retained read-error=fallback hup/nval=closed', result.stdout)

    def test_route_notification_failures_use_periodic_fallback(self):
        result = subprocess.run([str(self.unit), 'route-failure'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DNS_ROUTE_FAILURE=periodic', result.stdout)

    def test_route_notification_coalescing_and_malformed_messages(self):
        result = subprocess.run([str(self.unit), 'route-messages'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DNS_ROUTE_EVENTS=coalesced', result.stdout)

    def config(self, minimum='TLSv1.3', groups='X25519:secp384r1'):
        path = self.base / 'openssl.cnf'
        path.write_text('openssl_conf=init\nconfig_diagnostics=1\n[init]\nssl_conf=tls\n'
                        '[tls]\nsystem_default=policy\n[policy]\n'
                        f'MinProtocol={minimum}\nCipherString=DEFAULT:@SECLEVEL=2\nGroups={groups}\n')
        return dict(os.environ, OPENSSL_CONF=str(path))

    def probe(self, maximum=ssl.TLSVersion.TLSv1_3, authname='dot.test', respond=True, wrong_ca=False,
              rcode=0):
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
                            packet[9] = 1
                            packet[5] = rcode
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

    def test_ipv6_fixture_records_authenticated_dns_frames(self):
        server = dot_fixture.create(self.base / 'ca', self.base / 'key', ipv6=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        context = ssl.create_default_context(cafile=str(self.base / 'ca'))
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        try:
            with patch.object(dot_fixture.urllib.request, 'urlopen', return_value=io.BytesIO(bytes(12))):
                with socket.create_connection(server.server_address[:2], timeout=3) as connection:
                    with context.wrap_socket(connection, server_hostname='dot.test') as tls:
                        tls.sendall(struct.pack('!H', 12) + bytes(12))
                        self.assertEqual(dot_fixture.exact(tls, 14), struct.pack('!H', 12) + bytes(12))
            self.assertEqual(server.events, [dict(family=6, peer='::1', size=12, tls='TLSv1.3')])
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)
        self.assertFalse(worker.is_alive())

    def test_dot_framing_empty_and_short_stream(self):
        reader, writer = socket.socketpair()
        try:
            self.assertEqual(dot_fixture.exact(reader, 0), b'')
            writer.sendall(b'x')
            writer.shutdown(socket.SHUT_WR)
            with self.assertRaisesRegex(ConnectionError, 'short DNS frame'):
                dot_fixture.exact(reader, 2)
        finally:
            reader.close()
            writer.close()

    def test_qemu_process_match_excludes_kernel_worker(self):
        expression = '^Name:[[:space:]]*unbound$'
        self.assertIn(expression, (ROOT / 'tests/msd-dns/qemu.py').read_text())
        for text, expected in (('Name:\tunbound\n', 0), ('', 1),
                               ('Name:\tkworker/u16:2-events_unbound\n', 1)):
            result = subprocess.run(['grep', '-q', expression], input=text, text=True,
                                    capture_output=True)
            self.assertEqual(result.returncode, expected)

    def test_qemu_process_snapshot_retries_a_replaced_child(self):
        script = qemu.PROCESS_CHECKS + r'''
cat() {
    case "$1" in
        /run/msd-dns/launcher.pid) echo 11 ;;
        /proc/11/status) echo monitor ;;
        /proc/11/task/11/children) echo "$children" ;;
        /proc/12/status) echo 'Name: unbound' ;;
        /proc/12/limits) return 1 ;;
        /proc/13/status) echo 'Name: unbound' ;;
        /proc/13/limits) echo 'Max file size 65536 65536 bytes' ;;
        *) return 1 ;;
    esac
}
process_stamp() { echo 123; }
children=12
sleep() { children=13; }
set -eu
attempt=0
while ! dns_snapshot; do
    attempt=$((attempt+1))
    test "$attempt" -eq 1
    sleep 1
done
test "$unbound_status" = 'Name: unbound'
test "$unbound_limits" = 'Max file size 65536 65536 bytes'
test "$monitor_status" = monitor
'''
        result = subprocess.run(['/bin/sh', '-c', script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('children=12', result.stdout)
        self.assertIn('children=13', result.stdout)
        self.assertIn('pid=13 start=123', result.stdout)
        self.assertNotIn('pid=12 start=123', result.stdout)

    def test_qemu_failure_diagnostics_preserve_status(self):
        tree = ast.parse((ROOT / 'tests/msd-dns/qemu.py').read_text())
        diagnostics = next(ast.literal_eval(node.value) for node in tree.body
                           if isinstance(node, ast.Assign) and any(
                               isinstance(target, ast.Name) and target.id == 'STARTUP_DIAGNOSTICS'
                               for target in node.targets))
        for command, status in (('', 0), ('exit 0', 0), ('dns_phase=fixture; exit 7', 7)):
            with self.subTest(command=command):
                result = subprocess.run(['/bin/sh', '-c', diagnostics + command],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, status)
                if status:
                    self.assertIn('DNS_FAILURE phase=fixture status=7', result.stdout)
                    self.assertIn('DNS_FAILURE_DIAGNOSTICS_DONE=1', result.stdout)
                else:
                    self.assertEqual(result.stdout, '')

    def test_reboot_checkpoint_hash_requires_one_complete_marker(self):
        marker = b'DNS_CHECKPOINT_REBOOT_SHA256=' + b'a' * 64 + b'\r\n'
        self.assertEqual(checkpoint_hash(marker), 'a' * 64)
        for text in (b'', b'DNS_QEMU_DONE=1\n', marker + marker,
                     marker.replace(b'a' * 64, b'g' * 64), marker[:-5]):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    checkpoint_hash(text)

    def test_qemu_query_diagnostics_preserve_failure_stage_and_status(self):
        command = (qemu.STARTUP_DIAGNOSTICS + qemu.QUERY_CHECKS.replace(
            '/run/dns-query', 'fixture') +
            '\nset -eu\nfixture() { printf "%s\\n" "$ANSWER"; return "$QUERY_STATUS"; }\n'
            'dns_query query-ipv4 127.0.0.1 cloudflare.com "$1" "rcode=0 ad=1 answers="\n')
        with tempfile.TemporaryDirectory() as directory:
            for answer, status, expected in (
                    ('rcode=0 ad=1 answers=3', 0, 0),
                    ('rcode=2 ad=0 answers=0', 0, 1),
                    ('DNS_TIMEOUT_OR_INVALID=1', 7, 7)):
                with self.subTest(answer=answer, status=status):
                    result = subprocess.run(
                        ['/bin/sh', '-c', command, '_', str(Path(directory) / 'answer')],
                        env=dict(os.environ, ANSWER=answer, QUERY_STATUS=str(status)),
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode, expected)
                    self.assertIn(answer, result.stdout)
                    if expected:
                        self.assertIn(f'DNS_FAILURE phase=query-ipv4 status={expected}',
                                      result.stdout)
                    else:
                        self.assertNotIn('DNS_FAILURE phase=', result.stdout)

    def test_qemu_distinguishes_upstream_readiness_from_dns_query_failure(self):
        command = qemu.QUERY_CHECKS + r'''
set -eu
grep() { test "$i" -ge "$READY_AT"; }
sleep() { :; }
cat() { :; }
trap 'printf "phase=%s\n" "$dns_phase"' EXIT
dns_wait_for_profile
'''
        for ready_at, status in ((2, 0), (91, 1)):
            with self.subTest(ready_at=ready_at):
                result = subprocess.run(['/bin/sh', '-c', command],
                                        env=dict(os.environ, READY_AT=str(ready_at)),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                self.assertIn(f'DNS_UPSTREAM_READY={int(not status)}', result.stdout)
                self.assertIn('phase=upstream-readiness', result.stdout)

    def test_privacy_trace_redacts_context_without_disabling_guard(self):
        serial = qemu.module('trace_test_serial', ROOT / 'board/cardputerzero/qemu/serial-session.py')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'privacy.json'
            trace_instrument(serial, path)
            credentials = serial.Credentials()
            credentials.recovery = b'ABCDEFGHIJKLMNOPABCDEFGHIJKLMNOP'
            self.assertEqual(redact(b'', credentials), b'')
            self.assertEqual(redact(b'normal text', credentials), b'normal text')
            capture = serial.Capture(credentials, False)
            capture.feed('serial', b'normal\n' * 54)
            self.assertFalse(path.exists())
            recovery = b'-'.join(credentials.recovery[i:i + 4] for i in range(0, 32, 4))
            with self.assertRaises(serial.PrivacyError):
                capture.feed('serial', b'Password: ' + credentials.password + b'\n' +
                             credentials.pin + b'\n' + recovery.lower() + b'\n')
            raw = path.with_name('privacy-context.json').read_bytes()
            record = json.loads(raw)
            self.assertIn(b'<PW>', raw)
            for secret in (credentials.password, credentials.pin, recovery.lower()):
                self.assertNotIn(secret, raw)
            self.assertEqual(record['context'][0]['line'], 46)
            self.assertIn(dict(line=55, text='Password: <PW>'), record['context'])
            self.assertEqual(record['metadata']['rule'], 'pin-echo')
            self.assertTrue(capture.failed)
            self.assertIn(b'transcript withheld', capture.render())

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
        self.assertIn('DOT_RESULT=2', result.stdout)

    def test_decision_policy(self):
        result = subprocess.run([self.policy], check=True, capture_output=True, text=True)
        self.assertIn('flapping=bounded', result.stdout)

    def test_exclusive_profile_inventory(self):
        result = subprocess.run([self.unit, 'profiles'], check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout.splitlines(), [
            'dns.quad9.net 853 9.9.9.9 149.112.112.112 2620:fe::fe 2620:fe::9',
            'dns.quad9.net 8853 9.9.9.9 149.112.112.112 2620:fe::fe 2620:fe::9',
            'security.cloudflare-dns.com 853 1.1.1.2 1.0.0.2 2606:4700:4700::1112 2606:4700:4700::1002'])

    def test_response_classification(self):
        for rcode, expected in ((5, 3), (3, 4), (2, 4)):
            result = self.probe(rcode=rcode)
            self.assertEqual(result.returncode, 1)
            self.assertIn(f'DOT_RESULT={expected}', result.stdout)

    def test_profile_text_size_bounds(self):
        for profile in range(3):
            result = subprocess.run([self.unit, 'profile-text', str(profile), '1024'],
                                    check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.count('forward-addr:'), 4)
            self.assertTrue(result.stdout.startswith('forward-zone:\n'))
            for size in (0, 1, 128):
                result = subprocess.run([self.unit, 'profile-text', str(profile), str(size)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn('DNS profile size', result.stderr)

    def test_profile_path_protection(self):
        file = self.base / 'profile'
        file.write_text('forward-zone:\n')
        file.chmod(0o644)
        command = [self.unit, 'check-path']
        self.assertEqual(subprocess.run([*command, file]).returncode, int(os.geteuid() != 0))
        file.chmod(0o666)
        self.assertEqual(subprocess.run([*command, file]).returncode, 1)
        link = self.base / 'profile-link'
        link.symlink_to(file)
        self.assertEqual(subprocess.run([*command, link]).returncode, 1)
        self.assertEqual(subprocess.run([*command, self.base / 'absent']).returncode, 1)

    def test_failover_fixture_control_loopback(self):
        fixture = Fixtures(self.base / 'ca', self.base / 'key', self.base / 'ca', self.base / 'key')
        control = fixture.control()
        try:
            self.assertEqual(control.server_address[0], '127.0.0.1')
            url = f'http://127.0.0.1:{control.server_address[1]}'
            with urllib.request.urlopen(url + '/events', timeout=5) as response:
                self.assertEqual(json.load(response), [])
            with urllib.request.urlopen(url + '/refused', timeout=5) as response:
                self.assertEqual(json.load(response), dict(case='refused'))
            self.assertEqual(fixture.mode, ['refused', 'good', 'good'])
            with urllib.request.urlopen(url + '/events', timeout=5) as response:
                self.assertEqual(json.load(response)[0]['case'], 'refused')
        finally:
            control.shutdown()
            control.server_close()
            fixture.close()

    def test_failover_fixture_answers(self):
        root = bytes.fromhex('4d53010000010000000000000000060001')
        soa = fixture_answer(root, 0)
        self.assertEqual(soa[6:8], b'\0\1')
        self.assertEqual(soa[17:21], bytes.fromhex('c00c0006'))
        self.assertEqual(len(soa), 51)
        query = root[:12] + b'\x05cache\x07example\x03org\0\0\1\0\1'
        for profile in range(3):
            response = fixture_answer(query, profile)
            self.assertEqual(response[-4:], socket.inet_aton(f'198.51.100.{10 + profile}'))
            self.assertEqual(response[6:8], b'\0\1')
        for rcode in (2, 3, 5):
            response = fixture_answer(root, 0, rcode)
            self.assertEqual(response[3] & 15, rcode)
            self.assertEqual(response[6:8], b'\0\0')

    def test_failover_fixture_rejects_empty_packet(self):
        with self.assertRaises(IndexError):
            fixture_answer(b'', 0)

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
        self.assertIn('auto-trust-anchor-file: "/run/msd-dns/anchor/root.key"', config)
        for option in ('val-sig-skew-min:', 'val-sig-skew-max:', '\n  trust-anchor-file:'):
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

    def test_unreachable_ipv6_retry_budget_preserves_validation(self):
        config = (OVERLAY / 'etc/unbound/unbound.conf').read_text()
        values = {}
        for line in config.splitlines():
            if line.startswith('  ') and ':' in line:
                name, value = line.strip().split(':', 1)
                values.setdefault(name, []).append(value.strip())
        for name, value in {
                'discard-timeout': '0', 'tcp-auth-query-timeout': '1000',
                'infra-cache-max-rtt': '2000', 'outbound-msg-retry': '2',
                'do-ip4': 'yes', 'do-ip6': 'yes', 'tls-upstream': 'yes',
                'tls-use-sni': 'yes', 'tls-protocols': '"TLSv1.3"',
                'module-config': '"validator iterator"', 'serve-expired': 'no',
                'num-queries-per-thread': '128', 'outgoing-num-tcp': '16',
                'incoming-num-tcp': '16'}.items():
            self.assertEqual(values[name], [value], name)
        self.assertNotIn('prefer-ip4', values)
        self.assertNotIn('outgoing-interface', values)

    def test_rss_check_refreshes_pid_after_cold_restarts(self):
        self.assertLess(qemu.PROBE.index('@IPV6_REPEAT@'),
                        qemu.PROBE.index('pid=$(pidof unbound)'))
        self.assertLess(qemu.PROBE.index('pid=$(pidof unbound)'),
                        qemu.PROBE.index('DNS_RSS_AFTER_NTS_KIB='))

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
                self.assertFalse((root / 'runtime/forward.conf').exists())
                self.assertEqual((root / 'runtime').stat().st_mode & 0o777, 0o755)

    def test_firewall_failure_prevents_start_and_ram_writes(self):
        self.init_script(True)

    def test_firewall_success_defers_profile_to_root_controller(self):
        self.init_script(False)


if __name__ == '__main__':
    unittest.main()
