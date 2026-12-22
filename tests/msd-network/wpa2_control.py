"""Collect existing T75 and R52 timing on the dual WPA2 setup path."""

import dual_qemu as dual
import r48_nts_qemu as r48
import r52_product_fixture as r52
import t75_diagnostics as t75

HERE = dual.HERE


def monitor_source(text):
    text = dual.replace_once(text, '#include "firewall-ipc.h"',
                             '#include "firewall-ipc.h"\n#include "r48-monitor-diag.h"')
    text = r52.monitor(text)
    return dual.replace_once(text, '    result = request.operation == CHECK_START',
                             '    r48_log("request-operation", __LINE__, request.operation, 0, 0);\n'
                             '    result = request.operation == CHECK_START')


def guest_setup(prefix, script):
    prefix = dual.replace_once(prefix, 'umount /run/hwsim-input',
        'cp /run/hwsim-input/r48-monitor /run/hwsim-input/t75-wifi /run/hwsim/\n'
        'chmod 755 /run/hwsim/r48-monitor /run/hwsim/t75-wifi\numount /run/hwsim-input')
    script = t75.guest_script(r48.diagnostic_setup(script))
    script = dual.replace_once(script, '/run/hwsim/ap.log; do',
                               '/run/hwsim/ap.log /run/hwsim/r48-monitor.log /run/hwsim/t75-wifi.log; do')
    return prefix, script


def guest_commands(prefix, script):
    marker = "mount -t vfat -o ro /dev/sda /run/hwsim-input\n"
    entry, tail = prefix.split(marker)
    setup = entry + marker + (
        "cp /run/hwsim-input/t68-setup.sh /run/hwsim-input/t68-diagnostics.sh /run/hwsim/\n"
        'exec /bin/sh /run/hwsim/t68-setup.sh "$@"\n')
    return setup, "set -eu\n" + tail + script


def prepare_control(build, out, image, prefix, script):
    package = dual.ROOT / "package/msd-network"
    source = out / "monitor-diag.c"
    source.write_text(monitor_source((package / "monitor.c").read_text()))
    binary = out / "r48-monitor"
    dual.hwsim.run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror", "-O2",
                   "-I" + str(package), "-I" + str(HERE), source, "-o", binary])
    dual.hwsim.run(["mcopy", "-o", "-i", image, binary, "::/r48-monitor"])
    t75.prepare(build, out, image)
    prefix, script = guest_setup(prefix, script)
    setup, body = guest_commands(prefix, script)
    names = {"t68-setup.sh": body, "t68-diagnostics.sh": "set -eu\n" + script}
    paths = []
    for name, text in names.items():
        path = out / name
        path.write_text(text)
        dual.hwsim.run(["mcopy", "-i", image, path, "::/" + name])
        paths.append(path)
    return setup, paths + [
        source, binary, out / "t75-wifi.c", out / "t75-wifi", out / "helper",
        package / "monitor.c", package / "wifi.c",
        build / "target/usr/libexec/msd/msd-firewall",
        *(HERE / name for name in ("wpa2_control.py", "r48_nts_qemu.py", "r52_product_fixture.py",
                                    "r48-monitor-diag.h", "t75_diagnostics.py", "t75-diag.h", "hwsim-manage.h")),
    ]
