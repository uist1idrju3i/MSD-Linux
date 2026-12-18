/* SPDX-License-Identifier: GPL-2.0-only */
#include "hook.h"

static void report(const char *text)
{
	int fd = open("/dev/ttyAMA1", O_WRONLY | O_NOCTTY | O_CLOEXEC);
	if (fd >= 0) {
		size_t length = strlen(text), offset = 0;
		while (offset < length) {
			ssize_t n = write(fd, text + offset, length - offset);
			if (n <= 0)
				_exit(120);
			offset += (size_t)n;
		}
		close(fd);
	} else {
		_exit(121);
	}
}

const char *msd_accept_selection(void)
{
	static bool loaded;
	static char selected[128] = "none";
	if (!loaded) {
		char command[4096], *save = NULL;
		FILE *file = fopen("/proc/cmdline", "r");
		if (!file || !fgets(command, sizeof(command), file))
			_exit(124);
		fclose(file);
		for (char *word = strtok_r(command, " \n", &save); word;
		     word = strtok_r(NULL, " \n", &save))
			if (!strncmp(word, "msd.accept=", 11))
				snprintf(selected, sizeof(selected), "%s", word + 11);
		loaded = true;
	}
	return selected;
}

static void grow_conflict(void)
{
	static int held;
	unsigned long long start, size;
	FILE *file = fopen("/sys/class/block/mmcblk0p7/start", "r");
	if (!file || fscanf(file, "%llu", &start) != 1)
		_exit(125);
	fclose(file);
	file = fopen("/sys/class/block/mmcblk0p7/size", "r");
	if (!file || fscanf(file, "%llu", &size) != 1 || size <= 8192)
		_exit(125);
	fclose(file);
	held = open("/dev/mmcblk0p7", O_RDONLY);
	if (held < 0)
		_exit(125);
	file = popen("sfdisk --no-reread --no-tell-kernel -N 7 /dev/mmcblk0 >/dev/null", "w");
	if (!file)
		_exit(125);
	fprintf(file, "start=%llu, size=%llu, type=83\n", start + 8192, size - 8192);
	if (pclose(file))
		_exit(125);
	report("MSD_ACCEPT_TABLE_CONFLICT\n");
}

int msd_accept_boundary(const char *name, bool after)
{
	static struct { char name[40]; unsigned count; } entries[32];
	size_t i;
	for (i = 0; i < 32; i++) {
		if (!entries[i].name[0]) {
			snprintf(entries[i].name, sizeof(entries[i].name), "%s", name);
			break;
		}
		if (!strcmp(entries[i].name, name))
			break;
	}
	if (i == 32)
		_exit(122);
	if (!after)
		entries[i].count++;
	char point[100], text[180];
	snprintf(point, sizeof(point), "%s.%s.%u", name,
		after ? "after" : "before", entries[i].count);
	snprintf(text, sizeof(text), "MSD_ACCEPT_EVENT %s\n", point);
	report(text);
	const char *selected = msd_accept_selection();
	if (!strncmp(selected, "sfdisk-", 7) && !strcmp(name, "grow") && after) {
		report("MSD_ACCEPT_DIAGNOSTIC_DONE\n");
		for (;;)
			pause();
	}
	if (!strcmp(selected, "grow-notify-failure") && !strcmp(name, "grow") && !after)
		grow_conflict();
	size_t n = strlen(point);
	if (strncmp(selected, point, n) || selected[n] != '.')
		return 0;
	snprintf(text, sizeof(text), "MSD_ACCEPT_HIT %s\n", selected);
	report(text);
	if (!strcmp(selected + n + 1, "stop")) {
		for (;;)
			pause();
	}
	return !strcmp(selected + n + 1, "fail") ? -EIO : -EINVAL;
}

void msd_accept_classification(int r, int state)
{
	char text[160];
	const char *name = r < 0 ? "invalid" :
		state == 0 ? "empty" : state == 1 ? "pending" : "ready";
	snprintf(text, sizeof(text),
		"MSD_ACCEPT_STATE %s result=%d mapper=%d\n",
		name, r, access("/dev/mapper/msd-data", F_OK) == 0);
	report(text);
}

void msd_accept_auth(int result, unsigned slots)
{
	static unsigned failures;
	if (result != -EPERM)
		return;
	char text[128];
	snprintf(text, sizeof(text), "MSD_ACCEPT_AUTH failures=%u slots=%u\n",
		++failures, slots);
	report(text);
}

const char *msd_accept_command(const char *phase)
{
	if (!strcmp(phase, "Growing data partition")) return "grow";
	if (!strcmp(phase, "Creating Btrfs filesystem")) return "mkfs";
	if (!strcmp(phase, "Mounting data filesystem")) return "mount";
	if (!strcmp(phase, "Creating data directories")) return "directory";
	if (!strcmp(phase, "Initializing version floor")) return "version-floor";
	if (!strcmp(phase, "Synchronizing data filesystem")) return "sync";
	_exit(123);
}
