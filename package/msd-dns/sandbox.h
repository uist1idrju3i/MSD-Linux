#ifndef MSD_DNS_SANDBOX_H
#define MSD_DNS_SANDBOX_H

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

/* The product SDK may lack the AArch64 Linux syscall names. */
#if !defined(SYS_landlock_create_ruleset) && defined(__aarch64__)
#define SYS_landlock_create_ruleset 444
#define SYS_landlock_add_rule 445
#define SYS_landlock_restrict_self 446
#endif

#define DNS_LL_EXEC (UINT64_C(1) << 0)
#define DNS_LL_READ (UINT64_C(1) << 2)
#define DNS_LL_RUNTIME ((UINT64_C(1) << 1) | DNS_LL_READ | (UINT64_C(1) << 3) | \
			(UINT64_C(1) << 5) | (UINT64_C(1) << 8) | (UINT64_C(1) << 14))

struct dns_path_rule {
	const char *path;
	uint64_t access;
};

static int dns_landlock(const struct dns_path_rule *rules, unsigned count)
{
	long abi = syscall(SYS_landlock_create_ruleset, NULL, 0, 1);
	if (abi < 0)
		return -1;
	if (abi < 5) {
		errno = EOPNOTSUPP;
		return -1;
	}
	/* ABI 5 handles filesystem access through IOCTL_DEV (bit 15). */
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
