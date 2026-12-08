#!/usr/bin/env python3
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class StateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.binary = cls.base / 'state-unit'
        cls.real = cls.base / 'state'
        flags = [os.environ.get('CC', 'cc'), '-Wall', '-Wextra', '-Werror',
                 '-DMSD_TIME_DIR="' + str(cls.base / 'status') + '"',
                 '-DMSD_TIME_DAEMON="/proc/self/exe"']
        subprocess.run([*flags, str(ROOT / 'tests/rauc-update/time-state.c'), '-o', str(cls.binary),
                        '-Wl,--wrap=fstat', '-Wl,--wrap=clock_gettime'], check=True)
        subprocess.run([*flags, str(ROOT / 'package/msd-time/state.c'), '-o', str(cls.real)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_sys_sync_and_leap_warnings_are_accepted(self):
        for case in ('synced', 'leap-add', 'leap-delete'):
            with self.subTest(case=case):
                self.assertEqual(subprocess.run([self.binary, case]).returncode, 0)

    def test_missing_stale_untrusted_or_unsynchronized_state_is_rejected(self):
        for case in ('missing', 'unsynced', 'stale', 'future', 'forged', 'forged-directory',
                     'dead', 'writable', 'empty', 'malformed', 'truncated', 'uncommitted',
                     'symlink', 'plain-peer', 'no-peer', 'stratum-zero'):
            with self.subTest(case=case):
                self.assertEqual(subprocess.run([self.binary, case]).returncode, 1)

    @unittest.skipIf(os.getuid() == 0, 'requires a real non-root caller')
    def test_non_root_cannot_forge_trusted_state(self):
        self.assertEqual(subprocess.run([self.binary, 'synced']).returncode, 0)
        self.assertEqual(subprocess.run([self.real]).returncode, 1)

    def test_update_entry_uses_the_state_verdict_before_fetch(self):
        spec = importlib.util.spec_from_file_location('update_fixture', Path(__file__).with_name('run.py'))
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        url = 'https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/x.raucb'
        for case in ('unsynced', 'missing', 'stale', 'forged', 'synced'):
            with self.subTest(case=case):
                fixture = update.UpdateTests()
                fixture.setUp()
                try:
                    fixture.shim(fixture.lib / 'msd-time-state',
                                 'exec "' + str(self.binary) + '" "' + case + '"\n')
                    result = fixture.invoke(url, success=case == 'synced')
                    if case != 'synced':
                        self.assertEqual(result.returncode, 75)
                        self.assertEqual(fixture.log.read_text(), '')
                        self.assertIn('NTS時刻同期が必要', result.stderr)
                finally:
                    fixture.doCleanups()


if __name__ == '__main__':
    unittest.main()
