#!/usr/bin/env python3
"""Run the systemd boot, kernel-only powerfail and shutdown write gates serially."""

import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time


HERE = Path(__file__).resolve().parent
QEMU = HERE.parents[1] / "qemu"

HEALTH = r"""
set -eu
test "$(readlink /proc/1/exe)" = /usr/lib/systemd/systemd
awk '$2=="/run" && $3=="tmpfs" {print; ok++} END {exit ok!=1}' /proc/mounts
awk '$2=="/sys/fs/pstore" && $3=="pstore" && $4 ~ /(^|,)ro(,|$)/ {
    print; ok++
} END {exit ok!=1}' /proc/mounts
awk '/^slot=A init=systemd pstore_entries=0 kernel_tainted=[0-9]+ mem_avail_kb=[0-9]+ uptime_s=[0-9]+$/ {
    print; ok++
} END {exit ok!=1 || NR!=1}' /run/msd-boot-health.log
test "$(sysctl -n kernel.sysrq)" = 32
sysctl kernel.sysrq
failed_units=$(systemctl --failed --no-legend --no-pager)
test -z "$failed_units"
/usr/sbin/msd-syncfs /data
printf 'BOOT_HEALTH=1\n'
"""

MASKED = r"""
set -eu
unit=msd-powerfail.service
test "$(systemctl show -p LoadState --value "$unit")" = masked
test "$(systemctl show -p ActiveState --value "$unit")" = inactive
test "$(systemctl show -p ExecMainStartTimestampMonotonic --value "$unit")" = 0
systemctl show --no-pager -p LoadState -p ActiveState -p ExecMainStartTimestampMonotonic "$unit"
"""

BEFORE_GPIO = "set -eu\nsystemctl mask --runtime --now msd-powerfail.service\n" + MASKED + r"""
test "$(sysctl -n kernel.sysrq)" = 32
awk '$2=="/data" && $3=="btrfs" && $4 ~ /(^|,)rw(,|$)/ {
    print; ok++
} END {exit ok!=1}' /proc/mounts
"""

AFTER_GPIO = "set -eu\nudevadm settle --timeout=15\n" + MASKED + r"""
awk '$2=="/data" {print "DATA_AFTER=" $0}' /proc/mounts
if (umask 077; : > /data/.msd-cutover-test); then
    rm -f /data/.msd-cutover-test
    printf 'ROOT_WRITE=accepted\n'
else
    printf 'ROOT_WRITE=rejected\n'
fi
"""

SHUTDOWN_STAT = r"""
set -eu
printf 'SD_BEFORE_SHUTDOWN='
cat /sys/block/mmcblk0/stat
"""

WRITE_COUNTERS = ("wr_operations", "wr_bytes", "flush_operations", "unmap_operations", "unmap_bytes")
ANSI_CSI = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]")


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@contextmanager
def qmp(path):
    protocol = module(QEMU / "qmp-set-gpio.py")
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(path))
        with connection.makefile("rwb", buffering=0) as stream:
            if "QMP" not in protocol.receive(stream):
                raise ValueError("missing QMP greeting")
            def execute(name, arguments=None):
                try:
                    return protocol.command(stream, name, name, arguments)["return"]
                except RuntimeError as error:
                    raise ValueError(str(error)) from error
            execute("qmp_capabilities")
            yield execute


def counters(execute):
    blocks = execute("query-blockstats")
    if len(blocks) != 1:
        raise ValueError("expected one SD block device")
    stats = blocks[0]["stats"]
    return {key: stats[key] for key in WRITE_COUNTERS}


def data_mount_options(serial):
    mount = re.search(rb"^DATA_AFTER=\S+ /data btrfs (\S+) ", ANSI_CSI.sub(b"", serial), re.M)
    return mount[1].decode().split(",") if mount else []


def image_delta(before, after):
    if before.stat().st_size != after.stat().st_size:
        raise ValueError("SD size changed")
    sha_before, sha_after = hashlib.sha256(), hashlib.sha256()
    sectors = 0
    with before.open("rb") as left, after.open("rb") as right:
        while old := left.read(1024 * 1024):
            new = right.read(len(old))
            sha_before.update(old)
            sha_after.update(new)
            if old != new:
                sectors += sum(old[i:i + 512] != new[i:i + 512] for i in range(0, len(old), 512))
    return dict(bytes=before.stat().st_size, changed_sectors=sectors,
                sha256_before=sha_before.hexdigest(), sha256_after=sha_after.hexdigest())


