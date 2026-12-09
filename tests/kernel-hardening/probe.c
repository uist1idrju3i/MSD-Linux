#define _GNU_SOURCE
#include <errno.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "--payload"))
		return 0;
	if (argc == 3 && !strcmp(argv[1], "--deny-exec")) {
		char *args[] = {argv[2], "--unexpected-exec", NULL};
		execv(argv[2], args);
		if (errno != EACCES)
			return 1;
		printf("KERNEL_NOEXEC=%s:EACCES\n", argv[2]);
		return 0;
	}
	if (argc != 1)
		return 2;
	errno = 0;
	if (syscall(SYS_bpf, -1, NULL, 0) != -1 || errno != ENOSYS)
		return 1;
	puts("KERNEL_BPF=ENOSYS");
	struct sock_filter filter[] = {
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_getppid, 0, 1),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
	};
	struct sock_fprog program = {sizeof(filter) / sizeof(filter[0]), filter};
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) ||
	    prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program))
		return 1;
	errno = 0;
	if (syscall(SYS_getppid) != -1 || errno != EPERM)
		return 1;
	puts("KERNEL_CLASSIC_SECCOMP=1");
	return 0;
}
