#include "../c.h"

#include <stdatomic.h>

/*
 * Partition the 64-bit domain_id namespace strictly by bit 63 (AUTO_DOMAIN_BIT):
 * - Explicit manual domains (`OwnerIdAllocator.with_domain`): [1 ..= 0x7FFF_FFFF_FFFF_FFFF] (bit 63 == 0)
 * - Automatic process-unique domains (`OwnerIdAllocator.new_unique`): [0x8000_0000_0000_0001 ..= UINT64_MAX - 1] (bit 63 == 1)
 * Returns 0 on saturation at UINT64_MAX (or if corrupted below base), refusing wrap-around.
 */
#define AQ_SLOT_AUTO_DOMAIN_BASE UINT64_C(0x8000000000000001)

static _Atomic uint64_t g_slot_arena_domain_seq = AQ_SLOT_AUTO_DOMAIN_BASE;

uint64_t aq_slot_arena_next_domain_id(void) {
    uint64_t cur = atomic_load_explicit(&g_slot_arena_domain_seq, memory_order_relaxed);
    for (;;) {
        if (cur < AQ_SLOT_AUTO_DOMAIN_BASE || cur == UINT64_MAX) {
            return 0;
        }
        if (atomic_compare_exchange_weak_explicit(
                &g_slot_arena_domain_seq,
                &cur,
                cur + 1,
                memory_order_relaxed,
                memory_order_relaxed)) {
            return cur;
        }
    }
}
