"""Time the installed product executable, without replacing it."""
from pathlib import Path

import dual_qemu as dual
import r52_fixture as reference

HERE = Path(__file__).resolve().parent


def benchmark_source():
    source = (HERE / "r52-bench.c").read_text()
    for before, after in (
        ('{"original", "staged", "candidate"}', '{"product"}'),
        ("j < 3", "j < 1"),
        ("round % 2 ? 2 - j : j", "j"),
        ('"/run/hwsim/r52-%s", names[index]', '"/usr/libexec/msd/msd-firewall"'),
    ):
        source = dual.replace_once(source, before, after)
    return source


def prepare(build, out, image):
    source = out / "r52-product-bench.c"
    source.write_text(benchmark_source())
    binary = out / "r52-product-bench"
    dual.hwsim.run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror",
                   "-O2", source, "-o", binary])
    dual.hwsim.run(["mcopy", "-i", image, binary, "::/r52-product-bench"])


def monitor(source):
    source = dual.replace_once(source, "    pid_t parent = getpid(), child = fork();",
        '    long long r52_start = now();\n'
        '    r48_log("check-budget", __LINE__, deadline - r52_start, 0, 0);\n'
        "    pid_t parent = getpid(), child = fork();")
    return dual.replace_once(source,
        "        if (result == child) return WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;",
        '        if (result == child) {\n'
        '            r48_log("check-done", __LINE__, result, status, now() - r52_start);\n'
        '            return WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;\n'
        '        }')


def guest_script(script):
    return dual.replace_once(script, '        /run/hwsim/helper manage "$2"\n        sleep 8',
        '        chmod 755 /run/hwsim/r52-product-bench\n'
        '        printf "R52_PRODUCT_START_SECTORS="; awk \'{print $7}\' /sys/class/block/mmcblk0/stat\n'
        '        /run/hwsim/r52-product-bench\n'
        '        /run/hwsim/helper manage "$2"\n        sleep 8')


def faults():
    script = reference.faults()
    script = dual.replace_once(script, "/run/hwsim/r52-original check",
                               "/usr/libexec/msd/msd-firewall check")
    return dual.replace_once(script,
        "        if /run/hwsim/r52-candidate check; then exit 1; fi\n", "")
