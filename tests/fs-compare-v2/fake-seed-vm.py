#!/usr/bin/env python3
"""A fake serial/QMP subprocess; does not execute guest commands."""

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
import threading
import time

from seed_fixture import PIN_RECOVERY, fields, frames


mode, state, credential, pid_file = sys.argv[1:]
Path(pid_file).write_text(str(os.getpid()))
secret = json.loads(Path(credential).read_text())
qmp = socket.socket(socket.AF_UNIX)
qmp.bind(os.environ["QEMU_QMP_SOCKET"])
qmp.listen(1)
tty = socket.socket(socket.AF_UNIX)
tty.bind(os.environ["QEMU_SERIAL_SOCKET"])
tty.listen(1)
if mode == "ignore-term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if os.environ.get("DTB_IMAGE"):
    print("run-qemu: sha256 " + hashlib.sha256(Path(os.environ["DTB_IMAGE"]).read_bytes()).hexdigest()
          + " fixture.dtb", file=sys.stderr, flush=True)


def monitor():
    connection, _ = qmp.accept()
    with connection, connection.makefile("rwb") as stream:
        stream.write(b'{"QMP": {}}\n')
        stream.flush()
        for line in stream:
            command = json.loads(line)
            stream.write((json.dumps(dict(id=command["id"], **{"return": {}})) + "\n").encode())
            stream.flush()
            if command["execute"] == "quit":
                if mode == "late-leak":
                    os.write(2, secret["pin"].encode())
                os._exit(1 if mode == "bad-exit" else 0)


threading.Thread(target=monitor, daemon=True).start()
connection, _ = tty.accept()
stream = connection.makefile("rwb", buffering=0)
if mode == "signal-parent":
    os.kill(os.getppid(), signal.SIGTERM)


def prompt(text):
    stream.write(text)
    return stream.readline().strip()


if mode in ("hang", "ignore-term"):
    while True:
        time.sleep(1)
if mode == "pending":
    stream.write(b"Initialization was interrupted.\n")
elif mode == "unknown":
    stream.write(b"Boot stopped. Safe to power off.\n")
elif mode == "recovery-only":
    stream.write(b"PIN is no longer available. A recovery key is required.\nEnter the recovery key:")
elif mode == "eof":
    stream.close()
    connection.close()
else:
    if state == "fresh":
        assert prompt(b"Set a new PIN (4-64 printable ASCII characters):") == secret["pin"].encode()
        assert prompt(b"Enter the new PIN again:") == secret["pin"].encode()
        notice = b"Write down this recovery key on paper and keep it outside the SD card.\n"
        if mode == "split-notice":
            notice = notice.replace(b"on paper", b"on [ 1.000] kernel\npaper")
        stream.write(notice)
        display = b" ".join(PIN_RECOVERY[i:i + 4].encode() for i in range(0, 32, 4))
        stream.write(display + b"\n")
        assert prompt(b"Enter the recovery key to check your copy, or an empty line to skip:") == PIN_RECOVERY.encode()
    else:
        assert prompt(b"Enter PIN:") == secret["pin"].encode()
    if mode == "wrong-pin":
        stream.write(b"Enter PIN:")
    else:
        if state.startswith("trial:"):
            _, phase, test = state.split(":")
            stream.write(frames("d" * 32))
            assert stream.readline().strip() == b"msd.seed.accept:" + b"d" * 32
            if phase == "run" and test == "T2":
                stream.write(b"msd.fscmp: workload-start mode=repeat\nmsd.fscmp: W4 bytes=33554432 cycle=0\n")
            elif phase == "run" and test == "T3":
                stream.write(b"msd.fscmp: writer-start\nmsd.fscmp: T3_FSYNC_ACK seq=10\n")
            else:
                stream.write(b"msd.fscmp: finished\n" if phase == "run" else b"msd.fscmp: recovery_finished\n")
            while True:
                time.sleep(1)
        stream.write(b"MSD/Linux ready\nlogin:")
        assert stream.readline().strip() == b"root"
        stream.write(b"# ")
        ready = False
        for line in stream:
            command = line.decode().strip()
            if command == "stty -echo":
                stream.write(b"# ")
                continue
            identity = re.search(r"MSD_DEV_[a-f0-9]+", command)
            if identity:
                stream.write(("\n" + identity[0] + ":0:dev\n").encode())
                continue
            call, _, trailer = command.partition("; ")
            if call == ("test -f /run/fscmp-seed/fs-compare-probe && test -x /run/fscmp-seed/fs-compare-probe && "
                        "test -f /run/fscmp-seed/fs-compare-seed-probe && test -x /run/fscmp-seed/fs-compare-seed-probe"):
                setup = re.fullmatch(r"printf '\\nmsd\.seed\.status: ([a-f0-9]{32}) setup %d\\n' \"\$\?\"", trailer)
                assert setup
                if mode != "setup-hang":
                    ready = mode != "setup-exit"
                    stream.write(f"\nmsd.seed.status: {setup[1]} setup {int(not ready)}\n".encode())
                continue
            match = re.fullmatch(r"/run/fscmp-seed/fs-compare-seed-probe (initial|cold|freeze) ([a-f0-9]{32}) test-kernel", call)
            if not match:
                continue
            assert ready
            stage, nonce = match.groups()
            status_stage = "freeze" if stage == "freeze" else "probe"
            assert trailer == f"printf '\\nmsd.seed.status: {nonce} {status_stage} %d\\n' \"$?\""
            status = 0
            if stage == "freeze":
                if mode != "busy-unmount":
                    stream.write(f"msd.seed: {nonce} unmounted\n".encode())
                else:
                    status = 1
            else:
                data = fields()
                if mode == "bad-slot":
                    data["luks_json"] = '{"keyslots":{"1":{}}}'
                if mode == "residue":
                    continue
                if mode == "missing-field":
                    del data["floor"]
                stream.write(frames(nonce, data))
                if mode == "probe-exit":
                    status = 1
            stream.write(f"\nmsd.seed.status: {nonce} {status_stage} {status}\n".encode())
while True:
    time.sleep(1)
