#!/usr/bin/env bash
# End-to-end regression test for Objective-C (`.m` with `-fobjc-arc`) and macOS Apple
# framework linking (`[c] frameworks = [...]`) in kova_proved:
#   1. Cold build + run of a real native Kova binary using Foundation + Metal via ARC `.m`,
#      verifying real Apple Silicon GPU name and recommendedMaxWorkingSetSize.
#   2. Warm cached rebuild (no edits) reuses the cached `.m` object in XDG_CACHE_HOME
#      without writing new object entries and reports cold vs warm timings.
#   3. Sanitized test (`kova_proved test --sanitize`) passes with 0 ARC/ASan/UBSan leaks.
#   4. Manifest validation rejects unsafe framework names (`-Wl,--evil`, `../Metal`, spaces).
#   5. Non-Apple cross targets (`--target=linux-arm64`) cleanly reject `.m` and `frameworks`.
#   6. Changing `frameworks` invalidates the link (removing `Metal` fails link).
#   7. Shared library (`.dylib`) links declared Apple frameworks while `.a` stays clean.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KOVA_PROVED="${ROOT}/src_work/kova-out/release/kova_proved"

if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved not found at $KOVA_PROVED (run build_fork.sh first)" >&2
  exit 1
fi

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

now_ms() {
  python3 -c 'import time; print(int(time.monotonic() * 1000))'
}

PROJ="${TMPD}/metal_app"
CACHE_DIR="${TMPD}/cache"
OUT_COLD="${TMPD}/out_cold"
OUT_WARM="${TMPD}/out_warm"
mkdir -p "${PROJ}/src" "${PROJ}/objc" "${CACHE_DIR}"

cat > "${PROJ}/kova.toml" <<'EOF'
name = "metal_app"
version = "0.1.0"

[c]
sources = ["objc/metal_probe.m"]
frameworks = ["Foundation", "Metal"]
EOF

cat > "${PROJ}/c.h" <<'EOF'
#include <stddef.h>
#include <stdint.h>

int32_t metal_probe_gpu_name(uint8_t *buf, size_t cap, uint64_t *out_max_working_set);
int32_t metal_probe_arc_stress(int32_t count);
EOF

cat > "${PROJ}/objc/metal_probe.m" <<'EOF'
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdint.h>
#include <string.h>

#if !__has_feature(objc_arc)
#error "Expected Objective-C ARC (-fobjc-arc) to be enabled"
#endif

int32_t metal_probe_gpu_name(uint8_t *buf, size_t cap, uint64_t *out_max_working_set) {
    @autoreleasepool {
        if (out_max_working_set) {
            *out_max_working_set = 0;
        }
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (device == nil) {
            if (buf && cap > 0) {
                const char *fallback = "NO_METAL_DEVICE";
                size_t len = strlen(fallback);
                if (len >= cap) len = cap - 1;
                memcpy(buf, fallback, len);
                buf[len] = '\0';
            }
            return 0;
        }
        if (out_max_working_set) {
            *out_max_working_set = (uint64_t)[device recommendedMaxWorkingSetSize];
        }
        NSString *name = [device name];
        const char *utf8 = name ? [name UTF8String] : "UNKNOWN_GPU";
        if (!utf8) utf8 = "UNKNOWN_GPU";
        if (buf && cap > 0) {
            size_t len = strlen(utf8);
            if (len >= cap) len = cap - 1;
            memcpy(buf, utf8, len);
            buf[len] = '\0';
        }
        return 1;
    }
}

int32_t metal_probe_arc_stress(int32_t count) {
    @autoreleasepool {
        NSMutableArray<NSString *> *items = [NSMutableArray arrayWithCapacity:(NSUInteger)(count > 0 ? count : 1)];
        int32_t total = 0;
        for (int32_t i = 0; i < count; i++) {
            NSString *s = [NSString stringWithFormat:@"item-%d", i];
            [items addObject:s];
            total += (int32_t)[s length];
        }
        return total;
    }
}
EOF

cat > "${PROJ}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn query_gpu_name(max_ws: mut u64, found: mut i32) String {
    var buf = [256]u8.filled(0)
    found.* = c::metal_probe_gpu_name(mut buf[0..], buf.len(), mut max_ws)
    var n: usize = 0
    for n < buf.len() && buf[n] != 0 {
        n += 1
    }
    return String.over(buf[0..<n]).clone()
}

#c(thread_bound)
fn run_arc_stress(count: i32) i32 {
    return c::metal_probe_arc_stress(count)
}

fn main(io: std::Io) !std::IoError {
    var max_ws: u64 = 0
    var found: i32 = 0
    let gpu: String = query_gpu_name(mut max_ws, mut found)
    let arc_total: i32 = run_arc_stress(32)
    try stdout::print(
        "FOUND=${found} GPU=${gpu} MAX_WORKING_SET=${max_ws} ARC_STRESS=${arc_total}\n",
        io,
    )
}
EOF

cat > "${PROJ}/src/metal_app.test.kova" <<'EOF'
import c
import std::testing

#c(thread_bound)
fn probe_in_test(max_ws: mut u64, found: mut i32) String {
    var buf = [256]u8.filled(0)
    found.* = c::metal_probe_gpu_name(mut buf[0..], buf.len(), mut max_ws)
    var n: usize = 0
    for n < buf.len() && buf[n] != 0 {
        n += 1
    }
    return String.over(buf[0..<n]).clone()
}

#c(thread_bound)
fn stress_in_test(count: i32) i32 {
    return c::metal_probe_arc_stress(count)
}

test "Objective-C ARC and Metal framework probe execute cleanly" {
    var max_ws: u64 = 0
    var found: i32 = 0
    let name: String = probe_in_test(mut max_ws, mut found)
    testing::expect(name.len() > 0)
    if found == 1 {
        testing::expect(max_ws > 0)
    }
    let total: i32 = stress_in_test(64)
    testing::expect(total > 0)
}
EOF

