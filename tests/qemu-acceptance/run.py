#!/usr/bin/env python3
"""Host controls for the isolated QEMU fault-injection runner."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import subprocess
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "board/cardputerzero/tools/bench/data-boot-acceptance"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B = load("accept_build_test", HERE / "build.py")
R = load("accept_run_test", HERE / "run.py")


class Acceptance(unittest.TestCase):
    def test_default_guest_kernel_uses_development_output(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(R.os.environ, {}, clear=True), \
                patch.object(R.subprocess, "Popen", side_effect=RuntimeError("stop before boot")) as process:
            guest = R.Guest(Path(temporary) / "guest", Path("disk.img"), None, None)
            try:
                with self.assertRaisesRegex(RuntimeError, "stop before boot"):
                    guest.__enter__()
                self.assertEqual(process.call_args.kwargs["env"]["OUTPUT_DIR"], str(ROOT / "output-r02-dev"))
            finally:
                guest.temporary.cleanup()

    def test_default_fixture_source_matches_development_configuration(self):
        configure = load("accept_configure_default", ROOT / "board/cardputerzero/tools/configure-dev.py")
        for selected in ("", "/chosen/development output"):
            expected = Path(selected) if selected else configure.DEFAULT_OUTPUT
            with self.subTest(selected=selected), patch.dict(R.os.environ, {"OUTPUT_DIR": selected}, clear=True):
                with patch("sys.argv", ["configure"]), patch.object(configure, "compose") as compose:
                    configure.main()
                    self.assertEqual(compose.call_args.args[0], expected)
                with tempfile.TemporaryDirectory() as temporary, \
                        patch("sys.argv", ["build", "--destination", temporary + "/fixture"]), \
                        patch.object(B, "build") as build:
                    B.main()
                    self.assertEqual(build.call_args.args[1], expected)

    def test_product_input_is_rejected_before_fixture_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "product"
            destination = Path(temporary) / "fixture"
            with patch.object(B.SERIAL, "require_development_image", side_effect=ValueError("development image required")) as check, \
                    patch.object(B.subprocess, "run") as command:
                with self.assertRaisesRegex(ValueError, "development image required"):
                    B.build(destination, output)
                check.assert_called_once_with(output / "images/sdcard.img")
                command.assert_not_called()
            self.assertFalse(destination.exists())

    def test_product_fixture_is_rejected_before_acceptance_launch(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "run"
            with patch("sys.argv", ["accept", "--fixture", "product.img", "--destination", str(destination)]), \
                    patch.object(R.SERIAL, "require_development_image", side_effect=ValueError("development image required")), \
                    patch.object(R, "ProcessPoolExecutor") as executor:
                with self.assertRaises(SystemExit):
                    R.main()
                executor.assert_not_called()
            self.assertFalse(destination.exists())

    def test_ext4_health_fixture_selects_target_mke2fs(self):
        configure = load("accept_configure_ext4", ROOT / "board/cardputerzero/tools/configure-dev.py")
        fragment = HERE / "data-boot-acceptance.buildroot.fragment"
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            configure.compose(output, (fragment,), configure=False)
            config = (output / "development_defconfig").read_text().splitlines()
            self.assertIn("BR2_PACKAGE_E2FSPROGS=y", config)
            self.assertIn("BR2_MSD_DEVELOPMENT_IMAGE=y", config)

    def test_empty_or_legacy_commit_marker_cannot_satisfy_health(self):
        for text in (b"", b"MSD_ACCEPT_COMMIT", b"MSD_ACCEPT_MARK_GOOD",
                     b"Finalizing trial slot: 100%."):
            guest = MagicMock(elapsed=1)
            guest.session.text = b"MSD_ACCEPT_REBOOT"
            def command(value, expected=0):
                if value.startswith("touch /run/msd-ready"):
                    guest.session.text += text
            guest.command.side_effect = command
            context = MagicMock()
            context.__enter__.return_value = guest
            with self.subTest(text=text), patch.object(R, "Guest", return_value=context), \
                    patch.object(R, "copy_disk"), patch.object(R, "initialized", return_value=1), \
                    self.assertRaises(R.AcceptanceError):
                R.health_case(Path("fixture"), Path("destination"))

    def test_health_rauc_stub_accepts_only_mark_good(self):
        for command, success in (
                ("--conf=/usr/lib/rauc/system.conf status mark-good booted", True),
                ("status", False), ("commit", False), ("", False)):
            with self.subTest(command=command):
                result = subprocess.run(["sh", "-c", B.HEALTH_RAUC, "rauc", *command.split()],
                                        capture_output=True)
                self.assertEqual(result.returncode, 0 if success else 2)
                self.assertEqual(b"MSD_ACCEPT_MARK_GOOD" in result.stdout, success)

    def test_health_mounts_are_independent_and_required(self):
        class Guest:
            elapsed = 1

            def __init__(self, failed):
                self.failed = failed
                self.other = False
                self.rejections = 0
                self.session = SimpleNamespace(text=b"MSD_ACCEPT_REBOOT")

            def ready(self):
                pass

            def command(self, text, expected=0):
                if self.failed and f"mount -t {self.failed} /dev/loop0" in text:
                    if expected != 1:
                        raise R.AcceptanceError("mount failed before health ran")
                    return b""
                if any(f"mount -t {kind} /dev/loop0" in text for kind in ("btrfs", "ext4")):
                    self.other = True
                status = int(text.startswith(("blockdev --rereadpt", "rm /run/msd-ready")))
                if "touch /run/msd-ready" in text:
                    self.session.text += b" Finalizing trial slot: 100%. Raising version floor: 100%."
                if "msd-data-boot health" in text:
                    status = int(self.other)
                    if text == "msd-data-boot health" and self.other:
                        self.rejections += 1
                if status != expected:
                    raise R.AcceptanceError("unexpected command status")
                return b""

        for failed in (None, "btrfs", "ext4"):
            with self.subTest(failed=failed):
                guest = Guest(failed)
                context = MagicMock()
                context.__enter__.return_value = guest
                with patch.object(R, "Guest", return_value=context), \
                        patch.object(R, "copy_disk"), patch.object(R, "initialized", return_value=1):
                    if failed:
                        with self.assertRaises(R.AcceptanceError):
                            R.health_case(Path("fixture"), Path("destination"))
                    else:
                        result = R.health_case(Path("fixture"), Path("destination"))
                        self.assertEqual(result["observed_state"], "health-rejections")
                        self.assertEqual(guest.rejections, 2)

    def test_matrix_is_all_before_after_stop_fail_combinations(self):
        self.assertEqual(len(R.PHASES), 14)
        self.assertEqual(len(R.MATRIX), 64)
        self.assertEqual(len(set(R.MATRIX)), 64)
        for phase in R.PHASES:
            self.assertEqual(sum(case.startswith(phase + ".") for case in R.MATRIX),
                             12 if phase == "slot-check" else 4)
        self.assertEqual({case.split(".")[2] for case in R.MATRIX if case.startswith("slot-check.")},
                         {"1", "2", "3"})

    def test_instrumentation_uses_exact_anchors_and_never_edits_product_sources(self):
        for name in ("unlock.c", "boot-main.c", "crypt-backend.c"):
            source = (B.SOURCE / name).read_text()
            output = B.instrument(name, source)
            self.assertIn("msd_accept_boundary", output)
            self.assertNotIn("msd_accept_boundary", source)
            self.assertNotIn('getenv("MSD_ACCEPT', output)
            self.assertEqual((B.SOURCE / name).read_text(), source)
            with self.assertRaises(ValueError):
                B.instrument(name, source + "\n#include <errno.h>\n")
        with self.assertRaises(ValueError):
            B.replace_once("x x", "x", "y")
        self.assertIn("clearenv()", (B.SOURCE / "terminal.c").read_text())
        self.assertNotIn("getenv(", (HERE / "hook.c").read_text())

    def test_fixture_handles_version_floor_initialization(self):
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / "accept-command"
            subprocess.run(["cc", "-I", str(HERE), "-o", str(executable),
                            str(HERE / "hook.c"), "-x", "c", "-"],
                           input='#include "hook.h"\n'
                                 'int main(void) { puts(msd_accept_command("Initializing version floor")); }\n',
                           text=True, check=True)
            self.assertEqual(subprocess.check_output([str(executable)], text=True),
                             "version-floor\n")

    def test_old_credentials_are_detected_across_reads_and_channels(self):
        old, new = R.SERIAL.Credentials(), R.SERIAL.Credentials()
        old.recovery = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
        values = (old.pin, old.recovery,
                  b"ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567",
                  b"ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567")
        for value in values:
            for channel in ("serial", "stdout", "stderr"):
                for split in range(1, len(value)):
                    capture = R.Capture(new, False, [old, new])
                    capture.feed(channel, value[:split])
                    with self.assertRaises(R.SERIAL.PrivacyError):
                        capture.feed(channel, value[split:])
                    self.assertNotIn(value, capture.render())
                    self.assertIn(b"transcript withheld", capture.render())

    def test_one_new_display_does_not_disclose_either_old_or_new_key(self):
        old, new = R.SERIAL.Credentials(), R.SERIAL.Credentials()
        old.recovery = b"ZZZZYYYYXXXXWWWWVVVVUUUUTTTTSSSS"
        capture = R.Capture(new, True, [old, new])
        data = R.SERIAL.NOTICE + b"ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567\n"
        for byte in data:
            capture.feed("serial", bytes([byte]))
        self.assertIn(b"[recovery display removed]", capture.render())
        self.assertNotIn(new.recovery, capture.render())

    def test_script_repeated_prompts_and_empty_input_are_distinct(self):
        session = object.__new__(R.Session)
        session.auth = 0
        session.reply_cursor = 0
        session.script = [(b"PIN:", b""), (b"PIN:", b"answer")]
        buffer = bytearray(b"PIN:")
        session.capture = SimpleNamespace(channels={"serial": buffer})
        sent = []
        session.send = sent.append
        session.authenticate()
        session.authenticate()
        self.assertEqual(sent, [b""])
        buffer.extend(b"\nPIN:")
        session.authenticate()
        self.assertEqual(sent, [b"", b"answer"])

    def test_classification_mismatch_and_missing_marker_are_failures(self):
        for text in (b"", b"MSD_ACCEPT_STATE ready\n"):
            guest = SimpleNamespace(session=SimpleNamespace(text=text), wait=lambda *_: None,
                                    elapsed=1)
            context = MagicMock()
            context.__enter__.return_value = guest
            with patch.object(R, "Guest", return_value=context), \
                    patch.object(R, "offline_state", return_value="pending"), \
                    self.assertRaises(R.AcceptanceError):
                R.probe(Path("."), Path("disk"), None, [])

    def test_downstream_operation_and_unauthenticated_ready_are_failures(self):
        case = "format.before.1.stop"
        for suffix in (b"\nMSD_ACCEPT_EVENT mkfs.before.1\n", b"\nMSD/Linux ready\n"):
            guest = SimpleNamespace(wait=lambda *_: None,
                                    session=SimpleNamespace(text=b"MSD_ACCEPT_HIT " +
                                                            case.encode() + suffix))
            with patch.object(R.time, "monotonic", side_effect=[0, 2]), \
                    self.assertRaises(R.AcceptanceError):
                R.stopped(guest, case)

    def test_exception_payload_is_not_saved(self):
        secret = "DO_NOT_SAVE_EXCEPTION_VALUE"
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(R, "gate_case", side_effect=ValueError(secret)):
                result = R.run_case("gate", Path("fixture"), Path(temporary))
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["error"], "ValueError")
            self.assertNotIn(secret, (Path(temporary) / "gate/result.json").read_text())

    def test_cli_key_query_waits_for_terminal_setup_and_does_not_retry(self):
        for code, expected, raises in ((0, True, False), (2, False, False), (2, True, True)):
            actions = []
            guest = object.__new__(R.Guest)
            guest.counter = 0
            guest.session = SimpleNamespace(
                text=f"MSD_ACCEPT_KEY_1_RESULT:{code}\n".encode(),
                send=lambda value: actions.append(("send", value)))
            guest.wait = lambda marker, _timeout: actions.append(("wait", marker))
            value = b"opaque-memory-secret"
            if raises:
                with self.assertRaises(R.AcceptanceError):
                    guest.test_key(value, 0, expected)
            else:
                guest.test_key(value, 0, expected)
            self.assertNotIn(value, actions[0][1])
            self.assertIn(b"--tries 1", actions[0][1])
            self.assertEqual(actions[2], ("wait", b"Enter passphrase for /dev/mmcblk0p7:"))
            self.assertEqual(actions[3], ("send", value))


if __name__ == "__main__":
    unittest.main()
