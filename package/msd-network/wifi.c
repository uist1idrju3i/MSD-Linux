#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/magic.h>
#include <net/if.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#include "wifi-address.h"
#include "wifi-store.h"

#ifndef WIFI_RUN
#define WIFI_RUN "/run/msd-network"
#endif
#ifndef WIFI_UID
#define WIFI_UID 202
#endif
#ifndef WIFI_SECOND
#define WIFI_SECOND 1000
#endif
#ifndef WIFI_INPUT_TIMEOUT
#define WIFI_INPUT_TIMEOUT 60000
#endif
#define NETWORK_RUN WIFI_RUN
#include "firewall-ipc.h"

#define ADMIN WIFI_RUN "/admin"
#define CONTROL ADMIN "/control"
#define LOCK ADMIN "/lock"
#define WIFI_CTRL WIFI_RUN "/wifi/ctrl"

enum operation { CONNECT = 1, STATUS, RETRY, DISCONNECT, FORGET, SAVE_QUERY, SAVE,
                 FORGET_SAVED, RESTORE };
enum phase { OFFLINE, SCANNING, AUTHENTICATING, ACQUIRING_ADDRESS, READY };
enum failure { NONE, AUTH_FAILED, AP_MISSING, PMF_REQUIRED, ADDRESS_FAILED,
               CONTROL_FAILED, CANCELLED, CONNECTION_TIMEOUT, NO_PROFILE, WIRED_PRIORITY,
               STORE_FAILED, STORE_UNCERTAIN, PROFILE_CHANGED };
struct request {
    unsigned int operation, ssid_length, password_length;
    unsigned char ssid[32], password[64];
};
struct status {
    uint64_t generation;
    unsigned int phase, failure, attempt, elapsed, active, profile, ipv4, ipv6, wired, resuming;
};
struct profile {
    unsigned char ssid[32];
    size_t length;
    char ssid_hex[65], psk[65], sae[127];
    bool present;
};
struct control { int fd; };
struct manager {
    struct status status;
    struct profile profile;
    struct control command, monitor;
    struct wifi_addresses addresses;
    int client, network;
    uint64_t monitor_generation;
    long long started, overall, deadline, next_attempt, last_report;
    bool scan_complete, seen_ssid, seen_pmf;
    bool resume, resume_pending;
    uint64_t policy_generation;
    long long policy_checked, resume_deadline;
    char interface[IF_NAMESIZE], remote[108];
};
static volatile sig_atomic_t interrupted;
static struct manager *running_manager;
static void publish(struct manager *manager);
static const char *phases[] = {
    "Offline / offlineで使えます", "Scanning / APを検索中です",
    "Authenticating / 認証中です", "Acquiring address / addressを取得中です", "Ready / 接続できました"
};
static const char *failures[] = {
    "", "Authentication failed / 認証の失敗", "AP not found / APが見つからない",
    "PMF required / PMF対応が必要です", "Address acquisition failed / addressを取得できない",
    "Control unavailable / 制御に失敗しました", "Cancelled / 中断しました",
    "Connection timed out / 接続が時間切れです", "No RAM profile / RAMに設定がありません",
    "Wired priority / 有線を優先中です",
    "Storage failed / 保存先の操作に失敗しました",
    "Durability unconfirmed after replacement / 置換後の同期を確認できません",
    "Profile changed; confirm again / 設定が変わりました。確認し直してください"
};

static bool starts(const char *text, const char *prefix) { return !strncmp(text, prefix, strlen(prefix)); }

static long long milliseconds(void)
{
    struct timespec time;
    if (clock_gettime(CLOCK_MONOTONIC, &time)) _exit(1);
    return time.tv_sec * 1000LL + time.tv_nsec / 1000000;
}

static void on_signal(int signal_number) { interrupted = signal_number; }

static int signals(void)
{
    struct sigaction action = {.sa_handler = on_signal};
    sigemptyset(&action.sa_mask);
    int numbers[] = {SIGINT, SIGTERM, SIGHUP, SIGQUIT, SIGTSTP, SIGALRM,
                     SIGUSR1, SIGUSR2, SIGPIPE, SIGTTIN, SIGTTOU, SIGXCPU, SIGXFSZ};
    for (size_t i = 0; i < sizeof(numbers) / sizeof(numbers[0]); i++)
        if (sigaction(numbers[i], &action, NULL)) return -1;
    return 0;
}

static int harden(void)
{
    struct rlimit limit = {0, 0};
    umask(077);
    if (setrlimit(RLIMIT_CORE, &limit) || prctl(PR_SET_DUMPABLE, 0) || clearenv() || signals()) return -1;
    return 0;
}

static void print_status(const struct status *status)
{
    if (status->phase > READY || status->failure > PROFILE_CHANGED) return;
    if (status->wired)
        puts("Wired ready / 有線がreadyです\nWi-Fi standby: wired priority / 有線を優先してWi-Fiは待機中です");
    else printf("%s\n", phases[status->phase]);
    if (status->resuming) puts("Restoring Wi-Fi / Wi-Fiを復帰中です");
    if (status->failure) printf("%s\n", failures[status->failure]);
    printf("IPv4: %s / IPv4: %s\nIPv6: %s / IPv6: %s\n",
           status->ipv4 ? "available" : "unavailable", status->ipv4 ? "利用できます" : "利用できません",
           status->ipv6 ? "available" : "unavailable", status->ipv6 ? "利用できます" : "利用できません");
    printf("RAM profile: %s / RAMの設定: %s\n", status->profile ? "present" : "absent",
           status->profile ? "あります" : "ありません");
    if (status->active)
        printf("Connecting, attempt %u/3, elapsed %u seconds / 接続中、%u/3回、%u秒経過\n"
               "Cancel allowed. Settings are not saved. / 中断できます。設定は保存しません。\n",
               status->attempt, status->elapsed, status->attempt, status->elapsed);
    else if (status->phase == OFFLINE && !status->wired && !status->resuming)
        puts("Offline use remains available. Use retry to reconnect. / offlineのまま使えます。再接続にはretryを使ってください。");
    fflush(stdout);
}

static int read_secret_line(int tty, const char *prompt, unsigned char *output, size_t capacity, size_t *length)
{
    struct termios original, hidden, observed;
    if (tcgetpgrp(tty) != getpgrp() || tcgetattr(tty, &original)) return -1;
    hidden = original;
    hidden.c_lflag |= ICANON | ISIG;
    hidden.c_lflag &= ~(ECHO | ECHONL | ECHOE | ECHOK | ECHOCTL);
    bool changed = false;
    int result = -1;
    *length = 0;
    if (tcflush(tty, TCIFLUSH)) goto done;
    if (tcsetattr(tty, TCSANOW, &hidden)) goto done;
    changed = true;
    if (tcgetattr(tty, &observed) || (observed.c_lflag & (ECHO | ECHONL | ECHOE | ECHOK | ECHOCTL))) goto done;
    if (interrupted || dprintf(tty, "%s", prompt) < 0) goto done;
    long long deadline = milliseconds() + WIFI_INPUT_TIMEOUT;
    while (!interrupted && milliseconds() < deadline) {
        struct pollfd pollfd = {.fd = tty, .events = POLLIN};
        int timeout = (int)(deadline - milliseconds());
        if (timeout <= 0) break;
        int ready = poll(&pollfd, 1, timeout);
        if (ready < 0 && errno == EINTR) continue;
        if (ready != 1 || !(pollfd.revents & POLLIN)) break;
        unsigned char byte = 0;
        ssize_t count = read(tty, &byte, 1);
        if (count != 1) break;
        if (byte == '\n') { result = 0; break; }
        if (byte == 27 || byte == 0 || *length >= capacity) break;
        output[(*length)++] = byte;
        byte = 0;
    }
done:
    if (changed && (result || interrupted)) (void)tcflush(tty, TCIFLUSH);
    if (changed && (result || interrupted) && tcsetattr(tty, TCSANOW, &original)) result = -1;
    if (changed) (void)dprintf(tty, "\n");
    if (result || interrupted) {
        OPENSSL_cleanse(output, capacity);
        *length = 0;
        return -1;
    }
    return 0;
}

