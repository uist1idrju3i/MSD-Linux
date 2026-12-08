#define main network_launcher_main
#include "../../package/msd-network/launch.c"
#undef main

int main(int argc, char **argv)
{
	if (argc == 2) {
		runtime_limits();
		execl(argv[0], argv[0], argv[1], "writer", NULL);
		fail("log writer exec");
	}
	if (argc != 3)
		return 1;
	int fd = open(argv[1], O_WRONLY | O_CREAT | O_APPEND, 0600);
	if (fd < 0)
		fail("test log");
	char buffer[4096] = {0};
	for (int i = 0; i < 32; i++) {
		if (write(fd, buffer, sizeof(buffer)) < 0) {
			if (errno != EFBIG)
				return 1;
			puts("LOG_LIMIT_SURVIVED_EXEC_AND_EFBIG=1");
			return 0;
		}
	}
	return 1;
}
