#!/usr/bin/env python3
"""Compare the real guest sfdisk with nonblocking and blocking child output."""

import argparse
import importlib.util
from pathlib import Path
import re
import time


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("acceptance_diagnostic_runner", HERE / "run.py")
R = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(R)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    args.destination.mkdir()
    R.public_json(args.destination / "plan.json", {
        "fixture_sha256": R.digest(args.fixture),
        "cases": ["sfdisk-nonblocking", "sfdisk-blocking"],
        "controlled_load": "Pause TTY output for 2 s and fill its output queue before the real warning fputs; never replace ioctl or stdio results.",
        "criteria": "Both ioctl calls report EBUSY; only nonblocking stderr reports EAGAIN, stdio failure and exit 1.",
        "scope": "Test-only preload, copied sfdisk binary and copied boot coordinator; no product changes.",
    })
    for case in ("sfdisk-nonblocking", "sfdisk-blocking"):
        directory = args.destination / case
        directory.mkdir()
        disk = directory / "disk.img"
        R.copy_disk(args.fixture, disk)
        credentials = R.SERIAL.Credentials()
        blocking = case == "sfdisk-blocking"
        with R.Guest(directory / "first", disk, credentials, [credentials],
                     case=case, fresh=True, allow_stop=True) as guest:
            if not blocking:
                guest.expected_diagnostics.add(b"msd-data-partition-grow: cannot extend partition 4")
            deadline = time.monotonic() + R.TIMEOUT
            while not any(marker in guest.session.text for marker in
                          (b"MSD_ACCEPT_DIAGNOSTIC_DONE", b"Boot stopped. Safe to power off.")):
                R.require(time.monotonic() < deadline, "diagnostic deadline")
                guest.session.pump()
            text = guest.session.text
            records = re.findall(rb"MSD_ACCEPT_SFDISK [^\r\n]*", text)
            R.require(any(b"op=BLKRRPART result=-1 errno=16" in row for row in records),
                      "real EBUSY not observed")
            if blocking:
                R.require(all(b"stderr_bad=1" not in row for row in records),
                          "blocking stderr failed")
                R.require(b"MSD_ACCEPT_EVENT grow.after.1" in text, "blocking grow did not finish")
                R.require(all(b"status=1" not in row for row in records), "blocking sfdisk failed")
            else:
                R.require(any(b"errno=11" in row and b"stderr_bad=1" in row for row in records),
                          "real stdio EAGAIN not observed")
                R.require(any(b"op=_exit result=1" in row for row in records), "sfdisk exit not observed")
                R.require(b"MSD_ACCEPT_EVENT grow.after.1" not in text, "failed grow advanced")
            R.require(b"MSD_ACCEPT_EVENT format.before" not in text, "diagnostic formatted data")
        R.public_json(directory / "result.json", {
            "status": "passed", "seconds": guest.elapsed,
            "records": [row.decode() for row in records],
        })
        print(case + ": passed", flush=True)


if __name__ == "__main__":
    main()
