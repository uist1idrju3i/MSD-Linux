#!/usr/bin/env python3
"""Test-only hostapd and two simulated radios; never installs into target/."""
import argparse
import hashlib
import json
import os
import re
import socket
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import urllib.request

import qemu

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
VERSION = "2.12"
SOURCE_HASH = "f43502561c28ba47ab77e18e1a973d07361c68cc8b14178e619bd5796b70eabd"
BUSYBOX_VERSION = "1.38.0"
BUSYBOX_HASH = "34f9ea6ff8636f2c9241153b9114eefa9e65674a45318ae1ef95bb5f31c53bb2"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(command, **kwargs):
    return subprocess.run([str(arg) for arg in command], check=True, **kwargs)


def evidence_path(path):
    return os.path.relpath(path, ROOT)


def wired_usb_method(text):
    methods = re.findall(rb"(?m)^WIRED_USB_METHOD=([^\r\n]+)\r?$", text)
    if len(methods) != 1 or methods[0] not in (b"authorized", b"usb-driver-unbind"):
        raise ValueError("missing or invalid USB disconnect method")
    if b"WIRED_USB_REMOVED=PASS" not in text.splitlines():
        raise ValueError("USB netdev removal not confirmed")
    return methods[0].decode()


def wired_inspect(session, qmp_path, out):
    def step(operation):
        try:
            text = session.admin("wired-" + operation, timeout=180)
        except ValueError:
            text = session.admin("wired-diagnostics", timeout=30)
            with (out / "guest.log").open("ab") as log:
                log.write(text)
            raise
        with (out / "guest.log").open("ab") as log:
            log.write(text)
        return text

    def command(name, arguments):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(15)
            connection.connect(str(qmp_path))
            stream = connection.makefile("rwb", buffering=0)
            json.loads(stream.readline())
            for number, operation, params in ((1, "qmp_capabilities", {}), (2, name, arguments)):
                request = {"execute": operation, "arguments": params, "id": number}
                stream.write((json.dumps(request) + "\n").encode())
                with (out / "wired-qmp.jsonl").open("a") as log:
                    log.write(json.dumps(request) + "\n")
                while True:
                    reply = json.loads(stream.readline())
                    with (out / "wired-qmp.jsonl").open("a") as log:
                        log.write(json.dumps(reply) + "\n")
                    if reply.get("id") == number:
                        if "error" in reply:
                            raise ValueError(f"QMP {operation}: {reply['error']}")
                        break

    def add():
        command("device_add", {"driver": "usb-net", "id": "wired-nic", "netdev": "wired",
                               "mac": "02:00:00:00:07:01"})

    methods = []

    def remove():
        methods.append(wired_usb_method(step("usb-off")))
        (out / "wired-methods.json").write_text(json.dumps(methods) + "\n")

    step("setup")
    add()
    for cycle in range(5):
        if cycle:
            step("usb-on")
        step("up")
        remove()
        step("restored")
        print(f"WIRED_CYCLE={cycle + 1} PASS", flush=True)
    step("usb-on")
    step("up")
    step("disconnect")
    remove()
    step("offline")
    step("connect")
    step("usb-on")
    step("up")
    step("break")
    remove()
    step("closed")
    step("restart")
    step("usb-on")
    step("up")
    step("kill")
    step("closed")
    step("final")
    check_wired((out / "guest.log").read_bytes())


def check_wired(text):
    lines = text.splitlines()
    expected = {b"WIRED_UP=PASS": 8, b"WIRED_RESTORED=PASS": 5,
                b"WIRED_MANUAL_OFFLINE=PASS": 1, b"WIRED_FAIL_CLOSED=PASS": 2,
                b"WIRED_ACCEPTANCE=PASS": 1, b"HWSIM_PRODUCT_WRITES=0": 1,
                b"HWSIM_IDLE_WRITES=0": 1, b"HWSIM_WRITE_CALIBRATION=PASS": 1,
                b"HWSIM_SECRET_AUDIT=PASS": 1}
    if any(lines.count(marker) != count for marker, count in expected.items()):
        raise ValueError("wired acceptance incomplete or failed")
    if b"fixture-only-4578" in text or b"fixture-wrong-4578" in text:
        raise ValueError("wired fixture credential disclosure")


