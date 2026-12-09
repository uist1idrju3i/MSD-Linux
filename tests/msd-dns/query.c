#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	if (argc != 3)
		return 2;
	unsigned char query[512] = {0x4d, 0x53, 1, 0, 0, 1};
	size_t offset = 12;
	char name[256];
	if (strlen(argv[2]) >= sizeof(name))
		return 2;
	strcpy(name, argv[2]);
	char *save;
	for (char *label = strtok_r(name, ".", &save); label; label = strtok_r(NULL, ".", &save)) {
		size_t n = strlen(label);
		if (n > 63 || offset + n + 1 >= sizeof(query) - 16)
			return 2;
		query[offset++] = n;
		memcpy(query + offset, label, n);
		offset += n;
	}
	query[offset++] = 0;
	query[offset++] = 0; query[offset++] = 1;
	query[offset++] = 0; query[offset++] = 1;
	query[11] = 1;
	unsigned char opt[] = {0, 0, 41, 4, 208, 0, 0, 0x80, 0, 0, 0};
	memcpy(query + offset, opt, sizeof(opt));
	offset += sizeof(opt);
	int family = strchr(argv[1], ':') ? AF_INET6 : AF_INET;
	struct sockaddr_storage address = {0};
	struct sockaddr_in *v4 = (struct sockaddr_in *)&address;
	struct sockaddr_in6 *v6 = (struct sockaddr_in6 *)&address;
	address.ss_family = family;
	if (family == AF_INET) {
		v4->sin_port = htons(53);
		if (inet_pton(family, argv[1], &v4->sin_addr) != 1)
			return 2;
	} else {
		v6->sin6_port = htons(53);
		if (inet_pton(family, argv[1], &v6->sin6_addr) != 1)
			return 2;
	}
	int fd = socket(family, SOCK_DGRAM, 0);
	struct timeval timeout = {.tv_sec = 45};
	if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
	    connect(fd, (struct sockaddr *)&address, family == AF_INET ? sizeof(*v4) : sizeof(*v6)) ||
	    send(fd, query, offset, 0) != (ssize_t)offset)
		return 1;
	unsigned char answer[4096];
	ssize_t n = recv(fd, answer, sizeof(answer), 0);
	close(fd);
	if (n < 12 || answer[0] != 0x4d || answer[1] != 0x53 || !(answer[2] & 0x80)) {
		puts("DNS_TIMEOUT_OR_INVALID=1");
		return 1;
	}
	printf("DNS server=%s name=%s rcode=%u ad=%u answers=%u\n", argv[1], argv[2],
		answer[3] & 15, !!(answer[3] & 0x20), (unsigned int)answer[6] * 256 + answer[7]);
	return 0;
}
