import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile


ROOT = Path(__file__).resolve().parents[2]
SUFFIXES = {".log", ".json", ".jsonl", ".py", ".c", ".h", ".config", ".csv", ".sh", ".md"}


def create(work, output):
    raw = [p for p in work.iterdir() if p.is_file() and p.suffix in SUFFIXES]
    for directory in work.glob("qemu-*"):
        if directory.is_dir():
            raw += [p for p in directory.iterdir()
                    if p.is_file() and p.suffix in {".log", ".json", ".pcap"}]
    if not raw:
        raise ValueError("no evidence selected")
    source = list((ROOT / "package/msd-network").glob("*"))
    source += list((ROOT / "tests/msd-network").glob("*"))
    source += list((ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network").glob("*"))
    source += [ROOT / name for name in (
        "Config.in", "configs/msd_cardputerzero_defconfig", "board/cardputerzero/users.txt",
        "board/cardputerzero/linux.fragment",
        "board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay",
        "board/cardputerzero/rootfs-overlay/etc/init.d/S45msd-network",
        "board/cardputerzero/rootfs-overlay/etc/nftables.conf",
        "board/cardputerzero/qemu/serial-session.py", "board/cardputerzero/qemu/boot-test.py",
        "board/cardputerzero/qemu/run-qemu.sh", "tests/msd-firewall/qemu.py",
        "docs/research/component-options/network-build-options.csv")]
    entries = [(p, "raw/" + str(p.relative_to(work))) for p in raw]
    entries += [(p, "source/" + str(p.relative_to(ROOT))) for p in source if p.is_file()]
    manifest = {}
    contents = {}
    for path, name in sorted(entries, key=lambda entry: entry[1]):
        if path.is_symlink():
            raise ValueError("symlink evidence refused")
        data = path.read_bytes()
        if re.search(rb"(?m)^-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\r?$", data):
            raise ValueError("private key material in selected evidence")
        contents[name] = data
        manifest[name] = hashlib.sha256(data).hexdigest()
    with output.open("xb") as stream:
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            for name, data in {**contents, "manifest.json": json.dumps(manifest, indent=2).encode()}.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(data))
    with tarfile.open(output) as archive:
        recorded = json.load(archive.extractfile("manifest.json"))
        assert set(archive.getnames()) == set(recorded) | {"manifest.json"}
        for name, digest in recorded.items():
            assert hashlib.sha256(archive.extractfile(name).read()).hexdigest() == digest
    return len(manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print("ARCHIVE_VERIFIED=" + str(create(args.work, args.output)))
