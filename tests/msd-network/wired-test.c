#define main monitor_command_main
#include "../../package/msd-network/monitor.c"
#undef main
#include <assert.h>

int main(void)
{
    unsigned char address[16];
    assert(inet_pton(AF_INET, "10.0.0.2", address) == 1);
    assert(wired_usable(AF_INET, address, 0, RT_SCOPE_UNIVERSE));
    assert(!wired_usable(AF_INET, address, IFA_F_TENTATIVE, RT_SCOPE_UNIVERSE));
    assert(!wired_usable(AF_INET, address, IFA_F_DADFAILED, RT_SCOPE_UNIVERSE));
    assert(!wired_usable(AF_INET, address, IFA_F_DEPRECATED, RT_SCOPE_UNIVERSE));
    assert(inet_pton(AF_INET, "169.254.1.2", address) == 1);
    assert(!wired_usable(AF_INET, address, 0, RT_SCOPE_UNIVERSE));
    assert(inet_pton(AF_INET6, "fe80::1", address) == 1);
    assert(!wired_usable(AF_INET6, address, 0, RT_SCOPE_LINK));
    assert(inet_pton(AF_INET6, "fd00::1", address) == 1);
    assert(wired_usable(AF_INET6, address, 0, RT_SCOPE_UNIVERSE));
    struct wired_state state = {.links = {{.index = 11, .name = "eth0"}}};
    struct address_packet {
        struct nlmsghdr header;
        struct ifaddrmsg message;
        struct rtattr attr;
        unsigned char bytes[4];
    } packet = {.header = {.nlmsg_len = sizeof(packet), .nlmsg_type = RTM_NEWADDR},
        .message = {.ifa_family = AF_INET, .ifa_index = 11, .ifa_scope = RT_SCOPE_UNIVERSE},
        .attr = {.rta_len = RTA_LENGTH(4), .rta_type = IFA_LOCAL}, .bytes = {10, 0, 0, 2}};
    assert(!wired_message(&state, &packet.header));
    assert(!state.links[0].address);
    state.links[0].carrier = true;
    state.links[0].after = 100;
    assert(!wired_message(&state, &packet.header));
    assert(!state.links[0].address);
    state.links[0].after = 0;
    assert(!wired_message(&state, &packet.header));
    assert(state.links[0].address);
    int pair[2];
    assert(!socketpair(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK, 0, pair));
    struct {
        struct nlmsghdr header;
        struct ifinfomsg message;
        struct rtattr name;
        char bytes[8];
        struct rtattr carrier;
        unsigned char value[4];
    } carrier_down = {.header = {.nlmsg_len = sizeof(carrier_down), .nlmsg_type = RTM_NEWLINK},
        .message = {.ifi_index = 11, .ifi_flags = IFF_UP | IFF_RUNNING},
        .name = {.rta_len = RTA_LENGTH(5), .rta_type = IFLA_IFNAME}, .bytes = "eth0",
        .carrier = {.rta_len = RTA_LENGTH(1), .rta_type = IFLA_CARRIER}};
    assert(send(pair[0], &carrier_down, sizeof(carrier_down), 0) == sizeof(carrier_down));
    assert(!wired_events(pair[1], &state));
    assert(state.links[0].after);
    struct wired_state snapshot = {.links = {{.after = state.links[0].after}}};
    assert(!wired_message(&snapshot, &carrier_down.header));
    assert(!snapshot.links[0].carrier);
    assert(!wired_message(&snapshot, &packet.header));
    assert(!snapshot.links[0].address);
    puts("WIRED_CARRIER_ONLY_STALE_ADDRESS=PASS");
    struct { struct nlmsghdr header; struct ifinfomsg message; } removed = {
        .header = {.nlmsg_len = NLMSG_LENGTH(sizeof(struct ifinfomsg)), .nlmsg_type = RTM_DELLINK},
        .message = {.ifi_index = 11}};
    assert(send(pair[0], &removed, sizeof(removed), 0) == sizeof(removed));
    assert(!wired_events(pair[1], &state));
    assert(!state.links[0].index);
    assert(!wired_message(&state, &packet.header));
    assert(!state.links[0].address);
    struct {
        struct nlmsghdr header;
        struct ifinfomsg message;
        struct rtattr name;
        char bytes[8];
    } reused = {.header = {.nlmsg_len = sizeof(reused), .nlmsg_type = RTM_NEWLINK},
        .message = {.ifi_index = 11, .ifi_flags = IFF_UP | IFF_RUNNING},
        .name = {.rta_len = RTA_LENGTH(5), .rta_type = IFLA_IFNAME}, .bytes = "eth0"};
    assert(!wired_message(&state, &reused.header));
    assert(state.links[0].index == 11 && state.links[0].carrier && !state.links[0].address);
    struct {
        struct address_packet address;
        struct rtattr attr;
        struct ifa_cacheinfo cache;
    } timed = {.address = packet, .attr = {.rta_len = RTA_LENGTH(sizeof(struct ifa_cacheinfo)),
                                         .rta_type = IFA_CACHEINFO},
        .cache = {.ifa_prefered = 1, .ifa_valid = 1, .tstamp = 99}};
    timed.address.header.nlmsg_len = sizeof(timed);
    state.links[0].after = 100;
    assert(!wired_message(&state, &timed.address.header));
    assert(!state.links[0].address);
    timed.cache.tstamp = 100;
    timed.cache.ifa_prefered = 0;
    assert(!wired_message(&state, &timed.address.header));
    assert(!state.links[0].address);
    timed.cache.ifa_prefered = 1;
    assert(!wired_message(&state, &timed.address.header));
    assert(!state.links[0].address);
    timed.cache.tstamp = 101;
    assert(!wired_message(&state, &timed.address.header));
    assert(state.links[0].address);
    struct nlmsghdr lost = {.nlmsg_len = sizeof(lost), .nlmsg_type = NLMSG_OVERRUN};
    assert(send(pair[0], &lost, sizeof(lost), 0) == sizeof(lost));
    assert(wired_events(pair[1], &state) == 1);
    close(pair[0]); close(pair[1]);
    packet.header.nlmsg_len = 1;
    assert(wired_message(&state, &packet.header));
    puts("WIRED_CARRIER_ADDRESS_REUSE_LOSS=PASS");
    return 0;
}
