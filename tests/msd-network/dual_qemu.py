#!/usr/bin/env python3
"""Isolated preflight; never modifies package/ or the product build tree."""
import argparse
import difflib
import hashlib
import json
import os
import ipaddress
from pathlib import Path
import shutil
import socket
import socketserver
import subprocess
import threading
import time

import hwsim_qemu as hwsim
import qemu

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError("policy source drift: " + before)
    return text.replace(before, after)


def candidate(source, name):
    if name == "monitor.c":
        for before, after in (
            ('if (!wired.ready) children[0] = launch("wifi", &links[0]);',
             'children[0] = launch("wifi", &links[0]);'),
            ('(!wired.ready && children[0] < 0)', '(children[0] < 0)'),
            ('if (previous != wired.ready) {', 'if (false && previous != wired.ready) {'),
            ('result ? CHECK_DENIED : wired.ready && request.operation != CHECK_START ?\n        WIRED_READY : CHECK_ALLOWED',
             'result ? CHECK_DENIED : CHECK_ALLOWED'),
        ):
            source = replace_once(source, before, after)
    elif name == "wifi.c":
        source = replace_once(source,
            'if (policy.operation == WIRED_READY || (changed && !manager->status.wired)) {',
            'if (false && (policy.operation == WIRED_READY || (changed && !manager->status.wired))) {')
        source = replace_once(source,
            'if (policy.operation == WIFI_AVAILABLE && manager->resume && manager->profile.present) {',
            'if (manager->resume && manager->profile.present) {')
    else:
        raise ValueError("unexpected candidate source")
    return source


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.sendall(("path=wired peer=" + self.client_address[0] + "\n").encode())


class EchoServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Echo6(EchoServer):
    address_family = socket.AF_INET6


def prepare(build, fixture, out, mode, endpoint):
    source = out / "source"
    source.mkdir()
    for path in (() if mode == "product" else (ROOT / "package/msd-network").iterdir()):
        if path.is_file():
            shutil.copyfile(path, source / path.name)
    if mode == "candidate":
        diff = []
        for name in ("monitor.c", "wifi.c"):
            before = (source / name).read_text()
            after = candidate(before, name)
            (source / name).write_text(after)
            diff.extend(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                             fromfile="a/" + name, tofile="b/" + name))
        (out / "candidate.patch").write_text("".join(diff))
    cc = build / "host/bin/aarch64-linux-gcc"
    with (out / "build.log").open("x") as log:
        if mode == "candidate":
            for name, binary in (("monitor.c", "msd-monitor"), ("wifi.c", "msd-wifi")):
                hwsim.run([cc, "-Wall", "-Wextra", "-Werror", "-O2", source / name,
                           "-lcrypto", "-o", out / binary], stdout=log, stderr=subprocess.STDOUT)
        text = (HERE / "hwsim-fixture.c").read_text()
        text = replace_once(text, 'if (dhcp > 0) start_dhcp();',
                            'if (dhcp > 0) { start_dhcp(); dual_services(); }')
        text = replace_once(text, 'close(netns); nlmsg_free(msg); nl_socket_free(sock);',
                            'dual_uplink_move(ap_pid); close(netns); nlmsg_free(msg); nl_socket_free(sock);')
        (source / "dual-source.c").write_text(text)
        manage = (HERE / "hwsim-manage.h").read_text().replace(' && strstr(output, "IPv6: unavailable")', '')
        (source / "hwsim-manage.h").write_text(manage)
        shutil.copyfile(HERE / "hwsim-ra.h", source / "hwsim-ra.h")
        shutil.copyfile(HERE / "dual-fixture.c", source / "dual-fixture.c")
        hwsim.run([cc, "-Wall", "-Wextra", "-Werror", "-O2",
                   "-I" + str(build / "staging/usr/include/libnl3"), source / "dual-fixture.c",
                   "-lnl-genl-3", "-lnl-3", "-lcrypto", "-lutil", "-o", out / "helper"],
                  stdout=log, stderr=subprocess.STDOUT)
        hwsim.run([cc, "-Wall", "-Wextra", "-Werror", "-O2",
                   "-I" + str(build / "staging/usr/include/libnl3"), HERE / "dual-ps.c",
                   "-lnl-genl-3", "-lnl-3", "-o", out / "ps-read"], stdout=log, stderr=subprocess.STDOUT)
        for name, path in (("dns-query", "tests/msd-dns/query.c"), ("nts-query", "tests/msd-time/query.c")):
            hwsim.run([cc, "-Wall", "-Wextra", "-Werror", "-O2", ROOT / path, "-o", out / name],
                       stdout=log, stderr=subprocess.STDOUT)
        hwsim.run([cc, "-Wall", "-Wextra", "-Werror", "-O2", HERE / "store-interact.c", "-lutil",
                   "-o", out / "store-interact"], stdout=log, stderr=subprocess.STDOUT)
    image = out / "fixture.img"
    shutil.copyfile(fixture / "fixture.img", image)
    files = [out / name for name in ("helper", "ps-read", "dns-query", "nts-query", "store-interact")]
    (out / "endpoint").write_text(endpoint + "\n")
    files.append(out / "endpoint")
    if mode == "candidate":
        files += [out / "msd-monitor", out / "msd-wifi"]
    for path in files:
        hwsim.run(["mcopy", "-o", "-i", image, path, "::/" + path.name])
    return image


