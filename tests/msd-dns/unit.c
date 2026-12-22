#define main launcher_main
#include "../../package/msd-dns/launch.c"
#undef main

#include <dirent.h>

static int probe_seccomp_control(void)
{
#if defined(__aarch64__)
	const struct {
		unsigned arch;
		long call;
		int result;
		int killed;
	} cases[] = {
		{0, SYS_getuid, 205, 0},
		{AUDIT_ARCH_AARCH64, SYS_getuid, 205, 1},
		{AUDIT_ARCH_AARCH64, SYS_getpid, 0, 0},
		{AUDIT_ARCH_ARM, SYS_getpid, 0, 1},
	};
	const struct rlimit zero = {0, 0};
	if (setrlimit(RLIMIT_CORE, &zero))
		return 1;
	for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
		pid_t pid = fork();
		if (pid < 0)
			return 1;
		if (!pid) {
			drop_privileges(0);
			if (dns_landlock(NULL, 0))
				_exit(2);
			if (cases[i].arch && (cases[i].arch == AUDIT_ARCH_AARCH64 ?
			    dns_probe_seccomp() : dns_probe_seccomp_arch(cases[i].arch)))
				_exit(3);
			long result = syscall(cases[i].call);
			_exit((cases[i].result ? result == cases[i].result : result > 0) ? 0 : 4);
		}
		int status;
		if (waitpid(pid, &status, 0) != pid ||
		    (!cases[i].killed ? (!WIFEXITED(status) || WEXITSTATUS(status)) :
			     (!WIFSIGNALED(status) || WTERMSIG(status) != SIGSYS)))
			return 1;
	}
	puts("DNS_PROBE_SECCOMP_CONTROLS=1");
	return 0;
#else
	return dns_probe_seccomp() != -1 || errno != EOPNOTSUPP;
#endif
}

static int expect_errno(const char *op, int result, int expected)
{
	int error = result < 0 ? errno : 0;
	printf("DNS_SANDBOX uid=%u op=%s errno=%d\n", (unsigned)getuid(), op, error);
	return error != expected;
}

static int sandbox_control(int confined, const char *root, const char *block)
{
	char allowed[PATH_MAX], known[PATH_MAX], created[PATH_MAX], moved[PATH_MAX], linked[PATH_MAX];
	snprintf(allowed, sizeof(allowed), "%s/allowed", root);
	snprintf(known, sizeof(known), "%s/known", root);
	snprintf(created, sizeof(created), "%s/created", root);
	snprintf(moved, sizeof(moved), "%s/moved", root);
	snprintf(linked, sizeof(linked), "%s/linked", root);
	const struct dns_path_rule rules[] = {{allowed, DNS_LL_READ}};
	int inherited = open(known, O_RDONLY);
	if (inherited < 0 || dup2(inherited, 20) != 20)
		return 1;
	if (inherited != 20)
		close(inherited);
	if (confined && syscall(SYS_close_range, 4U, UINT_MAX, 0))
		return 1;
	if (confined && dns_landlock(rules, 1))
		return errno == ENOSYS || errno == EOPNOTSUPP ? 77 : 1;
	int failed = expect_errno("inherited-fd", fcntl(20, F_GETFD), confined ? EBADF : 0);
	if (!confined)
		close(20);
	if (open(allowed, O_RDONLY) < 0)
		return 1;
	int expected = confined ? EACCES : 0;
	DIR *directory = opendir(root);
	failed |= expect_errno("opendir", directory ? 0 : -1, expected);
	if (directory)
		closedir(directory);
	int fd = open(known, O_RDONLY);
	failed |= expect_errno("read", fd, expected);
	if (fd >= 0)
		close(fd);
	fd = open(known, O_WRONLY | O_TRUNC);
	failed |= expect_errno("truncate", fd, expected);
	if (fd >= 0)
		close(fd);
	fd = open(created, O_WRONLY | O_CREAT | O_EXCL, 0600);
	failed |= expect_errno("create", fd, expected);
	if (fd >= 0)
		close(fd);
	failed |= expect_errno("rename", rename(known, moved), expected);
	failed |= expect_errno("link", link(confined ? known : moved, linked), expected);
	if (block) {
		fd = open(block, O_RDONLY);
		failed |= expect_errno("block-open", fd, expected);
		if (fd >= 0) {
			struct stat st;
			failed |= fstat(fd, &st) || !S_ISBLK(st.st_mode);
			close(fd);
		}
	}
	return failed;
}

int main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "probe-seccomp"))
		return probe_seccomp_control();
	if ((argc == 4 || argc == 5) && !strcmp(argv[1], "sandbox-control")) {
		const char *mode = argv[2];
		if (!strncmp(mode, "guest-", 6)) {
			drop_privileges(0);
			mode += 6;
		}
		if (!strcmp(mode, "unconfined"))
			return sandbox_control(0, argv[3], argv[4]);
		if (!strcmp(mode, "confined"))
			return sandbox_control(1, argv[3], argv[4]);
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
