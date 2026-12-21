#ifndef MSD_NETWORK_GUARD_SANDBOX_H
#define MSD_NETWORK_GUARD_SANDBOX_H

#include <stdint.h>

#if !defined(SYS_landlock_create_ruleset) && defined(__aarch64__)
#define SYS_landlock_create_ruleset 444
#define SYS_landlock_add_rule 445
#define SYS_landlock_restrict_self 446
#endif

#define GUARD_LL_EXEC (UINT64_C(1) << 0)
#define GUARD_LL_READ (UINT64_C(1) << 2)
#define GUARD_LL_PID ((UINT64_C(1) << 1) | (UINT64_C(1) << 5) | \
                      (UINT64_C(1) << 8) | (UINT64_C(1) << 14))

static int guard_rule(int ruleset, const char *path, uint64_t access)
{
    int fd = open(path, O_PATH | O_CLOEXEC);
    if (fd < 0) return -1;
    struct {
        uint64_t access;
        int32_t parent_fd;
    } __attribute__((packed)) rule = {access, fd};
    int result = syscall(SYS_landlock_add_rule, ruleset, 1, &rule, 0);
    int saved = errno;
    close(fd);
    errno = saved;
    return result;
}

static int guard_restrict_paths(bool dhcp)
{
    long abi = syscall(SYS_landlock_create_ruleset, NULL, 0, 1);
    if (abi < 0) return -1;
    if (abi < 5) { errno = EOPNOTSUPP; return -1; }
    uint64_t handled = (UINT64_C(1) << 16) - 1;
    int ruleset = syscall(SYS_landlock_create_ruleset, &handled, sizeof(handled), 0);
    if (ruleset < 0) return -1;
    int result = -1;
    if (!guard_rule(ruleset, NETWORK_RUN, GUARD_LL_PID) &&
        (!dhcp || (!guard_rule(ruleset, NETWORK_IP, GUARD_LL_EXEC | GUARD_LL_READ) &&
                   !guard_rule(ruleset, "/lib/ld-linux-aarch64.so.1", GUARD_LL_EXEC | GUARD_LL_READ) &&
                   !guard_rule(ruleset, "/lib", GUARD_LL_READ) &&
                   !guard_rule(ruleset, "/usr/lib", GUARD_LL_READ))) &&
        !prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
        result = syscall(SYS_landlock_restrict_self, ruleset, 0);
    int saved = errno;
    close(ruleset);
    errno = saved;
    return result;
}

#endif
