#!/usr/bin/env python3
"""Saved-profile runtime gates and abrupt VM stops; never physical power-loss evidence."""
import argparse
import json
import os
from pathlib import Path
import shutil

import hwsim_qemu as hwsim
import persist_qemu as persist
import qemu

ROOT = hwsim.ROOT
HERE = Path(__file__).resolve().parent
STAGES = ("temp", "write", "file-fsync", "rename", "directory-fsync", "syncfs")


def require_acceptance(text, phase, stage=None):
    if b"PERSIST_ACCEPT=PASS" not in text.splitlines():
        raise ValueError("acceptance incomplete")
    if phase == "cut" and f"PERSIST_CUT_REACHED={stage}".encode() not in text.splitlines():
        raise ValueError("cut boundary not reached")
    if phase == "verify":
        adopted = [line for line in text.splitlines() if line.startswith(b"PERSIST_ADOPTED=")]
        if len(adopted) != 1 or adopted[0] not in (
                b"PERSIST_ADOPTED=OLD", b"PERSIST_ADOPTED=NEW", b"PERSIST_ADOPTED=ABSENT"):
            raise ValueError("partial or unknown profile adopted")
        if stage == "initial" and adopted[0] == b"PERSIST_ADOPTED=OLD":
            raise ValueError("initial save adopted a nonexistent old profile")
        if stage == "replace" and adopted[0] == b"PERSIST_ADOPTED=ABSENT":
            raise ValueError("replacement lost both complete profiles")


