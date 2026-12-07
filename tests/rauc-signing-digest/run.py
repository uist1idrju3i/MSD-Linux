#!/usr/bin/env python3
"""Real host RAUC CMS digest controls, using disposable certificates only."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import struct
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "board/cardputerzero/patches/rauc/0002-signature-explicit-signing-digest.patch"
POLICY_PATCH = ROOT / "board/cardputerzero/patches/rauc/0003-signature-require-sha512-for-mldsa.patch"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SigningDigest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="disposable-", dir=cls.work_dir)
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.work = Path(cls.temporary.name)
        cls.rauc = cls.host / "rauc"
        cls.openssl = cls.host / "openssl"
        cls.env = dict(os.environ, OPENSSL_CONF="/dev/null")
        cls.env["PATH"] = str(cls.host) + os.pathsep + cls.env["PATH"]
        cls.serial = 0
        cls.rows = []
        cls.csv = (cls.results / "results.csv").open("x", newline="")
        cls.addClassCleanup(cls.csv.close)
        cls.writer = csv.writer(cls.csv)
        cls.writer.writerow(("run_id", "variant", "repeat", "metric", "value", "unit", "valid", "note"))
        versions = {}
        for name, executable in (("rauc", cls.rauc), ("openssl", cls.openssl),
                                 ("mksquashfs", cls.host / "mksquashfs")):
            option = {"openssl": "version", "rauc": "--version", "mksquashfs": "-version"}[name]
            versions[name] = cls.call("version-" + name, executable, option).stdout.strip()
        if "3.5.10" not in versions["openssl"] or "1.15.2" not in versions["rauc"]:
            raise AssertionError("requires OpenSSL 3.5.10 and RAUC 1.15.2")
        metadata = {
            "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "buildroot_commit": subprocess.check_output(["git", "-C", str(ROOT / "vendor/buildroot"),
                                                         "rev-parse", "HEAD"], text=True).strip(),
            "patch_sha256": sha256(PATCH), "policy_patch_sha256": sha256(POLICY_PATCH),
            "runner_sha256": sha256(Path(__file__)),
            "versions": versions, "platform": platform.platform(),
            "binary_sha256": {name: sha256(cls.host / name) for name in ("rauc", "openssl", "mksquashfs")},
            "work_dir": str(cls.work_dir),
        }
        if cls.baseline:
            metadata["baseline_rauc_sha256"] = sha256(cls.baseline)
        (cls.results / "meta.json").write_text(json.dumps(metadata, indent=2) + "\n")
        for variant, algorithm in (("mldsa87", "ML-DSA-87"), ("p256", "EC"), ("other", "ML-DSA-87")):
            cls.authority(variant, algorithm)
        cls.source = cls.work / "input"
        cls.source.mkdir()
        cls.payload = b"".join(hashlib.sha256(str(n).encode()).digest() for n in range(1024))
        cls.writer.writerow((cls.run_id, "input", 1, "payload_sha256",
                             hashlib.sha256(cls.payload).hexdigest(), "sha256", 1, "32768 bytes"))
        (cls.source / "rootfs.img").write_bytes(cls.payload)
        cls.bundles = {}
        for variant, digest in (("mldsa87", "sha512"), ("p256", None)):
            cls.bundles[variant] = cls.bundle(variant, digest, variant)

    @classmethod
    def call(cls, label, *command, reject=None):
        cls.serial += 1
        log = f"{cls.serial:03d}-{label}.log"
        started = time.monotonic()
        result = subprocess.run([str(arg) for arg in command], env=cls.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, timeout=60)
        seconds = time.monotonic() - started
        (cls.results / log).write_text("$ " + shlex.join(map(str, command)) + "\n" +
                                      result.stdout + result.stderr + f"\nexit={result.returncode}\n")
        valid = result.returncode == 0 if reject is None else (
            result.returncode != 0 and reject in result.stdout + result.stderr)
        for metric, value, unit in (("exit_code", result.returncode, "status"),
                                    ("elapsed", f"{seconds:.6f}", "seconds")):
            cls.writer.writerow((cls.run_id, label, cls.serial, metric, value, unit, int(valid), log))
        cls.csv.flush()
        if not valid:
            raise AssertionError(f"{label}: unexpected exit={result.returncode}; see {log}\n" +
                                 result.stdout + result.stderr)
        return result

    @classmethod
    def authority(cls, variant, algorithm):
        directory = cls.work / variant
        directory.mkdir()
        key_options = ["-algorithm", algorithm]
        if algorithm == "EC":
            key_options += ["-pkeyopt", "ec_paramgen_curve:P-256"]
        cls.call(variant + "-root-key", cls.openssl, "genpkey", *key_options, "-out", directory / "ca.key")
        cls.call(variant + "-root-cert", cls.openssl, "req", "-new", "-x509", "-key", directory / "ca.key",
                 "-subj", f"/CN={variant} disposable root", "-days", "2", "-out", directory / "ca.pem",
                 "-addext", "basicConstraints=critical,CA:TRUE",
                 "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        (directory / "leaf.ext").write_text("basicConstraints=critical,CA:FALSE\n"
                                            "keyUsage=critical,digitalSignature\n"
                                            "extendedKeyUsage=critical,codeSigning\n")
        for leaf in ("release", "second"):
            cls.call(variant + "-" + leaf + "-key", cls.openssl, "genpkey", *key_options,
                     "-out", directory / f"{leaf}.key")
            cls.call(variant + "-" + leaf + "-csr", cls.openssl, "req", "-new",
                     "-key", directory / f"{leaf}.key", "-subj", f"/CN={variant} {leaf}",
                     "-out", directory / f"{leaf}.csr")
            cls.call(variant + "-" + leaf + "-cert", cls.openssl, "x509", "-req",
                     "-in", directory / f"{leaf}.csr", "-CA", directory / "ca.pem",
                     "-CAkey", directory / "ca.key", "-set_serial", "2" if leaf == "release" else "3",
                     "-days", "2", "-extfile", directory / "leaf.ext", "-out", directory / f"{leaf}.pem")
        config = directory / "system.conf"
        config.write_text("[system]\ncompatible=signing-digest-host\nbootloader=noop\n"
                          "data-directory=" + str(directory / "status") + "\n"
                          "[keyring]\npath=" + str(directory / "ca.pem") + "\ncheck-purpose=codesign\n")

    @classmethod
    def signing(cls, variant, digest=None, leaf="release", executable=None):
        directory = cls.work / variant
        args = [executable or cls.rauc, f"--conf={directory / 'system.conf'}",
                f"--cert={directory / (leaf + '.pem')}", f"--key={directory / (leaf + '.key')}"]
        if digest is not None:
            args += [f"--signing-digest={digest}"]
        return args

    @classmethod
    def bundle(cls, variant, digest, label, *, reject=None, format="verity", executable=None):
        (cls.source / "manifest.raucm").write_text(
            "[update]\ncompatible=signing-digest-host\nversion=1\n"
            f"[bundle]\nformat={format}\n[image.rootfs]\nfilename=rootfs.img\n")
        output = cls.work / (label + ".raucb")
        cls.call(label + "-bundle", *cls.signing(variant, digest, executable=executable),
                 "bundle", "--mksquashfs-args=-processors 1", cls.source, output, reject=reject)
        if reject:
            if output.exists():
                raise AssertionError("rejected signing left an output bundle")
        return output

    @classmethod
    def cms(cls, bundle, label):
        data = bundle.read_bytes()
        length = struct.unpack(">Q", data[-8:])[0]
        if not 0 < length < len(data) - 8:
            raise AssertionError("invalid CMS length")
        signature = cls.results / (label + ".cms")
        signature.write_bytes(data[-length - 8:-8])
        cls.writer.writerow((cls.run_id, label, 1, "cms_size", length, "bytes", 1, signature.name))
        text = cls.call(label + "-cms", cls.openssl, "cms", "-inform", "DER", "-in", signature,
                        "-cmsout", "-print").stdout
        algorithms = re.findall(r"digestAlgorithm:\s+algorithm: (\S+)", text)
        if not algorithms:
            raise AssertionError("no CMS SignerInfo digest algorithms")
        return algorithms, text

    def verify(self, bundle, variant, label):
        config = self.work / variant / "system.conf"
        result = self.call(label + "-info", self.rauc, f"--conf={config}",
                           "info", "--output-format=json", bundle)
        self.assertEqual(json.loads(result.stdout)["compatible"], "signing-digest-host")
        target = self.work / (label + "-extracted")
        self.call(label + "-extract", self.rauc, f"--conf={config}", "extract", bundle, target)
        self.assertEqual((target / "rootfs.img").read_bytes(), self.payload)

    def test_mldsa87_sha512_bundle_info_extract(self):
        bundle = self.bundles["mldsa87"]
        self.verify(bundle, "mldsa87", "mldsa87")
        algorithms, text = self.cms(bundle, "mldsa87")
        self.assertEqual(algorithms, ["sha512"])
        self.assertIn("ML-DSA-87", text)
        for repeat in range(5):
            self.call(f"mldsa87-info-{repeat + 1}", self.rauc,
                      f"--conf={self.work / 'mldsa87/system.conf'}", "info", bundle)

    def test_p256_default_sha256_and_baseline(self):
        bundle = self.bundles["p256"]
        self.verify(bundle, "p256", "p256-default")
        self.assertEqual(self.cms(bundle, "p256-default")[0], ["sha256"])
        if self.baseline:
            original = self.bundle("p256", None, "p256-baseline", executable=self.baseline)
            self.verify(original, "p256", "p256-baseline")
            self.assertEqual(self.cms(original, "p256-baseline")[0], ["sha256"])

    def test_explicit_sha512_p256_and_detached_plain(self):
        for format in ("verity", "plain"):
            with self.subTest(format=format):
                bundle = self.bundle("p256", "sha512", "p256-" + format, format=format)
                self.verify(bundle, "p256", "p256-" + format)
                self.assertEqual(self.cms(bundle, "p256-" + format)[0], ["sha512"])

    def test_wrong_ca_rejected_by_info_and_extract(self):
        for operation in ("info", "extract"):
            args = [self.rauc, f"--conf={self.work / 'other/system.conf'}",
                    operation, self.bundles["mldsa87"]]
            if operation == "extract":
                args.append(self.work / "wrong-ca-extracted")
            self.call("wrong-ca-" + operation, *args, reject="signature verification failed")
        self.assertFalse((self.work / "wrong-ca-extracted/rootfs.img").exists())

    def test_tampered_payload_rejected(self):
        data = bytearray(self.bundles["mldsa87"].read_bytes())
        data[4096] ^= 1
        damaged = self.work / "tampered.raucb"
        damaged.write_bytes(data)
        self.call("tampered-extract", self.rauc, f"--conf={self.work / 'mldsa87/system.conf'}",
                  "extract", damaged, self.work / "tampered-extracted",
                  reject="bundle payload is corrupted")
        self.assertFalse((self.work / "tampered-extracted/rootfs.img").exists())

    def test_tampered_signature_rejected_by_info_and_extract(self):
        data = bytearray(self.bundles["mldsa87"].read_bytes())
        data[-40] ^= 1
        damaged = self.work / "tampered-signature.raucb"
        damaged.write_bytes(data)
        for operation in ("info", "extract"):
            args = [self.rauc, f"--conf={self.work / 'mldsa87/system.conf'}", operation, damaged]
            if operation == "extract":
                args.append(self.work / "tampered-signature-extracted")
            self.call("tampered-signature-" + operation, *args, reject="signature verification failed")
        self.assertFalse((self.work / "tampered-signature-extracted/rootfs.img").exists())

    def test_empty_unknown_and_unsupported_digest_do_not_fallback(self):
        for digest in ("", "not-a-digest", "shake128"):
            with self.subTest(digest=digest):
                self.bundle("p256", digest, "bad-" + (digest or "empty"),
                            reject="unknown or empty signing digest" if digest != "shake128"
                            else "failed to create signature")

    def test_append_same_digest_and_default(self):
        for variant, digest, expected in (("mldsa87", "sha512", "sha512"), ("p256", None, "sha256")):
            with self.subTest(variant=variant):
                bundle = self.work / (variant + "-appended.raucb")
                self.call(variant + "-append", *self.signing(variant, digest, "second"),
                          "resign", "--append", self.bundles[variant], bundle)
                algorithms, _ = self.cms(bundle, variant + "-appended")
                self.assertEqual(algorithms, [expected, expected])
                self.call(variant + "-appended-verify", self.openssl, "cms", "-verify",
                          "-inform", "DER", "-in", self.results / (variant + "-appended.cms"),
                          "-CAfile", self.work / variant / "ca.pem", "-purpose", "any",
                          "-out", self.work / (variant + "-appended-manifest"))

    def test_append_mismatch_empty_and_unknown_rejected(self):
        for digest in ("sha256", "", "not-a-digest"):
            with self.subTest(digest=digest):
                output = self.work / ("append-bad-" + (digest or "empty") + ".raucb")
                self.call("append-bad-" + (digest or "empty"),
                          *self.signing("mldsa87", digest, "second"), "resign", "--append",
                          self.bundles["mldsa87"], output,
                          reject="ML-DSA requires SHA-512 CMS digest" if digest == "sha256"
                          else "unknown or empty signing digest")
                self.assertFalse(output.exists())

    def test_mldsa_default_and_all_parameter_sets_require_sha512(self):
        for variant, algorithm in (("mldsa44", "ML-DSA-44"), ("mldsa65", "ML-DSA-65"),
                                   ("mldsa87-default", "ML-DSA-87")):
            self.authority(variant, algorithm)
            bundle = self.bundle(variant, None, variant)
            self.verify(bundle, variant, variant)
            self.assertEqual(self.cms(bundle, variant)[0], ["sha512"])
            self.bundle(variant, "sha256", variant + "-bad", reject="ML-DSA requires SHA-512 CMS digest")

    def test_mldsa_signing_rejects_other_digests(self):
        for digest in ("sha3-512", "shake256", "sha3-384", "sha256"):
            with self.subTest(digest=digest):
                self.bundle("mldsa87", digest, "forbidden-" + digest,
                            reject="ML-DSA requires SHA-512 CMS digest")
                output = self.work / ("forbidden-append-" + digest + ".raucb")
                self.call("forbidden-append-" + digest, *self.signing("mldsa87", digest, "second"),
                          "resign", "--append", self.bundles["mldsa87"], output,
                          reject="ML-DSA requires SHA-512 CMS digest")
                self.assertFalse(output.exists())

    def test_verified_external_cms_with_other_digests_is_rejected(self):
        self.cms(self.bundles["mldsa87"], "external-source")
        manifest = self.work / "external-manifest"
        directory = self.work / "mldsa87"
        self.call("external-manifest", self.openssl, "cms", "-verify", "-inform", "DER",
                  "-in", self.results / "external-source.cms", "-CAfile", directory / "ca.pem",
                  "-purpose", "any", "-out", manifest)
        original = self.bundles["mldsa87"].read_bytes()
        length = struct.unpack(">Q", original[-8:])[0]
        for digest in ("sha3-512", "shake256", "sha3-384", "sha256"):
            with self.subTest(digest=digest):
                cms = self.results / ("external-" + digest + ".cms")
                self.call("external-sign-" + digest, self.openssl, "cms", "-sign", "-binary",
                          "-nodetach", "-nosmimecap", "-md", digest, "-signer", directory / "release.pem",
                          "-inkey", directory / "release.key", "-in", manifest, "-outform", "DER", "-out", cms)
                self.call("external-verify-" + digest, self.openssl, "cms", "-verify", "-inform", "DER",
                          "-in", cms, "-CAfile", directory / "ca.pem", "-purpose", "any", "-out", self.work / "verified")
                bundle = self.work / ("external-" + digest + ".raucb")
                signature = cms.read_bytes()
                bundle.write_bytes(original[:-length - 8] + signature + struct.pack(">Q", len(signature)))
                self.assertEqual(self.cms(bundle, "external-" + digest)[0], [digest])
                for operation in ("info", "extract", "resign"):
                    output = self.work / ("rejected-" + digest + "-" + operation)
                    prefix = self.signing("mldsa87", "sha512") if operation == "resign" else [
                        self.rauc, f"--conf={directory / 'system.conf'}"]
                    args = [*prefix, operation, bundle]
                    if operation != "info":
                        args.append(output)
                    self.call("external-" + digest + "-" + operation, *args,
                              reject="ML-DSA requires SHA-512 CMS digest")
                    self.assertFalse(output.exists())

    def test_baseline_digest_comparison(self):
        if self.baseline is None:
            return
        if "--signing-digest" not in self.call("comparison-help", self.baseline, "bundle", "--help").stdout:
            self.skipTest("digest comparison requires a baseline with the 0002 patch")
        for digest in ("sha512", "sha3-512", "shake256", "sha3-384", "sha256"):
            bundle = self.bundle("mldsa87", digest, "comparison-" + digest, executable=self.baseline)
            self.assertEqual(self.cms(bundle, "comparison-" + digest)[0], [digest])
            for repeat in range(5):
                self.call(f"comparison-{digest}-info-{repeat + 1}", self.baseline,
                          f"--conf={self.work / 'mldsa87/system.conf'}", "info", bundle)
        for digest in ("sha512", "sha3-512", "shake256"):
            for repeat in range(5):
                result = self.call(f"speed-{digest}-{repeat + 1}", self.openssl, "speed",
                                   "-bytes", "1024", "-seconds", "1", "-evp", digest)
                line = next(line for line in result.stdout.splitlines() if line.startswith(digest + " "))
                value = float(line.split()[1].removesuffix("k")) * 1000
                self.writer.writerow((self.run_id, "speed-" + digest, repeat + 1, "throughput",
                                      value, "bytes/s", 1, "1024 bytes; OpenSSL speed"))

    def test_resign_replaces_digest_without_reuse(self):
        output = self.work / "p256-resigned.raucb"
        self.call("p256-resign", *self.signing("p256", "sha512", "second"), "resign",
                  self.bundles["p256"], output)
        self.assertEqual(self.cms(output, "p256-resigned")[0], ["sha512"])
        self.verify(output, "p256", "p256-resigned")
        rejected = self.work / "p256-append-mismatch.raucb"
        self.call("p256-append-mismatch", *self.signing("p256", "sha256"), "resign", "--append",
                  output, rejected, reject="no matching digest")
        self.assertFalse(rejected.exists())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-bin", type=Path, required=True)
    parser.add_argument("--baseline-rauc", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, default=Path(tempfile.gettempdir()))
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    SigningDigest.host = args.host_bin.resolve()
    SigningDigest.baseline = args.baseline_rauc.resolve() if args.baseline_rauc else None
    SigningDigest.results = args.output_dir.resolve()
    SigningDigest.run_id = args.run_id
    SigningDigest.work_dir = args.work_dir.resolve()
    SigningDigest.results.mkdir(parents=True, exist_ok=False)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SigningDigest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"signing-digest: tests={result.testsRun} failures={len(result.failures)} "
          f"errors={len(result.errors)} skipped={len(result.skipped)}", flush=True)
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(main())
