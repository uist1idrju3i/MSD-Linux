#ifndef MSD_TIME_SANDBOX_H
#define MSD_TIME_SANDBOX_H

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#if !defined(SYS_landlock_create_ruleset) && defined(__aarch64__)
#define SYS_landlock_create_ruleset 444
#define SYS_landlock_add_rule 445
#define SYS_landlock_restrict_self 446
#endif

#define TIME_LL_EXEC (UINT64_C(1) << 0)
#define TIME_LL_WRITE (UINT64_C(1) << 1)
#define TIME_LL_READ (UINT64_C(1) << 2)
#define TIME_LL_TRUNCATE (UINT64_C(1) << 14)
#define TIME_LL_RUNTIME (TIME_LL_WRITE | TIME_LL_READ | (UINT64_C(1) << 3) | \
			 (UINT64_C(1) << 5) | (UINT64_C(1) << 8) | TIME_LL_TRUNCATE)

struct time_path_rule {
	const char *path;
	uint64_t access;
};

static int time_landlock(const struct time_path_rule *rules, unsigned count)
{
	long abi = syscall(SYS_landlock_create_ruleset, NULL, 0, 1);
	if (abi < 0)
		return -1;
	if (abi < 5) {
		errno = EOPNOTSUPP;
		return -1;
	}
	uint64_t handled = (UINT64_C(1) << 16) - 1;
	int set = syscall(SYS_landlock_create_ruleset, &handled, sizeof(handled), 0);
	if (set < 0)
		return -1;
	int result = -1;
	for (unsigned i = 0; i < count; i++) {
		int fd = open(rules[i].path, O_PATH | O_CLOEXEC);
		if (fd < 0)
			goto done;
		struct {
			uint64_t access;
			int32_t parent_fd;
		} __attribute__((packed)) rule = {rules[i].access, fd};
		int added = syscall(SYS_landlock_add_rule, set, 1, &rule, 0);
		int saved = errno;
		close(fd);
		errno = saved;
		if (added < 0)
			goto done;
	}
	if (!prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
		result = syscall(SYS_landlock_restrict_self, set, 0);
done:
	{
		int saved = errno;
		close(set);
		errno = saved;
	}
	return result;
}

#endif
