#!/usr/bin/env python3
"""ML-DSA-87 build custody, real CMS verification, and certificate monitoring."""

from datetime import datetime, timedelta, timezone
import csv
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
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PKI = load("pki", ROOT / "board/cardputerzero/tools/rauc-pki.py")
EXPIRY = load("expiry", ROOT / ".github/scripts/rauc-cert-expiry.py")
RELEASE_SCRIPT = ROOT / ".github/scripts/rauc-release.py"
RELEASE = load("release", RELEASE_SCRIPT)


def verify_runtime_dependencies(output, allowed):
    allowed = [Path(path).resolve() for path in allowed]
    found = False
    for line in output.splitlines():
        value = line.split("=>", 1)[-1].strip()
        if value == "not found":
            raise ValueError("unresolved runtime dependency")
        if not value.startswith("/"):
            continue
        library = Path(re.sub(r"\s+\(0x[0-9a-fA-F]+\)$", "", value)).resolve()
        if not any(library.is_relative_to(path) for path in allowed):
            raise ValueError(f"runtime dependency outside allowed directories: {value}")
        found = True
    if not found:
        raise ValueError("no runtime dependencies reported")


class Fixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.target = self.root / "target"
        self.target.mkdir()
        self.environment = mock.patch.dict(os.environ)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        for name in tuple(os.environ):
            if name.startswith("MSD_RAUC_") and name != "MSD_RAUC_HOST_BIN":
                os.environ.pop(name)

    def provision(self):
        PKI.provision("openssl", self.root, self.target)


