#ifndef AQ_ENGINE_SLICE_C_H
#define AQ_ENGINE_SLICE_C_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Startup status codes */
#define AQ_START_OK 0
#define AQ_START_LOCK_BUSY 1
#define AQ_START_ERR_DIR 2
#define AQ_START_ERR_LOCK 3
#define AQ_START_ERR_UNIX 4
#define AQ_START_ERR_TCP 5
#define AQ_START_ERR_META 6

/* Poll event kinds */
#define AQ_EV_TIMEOUT 0
#define AQ_EV_SIGNAL_STOP 1
#define AQ_EV_CONTROL_REQ 2
#define AQ_EV_HTTP_REQ 3
#define AQ_EV_HTTP_HEAD_TOO_LARGE 4
#define AQ_EV_HTTP_BODY_TOO_LARGE 5
#define AQ_EV_PROC_STDOUT 6
#define AQ_EV_PROC_STDERR 7
#define AQ_EV_PROC_EXITED 8
#define AQ_EV_ERR -1

/* Subprocess spawn status codes */
#define AQ_PROC_SPAWN_OK 0
#define AQ_PROC_SPAWN_FULL 1
#define AQ_PROC_SPAWN_INVALID_CWD 2
#define AQ_PROC_SPAWN_INVALID_INPUT 3
#define AQ_PROC_SPAWN_SYS_ERR 4

/* Protocol & supervisor limits */
#define AQ_MAX_HTTP_HEAD 16384
#define AQ_MAX_HTTP_BODY 65536
#define AQ_MAX_CONTROL_LINE 65536
#define AQ_MAX_SSE_CLIENTS 64
#define AQ_MAX_PROCS 16
#define AQ_MAX_PROC_READ_CHUNK 4096
#define AQ_MAX_TURN_ARGS 32
#define AQ_MAX_PROMPT_BYTES 16384

typedef struct AqNetServer AqNetServer;

AqNetServer *aq_net_start(
    const uint8_t *profile_dir,
    size_t dir_len,
    uint16_t requested_port,
    const uint8_t *version,
    size_t ver_len,
    int32_t *status_out
);

uint16_t aq_net_bound_port(const AqNetServer *srv);

uint32_t aq_net_pid(void);

uint64_t aq_net_now_ms(void);

uint64_t aq_net_monotonic_ms(void);

size_t aq_net_utf8_stream_step(
    uint8_t *pending_buf4,
    uint8_t *pending_len_io,
    const uint8_t *chunk,
    size_t chunk_len,
    bool is_eof,
    uint8_t *out_buf,
    size_t out_cap
);

int32_t aq_net_write_file_atomic(
    const uint8_t *path,
    size_t path_len,
    const uint8_t *data,
    size_t data_len,
    uint32_t mode
);

int32_t aq_net_poll_next(
    AqNetServer *srv,
    int32_t timeout_ms,
    int32_t *client_fd_out,
    uint64_t *proc_handle_out,
    int32_t *proc_exit_code_out,
    int32_t *proc_signal_out,
    uint8_t *buf_out,
    size_t buf_cap,
    size_t *len_out
);

int32_t aq_net_proc_spawn(
    AqNetServer *srv,
    const uint8_t *cmd,
    size_t cmd_len,
    const uint8_t *workspace_root,
    size_t workspace_root_len,
    const uint8_t *cwd_rel,
    size_t cwd_rel_len,
    const uint8_t *exec_id,
    size_t exec_id_len,
    const uint8_t *exec_token,
    size_t exec_token_len,
    const uint8_t *engine_url,
    size_t engine_url_len,
    uint64_t *handle_out,
    uint32_t *pid_out
);

int32_t aq_net_proc_spawn_turn(
    AqNetServer *srv,
    const uint8_t *cmd,
    size_t cmd_len,
    const uint8_t *args_nul,
    size_t args_nul_len,
    size_t argc_extra,
    const uint8_t *workspace_root,
    size_t workspace_root_len,
    const uint8_t *cwd_rel,
    size_t cwd_rel_len,
    const uint8_t *exec_id,
    size_t exec_id_len,
    const uint8_t *exec_token,
    size_t exec_token_len,
    const uint8_t *engine_url,
    size_t engine_url_len,
    const uint8_t *turn_id,
    size_t turn_id_len,
    const uint8_t *agent_id,
    size_t agent_id_len,
    const uint8_t *prompt,
    size_t prompt_len,
    uint64_t *handle_out,
    uint32_t *pid_out
);

int32_t aq_net_proc_signal_group(
    AqNetServer *srv,
    uint64_t handle_id,
    bool use_sigkill
);

uint64_t aq_net_proc_active_count(const AqNetServer *srv);

void aq_net_proc_kill_all_and_reap(AqNetServer *srv, uint32_t grace_ms);

int32_t aq_net_sse_register(
    AqNetServer *srv,
    int32_t client_fd,
    const uint8_t *initial_data,
    size_t initial_len,
    uint64_t initial_seq
);

uint64_t aq_net_sse_broadcast(
    AqNetServer *srv,
    const uint8_t *data,
    size_t len
);

uint64_t aq_net_sse_client_count(const AqNetServer *srv);

int32_t aq_net_send_and_close(
    int32_t client_fd,
    const uint8_t *data,
    size_t len
);

void aq_net_close_fd(int32_t client_fd);

void aq_net_stop_and_cleanup(AqNetServer *srv);

bool aq_net_sha256_hex(
    const uint8_t *data,
    size_t len,
    uint8_t *hex_out64
);

bool aq_net_random_hex(
    size_t num_bytes,
    uint8_t *hex_out,
    size_t hex_cap
);

int64_t aq_net_getenv(
    const uint8_t *name,
    size_t name_len,
    uint8_t *out,
    size_t out_cap
);

void aq_net_write_stderr(const uint8_t *buf, size_t len);

#endif /* AQ_ENGINE_SLICE_C_H */
