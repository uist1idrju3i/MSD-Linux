#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <openssl/evp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef ANCHOR_BASELINE
#define ANCHOR_BASELINE "/etc/unbound/root.key"
#define ANCHOR_PARENT "/run/msd-dns"
#define ANCHOR_DATA_PARENT "/data"
#define ANCHOR_RUN "/run/msd-dns/anchor"
#define ANCHOR_DATA "/data/msd-dns"
#define ANCHOR_ROOT_UID 0
#define ANCHOR_DNS_UID 205
#define ANCHOR_DNS_GID 205
#define ANCHOR_RAM_FS 0x01021994
#endif

enum { LIMIT = 65536, MAX_KEYS = 64 };
struct snapshot {
	char raw[LIMIT + 1];
	size_t length, keys;
	char key[MAX_KEYS][160];
	unsigned char ds[MAX_KEYS][32];
	unsigned ds_id[MAX_KEYS];
	int revoked, matched;
};

static int checkpoint, saving;
static int skip(void);

static _Noreturn void die(const char *message)
{
	fprintf(stderr, "DNS trust anchor: %s / DNS信頼点の処理に失敗しました\n", message);
	if (checkpoint && !saving)
		exit(skip());
	exit(EXIT_FAILURE);
}

static int skip(void)
{
	puts("Skipping DNS checkpoint; existing checkpoint unchanged / DNS信頼点の保存を省略します。既存checkpointは変更しません");
	return 0;
}

static unsigned long number(const char *text, unsigned long maximum)
{
	char *end;
	if (!isdigit((unsigned char)*text))
		die("invalid number");
	errno = 0;
	unsigned long value = strtoul(text, &end, 10);
	if (errno || *end || value > maximum)
		die("invalid number");
	return value;
}

static void digest(const unsigned char *data, size_t length, unsigned char out[32])
{
	unsigned size;
	if (!EVP_Digest(data, length, out, &size, EVP_sha256(), NULL) || size != 32)
		die("digest");
}

static void hex(const unsigned char *data, char out[65])
{
	for (unsigned i = 0; i < 32; i++)
		snprintf(out + i * 2, 3, "%02X", data[i]);
}

static unsigned long annotation(char *comments, const char *name, unsigned long maximum)
{
	char *p = strstr(comments, name);
	if (!p || strstr(p + strlen(name), name))
		die("missing or duplicate key state");
	p += strlen(name);
	char token[32];
	size_t n = strspn(p, "0123456789");
	if (!n || n >= sizeof(token) || (p[n] && !isspace((unsigned char)p[n])))
		die("invalid key state");
	memcpy(token, p, n);
	token[n] = 0;
	return number(token, maximum);
}

static int compare(const void *a, const void *b) { return strcmp(a, b); }