static int restore_tty(int tty, const struct termios *original)
{
    sigset_t blocked, saved;
    sigfillset(&blocked);
    if (sigprocmask(SIG_BLOCK, &blocked, &saved)) return -1;
    int failed = tcflush(tty, TCIFLUSH);
    if (tcsetattr(tty, TCSANOW, original)) failed = 1;
    if (sigprocmask(SIG_SETMASK, &saved, NULL)) failed = 1;
    return failed ? -1 : 0;
}

static int read_credentials(struct request *request)
{
    int tty = open("/dev/tty", O_RDWR | O_CLOEXEC | O_NOCTTY | O_NONBLOCK);
    struct termios original;
    size_t ssid = 0, password = 0;
    if (tty < 0) return -1;
    if (tcgetpgrp(tty) != getpgrp() || tcgetattr(tty, &original)) { close(tty); return -1; }
    int failed = read_secret_line(tty, "SSID / SSIDを入力してください: ", request->ssid, sizeof(request->ssid), &ssid);
    if (!failed && ssid)
        failed = read_secret_line(tty, "Password / passwordを入力してください: ", request->password, 63, &password);
    else failed = 1;
    if (restore_tty(tty, &original)) failed = 1;
    close(tty);
    request->ssid_length = ssid;
    request->password_length = password;
    return failed ? -1 : 0;
}

static bool valid_request(const struct request *request)
{
    if (request->operation < CONNECT || request->operation > RESTORE) return false;
    if (request->operation != CONNECT) return !request->ssid_length && !request->password_length;
    if (!request->ssid_length || request->ssid_length > 32 || request->password_length < 8 ||
        request->password_length > 63) return false;
    for (size_t i = 0; i < request->password_length; i++)
        if (request->password[i] < 32 || request->password[i] > 126) return false;
    return true;
}

static void hex(const unsigned char *input, size_t length, char *output)
{
    static const char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < length; i++) { output[i * 2] = digits[input[i] >> 4]; output[i * 2 + 1] = digits[input[i] & 15]; }
    output[length * 2] = 0;
}

static int derive(struct profile *profile, const struct request *request)
{
    unsigned char psk[32] = {0};
    OPENSSL_cleanse(profile, sizeof(*profile));
    if (!PKCS5_PBKDF2_HMAC_SHA1((const char *)request->password, request->password_length,
                               request->ssid, request->ssid_length, 4096, sizeof(psk), psk)) {
        OPENSSL_cleanse(psk, sizeof(psk)); return -1;
    }
    memcpy(profile->ssid, request->ssid, request->ssid_length);
    profile->length = request->ssid_length;
    hex(request->ssid, request->ssid_length, profile->ssid_hex);
    hex(request->password, request->password_length, profile->sae);
    hex(psk, sizeof(psk), profile->psk);
    OPENSSL_cleanse(psk, sizeof(psk));
    profile->present = true;
    return 0;
}

static void control_close(struct control *control)
{
    if (control->fd >= 0) close(control->fd);
    control->fd = -1;
}

static int control_open(struct control *control, const char *remote)
{
    struct sockaddr_un local = {.sun_family = AF_UNIX}, server = {.sun_family = AF_UNIX};
    struct stat info;
    uint64_t nonce;
    int credentials = 1;
    control->fd = -1;
    if (strlen(remote) >= sizeof(server.sun_path) || lstat(remote, &info) ||
        !S_ISSOCK(info.st_mode) || info.st_uid != WIFI_UID || (info.st_mode & 7) ||
        getrandom(&nonce, sizeof(nonce), 0) != sizeof(nonce)) return -1;
    int size = snprintf(local.sun_path + 1, sizeof(local.sun_path) - 1, "msd-wifi-%ld-%016llx",
                        (long)getpid(), (unsigned long long)nonce);
    if (size < 0 || size >= (int)sizeof(local.sun_path) - 1) return -1;
    strcpy(server.sun_path, remote);
    control->fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (control->fd < 0 || setsockopt(control->fd, SOL_SOCKET, SO_PASSCRED, &credentials, sizeof(credentials)) ||
        bind(control->fd, (struct sockaddr *)&local, offsetof(struct sockaddr_un, sun_path) + 1 + size) ||
        connect(control->fd, (struct sockaddr *)&server, sizeof(server))) {
        control_close(control); return -1;
    }
    return 0;
}

static int control_receive(int fd, char *buffer, size_t capacity)
{
    union { struct cmsghdr alignment; char bytes[CMSG_SPACE(sizeof(struct ucred))]; } ancillary;
    struct iovec vector = {.iov_base = buffer, .iov_len = capacity - 1};
    struct msghdr message = {.msg_iov = &vector, .msg_iovlen = 1,
        .msg_control = ancillary.bytes, .msg_controllen = sizeof(ancillary.bytes)};
    ssize_t count = recvmsg(fd, &message, 0);
    if (count < 0 || (message.msg_flags & (MSG_TRUNC | MSG_CTRUNC))) return -1;
    bool authorized = false;
    for (struct cmsghdr *header = CMSG_FIRSTHDR(&message); header; header = CMSG_NXTHDR(&message, header)) {
        if (header->cmsg_level == SOL_SOCKET && header->cmsg_type == SCM_CREDENTIALS &&
            header->cmsg_len == CMSG_LEN(sizeof(struct ucred))) {
            struct ucred credentials;
            memcpy(&credentials, CMSG_DATA(header), sizeof(credentials));
            authorized = credentials.uid == WIFI_UID;
        }
    }
    if (!authorized) return -1;
    buffer[count] = 0;
    return 0;
}

static int control_request(struct control *control, const char *command, char *reply, size_t capacity)
{
    bool cleanup = starts(command, "REMOVE_NETWORK ") || starts(command, "DISABLE_NETWORK ");
    if (running_manager && running_manager->status.active && !cleanup) {
        struct pollfd client = {.fd = running_manager->client, .events = POLLIN};
        if (interrupted || (poll(&client, 1, 0) > 0 && (client.revents & (POLLHUP | POLLERR)))) return -1;
    }
    if (send(control->fd, command, strlen(command), MSG_NOSIGNAL) != (ssize_t)strlen(command)) {
        control_close(control); return -1;
    }
    struct pollfd pollfd = {.fd = control->fd, .events = POLLIN};
    long long deadline = milliseconds() + 2000;
    int ready;
    do {
        ready = poll(&pollfd, 1, 100);
        if (running_manager && running_manager->status.active && milliseconds() - running_manager->last_report >= WIFI_SECOND)
            publish(running_manager);
    } while (!ready && milliseconds() < deadline && (!interrupted || cleanup));
    if (ready != 1 || !(pollfd.revents & POLLIN) || control_receive(control->fd, reply, capacity)) {
        control_close(control); return -1;
    }
    return 0;
}

