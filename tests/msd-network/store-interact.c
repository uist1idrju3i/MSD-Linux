#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <pty.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc != 3 || (strcmp(argv[1], "save") && strcmp(argv[1], "forget")) ||
        (strcmp(argv[2], "y") && strcmp(argv[2], "n"))) return 2;
    int master;
    pid_t child = forkpty(&master, NULL, NULL, NULL);
    if (child < 0) return 2;
    if (!child) {
        if (!strcmp(argv[1], "forget")) execl("/usr/sbin/msd-wifi", "msd-wifi", "forget", "--saved", (char *)NULL);
        else execl("/usr/sbin/msd-wifi", "msd-wifi", "save", (char *)NULL);
        _exit(127);
    }
    char output[65536] = {0};
    size_t length = 0;
    int sent = 0, status = 0;
    for (;;) {
        struct pollfd waiting = {.fd = master, .events = POLLIN};
        int ready = poll(&waiting, 1, 120000);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) { kill(child, SIGKILL); break; }
        ssize_t count = read(master, output + length, sizeof(output) - length - 1);
        if (count <= 0) break;
        if (fwrite(output + length, 1, count, stdout) != (size_t)count || fflush(stdout)) {
            kill(child, SIGKILL);
            break;
        }
        length += count;
        if (!sent && strstr(output, "Confirm [y/N]")) {
            if (write(master, argv[2], 1) != 1 || write(master, "\n", 1) != 1) break;
            sent = 1;
        }
        if (length == sizeof(output) - 1) { kill(child, SIGKILL); break; }
    }
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return 2;
    close(master);
    return sent && WIFEXITED(status) && WEXITSTATUS(status) == (!strcmp(argv[2], "y") ? 0 : 1) ? 0 : 1;
}
