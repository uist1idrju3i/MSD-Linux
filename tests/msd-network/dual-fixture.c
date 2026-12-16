#define _GNU_SOURCE
#include <ifaddrs.h>
#include <netdb.h>
#include <linux/rtnetlink.h>
#include <sys/resource.h>
static void dual_services(void);
static void dual_uplink_move(pid_t pid);
#define main fixture_main
#include "dual-source.c"
#undef main

static void address(const char *ip, int family, struct sockaddr_storage *storage)
{
    memset(storage, 0, sizeof(*storage));
    storage->ss_family = family;
    void *target = family == AF_INET ? (void *)&((struct sockaddr_in *)storage)->sin_addr :
                                      (void *)&((struct sockaddr_in6 *)storage)->sin6_addr;
    if (inet_pton(family, ip, target) != 1) die("address");
}

static void server(int family)
{
    int fd = socket(family, SOCK_STREAM, 0), yes = 1;
    struct sockaddr_storage addr = {.ss_family = family};
    socklen_t size = family == AF_INET ? sizeof(struct sockaddr_in) : sizeof(struct sockaddr_in6);
    if (family == AF_INET) ((struct sockaddr_in *)&addr)->sin_port = htons(18080);
    else {
        ((struct sockaddr_in6 *)&addr)->sin6_port = htons(18080);
        if (setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, &yes, sizeof(yes))) die("v6 only");
    }
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) ||
        bind(fd, (void *)&addr, size) || listen(fd, 8)) die("listen");
    for (;;) {
        struct sockaddr_storage peer;
        socklen_t length = sizeof(peer);
        int client = accept(fd, (void *)&peer, &length);
        if (client < 0) continue;
        char host[NI_MAXHOST], reply[256];
        if (!getnameinfo((void *)&peer, length, host, sizeof(host), NULL, 0, NI_NUMERICHOST)) {
            int count = snprintf(reply, sizeof(reply), "path=wifi peer=%s\n", host);
            (void)write(client, reply, (size_t)count);
        }
        close(client);
    }
}

static void execute(const char *family, const char *ip, const char *device)
{
    pid_t child = fork();
    int status;
    if (child < 0) die("address fork");
    if (!child) {
        execl("/run/hwsim/busybox", "ip", family, "addr", "add", ip, "dev", device, (char *)NULL);
        _exit(127);
    }
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) die("address command");
}

static void dual_services(void)
{
    char endpoint[80];
    FILE *file = fopen("/run/hwsim/endpoint", "r");
    if (!file || fscanf(file, "%64s", endpoint) != 1 || fclose(file)) die("endpoint");
    strcat(endpoint, "/32");
    execute("-4", endpoint, "lo");
    execute("-6", "2001:db8:88::2/128", "lo");
    execute("-6", "2001:db8:77::1/64", "wlan1");
    execute("-4", "10.78.0.15/24", "uplink0");
    execute("-6", "fec0:78::15/64", "uplink0");
    int status;
    pid_t child = fork();
    if (child < 0) die("uplink setup fork");
    if (!child) {
        execl("/bin/sh", "sh", "-ec",
              "ip link set uplink0 up; ip link set lo up; "
              "ip route add default via 10.78.0.2 dev uplink0; "
              "ip -6 route add default via fec0:78::2 dev uplink0; "
              "echo 1 > /proc/sys/net/ipv4/ip_forward; "
              "echo 1 > /proc/sys/net/ipv6/conf/all/forwarding; "
              "nft add table ip dualnat; "
              "nft 'add chain ip dualnat post { type nat hook postrouting priority srcnat; policy accept; }'; "
              "nft add rule ip dualnat post oifname uplink0 masquerade; "
              "nft add table ip6 dualnat; "
              "nft 'add chain ip6 dualnat post { type nat hook postrouting priority srcnat; policy accept; }'; "
              "nft add rule ip6 dualnat post oifname uplink0 masquerade", (char *)NULL);
        _exit(127);
    }
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) die("uplink setup");
    for (int family = AF_INET; family <= AF_INET6; family += AF_INET6 - AF_INET) {
        pid_t parent = getpid(), child = fork();
        if (child < 0) die("server fork");
        if (!child) {
            if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(1);
            server(family);
            _exit(1);
        }
    }
}

