#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static char selected[32];

__attribute__((constructor)) static void configure(void)
{
    const char *fault = getenv("STORE_FAULT");
    if (fault && strlen(fault) < sizeof(selected)) strcpy(selected, fault);
}

static int match(const char *mode)
{
    return !strcmp(selected, mode);
}

int fstat(int fd, struct stat *st)
{
    int (*real)(int, struct stat *) = dlsym(RTLD_NEXT, "fstat");
    int result = real(fd, st);
    if (!result && ((S_ISREG(st->st_mode) && match("owner-file")) ||
                    (S_ISDIR(st->st_mode) && match("owner-dir")))) st->st_uid = st->st_gid = 202;
    return result;
}

ssize_t write(int fd, const void *data, size_t size)
{
    ssize_t (*real)(int, const void *, size_t) = dlsym(RTLD_NEXT, "write");
    struct stat st;
    static int interrupted;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode)) {
        if (match("eintr") && !interrupted++) { errno = EINTR; return -1; }
        if (match("enospc")) { errno = ENOSPC; return -1; }
        if (match("eio")) { errno = EIO; return -1; }
        if (match("short") && size > 1) size = 1;
    }
    return real(fd, data, size);
}

int fsync(int fd)
{
    int (*real)(int) = dlsym(RTLD_NEXT, "fsync");
    struct stat st;
    if (!fstat(fd, &st) && ((S_ISREG(st.st_mode) && match("file-fsync")) ||
        (S_ISDIR(st.st_mode) && match("dir-fsync")))) { errno = EIO; return -1; }
    return real(fd);
}

int renameat(int from, const char *old, int to, const char *new)
{
    int (*real)(int, const char *, int, const char *) = dlsym(RTLD_NEXT, "renameat");
    if (match("rename")) { errno = EIO; return -1; }
    return real(from, old, to, new);
}

int syncfs(int fd)
{
    int (*real)(int) = dlsym(RTLD_NEXT, "syncfs");
    if (match("syncfs")) { errno = EIO; return -1; }
    return real(fd);
}
