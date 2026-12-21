#define _GNU_SOURCE
#include <dirent.h>
#include <grp.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

#include "../../package/msd-time/sandbox.h"

static int check(const char *op, int result, int expected)
{
	int error = result < 0 ? errno : 0;
	printf("NTS_SANDBOX uid=%u op=%s errno=%d\n", (unsigned)getuid(), op, error);
	return error != expected;
}

int main(int argc, char **argv)
{
	if (argc != 4 || (strcmp(argv[1], "confined") && strcmp(argv[1], "unconfined")))
		return 2;
	if (getuid() == 0 && (setgroups(0, NULL) || setgid(204) || setuid(204)))
		return 1;
	int confined = !strcmp(argv[1], "confined");
	const struct time_path_rule rules[] = {{argv[2], TIME_LL_RUNTIME}};
	if (confined && time_landlock(rules, sizeof(rules) / sizeof(*rules)))
		return errno == ENOSYS || errno == EOPNOTSUPP ? 77 : 1;
	char allowed[PATH_MAX], known[PATH_MAX], created[PATH_MAX], moved[PATH_MAX], linked[PATH_MAX];
	snprintf(allowed, sizeof(allowed), "%s/runtime", argv[2]);
	snprintf(known, sizeof(known), "%s/known", argv[3]);
	snprintf(created, sizeof(created), "%s/created", argv[3]);
	snprintf(moved, sizeof(moved), "%s/moved", argv[3]);
	snprintf(linked, sizeof(linked), "%s/linked", argv[3]);
	int fd = open(allowed, O_WRONLY | O_CREAT | O_EXCL, 0600);
	if (fd < 0 || close(fd) || unlink(allowed))
		return 1;
	int expected = confined ? EACCES : 0;
	DIR *dir = opendir(argv[3]);
	int failed = check("opendir", dir ? 0 : -1, expected);
	if (dir)
		closedir(dir);
	fd = open(known, O_RDONLY);
	failed |= check("read", fd, expected);
	if (fd >= 0)
		close(fd);
	fd = open(known, O_WRONLY | O_TRUNC);
	failed |= check("truncate", fd, expected);
	if (fd >= 0)
		close(fd);
	fd = open(created, O_WRONLY | O_CREAT | O_EXCL, 0600);
	failed |= check("create", fd, expected);
	if (fd >= 0)
		close(fd);
	failed |= check("rename", rename(known, moved), expected);
	failed |= check("link", link(confined ? known : moved, linked), expected);
	return failed;
}
