#!/usr/bin/env python3
"""Exercise the actual boot shell entry points with a fake QEMU executable."""

import csv
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
QEMU = ROOT / "board/cardputerzero/qemu"


class WatchdogSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("watchdog_session", QEMU / "watchdog-session.py")
        cls.watchdog = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.watchdog)

    def test_boot_timeout_applies_to_initial_marker_and_readiness_not_reset(self):
        wd = self.watchdog
        session = Mock()
        with patch.object(wd, "observe", side_effect=[10, 30, 50, 70]) as observe, \
                patch.object(wd.time, "monotonic", side_effect=[100, 102]):
            self.assertEqual(wd.trial(session, "reboot", 1800), "observed")
        self.assertEqual([call.args[1:] for call in observe.call_args_list], [
            (wd.MARKER, 0, 1800), (wd.RESET, 10, 30),
            (wd.SECOND_BOOT, 30, 1800), (wd.READY, 50, 1798),
        ])

    def test_absent_marker_and_incomplete_reboot_fail(self):
        wd = self.watchdog
        session = Mock()
        session.process.poll.return_value = None
        for observations, error in (([None], "marker-timeout"), ([10, None], "reset-missing"),
                                    ([10, 30, None], "restart-not-ready")):
            with self.subTest(error=error), patch.object(wd, "observe", side_effect=observations):
                self.assertEqual(wd.trial(session, "stop", 1800), error)

    def test_authentication_switches_to_existing_pin_once_after_reset(self):
        wd = self.watchdog
        text = wd.RESET + b"\n" + wd.MARKER + b"active timeout=15\n"
        session = SimpleNamespace(fresh=True, auth=3, auth_cursor=12, text=text)
        wd.authenticate_restart(session)
        self.assertEqual((session.fresh, session.auth, session.auth_cursor), (True, 3, 12))
        session.text += wd.RESET + b"\nEnter PIN:"
        wd.authenticate_restart(session)
        self.assertEqual((session.fresh, session.auth, session.auth_cursor),
                         (False, 0, len(text) + len(wd.RESET)))
        session.auth = 1
        wd.authenticate_restart(session)
        self.assertEqual(session.auth, 1)

    def test_interrupt_preserves_timestamped_capture_and_reaps_qemu(self):
        wd = self.watchdog
        process = Mock()
        process.poll.return_value = None

        def interrupt_trial(session, *_):
            session.capture.feed("serial", b"Booting Linux\n")
            with patch.object(wd.time, "monotonic_ns", side_effect=InterruptedError):
                session.capture.feed("serial", b"Starting kernel\n")

        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(wd.signal, "signal"), \
                patch.object(wd.subprocess, "Popen", return_value=process), \
                patch("selectors.DefaultSelector"), \
                patch.object(wd, "trial", side_effect=interrupt_trial), \
                patch("builtins.print") as output:
            log = Path(temporary) / "serial.log"
            self.assertEqual(wd.main(log, "stop", 900, Path("disk.img")), 1)
            self.assertRegex(log.read_bytes(), rb"\d+\.\d{9} Booting Linux\n"
                                              rb"\d+\.\d{9} Starting kernel\n")
        process.kill.assert_called_once()
        process.wait.assert_called_once()
        output.assert_called_once_with("interrupted", "killed")

    def test_shell_records_exit_before_marker_or_reset(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            images = directory / "images"
            images.mkdir()
            for name in ("sdcard.img", "rootfs.squashfs", "Image", "bcm2710-rpi-cm0.dtb"):
                (images / name).write_bytes(b"fixture")
            tool = directory / "tool"
            tool.write_text(f"#!{sys.executable}\n" + """
import json
import os
from pathlib import Path
import socket
import sys
import time

name = Path(sys.argv[0]).name
if name == "unsquashfs" and "-s" in sys.argv:
    print("Compression xz\\nBlock size 4096")
elif name == "mksquashfs":
    Path(sys.argv[2]).write_bytes(b"root")
elif name == "sfdisk":
    print(json.dumps({"partitiontable": {"partitions": [{"start": 8, "size": 8}] * 7}}))
elif name == "fdtget":
    print(0)
elif name == "fake-qemu":
    if "--version" in sys.argv:
        print("Fake QEMU")
    elif os.environ["FAKE_WATCHDOG_CASE"] == "marker-exit":
        sys.exit(0)
    else:
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(os.environ["QEMU_SERIAL_SOCKET"])
            server.listen()
            with server.accept()[0] as client:
                client.sendall(b"msd-wdtest: wdt state=active timeout=15\\n")
                time.sleep(0.5)
        sys.exit(23)
""")
            tool.chmod(0o755)
            for name in ("host/bin/unsquashfs", "host/bin/mksquashfs", "host/sbin/sfdisk",
                         "host/bin/fdtput", "host/bin/fdtget", "fake-qemu"):
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(tool)
            for observation, exit_code in (("marker-exit", 0), ("reset-missing", 23)):
                with self.subTest(observation=observation):
                    logs = directory / observation
                    env = {k: v for k, v in os.environ.items() if not k.startswith("QEMU_")}
                    result = subprocess.run(
                        [QEMU / "test-watchdog.sh", "--smoke"], capture_output=True, text=True, timeout=15,
                        env=dict(env, OUTPUT_DIR=str(directory), QEMU_LOG_DIR=str(logs), QEMU_WATCHDOG="1",
                                 QEMU_BOOT_TIMEOUT="4", QEMU_SYSTEM_AARCH64=str(directory / "fake-qemu"),
                                 FAKE_WATCHDOG_CASE=observation))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    with (logs / "watchdog.csv").open() as stream:
                        row, = csv.DictReader(stream)
                    self.assertEqual(row["valid"], "0")
                    self.assertIn(observation, row["note"].split(";"))
                    self.assertEqual(row["qemu_exit"].split("@")[0], str(exit_code))

    def test_timestamped_log_removes_recovery_display_and_refuses_secret_echo(self):
        wd = self.watchdog
        spec = importlib.util.spec_from_file_location("serial_session", QEMU / "serial-session.py")
        serial = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(serial)
        credentials = serial.Credentials()
        capture = serial.Capture(credentials, fresh=True)
        started = time.monotonic_ns()
        recovery = b"AAAA BBBB CCCC DDDD EEEE FFFF GGGG HHHH"
        capture.feed("serial", serial.NOTICE + recovery[:8])
        capture.feed("serial", recovery[8:] + b"\r\n" + wd.MARKER + b"active timeout=15\n")
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "serial.log"
            wd.save_log(log, capture, started, time.monotonic_ns())
            text = log.read_bytes()
            self.assertIn(b"[recovery display removed]\n", text)
            self.assertNotIn(recovery, text)
            self.assertRegex(text, rb"\d+\.\d{9} msd-wdtest: wdt state=active timeout=15\n")
            self.assertIn(b"[host] serial EOF\n", text)
            with self.assertRaises(serial.PrivacyError):
                capture.feed("serial", credentials.pin)
            with self.assertRaises(serial.PrivacyError):
                wd.save_log(log, capture, started, None)
            self.assertEqual(log.read_bytes(), text)

    def test_shell_rejects_invalid_boot_timeout_before_using_image(self):
        for timeout in ("0", "a", "1.5"):
            with self.subTest(timeout=timeout):
                result = subprocess.run(
                    [QEMU / "test-watchdog.sh", "--smoke"], capture_output=True, text=True,
                    env=dict(os.environ, QEMU_WATCHDOG="1", QEMU_BOOT_TIMEOUT=timeout))
                self.assertEqual(result.returncode, 2)
                self.assertIn("QEMU_BOOT_TIMEOUT must be a positive integer in seconds", result.stderr)


class SupervisorLoading(unittest.TestCase):
    def test_systemd_cutover_overrides_inherited_drive(self):
        path = QEMU.parent / "tools/bench/systemd-cutover-gates.py"
        spec = importlib.util.spec_from_file_location("systemd_cutover", path)
        cutover = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cutover)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            images = directory / "images"
            images.mkdir()
            original = images / "sdcard.img"
            original.write_bytes(b"raw")
            out = directory / "evidence"
            boot = Mock()
            boot.supervise.return_value = (1, 0)
            argv = [str(path), "--build", temporary, "--out", str(out)]
            with (patch.object(sys, "argv", argv),
                  patch.dict(os.environ, QEMU_DRIVE_FILE=str(original), QEMU_DRIVE_FORMAT="qcow2"),
                  patch.object(cutover, "module", side_effect=[boot, Mock()]),
                  patch("builtins.print")):
                self.assertEqual(cutover.main(), 1)
            _, _, command, _, _, env = boot.supervise.call_args.args
            self.assertEqual(command[-1], str(out / "initialized.img"))
            self.assertEqual(env["QEMU_DRIVE_FILE"], command[-1])
            self.assertEqual(env["QEMU_DRIVE_FORMAT"], "raw")
            self.assertEqual(original.read_bytes(), b"raw")

    def test_systemd_cutover_health_requires_successful_empty_failed_unit_query(self):
        path = QEMU.parent / "tools/bench/systemd-cutover-gates.py"
        spec = importlib.util.spec_from_file_location("systemd_cutover", path)
        cutover = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cutover)
        probe = r"""
readlink() { printf '/usr/lib/systemd/systemd\n'; }
awk() { :; }
sysctl() { printf '32\n'; }
systemctl() {
    if [ -n "$failed_units_fixture" ]; then printf '%s\n' "$failed_units_fixture"; fi
    return "$query_status"
}
query_status=$1
failed_units_fixture=$2
""" + cutover.HEALTH.replace("/usr/sbin/msd-syncfs /data", ":")
        for status, units, expected in ((0, "", 0), (0, "failed.service", 1), (3, "", 3)):
            with self.subTest(status=status, units=units):
                result = subprocess.run(["/bin/sh", "-c", probe, "health", str(status), units],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual("BOOT_HEALTH=1" in result.stdout.splitlines(), expected == 0)

    def test_systemd_powerfail_mount_options_ignore_terminal_controls(self):
        path = ROOT / "board/cardputerzero/tools/bench/systemd-cutover-gates.py"
        spec = importlib.util.spec_from_file_location("systemd_cutover", path)
        cutover = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cutover)
        self.assertEqual(cutover.data_mount_options(b"\x1b[KDATA_AFTER=/dev/dm-0 /data btrfs rw,nodev 0 0\r\n"),
                         ["rw", "nodev"])
        self.assertEqual(cutover.data_mount_options(b"DATA_AFTER=/dev/dm-0 /data btrfs ro 0 0\r\n"), ["ro"])
        self.assertEqual(cutover.data_mount_options(b"DATA_AFTER=/dev/dm-0 /data ext4 ro 0 0\r\n"), [])
        self.assertEqual(cutover.data_mount_options(b""), [])

    def test_systemd_shutdown_delta_counts_sectors_and_rejects_size_changes(self):
        path = ROOT / "board/cardputerzero/tools/bench/systemd-cutover-gates.py"
        spec = importlib.util.spec_from_file_location("systemd_cutover", path)
        cutover = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cutover)
        with tempfile.TemporaryDirectory() as temporary:
            before, after = (Path(temporary) / name for name in ("before", "after"))
            original = bytes(1536)
            before.write_bytes(original)
            after.write_bytes(original)
            result = cutover.image_delta(before, after)
            self.assertEqual(result["changed_sectors"], 0)
            self.assertEqual(result["sha256_before"], result["sha256_after"])
            modified = bytearray(original)
            modified[0] = modified[1] = modified[512] = 1
            after.write_bytes(modified)
            result = cutover.image_delta(before, after)
            self.assertEqual(result["changed_sectors"], 2)
            self.assertNotEqual(result["sha256_before"], result["sha256_after"])
            after.write_bytes(modified[:-1])
            with self.assertRaisesRegex(ValueError, "SD size changed"):
                cutover.image_delta(before, after)

    def test_privilege_inventory_joins_sockets_and_rejects_incomplete_capture(self):
        path = ROOT / "board/cardputerzero/tools/bench/r08-privilege-qemu.py"
        spec = importlib.util.spec_from_file_location("r08_inventory", path)
        inventory = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inventory)
        lines = [
            "R08_BEGIN",
            "R08_PATH 777 0 0 /var/log",
            "R08_PATH_TARGET 1777 0 0 /var/log",
            "R08_PROCESS\t1\t17\t/sbin/init",
            *(f"R08_STATUS\t1\t{key}: 0" for key in sorted(inventory.REQUIRED)),
            "R08_LINK\t1\tns/mnt\tmnt:[21]",
            "R08_LINK\t1\tns/net\tnet:[22]",
            "R08_LINK\t1\tfd/4\tsocket:[42]",
            "R08_FDFLAGS\t1\t4\t02000002",
            "R08_MOUNT\t1\tmnt:[21]\t1 0 0:1 / / ro - squashfs /dev/root ro",
            "R08_CGROUP\t1\t0::/",
            "R08_SOCKET\t1\tnet:[22]\ttcp\t42 0100007F:0035 00000000:0000 0A",
            "R08_SOCKET\t1\tnet:[23]\tudp\t42 00000000:0035 00000000:0000 07",
            "R08_GAP\t2\tchanged",
            "R08_STABLE\t1\t17",
            "R08_END",
        ]
        result = inventory.summarize("\r\n".join(lines).encode())
        self.assertEqual(result["paths"]["/var/log"], {"mode": "777", "uid": "0", "gid": "0"})
        self.assertEqual(result["path_targets"]["/var/log"],
                         {"mode": "1777", "uid": "0", "gid": "0"})
        process = result["processes"]["1"]
        self.assertEqual(process["starttime"], "17")
        self.assertEqual(process["fdflags"]["4"], "02000002")
        self.assertEqual(process["sockets"]["4"], [
            {"family": "tcp", "fields": ["0100007F:0035", "00000000:0000", "0A"]},
        ])
        self.assertEqual(result["gaps"], {"2": "changed"})
        empty_cgroup = [line.replace("0::/", "") for line in lines]
        self.assertEqual(inventory.summarize("\n".join(empty_cgroup).encode())
                         ["processes"]["1"]["cgroup"], [""])
        for incomplete in (lines[:-1], [line for line in lines if "ns/mnt" not in line]):
            with self.assertRaisesRegex(ValueError, "incomplete process snapshot"):
                inventory.summarize("\n".join(incomplete).encode())

    def test_squashfs_read_map_includes_compressor_options(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "source"
            source.mkdir()
            (source / "file").write_text("rootfs file\n")
            mapper = QEMU.parent / "tools/bench/read-order/squashfs-map.py"
            for level in (9, 1):
                with self.subTest(level=level):
                    image = directory / f"rootfs-{level}.squashfs"
                    mapping = image.with_suffix(".csv")
                    subprocess.run(["mksquashfs", str(source), str(image), "-noappend",
                                    "-comp", "gzip", "-Xcompression-level", str(level),
                                    "-processors", "1"], check=True, capture_output=True)
                    subprocess.run([sys.executable, str(mapper), str(image), "--csv", str(mapping)],
                                   check=True, capture_output=True)
                    with mapping.open(newline="") as stream:
                        options = [row for row in csv.DictReader(stream)
                                   if row["kind"] == "compressor-options"]
                    self.assertEqual(len(options), int(level != 9))
                    if options:
                        self.assertEqual(options[0]["start"], "96")

    def test_rt_benchmark_skips_expired_deadlines(self):
        probe = QEMU.parent / "tools/bench/stage4-rt-wakeup.c"
        source = f"""
#define main fixture_main
#include "{probe}"
#undef main
#include <assert.h>
int main(void)
{{
    struct timespec target = {{5, 0}};
    struct timespec now = {{4, 999500000}};
    assert(skip_expired(&target, &now) == 0);
    assert(target.tv_sec == 5 && target.tv_nsec == 0);
    now = (struct timespec){{5, 3500000}};
    assert(skip_expired(&target, &now) == 4);
    assert(target.tv_sec == 5 && target.tv_nsec == 4000000);
    now = target;
    assert(skip_expired(&target, &now) == 1);
    assert(target.tv_sec == 5 && target.tv_nsec == 5000000);
    target = (struct timespec){{4, 999000000}};
    now = (struct timespec){{4, 999500000}};
    assert(skip_expired(&target, &now) == 1);
    assert(target.tv_sec == 5 && target.tv_nsec == 0);
}}
"""
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / "wakeup-test"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-x", "c", "-",
                            "-o", str(executable)], input=source, text=True, check=True)
            subprocess.run([str(executable)], check=True)

    def test_rt_benchmark_overrides_inherited_drive(self):
        spec = importlib.util.spec_from_file_location(
            "rt_qemu", QEMU.parent / "tools/bench/stage4-rt-qemu.py")
        rt_qemu = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rt_qemu)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            images = directory / "images"
            images.mkdir()
            original = images / "sdcard.img"
            original.write_bytes(b"raw")
            out = directory / "new"
            boot = SimpleNamespace(supervise=Mock(return_value=(0, 0)))
            loader = SimpleNamespace(exec_module=Mock())
            argv = ["rt-qemu", "--build", temporary, "--out", str(out), "--slot", "B"]
            run = subprocess.run

            def compile_or_copy(command, **kwargs):
                if command[0].endswith("aarch64-linux-gcc"):
                    return subprocess.CompletedProcess(command, 0)
                return run(command, **kwargs)

            with (patch.object(sys, "argv", argv),
                  patch.dict(os.environ, QEMU_DRIVE_FILE=str(original), QEMU_DRIVE_FORMAT="qcow2"),
                  patch.object(rt_qemu.importlib.util, "spec_from_file_location",
                               return_value=SimpleNamespace(loader=loader)),
                  patch.object(rt_qemu.importlib.util, "module_from_spec", return_value=boot),
                  patch.object(rt_qemu.subprocess, "run", side_effect=compile_or_copy)):
                self.assertEqual(rt_qemu.main(), 0)
            _, _, command, _, _, env = boot.supervise.call_args.args
            self.assertEqual(command[-1], str(out / "disk.img"))
            self.assertEqual(env["QEMU_DRIVE_FILE"], command[-1])
            self.assertEqual(env["QEMU_DRIVE_FORMAT"], "raw")
            self.assertEqual(env["QEMU_COPY_IMAGE"], "0")
            self.assertEqual((out / "disk.img").read_bytes(), b"raw\0")
            self.assertEqual(original.read_bytes(), b"raw")

    def test_existing_log_or_exit_record_refused_before_launch(self):
        spec = importlib.util.spec_from_file_location("boot", QEMU / "boot-test.py")
        boot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(boot)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name in ("serial.log", "serial.process.json"):
                for symlink in (False, True):
                    path = directory / name
                    if symlink:
                        path.symlink_to(directory / "absent")
                    else:
                        path.write_bytes(b"previous evidence")
                    with self.assertRaises(FileExistsError):
                        boot.supervise(directory / "serial.log", directory / "qmp.sock",
                                       ["must-not-start"], 1, 1, {}, preserve_evidence=True)
                    if symlink:
                        self.assertTrue(path.is_symlink())
                    else:
                        self.assertEqual(path.read_bytes(), b"previous evidence")
                    path.unlink()

    def test_isolated_supervisor_loading_restores_search_path(self):
        code = """
import importlib.util
import sys
from unittest import mock
spec = importlib.util.spec_from_file_location("boot", sys.argv[1])
boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)
before = list(sys.path)
assert boot.helpers().SCHEMA == "fs-compare-v2/1"
assert sys.path == before
original_import = __import__
def fail_timing(name, *args, **kwargs):
    if name == "timing":
        raise RuntimeError("fixture")
    return original_import(name, *args, **kwargs)
with mock.patch("builtins.__import__", side_effect=fail_timing):
    try:
        boot.helpers()
    except RuntimeError:
        pass
    else:
        raise AssertionError("missing import failure")
assert sys.path == before
"""
        result = subprocess.run([sys.executable, "-I", "-c", code, str(QEMU / "boot-test.py")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


def make_dtb(path):
    subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(path)],
                   input="/dts-v1/; / { };", text=True, check=True, capture_output=True)


