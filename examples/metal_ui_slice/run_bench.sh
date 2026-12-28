#!/usr/bin/env bash
# Reproducible verification, sanitization, proof-gated release build, and 120 Hz Metal benchmark
# gate for the Kova Next native macOS Metal + AppKit UI vertical slice.
set -euo pipefail

PKG_DIR="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$PKG_DIR/../.." && pwd)"
KPROVE="${KPROVE:-$LANG_ROOT/kprove/kova-out/release/kprove}"
KOVA_PROVED="${KOVA_PROVED:-$LANG_ROOT/kova_fork/src_work/kova-out/release/kova_proved}"
FRAMES="${FRAMES:-240}"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi
if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved binary not found at $KOVA_PROVED" >&2
  exit 1
fi

TMPD="$(mktemp -d "${TMPDIR:-/tmp}/metal_ui_slice_gate.XXXXXX")"
trap 'rm -rf "$TMPD"' EXIT

CERT_PATH="${TMPD}/metal_ui_slice.kproof"
TEST_CACHE_DIR="${TMPD}/test_cache"
BUILD_CACHE_DIR="${TMPD}/build_cache"
OUT_COLD="${TMPD}/out_cold"
OUT_WARM="${TMPD}/out_warm"
mkdir -p "$TEST_CACHE_DIR" "$BUILD_CACHE_DIR"

now_ms() {
  python3 -c 'import time; print(int(time.monotonic() * 1000))'
}

echo "=== 1. Dual-solver formal verification (Z3 + cvc5) + proof certificate ==="
T_KP0="$(now_ms)"
"$KPROVE" --package --solver=both --no-cache --audit-callers --summary \
  --emit-proof-cert="$CERT_PATH" "$PKG_DIR"
T_KP1="$(now_ms)"
echo "kprove_wall_ms=$((T_KP1 - T_KP0))"
echo "proof_cert_entries=$(grep -vc '^@\|^kprove-cert' "$CERT_PATH")"

echo ""
echo "=== 2. Sanitized & release test suites (ASan + UBSan + Objective-C ARC leak check) ==="
(cd "$PKG_DIR" && XDG_CACHE_HOME="$TEST_CACHE_DIR" "$KOVA_PROVED" test --sanitize)
(cd "$PKG_DIR" && XDG_CACHE_HOME="$TEST_CACHE_DIR" "$KOVA_PROVED" test --release)

echo ""
echo "=== 3. Proof-gated release build (cold vs warm) with ObjC ARC + Apple frameworks ==="
T_COLD0="$(now_ms)"
(cd "$PKG_DIR" && XDG_CACHE_HOME="$BUILD_CACHE_DIR" KOVA_PROVED_CERT="$CERT_PATH" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_COLD")
T_COLD1="$(now_ms)"
COLD_MS=$((T_COLD1 - T_COLD0))

T_WARM0="$(now_ms)"
(cd "$PKG_DIR" && XDG_CACHE_HOME="$BUILD_CACHE_DIR" KOVA_PROVED_CERT="$CERT_PATH" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_WARM")
T_WARM1="$(now_ms)"
WARM_MS=$((T_WARM1 - T_WARM0))

BIN_PATH="${OUT_WARM}/metal_ui_slice"
BIN_BYTES="$(stat -f%z "$BIN_PATH")"
BIN_KIB="$(python3 -c "print(f'{${BIN_BYTES} / 1024.0:.1f}')")"
echo "build_timings: cold=${COLD_MS} ms, warm=${WARM_MS} ms"
echo "binary_size  : ${BIN_BYTES} bytes (${BIN_KIB} KiB)"
echo "linked_frameworks:"
otool -L "$BIN_PATH" | grep -E 'AppKit|Metal|QuartzCore|Foundation' || true

echo ""
echo "=== 4. Headless Metal GPU 120 Hz benchmark (${FRAMES} frames) ==="
"$BIN_PATH" "--frames=${FRAMES}"
