#ifndef MSD_WIFI_STORE_H
#define MSD_WIFI_STORE_H

#ifndef WIFI_DATA
#define WIFI_DATA "/data"
#endif
#define WIFI_SAVED "profile"
#define WIFI_TEMP "profile.tmp"

struct wifi_saved {
    unsigned char magic[8], ssid_length, password_length, ssid[32], password[64];
};

static int store_directory(int parent, const char *name, mode_t mode, bool create)
{
    bool made = false;
    if (create && mkdirat(parent, name, mode)) {
        if (errno != EEXIST) return -1;
    } else if (create) made = true;
    int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_NOATIME);
    struct stat st;
    if (fd < 0) return -1;
    if (fstat(fd, &st) || st.st_uid || st.st_gid ||
        (mode ? (st.st_mode & 07777) != mode : (st.st_mode & 0022) != 0) ||
        (made && (fsync(fd) || fsync(parent)))) {
        if (made) (void)syncfs(parent);
        close(fd); return -1;
    }
    return fd;
}

static int store_open(bool create)
{
    int fd = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOATIME);
    char path[] = WIFI_DATA;
    char *next = NULL;
    for (char *part = strtok_r(path, "/", &next); part && fd >= 0; part = strtok_r(NULL, "/", &next)) {
        int child = store_directory(fd, part, 0, false);
        close(fd); fd = child;
    }
    if (fd < 0) return -1;
    int etc = store_directory(fd, "etc", 0, false);
    close(fd);
    if (etc < 0) return -1;
    fd = store_directory(etc, "msd-network", 0700, create);
    close(etc);
    return fd;
}

static bool store_valid(const struct wifi_saved *saved)
{
    static const unsigned char magic[8] = {'M','S','D','W','I','F','I',1};
    if (memcmp(saved->magic, magic, sizeof(magic)) || !saved->ssid_length || saved->ssid_length > 32 ||
        saved->password_length < 8 || saved->password_length > 63) return false;
    for (size_t i = saved->ssid_length; i < sizeof(saved->ssid); i++) if (saved->ssid[i]) return false;
    for (size_t i = 0; i < sizeof(saved->password); i++) {
        if (i < saved->password_length) {
            if (saved->password[i] < 32 || saved->password[i] > 126) return false;
        } else if (saved->password[i]) return false;
    }
    return true;
}

static int store_read_at(int dir, struct wifi_saved *saved)
{
    int fd = openat(dir, WIFI_SAVED, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC | O_NOATIME);
    if (fd < 0) return errno == ENOENT ? 1 : -1;
    struct stat st;
    int result = -1;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid || st.st_gid ||
        (st.st_mode & 07777) != 0600 || st.st_nlink != 1 || st.st_size != sizeof(*saved)) goto done;
    size_t offset = 0;
    while (offset < sizeof(*saved)) {
        ssize_t count = read(fd, (char *)saved + offset, sizeof(*saved) - offset);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) goto done;
        offset += (size_t)count;
    }
    unsigned char extra;
    ssize_t count;
    do { count = read(fd, &extra, 1); } while (count < 0 && errno == EINTR);
    if (count == 0 && store_valid(saved)) result = 0;
done:
    close(fd);
    if (result) OPENSSL_cleanse(saved, sizeof(*saved));
    return result;
}

static int store_load(struct wifi_saved *saved)
{
    memset(saved, 0, sizeof(*saved));
    int dir = store_open(false);
    if (dir < 0) return errno == ENOENT ? 1 : -1;
    int result = store_read_at(dir, saved);
    close(dir);
    return result;
}

static void store_stage(int progress, unsigned int stage)
{
    if (progress >= 0) {
        ssize_t count = write(progress, &stage, sizeof(stage));
        (void)count;
    }
}

static int store_change(const struct wifi_saved *saved, bool remove_saved, int progress)
{
    int dir = store_open(true);
    if (dir < 0) return -1;
    int result = -1, fd = -1;
    bool renamed = false;
    struct wifi_saved previous = {0};
    int existing = remove_saved ? 1 : store_read_at(dir, &previous);
    if (existing < 0) goto done;
    store_stage(progress, 1);
    if (unlinkat(dir, WIFI_TEMP, 0) && errno != ENOENT) goto done;
    if (remove_saved) {
        if (unlinkat(dir, WIFI_SAVED, 0) && errno != ENOENT) goto done;
        renamed = true;
    } else {
        if (!store_valid(saved)) goto done;
        if (!existing && !CRYPTO_memcmp(saved, &previous, sizeof(previous))) {
            result = 0; goto done;
        }
        fd = openat(dir, WIFI_TEMP, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        if (fd < 0 || fchown(fd, 0, 0) || fchmod(fd, 0600)) goto done;
        size_t offset = 0;
        while (offset < sizeof(*saved)) {
            ssize_t count = write(fd, (const char *)saved + offset, sizeof(*saved) - offset);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) goto done;
            offset += (size_t)count;
        }
        store_stage(progress, 2);
        if (fsync(fd)) goto done;
        if (close(fd)) { fd = -1; goto done; }
        fd = -1;
        store_stage(progress, 3);
        if (renameat(dir, WIFI_TEMP, dir, WIFI_SAVED)) goto done;
        renamed = true;
    }
    store_stage(progress, 4);
    if (fsync(dir)) goto done;
    result = 0;
done:
    if (fd >= 0) close(fd);
    if (unlinkat(dir, WIFI_TEMP, 0) && errno != ENOENT) result = -1;
    store_stage(progress, 5);
    if (syncfs(dir)) result = -1;
    close(dir);
    OPENSSL_cleanse(&previous, sizeof(previous));
    return result && renamed ? -2 : result;
}

#endif
