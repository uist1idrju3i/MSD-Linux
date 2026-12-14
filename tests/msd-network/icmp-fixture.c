#define _GNU_SOURCE
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <net/if.h>
#include <linux/ipv6.h>
#include <netinet/ip.h>
#include <netinet/ip_icmp.h>
#include <netinet/icmp6.h>
#include <netinet/ip6.h>
#include <netinet/udp.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <time.h>
#include <unistd.h>

static void fail(const char *what) { perror(what); exit(1); }

static unsigned short checksum(const void *data, size_t length)
{
    const unsigned char *p = data;
    unsigned int sum = 0;
    while (length > 1) { sum += (p[0] << 8) | p[1]; p += 2; length -= 2; }
    if (length) sum += *p << 8;
    while (sum >> 16) sum = (sum & 65535) + (sum >> 16);
    return (unsigned short)~sum;
}

static int raw(int protocol, const char *interface)
{
    int fd = socket(AF_INET, SOCK_RAW | SOCK_CLOEXEC, protocol);
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, interface, strlen(interface) + 1)) fail("raw socket");
    return fd;
}

static int raw6(int protocol, const char *interface)
{
    int fd = socket(AF_INET6, SOCK_RAW | SOCK_CLOEXEC, protocol);
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, interface, strlen(interface) + 1)) fail("raw6 socket");
    return fd;
}

static void inject6(int fd, unsigned int type, const unsigned char *quote, size_t length, const struct sockaddr_in6 *peer)
{
    unsigned char packet[512] = {0};
    struct icmp6_hdr header = {.icmp6_type = type};
    header.icmp6_mtu = htonl(1280);
    size_t offset = sizeof(header);
    memcpy(packet, &header, sizeof(header));
    if (type == ND_REDIRECT) {
        struct nd_redirect redirect = {0};
        redirect.nd_rd_hdr.icmp6_type = ND_REDIRECT;
        inet_pton(AF_INET6, "fe80::ff:fe00:100", &redirect.nd_rd_target);
        inet_pton(AF_INET6, "2001:db8:77::1", &redirect.nd_rd_dst);
        memcpy(packet, &redirect, sizeof(redirect));
        offset = sizeof(redirect) + 8;
        packet[sizeof(redirect)] = ND_OPT_REDIRECTED_HEADER;
        packet[sizeof(redirect) + 1] = (8 + length) / 8;
    }
    if (length > sizeof(packet) - offset) fail("quote6 length");
    memcpy(packet + offset, quote, length);
    if (sendto(fd, packet, offset + length, 0, (const struct sockaddr *)peer, sizeof(*peer)) < 0) fail("inject6");
    printf("ICMP6_FIXTURE_SENT type=%u code=0\n", type);
    fflush(stdout);
}

static void receive6(int incoming, int outgoing, int redirects)
{
    unsigned char quote[512];
    struct sockaddr_in6 peer;
    socklen_t peer_length = sizeof(peer);
    ssize_t size = recvfrom(incoming, quote + sizeof(struct ip6_hdr), sizeof(quote) - sizeof(struct ip6_hdr),
                            0, (struct sockaddr *)&peer, &peer_length);
    if (size < (ssize_t)sizeof(struct udphdr) || size > 200) return;
    struct udphdr udp;
    memcpy(&udp, quote + sizeof(struct ip6_hdr), sizeof(udp));
    if (ntohs(udp.dest) != 40077) return;
    struct ip6_hdr ip = {0};
    ip.ip6_flow = htonl(6u << 28);
    ip.ip6_plen = htons(size);
    ip.ip6_nxt = IPPROTO_UDP;
    ip.ip6_hlim = 64;
    ip.ip6_src = peer.sin6_addr;
    inet_pton(AF_INET6, "2001:db8:77::1", &ip.ip6_dst);
    memcpy(quote, &ip, sizeof(ip));
    size_t length = sizeof(ip) + size;
    inject6(outgoing, ICMP6_PACKET_TOO_BIG, quote, length, &peer);
    inject6(outgoing, ICMP6_ECHO_REQUEST, quote, length, &peer);
    inject6(redirects, ND_REDIRECT, quote, length, &peer);
}

