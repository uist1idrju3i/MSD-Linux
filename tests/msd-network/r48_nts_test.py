from pathlib import Path
import json
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import r48_nts_qemu as r48
import r48_nts_report as report
import r48_startup_report as startup_report

HERE = Path(__file__).resolve().parent


class Holdover(unittest.TestCase):
    def test_startup_only_excludes_auth_and_measures_before_gate(self):
        script = r48.diagnostic_setup((HERE / "dual-guest.sh").read_text())
        startup = r48.startup_gate_script(script)
        setup = startup.split("    up)")[0]
        self.assertNotIn('/run/hwsim/helper manage "$2"', setup)
        self.assertIn('sleep 10', startup)
        self.assertLess(startup.index("R51_START_SECTORS="),
                        startup.index("if /bin/sh -x /etc/init.d/S45msd-network start"))
        self.assertIn("snapshot setup", startup)
        for invalid in ("", script.replace('        sleep 8', '        sleep 9')):
            with self.assertRaises(ValueError):
                r48.startup_gate_script(invalid)

    def test_startup_report_uses_lf_and_retains_a_successful_control(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            qemu = root / "run" / "qemu"
            qemu.mkdir(parents=True)
            (qemu / "metadata.json").write_text('{"startup_only":true}')
            (qemu / "result.json").write_text('{"status":0,"seconds":1}')
            (qemu / "guest.log").write_text("Starting RAM-only wired and Wi-Fi network: 100%.\n")
            out = root / "summary"
            with patch("sys.argv", ["report", "--out", str(out), str(qemu.parent)]):
                startup_report.main()
            self.assertNotIn(b"\r", out.with_suffix(".csv").read_bytes())
            self.assertEqual(json.loads(out.with_suffix(".json").read_text())["run"]["result"]["status"], 0)

    def test_startup_observations_keep_failures_and_reject_empty_results(self):
        failed = ("R48_S45_FAILED status=1 uptime=340\n"
                  "R48_MONITOR pid=1 call=SIGKILL result=0\n"
                  "R48_MONITOR pid=1 call=waitpid result=2 errno=9\n")
        row = startup_report.observation(failed, 1)
        self.assertEqual((row["s45_status"], row["timeout_kills"], row["wait_statuses"]), (1, 1, "9"))
        success = "Starting RAM-only wired and Wi-Fi network: 100%.\n"
        self.assertEqual(startup_report.observation(success, 0)["s45_status"], 0)
        for text, status in (("", 1), (failed, 0), (failed + success, 1)):
            with self.assertRaises(ValueError):
                startup_report.observation(text, status)

    def test_monitor_diagnostic_wrappers_preserve_results_and_errno(self):
        source = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "r48-monitor-diag.h"
int main(void) {
    int status;
    errno = E2BIG;
    if (poll(NULL, 0, 0) || errno != E2BIG) return 1;
    if (poll(NULL, 0, 100)) return 2;
    if (connect(-1, NULL, 0) != -1 || errno != EBADF) return 3;
    if (waitpid(-1, &status, WNOHANG) != -1 || errno != ECHILD) return 4;
    if (kill(getpid(), 0)) return 5;
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "diagnostic"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-I" + str(HERE),
                            "-x", "c", "-", "-o", str(binary)], input=source, text=True, check=True)
            subprocess.run([str(binary)], check=True)

    def test_transport_counts_exclude_diagnostic_port(self):
        ntp = dict(protocol="udp", a=("10.77.0.2", 123), b=("172.30.1.11", 123),
                   packets_ab=8, packets_ba=7, bytes_ab=1234, first=100, last=140)
        probe = dict(ntp, a=("10.77.0.2", 34567))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("wired", "wifi"):
                (root / (name + ".pcap")).write_bytes(b"capture")
            with patch.object(report.dual_transport, "flows", return_value=[ntp, probe]):
                counts = report.traffic(root)
            self.assertEqual(counts["wifi"], dict(requests=8, responses=7, request_bytes=1234, span_s=40))
            with patch.object(report.dual_transport, "flows", return_value=[]):
                self.assertEqual(report.traffic(root)["wired"]["requests"], 0)
            with patch.object(report.dual_transport, "flows", side_effect=ValueError("bad capture")):
                with self.assertRaises(ValueError):
                    report.traffic(root)

    def test_configs_preserve_authentication_and_quorum(self):
        for config in ("baseline", "poll4"):
            script = r48.setup_script(config)
            self.assertIn("nts iburst", script)
            self.assertNotIn("tos ", script)
            self.assertNotIn("ntp.conf", script)
            self.assertEqual("minpoll 4 maxpoll 6" in script, config == "poll4")
        self.assertEqual(r48.setup_script("baseline"), r48.nts.GUEST)

    def test_unknown_config_is_not_silently_baseline(self):
        for value in ("", "scan10", None):
            with self.assertRaises(ValueError):
                r48.setup_script(value)

    def test_startup_diagnostics_are_ram_only_and_do_not_dump_configuration(self):
        script = (HERE / "dual-guest.sh").read_text()
        instrumented = r48.diagnostic_setup(script)
        self.assertIn("R48_S45_FAILED status=%s", instrumented)
        self.assertIn("/bin/sh -x /etc/init.d/S45msd-network start", instrumented)
        self.assertIn('exit "$status"', instrumented)
        self.assertNotIn("cat /run/msd-network/wifi.conf", instrumented)
        self.assertIn("> /run/hwsim/r48-s45.log", instrumented)
        with self.assertRaises(ValueError):
            r48.diagnostic_setup("")

    def test_probe_validates_response_and_measures_positive_offset(self):
        with tempfile.TemporaryDirectory() as directory:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
                server.bind(("127.0.0.1", 0))
                server.settimeout(3)
                binary = Path(directory) / "probe"
                subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-DR48_TEST",
                                f"-DR48_PORT={server.getsockname()[1]}", str(HERE / "r48-clock.c"),
                                "-o", str(binary)], check=True)
                for kind in ("valid", "empty", "wrong-origin", "unsynced"):
                    def reply():
                        data, address = server.recvfrom(256)
                        packet = bytearray(48)
                        packet[:2] = bytes((0x24 if kind != "unsynced" else 0xe4, 5))
                        packet[24:32] = data[40:48] if kind != "wrong-origin" else b"\0" * 8
                        ntp = time.time() + 2208988800 + .25
                        stamp = struct.pack("!II", int(ntp), int(ntp % 1 * 2**32))
                        packet[32:40] = packet[40:48] = stamp
                        server.sendto(bytes(packet) if kind != "empty" else b"", address)
                    thread = threading.Thread(target=reply)
                    thread.start()
                    result = subprocess.run([str(binary), "127.0.0.1"], capture_output=True, text=True)
                    thread.join()
                    self.assertEqual(result.returncode, 0 if kind == "valid" else 1)
                    if kind == "valid":
                        offset = float(result.stdout.split("offset_ms=")[1].split()[0])
                        self.assertGreater(offset, 200)
                        self.assertLess(offset, 300)
                    else:
                        self.assertEqual(result.stdout, "")
                self.assertEqual(subprocess.run([str(binary), "bad-address"]).returncode, 2)


