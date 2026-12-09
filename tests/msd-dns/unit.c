#define main launcher_main
#include "../../package/msd-dns/launch.c"
#undef main

int main(int argc, char **argv)
{
	if (argc == 4 && !strcmp(argv[1], "profile-text")) {
		char text[1024];
		unsigned profile = (unsigned)atoi(argv[2]);
		size_t size = strtoul(argv[3], NULL, 10);
		if (profile >= PROFILE_COUNT || size > sizeof(text))
			return 2;
		format_profile(text, size, profile);
		fputs(text, stdout);
		return 0;
	}
	if (argc == 3 && !strcmp(argv[1], "check-path"))
		return protected_path(argv[2], 0) ? 0 : 1;
	if (argc == 2 && !strcmp(argv[1], "profiles")) {
		for (unsigned i = 0; i < PROFILE_COUNT; i++)
			printf("%s %u %s %s %s %s\n", profiles[i].name, profiles[i].port,
			       profiles[i].addresses[0], profiles[i].addresses[1],
			       profiles[i].addresses[2], profiles[i].addresses[3]);
		return 0;
	}
	if (argc == 2 && !strcmp(argv[1], "tamper")) {
		drop_privileges(0);
		const char *paths[] = {"/run/msd-dns/forward.conf", "/run/msd-dns/injected"};
		for (unsigned i = 0; i < 2; i++) {
			int fd = open(paths[i], O_WRONLY | O_CREAT | O_TRUNC, 0644);
			if (fd >= 0 || errno != EACCES)
				return 1;
		}
		puts("DNS_FAILOVER_PROFILE_TAMPER_DENIED=1");
		return 0;
	}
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
	enum probe_result result = reachable(ctx, &profile, argv[2]);
	int ok = result == HEALTHY;
	SSL_CTX_free(ctx);
	printf("DOT_RESULT=%d\n", result);
	printf("DOT_PROBE=%d\n", ok);
	return ok ? 0 : 1;
}
