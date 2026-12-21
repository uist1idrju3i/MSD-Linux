#!/usr/bin/env python3
"""Regression controls for RAUC option and size measurements."""

import ast
import configparser
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "board/cardputerzero/tools/bench/rauc-buildroot.py"
SPEC = importlib.util.spec_from_file_location("rauc_buildroot", SCRIPT)
MEASURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MEASURE)
PROBE_SPEC = importlib.util.spec_from_file_location("rauc_probe", SCRIPT.with_name("rauc-buildroot-qemu.py"))
PROBE = importlib.util.module_from_spec(PROBE_SPEC)
PROBE_SPEC.loader.exec_module(PROBE)


class Measurements(unittest.TestCase):
    def test_fetch_unavailable_requires_bilingual_error_and_no_request(self):
        fixture_spec = importlib.util.spec_from_file_location(
            "fetch_qemu", Path(__file__).with_name("fetch-user-qemu.py"))
        fixture = importlib.util.module_from_spec(fixture_spec)
        fixture_spec.loader.exec_module(fixture)
        marker = b"MSD_FETCH_SANDBOX_UNAVAILABLE\r\n"
        error = fixture.SANDBOX_ERROR.encode() + b"\r\n"
        fixture.require_sandbox_unavailable(error + marker, False)
        for text, requested in ((marker, False), (error, False), (error + marker, True)):
            with self.subTest(text=text, requested=requested):
                with self.assertRaisesRegex(ValueError, "did not fail closed"):
                    fixture.require_sandbox_unavailable(text, requested)

    def test_fetch_fixture_contexts_require_tls13(self):
        for name in ("fetch-user.py", "fetch-user-qemu.py"):
            with self.subTest(name=name):
                tree = ast.parse(Path(__file__).with_name(name).read_text())
                setup = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)
                         and any(isinstance(target, ast.Name) and target.id == "context"
                                 or isinstance(target, ast.Attribute)
                                 and isinstance(target.value, ast.Name)
                                 and target.value.id == "context"
                                 and target.attr == "minimum_version" for target in node.targets)]
                self.assertEqual(len(setup), 2)
                namespace = {"ssl": ssl}
                exec(compile(ast.Module(body=setup, type_ignores=[]), name, "exec"), namespace)
                self.assertEqual(namespace["context"].protocol, ssl.PROTOCOL_TLS_SERVER)
                self.assertEqual(namespace["context"].minimum_version, ssl.TLSVersion.TLSv1_3)

    def test_default_input_uses_development_output(self):
        for selected in ("", "/chosen/development output"):
            expected = Path(selected) if selected else ROOT / "output-r02-dev"
            with self.subTest(selected=selected), tempfile.TemporaryDirectory() as temporary, \
                    patch.dict(os.environ, {"OUTPUT_DIR": selected}, clear=True), \
                    patch.object(sys, "argv", ["probe", "--output-dir", temporary + "/probe"]), \
                    patch.object(PROBE.importlib.util, "module_from_spec") as module, \
                    patch.object(PROBE.importlib.util, "spec_from_file_location"), \
                    patch.object(PROBE.shutil, "copyfile", side_effect=RuntimeError("stop before boot")):
                with self.assertRaisesRegex(RuntimeError, "stop before boot"):
                    PROBE.main()
                module.return_value.serial_helpers.return_value.require_development_image.assert_called_once_with(
                    expected / "images/sdcard.img")
                self.assertEqual(Path(PROBE.probe_environment(Path("disk.img"))["OUTPUT_DIR"]), expected)

    def test_product_image_is_rejected_before_copy_or_boot(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "probe"
            def reject(_image):
                raise ValueError("development image required")

            serial = SimpleNamespace(require_development_image=reject)
            with patch.object(sys, "argv", ["probe", "--image", "product.img", "--output-dir", str(destination)]), \
                    patch.object(PROBE.importlib.util, "module_from_spec") as module, \
                    patch.object(PROBE.importlib.util, "spec_from_file_location"), \
                    patch.object(PROBE.shutil, "copyfile") as copy:
                module.return_value.serial_helpers.return_value = serial
                with self.assertRaises(SystemExit):
                    PROBE.main()
                copy.assert_not_called()
            self.assertFalse(destination.exists())

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_guest_disk_digest_empty_multichunk_and_missing(self):
        path = self.root / "disk.img"
        for value in (b"", b"a" * (1024 * 1024 + 13)):
            path.write_bytes(value)
            self.assertEqual(PROBE.digest(path), hashlib.sha256(value).hexdigest())
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            PROBE.digest(path)

    def test_probe_environment_overrides_inherited_storage_and_boot_arguments(self):
        disk = self.root / "measurement.img"
        inherited = {"QEMU_DRIVE_FILE": "/other/bootable.img", "QEMU_DRIVE_FORMAT": "qcow2",
                     "QEMU_COPY_IMAGE": "1", "QEMU_EXTRA_ARGS": "-drive file=/other/data.img",
                     "QEMU_EXTRA_APPEND": "root=/dev/other", "ROOT_DEVICE": "/dev/other",
                     "ROOT_FSTYPE": "ext4", "PATH": "/test/bin"}
        for values in ({}, inherited):
            with self.subTest(values=values), patch.dict(os.environ, values, clear=True):
                environment = PROBE.probe_environment(disk)
                self.assertEqual(environment["QEMU_DRIVE_FILE"], str(disk))
                self.assertEqual(environment["QEMU_DRIVE_FORMAT"], "raw")
                self.assertEqual(environment["QEMU_COPY_IMAGE"], "0")
                self.assertEqual(environment["QEMU_EXTRA_ARGS"], "")
                self.assertEqual(environment["QEMU_EXTRA_APPEND"], "")
                self.assertEqual(environment["ROOT_DEVICE"], "/dev/mmcblk0p5")
                self.assertEqual(environment["ROOT_FSTYPE"], "squashfs")
                self.assertEqual(environment["OUTPUT_DIR"], str(ROOT / "output-r02-dev"))
                self.assertEqual(dict(os.environ), values)

    def options(self):
        paths = {}
        for scope, host in (("rauc", False), ("host-rauc", True)):
            path = self.root / f"build/{scope}-test/buildroot-build/meson-info/intro-buildoptions.json"
            path.parent.mkdir(parents=True)
            rows = [{"name": name, "value": value, "section": "user", "machine": "any"}
                    for name, value in MEASURE.adopted_options(host).items()]
            rows.extend([{"name": "c_args", "value": ["-Os"], "machine": "host"},
                         {"name": "c_args", "value": [], "machine": "build"}])
            path.write_text(json.dumps(rows))
            paths[scope] = path
        return paths

    def images(self):
        (self.root / "images").mkdir()
        (self.root / "images/buildroot-show-info.json").write_text('{"busybox": {"version": "test"}}')
        for name in MEASURE.IMAGES:
            (self.root / "images" / name).write_bytes(b"image fixture")
        (self.root / "target").mkdir()
        (self.root / "target/program").write_bytes(b"program")
        (self.root / "target/alias").symlink_to("program")
        release = self.root / "build/linux-custom/include/config/kernel.release"
        release.parent.mkdir(parents=True)
        release.write_text("test-kernel\n")

    def test_adoption_values(self):
        target, host = MEASURE.adopted_options(), MEASURE.adopted_options(True)
        self.assertEqual(len(target), 18)
        self.assertEqual(set(target), set(host))
        self.assertEqual({key: target[key] for key in ("service", "create", "network", "streaming",
                                                       "json", "gpt", "pkcs11_engine", "streaming_user")},
                         {"service": False, "create": False, "network": True, "streaming": True,
                          "json": "enabled", "gpt": "disabled", "pkcs11_engine": False,
                          "streaming_user": "msd-fetch"})
        self.assertEqual(host["streaming_user"], "nobody")
        self.assertTrue(host["create"])
        for key in ("service", "network", "streaming", "pkcs11_engine", "tests"):
            self.assertIs(host[key], False)

    def test_matching_options_ignore_build_machine(self):
        self.options()
        result = MEASURE.check_options(self.root)
        self.assertEqual(len(result["target"]["adopted"]), 18)
        self.assertEqual(result["target"]["all"]["c_args"], ["-Os"])

    def test_wrong_option_values_and_types(self):
        paths = self.options()
        for scope, name, value in (("rauc", "create", True), ("rauc", "service", True),
                                   ("rauc", "network", False), ("rauc", "streaming", False),
                                   ("rauc", "json", "disabled"), ("rauc", "gpt", "auto"),
                                   ("rauc", "streaming_user", "root"), ("rauc", "tests", "false"),
                                   ("host-rauc", "create", False), ("host-rauc", "pkcs11_engine", True)):
            with self.subTest(scope=scope, name=name, value=value):
                path = paths[scope]
                original = path.read_text()
                rows = json.loads(original)
                next(row for row in rows if row["name"] == name)["value"] = value
                path.write_text(json.dumps(rows))
                with self.assertRaises(ValueError):
                    MEASURE.check_options(self.root)
                path.write_text(original)

    def test_unadopted_project_option_is_rejected(self):
        paths = self.options()
        path = paths["rauc"]
        rows = json.loads(path.read_text())
        rows.append({"name": "unreviewed-option", "value": True, "section": "user", "machine": "any"})
        path.write_text(json.dumps(rows))
        with self.assertRaisesRegex(ValueError, "project options differ"):
            MEASURE.check_options(self.root)

    def test_missing_empty_malformed_and_duplicate_options(self):
        paths = self.options()
        path = paths["rauc"]
        original = path.read_text()
        for value in ("[]", "{}", "[", "[null]", "[{}]",
                      json.dumps(json.loads(original) + json.loads(original)[:1])):
            with self.subTest(value=value[:30]):
                path.write_text(value)
                with self.assertRaises(ValueError):
                    MEASURE.check_options(self.root)
        path.unlink()
        with self.assertRaises(ValueError):
            MEASURE.check_options(self.root)

    def test_snapshot_counts_files_without_symlink_alias(self):
        self.images()
        result = MEASURE.snapshot(self.root)
        self.assertEqual(result["target_regular_bytes"], 7)
        self.assertEqual(result["target_regular_files"], 1)
        self.assertEqual(result["kernel_release"], "test-kernel")
        self.assertEqual(result["images"]["Image"]["bytes"], 13)
        self.assertEqual(len(result["images"]["Image"]["sha256"]), 64)

    def test_snapshot_empty_inventory_and_image(self):
        self.images()
        info = self.root / "images/buildroot-show-info.json"
        for value in ("{}", "[]", "null"):
            with self.subTest(value=value):
                info.write_text(value)
                with self.assertRaises(ValueError):
                    MEASURE.snapshot(self.root)
        info.write_text('{"busybox": {}}')
        (self.root / "images/Image").write_bytes(b"")
        with self.assertRaises(ValueError):
            MEASURE.snapshot(self.root)

    def test_snapshot_missing_inputs(self):
        with self.assertRaises(OSError):
            MEASURE.snapshot(self.root)

    def test_cli_never_overwrites_results(self):
        output = self.root / "receipt.json"
        output.write_text("keep this evidence")
        result = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--build-dir", str(self.root),
                                 "--output", str(output)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("output already exists", result.stderr)
        self.assertEqual(output.read_text(), "keep this evidence")


class ProbeSockets(unittest.TestCase):
    def test_short_sockets_with_normal_long_and_failed_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "input.img"
            image.write_bytes(b"fixture")
            for label, status in (("short", 0), ("long" * 40, 0), ("failed" * 25, 1)):
                with self.subTest(label=label):
                    output = root / label
                    sockets = []

                    def supervise(log, qmp, command, timeout, grace, environment, inspector):
                        self.assertEqual(log, output / "serial.log")
                        self.assertEqual(inspector.disk, output / "disk.img")
                        self.assertEqual(environment["QEMU_DRIVE_FILE"], str(inspector.disk))
                        self.assertEqual(command[-1], str(inspector.disk))
                        for path in (qmp, qmp.with_name("serial.sock")):
                            with socket.socket(socket.AF_UNIX) as connection:
                                connection.bind(str(path))
                            sockets.append(path)
                        log.write_text("fixture serial")
                        return status, 1

                    serial = SimpleNamespace(require_development_image=lambda _: None)
                    boot = SimpleNamespace(supervise=supervise, check_boot_log=lambda *_: True,
                                           serial_helpers=lambda: serial)
                    spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _: None))
                    with patch.object(PROBE.importlib.util, "spec_from_file_location", return_value=spec), \
                         patch.object(PROBE.importlib.util, "module_from_spec", return_value=boot), \
                         patch.object(sys, "argv", ["probe", "--image", str(image),
                                                    "--output-dir", str(output)]):
                        self.assertEqual(PROBE.main(), status)
                    self.assertEqual(len(sockets), 2)
                    self.assertTrue(all(not p.parent.exists() for p in sockets))
                    self.assertEqual((output / "serial.log").read_text(), "fixture serial")
                    self.assertEqual(json.loads((output / "result.json").read_text())["exit_code"], status)
                    self.assertEqual(image.read_bytes(), b"fixture")


