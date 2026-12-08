#!/usr/bin/env python3
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

import archive


class ArchiveTests(unittest.TestCase):
    def test_empty_aggregate(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(archive.aggregate(Path(directory)), [])

    def test_empty_evidence_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            with self.assertRaisesRegex(ValueError, 'no evidence'):
                archive.create(work, work / 'evidence.tar.gz')

    def test_manifest_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / 'fixture.log').write_text('fixture completed\n')
            with contextlib.redirect_stdout(io.StringIO()) as output:
                archive.create(work, work / 'evidence.tar.gz')
            self.assertIn('NTS_ARCHIVE_VERIFIED=', output.getvalue())

    def test_private_key_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / 'fixture.log').write_text('-----BEGIN PRIVATE KEY-----\n')
            with self.assertRaisesRegex(ValueError, 'private key'):
                archive.create(work, work / 'evidence.tar.gz')

    def test_symlink_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / 'fixture.log').symlink_to(Path(__file__).resolve())
            with self.assertRaisesRegex(ValueError, 'symlink'):
                archive.create(work, work / 'evidence.tar.gz')


if __name__ == '__main__':
    unittest.main()
