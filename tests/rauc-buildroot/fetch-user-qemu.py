#!/usr/bin/env python3
"""Check the fetch account, DAC and HTTPS isolation in a product guest."""

import argparse
from contextlib import contextmanager
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import shlex
import ssl
import subprocess
import tempfile
import threading
import time


ROOT = Path(__file__).resolve().parents[2]
SANDBOX_ERROR = ("Cannot isolate HTTPS fetch; use a local .raucb update / "
                 "HTTPS取得を隔離できません。ローカルの.raucbで更新してください")
PROBE = r'''
set -eu
id msd-fetch
awk -F: '$1=="msd-fetch" {found++; if ($3!=201 || $4!=201 || $6!="/" || $7!="/bin/false") bad=1} END {exit !(found==1 && !bad)}' /etc/passwd
awk -F: '$1=="msd-fetch" {found++; if ($2!="*" && $2!="!") bad=1} END {exit !(found==1 && !bad)}' /etc/shadow
awk '$2=="/etc/passwd" || $2=="/etc/group" {if ($4 !~ /(^|,)ro(,|$)/) bad=1; found++} END {exit !(found==2 && !bad)}' /proc/mounts
modprobe nbd
test -b /dev/nbd0
find /data -xdev -print > /run/fetch-paths
find /dev -type b -print > /run/fetch-devices
chmod 0644 /run/fetch-paths /run/fetch-devices
stat -c '%a %u %g %n' /data /data/home/muromi /data/etc/msd-auth /data/rauc /dev/mmcblk0 /dev/nbd0
su -s /bin/sh -c '
set -eu
test "$(id -u)" = 201
test "$(id -g)" = 201
test "$(id -G)" = 201
while IFS= read -r path; do test ! -w "$path" || exit 1; done < /run/fetch-paths
for path in /data/home/muromi /data/etc/msd-auth /data/rauc /proc/1/mem; do
    if (: < "$path") 2>/dev/null; then exit 1; fi
done
while IFS= read -r path; do
    test ! -r "$path" && test ! -w "$path"
    if (: < "$path") 2>/dev/null; then exit 1; fi
    if (: <> "$path") 2>/dev/null; then exit 1; fi
done < /run/fetch-devices
for path in /usr/lib/rauc/ca.pem /usr/lib/rauc/system.conf /etc/passwd /etc/group; do
    test -e "$path"
    if (: <> "$path") 2>/dev/null; then exit 1; fi
done
ls /data >/dev/null
' msd-fetch
ip link
printf 'MSD_FETCH_ACCOUNT_AND_DAC_OK\n'
'''

CHILD = r'''
set -eu
parent=$(cat /run/fetch-parent)
child=$(awk 'NF!=1 {exit 1} {print $1}' /proc/"$parent"/task/"$parent"/children)
case "$child" in ''|*[!0-9]*) exit 1 ;; esac
cat /proc/"$parent"/status
printf 'MSD_FETCH_REAL_CHILD_BEGIN\n'
cat /proc/"$child"/status
if [ "$1" = confined ]; then
    grep -Eq '^CapBnd:[[:space:]]+0000000000000000$' /proc/"$child"/status
    grep -F 'HTTPS fetch Landlock applied (ABI ' /run/fetch-rauc.log
fi
awk '
/^Uid:/ {if ($2!=201 || $3!=201 || $4!=201 || $5!=201) bad=1; found++}
/^Gid:/ {if ($2!=201 || $3!=201 || $4!=201 || $5!=201) bad=1; found++}
/^Groups:/ {if (NF!=2 || $2!=201) bad=1; found++}
/^NoNewPrivs:/ {if ($2!=1) bad=1; found++}
/^CapEff:/ {if ($2!="0000000000000000") bad=1; found++}
END {exit !(found==5 && !bad)}
' /proc/"$child"/status
ls -l /proc/"$child"/fd
for path in /proc/"$child"/fd/*; do test ! -b "$path"; done
readlink /proc/"$child"/fd/3 | grep '^socket:'
test "$(readlink /proc/"$child"/fd/0)" = /dev/null
for fd in 1 2; do
    test "$(readlink /proc/"$child"/fd/"$fd")" = /run/fetch-rauc.log
done
if [ "$1" = confined ]; then
    for path in /proc/"$child"/fd/*; do
        case "$(readlink "$path")" in
            /dev/null|/run/fetch-rauc.log|socket:*|anon_inode:\[eventfd\]) ;;
            *) exit 1 ;;
        esac
    done
fi
kill "$parent"
printf 'MSD_FETCH_REAL_CHILD_OK\n'
'''


@contextmanager
def https_fixture():
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="fetch-qemu-") as directory:
        directory = Path(directory)
        cert, key = directory / "cert.pem", directory / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes",
                        "-days", "1", "-subj", "/CN=fetch-fixture",
                        "-addext", "subjectAltName=IP:10.0.2.100",
                        "-keyout", str(key), "-out", str(cert)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        received, release = threading.Event(), threading.Event()
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(dict(path=self.path, tls=self.connection.version(),
                                     range=self.headers.get("Range")))
                received.set()
                release.wait(120)
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except OSError:
                    pass

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, cert.read_text(), received, release, requests
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join()


