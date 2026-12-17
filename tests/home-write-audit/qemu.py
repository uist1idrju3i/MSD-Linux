#!/usr/bin/env python3
"""Fixture-only HOME write audit; product image and account policy stay intact."""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def split_sudo_prompt(value, prompt):
    if value.startswith(b"sudo -k -p '"):
        cut = len(prompt) // 2
        value = value.replace(prompt, prompt[:cut] + b"''" + prompt[cut:], 1)
    return value


def login_user(session, mode, timeout=30, prompt_seen=False):
    if mode != "user" or not session.data_auth_done or not session.account_setup_done:
        raise ValueError("initialized product user required")
    if not prompt_seen:
        session.receive(b"login:", timeout)
    session._send(b"muromi")
    session.receive(b"Password:", timeout)
    session._send(session.capture.credentials.password)
    session.receive(b"$ ", timeout)
    for option in (b"-u", b"-g"):
        session._send(b"id " + option)
        session.receive(b"\n1000\r\n", timeout)
        session.receive(b"$ ", timeout)
    session.login_mode = mode


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("positive repeat count required")
    args.out.mkdir(parents=True, exist_ok=False)
    build, out = args.build.resolve(), args.out.resolve()
    image = out / "disk.img"
    shutil.copyfile(build / "images/sdcard.img", image)
    with image.open("r+b") as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    boot = module("home_audit_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    serial = boot.serial_helpers()
    original = serial.Session

    class Session(original):
        def _send(self, value):
            super()._send(split_sudo_prompt(value, serial.SUDO_PROMPT))

        def login(self, mode, timeout=30, prompt_seen=False):
            login_user(self, mode, timeout, prompt_seen)

        def verify_busybox_auth(self, timeout=30):
            pass

        def require_sudo_password(self, timeout=30):
            pass

        def admin(self, operation, timeout=30):
            if operation in ("root-locked", "policy-readonly", "no-nopasswd", "root-shell", "data-health"):
                return b""
            return super().admin(operation, timeout)

    serial.Session = Session
    boot.serial_helpers = lambda: serial
    inputs = [Path(__file__).resolve(), HERE / "observer.sh", build / "images/Image",
              build / "images/rootfs.squashfs", build / "images/bcm2710-rpi-3-b.dtb"]
    metadata = dict(repeats=args.repeats, product_modified=False,
                    sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs})
    (out / "inputs.json").write_text(json.dumps(metadata, indent=2) + "\n")

    def inspect(session, _socket):
        number = 0

        def command(text):
            nonlocal number
            number += 1
            marker = f"T59_CMD_{number}"
            session._send((text + "; printf '\\n" + marker + ":%s\\n' \"$?\"").encode())
            session.receive((marker + ":0\r\n").encode(), 90)

        def point(label):
            command("printf '%s\\n' " + label + " > /run/t59/request")
            session.receive(f"T59_POINT phase={label} state=done ".encode(), 150)
            session.receive(b"\n", 10)

        command("touch /tmp/t59-initial-reference; printf 'T59_INITIAL '; cat /sys/class/block/mmcblk0p7/stat; "
                "printf 'T59_INITIAL_DM '; cat /sys/class/block/dm-0/stat; "
                "printf 'T59_HOME=%s HISTFILE=%s\\n' \"$HOME\" \"$HISTFILE\"; sleep 30; "
                "printf 'T59_IDLE '; cat /sys/class/block/mmcblk0p7/stat; "
                "printf 'T59_IDLE_DM '; cat /sys/class/block/dm-0/stat; "
                "find \"$HOME\" -newer /tmp/t59-initial-reference -print")
        session.admin("identity", 60)
        command("sleep 5; printf 'T59_FIRST_SUDO '; cat /sys/class/block/mmcblk0p7/stat")
        command("HISTFILE=/tmp/t59-bootstrap-history; : > /tmp/t59-observer.b64")
        payload = base64.b64encode((HERE / "observer.sh").read_bytes()).decode()
        for offset in range(0, len(payload), 400):
            command("printf '%s' '" + payload[offset:offset + 400] + "' >> /tmp/t59-observer.b64")
        command("base64 -d /tmp/t59-observer.b64 > /tmp/t59-observer.sh")
        session.admin("observer", 60)
        if b"T59_OBSERVER_READY" not in session.text:
            session.receive(b"T59_OBSERVER_READY", 30)
        point("baseline")
        point("positive")
        point("cleanup")
        command("printf 'T59_MOUNTS\\n'; cat /proc/mounts; "
                "printf 'T59_PATHS\\n'; ls -ld /home /data/home/muromi /var/log /var/run /run; "
                "printf 'T59_ACCOUNTING\\n'; ls -l /var/log /run/utmp /var/run/utmp /run/sudo 2>/dev/null || true")
        point("bootstrap")
        previous = "bootstrap"
        for trial in range(args.repeats + 1):
            mode = "ram" if trial == args.repeats else "default"
            label = f"{mode}-{trial}"
            command("printf '%s\\n' exit-" + previous + " > /run/t59/request")
            session._send(b"exit")
            session.receive(b"login:", 60)
            session.receive(f"T59_POINT phase=exit-{previous} state=done ".encode(), 150)
            session.receive(b"\n", 10)
            session.login_mode = None
            session.login("user", 60, prompt_seen=True)
            if mode == "ram":
                command("HISTFILE=/run/t59/ram-history")
            command("printf 'T59_SESSION mode=" + mode + " HOME=%s HISTFILE=%s\\n' \"$HOME\" \"$HISTFILE\"")
            point("login-" + label)
            point("idle-" + label)
            command("pwd; id; printf 'hello\\n'; ls /etc >/dev/null")
            point("commands-" + label)
            session.admin("identity", 60)
            point("sudo-" + label)
            session._send(b"less /etc/services")
            session.receive(b"tcp", 30)
            session.connection.sendall(b"q")
            session.receive(b"$ ", 30)
            point("less-" + label)
            command("printf 'T59_SUBSTITUTION=%s\\n' \"$(printf probe)\"")
            point("substitution-" + label)
            previous = label
        command("printf '%s\\n' exit-ram-final > /run/t59/request")
        session._send(b"exit")
        session.receive(b"login:", 60)
        session.receive(b"T59_POINT phase=exit-ram-final state=done ", 150)
        session.receive(b"\n", 10)
        session.login_mode = None
        session.login("user", 60, prompt_seen=True)
        command("HISTFILE=/run/t59/final-history; cat /run/t59/samples; "
                "printf 'T59_FINAL_FILES\\n'; find \"$HOME\" -maxdepth 3 -exec stat -c '%n %s %Y' '{}' \\;")
        if len(re.findall(rb"T59_POINT phase=less-", session.text)) != 2 * (args.repeats + 1):
            raise ValueError("missing completed interactive sessions")
        print("T59_AUDIT_COMPLETE", flush=True)

    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p5", QEMU_EXTRA_APPEND="quiet")
    status, seconds = boot.supervise(out / "guest.log", out / "guest.qmp",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(image)], 2400, 10, env,
        inspector=inspect, login_mode="user", preserve_evidence=True,
        admin_commands={"observer": ("/bin/sh", "-c",
            "setsid /bin/sh /tmp/t59-observer.sh </dev/null >/run/t59-observer.log 2>&1 &")})
    (out / "result.json").write_text(json.dumps(dict(status=status, seconds=seconds)) + "\n")
    print(f"T59_QEMU status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
