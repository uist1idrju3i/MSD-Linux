#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <limits.h>
#include <linux/audit.h>
#include <linux/capability.h>
#include <linux/filter.h>
#include <linux/netlink.h>
#include <linux/seccomp.h>
#include <pwd.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include "guard.h"
#include "guard-sandbox.h"

#if defined(__aarch64__)
#define NATIVE_ARCH AUDIT_ARCH_AARCH64
#elif defined(__x86_64__)
#define NATIVE_ARCH AUDIT_ARCH_X86_64
#else
#error Unsupported seccomp architecture
#endif

static _Noreturn void fail(const char *message)
{
	perror(message);
	exit(EXIT_FAILURE);
}

static void netfilter_filter(void)
{
	struct sock_filter filter[] = {
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, NATIVE_ARCH, 1, 0),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
#ifdef __x86_64__
		BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 0x40000000, 0, 1),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
#endif
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_io_uring_setup, 0, 1),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_socket, 1, 0),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_socketpair, 0, 4),
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[0])),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AF_NETLINK, 0, 2),
		BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[2])),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, NETLINK_NETFILTER, 1, 0),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
		BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
	};
	struct sock_fprog program = {
		.len = sizeof(filter) / sizeof(filter[0]), .filter = filter,
	};
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) ||
	    prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program))
		fail("network seccomp");
}

static void firewall_check(void)
{
	pid_t child = fork();
	int status;
	if (child == -1)
		fail("firewall fork");
	if (child == 0) {
		execl("/usr/libexec/msd/msd-firewall", "msd-firewall", "check", NULL);
		_exit(127);
	}
	if (waitpid(child, &status, 0) != child || !WIFEXITED(status) ||
	    WEXITSTATUS(status) != 0) {
		fputs("Firewall unavailable. Network daemon refused.\n", stderr);
		exit(EXIT_FAILURE);
	}
}

static void capabilities(uint64_t mask, int ambient)
{
	struct __user_cap_header_struct header = {
		.version = _LINUX_CAPABILITY_VERSION_3, .pid = 0,
	};
	struct __user_cap_data_struct data[2] = {{0}};
	for (int i = 0; i < 2; i++) {
		data[i].effective = data[i].permitted = mask >> (32 * i);
		data[i].inheritable = ambient ? data[i].permitted : 0;
	}
	if (syscall(SYS_capset, &header, data))
		fail("capset");
	if (prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0))
		fail("clear ambient");
	if (ambient)
		for (int cap = 0; cap <= CAP_LAST_CAP; cap++)
			if ((mask & (UINT64_C(1) << cap)) &&
			    prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, cap, 0, 0))
				fail("raise ambient");
}

static void runtime_limits(void)
{
	struct rlimit zero = {0, 0};
	struct rlimit log_limit = {65536, 65536};
	if (signal(SIGXFSZ, SIG_IGN) == SIG_ERR || setrlimit(RLIMIT_CORE, &zero) ||
	    setrlimit(RLIMIT_FSIZE, &log_limit) || chdir("/"))
		fail("runtime limits");
}

static int guard_confine(bool dhcp)
{
	uint64_t mask = UINT64_C(1) << CAP_KILL;
	if (dhcp)
		mask |= UINT64_C(1) << CAP_NET_ADMIN;
	if (setgroups(0, NULL) || prctl(PR_SET_DUMPABLE, 0))
		fail("network guard credentials");
	for (int cap = 0; cap <= CAP_LAST_CAP; cap++)
		if (!(mask & (UINT64_C(1) << cap)) && prctl(PR_CAPBSET_DROP, cap, 0, 0, 0))
			fail("network guard capability bounding set");
	capabilities(mask, 0);
	if (guard_restrict_paths(dhcp)) {
		perror("Network guard isolation failed / networkの監視を隔離できません");
		return -1;
	}
	return 0;
}

