#include "../c.h"
#include "yyjson.h"

#include <limits.h>
#include <stdlib.h>

static const char *kyyj_safe_bytes(const uint8_t *data, size_t len) {
    return (len == 0 || data == NULL) ? "" : (const char *)data;
}

static yyjson_val *kyyj_lookup(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len
) {
    if (doc == NULL) {
        return NULL;
    }
    yyjson_val *root = yyjson_doc_get_root(doc);
    if (root == NULL || !yyjson_is_obj(root)) {
        return NULL;
    }
    return yyjson_obj_getn(root, kyyj_safe_bytes(key, key_len), key_len);
}

yyjson_doc *kyyj_parse_object(
    const uint8_t *data,
    size_t len,
    uint32_t *out_err_code
) {
    if (out_err_code != NULL) {
        *out_err_code = 0;
    }
    if (data == NULL || len == 0) {
        if (out_err_code != NULL) {
            *out_err_code = (uint32_t)YYJSON_READ_ERROR_EMPTY_CONTENT;
        }
        return NULL;
    }

    yyjson_read_err err;
    err.code = YYJSON_READ_SUCCESS;
    err.msg = NULL;
    err.pos = 0;

    yyjson_doc *doc = yyjson_read_opts(
        (char *)(void *)(size_t)(const void *)data,
        len,
        0,
        NULL,
        &err
    );
    if (doc == NULL) {
        if (out_err_code != NULL) {
            *out_err_code = (uint32_t)err.code;
        }
        return NULL;
    }

    yyjson_val *root = yyjson_doc_get_root(doc);
    if (root == NULL || !yyjson_is_obj(root)) {
        yyjson_doc_free(doc);
        if (out_err_code != NULL) {
            *out_err_code = KYYJ_ERR_NOT_OBJECT;
        }
        return NULL;
    }

    return doc;
}

void kyyj_doc_free(yyjson_doc *doc) {
    if (doc != NULL) {
        yyjson_doc_free(doc);
    }
}

size_t kyyj_obj_size(const yyjson_doc *doc) {
    if (doc == NULL) {
        return 0;
    }
    yyjson_val *root = yyjson_doc_get_root(doc);
    if (root == NULL || !yyjson_is_obj(root)) {
        return 0;
    }
    return yyjson_obj_size(root);
}

bool kyyj_has_key(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len
) {
    return kyyj_lookup(doc, key, key_len) != NULL;
}

bool kyyj_is_null(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len
) {
    yyjson_val *v = kyyj_lookup(doc, key, key_len);
    return v != NULL && yyjson_is_null(v);
}

int32_t kyyj_get_str(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    const uint8_t **out_ptr,
    size_t *out_len
) {
    if (out_ptr != NULL) {
        *out_ptr = NULL;
    }
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (doc == NULL) {
        return KYYJ_CLOSED;
    }
    yyjson_val *v = kyyj_lookup(doc, key, key_len);
    if (v == NULL) {
        return KYYJ_MISSING;
    }
    if (!yyjson_is_str(v)) {
        return KYYJ_TYPE_MISMATCH;
    }
    if (out_ptr != NULL) {
        *out_ptr = (const uint8_t *)yyjson_get_str(v);
    }
    if (out_len != NULL) {
        *out_len = yyjson_get_len(v);
    }
    return KYYJ_OK;
}

int32_t kyyj_get_i64(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    int64_t *out_val
) {
    if (out_val != NULL) {
        *out_val = 0;
    }
    if (doc == NULL) {
        return KYYJ_CLOSED;
    }
    yyjson_val *v = kyyj_lookup(doc, key, key_len);
    if (v == NULL) {
        return KYYJ_MISSING;
    }
    if (yyjson_is_sint(v)) {
        if (out_val != NULL) {
            *out_val = yyjson_get_sint(v);
        }
        return KYYJ_OK;
    }
    if (yyjson_is_uint(v)) {
        uint64_t u = yyjson_get_uint(v);
        if (u > (uint64_t)INT64_MAX) {
            return KYYJ_TYPE_MISMATCH;
        }
        if (out_val != NULL) {
            *out_val = (int64_t)u;
        }
        return KYYJ_OK;
    }
    return KYYJ_TYPE_MISMATCH;
}

int32_t kyyj_get_u64(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    uint64_t *out_val
) {
    if (out_val != NULL) {
        *out_val = 0;
    }
    if (doc == NULL) {
        return KYYJ_CLOSED;
    }
    yyjson_val *v = kyyj_lookup(doc, key, key_len);
    if (v == NULL) {
        return KYYJ_MISSING;
    }
    if (!yyjson_is_uint(v)) {
        return KYYJ_TYPE_MISMATCH;
    }
    if (out_val != NULL) {
        *out_val = yyjson_get_uint(v);
    }
    return KYYJ_OK;
}

