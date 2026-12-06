#!/usr/bin/env python3
"""Supervise one QEMU phase and publish fail-closed run results."""

import argparse
import csv
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import stat
import sys
import tempfile
import time

_previous_path = list(sys.path)
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import timing
finally:
    sys.path[:] = _previous_path


SCHEMA = "fs-compare-v2/1"
MARKERS = {"run": "msd.fscmp: finished", "verify": "msd.fscmp: recovery_finished"}
CUT_MARKERS = {"T2": "msd.fscmp: workload-start", "T3": "msd.fscmp: writer-start"}
SERIAL_WAIT_NOTICE = re.compile(
    r"(?:\S*/)?qemu-system-aarch64: -serial unix:"
    r"(?P<socket>/[^\r\n,:]*/fscmp-v2-[a-z0-9_]{8}/serial\.sock),server=on,wait=on: "
    r"info: QEMU waiting for connection on: disconnected:unix:(?P=socket),server=on")
GROW_COMPLETE_MARKERS = ("msd-data: setup synchronized",
                         "msd-data: setup synchronized / 初期設定の同期が完了しました。")


def serial_helpers():
    path = Path(__file__).resolve().parents[3] / "qemu/serial-session.py"
    spec = importlib.util.spec_from_file_location("fscmp_serial", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def credentials(path, directory, fresh, serial):
    path = Path(path)
    if path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("credential_in_archive")
    parent = path.parent.stat()
    if stat.S_IMODE(parent.st_mode) != 0o700 or parent.st_uid != os.getuid():
        raise ValueError("credential_permissions")
    value = serial.Credentials()
    if fresh:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise ValueError("credential_create") from error
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(dict(pin=value.pin.decode(), recovery=None), stream)
    else:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as error:
            raise ValueError("credential_missing") from error
        with os.fdopen(fd) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
                raise ValueError("credential_permissions")
            try:
                data = json.loads(stream.read(1024))
                pin, recovery = data["pin"], data["recovery"]
                if not re.fullmatch(r"[a-f0-9]{24}", pin) or not re.fullmatch(r"[A-Z2-7]{32}", recovery):
                    raise ValueError()
                value.pin, value.recovery = pin.encode(), recovery.encode()
            except (ValueError, KeyError, TypeError):
                raise ValueError("credential_invalid") from None
    return value


def save_credentials(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
    with os.fdopen(fd, "w") as stream:
        json.dump(dict(pin=value.pin.decode(), recovery=value.recovery.decode()), stream)
        stream.flush()
        os.fsync(stream.fileno())


def serial_progress(session, phase):
    text = session.text
    if b"Initialization was interrupted." in text:
        raise ValueError("serial_pending_image")
    if b"Boot stopped." in text:
        raise ValueError("serial_unknown_image")
    if ((phase == "run" and b"Enter PIN:" in text)
            or (phase == "verify" and b"Set a new PIN" in text)):
        raise ValueError("serial_image_state")
    if phase == "verify" and text.count(b"Enter PIN:") > 1:
        raise ValueError("serial_pin_rejected")
    if phase == "verify" and (b"A recovery key is required." in text or b"Enter the recovery key:" in text):
        raise ValueError("serial_pin_unavailable")
    if session.serial_eof:
        raise ValueError("serial_eof")
    if session.auth != (3 if phase == "run" else 1):
        return b""
    error_marker = b"msd.fscmp: error=guest_error\n" if b"msd.fscmp: error=" in text else b""
    return error_marker + b"\n".join(re.findall(
        rb"msd\.fscmp: (?:capture-ready|finished|recovery_finished|writer-start|"
        rb"workload-start mode=(?:repeat|once|negative-control)|"
        rb"W4 bytes=[0-9]+ cycle=[0-9]+|T3_FSYNC_ACK seq=[0-9]+)\r?(?=\n)", text)) + b"\n"


def atomic_write(path, content):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path, value):
    atomic_write(path, (json.dumps(value, indent=2) + "\n").encode())


def load_json(path):
    with Path(path).open() as stream:
        return json.load(stream)


def qmp_quit(path, timeout):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout)
        connection.connect(str(path))
        with connection.makefile("rwb") as stream:
            if "QMP" not in json.loads(stream.readline()):
                raise ValueError("QMP greeting missing")
            for command in ("qmp_capabilities", "quit"):
                stream.write(json.dumps({"execute": command, "id": command}).encode() + b"\n")
                stream.flush()
                deadline = time.monotonic() + timeout
                while True:
                    connection.settimeout(max(0.001, deadline - time.monotonic()))
                    response = json.loads(stream.readline())
                    if response.get("id") == command:
                        if "return" not in response:
                            raise ValueError(f"QMP {command} rejected: {response}")
                        break
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"QMP {command} timed out")


