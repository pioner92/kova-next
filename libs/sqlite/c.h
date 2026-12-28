#include <sqlite3.h>
#include <stddef.h>
#include <stdint.h>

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
    sqlite3_stmt **out_stmt
) {
    return sqlite3_prepare_v2(db, (const char *)sql, sql_len, out_stmt, NULL);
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
