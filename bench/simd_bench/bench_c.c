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

int main(int argc, char **argv) {
    const size_t n = 1000003;
    const size_t passes = 60;
    uint32_t *a = (uint32_t *)malloc(n * sizeof(uint32_t));
    uint32_t *b = (uint32_t *)malloc(n * sizeof(uint32_t));
    uint64_t s = 0x9E3779B97F4A7C15ULL;
    for (size_t i = 0; i < n; i++) {
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        uint64_t r = s * 0x2545F4914F6CDD1DULL;
        a[i] = (uint32_t)r;
        b[i] = (uint32_t)(r >> 32);
    }
    const char *mode = argv[1];
    uint32_t out = 0;
    if (strcmp(mode, "sum") == 0) {
        for (size_t p = 0; p < passes; p++) {
            out += sum_c(a, n) + (uint32_t)p;
        }
    } else if (strcmp(mode, "dot") == 0) {
        for (size_t p = 0; p < passes; p++) {
            out += dot_c(a, b, n) + (uint32_t)p;
        }
    }
    printf("%s=%u\n", mode, out);
    free(a);
    free(b);
    return 0;
}
