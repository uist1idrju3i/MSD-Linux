#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static long long now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) exit(1);
    return (long long)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

int main(void)
{
    const char *names[] = {"original", "staged", "candidate"};
    for (int round = 0; round <= 5; round++) {
        for (int j = 0; j < 3; j++) {
            int index = round % 2 ? 2 - j : j;
            char path[128], id[64];
            snprintf(path, sizeof(path), "/run/hwsim/r52-%s", names[index]);
            snprintf(id, sizeof(id), "%d-%s", round, names[index]);
            long long start = now();
            pid_t child = fork();
            if (child < 0) return 1;
            if (!child) {
                if (setpgid(0, 0) || setenv("R52_ID", id, 1)) _exit(127);
                execl(path, path, "check", (char *)NULL);
                _exit(127);
            }
            (void)setpgid(child, child);
            int status = 0, timed_out = 0;
            struct rusage usage = {0};
            for (;;) {
                pid_t result = wait4(child, &status, WNOHANG, &usage);
                if (result == child) break;
                if (result < 0 && errno != EINTR) return 1;
                if (now() - start > 15000000) {
                    timed_out = 1;
                    (void)kill(-child, SIGKILL);
                    while (wait4(child, &status, 0, &usage) < 0) if (errno != EINTR) return 1;
                    break;
                }
                struct timespec pause = {.tv_nsec = 1000000};
                nanosleep(&pause, NULL);
            }
            long long cpu = (long long)(usage.ru_utime.tv_sec + usage.ru_stime.tv_sec) * 1000000 +
                usage.ru_utime.tv_usec + usage.ru_stime.tv_usec;
            printf("R52_CHECK id=%s backend=%s round=%d status=%d censored=%d elapsed_us=%lld cpu_us=%lld\n",
                   id, names[index], round, status, timed_out, now() - start, cpu);
            fflush(stdout);
            if (status || timed_out) return 1;
        }
    }
    return 0;
}
