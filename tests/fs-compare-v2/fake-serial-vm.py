#!/usr/bin/env python3
"""Host-only serial and QMP peer; never starts QEMU."""

import json
import os
from pathlib import Path
import socket
import sys
import threading
import time


mode, phase, credential_file, test, ready = sys.argv[1:]
Path(credential_file).with_name("vm.pid").write_text(str(os.getpid()))
secret = json.loads(Path(credential_file).read_text())
key = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
display = b"ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567"
qmp = socket.socket(socket.AF_UNIX)
qmp.bind(os.environ["QEMU_QMP_SOCKET"])
qmp.listen(1)
serial = socket.socket(socket.AF_UNIX)
serial.bind(os.environ["QEMU_SERIAL_SOCKET"])
serial.listen(1)
print("fake-serial-started", flush=True)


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
                os._exit(0)


threading.Thread(target=monitor, daemon=True).start()
connection, _ = serial.accept()
stream = connection.makefile("rwb", buffering=0)


def prompt(message):
    stream.write(message)
    return stream.readline().rstrip(b"\n")


if mode == "hang":
    Path(ready).touch()
    while True:
        time.sleep(1)
if mode == "eof":
    stream.close()
    connection.close()
    while True:
        time.sleep(1)
if mode in ("pending", "unknown"):
    stream.write(b"Initialization was interrupted.\n" if mode == "pending" else b"Boot stopped. Safe to power off.\n")
    while True:
        time.sleep(1)
if mode == "state":
    stream.write(b"Enter PIN:" if phase == "run" else b"Set a new PIN")
    while True:
        time.sleep(1)
if phase == "run":
    pin = prompt(b"Set a new PIN (4-64 printable ASCII characters):")
    assert pin == secret["pin"].encode()
    assert prompt(b"Enter the new PIN again:") == pin
    notice = b"Write down this recovery key on paper and keep it outside the SD card.\n"
    if mode == "split-notice":
        notice = notice.replace(b"on paper", b"on [  2.000000] kernel fixture\npaper")
    stream.write(notice)
    stream.write(display + b"\n")
    assert prompt(b"Enter the recovery key to check your copy, or an empty line to skip:") == key
else:
    pin = prompt(b"Enter PIN:")
    assert pin == secret["pin"].encode()
    key = secret["recovery"].encode()
if mode == "wrong-pin":
    stream.write(b"Enter PIN:")
    while True:
        time.sleep(1)
if mode == "leak-pin":
    for byte in pin:
        stream.write(bytes([byte]))
if mode == "leak-recovery":
    stream.write(key)
if mode.startswith("unsupported:"):
    stream.write(b"\n" + mode.partition(":")[2].encode() + b"\nmsd.fscmp: error=mount_failed\n")
    while True:
        time.sleep(1)
if mode == "guest-error":
    stream.write(b"msd.fscmp: error=environment_error_outer_data_mapper\n")
    while True:
        time.sleep(1)
if mode != "concatenated":
    stream.write(b"msd.fscmp: outer_data_ok schema=luks2-btrfs/1\n")
if phase == "run" and test in ("T2", "T3"):
    stream.write(b"msd.fscmp: workload-start mode=repeat\nmsd.fscmp: W4 bytes=33554432 cycle=0\n"
                 if test == "T2" else b"msd.fscmp: writer-start\nmsd.fscmp: T3_FSYNC_ACK seq=10\n")
else:
    stream.write(b"msd.fscmp: finished\n" if phase == "run" else b"msd.fscmp: recovery_finished\n")
while True:
    time.sleep(1)
