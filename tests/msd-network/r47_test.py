#!/usr/bin/env python3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from r47_report import ipv6_queries, observations, summarize, transport_observation


class Observations(unittest.TestCase):
    def test_cli_writes_lf_and_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / 'run'
            run.mkdir()
            (run / 'guest.log').write_text('R47_QUERY variant=combined phase=cold iteration=1 elapsed_ms=1 status=0\n')
            out = root / 'result.csv'
            command = [sys.executable, str(Path(__file__).with_name('r47_report.py')),
                       '--out', str(out), str(run)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            original = out.read_bytes()
            self.assertIn(b'R47_QUERY', original)
            self.assertNotIn(b'\r\n', original)
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(out.read_bytes(), original)

    def test_product_query_normal_empty_bad_answer_and_missing_arguments(self):
        script = Path(__file__).with_name('r47-guest.sh').read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'status').write_text('available=1\n')
            (root / 'stat').write_text('0 0 0 0 0 0 0\n')
            query = root / 'dns-query'
            query.write_text('#!/bin/sh\ncase "$2" in\n'
                             'empty) exit 0;;\nbad) echo "rcode=2 ad=0 answers=0";;\n'
                             'dnssec-failed.org) echo "rcode=2 ad=0 answers=0";;\n'
                             '*) echo "rcode=0 ad=1 answers=1";;\nesac\n')
            query.chmod(0o700)
            command = ('pidof() { echo 7; }\n' + script.replace('/run/msd-dns/status', str(root / 'status'))
                       .replace('/sys/class/block/mmcblk0/stat', str(root / 'stat'))
                       .replace('/run/hwsim', str(root)))
            for name, expected in (('example.org', 0), ('empty', 1), ('bad', 1)):
                with self.subTest(name=name):
                    result = subprocess.run(['sh', '-c', command, 'r47', 'product', 'both', name],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, expected)
            result = subprocess.run(['sh', '-c', command, 'r47', 'product', 'both'],
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_ipv6_queries_transport_empty_and_duplicate(self):
        marker = 'DNS_IPV6_COLD iteration=1 elapsed_ms=800 status=0\n'
        rows = list(observations(marker +
            'DNS_IPV6_COLD iteration=2 elapsed_ms=46000 status=1\nDNS_IPV6_DOT_QUERIES=92\n'))
        self.assertEqual([(r['value'], r['status']) for r in rows],
                         [(800, 'pass'), (46000, 'failed'), (92, 'observed')])
        row, = observations('DNS_IPV6_DOT_QUERIES=0\n')
        self.assertEqual((row['value'], row['status']), (0, 'observed'))
        with self.assertRaises(ValueError):
            list(observations(marker + marker))

    def test_normalized_ipv6_events_normal_empty_and_malformed(self):
        valid = dict(family=6, size=24, tls='TLSv1.3')
        self.assertEqual(ipv6_queries([valid, dict(valid, size=17),
                                      dict(valid, family=4), dict(valid, tls='TLSv1.2')]), 1)
        self.assertEqual(ipv6_queries([]), 0)
        with self.assertRaises(KeyError):
            ipv6_queries([{}])

    def test_historical_transport_is_not_verified_and_empty_is_absent(self):
        row = transport_observation([dict(family=6, size=24)])
        self.assertEqual((row['metric'], row['value'], row['status']), ('dot_events', 1, 'unverified'))
        self.assertIsNone(transport_observation([]))
        row = transport_observation([dict(family=6, size=24, tls='TLSv1.3')])
        self.assertEqual((row['value'], row['status']), (1, 'pass'))
        with self.assertRaises(KeyError):
            transport_observation([{}])

    def test_baseline_removes_only_r47_tuning_and_handles_empty_or_missing_input(self):
        script = Path(__file__).with_name('r47-guest.sh').read_text()
        command = script.split('case "$1" in', 1)[0] + '\nbaseline_config "$1"'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.conf'
            config = 'server:\n  do-ip6: yes\n  module-config: "validator iterator"\n'
            path.write_text(config + '  discard-timeout: 0\n  tcp-auth-query-timeout: 1000\n'
                            '  infra-cache-max-rtt: 2000\n  outbound-msg-retry: 2\n')
            result = subprocess.run(['sh', '-c', command, 'r47', str(path)],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, config)
            path.write_text('')
            result = subprocess.run(['sh', '-c', command, 'r47', str(path)],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, '')
            path.unlink()
            self.assertNotEqual(subprocess.run(['sh', '-c', command, 'r47', str(path)],
                                              capture_output=True).returncode, 0)

    def test_values_and_failed_queries_are_kept_separate(self):
        rows = list(observations(
            'R47_QUERY variant=discard phase=wifi iteration=1 elapsed_ms=1200 status=0\n'
            'R47_QUERY variant=discard phase=wifi iteration=2 elapsed_ms=46000 status=1\n'
            'R47_WRITE variant=discard phase=wifi sectors=0\n'))
        self.assertEqual([row['status'] for row in rows], ['pass', 'failed', 'pass'])
        summary = summarize(rows)['discard/wifi']
        self.assertEqual((summary['total'], summary['failed'], summary['median_ms']), (2, 1, 1200))

    def test_empty_and_only_failures_have_no_successful_latency(self):
        self.assertEqual(list(observations('')), [])
        self.assertEqual(summarize([]), {})
        rows = list(observations('R47_QUERY variant=baseline phase=cold iteration=1 elapsed_ms=46000 status=1\n'))
        self.assertIsNone(summarize(rows)['baseline/cold']['median_ms'])

    def test_duplicates_and_regressed_counters_are_errors(self):
        line = 'R47_QUERY variant=retry phase=cold iteration=1 elapsed_ms=900 status=0\n'
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            list(observations(line + line))
        with self.assertRaisesRegex(ValueError, 'regressed'):
            list(observations('R47_WRITE variant=retry phase=cold sectors=-1\n'))

    def test_write_failure_and_command_echo_are_not_success(self):
        row, = observations('R47_WRITE variant=retry phase=cold sectors=8\n')
        self.assertEqual(row['status'], 'failed')
        self.assertEqual(list(observations("printf 'R47_QUERY variant=%s phase=%s\n'\n")), [])

    def test_capped_log_prefix_does_not_hide_observations(self):
        rows = list(observations('truncatedR47_QUERY variant=baseline phase=cold iteration=1 elapsed_ms=45000 status=1\n'
                                 'R47_DISCARD variant=baseline phase=cold iteration=1 replies=1\n'))
        self.assertEqual([row['metric'] for row in rows], ['query', 'discarded'])
        self.assertEqual(rows[1]['value'], 1)

    def test_daemon_restarts_and_incomplete_or_duplicate_pids(self):
        ready = 'R47_READY variant=discard phase=cold iteration=1 pid=7\n'
        finish = 'R47_FINISHED variant=discard phase=cold iteration=1 pid={}\n'
        for pid, changed in ((7, 0), (8, 1)):
            row, = observations(ready + finish.format(pid))
            self.assertEqual(row['value'], changed)
        row, = observations(ready)
        self.assertEqual((row['value'], row['status']), ('', 'incomplete'))
        with self.assertRaises(ValueError):
            list(observations(ready + ready + finish.format(7)))


if __name__ == '__main__':
    unittest.main()
