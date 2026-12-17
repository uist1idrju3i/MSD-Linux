import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from stage2_inventory import (
    compare, extract_rootfs, linked_elfs, map_elf, no_duplicate_keys, overlay_evidence,
    package_trace, summarize, trace_inventory,
)
from stage2_trace import command_kind, trace_execs


class TraceTests(unittest.TestCase):
    def test_waf_configure_direct_and_python_but_not_build(self):
        self.assertEqual(command_kind("./waf", ["./waf", "configure"]), "configure")
        self.assertEqual(command_kind("/out/host/bin/python3", ["python3", "./waf", "configure"]), "configure")
        self.assertIsNone(command_kind("/out/host/bin/python3", ["python3", "./waf", "build"]))

    def test_unfinished_fork_uses_parent_directory_at_fork(self):
        lines = [
            '10  1.000000 chdir("/output/build/openssl") = 0\n',
            '10  1.000001 vfork( <unfinished ...>\n',
            '11  1.000002 execve("./configure", ["./configure", "--flag=a b"], 0xff <unfinished ...>\n',
            '10  1.000003 <... vfork resumed>) = 11\n',
            '10  1.000004 chdir("/other") = 0\n',
            '11  1.000005 <... execve resumed>) = 0\n',
            '11  1.000006 execve("/bin/false", ["false"], 0xff) = -1 ENOENT\n',
        ]
        self.assertEqual(list(trace_execs(lines, "/")), [
            (3, 11, "/output/build/openssl", "./configure", ["./configure", "--flag=a b"], None),
        ])

    def test_truncated_argv_is_not_silently_counted(self):
        lines = ['10  1.000000 execve("/bin/cc", ["cc", "a"..., ...], 0xff) = 0\n']
        with self.assertRaisesRegex(ValueError, "truncated"):
            list(trace_execs(lines, "/"))

    def test_wrapper_with_ccache_and_absolute_package_argument(self):
        lines = [
            '10  1.000000 execve("/out/host/bin/aarch64-linux-gcc", '
            '["gcc", "/out/build/app/a.c", "-o", "/out/build/app/a"], 0xff) = 0\n',
            '10  1.000001 execve("/out/host/bin/ccache", ["ccache"], 0xff) = 0\n',
            '10  1.000002 execve("/out/host/opt/ext-toolchain/bin/aarch64-linux-gcc.br_real", '
            '["gcc", "--sysroot=/out/sysroot", "/out/build/app/a.c", "-o", "/out/build/app/a"], 0xff) = 0\n',
        ]
        domains, outputs, _ = trace_inventory(lines, "/work", "/out", {"app": ("app", "target")})
        wrapper = domains["target-wrapper"]["1"]
        self.assertEqual(wrapper["sdk_exec_line"], "3")
        self.assertIn("--sysroot=/out/sysroot", wrapper["sdk"]["argv"])
        self.assertNotIn("--sysroot=/out/sysroot", wrapper["caller"]["argv"])
        self.assertEqual(package_trace(domains)["app"]["target-wrapper"], 1)
        self.assertEqual(outputs["/out/build/app/a"]["aarch64-linux-gcc.br_real"], ["target-link", "3"])

    def test_host_compiler_in_target_kernel_package_is_host_compile(self):
        lines = [
            '10  1.000000 chdir("/out/build/linux-custom") = 0\n',
            '10  1.000001 execve("/usr/bin/gcc", ["gcc", "-c", "scripts/tools.c"], 0xff) = 0\n',
        ]
        domains, _, _ = trace_inventory(lines, "/work", "/out", {"linux-custom": ("linux", "target")})
        self.assertEqual(domains["host-compile"]["2"]["package_scope"], "target")
        self.assertNotIn("target-compile", domains)


