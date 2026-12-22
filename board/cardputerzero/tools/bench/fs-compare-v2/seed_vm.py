#!/usr/bin/env python3
"""Serial seed inspection and clean teardown; real launch is create-only."""

import base64
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import tempfile
import time

import seed
import supervisor


FIELDS = {"kernel", "luks_uuid", "luks_dump", "luks_json", "btrfs_super", "btrfs_usage",
          "mounts", "image_version", "floor", "boot", "primary", "pending", "slot_A", "slot_B",
          "bootstate", "partitions", "rootfs_A", "rootfs_B"}
STAGE_TIMEOUTS = dict(boot=900, setup=120, probe=900, freeze=120)


def parse(text, nonce, clean=True):
    prefix = "msd.seed: " + nonce + " "
    lines = text.decode("utf-8", errors="replace").replace("\r\n", "\n").splitlines()
    rows = [line[len(prefix):] for line in lines if line.startswith(prefix)]
    seed.require(rows.count("begin") == rows.count("end") == 1
                 and rows[0] == "begin" and rows[-1] == "end", "seed_probe_incomplete")
    data = {}
    for row in rows[1:-1]:
        name, encoded = row.split(" ", 1)
        seed.require(name in FIELDS and name not in data, "seed_probe_duplicate")
        data[name] = base64.b64decode(encoded, validate=True).decode()
    seed.require(set(data) == FIELDS, "seed_probe_missing")
    dump = data["luks_dump"]
    label = re.search(r"^Label:\s*(\S+)\s*$", dump, re.M)
    kind = re.search(r"^Version:\s*(\d+)\s*$", dump, re.M)
    seed.require(label is not None and kind is not None, "seed_luks_metadata")
    metadata = json.loads(data["luks_json"], object_pairs_hook=seed.unique)
    superblock = data["btrfs_super"]
    fsid = re.search(r"^fsid\s+(\S+)", superblock, re.M)
    seed.require(fsid is not None and re.search(r"csum_type\s+1 \(xxhash64\)", superblock),
                 "seed_btrfs_checksum")
    usage = data["btrfs_usage"]
    seed.require(re.search(r"^Data,DUP:", usage, re.M)
                 and re.search(r"^Metadata,DUP:", usage, re.M), "seed_btrfs_profile")
    mounts = [line.split() for line in data["mounts"].splitlines() if len(line.split()) >= 4
              and line.split()[1] == "/data"]
    seed.require(len(mounts) == 1 and mounts[0][0] == "/dev/mapper/msd-data"
                 and mounts[0][2] == "btrfs", "seed_mount_source")
    boot = dict(line.split("=", 1) for line in data["boot"].splitlines())
    state = data["bootstate"]
    if state:
        seed.require(re.fullmatch(r"format=1\ntrying=\nbad=(?:A|B|A B|B A)?\n", state) is not None,
                     "seed_slot_state")
    table = json.loads(data["partitions"])["partitiontable"]
    seed.require(table["sectorsize"] == 512 and table["unit"] == "sectors", "seed_partition_units")
    facts = dict(kernel=data["kernel"].strip(),
                 luks=dict(type="LUKS" + kind[1], label=label[1], uuid=data["luks_uuid"].strip(),
                           keyslots=sorted(int(slot) for slot in metadata["keyslots"])),
                 btrfs=dict(uuid=fsid[1], checksum="xxhash64", data="DUP", metadata="DUP"),
                 mount=sorted(set(mounts[0][3].split(","))),
                 version=dict(image=data["image_version"].strip(), floor=data["floor"]),
                 slots=dict(current=boot["slot"], primary=data["primary"].strip(),
                            tryboot=int(boot["tryboot"]), pending=data["pending"].strip(), trying="",
                            A=data["slot_A"].strip(), B=data["slot_B"].strip(), bootstate=state),
                 partition_table=dict(label=table["label"], id=table["id"].lower(), sector_size=512),
                 partitions=[dict(number=int(re.search(r"p([1-7])$", row["node"])[1]),
                                  start=row["start"], sectors=row["size"], type=row["type"])
                             for row in table["partitions"]],
                 rootfs={slot: data["rootfs_" + slot].split()[0] for slot in ("A", "B")}, clean=clean)
    seed.facts_valid(dict(facts, clean=True))
    return facts


def gate(session, nonce, expected, phase):
    marker = f"msd.seed: {nonce} end".encode()
    if marker not in session.text:
        return False
    actual = parse(session.text, nonce, clean=phase == "run")
    seed.require(actual == expected, "seed_guest_state_mismatch")
    session.send(f"msd.seed.accept:{nonce}".encode())
    return True