static int control_ok(struct control *control, const char *command)
{
    char reply[256] = {0};
    int result = control_request(control, command, reply, sizeof(reply)) || strcmp(reply, "OK\n");
    OPENSSL_cleanse(reply, sizeof(reply));
    return result ? -1 : 0;
}

static int network_command(struct manager *manager, const char *verb, int id)
{
    char command[80];
    if (manager->command.fd < 0 && control_open(&manager->command, manager->remote)) return -1;
    snprintf(command, sizeof(command), "%s %d", verb, id);
    return control_ok(&manager->command, command);
}

static void retire_network(struct manager *manager)
{
    control_close(&manager->monitor);
    if (manager->network >= 0 && manager->command.fd >= 0)
        (void)network_command(manager, "REMOVE_NETWORK", manager->network);
    manager->network = -1;
}

static int configure_network(struct manager *manager)
{
    char reply[256] = {0}, command[256] = {0}, *end;
    int previous = manager->network;
    if (control_request(&manager->command, "ADD_NETWORK", reply, sizeof(reply))) return -1;
    errno = 0;
    long id = strtol(reply, &end, 10);
    if (errno || end == reply || id < 0 || id > INT_MAX || strcmp(end, "\n")) return -1;
    manager->network = (int)id;
    const char *settings[] = {"key_mgmt SAE WPA-PSK", "proto RSN", "pairwise CCMP",
                             "group CCMP", "ieee80211w 2", "scan_ssid 1"};
    int result = 0;
    for (size_t i = 0; i < sizeof(settings) / sizeof(settings[0]) && !result; i++) {
        snprintf(command, sizeof(command), "SET_NETWORK %d %s", manager->network, settings[i]);
        result = control_ok(&manager->command, command);
    }
    const char *names[] = {"ssid", "psk", "sae_password"};
    const char *values[] = {manager->profile.ssid_hex, manager->profile.psk, manager->profile.sae};
    for (size_t i = 0; i < 3 && !result; i++) {
        snprintf(command, sizeof(command), "SET_NETWORK %d %s %s", manager->network, names[i], values[i]);
        result = control_ok(&manager->command, command);
        OPENSSL_cleanse(command, sizeof(command));
    }
    if (previous >= 0 && network_command(manager, "REMOVE_NETWORK", previous)) result = -1;
    if (result) retire_network(manager);
    return result;
}

static int firewall_check(struct manager *manager, enum operation operation)
{
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0), failed = 1;
    if (fd < 0) return -1;
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = FIREWALL_CONTROL};
    struct ucred peer;
    socklen_t size = sizeof(peer);
    struct firewall_request request = {.operation = operation == CONNECT ? CHECK_CONNECT : CHECK_RETRY,
        .ifindex = if_nametoindex(manager->interface), .generation = manager->status.generation};
    if (!request.ifindex || connect(fd, (struct sockaddr *)&address, sizeof(address)) ||
        getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) || peer.uid ||
        send(fd, &request, sizeof(request), MSG_NOSIGNAL) != sizeof(request)) goto done;
    long long deadline = milliseconds() + 3000;
    while (!interrupted && milliseconds() < deadline && milliseconds() < manager->overall) {
        struct pollfd waiting = {.fd = fd, .events = POLLIN};
        if (poll(&waiting, 1, 50) < 0 && errno != EINTR) break;
        if (waiting.revents) {
            struct firewall_request reply;
            failed = !(waiting.revents & POLLIN) || recv(fd, &reply, sizeof(reply), MSG_TRUNC) != sizeof(reply) ||
                reply.operation != CHECK_ALLOWED || reply.ifindex != request.ifindex || reply.generation != request.generation;
            break;
        }
        if (milliseconds() - manager->last_report >= WIFI_SECOND) publish(manager);
    }
done:
    close(fd);
    return failed ? -1 : 0;
}

static void publish(struct manager *manager)
{
    manager->status.profile = manager->profile.present;
    manager->status.ipv4 = manager->addresses.ipv4;
    manager->status.ipv6 = manager->addresses.ipv6;
    manager->status.elapsed = manager->started ? (milliseconds() - manager->started) / WIFI_SECOND : 0;
    if (manager->client >= 0) {
        ssize_t count = send(manager->client, &manager->status, sizeof(manager->status), MSG_NOSIGNAL | MSG_DONTWAIT);
        if (!manager->status.active) {
            close(manager->client); manager->client = -1;
        }
        (void)count;
    }
    manager->last_report = milliseconds();
    int console = open("/dev/console", O_WRONLY | O_CLOEXEC | O_NOCTTY | O_NONBLOCK);
    if (console >= 0) {
        (void)dprintf(console, "msd-wifi: %s\n%s\nAttempt %u/3, elapsed %u seconds / 試行%u/3回、%u秒経過\n"
                      "Cancel allowed. Settings are not saved. / 中断できます。設定は保存しません。\n",
                      phases[manager->status.phase], failures[manager->status.failure],
                      manager->status.attempt, manager->status.elapsed, manager->status.attempt, manager->status.elapsed);
        close(console);
    }
}

static void finish(struct manager *manager, enum failure failure)
{
    manager->status.resuming = false;
    control_close(&manager->monitor);
    if (manager->network >= 0 && manager->command.fd >= 0)
        if (network_command(manager, "DISABLE_NETWORK", manager->network)) {
            retire_network(manager);
            failure = CONTROL_FAILED;
        }
    manager->status.active = false;
    manager->status.phase = OFFLINE;
    manager->status.failure = failure;
    manager->next_attempt = 0;
    publish(manager);
}

static int address_baseline(struct manager *manager)
{
    struct wifi_addresses *addresses = &manager->addresses;
    if (wifi_address_dump(addresses, addresses->interface)) return -1;
    long long deadline = milliseconds() + 2000;
    while (!addresses->complete) {
        if (interrupted || milliseconds() >= deadline || milliseconds() >= manager->overall) return -1;
        struct pollfd waiting = {.fd = addresses->fd, .events = POLLIN};
        int ready = poll(&waiting, 1, 50);
        if (ready < 0 && errno != EINTR) return -1;
        if (ready > 0 && (!(waiting.revents & POLLIN) || wifi_address_read(addresses))) return -1;
        if (milliseconds() - manager->last_report >= WIFI_SECOND) publish(manager);
    }
    memcpy(addresses->baseline, addresses->entries, sizeof(addresses->baseline));
    return 0;
}

static int start_attempt(struct manager *manager)
{
    control_close(&manager->monitor);
    manager->status.generation++;
    manager->monitor_generation = manager->status.generation;
    manager->status.attempt++;
    manager->status.phase = SCANNING;
    manager->status.failure = NONE;
    manager->scan_complete = manager->seen_ssid = manager->seen_pmf = false;
    manager->deadline = milliseconds() + 20 * WIFI_SECOND;
    manager->next_attempt = 0;
    if (address_baseline(manager) || configure_network(manager) || control_open(&manager->monitor, manager->remote) ||
        control_ok(&manager->monitor, "ATTACH") ||
        network_command(manager, "SELECT_NETWORK", manager->network)) return -1;
    publish(manager);
    return 0;
}

