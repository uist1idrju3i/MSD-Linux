"""R48 continuous sampling using the existing private four-server fixture."""
import json
import os
from pathlib import Path
import socket
import time

import dual_nts_qemu as nts

dual = nts.dual
HERE, ROOT = dual.HERE, dual.ROOT


def setup_script(config):
    if config not in ("baseline", "poll4"):
        raise ValueError("unknown R48 configuration")
    return dual.replace_once(nts.GUEST, "nts iburst\"",
                             "nts iburst minpoll 4 maxpoll 6\"") if config == "poll4" else nts.GUEST


def inside(args):
    network = nts.private_network(args.subnet)
    out = args.out.resolve() / "qemu"
    out.mkdir()
    build = args.build.resolve()
    dual.qemu.require_local_patches(build)
    image = dual.prepare(build, args.fixture.resolve(), out, "product",
                         socket.gethostbyname(socket.gethostname()))
    query = (ROOT / "tests/msd-time/query.c").read_text().replace(
        "leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad",
        "leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad,nts_client_recv_good,nts_client_recv_bad")
    query = query.replace("srcadr,reach,offset,jitter,delay,hpoll,ppoll,flash",
                          "srcadr,dstadr,reach,offset,jitter,delay,hpoll,ppoll,flash,filtdisp,filtoffset,headway,timer,unreach")
    (out / "nts-detail.c").write_text(query)
    for source, name in ((out / "nts-detail.c", "nts-detail"), (HERE / "r48-clock.c", "clock-sample")):
        nts.run(build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror",
                "-O2", source, "-o", out / name)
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
        "cp /run/hwsim-input/ca.pem /run/hwsim-input/nts-detail /run/hwsim/\n"
        "cp /run/hwsim-input/clock-sample /run/hwsim-input/r48-unplug /run/hwsim/\n"
        "chmod 755 /run/hwsim/nts-detail /run/hwsim/clock-sample\numount /run/hwsim-input")
    script = (HERE / "dual-guest.sh").read_text()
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
    (out / "metadata.json").write_text(json.dumps(dict(
        config=args.holdover_config, auth=args.auth, subnet=str(network),
        sha256={str(p.relative_to(ROOT)): dual.hwsim.digest(p) for p in paths}), indent=2) + "\n")
    status, seconds = boot.supervise(out / "serial.log", out / "qmp.log",
        [str(ROOT / "board/cardputerzero/qemu/run-qemu.sh"), str(disk)], 2400, 10, env,
        credentials=credentials, fresh=False, inspector=inspect, login_mode="user",
        preserve_evidence=True, admin_commands=commands)
    (out / "result.json").write_text(json.dumps(dict(status=status, seconds=seconds)) + "\n")
    print(f"R48_QEMU config={args.holdover_config} status={status} seconds={seconds}", flush=True)
    raise SystemExit(status)
