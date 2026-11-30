#!/usr/bin/env python3
# Matched counterfactual CA/patch capacity measurements, not deployable images.

import argparse
import csv
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command, log):
    with log.open("a") as stream:
        stream.write("+ " + shlex.join([str(x) for x in command]) + "\n")
        stream.flush()
        subprocess.run([str(x) for x in command], check=True, stdout=stream,
                       stderr=subprocess.STDOUT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootfs", type=Path, required=True)
    parser.add_argument("--baseline-rauc", type=Path, required=True)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--ca-file-list", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mksquashfs", type=Path, required=True)
    parser.add_argument("--sort-file", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    log = args.output / "commands.log"
    base = args.output / "base"
    run([args.host / "bin/unsquashfs", "-d", base, args.rootfs], log)
    old = args.output / "rauc-unpatched-stripped"
    shutil.copy2(args.baseline_rauc, old)
    run([args.host / "bin/aarch64-linux-strip", "--remove-section=.comment",
         "--remove-section=.note", old], log)
    manifest = args.ca_file_list.read_text().splitlines()
    ca_files = {line.split(",", 1)[1].removeprefix("./") for line in manifest if "," in line}
    ca_files.update(str(p.relative_to(base)) for p in (base / "etc/ssl/certs").iterdir())
    ca_files = sorted(p for p in ca_files if (base / p).is_file() or (base / p).is_symlink())
    facts = {
        "rootfs_sha256": digest(args.rootfs), "rootfs_bytes": args.rootfs.stat().st_size,
        "unpatched_rauc_sha256": digest(old),
        "patched_rauc_sha256": digest(base / "usr/bin/rauc"),
        "unpatched_rauc_bytes": old.stat().st_size,
        "patched_rauc_bytes": (base / "usr/bin/rauc").stat().st_size,
        "ca_regular_bytes": sum((base / p).stat().st_size for p in ca_files
                                if not (base / p).is_symlink()),
        "ca_files": ca_files,
        "mksquashfs_sha256": digest(args.mksquashfs),
        "sort_file_sha256": digest(args.sort_file),
        "sort_file": str(args.sort_file),
        "compression": ["-comp", "zstd", "-Xcompression-level", "22", "-b", "131072",
                        "-all-root", "-all-time", "0", "-mkfs-time", "0",
                        "-noappend", "-processors", "2"],
    }
    rows = []
    for name, ca, patch in (("neither", False, False), ("patch", False, True),
                             ("ca", True, False), ("both", True, True),
                             ("both-aa", True, True)):
        tree = args.output / ("tree-" + name)
        tree.mkdir()
        run(["cp", "-a", str(base) + "/.", tree], log)
        if not ca:
            for path in ca_files:
                (tree / path).unlink()
            shutil.rmtree(tree / "usr/share/ca-certificates", ignore_errors=True)
        if not patch:
            shutil.copy2(old, tree / "usr/bin/rauc")
        regular_bytes = sum(p.stat().st_size for p in tree.rglob("*")
                            if p.is_file() and not p.is_symlink())
        image = args.output / (name + ".squashfs")
        command = [args.mksquashfs, tree, image, *facts["compression"],
                   "-sort", args.sort_file]
        facts.setdefault("packing_commands", []).append([str(x) for x in command])
        run(command, log)
        rows.append({"variant": name, "ca": ca, "patch": patch,
                     "regular_bytes": regular_bytes, "squashfs_bytes": image.stat().st_size,
                     "sha256": digest(image)})
        shutil.rmtree(tree)
    assert rows[-1]["sha256"] == rows[-2]["sha256"], "A/A repack differs"
    with (args.output / "sizes.csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (args.output / "conditions.json").write_text(json.dumps(facts, indent=2) + "\n")
    for row in rows:
        print(json.dumps(row), flush=True)
    print("A/A repack: byte-identical", flush=True)


if __name__ == "__main__":
    main()