static void failed_attempt(struct manager *manager, enum failure failure)
{
    control_close(&manager->monitor);
    if (manager->network >= 0 && network_command(manager, "DISABLE_NETWORK", manager->network)) {
        finish(manager, CONTROL_FAILED); return;
    }
    if (manager->status.attempt >= 3 || milliseconds() >= manager->overall) { finish(manager, failure); return; }
    manager->status.phase = OFFLINE;
    manager->status.failure = failure;
    manager->next_attempt = milliseconds() + (manager->status.attempt == 1 ? 2 : 5) * WIFI_SECOND;
    publish(manager);
}

static int unhex(const char *text, unsigned char *bytes, size_t capacity)
{
    size_t count = strcspn(text, "\n");
    if (count % 2 || count / 2 > capacity) return -1;
    for (size_t i = 0; i < count; i += 2) {
        int values[2];
        for (size_t j = 0; j < 2; j++) {
            unsigned char c = text[i + j];
            values[j] = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 :
                        c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
            if (values[j] < 0) return -1;
        }
        bytes[i / 2] = values[0] * 16 + values[1];
    }
    return count / 2;
}

static bool rsn_pmf(const unsigned char *ie, size_t length)
{
    if (length < 8 || ie[0] != 1 || ie[1]) return false;
    size_t offset = 6, count = ie[offset] | (ie[offset + 1] << 8);
    offset += 2;
    if (count > (length - offset) / 4) return false;
    offset += count * 4;
    if (length - offset < 2) return false;
    count = ie[offset] | (ie[offset + 1] << 8);
    offset += 2;
    if (count > (length - offset) / 4) return false;
    offset += count * 4;
    return length - offset >= 2 && (ie[offset] & 0x80);
}

static void inspect_ies(struct manager *manager, const unsigned char *bytes, size_t length)
{
    bool ssid = false, pmf = false;
    for (size_t pos = 0; pos + 2 <= length;) {
        unsigned int type = bytes[pos], size = bytes[pos + 1];
        pos += 2;
        if (size > length - pos) return;
        if (!type && size == manager->profile.length && !memcmp(bytes + pos, manager->profile.ssid, size)) ssid = true;
        if (type == 48 && rsn_pmf(bytes + pos, size)) pmf = true;
        pos += size;
    }
    if (ssid) { manager->seen_ssid = true; if (pmf) manager->seen_pmf = true; }
}

static void scan_results(struct manager *manager)
{
    char reply[8192], command[80] = "BSS FIRST";
    bool found = false, capable = false;
    manager->scan_complete = false;
    long long deadline = milliseconds() + 2 * WIFI_SECOND;
    for (int i = 0; i < 256 && milliseconds() < deadline; i++) {
        if (control_request(&manager->command, command, reply, sizeof(reply))) goto done;
        if (!reply[0] || !strcmp(reply, "FAIL\n")) { manager->scan_complete = true; break; }
        unsigned int id;
        if (sscanf(reply, "id=%u\n", &id) != 1) goto done;
        char *ie = strstr(reply, "\nie=");
        if (ie) {
            unsigned char bytes[4096];
            int length = unhex(ie + 4, bytes, sizeof(bytes));
            if (length < 0) { OPENSSL_cleanse(bytes, sizeof(bytes)); goto done; }
            manager->seen_ssid = manager->seen_pmf = false;
            inspect_ies(manager, bytes, length);
            OPENSSL_cleanse(bytes, sizeof(bytes));
            found |= manager->seen_ssid;
            capable |= manager->seen_pmf;
        }
        snprintf(command, sizeof(command), "BSS NEXT-%u", id);
    }
    manager->seen_ssid = found;
    manager->seen_pmf = capable;
    if (manager->scan_complete && found && !capable) failed_attempt(manager, PMF_REQUIRED);
done:
    OPENSSL_cleanse(reply, sizeof(reply));
}

static bool current_network(struct manager *manager, bool completed)
{
    char reply[4096], id[80];
    if (!completed) {
        snprintf(id, sizeof(id), "GET_NETWORK %d disabled", manager->network);
        bool enabled = !control_request(&manager->command, id, reply, sizeof(reply)) &&
                       (!strcmp(reply, "0") || !strcmp(reply, "0\n"));
        OPENSSL_cleanse(reply, sizeof(reply));
        return enabled;
    }
    if (control_request(&manager->command, "STATUS", reply, sizeof(reply))) {
        OPENSSL_cleanse(reply, sizeof(reply)); return false;
    }
    snprintf(id, sizeof(id), "\nid=%d\n", manager->network);
    bool valid = strstr(reply, id) && (!completed || (strstr(reply, "\nwpa_state=COMPLETED\n") &&
        strstr(reply, "\npairwise_cipher=CCMP\n") &&
        (strstr(reply, "\npmf=1\n") || strstr(reply, "\npmf=2\n")) &&
        (strstr(reply, "\nkey_mgmt=SAE\n") || strstr(reply, "\nkey_mgmt=WPA2-PSK\n"))));
    OPENSSL_cleanse(reply, sizeof(reply));
    return valid;
}

static void process_event(struct manager *manager, uint64_t generation, const char *event)
{
    if (generation != manager->status.generation || generation != manager->monitor_generation) return;
    if (event[0] != '<') return;
    const char *body = strchr(event, '>');
    if (!body) return;
    body++;
    const char *id = NULL;
    if (starts(body, "CTRL-EVENT-CONNECTED ")) {
        id = strstr(body, "[id=");
        if (!id) return;
        id += 4;
    } else if (starts(body, "CTRL-EVENT-SSID-TEMP-DISABLED ")) {
        id = body + strlen("CTRL-EVENT-SSID-TEMP-DISABLED ");
        if (!starts(id, "id=")) return;
        id += 3;
    }
    if (id) {
        char *end;
        long network = strtol(id, &end, 10);
        if (end == id || (*end != ' ' && *end != ']') || network != manager->network) return;
    }
    if (starts(body, "CTRL-EVENT-CONNECTED ")) {
        if (manager->status.active && manager->status.phase <= AUTHENTICATING && current_network(manager, true)) {
            if (wifi_address_dump(&manager->addresses, manager->addresses.interface)) {
                finish(manager, CONTROL_FAILED);
                return;
            }
            manager->status.phase = ACQUIRING_ADDRESS;
            manager->status.failure = NONE;
            manager->deadline = milliseconds() + 45 * WIFI_SECOND;
            publish(manager);
        }
    } else if (starts(body, "CTRL-EVENT-DISCONNECTED ")) {
        if (manager->status.phase == READY) finish(manager, CONNECTION_TIMEOUT);
        else if (manager->status.phase == ACQUIRING_ADDRESS && manager->status.active)
            failed_attempt(manager, CONNECTION_TIMEOUT);
    } else if (!manager->status.active || manager->next_attempt || manager->status.phase > AUTHENTICATING) {
        return;
    } else if (starts(body, "SME: Trying to authenticate ") || starts(body, "Trying to associate ")) {
        if (manager->status.phase == SCANNING && current_network(manager, false)) {
            manager->status.phase = AUTHENTICATING;
            manager->deadline = milliseconds() + 30 * WIFI_SECOND;
            publish(manager);
        }
    } else if (starts(body, "CTRL-EVENT-AUTH-REJECT ") ||
               (starts(body, "CTRL-EVENT-SSID-TEMP-DISABLED ") && strstr(body, " reason=WRONG_KEY"))) {
        if (current_network(manager, false)) failed_attempt(manager, AUTH_FAILED);
    } else if (starts(body, "CTRL-EVENT-SCAN-RESULTS") && manager->status.phase == SCANNING) {
        scan_results(manager);
    }
}

