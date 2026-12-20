#define _DEFAULT_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

static int64_t timestamp(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &now) != 0)
        return -1;
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int main(void)
{
    enum { BYTES = 64 * 1024 * 1024, REPEATS = 5 };
    long page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0)
        return 1;
    for (int i = 0; i < REPEATS; i++) {
        int64_t start = timestamp();
        volatile unsigned char *p = mmap(NULL, BYTES, PROT_READ | PROT_WRITE,
            MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (start < 0 || p == MAP_FAILED)
            return 1;
        for (size_t off = 0; off < BYTES; off += (size_t)page_size)
            p[off] = 1;
        int64_t touched = timestamp();
        if (touched < 0 || munmap((void *)p, BYTES) != 0)
            return 1;
        int64_t released = timestamp();
        if (released < 0 || touched < start || released < touched)
            return 1;
        printf("STAGE4_FREE_COST repeat=%d bytes=%d page_size=%ld map_touch_ns=%lld unmap_ns=%lld\n",
            i + 1, BYTES, page_size, (long long)(touched - start),
            (long long)(released - touched));
    }
    return 0;
}
