#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <limits.h>
#include <linux/capability.h>
#include <linux/magic.h>
#include <openssl/err.h>
#include <openssl/ssl.h>
#include <poll.h>
#include <pwd.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "policy.h"
#include "probe-seccomp.h"
#include "route.h"
#include "sandbox.h"

#ifndef DNS_CA_BUNDLE
#define DNS_CA_BUNDLE "/etc/ssl/certs/ca-certificates.crt"
#endif

#define DNS_CAP(cap) (UINT32_C(1) << (cap))
#define DNS_MONITOR_CAPS (DNS_CAP(CAP_KILL) | DNS_CAP(CAP_SETGID) | DNS_CAP(CAP_SETUID) | \
			  DNS_CAP(CAP_SETPCAP) | DNS_CAP(CAP_NET_BIND_SERVICE) | DNS_CAP(CAP_NET_ADMIN))
#define DNS_FIREWALL "/usr/libexec/msd/msd-firewall"
#define DNS_UNBOUND "/usr/sbin/unbound"
#define DNS_UNBOUND_PATHS \
	{"/lib", DNS_LL_READ}, \
	{"/usr/lib", DNS_LL_READ}, \
	{DNS_UNBOUND, DNS_LL_EXEC | DNS_LL_READ}, \
	{"/lib/ld-linux-aarch64.so.1", DNS_LL_EXEC | DNS_LL_READ}, \
	{"/etc/unbound/unbound.conf", DNS_LL_READ}, \
	{"/etc/unbound/openssl.cnf", DNS_LL_READ}, \
	{DNS_CA_BUNDLE, DNS_LL_READ}

static volatile sig_atomic_t stopping;

static _Noreturn void fail(const char *message)
{
	perror(message);
	exit(EXIT_FAILURE);
}

static void stop(int sig)
{
	(void)sig;
	stopping = 1;
}

static int protected_path(const char *path, int directory)
{
	struct stat st;
	return !lstat(path, &st) && st.st_uid == 0 && !(st.st_mode & 022) &&
		(directory ? S_ISDIR(st.st_mode) : S_ISREG(st.st_mode));
}

static int ram_directory(const char *path)
{
	struct statfs fs;
	return protected_path(path, 1) && !statfs(path, &fs) && fs.f_type == TMPFS_MAGIC;
}

static _Noreturn void isolation_failure(void)
{
	fail("DNS isolation failed / DNSを隔離できません");
}

static void restrict_bounding(uint32_t keep)
{
	for (unsigned cap = 0; ; cap++) {
		int present = prctl(PR_CAPBSET_READ, cap, 0, 0, 0);
		if (present < 0) {
			if (errno == EINVAL && cap > CAP_NET_ADMIN)
				return;
			isolation_failure();
		}
		if (present && (cap >= 32 || !(keep & DNS_CAP(cap))) &&
		    prctl(PR_CAPBSET_DROP, cap, 0, 0, 0))
			isolation_failure();
	}
}

static void restrict_caps(uint32_t keep, int ambient)
{
	struct __user_cap_header_struct header = {
		.version = _LINUX_CAPABILITY_VERSION_3, .pid = 0,
	};
	struct __user_cap_data_struct data[2] = {
		{ .effective = keep, .permitted = keep, .inheritable = ambient ? keep : 0 },
	};
	if (syscall(SYS_capset, &header, data) ||
	    prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) ||
	    (ambient && prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, CAP_NET_BIND_SERVICE, 0, 0)) ||
	    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
		isolation_failure();
}

static void firewall_check(void)
{
	pid_t child = fork();
	int status;
	if (child < 0)
		fail("firewall fork");
	if (!child) {
		if (syscall(SYS_close_range, 3U, UINT_MAX, 0))
			isolation_failure();
		restrict_bounding(DNS_CAP(CAP_NET_ADMIN));
		restrict_caps(DNS_CAP(CAP_NET_ADMIN), 0);
		execl(DNS_FIREWALL, "msd-firewall", "check", NULL);
		_exit(127);
	}
	if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status))
		fail("DNS firewall gate");
}

static void drop_privileges(int bind_service)
{
	uint32_t keep = bind_service ? DNS_CAP(CAP_NET_BIND_SERVICE) : 0;
	restrict_bounding(keep);
	if ((bind_service && prctl(PR_SET_KEEPCAPS, 1, 0, 0, 0)) ||
	    setgroups(0, NULL) || setgid(205) || setuid(205))
		fail("DNS credentials");
	restrict_caps(keep, bind_service);
}