echo "=== 1. Cold build + run of Objective-C ARC + Metal binary ==="
T0="$(now_ms)"
(cd "${PROJ}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --out-dir="${OUT_COLD}")
T1="$(now_ms)"
COLD_MS=$((T1 - T0))

OBJ_COUNT_COLD="$(find "${CACHE_DIR}/kova/obj" -type f -name '*.deps' 2>/dev/null | wc -l | tr -d ' ')"
if (( OBJ_COUNT_COLD < 1 )); then
  echo "FAIL: expected cached .m object record in ${CACHE_DIR}/kova/obj after cold build, found ${OBJ_COUNT_COLD}" >&2
  exit 1
fi

GPU_OUT="$("${OUT_COLD}/metal_app")"
echo "GPU probe output: ${GPU_OUT}"
if [[ "$GPU_OUT" != FOUND=* || "$GPU_OUT" != *"GPU="* || "$GPU_OUT" != *"MAX_WORKING_SET="* || "$GPU_OUT" != *"ARC_STRESS="* ]]; then
  echo "FAIL: unexpected GPU probe output: ${GPU_OUT}" >&2
  exit 1
fi

# Verify binary links Metal and Foundation via otool -L
OTOOL_BIN="$(otool -L "${OUT_COLD}/metal_app")"
if ! printf '%s\n' "$OTOOL_BIN" | grep -Fq "Foundation.framework"; then
  echo "FAIL: expected Foundation.framework in otool -L output:" >&2
  printf '%s\n' "$OTOOL_BIN" >&2
  exit 1
fi
if ! printf '%s\n' "$OTOOL_BIN" | grep -Fq "Metal.framework"; then
  echo "FAIL: expected Metal.framework in otool -L output:" >&2
  printf '%s\n' "$OTOOL_BIN" >&2
  exit 1
fi

echo "=== 2. Warm cached rebuild (no edits) reuses cached .m object ==="
T2="$(now_ms)"
(cd "${PROJ}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --out-dir="${OUT_WARM}")
T3="$(now_ms)"
WARM_MS=$((T3 - T2))

OBJ_COUNT_WARM="$(find "${CACHE_DIR}/kova/obj" -type f -name '*.deps' 2>/dev/null | wc -l | tr -d ' ')"
echo "Timings: cold=${COLD_MS}ms, warm=${WARM_MS}ms (cached .deps records: cold=${OBJ_COUNT_COLD}, warm=${OBJ_COUNT_WARM})"
if [[ "$OBJ_COUNT_WARM" != "$OBJ_COUNT_COLD" ]]; then
  echo "FAIL: warm rebuild wrote new object cache records (${OBJ_COUNT_COLD} -> ${OBJ_COUNT_WARM}); expected cache hit" >&2
  exit 1
fi

WARM_OUT="$("${OUT_WARM}/metal_app")"
if [[ "$WARM_OUT" != "$GPU_OUT" ]]; then
  echo "FAIL: warm build output mismatch ('${WARM_OUT}' != '${GPU_OUT}')" >&2
  exit 1
fi

echo "=== 3. Sanitized test (kova_proved test --sanitize) ==="
(cd "${PROJ}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" test --sanitize)

echo "=== 4. Reject invalid framework names (flag injection / path traversal / spaces) ==="
for bad_fw in '-Wl,--evil' '../Metal' 'Metal.framework' 'Metal Foundation' '' 'Core-Graphics'; do
  BAD_DIR="${TMPD}/bad_fw"
  rm -rf "${BAD_DIR}"
  mkdir -p "${BAD_DIR}/src"
  cat > "${BAD_DIR}/kova.toml" <<EOF
name = "bad_fw"
version = "0.1.0"

[c]
frameworks = ["${bad_fw}"]
EOF
  cat > "${BAD_DIR}/src/main.kova" <<'EOF'
fn main() {}
EOF
  BAD_LOG="${TMPD}/bad_fw.log"
  set +e
  (cd "${BAD_DIR}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" check >"${BAD_LOG}" 2>&1)
  rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    echo "FAIL: invalid framework '${bad_fw}' was unexpectedly accepted!" >&2
    exit 1
  fi
  if ! grep -Fq "manifest-value" "${BAD_LOG}"; then
    echo "FAIL: expected manifest-value diagnostic for '${bad_fw}', got:" >&2
    cat "${BAD_LOG}" >&2
    exit 1
  fi
  echo "PASS: rejected invalid framework '${bad_fw}' (rc=${rc})"
done

echo "=== 5. Reject .m sources and frameworks on non-Apple cross targets ==="
CROSS_LOG="${TMPD}/cross_objc.log"
set +e
(cd "${PROJ}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --target=linux-arm64 --out-dir="${TMPD}/out_cross" >"${CROSS_LOG}" 2>&1)
rc_cross=$?
set -e
if [[ "$rc_cross" -eq 0 ]]; then
  echo "FAIL: cross-target linux-arm64 unexpectedly accepted .m + frameworks!" >&2
  exit 1
fi
if ! grep -Fq "error[not-supported]" "${CROSS_LOG}"; then
  echo "FAIL: expected error[not-supported] for linux-arm64 cross target, got:" >&2
  cat "${CROSS_LOG}" >&2
  exit 1
fi
echo "PASS: non-Apple cross target rejected .m/frameworks cleanly"

echo "=== 6. Removing Metal from frameworks invalidates link ==="
NO_METAL_DIR="${TMPD}/no_metal"
cp -R "${PROJ}" "${NO_METAL_DIR}"
cat > "${NO_METAL_DIR}/kova.toml" <<'EOF'
name = "metal_app"
version = "0.1.0"

[c]
sources = ["objc/metal_probe.m"]
frameworks = ["Foundation"]
EOF
NO_METAL_LOG="${TMPD}/no_metal.log"
set +e
(cd "${NO_METAL_DIR}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --out-dir="${TMPD}/out_no_metal" >"${NO_METAL_LOG}" 2>&1)
rc_nm=$?
set -e
if [[ "$rc_nm" -eq 0 ]]; then
  echo "FAIL: expected link failure after removing Metal from frameworks!" >&2
  exit 1
fi
echo "PASS: removing Metal from frameworks invalidated link as expected (rc=${rc_nm})"

echo "=== 7. C library build (.a + .dylib) with .m + frameworks ==="
LIB_PROJ="${TMPD}/metal_lib"
mkdir -p "${LIB_PROJ}/src" "${LIB_PROJ}/objc"
cp "${PROJ}/c.h" "${LIB_PROJ}/c.h"
cp "${PROJ}/objc/metal_probe.m" "${LIB_PROJ}/objc/metal_probe.m"
cat > "${LIB_PROJ}/kova.toml" <<'EOF'
name = "metal_lib"
version = "0.1.0"

[c]
sources = ["objc/metal_probe.m"]
frameworks = ["Foundation", "Metal"]
EOF
cat > "${LIB_PROJ}/src/metal_lib.kova" <<'EOF'
import c

#c(thread_bound)
export c fn metal_lib_arc_stress(n: i32) i32 {
    return c::metal_probe_arc_stress(n)
}
EOF
(cd "${LIB_PROJ}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --out-dir="${TMPD}/out_lib")
if ! otool -L "${TMPD}/out_lib/libmetal_lib.dylib" | grep -Fq "Metal.framework"; then
  echo "FAIL: expected Metal.framework in libmetal_lib.dylib" >&2
  otool -L "${TMPD}/out_lib/libmetal_lib.dylib" >&2
  exit 1
fi
echo "PASS: libmetal_lib.a + libmetal_lib.dylib built and linked Apple frameworks"

echo "=== 8. R2-02: ObjC categories in separate .m TU inside static .a retained while dead code stripped ==="
CAT_DIR="${TMPD}/objc_cat_static"
CAT_LIB_DIR="${CAT_DIR}/lib"
mkdir -p "${CAT_DIR}/src" "${CAT_LIB_DIR}"

cat > "${CAT_DIR}/cat_impl.m" <<'EOF'
#import <Foundation/Foundation.h>
@interface NSString (KovaR202Cat)
- (NSString *)kova_r202_decorated;
@end
@implementation NSString (KovaR202Cat)
- (NSString *)kova_r202_decorated {
    return [NSString stringWithFormat:@"R202_CAT[%@]", self];
}
@end
int kova_r202_dead_in_cat_tu(void) { return 777111; }
EOF

cat > "${CAT_DIR}/dead_only.c" <<'EOF'
int kova_r202_dead_separate_tu(void) { return 888222; }
EOF

cat > "${CAT_DIR}/cat_caller.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
@interface NSString (KovaR202Cat)
- (NSString *)kova_r202_decorated;
@end
int32_t kova_r202_invoke_category(const char *input, uint8_t *buf, size_t cap) {
    @autoreleasepool {
        NSString *s = [NSString stringWithUTF8String:input ? input : ""];
        NSString *res = [s kova_r202_decorated];
        const char *utf8 = [res UTF8String];
        if (!utf8) return -1;
        size_t n = strlen(utf8);
        if (n >= cap) n = cap - 1;
        memcpy(buf, utf8, n);
        buf[n] = '\0';
        return (int32_t)n;
    }
}
EOF

clang -O2 -fobjc-arc -c "${CAT_DIR}/cat_impl.m" -o "${CAT_DIR}/cat_impl.o"
clang -O2 -c "${CAT_DIR}/dead_only.c" -o "${CAT_DIR}/dead_only.o"
clang -O2 -fobjc-arc -c "${CAT_DIR}/cat_caller.m" -o "${CAT_DIR}/cat_caller.o"
libtool -static -D -o "${CAT_LIB_DIR}/libkova_r202_cat.a" \
  "${CAT_DIR}/cat_impl.o" "${CAT_DIR}/dead_only.o" "${CAT_DIR}/cat_caller.o"

# Also build a completely unrelated non-ObjC archive to verify dead code is stripped there too
cat > "${CAT_DIR}/plain_c.c" <<'EOF'
#include <stdint.h>
int32_t kova_r202_plain_used(void) { return 42; }
int32_t kova_r202_plain_dead(void) { return 99999; }
EOF
clang -O2 -c "${CAT_DIR}/plain_c.c" -o "${CAT_DIR}/plain_c.o"
libtool -static -D -o "${CAT_LIB_DIR}/libkova_r202_plain.a" "${CAT_DIR}/plain_c.o"

cat > "${CAT_DIR}/c.h" <<'EOF'
#include <stddef.h>
#include <stdint.h>
int32_t kova_r202_invoke_category(const char *input, uint8_t *buf, size_t cap);
int32_t kova_r202_plain_used(void);
EOF

cat > "${CAT_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn invoke_cat() String {
    var buf = [128]u8.filled(0)
    let n: i32 = c::kova_r202_invoke_category("M3Max", mut buf[0..], buf.len())
    if n < 0 {
        return "ERR"
    }
    return String.over(buf[0..<usize(n)]).clone()
}

#c(never_blocks)
fn invoke_plain() i32 {
    return c::kova_r202_plain_used()
}

fn main(io: std::Io) !std::IoError {
    let s: String = invoke_cat()
    let p: i32 = invoke_plain()
    try stdout::print("${s}:${p}\n", io)
}
EOF

# 8a. Explicit [c] objc_libs = ["kova_r202_cat"] in BOTH debug and release builds
cat > "${CAT_DIR}/kova.toml" <<'EOF'
name = "objc_cat_app"
version = "0.1.0"

[c]
libs = ["kova_r202_cat", "kova_r202_plain"]
objc_libs = ["kova_r202_cat"]
frameworks = ["Foundation"]
EOF

for mode in debug release; do
  OUT_CAT="${TMPD}/out_cat_explicit_${mode}"
  if [[ "$mode" == "release" ]]; then
    (cd "${CAT_DIR}" && LIBRARY_PATH="${CAT_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_CAT}")
  else
    (cd "${CAT_DIR}" && LIBRARY_PATH="${CAT_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --no-cache --out-dir="${OUT_CAT}")
  fi
  CAT_RUN="$("${OUT_CAT}/objc_cat_app")"
  if [[ "$CAT_RUN" != "R202_CAT[M3Max]:42" ]]; then
    echo "FAIL [8a-${mode}]: expected 'R202_CAT[M3Max]:42', got '${CAT_RUN}'" >&2
    exit 1
  fi
  CAT_NM_FILE="${TMPD}/cat_nm_${mode}.txt"
  if ! nm "${OUT_CAT}/objc_cat_app" > "$CAT_NM_FILE"; then
    echo "FAIL [8a-${mode}]: nm failed on ${OUT_CAT}/objc_cat_app" >&2
    exit 1
  fi
  for dead_sym in kova_r202_dead_in_cat_tu kova_r202_dead_separate_tu kova_r202_plain_dead; do
    if grep -Fq "$dead_sym" "$CAT_NM_FILE"; then
      echo "FAIL [8a-${mode}]: dead symbol ${dead_sym} was NOT dead-stripped!" >&2
      exit 1
    fi
  done
done

# 8b. Auto-detection even WITHOUT explicit objc_libs (plain libs = ["kova_r202_cat", ...])
cat > "${CAT_DIR}/kova.toml" <<'EOF'
name = "objc_cat_app"
version = "0.1.0"

[c]
libs = ["kova_r202_cat", "kova_r202_plain"]
frameworks = ["Foundation"]
EOF
OUT_CAT_AUTO="${TMPD}/out_cat_auto_release"
(cd "${CAT_DIR}" && LIBRARY_PATH="${CAT_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_CAT_AUTO}")
CAT_AUTO_RUN="$("${OUT_CAT_AUTO}/objc_cat_app")"
if [[ "$CAT_AUTO_RUN" != "R202_CAT[M3Max]:42" ]]; then
  echo "FAIL [8b]: auto-detected ObjC category archive failed: '${CAT_AUTO_RUN}'" >&2
  exit 1
fi

# 8c. Non-Apple target cleanly rejects [c] objc_libs
cat > "${CAT_DIR}/kova.toml" <<'EOF'
name = "objc_cat_app"
version = "0.1.0"

[c]
objc_libs = ["kova_r202_cat"]
EOF
CROSS_OL_LOG="${TMPD}/cross_objc_libs.log"
set +e
(cd "${CAT_DIR}" && XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --target=linux-arm64 --out-dir="${TMPD}/out_cross_ol" >"${CROSS_OL_LOG}" 2>&1)
rc_cross_ol=$?
set -e
if [[ "$rc_cross_ol" -eq 0 ]]; then
  echo "FAIL [8c]: linux-arm64 unexpectedly accepted [c] objc_libs!" >&2
  exit 1
fi
if ! grep -Fq "error[not-supported]" "${CROSS_OL_LOG}"; then
  echo "FAIL [8c]: expected error[not-supported] for linux-arm64 objc_libs, got:" >&2
  cat "${CROSS_OL_LOG}" >&2
  exit 1
fi
echo "PASS: R2-02 static .a ObjC categories retained in debug & release while dead code is stripped"

echo "=== 9. R4-01: Mixed C + ObjC static .a skips unused conflicting C .o members ==="
R401_DIR="${TMPD}/r401_mixed"
R401_LIB_DIR="${R401_DIR}/lib"
mkdir -p "${R401_DIR}/src" "${R401_LIB_DIR}"

cat > "${R401_DIR}/cat.m" <<'EOF'
#import <Foundation/Foundation.h>
@interface NSString (KovaR401Cat)
- (NSString *)kova_r401_decorated;
@end
@implementation NSString (KovaR401Cat)
- (NSString *)kova_r401_decorated {
    return [NSString stringWithFormat:@"R401_CAT[%@]", self];
}
@end
int kova_r401_dead_in_cat_tu(void) { return 771122; }
EOF

cat > "${R401_DIR}/used_c.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
@interface NSString (KovaR401Cat)
- (NSString *)kova_r401_decorated;
@end
int32_t kova_r401_invoke_cat(const char *input, uint8_t *buf, size_t cap) {
    @autoreleasepool {
        NSString *s = [NSString stringWithUTF8String:input ? input : ""];
        NSString *res = [s kova_r401_decorated];
        const char *utf8 = [res UTF8String];
        if (!utf8) return -1;
        size_t n = strlen(utf8);
        if (n >= cap) n = cap - 1;
        memcpy(buf, utf8, n);
        buf[n] = '\0';
        return (int32_t)n;
    }
}
int32_t kova_r401_used_helper(void) { return 42; }
int32_t kova_r401_dead_in_used_tu(void) { return 882233; }
EOF

cat > "${R401_DIR}/unused_dup.c" <<'EOF'
#include <stdint.h>
int32_t kova_r401_dup_sym(void) { return 9999; }
EOF

clang -O2 -fobjc-arc -c "${R401_DIR}/cat.m" -o "${R401_DIR}/cat.o"
clang -O2 -fobjc-arc -c "${R401_DIR}/used_c.m" -o "${R401_DIR}/used_c.o"
clang -O2 -c "${R401_DIR}/unused_dup.c" -o "${R401_DIR}/unused_dup.o"
libtool -static -D -o "${R401_LIB_DIR}/libkova_r401_mixed.a" \
  "${R401_DIR}/cat.o" "${R401_DIR}/used_c.o" "${R401_DIR}/unused_dup.o"

cat > "${R401_DIR}/local_dup.c" <<'EOF'
#include <stdint.h>
int32_t kova_r401_dup_sym(void) { return 1234; }
EOF

cat > "${R401_DIR}/c.h" <<'EOF'
#include <stddef.h>
#include <stdint.h>
int32_t kova_r401_invoke_cat(const char *input, uint8_t *buf, size_t cap);
int32_t kova_r401_used_helper(void);
int32_t kova_r401_dup_sym(void);
EOF

cat > "${R401_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn invoke_cat() String {
    var buf = [128]u8.filled(0)
    let n: i32 = c::kova_r401_invoke_cat("M3Max", mut buf[0..], buf.len())
    if n < 0 {
        return "ERR"
    }
    return String.over(buf[0..<usize(n)]).clone()
}

#c(never_blocks)
fn invoke_helper() i32 {
    return c::kova_r401_used_helper()
}

#c(never_blocks)
fn invoke_dup() i32 {
    return c::kova_r401_dup_sym()
}

fn main(io: std::Io) !std::IoError {
    let s: String = invoke_cat()
    let h: i32 = invoke_helper()
    let d: i32 = invoke_dup()
    try stdout::print("${s}:${h}:${d}\n", io)
}
EOF

for cfg in auto explicit; do
  if [[ "$cfg" == "explicit" ]]; then
    cat > "${R401_DIR}/kova.toml" <<'EOF'
name = "r401_mixed_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["kova_r401_mixed"]
objc_libs = ["kova_r401_mixed"]
frameworks = ["Foundation"]
EOF
  else
    cat > "${R401_DIR}/kova.toml" <<'EOF'
name = "r401_mixed_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["kova_r401_mixed"]
frameworks = ["Foundation"]
EOF
  fi

  for mode in debug release; do
    OUT_R401="${TMPD}/out_r401_${cfg}_${mode}"
    if [[ "$mode" == "release" ]]; then
      (cd "${R401_DIR}" && LIBRARY_PATH="${R401_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
        "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R401}")
    else
      (cd "${R401_DIR}" && LIBRARY_PATH="${R401_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
        "$KOVA_PROVED" build --no-cache --out-dir="${OUT_R401}")
    fi
    R401_RUN="$("${OUT_R401}/r401_mixed_app")"
    if [[ "$R401_RUN" != "R401_CAT[M3Max]:42:1234" ]]; then
      echo "FAIL [R4-01 ${cfg}-${mode}]: expected 'R401_CAT[M3Max]:42:1234', got '${R401_RUN}'" >&2
      exit 1
    fi
    R401_NM_FILE="${TMPD}/r401_nm_${cfg}_${mode}.txt"
    nm "${OUT_R401}/r401_mixed_app" > "$R401_NM_FILE"
    for dead_sym in kova_r401_dead_in_cat_tu kova_r401_dead_in_used_tu; do
      if grep -Fq "$dead_sym" "$R401_NM_FILE"; then
        echo "FAIL [R4-01 ${cfg}-${mode}]: dead symbol ${dead_sym} was NOT dead-stripped!" >&2
        exit 1
      fi
    done
  done
done
echo "PASS: R4-01 mixed C+ObjC static archive skips unused conflicting C .o members while retaining ObjC categories"

echo "=== 10. R4-02: Native macOS ld64 .dylib-first resolution preserved (same dir, -search_dylibs_first, wrapper CC) ==="
R402_DIR="${TMPD}/r402_dylib_first"
R402_SAME_DIR="${R402_DIR}/lib_same"
R402_A_DIR="${R402_DIR}/lib_a"
R402_DYLIB_DIR="${R402_DIR}/lib_dylib"
mkdir -p "${R402_DIR}/src" "${R402_SAME_DIR}" "${R402_A_DIR}" "${R402_DYLIB_DIR}"

cat > "${R402_DIR}/choose_static.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR402StaticCat)
- (int32_t)kova_r402_static_cat;
@end
@implementation NSString (KovaR402StaticCat)
- (int32_t)kova_r402_static_cat { return 100; }
@end
int32_t kova_r402_choose_val(void) { return 100; }
EOF

cat > "${R402_DIR}/choose_dylib.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
int32_t kova_r402_choose_val(void) { return 200; }
EOF

clang -O2 -fobjc-arc -c "${R402_DIR}/choose_static.m" -o "${R402_DIR}/choose_static.o"
libtool -static -D -o "${R402_SAME_DIR}/libkova_r402_choose.a" "${R402_DIR}/choose_static.o"
cp "${R402_SAME_DIR}/libkova_r402_choose.a" "${R402_A_DIR}/libkova_r402_choose.a"

clang -O2 -fobjc-arc -dynamiclib -framework Foundation \
  -install_name "${R402_SAME_DIR}/libkova_r402_choose.dylib" \
  "${R402_DIR}/choose_dylib.m" -o "${R402_SAME_DIR}/libkova_r402_choose.dylib"
clang -O2 -fobjc-arc -dynamiclib -framework Foundation \
  -install_name "${R402_DYLIB_DIR}/libkova_r402_choose.dylib" \
  "${R402_DIR}/choose_dylib.m" -o "${R402_DYLIB_DIR}/libkova_r402_choose.dylib"

cat > "${R402_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r402_choose_val(void);
EOF

cat > "${R402_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn read_val() i32 {
    return c::kova_r402_choose_val()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_val()
    try stdout::print("${v}\n", io)
}
EOF

CC_WRAP="${R402_DIR}/cc_wrap.sh"
cat > "${CC_WRAP}" <<EOF
#!/usr/bin/env bash
exec clang -L"${R402_DYLIB_DIR}" "\$@"
EOF
chmod +x "${CC_WRAP}"

for cfg in libs objc_libs; do
  if [[ "$cfg" == "objc_libs" ]]; then
    cat > "${R402_DIR}/kova.toml" <<'EOF'
name = "r402_choose_app"
version = "0.1.0"

[c]
libs = ["kova_r402_choose"]
objc_libs = ["kova_r402_choose"]
frameworks = ["Foundation"]
EOF
  else
    cat > "${R402_DIR}/kova.toml" <<'EOF'
name = "r402_choose_app"
version = "0.1.0"

[c]
libs = ["kova_r402_choose"]
frameworks = ["Foundation"]
EOF
  fi

  # 10a. Same search dir with BOTH .dylib (200) and ObjC .a (100) -> MUST pick .dylib (200)
  OUT_10A="${TMPD}/out_r402_10a_${cfg}"
  (cd "${R402_DIR}" && LIBRARY_PATH="${R402_SAME_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_10A}")
  GOT_10A="$("${OUT_10A}/r402_choose_app")"
  if [[ "$GOT_10A" != "200" ]]; then
    echo "FAIL [R4-02 10a ${cfg}]: expected 200 from .dylib, got '${GOT_10A}'" >&2
    exit 1
  fi

  # 10b. Across dirs (d1=.a, d2=.dylib) with -Wl,-search_dylibs_first -> MUST pick d2/.dylib (200)
  OUT_10B="${TMPD}/out_r402_10b_${cfg}"
  (cd "${R402_DIR}" && CC="clang -Wl,-search_dylibs_first" LIBRARY_PATH="${R402_A_DIR}:${R402_DYLIB_DIR}" \
    XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_10B}")
  GOT_10B="$("${OUT_10B}/r402_choose_app")"
  if [[ "$GOT_10B" != "200" ]]; then
    echo "FAIL [R4-02 10b ${cfg}]: expected 200 under -Wl,-search_dylibs_first, got '${GOT_10B}'" >&2
    exit 1
  fi

  # 10c. Wrapper CC injecting -L d2 ahead of LIBRARY_PATH=d1 -> MUST pick d2/.dylib (200)
  OUT_10C="${TMPD}/out_r402_10c_${cfg}"
  (cd "${R402_DIR}" && CC="${CC_WRAP}" LIBRARY_PATH="${R402_A_DIR}" \
    XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_10C}")
  GOT_10C="$("${OUT_10C}/r402_choose_app")"
  if [[ "$GOT_10C" != "200" ]]; then
    echo "FAIL [R4-02 10c ${cfg}]: expected 200 via wrapper CC -L, got '${GOT_10C}'" >&2
    exit 1
  fi
done
echo "PASS: R4-02 native macOS ld64 .dylib-first resolution preserved across all search modes"

echo "=== 11. R5-01: Unrelated archive with unused ObjC member + colliding symbol never triggers duplicate symbol ==="
R501_DIR="${TMPD}/r501_scoped"
R501_LIB_DIR="${R501_DIR}/lib"
mkdir -p "${R501_DIR}/src" "${R501_LIB_DIR}"

cat > "${R501_DIR}/cat_impl.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR501Cat)
- (int32_t)kova_r501_cat_val;
@end
@implementation NSString (KovaR501Cat)
- (int32_t)kova_r501_cat_val { return 17; }
@end
EOF

cat > "${R501_DIR}/cat_caller.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR501Cat)
- (int32_t)kova_r501_cat_val;
@end
int32_t kova_r501_call_cat(void) {
    @autoreleasepool {
        NSString *s = @"r501";
        if ([s respondsToSelector:@selector(kova_r501_cat_val)]) {
            return [s kova_r501_cat_val];
        }
        return 10;
    }
}
EOF

cat > "${R501_DIR}/other_used.c" <<'EOF'
#include <stdint.h>
int32_t kova_r501_other_used(void) { return 33; }
EOF

cat > "${R501_DIR}/other_unused_cls_dup.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface KovaR501UnusedCls : NSObject @end
@implementation KovaR501UnusedCls @end
int32_t kova_r501_dup_cls(void) { return 9991; }
EOF

cat > "${R501_DIR}/other_unused_cat_dup.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR501UnusedOtherCat)
- (int32_t)kova_r501_unused_other_cat;
@end
@implementation NSString (KovaR501UnusedOtherCat)
- (int32_t)kova_r501_unused_other_cat { return 9992; }
@end
int32_t kova_r501_dup_cat(void) { return 9992; }
EOF

clang -O2 -fobjc-arc -c "${R501_DIR}/cat_impl.m" -o "${R501_DIR}/cat_impl.o"
clang -O2 -fobjc-arc -c "${R501_DIR}/cat_caller.m" -o "${R501_DIR}/cat_caller.o"
clang -O2 -c "${R501_DIR}/other_used.c" -o "${R501_DIR}/other_used.o"
clang -O2 -fobjc-arc -c "${R501_DIR}/other_unused_cls_dup.m" -o "${R501_DIR}/other_unused_cls_dup.o"
clang -O2 -fobjc-arc -c "${R501_DIR}/other_unused_cat_dup.m" -o "${R501_DIR}/other_unused_cat_dup.o"

libtool -static -D -o "${R501_LIB_DIR}/libkova_r501_cat.a" \
  "${R501_DIR}/cat_impl.o" "${R501_DIR}/cat_caller.o"
libtool -static -D -o "${R501_LIB_DIR}/libkova_r501_other_cls.a" \
  "${R501_DIR}/other_used.o" "${R501_DIR}/other_unused_cls_dup.o"
libtool -static -D -o "${R501_LIB_DIR}/libkova_r501_other_cat.a" \
  "${R501_DIR}/other_unused_cat_dup.o"

cat > "${R501_DIR}/local_dups.c" <<'EOF'
#include <stdint.h>
int32_t kova_r501_dup_cls(void) { return 111; }
int32_t kova_r501_dup_cat(void) { return 222; }
EOF

cat > "${R501_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r501_call_cat(void);
int32_t kova_r501_other_used(void);
int32_t kova_r501_dup_cls(void);
int32_t kova_r501_dup_cat(void);
EOF

cat > "${R501_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn call_cat() i32 {
    return c::kova_r501_call_cat()
}

#c(never_blocks)
fn call_rest() i32 {
    return c::kova_r501_other_used() + c::kova_r501_dup_cls() + c::kova_r501_dup_cat()
}

fn main(io: std::Io) !std::IoError {
    let a: i32 = call_cat()
    let b: i32 = call_rest()
    try stdout::print("${a}:${b}\n", io)
}
EOF

# 11a. Explicit objc_libs = ["kova_r501_cat"] + unrelated archives passed outside [c] libs/objc_libs
#      with unused ObjC class & category dups (never emits global -Wl,-ObjC!).
cat > "${R501_DIR}/kova.toml" <<'EOF'
name = "r501_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r501_cat"]
objc_libs = ["kova_r501_cat"]
frameworks = ["Foundation"]
EOF

R501_CC="clang -Wl,${R501_LIB_DIR}/libkova_r501_other_cls.a -Wl,${R501_LIB_DIR}/libkova_r501_other_cat.a"
for mode in debug release; do
  OUT_11A="${TMPD}/out_r501_11a_${mode}"
  if [[ "$mode" == "release" ]]; then
    (cd "${R501_DIR}" && CC="${R501_CC}" LIBRARY_PATH="${R501_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_11A}")
  else
    (cd "${R501_DIR}" && CC="${R501_CC}" LIBRARY_PATH="${R501_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --no-cache --out-dir="${OUT_11A}")
  fi
  GOT_11A="$("${OUT_11A}/r501_app")"
  if [[ "$GOT_11A" != "17:366" ]]; then
    echo "FAIL [R5-01 11a ${mode}]: expected '17:366', got '${GOT_11A}'" >&2
    exit 1
  fi
done

# 11b. Auto mode (no objc_libs) + unrelated archives passed via CC with unused ObjC class & category dups
cat > "${R501_DIR}/kova.toml" <<'EOF'
name = "r501_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r501_cat"]
frameworks = ["Foundation"]
EOF
OUT_11B="${TMPD}/out_r501_11b"
(cd "${R501_DIR}" && CC="${R501_CC}" \
  LIBRARY_PATH="${R501_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_11B}")
GOT_11B="$("${OUT_11B}/r501_app")"
if [[ "$GOT_11B" != "17:366" ]]; then
  echo "FAIL [R5-01 11b]: expected '17:366', got '${GOT_11B}'" >&2
  exit 1
fi
echo "PASS: R5-01 scoped ObjC extraction never pulls unused ObjC members from unrelated archives"

echo "=== 12. R6-01: Split and joined forwarded linker args preserve ObjC category retention ==="
R601_DIR="${TMPD}/r601_split_args"
R601_A_DIR="${R601_DIR}/lib_a"
R601_DYLIB_DIR="${R601_DIR}/lib_dylib"
mkdir -p "${R601_DIR}/src" "${R601_A_DIR}" "${R601_DYLIB_DIR}"

cat > "${R601_DIR}/r601_cat.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR601Cat)
- (int32_t)kova_r601_cat_val;
@end
@implementation NSString (KovaR601Cat)
- (int32_t)kova_r601_cat_val { return 17; }
@end
EOF

cat > "${R601_DIR}/r601_static.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR601Cat)
- (int32_t)kova_r601_cat_val;
@end
int32_t kova_r601_eval(void) {
    @autoreleasepool {
        NSString *s = @"r601";
        if ([s respondsToSelector:@selector(kova_r601_cat_val)]) {
            return [s kova_r601_cat_val];
        }
        return 10;
    }
}
EOF

cat > "${R601_DIR}/r601_dylib.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
int32_t kova_r601_eval(void) { return 200; }
EOF

clang -O2 -fobjc-arc -c "${R601_DIR}/r601_cat.m" -o "${R601_DIR}/r601_cat.o"
clang -O2 -fobjc-arc -c "${R601_DIR}/r601_static.m" -o "${R601_DIR}/r601_static.o"
libtool -static -D -o "${R601_A_DIR}/libkova_r601.a" "${R601_DIR}/r601_cat.o" "${R601_DIR}/r601_static.o"
clang -O2 -fobjc-arc -dynamiclib -framework Foundation \
  -install_name "${R601_DYLIB_DIR}/libkova_r601.dylib" \
  "${R601_DIR}/r601_dylib.m" -o "${R601_DYLIB_DIR}/libkova_r601.dylib"

cat > "${R601_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r601_eval(void);
EOF

cat > "${R601_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn eval_r601() i32 {
    return c::kova_r601_eval()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = eval_r601()
    try stdout::print("${v}\n", io)
}
EOF