class BootTest(unittest.TestCase):
    def test_slot_metadata_and_duplicate_cmdline(self):
        for slot, partition, root in (("A", 2, 5), ("B", 3, 6)):
            with self.subTest(slot=slot):
                code, _, output = self.exercise(
                    "inspect", entry="run-qemu.sh", ROOT_DEVICE=f"/dev/mmcblk0p{root}",
                    QEMU_EXTRA_APPEND=f"rauc.slot={slot}")
                self.assertEqual(code, 0, output)
                self.assertIn(f"DT partition={partition}", output)
                self.assertIn("DT tryboot=0", output)
                self.assertEqual(output.count(f"rauc.slot={slot}"), 1)
        for root in ("/dev/mmcblk0p2", "/dev/dm-0"):
            code, _, output = self.exercise("inspect", entry="run-qemu.sh", ROOT_DEVICE=root)
            self.assertEqual(code, 0, output)
            self.assertNotIn("rauc.slot=", output)
        for overrides in ({"QEMU_EXTRA_APPEND": "rauc.slot=B"},):
            code, _, output = self.exercise("inspect", entry="run-qemu.sh", **overrides)
            self.assertEqual(code, 2, output)

    def exercise(self, mode="normal", entry="test-boot.sh", interrupt=False,
                 keep_log=True, trial=None, password_cut=False, password_case=None,
                 repeat=False, alternate=None, **overrides):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            image = directory / "sdcard.img"
            image.touch()
            dtb = directory / "base.dtb"
            make_dtb(dtb)
            if trial is not None:
                subprocess.run(["fdtput", "-p", "-c", str(dtb), "/chosen/bootloader"], check=True)
                subprocess.run(["fdtput", "-t", "x", str(dtb),
                                "/chosen/bootloader", "tryboot", str(trial)], check=True)
            state_path = directory / "vm.json"
            environment = {key: value for key, value in os.environ.items()
                           if not key.startswith("QEMU_")}
            environment.update(TMPDIR=str(directory), QEMU_SYSTEM_AARCH64=str(HERE / "fake-vm.py"),
                               KERNEL_IMAGE=str(image), DTB_IMAGE=str(dtb),
                               QEMU_DTB_BLUETOOTH="1", QEMU_COPY_IMAGE="0",
                               QEMU_HASH_IMAGE="0", QEMU_BOOT_TIMEOUT="3",
                               QEMU_STOP_TIMEOUT="0.4", FAKE_VM_MODE=mode,
                               FAKE_VM_STATE=str(state_path))
            if keep_log:
                environment["QEMU_LOG_DIR"] = str(directory / "logs")
            environment.update(overrides)
            command = [str(QEMU / entry), str(image)]
            if entry == "../tools/compare-icount.sh":
                command = [str(QEMU / entry), str(HERE / "fake-vm.py"), str(HERE / "fake-vm.py"), str(image)]
            if password_cut:
                command.append("--password-cut")
            if password_case:
                command.append(password_case)
                environment["FAKE_PASSWORD_CHANGE"] = "1" if password_case == "--password-change" else "0"
            with subprocess.Popen(command, env=environment, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True) as process:
                try:
                    if interrupt:
                        deadline = time.monotonic() + 4
                        while not state_path.exists() and time.monotonic() < deadline:
                            time.sleep(0.01)
                        self.assertTrue(state_path.exists(), "fake VM did not start")
                        process.send_signal(signal.SIGTERM)
                    output, _ = process.communicate(timeout=20 if entry == "../tools/compare-icount.sh" else 10)
                finally:
                    if process.poll() is None:
                        process.kill()
                    if state_path.exists():
                        pid = json.loads(state_path.read_text())["pid"]
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            records = [line.removeprefix("QEMU process result: ") for line in output.splitlines()
                       if line.startswith("QEMU process result: ")]
            record = json.loads(records[-1]) if records else None
            if record:
                if state_path.exists():
                    self.assertFalse(Path(json.loads(state_path.read_text())["dtb"]).exists())
                self.assertTrue(record["reaped"], output)
                if keep_log:
                    root = "mmcblk0p6" if entry == "test-ab.sh" else "mmcblk0p5"
                    root += password_case[1:] if password_case else "-password-cut" if password_cut else ""
                    saved = directory / "logs" / f"serial-{root}.process.json"
                    if not saved.exists() and password_case == "--recovery-reset":
                        saved = directory / "logs" / f"serial-{root}-recovery.process.json"
                    if not saved.exists():
                        saved = directory / "logs" / f"serial-{root}-fresh.process.json"
                    if not saved.exists() and password_cut:
                        saved = directory / "logs" / f"serial-{root}-password-retry.process.json"
                        if not saved.exists():
                            saved = directory / "logs" / f"serial-{root}-cut.process.json"
                    self.assertEqual(json.loads(saved.read_text()), record)
                else:
                    state = json.loads(state_path.read_text())
                    self.assertFalse(Path(state["socket"]).parent.exists())
            if repeat or alternate:
                evidence = {p: p.read_bytes() for p in (directory / "logs").iterdir()}
                if repeat:
                    again = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=10)
                    self.assertEqual(again.returncode, 2 if password_case or password_cut else 0,
                                     again.stdout + again.stderr)
                    if password_case or password_cut:
                        self.assertIn("Refusing to overwrite", again.stderr)
                if alternate:
                    environment["FAKE_PASSWORD_CHANGE"] = "1" if alternate == "--password-change" else "0"
                    other_command = [*command[:-1], alternate]
                    if alternate == "normal":
                        other_command = command[:-1]
                        environment["FAKE_VM_MODE"] = "normal"
                    other = subprocess.run(other_command, env=environment,
                                           capture_output=True, text=True, timeout=10)
                    self.assertEqual(other.returncode, 0, other.stdout + other.stderr)
                    files = list((directory / "logs").iterdir())
                    diagnostics = [p for p in files if p.name.endswith(".diagnostic.json")]
                    self.assertEqual(len(files), 15)
                    self.assertEqual(len(diagnostics), 5)
                    for path in diagnostics:
                        self.assertIsInstance(json.loads(path.read_text()), list)
                if password_case or password_cut:
                    for path, data in evidence.items():
                        self.assertEqual(path.read_bytes(), data)
            return process.returncode, record, output

    def test_normal_quit_both_slots_and_interleaved_events(self):
        for mode, entry in (("normal", "test-boot.sh"), ("normal", "test-ab.sh"),
                            ("events", "test-boot.sh")):
            with self.subTest(mode=mode, entry=entry):
                code, result, output = self.exercise(mode, entry)
                self.assertEqual(code, 0, output)
                self.assertTrue(result["qmp_quit"])
                self.assertEqual(result["returncode"], 0)
                self.assertEqual(result["fallback"], [])

    def test_new_login_modes_fresh_restart_and_profile_rejection(self):
        for login_mode in ("root-dev", "user"):
            code, result, output = self.exercise(QEMU_LOGIN_MODE=login_mode)
            self.assertEqual(code, 0, output)
            self.assertTrue(result["qmp_quit"])
        code, result, output = self.exercise("product-profile", QEMU_LOGIN_MODE="root-dev", QEMU_BOOT_TIMEOUT="0.4")
        self.assertNotEqual(code, 0, output)
        self.assertFalse(result["qmp_quit"])
        code, result, output = self.exercise("wrong-user", QEMU_LOGIN_MODE="user")
        self.assertNotEqual(code, 0, output)
        self.assertFalse(result["qmp_quit"])

    def test_product_entry_rejects_legacy_root(self):
        code, result, output = self.exercise(QEMU_LOGIN_MODE="legacy-root")
        self.assertNotEqual(code, 0, output)
        self.assertIsNone(result)

    def test_password_cut_retries_setup_and_rejects_missing_cut(self):
        code, result, output = self.exercise("password-cut", password_cut=True)
        self.assertEqual(code, 0, output)
        self.assertIn("QEMU first-password SIGKILL injected and reaped.", output)
        self.assertIn("QEMU password retry reached ready", output)
        self.assertEqual(result["account_setup_steps"], 0)
        code, _, output = self.exercise(password_cut=True)
        self.assertNotEqual(code, 0, output)
        self.assertIn("interruption was not injected", output)

    def test_password_change_and_recovery_reset_reject_old_after_restart(self):
        for option in ("--password-change", "--recovery-reset"):
            with self.subTest(option=option):
                code, result, output = self.exercise(password_case=option)
                self.assertEqual(code, 0, output)
                self.assertTrue(result["old_password_rejected"])
                self.assertEqual(result["account_setup_steps"], 0)
                self.assertIn("new password login and sudo probes passed", output)

    def test_password_scenarios_preserve_existing_evidence(self):
        for option in ("--password-change", "--recovery-reset"):
            code, _, output = self.exercise(password_case=option, repeat=True)
            self.assertEqual(code, 0, output)

    def test_password_cut_evidence_survives_repeat_and_normal_boot(self):
        for entry in ("test-boot.sh", "test-ab.sh"):
            code, _, output = self.exercise("password-cut", entry=entry, password_cut=True,
                                           repeat=True, alternate="normal")
            self.assertEqual(code, 0, output)

    def test_non_auth_multi_boot_callers_can_reuse_log_directory(self):
        code, _, output = self.exercise(repeat=True)
        self.assertEqual(code, 0, output)

    def test_compare_icount_two_boots_share_log_directory(self):
        code, _, output = self.exercise(entry="../tools/compare-icount.sh", FAKE_VM_BOOT_DELAY="1.05")
        self.assertEqual(code, 0, output)
        self.assertIn("ratio B/A:", output)

    def test_password_scenarios_have_disjoint_evidence_names(self):
        code, _, output = self.exercise(password_case="--password-change", alternate="--recovery-reset")
        self.assertEqual(code, 0, output)

    def test_password_scenarios_fail_closed_on_guest_regressions(self):
        for option, mode in (("--password-change", "not-persist-password"),
                             ("--password-change", "passwd-status"),
                             ("--password-change", "accept-old-password"),
                             ("--recovery-reset", "no-forced-reset"),
                             ("--recovery-reset", "accept-old-password")):
            with self.subTest(option=option, mode=mode):
                code, _, output = self.exercise(mode, password_case=option, QEMU_BOOT_TIMEOUT="0.7")
                self.assertNotEqual(code, 0, output)

    def test_existing_trial_property_is_preserved_and_invalid_value_rejected(self):
        code, _, output = self.exercise("inspect", entry="run-qemu.sh", trial=1)
        self.assertEqual(code, 0, output)
        self.assertIn("DT tryboot=1", output)
        code, _, output = self.exercise("inspect", entry="run-qemu.sh", trial=2)
        self.assertEqual(code, 2, output)

    def test_nonzero_and_signal_after_acknowledged_quit(self):
        for mode, expected in (("nonzero", 7), ("signal", -signal.SIGKILL)):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode)
                self.assertEqual(code, 1, output)
                self.assertTrue(result["qmp_quit"])
                self.assertEqual(result["returncode"], expected)
                self.assertEqual(result["fallback"], [])

    def test_early_exit_before_and_after_marker_any_status(self):
        for mode in ("exit-before", "exit-after-marker", "exit-before-quit"):
            for status in ("0", "9"):
                with self.subTest(mode=mode, status=status):
                    code, result, output = self.exercise(mode, FAKE_VM_EXIT=status)
                    self.assertEqual(code, 1, output)
                    self.assertFalse(result["qmp_quit"])
                    self.assertIsNotNone(result["error"])

    def test_qmp_connect_error_reply_and_missing_response(self):
        for mode in ("no-server", "refused", "reject", "silent"):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode)
                self.assertEqual(code, 1, output)
                self.assertFalse(result["qmp_quit"])
                self.assertIsNotNone(result["error"])
                self.assertEqual(result["fallback"], ["SIGTERM"])

    def test_hang_after_quit_requires_kill_and_fails(self):
        code, result, output = self.exercise("hang")
        self.assertEqual(code, 1, output)
        self.assertTrue(result["qmp_quit"])
        self.assertEqual(result["fallback"], ["SIGTERM", "SIGKILL"])
        self.assertEqual(result["returncode"], -signal.SIGKILL)

    def test_term_ignoring_timeout_and_interrupted_cleanup_are_bounded(self):
        for mode, interrupt in (("timeout", False), ("interrupt", True)):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode, interrupt=interrupt,
                                                     QEMU_BOOT_TIMEOUT="1")
                self.assertEqual(code, 1 if interrupt else 124, output)
                self.assertFalse(result["qmp_quit"])
                self.assertEqual(result["fallback"], ["SIGTERM", "SIGKILL"])
                self.assertEqual(result["returncode"], -signal.SIGKILL)

    def test_missing_login_times_out(self):
        code, result, output = self.exercise("no-login", QEMU_BOOT_TIMEOUT="0.5")
        self.assertEqual(code, 124, output)
        self.assertFalse(result["qmp_quit"])

    def test_late_panic_mount_and_module_checks_still_fail_after_clean_exit(self):
        for mode in ("late-panic", "no-mount", "bad-mount", "no-modules"):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode)
                self.assertEqual(code, 1, output)
                self.assertTrue(result["qmp_quit"])
                self.assertEqual(result["returncode"], 0)
                self.assertEqual(result["fallback"], [])

    def test_default_log_cleanup_and_explicit_empty_modules(self):
        code, _, output = self.exercise(keep_log=False, QEMU_MODULE_TEST="")
        self.assertEqual(code, 0, output)

    def test_invalid_timeouts_fail_before_starting_vm(self):
        for options in ({"QEMU_BOOT_TIMEOUT": "nan"}, {"QEMU_STOP_TIMEOUT": "0"},
                        {"QEMU_STOP_TIMEOUT": "11"}):
            with self.subTest(options=options):
                code, result, output = self.exercise(**options)
                self.assertEqual(code, 2, output)
                self.assertIsNone(result)

    def test_secret_disclosure_is_failure_and_transcript_is_withheld(self):
        for mode in ("pin-echo", "recovery-echo", "recovery-stdout", "recovery-stderr"):
            with self.subTest(mode=mode):
                code, result, output = self.exercise(mode)
                self.assertEqual(code, 1, output)
                self.assertEqual(result["error"], "PrivacyError")
                self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", output)
                self.assertNotIn("ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567", output)
                self.assertIn("transcript withheld", output)

    def test_exception_payload_cannot_leak_recovery(self):
        code, result, output = self.exercise("secret-exception")
        self.assertEqual(code, 1, output)
        self.assertIsNotNone(result["error"])
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", output)

    def test_readiness_without_authentication_is_not_success(self):
        code, result, output = self.exercise("unauthenticated")
        self.assertEqual(code, 1, output)
        self.assertFalse(result["qmp_quit"])
        self.assertEqual(result["error"], "ValueError")

    def test_interactive_runner_does_not_add_qmp(self):
        code, result, output = self.exercise("inspect", entry="run-qemu.sh")
        self.assertEqual(code, 0, output)
        self.assertIsNone(result)
        self.assertNotIn('"-qmp"', output)


