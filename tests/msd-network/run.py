#!/usr/bin/env python3
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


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
                  new_nd1_rdnss="fe80::1")
        self.assertEqual(self.resolv.read_text(), "nameserver fe80::1%eth1\n")
        self.hook(interface="eth0", servers="192.0.2.1 192.0.2.2")
        self.assertEqual(len(self.resolv.read_text().splitlines()), 3)
        self.hook(reason="EXPIRE", interface="eth0", servers="")
        self.assertEqual(self.resolv.read_text(), "nameserver fe80::1%eth1\n")

    def test_dns_output_error_is_reported(self):
        self.resolv.mkdir()
        self.hook(status=1)
        self.assertTrue(self.resolv.is_dir())

    def test_dns_record_symlink_not_followed(self):
        self.resolv.write_text("unchanged")
        (self.run / "resolver/eth1").symlink_to(self.resolv)
        self.hook(status=1)
        self.assertEqual(self.resolv.read_text(), "unchanged")

    def test_filter_and_native_compile(self):
        binary = self.root / "filter"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/filter.c"), "-o", str(binary)], check=True)
        result = subprocess.run([binary], check=True, text=True, capture_output=True)
        self.assertIn("NETFILTER_DENIED_ROUTE_GENERIC_ALLOWED=1", result.stdout)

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


if __name__ == "__main__":
    unittest.main()
