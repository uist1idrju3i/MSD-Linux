#ifndef MSD_WIRED_H
#define MSD_WIRED_H
#include <arpa/inet.h>
#include <linux/if_addr.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

struct wired_link {
    unsigned int index;
    char name[IF_NAMESIZE];
    bool carrier, address;
    uint32_t after;
};
struct wired_state { struct wired_link links[256]; unsigned int ready; };

static bool wired_name(const char *name)
{
    return !strncmp(name, "eth", 3) || !strncmp(name, "en", 2) || !strncmp(name, "usb", 3);
}

static bool wired_usable(unsigned int family, const unsigned char *a, unsigned int flags,
                         unsigned int scope)
{
    if (scope != RT_SCOPE_UNIVERSE ||
        (flags & (IFA_F_TENTATIVE | IFA_F_DADFAILED | IFA_F_DEPRECATED))) return false;
    if (family == AF_INET)
        return a[0] && a[0] != 127 && a[0] < 224 && !(a[0] == 169 && a[1] == 254);
    if (family == AF_INET6)
        return (a[0] & 254) == 252 || (a[0] & 224) == 32;
    return false;
}

static int wired_message(struct wired_state *state, const struct nlmsghdr *header)
{
    if (header->nlmsg_type == RTM_NEWLINK) {
        if (header->nlmsg_len < NLMSG_LENGTH(sizeof(struct ifinfomsg))) return -1;
        const struct ifinfomsg *message = NLMSG_DATA(header);
        char name[IF_NAMESIZE] = {0};
        bool carrier = (message->ifi_flags & IFF_UP) && (message->ifi_flags & IFF_RUNNING);
        int length = IFLA_PAYLOAD(header);
        for (struct rtattr *a = IFLA_RTA(message); RTA_OK(a, length); a = RTA_NEXT(a, length)) {
            if (a->rta_type == IFLA_IFNAME) {
                if (!RTA_PAYLOAD(a) || RTA_PAYLOAD(a) > sizeof(name) ||
                    ((char *)RTA_DATA(a))[RTA_PAYLOAD(a) - 1]) return -1;
                memcpy(name, RTA_DATA(a), RTA_PAYLOAD(a));
            } else if (a->rta_type == IFLA_CARRIER) {
                if (RTA_PAYLOAD(a) != 1) return -1;
                carrier = (message->ifi_flags & IFF_UP) && *(unsigned char *)RTA_DATA(a);
            }
        }
        if (length) return -1;
        if (!wired_name(name)) return 0;
        for (size_t i = 0; i < 256; i++) if (!state->links[i].index) {
            state->links[i].index = message->ifi_index;
            memcpy(state->links[i].name, name, sizeof(name));
            state->links[i].carrier = carrier;
            return 0;
        }
        return -1;
    }
    if (header->nlmsg_type != RTM_NEWADDR) return 0;
    if (header->nlmsg_len < NLMSG_LENGTH(sizeof(struct ifaddrmsg))) return -1;
    const struct ifaddrmsg *message = NLMSG_DATA(header);
    struct wired_link *link = NULL;
    for (size_t i = 0; i < 256; i++)
        if (state->links[i].index == message->ifa_index) { link = &state->links[i]; break; }
    if (!link || !link->carrier) return 0;
    unsigned int flags = message->ifa_flags;
    size_t size = message->ifa_family == AF_INET ? 4 : message->ifa_family == AF_INET6 ? 16 : 0;
    if (!size) return 0;
    const unsigned char *address = NULL;
    bool lifetime = true, fresh = !link->after;
    int length = IFA_PAYLOAD(header);
    for (struct rtattr *a = IFA_RTA(message); RTA_OK(a, length); a = RTA_NEXT(a, length)) {
        if (a->rta_type == IFA_LOCAL || (a->rta_type == IFA_ADDRESS && !address)) {
            if (RTA_PAYLOAD(a) != size) return -1;
            address = RTA_DATA(a);
        } else if (a->rta_type == IFA_FLAGS) {
            if (RTA_PAYLOAD(a) != sizeof(flags)) return -1;
            memcpy(&flags, RTA_DATA(a), sizeof(flags));
        } else if (a->rta_type == IFA_CACHEINFO) {
            struct ifa_cacheinfo cache;
            if (RTA_PAYLOAD(a) != sizeof(cache)) return -1;
            memcpy(&cache, RTA_DATA(a), sizeof(cache));
            lifetime = cache.ifa_prefered && cache.ifa_valid;
            fresh = !link->after || (int32_t)(cache.tstamp - link->after) > 0;
        }
    }
    if (length) return -1;
    if (address && lifetime && fresh &&
        wired_usable(message->ifa_family, address, flags, message->ifa_scope)) link->address = true;
    return 0;
}

static int wired_socket(unsigned int groups)
{
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC, NETLINK_ROUTE);
    struct sockaddr_nl local = {.nl_family = AF_NETLINK, .nl_groups = groups};
    if (fd < 0) return -1;
    if (bind(fd, (struct sockaddr *)&local, sizeof(local))) { close(fd); return -1; }
    return fd;
}

