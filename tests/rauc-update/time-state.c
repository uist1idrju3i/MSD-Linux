#define _GNU_SOURCE
#define main state_main
#include "../../package/msd-time/state.c"
#undef main
#include <sys/wait.h>

static const char *scenario;
static int published;

int __real_fstat(int fd, struct stat *info);
int __wrap_fstat(int fd, struct stat *info)
{
	int result = __real_fstat(fd, info);
	if (!result)
		info->st_uid = ((!strcmp(scenario, "forged") && S_ISREG(info->st_mode)) ||
			(!strcmp(scenario, "forged-directory") && S_ISDIR(info->st_mode))) ? 1000 : 0;
	return result;
}

int __wrap_clock_gettime(clockid_t clock, struct timespec *now)
{
	if (clock != CLOCK_BOOTTIME)
		abort();
	now->tv_sec = 1000;
	now->tv_nsec = 0;
	if (published && !strcmp(scenario, "stale"))
		now->tv_sec += 4;
	if (published && !strcmp(scenario, "future"))
		now->tv_sec--;
	return 0;
}

int main(int argc, char **argv)
{
	if (argc != 2)
		return 2;
	scenario = argv[1];
	mkdir(MSD_TIME_DIR, 0755);
	char path[PATH_MAX];
	snprintf(path, sizeof(path), "%s/sync-state", MSD_TIME_DIR);
	unlink(path);
	if (!strcmp(scenario, "missing"))
		return state_main();
	int fd = open(path, O_CREAT | O_EXCL | O_RDWR, 0600);
	if (fd < 0 || dup2(fd, MSD_TIME_STATE_FD) < 0)
		return 2;
	close(fd);
	unsigned leap = !strcmp(scenario, "unsynced") ? 3 :
		!strcmp(scenario, "leap-add") ? 1 : !strcmp(scenario, "leap-delete") ? 2 : 0;
	msd_time_publish(leap, !strcmp(scenario, "stratum-zero") ? 0 : 2,
		!strcmp(scenario, "no-peer") ? 0 : 42, strcmp(scenario, "plain-peer") != 0);
	if (!strcmp(scenario, "dead")) {
		pid_t child = fork();
		if (!child) {
			msd_time_publish(0, 2, 42, 1);
			_exit(0);
		}
		if (child < 0 || waitpid(child, NULL, 0) != child)
			return 2;
	}
	if (!strcmp(scenario, "writable"))
		chmod(path, 0666);
	if (!strcmp(scenario, "truncated"))
		ftruncate(MSD_TIME_STATE_FD, 20);
	if (!strcmp(scenario, "empty"))
		ftruncate(MSD_TIME_STATE_FD, 0);
	if (!strcmp(scenario, "malformed")) {
		lseek(MSD_TIME_STATE_FD, 0, SEEK_SET);
		if (write(MSD_TIME_STATE_FD, "X", 1) != 1)
			return 2;
	}
	if (!strcmp(scenario, "uncommitted")) {
		lseek(MSD_TIME_STATE_FD, 0, SEEK_SET);
		if (write(MSD_TIME_STATE_FD, "", 1) != 1)
			return 2;
	}
	if (!strcmp(scenario, "symlink")) {
		unlink(path);
		if (symlink("/dev/null", path))
			return 2;
	}
	published = 1;
	return state_main();
}
