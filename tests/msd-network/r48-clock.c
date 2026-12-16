#define _GNU_SOURCE
#include <arpa/inet.h>
#include <grp.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#ifndef R48_PORT
#define R48_PORT 123
#endif

static double stamp(const unsigned char *p)
{
	uint32_t s, f;
	memcpy(&s, p, 4);
	memcpy(&f, p + 4, 4);
	return (double)ntohl(s) - 2208988800.0 + ntohl(f) / 4294967296.0;
}

static double now(void)
{
	struct timespec t;
	if (clock_gettime(CLOCK_REALTIME, &t))
		exit(2);
	return t.tv_sec + t.tv_nsec / 1e9;
}

int main(int argc, char **argv)
{
	unsigned char request[48] = {0x23}, reply[256];
	struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons(R48_PORT)};
	struct timeval timeout = {.tv_sec = 1};
	if (argc != 2 || inet_pton(AF_INET, argv[1], &address.sin_addr) != 1)
		return 2;
#ifndef R48_TEST
	struct passwd *user = getpwnam("ntp");
	if (!user || setgroups(0, NULL) || setgid(user->pw_gid) || setuid(user->pw_uid))
		return 2;
#endif
	int fd = socket(AF_INET, SOCK_DGRAM, 0);
	if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
	    connect(fd, (struct sockaddr *)&address, sizeof(address)))
		return 2;
	double t1 = now(), ntp = t1 + 2208988800.0;
	uint32_t seconds = htonl((uint32_t)ntp);
	uint32_t fraction = htonl((uint32_t)((ntp - (uint32_t)ntp) * 4294967296.0));
	memcpy(request + 40, &seconds, 4);
	memcpy(request + 44, &fraction, 4);
	if (send(fd, request, sizeof(request), 0) != sizeof(request))
		return 2;
	ssize_t length = recv(fd, reply, sizeof(reply), 0);
	double t4 = now();
	close(fd);
	if (length < 48 || (reply[0] & 7) != 4 || (reply[0] >> 6) == 3 ||
	    !reply[1] || reply[1] >= 16 || memcmp(reply + 24, request + 40, 8))
		return 1;
	double t2 = stamp(reply + 32), t3 = stamp(reply + 40);
	printf("R48_CLOCK offset_ms=%.6f delay_ms=%.6f\n",
	       ((t2 - t1) + (t3 - t4)) * 500, ((t4 - t1) - (t3 - t2)) * 1000);
	return 0;
}
