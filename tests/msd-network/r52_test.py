import random
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import r52_fixture as fixture
import r48_nts_qemu as r48
import r52_report as report

HERE = Path(__file__).resolve().parent
POLICY = fixture.FIREWALL.with_name("firewall-policy.awk")
CONFIG = fixture.dual.ROOT / "board/cardputerzero/rootfs-overlay/etc/nftables.conf"


class FirewallCost(unittest.TestCase):
    def test_legacy_fixture_carries_awk_without_product_path(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            with patch.object(fixture.dual.hwsim, "run") as run:
                fixture.prepare(Path("build"), out, Path("fixture.img"))
            self.assertEqual((out / "r52-policy.awk").read_bytes(), POLICY.read_bytes())
            for name in ("original", "staged"):
                text = (out / ("r52-" + name)).read_text()
                self.assertIn("awk -f /run/hwsim/r52-policy.awk", text)
                self.assertNotIn("/usr/libexec/msd/firewall-policy.awk", text)
            self.assertTrue(any(str(call.args[0][-1]) == "::/r52-policy.awk"
                                for call in run.call_args_list))

    def test_report_retains_failure_and_requires_complete_success(self):
        self.assertEqual(report.observation("", "r", "parallel", Path("guest.log"), 1)[0]["status"], 1)
        text = ""
        for i in range(6):
            for backend in ("original", "staged", "candidate"):
                text += (f"R52_CHECK id={i}-{backend} backend={backend} round={i} "
                         "status=0 censored=0 elapsed_us=100 cpu_us=90\r\n")
        for fault in ("policy", "flush", "kill"):
            text += f"R52_GATE fault={fault} status=closed uptime=1\r\n"
        text += "R52_DUMP_EQUAL\r\n"
        rows = report.observation(text, "r", "parallel", Path("guest.log"), 0)
        self.assertEqual(len(rows), 22)
        self.assertEqual(rows[1]["line"], 1)
        for invalid in ("", text.replace("R52_DUMP_EQUAL", ""),
                        text.replace("censored=0", "censored=1"),
                        text.replace("elapsed_us=100", "elapsed_us=-1"),
                        text + text.splitlines()[0] + "\n"):
            with self.assertRaises(ValueError):
                report.observation(invalid, "r", "parallel", Path("guest.log"), 0)

    def test_policy_matches_existing_awk_for_valid_empty_and_mutated_text(self):
        source = r'''
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "r52-policy.h"
int main(void) {
    char *text = NULL;
    size_t size = 0;
    FILE *stream = open_memstream(&text, &size);
    if (!stream) return 2;
    int ch;
    while ((ch = getchar()) != EOF) if (fputc(ch, stream) == EOF) return 2;
    if (fclose(stream)) return 2;
    int result = r52_policy(text);
    free(text);
    return result;
}
'''
        base = CONFIG.read_text()
        cases = [
            "", "\n", base, base.replace("priority 0", "priority filter"),
            base.replace("policy drop", "policy accept", 1),
            base.replace("chain input", "chain alien"),
            base.replace("table inet", "table ip"),
            base + "\ntable inet extra {\n}\n", base + base,
            base.replace("chain forward", "chain input"),
            base.replace("policy drop;", "policy drop; extra", 1),
            base.replace("chain input", "chain \tinput"),
            base.replace("\n", "\r\n"), base.replace("\t", "  "),
            base.replace('iifname "lo" accept', 'iifname "lo" drop'),
            base.replace('iifname "lo" accept', ''),
        ]
        randomizer = random.Random(52)
        lines = base.splitlines()
        for _ in range(200):
            changed = lines.copy()
            index = randomizer.randrange(len(changed))
            changed[index] = randomizer.choice([
                "", "table inet extra {", "chain input {", "chain forward {",
                "chain output {", "type filter hook input priority 0; policy drop;",
                "type filter hook forward priority filter; policy drop;",
                "type filter hook output priority 0; policy accept;", "type alien",
                " ", "\t", changed[index] + " extra", changed[index].replace(" ", "\t"),
            ])
            cases.append("\n".join(changed) + randomizer.choice(["\n", ""]))
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "policy"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2", "-x", "c", "-",
                            "-I" + str(HERE), "-o", binary], input=source, text=True, check=True)
            for text in cases:
                with self.subTest(text=text):
                    expected = subprocess.run(["awk", "-f", POLICY], input=text, text=True).returncode
                    actual = subprocess.run([binary], input=text, text=True).returncode
                    self.assertEqual(actual, expected)
        self.assertEqual(subprocess.run(["awk", "-f", POLICY], input=base.replace(
            'iifname "lo" accept', 'iifname "lo" drop'), text=True).returncode, 0)

    def test_shell_instrumentation_preserves_operations_and_rejects_drift(self):
        original = fixture.FIREWALL.read_text()
        instrumented = fixture.staged(original)
        for operation in ('timeout 10 /usr/sbin/nft -s list ruleset',
                          'awk -f /usr/libexec/msd/firewall-policy.awk',
                          'mktemp "$run/ruleset.XXXXXX"', 'rm -f "$snapshot"'):
            self.assertEqual(instrumented.count(operation), original.count(operation))
        subprocess.run(["sh", "-n"], input=instrumented, text=True, check=True)
        for invalid in ("", original.replace("verify() (", "verify() {")):
            with self.assertRaises(ValueError):
                fixture.staged(invalid)

    def test_guest_binds_only_fixture_and_has_three_negative_controls(self):
        script = fixture.guest_script(r48.diagnostic_setup((HERE / "dual-guest.sh").read_text()))
        subprocess.run(["sh", "-n"], input=script, text=True, check=True)
        subprocess.run(["sh", "-n"], input=fixture.faults(), text=True, check=True)
        self.assertIn("for fault in policy flush kill", fixture.faults())
        self.assertIn('if /run/hwsim/r52-original check; then exit 1; fi', fixture.faults())
        self.assertIn('if /run/hwsim/r52-candidate check; then exit 1; fi', fixture.faults())
        self.assertIn("R52_DUMP_EQUAL", script)
        self.assertNotIn("milliseconds() +", script)


if __name__ == "__main__":
    unittest.main()
