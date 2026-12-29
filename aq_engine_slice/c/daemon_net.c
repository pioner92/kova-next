#include "../c.h"

#include <CommonCrypto/CommonDigest.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <crt_externs.h>
#else
extern char **environ;
#endif

#define AQ_MAX_PATH_BUF 4096
#define AQ_MAX_ENV_NAME 256
#define AQ_MAX_SSE_OUTBUF 4194304
#define AQ_MAX_CMD_BUF 4097
#define AQ_MAX_EXEC_ID_BUF 129
#define AQ_MAX_TOKEN_BUF 256
#define AQ_MAX_URL_BUF 256

typedef struct AqSseClient {
    int fd;
    uint8_t *out_buf;
    size_t out_len;
    size_t out_cap;
    size_t out_off;
    uint64_t last_sent_seq;
} AqSseClient;

typedef struct AqUtf8Pending {
    uint8_t bytes[4];
    uint8_t len;
} AqUtf8Pending;

typedef struct AqProcSlot {
    bool active;
    uint64_t handle_id;
    pid_t pid;
    int stdout_fd;
    int stderr_fd;
    AqUtf8Pending stdout_utf8;
    AqUtf8Pending stderr_utf8;
    bool exited;
    int32_t exit_code;
    int32_t signal_num;
} AqProcSlot;

struct AqNetServer {
    int lock_fd;
    int unix_fd;
    int tcp_fd;
    uint16_t bound_port;
    uint8_t rr_toggle;
    uint8_t net_streak;
    uint32_t proc_rr_cursor;
    uint64_t next_proc_handle;
    size_t sse_count;
    AqSseClient sse_clients[AQ_MAX_SSE_CLIENTS];
    AqProcSlot procs[AQ_MAX_PROCS];
    char lock_path[AQ_MAX_PATH_BUF];
    char sock_path[AQ_MAX_PATH_BUF];
    char inst_path[AQ_MAX_PATH_BUF];
};

static volatile sig_atomic_t g_stop_requested = 0;
static volatile sig_atomic_t g_chld_pending = 0;
static int g_sig_pipe[2] = {-1, -1};
static int g_chld_pipe[2] = {-1, -1};

static void aq_signal_handler(int signo) {
    (void)signo;
    int saved_errno = errno;
    g_stop_requested = 1;
    int fd = g_sig_pipe[1];
    if (fd >= 0) {
        uint8_t b = 1;
        ssize_t ignored = write(fd, &b, 1);
        (void)ignored;
    }
    errno = saved_errno;
}

static void aq_sigchld_handler(int signo) {
    (void)signo;
    int saved_errno = errno;
    g_chld_pending = 1;
    int fd = g_chld_pipe[1];
    if (fd >= 0) {
        uint8_t b = 1;
        ssize_t ignored = write(fd, &b, 1);
        (void)ignored;
    }
    errno = saved_errno;
}

static void aq_secure_zero(void *ptr, size_t len) {
    volatile uint8_t *p = (volatile uint8_t *)ptr;
    while (len > 0) {
        *p++ = 0;
        len--;
    }
}

static bool aq_copy_cstr(
    const uint8_t *src,
    size_t len,
    char *dst,
    size_t dst_cap
) {
    if (src == NULL || dst == NULL || len == 0 || len >= dst_cap) {
        return false;
    }
    if (memchr(src, 0, len) != NULL) {
        return false;
    }
    memcpy(dst, src, len);
    dst[len] = '\0';
    return true;
}

static bool aq_join_path(
    const char *dir,
    const char *leaf,
    char *dst,
    size_t dst_cap
) {
    size_t dlen = strlen(dir);
    size_t llen = strlen(leaf);
    bool has_slash = (dlen > 0 && dir[dlen - 1] == '/');
    size_t need = dlen + (has_slash ? 0U : 1U) + llen + 1U;
    if (need > dst_cap) {
        return false;
    }
    memcpy(dst, dir, dlen);
    size_t pos = dlen;
    if (!has_slash) {
        dst[pos++] = '/';
    }
    memcpy(dst + pos, leaf, llen);
    dst[pos + llen] = '\0';
    return true;
}

static bool aq_write_all_fd(int fd, const uint8_t *buf, size_t len) {
    size_t off = 0;
    while (off < len) {
        ssize_t n = write(fd, buf + off, len - off);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return false;
        }
        if (n == 0) {
            return false;
        }
        off += (size_t)n;
    }
    return true;
}

static void aq_init_self_pipe(int pfd[2]) {
    if (pfd[0] < 0) {
        if (pipe(pfd) == 0) {
            for (int i = 0; i < 2; i++) {
                int fl = fcntl(pfd[i], F_GETFL, 0);
                if (fl >= 0) {
                    (void)fcntl(pfd[i], F_SETFL, fl | O_NONBLOCK);
                }
                int fdfl = fcntl(pfd[i], F_GETFD, 0);
                if (fdfl >= 0) {
                    (void)fcntl(pfd[i], F_SETFD, fdfl | FD_CLOEXEC);
                }
            }
        }
    } else {
        uint8_t drain[32];
        while (read(pfd[0], drain, sizeof(drain)) > 0) {
        }
    }
}

static void aq_init_signals(void) {
    g_stop_requested = 0;
    g_chld_pending = 0;
    signal(SIGPIPE, SIG_IGN);
    aq_init_self_pipe(g_sig_pipe);
    aq_init_self_pipe(g_chld_pipe);

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = aq_signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    (void)sigaction(SIGTERM, &sa, NULL);
    (void)sigaction(SIGINT, &sa, NULL);

    struct sigaction sa_chld;
    memset(&sa_chld, 0, sizeof(sa_chld));
    sa_chld.sa_handler = aq_sigchld_handler;
    sigemptyset(&sa_chld.sa_mask);
    sa_chld.sa_flags = SA_RESTART | SA_NOCLDSTOP;
    (void)sigaction(SIGCHLD, &sa_chld, NULL);
}

static void aq_set_client_opts(int fd, uint32_t timeout_ms) {
#ifdef SO_NOSIGPIPE
    int one = 1;
    (void)setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one));
#endif
    struct timeval tv;
    tv.tv_sec = (time_t)(timeout_ms / 1000U);
    tv.tv_usec = (suseconds_t)((timeout_ms % 1000U) * 1000U);
    (void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    (void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
}

static void aq_set_cloexec(int fd) {
    int fl = fcntl(fd, F_GETFD, 0);
    if (fl >= 0) {
        (void)fcntl(fd, F_SETFD, fl | FD_CLOEXEC);
    }
}

static bool aq_set_nonblock(int fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl < 0) {
        return false;
    }
    return fcntl(fd, F_SETFL, fl | O_NONBLOCK) == 0;
}

static void aq_sse_free_client(AqSseClient *c) {
    if (c == NULL) {
        return;
    }
    if (c->fd >= 0) {
        close(c->fd);
        c->fd = -1;
    }
    if (c->out_buf != NULL) {
        free(c->out_buf);
        c->out_buf = NULL;
    }
    c->out_len = 0;
    c->out_cap = 0;
    c->out_off = 0;
    c->last_sent_seq = 0;
}

static void aq_sse_compact(AqNetServer *srv) {
    size_t dst = 0;
    for (size_t i = 0; i < srv->sse_count; i++) {
        if (srv->sse_clients[i].fd >= 0) {
            if (dst != i) {
                srv->sse_clients[dst] = srv->sse_clients[i];
                memset(&srv->sse_clients[i], 0, sizeof(AqSseClient));
                srv->sse_clients[i].fd = -1;
            }
            dst++;
        }
    }
    srv->sse_count = dst;
}

/* Flush pending non-blocking output buffer for an SSE client.
 * Returns false if the peer disconnected or encountered a fatal error. */
static bool aq_sse_flush(AqSseClient *c) {
    if (c == NULL || c->fd < 0) {
        return false;
    }
    while (c->out_off < c->out_len) {
        ssize_t n = send(
            c->fd,
            c->out_buf + c->out_off,
            c->out_len - c->out_off,
            MSG_DONTWAIT
        );
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                return true;
            }
            return false;
        }
        if (n == 0) {
            return false;
        }
        c->out_off += (size_t)n;
    }
    c->out_off = 0;
    c->out_len = 0;
    return true;
}

static bool aq_sse_queue_bytes(AqSseClient *c, const uint8_t *data, size_t len) {
    if (len == 0) {
        return true;
    }
    if (c->out_off > 0) {
        size_t rem = c->out_len - c->out_off;
        if (rem > 0) {
            memmove(c->out_buf, c->out_buf + c->out_off, rem);
        }
        c->out_len = rem;
        c->out_off = 0;
    }
    if (len > AQ_MAX_SSE_OUTBUF || c->out_len > AQ_MAX_SSE_OUTBUF - len) {
        return false;
    }
    size_t need = c->out_len + len;
    if (need > c->out_cap) {
        size_t new_cap = c->out_cap == 0 ? 4096U : c->out_cap;
        while (new_cap < need) {
            if (new_cap >= AQ_MAX_SSE_OUTBUF) {
                new_cap = AQ_MAX_SSE_OUTBUF;
                break;
            }
            new_cap *= 2U;
        }
        if (new_cap > AQ_MAX_SSE_OUTBUF) {
            new_cap = AQ_MAX_SSE_OUTBUF;
        }
        uint8_t *nb = (uint8_t *)realloc(c->out_buf, new_cap);
        if (nb == NULL) {
            return false;
        }
        c->out_buf = nb;
        c->out_cap = new_cap;
    }
    memcpy(c->out_buf + c->out_len, data, len);
    c->out_len += len;
    return true;
}

