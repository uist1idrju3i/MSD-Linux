#!/usr/bin/env python3
import base64
import fcntl
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Anchor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.run_dir = cls.root / 'run'
        cls.data = cls.root / 'data'
        cls.baseline = cls.root / 'baseline'
        cls.run_dir.mkdir(mode=0o755)
        cls.data.mkdir(mode=0o700)
        key = b'\x03\x01\x00\x01' + bytes(range(128))
        cls.encoded = base64.b64encode(key).decode()
        wire = struct.pack('!HBB', 257, 3, 8) + key
        total = sum(b << (8 if i % 2 == 0 else 0) for i, b in enumerate(wire))
        tag = (total + ((total >> 16) & 65535)) & 65535
        cls.baseline.write_text(f'. IN DS {tag} 8 2 {hashlib.sha256(b"\0" + wire).hexdigest()}\n')
        cls.config = cls.root / 'config.h'
        cls.config.write_text('\n'.join(f'#define {name} "{path}"' for name, path in (
            ('ANCHOR_BASELINE', cls.baseline), ('ANCHOR_PARENT', cls.run_dir),
            ('ANCHOR_RUN', cls.run_dir / 'anchor'), ('ANCHOR_DATA_PARENT', cls.data),
            ('ANCHOR_DATA', cls.data / 'msd-dns'))) +
            f'\n#define ANCHOR_ROOT_UID {os.getuid()}\n#define ANCHOR_DNS_UID {os.getuid()}\n'
            f'#define ANCHOR_DNS_GID {os.getgid()}\n#define ANCHOR_RAM_FS 0\n')
        cls.binary = cls.root / 'anchor-tool'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-include', str(cls.config),
                        str(ROOT / 'package/msd-dns/anchor.c'), '-o', str(cls.binary), '-lcrypto'], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        import shutil
        for path in (self.run_dir / 'anchor', self.data / 'msd-dns'):
            if path.exists():
                shutil.rmtree(path)

    def call(self, operation, success=True, env=None):
        result = subprocess.run([self.binary, operation], text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        return result

    def state(self, count=2, changed=100, queried=200, flags=257, state=2, zone='.'):
        return (f'; autotrust trust anchor file\n;;id: {zone} 1\n;;last_queried: {queried}\n'
                f'{zone} 86400 IN DNSKEY {flags} 3 8 {self.encoded}'
                f' ;;state={state} [VALID] ;;count={count} ;;lastchange={changed} ;;date\n')

    def put(self, text, saved=False):
        parent = (self.data / 'msd-dns') if saved else (self.run_dir / 'anchor')
        parent.mkdir(mode=0o700, exist_ok=True)
        path = parent / 'root.key'
        path.write_text(text)
        path.chmod(0o600)
        return path

    def test_seed_and_restart_keep_ram(self):
        self.assertIn('baseline', self.call('init').stdout)
        self.assertFalse((self.data / 'msd-dns').exists())
        self.assertIn('保存を省略', self.call('checkpoint').stdout)
        self.assertFalse((self.data / 'msd-dns').exists())
        self.put(self.state())
        self.assertIn('ram', self.call('init').stdout)

    def test_checkpoint_restore_and_probe_only_changes(self):
        self.call('init')
        self.put(self.state())
        result = self.call('checkpoint')
        self.assertIn('100%', result.stdout)
        path = self.data / 'msd-dns/root.key'
        before = path.stat()
        self.put(self.state(queried=9999))
        self.assertEqual(self.call('checkpoint').stdout, '')
        self.assertEqual(path.stat().st_ino, before.st_ino)
        self.assertEqual(path.read_text(), self.state())
        (self.run_dir / 'anchor/root.key').unlink()
        self.assertIn('checkpoint', self.call('init').stdout)
        self.assertEqual((self.run_dir / 'anchor/root.key').read_text(), self.state())

    def test_key_state_count_and_holddown_are_saved(self):
        self.call('init')
        for kwargs in ({}, {'count': 3}, {'count': 3, 'changed': 999},
                       {'flags': 385, 'state': 4}):
            expected = self.state(**kwargs)
            self.put(expected)
            self.assertIn('100%', self.call('checkpoint').stdout)
            self.assertEqual((self.data / 'msd-dns/root.key').read_text(), expected)

    def test_invalid_checkpoint_retained_and_baseline_used(self):
        for text in ('', self.state(zone='example.org.'), self.state().replace('count=2', 'count=-1'),
                     self.state().replace(self.encoded, 'AAAA'), self.state() + '. IN A 1.2.3.4\n',
                     self.state(state=6), self.state().replace(' 3 8 ', ' 2 8 '),
                     self.state().replace(self.encoded, base64.b64encode(b'different successor').decode()),
                     self.state().replace('lastchange=100', 'lastchange=-1'),
                     self.state().replace(';;id: . 1', ';;id: example.org. 1'),
                     self.state().replace('state=2', 'state=2 ;;state=2')):
            with self.subTest(text=text):
                path = self.put(text, saved=True)
                ram = self.run_dir / 'anchor/root.key'
                if ram.exists():
                    ram.unlink()
                self.assertIn('baseline', self.call('init').stdout)
                self.assertEqual(path.read_text(), text)
                self.assertEqual(ram.read_text(), self.baseline.read_text())
                self.put(self.state())
                self.assertIn('Skipping DNS checkpoint', self.call('checkpoint').stdout)
                self.assertEqual(path.read_text(), text)

    def test_symlink_mode_size_and_atomic_replace(self):
        self.call('init')
        (self.run_dir / 'anchor/root.key').unlink()
        path = self.put(self.state(), saved=True)
        path.chmod(0o666)
        self.assertIn('baseline', self.call('init').stdout)
        path.unlink()
        path.symlink_to(self.baseline)
        self.call('init')
        self.assertTrue(path.is_symlink())
        path.unlink()
        self.put('x' * 65537, saved=True)
        self.call('init')
        path.unlink()
        self.put(self.state())
        self.call('checkpoint')
        old = path.open()
        self.put(self.state(count=9))
        self.call('checkpoint')
        self.assertEqual(old.read(), self.state())
        old.close()
        self.assertEqual(path.read_text(), self.state(count=9))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(path.parent.glob('.root.key.*')), [])

    def test_key_order_is_ignored_but_new_key_is_saved(self):
        self.call('init')
        first = self.state()
        second = first.splitlines()[-1].replace(self.encoded, base64.b64encode(b'other KSK').decode())
        self.put(first + second + '\n')
        self.call('checkpoint')
        path = self.data / 'msd-dns/root.key'
        inode = path.stat().st_ino
        self.put('\n'.join(first.splitlines()[:-1]) + '\n' + second + '\n' + first.splitlines()[-1] + '\n')
        self.assertEqual(self.call('checkpoint').stdout, '')
        self.assertEqual(path.stat().st_ino, inode)
        self.put(first)
        self.assertIn('100%', self.call('checkpoint').stdout)

    def test_hardlink_and_missing_state_are_rejected(self):
        path = self.put(self.state(), saved=True)
        os.link(path, self.root / 'hardlink')
        self.addCleanup((self.root / 'hardlink').unlink)
        self.assertIn('baseline', self.call('init').stdout)
        self.assertEqual(path.stat().st_nlink, 2)
        self.put('. IN DNSKEY 257 3 8 ' + self.encoded + '\n')
        self.assertIn('保存を省略', self.call('checkpoint').stdout)

    def test_missing_and_unmatched_ram_skip_without_creating_checkpoint(self):
        self.assertIn('Skipping DNS checkpoint', self.call('checkpoint').stdout)
        self.put(self.state().replace(self.encoded, base64.b64encode(b'successor only').decode()))
        self.assertIn('保存を省略', self.call('checkpoint').stdout)
        self.assertFalse((self.data / 'msd-dns').exists())

    def test_preflight_failures_skip_without_modifying_saved_state(self):
        saved = self.put(self.state(), saved=True)
        self.put(self.state(count=9))
        inode = saved.stat().st_ino
        for content in ('', self.state(zone='example.org.'), self.state(state=6)):
            with self.subTest(content=content):
                self.put(content)
                result = self.call('checkpoint')
                self.assertIn('Skipping DNS checkpoint', result.stdout)
                self.assertIn('保存を省略', result.stdout)
                self.assertEqual(saved.read_text(), self.state())
                self.assertEqual(saved.stat().st_ino, inode)
        self.put(self.state(count=9))
        for path in (self.run_dir / 'anchor.lock', saved.parent):
            with self.subTest(path=path):
                lock = os.open(path, os.O_RDONLY)
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.assertIn('保存を省略', self.call('checkpoint').stdout)
                    self.assertEqual(saved.stat().st_ino, inode)
                    self.assertEqual(saved.read_text(), self.state())
                finally:
                    os.close(lock)
        self.run_dir.chmod(0o777)
        try:
            self.assertIn('保存を省略', self.call('checkpoint').stdout)
            self.assertEqual(saved.read_text(), self.state())
        finally:
            self.run_dir.chmod(0o755)

    def test_save_io_failures_are_fatal_and_atomic(self):
        library = self.root / 'fault.so'
        subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror',
                        str(ROOT / 'tests/msd-dns/anchor_fault.c'), '-o', str(library), '-ldl'], check=True)
        self.call('init')
        self.put(self.state(), saved=True)
        self.put(self.state(count=9))
        saved = self.data / 'msd-dns/root.key'
        for operation in ('write', 'fsync', 'renameat'):
            with self.subTest(operation=operation):
                result = self.call('checkpoint', success=False,
                                   env=dict(os.environ, LD_PRELOAD=str(library), ANCHOR_FAULT=operation))
                self.assertIn('0%', result.stdout)
                self.assertNotIn('100%', result.stdout)
                self.assertEqual(saved.read_text(), self.state())
                self.assertEqual(list(saved.parent.glob('.root.key.*')), [])
        result = self.call('checkpoint', success=False, env=dict(os.environ,
                           LD_PRELOAD=str(library), ANCHOR_FAULT='fsync', ANCHOR_FAULT_AFTER='2'))
        self.assertNotIn('100%', result.stdout)
        self.assertEqual(saved.read_text(), self.state(count=9))


if __name__ == '__main__':
    unittest.main()