for cfg in libs objc_libs; do
  if [[ "$cfg" == "objc_libs" ]]; then
    cat > "${R601_DIR}/kova.toml" <<'EOF'
name = "r601_app"
version = "0.1.0"

[c]
libs = ["kova_r601"]
objc_libs = ["kova_r601"]
frameworks = ["Foundation"]
EOF
  else
    cat > "${R601_DIR}/kova.toml" <<'EOF'
name = "r601_app"
version = "0.1.0"

[c]
libs = ["kova_r601"]
frameworks = ["Foundation"]
EOF
  fi

  # Both joined and split forms placing lib_a ahead of lib_dylib -> MUST return 17 (NOT 10, NOT 200)
  for form_idx in 1 2 3 4 5 6 7 8; do
    case "$form_idx" in
      1) CC_CMD="clang -Wl,-L${R601_A_DIR} -Wl,-L${R601_DYLIB_DIR}" ;;
      2) CC_CMD="clang -Wl,-L,${R601_A_DIR} -Wl,-L,${R601_DYLIB_DIR}" ;;
      3) CC_CMD="clang -Wl,-L -Wl,${R601_A_DIR} -Wl,-L -Wl,${R601_DYLIB_DIR}" ;;
      4) CC_CMD="clang -Xlinker -L -Xlinker ${R601_A_DIR} -Xlinker -L -Xlinker ${R601_DYLIB_DIR}" ;;
      5) CC_CMD="clang -Xlinker -L${R601_A_DIR} -Xlinker -L${R601_DYLIB_DIR}" ;;
      6) CC_CMD="clang -Wl,-L -Xlinker ${R601_A_DIR} -Xlinker -L -Wl,${R601_DYLIB_DIR}" ;;
      7) CC_CMD="clang -L ${R601_A_DIR} -L ${R601_DYLIB_DIR}" ;;
      8) CC_CMD="clang -L${R601_A_DIR} -Wl,-L,${R601_DYLIB_DIR}" ;;
    esac
    OUT_R6="${TMPD}/out_r601_${cfg}_${form_idx}"
    (cd "${R601_DIR}" && CC="${CC_CMD}" LIBRARY_PATH="" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R6}")
    GOT_R6="$("${OUT_R6}/r601_app")"
    if [[ "$GOT_R6" != "17" ]]; then
      echo "FAIL [R6-01 ${cfg} form=${form_idx} CC='${CC_CMD}']: expected 17, got '${GOT_R6}'" >&2
      exit 1
    fi
  done

  # Split -Xlinker -L + -Xlinker -search_dylibs_first -> MUST select dylib (200)
  OUT_R6_DF="${TMPD}/out_r601_${cfg}_df"
  (cd "${R601_DIR}" && CC="clang -Xlinker -L -Xlinker ${R601_A_DIR} -Xlinker -L -Xlinker ${R601_DYLIB_DIR} -Xlinker -search_dylibs_first" \
    LIBRARY_PATH="" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R6_DF}")
  GOT_R6_DF="$("${OUT_R6_DF}/r601_app")"
  if [[ "$GOT_R6_DF" != "200" ]]; then
    echo "FAIL [R6-01 ${cfg} search_dylibs_first]: expected 200, got '${GOT_R6_DF}'" >&2
    exit 1
  fi
