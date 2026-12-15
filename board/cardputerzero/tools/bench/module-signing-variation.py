#!/usr/bin/env python3
"""Repeat kernel key generation and signing with one fixed unsigned module."""

import argparse
import csv
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import tempfile


def run(*args):
    return subprocess.check_output([str(arg) for arg in args], stderr=subprocess.DEVNULL)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--module", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        unsigned = work / "unsigned.ko"
        run("python3", Path(__file__).with_name("strip-module-signature.py"),
            args.module, unsigned)
        baseline = unsigned.read_bytes()
        rows = []
        for index in range(5):
            key = work / "key.pem"
            run("openssl", "req", "-new", "-nodes", "-utf8", "-sha256", "-days", "36500",
                "-batch", "-x509", "-config", args.linux / "certs/default_x509.genkey",
                "-outform", "PEM", "-out", key, "-keyout", key)
            certificate = run("openssl", "x509", "-in", key, "-outform", "DER")
            signed = args.out / f"trial-{index + 1}.ko"
            signed.write_bytes(baseline)
            run(args.linux / "scripts/sign-file", "sha256", key, key, signed)
            data = signed.read_bytes()
            compressed = lzma.compress(data, check=lzma.CHECK_CRC32)
            signed.with_suffix(".ko.xz").write_bytes(compressed)
            assert data.startswith(baseline)
            rows.append((index + 1, sha(baseline), sha(certificate), sha(data),
                         sha(compressed), len(compressed)))
            key.unlink()
    with (args.out / "results.csv").open("x") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("trial", "unsigned_sha256", "certificate_sha256", "signed_sha256",
                         "xz_sha256", "xz_bytes"))
        writer.writerows(rows)
    metadata = {"openssl": run("openssl", "version").decode().strip(),
                "module": str(args.module), "source_sha256": sha(args.module.read_bytes()),
                "sign_file_sha256": sha((args.linux / "scripts/sign-file").read_bytes()),
                "config_sha256": sha((args.linux / ".config").read_bytes()),
                "xz_control_sha256": [sha(lzma.compress(baseline, check=lzma.CHECK_CRC32)) for _ in range(2)]}
    (args.out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    assert len({row[1] for row in rows}) == 1
    assert all(len({row[column] for row in rows}) == 5 for column in (2, 3, 4))
    print("MODULE_SIGNING_VARIATION=PASS trials=5 unsigned=1 certificates=5 signed=5 xz=5")


if __name__ == "__main__":
    main()