def serial_with_diagnostics(boot, result):
    serial = boot.serial_helpers()
    original = serial.Capture

    class Capture(original):
        def check(self, final=False):
            try:
                return super().check(final=final)
            except serial.PrivacyError as error:
                transcript = bytes(self.channels["serial"])
                result["privacy_failure_phase"] = ("post-login" if b"MSD_LOGIN_" in transcript else
                                                    "login" if b"login:" in transcript else "boot")
                reasons = {"capture limit exceeded", "unexpected recovery display notice",
                           "unexpected recovery display", "incomplete recovery display",
                           "PIN echo detected", "login password disclosure detected",
                           "recovery disclosure detected"}
                result["privacy_failure_reason"] = str(error) if str(error) in reasons else "unclassified"
                raise

    serial.Capture = Capture
    boot.serial_helpers = lambda: serial
    return serial


def prepare(build, out):
    archive = out / f"hostapd-{VERSION}.tar.gz"
    with urllib.request.urlopen(f"https://w1.fi/releases/{archive.name}", timeout=60) as response:
        with archive.open("xb") as stream:
            shutil.copyfileobj(response, stream)
    if digest(archive) != SOURCE_HASH:
        raise ValueError("hostapd archive hash mismatch")
    with tarfile.open(archive) as source:
        source.extractall(out, filter="data")
    source = out / f"hostapd-{VERSION}" / "hostapd"
    shutil.copyfile(HERE / "hwsim-hostapd.config", source / ".config")
    cc = build / "host/bin/aarch64-linux-gcc"
    staging = Path(run([cc, "-print-sysroot"], capture_output=True, text=True).stdout.strip())
    env = dict(os.environ, PKG_CONFIG_SYSROOT_DIR=str(staging),
               PKG_CONFIG_LIBDIR=str(staging / "usr/lib/pkgconfig"))
    start = time.monotonic()
    with (out / "build.log").open("x") as log:
        run(["make", "-C", source, "-j2", f"CC={cc}",
             f"PKG_CONFIG={build / 'host/bin/pkg-config'}"],
            env=env, stdout=log, stderr=subprocess.STDOUT)
        run([cc, "-Wall", "-Wextra", "-Werror", "-O2",
             "-I" + str(staging / "usr/include/libnl3"), HERE / "hwsim-fixture.c",
             "-lnl-genl-3", "-lnl-3", "-lcrypto", "-lutil", "-o", out / "helper"], stdout=log, stderr=subprocess.STDOUT)
        busybox_archive = ROOT / f"dl/busybox/busybox-{BUSYBOX_VERSION}.tar.bz2"
        if digest(busybox_archive) != BUSYBOX_HASH:
            raise ValueError("busybox archive hash mismatch")
        with tarfile.open(busybox_archive) as archive:
            archive.extractall(out, filter="data")
        busybox = out / f"busybox-{BUSYBOX_VERSION}"
        run(["make", "-C", busybox, "allnoconfig"], env=env, stdout=log, stderr=subprocess.STDOUT)
        settings = dict(line.split("=", 1) for line in (HERE / "hwsim-busybox.config").read_text().splitlines() if "=" in line)
        config = busybox / ".config"
        lines = []
        for line in config.read_text().splitlines():
            key = line[2:].split(" ", 1)[0] if line.startswith("# CONFIG_") else line.split("=", 1)[0]
            lines.append(f"{key}={settings.pop(key)}" if key in settings else line)
        lines.extend(f"{key}={value}" for key, value in settings.items())
        config.write_text("\n".join(lines) + "\n")
        run(["make", "-C", busybox, "oldconfig"], input=b"\n" * 8192, env=env, stdout=log, stderr=subprocess.STDOUT)
        run(["make", "-C", busybox, "-j2", f"CROSS_COMPILE={build / 'host/bin/aarch64-linux-'}"],
            env=env, stdout=log, stderr=subprocess.STDOUT)
        shutil.copyfile(busybox / "busybox", out / "busybox")
        if "CONFIG_UDHCPD=y" not in config.read_text():
            raise ValueError("test-only DHCP server was not enabled")
    shutil.copyfile(source / "hostapd", out / "hostapd")
    image = out / "fixture.img"
    with image.open("xb") as stream:
        stream.truncate(64 * 1024 * 1024)
    run(["mformat", "-i", image, "::"])
    for name in ("hostapd", "helper", "busybox"):
        run(["mcopy", "-i", image, out / name, "::" + name])
    return time.monotonic() - start


