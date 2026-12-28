#include <stdbool.h>
#include <sqlite3.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct KsqlDiag {
    uint64_t refcount;
    char *last_err;
    uint32_t tx_callback_depth;
    bool tx_callback_aborted;
} KsqlDiag;

static inline bool ksql_is_error_code(int rc) {
    return rc != SQLITE_OK && rc != SQLITE_ROW && rc != SQLITE_DONE;
}

static inline int ksql_errcode(sqlite3 *db) {
    if (db == NULL) {
        return SQLITE_OK;
    }
    return sqlite3_errcode(db);
}

static inline KsqlDiag *ksql_diag_new(void) {
    KsqlDiag *d = (KsqlDiag *)calloc(1, sizeof(KsqlDiag));
    if (d != NULL) {
        d->refcount = 1;
        d->last_err = NULL;
        d->tx_callback_depth = 0;
        d->tx_callback_aborted = false;
    }
    return d;
}

static inline void ksql_diag_tx_cb_enter(KsqlDiag *d) {
    if (d != NULL) {
        d->tx_callback_depth += 1;
        if (d->tx_callback_depth == 1) {
            d->tx_callback_aborted = false;
        }
    }
}

static inline void ksql_diag_tx_cb_leave(KsqlDiag *d) {
    if (d != NULL) {
        if (d->tx_callback_depth > 0) {
            d->tx_callback_depth -= 1;
        }
        if (d->tx_callback_depth == 0) {
            d->tx_callback_aborted = false;
        }
    }
}

static inline bool ksql_diag_tx_cb_active(KsqlDiag *d) {
    return d != NULL && d->tx_callback_depth > 0;
}

static inline void ksql_diag_tx_cb_mark_aborted(KsqlDiag *d) {
    if (d != NULL && d->tx_callback_depth > 0) {
        d->tx_callback_aborted = true;
    }
}

static inline bool ksql_tx_cb_check_aborted_db(KsqlDiag *d, sqlite3 *db) {
    if (d == NULL || d->tx_callback_depth == 0) {
        return false;
    }
    if (d->tx_callback_aborted) {
        return true;
    }
    if (db != NULL && sqlite3_get_autocommit(db) != 0) {
        d->tx_callback_aborted = true;
        return true;
    }
    return false;
}

static inline bool ksql_tx_cb_check_aborted_stmt(KsqlDiag *d, sqlite3_stmt *stmt) {
    if (d == NULL || d->tx_callback_depth == 0) {
        return false;
    }
    if (d->tx_callback_aborted) {
        return true;
    }
    if (stmt != NULL) {
        sqlite3 *db = sqlite3_db_handle(stmt);
        if (db != NULL && sqlite3_get_autocommit(db) != 0) {
            d->tx_callback_aborted = true;
            return true;
        }
    }
    return false;
}

static inline KsqlDiag *ksql_diag_retain(KsqlDiag *d) {
    if (d != NULL) {
        __atomic_add_fetch(&d->refcount, 1ULL, __ATOMIC_RELAXED);
    }
    return d;
}

static inline void ksql_diag_release(KsqlDiag *d) {
    if (d != NULL) {
        if (__atomic_sub_fetch(&d->refcount, 1ULL, __ATOMIC_ACQ_REL) == 0) {
            free(d->last_err);
            free(d);
        }
    }
}

static inline void ksql_diag_clear(KsqlDiag *d) {
    if (d != NULL) {
        free(d->last_err);
        d->last_err = NULL;
    }
}

static inline void ksql_diag_set_bytes(KsqlDiag *d, const uint8_t *data, size_t len) {
    if (d == NULL) {
        return;
    }
    free(d->last_err);
    d->last_err = NULL;
    if (data == NULL || len == 0) {
        return;
    }
    if (len == 12 && memcmp(data, "not an error", 12) == 0) {
        return;
    }
    char *copy = (char *)malloc(len + 1);
    if (copy != NULL) {
        memcpy(copy, data, len);
        copy[len] = '\0';
        d->last_err = copy;
    }
}

