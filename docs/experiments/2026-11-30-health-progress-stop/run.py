#!/usr/bin/env python3
"""Repeat init-script host tests under CPU load and preserve wait diagnostics."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import statistics
import subprocess
import sys
import threading
import time


ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("process_scope", ROOT / "tests/process_scope.py")
scope_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope_module)


def text(path):
    try:
        return path.read_text(errors="replace")
    except OSError as error:
        return f"{type(error).__name__}: {error}"


def snapshot(pid, target):
    result = {}
    for current in scope_module.process_tree(pid):
        proc = Path("/proc") / str(current)
        row = {name: text(proc / name) for name in ("stat", "status", "wchan", "stack", "syscall")}
        row["cmdline"] = text(proc / "cmdline").replace("\0", " ")
        row["fds"] = {}
        try:
            for fd in (proc / "fd").iterdir():
                try:
                    row["fds"][fd.name] = {"target": os.readlink(fd),
                                           "info": text(proc / "fdinfo" / fd.name)}
                except OSError:
                    pass
        except OSError:
            pass
        for word in row["cmdline"].split():
            if word.startswith("/tmp/") and word.endswith("/S99msd-health"):
                directory = Path(word).parent
                row["fixture"] = {name: text(directory / name) for name in
                                  ("commands.log", "rauc-run/health.log", "S99msd-health", "bin/stub")}
        result[str(current)] = row
    target.write_text(json.dumps(result, indent=2) + "\n")
    return result


def trial(index, args, stopped):
    start = time.monotonic()
    row = {"trial": index, "status": "unstarted", "exit_code": 130, "seconds": 0, "snapshots": 0}
    if stopped.is_set():
        return row
    target = args.output_dir / f"trial-{index:03d}"
    deadline = start + args.deadline
    next_snapshot = start + args.snapshot_interval
    with target.with_suffix(".log").open("w") as log:
        try:
            with scope_module.ProcessScope(args.command, cwd=args.root, stdout=log,
                                           stderr=subprocess.STDOUT,
                                           report=target.with_suffix(".processes.json")) as scope:
                process = scope.process
                while True:
                    now = time.monotonic()
                    if stopped.is_set() or now >= deadline:
                        row["status"] = "interrupted" if stopped.is_set() else "timeout"
                        row["exit_code"] = 130 if stopped.is_set() else 124
                        row["snapshots"] += 1
                        snapshot(process.pid, Path(f"{target}-snapshot-{row['snapshots']:02d}.json"))
                        break
                    try:
                        code = process.wait(timeout=min(0.1, deadline - now, max(0.001, next_snapshot - now)))
                        row.update(status="passed" if code == 0 else "failed", exit_code=code)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() >= next_snapshot:
                            row["snapshots"] += 1
                            snapshot(process.pid, Path(f"{target}-snapshot-{row['snapshots']:02d}.json"))
                            next_snapshot += args.snapshot_interval
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            row.update(status="error", exit_code=125)
            log.write(f"\n{type(error).__name__}: {error}\n")
    row["seconds"] = round(time.monotonic() - start, 6)
    print(json.dumps(row), flush=True)
    return row


def collector_control(output):
    command = [sys.executable, "-c", "import subprocess,time; subprocess.Popen(['/bin/sleep','60']); time.sleep(60)"]
    with scope_module.ProcessScope(command, report=output / "collector-control.processes.json") as scope:
        deadline = time.monotonic() + 3
        while True:
            captured = snapshot(scope.process.pid, output / "collector-control.json")
            if len(captured) >= 3 and all(row["fds"] for row in captured.values()):
                return
            if time.monotonic() >= deadline:
                raise RuntimeError("collector did not capture the known waiting process tree")
            time.sleep(0.01)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--busy-loops", type=int, default=2)
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--deadline", type=float, default=15)
    parser.add_argument("--snapshot-interval", type=float, default=15)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--source-head")
    parser.add_argument("--command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if (not 1 <= args.jobs <= args.count or args.busy_loops < 0 or args.cpus < 1
            or any(not math.isfinite(value) or value <= 0 for value in (args.deadline, args.snapshot_interval))):
        parser.error("invalid trial count, concurrency, load, CPU count or deadline")
    args.root = args.root.resolve()
    args.output_dir = args.output_dir.resolve()
    if not args.root.is_dir() or args.output_dir.exists():
        parser.error("source root must exist and output directory must not exist")
    args.command = args.command or ["tests/init-scripts/run.sh"]
    cpus = sorted(os.sched_getaffinity(0))[:args.cpus]
    if len(cpus) != args.cpus:
        parser.error("not enough CPUs in the current affinity")
    os.sched_setaffinity(0, cpus)
    args.output_dir.mkdir(parents=True)
    head_error = None
    if args.source_head is None:
        try:
            args.source_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.root,
                                                       text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError) as error:
            head_error = str(error)
    paths = ("tests/init-scripts/run.sh", "board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health",
             "board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-version")
    metadata = {"head": args.source_head, "head_error": head_error, "image_id": args.image_id,
                "trials": args.count, "jobs": args.jobs, "busy_loops": args.busy_loops, "affinity": cpus,
                "deadline_seconds": args.deadline, "snapshot_interval_seconds": args.snapshot_interval,
                "command": args.command, "uname": list(os.uname()), "shell": os.readlink("/bin/sh"),
                "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "hashes": {name: hashlib.sha256((args.root / name).read_bytes()).hexdigest() for name in paths}}
    (args.output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    stopped = threading.Event()
    previous = {sig: signal.signal(sig, lambda *_: stopped.set()) for sig in (signal.SIGINT, signal.SIGTERM)}
    load = None
    try:
        collector_control(args.output_dir)
        if args.busy_loops:
            command = [sys.executable, "-c", "import subprocess,sys,time; "
                       f"[subprocess.Popen([sys.executable,'-c','while True: pass']) for _ in range({args.busy_loops})]; "
                       "time.sleep(86400)"]
            load = scope_module.ProcessScope(command, report=args.output_dir / "busy-processes.json")
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            rows = list(pool.map(lambda index: trial(index, args, stopped), range(1, args.count + 1)))
    finally:
        if load is not None:
            load.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    with (args.output_dir / "results.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    passed = [row["seconds"] for row in rows if row["status"] == "passed"]
    summary = {"trials": len(rows), **{status: sum(row["status"] == status for row in rows) for status in
                                     ("passed", "failed", "timeout", "error", "interrupted", "unstarted")},
               "successful_median_seconds": statistics.median(passed) if passed else None,
               "successful_min_seconds": min(passed) if passed else None,
               "successful_max_seconds": max(passed) if passed else None}
    (args.output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary), flush=True)
    return 130 if stopped.is_set() else int(summary["passed"] != args.count)


if __name__ == "__main__":
    raise SystemExit(main())
