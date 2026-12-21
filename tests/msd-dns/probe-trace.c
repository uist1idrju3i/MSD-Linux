#define main dns_launcher_main
#include "../../package/msd-dns/launch.c"
#undef main

int main(int argc, char **argv)
{
	if (argc != 5)
		return 2;
	const struct profile profile = {.name = argv[1], .port = atoi(argv[3])};
	SSL_CTX *ctx = tls_context();
	pid_t child = fork();
	if (child < 0)
		return 1;
	if (child) {
		int status;
		return waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status);
	}
	if (syscall(SYS_close_range, 4U, UINT_MAX, 0))
		return 1;
	drop_privileges(0);
	if (dns_landlock(NULL, 0))
		isolation_failure();
	if (!strcmp(argv[4], "filtered") && dns_probe_seccomp())
		isolation_failure();
	unsigned char result = reachable(ctx, &profile, argv[2]);
	_exit(write(3, &result, 1) == 1 ? 0 : 127);
}
