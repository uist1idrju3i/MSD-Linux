#include <dirent.h>
#include <openssl/evp.h>
#include <pty.h>
#include <termios.h>

static const char fixture_ssid[] = "hwsim-fixture";
static const char fixture_password[] = "fixture-only-4578";
static const char fixture_wrong[] = "fixture-wrong-4578";

static int configure_ap(const char *mode)
{
    FILE *config = fopen("/run/hwsim/ap.conf", "w");
    if (!config) die("AP config");
    fprintf(config, "interface=wlan1\ndriver=nl80211\nssid=%s\nhw_mode=g\nchannel=1\nwpa=2\n"
            "wpa_key_mgmt=%s\nrsn_pairwise=CCMP\nieee80211w=%d\nwpa_passphrase=%s\n"
            "ctrl_interface=/run/hwsim/ap\n", fixture_ssid, !strcmp(mode, "sae") ? "SAE" : "WPA-PSK",
            !strcmp(mode, "nonpmf") ? 0 : 2, fixture_password);
    if (fclose(config)) die("close AP config");
    config = fopen("/run/hwsim/udhcpd.conf", "w");
    if (!config) die("DHCP config");
    fputs("start 10.77.0.2\nend 10.77.0.3\ninterface wlan1\noption subnet 255.255.255.0\n"
          "option router 10.77.0.1\noption lease 600\nlease_file /run/hwsim/leases\n"
          "pidfile /run/hwsim/udhcpd.pid\nauto_time 0\n", config);
    if (fclose(config)) die("close DHCP config");
    unlink("/run/hwsim/limits");
    if (!strcmp(mode, "wpa2")) {
        config = fopen("/run/hwsim/limits", "w");
        if (!config || fclose(config)) die("limits marker");
        config = fopen("/run/hwsim/udhcpd.conf", "a");
        if (!config) die("limits DHCP config");
        fputs("option dns 192.0.2.53\noption domain poison.invalid\noption hostname poison-host\n"
              "option ntpsrv 192.0.2.123\noption mtu 1000\noption 224 01020304\n", config);
        if (fclose(config)) die("limits DHCP options");
    }
    return 0;
}

static void ap_address(void)
{
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    struct ifreq request = {0};
    strcpy(request.ifr_name, "wlan1");
    struct sockaddr_in *address = (struct sockaddr_in *)&request.ifr_addr;
    address->sin_family = AF_INET;
    if (inet_pton(AF_INET, "10.77.0.1", &address->sin_addr) != 1 || ioctl(fd, SIOCSIFADDR, &request)) die("AP address");
    address->sin_addr.s_addr = htonl(0xffffff00);
    if (ioctl(fd, SIOCSIFNETMASK, &request) || ioctl(fd, SIOCGIFFLAGS, &request)) die("AP netmask");
    request.ifr_flags |= IFF_UP;
    if (ioctl(fd, SIOCSIFFLAGS, &request)) die("AP up");
    close(fd);
}

static void start_dhcp(void)
{
    if (!access("/run/hwsim/limits", R_OK)) start_ra();
    pid_t parent = getpid(), child = fork();
    if (child < 0) die("DHCP fork");
    if (!child) {
        if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(1);
        execl("/run/hwsim/busybox", "busybox", "udhcpd", "-f", "/run/hwsim/udhcpd.conf", (char *)NULL);
        _exit(127);
    }
    printf("HWSIM_DHCP_STARTED pid=%ld\n", (long)child);
}