def guest_script(build, fixture, icmp=None, tcp_bh=None, wired=False, guard_trace=None, signed_regdb=False):
    checked = {
        "/usr/sbin/wpa_supplicant": build / "target/usr/sbin/wpa_supplicant",
        "/usr/libexec/msd/msd-network-launch": build / "target/usr/libexec/msd/msd-network-launch",
        "/usr/libexec/msd/msd-firewall-monitor": build / "target/usr/libexec/msd/msd-firewall-monitor",
        "/run/hwsim/hostapd": fixture / "hostapd",
        "/run/hwsim/helper": fixture / "helper",
        "/run/hwsim/busybox": fixture / "busybox",
        "/usr/sbin/msd-wifi": build / "target/usr/sbin/msd-wifi",
        "/etc/msd-network/dhcpcd.conf": ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network/dhcpcd.conf",
        "/etc/init.d/S45msd-network": ROOT / "board/cardputerzero/rootfs-overlay/etc/init.d/S45msd-network",
    }
    text = (HERE / "hwsim-guest.sh").read_text()
    if signed_regdb:
        for name in ("regulatory.db", "regulatory.db.p7s"):
            checked[f"/lib/firmware/{name}"] = build / "target/lib/firmware" / name
        text = text.replace("# CHECK_SIGNED_REGDB", "\n".join((
            "/run/hwsim/helper regulatory JP",
            "/run/hwsim/helper regulatory 00",
            "dmesg | awk '/regulatory\\.db|certificates for regulatory database|Loaded X\\.509 cert.*wens/'",
        )))
    if wired:
        text = text.split("ap_pid=")[0] + (HERE / "wired-guest.sh").read_text()
    if guard_trace:
        checked["/run/hwsim/strace"] = guard_trace
        checked["/run/hwsim/guard-trace.sh"] = HERE / "guard-trace.sh"
        text = text.replace("umount /run/hwsim-input",
                            'cp /run/hwsim-input/strace /run/hwsim-input/guard-trace.sh /run/hwsim/\n'
                            'chmod 700 /run/hwsim/strace\numount /run/hwsim-input')
        text = text.replace("# GUARD_EXIT_CHECKS", '. /run/hwsim/guard-trace.sh "$mode"')
    if tcp_bh:
        checked["/run/hwsim/tcp-bh"] = tcp_bh
        checked["/etc/nftables.conf"] = ROOT / "board/cardputerzero/rootfs-overlay/etc/nftables.conf"
        if text.count("# TCP_BH_CHECKS") != 1:
            raise ValueError("missing TCP black-hole insertion point")
        text = text.replace("umount /run/hwsim-input",
                            "cp /run/hwsim-input/tcp-bh /run/hwsim/tcp-bh\nchmod 700 /run/hwsim/tcp-bh\numount /run/hwsim-input")
        text = text.replace("# TCP_BH_CHECKS", (HERE / "tcp-bh-guest.sh").read_text())
    if icmp:
        checked["/run/hwsim/icmp"] = icmp
        checked["/etc/nftables.conf"] = ROOT / "board/cardputerzero/rootfs-overlay/etc/nftables.conf"
        if text.count("# ICMP_CHECKS") != 1:
            raise ValueError("missing ICMP fixture insertion point")
        text = text.replace("umount /run/hwsim-input",
                            "cp /run/hwsim-input/icmp /run/hwsim/icmp\nchmod 700 /run/hwsim/icmp\numount /run/hwsim-input")
        text = text.replace("# ICMP_CHECKS", (HERE / "icmp-guest.sh").read_text())
    check = "\n".join(f"printf '%s  %s\\n' '{digest(source)}' '{target}' | sha256sum -c -"
                      for target, source in checked.items())
    return text.replace("# CHECK_INPUTS", check)


