#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

static int is_path(int fd, const char *suffix)
{
    char name[64], path[512];
    snprintf(name, sizeof(name), "/proc/self/fd/%d", fd);
    ssize_t size = readlink(name, path, sizeof(path) - 1);
    if (size < 0) return 0;
    path[size] = 0;
    return !strcmp(path, suffix);
}

static void boundary(const char *stage)
{
    char requested[64] = {0};
    int fd = open("/run/hwsim/cut", O_RDONLY | O_CLOEXEC);
    if (fd < 0) return;
    ssize_t size = read(fd, requested, sizeof(requested) - 1);
    close(fd);
    if (size <= 0 || strcmp(requested, stage)) return;
    fd = open("/run/hwsim/cut-reached", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0) _exit(121);
    if (syscall(SYS_write, fd, stage, strlen(stage)) != (long)strlen(stage)) _exit(122);
    close(fd);
    for (;;) pause();
}

int openat(int dir, const char *path, int flags, ...)
{
    int (*original)(int, const char *, int, ...) = dlsym(RTLD_NEXT, "openat");
    int fd = original(dir, path, flags, 0600);
    if (fd >= 0 && (flags & O_CREAT) && is_path(fd, "/data/etc/msd-network/profile.tmp")) boundary("temp");
    return fd;
}

int openat64(int dir, const char *path, int flags, ...)
{
    int (*original)(int, const char *, int, ...) = dlsym(RTLD_NEXT, "openat64");
    int fd = original(dir, path, flags, 0600);
    if (fd >= 0 && (flags & O_CREAT) && is_path(fd, "/data/etc/msd-network/profile.tmp")) boundary("temp");
    return fd;
}

ssize_t write(int fd, const void *buffer, size_t count)
{
    ssize_t (*original)(int, const void *, size_t) = dlsym(RTLD_NEXT, "write");
    int temporary = is_path(fd, "/data/etc/msd-network/profile.tmp");
    ssize_t result = original(fd, buffer, temporary && count > 1 ? count / 2 : count);
    if (temporary && result > 0) boundary("write");
    return result;
}

int fsync(int fd)
{
    int (*original)(int) = dlsym(RTLD_NEXT, "fsync");
    int result = original(fd);
    if (!result && is_path(fd, "/data/etc/msd-network/profile.tmp")) boundary("file-fsync");
    if (!result && is_path(fd, "/data/etc/msd-network")) boundary("directory-fsync");
    return result;
}

int renameat(int olddir, const char *old, int newdir, const char *new)
{
    int (*original)(int, const char *, int, const char *) = dlsym(RTLD_NEXT, "renameat");
    int result = original(olddir, old, newdir, new);
    if (!result && !strcmp(old, "profile.tmp") && !strcmp(new, "profile") &&
        is_path(newdir, "/data/etc/msd-network")) boundary("rename");
    return result;
}

int syncfs(int fd)
{
    int (*original)(int) = dlsym(RTLD_NEXT, "syncfs");
    int result = original(fd);
    if (!result && is_path(fd, "/data/etc/msd-network")) boundary("syncfs");
    return result;
}
