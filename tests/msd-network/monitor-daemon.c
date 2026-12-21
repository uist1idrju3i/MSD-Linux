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
struct if_nameindex *if_nameindex(void)
{
    static struct if_nameindex names[] = {{1, "lo"}, {2, "wlan0"}, {3, "eth0"}, {4, "veth0"}, {0, NULL}};
    return names;
}
void if_freenameindex(struct if_nameindex *names) { (void)names; }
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
static int confine(bool dhcp)
{
    (void)dhcp;
    return access(NETWORK_RUN "/fail-guard", F_OK) == 0;
}
int main(int argc, char **argv) { return guard_daemon(argc, argv, run, confine); }
