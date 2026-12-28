#ifndef AQ_CLI_UNIX_IPC_C_H
#define AQ_CLI_UNIX_IPC_C_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Return codes for aq_ipc_unix_request */
#define AQ_IPC_OK 0
#define AQ_IPC_ERR_BAD_SOCKET 1
#define AQ_IPC_ERR_CONNECT 2
#define AQ_IPC_ERR_SEND 3
#define AQ_IPC_ERR_RECV 4
#define AQ_IPC_ERR_EMPTY_EOF 5
#define AQ_IPC_ERR_TOO_LARGE 6

/* Return codes for aq_ipc_try_lock_probe */
#define AQ_LOCK_STOPPED 0
#define AQ_LOCK_HELD 1
#define AQ_LOCK_REFUSED -1

int64_t aq_ipc_getenv(
    const uint8_t *name,
    size_t name_len,
    uint8_t *out,
    size_t out_cap
);

bool aq_ipc_path_exists(const uint8_t *path, size_t len);

int32_t aq_ipc_try_lock_probe(const uint8_t *lock_path, size_t len);

bool aq_ipc_is_pid_alive(uint32_t pid);

int64_t aq_ipc_read_file(
    const uint8_t *path,
    size_t len,
    uint8_t *out,
    size_t cap
);

void aq_ipc_sleep_ms(uint32_t ms);

uint64_t aq_ipc_monotonic_ms(void);

int32_t aq_ipc_unix_request(
    const uint8_t *sock_path,
    size_t sock_len,
    const uint8_t *req_line,
    size_t req_len,
    uint32_t timeout_ms,
    uint8_t *resp_out,
    size_t resp_cap,
    size_t *resp_len_out
);

void aq_ipc_write_stderr(const uint8_t *buf, size_t len);

#endif /* AQ_CLI_UNIX_IPC_C_H */
