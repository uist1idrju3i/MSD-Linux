#!/usr/bin/env python3
import unittest
import json
from pathlib import Path
import tempfile
import struct
import subprocess
import sys
from unittest.mock import patch

import dual_qemu as dual
import dual_report as report
import dual_restore_qemu as restore
import dual_nts_qemu as nts
import dual_transport as transport
import dns_gateway_report as gateway


class ServiceFixtureTests(unittest.TestCase):
    def test_gateway_observations_keep_failure_and_listener_state(self):
        rows = gateway.observations('T72_STATE uptime=1.25 pid=0 profile=unavailable available=0 udp53=0 sectors=10\n'
                                    'T72_QUERY phase=wifi elapsed_ms=260 status=1\n')
        self.assertEqual((rows[0]['uptime_s'], rows[0]['pid'], rows[0]['udp53']), ('1.25', '0', '0'))
        self.assertEqual((rows[1]['phase'], rows[1]['status']), ('wifi', '1'))
        self.assertEqual(gateway.observations(''), [])
        row, = gateway.observations('noise\r\r\nT72_STATE uptime=1.25 pid=0 profile=unavailable available=0 udp53=0 sectors=10\r\r\n')
        self.assertEqual(row['line'], 2)
        for text in ('T72_STATE uptime=nan', 'T72_QUERY phase=wifi elapsed_ms= status=0'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                gateway.observations(text)

    def test_gateway_guest_rejects_missing_or_invalid_arguments(self):
        script = dual.HERE / 'dns-gateway-guest.sh'
        self.assertEqual(subprocess.run(['sh', '-n', str(script)], capture_output=True).returncode, 0)
        for args in ([], ['invalid'], ['query'], ['event'], ['event', 'invalid']):
            result = subprocess.run(['sh', str(script), *args], capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_gateway_event_timestamps(self):
        rows = gateway.observations('T72_EVENT phase=restored\n'
                                    'T72_EVENT phase=gateway_restored uptime=308.46\n')
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['kind'], rows[0]['phase'], rows[0]['uptime_s']),
                         ('event', 'gateway_restored', '308.46'))
        with self.assertRaises(ValueError):
            gateway.observations('T72_EVENT phase=usb_off_end uptime=nan')

    def test_gateway_scenario_requires_unmodified_product_mode(self):
        command = [sys.executable, str(dual.HERE / 'dual_qemu.py'), '--build', '.', '--fixture', '.',
                   '--seed', '.', '--out', '.', '--auth', 'wpa2', '--mode', 'candidate', '--scenario', 'dns-gateway']
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('dns-gateway requires product mode', result.stderr)

    def test_private_network_and_docker_identity(self):
        self.assertEqual(str(nts.private_network("172.30.77.0/24")[11]), "172.30.77.11")
        with patch.dict(nts.os.environ, {"MSD_DEV_ROOTLESS": "1"}):
            self.assertEqual(nts.docker_user(), "0:0")
        with patch.dict(nts.os.environ, {"MSD_DEV_ROOTLESS": "0"}):
            self.assertEqual(nts.docker_user(), f"{nts.os.getuid()}:{nts.os.getgid()}")

    def test_empty_public_or_ambiguous_network_is_rejected(self):
        for network in ("", "1.1.1.0/24", "0.0.0.0/24", "127.0.0.0/24", "::/24", "10.0.0.0/8"):
            with self.subTest(network=network), self.assertRaises(ValueError):
                nts.private_network(network)
        with patch.dict(nts.os.environ, {"MSD_DEV_ROOTLESS": ""}), self.assertRaises(ValueError):
            nts.docker_user()

    def test_rootless_detection_uses_daemon_information(self):
        with patch.dict(nts.os.environ, {}, clear=True), patch.object(nts, "run") as command:
            command.return_value.stdout = "[name=rootless]"
            self.assertEqual(nts.docker_user(), "0:0")
            command.assert_called_once_with("docker", "info", "--format", "{{.SecurityOptions}}", capture_output=True, text=True)

    def test_transport_counts_are_not_authentication_results(self):
        header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        udp = struct.pack("!4H", 123, 123, 56, 0) + bytes(48)
        ip = bytes([0x45, 0, 0, 76]) + bytes(5) + bytes([17]) + bytes(2) + bytes([10, 0, 2, 15, 172, 30, 77, 11])
        packet = bytes(12) + b"\x08\x00" + ip + udp
        capture = header + struct.pack("<4I", 1, 50, len(packet), len(packet)) + packet
        flow, = transport.flows(capture)
        self.assertEqual((flow["protocol"], flow["packets_ab"], flow["packets_ba"], flow["bytes_ab"]), ("udp", 1, 0, 48))
        self.assertEqual(list(transport.flows(header)), [])
        for invalid in (b"", capture[:-1], header + b"x"):
            with self.subTest(invalid=len(invalid)), self.assertRaises(ValueError):
                transport.flows(invalid)

    def test_resolver_and_nts_counters_are_retained(self):
        rows = list(report.observations("DUAL_NTS_BEGIN phase=wifi\n"
            "nts_ke_probes_bad=0, nts_client_recv_good=60, nts_client_recv_bad=0\n"
            "DUAL_RESOLVE name=example.org elapsed_ms=320 status=0\n"))
        self.assertEqual(rows[1]["phase"], "wifi")
        self.assertIn("nts_client_recv_good=60", rows[1]["raw"])
        self.assertEqual((rows[2]["value"], rows[2]["unit"]), ("320", "ms"))
        row, = report.observations("DUAL_NTS_SNAPSHOT phase=wifi-hold query_status=1\n")
        self.assertEqual(row["status"], "failed")
        wifi, wired = report.observations("WIRED_USB_REMOVED=PASS\nDUAL_RESOLVE status=0\n"
                                         "WIRED_USB_RETURNED=PASS\nDUAL_RESOLVE status=0\n")
        self.assertEqual((wifi["phase"], wired["phase"]), ("wifi", "wired"))

    def test_nested_nts_runs_keep_unique_run_names_and_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nts-failed"
            (path / "qemu").mkdir(parents=True)
            (path / "qemu/result.json").write_text(json.dumps(dict(status=1, seconds=620)))
            row, = report.load_run(path)
        self.assertEqual((row["run"], row["run_status"], row["status"]), ("nts-failed", 1, "failed"))

    def test_ipv6_tcp_extensions_and_bidirectional_counts(self):
        header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        addresses = [transport.ipaddress.ip_address(address).packed for address in ("2001:db8::1", "2001:db8::2")]
        def packet(reverse=False, extension_length=0):
            a, b = addresses[::-1] if reverse else addresses
            ports = (853, 40000) if reverse else (40000, 853)
            tcp = struct.pack("!HHIIBBHHH", *ports, 0, 0, 0x50, 0x12 if reverse else 2, 65535, 0, 0)
            ip = bytes([0x60, 0, 0, 0, 0, 28, 0, 64]) + a + b
            frame = bytes(12) + b"\x86\xdd" + ip + bytes([6, extension_length]) + bytes(6) + tcp
            return struct.pack("<4I", 1, 0, len(frame), len(frame)) + frame
        flow, = transport.flows(header + packet() + packet(True))
        self.assertEqual((flow["syn"], flow["packets_ab"], flow["packets_ba"], flow["rst"]), (2, 1, 1, 0))
        with self.assertRaises(ValueError):
            transport.flows(header + packet(extension_length=255))


