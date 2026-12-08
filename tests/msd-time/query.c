#include <arpa/inet.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/timex.h>
#include <unistd.h>

#ifndef NTP_QUERY_PORT
#define NTP_QUERY_PORT 123
#endif

int main(void)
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
	char *stratum = strstr((char *)reply + 12, "stratum=");
	char *peer = strstr((char *)reply + 12, "peer=");
	char *leap = strstr((char *)reply + 12, "leap=");
	if (!stratum || !peer || !leap)
		return 2;
	return !(strtoul(stratum + 8, NULL, 10) < 16 && strtoul(peer + 5, NULL, 10) &&
		 strtoul(leap + 5, NULL, 10) == 0);
}
