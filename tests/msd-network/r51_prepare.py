"""Build an isolated R51 rootfs copy, preserving the existing build and evidence."""
import argparse
import json
from pathlib import Path

import hwsim_qemu as hwsim
import qemu

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    qemu.require_local_patches(build)
    out.mkdir(parents=True, exist_ok=False)
    for name in ("host", "build", "staging"):
        (out / name).symlink_to(build / name, target_is_directory=True)
    (out / "images").mkdir()
    for name in ("Image", "bcm2710-rpi-3-b.dtb", "bcm2710-rpi-cm0.dtb"):
        (out / "images" / name).symlink_to(build / "images" / name)
    root = out / "target"
    hwsim.run([build / "host/bin/unsquashfs", "-no-progress", "-no-xattrs",
               "-d", root, build / "images/rootfs.squashfs"])
    source = ROOT / "package/msd-network/monitor.c"
    binary = root / "usr/libexec/msd/msd-firewall-monitor"
    hwsim.run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror",
               "-O2", source, "-o", binary])
    squash = out / "images/rootfs.squashfs"
    tool = build / "host/bin/mksquashfs.orig"
    if not tool.exists():
        tool = build / "host/bin/mksquashfs"
    hwsim.run([tool, root, squash, "-noappend", "-comp", "zstd", "-b", "131072",
               "-no-progress", "-processors", "2"])
    paths = [source, binary, squash, build / "images/rootfs.squashfs",
             build / "images/Image", Path(__file__).resolve()]
    (out / "metadata.json").write_text(json.dumps(
        dict(sha256={str(p.relative_to(ROOT)): hwsim.digest(p) for p in paths}),
        indent=2) + "\n")


if __name__ == "__main__":
    main()
