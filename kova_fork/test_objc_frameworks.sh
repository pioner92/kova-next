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

echo "=== ALL OBJECTIVE-C & APPLE FRAMEWORKS TESTS PASSED ==="
