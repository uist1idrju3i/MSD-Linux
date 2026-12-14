#ifndef MSD_NETWORK_GUARD_H
#define MSD_NETWORK_GUARD_H
#include <poll.h>
#include <net/if.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/un.h>
#include "firewall-ipc.h"
#ifndef NETWORK_IP
#define NETWORK_IP "/sbin/ip"
#endif

static volatile sig_atomic_t guard_stopped;
static pid_t guard_parent;
static void guard_signal(int number) { (void)number; guard_stopped = 1; }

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

static void guard_flush(void)
{
    struct if_nameindex *interfaces = if_nameindex();
    int failed = !interfaces;
    fputs("Network stopped. Clearing addresses/routes; do not interrupt. / 通信を停止しました。addressと経路の消去を中断しないでください。\n", stderr);
    if (interfaces) {
        for (struct if_nameindex *i = interfaces; i->if_index; i++) {
            const char *name = i->if_name;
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
}

static int guard_daemon(int argc, char **argv, int (*run)(int, char **))
{
    struct ucred peer;
    socklen_t size = sizeof(peer);
    pid_t parent = getppid();
    if (getuid() || geteuid() || getsockopt(3, SOL_SOCKET, SO_PEERCRED, &peer, &size) ||
        peer.uid || peer.pid != parent) return 1;
    struct sigaction action = {.sa_handler = guard_signal};
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGTERM, &action, NULL) || sigaction(SIGINT, &action, NULL) ||
        sigaction(SIGHUP, &action, NULL) || prctl(PR_SET_PDEATHSIG, SIGTERM) ||
        getppid() != parent) return 1;
    char lock_path[256];
    snprintf(lock_path, sizeof(lock_path), "%s/%s.guard.lock", NETWORK_RUN, argv[1]);
    int lock = open(lock_path, O_RDONLY | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (lock < 0 || flock(lock, LOCK_EX) || guard_stopped) {
        if (lock >= 0) close(lock);
        return 1;
    }
    pid_t supervisor = getpid(), child = fork();
    if (child < 0) return 1;
    if (!child) {
        close(3);
        guard_parent = supervisor;
        signal(SIGTERM, SIG_DFL); signal(SIGINT, SIG_DFL); signal(SIGHUP, SIG_DFL);
        if (setpgid(0, 0) || prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != guard_parent)
            _exit(127);
        _exit(run(argc, argv));
    }
    (void)setpgid(child, child);
    char path[256];
    snprintf(path, sizeof(path), "%s/%s.pid", NETWORK_RUN, argv[1]);
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0 || dprintf(fd, "%ld\n", (long)child) < 0) guard_stopped = 1;
    if (fd >= 0) close(fd);
    int status = 0;
    while (!guard_stopped) {
        siginfo_t exited = {0};
        int result = waitid(P_PID, child, &exited, WEXITED | WNOHANG | WNOWAIT);
        if (exited.si_pid || (result < 0 && errno != EINTR)) break;
        struct pollfd lifeline = {.fd = 3, .events = POLLIN};
        int ready = poll(&lifeline, 1, 50);
        if ((ready < 0 && errno != EINTR) || (ready > 0 && lifeline.revents)) break;
    }
    (void)kill(-child, SIGKILL);
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    if (!strcmp(argv[1], "dhcp")) guard_flush();
    close(3);
    unlink(path);
    close(lock);
    return 1;
}
#endif