static int daemon_main(int argc, char **argv)
{
	int wifi = argc == 2 && strcmp(argv[1], "wifi") == 0;
	int dhcp = argc == 2 && strcmp(argv[1], "dhcp") == 0;
	uint64_t mask = (UINT64_C(1) << CAP_NET_ADMIN) | (UINT64_C(1) << CAP_NET_RAW);
	struct rlimit descriptors;
	struct passwd *user;
	char *wifi_args[] = {"/usr/sbin/wpa_supplicant", "-Dnl80211",
		"-g/run/msd-network/wifi/global", "-M", "-iwlan*",
		"-c/run/msd-network/wifi.conf", NULL};
	char *dhcp_args[] = {"/sbin/dhcpcd", "--nobackground",
		"--config", "/etc/msd-network/dhcpcd.conf", NULL};
	if ((!wifi && !dhcp) || getuid() != 0 || geteuid() != 0) {
		fputs("Usage (root only): msd-network-launch wifi|dhcp\n", stderr);
		return EXIT_FAILURE;
	}
	if (clearenv() || setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1))
		fail("environment");
	firewall_check();
	int null = open("/dev/null", O_RDWR | O_NOFOLLOW);
	if (null < 0)
		fail("standard descriptors");
	if (dup2(null, STDIN_FILENO) < 0)
		fail("standard input");
	int log = open(wifi ? "/run/msd-network/wifi.log" :
		"/run/msd-network/dhcpcd.log", O_WRONLY | O_CREAT | O_APPEND | O_NOFOLLOW, 0600);
	if (log < 0 || dup2(log, STDOUT_FILENO) < 0 || dup2(log, STDERR_FILENO) < 0)
		fail("runtime log");
	if (syscall(SYS_close_range, 3, UINT_MAX, 0)) {
		if (errno != ENOSYS || getrlimit(RLIMIT_NOFILE, &descriptors))
			fail("descriptor limit");
		for (rlim_t fd = 3; fd < descriptors.rlim_cur; fd++)
			close(fd);
	}
	int lock = open(wifi ? "/run/msd-network/wifi.lock" :
		"/run/msd-network/dhcp.lock", O_RDONLY | O_CREAT | O_NOFOLLOW, 0600);
	if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
		fail("network lock");
	runtime_limits();
	if (dhcp)
		mask |= (UINT64_C(1) << CAP_NET_BIND_SERVICE) |
			(UINT64_C(1) << CAP_SETUID) | (UINT64_C(1) << CAP_SETGID) |
			(UINT64_C(1) << CAP_SYS_CHROOT);
	for (int cap = 0; cap <= CAP_LAST_CAP; cap++)
		if (!(mask & (UINT64_C(1) << cap)) &&
		    prctl(PR_CAPBSET_DROP, cap, 0, 0, 0))
			fail("capability bounding set");
	if (wifi) {
		user = getpwnam("msd-wifi");
		if (!user || user->pw_uid != 202 || user->pw_gid != 202) {
			fputs("Invalid Wi-Fi account.\n", stderr);
			return EXIT_FAILURE;
		}
		if (prctl(PR_SET_KEEPCAPS, 1, 0, 0, 0) || setgroups(0, NULL) ||
		    setgid(user->pw_gid) || setuid(user->pw_uid))
			fail("Wi-Fi credentials");
	} else if (setgroups(0, NULL)) {
		fail("DHCP groups");
	}
	capabilities(mask, wifi);
	if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != guard_parent)
		fail("network guardian");
	netfilter_filter();
	execv(wifi ? wifi_args[0] : dhcp_args[0], wifi ? wifi_args : dhcp_args);
	fail("network exec");
}

int main(int argc, char **argv)
{
	if (argc != 2 || (strcmp(argv[1], "wifi") && strcmp(argv[1], "dhcp"))) return 1;
	return guard_daemon(argc, argv, daemon_main, guard_confine);
}
