#!/usr/bin/env python3
"""One persistent, private monotonic-clock collector per attempt."""

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import socket
import stat
import sys
import tempfile
import time
import uuid


SCHEMA = "fs-compare-timing/1"
LABEL = re.compile(r"[A-Za-z0-9_.:-]{1,120}")
STAGES = {"attempt", "prepare", "clone", "rootfs", "boot", "unlock", "workload",
          "cut", "recovery", "judge", "save", "hash", "verify", "cleanup", "postprocess"}
STATUSES = {"ok", "failed", "interrupted", "skipped", "incomplete"}
_endpoint = ContextVar("timing_endpoint", default=None)
_parent = ContextVar("timing_parent", default=None)
_disabled = ContextVar("timing_disabled", default=False)


def trace_directory(source):
    source = Path(source).absolute()
    return source.parent / ".timing" / source.name


def request(message, endpoint=None):
    if _disabled.get():
        return
    address = endpoint or _endpoint.get() or os.environ.get("FSCMP_TIMING_SOCKET")
    if not address:
        return
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(address)
        client.sendall(json.dumps(message).encode() + b"\n")
        if client.recv(16) != b"ok\n":
            raise ValueError("timing collector rejected event")


def begin(stage, operation=None, phase="host", parent=None):
    identifier = uuid.uuid4().hex
    request(dict(action="begin", id=identifier, stage=stage, operation=operation or stage,
                 phase=phase, parent=parent or _parent.get() or os.environ.get("FSCMP_TIMING_PARENT"),
                 monotonic_ns=time.monotonic_ns(), observation="producer"))
    return identifier


def end(identifier, status="ok", **counts):
    request(dict(action="end", id=identifier, status=status,
                 monotonic_ns=time.monotonic_ns(), **counts))


@contextmanager
def span(stage, operation=None, phase="host"):
    identifier = begin(stage, operation, phase)
    token = _parent.set(identifier)
    try:
        yield
    except BaseException as error:
        end(identifier, "interrupted" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "failed")
        raise
    else:
        end(identifier)
    finally:
        _parent.reset(token)


def measured(stage):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with span(stage, function.__name__):
                return function(*args, **kwargs)
        return wrapped
    return decorate


