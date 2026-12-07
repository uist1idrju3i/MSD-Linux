#!/usr/bin/env python3
"Retrieve changelogs from packages authenticated by the selected snapshot indices."

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import lzma
from pathlib import Path
import subprocess
import tarfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--keyring-image", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location(
        "snapshot", Path(__file__).with_name("2026-11-12-dev-image-snapshot.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    old, new = (json.loads((path / "inventory.json").read_text())
                for path in (args.before, args.after))
    old_sources = {row["source"]: row["source_version"] for row in old["packages"]}
    targets = {}
    for row in new["packages"]:
        if old_sources.get(row["source"]) != row["source_version"]:
            if row["source"] not in targets or row["name"].split(":")[0] == row["source"]:
                targets[row["source"]] = row
    keyring = args.output / "keyring.gpg"
    keyring.write_bytes(subprocess.check_output([
        "docker", "run", "--rm", "--entrypoint", "cat", args.keyring_image,
        "/usr/share/keyrings/debian-archive-keyring.gpg",
    ]))
    candidates = {}
    evidence = []

    def fetch(url, name, expected=None):
        path = args.output / name
        data = module.fetch(url, path)
        digest = hashlib.sha256(data).hexdigest()
        if expected is not None and digest != expected:
            raise ValueError(f"SHA-256 mismatch: {name}")
        evidence.append({"url": url, "file": name, "sha256": digest, "bytes": len(data)})
        return data

    for archive, suite in (("debian", "trixie"), ("debian", "trixie-updates"),
                           ("debian-security", "trixie-security")):
        base = f"https://snapshot.debian.org/archive/{archive}/{args.snapshot}/"
        release_name = suite + "-InRelease"
        fetch(base + f"dists/{suite}/InRelease", release_name)
        verified = subprocess.run([
            "gpgv", "--keyring", str(keyring.resolve()), "--output", "-",
            str(args.output / release_name),
        ], check=True, capture_output=True)
        (args.output / (suite + "-gpgv.log")).write_bytes(verified.stderr)
        section = verified.stdout.decode().split("\nSHA256:\n", 1)[1]
        relative = "main/binary-amd64/Packages.xz"
        expected = next(line.split()[0] for line in section.splitlines()
                        if line.split()[-1:] == [relative])
        data = fetch(base + f"dists/{suite}/{relative}", suite + "-Packages.xz", expected)
        for paragraph in lzma.decompress(data).decode().split("\n\n"):
            fields = dict(line.split(": ", 1) for line in paragraph.splitlines()
                          if line and not line[0].isspace() and ": " in line)
            if fields.get("Package"):
                candidates[(fields["Package"], fields["Version"])] = (base, fields)
    for source, row in targets.items():
        base, package = candidates[(row["name"].split(":")[0], row["version"])]
        data = fetch(base + package["Filename"], source + ".deb", package["SHA256"])
        archive = subprocess.check_output([
            "dpkg-deb", "--fsys-tarfile", str(args.output / (source + ".deb")),
        ])
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            names = [member for member in files.getmembers() if member.isfile()
                     and member.name.endswith(("/changelog.Debian.gz", "/changelog.gz"))]
            if not names:
                raise ValueError(f"no changelog in authenticated package: {source}")
            chosen = next((member for member in names
                           if member.name.endswith("/changelog.Debian.gz")), names[0])
            text = gzip.decompress(files.extractfile(chosen).read())
        (args.output / (source + ".txt")).write_bytes(text)
        print(f"authenticated changelog: {source} {row['source_version']}")
    (args.output / "sources.json").write_text(json.dumps(evidence, indent=2) + "\n")


if __name__ == "__main__":
    main()
