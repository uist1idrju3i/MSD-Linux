#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>
#include "../../package/msd-network/guard-sandbox.h"

int main(int argc, char **argv)
{
    if (argc != 3 || (strcmp(argv[1], "confined") && strcmp(argv[1], "unconfined")))
        return 2;
    bool confined = !strcmp(argv[1], "confined");
    int inherited = open(argv[2], O_RDONLY | O_DIRECTORY);
    if (inherited < 0 || dup2(inherited, 20) != 20)
        return 1;
    if (inherited != 20)
        close(inherited);
    if (confined && syscall(SYS_close_range, 4U, ~0U, 0))
        return 1;
    int descriptor = fcntl(20, F_GETFD) < 0 ? errno : 0;
    if (confined && guard_restrict_paths(false)) {
        perror("guard_restrict_paths");
        return errno == EOPNOTSUPP || errno == ENOSYS ? 77 : 1;
    }
    int fd = open(NETWORK_RUN "/worker.pid", O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0 || close(fd) || unlink(NETWORK_RUN "/worker.pid"))
        return 1;
    if (chdir(argv[2]))
        return 1;
    int expected = confined ? EACCES : 0;
    DIR *dir = opendir(".");
    int listed = dir ? 0 : errno;
    if (dir) closedir(dir);
    fd = open("known", O_RDONLY);
    int read_error = fd >= 0 ? 0 : errno;
    if (fd >= 0) close(fd);
    fd = open("known", O_WRONLY | O_TRUNC);
    int write_error = fd >= 0 ? 0 : errno;
    if (fd >= 0) close(fd);
    int renamed = rename("known", "moved") ? errno : 0;
    int linked = link(confined ? "known" : "moved", "linked") ? errno : 0;
    printf("GUARD uid=%u fd=%d list=%d read=%d write=%d rename=%d link=%d\n",
           (unsigned)getuid(), descriptor, listed, read_error, write_error, renamed, linked);
    return descriptor != (confined ? EBADF : 0) ||
        listed != expected || read_error != expected || write_error != expected ||
        renamed != expected || linked != expected;
}