class InspectionTest(unittest.TestCase):
    def test_stage1_scores_require_every_unit_and_no_exposed_unit(self):
        board = QEMU.parent
        spec = importlib.util.spec_from_file_location("stage1", board / "tools/bench/systemd-stage1.py")
        stage1 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stage1)
        units = sorted((board / "rootfs-overlay-systemd/usr/lib/systemd/system").glob("msd-*.service"))
        scores = [f"{unit.name} 7.0 MEDIUM\r\n".encode() for unit in units]
        stage1.check_security(b"".join(scores))
        for output in (b"", b"".join(scores[1:]), b"".join(scores + scores[:1]),
                       b"".join(scores).replace(b"7.0 MEDIUM", b"9.1 UNSAFE", 1)):
            with self.subTest(output=output), self.assertRaises(ValueError):
                stage1.check_security(output)

    def test_guest_poweroff_requires_new_kernel_marker(self):
        spec = importlib.util.spec_from_file_location("boot", QEMU / "boot-test.py")
        boot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(boot)
        marker = b"reboot: Power down"
        for new_text in (marker, b"", b"QEMU exited"):
            with self.subTest(new_text=new_text):
                session = Mock(text=marker)
                session.drain.side_effect = lambda: setattr(session, "text", marker + new_text)
                process = Mock()
                process.poll.side_effect = [None, 0]
                if new_text == marker:
                    boot.wait_guest_poweroff(session, process, 1)
                    session.admin.assert_called_once_with("guest-poweroff", 1)
                    session.pump.assert_called_once()
                else:
                    with self.assertRaisesRegex(ValueError, "guest did not report kernel power down"):
                        boot.wait_guest_poweroff(session, process, 1)

    def test_powerfail_notifier_remounts_after_sync_and_reports_mount_errors(self):
        source = (ROOT / "board/cardputerzero/rootfs-overlay/usr/libexec/msd/powerfail-notify").read_text()
        for code in (0, 1, 32):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                events, kmsg = directory / "events", directory / "kmsg"
                for name, body in (
                        ("sync", 'printf "sync\\n" >>"$EVENTS"\n'),
                        ("mount", 'printf "%s\\n" "$*" >>"$EVENTS"\nexit "$MOUNT_STATUS"\n')):
                    path = directory / name
                    path.write_text("#!/bin/sh\n" + body)
                    path.chmod(0o755)
                self.assertEqual(source.count("\nexit 0\n"), 1)
                script = source.replace("/dev/kmsg", str(kmsg)).replace("\nexit 0\n", "\nwait\nexit 0\n")
                result = subprocess.run(["/bin/sh", "-c", script],
                                        env=dict(os.environ, PATH=str(directory), EVENTS=str(events),
                                                 MOUNT_STATUS=str(code)), capture_output=True)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(events.read_text().splitlines(), ["sync", "-o remount,ro /data"])
                expected = "remounted read-only" if code == 0 else "cannot remount /data read-only"
                self.assertIn(expected, kmsg.read_text())
                if code:
                    self.assertNotIn("remounted read-only", kmsg.read_text())

    def test_powerfail_requires_ro_mount_and_rejected_write_not_just_sysrq(self):
        spec = importlib.util.spec_from_file_location("powerfail_inspection", QEMU / "boot-test.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        good = (b"MSD_POWERFAIL_DATA_STATUS=0\r\n"
                b"/dev/mapper/msd-data /data btrfs ro,noatime,nodev,nosuid 0 0\r\n")
        for response, accepted in (
                (good, True),
                (b"SysRq U: emergency remount filesystems readonly\nEmergency Remount complete\n", False),
                (b"", False), (good.replace(b"STATUS=0", b"STATUS=1"), False),
                (good.replace(b"btrfs ro", b"btrfs rw"), False),
                (good.replace(b"btrfs", b"ext4"), False), (good + good, False)):
            with self.subTest(response=response):
                session = SimpleNamespace(text=b"", send=lambda _: None)
                def receive(*_):
                    session.text = response
                session.receive = receive
                if accepted:
                    module.inspect_powerfail_data(session, 1)
                    session.login_mode = "user"
                    session._send = lambda _: None
                    def refused(_):
                        raise ValueError("arbitrary user send forbidden")
                    session.send = refused
                    session.text = b""
                    module.inspect_powerfail_data(session, 1)
                else:
                    with self.assertRaises(ValueError):
                        module.inspect_powerfail_data(session, 1)

    def test_profiles_checksum_and_each_mount_option_are_required(self):
        spec = importlib.util.spec_from_file_location("boot_inspection", QEMU / "boot-test.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        good = ("MSD_DATA_INSPECT_BEGIN\ncsum_type 1 (xxhash64)\n"
                "Data,DUP:\nMetadata,DUP:\n"
                "/dev/mapper/msd-data /data btrfs rw,noatime,nodev,nosuid,compress=zstd:3 0 0\n")
        def inspect(text):
            session = SimpleNamespace(send=lambda _: None, receive=lambda *_: None,
                                      text=text.encode())
            module.inspect_data(session, 1)
        inspect(good)
        for text in ("", good.replace("1 (xxhash64)", "0 (crc32c)"),
                     good.replace("Data,DUP:", "Data,SINGLE:"),
                     good.replace("Metadata,DUP:", "Metadata,SINGLE:"),
                     *(good.replace(option, "") for option in
                       ("noatime", "nodev", "nosuid", "compress=zstd:3"))):
            with self.subTest(text=text), self.assertRaises(ValueError):
                inspect(text)


class CryptsetupVersionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "cryptsetup_version", ROOT / "board/cardputerzero/tools/bench/cryptsetup-version.py")
        cls.probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.probe)

    def exercise(self, version="2.8.9", missing_image=False, nested=False, existing=False):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            images = directory / "output/images"
            images.mkdir(parents=True)
            original = b"original image"
            for name in ("sdcard.img", "Image", "bcm2710-rpi-cm0.dtb"):
                (images / name).write_bytes(original)
            make_dtb(images / "bcm2710-rpi-cm0.dtb")
            if missing_image:
                (images / "sdcard.img").unlink()
            scratch = directory / "tmp"
            scratch.mkdir()
            evidence = directory / ("new/parent/evidence" if nested else "evidence")
            if existing:
                evidence.mkdir(parents=True)
                (evidence / "serial.log").write_text("preserved evidence")
            state = directory / "vm.json"
            environment = {k: v for k, v in os.environ.items() if not k.startswith("QEMU_")}
            environment.update(TMPDIR=str(scratch), QEMU_DTB_BLUETOOTH="1",
                               QEMU_SYSTEM_AARCH64=str(HERE / "fake-vm.py"),
                               FAKE_VM_MODE="cryptsetup", FAKE_VM_STATE=str(state),
                               FAKE_CRYPTSETUP_VERSION=version)
            result = subprocess.run(
                [sys.executable, self.probe.__file__, str(images.parent),
                 str(evidence), "2.8.9"],
                env=environment, capture_output=True, text=True, timeout=15)
            self.assertEqual(list(scratch.iterdir()), [], result.stderr)
            if existing:
                self.assertFalse(state.exists())
                self.assertEqual(list(evidence.iterdir()), [evidence / "serial.log"])
                self.assertEqual((evidence / "serial.log").read_text(), "preserved evidence")
                return result, None
            record = json.loads((evidence / "process.json").read_text())
            if missing_image:
                self.assertFalse(state.exists())
            else:
                vm = json.loads(state.read_text())
                self.assertFalse(Path(vm["image"]).exists())
                self.assertEqual((images / "sdcard.img").read_bytes(), original)
            return result, record

    def test_probe_cleans_copied_image_after_normal_quit(self):
        result, record = self.exercise()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(record, dict(qmp_quit=True, returncode=0, fallback=[], error=None))

    def test_probe_cleans_copied_image_after_wrong_version(self):
        result, record = self.exercise(version="2.8.7")
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNotNone(record["error"])
        self.assertFalse(record["qmp_quit"])

    def test_probe_cleans_scratch_after_missing_image(self):
        result, record = self.exercise(missing_image=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNotNone(record["error"])

    def test_probe_creates_missing_evidence_parents(self):
        result, record = self.exercise(nested=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(record["qmp_quit"])

    def test_probe_rejects_existing_evidence_without_overwrite(self):
        result, record = self.exercise(nested=True, existing=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileExistsError", result.stderr)
        self.assertIsNone(record)

    def test_target_version(self):
        for line in ("cryptsetup 2.8.9", "cryptsetup 2.8.9 flags: BLKID KEYRING"):
            for newline in ("\n", "\r\n"):
                with self.subTest(line=line, newline=newline):
                    self.probe.check_version(
                        newline.join((line, "CRYPTSETUP_STATUS=0", "")), "2.8.9")

    def test_empty_or_wrong_version_and_status(self):
        valid = "cryptsetup 2.8.9\nCRYPTSETUP_STATUS=0\n"
        for text in ("", "cryptsetup 2.8.9\n", "CRYPTSETUP_STATUS=0\n",
                     valid.replace("2.8.9", "2.8.7"), valid.replace("STATUS=0", "STATUS=1"),
                     valid + valid, valid.replace("2.8.9", "2.8.9-rc1"),
                     valid.replace("cryptsetup ", "echo cryptsetup "),
                     valid.replace("cryptsetup ", "# cryptsetup ")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.probe.check_version(text, "2.8.9")


if __name__ == "__main__":
    unittest.main()