static int select_interface(struct manager *manager)
{
    DIR *directory = opendir(WIFI_CTRL);
    if (!directory) return -1;
    int result = -1;
    for (struct dirent *entry; (entry = readdir(directory));) {
        size_t length = strlen(entry->d_name);
        if (strncmp(entry->d_name, "wlan", 4) || length >= sizeof(manager->interface)) continue;
        bool valid = true;
        for (size_t i = 0; i < length; i++) if (!isalnum((unsigned char)entry->d_name[i]) && entry->d_name[i] != '_') valid = false;
        if (!valid) continue;
        snprintf(manager->remote, sizeof(manager->remote), WIFI_CTRL "/%.*s", IF_NAMESIZE - 1, entry->d_name);
        if (control_open(&manager->command, manager->remote)) continue;
        memcpy(manager->interface, entry->d_name, length + 1);
        result = 0;
        break;
    }
    closedir(directory);
    return result;
}

static void begin(struct manager *manager, int client, enum operation operation, const struct request *request)
{
    manager->client = client;
    manager->status.active = true;
    manager->status.attempt = 0;
    manager->status.failure = NONE;
    if (!manager->status.resuming) manager->started = milliseconds();
    manager->overall = manager->started + 300 * WIFI_SECOND;
    if (!manager->profile.present && !request) { finish(manager, NO_PROFILE); return; }
    manager->status.phase = SCANNING;
    publish(manager);
    control_close(&manager->command);
    if (select_interface(manager) || firewall_check(manager, operation) ||
        control_ok(&manager->command, "LOG_LEVEL ERROR")) { finish(manager, CONTROL_FAILED); return; }
    if (request) {
        retire_network(manager);
        if (derive(&manager->profile, request)) { finish(manager, CONTROL_FAILED); return; }
    }
    unsigned int index = if_nametoindex(manager->interface);
    manager->addresses.interface = index;
    if (!index || (manager->addresses.fd < 0 && wifi_address_open(&manager->addresses, index)) ||
        start_attempt(manager)) finish(manager, CONTROL_FAILED);
}

static int policy_query(struct firewall_request *reply)
{
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return -1;
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = FIREWALL_CONTROL};
    struct ucred peer;
    socklen_t size = sizeof(peer);
    struct firewall_request request = {.operation = POLICY_QUERY};
    struct pollfd waiting = {.fd = fd, .events = POLLIN};
    int failed = connect(fd, (struct sockaddr *)&address, sizeof(address)) ||
        getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) || peer.uid ||
        send(fd, &request, sizeof(request), MSG_NOSIGNAL) != sizeof(request) ||
        poll(&waiting, 1, 3000) != 1 || recv(fd, reply, sizeof(*reply), MSG_TRUNC) != sizeof(*reply);
    close(fd);
    return failed || !reply->generation ||
        (reply->operation != WIRED_READY && reply->operation != WIFI_AVAILABLE) ||
        ((reply->operation == WIRED_READY) != (reply->ifindex != 0)) ? -1 : 0;
}

static int sync_policy(struct manager *manager)
{
    struct firewall_request policy;
    if (policy_query(&policy)) return -1;
    manager->policy_checked = milliseconds();
    if (policy.generation == manager->policy_generation) return 0;
    bool changed = manager->policy_generation != 0;
    manager->policy_generation = policy.generation;
    if (policy.operation == WIRED_READY || (changed && !manager->status.wired)) {
        manager->resume |= manager->status.active || manager->status.phase == READY || manager->status.resuming;
        manager->resume_pending = false;
        manager->status.generation++;
        control_close(&manager->monitor);
        control_close(&manager->command);
        manager->network = -1;
        if (manager->addresses.fd >= 0) close(manager->addresses.fd);
        memset(&manager->addresses, 0, sizeof(manager->addresses));
        manager->addresses.fd = -1;
        manager->status.phase = OFFLINE;
        manager->status.active = manager->status.resuming = false;
        manager->status.wired = policy.ifindex;
        manager->status.failure = WIRED_PRIORITY;
        manager->next_attempt = 0;
        publish(manager);
        manager->status.failure = NONE;
    }
    manager->status.wired = policy.ifindex;
    if (policy.operation == WIFI_AVAILABLE && manager->resume && manager->profile.present) {
        manager->resume = false;
        manager->resume_pending = true;
        manager->status.resuming = true;
        manager->started = milliseconds();
        manager->resume_deadline = manager->started + 300 * WIFI_SECOND;
        publish(manager);
    }
    return 0;
}

static void erase_profile(struct manager *manager)
{
    OPENSSL_cleanse(&manager->profile, sizeof(manager->profile));
    manager->resume = manager->resume_pending = false;
}

static void storage_progress(int client, struct status *status)
{
    (void)send(client, status, sizeof(*status), MSG_NOSIGNAL | MSG_DONTWAIT);
    int console = open("/dev/console", O_WRONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY);
    if (console >= 0) {
        if (!status->active) {
            (void)dprintf(console, "%s\n", status->failure ? failures[status->failure] :
                          "Wi-Fi storage complete; filesystem synchronized / Wi-Fiの保存先の操作と同期を完了しました");
        } else (void)dprintf(console, "Wi-Fi storage: stage %u/5, elapsed %u seconds; cancellation deferred / "
                      "Wi-Fiの保存先を操作中: 段階%u/5、%u秒経過。中断は保留します\n",
                      status->attempt, status->elapsed, status->attempt, status->elapsed);
        close(console);
    }
}

static void storage_operation(struct manager *manager, int client, bool remove_saved)
{
    struct wifi_saved saved = {.magic = {'M','S','D','W','I','F','I',1}};
    (void)mlock(&saved, sizeof(saved));
    if (!remove_saved) {
        saved.ssid_length = manager->profile.length;
        memcpy(saved.ssid, manager->profile.ssid, saved.ssid_length);
        saved.password_length = strlen(manager->profile.sae) / 2;
        for (size_t i = 0; i < saved.password_length; i++) {
            unsigned int value = 0;
            if (sscanf(manager->profile.sae + 2 * i, "%2x", &value) != 1) goto done;
            saved.password[i] = value;
        }
    }
    int channel[2];
    struct status status = manager->status;
    status.active = true;
    status.attempt = status.elapsed = 0;
    status.failure = NONE;
    if (pipe2(channel, O_CLOEXEC | O_NONBLOCK)) goto failed;
    storage_progress(client, &status);
    pid_t child = fork();
    if (!child) {
        signal(SIGINT, SIG_IGN); signal(SIGTERM, SIG_IGN); signal(SIGHUP, SIG_IGN); signal(SIGPIPE, SIG_IGN);
        close(channel[0]);
        OPENSSL_cleanse(&manager->profile, sizeof(manager->profile));
        int result = store_change(&saved, remove_saved, channel[1]);
        OPENSSL_cleanse(&saved, sizeof(saved));
        _exit(result == 0 ? 0 : result == -2 ? 2 : 1);
    }
    close(channel[1]);
    OPENSSL_cleanse(&saved, sizeof(saved));
    if (child < 0) { close(channel[0]); goto failed; }
    long long started = milliseconds(), report = started;
    int outcome = 0;
    for (;;) {
        unsigned int stage;
        while (read(channel[0], &stage, sizeof(stage)) == sizeof(stage)) status.attempt = stage;
        pid_t waited = waitpid(child, &outcome, WNOHANG);
        if (waited == child) break;
        if (waited < 0 && errno != EINTR) { outcome = -1; break; }
        status.elapsed = (milliseconds() - started) / 1000;
        if (milliseconds() - report >= 1000) {
            storage_progress(client, &status); report = milliseconds();
        }
        (void)poll(NULL, 0, 50);
    }
    close(channel[0]);
    status.active = false;
    status.elapsed = (milliseconds() - started) / 1000;
    status.failure = outcome >= 0 && WIFEXITED(outcome) && WEXITSTATUS(outcome) == 0 ? NONE :
        outcome >= 0 && WIFEXITED(outcome) && WEXITSTATUS(outcome) == 2 ? STORE_UNCERTAIN : STORE_FAILED;
    storage_progress(client, &status);
    goto done;
failed:
    status.active = false;
    status.failure = STORE_FAILED;
    storage_progress(client, &status);
done:
    OPENSSL_cleanse(&saved, sizeof(saved));
    (void)munlock(&saved, sizeof(saved));
}

