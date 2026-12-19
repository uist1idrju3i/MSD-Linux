#!/usr/bin/env python3
"""Privacy controls independent of the serial detector's format list."""

import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "serial_session", ROOT / "board/cardputerzero/qemu/serial-session.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
KEY = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
DISPLAY = b"ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567"
NEGATIVES = (b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567",
             b"ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567",
             b"ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567")


class DevelopmentImageTest(unittest.TestCase):
    def test_fixture_upload_needs_only_base64_and_verifies_payload(self):
        session = object.__new__(M.Session)
        session.admin_commands = {}
        content = bytes(range(256)) * 100
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "fixture with spaces"

            def admin(operation, timeout):
                command = session.admin_commands[operation]
                self.assertEqual(timeout, 120)
                self.assertNotIn("gzip", command[2])
                subprocess.run(command, check=True, capture_output=True)
                self.assertEqual(path.read_bytes(), content)
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)
                path.chmod(0o600)
                corrupted = command[2].replace("AAECAw", "BAECAw", 1)
                result = subprocess.run((*command[:2], corrupted), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                result.check_returncode()

            session.admin = admin
            with self.assertRaises(subprocess.CalledProcessError):
                session.upload_fixture(str(path), content, "644")
        self.assertEqual(session.admin_commands, {})

    def test_supervisor_precreated_log_can_be_saved_but_auth_save_is_exclusive(self):
        session = object.__new__(M.Session)
        session.capture = M.Capture(M.Credentials(), False)
        session.capture.feed("serial", b"ready\n")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "qemu-run.log"
            with path.open("xb"):
                session.save(path)
            before = path.read_bytes()
            self.assertIn(b"ready", before)
            with self.assertRaises(FileExistsError):
                session.save(path, exclusive=True)
            self.assertEqual(path.read_bytes(), before)

    def test_image_identity_and_rootfs_offset(self):
        table = json.dumps({"partitiontable": {"unit": "sectors", "sectorsize": 512,
                                             "partitions": [{"start": 2048}] * 5}})
        for release in ('VARIANT_ID=dev\nPRETTY_NAME="MSD/Linux test-dev"\n',
                        'PRETTY_NAME="MSD/Linux test"\n', '',
                        'VARIANT_ID=dev\nPRETTY_NAME="MSD/Linux test"\n'):
            with self.subTest(release=release), patch.object(
                    M.subprocess, "check_output", side_effect=[table, release]) as command:
                if release.startswith('VARIANT_ID=dev\nPRETTY_NAME="MSD/Linux test-dev"'):
                    M.require_development_image(Path("image.img"))
                else:
                    with self.assertRaisesRegex(ValueError, "development image required"):
                        M.require_development_image(Path("image.img"))
                self.assertEqual(command.call_args.args[0], [
                    "unsquashfs", "-cat", "-o", "1048576", "image.img", "usr/lib/os-release"])

    def test_missing_invalid_or_unreadable_image_is_rejected(self):
        for failure in (FileNotFoundError(), "", "{}", '{"partitiontable": {"unit": "bytes"}}',
                        subprocess.CalledProcessError(1, "unsquashfs")):
            with self.subTest(failure=failure), patch.object(M.subprocess, "check_output") as command:
                if isinstance(failure, Exception):
                    command.side_effect = failure
                else:
                    command.return_value = failure
                with self.assertRaisesRegex(ValueError, "development image required"):
                    M.require_development_image(Path("image.img"))


class CaptureDiagnosticTest(unittest.TestCase):
    def capture(self, fresh=True):
        credentials = M.Credentials()
        credentials.pin = b"private-test-pin-9284"
        return M.Capture(credentials, fresh)

    def test_password_diagnostic_full_match_and_safe_context(self):
        capture = self.capture(False)
        value = capture.credentials.password
        capture.feed("serial", b"host Password:\r\n\x1b[0m")
        capture.event("password_send", serial_received=len(capture.channels["serial"]))
        capture.feed("serial", value[:-1])
        self.assertFalse(capture.failed)
        with self.assertRaises(M.PrivacyError):
            capture.feed("serial", value[-1:] + b"\r\n")
        diagnostic = json.dumps(capture.diagnostics).encode()
        self.assertNotIn(value, diagnostic)
        self.assertNotIn(value, capture.render())
        matches = [event for event in capture.diagnostics if event["kind"] == "password_match"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["end"] - matches[0]["start"], len(value))
        self.assertEqual(matches[0]["match"], "full-byte-string")
        self.assertTrue(matches[0]["received_ns"])
        self.assertTrue(matches[0]["controls"])

    def test_password_substrings_are_not_matches(self):
        capture = self.capture(False)
        value = capture.credentials.password
        capture.feed("serial", b"hostname=" + value[:-1] + bytes([value[-1] ^ 1]) + b"\n")
        self.assertFalse(capture.failed)
        self.assertFalse(capture.password_matches)

    def test_failed_save_keeps_redacted_diagnostic_and_guard_failure(self):
        session = object.__new__(M.Session)
        session.capture = self.capture(False)
        value = session.capture.credentials.password
        with self.assertRaises(M.PrivacyError):
            session.capture.feed("serial", value)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "serial.log"
            with self.assertRaises(M.PrivacyError):
                session.save(path, exclusive=True)
            self.assertNotIn(value, path.read_bytes())
            self.assertIn(b"[REDACTED]", path.read_bytes())
            diagnostic = path.with_suffix(".log.diagnostic.json").read_bytes()
            self.assertNotIn(value, diagnostic)
            self.assertEqual(json.loads(diagnostic)[0]["kind"], "password_match")


class DiagnosticSummaryTest(unittest.TestCase):
    def test_success_failure_and_missing_are_separate(self):
        spec = importlib.util.spec_from_file_location(
            "diagnostic_summary", ROOT / "tests/qemu-serial/login-diagnostic-summary.py")
        summary = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(summary)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "metadata.json").write_text(json.dumps({"count": 3}))
            for number in (1, 2):
                run = root / f"run-{number:02d}"
                run.mkdir()
                (run / "result.json").write_text(json.dumps(dict(status=0 if number == 1 else 1,
                    login_completed=number == 1, post_login_echo_off=True, seconds=1)))
                (run / "serial.process.json").write_text(json.dumps(dict(
                    error=None if number == 1 else "PrivacyError",
                    qmp_quit=number == 1, returncode=0, reaped=True)))
                (run / "serial.log.diagnostic.json").write_text(json.dumps(
                    [] if number == 1 else [{"kind": "password_match"}]))
            rows = summary.summarize(root)
            self.assertEqual([r["outcome"] for r in rows],
                             ["login_pass", "password_disclosure", "missing"])
            (root / "metadata.json").write_text(json.dumps({"count": 0}))
            self.assertEqual(summary.summarize(root), [])


