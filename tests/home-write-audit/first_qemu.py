#!/usr/bin/env python3
"""Fresh setup attribution with RAM diagnostics; no product changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from qemu import ROOT, HERE, module, login_user, split_sudo_prompt

OBSERVER = "/usr/libexec/msd/t59-first-observer"


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError("source drift: " + before)
    return text.replace(before, after)


def auth_source(text, skip_sync=False):
    if skip_sync:
        text = replace_once(text, "synced = syncfs(data);", "synced = 0;")
    text = replace_once(text, "#include <unistd.h>", """#include <unistd.h>
#include <time.h>

static void t59_event(const char *event, int result)
{
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME, &now))
        _exit(1);
    fprintf(stderr, "\\nT59F_AUTH event=%s uptime=%lld.%03ld result=%d pid=%ld\\n",
        event, (long long)now.tv_sec, now.tv_nsec / 1000000, result, (long)getpid());
}
""")
    for before, after in (
        ('\tif ((r = ui->progress(ui->ctx, boot ? "Saving password"',
         '\tt59_event("saving-start", 0);\n\tif ((r = ui->progress(ui->ctx, boot ? "Saving password"'),
        ("\tr = password(&ui,", '\tt59_event("password-start", 0);\n\tr = password(&ui,'),
        ("\tif (!r)\n\t\tr = home(data);", '\tt59_event("password-derived", r);\n\tif (!r)\n\t\tr = home(data);\n\tt59_event("home-done", r);'),
        ("\t\tr = msd_auth_store(data, hash);", '\t\tr = msd_auth_store(data, hash);\n\tt59_event("store-done", r);'),
        ("\tif (terminal.ticking) {", '\tt59_event("before-progress-end", r);\n\tif (terminal.ticking) {'),
        ("\tint notified = ui.message", '\tt59_event("progress-ended", r);\n\tint notified = ui.message'),
    ):
        text = replace_once(text, before, after)
    return text


def instrument(root, pause, pre_pause=0, tty_observer=False):
    shutil.copyfile(HERE / "first-observer.sh", root / OBSERVER.lstrip("/"))
    if tty_observer:
        path = root / OBSERVER.lstrip("/")
        text = replace_once(path.read_text(),
            '        printf \'%s\\n\' "$line" > /dev/ttyAMA1\n', "")
        text = replace_once(text, '    printf \'%s\\n\' "$line" >> /run/t59-first/samples',
            '    printf \'%s\\n\' "$line" >> /run/t59-first/samples\n'
            '    printf \'%s\\n\' "$line" > /dev/ttyAMA1')
        path.write_text(text)
    (root / OBSERVER.lstrip("/")).chmod(0o755)
    for name, command in (
        ("S01t59-first", f"{OBSERVER} run </dev/null >/run/t59-first-worker.log 2>&1 &"),
        ("S02zz-t59-first", f"{OBSERVER} point data-flow-ended"),
        ("S03zz-t59-first", f"{OBSERVER} point before-auth\nsleep {pre_pause}\n{OBSERVER} point auth-pre-pause-ended"),
        ("S04zz-t59-first", f"{OBSERVER} point auth-flow-ended\nsleep {pause}\n{OBSERVER} point auth-pause-ended"),
        ("S99zz-t59-first", f"{OBSERVER} point init-ended"),
    ):
        path = root / "etc/init.d" / name
        path.write_text("#!/bin/sh\nset -eu\n" + command + "\n")
        path.chmod(0o755)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--auth-pause", type=int, default=0)
    parser.add_argument("--pre-auth-pause", type=int, default=0)
    parser.add_argument("--login-delay", type=int, default=0)
    parser.add_argument("--skip-auth-sync", action="store_true")
    parser.add_argument("--tty-observer", action="store_true")
    parser.add_argument("--inject-write-eagain", action="store_true")
    args = parser.parse_args()
    if min(args.auth_pause, args.login_delay, args.pre_auth_pause) < 0:
        parser.error("negative delay")
    args.out.mkdir(parents=True, exist_ok=False)
    build, out = args.build.resolve(), args.out.resolve()
    external = module("first_external", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    parts = external.partitions(build / "images/sdcard.img")
    root = out / "root"
    subprocess.run([build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs",
                    "-d", root, build / "images/rootfs.squashfs"], check=True)
    instrument(root, args.auth_pause, args.pre_auth_pause, args.tty_observer)
    source = ROOT / "package/msd-data-unlock"
    copied = out / "auth"
    shutil.copytree(source, copied)
    (copied / "auth-main.c").write_text(auth_source((source / "auth-main.c").read_text(), args.skip_auth_sync))
    subprocess.run([build / "host/bin/aarch64-linux-gcc", "-Os", "-Wall", "-Wextra", "-Werror",
                    "-pthread", "-o", root / "usr/sbin/msd-auth",
                    *[copied / p for p in ("auth-main.c", "auth-state.c", "terminal.c", "unlock.c")],
                    "-lcrypt"], check=True)
    terminal = copied / "terminal.c"
    if args.inject_write_eagain:
        terminal = copied / "terminal-eagain.c"
        terminal.write_text(replace_once((copied / "terminal.c").read_text(),
            "\t\tssize_t written = write(fd, text, size);", """
        static int injection;
        ssize_t written;
        if (!injection && !strncmp(text, "Checking empty data region:", 27)) {
            injection = 1;
            fprintf(stderr, "\\nT77_INJECT write=-1 errno=11\\n");
            errno = EAGAIN;
            written = -1;
        } else {
            written = write(fd, text, size);
            if (injection == 1 && written > 0) {
                injection = 2;
                fprintf(stderr, "\\nT77_RETRY_SUCCESS\\n");
            }
        }"""))
    for binary, names, flags, output_terminal in (
        ("msd-data-boot", ("boot-main.c", "boot.c", "unlock.c"),
         ["-DMSD_DATA_INITIAL_BYTES=536870912ULL"], terminal),
        ("msd-data-unlock", ("main.c", "unlock.c", "crypt-backend.c"),
         [], copied / "terminal.c"),
    ):
        subprocess.run([build / "host/bin/aarch64-linux-gcc", "-Os", "-Wall", "-Wextra", "-Werror",
                        "-pthread", *flags, "-o", root / "usr/sbin" / binary,
                        *[copied / p for p in names], output_terminal, "-lcryptsetup"], check=True)
    squash = out / "instrumented.squashfs"
    tool = build / "host/bin/mksquashfs.orig"
    if not tool.exists():
        tool = build / "host/bin/mksquashfs"
    subprocess.run([tool, root, squash, "-noappend", "-comp", "zstd", "-b", "131072",
                    "-no-progress", "-processors", "2"], check=True)
    disk = out / "disk.img"
    subprocess.run(["cp", "--sparse=always", build / "images/sdcard.img", disk], check=True)
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
        for number in (5, 6):
            if squash.stat().st_size > parts[number]["size"] * 512:
                raise ValueError("partition overflow")
            stream.seek(parts[number]["start"] * 512)
            with squash.open("rb") as incoming:
                shutil.copyfileobj(incoming, stream)
    inputs = [Path(__file__).resolve(), HERE / "first-observer.sh", source / "auth-main.c",
              copied / "auth-main.c", build / "images/Image", build / "images/rootfs.squashfs",
              root / "usr/sbin/msd-auth", squash]
    inputs.extend(sorted(source.glob("*.c")))
    inputs.extend(sorted(source.glob("*.h")))
    inputs.extend(sorted(copied.glob("*.[ch]")))
    inputs.extend(root / "usr/sbin" / name for name in ("msd-data-boot", "msd-data-unlock"))
    inputs.append(root / OBSERVER.lstrip("/"))
    fixture = out / "fixture"
    fixture.mkdir()
    for path in (Path(__file__).resolve(), HERE / "first-observer.sh"):
        shutil.copy2(path, fixture / path.name)
    (out / "inputs.json").write_text(json.dumps(dict(auth_pause=args.auth_pause, pre_auth_pause=args.pre_auth_pause,
        login_delay=args.login_delay, skip_auth_sync=args.skip_auth_sync,
        tty_observer=args.tty_observer, inject_write_eagain=args.inject_write_eagain,
        sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in inputs}), indent=2) + "\n")
    boot = module("first_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    serial = boot.serial_helpers()
    original = serial.Session

    class Session(original):
        def _send(self, value):
            super()._send(split_sudo_prompt(value, serial.SUDO_PROMPT))

        def login(self, mode, timeout=30, prompt_seen=False):
            if args.login_delay:
                time.sleep(args.login_delay)
                print("T59F_HOST_LOGIN_DELAY_DONE", flush=True)
            login_user(self, mode, timeout, prompt_seen)

        def verify_busybox_auth(self, timeout=30):
            pass

        def require_sudo_password(self, timeout=30):
            pass

        def admin(self, operation, timeout=30):
            if operation != "first-inspect":
                return b""
            return super().admin(operation, timeout)

    serial.Session = Session
    boot.serial_helpers = lambda: serial

    def inspect(session, _socket):
        session._send(b"HISTFILE=/run/t59-first/history; printf '\\nT59F_USER_LOGGED_IN\\n'")
        session.receive(b"\r\nT59F_USER_LOGGED_IN\r\n", 30)
        session.admin("first-inspect", 200)
        print("T59F_COMPLETE", flush=True)

    collect = "" if args.tty_observer else "sed -n '/^T59F_POINT phase=tick /p' /run/t59-first/samples"
    command = f"""{OBSERVER} point login-observed
sleep 45
{OBSERVER} point login-idle-ended
find /data -xdev -exec stat -c 'T59F_FILE %n size=%s mtime=%Y ctime=%Z' '{{}}' \\;
/usr/sbin/msd-syncfs /data
{OBSERVER} point diagnostic-sync-ended
sleep 35
{OBSERVER} point synced-idle-ended
{collect}
printf 'T59F_INSPECTION_DONE\\n'
"""
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               ROOT_DEVICE="/dev/mmcblk0p5", QEMU_EXTRA_APPEND="quiet")
    status, seconds = boot.supervise(out / "guest.log", out / "guest.qmp",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 1800, 10, env,
        inspector=inspect, login_mode="user", preserve_evidence=True,
        admin_commands={"first-inspect": ("/bin/sh", "-c", command)})
    (out / "result.json").write_text(json.dumps(dict(status=status, seconds=seconds)) + "\n")
    print(f"T59F_QEMU status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
