#!/usr/bin/env python3
"""External-artifact acceptance using the writer/streaming QEMU supervisors."""

import configparser
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

from importlib.util import module_from_spec, spec_from_file_location


HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STREAM = load("external_streaming", HERE / "rauc-streaming-qemu.py")
WRITER, BACKEND, BOOT = STREAM.WRITER, STREAM.BACKEND, STREAM.BOOT


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def command(*args):
    try:
        return subprocess.check_output([str(arg) for arg in args], text=True)
    except subprocess.CalledProcessError as error:
        print(error.output, flush=True)
        raise


def partitions(image):
    table = json.loads(command("sfdisk", "--json", image))["partitiontable"]
    if table["label"] != "dos" or table["sectorsize"] != 512:
        raise ValueError("expected the product DOS/512-byte partition layout")
    result = {}
    for number in (1, 2, 3, 5, 6, 7):
        entries = [item for item in table["partitions"] if item["node"] == str(image) + str(number)]
        if len(entries) != 1:
            raise ValueError("missing or duplicate image partition")
        entry = entries[0]
        if entry["start"] <= 0 or entry["size"] <= 0 or (entry["start"] + entry["size"]) * 512 > image.stat().st_size:
            raise ValueError("partition extends outside the supplied image")
        result[number] = entry
    ranges = sorted((entry["start"], entry["start"] + entry["size"]) for entry in result.values())
    if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise ValueError("overlapping product partitions")
    return result


def copy_partition(image, entry, destination):
    remaining = entry["size"] * 512
    with image.open("rb") as source, destination.open("xb") as target:
        source.seek(entry["start"] * 512)
        while remaining:
            data = source.read(min(remaining, 4 * 1024 * 1024))
            if not data:
                raise ValueError("truncated image partition")
            target.write(data)
            remaining -= len(data)


def matches(image, entry, payload):
    remaining = payload.stat().st_size
    if remaining <= 0 or remaining > entry["size"] * 512:
        return False
    with image.open("rb") as source, payload.open("rb") as expected:
        source.seek(entry["start"] * 512)
        while remaining:
            data = expected.read(min(remaining, 4 * 1024 * 1024))
            if not data or source.read(len(data)) != data:
                return False
            remaining -= len(data)
    return True


def initial_version(version, requested):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", version) or int(version) > 9223372036854775807:
        raise ValueError("bundle requires a canonical positive integer update number")
    version = int(version)
    initial = version - 1 if requested is None else requested
    if not 0 < initial < version:
        raise ValueError("initial version must be positive and strictly older than the bundle")
    return version, initial


def image_file(root, relative):
    path = root / relative
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("expected a regular file inside the image root")
    return path


def replace_reboot(root):
    reboot = root / "sbin/reboot"
    if not reboot.parent.resolve().is_relative_to(root.resolve()):
        raise ValueError("seed reboot directory escapes image root")
    reboot.unlink()
    reboot.write_text("#!/bin/sh\nprintf '\\nMSD_TRYBOOT_REQUEST=%s\\n' \"$*\"\n")
    reboot.chmod(0o755)