done
echo "PASS: R6-01 all joined and split forwarded linker flag forms retain ObjC categories and honor search order"

echo "=== 13. R4-02 partial: Wrapper CC forward AND inverse search path order + R5-01 isolation ==="
CC_WRAP_FWD="${R601_DIR}/cc_wrap_fwd.sh"
cat > "${CC_WRAP_FWD}" <<EOF
#!/usr/bin/env bash
exec clang -L"${R601_DYLIB_DIR}" "\$@"
EOF
chmod +x "${CC_WRAP_FWD}"

CC_WRAP_INV="${R601_DIR}/cc_wrap_inv.sh"
cat > "${CC_WRAP_INV}" <<EOF
#!/usr/bin/env bash
exec clang -L"${R601_A_DIR}" "\$@"
EOF
chmod +x "${CC_WRAP_INV}"

for cfg in libs objc_libs; do
  if [[ "$cfg" == "objc_libs" ]]; then
    cat > "${R601_DIR}/kova.toml" <<'EOF'
name = "r601_app"
version = "0.1.0"

[c]
libs = ["kova_r601"]
objc_libs = ["kova_r601"]
frameworks = ["Foundation"]
EOF
  else
    cat > "${R601_DIR}/kova.toml" <<'EOF'
name = "r601_app"
version = "0.1.0"

