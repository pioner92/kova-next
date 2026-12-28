#ifndef KYYJ_C_H
#define KYYJ_C_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct yyjson_doc yyjson_doc;
typedef struct yyjson_mut_doc yyjson_mut_doc;

#define KYYJ_OK 0
#define KYYJ_MISSING 1
#define KYYJ_TYPE_MISMATCH 2
#define KYYJ_CLOSED 3

#define KYYJ_ERR_NOT_OBJECT 100

yyjson_doc *kyyj_parse_object(
    const uint8_t *data,
    size_t len,
    uint32_t *out_err_code
);

void kyyj_doc_free(yyjson_doc *doc);

size_t kyyj_obj_size(const yyjson_doc *doc);

bool kyyj_has_key(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len
);

bool kyyj_is_null(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len
);

int32_t kyyj_get_str(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    const uint8_t **out_ptr,
    size_t *out_len
);

int32_t kyyj_get_i64(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    int64_t *out_val
);

int32_t kyyj_get_u64(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    uint64_t *out_val
);

int32_t kyyj_get_bool(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    bool *out_val
);

yyjson_mut_doc *kyyj_mut_new_object(void);

void kyyj_mut_free(yyjson_mut_doc *doc);

bool kyyj_mut_add_str(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    const uint8_t *val,
    size_t val_len
);

bool kyyj_mut_add_i64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    int64_t val
);

bool kyyj_mut_add_u64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    uint64_t val
);

bool kyyj_mut_add_bool(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    bool val
);

bool kyyj_mut_add_null(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len
);

bool kyyj_mut_set_str(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    const uint8_t *val,
    size_t val_len
);

bool kyyj_mut_set_i64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    int64_t val
);

bool kyyj_mut_set_u64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    uint64_t val
);

bool kyyj_mut_set_bool(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    bool val
);

bool kyyj_mut_set_null(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len
);

uint8_t *kyyj_mut_write(
    const yyjson_mut_doc *doc,
    size_t *out_len,
    uint32_t *out_err_code
);

void kyyj_free_str(uint8_t *ptr);

#endif /* KYYJ_C_H */
