#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tarfile
import unittest

import archive
import qemu
from capture_diagnostics import instrument


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "package/msd-network"
OVERLAY = ROOT / "board/cardputerzero/rootfs-overlay"


class Network(unittest.TestCase):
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

    def test_dns_address_validation_and_disconnect(self):
        self.hook(servers="192.0.2.1 2001:db8::1")
        self.assertEqual(self.resolv.read_text(),
                         "nameserver 192.0.2.1\nnameserver 2001:db8::1\n")
        self.hook(reason="NOCARRIER", servers="")
        self.assertEqual(self.resolv.read_text(), "")

    def test_dns_empty_missing_and_invalid(self):
        self.hook(servers="")
        self.assertEqual(self.resolv.read_text(), "")
        self.hook(servers="192.0.2.53")
        old = self.resolv.read_text()
        for invalid in ("1.2.3.4;touch /data/file", "1.2.3.4\nsearch evil", "x" * 4097):
            self.hook(servers=invalid, status=1)
            self.assertEqual(self.resolv.read_text(), old)
        self.assertNotEqual(subprocess.run([self.helper], env={}).returncode, 0)
        self.hook(interface="../bad", status=1)
        self.assertFalse(list(self.run.glob("**/.new-*")))

    def test_ipv6_ra_and_multiple_interfaces(self):
        self.hook(reason="ROUTERADVERT", interface="eth1", servers="",
                  nd1_acquired="100", nd1_now="101", nd1_rdnss1_lifetime="60",
                  nd1_rdnss1_servers="fe80::1")
        self.assertEqual(self.resolv.read_text(), "nameserver fe80::1%eth1\n")
        self.hook(interface="eth0", servers="192.0.2.1 192.0.2.2")
        self.assertEqual(len(self.resolv.read_text().splitlines()), 3)
        self.hook(reason="EXPIRE", interface="eth0", servers="")
        self.assertEqual(self.resolv.read_text(), "nameserver fe80::1%eth1\n")

    def test_ra_indexed_servers_and_lifetimes(self):
        self.hook(reason="ROUTERADVERT", servers="", nd1_acquired="100", nd1_now="110",
                  nd1_rdnss1_lifetime="0", nd1_rdnss1_servers="2001:db8::dead",
                  nd1_rdnss2_lifetime="10", nd1_rdnss2_servers="2001:db8::bad",
                  nd1_rdnss3_lifetime="60", nd1_rdnss3_servers="2001:db8::53",
                  nd2_acquired="100", nd2_now="110", nd2_rdnss1_lifetime="60",
                  nd2_rdnss1_servers="2001:db8::54")
        self.assertEqual(self.resolv.read_text(),
                         "nameserver 2001:db8::53\nnameserver 2001:db8::54\n")

    def test_dns_output_error_is_reported(self):
        self.resolv.mkdir()
        self.hook(status=1)
        self.assertTrue(self.resolv.is_dir())

    def test_dhcp6_information_reply_updates_dns(self):
        self.hook(servers="192.0.2.53")
        self.hook(reason="INFORM6", servers="", new_dhcp6_name_servers="2001:db8::53")
        self.assertEqual(set(self.resolv.read_text().splitlines()),
                         {"nameserver 192.0.2.53", "nameserver 2001:db8::53"})

    def test_link_local_dns_scope_matches_interface(self):
        self.hook(reason="BOUND6", servers="", new_dhcp6_name_servers="fe80::53%eth0")
        self.assertEqual(self.resolv.read_text(), "nameserver fe80::53%eth0\n")
        before = self.resolv.read_text()
        for invalid in ("fe80::53%eth1", "2001:db8::53%eth0", "192.0.2.53%eth0",
                        "fe80::53%", "fe80::53%eth0%eth0"):
            self.hook(reason="BOUND6", servers="", new_dhcp6_name_servers=invalid, status=1)
            self.assertEqual(self.resolv.read_text(), before)

    def test_dns_sources_do_not_clear_other_leases(self):
        self.hook(servers="192.0.2.53")
        self.hook(reason="ROUTERADVERT", servers="")
        self.assertEqual(self.resolv.read_text(), "nameserver 192.0.2.53\n")
        self.hook(reason="BOUND6", servers="", new_dhcp6_name_servers="2001:db8::53")
        self.assertEqual(set(self.resolv.read_text().splitlines()),
                         {"nameserver 192.0.2.53", "nameserver 2001:db8::53"})
        self.hook(reason="EXPIRE6", servers="")
        self.assertEqual(self.resolv.read_text(), "nameserver 192.0.2.53\n")
        self.hook(reason="PREINIT", servers="")
        self.assertEqual(self.resolv.read_text(), "nameserver 192.0.2.53\n")
        self.hook(reason="NOCARRIER", servers="")
        self.assertEqual(self.resolv.read_text(), "")

    def test_duplicate_dns_does_not_consume_backup_slots(self):
        self.hook(reason="BOUND6", servers="",
                  new_dhcp6_name_servers="2001:db8::53 2001:db8::54 2001:db8::55")
        self.hook(reason="ROUTERADVERT", servers="", nd1_acquired="100", nd1_now="101",
                  nd1_rdnss1_lifetime="60", nd1_rdnss1_servers="2001:db8::53")
        self.assertEqual(self.resolv.read_text(),
                         "nameserver 2001:db8::53\nnameserver 2001:db8::54\n"
                         "nameserver 2001:db8::55\n")

    def test_duplicate_link_local_dns_keeps_distinct_scopes(self):
        self.hook(reason="BOUND6", servers="", new_dhcp6_name_servers="fe80::53%eth0")
        self.hook(reason="ROUTERADVERT", servers="", nd1_acquired="100", nd1_now="101",
                  nd1_rdnss1_lifetime="60", nd1_rdnss1_servers="fe80::53%eth0")
        self.hook(reason="BOUND6", interface="eth1", servers="",
                  new_dhcp6_name_servers="fe80::53%eth1")
        self.assertEqual(self.resolv.read_text(),
                         "nameserver fe80::53%eth0\nnameserver fe80::53%eth1\n")

    def test_dns_record_symlink_not_followed(self):
        self.resolv.write_text("unchanged")
        (self.run / "resolver/eth1.v4").symlink_to(self.resolv)
        self.hook(status=1)
        self.assertEqual(self.resolv.read_text(), "unchanged")

    def test_filter_and_native_compile(self):
        binary = self.root / "filter"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/filter.c"), "-o", str(binary)], check=True)
        result = subprocess.run([binary], check=True, text=True, capture_output=True)
        self.assertIn("NETFILTER_DENIED_ROUTE_GENERIC_ALLOWED=1", result.stdout)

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

    def init(self, blocked, missing=False):
        calls = self.root / "calls"
        commands = self.root / "bin"
        commands.mkdir()
        for name in ("start-stop-daemon", "mkdir", "chmod", "chown", "cp", "rm"):
            path = commands / name
            path.write_text('#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$CALLS"\n'
                            'case " $* " in *" -t "*) exit 1 ;; esac\n')
            path.chmod(0o755)
        gate = self.root / "gate"
        gate.write_text(f"#!/bin/sh\nexit {int(blocked)}\n")
        gate.chmod(0o755)
        if missing:
            gate.unlink()
        init = self.root / "init"
        init.write_text((OVERLAY / "etc/init.d/S45msd-network").read_text().replace(
            "/usr/libexec/msd/msd-firewall", str(gate)))
        result = subprocess.run(["/bin/sh", init, "start"], env=dict(os.environ,
                                PATH=str(commands), CALLS=str(calls)),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return calls.read_text()

    def test_gate_blocks_all_daemon_starts_and_runtime_writes(self):
        calls = self.init(True)
        self.assertNotIn(" -S ", calls)
        self.assertNotIn("mkdir", calls)
        self.assertNotIn("cp ", calls)

    def test_gate_allows_both_daemons(self):
        calls = self.init(False)
        self.assertEqual(calls.count(" -S "), 2)
        self.assertIn("-- wifi", calls)
        self.assertIn("-- dhcp", calls)
        self.assertNotIn("/data", calls)
        self.assertNotIn(" +", calls)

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

    def test_dns_options_are_requested_without_search_domains(self):
        config = (OVERLAY / "etc/msd-network/dhcpcd.conf").read_text()
        options = set()
        for line in config.splitlines():
            if line.startswith("option "):
                options.update(line[7:].replace(",", " ").split())
        self.assertEqual(options, {"domain_name_servers", "dhcp6_name_servers"})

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
