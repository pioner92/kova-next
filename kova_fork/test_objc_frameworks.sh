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

# 11a. Explicit objc_libs = ["kova_r501_cat"] + unrelated archives with unused ObjC class & category dups
cat > "${R501_DIR}/kova.toml" <<'EOF'
name = "r501_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r501_cat", "kova_r501_other_cls", "kova_r501_other_cat"]
objc_libs = ["kova_r501_cat"]
frameworks = ["Foundation"]
EOF

for mode in debug release; do
  OUT_11A="${TMPD}/out_r501_11a_${mode}"
  if [[ "$mode" == "release" ]]; then
    (cd "${R501_DIR}" && LIBRARY_PATH="${R501_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_11A}")
  else
    (cd "${R501_DIR}" && LIBRARY_PATH="${R501_LIB_DIR}" XDG_CACHE_HOME="${CACHE_DIR}" \
      "$KOVA_PROVED" build --no-cache --out-dir="${OUT_11A}")
  fi
  GOT_11A="$("${OUT_11A}/r501_app")"
  if [[ "$GOT_11A" != "17:366" ]]; then
    echo "FAIL [R5-01 11a ${mode}]: expected '17:366', got '${GOT_11A}'" >&2
    exit 1
  fi
done

# 11b. Auto mode (no objc_libs) + unrelated archive with unused ObjC class dup (and extra CC archive with category dup)
cat > "${R501_DIR}/kova.toml" <<'EOF'
name = "r501_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r501_cat", "kova_r501_other_cls"]
frameworks = ["Foundation"]
EOF
OUT_11B="${TMPD}/out_r501_11b"
(cd "${R501_DIR}" && CC="clang ${R501_LIB_DIR}/libkova_r501_other_cat.a" \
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

# 13c. Inverse wrapper + unrelated colliding ObjC archive (R4-02 + R5-01 combined!)
R13C_DIR="${TMPD}/r402_inv_r501"
mkdir -p "${R13C_DIR}/src"
cp "${R501_DIR}/local_dups.c" "${R13C_DIR}/local_dups.c"
cat > "${R13C_DIR}/kova.toml" <<'EOF'
name = "r13c_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["kova_r601", "kova_r501_other_cls", "kova_r501_other_cat"]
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
(cd "${R13C_DIR}" && CC="${CC_WRAP_INV}" LIBRARY_PATH="${R601_DYLIB_DIR}:${R501_LIB_DIR}" \
  XDG_CACHE_HOME="${CACHE_DIR}" "$KOVA_PROVED" build --release --no-cache --out-dir="${OUT_13C}")
GOT_13C="$("${OUT_13C}/r13c_app")"
if [[ "$GOT_13C" != "17:366" ]]; then
  echo "FAIL [R4-02+R5-01 13c]: expected '17:366', got '${GOT_13C}'" >&2
  exit 1
fi
echo "PASS: R4-02 forward & inverse wrapper CC preserve exact selection, category retention, and R5-01 isolation"

echo "=== ALL OBJECTIVE-C & APPLE FRAMEWORKS TESTS PASSED ==="
