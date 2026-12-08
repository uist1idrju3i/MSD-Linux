#!/usr/bin/env python3
"""Measure a real RAUC streaming child in a disposable root container."""

import argparse
import errno
import hashlib
import http.server
import json
import os
from pathlib import Path
import pwd
import socketserver
import ssl
import stat
import subprocess
import sys
import tempfile
import threading


PRIVATE = ("/data/home/muromi", "/data/etc/msd-auth", "/data/rauc",
           "/run/msd-data/key")
IMMUTABLE = ("/usr/lib/rauc/ca.pem", "/usr/lib/rauc/system.conf")


def status(pid):
    return dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())


def dac():
    assert os.getuid() == os.getgid() == 201 and os.getgroups() == [201]
    results = []
    for path in PRIVATE + IMMUTABLE:
        modes = ((os.O_RDONLY,) if path in PRIVATE[:-1] else
                 (os.O_RDONLY, os.O_WRONLY) if path in PRIVATE else (os.O_WRONLY,))
        for flags in modes:
            try:
                fd = os.open(path, flags | os.O_CLOEXEC)
            except OSError as error:
                assert error.errno in (errno.EACCES, errno.EPERM, errno.EROFS), (path, error)
                results.append(dict(path=path, flags=flags, errno=error.errno))
            else:
                os.close(fd)
                raise AssertionError(f"unexpected access: {path} flags={flags}")
    for root, dirs, files in os.walk("/data"):
        for path in [root] + [str(Path(root) / name) for name in dirs + files]:
            assert not os.access(path, os.W_OK), path
    assert os.listdir("/data")
    assert Path("/data/public.txt").read_text() == "public fixture\n"
    print(json.dumps(dict(denied=results, data_listing=True, world_readable=True)))


