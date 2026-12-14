#include <netinet/icmp6.h>

static void start_ra(void)
{
    pid_t parent = getpid(), child = fork();
    if (child < 0) die("RA fork");
    if (child) return;
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(1);
    int fd = socket(AF_INET6, SOCK_RAW, IPPROTO_ICMPV6);
    unsigned int index = if_nametoindex("wlan1");
    int hops = 255;
    if (fd < 0 || !index || setsockopt(fd, IPPROTO_IPV6, IPV6_MULTICAST_IF, &index, sizeof(index)) ||
        setsockopt(fd, IPPROTO_IPV6, IPV6_MULTICAST_HOPS, &hops, sizeof(hops))) die("RA socket");
    struct {
        struct nd_router_advert ra;
        struct nd_opt_prefix_info prefix;
        struct nd_opt_mtu mtu;
        unsigned char dns[24], search[24], unknown[8];
    } packet = {.ra = {.nd_ra_type = ND_ROUTER_ADVERT, .nd_ra_curhoplimit = 64},
        .prefix = {.nd_opt_pi_type = ND_OPT_PREFIX_INFORMATION, .nd_opt_pi_len = 4,
                   .nd_opt_pi_prefix_len = 64, .nd_opt_pi_flags_reserved = 0xc0},
        .mtu = {.nd_opt_mtu_type = ND_OPT_MTU, .nd_opt_mtu_len = 1},
        .dns = {25, 3}, .search = {31, 3, 0, 0, 0, 0, 1, 44, 6, 'p','o','i','s','o','n',7,'i','n','v','a','l','i','d',0},
        .unknown = {253, 1, 0xde, 0xad, 0xbe, 0xef, 0, 0}};
    packet.ra.nd_ra_router_lifetime = htons(300);
    packet.prefix.nd_opt_pi_valid_time = htonl(600);
    packet.prefix.nd_opt_pi_preferred_time = htonl(300);
    packet.mtu.nd_opt_mtu_mtu = htonl(1400);
    uint32_t lifetime = htonl(300);
    memcpy(packet.dns + 4, &lifetime, 4);
    if (inet_pton(AF_INET6, "2001:db8:77::", &packet.prefix.nd_opt_pi_prefix) != 1 ||
        inet_pton(AF_INET6, "2001:db8:77::53", packet.dns + 8) != 1) die("RA addresses");
    struct sockaddr_in6 destination = {.sin6_family = AF_INET6, .sin6_scope_id = index};
    inet_pton(AF_INET6, "ff02::1", &destination.sin6_addr);
    sleep(5);
    for (;;) {
        if (sendto(fd, &packet, sizeof(packet), 0, (struct sockaddr *)&destination, sizeof(destination)) < 0)
            perror("RA send");
        else { puts("DHCP_LIMITS_RA_SENT prefix=2001:db8:77::/64 dns=2001:db8:77::53 search=poison.invalid unknown=253"); fflush(stdout); }
        sleep(2);
    }
}
