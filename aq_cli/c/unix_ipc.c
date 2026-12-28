#include "../c.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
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

static bool aq_is_direct_reg_file(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_nlink == 1;
}

static bool aq_is_direct_socket(const struct stat *st) {
    return S_ISSOCK(st->st_mode) && st->st_nlink == 1;
}

static bool aq_same_identity(const struct stat *a, const struct stat *b) {
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino;
}

int64_t aq_ipc_getenv(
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

bool aq_ipc_path_exists(const uint8_t *path, size_t len) {
    char pbuf[AQ_MAX_PATH_BUF];
    if (!aq_copy_cstr(path, len, pbuf, sizeof(pbuf))) {
        return false;
    }
    struct stat st;
    return lstat(pbuf, &st) == 0;
}

int32_t aq_ipc_try_lock_probe(const uint8_t *lock_path, size_t len) {
    char pbuf[AQ_MAX_PATH_BUF];
    if (!aq_copy_cstr(lock_path, len, pbuf, sizeof(pbuf))) {
        return AQ_LOCK_REFUSED;
    }

    struct stat before;
    if (lstat(pbuf, &before) != 0) {
        if (errno == ENOENT) {
            return AQ_LOCK_STOPPED;
        }
        return AQ_LOCK_REFUSED;
    }
    if (!aq_is_direct_reg_file(&before)) {
        return AQ_LOCK_REFUSED;
    }

    int fd = open(pbuf, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) {
        if (errno == ENOENT) {
            return AQ_LOCK_STOPPED;
        }
        return AQ_LOCK_REFUSED;
    }

    struct stat opened;
    if (fstat(fd, &opened) != 0
        || !aq_is_direct_reg_file(&opened)
        || !aq_same_identity(&before, &opened)) {
        close(fd);
        return AQ_LOCK_REFUSED;
    }

    int frc = flock(fd, LOCK_SH | LOCK_NB);
    int saved_errno = (frc == 0) ? 0 : errno;

    struct stat after;
    if (lstat(pbuf, &after) != 0
        || !aq_is_direct_reg_file(&after)
        || !aq_same_identity(&opened, &after)) {
        close(fd);
        return AQ_LOCK_REFUSED;
    }

    close(fd);

    if (frc == 0) {
        return AQ_LOCK_STOPPED;
    }
    if (saved_errno == EWOULDBLOCK || saved_errno == EAGAIN) {
        return AQ_LOCK_HELD;
    }
    return AQ_LOCK_REFUSED;
}

bool aq_ipc_is_pid_alive(uint32_t pid) {
    if (pid == 0) {
        return false;
    }
    int rc = kill((pid_t)pid, 0);
    if (rc == 0) {
        return true;
    }
    return errno == EPERM;
}

int64_t aq_ipc_read_file(
    const uint8_t *path,
    size_t len,
    uint8_t *out,
    size_t cap
) {
    char pbuf[AQ_MAX_PATH_BUF];
    if (!aq_copy_cstr(path, len, pbuf, sizeof(pbuf))) {
        return -1;
    }
    if (out == NULL && cap > 0) {
        return -1;
    }

    int fd = open(pbuf, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) {
        return -1;
    }

    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
        close(fd);
        return -1;
    }

    size_t total = 0;
    while (total < cap) {
        ssize_t n = read(fd, out + total, cap - total);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(fd);
            return -1;
        }
        if (n == 0) {
            close(fd);
            return (int64_t)total;
        }
        total += (size_t)n;
    }

    /* Check if the file has additional bytes beyond cap. */
    uint8_t extra = 0;
    for (;;) {
        ssize_t n = read(fd, &extra, 1);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(fd);
            return -1;
        }
        close(fd);
        if (n > 0) {
            return -1;
        }
        return (int64_t)total;
    }
}

