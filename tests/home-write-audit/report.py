#!/usr/bin/env python3
"""Keep failed trials and distinguish natural observations from forced sync."""
import argparse
import csv
import json
import math
from pathlib import Path
import re

POINT = re.compile(r"T59_POINT phase=([\w-]+) state=(raw|done) uptime=([\d.]+) p7=(\d+) dm0=(\d+) history=(absent|\d+)\r?$", re.M)
SAMPLE = re.compile(r"T59_SAMPLE phase=([\w-]+) uptime=([\d.]+) p7=(\d+) dm0=(\d+) history=(absent|\d+)\r?$", re.M)
FIELDS = ("run_id", "status", "kind", "phase", "state", "uptime", "p7", "dm0", "history", "delta_p7", "delta_dm0")


def parse(text, status, repeats):
    rows, previous, last, active, seen = [], None, None, None, set()
    for phase, state, uptime, p7, dm0, history in POINT.findall(text):
        row = dict(kind="point", phase=phase, state=state, uptime=float(uptime),
                   p7=int(p7), dm0=int(dm0), history=history, delta_p7="", delta_dm0="")
        if not math.isfinite(row["uptime"]):
            raise ValueError("non-finite uptime")
        if (phase, state) in seen:
            raise ValueError("duplicate point")
        seen.add((phase, state))
        if last and any(row[k] < last[k] for k in ("uptime", "p7", "dm0")):
            raise ValueError("non-monotonic counter")
        if previous:
            row.update(delta_p7=row["p7"] - previous["p7"], delta_dm0=row["dm0"] - previous["dm0"])
        if state == "raw":
            if active is not None:
                raise ValueError("missing sync observation")
            active = phase
        elif active != phase:
            raise ValueError("unpaired sync observation")
        else:
            previous, active = row, None
        rows.append(row)
        last = row
    for phase, uptime, p7, dm0, history in SAMPLE.findall(text):
        rows.append(dict(kind="sample", phase=phase, state="", uptime=float(uptime),
                         p7=int(p7), dm0=int(dm0), history=history, delta_p7="", delta_dm0=""))
    if not status:
        if active is not None:
            raise ValueError("unfinished point")
        required = {"baseline", "positive", "cleanup", "bootstrap", "exit-bootstrap", "exit-ram-final"}
        for i in range(repeats + 1):
            label = f"{'ram' if i == repeats else 'default'}-{i}"
            required.update(f"{p}-{label}" for p in ("login", "idle", "commands", "sudo", "less", "substitution"))
            if i < repeats:
                required.add("exit-" + label)
        if {p for p, s in seen if s == "done"} != required:
            raise ValueError("missing phases")
        positive = next(r for r in rows if r["kind"] == "point" and r["phase"] == "positive" and r["state"] == "done")
        if any(positive[k] <= 0 for k in ("delta_p7", "delta_dm0")):
            raise ValueError("positive control did not write")
        if not any(r["kind"] == "sample" for r in rows):
            raise ValueError("missing timing samples")
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    result = json.loads((args.run / "result.json").read_text())
    metadata = json.loads((args.run / "inputs.json").read_text())
    rows = parse((args.run / "guest.log").read_text(), result["status"], metadata["repeats"])
    rows.insert(0, dict(kind="run", phase="exit", state="failed" if result["status"] else "complete"))
    with args.csv.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(dict(run_id=args.run.name, status=result["status"], **row) for row in rows)
    print(f"T59_DATA status={result['status']} rows={len(rows)}")


if __name__ == "__main__":
    main()
