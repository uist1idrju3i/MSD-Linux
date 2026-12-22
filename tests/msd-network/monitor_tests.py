import errno
import os
from pathlib import Path
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class GuardSandbox(unittest.TestCase):
    def test_same_uid_path_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            allowed, denied = root / "run", root / "data"
            allowed.mkdir()
            denied.mkdir()
            (denied / "known").write_text("fixture\n")
            binary = root / "sandbox"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", f'-DNETWORK_RUN="{allowed}"',
                            '-DNETWORK_IP="/sbin/ip"', HERE / "guard-sandbox.c", "-o", binary], check=True)
            for mode, error in (("confined", 13), ("unconfined", 0)):
                with self.subTest(mode=mode):
                    result = subprocess.run([binary, mode, denied], text=True, capture_output=True, timeout=5)
                    if mode == "confined" and result.returncode == 77:
                        self.skipTest("Landlock ABI 5 unavailable")
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    print(result.stdout, end="")
                    fd_error = errno.EBADF if mode == "confined" else 0
                    self.assertIn(f"GUARD uid={os.getuid()} fd={fd_error} list={error} read={error} write={error} "
                                  f"rename={error} link={error}", result.stdout)


class Monitor(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="fm-", dir="/dev/shm")
        self.root = Path(self.temporary.name)
        self.root.chmod(0o711)
        self.build = Path(tempfile.mkdtemp(prefix="monitor-build-"))
        self.gate = self.build / "gate"
        self.gate.write_text('#!/bin/sh\nprintf "check\\n" >> "' + str(self.root / 'checks') + '"\n'
                             'if test -f "' + str(self.root / 'check-fds') + '"; then\n'
                             ' test ! -e "/proc/$$/fd/$(cat "' + str(self.root / 'check-fds') + '")" || exit 1\n'
                             'fi\n'
                             'if test -f "' + str(self.root / 'first-delay') + '"; then\n'
                             ' delay=$(cat "' + str(self.root / 'first-delay') + '")\n'
                             ' rm "' + str(self.root / 'first-delay') + '"\n'
                             ' sleep "$delay"\nfi\n'
                             'test ! -f "' + str(self.root / 'blocked') + '" || exit 1\n'
                             'test ! -f "' + str(self.root / 'slow') + '" || sleep 10\n')
        self.gate.chmod(0o755)
        self.monitor = self.build / "monitor"
        self.launcher = self.build / "launcher"
        self.fault = self.build / "fault.so"
        self.ip = self.build / "ip"
        self.ip.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "' + str(self.root / 'flushes') + '"\n'
                           'test ! -f "' + str(self.root / 'fail-flush') + '" || exit 1\n'
                           'case "$1" in -4|-6) family=$1; object=$2; '
                           'while test "$1" != dev; do shift; done; shift; '
                           'rm -f "' + str(self.root) + '/$1-$family-$object" ;; esac\n')
        self.ip.chmod(0o755)
        options = ["cc", "-Wall", "-Wextra", "-Werror", "-DFIREWALL_UID=0", f'-DNETWORK_RUN="{self.root}"']
        subprocess.run(options + [f'-DFIREWALL_CHECK="{self.gate}"', f'-DNETWORK_LAUNCH="{self.launcher}"',
                                 f'-DNETWORK_IP="{self.ip}"',
                                 ROOT / "package/msd-network/monitor.c", "-o", self.monitor], check=True)
        subprocess.run(options + [f'-DNETWORK_IP="{self.ip}"', HERE / "monitor-daemon.c", "-o", self.launcher], check=True)
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                        HERE / "monitor-fault.c", "-ldl", "-o", self.fault], check=True)
        self.reader, self.writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.routes, self.route_writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.process = None
        self.pids = []

    def tearDown(self):
        if self.process:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait(timeout=5)
            self.process.stderr.close()
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.reader.close()
        self.writer.close()
        self.routes.close()
        self.route_writer.close()
        self.temporary.cleanup()
        shutil.rmtree(self.build)

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(predicate())

    def start(self):
        for interface in ("eth0", "wlan0"):
            for family in ("-4", "-6"):
                for object in ("address", "route"):
                    (self.root / f"{interface}-{family}-{object}").touch()
        self.spawn()
        self.wait(lambda: all((self.root / f"{mode}.worker").exists() for mode in ("wifi", "dhcp")))
        self.pids = [int((self.root / f"{mode}.{kind}").read_text())
                     for mode in ("wifi", "dhcp") for kind in ("pid", "worker")]

    def spawn(self, pidfd_failure=False):
        extra = {"PIDFD_TEST_FAILURE": str(self.root / "pidfd-failure")} if pidfd_failure else {}
        self.process = subprocess.Popen([self.monitor], pass_fds=[self.reader.fileno(), self.routes.fileno()],
            env=dict(os.environ, LD_PRELOAD=str(self.fault), FIREWALL_TEST_FD=str(self.reader.fileno()),
                     ROUTE_TEST_FD=str(self.routes.fileno()), ROUTE_TEST_STATE=str(self.root / "wired"),
                     ROUTE_TEST_FAILURES=str(self.root / "dump-failures"), **extra),
            stderr=subprocess.PIPE)

    def test_initial_dump_retries_two_interruptions(self):
        (self.root / "dump-failures").write_text("2\n")
        self.start()
        self.assertEqual((self.root / "dump-failures").read_text(), "0\n")
        self.assertIsNone(self.process.poll())

    def test_firewall_checker_does_not_inherit_monitor_descriptor(self):
        (self.root / "check-fds").write_text(str(self.reader.fileno()))
        self.start()
        self.assertIsNone(self.process.poll())

    def test_initial_dump_three_interruptions_launches_nothing(self):
        (self.root / "dump-failures").write_text("3\n")
        self.spawn()
        self.process.wait(timeout=5)
        self.assertNotEqual(self.process.returncode, 0)
        self.assertEqual((self.root / "dump-failures").read_text(), "0\n")
        self.assertFalse(list(self.root.glob("*.pid")))

    def checks(self):
        return len((self.root / "checks").read_text().splitlines())

    def test_guard_confinement_failure_never_starts_workers(self):
        (self.root / "fail-guard").touch()
        self.spawn()
        self.assertNotEqual(self.process.wait(timeout=5), 0)
        self.assertFalse(list(self.root.glob("*.worker")))

    def event(self, kind=0xa00):
        self.writer.send(struct.pack("=IHHII", 16, kind, 0, 0, 0))

    def stopped(self, flushes=10):
        self.process.wait(timeout=5)
        def dead(pid):
            try:
                return Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z"
            except FileNotFoundError:
                return True
        self.wait(lambda: all(dead(pid) for pid in self.pids))
        self.wait(lambda: (self.root / "flushes").exists() and
                  len((self.root / "flushes").read_text().splitlines()) == flushes)
        calls = (self.root / "flushes").read_text().splitlines()
        for interface in ("wlan0", "eth0"):
            self.assertIn(f"link set dev {interface} down", calls)
            for family in ("-4", "-6"):
                self.assertIn(f"{family} address flush dev {interface}", calls)
                self.assertIn(f"{family} route flush table all dev {interface}", calls)
        self.assertFalse(any("lo" in call or "veth0" in call for call in calls))
        if not (self.root / "fail-flush").exists():
            self.wait(lambda: not any(self.root.glob("*-address")) and not any(self.root.glob("*-route")))

    def request(self, data):
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(3)
            client.connect(str(self.root / "guard/control"))
            client.sendall(data)
            return client.recv(64)

    def test_change_rechecks_and_deleted_rules_stop_entire_groups(self):
        self.start()
        before = self.checks()
        self.event()
        self.wait(lambda: self.checks() > before)
        self.assertIsNone(self.process.poll())
        (self.root / "blocked").touch()
        self.event()
        self.stopped()

    def test_wired_ready_and_loss_keep_both_children_and_firewall_gate(self):
        self.start()
        wifi = int((self.root / "wifi.pid").read_text())
        dhcp = int((self.root / "dhcp.pid").read_text())
        (self.root / "wired").touch()
        self.route_writer.send(b"LOSS")
        self.wait(lambda: struct.unpack("=IIQ", self.request(struct.pack("=IIQ", 6, 0, 0)))[1] > 0)
        self.assertIsNone(self.process.poll())
        self.assertEqual(int((self.root / "wifi.pid").read_text()), wifi)
        self.assertEqual(int((self.root / "dhcp.pid").read_text()), dhcp)
        self.assertFalse((self.root / "flushes").exists())
        self.assertEqual(struct.unpack("=IIQ", self.request(struct.pack("=IIQ", 2, 1, 7))), (4, 1, 7))
        (self.root / "wired").unlink()
        self.route_writer.send(b"LOSS")
        self.wait(lambda: struct.unpack("=IIQ", self.request(struct.pack("=IIQ", 6, 0, 0))) == (7, 0, 0))
        self.assertEqual(int((self.root / "wifi.pid").read_text()), wifi)
        (self.root / "blocked").touch()
        self.assertEqual(struct.unpack("=IIQ", self.request(struct.pack("=IIQ", 3, 1, 8))), (5, 1, 8))
        self.stopped()

    def test_wired_ready_at_start_still_launches_wifi(self):
        (self.root / "wired").touch()
        self.start()
        self.assertTrue((self.root / "wifi.pid").exists())
        operation, index, generation = struct.unpack("=IIQ", self.request(struct.pack("=IIQ", 6, 0, 0)))
        self.assertEqual((operation, generation), (7, 0))
        self.assertGreater(index, 0)
        self.assertIsNone(self.process.poll())

    def test_monitor_sigkill_stops_daemons_and_workers(self):
        self.start()
        self.process.kill()
        self.stopped()

    def test_child_exit_stops_remaining_guard_and_cleans_network(self):
        self.start()
        worker = int((self.root / "wifi.pid").read_text())
        os.kill(worker, signal.SIGKILL)
        self.stopped()
        self.assertFalse((self.root / "guard/control").exists())

    def test_second_pidfd_failure_reaps_both_children_and_removes_listener(self):
        self.spawn(pidfd_failure=True)
        self.assertEqual(self.process.wait(timeout=5), 1)
        children = (self.root / "pidfd-failure").read_text().splitlines()
        self.assertEqual(len(set(children)), 2)
        for pid in children:
            self.assertFalse(Path(f"/proc/{pid}").exists())
        self.assertFalse((self.root / "guard/control").exists())

    def test_all_stop_signals_interrupt_idle_wait(self):
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=number):
                self.start()
                self.process.send_signal(number)
                self.stopped()
                self.assertFalse((self.root / "guard/control").exists())
                self.process.stderr.close()
                self.process = None
                self.pids = []
                (self.root / "flushes").unlink()
                for mode in ("wifi", "dhcp"):
                    (self.root / f"{mode}.worker").unlink()

    def test_flush_failure_still_stops_daemons_and_attempts_both_families(self):
        self.start()
        (self.root / "fail-flush").touch()
        self.process.terminate()
        self.stopped()

    def test_check_timeout_stops_network(self):
        self.start()
        (self.root / "slow").touch()
        begin = time.monotonic()
        self.event()
        self.stopped()
        self.assertGreater(time.monotonic() - begin, 1.8)
        self.assertLess(time.monotonic() - begin, 3.5)

    def startup_client(self):
        return subprocess.run([self.monitor, "check"], capture_output=True, timeout=30)

    def test_first_start_request_has_startup_budget_only_once(self):
        self.start()
        (self.root / "first-delay").write_text("3\n")
        self.assertEqual(self.startup_client().returncode, 0)
        (self.root / "first-delay").write_text("3\n")
        begin = time.monotonic()
        self.assertNotEqual(self.startup_client().returncode, 0)
        self.stopped()
        self.assertLess(time.monotonic() - begin, 3.5)

    def test_first_start_request_retries_then_fails_closed(self):
        self.start()
        (self.root / "blocked").touch()
        before = self.checks()
        self.assertNotEqual(self.startup_client().returncode, 0)
        self.stopped()
        self.assertEqual(self.checks() - before, 2)

    def test_slow_initial_check_succeeds_with_client_waiting(self):
        (self.root / "first-delay").write_text("3\n")
        self.spawn()
        self.wait(lambda: (self.root / "guard/control").exists())
        begin = time.monotonic()
        self.assertEqual(self.startup_client().returncode, 0)
        self.assertGreater(time.monotonic() - begin, 2)
        self.assertEqual(self.checks(), 2)
        self.assertIsNone(self.process.poll())
        self.pids = [int(path.read_text()) for path in self.root.glob("*.pid")]
        self.pids += [int(path.read_text()) for path in self.root.glob("*.worker")]

    def test_timed_out_initial_check_retries_before_reply(self):
        (self.root / "first-delay").write_text("10\n")
        self.spawn()
        self.wait(lambda: (self.root / "guard/control").exists())
        begin = time.monotonic()
        self.assertEqual(self.startup_client().returncode, 0)
        self.assertGreater(time.monotonic() - begin, 4)
        self.assertLess(time.monotonic() - begin, 8)
        self.assertEqual(self.checks(), 3)
        self.pids = [int(path.read_text()) for path in self.root.glob("*.pid")]
        self.pids += [int(path.read_text()) for path in self.root.glob("*.worker")]

    def test_both_initial_timeouts_fail_closed(self):
        (self.root / "slow").touch()
        self.spawn()
        self.wait(lambda: (self.root / "guard/control").exists())
        begin = time.monotonic()
        self.assertNotEqual(self.startup_client().returncode, 0)
        self.process.wait(timeout=5)
        self.assertGreater(time.monotonic() - begin, 9)
        self.assertLess(time.monotonic() - begin, 13)
        self.assertEqual(self.checks(), 2)
        self.assertNotEqual(self.process.returncode, 0)
        self.assertFalse(list(self.root.glob("*.pid")))
        self.assertFalse((self.root / "guard/control").exists())

    def test_netlink_loss_is_fail_closed(self):
        self.start()
        self.event(4)
        self.stopped()

    def test_ipc_permissions_types_and_check_failure(self):
        self.start()
        self.assertEqual((self.root / "guard").stat().st_mode & 0o777, 0o710)
        self.assertEqual((self.root / "guard/control").stat().st_mode & 0o777, 0o660)
        self.assertEqual((self.root / "guard/control").stat().st_gid, 0)
        for packet in (b"", b"short", struct.pack("=IIQ", 999, 1, 7),
                       struct.pack("=IIQ", 6, 1, 0), struct.pack("=IIQ", 6, 0, 1),
                       struct.pack("=IIQ", 2, 0, 7), struct.pack("=IIQ", 2, 1, 0)):
            self.assertFalse(self.request(packet))
        reply = self.request(struct.pack("=IIQ", 2, 1, 7))
        self.assertEqual(struct.unpack("=IIQ", reply), (4, 1, 7))
        (self.root / "blocked").touch()
        reply = self.request(struct.pack("=IIQ", 3, 1, 8))
        self.assertEqual(struct.unpack("=IIQ", reply), (5, 1, 8))
        self.stopped()

    def test_startup_check_failure_launches_nothing(self):
        (self.root / "blocked").touch()
        self.process = subprocess.Popen([self.monitor], pass_fds=[self.reader.fileno()],
            env=dict(os.environ, LD_PRELOAD=str(self.fault), FIREWALL_TEST_FD=str(self.reader.fileno())),
            stderr=subprocess.PIPE)
        self.process.wait(timeout=5)
        self.assertNotEqual(self.process.returncode, 0)
        self.assertEqual(self.checks(), 2)
        self.assertFalse(list(self.root.glob("*.pid")))

    def test_unmanaged_launcher_is_refused(self):
        self.assertNotEqual(subprocess.run([self.launcher, "wifi"], close_fds=True).returncode, 0)
