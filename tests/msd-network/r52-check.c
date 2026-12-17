#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <nftables/libnftables.h>
#include "r52-policy.h"

static void note(const char *phase, int status)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return;
    int fd = open("/run/hwsim/r52-stage.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd < 0) return;
    dprintf(fd, "R52_STAGE id=%s pid=%ld phase=%s status=%d uptime_us=%lld\n",
            getenv("R52_ID") ? getenv("R52_ID") : "monitor", (long)getpid(), phase, status,
            (long long)ts.tv_sec * 1000000 + ts.tv_nsec / 1000);
    close(fd);
}

int main(int argc, char **argv)
{
    if (argc != 2) return 1;
    if (!strcmp(argv[1], "load")) {
        execl("/run/hwsim/r52-original", "msd-firewall", "load", (char *)NULL);
        return 1;
    }
    int dump = !strcmp(argv[1], "dump");
    if (!dump && strcmp(argv[1], "check")) return 1;
    note("entry", 0);
    struct stat st;
    if (!dump && (stat("/run/msd-firewall/ready", &st) || !S_ISREG(st.st_mode) ||
        !stat("/run/msd-firewall/blocked", &st) || errno != ENOENT)) return 1;
    struct nft_ctx *ctx = nft_ctx_new(NFT_CTX_DEFAULT);
    if (!ctx) return 1;
    int failed = nft_ctx_buffer_output(ctx) || nft_ctx_buffer_error(ctx);
    nft_ctx_output_set_flags(ctx, NFT_CTX_OUTPUT_STATELESS);
    note("init", failed);
    if (!failed) failed = nft_run_cmd_from_buffer(ctx, "list ruleset");
    note("nft", failed);
    if (!failed) {
        const char *output = nft_ctx_get_output_buffer(ctx);
        char *text = output ? strdup(output) : NULL;
        failed = !text || r52_policy(text);
        if (dump && output) fputs(output, stdout);
        free(text);
    }
    note("policy", failed);
    nft_ctx_free(ctx);
    note("cleanup", failed);
    return !!failed;
}
