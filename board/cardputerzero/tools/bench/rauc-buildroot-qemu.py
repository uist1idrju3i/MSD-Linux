#!/usr/bin/env python3
"""Inspect the installed RAUC and measure idle SD writes in an authenticated guest."""

import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import tempfile
import time


ROOT = Path(__file__).resolve().parents[4]
BOOT = ROOT / "board/cardputerzero/qemu/boot-test.py"


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def sd_counter(reply):
    if not isinstance(reply, list) or len(reply) != 1:
        raise ValueError("expected exactly one SD block backend")
    if not isinstance(reply[0], dict) or not isinstance(reply[0].get("stats"), dict):
        raise ValueError("missing SD statistics")
    device = reply[0].get("device")
    count = reply[0]["stats"].get("wr_bytes")
    if not isinstance(device, str) or not device or type(count) is not int or count < 0:
        raise ValueError("missing or invalid SD write counter")
    return {"device": device, "wr_bytes": count}


def write_delta(before, after):
    if before["device"] != after["device"] or after["wr_bytes"] < before["wr_bytes"]:
        raise ValueError("SD backend changed or write counter decreased")
    return after["wr_bytes"] - before["wr_bytes"]


def sd_node_counters(snapshot, disk):
    names = {node["node-name"] for node in snapshot["nodes"]
             if node.get("image", {}).get("filename") == str(disk)}
    if not names:
        raise ValueError("SD image has no matching QMP node")
    counters = {}

    def visit(value):
        if isinstance(value, dict):
            name = value.get("node-name")
            if name in names and "stats" in value:
                counter = sd_counter([{"device": name, "stats": value["stats"]}])
                if name in counters and counters[name] != counter:
                    raise ValueError("inconsistent SD node statistics")
                counters[name] = counter
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(snapshot["node_stats"])
    if not counters:
        raise ValueError("SD image nodes have no statistics")
    return counters


def guest_counter(text):
    values = re.findall(r"^MSD_SD_SECTORS=([0-9]+)\r?$", text, re.M)
    if len(values) != 1:
        raise ValueError("missing or ambiguous guest SD statistics")
    return {"device": "guest:mmcblk0", "wr_bytes": int(values[0]) * 512}


def qmp_snapshot(path):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(path))
        with connection.makefile("rwb", buffering=0) as stream:
            def receive():
                line = stream.readline(1024 * 1024)
                if not line.endswith(b"\n"):
                    raise ValueError("incomplete QMP response")
                return json.loads(line)

            greeting = receive()
            if not isinstance(greeting, dict) or "QMP" not in greeting:
                raise ValueError("missing QMP greeting")
            result = {}
            requests = (("capabilities", "qmp_capabilities", {}),
                        ("devices", "query-blockstats", {}),
                        ("nodes", "query-named-block-nodes", {}),
                        ("node_stats", "query-blockstats", {"query-nodes": True}))
            for number, (name, command, arguments) in enumerate(requests):
                connection.sendall(json.dumps({"execute": command, "arguments": arguments,
                                               "id": number}).encode() + b"\n")
                for _ in range(100):
                    response = receive()
                    if not isinstance(response, dict):
                        raise ValueError("invalid QMP message")
                    if response.get("id") == number:
                        break
                else:
                    raise ValueError("missing QMP command response")
                if "error" in response or "return" not in response:
                    raise ValueError("QMP command failed")
                result[name] = response["return"]
            return result


def idle_windows(sample, control, pause, seconds, receipt=None):
    result = {} if receipt is None else receipt
    result.update(control={"before": sample()}, idle=[])
    control()
    result["control"]["after"] = sample()
    control_bytes = write_delta(result["control"]["before"], result["control"]["after"])
    result["control"]["write_bytes"] = control_bytes
    if control_bytes <= 0:
        raise ValueError("write meter did not detect the explicit control write")
    for number in range(2):
        window = {"window": number + 1, "seconds": seconds, "before": sample()}
        result["idle"].append(window)
        pause(seconds)
        window["after"] = sample()
        count = write_delta(window["before"], window["after"])
        window["write_bytes"] = count
        if count:
            raise ValueError(f"idle SD write detected in window {number + 1}: {count} bytes")
    return result