static void restore_once(struct manager *manager)
{
    int marker = open(ADMIN "/loaded", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (marker < 0) return;
    close(marker);
    struct wifi_saved saved = {0};
    struct request request = {.operation = CONNECT};
    (void)mlock(&saved, sizeof(saved));
    (void)mlock(&request, sizeof(request));
    if (sync_policy(manager)) { manager->status.failure = CONTROL_FAILED; goto done; }
    int loaded = store_load(&saved);
    if (loaded) {
        if (loaded < 0) manager->status.failure = STORE_FAILED;
        goto done;
    }
    request.ssid_length = saved.ssid_length;
    request.password_length = saved.password_length;
    memcpy(request.ssid, saved.ssid, sizeof(request.ssid));
    memcpy(request.password, saved.password, sizeof(request.password));
    if (!valid_request(&request) || derive(&manager->profile, &request)) {
        erase_profile(manager); manager->status.failure = STORE_FAILED; goto done;
    }
    manager->status.generation++;
    manager->resume = true;
    manager->policy_generation = 0;
    if (sync_policy(manager)) { erase_profile(manager); manager->status.failure = CONTROL_FAILED; }
done:
    OPENSSL_cleanse(&saved, sizeof(saved));
    OPENSSL_cleanse(&request, sizeof(request));
    (void)munlock(&saved, sizeof(saved));
    (void)munlock(&request, sizeof(request));
}

static void service_client(struct manager *manager, int listener)
{
    int client = accept4(listener, NULL, NULL, SOCK_CLOEXEC);
    if (client < 0) return;
    struct ucred credentials;
    socklen_t size = sizeof(credentials);
    struct request request = {0};
    (void)mlock(&request, sizeof(request));
    struct pollfd pollfd = {.fd = client, .events = POLLIN};
    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &credentials, &size) || credentials.uid != 0 ||
        poll(&pollfd, 1, 2000) != 1 ||
        recv(client, &request, sizeof(request), MSG_TRUNC) != sizeof(request) || !valid_request(&request)) goto done;
    if (request.operation == SAVE_QUERY) {
        struct wifi_saved saved = {0};
        int loaded = store_load(&saved);
        OPENSSL_cleanse(&saved, sizeof(saved));
        struct status status = manager->status;
        status.active = loaded == 0;
        status.profile = manager->profile.present;
        status.failure = loaded < 0 ? STORE_FAILED : !status.profile ? NO_PROFILE : NONE;
        (void)send(client, &status, sizeof(status), MSG_NOSIGNAL);
    } else if (request.operation == SAVE) {
        uint64_t expected;
        memcpy(&expected, request.ssid, sizeof(expected));
        if (!manager->profile.present || expected != manager->status.generation || manager->status.active) {
            struct status status = manager->status;
            status.active = false;
            status.failure = PROFILE_CHANGED;
            (void)send(client, &status, sizeof(status), MSG_NOSIGNAL);
        } else storage_operation(manager, client, false);
    } else if (request.operation == FORGET || request.operation == DISCONNECT || request.operation == FORGET_SAVED) {
        uint64_t expected;
        memcpy(&expected, request.ssid, sizeof(expected));
        bool changed = request.operation == FORGET_SAVED && expected != manager->status.generation;
        int marker = open(ADMIN "/loaded", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        bool suppressed = marker >= 0 || errno == EEXIST;
        if (marker >= 0 && close(marker)) suppressed = false;
        erase_profile(manager);
        manager->status.generation++;
        finish(manager, CANCELLED);
        int failed = 0;
        if (manager->remote[0] && !manager->status.wired) {
            failed = manager->command.fd < 0 && control_open(&manager->command, manager->remote);
            if (!failed) failed = control_ok(&manager->command, "REMOVE_NETWORK all");
        }
        if (!failed) manager->network = -1;
        manager->status.failure = failed || !suppressed ? CONTROL_FAILED : NONE;
        if (changed) manager->status.failure = PROFILE_CHANGED;
        if (request.operation == FORGET_SAVED && !changed && suppressed) storage_operation(manager, client, true);
        else (void)send(client, &manager->status, sizeof(manager->status), MSG_NOSIGNAL);
    } else if (request.operation == RESTORE) {
        restore_once(manager);
        struct status status = manager->status;
        status.active = false;
        (void)send(client, &status, sizeof(status), MSG_NOSIGNAL);
    } else if (sync_policy(manager)) {
        manager->resume = manager->resume_pending = false;
        finish(manager, CONTROL_FAILED);
        (void)send(client, &manager->status, sizeof(manager->status), MSG_NOSIGNAL);
    } else if ((request.operation == CONNECT || request.operation == RETRY) && manager->status.wired) {
        struct status status = manager->status;
        status.failure = WIRED_PRIORITY;
        (void)send(client, &status, sizeof(status), MSG_NOSIGNAL);
    } else if (request.operation == STATUS) {
        struct status status = manager->status;
        status.profile = manager->profile.present;
        status.ipv4 = manager->addresses.ipv4;
        status.ipv6 = manager->addresses.ipv6;
        (void)send(client, &status, sizeof(status), MSG_NOSIGNAL);
    } else {
        manager->resume = manager->resume_pending = false;
        manager->status.generation++;
        finish(manager, CANCELLED);
        if (request.operation == CONNECT) {
            begin(manager, client, CONNECT, &request); client = -1;
        } else if (request.operation == RETRY) {
            begin(manager, client, RETRY, NULL); client = -1;
        }
        if (client >= 0) {
            manager->status.profile = manager->profile.present;
            (void)send(client, &manager->status, sizeof(manager->status), MSG_NOSIGNAL);
        }
    }
done:
    OPENSSL_cleanse(&request, sizeof(request));
    (void)munlock(&request, sizeof(request));
    if (client >= 0) close(client);
}

