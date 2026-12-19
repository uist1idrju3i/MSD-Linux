#define _GNU_SOURCE
#include <errno.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { SAMPLES = 10000, PERIOD_NS = 1000000, SECOND_NS = 1000000000,
       PRESSURE_BYTES = 64 * 1024 * 1024 };
static int64_t observations[SAMPLES];

static void check(int result, const char *operation)
{
    if (result < 0) {
        perror(operation);
        exit(1);
    }
}

static int order(const void *a, const void *b)
{
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return (x > y) - (x < y);
}

static void advance(struct timespec *time, long nanoseconds)
{
    time->tv_nsec += nanoseconds;
    if (time->tv_nsec >= SECOND_NS) {
        time->tv_nsec -= SECOND_NS;
        ++time->tv_sec;
    }
}

static int64_t elapsed_ns(const struct timespec *target, const struct timespec *now)
{
    return (int64_t)(now->tv_sec - target->tv_sec) * SECOND_NS
           + now->tv_nsec - target->tv_nsec;
}

static int64_t skip_expired(struct timespec *target, const struct timespec *now)
{
    int64_t late = elapsed_ns(target, now);
    if (late < 0)
        return 0;
    *target = *now;
    advance(target, PERIOD_NS - late % PERIOD_NS);
    return 1 + late / PERIOD_NS;
}

int main(void)
{
    cpu_set_t cpus;
    CPU_ZERO(&cpus);
    CPU_SET(0, &cpus);
    check(sched_setaffinity(0, sizeof(cpus), &cpus), "sched_setaffinity");
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0)
        return 1;
    int ready[2];
    check(pipe(ready), "pipe");
    pid_t load = fork();
    check(load, "fork");
    if (load == 0) {
        close(ready[0]);
        unsigned long iterations = 0;
        for (;;) {
            volatile unsigned char *buffer = mmap(NULL, PRESSURE_BYTES,
                PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (buffer == MAP_FAILED)
                check(-1, "mmap");
            for (size_t i = 0; i < PRESSURE_BYTES; i += (size_t)page)
                buffer[i] = 1;
            check(munmap((void *)buffer, PRESSURE_BYTES), "munmap");
            if (++iterations == 1 && write(ready[1], "1", 1) != 1)
                check(-1, "write");
        }
    }
    close(ready[1]);
    char marker;
    if (read(ready[0], &marker, 1) != 1) {
        waitpid(load, NULL, 0);
        return 1;
    }
    int status = 0;
    struct sched_param priority = { .sched_priority = 80 };
    if (mlockall(MCL_CURRENT | MCL_FUTURE) < 0 ||
        sched_setscheduler(0, SCHED_FIFO, &priority) < 0) {
        perror("RT setup");
        goto fail;
    }
    struct timespec target, now;
    if (clock_gettime(CLOCK_MONOTONIC, &target) < 0)
        goto fail;
    int64_t overruns = 0;
    advance(&target, PERIOD_NS);
    for (size_t i = 0; i < SAMPLES; ++i) {
        for (;;) {
            if (clock_gettime(CLOCK_MONOTONIC, &now) < 0)
                goto fail;
            int64_t skipped = skip_expired(&target, &now);
            if (skipped) {
                overruns += skipped;
                continue;
            }
            int error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &target, NULL);
            if (!error)
                break;
            if (error != EINTR)
                goto fail;
        }
        if (clock_gettime(CLOCK_MONOTONIC, &now) < 0 ||
            waitpid(load, &status, WNOHANG) != 0)
            goto fail;
        observations[i] = elapsed_ns(&target, &now);
        advance(&target, PERIOD_NS);
        overruns += skip_expired(&target, &now);
    }
    if (kill(load, SIGTERM) || waitpid(load, &status, 0) != load ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGTERM)
        return 1;
    qsort(observations, SAMPLES, sizeof(observations[0]), order);
    printf("STAGE4_RT samples=%d min_ns=%lld median_ns=%lld p99_ns=%lld max_ns=%lld overruns=%lld\n",
           SAMPLES, (long long)observations[0], (long long)observations[SAMPLES / 2],
           (long long)observations[SAMPLES * 99 / 100 - 1],
           (long long)observations[SAMPLES - 1], (long long)overruns);
    return 0;

fail:
    kill(load, SIGTERM);
    waitpid(load, NULL, 0);
    return 1;
}