static bool aq_sse_send_nonblock(AqSseClient *c, const uint8_t *data, size_t len) {
    if (c == NULL || c->fd < 0) {
        return false;
    }
    if (len == 0) {
        return true;
    }
    if (c->out_off < c->out_len) {
        if (!aq_sse_flush(c)) {
            return false;
        }
        if (c->out_off < c->out_len) {
            return aq_sse_queue_bytes(c, data, len);
        }
    }
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(c->fd, data + sent, len - sent, MSG_DONTWAIT);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                return aq_sse_queue_bytes(c, data + sent, len - sent);
            }
            return false;
        }
        if (n == 0) {
            return false;
        }
        sent += (size_t)n;
    }
    return true;
}

/* Scan HTTP headers for Content-Length strictly for framing read size.
 * Kova's verified engine_core re-validates all headers and lengths. */
static int64_t aq_scan_content_length_hint(const uint8_t *buf, size_t head_end) {
    static const char k_cl[] = "content-length";
    const size_t k_len = 14;
    size_t pos = 0;
    /* Skip request line */
    while (pos + 1 < head_end && !(buf[pos] == '\r' && buf[pos + 1] == '\n')) {
        pos++;
    }
    if (pos + 2 >= head_end) {
        return 0;
    }
    pos += 2;
    while (pos < head_end) {
        size_t line_end = pos;
        while (line_end + 1 < head_end && !(buf[line_end] == '\r' && buf[line_end + 1] == '\n')) {
            line_end++;
        }
        if (line_end == pos) {
            break;
        }
        size_t colon = pos;
        while (colon < line_end && buf[colon] != ':') {
            colon++;
        }
        if (colon < line_end && (colon - pos) == k_len) {
            bool match = true;
            for (size_t i = 0; i < k_len; i++) {
                uint8_t c = buf[pos + i];
                if (c >= 'A' && c <= 'Z') {
                    c = (uint8_t)(c + 32);
                }
                if (c != (uint8_t)k_cl[i]) {
                    match = false;
                    break;
                }
            }
            if (match) {
                size_t v = colon + 1;
                while (v < line_end && (buf[v] == ' ' || buf[v] == '\t')) {
                    v++;
                }
                size_t ve = line_end;
                while (ve > v && (buf[ve - 1] == ' ' || buf[ve - 1] == '\t')) {
                    ve--;
                }
                if (ve == v || (ve - v) > 18) {
                    return -1;
                }
                uint64_t acc = 0;
                for (size_t j = v; j < ve; j++) {
                    uint8_t d = buf[j];
                    if (d < '0' || d > '9') {
                        return -1;
                    }
                    acc = acc * 10ULL + (uint64_t)(d - '0');
                    if (acc > (uint64_t)AQ_MAX_HTTP_BODY + 1ULL) {
                        return (int64_t)acc;
                    }
                }
                return (int64_t)acc;
            }
        }
        if (line_end + 2 > head_end) {
            break;
        }
        pos = line_end + 2;
    }
    return 0;
}

static size_t aq_find_crlfcrlf(const uint8_t *buf, size_t n) {
    if (n < 4) {
        return 0;
    }
    size_t limit = n - 3;
    for (size_t i = 0; i < limit; i++) {
        if (buf[i] == '\r' && buf[i + 1] == '\n' && buf[i + 2] == '\r' && buf[i + 3] == '\n') {
            return i + 4;
        }
    }
    return 0;
}

AqNetServer *aq_net_start(
    const uint8_t *profile_dir,
    size_t dir_len,
    uint16_t requested_port,
    const uint8_t *version,
    size_t ver_len,
    int32_t *status_out
) {
    if (status_out != NULL) {
        *status_out = AQ_START_ERR_DIR;
    }

    char dir_buf[AQ_MAX_PATH_BUF];
    char ver_buf[64];
    if (!aq_copy_cstr(profile_dir, dir_len, dir_buf, sizeof(dir_buf))) {
        return NULL;
    }
    if (!aq_copy_cstr(version, ver_len, ver_buf, sizeof(ver_buf))) {
        return NULL;
    }

    struct stat dir_st;
    if (lstat(dir_buf, &dir_st) != 0) {
        if (errno == ENOENT) {
            if (mkdir(dir_buf, 0700) != 0 && errno != EEXIST) {
                return NULL;
            }
            if (lstat(dir_buf, &dir_st) != 0) {
                return NULL;
            }
        } else {
            return NULL;
        }
    }
    if (!S_ISDIR(dir_st.st_mode)) {
        return NULL;
    }

    AqNetServer *srv = (AqNetServer *)calloc(1, sizeof(AqNetServer));
    if (srv == NULL) {
        return NULL;
    }
    srv->lock_fd = -1;
    srv->unix_fd = -1;
    srv->tcp_fd = -1;
    srv->rr_toggle = 0;
    srv->net_streak = 0;
    srv->proc_rr_cursor = 0;
    srv->next_proc_handle = 0;
    srv->sse_count = 0;
    for (size_t i = 0; i < AQ_MAX_SSE_CLIENTS; i++) {
        srv->sse_clients[i].fd = -1;
    }
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        srv->procs[i].active = false;
        srv->procs[i].handle_id = 0;
        srv->procs[i].pid = -1;
        srv->procs[i].stdout_fd = -1;
        srv->procs[i].stderr_fd = -1;
        srv->procs[i].exited = false;
        srv->procs[i].exit_code = -1;
        srv->procs[i].signal_num = 0;
    }

    if (!aq_join_path(dir_buf, "engine.lock", srv->lock_path, sizeof(srv->lock_path))
        || !aq_join_path(dir_buf, "control.sock", srv->sock_path, sizeof(srv->sock_path))
        || !aq_join_path(dir_buf, "instance.json", srv->inst_path, sizeof(srv->inst_path))) {
        free(srv);
        return NULL;
    }

    /* 1. Acquire exclusive flock on 0600 engine.lock (O_NOFOLLOW). */
    int lfd = open(srv->lock_path, O_CREAT | O_RDWR | O_NOFOLLOW, 0600);
    if (lfd < 0) {
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_LOCK;
        }
        free(srv);
        return NULL;
    }
    aq_set_cloexec(lfd);
    struct stat lst;
    if (fstat(lfd, &lst) != 0 || !S_ISREG(lst.st_mode) || lst.st_nlink != 1) {
        close(lfd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_LOCK;
        }
        free(srv);
        return NULL;
    }
    (void)fchmod(lfd, 0600);
    if (flock(lfd, LOCK_EX | LOCK_NB) != 0) {
        int saved = errno;
        close(lfd);
        if (status_out != NULL) {
            *status_out = (saved == EWOULDBLOCK || saved == EAGAIN)
                ? AQ_START_LOCK_BUSY
                : AQ_START_ERR_LOCK;
        }
        free(srv);
        return NULL;
    }
    srv->lock_fd = lfd;

    /* 2. Bind loopback-only TCP listener (127.0.0.1:<requested_port>). */
    int tfd = socket(AF_INET, SOCK_STREAM, 0);
    if (tfd < 0) {
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_TCP;
        }
        close(srv->lock_fd);
        free(srv);
        return NULL;
    }
    aq_set_cloexec(tfd);
    int reuse = 1;
    (void)setsockopt(tfd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));

    struct sockaddr_in sin;
    memset(&sin, 0, sizeof(sin));
    sin.sin_family = AF_INET;
    sin.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    sin.sin_port = htons(requested_port);
    if (bind(tfd, (const struct sockaddr *)&sin, (socklen_t)sizeof(sin)) != 0
        || listen(tfd, 128) != 0) {
        close(tfd);
        close(srv->lock_fd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_TCP;
        }
        free(srv);
        return NULL;
    }
    struct sockaddr_in bound_sin;
    socklen_t bound_len = (socklen_t)sizeof(bound_sin);
    memset(&bound_sin, 0, sizeof(bound_sin));
    if (getsockname(tfd, (struct sockaddr *)&bound_sin, &bound_len) != 0) {
        close(tfd);
        close(srv->lock_fd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_TCP;
        }
        free(srv);
        return NULL;
    }
    srv->tcp_fd = tfd;
    srv->bound_port = ntohs(bound_sin.sin_port);

    /* 3. Bind 0600 AF_UNIX control.sock (strict non-symlink unlink-before-bind). */
    struct sockaddr_un sun;
    memset(&sun, 0, sizeof(sun));
    if (strlen(srv->sock_path) >= sizeof(sun.sun_path)) {
        close(srv->tcp_fd);
        close(srv->lock_fd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_UNIX;
        }
        free(srv);
        return NULL;
    }
    sun.sun_family = AF_UNIX;
    memcpy(sun.sun_path, srv->sock_path, strlen(srv->sock_path) + 1);

    struct stat existing_sock;
    if (lstat(srv->sock_path, &existing_sock) == 0) {
        if (!S_ISSOCK(existing_sock.st_mode)) {
            close(srv->tcp_fd);
            close(srv->lock_fd);
            if (status_out != NULL) {
                *status_out = AQ_START_ERR_UNIX;
            }
            free(srv);
            return NULL;
        }
        if (unlink(srv->sock_path) != 0) {
            close(srv->tcp_fd);
            close(srv->lock_fd);
            if (status_out != NULL) {
                *status_out = AQ_START_ERR_UNIX;
            }
            free(srv);
            return NULL;
        }
    } else if (errno != ENOENT) {
        close(srv->tcp_fd);
        close(srv->lock_fd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_UNIX;
        }
        free(srv);
        return NULL;
    }

    int ufd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (ufd < 0) {
        close(srv->tcp_fd);
        close(srv->lock_fd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_UNIX;
        }
        free(srv);
        return NULL;
    }
    aq_set_cloexec(ufd);

    mode_t prev_umask = umask(0077);
    int brc = bind(ufd, (const struct sockaddr *)&sun, (socklen_t)sizeof(sun));
    umask(prev_umask);
    if (brc != 0 || chmod(srv->sock_path, 0600) != 0 || listen(ufd, 64) != 0) {
        close(ufd);
        (void)unlink(srv->sock_path);
        close(srv->tcp_fd);
        close(srv->lock_fd);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_UNIX;
        }
        free(srv);
        return NULL;
    }
    srv->unix_fd = ufd;

    /* 4. Write JSON metadata {pid, port, version} into the locked engine.lock fd. */
    char meta_buf[256];
    int mlen = snprintf(
        meta_buf,
        sizeof(meta_buf),
        "{\"pid\":%u,\"port\":%u,\"version\":\"%s\"}\n",
        (unsigned)getpid(),
        (unsigned)srv->bound_port,
        ver_buf
    );
    if (mlen <= 0 || (size_t)mlen >= sizeof(meta_buf)
        || ftruncate(srv->lock_fd, 0) != 0
        || lseek(srv->lock_fd, 0, SEEK_SET) != 0
        || !aq_write_all_fd(srv->lock_fd, (const uint8_t *)meta_buf, (size_t)mlen)
        || fsync(srv->lock_fd) != 0) {
        aq_net_stop_and_cleanup(srv);
        if (status_out != NULL) {
            *status_out = AQ_START_ERR_META;
        }
        return NULL;
    }

    aq_init_signals();
    if (status_out != NULL) {
        *status_out = AQ_START_OK;
    }
    return srv;
}

