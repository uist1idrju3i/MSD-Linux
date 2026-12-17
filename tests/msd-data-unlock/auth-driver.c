/* SPDX-License-Identifier: GPL-2.0-only */
#define main msd_auth_main
#include "../../package/msd-data-unlock/auth-main.c"
#undef main

#include <assert.h>
#include <limits.h>
#include <stdarg.h>
#include <sys/auxv.h>
#include <sys/syscall.h>

static char root[PATH_MAX];
static uid_t caller;
static unsigned mounts;
static bool changing, swap_state, bad_null;
static bool native_run;
static uid_t fixture_uid;
static gid_t fixture_gid;
static const char *fault;
static unsigned sync_attempts;
static bool directory_synced, stored, cleaned;

static void event(const char *text)
{
	char path[PATH_MAX];
	assert(snprintf(path, sizeof(path), "%s/events", root) < (int)sizeof(path));
	FILE *file = fopen(path, "a");
	assert(file && fprintf(file, "%s\n", text) > 0 && !fclose(file));
}

int __real_fsync(int);
int __wrap_fsync(int fd)
{
	struct stat st;
	assert(!fstat(fd, &st));
	char path[64], target[PATH_MAX];
	assert(snprintf(path, sizeof(path), "/proc/self/fd/%d", fd) < (int)sizeof(path));
	ssize_t size = readlink(path, target, sizeof(target) - 1);
	assert(size >= 0);
	target[size] = 0;
	if (strstr(target, "/data/")) {
		event(S_ISDIR(st.st_mode) ? "dir-fsync" : "file-fsync");
		if (stored && S_ISDIR(st.st_mode))
			directory_synced = true;
		if (fault && !strcmp(fault, "file-fail") && S_ISREG(st.st_mode)) {
			errno = EIO;
			return -1;
		}
	}
	return __real_fsync(fd);
}

int __real_renameat(int, const char *, int, const char *);
int __wrap_renameat(int oldfd, const char *old, int newfd, const char *name)
{
	int r = __real_renameat(oldfd, old, newfd, name);
	if (!r && !strcmp(name, "muromi.hash")) {
		stored = true;
		event("store");
	}
	return r;
}

int __real_unlinkat(int, const char *, int);
int __wrap_unlinkat(int fd, const char *name, int flags)
{
	int r = __real_unlinkat(fd, name, flags);
	if (!r && !strncmp(name, ".muromi.hash.", 13)) {
		cleaned = true;
		event("cleanup");
	}
	return r;
}

int __wrap_syncfs(int fd)
{
	assert(fd >= 0 && !faccessat(fd, "home", F_OK, 0));
	if (stored)
		assert(directory_synced);
	if (fault && !strcmp(fault, "file-fail"))
		assert(cleaned);
	event("syncfs");
	if (fault && !strcmp(fault, "sync-eintr") && !sync_attempts++) {
		errno = EINTR;
		return -1;
	}
	if (fault && !strcmp(fault, "sync-interrupt"))
		msd_interrupted = 1;
	if (fault && !strcmp(fault, "sync-fail")) {
		errno = EIO;
		return -1;
	}
	return 0;
}

static int (*terminal_progress)(void *, const char *, bool);
static int trace_progress(void *ctx, const char *phase, bool start)
{
	event(start ? "progress-start" : "progress-end");
	return terminal_progress(ctx, phase, start);
}

int __real_msd_terminal_open(struct msd_terminal *, int, int, struct msd_secret *, struct msd_ui *);
int __wrap_msd_terminal_open(struct msd_terminal *t, int fd, int control,
			    struct msd_secret *s, struct msd_ui *ui)
{
	int r = __real_msd_terminal_open(t, fd, control, s, ui);
	if (!r) {
		terminal_progress = ui->progress;
		ui->progress = trace_progress;
	}
	return r;
}

extern char **environ;

