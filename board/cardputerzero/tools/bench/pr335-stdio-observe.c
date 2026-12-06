#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>

static ssize_t previous_write;
static int previous_errno;

ssize_t write(int fd, const void *buffer, size_t count)
{
    static ssize_t (*next)(int, const void *, size_t);
    if (!next)
        next = dlsym(RTLD_NEXT, "write");
    ssize_t result = next(fd, buffer, count);
    if (fd == 2 && count == 4096) {
        previous_write = result;
        previous_errno = errno;
    }
    return result;
}

int fputs(const char *text, FILE *stream)
{
    static int (*next)(const char *, FILE *);
    if (!next)
        next = dlsym(RTLD_NEXT, "fputs");
    int result = next(text, stream);
    int saved = errno;
    if (!strcmp(text, "write warning\n")) {
        int fd = open(getenv("PR335_STDIO_LOG"), O_WRONLY | O_CREAT | O_APPEND, 0600);
        if (fd >= 0) {
            dprintf(fd, "pid=%ld previous_write=%ld previous_errno=%d fputs=%d errno=%d ferror=%d\n",
                    (long)getpid(), (long)previous_write, previous_errno,
                    result, saved, ferror(stream));
            close(fd);
        }
    }
    errno = saved;
    return result;
}