uint16_t aq_net_bound_port(const AqNetServer *srv) {
    if (srv == NULL) {
        return 0;
    }
    return srv->bound_port;
}

uint32_t aq_net_pid(void) {
    return (uint32_t)getpid();
}

uint64_t aq_net_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0) {
        return 0;
    }
    return (uint64_t)ts.tv_sec * 1000ULL + (uint64_t)(ts.tv_nsec / 1000000L);
}

uint64_t aq_net_monotonic_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0;
    }
    return (uint64_t)ts.tv_sec * 1000ULL + (uint64_t)(ts.tv_nsec / 1000000L);
}

int32_t aq_net_write_file_atomic(
    const uint8_t *path,
    size_t path_len,
    const uint8_t *data,
    size_t data_len,
    uint32_t mode
) {
    char dst[AQ_MAX_PATH_BUF];
    char tmp[AQ_MAX_PATH_BUF];
    if (!aq_copy_cstr(path, path_len, dst, sizeof(dst))) {
        return -1;
    }
    if (data == NULL && data_len > 0) {
        return -1;
    }
    int tlen = snprintf(tmp, sizeof(tmp), "%s.tmp.%u", dst, (unsigned)getpid());
    if (tlen <= 0 || (size_t)tlen >= sizeof(tmp)) {
        return -1;
    }
    (void)unlink(tmp);
    int fd = open(tmp, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW, (mode_t)mode);
    if (fd < 0) {
        return -1;
    }
    (void)fchmod(fd, (mode_t)mode);
    bool ok = (data_len == 0) || aq_write_all_fd(fd, data, data_len);
    if (ok && fsync(fd) != 0) {
        ok = false;
    }
    close(fd);
    if (!ok) {
        (void)unlink(tmp);
        return -1;
    }
    if (rename(tmp, dst) != 0) {
        (void)unlink(tmp);
        return -1;
    }
    return 0;
}

static int32_t aq_accept_control_req(
    AqNetServer *srv,
    int32_t *client_fd_out,
    uint8_t *buf_out,
    size_t buf_cap,
    size_t *len_out
) {
    int cfd = accept(srv->unix_fd, NULL, NULL);
    if (cfd < 0) {
        return AQ_EV_TIMEOUT;
    }
    aq_set_cloexec(cfd);
    aq_set_client_opts(cfd, 2000);

    size_t max_line = buf_cap < AQ_MAX_CONTROL_LINE ? buf_cap : AQ_MAX_CONTROL_LINE;
    size_t total = 0;
    while (total < max_line) {
        ssize_t n = recv(cfd, buf_out + total, max_line - total, 0);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(cfd);
            return AQ_EV_TIMEOUT;
        }
        if (n == 0) {
            break;
        }
        void *nl = memchr(buf_out + total, '\n', (size_t)n);
        total += (size_t)n;
        if (nl != NULL) {
            total = (size_t)((uint8_t *)nl - buf_out) + 1U;
            break;
        }
    }
    if (total == 0) {
        close(cfd);
        return AQ_EV_TIMEOUT;
    }
    if (client_fd_out != NULL) {
        *client_fd_out = cfd;
    }
    if (len_out != NULL) {
        *len_out = total;
    }
    return AQ_EV_CONTROL_REQ;
}

static int32_t aq_accept_http_req(
    AqNetServer *srv,
    int32_t *client_fd_out,
    uint8_t *buf_out,
    size_t buf_cap,
    size_t *len_out
) {
    int cfd = accept(srv->tcp_fd, NULL, NULL);
    if (cfd < 0) {
        return AQ_EV_TIMEOUT;
    }
    aq_set_cloexec(cfd);
    aq_set_client_opts(cfd, 2000);
    int nodelay = 1;
    (void)setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof(nodelay));

    size_t total = 0;
    size_t head_end = 0;
    size_t head_cap = buf_cap < AQ_MAX_HTTP_HEAD ? buf_cap : AQ_MAX_HTTP_HEAD;
    while (total < head_cap) {
        ssize_t n = recv(cfd, buf_out + total, head_cap - total, 0);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(cfd);
            return AQ_EV_TIMEOUT;
        }
        if (n == 0) {
            break;
        }
        total += (size_t)n;
        head_end = aq_find_crlfcrlf(buf_out, total);
        if (head_end > 0) {
            break;
        }
    }
    if (total == 0) {
        close(cfd);
        return AQ_EV_TIMEOUT;
    }
    if (head_end == 0) {
        if (client_fd_out != NULL) {
            *client_fd_out = cfd;
        }
        return AQ_EV_HTTP_HEAD_TOO_LARGE;
    }

    int64_t cl_hint = aq_scan_content_length_hint(buf_out, head_end);
    if (cl_hint > (int64_t)AQ_MAX_HTTP_BODY) {
        if (client_fd_out != NULL) {
            *client_fd_out = cfd;
        }
        return AQ_EV_HTTP_BODY_TOO_LARGE;
    }
    if (cl_hint > 0) {
        size_t want_total = head_end + (size_t)cl_hint;
        if (want_total > buf_cap) {
            if (client_fd_out != NULL) {
                *client_fd_out = cfd;
            }
            return AQ_EV_HTTP_BODY_TOO_LARGE;
        }
        while (total < want_total) {
            ssize_t n = recv(cfd, buf_out + total, want_total - total, 0);
            if (n < 0) {
                if (errno == EINTR) {
                    continue;
                }
                break;
            }
            if (n == 0) {
                break;
            }
            total += (size_t)n;
        }
    }

    if (client_fd_out != NULL) {
        *client_fd_out = cfd;
    }
    if (len_out != NULL) {
        *len_out = total;
    }
    return AQ_EV_HTTP_REQ;
}

static size_t aq_utf8_stream_sanitize(
    AqUtf8Pending *pending,
    uint8_t *buf,
    size_t total,
    bool is_eof
) {
    size_t i = 0;
    while (i < total) {
        uint8_t b = buf[i];
        if (b >= 0x01 && b <= 0x7F) {
            i += 1;
            continue;
        }
        if (b >= 0xC2 && b <= 0xDF) {
            if (i + 1 >= total) {
                if (!is_eof && pending != NULL) {
                    pending->bytes[0] = b;
                    pending->len = 1;
                    return i;
                }
                buf[i] = '?';
                i += 1;
                continue;
            }
            uint8_t b1 = buf[i + 1];
            if ((b1 & 0xC0) == 0x80) {
                i += 2;
                continue;
            }
            buf[i] = '?';
            i += 1;
            continue;
        }
        if (b >= 0xE0 && b <= 0xEF) {
            if (i + 1 >= total) {
                if (!is_eof && pending != NULL) {
                    pending->bytes[0] = b;
                    pending->len = 1;
                    return i;
                }
                buf[i] = '?';
                i += 1;
                continue;
            }
            uint8_t b1 = buf[i + 1];
            bool b1_ok = ((b1 & 0xC0) == 0x80)
                && !(b == 0xE0 && b1 < 0xA0)
                && !(b == 0xED && b1 >= 0xA0);
            if (!b1_ok) {
                buf[i] = '?';
                i += 1;
                continue;
            }
            if (i + 2 >= total) {
                if (!is_eof && pending != NULL) {
                    pending->bytes[0] = b;
                    pending->bytes[1] = b1;
                    pending->len = 2;
                    return i;
                }
                buf[i] = '?';
                i += 1;
                continue;
            }
            uint8_t b2 = buf[i + 2];
            if ((b2 & 0xC0) == 0x80) {
                i += 3;
                continue;
            }
            buf[i] = '?';
            i += 1;
            continue;
        }
        if (b >= 0xF0 && b <= 0xF4) {
            if (i + 1 >= total) {
                if (!is_eof && pending != NULL) {
                    pending->bytes[0] = b;
                    pending->len = 1;
                    return i;
                }
                buf[i] = '?';
                i += 1;
                continue;
            }
            uint8_t b1 = buf[i + 1];
            bool b1_ok = ((b1 & 0xC0) == 0x80)
                && !(b == 0xF0 && b1 < 0x90)
                && !(b == 0xF4 && b1 >= 0x90);
            if (!b1_ok) {
                buf[i] = '?';
                i += 1;
                continue;
            }
            if (i + 2 >= total) {
                if (!is_eof && pending != NULL) {
                    pending->bytes[0] = b;
                    pending->bytes[1] = b1;
                    pending->len = 2;
                    return i;
                }
                buf[i] = '?';
                i += 1;
                continue;
            }
            uint8_t b2 = buf[i + 2];
            if ((b2 & 0xC0) != 0x80) {
                buf[i] = '?';
                i += 1;
                continue;
            }
            if (i + 3 >= total) {
                if (!is_eof && pending != NULL) {
                    pending->bytes[0] = b;
                    pending->bytes[1] = b1;
                    pending->bytes[2] = b2;
                    pending->len = 3;
                    return i;
                }
                buf[i] = '?';
                i += 1;
                continue;
            }
            uint8_t b3 = buf[i + 3];
            if ((b3 & 0xC0) == 0x80) {
                i += 4;
                continue;
            }
            buf[i] = '?';
            i += 1;
            continue;
        }
        buf[i] = '?';
        i += 1;
    }
    return total;
}

