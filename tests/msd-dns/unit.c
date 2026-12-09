#define main launcher_main
#include "../../package/msd-dns/launch.c"
#undef main

int main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "paths")) {
		if (!protected_path("/etc", 1) || protected_path("/etc", 0) ||
		    protected_path("/nonexistent-dns-state", 0) || ram_directory("/proc"))
			return 1;
		status_message(STDOUT_FILENO, 0);
		return 0;
	}
	if (argc != 4)
		return 2;
	struct profile profile = {.name = argv[1], .port = (unsigned short)atoi(argv[3])};
	SSL_CTX *ctx = tls_context();
	int ok = reachable(ctx, &profile, argv[2]);
	SSL_CTX_free(ctx);
	printf("DOT_PROBE=%d\n", ok);
	return ok ? 0 : 1;
}