def check_signed_regdb(text, serial):
    domains = [line for line in text.splitlines() if line.startswith(b"HWSIM_REGDOMAIN=")]
    if domains != [b"HWSIM_REGDOMAIN=JP", b"HWSIM_REGDOMAIN=00"]:
        raise ValueError("missing regulatory country transition and reset")
    errors = (b"Direct firmware load for regulatory.db", b"failed to load regulatory.db",
              b"loaded regulatory.db is malformed or signature is missing/invalid")
    if any(marker in text or marker in serial for marker in errors):
        raise ValueError("regulatory database load failed")


def check_guest(text, icmp=False, tcp_bh=False):
    lines = text.splitlines()
    if tcp_bh:
        if b"TCP_MTU_PROBING=1" not in lines or b"TCP_BH_ACCEPTANCE=PASS" not in lines:
            raise ValueError("missing TCP black-hole evidence")
        for mode in (0, 1):
            pattern = rb"TCP_BH mode=%d complete=(\d) queued=(\d+) elapsed_ms=(\d+) initial_mss=(\d+) final_mss=(\d+) retrans=(\d+)" % mode
            result = next((re.fullmatch(pattern, line) for line in lines if re.fullmatch(pattern, line)), None)
            if result is None:
                raise ValueError("missing TCP comparison")
            complete, queued, elapsed, before, after, retrans = map(int, result.groups())
            if complete != mode or not retrans or (mode == 0 and elapsed < 30000) or (
                    mode == 1 and (queued != 262144 or not 0 < after < before)):
                raise ValueError("failed TCP comparison")
    if icmp:
        patterns = [
            rb"ICMP_PMTU case=tracked before=1000 after=800 frag_needed=[1-9][0-9]* echo=0 redirect=0",
            rb"ICMP_PMTU case=expired before=1000 after=800 frag_needed=[1-9][0-9]* echo=0 redirect=0",
            rb"ICMP6_PMTU before=1400 after=1280 packet_too_big=[1-9][0-9]* echo=0 redirect=0",
            rb"ICMP_FW_ACCEPTANCE=PASS",
        ]
        if any(not any(re.fullmatch(pattern, line) for line in lines) for pattern in patterns):
            raise ValueError("missing ICMP acceptance evidence")
    for case in ("wpa2", "sae", "nonpmf", "wrong", "missing", "noaddr"):
        prefix = f"HWSIM_CASE case={case} status=PASS seconds=".encode()
        if not any(line.startswith(prefix) and line[len(prefix):].isdigit() for line in lines):
            raise ValueError(f"missing successful hwsim case: {case}")
    if b"HWSIM_ALL_PASS=1" not in lines or b"HWSIM_GUEST_EXIT=0" not in lines:
        raise ValueError("hwsim acceptance did not complete")
    for marker in (b"HWSIM_FORGET=PASS", b"HWSIM_SECRET_AUDIT=PASS"):
        if lines.count(marker) < 6:
            raise ValueError("missing per-case forget or secret audit")
    for marker in (b"HWSIM_IDLE_WRITES=0", b"HWSIM_PRODUCT_WRITES=0", b"HWSIM_WRITE_CALIBRATION=PASS"):
        if marker not in lines:
            raise ValueError("missing persistent-write evidence")
    for case in (b"flush", b"monitor-kill"):
        if not any(line.startswith(b"FIREWALL_MONITOR case=" + case + b" status=PASS wait_seconds=") for line in lines):
            raise ValueError("missing firewall monitor failure evidence")
    for marker in (b"DHCP_LIMITS_PRIVACY=PASS", b"DHCP_LIMITS_UNUSED_OPTIONS=PASS", b"DHCP_LIMITS_UPSTREAM_MTU=1000"):
        if marker not in lines:
            raise ValueError("missing DHCP option/privacy evidence")
    if b"status=FAIL" in text or b"AUDIT=FAIL" in text:
        raise ValueError("hwsim contains a failed result")
    for secret in (b"fixture-only-4578", b"fixture-wrong-4578"):
        if secret in text or secret.hex().encode() in text:
            raise ValueError("fixture credential appeared in logs")