uid_t __wrap_getuid(void) { return caller; }
uid_t __real_geteuid(void);
uid_t __wrap_geteuid(void) { return native_run ? __real_geteuid() : 0; }
int __real_fstat(int, struct stat *);
int __wrap_fstat(int fd, struct stat *st)
{
	int r = __real_fstat(fd, st);
	if (!r && !native_run && fixture_uid && st->st_uid == fixture_uid && st->st_gid == fixture_gid)
		st->st_uid = st->st_gid = 0;
	return r;
}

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
	if (!strcmp(path, "/dev/null") && bad_null) {
		assert(snprintf(mapped, sizeof(mapped), "%s/readonly-shadow", root) < (int)sizeof(mapped));
		return __real_open(mapped, O_RDONLY);
	}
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
	assert(!environ || !environ[0]);
	assert(!strcmp(setlocale(LC_ALL, NULL), "C"));
	if (changing) {
		assert(fcntl(10, F_GETFD) == -1 && errno == EBADF);
		for (int n = 0; n < 3; n++) {
			struct stat st;
			assert(!fstat(n, &st) && S_ISCHR(st.st_mode) && st.st_rdev == makedev(1, 3));
		}
	}
	if (!strcmp(path, "etc") || !strcmp(path, "msd-auth") || !strcmp(path, "muromi.hash"))
		assert(fd != AT_FDCWD && (flags & O_NOFOLLOW));
	if (swap_state && !strcmp(path, "muromi.hash")) {
		char old[PATH_MAX], held[PATH_MAX], outside[PATH_MAX];
		assert(snprintf(old, sizeof(old), "%s/data/etc/msd-auth", root) < (int)sizeof(old));
		assert(snprintf(held, sizeof(held), "%s/data/etc/held", root) < (int)sizeof(held));
		assert(snprintf(outside, sizeof(outside), "%s/outside", root) < (int)sizeof(outside));
		assert(!rename(old, held) && !symlink(outside, old));
		swap_state = false;
	}
	if (!strcmp(path, "/run/msd-auth") || !strcmp(path, "/data")) {
		assert(snprintf(mapped, sizeof(mapped), "%s/%s", root,
			!strcmp(path, "/data") ? "data" : "runtime") < (int)sizeof(mapped));
		path = mapped;
	}
	return __real_openat(fd, path, flags, mode);
}

int __wrap_fchown(int fd, uid_t uid, gid_t gid)
{
	if (!native_run && fixture_uid && !uid && !gid)
		return 0;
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
	fault = !strncmp(argv[2], "initialize-", 11) ? argv[2] + 11 : NULL;
	caller = (uid_t)strtoul(argv[3], NULL, 10);
	fixture_uid = __real_geteuid();
	fixture_gid = getegid();
	bool native = !strcmp(argv[2], "native");
	native_run = native;
	if (native) {
		assert(geteuid() == 0 && getauxval(AT_SECURE) == 1);
		assert(!getenv("LD_PRELOAD") && !getenv("LD_LIBRARY_PATH") && !getenv("LD_AUDIT"));
		caller = (uid_t)syscall(SYS_getuid);
	}
	assert(!setenv("LD_PRELOAD", "/untrusted/library.so", 1));
	assert(!setenv("LD_LIBRARY_PATH", "/untrusted", 1));
	assert(!setenv("LOCPATH", "/untrusted", 1));
	assert(!setenv("LC_ALL", "untrusted", 1));
	assert(!setenv("GCONV_PATH", "/untrusted", 1));
	changing = !strcmp(argv[2], "passwd") || !strcmp(argv[2], "race") ||
		!strcmp(argv[2], "bad-null") || !strcmp(argv[2], "closed-fds") ||
		!strcmp(argv[2], "redirect-fds") || native;
	swap_state = !strcmp(argv[2], "race");
	bad_null = !strcmp(argv[2], "bad-null");
	if (!strcmp(argv[2], "closed-fds"))
		for (int n = 0; n < 3; n++)
			close(n);
	if (!strcmp(argv[2], "redirect-fds")) {
		char file[PATH_MAX];
		assert(snprintf(file, sizeof(file), "%s/readonly-shadow", root) < (int)sizeof(file));
		int fd = __real_open(file, O_RDWR);
		assert(fd >= 3);
		for (int n = 0; n < 3; n++)
			assert(dup2(fd, n) == n);
		close(fd);
	}
	if (changing) {
		int fd = __real_open("/dev/null", O_RDWR);
		assert(fd >= 0 && dup2(fd, 10) == 10);
		if (fd != 10)
			close(fd);
	}
	if (!strcmp(argv[2], "compose")) {
		char *args[] = {"msd-auth", "compose", NULL};
		return msd_auth_main(2, args);
	}
	if (!strcmp(argv[2], "initialize") || fault) {
		char *args[] = {"msd-auth", "initialize", "qemu", NULL};
		return msd_auth_main(3, args);
	}
	if (changing) {
		char *args[] = {"passwd", NULL};
		return msd_auth_main(1, args);
	}
	if (!strcmp(argv[2], "root")) {
		char *args[] = {"passwd", "root", NULL};
		return msd_auth_main(2, args);
	}
	if (!strcmp(argv[2], "target") || !strcmp(argv[2], "option")) {
		char *args[] = {"passwd", !strcmp(argv[2], "target") ? "muromi" : "--help", NULL};
		return msd_auth_main(2, args);
	}
	char *args[] = {"msd-auth", "--hash", "not-accepted", NULL};
	return msd_auth_main(3, args);
}