static inline void ksql_diag_set_cstr(KsqlDiag *d, const char *msg) {
    if (d == NULL) {
        return;
    }
    if (msg == NULL) {
        ksql_diag_clear(d);
        return;
    }
    ksql_diag_set_bytes(d, (const uint8_t *)msg, strlen(msg));
}

static inline void ksql_diag_capture_db(KsqlDiag *d, sqlite3 *db) {
    if (d == NULL || db == NULL) {
        return;
    }
    if (!ksql_is_error_code(sqlite3_errcode(db))) {
        return;
    }
    const char *msg = sqlite3_errmsg(db);
    ksql_diag_set_cstr(d, msg);
}

static inline void ksql_diag_capture_stmt(KsqlDiag *d, sqlite3_stmt *stmt) {
    if (d == NULL || stmt == NULL) {
        return;
    }
    sqlite3 *db = sqlite3_db_handle(stmt);
    if (db != NULL) {
        ksql_diag_capture_db(d, db);
    }
}

static inline const uint8_t *ksql_diag_get_u8(KsqlDiag *d) {
    if (d == NULL || d->last_err == NULL) {
        return NULL;
    }
    return (const uint8_t *)d->last_err;
}

static inline int ksql_stmt_finalize(sqlite3_stmt *stmt, KsqlDiag *d) {
    if (stmt == NULL) {
        return SQLITE_OK;
    }
    sqlite3 *db = sqlite3_db_handle(stmt);
    if (d != NULL && d->last_err == NULL && db != NULL) {
        if (ksql_is_error_code(sqlite3_errcode(db))) {
            ksql_diag_capture_db(d, db);
        }
    }
    int rc = sqlite3_finalize(stmt);
    if (d != NULL && d->last_err == NULL && db != NULL && ksql_is_error_code(rc)) {
        ksql_diag_capture_db(d, db);
    }
    return rc;
}

static inline int ksql_open_v2(const char *filename, sqlite3 **out_db, int flags) {
    return sqlite3_open_v2(filename, out_db, flags, NULL);
}

static inline int ksql_exec(sqlite3 *db, const char *sql) {
    return sqlite3_exec(db, sql, NULL, NULL, NULL);
}

static inline int ksql_prepare_v2(
    sqlite3 *db,
    const uint8_t *sql,
    int sql_len,
    sqlite3_stmt **out_stmt,
    int *out_tail_offset
) {
    const char *start = (sql_len == 0 || sql == NULL) ? "" : (const char *)sql;
    const char *tail = NULL;
    int rc = sqlite3_prepare_v2(db, start, sql_len, out_stmt, &tail);
    if (out_tail_offset != NULL) {
        if (tail != NULL && tail >= start && tail <= start + sql_len) {
            *out_tail_offset = (int)(tail - start);
        } else {
            *out_tail_offset = 0;
        }
    }
    return rc;
}

static inline int ksql_bind_text(
    sqlite3_stmt *stmt,
    int index,
    const uint8_t *data,
    int len
) {
    if (len == 0) {
        return sqlite3_bind_text(stmt, index, "", 0, SQLITE_STATIC);
    }
    return sqlite3_bind_text(stmt, index, (const char *)data, len, SQLITE_TRANSIENT);
}

static inline int ksql_bind_blob(
    sqlite3_stmt *stmt,
    int index,
    const uint8_t *data,
    int len
) {
    if (len == 0) {
        return sqlite3_bind_blob(stmt, index, "", 0, SQLITE_STATIC);
    }
    return sqlite3_bind_blob(stmt, index, (const void *)data, len, SQLITE_TRANSIENT);
}

static inline const uint8_t *ksql_column_text_u8(sqlite3_stmt *stmt, int col) {
    return (const uint8_t *)sqlite3_column_text(stmt, col);
}

static inline const uint8_t *ksql_errmsg_u8(sqlite3 *db) {
    return (const uint8_t *)sqlite3_errmsg(db);
}

static inline int ksql_get_autocommit(sqlite3 *db) {
    return sqlite3_get_autocommit(db);
}

static inline uint64_t ksql_next_db_id(void) {
    static uint64_t counter = 0;
    return __atomic_add_fetch(&counter, 1ULL, __ATOMIC_RELAXED);
}
