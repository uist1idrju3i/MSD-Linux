/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include "auth-state.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>

bool msd_auth_hash_valid(const char *hash)
{
	if (!hash || strlen(hash) != MSD_AUTH_HASH_LENGTH ||
	    strncmp(hash, "$y$j9T$", 7) || hash[29] != '$')
		return false;
	for (size_t i = 7; i < MSD_AUTH_HASH_LENGTH; i++) {
		unsigned char c = (unsigned char)hash[i];
		if (i != 29 && c != '.' && c != '/' &&
		    !(c >= '0' && c <= '9') && !(c >= 'A' && c <= 'Z') &&
		    !(c >= 'a' && c <= 'z'))
			return false;
	}
	return true;
}

static int directory(int parent, const char *name, mode_t mode, bool create)
{
	bool created = false;
	if (create) {
		if (mkdirat(parent, name, mode) == 0) {
			created = true;
		} else if (errno != EEXIST) {
			return -errno;
		}
	}
	int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
	if (fd < 0)
		return -errno;
	struct stat st;
	int error = 0;
	if (created && (fchown(fd, 0, 0) || fchmod(fd, mode) || fsync(fd)))
		error = -errno;
	else if (fstat(fd, &st))
		error = -errno;
	else if (st.st_uid || st.st_gid || (st.st_mode & 0022))
		error = -EPERM;
	if (!error && create && fsync(parent))
		error = -errno;
	if (error) {
		close(fd);
		return error;
	}
	return fd;
}

static int auth_directory(int data_fd, bool create)
{
	struct stat st;
	if (fstat(data_fd, &st))
		return -errno;
	if (!S_ISDIR(st.st_mode) || st.st_uid || st.st_gid || (st.st_mode & 0022))
		return -EPERM;
	int etc = directory(data_fd, "etc", 0755, create);
	if (etc < 0)
		return etc;
	int auth = directory(etc, "msd-auth", 0700, create);
	close(etc);
	return auth;
}

static int missing_or_invalid(int error)
{
	if (error == -ENOENT)
		return MSD_AUTH_MISSING;
	if (error == -ELOOP || error == -ENOTDIR || error == -EPERM)
		return MSD_AUTH_INVALID;
	return error;
}

int msd_auth_load(int data_fd, char hash[MSD_AUTH_HASH_SIZE])
{
	memset(hash, 0, MSD_AUTH_HASH_SIZE);
	int auth = auth_directory(data_fd, false);
	if (auth < 0)
		return missing_or_invalid(auth);
	int fd = openat(auth, "muromi.hash", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
	int error = fd < 0 ? -errno : 0;
	close(auth);
	if (error)
		return missing_or_invalid(error);
	struct stat st;
	char text[MSD_AUTH_HASH_SIZE + 1] = {0};
	int result = MSD_AUTH_INVALID;
	if (fstat(fd, &st)) {
		result = -errno;
		goto done;
	}
	if (!S_ISREG(st.st_mode) || st.st_uid || st.st_gid || st.st_nlink != 1 ||
	    (st.st_mode & 07777) != 0600 ||
	    (st.st_size != MSD_AUTH_HASH_LENGTH && st.st_size != MSD_AUTH_HASH_LENGTH + 1))
		goto done;
	size_t used = 0;
	for (;;) {
		ssize_t n = read(fd, text + used, sizeof(text) - 1 - used);
		if (n < 0) {
			if (errno == EINTR)
				continue;
			result = -errno;
			goto done;
		}
		if (!n)
			break;
		used += (size_t)n;
		if (used == sizeof(text) - 1)
			break;
	}
	if (used == MSD_AUTH_HASH_LENGTH + 1 && text[used - 1] == '\n')
		text[--used] = '\0';
	if (used == MSD_AUTH_HASH_LENGTH && msd_auth_hash_valid(text)) {
		memcpy(hash, text, MSD_AUTH_HASH_SIZE);
		result = MSD_AUTH_VALID;
	}
done:
	explicit_bzero(text, sizeof(text));
	close(fd);
	return result;
}

static int write_all(int fd, const char *text, size_t size)
{
	while (size) {
		ssize_t n = write(fd, text, size);
		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			return n < 0 ? -errno : -EIO;
		text += n;
		size -= (size_t)n;
	}
	return 0;
}

int msd_auth_store(int data_fd, const char *hash)
{
	if (!msd_auth_hash_valid(hash))
		return -EINVAL;
	int auth = auth_directory(data_fd, true);
	if (auth < 0)
		return auth;
	unsigned char random[16];
	char name[64] = ".muromi.hash.";
	int result = 0;
	if (getrandom(random, sizeof(random), 0) != (ssize_t)sizeof(random)) {
		result = -EIO;
		goto done;
	}
	for (size_t i = 0; i < sizeof(random); i++)
		snprintf(name + 13 + i * 2, 3, "%02x", random[i]);
	int fd = openat(auth, name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
	if (fd < 0) {
		result = -errno;
		goto done;
	}
	if (fchown(fd, 0, 0) || fchmod(fd, 0600))
		result = -errno;
	if (!result)
		result = write_all(fd, hash, MSD_AUTH_HASH_LENGTH);
	if (!result)
		result = write_all(fd, "\n", 1);
	if (!result && fsync(fd))
		result = -errno;
	if (close(fd) && !result)
		result = -errno;
	if (!result && renameat(auth, name, auth, "muromi.hash"))
		result = -errno;
	if (!result && fsync(auth))
		result = -errno;
	if (result)
		unlinkat(auth, name, 0);
	if (!result) {
		char verified[MSD_AUTH_HASH_SIZE];
		int state = msd_auth_load(data_fd, verified);
		if (state != MSD_AUTH_VALID || strcmp(verified, hash))
			result = state < 0 ? state : -EIO;
		explicit_bzero(verified, sizeof(verified));
	}
done:
	close(auth);
	return result;
}

int msd_auth_compose(int readonly_fd, int temporary_fd, const char *hash)
{
	if (hash && !msd_auth_hash_valid(hash))
		return -EINVAL;
	int copied = dup(readonly_fd);
	if (copied < 0)
		return -errno;
	FILE *source = fdopen(copied, "r");
	if (!source) {
		int error = -errno;
		close(copied);
		return error;
	}
	char *line = NULL;
	size_t size = 0;
	ssize_t length;
	unsigned root = 0, muromi = 0;
	int result = 0;
	while ((length = getline(&line, &size, source)) >= 0) {
		if (length > 4096 || (size_t)length != strlen(line) || line[length - 1] != '\n') {
			result = -EINVAL;
			break;
		}
		unsigned fields = 0;
		for (char *p = line; *p; p++)
			fields += *p == ':';
		if (fields != 8) {
			result = -EINVAL;
			break;
		}
		if (!strncmp(line, "root:", 5))
			root++;
		if (!strncmp(line, "muromi:", 7)) {
			muromi++;
			char *end = strchr(line + 7, ':');
			if (!end) {
				result = -EINVAL;
				break;
			}
			if (hash) {
				if ((result = write_all(temporary_fd, "muromi:", 7)) ||
				    (result = write_all(temporary_fd, hash, strlen(hash))) ||
				    (result = write_all(temporary_fd, end, strlen(end))))
					break;
				continue;
			}
		}
		if ((result = write_all(temporary_fd, line, (size_t)length)))
			break;
	}
	if (!result && ferror(source))
		result = -EIO;
	if (!result && (root != 1 || muromi != 1))
		result = -EINVAL;
	free(line);
	fclose(source);
	return result;
}
