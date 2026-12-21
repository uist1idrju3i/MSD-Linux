"""Capture the R08 process baseline via the authenticated serial harness."""

import argparse
from collections import defaultdict
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
QEMU = HERE.parents[1] / "qemu"
REQUIRED = frozenset(("Name", "PPid", "Uid", "Gid", "Groups", "CapInh", "CapPrm",
                      "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp", "Seccomp_filters"))


def summarize(text):
    records = {}
    stable = set()
    gaps = {}
    sockets = defaultdict(list)
    paths = {}
    path_targets = {}
    lsm = {}
    uptime = None
    begins = ends = 0
    for line in text.decode("utf-8", errors="replace").splitlines():
        if line == "R08_BEGIN":
            begins += 1
        elif line == "R08_END":
            ends += 1
        elif line.startswith("R08_PROCESS\t"):
            _, pid, start, exe = line.split("\t", 3)
            if pid in records:
                raise ValueError("duplicate process snapshot")
            records[pid] = dict(starttime=start, exe=exe, status={}, links={}, fdflags={},
                                cgroup=[], mounts=[])
        elif line.startswith("R08_STATUS\t"):
            _, pid, field = line.split("\t", 2)
            key, _, value = field.partition(":")
            records[pid]["status"][key] = value.strip()
        elif line.startswith(("R08_LINK\t", "R08_FDFLAGS\t")):
            tag, pid, key, value = line.split("\t", 3)
            records[pid]["links" if tag == "R08_LINK" else "fdflags"][key] = value
        elif line.startswith("R08_CGROUP\t"):
            _, pid, value = line.split("\t", 2)
            records[pid]["cgroup"].append(value)
        elif line.startswith("R08_MOUNT\t"):
            _, pid, namespace, value = line.split("\t", 3)
            records[pid]["mounts"].append([namespace, value])
        elif line.startswith("R08_SOCKET\t"):
            _, pid, namespace, family, row = line.split("\t", 4)
            inode, *fields = row.split(maxsplit=4)
            if inode != "0":
                sockets[(namespace, inode)].append((pid, family, fields))
        elif line.startswith(("R08_PATH ", "R08_PATH_TARGET ")):
            tag, mode, uid, gid, path = line.split(" ", 4)
            (paths if tag == "R08_PATH" else path_targets)[path] = dict(mode=mode, uid=uid, gid=gid)
        elif line.startswith("R08_LSM\t"):
            _, path, value = line.split("\t", 2)
            lsm[path] = value
        elif "LSM: initializing lsm=" in line:
            lsm["kernel_boot"] = line.split("LSM: initializing lsm=", 1)[1]
        elif line.startswith("R08_UPTIME\t"):
            _, uptime = line.split("\t", 1)
        elif line.startswith("R08_STABLE\t"):
            _, pid, start = line.split("\t")
            if records[pid]["starttime"] != start:
                raise ValueError("mismatched process identity")
            stable.add(pid)
        elif line.startswith("R08_GAP\t"):
            _, pid, reason = line.split("\t", 2)
            gaps[pid] = reason
    complete = {}
    for pid, record in records.items():
        if pid in gaps:
            continue
        if (pid not in stable or not REQUIRED <= record["status"].keys()
                or not {"ns/mnt", "ns/net"} <= record["links"].keys()
                or not record["mounts"] or not record["cgroup"]):
            gaps[pid] = "incomplete"
            continue
        complete[pid] = record
    for record in complete.values():
        record["sockets"] = {
            key[3:]: [dict(family=family, fields=fields) for owner, family, fields in
                      sockets.get((record["links"]["ns/net"], value[8:-1]), ())
                      if owner in complete]
            for key, value in record["links"].items()
            if key.startswith("fd/") and value.startswith("socket:[") and value.endswith("]")
        }
    if begins != 1 or ends != 1 or "1" not in complete:
        raise ValueError("incomplete process snapshot")
    return dict(processes=complete, gaps=gaps, paths=paths, path_targets=path_targets,
                lsm=lsm, uptime=uptime)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--slot", choices="AB", required=True)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("boot_test", QEMU / "boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)

    disk = out / "disk.img"
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--",
                    str(build / "images/sdcard.img"), str(disk)], check=True)
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
    root = "/dev/mmcblk0p" + ("5" if args.slot == "A" else "6")
    env = dict(os.environ, OUTPUT_DIR=str(build), ROOT_DEVICE=root, QEMU_COPY_IMAGE="0",
               QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw",
               QEMU_EXTRA_ARGS="-device usb-net,netdev=r08 "
                               "-netdev user,id=r08,restrict=on,ipv4=on,ipv6=on")
    command = [str(QEMU / "run-qemu.sh"), str(disk)]
    credentials = boot.serial_helpers().Credentials()
    original_password = credentials.password
    guest = (HERE / "r08-privilege-guest.sh").read_bytes()

    with tempfile.TemporaryDirectory(prefix="r08-qmp-") as temporary:
        for phase in ("fresh", "restart", "recovery", "reset-restart"):
            snapshot = {}

            def inspect(session, _qmp):
                session.upload_fixture("/run/r08-inventory", guest)
                text = session.admin("r08-inventory", timeout=180)
                try:
                    snapshot.update(summarize(text))
                except ValueError as error:
                    snapshot["capture_error"] = str(error)
                    raise
                for line in session.text.splitlines():
                    if b"LSM: initializing lsm=" in line:
                        snapshot["lsm"]["kernel_boot"] = line.split(
                            b"LSM: initializing lsm=", 1)[1].decode("ascii", errors="replace")

            if phase == "recovery":
                credentials.password = credentials.replacement_password()
                credentials.replace_pin()
            log = out / (phase + ".log")
            status, elapsed = boot.supervise(
                log, Path(temporary) / "qmp.sock", command, 1800, 10, env,
                credentials=credentials, fresh=phase == "fresh", inspector=inspect,
                login_mode="user", recovery_unlock=phase == "recovery",
                rejected_password=original_password if phase == "reset-restart" else None,
                preserve_evidence=True, deadline=time.monotonic() + 1800,
                admin_commands={"r08-inventory": ("/bin/sh", "/run/r08-inventory")})
            if not status and not boot.check_boot_log(log, root, ""):
                status = 1
            if not status:
                lifecycle = json.loads(log.with_suffix(".process.json").read_text())
                if phase == "reset-restart" and (lifecycle["account_setup_steps"] != 0
                                                  or not lifecycle["old_password_rejected"]):
                    status = 1
            result = dict(slot=args.slot, phase=phase, status=status, seconds=elapsed, **snapshot)
            (out / (phase + ".json")).write_text(json.dumps(result, indent=2) + "\n")
            print(f"R08_QEMU slot={args.slot} phase={phase} status={status} seconds={elapsed}",
                  flush=True)
            if status:
                return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
