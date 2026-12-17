#!/usr/bin/env python3
"""Private four-address NTS fixture; no product source or firewall changes."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import dual_qemu as dual

ROOT = dual.ROOT


def private_network(value):
    network = ipaddress.ip_network(value)
    if network.version != 4 or network.prefixlen != 24 or not any(
            network.subnet_of(ipaddress.ip_network(prefix))
            for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("require an RFC1918 /24 Docker test network")
    return network


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def docker_user():
    rootless = os.environ.get("MSD_DEV_ROOTLESS")
    if rootless is None:
        result = run("docker", "info", "--format", "{{.SecurityOptions}}", capture_output=True, text=True)
        rootless = "1" if "rootless" in result.stdout else "0"
    if rootless not in ("0", "1"):
        raise ValueError("MSD_DEV_ROOTLESS must be 0 or 1")
    return "0:0" if rootless == "1" else f"{os.getuid()}:{os.getgid()}"


def orchestrate(args):
    out = args.out.resolve()
    out.relative_to(ROOT)
    out.mkdir(parents=True, exist_ok=False)
    network = private_network(args.subnet)
    name = "msd-nts-" + out.name
    containers = []
    created = False
    try:
        run("docker", "network", "create", "--internal", "--subnet", network, name)
        created = True
        def openssl(*options):
            run(ROOT / "docker/msd-dev", "openssl",
                *(option.relative_to(ROOT) if isinstance(option, Path) else option for option in options), cwd=ROOT)
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                "-subj", "/CN=Dual-network-test-CA", "-keyout", out / "ca.key", "-out", out / "ca.pem")
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=nts0.test",
                "-addext", "subjectAltName=DNS:nts0.test,DNS:nts1.test,DNS:nts2.test,DNS:nts3.test",
                "-keyout", out / "server.key", "-out", out / "server.csr")
        openssl("x509", "-req", "-days", "2", "-in", out / "server.csr", "-CA", out / "ca.pem",
                "-CAkey", out / "ca.key", "-CAcreateserial", "-copy_extensions", "copy",
                "-out", out / "server.pem")
        common = ["--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--network", name,
                  "--user", docker_user(), "--env", "HOME=/tmp/home"]
        relative = out.relative_to(ROOT)
        for index in range(4):
            evidence = out / ("server" + str(index))
            evidence.mkdir()
            certificate = Path("/work") / relative
            (evidence / "server.conf").write_text(
                f"tos orphan 5 orphanwait 1\nnts enable\nnts mintls TLS1.3\n"
                f"nts cert {certificate}/server.pem\nnts key {certificate}/server.key\n"
                "nts cookie /evidence/nts-keys\nrestrict default nomodify\nrestrict 127.0.0.1\n"
                "disable monitor stats\nlogfile /evidence/ntpd.log\n")
            container = name + "-" + str(index)
            run("docker", "run", "-d", "--name", container, *common, "--ip", network[11 + index],
                "-v", str(ROOT) + ":/work:ro", "-v", str(evidence) + ":/evidence",
                "--entrypoint", "/work/" + str(args.ntpd.resolve().relative_to(ROOT)), "msd-dev:local",
                "-n", "-g", "-c", "/evidence/server.conf", "-p", "/evidence/ntpd.pid")
            containers.append(container)
        command = ["docker", "run", "--rm", *common, "--ip", str(network[15]),
                   "-v", str(ROOT) + ":/work", "-w", "/work", "--entrypoint", "python3", "msd-dev:local",
                   "tests/msd-network/dual_nts_qemu.py", "--inside", "--subnet", str(network), "--auth", args.auth]
        if args.holdover_config:
            command += ["--holdover-config", args.holdover_config]
        if args.holdover_startup_only:
            command += ["--holdover-startup-only"]
        if args.holdover_monitor_diagnostics:
            command += ["--holdover-monitor-diagnostics"]
        if args.holdover_control_diagnostics:
            command += ["--holdover-control-diagnostics"]
        if args.holdover_firewall_benchmark:
            command += ["--holdover-firewall-benchmark"]
        if args.holdover_product_checks:
            command += ["--holdover-product-checks"]
        for key in ("build", "fixture", "seed", "out", "ntpd"):
            command += ["--" + key, str(getattr(args, key).resolve().relative_to(ROOT))]
        run(*command)
    finally:
        for container in containers:
            subprocess.run(["docker", "rm", "-f", container], check=False)
        if created:
            subprocess.run(["docker", "network", "rm", name], check=False)


GUEST = r'''
set -eu
case "$1" in
setup)
    /etc/init.d/S47msd-time stop
    cat /etc/hosts > /run/hwsim/nts-hosts
    for index in 0 1 2 3; do echo "$2.$((11+index)) nts$index.test" >> /run/hwsim/nts-hosts; done
    chmod 644 /run/hwsim/nts-hosts
    mount --bind /run/hwsim/nts-hosts /etc/hosts
    cat /etc/ssl/certs/ca-certificates.crt /run/hwsim/ca.pem > /run/hwsim/test-roots.pem
    chmod 644 /run/hwsim/test-roots.pem
    mount --bind /run/hwsim/test-roots.pem /etc/ssl/certs/ca-certificates.crt
    sed '/^server /d' /etc/msd-time.conf > /run/hwsim/nts-client.conf
    for index in 0 1 2 3; do echo "server nts$index.test nts iburst" >> /run/hwsim/nts-client.conf; done
    chmod 644 /run/hwsim/nts-client.conf
    mount --bind /run/hwsim/nts-client.conf /etc/msd-time.conf
    mount -o remount,bind,ro /etc/msd-time.conf
    date -u -s "@$3"
    touch /run/msd-time/time-known
    /etc/init.d/S47msd-time start
    ;;
wait)
    echo "DUAL_NTS_BEGIN phase=$2"
    started=$(awk '{print int($1)}' /proc/uptime)
    i=0
    while ! /run/hwsim/nts-detail --trace > /run/hwsim/nts-status; do
        i=$((i+1))
        if test "$i" -ge 120; then cat /run/hwsim/nts-status /run/msd-time/ntp/ntpd.log; exit 1; fi
        sleep 5
    done
    cat /run/hwsim/nts-status
    grep -Eq 'nts_ke_probes_good=[1-9]' /run/hwsim/nts-status
    grep -Eq 'nts_client_recv_good=[1-9]' /run/hwsim/nts-status
    finished=$(awk '{print int($1)}' /proc/uptime)
    echo "DUAL_NTS phase=$2 status=peer-selected elapsed_s=$((finished-started))"
    ip -4 route
    cat /proc/net/udp
    /usr/libexec/msd/msd-firewall check
    ;;
hold)
    echo "DUAL_NTS_BEGIN phase=$2-hold"
    sleep 130
    status=0
    /run/hwsim/nts-detail --trace || status=$?
    echo "DUAL_NTS_SNAPSHOT phase=$2-hold query_status=$status"
    ;;
*) exit 2 ;;
esac
'''


def inside(args):
    if args.holdover_config:
        import r48_nts_qemu
        return r48_nts_qemu.inside(args)
    network = private_network(args.subnet)
    out = args.out.resolve() / "qemu"
    out.mkdir()
    build = args.build.resolve()
    dual.qemu.require_local_patches(build)
    endpoint = socket.gethostbyname(socket.gethostname())
    image = dual.prepare(build, args.fixture.resolve(), out, "candidate", endpoint)
    run("mcopy", "-i", image, args.out.resolve() / "ca.pem", "::/ca.pem")
    query = dual.replace_once((ROOT / "tests/msd-time/query.c").read_text(),
        'leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad',
        'leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad,nts_client_recv_good,nts_client_recv_bad')
    (out / "nts-detail.c").write_text(query)
    run(build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror", "-O2",
        out / "nts-detail.c", "-o", out / "nts-detail")
    run("mcopy", "-i", image, out / "nts-detail", "::/nts-detail")
    disk = out / "disk.img"
    run("cp", "--sparse=always", args.seed.resolve(), disk)
    prefix = dual.guest_prefix(build, "candidate").replace("umount /run/hwsim-input",
        "cp /run/hwsim-input/ca.pem /run/hwsim-input/nts-detail /run/hwsim/\n"
        "chmod 755 /run/hwsim/nts-detail\numount /run/hwsim-input")
    script = (dual.HERE / "dual-guest.sh").read_text()
    commands = {"setup": ("/bin/sh", "-c", prefix + script, "dual", "setup", args.auth),
                "up": ("/bin/sh", "-c", script.split('case "$1" in')[0] + "wait_address usb0; sleep 8; snapshot up"),
                "nts-setup": ("/bin/sh", "-c", GUEST, "nts", "setup", str(network.network_address).rsplit('.', 1)[0], str(int(time.time())))}
    for phase in ("both", "wifi", "wired"):
        commands[phase] = ("/bin/sh", "-c", GUEST, "nts", "wait", phase)
        commands[phase + "-hold"] = ("/bin/sh", "-c", GUEST, "nts", "hold", phase)
    for state in ("off", "on"):
        commands["usb-" + state] = ("/bin/sh", "-c", (dual.HERE / "wired-guest.sh").read_text(), "wired", "usb-" + state)
    commands["diagnostics"] = ("/bin/sh", "-c", script, "dual", "diagnostics", args.auth)
    records = []
    def inspect(session, path):
        def step(name):
            start, offset = time.time(), len(session.text)
            try:
                session.admin(name, timeout=700)
                status = "pass"
            except Exception:
                status = "error"
                raise
            finally:
                records.append(dict(step=name, seconds=time.time()-start, status=status, host_start=start))
                (out / "steps.json").write_text(json.dumps(records, indent=2))
                with (out / "guest.log").open("ab") as stream:
                    stream.write(session.text[offset:])
                print("DUAL_NTS_STEP", records[-1], flush=True)
        try:
            step("setup")
            dual.qmp(path, "device_add", dict(driver="usb-net", id="wired-nic", netdev="wired", mac="02:00:00:00:07:01"))
            step("up")
            session.admin_commands["nts-setup"] = (*commands["nts-setup"][:-1], str(int(time.time())))
            for name in ("nts-setup", "both", "usb-off", "wifi-hold", "wifi", "usb-on", "wired-hold", "wired"):
                step(name)
        finally:
            step("diagnostics")
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0", ROOT_DEVICE="/dev/mmcblk0p5",
               QEMU_EXTRA_APPEND="quiet", QEMU_EXTRA_ARGS=(
                   f"-device usb-hub,id=wired-hub -drive file={image},if=none,id=hwsim,format=raw,readonly=on "
                   "-device usb-storage,drive=hwsim -netdev user,id=wired,restrict=off,ipv4=on,ipv6=off "
                   "-netdev user,id=ap-uplink,restrict=off,net=10.78.0.0/24,ipv6=off "
                   "-device usb-net,netdev=ap-uplink,mac=02:00:00:00:78:01 "
                   f"-object filter-dump,id=wifi-trace,netdev=ap-uplink,file={out / 'wifi.pcap'} "
                   f"-object filter-dump,id=wired-trace,netdev=wired,file={out / 'wired.pcap'}"))
    boot = dual.qemu.module("dual_nts_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    credentials = dual.hwsim.serial_with_diagnostics(boot, {}).Credentials()
    credentials.pin = b"Hwsim-only-PIN-2026"
    credentials.password = b"Hwsim-only-password-2026"
    credentials.pins, credentials.passwords = [credentials.pin], [credentials.password]
    metadata = dict(mode="candidate-nts-local", auth=args.auth, subnet=str(network),
                    sha256={str(p.relative_to(ROOT)): dual.hwsim.digest(p) for p in
                            [args.ntpd.resolve(), args.out.resolve() / "ca.pem", build / "images/Image",
                             build / "images/rootfs.squashfs", Path(__file__).resolve(), image,
                             args.out.resolve() / "server.pem", out / "nts-detail", out / "nts-detail.c"]})
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2))
    status, seconds = boot.supervise(out / "serial.log", out / "qmp.log",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 2400, 10, env,
        credentials=credentials, fresh=False, inspector=inspect, login_mode="user",
        preserve_evidence=True, admin_commands=commands)
    (out / "result.json").write_text(json.dumps(dict(status=status, seconds=seconds), indent=2))
    print(f"DUAL_NTS_QEMU status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("build", "fixture", "seed", "out", "ntpd"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--auth", choices=("wpa2", "sae"), required=True)
    parser.add_argument("--subnet", default="172.30.77.0/24")
    parser.add_argument("--inside", action="store_true")
    parser.add_argument("--holdover-config", choices=("baseline", "poll4"))
    parser.add_argument("--holdover-startup-only", action="store_true")
    parser.add_argument("--holdover-monitor-diagnostics", action="store_true")
    parser.add_argument("--holdover-control-diagnostics", action="store_true")
    parser.add_argument("--holdover-firewall-benchmark", action="store_true")
    parser.add_argument("--holdover-product-checks", action="store_true")
    args = parser.parse_args()
    if args.holdover_product_checks and (
            not args.holdover_monitor_diagnostics or args.holdover_control_diagnostics or
            args.holdover_firewall_benchmark):
        parser.error("--holdover-product-checks requires monitor diagnostics alone")
    if args.holdover_startup_only and not args.holdover_config:
        parser.error("--holdover-startup-only requires --holdover-config")
    if args.holdover_monitor_diagnostics and not args.holdover_startup_only:
        parser.error("--holdover-monitor-diagnostics requires --holdover-startup-only")
    if args.holdover_control_diagnostics and not args.holdover_monitor_diagnostics:
        parser.error("--holdover-control-diagnostics requires --holdover-monitor-diagnostics")
    if args.holdover_firewall_benchmark and (
            not args.holdover_monitor_diagnostics or args.holdover_control_diagnostics):
        parser.error("--holdover-firewall-benchmark requires monitor diagnostics without control diagnostics")
    (inside if args.inside else orchestrate)(args)


if __name__ == "__main__":
    main()
