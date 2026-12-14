#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include "../../package/msd-network/guard.h"
static int run(int argc, char **argv)
{
    (void)argc;
    char file[256];
    snprintf(file, sizeof(file), "%s/%s.worker", NETWORK_RUN, argv[1]);
    pid_t worker = fork();
    if (worker < 0) return 1;
    if (!worker) for (;;) pause();
    FILE *out = fopen(file, "w");
    if (!out) return 1;
    fprintf(out, "%ld\n", (long)worker);
    fclose(out);
    for (;;) pause();
}
int main(int argc, char **argv) { return guard_daemon(argc, argv, run); }
