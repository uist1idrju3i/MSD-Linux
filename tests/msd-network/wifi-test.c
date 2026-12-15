#define main wifi_command_main
#include "../../package/msd-network/wifi.c"
#undef main
#include <assert.h>

static void admin_socket_mode(void)
{
    struct sockaddr_un local = {.sun_family = AF_UNIX, .sun_path = WIFI_RUN "/bind-mode"};
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    assert(fd >= 0);
    mode_t previous = umask(0022);
    assert(!admin_bind(fd, &local));
    struct stat info;
    assert(!lstat(local.sun_path, &info));
    assert(S_ISSOCK(info.st_mode) && (info.st_mode & 0777) == 0600);
    assert(umask(0022) == 0022);
    assert(admin_bind(fd, &local) == -1 && errno == EADDRINUSE);
    assert(umask(0022) == 0022);
    assert(admin_bind(-1, &local) == -1 && errno == EBADF);
    assert(umask(previous) == 0022);
    close(fd);
    assert(!unlink(local.sun_path));
    puts("WIFI_NATIVE_BIND_MODE=PASS");
}

static void address_policy(void)
{
    unsigned char bytes[16];
    const char *good4[] = {"1.1.1.1", "10.0.0.1", "172.16.0.1", "192.168.255.254", "192.0.0.9", "192.0.0.10"};
    const char *bad4[] = {"0.0.0.0", "127.0.0.1", "169.254.1.1", "100.64.0.1", "192.0.2.1", "224.0.0.1", "255.255.255.255"};
    for (size_t i = 0; i < sizeof(good4)/sizeof(*good4); i++) {
        assert(inet_pton(AF_INET, good4[i], bytes) == 1);
        assert(wifi_address_usable(AF_INET, bytes, 0, RT_SCOPE_UNIVERSE));
    }
    for (size_t i = 0; i < sizeof(bad4)/sizeof(*bad4); i++) {
        assert(inet_pton(AF_INET, bad4[i], bytes) == 1);
        assert(!wifi_address_usable(AF_INET, bytes, 0, RT_SCOPE_UNIVERSE));
    }
    const char *good6[] = {"2001:4860::1", "fc00::1", "fdff::2"};
    const char *bad6[] = {"::", "::1", "fe80::1", "ff02::1", "2001:db8::1", "3fff::1"};
    for (size_t i = 0; i < sizeof(good6)/sizeof(*good6); i++) {
        assert(inet_pton(AF_INET6, good6[i], bytes) == 1);
        assert(wifi_address_usable(AF_INET6, bytes, 0, RT_SCOPE_UNIVERSE));
        assert(!wifi_address_usable(AF_INET6, bytes, IFA_F_TENTATIVE, RT_SCOPE_UNIVERSE));
        assert(!wifi_address_usable(AF_INET6, bytes, IFA_F_DEPRECATED, RT_SCOPE_UNIVERSE));
        assert(!wifi_address_usable(AF_INET6, bytes, IFA_F_DADFAILED, RT_SCOPE_UNIVERSE));
        assert(!wifi_address_usable(AF_INET6, bytes, 0, RT_SCOPE_LINK));
    }
    for (size_t i = 0; i < sizeof(bad6)/sizeof(*bad6); i++) {
        assert(inet_pton(AF_INET6, bad6[i], bytes) == 1);
        assert(!wifi_address_usable(AF_INET6, bytes, 0, RT_SCOPE_UNIVERSE));
    }
}