def copy_image(source, target):
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", source, target], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout", default=1800, type=int)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    boot = module(QEMU / "boot-test.py")
    stage1 = module(HERE / "systemd-stage1.py")
    credentials = boot.serial_helpers().Credentials()
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0", ROOT_DEVICE="/dev/mmcblk0p5")
    facts = {}
    initialized = out / "initialized.img"
    copy_image(build / "images/sdcard.img", initialized)
    with initialized.open("r+b") as stream:
        stream.truncate(1 << (initialized.stat().st_size - 1).bit_length())

    def inspect_health(session, _path):
        text = session.admin("boot-health")
        if b"BOOT_HEALTH=1" not in text.splitlines():
            raise ValueError("missing boot health evidence")
        (out / "boot-health.log").write_bytes(text)

    def inspect_powerfail(session, path):
        evidence = out / "kernel-powerfail.log"
        evidence.write_bytes(session.admin("mask-powerfail"))
        with qmp(path) as execute:
            execute("qom-set", dict(path="/machine/soc/peripherals/gpio", property="pin6", value=False))
        session.receive(b"Emergency Remount complete", 30)
        after = session.admin("powerfail-data")
        with evidence.open("ab") as stream:
            stream.write(after)
        facts["kernel_powerfail"].update(root_write_rejected=b"ROOT_WRITE=rejected" in after.splitlines(),
                                         data_mount=data_mount_options(after))

    def inspect_shutdown(session, path):
        evidence = out / "shutdown-stat.log"
        evidence.write_bytes(session.admin("sd-before-shutdown"))
        with qmp(path) as execute:
            execute("stop")
            try:
                copy_image(shutdown_disk, before_shutdown)
                before = counters(execute)
            finally:
                execute("cont")
            start = len(session.text)
            session.admin("guest-poweroff")
            session.receive(b"reboot: Power down", 90)
            deadline = time.monotonic() + 10
            while execute("query-status")["status"] != "shutdown":
                if time.monotonic() >= deadline:
                    raise TimeoutError("QEMU did not enter guest shutdown state")
                session.pump()
            after = counters(execute)
            facts["shutdown"].update(qmp_before=before, qmp_after=after,
                                     qmp_delta={key: after[key] - before[key] for key in before})
            if re.search(rb"Failed (?:to )?(?:unmount|deactivat|stopp?|finaliz)|Job .* failed|Kernel panic",
                         session.text[start:]):
                raise ValueError("guest shutdown reported errors")

    def run(name, disk, fresh, run_env, admin, inspector):
        facts[name] = {}
        commands = {key: ("/bin/sh", "-c", script) for key, script in admin.items()}
        status, seconds = boot.supervise(
            out / f"{name}.log", out / "guest.qmp", [str(QEMU / "run-qemu.sh"), str(disk)],
            args.timeout, 10, dict(run_env, QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw"),
            credentials=credentials, fresh=fresh, login_mode="user",
            admin_commands=commands, inspector=inspector, preserve_evidence=True)
        facts[name].update(status=status, seconds=seconds)

    def report(name):
        (out / "result.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
        print(f"SYSTEMD_CUTOVER {name} {json.dumps(facts[name], sort_keys=True)}", flush=True)

    run("health", initialized, True, env, {"boot-health": HEALTH}, inspect_health)
    report("health")
    if facts["health"]["status"]:
        return 1

    powerfail_disk = out / "powerfail.img"
    copy_image(initialized, powerfail_disk)
    run("kernel_powerfail", powerfail_disk, False,
        dict(env, ROOT_DEVICE="/dev/mmcblk0p6", DTB_IMAGE=str(stage1.powerfail_dtb(build, out))),
        {"mask-powerfail": BEFORE_GPIO, "powerfail-data": AFTER_GPIO}, inspect_powerfail)
    serial = (out / "kernel_powerfail.log").read_bytes()
    gate = facts["kernel_powerfail"]
    gate.update(sysrq_remount=b"sysrq: Emergency Remount R/O" in serial,
                sysrq_complete=b"Emergency Remount complete" in serial,
                boot_warnings=len(re.findall(rb"cannot resolve /boot for sync:|sync of /boot failed:", serial)),
                userspace_ran=b"msd-powerfail: power-fail event received" in serial or
                              b"msd-powerfail: /data remounted read-only" in serial)
    if (not gate["sysrq_remount"] or not gate["sysrq_complete"] or gate["boot_warnings"]
            or gate["userspace_ran"] or not gate.get("root_write_rejected")
            or "ro" not in gate.get("data_mount", [])):
        gate["status"] = 1
    report("kernel_powerfail")

    shutdown_disk, before_shutdown = (out / name for name in ("shutdown.img", "before-shutdown.img"))
    copy_image(initialized, shutdown_disk)
    run("shutdown", shutdown_disk, False, dict(env, QEMU_EXTRA_ARGS="-no-shutdown", QEMU_WATCHDOG="1"),
        {"sd-before-shutdown": SHUTDOWN_STAT, "guest-poweroff": stage1.GUEST_POWEROFF}, inspect_shutdown)
    gate = facts["shutdown"]
    if before_shutdown.exists():
        gate.update(image_delta(before_shutdown, shutdown_disk))
    writes = gate.get("qmp_delta")
    if (writes is None or any(writes[key] != 0 for key in WRITE_COUNTERS if key != "flush_operations")
            or gate.get("changed_sectors") != 0):
        gate["status"] = 1
    report("shutdown")
    return int(any(gate["status"] for gate in facts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
