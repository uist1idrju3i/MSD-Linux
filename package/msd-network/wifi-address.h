#ifndef MSD_WIFI_ADDRESS_H
#define MSD_WIFI_ADDRESS_H

#include <arpa/inet.h>
#include <linux/if_addr.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

struct wifi_address {
    unsigned char bytes[16];
    unsigned int family;
    uint32_t created, updated;
    bool used, fresh, timed;
};

struct wifi_addresses {
    int fd;
    unsigned int interface, sequence;
    bool complete, ipv4, ipv6, fresh;
    struct wifi_address entries[256];
    struct wifi_address baseline[256];
};

static bool wifi_address_usable(unsigned int family, const void *bytes,
                                unsigned int flags, unsigned int scope)
{
    const unsigned char *a = bytes;
    if (scope != RT_SCOPE_UNIVERSE ||
        (flags & (IFA_F_TENTATIVE | IFA_F_DEPRECATED | IFA_F_DADFAILED))) return false;
    if (family == AF_INET) {
        if (!a[0] || a[0] == 127 || a[0] >= 224 ||
            (a[0] == 169 && a[1] == 254) ||
            (a[0] == 100 && (a[1] & 192) == 64) ||
            (a[0] == 192 && a[1] == 0 && ((a[2] == 0 && a[3] != 9 && a[3] != 10) || a[2] == 2)) ||
            (a[0] == 192 && a[1] == 88 && a[2] == 99) ||
            (a[0] == 198 && (a[1] == 18 || a[1] == 19)) ||
            (a[0] == 198 && a[1] == 51 && a[2] == 100) ||
            (a[0] == 203 && a[1] == 0 && a[2] == 113)) return false;
        return true;
    }
    if (family == AF_INET6)
        return ((a[0] & 254) == 252 ||
                ((a[0] & 224) == 32 &&
                 !(a[0] == 0x20 && a[1] == 1 && a[2] == 0x0d && a[3] == 0xb8) &&
                 !(a[0] == 0x3f && a[1] == 0xff && (a[2] & 0xf0) == 0)));
    return false;
}

static int wifi_address_message(struct wifi_addresses *state, const struct nlmsghdr *header)
{
    if ((header->nlmsg_flags & NLM_F_MULTI) && header->nlmsg_seq != state->sequence) return 0;
    if (header->nlmsg_type != RTM_NEWADDR && header->nlmsg_type != RTM_DELADDR &&
        header->nlmsg_seq && header->nlmsg_seq != state->sequence) return 0;
    if (header->nlmsg_type == NLMSG_DONE) {
        if (header->nlmsg_flags & NLM_F_DUMP_INTR) return -1;
        state->complete = true;
        return 0;
    }
    if (header->nlmsg_type == NLMSG_ERROR || header->nlmsg_type == NLMSG_OVERRUN) return -1;
    if (header->nlmsg_type != RTM_NEWADDR && header->nlmsg_type != RTM_DELADDR) return 0;
    if (header->nlmsg_len < NLMSG_LENGTH(sizeof(struct ifaddrmsg))) return -1;
    const struct ifaddrmsg *message = NLMSG_DATA(header);
    if (message->ifa_index != state->interface) return 0;
    unsigned int family = message->ifa_family, flags = message->ifa_flags;
    size_t size = family == AF_INET ? 4 : family == AF_INET6 ? 16 : 0;
    if (!size) return 0;
    const void *address = NULL, *local = NULL;
    bool valid_lifetime = true;
    bool timed = false;
    uint32_t created = 0, updated = 0;
    int length = IFA_PAYLOAD(header);
    for (struct rtattr *attr = IFA_RTA(message); RTA_OK(attr, length); attr = RTA_NEXT(attr, length)) {
        if (attr->rta_type == IFA_ADDRESS || attr->rta_type == IFA_LOCAL) {
            if (RTA_PAYLOAD(attr) != size) return -1;
            if (attr->rta_type == IFA_LOCAL) local = RTA_DATA(attr);
            else address = RTA_DATA(attr);
        } else if (attr->rta_type == IFA_FLAGS) {
            if (RTA_PAYLOAD(attr) != sizeof(flags)) return -1;
            memcpy(&flags, RTA_DATA(attr), sizeof(flags));
        } else if (attr->rta_type == IFA_CACHEINFO) {
            struct ifa_cacheinfo cache;
            if (RTA_PAYLOAD(attr) != sizeof(cache)) return -1;
            memcpy(&cache, RTA_DATA(attr), sizeof(cache));
            valid_lifetime = cache.ifa_valid != 0 && cache.ifa_prefered != 0;
            created = cache.cstamp;
            updated = cache.tstamp;
            timed = true;
        }
    }
    if (length) return -1;
    if (local) address = local;
    if (!address) return -1;
    bool usable = header->nlmsg_type == RTM_NEWADDR && valid_lifetime &&
                  wifi_address_usable(family, address, flags, message->ifa_scope);
    bool fresh = true;
    for (size_t i = 0; i < 256; i++) {
        const struct wifi_address *entry = &state->baseline[i];
        if (entry->used && entry->family == family && !memcmp(entry->bytes, address, size)) {
            fresh = timed && entry->timed &&
                ((int32_t)(created - entry->created) > 0 || (int32_t)(updated - entry->updated) > 0);
            break;
        }
    }
    size_t free_slot = 256;
    for (size_t i = 0; i < 256; i++) {
        struct wifi_address *entry = &state->entries[i];
        if (!entry->used) { if (free_slot == 256) free_slot = i; continue; }
        if (entry->family == family && !memcmp(entry->bytes, address, size)) {
            entry->used = usable;
            entry->fresh = usable && fresh;
            entry->created = created;
            entry->updated = updated;
            entry->timed = timed;
            return 0;
        }
    }
    if (usable) {
        if (free_slot == 256) return -1;
        struct wifi_address *entry = &state->entries[free_slot];
        memcpy(entry->bytes, address, size);
        entry->used = true;
        entry->fresh = fresh;
        entry->created = created;
        entry->updated = updated;
        entry->timed = timed;
        entry->family = family;
    }
    return 0;
}