static void tick(struct manager *manager)
{
    long long now = milliseconds();
    if (manager->status.phase == READY && !manager->addresses.fresh) {
        manager->status.phase = ACQUIRING_ADDRESS;
        manager->status.active = true;
        manager->status.attempt = 3;
        manager->deadline = manager->overall = now + 45 * WIFI_SECOND;
    }
    if (!manager->status.active) return;
    if (now >= manager->overall) {
        finish(manager, manager->status.phase == ACQUIRING_ADDRESS ? ADDRESS_FAILED :
               manager->status.failure ? manager->status.failure : CONNECTION_TIMEOUT);
    } else if (manager->next_attempt) {
        if (now >= manager->next_attempt && start_attempt(manager)) finish(manager, CONTROL_FAILED);
    } else if (manager->status.phase == ACQUIRING_ADDRESS && manager->addresses.fresh &&
               (manager->addresses.ipv4 || manager->addresses.ipv6)) {
        if (!current_network(manager, true)) {
            failed_attempt(manager, CONNECTION_TIMEOUT);
            return;
        }
        manager->status.phase = READY;
        manager->status.resuming = false;
        manager->status.failure = NONE;
        manager->status.active = false;
        publish(manager);
    } else if (now >= manager->deadline) {
        enum failure failure = manager->status.phase == ACQUIRING_ADDRESS ? ADDRESS_FAILED :
            manager->scan_complete && !manager->seen_ssid ? AP_MISSING : CONNECTION_TIMEOUT;
        failed_attempt(manager, failure);
    }
    if (manager->status.active && now - manager->last_report >= WIFI_SECOND) publish(manager);
}

static int admin_directory(void)
{
    struct stat info;
    struct statfs fs;
    if (mkdir(ADMIN, 0700) && errno != EEXIST) return -1;
    int directory = open(ADMIN, O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW);
    if (directory < 0) return -1;
    int failed = fstat(directory, &info) || info.st_uid != 0 || (info.st_mode & 0777) != 0700 ||
                 fstatfs(directory, &fs) || fs.f_type != TMPFS_MAGIC;
    close(directory);
    return failed ? -1 : 0;
}

static int admin_bind(int listener, const struct sockaddr_un *local)
{
    mode_t previous = umask(0177);
    int result = bind(listener, (const struct sockaddr *)local, sizeof(*local));
    int saved = errno;
    umask(previous);
    errno = saved;
    return result;
}

static void server(void)
{
    if (setsid() < 0) _exit(1);
    int null = open("/dev/null", O_RDWR | O_CLOEXEC);
    if (null < 0) _exit(1);
    for (int i = 0; i < 3; i++) if (dup2(null, i) < 0) _exit(1);
    long maximum = sysconf(_SC_OPEN_MAX);
    if (maximum < 0 || maximum > 65536) maximum = 65536;
    for (int i = 3; i < maximum; i++) close(i);
    if (admin_directory()) _exit(1);
    int lock = open(LOCK, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    struct stat info;
    if (lock < 0 || fstat(lock, &info) || !S_ISREG(info.st_mode) || info.st_uid || (info.st_mode & 0777) != 0600 ||
        flock(lock, LOCK_EX | LOCK_NB)) _exit(1);
    int listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    struct sockaddr_un local = {.sun_family = AF_UNIX, .sun_path = CONTROL};
    if (listener < 0) _exit(1);
    if (unlink(CONTROL) && errno != ENOENT) _exit(1);
    if (admin_bind(listener, &local) || chmod(CONTROL, 0600) || listen(listener, 8)) _exit(1);
    struct manager manager = {.client = -1, .network = -1,
        .command = {.fd = -1}, .monitor = {.fd = -1}, .addresses = {.fd = -1}};
    (void)mlock(&manager.profile, sizeof(manager.profile));
    running_manager = &manager;
    if (getrandom(&manager.status.generation, sizeof(manager.status.generation), 0) != sizeof(manager.status.generation)) _exit(1);
    while (!interrupted) {
        if (milliseconds() - manager.policy_checked >= WIFI_SECOND && sync_policy(&manager)) {
            manager.resume = manager.resume_pending = false;
            if (manager.status.failure != CONTROL_FAILED) finish(&manager, CONTROL_FAILED);
        }
        if (manager.resume_pending) {
            if (!select_interface(&manager)) {
                manager.resume_pending = false;
                begin(&manager, -1, RETRY, NULL);
            } else if (milliseconds() >= manager.resume_deadline) {
                manager.resume_pending = false;
                finish(&manager, CONTROL_FAILED);
            }
        }
        struct pollfd fds[] = {{.fd = listener, .events = POLLIN},
            {.fd = manager.monitor.fd, .events = POLLIN}, {.fd = manager.addresses.fd, .events = POLLIN},
            {.fd = manager.client, .events = POLLIN | POLLHUP}};
        uint64_t generation = manager.monitor_generation;
        unsigned int address_sequence = manager.addresses.sequence;
        int ready = poll(fds, 4, WIFI_SECOND);
        if (ready < 0 && errno != EINTR) break;
        if (fds[0].revents & POLLIN) service_client(&manager, listener);
        if ((fds[1].revents & POLLIN) && generation == manager.monitor_generation && fds[1].fd == manager.monitor.fd) {
            char event[8192];
            if (control_receive(manager.monitor.fd, event, sizeof(event))) finish(&manager, CONTROL_FAILED);
            else process_event(&manager, generation, event);
            OPENSSL_cleanse(event, sizeof(event));
        }
        if ((fds[2].revents & POLLIN) && address_sequence == manager.addresses.sequence &&
            fds[2].fd == manager.addresses.fd && wifi_address_read(&manager.addresses)) {
            manager.addresses.ipv4 = manager.addresses.ipv6 = false;
            if (wifi_address_dump(&manager.addresses, manager.addresses.interface)) finish(&manager, CONTROL_FAILED);
        }
        if (manager.client >= 0 && fds[3].fd == manager.client && (fds[3].revents & (POLLIN | POLLHUP | POLLERR)))
            finish(&manager, CANCELLED);
        tick(&manager);
    }
    retire_network(&manager);
    OPENSSL_cleanse(&manager.profile, sizeof(manager.profile));
    (void)munlock(&manager.profile, sizeof(manager.profile));
    unlink(CONTROL);
    _exit(0);
}

static int connect_admin(bool start, struct request *secret)
{
    if (admin_directory()) return -1;
    long long started = milliseconds(), last_report = started;
    struct sockaddr_un server_address = {.sun_family = AF_UNIX, .sun_path = CONTROL};
    for (int attempt = 0; attempt < (start ? 60 : 1); attempt++) {
        if (milliseconds() - last_report >= WIFI_SECOND) {
            printf("Preparing, elapsed %lld seconds / 準備中、%lld秒経過\n",
                   (milliseconds() - started) / WIFI_SECOND, (milliseconds() - started) / WIFI_SECOND);
            fflush(stdout);
            last_report = milliseconds();
        }
        struct stat info;
        if (!lstat(CONTROL, &info)) {
            if (!S_ISSOCK(info.st_mode) || info.st_uid != 0 || (info.st_mode & 0777) != 0600) return -1;
        } else if (errno != ENOENT) return -1;
        int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
        if (fd < 0) return -1;
        if (!lstat(CONTROL, &info) && S_ISSOCK(info.st_mode) && info.st_uid == 0 &&
            (info.st_mode & 0777) == 0600 && !connect(fd, (struct sockaddr *)&server_address, sizeof(server_address))) {
            struct ucred peer;
            socklen_t length = sizeof(peer);
            if (!getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) && peer.uid == 0) return fd;
        }
        close(fd);
        if (!start) break;
        if (!attempt) {
            pid_t child = fork();
            if (child < 0) return -1;
            if (!child) { OPENSSL_cleanse(secret, sizeof(*secret)); server(); }
        }
        if (interrupted) break;
        (void)poll(NULL, 0, 50);
    }
    return start ? -1 : -2;
}

