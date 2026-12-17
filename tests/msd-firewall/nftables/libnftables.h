#include <stdio.h>
struct nft_ctx;
#define NFT_CTX_DEFAULT 0
#define NFT_CTX_OUTPUT_STATELESS 4
struct nft_ctx *nft_ctx_new(unsigned flags);
void nft_ctx_free(struct nft_ctx *ctx);
int nft_ctx_buffer_output(struct nft_ctx *ctx);
int nft_ctx_buffer_error(struct nft_ctx *ctx);
void nft_ctx_output_set_flags(struct nft_ctx *ctx, unsigned flags);
int nft_run_cmd_from_filename(struct nft_ctx *ctx, const char *filename);
int nft_run_cmd_from_buffer(struct nft_ctx *ctx, const char *command);
const char *nft_ctx_get_output_buffer(struct nft_ctx *ctx);
