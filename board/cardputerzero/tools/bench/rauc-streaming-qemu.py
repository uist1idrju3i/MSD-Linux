#!/usr/bin/env python3
"""Measure authenticated streaming installs on disposable, identical SD copies."""

import argparse
import csv
from collections import deque
from contextlib import contextmanager
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time

from importlib.util import module_from_spec, spec_from_file_location


ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
URL = "https://github.com/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb"
NORMAL = ("full", "aa", "cold", "warm", "corrupt")
FAULTS = ("403", "429", "200", "disconnect", "cancel-install", "cancel-readback")
CAPTURE_CAPABILITY = "adaptive-log-v1"


def load(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WRITER = load("streaming_writer", HERE / "rauc-writer-qemu.py")
BACKEND, PKI = WRITER.BACKEND, WRITER.PKI
BOOT, PRIOR = BACKEND.BOOT, BACKEND.PRIOR
HTTPS = load("streaming_https", HERE / "rauc-streaming-https.py")
PENDING_SIGNALS = deque(maxlen=1)


def command(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


class MeasurementTimeout(TimeoutError):
    pass


class QemuShutdownError(RuntimeError):
    pass


def check_interruption():
    try:
        number = PENDING_SIGNALS.popleft()
    except IndexError:
        return
    raise KeyboardInterrupt(f"received {signal.Signals(number).name}")


@contextmanager
def interruption_signals():
    def interrupted(number, _frame):
        PENDING_SIGNALS.append(number)

    handlers = {number: signal.signal(number, interrupted) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)
        check_interruption()


def stage_worker(connection, function, args):
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        connection.send((True, function(*args)))
    except BaseException as error:
        connection.send((False, error))
    finally:
        connection.close()


def bounded_call(deadline, function, *args):
    with interruption_signals():
        return bounded_stage(deadline, function, *args)


def receive_stage(connection, result, ready):
    try:
        result.append(connection.recv())
    except EOFError:
        result.append((False, RuntimeError("stage worker exited without a result")))
    except BaseException as error:
        result.append((False, error))
    finally:
        ready.set()


def bounded_stage(deadline, function, *args):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise MeasurementTimeout("whole-stage deadline reached")
    context = multiprocessing.get_context("fork")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=stage_worker, args=(sender, function, args))
    result, ready = [], threading.Event()
    reader = None
    try:
        check_interruption()
        process.start()
        sender.close()
        reader = threading.Thread(target=receive_stage, args=(receiver, result, ready), daemon=True)
        reader.start()
        while not ready.wait(min(0.1, max(0, deadline - time.monotonic()))):
            check_interruption()
            if time.monotonic() >= deadline:
                raise MeasurementTimeout("whole-stage deadline reached")
        check_interruption()
        success, value = result[0]
        if time.monotonic() >= deadline:
            raise MeasurementTimeout("whole-stage deadline reached")
        if not success:
            raise value
        return value
    finally:
        try:
            if process.pid is not None:
                for number in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(process.pid, number)
                    except ProcessLookupError:
                        if process.is_alive():
                            process.terminate() if number == signal.SIGTERM else process.kill()
                    process.join(0.5)
                process.join()
        finally:
            sender.close()
            if reader is not None and reader.ident is not None:
                reader.join()
            receiver.close()


def record(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def extract_rootfs(build, tree):
    command(build / "host/bin/fakeroot", "--", build / "host/bin/unsquashfs", "-no-progress", "-d", tree,
            build / "images/rootfs.squashfs")
    if (tree / "etc/shadow").stat().st_mode & 0o7777 != 0o600:
        raise ValueError("streaming fixture must preserve the 0600 mode of /etc/shadow")


def prepare(build, output):
    output.mkdir(parents=True, exist_ok=False)
    openssl = build / "host/bin/openssl"
    environment = dict(os.environ, PATH=f"{build}/host/bin:{build}/host/sbin:" + os.environ["PATH"])
    tls = output / "tls"
    tls.mkdir(mode=0o700)
    command(openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
            "-subj", "/CN=MSD streaming fixture TLS CA", "-keyout", tls / "ca.key",
            "-out", tls / "ca.pem", "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign", capture_output=True)
    command(openssl, "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-subj", "/CN=github.com", "-keyout", tls / "server.key", "-out", tls / "server.csr",
            capture_output=True)
    (tls / "server.ext").write_text("subjectAltName=DNS:github.com\nextendedKeyUsage=serverAuth\n"
                                    "basicConstraints=critical,CA:FALSE\n"
                                    "keyUsage=critical,digitalSignature,keyEncipherment\n")
    command(openssl, "x509", "-req", "-in", tls / "server.csr", "-CA", tls / "ca.pem",
            "-CAkey", tls / "ca.key", "-CAcreateserial", "-days", "2",
            "-extfile", tls / "server.ext", "-out", tls / "server.pem", capture_output=True)
    tree = output / "root"
    extract_rootfs(build, tree)
    ca = tree / "etc/ssl/certs/ca-certificates.crt"
    if ca.is_symlink() or not ca.is_file():
        raise ValueError("expected a regular product TLS CA bundle")
    with ca.open("ab") as stream:
        stream.write(b"\n" + (tls / "ca.pem").read_bytes())
    with (tree / "etc/hosts").open("a") as stream:
        stream.write("\n10.0.2.100 github.com\n")
    shutil.copyfile(HERE / "rauc-streaming-qemu-guest.sh", tree / "usr/libexec/msd/streaming-meter")
    progress = tree / "usr/libexec/msd/rauc-stage-progress"
    progress.rename(progress.with_name("streaming-original-progress"))
    shutil.copyfile(HERE / "rauc-streaming-capture.sh", progress)
    progress.chmod(0o755)
    compiler = subprocess.check_output(
        ["make", "-s", "-C", str(build), "printvars", "VARS=TARGET_CC"], text=True
    ).strip().removeprefix("TARGET_CC=")
    command(*shlex.split(compiler), "-Wall", "-Wextra", "-Werror", "-Os",
            HERE / "rauc-streaming-fetch.c", "-lcurl", "-o", tree / "usr/libexec/msd/streaming-fetch",
            env=dict(environment, CCACHE_DISABLE="1"))
    reboot = tree / "sbin/reboot"
    reboot.unlink()
    reboot.write_text("#!/bin/sh\nprintf '\\nMSD_TRYBOOT_REQUEST=%s\\n' \"$*\"\n")
    reboot.chmod(0o755)
    (tree / "usr/lib/msd/version").write_text("100\n")
    WRITER.squash(build, tree, output / "initial.squashfs")
    (tree / "usr/lib/msd/version").write_text("200\n")
    WRITER.squash(build, tree, output / "rootfs.squashfs")
    WRITER.boot_fixture(build / "images/boot.vfat", output / "boot.img", 200)
    for variant in ("full", "adaptive"):
        content = output / variant
        content.mkdir()
        for name in ("boot.img", "rootfs.squashfs"):
            os.link(output / name, content / name)
        adaptive = "adaptive=block-hash-index\n" if variant == "adaptive" else ""
        (content / "manifest.raucm").write_text(
            "[update]\ncompatible=msd_cardputerzero\nversion=200\n[bundle]\nformat=verity\n"
            f"[image.boot]\nfilename=boot.img\n{adaptive}"
            f"[image.rootfs]\nfilename=rootfs.squashfs\n{adaptive}")
        keys = build / "msd-rauc-dev"
        with tempfile.TemporaryDirectory(prefix="host-conf-", dir=output) as temporary:
            conf = PKI.host_config(Path(temporary), keys / "ca.pem")
            command(build / "host/bin/rauc", f"--conf={conf}",
                    f"--cert={keys / 'release.pem'}", f"--key={keys / 'release.key'}",
                    "bundle", content, output / f"{variant}.raucb", env=environment)
    paths = {name: PRIOR.digest(output / name) for name in (
        "boot.img", "rootfs.squashfs", "initial.squashfs", "full.raucb", "adaptive.raucb")}
    paths["product_sd"] = PRIOR.digest(build / "images/sdcard.img")
    paths["product_cms_ca"] = PRIOR.digest(build / "target/usr/lib/rauc/ca.pem")
    if paths["product_cms_ca"] != PRIOR.digest(tree / "usr/lib/rauc/ca.pem"):
        raise ValueError("fixture changed product CMS CA")
    tools = {name: dict(path=str(path), sha256=PRIOR.digest(path), version=subprocess.check_output(
        [str(path), *flags], text=True, stderr=subprocess.STDOUT).splitlines()[0])
        for name, (path, flags) in {
            "qemu": (Path(shutil.which("qemu-system-aarch64")), ["--version"]),
            "mcopy": (Path(shutil.which("mcopy")), ["-V"]),
            "gcc": (Path(shlex.split(compiler)[0]), ["--version"]),
            "rauc": (build / "host/bin/rauc", ["--version"]),
            "openssl": (openssl, ["version"]),
            "mksquashfs": (build / "host/bin/mksquashfs", ["-version"]),
        }.items()}
    record(output / "fixtures.json", dict(build=str(build), hashes=paths, tools=tools,
        kernel_release=sorted(path.name for path in (build / "target/lib/modules").iterdir()),
        fetch_binary_sha256=PRIOR.digest(tree / "usr/libexec/msd/streaming-fetch"),
        tls_ca_sha256=PRIOR.digest(tls / "ca.pem"), tls_server_sha256=PRIOR.digest(tls / "server.pem"),
        implementation=subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                               text=True).strip(),
        scripts={name: PRIOR.digest(HERE / name) for name in (
            "rauc-streaming-qemu.py", "rauc-streaming-qemu-guest.sh", "rauc-streaming-https.py",
            "rauc-streaming-fetch.c")}))


def guest(session, text, timeout, label="COMMAND"):
    start = len(session.text)
    session.send((f"printf '\\nMSD_{label}_BEGIN\\n'; ({text}); r=$?; "
                  f"printf '\\nMSD_{label}_RC=%s\\nMSD_{label}_END\\n' \"$r\"").encode())
    session.receive(f"MSD_{label}_END\r\n".encode(), timeout)
    result = session.text[start:].decode(errors="replace")
    if not re.search(rf"^MSD_{label}_RC=0\r?$", result, re.M):
        raise ValueError(f"guest {label} failed")
    return result


def network(session, timeout):
    guest(session, f"sh /usr/libexec/msd/streaming-meter network {int(time.time())}",
          timeout, "NETWORK")


def receive_any(session, markers, timeout):
    deadline = time.monotonic() + timeout
    while True:
        found = [(position, marker) for marker in markers
                 if (position := session.text.find(marker, session.cursor)) >= 0]
        if found:
            position, marker = min(found)
            session.cursor = position + len(marker)
            return marker
        if time.monotonic() >= deadline:
            raise TimeoutError("guest marker deadline reached")
        session.pump()


def evidence_directory(output):
    try:
        return str(output.resolve().relative_to(ROOT))
    except ValueError as error:
        raise ValueError("output-dir must be inside the repository") from error


def boot(build, fixtures, disk, output, inspector, fresh, timeout, credentials, port=None):
    deadline = time.monotonic() + timeout
    dtb = bounded_call(deadline, BACKEND.dtb_for, build, output, "A", 0)
    environment = BACKEND.environment(disk, build, dtb, "A")
    with BACKEND.short_sockets() as temporary:
        if port is not None:
            relay = Path(temporary) / "relay"
            shutil.copy2(Path(__file__).with_name("rauc-streaming-relay.py"), relay)
            relay.chmod(0o755)
            environment["MSD_STREAMING_PORT"] = str(port)
            environment["QEMU_EXTRA_ARGS"] = ("-device usb-net,netdev=fixture "
                f"-netdev user,id=fixture,guestfwd=tcp:10.0.2.100:443-cmd:{relay}")
        status, seconds = BOOT.supervise(
            output / "serial.log", Path(temporary) / "qmp.sock",
            [str(BOOT.HERE / "run-qemu.sh"), str(disk)], timeout, 5, environment,
            credentials, fresh, inspector=inspector, deadline=deadline)
    record(output / "boot.json", dict(status=status, seconds=seconds))
    process_file = output / "serial.process.json"
    process_info = json.loads(process_file.read_text()) if process_file.exists() else {}
    if process_info.get("interrupted") is not None:
        raise KeyboardInterrupt("QEMU supervision interrupted")
    if status and process_info.get("failure_phase") == "shutdown":
        raise QemuShutdownError(f"QEMU shutdown failed: {status}")
    if status == 124 or process_info.get("error") in ("TimeoutError", "MeasurementTimeout"):
        raise MeasurementTimeout(f"QEMU supervision deadline reached: {status}")
    if status:
        raise ValueError(f"QEMU supervision failed: {status}")
    return seconds


def seed(build, fixtures, output, timeout):
    deadline = time.monotonic() + timeout
    output.mkdir(parents=True, exist_ok=False)
    disk = output / "disk.img"
    bounded_call(deadline, BACKEND.prepare_disk, build / "images/sdcard.img", disk, fixtures / "initial.squashfs")

    def remaining():
        return BOOT.remaining_timeout(timeout, deadline)

    def inspect(session, _qmp):
        capability = guest(session, "sh /usr/libexec/msd/streaming-meter capabilities", remaining(), "CAPABILITIES")
        if f"MSD_CAPABILITY={CAPTURE_CAPABILITY}" not in capability:
            raise ValueError("seed lacks adaptive log capture")
        text = guest(session, "cat /usr/lib/msd/version /data/rauc/min-version; "
                     "test \"$(cat /usr/lib/msd/version)\" = 100 && "
                     "grep -qx 'version=100' /data/rauc/min-version && sync", remaining(), "SEED")
        control = guest(session, "sh /usr/libexec/msd/streaming-meter control", remaining(), "CONTROL")
        before, after = samples(control, "MSD_CONTROL_BEGIN", "MSD_CONTROL_AFTER", "MSD_IDLE_AFTER")
        if after["p3_write_sectors"] <= before["p3_write_sectors"]:
            raise ValueError("meter did not detect control write")
        idle = dict(re.findall(r"^([a-z0-9_]+)=([0-9.]+)\r?$",
                              control.split("MSD_IDLE_AFTER", 1)[1], re.M))
        if float(idle["sd_write_sectors"]) != after["sd_write_sectors"]:
            raise ValueError("idle window wrote to SD")
        remaining()
        (output / "seed.txt").write_text(capability + text + control)

    credentials = BOOT.serial_helpers().Credentials()
    with os.fdopen(os.open(output / "pin", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(credentials.pin)
    seconds = boot(build, fixtures, disk, output, inspect, True, remaining(), credentials)
    disk_hash = bounded_call(deadline, PRIOR.digest, disk)
    remaining()
    record(output / "seed.json", dict(seconds=seconds, disk_sha256=disk_hash,
                                      capabilities=[CAPTURE_CAPABILITY]))


def require_seed_capture(source, variant):
    if variant not in ("cold", "warm", "corrupt"):
        return
    try:
        manifest = json.loads((source.parent / "seed.json").read_text())
    except (OSError, ValueError) as error:
        raise ValueError("adaptive requires a new seed with adaptive-log-v1 capture") from error
    capabilities = manifest.get("capabilities") if isinstance(manifest, dict) else None
    if not isinstance(capabilities, list) or CAPTURE_CAPABILITY not in capabilities:
        raise ValueError("adaptive requires a new seed with adaptive-log-v1 capture")
    if manifest.get("disk_sha256") != PRIOR.digest(source):
        raise ValueError("adaptive capture capabilities belong to a different seed disk")


def indexes(fixtures, source):
    output = fixtures / "indexes"
    output.mkdir(exist_ok=False)
    entries = json.loads(subprocess.check_output(["sfdisk", "--json", str(source)]))["partitiontable"]["partitions"]
    manifest = {}
    with source.open("rb") as stream:
        for number, name in ((2, "boot.0"), (3, "boot.1"), (5, "rootfs.0"), (6, "rootfs.1")):
            entry = next(item for item in entries if item["node"] == str(source) + str(number))
            size = entry["size"] * 512 if number in (2, 3) else (fixtures / "initial.squashfs").stat().st_size
            if size % 4096:
                raise ValueError("unaligned image")
            stream.seek(entry["start"] * 512)
            hashes = bytearray()
            for _ in range(size // 4096):
                block = stream.read(4096)
                if len(block) != 4096:
                    raise ValueError("short disk image")
                hashes.extend(hashlib.sha256(block).digest())
            for variant, data in (("warm", hashes), ("corrupt", hashes[32:] + hashes[:32])):
                filename = f"{variant}-{name}.bhi"
                (output / filename).write_bytes(data)
                manifest[filename] = dict(sha256=PRIOR.digest(output / filename), bytes=len(data),
                                          slot=f"slot.{name}", indexed_bytes=size)
    record(fixtures / "indexes.json", dict(seed_sha256=PRIOR.digest(source), files=manifest))


def precondition(session, fixtures, server, variant, timeout):
    if variant not in ("warm", "corrupt"):
        text = guest(session, "test -z \"$(find /data/rauc -name block-hash-index -type f)\"",
                     timeout, "COLD")
        return text
    manifest = json.loads((fixtures / "indexes.json").read_text())
    commands = []
    for filename, item in manifest["files"].items():
        if not filename.startswith(variant + "-"):
            continue
        path = f"/fixture-index/{filename}"
        server.indexes[path] = (fixtures / "indexes" / filename).read_bytes()
        target = f"/data/rauc/{item['slot']}/hash-unknown/block-hash-index"
        commands.append(f"mkdir -p {target.rsplit('/', 1)[0]} && "
                        f"/usr/libexec/msd/streaming-fetch https://github.com{path} {target} && "
                        f"echo '{item['sha256']}  {target}' | sha256sum -c -")
    return guest(session, " && ".join(commands) + " && sync", timeout, "INDEX")


def samples(text, before="MSD_SAMPLE_BEFORE", after="MSD_SAMPLE_AFTER", end="MSD_UPDATE_RC"):
    match = re.search(rf"{before}\r?\n(.*?){after}\r?\n(.*?){end}", text, re.S)
    if match is None:
        raise ValueError("missing counter sample")
    result = []
    for group in match.groups():
        pairs = re.findall(r"^([a-z0-9_]+)=([0-9.]+)\r?$", group, re.M)
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError("duplicate counter")
        result.append({key: float(value) for key, value in pairs})
    return result


def measurements(text):
    before, after = samples(text)
    keys = ("sd_write_sectors", "rx_bytes", "uptime_seconds", "used_bytes",
            *(f"p{part}_write_sectors" for part in (1, 2, 3, 5, 6, 7)))
    if any(key not in before or key not in after for key in keys):
        raise ValueError("incomplete counter sample")
    result = {}
    for key in keys:
        if key == "used_bytes":
            continue
        delta = after[key] - before[key]
        if not math.isfinite(delta) or delta < 0:
            raise ValueError(f"invalid counter delta: {key}")
        result[key.replace("sectors", "bytes")] = delta * (512 if "sectors" in key else 1)
    result["peak_used_bytes"] = after["peak_used_bytes"]
    if not math.isfinite(result["peak_used_bytes"]) or result["peak_used_bytes"] < 0:
        raise ValueError("invalid RAM sample")
    result["baseline_used_bytes"] = before["used_bytes"]
    sections = re.search(r"MSD_SAMPLE_BEFORE\r?\n(.*?)MSD_SAMPLE_AFTER\r?\n(.*?)MSD_UPDATE_RC", text, re.S)
    for label, section in zip(("before", "after"), sections.groups()):
        entries = re.findall(r"^MSD_FILE=([0-9]+) (.*?)\r?$", section, re.M)
        result[f"logical_index_bytes_{label}"] = sum(
            int(size) for size, path in entries if path.endswith("/block-hash-index"))
        result[f"logical_status_bytes_{label}"] = sum(
            int(size) for size, path in entries if path.endswith(".raucs"))
    return result


def validate(text, variant, fault_counts=None, http_events=()):
    expected = 0 if variant in NORMAL else 1
    codes = re.findall(r"^MSD_UPDATE_RC=([0-9]+)\r?$", text, re.M)
    if codes != [str(expected)]:
        raise ValueError(f"unexpected update exit {codes}")
    if re.findall(r"^MSD_RUN_RC=([0-9]+)\r?$", text, re.M) != [str(expected)]:
        raise ValueError("guest command failed after update")
    if "MSD_PRIMARY=A" not in text or "MSD_LOCK=free" not in text:
        raise ValueError("primary changed or lock retained")
    state = re.search(r"MSD_BOOTSTATE_BEGIN\r?\n(.*?)MSD_BOOTSTATE_END", text, re.S)
    if not state or not re.search(r"^version=100\r?$", state[1], re.M):
        raise ValueError("version floor changed before health")
    trying = re.findall(r"^trying=(.*)\r?$", state[1], re.M)
    wanted = ["B"] if expected == 0 else [""]
    absent = expected == 1 and not trying and "MSD_BOOTSTATE=absent" in state[1]
    if [value.strip() for value in trying] != wanted and not absent:
        raise ValueError(f"unexpected trying state {trying}")
    if ("MSD_TRYBOOT_REQUEST=0 tryboot" in text) != (expected == 0):
        raise ValueError("incorrect activation")
    mounts = re.search(r"MSD_MOUNTS_BEGIN\r?\n(.*?)MSD_MOUNTS_END", text, re.S)
    if mounts is None or re.search(r" /(?:run/rauc|data/rauc)/", mounts[1]):
        raise ValueError("RAUC mount remains")
    if "MSD_RESOURCES=clear" not in text:
        raise ValueError("RAUC block resources remain")
    if expected == 0 and not re.search(r"^slot=B\r?$", text, re.M):
        raise ValueError("missing readback marker")
    if expected == 1 and (re.search(r"^slot=B\r?$", text, re.M) or
                          "Check the error above and retry explicitly" not in text):
        raise ValueError("failure retained readback marker or omitted retry guidance")
    if variant.startswith("cancel-"):
        if (f"MSD_CANCEL={variant.removeprefix('cancel-')}" not in text or
                "Cancellation pending" not in text or "cancelled at a safe boundary" not in text):
            raise ValueError("cancellation did not occur inside the requested stage")
    if variant in ("403", "429", "200", "disconnect"):
        count = (fault_counts or {}).get(variant, 0)
        if type(count) is not int or count < 1:
            raise ValueError("network fault was not applied to a request")
        armed = re.search(r"^MSD_NETWORK_FAULT_READY=" + re.escape(variant) + ";", text, re.M)
        if armed is None:
            raise ValueError("network fault was not armed during install")
        failure = text[armed.end():]
        reasons = {
            "403": r"request failed \(HTTP 403[,)]",
            "200": r"request failed \(HTTP 200[,)]|range requests not supported by server",
            "429": r"(?:HTTP[^\n]*429|requested URL returned error: 429)",
            "disconnect": r"end of response[^\n]*bytes missing|transfer closed|partial file|SSL_read[^\n]*(?:EOF|eof)|Connection reset by peer|Recv failure",
        }
        if not re.search(reasons[variant], failure) or (
                variant in ("429", "disconnect") and "request failed (no more retries)" not in failure):
            raise ValueError("update did not fail for the injected network fault")
    retry_intervals = []
    if variant == "429":
        baseline_delays = []
        for earlier, later in zip(http_events, http_events[1:]):
            if all(event.get("mode") == "range" and event.get("status") in (200, 206)
                   and event.get("complete") and not event.get("fault_applied")
                   for event in (earlier, later)):
                ended = earlier.get("response_end_seconds")
                if not isinstance(ended, (int, float)) or not math.isfinite(ended):
                    raise ValueError("Retry-After indistinguishable / 区別できない: invalid baseline delay")
                delay = later["seconds"] - ended
                if not math.isfinite(delay):
                    raise ValueError("Retry-After indistinguishable / 区別できない: invalid baseline delay")
                if delay >= 0:
                    baseline_delays.append(delay)
        if not baseline_delays:
            raise ValueError("Retry-After indistinguishable / 区別できない: no non-429 baseline intervals")
        baseline_max = max(baseline_delays)
        previous = {}
        for event in http_events:
            if not (event.get("fault_applied") and event.get("mode") == "429" and event.get("status") == 429):
                continue
            if event.get("retry_after") != HTTPS.RETRY_AFTER_SECONDS or not event.get("range"):
                raise ValueError("missing Retry-After request evidence")
            key = (event["path"], event["range"])
            if key in previous:
                interval = event["seconds"] - previous[key]
                if not math.isfinite(interval):
                    raise ValueError("Retry-After indistinguishable / 区別できない: invalid retry interval")
                if interval - baseline_max < HTTPS.RETRY_AFTER_SECONDS:
                    raise ValueError("Retry-After indistinguishable / 区別できない: "
                                     f"interval={interval}s minus baseline_max={baseline_max}s "
                                     f"is less than {HTTPS.RETRY_AFTER_SECONDS}s")
                retry_intervals.append(interval)
            ended = event.get("response_headers_end_seconds")
            if not isinstance(ended, (int, float)) or not math.isfinite(ended):
                raise ValueError("Retry-After indistinguishable / 区別できない: missing flushed response headers")
            previous[key] = ended
        if not retry_intervals:
            raise ValueError("no observed Retry-After retry interval")
    if variant in ("cold", "warm", "corrupt"):
        captured = re.findall(r"MSD_ADAPTIVE_LOG_BEGIN\r?\n(.*?)MSD_ADAPTIVE_LOG_END", text, re.S)
        if len(captured) != 1:
            raise ValueError("missing captured adaptive install log")
        adaptive_log = captured[0]
        completed = len(re.findall(r"access stats for zero chunk: count=[0-9]+", adaptive_log))
        fallback = any(message in adaptive_log for message in (
            "Continuing after adaptive mode error", "Ignoring adaptive method", "No compatible adaptive method"))
        if completed != 2 or fallback:
            raise ValueError("both images must complete block-hash-index without raw-copy fallback")
    result = measurements(text)
    if retry_intervals:
        result["retry_after_min_seconds"] = min(retry_intervals)
        result["retry_after_baseline_max_seconds"] = baseline_max
        result["retry_after_margin_seconds"] = min(retry_intervals) - baseline_max
    if variant in ("403", "429", "200", "disconnect"):
        result["injected_fault_requests"] = fault_counts[variant]
    if variant in ("cold", "warm", "corrupt"):
        result["adaptive_completed_images"] = completed
    if any(result[f"p{part}_write_bytes"] for part in (1, 2, 5)):
        raise ValueError("running or shared boot partition written")
    if expected == 0 and any(result[f"p{part}_write_bytes"] <= 0 for part in (3, 6)):
        raise ValueError("inactive images were not both written")
    return result


def run(build, fixtures, source, output, variant, timeout):
    deadline = time.monotonic() + timeout
    evidence = evidence_directory(output)
    bounded_call(deadline, require_seed_capture, source, variant)
    output.mkdir(parents=True, exist_ok=False)
    disk = output / "disk.img"
    bounded_call(deadline, command, "cp", "--reflink=auto", "--sparse=always", source, disk)
    source_hash = bounded_call(deadline, PRIOR.digest, source)
    info = dict(variant=variant, status="running", seed_sha256=source_hash,
                scripts={path.name: PRIOR.digest(path) for path in Path(__file__).parent.glob("rauc-streaming-*")
                         if path.is_file()})
    credentials = BOOT.serial_helpers().Credentials()
    credentials.pin = (source.parent / "pin").read_bytes()
    if variant in ("warm", "corrupt") and json.loads(
            (fixtures / "indexes.json").read_text())["seed_sha256"] != source_hash:
        raise ValueError("index fixtures belong to a different initial disk")
    bundle = fixtures / ("adaptive.raucb" if variant in ("cold", "warm", "corrupt") else "full.raucb")
    content = bounded_call(deadline, bundle.read_bytes)
    with HTTPS.serving(content, fixtures / "tls/server.pem", fixtures / "tls/server.key") as server:

        def remaining():
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise TimeoutError("whole-run QEMU deadline reached")
            return seconds

        def inspect(session, _qmp):
            network(session, remaining())
            initial = guest(session, "sh /usr/libexec/msd/streaming-meter snapshot", remaining(), "PRECONDITION_BEFORE")
            setup = precondition(session, fixtures, server, variant, remaining())
            final = guest(session, "sh /usr/libexec/msd/streaming-meter snapshot", remaining(), "PRECONDITION_AFTER")
            info["precondition_p7_write_bytes"] = 512 * (
                float(re.search(r"^p7_write_sectors=([0-9]+)", final, re.M)[1]) -
                float(re.search(r"^p7_write_sectors=([0-9]+)", initial, re.M)[1]))
            (output / "precondition.txt").write_text(setup)
            record(output / "precondition-http.json", server.events)
            server.events = []
            server.started = time.monotonic()
            start = len(session.text)
            session.send((f"printf '\\nMSD_RUN_BEGIN\\n'; sh /usr/libexec/msd/streaming-meter "
                          f"install {variant} {URL}; r=$?; "
                          "printf '\\nMSD_RUN_RC=%s\\nMSD_RUN_END\\n' \"$r\"").encode())
            def prompt(marker):
                if receive_any(session, (marker, b"MSD_RUN_END\r\n"), remaining()) != marker:
                    (output / "update.txt").write_text(session.text[start:].decode(errors="replace"))
                    raise ValueError("update failed before the next consent prompt")

            prompt(" / bundleを検証しますか（HTTPSでは通信します）? [y/N] ".encode())
            session.send(b"y")
            prompt(" / 署名済みの版200を適用して再起動しますか? [y/N] ".encode())
            session.send(b"y")
            if variant in ("403", "429", "200", "disconnect"):
                ready = f"MSD_NETWORK_FAULT_READY={variant};".encode()
                if receive_any(session, (ready, b"MSD_RUN_END\r\n"), remaining()) != ready:
                    raise ValueError("update ended before network fault could be armed during a real slot write")
                with server.lock:
                    server.mode = variant
            session.receive(b"MSD_RUN_END\r\n", remaining())
            text = session.text[start:].decode(errors="replace")
            (output / "update.txt").write_text(text)
            with server.lock:
                fault_counts = dict(server.fault_counts)
                http_events = [dict(event) for event in server.events]
            info.update(validate(text, variant, fault_counts, http_events))
            info["status"] = "passed"
            info["evidence_dir"] = evidence

        primary_error = None
        try:
            info["boot_and_probe_seconds"] = boot(
                build, fixtures, disk, output, inspect, False, remaining(), credentials, server.server_port)
            if info["status"] != "passed":
                raise ValueError("probe did not complete")
        except BaseException as error:
            primary_error = error
            info.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                        error=f"{type(error).__name__}: {error}")
            raise
        finally:
            with server.lock:
                info["fault_counts"] = dict(server.fault_counts)
            verification_error = None
            info["seed_unchanged"] = None
            if info["status"] != "interrupted":
                try:
                    info["seed_unchanged"] = bounded_call(deadline, PRIOR.digest, source) == source_hash
                    if not info["seed_unchanged"]:
                        raise ValueError("source snapshot changed")
                except BaseException as error:
                    verification_error = error
                    detail = f"{type(error).__name__}: {error}"
                    if primary_error is None:
                        info.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                                    error=detail)
                    else:
                        info.setdefault("secondary_errors", []).append(dict(stage="source-verification", error=detail))
            info["http_body_bytes"] = sum(event["body_bytes"] for event in server.events)
            info["http_requests"] = len(server.events)
            info["http_statuses"] = [event["status"] for event in server.events]
            record(output / "http.json", server.events)
            record(output / "result.json", info)
            if verification_error is not None and primary_error is None:
                raise verification_error
    return info


def estimate(pilot, build_seconds, seed_seconds, prior_qemu_seconds=0):
    if pilot.get("status") != "passed" or pilot.get("variant") != "full":
        raise ValueError("a successful full pilot is required")
    normal = pilot["boot_and_probe_seconds"]
    if (not math.isfinite(normal) or normal <= 0 or
            any(not math.isfinite(value) or value < 0 for value in (build_seconds, seed_seconds, prior_qemu_seconds))):
        raise ValueError("invalid pilot duration")
    qemu = prior_qemu_seconds + seed_seconds + normal * 25 * 1.5 + max(normal * 1.5, 180) * 6 + 1800
    return dict(build_seconds=build_seconds, seed_seconds=seed_seconds, pilot_seconds=normal,
                estimated_qemu_seconds=qemu, estimated_build_and_qemu_seconds=qemu + build_seconds,
                prior_qemu_seconds=prior_qemu_seconds, within_four_hours=qemu + build_seconds <= 14400)


def summarize(rows):
    identifiers = [row["run_id"] for row in rows]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate run ID")
    result = {}
    for variant in NORMAL + FAULTS:
        selected = [row for row in rows if row["variant"] == variant]
        passed = [row for row in selected if row["status"] == "passed"]
        expected = 5 if variant in NORMAL else 1
        item = dict(expected=expected, completed=len(selected), passed=len(passed),
                    complete=len(selected) == expected and len(passed) == expected)
        for metric in ("uptime_seconds", "http_body_bytes", "rx_bytes", "peak_used_bytes",
                       "p3_write_bytes", "p6_write_bytes", "p7_write_bytes"):
            values = [row[metric] for row in passed]
            if any(not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0
                   for value in values):
                raise ValueError("invalid metric")
            if values:
                item[metric] = dict(median=statistics.median(values), minimum=min(values), maximum=max(values))
        result[variant] = item
    return result


def save_rows(output, rows):
    metrics = ("uptime_seconds", "boot_and_probe_seconds",
              "http_body_bytes", "rx_bytes", "baseline_used_bytes", "peak_used_bytes",
              "sd_write_bytes", *(f"p{part}_write_bytes" for part in (1, 2, 3, 5, 6, 7)),
              "precondition_p7_write_bytes", "logical_index_bytes_before", "logical_index_bytes_after",
              "logical_status_bytes_before", "logical_status_bytes_after")
    with (output / "results.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, ("run_id", "variant", "repeat", "metric", "value", "unit", "valid", "note"))
        writer.writeheader()
        for row in rows:
            note = f"status={row['status']}; evidence={row.get('evidence_dir', '')}; {row.get('error', '')}"
            values = [(metric, row[metric]) for metric in metrics if metric in row]
            if not values:
                values = [("completed", 0)]
            for metric, value in values:
                writer.writerow(dict(run_id=row["run_id"], variant=row["variant"],
                    repeat=row["run_id"].rsplit("-", 1)[1], metric=metric, value=value,
                    unit="s" if metric.endswith("seconds") else "flag" if metric == "completed" else "bytes",
                    valid=int(row["status"] == "passed"), note=note))
    record(output / "rows.json", rows)
    record(output / "summary.json", summarize(rows))


def matrix(build, fixtures, source, output, pilot_path, build_seconds, seed_seconds, timeout, prior_qemu_seconds=0):
    require_seed_capture(source, "cold")
    pilot = json.loads(pilot_path.read_text())
    projection = estimate(pilot, build_seconds, seed_seconds, prior_qemu_seconds)
    output.mkdir(parents=True, exist_ok=False)
    record(output / "estimate.json", projection)
    if not projection["within_four_hours"]:
        raise ValueError("estimated build and QEMU duration exceeds four hours; stopping")
    if pilot["seed_sha256"] != PRIOR.digest(source):
        raise ValueError("pilot used a different initial disk")
    rows = [dict(pilot, run_id="full-1")]
    save_rows(output, rows)
    start = time.monotonic()
    budget = 14400 - build_seconds - seed_seconds - prior_qemu_seconds - pilot["boot_and_probe_seconds"] - 1800
    plan = [(variant, repeat) for repeat in range(1, 6) for variant in NORMAL
            if (variant, repeat) != ("full", 1)] + [(variant, 1) for variant in FAULTS]
    try:
        for number, (variant, repeat) in enumerate(plan):
            upper = {v: max((row["boot_and_probe_seconds"] for row in rows if row["variant"] == v),
                            default=pilot["boot_and_probe_seconds"] * 1.2) * 1.25 for v in NORMAL}
            remaining = sum(upper[v] if v in NORMAL else max(upper["full"], 180)
                            for v, _ in plan[number:])
            if time.monotonic() - start + remaining > budget:
                raise ValueError("updated estimate exceeds four hours; stopping before next run")
            run_id = f"{variant}-{repeat}"
            try:
                run_timeout = min(timeout, int(budget - (time.monotonic() - start) - 60))
                if run_timeout < 1:
                    raise ValueError("no time remains for another run")
                item = run(build, fixtures, source, output / run_id, variant, run_timeout)
            except BaseException:
                path = output / run_id / "result.json"
                item = json.loads(path.read_text()) if path.exists() else dict(variant=variant, status="failed")
                rows.append(dict(item, run_id=run_id))
                raise
            rows.append(dict(item, run_id=run_id))
            save_rows(output, rows)
            print(f"{run_id}: {item['status']}; update={item['uptime_seconds']}s; "
                  f"payload={item['http_body_bytes']} bytes", flush=True)
    finally:
        save_rows(output, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "seed", "indexes", "run", "matrix"))
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--variant", choices=NORMAL + FAULTS, default="full")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--pilot", type=Path)
    parser.add_argument("--build-seconds", type=float)
    parser.add_argument("--seed-seconds", type=float)
    parser.add_argument("--prior-qemu-seconds", type=float, default=0)
    args = parser.parse_args()
    if args.timeout <= 0 or args.timeout > 3600:
        parser.error("timeout must be 1..3600")
    build, fixtures, output = args.build.resolve(), args.fixtures.resolve(), args.output_dir.resolve()
    try:
        evidence_directory(output)
    except ValueError as error:
        parser.error(str(error))
    if args.action == "prepare":
        prepare(build, fixtures)
    elif args.action == "seed":
        seed(build, fixtures, output, args.timeout)
    elif args.action in ("run", "indexes", "matrix"):
        if args.seed is None:
            parser.error("run requires --seed")
        if args.action == "indexes":
            indexes(fixtures, args.seed.resolve())
        elif args.action == "matrix":
            if args.pilot is None or args.build_seconds is None or args.seed_seconds is None:
                parser.error("matrix requires --pilot, --build-seconds and --seed-seconds")
            matrix(build, fixtures, args.seed.resolve(), output, args.pilot,
                   args.build_seconds, args.seed_seconds, args.timeout, args.prior_qemu_seconds)
        else:
            print(json.dumps(run(build, fixtures, args.seed.resolve(), output, args.variant, args.timeout), indent=2))
    return 0


def cli():
    try:
        return main()
    except (TimeoutError, QemuShutdownError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 124 if isinstance(error, TimeoutError) else 1


if __name__ == "__main__":
    raise SystemExit(cli())