static void inject(int fd, unsigned int type, unsigned int code, const unsigned char *quote, size_t length)
{
    unsigned char packet[512] = {0};
    struct icmphdr header = {.type = type, .code = code};
    if (type == ICMP_DEST_UNREACH) header.un.frag.mtu = htons(800);
    if (type == ICMP_REDIRECT) inet_pton(AF_INET, "10.77.0.9", &header.un.gateway);
    if (type == ICMP_ECHO) { header.un.echo.id = htons(0x7351); header.un.echo.sequence = htons(1); }
    memcpy(packet, &header, sizeof(header));
    if (length > sizeof(packet) - sizeof(header)) fail("quote length");
    memcpy(packet + sizeof(header), quote, length);
    unsigned short sum = htons(checksum(packet, sizeof(header) + length));
    memcpy(packet + 2, &sum, sizeof(sum));
    struct iphdr original;
    memcpy(&original, quote, sizeof(original));
    struct sockaddr_in peer = {.sin_family = AF_INET, .sin_addr.s_addr = original.saddr};
    if (sendto(fd, packet, sizeof(header) + length, 0, (struct sockaddr *)&peer, sizeof(peer)) < 0) fail("inject");
    printf("ICMP_FIXTURE_SENT type=%u code=%u\n", type, code);
    fflush(stdout);
}

static void server(void)
{
    int config = socket(AF_INET6, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct in6_ifreq address6 = {.ifr6_prefixlen = 64, .ifr6_ifindex = if_nametoindex("wlan1")};
    inet_pton(AF_INET6, "2001:db8:77::1", &address6.ifr6_addr);
    if (config < 0 || ioctl(config, SIOCSIFADDR, &address6)) fail("AP IPv6 address");
    close(config);
    config = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct ifreq address4 = {0};
    strcpy(address4.ifr_name, "wlan1:icmp");
    struct sockaddr_in *alias = (struct sockaddr_in *)&address4.ifr_addr;
    alias->sin_family = AF_INET;
    inet_pton(AF_INET, "10.77.0.4", &alias->sin_addr);
    if (config < 0 || ioctl(config, SIOCSIFADDR, &address4)) fail("AP expired-flow address");
    alias->sin_addr.s_addr = htonl(0xffffff00);
    if (ioctl(config, SIOCSIFNETMASK, &address4)) fail("AP alias netmask");
    close(config);
    int incoming = raw(IPPROTO_UDP, "wlan1"), outgoing = raw(IPPROTO_ICMP, "wlan1");
    struct sockaddr_in source4 = {.sin_family = AF_INET, .sin_addr.s_addr = inet_addr("10.77.0.1")};
    if (bind(outgoing, (struct sockaddr *)&source4, sizeof(source4))) fail("ICMP source");
    int listener = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(40077)};
    if (listener < 0 || bind(listener, (struct sockaddr *)&local, sizeof(local))) fail("UDP listener");
    int incoming6 = raw6(IPPROTO_UDP, "wlan1"), outgoing6 = raw6(IPPROTO_ICMPV6, "wlan1");
    int redirects6 = raw6(IPPROTO_ICMPV6, "wlan1"), hops = 255, freebind = 1;
    struct sockaddr_in6 linklocal = {.sin6_family = AF_INET6, .sin6_scope_id = if_nametoindex("wlan1")};
    inet_pton(AF_INET6, "fe80::ff:fe00:100", &linklocal.sin6_addr);
    if (setsockopt(redirects6, IPPROTO_IPV6, IPV6_FREEBIND, &freebind, sizeof(freebind)) ||
        bind(redirects6, (struct sockaddr *)&linklocal, sizeof(linklocal)) ||
        setsockopt(redirects6, IPPROTO_IPV6, IPV6_UNICAST_HOPS, &hops, sizeof(hops))) fail("redirect6 socket");
    struct sockaddr_in6 source6 = {.sin6_family = AF_INET6};
    inet_pton(AF_INET6, "2001:db8:77::1", &source6.sin6_addr);
    if (setsockopt(outgoing6, IPPROTO_IPV6, IPV6_FREEBIND, &freebind, sizeof(freebind)) ||
        bind(outgoing6, (struct sockaddr *)&source6, sizeof(source6))) fail("ICMP6 source");
    int listener6 = socket(AF_INET6, SOCK_DGRAM | SOCK_CLOEXEC, 0), one = 1;
    struct sockaddr_in6 local6 = {.sin6_family = AF_INET6, .sin6_port = htons(40077)};
    if (listener6 < 0 || setsockopt(listener6, IPPROTO_IPV6, IPV6_V6ONLY, &one, sizeof(one)) ||
        bind(listener6, (struct sockaddr *)&local6, sizeof(local6))) fail("UDP6 listener");
    puts("ICMP_FIXTURE_READY=1");
    fflush(stdout);
    for (;;) {
        struct pollfd ready[] = {{.fd = incoming, .events = POLLIN}, {.fd = incoming6, .events = POLLIN}};
        if (poll(ready, 2, -1) < 0) { if (errno == EINTR) continue; fail("poll"); }
        if (ready[1].revents & POLLIN) receive6(incoming6, outgoing6, redirects6);
        if (!(ready[0].revents & POLLIN)) continue;
        unsigned char packet[2048];
        ssize_t size = recv(incoming, packet, sizeof(packet), 0);
        if (size < 0 && errno == EINTR) continue;
        if (size < (ssize_t)sizeof(struct iphdr)) continue;
        struct iphdr ip;
        memcpy(&ip, packet, sizeof(ip));
        size_t offset = ip.ihl * 4u;
        if (offset < sizeof(ip) || (size_t)size < offset + sizeof(struct udphdr)) continue;
        struct udphdr udp;
        memcpy(&udp, packet + offset, sizeof(udp));
        if (ntohs(udp.dest) != 40077 || size > 200) continue;
        if (ip.daddr == inet_addr("10.77.0.4")) sleep(3);
        inject(outgoing, ICMP_DEST_UNREACH, ICMP_FRAG_NEEDED, packet, size);
        inject(outgoing, ICMP_ECHO, 0, packet, size);
        inject(outgoing, ICMP_REDIRECT, ICMP_REDIR_HOST, packet, size);
    }
}

