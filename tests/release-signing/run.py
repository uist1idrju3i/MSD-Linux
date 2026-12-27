"""Exercise release signing with throwaway keys and adversarial archives."""

import csv
import base64
import gzip
import hashlib
import importlib.util
import io
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "board/cardputerzero"
_firmware_spec = importlib.util.spec_from_file_location("sdio_firmware", BOARD / "tools/prune-sdio-firmware.py")
FIRMWARE = importlib.util.module_from_spec(_firmware_spec)
_firmware_spec.loader.exec_module(FIRMWARE)
CNF = ("openssl_conf = openssl_init\nconfig_diagnostics = 1\n"
       "[openssl_init]\nproviders = provider_sect\n"
       "[provider_sect]\ndefault = default_sect\n"
       "[default_sect]\n# activate = 1\n[ca]\n[req]\n")


def command(*args, env=None, ok=True):
    result = subprocess.run([str(a) for a in args], env=env, capture_output=True)
    if (result.returncode == 0) != ok:
        raise AssertionError(f"Unexpected exit {result.returncode}: {args}\n"
                             + result.stdout.decode(errors="replace")
                             + result.stderr.decode(errors="replace"))
    return result.stdout


def put(path, data, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    if executable:
        path.chmod(0o755)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReleaseSigning(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.private = self.work / "private.pem"
        command("openssl", "genpkey", "-algorithm", "ML-DSA-87", "-out", self.private)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("MSD_UPDATE_")}


    def fixture(self):
        base = self.work / "build-output"
        target = base / "target"
        host = base / "host"
        source = (BOARD / "post-build.sh").read_text()
        required = re.search(r"required_target_commands='\n(.*?)\n'", source, re.S).group(1)
        for name in required.split():
            put(target / "usr/bin" / name, "#!/bin/sh\nexit 0\n", True)
        put(target / "usr/sbin/msd-auth", "#!/bin/sh\nexit 0\n", True)
        put(target / "etc/default/seedrng", 'SEEDRNG_ARGS="--seed-dir=/data/seedrng"\n')
        put(target / "etc/init.d/S01seedrng", "#!/bin/sh\nexit 0\n", True)
        for name in ("S03msd-etc-overlay", "S05msd-ash-history", "S45msd-network",
                     "S98msd-ready", "S99msd-health", "S99msd-zram"):
            put(target / "etc/init.d" / name, "#!/bin/sh\nexit 0\n", True)
        put(target / "etc/fstab", (BOARD / "rootfs-overlay/etc/fstab").read_bytes())
        put(target / "etc/inittab", "::sysinit:/etc/init.d/rcS\n")
        put(target / "etc/mdev.conf", "$MODALIAS=.* 0:0 660 @modprobe\n")
        put(target / "etc/ssl/openssl.cnf", CNF)
        put(target / "etc/sudoers", (BOARD / "rootfs-overlay/etc/sudoers").read_bytes())
        put(target / "etc/shadow", "root:*:0:0:99999:7:::\n")
        put(base / ".config", "# BR2_TARGET_ENABLE_ROOT_LOGIN is not set\n")
        put(target / "usr/share/keymaps/tca8418_keypad_m5stack_keymap.map", "")
        for name in FIRMWARE.REQUIRED:
            put(target / "lib/firmware" / name, "firmware fixture")
        put(base / "build/busybox-fixture/.config",
            "CONFIG_DESKTOP=y\nCONFIG_FEATURE_DD_IBS_OBS=y\nCONFIG_FEATURE_MD5_SHA1_SUM_CHECK=y\n"
            "CONFIG_FEATURE_SWAPON_PRI=y\nCONFIG_STAT=y\nCONFIG_FEATURE_STAT_FORMAT=y\n")
        for name in ("scripts/sign-file", "certs/signing_key.pem", "certs/signing_key.x509"):
            put(base / "build/linux-custom" / name, "")
        (target / "lib/modules").mkdir(parents=True)
        put(target / "bin/busybox", "#!/bin/sh\nexit 0\n", True)
        (target / "sbin").mkdir(exist_ok=True)
        (target / "sbin/modprobe").symlink_to("../bin/busybox")
        (host / "bin").mkdir(parents=True)
        (host / "bin/openssl").symlink_to(shutil.which("openssl"))
        ca = self.work / "rauc-ca.pem"
        command("openssl", "req", "-new", "-x509", "-newkey", "ML-DSA-87",
                "-noenc", "-subj", "/CN=Fixture RAUC CA",
                "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign",
                "-keyout", self.work / "rauc-ca.key", "-out", ca)
        self.base, self.target, self.host = base, target, host
        self.build_env = dict(self.env, BASE_DIR=str(base), HOST_DIR=str(host),
                              BR2_CONFIG=str(base / ".config"),
                              TARGET_DIR=str(target),
                              MSD_RAUC_CA_CERT=str(ca))

    def post_build(self, ok=True):
        command("sh", BOARD / "post-build.sh", self.target, env=self.build_env, ok=ok)

    def test_post_build_rejects_nonpositive_or_ambiguous_versions(self):
        self.fixture()
        for value in ("0", "00", "01", "-1", "+1", " 1", "1 ", "abc", "1.5"):
            with self.subTest(value=value):
                self.build_env["MSD_UPDATE_VERSION"] = value
                result = subprocess.run(["sh", str(BOARD / "post-build.sh"), str(self.target)],
                                        env=self.build_env, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"positive decimal integer", result.stderr)
                for path in ("usr/lib/msd/version",):
                    self.assertFalse((self.target / path).exists())

    def test_post_build_accepts_positive_version_override(self):
        self.fixture()
        self.build_env["MSD_UPDATE_VERSION"] = "1"
        self.post_build()
        for path in ("usr/lib/msd/version",):
            self.assertEqual((self.target / path).read_bytes(), b"1\n")

    def test_product_root_lock_and_sudoers_mode(self):
        self.fixture()
        self.post_build()
        self.assertEqual((self.target / "etc/sudoers").stat().st_mode & 0o777, 0o440)
        self.assertEqual((self.target / "etc/sudoers.d").stat().st_mode & 0o777, 0o750)
        for hash_field in ("", "$6$legacy$hash", "!"):
            with self.subTest(hash_field=hash_field):
                put(self.target / "etc/shadow", f"root:{hash_field}:0:0:99999:7:::\n")
                self.post_build(ok=False)

    def test_development_root_login_is_preserved(self):
        self.fixture()
        put(self.base / ".config", "BR2_MSD_DEVELOPMENT_IMAGE=y\n")
        put(self.target / "etc/shadow", "root::0:0:99999:7:::\n")
        put(self.target / "usr/bin/openssl", "#!/bin/sh\nexit 0\n", True)
        put(self.target / "usr/bin/zstd", "#!/bin/sh\nexit 0\n", True)
        self.post_build()
        self.assertTrue((self.target / "etc/shadow").read_text().startswith("root::"))
        self.assertTrue((self.target / "usr/bin/openssl").exists())
        self.assertTrue((self.target / "usr/bin/zstd").exists())

    def test_product_removes_zstd_cli_but_keeps_library_and_camera_ir_tools(self):
        self.fixture()
        removed = ("zstd", "unzstd", "zstdcat", "zstdgrep", "zstdless", "zstdmt")
        for name in removed:
            put(self.target / "usr/bin" / name, "#!/bin/sh\nexit 0\n", True)
        put(self.target / "usr/lib/libzstd.so.1", "library fixture")
        self.post_build()
        for name in removed:
            self.assertFalse((self.target / "usr/bin" / name).exists(), name)
        for name in ("media-ctl", "v4l2-ctl", "ir-ctl", "ir-keytable"):
            self.assertTrue((self.target / "usr/bin" / name).exists(), name)
        self.assertEqual((self.target / "usr/lib/libzstd.so.1").read_text(), "library fixture")

    def test_post_build_requires_stat_and_format(self):
        self.fixture()
        config = self.base / "build/busybox-fixture/.config"
        configured = config.read_text()
        for option in ("CONFIG_STAT=y", "CONFIG_FEATURE_STAT_FORMAT=y", ""):
            with self.subTest(option=option):
                config.write_text(configured.replace(option + "\n", "") if option else "")
                result = subprocess.run(["sh", str(BOARD / "post-build.sh"), str(self.target)],
                                        env=self.build_env, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"Required BusyBox option is missing: {option or 'CONFIG_STAT=y'}".encode(),
                              result.stderr)

    def test_binary_and_text_module_indexes_retained_for_udev(self):
        self.fixture()
        module_dir = self.target / "lib/modules/test-kernel"
        names = ("modules.dep", "modules.alias", "modules.symbols", "modules.builtin",
                 "modules.dep.bin", "modules.alias.bin", "modules.symbols.bin",
                 "modules.builtin.bin", "modules.builtin.alias.bin", "other.bin")
        for name in names:
            put(module_dir / name, name)
        for _ in range(2):
            self.post_build()
            for name in names:
                self.assertEqual((module_dir / name).read_text(), name)

    def test_systemd_image_moves_helpers_and_removes_busybox_init_files(self):
        self.fixture()
        (self.target / "linuxrc").symlink_to("bin/busybox")
        self.post_build()
        for name in ("etc-overlay", "ash-history", "network", "ready", "health"):
            self.assertTrue(os.access(self.target / "usr/libexec/msd/stage1" / name, os.X_OK))
        for path in ("etc/inittab", "etc/mdev.conf", "etc/init.d/S98msd-ready", "etc/init.d/S99msd-zram"):
            self.assertFalse((self.target / path).exists())
        self.assertFalse((self.target / "linuxrc").is_symlink())
        (self.target / "usr/libexec/msd/stage1/ready").unlink()
        self.post_build(ok=False)

    def test_sort_list_keeps_existing_paths_and_resolves_kernel_version(self):
        self.fixture()
        self.build_env["BINARIES_DIR"] = str(self.base / "images")
        put(self.base / "build/linux-custom/include/config/kernel.release", "test-kernel\n")
        put(self.target / "lib/modules/test-kernel/modules.dep", "")
        (self.target / "usr/lib/systemd").mkdir(parents=True)
        (self.target / "usr/lib/systemd/systemd").symlink_to("/not-in-host")
        self.post_build()
        entries = (self.base / "build/squashfs-sort.resolved").read_text().splitlines()
        paths = [entry.split()[0] for entry in entries]
        self.assertIn("usr/lib/systemd/systemd", paths)
        self.assertIn("lib/modules/test-kernel/modules.dep", paths)
        self.assertNotIn("etc/inittab", paths)
        self.assertTrue(all(os.path.lexists(self.target / path) for path in paths))

    def test_unused_libgomp_removed_and_unrelated_library_retained(self):
        empty = self.work / "empty-target"
        empty.mkdir()
        command("python3", BOARD / "tools/prune-libgomp.py", empty)
        command("python3", BOARD / "tools/prune-libgomp.py", self.work / "missing", ok=False)
        self.fixture()
        library = self.target / "usr/lib/libgomp.so.1.0.0"
        put(library, b"\x7fELF libgomp.so.1\x00GOMP_parallel\x00")
        (library.parent / "libgomp.so.1").symlink_to(library.name)
        put(library.parent / "libstdc++.so.6", "preserve")
        self.post_build()
        self.assertFalse(list(library.parent.glob("libgomp.so*")))
        self.assertEqual((library.parent / "libstdc++.so.6").read_text(), "preserve")
        self.post_build()

    def test_libgomp_removed_once_with_merged_usr(self):
        target = self.work / "merged-target"
        library = target / "usr/lib/libgomp.so.1.0.0"
        put(library, b"\x7fELF libgomp.so.1\x00GOMP_parallel\x00")
        (library.parent / "libgomp.so.1").symlink_to(library.name)
        (target / "lib").symlink_to("usr/lib")
        command("python3", BOARD / "tools/prune-libgomp.py", target)
        self.assertEqual(list(library.parent.glob("libgomp.so*")), [])

    def test_unused_lzo_and_glib_commands_are_not_shipped(self):
        self.fixture()
        removed = ("usr/libexec/lzo/examples/simple", "usr/bin/gio", "usr/bin/gdbus",
                   "usr/bin/gi-inspect-typelib")
        retained = ("usr/lib/liblzo2.so.2", "usr/lib/libgio-2.0.so.0",
                    "usr/bin/gio-querymodules", "usr/share/glib-2.0/schemas/gschemas.compiled")
        for path in removed + retained:
            put(self.target / path, path)
        self.post_build()
        self.assertFalse((self.target / "usr/libexec/lzo/examples").exists())
        for path in removed:
            self.assertFalse((self.target / path).exists(), path)
        for path in retained:
            self.assertEqual((self.target / path).read_text(), path)

    def test_kbd_tools_pruned_loadkeys_and_busybox_retained(self):
        self.fixture()
        tool = BOARD / "tools/prune-kbd.py"
        loadkeys = self.target / "usr/bin/loadkeys"
        put(loadkeys, b"\x7fELF retained loadkeys", executable=True)
        for name in ("dumpkeys", "setfont", "psfxtable"):
            put(self.target / "usr/bin" / name, b"\x7fELF unused")
        alias = self.target / "usr/bin/psfaddtable"
        alias.symlink_to("psfxtable")
        busybox = self.target / "usr/bin/openvt"
        busybox.symlink_to("../../bin/busybox")
        command("python3", tool, self.target)
        self.assertEqual(loadkeys.read_bytes(), b"\x7fELF retained loadkeys")
        self.assertTrue(busybox.is_symlink())
        self.assertFalse(alias.is_symlink())
        self.assertFalse((self.target / "usr/bin/setfont").exists())
        command("python3", tool, self.target)

    def test_kbd_post_build_keeps_tools_and_removes_unused_assets(self):
        self.fixture()
        for prefix in ("usr/share", "usr/share/kbd"):
            for name in ("consolefonts", "consoletrans", "unimaps"):
                put(self.target / prefix / name / "README", "Run setfont font.psf\n")
        put(self.target / "usr/share/keymaps/unused.map", "setfont\n")
        put(self.target / "usr/bin/setfont", b"\x7fELF font")
        consumer = self.target / "usr/libexec/font-client"
        put(consumer, "#!/bin/sh\nsetfont font.psf\n", executable=True)
        self.post_build()
        self.assertTrue((self.target / "usr/bin/setfont").exists())
        self.assertTrue(consumer.exists())
        self.assertTrue((self.target / "usr/bin/loadkeys").exists())
        self.assertFalse((self.target / "usr/share/keymaps/unused.map").exists())
        self.assertFalse((self.target / "usr/share/consolefonts").exists())

    def test_sdio_firmware_pruning_and_link_closure(self):
        self.fixture()
        base = self.target / "lib/firmware"
        alias = base / "brcm/brcmfmac43439-sdio.bin"
        alias.unlink()
        alias.symlink_to("../cypress/cyfmac43439-sdio.bin")
        put(base / "cypress/cyfmac43439-sdio.bin", "retained CYW43439")
        optional = base / "brcm/brcmfmac43439-sdio.raspberrypi,0-compute-module.bin"
        optional.symlink_to("../cypress/cyfmac43439-sdio.bin")
        put(base / "brcm/brcmfmac43455-sdio.bin", "unused")
        put(base / "brcm/brcmfmac43455-sdio.raspberrypi,4-model-b.bin", "unused")
        put(base / "brcm/BCM4345C0.hcd", "unused")
        hcds = [base / "brcm" / f"{name}.hcd" for name in ("BCM4343A2", "BCM43430A1", "BCM43430B0")]
        for hcd in hcds:
            put(hcd, "not shipped")
        hcd_alias = base / "brcm/BCM43430A1.raspberrypi,0-compute-module.hcd"
        hcd_alias.symlink_to("../synaptics/SYN43430A1.hcd")
        put(base / "synaptics/SYN43430A1.hcd", "not shipped")
        put(base / "cypress/cyfmac43455-sdio.bin", "unused")
        put(base / "synaptics/SYN43430B0.hcd", "unused")
        put(base / "brcm/unrelated.dat", "preserved")
        removed = FIRMWARE.prune(self.target)
        self.assertEqual(len(removed), 10)
        self.assertEqual(alias.read_text(), "retained CYW43439")
        self.assertEqual(optional.read_text(), "retained CYW43439")
        self.assertEqual(list(base.rglob("*.hcd")), [])
        self.assertEqual((base / "brcm/unrelated.dat").read_text(), "preserved")
        self.assertEqual(FIRMWARE.prune(self.target), [])
        self.post_build()

    def test_sdio_firmware_refuses_missing_empty_and_bad_links(self):
        self.fixture()
        base = self.target / "lib/firmware"
        required = base / "brcm/brcmfmac43439-sdio.bin"
        unused = base / "brcm/BCM4345C0.hcd"
        put(unused, "must not be removed on error")
        for link in (None, "absent.bin", "/etc/passwd", "../../../outside", required.name,
                     "missing/../brcmfmac43430-sdio.bin",
                     "brcmfmac43430-sdio.bin/../brcmfmac43430-sdio.txt",
                     "brcmfmac43430-sdio.bin/.", "brcmfmac43430-sdio.bin/"):
            required.unlink()
            if link is not None:
                required.symlink_to(link)
            with self.assertRaises(ValueError):
                FIRMWARE.prune(self.target)
            self.assertTrue(unused.exists())
            required.unlink(missing_ok=True)
            put(required, "restore")
        required.write_bytes(b"")
        with self.assertRaises(ValueError):
            FIRMWARE.prune(self.target)
        self.assertTrue(unused.exists())
        empty = self.work / "empty-firmware-target"
        empty.mkdir()
        with self.assertRaises(ValueError):
            FIRMWARE.prune(empty)

    def test_sdio_bench_failed_retries_have_distinct_ids(self):
        spec = importlib.util.spec_from_file_location("sdio_bench", BOARD / "tools/bench/sdio-firmware.py")
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        identifiers = []
        config = self.work / "sdio.config"
        put(config, "real input for hashing")
        for retry in range(2):
            out = self.work / f"sdio-retry-{retry}"
            with mock.patch.object(bench.KBD, "source_inputs", return_value={
                    "board/cardputerzero/qemu/serial-allowlist.txt": "allowlist"}), \
                    mock.patch.object(bench.subprocess, "check_output", return_value="fixture-head\n"), \
                    mock.patch.object(bench.subprocess, "run"):
                with self.assertRaises(FileNotFoundError):
                    bench.build(self.work / "missing-artifact", self.work, config, out)
            report = json.loads((out / "results.json").read_text())
            with (out / "results.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 22)
            preflight = next(row for row in rows if row["variant"] == "preflight")
            self.assertEqual(preflight["value"], "1")
            self.assertEqual(preflight["valid"], "false")
            self.assertIn("sdcard.img.xz", preflight["note"])
            self.assertTrue(all(row["valid"] == "false" and row["value"] == ""
                                for row in rows if row is not preflight))
            self.assertEqual(report["phase"], "preflight")
            self.assertEqual(report["error_type"], "FileNotFoundError")
            self.assertEqual(report["config_sha256"], hashlib.sha256(config.read_bytes()).hexdigest())
            self.assertEqual(len(json.loads((out / "plan.json").read_text())), 22)
            self.assertIn("board/cardputerzero/qemu/serial-allowlist.txt", report["source_sha256"])
            self.assertIn("board/cardputerzero/tools/prune-sdio-firmware.py", report["source_sha256"])
            identifiers.append({row["run_id"] for row in rows})
            with self.assertRaises(FileExistsError):
                bench.build(self.work, self.work, self.work, out)
        self.assertTrue(identifiers[0].isdisjoint(identifiers[1]))

    def test_sdio_firmware_resolves_directory_links_before_parent(self):
        self.fixture()
        base = self.target / "lib/firmware"
        required = base / "brcm/brcmfmac43439-sdio.bin"
        required.unlink()
        put(base / "cypress/kept/payload.bin", "selected firmware")
        (base / "cypress/kept/subdir").mkdir()
        (base / "brcm/brcmfmac-directory").symlink_to("../cypress/kept/subdir")
        required.symlink_to("brcmfmac-directory/../payload.bin")
        put(base / "brcm/brcmfmac-payload.bin", "not the selected firmware")
        self.assertEqual(required.read_text(), "selected firmware")
        FIRMWARE.prune(self.target)
        self.assertEqual(required.read_text(), "selected firmware")
        self.assertTrue((base / "brcm/brcmfmac-directory").is_symlink())
        self.assertFalse((base / "brcm/brcmfmac-payload.bin").exists())
        self.assertEqual(FIRMWARE.prune(self.target), [])

    def test_kbd_reference_refuses_before_any_removal(self):
        self.fixture()
        put(self.target / "usr/bin/setfont", b"\x7fELF font")
        put(self.target / "usr/bin/dumpkeys", b"\x7fELF dump")
        consumer = self.target / "usr/libexec/font-client"
        for data in (b"#!/bin/sh\nsetfont font.psf\n", b"\x7fELF\x00setfont\x00"):
            put(consumer, data)
            command("python3", BOARD / "tools/prune-kbd.py", self.target, ok=False)
            self.assertTrue((self.target / "usr/bin/setfont").exists())
            self.assertTrue((self.target / "usr/bin/dumpkeys").exists())
        consumer.unlink()
        consumer.symlink_to("../bin/setfont")
        command("python3", BOARD / "tools/prune-kbd.py", self.target, ok=False)
        empty = self.work / "empty"
        empty.mkdir()
        command("python3", BOARD / "tools/prune-kbd.py", empty)
        command("python3", BOARD / "tools/prune-kbd.py", self.work / "missing", ok=False)
        put(empty / "usr/bin/setfont", "font")
        command("python3", BOARD / "tools/prune-kbd.py", empty, ok=False)

    def test_kbd_bench_rejects_bad_keymap_markers(self):
        spec = importlib.util.spec_from_file_location("kbd_bench", BOARD / "tools/bench/kbd.py")
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        allowlist = "board/cardputerzero/qemu/serial-allowlist.txt"
        with mock.patch.object(bench.subprocess, "run") as run:
            sources = bench.source_inputs()
            self.assertIn(allowlist, run.call_args.args[0])
            self.assertEqual(sources[allowlist], bench.COMMON.sha(ROOT / allowlist))
        with mock.patch.object(bench.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "git diff")):
            with self.assertRaises(subprocess.CalledProcessError):
                bench.source_inputs()
        valid = "KBD_LOADKEYS_RESULT=0\nMODULE_INVENTORY_BEGIN\nusbnet 42 0 - Live 0x123\nMODULE_INVENTORY_END\n"
        negative = "KBD_LOADKEYS_RESULT=1\nmsd-keymap: failed to load map\nMSD/Linux ready\nlogin:\n"
        output = "QEMU reached ready after 1 seconds.\nQEMU serial log contains boot error patterns.\n"
        process = dict(qmp_quit=True, reaped=True, returncode=0, fallback=[], error=None)
        self.assertTrue(bench.negative_rejected(1, negative, output, process))
        prefixes = set()
        for name in ("first", "retry"):
            out = self.work / name
            missing = self.work / "missing-input"
            with mock.patch.object(bench, "source_inputs", return_value={}), \
                    mock.patch.object(bench.COMMON, "sha", return_value="hash"), \
                    mock.patch.object(bench, "tool_version", return_value="version"):
                with self.assertRaises(FileNotFoundError):
                    bench.build(missing, missing, missing, out)
            report = json.loads((out / "results.json").read_text())
            plan = json.loads((out / "plan.json").read_text())
            self.assertEqual(len(plan), 21)
            self.assertTrue(all(row["run_id"].startswith(report["run_prefix"] + "-") for row in plan))
            self.assertTrue(all(row["value"] == "" and row["valid"] == "false" for row in plan))
            prefixes.add(report["run_prefix"])
        self.assertEqual(len(prefixes), 2)
        for rc, text, log, state in ((124, negative, output, process),
                                     (1, negative.replace("login:", ""), output, process),
                                     (1, negative, "QEMU did not show the boot marker", process),
                                     (1, negative, output, dict(process, qmp_quit=False)),
                                     (0, negative, output, process),
                                     (1, "", output, process)):
            self.assertFalse(bench.negative_rejected(rc, text, log, state))
        self.assertEqual(bench.check_serial(valid), [("usbnet", 42, "-", "Live")])
        for text in ("", valid.replace("RESULT=0", "RESULT=1"), "KBD_LOADKEYS_RESULT=0\n" + valid,
                     valid.replace("usbnet 42 0 - Live 0x123\n", ""), valid.replace("42 0", "invalid 0")):
            with self.assertRaises(ValueError):
                bench.check_serial(text)
        with mock.patch.object(bench.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, "unsquashfs version 4.7.5\n", "")
            self.assertEqual(bench.tool_version(Path("unsquashfs"), "-version"), "unsquashfs version 4.7.5")
            run.return_value = subprocess.CompletedProcess([], 1, "failed\n", "")
            with self.assertRaises(ValueError):
                bench.tool_version(Path("unsquashfs"), "-version")

    def test_libgomp_consumers_refuse_removal(self):
        self.fixture()
        library = self.target / "usr/lib/libgomp.so.1.0.0"
        put(library, b"\x7fELF libgomp.so.1")
        consumer = self.target / "usr/bin/openmp-client"
        for data in (b"\x7fELF DT_NEEDED libgomp.so.1", b'dlopen("libgomp.so.1")',
                     b"\x7fELF\x00GOMP_parallel\x00"):
            with self.subTest(data=data):
                put(consumer, data)
                command("python3", BOARD / "tools/prune-libgomp.py", self.target, ok=False)
                self.assertTrue(library.exists())
        consumer.unlink()
        consumer.symlink_to("../lib/libgomp.so.1.0.0")
        command("python3", BOARD / "tools/prune-libgomp.py", self.target, ok=False)
        self.assertTrue(library.exists())

    def test_libgomp_audit_requires_configured_tools(self):
        spec = importlib.util.spec_from_file_location("libgomp_bench", BOARD / "tools/bench/libgomp.py")
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        root = self.work / "audit-root"
        root.mkdir()
        config = self.work / "normalized.config"
        config.write_text("")
        self.assertEqual(bench.audit_configured(root, config)["elf"], {})
        config.write_text("BR2_PACKAGE_BTRFS_PROGS=y\nBR2_PACKAGE_CRYPTSETUP=y\n")
        with self.assertRaisesRegex(ValueError, "configured product ELF missing"):
            bench.audit_configured(root, config)
        legacy = bench.audit_configured(root, config, legacy_reference=True)
        self.assertEqual(legacy["scope"], "legacy-reference")
        self.assertEqual(legacy["missing_configured_tools"], ["usr/bin/btrfs", "usr/sbin/cryptsetup"])
        for name in ("usr/bin/btrfs", "usr/sbin/cryptsetup"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(shutil.which("true"), path)
        self.assertEqual(set(bench.audit_configured(root, config)["configured_tools"]),
                         {"usr/bin/btrfs", "usr/sbin/cryptsetup"})
        put(root / "usr/bin/consumer", "GOMP_parallel")
        with self.assertRaisesRegex(ValueError, "possible OpenMP consumers"):
            bench.audit_configured(root, config)
        with self.assertRaisesRegex(ValueError, "possible OpenMP consumers"):
            bench.audit_configured(root, config, legacy_reference=True)

    def test_bench_hash_without_file_digest(self):
        spec = importlib.util.spec_from_file_location("module_index", BOARD / "tools/bench/module-index.py")
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        path = self.work / "hash-input"
        with mock.patch.object(bench.hashlib, "file_digest", None, create=True):
            for data in (b"", b"x" * (1024 * 1024 + 37)):
                path.write_bytes(data)
                self.assertEqual(bench.sha(path), hashlib.sha256(data).hexdigest())
            with self.assertRaises(FileNotFoundError):
                bench.sha(self.work / "missing")

    def test_libgomp_csv_derivation_preserves_trials(self):
        tool = BOARD / "tools/bench/libgomp-csv.py"
        source, followup, output = (self.work / name for name in ("source.csv", "followup.csv", "out.csv"))
        header = "kind,variant,slot,rootfs_regular_bytes,squashfs_bytes,module_count,exit_code,detail\n"
        original = (header + "pack,before,,10,4,,0,hash\npack,before-aa,,10,4,,0,hash\n"
                    "negative,openmp,,,,,1,refused\nnot_run,product,,,,,,not executed\n")
        template = (ROOT / ".agents/skills/experiment-record/assets/results-template.csv").read_text()
        source.write_text(original)
        followup.write_text(template + "followup,current,1,elf_count,2,count,true,scanned\n")
        plan = self.work / "plan.json"
        plan.write_text(json.dumps({"followup": 1}))
        args = ("python3", tool, "--input", source, "--followup", followup,
                "--followup-plan", plan,
                "--out", output, "--run-prefix", "trial")
        command(*args)
        rows = list(csv.DictReader(io.StringIO(output.read_text())))
        self.assertEqual(list(rows[0])[:8], template.strip().split(","))
        self.assertEqual(len(rows), 5)
        self.assertEqual(len({r["run_id"] for r in rows}), 5)
        self.assertEqual(rows[1]["repeat"], "2")
        self.assertEqual((rows[2]["valid"], rows[2]["exit_code"]), ("true", "1"))
        self.assertEqual((rows[3]["valid"], rows[3]["value"]), ("false", ""))
        for old, new in zip(csv.DictReader(io.StringIO(original)), rows):
            self.assertEqual(old, {key: new[key] for key in old})
        previous = output.read_bytes()
        command(*args, ok=False)
        self.assertEqual(output.read_bytes(), previous)
        output.unlink()
        for bad in (header, "bad,columns\n"):
            source.write_text(bad)
            command(*args, ok=False)
            self.assertFalse(output.exists())
        source.write_text(original)
        for bad in ("trial-pack-before-none,current,1,elf_count,2,count,true,duplicate\n",
                    "followup,current,1,elf_count,nan,count,true,nonfinite\n"):
            followup.write_text(template + bad)
            command(*args, ok=False)
            self.assertFalse(output.exists())

        observed = template + "followup,current,1,elf_count,2,count,true,scanned\n"
        for expected, data in (({"followup": 1}, template),
                               ({"followup": 1, "followup-r2": 2}, observed),
                               ({"followup": 2}, observed),
                               ({"followup": 1}, template + "followup,current,1,exit_code,,status,false,missing\n")):
            plan.write_text(json.dumps(expected))
            followup.write_text(data)
            command(*args, ok=False)
            self.assertFalse(output.exists())
        plan.write_text(json.dumps({"followup": 1}))
        followup.write_text(template + "followup,current,1,exit_code,,status,false,not run: unavailable\n")
        command(*args)
        self.assertEqual(list(csv.DictReader(io.StringIO(output.read_text())))[-1]["valid"], "false")

    def test_binary_index_removal_refuses_non_busybox(self):
        self.fixture()
        index = self.target / "lib/modules/test-kernel/modules.dep.bin"
        put(index, "preserve")
        (self.target / "sbin/modprobe").unlink()
        (self.target / "sbin/modprobe").symlink_to("../bin/kmod")
        command("sh", BOARD / "tools/prune-module-indexes.sh", self.target, ok=False)
        self.assertEqual(index.read_text(), "preserve")

    def test_post_build_has_only_rauc_trust_and_cleans_stale_legacy_writer(self):
        self.fixture()
        put(self.target / "usr/sbin/msd-update", "stale writer")
        put(self.target / "usr/share/msd-update/update-key.pem", "stale public key")
        put(self.target / "usr/share/msd-update/version", "1\n")
        self.post_build()
        self.assertIn("MinProtocol = TLSv1.2", (self.target / "etc/ssl/openssl.cnf").read_text())
        self.assertEqual((self.target / "usr/lib/msd/version").read_bytes(),
                         command("git", "-C", ROOT, "show", "-s", "--format=%ct", "HEAD"))
        self.assertFalse((self.target / "usr/sbin/msd-update").exists())
        self.assertFalse((self.target / "usr/share/msd-update").exists())
        self.assertTrue((self.target / "usr/lib/rauc/ca.pem").is_file())
        self.assertFalse((self.base / "msd-update-dev-key.pem").exists())


    def test_post_image_never_emits_legacy_tar(self):
        self.fixture()
        self.post_build()
        images = self.base / "images"
        for name in ("Image", "bcm2710-rpi-cm0.dtb", "bcm2710-rpi-3-b.dtb", "rootfs.squashfs",
                     "rpi-firmware/bootcode.bin", "rpi-firmware/start_cd.elf",
                     "rpi-firmware/fixup_cd.dat"):
            put(images / name, "fixture\n")
        put(images / "rpi-firmware/config.txt", "")
        (images / "rpi-firmware/overlays").mkdir()
        for name in ("fdtoverlay", "fdtget"):
            (self.host / "bin" / name).symlink_to(shutil.which("true"))
        put(self.host / "bin/pigz", '#!/bin/sh\nshift\nexec gzip "$@"\n', True)
        put(self.host / "bin/genimage",
            '#!/usr/bin/env python3\nimport pathlib,subprocess,sys\n'
            'p=pathlib.Path(sys.argv[sys.argv.index("--outputpath")+1])\n'
            '(p/"boot.vfat").write_bytes(b"boot fixture\\n")\n'
            'source=pathlib.Path(sys.argv[sys.argv.index("--inputpath")+1])\n'
            'n=(source/"data.zero").stat().st_size//512\n'
            'disk=p/"sdcard.img"\n'
            'with disk.open("wb") as stream: stream.truncate((73728+n)*512)\n'
            'table=("label: dos\\nunit: sectors\\n\\n"\n'
            '       "start=8192, size=8192, type=c\\n"\n'
            '       "start=16384, size=8192, type=c\\n"\n'
            '       "start=24576, size=8192, type=c\\n"\n'
            '       f"start=32768, size={73728+n-32768}, type=5\\n"\n'
            '       "start=40960, size=8192, type=83\\n"\n'
            '       "start=57344, size=8192, type=83\\n"\n'
            '       f"start=73728, size={n}, type=83\\n")\n'
            'subprocess.run(["sfdisk",str(disk)],input=table.encode(),check=True,\n'
            '               stdout=subprocess.DEVNULL)\n', True)
        env = dict(self.build_env, BINARIES_DIR=str(images),
                   PATH=f"{self.host}/bin:{self.env['PATH']}")
        put(images / "msd-update-bundle.tar", "stale signed artifact")
        put(images / "msd-update-bundle.unsigned.tar", "stale unsigned artifact")
        command("bash", BOARD / "post-image.sh", env=env)
        self.assertFalse((images / "msd-update-bundle.tar").exists())
        self.assertFalse((images / "msd-update-bundle.unsigned.tar").exists())
        for path in images.rglob("*"):
            if path.is_file():
                with path.open("rb") as stream:
                    tail = b""
                    while chunk := stream.read(1024 * 1024):
                        self.assertNotIn(b"PRIVATE KEY", tail + chunk)
                        tail = chunk[-11:]
                self.assertNotEqual(path.suffix, ".pem")

    def test_committed_fingerprint_and_workflow_guards(self):
        self.assertFalse((BOARD / "keys/release-1-public.pem").exists())
        self.assertFalse((ROOT / ".github/scripts/sign-update-bundle.sh").exists())
        workflow = (ROOT / ".github/workflows/release-sign.yml").read_text()
        build, sign = workflow.split("\n  sign:\n")
        self.assertIn('push:\n    tags: ["v[0-9]+.[0-9]+.[0-9]+", '
                      '"v[0-9]+.[0-9]+.[0-9]+-rc.[0-9]+"]', workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("run: python3 .github/scripts/check-release-policy.py\n", build)
        self.assertNotIn("secrets.", build)
        self.assertNotIn("environment:", build)
        self.assertIn("environment: production", sign)
        self.assertLess(sign.index("run: python3 .github/scripts/check-release-policy.py"),
                        sign.index("secrets.MSD_RAUC_SIGNING_KEY"))
        self.assertIn("secrets.MSD_RAUC_SIGNING_KEY", sign)
        self.assertIn("secrets.MSD_RAUC_RELEASE_CERT", sign)
        self.assertNotIn("MSD_RELEASE_ED25519_PRIVATE_KEY_PEM", workflow)
        self.assertNotIn("msd-update-bundle", workflow)
        self.assertNotIn("sign-update-bundle.sh", workflow)
        self.assertIn("MSD_RAUC_CA_CERT=/work/board/cardputerzero/keys/rauc-ca.pem", build)
        self.assertIn(".github/scripts/rauc-release.py prepare", build)
        self.assertIn(".github/scripts/rauc-release.py sign", sign)
        self.assertIn("if: always()\n        run: rm -f", sign)
        self.assertIn(".github/scripts/rauc-release.py scan", sign)

    def test_manual_signing_check_is_isolated_from_tag_signing(self):
        workflow = (ROOT / ".github/workflows/release-sign.yml").read_text()
        build, rest = workflow.split("\n  sign:\n")
        tag, check = rest.split("\n  signing-check:\n")
        self.assertIn("if: github.event_name == 'push'", tag)
        self.assertNotIn("--signing-check", tag)
        self.assertIn("if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'", check)
        self.assertIn("environment: production", check)
        self.assertIn("needs: build", check)
        self.assertIn("--signing-check", check)
        self.assertLess(check.index("check-release-policy.py --signing-check"),
                        check.index("secrets.MSD_RAUC_SIGNING_KEY"))
        self.assertIn("retention-days: 1", check)
        self.assertIn("production-signing-check-${{ github.run_id }}-${{ github.run_attempt }}", check)
        self.assertIn('"$RUNNER_TEMP/signing-check"', check)
        self.assertIn("check-release-policy.py --signing-check --remote", check)
        self.assertLess(check.index("--signing-check --remote"), check.index("RAUC_PRIVATE_KEY:"))
        upload = check.split("- uses: actions/upload-artifact@", 1)[1]
        self.assertIn("/signing-check/VERIFICATION.txt", upload)
        self.assertIn("/signing-check/COMMIT", upload)
        self.assertIn("/signing-check/SHA256SUMS", upload)
        self.assertNotIn(".raucb", upload)
        self.assertNotIn("*", upload)
        self.assertNotIn("path: ${{ runner.temp }}/signing-check/\n", upload)
        self.assertIn("if: always()", check)
        self.assertNotIn("MSD_UPDATE_VERSION", workflow)
        self.assertNotIn("contents: write", workflow)
        self.assertNotIn("gh release", workflow)
        self.assertNotIn("git tag", workflow)
        self.assertNotIn("inputs.", workflow)
        self.assertNotIn("secrets.", build)

    def test_docker_does_not_forward_legacy_key_inputs(self):
        put(self.work / "bin/docker",
            "#!/usr/bin/env python3\nimport json,sys\nprint(json.dumps(sys.argv[1:]))\n", True)
        env = dict(self.env, PATH=f"{self.work}/bin:{self.env['PATH']}",
                   MSD_DEV_ROOTLESS="1", MSD_UPDATE_PUBLIC_KEY="/work/public.pem",
                   MSD_UPDATE_SIGNING_KEY="/private-key-must-not-be-forwarded.pem")
        output = command("bash", ROOT / "docker/msd-dev", "true", env=env)
        self.assertNotIn(b"MSD_UPDATE_PUBLIC_KEY", output)
        self.assertNotIn(b"MSD_UPDATE_SIGNING_KEY", output)
        self.assertNotIn(b"private-key-must-not-be-forwarded", output)

    def test_workflow_build_fails_closed(self):
        workflow = (ROOT / ".github/workflows/release-sign.yml").read_text()
        build = workflow.split("      - name: Build with the committed RAUC CA\n", 1)[1]
        build = build.split("\n      - ", 1)[0]
        inner = build.split("docker/msd-dev bash -c '", 1)[1].rsplit("'", 1)[0]
        self.assertIn("set -euo pipefail", inner)
        put(self.work / "bin/make", '#!/bin/sh\nexit "$MOCK_MAKE_STATUS"\n', True)
        put(self.work / "bin/xz", '#!/bin/sh\ntouch "$UNEXPECTED_PACKAGE"\n', True)
        marker = self.work / "unexpected-package"
        env = dict(self.env, PATH=f"{self.work}/bin:{self.env['PATH']}",
                   UNEXPECTED_PACKAGE=str(marker))
        for prefix, status in (("", "31"), ("test() { return 1; }\n", "0")):
            command("bash", "-c", prefix + inner,
                    env=dict(env, MOCK_MAKE_STATUS=status), ok=False)
            self.assertFalse(marker.exists())

    def test_workflow_sign_cleanup_and_leak_checks(self):
        workflow = (ROOT / ".github/workflows/release-sign.yml").read_text()

        def script(name):
            body = workflow.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]
            return textwrap.dedent(body.split("        run: |\n", 1)[1])

        signing = script("Sign the validated RAUC payload")
        self.assertIn('unset RAUC_PRIVATE_KEY RAUC_RELEASE_CERT', signing)
        self.assertIn('OUTPUT_DIR="$RUNNER_TEMP" docker/msd-dev', signing)
        self.assertIn('--expected-digest "$PAYLOAD_SHA256"', signing)
        payload = self.work / "release-payload"
        payload.mkdir()
        put(self.work / "msd-rauc-private.pem", self.private.read_bytes())
        put(self.work / "msd-rauc-release.pem", "public certificate")
        env = dict(self.env, RUNNER_TEMP=str(self.work))
        cleanup = workflow.split("      - name: Remove the private key\n", 1)[1].split("\n      - ", 1)[0]
        cleanup = cleanup.split("        run: ", 1)[1]
        command("bash", "-euo", "pipefail", "-c", cleanup, env=env)
        self.assertFalse((self.work / "msd-rauc-private.pem").exists())
        self.assertFalse((self.work / "msd-rauc-release.pem").exists())
        scan = script("Check outputs for private keys")
        command("bash", "-euo", "pipefail", "-c", scan, env=env)
        put(payload / "leaked.pem", "")
        command("bash", "-euo", "pipefail", "-c", scan, env=env)
        (payload / "leaked.pem").unlink()
        put(payload / "leak.txt", self.private.read_bytes())
        command("bash", "-euo", "pipefail", "-c", scan, env=env, ok=False)
        (payload / "leak.txt").unlink()
        for private, certificate in (("", "public"), ("private", "")):
            missing = dict(env, RAUC_PRIVATE_KEY=private, RAUC_RELEASE_CERT=certificate)
            command("bash", "-euo", "pipefail", "-c", signing, env=missing, ok=False)
            command("bash", "-euo", "pipefail", "-c", cleanup, env=missing)
        self.assertFalse((self.work / "msd-rauc-private.pem").exists())


class OpenSSLPolicy(unittest.TestCase):
    def test_host_default_context_effective_policy(self):
        """Inspect host libssl SSL_CTX defaults, not the product binary or Python's overrides."""
        inspect = textwrap.dedent("""\
            import ctypes
            import ctypes.util
            import json

            lib = ctypes.CDLL(ctypes.util.find_library("ssl"))
            lib.TLS_client_method.argtypes = []
            lib.TLS_client_method.restype = ctypes.c_void_p
            lib.SSL_CTX_new.argtypes = [ctypes.c_void_p]
            lib.SSL_CTX_new.restype = ctypes.c_void_p
            lib.SSL_CTX_ctrl.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                         ctypes.c_long, ctypes.c_void_p]
            lib.SSL_CTX_ctrl.restype = ctypes.c_long
            lib.SSL_CTX_get_security_level.argtypes = [ctypes.c_void_p]
            lib.SSL_CTX_get_security_level.restype = ctypes.c_int
            lib.SSL_CTX_free.argtypes = [ctypes.c_void_p]
            lib.SSL_CTX_free.restype = None
            context = lib.SSL_CTX_new(lib.TLS_client_method())
            if not context:
                raise RuntimeError("SSL_CTX_new failed")
            try:
                print(json.dumps({
                    "minimum_version": lib.SSL_CTX_ctrl(context, 130, 0, None),
                    "security_level": lib.SSL_CTX_get_security_level(context),
                }))
            finally:
                lib.SSL_CTX_free(context)
            """)
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "openssl.cnf"
            config.write_text(CNF)
            command(sys.executable, BOARD / "tools/openssl-c1.py", config)
            applied = config.read_text()

            def effective(text):
                config.write_text(text)
                env = dict(os.environ, OPENSSL_CONF=str(config))
                return json.loads(command(sys.executable, "-c", inspect, env=env))

            self.assertEqual(effective(applied), {"minimum_version": 0x0303, "security_level": 2})
            disconnected = effective(applied.replace("ssl_conf = msd_tls", "# ssl_conf = msd_tls"))
            self.assertNotEqual(disconnected["minimum_version"], 0x0303)
            changed = applied.replace("MinProtocol = TLSv1.2", "MinProtocol = TLSv1.3")
            changed = changed.replace("DEFAULT:@SECLEVEL=2", "DEFAULT:@SECLEVEL=1")
            self.assertEqual(effective(changed), {"minimum_version": 0x0304, "security_level": 1})

    def test_endpoint_verdict_rejects_missing_failed_and_wrong_protocol(self):
        spec = importlib.util.spec_from_file_location(
            "c1_probe", BOARD / "tools/bench/openssl-c1/probe.py")
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        good = "Protocol version: TLSv1.3\nVerification: OK\n"
        self.assertTrue(probe.outcome(0, good, "1.3", False))
        for code, output in ((0, ""), (1, good), ("timeout", good),
                             (0, good.replace("1.3", "1.2"))):
            self.assertFalse(probe.outcome(code, output, "1.3", False))
        self.assertTrue(probe.outcome(1, "hostname mismatch", "1.3", True))
        for code in (0, "timeout"):
            self.assertFalse(probe.outcome(code, "hostname mismatch", "1.3", True))
        self.assertFalse(probe.outcome(1, "connection refused", "1.3", True))

    def test_policy_and_idempotence(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "openssl.cnf"
            config.write_text(CNF + "csr-option = preserved\n")
            tool = BOARD / "tools/openssl-c1.py"
            command(sys.executable, tool, config)
            first = config.read_bytes()
            self.assertIn(b"MinProtocol = TLSv1.2", first)
            self.assertIn(b"CipherString = DEFAULT:@SECLEVEL=2", first)
            self.assertIn(b"[default_sect]\nactivate = 1\n", first)
            self.assertIn(b"ssl_conf = msd_tls\n", first)
            self.assertIn(b"[ca]\n[req]\ncsr-option = preserved", first)
            self.assertNotIn(b"Groups =", first)
            self.assertNotIn(b"Ciphersuites =", first)
            stamp = config.stat().st_mtime_ns
            command(sys.executable, tool, config)
            self.assertEqual(config.read_bytes(), first)
            self.assertEqual(config.stat().st_mtime_ns, stamp)
            env = dict(os.environ, OPENSSL_CONF=str(config))
            ciphers = command("openssl", "ciphers", "-s", "-tls1_2", env=env)
            self.assertIn(b"ECDHE-RSA-AES128-SHA256", ciphers)
            providers = command("openssl", "list", "-providers", env=env)
            self.assertIn(b"default", providers)
            self.assertNotIn(b"legacy", providers)

    def test_empty_missing_and_conflicting_input(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "openssl.cnf"
            tool = BOARD / "tools/openssl-c1.py"
            command(sys.executable, tool, config, ok=False)
            self.assertFalse(config.exists())
            for text in ("", CNF.replace("config_diagnostics = 1", "config_diagnostics = 0"),
                         CNF.replace("[default_sect]", "[other]"),
                         CNF + "\n[openssl_init]\n", CNF + "\n[msd_tls_defaults]\nMinProtocol = TLSv1.1\n",
                         CNF.replace("providers = provider_sect", "providers = custom")):
                with self.subTest(text=text):
                    config.write_text(text)
                    command(sys.executable, tool, config, ok=False)
                    self.assertEqual(config.read_text(), text)


class OpenSSLFeatures(unittest.TestCase):
    @staticmethod
    def load(name, relative):
        spec = importlib.util.spec_from_file_location(name, BOARD / "tools/bench" / relative)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def probe_fixture(root):
        reference = root / "reference"
        images = reference / "images"
        images.mkdir(parents=True)
        for name in ("Image", "sdcard.img", "bcm2710-rpi-cm0.dtb"):
            (images / name).write_bytes(b"original")
        tools = reference / "host/bin"
        tools.mkdir(parents=True)
        fdtput = tools / "fdtput"
        fdtput.write_text("#!/bin/sh\nexit 0\n")
        fdtput.chmod(0o755)
        record = root / "record.json"
        fake = root / "fake-qemu.py"
        fake.write_text(textwrap.dedent('''\
            #!/usr/bin/env python3
            import json
            import hashlib
            import os
            from pathlib import Path
            import socket
            import sys
            import time
            if "--version" in sys.argv:
                print("QEMU emulator version fixture")
                sys.exit(0)
            image = sys.argv[sys.argv.index("-drive") + 1].split(",")[0].removeprefix("file=")
            dtb = sys.argv[sys.argv.index("-dtb") + 1]
            kernel = sys.argv[sys.argv.index("-kernel") + 1]
            kernel_sha256 = hashlib.sha256(Path(kernel).read_bytes()).hexdigest()
            Path(image).write_bytes(b"guest writes")
            Path(dtb).write_bytes(b"dtb writes")
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(os.environ["QEMU_QMP_SOCKET"])
                server.listen(1)
                record = Path(os.environ["FEATURE_FAKE_RECORD"])
                pending = record.with_suffix(".tmp")
                pending.write_text(json.dumps(
                    dict(image=image, dtb=dtb, qmp=os.environ["QEMU_QMP_SOCKET"], pid=os.getpid(),
                         kernel=kernel, kernel_sha256=kernel_sha256)))
                pending.replace(record)
                if os.environ.get("FEATURE_FAKE_MODE") == "hang":
                    time.sleep(60)
                if os.environ.get("FEATURE_FAKE_MODE") == "normal":
                    print("MSD/Linux ready\\nlogin:", flush=True)
                    heredoc = False
                    for line in sys.stdin:
                        if line.startswith("sh /run/features.sh"):
                            print("FEATURE_EXIT=0\\n# ", flush=True)
                            break
                        if line.startswith("base64 -d"):
                            heredoc = True
                        elif line.strip() == "FEATURE_SCRIPT":
                            heredoc = False
                        print("> " if heredoc else "# ", flush=True)
                    with server.accept()[0] as connection, connection.makefile("rwb") as stream:
                        stream.write(b'{"QMP":{}}\\n')
                        stream.flush()
                        for line in stream:
                            request = json.loads(line)
                            stream.write(json.dumps({"return": {}, "id": request["id"]}).encode() + b"\\n")
                            stream.flush()
                            if request["execute"] == "quit":
                                break
            '''))
        fake.chmod(0o755)
        environment = dict(QEMU_SYSTEM_AARCH64=str(fake), FEATURE_FAKE_RECORD=str(record),
                           QEMU_COPY_IMAGE="0", QEMU_DRIVE_FILE=str(images / "sdcard.img"),
                           QEMU_DTB_BLUETOOTH="0", KERNEL_IMAGE=str(images / "Image"))
        return reference, environment, record

    def test_probe_forces_image_copy_over_environment(self):
        probe = self.load("feature_probe_copy", "openssl-features/probe.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reference, environment, record = self.probe_fixture(root)
            try:
                with mock.patch.dict(os.environ, environment):
                    with self.assertRaisesRegex(ValueError, "QEMU exited before probe completed"):
                        probe.boot(reference, "A", root / "out")
                observed = json.loads(record.read_text())
                self.assertNotEqual(Path(observed["image"]), reference / "images/sdcard.img")
                self.assertEqual((reference / "images/sdcard.img").read_bytes(), b"original")
                self.assertEqual((reference / "images/bcm2710-rpi-cm0.dtb").read_bytes(), b"original")
                self.assertTrue(json.loads((root / "out/process.json").read_text())["reaped"])
            finally:
                if record.exists():
                    observed = json.loads(record.read_text())
                    for name in ("image", "dtb"):
                        path = Path(observed[name])
                        if path.parent != reference / "images":
                            shutil.rmtree(path.parent, ignore_errors=True)

    def test_probe_short_socket_and_owned_temporary_files_are_cleaned(self):
        probe = self.load("feature_probe_temporary", "openssl-features/probe.py")
        for mode in ("early", "normal", "spawn"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                reference, environment, record = self.probe_fixture(root)
                parent = root / ("deep" * 35)
                parent.mkdir()
                environment.update(TMPDIR=str(parent), FEATURE_FAKE_MODE=mode)
                out = parent / "out"
                created = []

                def fail_spawn(*_args, **kwargs):
                    created.append(Path(kwargs["env"]["TMPDIR"]))
                    raise OSError("spawn failed")

                with mock.patch.dict(os.environ, environment), \
                        mock.patch.object(probe.BOOT, "check_boot_log", return_value=True), \
                        mock.patch.object(probe, "parse", return_value=([], [], b"")):
                    if mode == "normal":
                        probe.boot(reference, "B", out)
                    elif mode == "spawn":
                        with mock.patch.object(probe.subprocess, "Popen", side_effect=fail_spawn):
                            with self.assertRaisesRegex(OSError, "spawn failed"):
                                probe.boot(reference, "B", out)
                        self.assertEqual(len(created), 1)
                        self.assertFalse(created[0].exists())
                        continue
                    else:
                        with self.assertRaisesRegex(ValueError, "QEMU exited before probe completed"):
                            probe.boot(reference, "B", out)
                observed = json.loads(record.read_text())
                self.assertLess(len(os.fsencode(observed["qmp"])), 108)
                for name in ("image", "dtb", "qmp"):
                    self.assertFalse(Path(observed[name]).parent.exists(), observed[name])
                state = json.loads((out / "process.json").read_text())
                self.assertTrue(state["reaped"])
                self.assertEqual(state["qmp_quit"], mode == "normal")

    def test_probe_signals_reap_separate_session_and_clean_copies(self):
        probe = self.load("feature_probe_signals", "openssl-features/probe.py")
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                reference, environment, record = self.probe_fixture(root)
                environment["FEATURE_FAKE_MODE"] = "hang"
                out = root / "out"
                script = ("from pathlib import Path; import runpy; "
                          f"runpy.run_path({probe.__file__!r})['boot']("
                          f"Path({str(reference)!r}), 'A', Path({str(out)!r}))")
                process = subprocess.Popen([sys.executable, "-c", script], env=dict(os.environ, **environment),
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 10
                    while not record.exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertTrue(record.exists(), "fake QEMU did not start")
                    observed = json.loads(record.read_text())
                    self.assertEqual(os.getpgid(observed["pid"]), observed["pid"])
                    process.send_signal(number)
                    process.communicate(timeout=15)
                    self.assertEqual(process.returncode, 1)
                    state = json.loads((out / "process.json").read_text())
                    self.assertIn(signal.Signals(number).name, state["error"])
                    self.assertEqual(state["fallback"], ["SIGTERM"])
                    self.assertTrue(state["reaped"])
                    self.assertEqual(state["returncode"], -signal.SIGTERM)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(observed["pid"], 0)
                    for name in ("image", "dtb", "qmp"):
                        self.assertFalse(Path(observed[name]).parent.exists())
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.communicate()
                    if record.exists():
                        try:
                            os.kill(json.loads(record.read_text())["pid"], signal.SIGKILL)
                        except ProcessLookupError:
                            pass

    def test_probe_defers_signals_until_spawn_reference_is_stored(self):
        probe = self.load("feature_probe_spawn_signals", "openssl-features/probe.py")
        popen = subprocess.Popen
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                out = root / "out"
                (root / "images").mkdir()
                (root / "images/Image").write_bytes(b"kernel")
                children = []
                events = []

                def spawn(_command, **kwargs):
                    child = popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
                    children.append(child)
                    self.assertEqual(os.getpgid(child.pid), child.pid)
                    events.append("child created")
                    signal.raise_signal(number)
                    events.append("constructor returned")
                    return child

                handlers = {item: signal.getsignal(item) for item in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
                try:
                    with mock.patch.object(probe.subprocess, "Popen", side_effect=spawn), \
                            mock.patch.dict(os.environ, KERNEL_IMAGE=""):
                        with self.assertRaisesRegex(RuntimeError, signal.Signals(number).name):
                            probe.boot(root, "A", out)
                    self.assertEqual(events, ["child created", "constructor returned"])
                    state = json.loads((out / "process.json").read_text())
                    self.assertEqual(state["pid"], children[0].pid)
                    self.assertTrue(state["reaped"])
                    self.assertEqual(state["returncode"], -signal.SIGTERM)
                    self.assertEqual(state["fallback"], ["SIGTERM"])
                    with self.assertRaises(ProcessLookupError):
                        os.kill(children[0].pid, 0)
                    self.assertIsNotNone(children[0].poll())
                    self.assertEqual(handlers, {item: signal.getsignal(item) for item in handlers})
                finally:
                    for child in children:
                        if child.poll() is None:
                            os.killpg(child.pid, signal.SIGKILL)
                        child.wait(timeout=5)
                        child.stdin.close()
                        child.stdout.close()

    def test_probe_records_actual_selected_kernel_and_export_rejects_mismatch(self):
        probe = self.load("feature_probe_kernel", "openssl-features/probe.py")
        export = self.load("feature_export_kernel", "openssl-features/export.py")
        expected = hashlib.sha256(b"original").hexdigest()
        for mode in ("default", "same", "different", "missing"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                reference, environment, record = self.probe_fixture(root)
                source = reference / "images/Image"
                environment.update(FEATURE_FAKE_MODE="normal", KERNEL_IMAGE="")
                if mode != "default":
                    source = root / "selected-kernel.img"
                    if mode != "missing":
                        source.write_bytes(b"different kernel" if mode == "different" else b"original")
                    environment["KERNEL_IMAGE"] = str(source)
                logs = root / "probe"
                logs.mkdir()
                (logs / "baseline-A").mkdir()
                (logs / "baseline-A/process.json").write_text(json.dumps(dict(kernel_sha256=expected)))
                out = logs / "baseline-B"
                with mock.patch.dict(os.environ, environment), \
                        mock.patch.object(probe.BOOT, "check_boot_log", return_value=True), \
                        mock.patch.object(probe, "parse", return_value=([], [], b"")):
                    if mode == "missing":
                        with self.assertRaises(FileNotFoundError):
                            probe.boot(reference, "B", out)
                    else:
                        probe.boot(reference, "B", out)
                state = json.loads((out / "process.json").read_text())
                self.assertEqual(state["kernel_source"], str(source))
                if mode == "missing":
                    self.assertNotIn("kernel_sha256", state)
                    self.assertNotIn("pid", state)
                    self.assertFalse(record.exists())
                    with self.assertRaises(ValueError):
                        export.verify_kernel(logs, "baseline", expected)
                    continue
                actual = hashlib.sha256(source.read_bytes()).hexdigest()
                observed = json.loads(record.read_text())
                self.assertEqual(state["kernel_sha256"], actual)
                self.assertEqual(state["kernel_sha256"], observed["kernel_sha256"])
                self.assertEqual(state["kernel_image"], observed["kernel"])
                self.assertNotEqual(Path(observed["kernel"]), source)
                self.assertFalse(Path(observed["kernel"]).parent.exists())
                self.assertEqual((reference / "images/Image").read_bytes(), b"original")
                if mode == "different":
                    with self.assertRaisesRegex(ValueError, "executed kernel/build hash mismatch"):
                        export.verify_kernel(logs, "baseline", expected)
                else:
                    export.verify_kernel(logs, "baseline", expected)

    def test_guest_results_require_all_cases_and_logs(self):
        probe = self.load("feature_probe", "openssl-features/probe.py")
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            for name in probe.CASES:
                archive.addfile(tarfile.TarInfo("logs/" + name + ".log"))
        encoded = base64.b64encode(data.getvalue()).decode()
        text = ("MODULE_INVENTORY_BEGIN\nmodule 123 0 - Live 0x0000\nMODULE_INVENTORY_END\n"
                + "".join(f"FEATURE_RESULT case={name} rc=0\n" for name in probe.CASES)
                + f"FEATURE_LOGS_BEGIN\n{encoded}\nFEATURE_LOGS_END\nFEATURE_DONE\nFEATURE_EXIT=0\n")
        names, modules, payload = probe.parse(text, "A")
        self.assertEqual(set(names), set(probe.CASES))
        self.assertEqual(len(modules), 1)
        self.assertEqual(payload, data.getvalue())
        for invalid in ("", text.replace("FEATURE_DONE\n", ""),
                        text.replace("FEATURE_EXIT=0", "FEATURE_EXIT=124"),
                        text.replace("case=ed25519 rc=0", "case=ed25519 rc=1"),
                        text.replace(encoded, ""),
                        text + "FEATURE_RESULT case=ed25519 rc=0\n",
                        text.replace("FEATURE_LOGS_END", "MISSING_LOGS_END")):
            with self.subTest(invalid=invalid):
                with self.assertRaises((ValueError, tarfile.TarError)):
                    probe.parse(invalid, "A")

    def test_inventory_covers_symbols_without_inventing_values(self):
        inventory = self.load("feature_inventory", "openssl-features/inventory.py")
        source = ('config BR2_HIDDEN\n\tbool\n'
                  'config BR2_PACKAGE_LIBOPENSSL_ENABLE_CMP\n\tbool "enable CMP"\n\tdefault y\n')
        rows = inventory.collect(source, "BR2_PACKAGE_LIBOPENSSL_ENABLE_CMP=y\n", "")
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0]["baseline"].startswith("not-recorded"))
        self.assertEqual(rows[1]["candidate"], "n")
        self.assertEqual(rows[1]["configure_flag"], "no-cmp")
        for source, config in (("", ""), (source, ""), (source + source, "BR2_PACKAGE_LIBOPENSSL_ENABLE_CMP=y\n")):
            with self.assertRaises(ValueError):
                inventory.collect(source, config, "")

    def test_algorithm_comparison_rejects_difference_or_missing_logs(self):
        probe = self.load("feature_algorithms", "openssl-features/probe.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for variant in ("baseline", "candidate"):
                (root / f"{variant}-A").mkdir()
            for differing in (False, True):
                for variant in ("baseline", "candidate"):
                    with tarfile.open(root / f"{variant}-A/guest-logs.tar.gz", "w:gz") as archive:
                        for name in probe.ALGORITHMS:
                            payload = b"changed" if differing and variant == "candidate" else b"same"
                            member = tarfile.TarInfo("logs/" + name + "-algorithms.log")
                            member.size = len(payload)
                            archive.addfile(member, io.BytesIO(payload))
                if differing:
                    with self.assertRaises(ValueError):
                        probe.compare_algorithms(root)
                else:
                    inventories = probe.compare_algorithms(root)
                    self.assertEqual(inventories["baseline"], inventories["candidate"])
            with tarfile.open(root / "candidate-A/guest-logs.tar.gz", "w:gz"):
                pass
            with self.assertRaises(KeyError):
                probe.compare_algorithms(root)

    def test_image_analysis_distinguishes_rootfs_and_staging(self):
        analysis = self.load("feature_analysis", "openssl-features/analyze.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pair = root / "pair"
            tools = pair / "baseline/host/bin"
            tools.mkdir(parents=True)
            for name in ("unsquashfs", "mksquashfs.orig"):
                (tools / name).write_text("tool")
            for variant in ("baseline", "candidate"):
                images = pair / variant / "images"
                images.mkdir(parents=True)
                (images / "rootfs.squashfs").write_bytes(b"hsqs" + bytes(92))

            def run(args, **_kwargs):
                if "-d" in args:
                    target = Path(args[args.index("-d") + 1])
                    for name in analysis.OPENSSL:
                        path = target / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(target.name)
                    (target / "etc/ssl").mkdir(parents=True)
                    (target / "etc/ssl/openssl.cnf").write_text("C1")
                    (target / "lib/modules/6.0").mkdir(parents=True)
                elif "-noappend" in args:
                    Path(args[2]).write_bytes(b"deterministic pack")
                return subprocess.CompletedProcess(args, 0, "", "")

            out = root / "result"
            with mock.patch.object(analysis.subprocess, "run", side_effect=run):
                analysis.analyze(pair, out)
            with (out / "results.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 17)
            self.assertTrue(all(row["valid"] == "true" for row in rows))
            self.assertEqual(next(row["value"] for row in rows if row["variant"] == "baseline"
                                  and row["metric"] == "rootfs_image_regular_bytes"), "34")
            for number in range(2):
                failed = root / f"failed-{number}"
                with self.assertRaises(FileNotFoundError):
                    analysis.analyze(root / "missing", failed)
                self.assertIn("error", json.loads((failed / "metadata.json").read_text()))
                with (failed / "results.csv").open() as stream:
                    self.assertTrue(all(row["valid"] == "false" for row in csv.DictReader(stream)))

    def test_guest_rejection_is_not_satisfied_by_timeout(self):
        guest = (BOARD / "tools/bench/openssl-features/guest.sh").read_text()
        functions = guest.split("check()\n", 1)[1].split("echo MODULE_INVENTORY_BEGIN", 1)[0]
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "logs").mkdir()
            for status, message in ((1, "expected rejection"), (124, "expected rejection"), (1, "unrelated")):
                with self.subTest(status=status, message=message):
                    result = subprocess.run(["sh", "-c", "set -eu\ncheck()\n" + functions
                                             + f"reject negative 'expected rejection' sh -c 'echo {message}; exit {status}'"],
                                            cwd=temporary, capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, status == 1 and message == "expected rejection")
                    self.assertEqual("FEATURE_RESULT" in result.stdout, result.returncode == 0)

    def test_failed_build_preserves_plan_and_unique_attempt(self):
        build = self.load("feature_build", "openssl-features-build.py")
        with tempfile.TemporaryDirectory() as temporary:
            prefixes = []
            for number in range(2):
                out = Path(temporary) / str(number)
                with mock.patch.object(build.platform, "platform", return_value="fixture"), \
                        mock.patch.object(build.subprocess, "check_output", side_effect=OSError("missing git")):
                    with self.assertRaises(OSError):
                        build.build(out)
                report = json.loads((out / "results.json").read_text())
                self.assertIn("missing git", report["error"])
                self.assertEqual(len(json.loads((out / "plan.json").read_text())), 6)
                with (out / "results.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 6)
                self.assertTrue(all(row["value"] == "" and row["valid"] == "false" for row in rows))
                prefixes.append(report["run_prefix"])
            self.assertNotEqual(*prefixes)

    def test_build_creates_missing_parents_without_reusing_output(self):
        build = self.load("feature_build_parents", "openssl-features-build.py")
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "new-parent" / "pair"
            with mock.patch.object(build.platform, "platform", return_value="fixture"), \
                    mock.patch.object(build.subprocess, "check_output", side_effect=OSError("missing git")):
                with self.assertRaises(OSError):
                    build.build(out)
            plan = (out / "plan.json").read_bytes()
            self.assertEqual(len(json.loads(plan)), 6)
            self.assertTrue((out / "results.csv").exists())
            with self.assertRaises(FileExistsError):
                build.build(out)
            self.assertEqual((out / "plan.json").read_bytes(), plan)

    def test_build_records_failed_command_exit_code(self):
        build = self.load("feature_build_exit", "openssl-features-build.py")
        for failure in ("baseline", "candidate", "configure"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary:
                repo = Path(temporary)
                out = repo / "pair"
                work = out / "work"
                completed = []

                def run(args, **_kwargs):
                    if args[-1] == "msd_cardputerzero_defconfig":
                        if failure == "configure":
                            raise subprocess.CalledProcessError(7, args)
                        work.mkdir()
                        (work / ".config").write_text("".join(
                            "BR2_PACKAGE_LIBOPENSSL_ENABLE_" + name + "=y\n" for name in build.OPTIONS))
                    elif "--disable" in args and args[-1].startswith("BR2_PACKAGE_LIBOPENSSL_ENABLE_"):
                        config = work / ".config"
                        config.write_text(config.read_text().replace(args[-1] + "=y", "# " + args[-1] + " is not set"))
                    elif args == ["make", "-C", str(work)]:
                        variant = "baseline" if not completed else "candidate"
                        if variant == failure:
                            raise subprocess.CalledProcessError(7, args)
                        completed.append(variant)
                        (work / "target").mkdir()
                        (work / "target/payload").write_text("fixture")
                        (work / "images").mkdir()
                        for name in ("Image", "rootfs.squashfs", "sdcard.img"):
                            (work / "images" / name).write_text("image")

                with mock.patch.object(build, "ROOT", repo), \
                        mock.patch.object(build.platform, "platform", return_value="fixture"), \
                        mock.patch.object(build.subprocess, "check_output", side_effect=["commit", b"", "buildroot"]), \
                        mock.patch.object(build.subprocess, "run", side_effect=run):
                    with self.assertRaises(subprocess.CalledProcessError):
                        build.build(out)
                with (out / "results.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                variant = "candidate" if failure == "candidate" else "baseline"
                failed = next(row for row in rows if row["variant"] == variant and row["metric"] == "build_exit_code")
                self.assertEqual(failed["value"], "7")
                self.assertEqual(failed["valid"], "false")
                self.assertIn("make", failed["note"])
                self.assertEqual(len(rows), 6)
                self.assertTrue(all(row["value"] == "" and row["valid"] == "false" for row in rows
                                    if row["variant"] == variant and row["metric"] != "build_exit_code"))

    def test_export_refuses_empty_incomplete_and_duplicate_rows(self):
        export = self.load("feature_export", "openssl-features/export.py")
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            row = dict(run_id="fixture-1", variant="baseline", repeat=1, metric="bytes", value="",
                       unit="bytes", valid="false", note="not run")
            (directory / "plan.json").write_text(json.dumps([row]))

            def write(rows):
                with (directory / "results.csv").open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=export.FIELDS)
                    writer.writeheader()
                    writer.writerows(rows)

            write([row])
            self.assertEqual(export.read_attempt(directory, 1)[0]["note"], "not run")
            for rows in ([], [row, row], [dict(row, valid="true")], [dict(row, repeat=0)]):
                write(rows)
                with self.assertRaises(ValueError):
                    export.read_attempt(directory, 1)

    def test_export_requires_matching_build_probe_and_analysis_hashes(self):
        export = self.load("feature_export_hashes", "openssl-features/export.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pair, probe, analysis, host = (root / name for name in ("pair", "probe", "analysis", "host"))
            for directory, count in ((pair, 6), (probe, 50), (analysis, 17)):
                directory.mkdir()
                rows = [dict(run_id=f"{directory.name}-{number}", variant="baseline", repeat=1,
                             metric="bytes", value=1, unit="bytes", valid="true", note="fixture")
                        for number in range(count)]
                (directory / "plan.json").write_text(json.dumps(rows))
                with (directory / "results.csv").open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=export.FIELDS)
                    writer.writeheader()
                    writer.writerows(rows)
            build = dict(variants={})
            regression = dict(inputs_sha256={})
            measured = dict(inputs_sha256={})
            for variant in ("baseline", "candidate"):
                images = {name: hashlib.sha256(f"{variant}/{name}".encode()).hexdigest()
                          for name in ("Image", "rootfs.squashfs", "sdcard.img")}
                config = hashlib.sha256(variant.encode()).hexdigest()
                build["variants"][variant] = dict(config_sha256=config, images_sha256=images)
                regression["inputs_sha256"][f"{variant}/.config"] = config
                regression["inputs_sha256"].update({f"{variant}/images/{name}": digest for name, digest in images.items()})
                measured["inputs_sha256"][variant] = images["rootfs.squashfs"]
            originals = {pair / "results.json": build, probe / "metadata.json": regression,
                         analysis / "metadata.json": measured}
            for variant in ("baseline", "candidate"):
                for slot in ("A", "B"):
                    boot = probe / f"{variant}-{slot}"
                    boot.mkdir()
                    originals[boot / "process.json"] = dict(kernel_sha256=build["variants"][variant]["images_sha256"]["Image"])
            for path, data in originals.items():
                path.write_text(json.dumps(data))
            host.mkdir()
            (host / "metadata.json").write_text('{"fixture":1}')
            with (host / "results.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=("case", "variant", "protocol", "negative", "exit_code", "pass", "host", "port"))
                writer.writeheader()
                writer.writerows(dict(case=number, variant="C1", protocol="1.3", negative=0, exit_code=0,
                                      **{"pass": 1, "host": "localhost", "port": 443}) for number in range(1, 17))
            out = root / "valid.csv"
            export.export(pair, probe, host, analysis, out)
            with out.open() as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 89)
            mutations = [(probe / "metadata.json", ("inputs_sha256", f"{variant}/{name}"), "0" * 64)
                         for variant in ("baseline", "candidate")
                         for name in (".config", "images/Image", "images/rootfs.squashfs", "images/sdcard.img")]
            mutations += [(analysis / "metadata.json", ("inputs_sha256", variant), "0" * 64)
                          for variant in ("baseline", "candidate")]
            mutations += [(pair / "results.json", ("variants", "baseline", "images_sha256", "Image"), value)
                          for value in (None, "invalid", "")]
            mutations += [(probe / "metadata.json", ("inputs_sha256", "baseline/images/sdcard.img"),
                           build["variants"]["candidate"]["images_sha256"]["sdcard.img"])]
            mutations += [(probe / f"{variant}-{slot}/process.json", ("kernel_sha256",), value)
                          for variant in ("baseline", "candidate") for slot in ("A", "B")
                          for value in (None, "0" * 64)]
            for number, (path, keys, value) in enumerate(mutations):
                with self.subTest(path=path.name, keys=keys, value=value):
                    changed = json.loads(json.dumps(originals[path]))
                    current = changed
                    for key in keys[:-1]:
                        current = current[key]
                    if value is None:
                        del current[keys[-1]]
                    else:
                        current[keys[-1]] = value
                    path.write_text(json.dumps(changed))
                    rejected = root / f"rejected-{number}.csv"
                    with self.assertRaises(ValueError):
                        export.export(pair, probe, host, analysis, rejected)
                    self.assertFalse(rejected.exists())
                    path.write_text(json.dumps(originals[path]))
            (probe / "metadata.json").unlink()
            with self.assertRaises(FileNotFoundError):
                export.export(pair, probe, host, analysis, root / "missing.csv")
            self.assertFalse((root / "missing.csv").exists())

    def test_cold_pair_uses_same_path_and_only_four_feature_changes(self):
        build = self.load("feature_build", "openssl-features-build.py")
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            out = repo / "pair"
            work = out / "work"
            builds = []

            def run(args, **_kwargs):
                if args[-1] == "msd_cardputerzero_defconfig":
                    self.assertFalse(work.exists())
                    work.mkdir()
                    (work / ".config").write_text("".join(
                        "BR2_PACKAGE_LIBOPENSSL_ENABLE_" + name + "=y\n" for name in build.OPTIONS))
                elif "--disable" in args and args[-1].startswith("BR2_PACKAGE_LIBOPENSSL_ENABLE_"):
                    config = work / ".config"
                    config.write_text(config.read_text().replace(args[-1] + "=y", "# " + args[-1] + " is not set"))
                elif args == ["make", "-C", str(work)]:
                    builds.append(str(work))
                    (work / "target").mkdir()
                    (work / "target/payload").write_text("fixture")
                    (work / "images").mkdir()
                    for name in ("Image", "rootfs.squashfs", "sdcard.img"):
                        (work / "images" / name).write_text("image")

            with mock.patch.object(build, "ROOT", repo), \
                    mock.patch.object(build.platform, "platform", return_value="fixture"), \
                    mock.patch.object(build.subprocess, "check_output", side_effect=["commit", b"", "buildroot"]), \
                    mock.patch.object(build.subprocess, "run", side_effect=run):
                build.build(out)
            self.assertEqual(builds, [str(work), str(work)])
            self.assertFalse(work.exists())
            with (out / "results.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertTrue(all(row["valid"] == "true" for row in rows))
            self.assertTrue(all(row["value"] == "7" for row in rows if row["metric"] == "rootfs_regular_bytes"))
            self.assertTrue(all(row["value"] == "5" for row in rows if row["metric"] == "squashfs_bytes"))
            self.assertTrue(all(" is not set" in line for line in (out / "candidate/.config").read_text().splitlines()))

    def test_retired_probe_refuses_without_creating_output(self):
        probe = self.load("feature_probe_parents", "openssl-features/probe.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            out = root / "new-parent" / "probe"
            args = [sys.executable, probe.__file__, "--pair", str(root / "missing-pair"), "--out", str(out)]
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Historical msd-update harness retired", result.stderr)
            self.assertFalse(out.parent.exists())
            again = subprocess.run(args, capture_output=True, text=True)
            self.assertNotEqual(again.returncode, 0)
            self.assertEqual(again.stderr, result.stderr)
            self.assertFalse(out.parent.exists())

    def test_probe_collection_failure_preserves_invalid_rows(self):
        probe = self.load("feature_probe_failures", "openssl-features/probe.py")
        with tempfile.TemporaryDirectory() as temporary:
            for mode in ("timeout", "mismatch"):
                out = Path(temporary) / mode
                results = [(probe.CASES, [("module", size, "-", "Live")], b"") for size in (1, 1, 2, 2)]
                with mock.patch.object(sys, "argv", ["probe", "--pair", temporary, "--out", str(out)]), \
                        mock.patch.object(probe.KBD, "source_inputs", return_value={}), \
                        mock.patch.object(probe.KBD.COMMON, "sha", return_value="sha"), \
                        mock.patch.object(probe.shutil, "which", return_value="/fake/qemu"), \
                        mock.patch.object(probe.subprocess, "check_output", return_value="fixture"), \
                        mock.patch.object(probe, "boot", side_effect=TimeoutError("fixture") if mode == "timeout" else results):
                    with self.assertRaises((ValueError, TimeoutError)):
                        probe.main()
                with (out / "results.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 50)
                self.assertTrue((out / "failure.json").exists())
                if mode == "timeout":
                    self.assertTrue(all(row["valid"] == "false" for row in rows))
                    self.assertTrue(all("aborted" in row["note"] for row in rows if row["variant"] == "baseline-A"))
                else:
                    self.assertTrue(all(row["valid"] == "false" for row in rows if row["metric"] == "modules"))


class KbdCompression(unittest.TestCase):
    def exercise(self, suffix, compress):
        tool = BOARD / "tools/prune-kbd.py"
        for label, data, accepted in (("empty", b"", True), ("unused", b"module body", True),
                                      ("reference", b"\x00setfont\x00", False),
                                      ("second-stream", b"\x00setfont\x00", False),
                                      ("broken", None, False)):
            with self.subTest(suffix=suffix, label=label), tempfile.TemporaryDirectory() as temporary:
                target = Path(temporary) / "target"
                put(target / "usr/bin/loadkeys", "retained")
                removable = target / "usr/bin/setfont"
                put(removable, "unused")
                path = target / ("lib/module.ko" + suffix)
                encoded = compress(data) if data is not None else b"invalid compression"
                if label == "second-stream":
                    encoded = compress(b"unused") + encoded
                put(path, encoded)
                result = subprocess.run([sys.executable, str(tool), str(target)], capture_output=True)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                self.assertEqual(removable.exists(), not accepted)
                if label in ("reference", "second-stream"):
                    self.assertIn(b"[setfont]", result.stderr)

    def test_gzip(self):
        self.exercise(".gz", gzip.compress)

    def test_xz(self):
        self.exercise(".xz", lzma.compress)

    @unittest.skipUnless(shutil.which("zstd"), "host zstd is required")
    def test_zstd(self):
        def compress(data):
            return subprocess.run(["zstd", "-q", "-c"], input=data, check=True,
                                  stdout=subprocess.PIPE).stdout
        self.exercise(".zst", compress)

    def test_compressed_metadata_is_not_a_reference(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "target"
            put(target / "usr/bin/loadkeys", "retained")
            put(target / "usr/bin/setfont", "unused")
            stream = io.BytesIO()
            with gzip.GzipFile(fileobj=stream, mode="wb", filename="setfont", mtime=0) as output:
                output.write(b"module body")
            self.assertIn(b"setfont", stream.getvalue())
            put(target / "lib/module.ko.gz", stream.getvalue())
            command(sys.executable, BOARD / "tools/prune-kbd.py", target)
            self.assertFalse((target / "usr/bin/setfont").exists())

    def test_compressed_symlink_names_are_checked(self):
        for suffix in (".gz", ".xz", ".zst"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temporary:
                target = Path(temporary)
                put(target / "usr/bin/loadkeys", "retained")
                put(target / "usr/bin/setfont", "unused")
                (target / ("module" + suffix)).symlink_to("setfont")
                result = subprocess.run([sys.executable, str(BOARD / "tools/prune-kbd.py"), str(target)],
                                        capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"[setfont]", result.stderr)
                self.assertTrue((target / "usr/bin/setfont").exists())

    def test_missing_zstd_fails_closed(self):
        spec = importlib.util.spec_from_file_location("kbd_prune", BOARD / "tools/prune-kbd.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            put(target / "usr/bin/loadkeys", "retained")
            put(target / "usr/bin/setfont", "unused")
            put(target / "module.zst", b"compressed")
            with mock.patch.dict(os.environ, {"HOST_DIR": str(target / "missing-host")}), \
                    mock.patch.object(tool.shutil, "which", return_value=None):
                with self.assertRaisesRegex(ValueError, "without host zstd"):
                    tool.prune(target)
            self.assertTrue((target / "usr/bin/setfont").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
