#!/usr/bin/env python3
"""Compare independent Buildroot product outputs without modifying either input."""

import argparse
import csv
import difflib
import hashlib
import io
from pathlib import Path
import re
import stat
import tempfile
import unittest
from unittest import mock


IMAGES = ("Image", "rootfs.squashfs", "sdcard.img")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def kernel_config(path):
    values = {}
    for line in path.read_text().splitlines():
        disabled = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
        if disabled:
            key, value = disabled[1], "n"
        elif re.match(r"^CONFIG_\w+=", line):
            key, value = line.split("=", 1)
        elif not line or line.startswith("#"):
            continue
        else:
            raise ValueError(f"unrecognized kernel configuration line: {line}")
        if key in values:
            raise ValueError(f"duplicate kernel symbol: {key}")
        values[key] = value
    if not values:
        raise ValueError("empty kernel configuration")
    return [f"{key}={value}\n" for key, value in sorted(values.items())]


def target_files(root):
    if not root.is_dir():
        raise FileNotFoundError(root)
    rows = []
    for path in sorted(root.rglob("*")):
        mode = path.lstat().st_mode
        kind = ("symlink" if stat.S_ISLNK(mode) else
                "file" if stat.S_ISREG(mode) else
                "directory" if stat.S_ISDIR(mode) else "special")
        rows.append((path.relative_to(root).as_posix(), kind, oct(stat.S_IMODE(mode)),
                     str(path.lstat().st_size) if kind == "file" else "",
                     digest(path) if kind == "file" else "",
                     str(path.readlink()) if kind == "symlink" else ""))
    if not rows:
        raise ValueError("empty target tree")
    return rows


def csv_text(rows):
    stream = io.StringIO()
    csv.writer(stream, lineterminator="\n").writerows(rows)
    return stream.getvalue()


def manifest(path):
    with path.open(newline="") as stream:
        rows = list(csv.reader(stream))
    if len(rows) < 2 or not rows[0] or any(len(row) != len(rows[0]) for row in rows[1:]):
        raise ValueError(f"empty or malformed manifest: {path}")
    return csv_text([rows[0], *sorted(rows[1:])]).splitlines(keepends=True)


def collect(root):
    images = []
    for name in IMAGES:
        path = root / "images" / name
        size = path.stat().st_size
        if size <= 0:
            raise ValueError(f"empty image: {path}")
        images.append((name, size, digest(path)))
    texts = {"kernel.config": kernel_config(root / "build/linux-custom/.config"),
             "target-files.csv": csv_text([
                 ("path", "kind", "mode", "bytes", "sha256", "link_target"),
                 *target_files(root / "target")]).splitlines(keepends=True)}
    for name in ("manifest.csv", "host-manifest.csv"):
        texts[name] = manifest(root / "legal-info" / name)
    return images, texts


def compare(baseline, candidate, destination, run_id):
    if destination.exists():
        raise FileExistsError(destination)
    data = {"baseline": collect(baseline), "candidate": collect(candidate)}
    destination.mkdir()
    rows = [("run_id", "variant", "repeat", "metric", "value", "unit", "valid", "note")]
    accepted = True
    for variant, (images, texts) in data.items():
        for name, size, sha256 in images:
            valid = name != "rootfs.squashfs" or size <= 256 * 1024 * 1024
            accepted &= valid
            rows.append((run_id, variant, 1, name + "_bytes", size, "bytes", int(valid), sha256))
        for name, lines in texts.items():
            (destination / (variant + "-" + name)).write_text("".join(lines))
    (destination / "results.csv").write_text(csv_text(rows))
    for name in data["baseline"][1]:
        diff = difflib.unified_diff(data["baseline"][1][name], data["candidate"][1][name],
                                    fromfile="baseline/" + name, tofile="candidate/" + name)
        (destination / (name + ".diff")).write_text("".join(diff))
    return accepted


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def fixture(self, name):
        root = self.root / name
        for directory in ("images", "build/linux-custom", "target", "legal-info"):
            (root / directory).mkdir(parents=True)
        for image in IMAGES:
            (root / "images" / image).write_bytes(b"image")
        (root / "build/linux-custom/.config").write_text("CONFIG_A=y\n# CONFIG_B is not set\n")
        (root / "target/file").write_text("same\n")
        (root / "target/link").symlink_to("missing")
        for name in ("manifest.csv", "host-manifest.csv"):
            (root / "legal-info" / name).write_text("PACKAGE,VERSION\npkg,1\n")
        return root

    def test_identical_and_mutated_inputs(self):
        a, b = self.fixture("a"), self.fixture("b")
        self.assertTrue(compare(a, b, self.root / "aa", "aa"))
        self.assertTrue(all(not p.read_text() for p in (self.root / "aa").glob("*.diff")))
        (b / "target/file").write_text("changed\n")
        (b / "build/linux-custom/.config").write_text("CONFIG_A=y\nCONFIG_B=y\n")
        self.assertTrue(compare(a, b, self.root / "ab", "ab"))
        self.assertIn("CONFIG_B=n", (self.root / "ab/kernel.config.diff").read_text())
        self.assertTrue((self.root / "ab/target-files.csv.diff").read_text())
        with self.assertRaises(FileExistsError):
            compare(a, b, self.root / "ab", "duplicate")

    def test_empty_missing_and_malformed_inputs(self):
        a, b = self.fixture("a"), self.fixture("b")
        (b / "images/Image").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "empty image"):
            compare(a, b, self.root / "bad", "bad")
        self.assertFalse((self.root / "bad").exists())
        with self.assertRaises(FileNotFoundError):
            collect(self.root / "missing")
        path = self.root / "config"
        for content in ("", "CONFIG_A=y\nCONFIG_A=n\n", "not a configuration\n"):
            path.write_text(content)
            with self.assertRaises(ValueError):
                kernel_config(path)
        path.write_text("PACKAGE,VERSION\nwrong\n")
        with self.assertRaises(ValueError):
            manifest(path)
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaises(ValueError):
            target_files(empty)

    def test_slot_overflow_is_saved_and_rejected(self):
        data = ([("rootfs.squashfs", 256 * 1024 * 1024 + 1, "fixture")], {})
        with mock.patch(__name__ + ".collect", return_value=data):
            self.assertFalse(compare(self.root / "a", self.root / "b", self.root / "large", "large"))
        rows = list(csv.DictReader((self.root / "large/results.csv").open()))
        self.assertTrue(all(row["valid"] == "0" for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--run-id")
    args = parser.parse_args()
    if args.self_test:
        return int(not unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(ComparisonTests)).wasSuccessful())
    if not all((args.baseline, args.candidate, args.output_dir, args.run_id)):
        parser.error("--baseline, --candidate, --output-dir and --run-id are required")
    accepted = compare(args.baseline, args.candidate, args.output_dir, args.run_id)
    print(f"comparison: rootfs_slot_budget_passed={accepted} output={args.output_dir}")
    return int(not accepted)


if __name__ == "__main__":
    raise SystemExit(main())