class RestoreTests(unittest.TestCase):
    def test_completed_saved_seed(self):
        self.assertIsNone(restore.require_saved_run(dict(status=0, reusable_account=True, auth="sae"), "sae"))

    def test_empty_failed_or_wrong_seed_is_rejected(self):
        for previous in ({}, dict(status=1, reusable_account=True, auth="sae"),
                         dict(status=0, reusable_account=False, auth="sae"),
                         dict(status=0, reusable_account=True, auth="wpa2")):
            with self.subTest(previous=previous), self.assertRaises(ValueError):
                restore.require_saved_run(previous, "sae")


class ProductTests(unittest.TestCase):
    def test_persist_report_keeps_operations_counters_and_failed_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "persist"
            (root / "sae-save").mkdir(parents=True)
            (root / "metadata.json").write_text(json.dumps(dict(runs=[
                dict(mode="sae", phase="save", status=1, seconds=12)])))
            (root / "sae-save/guest.log").write_text(
                "PERSIST_SAVE_WINDOW_BEGIN\n/sys/class/block/mmcblk0/stat 10\n"
                "/sys/class/block/mmcblk0/stat 20\nPERSIST_SAVE_WINDOW_END\n"
                "PERSIST_OPERATION_WRITES=status:0\n")
            rows = report.load_run(root)
        self.assertEqual((rows[0]["run_status"], rows[0]["status"]), (1, "failed"))
        counters = [row for row in rows if row["kind"] == "block-counter"]
        self.assertEqual([row["value"] for row in counters], ["10", "20"])
        self.assertTrue(all(row["phase"] == "save" for row in counters))
        self.assertEqual((rows[-1]["phase"], rows[-1]["value"], rows[-1]["unit"]),
                         ("status", "0", "sectors"))

    def test_incomplete_persist_report_is_not_a_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "metadata.json").write_text(json.dumps(dict(runs=[])))
            row, = report.load_run(root)
        self.assertEqual((row["run_status"], row["status"]), ("incomplete", "failed"))

    def test_empty_persist_observations_are_empty(self):
        self.assertEqual(list(report.observations("")), [])

    def test_monitor_keeps_firewall_gate(self):
        original = (dual.ROOT / "package/msd-network/monitor.c").read_text()
        self.assertIn("result ? CHECK_DENIED : CHECK_ALLOWED", original)
        self.assertIn("check() || wired_refresh()", original)
        self.assertIn("events_check(events)", original)
        self.assertIn('children[0] = launch("wifi", &links[0]);', original)
        self.assertNotIn("WIRED_STOP", original)
        self.assertNotIn("guard_flush(true)", original)

    def test_manager_keeps_generation_deadline_and_gate_without_wired_priority(self):
        original = (dual.ROOT / "package/msd-network/wifi.c").read_text()
        self.assertNotIn("WIRED_PRIORITY", original)
        self.assertNotIn("sync_policy", original)
        self.assertIn("manager->resume_pending = true;", original)
        self.assertIn("manager->resume_deadline = manager->started + 300 * WIFI_SECOND;", original)
        self.assertIn("manager->status.attempt >= 3", original)
        self.assertIn("reply.generation != request.generation", original)
        self.assertIn("firewall_check(manager, operation)", original)

    def test_product_rootfs_is_copied_to_both_slots(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "images").mkdir()
            (root / "images/rootfs.squashfs").write_bytes(b"product-rootfs")
            disk = root / "disk.img"
            disk.write_bytes(bytes(4096))
            with patch.object(dual.qemu, "module") as module:
                module.return_value.partitions.return_value = {
                    5: dict(start=1, size=1), 6: dict(start=3, size=1)}
                dual.install_product_rootfs(root, disk)
            data = disk.read_bytes()
            for offset in (512, 1536):
                self.assertEqual(data[offset:offset + 14], b"product-rootfs")

    def test_product_rootfs_rejects_oversize_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "images").mkdir()
            (root / "images/rootfs.squashfs").write_bytes(bytes(513))
            disk = root / "disk.img"
            disk.write_bytes(b"unchanged")
            with patch.object(dual.qemu, "module") as module:
                module.return_value.partitions.return_value = {
                    5: dict(start=1, size=2), 6: dict(start=3, size=1)}
                with self.assertRaises(ValueError):
                    dual.install_product_rootfs(root, disk)
            self.assertEqual(disk.read_bytes(), b"unchanged")

    def test_product_rootfs_rejects_missing_or_empty_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "images").mkdir()
            disk = root / "disk.img"
            disk.write_bytes(b"unchanged")
            with self.assertRaises(FileNotFoundError):
                dual.install_product_rootfs(root, disk)
            (root / "images/rootfs.squashfs").touch()
            with self.assertRaises(ValueError):
                dual.install_product_rootfs(root, disk)
            self.assertEqual(disk.read_bytes(), b"unchanged")

    def test_empty_source_fails_closed(self):
        with self.assertRaises(ValueError):
            dual.candidate("", "monitor.c")
        with self.assertRaises(ValueError):
            dual.candidate("", "wifi.c")

    def test_source_drift_rejected(self):
        with self.assertRaises(ValueError):
            dual.replace_once("match match", "match", "replacement")
        with self.assertRaises(ValueError):
            dual.candidate("", "unexpected.c")