static int client(int expired)
{
    int incoming = raw(IPPROTO_ICMP, "wlan0");
    int udp = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct sockaddr_in peer = {.sin_family = AF_INET, .sin_port = htons(40077)};
    inet_pton(AF_INET, expired ? "10.77.0.4" : "10.77.0.1", &peer.sin_addr);
    if (udp < 0 || connect(udp, (struct sockaddr *)&peer, sizeof(peer))) fail("UDP connect");
    int before, after;
    socklen_t length = sizeof(before);
    if (getsockopt(udp, IPPROTO_IP, IP_MTU, &before, &length)) fail("initial PMTU");
    unsigned char payload[32] = {0};
    if (send(udp, payload, sizeof(payload), 0) != (ssize_t)sizeof(payload)) fail("UDP probe");
    int fragment = 0, echo = 0, redirect = 0;
    time_t deadline = time(NULL) + (expired ? 6 : 4);
    while (time(NULL) < deadline) {
        struct pollfd waiting = {.fd = incoming, .events = POLLIN};
        if (poll(&waiting, 1, 100) <= 0) continue;
        unsigned char packet[2048];
        ssize_t size = recv(incoming, packet, sizeof(packet), 0);
        if (size < (ssize_t)sizeof(struct iphdr)) continue;
        struct iphdr ip;
        memcpy(&ip, packet, sizeof(ip));
        size_t offset = ip.ihl * 4u;
        if (ip.saddr != inet_addr("10.77.0.1") || offset < sizeof(ip) || (size_t)size < offset + sizeof(struct icmphdr)) continue;
        struct icmphdr icmp;
        memcpy(&icmp, packet + offset, sizeof(icmp));
        fragment += icmp.type == ICMP_DEST_UNREACH && icmp.code == ICMP_FRAG_NEEDED;
        echo += icmp.type == ICMP_ECHO;
        redirect += icmp.type == ICMP_REDIRECT;
    }
    if (getsockopt(udp, IPPROTO_IP, IP_MTU, &after, &length)) fail("final PMTU");
    printf("ICMP_PMTU case=%s before=%d after=%d frag_needed=%d echo=%d redirect=%d\n", expired ? "expired" : "tracked", before, after, fragment, echo, redirect);
    return !(fragment > 0 && before > after && after == 800 && !echo && !redirect);
}

