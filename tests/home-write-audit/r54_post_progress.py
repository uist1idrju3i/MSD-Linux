#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from first_qemu import replace_once
from qemu import ROOT, module, split_sudo_prompt

PROBE = r'''
static void r54_boundary(char line[160], const char *tag)
{
    static const char *const paths[] = {"/sys/class/block/mmcblk0/stat",
        "/sys/class/block/mmcblk0p7/stat", "/sys/class/block/dm-0/stat"};
    unsigned long long sectors[3], value;
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME, &now))
        return;
    for (size_t i = 0; i < 3; i++) {
        FILE *file = fopen(paths[i], "re");
        if (!file)
            return;
        int count = 0;
        while (count < 7 && fscanf(file, "%llu", &value) == 1)
            count++;
        fclose(file);
        if (count != 7)
            return;
        sectors[i] = value;
    }
    snprintf(line, 160, "\nR54_BOUND %s %lld.%03ld %llu %llu %llu\n",
        tag, (long long)now.tv_sec, now.tv_nsec / 1000000,
        sectors[0], sectors[1], sectors[2]);
}
'''
SAMPLE = r'''
sample() {
    read -r uptime rest < /proc/uptime
    set --
    for name in mmcblk0 mmcblk0p7 dm-0; do
        read -r a b c d e f sectors rest < "/sys/class/block/$name/stat"
        set -- "$@" "$sectors"
    done
    printf 'R54_COUNT %s %s %s %s\n' "$uptime" "$@"
}
'''
CONTROL = SAMPLE + '''
test "$(cat /sys/class/block/dm-0/dm/name)" = msd-data
grep -q '^/dev/mapper/msd-data /data ' /proc/mounts
sample
file=$(mktemp /data/.r54-control.XXXXXX)
dd if=/dev/zero of="$file" bs=65536 count=16 status=none
/usr/sbin/msd-syncfs /data
sample
rm "$file"
/usr/sbin/msd-syncfs /data
'''


def samples(text, marker):
    records = re.findall(rb"(?m)^" + marker + rb" (\d+\.\d+) (\d+) (\d+) (\d+)\r?$", text)
    return [(float(t), tuple(map(int, values))) for t, *values in records]


def delta(begin, end):
    return tuple(b - a for a, b in zip(begin[1], end[1]))


def assess(before, boundary, immediate, idle):
    if not before[0] <= boundary[0] <= immediate[0] <= idle[0] or idle[0] - boundary[0] < 60:
        raise ValueError("invalid sampling interval")
    changes = [delta(left, right) for left, right in
               zip((before, boundary, immediate), (boundary, immediate, idle))]
    if any(value < 0 for change in changes for value in change):
        raise ValueError("counter reset")
    if any(delta(boundary, idle)):
        return "post-progress-write"
    return "boundary-write" if any(changes[0]) else "zero"