class CaptureTest(unittest.TestCase):
    def capture(self, fresh=True):
        credentials = M.Credentials()
        credentials.pin = b"private-test-pin-9284"
        return M.Capture(credentials, fresh)

    def initial(self, capture):
        for byte in M.NOTICE + DISPLAY + b"\r\n":
            capture.feed("serial", bytes([byte]))
        self.assertEqual(capture.credentials.recovery, KEY)

    def test_empty_and_one_display_split_at_every_byte(self):
        capture = self.capture()
        self.assertIn(b"secret leakage check passed", capture.render())
        self.initial(capture)
        self.assertIn(b"[recovery display removed]", capture.render())
        for form in NEGATIVES:
            self.assertNotIn(form, capture.render())

    def test_pin_echo_split_everywhere_on_all_channels(self):
        for channel in ("serial", "stdout", "stderr"):
            for split in range(1, 21):
                capture = self.capture()
                value = capture.credentials.pin
                capture.feed(channel, value[:split])
                with self.assertRaises(M.PrivacyError):
                    capture.feed(channel, value[split:])
                self.assertNotIn(value, capture.render())
                self.assertIn(b"transcript withheld", capture.render())

    def test_repeated_display_and_each_fixed_format_on_each_channel(self):
        for form in NEGATIVES:
            for channel in ("serial", "stdout", "stderr"):
                for split in range(1, len(form)):
                    capture = self.capture()
                    self.initial(capture)
                    capture.feed(channel, form[:split])
                    with self.assertRaises(M.PrivacyError):
                        capture.feed(channel, form[split:])
                    self.assertNotIn(form, capture.render())

    def test_ready_has_no_authorized_display(self):
        capture = self.capture(False)
        capture.credentials.recovery = KEY
        with self.assertRaises(M.PrivacyError):
            capture.feed("serial", M.NOTICE + DISPLAY + b"\n")
        self.assertNotIn(DISPLAY, capture.render())

    def test_second_notice_even_with_another_key_and_wrong_channel(self):
        for channel in ("serial", "stdout", "stderr"):
            capture = self.capture()
            self.initial(capture)
            with self.assertRaises(M.PrivacyError):
                capture.feed(channel, M.NOTICE + b"ZZZZ YYYY XXXX WWWW VVVV UUUU TTTT SSSS\n")
            self.assertIn(b"transcript withheld", capture.render())
        for channel in ("stdout", "stderr"):
            capture = self.capture()
            with self.assertRaises(M.PrivacyError):
                capture.feed(channel, M.NOTICE + DISPLAY + b"\n")
            self.assertNotIn(DISPLAY, capture.render())

    def test_preceding_stdout_disclosure_and_incomplete_display(self):
        capture = self.capture()
        capture.feed("stderr", NEGATIVES[2])
        with self.assertRaises(M.PrivacyError):
            self.initial(capture)
        self.assertNotIn(NEGATIVES[2], capture.render())
        capture = self.capture()
        capture.feed("serial", M.NOTICE + DISPLAY[:13])
        self.assertIn(b"transcript withheld", capture.render())

    def test_exception_message_is_not_a_saved_transcript(self):
        capture = self.capture()
        with self.assertRaises(M.PrivacyError) as result:
            capture.feed("stderr", capture.credentials.pin)
        self.assertNotIn(capture.credentials.pin.decode(), str(result.exception))
        self.assertNotIn(capture.credentials.pin, capture.render())

    def test_provenance_can_precede_serial_without_bypassing_privacy(self):
        capture = self.capture()
        self.initial(capture)
        capture.feed("stdout", b"host provenance\n")
        channels = ("stdout", "stderr", "serial")
        self.assertTrue(capture.render(channels).startswith(b"--- stdout ---\nhost provenance"))
        self.assertNotIn(DISPLAY, capture.render(channels))
        with self.assertRaises(M.PrivacyError):
            capture.feed("stderr", capture.credentials.pin)
        self.assertIn(b"transcript withheld", capture.render(channels))

    def test_capture_limit_is_configurable_and_fail_closed(self):
        for limit in (0, -1, True, "8"):
            with self.assertRaises(ValueError):
                M.Capture(M.Credentials(), True, limit)
        capture = M.Capture(M.Credentials(), True, 16)
        capture.feed("stdout", b"x" * 16)
        with self.assertRaises(M.PrivacyError):
            capture.feed("stdout", b"x")
        self.assertIn(b"transcript withheld", capture.render())


