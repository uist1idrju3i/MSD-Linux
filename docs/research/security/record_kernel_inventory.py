#!/usr/bin/env python3
"""Archive the read-only kernel inventory experiment without replacing evidence."""
import argparse
import csv
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--stem", type=Path, required=True)
    args = parser.parse_args()
    root = Path.cwd()
    stem = str(args.stem)
    inventory = Path("docs/experiments/2026-12-08-kernel-hardening-options/inventory.json")
    stats = json.loads(inventory.read_text())
    for source, suffix in (("checker.json", "-checker.json"), ("checker.txt", "-checker.txt")):
        with Path(stem + suffix).open("xb") as stream:
            stream.write((args.work / source).read_bytes())
    records = [(domain, key, value) for domain in ("kernel", "buildroot")
               for key, value in stats[domain].items() if isinstance(value, int)]
    checks = json.loads((args.work / "checker.json").read_text())
    records.extend(("checker", label, sum(c["check_result_bool"] == status for c in checks))
                   for label, status in (("ok", True), ("fail", False)))
    with Path(stem + ".csv").open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("run_id", "variant", "repeat", "metric", "value", "unit", "valid", "note"))
        for variant, metric, value in records:
            writer.writerow(("inventory-main-01", variant, 1, metric, value, "count", 1, "static; not a performance result"))
    sources = [Path("configs/msd_cardputerzero_defconfig"), Path("board/cardputerzero/linux.fragment"),
               Path("board/cardputerzero/cmdline_rootfs_a.txt"), Path("board/cardputerzero/rootfs-overlay/etc/fstab"),
               Path("package/msd-data-unlock/boot-main.c"),
               Path("package/m5stack-cardputerzero/0001-powerfail-sync-and-notify.patch"), inventory]
    sources += sorted(Path("docs/research/security").glob("*kconfig*"))
    sources += [Path("docs/research/security/kernel_inventory.py"), Path(__file__)]
    sources += [p for p in args.work.iterdir() if p.is_file()]
    for directory in sorted(args.work.glob("native-*")):
        if directory.is_dir():
            sources.extend(p for p in directory.iterdir() if p.is_file())
    sources += [args.build / ".br2-external.in.paths", args.build / ".br2-external.in.menus",
                args.build / ".br2-external.in.host"]
    sources = sorted(set(p.resolve().relative_to(root) for p in sources if p.is_file()))
    members = {str(p): sha(p) for p in sources}
    archive = Path(stem + "-evidence.tar.gz")
    with tarfile.open(archive, "x:gz") as handle:
        for path in sources:
            handle.add(path, arcname=str(path), recursive=False)
    with tarfile.open(archive) as handle:
        for member in handle.getmembers():
            assert hashlib.sha256(handle.extractfile(member).read()).hexdigest() == members[member.name]
    image = args.build / "images/Image"
    build_image = args.build / "build/linux-custom/arch/arm64/boot/Image"
    assert sha(image) == sha(build_image)
    metadata = {"source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "buildroot_commit": subprocess.check_output(["git", "-C", "vendor/buildroot", "rev-parse", "HEAD"], text=True).strip(),
                "kernel_source_commit": "a40f735325391b1705161b07f36ed45e1bf04521",
                "checker_commit": "afc376f2a935994793343cfeb05953583cc30191",
                "build": str(args.build), "native": str(args.native),
                "image_sha256": sha(image), "kernel_config_sha256": sha(args.native / "linux.config"),
                "buildroot_config_sha256": sha(args.native / "buildroot.config"),
                "csv_sha256": sha(Path(stem + ".csv")), "inventory": stats,
                "container_image": subprocess.check_output(["docker", "image", "inspect", "msd-dev:local", "--format", "{{.Id}}"], text=True).strip(),
                "upstream_release_api_failures": [
                    {"url": "https://api.github.com/repos/buildroot/buildroot/releases/latest", "http_status": 404, "body_retained": False},
                    {"url": "https://api.github.com/repos/a13xp0p0v/kernel-hardening-checker/releases/latest", "http_status": 404, "body_retained": False}],
                "archive": {"path": str(archive), "bytes": archive.stat().st_size, "sha256": sha(archive), "members": members}}
    with Path(stem + ".metadata.json").open("x") as stream:
        json.dump(metadata, stream, indent=2)
        stream.write("\n")
    print(f"ARCHIVE_VERIFIED={len(members)} files")


if __name__ == "__main__":
    main()