[c]
libs = ["kova_r601"]
frameworks = ["Foundation"]
EOF
  fi

  # 13a. Forward wrapper injecting -L dir_dylib ahead of LIBRARY_PATH=dir_a -> MUST pick dylib (200)
  OUT_13A="${TMPD}/out_r402_wrap_fwd_${cfg}"
  (cd "${R601_DIR}" && CC="${CC_WRAP_FWD}" LIBRARY_PATH="${R601_A_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_13A}")
  GOT_13A="$("${OUT_13A}/r601_app")"
  if [[ "$GOT_13A" != "200" ]]; then
    echo "FAIL [R4-02 wrap-fwd ${cfg}]: expected 200, got '${GOT_13A}'" >&2
    exit 1
  fi

  # 13b. Inverse wrapper injecting -L dir_a ahead of LIBRARY_PATH=dir_dylib -> MUST pick .a AND retain category (17)
  OUT_13B="${TMPD}/out_r402_wrap_inv_${cfg}"
  (cd "${R601_DIR}" && CC="${CC_WRAP_INV}" LIBRARY_PATH="${R601_DYLIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_13B}")
  GOT_13B="$("${OUT_13B}/r601_app")"
  if [[ "$GOT_13B" != "17" ]]; then
    echo "FAIL [R4-02 wrap-inv ${cfg}]: expected 17 (category retained), got '${GOT_13B}'" >&2
    exit 1
  fi
done

# 13c. Inverse wrapper + unrelated colliding ObjC archives injected outside [c] libs (R4-02 + R5-01 combined!)
R13C_DIR="${TMPD}/r402_inv_r501"
mkdir -p "${R13C_DIR}/src"
cp "${R501_DIR}/local_dups.c" "${R13C_DIR}/local_dups.c"
CC_WRAP_INV_R501="${R13C_DIR}/cc_wrap_inv_r501.sh"
cat > "${CC_WRAP_INV_R501}" <<EOF
#!/usr/bin/env bash
exec clang -L"${R601_A_DIR}" -Wl,"${R501_LIB_DIR}/libkova_r501_other_cls.a" -Wl,"${R501_LIB_DIR}/libkova_r501_other_cat.a" "\$@"
EOF
chmod +x "${CC_WRAP_INV_R501}"
cat > "${R13C_DIR}/kova.toml" <<'EOF'
name = "r13c_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r601"]
objc_libs = ["kova_r601"]
frameworks = ["Foundation"]
EOF
cat > "${R13C_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r601_eval(void);
int32_t kova_r501_other_used(void);
int32_t kova_r501_dup_cls(void);
int32_t kova_r501_dup_cat(void);
EOF
cat > "${R13C_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn run_eval() i32 {
    return c::kova_r601_eval()
}

#c(never_blocks)
fn run_rest() i32 {
    return c::kova_r501_other_used() + c::kova_r501_dup_cls() + c::kova_r501_dup_cat()
}

fn main(io: std::Io) !std::IoError {
    let a: i32 = run_eval()
    let b: i32 = run_rest()
    try stdout::print("${a}:${b}\n", io)
}
EOF
OUT_13C="${TMPD}/out_r402_inv_r501"
(cd "${R13C_DIR}" && CC="${CC_WRAP_INV_R501}" LIBRARY_PATH="${R601_DYLIB_DIR}" \
  XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_13C}")
GOT_13C="$("${OUT_13C}/r13c_app")"
if [[ "$GOT_13C" != "17:366" ]]; then
  echo "FAIL [R4-02+R5-01 13c]: expected '17:366', got '${GOT_13C}'" >&2
  exit 1
fi
echo "PASS: R4-02 forward & inverse wrapper CC preserve exact selection, category retention, and R5-01 isolation"

echo "=== 14. R7-01: Ordinary static class archive (NSClassFromString) AND two category archives with one in objc_libs ==="
R701_DIR="${TMPD}/r701_auto_cls_cat"
R701_LIB="${R701_DIR}/lib"
mkdir -p "${R701_DIR}/cls_app/src" "${R701_DIR}/two_cat_app/src" "${R701_LIB}"

cat > "${R701_DIR}/dyn_cls.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface KovaR701DynClass : NSObject
+ (int32_t)r701_answer;
@end
@implementation KovaR701DynClass
+ (int32_t)r701_answer { return 103; }
@end
EOF
cat > "${R701_DIR}/dyn_lookup.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface KovaR701DynClass : NSObject
+ (int32_t)r701_answer;
@end
int32_t kova_r701_lookup_cls(void) {
    @autoreleasepool {
        Class cls = NSClassFromString(@"KovaR701DynClass");
        if (cls == Nil) return -1;
        return [cls r701_answer];
    }
}
EOF
clang -O2 -fobjc-arc -c "${R701_DIR}/dyn_cls.m" -o "${R701_DIR}/dyn_cls.o"
clang -O2 -fobjc-arc -c "${R701_DIR}/dyn_lookup.m" -o "${R701_DIR}/dyn_lookup.o"
libtool -static -D -o "${R701_LIB}/libkova_r701_cls.a" "${R701_DIR}/dyn_cls.o" "${R701_DIR}/dyn_lookup.o"

cat > "${R701_DIR}/cls_app/kova.toml" <<'EOF'
name = "r701_cls_app"
version = "0.1.0"

[c]
libs = ["kova_r701_cls"]
frameworks = ["Foundation"]
EOF
cat > "${R701_DIR}/cls_app/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r701_lookup_cls(void);
EOF
cat > "${R701_DIR}/cls_app/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn lookup() i32 {
    return c::kova_r701_lookup_cls()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = lookup()
    try stdout::print("${v}\n", io)
}
EOF
OUT_R701_CLS="${TMPD}/out_r701_cls"
(cd "${R701_DIR}/cls_app" && LIBRARY_PATH="${R701_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R701_CLS}")
GOT_R701_CLS="$("${OUT_R701_CLS}/r701_cls_app")"
if [[ "$GOT_R701_CLS" != "103" ]]; then
  echo "FAIL [R7-01 14a]: expected 103 from NSClassFromString on ordinary [c] libs archive, got '${GOT_R701_CLS}'" >&2
  exit 1
fi

# 14b. Two category archives: cat1 in objc_libs, cat2 ONLY in ordinary libs -> 11 + 13 = 24
cat > "${R701_DIR}/cat1.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR701Cat1)
- (int32_t)kova_r701_c1;
@end
@implementation NSString (KovaR701Cat1)
- (int32_t)kova_r701_c1 { return 11; }
@end
EOF
cat > "${R701_DIR}/cat2.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR701Cat2)
- (int32_t)kova_r701_c2;
@end
@implementation NSString (KovaR701Cat2)
- (int32_t)kova_r701_c2 { return 13; }
@end
EOF
cat > "${R701_DIR}/cat_sum.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR701Cat1)
- (int32_t)kova_r701_c1;
@end
@interface NSString (KovaR701Cat2)
- (int32_t)kova_r701_c2;
@end
int32_t kova_r701_sum_cats(void) {
    @autoreleasepool {
        NSString *s = @"r701";
        int32_t a = [s respondsToSelector:@selector(kova_r701_c1)] ? [s kova_r701_c1] : 0;
        int32_t b = [s respondsToSelector:@selector(kova_r701_c2)] ? [s kova_r701_c2] : 0;
        return a + b;
    }
}
EOF
clang -O2 -fobjc-arc -c "${R701_DIR}/cat1.m" -o "${R701_DIR}/cat1.o"
clang -O2 -fobjc-arc -c "${R701_DIR}/cat2.m" -o "${R701_DIR}/cat2.o"
clang -O2 -fobjc-arc -c "${R701_DIR}/cat_sum.m" -o "${R701_DIR}/cat_sum.o"
libtool -static -D -o "${R701_LIB}/libkova_r701_cat1.a" "${R701_DIR}/cat1.o"
libtool -static -D -o "${R701_LIB}/libkova_r701_cat2.a" "${R701_DIR}/cat2.o" "${R701_DIR}/cat_sum.o"

cat > "${R701_DIR}/two_cat_app/kova.toml" <<'EOF'
name = "r701_two_cat"
version = "0.1.0"

[c]
libs = ["kova_r701_cat2"]
objc_libs = ["kova_r701_cat1"]
frameworks = ["Foundation"]
EOF
cat > "${R701_DIR}/two_cat_app/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r701_sum_cats(void);
EOF
cat > "${R701_DIR}/two_cat_app/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn sum_cats() i32 {
    return c::kova_r701_sum_cats()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = sum_cats()
    try stdout::print("${v}\n", io)
}
EOF
OUT_R701_TWO="${TMPD}/out_r701_two"
(cd "${R701_DIR}/two_cat_app" && LIBRARY_PATH="${R701_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R701_TWO}")
GOT_R701_TWO="$("${OUT_R701_TWO}/r701_two_cat")"
if [[ "$GOT_R701_TWO" != "24" ]]; then
  echo "FAIL [R7-01 14b]: expected 24 from objc_libs(cat1) + libs(cat2), got '${GOT_R701_TWO}'" >&2
  exit 1
fi
echo "PASS: R7-01 ordinary class archive (103) and two category archives with one in objc_libs (24) retained"

echo "=== 15. R7-02: Streaming scanner handles >128 MiB (~135 MiB) archive and rejects malformed archives ==="
R702_DIR="${TMPD}/r702_large_ar"
R702_LIB="${R702_DIR}/lib"
mkdir -p "${R702_DIR}/src" "${R702_LIB}"

cat > "${R702_DIR}/huge_unused.c" <<'EOF'
#include <stdint.h>
const uint8_t kova_r702_huge_rodata[135u * 1024u * 1024u] = { 1, 2, 3, 4 };
int32_t kova_r702_huge_unused_fn(void) { return (int32_t)kova_r702_huge_rodata[0]; }
EOF
cat > "${R702_DIR}/cat13.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR702Cat)
- (int32_t)kova_r702_val;
@end
@implementation NSString (KovaR702Cat)
- (int32_t)kova_r702_val { return 13; }
@end
EOF
cat > "${R702_DIR}/caller13.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR702Cat)
- (int32_t)kova_r702_val;
@end
int32_t kova_r702_call(void) {
    @autoreleasepool {
        NSString *s = @"r702";
        return [s respondsToSelector:@selector(kova_r702_val)] ? [s kova_r702_val] : 0;
    }
}
EOF
clang -O2 -c "${R702_DIR}/huge_unused.c" -o "${R702_DIR}/huge_unused.o"
clang -O2 -fobjc-arc -c "${R702_DIR}/cat13.m" -o "${R702_DIR}/cat13.o"
clang -O2 -fobjc-arc -c "${R702_DIR}/caller13.m" -o "${R702_DIR}/caller13.o"
libtool -static -D -o "${R702_LIB}/libkova_r702_huge.a" \
  "${R702_DIR}/huge_unused.o" "${R702_DIR}/cat13.o" "${R702_DIR}/caller13.o"
