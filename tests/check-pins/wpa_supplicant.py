import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('pins', ROOT / '.github/scripts/check-pins.py')
PINS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PINS)


class WpaSupplicantPins(unittest.TestCase):
    def test_missing_and_empty_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(PINS, 'fetch') as fetch:
                self.assertEqual(PINS.wpa_supplicant_rows(root), [])
                path = root / 'board/cardputerzero/package-overrides.mk'
                path.parent.mkdir(parents=True)
                path.write_text('override UNBOUND_VERSION = 1.26.2\n')
                self.assertEqual(PINS.wpa_supplicant_rows(root), [])
                fetch.assert_not_called()

    def test_releases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'board/cardputerzero/package-overrides.mk'
            path.parent.mkdir(parents=True)
            path.write_text('override WPA_SUPPLICANT_VERSION = 2.12.2\n')
            for release, expected in [('2.12.2', '最新'), ('2.12.3', '更新あり'),
                                      ('2.13', '更新あり')]:
                html = (f'<a href="wpa_supplicant-{release}.tar.gz">tar</a>'
                        '<a href="wpa_supplicant-2.9.tar.gz">old</a>'
                        '<a href="wpa_supplicant-3.0-rc1.tar.gz">rc</a>')
                with self.subTest(release=release), patch.object(PINS, 'fetch', return_value=html):
                    self.assertEqual(PINS.wpa_supplicant_rows(root)[0][1:4],
                                     ('2.12.2', release, expected))
            path.write_text('override WPA_SUPPLICANT_VERSION = 2.12\n')
            with patch.object(PINS, 'fetch', return_value='<a href="wpa_supplicant-2.12.tar.gz">'):
                self.assertEqual(PINS.wpa_supplicant_rows(root)[0][3], '最新')

    def test_invalid_and_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'board/cardputerzero/package-overrides.mk'
            path.parent.mkdir(parents=True)
            for text in ('override WPA_SUPPLICANT_VERSION = invalid\n',
                         'override WPA_SUPPLICANT_VERSION = 2.12.2\n' * 2):
                path.write_text(text)
                with patch.object(PINS, 'fetch') as fetch:
                    self.assertEqual(PINS.wpa_supplicant_rows(root)[0][3], '確認できず')
                    fetch.assert_not_called()
            path.write_text('override WPA_SUPPLICANT_VERSION = 2.12.2\n')
            for html in ('', '<a href="hostapd-2.12.2.tar.gz">'):
                with patch.object(PINS, 'fetch', return_value=html):
                    self.assertEqual(PINS.wpa_supplicant_rows(root)[0][1:4],
                                     ('2.12.2', '確認できず', '確認できず'))
            with patch.object(PINS, 'fetch', return_value='<a href="wpa_supplicant-2.12.tar.gz">'):
                self.assertEqual(PINS.wpa_supplicant_rows(root)[0][3], '確認できず')
            with patch.object(PINS, 'fetch', side_effect=OSError('offline')):
                self.assertEqual(PINS.wpa_supplicant_rows(root)[0][3], '確認できず')


if __name__ == '__main__':
    unittest.main()
