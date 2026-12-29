#ifndef AQ_GPU_TOKENS_C_H
#define AQ_GPU_TOKENS_C_H

#include <stdint.h>

/* Atomically allocates a strictly increasing non-zero process-unique domain ID.
 * Returns 0 only if the 64-bit counter is exhausted (never wraps around). */
uint64_t aq_gpu_tokens_next_domain_id(void);

#endif /* AQ_GPU_TOKENS_C_H */
