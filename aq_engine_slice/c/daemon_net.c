#include "../c.h"

#include <CommonCrypto/CommonDigest.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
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
#include <time.h>
#include <unistd.h>

#define AQ_MAX_PATH_BUF 4096
#define AQ_MAX_ENV_NAME 256
#define AQ_MAX_SSE_OUTBUF 262144

typedef struct AqSseClient {
    int fd;
    uint8_t *out_buf;
    size_t out_len;
    size_t out_cap;
    size_t out_off;
} AqSseClient;

struct AqNetServer {
    int lock_fd;
    int unix_fd;
    int tcp_fd;
    uint16_t bound_port;
    uint8_t rr_toggle;
    size_t sse_count;
    AqSseClient sse_clients[AQ_MAX_SSE_CLIENTS];
    char lock_path[AQ_MAX_PATH_BUF];
    char sock_path[AQ_MAX_PATH_BUF];
    char inst_path[AQ_MAX_PATH_BUF];
};

static volatile sig_atomic_t g_stop_requested = 0;
static int g_sig_pipe[2] = {-1, -1};

static void aq_signal_handler(int signo) {
    (void)signo;
    g_stop_requested = 1;
    int fd = g_sig_pipe[1];
    if (fd >= 0) {
        uint8_t b = 1;
        ssize_t ignored = write(fd, &b, 1);
        (void)ignored;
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

static void aq_init_signals(void) {
    g_stop_requested = 0;
    signal(SIGPIPE, SIG_IGN);
    if (g_sig_pipe[0] < 0) {
        if (pipe(g_sig_pipe) == 0) {
            for (int i = 0; i < 2; i++) {
                int fl = fcntl(g_sig_pipe[i], F_GETFL, 0);
                if (fl >= 0) {
                    (void)fcntl(g_sig_pipe[i], F_SETFL, fl | O_NONBLOCK);
                }
                int fdfl = fcntl(g_sig_pipe[i], F_GETFD, 0);
                if (fdfl >= 0) {
                    (void)fcntl(g_sig_pipe[i], F_SETFD, fdfl | FD_CLOEXEC);
                }
            }
        }
    } else {
        uint8_t drain[32];
        while (read(g_sig_pipe[0], drain, sizeof(drain)) > 0) {
        }
    }
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = aq_signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    (void)sigaction(SIGTERM, &sa, NULL);
    (void)sigaction(SIGINT, &sa, NULL);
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
    srv->sse_count = 0;
    for (size_t i = 0; i < AQ_MAX_SSE_CLIENTS; i++) {
        srv->sse_clients[i].fd = -1;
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

int32_t aq_net_poll_next(
    AqNetServer *srv,
    int32_t timeout_ms,
    int32_t *client_fd_out,
    uint8_t *buf_out,
    size_t buf_cap,
    size_t *len_out
) {
    if (client_fd_out != NULL) {
        *client_fd_out = -1;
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

    struct pollfd pfds[3 + AQ_MAX_SSE_CLIENTS];
    nfds_t nfds = 0;
    int sig_idx = -1;
    int unix_idx = -1;
    int tcp_idx = -1;

    if (g_sig_pipe[0] >= 0) {
        sig_idx = (int)nfds;
        pfds[nfds].fd = g_sig_pipe[0];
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

    int prc = poll(pfds, nfds, timeout_ms);
    if (g_stop_requested) {
        return AQ_EV_SIGNAL_STOP;
    }
    if (prc < 0) {
        if (errno == EINTR) {
            return g_stop_requested ? AQ_EV_SIGNAL_STOP : AQ_EV_TIMEOUT;
        }
        return AQ_EV_ERR;
    }
    if (prc == 0) {
        return AQ_EV_TIMEOUT;
    }

    if (sig_idx >= 0 && (pfds[sig_idx].revents & POLLIN)) {
        uint8_t drain[32];
        while (read(g_sig_pipe[0], drain, sizeof(drain)) > 0) {
        }
        return AQ_EV_SIGNAL_STOP;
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

    bool unix_ready = (unix_idx >= 0 && (pfds[unix_idx].revents & POLLIN) != 0);
    bool tcp_ready = (tcp_idx >= 0 && (pfds[tcp_idx].revents & POLLIN) != 0);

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
    if (tcp_ready) {
        return aq_accept_http_req(srv, client_fd_out, buf_out, buf_cap, len_out);
    }

    return AQ_EV_TIMEOUT;
}

int32_t aq_net_sse_register(
    AqNetServer *srv,
    int32_t client_fd,
    const uint8_t *initial_data,
    size_t initial_len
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
    for (size_t i = 0; i < srv->sse_count; i++) {
        AqSseClient *c = &srv->sse_clients[i];
        if (!aq_sse_send_nonblock(c, data, len)) {
            aq_sse_free_client(c);
            removed = true;
        }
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
