#!/usr/bin/env python3
"""Measure full byte-copy validation versus indexed hardlink mirror materialization."""

import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("fetch_nvd", ROOT / ".github/scripts/fetch-nvd.py")
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)


def fixture_cve(cve_id):
    return {
        "id": cve_id,
        "published": "2026-01-01T00:00:00.000Z",
        "lastModified": "2026-01-02T00:00:00.000Z",
        "descriptions": [{"lang": "en", "value": "copy benchmark fixture"}],
    }


def write_fixture(root, count):
    source = root / "source"
    entries = {}
    for number in range(1, count + 1):
        row = fixture_cve(f"CVE-2026-{number:04d}")
        fetch.write_json_atomic(fetch.entry_path(source, row["id"]), row)
        entries[row["id"]] = fetch.entry_metadata(row)
    fetch.write_json_atomic(source / fetch.INDEX_FILE, {"schema": 1, "entries": dict(sorted(entries.items()))})
    return source, entries


def full_hash_copy(source, destination):
    index = json.loads((source / fetch.INDEX_FILE).read_text(encoding="utf-8"))
    entries = fetch.validate_index(index)
    files = sorted((source / "git").rglob("CVE-*.json"))
    if not files or len(files) != len(entries):
        raise ValueError("fixture file count does not match its index")
    for path in files:
        data = path.read_bytes()
        cve_id = path.stem
        if hashlib.sha256(data).hexdigest() != entries[cve_id]["sha256"]:
            raise ValueError("hash failure")
    shutil.copytree(source / "git", destination / "git", copy_function=shutil.copy2)
    return len(files)


def indexed_hardlink_copy(source, destination):
    index = json.loads((source / fetch.INDEX_FILE).read_text(encoding="utf-8"))
    entries = fetch.validate_index(index)
    fetch.linktree(source / "git", destination / "git")
    return len(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entries", type=int, default=10000)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    if args.entries < 1 or args.entries > 99999 or args.iterations < 1:
        raise ValueError("entries must be 1..99999 and iterations must be positive")
    if args.csv.exists():
        raise ValueError(f"refusing to overwrite existing CSV: {args.csv}")
    rows = []
    with tempfile.TemporaryDirectory(prefix="nvd-copy-benchmark-") as temporary:
        root = Path(temporary)
        source, expected = write_fixture(root, args.entries)
        for iteration in range(1, args.iterations + 1):
            for variant, operation in (("full-hash-copy", full_hash_copy), ("indexed-hardlink", indexed_hardlink_copy)):
                destination = root / ("destination-" + variant)
                if destination.exists():
                    shutil.rmtree(destination)
                destination.mkdir()
                start = time.perf_counter()
                count = operation(source, destination)
                elapsed = time.perf_counter() - start
                if count != len(expected):
                    raise ValueError(f"{variant} copied {count}, expected {len(expected)}")
                rows.append({
                    "run_id": f"mirror-{args.entries}-r{iteration}-{variant}",
                    "variant": variant,
                    "repeat": iteration,
                    "metric": "mirror_copy_seconds",
                    "value": f"{elapsed:.6f}",
                    "unit": "seconds",
                    "valid": "true",
                    "note": f"entries={args.entries};copied={count}",
                })
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    with args.csv.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for variant in ("full-hash-copy", "indexed-hardlink"):
        values = sorted(float(row["value"]) for row in rows if row["variant"] == variant)
        median = values[len(values) // 2]
        print(f"{variant}: min={values[0]:.6f} median={median:.6f} max={values[-1]:.6f}")


if __name__ == "__main__":
    raise SystemExit(main())
