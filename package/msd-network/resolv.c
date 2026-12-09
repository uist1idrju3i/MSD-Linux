#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef RESOLV_PATH
#define RESOLV_PATH "/run/resolv.conf"
#endif

int main(int argc, char **argv)
{
	if (argc == 1)
		return EXIT_SUCCESS;
	if (argc != 2 || strcmp(argv[1], "init"))
		return EXIT_FAILURE;
	char temporary[] = RESOLV_PATH ".XXXXXX";
	int fd = mkstemp(temporary);
	if (fd < 0)
		return EXIT_FAILURE;
	FILE *out = fdopen(fd, "w");
	if (!out) {
		close(fd);
		unlink(temporary);
		return EXIT_FAILURE;
	}
	int result = fputs("nameserver 127.0.0.1\nnameserver ::1\n", out) < 0;
	if (fchmod(fd, 0644))
		result = 1;
	if (fclose(out))
		result = 1;
	if (!result && rename(temporary, RESOLV_PATH))
		result = 1;
	if (result)
		unlink(temporary);
	return result ? EXIT_FAILURE : EXIT_SUCCESS;
}
