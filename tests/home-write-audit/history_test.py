#!/usr/bin/env python3
from pathlib import Path
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

from history_report import validate, PHASES, MARKERS
from history_qemu import marked_command, interactive_child

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / 'board/cardputerzero/rootfs-overlay'


class HistoryProfile(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.run = self.root / 'run'
        self.base = self.run / 'msd-ash-history'
        self.base.mkdir(parents=True)
        self.run.chmod(0o755)
        self.base.chmod(0o755)
        self.uid = os.getuid()
        self.directory = self.base / str(self.uid)
        self.directory.mkdir(mode=0o700)
        self.mounts = self.root / 'mounts'
        self.mounts.write_text(f'tmpfs {self.run} tmpfs rw,nosuid,nodev 0 0\n')
        self.helper = self.root / 'helper.sh'
        self.helper.write_text(self.rewrite((OVERLAY / 'usr/libexec/msd/ash-history.sh').read_text()))
        self.profile = self.root / 'profile.sh'
        self.profile.write_text(self.rewrite((OVERLAY / 'etc/profile.d/msd-ash-history.sh').read_text()))

    def rewrite(self, text):
        return (text.replace('/usr/libexec/msd/ash-history.sh', str(self.root / 'helper.sh'))
                .replace('/proc/mounts', str(self.root / 'mounts')).replace('/run', str(self.run)))

    def evaluate(self, uid=None, bad_stat=''):
        script = '''
stat() {
    case "$3" in
        "$TEST_RUN"|"$TEST_BASE") command stat -c '0:%a' "$3" ;;
        *) command stat "$@" ;;
    esac
}
id() { printf '%s\n' "$TEST_UID"; }
''' + bad_stat + '\nHISTFILE=/data/home/muromi/.ash_history\n. "$TEST_PROFILE"\n' + '''
printf 'HISTFILE=<%s>\n' "$HISTFILE"
/bin/sh -c 'printf "EXPORTED=<%s>\\n" "$HISTFILE"'
'''
        result = subprocess.run(['/bin/sh', '-c', script], text=True, capture_output=True,
            env=dict(os.environ, TEST_RUN=str(self.run), TEST_BASE=str(self.base),
                     TEST_UID=str(self.uid if uid is None else uid), TEST_PROFILE=str(self.profile)))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def assert_disabled(self, **kwargs):
        self.assertEqual(self.evaluate(**kwargs), 'HISTFILE=<>\nEXPORTED=<>\n')

    def test_safe_directory_and_exported_inheritance(self):
        expected = str(self.directory / 'history')
        self.assertEqual(self.evaluate(), f'HISTFILE=<{expected}>\nEXPORTED=<{expected}>\n')
        self.assertFalse((self.directory / 'history').exists())

    def test_safe_existing_history(self):
        history = self.directory / 'history'
        history.write_text('retained\n')
        history.chmod(0o600)
        self.assertIn(str(history), self.evaluate())
        self.assertEqual(history.read_text(), 'retained\n')

    def test_missing_directory_created_with_private_mode(self):
        self.directory.rmdir()
        self.assertIn(str(self.directory / 'history'), self.evaluate())
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.directory.stat().st_uid, self.uid)

    def test_wrong_owner(self):
        other = self.base / str(self.uid + 1)
        other.mkdir(mode=0o700)
        self.assert_disabled(uid=self.uid + 1)

    def test_directory_symlink_and_non_directory(self):
        self.directory.rmdir()
        self.directory.symlink_to(self.root, target_is_directory=True)
        self.assert_disabled()
        self.directory.unlink()
        self.directory.write_text('not a directory')
        self.assert_disabled()

    def test_modes_are_not_repaired(self):
        for mode in (0o755, 0o770, 0o777, 0o1700):
            with self.subTest(mode=oct(mode)):
                self.directory.chmod(mode)
                self.assert_disabled()
                self.assertEqual(self.directory.stat().st_mode & 0o7777, mode)

    def test_parent_symlink_and_writable_parent(self):
        self.base.chmod(0o777)
        self.assert_disabled()
        self.directory.rmdir()
        self.base.rmdir()
        self.base.symlink_to(self.root, target_is_directory=True)
        self.assert_disabled()

    def test_non_tmpfs_missing_and_nested_mount(self):
        for mounts in ('', f'/dev/data {self.run} btrfs rw 0 0\n',
                       f'tmpfs {self.run} tmpfs rw 0 0\n/dev/data {self.run} btrfs rw 0 0\n',
                       f'/dev/data {self.run} btrfs rw 0 0\ntmpfs {self.run} tmpfs rw 0 0\n',
                       f'tmpfs {self.run} tmpfs rw 0 0\n/dev/data {self.directory} btrfs rw 0 0\n'):
            with self.subTest(mounts=mounts):
                self.mounts.write_text(mounts)
                self.assert_disabled()
        self.mounts.unlink()
        self.assert_disabled()

    def test_history_symlink_fifo_and_insecure_mode(self):
        history = self.directory / 'history'
        history.symlink_to(self.root / 'absent')
        self.assert_disabled()
        history.unlink()
        os.mkfifo(history)
        self.assert_disabled()
        history.unlink()
        history.write_text('preserve')
        history.chmod(0o644)
        self.assert_disabled()
        self.assertEqual(history.read_text(), 'preserve')

    def test_history_wrong_owner_and_stat_error(self):
        history = self.directory / 'history'
        history.touch(mode=0o600)
        self.assert_disabled(bad_stat='''
original_stat() { command stat "$@"; }
stat() {
    case "$3" in
        "$TEST_RUN"|"$TEST_BASE") command stat -c '0:%a' "$3" ;;
        */history) printf '999999:600\n' ;;
        *) original_stat "$@" ;;
    esac
}
''')
        self.assert_disabled(bad_stat='stat() { return 1; }')

    def test_init_never_repairs_preexisting_paths(self):
        source = (OVERLAY / 'etc/init.d/S05msd-ash-history').read_text()
        self.assertIn('if mkdir -m 0700', source)
        self.assertNotIn('chmod', source)
        self.assertNotIn('/data', source)


