#!/usr/bin/env python3
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import socketserver
import ssl
import struct
import subprocess
import threading
import time

from dot_fixture import Server6, exact
from failover_fixture import answer
from qemu import ROOT, module

GUEST = r'''
set -eu
umask 077
d=/run/probe-trace
mkdir "$d"
mount -t tmpfs -o mode=0700,size=32m,exec tmpfs "$d"
mkdir "$d/input"
modprobe usb_storage
for _ in $(seq 1 30); do test ! -b /dev/sda || break; sleep 1; done
mount -t vfat -o ro /dev/sda "$d/input"
cp "$d/input/"* "$d"
umount "$d/input"
chmod 700 "$d/strace" "$d/public" "$d/local"
modprobe cdc_ether || :
for _ in $(seq 1 30); do
    ip -4 addr show usb0 | grep -q 'inet 10.0.2.' && break
    sleep 1
done
ip addr show usb0
date -u -s "@@EPOCH@"
probe() {
    name=$1; binary=$2
    shift 2
    printf 'PROBE_PHASE %s\n' "$name"
    OPENSSL_CONF=/etc/unbound/openssl.cnf "$d/strace" -ff -qq -s 0 \
        -o "$d/trace" "$d/$binary" "$@" @MODE@ 3>"$d/result"
    result=$(od -An -tu1 "$d/result")
    printf 'PROBE_RESULT %s %d\n' "$name" "$result"
    for trace in "$d"/trace.*; do
        sed -n '/^landlock_restrict_self(/,$p' "$trace"
        rm "$trace"
    done
    expected=1
    case "$name" in timeout|refused) expected=0 ;; esac
    test "$result" -eq "$expected"
}
probe public4 public security.cloudflare-dns.com 1.1.1.2 853
probe public6 public security.cloudflare-dns.com 2606:4700:4700::1112 853
probe local4 local dot.test 10.0.2.2 @PORT4@
probe local6 local dot.test fec0::2 @PORT6@
probe timeout local dot.test 10.0.2.2 @STALL@
probe refused local dot.test 10.0.2.2 1
echo PROBE_TRACE_DONE=1
'''


def endpoint(cert, key, ipv6, stall):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(cert, key)

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(8)
                with context.wrap_socket(self.request, server_side=True) as conn:
                    query = exact(conn, struct.unpack("!H", exact(conn, 2))[0])
                    if stall:
                        time.sleep(5)
                    response = answer(query, 0)
                    conn.sendall(struct.pack("!H", len(response)) + response)
            except OSError:
                pass

    if ipv6:
        return Server6(("::", 0), Handler)
    return socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)


def run(args, out, build, cert, key):
    with ExitStack() as stack:
        endpoints = [stack.enter_context(endpoint(cert, key, ipv6, stall))
                     for ipv6, stall in ((False, False), (True, False), (False, True))]
        for server in endpoints:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
        fixture = out / "fixture.img"
        with fixture.open("xb") as stream:
            stream.truncate(16 << 20)
        subprocess.run(["mformat", "-i", fixture, "::"], check=True)
        compiler = build / "host/bin/aarch64-linux-gcc"
        for binary in ("public", "local"):
            flags = [] if binary == "public" else ['-DDNS_CA_BUNDLE="/run/probe-trace/cert.pem"']
            subprocess.run([compiler, "-Wall", "-Wextra", "-Werror", "-O2", *flags,
                            Path(__file__).with_name("probe-trace.c"), "-o", out / binary,
                            "-lssl", "-lcrypto"], check=True)
        for path, name in ((args.strace, "strace"), (cert, "cert.pem"),
                           (out / "public", "public"), (out / "local", "local")):
            subprocess.run(["mcopy", "-i", fixture, path, f"::{name}"], check=True)
        source = build / "images/sdcard.img"
        image = args.work.resolve() / f"probe-trace-{args.slot}.img"
        with image.open("xb") as stream, source.open("rb") as original:
            shutil.copyfileobj(original, stream)
            stream.truncate(1 << (stream.tell() - 1).bit_length())
        boot = module("dot_trace_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")

        def inspect(session, _qmp):
            script = GUEST.replace("@EPOCH@", str(int(time.time()))).replace(
                "@MODE@", "filtered" if args.filtered else "baseline")
            for token, server in zip(("@PORT4@", "@PORT6@", "@STALL@"), endpoints):
                script = script.replace(token, str(server.server_address[1]))
            session.admin_commands["dot-probe-trace"] = ("/bin/sh", "-c", script)
            text = session.admin("dot-probe-trace", 260)
            (out / "probe.log").write_bytes(text)
            if b"PROBE_TRACE_DONE=1" not in text:
                raise ValueError("probe trace incomplete")

        env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
                   ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"),
                   QEMU_EXTRA_APPEND="quiet", QEMU_EXTRA_ARGS=(
                       "-device usb-net,netdev=probe -netdev user,id=probe,ipv4=on,ipv6=on "
                       f"-device usb-hub -drive file={fixture},if=none,id=trace,format=raw,readonly=on "
                       "-device usb-storage,drive=trace"))
        status, seconds = boot.supervise(out / "boot.log", out / "qmp",
            [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(image)],
            1200, 10, env, credentials=boot.serial_helpers().Credentials(), fresh=True,
            inspector=inspect, login_mode="user", admin_commands={}, preserve_evidence=True)
        print(f"DOT_TRACE slot={args.slot} status={status} seconds={seconds}", flush=True)
        return status


def main():
    parser = argparse.ArgumentParser()
    for option in ("build", "strace", "out", "work"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--slot", choices=("A", "B"), required=True)
    parser.add_argument("--filtered", action="store_true")
    args = parser.parse_args()
    out, build = args.out.resolve(), args.build.resolve()
    out.mkdir(parents=True)
    cert, key = out / "cert.pem", out / "fixture.key"
    try:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-keyout", key, "-out", cert, "-subj", "/CN=dot.test",
                        "-addext", "subjectAltName=DNS:dot.test"], check=True, capture_output=True)
        raise SystemExit(run(args, out, build, cert, key))
    finally:
        key.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
