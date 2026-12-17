/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include "../../package/msd-data-unlock/terminal.c"
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static int scenario, calls, polls, pauses, milliseconds;
static char output[32];
static size_t used;
int __wrap_clock_gettime(clockid_t id, struct timespec *value)
{
	assert(id == CLOCK_MONOTONIC);
	*value = (struct timespec){milliseconds / 1000, (milliseconds % 1000) * 1000000L};
	return 0;
}
int __wrap_poll(struct pollfd *fds, nfds_t count, int timeout)
{
	assert(timeout > 0 && timeout <= 1000);
	if (!count) {
		assert(!fds && timeout == 10);
		pauses++;
		milliseconds += timeout;
		if (scenario == 3) msd_interrupted = 1;
		return 0;
	}
	polls++;
	if (scenario == 4 && polls == 1) {
		milliseconds++;
		errno = EINTR;
		return -1;
	}
	if (scenario == 7) { fds->revents = POLLERR; return 1; }
	if (scenario == 8) { milliseconds += timeout; return 0; }
	if (scenario == 9) msd_interrupted = 1;
	fds->revents = POLLOUT;
	return 1;
}
ssize_t __wrap_write(int fd, const void *buffer, size_t size)
{
	assert(fd == 42);
	calls++;
	if (scenario == 1 && calls == 1) { errno = EAGAIN; return -1; }
	if (scenario == 2 || scenario == 3) { errno = EWOULDBLOCK; return -1; }
	if (scenario == 4 && calls == 1) { errno = EINTR; return -1; }
	if (scenario == 5) { errno = EIO; return -1; }
	if (scenario == 6) return 0;
	if (size > 2) size = 2;
	memcpy(output + used, buffer, size);
	used += size;
	return (ssize_t)size;
}
int main(void)
{
	for (scenario = 0; scenario <= 9; scenario++) {
		calls = polls = pauses = milliseconds = 0;
		used = 0;
		msd_interrupted = 0;
		int result = put(42, scenario ? "abcdef" : "", scenario ? 6 : 0);
		if (scenario == 0) assert(!result && !calls && !polls);
		if (scenario == 1 || scenario == 4) {
			assert(!result && used == 6 && !memcmp(output, "abcdef", 6));
			assert(pauses == (scenario == 1));
		}
		if (scenario == 2) assert(result == -ETIMEDOUT && milliseconds == 1000 && calls == 100);
		if (scenario == 3) assert(result == -EINTR && calls == 1);
		if (scenario == 5 || scenario == 6 || scenario == 7) assert(result == -EIO);
		if (scenario == 8) assert(result == -ETIMEDOUT && !calls);
		if (scenario == 9) assert(result == -EINTR && !calls);
	}
	puts("ok - terminal write: transient retry, partial output, deadline, interruption, EINTR, EIO, empty");
	return 0;
}