def fixtures():
    for name in ("/data", "/data/home", "/data/etc", "/run/msd-data", "/usr/lib/rauc"):
        Path(name).mkdir(parents=True, exist_ok=True)
        os.chmod(name, 0o755)
    for name in PRIVATE[:-1]:
        Path(name).mkdir()
        os.chmod(name, 0o700)
    os.chown(PRIVATE[0], 1000, 1000)
    for name in (PRIVATE[-1],) + IMMUTABLE:
        Path(name).write_text("not a secret: access-control fixture\n")
        os.chmod(name, 0o600 if name in PRIVATE else 0o644)
    Path("/data/public.txt").write_text("public fixture\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rauc", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--dac-child", action="store_true")
    args = parser.parse_args()
    if args.dac_child:
        dac()
        return
    if os.getuid() != 0 or args.rauc is None or args.out is None:
        parser.error("requires disposable root container, --rauc and new --out")
    if not Path("/.dockerenv").is_file():
        parser.error("fixtures require a disposable Docker container")
    if any(Path(path).exists() for path in ("/data", "/run/msd-data", "/usr/lib/rauc")):
        parser.error("fixture paths must not exist")
    args.out.mkdir(parents=True, exist_ok=False)
    account = pwd.getpwnam("msd-fetch")
    assert account.pw_uid == account.pw_gid == 201
    assert account.pw_dir == "/" and account.pw_shell == "/bin/false"
    assert os.getgrouplist("msd-fetch", 201) == [201]
    shadow = dict(line.split(":", 2)[:2] for line in Path("/etc/shadow").read_text().splitlines())
    assert shadow["msd-fetch"] in ("*", "!")
    header = args.rauc.with_name("config.h")
    assert '#define STREAMING_USER "msd-fetch"' in header.read_text()
    fixtures()
    os.setgroups([0, 6])
    parent = status(os.getpid())
    assert parent["NoNewPrivs"].strip() == "0", parent
    result = subprocess.run(["setpriv", "--reuid=201", "--regid=201", "--groups=201",
                             "--no-new-privs", sys.executable, __file__, "--dac-child"],
                            text=True, capture_output=True, check=True)
    (args.out / "dac.json").write_text(result.stdout)
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="fetch-user-") as temporary:
        work = Path(temporary)
        os.chmod(work, 0o755)
        key, cert = work / "key.pem", work / "cert.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes",
                        "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True)
        os.chmod(key, 0o600)
        os.chmod(cert, 0o644)
        for name, override, expected in (("dedicated", "", 201),
                                          ("nobody-control", "sandbox-user=nobody\n", 65534)):
            received, release = threading.Event(), threading.Event()
            requests = []

            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    requests.append(dict(path=self.path, range=self.headers.get("Range"),
                                         tls=self.connection.version()))
                    received.set()
                    release.wait(20)
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"not a RAUC bundle\n")

                def log_message(self, *_args):
                    pass

            with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.minimum_version = ssl.TLSVersion.TLSv1_3
                context.load_cert_chain(cert, key)
                server.socket = context.wrap_socket(server.socket, server_side=True)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                conf = work / "system.conf"
                conf.write_text("[system]\ncompatible=fetch-test\nbootloader=noop\n"
                                f"[keyring]\npath={cert}\n[streaming]\ntls-ca={cert}\n{override}")
                environment = {k: v for k, v in os.environ.items()
                               if not k.lower().endswith("_proxy") and
                               k not in ("RAUC_TEST_NBD_SERVER", "RAUC_NBD_SERVER")}
                url = f"https://127.0.0.1:{server.server_address[1]}/bundle.raucb"
                command = [str(args.rauc.resolve()), "--conf", str(conf), "info", url]
                with (args.out / f"{name}.log").open("x") as log:
                    process = subprocess.Popen(command, env=environment, stdout=log, stderr=log)
                    try:
                        if not received.wait(15):
                            raise TimeoutError(f"no authenticated HTTPS request: {name}")
                        children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
                        assert len(children) == 1, children
                        pid = int(children[0])
                        observed = status(pid)
                        for field in ("Uid", "Gid"):
                            assert set(observed[field].split()) == {str(expected)}, observed
                        assert observed["Groups"].split() == [str(expected)], observed
                        assert observed["NoNewPrivs"].strip() == "1", observed
                        assert int(observed["CapEff"], 16) == 0, observed
                        fds = {}
                        fd_error = None
                        try:
                            for fd in Path(f"/proc/{pid}/fd").iterdir():
                                try:
                                    target = str(fd.readlink())
                                    assert not stat.S_ISBLK(fd.stat().st_mode), target
                                    fds[fd.name] = target
                                except FileNotFoundError:
                                    pass
                            assert fds["3"].startswith("socket:"), fds
                        except PermissionError as error:
                            fd_error = str(error)
                        (args.out / f"{name}.json").write_text(json.dumps(
                            dict(parent_status=parent, child_pid=pid, child_status=observed,
                                 fds=fds, fd_probe_error=fd_error, requests=requests), indent=2) + "\n")
                    finally:
                        release.set()
                        try:
                            process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                        server.shutdown()
                        thread.join(timeout=5)
                assert process.returncode != 0
                print(f"REAL_RAUC_CHILD case={name} uid={expected} groups={expected} NoNewPrivs=1 CapEff=0")
        missing = work / "missing.conf"
        missing.write_text("[system]\ncompatible=fetch-test\nbootloader=noop\n"
                           f"[keyring]\npath={cert}\n[streaming]\nsandbox-user=missing-fetch-test\n")
        result = subprocess.run([str(args.rauc.resolve()), "--conf", str(missing), "info",
                                 "https://127.0.0.1:1/bundle.raucb"], text=True, capture_output=True, timeout=15)
        (args.out / "missing-account.log").write_text(result.stdout + result.stderr)
        assert result.returncode != 0 and "not found in user database" in result.stderr
    (args.out / "binary.json").write_text(json.dumps(
        dict(sha256=hashlib.sha256(args.rauc.read_bytes()).hexdigest(),
             config_sha256=hashlib.sha256(header.read_bytes()).hexdigest(),
             version=subprocess.check_output([str(args.rauc.resolve()), "--version"], text=True).strip(),
             runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), indent=2) + "\n")
    print("FETCH_USER_REAL_CHILD_AND_DAC_PASSED=1")


if __name__ == "__main__":
    main()
