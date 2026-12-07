#!/usr/bin/env python3
"""Offline ML-DSA-87 issuance and isolated development RAUC build inputs."""

import argparse
import configparser
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[3]
PRIVATE = re.compile(rb"-----BEGIN (?:EC |RSA |ENCRYPTED )?PRIVATE KEY-----")


def run(openssl, *args, data=None, interactive=False):
    return subprocess.run([str(openssl), *map(str, args)], input=data, check=True,
                          stdout=None if interactive else subprocess.PIPE,
                          stderr=None if interactive else subprocess.PIPE).stdout


def offline_location(path):
    path = path.resolve()
    for parent in (path, *path.parents):
        if parent == ROOT or (parent / ".git").exists() or ((parent / ".config").is_file()
                                                         and (parent / "host").is_dir()):
            raise ValueError("offline private keys must be outside repositories and build outputs")
    return path


def new_directory(path, offline=False):
    path = offline_location(path) if offline else path.resolve()
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    return path


def key(openssl, path, encrypted=False):
    args = ["genpkey", "-algorithm", "ML-DSA-87"]
    if encrypted:
        args += ["-aes-256-cbc"]
    run(openssl, *args, "-out", path, interactive=encrypted)
    path.chmod(0o600)


def root_ca(openssl, directory, encrypted=False):
    key(openssl, directory / "ca.key", encrypted)
    run(openssl, "req", "-new", "-x509", "-days", "3650",
        "-key", directory / "ca.key", "-out", directory / "ca.pem",
        "-subj", "/CN=MSD Linux RAUC Root",
        "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign", interactive=encrypted)
    (directory / "ca.pem").chmod(0o644)


def issue(openssl, ca, directory, interactive=False):
    key(openssl, directory / "release.key")
    certificate(openssl, ca / "ca.pem")
    run(openssl, "req", "-new", "-key", directory / "release.key",
        "-out", directory / "release.csr", "-subj", "/CN=MSD Linux RAUC Release")
    extensions = directory / "release.ext"
    extensions.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                          "extendedKeyUsage=codeSigning\nsubjectKeyIdentifier=hash\n"
                          "authorityKeyIdentifier=keyid,issuer\n")
    serial = run(openssl, "rand", "-hex", "16").decode().strip()
    run(openssl, "x509", "-req", "-days", "365", "-in", directory / "release.csr",
        "-CA", ca / "ca.pem", "-CAkey", ca / "ca.key", "-set_serial", "0x" + serial,
        "-extfile", extensions, "-out", directory / "release.pem", interactive=interactive)
    (directory / "release.pem").chmod(0o644)


def certificate(openssl, path):
    data = path.read_bytes()
    if PRIVATE.search(data) or data.count(b"-----BEGIN CERTIFICATE-----") != 1:
        raise ValueError("certificate input must contain one public certificate and no private key")
    text = run(openssl, "x509", "-in", path, "-text", "-noout")
    if (b"Public Key Algorithm: ML-DSA-87" not in text
            or not re.search(rb"Signature Algorithm: ML-DSA-87\s", text)
            or re.search(rb"Signature Algorithm: (?!ML-DSA-87\s)", text)):
        raise ValueError("RAUC certificates must use ML-DSA-87 keys and signatures; P-256 reuse is forbidden")
    return run(openssl, "x509", "-in", path, "-outform", "PEM")


def no_private_keys(directory):
    for path in directory.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as stream:
            tail = b""
            while chunk := stream.read(1024 * 1024):
                combined = tail + chunk
                match = PRIVATE.search(combined)
                if match and re.match(rb"[\r\n]+[A-Za-z0-9+/=\r\n]+-----END ", combined[match.end():]):
                    raise ValueError(f"private key in distributable tree: {path}")
                tail = combined[-16384:]


def dev_keys(directory):
    if directory.is_symlink():
        raise ValueError("development key directory must not be a symlink")
    return any(path.is_file() and PRIVATE.search(path.read_bytes()) for path in directory.rglob("*"))


def expires_soon(openssl, path, days):
    certificate(openssl, path)
    result = subprocess.run([str(openssl), "x509", "-in", str(path), "-noout",
                             "-checkend", str(days * 86400)], capture_output=True)
    if result.returncode not in (0, 1):
        result.check_returncode()
    return result.returncode == 1


