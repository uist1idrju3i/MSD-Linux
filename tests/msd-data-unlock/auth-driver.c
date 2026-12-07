/* SPDX-License-Identifier: GPL-2.0-only */
#define main msd_auth_main
#include "../../package/msd-data-unlock/auth-main.c"
#undef main

#include <assert.h>
#include <limits.h>
#include <stdarg.h>

static char root[PATH_MAX];
static uid_t caller;
static unsigned mounts;

uid_t __wrap_getuid(void) { return caller; }

int __real_open(const char *, int, ...);
int __real_openat(int, const char *, int, ...);
int __real_fchown(int, uid_t, gid_t);

int __wrap_open(const char *path, int flags, ...)
{
	mode_t mode = 0;
	if (flags & O_CREAT) {
		va_list ap;
		va_start(ap, flags);
		mode = va_arg(ap, int);
		va_end(ap);
	}
	char mapped[PATH_MAX];
	if (!strcmp(path, "/dev/ttyAMA1"))
		path = "/dev/tty";
	if (!strcmp(path, "/run/msd-auth/readonly/shadow")) {
		assert(snprintf(mapped, sizeof(mapped), "%s/readonly-shadow", root) < (int)sizeof(mapped));
		path = mapped;
	}
	return __real_open(path, flags, mode);
}

int __wrap_openat(int fd, const char *path, int flags, ...)
{
	mode_t mode = 0;
	if (flags & O_CREAT) {
		va_list ap;
		va_start(ap, flags);
		mode = va_arg(ap, int);
		va_end(ap);
	}
	char mapped[PATH_MAX];
	if (!strcmp(path, "/run/msd-auth") || !strcmp(path, "/data")) {
		assert(snprintf(mapped, sizeof(mapped), "%s/%s", root,
			!strcmp(path, "/data") ? "data" : "runtime") < (int)sizeof(mapped));
		path = mapped;
	}
	return __real_openat(fd, path, flags, mode);
}

int __wrap_fchown(int fd, uid_t uid, gid_t gid)
{
	if (uid == 1000) {
		assert(gid == 1000);
		struct stat st;
		assert(!fstat(fd, &st) && S_ISDIR(st.st_mode));
		return 0;
	}
	return __real_fchown(fd, uid, gid);
}

int __wrap_mount(const char *source, const char *target, const char *type,
		 unsigned long flags, const void *data)
{
	assert(!strcmp(target, "/etc/shadow") && !type && !data);
	assert(flags == (mounts++ % 2 ? MS_BIND | MS_REMOUNT | MS_RDONLY : MS_BIND));
	if (source)
		assert(!strcmp(source, "/run/msd-auth/shadow"));
	return 0;
}

int __wrap_umount2(const char *target, int flags)
{
	assert(!strcmp(target, "/etc/shadow") && flags == MNT_DETACH);
	errno = EINVAL;
	return -1;
}

int main(int argc, char **argv)
{
	assert(argc == 4 && strlen(argv[1]) < sizeof(root));
	strcpy(root, argv[1]);
	caller = (uid_t)strtoul(argv[3], NULL, 10);
	if (!strcmp(argv[2], "compose")) {
		char *args[] = {"msd-auth", "compose", NULL};
		return msd_auth_main(2, args);
	}
	if (!strcmp(argv[2], "initialize")) {
		char *args[] = {"msd-auth", "initialize", "qemu", NULL};
		return msd_auth_main(3, args);
	}
	if (!strcmp(argv[2], "passwd")) {
		char *args[] = {"passwd", NULL};
		return msd_auth_main(1, args);
	}
	if (!strcmp(argv[2], "root")) {
		char *args[] = {"passwd", "root", NULL};
		return msd_auth_main(2, args);
	}
	char *args[] = {"msd-auth", "--hash", "not-accepted", NULL};
	return msd_auth_main(3, args);
}
