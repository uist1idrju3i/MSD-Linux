/* SPDX-License-Identifier: GPL-2.0-only */
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>

static unsigned fail_sync, sync_calls;
static int wrong_owner;

void msd_auth_test_wrong_owner(int enabled)
{
	wrong_owner = enabled;
}

int __real_fstat(int fd, struct stat *st);

int __wrap_fstat(int fd, struct stat *st)
{
	int result = __real_fstat(fd, st);
	if (!result && wrong_owner && S_ISREG(st->st_mode))
		st->st_uid = 1000;
	return result;
}

void msd_auth_test_fail_sync(unsigned call)
{
	fail_sync = call;
	sync_calls = 0;
}

int __real_fsync(int fd);

int __wrap_fsync(int fd)
{
	if (++sync_calls == fail_sync) {
		errno = EIO;
		return -1;
	}
	return __real_fsync(fd);
}
