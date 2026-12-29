#ifndef AQ_SLOT_ARENA_C_H
#define AQ_SLOT_ARENA_C_H

#include <stdint.h>

/* Atomically allocates a strictly increasing non-zero process-unique domain ID.
 * Returns 0 only if the 64-bit counter is exhausted (never wraps around). */
uint64_t aq_slot_arena_next_domain_id(void);

#endif /* AQ_SLOT_ARENA_C_H */