static SSL_CTX *tls_context(void)
{
	if (!OPENSSL_init_ssl(OPENSSL_INIT_LOAD_CONFIG, NULL))
		fail("DNS OpenSSL configuration");
	SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
	if (!ctx || ERR_peek_error() || SSL_CTX_get_min_proto_version(ctx) < TLS1_3_VERSION ||
	    SSL_CTX_get_security_level(ctx) < 2 ||
	    !SSL_CTX_load_verify_locations(ctx, DNS_CA_BUNDLE, NULL))
		fail("DNS TLS policy");
	SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER, NULL);
	return ctx;
}

static int ssl_read_all(SSL *ssl, unsigned char *buffer, size_t length)
{
	while (length) {
		int n = SSL_read(ssl, buffer, (int)length);
		if (n <= 0)
			return 0;
		buffer += n;
		length -= n;
	}
	return 1;
}

struct profile {
	const char *name;
	const char *addresses[4];
	unsigned short port;
};

#ifndef DNS_PROFILE_TABLE
#define DNS_PROFILE_TABLE { \
	{"dns.quad9.net", {"9.9.9.9", "149.112.112.112", "2620:fe::fe", "2620:fe::9"}, 853}, \
	{"dns.quad9.net", {"9.9.9.9", "149.112.112.112", "2620:fe::fe", "2620:fe::9"}, 8853}, \
	{"security.cloudflare-dns.com", {"1.1.1.2", "1.0.0.2", "2606:4700:4700::1112", "2606:4700:4700::1002"}, 853} \
}
#endif
static const struct profile profiles[] = DNS_PROFILE_TABLE;

static enum probe_result reachable(SSL_CTX *ctx, const struct profile *profile, const char *ip)
{
	struct sockaddr_storage storage = {0};
	struct sockaddr_in *v4 = (struct sockaddr_in *)&storage;
	struct sockaddr_in6 *v6 = (struct sockaddr_in6 *)&storage;
	int family = strchr(ip, ':') ? AF_INET6 : AF_INET;
	socklen_t size = family == AF_INET ? sizeof(*v4) : sizeof(*v6);
	storage.ss_family = family;
	if (family == AF_INET) {
		v4->sin_port = htons(profile->port);
		inet_pton(family, ip, &v4->sin_addr);
	} else {
		v6->sin6_port = htons(profile->port);
		inet_pton(family, ip, &v6->sin6_addr);
	}
	int fd = socket(family, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	if (fd < 0)
		return UNREACHABLE;
	enum probe_result result = UNREACHABLE;
	int error = 0;
	socklen_t error_size = sizeof(error);
	struct pollfd pollfd = {.fd = fd, .events = POLLOUT};
	if (connect(fd, (struct sockaddr *)&storage, size) && errno != EINPROGRESS)
		goto done;
	if (poll(&pollfd, 1, 2000) != 1 || getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &error_size) || error)
		goto done;
	struct timeval timeout = {.tv_sec = 2};
	if (fcntl(fd, F_SETFL, 0) || setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
	    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)))
		goto done;
	SSL *ssl = SSL_new(ctx);
	unsigned char query[] = {0, 17, 0x4d, 0x53, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 6, 0, 1};
	unsigned char length[2], answer[4096];
	if (!ssl || !SSL_set_fd(ssl, fd) || !SSL_set_tlsext_host_name(ssl, profile->name) ||
	    !SSL_set1_host(ssl, profile->name)) {
		SSL_free(ssl);
		goto done;
	}
	int connected = SSL_connect(ssl);
	if (SSL_get_verify_result(ssl) != X509_V_OK)
		result = CERTIFICATE;
	else if (connected == 1 && SSL_write(ssl, query, sizeof(query)) == (int)sizeof(query) &&
		 ssl_read_all(ssl, length, 2)) {
		size_t n = ((size_t)length[0] << 8) | length[1];
		if (n >= 17 && n <= sizeof(answer) && ssl_read_all(ssl, answer, n) &&
		    answer[0] == 0x4d && answer[1] == 0x53 && (answer[2] & 0x80) &&
		    !(answer[2] & 0x7a) && answer[4] == 0 && answer[5] == 1 &&
		    !memcmp(answer + 12, query + 14, 5)) {
			unsigned rcode = answer[3] & 15;
			result = rcode == 5 ? REFUSED : rcode == 0 && (answer[6] || answer[7]) ? HEALTHY : OTHER;
		}
	}
	SSL_free(ssl);
