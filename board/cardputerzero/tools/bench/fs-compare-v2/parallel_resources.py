#!/usr/bin/env python3
"""Locked device reservations and explicitly scoped capacity observations."""

from contextlib import contextmanager
import errno
import fcntl
import os
from pathlib import Path
import threading
import time

from supervisor import load_json, write_json
import storage


MEASUREMENT = "fs-compare-capacity-measurement/1"
LEDGER = "fs-compare-reservations/1"


@contextmanager
def locked(path):
    path = Path(path)
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def reserve(path, owner, requests, floor=storage.GIB, probe=storage.filesystem,
            cpus=(), memory=0, ram_free=None):
    path = Path(path)
    with locked(path):
        value = load_json(path) if path.exists() else dict(schema=LEDGER, reservations={})
        if value.get("schema") != LEDGER or owner in value["reservations"]:
            raise ValueError("invalid ledger or duplicate reservation")
        cpus, memory = list(cpus), storage.nonnegative(memory)
        if len(set(cpus)) != len(cpus) or any(set(cpus) & set(entry["cpus"])
                                            for entry in value["reservations"].values()):
            raise ValueError("CPU reservation already held")
        if ram_free is not None and memory + sum(entry["memory"] for entry in
                value["reservations"].values()) > ram_free:
            raise ValueError("shared RAM reservation exceeds available memory")
        groups = {}
        for directory, amount in requests.items():
            device, free = probe(directory)
            group = groups.setdefault(device, dict(bytes=0, free=free))
            group["bytes"] += storage.positive(amount)
            group["free"] = min(group["free"], free)
        for device, group in groups.items():
            held = sum(entry["devices"].get(device, 0) for entry in value["reservations"].values())
            if held + group["bytes"] + floor > group["free"]:
                raise OSError(errno.ENOSPC, "shared device reservation exceeds available space")
        value["reservations"][owner] = dict(
            devices={dev: entry["bytes"] for dev, entry in groups.items()}, cpus=cpus, memory=memory)
        write_json(path, value)
    return value["reservations"][owner]


def release(path, owner, reaped):
    if reaped is not True:
        raise ValueError("cannot release reservation before container reaping")
    with locked(path):
        value = load_json(path)
        if value.get("schema") != LEDGER or owner not in value["reservations"]:
            raise ValueError("unknown or already released reservation")
        del value["reservations"][owner]
        write_json(path, value)


def usage(paths):
    logical = allocated = 0
    seen = set()
    for root in map(Path, paths):
        if not root.exists():
            continue
        for path in (root, *root.rglob("*")):
            try:
                stat = path.lstat()
            except FileNotFoundError:
                continue
            if path.is_symlink() or (stat.st_dev, stat.st_ino) in seen:
                continue
            seen.add((stat.st_dev, stat.st_ino))
            logical += stat.st_size
            allocated += stat.st_blocks * 512
    return dict(logical_bytes=logical, allocated_bytes=allocated)


class Sampler:
    def __init__(self, paths, identity, interval=0.2):
        self.paths, self.identity, self.interval = list(paths), identity, interval
        self.samples, self.errors, self.stop = [], [], threading.Event()
        self.complete = False

    def sample(self):
        try:
            value = usage(self.paths)
            value.update(monotonic_ns=time.monotonic_ns(),
                         filesystem_free_bytes={storage.filesystem(path)[0]: storage.filesystem(path)[1]
                                                for path in self.paths})
            self.samples.append(value)
        except OSError as error:
            self.errors.append(type(error).__name__)

    def loop(self):
        while not self.stop.wait(self.interval):
            self.sample()

    def __enter__(self):
        self.sample()
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()
        return self

    def __exit__(self, *exception):
        self.stop.set()
        self.thread.join()
        self.sample()
        self.complete = exception[0] is None and not self.errors

    def report(self):
        return dict(schema=MEASUREMENT, identity=self.identity, complete=self.complete,
                    paths=list(map(str, self.paths)),
                    interval_seconds=self.interval, samples=self.samples, errors=self.errors,
                    quota_bytes=None, disk_isolation="not-strict-no-quota",
                    free_space_scope="whole-filesystem-not-worker",
                    observed_peak_bytes=max((row["allocated_bytes"] for row in self.samples), default=0))


def capacity_report(measurements, identity, jobs, floor):
    jobs, floor = storage.positive(jobs), storage.positive(floor)
    if "environment" in identity:
        import smoke_profile
        floor = max(floor, 10 * storage.GIB + 3 * storage.positive(
            identity["environment"]["capacity_rootfs_bytes"]) + smoke_profile.load()["log_limit"])
    if not measurements:
        raise ValueError("no measurements")
    peaks = []
    for value in measurements:
        if (value.get("schema") != MEASUREMENT or value.get("identity") != identity
                or value.get("complete") is not True
                or value.get("errors") or not value.get("samples")):
            raise ValueError("incompatible or incomplete capacity measurement")
        peaks.append(max(storage.nonnegative(row["allocated_bytes"]) for row in value["samples"]))
    return dict(schema="fs-compare-capacity-report/1", identity=identity, jobs=jobs,
                observations=len(peaks), observed_max_bytes=max(peaks),
                per_worker_bytes=max(floor, max(peaks) * 6 // 5),
                reserved_bytes=jobs * max(floor, max(peaks) * 6 // 5),
                floor_bytes=floor, peak_is_upper_bound=False,
                sparse_reflink_credit=False, measurements=measurements)
