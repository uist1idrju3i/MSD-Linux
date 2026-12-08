#ifndef MSD_TIME_STATE_H
#define MSD_TIME_STATE_H

#include <stdio.h>
#include <time.h>
#include <unistd.h>

#define MSD_TIME_STATE_FD 198
#define MSD_TIME_STATE_SIZE 128

static inline void msd_time_publish(unsigned leap, unsigned stratum, unsigned peer, unsigned nts)
{
	struct timespec now;
	char data[MSD_TIME_STATE_SIZE] = {0};
	if (clock_gettime(CLOCK_BOOTTIME, &now))
		return;
	int length = snprintf(data, sizeof(data), "MSD_NTS_V1 %lu %llu %u %u %u %u\n",
		(unsigned long)getpid(), (unsigned long long)now.tv_sec, leap, stratum, peer, nts);
	if (length <= 0 || length >= (int)sizeof(data))
		return;
	if (lseek(MSD_TIME_STATE_FD, 0, SEEK_SET) != 0 || write(MSD_TIME_STATE_FD, "", 1) != 1 ||
	    write(MSD_TIME_STATE_FD, data + 1, sizeof(data) - 1) != (ssize_t)sizeof(data) - 1 ||
	    lseek(MSD_TIME_STATE_FD, 0, SEEK_SET) != 0)
		return;
	(void)write(MSD_TIME_STATE_FD, data, 1);
}

#endif
