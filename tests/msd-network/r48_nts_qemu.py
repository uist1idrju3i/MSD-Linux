"""R48 continuous sampling using the existing private four-server fixture."""
import json
import os
from pathlib import Path
import socket
import time

import dual_nts_qemu as nts
import t75_diagnostics as t75
import r52_fixture as r52
import r52_product_fixture as product

dual = nts.dual
HERE, ROOT = dual.HERE, dual.ROOT


def setup_script(config):
    if config not in ("baseline", "poll4"):
        raise ValueError("unknown R48 configuration")
    return dual.replace_once(nts.GUEST, "nts iburst\"",
                             "nts iburst minpoll 4 maxpoll 6\"") if config == "poll4" else nts.GUEST


def diagnostic_setup(script):
    return dual.replace_once(script, "        /etc/init.d/S45msd-network start\n        sleep 3", r"""        if test -f /run/hwsim/r48-monitor; then
            mount --bind /run/hwsim/r48-monitor /usr/libexec/msd/msd-firewall-monitor
        fi
        if /bin/sh -x /etc/init.d/S45msd-network start > /run/hwsim/r48-s45.log 2>&1; then
            cat /run/hwsim/r48-s45.log
        else
            status=$?
            printf 'R48_S45_FAILED status=%s uptime=' "$status"
            cat /proc/uptime
            cat /run/hwsim/r48-s45.log
            ps
            ls -la /run/msd-network /run/msd-network/guard
            for log in /run/msd-network/wifi.log /run/msd-network/dhcpcd.log; do
                if test -f "$log"; then
                    printf 'R48_NETWORK_LOG path=%s\n' "$log"
                    cat "$log"
                fi
            done
            /usr/libexec/msd/msd-firewall check
            dmesg | tail -n 60
            exit "$status"
        fi
        sleep 3""")


def startup_gate_script(script):
    script = dual.replace_once(script, '        /run/hwsim/helper manage "$2"\n        sleep 8',
                               '        sleep 10')
    return dual.replace_once(script, '        if /bin/sh -x /etc/init.d/S45msd-network start',
        '        printf "R51_START_SECTORS="; awk \'{print $7}\' /sys/class/block/mmcblk0/stat\n'
        '        if /bin/sh -x /etc/init.d/S45msd-network start')


