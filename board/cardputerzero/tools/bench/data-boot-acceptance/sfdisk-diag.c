/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

static int log_fd = -1;

static void record(const char *operation, int result, int saved)
{
	int current = errno;
	if (log_fd >= 0)
		dprintf(log_fd, "MSD_ACCEPT_SFDISK op=%s result=%d errno=%d stdout_flags=%d stderr_flags=%d stderr_bad=%d\n",
			operation, result, saved, fcntl(1, F_GETFL), fcntl(2, F_GETFL), ferror(stderr));
	errno = current;
}

__attribute__((constructor)) static void begin(void)
{
	log_fd = open("/run/msd-sfdisk-diag", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
	record("start", 0, 0);
}

int ioctl(int fd, unsigned long request, ...)
{
	int (*real)(int, unsigned long, ...) = dlsym(RTLD_NEXT, "ioctl");
	void *argument = NULL;
	if (request != BLKRRPART) {
		va_list ap;
		va_start(ap, request);
		argument = va_arg(ap, void *);
		va_end(ap);
	}
	int r = real(fd, request, argument), saved = errno;
	if (request == BLKRRPART) {
		record("BLKRRPART", r, saved);
	}
	errno = saved;
	return r;
}

int fputs(const char *text, FILE *stream)
{
	int original = errno;
	int (*real)(const char *, FILE *) = dlsym(RTLD_NEXT, "fputs");
	pid_t resume = -1;
	if (stream == stderr && !strcmp(text, "Re-reading the partition table failed.")) {
		if (tcflow(2, TCOOFF))
			abort();
		resume = fork();
		if (!resume) {
			sleep(2);
			if (tcflow(2, TCOON))
				abort();
			_exit(0);
		}
		if (resume < 0) {
			tcflow(2, TCOON);
			abort();
		}
		char pressure[32768];
		memset(pressure, '.', sizeof(pressure));
		int flags = fcntl(2, F_GETFL);
		for (int i = 0; i < 16; i++) {
			if (write(2, pressure, sizeof(pressure)) < 0 || !(flags & O_NONBLOCK))
				break;
		}
	}
	errno = original;
	int r = real(text, stream), saved = errno;
	if (stream == stderr)
		record("fputs", r, saved);
	if (resume > 0) {
		int status;
		while (waitpid(resume, &status, 0) < 0 && errno == EINTR) {}
	}
	errno = saved;
	return r;
}

int __fprintf_chk(FILE *stream, int flag, const char *format, ...)
{
	int (*real)(FILE *, int, const char *, va_list) = dlsym(RTLD_NEXT, "__vfprintf_chk");
	va_list ap;
	va_start(ap, format);
	int r = real(stream, flag, format, ap), saved = errno;
	va_end(ap);
	if (stream == stderr)
		record("fprintf", r, saved);
	errno = saved;
	return r;
}

_Noreturn void _exit(int status)
{
	void (*real)(int) = dlsym(RTLD_NEXT, "_exit");
	record("_exit", status, errno);
	real(status);
	__builtin_unreachable();
}
