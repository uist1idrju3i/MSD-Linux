#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <linux/netfilter/nfnetlink.h>
#include <linux/netlink.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "firewall-ipc.h"
#include "cleanup.h"
#ifndef FIREWALL_CHECK
#define FIREWALL_CHECK "/usr/libexec/msd/msd-firewall"
#endif
#ifndef NETWORK_LAUNCH
#define NETWORK_LAUNCH "/usr/libexec/msd/msd-network-launch"
#endif
#ifndef FIREWALL_UID
#define FIREWALL_UID 202
#endif
static volatile sig_atomic_t stopped;
static void stop(int number) { (void)number; stopped = 1; }
static long long now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
#include "wired.h"
static struct wired_state wired;
static uint64_t policy_generation;
static int wired_refresh(void)
{
    for (int retry = 0; retry < 3; retry++)
        if (!wired_snapshot(&wired)) return 0;
    return -1;
}
static void trace_stop(unsigned int index, long long detected, long long elapsed)
{
    int fd = open(NETWORK_RUN "/monitor.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return;
    struct stat st;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid && st.st_size < 65536)
        (void)dprintf(fd, "WIRED_STOP ifindex=%u detected_ms=%lld stopped_ms=%lld elapsed_ms=%lld\n",
                      index, detected, detected + elapsed, elapsed);
    close(fd);
}
static int check(void)
{
    pid_t parent = getpid(), child = fork();
    if (child < 0) return -1;
    if (!child) {
        if (setpgid(0, 0) || prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(127);
        execl(FIREWALL_CHECK, "msd-firewall", "check", (char *)NULL); _exit(127);
    }
    (void)setpgid(child, child);
    long long deadline = now() + 2000;
    int status;
    do {
        pid_t result = waitpid(child, &status, WNOHANG);
        if (result == child) return WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;
        if (result < 0 && errno != EINTR) break;
        (void)poll(NULL, 0, 10);
    } while (!stopped && now() < deadline);
    (void)kill(-child, SIGKILL);
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    return -1;
}
static int events_open(void)
{
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC, NETLINK_NETFILTER);
    struct sockaddr_nl local = {.nl_family = AF_NETLINK};
    int group = NFNLGRP_NFTABLES;
    if (fd < 0) return -1;
    if (bind(fd, (struct sockaddr *)&local, sizeof(local)) ||
        setsockopt(fd, SOL_NETLINK, NETLINK_ADD_MEMBERSHIP, &group, sizeof(group))) {
        close(fd); return -1;
    }
    return fd;
}
static int events_check(int fd)
{
    union { struct nlmsghdr alignment; char bytes[32768]; } buffer;
    struct sockaddr_nl sender = {0};
    struct iovec iov = {.iov_base = buffer.bytes, .iov_len = sizeof(buffer.bytes)};
    struct msghdr message = {.msg_name = &sender, .msg_namelen = sizeof(sender),
        .msg_iov = &iov, .msg_iovlen = 1};
    ssize_t count = recvmsg(fd, &message, MSG_DONTWAIT);
    if (count < 0) return errno == EAGAIN || errno == EINTR ? 0 : -1;
    if (!count || message.msg_flags & MSG_TRUNC || sender.nl_pid) return -1;
    int remaining = count;
    for (struct nlmsghdr *header = (void *)buffer.bytes; NLMSG_OK(header, remaining);
         header = NLMSG_NEXT(header, remaining)) {
        if (header->nlmsg_type == NLMSG_NOOP) continue;
        if (header->nlmsg_type < NLMSG_MIN_TYPE ||
            (header->nlmsg_type >> 8) != NFNL_SUBSYS_NFTABLES || check()) return -1;
    }
    return remaining ? -1 : 0;
}
static int listener_open(void)
{
    if (mkdir(NETWORK_RUN "/guard", 0710) && errno != EEXIST) return -1;
    int dir = open(NETWORK_RUN "/guard", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    struct stat info;
    struct statfs fs;
    if (dir < 0) return -1;
    int failed = fstat(dir, &info) || info.st_uid || fstatfs(dir, &fs) || fs.f_type != TMPFS_MAGIC ||
        fchown(dir, 0, FIREWALL_UID) || fchmod(dir, 0710);
    close(dir);
    if (failed) return -1;
    int lock = open(NETWORK_RUN "/guard/lock", O_RDONLY | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) return -1;
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = FIREWALL_CONTROL};
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    unlink(FIREWALL_CONTROL);
    if (bind(fd, (struct sockaddr *)&address, sizeof(address)) ||
        chown(FIREWALL_CONTROL, 0, FIREWALL_UID) || chmod(FIREWALL_CONTROL, 0660) || listen(fd, 8)) {
        close(fd); return -1;
    }
    return fd;
}
static int request_check(int listener)
{
    int fd = accept4(listener, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (fd < 0) return errno == EAGAIN || errno == EINTR ? 0 : -1;
    struct ucred peer;
    socklen_t size = sizeof(peer);
    struct firewall_request request;
    struct pollfd waiting = {.fd = fd, .events = POLLIN};
    int result = 0;
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) || (peer.uid && peer.uid != FIREWALL_UID) ||
        poll(&waiting, 1, 100) != 1 || recv(fd, &request, sizeof(request), MSG_TRUNC) != sizeof(request)) goto done;
    char name[IF_NAMESIZE];
    if (request.operation == POLICY_QUERY) {
        if (request.ifindex || request.generation) goto done;
        request.operation = wired.ready ? WIRED_READY : WIFI_AVAILABLE;
        request.ifindex = wired.ready;
        request.generation = policy_generation;
        (void)send(fd, &request, sizeof(request), MSG_NOSIGNAL);
        goto done;
    }
    if (request.operation == CHECK_START) {
        if (peer.uid || request.ifindex || request.generation) goto done;
    } else if ((request.operation != CHECK_CONNECT && request.operation != CHECK_RETRY) ||
               !request.generation || !if_indextoname(request.ifindex, name)) goto done;
    result = check();
    request.operation = result ? CHECK_DENIED : wired.ready && request.operation != CHECK_START ?
        WIRED_READY : CHECK_ALLOWED;
    (void)send(fd, &request, sizeof(request), MSG_NOSIGNAL);