def signal_group(process, number):
    try:
        os.killpg(process.pid, number)
        return True
    except ProcessLookupError:
        return False


def reap(process, timeout):
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def supervise(directory, phase, test, command, timeout=86400, grace=5, credential_path=None,
              seed_contract=None):
    directory = Path(directory)
    result_path = directory / f"phase-{phase}.json"
    request_path = directory / f"request-{phase}.json"
    log_path = directory / f"qemu-{phase}.log"
    if result_path.exists() or request_path.exists() or log_path.exists():
        raise FileExistsError("phase output already exists")
    result = dict(schema=SCHEMA, phase=phase, test=test, reaped=False,
                  returncode=None, mode=None, qmp_quit=False, fallback=[],
                  cut_intent=False, cut_sent=False, error=None)
    process = None
    session = None
    saved_credentials = False
    live_log = b""
    interrupted = False
    auth_phase = "verify" if seed_contract is not None else phase
    seed_accepted = False
    boot_span = timing.begin("boot", "launch-to-progress", phase)
    unlock_span = None
    active_span = None
    stop_span = None

    def interrupt(_number, _frame):
        nonlocal interrupted
        interrupted = True

    handlers = {number: signal.signal(number, interrupt)
                for number in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
    try:
        with tempfile.TemporaryDirectory(prefix="fscmp-v2-") as temporary, log_path.open("xb") as log:
            qmp_path = Path(temporary) / "qmp.sock"
            environment = dict(os.environ, QEMU_QMP_SOCKET=str(qmp_path))
            if credential_path is not None:
                serial = serial_helpers()
                secret = credentials(credential_path, directory, auth_phase == "run", serial)
                if seed_contract is not None:
                    import seed
                    contract = seed.load(seed_contract)
                    seed.require(contract["schema"] == seed.SCHEMA and seed.ID.fullmatch(contract["nonce"]),
                                 "seed_contract_invalid")
                capture_limit = 8 * 1024 * 1024
                if os.environ.get("FSCMP_ENVIRONMENT_FILE"):
                    capture_limit = load_json(os.environ["FSCMP_ENVIRONMENT_FILE"])["storage"]["log_limit"]
                if type(capture_limit) is not int or capture_limit <= 0:
                    raise ValueError("serial_capture_limit")
                environment["QEMU_SERIAL_SOCKET"] = str(Path(temporary) / "serial.sock")
            process = subprocess.Popen(command, stdout=subprocess.PIPE if credential_path is not None else log,
                                       stderr=subprocess.PIPE if credential_path is not None else subprocess.STDOUT,
                                       env=environment, start_new_session=True)
            if credential_path is not None:
                session = serial.Session(process, Path(environment["QEMU_SERIAL_SOCKET"]), secret,
                                         auth_phase == "run", capture_limit=capture_limit)
                session.before_authenticate = lambda current: serial_progress(current, auth_phase)
            result["pid"] = process.pid
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                if session is not None:
                    session.pump(0.02)
                    progress = serial_progress(session, auth_phase)
                    if boot_span and unlock_span is None and (
                            b"Enter PIN:" in session.text or b"Set a new PIN" in session.text):
                        unlock_span = timing.begin("unlock", "initial-setup" if auth_phase == "run"
                                                   else "ready-unlock", phase, parent=boot_span)
                    if seed_contract is not None and not seed_accepted:
                        import seed_vm
                        if b"msd.fscmp: error=" in session.text:
                            raise ValueError("seed_probe_failed")
                        expected = dict(contract["facts"], clean=phase == "run")
                        if f"msd.seed: {contract['nonce']} end".encode() in session.text:
                            seed.require(contract["boot"]["dtb_sha256"].encode() in
                                         session.capture.channels["stderr"], "seed_dtb_mismatch")
                        seed_accepted = seed_vm.gate(session, contract["nonce"], expected, phase)
                        if not seed_accepted:
                            progress = b""
                    if session.auth == (3 if auth_phase == "run" else 1):
                        result["authenticated"] = True
                        if auth_phase == "run" and not saved_credentials:
                            save_credentials(credential_path, secret)
                            saved_credentials = True
                    if progress != live_log:
                        atomic_write(log_path, progress)
                        live_log = progress
                    if progress.strip() and boot_span:
                        if unlock_span:
                            timing.end(unlock_span)
                            unlock_span = None
                        timing.end(boot_span)
                        boot_span = None
                        active_span = timing.begin("recovery" if phase == "verify" else "workload",
                                                   "progress-to-finish", phase)
                    if active_span and MARKERS[phase].encode() in progress:
                        timing.end(active_span)
                        active_span = None
                if interrupted or time.monotonic() >= deadline:
                    result["mode"] = "abort"
                    result["error"] = "interrupted" if interrupted else "timeout"
                    break
                if request_path.exists():
                    result["mode"] = load_json(request_path)["mode"]
                    if seed_contract is not None and not seed_accepted and result["mode"] != "abort":
                        raise ValueError("seed_gate_missing")
                    break
                if session is None:
                    time.sleep(0.02)
            if process.poll() is None:
                stop_span = timing.begin("cut" if result["mode"] == "cut" else "cleanup",
                                         "stop-and-reap", phase)
                if result["mode"] == "normal":
                    qmp_quit(qmp_path, grace)
                    result["qmp_quit"] = True
                    reap(process, grace)
                elif result["mode"] == "cut":
                    text = log_path.read_text(errors="replace")
                    if phase != "run" or test not in CUT_MARKERS or CUT_MARKERS[test] not in text:
                        raise ValueError("unplanned cut or missing cut marker")
                    write_json(directory / "cut-intent.json", {
                        "schema": SCHEMA, "test": test, "phase": phase,
                        "marker": CUT_MARKERS[test], "monotonic": time.monotonic(),
                    })
                    result["cut_intent"] = True
                    result["cut_sent"] = signal_group(process, signal.SIGKILL)
                    reap(process, grace)
                elif result["mode"] == "abort":
                    result["stop_pid"] = os.getpid()
                else:
                    raise ValueError("unknown stop request")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        if credential_path is None:
            result["error"] = str(error)
        elif session is not None and session.capture.failed:
            result["error"] = "serial_privacy"
        else:
            reasons = {"credential_in_archive", "credential_permissions", "credential_create",
                       "credential_missing", "credential_invalid", "serial_pending_image",
                       "serial_unknown_image", "serial_image_state", "serial_pin_rejected", "serial_eof",
                       "serial_capture_limit", "serial_pin_unavailable"}
            result["error"] = str(error) if str(error) in reasons or str(error).startswith("seed_") else "serial_supervision"
    finally:
        if process is not None:
            for number in (signal.SIGTERM, signal.SIGKILL):
                if process.poll() is None:
                    result["fallback"].append(signal.Signals(number).name)
                    signal_group(process, number)
                    reap(process, grace)
            result["returncode"] = process.poll()
            result["reaped"] = result["returncode"] is not None
        if session is not None:
            session.before_authenticate = None
            try:
                session.drain()
            except (OSError, ValueError):
                result["error"] = result["error"] or ("serial_privacy" if session.capture.failed else "serial_capture")
            if not result.get("authenticated"):
                session.capture.failed = True
                result["error"] = result["error"] or "serial_authentication_incomplete"
            try:
                session.save(log_path, ("stdout", "stderr", "serial"))
            except (OSError, ValueError):
                result["error"] = result["error"] or "serial_privacy"
            finally:
                session.close()
            if not result.get("authenticated"):
                result["error"] = result["error"] or "serial_authentication_incomplete"
        for number, handler in handlers.items():
            signal.signal(number, handler)
        result["log_sha256"] = hashlib.sha256(log_path.read_bytes()).hexdigest()
        result["marker"] = MARKERS[phase] in log_path.read_text(errors="replace")
        write_json(result_path, result)
    span_status = "interrupted" if interrupted else ("failed" if result["error"] else "incomplete")
    if unlock_span:
        timing.end(unlock_span, span_status)
    if boot_span:
        timing.end(boot_span, span_status)
    if active_span:
        timing.end(active_span, "ok" if result["cut_sent"] and result["reaped"] else span_status)
    if stop_span:
        timing.end(stop_span, "ok" if result["reaped"] else "failed")
    return result


def phase_ok(result, test, phase):
    if not isinstance(result, dict) or result.get("schema") != SCHEMA:
        return False
    if result.get("phase") != phase or result.get("test") != test:
        return False
    if result.get("reaped") is not True or result.get("error") is not None or result.get("fallback") != []:
        return False
    if phase == "run" and test in CUT_MARKERS:
        return (result.get("mode") == "cut" and result.get("cut_intent") is True
                and result.get("cut_sent") is True and result.get("returncode") == -signal.SIGKILL)
    return (result.get("mode") == "normal" and result.get("qmp_quit") is True
            and result.get("returncode") == 0 and result.get("marker") is True)


def boot_serial_lines(lines, enabled):
    pending = ""
    origin = 0
    for number, text in enumerate(lines, 1):
        marker = text.startswith(("msd.fscmp: expected_errors_begin kind=",
                                  "msd.fscmp: expected_errors_end kind=")) or (
                                      enabled() and text.startswith("msd.fscmp:"))
        if not enabled() or text.startswith("msd.fscmp:"):
            if pending:
                yield origin, pending
                pending = ""
            if not marker:
                yield number, text
                continue
        stamps = list(re.finditer(r"\[\s*[0-9]+\.[0-9]+\] ", text))
        if stamps:
            prefix = text[:stamps[0].start()]
            if prefix:
                if marker:
                    yield number, prefix
                else:
                    if not pending:
                        origin = number
                    pending += prefix
            for index, stamp in enumerate(stamps):
                end = stamps[index + 1].start() if index + 1 < len(stamps) else len(text)
                yield number, text[stamp.start():end]
        elif pending:
            yield origin, pending + text
            pending = ""
        else:
            yield number, text
    if pending:
        yield origin, pending


def t6_repaired_summaries(serial_lines):
    accepted = set()
    btrfs = False
    pending = None
    for number, text in serial_lines:
        if text.startswith("msd.fscmp: mounted "):
            btrfs = bool(re.fullmatch(
                r"msd\.fscmp: mounted config=\S+ base_config=B2 variant_id=\S+ test=T6", text))
            pending = None
        if text.startswith("msd.fscmp: expected_errors_begin "):
            pending = [] if (btrfs and pending is None and
                             text == "msd.fscmp: expected_errors_begin kind=T6_corruption") else None
        elif text.startswith("msd.fscmp: expected_errors_end "):
            if pending is not None and text == "msd.fscmp: expected_errors_end kind=T6_corruption":
                results = [(n, re.fullmatch(
                    r"msd\.fscmp: T6_SCRUB_RESULT corrected=([1-9][0-9]*) uncorrectable=0", line))
                    for n, line in pending if line.startswith("msd.fscmp: T6_SCRUB_RESULT")]
                metrics = [(n, re.fullmatch(
                    r"msd\.fscmp: T6_SCRUB_METRICS corrected=([1-9][0-9]*) uncorrectable=0 repaired=yes", line))
                    for n, line in pending if line.startswith("msd.fscmp: T6_SCRUB_METRICS")]
                if (len(results) == len(metrics) == 1 and results[0][1] and metrics[0][1]
                        and results[0][1][1] == metrics[0][1][1]
                        and results[0][0] < metrics[0][0]):
                    accepted.update((n, line) for n, line in pending if n < results[0][0] and re.fullmatch(
                        r"msd\.fscmp: T6_SCRUB Error summary:[ \t]+csum=[0-9]+", line))
            pending = None
        elif pending is not None:
            pending.append((number, text))
    return accepted


def aggregate_errors(logs, test):
    records = []
    boot_rules = load_json(Path(__file__).with_name("boot-diagnostics.json"))
    wifi = next(entry for entry in boot_rules["entries"] if entry["id"] == "wifi-sdio")
    wifi_seen = set()
    for phase, path in logs:
        context = None
        lines = Path(path).read_text(errors="replace").splitlines()
        t6_lines = (list(boot_serial_lines(lines, lambda: True))
                    if test == "T6" and phase == "run" and Path(path).name == "qemu-run.log"
                    else None)
        repaired_summaries = t6_repaired_summaries(t6_lines) if t6_lines is not None else set()
        qemu = machine = kernel = model = closed = False
        grow_pending = False
        product_data = any(line.startswith(("msd-data-partition-grow:",
                                           "msd-data: /data btrfs ")) for line in lines)
        grow_complete = not product_data and any(marker in lines for marker in GROW_COMPLETE_MARKERS)
        smoke = any(re.fullmatch(r"msd\.fscmp: SMOKE_PROFILE sha256=[a-f0-9]{64}", text)
                    for _, text in boot_serial_lines(lines, lambda: True))
        def known_environment():
            return (smoke and phase in ("run", "verify") and Path(path).name == f"qemu-{phase}.log"
                    and qemu and machine and kernel and model)

        serial_lines = t6_lines if t6_lines is not None else boot_serial_lines(lines, known_environment)
        for line_number, text in serial_lines:
            normalized = re.sub(r"^\[\s*[0-9]+\.[0-9]+\] ", "", text)
            qemu |= text == "run-qemu: version=" + boot_rules["qemu"]
            machine |= text == boot_rules["machine"]
            kernel |= normalized.startswith("Linux version " + boot_rules["kernel"] + " ")
            model |= normalized == "Machine model: Raspberry Pi 3 Model B"
            closed |= text.startswith("msd.fscmp:")
            boot = known_environment() and not closed
            benign = None
            if (known_environment() and phase in wifi["phases"]
                    and re.fullmatch(wifi["pattern"], normalized)):
                if phase not in wifi_seen:
                    benign = wifi
                wifi_seen.add(phase)
            if boot:
                for entry in boot_rules["entries"]:
                    if (entry["id"] != "wifi-sdio" and phase in entry["phases"]
                            and re.fullmatch(entry["pattern"], normalized)
                            and (entry["id"] != "grow-reread-busy" or (grow_pending and grow_complete))):
                        benign = entry
                        break
            if re.fullmatch(r"msd-data-grow: extending partition [47] to the end of /dev/mmcblk0", text):
                grow_pending = True
            elif not re.match(r"^\[\s*[0-9]+\.[0-9]+\] ", text):
                grow_pending = False
            if re.search(r"msd\.fscmp: environment_dm_target=[\w-]+\s+v[0-9.]+\s*$", text):
                continue
            begin = re.search(r"msd\.fscmp: expected_errors_begin kind=(\S+)", text)
            end = re.search(r"msd\.fscmp: expected_errors_end kind=(\S+)", text)
            if begin or end:
                kind = (begin or end)[1]
                allowed = phase == "run" and ((test.startswith("T1") and kind == "T1_replay")
                                              or (test == "T6" and kind == "T6_corruption"))
                valid = allowed and ((begin and context is None) or (end and context == kind))
                if not valid:
                    records.append(dict(file=Path(path).name, line=line_number, phase=phase,
                                        category="context", expected=False, text=text))
                context = kind if begin and valid else None
                continue
            category = None
            if re.search(r"msd\.fscmp: error=|tool_version_error", text):
                category = "guest"
            elif re.search(r"Kernel panic|\bOops:|\bBUG:|\b(?:EIO|ENOSPC)\b|No space left|I/O error.*dev (?:mmcblk|sd[a-z]|nvme)", text):
                category = "kernel-fatal"
            elif re.search(r"^(?:\S*/)?qemu(?:-system-[\w-]+)?: (?!warning:)", text, re.I):
                category = "qemu"
            elif re.search(r"\b(error|failed|failure|fatal)\b|not found|No such file|Permission denied|No space left|Refusing |Could not |Timed out |did not finish|T1_(?:MANIFEST_FAIL|MOUNT_ERR|FSCK_ERR)|T6_READCHECK exit=[234]", text, re.I):
                category = "diagnostic"
            if category:
                t7_btrfs_ok = (test == "T7" and phase == "run" and re.fullmatch(
                    r"msd\.fscmp: T7_STEP command=btrfs found [0-9]+ bytes used, no error found", text))
                serial_wait = (category == "qemu" and phase in ("run", "verify")
                               and Path(path).name == f"qemu-{phase}.log"
                               and SERIAL_WAIT_NOTICE.fullmatch(text))
                expected = bool(serial_wait or (category == "diagnostic" and (benign or t7_btrfs_ok or (context and (
                    re.search(r"T1_(?:MANIFEST_FAIL|MOUNT_ERR|FSCK_ERR)", text)
                    or re.search(r"EXT4-fs error|F2FS-fs.*error|BTRFS (?:error|warning)|checksum error|csum failed|device-mapper: integrity:", text, re.I)
                    or re.search(r"I/O error.*dev (?:dm-\d+|loop\d+)", text)
                    or re.search(r"T6_READCHECK exit=[23](?:\s|$)", text)
                    or (line_number, text) in repaired_summaries)))))
                records.append(dict(file=Path(path).name, line=line_number, phase=phase,
                                    category=category, expected=expected, text=text,
                                    **({"known_boot": benign["id"], "reason": benign["reason"],
                                        "source": benign["source"]} if expected and benign else {})))
        if context is not None:
            records.append(dict(file=Path(path).name, line=0, phase=phase, category="context",
                                expected=False, text="expected error context not closed"))
    return records


@timing.measured("judge")
def evaluate(directory, test, driver_status, run_id=None):
    directory = Path(directory)
    logs = [("host", path) for path in [directory / "host.log", directory / "launcher.log"] if path.exists()]
    logs += [(phase, directory / f"qemu-{phase}.log") for phase in ("run", "verify")
             if (directory / f"qemu-{phase}.log").exists()]
    logs += [("host", path) for path in sorted(directory.glob("supervisor-*.log"))]
    errors = aggregate_errors(logs, test)
    if (directory / "log-limit.json").exists():
        errors.append(dict(file="log-limit.json", line=0, phase="host", category="capacity",
                           expected=False, text="log size cap exceeded; raw logs preserved"))
    phases = {}
    valid = driver_status == 0
    if not valid:
        errors.append(dict(file="host.log", line=0, phase="host", category="process",
                           expected=False, text=f"driver exit status={driver_status}"))
    for phase in (["run", "verify"] if test in CUT_MARKERS else ["run"]):
        try:
            result = load_json(directory / f"phase-{phase}.json")
            log = directory / f"qemu-{phase}.log"
            accepted = phase_ok(result, test, phase)
            accepted = hashlib.sha256(log.read_bytes()).hexdigest() == result["log_sha256"] and accepted
            marker = CUT_MARKERS[test] if test in CUT_MARKERS and phase == "run" else MARKERS[phase]
            accepted = marker in log.read_text(errors="replace") and accepted
            if test in CUT_MARKERS and phase == "run":
                intent = load_json(directory / "cut-intent.json")
                accepted = (intent.get("test") == test and intent.get("phase") == "run"
                            and intent.get("marker") == CUT_MARKERS[test]) and accepted
            valid = accepted and valid
            if not accepted or result.get("mode") == "cut":
                errors.append(dict(file=f"phase-{phase}.json", line=0, phase=phase,
                                   category="process", expected=accepted,
                                   text=f"phase status: {json.dumps(result, sort_keys=True)}"))
            phases[phase] = result
        except (OSError, ValueError, KeyError, TypeError):
            valid = False
            phases[phase] = None
            errors.append(dict(file=f"phase-{phase}.json", line=0, phase=phase,
                               category="process", expected=False, text="missing or invalid phase evidence"))
    valid = valid and not any(not error["expected"] for error in errors)
    row = None
    fieldnames = []
    try:
        with (directory / "summary.pending.csv").open(newline="") as stream:
            reader = csv.DictReader(stream)
            fieldnames = reader.fieldnames
            rows = list(reader)
        if len(rows) != 1 or rows[0].get("run_id") != (run_id or directory.name) or rows[0].get("test") != test:
            raise ValueError("invalid pending summary")
        row = rows[0]
        valid = valid and row.get("status") == "ok"
    except (OSError, ValueError, TypeError, csv.Error):
        valid = False
    status = "ok" if valid else "fail:final_judge"
    summary_hash = None
    content = None
    if row is not None:
        row["status"] = status
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
        content = buffer.getvalue().encode()
        summary_hash = hashlib.sha256(content).hexdigest()
    result = dict(schema=SCHEMA, run_id=run_id or directory.name, test=test, status=status,
                  driver_status=driver_status, phases=phases, summary_sha256=summary_hash,
                  fatal_errors=sum(not error["expected"] for error in errors))
    return result, content, errors


def finalize(directory, test, driver_status, rescan=False):
    directory = Path(directory)
    capture = directory / "capture.json"
    mode_path = directory / ".judgement"
    mode = mode_path.read_text().strip() if mode_path.exists() else (
        load_json(capture).get("judgement", "inline") if capture.exists() else "inline")
    if mode not in ("inline", "deferred"):
        raise ValueError("unknown judgement mode")
    if mode == "deferred":
        write_json(directory / "capture-completion.json", dict(
            schema="fs-compare-capture/1", driver_status=driver_status, status="unjudged"))
        return dict(status="unjudged")
    if (directory / "result.json").exists() and not rescan:
        raise FileExistsError("final result already exists")
    if rescan and (directory / "result.json").exists() and not (directory / "result-before-archive.json").exists():
        atomic_write(directory / "result-before-archive.json", (directory / "result.json").read_bytes())
    result, content, errors = evaluate(directory, test, driver_status)
    atomic_write(directory / "errors.jsonl", "".join(json.dumps(error) + "\n" for error in errors).encode())
    atomic_write(directory / "errors.txt", "".join(
        f'{error["file"]}:{error["line"]} [{error["phase"]}/{error["category"]}/'
        f'{"expected" if error["expected"] else "fatal"}] {error["text"]}\n' for error in errors).encode())
    if content is not None:
        atomic_write(directory / "summary.csv", content)
    write_json(directory / "result.json", result)
    return result


def published(summary):
    try:
        storage = Path(summary).parent / ".storage.json"
        if storage.exists():
            state = load_json(storage)
            if state.get("complete") is not True or state.get("cleaned") is not True:
                return None
        result = load_json(Path(summary).parent / "result.json")
        with Path(summary).open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        if (len(rows) == 1 and result.get("schema") == SCHEMA
                and result.get("run_id") == rows[0].get("run_id") == Path(summary).parent.name
                and result.get("test") == rows[0].get("test")
                and result.get("status") == rows[0].get("status")
                and result.get("summary_sha256") == hashlib.sha256(Path(summary).read_bytes()).hexdigest()):
            return result
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def matrix_ok(summary, child_status):
    result = published(summary)
    if child_status != 0 or result is None or result.get("status") != "ok":
        return False
    child = Path(summary).parent / "matrix-child.json"
    try:
        if load_json(child).get("status") != 0:
            return False
    except (OSError, ValueError, AttributeError):
        return False
    test = result["test"]
    phases = result.get("phases")
    return (result.get("driver_status") == 0 and result.get("fatal_errors") == 0
            and isinstance(phases, dict) and all(phase_ok(phases.get(phase), test, phase)
                for phase in (["run", "verify"] if test in CUT_MARKERS else ["run"])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    run = commands.add_parser("run")
    run.add_argument("directory", type=Path)
    run.add_argument("phase", choices=MARKERS)
    run.add_argument("test")
    run.add_argument("--grace", type=float, default=5)
    run.add_argument("--timeout", type=float, default=86400)
    run.add_argument("--credentials", type=Path)
    run.add_argument("--seed-contract", type=Path)
    run.add_argument("command", nargs=argparse.REMAINDER)
    request = commands.add_parser("request")
    request.add_argument("directory", type=Path)
    request.add_argument("phase", choices=MARKERS)
    request.add_argument("mode", choices=("normal", "cut", "abort"))
    final = commands.add_parser("finalize")
    final.add_argument("directory", type=Path)
    final.add_argument("test")
    final.add_argument("status", type=int)
    matrix = commands.add_parser("matrix")
    matrix.add_argument("summary", type=Path)
    matrix.add_argument("status", type=int)
    publish = commands.add_parser("published")
    publish.add_argument("summary", type=Path)
    child = commands.add_parser("record-child")
    child.add_argument("directory", type=Path)
    child.add_argument("status", type=int)
    args = parser.parse_args()
    if args.operation == "run":
        if not args.command or args.grace <= 0 or args.timeout <= 0:
            parser.error("launcher command and positive timeouts required")
        result = supervise(args.directory, args.phase, args.test, args.command, args.timeout, args.grace,
                           args.credentials, args.seed_contract)
        return int(not phase_ok(result, args.test, args.phase))
    if args.operation == "request":
        write_json(args.directory / f"request-{args.phase}.json", {"mode": args.mode})
        return 0
    if args.operation == "finalize":
        return int(finalize(args.directory, args.test, args.status)["status"] not in ("ok", "unjudged"))
    if args.operation == "published":
        result = published(args.summary)
        return int(result is None or (result.get("status") == "ok" and not matrix_ok(args.summary, 0)))
    if args.operation == "record-child":
        write_json(args.directory / "matrix-child.json", {"status": args.status})
        return 0
    return int(not matrix_ok(args.summary, args.status))


if __name__ == "__main__":
    raise SystemExit(main())
