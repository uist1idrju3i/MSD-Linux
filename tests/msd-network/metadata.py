#!/usr/bin/env python3
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess


ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    image = args.build / "images/rootfs.squashfs"
    unpack = args.build / "host/bin/unsquashfs"
    def read(name):
        return subprocess.check_output([str(unpack), "-cat", str(image), name], text=True)
    users = [line.split(":") for line in read("etc/passwd").splitlines()]
    groups = [line.split(":") for line in read("etc/group").splitlines()]
    shadow = dict(line.split(":", 1) for line in read("etc/shadow").splitlines())
    result = dict(accounts={})
    listing = subprocess.check_output([str(unpack), "-ll", str(image)], text=True)
    forbidden = [r"/etc/init.d/S41dhcpcd$", r"/etc/init.d/[^\n]*wpa",
                 r"/etc/network/if-(up|down).d/wpasupplicant$",
                 r"/etc/(wpa_supplicant|dhcpcd)\.conf$"]
    assert not any(re.search(pattern, listing, re.M) for pattern in forbidden)
    result["default_startup_removed"] = True
    for name in ("launch.c", "resolv.c"):
        assert digest(ROOT / "package/msd-network" / name) == digest(
            args.build / "build/msd-network-1" / name)
    for name in ("msd-network-launch", "msd-network-resolv"):
        binary = subprocess.check_output([str(unpack), "-cat", str(image),
                                          "usr/libexec/msd/" + name])
        assert hashlib.sha256(binary).hexdigest() == digest(
            args.build / "target/usr/libexec/msd" / name)
    result["built_source_and_image_binaries_match"] = True
    for name, uid in (("msd-wifi", 202), ("dhcpcd", 203)):
        row = next(row for row in users if row[0] == name)
        assert row[2:4] == [str(uid)] * 2 and row[5:] == ["/", "/bin/false"], row
        assert sum(row[2] == str(uid) for row in users) == 1
        group = next(row for row in groups if row[0] == name)
        assert group[2:] == [str(uid), ""], group
        assert sum(row[2] == str(uid) for row in groups) == 1
        assert shadow[name].split(":")[0].startswith(("*", "!"))
        assert not any(name in row[3].split(",") for row in groups)
        result["accounts"][name] = dict(uid=uid, gid=uid, home="/", shell="/bin/false",
                                         locked=True, supplementary_groups=[])
    result["images"] = {name: dict(bytes=(args.build / "images" / name).stat().st_size,
                                   sha256=digest(args.build / "images" / name))
                        for name in ("sdcard.img", "Image", "rootfs.squashfs")}
    sources = list((ROOT / "package/msd-network").glob("*"))
    sources += list((ROOT / "tests/msd-network").glob("*"))
    sources += list((ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network").glob("*"))
    sources += [ROOT / name for name in (
        "board/cardputerzero/rootfs-overlay/etc/init.d/S45msd-network",
        "board/cardputerzero/users.txt", "board/cardputerzero/linux.fragment",
        "configs/msd_cardputerzero_defconfig")]
    result["source_sha256"] = {str(path.relative_to(ROOT)): digest(path)
                                for path in sources if path.is_file()}
    result["versions"] = dict(
        host=platform.uname()._asdict(),
        container_os=Path("/etc/os-release").read_text(),
        base=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        buildroot=subprocess.check_output(["git", "-C", "vendor/buildroot",
                                           "rev-parse", "HEAD"], text=True).strip(),
        kernel=(args.build / "build/linux-custom/include/config/kernel.release").read_text().strip(),
        gcc=subprocess.check_output([str(args.build / "host/bin/aarch64-linux-gcc"), "--version"], text=True).splitlines()[0],
        qemu=subprocess.check_output(["/usr/local/bin/qemu-system-aarch64", "--version"], text=True).splitlines()[0],
        qemu_sha256=digest(Path("/usr/local/bin/qemu-system-aarch64")))
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print("GENERATED_ACCOUNTS_LOCKED_NO_HOME_NO_GROUPS_COLLISIONS=1")
    print("DEFAULT_NETWORK_STARTUP_REMOVED=1")
    print("BUILT_SOURCE_AND_IMAGE_BINARIES_MATCH=1")
    print("PRODUCT_METADATA_RECORDED=1")


if __name__ == "__main__":
    main()