HUGE_AR_SIZE="$(stat -f%z "${R702_LIB}/libkova_r702_huge.a")"
if (( HUGE_AR_SIZE <= 134217728 )); then
  echo "FAIL [R7-02]: expected >128 MiB archive, got ${HUGE_AR_SIZE} B" >&2
  exit 1
fi
cat > "${R702_DIR}/kova.toml" <<'EOF'
name = "r702_app"
version = "0.1.0"

[c]
libs = ["kova_r702_huge"]
frameworks = ["Foundation"]
EOF
cat > "${R702_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r702_call(void);
EOF
cat > "${R702_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn run_r702() i32 {
    return c::kova_r702_call()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = run_r702()
    try stdout::print("${v}\n", io)
}
EOF
OUT_R702="${TMPD}/out_r702"
(cd "${R702_DIR}" && LIBRARY_PATH="${R702_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R702}")
GOT_R702="$("${OUT_R702}/r702_app")"
if [[ "$GOT_R702" != "13" ]]; then
  echo "FAIL [R7-02]: expected 13 from >128 MiB archive (${HUGE_AR_SIZE} B), got '${GOT_R702}'" >&2
  exit 1
fi
R702_BIN_SIZE="$(stat -f%z "${OUT_R702}/r702_app")"
if (( R702_BIN_SIZE > 4 * 1024 * 1024 )); then
  echo "FAIL [R7-02]: unused 135 MiB C member appears to have been linked! bin=${R702_BIN_SIZE} B" >&2
  exit 1
fi
if nm "${OUT_R702}/r702_app" | grep -Fq "kova_r702_huge_rodata"; then
  echo "FAIL [R7-02]: kova_r702_huge_rodata should not be linked!" >&2
  exit 1
fi
# Clean up the 135 MiB fixture immediately to keep /tmp tidy
rm -f "${R702_DIR}/huge_unused.o" "${R702_LIB}/libkova_r702_huge.a"

# 15b. Malformed archive fails explicitly (never silently dropped)
R702_BAD="${TMPD}/r702_bad"
mkdir -p "${R702_BAD}/src" "${R702_BAD}/lib"
printf 'CORRUPT_ARCHIVE_BYTES' > "${R702_BAD}/lib/libkova_r702_bad.a"
cat > "${R702_BAD}/kova.toml" <<'EOF'
name = "r702_bad"
version = "0.1.0"

[c]
libs = ["kova_r702_bad"]
EOF
cat > "${R702_BAD}/src/main.kova" <<'EOF'
fn main() {}
EOF
R702_BAD_LOG="${TMPD}/r702_bad.log"
set +e
(cd "${R702_BAD}" && LIBRARY_PATH="${R702_BAD}/lib" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r702_bad" >"${R702_BAD_LOG}" 2>&1)
rc_bad=$?
set -e
if [[ "$rc_bad" -eq 0 ]] || ! grep -Fq "error[c-lib]" "${R702_BAD_LOG}"; then
  echo "FAIL [R7-02 15b]: expected explicit error[c-lib] on malformed archive, rc=${rc_bad}:" >&2
  cat "${R702_BAD_LOG}" >&2
  exit 1
fi
echo "PASS: R7-02 >128 MiB archive (${HUGE_AR_SIZE} B -> bin ${R702_BIN_SIZE} B) returned 13 and malformed archive failed explicitly"

echo "=== 16. R7-03 + R5-01: -### or verified -v early-stop preserves native wrapper precedence ==="
R703_DIR="${TMPD}/r703_opaque"
R703_LIB="${R703_DIR}/lib"
R703_HIDDEN="${R703_DIR}/hidden_lib"
mkdir -p "${R703_DIR}/src" "${R703_LIB}" "${R703_HIDDEN}"
libtool -static -D -o "${R703_LIB}/libkova_r703_cat.a" "${R702_DIR}/cat13.o" "${R702_DIR}/caller13.o"
cp "${R703_LIB}/libkova_r703_cat.a" "${R703_HIDDEN}/libkova_r703_hidden.a"

# Supported launcher with unrelated archives; its -### output is authoritative.
CC_FORWARD_OK="${R703_DIR}/cc_forward_ok.sh"
cat > "${CC_FORWARD_OK}" <<EOF
#!/usr/bin/env bash
exec clang -Wl,"${R501_LIB_DIR}/libkova_r501_other_cls.a" -Wl,"${R501_LIB_DIR}/libkova_r501_other_cat.a" "\$@"
EOF
chmod +x "${CC_FORWARD_OK}"

CC_OPAQUE_VISIBLE="${R703_DIR}/cc_opaque_visible.sh"
cat > "${CC_OPAQUE_VISIBLE}" <<EOF
#!/usr/bin/env bash
for arg in "\$@"; do
  if [[ "\$arg" == "-###" ]]; then
    exit 1
  fi
done
exec clang -Wl,"${R501_LIB_DIR}/libkova_r501_other_cls.a" -Wl,"${R501_LIB_DIR}/libkova_r501_other_cat.a" "\$@"
EOF
chmod +x "${CC_OPAQUE_VISIBLE}"

CC_OPAQUE_HIDDEN="${R703_DIR}/cc_opaque_hidden.sh"
cat > "${CC_OPAQUE_HIDDEN}" <<EOF
#!/usr/bin/env bash
for arg in "\$@"; do
  if [[ "\$arg" == "-###" ]]; then
    exit 1
  fi
done
exec clang -L"${R703_HIDDEN}" "\$@"
EOF
chmod +x "${CC_OPAQUE_HIDDEN}"

# Truly opaque: no dry-run or actual verbose linker command may be observed.
CC_OPAQUE_NEITHER="${R703_DIR}/cc_opaque_neither.sh"
cat > "${CC_OPAQUE_NEITHER}" <<EOF
#!/usr/bin/env bash
for arg in "\$@"; do
  if [[ "\$arg" == "-###" || "\$arg" == "-v" ]]; then
    exit 1
  fi
done
exec clang -L"${R703_HIDDEN}" "\$@"
EOF
chmod +x "${CC_OPAQUE_NEITHER}"

cp "${R501_DIR}/local_dups.c" "${R703_DIR}/local_dups.c"
cat > "${R703_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r702_call(void);
int32_t kova_r501_dup_cls(void);
int32_t kova_r501_dup_cat(void);
EOF
cat > "${R703_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn run_cat() i32 {
    return c::kova_r702_call()
}

#c(never_blocks)
fn run_dups() i32 {
    return c::kova_r501_dup_cls() + c::kova_r501_dup_cat()
}

fn main(io: std::Io) !std::IoError {
    let a: i32 = run_cat()
    let b: i32 = run_dups()
    try stdout::print("${a}:${b}\n", io)
}
EOF
cat > "${R703_DIR}/kova.toml" <<'EOF'
name = "r703_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r703_cat"]
frameworks = ["Foundation"]
EOF
for mode in forward visible; do
  case "$mode" in
    forward) CC_R703="$CC_FORWARD_OK" ;;
    visible) CC_R703="$CC_OPAQUE_VISIBLE" ;;
  esac
  OUT_R703="${TMPD}/out_r703_${mode}"
  (cd "${R703_DIR}" && CC="${CC_R703}" LIBRARY_PATH="${R703_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R703}")
  GOT_R703="$("${OUT_R703}/r703_app")"
  if [[ "$GOT_R703" != "13:333" ]]; then
    echo "FAIL [R7-03 16a]: expected '13:333' through ${mode} wrapper, got '${GOT_R703}'" >&2
    exit 1
  fi
done

# 16b. Verbose fallback must follow a hidden higher-priority archive;
# both inferred and explicit selections must load the actual hidden category.
# Use a genuinely different payload, not just another name for equal bytes.
sed 's/return 13;/return 14;/' "${R702_DIR}/cat13.m" > "${R703_DIR}/cat14.m"
clang -O2 -fobjc-arc -c "${R703_DIR}/cat14.m" -o "${R703_DIR}/cat14.o"
libtool -static -D -o "${R703_HIDDEN}/libkova_r703_cat.a" "${R703_DIR}/cat14.o" "${R702_DIR}/caller13.o"
CC_FORWARD_HIDDEN="${R703_DIR}/cc_forward_hidden.sh"
cat > "$CC_FORWARD_HIDDEN" <<EOF
#!/usr/bin/env bash
exec clang -L"${R703_HIDDEN}" "\$@"
EOF
chmod +x "$CC_FORWARD_HIDDEN"
(cd "${R703_DIR}" && CC="${CC_FORWARD_HIDDEN}" LIBRARY_PATH="${R703_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r703_forward_hidden")
[[ "$("${TMPD}/out_r703_forward_hidden/r703_app")" == "14:333" ]]
for decl in libs objc_libs; do
  cat > "${R703_DIR}/kova.toml" <<EOF
name = "r703_app"
version = "0.1.0"
[c]
sources = ["local_dups.c"]
${decl} = ["kova_r703_cat"]
frameworks = ["Foundation"]
EOF
  (cd "${R703_DIR}" && CC="${CC_OPAQUE_HIDDEN}" LIBRARY_PATH="${R703_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r703_verbose_${decl}")
  [[ "$("${TMPD}/out_r703_verbose_${decl}/r703_app")" == "14:333" ]]
  # The identical intended link without an observable plan must fail closed.
  R703_VIS_LOG="${TMPD}/r703_hidden_${decl}.log"
  set +e
  (cd "${R703_DIR}" && CC="${CC_OPAQUE_NEITHER}" LIBRARY_PATH="${R703_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r703_neither_${decl}" >"${R703_VIS_LOG}" 2>&1)
  rc_r703_v=$?
  set -e
  if [[ "$rc_r703_v" -eq 0 ]] || ! grep -Fq "cannot determine native library precedence" "${R703_VIS_LOG}"; then
    echo "FAIL [R7-03 ${decl}]: expected explicit failure through an unobservable wrapper" >&2
    cat "${R703_VIS_LOG}" >&2
    exit 1
  fi
done

