#define _GNU_SOURCE
#include <errno.h>
#include <linux/netlink.h>
#include <stdio.h>
#include <sys/socket.h>
#include <unistd.h>

ssize_t __real_recvmsg(int fd, struct msghdr *message, int flags);

ssize_t __wrap_recvmsg(int fd, struct msghdr *message, int flags)
{
    int domain, protocol;
    socklen_t length = sizeof(int);
    if (!access("/run/pidfd-qemu-arm-loss", F_OK) &&
        !getsockopt(fd, SOL_SOCKET, SO_DOMAIN, &domain, &length) && domain == AF_NETLINK &&
        !getsockopt(fd, SOL_SOCKET, SO_PROTOCOL, &protocol, &length) && protocol == NETLINK_NETFILTER &&
        !rename("/run/pidfd-qemu-arm-loss", "/run/pidfd-qemu-injected-loss")) {
        errno = ENOBUFS;
        return -1;
    }
    return __real_recvmsg(fd, message, flags);
}
