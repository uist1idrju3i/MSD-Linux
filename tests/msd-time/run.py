#!/usr/bin/env python3
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / 'board/cardputerzero/rootfs-overlay/etc/init.d/S47msd-time'
CONFIG = ROOT / 'board/cardputerzero/rootfs-overlay/etc/msd-time.conf'


class TimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.unit = cls.base / 'unit'
        cls.sandbox = cls.base / 'sandbox'
        wrapped = ('open', 'close', 'ioctl', 'clock_settime', 'read', 'clock_gettime',
                   'timerfd_settime', 'getifaddrs', 'freeifaddrs')
        subprocess.run([os.environ.get('CC', 'cc'), '-Wall', '-Wextra', '-Werror',
                        str(ROOT / 'tests/msd-time/unit.c'), '-o', str(cls.unit),
                        *['-Wl,--wrap=' + name for name in wrapped]], check=True)
        subprocess.run([os.environ.get('CC', 'cc'), '-Wall', '-Wextra', '-Werror',
                        str(ROOT / 'tests/msd-time/sandbox.c'), '-o', str(cls.sandbox)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def probe(self, scenario):
        with tempfile.TemporaryDirectory() as directory:
            known = Path(directory) / 'time-known'
            result = subprocess.run([str(self.unit), scenario], text=True, capture_output=True,
                                    timeout=5, env=dict(os.environ, TIME_KNOWN_TEST_PATH=str(known)))
            result.time_known = known.exists()
            if result.time_known:
                self.assertEqual(known.stat().st_mode & 0o777, 0o600)
            return result

    def test_valid_rtc_sets_system_clock(self):
        result = self.probe('rtc-valid')
        self.assertEqual((result.returncode, result.stdout), (0, 'rtc=1 clock_sets=1\n'))

    def test_invalid_absent_and_invalid_calendar_never_guess_time(self):
        for scenario in ('rtc-vlf', 'rtc-absent', 'rtc-calendar'):
            with self.subTest(scenario=scenario):
                result = self.probe(scenario)
                self.assertEqual((result.returncode, result.stdout), (0, 'rtc=0 clock_sets=0\n'))

    def test_clock_set_error_is_fatal(self):
        result = self.probe('rtc-clock-error')
        self.assertEqual(result.returncode, 1)
        self.assertIn('RTC system time', result.stderr)

    def test_time_landlock_same_uid_controls(self):
        allowed, denied = self.base / 'allowed', self.base / 'denied'
        for path in (allowed, denied):
            path.mkdir()
        known = denied / 'known'
        known.write_text('known\n')
        uid = os.getuid()
        if uid == 0:
            uid = 204
            for path in (allowed, denied, known):
                os.chown(path, uid, uid)
            self.base.chmod(0o711)
        for mode, error in (('confined', 13), ('unconfined', 0)):
            with self.subTest(mode=mode):
                result = subprocess.run([str(self.sandbox), mode, str(allowed), str(denied)],
                                        text=True, capture_output=True, timeout=5)
                if mode == 'confined' and result.returncode == 77:
                    self.skipTest('Landlock ABI 5 unavailable')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for op in ('opendir', 'read', 'truncate', 'create', 'rename', 'link'):
                    self.assertIn(f'NTS_SANDBOX uid={uid} op={op} errno={error}', result.stdout)

    def test_only_explicit_clock_change_releases_wait(self):
        for scenario, reads, rearms in [('wait-change', 1, 1), ('wait-expiry', 2, 2),
                                       ('wait-interrupt', 2, 1), ('wait-arm-cancel', 1, 2),
                                       ('wait-expiry-arm-cancel', 1, 2)]:
            with self.subTest(scenario=scenario):
                result = self.probe(scenario)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f'time_wait_done=1 reads={reads} rearms={rearms}\n')
                self.assertTrue(result.time_known)

    def test_settime_cancellation_records_time_and_rearms_with_a_bound(self):
        for scenario, changed, rearms in [('arm-normal', 0, 1), ('arm-cancel', 1, 2),
                                          ('arm-cancel-persistent', 1, 3)]:
            with self.subTest(scenario=scenario):
                result = self.probe(scenario)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f'changed={changed} rearms={rearms}\n')
                self.assertEqual(result.time_known, bool(changed))

    def test_settime_other_errors_fail_without_recording_time(self):
        for scenario in ('arm-error', 'arm-invalid'):
            with self.subTest(scenario=scenario):
                result = self.probe(scenario)
                self.assertEqual(result.returncode, 1)
                self.assertIn('time change notification', result.stderr)
                self.assertFalse(result.time_known)

    def test_cancel_qemu_cli_rejects_incomplete_or_short_runs(self):
        runner = ROOT / 'tests/msd-time/cancel_qemu.py'
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'unused'
            for arguments, expected in [([], 2), (['--help'], 0),
                                        (['--build', '/unused', '--out', str(output),
                                          '--boots', '9'], 2)]:
                with self.subTest(arguments=arguments):
                    result = subprocess.run(['python3', str(runner), *arguments],
                                            capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, expected, result.stderr.decode())
                    self.assertFalse(output.exists())

    def test_time_notification_error_is_fatal(self):
        result = self.probe('wait-error')
        self.assertEqual(result.returncode, 1)
        self.assertIn('wait for approximate time', result.stderr)

    def test_network_waits_for_non_loopback_non_link_local_address(self):
        for scenario in ('net-empty', 'net-error', 'net-loopback', 'net-v4ll', 'net-v6ll', 'net-down'):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.probe(scenario).stdout, 'network=0\n')
        for scenario in ('net-v4', 'net-v6'):
            self.assertEqual(self.probe(scenario).stdout, 'network=1\n')

    def test_four_independent_nts_only_servers(self):
        servers = [shlex.split(line) for line in CONFIG.read_text().splitlines() if line.startswith('server ')]
        self.assertEqual([s[1] for s in servers], ['time.cloudflare.com', 'nts.netnod.se',
                                                  'ptbtime1.ptb.de', 'ntppool1.time.nl'])
        self.assertTrue(all(s[2:] == ['nts', 'iburst'] for s in servers))
        self.assertIn('tos minsane 3', CONFIG.read_text())
        self.assertNotRegex(CONFIG.read_text(), r'\b(pool|noval|refclock|noselect)\b')

    def test_tls_trust_and_ram_only_state(self):
        config = CONFIG.read_text()
        self.assertIn('nts ca /etc/ssl/certs/ca-certificates.crt', config)
        self.assertIn('nts mintls TLS1.3', config)
        self.assertIn('nts tlsecdhcurves SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1', config)
        self.assertIn('disable monitor stats', config)
        self.assertNotRegex(config, r'(?m)^(statistics|filegen|nts enable)\b')
        self.assertIn('unrestrict default limited', config)
        for line in config.splitlines():
            if line.startswith(('driftfile ', 'nts cookie ', 'logfile ', 'statsdir ')):
                self.assertTrue(line.split()[-1].startswith('/run/'))
        self.assertNotRegex(config, r'/(data|var|home)/')

    def test_account_is_locked_fixed_no_home_no_supplementary_groups(self):
        users = [shlex.split(line) for line in (ROOT / 'board/cardputerzero/users.txt').read_text().splitlines()]
        ntp = next(user for user in users if user[0] == 'ntp')
        self.assertEqual(ntp[:9], ['ntp', '204', 'ntp', '204', '*', '-', '/bin/false', '-', 'Authenticated'])
        self.assertEqual(sum(user[1] == '204' for user in users), 1)
        self.assertEqual(sum(user[3] == '204' for user in users), 1)

    def test_c_only_recipe_keeps_standard_recipe_and_target_python_unselected(self):
        recipe = (ROOT / 'package/msd-ntpsec/msd-ntpsec.mk').read_text()
        config = (ROOT / 'configs/msd_cardputerzero_defconfig').read_text()
        self.assertIn('MSD_NTPSEC_VERSION = $(NTPSEC_VERSION)', recipe)
        self.assertIn('--enable-pylib=none', recipe)
        self.assertIn('--enable-seccomp', recipe)
        self.assertNotIn('BR2_PACKAGE_NTPSEC=y', config)
        self.assertNotIn('BR2_PACKAGE_PYTHON3=y', config)
        self.assertNotIn('python3', next(line for line in recipe.splitlines() if line.startswith('MSD_NTPSEC_DEPENDENCIES')))
        self.assertEqual((ROOT / 'package/msd-ntpsec/msd-ntpsec.hash').read_bytes(),
                         (ROOT / 'vendor/buildroot/package/ntpsec/ntpsec.hash').read_bytes())

    def test_ro_bind_and_kernel_rtc_policy(self):
        overlay = (INIT.parent / 'S03msd-etc-overlay').read_text()
        self.assertIn('msd-time.conf', next(line for line in overlay.splitlines() if line.startswith('for policy')))
        fragment = (ROOT / 'board/cardputerzero/linux.fragment').read_text()
        for token in ('CONFIG_RTC_HCTOSYS=y', 'CONFIG_RTC_SYSTOHC=y', 'CONFIG_RTC_DRV_DS1307=y'):
            self.assertIn(token, fragment)

    def test_firewall_blocked_never_launches_daemon_and_stops_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            events = base / 'events'
            firewall = base / 'firewall'
            firewall.write_text('#!/bin/sh\necho firewall >> "$EVENTS"\nexit 1\n')
            firewall.chmod(0o755)
            helper = base / 'helper'
            helper.write_text('#!/bin/sh\necho forbidden-launch >> "$EVENTS"\n')
            helper.chmod(0o755)
            ssd = base / 'start-stop-daemon'
            ssd.write_text('#!/bin/sh\necho "ssd $*" >> "$EVENTS"\nexit 1\n')
            ssd.chmod(0o755)
            script = base / 'init'
            script.write_text(INIT.read_text().replace('/usr/libexec/msd/msd-firewall', str(firewall))
                              .replace('/usr/libexec/msd/msd-time-launch', str(helper)))
            result = subprocess.run(['/bin/sh', str(script), 'start'], capture_output=True, text=True,
                                    env={**os.environ, 'PATH': str(base) + ':' + os.environ['PATH'],
                                         'EVENTS': str(events)})
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = events.read_text().splitlines()
            self.assertEqual(lines[0], 'firewall')
            self.assertNotIn('forbidden-launch', lines)
            self.assertTrue(any('/usr/sbin/ntpd' in line for line in lines))
            self.assertIn('NTS refused', result.stderr)


    def test_init_launches_after_firewall_and_propagates_launch_error(self):
        for code in (0, 1):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                base = Path(directory)
                events = base / 'events'
                for name, body in [('firewall', 'echo firewall >> "$EVENTS"\nexit 0'),
                                   ('helper', f'echo launch >> "$EVENTS"\nexit {code}'),
                                   ('chown', 'exit 0'), ('start-stop-daemon', 'exit 1')]:
                    path = base / name
                    path.write_text('#!/bin/sh\n' + body + '\n')
                    path.chmod(0o755)
                script = base / 'init'
                script.write_text(INIT.read_text().replace('/usr/libexec/msd/msd-firewall', str(base / 'firewall'))
                                  .replace('/usr/libexec/msd/msd-time-launch', str(base / 'helper'))
                                  .replace('/run/msd-time', str(base / 'runtime')))
                result = subprocess.run(['/bin/sh', str(script), 'start'], capture_output=True,
                                        env=dict(os.environ, PATH=str(base) + ':' + os.environ['PATH'], EVENTS=str(events)))
                self.assertEqual(result.returncode, code, result.stderr.decode())
                self.assertEqual(events.read_text().splitlines(), ['firewall', 'launch'])

    def test_init_rejects_unknown_operation_without_launch(self):
        result = subprocess.run(['/bin/sh', str(INIT), 'invalid'], capture_output=True)
        self.assertEqual(result.returncode, 1)


if __name__ == '__main__':
    unittest.main()