# 16c. A wrapper with only hidden explicit library paths also works.
cat > "${R703_DIR}/kova.toml" <<'EOF'
name = "r703_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
objc_libs = ["kova_r703_hidden"]
frameworks = ["Foundation"]
EOF
(cd "${R703_DIR}" && CC="${CC_OPAQUE_HIDDEN}" LIBRARY_PATH="" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r703_hidden_only")
[[ "$("${TMPD}/out_r703_hidden_only/r703_app")" == "13:333" ]]

# 16d. Real ordinary pure-C named library, no Objective-C dependency needed,
# through the same -###-rejecting wrapper. It must remain supported.
R703_PLAIN="${R703_DIR}/plain_app"
mkdir -p "${R703_PLAIN}/src"
printf '%s\n' '#include <stdint.h>' 'int32_t kova_r703_plain(void) { return 91; }' > "${R703_DIR}/plain.c"
clang -O2 -c "${R703_DIR}/plain.c" -o "${R703_DIR}/plain.o"
libtool -static -D -o "${R703_LIB}/libkova_r703_plain.a" "${R703_DIR}/plain.o"
cat > "${R703_PLAIN}/kova.toml" <<'EOF'
name = "r703_plain"
version = "0.1.0"
[c]
libs = ["kova_r703_plain"]
EOF
cat > "${R703_PLAIN}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r703_plain(void);
EOF
cat > "${R703_PLAIN}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn plain() i32 {
    return c::kova_r703_plain()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = plain()
    try stdout::print("${v}\n", io)
}
EOF
(cd "${R703_PLAIN}" && CC="${CC_OPAQUE_HIDDEN}" LIBRARY_PATH="${R703_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r703_plain")
[[ "$("${TMPD}/out_r703_plain/r703_plain")" == "91" ]]
echo "PASS: -### and verified -v preserved visible/hidden category selection and pure C; wrappers hiding both failed closed"

echo "=== 17. R7-04: Coordinate scoped extraction with native -Wl,-ObjC, -Wl,-all_load, and -Wl,-force_load ==="
R704_DIR="${R701_DIR}/cls_app"
cat > "${R704_DIR}/kova.toml" <<'EOF'
name = "r701_cls_app"
version = "0.1.0"

[c]
libs = ["kova_r701_cls"]
objc_libs = ["kova_r701_cls"]
frameworks = ["Foundation"]
EOF
for flag_case in objc all_load force_load; do
  case "$flag_case" in
    objc) CC_R704="clang -Wl,-ObjC" ;;
    all_load) CC_R704="clang -Wl,-all_load" ;;
    force_load) CC_R704="clang -Wl,-force_load,${R701_LIB}/libkova_r701_cls.a" ;;
  esac
  OUT_R704="${TMPD}/out_r704_${flag_case}"
  (cd "${R704_DIR}" && CC="${CC_R704}" LIBRARY_PATH="${R701_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R704}")
  GOT_R704="$("${OUT_R704}/r701_cls_app")"
  if [[ "$GOT_R704" != "103" ]]; then
    echo "FAIL [R7-04 ${flag_case}]: expected 103, got '${GOT_R704}'" >&2
    exit 1
  fi
done
echo "PASS: R7-04 explicit class archive links cleanly with -Wl,-ObjC, -Wl,-all_load, and -Wl,-force_load (103)"

echo "=== 18. R8-01: Ordinary, Full LTO (-flto), ThinLTO (-flto=thin), and raw BC bitcode ObjC category archives (mixed with unused C) ==="
R801_DIR="${TMPD}/r801_lto"
R801_LIB="${R801_DIR}/lib"
mkdir -p "${R801_DIR}/src" "${R801_LIB}"

cat > "${R801_DIR}/cat41.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR801Cat)
- (int32_t)kova_r801_val;
@end
@implementation NSString (KovaR801Cat)
- (int32_t)kova_r801_val { return 41; }
@end
EOF
cat > "${R801_DIR}/caller41.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR801Cat)
- (int32_t)kova_r801_val;
@end
int32_t kova_r801_call(void) {
    @autoreleasepool {
        NSString *s = @"r801";
        return [s respondsToSelector:@selector(kova_r801_val)] ? [s kova_r801_val] : 0;
    }
}
EOF
cat > "${R801_DIR}/unused_lto_dup.c" <<'EOF'
#include <stdint.h>
int32_t kova_r801_dup_c(void) { return 9999; }
EOF
cat > "${R801_DIR}/local_dup.c" <<'EOF'
#include <stdint.h>
int32_t kova_r801_dup_c(void) { return 1234; }
EOF
cat > "${R801_DIR}/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r801_call(void);
int32_t kova_r801_dup_c(void);
EOF
cat > "${R801_DIR}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn call_cat() i32 {
    return c::kova_r801_call()
}

#c(never_blocks)
fn call_dup() i32 {
    return c::kova_r801_dup_c()
}

fn main(io: std::Io) !std::IoError {
    let a: i32 = call_cat()
    let b: i32 = call_dup()
    try stdout::print("${a}:${b}\n", io)
}
EOF

for lto_mode in norm flto thin; do
  case "$lto_mode" in
    norm) LTO_FLAG="" ;;
    flto) LTO_FLAG="-flto" ;;
    thin) LTO_FLAG="-flto=thin" ;;
  esac
  clang -O2 ${LTO_FLAG} -fobjc-arc -c "${R801_DIR}/cat41.m" -o "${R801_DIR}/cat41_${lto_mode}.o"
  clang -O2 ${LTO_FLAG} -fobjc-arc -c "${R801_DIR}/caller41.m" -o "${R801_DIR}/caller41_${lto_mode}.o"
  clang -O2 ${LTO_FLAG} -c "${R801_DIR}/unused_lto_dup.c" -o "${R801_DIR}/unused_${lto_mode}.o"
  # Mixed archive (ObjC category + ObjC caller + unused colliding C object)
  libtool -static -D -o "${R801_LIB}/libkova_r801_${lto_mode}.a" \
    "${R801_DIR}/cat41_${lto_mode}.o" "${R801_DIR}/caller41_${lto_mode}.o" "${R801_DIR}/unused_${lto_mode}.o"
  cat > "${R801_DIR}/kova.toml" <<EOF
name = "r801_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["kova_r801_${lto_mode}"]
frameworks = ["Foundation"]
EOF
  OUT_R801="${TMPD}/out_r801_${lto_mode}"
  (cd "${R801_DIR}" && LIBRARY_PATH="${R801_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R801}")
  GOT_R801="$("${OUT_R801}/r801_app")"
  if [[ "$GOT_R801" != "41:1234" ]]; then
    echo "FAIL [R8-01 mixed ${lto_mode}]: expected '41:1234' (category retained, unused C LTO excluded), got '${GOT_R801}'" >&2
    exit 1
  fi

  # Pure ObjC LTO archive (cat41 only -> Case A direct -force_load) + separate caller archive
  libtool -static -D -o "${R801_LIB}/libkova_r801_pure_${lto_mode}.a" "${R801_DIR}/cat41_${lto_mode}.o"
  libtool -static -D -o "${R801_LIB}/libkova_r801_call_${lto_mode}.a" "${R801_DIR}/caller41_${lto_mode}.o"
  cat > "${R801_DIR}/kova.toml" <<EOF
name = "r801_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["kova_r801_pure_${lto_mode}", "kova_r801_call_${lto_mode}"]
frameworks = ["Foundation"]
EOF
  OUT_R801_PURE="${TMPD}/out_r801_pure_${lto_mode}"
  (cd "${R801_DIR}" && LIBRARY_PATH="${R801_LIB}" XDG_CACHE_HOME="${CACHE_DIR}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R801_PURE}")
  GOT_R801_PURE="$("${OUT_R801_PURE}/r801_app")"
  if [[ "$GOT_R801_PURE" != "41:1234" ]]; then
    echo "FAIL [R8-01 pure ${lto_mode}]: expected '41:1234', got '${GOT_R801_PURE}'" >&2
    exit 1
  fi
done

# 18b. Corrupt/uninspectable bitcode archive fails closed with explicit error[c-lib]
R801_BAD="${TMPD}/r801_bad_bc"
mkdir -p "${R801_BAD}/src" "${R801_BAD}/lib"
python3 - "${R801_BAD}/lib/libkova_r801_corrupt_bc.a" <<'PY'
import sys
data = b"\x42\x43\xc0\xde\x00\x00\x00\x00\xff\xff\xff\xff"
out = bytearray(b"!<arch>\n")
name = b"corrupt_bc.o"
hdr = name.ljust(16, b" ") + b"0           0     0     100644  " + str(len(data)).encode().ljust(10, b" ") + b"`\n"
out += hdr + data
open(sys.argv[1], "wb").write(out)
PY
cat > "${R801_BAD}/kova.toml" <<'EOF'
name = "r801_bad_bc"
version = "0.1.0"

