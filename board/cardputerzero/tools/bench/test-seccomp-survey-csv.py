import hashlib
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "survey_csv", Path(__file__).with_name("seccomp-survey-csv.py"))
survey = importlib.util.module_from_spec(spec)
spec.loader.exec_module(survey)


class SurveySetsTest(unittest.TestCase):
    def test_children_threads_and_unobserved_are_distinct(self):
        log = b"""
SURVEY_PHASE normal
SURVEY_PID normal 11 msd-dns-launch 1 1 0 0 1
SURVEY_PID normal 12 unbound 11 1 0 0 2
SURVEY_THREAD normal 12 13
SURVEY_CALL normal 11 ppoll
SURVEY_CALL normal 13 futex
SURVEY_CHILD normal 11 14
SURVEY_CALL normal 14 socket
SURVEY_CALL normal 14 landlock_restrict_self
SURVEY_CHILD normal 11 15
SURVEY_EXEC normal 15 msd-firewall
SURVEY_CALL normal 15 sendmsg
SURVEY_CHILD normal 11 16
SURVEY_CALL normal 16 prctl
SURVEY_DONE=1
"""
        result = {(row[1], row[2]): row[3:] for row in survey.rows("A", log)}
        self.assertEqual(
            result["normal", "dns-probe"],
            ("observed", "landlock_restrict_self;socket",
             hashlib.sha256(b"landlock_restrict_self;socket").hexdigest(),
             hashlib.sha256(log).hexdigest()))
        self.assertEqual(result["normal", "unbound"][:2], ("observed", "futex"))
        self.assertEqual(result["normal", "msd-firewall"][:2], ("observed", "sendmsg"))
        self.assertEqual(result["normal", "dns-child-unclassified"][:2], ("observed", "prctl"))
        self.assertEqual(result["normal", "rauc-nbd"][:2], ("not-observed", ""))
        self.assertEqual(result["stop", "unbound"][:2], ("not-run", ""))

    def test_privileged_dhcp_proxy_child_does_not_inflate_proxy_set(self):
        log = b"""
SURVEY_PHASE reconnect
SURVEY_PID reconnect 458 dhcpcd-privileged
SURVEY_CALL reconnect 458 clone
SURVEY_THREAD reconnect 458 459
SURVEY_CALL reconnect 459 futex
SURVEY_CHILD reconnect 458 1822
SURVEY_CALL reconnect 1822 chroot
SURVEY_CALL reconnect 1822 setuid
SURVEY_CHILD reconnect 458 1839
SURVEY_EXEC reconnect 1839 other
SURVEY_CALL reconnect 1839 execve
SURVEY_DONE=1
"""
        result = {row[2]: row[3:5] for row in survey.rows("A", log) if row[1] == "reconnect"}
        self.assertEqual(result["dhcpcd-privileged"], ("observed", "clone;futex"))
        self.assertEqual(result["dhcpcd-privileged-child"], ("observed", "chroot;setuid"))
        self.assertEqual(result["other"], ("observed", "execve"))

    def test_attach_failure_marks_phase_partial(self):
        log = b"SURVEY_PHASE error\nSURVEY_TRACE_ERRORS error\nSURVEY_CALL error 3 close\nSURVEY_DONE=1\n"
        self.assertIn("partial", next(row for row in survey.rows("B", log)
                                     if row[1:3] == ("error", "unattributed")))

    def test_missing_completion_marks_started_phase_partial(self):
        log = b"SURVEY_PHASE normal\nSURVEY_CALL normal 3 close\n"
        result = {(row[1], row[2]): row[3] for row in survey.rows("A", log)}
        self.assertEqual(result["normal", "unattributed"], "partial")
        self.assertEqual(result["stop", "msd-wifi"], "not-run")


if __name__ == "__main__":
    unittest.main()
