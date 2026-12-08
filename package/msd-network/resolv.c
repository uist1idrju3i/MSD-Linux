#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef NETWORK_RUN
#define NETWORK_RUN "/run/msd-network"
#endif
#ifndef RESOLV_PATH
#define RESOLV_PATH "/run/resolv.conf"
#endif

static int interface_name(const char *name)
{
	if (!name || !isalnum((unsigned char)name[0]) || strlen(name) >= IFNAMSIZ)
		return 0;
	for (const char *p = name; *p; p++)
		if (!isalnum((unsigned char)*p) && *p != '_' && *p != '-' && *p != '.')
			return 0;
	return 1;
}

static int addresses(FILE *out, const char *value, const char *interface)
{
	if (!value)
		return 0;
	if (strlen(value) > 4096)
		return -1;
	char *copy = strdup(value), *save = NULL;
	int result = 0;
	if (!copy)
		return -1;
	for (char *s = strtok_r(copy, " \t", &save); s; s = strtok_r(NULL, " \t", &save)) {
		struct in6_addr address;
		char canonical[INET6_ADDRSTRLEN];
		int family = strchr(s, ':') ? AF_INET6 : AF_INET;
		char *scope = strchr(s, '%');
		if (scope)
			*scope++ = '\0';
		if (inet_pton(family, s, &address) != 1 ||
		    (scope && (family != AF_INET6 || !IN6_IS_ADDR_LINKLOCAL(&address) || strcmp(scope, interface))) ||
		    !inet_ntop(family, &address, canonical, sizeof(canonical))) {
			result = -1;
			break;
		}
		if (fprintf(out, "nameserver %s%s%s\n", canonical,
			    family == AF_INET6 && IN6_IS_ADDR_LINKLOCAL(&address) ? "%" : "",
			    family == AF_INET6 && IN6_IS_ADDR_LINKLOCAL(&address) ? interface : "") < 0) {
			result = -1;
			break;
		}
	}
	free(copy);
	return result;
}

static int record_name(const char *name)
{
	char interface[IFNAMSIZ];
	const char *suffix = strrchr(name, '.');
	if (!suffix || (strcmp(suffix, ".v4") && strcmp(suffix, ".v6") && strcmp(suffix, ".ra")) ||
	    (size_t)(suffix - name) >= sizeof(interface))
		return 0;
	memcpy(interface, name, suffix - name);
	interface[suffix - name] = '\0';
	return interface_name(interface);
}

static int publish(FILE *out, int fd, const char *temporary, const char *target)
{
	int result = fflush(out);
	if (!result && (fchmod(fd, 0644) || fsync(fd)))
		result = -1;
	if (fclose(out))
		result = -1;
	if (!result && rename(temporary, target))
		result = -1;
	if (result)
		unlink(temporary);
	return result;
}

static int number(const char *name, unsigned long long *value)
{
	const char *text = getenv(name);
	char *end;
	if (!text || !isdigit((unsigned char)*text))
		return -1;
	errno = 0;
	*value = strtoull(text, &end, 10);
	return errno || *end ? -1 : 0;
}

static int ra_addresses(FILE *out, const char *interface)
{
	for (char **entry = environ; *entry; entry++) {
		unsigned int router, option;
		unsigned long long acquired, now, lifetime;
		char name[80];
		int offset = 0;
		if (sscanf(*entry, "nd%u_rdnss%u_servers=%n", &router, &option, &offset) != 2 ||
		    !offset || !router || !option)
			continue;
		snprintf(name, sizeof(name), "nd%u_acquired", router);
		if (number(name, &acquired))
			continue;
		snprintf(name, sizeof(name), "nd%u_now", router);
		if (number(name, &now) || now < acquired)
			continue;
		snprintf(name, sizeof(name), "nd%u_rdnss%u_lifetime", router, option);
		if (number(name, &lifetime) || now - acquired >= lifetime)
			continue;
		if (addresses(out, *entry + offset, interface))
			return -1;
	}
	return 0;
}

