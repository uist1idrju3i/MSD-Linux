#!/usr/bin/env python3
"""Build an isolated, instrumented copy; never install hooks into output/target."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
SOURCE = ROOT / "package/msd-data-unlock"
SERIAL_SPEC = importlib.util.spec_from_file_location("accept_build_serial", ROOT / "board/cardputerzero/qemu/serial-session.py")
SERIAL = importlib.util.module_from_spec(SERIAL_SPEC)
SERIAL_SPEC.loader.exec_module(SERIAL)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("instrumentation anchor is missing or ambiguous")
    return text.replace(old, new, 1)


def instrument(name, text):
    text = replace_once(text, '#include <errno.h>', '#include <errno.h>\n#include "hook.h"')
    if name == "unlock.c":
        text = replace_once(text, "int r = u->progress(u->ctx, phases[op], true);",
                            'const char *points[] = {"format", "slot-add", "open", '
                            '"recovery-open", "slot-delete", "slot-restore", "ready"};\n'
                            'int r = msd_accept_boundary(points[op], false);\n'
                            'if (r < 0) return r;\n'
                            'r = u->progress(u->ctx, phases[op], true);')
        text = replace_once(text, "r = b->operate(b->ctx, op, first, second);",
                            "r = b->operate(b->ctx, op, first, second);\n"
                            "if (r >= 0) { int t = msd_accept_boundary(points[op], true);"
                            " if (t < 0) r = t; }")
        text = replace_once(text, "int r = metadata(b, u, ready);\n\treturn r < 0 ? r : r == expected ? 0 : -EINVAL;",
                            'int r = msd_accept_boundary("slot-check", false);\n'
                            'if (r < 0) return r;\n'
                            'r = metadata(b, u, ready);\n'
                            'if (r < 0 || r != expected) return r < 0 ? r : -EINVAL;\n'
                            'return msd_accept_boundary("slot-check", true);')
        anchor = "int msd_prepare(struct msd_backend *b, struct msd_ui *u, struct msd_secret *s)"
        wrappers = (
            'static int accept_pin(struct msd_ui *u, struct msd_secret *s) {\n'
            'int r = msd_accept_boundary("pin", false); if (r < 0) return r;\n'
            'r = new_pin(u, s); return r < 0 ? r : msd_accept_boundary("pin", true); }\n'
            'static int accept_recovery(struct msd_ui *u, struct msd_secret *s) {\n'
            'int r = msd_accept_boundary("recovery", false); if (r < 0) return r;\n'
            'r = make_recovery(u, s); return r < 0 ? r : msd_accept_boundary("recovery", true); }\n')
        text = replace_once(text, anchor, wrappers + anchor)
        text = replace_once(text, "(r = new_pin(u, s)) < 0 || (r = make_recovery(u, s)) < 0",
                            "(r = accept_pin(u, s)) < 0 || (r = accept_recovery(u, s)) < 0")
    elif name == "boot-main.c":
        text = replace_once(text, "struct boot *b = ctx;\n\tif (msd_interrupted)",
                            'struct boot *b = ctx;\n'
                            'if (!strcmp(msd_accept_selection(), "read-eio")) return -EIO;\n'
                            'if (msd_interrupted)')
        text = replace_once(text, "int r = b->ui.progress(b->ui.ctx, phase, true);\n\tif (r < 0)\n\t\treturn r;\n\tpid_t pid = fork();",
                            "int r = msd_accept_boundary(msd_accept_command(phase), false);\n"
                            "if (r < 0) return r;\n"
                            "r = b->ui.progress(b->ui.ctx, phase, true);\n"
                            "if (r < 0) return r;\n"
                            "pid_t pid = fork();")
        text = replace_once(text, "r = pid < 0 ? -errno : wait_child(pid);",
                            "r = pid < 0 ? -errno : wait_child(pid);\n"
                            "if (r >= 0) r = msd_accept_boundary(msd_accept_command(phase), true);")
        text = replace_once(text, "enum msd_data_state state;",
                            "enum msd_data_state state = MSD_DATA_EMPTY;")
        text = replace_once(text, "r = msd_boot_classify(&ops, &state);",
                            'r = msd_boot_classify(&ops, &state);\n'
                            'msd_accept_classification(r, state);\n'
                            'int injected = msd_accept_boundary("classify", false);\n'
                            'if (injected >= 0) injected = msd_accept_boundary("classify", true);\n'
                            'if (injected < 0) r = injected;')
    elif name == "crypt-backend.c":
        text = replace_once(text, "if (r >= 0 && c->mapping) {",
                            'if (op == MSD_AUTH_PIN) {\n'
                            'unsigned mask = 0;\n'
                            'for (int i = 0; i < 2; i++) {\n'
                            'crypt_keyslot_info k = crypt_keyslot_status(c->cd, i);\n'
                            'if (k == CRYPT_SLOT_ACTIVE || k == CRYPT_SLOT_ACTIVE_LAST) mask |= 1U << i;\n'
                            '}\nmsd_accept_auth(r, mask);\n}\n'
                            'if (r >= 0 && c->mapping) {')
        text = replace_once(text, "int r = fsync(fd) < 0 ? -errno : 0;",
                            'const char *phase = !strcmp(crypt_get_label(c->cd), "ready") ? '
                            '"ready-fsync" : "metadata-fsync";\n'
                            'int r = msd_accept_boundary(phase, false);\n'
                            'if (r >= 0) r = fsync(fd) < 0 ? -errno : 0;\n'
                            'if (r >= 0) r = msd_accept_boundary(phase, true);')
        text = replace_once(text, "if (r >= 0)\n\t\t\tr = crypt_keyslot_add_by_volume_key",
                            'if (r >= 0) r = msd_accept_boundary("pin-slot", false);\n'
                            'if (r >= 0)\n\t\t\tr = crypt_keyslot_add_by_volume_key')
        text = replace_once(text, "first, strlen(first));\n\t\tbreak;",
                            'first, strlen(first));\n'
                            'if (r >= 0) r = msd_accept_boundary("pin-slot", true);\n\t\tbreak;')
    else:
        raise ValueError("unknown instrumented source")
    return text


GATE = """#!/bin/sh
case " $(cat /proc/cmdline) " in
    *" msd.accept=gate-fail "*)
        if [ "${1:-}" = gate ]; then
            printf '%s\\n' MSD_ACCEPT_GATE_BLOCKED >/dev/ttyAMA1
            exit 1
        fi ;;
