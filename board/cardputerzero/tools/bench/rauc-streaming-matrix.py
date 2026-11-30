#!/usr/bin/env python3
"""Run the authorized streaming matrix with one preparation-inclusive deadline."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import time


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("streaming_matrix_meter", HERE / "rauc-streaming-qemu.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
PLAN = [(variant, repeat) for repeat in range(1, 6) for variant in M.NORMAL]
PLAN += [(variant, 1) for variant in M.FAULTS]


def projected_remaining(rows, plan):
    full = max((row["wall_seconds"] for row in rows if row["variant"] == "full"), default=600)
    upper = {variant: max((row["wall_seconds"] for row in rows if row["variant"] == variant),
                          default=full * 1.2) * 1.25 for variant in M.NORMAL + M.FAULTS}
    return sum(upper[variant] for variant, _repeat in plan) + 600


def execute(build, fixtures, source, output, deadline, timeout, plan=None, clock=time.monotonic):
    plan = PLAN if plan is None else plan
    if not plan:
        raise ValueError("empty matrix plan")
    M.bounded_call(deadline, M.require_seed_capture, source, "cold")
    output.mkdir(exist_ok=False)
    rows = []
    stopped = None
    try:
        for number, (variant, repeat) in enumerate(plan):
            M.check_interruption()
            remaining = deadline - clock()
            projected = projected_remaining(rows, plan[number:])
            M.record(output / "progress.json", dict(completed=len(rows), next=f"{variant}-{repeat}",
                     remaining_seconds=remaining, projected_remaining_seconds=projected))
            if projected > remaining or remaining <= 60:
                stopped = "remaining estimate exceeds preparation-inclusive budget"
                break
            if shutil.disk_usage(output).free < 10 * 1024 ** 3:
                stopped = "less than 10 GiB free"
                break
            run_id = f"{variant}-{repeat}"
            run_dir = output / run_id
            began = clock()
            try:
                item = M.run(build, fixtures, source, run_dir, variant, min(timeout, int(remaining - 60)))
                M.check_interruption()
            except (Exception, KeyboardInterrupt) as error:
                result = run_dir / "result.json"
                item = json.loads(result.read_text()) if result.exists() else dict(
                    variant=variant, status="failed", error=f"{type(error).__name__}: {error}")
                process_file = run_dir / "serial.process.json"
                interrupted = (isinstance(error, KeyboardInterrupt) or
                    (process_file.exists() and json.loads(process_file.read_text()).get("interrupted") is not None))
                item.update(status="interrupted" if interrupted else "failed",
                            error=f"{type(error).__name__}: {error}")
                transcript = run_dir / "update.txt"
                if transcript.exists():
                    try:
                        item.update(M.measurements(transcript.read_text()))
                    except ValueError as measurement_error:
                        item["measurement_error"] = str(measurement_error)
            item.update(run_id=run_id, wall_seconds=clock() - began,
                        evidence_dir=M.evidence_directory(run_dir))
            run_dir.mkdir(exist_ok=True)
            M.record(run_dir / "driver-observed.json", item)
            rows.append(item)
            M.save_rows(output, rows)
            print(f"{run_id}: {item['status']}; wall={item['wall_seconds']:.3f}s; "
                  f"update={item.get('uptime_seconds')}; error={item.get('error', '')}", flush=True)
            if item["status"] == "interrupted":
                stopped = "interrupted"
                break
    except KeyboardInterrupt:
        stopped = "interrupted"
    finally:
        M.save_rows(output, rows)
        M.record(output / "completion.json", dict(planned=len(plan), completed=len(rows),
                 passed=sum(row["status"] == "passed" for row in rows), stopped=stopped,
                 stopped_epoch=time.time() if stopped is not None else None,
                 remaining_seconds=deadline - clock()))
    return rows


def exit_status(rows, planned, stopped=None):
    return int(stopped is not None or len(rows) != planned or any(row["status"] == "interrupted" for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--build-source", required=True)
    parser.add_argument("--budget-seconds", type=int, default=36000)
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if not 1 <= args.budget_seconds <= 36000 or not 1 <= args.timeout <= 3600:
        parser.error("budget must be 1..36000 and timeout 1..3600")
    output, build = args.output_dir.resolve(), args.build.resolve()
    M.evidence_directory(output)
    started = time.monotonic()
    deadline = started + args.budget_seconds
    output.mkdir(exist_ok=False)
    M.record(output / "session.json", dict(started_epoch=time.time(), budget_seconds=args.budget_seconds,
             implementation=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True,
                 timeout=max(0.001, deadline - time.monotonic())).strip(),
             driver_sha256=M.PRIOR.digest(Path(__file__)), free_bytes=shutil.disk_usage(output).free,
             build_reused=True, build_source=args.build_source,
             old_seed_reused=False, old_pilot_included=False))
    with M.interruption_signals():
        return run_session(args, build, output, started, deadline)


def run_session(args, build, output, started, deadline):
    fixtures, seed = output / "fixtures", output / "seed"
    try:
        M.bounded_call(deadline, M.prepare, build, fixtures)
        M.seed(build, fixtures, seed, min(args.timeout, deadline - time.monotonic()))
        M.bounded_call(deadline, M.indexes, fixtures, seed / "disk.img")
        M.record(output / "preparation.json", dict(seconds=time.monotonic() - started))
        rows = execute(build, fixtures, seed / "disk.img", output / "matrix", deadline, args.timeout)
        completion = json.loads((output / "matrix/completion.json").read_text())
        M.check_interruption()
        return exit_status(rows, len(PLAN), completion["stopped"])
    except M.QemuShutdownError as error:
        M.record(output / "termination.json", dict(status="qemu-shutdown-failed", error=str(error),
                 stopped_epoch=time.time(), remaining_seconds=deadline - time.monotonic()))
        return 1
    except (KeyboardInterrupt, TimeoutError) as error:
        M.record(output / "termination.json", dict(status="interrupted" if isinstance(error, KeyboardInterrupt)
                 else "timeout", error=str(error), stopped_epoch=time.time(),
                 remaining_seconds=deadline - time.monotonic()))
        return 130 if isinstance(error, KeyboardInterrupt) else 124


if __name__ == "__main__":
    raise SystemExit(main())
