#include "../c.h"

#include <stdatomic.h>

static _Atomic uint64_t g_gpu_tokens_domain_seq = 1;

uint64_t aq_gpu_tokens_next_domain_id(void) {
    uint64_t cur = atomic_load_explicit(&g_gpu_tokens_domain_seq, memory_order_relaxed);
    for (;;) {
        if (cur == 0 || cur == UINT64_MAX) {
            return 0;
        }
        if (atomic_compare_exchange_weak_explicit(
                &g_gpu_tokens_domain_seq,
                &cur,
                cur + 1,
                memory_order_relaxed,
                memory_order_relaxed)) {
            return cur;
        }
    }
}