class MappingTests(unittest.TestCase):
    def test_overlay_matches_preprocessor_dtc_and_artifact(self):
        lines = [
            '10  1.000000 execve("/usr/bin/gcc", '
            '["gcc", "-E", "/out/build/board/a.dts", "-o", "/out/build/board/a.tmp"], 0xff) = 0\n',
            '10  1.000001 execve("/out/host/bin/dtc", '
            '["dtc", "-o", "/out/images/overlays/a.dtbo", "/out/build/board/a.tmp"], 0xff) = 0\n',
        ]
        domains, _, _ = trace_inventory(lines, "/work", "/out", {"board": ("board", "target")})
        domains["artifacts"] = {"overlays/a.dtbo": "abc"}
        self.assertEqual(overlay_evidence(domains, "/out"), (
            {"overlays/a.dtbo": {"sha256": "abc", "dtc": "2", "preprocess": "1"}}, [],
        ))
        domains["target-dts-preprocess"].clear()
        self.assertEqual(overlay_evidence(domains, "/out"), ({}, ["overlay evidence:overlays/a.dtbo"]))

    def test_driver_assembly_in_tmp_keeps_package_and_elf_link(self):
        lines = [
            '10  1.000000 execve("/out/host/opt/ext-toolchain/bin/aarch64-linux-gcc.br_real", '
            '["gcc", "/out/build/app/a.c", "-o", "/out/build/app/a"], 0xff) = 0\n',
            '10  1.000001 vfork() = 11\n',
            '11  1.000002 execve("/out/host/opt/ext-toolchain/bin/aarch64-linux-as", '
            '["as", "-o", "/tmp/a.o", "/tmp/a.s"], 0xff) = 0\n',
            '10  1.000003 execve("/usr/bin/install", '
            '["install", "-D", "/out/build/app/a", "/out/target/bin/a"], 0xff) = 0\n',
        ]
        domains, link, objects = trace_inventory(lines, "/work", "/out", {"app": ("app", "target")})
        self.assertEqual(domains["target-compile"]["3"]["package"], "app")
        with TemporaryDirectory() as directory:
            tree = Path(directory)
            binary = tree / "build/app/a"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"\x7fELF")
            with patch("stage2_inventory.elf_info", return_value={"build_id": "ab"}):
                result = linked_elfs(tree, "/out", domains, link, objects, "readelf")
        self.assertEqual(result[("id", "ab")][0]["compile_candidates"], [("target-compile", "3")])
        mapped = map_elf("bin/a", {"build_id": "", "elf_sha256": "cd"}, {"app"}, result, {}, {})
        self.assertEqual(mapped["method"], "install-source")
        self.assertEqual(mapped["outputs"][0]["install"], "4")
        self.assertEqual(mapped["outputs"][0]["compile_candidates"], [("target-compile", "3")])

    def test_rootless_extraction_only_accepts_ownership_failure(self):
        ownership_error = "set_attributes: failed to change uid and gids on /out/var/www, because Operation not permitted"
        with patch("stage2_inventory.subprocess.run") as run:
            run.return_value.returncode = 2
            run.return_value.stderr = ownership_error + "\n"
            extract_rootfs("rootfs.squashfs", "/out")
            run.return_value.stderr += "write_file: failed\n"
            with self.assertRaisesRegex(ValueError, "write_file: failed"):
                extract_rootfs("rootfs.squashfs", "/out")

    def test_link_output_references_earlier_direct_object_compile(self):
        rows = {"target-link": {"10": {"cwd": "/out/build/app", "argv": ["ld", "a.o", "b.o", "lib.a"]}}}
        link = {"/out/build/app/a": {"ld": ["target-link", "10"]}}
        objects = {
            "/out/build/app/a.o": {"gcc": ["target-compile", "9"]},
            "/out/build/app/b.o": {"gcc": ["target-compile", "11"]},
        }
        with TemporaryDirectory() as directory:
            tree = Path(directory)
            binary = tree / "build/app/a"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"\x7fELF")
            with patch("stage2_inventory.elf_info", return_value={"build_id": "ab"}):
                result = linked_elfs(tree, "/out", rows, link, objects, "readelf")
        self.assertEqual(result[("id", "ab")][0]["compile_candidates"], [("target-compile", "9")])

    def test_same_module_name_does_not_match_a_different_build_id(self):
        modules = {("foo.ko", "ab"): [{"path": "build/linux/foo.ko", "cmd": "build/linux/.foo.ko.cmd"}]}
        self.assertIsNone(map_elf("lib/foo.ko.xz", {"build_id": "cd"}, {"linux"}, {}, modules, {}))
        self.assertEqual(map_elf("lib/foo.ko.xz", {"build_id": "ab"}, {"linux"}, {}, modules, {})["method"],
                         "kernel-build-id")

    def test_distinguishes_install_attribution_from_link_evidence(self):
        record = {"build_id": "ab", "elf_sha256": "cd"}
        self.assertIsNone(map_elf("bin/a", record, {"a", "b"}, {}, {}, {}))
        self.assertEqual(map_elf("bin/a", record, {"a"}, {}, {}, {"a": {"target-compile": 5}}), {
            "method": "package-install", "package": "a", "package_domains": ["target-compile"],
        })
        evidence = {("id", "ab"): [{"path": "build/a/a", "commands": [["target-link", "3"]]}]}
        self.assertEqual(map_elf("bin/a", record, {"a"}, evidence, {}, {})["method"], "build-id")

    def test_summary_detects_missing_extra_and_changed_values(self):
        expected = summarize({"a": {"file": "old"}, "b": {"file": "same"}})
        actual = summarize({"a": {"file": "new"}, "c": {"file": "same"}})
        self.assertEqual(compare(actual, expected), {"missing": ["b"], "extra": ["c"], "invalid": ["a"]})

    def test_summary_rejects_duplicate_keys(self):
        with self.assertRaisesRegex(ValueError, "duplicate JSON key: count"):
            json.loads('{"count": 1, "count": 2}', object_pairs_hook=no_duplicate_keys)


if __name__ == "__main__":
    unittest.main()
