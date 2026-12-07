#!/usr/bin/env python3
"""Prepare and sign the same-run RAUC release payload without build-job secrets."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("rauc_pki", ROOT / "board/cardputerzero/tools/rauc-pki.py")
PKI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PKI)
CA = ROOT / "board/cardputerzero/keys/rauc-ca.pem"
LEAF = ROOT / "board/cardputerzero/keys/rauc-release.pem"
TARGET_FILES = ("usr/lib/rauc/ca.pem", "usr/lib/rauc/key-origin", "usr/lib/rauc/system.conf",
                "usr/lib/msd/version")
IMAGES = ("boot.vfat", "rootfs.squashfs")
CHECK_DESCRIPTION = "Production signing check; not a release"
WRAPPER = """#!/bin/sh
set -eu
runtime=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export LD_LIBRARY_PATH="$runtime/lib"
export PATH="$runtime/bin:$PATH"
exec "$runtime/bin/rauc.real" "$@"
"""


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files(directory):
    found = {}
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError("symlink in release payload")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("non-regular release payload")
        found[path.relative_to(directory).as_posix()] = path
    return found


def runtime(host, destination):
    validate_tools(host / "bin/openssl", host / "bin/rauc")
    patchelf = host / "bin/patchelf"
    if not patchelf.is_file():
        raise ValueError("runtime packaging requires the Buildroot host-patchelf tool")
    binary, libraries = destination / "bin", destination / "lib"
    binary.mkdir(parents=True)
    libraries.mkdir()
    for name in ("rauc", "mksquashfs", "openssl"):
        source = host / "bin" / name
        if name == "mksquashfs" and source.read_bytes().startswith(b"#!"):
            source = source.with_name("mksquashfs.orig")
        if source.read_bytes()[:4] != b"\x7fELF":
            raise ValueError("host RAUC runtime must contain ELF tools")
        shutil.copyfile(source, binary / ("rauc.real" if name == "rauc" else name))
        (binary / ("rauc.real" if name == "rauc" else name)).chmod(0o755)
        dependencies = subprocess.check_output(["ldd", str(source)], text=True)
        if "not found" in dependencies:
            raise ValueError("missing host RAUC runtime dependency")
        for line in dependencies.splitlines():
            match = re.match(r"\s*(\S+) => (\S+) \(", line)
            if match and Path(match[2]).resolve().is_relative_to(host.resolve()):
                shutil.copyfile(match[2], libraries / match[1])
    for path in binary.iterdir():
        subprocess.run([str(patchelf), "--set-rpath", "$ORIGIN/../lib", str(path)], check=True)
    for path in libraries.iterdir():
        subprocess.run([str(patchelf), "--set-rpath", "$ORIGIN", str(path)], check=True)
    (binary / "rauc").write_text(WRAPPER)
    (binary / "rauc").chmod(0o755)


def validate_tools(openssl, rauc):
    if not PKI.run(openssl, "version").startswith(b"OpenSSL 3.5.10 "):
        raise ValueError("release requires fixed OpenSSL 3.5.10")
    if PKI.run(rauc, "--version").strip() != b"rauc 1.15.2":
        raise ValueError("release requires RAUC 1.15.2")
    if b"--signing-digest" not in PKI.run(rauc, "bundle", "--help"):
        raise ValueError("release requires the RAUC signing-digest patch")


def registered_trust(openssl, ca, leaf):
    try:
        PKI.certificate(openssl, ca)
        PKI.certificate(openssl, leaf)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise ValueError("production ML-DSA-87 public certificates are not registered; "
                         "本番のML-DSA-87公開証明書が未登録です。P-256との混在は拒否します") from error


def validate_target(target, ca, openssl):
    if (target / "usr/lib/rauc/key-origin").read_text() != "release\n":
        raise ValueError("release build must not use development trust")
    if PKI.certificate(openssl, target / "usr/lib/rauc/ca.pem") != PKI.certificate(openssl, ca):
        raise ValueError("release trust differs from committed CA")
    config = ROOT / "board/cardputerzero/rootfs-overlay/usr/lib/rauc/system.conf"
    if (target / "usr/lib/rauc/system.conf").read_bytes() != config.read_bytes():
        raise ValueError("unexpected RAUC system policy")


def prepare(base, destination, commit, ca=CA, openssl=None):
    openssl = openssl or base / "host/bin/openssl"
    if ca == CA:
        registered_trust(openssl, ca, LEAF)
    target = base / "target"
    validate_target(target, ca, openssl)
    if PKI.dev_keys(base / "msd-rauc-dev"):
        raise ValueError("development private keys in release build")
    PKI.no_private_keys(target)
    destination.mkdir(mode=0o700)
    for name in TARGET_FILES:
        output = destination / "target" / name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target / name, output)
    (destination / "images").mkdir()
    for name in IMAGES:
        shutil.copyfile(base / "images" / name, destination / "images" / name)
    runtime(base / "host", destination / "runtime")
    (destination / "COMMIT").write_text(commit + "\n")
    PKI.no_private_keys(destination)
    sums = "".join(f"{digest(path)}  {name}\n" for name, path in sorted(files(destination).items()))
    (destination / "SHA256SUMS").write_text(sums)
    return digest(destination / "SHA256SUMS")


def verify_payload(payload, expected_digest, commit):
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
        raise ValueError("invalid release commit")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or digest(payload / "SHA256SUMS") != expected_digest:
        raise ValueError("release evidence digest mismatch")
    recorded = {}
    for line in (payload / "SHA256SUMS").read_text().splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_./+-]+)", line)
        if not match or match[2] in recorded:
            raise ValueError("invalid release evidence")
        recorded[match[2]] = match[1]
    actual = files(payload)
    if set(actual) != set(recorded) | {"SHA256SUMS"}:
        raise ValueError("unexpected release payload members")
    for name, expected in recorded.items():
        if digest(actual[name]) != expected:
            raise ValueError("release payload hash mismatch")
    required = {"COMMIT", "runtime/bin/rauc", "runtime/bin/rauc.real", "runtime/bin/mksquashfs", "runtime/bin/openssl"}
    required |= {"target/" + name for name in TARGET_FILES} | {"images/" + name for name in IMAGES}
    if not required.issubset(recorded):
        raise ValueError("incomplete release payload")
    if (payload / "runtime/bin/rauc").read_text() != WRAPPER:
        raise ValueError("unexpected host RAUC launcher")
    if (payload / "COMMIT").read_text() != commit + "\n":
        raise ValueError("release commit mismatch")
    version = subprocess.check_output(["git", "-C", str(ROOT), "show", "-s", "--format=%ct", commit]).strip()
    if (payload / "target/usr/lib/msd/version").read_bytes().strip() != version:
        raise ValueError("release version differs from tag commit time")
    PKI.no_private_keys(payload)


def verify_signing_check(bundle, rauc, openssl, ca, leaf, directory):
    with bundle.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        if size < 8:
            raise ValueError("missing CMS trailer")
        stream.seek(-8, os.SEEK_END)
        length = struct.unpack(">Q", stream.read(8))[0]
        if not 0 < length <= min(size - 8, 1024 * 1024):
            raise ValueError("invalid CMS length")
        stream.seek(-8 - length, os.SEEK_END)
        cms = directory / "signature.cms"
        cms.write_bytes(stream.read(length))
    registered_trust(openssl, ca, leaf)
    text = PKI.run(openssl, "cms", "-cmsout", "-print", "-inform", "DER", "-in", cms).decode()
    sections = text.split("signerInfos:", 1)
    if len(sections) != 2:
        raise ValueError("missing CMS signer")
    digests = re.findall(r"digestAlgorithm:\s*\n\s*algorithm: (\S+)", sections[1])
    algorithms = re.findall(r"signatureAlgorithm:\s*\n\s*algorithm: (\S+)", sections[1])
    digest_set = text.split("digestAlgorithms:", 1)[-1].split("encapContentInfo:", 1)[0]
    if (digests != ["sha512"] or algorithms != ["ML-DSA-87"]
            or re.findall(r"algorithm: (\S+)", digest_set) != ["sha512"]):
        raise ValueError("expected one ML-DSA-87 signer using SHA-512")
    conf = PKI.host_config(directory, ca)
    info = json.loads(subprocess.check_output(
        [str(rauc), f"--conf={conf}", "info", "--output-format=json", str(bundle)], stderr=subprocess.PIPE))
    if info.get("description") != CHECK_DESCRIPTION:
        raise ValueError("missing signed non-release description")
    config = PKI.configparser.ConfigParser()
    config.read(conf)
    compatible = config["system"]["compatible"] + "-signing-check"
    if info.get("compatible") != compatible:
        raise ValueError("signing check must be incompatible with product devices")
    signer = directory / "signer.pem"
    PKI.run(openssl, "cms", "-verify", "-inform", "DER", "-in", cms,
            "-CAfile", ca, "-no-CApath", "-no-CAstore", "-purpose", "any",
            "-signer", signer, "-out", os.devnull)
    if signer.read_bytes().count(b"-----BEGIN CERTIFICATE-----") != 1:
        raise ValueError("expected exactly one signer certificate")
    PKI.certificate(openssl, signer)

    def fingerprint(certificate):
        return hashlib.sha512(PKI.run(openssl, "x509", "-in", certificate,
                                      "-outform", "DER")).hexdigest()
    actual, expected = fingerprint(signer), fingerprint(leaf)
    if actual != expected:
        raise ValueError("CMS signer differs from registered release certificate")
    return (f"purpose={CHECK_DESCRIPTION}\ncompatible={compatible}\nsignature=valid\n"
            f"signer-certificate-sha512={actual}\nregistered-release-sha512={expected}\n"
            "cms-digest=SHA-512\ncms-signer=ML-DSA-87\n")


def sign(payload, destination, private, certificate, expected_digest, commit, ca=CA, leaf=LEAF, openssl=None,
         signing_check=False):
    verify_payload(payload, expected_digest, commit)
    for name in ("rauc", "rauc.real", "mksquashfs", "openssl"):
        (payload / "runtime/bin" / name).chmod(0o755)
    openssl = openssl or payload / "runtime/bin/openssl"
    rauc = payload / "runtime/bin/rauc"
    validate_tools(openssl, rauc)
    registered_trust(openssl, ca, leaf)
    validate_target(payload / "target", ca, openssl)
    if PKI.certificate(openssl, certificate) != PKI.certificate(openssl, leaf):
        raise ValueError("secret release certificate differs from committed certificate")
    public = PKI.run(openssl, "x509", "-in", certificate, "-pubkey", "-noout")
    derived = PKI.run(openssl, "pkey", "-in", private, "-passin", "pass:", "-pubout")
    if public != derived:
        raise ValueError("release private key does not match certificate")
    environment = {"MSD_RAUC_CA_CERT": str(ca), "MSD_RAUC_SIGNING_KEY": str(private),
                   "MSD_RAUC_RELEASE_CERT": str(certificate)}
    previous = {key: os.environ.get(key) for key in environment}
    try:
        os.environ.update(environment)
        with tempfile.TemporaryDirectory(prefix="rauc-sign-", dir=destination.parent) as temporary:
            work = Path(temporary)
            images = work / "images"
            images.mkdir()
            for name in IMAGES:
                shutil.copyfile(payload / "images" / name, images / name)
            if signing_check:
                PKI.bundle(openssl, work, payload / "target", images, rauc, description=CHECK_DESCRIPTION,
                           compatible_suffix="-signing-check")
                verification = verify_signing_check(images / "msd-update.raucb", rauc, openssl,
                                                    ca, leaf, work)
            else:
                PKI.bundle(openssl, work, payload / "target", images, rauc)
            PKI.no_private_keys(images)
            destination.mkdir(mode=0o700)
            if signing_check:
                version = (payload / "target/usr/lib/msd/version").read_text().strip()
                (destination / "VERIFICATION.txt").write_text(
                    verification + f"commit={commit}\nupdate-number={version}\n"
                    + f"bundle-sha256={digest(images / 'msd-update.raucb')}\n"
                    + f"bundle-size-bytes={(images / 'msd-update.raucb').stat().st_size}\n")
            else:
                shutil.copyfile(images / "msd-update.raucb", destination / "msd-update.raucb")
            (destination / "COMMIT").write_text(commit + "\n")
            sums = "".join(f"{digest(path)}  {name}\n" for name, path in sorted(files(destination).items()))
            (destination / "SHA256SUMS").write_text(sums)
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan")
    scan.add_argument("directories", type=Path, nargs="+")
    build = commands.add_parser("prepare")
    build.add_argument("--base", type=Path, required=True)
    for subparser in (build, commands.add_parser("sign")):
        subparser.add_argument("--destination", type=Path, required=True)
        subparser.add_argument("--commit", required=True)
        subparser.add_argument("--ca", type=Path, default=CA)
    signing = commands.choices["sign"]
    signing.add_argument("--payload", type=Path, required=True)
    signing.add_argument("--private", type=Path, required=True)
    signing.add_argument("--certificate", type=Path, required=True)
    signing.add_argument("--expected-digest", required=True)
    signing.add_argument("--committed-release", type=Path, default=LEAF)
    signing.add_argument("--signing-check", action="store_true")
    args = parser.parse_args()
    if args.command == "scan":
        for directory in args.directories:
            if directory.exists():
                files(directory)
                PKI.no_private_keys(directory)
    elif args.command == "prepare":
        print(prepare(args.base.resolve(), args.destination.resolve(), args.commit, ca=args.ca.resolve()))
    else:
        sign(args.payload.resolve(), args.destination.resolve(), args.private.resolve(), args.certificate.resolve(),
             args.expected_digest, args.commit, ca=args.ca.resolve(), leaf=args.committed_release.resolve(),
             signing_check=args.signing_check)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"RAUC release: {error}") from error
