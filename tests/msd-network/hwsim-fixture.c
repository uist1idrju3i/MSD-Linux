#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/nl80211.h>
#include <net/if.h>
#include <netlink/genl/ctrl.h>
#include <netlink/genl/genl.h>
#include <netlink/msg.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static void die(const char *what)
{
    perror(what);
    exit(1);
}

static long now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) die("clock");
    return ts.tv_sec;
}

static pid_t ap_pid;
static void ap_address(void);
static void start_dhcp(void);
#include "hwsim-ra.h"
static void stop_ap(int sig)
{
    (void)sig;
    if (ap_pid > 0) kill(ap_pid, SIGTERM);
}

static int ap(const char *binary, const char *config, int dhcp)
{
    int ready[2], go[2], status;
    char c, path[80];
    if (pipe(ready) || pipe(go)) die("pipe");
    ap_pid = fork();
    if (ap_pid < 0) die("fork");
    if (!ap_pid) {
        close(ready[0]); close(go[1]);
        if (prctl(PR_SET_PDEATHSIG, SIGTERM) || getppid() == 1 ||
            unshare(CLONE_NEWNET)) die("AP network namespace");
        if (write(ready[1], "r", 1) != 1 || read(go[0], &c, 1) != 1)
            die("AP synchronization");
        close(ready[1]); close(go[0]);
        if (dhcp >= 0) ap_address();
        if (dhcp > 0) start_dhcp();
        execl(binary, binary, "-d", config, (char *)NULL);
        die("hostapd exec");
    }
    close(ready[1]); close(go[0]);
    signal(SIGTERM, stop_ap); signal(SIGINT, stop_ap);
    if (read(ready[0], &c, 1) != 1) die("AP ready");
    snprintf(path, sizeof(path), "/proc/%ld/ns/net", (long)ap_pid);
    int netns = open(path, O_RDONLY | O_CLOEXEC);
    FILE *index = fopen("/sys/class/net/wlan1/phy80211/index", "r");
    unsigned int phy;
    if (netns < 0 || !index || fscanf(index, "%u", &phy) != 1) die("AP phy");
    fclose(index);
    struct nl_sock *sock = nl_socket_alloc();
    struct nl_msg *msg = nlmsg_alloc();
    if (!sock || !msg || genl_connect(sock)) die("generic netlink");
    int family = genl_ctrl_resolve(sock, "nl80211");
    if (family < 0 || !genlmsg_put(msg, 0, 0, family, 0, 0, NL80211_CMD_SET_WIPHY_NETNS, 0) ||
        nla_put_u32(msg, NL80211_ATTR_WIPHY, phy) ||
        nla_put_u32(msg, NL80211_ATTR_NETNS_FD, netns) ||
        nl_send_auto(sock, msg) < 0 || nl_wait_for_ack(sock) < 0) {
        stop_ap(0);
        die("move AP phy");
    }
    close(netns); nlmsg_free(msg); nl_socket_free(sock);
    printf("HWSIM_AP_NETNS pid=%ld phy=%u\n", (long)ap_pid, phy);
    if (write(go[1], "g", 1) != 1) die("AP go");
    close(ready[0]); close(go[1]);
    while (waitpid(ap_pid, &status, 0) < 0) if (errno != EINTR) die("wait AP");
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}

static char local[100];
static void cleanup(void) { unlink(local); }

static int control(const char *path)
{
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) die("control socket");
    snprintf(local, sizeof(local), "/run/hwsim-control/client-%ld", (long)getpid());
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", local);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr))) die("control bind");
    atexit(cleanup);
    if (chown(local, 202, 202) || chmod(local, 0600)) die("control permissions");
    if (strlen(path) >= sizeof(addr.sun_path)) die("control path");
    strcpy(addr.sun_path, path);
    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr))) die("control connect");
    return fd;
}

static int receive(int fd, char *buf, size_t size, int timeout)
{
    struct pollfd pfd = {.fd = fd, .events = POLLIN};
    if (poll(&pfd, 1, timeout) != 1) return -1;
    ssize_t len = recv(fd, buf, size - 1, 0);
    if (len <= 0) return -1;
    buf[len] = 0;
    return 0;
}

static void request(int fd, const char *cmd, char *reply, size_t size)
{
    if (send(fd, cmd, strlen(cmd), 0) != (ssize_t)strlen(cmd)) die("control send");
    long end = now() + 10;
    do {
        if (receive(fd, reply, size, 1000)) continue;
        if (reply[0] != '<') return;
        printf("EVENT %s\n", reply);
    } while (now() < end);
    errno = ETIMEDOUT;
    die("control timeout");
}

static void ok(int fd, const char *cmd)
{
    char reply[8192];
    request(fd, cmd, reply, sizeof(reply));
    if (strcmp(reply, "OK\n")) { fprintf(stderr, "control request refused\n"); exit(1); }
}

