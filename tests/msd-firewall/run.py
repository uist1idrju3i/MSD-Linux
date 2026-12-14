#!/usr/bin/env python3
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "board/cardputerzero/rootfs-overlay"
RULES = OVERLAY / "etc/nftables.conf"
POLICY = OVERLAY / "usr/libexec/msd/firewall-policy.awk"


class Firewall(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.run = self.root / "run"
        self.current = self.root / "rules"
        self.current.write_text(RULES.read_text())
        self.log = self.root / "calls"
        self.log.touch()
        self.nft = self.script("nft", '''#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
case "$*" in
    "-f "*) [ "${MODE:-ok}" != load-fail ] ;;
    "-s list ruleset")
        [ "${MODE:-ok}" != list-fail ] || exit 1
        cat "$CURRENT_RULES"
        ;;
    *) exit 1 ;;
esac
''')
        source = (OVERLAY / "usr/libexec/msd/msd-firewall").read_text()
        source = source.replace("/run/msd-firewall", str(self.run))
        source = source.replace("/usr/sbin/nft", str(self.nft))
        source = source.replace("/usr/libexec/msd/firewall-policy.awk", str(POLICY))
        self.helper = self.script("helper", source)
        self.env = dict(os.environ, CALLS=str(self.log), CURRENT_RULES=str(self.current))

    def script(self, name, source):
        path = self.root / name
        path.write_text(source)
        path.chmod(0o755)
        return path

    def call(self, *args, status=0):
        result = subprocess.run([str(self.helper), *args], env=self.env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def test_load_then_check(self):
        self.call("load")
        self.assertTrue((self.run / "ready").is_file())
        self.assertFalse((self.run / "blocked").exists())
        self.assertEqual(self.run.stat().st_mode & 0o777, 0o700)
        self.call("check")
        self.assertIn("-f /etc/nftables.conf", self.log.read_text())

    def test_missing_marker_denies_even_with_valid_rules(self):
        self.call("check", status=1)
        self.assertEqual(self.log.read_text(), "")

    def test_failures_revoke_previous_success(self):
        for mode in ("load-fail", "list-fail"):
            with self.subTest(mode=mode):
                self.env["MODE"] = "ok"
                self.call("load")
                self.env["MODE"] = mode
                self.call("load", status=1)
                self.assertTrue((self.run / "blocked").exists())
                self.assertFalse((self.run / "ready").exists())
                self.call("check", status=1)

    def test_empty_or_changed_policy_denies(self):
        original = RULES.read_text()
        variants = ("", original.replace("policy drop", "policy accept", 1),
                    original.replace("hook forward", "hook input"),
                    original.replace("inet msd_firewall", "ip msd_firewall"),
                    original + "\ntable inet unexpected { }\n",
                    original.replace("policy accept", "policy drop"))
        for source in variants:
            with self.subTest(source=source[:60]):
                self.current.write_text(source)
                self.call("load", status=1)
                self.call("check", status=1)

    def test_runtime_list_failure_or_policy_change_denies(self):
        self.call("load")
        self.env["MODE"] = "list-fail"
        self.call("check", status=1)
        self.env["MODE"] = "ok"
        self.current.write_text("")
        self.call("check", status=1)

    def test_blocked_overrides_ready(self):
        self.call("load")
        (self.run / "blocked").touch()
        self.call("check", status=1)

    def test_canonical_priority_alias(self):
        self.current.write_text(RULES.read_text().replace("priority 0", "priority filter"))
        self.call("load")
        self.call("check")

    def test_s35_failure_continues_boot(self):
        source = (OVERLAY / "etc/init.d/S35nftables").read_text()
        start = self.script("S35", source.replace("/usr/libexec/msd/msd-firewall", str(self.helper)))
        self.env["MODE"] = "load-fail"
        result = subprocess.run([str(start), "start"], env=self.env, capture_output=True,
                                text=True, timeout=15)
        self.assertEqual(result.returncode, 0)
        self.assertIn("boot will continue", result.stderr)
        self.assertNotRegex(result.stdout + result.stderr, r"[\u3040-\u30ff\u3400-\u9fff]")
        self.call("check", status=1)

    def test_s40_never_calls_ifup_without_active_policy(self):
        ifup = self.script("ifup", '#!/bin/sh\nprintf "ifup\\n" >> "$CALLS"\n')
        ifdown = self.script("ifdown", '#!/bin/sh\nprintf "ifdown\\n" >> "$CALLS"\n')
        source = (OVERLAY / "etc/init.d/S40network").read_text()
        source = (source.replace("/usr/libexec/msd/msd-firewall", str(self.helper))
                  .replace("/sbin/ifup", str(ifup)).replace("/sbin/ifdown", str(ifdown))
                  .replace("/run/network", str(self.root / "network")))
        start = self.script("S40", source)
        def invoke(action):
            return subprocess.run([str(start), action], env=self.env,
                                  capture_output=True, timeout=15).returncode
        self.assertEqual(invoke("start"), 0)
        self.assertNotIn("ifup", self.log.read_text())
        self.call("load")
        self.assertEqual(invoke("start"), 0)
        self.assertIn("ifup", self.log.read_text())
        self.log.write_text("")
        self.current.write_text("")
        self.assertEqual(invoke("restart"), 0)
        self.assertIn("ifdown", self.log.read_text())
        self.assertNotIn("ifup", self.log.read_text())

    def test_bad_arguments_deny(self):
        self.call(status=1)
        self.call("disable", status=1)
        self.call("check", "extra", status=1)

    def test_immutable_policy_and_init_order(self):
        source = (OVERLAY / "etc/init.d/S03msd-etc-overlay").read_text()
        self.assertIn("shells nftables.conf msd-network msd-time.conf unbound; do", source)
        self.assertIn("remount,bind,ro", source)
        self.assertLess("S35nftables", "S40network")
        fragment = (ROOT / "board/cardputerzero/linux.fragment").read_text()
        for symbol in ("IPV6", "NF_TABLES", "NF_TABLES_INET", "NFT_CT", "NF_CONNTRACK",
                       "NFT_REJECT_INET", "NF_REJECT_IPV4", "NF_REJECT_IPV6"):
            self.assertIn(f"CONFIG_{symbol}=y", fragment)

    def test_rule_contract(self):
        text = RULES.read_text()
        self.assertTrue(text.startswith("flush ruleset\n"))
        self.assertEqual(text.count("policy drop;"), 2)
        self.assertEqual(text.count("policy accept;"), 1)
        self.assertLess(text.index("ct state invalid drop"), text.index("ct state established"))
        for token in ("iifname \"lo\" accept", "packet-too-big", "destination-unreachable",
                      "time-exceeded", "parameter-problem", "nd-neighbor-solicit",
                      "nd-neighbor-advert", "nd-router-solicit", "nd-router-advert",
                      "ip6 hoplimit 255",
                      "udp sport 67 udp dport 68", "ip6 saddr fe80::/10 udp sport 547 udp dport 546"):
            self.assertIn(token, text)
        self.assertNotIn("echo-request", text)
        self.assertNotIn("tcp dport", text)

    def test_icmp_allowlist_precedes_conntrack(self):
        lines = [line.strip() for line in RULES.read_text().splitlines()]
        allowed = {
            "ip protocol icmp icmp type { destination-unreachable, time-exceeded, parameter-problem } accept",
            "meta l4proto ipv6-icmp icmpv6 type { destination-unreachable, packet-too-big, time-exceeded, parameter-problem } accept",
            "ip6 hoplimit 255 icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert } accept",
            "ip6 hoplimit 255 ip6 saddr fe80::/10 icmpv6 type nd-router-advert accept",
            "ip6 hoplimit 255 ip6 saddr { fe80::/10, :: } icmpv6 type nd-router-solicit accept",
        }
        self.assertEqual({line for line in lines if "icmp" in line and line.endswith(" accept")}, allowed)
        for family_drop in ("ip protocol icmp drop", "meta l4proto ipv6-icmp drop"):
            self.assertLess(lines.index(family_drop), lines.index("ct state invalid drop"))
            for rule in allowed:
                self.assertLess(lines.index(rule), lines.index(family_drop))
        self.assertNotIn("mld-listener", RULES.read_text())

    def test_icmp_fixture_checksum_and_bad_arguments(self):
        binary = self.root / "icmp-fixture"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/msd-network/icmp-fixture.c"), "-o", str(binary)], check=True)
        result = subprocess.run([binary, "selftest"], capture_output=True, text=True, check=True)
        self.assertIn("ICMP_CHECKSUM_SELFTEST=PASS", result.stdout)
        for arguments in ([], ["unknown"], ["server-ns", ""], ["server-ns", "0"],
                          ["server-ns", "invalid"], ["server-ns", "2147483648"]):
            self.assertEqual(subprocess.run([binary, *arguments]).returncode, 2)
        result = subprocess.run([binary, "server-ns", "999999999"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("AP namespace", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