class LoginGuest:
    def __init__(self, mode, variant="dev", uid=None, status=b"0", password_prompt=True, nopass_status=b"1",
                 applet_result=b"755:1:1", applet_denials=2):
        uid = uid or (b"0" if mode == "root-dev" else b"1000")
        self.mode, self.variant, self.uid, self.status = mode, variant, uid, status
        self.password_prompt = password_prompt
        self.nopass_status = nopass_status
        self.applet_result = applet_result
        self.applet_denials = applet_denials
        self.sent = []
        self.pending = [b"login:"]
        self.session = object.__new__(M.Session)
        self.session.capture = M.Capture(M.Credentials(), False)
        self.session.cursor = 0
        self.session.data_auth_done = self.session.account_setup_done = True
        self.session.login_mode = None
        self.session.recovery_unlock = False
        self.session.fresh = False
        self.session.account_step = 0
        self.session.admin_commands = dict(M.ADMIN_COMMANDS)
        self.session.send = self.send
        self.session._send = self.send
        self.session.receive = self.receive

    def send(self, value):
        self.sent.append(value)
        if value == b"muromi":
            self.pending.append(b"Password:")
        elif value == self.session.capture.credentials.password:
            if self.sent[-2].startswith(b"sudo "):
                marker = re.search(rb"MSD_SUDO_[a-f0-9]+", self.sent[-2])[0]
                self.pending.append(b"\n" + marker + b":" + self.status + b"\n")
            else:
                self.pending.append(b"$ ")
        elif value == b"root" or value == b"stty -echo":
            self.pending.append(b"# " if self.mode == "root-dev" else b"$ ")
        elif b"MSD_NOPASS_" in value:
            marker = re.search(rb"MSD_NOPASS_[a-f0-9]+", value)[0]
            self.pending.append(b"\n" + marker + b":" + self.nopass_status + b"\n")
        elif b"MSD_APPLET_" in value:
            marker = re.search(rb"MSD_APPLET_[a-f0-9]+", value)[0]
            denials = b"must be suid to work properly\n" * self.applet_denials
            self.pending.append(b"\n" + denials + marker + b":" + self.applet_result + b"\n")
        elif value.startswith(b"sudo "):
            if self.password_prompt:
                self.pending.append(M.SUDO_PROMPT)
        elif b"MSD_LOGIN_" in value:
            marker = re.search(rb"MSD_LOGIN_[a-f0-9]+", value)[0]
            self.pending.append(b"\n" + marker + b":" + self.uid + b":" + self.uid + b":product\n")
        elif b"MSD_DEV_" in value:
            marker = re.search(rb"MSD_DEV_[a-f0-9]+", value)[0]
            self.pending.append(b"\n" + marker + (b":0:dev" if self.variant == "dev" and self.uid == b"0" else b":rejected"))

    def receive(self, marker, _timeout=30):
        while marker not in self.session.text[self.session.cursor:]:
            if not self.pending:
                raise TimeoutError("fake guest did not provide expected response")
            self.session.capture.feed("serial", self.pending.pop(0))
        self.session.cursor = self.session.text.index(marker, self.session.cursor) + len(marker)