def issued_by(openssl, ca, leaf):
    result = subprocess.run([str(openssl), "verify", "-CAfile", str(ca), "-no-CApath", "-no-CAstore",
                             str(leaf)], capture_output=True)
    return result.returncode == 0


def provision(openssl, base, target):
    dev = base / "msd-rauc-dev"
    ca = os.environ.get("MSD_RAUC_CA_CERT")
    signing = os.environ.get("MSD_RAUC_SIGNING_KEY")
    leaf = os.environ.get("MSD_RAUC_RELEASE_CERT")
    if bool(signing) and not leaf:
        raise ValueError("MSD_RAUC_SIGNING_KEY requires MSD_RAUC_RELEASE_CERT")
    if ca:
        if dev_keys(dev):
            raise ValueError("release build contains development RAUC private keys; use a clean output")
        origin, source = "release", Path(ca)
    else:
        if signing or leaf:
            raise ValueError("release signing inputs require MSD_RAUC_CA_CERT")
        if dev.is_symlink():
            raise ValueError("development key directory must not be a symlink")
        if not dev.exists():
            if base.is_relative_to(ROOT):
                subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", str(dev)], check=True)
            new_directory(dev)
            root_ca(openssl, dev)
            issue(openssl, dev, dev)
        for name in ("ca.key", "release.key", "ca.pem", "release.pem"):
            path = dev / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("incomplete or symlinked development PKI; use a clean output")
            if name.endswith(".key"):
                path.chmod(0o600)
        dev.chmod(0o700)
        for name in ("ca", "release"):
            certificate(openssl, dev / f"{name}.pem")
            public = run(openssl, "x509", "-in", dev / f"{name}.pem", "-pubkey", "-noout")
            derived = run(openssl, "pkey", "-in", dev / f"{name}.key", "-passin", "pass:", "-pubout")
            if public != derived:
                raise ValueError("development private key does not match ML-DSA-87 certificate; use a clean output")
        if expires_soon(openssl, dev / "ca.pem", 365 + 30):
            root_ca(openssl, dev)
            issue(openssl, dev, dev)
            print("RAUC: development CA renewed; rebuild previous development bundles")
        elif (expires_soon(openssl, dev / "release.pem", 30)
              or not issued_by(openssl, dev / "ca.pem", dev / "release.pem")):
            issue(openssl, dev, dev)
            print("RAUC: development release certificate renewed")
        origin, source = "dev", dev / "ca.pem"
    try:
        public = certificate(openssl, source)
    except ValueError as error:
        if origin == "release":
            raise ValueError("本番のML-DSA-87公開CAが未登録、または無効です。P-256との混在は拒否します") from error
        raise
    description = run(openssl, "x509", "-in", source, "-text", "-noout")
    if b"CA:TRUE" not in description or b"Certificate Sign" not in description:
        raise ValueError("trust anchor must be a CA with keyCertSign")
    if leaf:
        certificate(openssl, Path(leaf))
        if signing:
            public = run(openssl, "x509", "-in", leaf, "-pubkey", "-noout")
            private_public = run(openssl, "pkey", "-in", signing, "-passin", "pass:", "-pubout")
            if public != private_public:
                raise ValueError("RAUC release certificate and private key do not match")
            public = certificate(openssl, source)
    destination = target / "usr/lib/rauc"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "ca.pem").write_bytes(public)
    (destination / "key-origin").write_text(origin + "\n")
    (destination / "ca.pem").chmod(0o644)
    (destination / "key-origin").chmod(0o644)
    no_private_keys(target)


def host_config(directory, ca):
    path = directory / "system.conf"
    path.write_text("[system]\ncompatible=msd_cardputerzero\nbootloader=custom\n"
                    f"data-directory={directory}/data\n"
                    f"[keyring]\npath={ca}\nuse-bundle-signing-time=true\ncheck-purpose=codesign\n"
                    "[handlers]\nbootloader-custom-backend=/bin/false\n")
    return path


