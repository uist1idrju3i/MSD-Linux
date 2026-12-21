#define main launcher_main
#include "../../package/msd-dns/launch.c"
#undef main

#include <dirent.h>

static int expect_denied(const char *op, int result, int confined)
{
	int error = result < 0 ? errno : 0;
	printf("DNS_SANDBOX uid=%u op=%s errno=%d\n", (unsigned)getuid(), op, error);
	return error != (confined ? EACCES : 0);
}

static int sandbox_control(int confined, const char *root)
{
	char allowed[PATH_MAX], known[PATH_MAX], created[PATH_MAX], moved[PATH_MAX], linked[PATH_MAX];
	snprintf(allowed, sizeof(allowed), "%s/allowed", root);
	snprintf(known, sizeof(known), "%s/known", root);
	snprintf(created, sizeof(created), "%s/created", root);
	snprintf(moved, sizeof(moved), "%s/moved", root);
	snprintf(linked, sizeof(linked), "%s/linked", root);
	const struct dns_path_rule rules[] = {{allowed, DNS_LL_READ}};
	if (confined && dns_landlock(rules, 1))
		return errno == ENOSYS || errno == EOPNOTSUPP ? 77 : 1;
	if (open(allowed, O_RDONLY) < 0)
		return 1;
	DIR *directory = opendir(root);
	int failed = expect_denied("opendir", directory ? 0 : -1, confined);
	if (directory)
		closedir(directory);
	int fd = open(known, O_RDONLY);
	failed |= expect_denied("read", fd, confined);
	if (fd >= 0)
		close(fd);
	fd = open(known, O_WRONLY | O_TRUNC);
	failed |= expect_denied("truncate", fd, confined);
	if (fd >= 0)
		close(fd);
	fd = open(created, O_WRONLY | O_CREAT | O_EXCL, 0600);
	failed |= expect_denied("create", fd, confined);
	if (fd >= 0)
		close(fd);
	failed |= expect_denied("rename", rename(known, moved), confined);
	failed |= expect_denied("link", link(confined ? known : moved, linked), confined);
	return failed;
}