def install_product_rootfs(build, disk):
    image = build / "images/rootfs.squashfs"
    if not image.stat().st_size:
        raise ValueError("empty product rootfs")
    external = qemu.module("dual_product_image", ROOT / "board/cardputerzero/tools/bench/rauc-writer-external.py")
    partitions = external.partitions(disk)
    for number in (5, 6):
        if image.stat().st_size > partitions[number]["size"] * 512:
            raise ValueError("product rootfs exceeds partition")
    for number in (5, 6):
        with disk.open("r+b") as target, image.open("rb") as source:
            target.seek(partitions[number]["start"] * 512)
            shutil.copyfileobj(source, target)


def qmp(path, operation, arguments):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(str(path))
        stream = connection.makefile("rwb", buffering=0)
        json.loads(stream.readline())
        for number, command, params in ((1, "qmp_capabilities", {}), (2, operation, arguments)):
            stream.write((json.dumps(dict(execute=command, arguments=params, id=number)) + "\n").encode())
            while True:
                reply = json.loads(stream.readline())
                if reply.get("id") == number:
                    if "error" in reply:
                        raise ValueError(reply)
                    break


def guest_prefix(build, mode):
    prefix = (HERE / "hwsim-guest.sh").read_text().split("ap_pid=")[0]
    prefix = prefix.replace('# CHECK_INPUTS', '')
    prefix = prefix.replace('umount /run/hwsim-input',
                            'cp /run/hwsim-input/endpoint /run/hwsim/endpoint\n' +
                            'cp /run/hwsim-input/ps-read /run/hwsim-input/dns-query /run/hwsim-input/nts-query /run/hwsim/\n'
                            'chmod 755 /run/hwsim/ps-read /run/hwsim/dns-query /run/hwsim/nts-query\n' +
                            'cp /run/hwsim-input/store-interact /run/hwsim/\nchmod 755 /run/hwsim/store-interact\n' +
                            ('cp /run/hwsim-input/msd-monitor /run/hwsim-input/msd-wifi /run/hwsim/\n'
                             'chmod 755 /run/hwsim/msd-monitor /run/hwsim/msd-wifi\n'
                             if mode == "candidate" else '') + 'umount /run/hwsim-input')
    prefix = "printf 'DUAL_BOOT_SECTORS='; awk '{print $7}' /sys/class/block/mmcblk0/stat\n" + prefix
    checked = {"/usr/libexec/msd/msd-firewall": build / "target/usr/libexec/msd/msd-firewall",
               "/usr/sbin/wpa_supplicant": build / "target/usr/sbin/wpa_supplicant",
               "/usr/sbin/msd-wifi": build / "target/usr/sbin/msd-wifi",
               "/usr/libexec/msd/msd-firewall-monitor": build / "target/usr/libexec/msd/msd-firewall-monitor"}
    prefix += "\n".join(f"printf '%s  %s\\n' '{hwsim.digest(path)}' '{name}' | sha256sum -c -"
                        for name, path in checked.items()) + "\n"
    return prefix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "fixture", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--mode", choices=("control", "candidate", "product"), default="product")
    parser.add_argument("--auth", choices=("wpa2", "sae"), required=True)
    parser.add_argument("--scenario", choices=("full", "timing", "services", "dns", "dns-product", "dns-gateway",
                                               "wpa2-control"), default="full")
    parser.add_argument("--dns-phase", choices=("both", "cold", "wifi"), default="both")
    parser.add_argument("--dns-variants", nargs="+",
                        choices=("baseline", "retry", "discard", "combined", "endpoints"),
                        default=("baseline", "retry", "discard", "combined", "endpoints"))
    args = parser.parse_args()
    if args.scenario == "dns-gateway" and args.mode != "product":
        parser.error("dns-gateway requires product mode")
    control = args.scenario == "wpa2-control"
    if control and (args.mode != "product" or args.auth != "wpa2"):
        parser.error("wpa2-control requires product mode and WPA2")
    if not control and args.seed is None:
        parser.error("--seed is required")
    build, fixture, out = args.build.resolve(), args.fixture.resolve(), args.out.resolve()
    qemu.require_local_patches(build)
    if args.seed and not json.loads((args.seed.resolve().parent / "result.json").read_text())["reusable_account"]:
        raise ValueError("seed must be an explicit test-only reusable account")
    out.mkdir(parents=True, exist_ok=False)
    endpoint = socket.gethostbyname(socket.gethostname())
    if not ipaddress.ip_address(endpoint).is_private or ipaddress.ip_address(endpoint).is_loopback:
        raise ValueError("fixture requires a private container address")
    image = prepare(build, fixture, out, args.mode, endpoint)
    disk = out / "disk.img"
    seed = args.seed.resolve() if args.seed else build / "images/sdcard.img"
    hwsim.run(["cp", "--sparse=always", seed, disk])
    if args.seed and args.mode == "product":
        install_product_rootfs(build, disk)
    if not args.seed:
        with disk.open("r+b") as stream:
            stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
    servers = [EchoServer(("127.0.0.1", 18080), Echo), EchoServer((endpoint, 18080), Echo), Echo6(("::1", 18080), Echo)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    boot = qemu.module("dual_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    credentials = hwsim.serial_with_diagnostics(boot, {}).Credentials()
    credentials.pin = b"Hwsim-only-PIN-2026"
    credentials.password = b"Hwsim-only-password-2026"
    credentials.pins = [credentials.pin]
    credentials.passwords = [credentials.password]
    prefix = guest_prefix(build, args.mode)
    script = (HERE / "dual-guest.sh").read_text()
    control_paths = []
    if control:
        from wpa2_control import prepare_control
        setup, control_paths = prepare_control(build, out, image, prefix, script)
    else:
        setup = prefix + script
    commands = {"dual-setup": ("/bin/sh", "-c", setup, "dual", "setup", args.auth)}
    services = (HERE / "dual-services.sh").read_text()
    if args.scenario == "dns-gateway":
        gateway = (HERE / "dns-gateway-guest.sh").read_text()
        for action in ("watch", "ready", "collect"):
            commands["gateway-" + action] = ("/bin/sh", "-c", gateway, "gateway", action)
        for phase in ("both", "restored", "wifi", "recovered"):
            commands["gateway-" + phase] = ("/bin/sh", "-c", gateway, "gateway", "query", phase)
        for phase in ("gateway_restored", "usb_off_begin", "usb_off_end"):
            commands["gateway-event-" + phase] = ("/bin/sh", "-c", gateway, "gateway", "event", phase)
    diagnostic = (HERE / "dual-diagnostic.sh").read_text()
    if args.scenario in ("dns", "dns-product"):
        dns = (HERE / "r47-guest.sh").read_text()
        commands["r47-setup"] = ("/bin/sh", "-c", dns, "r47", "setup", str(int(time.time())))
        for variant in ("baseline", "retry", "discard", "combined", "endpoints"):
            for phase in ("cold", "wifi"):
                commands["r47-" + variant + "-" + phase] = (
                    "/bin/sh", "-c", dns, "r47", "measure", variant, phase)
        for phase, name in (("both", "cloudflare.com"), ("wifi", "www.debian.org"), ("wired", "example.org")):
            commands["r47-product-" + phase] = ("/bin/sh", "-c", dns, "r47", "product", phase, name)
    for name in ("snapshot", "tls", "restart", "v4", "v6", "steady", "debug", "upstream-unreachable"):
        commands["diagnostic-" + name] = ("/bin/sh", "-c", diagnostic, "diagnostic", name)
    for name in ("www.kernel.org", "www.debian.org", "example.net", "www.iana.org"):
        commands["resolve-" + name] = ("/bin/sh", "-c", diagnostic, "diagnostic", "query", name)
    commands["services-setup"] = ("/bin/sh", "-c", services, "services", "setup", str(int(time.time())))
    for phase, name in (("both", "example.org"), ("wifi", "www.kernel.org"), ("wired", "www.debian.org")):
        commands["services-" + phase] = ("/bin/sh", "-c", services, "services", "query", phase, name)
    for name in ("up", "probe", "link-off", "link-on", "address-off", "address-on", "gateway-off", "gateway-on",
                 "disconnect", "forget", "offline", "connect", "flush", "kill", "firewall-on", "restart", "diagnostics",
                 "save", "restore", "wrong", "audit", "lease-short", "lease-normal", "ipv6-default"):
        commands["dual-" + name] = ("/bin/sh", "-c", script, "dual", name, args.auth)
    if control:
        commands["dual-diagnostics"] = ("/bin/sh", "/run/hwsim/t68-diagnostics.sh", "diagnostics", args.auth)
    for name in ("usb-off", "usb-on"):
        if args.scenario != "timing":
            commands[name] = ("/bin/sh", "-c", (HERE / "wired-guest.sh").read_text(), "wired", name)
            continue
        route = "wifi" if name == "usb-off" else "wired"
        timed = script.split('case "$1" in')[0] + '\nswitch_start=$(awk \'{printf "%.0f", $1*1000}\' /proc/uptime)\n'
        timed += (HERE / "wired-guest.sh").read_text()
        timed += f'\nreach {name} {route} {route} "$switch_start"\n'
        commands[name] = ("/bin/sh", "-c", timed, "wired", name)
    records = []

    def inspect(session, path):
        def step(name):
            start = time.monotonic()
            offset = len(session.text)
            try:
                text = session.admin(name, timeout=700 if name.startswith("r47-") else 400)
                records.append(dict(step=name, seconds=time.monotonic() - start, status="pass"))
            except Exception:
                records.append(dict(step=name, seconds=time.monotonic() - start, status="error"))
                raise
            finally:
                (out / "steps.json").write_text(json.dumps(records, indent=2) + "\n")
                with (out / "guest.log").open("ab") as stream:
                    stream.write(session.text[offset:])
            print("DUAL_STEP", records[-1], flush=True)
            return text
        try:
            step("dual-setup")
            if control:
                return
            qmp(path, "device_add", dict(driver="usb-net", id="wired-nic", netdev="wired", mac="02:00:00:00:07:01"))
            step("dual-up")
            if args.scenario == "timing":
                for name in ("usb-off", "usb-on", "dual-address-off", "dual-address-on", "dual-flush",
                             "dual-firewall-on", "dual-restart", "dual-kill"):
                    step(name)
                return
            step("dual-ipv6-default")
            if args.scenario == "dns-gateway":
                step("services-setup")
                step("gateway-watch")
                step("gateway-ready")
                step("gateway-both")
                qmp(path, "object-add", {"qom-type": "filter-buffer", "id": "gateway-drop", "netdev": "wired",
                                         "queue": "all", "interval": 1000000000})
                step("dual-gateway-off")
                qmp(path, "object-del", {"id": "gateway-drop"})
                step("gateway-event-gateway_restored")
                step("gateway-restored")
                step("dual-gateway-on")
                step("gateway-event-usb_off_begin")
                step("usb-off")
                step("gateway-event-usb_off_end")
                step("dual-probe")
                step("gateway-wifi")
                step("gateway-ready")
                step("gateway-recovered")
                return
            if args.scenario == "dns-product":
                step("services-setup")
                step("r47-product-both")
                step("usb-off")
                step("r47-product-wifi")
                step("usb-on")
                step("dual-up")
                step("r47-product-wired")
                return
            if args.scenario == "dns":
                step("r47-setup")
                if args.dns_phase in ("both", "cold"):
                    for variant in args.dns_variants:
                        step("r47-" + variant + "-cold")
                if args.dns_phase in ("both", "wifi"):
                    step("usb-off")
                    for variant in args.dns_variants:
                        step("r47-" + variant + "-wifi")
                return
            if args.scenario == "services":
                step("diagnostic-debug")
            step("services-setup")
            time.sleep(60)
            step("services-both")
            if args.scenario == "services":
                step("diagnostic-steady")
                step("diagnostic-snapshot")
                step("usb-off")
                step("resolve-www.kernel.org")
                step("diagnostic-snapshot")
                step("resolve-www.debian.org")
                step("resolve-example.net")
                step("diagnostic-tls")
                step("diagnostic-restart")
                step("resolve-www.debian.org")
                step("diagnostic-v4")
                step("resolve-www.debian.org")
                step("resolve-www.iana.org")
                step("diagnostic-upstream-unreachable")
                step("diagnostic-v6")
                step("resolve-www.debian.org")
                step("diagnostic-snapshot")
                step("usb-on")
                step("dual-up")
                step("services-wired")
                return
            for _ in range(5):
                step("dual-link-off"); step("dual-link-on")
            if args.mode == "control":
                return
            for name in ("dual-gateway-off", "dual-gateway-on", "usb-off", "dual-probe", "services-wifi", "usb-on", "dual-up", "services-wired",
                         "dual-address-off", "dual-address-on", "dual-disconnect", "usb-off", "dual-offline",
                         "usb-on", "dual-up", "dual-connect", "dual-forget", "usb-off", "dual-offline", "usb-on", "dual-up",
                         "dual-wrong", "dual-connect", "dual-save", "dual-restart", "dual-offline", "dual-disconnect", "dual-offline",
                         "dual-lease-short", "dual-lease-normal", "dual-connect", "dual-flush", "dual-firewall-on", "dual-restart",
                         "dual-connect", "dual-kill", "dual-audit"):
                if name == "dual-gateway-off":
                    qmp(path, "object-add", {"qom-type": "filter-buffer", "id": "gateway-drop", "netdev": "wired",
                                             "queue": "all", "interval": 1000000000})
                if name == "dual-gateway-on":
                    qmp(path, "object-del", {"id": "gateway-drop"})
                step(name)
        finally:
            if args.scenario == "dns-gateway":
                step("gateway-collect")
            step("dual-diagnostics")

    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0", ROOT_DEVICE="/dev/mmcblk0p5",
               QEMU_EXTRA_APPEND="quiet", QEMU_EXTRA_ARGS=(
                   f"-device usb-hub,id=wired-hub -drive file={image},if=none,id=hwsim,format=raw,readonly=on "
                   f"-device usb-storage,drive=hwsim -netdev user,id=wired,restrict=off,ipv4=on,ipv6=on,ipv6-prefix=2001:db8:88::,ipv6-prefixlen=64 "
                   f"-netdev user,id=ap-uplink,restrict=off,ipv4=on,ipv6=on,net=10.78.0.0/24,ipv6-prefix=fec0:78::,ipv6-prefixlen=64 "
                   f"-device usb-net,netdev=ap-uplink,mac=02:00:00:00:78:01 "
                   f"-object filter-dump,id=wifi-trace,netdev=ap-uplink,file={out / 'wifi.pcap'} "
                   f"-object filter-dump,id=wired-trace,netdev=wired,file={out / 'wired.pcap'}"))
    metadata = dict(baseline=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                    mode=args.mode, auth=args.auth, scenario=args.scenario, build=str(args.build), seed=str(args.seed))
    if args.scenario == "dns":
        metadata.update(dns_phase=args.dns_phase, dns_variants=args.dns_variants)
    if control:
        env.update(QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw")
    metadata["sha256"] = {str(path.relative_to(ROOT)): hwsim.digest(path) for path in
                          [seed, build / "images/Image", build / "images/rootfs.squashfs",
                           HERE / "dual_qemu.py", HERE / "dual-guest.sh", HERE / "dual-fixture.c", HERE / "dual-ps.c",
                           HERE / "dual-services.sh", HERE / "r47-guest.sh", image, *control_paths]}
    if args.scenario == "dns-gateway":
        metadata["sha256"]["tests/msd-network/dns-gateway-guest.sh"] = hwsim.digest(HERE / "dns-gateway-guest.sh")
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    try:
        status, seconds = boot.supervise(out / "serial.log", out / "qmp.log",
            [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)],
            7200 if args.scenario == "dns" else 2400, 10, env,
            credentials=credentials, fresh=args.seed is None, inspector=inspect, login_mode="user",
            preserve_evidence=True, admin_commands=commands)
    finally:
        for item in servers:
            item.shutdown(); item.server_close()
    metadata.update(status=status, seconds=seconds, reusable_account=not control or status == 0)
    (out / "result.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(f"DUAL_QEMU status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
