#!/usr/bin/env python3
"""Probe a patched host RAUC streaming handle against OpenSSL s_server."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import socket
import subprocess
import tempfile
import time


GROUPS = "SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1"


def negotiated(log):
    matches = re.findall(r"Negotiated TLS1.3 group: ([^\n]+)|"
                         r"Peer Temp Key: (?:ECDH, )?([^,\n]+)", log)
    groups = [left or right for left, right in matches]
    groups += re.findall(r"SSL connection using TLSv[\d.]+ / [^/\n]+ / ([^ /\n]+) /", log)
    return [{"x25519": "X25519", "prime256v1": "secp256r1", "P-256": "secp256r1",
             "P-384": "secp384r1"}.get(group, group) for group in groups]


@contextmanager
def server(openssl, env, cert, key, groups, protocol, directory):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    path = directory / "server.log"
    with path.open("x") as output:
        command = [str(openssl), "s_server", "-accept", f"127.0.0.1:{port}",
                   "-cert", str(cert), "-key", str(key), "-groups", groups,
                   protocol, "-www", "-brief"]
        if protocol == "-tls1_2":
            command += ["-cipher", "ECDHE-RSA-AES256-GCM-SHA384"]
        process = subprocess.Popen(command, env=env, stdout=output, stderr=output)
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError(path.read_text())
                tables = (Path("/proc/net/tcp").read_text() +
                          Path("/proc/net/tcp6").read_text())
                if re.search(rf":{port:04X}\s+\S+\s+0A\s", tables):
                    break
                time.sleep(0.025)
            else:
                raise TimeoutError("s_server did not listen")
            yield port, path
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--openssl-conf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.host = args.host.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    openssl, rauc = (args.host / "bin" / name for name in ("openssl", "rauc"))
    policy = args.openssl_conf.read_text()
    if "DEFAULT:@SECLEVEL=2" not in policy:
        raise ValueError("requires product C1 SECLEVEL=2 configuration")
    config = args.out / "openssl.cnf"
    config.write_text(policy)
    env = dict(os.environ, OPENSSL_CONF=str(config.resolve()),
               PATH=str(args.host / "bin") + ":" + os.environ["PATH"],
               RAUC_CURL_VERBOSE="1")
    for name in list(env):
        if name.lower().endswith("_proxy") or name.lower() == "no_proxy":
            del env[name]
    versions = {name: subprocess.check_output([str(binary), option], env=env, text=True).strip()
                for name, binary, option in (("openssl", openssl, "version"),
                                              ("rauc", rauc, "--version"))}
    if "OpenSSL 3.5.10 " not in versions["openssl"] or "1.15.2" not in versions["rauc"]:
        raise ValueError(versions)
    metadata = {"versions": versions, "groups": GROUPS,
                "binary_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in (openssl, rauc)},
                "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "policy_sha256": hashlib.sha256(config.read_bytes()).hexdigest()}
    (args.out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    results = []
    with tempfile.TemporaryDirectory(prefix="rauc-tls-", dir="/dev/shm") as temporary:
        work = Path(temporary)
        cert, key = work / "cert.pem", work / "key.pem"
        subprocess.run([str(openssl), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
                        "-keyout", str(key), "-out", str(cert)],
                       env=env, check=True, capture_output=True)
        cases = [
            ("hybrid384", "SecP384r1MLKEM1024", "SecP384r1MLKEM1024", "-tls1_3"),
            ("hybrid255", "X25519MLKEM768", "X25519MLKEM768", "-tls1_3"),
            ("hybrid-order", "X25519MLKEM768:SecP384r1MLKEM1024",
             "SecP384r1MLKEM1024", "-tls1_3"),
            ("classical-order", "X25519:secp256r1:secp384r1", "secp384r1", "-tls1_3"),
            ("classical255", "X25519", "X25519", "-tls1_3"),
            ("classical256", "secp256r1", "secp256r1", "-tls1_3"),
            ("disallowed224", "secp224r1", None, "-tls1_2"),
            ("wrong-ca", "SecP384r1MLKEM1024", None, "-tls1_3"),
            ("system-only-control", "SecP384r1MLKEM1024", None, "-tls1_3"),
            ("handle-overrides-system", "SecP384r1MLKEM1024",
             "SecP384r1MLKEM1024", "-tls1_3"),
            ("weak-group-control", "secp224r1", "secp224r1", "-tls1_2"),
        ]
        for name, offered, expected, protocol in cases:
            directory = args.out / name
            directory.mkdir()
            if name in ("system-only-control", "handle-overrides-system"):
                config.write_text(policy.replace("CipherString = DEFAULT:@SECLEVEL=2",
                                                "CipherString = DEFAULT:@SECLEVEL=2\n"
                                                "Groups = secp256r1"))
            else:
                config.write_text(policy)
            conf = work / "system.conf"
            ca = "/etc/ssl/certs/ca-certificates.crt" if name == "wrong-ca" else cert
            conf.write_text("[system]\ncompatible=tls-groups\nbootloader=noop\n"
                            f"[keyring]\npath={cert}\n[streaming]\ntls-ca={ca}\n")
            with server(openssl, env, cert, key, offered, protocol, directory) as (port, log):
                url = f"https://127.0.0.1:{port}/bundle.raucb"
                if name in ("system-only-control", "weak-group-control"):
                    command = [str(openssl), "s_client", "-connect", f"127.0.0.1:{port}",
                               "-CAfile", str(cert), "-verify_return_error", protocol, "-brief"]
                    if name == "weak-group-control":
                        command += ["-groups", "secp224r1"]
                else:
                    command = [str(rauc), "--conf", str(conf), "info", url]
                result = subprocess.run(command, env=env, input="", text=True,
                                        capture_output=True, timeout=90)
                (directory / "client.log").write_text(
                    "$ " + " ".join(command) + "\n" + result.stdout + result.stderr +
                    f"\nexit={result.returncode}\n")
            groups = negotiated(log.read_text() + result.stdout + result.stderr)
            error = result.stdout + result.stderr + log.read_text()
            if expected:
                valid = expected in groups
                if "control" not in name:
                    valid = valid and result.returncode != 0 and "200" in error
            elif name == "wrong-ca":
                valid = (result.returncode != 0 and
                         ("self-signed certificate" in error.lower() or
                          "unable to get local issuer certificate" in error.lower()) and
                         "GET /bundle.raucb" not in error)
            else:
                valid = result.returncode != 0 and not groups
                valid = valid and ("no suitable" in error.lower() or
                                   "no shared" in error.lower() or
                                   "handshake failure" in error.lower())
            row = {"case": name, "server_groups": offered, "expected": expected,
                   "negotiated": groups, "exit": result.returncode, "valid": valid}
            results.append(row)
            (args.out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
            print(json.dumps(row), flush=True)
            if not valid:
                raise AssertionError(f"{name}: see {directory}")
    print(f"TLS_GROUP_CASES_PASSED={len(results)}")


if __name__ == "__main__":
    main()
