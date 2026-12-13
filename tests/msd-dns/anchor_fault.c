#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int fault(const char *operation)
{
	static int seen;
	const char *selected = getenv("ANCHOR_FAULT");
	if (!selected || strcmp(selected, operation)) return 0;
	const char *after = getenv("ANCHOR_FAULT_AFTER");
	if (++seen < (after ? atoi(after) : 1)) return 0;
	errno = EIO;
	return 1;
}

ssize_t write(int fd, const void *buffer, size_t length)
{
	ssize_t (*real_write)(int, const void *, size_t) = dlsym(RTLD_NEXT, "write");
	if (fd > 2 && fault("write")) return -1;
	return real_write(fd, buffer, length);
}

int fsync(int fd)
{
	int (*real_fsync)(int) = dlsym(RTLD_NEXT, "fsync");
	static int calls;
	const char *pause = getenv("ANCHOR_PAUSE");
	const char *after = getenv("ANCHOR_PAUSE_AFTER");
	if (pause && ++calls == (after ? atoi(after) : 1)) {
		int ready = open(pause, O_CREAT | O_WRONLY, 0600);
		if (ready < 0 || close(ready)) return -1;
		const char *resume = getenv("ANCHOR_RESUME");
		int attempt;
		for (attempt = 0; resume && access(resume, F_OK) && attempt < 500; attempt++)
			usleep(10000);
		if (!resume || attempt == 500) {
			errno = ETIMEDOUT;
			return -1;
		}
	}
	return fault("fsync") ? -1 : real_fsync(fd);
}

int renameat(int olddir, const char *old, int newdir, const char *new)
{
	int (*real_renameat)(int, const char *, int, const char *) = dlsym(RTLD_NEXT, "renameat");
	return fault("renameat") ? -1 : real_renameat(olddir, old, newdir, new);
}
