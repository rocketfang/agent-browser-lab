// Bounded, process-local allocator for an isolated compiler experiment on Apple Silicon.
// This translation unit is linked into a separate test compiler via Blood's
// c_sources option. It must never be a link input for the browser or its SDK.
#include <errno.h>
#include <fcntl.h>
#include <malloc/malloc.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

enum { PAGE_LOG = 14, UNIT = 1 << PAGE_LOG, MAX_ORDER = 16, NONE = -1 };
enum { IDLE, ACTIVE, AVAILABLE };
struct entry {
    int next, prev, order, state;
    size_t bytes;
};
static struct entry blocks[1u << MAX_ORDER];
static int heads[MAX_ORDER + 1];
static int max_order;
static unsigned char *window;
static size_t capacity, used, high, highest, count, overflow;
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;

static size_t span(int order) {
    return (size_t)UNIT << order;
}

static void insert_free(int i, int order) {
    int next = heads[order];
    blocks[i] = (struct entry){next, NONE, order, AVAILABLE, 0};
    if (next != NONE) blocks[next].prev = i;
    heads[order] = i;
}

static void take_free(int i) {
    struct entry x = blocks[i];
    if (x.state != AVAILABLE) _exit(91);
    if (x.prev != NONE) blocks[x.prev].next = x.next;
    else heads[x.order] = x.next;
    if (x.next != NONE) blocks[x.next].prev = x.prev;
    blocks[i].state = IDLE;
}

static int owns(const void *ptr) {
    return window != NULL && ((uintptr_t)ptr - (uintptr_t)window < capacity);
}

static int index_of(void *ptr) {
    uintptr_t diff = (uintptr_t)ptr - (uintptr_t)window;
    if (diff % UNIT || diff >= capacity) _exit(92);
    int i = (int)(diff / UNIT);
    if (blocks[i].state != ACTIVE) _exit(93);
    return i;
}

static void *reserve_extent(size_t n) {
    if (!window || n < UNIT - 128 || n > capacity) return NULL;
    int want = 0;
    while (span(want) < n) ++want;
    pthread_mutex_lock(&mutex);
    int at = want;
    while (at <= max_order && heads[at] == NONE) ++at;
    if (at > max_order) {
        ++overflow;
        pthread_mutex_unlock(&mutex);
        return NULL;
    }
    int i = heads[at];
    take_free(i);
    while (at > want) {
        --at;
        insert_free(i + (1 << at), at);
    }
    blocks[i] = (struct entry){NONE, NONE, want, ACTIVE, n};
    used += span(want);
    ++count;
    if (used > high) high = used;
    size_t begin = (size_t)i * UNIT;
    if (begin + n > highest) highest = begin + n;
    pthread_mutex_unlock(&mutex);
    return window + begin;
}

static void release_extent(void *ptr) {
    pthread_mutex_lock(&mutex);
    int i = index_of(ptr);
    int order = blocks[i].order;
    blocks[i].state = IDLE;
    used -= span(order);
    while (order < max_order) {
        int buddy = i ^ (1 << order);
        if (blocks[buddy].state != AVAILABLE || blocks[buddy].order != order) break;
        take_free(buddy);
        if (buddy < i) i = buddy;
        ++order;
    }
    insert_free(i, order);
    pthread_mutex_unlock(&mutex);
}

static malloc_zone_t *zone_for(void *ptr) {
    malloc_zone_t *zone = malloc_zone_from_ptr(ptr);
    if (!zone) _exit(94);
    return zone;
}

// The compiler's references to these C functions resolve at normal executable
// link time. System allocations, tiny buffers and overflow stay with libmalloc.
void *malloc(size_t n) {
    void *p = reserve_extent(n);
    return p ? p : malloc_zone_malloc(malloc_default_zone(), n);
}

void free(void *p) {
    if (!p) return;
    int before = errno;
    if (owns(p)) release_extent(p);
    else malloc_zone_free(zone_for(p), p);
    errno = before;
}

void *calloc(size_t n, size_t unit) {
    if (unit && n > SIZE_MAX / unit) { errno = ENOMEM; return NULL; }
    size_t length = n * unit;
    void *p = reserve_extent(length);
    return p ? memset(p, 0, length) : malloc_zone_calloc(malloc_default_zone(), n, unit);
}

int posix_memalign(void **out, size_t alignment, size_t n) {
    if (alignment < sizeof(void *) || (alignment & (alignment - 1))) return EINVAL;
    void *p = alignment <= UNIT ? reserve_extent(n) : NULL;
    if (!p) p = malloc_zone_memalign(malloc_default_zone(), alignment, n);
    if (!p) return ENOMEM;
    *out = p;
    return 0;
}

void *realloc(void *p, size_t n) {
    if (!p) return malloc(n);
    if (!n) {
        void *small = malloc(1);
        if (small) free(p);
        return small;
    }
    if (!owns(p)) {
        void *next = reserve_extent(n);
        if (!next) return malloc_zone_realloc(zone_for(p), p, n);
        size_t bytes = malloc_size(p);
        memcpy(next, p, bytes < n ? bytes : n);
        free(p);
        return next;
    }
    pthread_mutex_lock(&mutex);
    int i = index_of(p);
    size_t bytes = blocks[i].bytes;
    size_t limit = span(blocks[i].order);
    if (n <= limit && n > limit / 2) {
        blocks[i].bytes = n;
        size_t end = (size_t)i * UNIT + n;
        if (end > highest) highest = end;
        pthread_mutex_unlock(&mutex);
        return p;
    }
    pthread_mutex_unlock(&mutex);
    void *next = malloc(n);
    if (!next) return NULL;
    memcpy(next, p, bytes < n ? bytes : n);
    free(p);
    return next;
}

__attribute__((constructor)) static void configure_flesh_compiler_heap(void) {
    const char *text = getenv("FLESH_BUILD_MEMORY_FD");
    if (!text) return;
    char *end;
    long fd = strtol(text, &end, 10);
    struct stat st;
    if (!*text || *end || fd < 3 || fd > 65535 || fstat((int)fd, &st) ||
        !S_ISREG(st.st_mode) || st.st_uid != getuid() || st.st_nlink != 1 ||
        (st.st_mode & 0777) != 0600 || st.st_size < UNIT || st.st_size > (off_t)span(MAX_ORDER) ||
        (st.st_size & (st.st_size - 1)) != 0 || getpagesize() != UNIT) _exit(95);
    capacity = (size_t)st.st_size;
    while (span(max_order) < capacity) ++max_order;
    for (int i = 0; i <= MAX_ORDER; ++i) heads[i] = NONE;
    insert_free(0, max_order);
    void *mapping = mmap(NULL, capacity, PROT_READ | PROT_WRITE, MAP_SHARED, (int)fd, 0);
    if (mapping == MAP_FAILED || mapping == NULL) _exit(96);
    close((int)fd);
    unsetenv("FLESH_BUILD_MEMORY_FD");
    window = mapping;
    dprintf(STDERR_FILENO, "private compiler heap capacity=%zu\n", capacity);
}

// The process releases its own mapping on exit. No late destructor can see
// unmapped pointers. Only aggregate counters leave the compiler.
__attribute__((destructor)) static void report_flesh_compiler_heap(void) {
    if (!window) return;
    pthread_mutex_lock(&mutex);
    size_t c = count, h = high, last = highest, miss = overflow, active = used;
    pthread_mutex_unlock(&mutex);
    dprintf(STDERR_FILENO,
            "private compiler heap allocations=%zu peak=%zu extent=%zu fallback=%zu live=%zu\n",
            c, h, last, miss, active);
}
