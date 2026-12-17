import io
from pathlib import Path
from tempfile import TemporaryDirectory
import tarfile
import unittest
from unittest.mock import patch

from stage1_surfaces import (
    ROOTFS_METADATA_RULES, action_inventory, dpkg_status, file_inventory, go_inventory, runner_inventory,
    snapshot_errors, squashfs_inventory,
)


class Stage1SurfaceTest(unittest.TestCase):
    def test_dpkg_ignores_uninstalled_and_rejects_duplicate(self):
        installed = "Package: dep\nStatus: install ok installed\nVersion: 2\n"
        removed = "Package: old\nStatus: deinstall ok config-files\nVersion: 1\n"
        self.assertEqual(dpkg_status(f"{installed}\n{removed}"), {"dep": ("apt", "2")})
        with self.assertRaises(ValueError):
            dpkg_status(f"{installed}\n{installed}")

    def test_archive_and_squashfs_keep_link_target(self):
        with io.BytesIO() as stream:
            with tarfile.open(fileobj=stream, mode="w") as tar:
                member = tarfile.TarInfo("./opt/bin")
                member.type = tarfile.SYMTYPE
                member.linkname = "../tool"
                tar.addfile(member)
                tar.addfile(tarfile.TarInfo("./usr/file"))
            stream.seek(0)
            with tarfile.open(fileobj=stream) as tar:
                self.assertEqual(file_inventory(tar, ("opt/*",)), {"opt/bin": ("link", "../tool")})
        listing = (
            "drwxr-xr-x 0/0 256 2026-12-07 00:00 squashfs-root\n"
            "lrwxrwxrwx 0/0 7 2026-12-07 00:00 squashfs-root/opt/bin -> ../tool\n"
            "crw------- 0/0 5, 1 2026-12-07 00:00 squashfs-root/dev/console\n"
        )
        with patch("stage1_surfaces.subprocess.check_output", return_value=listing):
            self.assertEqual(squashfs_inventory(Path("image")),
                             {"opt/bin": ("link", "../tool"), "dev/console": ("c", "5:1")})

    def test_runner_keeps_tools_and_packages_but_not_environment(self):
        catalog = """## Installed Software
### Tools
- Git 1.2.3
#### Environment variables
| Name | Value |
| HOME | /home/runner |
### Java
| Version | Environment Variable |
| ------- | -------------------- |
| 25.0.5+2 | JAVA_HOME_25_X64 |
### Installed apt packages
| Name | Version |
| ---- | ------- |
| jq   | 1.8.1   |
"""
        self.assertEqual(runner_inventory(catalog),
                         {"Tools/Git 1.2.3": ("runner-tool", ""), "apt/jq": ("runner-apt", "1.8.1"),
                          "Java/JAVA_HOME_25_X64": ("runner-tool", "25.0.5+2")})

    def test_go_modules_include_main_and_dependencies_not_build_fields(self):
        text = "binary: go1.27\n\tmod\tmain\tv1\n\tdep\tlib\tv2\n\tbuild\tCGO_ENABLED=0\n"
        self.assertEqual(go_inventory(text),
                         {"Go": ("go-toolchain", "go1.27"), "main": ("go-module", "v1"),
                          "lib": ("go-module", "v2")})

    def test_action_inventory_recurses_and_requires_bundle(self):
        outer = "org/wrapper"
        child = f"org/child@{'a' * 40}"
        with TemporaryDirectory() as directory:
            inputs = Path(directory)
            (inputs / f"org-wrapper@{'b' * 40}.yml").write_text(
                f"runs:\n  using: composite\n  steps:\n    - uses: {child}\n")
            (inputs / f"org-child@{'a' * 40}.yml").write_text(
                "runs:\n  using: node24\n  main: dist/index.js\n")
            with patch("stage1_surfaces.ci_inventory", return_value={outer: ("action", "b" * 40)}):
                with self.assertRaises(FileNotFoundError):
                    action_inventory(inputs, inputs)
                (inputs / f"org-child@{'a' * 40}:main.js").write_bytes(b"")
                rows = action_inventory(inputs, inputs)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[f"{child}:main"][0], "node24")
            self.assertIn("dist/index.js sha256:", rows[f"{child}:main"][1])

    def test_snapshot_requires_every_entry_and_a_valid_decision(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.tsv"
            path.write_text("old\tfile\t\tkeep\nbad\tfile\t\tnot-found\n"
                            "type\tfile\t\tkeep\ndup\tfile\t\tkeep\ndup\tfile\t\tkeep\n")
            rows = {"bad": ("file", ""), "new": ("file", ""), "type": ("link", "x"), "dup": ("file", "")}
            self.assertEqual(snapshot_errors(rows, path, {"keep"}), {
                "missing": ["new"], "extra": ["old"], "duplicate": ["dup"], "invalid": ["bad", "type"],
            })

    def test_rootfs_metadata_rejects_existing_but_wrong_adoption_rules(self):
        categories = {
            "etc/issue": "rootfs-os-identification",
            "etc/os-release": "rootfs-os-identification",
            "usr/lib/os-release": "rootfs-os-identification",
            "usr/lib/msd/version": "rootfs-update-version",
            "usr/lib/rauc/ca.pem": "rootfs-rauc-trust",
            "usr/lib/rauc/key-origin": "rootfs-rauc-trust",
            "usr/lib/libexample.so": "rootfs-library",
        }
        rows = dict.fromkeys(categories, ("file", ""))
        rules = set(categories.values())
        with TemporaryDirectory() as directory:
            path = Path(directory) / "rootfs-product.tsv"
            path.write_text("".join(f"{name}\tfile\t\t{rule}\n" for name, rule in categories.items()))
            self.assertEqual(snapshot_errors(rows, path, rules, ROOTFS_METADATA_RULES)["invalid"], [])
            path.write_text(path.read_text()
                            .replace("usr/lib/rauc/ca.pem\tfile\t\trootfs-rauc-trust",
                                     "usr/lib/rauc/ca.pem\tfile\t\trootfs-library")
                            .replace("usr/lib/libexample.so\tfile\t\trootfs-library",
                                     "usr/lib/libexample.so\tfile\t\trootfs-rauc-trust"))
            self.assertEqual(snapshot_errors(rows, path, rules, ROOTFS_METADATA_RULES)["invalid"],
                             ["usr/lib/libexample.so", "usr/lib/rauc/ca.pem"])
