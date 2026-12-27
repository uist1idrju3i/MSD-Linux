#!/usr/bin/env python3
"""Drive the watchdog trial's serial console without logging credentials."""

from bisect import bisect_left
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


HERE = Path(__file__).resolve().parent
MARKER = b"msd-wdtest: wdt state="
RESET = b"Booting Linux"
SECOND_BOOT = b"msd-wdtest: second boot"
READY = b"MSD/Linux ready"


def authenticate_restart(session):
    if not session.fresh:
        return
    text = session.text
    marker = text.find(MARKER)
    reset = text.find(RESET, marker + len(MARKER)) if marker >= 0 else -1
    if reset >= 0:
        session.fresh = False
        session.auth = 0
        session.auth_cursor = reset + len(RESET)


def observe(session, marker, start, timeout):
    deadline = time.monotonic() + timeout
    while True:
        if marker is not None:
            position = session.text.find(marker, start)
            if position >= 0:
                return position + len(marker)
        if session.process.poll() is not None or time.monotonic() >= deadline:
            return None
        session.pump(min(0.1, max(0, deadline - time.monotonic())))


def trial(session, mode, boot_timeout):
    marker = observe(session, MARKER, 0, boot_timeout)
    if marker is None:
        return "marker-timeout" if session.process.poll() is None else "marker-exit"
    if mode in ("stop", "kill9", "reboot"):
        reset = observe(session, RESET, marker, 30)
        if reset is None:
            return "reset-missing"
        deadline = time.monotonic() + boot_timeout
        second = observe(session, SECOND_BOOT, reset, boot_timeout)
        if second is None or observe(session, READY, second, deadline - time.monotonic()) is None:
            return "restart-not-ready"
    else:
        observe(session, None, 0, 60 if mode in ("none", "term") else 40)
    return "observed"


def save_log(path, capture, started, eof):
    capture.check(final=True)
    saved = time.monotonic_ns()
    lines = []
    for channel, content in capture.channels.items():
        received = capture.received[channel]
        offset = 0
        for raw in bytes(content).splitlines(keepends=True):
            end = offset + len(raw)
            index = bisect_left(received, (end,))
            stamp = received[index][1] if index < len(received) else saved
            if channel == "serial" and capture.display:
                first, last = capture.display
                if offset <= first < end:
                    raw = raw[:first - offset] + b"[recovery display removed]" + raw[last - offset:]
            lines.append((stamp, raw.decode("utf-8", errors="replace").rstrip("\r\n")))
            offset = end
    if eof is not None:
        lines.append((eof, "[host] serial EOF"))
    lines.sort(key=lambda line: line[0])
    path.write_text("".join(f"{(stamp - started) / 1e9:.9f} {line}\n" for stamp, line in lines),
                    encoding="utf-8")


def interrupt(_number, _frame):
    raise InterruptedError("watchdog session interrupted")


def main(log, mode, boot_timeout, disk):
    spec = importlib.util.spec_from_file_location("watchdog_serial", HERE / "serial-session.py")
    serial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(serial)
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    started = time.monotonic_ns()
    with tempfile.TemporaryDirectory(prefix="watchdog-qemu-") as temporary:
        address = Path(temporary) / "serial.sock"
        process = subprocess.Popen([HERE / "run-qemu.sh", disk], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                   env=dict(os.environ, QEMU_SERIAL_SOCKET=str(address), TMPDIR=temporary))
        session = serial.Session(process, address, serial.Credentials(), fresh=True, account_setup=True)
        session.before_authenticate = authenticate_restart
        natural = None
        try:
            try:
                observation = trial(session, mode, boot_timeout)
            except InterruptedError:
                observation = "interrupted"
            finally:
                natural = process.poll()
                if natural is None:
                    process.kill()
                process.wait()
            if observation != "interrupted":
                session.drain()
            save_log(log, session.capture, started, time.monotonic_ns() if session.serial_eof else None)
        except (OSError, ValueError) as error:
            log.write_text(f"harness: serial session failed ({type(error).__name__})\n", encoding="utf-8")
            print("session-failed", natural if natural is not None else "unknown")
            return 1
        finally:
            session.close()
        print("exited" if observation == "observed" and natural is not None else observation,
              natural if natural is not None else "killed")
    return int(observation == "interrupted")


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), Path(sys.argv[4])))
