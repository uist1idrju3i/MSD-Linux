/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include "auth-state.h"
#include "terminal.h"

#include <crypt.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

static int regular(int fd, mode_t mode)
{
	struct stat st;
	if (fstat(fd, &st))
		return -errno;
	return S_ISREG(st.st_mode) && !st.st_uid && !st.st_gid &&
		st.st_nlink == 1 && (st.st_mode & 07777) == mode ? 0 : -EPERM;
}

static int trusted_directory(int parent, const char *name, bool create)
{
	if (create && mkdirat(parent, name, 0755) && errno != EEXIST)
		return -errno;
	int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	if (fd < 0)
		return -errno;
	struct stat st;
	if (fstat(fd, &st) || st.st_uid || st.st_gid || (st.st_mode & 0022)) {
		close(fd);
		return -EPERM;
	}
	if (create && fchmod(fd, 0755)) {
		int error = -errno;
		close(fd);
		return error;
	}
	return fd;
}

static int home(int data)
{
	int parent = trusted_directory(data, "home", true);
	if (parent < 0)
		return parent;
	int r = 0;
	if (mkdirat(parent, "muromi", 0700) && errno != EEXIST)
		r = -errno;
	int fd = r ? -1 : openat(parent, "muromi", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	if (fd < 0 && !r)
		r = -errno;
	struct stat st;
	if (!r && fstat(fd, &st))
		r = -errno;
	if (!r && st.st_uid != 0 && (st.st_uid != 1000 || st.st_gid != 1000))
		r = -EPERM;
	if (!r && (fchown(fd, 1000, 1000) || fchmod(fd, 0700) || fsync(fd) ||
		   fsync(parent) || fsync(data)))
		r = -errno;
	if (fd >= 0)
		close(fd);
	close(parent);
	return r;
}

static int publish(int data, int runtime)
{
	char hash[MSD_AUTH_HASH_SIZE];
	int state = msd_auth_load(data, hash);
	if (state != MSD_AUTH_VALID)
		fputs("msd-auth: missing or invalid password state ignored; account remains locked.\n", stderr);
	int source = open("/run/msd-auth/readonly/shadow", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
	int r = source < 0 ? -errno : regular(source, 0600);
	if (r < 0)
		goto done;
	if (unlinkat(runtime, "shadow.new", 0) && errno != ENOENT) {
		r = -errno;
		goto done;
	}
	int fd = openat(runtime, "shadow.new", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0) {
		r = -errno;
		goto done;
	}
	r = msd_auth_compose(source, fd, state == MSD_AUTH_VALID ? hash : NULL);
	if (!r && (fchown(fd, 0, 0) || fchmod(fd, 0600) || fsync(fd)))
		r = -errno;
	if (close(fd) && !r)
		r = -errno;
	if (!r && renameat(runtime, "shadow.new", runtime, "shadow"))
		r = -errno;
	if (!r && umount2("/etc/shadow", MNT_DETACH) && errno != EINVAL)
		r = -errno;
	if (!r && mount("/run/msd-auth/shadow", "/etc/shadow", NULL, MS_BIND, NULL))
		r = -errno;
	if (!r && mount(NULL, "/etc/shadow", NULL, MS_BIND | MS_REMOUNT | MS_RDONLY, NULL))
		r = -errno;
done:
	if (source >= 0)
		close(source);
	explicit_bzero(hash, sizeof(hash));
	return r;
}

static int password(struct msd_ui *ui, struct msd_secret *s, struct crypt_data *crypt,
		    const char *current, char hash[MSD_AUTH_HASH_SIZE], bool boot)
{
	int r;
	if (current) {
		if ((r = ui->message(ui->ctx, "Current password / 現在のpassword:\n")) < 0 ||
		    (r = ui->line(ui->ctx, s->pin, sizeof(s->pin))) < 0)
			return r;
		if ((r = ui->progress(ui->ctx, "Verifying password / passwordを確認中", true)) < 0)
			return r;
		char *verified = crypt_r(s->pin, current, crypt);
		bool matches = verified && !strcmp(verified, current);
		explicit_bzero(s->pin, sizeof(s->pin));
		explicit_bzero(crypt, sizeof(*crypt));
		if ((r = ui->progress(ui->ctx, "", false)) < 0)
			return r;
		if (!matches)
			return -EPERM;
	}
	for (;;) {
		explicit_bzero(s, sizeof(*s));
		const char *prompt = boot ? "Set a new password for muromi:\n" :
			"Set a new password for muromi / muromiの新しいpassword:\n";
		if ((r = ui->message(ui->ctx, prompt)) < 0)
			return r;
		r = ui->line(ui->ctx, s->pin, sizeof(s->pin));
		if (r == -EINVAL || !r) {
			if ((r = ui->message(ui->ctx, boot ?
				"Password must contain 1-64 printable ASCII characters. Try again.\n" :
				"Password must contain 1-64 printable ASCII characters / passwordは印字可能なASCIIの1-64文字で入力してください。\n")) < 0)
				return r;
			continue;
		}
		if (r < 0)
			return r;
		if ((r = ui->message(ui->ctx, boot ? "Enter the new password again:\n" :
			"Enter the new password again / 新しいpasswordを再入力:\n")) < 0)
			return r;
		r = ui->line(ui->ctx, s->again, sizeof(s->again));
		if (r == -EINVAL || (r >= 0 && strcmp(s->pin, s->again))) {
			if ((r = ui->message(ui->ctx, boot ? "Passwords do not match. Try again.\n" :
				"Passwords do not match / passwordが一致しません。\n")) < 0)
				return r;
			continue;
		}
		if (r < 0)
			return r;
		break;
	}
	if ((r = ui->progress(ui->ctx, boot ? "Saving password" : "Saving password / passwordを保存中", true)) < 0 ||
	    (r = ui->random(ui->ctx, s->random, 16)) < 0)
		return r;
	char salt[CRYPT_GENSALT_OUTPUT_SIZE];
	if (!crypt_gensalt_rn("$y$", 5, (char *)s->random, 16, salt, sizeof(salt)))
		return -EIO;
	char *value = crypt_r(s->pin, salt, crypt);
	r = value && msd_auth_hash_valid(value) ? 0 : -EINVAL;
	if (!r)
		memcpy(hash, value, MSD_AUTH_HASH_SIZE);
	explicit_bzero(salt, sizeof(salt));
	explicit_bzero(s, sizeof(*s));
	explicit_bzero(crypt, sizeof(*crypt));
	return msd_interrupted ? -EINTR : r;
}

static int private_descriptors(void)
{
	int fd = open("/dev/null", O_RDWR | O_NOFOLLOW | O_CLOEXEC);
	if (fd < 0)
		return -errno;
	struct stat st;
	if (fstat(fd, &st) || !S_ISCHR(st.st_mode) || st.st_rdev != makedev(1, 3)) {
		close(fd);
		return -EPERM;
	}
	for (int target = 0; target < 3; target++) {
		if (dup2(fd, target) < 0) {
			int error = -errno;
			close(fd);
			return error;
		}
	}
	return close_range(3, UINT_MAX, 0) ? -errno : 0;
}

int main(int argc, char **argv)
{
	if (msd_security_init() < 0 || !setlocale(LC_ALL, "C"))
		return 1;
	uid_t caller = getuid();
	const char *name = strrchr(argv[0], '/');
	bool change = !strcmp(name ? name + 1 : argv[0], "passwd");
	if (change && private_descriptors() < 0)
		return 1;
	bool compose = !change && argc == 2 && !strcmp(argv[1], "compose");
	bool initialize = !change && argc == 3 && !strcmp(argv[1], "initialize") &&
		(!strcmp(argv[2], "product") || !strcmp(argv[2], "qemu"));
	if (geteuid() || (caller != 0 && caller != 1000) ||
	    (change && (caller != 1000 || argc != 1)) ||
	    (!change && (caller || (!compose && !initialize)))) {
		fputs(change ? "msd-auth: operation refused / この操作は許可されていません。\n" :
			"msd-auth: operation refused.\n", stderr);
		return 2;
	}
	umask(077);
	int runtime = trusted_directory(AT_FDCWD, "/run/msd-auth", false);
	int data = trusted_directory(AT_FDCWD, "/data", false);
	int lock = runtime < 0 ? -1 : openat(runtime, "lock", O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
	int r = -EPERM;
	if (runtime < 0 || data < 0 || lock < 0 || regular(lock, 0600) || flock(lock, LOCK_EX | LOCK_NB))
		goto done;
	if (compose) {
		r = publish(data, runtime);
		goto done;
	}
	char current[MSD_AUTH_HASH_SIZE] = {0}, hash[MSD_AUTH_HASH_SIZE] = {0};
	int state = msd_auth_load(data, current);
	struct stat marker;
	bool recovery = !fstatat(runtime, "recovery-used", &marker, AT_SYMLINK_NOFOLLOW);
	if (initialize && state == MSD_AUTH_VALID && !recovery) {
		r = 0;
		goto clear;
	}
	if (change && caller == 1000 && state != MSD_AUTH_VALID)
		goto clear;
	struct msd_secret *secret = msd_secret_alloc();
	struct crypt_data *crypt = mmap(NULL, sizeof(*crypt), PROT_READ | PROT_WRITE,
		MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (!secret || crypt == MAP_FAILED)
		goto release;
	if (mlock(crypt, sizeof(*crypt)) || madvise(crypt, sizeof(*crypt), MADV_DONTDUMP))
		goto release;
	int fd = open(initialize ? (!strcmp(argv[2], "qemu") ? "/dev/ttyAMA1" : "/dev/tty1") : "/dev/tty",
		O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
	struct msd_terminal terminal = {0};
	struct msd_ui ui;
	if (fd < 0 || msd_terminal_open(&terminal, fd, -1, secret, &ui) < 0) {
		if (fd >= 0)
			close(fd);
		goto release;
	}
	terminal.bilingual = change;
	r = password(&ui, secret, crypt, change ? current : NULL, hash, initialize);
	bool modified = !r;
	if (!r)
		r = home(data);
	if (!r && !msd_interrupted)
		r = msd_auth_store(data, hash);
	if (!r && msd_interrupted)
		r = -EINTR;
	if (!r)
		r = publish(data, runtime);
	if (!r && recovery && unlinkat(runtime, "recovery-used", 0))
		r = -errno;
	if (modified) {
		int synced;
		do {
			synced = syncfs(data);
		} while (synced && errno == EINTR);
		if (synced && !r)
			r = -errno;
	}
	if (terminal.ticking) {
		int stopped = ui.progress(ui.ctx, "", false);
		if (!r)
			r = stopped;
	}
	int notified = ui.message(ui.ctx, r ? (initialize ? "Password setup failed. Boot stopped. Safe to power off.\n" :
		"Password change failed / password変更失敗。再試行してください。\n") :
		(initialize ? "Password saved.\n" : "Password saved / passwordを保存しました。\n"));
	if (!r)
		r = notified;
	if (msd_terminal_close(&terminal) < 0 && !r)
		r = -EIO;
	close(fd);
release:
	msd_secret_free(secret);
	if (crypt != MAP_FAILED) {
		explicit_bzero(crypt, sizeof(*crypt));
		munlock(crypt, sizeof(*crypt));
		munmap(crypt, sizeof(*crypt));
	}
clear:
	explicit_bzero(current, sizeof(current));
	explicit_bzero(hash, sizeof(hash));
done:
	if (lock >= 0)
		close(lock);
	if (data >= 0)
		close(data);
	if (runtime >= 0)
		close(runtime);
	if (r)
		fputs(change ? "msd-auth: operation failed / 操作に失敗しました。\n" :
			"msd-auth: operation failed.\n", stderr);
	return r ? 1 : 0;
}