class ReportTests(unittest.TestCase):
    def test_ra_capture_and_truncation(self):
        header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        ipv6 = bytes([0x60, 0, 0, 0, 0, 16, 58, 255]) + bytes(32)
        ra = bytes([134, 0, 0, 0, 64, 8, 1, 44]) + bytes(8)
        packet = bytes(12) + b"\x86\xdd" + ipv6 + ra
        capture = header + struct.pack("<4I", 1, 123, len(packet), len(packet)) + packet
        rows = list(report.router_advertisements(capture))
        self.assertEqual(rows[0]["value"], 300)
        self.assertIn("preference=high", rows[0]["raw"])
        self.assertEqual(list(report.router_advertisements(header)), [])
        with self.assertRaises(ValueError):
            list(report.router_advertisements(b""))
        with self.assertRaises(ValueError):
            list(report.router_advertisements(capture[:-1]))

    def test_normal_observations_preserve_sources_and_time(self):
        text = ("DUAL_SNAPSHOT phase=up uptime=20.0\n"
                "inet6 2001:db8::5/64 scope global\n"
                "default via fe80::2 dev usb0 metric 100\n"
                "DUAL_TCP family=6 source=2001:db8::5 path=wired peer=::1\n"
                "DUAL_SWITCH phase=link-off path=wifi elapsed_ms=590 status=pass\n")
        rows = list(report.observations(text))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1]["phase"], "up")
        self.assertIn("source=2001:db8::5", rows[3]["raw"])
        self.assertEqual((rows[4]["value"], rows[4]["unit"]), ("590", "ms"))

    def test_empty_and_incomplete_run_are_not_passes(self):
        self.assertEqual(list(report.observations("")), [])
        with tempfile.TemporaryDirectory() as directory:
            rows = report.load_run(Path(directory))
        self.assertEqual(rows[0]["run_status"], "incomplete")
        self.assertEqual(rows[0]["status"], "failed")

    def test_late_failure_is_retained_after_success_markers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "result.json").write_text(json.dumps(dict(status=1, seconds=100)))
            (path / "guest.log").write_text("DUAL_SWITCH elapsed_ms=500 status=pass\n")
            rows = report.load_run(path)
        self.assertEqual(rows[0]["status"], "failed")
        self.assertEqual(rows[1]["status"], "pass")
        self.assertEqual(rows[1]["run_status"], 1)

    def test_invalid_result_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "result.json").write_text("{broken")
            with self.assertRaises(json.JSONDecodeError):
                report.load_run(path)


if __name__ == "__main__":
    unittest.main()