class Experiment:
    def __init__(self, build, fixture, seed, out, suite):
        qemu.require_local_patches(build)
        if not json.loads((seed.parent / "result.json").read_text()).get("reusable_account"):
            raise ValueError("explicit test-only reusable seed required")
        out.mkdir(parents=True, exist_ok=False)
        self.build, self.out, self.suite = build, out, suite
        self.disk = out / "disk.img"
        hwsim.run(["cp", "--sparse=always", seed, self.disk])
        expected = json.loads((fixture / "metadata.json").read_text())["sha256"]
        for name in ("fixture.img", "hostapd", "helper", "busybox"):
            path = fixture / name
            if hwsim.digest(path) != expected[str(path.relative_to(ROOT))]:
                raise ValueError("prepared fixture changed")
        self.fixture = out / "fixture.img"
        shutil.copyfile(fixture / "fixture.img", self.fixture)
        compiler = build / "host/bin/aarch64-linux-gcc"
        for source, target, flags in (
                ("store-interact.c", "store-interact", ["-lutil"]),
                ("persist-profile.c", "accept-profile", ["-lcrypto"]),
                ("persist-cut.c", "accept-cut.so", ["-shared", "-fPIC", "-ldl"])):
            binary = out / target
            hwsim.run([compiler, "-O2", "-Wall", "-Wextra", "-Werror", HERE / source, *flags, "-o", binary])
            hwsim.run(["mcopy", "-i", self.fixture, binary, "::" + target])
        hwsim.run(["mcopy", "-i", self.fixture, HERE / "wired-guest.sh", "::accept-wired.sh"])
        hwsim.run(["mcopy", "-i", self.fixture, HERE / "persist-diagnostic.sh", "::accept-diagnostic.sh"])
        self.root = out / "root"
        hwsim.run([build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs", "-d", self.root,
                   build / "images/rootfs.squashfs"])
        if suite == "cuts":
            init = self.root / "etc/init.d/S45msd-network"
            init.write_text(init.read_text().replace("/usr/sbin/msd-wifi restore",
                "LD_PRELOAD=/run/hwsim/accept-cut.so /usr/sbin/msd-wifi restore || "
                "{ /bin/sh /run/hwsim/accept-diagnostic.sh > /run/hwsim/restore-failure 2>&1; false; }"))
        self.parts = qemu.module("accept_image",
            ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py").partitions(self.disk)
        self.boot = qemu.module("accept_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
        self.metadata = dict(head=hwsim.run(["git", "rev-parse", "HEAD"], capture_output=True,
                                          text=True).stdout.strip(),
            product_image=hwsim.digest(build / "images/rootfs.squashfs"),
            wifi=hwsim.digest(build / "target/usr/sbin/msd-wifi"), seed=hwsim.digest(seed),
            suite=suite, forced_stop="QMP quit without guest shutdown or sync",
            source={p.name: hwsim.digest(p) for p in (
                HERE / "persist_accept_qemu.py", HERE / "persist-accept.sh", HERE / "persist-cut.c",
                HERE / "persist-profile.c", HERE / "persist-diagnostic.sh", HERE / "store-interact.c",
                ROOT / "package/msd-network/wifi.c",
                ROOT / "package/msd-network/wifi-store.h")},
            test_only_changes=["S44persist-ap", "S46persist-counter", "fixture helpers"] +
                (["S45 restore LD_PRELOAD in copied rootfs"] if suite == "cuts" else []), runs=[])
        self.record()

    def record(self):
        (self.out / "metadata.json").write_text(json.dumps(self.metadata, indent=2) + "\n")

    def image(self, wired=False):
        text = persist.early("wpa2").replace("umount /run/hwsim-input",
            "cp /run/hwsim-input/accept-* /run/hwsim/\nchmod 700 /run/hwsim/accept-*\numount /run/hwsim-input")
        if wired:
            text = text.replace("/usr/sbin/msd-syncfs /data", """modprobe cdc_ether
ip link set usb0 up
ip addr add 10.0.2.15/24 dev usb0
ip route add default via 10.0.2.2 dev usb0 metric 100
""" + "/usr/sbin/msd-syncfs /data", 1)
        init = self.root / "etc/init.d/S44persist-ap"
        init.write_text(text)
        init.chmod(0o755)
        counter = self.root / "etc/init.d/S46persist-counter"
        counter.write_text("#!/bin/sh\nfor file in /sys/class/block/mmcblk0*/stat; do "
                           "printf '%s ' \"$file\"; awk '{print $7}' \"$file\"; done > /run/hwsim/boot-after\n")
        counter.chmod(0o755)
        squash = self.out / ("wired.squashfs" if wired else "wifi.squashfs")
        if not squash.exists():
            tool = self.build / "host/bin/mksquashfs.orig"
            if not tool.exists():
                tool = self.build / "host/bin/mksquashfs"
            hwsim.run([tool, self.root, squash, "-noappend", "-comp", "zstd",
                       "-b", "131072", "-no-progress", "-processors", "2"])
        for number in (5, 6):
            if squash.stat().st_size > self.parts[number]["size"] * 512:
                raise ValueError("test rootfs exceeds partition")
            with self.disk.open("r+b") as target, squash.open("rb") as source:
                target.seek(self.parts[number]["start"] * 512)
                shutil.copyfileobj(source, target)

    def run(self, name, phase, detail="", wired=False):
        work = self.out / name
        work.mkdir()
        credentials = self.boot.serial_helpers().Credentials()
        credentials.pin = b"Hwsim-only-PIN-2026"
        credentials.password = b"Hwsim-only-password-2026"
        credentials.pins, credentials.passwords = [credentials.pin], [credentials.password]
        env = dict(os.environ, OUTPUT_DIR=str(self.build), QEMU_COPY_IMAGE="0",
            ROOT_DEVICE="/dev/mmcblk0p5", QEMU_EXTRA_APPEND="quiet",
            QEMU_EXTRA_ARGS=f"-drive file={self.fixture},if=none,id=hwsim,format=raw,readonly=on "
                           "-device usb-storage,drive=hwsim")
        if wired:
            env["QEMU_EXTRA_ARGS"] = ("-device usb-hub,id=wired-hub " + env["QEMU_EXTRA_ARGS"] +
                " -netdev user,id=wired,restrict=on,ipv6=off "
                "-device usb-net,netdev=wired,id=wired-nic,mac=02:00:00:00:07:01")

        def inspect(session, _qmp):
            diagnostic = session.admin("diagnostic", timeout=30)
            (work / "restore-diagnostic.log").write_bytes(diagnostic)
            text = session.admin("accept", timeout=600)
            (work / "guest.log").write_bytes(text)
            require_acceptance(text, phase, detail)

        status, seconds = self.boot.supervise(work / "serial.log", work / "qmp.log",
            [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(self.disk)], 1000, 10, env,
            credentials=credentials, fresh=False, inspector=inspect, login_mode="user",
            preserve_evidence=True, admin_commands={"diagnostic": (
                "/bin/sh", "-c", "if test -f /run/hwsim/restore-failure; then "
                "cat /run/hwsim/restore-failure; else echo RESTORE_DIAGNOSTIC=NONE; fi"),
                "accept": (
                "/bin/sh", "-c", (HERE / "persist-accept.sh").read_text(), "accept", phase, detail)})
        self.metadata["runs"].append(dict(name=name, phase=phase, detail=detail, status=status, seconds=seconds))
        self.record()
        print(f"PERSIST_ACCEPT_QEMU name={name} status={status} seconds={seconds}", flush=True)
        if status:
            raise SystemExit(status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "prepared", "seed", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--suite", choices=("runtime", "cuts"), required=True)
    parser.add_argument("--stages", nargs="+", choices=STAGES, default=STAGES)
    args = parser.parse_args()
    experiment = Experiment(*(getattr(args, name).resolve() for name in ("build", "prepared", "seed", "out")), args.suite)
    experiment.image()
    clean = experiment.out / "clean.img"
    hwsim.run(["cp", "--sparse=always", experiment.disk, clean])
    experiment.run("seed", "seed")
    saved = experiment.out / "saved.img"
    hwsim.run(["cp", "--sparse=always", experiment.disk, saved])
    if args.suite == "runtime":
        for phase in ("wired", "firewall", "monitor", "ordinary"):
            hwsim.run(["cp", "--sparse=always", saved, experiment.disk])
            experiment.image(wired=phase != "ordinary")
            experiment.run(phase, phase, wired=phase != "ordinary")
    else:
        for kind, baseline in (("replace", saved), ("initial", clean)):
            for stage in args.stages:
                hwsim.run(["cp", "--sparse=always", baseline, experiment.disk])
                experiment.run(kind + "-" + stage + "-cut", "cut", stage)
                experiment.run(kind + "-" + stage + "-verify", "verify", kind)


if __name__ == "__main__":
    main()
