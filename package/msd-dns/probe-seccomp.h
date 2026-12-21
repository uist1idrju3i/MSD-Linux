#ifndef MSD_DNS_PROBE_SECCOMP_H
#define MSD_DNS_PROBE_SECCOMP_H

#include <errno.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <sys/prctl.h>
#include <sys/syscall.h>

#if defined(__aarch64__)
#define PROBE_ALLOW(nr) \
	BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_##nr, 0, 1), \
	BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)

static int dns_probe_seccomp_arch(unsigned arch)
{
	struct sock_filter filter[] = {
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, arch, 1, 0),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
		/* Match the EACCES glibc saw for /etc/localtime under Landlock. */
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_openat, 0, 1),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EACCES),
		PROBE_ALLOW(brk),
		PROBE_ALLOW(close),
		PROBE_ALLOW(connect),
		PROBE_ALLOW(exit_group),
		PROBE_ALLOW(fcntl),
		PROBE_ALLOW(getpid),
		PROBE_ALLOW(getrandom),
		PROBE_ALLOW(getsockopt),
		PROBE_ALLOW(madvise),
		PROBE_ALLOW(mmap),
		PROBE_ALLOW(munmap),
		PROBE_ALLOW(ppoll),
		PROBE_ALLOW(read),
		PROBE_ALLOW(rt_sigreturn),
		PROBE_ALLOW(setsockopt),
		PROBE_ALLOW(socket),
		PROBE_ALLOW(write),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
	};
	struct sock_fprog program = {
		.len = sizeof(filter) / sizeof(filter[0]),
		.filter = filter,
	};
	return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program);
}
#undef PROBE_ALLOW
#endif

static int dns_probe_seccomp(void)
{
#if defined(__aarch64__)
	/* Privilege dropping and Landlock have already set no_new_privs. */
	return dns_probe_seccomp_arch(AUDIT_ARCH_AARCH64);
#else
	errno = EOPNOTSUPP;
	return -1;
#endif
}

#endif
