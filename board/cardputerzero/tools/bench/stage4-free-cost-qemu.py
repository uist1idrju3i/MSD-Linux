import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from importlib.util import module_from_spec, spec_from_file_location


build = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
slot = sys.argv[3]
if slot not in ("A", "B"):
    raise ValueError("expected A or B")
out.mkdir()
scripts = Path.cwd() / "board/cardputerzero/qemu"
spec = spec_from_file_location("boot_test", scripts / "boot-test.py")
boot = module_from_spec(spec)
spec.loader.exec_module(boot)
probe = out / "free-cost"
subprocess.run([str(build / "host/bin/aarch64-linux-gcc"), "-O2", "-s",
                "-Wall", "-Wextra", "-Werror",
                str(Path(__file__).with_name("stage4-free-cost.c")),
                "-o", str(probe)], check=True)
disk = out / "disk.img"
subprocess.run(["cp", "--reflink=auto", "--sparse=always",
                str(build / "images/sdcard.img"), str(disk)], check=True)
with disk.open("r+b") as stream:
    stream.truncate(1 << (disk.stat().st_size - 1).bit_length())
env = dict(os.environ, OUTPUT_DIR=str(build), QEMU_COPY_IMAGE="0",
           QEMU_DRIVE_FILE=str(disk), QEMU_DRIVE_FORMAT="raw",
           ROOT_DEVICE="/dev/mmcblk0p" + ("5" if slot == "A" else "6"))


def inspect(session, _qmp):
    session.upload_fixture("/run/free-cost", probe.read_bytes())
    evidence = session.admin("free-cost", timeout=150)
    values = re.findall(
        rb"^STAGE4_FREE_COST repeat=([1-5]) bytes=67108864 page_size=4096 "
        rb"map_touch_ns=\d+ unmap_ns=\d+\r?$", evidence, re.M)
    if values != [b"1", b"2", b"3", b"4", b"5"]:
        raise ValueError("incomplete allocation and free timing evidence")


with tempfile.TemporaryDirectory(prefix="stage4-free-cost-") as sockets:
    status, seconds = boot.supervise(
        out / "serial.log", Path(sockets) / "qmp.sock",
        [str(scripts / "run-qemu.sh"), str(disk)], 1800, 10, env, fresh=True,
        inspector=inspect, login_mode="user", preserve_evidence=True,
        admin_commands={"free-cost": ("/bin/sh", "-ec",
                                      "dmesg | grep 'mem auto-init:'; /run/free-cost")})
print(f"STAGE4_FREE_COST_QEMU slot={slot} status={status} seconds={seconds}", flush=True)
raise SystemExit(status)
