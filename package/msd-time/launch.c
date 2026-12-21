#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <ifaddrs.h>
#include <limits.h>
#include <linux/capability.h>
#include <linux/rtc.h>
#include <net/if.h>
#include <netinet/in.h>
#include <pwd.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/stat.h>
#include <sys/timerfd.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "msd_time_state.h"
#include "sandbox.h"

#define CAP_BIT(cap) (UINT64_C(1) << (cap))
#define TIME_FIREWALL "/usr/libexec/msd/msd-firewall"
#define TIME_NTPD "/usr/sbin/ntpd"
#define TIME_PID "/run/msd-time/ntpd.pid"
#define TIME_NTPD_PATHS \
	{TIME_NTPD, TIME_LL_EXEC | TIME_LL_READ}, \
	{"/lib/ld-linux-aarch64.so.1", TIME_LL_EXEC | TIME_LL_READ}, \
	{"/lib", TIME_LL_READ}, \
	{"/usr/lib", TIME_LL_READ}, \
	{"/etc/msd-time.conf", TIME_LL_READ}, \
	{"/etc/passwd", TIME_LL_READ}, \
	{"/etc/group", TIME_LL_READ}, \
	{"/etc/nsswitch.conf", TIME_LL_READ}, \
	{"/etc/hosts", TIME_LL_READ}, \
	{"/etc/localtime", TIME_LL_READ}, \
	{"/etc/services", TIME_LL_READ}, \
	{"/etc/ssl/openssl.cnf", TIME_LL_READ}, \
	{"/etc/ssl/certs/ca-certificates.crt", TIME_LL_READ}, \
	{"/run", TIME_LL_READ}

static _Noreturn void fail(const char *message)
{
	perror(message);
	exit(EXIT_FAILURE);
}

static void capabilities(uint64_t mask);

static void firewall_check(void)
{
	pid_t child = fork();
	int status;
	if (child == -1)
		fail("firewall fork");
	if (child == 0) {
		if (syscall(SYS_close_range, 3U, UINT_MAX, 0))
			fail("firewall inherited descriptors");
		capabilities(CAP_BIT(CAP_NET_ADMIN));
		if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
			fail("firewall no new privileges");
		execl(TIME_FIREWALL, "msd-firewall", "check", NULL);
		_exit(127);
	}
	if (waitpid(child, &status, 0) != child || !WIFEXITED(status) ||
	    WEXITSTATUS(status) != 0) {
		fputs("Firewall unavailable. NTS daemon refused.\n", stderr);
		exit(EXIT_FAILURE);
	}
}

static void capabilities(uint64_t mask)
{
	struct __user_cap_header_struct header = {
		.version = _LINUX_CAPABILITY_VERSION_3, .pid = 0,
	};
	struct __user_cap_data_struct data[2] = {{0}};
	for (int cap = 0; cap <= CAP_LAST_CAP; cap++)
		if (!(mask & CAP_BIT(cap)) && prctl(PR_CAPBSET_DROP, cap, 0, 0, 0))
			fail("capability bounding set");
	for (int i = 0; i < 2; i++)
		data[i].effective = data[i].permitted = mask >> (32 * i);
	if (syscall(SYS_capset, &header, data) ||
	    prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0))
		fail("capabilities");
}

static void restrict_paths(const struct time_path_rule *rules, unsigned count)
{
	if (time_landlock(rules, count))
		fail("NTS isolation failed / 時刻サービスを隔離できません");
}