static void dual_uplink_move(pid_t pid)
{
    FILE *file = fopen("/run/hwsim/ap-netns.pid", "w");
    if (!file || fprintf(file, "%ld\n", (long)pid) < 0 || fclose(file)) die("AP namespace pid");
    struct nl_sock *sock = nl_socket_alloc();
    struct nl_msg *message = nlmsg_alloc_simple(RTM_NEWLINK, NLM_F_REQUEST | NLM_F_ACK);
    struct ifinfomsg link = {.ifi_family = AF_UNSPEC, .ifi_index = (int)if_nametoindex("uplink0")};
    if (!sock || !message || !link.ifi_index || nl_connect(sock, NETLINK_ROUTE) ||
        nlmsg_append(message, &link, sizeof(link), NLMSG_ALIGNTO) ||
        nla_put_u32(message, IFLA_NET_NS_PID, (unsigned int)pid) ||
        nl_send_auto(sock, message) < 0 || nl_wait_for_ack(sock)) die("move fixture uplink");
    nlmsg_free(message); nl_socket_free(sock);
}

static int probe(const char *destination)
{
    int family = strchr(destination, ':') ? AF_INET6 : AF_INET;
    int fd = socket(family, SOCK_STREAM, 0);
    struct sockaddr_storage remote, local;
    socklen_t length = sizeof(local);
    struct timeval timeout = {.tv_sec = 3};
    address(destination, family, &remote);
    if (family == AF_INET) ((struct sockaddr_in *)&remote)->sin_port = htons(18080);
    else ((struct sockaddr_in6 *)&remote)->sin6_port = htons(18080);
    alarm(5);
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
        connect(fd, (void *)&remote, family == AF_INET ? sizeof(struct sockaddr_in) : sizeof(struct sockaddr_in6)) ||
        getsockname(fd, (void *)&local, &length)) return 1;
    char host[NI_MAXHOST], reply[256] = {0};
    ssize_t count = read(fd, reply, sizeof(reply) - 1);
    if (count <= 0 || getnameinfo((void *)&local, length, host, sizeof(host), NULL, 0, NI_NUMERICHOST)) return 1;
    char interface[IFNAMSIZ] = "unknown";
    struct ifaddrs *addresses;
    if (getifaddrs(&addresses)) return 1;
    for (struct ifaddrs *entry = addresses; entry; entry = entry->ifa_next) {
        if (!entry->ifa_addr || entry->ifa_addr->sa_family != family) continue;
        const void *found = family == AF_INET ? (void *)&((struct sockaddr_in *)entry->ifa_addr)->sin_addr :
                                               (void *)&((struct sockaddr_in6 *)entry->ifa_addr)->sin6_addr;
        const void *chosen = family == AF_INET ? (void *)&((struct sockaddr_in *)&local)->sin_addr :
                                                (void *)&((struct sockaddr_in6 *)&local)->sin6_addr;
        if (!memcmp(found, chosen, family == AF_INET ? 4 : 16)) {
            snprintf(interface, sizeof(interface), "%s", entry->ifa_name);
            break;
        }
    }
    freeifaddrs(addresses);
    printf("DUAL_TCP family=%d interface=%s source=%s %s", family == AF_INET ? 4 : 6,
           interface, host, reply);
    close(fd);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "dns-log-limit")) {
        char *end;
        errno = 0;
        long pid = strtol(argv[2], &end, 10);
        struct rlimit limit = {1048576, 1048576};
        if (errno || *end || pid <= 0 || (pid_t)pid != pid) return 2;
        if (prlimit((pid_t)pid, RLIMIT_FSIZE, &limit, NULL)) die("DNS diagnostic log limit");
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "probe")) return probe(argv[2]);
    if (argc >= 4 && !strcmp(argv[1], "namespace")) {
        char path[80], *end;
        long pid = strtol(argv[2], &end, 10);
        if (*end || pid <= 0) return 2;
        snprintf(path, sizeof(path), "/proc/%ld/ns/net", pid);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0 || setns(fd, CLONE_NEWNET)) die("enter AP namespace");
        close(fd);
        execv(argv[3], argv + 3);
        die("AP command");
    }
    return fixture_main(argc, argv);
}
