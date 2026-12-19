import argparse
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--slot", choices="AB", required=True)
    args = parser.parse_args()
    build = args.build.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True)
    scripts = Path.cwd() / "board/cardputerzero/qemu"
    spec = importlib.util.spec_from_file_location("boot_test", scripts / "boot-test.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    probe = out / "wakeup"
    subprocess.run([str(build / "host/bin/aarch64-linux-gcc"), "-O2", "-s", "-Wall", "-Wextra",
                    "-Werror", str(Path(__file__).with_name("stage4-rt-wakeup.c")), "-o",
                    str(probe)], check=True)
    disk = out / "disk.img"
    subprocess.run(["cp", "--reflink=auto", "--sparse=always",
                    str(build / "images/sdcard.img"), str(disk)], check=True)
    with disk.open("r+b") as stream:
        stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
    env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
               QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw",
               ROOT_DEVICE="/dev/mmcblk0p" + ("5" if args.slot == "A" else "6"))
    command = ("set -eu; uname -a; dmesg | grep 'mem auto-init:'; "
               "for run in 1 2 3 4 5; do /run/stage4-wakeup; done")

    def inspect(session, _qmp):
        session.upload_fixture("/run/stage4-wakeup", probe.read_bytes())
        text = session.admin("measure-rt", 400)
        marker = (rb"^STAGE4_RT samples=10000 min_ns=\d+ median_ns=\d+ "
                  rb"p99_ns=\d+ max_ns=\d+ overruns=\d+\r?$")
        if len(re.findall(marker, text, flags=re.M)) != 5:
            raise ValueError("expected five complete RT runs")

    with tempfile.TemporaryDirectory(prefix="stage4-rt-") as sockets:
        status, seconds = boot.supervise(
            out / "serial.log", Path(sockets) / "qmp.sock",
            [str(scripts / "run-qemu.sh"), str(disk)], 1800, 10, env,
            fresh=True, inspector=inspect, login_mode="user", preserve_evidence=True,
            admin_commands={"measure-rt": ("/bin/sh", "-c", command)})
    print(f"STAGE4_RT_QEMU slot={args.slot} status={status} seconds={seconds}", flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