static int manage(const char *mode)
{
    int master, status = 0, stage = 0;
    pid_t child = forkpty(&master, NULL, NULL, NULL);
    if (child < 0) die("forkpty");
    if (!child) { execl("/usr/sbin/msd-wifi", "msd-wifi", "connect", (char *)NULL); _exit(127); }
    char *output = calloc(1, 262144);
    if (!output) die("PTY output");
    size_t length = 0;
    long start = now();
    while (now() - start < 310 && length < 262143) {
        struct pollfd pollfd = {.fd = master, .events = POLLIN};
        int ready = poll(&pollfd, 1, 1000);
        if (ready < 0 && errno == EINTR) continue;
        if (ready < 0) die("PTY poll");
        if (!(pollfd.revents & POLLIN)) {
            if (pollfd.revents & (POLLHUP | POLLERR)) break;
            continue;
        }
        ssize_t count = read(master, output + length, 262143 - length);
        if (count <= 0) break;
        length += count;
        output[length] = 0;
        if ((!stage && strstr(output, "SSID / ")) || (stage == 1 && strstr(output, "Password / "))) {
            struct termios settings;
            if (tcgetattr(master, &settings) || (settings.c_lflag & (ECHO | ECHONL))) die("PTY echo not disabled");
            const char *value = !stage ? (!strcmp(mode, "missing") ? "absent-fixture" : fixture_ssid) :
                               !strcmp(mode, "wrong") ? fixture_wrong : fixture_password;
            size_t size = strlen(value);
            if (write(master, value, size) != (ssize_t)size || write(master, "\n", 1) != 1) die("PTY input");
            stage++;
        }
    }
    if (now() - start >= 310 || length >= 262143) kill(child, SIGKILL);
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) die("PTY wait");
    int negative = strcmp(mode, "wpa2") && strcmp(mode, "sae");
    const char *expected = !strcmp(mode, "wrong") ? "Authentication failed / 認証の失敗" :
        !strcmp(mode, "missing") ? "AP not found / APが見つからない" :
        !strcmp(mode, "nonpmf") ? "PMF required / PMF対応が必要です" :
        !strcmp(mode, "noaddr") ? "Address acquisition failed / addressを取得できない" : "Ready / 接続できました";
    int passed = stage == 2 && WIFEXITED(status) && (negative ? WEXITSTATUS(status) == 1 : !WEXITSTATUS(status)) &&
        strstr(output, expected) && !strstr(output, fixture_password) && !strstr(output, fixture_wrong);
    if (!negative) passed = passed && strstr(output, "IPv4: available") && strstr(output, "IPv6: unavailable");
    if (!negative) {
        char reply[8192];
        int fd = control("/run/msd-network/wifi/ctrl/wlan0");
        request(fd, "STATUS", reply, sizeof(reply));
        passed = passed && strstr(reply, "wpa_state=COMPLETED\n") && strstr(reply, "pmf=2\n") &&
                 strstr(reply, "pairwise_cipher=CCMP\n") &&
                 strstr(reply, !strcmp(mode, "sae") ? "key_mgmt=SAE\n" : "key_mgmt=WPA2-PSK\n");
        close(fd); cleanup();
    }
    fwrite(output, 1, length, stdout);
    free(output);
    close(master);
    printf("HWSIM_CASE case=%s status=%s seconds=%ld\n", mode, passed ? "PASS" : "FAIL", now() - start);
    return passed ? 0 : 1;
}

static void encode_hex(const unsigned char *bytes, size_t size, char *output)
{
    for (size_t i = 0; i < size; i++) sprintf(output + i * 2, "%02x", bytes[i]);
}

static int audit_file(const char *path, const char *const *needles, size_t count)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return errno == ENOENT || errno == ESRCH ? 0 : -1;
    unsigned char buffer[131072];
    ssize_t length = read(fd, buffer, sizeof(buffer));
    close(fd);
    if (length < 0) return errno == ESRCH ? 0 : -1;
    if (length == sizeof(buffer)) return -1;
    for (size_t i = 0; i < count; i++) if (memmem(buffer, length, needles[i], strlen(needles[i]))) return -1;
    return 0;
}

static int audit(void)
{
    unsigned char psk[32];
    char psk_hex[65] = {0}, sae_hex[127] = {0}, wrong_hex[127] = {0};
    if (!PKCS5_PBKDF2_HMAC_SHA1(fixture_password, strlen(fixture_password), (const unsigned char *)fixture_ssid,
                               strlen(fixture_ssid), 4096, sizeof(psk), psk)) die("fixture PSK");
    encode_hex(psk, sizeof(psk), psk_hex);
    encode_hex((const unsigned char *)fixture_password, strlen(fixture_password), sae_hex);
    encode_hex((const unsigned char *)fixture_wrong, strlen(fixture_wrong), wrong_hex);
    const char *needles[] = {fixture_password, fixture_wrong, psk_hex, sae_hex, wrong_hex};
    int result = audit_file("/run/msd-network/wifi.log", needles, 5) || audit_file("/run/msd-network/dhcpcd.log", needles, 5);
    DIR *directory = opendir("/proc");
    if (!directory) die("proc audit");
    for (struct dirent *entry; (entry = readdir(directory));) {
        if (strspn(entry->d_name, "0123456789") != strlen(entry->d_name)) continue;
        char path[320];
        snprintf(path, sizeof(path), "/proc/%s/cmdline", entry->d_name);
        result |= audit_file(path, needles, 5);
        snprintf(path, sizeof(path), "/proc/%s/environ", entry->d_name);
        result |= audit_file(path, needles, 5);
    }
    closedir(directory);
    printf("HWSIM_SECRET_AUDIT=%s\n", result ? "FAIL" : "PASS");
    return result ? 1 : 0;
}

static int forgotten(void)
{
    char reply[8192];
    int fd = control("/run/msd-network/wifi/ctrl/wlan0");
    request(fd, "LIST_NETWORKS", reply, sizeof(reply));
    close(fd); cleanup();
    char *newline = strchr(reply, '\n');
    int passed = newline && !newline[1];
    printf("HWSIM_FORGET=%s\n", passed ? "PASS" : "FAIL");
    return passed ? 0 : 1;
}
