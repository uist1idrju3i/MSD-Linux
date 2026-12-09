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
#include <unistd.h>

#ifndef DNS_CA_BUNDLE
#define DNS_CA_BUNDLE "/etc/ssl/certs/ca-certificates.crt"
#endif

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

static void firewall_check(void)
{
	pid_t child = fork();
	int status;
	if (child < 0)
		fail("firewall fork");
	if (!child) {
		execl("/usr/libexec/msd/msd-firewall", "msd-firewall", "check", NULL);
		_exit(127);
	}
	if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status))
		fail("DNS firewall gate");
}

static void drop_privileges(int bind_service)
{
	struct __user_cap_header_struct header = {
		.version = _LINUX_CAPABILITY_VERSION_3, .pid = 0,
	};
	struct __user_cap_data_struct data[2] = {{0}};
	struct passwd *user = getpwnam("msd-dns");
	if (!user || user->pw_uid != 205 || user->pw_gid != 205)
		fail("DNS account");
	for (int cap = 0; cap <= CAP_LAST_CAP; cap++)
		if ((!bind_service || cap != CAP_NET_BIND_SERVICE) &&
		    prctl(PR_CAPBSET_DROP, cap, 0, 0, 0))
			fail("DNS capability bounding set");
	if (prctl(PR_SET_KEEPCAPS, 1, 0, 0, 0) || setgroups(0, NULL) ||
	    setgid(205) || setuid(205))
		fail("DNS credentials");
	if (bind_service)
		data[0].effective = data[0].permitted = data[0].inheritable = 1U << CAP_NET_BIND_SERVICE;
	if (syscall(SYS_capset, &header, data) ||
	    prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) ||
	    (bind_service && prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, CAP_NET_BIND_SERVICE, 0, 0)) ||
	    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
		fail("DNS capabilities");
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

static const struct profile profiles[] = {
	{"dns.quad9.net", {"9.9.9.9", "149.112.112.112", "2620:fe::fe", "2620:fe::9"}, 853},
};

static int reachable(SSL_CTX *ctx, const struct profile *profile, const char *ip)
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
		return 0;
	int result = 0, error = 0;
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
	if (ssl && SSL_set_fd(ssl, fd) && SSL_set_tlsext_host_name(ssl, profile->name) &&
	    SSL_set1_host(ssl, profile->name) && SSL_connect(ssl) == 1 &&
	    SSL_get_verify_result(ssl) == X509_V_OK &&
	    SSL_write(ssl, query, sizeof(query)) == (int)sizeof(query) && ssl_read_all(ssl, length, 2)) {
		size_t n = ((size_t)length[0] << 8) | length[1];
		result = n >= 12 && n <= sizeof(answer) && ssl_read_all(ssl, answer, n) &&
			answer[0] == 0x4d && answer[1] == 0x53 && (answer[2] & 0x80) && !(answer[3] & 15);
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

int main(int argc, char **argv)
{
	(void)argv;
	struct rlimit zero = {0, 0}, log_limit = {65536, 65536};
	if (argc != 1 || getuid() || geteuid())
		return EXIT_FAILURE;
	if (clearenv() || setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1) ||
	    setenv("OPENSSL_CONF", "/etc/unbound/openssl.cnf", 1))
		fail("DNS environment");
	if (!ram_directory("/run/msd-dns") || !protected_path("/etc/unbound", 1))
		fail("DNS directories");
	const char *files[] = {"/etc/unbound/unbound.conf", "/etc/unbound/root.key",
		"/etc/unbound/openssl.cnf", "/run/msd-dns/forward.conf", NULL};
	for (int i = 0; files[i]; i++)
		if (!protected_path(files[i], 0))
			fail("DNS configuration ownership");
	if (syscall(SYS_close_range, 3U, UINT_MAX, 0))
		fail("DNS inherited descriptors");
	umask(077);
	int lock = open("/run/msd-dns/lock", O_CREAT | O_RDWR | O_NOFOLLOW, 0600);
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
	firewall_check();
	status_message(console, 0);
	while (!ram_directory("/run/msd-time") || !protected_path("/run/msd-time/time-known", 0)) {
		if (stopping)
			return EXIT_SUCCESS;
		sleep(1);
	}
	SSL_CTX *ctx = tls_context();
	firewall_check();
	pid_t daemon = fork();
	if (daemon < 0)
		fail("DNS fork");
	if (!daemon) {
		drop_privileges(1);
		execl("/usr/sbin/unbound", "unbound", "-d", "-c", "/etc/unbound/unbound.conf", NULL);
		fail("DNS exec");
	}
	drop_privileges(0);
	int previous = 0, elapsed = 30, status;
	while (!stopping) {
		pid_t exited = waitpid(daemon, &status, WNOHANG);
		if (exited == daemon || (exited < 0 && errno != EINTR)) {
			status_message(console, 0);
			return EXIT_FAILURE;
		}
		if (elapsed++ >= 30) {
			int available = 0;
			for (size_t i = 0; i < 4 && !available && !stopping; i++)
				available = reachable(ctx, &profiles[0], profiles[0].addresses[i]);
			if (available != previous)
				status_message(console, available);
			previous = available;
			elapsed = 0;
		}
		sleep(1);
	}
	(void)kill(daemon, SIGTERM);
	while (waitpid(daemon, &status, 0) < 0 && errno == EINTR) {}
	status_message(console, 0);
	SSL_CTX_free(ctx);
	return EXIT_SUCCESS;
}