done:
    close(fd);
    return result;
}
static pid_t launch(const char *mode, int *lifeline)
{
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair)) return -1;
    pid_t child = fork();
    if (!child) {
        close(pair[0]);
        if (dup2(pair[1], 3) < 0 || fcntl(3, F_SETFD, 0)) _exit(127);
        execl(NETWORK_LAUNCH, "msd-network-launch", mode, (char *)NULL); _exit(127);
    }
    close(pair[1]);
    if (child < 0) { close(pair[0]); return -1; }
    *lifeline = pair[0];
    return child;
}
static int startup_check(void)
{
    long long deadline = now() + 5000;
    do {
        int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
        struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = FIREWALL_CONTROL};
        if (fd < 0) return 1;
        if (!connect(fd, (struct sockaddr *)&address, sizeof(address))) {
            struct ucred peer; socklen_t size = sizeof(peer);
            struct firewall_request request = {.operation = CHECK_START};
            struct pollfd waiting = {.fd = fd, .events = POLLIN};
            int failed = getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) || peer.uid ||
                send(fd, &request, sizeof(request), MSG_NOSIGNAL) != sizeof(request) ||
                poll(&waiting, 1, 3000) != 1 || recv(fd, &request, sizeof(request), MSG_TRUNC) != sizeof(request) ||
                request.operation != CHECK_ALLOWED || request.ifindex || request.generation;
            close(fd); return failed;
        }
        close(fd); (void)poll(NULL, 0, 20);
    } while (now() < deadline);
    return 1;
}
int main(int argc, char **argv)
{
    struct rlimit zero = {0, 0};
    if (getuid() || geteuid() || clearenv() || setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1) ||
        setrlimit(RLIMIT_CORE, &zero) || prctl(PR_SET_DUMPABLE, 0)) return 1;
    umask(077);
    if (argc == 2 && !strcmp(argv[1], "check")) return startup_check();
    if (argc != 1) return 1;
    struct sigaction action = {.sa_handler = stop};
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGTERM, &action, NULL) || sigaction(SIGINT, &action, NULL) || sigaction(SIGHUP, &action, NULL)) return 1;
    int events = events_open(), listener = -1, links[2] = {-1, -1};
    int routes = wired_socket(RTMGRP_LINK | RTMGRP_IPV4_IFADDR | RTMGRP_IPV6_IFADDR);
    pid_t children[2] = {-1, -1};
    if (getrandom(&policy_generation, sizeof(policy_generation), 0) != sizeof(policy_generation) ||
        !policy_generation || routes < 0 || events < 0 || (listener = listener_open()) < 0 ||
        check() || wired_refresh()) goto done;
    if (!wired.ready) children[0] = launch("wifi", &links[0]);
    children[1] = launch("dhcp", &links[1]);
    if ((!wired.ready && children[0] < 0) || children[1] < 0) goto done;
    while (!stopped) {
        int status;
        for (int i = 0; i < 2; i++)
            if (children[i] > 0 && waitpid(children[i], &status, WNOHANG) == children[i]) { children[i] = -1; stopped = 1; }
        if (stopped) break;
        struct pollfd watched[] = {{.fd = events, .events = POLLIN}, {.fd = listener, .events = POLLIN},
                                  {.fd = routes, .events = POLLIN}};
        int ready = poll(watched, 3, 50);
        if (ready < 0 && errno != EINTR) break;
        if ((watched[0].revents & (POLLERR | POLLHUP | POLLNVAL)) ||
            (watched[1].revents & (POLLERR | POLLHUP | POLLNVAL))) break;
        if ((watched[0].revents & POLLIN) && events_check(events)) break;
        if (watched[2].revents) {
            int result = wired_events(routes, &wired);
            if (result < 0) break;
            unsigned int previous = wired.ready;
            if (wired_refresh()) break;
            if (previous != wired.ready) {
                policy_generation++;
                if (wired.ready) {
                    long long detected = now();
                    if (children[0] > 0) {
                        close(links[0]); links[0] = -1;
                        (void)kill(children[0], SIGTERM);
                        while (waitpid(children[0], &status, 0) < 0 && errno == EINTR) {}
                        children[0] = -1;
                    }
                    long long elapsed = now() - detected;
                    if (guard_flush(true)) break;
                    trace_stop(wired.ready, detected, elapsed);
                    fprintf(stderr, "Wired ready / 有線がreadyです: ifindex=%u wifi_stop_ms=%lld\n", wired.ready, elapsed);
                } else {
                    if (check()) break;
                    children[0] = launch("wifi", &links[0]);
                    if (children[0] < 0) break;
                    fputs("Wi-Fi available / Wi-Fiを再開できます\n", stderr);
                }
            }
        }
        if ((watched[1].revents & POLLIN) && request_check(listener)) break;
    }
done:
    fputs("Firewall monitoring stopped. Network disabled / firewallの監視を停止しnetworkを無効にします\n", stderr);
    for (int i = 0; i < 2; i++) {
        if (links[i] >= 0) close(links[i]);
        if (children[i] > 0) (void)kill(children[i], SIGTERM);
    }
    for (int i = 0; i < 2; i++) if (children[i] > 0) {
        int status;
        while (waitpid(children[i], &status, 0) < 0 && errno == EINTR) {}
    }
    if (listener >= 0) { close(listener); unlink(FIREWALL_CONTROL); }
    if (events >= 0) close(events);
    if (routes >= 0) close(routes);
    return 1;
}