static void address_messages(void)
{
    struct wifi_addresses addresses = {.fd = -1, .interface = 11, .sequence = 5};
    struct {
        struct nlmsghdr header;
        struct ifaddrmsg message;
        struct rtattr attr;
        unsigned char bytes[4];
    } packet = {.header = {.nlmsg_len = sizeof(packet), .nlmsg_type = RTM_NEWADDR, .nlmsg_seq = 5,
                           .nlmsg_flags = NLM_F_MULTI},
        .message = {.ifa_family = AF_INET, .ifa_index = 11, .ifa_scope = RT_SCOPE_UNIVERSE},
        .attr = {.rta_len = RTA_LENGTH(4), .rta_type = IFA_LOCAL}, .bytes = {10, 77, 0, 2}};
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(!addresses.ipv4);
    struct nlmsghdr done = {.nlmsg_len = sizeof(done), .nlmsg_type = NLMSG_DONE, .nlmsg_seq = 5};
    assert(!wifi_address_message(&addresses, &done));
    wifi_address_flags(&addresses);
    assert(addresses.ipv4 && !addresses.ipv6);
    packet.message.ifa_flags = IFA_F_DEPRECATED;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(!addresses.ipv4);
    packet.message.ifa_flags = 0;
    packet.header.nlmsg_seq = 4;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(!addresses.ipv4);
    packet.header.nlmsg_seq = 0;
    packet.header.nlmsg_flags = 0;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(addresses.ipv4);
    assert(addresses.fresh);
    packet.header.nlmsg_flags = NLM_F_MULTI;
    packet.header.nlmsg_seq = 5;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(addresses.fresh);
    packet.header.nlmsg_flags = 0;
    packet.header.nlmsg_seq = 0;
    packet.header.nlmsg_type = RTM_DELADDR;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(!addresses.ipv4);
    assert(!addresses.fresh);
    packet.header.nlmsg_seq = 12345;
    packet.header.nlmsg_type = RTM_NEWADDR;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(addresses.ipv4);
    packet.header.nlmsg_type = RTM_DELADDR;
    assert(!wifi_address_message(&addresses, &packet.header));
    wifi_address_flags(&addresses);
    assert(!addresses.ipv4);
    done.nlmsg_flags = NLM_F_DUMP_INTR;
    assert(wifi_address_message(&addresses, &done));
    packet.header.nlmsg_len = NLMSG_LENGTH(1);
    assert(wifi_address_message(&addresses, &packet.header));
}

static void address_generation(void)
{
    struct wifi_addresses state = {.fd = -1, .interface = 11, .sequence = 7, .complete = true};
    state.baseline[0] = (struct wifi_address){.family = AF_INET, .used = true, .timed = true,
        .bytes = {10, 77, 0, 2}, .created = 17, .updated = 18};
    struct {
        struct nlmsghdr header;
        struct ifaddrmsg message;
        struct rtattr attr;
        unsigned char bytes[4];
        struct rtattr cache_attr;
        struct ifa_cacheinfo cache;
    } packet = {.header = {.nlmsg_len = sizeof(packet), .nlmsg_type = RTM_NEWADDR,
                          .nlmsg_seq = 7, .nlmsg_flags = NLM_F_MULTI},
        .message = {.ifa_family = AF_INET, .ifa_index = 11, .ifa_scope = RT_SCOPE_UNIVERSE},
        .attr = {.rta_len = RTA_LENGTH(4), .rta_type = IFA_LOCAL}, .bytes = {10, 77, 0, 2},
        .cache_attr = {.rta_len = RTA_LENGTH(sizeof(struct ifa_cacheinfo)), .rta_type = IFA_CACHEINFO},
        .cache = {.ifa_valid = 100, .ifa_prefered = 100, .cstamp = 17, .tstamp = 18}};
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(state.ipv4 && !state.fresh);
    packet.cache.tstamp = 19;
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(state.ipv4 && state.fresh);
    packet.cache.tstamp = 17;
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(state.ipv4 && !state.fresh);
    packet.cache.cstamp = 20;
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(state.fresh);
    packet.header.nlmsg_len = offsetof(__typeof__(packet), cache_attr);
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(!state.fresh);
    packet.bytes[3] = 3;
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(state.fresh);
    packet.header.nlmsg_type = RTM_DELADDR;
    assert(!wifi_address_message(&state, &packet.header));
    wifi_address_flags(&state);
    assert(!state.fresh);
}

