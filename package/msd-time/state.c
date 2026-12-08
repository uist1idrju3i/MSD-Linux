#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "msd_time_state.h"

#ifndef MSD_TIME_DIR
#define MSD_TIME_DIR "/run/msd-time"
#endif
#ifndef MSD_TIME_DAEMON
#define MSD_TIME_DAEMON "/usr/sbin/ntpd"
#endif

int main(void)
{
	struct stat directory, file, daemon, process;
	char data[MSD_TIME_STATE_SIZE], second[MSD_TIME_STATE_SIZE], path[64];
	struct timespec now;
	unsigned long pid;
	unsigned long long stamp;
	unsigned leap, stratum, peer, nts;
	int end = 0, result = 1;
	int base = open(MSD_TIME_DIR, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
	if (base < 0)
		return 1;
	if (fstat(base, &directory) || directory.st_uid || (directory.st_mode & 0022))
		goto close_base;
	int fd = openat(base, "sync-state", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
	if (fd < 0)
		goto close_base;
	if (fstat(fd, &file) || !S_ISREG(file.st_mode) || file.st_uid ||
	    (file.st_mode & 0022) || file.st_nlink != 1 || file.st_size != sizeof(data) ||
	    pread(fd, data, sizeof(data), 0) != sizeof(data) ||
	    pread(fd, second, sizeof(second), 0) != sizeof(second) ||
	    memcmp(data, second, sizeof(data)) || !memchr(data, 0, sizeof(data)) ||
	    strchr(data, '-') || sscanf(data, "MSD_NTS_V1 %lu %llu %u %u %u %u%n",
		&pid, &stamp, &leap, &stratum, &peer, &nts, &end) != 6 ||
	    end <= 0 || end >= (int)sizeof(data) - 1 || data[end] != '\n')
		goto close_file;
	for (size_t i = (size_t)end + 1; i < sizeof(data); i++)
		if (data[i])
			goto close_file;
	if (!pid || pid > INT_MAX || leap > 2 || !stratum || stratum > 15 || !peer ||
	    peer > 65535 || nts != 1 || clock_gettime(CLOCK_BOOTTIME, &now) ||
	    stamp > (unsigned long long)now.tv_sec || (unsigned long long)now.tv_sec - stamp > 3 ||
	    kill((pid_t)pid, 0))
		goto close_file;
	snprintf(path, sizeof(path), "/proc/%lu/exe", pid);
	if (stat(MSD_TIME_DAEMON, &daemon) || stat(path, &process) ||
	    daemon.st_dev != process.st_dev || daemon.st_ino != process.st_ino)
		goto close_file;
	result = 0;
close_file:
	close(fd);
close_base:
	close(base);
	return result;
}