int main(void)
{
	const char *interface = getenv("interface"), *reason = getenv("reason");
	char record[256], temporary[] = NETWORK_RUN "/resolver/.new-XXXXXX";
	char output[] = NETWORK_RUN "/resolv-XXXXXX";
	struct dirent **entries = NULL;
	int result = EXIT_FAILURE, count = 0, fd;
	FILE *out = NULL;
	if (!interface_name(interface) || !reason || strlen(reason) > 32)
		return EXIT_FAILURE;
	const char *source = NULL;
	int lease = 0;
	if (!strcmp(reason, "BOUND") || !strcmp(reason, "RENEW") ||
	    !strcmp(reason, "REBIND") || !strcmp(reason, "REBOOT") || !strcmp(reason, "INFORM")) {
		source = "v4";
		lease = 1;
	} else if (!strcmp(reason, "BOUND6") || !strcmp(reason, "RENEW6") ||
	    !strcmp(reason, "REBIND6") || !strcmp(reason, "REBOOT6") || !strcmp(reason, "INFORM6")) {
		source = "v6";
		lease = 1;
	} else if (!strcmp(reason, "ROUTERADVERT")) {
		source = "ra";
		lease = 1;
	} else if (!strcmp(reason, "EXPIRE") || !strcmp(reason, "RELEASE") ||
	    !strcmp(reason, "STOP") || !strcmp(reason, "FAIL") || !strcmp(reason, "IPV4LL")) {
		source = "v4";
	} else if (!strcmp(reason, "EXPIRE6") || !strcmp(reason, "RELEASE6") || !strcmp(reason, "STOP6")) {
		source = "v6";
	} else if (strcmp(reason, "NOCARRIER") && strcmp(reason, "DEPARTED") && strcmp(reason, "STOPPED")) {
		return EXIT_SUCCESS;
	}
	int lock = open(NETWORK_RUN "/resolver.lock", O_RDONLY | O_CREAT | O_NOFOLLOW, 0600);
	if (lock < 0 || flock(lock, LOCK_EX))
		return EXIT_FAILURE;
	if (!source) {
		const char *sources[] = {"v4", "v6", "ra"};
		for (int i = 0; i < 3; i++) {
			snprintf(record, sizeof(record), NETWORK_RUN "/resolver/%s.%s", interface, sources[i]);
			if (unlink(record) && errno != ENOENT)
				goto done;
		}
		goto merge;
	}
	snprintf(record, sizeof(record), NETWORK_RUN "/resolver/%s.%s", interface, source);
	fd = mkstemp(temporary);
	if (fd < 0 || !(out = fdopen(fd, "w"))) {
		if (fd >= 0)
			close(fd);
		goto done;
	}
	if (lease) {
		if (!strcmp(source, "v4") && addresses(out, getenv("new_domain_name_servers"), interface))
			goto done;
		if (!strcmp(source, "v6") && addresses(out, getenv("new_dhcp6_name_servers"), interface))
			goto done;
		if (!strcmp(source, "ra") && ra_addresses(out, interface))
			goto done;
	}
	if (publish(out, fd, temporary, record)) {
		out = NULL;
		goto done;
	}
	out = NULL;
merge:
	count = scandir(NETWORK_RUN "/resolver", &entries, NULL, alphasort);
	if (count < 0)
		goto done;
	fd = mkstemp(output);
	if (fd < 0 || !(out = fdopen(fd, "w"))) {
		if (fd >= 0)
			close(fd);
		goto done;
	}
	int servers = 0;
	char selected[3][128];
	for (int i = 0; i < count && servers < 3; i++) {
		char path[512], line[128];
		if (!record_name(entries[i]->d_name))
			continue;
		snprintf(path, sizeof(path), NETWORK_RUN "/resolver/%s", entries[i]->d_name);
		int input = open(path, O_RDONLY | O_NOFOLLOW);
		if (input < 0)
			goto done;
		FILE *in = fdopen(input, "r");
		if (!in) {
			close(input);
			goto done;
		}
		while (servers < 3 && fgets(line, sizeof(line), in)) {
			int duplicate = 0;
			for (int j = 0; j < servers; j++)
				if (!strcmp(selected[j], line))
					duplicate = 1;
			if (duplicate)
				continue;
			if (fputs(line, out) == EOF) {
				fclose(in);
				goto done;
			}
			strcpy(selected[servers++], line);
		}
		if (ferror(in)) {
			fclose(in);
			goto done;
		}
		fclose(in);
	}
	if (publish(out, fd, output, RESOLV_PATH)) {
		out = NULL;
		goto done;
	}
	out = NULL;
	result = EXIT_SUCCESS;
done:
	if (out)
		fclose(out);
	unlink(temporary);
	unlink(output);
	for (int i = 0; i < count; i++)
		free(entries[i]);
	free(entries);
	return result;
}