static int client6(void)
{
    int incoming = raw6(IPPROTO_ICMPV6, "wlan0");
    int udp = socket(AF_INET6, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct sockaddr_in6 peer = {.sin6_family = AF_INET6, .sin6_port = htons(40077)};
    inet_pton(AF_INET6, "2001:db8:77::1", &peer.sin6_addr);
    if (udp < 0 || connect(udp, (struct sockaddr *)&peer, sizeof(peer))) fail("UDP6 connect");
    int before, after;
    socklen_t length = sizeof(before);
    if (getsockopt(udp, IPPROTO_IPV6, IPV6_MTU, &before, &length)) fail("initial PMTU6");
    unsigned char payload[32] = {0};
    if (send(udp, payload, sizeof(payload), 0) != (ssize_t)sizeof(payload)) fail("UDP6 probe");
    int ptb = 0, echo = 0, redirect = 0;
    time_t deadline = time(NULL) + 4;
    while (time(NULL) < deadline) {
        struct pollfd waiting = {.fd = incoming, .events = POLLIN};
        if (poll(&waiting, 1, 100) <= 0) continue;
        unsigned char packet[2048];
        struct sockaddr_in6 from;
        socklen_t from_length = sizeof(from);
        ssize_t size = recvfrom(incoming, packet, sizeof(packet), 0, (struct sockaddr *)&from, &from_length);
        if (size < (ssize_t)sizeof(struct icmp6_hdr)) continue;
        if (memcmp(&from.sin6_addr, &peer.sin6_addr, sizeof(peer.sin6_addr)) && !IN6_IS_ADDR_LINKLOCAL(&from.sin6_addr)) continue;
        ptb += packet[0] == ICMP6_PACKET_TOO_BIG;
        echo += packet[0] == ICMP6_ECHO_REQUEST;
        redirect += packet[0] == ND_REDIRECT;
    }
    if (getsockopt(udp, IPPROTO_IPV6, IPV6_MTU, &after, &length)) fail("final PMTU6");
    printf("ICMP6_PMTU before=%d after=%d packet_too_big=%d echo=%d redirect=%d\n", before, after, ptb, echo, redirect);
    return !(ptb > 0 && before > after && after == 1280 && !echo && !redirect);
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "server-ns")) {
        char *end, path[64];
        errno = 0;
        long pid = strtol(argv[2], &end, 10);
        if (errno || *end || pid <= 1 || pid > INT_MAX) return 2;
        pid_t parent = getppid();
        if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) fail("parent");
        snprintf(path, sizeof(path), "/proc/%ld/ns/net", pid);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0 || setns(fd, CLONE_NEWNET)) fail("AP namespace");
        close(fd);
        server();
    }
    if (argc != 2) return 2;
    if (!strcmp(argv[1], "server")) server();
    else if (!strcmp(argv[1], "client")) return client(0);
    else if (!strcmp(argv[1], "client-expired")) return client(1);
    else if (!strcmp(argv[1], "client6")) return client6();
    else if (!strcmp(argv[1], "selftest")) {
        unsigned char packet[] = {8, 0, 0, 0, 0x73, 0x51, 0, 1, 0x42};
        assert(checksum(packet, 0) == 65535);
        unsigned short sum = htons(checksum(packet, sizeof(packet)));
        memcpy(packet + 2, &sum, sizeof(sum));
        assert(!checksum(packet, sizeof(packet)));
        packet[0] ^= 1;
        assert(checksum(packet, sizeof(packet)));
        puts("ICMP_CHECKSUM_SELFTEST=PASS");
    } else return 2;
    return 0;
}
