#define _GNU_SOURCE
#include <assert.h>
#include <poll.h>
#include <sys/socket.h>
#include <time.h>

static int test_poll(struct pollfd *fds, nfds_t count, int timeout);
static int test_clock_gettime(clockid_t clock, struct timespec *time);
static ssize_t test_recvmsg(int fd, struct msghdr *message, int flags);

#define poll test_poll
#define clock_gettime test_clock_gettime
#define recvmsg test_recvmsg
#define main launcher_main
#include "../../package/msd-dns/launch.c"
#undef main
#undef recvmsg
#undef clock_gettime
#undef poll

enum { QUIET, BURST, POLL_FAILURE, READ_FAILURE, BUFFER_OVERRUN, POLL_OVERRUN,
	POLL_EMPTY, HANGUP, INVALID };
static uint64_t now, event_at;
static unsigned mode, queued, delivered;

static int test_clock_gettime(clockid_t clock, struct timespec *time)
{
	assert(clock == CLOCK_MONOTONIC);
	time->tv_sec = now / 1000;
	time->tv_nsec = (now % 1000) * 1000000;
	return 0;
}

static int test_poll(struct pollfd *fds, nfds_t count, int timeout)
{
	assert(count == 1 && timeout == 100);
	now += timeout;
	fds[0].revents = 0;
	if (fds[0].fd >= 0 && queued) {
		fds[0].revents = POLLIN;
		return 1;
	}
	if (fds[0].fd < 0 || mode == QUIET || delivered || now < event_at)
		return 0;
	delivered = 1;
	queued = 128;
	fds[0].revents = POLLIN;
	if (mode == POLL_FAILURE || mode == POLL_OVERRUN || mode == POLL_EMPTY)
		fds[0].revents = POLLERR;
	if (mode == POLL_EMPTY)
		queued = 0;
	if (mode == HANGUP)
		fds[0].revents = POLLERR | POLLHUP;
	if (mode == INVALID)
		fds[0].revents = POLLERR | POLLNVAL;
	return 1;
}

static ssize_t test_recvmsg(int fd, struct msghdr *message, int flags)
{
	assert(fd >= 0 && flags == MSG_DONTWAIT);
	if (mode == READ_FAILURE || mode == POLL_FAILURE) {
		errno = EIO;
		return -1;
	}
	if ((mode == BUFFER_OVERRUN || mode == POLL_OVERRUN) && queued == 128) {
		queued--;
		errno = ENOBUFS;
		return -1;
	}
	if (!queued) {
		errno = EAGAIN;
		return -1;
	}
	queued--;
	struct sockaddr_nl sender = {.nl_family = AF_NETLINK};
	memcpy(message->msg_name, &sender, sizeof(sender));
	message->msg_namelen = sizeof(sender);
	struct nlmsghdr notification = {.nlmsg_len = sizeof(notification), .nlmsg_type = RTM_NEWLINK};
	memcpy(message->msg_iov[0].iov_base, &notification, sizeof(notification));
	return sizeof(notification);
}

static int begin(unsigned scenario, uint64_t start)
{
	mode = scenario;
	now = start;
	event_at = start + 100;
	queued = delivered = 0;
	int fd = open("/dev/null", O_RDONLY | O_CLOEXEC);
	assert(fd >= 0);
	return fd;
}

int main(void)
{
	int pending = 0, fd = begin(QUIET, 0);
	wait_until(10000, DNS_OFF, &fd, 0, &pending);
	assert(now == 10000 && !pending);
	close(fd);

	fd = begin(BURST, 0);
	wait_until(10000, DNS_OFF, &fd, 0, &pending);
	assert(now == 2000 && pending == 1 && queued == 64);
	assert(dns_route_drain(&fd) == 1 && dns_route_drain(&fd) == 0);
	close(fd);

	pending = 0;
	fd = begin(BURST, 2000);
	wait_until(12000, DNS_OFF, &fd, 2000, &pending);
	assert(now == 4000 && pending == 1);
	close(fd);

	pending = 0;
	fd = begin(BURST, 0);
	wait_until(5000, 2, &fd, 0, &pending);
	assert(now == 5000 && !pending && !queued);
	close(fd);

	for (unsigned scenario = POLL_FAILURE; scenario <= READ_FAILURE; scenario++) {
		pending = 0;
		fd = begin(scenario, 0);
		wait_until(10000, DNS_OFF, &fd, 0, &pending);
		assert(now == 10000 && !pending && fd == -1);
	}
	for (unsigned scenario = BUFFER_OVERRUN; scenario <= POLL_OVERRUN; scenario++) {
		pending = 0;
		fd = begin(scenario, 0);
		int original = fd;
		wait_until(10000, DNS_OFF, &fd, 0, &pending);
		assert(now == 2000 && pending == 1 && fd == original);
		assert(fcntl(fd, F_GETFD) >= 0);
		assert(dns_route_drain(&fd) == 1 && dns_route_drain(&fd) == 1 && dns_route_drain(&fd) == 0);
		pending = 0;
		delivered = 0;
		event_at = now + 100;
		wait_until(12000, DNS_OFF, &fd, 2000, &pending);
		assert(now == 4000 && pending == 1 && fd == original);
		close(fd);

		pending = 0;
		fd = begin(scenario, 0);
		wait_until(5000, 2, &fd, 0, &pending);
		assert(now == 5000 && !pending && fd >= 0 && !queued);
		close(fd);
	}
	pending = 0;
	fd = begin(POLL_EMPTY, 0);
	wait_until(10000, DNS_OFF, &fd, 0, &pending);
	assert(now == 10000 && !pending && fd >= 0);
	close(fd);
	for (unsigned scenario = HANGUP; scenario <= INVALID; scenario++) {
		pending = 0;
		fd = begin(scenario, 0);
		wait_until(10000, DNS_OFF, &fd, 0, &pending);
		assert(now == 10000 && !pending && fd == -1 && queued == 128);
	}
	puts("DNS_OFF_RECHECK periodic=10s coalesced=128 minimum=2s active=unchanged poll/read=fallback");
	puts("DNS_ROUTE_ENOBUFS changed=1 fd=retained minimum=2s subsequent=received active=unchanged");
	puts("DNS_ROUTE_POLLERR enobufs=retained empty=retained read-error=fallback hup/nval=closed");
	return 0;
}
