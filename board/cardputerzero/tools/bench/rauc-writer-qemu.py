#!/usr/bin/env python3
"""Exercise real local RAUC installs serially on a disposable SD image."""

import argparse
import csv
import json
from pathlib import Path
import re
import shutil
import shlex
import signal
import subprocess
import tempfile

from importlib.util import module_from_spec, spec_from_file_location


ROOT = Path(__file__).resolve().parents[4]


def load(name, path):
    spec = spec_from_file_location(name, path)
    result = module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


BACKEND = load("writer_backend", ROOT / "board/cardputerzero/tools/bench/rauc-backend-qemu.py")
PRIOR = BACKEND.PRIOR
BOOT = BACKEND.BOOT
PKI = load("writer_pki", ROOT / "board/cardputerzero/tools/rauc-pki.py")
PARTITIONS = (2, 3, 5, 6)


def partition_counters(text):
    matches = re.findall(r"^MSD_PART_([2356])=([0-9]+)\r?$", text, re.M)
    if len(matches) != 4 or {int(part) for part, _ in matches} != set(PARTITIONS):
        raise ValueError("missing or duplicate partition counters")
    return {int(part): int(value) for part, value in matches}


def deltas(before, after):
    if set(before) != set(PARTITIONS) or set(after) != set(PARTITIONS):
        raise ValueError("incomplete counter sample")
    result = {part: (after[part] - before[part]) * 512 for part in PARTITIONS}
    if any(value < 0 for value in result.values()):
        raise ValueError("partition counter decreased")
    return result


def squash(build, tree, image):
    subprocess.run([str(build / "host/bin/mksquashfs"), str(tree), str(image),
                    "-noappend", "-all-root", "-comp", "zstd", "-b", "131072",
                    "-processors", "2", "-no-progress",
                    "-p", "dev/console c 0600 0 0 5 1"], check=True)


def measured_tree(build, output):
    tree = output / "root"
    shutil.copytree(build / "target", tree, symlinks=True)
    health = tree / "etc/init.d/S99msd-health"
    original = tree / "usr/libexec/msd/writer-measure-health"
    health.rename(original)
    health.write_text("""#!/bin/sh
sync
printf '\\nMSD_HEALTH_BEFORE='
awk '{print $7}' /sys/class/block/mmcblk0/stat
/usr/libexec/msd/writer-measure-health "$@"
rc=$?
sync
printf '\\nMSD_HEALTH_AFTER='
awk '{print $7}' /sys/class/block/mmcblk0/stat
printf 'MSD_HEALTH_RC=%s\\n' "$rc"
exit "$rc"
""")
    health.chmod(0o755)
    reboot = tree / "sbin/reboot"
    reboot.unlink()
    reboot.write_text("#!/bin/sh\nprintf '\\nMSD_TRYBOOT_REQUEST=%s\\n' \"$*\"\n")
    reboot.chmod(0o755)
    return tree


def boot_fixture(source, image, version):
    shutil.copyfile(source, image)
    with tempfile.TemporaryDirectory(prefix="writer-boot-", dir=image.parent) as temporary:
        marker = Path(temporary) / "version"
        marker.write_text(f"format=1\nversion={version}\n")
        subprocess.run(["mcopy", "-o", "-i", str(image), str(marker),
                        "::/msd-writer-fixture-version.txt"], check=True)


def fixtures(build, output):
    tree = measured_tree(build, output)
    openssl = build / "host/bin/openssl"
    other = output / "other-pki"
    other.mkdir(mode=0o700)
    PKI.root_ca(openssl, other)
    PKI.issue(openssl, other, other)
    artifacts = output / "bundles"
    artifacts.mkdir()
    for version in (99, 100, 200, 201, 300):
        (tree / "usr/lib/msd/version").write_text(f"{version}\n")
        image = output / f"root-{version}.squashfs"
        squash(build, tree, image)
        with tempfile.TemporaryDirectory(prefix="writer-content-", dir=output) as temporary, \
                tempfile.TemporaryDirectory(prefix="writer-context-", dir="/dev/shm") as context:
            content = Path(temporary)
            boot_fixture(build / "images/boot.vfat", content / "boot.img", version)
            shutil.copyfile(image, content / "rootfs.squashfs")
            (content / "manifest.raucm").write_text(
                f"[update]\ncompatible=msd_cardputerzero\nversion={version}\n"
                "[bundle]\nformat=verity\n[image.boot]\nfilename=boot.img\n"
                "adaptive=block-hash-index\n[image.rootfs]\nfilename=rootfs.squashfs\n"
                "adaptive=block-hash-index\n")
            keys = other if version == 201 else build / "msd-rauc-dev"
            conf = PKI.host_config(Path(context), keys / "ca.pem")
            subprocess.run([str(build / "host/bin/rauc"), f"--conf={conf}",
                            f"--cert={keys / 'release.pem'}", f"--key={keys / 'release.key'}",
                            "bundle", str(content), str(artifacts / f"{version}.raucb")], check=True)
    (tree / "usr/lib/msd/version").write_text("100\n")
    shutil.copytree(artifacts, tree / "usr/share/rauc-writer-inputs")
    initial = output / "initial.squashfs"
    squash(build, tree, initial)
    return initial, {path.name: PRIOR.digest(path) for path in artifacts.iterdir()}