def prepare(args, output):
    image, bundle, build = args.image.resolve(), args.bundle.resolve(), args.build.resolve()
    inputs = {"image": {"sha256": sha256(image), "size": image.stat().st_size},
              "bundle": {"sha256": sha256(bundle), "size": bundle.stat().st_size}}
    entries = partitions(image)
    root_image, boot_image = output / "source-root.squashfs", output / "source-boot.vfat"
    copy_partition(image, entries[5], root_image)
    copy_partition(image, entries[2], boot_image)
    root = output / "seed-root"
    command(build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs", "-d", root, root_image)
    config = configparser.ConfigParser()
    system_conf = image_file(root, "usr/lib/rauc/system.conf")
    config.read(system_conf)
    keyring = Path(config["keyring"]["path"])
    if not keyring.is_absolute() or ".." in keyring.parts:
        raise ValueError("image keyring must be an absolute in-image path")
    ca = image_file(root, keyring.relative_to("/"))
    conf = WRITER.PKI.host_config(output, ca)
    rauc = build / "host/bin/rauc"
    content = output / "verified-content"
    with tempfile.TemporaryDirectory(prefix="msd-external-", dir="/dev/shm") as temporary:
        private_bundle = Path(temporary) / "input.raucb"
        shutil.copyfile(bundle, private_bundle)
        private_bundle.chmod(0o600)
        info = json.loads(command(rauc, f"--conf={conf}", "info", "--output-format=json", private_bundle))
        compatible = config["system"]["compatible"]
        if info["compatible"] != compatible:
            raise ValueError("bundle compatible differs from the image")
        version, initial = initial_version(info["version"], args.initial_version)
        version_file = image_file(root, "usr/lib/msd/version")
        if version_file.read_text().strip() != str(version):
            raise ValueError("matching image and bundle versions differ")
        command(rauc, f"--conf={conf}", "extract", private_bundle, content)
    for numbers, name in (((2, 3), "boot.img"), ((5, 6), "rootfs.squashfs")):
        payload = content / name
        if payload.is_symlink() or not payload.is_file():
            raise ValueError("bundle is missing a regular product payload")
        if any(not matches(image, entries[number], payload) for number in numbers):
            raise ValueError(f"bundle {name} does not match both image slots")
    platform = output / "platform"
    (platform / "images").mkdir(parents=True)
    (platform / "host").symlink_to(build / "host", target_is_directory=True)
    for name in ("kernel8.img", "bcm2710-rpi-cm0.dtb"):
        command("mcopy", "-i", boot_image, f"::/{name}", platform / "images" / name)
    kernel = platform / "images/kernel8.img"
    with kernel.open("rb") as stream:
        compressed = stream.read(2) == b"\x1f\x8b"
    if compressed:
        with gzip.open(kernel, "rb") as source, (platform / "images/Image").open("wb") as target:
            shutil.copyfileobj(source, target)
    else:
        shutil.copyfile(kernel, platform / "images/Image")
    ca_hash, config_hash = sha256(ca), sha256(system_conf)
    version_file.write_text(f"{initial}\n")
    replace_reboot(root)
    inputs_dir = root / "usr/share/msd-external"
    if not inputs_dir.resolve().is_relative_to(root.resolve()):
        raise ValueError("seed input directory escapes image root")
    inputs_dir.mkdir()
    shutil.copyfile(bundle, inputs_dir / "input.raucb")
    seed_root = output / "seed.squashfs"
    command(build / "host/bin/mksquashfs", root, seed_root, "-noappend", "-comp", "zstd", "-b", "131072",
            "-processors", "2", "-no-progress")
    if sha256(ca) != ca_hash or sha256(system_conf) != config_hash:
        raise ValueError("seed changed image trust or RAUC configuration")
    disk = output / "seed.img"
    BACKEND.prepare_disk(image, disk, seed_root)
    return dict(inputs=inputs, version=version, initial_version=initial, compatible=compatible,
                image_keyring_sha256=ca_hash, system_conf_sha256=config_hash,
                kernel_sha256=sha256(platform / "images/Image"),
                dtb_sha256=sha256(platform / "images/bcm2710-rpi-cm0.dtb"))


class CutComplete(ValueError):
    pass


class Probe(WRITER.Probe):
    def __init__(self, output, phase, slot, version, floor, action, timeout):
        self.output, self.phase, self.slot, self.version = output, phase, slot, version
        self.timeout, self.action, self.cut = timeout, action, False
        self.receipt = {"phase": phase, "commands": [], "status": "running"}
        state = (f"set -eu; test \"$(cat /usr/lib/msd/version)\" = {version}; "
                 f"grep -qx 'version={floor}' /data/rauc/min-version; "
                 "grep -qx 'format=1' /data/rauc/min-version; "
                 f"test \"$(/usr/libexec/msd/rauc-bootloader get-primary)\" = {slot}; "
                 "test -f /run/msd-ready; "
                 "test ! -e /data/rauc/bootstate || grep -qx 'trying=' /data/rauc/bootstate; "
                 "cat /data/rauc/min-version; cat /data/rauc/bootstate 2>/dev/null || true")
        install = ("set -eu; msd-rauc-update install --test-confirm /data/msd-external/input.raucb; "
                   "grep -qx 'trying=B' /data/rauc/bootstate; "
                   f"grep -qx 'version={floor}' /data/rauc/min-version; "
                   "test \"$(/usr/libexec/msd/rauc-bootloader get-primary)\" = A; "
                   "grep -qx 'slot=B' /run/msd-rauc/readback-ok-B")
        interrupt = f"set -eu\nlimit={timeout}\n" + """
before=$(awk '{print $7}' /sys/class/block/mmcblk0p6/stat)
after=$before
stage=waiting-root-write
trap 'rc=$?; if [ "$rc" -ne 0 ]; then printf "MSD_EXTERNAL_INTERRUPT_FAILED=%s before=%s after=%s\\n" "$stage" "$before" "$after"; cat /run/external-install.log; fi' EXIT
setsid msd-rauc-update install --test-confirm /data/msd-external/input.raucb </dev/null >/run/external-install.log 2>&1 &
worker=$!
end=$(( $(cut -d. -f1 /proc/uptime) + limit ))
while kill -0 "$worker" 2>/dev/null; do
 after=$(awk '{print $7}' /sys/class/block/mmcblk0p6/stat)
 if [ "$after" -gt "$before" ]; then
  stage=stopping-writer
  pids=$(pidof rauc) || exit 1
  kill -STOP $pids
  for pid in $pids; do
   while ! grep -q '^State:.*T' /proc/$pid/status; do
    kill -0 "$pid"
    test "$(cut -d. -f1 /proc/uptime)" -lt "$end"
   done
  done
  stage=checking-trial-state
  grep -qx 'trying=' /data/rauc/bootstate
  printf 'MSD_EXTERNAL_MIDWRITE=%s\\n' "$(( (after-before)*512 ))"
  exit 0
 fi
 test "$(cut -d. -f1 /proc/uptime)" -lt "$end"
done
cat /run/external-install.log
exit 1
"""
        self.operations = {name: ("/bin/sh", "-c", script) for name, script in {
            "external-state": state, "external-install": install,
            "external-prepare": "set -eu; mkdir /data/msd-external; cp /usr/share/msd-external/input.raucb /data/msd-external/; sync",
            "external-meter-control": """set -eu
active=$(awk '{print $7}' /sys/class/block/mmcblk0p5/stat)
before=$(awk '{print $7}' /sys/class/block/mmcblk0p6/stat)
dd if=/dev/mmcblk0p6 of=/run/external-control bs=512 count=1
dd if=/run/external-control of=/dev/mmcblk0p6 bs=512 count=1 conv=fsync
after=$(awk '{print $7}' /sys/class/block/mmcblk0p6/stat)
test "$after" -gt "$before"
test "$(awk '{print $7}' /sys/class/block/mmcblk0p5/stat)" = "$active"
printf 'MSD_EXTERNAL_METER=%s\\n' "$(( (after-before)*512 ))"
""",
            "external-interrupt": interrupt}.items()}

    def call(self, session, operation):
        if session.login_mode == "user":
            text = session.admin(operation, self.timeout).decode(errors="replace")
            self.receipt["commands"].append({"operation": operation, "status": 0, "output": text})
            return text
        if operation == "external-meter-control":
            text = STREAM.guest(session, shlex.join(self.operations[operation]), self.timeout, "EXTERNAL_METER")
            self.receipt["commands"].append({"operation": operation, "status": 0, "output": text})
            return text
        return self.command(session, shlex.join(self.operations[operation]))

    def __call__(self, session, _qmp):
        try:
            self.call(session, "external-state")
            if self.action == "prepare":
                self.call(session, "external-prepare")
                self.call(session, "external-meter-control")
            elif self.action == "install":
                reply = self.call(session, "external-install")
                if "MSD_TRYBOOT_REQUEST=0 tryboot" not in reply:
                    raise ValueError("install did not request tryboot")
            elif self.action == "interrupt":
                reply = self.call(session, "external-interrupt")
                counts = re.findall(r"^MSD_EXTERNAL_MIDWRITE=([1-9][0-9]*)\r?$", reply, re.M)
                if len(counts) != 1:
                    raise ValueError("missing unambiguous mid-write observation")
                self.receipt["root_write_bytes_before_kill"] = int(counts[0])
                os.killpg(session.process.pid, signal.SIGKILL)
                session.process.wait(timeout=10)
                self.cut = True
                raise CutComplete("intentional QEMU SIGKILL after stopped writer observation")
            self.receipt["status"] = "passed"
        except CutComplete:
            self.receipt["status"] = "injected"
            raise
        except BaseException as error:
            self.receipt.update(status="failed", error=f"{type(error).__name__}: {error}")
            raise
        finally:
            (self.output / f"{self.phase}.json").write_text(json.dumps(self.receipt, indent=2) + "\n")


def boot(args, output, metadata, phase, disk, slot="A", trial=0, fresh=False, action=None):
    platform = output / "platform"
    version = metadata["version"] if slot == "B" else metadata["initial_version"]
    probe = Probe(output, phase, slot, version, version, action, args.boot_timeout)
    dtb = BACKEND.dtb_for(platform, output, slot, trial)
    environment = BACKEND.environment(disk, platform, dtb, slot)
    environment["QEMU_LOGIN_MODE"] = args.login_mode
    with BACKEND.short_sockets() as sockets:
        status, result = BOOT.supervise(output / f"{phase}.log", Path(sockets) / "qmp.sock",
            [str(BOOT.HERE / "run-qemu.sh"), str(disk)], args.boot_timeout, 10, environment,
            credentials=args.credentials, fresh=fresh, inspector=probe,
            login_mode=args.login_mode, admin_commands=probe.operations if args.login_mode == "user" else None)
    result = json.loads((output / f"{phase}.process.json").read_text())
    if action == "interrupt":
        if (not probe.cut or result["returncode"] != -signal.SIGKILL or result["fallback"]
                or result["error"] != "CutComplete" or not result["reaped"]):
            raise ValueError("interruption was not the observed, intentional QEMU SIGKILL")
        if matches(disk, partitions(disk)[6], output / "verified-content/rootfs.squashfs"):
            raise ValueError("writer finished the root payload before interruption")
    elif status:
        raise ValueError(f"{phase}: QEMU supervision failed: {result}")
    print(f"EXTERNAL_PHASE={phase} STATUS={'injected' if probe.cut else 'passed'}", flush=True)


def run(args):
    output = args.output_dir.resolve()
    output.mkdir(parents=True)
    metadata = {"status": "running", "started": time.time(), "login_mode": args.login_mode}
    args.credentials = BOOT.serial_helpers().Credentials()
    try:
        command(args.build.resolve() / "host/bin/fakeroot", "--", sys.executable, Path(__file__),
                "--prepare", args.build.resolve(), args.image.resolve(), args.bundle.resolve(),
                "auto" if args.initial_version is None else args.initial_version, output)
        metadata.update(json.loads((output / "prepared.json").read_text()))
        boot(args, output, metadata, "seed", output / "seed.img", fresh=True, action="prepare")
        for scenario in ("normal", "interrupted"):
            disk = output / f"{scenario}.img"
            shutil.copyfile(output / "seed.img", disk)
            if scenario == "interrupted":
                boot(args, output, metadata, "midwrite", disk, action="interrupt")
                boot(args, output, metadata, "recovered-old-primary", disk)
            boot(args, output, metadata, f"{scenario}-install", disk, action="install")
            boot(args, output, metadata, f"{scenario}-trial-mark-good", disk, slot="B", trial=1)
            boot(args, output, metadata, f"{scenario}-normal", disk, slot="B")
        for name, path in (("image", args.image), ("bundle", args.bundle)):
            if sha256(path.resolve()) != metadata["inputs"][name]["sha256"]:
                raise ValueError("original input changed during acceptance")
        metadata["status"] = "passed"
        print("EXTERNAL_ACCEPTANCE=passed", flush=True)
        return 0
    except (OSError, ValueError, subprocess.SubprocessError, KeyError) as error:
        metadata.update(status="failed", error=f"{type(error).__name__}: {error}")
        print(f"EXTERNAL_ACCEPTANCE=failed {error}", flush=True)
        return 1
    finally:
        metadata["finished"] = time.time()
        (output / "acceptance.json").write_text(json.dumps(metadata, indent=2) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 7 or sys.argv[1] != "--prepare":
        raise SystemExit("Use rauc-writer-qemu.py --bundle/--image")
    args = SimpleNamespace(build=Path(sys.argv[2]), image=Path(sys.argv[3]), bundle=Path(sys.argv[4]),
                           initial_version=None if sys.argv[5] == "auto" else int(sys.argv[5]))
    output = Path(sys.argv[6])
    (output / "prepared.json").write_text(json.dumps(prepare(args, output), indent=2) + "\n")
