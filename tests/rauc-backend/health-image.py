#!/usr/bin/env python3
"""Execute the documented image-selection recipe against local command stubs."""

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
DOCUMENT = ROOT / "docs/experiments/2026-11-30-health-progress-stop.md"


class ImageRecipe(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.record = self.root / "invocation.json"
        self.inspected = self.root / "inspected"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.executable("git", "print('fixture-head')\n")
        self.executable("docker", '''import os,pathlib,sys
assert sys.argv[1:3] == ['image', 'inspect']
image = sys.argv[3]
images = {'msd-dev:local': 'sha256:default', 'custom:test': 'sha256:custom',
          'sha256:custom': 'sha256:custom'}
pathlib.Path(os.environ['IMAGE_INSPECTED']).write_text(image)
if image not in images:
    raise SystemExit(3)
print(images[image])
''')
        self.executable("msd-dev", '''import json,os,pathlib,sys
pathlib.Path(os.environ['IMAGE_RECORD']).write_text(json.dumps({
    'image': os.environ.get('MSD_DEV_IMAGE', 'msd-dev:local'), 'args': sys.argv[1:]}))
''')

    def executable(self, name, source):
        path = self.bin / name
        path.write_text("#!/usr/bin/env python3\n" + source)
        path.chmod(0o755)

    def execute(self, selected):
        snippets = [body for body in re.findall(r"```sh\n(.*?)\n```", DOCUMENT.read_text(), re.S)
                    if "2026-11-30-health-progress-stop/run.py" in body]
        self.assertEqual(len(snippets), 1)
        command = snippets[0].replace("docker/msd-dev", shlex.quote(str(self.bin / "msd-dev")))
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}",
               "IMAGE_RECORD": str(self.record), "IMAGE_INSPECTED": str(self.inspected)}
        env.pop("MSD_DEV_IMAGE", None)
        if selected is not None:
            env["MSD_DEV_IMAGE"] = selected
        return subprocess.run(["/bin/sh", "-eu", "-c", command], cwd=self.root, env=env,
                              capture_output=True, text=True, timeout=5)

    def assert_image(self, selected, expected):
        result = self.execute(selected)
        self.assertEqual(result.returncode, 0, result.stderr)
        invocation = json.loads(self.record.read_text())
        args = invocation["args"]
        self.assertEqual(args[args.index("--image-id") + 1], expected, invocation)
        self.assertEqual(invocation["image"], expected)
        self.assertEqual(self.inspected.read_text(), selected or "msd-dev:local")

    def test_custom_image(self):
        self.assert_image("custom:test", "sha256:custom")

    def test_default_image(self):
        self.assert_image(None, "sha256:default")

    def test_already_pinned_image(self):
        self.assert_image("sha256:custom", "sha256:custom")

    def test_missing_image_stops_before_a_trial(self):
        result = self.execute("missing:test")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists())


if __name__ == "__main__":
    unittest.main()