class Probe:
    def __init__(self, phase, version, slot, output, rows, timeout):
        self.phase, self.version, self.slot = phase, version, slot
        self.output, self.rows, self.timeout = output, rows, timeout
        self.receipt = {"commands": [], "status": "running"}

    def command(self, session, command, expected=0, consent=False):
        number = len(self.receipt["commands"])
        begin = f"MSD_WRITER_{number}_BEGIN"
        end = f"MSD_WRITER_{number}_STATUS="
        finished = f"MSD_WRITER_{number}_END"
        start = len(session.text)
        session.send((f"printf '\\n{begin}\\n'; ({command}); rc=$?; "
                      f"printf '\\n{end}%s\\n{finished}\\n' \"$rc\"").encode())
        if consent:
            session.receive(b"[y/N] ", self.timeout)
            session.send(b"y")
        session.receive((finished + "\r\n").encode(), self.timeout)
        text = session.text[start:].decode(errors="replace")
        actual = re.findall(rf"^{end}([0-9]+)\r?$", text, re.M)
        self.receipt["commands"].append(
            dict(command=command, expected_status=expected, actual_status=actual, output=text))
        if actual != [str(expected)]:
            raise ValueError(f"{self.phase}: unexpected guest exit {actual}")
        return text

    def counters(self, session):
        return partition_counters(self.command(session,
            "for p in 2 3 5 6; do awk -v p=\"$p\" "
            "'{print \"MSD_PART_\" p \"=\" $7}' /sys/class/block/mmcblk0p$p/stat; done"))

    def row(self, case, changes, status=0):
        self.rows.append(dict(phase=self.phase, case=case, status=status,
                              **{f"p{part}_write_bytes": changes[part] for part in PARTITIONS}))

    def __call__(self, session, _qmp):
        try:
            text = session.text.decode(errors="replace")
            self.receipt["health_write_bytes"] = BACKEND.health_writes(text)
            if self.phase.endswith("normal") and self.receipt["health_write_bytes"] != 0:
                raise ValueError("normal S99 wrote to SD")
            self.command(session,
                "test ! -e /usr/sbin/msd-update && test ! -e /usr/share/msd-update && "
                "test ! -e /etc/msd-update && test -x /usr/sbin/msd-rauc-update && "
                f"test \"$(cat /usr/lib/msd/version)\" = {self.version} && "
                f"grep -qx 'version={self.version}' /data/rauc/min-version && "
                "grep -qx 'format=1' /data/rauc/min-version && "
                f"test \"$(/usr/libexec/msd/rauc-bootloader get-primary)\" = {self.slot}")
            self.command(session, "cat /data/rauc/min-version; cat /data/rauc/bootstate 2>/dev/null; "
                         "/usr/libexec/msd/msd-boot-info; uname -a; rauc --version; "
                         "cat /run/msd-rauc/health.log 2>/dev/null; true")
            if self.phase == "A-normal":
                self.command(session, "printf 'Preparing test bundles / 試験bundleを準備\\n'; "
                             "mkdir -p /data/rauc-writer-inputs && "
                             "cp /usr/share/rauc-writer-inputs/* /data/rauc-writer-inputs/ && sync")
                before = self.counters(session)
                self.command(session, "printf 'Meter control write / 計測器の対照書込み\\n'; "
                             "dd if=/dev/mmcblk0p3 of=/run/writer-sector bs=512 count=1 && "
                             "dd if=/run/writer-sector of=/dev/mmcblk0p3 bs=512 count=1 conv=fsync")
                changes = deltas(before, self.counters(session))
                self.row("meter-control", changes)
                if changes[3] <= 0 or any(changes[p] for p in (2, 5, 6)):
                    raise ValueError("partition write meter did not detect isolated control")
                for version in (99, 100, 201):
                    before = self.counters(session)
                    self.command(session, "msd-rauc-update install --test-confirm "
                                 f"/data/rauc-writer-inputs/{version}.raucb", expected=1)
                    changes = deltas(before, self.counters(session))
                    self.row(f"reject-{version}", changes, 1)
                    if any(changes.values()):
                        raise ValueError("rejected bundle wrote a slot")
            if self.phase in ("A-normal", "B-normal"):
                target = "B" if self.slot == "A" else "A"
                next_version = self.version + 100
                before = self.counters(session)
                reply = self.command(session, "msd-rauc-update install "
                                     f"/data/rauc-writer-inputs/{next_version}.raucb", consent=True)
                if "MSD_TRYBOOT_REQUEST=0 tryboot" not in reply:
                    raise ValueError("successful install did not request tryboot")
                self.command(session,
                    f"grep -qx 'trying={target}' /data/rauc/bootstate && "
                    f"grep -qx 'slot={target}' /run/msd-rauc/readback-ok-{target} && "
                    f"grep -qx 'version={self.version}' /data/rauc/min-version && "
                    f"test \"$(/usr/libexec/msd/rauc-bootloader get-primary)\" = {self.slot}")
                changes = deltas(before, self.counters(session))
                self.row(f"install-{target}", changes)
                inactive = (3, 6) if target == "B" else (2, 5)
                if any(changes[p] <= 0 for p in inactive) or any(
                        changes[p] for p in PARTITIONS if p not in inactive):
                    raise ValueError("install did not write only both inactive images")
            else:
                self.command(session, "grep -qx 'trying=' /data/rauc/bootstate")
            self.receipt["status"] = "passed"
        except BaseException as error:
            self.receipt.update(status="failed", error=f"{type(error).__name__}: {error}")
            raise
        finally:
            (self.output / f"{self.phase}.json").write_text(json.dumps(self.receipt, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--image", type=Path)
    parser.add_argument("--initial-version", type=int)
    parser.add_argument("--login-mode", choices=("user", "root-dev", "legacy-root"), default="user")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--boot-timeout", type=int, default=1800)
    args = parser.parse_args()
    if not 0 < args.boot_timeout <= 3600:
        parser.error("invalid timeout")
    if args.bundle is not None or args.image is not None:
        if args.bundle is None or args.image is None:
            parser.error("external acceptance requires both --bundle and --image")
        return load("writer_external", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py").run(args)
    if args.initial_version is not None:
        parser.error("--initial-version requires --bundle and --image")
    build, output = args.build.resolve(), args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    receipt = dict(status="running", phases=[], implementation=subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip())
    source = build / "images/sdcard.img"
    def interrupted(number, _frame=None):
        receipt["interrupted"] = number
        raise KeyboardInterrupt
    handlers = {number: signal.signal(number, interrupted)
                for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        receipt["input_sha256"] = PRIOR.digest(source)
        receipt["runner_sha256"] = PRIOR.digest(Path(__file__))
        compiler = subprocess.check_output(
            ["make", "-s", "-C", str(build), "printvars", "VARS=TARGET_CC"], text=True
        ).strip().removeprefix("TARGET_CC=")
        receipt["tools"] = {name: subprocess.check_output(
                               command, text=True, stderr=subprocess.STDOUT).splitlines()[0]
                           for name, command in {
                               "qemu": ["qemu-system-aarch64", "--version"],
                               "rauc": [str(build / "host/bin/rauc"), "--version"],
                               "openssl": [str(build / "host/bin/openssl"), "version"],
                               "mcopy": ["mcopy", "-V"],
                               "gcc": shlex.split(compiler) + ["--version"]
                           }.items()}
        receipt["binaries"] = {name: PRIOR.digest(path) for name, path in {
            "qemu": Path(shutil.which("qemu-system-aarch64")),
            "mcopy": Path(shutil.which("mcopy")), "kernel": build / "images/Image",
            "rootfs": build / "images/rootfs.squashfs",
            "boot-helper": build / "target/usr/sbin/msd-data-boot",
            "entry": build / "target/usr/sbin/msd-rauc-update",
            "health": build / "target/etc/init.d/S99msd-health"}.items()}
        initial, receipt["bundles"] = fixtures(build, output)
        disk = output / "disk.img"
        receipt["partitions"] = BACKEND.prepare_disk(source, disk, initial)
        credentials = BOOT.serial_helpers().Credentials()
        phases = (("A-normal", "A", 0, 100), ("B-trial", "B", 1, 200),
                  ("B-normal", "B", 0, 200), ("A-trial", "A", 1, 300),
                  ("A-final-normal", "A", 0, 300))
        for phase, slot, trial, version in phases:
            dtb = BACKEND.dtb_for(build, output, slot, trial)
            probe = Probe(phase, version, slot, output, rows, args.boot_timeout)
            with BACKEND.short_sockets() as temporary:
                status, seconds = BOOT.supervise(
                    output / f"{phase}.log", Path(temporary) / "qmp.sock",
                    [str(BOOT.HERE / "run-qemu.sh"), str(disk)], args.boot_timeout, 5,
                    BACKEND.environment(disk, build, dtb, slot), credentials,
                    phase == "A-normal", inspector=probe,
                    on_interrupt=lambda number: receipt.update(interrupted=number))
            receipt["phases"].append(dict(phase=phase, status=status, seconds=seconds,
                                          probe=probe.receipt))
            if status:
                raise ValueError(f"{phase} failed")
        receipt["status"] = "passed"
    except BaseException as error:
        receipt.update(status="failed", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        receipt["input_unchanged"] = (
            source.is_file() and PRIOR.digest(source) == receipt.get("input_sha256"))
        with (output / "results.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=(
                "phase", "case", "status", "p2_write_bytes", "p3_write_bytes",
                "p5_write_bytes", "p6_write_bytes"))
            writer.writeheader()
            writer.writerows(rows)
        (output / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")
        for number, handler in handlers.items():
            signal.signal(number, handler)
        print(f"RAUC writer acceptance: {receipt['status']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
