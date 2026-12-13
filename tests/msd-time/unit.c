#define main time_launch_main
#include "../../package/msd-time/launch.c"
#undef main
#include <stdarg.h>

static const char *scenario;
static int clock_sets, reads, rearms;
static struct ifaddrs address;
static struct sockaddr_in v4;
static struct sockaddr_in6 v6;

int __real_open(const char *path, int flags, ...);
int __real_close(int fd);

int __wrap_open(const char *path, int flags, ...)
{
	if (!strcmp(path, "/run/msd-time/time-known"))
		return __real_open(getenv("TIME_KNOWN_TEST_PATH"), flags, 0600);
	if (strcmp(path, "/dev/rtc0") || !strcmp(scenario, "rtc-absent")) {
		errno = ENOENT;
		return -1;
	}
	return 42;
}

int __wrap_close(int fd)
{
	return fd == 42 ? 0 : __real_close(fd);
}

int __wrap_ioctl(int fd, unsigned long request, ...)
{
	(void)fd;
	(void)request;
	va_list args;
	va_start(args, request);
	struct rtc_time *rtc = va_arg(args, struct rtc_time *);
	va_end(args);
	if (!strcmp(scenario, "rtc-vlf")) {
		errno = EINVAL;
		return -1;
	}
	*rtc = (struct rtc_time){.tm_year = 126, .tm_mon = 11, .tm_mday = 8};
	if (!strcmp(scenario, "rtc-calendar"))
		rtc->tm_mon = 13;
	return 0;
}

int __wrap_clock_settime(clockid_t clock, const struct timespec *now)
{
	if (clock != CLOCK_REALTIME || now->tv_sec != 1796688000)
		abort();
	clock_sets++;
	if (!strcmp(scenario, "rtc-clock-error")) {
		errno = EPERM;
		return -1;
	}
	return 0;
}

ssize_t __wrap_read(int fd, void *buffer, size_t size)
{
	(void)fd;
	(void)size;
	reads++;
	if (strstr(scenario, "expiry") && reads == 1) {
		*(uint64_t *)buffer = 1;
		return sizeof(uint64_t);
	}
	if (!strcmp(scenario, "wait-error"))
		errno = EIO;
	else if (!strcmp(scenario, "wait-interrupt") && reads == 1)
		errno = EINTR;
	else
		errno = ECANCELED;
	return -1;
}

int __wrap_clock_gettime(clockid_t clock, struct timespec *now)
{
	(void)clock;
	*now = (struct timespec){.tv_sec = 1796688000};
	return 0;
}

int __wrap_timerfd_settime(int fd, int flags, const struct itimerspec *value,
			 struct itimerspec *old)
{
	(void)fd;
	(void)old;
	if (flags != (TFD_TIMER_ABSTIME | TFD_TIMER_CANCEL_ON_SET) ||
	    value->it_value.tv_sec != 1796688000 + 315360000 || value->it_interval.tv_sec)
		abort();
	rearms++;
	if (strstr(scenario, "arm-cancel") &&
	    (rearms == 1 || strstr(scenario, "persistent"))) {
		errno = ECANCELED;
		return -1;
	}
	if (!strcmp(scenario, "arm-error") || !strcmp(scenario, "arm-invalid")) {
		errno = !strcmp(scenario, "arm-error") ? EIO : EINVAL;
		return -1;
	}
	return 0;
}

int __wrap_getifaddrs(struct ifaddrs **result)
{
	if (!strcmp(scenario, "net-error"))
		return -1;
	*result = !strcmp(scenario, "net-empty") ? NULL : &address;
	address.ifa_flags = IFF_UP;
	address.ifa_addr = (struct sockaddr *)&v4;
	v4.sin_family = AF_INET;
	v4.sin_addr.s_addr = htonl(0x0a00020f);
	if (!strcmp(scenario, "net-loopback"))
		address.ifa_flags |= IFF_LOOPBACK;
	if (!strcmp(scenario, "net-v4ll"))
		v4.sin_addr.s_addr = htonl(0xa9fe0001);
	if (!strcmp(scenario, "net-down"))
		address.ifa_flags = 0;
	if (strstr(scenario, "v6")) {
		address.ifa_addr = (struct sockaddr *)&v6;
		v6.sin6_family = AF_INET6;
		v6.sin6_addr.s6_addr[0] = 0x20;
		v6.sin6_addr.s6_addr[1] = 0x01;
		v6.sin6_addr.s6_addr[15] = 1;
		if (!strcmp(scenario, "net-v6ll")) {
			v6.sin6_addr.s6_addr[0] = 0xfe;
			v6.sin6_addr.s6_addr[1] = 0x80;
		}
	}
	return 0;
}

void __wrap_freeifaddrs(struct ifaddrs *addresses)
{
	(void)addresses;
}

int main(int argc, char **argv)
{
	if (argc != 2)
		return 2;
	scenario = argv[1];
	if (!strncmp(scenario, "rtc-", 4)) {
		int valid = load_rtc();
		printf("rtc=%d clock_sets=%d\n", valid, clock_sets);
	} else if (!strncmp(scenario, "arm-", 4)) {
		int changed = arm_time_change(42);
		printf("changed=%d rearms=%d\n", changed, rearms);
	} else if (!strncmp(scenario, "wait-", 5)) {
		wait_for_time(42);
		printf("time_wait_done=1 reads=%d rearms=%d\n", reads, rearms);
	} else if (!strncmp(scenario, "net-", 4))
		printf("network=%d\n", network_available());
	else
		return 2;
	return 0;
}