size_t aq_net_utf8_stream_step(
    uint8_t *pending_buf4,
    uint8_t *pending_len_io,
    const uint8_t *chunk,
    size_t chunk_len,
    bool is_eof,
    uint8_t *out_buf,
    size_t out_cap
) {
    if (pending_buf4 == NULL || pending_len_io == NULL || out_buf == NULL) {
        return 0;
    }
    AqUtf8Pending st;
    memset(&st, 0, sizeof(st));
    uint8_t plen = *pending_len_io;
    if (plen > 3) {
        plen = 3;
    }
    if (plen > out_cap) {
        return 0;
    }
    if (plen > 0) {
        memcpy(out_buf, pending_buf4, plen);
    }
    size_t copy_len = chunk_len;
    if (copy_len > out_cap - (size_t)plen) {
        copy_len = out_cap - (size_t)plen;
    }
    if (chunk != NULL && copy_len > 0) {
        memcpy(out_buf + plen, chunk, copy_len);
    }
    size_t total = (size_t)plen + copy_len;
    size_t emitted = aq_utf8_stream_sanitize(&st, out_buf, total, is_eof);
    if (is_eof) {
        st.len = 0;
    }
    memset(pending_buf4, 0, 4);
    if (st.len > 0) {
        memcpy(pending_buf4, st.bytes, st.len);
    }
    *pending_len_io = st.len;
    return emitted;
}

static bool aq_resolve_cwd_in_root(
    const char *root_dir,
    const char *cwd_rel,
    char *target_real_out,
    size_t out_cap
) {
    char root_real[PATH_MAX];
    char cand[PATH_MAX];
    char resolved[PATH_MAX];
    if (realpath(root_dir, root_real) == NULL) {
        return false;
    }
    struct stat rst;
    if (stat(root_real, &rst) != 0 || !S_ISDIR(rst.st_mode)) {
        return false;
    }
    if (cwd_rel == NULL || cwd_rel[0] == '\0'
        || (cwd_rel[0] == '.' && cwd_rel[1] == '\0')) {
        size_t rlen = strlen(root_real);
        if (rlen + 1U > out_cap) {
            return false;
        }
        memcpy(target_real_out, root_real, rlen + 1U);
        return true;
    }
    if (!aq_join_path(root_real, cwd_rel, cand, sizeof(cand))) {
        return false;
    }
    if (realpath(cand, resolved) == NULL) {
        return false;
    }
    struct stat tst;
    if (stat(resolved, &tst) != 0 || !S_ISDIR(tst.st_mode)) {
        return false;
    }
    size_t rlen = strlen(root_real);
    bool contained = false;
    if (rlen == 1 && root_real[0] == '/') {
        contained = (resolved[0] == '/');
    } else if (strcmp(resolved, root_real) == 0) {
        contained = true;
    } else if (strncmp(resolved, root_real, rlen) == 0 && resolved[rlen] == '/') {
        contained = true;
    }
    if (!contained) {
        return false;
    }
    size_t tlen = strlen(resolved);
    if (tlen + 1U > out_cap) {
        return false;
    }
    memcpy(target_real_out, resolved, tlen + 1U);
    return true;
}

static bool aq_env_key_excluded(const char *entry) {
    return (
        strncmp(entry, "AQ_EXEC_TOKEN=", 14) == 0
        || strncmp(entry, "AQ_ENGINE_URL=", 14) == 0
        || strncmp(entry, "AQ_EXECUTION_ID=", 16) == 0
        || strncmp(entry, "AQ_TURN_ID=", 11) == 0
        || strncmp(entry, "AQ_AGENT_ID=", 12) == 0
        || strncmp(entry, "AQ_PROMPT=", 10) == 0
    );
}

static bool aq_resolve_executable_path(const char *cmd, char *out, size_t out_cap) {
    if (cmd == NULL || cmd[0] == '\0' || out == NULL || out_cap == 0) {
        return false;
    }
    if (strchr(cmd, '/') != NULL) {
        struct stat st;
        if (stat(cmd, &st) != 0 || S_ISDIR(st.st_mode) || access(cmd, X_OK) != 0) {
            return false;
        }
        size_t len = strlen(cmd);
        if (len + 1U > out_cap) {
            return false;
        }
        memcpy(out, cmd, len + 1U);
        return true;
    }
    const char *path_env = getenv("PATH");
    if (path_env == NULL || path_env[0] == '\0') {
        path_env = "/usr/bin:/bin";
    }
    const char *p = path_env;
    while (*p != '\0') {
        const char *colon = strchr(p, ':');
        size_t dlen = (colon != NULL) ? (size_t)(colon - p) : strlen(p);
        char dir_buf[PATH_MAX];
        if (dlen == 0) {
            dir_buf[0] = '.';
            dir_buf[1] = '\0';
        } else if (dlen < sizeof(dir_buf)) {
            memcpy(dir_buf, p, dlen);
            dir_buf[dlen] = '\0';
        } else {
            if (colon == NULL) {
                break;
            }
            p = colon + 1;
            continue;
        }
        char cand[PATH_MAX];
        if (aq_join_path(dir_buf, cmd, cand, sizeof(cand))) {
            struct stat st;
            if (stat(cand, &st) == 0 && !S_ISDIR(st.st_mode) && access(cand, X_OK) == 0) {
                size_t clen = strlen(cand);
                if (clen + 1U <= out_cap) {
                    memcpy(out, cand, clen + 1U);
                    return true;
                }
            }
        }
        if (colon == NULL) {
            break;
        }
        p = colon + 1;
    }
    return false;
}

static char **aq_get_environ(void) {
#ifdef __APPLE__
    char ***ep = _NSGetEnviron();
    return (ep != NULL) ? *ep : NULL;
#else
    return environ;
#endif
}

static void aq_proc_clear_slot(AqProcSlot *slot) {
    if (slot == NULL) {
        return;
    }
    if (slot->stdout_fd >= 0) {
        close(slot->stdout_fd);
        slot->stdout_fd = -1;
    }
    if (slot->stderr_fd >= 0) {
        close(slot->stderr_fd);
        slot->stderr_fd = -1;
    }
    slot->active = false;
    slot->handle_id = 0;
    slot->pid = -1;
    slot->stdout_utf8.len = 0;
    slot->stderr_utf8.len = 0;
    slot->exited = false;
    slot->exit_code = -1;
    slot->signal_num = 0;
}

static void aq_proc_reap_nonblock(AqNetServer *srv) {
    if (srv == NULL) {
        return;
    }
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        AqProcSlot *slot = &srv->procs[i];
        if (!slot->active || slot->exited || slot->pid <= 0) {
            continue;
        }
        int wstatus = 0;
        pid_t r = waitpid(slot->pid, &wstatus, WNOHANG);
        if (r == slot->pid) {
            slot->exited = true;
            if (WIFEXITED(wstatus)) {
                slot->exit_code = WEXITSTATUS(wstatus);
                slot->signal_num = 0;
            } else if (WIFSIGNALED(wstatus)) {
                slot->exit_code = -1;
                slot->signal_num = WTERMSIG(wstatus);
            } else {
                slot->exit_code = -1;
                slot->signal_num = 0;
            }
        } else if (r < 0 && errno == ECHILD) {
            slot->exited = true;
            slot->exit_code = -1;
            slot->signal_num = 0;
        }
    }
}

static bool aq_proc_read_stream_chunk(
    int *fd_io,
    AqUtf8Pending *pending,
    bool proc_exited,
    uint8_t *buf_out,
    size_t chunk_cap,
    size_t *emitted_out
) {
    *emitted_out = 0;
    if (*fd_io < 0) {
        if (pending->len > 0 && chunk_cap >= (size_t)pending->len) {
            size_t plen = (size_t)pending->len;
            memcpy(buf_out, pending->bytes, plen);
            pending->len = 0;
            *emitted_out = aq_utf8_stream_sanitize(NULL, buf_out, plen, true);
            return *emitted_out > 0;
        }
        return false;
    }
    for (;;) {
        size_t plen = (size_t)pending->len;
        if (plen > 3) {
            plen = 3;
        }
        if (chunk_cap <= plen) {
            return false;
        }
        if (plen > 0) {
            memcpy(buf_out, pending->bytes, plen);
        }
        ssize_t n = read(*fd_io, buf_out + plen, chunk_cap - plen);
        if (n > 0) {
            pending->len = 0;
            size_t emitted = aq_utf8_stream_sanitize(pending, buf_out, plen + (size_t)n, false);
            if (emitted > 0) {
                *emitted_out = emitted;
                return true;
            }
            /* Entire read was an incomplete valid UTF-8 prefix held in `pending`; try more. */
            continue;
        }
        bool reached_eof = false;
        if (n == 0) {
            reached_eof = true;
        } else if (errno == EINTR) {
            continue;
        } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
            if (proc_exited) {
                reached_eof = true;
            } else {
                return false;
            }
        } else {
            reached_eof = true;
        }
        if (reached_eof) {
            close(*fd_io);
            *fd_io = -1;
            if (pending->len > 0 && chunk_cap >= (size_t)pending->len) {
                size_t rem = (size_t)pending->len;
                memcpy(buf_out, pending->bytes, rem);
                pending->len = 0;
                *emitted_out = aq_utf8_stream_sanitize(NULL, buf_out, rem, true);
                return *emitted_out > 0;
            }
            return false;
        }
    }
}