class GuestProbe:
    def __init__(self, seconds, disk):
        self.seconds = seconds
        self.disk = disk
        self.receipt = {"commands": [], "status": "not-started"}

    def command(self, session, command, expected=0):
        number = len(self.receipt["commands"])
        begin = f"MSD_RAUC_{number}_BEGIN"
        end = f"MSD_RAUC_{number}_STATUS="
        finished = f"MSD_RAUC_{number}_END"
        start = len(session.text)
        session.send((f"printf '\\n{begin}\\n'; ({command}); rc=$?; "
                      f"printf '\\n{end}%s\\n{finished}\\n' \"$rc\"").encode())
        session.receive((finished + "\r\n").encode(), 60)
        text = session.text[start:].decode(errors="replace")
        status = re.findall(rf"^{re.escape(end)}([0-9]+)\r?$", text, re.M)
        self.receipt["commands"].append({"command": command, "expected_status": expected,
                                         "output": text})
        if status != [str(expected)]:
            raise ValueError("guest command did not return its expected status")
        return text

    def __call__(self, session, qmp_path):
        try:
            self.inspect(session, qmp_path)
        except (OSError, ValueError) as error:
            self.receipt.update(status="failed", error=str(error))
            raise

    def inspect(self, session, qmp_path):
        self.receipt["status"] = "running"
        expected = json.loads((ROOT / "docs/research/component-options/rauc-inventory.json").read_text())["tag"][1:]
        text = self.command(session, "rauc --version")
        if not re.search(rf"^rauc {re.escape(expected)}\r?$", text, re.M):
            raise ValueError("installed RAUC has the wrong version")
        self.command(session, "id msd-fetch && test \"$(id -u msd-fetch)\" -eq 201 && "
                     "test \"$(id -g msd-fetch)\" -eq 201")
        self.command(session, "modprobe nbd && test -d /sys/module/nbd")
        self.command(session, "command -v pidof >/dev/null")
        self.command(session, "test -f /usr/lib/rauc/system.conf && "
                     "test ! -e /etc/rauc/system.conf && test ! -e /run/rauc/system.conf && "
                     "test ! -e /usr/lib/rauc/ca.pem && "
                     "test ! -e /usr/libexec/msd/rauc-bootloader && "
                     "test -x /bin/sh && ! /bin/sh -c ': >> /usr/lib/rauc/system.conf' 2>/dev/null")
        self.command(session, "cat /usr/lib/rauc/system.conf")
        self.command(session, "test ! -e /data/rauc && ! pidof rauc")
        text = self.command(session, "rauc -d info /run/msd-rauc-missing.raucb", expected=1)
        if ("Using system config file /usr/lib/rauc/system.conf" not in text or
                "No such file: /run/msd-rauc-missing.raucb" not in text):
            raise ValueError("rauc info did not reach the missing bundle after configuration parsing")
        self.command(session, "test ! -e /data/rauc && ! pidof rauc && sync")

        self.measure_writes(session, qmp_path)
        self.command(session, "test ! -e /data/rauc && ! pidof rauc")
        self.receipt["status"] = "passed"

    def measure_writes(self, session, qmp_path):
        def control():
            self.command(session, "printf 'RAUC idle meter: explicit control write / 計測器の対照書込み\\n'; "
                         "dd if=/dev/zero of=/data/.rauc-idle-meter-control bs=4096 count=16 "
                         "oflag=direct conv=fsync && sync && sleep 3 && "
                         "rm /data/.rauc-idle-meter-control && sync && sleep 3")

        def sample_guest():
            text = self.command(session, "awk '{print \"MSD_SD_SECTORS=\" $7}' "
                                "/sys/class/block/mmcblk0/stat")
            return guest_counter(text)

        self.command(session, "awk '$2 == \"/data\" && $3 == \"btrfs\" {found=1} "
                     "END {exit !found}' /proc/mounts && test -b /dev/mmcblk0")
        diagnostic = self.receipt["meter_diagnostic"] = {}
        diagnostic["qmp_before"] = qmp_snapshot(qmp_path)
        diagnostic["guest_before"] = sample_guest()
        control()
        diagnostic["guest_after"] = sample_guest()
        diagnostic["qmp_after"] = qmp_snapshot(qmp_path)
        disk = self.disk
        before = sd_node_counters(diagnostic["qmp_before"], disk)
        after = sd_node_counters(diagnostic["qmp_after"], disk)
        if before.keys() != after.keys():
            raise ValueError("SD node set changed")
        diagnostic["qmp_deltas"] = {name: write_delta(before[name], after[name]) for name in before}
        diagnostic["guest_write_bytes"] = write_delta(diagnostic["guest_before"], diagnostic["guest_after"])
        if diagnostic["guest_write_bytes"] <= 0:
            raise ValueError("direct control write did not reach the guest SD device")
        working = sorted(name for name, count in diagnostic["qmp_deltas"].items() if count > 0)
        if working:
            node = working[0]
            diagnostic["selected_meter"] = "qmp:" + node

            def sample():
                return sd_node_counters(qmp_snapshot(qmp_path), disk)[node]
        else:
            diagnostic["selected_meter"] = "guest:mmcblk0/stat:field7*512"
            sample = sample_guest

        self.receipt["writes"] = {}
        idle_windows(sample, control, time.sleep, self.seconds,
                     receipt=self.receipt["writes"])


