#!/usr/bin/env python3
"""Run isolated QEMU acceptance cases; keep all credentials in process memory."""

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
QEMU = ROOT / "board/cardputerzero/qemu"
N = 536870912
TIMEOUT = 1800


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SERIAL = load("acceptance_serial", QEMU / "serial-session.py")
BOOT = load("acceptance_boot", QEMU / "boot-test.py")
SHARED = BOOT.helpers()
PHASES = ("pin", "recovery", "grow", "format", "pin-slot", "slot-add", "open",
          "mkfs", "mount", "directory", "sync", "slot-check", "ready", "ready-fsync")
MATRIX = tuple(f"{phase}.{edge}.{occurrence}.{action}"
               for phase in PHASES for occurrence in ((1, 2, 3) if phase == "slot-check" else (1,))
               for edge in ("before", "after")
               for action in ("stop", "fail"))
SPECIAL = ("pending", "recovery-only", "pin-ten", "grow-tail", "gate", "health-busy",
           "unknown-tail-nonzero", "unknown-incomplete-header", "unknown-both-headers",
           "unknown-unknown-label", "unknown-read-eio", "grow-notify-failure")
FIELDS = ("case", "status", "seconds", "first_seconds", "restart_seconds",
          "observed_state", "expected_state", "ci_proposal", "error")


class AcceptanceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AcceptanceError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def public_json(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")


def table(image):
    return json.loads(subprocess.check_output(
        ["sfdisk", "--json", str(image)], stderr=subprocess.DEVNULL))["partitiontable"]["partitions"]


def copy_disk(source, destination):
    subprocess.run(["cp", "--sparse=always", str(source), str(destination)], check=True)


def offline_state(image, directory):
    partition = table(image)[6]
    start, size = partition["start"] * 512, partition["size"] * 512
    header = directory / "header-copy.img"
    with image.open("rb") as source, header.open("xb") as target:
        source.seek(start)
        target.write(source.read(min(16 * 1024 * 1024, size)))
        target.truncate(size)
    result = subprocess.run(["cryptsetup", "luksDump", str(header)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    (directory / "metadata.txt").write_bytes(result.stdout)
    if result.returncode == 0:
        match = re.search(rb"^Label:\s*(\S+)", result.stdout, re.M)
        label = match[1].decode("ascii") if match else ""
        return label if label in ("pending", "ready") else "invalid"
    with image.open("rb") as source:
        source.seek(start)
        zero = bytes(1024 * 1024)
        for _ in range(N // len(zero)):
            chunk = source.read(len(zero))
            if chunk != zero:
                return "invalid"
    return "empty"


def slot_fingerprint(image):
    start = table(image)[6]["start"] * 512
    with image.open("rb") as stream:
        stream.seek(start)
        header = stream.read(4096)
        size = int.from_bytes(header[8:16], "big")
        require(4096 < size <= 4 * 1024 * 1024, "invalid metadata size")
        metadata = json.loads(stream.read(size - 4096).rstrip(b"\0"))
        area = metadata["keyslots"]["1"]["area"]
        stream.seek(start + int(area["offset"]))
        return hashlib.sha256(stream.read(int(area["size"]))).hexdigest()


class Capture(SERIAL.Capture):
    def __init__(self, credentials, fresh, registry):
        self.registry = registry
        super().__init__(credentials, fresh)

    def check(self, final=False):
        super().check(final)
        for data in self.channels.values():
            text = bytes(data)
            if data is self.channels["serial"] and self.display is not None:
                a, b = self.display
                text = text[:a] + b"[recovery display removed]" + text[b:]
            for credentials in self.registry:
                values = [credentials.pin, credentials.password]
                if credentials.recovery:
                    key = credentials.recovery
                    groups = [key[i:i + 4] for i in range(0, 32, 4)]
                    values += [key, b" ".join(groups), b"-".join(groups)]
                    if re.search(rb"\s+".join(groups), text, re.I):
                        self.failed = True
                        raise SERIAL.PrivacyError("previous credential disclosure")
                if any(value.lower() in text.lower() for value in values if value):
                    self.failed = True
                    raise SERIAL.PrivacyError("credential disclosure")


class Session(SERIAL.Session):
    def __init__(self, process, address, credentials, fresh, registry, script):
        super().__init__(process, address, credentials, fresh)
        self.capture = Capture(credentials, fresh, registry)
        self.script = script
        self.reply_cursor = 0

    def authenticate(self):
        while self.auth < len(self.script):
            marker, value = self.script[self.auth]
            at = self.text.find(marker, self.reply_cursor)
            if at < 0:
                break
            self.reply_cursor = at + len(marker)
            selected = value() if callable(value) else value
            require(selected is not None, "credential not available")
            self.send(selected)
            self.auth += 1


def fresh_script(credentials):
    return [(b"Set a new PIN (4-64 printable ASCII characters):", lambda: credentials.pin),
            (b"Enter the new PIN again:", lambda: credentials.pin),
            (b"Enter the recovery key to check your copy, or an empty line to skip:",
             lambda: credentials.recovery)]


class Guest:
    def __init__(self, directory, disk, credentials, registry, case="none", fresh=False, script=None,
                 allow_stop=False):
        self.directory, self.disk = directory, disk
        self.credentials, self.registry, self.case = credentials, registry, case
        self.fresh, self.script = fresh, script
        self.allow_stop = allow_stop
        self.process = self.session = None
        self.elapsed = 0
        self.counter = 0
        self.expected_diagnostics = set()

    def __enter__(self):
        self.directory.mkdir()
        self.temporary = tempfile.TemporaryDirectory(prefix="msd-accept-")
        temporary = Path(self.temporary.name)
        self.qmp = temporary / "qmp.sock"
        serial = temporary / "serial.sock"
        self.started = time.monotonic()
        environment = dict(os.environ)
        environment["OUTPUT_DIR"] = environment.get("OUTPUT_DIR") or str(ROOT / "output-r02-dev")
        for key in ("QEMU_DRIVE_FILE", "QEMU_DRIVE_FORMAT"):
            environment.pop(key, None)
        environment.update(QEMU_QMP_SOCKET=str(self.qmp), QEMU_SERIAL_SOCKET=str(serial),
                           QEMU_COPY_IMAGE="0", ROOT_DEVICE="/dev/mmcblk0p5",
                           QEMU_EXTRA_APPEND=f"msd.accept={self.case}")
        self.process = subprocess.Popen([str(QEMU / "run-qemu.sh"), str(self.disk)],
                                        env=environment, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, start_new_session=True)
        script = self.script
        if script is None:
            script = fresh_script(self.credentials) if self.fresh else [(b"Enter PIN:", self.credentials.pin)]
        self.session = Session(self.process, serial, self.credentials, self.fresh, self.registry, script)
        return self

    def wait(self, marker, timeout=TIMEOUT):
        self.session.receive(marker, timeout)

    def ready(self):
        self.wait(b"login:")
        require(b"MSD/Linux ready" in self.session.text, "login before readiness")
        require(self.session.auth == len(self.session.script), "authentication incomplete")
        self.session.data_auth_done = True
        self.session.login("root-dev", 30, prompt_seen=True)
        self.session.send(b"stty -echo")
        self.wait(b"# ", 30)

    def command(self, command, expected=0):
        self.counter += 1
        marker = f"MSD_ACCEPT_COMMAND_{self.counter}:".encode()
        self.session.send(command.encode() +
                          b"; rc=$?; printf '\\n" + marker + b"%s\\n' \"$rc\"")
        self.wait(marker, 180)
        self.wait(b"\n", 30)
        output = self.session.text
        match = re.search(re.escape(marker) + rb"(\d+)\r?\n", output)
        require(match is not None and int(match[1]) == expected, "guest command failed")
        return output

    def test_key(self, value, slot, success):
        self.counter += 1
        prefix = f"MSD_ACCEPT_KEY_{self.counter}".encode()
        command = (b"printf '\\n" + prefix + b"_INPUT\\n'; cryptsetup open --test-passphrase --tries 1 "
                   b"--key-file - --keyfile-size " + str(len(value)).encode() +
                   b" --key-slot " + str(slot).encode() + b" /dev/mmcblk0p7; "
                   b"rc=$?; printf '\\n" + prefix + b"_RESULT:%s\\n' \"$rc\"")
        self.session.send(command)
        self.wait(prefix + b"_INPUT\r\n", 30)
        self.wait(b"Enter passphrase for /dev/mmcblk0p7:", 30)
        self.session.send(value)
        self.wait(prefix + b"_RESULT:", 300)
        self.wait(b"\n", 30)
        match = re.search(re.escape(prefix) + rb"_RESULT:(\d+)\r?\n", self.session.text)
        require(match is not None and (int(match[1]) == 0) == success, "key acceptance mismatch")

    def __exit__(self, kind, _value, _traceback):
        state = dict(qmp_quit=False, reaped=False, returncode=None, fallback=[], error=None)
        try:
            if self.process.poll() is None:
                SHARED.qmp_quit(self.qmp, 5)
                state["qmp_quit"] = True
                SHARED.reap(self.process, 5)
            for number in (signal.SIGTERM, signal.SIGKILL):
                if self.process.poll() is None:
                    state["fallback"].append(signal.Signals(number).name)
                    SHARED.signal_group(self.process, number)
                    SHARED.reap(self.process, 5)
            state["returncode"] = self.process.poll()
            state["reaped"] = state["returncode"] is not None
            self.session.drain()
            data = self.session.capture.render()
            with (self.directory / "serial.log").open("xb") as stream:
                stream.write(data)
            require(not self.session.capture.failed, "privacy failure")
            checked = data
            if self.allow_stop or self.expected_diagnostics:
                checked = b"\n".join(line for line in data.splitlines()
                                     if not (self.allow_stop and
                                             line.strip() == b"Boot stopped. Safe to power off.") and
                                     line.strip() not in self.expected_diagnostics)
            check_path = self.directory / "checked.log"
            check_path.write_bytes(checked)
            checked_result = subprocess.run([str(QEMU / "check-serial-log.sh"), str(check_path)],
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            (self.directory / "log-check.txt").write_bytes(checked_result.stdout)
            require(checked_result.returncode == 0, "unexpected serial diagnostic")
            require(state["qmp_quit"] and state["reaped"] and not state["fallback"] and
                    state["returncode"] == 0, "unclean QEMU exit")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            state["error"] = type(error).__name__
            if self.process.poll() is None:
                SHARED.signal_group(self.process, signal.SIGKILL)
                SHARED.reap(self.process, 5)
            if not (self.directory / "serial.log").exists():
                self.session.capture.failed = True
                (self.directory / "serial.log").write_bytes(self.session.capture.render())
            if kind is None:
                raise
        finally:
            self.elapsed = round(time.monotonic() - self.started, 3)
            state["seconds"] = self.elapsed
            state["expected_diagnostics"] = [line.decode() for line in sorted(self.expected_diagnostics)]
            public_json(self.directory / "process.json", state)
            self.session.close()
            self.temporary.cleanup()


def stopped(guest, case):
    guest.wait(b"MSD_ACCEPT_HIT " + case.encode())
    if case.endswith(".fail"):
        guest.wait(b"Boot stopped. Safe to power off.", 30)
    end = time.monotonic() + 1
    while time.monotonic() < end:
        guest.session.pump()
    tail = guest.session.text.split(b"MSD_ACCEPT_HIT " + case.encode(), 1)[1]
    require(b"MSD_ACCEPT_EVENT " not in tail, "operation continued after injection")
    require(b"MSD/Linux ready" not in guest.session.text and b"login:" not in guest.session.text,
            "init continued after injection")


def probe(directory, disk, credentials, registry):
    expected = offline_state(disk, directory)
    with Guest(directory / "restart", disk, credentials, registry,
               case="classify.after.1.stop", script=[]) as guest:
        guest.wait(b"MSD_ACCEPT_HIT classify.after.1.stop")
        match = re.search(rb"MSD_ACCEPT_STATE (\w+)", guest.session.text)
        require(match is not None, "classification missing")
        observed = match[1].decode()
        require(observed == expected, "reboot classification mismatch")
        require(b"Set a new PIN" not in guest.session.text, "probe entered helper")
    return expected, observed, guest.elapsed


def matrix_case(case, fixture, directory):
    credentials = SERIAL.Credentials()
    registry = [credentials]
    disk = directory / "disk.img"
    copy_disk(fixture, disk)
    with Guest(directory / "first", disk, credentials, registry, case=case, fresh=True,
               allow_stop=case.endswith(".fail")) as guest:
        stopped(guest, case)
    expected, observed, restart = probe(directory, disk, credentials, registry)
    return dict(first_seconds=guest.elapsed, restart_seconds=restart,
                observed_state=observed, expected_state=expected)


def initialized(directory, disk, credentials, registry):
    with Guest(directory, disk, credentials, registry, fresh=True) as guest:
        guest.ready()
        guest.command("printf 'stage3-data-v1\\n' >/data/msd-accept-marker && msd-syncfs /data")
        guest.command("msd-accept-fixture inspect")
        require(b"label=ready slots=3" in guest.session.text, "initial slots incorrect")
    return guest.elapsed


def pending_case(fixture, directory, tail=False):
    old = SERIAL.Credentials()
    registry = [old]
    disk = directory / "disk.img"
    copy_disk(fixture, disk)
    point = "grow.after.1.stop" if tail else "slot-add.after.1.stop"
    with Guest(directory / "first", disk, old, registry, case=point, fresh=True) as first:
        stopped(first, point)
    if tail:
        offset = table(disk)[6]["start"] * 512 + N + 4096
        with disk.open("r+b") as stream:
            stream.seek(offset)
            stream.write(b"X")
    old_fingerprint = None if tail else slot_fingerprint(disk)
    new = SERIAL.Credentials()
    registry.append(new)
    with Guest(directory / "reinitialize", disk, new, registry, fresh=True) as guest:
        guest.ready()
        if not tail:
            require(b"Initialization was interrupted." in guest.session.text, "pending warning missing")
            require(old.recovery != new.recovery, "recovery was reused")
            guest.test_key(old.pin, 0, False)
            guest.test_key(old.recovery, 1, False)
        guest.command("msd-accept-fixture inspect")
        require(b"label=ready slots=3" in guest.session.text, "reinitialization incomplete")
    if not tail:
        require(slot_fingerprint(disk) != old_fingerprint, "old keyslot retained")
    return dict(first_seconds=first.elapsed, restart_seconds=guest.elapsed,
                observed_state="ready", expected_state="ready")


def recovery_case(fixture, directory, ten=False):
    old, new, wrong = SERIAL.Credentials(), SERIAL.Credentials(), SERIAL.Credentials()
    registry = [old, new, wrong]
    disk = directory / "disk.img"
    copy_disk(fixture, disk)
    first_time = initialized(directory / "initialize", disk, old, registry)
    if not ten:
        with Guest(directory / "drop-pin", disk, old, registry) as guest:
            guest.ready()
            guest.command("msd-accept-fixture drop-pin && msd-accept-fixture inspect")
            require(b"label=ready slots=2" in guest.session.text, "recovery-only fixture incorrect")
    fingerprint = slot_fingerprint(disk)
    new.recovery = old.recovery
    script = []
    if ten:
        script.extend([(b"Enter PIN:", b""), (b"Use the recovery key? Type yes to confirm:", b"no")])
        script.extend([(b"Enter PIN:", wrong.pin)] * 9)
        script.extend([(b"Enter PIN:", b""), (b"Use the recovery key? Type yes to confirm:", b"no"),
                       (b"Enter PIN:", wrong.pin)])
    script.extend([(b"Enter recovery key:", lambda: old.recovery),
                   (b"Set a new PIN (4-64 printable ASCII characters):", new.pin),
                   (b"Enter the new PIN again:", new.pin)])
    with Guest(directory / "recover", disk, new, registry, script=script) as guest:
        guest.ready()
        text = guest.session.text
        if ten:
            matches = re.findall(rb"MSD_ACCEPT_AUTH failures=(\d+) slots=(\d+)", text)
            require(matches == [(str(i).encode(), b"3") for i in range(1, 11)],
                    "PIN failure count or slot preservation mismatch")
            notice = text.index(b"PIN is no longer available. A recovery key is required.")
            require(notice < text.index(b"Enter recovery key:"), "recovery prompt before notice")
            ninth = text.index(b"MSD_ACCEPT_AUTH failures=9 slots=3")
            removal = text.index(b"Removing PIN slot")
            tenth = text.index(b"MSD_ACCEPT_AUTH failures=10 slots=3")
            require(ninth < tenth < removal, "PIN slot removed before tenth failure")
        else:
            require(b"Enter PIN:" not in text, "recovery-only boot requested PIN")
        guest.command("test \"$(cat /data/msd-accept-marker)\" = stage3-data-v1 && msd-accept-fixture inspect")
        require(b"label=ready slots=3" in guest.session.text, "restored slots incorrect")
        guest.test_key(old.pin, 0, False)
        guest.test_key(new.pin, 0, True)
        guest.test_key(old.recovery, 1, True)
    require(slot_fingerprint(disk) == fingerprint, "recovery slot ciphertext changed")
    with Guest(directory / "new-pin-restart", disk, new, registry) as final:
        final.ready()
        final.command("test \"$(cat /data/msd-accept-marker)\" = stage3-data-v1")
    return dict(first_seconds=first_time, restart_seconds=guest.elapsed + final.elapsed,
                observed_state="ready-slots-3", expected_state="ready-slots-3")


def rejected(guest):
    guest.wait(b"Boot stopped. Safe to power off.")
    text = guest.session.text
    require(b"Set a new PIN" not in text and b"Enter PIN:" not in text and
            b"Formatting LUKS2" not in text and b"MSD/Linux ready" not in text,
            "rejected state advanced")
    require(b"mapper=1" not in text, "unexpected mapper")


def unknown_case(fixture, directory, selected):
    elapsed = 0
    for kind in (selected,):
        registry = [SERIAL.Credentials()]
        credentials = registry[0]
        case_dir = directory / kind
        case_dir.mkdir()
        disk = case_dir / "disk.img"
        copy_disk(fixture, disk)
        start = table(disk)[6]["start"] * 512
        if kind in ("both-headers", "unknown-label"):
            elapsed += initialized(case_dir / "initialize", disk, credentials, registry)
            if kind == "unknown-label":
                with Guest(case_dir / "mutate", disk, credentials, registry) as guest:
                    guest.ready()
                    guest.command("msd-accept-fixture unknown-label")
            else:
                with disk.open("r+b") as stream:
                    stream.seek(start + 8)
                    second = int.from_bytes(stream.read(8), "big")
                    require(4096 <= second <= 4 * 1024 * 1024, "invalid header offset")
                    for offset in (start, start + second):
                        stream.seek(offset)
                        stream.write(b"XXXXXX")
        elif kind == "tail-nonzero":
            with disk.open("r+b") as stream:
                stream.seek(start + N - 1)
                stream.write(b"X")
        elif kind == "incomplete-header":
            with disk.open("r+b") as stream:
                stream.seek(start)
                stream.write(b"LUKS\xba\xbe\x00\x02")
        with Guest(case_dir / "reject", disk, credentials, registry,
                   case="read-eio" if kind == "read-eio" else "none", script=[],
                   allow_stop=True) as guest:
            rejected(guest)
            require(b"MSD_ACCEPT_STATE invalid" in guest.session.text, "invalid state not classified")
        elapsed += guest.elapsed
    return dict(first_seconds=elapsed, restart_seconds=0, observed_state="invalid", expected_state="invalid")


def gate_case(fixture, directory):
    credentials = SERIAL.Credentials()
    disk = directory / "disk.img"
    copy_disk(fixture, disk)
    before = digest(disk)
    with Guest(directory / "reject", disk, credentials, [credentials], case="gate-fail", script=[],
               allow_stop=True) as guest:
        rejected(guest)
        require(b"MSD_ACCEPT_GATE_BLOCKED" in guest.session.text, "gate fault not reached")
        require(b"MSD_ACCEPT_STATE " not in guest.session.text, "coordinator started after gate failure")
    require(digest(disk) == before, "gate failure wrote disk")
    public_json(directory / "disk-hash.json", {"before": before, "after": digest(disk)})
    return dict(first_seconds=guest.elapsed, restart_seconds=0, observed_state="gate-stopped", expected_state="gate-stopped")


def health_case(fixture, directory):
    credentials = SERIAL.Credentials()
    disk = directory / "disk.img"
    copy_disk(fixture, disk)
    first_time = initialized(directory / "initialize", disk, credentials, [credentials])
    with Guest(directory / "health", disk, credentials, [credentials]) as guest:
        guest.ready()
        guest.command("test ! -e /etc/init.d/S10mdev && { test ! -e /proc/sys/kernel/hotplug || "
                      "test -z \"$(cat /proc/sys/kernel/hotplug)\"; } && msd-data-boot health")
        guest.command("blockdev --rereadpt /dev/mmcblk0", expected=1)
        guest.command("partx --update --nr 7:7 /dev/mmcblk0 && blockdev --getsize64 /dev/mmcblk0p7")
        guest.command("sfdisk --dump /dev/mmcblk0; "
                      "test \"$(($(cat /sys/class/block/mmcblk0p7/start) + "
                      "$(cat /sys/class/block/mmcblk0p7/size)))\" = "
                      "\"$(cat /sys/class/block/mmcblk0/size)\"")
        guest.command("umount /data && mount -t btrfs -o noatime,nodev,nosuid,compress=zstd:3 /dev/dm-0 /data && msd-data-boot health")
        guest.command("rm /run/msd-ready && MSD_RAUC_LIBEXEC_DIR=/usr/libexec/msd-accept-bin "
                      "PATH=/usr/libexec/msd-accept-bin:$PATH "
                      "/etc/init.d/S99msd-health start", expected=1)
        require(b"MSD_ACCEPT_REBOOT" in guest.session.text and
                b"Finalizing trial slot: 100%." not in guest.session.text,
                "missing marker allowed mark-good")
        guest.command("touch /run/msd-ready && MSD_RAUC_LIBEXEC_DIR=/usr/libexec/msd-accept-bin "
                      "PATH=/usr/libexec/msd-accept-bin:$PATH "
                      "/etc/init.d/S99msd-health start")
        require(b"Finalizing trial slot: 100%." in guest.session.text and
                b"Raising version floor: 100%." in guest.session.text, "healthy mapper rejected")
        guest.command("modprobe loop && truncate -s 256M /run/other.img && losetup /dev/loop0 /run/other.img && mkfs.btrfs -f /dev/loop0")
        guest.command("umount /data && mount -t btrfs /dev/loop0 /data")
        guest.command("msd-data-boot health", expected=1)
        guest.command("umount /data && mke2fs -F -t ext4 /dev/loop0 && mount -t ext4 /dev/loop0 /data")
        guest.command("msd-data-boot health", expected=1)
    return dict(first_seconds=first_time, restart_seconds=guest.elapsed,
                observed_state="health-rejections", expected_state="health-rejections")


def grow_notify_failure(fixture, directory):
    credentials = SERIAL.Credentials()
    disk = directory / "disk.img"
    copy_disk(fixture, disk)
    with Guest(directory / "first", disk, credentials, [credentials], case="grow-notify-failure",
               fresh=True, allow_stop=True) as guest:
        guest.wait(b"MSD_ACCEPT_TABLE_CONFLICT")
        guest.wait(b"Boot stopped. Safe to power off.", 180)
        text = guest.session.text
        expected = b"msd-data-partition-grow: cannot notify the kernel about partition 7"
        require(expected in text, "real kernel notification failure not reached")
        require(b"MSD_ACCEPT_EVENT format.before" not in text and
                b"MSD_ACCEPT_EVENT grow.after" not in text and b"login:" not in text,
                "grow notification failure advanced")
        guest.expected_diagnostics.add(expected)
    expected, observed, restart = probe(directory, disk, credentials, [credentials])
    return dict(first_seconds=guest.elapsed, restart_seconds=restart,
                observed_state=observed, expected_state=expected)


def run_case(case, fixture, output):
    started = time.monotonic()
    directory = output / case
    directory.mkdir()
    result = dict.fromkeys(FIELDS, "")
    result.update(case=case, status="failed", ci_proposal="manual-periodic")
    try:
        if case in MATRIX:
            details = matrix_case(case, fixture, directory)
        elif case == "pending":
            details = pending_case(fixture, directory)
        elif case == "grow-tail":
            details = pending_case(fixture, directory, tail=True)
        elif case in ("recovery-only", "pin-ten"):
            details = recovery_case(fixture, directory, ten=case == "pin-ten")
        elif case.startswith("unknown-"):
            details = unknown_case(fixture, directory, case.removeprefix("unknown-"))
        elif case == "gate":
            details = gate_case(fixture, directory)
        elif case == "health-busy":
            details = health_case(fixture, directory)
        elif case == "grow-notify-failure":
            details = grow_notify_failure(fixture, directory)
        else:
            raise ValueError("unknown case")
        result.update(details, status="passed")
    except Exception as error:
        result["error"] = (str(error) if isinstance(error, AcceptanceError) else type(error).__name__)
    result["seconds"] = round(time.monotonic() - started, 3)
    if result["status"] == "passed" and case in ("gate", "pending", "recovery-only", "health-busy",
                                                 "sync.after.1.fail", "ready-fsync.before.1.fail"):
        result["ci_proposal"] = "per-pr-candidate"
    public_json(directory / "result.json", result)
    return result


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=MATRIX + SPECIAL)
    parser.add_argument("--exclude", action="append", choices=MATRIX + SPECIAL, default=[])
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    fixture, output = args.fixture.resolve(), args.destination.resolve()
    try:
        SERIAL.require_development_image(fixture)
    except ValueError as error:
        parser.error(str(error))
    output.mkdir()
    cases = [case for case in (args.case or list(MATRIX + SPECIAL)) if case not in args.exclude]
    require(len(set(cases)) == len(cases), "duplicate cases")
    public_json(output / "plan.json", {"cases": cases, "deadline": TIMEOUT, "jobs": args.jobs,
                                      "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                      "fixture_sha256": digest(fixture),
                                      "source_sha256": {p.name: digest(p) for p in HERE.iterdir() if p.is_file()}})
    failed = False
    with (output / "results.csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        stream.flush()
        with ProcessPoolExecutor(max_workers=args.jobs) as executor:
            futures = {executor.submit(run_case, case, fixture, output): case for case in cases}
            for future in as_completed(futures):
                result = future.result()
                writer.writerow(result)
                stream.flush()
                print(json.dumps(result), flush=True)
                if result["status"] != "passed":
                    failed = True
                    for remaining in futures:
                        remaining.cancel()
                    break
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
