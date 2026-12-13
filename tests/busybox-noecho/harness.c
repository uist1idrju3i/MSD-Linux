#define _GNU_SOURCE
#include "libbb.h"
#include <stdarg.h>

static int reads, sets, flushes;

static int fault(const char *name)
{
	const char *value = getenv("NOECHO_FAULT");
	return value && !strcmp(name, value);
}

static int test_get(int fd, struct termios *t)
{
	if (fault("get")) { errno = EIO; return -1; }
	if (fault("delay-get")) usleep(150000);
	return tcgetattr(fd, t);
}

static int test_set(int fd, int action, const struct termios *t)
{
	sets++;
	fprintf(stderr, "SET_ACTION=%d\n", action);
	if (action == TCSAFLUSH &&
	    ((fault("drain-setup") && sets == 1) || (fault("drain-restore") && sets == 2))) {
		char resumed;
		sigset_t pending;
		raise(SIGINT);
		raise(SIGALRM);
		sigpending(&pending);
		fprintf(stderr, "MODELED_DRAIN_WAIT=1\nDRAIN_SIGNALS_PENDING=%d\n",
			sigismember(&pending, SIGINT) && sigismember(&pending, SIGALRM));
		if (read(atoi(getenv("NOECHO_DRAIN_FD")), &resumed, 1) != 1)
			return -1;
		fprintf(stderr, "MODELED_DRAIN_RESUMED=1\n");
	}
	if ((fault("set") && sets == 1) || (fault("restore") && sets == 2)) {
		errno = EIO;
		return -1;
	}
	return tcsetattr(fd, action, t);
}

static int __attribute__((unused)) test_flush(int fd, int queue)
{
	flushes++;
	fprintf(stderr, "FLUSH_ACTION=%d\n", queue);
	if (fault("flush") || (fault("flush-restore") && flushes == 2)) {
		errno = EIO;
		return -1;
	}
	return tcflush(fd, queue);
}

static ssize_t test_read(int fd, void *buffer, size_t size)
{
	reads++;
	if (reads == 1 && (fault("flush-read") || fault("flush-blocking"))) {
		fprintf(stderr, "RACE_BEFORE_READ=1\n");
		if (fault("flush-blocking"))
			fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
		tcflush(fd, TCIFLUSH);
		raise(SIGINT);
	}
	return read(fd, buffer, size);
}

static int __attribute__((unused)) test_fcntl(int fd, int command, ...)
{
	int value = 0;
	if (command == F_SETFL) {
		va_list ap;
		va_start(ap, command);
		value = va_arg(ap, int);
		va_end(ap);
	}
	if ((fault("flags-get") && command == F_GETFL)
	 || (fault("flags-set") && command == F_SETFL && (value & O_NONBLOCK))
	 || (fault("output-get") && fd == STDOUT_FILENO && command == F_GETFL)
	 || (fault("output-set") && fd == STDOUT_FILENO && command == F_SETFL
		&& (value & O_NONBLOCK))) {
		errno = EIO;
		return -1;
	}
	return fcntl(fd, command, value);
}

#define tcgetattr test_get
#define tcsetattr test_set
#define tcflush test_flush
#define read test_read
#define fcntl test_fcntl
#include BB_SOURCE
#undef fcntl

int main(int argc, char **argv)
{
	struct sigaction before[3], after;
	const int signals[] = {SIGINT, SIGALRM, SIGTERM};
	sigset_t before_mask, after_mask;
	char *value;
	int ok, restored = 1, flags = fcntl(STDIN_FILENO, F_GETFL);
	int outflags = fcntl(STDOUT_FILENO, F_GETFL);
	(void)argc;
	for (unsigned n = 0; n < ARRAY_SIZE(signals); n++)
		sigaction(signals[n], NULL, &before[n]);
	sigprocmask(SIG_SETMASK, NULL, &before_mask);
	value = bb_ask_noecho(STDIN_FILENO, atoi(argv[1]), "Password: ");
	for (unsigned n = 0; n < ARRAY_SIZE(signals); n++) {
		sigaction(signals[n], NULL, &after);
		if (before[n].sa_handler != after.sa_handler) restored = 0;
	}
	sigprocmask(SIG_SETMASK, NULL, &after_mask);
	for (int n = 1; n < NSIG; n++)
		if (sigismember(&before_mask, n) != sigismember(&after_mask, n))
			restored = 0;
	ok = value && strlen(value) == 48;
	fprintf(stderr, "READS=%d\nRETURNED=%d\nSIGNALS_RESTORED=%d\nFLAGS_RESTORED=%d\n",
		reads, value != NULL, restored, flags == fcntl(STDIN_FILENO, F_GETFL));
	fprintf(stderr, "OUTPUT_FLAGS_RESTORED=%d\n",
		outflags == fcntl(STDOUT_FILENO, F_GETFL));
	if (value) {
		nuke_str(value);
		free(value);
	}
	return ok ? 0 : 2;
}
