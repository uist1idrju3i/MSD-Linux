#!/usr/bin/env python3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class Hardening(unittest.TestCase):
    def test_qemu_arguments(self):
        runner = str(Path(__file__).with_name('qemu.py'))
        for args, code in (([], 2), (['--help'], 0),
                           (['--build', '.', '--out', '.', '--slot', 'invalid'], 2)):
            result = subprocess.run([sys.executable, runner, *args], capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)

    def test_fragment(self):
        source = (ROOT / 'board/cardputerzero/linux.fragment').read_text()
        for line in ('# CONFIG_DEVMEM is not set', 'CONFIG_DEBUG_FS=y',
                     '# CONFIG_DEBUG_FS_ALLOW_ALL is not set',
                     'CONFIG_DEBUG_FS_DISALLOW_MOUNT=y', '# CONFIG_BPF_SYSCALL is not set',
                     'CONFIG_MAGIC_SYSRQ=y', '# CONFIG_MAGIC_SYSRQ_SERIAL is not set',
                     'CONFIG_MAGIC_SYSRQ_DEFAULT_ENABLE=0x20'):
            self.assertIn(line + '\n', source)

    def test_mount_flags(self):
        mounts = {line.split()[1]: set(line.split()[3].split(',')) for line in
                  (ROOT / 'board/cardputerzero/rootfs-overlay/etc/fstab').read_text().splitlines()
                  if line and not line.startswith('#')}
        for path in ('/tmp', '/dev/shm'):
            self.assertTrue({'noexec', 'nosuid', 'nodev', 'mode=1777'} <= mounts[path])
        self.assertNotIn('noexec', mounts['/run'])

    def test_exec_probe_controls(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / 'probe'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2',
                            str(Path(__file__).with_name('probe.c')), '-o', str(binary)], check=True)
            for args, expected in ((['--payload'], 0), (['--unexpected-exec'], 2),
                                   (['--deny-exec'], 2), (['--deny-exec', '/nonexistent'], 1),
                                   (['--deny-exec', str(binary)], 2)):
                result = subprocess.run([str(binary), *args], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stderr)
            unreadable = Path(temporary) / 'not-executable'
            unreadable.write_text('not an executable\n')
            result = subprocess.run([str(binary), '--deny-exec', str(unreadable)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b':EACCES', result.stdout)


if __name__ == '__main__':
    unittest.main()
