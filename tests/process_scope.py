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
        try:
            self.status_fd, status_write = os.pipe()
        except BaseException:
            os.close(read_fd)
            os.close(self.owner_fd)
            raise
        self.cleanup_ok = None
        args = [sys.executable, str(Path(__file__).resolve()), "--owner-fd", str(read_fd),
                "--status-fd", str(status_write)]
        if report is not None:
            args += ["--report", str(Path(report).resolve())]
        kwargs.setdefault("start_new_session", True)
        kwargs["pass_fds"] = (*kwargs.get("pass_fds", ()), read_fd, status_write)
        try:
            self.process = subprocess.Popen([*args, "--", *command], **kwargs)
        except BaseException:
            os.close(self.owner_fd)
            os.close(self.status_fd)
            raise
        finally:
            os.close(read_fd)
            os.close(status_write)

    def close(self):
        if self.owner_fd is not None:
            os.close(self.owner_fd)
            self.owner_fd = None
        self.process.wait(timeout=9)
        for stream in (self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()
        if self.status_fd is not None:
            try:
                os.set_blocking(self.status_fd, False)
                try:
                    status = os.read(self.status_fd, 1)
                except BlockingIOError:
                    status = b""
                self.cleanup_ok = status == b"1"
            finally:
                os.close(self.status_fd)
                self.status_fd = None
        if not self.cleanup_ok:
            raise RuntimeError("host-test process cleanup was not confirmed")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def send_cleanup_status(fd, cleaned):
    try:
        os.write(fd, b"1" if cleaned else b"0")
    except BrokenPipeError:
        pass


def supervise(command, owner_fd, report, status_fd):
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
        send_cleanup_status(status_fd, cleaned)
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-fd", type=int, required=True)
    parser.add_argument("--status-fd", type=int, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        send_cleanup_status(args.status_fd, True)
        parser.error("a command is required")
    return supervise(command, args.owner_fd, args.report, args.status_fd)


if __name__ == "__main__":
    raise SystemExit(main())
