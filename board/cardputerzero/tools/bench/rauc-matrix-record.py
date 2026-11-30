#!/usr/bin/env python3
"""Export public matrix values and excerpts without copying disks or secrets."""

import argparse
import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import tempfile


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("matrix_record_meter", HERE / "rauc-streaming-qemu.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def load(path):
    return json.loads(path.read_text())


def finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite raw value")
    if isinstance(value, dict):
        for item in value.values():
            finite(item)
    if isinstance(value, list):
        for item in value:
            finite(item)


def optional_load(path, default=None):
    return load(path) if path.exists() else default


def write_record(source, output, driver_log=None):
    rows = optional_load(source / "matrix/rows.json", [])
    finite(rows)
    M.summarize(rows)
    retry = source / "readback-retry/cancel-readback-2/result.json"
    retry_rows = [dict(load(retry), run_id="cancel-readback-2")] if retry.exists() else []
    finite(retry_rows)
    metadata = {name: optional_load(source / filename) for name, filename in (
        ("session", "session.json"), ("preparation", "preparation.json"),
        ("completion", "matrix/completion.json"), ("fixtures", "fixtures/fixtures.json"),
        ("indexes", "fixtures/indexes.json"), ("seed", "seed/seed.json"))}
    if (source / "termination.json").exists():
        metadata["termination"] = load(source / "termination.json")
    if retry_rows:
        metadata["retry_fixtures"] = load(source / "readback-retry/fixtures/fixtures.json")
        metadata["retry_seed"] = load(source / "readback-retry/seed/seed.json")
    plan = {f"{v}-{n}" for n in range(1, 6) for v in M.NORMAL}
    plan.update(f"{v}-1" for v in M.FAULTS)
    metadata["missing_run_ids"] = sorted(plan - {row["run_id"] for row in rows})
    if metadata["missing_run_ids"]:
        metadata["unstarted_status"] = "unstarted / 未実施"
    output.mkdir(exist_ok=False)
    M.save_rows(output, rows)
    with (output / "results.csv").open(newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        metrics = {item["metric"] for item in reader} | {"wall_seconds"}
    with (output / "results.csv").open("a", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        for run_id in metadata["missing_run_ids"]:
            variant, repeat = run_id.rsplit("-", 1)
            writer.writerow(dict(run_id=run_id, variant=variant, repeat=repeat,
                                 metric="completed", value=0, unit="flag", valid=0,
                                 note=metadata["unstarted_status"]))
        for row in rows + retry_rows:
            for metric in sorted(metrics if row in retry_rows else {"wall_seconds"}):
                if metric not in row:
                    continue
                writer.writerow(dict(run_id=row["run_id"], variant=row["variant"],
                    repeat=row["run_id"].rsplit("-", 1)[1], metric=metric, value=row[metric],
                    unit="s" if metric.endswith("seconds") else "bytes", valid=int(row["status"] == "passed"),
                    note=f"status={row['status']}; evidence={row.get('evidence_dir', '')}; {row.get('error', '')}"))
    with (output / "results.csv").open(newline="") as stream:
        values = list(csv.DictReader(stream))
    with (output / "results.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(dict(item, note=item["note"].rstrip()) for item in values)
    M.record(output / "metadata.json", metadata)
    M.record(output / "retry-rows.json", retry_rows)
    logs, diagnostics, excerpts = {}, {}, []
    selected = re.compile(r"^(MSD_(?:UPDATE_RC|RUN_RC|PRIMARY|LOCK|RESOURCES|CANCEL|TRYBOOT_REQUEST)=|trying=|version=)|"
                          r"access stats for (?:active_slot|target_slot|zero chunk)|Cancellation pending|"
                          r"cancelled at a safe boundary|Check the error above and retry explicitly")
    paths = [source / "seed/seed.txt"]
    for row in rows + retry_rows:
        directory = (source / "readback-retry/cancel-readback-2" if row["run_id"] == "cancel-readback-2"
                     else source / "matrix" / row["run_id"])
        transcript = directory / "update.txt"
        text = transcript.read_text() if transcript.exists() else ""
        excerpts.append(f"[{row['run_id']}; status={row['status']}]\n" + "\n".join(
            line for line in text.splitlines() if selected.search(line)))
        if row["status"] != "passed":
            try:
                M.validate(text, row["variant"], row.get("fault_counts", {}),
                           optional_load(directory / "http.json", []))
            except ValueError as error:
                diagnostics[row["run_id"]] = str(error)
        paths.extend(directory / name for name in (
            "update.txt", "serial.log", "http.json", "precondition.txt", "precondition-http.json",
            "result.json", "driver-observed.json", "serial.process.json", "boot.json"))
    paths.extend((source / "readback-retry-driver.log", source / "readback-retry/seed/seed.txt"))
    for directory in (source / "seed", source / "readback-retry/seed"):
        paths.extend(directory / name for name in ("serial.log", "serial.process.json", "boot.json"))
    for path in paths:
        if not path.exists():
            continue
        data = path.read_bytes()
        name = str(path.relative_to(source)) if path.is_relative_to(source) else str(path.relative_to(source.parent))
        logs[name] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    if driver_log is not None:
        data = driver_log.read_bytes()
        logs["driver.log"] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    events = optional_load(source / "matrix/429-1/http.json", [])
    keys = ("seconds", "mode", "path", "range", "status", "complete", "fault_applied", "retry_after",
            "response_headers_end_seconds", "response_end_seconds", "body_bytes")
    with (output / "429-timing.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, ("event_index",) + keys, lineterminator="\n")
        writer.writeheader()
        writer.writerows(dict(event_index=n, **{key: item.get(key) for key in keys})
                         for n, item in enumerate(events))
    M.record(output / "logs.json", logs)
    M.record(output / "diagnostics.json", diagnostics)
    (output / "runs.excerpt.txt").write_text("\n\n".join(excerpts) + "\n")
    control = source / "seed/seed.txt"
    (output / "seed-control.txt").write_text("\n".join(
        line.rstrip() for line in (control.read_text() if control.exists() else "").splitlines()) + "\n")
    print(f"Exported: {len(rows)} matrix trials; {len(retry_rows)} retry; {len(logs)} log hashes")


def export(source, output, driver_log=None):
    if not source.is_dir():
        raise ValueError("source directory does not exist")
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(prefix=f".{output.name}-", dir=output.parent) as temporary:
        staged = Path(temporary) / "record"
        write_record(source, staged, driver_log)
        staged.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--driver-log", type=Path)
    args = parser.parse_args()
    export(args.source.resolve(), args.output_dir.resolve(), args.driver_log)


if __name__ == "__main__":
    main()