def boot_seed(image, output, credential, fresh, log, dtb, timeouts=None, grace=5, launcher=None):
    serial = supervisor.serial_helpers()
    secret = supervisor.credentials(credential, Path(log).parent, fresh, serial)
    environment = seed.safe_environment(output)
    environment["DTB_IMAGE"] = str(dtb)
    nonce = secrets.token_hex(16)
    process = session = None
    authenticated = completed = False

    def interrupt(_number, _frame):
        raise ValueError("seed_interrupted")

    handlers = {number: signal.signal(number, interrupt)
                for number in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)}
    try:
        with tempfile.TemporaryDirectory(prefix="fscmp-seed-vm-") as temporary:
            qmp = Path(temporary) / "qmp.sock"
            tty = Path(temporary) / "serial.sock"
            environment.update(QEMU_QMP_SOCKET=str(qmp), QEMU_SERIAL_SOCKET=str(tty), TMPDIR=temporary)
            command = launcher or [str(seed.ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(image)]
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       env=environment, start_new_session=True)
            session = serial.Session(process, tty, secret, fresh)
            auth_phase = "run" if fresh else "verify"
            def check_auth(current):
                try:
                    supervisor.serial_progress(current, auth_phase)
                except ValueError as error:
                    raise ValueError("seed_" + str(error)) from error

            session.before_authenticate = check_auth
            budgets = STAGE_TIMEOUTS if timeouts is None else timeouts

            def remaining(stage, deadline):
                seconds = deadline - time.monotonic()
                seed.require(seconds > 0, f"seed_timeout_{stage}")
                return seconds

            def receive(marker, stage, deadline):
                try:
                    session.receive(marker, remaining(stage, deadline))
                except TimeoutError as error:
                    raise ValueError(f"seed_timeout_{stage}") from error

            def guest_command(command, stage, deadline):
                status = f"msd.seed.status: {nonce} {stage} ".encode()
                start = len(session.text)
                session.send(command + b"; printf '\\n" + status + b"%d\\n' \"$?\"")
                receive(b"\n" + status, stage, deadline)
                receive(b"\n", stage, deadline)
                rows = session.text[start:session.cursor].splitlines()
                seed.require(rows and rows[-1] == status + b"0", f"seed_{stage}_exit")
                return rows

            def guest_stage(stage, mode, success):
                deadline = time.monotonic() + budgets[stage]
                rows = guest_command(f"/run/fscmp-seed/fs-compare-seed-probe {mode} {nonce} {release}".encode(),
                                     stage, deadline)
                seed.require(rows.count(f"msd.seed: {nonce} {success}".encode()) == 1,
                             f"seed_{stage}_incomplete")

            receive(b"login:", "boot", time.monotonic() + budgets["boot"])
            seed.require(b"MSD/Linux ready" in session.text and session.auth == (3 if fresh else 1),
                         "seed_readiness_without_authentication")
            authenticated = True
            session.before_authenticate = None
            if fresh:
                supervisor.save_credentials(credential, secret)
            deadline = time.monotonic() + budgets["setup"]
            try:
                session.login("root-dev", remaining("setup", deadline), prompt_seen=True)
            except TimeoutError as error:
                raise ValueError("seed_timeout_setup") from error
            session.send(b"stty -echo; mkdir -p /run/fscmp-seed")
            checks = []
            for name in ("fs-compare-probe", "fs-compare-seed-probe"):
                path = b"/run/fscmp-seed/" + name.encode()
                payload = base64.b64encode((seed.HERE / name).read_bytes())
                session.send(b"base64 -d > " + path + b" <<'SEED_UPLOAD_END'")
                for start in range(0, len(payload), 72):
                    session.send(payload[start:start + 72])
                session.send(b"SEED_UPLOAD_END")
                session.send(b"chmod 700 " + path)
                checks.extend((b"test -f " + path, b"test -x " + path))
            guest_command(b" && ".join(checks), "setup", deadline)
            release = next(Path(output).glob("build/linux*/include/config/kernel.release")).read_text().strip()
            seed.require(re.fullmatch(r"[A-Za-z0-9._+-]+", release) is not None, "seed_kernel_release")
            mode = "initial" if fresh else "cold"
            guest_stage("probe", mode, "end")
            facts = parse(session.text, nonce)
            seed.require(facts["kernel"] == release, "seed_kernel_mismatch")
            seed.require(seed.digest(dtb).encode() in session.capture.channels["stderr"], "seed_dtb_mismatch")
            guest_stage("freeze", "freeze", "unmounted")
            supervisor.qmp_quit(qmp, grace)
            seed.require(supervisor.reap(process, grace) == 0, "seed_qmp_shutdown")
            completed = True
            return facts
    except serial.PrivacyError as error:
        raise ValueError("seed_privacy") from error
    except TimeoutError as error:
        raise ValueError("seed_timeout") from error
    finally:
        for number in handlers:
            signal.signal(number, signal.SIG_IGN)
        if process is not None:
            for number in (signal.SIGTERM, signal.SIGKILL):
                if process.poll() is None:
                    supervisor.signal_group(process, number)
                    supervisor.reap(process, grace)
        try:
            if session is not None:
                session.before_authenticate = None
                if not authenticated or not completed:
                    session.capture.failed = True
                try:
                    session.drain()
                finally:
                    try:
                        session.save(log)
                    except ValueError:
                        if completed:
                            raise
                    finally:
                        session.close()
        finally:
            for number, handler in handlers.items():
                signal.signal(number, handler)