def offline(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        token = _disabled.set(True)
        try:
            return function(*args, **kwargs)
        finally:
            _disabled.reset(token)
    return wrapped


@contextmanager
def attach(source):
    path = trace_directory(source) / "endpoint.json"
    address = None
    if path.exists() and not (path.parent / "receipt.json").exists():
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("unsafe timing endpoint")
        endpoint = json.loads(path.read_text())
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if (endpoint.get("boot_id") == boot_id and endpoint.get("process_start") is not None
                and endpoint["process_start"] == process_identity(endpoint.get("pid"))
                and Path(endpoint["socket"]).is_socket()):
            address = endpoint["socket"]
    token = _endpoint.set(address)
    disabled = _disabled.set(_disabled.get() or (path.exists() and address is None))
    try:
        yield address
    finally:
        _disabled.reset(disabled)
        _endpoint.reset(token)


def close(source, manifest_sha256=None, status="ok"):
    with attach(source) as address:
        if address:
            capture = Path(source) / "capture.json"
            identity = json.loads(capture.read_text()) if capture.exists() else None
            request(dict(action="close", manifest_sha256=manifest_sha256, status=status,
                         identity=identity), address)


def process_identity(pid):
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        return text[text.rfind(")") + 2:].split()[19]
    except (OSError, IndexError):
        return None


class Collector:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.spans = {}
        self.started_ns = time.monotonic_ns()
        self.utc_start_ns = time.time_ns()

    def event(self, message):
        action = message["action"]
        allowed = ({"action", "id", "stage", "operation", "phase", "parent", "monotonic_ns", "observation"}
                   if action == "begin" else
                   {"action", "id", "status", "monotonic_ns", "bytes_read", "bytes_written"})
        if set(message) - allowed:
            raise ValueError("unknown span fields")
        identifier = message["id"]
        if not isinstance(identifier, str) or not LABEL.fullmatch(identifier):
            raise ValueError("invalid span ID")
        stamp = message.get("monotonic_ns", time.monotonic_ns())
        if type(stamp) is not int or stamp < self.started_ns or stamp > time.monotonic_ns():
            raise ValueError("invalid monotonic timestamp")
        if action == "begin":
            if identifier in self.spans or message["stage"] not in STAGES:
                raise ValueError("duplicate span or unknown stage")
            operation, phase = message.get("operation", message["stage"]), message.get("phase", "host")
            parent = message.get("parent")
            if (not isinstance(operation, str) or not LABEL.fullmatch(operation)
                    or phase not in ("host", "run", "verify")
                    or message.get("observation", "collector") not in ("producer", "collector")
                    or (parent is not None and parent not in self.spans)):
                raise ValueError("invalid span metadata")
            self.spans[identifier] = dict(
                id=identifier, stage=message["stage"], operation=operation, phase=phase,
                parent=parent, start_ns=stamp, end_ns=None, status="incomplete",
                observation=message.get("observation", "collector"))
        elif action == "end":
            row = self.spans[identifier]
            if row["end_ns"] is not None or stamp < row["start_ns"] or message["status"] not in STATUSES:
                raise ValueError("invalid span end")
            for key in ("bytes_read", "bytes_written"):
                if key in message:
                    if type(message[key]) is not int or message[key] < 0:
                        raise ValueError("invalid byte count")
                    row[key] = message[key]
            row.update(end_ns=stamp, status=message["status"])
        else:
            raise ValueError("unknown event")

    def finish(self, status, manifest_sha256=None, identity=None):
        stamp = time.monotonic_ns()
        for row in self.spans.values():
            if row["end_ns"] is None:
                parent = self.spans.get(row["parent"], {})
                row.update(end_ns=min(stamp, parent.get("end_ns") or stamp),
                           status="interrupted" if status == "interrupted" else "incomplete")
            row["duration_ns"] = row["end_ns"] - row["start_ns"]
        children = {}
        for child in self.spans.values():
            children.setdefault(child["parent"], []).append(child)
        for row in self.spans.values():
            intervals = sorted((max(row["start_ns"], child["start_ns"]),
                                min(row["end_ns"], child["end_ns"]))
                               for child in children.get(row["id"], []))
            covered, cursor = 0, row["start_ns"]
            for start, end in intervals:
                if end > max(start, cursor):
                    covered += end - max(start, cursor)
                    cursor = end
            row["exclusive_ns"] = row["duration_ns"] - covered
        value = dict(schema=SCHEMA, attempt_id=self.directory.name,
                     worker_id=os.environ.get("FSCMP_WORKER_ID", "serial"),
                     clock_domain=dict(boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                                       time_namespace=os.readlink("/proc/self/ns/time")),
                     utc_start_ns=self.utc_start_ns, start_ns=self.started_ns, end_ns=stamp,
                     status=status, identity=identity, spans=list(self.spans.values()))
        content = json.dumps(value, sort_keys=True).encode() + b"\n"
        write_new(self.directory / "timing.json", content)
        write_new(self.directory / "receipt.json", json.dumps(dict(
            schema=SCHEMA, timing_sha256=hashlib.sha256(content).hexdigest(),
            manifest_sha256=manifest_sha256, status=status), sort_keys=True).encode() + b"\n")


def write_new(path, content):
    with Path(path).open("xb") as stream:
        os.chmod(path, 0o600)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def collect(directory, owner):
    directory = Path(directory)
    directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.mkdir(mode=0o700)
    collector = Collector(directory)
    owner_identity = process_identity(owner)
    interrupted = False

    def interrupt(_number, _frame):
        nonlocal interrupted
        interrupted = True

    handlers = {number: signal.signal(number, interrupt)
                for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    status, manifest = "interrupted", None
    try:
        with tempfile.TemporaryDirectory(prefix="fscmp-clock-") as temporary, \
                socket.socket(socket.AF_UNIX) as server, selectors.DefaultSelector() as selector, \
                (directory / "events.jsonl").open("x", encoding="utf-8") as journal:
            address = str(Path(temporary) / "clock.sock")
            server.bind(address)
            server.listen(16)
            selector.register(server, selectors.EVENT_READ)
            os.set_blocking(sys.stdin.fileno(), False)
            selector.register(sys.stdin, selectors.EVENT_READ)
            write_new(directory / "endpoint.json", json.dumps(dict(
                socket=address, pid=os.getpid(), process_start=process_identity(os.getpid()),
                boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip())).encode())
            print(address, flush=True)
            buffered = b""
            while not interrupted and owner_identity is not None and process_identity(owner) == owner_identity:
                for key, _mask in selector.select(0.2):
                    if key.fileobj is server:
                        with server.accept()[0] as client:
                            client.settimeout(2)
                            data = b""
                            while b"\n" not in data and len(data) <= 4096:
                                block = client.recv(4096)
                                if not block:
                                    break
                                data += block
                            try:
                                if len(data) > 4096:
                                    raise ValueError("event too long")
                                message = json.loads(data)
                                if message["action"] == "close":
                                    status = message["status"]
                                    manifest = message.get("manifest_sha256")
                                    if status not in STATUSES or (manifest is not None and
                                            not re.fullmatch(r"[0-9a-f]{64}", manifest)):
                                        raise ValueError("invalid receipt")
                                    collector.finish(status, manifest, message.get("identity"))
                                    journal.flush()
                                    os.fsync(journal.fileno())
                                    client.sendall(b"ok\n")
                                    return
                                collector.event(message)
                                journal.write(json.dumps(message, sort_keys=True) + "\n")
                                journal.flush()
                                client.sendall(b"ok\n")
                            except (ValueError, KeyError, TypeError):
                                client.sendall(b"error\n")
                    else:
                        block = os.read(sys.stdin.fileno(), 4096)
                        if not block:
                            selector.unregister(sys.stdin)
                            continue
                        buffered += block
                        if len(buffered) > 16384:
                            raise ValueError("timing pipe overflow")
                        while b"\n" in buffered:
                            line, buffered = buffered.split(b"\n", 1)
                            fields = line.decode("ascii").split("\t")
                            if len(fields) != 4:
                                raise ValueError("invalid shell event")
                            action, identifier, stage, phase = fields
                            message = dict(action=action, id=identifier, stage=stage, phase=phase)
                            if action == "end":
                                message = dict(action=action, id=identifier, status=stage)
                            elif identifier != "attempt" and "attempt" in collector.spans:
                                message["parent"] = "attempt"
                            collector.event(message)
                            journal.write(json.dumps(message, sort_keys=True) + "\n")
                            journal.flush()
                            print("ok", flush=True)
    finally:
        if not (directory / "receipt.json").exists():
            collector.finish(status, manifest)
        for number, handler in handlers.items():
            signal.signal(number, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--owner", type=int, required=True)
    args = parser.parse_args()
    collect(args.directory, args.owner)


if __name__ == "__main__":
    main()