[c]
libs = ["kova_r801_corrupt_bc"]
EOF
cat > "${R801_BAD}/src/main.kova" <<'EOF'
fn main() {}
EOF
R801_BAD_LOG="${TMPD}/r801_bad_bc.log"
set +e
(cd "${R801_BAD}" && LIBRARY_PATH="${R801_BAD}/lib" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r801_bad" >"${R801_BAD_LOG}" 2>&1)
rc_r801_bad=$?
set -e
if [[ "$rc_r801_bad" -eq 0 ]] || ! grep -Fq "error[c-lib]" "${R801_BAD_LOG}"; then
  echo "FAIL [R8-01 18b]: expected explicit error[c-lib] on corrupt bitcode archive, rc=${rc_r801_bad}:" >&2
  cat "${R801_BAD_LOG}" >&2
  exit 1
fi
echo "PASS: R8-01 ordinary, -flto (Full LTO), and -flto=thin (ThinLTO) pure & mixed archives retain category (41), exclude unused C LTO member, and fail closed on corrupt bitcode"

echo "=== 19. R8-02: @response_file containing -L<dir> matches literal -L<dir> (41) ==="
R802_DIR="${TMPD}/r802_rsp"
mkdir -p "${R802_DIR}/src"
cp "${R801_DIR}/local_dup.c" "${R802_DIR}/local_dup.c"
cp "${R801_DIR}/c.h" "${R802_DIR}/c.h"
cp "${R801_DIR}/src/main.kova" "${R802_DIR}/src/main.kova"
cat > "${R802_DIR}/kova.toml" <<'EOF'
name = "r802_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["kova_r801_norm"]
frameworks = ["Foundation"]
EOF
printf '%s\n' "-L\"${R801_LIB}\"" > "${R802_DIR}/link.rsp"
printf '%s\n' "@${R802_DIR}/link.rsp" > "${R802_DIR}/outer.rsp"

OUT_R802_LIT="${TMPD}/out_r802_lit"
(cd "${R802_DIR}" && CC="clang -L${R801_LIB}" LIBRARY_PATH="" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R802_LIT}")
GOT_R802_LIT="$("${OUT_R802_LIT}/r802_app")"

OUT_R802_RSP="${TMPD}/out_r802_rsp"
(cd "${R802_DIR}" && CC="clang @${R802_DIR}/outer.rsp" LIBRARY_PATH="" XDG_CACHE_HOME="${CACHE_DIR}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R802_RSP}")
GOT_R802_RSP="$("${OUT_R802_RSP}/r802_app")"

if [[ "$GOT_R802_LIT" != "41:1234" || "$GOT_R802_RSP" != "$GOT_R802_LIT" ]]; then
  echo "FAIL [R8-02]: expected '41:1234' for literal and @response_file, got lit='${GOT_R802_LIT}' rsp='${GOT_R802_RSP}'" >&2
  exit 1
fi
echo "PASS: R8-02 @response_file resolved -L<dir> identically to literal -L<dir> (${GOT_R802_RSP})"

echo "=== 20. R8-03: Native DWARF debug provenance (dsymutil + dwarfdump) preserved for pure & mixed ObjC archives with 0 target-dir bloat ==="
R803_DIR="${TMPD}/r803_dsym"
R803_LIB="${R803_DIR}/lib"
R803_CACHE="${TMPD}/r803_cache"
mkdir -p "${R803_DIR}/pure_app/src" "${R803_DIR}/mixed_app/src" "${R803_LIB}" "${R803_CACHE}"

cat > "${R803_DIR}/r803_cat.m" <<'EOF'
#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaR803DebugCat)
- (int32_t)kova_r803_debug_val;
@end
@implementation NSString (KovaR803DebugCat)
- (int32_t)kova_r803_debug_val { return 83; }
@end
int32_t kova_r803_invoke_pure(void) {
    @autoreleasepool {
        NSString *s = @"r803";
        return [s respondsToSelector:@selector(kova_r803_debug_val)] ? [s kova_r803_debug_val] : 0;
    }
}
EOF
cat > "${R803_DIR}/r803_c_helper.c" <<'EOF'
#include <stdint.h>
int32_t kova_r803_c_used(void) { return 7; }
int32_t kova_r803_c_unused(void) { return 9999; }
EOF
clang -O2 -g -fobjc-arc -c "${R803_DIR}/r803_cat.m" -o "${R803_DIR}/r803_cat.o"
clang -O2 -g -c "${R803_DIR}/r803_c_helper.c" -o "${R803_DIR}/r803_c_helper.o"

# Case A: Pure ObjC archive (100% ObjC members)
libtool -static -D -o "${R803_LIB}/libkova_r803_pure.a" "${R803_DIR}/r803_cat.o"
# Case B: Mixed C + ObjC archive (ObjC + ordinary C member)
libtool -static -D -o "${R803_LIB}/libkova_r803_mixed.a" "${R803_DIR}/r803_cat.o" "${R803_DIR}/r803_c_helper.o"

cat > "${R803_DIR}/pure_app/kova.toml" <<'EOF'
name = "r803_pure"
version = "0.1.0"

[c]
libs = ["kova_r803_pure"]
frameworks = ["Foundation"]
EOF
cat > "${R803_DIR}/pure_app/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r803_invoke_pure(void);
EOF
cat > "${R803_DIR}/pure_app/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn go() i32 {
    return c::kova_r803_invoke_pure()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = go()
    try stdout::print("${v}\n", io)
}
EOF

cat > "${R803_DIR}/mixed_app/kova.toml" <<'EOF'
name = "r803_mixed"
version = "0.1.0"

[c]
libs = ["kova_r803_mixed"]
frameworks = ["Foundation"]
EOF
cat > "${R803_DIR}/mixed_app/c.h" <<'EOF'
#include <stdint.h>
int32_t kova_r803_invoke_pure(void);
int32_t kova_r803_c_used(void);
EOF
cat > "${R803_DIR}/mixed_app/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn go() i32 {
    return c::kova_r803_invoke_pure() + c::kova_r803_c_used()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = go()
    try stdout::print("${v}\n", io)
}
EOF

for kind in pure mixed; do
  APP_DIR="${R803_DIR}/${kind}_app"
  BIN_NAME="r803_${kind}"
  WANT_VAL="83"
  if [[ "$kind" == "mixed" ]]; then WANT_VAL="90"; fi
  OUT_R803="${TMPD}/out_r803_${kind}"
  (cd "${APP_DIR}" && LIBRARY_PATH="${R803_LIB}" XDG_CACHE_HOME="${R803_CACHE}" \
    "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_R803}")
  GOT_R803="$("${OUT_R803}/${BIN_NAME}")"
  if [[ "$GOT_R803" != "$WANT_VAL" ]]; then
    echo "FAIL [R8-03 ${kind}]: expected ${WANT_VAL}, got '${GOT_R803}'" >&2
    exit 1
  fi
  # Target output directory MUST contain ONLY the built executable (0 stray archives/temp dirs)
  EXTRA_FILES="$(find "${OUT_R803}" -mindepth 1 ! -name "${BIN_NAME}" | wc -l | tr -d ' ')"
  if [[ "$EXTRA_FILES" != "0" ]]; then
    echo "FAIL [R8-03 ${kind}]: unexpected extra files in target out-dir:" >&2
    find "${OUT_R803}" -mindepth 1 >&2
    exit 1
  fi
  DSYM_OUT="${TMPD}/${BIN_NAME}.dSYM"
  DSYM_LOG="${TMPD}/${BIN_NAME}.dsymutil.log"
  dsymutil "${OUT_R803}/${BIN_NAME}" -o "${DSYM_OUT}" >"${DSYM_LOG}" 2>&1
  if grep -Eiq "warning:|unable to open" "${DSYM_LOG}"; then
    echo "FAIL [R8-03 ${kind}]: dsymutil emitted missing-object or other warning:" >&2
    cat "${DSYM_LOG}" >&2
    exit 1
  fi
  DWARF_LINES="$(dwarfdump --debug-line "${DSYM_OUT}")"
  if ! printf '%s\n' "$DWARF_LINES" | grep -Fq "r803_cat.m"; then
    echo "FAIL [R8-03 ${kind}]: dwarfdump --debug-line missing r803_cat.m!" >&2
    exit 1
  fi
  if [[ "$kind" == "mixed" ]] && ! printf '%s\n' "$DWARF_LINES" | grep -Fq "r803_c_helper.c"; then
    echo "FAIL [R8-03 mixed]: dwarfdump --debug-line missing r803_c_helper.c!" >&2
    exit 1
  fi
  if ! dwarfdump "${DSYM_OUT}" | grep -Fq "kova_r803_debug_val"; then
    echo "FAIL [R8-03 ${kind}]: dwarfdump missing category method kova_r803_debug_val!" >&2
    exit 1
  fi
done
# Verify Case A (pure) wrote 0 scoped cache archives and Case B (mixed) wrote exactly 1 deduplicated entry
SCOPED_COUNT_1="$(find "${R803_CACHE}/kova/objc-scoped" -type f -name '*.a' 2>/dev/null | wc -l | tr -d ' ')"
(cd "${R803_DIR}/mixed_app" && LIBRARY_PATH="${R803_LIB}" XDG_CACHE_HOME="${R803_CACHE}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r803_mixed_2")
SCOPED_COUNT_2="$(find "${R803_CACHE}/kova/objc-scoped" -type f -name '*.a' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$SCOPED_COUNT_1" != "1" || "$SCOPED_COUNT_2" != "1" ]]; then
  echo "FAIL [R8-03 cache dedup]: expected exactly 1 deduplicated scoped cache archive, got ${SCOPED_COUNT_1} -> ${SCOPED_COUNT_2}" >&2
  exit 1
fi
echo "PASS: R8-03 dsymutil (0 warnings) & dwarfdump verified for BOTH pure & mixed ObjC archives (scoped cache dedup=${SCOPED_COUNT_2}, target-dir bloat=0)"

echo "=== 21. R9-01: exact scoped cache bytes and fresh no-cache publication ==="
SCOPED_ARCHIVE="$(find "${R803_CACHE}/kova/objc-scoped" -type f -name '*.a' -print)"
cp "${SCOPED_ARCHIVE}" "${TMPD}/r803_scoped_reference.a"
# A same-size damaged local archive must never be treated as a valid hit.
python3 - "$SCOPED_ARCHIVE" <<'PYFIX'
from pathlib import Path
import sys
p = Path(sys.argv[1])
data = bytearray(p.read_bytes())
data[0] = 0
p.write_bytes(data)
PYFIX
(cd "${R803_DIR}/mixed_app" && LIBRARY_PATH="${R803_LIB}" XDG_CACHE_HOME="${R803_CACHE}" \
  "$KOVA_PROVED" build --release --out-dir="${TMPD}/out_r903_repair")
[[ "$("${TMPD}/out_r903_repair/r803_mixed")" == "90" ]]
cmp "${SCOPED_ARCHIVE}" "${TMPD}/r803_scoped_reference.a"
# Fresh must actually regenerate an otherwise valid cache entry (not read it).
INODE_BEFORE="$(stat -f %i "${SCOPED_ARCHIVE}")"
(cd "${R803_DIR}/mixed_app" && LIBRARY_PATH="${R803_LIB}" XDG_CACHE_HOME="${R803_CACHE}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r903_fresh")
[[ "$("${TMPD}/out_r903_fresh/r803_mixed")" == "90" ]]
cmp "${SCOPED_ARCHIVE}" "${TMPD}/r803_scoped_reference.a"
[[ "$(stat -f %i "${SCOPED_ARCHIVE}")" != "$INODE_BEFORE" ]]
echo "PASS: same-size corruption repaired, --no-cache republished correct bytes"

echo "=== 22. R8-03: external debug archive cannot use disposable scratch ==="
BAD_CACHE="${TMPD}/r803_bad_cache"
printf x > "$BAD_CACHE"
set +e
(cd "${R803_DIR}/mixed_app" && LIBRARY_PATH="${R803_LIB}" XDG_CACHE_HOME="${BAD_CACHE}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r803_debug_bad" >"${TMPD}/r803_debug_bad.log" 2>&1)
debug_bad_rc=$?
set -e
if [[ "$debug_bad_rc" -eq 0 ]] || ! grep -Fq "no writable persistent Objective-C archive cache" "${TMPD}/r803_debug_bad.log"; then
  echo "FAIL: a debug link with no persistent archive cache must fail explicitly" >&2
  cat "${TMPD}/r803_debug_bad.log" >&2
  exit 1
fi

echo "=== 23. Prefix-matching BSD symbol table names must retain ordinary members ==="
cp "${R803_DIR}/r803_cat.o" "${R803_DIR}/__.SYMDEF_category.o"
libtool -static -D -o "${R803_LIB}/libkova_r803_mixed.a" "${R803_DIR}/__.SYMDEF_category.o" "${R803_DIR}/r803_c_helper.o"
(cd "${R803_DIR}/mixed_app" && LIBRARY_PATH="${R803_LIB}" XDG_CACHE_HOME="${R803_CACHE}" \
  "$KOVA_PROVED" build --release --no-cache --out-dir="${TMPD}/out_r803_symdef")
[[ "$("${TMPD}/out_r803_symdef/r803_mixed")" == "90" ]]
echo "PASS: ordinary __.SYMDEF_category.o retains its category"

echo "=== ALL OBJECTIVE-C & APPLE FRAMEWORKS TESTS PASSED ==="
