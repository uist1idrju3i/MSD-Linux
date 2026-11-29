#!/usr/bin/env python3
"""Measure paired post-image hooks on isolated public image copies."""

import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time


ROOT = Path(__file__).resolve().parents[4]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--baseline", required=True)
    args = parser.parse_args()
    base, output = args.base.resolve(), args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", args.baseline, "board/cardputerzero"],
                             check=True, capture_output=True).stdout
    (output / "baseline.tar").write_bytes(archive)
    source = output / "baseline"
    source.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(source, filter="data")
    hooks = {"before": source / "board/cardputerzero/post-image.sh",
             "after": ROOT / "board/cardputerzero/post-image.sh"}
    for mode in hooks:
        shutil.copytree(base / "images", output / mode,
                        ignore=shutil.ignore_patterns("sdcard.img", "boot.vfat", "bootsel.vfat", "msd-update*.tar", "*.raucb"))
    environment = dict(os.environ, BASE_DIR=str(base), TARGET_DIR=str(base / "target"),
                       HOST_DIR=str(base / "host"), PATH=f"{base}/host/bin:" + os.environ["PATH"])
    rows = []
    for number in range(1, 6):
        for mode in (("before", "after") if number % 2 else ("after", "before")):
            env = dict(environment, BINARIES_DIR=str(output / mode))
            start = time.monotonic()
            with (output / f"{number}-{mode}.log").open("w") as log:
                result = subprocess.run(["bash", str(hooks[mode])], env=env, stdout=log, stderr=subprocess.STDOUT)
            rows.append({"run": number, "mode": mode, "seconds": time.monotonic() - start,
                         "returncode": result.returncode,
                         "bytes": {path.name: path.stat().st_size for path in (output / mode).iterdir() if path.is_file()}})
            (output / "result.json").write_text(json.dumps(rows, indent=2) + "\n")
            if result.returncode:
                raise SystemExit(f"post-image failed: {number}-{mode}.log")
            print(f"post-image {number} {mode}: {rows[-1]['seconds']:.6f}s", flush=True)


if __name__ == "__main__":
    main()