static int load_rtc(void)
{
	struct rtc_time rtc;
	struct tm calendar = {0};
	int fd = open("/dev/rtc0", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
	if (fd < 0)
		return 0;
	int result = ioctl(fd, RTC_RD_TIME, &rtc);
	close(fd);
	if (result < 0)
		return 0;
	calendar.tm_sec = rtc.tm_sec;
	calendar.tm_min = rtc.tm_min;
	calendar.tm_hour = rtc.tm_hour;
	calendar.tm_mday = rtc.tm_mday;
	calendar.tm_mon = rtc.tm_mon;
	calendar.tm_year = rtc.tm_year;
	struct timespec now = {.tv_sec = timegm(&calendar), .tv_nsec = 0};
	if (now.tv_sec < 0 || calendar.tm_sec != rtc.tm_sec ||
	    calendar.tm_min != rtc.tm_min || calendar.tm_hour != rtc.tm_hour ||
	    calendar.tm_mday != rtc.tm_mday || calendar.tm_mon != rtc.tm_mon ||
	    calendar.tm_year != rtc.tm_year)
		return 0;
	if (clock_settime(CLOCK_REALTIME, &now))
		fail("RTC system time");
	return 1;
}

static void remember_time(void)
{
	int fd = open("/run/msd-time/time-known", O_CREAT | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
	if (fd < 0 || close(fd))
		fail("remember approximate time");
}

static int arm_time_change(int fd)
{
	int changed = 0;
	for (int attempt = 0; attempt < 3; attempt++) {
		struct itimerspec timer = {0};
		if (clock_gettime(CLOCK_REALTIME, &timer.it_value))
			fail("read time");
		timer.it_value.tv_sec += 315360000;
		if (!timerfd_settime(fd, TFD_TIMER_ABSTIME | TFD_TIMER_CANCEL_ON_SET, &timer, NULL))
			return changed;
		if (errno != ECANCELED)
			fail("time change notification");
		changed = 1;
		remember_time();
	}
	return changed;
}

static void wait_for_time(int fd)
{
	uint64_t ticks;
	for (;;) {
		ssize_t count = read(fd, &ticks, sizeof(ticks));
		if (count < 0 && errno == ECANCELED) {
			remember_time();
			arm_time_change(fd);
			return;
		}
		if (count < 0 && errno == EINTR)
			continue;
		if (count != (ssize_t)sizeof(ticks))
			fail("wait for approximate time");
		if (arm_time_change(fd))
			return;
	}
}

static int network_available(void)
{
	struct ifaddrs *addresses;
	int ready = 0;
	if (getifaddrs(&addresses))
		return 0;
	for (struct ifaddrs *a = addresses; a; a = a->ifa_next) {
		if (!a->ifa_addr || !(a->ifa_flags & IFF_UP) || (a->ifa_flags & IFF_LOOPBACK))
			continue;
		if (a->ifa_addr->sa_family == AF_INET) {
			uint32_t ip = ntohl(((struct sockaddr_in *)a->ifa_addr)->sin_addr.s_addr);
			if (ip && (ip >> 24) != 127 && (ip >> 16) != 0xa9fe)
				ready = 1;
		} else if (a->ifa_addr->sa_family == AF_INET6) {
			struct in6_addr *ip = &((struct sockaddr_in6 *)a->ifa_addr)->sin6_addr;
			if (!IN6_IS_ADDR_UNSPECIFIED(ip) && !IN6_IS_ADDR_LOOPBACK(ip) &&
			    !IN6_IS_ADDR_LINKLOCAL(ip) && !IN6_IS_ADDR_MULTICAST(ip))
				ready = 1;
		}
	}
	freeifaddrs(addresses);
	return ready;
}

int main(int argc, char **argv)
{
	(void)argv;
	struct rlimit zero = {0, 0}, log_limit = {65536, 65536};
	uint64_t daemon_caps = CAP_BIT(CAP_SYS_TIME) | CAP_BIT(CAP_NET_BIND_SERVICE) |
		CAP_BIT(CAP_SETUID) | CAP_BIT(CAP_SETGID) | CAP_BIT(CAP_SETPCAP);
	if (argc != 1 || getuid() != 0 || geteuid() != 0) {
		fputs("Usage (root only): msd-time-launch\n", stderr);
		return EXIT_FAILURE;
	}
	if (clearenv() || setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1))
		fail("environment");
	umask(077);
	firewall_check();
	struct passwd *user = getpwnam("ntp");
	if (!user || user->pw_uid != 204 || user->pw_gid != 204) {
		fputs("Unexpected NTS account.\n", stderr);
		return EXIT_FAILURE;
	}
	if (signal(SIGXFSZ, SIG_IGN) == SIG_ERR || setrlimit(RLIMIT_CORE, &zero) ||
	    setrlimit(RLIMIT_FSIZE, &log_limit) || chdir("/") || setgroups(0, NULL))
		fail("runtime limits");
	if (syscall(SYS_close_range, 3U, UINT_MAX, 0))
		fail("inherited descriptors");
	int lock = open("/run/msd-time/lock", O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600);
	if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
		fail("NTS launch lock");
	capabilities(daemon_caps | CAP_BIT(CAP_NET_ADMIN));
	int timer = timerfd_create(CLOCK_REALTIME, TFD_CLOEXEC);
	if (timer < 0)
		fail("time change timer");
	int changed = arm_time_change(timer);
	int known_time = changed || access("/run/msd-time/time-known", F_OK) == 0 || load_rtc();
	const struct time_path_rule monitor_paths[] = {
		TIME_NTPD_PATHS,
		{TIME_FIREWALL, TIME_LL_EXEC | TIME_LL_READ},
		{"/dev/null", TIME_LL_READ | TIME_LL_WRITE},
		{"/run/msd-time", TIME_LL_RUNTIME},
	};
	restrict_paths(monitor_paths, sizeof(monitor_paths) / sizeof(*monitor_paths));
	if (!known_time)
		puts("Time is unknown: RTC is invalid or unavailable. Set approximate time with sudo date -s. NTS will wait and retry.");
	fflush(NULL);
	pid_t child = fork();
	if (child < 0)
		fail("NTS launch fork");
	if (child > 0)
		return EXIT_SUCCESS;
	if (setsid() < 0)
		fail("NTS session");
	int null = open("/dev/null", O_RDWR | O_NOFOLLOW);
	int log = open("/run/msd-time/launcher.log", O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0600);
	if (null < 0 || log < 0 || dup2(null, STDIN_FILENO) < 0 ||
	    dup2(log, STDOUT_FILENO) < 0 || dup2(log, STDERR_FILENO) < 0)
		fail("NTS log");
	close(null);
	close(log);
	if (!known_time)
		wait_for_time(timer);
	close(timer);
	remember_time();
	while (!network_available())
		sleep(5);
	firewall_check();
	if (unlink("/run/msd-time/sync-state") && errno != ENOENT)
		fail("remove old NTS state");
	int state = open("/run/msd-time/sync-state", O_CREAT | O_EXCL | O_RDWR | O_NOFOLLOW, 0644);
	if (state < 0 || fchmod(state, 0644) || dup2(state, MSD_TIME_STATE_FD) < 0)
		fail("NTS state descriptor");
	if (state != MSD_TIME_STATE_FD)
		close(state);
	int pid = open(TIME_PID, O_CREAT | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (pid < 0 || close(pid))
		fail("NTS PID file");
	const struct time_path_rule ntpd_paths[] = {
		TIME_NTPD_PATHS,
		{TIME_PID, TIME_LL_WRITE | TIME_LL_TRUNCATE},
		{"/run/msd-time/ntp", TIME_LL_RUNTIME},
	};
	restrict_paths(ntpd_paths, sizeof(ntpd_paths) / sizeof(*ntpd_paths));
	capabilities(daemon_caps);
	execl(TIME_NTPD, "ntpd", "-n", "-g", "-u", "ntp:ntp",
	      "-c", "/etc/msd-time.conf", "-p", TIME_PID, NULL);
	fail("ntpd exec");
}
