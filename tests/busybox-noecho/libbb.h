#ifndef NOECHO_TEST_LIBBB_H
#define NOECHO_TEST_LIBBB_H
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>
#define FAST_FUNC
#define UNUSED_PARAM __attribute__((unused))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
static inline void fputs_stdout(const char *s) { fputs(s, stdout); }
static inline void fflush_all(void) { fflush(NULL); }
static inline void bb_putchar(int c) { putchar(c); }
static inline void nuke_str(char *s) { memset(s, 0, strlen(s)); }
static inline void *xrealloc(void *p, size_t n) {
	void *result = realloc(p, n);
	if (!result) exit(99);
	return result;
}
static inline void sigaction_set(int n, const struct sigaction *s) {
	if (sigaction(n, s, NULL)) exit(98);
}
#endif