void aq_ipc_sleep_ms(uint32_t ms) {
    struct timespec req;
    req.tv_sec = (time_t)(ms / 1000U);
    req.tv_nsec = (long)(ms % 1000U) * 1000000L;
    struct timespec rem;
    while (nanosleep(&req, &rem) == -1 && errno == EINTR) {
        req = rem;
    }
}

uint64_t aq_ipc_monotonic_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0;
    }
    return (uint64_t)ts.tv_sec * 1000ULL + (uint64_t)(ts.tv_nsec / 1000000L);
}

int32_t aq_ipc_unix_request(
    const uint8_t *sock_path,
    size_t sock_len,
    const uint8_t *req_line,
    size_t req_len,
    uint32_t timeout_ms,
    uint8_t *resp_out,
    size_t resp_cap,
    size_t *resp_len_out
) {
    if (resp_len_out != NULL) {
        *resp_len_out = 0;
    }
    if (req_line == NULL || req_len == 0 || resp_out == NULL || resp_cap == 0) {
        return AQ_IPC_ERR_SEND;
    }

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    if (!aq_copy_cstr(sock_path, sock_len, addr.sun_path, sizeof(addr.sun_path))) {
        return AQ_IPC_ERR_BAD_SOCKET;
    }
    addr.sun_family = AF_UNIX;

    struct stat before;
    if (lstat(addr.sun_path, &before) != 0 || !aq_is_direct_socket(&before)) {
        return AQ_IPC_ERR_BAD_SOCKET;
    }

    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) {
        return AQ_IPC_ERR_CONNECT;
    }

#ifdef SO_NOSIGPIPE
    int one = 1;
    (void)setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one));
#endif

    if (timeout_ms > 0) {
        struct timeval tv;
        tv.tv_sec = (time_t)(timeout_ms / 1000U);
        tv.tv_usec = (suseconds_t)((timeout_ms % 1000U) * 1000U);
        (void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        (void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    }

    if (connect(fd, (const struct sockaddr *)&addr, (socklen_t)sizeof(addr)) != 0) {
        close(fd);
        return AQ_IPC_ERR_CONNECT;
    }

    struct stat after;
    if (lstat(addr.sun_path, &after) != 0
        || !aq_is_direct_socket(&after)
        || !aq_same_identity(&before, &after)) {
        close(fd);
        return AQ_IPC_ERR_BAD_SOCKET;
    }

    size_t sent = 0;
    while (sent < req_len) {
        ssize_t n = send(fd, req_line + sent, req_len - sent, 0);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(fd);
            return AQ_IPC_ERR_SEND;
        }
        if (n == 0) {
            close(fd);
            return AQ_IPC_ERR_SEND;
        }
        sent += (size_t)n;
    }

    size_t total = 0;
    bool got_eof = false;
    while (total < resp_cap) {
        ssize_t n = recv(fd, resp_out + total, resp_cap - total, 0);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(fd);
            return AQ_IPC_ERR_RECV;
        }
        if (n == 0) {
            got_eof = true;
            break;
        }
        void *nl = memchr(resp_out + total, '\n', (size_t)n);
        if (nl != NULL) {
            size_t line_len = (size_t)((uint8_t *)nl - resp_out) + 1;
            if (resp_len_out != NULL) {
                *resp_len_out = line_len;
            }
            close(fd);
            return AQ_IPC_OK;
        }
        total += (size_t)n;
    }

    close(fd);
    if (total == 0) {
        return AQ_IPC_ERR_EMPTY_EOF;
    }
    if (!got_eof) {
        return AQ_IPC_ERR_TOO_LARGE;
    }
    if (resp_len_out != NULL) {
        *resp_len_out = total;
    }
    return AQ_IPC_OK;
}

void aq_ipc_write_stderr(const uint8_t *buf, size_t len) {
    if (buf == NULL || len == 0) {
        return;
    }
    size_t written = 0;
    while (written < len) {
        ssize_t n = write(STDERR_FILENO, buf + written, len - written);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return;
        }
        if (n == 0) {
            return;
        }
        written += (size_t)n;
    }
}