def inside(args):
    network = nts.private_network(args.subnet)
    out = args.out.resolve() / "qemu"
    out.mkdir()
    build = args.build.resolve()
    dual.qemu.require_local_patches(build)
    image = dual.prepare(build, args.fixture.resolve(), out, "product",
                         socket.gethostbyname(socket.gethostname()))
    if args.holdover_control_diagnostics:
        t75.prepare(build, out, image)
    if args.holdover_firewall_benchmark:
        r52.prepare(build, out, image)
    if args.holdover_product_checks:
        product.prepare(build, out, image)
    query = (ROOT / "tests/msd-time/query.c").read_text().replace(
        "leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad",
        "leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad,nts_client_recv_good,nts_client_recv_bad")
    query = query.replace("srcadr,reach,offset,jitter,delay,hpoll,ppoll,flash",
                          "srcadr,dstadr,reach,offset,jitter,delay,hpoll,ppoll,flash,filtdisp,filtoffset,headway,timer,unreach")
    (out / "nts-detail.c").write_text(query)
    for source, name in ((out / "nts-detail.c", "nts-detail"), (HERE / "r48-clock.c", "clock-sample")):
        nts.run(build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror",
                "-O2", source, "-o", out / name)
    if args.holdover_monitor_diagnostics:
        source = ROOT / "package/msd-network/monitor.c"
        diagnostic = dual.replace_once(source.read_text(), '#include "firewall-ipc.h"',
                                      '#include "firewall-ipc.h"\n#include "r48-monitor-diag.h"')
        diagnostic = dual.replace_once(diagnostic, "    return 1;\n}\nint main",
            '    r48_log("startup-no-connect", __LINE__, 1, errno, 0);\n    return 1;\n}\nint main')
        if args.holdover_product_checks:
            diagnostic = product.monitor(diagnostic)
        if args.holdover_control_diagnostics or args.holdover_product_checks:
            diagnostic = dual.replace_once(diagnostic, '    result = request.operation == CHECK_START',
                '    r48_log("request-operation", __LINE__, request.operation, 0, 0);\n'
                '    result = request.operation == CHECK_START')
        (out / "monitor-diag.c").write_text(diagnostic)
        nts.run(build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror", "-O2",
                "-I" + str(source.parent), "-I" + str(HERE), out / "monitor-diag.c", "-o", out / "r48-monitor")
        nts.run("mcopy", "-i", image, out / "r48-monitor", "::/r48-monitor")
    for source, name in ((args.out.resolve() / "ca.pem", "ca.pem"),
                         (out / "nts-detail", "nts-detail"),
                         (out / "clock-sample", "clock-sample"),
                         (HERE / "wired-guest.sh", "r48-unplug")):
        nts.run("mcopy", "-i", image, source, "::/" + name)
    disk = out / "disk.img"
    nts.run("cp", "--sparse=always", args.seed.resolve(), disk)
    dual.install_product_rootfs(build, disk)
    prefix = dual.guest_prefix(build, "product").replace(
        "umount /run/hwsim-input",
        "if test -f /run/hwsim-input/r48-monitor; then cp /run/hwsim-input/r48-monitor /run/hwsim/; chmod 755 /run/hwsim/r48-monitor; fi\n"
        "if test -f /run/hwsim-input/t75-wifi; then cp /run/hwsim-input/t75-wifi /run/hwsim/; fi\n"
        "for file in /run/hwsim-input/r52-*; do if test -f \"$file\"; then cp \"$file\" /run/hwsim/; fi; done\n"
        "cp /run/hwsim-input/ca.pem /run/hwsim-input/nts-detail /run/hwsim/\n"
        "cp /run/hwsim-input/clock-sample /run/hwsim-input/r48-unplug /run/hwsim/\n"
        "chmod 755 /run/hwsim/nts-detail /run/hwsim/clock-sample\numount /run/hwsim-input")
    script = diagnostic_setup((HERE / "dual-guest.sh").read_text())
    if args.holdover_product_checks:
        script = product.guest_script(script)
    elif args.holdover_firewall_benchmark:
        script = r52.guest_script(script)
    elif args.holdover_control_diagnostics:
        script = t75.guest_script(script)
    elif args.holdover_startup_only:
        script = startup_gate_script(script)
    script = dual.replace_once(script, "/run/hwsim/ap.log; do",
                               "/run/hwsim/ap.log /run/hwsim/r48-monitor.log /run/hwsim/t75-wifi.log /run/hwsim/r52-stage.log; do")
    reference = str(network[11])
    guest = (HERE / "r48-nts-guest.sh").read_text()
    commands = {
        "setup": ("/bin/sh", "-c", prefix + script, "dual", "setup", args.auth),
        "up": ("/bin/sh", "-c", script.split('case "$1" in')[0] + "wait_address usb0; sleep 8; snapshot up"),
        "nts-setup": ("/bin/sh", "-c", setup_script(args.holdover_config), "nts", "setup",
                      str(network.network_address).rsplit(".", 1)[0], str(int(time.time()))),
        "initial": ("/bin/sh", "-c", guest, "r48", "initial", reference),
        "cut": ("/bin/sh", "-c", guest, "r48", "cut", reference),
        "diagnostics": ("/bin/sh", "-c", script, "dual", "diagnostics", args.auth)}

    if args.holdover_firewall_benchmark:
        commands["r52-faults"] = ("/bin/sh", "-c", r52.faults())
    if args.holdover_product_checks:
        commands["r52-faults"] = ("/bin/sh", "-c", product.faults())

    def inspect(session, path):
        def step(name):
            offset = len(session.text)
            try:
                session.admin(name, timeout=1100)
            finally:
                with (out / "guest.log").open("ab") as f:
                    f.write(session.text[offset:])
        try:
            step("setup")
            if args.holdover_firewall_benchmark or args.holdover_product_checks:
                step("r52-faults")
            if args.holdover_startup_only:
                return
            dual.qmp(path, "device_add", dict(driver="usb-net", id="wired-nic", netdev="wired", mac="02:00:00:00:07:01"))
            step("up")
            session.admin_commands["nts-setup"] = (*commands["nts-setup"][:-1], str(int(time.time())))
            for name in ("nts-setup", "initial", "cut"):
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
    boot = dual.qemu.module("r48_boot", ROOT / "board/cardputerzero/qemu/boot-test.py")
    credentials = dual.hwsim.serial_with_diagnostics(boot, {}).Credentials()
    credentials.pin, credentials.password = b"Hwsim-only-PIN-2026", b"Hwsim-only-password-2026"
    credentials.pins, credentials.passwords = [credentials.pin], [credentials.password]
    paths = [args.seed.resolve(), args.ntpd.resolve(), build / "images/Image",
             build / "images/rootfs.squashfs", image, Path(__file__).resolve(),
             HERE / "r48-nts-guest.sh", HERE / "r48-clock.c", out / "nts-detail.c",
             args.out.resolve() / "ca.pem", args.out.resolve() / "server.pem",
             ROOT / "tests/msd-network/dual_nts_qemu.py"]
    if args.holdover_control_diagnostics:
        paths += [out / "t75-wifi.c", out / "t75-wifi", out / "helper",
                  out / "source/hwsim-manage.h", HERE / "t75_diagnostics.py", HERE / "t75-diag.h"]
    if args.holdover_monitor_diagnostics:
        paths += [ROOT / "package/msd-network/monitor.c", HERE / "r48-monitor-diag.h",
                  out / "monitor-diag.c", out / "r48-monitor"]
    if args.holdover_firewall_benchmark:
        paths += [HERE / name for name in ("r52_fixture.py", "r52-check.c", "r52-policy.h", "r52-bench.c")]
        paths += [r52.FIREWALL, r52.FIREWALL.with_name("firewall-policy.awk")]
        paths += [out / name for name in ("r52-original", "r52-staged", "r52-candidate", "r52-bench")]
    if args.holdover_product_checks:
        paths += [HERE / "r52_product_fixture.py", HERE / "r52-bench.c",
                  out / "r52-product-bench.c", out / "r52-product-bench",
                  ROOT / "package/msd-network/firewall.c", ROOT / "package/msd-network/firewall-policy.h",
                  build / "target/usr/libexec/msd/msd-firewall",
                  build / "target/usr/lib/libnftables.so.1"]
    (out / "metadata.json").write_text(json.dumps(dict(
        config=args.holdover_config, startup_only=args.holdover_startup_only,
        auth=args.auth, subnet=str(network),
        sha256={str(p.relative_to(ROOT)): dual.hwsim.digest(p) for p in paths}), indent=2) + "\n")
    status, seconds = boot.supervise(out / "serial.log", out / "qmp.log",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 2400, 10, env,
        credentials=credentials, fresh=False, inspector=inspect, login_mode="user",
        preserve_evidence=True, admin_commands=commands)
    (out / "result.json").write_text(json.dumps(dict(status=status, seconds=seconds)) + "\n")
    print(f"R48_QEMU config={args.holdover_config} status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)