def require_sandbox_unavailable(text, requested):
    if (b"MSD_FETCH_SANDBOX_UNAVAILABLE\r\n" not in text
            or SANDBOX_ERROR.encode() not in text or requested):
        raise ValueError("HTTPS fetch did not fail closed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--slot", choices=("A", "B"), required=True)
    parser.add_argument("--boundary", choices=("baseline", "confined", "no-landlock"),
                        default="baseline")
    args = parser.parse_args()
    args.build = args.build.resolve()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    image = args.out / "disk.img"
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--",
                    str(args.build / "images/sdcard.img"), str(image)], check=True)
    with image.open("r+b") as stream:
        stream.truncate(1 << (image.stat().st_size - 1).bit_length())
    spec = importlib.util.spec_from_file_location("fetch_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    environment = dict(os.environ, OUTPUT_DIR=str(args.build), QEMU_COPY_IMAGE="0",
                       QEMU_EXTRA_ARGS="", QEMU_EXTRA_APPEND="quiet",
                       ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"),
                       ROOT_FSTYPE="squashfs")
    credentials = boot.serial_helpers().Credentials()
    if args.boundary == "no-landlock":
        environment["QEMU_EXTRA_APPEND"] += " lsm=capability,yama,apparmor"
    results = []

    for phase, fresh in (("fresh", True), ("restart", False)):
        with https_fixture() as (port, cert, received, release, requests):
            relay = ROOT / "board/cardputerzero/tools/bench/rauc-streaming-relay.py"
            environment.update(MSD_STREAMING_PORT=str(port), QEMU_EXTRA_ARGS=(
                "-device usb-net,netdev=fixture "
                f"-netdev user,id=fixture,restrict=on,guestfwd=tcp:10.0.2.100:443-cmd:{relay}"))
            conf = ("[system]\ncompatible=fetch-probe\nbootloader=noop\n"
                    "[keyring]\npath=/usr/lib/rauc/ca.pem\n"
                    "[streaming]\ntls-ca=/etc/ssl/certs/ca-certificates.crt\n")
            start = (PROBE + "\ndate -u -s '@" + str(int(time.time())) + "'\n"
                     "test -d /sys/class/net/usb0\n"
                     "readlink /sys/class/net/usb0/device/driver || true\n"
                     "ip link set usb0 up\nip addr replace 10.0.2.15/24 dev usb0\n"
                     "printf '%s' " + shlex.quote(cert) + " > /run/fetch-ca.pem\n"
                     "mount --bind /run/fetch-ca.pem /etc/ssl/certs/ca-certificates.crt\n"
                     "mount -o remount,bind,ro /etc/ssl/certs/ca-certificates.crt\n"
                     "printf '%s' " + shlex.quote(conf) + " > /run/fetch-system.conf\n"
                     "setsid rauc --conf=/run/fetch-system.conf info https://10.0.2.100/fixture.raucb "
                     "</dev/null >/run/fetch-rauc.log 2>&1 &\n"
                     "echo $! > /run/fetch-parent\n")
            if args.boundary == "no-landlock":
                start += ("status=0; wait \"$(cat /run/fetch-parent)\" || status=$?\n"
                          "cat /run/fetch-rauc.log\n"
                          "test \"$status\" -eq 1\n"
                          f"grep -F {shlex.quote(SANDBOX_ERROR)} /run/fetch-rauc.log\n"
                          "if grep -F 'HTTPS fetch Landlock applied' /run/fetch-rauc.log; then exit 1; fi\n"
                          "printf 'MSD_FETCH_SANDBOX_UNAVAILABLE\\n'\n")

            def inspect(session, _qmp):
                text = session.admin("fetch-start", 90)
                if b"MSD_FETCH_ACCOUNT_AND_DAC_OK\r\n" not in text:
                    raise ValueError("fetch policy marker missing")
                if args.boundary == "no-landlock":
                    require_sandbox_unavailable(text, received.is_set())
                    return
                if not received.wait(60):
                    session.admin("fetch-log", 30)
                    raise ValueError("target RAUC did not reach HTTPS server")
                text = session.admin("fetch-child", 30)
                if b"MSD_FETCH_REAL_CHILD_OK\r\n" not in text:
                    raise ValueError("real child marker missing")
                release.set()

            result, seconds = boot.supervise(
                args.out / (phase + ".log"), args.out / (phase + ".qmp"),
                [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(image)],
                900, 10, environment, credentials=credentials, fresh=fresh, inspector=inspect,
                login_mode="user", admin_commands={
                    "fetch-start": ("/bin/sh", "-c", start),
                    "fetch-child": ("/bin/sh", "-c", CHILD, "fetch-child", args.boundary),
                    "fetch-log": ("/bin/cat", "/run/fetch-rauc.log")},
                preserve_evidence=True)
            (args.out / (phase + "-https.json")).write_text(json.dumps(dict(
                certificate_sha256=hashlib.sha256(cert.encode()).hexdigest(),
                requests=requests), indent=2) + "\n")
        if result == 0 and not boot.check_boot_log(args.out / (phase + ".log"),
                                                  environment["ROOT_DEVICE"], ""):
            result = 1
        results.append(dict(phase=phase, status=result, seconds=seconds))
        (args.out / "result.json").write_text(json.dumps(dict(slot=args.slot, phases=results), indent=2) + "\n")
        print(f"FETCH_QEMU slot={args.slot} phase={phase} status={result} seconds={results[-1]['seconds']}", flush=True)
        if result:
            raise SystemExit(result)


if __name__ == "__main__":
    main()
