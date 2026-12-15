#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <termios.h>
#include <unistd.h>

static char fault[40];
static int attributes;
static int fresh_sent;
static unsigned int dump_stamp;
__attribute__((constructor)) static void initialize(void)
{
    const char *value = getenv("MSD_WIFI_FAULT");
    if (value && strlen(value) < sizeof(fault)) strcpy(fault, value);
}

int bind(int fd, const struct sockaddr *address, socklen_t length)
{
    int (*original)(int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "bind");
    int result = original(fd, address, length);
    if (!result && !strcmp(fault, "prelink") && address->sa_family == AF_UNIX) {
        const char *path = ((const struct sockaddr_un *)address)->sun_path;
        if (strstr(path, "/admin/control")) {
            char marker[256], mode[32];
            struct stat info;
            if (lstat(path, &info)) _exit(120);
            snprintf(marker, sizeof(marker), "%s.bind-mode", path);
            int output = open(marker, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            int size = snprintf(mode, sizeof(mode), "%o\n", info.st_mode & 0777);
            if (output < 0 || write(output, mode, size) != size) _exit(121);
            close(output);
            usleep(150000);
        }
    }
    return result;
}

uid_t geteuid(void)
{
    if (!strcmp(fault, "nonroot")) return 65534;
    uid_t (*original)(void) = dlsym(RTLD_NEXT, "geteuid");
    return original();
}

pid_t tcgetpgrp(int fd)
{
    pid_t (*original)(int) = dlsym(RTLD_NEXT, "tcgetpgrp");
    return !strcmp(fault, "background") ? getpgrp() + 1 : original(fd);
}

int tcgetattr(int fd, struct termios *value)
{
    int (*original)(int, struct termios *) = dlsym(RTLD_NEXT, "tcgetattr");
    attributes++;
    if (!strcmp(fault, "getattr") || (!strcmp(fault, "readback") && attributes == 3)) { errno = EIO; return -1; }
    int result = original(fd, value);
    if (!strcmp(fault, "echo-readback") && attributes == 3) value->c_lflag |= ECHO;
    if (!strcmp(fault, "early") && attributes == 3) usleep(150000);
    return result;
}

int tcsetattr(int fd, int action, const struct termios *value)
{
    int (*original)(int, int, const struct termios *) = dlsym(RTLD_NEXT, "tcsetattr");
    if (!strcmp(fault, "setattr")) { errno = EIO; return -1; }
    return original(fd, action, value);
}

int tcflush(int fd, int queue)
{
    int (*original)(int, int) = dlsym(RTLD_NEXT, "tcflush");
    if (!strcmp(fault, "flush")) { errno = EIO; return -1; }
    return original(fd, queue);
}

unsigned int if_nametoindex(const char *name)
{
    unsigned int (*original)(const char *) = dlsym(RTLD_NEXT, "if_nametoindex");
    return !strcmp(name, "wlan0") ? 1 : original(name);
}

ssize_t recvmsg(int fd, struct msghdr *message, int flags)
{
    ssize_t (*original)(int, struct msghdr *, int) = dlsym(RTLD_NEXT, "recvmsg");
    ssize_t result = original(fd, message, flags);
    int domain;
    socklen_t size = sizeof(domain);
    if ((strcmp(fault, "ready") && strcmp(fault, "retained") && strcmp(fault, "prelink") && strcmp(fault, "early")) || result <= 0 || getsockopt(fd, SOL_SOCKET, SO_DOMAIN, &domain, &size) || domain != AF_NETLINK) return result;
    int length = result;
    struct nlmsghdr *fresh = NULL;
    for (struct nlmsghdr *header = message->msg_iov[0].iov_base;
         NLMSG_OK(header, length); header = NLMSG_NEXT(header, length)) {
        if (header->nlmsg_type != RTM_NEWADDR) continue;
        struct ifaddrmsg *address = NLMSG_DATA(header);
        if (address->ifa_index != 1 || address->ifa_family != AF_INET) continue;
        dump_stamp++;
        fresh = header;
        address->ifa_scope = RT_SCOPE_UNIVERSE;
        int remaining = IFA_PAYLOAD(header);
        for (struct rtattr *attr = IFA_RTA(address); RTA_OK(attr, remaining); attr = RTA_NEXT(attr, remaining)) {
            if ((attr->rta_type == IFA_LOCAL || attr->rta_type == IFA_ADDRESS) && RTA_PAYLOAD(attr) == 4) {
                unsigned char bytes[] = {10, 77, 0, 2}; memcpy(RTA_DATA(attr), bytes, 4);
            }
            if (attr->rta_type == IFA_CACHEINFO && RTA_PAYLOAD(attr) == sizeof(struct ifa_cacheinfo)) {
                struct ifa_cacheinfo *cache = RTA_DATA(attr);
                cache->cstamp = cache->tstamp =
                    !strcmp(fault, "ready") || !strcmp(fault, "early") ? dump_stamp : 1;
            }
        }
    }
    if ((!strcmp(fault, "ready") || (!strcmp(fault, "prelink") && !fresh_sent)) && fresh &&
        (size_t)result + NLMSG_ALIGN(fresh->nlmsg_len) <= message->msg_iov[0].iov_len) {
        struct nlmsghdr *event = (void *)((char *)message->msg_iov[0].iov_base + result);
        memcpy(event, fresh, NLMSG_ALIGN(fresh->nlmsg_len));
        event->nlmsg_flags = 0;
        event->nlmsg_seq = 0;
        result += NLMSG_ALIGN(event->nlmsg_len);
        fresh_sent = 1;
    }
    return result;
}
