#!/usr/bin/env python3
"""Repeat the two PR335 host-test failures without changing their sources."""

import argparse
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location(
    "health_collector", ROOT / "docs/experiments/2026-11-30-health-progress-stop/run.py")
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)
SCENARIOS = ("output", "empty", "open-fail", "child-fail", "legacy-negative")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def trial(output, command, index, root, marker):
    args = SimpleNamespace(root=root, output_dir=output, command=command,
                           deadline=35, snapshot_interval=2)
    row = collector.trial(index, args, threading.Event())
    text = (output / f"trial-{index:03d}.log").read_text(errors="replace")
    row["marker"] = marker in text
    if row["status"] == "passed" and not row["marker"]:
        row["status"] = "missing_marker"
    return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--load", choices=("idle", "busy"), required=True)
    parser.add_argument("--count", type=int, default=50)
    args = parser.parse_args()
    args.root = args.root.resolve()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    available = sorted(os.sched_getaffinity(0))
    if args.load == "busy":
        if len(available) < 2:
            raise RuntimeError("Two logical CPUs are required")
        os.sched_setaffinity(0, available[:2])
    inputs = ("tests/rauc-update/run.py", "tests/msd-data-unlock/command-driver.c",
              "package/msd-data-unlock/boot-main.c",
              "board/cardputerzero/rootfs-overlay/usr/sbin/msd-rauc-update",
              "board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-stage-progress",
              "board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-network-timeout")
    metadata = dict(commit=args.commit, image=args.image, load=args.load, count=args.count,
                    affinity=sorted(os.sched_getaffinity(0)), uname=list(os.uname()),
                    os_release=Path("/etc/os-release").read_text(),
                    cpu_max=Path("/sys/fs/cgroup/cpu.max").read_text(),
                    python=sys.version, compiler=subprocess.check_output(
                        ["cc", "--version"], text=True),
                    input_sha256={name: digest(args.root / name) for name in inputs},
                    collector_sha256=digest(Path(collector.__file__)),
                    runner_sha256=digest(Path(__file__)), command=sys.argv)
    write_json(args.output / "metadata.json", metadata)
    controls = args.output / "controls"
    controls.mkdir()
    collector.collector_control(controls)
    negative = trial(controls, [sys.executable, "-c",
                               "print('control-failure');raise SystemExit(7)"],
                     1, args.root, "control-failure")
    assert negative["status"] == "failed" and negative["exit_code"] == 7
    for index in (2, 3):
        positive = trial(controls, [sys.executable, "-c", "print('control-pass')"],
                         index, args.root, "control-pass")
        assert positive["status"] == "passed"
    binary = args.output / "command-driver"
    compile_command = ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread",
                       "-ffunction-sections", "-fdata-sections",
                       "-I" + str(args.root / "package/msd-data-unlock"), "-I/usr/include",
                       str(args.root / "tests/msd-data-unlock/command-driver.c"),
                       "-Wl,--gc-sections,--wrap=open,--wrap=execv", "-lutil", "-o", str(binary)]
    subprocess.run(compile_command, check=True)
    metadata["compile_command"] = compile_command
    metadata["binary_sha256"] = digest(binary)
    commands = {"rauc-url": [sys.executable, str(args.root / "tests/rauc-update/run.py"),
                            "UpdateTests.test_public_explicit_asset_url_and_no_local_copy"]}
    commands.update({scenario: [str(binary), scenario] for scenario in SCENARIOS})
    for name in commands:
        (args.output / name).mkdir()
    busy = []
    started = time.monotonic()
    metadata["proc_stat_before"] = Path("/proc/stat").read_text()
    try:
        if args.load == "busy":
            busy = [subprocess.Popen([sys.executable, "-c", "while True: pass"],
                                     start_new_session=True) for _ in range(2)]
            metadata["busy_pids"] = [process.pid for process in busy]
        write_json(args.output / "metadata.json", metadata)
        fields = ("commit", "load", "case", "trial", "status", "exit_code",
                  "seconds", "snapshots", "marker")
        with (args.output / "results.csv").open("x") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for index in range(1, args.count + 1):
                for name, command in commands.items():
                    row = trial(args.output / name, command, index, args.root,
                                "\nOK\n" if name == "rauc-url" else "ok - command FD control")
                    row.update(commit=args.commit, load=args.load, case=name)
                    writer.writerow(row)
                    stream.flush()
    finally:
        metadata["wall_seconds"] = time.monotonic() - started
        metadata["proc_stat_after"] = Path("/proc/stat").read_text()
        metadata["busy_final"] = {
            str(process.pid): dict(stat=Path(f"/proc/{process.pid}/stat").read_text(),
                                   affinity=sorted(os.sched_getaffinity(process.pid)))
            for process in busy if process.poll() is None}
        for process in busy:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        metadata["input_sha256_after"] = {
            name: digest(args.root / name) for name in inputs}
        write_json(args.output / "metadata.json", metadata)
    assert metadata["input_sha256"] == metadata["input_sha256_after"]


if __name__ == "__main__":
    main()