static int wired_dump(int fd, struct wired_state *state, unsigned int type, unsigned int sequence)
{
    struct { struct nlmsghdr header; struct rtgenmsg message; } request = {
        .header = {.nlmsg_len = NLMSG_LENGTH(sizeof(struct rtgenmsg)),
            .nlmsg_type = type, .nlmsg_flags = NLM_F_REQUEST | NLM_F_DUMP, .nlmsg_seq = sequence},
        .message = {.rtgen_family = AF_UNSPEC}};
    struct sockaddr_nl kernel = {.nl_family = AF_NETLINK};
    if (sendto(fd, &request, request.header.nlmsg_len, 0, (struct sockaddr *)&kernel, sizeof(kernel)) < 0) return -1;
    long long deadline = now() + 2000;
    while (!stopped && now() < deadline) {
        struct pollfd waiting = {.fd = fd, .events = POLLIN};
        if (poll(&waiting, 1, 50) < 0 && errno != EINTR) return -1;
        if (!waiting.revents) continue;
        union { struct nlmsghdr align; char bytes[32768]; } buffer;
        struct sockaddr_nl sender = {0};
        struct iovec iov = {.iov_base = buffer.bytes, .iov_len = sizeof(buffer.bytes)};
        struct msghdr message = {.msg_name = &sender, .msg_namelen = sizeof(sender), .msg_iov = &iov, .msg_iovlen = 1};
        ssize_t count = recvmsg(fd, &message, MSG_DONTWAIT);
        if (count < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (count <= 0 || sender.nl_pid || message.msg_flags & MSG_TRUNC) return -1;
        int length = count;
        for (struct nlmsghdr *h = (void *)buffer.bytes; NLMSG_OK(h, length); h = NLMSG_NEXT(h, length)) {
            if (h->nlmsg_seq != sequence) return -1;
            if (h->nlmsg_flags & NLM_F_DUMP_INTR || h->nlmsg_type == NLMSG_ERROR || h->nlmsg_type == NLMSG_OVERRUN) return -1;
            if (h->nlmsg_type == NLMSG_DONE) return 0;
            if (wired_message(state, h)) return -1;
        }
        if (length) return -1;
    }
    return -1;
}

static int wired_snapshot(struct wired_state *state)
{
    struct wired_state next = {0};
    int fd = wired_socket(0);
    if (fd < 0) return -1;
    int failed = wired_dump(fd, &next, RTM_GETLINK, 1);
    struct timespec boot = {0};
    if (clock_gettime(CLOCK_MONOTONIC, &boot)) failed = -1;
    uint32_t ticks = (uint32_t)(boot.tv_sec * 100 + boot.tv_nsec / 10000000);
    for (size_t i = 0; i < 256; i++) if (next.links[i].index) {
        struct wired_link *link = &next.links[i];
        for (size_t j = 0; j < 256; j++)
            if (state->links[j].index == link->index && !strcmp(state->links[j].name, link->name))
                link->after = state->links[j].after;
        if (!link->carrier) link->after = ticks;
    }
    if (!failed) failed = wired_dump(fd, &next, RTM_GETADDR, 2);
    close(fd);
    if (failed) return -1;
    for (size_t i = 0; i < 256; i++)
        if (next.links[i].carrier && next.links[i].address &&
            (!next.ready || next.links[i].index < next.ready)) next.ready = next.links[i].index;
    *state = next;
    return 0;
}

static int wired_events(int fd, struct wired_state *state)
{
    for (;;) {
        union { struct nlmsghdr align; char bytes[32768]; } buffer;
        struct sockaddr_nl sender = {0};
        struct iovec iov = {.iov_base = buffer.bytes, .iov_len = sizeof(buffer.bytes)};
        struct msghdr message = {.msg_name = &sender, .msg_namelen = sizeof(sender), .msg_iov = &iov, .msg_iovlen = 1};
        ssize_t count = recvmsg(fd, &message, MSG_DONTWAIT);
        if (count < 0) return errno == EAGAIN ? 0 : errno == ENOBUFS || errno == EINTR ? 1 : -1;
        if (!count || sender.nl_pid) return -1;
        if (message.msg_flags & MSG_TRUNC) return 1;
        int length = count;
        for (struct nlmsghdr *h = (void *)buffer.bytes; NLMSG_OK(h, length); h = NLMSG_NEXT(h, length)) {
            if (h->nlmsg_type == NLMSG_OVERRUN) return 1;
            if (h->nlmsg_type == RTM_DELLINK) {
                if (h->nlmsg_len < NLMSG_LENGTH(sizeof(struct ifinfomsg))) return -1;
                const struct ifinfomsg *link = NLMSG_DATA(h);
                for (size_t i = 0; i < 256; i++)
                    if (state->links[i].index == (unsigned int)link->ifi_index)
                        memset(&state->links[i], 0, sizeof(state->links[i]));
            } else if (h->nlmsg_type == RTM_NEWLINK) {
                struct wired_state event = {0};
                if (wired_message(&event, h)) return -1;
                if (event.links[0].index && !event.links[0].carrier) {
                    struct timespec boot;
                    if (clock_gettime(CLOCK_MONOTONIC, &boot)) return -1;
                    for (size_t i = 0; i < 256; i++)
                        if (state->links[i].index == event.links[0].index)
                            state->links[i].after = (uint32_t)(boot.tv_sec * 100 + boot.tv_nsec / 10000000);
                }
            }
        }
        if (length) return 1;
    }
}
#endif
