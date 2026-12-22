"""RAM-only instrumentation of disposable fixture copies, without payload logging."""
from pathlib import Path

import dual_qemu as dual

HERE = Path(__file__).resolve().parent


def wifi_source(source):
    source = dual.replace_once(source, '#include "firewall-ipc.h"',
                               '#include "firewall-ipc.h"\n#include "t75-diag.h"')
    functions = (
        ("control_open", "struct control *control, const char *remote", "control, remote",
         "static int control_receive(", '"control-open"'),
        ("control_request", "struct control *control, const char *command, char *reply, size_t capacity",
         "control, command, reply, capacity", "static int control_ok(",
         'starts(command, "LOG_LEVEL ") ? "log-level" : "other-request"'),
        ("firewall_check", "struct manager *manager, enum operation operation", "manager, operation",
         "static void publish(struct manager *manager)\n{", '"firewall-check"'),
    )
    for name, parameters, arguments, following, label in functions:
        source = dual.replace_once(source, f"static int {name}({parameters})\n{{",
                                   f"static int {name}_raw({parameters})\n{{")
        wrapper = f'''static int {name}({parameters})
{{
    long long start = t75_now();
    int result = {name}_raw({arguments}), error = errno;
    t75_note({label}, result, error, start);
    errno = error;
    return result;
}}

'''
        source = dual.replace_once(source, following, wrapper + following)
    return source


def prepare(build, out, image):
    source = out / "t75-wifi.c"
    source.write_text(wifi_source((dual.ROOT / "package/msd-network/wifi.c").read_text()))
    dual.hwsim.run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror", "-O2",
                   "-I" + str(dual.ROOT / "package/msd-network"), "-I" + str(HERE),
                   source, "-lcrypto", "-o", out / "t75-wifi"])
    manage = out / "source/hwsim-manage.h"
    manage.write_text(dual.replace_once(manage.read_text(), '    if (!negative) {\n        char reply[8192];',
        '    printf("T75_CHILD uptime_s=%ld status=%d stage=%d passed=%d elapsed_s=%ld\\n",\n'
        '           now(), status, stage, passed, now() - start);\n'
        '    printf("T75_CLIENT control_failed=%d\\n", strstr(output, "Control unavailable / ") != NULL);\n'
        '    fflush(stdout);\n'
        '    if (!negative) {\n        char reply[8192];'))
    dual.hwsim.run([build / "host/bin/aarch64-linux-gcc", "-Wall", "-Wextra", "-Werror", "-O2",
                   "-I" + str(build / "staging/usr/include/libnl3"), out / "source/dual-fixture.c",
                   "-lnl-genl-3", "-lnl-3", "-lcrypto", "-lutil", "-o", out / "helper"])
    for path in (out / "helper", out / "t75-wifi"):
        dual.hwsim.run(["mcopy", "-o", "-i", image, path, "::/" + path.name])


def guest_script(script):
    script = dual.replace_once(script, '        if /bin/sh -x /etc/init.d/S45msd-network start',
        '        mount --bind /run/hwsim/t75-wifi /usr/sbin/msd-wifi\n'
        '        touch /run/hwsim/t75-wifi.log; chown 202:202 /run/hwsim/t75-wifi.log\n'
        '        printf "T75_STEP phase=s45-begin uptime="; cat /proc/uptime\n'
        '        if /bin/sh -x /etc/init.d/S45msd-network start')
    script = dual.replace_once(script, '        /run/hwsim/helper manage "$2"\n        sleep 8',
        '        printf "T75_STEP phase=manage-begin uptime="; cat /proc/uptime\n'
        '        status=0\n'
        '        /run/hwsim/helper manage "$2" || status=$?\n'
        '        printf "T75_STEP phase=manage-end status=%s uptime=" "$status"; cat /proc/uptime\n'
        '        test "$status" = 0\n        sleep 8')
    return script
