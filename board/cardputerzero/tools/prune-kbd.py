#!/usr/bin/env python3
"""Keep loadkeys and reject references before pruning the known kbd tool set."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess


TOOLS = frozenset("""
mapscrn loadunimap dumpkeys loadkeys showkey setfont showconsolefont setleds
setmetamode kbd_mode psfxtable fgconsole kbdrate chvt deallocvt openvt kbdinfo
setvtrgb getkeycodes setkeycodes resizecons setlogcons setvesablank getunimap
clrunimap outpsfheader setpalette screendump spawn_console spawn_login
unicode_start unicode_stop psfaddtable psfgettable psfstriptable vlock
""".split())
KEEP = frozenset({"loadkeys"})
DIRECTORIES = ("bin", "sbin", "usr/bin", "usr/sbin")


def contents(path, target):
    if path.is_symlink():
        return str(path.readlink()).encode()
    if not path.is_file():
        return b""
    decoder_name = {".gz": "gzip", ".xz": "xz", ".zst": "zstd"}.get(path.suffix)
    if decoder_name:
        host = Path(os.environ.get("HOST_DIR", target.parent / "host"))
        decoder = host / "bin" / decoder_name
        command = str(decoder) if decoder.is_file() else shutil.which(decoder_name)
        if command is None:
            raise ValueError("cannot inspect compressed content without host " +
                             decoder_name + ": " + str(path))
        return subprocess.run([command, "-dc", "--", str(path)], check=True,
                              stdout=subprocess.PIPE).stdout
    return path.read_bytes()


def prune(target):
    if not target.is_dir():
        raise ValueError("target directory does not exist")
    cohort = {target / directory / name for directory in DIRECTORIES for name in TOOLS}
    removed = [p for p in sorted(cohort) if p.name not in KEEP and (p.is_file() or p.is_symlink())
               and not (p.is_symlink() and p.readlink().name == "busybox")]
    if removed and not any((target / directory / "loadkeys").is_file() for directory in DIRECTORIES):
        raise ValueError("refusing kbd pruning without retained loadkeys")
    names = {p.name for p in removed}
    if not names:
        return []
    pattern = re.compile(rb"(?<![A-Za-z0-9_])(?:" + b"|".join(re.escape(n.encode()) for n in sorted(names))
                         + rb")(?![A-Za-z0-9_])")
    consumers = []
    for path in sorted(target.rglob("*")):
        if path in cohort or path.name == "busybox":
            continue
        matches = sorted(set(pattern.findall(contents(path, target))))
        if matches:
            consumers.append(str(path.relative_to(target)) + " [" +
                             ", ".join(match.decode() for match in matches) + "]")
    if consumers:
        raise ValueError("refusing kbd pruning; references: " + ", ".join(consumers))
    for path in removed:
        path.unlink()
    return [str(path.relative_to(target)) for path in removed]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    prune(args.target)