static int storage_command(bool remove_saved)
{
    struct request request = {.operation = remove_saved ? FORGET : SAVE_QUERY};
    struct status status;
    int fd = connect_admin(remove_saved, &request);
    if (fd < 0) {
        fputs("No RAM profile or control unavailable / RAMの設定がないか、制御に失敗しました\n", stderr);
        return 1;
    }
    int result = 1;
    struct pollfd waiting = {.fd = fd, .events = POLLIN};
    if (send(fd, &request, sizeof(request), MSG_NOSIGNAL) != sizeof(request) ||
        poll(&waiting, 1, 5000) != 1 || recv(fd, &status, sizeof(status), MSG_TRUNC) != sizeof(status)) goto done;
    close(fd); fd = -1;
    if (!remove_saved && status.failure) { print_status(&status); goto done; }
    uint64_t generation = status.generation;
    if (remove_saved) {
        puts("Remove saved Wi-Fi settings? Logical deletion only; LUKS2 protects stored blocks. "
             "Change the password at the AP if exposed. / 保存したWi-Fi設定を削除しますか。"
             "論理削除だけで、残存blockの保護はLUKS2に頼ります。漏洩時はAP側でpasswordを変更してください。");
    } else {
        if (status.active) puts("Existing saved settings will be replaced / 既存の保存設定を置き換えます");
        puts("Save the current Wi-Fi settings for automatic connection after unlock? / "
             "現在のWi-Fi設定を保存し、解錠後に自動接続しますか。");
    }
    puts("Cancel allowed before writing; cancellation is deferred after writing begins / "
         "書き込み前は中断できます。開始後の中断は安全な区切りまで保留します");
    fflush(stdout);
    int tty = open("/dev/tty", O_RDWR | O_CLOEXEC | O_NOCTTY);
    struct termios original;
    unsigned char answer[8] = {0};
    size_t length = 0;
    if (tty < 0) goto done;
    if (tcgetattr(tty, &original)) { close(tty); goto done; }
    int confirmed = !read_secret_line(tty, "Confirm [y/N] / 確認 [y/N]: ", answer, sizeof(answer), &length) &&
        length == 1 && (answer[0] == 'y' || answer[0] == 'Y');
    if (tcsetattr(tty, TCSANOW, &original)) confirmed = false;
    close(tty);
    OPENSSL_cleanse(answer, sizeof(answer));
    if (!confirmed || interrupted) {
        puts("Not saved or deleted; RAM secrets already cleared for deletion / "
             "保存先は変更しません。削除の操作ではRAMの秘密を消去済みです");
        goto done;
    }
    request.operation = remove_saved ? FORGET_SAVED : SAVE;
    memcpy(request.ssid, &generation, sizeof(generation));
    fd = connect_admin(false, &request);
    if (fd < 0 || interrupted) goto done;
    if (send(fd, &request, sizeof(request), MSG_NOSIGNAL) != sizeof(request)) goto done;
    for (;;) {
        waiting.fd = fd; waiting.revents = 0;
        int ready = poll(&waiting, 1, 2000);
        if (ready < 0 && errno == EINTR) continue;
        if (!ready) continue;
        if (ready < 0 || !(waiting.revents & POLLIN) ||
            recv(fd, &status, sizeof(status), MSG_TRUNC) != sizeof(status)) break;
        if (status.active) {
            printf("Wi-Fi storage: stage %u/5, elapsed %u seconds; cancellation deferred / "
                   "Wi-Fiの保存先を操作中: 段階%u/5、%u秒経過。中断は保留します\n",
                   status.attempt, status.elapsed, status.attempt, status.elapsed);
            fflush(stdout);
        } else {
            if (status.failure) print_status(&status);
            else {
                puts("Wi-Fi storage operation complete; filesystem synchronized / "
                     "Wi-Fiの保存先の操作とfile systemの同期を完了しました");
                result = 0;
            }
            break;
        }
    }
done:
    if (fd >= 0) close(fd);
    return interrupted ? 128 + interrupted : result;
}

int main(int argc, char **argv)
{
    if (geteuid() || getuid()) { fputs("Root required / root権限が必要です\n", stderr); return 1; }
    bool remove_saved = argc == 3 && !strcmp(argv[1], "forget") && !strcmp(argv[2], "--saved");
    bool save = argc == 2 && !strcmp(argv[1], "save");
    if (save || remove_saved) {
        if (harden()) return 1;
        return storage_command(remove_saved);
    }
    if (argc != 2) { fputs("Usage: msd-wifi connect/status/retry/disconnect/forget/save; forget --saved / subcommandを指定してください\n", stderr); return 1; }
    struct request request = {0};
    const char *names[] = {"", "connect", "status", "retry", "disconnect", "forget"};
    for (size_t i = CONNECT; i <= FORGET; i++) if (!strcmp(argv[1], names[i])) request.operation = i;
    if (!strcmp(argv[1], "restore")) request.operation = RESTORE;
    if (!request.operation || harden()) { fputs("Command refused / commandを実行できません\n", stderr); return 1; }
    (void)mlock(&request, sizeof(request));
    int result = 1, fd = -1;
    if (request.operation == CONNECT) {
        if (read_credentials(&request) || !valid_request(&request)) {
            fputs("Input cancelled or invalid / 入力を中断したか、値が不正です\n", stderr); goto done;
        }
    }
    if (request.operation != STATUS) {
        puts("Preparing Wi-Fi operation / Wi-Fiの操作を準備しています\n"
             "Cancel allowed. No settings will be saved. / 中断できます。設定は保存しません。");
        fflush(stdout);
    }
    fd = connect_admin(request.operation == CONNECT || request.operation == RETRY || request.operation == RESTORE ||
                       request.operation == DISCONNECT || request.operation == FORGET, &request);
    if (fd < 0) {
        if (fd == -2 && (request.operation == STATUS || request.operation == DISCONNECT || request.operation == FORGET)) {
            struct firewall_request policy;
            struct status status = {0};
            if (!policy_query(&policy)) status.wired = policy.ifindex;
            print_status(&status); result = 0;
        } else fputs("Control unavailable / 制御に失敗しました\n", stderr);
        goto done;
    }
    enum operation operation = request.operation;
    bool watch = operation == CONNECT || operation == RETRY;
    if (send(fd, &request, sizeof(request), MSG_NOSIGNAL) != sizeof(request)) goto done;
    OPENSSL_cleanse(&request, sizeof(request));
    while (!interrupted) {
        struct pollfd pollfd = {.fd = fd, .events = POLLIN};
        if (poll(&pollfd, 1, 5000) < 0 && errno == EINTR) continue;
        if (!(pollfd.revents & POLLIN)) break;
        struct status status;
        if (recv(fd, &status, sizeof(status), MSG_TRUNC) != sizeof(status) || status.phase > READY || status.failure > PROFILE_CHANGED) break;
        print_status(&status);
        if (!watch || !status.active) {
            result = operation == STATUS || status.failure == NONE ||
                (operation == DISCONNECT && status.failure == CANCELLED) ? 0 : 1;
            break;
        }
    }
done:
    OPENSSL_cleanse(&request, sizeof(request));
    (void)munlock(&request, sizeof(request));
    if (fd >= 0) close(fd);
    if (interrupted) { fputs("Cancelled / 中断しました\n", stderr); return 128 + interrupted; }
    return result;
}