static int32_t aq_proc_try_emit_event(
    AqNetServer *srv,
    uint64_t *proc_handle_out,
    int32_t *proc_exit_code_out,
    int32_t *proc_signal_out,
    uint8_t *buf_out,
    size_t buf_cap,
    size_t *len_out
) {
    size_t chunk_cap = buf_cap < AQ_MAX_PROC_READ_CHUNK ? buf_cap : AQ_MAX_PROC_READ_CHUNK;
    for (size_t k = 0; k < AQ_MAX_PROCS; k++) {
        size_t idx = ((size_t)srv->proc_rr_cursor + k) % AQ_MAX_PROCS;
        AqProcSlot *slot = &srv->procs[idx];
        if (!slot->active) {
            continue;
        }
        if (slot->stdout_fd >= 0 || slot->stdout_utf8.len > 0) {
            size_t emitted = 0;
            if (aq_proc_read_stream_chunk(
                    &slot->stdout_fd,
                    &slot->stdout_utf8,
                    slot->exited,
                    buf_out,
                    chunk_cap,
                    &emitted
                )) {
                if (proc_handle_out != NULL) {
                    *proc_handle_out = slot->handle_id;
                }
                if (len_out != NULL) {
                    *len_out = emitted;
                }
                srv->proc_rr_cursor = (uint32_t)((idx + 1U) % AQ_MAX_PROCS);
                return AQ_EV_PROC_STDOUT;
            }
        }
        if (slot->stderr_fd >= 0 || slot->stderr_utf8.len > 0) {
            size_t emitted = 0;
            if (aq_proc_read_stream_chunk(
                    &slot->stderr_fd,
                    &slot->stderr_utf8,
                    slot->exited,
                    buf_out,
                    chunk_cap,
                    &emitted
                )) {
                if (proc_handle_out != NULL) {
                    *proc_handle_out = slot->handle_id;
                }
                if (len_out != NULL) {
                    *len_out = emitted;
                }
                srv->proc_rr_cursor = (uint32_t)((idx + 1U) % AQ_MAX_PROCS);
                return AQ_EV_PROC_STDERR;
            }
        }
        if (slot->exited
            && slot->stdout_fd < 0
            && slot->stderr_fd < 0
            && slot->stdout_utf8.len == 0
            && slot->stderr_utf8.len == 0) {
            if (proc_handle_out != NULL) {
                *proc_handle_out = slot->handle_id;
            }
            if (proc_exit_code_out != NULL) {
                *proc_exit_code_out = slot->exit_code;
            }
            if (proc_signal_out != NULL) {
                *proc_signal_out = slot->signal_num;
            }
            if (len_out != NULL) {
                *len_out = 0;
            }
            aq_proc_clear_slot(slot);
            srv->proc_rr_cursor = (uint32_t)((idx + 1U) % AQ_MAX_PROCS);
            return AQ_EV_PROC_EXITED;
        }
    }
    return AQ_EV_TIMEOUT;
}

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
) {
    if (handle_out != NULL) {
        *handle_out = 0;
    }
    if (pid_out != NULL) {
        *pid_out = 0;
    }
    if (srv == NULL) {
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    int free_idx = -1;
    for (int i = 0; i < AQ_MAX_PROCS; i++) {
        if (!srv->procs[i].active) {
            free_idx = i;
            break;
        }
    }
    if (free_idx < 0) {
        return AQ_PROC_SPAWN_FULL;
    }

    char cmd_buf[AQ_MAX_CMD_BUF];
    char root_buf[AQ_MAX_PATH_BUF];
    char cwd_buf[AQ_MAX_PATH_BUF];
    char id_buf[AQ_MAX_EXEC_ID_BUF];
    char tok_buf[AQ_MAX_TOKEN_BUF];
    char url_buf[AQ_MAX_URL_BUF];
    char target_real[PATH_MAX];

    if (!aq_copy_cstr(cmd, cmd_len, cmd_buf, sizeof(cmd_buf))
        || !aq_copy_cstr(workspace_root, workspace_root_len, root_buf, sizeof(root_buf))
        || !aq_copy_cstr(exec_id, exec_id_len, id_buf, sizeof(id_buf))
        || !aq_copy_cstr(exec_token, exec_token_len, tok_buf, sizeof(tok_buf))
        || !aq_copy_cstr(engine_url, engine_url_len, url_buf, sizeof(url_buf))) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_INVALID_INPUT;
    }

    if (cwd_rel_len == 0) {
        cwd_buf[0] = '.';
        cwd_buf[1] = '\0';
    } else if (!aq_copy_cstr(cwd_rel, cwd_rel_len, cwd_buf, sizeof(cwd_buf))) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_INVALID_CWD;
    }

    if (!aq_resolve_cwd_in_root(root_buf, cwd_buf, target_real, sizeof(target_real))) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_INVALID_CWD;
    }

    int out_pipe[2] = {-1, -1};
    int err_pipe[2] = {-1, -1};
    if (pipe(out_pipe) != 0) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }
    if (pipe(err_pipe) != 0) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }
    aq_set_cloexec(out_pipe[0]);
    aq_set_cloexec(out_pipe[1]);
    aq_set_cloexec(err_pipe[0]);
    aq_set_cloexec(err_pipe[1]);
    if (!aq_set_nonblock(out_pipe[0]) || !aq_set_nonblock(err_pipe[0])) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    /* Build child environment BEFORE fork() so secrets enter child envp ONLY (NEVER argv,
     * NEVER parent environ, and zero heap allocations between fork() and execve()). */
    char **parent_env = aq_get_environ();
    size_t env_count = 0;
    if (parent_env != NULL) {
        for (size_t i = 0; parent_env[i] != NULL; i++) {
            if (!aq_env_key_excluded(parent_env[i])) {
                env_count++;
            }
        }
    }

    size_t tok_kv_len = 14U + strlen(tok_buf) + 1U;
    size_t url_kv_len = 14U + strlen(url_buf) + 1U;
    size_t id_kv_len = 16U + strlen(id_buf) + 1U;
    char *tok_kv = (char *)malloc(tok_kv_len);
    char *url_kv = (char *)malloc(url_kv_len);
    char *id_kv = (char *)malloc(id_kv_len);
    char **child_envp = (char **)calloc(env_count + 4U, sizeof(char *));
    if (tok_kv == NULL || url_kv == NULL || id_kv == NULL || child_envp == NULL) {
        if (tok_kv != NULL) {
            aq_secure_zero(tok_kv, tok_kv_len);
            free(tok_kv);
        }
        free(url_kv);
        free(id_kv);
        free(child_envp);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }
    snprintf(tok_kv, tok_kv_len, "AQ_EXEC_TOKEN=%s", tok_buf);
    snprintf(url_kv, url_kv_len, "AQ_ENGINE_URL=%s", url_buf);
    snprintf(id_kv, id_kv_len, "AQ_EXECUTION_ID=%s", id_buf);
    aq_secure_zero(tok_buf, sizeof(tok_buf));

    size_t epos = 0;
    if (parent_env != NULL) {
        for (size_t i = 0; parent_env[i] != NULL; i++) {
            if (!aq_env_key_excluded(parent_env[i])) {
                child_envp[epos++] = parent_env[i];
            }
        }
    }
    child_envp[epos++] = tok_kv;
    child_envp[epos++] = url_kv;
    child_envp[epos++] = id_kv;
    child_envp[epos] = NULL;

    char *child_argv[4];
    child_argv[0] = (char *)"/bin/sh";
    child_argv[1] = (char *)"-c";
    child_argv[2] = cmd_buf;
    child_argv[3] = NULL;

    pid_t pid = fork();
    if (pid < 0) {
        aq_secure_zero(tok_kv, tok_kv_len);
        free(tok_kv);
        free(url_kv);
        free(id_kv);
        free(child_envp);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    if (pid == 0) {
        /* Dedicated process group for clean grandchild termination on cancel/timeout. */
        (void)setpgid(0, 0);

        /* Restore default signal dispositions in child. */
        signal(SIGTERM, SIG_DFL);
        signal(SIGINT, SIG_DFL);
        signal(SIGPIPE, SIG_DFL);
        signal(SIGCHLD, SIG_DFL);

        int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) {
            (void)dup2(devnull, STDIN_FILENO);
            if (devnull > STDERR_FILENO) {
                close(devnull);
            }
        } else {
            close(STDIN_FILENO);
        }
        (void)dup2(out_pipe[1], STDOUT_FILENO);
        (void)dup2(err_pipe[1], STDERR_FILENO);

        /* Close all non-stdio FDs so child NEVER inherits engine.lock, sockets, or SQLite FDs. */
        if (srv->lock_fd > STDERR_FILENO) {
            close(srv->lock_fd);
        }
        if (srv->unix_fd > STDERR_FILENO) {
            close(srv->unix_fd);
        }
        if (srv->tcp_fd > STDERR_FILENO) {
            close(srv->tcp_fd);
        }
        for (int fd = 3; fd < 1024; fd++) {
            close(fd);
        }

        if (chdir(target_real) != 0) {
            _exit(126);
        }
        execve("/bin/sh", child_argv, child_envp);
        _exit(127);
    }

    /* Parent: race-free process group assignment, wipe secret buffer, record slot. */
    (void)setpgid(pid, pid);
    close(out_pipe[1]);
    close(err_pipe[1]);
    aq_secure_zero(tok_kv, tok_kv_len);
    free(tok_kv);
    free(url_kv);
    free(id_kv);
    free(child_envp);

    srv->next_proc_handle++;
    if (srv->next_proc_handle == 0) {
        srv->next_proc_handle = 1;
    }
    AqProcSlot *slot = &srv->procs[free_idx];
    slot->active = true;
    slot->handle_id = srv->next_proc_handle;
    slot->pid = pid;
    slot->stdout_fd = out_pipe[0];
    slot->stderr_fd = err_pipe[0];
    slot->stdout_utf8.len = 0;
    slot->stderr_utf8.len = 0;
    slot->exited = false;
    slot->exit_code = -1;
    slot->signal_num = 0;

    if (handle_out != NULL) {
        *handle_out = slot->handle_id;
    }
    if (pid_out != NULL) {
        *pid_out = (uint32_t)pid;
    }
    return AQ_PROC_SPAWN_OK;
}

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
) {
    if (handle_out != NULL) {
        *handle_out = 0;
    }
    if (pid_out != NULL) {
        *pid_out = 0;
    }
    if (srv == NULL) {
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    int free_idx = -1;
    for (int i = 0; i < AQ_MAX_PROCS; i++) {
        if (!srv->procs[i].active) {
            free_idx = i;
            break;
        }
    }
    if (free_idx < 0) {
        return AQ_PROC_SPAWN_FULL;
    }

    if (argc_extra > AQ_MAX_TURN_ARGS || prompt_len > AQ_MAX_PROMPT_BYTES) {
        return AQ_PROC_SPAWN_INVALID_INPUT;
    }
    if (prompt_len > 0 && (prompt == NULL || memchr(prompt, 0, prompt_len) != NULL)) {
        return AQ_PROC_SPAWN_INVALID_INPUT;
    }

    char cmd_buf[AQ_MAX_CMD_BUF];
    char root_buf[AQ_MAX_PATH_BUF];
    char cwd_buf[AQ_MAX_PATH_BUF];
    char id_buf[AQ_MAX_EXEC_ID_BUF];
    char tok_buf[AQ_MAX_TOKEN_BUF];
    char url_buf[AQ_MAX_URL_BUF];
    char turn_buf[AQ_MAX_EXEC_ID_BUF];
    char agent_buf[AQ_MAX_EXEC_ID_BUF];
    char target_real[PATH_MAX];
    char exec_path[PATH_MAX];

    if (!aq_copy_cstr(cmd, cmd_len, cmd_buf, sizeof(cmd_buf))
        || !aq_copy_cstr(workspace_root, workspace_root_len, root_buf, sizeof(root_buf))
        || !aq_copy_cstr(exec_id, exec_id_len, id_buf, sizeof(id_buf))
        || !aq_copy_cstr(exec_token, exec_token_len, tok_buf, sizeof(tok_buf))
        || !aq_copy_cstr(engine_url, engine_url_len, url_buf, sizeof(url_buf))
        || !aq_copy_cstr(turn_id, turn_id_len, turn_buf, sizeof(turn_buf))
        || !aq_copy_cstr(agent_id, agent_id_len, agent_buf, sizeof(agent_buf))) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_INVALID_INPUT;
    }

    if (cwd_rel_len == 0) {
        cwd_buf[0] = '.';
        cwd_buf[1] = '\0';
    } else if (!aq_copy_cstr(cwd_rel, cwd_rel_len, cwd_buf, sizeof(cwd_buf))) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_INVALID_CWD;
    }

    if (!aq_resolve_cwd_in_root(root_buf, cwd_buf, target_real, sizeof(target_real))) {
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_INVALID_CWD;
    }

    char *args_copy = NULL;
    char *direct_argv[AQ_MAX_TURN_ARGS + 2];
    char *shell_argv[4];
    char **chosen_argv = NULL;
    const char *chosen_exec = NULL;

    if (argc_extra == 0) {
        shell_argv[0] = (char *)"/bin/sh";
        shell_argv[1] = (char *)"-c";
        shell_argv[2] = cmd_buf;
        shell_argv[3] = NULL;
        chosen_argv = shell_argv;
        chosen_exec = "/bin/sh";
    } else {
        if (args_nul == NULL || args_nul_len == 0) {
            aq_secure_zero(tok_buf, sizeof(tok_buf));
            return AQ_PROC_SPAWN_INVALID_INPUT;
        }
        if (!aq_resolve_executable_path(cmd_buf, exec_path, sizeof(exec_path))) {
            aq_secure_zero(tok_buf, sizeof(tok_buf));
            return AQ_PROC_SPAWN_INVALID_INPUT;
        }
        args_copy = (char *)malloc(args_nul_len + 1U);
        if (args_copy == NULL) {
            aq_secure_zero(tok_buf, sizeof(tok_buf));
            return AQ_PROC_SPAWN_SYS_ERR;
        }
        memcpy(args_copy, args_nul, args_nul_len);
        args_copy[args_nul_len] = '\0';

        direct_argv[0] = cmd_buf;
        size_t pos = 0;
        for (size_t ai = 0; ai < argc_extra; ai++) {
            if (pos >= args_nul_len) {
                free(args_copy);
                aq_secure_zero(tok_buf, sizeof(tok_buf));
                return AQ_PROC_SPAWN_INVALID_INPUT;
            }
            direct_argv[ai + 1U] = args_copy + pos;
            void *z = memchr(args_copy + pos, 0, args_nul_len - pos);
            if (z == NULL) {
                free(args_copy);
                aq_secure_zero(tok_buf, sizeof(tok_buf));
                return AQ_PROC_SPAWN_INVALID_INPUT;
            }
            pos = (size_t)((char *)z - args_copy) + 1U;
        }
        direct_argv[argc_extra + 1U] = NULL;
        chosen_argv = direct_argv;
        chosen_exec = exec_path;
    }

    int out_pipe[2] = {-1, -1};
    int err_pipe[2] = {-1, -1};
    if (pipe(out_pipe) != 0) {
        free(args_copy);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }
    if (pipe(err_pipe) != 0) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        free(args_copy);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }
    aq_set_cloexec(out_pipe[0]);
    aq_set_cloexec(out_pipe[1]);
    aq_set_cloexec(err_pipe[0]);
    aq_set_cloexec(err_pipe[1]);
    if (!aq_set_nonblock(out_pipe[0]) || !aq_set_nonblock(err_pipe[0])) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        free(args_copy);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    char **parent_env = aq_get_environ();
    size_t env_count = 0;
    if (parent_env != NULL) {
        for (size_t i = 0; parent_env[i] != NULL; i++) {
            if (!aq_env_key_excluded(parent_env[i])) {
                env_count++;
            }
        }
    }

    size_t tok_kv_len = 14U + strlen(tok_buf) + 1U;
    size_t url_kv_len = 14U + strlen(url_buf) + 1U;
    size_t id_kv_len = 16U + strlen(id_buf) + 1U;
    size_t turn_kv_len = 11U + strlen(turn_buf) + 1U;
    size_t agent_kv_len = 12U + strlen(agent_buf) + 1U;
    size_t prompt_kv_len = 10U + prompt_len + 1U;

    char *tok_kv = (char *)malloc(tok_kv_len);
    char *url_kv = (char *)malloc(url_kv_len);
    char *id_kv = (char *)malloc(id_kv_len);
    char *turn_kv = (char *)malloc(turn_kv_len);
    char *agent_kv = (char *)malloc(agent_kv_len);
    char *prompt_kv = (char *)malloc(prompt_kv_len);
    char **child_envp = (char **)calloc(env_count + 7U, sizeof(char *));
    if (tok_kv == NULL || url_kv == NULL || id_kv == NULL || turn_kv == NULL
        || agent_kv == NULL || prompt_kv == NULL || child_envp == NULL) {
        if (tok_kv != NULL) {
            aq_secure_zero(tok_kv, tok_kv_len);
            free(tok_kv);
        }
        free(url_kv);
        free(id_kv);
        free(turn_kv);
        free(agent_kv);
        free(prompt_kv);
        free(child_envp);
        free(args_copy);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        aq_secure_zero(tok_buf, sizeof(tok_buf));
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    snprintf(tok_kv, tok_kv_len, "AQ_EXEC_TOKEN=%s", tok_buf);
    snprintf(url_kv, url_kv_len, "AQ_ENGINE_URL=%s", url_buf);
    snprintf(id_kv, id_kv_len, "AQ_EXECUTION_ID=%s", id_buf);
    snprintf(turn_kv, turn_kv_len, "AQ_TURN_ID=%s", turn_buf);
    snprintf(agent_kv, agent_kv_len, "AQ_AGENT_ID=%s", agent_buf);
    memcpy(prompt_kv, "AQ_PROMPT=", 10U);
    if (prompt_len > 0) {
        memcpy(prompt_kv + 10U, prompt, prompt_len);
    }
    prompt_kv[10U + prompt_len] = '\0';
    aq_secure_zero(tok_buf, sizeof(tok_buf));

    size_t epos = 0;
    if (parent_env != NULL) {
        for (size_t i = 0; parent_env[i] != NULL; i++) {
            if (!aq_env_key_excluded(parent_env[i])) {
                child_envp[epos++] = parent_env[i];
            }
        }
    }
    child_envp[epos++] = tok_kv;
    child_envp[epos++] = url_kv;
    child_envp[epos++] = id_kv;
    child_envp[epos++] = turn_kv;
    child_envp[epos++] = agent_kv;
    child_envp[epos++] = prompt_kv;
    child_envp[epos] = NULL;

    pid_t pid = fork();
    if (pid < 0) {
        aq_secure_zero(tok_kv, tok_kv_len);
        free(tok_kv);
        free(url_kv);
        free(id_kv);
        free(turn_kv);
        free(agent_kv);
        free(prompt_kv);
        free(child_envp);
        free(args_copy);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        return AQ_PROC_SPAWN_SYS_ERR;
    }

    if (pid == 0) {
        (void)setpgid(0, 0);
        signal(SIGTERM, SIG_DFL);
        signal(SIGINT, SIG_DFL);
        signal(SIGPIPE, SIG_DFL);
        signal(SIGCHLD, SIG_DFL);

        int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) {
            (void)dup2(devnull, STDIN_FILENO);
            if (devnull > STDERR_FILENO) {
                close(devnull);
            }
        } else {
            close(STDIN_FILENO);
        }
        (void)dup2(out_pipe[1], STDOUT_FILENO);
        (void)dup2(err_pipe[1], STDERR_FILENO);

        if (srv->lock_fd > STDERR_FILENO) {
            close(srv->lock_fd);
        }
        if (srv->unix_fd > STDERR_FILENO) {
            close(srv->unix_fd);
        }
        if (srv->tcp_fd > STDERR_FILENO) {
            close(srv->tcp_fd);
        }
        for (int fd = 3; fd < 1024; fd++) {
            close(fd);
        }

        if (chdir(target_real) != 0) {
            _exit(126);
        }
        execve(chosen_exec, chosen_argv, child_envp);
        _exit(127);
    }

    (void)setpgid(pid, pid);
    close(out_pipe[1]);
    close(err_pipe[1]);
    aq_secure_zero(tok_kv, tok_kv_len);
    free(tok_kv);
    free(url_kv);
    free(id_kv);
    free(turn_kv);
    free(agent_kv);
    free(prompt_kv);
    free(child_envp);
    free(args_copy);

    srv->next_proc_handle++;
    if (srv->next_proc_handle == 0) {
        srv->next_proc_handle = 1;
    }
    AqProcSlot *slot = &srv->procs[free_idx];
    slot->active = true;
    slot->handle_id = srv->next_proc_handle;
    slot->pid = pid;
    slot->stdout_fd = out_pipe[0];
    slot->stderr_fd = err_pipe[0];
    slot->stdout_utf8.len = 0;
    slot->stderr_utf8.len = 0;
    slot->exited = false;
    slot->exit_code = -1;
    slot->signal_num = 0;

    if (handle_out != NULL) {
        *handle_out = slot->handle_id;
    }
    if (pid_out != NULL) {
        *pid_out = (uint32_t)pid;
    }
    return AQ_PROC_SPAWN_OK;
}

