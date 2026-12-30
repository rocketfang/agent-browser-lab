// Isolated test for the compiler-only pool. No web engine, no network.
#include "heap.c"
#include <assert.h>

static void *run(void *arg) {
    uintptr_t id = (uintptr_t)arg;
    void *(*volatile a)(size_t) = malloc;
    void *(*volatile r)(void *, size_t) = realloc;
    void (*volatile f)(void *) = free;
    for (size_t n = 1; n <= 80; ++n) {
        size_t sz = UNIT + (id * 991 + 1337 * n) % (UNIT * 4);
        unsigned char v = (unsigned char)(n + 17 * id);
        unsigned char *p = a(sz);
        assert(p && (uintptr_t)p % 16 == 0);
        memset(p, v, sz);
        p = r(p, sz * 2);
        assert(p && p[0] == v && p[sz - 1] == v);
        p = r(p, 19);
        assert(p && p[0] == v && p[18] == v);
        f(p);
    }
    return NULL;
}

int main(void) {
    assert(window && capacity == 8u * 1024 * 1024);
    void *(*volatile a)(size_t) = malloc;
    void *(*volatile z)(size_t,size_t) = calloc;
    void *(*volatile r)(void *,size_t) = realloc;
    void (*volatile f)(void *) = free;
    int (*volatile align)(void **,size_t,size_t) = posix_memalign;
    void *p = a(capacity);
    assert(owns(p));
    memset(p, 0xab, capacity);
    unsigned char *spill = a(3 * UNIT);
    assert(spill && !owns(spill));
    memset(spill, 0x31, 3 * UNIT);
    f(p);
    spill = r(spill, 8 * UNIT);
    assert(spill && owns(spill));
    for (size_t i = 0; i < 3 * UNIT; ++i) assert(spill[i] == 0x31);
    f(spill);
    unsigned char *clean = z(1, 4 * UNIT);
    assert(clean && owns(clean));
    for (size_t i = 0; i < 4 * UNIT; ++i) assert(clean[i] == 0);
    f(clean);
    assert(z(SIZE_MAX, 64) == NULL);
    p = NULL;
    assert(align(&p, 3, 2 * UNIT) == EINVAL && !p);
    assert(align(&p, 64, 2 * UNIT) == 0 && owns(p) && (uintptr_t)p % 64 == 0);
    f(p);
    assert(align(&p, 2 * UNIT, 2 * UNIT) == 0 && !owns(p) && (uintptr_t)p % (2 * UNIT) == 0);
    f(p);
    pthread_t tids[3];
    for (uintptr_t j = 0; j < 3; ++j) assert(pthread_create(tids+j,NULL,run,(void*)j) == 0);
    for (int j = 0; j < 3; ++j) assert(pthread_join(tids[j], NULL) == 0);
    assert(!used && heads[max_order] == 0 && high == capacity && overflow > 0 && count >= 480);
    assert(msync(window, capacity, MS_SYNC) == 0);
    unsigned char c;
    const char *probe = getenv("FLESH_HEAP_READ_FD");
    assert(probe);
    assert(pread(atoi(probe), &c, 1, (off_t)capacity - 1) == 1 && c == 0xab);
    puts("allocation, resizing, aligned and zero allocation, overflow, concurrency, merge and file data passed");
    return 0;
}
