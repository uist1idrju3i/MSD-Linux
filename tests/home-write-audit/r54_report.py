#!/usr/bin/env python3
"""Verify the fresh-account sync boundary without dropping failed trials."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics

from first_report import parse
from first_qemu import ROOT, auth_source


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def summarize(rows):
    points = {r["phase"]: r for r in rows if r["kind"] == "point" and r["phase"] != "tick"}
    events = {r["phase"]: r for r in rows if r["kind"] == "auth"}
    end = events["progress-ended"]["uptime"]
    after = [r for r in rows if r["kind"] == "point" and r["phase"] == "tick" and r["uptime"] >= end]
    first = min(after, key=lambda r: r["uptime"])
    last = points["synced-idle-ended"]
    result = {"progress_seconds": events["progress-ended"]["uptime"] - events["saving-start"]["uptime"],
              "post_progress_first": first["uptime"], "progress_ended": end}
    if result["progress_seconds"] < 0:
        raise ValueError("negative progress duration")
    for device in ("p7", "dm0"):
        if any(r[device] is None for r in after):
            raise ValueError("missing mounted device")
        result["post_progress_" + device] = max(r[device] for r in after + [last]) - first[device]
        for phase, before, stop in (
            ("pre_auth", "before-auth", "auth-pre-pause-ended"),
            ("login", "init-ended", "login-observed"),
            ("login_idle", "login-observed", "login-idle-ended"),
            ("diagnostic_sync", "login-idle-ended", "diagnostic-sync-ended"),
            ("synced_idle", "diagnostic-sync-ended", "synced-idle-ended"),
        ):
            result[phase + "_" + device] = points[stop][device] - points[before][device]
    result["commits_after"] = last["commits"] - first["commits"]
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True, action="append")
    parser.add_argument("--failed", type=Path, action="append", default=[])
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    paths = args.runs + args.control + args.failed
    if len({p.resolve() for p in paths}) != len(paths) or len({p.name for p in paths}) != len(paths):
        parser.error("duplicate run")
    if args.out.exists() or args.out.with_suffix(".json").exists():
        parser.error("output exists")
    summaries, metadata, failures = [], [], []
    for path in paths:
        status = json.loads((path / "result.json").read_text())["status"]
        inputs = json.loads((path / "inputs.json").read_text())
        control = inputs["skip_auth_sync"]
        if path not in args.failed and control != (path in args.control):
            raise ValueError("wrong control selection")
        if path in args.failed and not status:
            raise ValueError("successful trial labeled failed")
        for name, expected in inputs["sha256"].items():
            if digest(ROOT / name) != expected:
                raise ValueError("input changed: " + name)
        original = (ROOT / "package/msd-data-unlock/auth-main.c").read_text()
        if (path / "auth/auth-main.c").read_text() != auth_source(original, skip_sync=control):
            raise ValueError("auth source mismatch")
        row = dict(run_id=path.name, control=int(control), status=status)
        rows = parse((path / "guest.log").read_text(errors="replace"), status)
        if not status:
            process = json.loads((path / "guest.process.json").read_text())
            if not process["qmp_quit"] or not process["reaped"] or process["returncode"]:
                raise ValueError("unclean process")
            row.update(summarize(rows))
            for device in ("p7", "dm0"):
                expected = 336 if control else 0
                if row["post_progress_" + device] != expected:
                    failures.append(path.name + ": post-progress " + device)
                for phase in ("pre_auth", "login", "login_idle", "diagnostic_sync", "synced_idle"):
                    if row[phase + "_" + device]:
                        failures.append(path.name + ": " + phase + " " + device)
            if row["commits_after"] != int(control):
                failures.append(path.name + ": commit count")
        elif path not in args.failed:
            failures.append(path.name + ": failed trial")
        summaries.append(row)
        metadata.append(dict(run_id=path.name, inputs=inputs, raw_sha256={
            p.name: digest(p) for p in (path / "guest.log", path / "inputs.json",
                                       path / "result.json", path / "guest.process.json") if p.exists()}))
    fields = list(dict.fromkeys(k for row in summaries for k in row))
    with args.out.open("x") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(summaries)
    args.out.with_suffix(".json").write_text(json.dumps(dict(runs=metadata, failures=failures), indent=2) + "\n")
    if len(args.runs) < 3 or failures:
        raise SystemExit("R54_VERIFY=FAIL " + repr(failures))
    for row in summaries:
        print("R54_RUN " + " ".join(f"{k}={v}" for k, v in row.items()))
    median = statistics.median(r["progress_seconds"] for r in summaries if not r["control"] and not r["status"])
    control = statistics.median(r["progress_seconds"] for r in summaries if r["control"] and not r["status"])
    print(f"R54_VERIFY=PASS fixed={len(args.runs)} control={len(args.control)} rejected={len(args.failed)} hashes=matched post_progress=0 login_idle=0")
    print(f"R54_PROGRESS median={median:.3f} control={control:.3f} increase={median-control:.3f}")


if __name__ == "__main__":
    main()
