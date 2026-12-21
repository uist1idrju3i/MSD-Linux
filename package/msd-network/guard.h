#ifndef MSD_NETWORK_GUARD_H
#define MSD_NETWORK_GUARD_H
#include <limits.h>
#include <poll.h>
#include <net/if.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include "firewall-ipc.h"
#include "cleanup.h"
static volatile sig_atomic_t guard_stopped;
static pid_t guard_parent;
static void guard_signal(int number) { (void)number; guard_stopped = 1; }
static int guard_daemon(int argc, char **argv, int (*run)(int, char **), int (*confine)(bool))
{
    struct ucred peer;
    socklen_t size = sizeof(peer);
    pid_t parent = getppid();
    if (getuid() || geteuid() || getsockopt(3, SOL_SOCKET, SO_PEERCRED, &peer, &size) ||
        peer.uid || peer.pid != parent || syscall(SYS_close_range, 4U, UINT_MAX, 0)) return 1;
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
    int gate[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, gate)) return 1;
    bool dhcp = !strcmp(argv[1], "dhcp");
    pid_t supervisor = getpid(), child = fork();
    if (child < 0) return 1;
    if (!child) {
        close(3);
        close(lock);
        close(gate[0]);
        guard_parent = supervisor;
        signal(SIGTERM, SIG_DFL); signal(SIGINT, SIG_DFL); signal(SIGHUP, SIG_DFL);
        if (setpgid(0, 0) || prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != guard_parent)
            _exit(127);
        char ready;
        if (read(gate[1], &ready, 1) != 1) _exit(127);
        close(gate[1]);
        _exit(run(argc, argv));
    }
    close(gate[1]);
    (void)setpgid(child, child);
    if (confine(dhcp)) {
        close(gate[0]);
        while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
        return 1;
    }
    char path[256];
    snprintf(path, sizeof(path), "%s/%s.pid", NETWORK_RUN, argv[1]);
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0 || dprintf(fd, "%ld\n", (long)child) < 0) guard_stopped = 1;
    if (fd >= 0) close(fd);
    bool started = !guard_stopped && send(gate[0], "", 1, MSG_NOSIGNAL) == 1;
    close(gate[0]);
    if (!started) guard_stopped = 1;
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
    if (dhcp && started) (void)guard_flush(false);
    close(3);
    unlink(path);
    close(lock);
    return 1;
}
#endif