static int test(const char *mode)
{
    int negative = !strcmp(mode, "nonpmf"), wrong = !strcmp(mode, "wrong");
    int sae = !strcmp(mode, "sae");
    char reply[8192], cmd[256];
    int fd = control("/run/msd-network/wifi/ctrl/wlan0");
    ok(fd, "REMOVE_NETWORK all");
    ok(fd, "ATTACH");
    request(fd, "ADD_NETWORK", reply, sizeof(reply));
    char *end;
    long id = strtol(reply, &end, 10);
    if (id < 0 || strcmp(end, "\n")) die("network ID");
    const char *fields[] = {"ssid 687773696d2d66697874757265", "proto RSN",
        "pairwise CCMP", "group CCMP", "ieee80211w 2", "scan_ssid 1",
        sae ? "key_mgmt SAE" : "key_mgmt WPA-PSK",
        sae ? "sae_password \"fixture-only-4578\"" :
        wrong ? "psk \"fixture-wrong-4578\"" : "psk \"fixture-only-4578\""};
    for (size_t i = 0; i < sizeof(fields) / sizeof(fields[0]); i++) {
        snprintf(cmd, sizeof(cmd), "SET_NETWORK %ld %s", id, fields[i]);
        ok(fd, cmd);
    }
    snprintf(cmd, sizeof(cmd), "SELECT_NETWORK %ld", id);
    ok(fd, cmd);
    long start = now(), deadline = start + (negative ? 30 : 90);
    int connected = 0, rejected = 0, scanned = 0;
    while (now() < deadline) {
        if (receive(fd, reply, sizeof(reply), 1000)) continue;
        printf("EVENT %s\n", reply);
        if (strstr(reply, "CTRL-EVENT-CONNECTED ")) connected = 1;
        if (strstr(reply, "CTRL-EVENT-AUTH-REJECT ") ||
            strstr(reply, "CTRL-EVENT-SSID-TEMP-DISABLED ")) rejected = 1;
        if (strstr(reply, "CTRL-EVENT-SCAN-RESULTS")) scanned = 1;
        if (connected || (wrong && rejected)) break;
    }
    int passed = wrong ? rejected && !connected : negative ? scanned && !connected : connected;
    request(fd, "STATUS", reply, sizeof(reply));
    printf("STATUS %s", reply);
    if (!negative && !wrong)
        passed = passed && strstr(reply, "wpa_state=COMPLETED\n") &&
            strstr(reply, "pmf=2\n") && strstr(reply, "pairwise_cipher=CCMP\n") &&
            strstr(reply, sae ? "key_mgmt=SAE\n" : "key_mgmt=WPA2-PSK\n");
    if (negative) {
        request(fd, "SCAN_RESULTS", reply, sizeof(reply));
        printf("SCAN_RESULTS %s", reply);
        passed = passed && strstr(reply, "hwsim-fixture");
    }
    printf("HWSIM_CASE case=%s status=%s seconds=%ld\n", mode, passed ? "PASS" : "FAIL", now() - start);
    ok(fd, "REMOVE_NETWORK all");
    close(fd);
    return passed ? 0 : 1;
}

#include "hwsim-manage.h"

static int route_mtu(void)
{
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0), mtu;
    struct sockaddr_in peer = {.sin_family = AF_INET, .sin_port = htons(40077)};
    socklen_t length = sizeof(mtu);
    inet_pton(AF_INET, "10.77.0.1", &peer.sin_addr);
    if (fd < 0 || connect(fd, (struct sockaddr *)&peer, sizeof(peer)) ||
        getsockopt(fd, IPPROTO_IP, IP_MTU, &mtu, &length)) die("route MTU");
    close(fd);
    printf("DHCP_LIMITS_UPSTREAM_MTU=%d\n", mtu);
    return mtu == 1000 ? 0 : 1;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if ((argc == 4 || argc == 5) && !strcmp(argv[1], "ap"))
        return ap(argv[2], argv[3], argc == 4 ? -1 : !strcmp(argv[4], "dhcp"));
    if (argc == 3 && !strcmp(argv[1], "config")) return configure_ap(argv[2]);
    if (argc == 3 && !strcmp(argv[1], "manage")) return manage(argv[2]);
    if (argc == 2 && !strcmp(argv[1], "audit")) return audit();
    if (argc == 2 && !strcmp(argv[1], "forgotten")) return forgotten();
    if (argc == 2 && !strcmp(argv[1], "route-mtu")) return route_mtu();
    if (argc == 3 && !strcmp(argv[1], "test") &&
        (!strcmp(argv[2], "wpa2") || !strcmp(argv[2], "sae") ||
         !strcmp(argv[2], "nonpmf") || !strcmp(argv[2], "wrong"))) return test(argv[2]);
    return 2;
}