int32_t aq_net_proc_signal_group(
    AqNetServer *srv,
    uint64_t handle_id,
    bool use_sigkill
) {
    if (srv == NULL || handle_id == 0) {
        return -1;
    }
    int signo = use_sigkill ? SIGKILL : SIGTERM;
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        AqProcSlot *slot = &srv->procs[i];
        if (!slot->active || slot->handle_id != handle_id) {
            continue;
        }
        if (slot->exited || slot->pid <= 1) {
            return 0;
        }
        if (kill(-slot->pid, signo) != 0 && errno != ESRCH) {
            return -1;
        }
        return 0;
    }
    return -1;
}

uint64_t aq_net_proc_active_count(const AqNetServer *srv) {
    if (srv == NULL) {
        return 0;
    }
    uint64_t count = 0;
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        if (srv->procs[i].active) {
            count++;
        }
    }
    return count;
}

void aq_net_proc_kill_all_and_reap(AqNetServer *srv, uint32_t grace_ms) {
    if (srv == NULL) {
        return;
    }
    bool any = false;
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        AqProcSlot *slot = &srv->procs[i];
        if (slot->active && !slot->exited && slot->pid > 1) {
            (void)kill(-slot->pid, SIGTERM);
            any = true;
        }
    }
    if (any) {
        uint64_t deadline = aq_net_monotonic_ms() + (uint64_t)grace_ms;
        while (aq_net_monotonic_ms() < deadline) {
            aq_proc_reap_nonblock(srv);
            bool still_alive = false;
            for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
                if (srv->procs[i].active && !srv->procs[i].exited) {
                    still_alive = true;
                    break;
                }
            }
            if (!still_alive) {
                break;
            }
            struct timespec ts;
            ts.tv_sec = 0;
            ts.tv_nsec = 10000000L; /* 10 ms */
            (void)nanosleep(&ts, NULL);
        }
        for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
            AqProcSlot *slot = &srv->procs[i];
            if (slot->active && !slot->exited && slot->pid > 1) {
                (void)kill(-slot->pid, SIGKILL);
            }
        }
    }
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        AqProcSlot *slot = &srv->procs[i];
        if (slot->active) {
            if (!slot->exited && slot->pid > 0) {
                int wstatus = 0;
                while (waitpid(slot->pid, &wstatus, 0) < 0 && errno == EINTR) {
                }
            }
            aq_proc_clear_slot(slot);
        }
    }
}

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
) {
    if (client_fd_out != NULL) {
        *client_fd_out = -1;
    }
    if (proc_handle_out != NULL) {
        *proc_handle_out = 0;
    }
    if (proc_exit_code_out != NULL) {
        *proc_exit_code_out = -1;
    }
    if (proc_signal_out != NULL) {
        *proc_signal_out = 0;
    }
    if (len_out != NULL) {
        *len_out = 0;
    }
    if (srv == NULL || buf_out == NULL || buf_cap < 256) {
        return AQ_EV_ERR;
    }
    if (g_stop_requested) {
        return AQ_EV_SIGNAL_STOP;
    }

    if (g_chld_pending) {
        g_chld_pending = 0;
        if (g_chld_pipe[0] >= 0) {
            uint8_t drain[32];
            while (read(g_chld_pipe[0], drain, sizeof(drain)) > 0) {
            }
        }
        aq_proc_reap_nonblock(srv);
    }

    bool has_exited_proc = false;
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        if (srv->procs[i].active && srv->procs[i].exited) {
            has_exited_proc = true;
            break;
        }
    }

    struct pollfd pfds[4 + AQ_MAX_SSE_CLIENTS + (2 * AQ_MAX_PROCS)];
    nfds_t nfds = 0;
    int sig_idx = -1;
    int chld_idx = -1;
    int unix_idx = -1;
    int tcp_idx = -1;

    if (g_sig_pipe[0] >= 0) {
        sig_idx = (int)nfds;
        pfds[nfds].fd = g_sig_pipe[0];
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        nfds++;
    }
    if (g_chld_pipe[0] >= 0) {
        chld_idx = (int)nfds;
        pfds[nfds].fd = g_chld_pipe[0];
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        nfds++;
    }
    if (srv->unix_fd >= 0) {
        unix_idx = (int)nfds;
        pfds[nfds].fd = srv->unix_fd;
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        nfds++;
    }
    if (srv->tcp_fd >= 0) {
        tcp_idx = (int)nfds;
        pfds[nfds].fd = srv->tcp_fd;
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        nfds++;
    }

    size_t sse_base = (size_t)nfds;
    size_t sse_polled = srv->sse_count;
    for (size_t i = 0; i < sse_polled; i++) {
        AqSseClient *c = &srv->sse_clients[i];
        pfds[nfds].fd = c->fd;
        pfds[nfds].events = POLLIN | (c->out_off < c->out_len ? POLLOUT : 0);
        pfds[nfds].revents = 0;
        nfds++;
    }

    size_t proc_base = (size_t)nfds;
    size_t proc_polled = 0;
    for (size_t i = 0; i < AQ_MAX_PROCS; i++) {
        AqProcSlot *slot = &srv->procs[i];
        if (!slot->active) {
            continue;
        }
        if (slot->stdout_fd >= 0) {
            pfds[nfds].fd = slot->stdout_fd;
            pfds[nfds].events = POLLIN;
            pfds[nfds].revents = 0;
            nfds++;
            proc_polled++;
        }
        if (slot->stderr_fd >= 0) {
            pfds[nfds].fd = slot->stderr_fd;
            pfds[nfds].events = POLLIN;
            pfds[nfds].revents = 0;
            nfds++;
            proc_polled++;
        }
    }

    int effective_timeout = has_exited_proc ? 0 : timeout_ms;
    int prc = poll(pfds, nfds, effective_timeout);
    if (g_stop_requested) {
        return AQ_EV_SIGNAL_STOP;
    }
    if (prc < 0) {
        if (errno == EINTR) {
            if (g_stop_requested) {
                return AQ_EV_SIGNAL_STOP;
            }
            if (g_chld_pending) {
                g_chld_pending = 0;
                aq_proc_reap_nonblock(srv);
                int32_t pev = aq_proc_try_emit_event(
                    srv,
                    proc_handle_out,
                    proc_exit_code_out,
                    proc_signal_out,
                    buf_out,
                    buf_cap,
                    len_out
                );
                if (pev != AQ_EV_TIMEOUT) {
                    return pev;
                }
            }
            return AQ_EV_TIMEOUT;
        }
        return AQ_EV_ERR;
    }

    if (sig_idx >= 0 && (pfds[sig_idx].revents & POLLIN)) {
        uint8_t drain[32];
        while (read(g_sig_pipe[0], drain, sizeof(drain)) > 0) {
        }
        return AQ_EV_SIGNAL_STOP;
    }

    bool chld_woke = false;
    if (chld_idx >= 0 && (pfds[chld_idx].revents & POLLIN)) {
        uint8_t drain[32];
        while (read(g_chld_pipe[0], drain, sizeof(drain)) > 0) {
        }
        g_chld_pending = 0;
        aq_proc_reap_nonblock(srv);
        chld_woke = true;
    }

    /* Sweep persistent SSE subscribers for disconnects (POLLHUP/POLLERR/EOF) and write flushes. */
    bool sse_removed = false;
    for (size_t i = 0; i < sse_polled; i++) {
        short rev = pfds[sse_base + i].revents;
        if (rev == 0) {
            continue;
        }
        AqSseClient *c = &srv->sse_clients[i];
        if (rev & (POLLERR | POLLHUP | POLLNVAL)) {
            aq_sse_free_client(c);
            sse_removed = true;
            continue;
        }
        if ((rev & POLLOUT) && c->out_off < c->out_len) {
            if (!aq_sse_flush(c)) {
                aq_sse_free_client(c);
                sse_removed = true;
                continue;
            }
        }
        if (rev & POLLIN) {
            uint8_t discard[256];
            bool dead = false;
            for (;;) {
                ssize_t n = recv(c->fd, discard, sizeof(discard), MSG_DONTWAIT);
                if (n == 0) {
                    dead = true;
                    break;
                }
                if (n < 0) {
                    if (errno == EINTR) {
                        continue;
                    }
                    if (errno == EAGAIN || errno == EWOULDBLOCK) {
                        break;
                    }
                    dead = true;
                    break;
                }
            }
            if (dead) {
                aq_sse_free_client(c);
                sse_removed = true;
            }
        }
    }
    if (sse_removed) {
        aq_sse_compact(srv);
    }

    bool proc_pipe_ready = false;
    bool proc_pipe_hup = false;
    for (size_t i = 0; i < proc_polled; i++) {
        short rev = pfds[proc_base + i].revents;
        if (rev != 0) {
            proc_pipe_ready = true;
            if (rev & (POLLHUP | POLLERR | POLLNVAL)) {
                proc_pipe_hup = true;
            }
        }
    }
    if (proc_pipe_hup) {
        aq_proc_reap_nonblock(srv);
    }

    bool proc_ready = proc_pipe_ready || chld_woke || has_exited_proc;
    bool unix_ready = (unix_idx >= 0 && (pfds[unix_idx].revents & POLLIN) != 0);
    bool tcp_ready = (tcp_idx >= 0 && (pfds[tcp_idx].revents & POLLIN) != 0);
    bool net_ready = unix_ready || tcp_ready;

    /* Fair anti-starvation scheduling: prioritize HTTP/control requests so noisy child pipes
     * never starve GET /v1/status or MCP, while yielding 1 bounded proc tick every 3 net ticks. */
    if (net_ready) {
        if (proc_ready && srv->net_streak >= 3) {
            int32_t pev = aq_proc_try_emit_event(
                srv,
                proc_handle_out,
                proc_exit_code_out,
                proc_signal_out,
                buf_out,
                buf_cap,
                len_out
            );
            if (pev != AQ_EV_TIMEOUT) {
                srv->net_streak = 0;
                return pev;
            }
        }
        if (srv->net_streak < 255) {
            srv->net_streak++;
        }
        if (unix_ready && tcp_ready) {
            srv->rr_toggle ^= 1U;
            if (srv->rr_toggle == 0) {
                return aq_accept_control_req(srv, client_fd_out, buf_out, buf_cap, len_out);
            }
            return aq_accept_http_req(srv, client_fd_out, buf_out, buf_cap, len_out);
        }
        if (unix_ready) {
            return aq_accept_control_req(srv, client_fd_out, buf_out, buf_cap, len_out);
        }
        return aq_accept_http_req(srv, client_fd_out, buf_out, buf_cap, len_out);
    }

    srv->net_streak = 0;
    if (proc_ready) {
        int32_t pev = aq_proc_try_emit_event(
            srv,
            proc_handle_out,
            proc_exit_code_out,
            proc_signal_out,
            buf_out,
            buf_cap,
            len_out
        );
        if (pev != AQ_EV_TIMEOUT) {
            return pev;
        }
    }

    return AQ_EV_TIMEOUT;
}