class WriteMeter(unittest.TestCase):
    def test_guest_stat_counter(self):
        self.assertEqual(PROBE.guest_counter("MSD_SD_SECTORS=12\r\n")["wr_bytes"], 6144)
        for text in ("", "MSD_SD_SECTORS=-1\n", "MSD_SD_SECTORS=x\n",
                     "MSD_SD_SECTORS=1\nMSD_SD_SECTORS=2\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                PROBE.guest_counter(text)

    def test_direct_control_selects_working_node_or_existing_guest_meter(self):
        def snapshot(count):
            return {"nodes": [{"node-name": "backing", "image": {"filename": "/disk.img"}}],
                    "node_stats": [{"node-name": "backing", "stats": {"wr_bytes": count}}]}

        for working in (True, False):
            with self.subTest(qmp_working=working):
                probe = PROBE.GuestProbe(1, Path("/disk.img"))
                counts = iter((0, 10) if working else (0, 10, 10, 20, 20, 20, 20, 20))
                probe.command = lambda _session, command, expected=0: (
                    f"MSD_SD_SECTORS={next(counts)}\n" if command.startswith("awk '{print") else "")
                snapshots = [snapshot(value) for value in (
                    (0, 10, 10, 20, 20, 20, 20, 20) if working else (0, 0))]
                with patch.object(PROBE, "qmp_snapshot", side_effect=snapshots), \
                     patch.object(PROBE.time, "sleep"):
                    probe.measure_writes(None, Path("/qmp.sock"))
                expected = "qmp:backing" if working else "guest:mmcblk0/stat:field7*512"
                self.assertEqual(probe.receipt["meter_diagnostic"]["selected_meter"], expected)
                self.assertGreater(probe.receipt["writes"]["control"]["write_bytes"], 0)
                self.assertEqual([row["write_bytes"] for row in probe.receipt["writes"]["idle"]], [0, 0])

    def test_direct_write_not_reaching_sd_cannot_select_idle_meter(self):
        probe = PROBE.GuestProbe(1, Path("/disk.img"))
        probe.command = lambda _session, command, expected=0: "MSD_SD_SECTORS=0\n"
        snapshot = {"nodes": [{"node-name": "disk", "image": {"filename": "/disk.img"}}],
                    "node_stats": [{"node-name": "disk", "stats": {"wr_bytes": 0}}]}
        with patch.object(PROBE, "qmp_snapshot", return_value=snapshot), \
             patch.object(PROBE, "idle_windows") as meter:
            with self.assertRaisesRegex(ValueError, "did not reach"):
                probe.measure_writes(None, Path("/qmp.sock"))
            meter.assert_not_called()

    def test_nodes_are_matched_by_image_not_device_name(self):
        snapshot = {"nodes": [{"node-name": "file-node", "image": {"filename": "/disk.img"}},
                              {"node-name": "other", "image": {"filename": "/other.img"}}],
                    "node_stats": [{"node-name": "other", "stats": {"wr_bytes": 999}},
                                   {"parent": {"node-name": "file-node", "stats": {"wr_bytes": 12}}}]}
        self.assertEqual(PROBE.sd_node_counters(snapshot, "/disk.img"),
                         {"file-node": {"device": "file-node", "wr_bytes": 12}})
        for bad in ({"nodes": [], "node_stats": []},
                    {"nodes": snapshot["nodes"], "node_stats": []},
                    {"nodes": snapshot["nodes"], "node_stats": [
                        {"node-name": "file-node", "stats": {"wr_bytes": -1}}]}):
            with self.subTest(snapshot=bad), self.assertRaises(ValueError):
                PROBE.sd_node_counters(bad, "/disk.img")

    @staticmethod
    def counter(count, device="sd0"):
        return {"device": device, "wr_bytes": count}

    def test_valid_counter(self):
        self.assertEqual(PROBE.sd_counter([{"device": "sd0", "stats": {"wr_bytes": 123}}]),
                         self.counter(123))

    def test_empty_missing_invalid_and_ambiguous_counters(self):
        valid = {"device": "sd0", "stats": {"wr_bytes": 0}}
        for reply in (None, [], {}, [valid, valid], [{}], [None], [{"stats": None}],
                      [{"device": "sd0", "stats": {"wr_bytes": -1}}],
                      [{"device": "sd0", "stats": {"wr_bytes": True}}],
                      [{"device": "sd0", "stats": {"wr_bytes": "0"}}]):
            with self.subTest(reply=reply):
                with self.assertRaises(ValueError):
                    PROBE.sd_counter(reply)

    def test_counter_reset_and_backend_change(self):
        for after in (self.counter(1), self.counter(3, "other")):
            with self.subTest(after=after):
                with self.assertRaises(ValueError):
                    PROBE.write_delta(self.counter(2), after)

    def test_positive_control_and_idle_aa(self):
        counts = iter(map(self.counter, (0, 10, 10, 10, 10, 10)))
        operations = []
        result = PROBE.idle_windows(lambda: next(counts), lambda: operations.append("control"),
                                    lambda seconds: operations.append(seconds), 60)
        self.assertEqual(operations, ["control", 60, 60])
        self.assertEqual(result["control"]["write_bytes"], 10)
        self.assertEqual([row["write_bytes"] for row in result["idle"]], [0, 0])

    def test_meter_that_never_counts_writes_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "explicit control write"):
            PROBE.idle_windows(lambda: self.counter(0), lambda: None, lambda _: None, 60)

    def test_idle_writes_in_either_window_are_rejected(self):
        for values in ((0, 10, 10, 11), (0, 10, 10, 10, 10, 11)):
            with self.subTest(values=values):
                counts = iter(map(self.counter, values))
                with self.assertRaisesRegex(ValueError, "idle SD write"):
                    PROBE.idle_windows(lambda: next(counts), lambda: None, lambda _: None, 60)

    def test_failed_observation_is_preserved(self):
        counts = iter(map(self.counter, (0, 10, 10, 11)))
        receipt = {}
        with self.assertRaises(ValueError):
            PROBE.idle_windows(lambda: next(counts), lambda: None, lambda _: None, 60, receipt)
        self.assertEqual(receipt["control"]["write_bytes"], 10)
        self.assertEqual(receipt["idle"][0]["write_bytes"], 1)

    def test_guest_wrong_or_missing_status_fails_without_waiting_for_expected_code(self):
        class Session:
            text = b""

            def send(self, _):
                pass

            def receive(self, marker, timeout):
                self.text += b"MSD_RAUC_0_STATUS=1\r\n" + marker

        probe = PROBE.GuestProbe(60, Path("/disk.img"))
        with self.assertRaisesRegex(ValueError, "expected status"):
            probe.command(Session(), "false")
        self.assertEqual(len(probe.receipt["commands"]), 1)


