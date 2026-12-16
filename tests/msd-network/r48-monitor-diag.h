static long long r48_milliseconds(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static void r48_log(const char *operation, int line, long result, int error, long long elapsed)
{
    int saved = errno;
    int fd = open("/run/hwsim/r48-monitor.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd >= 0) {
        dprintf(fd, "R48_MONITOR pid=%ld uptime_ms=%lld line=%d call=%s result=%ld errno=%d elapsed_ms=%lld\n",
                (long)getpid(), r48_milliseconds(), line, operation, result, error, elapsed);
        close(fd);
    }
    errno = saved;
}
static int r48_poll(struct pollfd *fds, nfds_t count, int timeout, int line)
{
    long long start = r48_milliseconds();
    int result = poll(fds, count, timeout), error = errno;
    if (timeout >= 100) r48_log("poll", line, result, error, r48_milliseconds() - start);
    errno = error;
    return result;
}
static pid_t r48_waitpid(pid_t pid, int *status, int options, int line)
{
    pid_t result = waitpid(pid, status, options);
    int error = errno;
    if (result) r48_log("waitpid", line, result, result > 0 ? *status : error, 0);
    errno = error;
    return result;
}
static int r48_kill(pid_t pid, int signal, int line)
{
    int result = kill(pid, signal), error = errno;
    r48_log(signal == SIGKILL ? "SIGKILL" : "kill", line, result, error, 0);
    errno = error;
    return result;
}
static int r48_connect(int fd, const struct sockaddr *address, socklen_t length, int line)
{
    int result = connect(fd, address, length), error = errno;
    if (!result || error != ENOENT) r48_log("connect", line, result, error, 0);
    errno = error;
    return result;
}
#define poll(fds, count, timeout) r48_poll((fds), (count), (timeout), __LINE__)
#define waitpid(pid, status, options) r48_waitpid((pid), (status), (options), __LINE__)
#define kill(pid, signal) r48_kill((pid), (signal), __LINE__)
#define connect(fd, address, length) r48_connect((fd), (address), (length), __LINE__)