class HistoryEvidence(unittest.TestCase):
    def test_failed_cli_preserves_partial_points_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'result.json').write_text(json.dumps(dict(results=[dict(boot='fresh', status=1)],
                points=[dict(boot='fresh', phase='login', uptime=10, p7=12, dm0=13)])))
            output = root / 'rows.csv'
            raw = root / 'rows.json'
            command = [sys.executable, str(Path(__file__).with_name('history_report.py')),
                       '--out', str(output), '--json-out', str(raw), str(root)]
            result = subprocess.run(command, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            with output.open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual((rows[0]['state'], rows[0]['p7'], rows[0]['dm0']), ('failed', '12', '13'))
            self.assertEqual(json.loads(raw.read_text())['runs'][0]['result']['points'][0]['dm0'], 13)
            previous = output.read_bytes()
            self.assertNotIn(b'\r', previous)
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(output.read_bytes(), previous)

    def test_child_waits_for_ready_after_password_flush_and_before_exit(self):
        events = []
        session = SimpleNamespace(
            receive=lambda prompt, timeout: events.append(('receive', prompt)),
            _send=lambda value: events.append(('send', value)),
            capture=SimpleNamespace(credentials=SimpleNamespace(password=b'fixture-password')))
        interactive_child(session, lambda body: events.append(('command', body)),
                          b'sudo sh', 'id', b'password:')
        self.assertEqual(events, [('receive', b'$ '), ('send', b'sudo sh'),
            ('receive', b'password:'), ('send', b'fixture-password'), ('receive', b'$ '),
            ('command', 'id'), ('receive', b'$ '), ('send', b'exit'), ('receive', b'$ ')])

    def test_child_ready_failure_never_sends_body(self):
        sent = []
        calls = []

        def receive(prompt, timeout):
            calls.append(prompt)
            if len(calls) == 2:
                raise TimeoutError('child not ready')

        session = SimpleNamespace(receive=receive, _send=sent.append)
        with self.assertRaises(TimeoutError):
            interactive_child(session, lambda body: self.fail('body sent before readiness'), b'sh', ':')
        self.assertEqual(sent, [b'sh'])

    def test_command_echo_cannot_match_status_and_errors_are_preserved(self):
        marker = 'T59H_CMD_123'
        for command, status in (('true', 0), ('false', 1), (':', 0)):
            frame = marked_command(command, marker)
            self.assertNotIn(marker, frame)
            result = subprocess.run(['/bin/sh', '-c', frame], text=True, capture_output=True)
            self.assertEqual(result.stdout, f'\n{marker}:{status}\n')

    def evidence(self):
        result = dict(results=[dict(boot=name, status=0) for name in ('fresh', 'reboot')], points=[])
        for name, phases in (('fresh', PHASES), ('reboot', ('login', 'idle'))):
            for index, phase in enumerate(phases):
                sectors = 410 if phase in ('cleared-environment', 'residual-sync') else 10
                result['points'].append(dict(boot=name, phase=phase, uptime=10 + index * 40,
                                             p7=sectors, dm0=sectors))
        ticks = '\n'.join(f'T59F_POINT phase=tick uptime={i} p7=10 dm0=10' for i in range(10, 51))
        logs = dict(fresh='\n'.join(MARKERS) + '\nT59F_AUTH event=progress-ended uptime=9\n' + ticks,
                    reboot='T59H_REBOOT_RAM_ABSENT_DATA_RETAINED\n' + ticks)
        processes = {name: dict(reaped=True, qmp_quit=True, returncode=0, fallback=[])
                     for name in ('fresh', 'reboot')}
        return result, logs, processes

    def test_complete_evidence(self):
        rows = validate(*self.evidence())
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[8]['delta_p7'], 400)
        self.assertEqual(rows[9]['delta_p7'], 0)

    def test_empty_and_failed_results_rejected(self):
        for results in ([], [dict(boot='fresh', status=1), dict(boot='reboot', status=0)]):
            result, logs, processes = self.evidence()
            result['results'] = results
            with self.assertRaises(ValueError):
                validate(result, logs, processes)

    def test_missing_markers_samples_and_unreaped_exit(self):
        for condition in ('marker', 'samples', 'reaped', 'fallback', 'exit', 'phase'):
            with self.subTest(condition=condition):
                result, logs, processes = self.evidence()
                if condition == 'marker':
                    logs['fresh'] = logs['fresh'].replace(MARKERS[0], '')
                elif condition == 'samples':
                    logs['fresh'] = ''
                elif condition == 'phase':
                    result['points'].pop()
                else:
                    key, value = {'reaped': ('reaped', False), 'fallback': ('fallback', ['SIGTERM']),
                                  'exit': ('returncode', 1)}[condition]
                    processes['fresh'][key] = value
                with self.assertRaises(ValueError):
                    validate(result, logs, processes)

    def test_write_and_missing_negative_control_rejected(self):
        for index, value in ((1, 11), (8, 10)):
            result, logs, processes = self.evidence()
            result['points'][index]['p7'] = value
            with self.assertRaises(ValueError):
                validate(result, logs, processes)

    def test_delayed_write_in_observer_rejected(self):
        result, logs, processes = self.evidence()
        logs['fresh'] = logs['fresh'].replace('uptime=20 p7=10', 'uptime=20 p7=11')
        with self.assertRaises(ValueError):
            validate(result, logs, processes)


if __name__ == '__main__':
    unittest.main()
