#ifndef MSD_DNS_ROUTE_H
#define MSD_DNS_ROUTE_H

#include <errno.h>
#include <linux/rtnetlink.h>
#include <sys/socket.h>
#include <unistd.h>

static int dns_route_open(void)
{
	int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC, NETLINK_ROUTE);
	struct sockaddr_nl address = {
		.nl_family = AF_NETLINK,
		.nl_groups = RTMGRP_LINK | RTMGRP_IPV4_IFADDR | RTMGRP_IPV6_IFADDR |
			RTMGRP_IPV4_ROUTE | RTMGRP_IPV6_ROUTE,
	};
	if (fd >= 0 && !bind(fd, (struct sockaddr *)&address, sizeof(address)))
		return fd;
	if (fd >= 0)
		close(fd);
	return -1;
}

static int dns_route_messages(const void *buffer, int length)
{
	int changed = 0;
	const struct nlmsghdr *message = buffer;
	for (; NLMSG_OK(message, length); message = NLMSG_NEXT(message, length)) {
		switch (message->nlmsg_type) {
		case RTM_NEWLINK: case RTM_DELLINK:
		case RTM_NEWADDR: case RTM_DELADDR:
		case RTM_NEWROUTE: case RTM_DELROUTE:
			changed = 1;
			break;
		case NLMSG_OVERRUN: case NLMSG_ERROR:
			return -1;
		}
	}
	return length ? -1 : changed;
}

static int dns_route_drain(int *fd)
{
	int changed = 0;
	if (*fd < 0)
		return 0;
	for (unsigned i = 0; i < 64; i++) {
		union { struct nlmsghdr align; unsigned char bytes[8192]; } buffer;
		struct sockaddr_nl sender = {0};
		struct iovec vector = {.iov_base = buffer.bytes, .iov_len = sizeof(buffer.bytes)};
		struct msghdr message = {
			.msg_name = &sender, .msg_namelen = sizeof(sender),
			.msg_iov = &vector, .msg_iovlen = 1,
		};
		ssize_t size = recvmsg(*fd, &message, MSG_DONTWAIT);
		if (size < 0 && errno == ENOBUFS)
			return 1;
		if (size < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
			return changed;
		if (size < 0 && errno == EINTR)
			continue;
		if (size <= 0 || (message.msg_flags & MSG_TRUNC))
			break;
		if (message.msg_namelen != sizeof(sender) || sender.nl_family != AF_NETLINK || sender.nl_pid)
			continue;
		int result = dns_route_messages(buffer.bytes, (int)size);
		if (result < 0)
			break;
		changed |= result;
		if (i != 63)
			continue;
		return changed;
	}
	close(*fd);
	*fd = -1;
	return -1;
}
#endif