static void wifi_address_flags(struct wifi_addresses *state)
{
    state->ipv4 = state->ipv6 = state->fresh = false;
    if (!state->complete) return;
    for (size_t i = 0; i < 256; i++) {
        if (!state->entries[i].used) continue;
        state->fresh |= state->entries[i].fresh;
        if (state->entries[i].family == AF_INET) state->ipv4 = true;
        if (state->entries[i].family == AF_INET6) state->ipv6 = true;
    }
}

static int wifi_address_dump(struct wifi_addresses *state, unsigned int interface)
{
    struct { struct nlmsghdr header; struct ifaddrmsg address; } request = {
        .header = {.nlmsg_len = NLMSG_LENGTH(sizeof(struct ifaddrmsg)),
                   .nlmsg_type = RTM_GETADDR, .nlmsg_flags = NLM_F_REQUEST | NLM_F_DUMP},
        .address = {.ifa_family = AF_UNSPEC}
    };
    struct sockaddr_nl kernel = {.nl_family = AF_NETLINK};
    state->interface = interface;
    state->complete = state->ipv4 = state->ipv6 = state->fresh = false;
    memset(state->entries, 0, sizeof(state->entries));
    request.header.nlmsg_seq = ++state->sequence;
    return sendto(state->fd, &request, request.header.nlmsg_len, 0,
                  (struct sockaddr *)&kernel, sizeof(kernel)) == (ssize_t)request.header.nlmsg_len ? 0 : -1;
}

static int wifi_address_open(struct wifi_addresses *state, unsigned int interface)
{
    struct sockaddr_nl local = {.nl_family = AF_NETLINK,
        .nl_groups = RTMGRP_IPV4_IFADDR | RTMGRP_IPV6_IFADDR};
    state->fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, NETLINK_ROUTE);
    if (state->fd < 0) return -1;
    if (bind(state->fd, (struct sockaddr *)&local, sizeof(local))) {
        close(state->fd); state->fd = -1; return -1;
    }
    state->interface = interface;
    return 0;
}

static int wifi_address_read(struct wifi_addresses *state)
{
    union { struct nlmsghdr alignment; unsigned char bytes[32768]; } buffer;
    struct sockaddr_nl source = {0};
    struct iovec vector = {.iov_base = buffer.bytes, .iov_len = sizeof(buffer.bytes)};
    struct msghdr message = {.msg_name = &source, .msg_namelen = sizeof(source),
                              .msg_iov = &vector, .msg_iovlen = 1};
    ssize_t count = recvmsg(state->fd, &message, 0);
    if (count <= 0 || (message.msg_flags & MSG_TRUNC) || source.nl_pid != 0) return -1;
    int length = (int)count;
    for (struct nlmsghdr *header = (struct nlmsghdr *)buffer.bytes;
         NLMSG_OK(header, length); header = NLMSG_NEXT(header, length))
        if (wifi_address_message(state, header)) return -1;
    if (length) return -1;
    wifi_address_flags(state);
    return 0;
}
#endif