int main(int argc, char **argv)
{
	if (argc == 4 && !strcmp(argv[1], "sandbox-control")) {
		const char *mode = argv[2];
		if (!strncmp(mode, "guest-", 6)) {
			drop_privileges(0);
			mode += 6;
		}
		if (!strcmp(mode, "unconfined"))
			return sandbox_control(0, argv[3]);
		if (!strcmp(mode, "confined"))
			return sandbox_control(1, argv[3]);
		return 2;
	}
	if (argc == 2 && !strcmp(argv[1], "route-open")) {
		struct __user_cap_header_struct header = {_LINUX_CAPABILITY_VERSION_3, 0};
		struct __user_cap_data_struct data[2] = {{0}};
		if (syscall(SYS_capset, &header, data))
			return 1;
		int fd = dns_route_open();
		if (fd < 0 || dns_route_drain(&fd) != 0)
			return 1;
		struct sockaddr_nl address;
		socklen_t size = sizeof(address);
		unsigned groups = RTMGRP_LINK | RTMGRP_IPV4_IFADDR | RTMGRP_IPV6_IFADDR |
			RTMGRP_IPV4_ROUTE | RTMGRP_IPV6_ROUTE;
		if (getsockname(fd, (struct sockaddr *)&address, &size) || address.nl_groups != groups)
			return 1;
		close(fd);
		puts("DNS_ROUTE_UNPRIVILEGED=1 groups=link,address4,address6,route4,route6");
		return 0;
	}
	if (argc == 2 && !strcmp(argv[1], "route-failure")) {
		int fd = open("/dev/null", O_RDONLY);
		if (fd < 0 || dns_route_drain(&fd) != -1 || fd != -1 || dns_route_drain(&fd))
			return 1;
		struct rlimit limit = {0};
		if (setrlimit(RLIMIT_NOFILE, &limit) || dns_route_open() != -1)
			return 1;
		if (dns_recheck_deadline(DNS_OFF, 11000, 1000, 0) != 11000)
			return 1;
		puts("DNS_ROUTE_FAILURE=periodic open=failed read=failed closed=1");
		return 0;
	}
	if (argc == 2 && !strcmp(argv[1], "route-messages")) {
		struct nlmsghdr messages[6] = {0};
		unsigned types[] = {RTM_NEWLINK, RTM_DELLINK, RTM_NEWADDR, RTM_DELADDR,
				    RTM_NEWROUTE, RTM_DELROUTE};
		for (unsigned i = 0; i < 6; i++) {
			messages[i].nlmsg_len = sizeof(messages[i]);
			messages[i].nlmsg_type = types[i];
			if (dns_route_messages(&messages[i], sizeof(messages[i])) != 1)
				return 1;
		}
		if (dns_route_messages(messages, sizeof(messages)) != 1 ||
		    dns_route_messages(messages, 0) != 0 ||
		    dns_route_messages(messages, 1) != -1)
			return 1;
		messages[0].nlmsg_type = NLMSG_NOOP;
		if (dns_route_messages(messages, sizeof(messages[0])) != 0)
			return 1;
		messages[0].nlmsg_type = NLMSG_OVERRUN;
		if (dns_route_messages(messages, sizeof(messages[0])) != -1)
			return 1;
		messages[0].nlmsg_type = NLMSG_ERROR;
		if (dns_route_messages(messages, sizeof(messages[0])) != -1)
			return 1;
		puts("DNS_ROUTE_EVENTS=coalesced empty=0 malformed=fallback overflow=fallback");
		return 0;
	}
	if (argc == 4 && !strcmp(argv[1], "profile-text")) {
		char text[1024];
		unsigned profile = (unsigned)atoi(argv[2]);
		size_t size = strtoul(argv[3], NULL, 10);
		if (profile >= PROFILE_COUNT || size > sizeof(text))
			return 2;
		format_profile(text, size, profile);
		fputs(text, stdout);
		return 0;
	}
	if (argc == 3 && !strcmp(argv[1], "check-path"))
		return protected_path(argv[2], 0) ? 0 : 1;
	if (argc == 2 && !strcmp(argv[1], "profiles")) {
		for (unsigned i = 0; i < PROFILE_COUNT; i++)
			printf("%s %u %s %s %s %s\n", profiles[i].name, profiles[i].port,
			       profiles[i].addresses[0], profiles[i].addresses[1],
			       profiles[i].addresses[2], profiles[i].addresses[3]);
		return 0;
	}
	if (argc == 2 && !strcmp(argv[1], "tamper")) {
		drop_privileges(0);
		const char *paths[] = {"/run/msd-dns/forward.conf", "/run/msd-dns/injected"};
		for (unsigned i = 0; i < 2; i++) {
			int fd = open(paths[i], O_WRONLY | O_CREAT | O_TRUNC, 0644);
			if (fd >= 0 || errno != EACCES)
				return 1;
		}
		puts("DNS_FAILOVER_PROFILE_TAMPER_DENIED=1");
		return 0;
	}
	if (argc == 2 && !strcmp(argv[1], "paths")) {
		if (!protected_path("/etc", 1) || protected_path("/etc", 0) ||
		    protected_path("/nonexistent-dns-state", 0) || ram_directory("/proc"))
			return 1;
		status_message(STDOUT_FILENO, 0);
		return 0;
	}
	if (argc != 4)
		return 2;
	struct profile profile = {.name = argv[1], .port = (unsigned short)atoi(argv[3])};
	SSL_CTX *ctx = tls_context();
	enum probe_result result = reachable(ctx, &profile, argv[2]);
	int ok = result == HEALTHY;
	SSL_CTX_free(ctx);
	printf("DOT_RESULT=%d\n", result);
	printf("DOT_PROBE=%d\n", ok);
	return ok ? 0 : 1;
}