def check_guard_trace(text):
    for mode in (b"abnormal", b"stop"):
        match = re.search(rb"(?m)^GUARD_TRACE_BEGIN=" + mode + rb"\r?\n(.*?)"
                          rb"^GUARD_TRACE_END=" + mode + rb"\r?$", text, re.DOTALL)
        reaped = match and re.search(rb"(?m)^wait4\(([1-9]\d*),.+ = \1\r?$", match[1])
        if not reaped:
            raise ValueError(f"guard did not reap upstream: {mode!r}")
        if not re.search(rb"(?m)^kill\(-" + reaped[1] + rb", SIGKILL\)", match[1]):
            raise ValueError(f"guard did not signal upstream process group: {mode!r}")
        if b"GUARD_EXIT=" + mode + b":PASS" not in text:
            raise ValueError(f"guard exit evidence missing: {mode!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--prepared", type=Path)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--reusable", action="store_true")
    parser.add_argument("--icmp", action="store_true")
    parser.add_argument("--tcp-bh", action="store_true")
    parser.add_argument("--wired", action="store_true")
    parser.add_argument("--signed-regdb", action="store_true")
    parser.add_argument("--slot", choices=("A", "B"), default="A")
    parser.add_argument("--guard-trace", type=lambda path: Path(path).resolve())
    args = parser.parse_args()
    if args.wired and (args.icmp or args.tcp_bh or args.guard_trace or args.signed_regdb):
        parser.error("--wired is a separate acceptance run")
    if args.guard_trace and (args.icmp or args.tcp_bh or args.prepare_only):
        parser.error("--guard-trace is a separate acceptance run")
    build, out = args.build.resolve(), args.out.resolve()
    qemu.require_local_patches(build)
    if args.signed_regdb:
        config = build / "build/linux-custom/.config"
        settings = set(config.read_text().splitlines())
        if not {"CONFIG_CFG80211_REQUIRE_SIGNED_REGDB=y", "CONFIG_CFG80211_USE_KERNEL_REGDB_KEYS=y"} <= settings:
            raise ValueError("kernel must require signed regulatory data with its built-in keys")
    if args.seed and not json.loads((args.seed.resolve().parent / "result.json").read_text()).get("reusable_account"):
        parser.error("seed must come from an explicit test-only reusable account")
    if any(char.isspace() for char in str(out)):
        parser.error("QEMU fixture path must not contain whitespace")
    out.mkdir(parents=True, exist_ok=False)
    fixture = args.prepared.resolve() if args.prepared else out
    if args.prepared:
        previous = json.loads((fixture / "metadata.json").read_text())["sha256"]
        for path in (fixture / "fixture.img", fixture / "hostapd", fixture / "helper", fixture / "busybox",
                     HERE / "hwsim-fixture.c", HERE / "hwsim-manage.h", HERE / "hwsim-ra.h", HERE / "hwsim-hostapd.config",
                     HERE / "hwsim-busybox.config"):
            if previous[evidence_path(path)] != digest(path):
                raise ValueError(f"prepared fixture input changed: {path}")
    result = dict(hostapd_version=VERSION, source_sha256=SOURCE_HASH,
                  reusable_account=bool(args.reusable or args.seed),
                  busybox_version=BUSYBOX_VERSION, busybox_sha256=BUSYBOX_HASH,
                  baseline=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    if not args.prepared:
        result["build_seconds"] = prepare(build, out)
    icmp = None
    tcp_bh = None
    runtime_fixture = fixture / "fixture.img"
    if args.guard_trace:
        runtime_fixture = out / "guard-fixture.img"
        shutil.copyfile(fixture / "fixture.img", runtime_fixture)
        run(["mcopy", "-i", runtime_fixture, args.guard_trace, "::strace"])
        run(["mcopy", "-i", runtime_fixture, HERE / "guard-trace.sh", "::guard-trace.sh"])
    if args.icmp:
        icmp = out / "icmp"
        run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror",
             HERE / "icmp-fixture.c", "-o", icmp])
        runtime_fixture = out / "icmp-fixture.img"
        shutil.copyfile(fixture / "fixture.img", runtime_fixture)
        run(["mcopy", "-i", runtime_fixture, icmp, "::icmp"])
    if args.tcp_bh:
        tcp_bh = out / "tcp-bh"
        run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror",
             HERE / "tcp-bh-fixture.c", "-o", tcp_bh])
        if not args.icmp:
            runtime_fixture = out / "tcp-bh-fixture.img"
            shutil.copyfile(fixture / "fixture.img", runtime_fixture)
        run(["mcopy", "-i", runtime_fixture, tcp_bh, "::tcp-bh"])
    files = [fixture / "fixture.img", fixture / "hostapd", fixture / "helper", fixture / "busybox",
             build / "images/sdcard.img", build / "images/Image",
             build / "target/usr/sbin/wpa_supplicant",
             build / "target/usr/libexec/msd/msd-network-launch",
             build / "target/usr/libexec/msd/msd-firewall-monitor",
             build / "target/usr/sbin/msd-wifi", HERE / "hwsim-manage.h", HERE / "hwsim-busybox.config",
             ROOT / "package/msd-network/wifi.c", ROOT / "package/msd-network/wifi-address.h",
             HERE / "hwsim-fixture.c", HERE / "hwsim-ra.h", HERE / "hwsim-hostapd.config",
             HERE / "hwsim-guest.sh", Path(__file__),
             ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network/dhcpcd.conf",
             ROOT / "board/cardputerzero/rootfs-overlay/etc/init.d/S45msd-network"]
    if args.signed_regdb:
        files += [build / "target/lib/firmware" / name for name in ("regulatory.db", "regulatory.db.p7s")]
        files.append(config)
    if args.icmp:
        files += [icmp, runtime_fixture, HERE / "icmp-fixture.c", HERE / "icmp-guest.sh",
                  ROOT / "board/cardputerzero/rootfs-overlay/etc/nftables.conf"]
        for name in ("icmp-fixture.c", "icmp-guest.sh"):
            shutil.copyfile(HERE / name, out / name)
    if args.tcp_bh:
        files += [tcp_bh, runtime_fixture, HERE / "tcp-bh-fixture.c", HERE / "tcp-bh-guest.sh",
                  ROOT / "board/cardputerzero/rootfs-overlay/etc/nftables.conf"]
        for name in ("tcp-bh-fixture.c", "tcp-bh-guest.sh"):
            shutil.copyfile(HERE / name, out / name)
    if args.wired:
        files += [HERE / "wired-guest.sh", ROOT / "package/msd-network/wired.h",
                  ROOT / "package/msd-network/cleanup.h"]
        shutil.copyfile(HERE / "wired-guest.sh", out / "wired-guest.sh")
    if args.guard_trace:
        files += [args.guard_trace, runtime_fixture, HERE / "guard-trace.sh"]
    result["slot"] = args.slot
    result["sha256"] = {evidence_path(path): digest(path) for path in files}
    for name in ("hwsim-fixture.c", "hwsim-manage.h", "hwsim-ra.h", "hwsim-busybox.config", "hwsim-hostapd.config", "hwsim-guest.sh", "hwsim_qemu.py"):
        shutil.copyfile(HERE / name, out / name)
    for name in ("wifi.c", "wifi-address.h", "monitor.c", "guard.h", "firewall-ipc.h", "launch.c", "wired.h", "cleanup.h"):
        shutil.copyfile(ROOT / "package/msd-network" / name, out / name)
    (out / "metadata.json").write_text(json.dumps(result, indent=2) + "\n")
    if args.prepare_only:
        print("HWSIM_FIXTURE_READY=1", flush=True)
        return
    disk = out / "disk.img"
    run(["cp", "--sparse=always", args.seed.resolve() if args.seed else build / "images/sdcard.img", disk])
    if args.seed:
        external = qemu.module("hwsim_image", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
        seed_parts = external.partitions(disk)
        current_parts = external.partitions(build / "images/sdcard.img")
        result["seed_sha256"] = digest(args.seed.resolve())
        with (build / "images/sdcard.img").open("rb") as source, disk.open("r+b") as target:
            for number in (5, 6):
                old, current = seed_parts[number], current_parts[number]
                if (old["start"], old["size"]) != (current["start"], current["size"]):
                    raise ValueError("seed rootfs layout differs")
                source.seek(current["start"] * 512)
                target.seek(old["start"] * 512)
                remaining = current["size"] * 512
                allocated = 0
                while remaining:
                    chunk = source.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError("truncated rootfs partition")
                    target.write(chunk)
                    remaining -= len(chunk)
                    allocated += len(chunk)
                    if allocated >= 16 * 1024 * 1024 or not remaining:
                        target.flush()
                        run(["fallocate", "--dig-holes", disk])
                        allocated = 0
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
    run(["fallocate", "--dig-holes", disk])
    boot = qemu.module("hwsim_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    credentials = serial_with_diagnostics(boot, result).Credentials()
    if result["reusable_account"]:
        credentials.pin = b"Hwsim-only-PIN-2026"
        credentials.password = b"Hwsim-only-password-2026"
        credentials.pins = [credentials.pin]
        credentials.passwords = [credentials.password]
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"), QEMU_EXTRA_APPEND="quiet",
               QEMU_EXTRA_ARGS=f"-drive file={runtime_fixture},if=none,id=hwsim,format=raw,readonly=on "
                               "-device usb-storage,drive=hwsim")
    if args.wired:
        env["QEMU_EXTRA_ARGS"] = ("-device usb-hub,id=wired-hub " + env["QEMU_EXTRA_ARGS"] +
            f" -netdev user,id=wired,restrict=on,ipv6=off "
            f"-object filter-dump,id=wired-trace,netdev=wired,file={out / 'wired.pcap'}")

    def inspect(session, _qmp):
        if args.wired:
            wired_inspect(session, _qmp, out)
            return
        text = session.admin("hwsim", timeout=1200)
        (out / "guest.log").write_bytes(text)
        check_guest(text, icmp=args.icmp, tcp_bh=args.tcp_bh)
        if args.guard_trace:
            check_guard_trace(text)

    status, seconds = boot.supervise(
        out / "serial.log", out / "qmp.log",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)],
        1800, 10, env, credentials=credentials, fresh=not bool(args.seed),
        inspector=inspect, login_mode="user", preserve_evidence=True,
        admin_commands=({"wired-setup": ("/bin/sh", "-c", guest_script(build, fixture, wired=True), "wired", "setup"),
                         **{"wired-" + step: ("/bin/sh", "-c", (HERE / "wired-guest.sh").read_text(), "wired", step)
                            for step in ("up", "usb-off", "usb-on", "restored", "disconnect", "offline", "connect", "diagnostics",
                                         "break", "kill", "closed", "restart", "final")}}
                        if args.wired else
                        {"hwsim": ("/bin/sh", "-c", guest_script(
                            build, fixture, icmp, tcp_bh, guard_trace=args.guard_trace,
                            signed_regdb=args.signed_regdb))}))
    if not status and args.signed_regdb:
        try:
            check_signed_regdb((out / "guest.log").read_bytes(), (out / "serial.log").read_bytes())
        except ValueError as error:
            result["regdb_error"] = str(error)
            status = 1
    result.update(status=status, seconds=seconds)
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"HWSIM_QEMU status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
