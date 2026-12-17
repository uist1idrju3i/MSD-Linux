import unittest

from r54_report import summarize


class R54(unittest.TestCase):
    def rows(self, control=False):
        rows = [
            dict(kind="auth", phase="saving-start", uptime=0.5),
            dict(kind="auth", phase="progress-ended", uptime=0.75),
        ]
        for phase, uptime, value in (
            ("before-auth", 0.1, 0), ("auth-pre-pause-ended", 0.2, 0),
            ("tick", 1, 0 if control else 336), ("tick", 32, 336),
            ("init-ended", 60, 336), ("login-observed", 70, 336), ("login-idle-ended", 115, 336),
            ("diagnostic-sync-ended", 116, 336), ("synced-idle-ended", 151, 336),
        ):
            rows.append(dict(kind="point", phase=phase, uptime=uptime, p7=value, dm0=value,
                             commits=2 if value else 1))
        return rows

    def test_fixed_and_negative_control(self):
        for control in (False, True):
            with self.subTest(control=control):
                result = summarize(self.rows(control))
                self.assertEqual(result["progress_seconds"], 0.25)
                for device in ("p7", "dm0"):
                    self.assertEqual(result["post_progress_" + device], 336 if control else 0)
                    for phase in ("pre_auth", "login", "login_idle", "diagnostic_sync", "synced_idle"):
                        self.assertEqual(result[phase + "_" + device], 0)
                self.assertEqual(result["commits_after"], int(control))

    def test_empty_missing_device_and_bad_duration(self):
        with self.assertRaises(KeyError):
            summarize([])
        rows = self.rows()
        rows[4]["dm0"] = None
        with self.assertRaisesRegex(ValueError, "missing mounted device"):
            summarize(rows)
        rows = self.rows()
        rows[0]["uptime"] = 10
        with self.assertRaisesRegex(ValueError, "negative progress duration"):
            summarize(rows)
