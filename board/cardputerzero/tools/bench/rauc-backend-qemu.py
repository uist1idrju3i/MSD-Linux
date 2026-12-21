#!/usr/bin/env python3
"Measure custom-backend health on isolated, instrumented image copies."

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import signal
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[4]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PRIOR = load("rauc_meter", ROOT / "board/cardputerzero/tools/bench/rauc-buildroot-qemu.py")
BOOT = load("backend_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
BACKEND = "/usr/libexec/msd/rauc-bootloader"


class MeasurementInterrupted(Exception):
    pass


def environment(disk, build, dtb, slot, failure=False):
    result = PRIOR.probe_environment(disk)
    result.update(OUTPUT_DIR=str(build), KERNEL_IMAGE=str(build / "images/Image"),
                  DTB_IMAGE=str(dtb), ROOT_DEVICE=f"/dev/mmcblk0p{5 if slot == 'A' else 6}",
                  QEMU_EXTRA_APPEND=f"rauc.slot={slot}" + (" msd.measure-health-fail=1" if failure else ""),
                  QEMU_MACHINE="raspi3ap", QEMU_DTB_BLUETOOTH="0",
                  QEMU_WATCHDOG="1" if failure else "0", QEMU_ICOUNT="",
                  QEMU_SYSTEM_AARCH64="qemu-system-aarch64", QEMU_HASH_IMAGE="1")
    return result


def short_sockets():
    return tempfile.TemporaryDirectory(prefix="rauc3-", dir="/tmp")


def instrument(build, destination):
    tree = destination / "root"
    shutil.copytree(build / "target", tree, symlinks=True)
    common = '''#!/bin/sh
mkdir -p /run/rauc-measure
printf '%s\\n' "CALL LABEL $*" >> /run/rauc-measure/trace
'''
    for name in ("usr/bin/rauc", "usr/libexec/msd/rauc-bootloader"):
        path = tree / name
        original = path.with_name(path.name + ".measurement-original")
        path.rename(original)
        fake = ('if [ -n "${MSD_MEASURE_INFO_JSON:-}" ]; then cat "$MSD_MEASURE_INFO_JSON"; exit; fi\n'
                if name == "usr/bin/rauc" else "")
        path.write_text(common.replace("LABEL", name) + fake + f'exec /{original.relative_to(tree)} "$@"\n')
        path.chmod(0o755)
    health = tree / "etc/init.d/S99msd-health"
    original = tree / "usr/libexec/msd/measurement-health-original"
    health.rename(original)
    health.write_text('''#!/bin/sh
mkdir -p /run/rauc-measure
sync
printf 'MSD_HEALTH_BEFORE='
awk '{print $7}' /sys/class/block/mmcblk0/stat
case "$(cat /proc/cmdline)" in *msd.measure-health-fail=1*) rm -f /run/msd-ready ;; esac
/usr/libexec/msd/measurement-health-original "$@"
rc=$?
sync
printf 'MSD_HEALTH_AFTER='
awk '{print $7}' /sys/class/block/mmcblk0/stat
printf 'MSD_HEALTH_RC=%s\\n' "$rc"
cat /run/rauc-measure/trace 2>/dev/null
exit "$rc"
''')
    health.chmod(0o755)
    reboot = tree / "sbin/reboot"
    reboot.unlink()
    reboot.write_text('''#!/bin/sh
printf '\\nMSD_HEALTH_REBOOT_REQUESTED\\n'
exec /bin/busybox reboot "$@"
''')
    reboot.chmod(0o755)
    squashfs = destination / "instrumented.squashfs"
    subprocess.run([str(build / "host/bin/mksquashfs"), str(tree), str(squashfs),
                    "-noappend", "-all-root", "-comp", "zstd", "-b", "131072",
                    "-processors", "2", "-no-progress",
                    "-p", "dev/console c 0600 0 0 5 1"], check=True)
    return squashfs


def prepare_disk(source, output, squashfs):
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", source, output], check=True)
    with output.open("r+b") as stream:
        stream.truncate(1 << (source.stat().st_size - 1).bit_length())
    table = json.loads(subprocess.check_output(["sfdisk", "--json", str(output)]))["partitiontable"]
    entries = table["partitions"]
    with output.open("r+b") as stream:
        for number in (5, 6):
            entry = next(item for item in entries if item["node"] == str(output) + str(number))
            if squashfs.stat().st_size > entry["size"] * 512:
                raise ValueError("instrumented squashfs exceeds root slot")
            stream.seek(entry["start"] * 512)
            with squashfs.open("rb") as payload:
                shutil.copyfileobj(payload, stream)
    return entries


def dtb_for(build, destination, slot, trial):
    dtb = destination / f"{slot}-{trial}.dtb"
    shutil.copyfile(build / "images/bcm2710-rpi-cm0.dtb", dtb)
    put = str(build / "host/bin/fdtput")
    subprocess.run([put, "-p", "-c", str(dtb), "/chosen/bootloader"], check=True)
    subprocess.run([put, "-t", "x", str(dtb), "/chosen/bootloader", "partition",
                    str(2 if slot == "A" else 3)], check=True)
    subprocess.run([put, "-t", "x", str(dtb), "/chosen/bootloader", "tryboot", str(trial)], check=True)
    return dtb


def health_writes(text):
    values = {}
    for key in ("BEFORE", "AFTER", "RC"):
        matches = re.findall(rf"^MSD_HEALTH_{key}=([0-9]+)\r?$", text, re.M)
        if len(matches) != 1:
            raise ValueError(f"missing or ambiguous S99 measurement {key}")
        values[key] = int(matches[0])
    if values["AFTER"] < values["BEFORE"] or values["RC"]:
        raise ValueError("S99 failed or counters decreased")
    return (values["AFTER"] - values["BEFORE"]) * 512


def failure_run(output, disk, build, dtb, credentials, timeout):
    shared = BOOT.helpers()
    serial = BOOT.serial_helpers()
    result = {"reboot_requested": False, "kernel_restart": False, "guest_restarted": False, "qmp_quit": False,
              "returncode": None, "error": None, "interrupted": None}
    process = session = None
    spawning = False
    cleaning = False
    interrupted = None

    def interrupt(number, _frame):
        nonlocal interrupted
        interrupted = number
        if not spawning and not cleaning:
            raise MeasurementInterrupted(f"harness interrupted by signal {number}")

    signals = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
    handlers = {number: signal.signal(number, interrupt) for number in signals}
    try:
        with short_sockets() as temporary:
            qmp = Path(temporary) / "qmp.sock"
            address = Path(temporary) / "serial.sock"
            env = environment(disk, build, dtb, "B", failure=True)
            env.update(QEMU_QMP_SOCKET=str(qmp), QEMU_SERIAL_SOCKET=str(address))
            try:
                spawning = True
                try:
                    process = subprocess.Popen([str(BOOT.HERE / "run-qemu.sh"), str(disk)],
                                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                               start_new_session=True)
                finally:
                    spawning = False
                if interrupted is not None:
                    raise MeasurementInterrupted(f"harness interrupted by signal {interrupted}")
                session = serial.Session(process, address, credentials, fresh=False)
                session.receive(b"MSD_HEALTH_REBOOT_REQUESTED\r\n", timeout)
                result["reboot_requested"] = True
                session.receive(b"reboot: Restarting system", 60)
                result["kernel_restart"] = True
                session.receive(b"Enter PIN:", 300)
                result["guest_restarted"] = True
            except (OSError, ValueError, TimeoutError, MeasurementInterrupted) as error:
                result["error"] = repr(error)
            finally:
                cleaning = True
                if process is not None:
                    try:
                        shared.qmp_quit(qmp, 5)
                        result["qmp_quit"] = True
                        shared.reap(process, 5)
                    except (OSError, ValueError, TimeoutError):
                        pass
                    for number in (signal.SIGTERM, signal.SIGKILL):
                        if process.poll() is None:
                            shared.signal_group(process, number)
                            shared.reap(process, 5)
                    result["returncode"] = process.returncode
                if session is not None:
                    try:
                        session.drain()
                        session.save(output / "B-health-failure.log")
                    finally:
                        session.close()
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)
    if interrupted is not None:
        result["interrupted"] = interrupted
        result["error"] = repr(MeasurementInterrupted(f"harness interrupted by signal {interrupted}"))
    return result