def bundle(openssl, base, target, images, rauc, *, description=None, compatible_suffix=""):
    origin = (target / "usr/lib/rauc/key-origin").read_text().strip()
    dev = base / "msd-rauc-dev"
    output = images / "msd-update.raucb"
    output.unlink(missing_ok=True)
    no_private_keys(images)
    if os.environ.get("MSD_RAUC_CA_CERT"):
        if origin != "release" or dev_keys(dev):
            raise ValueError("release RAUC inputs must not use development keys")
        if certificate(openssl, Path(os.environ["MSD_RAUC_CA_CERT"])) != (target / "usr/lib/rauc/ca.pem").read_bytes():
            raise ValueError("RAUC public CA differs from provisioned trust")
        signing = os.environ.get("MSD_RAUC_SIGNING_KEY")
        leaf = os.environ.get("MSD_RAUC_RELEASE_CERT")
    else:
        if origin != "dev":
            raise ValueError("RAUC origin differs from provisioned trust")
        signing, leaf = str(dev / "release.key"), str(dev / "release.pem")
    if not signing:
        print("RAUC: public-CA-only build; no signed bundle is emitted")
        return
    if not leaf:
        raise ValueError("RAUC signing requires a release certificate")
    certificate(openssl, target / "usr/lib/rauc/ca.pem")
    certificate(openssl, Path(leaf))
    public = run(openssl, "x509", "-in", leaf, "-pubkey", "-noout")
    derived = run(openssl, "pkey", "-in", signing, "-passin", "pass:", "-pubout")
    if public != derived:
        raise ValueError("RAUC signing private key does not match ML-DSA-87 certificate")
    no_private_keys(target)
    version = (target / "usr/lib/msd/version").read_text().strip()
    if not version.isdecimal():
        raise ValueError("invalid bundle version")
    config = configparser.ConfigParser()
    config.read(target / "usr/lib/rauc/system.conf")
    compatible = config["system"]["compatible"] + compatible_suffix
    with tempfile.TemporaryDirectory(prefix="msd-rauc-", dir=base) as temporary, \
            tempfile.TemporaryDirectory(prefix="msd-rauc-context-", dir="/dev/shm") as context:
        work = Path(temporary)
        content = work / "content"
        content.mkdir()
        for source, name in (("boot.vfat", "boot.img"), ("rootfs.squashfs", "rootfs.squashfs")):
            shutil.copyfile(images / source, content / name)
        no_private_keys(content)
        (content / "manifest.raucm").write_text(
            f"[update]\ncompatible={compatible}\nversion={version}\n"
            + (f"description={description}\n" if description is not None else "")
            + "[bundle]\nformat=verity\n"
            "[image.boot]\nfilename=boot.img\nadaptive=block-hash-index\n"
            "[image.rootfs]\nfilename=rootfs.squashfs\nadaptive=block-hash-index\n")
        conf = host_config(Path(context), target / "usr/lib/rauc/ca.pem")
        try:
            subprocess.run([str(rauc), "--signing-digest=sha512", f"--conf={conf}", f"--cert={leaf}", f"--key={signing}",
                            "bundle", str(content), str(output)], check=True)
            subprocess.run([str(rauc), f"--conf={conf}", "info", str(output)], check=True)
        except BaseException:
            output.unlink(missing_ok=True)
            raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openssl", default="openssl")
    commands = parser.add_subparsers(dest="command", required=True)
    root = commands.add_parser("root")
    root.add_argument("directory", type=Path)
    leaf = commands.add_parser("issue")
    leaf.add_argument("--ca", type=Path, required=True)
    leaf.add_argument("directory", type=Path)
    for name in ("provision", "bundle"):
        command = commands.add_parser(name)
        command.add_argument("--base", type=Path, required=True)
        command.add_argument("--target", type=Path, required=True)
        if name == "bundle":
            command.add_argument("--images", type=Path, required=True)
            command.add_argument("--rauc", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "root":
        root_ca(args.openssl, new_directory(args.directory, offline=True), encrypted=True)
    elif args.command == "issue":
        certificate(args.openssl, offline_location(args.ca) / "ca.pem")
        directory = new_directory(args.directory, offline=True)
        issue(args.openssl, offline_location(args.ca), directory, interactive=True)
    elif args.command == "provision":
        provision(args.openssl, args.base.resolve(), args.target.resolve())
    else:
        bundle(args.openssl, args.base.resolve(), args.target.resolve(), args.images.resolve(), args.rauc.resolve())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"RAUC PKI: {error}") from error