class Build(Fixture):
    def legacy_ca(self, directory):
        PKI.run("openssl", "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt",
                "ec_paramgen_curve:P-256", "-noenc", "-subj", "/CN=Legacy fixture",
                "-keyout", directory / "ca.key", "-out", directory / "ca.pem")

    def test_legacy_development_credentials_are_rejected_without_rotation(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        self.legacy_ca(dev)
        before = {path.name: path.read_bytes() for path in dev.iterdir()}
        with self.assertRaisesRegex(ValueError, "ML-DSA-87"):
            self.provision()
        self.assertEqual(before, {path.name: path.read_bytes() for path in dev.iterdir()})

    def test_legacy_private_key_cannot_reuse_mldsa_certificates(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        PKI.run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-out", dev / "release.key")
        with self.assertRaisesRegex(ValueError, "private key does not match"):
            self.provision()

    def test_legacy_ca_signature_on_mldsa_leaf_is_rejected(self):
        self.provision()
        legacy = PKI.new_directory(self.root / "legacy")
        self.legacy_ca(legacy)
        dev = self.root / "msd-rauc-dev"
        mixed = self.root / "mixed.pem"
        PKI.run("openssl", "x509", "-req", "-in", dev / "release.csr", "-CA", legacy / "ca.pem",
                "-CAkey", legacy / "ca.key", "-set_serial", "1", "-out", mixed)
        with self.assertRaisesRegex(ValueError, "ML-DSA-87"):
            PKI.certificate("openssl", mixed)

    def rejected_bundle(self, pattern):
        images = self.root / "images"
        images.mkdir()
        output = images / "msd-update.raucb"
        output.write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, pattern):
            PKI.bundle("openssl", self.root, self.target, images, self.root / "unavailable-rauc")
        self.assertFalse(output.exists())

    def test_bundle_rejects_legacy_development_output_without_provision(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        self.legacy_ca(dev)
        PKI.run("openssl", "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-noenc", "-subj", "/CN=Legacy release", "-keyout", dev / "release.key",
                "-out", dev / "release.csr")
        PKI.run("openssl", "x509", "-req", "-in", dev / "release.csr", "-CA", dev / "ca.pem",
                "-CAkey", dev / "ca.key", "-set_serial", "1", "-extfile", dev / "release.ext",
                "-out", dev / "release.pem")
        shutil.copyfile(dev / "ca.pem", self.target / "usr/lib/rauc/ca.pem")
        self.rejected_bundle("ML-DSA-87")

    def test_bundle_rejects_legacy_leaf_without_provision(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        PKI.run("openssl", "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-noenc", "-subj", "/CN=Legacy release", "-keyout", dev / "release.key",
                "-out", dev / "release.pem")
        self.rejected_bundle("ML-DSA-87")

    def test_bundle_rejects_unmatched_private_keys_without_provision(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        key = dev / "release.key"
        original = key.read_bytes()
        for algorithm in (("ML-DSA-87",), ("EC", "-pkeyopt", "ec_paramgen_curve:P-256")):
            with self.subTest(algorithm=algorithm):
                PKI.run("openssl", "genpkey", "-algorithm", *algorithm, "-out", key)
                images = self.root / "images"
                if images.exists():
                    images.rmdir()
                self.rejected_bundle("private key does not match")
                key.write_bytes(original)

    def test_documented_output_is_ignored_before_key_generation(self):
        procedure = (ROOT / "docs/experiments/2026-11-29-rauc-pki.md").read_text().split("## 再実行", 1)[1]
        self.assertIn("O=/work/output ", procedure)
        self.assertNotIn("/work/output-rauc-backend", procedure)
        ignored = subprocess.check_output(["git", "-C", str(ROOT), "check-ignore", "--verbose",
                                           str(ROOT / "output/msd-rauc-dev")], text=True)
        self.assertTrue(ignored.startswith(".gitignore:"), ignored)

    def test_dev_keys_are_reusable_private_and_outside_target(self):
        self.provision()
        self.assertFalse((self.target / "usr/share/msd-update").exists())
        self.assertFalse((self.target / "usr/sbin/msd-update").exists())
        dev = self.root / "msd-rauc-dev"
        before = {name: (dev / name).read_bytes() for name in ("ca.key", "release.key", "ca.pem", "release.pem")}
        self.provision()
        for name, value in before.items():
            self.assertEqual((dev / name).read_bytes(), value)
            if name.endswith(".key"):
                self.assertEqual((dev / name).stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.target / "usr/lib/rauc/key-origin").read_text(), "dev\n")
        PKI.no_private_keys(self.target)
        info = PKI.run("openssl", "x509", "-in", dev / "release.pem", "-text", "-noout")
        self.assertIn(b"Digital Signature", info)
        self.assertIn(b"Code Signing", info)
        self.assertIn(b"CA:FALSE", info)
        starts = PKI.run("openssl", "x509", "-in", dev / "release.pem", "-noout", "-dates").decode().splitlines()
        import ssl
        self.assertEqual(ssl.cert_time_to_seconds(starts[1].split("=", 1)[1]) -
                         ssl.cert_time_to_seconds(starts[0].split("=", 1)[1]), 365 * 86400)

    def test_release_public_ca_never_generates_dev_keys(self):
        ca = PKI.new_directory(self.root / "offline")
        PKI.root_ca("openssl", ca)
        os.environ["MSD_RAUC_CA_CERT"] = str(ca / "ca.pem")
        self.provision()
        self.assertFalse((self.root / "msd-rauc-dev").exists())
        self.assertEqual((self.target / "usr/lib/rauc/key-origin").read_text(), "release\n")
        self.assertEqual((self.target / "usr/lib/rauc/ca.pem").read_bytes(), (ca / "ca.pem").read_bytes())

    def test_dev_release_renewal_preserves_ca(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        before = {name: (dev / name).read_bytes() for name in ("ca.key", "ca.pem")}
        for days in (0, 7):
            with self.subTest(days=days):
                short = PKI.run("openssl", "x509", "-req", "-in", dev / "release.csr", "-CA", dev / "ca.pem",
                                "-CAkey", dev / "ca.key", "-set_serial", "100", "-days", str(days),
                                "-extfile", dev / "release.ext")
                (dev / "release.pem").write_bytes(short)
                self.assertTrue(PKI.expires_soon("openssl", dev / "release.pem", 30))
                if days:
                    self.assertTrue(PKI.issued_by("openssl", dev / "ca.pem", dev / "release.pem"))
                self.provision()
                self.assertNotEqual((dev / "release.pem").read_bytes(), short)
                self.assertFalse(PKI.expires_soon("openssl", dev / "release.pem", 364))
                for name, value in before.items():
                    self.assertEqual((dev / name).read_bytes(), value)
                PKI.run("openssl", "verify", "-CAfile", dev / "ca.pem", dev / "release.pem")

    def test_dev_ca_renewal_rotates_trust_and_leaf(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        for days in (0, 7, 365):
            with self.subTest(days=days):
                before = {name: (dev / name).read_bytes() for name in ("ca.key", "release.key")}
                short = PKI.run("openssl", "x509", "-in", dev / "ca.pem", "-signkey", dev / "ca.key",
                                "-days", str(days))
                (dev / "ca.pem").write_bytes(short)
                self.provision()
                for name, value in before.items():
                    self.assertNotEqual((dev / name).read_bytes(), value)
                self.assertFalse(PKI.expires_soon("openssl", dev / "ca.pem", 365 + 30))
                self.assertFalse(PKI.expires_soon("openssl", dev / "release.pem", 364))
                self.assertEqual((self.target / "usr/lib/rauc/ca.pem").read_bytes(), (dev / "ca.pem").read_bytes())
                PKI.run("openssl", "verify", "-CAfile", dev / "ca.pem", dev / "release.pem")

    def test_interrupted_ca_renewal_reissues_old_ca_leaf(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        old_leaf = (dev / "release.pem").read_bytes()
        short = PKI.run("openssl", "x509", "-in", dev / "ca.pem", "-signkey", dev / "ca.key", "-days", "0")
        (dev / "ca.pem").write_bytes(short)
        with mock.patch.object(PKI, "issue", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.provision()
        current_ca = {name: (dev / name).read_bytes() for name in ("ca.key", "ca.pem")}
        self.assertNotEqual(current_ca["ca.pem"], short)
        self.assertEqual((dev / "release.pem").read_bytes(), old_leaf)
        self.assertFalse(PKI.expires_soon("openssl", dev / "release.pem", 30))
        self.assertFalse(PKI.issued_by("openssl", dev / "ca.pem", dev / "release.pem"))
        self.provision()
        self.assertNotEqual((dev / "release.pem").read_bytes(), old_leaf)
        for name, value in current_ca.items():
            self.assertEqual((dev / name).read_bytes(), value)
        self.assertTrue(PKI.issued_by("openssl", dev / "ca.pem", dev / "release.pem"))
        self.assertEqual((self.target / "usr/lib/rauc/ca.pem").read_bytes(), current_ca["ca.pem"])

    def test_incomplete_or_invalid_dev_pki_is_not_silently_replaced(self):
        self.provision()
        dev = self.root / "msd-rauc-dev"
        key = (dev / "ca.key").read_bytes()
        (dev / "release.pem").write_bytes(b"")
        with self.assertRaises(ValueError):
            self.provision()
        self.assertEqual((dev / "ca.key").read_bytes(), key)
        (dev / "release.key").unlink()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.provision()
        self.assertEqual((dev / "ca.key").read_bytes(), key)

    def test_release_refuses_remaining_dev_keys(self):
        self.provision()
        os.environ["MSD_RAUC_CA_CERT"] = str(self.root / "msd-rauc-dev/ca.pem")
        with self.assertRaisesRegex(ValueError, "development RAUC private keys"):
            self.provision()

    def test_private_key_in_target_rejected(self):
        self.provision()
        for name in ("ca.key", "release.key"):
            leak = self.target / "leaked.pem"
            shutil.copyfile(self.root / "msd-rauc-dev" / name, leak)
            with self.assertRaisesRegex(ValueError, "private key in distributable"):
                self.provision()
            leak.unlink()

    def test_offline_keys_cannot_be_written_under_repo_or_build(self):
        with self.assertRaises(ValueError):
            PKI.new_directory(ROOT / "output/not-created", offline=True)
        (self.root / ".config").touch()
        (self.root / "host").mkdir()
        with self.assertRaises(ValueError):
            PKI.offline_location(self.root / "private")

    def test_incomplete_and_mixed_inputs_fail_without_fallback(self):
        os.environ["MSD_RAUC_SIGNING_KEY"] = "missing"
        with self.assertRaises(ValueError):
            self.provision()

        self.assertFalse((self.root / "msd-rauc-dev").exists())
        os.environ["MSD_RAUC_RELEASE_CERT"] = "missing"
        with self.assertRaises(ValueError):
            self.provision()

    def test_explicit_missing_host_rauc_fails_instead_of_skipping(self):
        with mock.patch.dict(os.environ, {"MSD_RAUC_HOST_BIN": str(self.root / "missing-rauc")}):
            result = unittest.TestResult()
            CMS("test_valid_and_tampered_bundle").run(result)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(result.skipped, [])

    def test_public_ca_only_removes_stale_bundle_and_audits_images(self):
        ca = PKI.new_directory(self.root / "offline")
        PKI.root_ca("openssl", ca)
        os.environ["MSD_RAUC_CA_CERT"] = str(ca / "ca.pem")
        self.provision()
        images = self.root / "images"
        images.mkdir()
        (images / "msd-update.raucb").write_bytes(b"stale")
        PKI.bundle("openssl", self.root, self.target, images, Path("unavailable"))
        self.assertFalse((images / "msd-update.raucb").exists())
        shutil.copyfile(ca / "ca.key", images / "leak.pem")
        with self.assertRaisesRegex(ValueError, "private key in distributable"):
            PKI.bundle("openssl", self.root, self.target, images, Path("unavailable"))

    def test_no_time_bypass_in_product_or_build_paths(self):
        for directory in (ROOT / "board/cardputerzero", ROOT / "package/rauc"):
            for path in directory.rglob("*"):
                if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts:
                    self.assertNotIn(b"--no-check-time", path.read_bytes(), str(path))


def der_read(data, offset=0):
    tag, first = data[offset:offset + 2]
    at = offset + 2
    if first & 128:
        size = first & 127
        length = int.from_bytes(data[at:at + size], "big")
        at += size
    else:
        length = first
    end = at + length
    if tag & 32:
        value = []
        while at < end:
            child, at = der_read(data, at)
            value.append(child)
    else:
        value = data[at:end]
    return [tag, value], end


def der_write(node):
    tag, value = node
    content = b"".join(map(der_write, value)) if isinstance(value, list) else value
    size = len(content)
    length = bytes([size]) if size < 128 else bytes([128 + (size.bit_length() + 7) // 8]) + size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag]) + length + content


def signing_time(bundle, key, value):
    data = bundle.read_bytes()
    length = struct.unpack(">Q", data[-8:])[0]
    root, end = der_read(data[-length - 8:-8])
    assert end == length
    signer = root[1][1][1][0][1][-1][1][0]
    attributes = next(node for node in signer[1] if node[0] == 0xA0)
    replaced = 0
    for attribute in attributes[1]:
        for node in attribute[1][-1][1]:
            if node[0] == 0x17:
                node[1] = value.encode()
                replaced += 1
    assert replaced == 1
    signed = der_write([0x31, attributes[1]])
    message = bundle.with_suffix(".attributes")
    message.write_bytes(signed)
    signature = PKI.run("openssl", "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", message)
    next(node for node in signer[1] if node[0] == 4)[1] = signature
    cms = der_write(root)
    bundle.write_bytes(data[:-length - 8] + cms + struct.pack(">Q", len(cms)))


class CMS(Fixture):
    def setUp(self):
        super().setUp()
        self.rauc = Path(os.environ.get("MSD_RAUC_HOST_BIN", ROOT / "output/host/bin/rauc"))
        if not self.rauc.is_file():
            if "MSD_RAUC_HOST_BIN" in os.environ:
                self.fail(f"explicit host RAUC is unavailable: {self.rauc}")
            self.skipTest("host RAUC unavailable; set MSD_RAUC_HOST_BIN")
        self.provision()
        self.dev = self.root / "msd-rauc-dev"
        config = self.target / "usr/lib/rauc/system.conf"
        config.write_bytes((ROOT / "board/cardputerzero/rootfs-overlay/usr/lib/rauc/system.conf").read_bytes())
        version = self.target / "usr/lib/msd/version"
        version.parent.mkdir(parents=True)
        version.write_text("1795956173\n")
        self.images = self.root / "images"
        self.images.mkdir()
        for name in ("boot.vfat", "rootfs.squashfs"):
            (self.images / name).write_bytes(os.urandom(8192))
        PKI.bundle("openssl", self.root, self.target, self.images, self.rauc)
        self.bundle = self.images / "msd-update.raucb"
        self.config = PKI.host_config(self.root, self.dev / "ca.pem")

    def info(self, ok=True):
        result = subprocess.run([str(self.rauc), f"--conf={self.config}", "info", "--output-format=json",
                                 str(self.bundle)], capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode(errors="replace"))
        return result

    def test_valid_and_tampered_bundle(self):
        data = self.bundle.read_bytes()
        length = struct.unpack(">Q", data[-8:])[0]
        cms = PKI.run("openssl", "cms", "-cmsout", "-print", "-inform", "DER", data=data[-length - 8:-8])
        self.assertIn(b"algorithm: sha512", cms)
        self.assertNotIn(b"algorithm: sha256", cms)
        metadata = json.loads(self.info().stdout)
        boot = next(image["boot"] for image in metadata["images"] if "boot" in image)
        self.assertEqual(boot["type"], "raw")
        self.assertEqual(boot["filename"], "boot.img")
        self.assertEqual(boot["checksum"], hashlib.sha256((self.images / "boot.vfat").read_bytes()).hexdigest())
        with self.bundle.open("r+b") as stream:
            stream.seek(-30, 2)
            byte = stream.read(1)
            stream.seek(-1, 1)
            stream.write(bytes([byte[0] ^ 1]))
        self.info(ok=False)

    def test_other_ca_rejected(self):
        other = PKI.new_directory(self.root / "other")
        PKI.root_ca("openssl", other)
        self.config = PKI.host_config(self.root, other / "ca.pem")
        self.info(ok=False)

    def test_payload_tampering_rejected_by_extract(self):
        def extract(destination):
            return subprocess.run([str(self.rauc), f"--conf={self.config}", "extract",
                                   str(self.bundle), str(destination)], capture_output=True)
        valid = extract(self.root / "valid-extraction")
        self.assertEqual(valid.returncode, 0, valid.stderr.decode(errors="replace"))
        with self.bundle.open("r+b") as stream:
            stream.seek(4096)
            byte = stream.read(1)
            stream.seek(-1, 1)
            stream.write(bytes([byte[0] ^ 1]))
        invalid = extract(self.root / "invalid-extraction")
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn(b"bundle payload is corrupted", invalid.stderr.lower())

    def test_wrong_purpose_rejected(self):
        extensions = self.dev / "wrong.ext"
        extensions.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                              "extendedKeyUsage=serverAuth\n")
        PKI.run("openssl", "x509", "-req", "-in", self.dev / "release.csr", "-CA", self.dev / "ca.pem",
                "-CAkey", self.dev / "ca.key", "-set_serial", "1234", "-days", "365",
                "-extfile", extensions, "-out", self.dev / "release.pem")
        with self.assertRaises(subprocess.CalledProcessError):
            PKI.bundle("openssl", self.root, self.target, self.images, self.rauc)
        self.assertFalse(self.bundle.exists())
        self.unverified_bundle()
        self.info(ok=False)

    def unverified_bundle(self):
        content = self.root / "unverified-content"
        content.mkdir()
        for name in ("boot.vfat", "rootfs.squashfs"):
            shutil.copyfile(self.images / name, content / name)
        (content / "manifest.raucm").write_text("[update]\ncompatible=msd_cardputerzero\nversion=1\n"
                                               "[bundle]\nformat=verity\n[image.boot]\nfilename=boot.vfat\n"
                                               "[image.rootfs]\nfilename=rootfs.squashfs\n")
        self.bundle.unlink(missing_ok=True)
        subprocess.run([str(self.rauc), "--signing-digest=sha512", f"--cert={self.dev}/release.pem", f"--key={self.dev}/release.key",
                        "bundle", str(content), str(self.bundle)], check=True, capture_output=True)

    def test_expired_leaf_uses_signed_time_and_rejects_outside_interval(self):
        (self.dev / "index").touch()
        (self.dev / "serial").write_text("1000\n")
        config = self.dev / "ca.cnf"
        config.write_text(f"[ca]\ndefault_ca=issuer\n[issuer]\ndatabase={self.dev}/index\n"
                          f"new_certs_dir={self.dev}\nserial={self.dev}/serial\n"
                          f"certificate={self.dev}/ca.pem\nprivate_key={self.dev}/ca.key\n"
                          "default_md=default\npolicy=names\n[names]\ncommonName=supplied\n"
                          "[root]\nbasicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n"
                          "[leaf]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                          "extendedKeyUsage=codeSigning\n")
        PKI.run("openssl", "req", "-new", "-key", self.dev / "ca.key", "-subj", "/CN=Historic Root",
                "-out", self.dev / "root.csr")
        PKI.run("openssl", "ca", "-selfsign", "-batch", "-notext", "-config", config, "-extensions", "root",
                "-startdate", "20200101000000Z", "-enddate", "20400101000000Z",
                "-in", self.dev / "root.csr", "-out", self.dev / "historic-root.pem")
        shutil.copyfile(self.dev / "historic-root.pem", self.dev / "ca.pem")
        PKI.run("openssl", "ca", "-batch", "-notext", "-config", config, "-extensions", "leaf",
                "-startdate", "20240101000000Z", "-enddate", "20250101000000Z",
                "-in", self.dev / "release.csr", "-out", self.dev / "release.pem")
        content = self.root / "historic-content"
        content.mkdir()
        for name in ("boot.vfat", "rootfs.squashfs"):
            shutil.copyfile(self.images / name, content / name)
        (content / "manifest.raucm").write_text("[update]\ncompatible=msd_cardputerzero\nversion=1\n"
                                               "[bundle]\nformat=verity\n[image.boot]\nfilename=boot.vfat\n"
                                               "[image.rootfs]\nfilename=rootfs.squashfs\n")
        self.bundle.unlink()
        subprocess.run([str(self.rauc), "--signing-digest=sha512", f"--cert={self.dev}/release.pem", f"--key={self.dev}/release.key",
                        "bundle", str(content), str(self.bundle)], check=True, capture_output=True)
        signing_time(self.bundle, self.dev / "release.key", "240601000000Z")
        self.info()
        signing_time(self.bundle, self.dev / "release.key", "250201000000Z")
        self.info(ok=False)
        signing_time(self.bundle, self.dev / "release.key", "231201000000Z")
        self.info(ok=False)


class Release(Fixture):
    def setUp(self):
        super().setUp()
        rauc = Path(os.environ.get("MSD_RAUC_HOST_BIN", ROOT / "output/host/bin/rauc"))
        if not rauc.is_file():
            if "MSD_RAUC_HOST_BIN" in os.environ:
                self.fail("explicit host RAUC is unavailable")
            self.skipTest("host RAUC unavailable; set MSD_RAUC_HOST_BIN")
        self.credentials = PKI.new_directory(self.root / "credentials")
        PKI.root_ca("openssl", self.credentials)
        PKI.issue("openssl", self.credentials, self.credentials)
        self.ca = self.credentials / "ca.pem"
        self.certificate = self.credentials / "release.pem"
        self.private = self.credentials / "release.key"
        self.expected_leaf = self.root / "committed-release.pem"
        shutil.copyfile(self.certificate, self.expected_leaf)
        self.base = self.root / "build"
        self.base.mkdir()
        self.target = self.base / "target"
        self.target.mkdir()
        os.environ["MSD_RAUC_CA_CERT"] = str(self.ca)
        PKI.provision("openssl", self.base, self.target)
        shutil.copyfile(ROOT / "board/cardputerzero/rootfs-overlay/usr/lib/rauc/system.conf",
                        self.target / "usr/lib/rauc/system.conf")
        version = self.target / "usr/lib/msd/version"
        version.parent.mkdir(parents=True)
        version.write_bytes(subprocess.check_output(["git", "-C", str(ROOT), "show", "-s", "--format=%ct", "HEAD"]))
        (self.base / "images").mkdir()
        for name in RELEASE.IMAGES:
            (self.base / "images" / name).write_bytes(os.urandom(8192))
        self.host = self.root / "source-host"
        RELEASE.runtime(rauc.resolve().parent.parent, self.host)
        (self.host / "bin/patchelf").symlink_to(rauc.resolve().parent / "patchelf")
        (self.host / "bin/rauc").unlink()
        (self.host / "bin/rauc.real").rename(self.host / "bin/rauc")
        (self.base / "host").symlink_to(self.host)
        self.commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
        self.payload = self.root / "payload"
        prepared = self.command("prepare", "--base", self.base, "--destination", self.payload,
                                "--commit", self.commit, "--ca", self.ca)
        self.digest = prepared.stdout.decode().strip()
        self.destination = self.root / "signed"

    def command(self, *args, ok=True):
        result = subprocess.run(["python3", str(RELEASE_SCRIPT), *map(str, args)], capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode(errors="replace"))
        return result

    def sign(self, *, private=None, certificate=None, digest=None, commit=None, ok=True, signing_check=False):
        return self.command("sign", "--payload", self.payload, "--destination", self.destination,
                            "--private", private or self.private, "--certificate", certificate or self.certificate,
                            "--expected-digest", digest or self.digest, "--commit", commit or self.commit,
                            "--ca", self.ca, "--committed-release", self.expected_leaf,
                            *(["--signing-check"] if signing_check else []), ok=ok)

    def test_signing_check_verifies_actual_signer_digest_and_nonrelease_marker(self):
        self.sign(signing_check=True)
        self.assertEqual(set(RELEASE.files(self.destination)),
                         {"VERIFICATION.txt", "COMMIT", "SHA256SUMS"})
        log = (self.destination / "VERIFICATION.txt").read_text()
        expected = hashlib.sha512(PKI.run("openssl", "x509", "-in", self.expected_leaf,
                                          "-outform", "DER")).hexdigest()
        self.assertIn(f"signer-certificate-sha512={expected}\n", log)
        self.assertIn(f"registered-release-sha512={expected}\n", log)
        self.assertIn("signature=valid\n", log)
        self.assertIn("cms-digest=SHA-512\ncms-signer=ML-DSA-87\n", log)
        self.assertIn(RELEASE.CHECK_DESCRIPTION, log)
        self.assertNotIn("PRIVATE KEY", log)
        PKI.no_private_keys(self.destination)
        self.assertIn("compatible=msd_cardputerzero-signing-check\n", log)
        self.assertRegex(log, r"bundle-sha256=[0-9a-f]{64}\n")
        self.assertRegex(log, r"bundle-size-bytes=[1-9][0-9]*\n")
        bundle = self.root / "captured-test-only.raucb"
        original = RELEASE.PKI.bundle
        def capture(*args, **kwargs):
            original(*args, **kwargs)
            shutil.copyfile(args[3] / "msd-update.raucb", bundle)
        with mock.patch.object(RELEASE.PKI, "bundle", side_effect=capture):
            RELEASE.sign(self.payload, self.root / "direct-check", self.private, self.certificate,
                         self.digest, self.commit, ca=self.ca, leaf=self.expected_leaf, signing_check=True)
        conf = PKI.host_config(self.root, self.ca)
        info = json.loads(subprocess.check_output(
            [str(self.payload / "runtime/bin/rauc"), f"--conf={conf}", "info", "--output-format=json", str(bundle)]))
        product = PKI.configparser.ConfigParser()
        product.read(self.target / "usr/lib/rauc/system.conf")
        self.assertEqual(info["compatible"], product["system"]["compatible"] + "-signing-check")
        self.assertNotEqual(info["compatible"], product["system"]["compatible"])
        direct_log = (self.root / "direct-check/VERIFICATION.txt").read_text()
        self.assertIn(f"bundle-sha256={RELEASE.digest(bundle)}\n", direct_log)
        self.assertIn(f"bundle-size-bytes={bundle.stat().st_size}\n", direct_log)
        other = PKI.new_directory(self.root / "other-leaf")
        PKI.issue("openssl", self.credentials, other)
        directory = PKI.new_directory(self.root / "wrong-signer")
        with self.assertRaisesRegex(ValueError, "signer differs"):
            RELEASE.verify_signing_check(bundle, self.payload / "runtime/bin/rauc", "openssl",
                                          self.ca, other / "release.pem", directory)
        run = RELEASE.PKI.run
        for index, (old, new) in enumerate(((b"sha512", b"sha256"), (b"ML-DSA-87", b"ML-DSA-44"))):
            def altered(openssl, *args, **kwargs):
                output = run(openssl, *args, **kwargs)
                return output.replace(old, new) if args[:2] == ("cms", "-cmsout") else output
            with self.subTest(algorithm=new), mock.patch.object(RELEASE.PKI, "run", side_effect=altered):
                with self.assertRaisesRegex(ValueError, "one ML-DSA-87 signer using SHA-512"):
                    RELEASE.verify_signing_check(bundle, self.payload / "runtime/bin/rauc", "openssl",
                                                  self.ca, self.expected_leaf,
                                                  PKI.new_directory(self.root / f"algorithm-{index}"))
        data = bytearray(bundle.read_bytes())
        data[-9] ^= 1
        bundle.write_bytes(data)
        directory = PKI.new_directory(self.root / "tampered")
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            RELEASE.verify_signing_check(bundle, self.payload / "runtime/bin/rauc", "openssl",
                                          self.ca, self.expected_leaf, directory)

    def test_signing_check_rejects_empty_and_invalid_cms_trailers(self):
        bundle = self.root / "invalid.raucb"
        for index, data in enumerate((b"", b"12345678", b"payload" + bytes(8))):
            bundle.write_bytes(data)
            with self.assertRaises(ValueError):
                RELEASE.verify_signing_check(bundle, "unused", "openssl", self.ca, self.expected_leaf,
                                              PKI.new_directory(self.root / f"invalid-{index}"))

    def test_relocated_runtime_signs_only_rauc_and_verifies(self):
        self.base.rename(self.root / "hidden-build")
        self.host.rename(self.root / "hidden-host")
        self.assertFalse(self.base.exists())
        self.assertFalse(self.host.exists())
        runtime = self.payload / "runtime"
        allowed = [runtime / "lib", *(Path(name).resolve() for name in ("/lib", "/lib64", "/usr/lib", "/usr/lib64"))]
        def check_dependencies():
            for name in ("rauc.real", "mksquashfs", "openssl"):
                dependencies = subprocess.check_output(["ldd", str(runtime / "bin" / name)], text=True,
                                                      env=dict(os.environ, LD_LIBRARY_PATH=str(runtime / "lib")))
                verify_runtime_dependencies(dependencies, allowed)

        check_dependencies()
        library = runtime / "lib/libcrypto.so.3"
        saved = library.with_suffix(".saved")
        library.rename(saved)
        try:
            library.symlink_to(self.root / "hidden-host/lib/libcrypto.so.3")
            with self.assertRaisesRegex(ValueError, "outside allowed directories"):
                check_dependencies()
        finally:
            library.unlink()
            saved.rename(library)
        for path in (self.payload / "runtime/bin").iterdir():
            path.chmod(0o644)
        self.sign()
        self.assertEqual(set(RELEASE.files(self.destination)), {"msd-update.raucb", "COMMIT", "SHA256SUMS"})
        PKI.no_private_keys(self.destination)
        config = PKI.host_config(self.root, self.ca)
        info = subprocess.check_output([str(self.payload / "runtime/bin/rauc"), f"--conf={config}",
                                        "info", "--output-format=json", str(self.destination / "msd-update.raucb")])
        metadata = json.loads(info)
        self.assertEqual(metadata["compatible"], "msd_cardputerzero")
        self.assertEqual(next(row["boot"]["type"] for row in metadata["images"] if "boot" in row), "raw")

    def test_missing_empty_mismatched_key_and_certificate_are_rejected(self):
        other = PKI.new_directory(self.root / "other")
        PKI.root_ca("openssl", other)
        PKI.issue("openssl", other, other)
        empty = self.root / "empty.pem"
        empty.write_bytes(b"")
        for private in (self.root / "missing.pem", empty, other / "release.key"):
            self.sign(private=private, ok=False, signing_check=True)
            self.sign(private=private, ok=False)
            self.assertFalse(self.destination.exists())
        for certificate in (empty, other / "release.pem"):
            self.sign(certificate=certificate, ok=False, signing_check=True)
            self.sign(certificate=certificate, ok=False)
            self.assertFalse(self.destination.exists())

    def test_tampered_payload_evidence_and_commit_are_rejected(self):
        self.sign(digest="0" * 64, ok=False)
        self.sign(commit="f" * 40, ok=False)
        (self.payload / "images/boot.vfat").write_bytes(b"tampered")
        self.sign(ok=False)
        self.assertFalse(self.destination.exists())

    def test_prepare_rejects_dev_trust_and_private_material(self):
        origin = self.target / "usr/lib/rauc/key-origin"
        origin.write_text("dev\n")
        self.command("prepare", "--base", self.base, "--destination", self.root / "bad",
                     "--commit", self.commit, "--ca", self.ca, ok=False)
        origin.write_text("release\n")
        shutil.copyfile(self.private, self.target / "leak")
        self.command("prepare", "--base", self.base, "--destination", self.root / "bad",
                     "--commit", self.commit, "--ca", self.ca, ok=False)
        self.assertFalse((self.root / "bad").exists())

    def test_production_trust_rejects_development_payload(self):
        result = self.command("prepare", "--base", self.base, "--destination", self.root / "bad",
                              "--commit", self.commit, ok=False)
        self.assertIn("release trust differs from committed CA", result.stderr.decode())
        result = self.command("sign", "--payload", self.payload, "--destination", self.destination,
                              "--private", self.private, "--certificate", self.certificate,
                              "--expected-digest", self.digest, "--commit", self.commit, ok=False)
        self.assertIn("release trust differs from committed CA", result.stderr.decode())
        self.assertFalse(self.destination.exists())

    def test_runtime_rejects_unpatched_rauc_and_wrong_openssl(self):
        with mock.patch.object(RELEASE.PKI, "run", return_value=b"OpenSSL 3.5.8 "):
            with self.assertRaisesRegex(ValueError, "OpenSSL 3.5.10"):
                RELEASE.validate_tools("openssl", "rauc")
        with mock.patch.object(RELEASE.PKI, "run", side_effect=[b"OpenSSL 3.5.10 ", b"rauc 1.15.2", b"bundle help"]):
            with self.assertRaisesRegex(ValueError, "signing-digest patch"):
                RELEASE.validate_tools("openssl", "rauc")


class RuntimeDependencies(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="runtime dependencies-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.runtime = self.root / "runtime/lib"
        self.system = self.root / "system/lib"
        self.allowed = (self.runtime, self.system)

    def test_accepts_both_absolute_path_formats(self):
        output = (f"linux-vdso.so.1 (0x1)\n"
                  f"libcrypto.so.3 => {self.runtime}/libcrypto.so.3 (0x2)\n"
                  f"  {self.system}/ld-linux-x86-64.so.2 (0x3)\n")
        verify_runtime_dependencies(output, self.allowed)

    def test_rejects_original_build_paths_in_both_formats(self):
        original = self.root / "build/host/lib"
        for line in (f"libcrypto.so.3 => {original}/libcrypto.so.3 (0x1)",
                     f"  {original}/ld-linux-x86-64.so.2 (0x2)"):
            with self.subTest(line=line):
                with self.assertRaisesRegex(ValueError, "outside allowed directories"):
                    verify_runtime_dependencies(line, self.allowed)

    def test_rejects_empty_or_unresolved_dependencies(self):
        for output in ("", "linux-vdso.so.1 (0x1)\n", "libcrypto.so.3 => not found\n"):
            with self.subTest(output=output):
                with self.assertRaises(ValueError):
                    verify_runtime_dependencies(output, self.allowed)


class PublicTrust(unittest.TestCase):
    def test_committed_public_certificates_and_expiry(self):
        expected = {RELEASE.CA: "a5c4dd03c7a9b3669eee6027c866a1e46aeffd546b43e95012e10844b51c1c628a0b3d7d44cd0022ddbc03f59aa6d773f2b572f97897f000151256ee7c98f0d8",
                    RELEASE.LEAF: "346bacd3c370eae268f72083fc4c9715c7f8fa178ca5fab6e34ebe59edd28cb22ff6db4e7ddbc01b3eddeed8f09808ca3d9a6490a9b24711ff464e2d83c49d89"}
        for path, fingerprint in expected.items():
            PKI.certificate("openssl", path)
            der = PKI.run("openssl", "x509", "-in", path, "-outform", "DER")
            self.assertEqual(hashlib.sha512(der).hexdigest(), fingerprint)
        PKI.run("openssl", "verify", "-purpose", "codesign", "-CAfile", RELEASE.CA,
                "-no-CApath", "-no-CAstore", RELEASE.LEAF)
        RELEASE.registered_trust("openssl", RELEASE.CA, RELEASE.LEAF)
        with mock.patch.object(EXPIRY, "gh", side_effect=AssertionError("no GitHub calls expected")):
            now = EXPIRY.expiry(RELEASE.LEAF) - timedelta(days=31)
            self.assertIn("残り30日超", EXPIRY.monitor(RELEASE.LEAF, None, now=now))

    def test_production_trust_still_rejects_p256_and_mixed_certificates(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            legacy = directory / "legacy.pem"
            PKI.run("openssl", "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-noenc", "-subj", "/CN=Legacy fixture",
                    "-keyout", directory / "legacy.key", "-out", legacy)
            for ca, leaf in ((legacy, legacy), (legacy, RELEASE.LEAF), (RELEASE.CA, legacy)):
                with self.subTest(ca=ca, leaf=leaf), self.assertRaisesRegex(ValueError, "ML-DSA-87"):
                    RELEASE.registered_trust("openssl", ca, leaf)


class Records(unittest.TestCase):
    def test_common_schema_preserves_all_original_values(self):
        template = ROOT / ".agents/skills/experiment-record/assets/results-template.csv"
        path = ROOT / "docs/experiments/2026-11-29-rauc-pki.csv"
        with template.open() as stream:
            expected = next(csv.reader(stream))
        with path.open() as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(reader.fieldnames, expected)
            rows = list(reader)
        self.assertEqual(len(rows), 60)
        self.assertEqual(len({(row["run_id"], row["metric"]) for row in rows}), 60)
        fields = {"elapsed_seconds": ("seconds", "s"), "exit_status": ("returncode", "status"),
                  "bundle_bytes": ("bundle_bytes", "bytes")}
        original = {}
        for row in rows:
            field, unit = fields[row["metric"]]
            self.assertEqual(row["unit"], unit)
            identity = {"case": row["variant"], "run": row["repeat"], "notes": row["note"]}
            group = original.setdefault(row["run_id"], dict(identity))
            for key, value in identity.items():
                self.assertEqual(group[key], value)
            group[field] = row["value"]
        self.assertEqual(len(original), 20)
        digest = hashlib.sha256(json.dumps(list(original.values()), sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, "1db9b41281f017c3170af3e69868d730b567f1c6de5e133692f9cf4ab886ad8b")
        for row in rows:
            valid = original[row["run_id"]]["returncode"] == "0" and row["value"] != ""
            self.assertEqual(row["valid"], str(valid).lower())


class Monitor(unittest.TestCase):
    def test_mldsa_certificate_notification_and_closed_issue_deduplication(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = PKI.new_directory(Path(temporary) / "ca")
            PKI.root_ca("openssl", directory)
            PKI.issue("openssl", directory, directory)
            certificate = directory / "release.pem"
            PKI.certificate("openssl", certificate)
            now = EXPIRY.expiry(certificate) - timedelta(days=30)
            with mock.patch.object(EXPIRY, "gh", side_effect=["[]", "https://github.com/o/r/issues/1"]) as gh:
                self.assertIn("作成しました", EXPIRY.monitor(certificate, "o/r", now))
                title = gh.call_args_list[1].args[5]
            with mock.patch.object(EXPIRY, "gh", return_value=json.dumps([{"title": title, "state": "closed"}])) as gh:
                self.assertIn("重複", EXPIRY.monitor(certificate, "o/r", now))
                self.assertEqual(gh.call_count, 1)

    def test_missing_and_later_certificate_never_call_github(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(EXPIRY, "gh") as gh:
            path = Path(temporary) / "missing.pem"
            self.assertIn("省略", EXPIRY.monitor(path, None))
            path.touch()
            now = datetime(2026, 1, 1, tzinfo=timezone.utc)
            with mock.patch.object(EXPIRY, "expiry", return_value=now + timedelta(days=30, seconds=1)):
                self.assertIn("30日超", EXPIRY.monitor(path, None, now))
            gh.assert_not_called()

    def test_boundary_expired_and_closed_issue_deduplication(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "release.pem"
            path.touch()
            for remaining in (timedelta(days=30), timedelta(), timedelta(days=-1)):
                with self.subTest(remaining=remaining), \
                     mock.patch.object(EXPIRY, "expiry", return_value=now + remaining), \
                     mock.patch.object(EXPIRY, "gh", side_effect=["[]", "https://github.com/o/r/issues/1"]) as gh:
                    self.assertIn("作成しました", EXPIRY.monitor(path, "o/r", now))
                    self.assertEqual(gh.call_count, 2)
                    self.assertIn("`docs/RAUC-PKI.md`", gh.call_args.kwargs["body"])
                    title = gh.call_args_list[1].args[5]
                with mock.patch.object(EXPIRY, "expiry", return_value=now + remaining), \
                     mock.patch.object(EXPIRY, "gh", return_value=json.dumps([{"title": title, "state": "closed"}])) as gh:
                    self.assertIn("重複", EXPIRY.monitor(path, "o/r", now))
                    self.assertEqual(gh.call_count, 1)

    def test_listing_error_is_not_success(self):
        with mock.patch.object(EXPIRY, "gh", return_value="{}"):
            with self.assertRaises(ValueError):
                EXPIRY.existing("o/r", "title")

    def test_public_expiry_and_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = PKI.new_directory(Path(temporary) / "ca")
            PKI.root_ca("openssl", directory)
            self.assertGreater(EXPIRY.expiry(directory / "ca.pem"), datetime.now(timezone.utc))
            for name in ("ca.key", "empty.pem"):
                if name == "empty.pem":
                    (directory / name).touch()
                with self.assertRaises(ValueError):
                    EXPIRY.expiry(directory / name)


if __name__ == "__main__":
    unittest.main()