static uint64_t aq_sse_extract_frame_seq(const uint8_t *frame, size_t frame_len) {
    size_t pos = 0;
    while (pos < frame_len) {
        size_t end = pos;
        while (end < frame_len && frame[end] != '\n') {
            end++;
        }
        size_t lend = end;
        if (lend > pos && frame[lend - 1] == '\r') {
            lend--;
        }
        if (lend - pos > 4 && memcmp(frame + pos, "id: ", 4) == 0) {
            size_t dstart = pos + 4;
            size_t dlen = lend - dstart;
            if (dlen > 0 && dlen <= 20) {
                uint64_t acc = 0;
                bool ok = true;
                for (size_t i = dstart; i < lend; i++) {
                    uint8_t c = frame[i];
                    if (c < '0' || c > '9') {
                        ok = false;
                        break;
                    }
                    uint64_t d = (uint64_t)(c - '0');
                    if (acc > 1844674407370955161ULL
                        || (acc == 1844674407370955161ULL && d > 5ULL)) {
                        ok = false;
                        break;
                    }
                    acc = acc * 10ULL + d;
                }
                if (ok) {
                    return acc;
                }
            }
        }
        pos = (end < frame_len) ? (end + 1U) : frame_len;
    }
    return 0;
}

int32_t aq_net_sse_register(
    AqNetServer *srv,
    int32_t client_fd,
    const uint8_t *initial_data,
    size_t initial_len,
    uint64_t initial_seq
) {
    if (srv == NULL || client_fd < 0) {
        if (client_fd >= 0) {
            close(client_fd);
        }
        return -1;
    }
    if (srv->sse_count >= AQ_MAX_SSE_CLIENTS) {
        close(client_fd);
        return -1;
    }
    if (!aq_set_nonblock(client_fd)) {
        close(client_fd);
        return -1;
    }
    AqSseClient *slot = &srv->sse_clients[srv->sse_count];
    memset(slot, 0, sizeof(AqSseClient));
    slot->fd = client_fd;
    slot->last_sent_seq = initial_seq;
    if (initial_data != NULL && initial_len > 0) {
        if (!aq_sse_send_nonblock(slot, initial_data, initial_len)) {
            aq_sse_free_client(slot);
            return -1;
        }
    }
    srv->sse_count++;
    return 0;
}

