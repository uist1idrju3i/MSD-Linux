import subprocess
import tempfile
import unittest
from pathlib import Path

import r48_nts_qemu as r48
import t75_diagnostics as diag

ROOT = diag.dual.ROOT


class Diagnostics(unittest.TestCase):
    def test_wifi_copy_compiles_without_changing_timeouts(self):
        original = (ROOT / "package/msd-network/wifi.c").read_text()
        source = diag.wifi_source(original)
        self.assertEqual(source.count("milliseconds() + 2000"), original.count("milliseconds() + 2000"))
        self.assertEqual(source.count("milliseconds() + 3000"), original.count("milliseconds() + 3000"))
        self.assertIn('t75_note("firewall-check", result, error, start)', source)
        self.assertIn('starts(command, "LOG_LEVEL ") ? "log-level" : "other-request"', source)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wifi.c"
            path.write_text(source)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-I" + str(ROOT / "package/msd-network"), "-I" + str(diag.HERE),
                            str(path), "-lcrypto", "-o", str(Path(directory) / "wifi")], check=True)

    def test_empty_or_drifted_source_is_rejected(self):
        original = (ROOT / "package/msd-network/wifi.c").read_text()
        for source in ("", original.replace("static int control_open(", "static int changed(")):
            with self.assertRaises(ValueError):
                diag.wifi_source(source)

    def test_guest_keeps_authentication_and_records_exit_status(self):
        original = r48.diagnostic_setup((diag.HERE / "dual-guest.sh").read_text())
        source = diag.guest_script(original)
        self.assertIn('/run/hwsim/helper manage "$2" || status=$?', source)
        self.assertIn('test "$status" = 0', source)
        self.assertIn('T75_STEP phase=manage-begin uptime=', source)
        self.assertIn('T75_STEP phase=manage-end status=', source)
        self.assertNotIn("hwsim-input/t75-wifi", source)
        subprocess.run(["sh", "-n"], input=source, text=True, check=True)
        for source in ("", original.replace('        sleep 8', '        sleep 9')):
            with self.assertRaises(ValueError):
                diag.guest_script(source)

    def test_log_format_has_no_payload(self):
        header = (diag.HERE / "t75-diag.h").read_text()
        for value in ("command", "reply", "password", "ssid", "psk"):
            self.assertNotIn(value, header.lower())
        self.assertIn('errno = saved;', header)
        self.assertIn('0600', header)


if __name__ == "__main__":
    unittest.main()
