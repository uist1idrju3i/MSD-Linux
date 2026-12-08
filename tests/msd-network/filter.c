#define main network_launcher_main
#include "../../package/msd-network/launch.c"
#undef main

int main(int argc, char **argv)
{
	int fd = socket(AF_NETLINK, SOCK_RAW, NETLINK_NETFILTER);
	if (fd == -1)
		fail("unfiltered netfilter socket");
	close(fd);
	netfilter_filter();
	errno = 0;
	fd = socket(AF_NETLINK, SOCK_RAW, NETLINK_NETFILTER);
	if (fd != -1 || errno != EPERM)
		return 1;
	errno = 0;
	if (syscall(__NR_io_uring_setup, 1, NULL) != -1 || errno != EPERM)
		return 1;
	fd = socket(AF_NETLINK, SOCK_RAW, NETLINK_ROUTE);
	if (fd == -1)
		fail("route socket");
	close(fd);
	fd = socket(AF_NETLINK, SOCK_RAW, NETLINK_GENERIC);
	if (fd == -1)
		fail("generic socket");
	close(fd);
	puts("NETFILTER_DENIED_ROUTE_GENERIC_ALLOWED=1");
	if (argc > 1) {
		execv(argv[1], argv + 1);
		fail("filtered exec");
	}
	return 0;
}
