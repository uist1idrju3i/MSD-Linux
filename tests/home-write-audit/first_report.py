#!/usr/bin/env python3
"""Keep all fresh-setup observations and reject incomplete successful trials."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re

POINT = re.compile(r"T59F_POINT phase=(\S+) uptime=(\S+) p7=(\S+) dm0=(\S+) generation=(\S+) commits=(\S+)")
AUTH = re.compile(r"T59F_AUTH event=(\S+) uptime=(\S+) result=(-?\d+) pid=(\d+)")
PHASES = {"data-flow-ended", "before-auth", "auth-flow-ended", "auth-pause-ended",
          "init-ended", "login-observed", "login-idle-ended", "diagnostic-sync-ended", "synced-idle-ended"}
EVENTS = {"password-start", "password-derived", "home-done", "store-done", "before-progress-end", "progress-ended"}
FIELDS = ("run_id", "status", "kind", "phase", "uptime", "p7", "dm0", "generation", "commits", "result", "pid")


def number(value, floating=False):
    if value == "absent":
        if floating:
            raise ValueError("missing uptime")
        return None
    result = float(value) if floating else int(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError("invalid observation: " + value)
    return result


def parse(text, status):
    rows, phases, events, previous = [], set(), set(), {}
    for line in text.splitlines():
        found = POINT.search(line)
        if found:
            phase, uptime, *values = found.groups()
            row = dict(kind="point", phase=phase, uptime=number(uptime, True),
                       **dict(zip(("p7", "dm0", "generation", "commits"), map(number, values))))
            if row["p7"] is None:
                raise ValueError("missing p7")
            stream = "tick" if phase == "tick" else "boundary"
            old = previous.get(stream)
            if old:
                for key in ("uptime", "p7", "dm0", "generation", "commits"):
                    if row[key] is not None and old[key] is not None and row[key] < old[key]:
                        raise ValueError("nonmonotonic " + stream + ": " + key)
            previous[stream] = row
            if phase != "tick":
                if phase in phases:
                    raise ValueError("duplicate phase")
                phases.add(phase)
            rows.append(row)
        found = AUTH.search(line)
        if found:
            event, uptime, result, pid = found.groups()
            if event in events:
                raise ValueError("duplicate auth event")
            events.add(event)
            rows.append(dict(kind="auth", phase=event, uptime=number(uptime, True),
                             result=int(result), pid=int(pid)))
    if not status:
        if not PHASES <= phases or not EVENTS <= events or events - EVENTS - {"saving-start"} or "tick" not in previous:
            raise ValueError("incomplete successful trial")
        if any(r.get("result", 0) for r in rows):
            raise ValueError("failed auth in successful trial")
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--minimum-success", type=int, default=0)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    if args.minimum_success < 0:
        parser.error("negative minimum")
    if len({p.resolve() for p in args.runs}) != len(args.runs) or len({p.name for p in args.runs}) != len(args.runs):
        parser.error("duplicate run ID")
    if args.out.exists() or args.out.with_suffix(".json").exists():
        parser.error("output exists")
    rows, metadata = [], []
    for run in args.runs:
        result = json.loads((run / "result.json").read_text())
        status = result["status"]
        text = (run / "guest.log").read_text(errors="replace")
        data = parse(text, status)
        if not status:
            process = json.loads((run / "guest.process.json").read_text())
            if not process["qmp_quit"] or process["returncode"] != 0 or not process["reaped"]:
                raise ValueError("unclean process")
        rows.append(dict(run_id=run.name, status=status, kind="run", phase="exit"))
        rows.extend(dict(run_id=run.name, status=status, **row) for row in data)
        raw = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in [run / name for name in ("guest.log", "inputs.json", "result.json", "guest.process.json")]
               if p.exists()}
        metadata.append(dict(run_id=run.name, **result, raw_sha256=raw,
                             inputs=json.loads((run / "inputs.json").read_text())))
    with args.out.open("x") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with args.out.with_suffix(".json").open("x") as stream:
        json.dump(dict(runs=metadata), stream, indent=2)
        stream.write("\n")
    print(f"T59F_DATA runs={len(metadata)} failures={sum(bool(r['status']) for r in metadata)} rows={len(rows)}")
    if sum(not r["status"] for r in metadata) < args.minimum_success:
        raise SystemExit("insufficient successful trials; observations retained")


if __name__ == "__main__":
    main()
