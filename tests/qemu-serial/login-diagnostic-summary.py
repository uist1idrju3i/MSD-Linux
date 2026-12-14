#!/usr/bin/env python3
"""Summarize all login attempts, including missing and failed captures."""
import argparse
import csv
import json
from pathlib import Path


def summarize(root):
    metadata = json.loads((root / "metadata.json").read_text())
    rows = []
    for number in range(1, metadata["count"] + 1):
        run = root / f"run-{number:02d}"
        result_path = run / "result.json"
        events_path = run / "serial.log.diagnostic.json"
        process_path = run / "serial.process.json"
        if not all(p.is_file() for p in (result_path, events_path, process_path)):
            rows.append(dict(run=number, outcome="missing", elapsed_seconds="", matches=0))
            continue
        result = json.loads(result_path.read_text())
        events = json.loads(events_path.read_text())
        process = json.loads(process_path.read_text())
        matches = sum(event["kind"] == "password_match" for event in events)
        if matches:
            outcome = "password_disclosure"
        elif (result["status"] == 0 and result.get("login_completed") and
              result.get("post_login_echo_off") and process["error"] is None and
              process["qmp_quit"] and process["returncode"] == 0 and process["reaped"]):
            outcome = "login_pass"
        else:
            outcome = "other_failure"
        rows.append(dict(run=number, outcome=outcome, elapsed_seconds=result["seconds"], matches=matches))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    rows = summarize(args.root)
    with (args.root / "summary.csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["run", "outcome", "elapsed_seconds", "matches"])
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({outcome: sum(row["outcome"] == outcome for row in rows)
          for outcome in ("login_pass", "password_disclosure", "other_failure", "missing")}))


if __name__ == "__main__":
    main()
