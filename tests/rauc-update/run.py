#!/usr/bin/env python3
"""Exercise the only product update entry point with bounded local fixtures."""

import fcntl
import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import pty
import re
import select
import signal
import shutil
import stat
import subprocess
import threading
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "board/cardputerzero/rootfs-overlay"
ENTRY = OVERLAY / "usr/sbin/msd-rauc-update"
LIBEXEC = OVERLAY / "usr/libexec/msd"
RETRY_EN = "Check the error above and retry explicitly"
RETRY_JA = "上記のエラーを確認し、明示的に再実行してください"


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / "bin"
        self.lib = self.root / "lib"
        self.bin.mkdir()
        self.lib.mkdir()
        self.run = self.root / "run"
        self.bundle = self.root / "local.raucb"
        self.bundle.write_text("original bundle")
        self.partition = self.root / "partition"
        self.partition.write_text("old inactive slot")
        self.log = self.root / "calls"
        self.log.touch()
        self.info = self.root / "info.json"
        self.metadata = {"version": "101", "hash": "c" * 64, "images": [
            {"boot": {"size": 8, "checksum": "a" * 64}},
            {"rootfs": {"size": 8, "checksum": "b" * 64}}]}
        self.write_info()
        self.version = self.root / "version"
        self.version.write_text("100\n")
        self.floor = self.root / "floor"
        self.floor.mkdir()
        (self.floor / "min-version").write_text("format=1\nversion=100\n")
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        MSD_RAUC_LIBEXEC_DIR=str(self.lib), MSD_RAUC_RUN_DIR=str(self.run),
                        MSD_RAUC_VERSION_PATH=str(self.version), MSD_RAUC_STATE_DIR=str(self.floor),
                        TEST_LOG=str(self.log), TEST_INFO=str(self.info),
                        TEST_PARTITION=str(self.partition), TEST_SOURCE=str(self.bundle))
        self.resource_sys = self.root / "sys"
        self.resource_sys.mkdir()
        self.mountinfo = self.root / "mountinfo"
        self.mountinfo.touch()
        self.env.update(MSD_RAUC_TEST_NETWORK_GRACE="1",
                        MSD_RAUC_TEST_RESOURCE_SYS=str(self.resource_sys),
                        MSD_RAUC_TEST_RESOURCE_MOUNTS=str(self.mountinfo))
        for name in ("rauc-version", "rauc-common.sh", "rauc-image-info.awk",
                     "rauc-stage-progress", "rauc-progress.awk", "rauc-network-timeout",
                     "rauc-resource-cleanup"):
            (self.lib / name).symlink_to(LIBEXEC / name)
        self.shim(self.lib / "msd-boot-info", """
printf 'boot-info\\n' >> "$TEST_LOG"
[ "${TEST_FAIL:-}" != boot-info ] || exit 12
printf 'slot=%s\\ntryboot=%s\\n' "${TEST_SLOT:-A}" "${TEST_TRIAL:-0}"
""")
        self.shim(self.lib / "msd-time-state", """
printf 'time-state\n' >> "$TEST_LOG"
[ "${TEST_TIME_SYNC:-1}" = 1 ]
case "${TEST_TIME_LOSS:-}" in
    info) ! grep -q boot-info "$TEST_LOG" ;;
    install) ! grep -q ' info ' "$TEST_LOG" ;;
esac
""")
        for name, operation in (("rauc-readback", "readback"), ("rauc-bootloader", "primary")):
            self.shim(self.lib / name, f"""
printf '{operation} %s\\n' "$*" >> "$TEST_LOG"
if [ "${{TEST_SLOW_STAGE:-}}" = {operation} ]; then
    printf '{operation}-start\\n' >> "$TEST_LOG"
    sleep 2
    printf '{operation}-finish\\n' >> "$TEST_LOG"
fi
[ "${{TEST_FAIL:-}}" != {operation} ] || exit 13
""")
        self.shim(self.bin / "rauc", """
printf 'rauc %s\\n' "$*" >> "$TEST_LOG"
operation=
for arg do
    case "$arg" in info|install) operation=$arg ;; esac
done
[ "${TEST_FAIL:-}" != "$operation" ] || exit 14
case "$operation" in
    info)
        sleep "${TEST_DELAY:-0}"
        if [ "${TEST_CHANGE_SOURCE:-0}" = 1 ]; then
            printf 'changed source' > "$TEST_SOURCE"
        fi
        cat "$TEST_INFO"
        ;;
    install)
        if [ "${TEST_MOUNTED_STALL:-0}" = 1 ]; then
            printf '17 1 253:0 / /run/rauc/bundle ro - squashfs /dev/dm-0 ro\n' > "$MSD_RAUC_TEST_RESOURCE_MOUNTS"
            printf 'partial inactive slot' > "$TEST_PARTITION"
            printf 'mounted-stall\n' >> "$TEST_LOG"
            if [ "${TEST_GRACEFUL:-0}" = 1 ]; then
                trap 'sleep 0.2; : > "$MSD_RAUC_TEST_RESOURCE_MOUNTS"; rm -rf "$MSD_RAUC_TEST_RESOURCE_SYS/dm-0" "$MSD_RAUC_TEST_RESOURCE_SYS/nbd0"; printf "grace-cleaned\n" >> "$TEST_LOG"; kill "$sleeper"; exit 1' TERM
            else
                trap '' TERM
            fi
            sleep 60 &
            sleeper=$!
            wait "$sleeper"
            exit 1
        fi
        if [ -n "${TEST_STALL_URL:-}" ]; then
            exec /usr/bin/python3 -c 'import urllib.request,sys; urllib.request.urlopen(sys.argv[1]).read()' "$TEST_STALL_URL"
        fi
        hash=
        for arg do
            case "$arg" in --require-manifest-hash=*) hash=${arg#*=} ;; esac
        done
        [ "$hash" = "${TEST_ACTUAL_HASH:-cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc}" ] || exit 31
        if [ "${TEST_SLOW_STAGE:-}" = install ]; then
            printf 'install-start\\n' >> "$TEST_LOG"
            if [ "${TEST_PROGRESS:-0}" = 1 ]; then
                printf ' 25%% Updating slots\\n 50%% Updating slots\\n'
            fi
            sleep 2
            if [ "${TEST_PROGRESS:-0}" = 1 ]; then
                printf ' 75%% Updating slots\\n'
            fi
            printf 'install-finish\\n' >> "$TEST_LOG"
        fi
        printf ' 50%% Updating slots\\n'
        for arg do bundle=$arg; done
        case "$bundle" in https:*) bundle=$TEST_SOURCE ;; esac
        cp "$bundle" "$TEST_PARTITION"
        ;;
    *) exit 15 ;;
esac
""")
        self.shim(self.bin / "reboot", """
printf 'reboot %s\\n' "$*" >> "$TEST_LOG"
[ "${TEST_FAIL:-}" != reboot ]
""")

    @staticmethod
    def shim(path, content):
        path.write_text("#!/bin/sh\nset -eu\n" + content)
        path.chmod(0o755)

    def write_info(self):
        self.info.write_text(json.dumps(self.metadata))

    def invoke(self, *args, success=False, confirm=True):
        command = ["sh", str(ENTRY), "install"]
        if confirm:
            command.append("--test-confirm")
        command.extend(str(arg) for arg in (args or (self.bundle,)))
        result = subprocess.run(command, env=self.env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        if success:
            self.assertNotIn(RETRY_EN, result.stderr)
            self.assertNotIn(RETRY_JA, result.stderr)
        else:
            self.assert_retry_guidance(result.stderr)
        return result

    def assert_retry_guidance(self, stderr):
        self.assertEqual(stderr.count(RETRY_EN), 1, stderr)
        self.assertEqual(stderr.count(RETRY_JA), 1, stderr)

    def test_empty_and_invalid_commands_offer_retry(self):
        for arguments in ([], ["install"], ["install", "--allow-downgrade", str(self.bundle)]):
            with self.subTest(arguments=arguments):
                result = subprocess.run(["sh", str(ENTRY), *arguments], env=self.env,
                                        text=True, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assert_retry_guidance(result.stderr)
                self.assert_not_installed()

    def test_stalled_refetch_is_bounded_and_unlocks(self):
        connected = threading.Event()
        release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                connected.set()
                release.wait(15)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            self.env["TEST_STALL_URL"] = f"http://127.0.0.1:{server.server_port}/"
            self.env["MSD_RAUC_TEST_NETWORK_LIMIT"] = "2"
            started = time.monotonic()
            result = self.invoke(
                "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
            self.assertTrue(connected.is_set())
            self.assertLess(time.monotonic() - started, 12)
            self.assertIn("HTTPS stage time limit reached", result.stderr)
            self.assertEqual(self.partition.read_text(), "old inactive slot")
            self.assertNotIn("primary ", self.log.read_text())
            self.assertNotIn("reboot ", self.log.read_text())
            with (self.run / "update.lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            release.set()
            server.shutdown()
            thread.join()
            server.server_close()

    def test_invalid_test_deadlines_are_rejected(self):
        for value in ("0", "00", "-1", "1801", "invalid"):
            with self.subTest(value=value):
                self.env["MSD_RAUC_TEST_NETWORK_LIMIT"] = value
                self.invoke()
                self.assert_not_installed()

    def mounted_stall(self, lower="nbd0", graceful=False, fail=False):
        for device, number in (("dm-0", "253:0"), (lower, "43:0"),
                               ("loop9", "7:9")):
            directory = self.resource_sys / device
            directory.mkdir()
            (directory / "dev").write_text(number)
        dm = self.resource_sys / "dm-0"
        (dm / "dm").mkdir()
        (dm / "dm/name").write_text("rauc-verity-bundle")
        (dm / "dm/uuid").write_text("owned-uuid")
        (dm / "slaves").mkdir()
        (dm / "slaves" / lower).symlink_to(self.resource_sys / lower)
        if lower.startswith("nbd"):
            (self.resource_sys / lower / "size").write_text("100")
            (self.resource_sys / lower / "pid").write_text("111")
        else:
            (self.resource_sys / lower / "loop").mkdir()
            (self.resource_sys / lower / "loop/backing_file").write_text("/run/owned-bundle")
        unrelated = self.resource_sys / "loop9/loop"
        unrelated.mkdir()
        (unrelated / "backing_file").write_text("/unrelated/file")
        self.env.update(MSD_RAUC_TEST_NETWORK_LIMIT="2", TEST_MOUNTED_STALL="1",
                        TEST_GRACEFUL=str(int(graceful)),
                        TEST_CLEANUP_FAIL=str(int(fail)))
        self.shim(self.bin / "umount", """
printf 'cleanup umount %s\\n' "$*" >> "$TEST_LOG"
[ "$TEST_CLEANUP_FAIL" = 0 ] || exit 1
: > "$MSD_RAUC_TEST_RESOURCE_MOUNTS"
""")
        for name in ("dmsetup", "losetup", "nbd-client"):
            self.shim(self.bin / name, f"""
printf 'cleanup {name} %s\\n' "$*" >> "$TEST_LOG"
[ "$TEST_CLEANUP_FAIL" = 0 ] || exit 1
for arg do device=${{arg##*/}}; done
case "$device" in rauc-verity-bundle) device=dm-0 ;; esac
rm -rf "$MSD_RAUC_TEST_RESOURCE_SYS/$device"
""")

    def test_mounted_timeout_allows_graceful_cleanup(self):
        self.mounted_stall(graceful=True)
        result = self.invoke(
            "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
        self.assertIn("grace-cleaned", self.log.read_text())
        self.assertNotIn("cleanup ", self.log.read_text())
        self.assertNotIn("Reboot required", result.stderr)
        with (self.run / "update.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_mounted_timeout_detaches_only_owned_nbd_stack(self):
        self.mounted_stall()
        result = self.invoke(
            "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
        self.assertNotIn("Reboot required", result.stderr)
        self.assertEqual(self.mountinfo.read_text(), "")
        self.assertFalse((self.resource_sys / "dm-0").exists())
        self.assertFalse((self.resource_sys / "nbd0").exists())
        self.assertTrue((self.resource_sys / "loop9").exists())
        log = self.log.read_text()
        self.assertLess(log.index("cleanup umount"), log.index("cleanup dmsetup"))
        self.assertLess(log.index("cleanup dmsetup"), log.index("cleanup nbd-client"))
        self.assertNotIn("primary ", log)
        self.assertNotIn("reboot ", log)
        self.assertEqual(self.partition.read_text(), "partial inactive slot")
        with (self.run / "update.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_remove_error_followed_by_async_deletion_unlocks(self):
        self.mounted_stall()
        self.shim(self.bin / "dmsetup", """
printf 'cleanup dmsetup racing removal\\n' >> "$TEST_LOG"
(sleep 0.2; rm -rf "$MSD_RAUC_TEST_RESOURCE_SYS/dm-0") > /dev/null 2>&1 &
exit 1
""")
        result = self.invoke(
            "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
        self.assertIn("racing removal", self.log.read_text())
        self.assertNotIn("Reboot required", result.stderr)
        self.assertFalse((self.resource_sys / "dm-0").exists())
        self.assertFalse((self.run / "reboot-required").exists())
        self.assertNotIn("primary ", self.log.read_text())
        self.assertNotIn("reboot ", self.log.read_text())
        with (self.run / "update.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_signature_timeout_stops_cancellable_progress_before_cleanup(self):
        self.env.update(TEST_DELAY="10", MSD_RAUC_TEST_NETWORK_LIMIT="1",
                        MSD_RAUC_TEST_NETWORK_GRACE="3")
        result = self.invoke(
            "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
        banner = "Cleaning timed-out update; do not interrupt"
        self.assertIn(banner, result.stdout)
        self.assertIn("後片付け中・中断不可", result.stdout)
        remaining = result.stdout.split(banner, 1)[1]
        self.assertNotIn("Safe to cancel", remaining)
        self.assertNotIn("中断できます", remaining)
        self.assert_cleanup_elapsed(remaining, minimum=1)
        self.assert_not_installed()

    def assert_cleanup_elapsed(self, output, minimum):
        lines = [line for line in output.splitlines()
                 if line.startswith("Cleaning timed-out update /") and "elapsed=" in line]
        values = [int(line.split("elapsed=", 1)[1].split("s", 1)[0]) for line in lines]
        self.assertTrue(values, output)
        self.assertGreaterEqual(max(values), minimum)
        self.assertEqual(values, sorted(values))
        for line, value in zip(lines, values):
            self.assertIn(f"経過={value}秒; Cancellation unavailable / 中断不可", line)

    def test_mounted_timeout_detaches_owned_loop(self):
        self.mounted_stall(lower="loop0")
        result = self.invoke(
            "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
        self.assertNotIn("Reboot required", result.stderr)
        self.assertIn("cleanup losetup -d /dev/loop0", self.log.read_text())
        self.assertTrue((self.resource_sys / "loop9").exists())

    def test_failed_cleanup_holds_lock_until_reboot(self):
        self.mounted_stall(fail=True)
        result = self.invoke(
            "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
        holder = int((self.run / "lock-holder.pid").read_text())
        try:
            self.assert_cleanup_elapsed(result.stdout, minimum=4)
            self.assertIn("Reboot required", result.stderr)
            self.assertIn("再起動が必要", result.stderr)
            self.assertTrue((self.run / "reboot-required").exists())
            self.assertTrue(list(self.run.glob(".update.*")))
            with (self.run / "update.lock").open("w") as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            old = self.log.read_text()
            again = self.invoke()
            self.assertIn("Reboot required", again.stderr)
            self.assertEqual(old, self.log.read_text())
            self.assertNotIn("primary ", old)
            self.assertNotIn("reboot ", old)
        finally:
            os.killpg(holder, signal.SIGKILL)

    def resource_action(self, mode, state):
        return subprocess.run(
            ["sh", str(LIBEXEC / "rauc-resource-cleanup"), mode, str(state),
             str(self.resource_sys), str(self.mountinfo), "/run/rauc",
             str(self.root / "private")],
            env=self.env, capture_output=True, text=True, timeout=5)

    def test_foreign_device_under_mount_prefix_is_not_detached(self):
        self.mounted_stall()
        self.mountinfo.write_text(
            "17 1 253:0 / /run/rauc/bundle ro - squashfs /dev/dm-0 ro\n")
        (self.resource_sys / "dm-0/dm/name").write_text("unrelated-device")
        result = self.resource_action("release", self.root / "resources")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("cleanup ", self.log.read_text())
        self.assertTrue((self.resource_sys / "nbd0").exists())

    def test_cleanup_uses_dependency_order_across_snapshots(self):
        self.mounted_stall()
        self.mountinfo.write_text(
            "17 1 253:0 / /run/rauc/bundle ro - squashfs /dev/dm-0 ro\n")
        state = self.root / "resources"
        self.assertEqual(self.resource_action("snapshot", state).returncode, 0)
        (state / "devices").write_text("nbd0\ndm-0\n")
        result = self.resource_action("release", state)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log.read_text()
        self.assertLess(log.index("cleanup dmsetup"), log.index("cleanup nbd-client"))

    def test_reused_device_identity_is_not_detached(self):
        self.mounted_stall()
        self.mountinfo.write_text(
            "17 1 253:0 / /run/rauc/bundle ro - squashfs /dev/dm-0 ro\n")
        state = self.root / "resources"
        self.assertEqual(self.resource_action("snapshot", state).returncode, 0)
        (self.resource_sys / "dm-0/dm/uuid").write_text("different-owner")
        result = self.resource_action("release", state)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("cleanup ", self.log.read_text())
        self.assertTrue((self.resource_sys / "nbd0").exists())

    @unittest.skipUnless(os.environ.get("MSD_RAUC_TEST_KERNEL_RESOURCES") == "1",
                         "requires an isolated privileged mount namespace")
    def test_kernel_mount_after_timeout_is_released(self):
        image = self.root / "native-fat.img"
        with image.open("wb") as stream:
            stream.truncate(1474560)
        subprocess.run(["mformat", "-i", str(image), "::"], check=True,
                       capture_output=True)
        try:
            with Path("/dev/loop-control").open("rb+") as control:
                number = fcntl.ioctl(control.fileno(), 0x4C82)
        except PermissionError as error:
            self.skipTest(f"raw loop device access unavailable: {error}")
        device = Path(f"/dev/loop{number}")
        if not device.exists():
            os.mknod(device, stat.S_IFBLK | 0o600, os.makedev(7, number))
        subprocess.run(["losetup", "--read-only", str(device), str(image)],
                       check=True, capture_output=True)
        self.addCleanup(self.detach_kernel_loop, device, image)
        prefix = self.root / "mount-prefix"
        point = prefix / "bundle"
        point.mkdir(parents=True)
        receipt = self.root / "mounted-source"
        self.env.update(MSD_RAUC_TEST_NETWORK_LIMIT="2",
                        MSD_RAUC_TEST_RESOURCE_SYS="/sys/class/block",
                        MSD_RAUC_TEST_RESOURCE_MOUNTS="/proc/self/mountinfo",
                        MSD_RAUC_TEST_RESOURCE_PREFIX=str(prefix),
                        TEST_NATIVE_DEVICE=str(device), TEST_NATIVE_POINT=str(point),
                        TEST_NATIVE_RECEIPT=str(receipt))
        self.shim(self.bin / "rauc", """
for arg do
    case "$arg" in info|install) operation=$arg ;; esac
done
if [ "$operation" = info ]; then cat "$TEST_INFO"; exit 0; fi
mount -t vfat -o ro "$TEST_NATIVE_DEVICE" "$TEST_NATIVE_POINT"
awk -v point="$TEST_NATIVE_POINT" '$5 == point { print $3 }' /proc/self/mountinfo > "$TEST_NATIVE_RECEIPT"
trap '' TERM
sleep 60 &
wait
""")
        try:
            result = self.invoke(
                "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/stall.raucb")
            self.assertTrue(receipt.exists(), result.stdout + result.stderr)
            self.assertTrue(receipt.read_text().strip())
            self.assertNotIn("Reboot required", result.stderr)
            self.assertIn("HTTPS stage time limit reached", result.stderr)
            points = [line.split()[4] for line in Path("/proc/self/mountinfo").read_text().splitlines()]
            self.assertNotIn(str(point), points)
            for block in Path("/sys/class/block").glob("loop*/loop/backing_file"):
                self.assertNotEqual(block.read_text().strip(), str(image))
            with (self.run / "update.lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print("Kernel timeout cleanup: mounted read-only FAT loop, then unmounted and detached")
        finally:
            subprocess.run(["umount", str(point)], capture_output=True)
            self.detach_kernel_loop(device, image)
            holder = self.run / "lock-holder.pid"
            if holder.exists():
                os.killpg(int(holder.read_text()), signal.SIGKILL)

    @staticmethod
    def detach_kernel_loop(device, image):
        backing = Path(f"/sys/class/block/{device.name}/loop/backing_file")
        if backing.exists() and backing.read_text().strip() == str(image):
            subprocess.run(["losetup", "-d", str(device)], capture_output=True)

    def test_callback_output_is_monotonic_and_not_replayed(self):
        self.env.update(TEST_SLOW_STAGE="install", TEST_PROGRESS="1")
        result = self.invoke(success=True)
        values = re.findall(r"Updating slots: ([0-9]+)%", result.stdout)
        self.assertEqual(values, ["25", "50", "75"])

    def test_callback_appended_between_read_and_done_is_drained(self):
        output = self.root / "stage.out"
        output.write_text(" 25% Updating slots\n")
        self.env["TEST_PROGRESS_FILE"] = str(output)
        self.shim(self.bin / "awk", """
/usr/bin/awk "$@"
if [ ! -e "$TEST_PROGRESS_FILE.injected" ]; then
    : > "$TEST_PROGRESS_FILE.injected"
    printf ' 100%% Updating slots\\n' >> "$TEST_PROGRESS_FILE"
    : > "${TEST_PROGRESS_FILE%/*}/stage.done"
fi
""")
        result = subprocess.run(
            ["sh", str(LIBEXEC / "rauc-stage-progress"), str(output),
             "Installing", "書込み", "unsafe", "1", str(LIBEXEC)],
            env=self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(re.findall(r"Updating slots: ([0-9]+)%", result.stdout),
                         ["25", "100"])

    def test_unhandled_command_failure_offers_retry_and_preserves_status(self):
        self.shim(self.bin / "mv", "printf 'metadata move failed\\n' >&2\nexit 23\n")
        result = self.invoke()
        self.assertEqual(result.returncode, 23)
        self.assert_not_installed()

    def test_cleanup_failure_also_offers_retry(self):
        self.shim(self.bin / "rm", """
case "$1" in -rf) printf 'cleanup failed\\n' >&2; exit 24 ;; esac
exec /bin/rm "$@"
""")
        self.invoke()
        self.assertIn("reboot 0 tryboot", self.log.read_text())

    def assert_not_installed(self):
        self.assertEqual(self.partition.read_text(), "old inactive slot")
        log = self.log.read_text()
        self.assertNotIn(" install ", log)
        self.assertNotIn("primary ", log)
        self.assertNotIn("reboot ", log)

    def test_success_both_directions_and_fixed_configuration(self):
        for slot, target in (("A", "B"), ("B", "A")):
            with self.subTest(slot=slot):
                self.env["TEST_SLOT"] = slot
                self.log.write_text("")
                result = self.invoke(success=True)
                log = self.log.read_text()
                self.assertIn("rauc --conf=/usr/lib/rauc/system.conf --keyring=/usr/lib/rauc/ca.pem ", log)
                self.assertIn(f"--confopt=system:data-directory={self.run}/.update.", log)
                self.assertIn("rauc --conf=/usr/lib/rauc/system.conf install --require-manifest-hash=" + "c" * 64, log)
                self.assertIn(f"readback {target} ", log)
                self.assertIn(f"primary set-primary {target}", log)
                self.assertIn("reboot 0 tryboot", log)
                self.assertLess(log.index("readback "), log.index("primary "))
                self.assertEqual(self.partition.read_text(), "original bundle")
                self.assertIn("Do not interrupt or power off", result.stdout)
                self.assertIn("中断・電源断をしないでください", result.stdout)
                self.assertIn("100%", result.stdout)
                self.assertIn("Updating slots: 50% / 非実行slotの更新: 50%", result.stdout)
                self.assertIn("確定処理中・中断不可", result.stdout)
                for label in ("Acquiring update lock / 更新lockの取得",
                              "Validating running slot / 実行slotの照合",
                              "Confirming user consent / 利用者の同意確認"):
                    for percent in (0, 100):
                        self.assertIn(f"{label}: {percent}%; Safe to cancel / 中断できます",
                                      result.stdout)
                self.assertFalse(list(self.run.glob(".update.*")))

    def test_dns_checkpoint_runs_in_progress_window_before_install(self):
        self.shim(self.lib / "msd-dns-anchor", """
printf 'dns-anchor %s\\n' "$*" >> "$TEST_LOG"
""")
        result = self.invoke(success=True)
        log = self.log.read_text()
        self.assertLess(log.index("dns-anchor checkpoint"), log.index(" install "))
        self.assertIn("Saving DNS trust anchor / DNS信頼点の保存: 0%", result.stdout)

    def test_dns_checkpoint_failure_prevents_install(self):
        self.shim(self.lib / "msd-dns-anchor", "exit 16\n")
        self.invoke(success=False)
        self.assertNotIn(" install ", self.log.read_text())
        self.assertEqual(self.partition.read_text(), "old inactive slot")

    def test_skipped_dns_checkpoint_does_not_prevent_install(self):
        self.shim(self.lib / "msd-dns-anchor", """
printf 'Skipping DNS checkpoint / DNS信頼点の保存を省略します\\n'
""")
        result = self.invoke(success=True)
        self.assertIn('Skipping DNS checkpoint / DNS信頼点の保存を省略します', result.stdout)
        self.assertIn(' install ', self.log.read_text())

    def test_dns_checkpoint_output_cancellation_prevents_install(self):
        self.shim(self.lib / "msd-dns-anchor", "printf 'checkpoint-output-ready\\n'\n")
        ready, resume = self.root / "output-ready", self.root / "output-resume"
        self.env.update(TEST_OUTPUT_READY=str(ready), TEST_OUTPUT_RESUME=str(resume))
        self.shim(self.bin / "cat", '''
case "$1" in
    */stage.out)
        if [ "$(/bin/cat "$1")" = checkpoint-output-ready ]; then
            touch "$TEST_OUTPUT_READY"
            while [ ! -e "$TEST_OUTPUT_RESUME" ]; do sleep 0.01; done
        fi ;;
esac
exec /bin/cat "$@"
''')
        for sig in (None, signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig):
                ready.unlink(missing_ok=True)
                resume.unlink(missing_ok=True)
                self.partition.write_text("old inactive slot")
                self.log.write_text("")
                process = subprocess.Popen(
                    ["sh", str(ENTRY), "install", "--test-confirm", str(self.bundle)],
                    env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    deadline = time.monotonic() + 10
                    while not ready.exists():
                        self.assertIsNone(process.poll())
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
                    if sig is not None:
                        os.kill(process.pid, sig)
                        time.sleep(0.1)
                    resume.touch()
                    stdout, stderr = process.communicate(timeout=10)
                    if sig is None:
                        self.assertEqual(process.returncode, 0, stdout + stderr)
                        self.assertIn(" install ", self.log.read_text())
                    else:
                        self.assertNotEqual(process.returncode, 0)
                        self.assertIn("中断要求を保留", stdout)
                        self.assertIn("安全な区切りで中断しました", stderr)
                        self.assertNotIn(" install ", self.log.read_text())
                        self.assertEqual(self.partition.read_text(), "old inactive slot")
                finally:
                    resume.touch()
                    if process.poll() is None:
                        process.kill()
                        process.communicate()

    def dns_checkpoint_fixture(self):
        run, data = self.root / "dns-run", self.root / "dns-data"
        run.mkdir(mode=0o755)
        data.mkdir(mode=0o700)
        config = self.root / "dns-config.h"
        baseline = OVERLAY / "etc/unbound/root.key"
        config.write_text("\n".join(f'#define {name} "{path}"' for name, path in (
            ("ANCHOR_BASELINE", baseline), ("ANCHOR_PARENT", run),
            ("ANCHOR_RUN", run / "anchor"), ("ANCHOR_DATA_PARENT", data),
            ("ANCHOR_DATA", data / "msd-dns"))) +
            f"\n#define ANCHOR_ROOT_UID {os.getuid()}\n#define ANCHOR_DNS_UID {os.getuid()}\n"
            f"#define ANCHOR_DNS_GID {os.getgid()}\n#define ANCHOR_RAM_FS 0\n")
        binary = self.root / "dns-anchor"
        fault = self.root / "dns-fault.so"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-include", str(config),
                        str(ROOT / "package/msd-dns/anchor.c"), "-o", str(binary), "-lcrypto"], check=True)
        subprocess.run(["cc", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-dns/anchor_fault.c"), "-o", str(fault), "-ldl"], check=True)
        state = ";;id: . 1\n;;last_queried: 200\n" + "".join(
            line + " ;;state=2 [VALID] ;;count=1 ;;lastchange=100\n"
            for line in baseline.read_text().splitlines() if line and not line.startswith(";"))
        saved = data / "msd-dns/root.key"
        ram = run / "anchor/root.key"
        return binary, fault, state, saved, ram

    def test_dns_checkpoint_cancellation_waits_for_durable_save(self):
        binary, fault, state, saved, ram = self.dns_checkpoint_fixture()
        saved.parent.mkdir(mode=0o700)
        ram.parent.mkdir(mode=0o700)
        for after in (1, 2):
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                with self.subTest(fsync=after, signal=sig):
                    for path in saved.parent.glob(".root.key.*"):
                        path.unlink()
                    saved.write_text(state)
                    saved.chmod(0o600)
                    current = state.replace("count=1", "count=2")
                    ram.write_text(current)
                    ram.chmod(0o600)
                    ready, resume = self.root / "save-ready", self.root / "save-resume"
                    ready.unlink(missing_ok=True)
                    resume.unlink(missing_ok=True)
                    self.log.write_text("")
                    self.shim(self.lib / "msd-dns-anchor",
                              f'export LD_PRELOAD="{fault}" ANCHOR_PAUSE="{ready}" '
                              f'ANCHOR_RESUME="{resume}" ANCHOR_PAUSE_AFTER="{after}"\n'
                              f'exec "{binary}" "$@"\n')
                    process = subprocess.Popen(
                        ["sh", str(ENTRY), "install", "--test-confirm", str(self.bundle)],
                        env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    try:
                        deadline = time.monotonic() + 10
                        while not ready.exists():
                            self.assertIsNone(process.poll())
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(0.01)
                        os.kill(process.pid, sig)
                        time.sleep(0.1)
                        pending = process.poll() is None
                        resume.touch()
                        stdout, stderr = process.communicate(timeout=10)
                        self.assertTrue(pending, stdout + stderr)
                        self.assertNotEqual(process.returncode, 0)
                        self.assertIn("中断要求を保留", stdout)
                        self.assertIn("Do not interrupt or power off", stdout)
                        self.assertEqual(saved.read_text(), current)
                        self.assertEqual(list(saved.parent.glob(".root.key.*")), [])
                        self.assertNotIn(" install ", self.log.read_text())
                        self.assertEqual(self.partition.read_text(), "old inactive slot")
                    finally:
                        resume.touch()
                        if process.poll() is None:
                            process.kill()
                            process.communicate()

    def test_real_dns_checkpoint_skip_save_and_abort(self):
        binary, fault, state, saved, ram = self.dns_checkpoint_fixture()
        for scenario in ("missing", "malformed", "unmatched", "bad-checkpoint", "unchanged",
                         "changed", "write", "fsync", "renameat"):
            with self.subTest(scenario=scenario):
                for parent in (ram.parent, saved.parent):
                    if parent.exists():
                        shutil.rmtree(parent)
                    parent.mkdir(mode=0o700)
                saved.write_text("invalid\n" if scenario == "bad-checkpoint" else state)
                saved.chmod(0o600)
                current = state.replace("count=1", "count=2")
                if scenario == "malformed":
                    current = "invalid\n"
                elif scenario == "unmatched":
                    current = state.replace(" 8 2 ", " 9 2 ")
                elif scenario == "unchanged":
                    current = state.replace("last_queried: 200", "last_queried: 999")
                if scenario != "missing":
                    ram.write_text(current)
                    ram.chmod(0o600)
                before, inode = saved.read_bytes(), saved.stat().st_ino
                failed = scenario in ("write", "fsync", "renameat")
                setup = f'export LD_PRELOAD="{fault}" ANCHOR_FAULT="{scenario}"\n' if failed else ""
                self.shim(self.lib / "msd-dns-anchor", setup + f'exec "{binary}" "$@"\n')
                self.log.write_text("")
                result = self.invoke(success=not failed)
                if failed:
                    self.assertNotIn(" install ", self.log.read_text())
                else:
                    self.assertIn(" install ", self.log.read_text())
                if scenario == "changed":
                    self.assertEqual(saved.read_text(), current)
                    self.assertNotEqual(saved.stat().st_ino, inode)
                else:
                    self.assertEqual(saved.read_bytes(), before)
                    self.assertEqual(saved.stat().st_ino, inode)
                if scenario in ("missing", "malformed", "unmatched", "bad-checkpoint"):
                    self.assertIn("Skipping DNS checkpoint", result.stdout)
                    self.assertIn("保存を省略", result.stdout)
                self.assertEqual(list(saved.parent.glob(".root.key.*")), [])

    def test_lock_rejection_precedes_boot_checks(self):
        self.run.mkdir()
        with (self.run / "update.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.invoke()
        self.assertEqual(self.log.read_text(), "")
        self.assert_not_installed()

    def test_noninteractive_confirmation_is_rejected(self):
        self.invoke(confirm=False)
        self.assert_not_installed()
        self.assertNotIn("rauc ", self.log.read_text())

    def test_interactive_yes_and_no(self):
        for answer in ("n", "y"):
            with self.subTest(answer=answer):
                master, slave = pty.openpty()
                try:
                    process = subprocess.Popen(["sh", str(ENTRY), "install", str(self.bundle)],
                                               env=self.env, stdin=slave, stdout=slave, stderr=slave)
                    os.close(slave)
                    slave = None
                    transcript = b""
                    while b"[y/N] " not in transcript:
                        self.assertTrue(select.select([master], [], [], 10)[0])
                        transcript += os.read(master, 8192)
                    os.write(master, (answer + "\ny\n").encode())
                    self.assertEqual(process.wait(timeout=20) == 0, answer == "y")
                finally:
                    os.close(master)
                    if slave is not None:
                        os.close(slave)
                if answer == "n":
                    self.assert_not_installed()

    def test_trial_and_invalid_slot_are_rejected_before_info(self):
        for key, value in (("TEST_TRIAL", "1"), ("TEST_SLOT", "C")):
            with self.subTest(key=key):
                self.env[key] = value
                self.invoke()
                del self.env[key]
                self.assert_not_installed()
                self.assertNotIn("rauc ", self.log.read_text())

    def test_old_same_and_malformed_versions_do_not_write_slots(self):
        for version in ("99", "100", "0", "01", "", " 101", "101\n", 101, None):
            with self.subTest(version=version):
                self.metadata["version"] = version
                self.write_info()
                self.invoke()
                self.assert_not_installed()

    def test_missing_and_corrupt_floor_fail_closed(self):
        for contents in (None, "", "format=1\nversion=0\n", "format=2\nversion=100\n"):
            with self.subTest(contents=contents):
                path = self.floor / "min-version"
                if contents is None:
                    path.unlink()
                else:
                    path.write_text(contents)
                self.invoke()
                self.assert_not_installed()

    def test_floor_above_bundle_rejects_before_install(self):
        (self.floor / "min-version").write_text("format=1\nversion=102\n")
        self.invoke()
        self.assert_not_installed()

    def test_empty_and_duplicate_metadata_are_rejected(self):
        for text in ("", "{}", self.info.read_text().replace('"version":', '"version":"102","version":')):
            with self.subTest(metadata=text):
                self.info.write_text(text)
                self.invoke()
                self.assert_not_installed()

    def test_ram_copy_failure_prevents_info_and_install(self):
        self.shim(self.bin / "cp", "exit 19\n")
        self.invoke()
        self.assert_not_installed()
        self.assertNotIn("rauc ", self.log.read_text())

    def test_nonfiles_old_format_and_unsupported_options(self):
        symlink = self.root / "symlink.raucb"
        symlink.symlink_to(self.bundle)
        fifo = self.root / "fifo.raucb"
        os.mkfifo(fifo)
        for args in ((symlink,), (fifo,), (self.root,), ("-",), ("https://example.com/a.raucb",),
                     ("old.tar",), ("--allow-downgrade", self.bundle), ()):
            with self.subTest(args=args):
                if args:
                    self.invoke(*args)
                else:
                    result = subprocess.run(["sh", str(ENTRY)], env=self.env, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                self.assert_not_installed()

    def test_each_stage_failure_stops_before_activation_or_reboot(self):
        for failed in ("boot-info", "info", "install", "readback", "primary", "reboot"):
            with self.subTest(stage=failed):
                self.env["TEST_FAIL"] = failed
                self.log.write_text("")
                self.partition.write_text("old inactive slot")
                result = self.invoke()
                self.assertIn(" / ", result.stderr)
                log = self.log.read_text()
                if failed in ("boot-info", "info"):
                    self.assert_not_installed()
                if failed == "install":
                    self.assertEqual(self.partition.read_text(), "old inactive slot")
                    self.assertNotIn("readback ", log)
                if failed == "readback":
                    self.assertNotIn("primary ", log)
                if failed != "reboot":
                    self.assertNotIn("reboot ", log)

    def test_same_private_snapshot_is_used_after_source_changes(self):
        self.env["TEST_CHANGE_SOURCE"] = "1"
        self.invoke(success=True)
        self.assertEqual(self.bundle.read_text(), "changed source")
        self.assertEqual(self.partition.read_text(), "original bundle")

    def test_long_stage_has_elapsed_bilingual_progress(self):
        self.env["TEST_DELAY"] = "2"
        result = self.invoke(success=True)
        self.assertIn("elapsed=1s / 経過=1秒", result.stdout)

    def test_public_explicit_asset_url_and_no_local_copy(self):
        url = "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v0.1.0/msd-update.raucb"
        result = self.invoke(url, success=True)
        log = self.log.read_text()
        self.assertEqual(log.count(" info "), 1)
        self.assertEqual(log.count("time-state\n"), 3)
        self.assertIn(" info --output-format=json " + url, log)
        self.assertIn("readback B --verified-metadata ", log)
        self.assertNotIn("Copying local", result.stdout)

    def test_https_requires_time_sync_before_any_network_fetch(self):
        self.env["TEST_TIME_SYNC"] = "0"
        url = "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/x.raucb"
        result = self.invoke(url)
        self.assertEqual(result.returncode, 75)
        self.assertIn("NTS time synchronization required", result.stderr)
        self.assertIn("NTS時刻同期が必要", result.stderr)
        self.assertEqual(self.log.read_text(), "time-state\n")
        self.assertFalse(self.run.exists())

    def test_missing_time_helper_fails_closed_and_local_is_unaffected(self):
        (self.lib / "msd-time-state").unlink()
        url = "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/x.raucb"
        result = self.invoke(url)
        self.assertEqual(result.returncode, 75)
        self.assertEqual(self.log.read_text(), "")
        self.invoke(success=True)

    def test_time_sync_is_rechecked_before_info_and_install(self):
        url = "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/x.raucb"
        for stage in ("info", "install"):
            with self.subTest(stage=stage):
                self.log.write_text("")
                self.env["TEST_TIME_LOSS"] = stage
                self.assertEqual(self.invoke(url).returncode, 75)
                self.assertNotIn(" " + stage + " ", self.log.read_text())

    def test_url_policy_rejects_credentials_queries_escapes_and_moving_tags(self):
        prefix = "https://github.com/uist1idrju3i/MSD-Linux/releases/download/"
        urls = [prefix + tail for tail in (
            "v1/x.raucb?token=x", "v1/x.raucb#fragment", "latest/x.raucb",
            "../x.raucb", "%76/v.raucb", "v1/sub/x.raucb", "v1/.raucb",
            "v1/x.tar", "/x.raucb", "v1/x.raucb\n", "v1/x%20y.raucb")]
        urls += [prefix.replace("https:", "http:") + "v1/x.raucb",
                 prefix.replace("github.com", "token@github.com") + "v1/x.raucb",
                 prefix.replace("MSD-Linux", "other") + "v1/x.raucb",
                 prefix.replace("github.com", "github.com.evil") + "v1/x.raucb",
                 "https://github.com/uist1idrju3i/MSD-Linux/releases/latest/download/x.raucb"]
        for url in urls:
            with self.subTest(url=url):
                self.invoke(url)
                self.assert_not_installed()
        self.assertEqual(self.log.read_text(), "")

    def test_missing_bad_and_changed_manifest_hash_prevent_slot_writes(self):
        for value in (None, "", "x" * 64, "a" * 63, 123):
            with self.subTest(value=value):
                self.metadata["hash"] = value
                self.write_info()
                self.invoke()
                self.assert_not_installed()
        self.metadata["hash"] = "c" * 64
        self.write_info()
        self.env["TEST_ACTUAL_HASH"] = "d" * 64
        self.invoke()
        self.assertEqual(self.partition.read_text(), "old inactive slot")
        self.assertNotIn("readback ", self.log.read_text())
        self.assertNotIn("primary ", self.log.read_text())

    def test_second_confirmation_rejection_prevents_install(self):
        master, slave = pty.openpty()
        process = subprocess.Popen(["sh", str(ENTRY), "install", str(self.bundle)],
                                   env=self.env, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        try:
            transcript = b""
            while transcript.count(b"[y/N] ") < 2:
                self.assertTrue(select.select([master], [], [], 10)[0])
                transcript += os.read(master, 8192)
            os.write(master, b"y\n")
            while "署名済みの版101".encode() not in transcript:
                self.assertTrue(select.select([master], [], [], 10)[0])
                transcript += os.read(master, 8192)
            os.write(master, b"n\n")
            self.assertNotEqual(process.wait(timeout=10), 0)
            self.assertEqual(self.log.read_text().count(" info "), 1)
            self.assert_not_installed()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            os.close(master)

    def signal_stage(self, stage, sig, success=False, bundle=None):
        self.env["TEST_SLOW_STAGE"] = stage
        self.log.write_text("")
        process = subprocess.Popen(["sh", str(ENTRY), "install", "--test-confirm",
                                    str(bundle or self.bundle)], env=self.env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while stage + "-start" not in self.log.read_text():
                self.assertIsNone(process.poll())
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            os.kill(process.pid, sig)
            time.sleep(0.1)
            self.assertIsNone(process.poll())
            stdout, stderr = process.communicate(timeout=10)
            self.assertEqual(process.returncode == 0, success, stdout + stderr)
            self.assertIn(stage + "-finish", self.log.read_text())
            if success:
                self.assertIn("reboot ", self.log.read_text())
                self.assertNotIn(RETRY_EN, stderr)
                self.assertNotIn(RETRY_JA, stderr)
            else:
                self.assert_retry_guidance(stderr)
                self.assertIn("中断要求を保留", stdout)
                self.assertNotIn("primary ", self.log.read_text())
                self.assertNotIn("reboot ", self.log.read_text())
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def test_install_and_readback_cancellation_are_deferred(self):
        for stage in ("install", "readback"):
            for sig in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(stage=stage, signal=sig):
                    self.signal_stage(stage, sig)

    def test_finalization_ignores_cancellation_and_completes(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=sig):
                self.signal_stage("primary", sig, success=True)

    def test_https_cancellation_uses_the_same_safe_boundary(self):
        self.signal_stage("install", signal.SIGTERM, bundle=
                          "https://github.com/uist1idrju3i/MSD-Linux/releases/download/v1/msd.raucb")

    def test_prewrite_cancellation_stops_before_install(self):
        self.env["TEST_DELAY"] = "10"
        process = subprocess.Popen(["sh", str(ENTRY), "install", "--test-confirm",
                                    str(self.bundle)], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while " info " not in self.log.read_text():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            os.kill(process.pid, signal.SIGTERM)
            _, stderr = process.communicate(timeout=3)
            self.assertNotEqual(process.returncode, 0)
            self.assertIn("中断", stderr.decode())
            self.assert_retry_guidance(stderr.decode())
            self.assert_not_installed()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


class QemuHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "writer_measure", ROOT / "board/cardputerzero/tools/bench/rauc-writer-qemu.py")
        cls.measure = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.measure)

    def test_partition_counter_and_byte_delta(self):
        before = self.measure.partition_counters(
            "\n".join(f"MSD_PART_{p}={p}" for p in (2, 3, 5, 6)))
        after = dict(before, **{})
        after[3] += 1
        self.assertEqual(self.measure.deltas(before, after), {2: 0, 3: 512, 5: 0, 6: 0})

    def test_missing_duplicate_and_negative_counters_fail_closed(self):
        valid = "\n".join(f"MSD_PART_{p}=1" for p in (2, 3, 5, 6))
        for text in ("", "MSD_PART_2=1", valid + "\nMSD_PART_2=1", valid.replace("2=1", "2=-1")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.measure.partition_counters(text)
        with self.assertRaises(ValueError):
            self.measure.deltas({p: 1 for p in (2, 3, 5, 6)}, {p: 0 for p in (2, 3, 5, 6)})
        with self.assertRaises(ValueError):
            self.measure.deltas({}, {})

    def test_command_separates_prompt_from_counter_lines(self):
        class Session:
            text = b"# "

            def send(self, value):
                self.sent = value

            def receive(self, _marker, _timeout):
                self.text += (b"\r\nMSD_WRITER_0_BEGIN\r\n"
                              b"MSD_PART_2=0\r\nMSD_PART_3=8\r\n"
                              b"MSD_PART_5=0\r\nMSD_PART_6=0\r\n"
                              b"MSD_WRITER_0_STATUS=0\r\nMSD_WRITER_0_END\r\n# ")

        session = Session()
        probe = self.measure.Probe("test", 100, "A", None, [], 1)
        reply = probe.command(session, "counter command")
        self.assertTrue(session.sent.startswith(b"printf '\\nMSD_WRITER_0_BEGIN\\n'; "))
        self.assertEqual(self.measure.partition_counters(reply), {2: 0, 3: 8, 5: 0, 6: 0})

    def test_failed_preflight_is_preserved_without_starting_qemu(self):
        m = self.measure
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "build/images").mkdir(parents=True)
            (root / "build/images/sdcard.img").write_bytes(b"source image")
            args = m.argparse.Namespace(build=root / "build", output_dir=root / "out", boot_timeout=1,
                                        bundle=None, image=None, initial_version=None, login_mode="user")
            with mock.patch.object(m.argparse.ArgumentParser, "parse_args", return_value=args), \
                    mock.patch.object(m.subprocess, "check_output",
                                      side_effect=["fixture\n", FileNotFoundError("compiler")]), \
                    mock.patch.object(m.BOOT, "supervise") as supervise:
                with self.assertRaises(FileNotFoundError):
                    m.main()
            supervise.assert_not_called()
            result = json.loads((root / "out/result.json").read_text())
            self.assertEqual(result["status"], "failed")
            self.assertIn("FileNotFoundError", result["error"])
            self.assertTrue(result["input_unchanged"])

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("mcopy", "mformat", "mtype")),
                         "mtools are needed for real FAT fixtures")
    def test_boot_fixtures_are_distinct_and_leave_source_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "base.fat"
            with source.open("wb") as stream:
                stream.truncate(1440 * 1024)
            subprocess.run(["mformat", "-i", str(source), "-f", "1440", "::"], check=True)
            before = source.read_bytes()
            results = []
            for version in (200, 300):
                folder = root / str(version)
                folder.mkdir()
                image = folder / "boot.img"
                self.measure.boot_fixture(source, image, version)
                self.assertEqual(subprocess.check_output([
                    "mtype", "-i", str(image), "::/msd-writer-fixture-version.txt"]),
                    f"format=1\nversion={version}\n".encode())
                self.assertEqual(list(folder.iterdir()), [image])
                results.append(image.read_bytes())
            self.assertNotEqual(*results)
            self.assertEqual(source.read_bytes(), before)

    def test_boot_fixture_copy_error_aborts_without_modifying_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "base.fat"
            source.write_bytes(b"original FAT image")
            with mock.patch.object(self.measure.subprocess, "run",
                                   side_effect=subprocess.CalledProcessError(1, "mcopy")):
                with self.assertRaises(subprocess.CalledProcessError):
                    self.measure.boot_fixture(source, root / "boot.img", 200)
            self.assertEqual(source.read_bytes(), b"original FAT image")
            self.assertEqual({p.name for p in root.iterdir()}, {"base.fat", "boot.img"})


if __name__ == "__main__":
    unittest.main()
