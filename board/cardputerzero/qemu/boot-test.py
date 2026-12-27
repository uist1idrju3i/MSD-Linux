#!/usr/bin/env python3
"""Require readiness, acknowledged QMP quit, clean exit and a valid boot log."""

import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time


HERE = Path(__file__).resolve().parent


def helpers():
    path = HERE.parent / "tools/bench/fs-compare-v2/supervisor.py"
    spec = importlib.util.spec_from_file_location("qemu_supervision", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def serial_helpers():
    spec = importlib.util.spec_from_file_location("serial_session", HERE / "serial-session.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def remaining_timeout(timeout, deadline=None):
    if deadline is None:
        return timeout
    remaining = min(timeout, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError("whole-run QEMU deadline reached")
    return remaining


def login(session, mode, timeout, prompt_seen=False):
    if mode == "legacy-root":
        serial_helpers().legacy_root_login(session.send, lambda marker: session.receive(marker, timeout))
    else:
        session.login(mode, timeout, prompt_seen=prompt_seen)


def inspect_data(session, timeout, deadline=None):
    session.send(b"stty -echo")
    session.receive(b"# ", remaining_timeout(timeout, deadline))
    session.send(b"printf '\\nMSD_DATA_INSPECT_BEGIN\\n'; "
                 b"/usr/sbin/msd-data-boot health && "
                 b"btrfs inspect-internal dump-super /dev/mapper/msd-data && "
                 b"btrfs filesystem usage -b /data && cat /proc/mounts && "
                 b"printf '\\nMSD_DATA_INSPECT_OK\\n'")
    session.receive(b"MSD_DATA_INSPECT_OK\r\n", remaining_timeout(timeout, deadline))
    text = session.text.decode(errors="replace")
    text = text[text.rindex("MSD_DATA_INSPECT_BEGIN"):]
    for pattern in (r"csum_type\s+1 \(xxhash64\)", r"Data,DUP:", r"Metadata,DUP:",
                    r"/dev/\S+ /data btrfs [^\r\n]*"):
        if not re.search(pattern, text):
            raise ValueError("Btrfs inspection failed")
    mount = re.search(r"/dev/\S+ /data btrfs (\S+)", text)[1].split(",")
    if not {"noatime", "nodev", "nosuid", "compress=zstd:3"} <= set(mount):
        raise ValueError("Btrfs mount options failed")


def inspect_powerfail_data(session, timeout):
    start = len(session.text)
    send = session._send if getattr(session, "login_mode", None) == "user" else session.send
    send(b"printf '\\nMSD_POWERFAIL_DATA_BEGIN\\n'; "
                 b"(i=0; while [ \"$i\" -lt 15 ]; do "
                 b"if awk '$2==\"/data\" && $3==\"btrfs\" && "
                 b"$4 ~ /(^|,)ro(,|$)/ {found=1} END {exit !found}' /proc/mounts; then "
                 b"! touch /data/.msd-powerfail-ro-check >/dev/null 2>&1; exit $?; fi; "
                 b"i=$((i+1)); sleep 1; done; exit 1); rc=$?; "
                 b"printf '\\nMSD_POWERFAIL_DATA_STATUS=%s\\n' \"$rc\"; "
                 b"cat /proc/mounts; printf '\\nMSD_POWERFAIL_DATA_END\\n'")
    session.receive(b"MSD_POWERFAIL_DATA_END\r\n", timeout)
    text = session.text[start:]
    mounts = re.findall(rb"^\S+ /data (\S+) (\S+) [^\r\n]*", text, re.M)
    if (not re.search(rb"^MSD_POWERFAIL_DATA_STATUS=0\r?$", text, re.M) or
            len(mounts) != 1 or mounts[0][0] != b"btrfs" or
            b"ro" not in mounts[0][1].split(b",") or b"rw" in mounts[0][1].split(b",")):
        raise ValueError("power-fail did not make data read-only")


def wait_guest_poweroff(session, process, timeout):
    start = len(session.text)
    session.admin("guest-poweroff", timeout)
    deadline = time.monotonic() + min(90, timeout)
    while process.poll() is None:
        remaining_timeout(timeout, deadline)
        session.pump()
    session.drain()
    if b"reboot: Power down" not in session.text[start:]:
        raise ValueError("guest did not report kernel power down")


def supervise(log_path, socket_path, command, timeout, grace, environment,
              credentials=None, fresh=True, gpio=False, inspector=None, on_interrupt=None, deadline=None,
              login_mode=None, before_authenticate=None, admin_commands=None,
              password_change=False, recovery_unlock=False, rejected_password=None, preserve_evidence=False,
              guest_poweroff=False):
    login_mode = login_mode or environment.get("QEMU_LOGIN_MODE", "user")
    if login_mode not in ("legacy-root", "root-dev", "user"):
        raise ValueError("invalid login mode")
    if login_mode == "user" and inspector is not None and admin_commands is None:
        raise ValueError("user mode does not expose an arbitrary inspector")
    if (password_change or recovery_unlock or rejected_password is not None) and login_mode != "user":
        raise ValueError("password scenarios require product user mode")
    if guest_poweroff and (login_mode != "user" or not admin_commands or "guest-poweroff" not in admin_commands):
        raise ValueError("guest poweroff requires a product administration command")
    record_path = log_path.with_suffix(".process.json")
    for path in (log_path, record_path):
        if preserve_evidence and (path.exists() or path.is_symlink()):
            raise FileExistsError(f"QEMU evidence already exists: {path}")
    shared = helpers()
    serial = serial_helpers()
    credentials = credentials or serial.Credentials()
    result = dict(qmp_quit=False, returncode=None, reaped=False, fallback=[], error=None, interrupted=None)
    process = None
    launch_temp = None
    session = None
    spawning = cleaning = False
    status = 1
    phase = "measurement"
    started = time.monotonic()

    def interrupt(number, _frame):
        result["interrupted"] = number
        if on_interrupt is not None:
            on_interrupt(number)
        if not spawning and not cleaning:
            raise ValueError("harness interrupted")

    signals = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
    handlers = {number: signal.signal(number, interrupt) for number in signals}
    try:
        remaining_timeout(timeout, deadline)
        serial_path = socket_path.with_name("serial.sock")
        for path in (serial_path, socket_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        spawning = True
        try:
            launch_temp = tempfile.TemporaryDirectory(prefix="qemu-launch-")
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       env=dict(environment, QEMU_QMP_SOCKET=str(socket_path),
                                                QEMU_SERIAL_SOCKET=str(serial_path),
                                                TMPDIR=launch_temp.name),
                                       start_new_session=True)
        finally:
            spawning = False
        if result["interrupted"] is not None:
            raise ValueError("harness interrupted")
        session = serial.Session(process, serial_path, credentials, fresh,
                                 **({"account_setup": True, **({"admin_commands": admin_commands}
                                    if admin_commands is not None else {})} if login_mode == "user" else {}))
        session.before_authenticate = before_authenticate
        session.recovery_unlock = recovery_unlock
        result["pid"] = process.pid
        try:
            session.receive(b"login:", remaining_timeout(timeout, deadline))
        except TimeoutError:
            status = 124
            raise
        if b"MSD/Linux ready" not in session.text:
            raise ValueError("login before readiness")
        if session.auth != (5 if recovery_unlock else 3 if fresh else 1):
            raise ValueError("readiness without authentication")
        if recovery_unlock and session.account_step != 2:
            raise ValueError("recovery did not force both password setup prompts")
        if rejected_password is not None:
            session.login(login_mode, remaining_timeout(timeout, deadline), prompt_seen=True,
                          rejected_password=rejected_password)
            result["old_password_rejected"] = True
        else:
            login(session, login_mode, remaining_timeout(timeout, deadline), prompt_seen=True)
        if login_mode == "user":
            session.verify_busybox_auth(remaining_timeout(timeout, deadline))
            session.require_sudo_password(remaining_timeout(timeout, deadline))
            for operation in ("root-locked", "policy-readonly", "no-nopasswd", "root-shell"):
                session.admin(operation, remaining_timeout(timeout, deadline))
            session.admin("data-health", remaining_timeout(timeout, deadline))
            result["account_setup_steps"] = session.account_step
            result["recovery_unlock"] = recovery_unlock
            result["authentication_steps"] = session.auth
            if password_change:
                session.change_password(remaining_timeout(timeout, deadline))
                result["password_changed"] = True
        elif not fresh or inspector is not None:
            if deadline is None:
                inspect_data(session, timeout)
            else:
                inspect_data(session, remaining_timeout(timeout, deadline), deadline)
        if inspector is not None:
            remaining_timeout(timeout, deadline)
            inspector(session, socket_path)
            remaining_timeout(timeout, deadline)
        if gpio:
            cursor = session.cursor
            subprocess.run([sys.executable, str(HERE / "qmp-set-gpio.py"),
                            str(socket_path),
                            environment.get("QEMU_GPIO_PATH", "/machine/soc/peripherals/gpio"),
                            "pin6", "false"], check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=grace + 2)
            session.receive(b"msd-powerfail: power-fail event received", 15)
            session.cursor = cursor
            session.receive(b"SysRq U: emergency remount filesystems readonly", 15)
            inspect_powerfail_data(session, 30)
            if login_mode == "user":
                session.admin("powerfail-write", 30)
        phase = "shutdown"
        if guest_poweroff:
            wait_guest_poweroff(session, process, remaining_timeout(timeout, deadline))
            result["guest_poweroff"] = True
        else:
            if process.poll() is not None:
                raise ValueError("QEMU exited before quit")
            shared.qmp_quit(socket_path, grace)
            result["qmp_quit"] = True
            if shared.reap(process, grace) is None:
                raise TimeoutError("QEMU did not exit after QMP quit")
        if process.returncode != 0:
            raise ValueError("QEMU exited with nonzero status")
        phase = "measurement"
        remaining_timeout(timeout, deadline)
        status = 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = type(error).__name__
        result["failure_phase"] = phase
    finally:
        cleaning = True
        try:
            if process is not None:
                for number in (signal.SIGTERM, signal.SIGKILL):
                    if process.poll() is None:
                        result["fallback"].append(signal.Signals(number).name)
                        shared.signal_group(process, number)
                        shared.reap(process, grace)
                result["returncode"] = process.poll()
                result["reaped"] = result["returncode"] is not None
            if session is not None:
                if result["error"] == "PrivacyError":
                    session.capture.failed = True
                try:
                    session.drain()
                    if preserve_evidence:
                        session.save(log_path, exclusive=True)
                    else:
                        session.save(log_path)
                except (OSError, ValueError) as error:
                    result["error"] = type(error).__name__
                    try:
                        with log_path.open("xb" if preserve_evidence else "wb") as stream:
                            stream.write(session.capture.render())
                    except FileExistsError:
                        pass
                finally:
                    session.close()
            elif not log_path.exists():
                with log_path.open("x") as stream:
                    stream.write("harness: QEMU did not start\n")
        finally:
            if launch_temp is not None:
                launch_temp.cleanup()
            for number, handler in handlers.items():
                signal.signal(number, handler)
    with record_path.open("x" if preserve_evidence else "w") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print("QEMU process result: " + json.dumps(result), flush=True)
    if (result["interrupted"] is not None or result["fallback"] or not result["reaped"]
            or not (result.get("guest_poweroff") if guest_poweroff else result["qmp_quit"])
            or result["returncode"] != 0 or result["error"] is not None):
        status = 124 if status == 124 else 1
    return status, int(time.monotonic() - started)


def check_boot_log(log_path, root_device, modules):
    if subprocess.run([str(HERE / "check-serial-log.sh"), str(log_path)]).returncode:
        print("QEMU serial log contains boot error patterns.", file=sys.stderr)
        return False
    text = log_path.read_text(errors="replace")
    mount_lines = [line for line in text.splitlines() if "msd-data: /data " in line]
    if not mount_lines:
        print("QEMU serial log is missing the /data mount options.", file=sys.stderr)
        return False
    for option in ("btrfs", "noatime", "nodev", "nosuid", "compress=zstd:3"):
        if option not in mount_lines[-1]:
            print(f"QEMU /data mount options are missing {option}: {mount_lines[-1]}",
                  file=sys.stderr)
            return False
    for module in filter(None, modules.split(",")):
        marker = f"msd-module-check: {module} loaded via modprobe and listed by lsmod"
        if marker not in text:
            print(f"QEMU serial log is missing the {module} module-load check.", file=sys.stderr)
            return False
    print(f"QEMU boot marker and login prompt found for root {root_device}.")
    return True


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    environment = dict(os.environ)
    for key in ("QEMU_DRIVE_FILE", "QEMU_DRIVE_FORMAT"):
        environment.pop(key, None)
    arguments = sys.argv[1:]
    if environment.get("QEMU_LOGIN_MODE", "user") not in ("user", "root-dev"):
        print("Invalid product login mode.", file=sys.stderr)
        return 2
    scenario = None
    for option in ("--password-change", "--recovery-reset"):
        if option in arguments:
            arguments.remove(option)
            if scenario is not None or environment.get("QEMU_LOGIN_MODE", "user") != "user":
                print("Select one password scenario in product user mode.", file=sys.stderr)
                return 2
            scenario = option
    gpio = "--gpio-smoke" in arguments
    if gpio:
        arguments.remove("--gpio-smoke")
    password_cut = "--password-cut" in arguments
    if password_cut:
        arguments.remove("--password-cut")
        if scenario is not None or environment.get("QEMU_LOGIN_MODE", "user") != "user":
            print("Password interruption requires product user mode.", file=sys.stderr)
            return 2
    root_device = environment.get("ROOT_DEVICE") or "/dev/mmcblk0p5"
    modules = environment.get("QEMU_MODULE_TEST", "usbnet,bcm2835-unicam,imx219")
    if modules:
        environment["QEMU_EXTRA_APPEND"] = (
            environment.get("QEMU_EXTRA_APPEND", "") + f" msd.module-test={modules}").strip()
    try:
        timeout = float(environment.get("QEMU_BOOT_TIMEOUT") or "600")
        grace = float(environment.get("QEMU_STOP_TIMEOUT") or "5")
        if not 0 < timeout < float("inf") or not 0 < grace <= 10:
            raise ValueError("timeouts must be positive; QEMU_STOP_TIMEOUT must be at most 10")
    except ValueError as error:
        print(f"QEMU boot test: {error}", file=sys.stderr)
        return 2
    phases = ((False, "-password-retry", "password retry"), (False, "", "ready restart")) if password_cut else (
        (True, "-fresh", "fresh"), (False, "", "ready restart"))
    if scenario == "--recovery-reset":
        phases = ((True, "-fresh", "fresh"), (False, "-recovery", "recovery reset"),
                  (False, "", "reset restart"))
    evidence_scenario = scenario or ("--password-cut" if password_cut else None)
    prefix = f"serial-{Path(root_device).name}" + (evidence_scenario[1:] if evidence_scenario else "")
    with tempfile.TemporaryDirectory(prefix="qemu-boot-") as temporary:
        directory = Path(environment.get("QEMU_LOG_DIR") or temporary)
        directory.mkdir(parents=True, exist_ok=True)
        expected = [directory / f"{prefix}{suffix}.log" for _, suffix, _ in phases]
        if password_cut:
            expected.append(directory / f"{prefix}-cut.log")
        for log in expected:
            for path in (log, log.with_suffix(".process.json")):
                if evidence_scenario and (path.exists() or path.is_symlink()):
                    print(f"Refusing to overwrite QEMU evidence: {path}", file=sys.stderr)
                    return 2
        images = Path(environment.get("OUTPUT_DIR") or HERE.parents[2] / "output") / "images"
        source = Path(arguments[0]) if arguments else images / "sdcard.img"
        disk = Path(temporary) / "disk.img"
        shutil.copyfile(source, disk)
        size = disk.stat().st_size
        with disk.open("r+b") as stream:
            stream.truncate(1 << max(0, size - 1).bit_length())
        environment["QEMU_COPY_IMAGE"] = "0"
        credentials = serial_helpers().Credentials()
        previous_password = credentials.password
        if password_cut:
            injected = False
            def cut_during_password(session):
                nonlocal injected
                if not injected and b"Saving password: starting." in session.text:
                    injected = True
                    os.killpg(session.process.pid, signal.SIGKILL)
                    raise ValueError("injected first-password power cut")
            cut_log = directory / f"{prefix}-cut.log"
            status, _ = supervise(cut_log, Path(temporary) / "qmp.sock",
                                  [str(HERE / "run-qemu.sh"), str(disk)], timeout, grace,
                                  environment, credentials, True, before_authenticate=cut_during_password,
                                  preserve_evidence=True)
            record = json.loads(cut_log.with_suffix(".process.json").read_text())
            if not injected or not status or record["returncode"] != -signal.SIGKILL or not record["reaped"]:
                print("First-password interruption was not injected and reaped.", file=sys.stderr)
                return 1
            print("QEMU first-password SIGKILL injected and reaped.")
        for fresh, suffix, label in phases:
            recovery = suffix == "-recovery"
            if recovery:
                credentials.password = credentials.replacement_password()
                credentials.replace_pin()
            log_path = directory / f"{prefix}{suffix}.log"
            status, elapsed = supervise(log_path, Path(temporary) / "qmp.sock",
                                        [str(HERE / "run-qemu.sh"), str(disk)],
                                        timeout, grace, environment, credentials, fresh,
                                        gpio and not fresh,
                                        password_change=scenario == "--password-change" and fresh,
                                        preserve_evidence=bool(evidence_scenario),
                                        recovery_unlock=recovery,
                                        rejected_password=previous_password if scenario and not fresh
                                        and not recovery else None)
            if status:
                print(log_path.read_text(errors="replace"), end="")
                return status
            if scenario and not fresh and not recovery:
                record = json.loads(log_path.with_suffix(".process.json").read_text())
                if record.get("account_setup_steps") != 0 or not record.get("old_password_rejected"):
                    print("Password restart did not reject old credentials without setup.", file=sys.stderr)
                    return 1
                print("QEMU old password rejected; new password login and sudo probes passed.")
            if password_cut and suffix:
                record = json.loads(log_path.with_suffix(".process.json").read_text())
                if record.get("account_setup_steps") != 2:
                    print("Password retry did not repeat both setup prompts.", file=sys.stderr)
                    return 1
            print(f"QEMU {label} reached ready after {elapsed} seconds.")
            if not check_boot_log(log_path, root_device, modules):
                return 1
        if gpio:
            print("PASS: authenticated GPIO6 event and emergency remount")
        return 0


if __name__ == "__main__":
    sys.exit(main())