class ConfigurationProbe(unittest.TestCase):
    def test_info_requires_config_load_and_expected_missing_bundle(self):
        config = "Using system config file /usr/lib/rauc/system.conf\n"
        missing = "No such file: /run/msd-rauc-missing.raucb\n"
        for text, valid in ((config + missing, True), ("", False), (config, False), (missing, False),
                            (config + "No such file: /run/other.raucb\n", False)):
            with self.subTest(text=text):
                probe = PROBE.GuestProbe(1, Path("/disk.img"))
                probe.command = lambda _session, command, expected=0: (
                    "rauc 1.15.2\n" if command == "rauc --version" else text)
                with patch.object(PROBE.GuestProbe, "measure_writes") as meter:
                    if valid:
                        probe.inspect(None, None)
                        self.assertEqual(probe.receipt["status"], "passed")
                        meter.assert_called_once()
                    else:
                        with self.assertRaises(ValueError):
                            probe.inspect(None, None)
                        meter.assert_not_called()


class ProductConfiguration(unittest.TestCase):
    def test_streaming_account_is_dedicated_locked_and_immutable(self):
        users = [line.split() for line in (ROOT / "board/cardputerzero/users.txt").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        account, = [row for row in users if row[0] == "msd-fetch"]
        self.assertEqual(account[:9], ["msd-fetch", "201", "msd-fetch", "201", "*",
                                      "-", "/bin/false", "-", "RAUC"])
        self.assertEqual(sum(row[1] == "201" or row[3] == "201" for row in users), 1)
        recipe = (ROOT / "package/rauc/rauc.mk").read_text()
        self.assertIn("-Dstreaming_user=msd-fetch", recipe)
        policy = (ROOT / "board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay").read_text()
        self.assertRegex(policy, r"for policy in passwd group gshadow ")

    def test_read_only_configuration_contract(self):
        overlay = ROOT / "board/cardputerzero/rootfs-overlay"
        config = configparser.ConfigParser()
        config.read(overlay / "usr/lib/rauc/system.conf")
        self.assertEqual(set(config.sections()), {"system", "keyring", "handlers",
                         "streaming", "slot.rootfs.0", "slot.rootfs.1", "slot.boot.0", "slot.boot.1"})
        self.assertEqual(dict(config["streaming"]), {
            "tls-ca": "/etc/ssl/certs/ca-certificates.crt"})
        defconfig = (ROOT / "configs/msd_cardputerzero_defconfig").read_text()
        self.assertIn("BR2_PACKAGE_CA_CERTIFICATES=y\n", defconfig)
        self.assertEqual(dict(config["system"]), {
            "compatible": "msd_cardputerzero", "bootloader": "custom", "bundle-formats": "verity",
            "data-directory": "/data/rauc", "activate-installed": "false", "mountprefix": "/run/rauc"})
        self.assertEqual(dict(config["keyring"]), {
            "path": "/usr/lib/rauc/ca.pem", "use-bundle-signing-time": "true", "check-purpose": "codesign"})
        self.assertEqual(config["handlers"]["bootloader-custom-backend"],
                         "/usr/libexec/msd/rauc-bootloader")
        for index, rootfs, boot, name in ((0, 5, 2, "A"), (1, 6, 3, "B")):
            self.assertEqual(dict(config[f"slot.rootfs.{index}"]), {
                "device": f"/dev/mmcblk0p{rootfs}", "type": "raw", "bootname": name})
            self.assertEqual(dict(config[f"slot.boot.{index}"]), {
                "device": f"/dev/mmcblk0p{boot}", "type": "raw", "parent": f"rootfs.{index}"})

    def test_rauc_only_writer_and_boot_helpers_are_installed(self):
        overlay = ROOT / "board/cardputerzero/rootfs-overlay"
        backend = overlay / "usr/libexec/msd/rauc-bootloader"
        self.assertTrue(backend.is_file())
        self.assertTrue(backend.stat().st_mode & 0o111)
        for name in ("rauc-version", "msd-boot-info"):
            helper = backend.with_name(name)
            self.assertTrue(helper.is_file())
            self.assertTrue(helper.stat().st_mode & 0o111)
        for path in ("usr/lib/rauc/ca.pem", "etc/rauc/system.conf"):
            self.assertFalse((overlay / path).exists(), path)
        self.assertFalse((overlay / "usr/sbin/msd-update").exists())
        self.assertFalse((ROOT / "board/cardputerzero/keys/release-1-public.pem").exists())
        entry = overlay / "usr/sbin/msd-rauc-update"
        self.assertTrue(entry.is_file())
        self.assertTrue(entry.stat().st_mode & 0o111)
        self.assertIn(b"msd-boot-info", (overlay / "etc/init.d/S98msd-ready").read_bytes())
        for path in (overlay / "etc/init.d").iterdir():
            if path.is_file():
                if path.name == "S99msd-health":
                    self.assertIn(b"rauc --conf=/usr/lib/rauc/system.conf status mark-good booted", path.read_bytes())
                elif path.name == "S03msd-etc-overlay":
                    self.assertNotRegex(path.read_bytes(), rb"(?m)^\s*(?:/usr/bin/)?rauc\s")
                    self.assertIn(b"ssl rauc", path.read_bytes())
                elif path.name != "S98msd-ready":
                    self.assertNotIn(b"rauc", path.read_bytes().lower(), str(path))


class GuestInspector(unittest.TestCase):
    def exercise(self, fresh=True, inspector=None, ready=True, auth=None):
        spec = importlib.util.spec_from_file_location(
            "rauc_boot_inspector", ROOT / "board/cardputerzero/qemu/boot-test.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        events = []
        process = SimpleNamespace(pid=123, returncode=None)
        process.poll = lambda: process.returncode
        session = SimpleNamespace(
            text=b"MSD/Linux ready" if ready else b"", auth=(3 if fresh else 1) if auth is None else auth,
            receive=lambda *_: events.append("login"), drain=lambda: None, close=lambda: None,
            capture=SimpleNamespace(failed=False, render=lambda: b""))
        session.save = lambda path: path.write_bytes(session.text)
        serial = SimpleNamespace(Session=lambda *_: session)
        def quit_vm(*_):
            events.append("quit")
            process.returncode = 0
        shared = SimpleNamespace(
            qmp_quit=quit_vm, reap=lambda *_: process.returncode,
            signal_group=lambda _, number: setattr(process, "returncode", -number))
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "serial.log"
            sock = Path(temporary) / "qmp.sock"
            with patch.object(module, "helpers", return_value=shared), \
                    patch.object(module, "serial_helpers", return_value=serial), \
                    patch.object(module.subprocess, "Popen", return_value=process), \
                    patch.object(module.signal, "signal"), \
                    patch.object(module, "login"), \
                    patch.object(module, "inspect_data", side_effect=lambda *_: events.append("data")):
                code, _ = module.supervise(log, sock, ["fake-qemu"], 1, 0.1, {},
                                           credentials=object(), fresh=fresh, inspector=inspector, login_mode="root-dev")
            record = json.loads(log.with_suffix(".process.json").read_text())
            return code, events, record

    def test_default_preserves_fresh_and_restart_paths(self):
        for fresh, expected in ((True, ["login", "quit"]), (False, ["login", "data", "quit"])):
            with self.subTest(fresh=fresh):
                code, events, record = self.exercise(fresh=fresh)
                self.assertEqual(code, 0)
                self.assertEqual(events, expected)
                self.assertTrue(record["qmp_quit"])
                self.assertEqual(record["fallback"], [])

    def test_inspector_runs_after_authenticated_data_inspection(self):
        calls = []
        code, events, record = self.exercise(inspector=lambda session, sock: calls.append((session, sock)))
        self.assertEqual(code, 0)
        self.assertEqual(events, ["login", "data", "quit"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0].auth, 3)
        self.assertEqual(calls[0][1].name, "qmp.sock")
        self.assertTrue(record["reaped"])

    def test_inspector_error_fails_and_reaps_without_acknowledged_quit(self):
        def reject(*_):
            raise ValueError("probe rejected guest")
        code, events, record = self.exercise(inspector=reject)
        self.assertEqual(code, 1)
        self.assertEqual(events, ["login", "data"])
        self.assertEqual(record["error"], "ValueError")
        self.assertFalse(record["qmp_quit"])
        self.assertTrue(record["reaped"])
        self.assertEqual(record["fallback"], ["SIGTERM"])

    def test_missing_readiness_or_auth_does_not_run_inspector(self):
        for options in ({"ready": False}, {"auth": 0}):
            with self.subTest(options=options):
                calls = []
                code, events, record = self.exercise(inspector=lambda *_: calls.append(True), **options)
                self.assertEqual(code, 1)
                self.assertEqual(calls, [])
                self.assertEqual(events, ["login"])
                self.assertTrue(record["reaped"])


if __name__ == "__main__":
    unittest.main()
