/* SPDX-License-Identifier: GPL-2.0-only */
#define main unused_boot_main
#include "../../package/msd-data-unlock/boot-main.c"
#undef main

#include <assert.h>
#include <pty.h>

volatile sig_atomic_t msd_interrupted;
static int slave_fd;
static const char *scenario;
static unsigned progress_calls;

int __real_open(const char *, int, ...);
int __wrap_open(const char *path, int flags, ...)
{
	assert(!strcmp(path, "/dev/ttyAMA1"));
	if (!strcmp(scenario, "open-fail")) {
		errno = EACCES;
		return -1;
	}
	return __real_open(ttyname(slave_fd), flags);
}

int __wrap_execv(const char *path, char *const argv[])
{
	(void)argv;
	assert(!strcmp(path, "/test-child"));
	assert(!(fcntl(1, F_GETFL) & O_NONBLOCK));
	assert(!(fcntl(2, F_GETFL) & O_NONBLOCK));
	if (!strcmp(scenario, "child-fail"))
		_exit(17);
	if (strcmp(scenario, "empty")) {
		char text[4096];
		memset(text, '.', sizeof(text));
		for (int i = 0; i < 32; i++)
			assert(fwrite(text, 1, sizeof(text), stderr) == sizeof(text));
		assert(fflush(stderr) == 0 && !ferror(stderr));
		assert(fputs("stdout complete\n", stdout) >= 0 && fflush(stdout) == 0);
	}
	_exit(0);
}

static int progress(void *ctx, const char *phase, bool active)
{
	(void)ctx;
	assert(!strcmp(phase, "command"));
	assert(active == (progress_calls == 0));
	progress_calls++;
	return 0;
}

int main(int argc, char **argv)
{
	assert(argc == 2);
	scenario = argv[1];
	int master;
	assert(openpty(&master, &slave_fd, NULL, NULL, NULL) == 0);
	assert(fcntl(slave_fd, F_SETFL, fcntl(slave_fd, F_GETFL) | O_NONBLOCK) == 0);
	if (!strcmp(scenario, "legacy-negative")) {
		int full[2];
		assert(pipe(full) == 0);
		assert(fcntl(full[1], F_SETFL, fcntl(full[1], F_GETFL) | O_NONBLOCK) == 0);
		pid_t pid = fork();
		assert(pid >= 0);
		if (!pid) {
			assert(dup2(full[1], 2) == 2);
			char text[4096];
			memset(text, '.', sizeof(text));
			while (write(2, text, sizeof(text)) > 0) {}
			assert(errno == EAGAIN);
			errno = 0;
			assert(fputs("write warning\n", stderr) == EOF);
			assert(errno == EAGAIN && ferror(stderr));
			_exit(0);
		}
		int status;
		assert(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
		close(full[0]);
		close(full[1]);
	} else {
		pid_t reader = fork();
		assert(reader >= 0);
		if (!reader) {
			close(slave_fd);
			char text[4096];
			while (read(master, text, sizeof(text)) > 0) {}
			_exit(0);
		}
		close(master);
		struct boot b = { .tty = slave_fd, .mode = "qemu", .ui = { .progress = progress } };
		char *args[] = {"/test-child", NULL};
		int r = command(&b, "command", args);
		assert((r == 0) == (!strcmp(scenario, "output") || !strcmp(scenario, "empty")));
		assert(progress_calls == 2);
		assert(fcntl(slave_fd, F_GETFL) & O_NONBLOCK);
		close(slave_fd);
		int status;
		assert(waitpid(reader, &status, 0) == reader && WIFEXITED(status) && WEXITSTATUS(status) == 0);
	}
	puts("ok - command FD control");
	return 0;
}