class Report(unittest.TestCase):
    def fixture(self):
        peers = "".join(
            f"NTP_PEER id={i+1} status=9600 srcadr=172.30.91.{i+11},dstadr=10.77.0.2,"
            "reach=37,hpoll=6,headway=400,timer=20,flash=00\n" for i in range(4))
        sample = ("NTP_SYSTEM=leap=00,stratum=6,peer=1,nts_client_recv_good=50,"
                  "nts_client_recv_bad=0,nts_ke_probes_good=4,nts_ke_probes_bad=0\n"
                  "KERNEL_TIME_STATE=0 STA_UNSYNC=0\nNTP_LOOP=offset=-0.2,frequency=1.5\n"
                  + peers + "R48_QUERY status=0\n"
                  "R48_BLOCK device=/sys/class/block/mmcblk0 sectors=1344\n")
        return ("R48_SAMPLE phase=before-cut uptime=100.0\n" + sample.replace("recv_good=50", "recv_good=40") +
                "R48_DISCONNECT_BEGIN uptime=101.0\nR48_DISCONNECT_END uptime=103.0\n"
                "R48_SAMPLE phase=wifi uptime=120.0\n" + sample +
                "R48_CLOCK offset_ms=-0.2 delay_ms=1.5\n"
                "R48_RECOVERED phase=wifi uptime=120.2\n")

    def test_raw_samples_and_success(self):
        text = self.fixture()
        rows = report.samples(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["headway"], "400|400|400|400")
        summary = report.summarize(rows, text, 0)
        self.assertAlmostEqual(summary["recovery_s"], 19.2)
        self.assertEqual(summary["write_delta"], 0)
        self.assertEqual(summary["good_delta"], 10)
        self.assertEqual(summary["clock_samples"], 1)

    def test_unresolved_initial_association_has_no_srcadr(self):
        text = self.fixture().replace("srcadr=172.30.91.11,", "")
        self.assertEqual(len(report.samples(text)), 2)

    def test_empty_broken_and_duplicate_block_samples(self):
        for text in ("", self.fixture().replace("NTP_SYSTEM=", "BROKEN="),
                     self.fixture().replace("R48_BLOCK device=", "R48_NO_BLOCK device="),
                     self.fixture().replace("NTP_PEER id=4", "LOST id=4")):
            with self.assertRaises(ValueError):
                report.samples(text)
        with self.assertRaises(KeyError):
            report.samples(self.fixture().replace("headway=", "other="))

    def test_late_failure_and_missing_marker_cannot_pass(self):
        text = self.fixture()
        rows = report.samples(text)
        self.assertEqual(report.summarize(rows, text, 1)["status"], "failed-or-incomplete")
        self.assertEqual(report.summarize(rows, text.replace("R48_RECOVERED", "LOST"), 0)["status"],
                         "failed-or-incomplete")

    def test_recovery_requires_auth_quorum_and_wifi(self):
        text = self.fixture()
        for bad in (text.replace("recv_good=50", "recv_good=40"),
                    text.replace("STA_UNSYNC=0", "STA_UNSYNC=1"),
                    text.replace("status=9600", "status=9300"),
                    text.replace("dstadr=10.77.", "dstadr=10.0.")):
            with self.assertRaises(ValueError):
                report.summarize(report.samples(bad), bad, 0)


if __name__ == "__main__":
    unittest.main()
