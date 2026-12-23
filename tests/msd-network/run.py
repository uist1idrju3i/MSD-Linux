#!/usr/bin/env python3
import csv
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tarfile
import unittest
from unittest import mock

import archive
import qemu
import wpa2_control
from capture_diagnostics import instrument
from hwsim_test import HwsimResult
from monitor_pidfd_qemu import phase_environment
from wifi_tests import WiFi
from monitor_tests import GuardSandbox, Monitor
from store_tests import Store
from persist_accept_tests import PersistAcceptance
from firewall_tests import FirewallCheck, ProductFixture
from r52_test import FirewallCost


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "package/msd-network"
OVERLAY = ROOT / "board/cardputerzero/rootfs-overlay"


class MonitorQemu(unittest.TestCase):
    def test_drive_always_uses_raw_disposable_copy(self):
        with mock.patch.dict(os.environ, QEMU_DRIVE_FILE="/original.img", QEMU_DRIVE_FORMAT="qcow2"):
            for phase in ("seed", "baseline", "pidfd"):
                work = Path("/work") / phase
                disk = work / "disk.img"
                env = phase_environment(Path("/build"), work, disk)
                self.assertEqual(env["QEMU_DRIVE_FILE"], str(disk))
                self.assertEqual(env["QEMU_DRIVE_FORMAT"], "raw")


