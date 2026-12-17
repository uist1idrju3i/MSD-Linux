import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import stage1_inventory as inventory


class Stage1InventoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def fixture(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_profiles_distinguish_added_changed_and_structure(self):
        records = {
            "lib": {"type": "target", "version": "2", "dependencies": [],
                    "package_dir": "package/lib", "downloads": [{"source": "lib-2.tar.xz"}]},
            "host-local": {"type": "host", "version": "1", "dependencies": [],
                           "package_dir": "/work/package/local"},
            "virtual-lib": {"type": "target", "virtual": True, "dependencies": ["lib"],
                            "package_dir": "package/virtual-lib"},
            "rootfs-example": {"type": "rootfs", "dependencies": ["host-local"]},
        }
        product = self.fixture("product.json", json.dumps(records))
        development = self.fixture("development.json", json.dumps({
            **records, "dev-only": {"type": "target", "version": "1", "dependencies": [],
                                    "package_dir": "/work/package/dev-only"},
        }))
        apt = self.fixture("apt.tsv", "base\t1\n")
        old = self.fixture("old.csv", "component,show_info_version\nlib,1\nremoved,1\n")
        old_apt = self.fixture("old-apt.csv", "package,version\nbase:amd64,1\n")
        result = subprocess.check_output(
            [sys.executable, str(Path(inventory.__file__)), "--product", str(product),
             "--development", str(development), "--apt", str(apt),
             "--legacy-buildroot", str(old), "--legacy-apt", str(old_apt)],
            text=True,
        )
        rows = {(r["domain"], r["component"]): r for r in csv.DictReader(result.splitlines())}
        self.assertEqual(rows["product", "lib"]["delta"], "version-changed")
        self.assertEqual(rows["product", "lib"]["source_archives"], "lib-2.tar.xz")
        self.assertEqual(rows["product", "removed"]["delta"], "removed")
        self.assertEqual(rows["product", "rootfs-example"]["delta"], "structural")
        self.assertEqual(rows["product", "virtual-lib"]["dependencies"], "lib")
        self.assertEqual(rows["product", "host-local"]["source"], "package/local")
        self.assertEqual(rows["oci-final-amd64", "base"]["delta"], "same-version")
        self.assertEqual(rows["development", "dev-only"]["delta"], "added")
        self.assertNotIn(("product", "dev-only"), rows)

    def test_custom_version_alone_cannot_establish_unchanged_source(self):
        rows = list(inventory.compare("product", {
            "linux": ("target", "custom", "vendor/buildroot/linux", "kernel.tar.gz", ""),
        }, {"linux": "custom"}))
        self.assertEqual(rows[0][-1], "version-not-comparable")

    def test_rejects_incomplete_populations(self):
        broken = self.fixture("bad.json", '{"pkg":{"type":"target","dependencies":["missing"]}}')
        with self.assertRaisesRegex(ValueError, "unknown dependencies for pkg: missing"):
            inventory.buildroot_inventory(broken)
        with self.assertRaisesRegex(ValueError, "empty or invalid show-info input"):
            inventory.buildroot_inventory(self.fixture("empty.json", "{}"))
        with self.assertRaisesRegex(ValueError, "duplicate or incomplete APT record"):
            inventory.apt_inventory(self.fixture("bad.tsv", "pkg\t1\npkg\t2\n"))

    def test_adoption_table_detects_population_and_review_drift(self):
        header = ",".join(inventory.ADOPTION_FIELDS) + "\n"
        valid = "pkg,target,1,alternative,build,runtime,reason,evidence\n"
        selected = {"pkg": ("target", "1")}
        table = self.fixture("adoption.csv", header + valid)
        self.assertEqual(inventory.adoption_errors(selected, table), {
            "missing": [], "extra": [], "duplicate": [], "invalid": [],
        })
        table = self.fixture("adoption.csv", header + valid * 2 +
                             "other,target,1,,build,runtime,reason,evidence\n")
        self.assertEqual(inventory.adoption_errors({
            "pkg": ("target", "2"), "missing": ("target", "1"),
        }, table), {
            "missing": ["missing"], "extra": ["other"], "duplicate": ["pkg"],
            "invalid": ["other", "pkg"],
        })

    def test_current_ci_entrypoints_match_review(self):
        selected = inventory.ci_inventory(inventory.ROOT)
        table = Path(inventory.__file__).with_name("stage1-ci.csv")
        self.assertEqual(inventory.adoption_errors(selected, table), {
            "missing": [], "extra": [], "duplicate": [], "invalid": [],
        })
