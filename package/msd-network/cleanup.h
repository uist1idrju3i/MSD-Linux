#ifndef MSD_NETWORK_CLEANUP_H
#define MSD_NETWORK_CLEANUP_H
#include <stdbool.h>
#ifndef NETWORK_IP
#define NETWORK_IP "/sbin/ip"
#endif

static int guard_ip(const char *family, const char *object, const char *interface)
{
    pid_t child = fork();
    if (child < 0) return -1;
    if (!child) {
        signal(SIGALRM, SIG_DFL);
        alarm(1);
        if (!strcmp(object, "link"))
            execl(NETWORK_IP, "ip", "link", "set", "dev", interface, "down", (char *)NULL);
        else if (!strcmp(object, "route"))
            execl(NETWORK_IP, "ip", family, object, "flush", "table", "all", "dev", interface, (char *)NULL);
        else
            execl(NETWORK_IP, "ip", family, object, "flush", "dev", interface, (char *)NULL);
        _exit(127);
    }
    int status;
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return -1;
    return WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;
}

static int guard_flush(bool wifi_only)
{
    struct if_nameindex *interfaces = if_nameindex();
    int failed = !interfaces;
    fputs(wifi_only ?
        "Wi-Fi stopped. Clearing addresses/routes. / Wi-Fiを停止しaddressと経路を消去します。\n" :
        "Network stopped. Clearing addresses/routes; do not interrupt. / 通信を停止しました。addressと経路の消去を中断しないでください。\n", stderr);
    if (interfaces) {
        for (struct if_nameindex *i = interfaces; i->if_index; i++) {
            const char *name = i->if_name;
            if (wifi_only && strncmp(name, "wlan", 4)) continue;
            if (strncmp(name, "eth", 3) && strncmp(name, "en", 2) &&
                strncmp(name, "usb", 3) && strncmp(name, "wlan", 4)) continue;
            failed |= guard_ip(NULL, "link", name) != 0;
            failed |= guard_ip("-4", "address", name) != 0;
            failed |= guard_ip("-6", "address", name) != 0;
            failed |= guard_ip("-4", "route", name) != 0;
            failed |= guard_ip("-6", "route", name) != 0;
        }
        if_freenameindex(interfaces);
    }
    if (failed) fputs("Network cleanup failed. / networkの消去に失敗しました。\n", stderr);
    return failed ? -1 : 0;
}

#endif
