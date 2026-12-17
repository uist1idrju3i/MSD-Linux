static long long t75_now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static void t75_note(const char *operation, int result, int error, long long start)
{
    int saved = errno;
    int fd = open("/run/hwsim/t75-wifi.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd >= 0) {
        dprintf(fd, "T75_WIFI pid=%ld uptime_ms=%lld call=%s result=%d errno=%d elapsed_ms=%lld\n",
                (long)getpid(), t75_now(), operation, result, error, t75_now() - start);
        close(fd);
    }
    errno = saved;
}