esac
exec "$0.real" "$@"
"""

HEALTH_RAUC = """#!/bin/sh
[ "$*" = "--conf=/usr/lib/rauc/system.conf status mark-good booted" ] || exit 2
printf '%s\\n' MSD_ACCEPT_MARK_GOOD
"""

HEALTH_BOOT_INFO = """#!/bin/sh
printf '%s\\n' slot=A tryboot=1
"""

HEALTH_BACKEND = """#!/bin/sh
[ "$*" = get-pending ] || exit 2
printf '%s\\n' A
"""

HEALTH_VERSION = """#!/bin/sh
MSD_RAUC_LIBEXEC_DIR=/usr/libexec/msd
export MSD_RAUC_LIBEXEC_DIR
exec /usr/libexec/msd/rauc-version "$@"
"""

HEALTH_REBOOT = """#!/bin/sh
printf '%s\\n' MSD_ACCEPT_REBOOT
"""


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(destination, output, diagnostic=False):
    SERIAL.require_development_image(output / "images/sdcard.img")
    destination.mkdir()
    original = output / "images/rootfs.squashfs"
    before = digest(original)
    product = output / "images/sdcard.img"
    product_before = digest(product)
    product_table = json.loads(subprocess.check_output(["sfdisk", "--json", str(product)]))["partitiontable"]
    with product.open("rb") as stream:
        for partition in product_table["partitions"][4:6]:
            stream.seek(partition["start"] * 512)
            if hashlib.sha256(stream.read(original.stat().st_size)).hexdigest() != before:
                raise ValueError("product A/B rootfs differs from the checked squashfs")
    tree = destination / "root"
    subprocess.run(["unsquashfs", "-no-progress", "-d", str(tree), str(original)], check=True)
    mke2fs = tree / "sbin/mke2fs"
    if mke2fs.is_symlink() or not mke2fs.is_file():
        raise ValueError("development image lacks e2fsprogs mke2fs; add "
                         "data-boot-acceptance.buildroot.fragment to configure-dev.py")
    for name in ("msd-data-unlock", "msd-data-boot"):
        data = (tree / "usr/sbin" / name).read_bytes()
        if b"MSD_ACCEPT_" in data:
            raise ValueError("production binary contains acceptance hooks")
    if list(tree.rglob("*msd-accept*")) or list(tree.rglob("*msd-sfdisk*")):
        raise ValueError("production rootfs contains acceptance fixtures")
    sources = destination / "source"
    sources.mkdir()
    for path in SOURCE.glob("*.[ch]"):
        data = path.read_text()
        if path.name in ("unlock.c", "crypt-backend.c", "boot-main.c"):
            data = instrument(path.name, data)
        if diagnostic and path.name == "boot-main.c":
            data = replace_once(data, 'int output = open(!strcmp(b->mode, "product")',
                                'int output = !strcmp(msd_accept_selection(), "sfdisk-nonblocking") '
                                '? b->tty : open(!strcmp(b->mode, "product")')
        (sources / path.name).write_text(data)
    for path in HERE.glob("*.[ch]"):
        shutil.copyfile(path, sources / path.name)
    compiler = output / "host/bin/aarch64-linux-gcc"
    flags = [str(compiler), "-O2", "-Wall", "-Wextra", "-Werror", "-pthread",
             "-DMSD_DATA_INITIAL_BYTES=536870912ULL", "-I", str(sources)]
    for name, files in (
        ("msd-data-unlock", ("main.c", "unlock.c", "terminal.c", "crypt-backend.c", "hook.c")),
        ("msd-data-boot", ("boot-main.c", "boot.c", "terminal.c", "unlock.c", "hook.c")),
        ("msd-accept-fixture", ("fixture.c",)),
    ):
        target = tree / "usr/sbin" / name
        subprocess.run(flags + ["-o", str(target)] +
                       [str(sources / file) for file in files] + ["-lcryptsetup"], check=True)
    gate = tree / "usr/libexec/msd/early-io"
    if diagnostic:
        subprocess.run(flags + ["-fPIC", "-shared", "-o",
                                str(tree / "usr/libexec/msd-sfdisk-diag.so"),
                                str(HERE / "sfdisk-diag.c"), "-ldl"], check=True)
        sfdisk = tree / "sbin/sfdisk"
        sfdisk.rename(sfdisk.with_name("sfdisk.real"))
        sfdisk.write_text("#!/bin/sh\n"
                          "LD_PRELOAD=/usr/libexec/msd-sfdisk-diag.so /sbin/sfdisk.real \"$@\"\n"
                          "rc=$?\n"
                          "printf 'MSD_ACCEPT_SFDISK status=%s\\n' \"$rc\" >>/run/msd-sfdisk-diag\n"
                          "cat /run/msd-sfdisk-diag >/dev/ttyAMA1\n"
                          ": >/run/msd-sfdisk-diag\n"
                          "exit \"$rc\"\n")
        sfdisk.chmod(0o755)
    gate.rename(gate.with_name("early-io.real"))
    gate.write_text(GATE)
    gate.chmod(0o755)
    (tree / "etc/init.d/S10mdev").unlink()
    if "mdev" in (tree / "etc/inittab").read_text():
        raise ValueError("inittab has another mdev startup")
    shims = tree / "usr/libexec/msd-accept-bin"
    shims.mkdir()
    for name, contents in (("rauc", HEALTH_RAUC), ("msd-boot-info", HEALTH_BOOT_INFO),
                           ("rauc-bootloader", HEALTH_BACKEND), ("rauc-version", HEALTH_VERSION),
                           ("reboot", HEALTH_REBOOT)):
        path = shims / name
        path.write_text(contents)
        path.chmod(0o755)
    (shims / "msd-firewall").symlink_to("../msd/msd-firewall")
    squashfs = destination / "rootfs.squashfs"
    subprocess.run([str(output / "host/bin/mksquashfs"), str(tree), str(squashfs),
                    "-noappend", "-all-root", "-comp", "zstd", "-no-progress",
                    "-processors", "2"], check=True)
    image = destination / "sdcard.img"
    subprocess.run(["cp", "--sparse=always", str(output / "images/sdcard.img"), str(image)], check=True)
    table = json.loads(subprocess.check_output(["sfdisk", "--json", str(image)]))["partitiontable"]
    root = table["partitions"][4]
    if squashfs.stat().st_size > root["size"] * 512:
        raise ValueError("instrumented rootfs does not fit")
    with image.open("r+b") as target, squashfs.open("rb") as source:
        target.seek(root["start"] * 512)
        shutil.copyfileobj(source, target)
        target.truncate(2 ** 31)
    if digest(original) != before or digest(product) != product_before:
        raise ValueError("production image was modified")
    metadata = {"product_rootfs_sha256": before, "image_sha256": digest(image),
                "product_sdcard_sha256": product_before, "product_ab_rootfs_match": True,
                "test_rootfs_sha256": digest(squashfs),
                "product_hooks_absent": True, "mdev_removed_from_test_only": True,
                "sources": {p.name: digest(p) for p in sources.iterdir()}}
    (destination / "build.json").write_text(json.dumps(metadata, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(os.environ.get("OUTPUT_DIR") or ROOT / "output-r02-dev"))
    parser.add_argument("--sfdisk-diagnostic", action="store_true")
    args = parser.parse_args()
    try:
        build(args.destination.resolve(), args.output.resolve(), args.sfdisk_diagnostic)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
