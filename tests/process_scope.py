#!/usr/bin/env python3
"""Keep detached host-test descendants inside a reaping supervisor."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time


def enable_subreaper():
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def process_tree(root):
    processes = {}
    for path in Path("/proc").iterdir():
        if not path.name.isdigit():
            continue
        try:
            fields = (path / "stat").read_text(errors="replace").rsplit(")", 1)[1].split()
            processes[int(path.name)] = {"ppid": int(fields[1]), "pgid": int(fields[2]), "state": fields[0]}
        except (FileNotFoundError, ProcessLookupError):
            pass
    selected = {root}
    while True:
        more = {pid for pid, row in processes.items() if row["ppid"] in selected}
        if more <= selected:
            return {pid: processes[pid] for pid in sorted(selected) if pid in processes}
        selected |= more


def cleanup(groups, reaped):
    deadline = time.monotonic() + 5
    while True:
        tree = process_tree(os.getpid())
        targets = set(tree) - {os.getpid()}
        current = {tree[pid]["pgid"] for pid in targets} - {os.getpgrp()}
        groups.update(current)
        for pgid in current:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for pid in targets:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        while True:
            try:
                pid, _ = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                break
            reaped.append(pid)
        if time.monotonic() >= deadline:
            raise TimeoutError(f"test descendants survived cleanup: {sorted(targets)}")
        time.sleep(0.01)


class ProcessScope:
    def __init__(self, command, report=None, **kwargs):
        read_fd, self.owner_fd = os.pipe()
        args = [sys.executable, str(Path(__file__).resolve()), "--owner-fd", str(read_fd)]
        if report is not None:
            args += ["--report", str(Path(report).resolve())]
        kwargs.setdefault("start_new_session", True)
        kwargs["pass_fds"] = (*kwargs.get("pass_fds", ()), read_fd)
        try:
            self.process = subprocess.Popen([*args, "--", *command], **kwargs)
        except BaseException:
            os.close(self.owner_fd)
            raise
        finally:
            os.close(read_fd)

    def close(self):
        if self.owner_fd is not None:
            os.close(self.owner_fd)
            self.owner_fd = None
        self.process.wait(timeout=9)
        for stream in (self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()
        if self.process.returncode == 125:
            raise RuntimeError("host-test process cleanup failed")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def supervise(command, owner_fd, report):
    enable_subreaper()
    stopping = False
    ignored = [sig for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
               if signal.getsignal(sig) == signal.SIG_IGN]

    def stop(*_):
        nonlocal stopping
        stopping = True

    def restore_ignored():
        for sig in ignored:
            signal.signal(sig, signal.SIG_IGN)

    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    groups, reaped = set(), []
    code, reason, cleaned = 127, "start-error", False
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(owner_fd, selectors.EVENT_READ)
            child = subprocess.Popen(command, start_new_session=True, preexec_fn=restore_ignored)
            while True:
                groups.update(row["pgid"] for pid, row in process_tree(os.getpid()).items()
                              if pid != os.getpid())
                result = child.poll()
                if result is not None:
                    code, reason = (result if result >= 0 else 128 - result), "complete"
                    break
                if stopping or selector.select(timeout=0.01):
                    code, reason = 124, "cancelled"
                    break
    except OSError as error:
        print(f"Could not start scoped command: {error}", file=sys.stderr)
    finally:
        settle_deadline = time.monotonic() + (2 if reason == "complete" else 0)
        while True:
            forced = [pid for pid, row in process_tree(os.getpid()).items()
                      if pid != os.getpid() and row["state"] != "Z"]
            if not forced or time.monotonic() >= settle_deadline:
                break
            time.sleep(0.01)
        try:
            cleanup(groups, reaped)
            cleaned = True
        except TimeoutError as error:
            print(error, file=sys.stderr)
            code = 125
        if report is not None:
            report.write_text(json.dumps({"pgids": sorted(groups), "reaped": reaped,
                                          "forced": forced, "reason": reason, "cleanup_ok": cleaned}) + "\n")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-fd", type=int, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a command is required")
    return supervise(command, args.owner_fd, args.report)


if __name__ == "__main__":
    raise SystemExit(main())