static void parse(struct snapshot *s, const struct snapshot *baseline, int seed)
{
	char copy[LIMIT + 1];
	memcpy(copy, s->raw, s->length + 1);
	char *save, *line = strtok_r(copy, "\n", &save);
	int header = 0;
	for (; line; line = strtok_r(NULL, "\n", &save)) {
		while (isspace((unsigned char)*line)) line++;
		if (!strncmp(line, ";;id:", 5)) {
			if (header++ || strcmp(line, ";;id: . 1")) die("non-root anchor");
		}
		if (!strcmp(line, ";;REVOKED")) s->revoked = 1;
		if (!*line || *line == ';') continue;
		char *comments = strchr(line, ';');
		if (comments) *comments++ = 0;
		char *tokens[12], *part, *words;
		unsigned count = 0;
		for (part = strtok_r(line, " \t\r", &words); part; part = strtok_r(NULL, " \t\r", &words)) {
			if (count == 12) die("long record");
			tokens[count++] = part;
		}
		if (count < 7 || strcmp(tokens[0], ".") || s->keys == MAX_KEYS) die("invalid root record");
		unsigned pos = 1;
		if (isdigit((unsigned char)*tokens[pos])) number(tokens[pos++], UINT32_MAX);
		if (strcmp(tokens[pos++], "IN")) die("invalid class");
		const char *type = tokens[pos++];
		unsigned char wire[8192] = {0}, hash[32], ds[32];
		unsigned ds_id;
		size_t length;
		if (!strcmp(type, "DNSKEY")) {
			if (count != pos + 4) die("invalid DNSKEY");
			unsigned flags = number(tokens[pos], 65535);
			unsigned protocol = number(tokens[pos + 1], 255), algorithm = number(tokens[pos + 2], 255);
			if ((flags != 257 && flags != 385) || protocol != 3 || !algorithm) die("invalid KSK");
			wire[1] = flags >> 8; wire[2] = flags; wire[3] = protocol; wire[4] = algorithm;
			char *encoded = tokens[pos + 3];
			size_t n = strlen(encoded);
			if (!n || n % 4 || n > 8000 || strspn(encoded, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=") != n)
				die("invalid DNSKEY encoding");
			int decoded = EVP_DecodeBlock(wire + 5, (unsigned char *)encoded, (int)n);
			if (decoded <= 0) die("invalid DNSKEY encoding");
			length = 5 + (size_t)decoded - (encoded[n - 1] == '=') - (encoded[n - 2] == '=');
			if (length <= 5) die("empty DNSKEY");
			digest(wire, length, hash);
			wire[2] &= ~128;
			digest(wire, length, ds);
			unsigned sum = 0;
			for (size_t i = 1; i < length; i++) sum += ((i - 1) & 1) ? wire[i] : (unsigned)wire[i] << 8;
			sum += (sum >> 16) & 65535;
			ds_id = ((sum & 65535) << 8) | algorithm;
		} else if (!strcmp(type, "DS")) {
			if (count != pos + 4) die("invalid DS");
			unsigned tag = number(tokens[pos], 65535), algorithm = number(tokens[pos + 1], 255);
			ds_id = (tag << 8) | algorithm;
			if (number(tokens[pos + 2], 255) != 2 || strlen(tokens[pos + 3]) != 64) die("invalid DS digest");
			for (unsigned i = 0; i < 32; i++) {
				char pair[3] = { tokens[pos + 3][2*i], tokens[pos + 3][2*i+1], 0 };
				if (!isxdigit((unsigned char)pair[0]) || !isxdigit((unsigned char)pair[1])) die("invalid DS encoding");
				ds[i] = (unsigned char)strtoul(pair, NULL, 16);
			}
			wire[1] = tag >> 8; wire[2] = tag; wire[3] = algorithm; wire[4] = 2;
			memcpy(wire + 5, ds, 32);
			digest(wire, 37, hash);
		} else die("unexpected record type");
		unsigned long state = 2, pending = 0, changed = 0;
		if (!seed) {
			if (!header || !comments) die("missing autotrust state");
			state = annotation(comments, "state=", 5);
			pending = annotation(comments, "count=", 250);
			changed = annotation(comments, "lastchange=", UINT32_MAX);
		}
		char encoded_hash[65];
		hex(hash, encoded_hash);
		snprintf(s->key[s->keys], sizeof(s->key[0]), "%s:%s:%lu:%lu:%lu", type, encoded_hash, state, pending, changed);
		memcpy(s->ds[s->keys], ds, 32);
		s->ds_id[s->keys] = ds_id;
		if (baseline)
			for (size_t i = 0; i < baseline->keys; i++)
				if (ds_id == baseline->ds_id[i] && !memcmp(ds, baseline->ds[i], 32)) s->matched = 1;
		s->keys++;
	}
	if (!s->keys || (!seed && !s->matched)) die("missing baseline KSK");
	qsort(s->key, s->keys, sizeof(s->key[0]), compare);
	for (size_t i = 1; i < s->keys; i++)
		if (!strncmp(s->key[i - 1], s->key[i], !strncmp(s->key[i], "DS:", 3) ? 67 : 71)) die("duplicate key");
}

static int valid(struct snapshot *s, const struct snapshot *baseline)
{
	pid_t child = fork();
	if (child < 0) die("validation fork");
	if (!child) { checkpoint = 0; parse(s, baseline, 0); _exit(0); }
	int status;
	while (waitpid(child, &status, 0) < 0) if (errno != EINTR) die("validation wait");
	if (!WIFEXITED(status) || WEXITSTATUS(status)) return 0;
	parse(s, baseline, 0);
	return 1;
}

static int directory(const char *path, uid_t owner, mode_t mode)
{
	int fd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	struct stat st;
	if (fd < 0) return -1;
	if (fstat(fd, &st) || st.st_uid != owner || (st.st_mode & 07777) != mode) {
		close(fd); errno = EPERM; return -1;
	}
	return fd;
}

static int read_snapshot(int dir, const char *name, uid_t owner, struct snapshot *s)
{
	int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_NOATIME | O_CLOEXEC);
	if (fd < 0) return -1;
	struct stat st;
	if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid != owner || (st.st_mode & 07777) != 0600 ||
	    st.st_size <= 0 || st.st_size > LIMIT || st.st_nlink != 1) {
		close(fd); errno = EINVAL; return -1;
	}
	ssize_t n = read(fd, s->raw, LIMIT + 1);
	close(fd);
	if (n != st.st_size || memchr(s->raw, 0, (size_t)n) || s->raw[n - 1] != '\n') { errno = EINVAL; return -1; }
	s->length = (size_t)n;
	s->raw[n] = 0;
	return 0;
}

