#define _GNU_SOURCE
#include <dlfcn.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <errno.h>
#include <stdio.h>
#include <net/if.h>
#include <stdlib.h>
#include <string.h>
#include <sys/pidfd.h>
#include <sys/socket.h>
#include <unistd.h>
static int source = -1, watched = -1;
static int route_source = -1, route_listener = -1;
static unsigned char route_fds[4096];
static char route_state[512];
static char dump_failures[512];
static char pidfd_failure[512];
struct if_nameindex *if_nameindex(void)
{
    static struct if_nameindex names[] = {{1, "lo"}, {2, "wlan0"}, {3, "eth0"}, {4, "veth0"}, {0, NULL}};
    return names;
}
void if_freenameindex(struct if_nameindex *names) { (void)names; }
__attribute__((constructor)) static void setup(void)
{
    const char *value = getenv("FIREWALL_TEST_FD");
    if (value) source = atoi(value);
    value = getenv("ROUTE_TEST_FD");
    if (value) route_source = atoi(value);
    value = getenv("ROUTE_TEST_STATE");
    if (value) snprintf(route_state, sizeof(route_state), "%s", value);
    value = getenv("ROUTE_TEST_FAILURES");
    if (value) snprintf(dump_failures, sizeof(dump_failures), "%s", value);
    value = getenv("PIDFD_TEST_FAILURE");
    if (value) snprintf(pidfd_failure, sizeof(pidfd_failure), "%s", value);
}
int pidfd_open(pid_t pid, unsigned int flags)
{
    int (*original)(pid_t, unsigned int) = dlsym(RTLD_NEXT, "pidfd_open");
    FILE *file = *pidfd_failure ? fopen(pidfd_failure, "a+") : NULL;
    if (file) {
        fseek(file, 0, SEEK_END);
        int fail = ftell(file) > 0;
        fprintf(file, "%ld\n", (long)pid);
        fclose(file);
        if (fail) { errno = EMFILE; return -1; }
    }
    return original(pid, flags);
}
int socket(int domain, int type, int protocol)
{
    int (*original)(int, int, int) = dlsym(RTLD_NEXT, "socket");
    if (domain == AF_NETLINK && protocol == NETLINK_NETFILTER) return watched = dup(source);
    int fd = original(domain, type, protocol);
    if (fd >= 0 && fd < 4096) route_fds[fd] = domain == AF_NETLINK && protocol == NETLINK_ROUTE;
    return fd;
}
int bind(int fd, const struct sockaddr *address, socklen_t size)
{
    int (*original)(int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "bind");
    if (fd >= 0 && fd < 4096 && route_fds[fd] && size == sizeof(struct sockaddr_nl) &&
        ((const struct sockaddr_nl *)address)->nl_groups && route_source >= 0) {
        route_listener = fd;
        return dup2(route_source, fd) < 0 ? -1 : 0;
    }
    return fd == watched ? 0 : original(fd, address, size);
}
int setsockopt(int fd, int level, int option, const void *value, socklen_t size)
{
    int (*original)(int, int, int, const void *, socklen_t) = dlsym(RTLD_NEXT, "setsockopt");
    return fd == watched && level == SOL_NETLINK ? 0 : original(fd, level, option, value, size);
}
ssize_t recvmsg(int fd, struct msghdr *message, int flags)
{
    ssize_t (*original)(int, struct msghdr *, int) = dlsym(RTLD_NEXT, "recvmsg");
    ssize_t result = original(fd, message, flags);
    if (result > 0 && fd >= 0 && fd < 4096 && route_fds[fd] && fd != route_listener) {
        FILE *file = fopen(dump_failures, "r+");
        int remaining;
        if (file) {
            if (fscanf(file, "%d", &remaining) == 1 && remaining > 0) {
                ((struct nlmsghdr *)message->msg_iov[0].iov_base)->nlmsg_flags |= NLM_F_DUMP_INTR;
                rewind(file);
                fprintf(file, "%d\n", remaining - 1);
            }
            fclose(file);
        }
    }
    if (fd == route_listener && result == 4 && !memcmp(message->msg_iov[0].iov_base, "LOSS", 4)) {
        errno = ENOBUFS;
        return -1;
    }
    if ((fd == watched || fd == route_listener) && result >= 0 && message->msg_name) {
        struct sockaddr_nl sender = {.nl_family = AF_NETLINK};
        memcpy(message->msg_name, &sender, sizeof(sender));
        message->msg_namelen = sizeof(sender);
    }
    if (result > 0 && fd >= 0 && fd < 4096 && route_fds[fd] && fd != route_listener &&
        access(route_state, F_OK)) {
        int length = result;
        for (struct nlmsghdr *h = message->msg_iov[0].iov_base; NLMSG_OK(h, length); h = NLMSG_NEXT(h, length)) {
            if (h->nlmsg_type != RTM_NEWLINK) continue;
            const struct ifinfomsg *link = NLMSG_DATA(h);
            int bytes = IFLA_PAYLOAD(h);
            for (struct rtattr *a = IFLA_RTA(link); RTA_OK(a, bytes); a = RTA_NEXT(a, bytes))
                if (a->rta_type == IFLA_IFNAME && RTA_PAYLOAD(a) >= 4)
                    memcpy(RTA_DATA(a), "lo0", 3);
        }
    }
    return result;
}
