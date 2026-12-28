/* Experiment 1 fair C reference benchmark (Apple Clang -O3 -mcpu=apple-m3).
 *
 * Implements sum, dot, and tightloop (heapsort + 16x sliding window + checksum)
 * with identical xorshift64* inputs to Kova (`bench/stage4_bench`) and Rust.
 * Uses a compiler barrier around the 60-pass SIMD loops so Clang executes all
 * 60 passes honestly (matching Rust `black_box` and Kova).
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

__attribute__((noinline))
static uint32_t sum_c(const uint32_t *xs, size_t n) {
    uint32_t acc = 0;
    for (size_t i = 0; i < n; i++) {
        acc += xs[i];
    }
    return acc;
}

__attribute__((noinline))
static uint32_t dot_c(const uint32_t *a, const uint32_t *b, size_t n) {
    uint32_t acc = 0;
    for (size_t i = 0; i < n; i++) {
        acc += a[i] * b[i];
    }
    return acc;
}

__attribute__((noinline))
static void sift_down_c(uint64_t *a, size_t start, size_t end) {
    size_t root = start;
    size_t half = end / 2;
    while (root < half) {
        size_t left = root * 2 + 1;
        size_t swap = root;
        if (a[swap] < a[left]) {
            swap = left;
        }
        size_t right = left + 1;
        if (right < end && a[swap] < a[right]) {
            swap = right;
        }
        if (swap == root) {
            break;
        }
        uint64_t tmp = a[root];
        a[root] = a[swap];
        a[swap] = tmp;
        root = swap;
    }
}

__attribute__((noinline))
static void heapsort_c(uint64_t *a, size_t n) {
    if (n < 2) {
        return;
    }
    size_t start = n / 2;
    while (start > 0) {
        start--;
        sift_down_c(a, start, n);
    }
    size_t end = n;
    while (end > 1) {
        end--;
        uint64_t tmp = a[end];
        a[end] = a[0];
        a[0] = tmp;
        sift_down_c(a, 0, end);
    }
}

__attribute__((noinline))
static void sliding_window_c(uint64_t *arr, size_t n, size_t passes) {
    if (n < 3) {
        return;
    }
    size_t limit = n - 1;
    for (size_t pass = 0; pass < passes; pass++) {
        for (size_t k = 1; k < limit; k++) {
            uint64_t x = arr[k - 1];
            uint64_t y = arr[k];
            uint64_t z = arr[k + 1];
            arr[k] = (y ^ (x >> 3)) + (z >> 5) + (uint64_t)pass;
        }
    }
}

__attribute__((noinline))
static uint64_t checksum_u64_c(const uint64_t *arr, size_t n) {
    uint64_t checksum = 0;
    for (size_t j = 0; j < n; j++) {
        checksum = (checksum * 1315423911ULL) ^ arr[j];
    }
    return checksum;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: exp1_c <sum|dot|tightloop> [n]\n");
        return 2;
    }
    const char *mode = argv[1];
    if (strcmp(mode, "sum") == 0 || strcmp(mode, "dot") == 0) {
        const size_t n = 1000003;
        const size_t passes = 60;
        uint32_t *a = (uint32_t *)malloc(n * sizeof(uint32_t));
        uint32_t *b = (uint32_t *)malloc(n * sizeof(uint32_t));
        if (!a || !b) {
            return 1;
        }
        uint64_t s = 0x9E3779B97F4A7C15ULL;
        for (size_t i = 0; i < n; i++) {
            s ^= s >> 12;
            s ^= s << 25;
            s ^= s >> 27;
            uint64_t r = s * 0x2545F4914F6CDD1DULL;
            a[i] = (uint32_t)r;
            b[i] = (uint32_t)(r >> 32);
        }
        uint32_t out = 0;
        if (strcmp(mode, "sum") == 0) {
            for (size_t p = 0; p < passes; p++) {
                asm volatile("" : "+r"(a) :: "memory");
                out += sum_c(a, n) + (uint32_t)p;
            }
            printf("sum-simd=%u\n", out);
        } else {
            for (size_t p = 0; p < passes; p++) {
                asm volatile("" : "+r"(a), "+r"(b) :: "memory");
                out += dot_c(a, b, n) + (uint32_t)p;
            }
            printf("dot-simd=%u\n", out);
        }
        free(a);
        free(b);
        return 0;
    }
    if (strcmp(mode, "tightloop") == 0) {
        size_t n = 1000000;
        if (argc >= 3) {
            n = (size_t)strtoull(argv[2], NULL, 10);
        }
        uint64_t *arr = (uint64_t *)malloc(n * sizeof(uint64_t));
        if (!arr) {
            return 1;
        }
        uint64_t state = 0x9E3779B97F4A7C15ULL;
        for (size_t i = 0; i < n; i++) {
            state ^= state >> 12;
            state ^= state << 25;
            state ^= state >> 27;
            arr[i] = state * 0x2545F4914F6CDD1DULL;
        }
        heapsort_c(arr, n);
        int sorted_ok = 1;
        for (size_t i = 1; i < n; i++) {
            if (arr[i - 1] > arr[i]) {
                sorted_ok = 0;
                break;
            }
        }
        uint64_t first = arr[0];
        uint64_t mid = arr[n / 2];
        uint64_t last = arr[n - 1];
        sliding_window_c(arr, n, 16);
        uint64_t checksum = checksum_u64_c(arr, n);
        printf("sorted_ok=%d first=%llu mid=%llu last=%llu checksum=%llu\n",
               sorted_ok,
               (unsigned long long)first,
               (unsigned long long)mid,
               (unsigned long long)last,
               (unsigned long long)checksum);
        free(arr);
        return 0;
    }
    fprintf(stderr, "unknown mode: %s\n", mode);
    return 2;
}
