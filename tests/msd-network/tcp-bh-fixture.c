#define _GNU_SOURCE
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define TOTAL 262144
#define ACK "COMPLETE"

static void fail(const char *what) { perror(what); exit(1); }
static long long now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) fail("clock");
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int listener(const char *ip, unsigned short port, struct sockaddr_in *address)
{
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0), one = 1;
    *address = (struct sockaddr_in){.sin_family = AF_INET, .sin_port = htons(port)};
    inet_pton(AF_INET, ip, &address->sin_addr);
    socklen_t length = sizeof(*address);
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)) ||
        bind(fd, (struct sockaddr *)address, length) || getsockname(fd, (struct sockaddr *)address, &length))
        fail("listener");
    return fd;
}

static void transfer(int fd)
{
    unsigned char data[4096];
    size_t received = 0;
    while (received < TOTAL) {
        ssize_t count = recv(fd, data, sizeof(data), 0);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return;
        for (ssize_t i = 0; i < count; ++i) if (data[i] != 0x5a) return;
        received += count;
    }
    if (received == TOTAL && send(fd, ACK, sizeof(ACK) - 1, MSG_NOSIGNAL) == (ssize_t)(sizeof(ACK) - 1)) {
        printf("TCP_BH_SERVER_RECEIVED=%zu\n", received);
        fflush(stdout);
    }
}

static int probe(const struct sockaddr_in *peer, int mode, int timeout)
{
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    struct timeval connect_timeout = {.tv_sec = 5};
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &connect_timeout, sizeof(connect_timeout)) ||
        connect(fd, (const struct sockaddr *)peer, sizeof(*peer))) {
        if (fd >= 0) close(fd);
        return 1;
    }
    struct tcp_info before = {0}, after = {0};
    socklen_t length = sizeof(before);
    if (getsockopt(fd, IPPROTO_TCP, TCP_INFO, &before, &length) || fcntl(fd, F_SETFL, O_NONBLOCK))
        fail("TCP information");
    unsigned char data[4096];
    char ack[sizeof(ACK)] = {0};
    memset(data, 0x5a, sizeof(data));
    size_t sent = 0, received = 0;
    long long start = now(), elapsed;
    while (now() - start < timeout && received < sizeof(ACK) - 1) {
        struct pollfd waiting = {.fd = fd, .events = POLLIN | (sent < TOTAL ? POLLOUT : 0)};
        int ready = poll(&waiting, 1, 100);
        if (ready < 0 && errno == EINTR) continue;
        if (ready < 0) break;
        if (waiting.revents & POLLOUT) {
            size_t amount = TOTAL - sent < sizeof(data) ? TOTAL - sent : sizeof(data);
            ssize_t count = send(fd, data, amount, MSG_NOSIGNAL);
            if (count > 0) sent += count;
            else if (errno != EAGAIN && errno != EINTR) break;
        }
        if (waiting.revents & (POLLIN | POLLHUP | POLLERR)) {
            ssize_t count = recv(fd, ack + received, sizeof(ACK) - 1 - received, 0);
            if (count > 0) received += count;
            else if (!count || (errno != EAGAIN && errno != EINTR)) break;
        }
    }
    elapsed = now() - start;
    length = sizeof(after);
    if (getsockopt(fd, IPPROTO_TCP, TCP_INFO, &after, &length)) fail("final TCP information");
    int complete = sent == TOTAL && received == sizeof(ACK) - 1 && !memcmp(ack, ACK, sizeof(ACK) - 1);
    printf("TCP_BH mode=%d complete=%d queued=%zu elapsed_ms=%lld initial_mss=%u final_mss=%u retrans=%u\n",
           mode, complete, sent, elapsed, before.tcpi_snd_mss, after.tcpi_snd_mss, after.tcpi_total_retrans);
    if (!complete) {
        struct linger reset = {.l_onoff = 1};
        if (setsockopt(fd, SOL_SOCKET, SO_LINGER, &reset, sizeof(reset))) fail("reset stalled connection");
    }
    close(fd);
    return mode ? !complete : complete || elapsed < timeout || !after.tcpi_total_retrans;
}

static int selftest(void)
{
    for (int empty = 0; empty <= 1; ++empty) {
        struct sockaddr_in address;
        int fd = listener("127.0.0.1", 0, &address);
        if (listen(fd, 1)) fail("selftest listen");
        pid_t child = fork();
        if (child < 0) fail("selftest fork");
        if (!child) {
            int connection = accept(fd, NULL, NULL);
            if (connection < 0) _exit(1);
            if (!empty) transfer(connection);
            close(connection);
            _exit(0);
        }
        int result = probe(&address, 1, 2000), status;
        if (waitpid(child, &status, 0) != child) fail("selftest wait");
        close(fd);
        assert(result == empty && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    }
    struct sockaddr_in address;
    int fd = listener("127.0.0.1", 0, &address);
    assert(probe(&address, 1, 2000) == 1);
    close(fd);
    puts("TCP_BH_SELFTEST=PASS");
    return 0;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc == 2 && !strcmp(argv[1], "selftest")) return selftest();
    if (argc == 2 && (!strcmp(argv[1], "client-0") || !strcmp(argv[1], "client-1"))) {
        struct sockaddr_in peer = {.sin_family = AF_INET, .sin_port = htons(40078)};
        inet_pton(AF_INET, "10.77.0.1", &peer.sin_addr);
        return probe(&peer, argv[1][7] - '0', 30000);
    }
    if (argc != 3 || (strcmp(argv[1], "server-ns") && strcmp(argv[1], "rules-ns") &&
                      strcmp(argv[1], "counters-ns"))) return 2;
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
    if (!strcmp(argv[1], "rules-ns")) {
        execl("/usr/sbin/nft", "nft", "-f", "/run/hwsim/tcp-bh.nft", (char *)NULL);
        fail("nft rules");
    }
    if (!strcmp(argv[1], "counters-ns")) {
        execl("/usr/sbin/nft", "nft", "-n", "list", "table", "inet", "tcp_bh", (char *)NULL);
        fail("nft counters");
    }
    struct sockaddr_in address;
    fd = listener("10.77.0.1", 40078, &address);
    if (listen(fd, 4)) fail("listen");
    puts("TCP_BH_SERVER_READY=1");
    for (;;) {
        int connection = accept(fd, NULL, NULL);
        if (connection < 0 && errno == EINTR) continue;
        if (connection < 0) fail("accept");
        pid_t server = getpid(), child = fork();
        if (child < 0) fail("fork");
        if (!child) {
            if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != server) _exit(1);
            close(fd);
            alarm(70);
            transfer(connection);
            close(connection);
            _exit(0);
        }
        close(connection);
        while (waitpid(-1, NULL, WNOHANG) > 0) {}
    }
}