class Network(unittest.TestCase):
    def test_wpa2_control_preserves_deadlines_and_collects_before_status(self):
        path = ROOT / "tests/msd-network"
        original = (PACKAGE / "monitor.c").read_text()
        monitor = wpa2_control.monitor_source(original)
        for deadline in ("return check_until(now() + 2000);", "if (!check_until(now() + 5000))"):
            self.assertIn(deadline, monitor)
        for marker in ('"request-operation"', '"check-budget"', '"check-done"'):
            self.assertIn(marker, monitor)
        prefix, script = wpa2_control.guest_setup(
            "mount -t vfat -o ro /dev/sda /run/hwsim-input\numount /run/hwsim-input\n",
                                                (path / "dual-guest.sh").read_text())
        self.assertIn("cp /run/hwsim-input/r48-monitor /run/hwsim-input/t75-wifi", prefix)
        self.assertIn('/run/hwsim/helper manage "$2" || status=$?', script)
        self.assertIn('test "$status" = 0', script)
        self.assertIn("/run/hwsim/r48-monitor.log /run/hwsim/t75-wifi.log", script)
        setup, body = wpa2_control.guest_commands(prefix, script)
        self.assertLess(len(setup.encode()), 4096)
        self.assertIn('exec /bin/sh /run/hwsim/t68-setup.sh "$@"', setup)
        self.assertIn('/run/hwsim/helper manage "$2" || status=$?', body)
        for text in (setup, body):
            subprocess.run(["sh", "-n"], input=text, text=True, check=True)

    def test_all_local_patches_required_before_qemu(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "output"
            for package in ("busybox", "msd-ntpsec"):
                patches = root / "board/cardputerzero/patches" / package
                patches.mkdir(parents=True)
                (patches / "0001-test.patch").write_text("patch")
                output = build / "build" / (package + "-1.0")
                output.mkdir(parents=True)
                (output / ".applied_patches_list").write_text(
                    "/work/" + str((patches / "0001-test.patch").relative_to(root)) + "\n")
            qemu.require_local_patches(build, root)
            manifest = build / "build/msd-ntpsec-1.0/.applied_patches_list"
            for text in ("", "/upstream/0001-test.patch\n"):
                manifest.write_text(text)
                with self.assertRaises(ValueError):
                    qemu.require_local_patches(build, root)
            manifest.unlink()
            with self.assertRaises(ValueError):
                qemu.require_local_patches(build, root)
            (build / "build/msd-ntpsec-1.0").rmdir()
            with self.assertRaises(ValueError):
                qemu.require_local_patches(build, root)
            (root / "board/cardputerzero/patches/msd-ntpsec/0001-test.patch").unlink()
            qemu.require_local_patches(build, root)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.run = self.root / "run"
        (self.run / "resolver").mkdir(parents=True)
        self.resolv = self.root / "resolv.conf"
        self.helper = self.root / "resolv"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        f'-DNETWORK_RUN="{self.run}"',
                        f'-DRESOLV_PATH="{self.resolv}"',
                        str(PACKAGE / "resolv.c"), "-o", str(self.helper)], check=True)

    def hook(self, reason="BOUND", interface="eth0", servers="192.0.2.1", status=0, **extra):
        env = dict(PATH=os.environ["PATH"], reason=reason, interface=interface,
                   new_domain_name_servers=servers, **extra)
        result = subprocess.run([self.helper], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stderr)

    def test_loopback_initialization(self):
        subprocess.run([self.helper, "init"], check=True)
        self.assertEqual(self.resolv.read_text(),
                         "nameserver 127.0.0.1\nnameserver ::1\n")
        self.assertEqual(self.resolv.stat().st_mode & 0o777, 0o644)

    def test_dhcp_and_ra_never_change_dns(self):
        subprocess.run([self.helper, "init"], check=True)
        before = self.resolv.read_bytes()
        for reason in ("BOUND", "RENEW", "BOUND6", "INFORM6", "ROUTERADVERT",
                       "EXPIRE", "EXPIRE6", "NOCARRIER", "PREINIT"):
            with self.subTest(reason=reason):
                self.hook(reason=reason, servers="malicious\nsearch example",
                          new_dhcp6_name_servers="2001:db8::53",
                          nd1_rdnss1_servers="fe80::53")
                self.assertEqual(self.resolv.read_bytes(), before)
        self.assertEqual(list((self.run / "resolver").iterdir()), [])

    def test_hook_without_environment_has_no_writes(self):
        subprocess.run([self.helper], env={}, check=True)
        self.assertFalse(self.resolv.exists())

    def test_initializer_replaces_symlink_without_following(self):
        victim = self.root / "victim"
        victim.write_text("unchanged")
        self.resolv.symlink_to(victim)
        subprocess.run([self.helper, "init"], check=True)
        self.assertEqual(victim.read_text(), "unchanged")
        self.assertFalse(self.resolv.is_symlink())

    def test_initializer_reports_output_error(self):
        self.resolv.mkdir()
        self.assertNotEqual(subprocess.run([self.helper, "init"]).returncode, 0)
        self.assertEqual(list(self.root.glob("resolv.conf.*")), [])
        self.assertNotEqual(subprocess.run([self.helper, "unknown"]).returncode, 0)

    def test_filter_and_native_compile(self):
        binary = self.root / "filter"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/filter.c"), "-o", str(binary)], check=True)
        result = subprocess.run([binary], check=True, text=True, capture_output=True)
        self.assertIn("NETFILTER_DENIED_ROUTE_GENERIC_ALLOWED=1", result.stdout)

    def test_wired_carrier_address_reuse_and_notification_loss(self):
        binary = self.root / "wired"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/wired-test.c"), "-o", str(binary)], check=True)
        result = subprocess.run([binary], check=True, capture_output=True, text=True)
        self.assertIn("WIRED_CARRIER_ADDRESS_REUSE_LOSS=PASS", result.stdout)
        self.assertIn("WIRED_CARRIER_ONLY_STALE_ADDRESS=PASS", result.stdout)

    def test_log_limit_survives_exec_and_restart(self):
        binary = self.root / "log-limit"
        log = self.root / "daemon.log"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/log-limit.c"), "-o", str(binary)], check=True)
        for _ in range(2):
            result = subprocess.run([binary, log], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("LOG_LIMIT_SURVIVED_EXEC_AND_EFBIG=1", result.stdout)
            self.assertEqual(log.stat().st_size, 65536)

    def init(self, blocked, missing=False, sysctl_failure=False, tcp_failure=False):
        calls = self.root / "calls"
        commands = self.root / "bin"
        commands.mkdir()
        for name in ("start-stop-daemon", "mkdir", "chmod", "chown", "cp", "rm", "cat", "msd-network-resolv", "msd-firewall-monitor"):
            path = commands / name
            path.write_text('#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$CALLS"\n'
                            'case " $* " in *" -t "*) exit 1 ;; esac\n')
            path.chmod(0o755)
        (commands / "cat").write_text('#!/bin/sh\nexec /bin/cat "$@"\n')
        gate = self.root / "gate"
        gate.write_text(f"#!/bin/sh\nexit {int(blocked)}\n")
        gate.chmod(0o755)
        if missing:
            gate.unlink()
        init = self.root / "init"
        sysctls = self.root / "ipv6"
        for name in ("all", "default", "wlan0"):
            (sysctls / name).mkdir(parents=True)
            (sysctls / name / "use_tempaddr").write_text("0\n")
        if sysctl_failure:
            (sysctls / "wlan0/use_tempaddr").unlink()
            (sysctls / "wlan0/use_tempaddr").mkdir()
        tcp_setting = self.root / "tcp_mtu_probing"
        if tcp_failure:
            tcp_setting.mkdir()
        else:
            tcp_setting.write_text("0\n")
        init.write_text((OVERLAY / "etc/init.d/S45msd-network").read_text().replace(
            "/proc/sys/net/ipv4/tcp_mtu_probing", str(tcp_setting)).replace(
            "/proc/sys/net/ipv6/conf", str(sysctls)).replace(
            "/usr/libexec/msd/msd-firewall-monitor", str(commands / "msd-firewall-monitor")).replace(
            "/usr/libexec/msd/msd-firewall", str(gate)).replace(
            "/usr/libexec/msd/msd-network-resolv", str(commands / "msd-network-resolv")))
        result = subprocess.run(["/bin/sh", init, "start"], env=dict(os.environ,
                                PATH=str(commands), CALLS=str(calls)),
                                text=True, capture_output=True)
        if sysctl_failure or tcp_failure:
            self.assertNotEqual(result.returncode, 0)
            return calls.read_text()
        self.assertEqual(result.returncode, 0, result.stderr)
        for setting in sysctls.glob("*/use_tempaddr"):
            self.assertEqual(setting.read_text(), "0\n" if blocked or missing else "2\n")
        self.assertEqual(tcp_setting.read_text(), "0\n" if blocked or missing else "1\n")
        return calls.read_text()

    def test_gate_blocks_all_daemon_starts_and_runtime_writes(self):
        calls = self.init(True)
        self.assertNotIn(" -S ", calls)
        self.assertNotIn("mkdir", calls)
        self.assertNotIn("cp ", calls)

    def test_gate_allows_supervised_daemons(self):
        calls = self.init(False)
        self.assertEqual(calls.count(" -S "), 1)
        self.assertIn("-x " + str(self.root / "bin/msd-firewall-monitor"), calls)
        self.assertIn("msd-firewall-monitor check", calls)
        self.assertNotIn("/data", calls)
        self.assertNotIn(" +", calls)

    def test_privacy_sysctl_failure_blocks_network(self):
        calls = self.init(False, sysctl_failure=True)
        self.assertNotIn(" -S ", calls)

    def test_tcp_probing_sysctl_failure_blocks_network(self):
        calls = self.init(False, tcp_failure=True)
        self.assertNotIn(" -S ", calls)

    def test_tcp_black_hole_fixture(self):
        binary = self.root / "tcp-bh"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/tcp-bh-fixture.c"), "-o", str(binary)], check=True)
        result = subprocess.run([binary, "selftest"], capture_output=True, text=True, check=True, timeout=10)
        self.assertIn("TCP_BH_SELFTEST=PASS", result.stdout)
        for args in ([], ["invalid"], ["server-ns", ""], ["server-ns", "0"],
                     ["rules-ns", "invalid"], ["counters-ns", "2147483648"]):
            self.assertEqual(subprocess.run([binary, *args]).returncode, 2)

    def test_gate_helper_error_is_fail_closed(self):
        calls = self.init(2)
        self.assertNotIn(" -S ", calls)

    def test_gate_missing_helper_is_fail_closed(self):
        calls = self.init(0, missing=True)
        self.assertNotIn(" -S ", calls)

    def test_accounts_and_immutable_policy(self):
        users = (ROOT / "board/cardputerzero/users.txt").read_text().splitlines()
        for name, uid in (("msd-wifi", 202), ("dhcpcd", 203)):
            self.assertEqual(sum(line.split()[0] == name for line in users), 1)
            self.assertIn(f"{name} {uid} {name} {uid} * - /bin/false - ", "\n".join(users))
        self.assertIn("msd-network", (OVERLAY / "etc/init.d/S03msd-etc-overlay").read_text())
        source = (OVERLAY / "etc/msd-network/wpa_supplicant.conf").read_text()
        self.assertIn("update_config=0", source)
        self.assertIn("pmf=2", source)
        self.assertNotIn("network=", source)

    def test_dns_options_are_not_requested(self):
        config = (OVERLAY / "etc/msd-network/dhcpcd.conf").read_text()
        options = set()
        for line in config.splitlines():
            if line.startswith("option "):
                options.update(line[7:].replace(",", " ").split())
        self.assertEqual(options, {"subnet_mask", "routers", "interface_mtu", "broadcast_address", "classless_static_routes"})
        self.assertIn("nooption domain_name_servers, domain_search, domain_name", config)
        self.assertIn("nooption dhcp6_name_servers, dhcp6_domain_search", config)

    def test_dhcp_numeric_policy_and_privacy(self):
        config = (OVERLAY / "etc/msd-network/dhcpcd.conf").read_text()
        denied = set()
        for line in config.splitlines():
            if line.startswith("nooption "):
                denied.update(int(token) for token in line[9:].replace(",", " ").split() if token.isdecimal())
        allowed = {1, 3, 26, 28, 33, 50, 51, 52, 53, 54, 55, 57, 58, 59, 61, 121, 249}
        self.assertEqual(set(range(1, 255)) - denied, allowed)
        self.assertIn(224, denied)
        self.assertIn("slaac private temporary", config)
        self.assertIn("require dhcp_message_type, dhcp_server_identifier", config)
        self.assertNotIn("allow nd_", config)
        self.assertNotIn("nooption nd_", config)
        self.assertNotIn("static ", config)

    def test_dhcp6_retransmission_options_remain_requested(self):
        config = (OVERLAY / "etc/msd-network/dhcpcd.conf").read_text()
        denied = {token for line in config.splitlines() if line.startswith("nooption ")
                  for token in line[9:].replace(",", " ").split()}
        with (ROOT / "docs/research/component-options/dhcp-wire-options.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        for number, name in ((82, "sol_max_rt"), (83, "inf_max_rt")):
            self.assertNotIn(f"dhcp6_{number}", denied)
            self.assertNotIn(f"dhcp6_{name}", denied)
            row = next(row for row in rows if row["space"] == "dhcp6" and row["option"] == str(number))
            self.assertEqual(row["name"], name)
            self.assertEqual(row["default"], "request印あり")
            self.assertEqual(row["adopted"], "利用対象")

    def test_dhcp_wire_inventory(self):
        spec = importlib.util.spec_from_file_location("dhcp_options", ROOT / "tests/msd-network/dhcp-options.py")
        policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(policy)
        with policy.TABLE.open() as stream:
            rows = list(csv.DictReader(stream))
        kinds = {"dhcp4": "define", "dhcp6": "define6", "nd": "definend"}
        source = "\n".join(f"{kinds[row['space']]} {row['option']} "
                           f"{'request' if row['default'] == 'request印あり' else ''} "
                           f"binhex {row['name']}" for row in rows)
        self.assertEqual(policy.inventory(source), rows)
        with self.assertRaises(ValueError):
            policy.inventory("")
        with self.assertRaises(ValueError):
            policy.inventory("define 1 ipaddress subnet_mask")
        extra = policy.inventory(source + "\ndefine 224 binhex unknown")
        self.assertEqual(next(row for row in extra if row["space"] == "dhcp4" and row["option"] == "224")["adopted"], "除外")

    def test_qemu_dual_stack_and_bidirectional_capture(self):
        args = qemu.network_arguments(Path("/run"), "fresh")
        self.assertIn("ipv4=on,ipv6=on", args)
        self.assertIn("queue=all", args)
        self.assertIn("ipv4=off,ipv6=on",
                      qemu.network_arguments(Path("/run"), "fresh", False))

    def capture(self, limit=1024, fresh=False):
        path = self.root / "privacy.json"
        serial = qemu.module("diagnostic_serial", ROOT / "board/cardputerzero/qemu/serial-session.py")
        instrument(serial, path)
        credentials = serial.Credentials()
        credentials.pin = b"a1" * 12
        credentials.pins = [credentials.pin]
        credentials.password = b"b2" * 24
        credentials.passwords = [credentials.password]
        return serial, serial.Capture(credentials, fresh, limit), path

    def test_capture_normal_status_has_no_diagnostic(self):
        _, capture, path = self.capture()
        capture.feed("serial", b"CapEff:\t0000000000003000\nNoNewPrivs:\t1\n")
        self.assertFalse(path.exists())
        self.assertFalse(capture.failed)

    def test_capture_diagnostic_preserves_guard_and_has_no_secrets(self):
        serial, capture, path = self.capture()
        with self.assertRaises(serial.PrivacyError):
            capture.feed("serial", b"DUID " + capture.credentials.pin + b"\n")
        record = json.loads(path.read_text())
        self.assertEqual(record, dict(rule="pin-echo", channel="serial", line=1,
                                      category="duid", stage="unknown"))
        self.assertTrue(capture.failed)
        self.assertNotIn(capture.credentials.pin, path.read_bytes())
        self.assertNotIn(capture.credentials.password, path.read_bytes())
        self.assertIn(b"transcript withheld", capture.render())

    def test_capture_limit_classification(self):
        serial, capture, path = self.capture(limit=1)
        with self.assertRaises(serial.PrivacyError):
            capture.feed("serial", b"xx")
        self.assertEqual(json.loads(path.read_text())["rule"], "capture-limit")

    def test_capture_recovery_classification_skips_authorized_display(self):
        serial, capture, path = self.capture(fresh=True)
        key = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
        groups = b" ".join(key[i:i + 4] for i in range(0, 32, 4))
        capture.feed("serial", serial.NOTICE + groups + b"\n")
        self.assertFalse(path.exists())
        with self.assertRaises(serial.PrivacyError):
            capture.feed("serial", key + b"\n")
        record = json.loads(path.read_text())
        self.assertEqual(record["rule"], "recovery-echo")
        self.assertEqual(record["line"], 3)
        self.assertNotIn(key, path.read_bytes())

    def test_archive_roundtrip_and_exclusion(self):
        work = self.root / "evidence"
        work.mkdir()
        (work / "probe.log").write_text("passed\n")
        (work / "disk.img").write_bytes(b"not selected")
        output = self.root / "evidence.tar.gz"
        self.assertGreater(archive.create(work, output), 1)
        with tarfile.open(output) as saved:
            self.assertEqual(saved.extractfile("raw/probe.log").read(), b"passed\n")
            self.assertNotIn("raw/disk.img", saved.getnames())
        with self.assertRaises(FileExistsError):
            archive.create(work, output)

    def test_archive_empty_and_private_key_refused(self):
        work = self.root / "evidence"
        work.mkdir()
        output = self.root / "evidence.tar.gz"
        with self.assertRaises(ValueError):
            archive.create(work, output)
        (work / "bad.log").write_text("-----BEGIN PRIVATE KEY-----\nfixture")
        with self.assertRaises(ValueError):
            archive.create(work, output)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