uint64_t aq_net_sse_broadcast(
    AqNetServer *srv,
    const uint8_t *data,
    size_t len
) {
    if (srv == NULL) {
        return 0;
    }
    if (data == NULL || len == 0) {
        return (uint64_t)srv->sse_count;
    }
    bool removed = false;
    size_t pos = 0;
    while (pos < len) {
        size_t fend = pos;
        bool found_sep = false;
        while (fend + 1 < len) {
            if (data[fend] == '\n' && data[fend + 1] == '\n') {
                fend += 2;
                found_sep = true;
                break;
            }
            fend++;
        }
        if (!found_sep) {
            fend = len;
        }
        const uint8_t *fptr = data + pos;
        size_t flen = fend - pos;
        uint64_t fseq = aq_sse_extract_frame_seq(fptr, flen);
        for (size_t i = 0; i < srv->sse_count; i++) {
            AqSseClient *c = &srv->sse_clients[i];
            if (c->fd < 0) {
                continue;
            }
            if (fseq > 0 && fseq <= c->last_sent_seq) {
                continue;
            }
            if (!aq_sse_send_nonblock(c, fptr, flen)) {
                aq_sse_free_client(c);
                removed = true;
            } else if (fseq > c->last_sent_seq) {
                c->last_sent_seq = fseq;
            }
        }
        pos = fend;
    }
    if (removed) {
        aq_sse_compact(srv);
    }
    return (uint64_t)srv->sse_count;
}

uint64_t aq_net_sse_client_count(const AqNetServer *srv) {
    if (srv == NULL) {
        return 0;
    }
    return (uint64_t)srv->sse_count;
}

int32_t aq_net_send_and_close(
    int32_t client_fd,
    const uint8_t *data,
    size_t len
) {
    if (client_fd < 0) {
        return -1;
    }
    int32_t rc = 0;
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(client_fd, data + sent, len - sent, 0);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            rc = -1;
            break;
        }
        if (n == 0) {
            rc = -1;
            break;
        }
        sent += (size_t)n;
    }
    close(client_fd);
    return rc;
}

void aq_net_close_fd(int32_t client_fd) {
    if (client_fd >= 0) {
        close(client_fd);
    }
}

void aq_net_stop_and_cleanup(AqNetServer *srv) {
    if (srv == NULL) {
        return;
    }
    aq_net_proc_kill_all_and_reap(srv, 100);
    for (size_t i = 0; i < srv->sse_count; i++) {
        aq_sse_free_client(&srv->sse_clients[i]);
    }
    srv->sse_count = 0;
    if (srv->unix_fd >= 0) {
        close(srv->unix_fd);
        srv->unix_fd = -1;
    }
    if (srv->tcp_fd >= 0) {
        close(srv->tcp_fd);
        srv->tcp_fd = -1;
    }
    if (srv->sock_path[0] != '\0') {
        (void)unlink(srv->sock_path);
    }
    if (srv->inst_path[0] != '\0') {
        (void)unlink(srv->inst_path);
    }
    if (srv->lock_fd >= 0) {
        /* Unlink lock file while still holding LOCK_EX to prevent races. */
        if (srv->lock_path[0] != '\0') {
            (void)unlink(srv->lock_path);
        }
        (void)flock(srv->lock_fd, LOCK_UN);
        close(srv->lock_fd);
        srv->lock_fd = -1;
    }
    free(srv);
}

bool aq_net_sha256_hex(
    const uint8_t *data,
    size_t len,
    uint8_t *hex_out64
) {
    static const char k_hex[] = "0123456789abcdef";
    if (hex_out64 == NULL) {
        return false;
    }
    if (data == NULL && len > 0) {
        return false;
    }
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data != NULL ? data : (const uint8_t *)"", (CC_LONG)len, digest);
    for (size_t i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) {
        hex_out64[i * 2U] = (uint8_t)k_hex[(digest[i] >> 4U) & 0x0FU];
        hex_out64[i * 2U + 1U] = (uint8_t)k_hex[digest[i] & 0x0FU];
    }
    return true;
}

bool aq_net_random_hex(
    size_t num_bytes,
    uint8_t *hex_out,
    size_t hex_cap
) {
    static const char k_hex[] = "0123456789abcdef";
    if (hex_out == NULL || num_bytes == 0 || num_bytes > 64 || hex_cap < num_bytes * 2U) {
        return false;
    }
    uint8_t raw[64];
    arc4random_buf(raw, num_bytes);
    for (size_t i = 0; i < num_bytes; i++) {
        hex_out[i * 2U] = (uint8_t)k_hex[(raw[i] >> 4U) & 0x0FU];
        hex_out[i * 2U + 1U] = (uint8_t)k_hex[raw[i] & 0x0FU];
    }
    return true;
}

int64_t aq_net_getenv(
    const uint8_t *name,
    size_t name_len,
    uint8_t *out,
    size_t out_cap
) {
    char key[AQ_MAX_ENV_NAME];
    if (!aq_copy_cstr(name, name_len, key, sizeof(key))) {
        return -1;
    }
    const char *val = getenv(key);
    if (val == NULL) {
        return -1;
    }
    size_t vlen = strlen(val);
    if (vlen > out_cap) {
        return -1;
    }
    if (vlen > 0) {
        if (out == NULL) {
            return -1;
        }
        memcpy(out, val, vlen);
    }
    return (int64_t)vlen;
}

void aq_net_write_stderr(const uint8_t *buf, size_t len) {
    if (buf == NULL || len == 0) {
        return;
    }
    (void)aq_write_all_fd(STDERR_FILENO, buf, len);
}
