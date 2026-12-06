#!/usr/bin/env python3
"""Separate observer and signal-intervention trials for PR335."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("repeat", Path(__file__).with_name("pr335-ci-flake.py"))
repeat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repeat)
scope_module = repeat.collector.scope_module


def cmdline(pid):
    try:
        return Path(f"/proc/{pid}/cmdline").read_text().replace("\0", " ")
    except OSError:
        return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("c-trace", "rauc-trace", "intervene"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count", type=int, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(exist_ok=False)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
    busy = [subprocess.Popen([sys.executable, "-c", "while True: pass"],
                             start_new_session=True) for _ in range(2)]
    env = dict(os.environ, LD_LIBRARY_PATH=str(ROOT / "output-pr335-ci-flake/trace-libs"))
    binary = ROOT / "output-pr335-ci-flake/head-idle/command-driver"
    rauc = [sys.executable, str(ROOT / "tests/rauc-update/run.py"),
            "UpdateTests.test_public_explicit_asset_url_and_no_local_copy"]
    results = []
    try:
        for index in range(1, args.count + 1):
            prefix = args.output / f"trial-{index:03d}"
            if args.mode == "intervene":
                command = rauc
            else:
                command = [str(ROOT / "output-pr335-ci-flake/strace"), "-f", "-ttt", "-T",
                           "-s", "200", "-e",
                           "trace=process,signal,write,fcntl,ioctl,close,dup2,pipe2,poll,clock_nanosleep",
                           "-o", str(prefix.with_suffix(".trace"))]
                command += [str(binary), "legacy-negative"] if args.mode == "c-trace" else rauc
            start = time.monotonic()
            intervention = False
            with prefix.with_suffix(".log").open("w") as log:
                with scope_module.ProcessScope(command, cwd=ROOT, env=env, stdout=log,
                                               stderr=subprocess.STDOUT,
                                               report=prefix.with_suffix(".processes.json")) as scope:
                    process = scope.process
                    while process.poll() is None and time.monotonic() - start < 35:
                        elapsed = time.monotonic() - start
                        if args.mode == "intervene" and elapsed > 0.5 and not intervention:
                            tree = scope_module.process_tree(process.pid)
                            test_pids = {pid for pid in tree
                                         if "tests/rauc-update/run.py" in cmdline(pid)}
                            zombies = [pid for pid, row in tree.items()
                                       if row["ppid"] in test_pids and row["state"] == "Z"]
                            sleepers = [pid for pid in tree if cmdline(pid).strip() == "sleep 1800"]
                            if zombies and sleepers:
                                repeat.collector.snapshot(process.pid, prefix.with_suffix(".before.json"))
                                repeat.write_json(prefix.with_suffix(".intervention.json"),
                                                  dict(zombies=zombies, sleepers=sleepers,
                                                       seconds=elapsed, signal="SIGTERM"))
                                for pid in sleepers:
                                    os.kill(pid, signal.SIGTERM)
                                intervention = True
                        time.sleep(0.02)
                    if process.poll() is None:
                        repeat.collector.snapshot(process.pid, prefix.with_suffix(".timeout.json"))
                    code = process.poll()
                row = dict(trial=index, exit_code=code, seconds=time.monotonic() - start,
                           intervention=intervention)
            results.append(row)
            repeat.write_json(args.output / "results.json", results)
            print(json.dumps(row), flush=True)
            if intervention or (args.mode == "c-trace" and code != 0) or (
                    args.mode == "rauc-trace" and code != 0):
                break
    finally:
        for process in busy:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


if __name__ == "__main__":
    main()