def fixture(build, out):
    images = build / "images"
    external = module("r54_external", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    parts = external.partitions(images / "sdcard.img")
    root = out / "root"
    subprocess.run([build / "host/bin/unsquashfs", "-no-progress", "-processors", "2",
                    "-d", root, images / "rootfs.squashfs"], check=True)
    source = ROOT / "package/msd-data-unlock"
    auth = out / "auth-main.c"
    text = replace_once((source / auth.name).read_text(), "#include <unistd.h>",
                        "#include <unistd.h>\n#include <time.h>\n" + PROBE)
    text = replace_once(text, "\tif (terminal.ticking) {",
                        '\tconst char *operation = change ? "change" : recovery ? "reset" : NULL;\n'
                        '\tchar before[160] = "", after[160] = "";\n'
                        '\tif (!r && operation) r54_boundary(before, "before");\n'
                        "\tif (terminal.ticking) {")
    auth.write_text(replace_once(text, "\tint notified = ui.message", '''\
	if (!r && operation) {
		r54_boundary(after, operation);
		if (*before) ui.message(ui.ctx, before);
		if (*after) ui.message(ui.ctx, after);
	}
	int notified = ui.message'''))
    binary = out / "msd-auth"
    subprocess.run([build / "host/bin/aarch64-linux-gcc", "-Os", "-Wall", "-Wextra", "-Werror",
                    "-pthread", "-I", source, "-o", binary, auth,
                    *[source / p for p in ("auth-state.c", "terminal.c", "unlock.c")], "-lcrypt"],
                   check=True)
    for path in (root / "usr/sbin/msd-auth", root / "usr/bin/passwd"):
        mode = path.stat().st_mode & 0o7777
        shutil.copyfile(binary, path)
        path.chmod(mode)
    squash = out / "fixture.squashfs"
    mksquashfs = build / "host/bin/mksquashfs.orig"
    if not mksquashfs.exists():
        mksquashfs = build / "host/bin/mksquashfs"
    subprocess.run([mksquashfs, root, squash, "-noappend", "-comp", "zstd", "-b", "131072",
                    "-no-progress", "-processors", "2"], check=True)
    disk = out / "fixture.img"
    subprocess.run(["cp", "--sparse=always", images / "sdcard.img", disk], check=True)
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
        for index in (5, 6):
            if squash.stat().st_size > parts[index]["size"] * 512:
                raise ValueError("fixture rootfs exceeds partition size")
            stream.seek(parts[index]["start"] * 512)
            with squash.open("rb") as filesystem:
                shutil.copyfileobj(filesystem, stream)
    return disk


def run(build, out, pristine):
    boot = module("r54_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    serial = boot.serial_helpers()

    class Session(serial.Session):
        def _send(self, value):
            super()._send(split_sudo_prompt(value, serial.SUDO_PROMPT))

    serial.Session = Session
    boot.serial_helpers = lambda: serial
    for slot, partition in (("A", 5), ("B", 6)):
        disk = out / f"{slot}.img"
        env = dict(os.environ, OUTPUT_DIR=str(build), ROOT_DEVICE=f"/dev/mmcblk0p{partition}",
                   QEMU_COPY_IMAGE="0", QEMU_EXTRA_APPEND="quiet")
        creds = serial.Credentials()

        def phase(label, **kwargs):
            status, seconds = boot.supervise(out / f"{slot}-{label}.log", out / "qmp",
                [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 1800, 10, env,
                credentials=creds, login_mode="user", preserve_evidence=True, **kwargs)
            print(f"R54_PHASE slot={slot} phase={label} status={status} seconds={seconds}", flush=True)
            if status:
                raise SystemExit(status)

        subprocess.run(["cp", "--sparse=always", pristine, disk], check=True)
        phase("seed", fresh=True)
        seed = out / f"{slot}-seed.img"
        disk.rename(seed)
        for operation in ("change", "reset"):
            subprocess.run(["cp", "--sparse=always", seed, disk], check=True)
            previous = creds.password
            if operation == "reset":
                creds.password = creds.replacement_password()
                creds.replace_pin()

            def inspect(session, _socket):
                before, = samples(session.text, b"R54_BOUND before")
                boundary, = samples(session.text, b"R54_BOUND " + operation.encode())
                session.admin_commands["measure"] = ("/bin/sh", "-ec", SAMPLE + "sample\nsleep 61\nsample\n")
                immediate, idle = samples(session.admin("measure", 180), b"R54_COUNT")
                result = dict(slot=slot, operation=operation, before=before, boundary=boundary,
                              immediate=immediate, idle=idle, state=assess(before, boundary, immediate, idle))
                if result["state"] == "zero":
                    session.admin_commands["control"] = ("/bin/sh", "-ec", CONTROL)
                    start, end = samples(session.admin("control", 180), b"R54_COUNT")
                    result.update(control_start=start, control_end=end)
                    if delta(idle, start) != (0, 0, 0):
                        result["state"] = "post-progress-write"
                    elif min(delta(start, end)) <= 0:
                        result["state"] = "control-failed"
                (out / f"{slot}-{operation}.json").write_text(json.dumps(result) + "\n")
                print(f"R54_RESULT slot={slot} operation={operation} state={result['state']} "
                      f"idle={delta(boundary, idle)}", flush=True)
                if result["state"] != "zero":
                    raise ValueError(result["state"])

            phase(operation, fresh=False, inspector=inspect, admin_commands={},
                  password_change=operation == "change", recovery_unlock=operation == "reset")
            phase(operation + "-restart", fresh=False, rejected_password=previous)
            creds.password = previous


def main():
    parser = argparse.ArgumentParser(description="Measure QEMU writes after credential saves.")
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir()
    build = args.build.resolve()
    run(build, out, fixture(build, out))


if __name__ == "__main__":
    main()
