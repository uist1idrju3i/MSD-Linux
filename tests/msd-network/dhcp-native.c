#define main network_launcher_main
#include "../../package/msd-network/launch.c"
#undef main

int main(void)
{
	uint64_t mask = (UINT64_C(1) << CAP_NET_ADMIN) | (UINT64_C(1) << CAP_NET_RAW) |
		(UINT64_C(1) << CAP_NET_BIND_SERVICE) | (UINT64_C(1) << CAP_SETUID) |
		(UINT64_C(1) << CAP_SETGID) | (UINT64_C(1) << CAP_SYS_CHROOT);
	if (setgroups(0, NULL))
		fail("native groups");
	for (int cap = 0; cap <= CAP_LAST_CAP; cap++)
		if (!(mask & (UINT64_C(1) << cap)) &&
		    prctl(PR_CAPBSET_DROP, cap, 0, 0, 0))
			fail("native capability bounding set");
	capabilities(mask, 0);
	netfilter_filter();
	execl("/work/output/p1-network-work/native-dhcpcd/src/dhcpcd", "dhcpcd",
		"--nobackground", "--debug", "--config",
		"/work/board/cardputerzero/rootfs-overlay/etc/msd-network/dhcpcd.conf", NULL);
	fail("native dhcpcd exec");
}
