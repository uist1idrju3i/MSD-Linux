#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "nftables/libnftables.h"

struct nft_ctx { char output[65536]; };

static int mode(const char *name)
{
    return getenv("MODE") && !strcmp(getenv("MODE"), name);
}

static void hang(const char *name)
{
    if (mode(name)) for (;;) pause();
}

struct nft_ctx *nft_ctx_new(unsigned flags)
{
    (void)flags;
    hang("hang-init");
    return mode("ctx-fail") ? NULL : calloc(1, sizeof(struct nft_ctx));
}

void nft_ctx_free(struct nft_ctx *ctx)
{
    hang("hang-free");
    free(ctx);
}

int nft_ctx_buffer_output(struct nft_ctx *ctx)
{
    (void)ctx;
    return mode("output-fail") ? -1 : 0;
}

int nft_ctx_buffer_error(struct nft_ctx *ctx)
{
    (void)ctx;
    return mode("error-fail") ? -1 : 0;
}

void nft_ctx_output_set_flags(struct nft_ctx *ctx, unsigned flags)
{
    (void)ctx;
    if (flags != NFT_CTX_OUTPUT_STATELESS) _exit(2);
}

int nft_run_cmd_from_filename(struct nft_ctx *ctx, const char *filename)
{
    (void)ctx;
    FILE *log = fopen(getenv("CALLS"), "a");
    if (!log) return -1;
    fprintf(log, "-f %s\n", filename);
    fclose(log);
    hang("hang-load");
    return mode("load-fail") ? -1 : 0;
}

int nft_run_cmd_from_buffer(struct nft_ctx *ctx, const char *command)
{
    if (strcmp(command, "list ruleset")) return -1;
    FILE *log = fopen(getenv("CALLS"), "a");
    if (!log) return -1;
    fputs("-s list ruleset\n", log);
    fclose(log);
    hang("hang-list");
    FILE *input = fopen(getenv("CURRENT_RULES"), "r");
    if (!input) return -1;
    size_t n = fread(ctx->output, 1, sizeof(ctx->output) - 1, input);
    int failed = ferror(input) || !feof(input);
    fclose(input);
    ctx->output[n] = 0;
    return failed || mode("list-fail") ? -1 : 0;
}

const char *nft_ctx_get_output_buffer(struct nft_ctx *ctx)
{
    if (mode("null-output")) return NULL;
    if (mode("empty-output")) return "";
    return ctx->output;
}