class LoginTest(unittest.TestCase):
    def test_explicit_acceptance_operations_remain_authenticated_and_quoted(self):
        guest = LoginGuest("user")
        guest.session.admin_commands["acceptance"] = ("/bin/sh", "-c", "printf '%s' 'one argument'")
        guest.session.login("user")
        guest.session.admin("acceptance")
        command = next(value for value in guest.sent if value.startswith(b"sudo "))
        self.assertIn(b"sudo -k -p '[msd-sudo] Password: ' -- /bin/sh -c ", command)
        self.assertNotIn("acceptance", M.ADMIN_COMMANDS)
        with self.assertRaises(ValueError):
            M.Session.send(guest.session, b"sh")
        with patch.object(M.selectors, "DefaultSelector"):
            with self.assertRaisesRegex(ValueError, "cannot replace"):
                M.Session(guest.session, Path("serial.sock"), M.Credentials(), False,
                          admin_commands={"data-health": ("/bin/false",)})

    def test_retired_harnesses_refuse_before_argument_parsing(self):
        for path in ("openssl-cnf/run.py", "openssl-features/probe.py", "release-signing-qemu/run.py"):
            result = subprocess.run([sys.executable, str(ROOT / "board/cardputerzero/tools/bench" / path)],
                                    capture_output=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Historical msd-update harness retired", result.stderr)

    def test_user_login_and_fixed_sudo_argv(self):
        guest = LoginGuest("user")
        guest.session.login("user")
        guest.session.admin("identity")
        commands = [value for value in guest.sent if value.startswith(b"sudo ")]
        self.assertEqual(len(commands), 1)
        self.assertTrue(commands[0].startswith(b"sudo -k -p '[msd-sudo] Password: ' -- /usr/bin/id -u;"))
        self.assertNotIn(b"sudo -i", commands[0])
        self.assertNotIn(guest.session.capture.credentials.password, guest.session.capture.render())
        with self.assertRaises(ValueError):
            guest.session.admin("sh")
        self.assertNotIn(b"root", guest.sent)
        with self.assertRaises(ValueError):
            M.Session.send(guest.session, b"sh")

    def test_wrong_identity_sudo_failure_missing_prompt_and_no_fallback(self):
        guest = LoginGuest("user", uid=b"0")
        with self.assertRaises(ValueError):
            guest.session.login("user")
        self.assertNotIn(b"root", guest.sent)
        for status, prompt in ((b"1", True), (b"0", False)):
            guest = LoginGuest("user", status=status, password_prompt=prompt)
            guest.session.login("user")
            with self.assertRaises((ValueError, TimeoutError)):
                guest.session.admin("identity")
            self.assertNotIn(b"root", guest.sent)

    def test_powerfail_requires_authenticated_root_write_rejection(self):
        for status, accepted in ((b"0", False), (b"1", True), (b"2", False)):
            guest = LoginGuest("user", status=status)
            guest.session.login("user")
            if accepted:
                guest.session.admin("powerfail-write")
            else:
                with self.assertRaises(ValueError):
                    guest.session.admin("powerfail-write")
            self.assertTrue(any(b"-- /bin/touch /data/.msd-powerfail-ro-check 2>/dev/null;" in value
                                for value in guest.sent))

    def test_only_expected_powerfail_write_error_is_hidden_from_serial_checker(self):
        for operation in ("powerfail-write", "identity"):
            guest = LoginGuest("user", status=b"1" if operation == "powerfail-write" else b"0")
            guest.session.login("user")
            guest.session.admin(operation)
            command = next(value for value in guest.sent if value.startswith(b"sudo "))
            result = subprocess.run(["sh", "-c", "sudo() { printf 'touch: Read-only file system\\n' >&2; return 1; }; " + command.decode()],
                                    capture_output=True, check=True)
            self.assertRegex(result.stdout, rb"MSD_SUDO_[a-f0-9]+:1")
            with tempfile.TemporaryDirectory() as temporary:
                log = Path(temporary) / "serial.log"
                log.write_bytes(result.stdout + result.stderr)
                checked = subprocess.run(["bash", str(ROOT / "board/cardputerzero/qemu/check-serial-log.sh"), str(log)],
                                         capture_output=True)
            self.assertEqual(checked.returncode, 0 if operation == "powerfail-write" else 1)

    def test_passwordless_sudo_and_policy_probes_fail_closed(self):
        for status in (b"0", b"1", b"127", b""):
            guest = LoginGuest("user", nopass_status=status)
            guest.session.login("user")
            if status == b"1":
                guest.session.require_sudo_password()
            else:
                with self.assertRaises(ValueError):
                    guest.session.require_sudo_password()
        guest = LoginGuest("user")
        guest.session.login("user")
        guest.session.admin("root-locked")
        guest.session.admin("policy-readonly")
        self.assertTrue(any(b"'^root:[*]:'" in line for line in guest.sent))
        guest.session.admin("root-shell")
        self.assertTrue(any(b" -i -- /usr/bin/id -u" in line for line in guest.sent))
        guest = LoginGuest("user", status=b"1")
        guest.session.login("user")
        guest.session.admin("no-nopasswd")

    def test_busybox_mode_and_unprivileged_applet_refusal(self):
        for result, denials in ((b"755:1:1", 2), (b"4755::", 0), (b"755:0:1", 1),
                                (b"755:1:0", 1), (b"755:1:1", 1)):
            guest = LoginGuest("user", applet_result=result, applet_denials=denials)
            guest.session.login("user")
            if (result, denials) != (b"755:1:1", 2):
                with self.assertRaises(ValueError):
                    guest.session.verify_busybox_auth()
            else:
                sent = len(guest.sent)
                guest.session.verify_busybox_auth()
                self.assertEqual(len(guest.sent), sent + 1)
                self.assertNotIn(guest.session.capture.credentials.password, guest.session.capture.render())

    def test_readonly_policy_probe_rejects_failure_or_empty_status(self):
        for status in (b"1", b"127", b""):
            guest = LoginGuest("user", status=status)
            guest.session.login("user")
            with self.assertRaises(ValueError):
                guest.session.admin("policy-readonly")

    def test_readonly_policy_uses_most_specific_mount_flags(self):
        base = "1 0 0:1 / / ro - squashfs root ro\n2 1 0:2 / /etc rw - overlay overlay rw\n"
        paths = ("/etc/passwd", "/etc/group", "/etc/sudoers", "/etc/init.d", "/etc/ssl")
        mounts = base + "".join(f"{i} 2 0:1 / {path} ro - squashfs root ro\n"
                                for i, path in enumerate(paths, 3))
        cases = ((mounts, 0), ("", 1), (base, 1),
                 (mounts.replace("/etc/passwd ro", "/etc/passwd rw"), 1),
                 (mounts + "9 1 0:3 / /usr/lib/rauc rw - tmpfs tmpfs rw\n", 1))
        for text, expected in cases:
            result = subprocess.run(["awk", M.ADMIN_COMMANDS["policy-readonly"][1]],
                                    input=text, text=True, capture_output=True)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_root_dev_and_product_rejection(self):
        for variant in ("dev", "product"):
            guest = LoginGuest("root-dev", variant)
            if variant == "dev":
                guest.session.login("root-dev")
                self.assertEqual(guest.session.login_mode, "root-dev")
            else:
                with self.assertRaises(TimeoutError):
                    guest.session.login("root-dev")
            with self.assertRaises(ValueError):
                guest.session.admin("identity")
        guest = LoginGuest("root-dev", uid=b"1000")
        with self.assertRaises(TimeoutError):
            guest.session.login("root-dev")

    def test_password_leakage_all_channels_and_splits(self):
        for channel in ("serial", "stdout", "stderr"):
            for split in range(49):
                credentials = M.Credentials()
                capture = M.Capture(credentials, False)
                value = credentials.password
                with self.assertRaises(M.PrivacyError):
                    capture.feed(channel, value[:split])
                    capture.feed(channel, value[split:])
                self.assertNotIn(value, capture.render())

    def test_rotated_and_old_passwords_and_pins_remain_private(self):
        for channel in ("serial", "stdout", "stderr"):
            for index in range(4):
                credentials = M.Credentials()
                old_password, old_pin = credentials.password, credentials.pin
                credentials.password = credentials.replacement_password()
                credentials.replace_pin()
                value = (old_password, old_pin, credentials.password, credentials.pin)[index]
                capture = M.Capture(credentials, False)
                with self.assertRaises(M.PrivacyError):
                    capture.feed(channel, value)
                self.assertNotIn(value, capture.render())

    def test_fresh_account_setup_split_repeated_prompts_and_restart(self):
        for split in range(len(M.PASSWORD_PROMPTS[0]) + 1):
            guest = LoginGuest("user")
            session = guest.session
            session.capture = M.Capture(session.capture.credentials, True)
            session.auth = 3
            session.auth_cursor = session.account_step = 0
            session.fresh = session.account_setup = True
            session.account_setup_done = False
            sent = []
            session.send = sent.append
            for prompt in M.PASSWORD_PROMPTS:
                for part in (prompt[:split], prompt[split:], prompt):
                    session.capture.feed("serial", part)
                    session.authenticate()
            self.assertEqual(sent, [session.capture.credentials.password] * 2)
            self.assertTrue(session.data_auth_done)
            self.assertTrue(session.account_setup_done)
            previous = session.capture.credentials
            restart = LoginGuest("user")
            restart.session.capture = M.Capture(previous, False)
            restart.session.login("user")
            self.assertIn(previous.password, restart.sent)

    def test_unknown_mode_and_unfinished_setup(self):
        guest = LoginGuest("user")
        with self.assertRaises(ValueError):
            guest.session.login("invalid")
        guest.session.fresh = True
        guest.session.account_setup_done = False
        with self.assertRaises(ValueError):
            guest.session.login("user")
        self.assertEqual(guest.sent, [])

    def test_login_password_rejection_eof_and_timeout_never_fall_back(self):
        for failure in (ValueError("guest EOF"), TimeoutError("login rejected")):
            guest = LoginGuest("user")
            original = guest.session.receive

            def receive(marker, timeout=30):
                if marker == b"$ ":
                    raise failure
                original(marker, timeout)

            guest.session.receive = receive
            with self.assertRaises(type(failure)):
                guest.session.login("user")
            self.assertIsNone(guest.session.login_mode)
            self.assertNotIn(b"root", guest.sent)

    def test_all_boot_prompts_bytewise_and_duplicate_display(self):
        guest = LoginGuest("user")
        session = guest.session
        session.capture = M.Capture(session.capture.credentials, True)
        session.auth = session.auth_cursor = session.account_step = 0
        session.data_auth_done = session.account_setup_done = False
        session.fresh = session.account_setup = True
        sent = []
        session.send = sent.append
        sequence = (b"Set a new PIN (4-64 printable ASCII characters):" * 2,
                    b"Enter the new PIN again:" * 2,
                    M.NOTICE + DISPLAY + b"\n",
                    b"Enter the recovery key to check your copy, or an empty line to skip:" * 2,
                    M.PASSWORD_PROMPTS[0] * 2, M.PASSWORD_PROMPTS[1] * 2)
        for prompt in sequence:
            for byte in prompt:
                session.capture.feed("serial", bytes([byte]))
                session.authenticate()
        credentials = session.capture.credentials
        self.assertEqual(sent, [credentials.pin, credentials.pin, KEY,
                                credentials.password, credentials.password])
        self.assertTrue(session.data_auth_done and session.account_setup_done)


if __name__ == "__main__":
    unittest.main()