int main(void)
{
    struct request request = {.operation = CONNECT, .ssid_length = 4, .password_length = 8,
        .ssid = "IEEE", .password = "password"};
    struct profile profile;
    assert(valid_request(&request) && !derive(&profile, &request));
    assert(!strcmp(profile.psk, "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e"));
    assert(!strcmp(profile.sae, "70617373776f7264"));
    OPENSSL_cleanse(&profile, sizeof(profile));
    for (size_t i = 0; i < sizeof(profile); i++) assert(!((unsigned char *)&profile)[i]);
    request.ssid_length = 0; assert(!valid_request(&request));
    request.ssid_length = 33; assert(!valid_request(&request));
    request.ssid_length = 32; request.password_length = 63;
    memset(request.password, ' ', 63); assert(valid_request(&request));
    request.password[0] = '\n'; assert(!valid_request(&request));
    request.password[0] = 127; assert(!valid_request(&request));
    request.password[0] = '"'; assert(valid_request(&request));
    request.password_length = 7; assert(!valid_request(&request));
    request.password_length = 64; assert(!valid_request(&request));
    request.operation = 99; assert(!valid_request(&request));
    char encoded[40]; hex((unsigned char *)"\"\nSET_NETWORK", 13, encoded);
    assert(!strchr(encoded, '\n') && !strchr(encoded, '"'));
    struct manager manager = {.client = -1, .network = -1, .command = {.fd = -1},
        .monitor = {.fd = -1}, .status = {.generation = 17, .phase = ACQUIRING_ADDRESS, .active = true},
        .monitor_generation = 17, .deadline = 12345};
    process_event(&manager, 16, "<3>CTRL-EVENT-AUTH-REJECT bssid=00:00:00:00:00:00");
    process_event(&manager, 17, "<3>CTRL-EVENT-CONNECTED - completed [id=99]");
    process_event(&manager, 17, "<3>SME: Trying to authenticate with an AP");
    process_event(&manager, 17, "<3>CTRL-EVENT-SCAN-RESULTS");
    process_event(&manager, 17, "<3>CTRL-EVENT-AUTH-REJECT bssid=00:00:00:00:00:00");
    assert(manager.status.phase == ACQUIRING_ADDRESS && manager.deadline == 12345);
    struct manager disconnected = {.client = -1, .network = -1, .command = {.fd = -1},
        .monitor = {.fd = -1}, .status = {.generation = 18, .phase = ACQUIRING_ADDRESS,
        .active = true, .attempt = 1}, .monitor_generation = 18,
        .addresses = {.ipv4 = true}, .overall = milliseconds() + 300 * WIFI_SECOND};
    process_event(&disconnected, 17, "<3>CTRL-EVENT-DISCONNECTED bssid=00:00:00:00:00:00");
    assert(disconnected.status.phase == ACQUIRING_ADDRESS && !disconnected.next_attempt);
    process_event(&disconnected, 18, "<3>CTRL-EVENT-DISCONNECTED bssid=00:00:00:00:00:00");
    assert(disconnected.status.phase == OFFLINE && disconnected.next_attempt);
    tick(&disconnected);
    assert(disconnected.status.phase != READY);
    disconnected.status.phase = ACQUIRING_ADDRESS;
    disconnected.status.attempt = 3;
    disconnected.next_attempt = 0;
    process_event(&disconnected, 18, "<3>CTRL-EVENT-DISCONNECTED bssid=00:00:00:00:00:00");
    assert(disconnected.status.phase == OFFLINE && !disconnected.status.active);
    assert(disconnected.status.failure == CONNECTION_TIMEOUT);
    manager.status.phase = SCANNING; manager.status.attempt = 3;
    manager.scan_complete = true; manager.deadline = 0; manager.overall = milliseconds() + 300000;
    tick(&manager);
    assert(!manager.status.active && manager.status.failure == AP_MISSING);
    manager.status.active = true; manager.status.phase = ACQUIRING_ADDRESS;
    manager.overall = 0;
    tick(&manager);
    assert(!manager.status.active && manager.status.failure == ADDRESS_FAILED);
    struct manager erased = {.resume = true, .resume_pending = true};
    memset(&erased.profile, 0xa5, sizeof(erased.profile));
    erase_profile(&erased);
    struct profile empty = {0};
    assert(!memcmp(&erased.profile, &empty, sizeof(empty)));
    assert(!erased.resume && !erased.resume_pending);
    address_policy(); address_messages(); address_generation(); admin_socket_mode();
    assert(!harden());
    struct rlimit core; assert(!getrlimit(RLIMIT_CORE, &core) && !core.rlim_cur && !core.rlim_max);
    assert(prctl(PR_GET_DUMPABLE) == 0);
    puts("WIFI_NATIVE_STATE_ADDRESS_SECRETS=PASS");
    return 0;
}