def probe_environment(disk):
    return dict(os.environ, ROOT_DEVICE="/dev/mmcblk0p5", ROOT_FSTYPE="squashfs",
                OUTPUT_DIR=os.environ.get("OUTPUT_DIR") or str(ROOT / "output-r02-dev"),
                QEMU_LOGIN_MODE="root-dev",
                QEMU_COPY_IMAGE="0", QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw",
                QEMU_EXTRA_ARGS="", QEMU_EXTRA_APPEND="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path,
                        default=Path(os.environ.get("OUTPUT_DIR") or ROOT / "output-r02-dev") / "images/sdcard.img")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--idle-seconds", type=float, default=60)
    parser.add_argument("--boot-timeout", type=float, default=1800)
    args = parser.parse_args()
    if not (math.isfinite(args.idle_seconds) and 0 < args.idle_seconds <= 600
            and math.isfinite(args.boot_timeout) and 0 < args.boot_timeout <= 3600):
        parser.error("invalid observation or boot timeout")
    spec = importlib.util.spec_from_file_location("rauc_probe_boot", BOOT)
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    try:
        boot.serial_helpers().require_development_image(args.image)
    except ValueError as error:
        parser.error(str(error))
    args.output_dir.mkdir(parents=True, exist_ok=False)
    disk = args.output_dir.resolve() / "disk.img"
    shutil.copyfile(args.image, disk)
    size = disk.stat().st_size
    with disk.open("r+b") as stream:
        stream.truncate(1 << max(0, size - 1).bit_length())
    environment = probe_environment(disk)
    probe = GuestProbe(args.idle_seconds, disk)
    probe.receipt["input_image_sha256"] = digest(args.image)
    probe.receipt["padded_disk_before_sha256"] = digest(disk)
    with tempfile.TemporaryDirectory(prefix="rauc-qemu-", dir="/tmp") as temporary:
        status, elapsed = boot.supervise(args.output_dir / "serial.log", Path(temporary) / "qmp.sock",
                                        [str(BOOT.parent / "run-qemu.sh"), str(disk)],
                                        args.boot_timeout, 5, environment, inspector=probe)
    if status == 0 and not boot.check_boot_log(args.output_dir / "serial.log", "/dev/mmcblk0p5", ""):
        status = 1
    probe.receipt.update(seconds=elapsed, exit_code=status, probe_status=probe.receipt["status"],
                         status="passed" if status == 0 else "failed")
    probe.receipt["disk_after_sha256"] = digest(disk)
    (args.output_dir / "result.json").write_text(json.dumps(probe.receipt, indent=2) + "\n")
    print(f"RAUC guest probe: {'passed' if status == 0 else 'failed'} exit={status}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
