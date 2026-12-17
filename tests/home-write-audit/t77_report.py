#!/usr/bin/env python3
"""Retain every terminal-retry trial and verify its write boundaries."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics

from first_qemu import ROOT
from first_report import parse
from r54_report import summarize


DELTAS = tuple(phase + "_" + device for phase in
    ("post_progress", "pre_auth", "login", "login_idle", "diagnostic_sync", "synced_idle")
    for device in ("p7", "dm0")) + ("commits_after",)


def check(row, process):
    if not row or row.get("status") != 0:
        raise ValueError("failed or missing trial")
    if not process.get("reaped") or not process.get("qmp_quit") or process.get("returncode") != 0:
        raise ValueError("QEMU not cleanly reaped")
    if process.get("fallback") or process.get("error") or process.get("interrupted") is not None:
        raise ValueError("host process error")
    if any(row.get(key) != 0 for key in DELTAS):
        raise ValueError("write outside progress or missing counter")
    expected = int(row["inject_write_eagain"])
    if row["injected"] != expected or row["retry_success"] != expected:
        raise ValueError("injection/retry mismatch")
    if row["tty_observer"] and not row.get("scan_zero"):
        raise ValueError("write during read-only scan")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    if len({p.resolve() for p in args.runs}) != len(args.runs) or len({p.name for p in args.runs}) != len(args.runs):
        parser.error("duplicate trial")
    if args.out.exists() or args.out.with_suffix(".json").exists():
        parser.error("output exists")
    rows, records = [], []
    for path in args.runs:
        result = json.loads((path / "result.json").read_text())
        inputs = json.loads((path / "inputs.json").read_text())
        process = json.loads((path / "guest.process.json").read_text())
        text = (path / "guest.log").read_text(errors="replace")
        row = dict(run_id=path.name, status=result["status"], seconds=result["seconds"],
            tty_observer=inputs["tty_observer"], inject_write_eagain=inputs["inject_write_eagain"],
            injected=text.count("T77_INJECT write=-1 errno=11"),
            retry_success=text.count("T77_RETRY_SUCCESS"), scan_zero=None, error="")
        try:
            for name, expected in inputs["sha256"].items():
                if digest(ROOT / name) != expected:
                    raise ValueError("input changed: " + name)
            parsed = parse(text, result["status"])
            if inputs["tty_observer"]:
                stop = text.index("Checking empty data region: 536870912/536870912")
                before = parse(text[:stop], 1)
                scan = [p for p in before if p["kind"] == "point" and p["phase"] == "tick"]
                row["scan_zero"] = bool(scan) and all(p["p7"] == 0 and p["dm0"] is None for p in scan)
            if result["status"] == 0:
                row.update(summarize(parsed))
            check(row, process)
        except (ValueError, KeyError) as error:
            row["error"] = str(error)
        rows.append(row)
        records.append(dict(run_id=path.name, process=process, sha256={
            name: digest(path / name) for name in ("guest.log", "inputs.json", "result.json", "guest.process.json")}))
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with args.out.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    groups = {}
    for tty in (True, False):
        group = [r for r in rows if r["tty_observer"] == tty]
        times = [r["seconds"] for r in group if not r["error"]]
        groups["tty" if tty else "ram"] = dict(runs=len(group),
            failures=sum(bool(r["error"]) for r in group),
            seconds=dict(min=min(times), median=statistics.median(times), max=max(times)) if times else None)
    args.out.with_suffix(".json").write_text(json.dumps(dict(groups=groups, rows=rows, records=records), indent=2) + "\n")
    print("T77_FIXED_DATA", json.dumps(groups), flush=True)
    raise SystemExit(int(any(r["error"] for r in rows)))


if __name__ == "__main__":
    main()
