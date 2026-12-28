/* Experiment 2b: Apple Silicon 128-byte vs x86 64-byte false sharing microbenchmark.
 *
 * Measures concurrent atomic counter increment latency across strides of
 * 8 B, 64 B (x86 alignas(64) — STILL same cache line on M3 Max!), 128 B
 * (Apple Silicon exact hw.cachelinesize), and 256 B across 2, 4, and 8 threads.
 */
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_THREADS 8

typedef struct {
    _Atomic uint64_t *slot;
    uint64_t iters;
    _Atomic int *go;
    _Atomic int *ready;
    int total_threads;
} WorkerArg;

static void *worker_fn(void *arg) {
    WorkerArg *w = (WorkerArg *)arg;
    atomic_fetch_add_explicit(w->ready, 1, memory_order_release);
    while (atomic_load_explicit(w->go, memory_order_acquire) == 0) {
        /* spin until all threads are ready */
    }
    _Atomic uint64_t *slot = w->slot;
    uint64_t iters = w->iters;
    for (uint64_t i = 0; i < iters; i++) {
        atomic_fetch_add_explicit(slot, 1, memory_order_relaxed);
    }
    return NULL;
}

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static double bench_stride(int nthreads, size_t stride_bytes, uint64_t iters, uint64_t *sum_out) {
    /* Allocate page-aligned buffer large enough for MAX_THREADS * 512 bytes. */
    void *raw = NULL;
    if (posix_memalign(&raw, 4096, 4096) != 0 || !raw) {
        fprintf(stderr, "posix_memalign failed\n");
        exit(1);
    }
    memset(raw, 0, 4096);

    pthread_t tids[MAX_THREADS];
    WorkerArg args[MAX_THREADS];
    _Atomic int go = 0;
    _Atomic int ready = 0;

    for (int t = 0; t < nthreads; t++) {
        uint8_t *ptr = (uint8_t *)raw + (size_t)t * stride_bytes;
        args[t].slot = (_Atomic uint64_t *)ptr;
        args[t].iters = iters;
        args[t].go = &go;
        args[t].ready = &ready;
        args[t].total_threads = nthreads;
        if (pthread_create(&tids[t], NULL, worker_fn, &args[t]) != 0) {
            fprintf(stderr, "pthread_create failed\n");
            exit(1);
        }
    }

    while (atomic_load_explicit(&ready, memory_order_acquire) < nthreads) {
        /* wait for workers to start */
    }
    uint64_t t0 = now_ns();
    atomic_store_explicit(&go, 1, memory_order_release);

    for (int t = 0; t < nthreads; t++) {
        pthread_join(tids[t], NULL);
    }
    uint64_t dt_ns = now_ns() - t0;

    uint64_t total = 0;
    for (int t = 0; t < nthreads; t++) {
        uint8_t *ptr = (uint8_t *)raw + (size_t)t * stride_bytes;
        total += atomic_load_explicit((_Atomic uint64_t *)ptr, memory_order_relaxed);
    }
    *sum_out = total;
    free(raw);
    return (double)dt_ns / 1e6;
}

static int cmp_double(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da > db) - (da < db);
}

int main(int argc, char **argv) {
    uint64_t iters = 15000000ULL;
    if (argc >= 2) {
        iters = (uint64_t)strtoull(argv[1], NULL, 10);
    }
    const int thread_counts[] = {2, 4, 8};
    const size_t strides[] = {8, 64, 128, 256};
    const int reps = 5;

    printf("threads\tstride_bytes\titers_per_thread\tmedian_ms\tns_per_op\ttotal_ops\n");
    for (size_t ti = 0; ti < sizeof(thread_counts) / sizeof(thread_counts[0]); ti++) {
        int nt = thread_counts[ti];
        for (size_t si = 0; si < sizeof(strides) / sizeof(strides[0]); si++) {
            size_t st = strides[si];
            double times[5];
            uint64_t sum_out = 0;
            /* 1 warmup */
            bench_stride(nt, st, iters / 10, &sum_out);
            for (int r = 0; r < reps; r++) {
                times[r] = bench_stride(nt, st, iters, &sum_out);
                if (sum_out != (uint64_t)nt * iters) {
                    fprintf(stderr, "counter mismatch: %llu != %llu\n",
                            (unsigned long long)sum_out,
                            (unsigned long long)((uint64_t)nt * iters));
                    return 1;
                }
            }
            qsort(times, (size_t)reps, sizeof(double), cmp_double);
            double med_ms = times[reps / 2];
            double ns_per_op = (med_ms * 1e6) / (double)iters;
            printf("%d\t%zu\t%llu\t%.3f\t%.3f\t%llu\n",
                   nt,
                   st,
                   (unsigned long long)iters,
                   med_ms,
                   ns_per_op,
                   (unsigned long long)sum_out);
        }
    }
    return 0;
}
