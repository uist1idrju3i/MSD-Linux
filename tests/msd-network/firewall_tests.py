from pathlib import Path
import signal
import subprocess
import time
import tempfile
import unittest

import qemu
import r52_product_fixture as product
import r52_product_report as product_report
from r52_test import FirewallCost

ROOT = Path(__file__).resolve().parents[2]
reference = qemu.module("firewall_contract_tests", ROOT / "tests/msd-firewall/run.py")


class FirewallCheck(reference.Firewall):
    def test_equivalence_corpus(self):
        FirewallCost().test_policy_matches_existing_awk_for_valid_empty_and_mutated_text()

    def test_library_errors_cannot_allow_valid_output(self):
        self.call("load")
        for mode in ("ctx-fail", "output-fail", "error-fail", "null-output", "empty-output", "list-fail"):
            with self.subTest(mode=mode):
                self.env["MODE"] = mode
                self.call("check", status=1)
                self.env["MODE"] = "ok"
                self.call("load")
                self.env["MODE"] = mode
                self.call("load", status=1)
                self.assertTrue((self.run / "blocked").is_file())
                self.assertFalse((self.run / "ready").exists())
                self.env["MODE"] = "ok"
                self.call("load")

    def test_internal_watchdog_bounds_initialization_dump_and_cleanup(self):
        self.call("load")
        for mode in ("hang-init", "hang-list", "hang-free"):
            with self.subTest(mode=mode):
                self.env["MODE"] = mode
                start = time.monotonic()
                self.call("check", status=1)
                self.assertLess(time.monotonic() - start, 3)
                self.assertGreater(time.monotonic() - start, 0.8)

    def test_load_watchdog_leaves_network_blocked(self):
        self.call("load")
        self.env["MODE"] = "hang-load"
        self.call("load", status=1)
        self.assertTrue((self.run / "blocked").is_file())
        self.assertFalse((self.run / "ready").exists())

    def test_inherited_blocked_alarm_is_unblocked(self):
        self.call("load")
        self.env["MODE"] = "hang-list"
        def blocked_alarm():
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
        result = subprocess.run([self.helper, "check"], env=self.env, preexec_fn=blocked_alarm, timeout=3)
        self.assertEqual(result.returncode, 1)

    def test_broken_blocked_symlink_matches_shell_gate(self):
        self.call("load")
        (self.run / "blocked").symlink_to(self.root / "absent")
        self.call("check")

    def test_production_timeout_is_ten_seconds_and_no_capability_added(self):
        source = (ROOT / "package/msd-network/firewall.c").read_text()
        self.assertIn("#define FIREWALL_TIMEOUT 10", source)
        recipe = (ROOT / "package/msd-network/msd-network.mk").read_text()
        self.assertIn("-lnftables", recipe)
        self.assertIn("openssl nftables", recipe)
        self.assertNotIn("setcap", recipe)

    def test_default_watchdog_exits_one_after_ten_seconds(self):
        self.call("load")
        helper = self.root / "default-timeout"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2",
                        '-DFIREWALL_RUN="' + str(self.run) + '"',
                        "-I" + str(reference.POLICY.parent),
                        str(ROOT / "package/msd-network/firewall.c"),
                        str(reference.POLICY.parent / "nft-stub.c"), "-o", helper], check=True)
        self.env["MODE"] = "hang-list"
        start = time.monotonic()
        result = subprocess.run([helper, "check"], env=self.env, timeout=13)
        elapsed = time.monotonic() - start
        self.assertEqual(result.returncode, 1)
        self.assertGreater(elapsed, 9.5)
        self.assertLess(elapsed, 12)


class ProductFixture(unittest.TestCase):
    def test_report_requires_product_checks_monitors_connects_and_no_writes(self):
        text = "".join(f"R52_CHECK id={i}-product backend=product round={i} status=0 "
                       "censored=0 elapsed_us=100 cpu_us=90\n" for i in range(6))
        text += "R48_MONITOR pid=1 call=check-budget result=2000 errno=0 elapsed_ms=0 uptime_ms=100\n"
        text += "R48_MONITOR pid=1 call=check-done result=2 errno=0 elapsed_ms=100 uptime_ms=200\n"
        text += "R52_PRODUCT_START_SECTORS=1344\nDUAL_FINAL_SECTORS=1344\n"
        text += "HWSIM_CASE case=wpa2 status=PASS\n" * 3
        for fault in ("policy", "flush", "kill"):
            text += f"R52_GATE fault={fault} status=closed\n"
        self.assertTrue(product_report.observation(text, "r", "parallel", Path("guest.log"), 0))
        self.assertTrue(product_report.observation(text.replace("case=wpa2", "ca=wpa2"),
                                                 "r", "parallel", Path("guest.log"), 0))
        self.assertTrue(product_report.observation(
            text.replace("R48_MONITOR pid=1 call=check-budget", "48_MONITOR pid=1 call=check-budget"),
            "r", "parallel", Path("guest.log"), 0))
        self.assertEqual(product_report.observation("", "r", "parallel", Path("guest.log"), 1)[0]["status"], 1)
        for invalid in ("", text.replace("DUAL_FINAL_SECTORS=1344", "DUAL_FINAL_SECTORS=1345"),
                        text.replace("HWSIM_CASE case=wpa2 status=PASS", ""),
                        text.replace("call=check-done", "call=SIGKILL"),
                        text.replace("errno=0 elapsed_ms=100", "errno=256 elapsed_ms=100"),
                        text.replace("R48_MONITOR pid=1 call=check-budget", "missing-budget"),
                        text.replace("result=2000", "result=5001")):
            with self.assertRaises(ValueError):
                product_report.observation(invalid, "r", "parallel", Path("guest.log"), 0)

    def test_installed_product_is_measured_without_replacement(self):
        source = product.benchmark_source()
        self.assertIn('{"product"}', source)
        self.assertIn('"/usr/libexec/msd/msd-firewall"', source)
        self.assertIn("round <= 5", source)
        script = product.guest_script('        /run/hwsim/helper manage "$2"\n        sleep 8')
        self.assertNotIn("mount", script)
        self.assertIn("R52_PRODUCT_START_SECTORS", script)
        faults = product.faults()
        self.assertNotIn("r52-original", faults)
        self.assertNotIn("r52-candidate", faults)
        self.assertIn("for fault in policy flush kill", faults)
        self.assertIn("if /usr/libexec/msd/msd-firewall check; then exit 1; fi", faults)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "bench.c").write_text(source)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                            path / "bench.c", "-o", path / "bench"], check=True)

    def test_monitor_diagnostics_compile_and_keep_deadlines(self):
        source = (ROOT / "package/msd-network/monitor.c").read_text().replace(
            '#include "firewall-ipc.h"', '#include "firewall-ipc.h"\n#include "r48-monitor-diag.h"')
        diagnostic = product.monitor(source)
        self.assertIn("check-done", diagnostic)
        self.assertIn("now() + 2000", diagnostic)
        self.assertIn("now() + 5000", diagnostic)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "monitor.c").write_text(diagnostic)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror",
                            "-I" + str(ROOT / "package/msd-network"),
                            "-I" + str(Path(__file__).resolve().parent),
                            path / "monitor.c", "-o", path / "monitor"], check=True)