int32_t kyyj_get_bool(
    const yyjson_doc *doc,
    const uint8_t *key,
    size_t key_len,
    bool *out_val
) {
    if (out_val != NULL) {
        *out_val = false;
    }
    if (doc == NULL) {
        return KYYJ_CLOSED;
    }
    yyjson_val *v = kyyj_lookup(doc, key, key_len);
    if (v == NULL) {
        return KYYJ_MISSING;
    }
    if (!yyjson_is_bool(v)) {
        return KYYJ_TYPE_MISMATCH;
    }
    if (out_val != NULL) {
        *out_val = yyjson_get_bool(v);
    }
    return KYYJ_OK;
}

yyjson_mut_doc *kyyj_mut_new_object(void) {
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    if (doc == NULL) {
        return NULL;
    }
    yyjson_mut_val *root = yyjson_mut_obj(doc);
    if (root == NULL) {
        yyjson_mut_doc_free(doc);
        return NULL;
    }
    yyjson_mut_doc_set_root(doc, root);
    return doc;
}

void kyyj_mut_free(yyjson_mut_doc *doc) {
    if (doc != NULL) {
        yyjson_mut_doc_free(doc);
    }
}

static bool kyyj_mut_add_val(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    yyjson_mut_val *val
) {
    if (doc == NULL || val == NULL) {
        return false;
    }
    yyjson_mut_val *root = yyjson_mut_doc_get_root(doc);
    if (root == NULL || !yyjson_mut_is_obj(root)) {
        return false;
    }
    yyjson_mut_val *k = yyjson_mut_strncpy(doc, kyyj_safe_bytes(key, key_len), key_len);
    if (k == NULL) {
        return false;
    }
    return yyjson_mut_obj_add(root, k, val);
}

bool kyyj_mut_add_str(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    const uint8_t *val,
    size_t val_len
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_strncpy(doc, kyyj_safe_bytes(val, val_len), val_len);
    return kyyj_mut_add_val(doc, key, key_len, v);
}

bool kyyj_mut_add_i64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    int64_t val
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_sint(doc, val);
    return kyyj_mut_add_val(doc, key, key_len, v);
}

bool kyyj_mut_add_u64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    uint64_t val
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_uint(doc, val);
    return kyyj_mut_add_val(doc, key, key_len, v);
}

bool kyyj_mut_add_bool(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    bool val
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_bool(doc, val);
    return kyyj_mut_add_val(doc, key, key_len, v);
}

bool kyyj_mut_add_null(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_null(doc);
    return kyyj_mut_add_val(doc, key, key_len, v);
}

static bool kyyj_mut_put_val(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    yyjson_mut_val *val
) {
    if (doc == NULL || val == NULL) {
        return false;
    }
    yyjson_mut_val *root = yyjson_mut_doc_get_root(doc);
    if (root == NULL || !yyjson_mut_is_obj(root)) {
        return false;
    }
    yyjson_mut_val *k = yyjson_mut_strncpy(doc, kyyj_safe_bytes(key, key_len), key_len);
    if (k == NULL) {
        return false;
    }
    return yyjson_mut_obj_put(root, k, val);
}

bool kyyj_mut_set_str(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    const uint8_t *val,
    size_t val_len
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_strncpy(doc, kyyj_safe_bytes(val, val_len), val_len);
    return kyyj_mut_put_val(doc, key, key_len, v);
}

bool kyyj_mut_set_i64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    int64_t val
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_sint(doc, val);
    return kyyj_mut_put_val(doc, key, key_len, v);
}

bool kyyj_mut_set_u64(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    uint64_t val
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_uint(doc, val);
    return kyyj_mut_put_val(doc, key, key_len, v);
}

bool kyyj_mut_set_bool(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len,
    bool val
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_bool(doc, val);
    return kyyj_mut_put_val(doc, key, key_len, v);
}

bool kyyj_mut_set_null(
    yyjson_mut_doc *doc,
    const uint8_t *key,
    size_t key_len
) {
    if (doc == NULL) {
        return false;
    }
    yyjson_mut_val *v = yyjson_mut_null(doc);
    return kyyj_mut_put_val(doc, key, key_len, v);
}

uint8_t *kyyj_mut_write(
    const yyjson_mut_doc *doc,
    size_t *out_len,
    uint32_t *out_err_code
) {
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (out_err_code != NULL) {
        *out_err_code = 0;
    }
    if (doc == NULL) {
        if (out_err_code != NULL) {
            *out_err_code = (uint32_t)YYJSON_WRITE_ERROR_INVALID_PARAMETER;
        }
        return NULL;
    }

    size_t len = 0;
    yyjson_write_err err;
    err.code = YYJSON_WRITE_SUCCESS;
    err.msg = NULL;

    char *out = yyjson_mut_write_opts(doc, 0, NULL, &len, &err);
    if (out == NULL) {
        if (out_err_code != NULL) {
            *out_err_code = (uint32_t)err.code;
        }
        return NULL;
    }
    if (out_len != NULL) {
        *out_len = len;
    }
    return (uint8_t *)out;
}

void kyyj_free_str(uint8_t *ptr) {
    if (ptr != NULL) {
        free(ptr);
    }
}