static void replace(int dir, const struct snapshot *s, uid_t owner, gid_t group, int persistent)
{
	char name[64];
	snprintf(name, sizeof(name), ".root.key.%ld", (long)getpid());
	int fd = openat(dir, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0) die("temporary file");
	size_t offset = 0;
	while (offset < s->length) {
		ssize_t n = write(fd, s->raw + offset, s->length - offset);
		if (n < 0 && errno == EINTR) continue;
		if (n <= 0) { unlinkat(dir, name, 0); die("write"); }
		offset += (size_t)n;
	}
	if (fchown(fd, owner, group) || (persistent && fsync(fd)) || close(fd) ||
	    renameat(dir, name, dir, "root.key") || (persistent && fsync(dir))) {
		unlinkat(dir, name, 0); die("atomic replacement");
	}
}

int main(int argc, char **argv)
{
	if (getuid() != ANCHOR_ROOT_UID || geteuid() != ANCHOR_ROOT_UID || argc != 2 ||
	    (strcmp(argv[1], "init") && strcmp(argv[1], "checkpoint"))) return 2;
	checkpoint = !strcmp(argv[1], "checkpoint");
	umask(077);
	int parent = open(ANCHOR_PARENT, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	if (parent < 0 && errno == ENOENT && !strcmp(argv[1], "checkpoint")) return skip();
	struct stat parent_stat;
	struct statfs ram_fs;
	if (parent < 0 || fstat(parent, &parent_stat) || parent_stat.st_uid != ANCHOR_ROOT_UID ||
	    (parent_stat.st_mode & 022) || fstatfs(parent, &ram_fs) ||
	    (ANCHOR_RAM_FS && ram_fs.f_type != ANCHOR_RAM_FS)) die("runtime parent");
	int lock = openat(parent, "anchor.lock", O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (lock < 0 || fstat(lock, &parent_stat) || !S_ISREG(parent_stat.st_mode) ||
	    parent_stat.st_uid != ANCHOR_ROOT_UID || (parent_stat.st_mode & 07777) != 0600 ||
	    parent_stat.st_nlink != 1 || flock(lock, LOCK_EX | (checkpoint ? LOCK_NB : 0))) die("runtime lock");
	static struct snapshot baseline, current, saved;
	int base = open(ANCHOR_BASELINE, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	struct stat st;
	if (base < 0 || fstat(base, &st) || st.st_uid != ANCHOR_ROOT_UID || !S_ISREG(st.st_mode) ||
	    (st.st_mode & 022) || st.st_size <= 0 || st.st_size > LIMIT) die("baseline ownership");
	ssize_t n = read(base, baseline.raw, LIMIT);
	close(base);
	if (n != st.st_size || memchr(baseline.raw, 0, (size_t)n)) die("baseline read");
	baseline.length = (size_t)n;
	parse(&baseline, NULL, 1);
	int data = directory(ANCHOR_DATA, ANCHOR_ROOT_UID, 0700);
	int missing = data < 0 && errno == ENOENT;
	int bad = data < 0 && !missing;
	if (data >= 0 && read_snapshot(data, "root.key", ANCHOR_ROOT_UID, &saved)) {
		if (errno != ENOENT) bad = 1;
		else missing = 1;
	}
	if (!missing && !bad && !valid(&saved, &baseline)) bad = 1;
	if (!strcmp(argv[1], "init")) {
		if (bad) fputs("Invalid DNS checkpoint retained; using baseline / 不正なDNS保存状態を保持し基準鍵を使います\n", stderr);
		if (mkdir(ANCHOR_RUN, 0700) && errno != EEXIST) die("runtime directory");
		struct stat runtime;
		if (lstat(ANCHOR_RUN, &runtime) || !S_ISDIR(runtime.st_mode) ||
		    (runtime.st_uid != ANCHOR_ROOT_UID && runtime.st_uid != ANCHOR_DNS_UID) ||
		    (runtime.st_mode & 07777) != 0700 || chown(ANCHOR_RUN, ANCHOR_DNS_UID, ANCHOR_DNS_GID)) die("runtime ownership");
		int run = directory(ANCHOR_RUN, ANCHOR_DNS_UID, 0700);
		if (run < 0) die("runtime directory");
		if (!read_snapshot(run, "root.key", ANCHOR_DNS_UID, &current) &&
		    ((current.length == baseline.length && !memcmp(current.raw, baseline.raw, current.length)) ||
		     valid(&current, &baseline))) {
			puts("DNS_ANCHOR_SEED=ram");
			return 0;
		}
		replace(run, missing || bad ? &baseline : &saved, ANCHOR_DNS_UID, ANCHOR_DNS_GID, 0);
		close(run);
		puts(missing || bad ? "DNS_ANCHOR_SEED=baseline" : "DNS_ANCHOR_SEED=checkpoint");
		return 0;
	}
	if (bad) return skip();
	int run = directory(ANCHOR_RUN, ANCHOR_DNS_UID, 0700);
	if (run < 0 || read_snapshot(run, "root.key", ANCHOR_DNS_UID, &current)) return skip();
	if (current.length == baseline.length && !memcmp(current.raw, baseline.raw, current.length)) return skip();
	if (!valid(&current, &baseline)) return skip();
	if (!missing && current.keys == saved.keys && current.revoked == saved.revoked &&
	    !memcmp(current.key, saved.key, current.keys * sizeof(current.key[0]))) return 0;
	if (data >= 0 && flock(data, LOCK_EX | LOCK_NB)) return skip();
	saving = 1;
	puts("Saving DNS trust anchor: 0%; do not interrupt / DNS信頼点を保存中: 0%; 中断不可");
	fflush(stdout);
	if (missing && data < 0) {
		if (mkdir(ANCHOR_DATA, 0700)) die("checkpoint directory creation");
		data = directory(ANCHOR_DATA, ANCHOR_ROOT_UID, 0700);
		if (data < 0) die("checkpoint directory ownership");
		int data_parent = open(ANCHOR_DATA_PARENT, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
		if (data_parent < 0 || fsync(data_parent) || close(data_parent)) die("checkpoint parent sync");
		if (flock(data, LOCK_EX | LOCK_NB)) die("checkpoint lock");
	}
	replace(data, &current, ANCHOR_ROOT_UID, getegid(), 1);
	puts("Saving DNS trust anchor: 100%; complete / DNS信頼点を保存しました: 100%");
	return 0;
}
