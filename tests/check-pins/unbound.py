import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('pins', ROOT / '.github/scripts/check-pins.py')
PINS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PINS)


class UnboundPins(unittest.TestCase):
    def test_override_monitor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(PINS.unbound_rows(root), [])
            path = root / 'board/cardputerzero/package-overrides.mk'
            path.parent.mkdir(parents=True)
            path.write_text('override UNBOUND_VERSION = 1.26.2\n')
            for release, expected in [('1.26.2', '最新'), ('1.27.0', '更新あり'),
                                      ('unexpected', '確認できず')]:
                with patch.object(PINS, 'fetch', return_value=f'<a href="unbound-{release}.tar.gz">tar</a>'):
                    self.assertEqual(PINS.unbound_rows(root)[0][3], expected)
            with patch.object(PINS, 'fetch', side_effect=OSError('offline')):
                self.assertEqual(PINS.unbound_rows(root)[0][3], '確認できず')
            for text in ('override UNBOUND_VERSION = invalid\n',
                         'override UNBOUND_VERSION = 1.26.2\n' * 2):
                path.write_text(text)
                self.assertEqual(PINS.unbound_rows(root)[0][3], '確認できず')
            path.write_text('')
            self.assertEqual(PINS.unbound_rows(root), [])


if __name__ == '__main__':
    unittest.main()
