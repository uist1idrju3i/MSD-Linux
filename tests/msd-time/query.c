#include <arpa/inet.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/timex.h>
#include <time.h>
#include <unistd.h>

#ifndef NTP_QUERY_PORT
#define NTP_QUERY_PORT 123
#endif

static int trace_query(unsigned opcode, unsigned association, const char *variables,
		       unsigned char *body, size_t capacity)
{
	unsigned char request[256] = {0x26, 0, 0, 1};
	unsigned char reply[2048];
	struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons(NTP_QUERY_PORT),
		.sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
	struct timeval timeout = {.tv_sec = 2};
	size_t length = strlen(variables);
	if (length > sizeof(request) - 12)
		return -1;
	int fd = socket(AF_INET, SOCK_DGRAM, 0);
	if (fd < 0)
		return -1;
	request[1] = opcode;
	request[6] = association >> 8;
	request[7] = association;
	request[10] = length >> 8;
	request[11] = length;
	memcpy(request + 12, variables, length);
	if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
	    connect(fd, (struct sockaddr *)&address, sizeof(address)) ||
	    send(fd, request, (length + 15) & ~3U, 0) < 0) {
		close(fd);
		return -1;
	}
	ssize_t count = recv(fd, reply, sizeof(reply), 0);
	close(fd);
	if (count < 12 || (reply[1] & 0xe0) != 0x80 || reply[3] != 1)
		return -1;
	size_t payload = (reply[10] << 8) | reply[11];
	if (payload > (size_t)count - 12 || payload >= capacity)
		return -1;
	memcpy(body, reply + 12, payload);
	body[payload] = 0;
	return payload;
}

static void trace(void)
{
	unsigned char body[2048], associations[2048];
	struct timespec monotonic;
	if (!clock_gettime(CLOCK_MONOTONIC, &monotonic))
		printf("NTP_MONOTONIC=%lld\n", (long long)monotonic.tv_sec);
	if (trace_query(2, 0, "ss_uptime,offset,frequency,sys_jitter,clk_jitter,clk_wander,tc,rootdelay,rootdisp",
			body, sizeof(body)) >= 0)
		printf("NTP_LOOP=%s\n", body);
	else
		puts("NTP_LOOP_QUERY_ERROR=1");
	int length = trace_query(1, 0, "", associations, sizeof(associations));
	if (length < 0 || length % 4) {
		puts("NTP_PEER_QUERY_ERROR=1");
		return;
	}
	for (int i = 0; i < length; i += 4) {
		unsigned id = (associations[i] << 8) | associations[i + 1];
		unsigned status = (associations[i + 2] << 8) | associations[i + 3];
		if (trace_query(2, id, "srcadr,reach,offset,jitter,delay,hpoll,ppoll,flash", body, sizeof(body)) >= 0)
			printf("NTP_PEER id=%u status=%04x %s\n", id, status, body);
		else
			printf("NTP_PEER id=%u QUERY_ERROR=1\n", id);
	}
}

int main(int argc, char **argv)
{
	const char *variables = "leap,stratum,peer,nts_ke_probes_good,nts_ke_probes_bad";
	unsigned char request[128] = {0x26, 2, 0, 1};
	unsigned char reply[2048];
	struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons(NTP_QUERY_PORT)};
	struct timeval timeout = {.tv_sec = 2};
	struct timex clock = {0};
	int fd = socket(AF_INET, SOCK_DGRAM, 0);
	if (fd < 0)
		return 2;
	address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)))
		return 2;
	size_t length = strlen(variables);
	request[11] = length;
	memcpy(request + 12, variables, length);
	if (sendto(fd, request, (length + 15) & ~3U, 0, (struct sockaddr *)&address, sizeof(address)) < 0)
		return 2;
	ssize_t count = recv(fd, reply, sizeof(reply) - 1, 0);
	close(fd);
	if (count < 12 || (reply[1] & 0xc0) != 0x80 || reply[3] != 1)
		return 2;
	size_t payload = (reply[10] << 8) | reply[11];
	if (payload > (size_t)count - 12)
		return 2;
	reply[12 + payload] = '\0';
	printf("NTP_SYSTEM=%s\n", reply + 12);
	int state = adjtimex(&clock);
	printf("KERNEL_TIME_STATE=%d STA_UNSYNC=%d\n", state, !!(clock.status & STA_UNSYNC));
	if (argc == 2 && !strcmp(argv[1], "--trace")) {
		printf("KERNEL_TIMEX status=0x%x offset=%ld freq=%ld maxerror=%ld esterror=%ld constant=%ld nano=%d\n",
		       clock.status, clock.offset, clock.freq, clock.maxerror, clock.esterror,
		       clock.constant, !!(clock.status & STA_NANO));
		trace();
	}
	char *stratum = strstr((char *)reply + 12, "stratum=");
	char *peer = strstr((char *)reply + 12, "peer=");
	char *leap = strstr((char *)reply + 12, "leap=");
	if (!stratum || !peer || !leap)
		return 2;
	char *end;
	unsigned long leap_value = strtoul(leap + 5, &end, 10);
	if (end == leap + 5 || (*end && !strchr(", \r\n", *end)))
		return 2;
	if (leap_value == 10 || leap_value == 11)
		leap_value = leap_value == 10 ? 2 : 3;
	if (leap_value > 3)
		return 2;
	unsigned long stratum_value = strtoul(stratum + 8, NULL, 10);
	return !(stratum_value > 0 && stratum_value < 16 && strtoul(peer + 5, NULL, 10) &&
		 leap_value < 3);
}
