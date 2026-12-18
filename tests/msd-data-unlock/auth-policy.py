#!/usr/bin/env python3
"""Check immutable product account inputs and Buildroot user generation."""

import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "board/cardputerzero"
SPEC = importlib.util.spec_from_file_location("development", BOARD / "tools/configure-dev.py")
DEV = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DEV)


class AuthPolicy(unittest.TestCase):
    def test_product_and_development_configuration(self):
        product = (ROOT / "configs/msd_cardputerzero_defconfig").read_text()
        self.assertIn("# BR2_TARGET_ENABLE_ROOT_LOGIN is not set\n", product)
        self.assertIn("BR2_PACKAGE_SUDO=y\n", product)
        self.assertIn('BR2_ROOTFS_USERS_TABLES="$(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/users.txt"', product)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "dev"
            DEV.compose(output, configure=False)
            composed = (output / "development_defconfig").read_text()
            self.assertIn("BR2_TARGET_ENABLE_ROOT_LOGIN=y\n", composed)
            self.assertGreater(composed.index("BR2_TARGET_ENABLE_ROOT_LOGIN=y"),
                               composed.index("# BR2_TARGET_ENABLE_ROOT_LOGIN is not set"))
            self.assertIn('BR2_TARGET_GENERIC_ROOT_PASSWD=""\n', composed)

    def test_sudo_requires_caller_password_and_has_no_extra_policy_source(self):
        policy = (BOARD / "rootfs-overlay/etc/sudoers").read_text()
        self.assertEqual([line for line in policy.splitlines() if not line.startswith("Defaults ")],
                         ["root ALL=(ALL:ALL) ALL", "%sudo ALL=(ALL:ALL) ALL"])
        for forbidden in ("NOPASSWD", "rootpw", "targetpw", "runaspw", "!authenticate",
                          "timestamp_timeout", "@include", "#include"):
            self.assertNotIn(forbidden, policy)
        self.assertIn("Defaults env_reset\n", policy)

    def test_ext_tools_are_selected_only_for_filesystem_benchmarks(self):
        product = (ROOT / "configs/msd_cardputerzero_defconfig").read_text().splitlines()
        self.assertIn("BR2_PACKAGE_HOST_E2FSPROGS=y", product)
        ext_tools = {"BR2_PACKAGE_E2FSPROGS=y", "BR2_PACKAGE_E2FSPROGS_FSCK=y",
                     "BR2_PACKAGE_E2FSPROGS_RESIZE2FS=y"}
        self.assertTrue(ext_tools.isdisjoint(product))
        busybox = (BOARD / "busybox.fragment").read_text().splitlines()
        for applet in ("MKE2FS", "MKFS_EXT2"):
            self.assertIn(f"# CONFIG_{applet} is not set", busybox)
        for relative in ("fs-compare.buildroot.fragment", "fs-compare-v2/fs-compare.buildroot.fragment"):
            fragment = BOARD / "tools/bench" / relative
            with self.subTest(fragment=relative), tempfile.TemporaryDirectory() as temporary:
                DEV.compose(temporary, (fragment,), configure=False)
                composed = (Path(temporary) / "development_defconfig").read_text().splitlines()
                self.assertTrue(ext_tools.issubset(composed))

    def test_libc_crypt_and_ram_state(self):
        fragment = (BOARD / "busybox.fragment").read_text()
        self.assertIn("# CONFIG_USE_BB_CRYPT is not set\n", fragment)
        options = (BOARD / "auth.mk").read_text()
        for option in ("--disable-log-server", "--disable-log-client", "--with-rundir=/run/sudo",
                       "--with-vardir=/run/sudo", "--with-iologdir=/run/sudo/io",
                       "--with-relaydir=/run/sudo/relay", "--enable-hashes=yescrypt,sha512crypt"):
            self.assertIn(option, options)

    @unittest.skipUnless((ROOT / "vendor/buildroot/support/scripts/mkusers").is_file(),
                         "Buildroot submodule is not initialized")
    def test_real_mkusers_preserves_locked_root_and_generates_fixed_user(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            etc = directory / "etc"
            etc.mkdir()
            (etc / "passwd").write_text("root:x:0:0:root:/root:/bin/sh\n")
            shadow = "root:*:0:0:99999:7:::\n"
            (etc / "shadow").write_text(shadow)
            (etc / "group").write_text("root:x:0:\n")
            config = directory / "config"
            config.write_text('BR2_TARGET_GENERIC_PASSWD_METHOD="sha-512"\n')
            table = directory / "users"
            table.write_text("- - sudo -1 - - - -\n" + (BOARD / "users.txt").read_text())
            subprocess.run([str(ROOT / "vendor/buildroot/support/scripts/mkusers"),
                            str(table), str(directory)], env={**os.environ, "BR2_CONFIG": str(config)},
                           check=True, capture_output=True)
            self.assertIn("muromi:x:1000:1000:Muromi:/data/home/muromi:/bin/sh\n",
                          (etc / "passwd").read_text())
            self.assertIn(shadow, (etc / "shadow").read_text())
            self.assertIn("muromi:*:", (etc / "shadow").read_text())
            self.assertRegex((etc / "group").read_text(), r"sudo:x:\d+:muromi\n")
            self.assertTrue((directory / "data/home/muromi").is_dir())


if __name__ == "__main__":
    unittest.main()
