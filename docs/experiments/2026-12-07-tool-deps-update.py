#!/usr/bin/env python3
"""Generate isolated logo trees, then record byte comparisons."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "output-tool-deps-update"
SUFFIXES = {".svg", ".png", ".webp", ".rgb565", ".ppm"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(stage):
    WORK.mkdir(exist_ok=True)
    target = WORK / stage
    target.mkdir(exist_ok=False)
    shutil.copytree(ROOT / "docs/logo", target / "docs/logo")
    (target / "public_html/images").mkdir(parents=True)
    subprocess.run([sys.executable, str(ROOT / "docs/logo/tools/generate.py"),
                    str(target / "docs/logo")], check=True)
    subprocess.run(["sh", str(target / "docs/logo/render.sh")], check=True)


def compare(destination):
    rows = []
    for path in sorted((WORK / "before").rglob("*")):
        if not path.is_file() or path.suffix not in SUFFIXES:
            continue
        name = path.relative_to(WORK / "before")
        after, canonical = WORK / "after" / name, ROOT / name
        rows.append({"path": str(name), "before_sha256": digest(path),
                     "after_sha256": digest(after),
                     "canonical_sha256": digest(canonical),
                     "before_bytes": path.stat().st_size,
                     "after_bytes": after.stat().st_size})
    assert rows, "empty comparison"
    assert all(r["before_sha256"] == r["after_sha256"] for r in rows)
    original = (WORK / "before" / rows[0]["path"]).read_bytes()
    changed = bytes([original[0] ^ 1]) + original[1:]
    assert hashlib.sha256(changed).hexdigest() != rows[0]["before_sha256"]
    with destination.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({"compared": len(rows), "before_after_differences": 0,
                      "canonical_differences": sum(
                          r["after_sha256"] != r["canonical_sha256"] for r in rows),
                      "mutated_byte_rejected": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["before", "after", "compare"])
    parser.add_argument("--output", type=Path, default=WORK / "comparison.csv",
                        help="new CSV path (the tracked record is not overwritten)")
    args = parser.parse_args()
    if args.mode == "compare":
        compare(args.output)
    else:
        generate(args.mode)
