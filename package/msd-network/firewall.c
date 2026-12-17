#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <nftables/libnftables.h>
#include "firewall-policy.h"

#ifndef FIREWALL_RUN
#define FIREWALL_RUN "/run/msd-firewall"
#endif
#ifndef FIREWALL_RULES
#define FIREWALL_RULES "/etc/nftables.conf"
#endif
#ifndef FIREWALL_TIMEOUT
#define FIREWALL_TIMEOUT 10
#endif

static void stop(int number)
{
    (void)number;
    _exit(1);
}

static int evaluate(int load)
{
    alarm(FIREWALL_TIMEOUT);
    struct nft_ctx *ctx = nft_ctx_new(NFT_CTX_DEFAULT);
    if (!ctx) { alarm(0); return 1; }
    int failed = nft_ctx_buffer_output(ctx) || nft_ctx_buffer_error(ctx);
    nft_ctx_output_set_flags(ctx, NFT_CTX_OUTPUT_STATELESS);
    if (!failed) failed = load ? nft_run_cmd_from_filename(ctx, FIREWALL_RULES) :
        nft_run_cmd_from_buffer(ctx, "list ruleset");
    if (!failed && !load) {
        const char *output = nft_ctx_get_output_buffer(ctx);
        char *text = output ? strdup(output) : NULL;
        failed = !text || firewall_policy(text);
        free(text);
    }
    nft_ctx_free(ctx);
    alarm(0);
    return !!failed;
}

static int marker(const char *path)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    return fd < 0 || close(fd) ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "check") && strcmp(argv[1], "load"))) return 1;
    struct sigaction action = {.sa_handler = stop};
    sigset_t signals;
    if (sigemptyset(&action.sa_mask) || sigemptyset(&signals)) return 1;
    const int numbers[] = {SIGALRM, SIGHUP, SIGINT, SIGTERM};
    for (size_t i = 0; i < sizeof(numbers) / sizeof(numbers[0]); i++)
        if (sigaction(numbers[i], &action, NULL) || sigaddset(&signals, numbers[i])) return 1;
    if (sigprocmask(SIG_UNBLOCK, &signals, NULL)) return 1;
    umask(077);
    if (!strcmp(argv[1], "load")) {
        if ((mkdir(FIREWALL_RUN, 0700) && errno != EEXIST) || chmod(FIREWALL_RUN, 0700) ||
            (unlink(FIREWALL_RUN "/ready") && errno != ENOENT) ||
            marker(FIREWALL_RUN "/blocked") || evaluate(1) || evaluate(0) ||
            marker(FIREWALL_RUN "/ready.new") ||
            rename(FIREWALL_RUN "/ready.new", FIREWALL_RUN "/ready") ||
            unlink(FIREWALL_RUN "/blocked")) return 1;
        return 0;
    }
    struct stat st;
    if (stat(FIREWALL_RUN "/ready", &st) || !S_ISREG(st.st_mode) ||
        !stat(FIREWALL_RUN "/blocked", &st) || errno != ENOENT) return 1;
    return evaluate(0);
}
