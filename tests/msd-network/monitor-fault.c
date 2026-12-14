#define _GNU_SOURCE
#include <dlfcn.h>
#include <linux/netlink.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
static int source = -1, watched = -1;
__attribute__((constructor)) static void setup(void)
{
    const char *value = getenv("FIREWALL_TEST_FD");
    if (value) source = atoi(value);
}
int socket(int domain, int type, int protocol)
{
    int (*original)(int, int, int) = dlsym(RTLD_NEXT, "socket");
    if (domain == AF_NETLINK && protocol == NETLINK_NETFILTER) return watched = dup(source);
    return original(domain, type, protocol);
}
int bind(int fd, const struct sockaddr *address, socklen_t size)
{
    int (*original)(int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "bind");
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
    if (fd == watched && result >= 0 && message->msg_name) {
        struct sockaddr_nl sender = {.nl_family = AF_NETLINK};
        memcpy(message->msg_name, &sender, sizeof(sender));
        message->msg_namelen = sizeof(sender);
    }
    return result;
}
