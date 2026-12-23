import shlex
import subprocess
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "board/cardputerzero/tools/check-kernel-fragment.sh"


def build_step_command(name):
    workflow = (ROOT / ".github/workflows/build.yml").read_text()
    step = workflow.split(f"      - name: {name}\n", 1)[1].split("        run: |\n", 1)[1]
    wrapper, *command = shlex.split(step.split("\n\n", 1)[0])
    if wrapper != "docker/msd-dev":
        raise ValueError(f"unexpected development image wrapper: {wrapper}")
    return command


class FragmentTest(unittest.TestCase):
    def run_check(self, fragment, config, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            f, c = Path(tmp) / "fragment", Path(tmp) / ".config"
            f.write_text(fragment)
            c.write_text(config)
            result = subprocess.run([str(CHECK), str(f), str(c)], capture_output=True, text=True)
            self.assertEqual(code, result.returncode, result.stderr)
            return result.stderr

    def test_types_and_disabled_default(self):
        config = 'CONFIG_Y=y\nCONFIG_M=m\nCONFIG_S="words with spaces"\nCONFIG_H=0x10\n'
        self.run_check(config + "# CONFIG_N is not set", config)

    def test_mismatch_and_missing_enabled(self):
        self.run_check("CONFIG_X=y\nCONFIG_M=m\n", "CONFIG_X=m\n", 1)

    def test_conflicting_duplicate(self):
        error = self.run_check("CONFIG_X=y\n# CONFIG_X is not set\n", "# CONFIG_X is not set\n", 1)
        self.assertIn("duplicate CONFIG_X=n (line 1 requested y)", error)

    def test_redundant_duplicate(self):
        self.run_check("CONFIG_X=y\nCONFIG_X=y\n", "CONFIG_X=y\n", 1)

    def test_usage_and_unreadable_input(self):
        for args in ([], ["/missing/fragment", "/missing/config"]):
            self.assertEqual(2, subprocess.run([str(CHECK), *args], capture_output=True).returncode)

    def test_repository_fragment_is_unambiguous(self):
        fragment = ROOT / "board/cardputerzero/linux.fragment"
        result = subprocess.run([str(CHECK), str(fragment), str(fragment)], capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_workflow_stops_before_image_tool_versions_on_mismatch(self):
        command = build_step_command("Check kernel fragment and image tool versions")
        tools = ("sbin/mke2fs", "bin/mksquashfs", "bin/genimage")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            fragment = work / "board/cardputerzero/linux.fragment"
            fragment.parent.mkdir(parents=True)
            (fragment.parent / "tools").symlink_to(CHECK.parent, target_is_directory=True)
            fragment.write_text("CONFIG_X=y\n")
            config = work / "output/build/linux-custom/.config"
            config.parent.mkdir(parents=True)
            for tool in tools:
                stub = work / "output/host" / tool
                stub.parent.mkdir(parents=True, exist_ok=True)
                stub.write_text(f"#!/bin/sh\necho version:{tool}\n")
                stub.chmod(0o755)
            for value, status in (("m", 1), ("y", 0)):
                with self.subTest(value=value):
                    config.write_text(f"CONFIG_X={value}\n")
                    result = subprocess.run(command, cwd=work, capture_output=True, text=True)
                    self.assertEqual(status, result.returncode, result.stderr)
                    versions = [line for line in result.stdout.splitlines() if line.startswith("version:")]
                    if status:
                        self.assertIn("expected CONFIG_X=y, got m", result.stderr)
                        self.assertEqual([], versions)
                    else:
                        self.assertEqual([f"version:{tool}" for tool in tools], versions)

    def test_workflow_stops_before_packaging_licenses_on_image_compression_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "output/legal-info").mkdir(parents=True)
            result = subprocess.run(
                build_step_command("Package artifacts"), cwd=work, capture_output=True, text=True
            )
            self.assertEqual(1, result.returncode, result.stderr)
            self.assertIn("xz: output/images/sdcard.img:", result.stderr)
            self.assertFalse((work / "output/legal-info.tar.gz").exists())


if __name__ == "__main__":
    unittest.main()