class Inspect(PRIOR.GuestProbe):
    def __init__(self, disk, phase):
        super().__init__(0, disk)
        self.phase = phase

    def sample(self, session):
        return PRIOR.guest_counter(self.command(session,
            "awk '{print \"MSD_SD_SECTORS=\" $7}' /sys/class/block/mmcblk0/stat"))

    def inspect(self, session, qmp):
        self.receipt["status"] = "running"
        self.receipt["s99_write_bytes"] = health_writes(session.text.decode(errors="replace"))
        if self.phase in ("A-normal", "B-normal") and self.receipt["s99_write_bytes"]:
            raise ValueError("normal S99 wrote SD")
        self.command(session, "stat -c '%d' / && /bin/busybox stat -c '%d' / && "
                     "cat /proc/cmdline && od -An -t u1 /proc/device-tree/chosen/bootloader/partition && "
                     "od -An -t u1 /proc/device-tree/chosen/bootloader/tryboot")
        trace = self.command(session, "cat /run/rauc-measure/trace 2>/dev/null; true")
        if self.phase in ("A-normal", "B-normal") and re.search(r"^CALL ", trace, re.M):
            raise ValueError("normal startup called RAUC or backend")
        if self.phase == "B-tryboot" and "CALL usr/bin/rauc --conf=/usr/lib/rauc/system.conf status mark-good booted" not in trace:
            raise ValueError("tryboot did not call RAUC mark-good")
        self.command(session, "sync && sleep 3")
        before = self.sample(session)
        self.receipt["qmp_control_before"] = PRIOR.qmp_snapshot(qmp)
        self.command(session, "dd if=/dev/zero of=/data/.rauc-meter bs=4096 count=16 "
                     "oflag=direct conv=fsync && sync && sleep 3 && "
                     "rm /data/.rauc-meter && sync && sleep 3")
        control = PRIOR.write_delta(before, self.sample(session))
        if control <= 0:
            raise ValueError("positive control did not reach SD")
        self.receipt["control_bytes"] = control
        self.receipt["qmp_control_after"] = PRIOR.qmp_snapshot(qmp)
        nodes_before = PRIOR.sd_node_counters(self.receipt["qmp_control_before"], self.disk)
        nodes_after = PRIOR.sd_node_counters(self.receipt["qmp_control_after"], self.disk)
        self.receipt["qmp_control_bytes"] = {
            node: PRIOR.write_delta(counter, nodes_after[node]) for node, counter in nodes_before.items()}
        before = self.sample(session)
        primary = "A" if self.phase == "A-normal" else "B"
        b_state = "bad" if self.phase == "A-normal" else "good"
        self.command(session, f'p=$({BACKEND} get-primary) && a=$({BACKEND} get-state A) && '
                     f'b=$({BACKEND} get-state B) && '
                     "printf 'MSD_GET_PRIMARY=%s\\nMSD_GET_A=%s\\nMSD_GET_B=%s\\n' \"$p\" \"$a\" \"$b\" && "
                     f'test "$p" = {primary} && test "$a" = good && test "$b" = {b_state} && sync && sleep 3')
        delta = PRIOR.write_delta(before, self.sample(session))
        self.receipt["get_write_bytes"] = delta
        if delta:
            raise ValueError("get operations wrote SD")
        if self.phase == "A-normal":
            self.command(session, "test ! -e /data/rauc")
            before = self.sample(session)
            self.command(session, "rauc --conf=/usr/lib/rauc/system.conf "
                         "--confopt=system:data-directory=/run/rauc-real-info "
                         "info --output-format=json /run/missing-bundle.raucb", expected=1)
            self.command(session, "test ! -e /data/rauc && test -d /run/rauc-real-info && sync && sleep 3")
            self.receipt["info_write_bytes"] = PRIOR.write_delta(before, self.sample(session))
            if self.receipt["info_write_bytes"]:
                raise ValueError("RAM-overridden real info wrote SD")
            metadata = {"images": [{"boot": {"size": 4, "checksum": hashlib.sha256(b"boot").hexdigest()}},
                                   {"rootfs": {"size": 4, "checksum": hashlib.sha256(b"root").hexdigest()}}]}
            self.command(session, "mkdir -p /run/rauc-helper-check && "
                         "printf boot > /run/rauc-helper-check/partition3 && "
                         "printf root > /run/rauc-helper-check/partition6 && "
                         "printf bundle > /run/rauc-helper-check/bundle && "
                         f"printf '%s' '{json.dumps(metadata)}' > /run/rauc-helper-check/info.json && "
                         "MSD_MEASURE_INFO_JSON=/run/rauc-helper-check/info.json "
                         "MSD_RAUC_PARTITION_PREFIX=/run/rauc-helper-check/partition "
                         "MSD_RAUC_READBACK_DIR=/run/rauc-helper-check "
                         "/usr/libexec/msd/rauc-readback B /run/rauc-helper-check/bundle && "
                         "cat /run/rauc-helper-check/readback-ok-B")
            self.command(session, "mkdir -p /data/rauc && "
                         "printf 'format=1\\ntrying=B\\nbad=\\n' > /data/rauc/bootstate && "
                         "fsync /data/rauc/bootstate && fsync /data/rauc && sync")
        else:
            self.command(session, "cat /data/rauc/bootstate && "
                         "grep -qx 'trying=' /data/rauc/bootstate")
        files = self.command(session, "find /data/rauc -type f -exec wc -c {} \\;")
        self.receipt["data_files"] = {name: int(size) for size, name in
                                     re.findall(r"^ *([0-9]+) (/data/rauc/[^\r\n ]+)\r?$", files, re.M)}
        self.command(session, "find /data/rauc -type f -exec sha256sum {} \\;")
        self.receipt["status"] = "passed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--boot-timeout", type=float, default=1800)
    args = parser.parse_args()
    if not (math.isfinite(args.boot_timeout) and 0 < args.boot_timeout <= 3600):
        parser.error("boot timeout must be positive, finite and at most 3600 seconds")
    build = args.build.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source = build / "images/sdcard.img"
    receipt = {"phases": [], "status": "running"}
    original_hash = interrupted = None
    finalizing = False

    def record_interruption(number):
        nonlocal interrupted
        interrupted = number

    def interrupt(number, _frame):
        record_interruption(number)
        if not finalizing:
            raise MeasurementInterrupted(f"harness interrupted by signal {number}")

    handlers = {number: signal.signal(number, interrupt) for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}
    try:
        original_hash = PRIOR.digest(source)
        receipt.update(input_image_sha256=original_hash,
                       inputs={name: PRIOR.digest(build / "images" / name)
                               for name in ("Image", "rootfs.squashfs", "bcm2710-rpi-cm0.dtb")})
        credentials = BOOT.serial_helpers().Credentials()
        squashfs = instrument(build, output)
        receipt["instrumented_squashfs_sha256"] = PRIOR.digest(squashfs)
        disk = output / "disk.img"
        receipt["partitions"] = prepare_disk(source, disk, squashfs)
        for phase, slot, trial in (("A-normal", "A", 0), ("B-tryboot", "B", 1), ("B-normal", "B", 0)):
            if phase == "B-tryboot":
                shutil.copyfile(disk, output / "failure-seed.img")
            dtb = dtb_for(build, output, slot, trial)
            probe = Inspect(disk, phase)
            with short_sockets() as temporary:
                status, elapsed = BOOT.supervise(output / f"{phase}.log", Path(temporary) / "qmp.sock",
                    [str(BOOT.HERE / "run-qemu.sh"), str(disk)], args.boot_timeout, 5,
                    environment(disk, build, dtb, slot), credentials, phase == "A-normal", inspector=probe,
                    on_interrupt=record_interruption)
            receipt["phases"].append(dict(phase=phase, status=status, seconds=elapsed, probe=probe.receipt))
            (output / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")
            if interrupted is not None:
                raise MeasurementInterrupted(f"{phase} interrupted by signal {interrupted}")
            if status:
                raise ValueError(f"{phase} failed")
        failure_disk = output / "failure-seed.img"
        entry = receipt["partitions"][0]
        offset, size = entry["start"] * 512, entry["size"] * 512
        with failure_disk.open("rb") as stream:
            stream.seek(offset)
            before = stream.read(size)
        failure = failure_run(output, failure_disk, build, dtb_for(build, output, "B", 1),
                              credentials, args.boot_timeout)
        with failure_disk.open("rb") as stream:
            stream.seek(offset)
            after = stream.read(size)
        failure.update(p1_unchanged=after == before, p1_before_sha256=hashlib.sha256(before).hexdigest(),
                       p1_after_sha256=hashlib.sha256(after).hexdigest())
        receipt["failure"] = failure
        if failure["interrupted"] is not None:
            record_interruption(failure["interrupted"])
            raise MeasurementInterrupted(failure["error"])
        if (not all(failure[key] for key in ("reboot_requested", "kernel_restart", "guest_restarted", "qmp_quit", "p1_unchanged"))
                or failure["returncode"] != 0 or failure["error"] is not None):
            raise ValueError("health failure did not reboot with unchanged p1")
        receipt["status"] = "passed"
    except (MeasurementInterrupted, KeyboardInterrupt) as error:
        if interrupted is None:
            record_interruption(signal.SIGINT)
        receipt.update(status="interrupted", error=repr(error))
        raise
    except Exception as error:
        receipt.update(status="failed", error=repr(error))
        raise
    finally:
        finalizing = True
        try:
            receipt["input_unchanged"] = (PRIOR.digest(source) == original_hash
                                          if original_hash is not None and interrupted is None else None)
            if interrupted is not None:
                receipt.update(status="interrupted", interrupted=interrupted)
            recorded_status = receipt["status"]
            (output / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")
            if interrupted is not None and recorded_status != "interrupted":
                receipt.update(status="interrupted", interrupted=interrupted)
                (output / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")
        finally:
            for number, handler in handlers.items():
                signal.signal(number, handler)
    if interrupted is not None:
        raise MeasurementInterrupted(f"harness interrupted by signal {interrupted}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