done:
	close(fd);
	ERR_clear_error();
	return result;
}

static void status_message(int console, int available)
{
	const char *message = available ? "DNS available / DNSを利用できます\n" :
		"DNS unavailable / DNSを利用できません\n";
	ssize_t written = write(console, message, strlen(message));
	(void)written;
}

static uint64_t monotonic_ms(void)
{
	struct timespec t;
	if (clock_gettime(CLOCK_MONOTONIC, &t))
		fail("DNS clock");
	return (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void wait_until(uint64_t deadline, unsigned active, int *route, uint64_t last, int *pending)
{
	while (!stopping && monotonic_ms() < dns_recheck_deadline(active, deadline, last, *pending)) {
		struct pollfd event = {.fd = *pending ? -1 : *route, .events = POLLIN};
		int result = poll(&event, 1, 100);
		if (result < 0 && errno == EINTR)
			continue;
		if (result < 0 || (event.revents & (POLLHUP | POLLNVAL))) {
			if (*route >= 0)
				close(*route);
			*route = -1;
			*pending = 0;
		} else if (event.revents & (POLLIN | POLLERR)) {
			int changed = dns_route_drain(route);
			if (changed < 0)
				*pending = 0;
			else if (changed && active == DNS_OFF)
				*pending = 1;
		}
	}
}

static enum probe_result probe_profile(SSL_CTX *ctx, unsigned profile)
{
	pid_t children[4];
	int pipes[4][2];
	for (unsigned i = 0; i < 4; i++) {
		if (pipe2(pipes[i], O_CLOEXEC | O_NONBLOCK))
			fail("DNS probe pipe");
		children[i] = fork();
		if (children[i] < 0)
			fail("DNS probe fork");
		if (!children[i]) {
			int output = pipes[i][1];
			if (dup2(output, 3) < 0 || syscall(SYS_close_range, 4U, UINT_MAX, 0))
				_exit(127);
			drop_privileges(0);
			if (dns_landlock(NULL, 0))
				isolation_failure();
			if (dns_probe_seccomp())
				isolation_failure();
			unsigned char result = reachable(ctx, &profiles[profile], profiles[profile].addresses[i]);
			_exit(write(3, &result, 1) == 1 ? 0 : 127);
		}
		close(pipes[i][1]);
	}
	uint64_t deadline = monotonic_ms() + 10000;
	enum probe_result result = UNREACHABLE;
	for (unsigned i = 0; i < 4; i++) {
		struct pollfd pfd = {.fd = pipes[i][0], .events = POLLIN};
		uint64_t now = monotonic_ms();
		int remaining = deadline > now ? (int)(deadline - now) : 0;
		unsigned char value;
		if (!stopping && poll(&pfd, 1, remaining) == 1 && read(pfd.fd, &value, 1) == 1 && value <= OTHER) {
			result = dns_combine(result, value);
		}
		close(pfd.fd);
		(void)kill(children[i], SIGKILL);
		while (waitpid(children[i], NULL, 0) < 0 && errno == EINTR) {}
	}
	return result;
}

static void atomic_text(const char *name, const char *text)
{
	char temporary[128], target[128];
	snprintf(temporary, sizeof(temporary), "/run/msd-dns/%s.new", name);
	snprintf(target, sizeof(target), "/run/msd-dns/%s", name);
	if (!ram_directory("/run/msd-dns"))
		fail("DNS runtime ownership");
	if (unlink(temporary) && errno != ENOENT)
		fail("DNS temporary cleanup");
	int fd = open(temporary, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
	size_t length = strlen(text);
	if (fd < 0 || write(fd, text, length) != (ssize_t)length || fchmod(fd, 0644) ||
	    close(fd) || rename(temporary, target))
		fail("DNS atomic state");
}

static void format_profile(char *text, size_t size, unsigned profile)
{
	const struct profile *p = &profiles[profile];
	int written = snprintf(text, size, "forward-zone:\n  name: \".\"\n  forward-first: no\n  forward-tls-upstream: yes\n");
	if (written < 0 || (size_t)written >= size)
		fail("DNS profile size");
	size_t length = (size_t)written;
	for (unsigned i = 0; i < 4; i++) {
		written = snprintf(text + length, size - length, "  forward-addr: %s@%u#%s\n",
			p->addresses[i], p->port, p->name);
		if (written < 0 || (size_t)written >= size - length)
			fail("DNS profile size");
		length += (size_t)written;
	}
}

static void publish_profile(unsigned profile)
{
	char text[1024];
	format_profile(text, sizeof(text), profile);
	atomic_text("forward.conf", text);
}

static void publish_status(int console, unsigned profile, int available)
{
	const char *names[] = {"quad9-853", "quad9-8853", "cloudflare-853", "unavailable"};
	char text[256];
	snprintf(text, sizeof(text), "profile=%s\navailable=%d\n", names[profile], available);
	atomic_text("status", text);
	status_message(console, available);
	printf("DNS_PROFILE=%s available=%d\n", names[profile], available);
	if (profile == 2) {
		const char *message = "DNS filtering provider: Cloudflare / DNSのfiltering提供者: Cloudflare\n";
		ssize_t written = write(console, message, strlen(message));
		(void)written;
		fputs(message, stdout);
	}
	fflush(stdout);
}

static void stop_daemon(pid_t *daemon)
{
	if (*daemon <= 0)
		return;
	(void)kill(*daemon, SIGTERM);
	uint64_t deadline = monotonic_ms() + 5000;
	int status;
	for (;;) {
		pid_t result = waitpid(*daemon, &status, WNOHANG);
		if (result == *daemon || (result < 0 && errno == ECHILD))
			break;
		if (result < 0 && errno != EINTR)
			fail("DNS daemon reap");
		if (monotonic_ms() >= deadline)
			(void)kill(*daemon, SIGKILL);
		usleep(10000);
	}
	*daemon = 0;
}

static void start_daemon(pid_t *daemon, unsigned profile)
{
	stop_daemon(daemon);
	publish_profile(profile);
	if (!protected_path("/run/msd-dns/forward.conf", 0))
		fail("DNS profile ownership");
	firewall_check();
	*daemon = fork();
	if (*daemon < 0)
		fail("DNS fork");
	if (!*daemon) {
		if (syscall(SYS_close_range, 3U, UINT_MAX, 0))
			_exit(127);
		drop_privileges(1);
		const struct dns_path_rule rules[] = {
			DNS_UNBOUND_PATHS,
			{"/run/msd-dns/forward.conf", DNS_LL_READ},
			{"/run/msd-dns/anchor", DNS_LL_RUNTIME},
		};
		if (dns_landlock(rules, sizeof(rules) / sizeof(*rules)))
			isolation_failure();
		execl("/usr/sbin/unbound", "unbound", "-d", "-c", "/etc/unbound/unbound.conf", NULL);
		fail("DNS exec");
	}
}

int main(int argc, char **argv)
{
	(void)argv;
	struct rlimit zero = {0, 0}, log_limit = {65536, 65536};
	if (argc != 1 || getuid() || geteuid())
		return EXIT_FAILURE;
	struct passwd *user = getpwnam("msd-dns");
	if (!user || user->pw_uid != 205 || user->pw_gid != 205)
		fail("DNS account");
	if (clearenv() || setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1) ||
	    setenv("OPENSSL_CONF", "/etc/unbound/openssl.cnf", 1))
		fail("DNS environment");
	if (!ram_directory("/run/msd-dns") || !protected_path("/etc/unbound", 1))
		fail("DNS directories");
	const char *files[] = {"/etc/unbound/unbound.conf", "/etc/unbound/root.key",
		"/etc/unbound/openssl.cnf", NULL};
	for (int i = 0; files[i]; i++)
		if (!protected_path(files[i], 0))
			fail("DNS configuration ownership");
	struct stat existing;
	if (!lstat("/run/msd-dns/forward.conf", &existing) &&
	    !protected_path("/run/msd-dns/forward.conf", 0))
		fail("DNS profile ownership");
	if (syscall(SYS_close_range, 3U, UINT_MAX, 0))
		fail("DNS inherited descriptors");
	umask(077);
	int lock = open("/run/msd-dns/lock", O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
		fail("DNS launch lock");
	int console = open("/dev/console", O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
	int null = open("/dev/null", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	int log = open("/run/msd-dns/launcher.log", O_CREAT | O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (console < 0 || null < 0 || log < 0 || dup2(null, 0) < 0 || dup2(log, 1) < 0 || dup2(log, 2) < 0 ||
	    signal(SIGXFSZ, SIG_IGN) == SIG_ERR || signal(SIGPIPE, SIG_IGN) == SIG_ERR ||
	    signal(SIGTERM, stop) == SIG_ERR || signal(SIGINT, stop) == SIG_ERR ||
	    setrlimit(RLIMIT_CORE, &zero) || setrlimit(RLIMIT_FSIZE, &log_limit) || chdir("/"))
		fail("DNS runtime limits");
	close(null);
	close(log);
	firewall_check();
	status_message(console, 0);
	while (!ram_directory("/run/msd-time") || !protected_path("/run/msd-time/time-known", 0)) {
		if (stopping)
			return EXIT_SUCCESS;
		sleep(1);
	}
	pid_t anchor = fork();
	if (anchor < 0)
		fail("DNS anchor fork");
	if (!anchor) {
		if (dup2(console, STDERR_FILENO) < 0 || syscall(SYS_close_range, 3U, UINT_MAX, 0)) _exit(127);
		execl("/usr/libexec/msd/msd-dns-anchor", "msd-dns-anchor", "init", NULL);
		_exit(127);
	}
	int anchor_status;
	if (waitpid(anchor, &anchor_status, 0) != anchor || !WIFEXITED(anchor_status) || WEXITSTATUS(anchor_status))
		fail("DNS anchor initialization");
	SSL_CTX *ctx = tls_context();
	const struct dns_path_rule rules[] = {
		DNS_UNBOUND_PATHS,
		{DNS_FIREWALL, DNS_LL_EXEC | DNS_LL_READ},
		{"/run/msd-dns", DNS_LL_RUNTIME},
	};
	restrict_bounding(DNS_MONITOR_CAPS);
	restrict_caps(DNS_MONITOR_CAPS, 0);
	if (dns_landlock(rules, sizeof(rules) / sizeof(*rules)))
		isolation_failure();
	pid_t daemon = 0;
	struct dns_policy policy = {0};
	start_daemon(&daemon, 0);
	uint64_t recovery_at = monotonic_ms() + 30000;
	int route = dns_route_open(), pending = 0;
	uint64_t last_recheck = 0;
	int previous = -1, status;
	while (!stopping) {
		uint64_t begin = monotonic_ms();
		if (!ram_directory("/run/msd-dns") || !protected_path("/run/msd-dns/forward.conf", 0)) {
			stop_daemon(&daemon);
			fail("DNS profile ownership");
		}
		if (daemon && waitpid(daemon, &status, WNOHANG) > 0) {
			daemon = 0;
			publish_status(console, DNS_OFF, 0);
			return EXIT_FAILURE;
		}
		unsigned next = policy.active;
		int changed = dns_route_drain(&route);
		if (policy.active != DNS_OFF || changed < 0)
			pending = 0;
		else if (changed)
			pending = 1;
		int available = 0;
		if (policy.active < DNS_OFF) {
			enum probe_result result = probe_profile(ctx, policy.active);
			available = result == HEALTHY;
			if (result == UNREACHABLE && !policy.unreachable_since)
				policy.unreachable_since = begin;
			next = dns_active_result(&policy, result, monotonic_ms());
		}
		if (next == policy.active && policy.active &&
		    monotonic_ms() >= dns_recheck_deadline(policy.active, recovery_at, last_recheck, pending)) {
			pending = 0;
			for (unsigned i = 0; i < policy.active; i++) {
				enum probe_result result = probe_profile(ctx, i);
				unsigned recovered = policy.active == DNS_OFF ?
					(result == HEALTHY ? i : DNS_OFF) : dns_recovery_result(&policy, i, result);
				if (recovered < next)
					next = recovered;
			}
			last_recheck = monotonic_ms();
			recovery_at = last_recheck + dns_recheck_interval(policy.active);
		}
		if (stopping)
			break;
		if (next != policy.active) {
			stop_daemon(&daemon);
			if (next < DNS_OFF)
				start_daemon(&daemon, next);
			dns_policy_switch(&policy, next);
			(void)dns_route_drain(&route);
			pending = 0;
			last_recheck = monotonic_ms();
			recovery_at = last_recheck + dns_recheck_interval(policy.active);
			previous = -1;
			available = 0;
		}
		if (available != previous) {
			publish_status(console, policy.active, available);
			previous = available;
		}
		wait_until(dns_probe_deadline(policy.active, begin, recovery_at),
			   policy.active, &route, last_recheck, &pending);
	}
	stop_daemon(&daemon);
	publish_status(console, DNS_OFF, 0);
	SSL_CTX_free(ctx);
	if (route >= 0)
		close(route);
	return EXIT_SUCCESS;
}
