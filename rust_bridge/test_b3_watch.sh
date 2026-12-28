#!/usr/bin/env bash
# Regression test for B3 (P1) and F2 (minimum target guard):
#   - Runs inside an isolated temporary copy of rust_bridge + aq_pilot/core (never mutates repo).
#   - Verifies Cargo reruns build.rs when a brand-new .kova file is added to src/ (and when removed),
#     without touching any existing file.
#   - Verifies cargo:rerun-if-changed is emitted on directories and resolved compiler binaries.
#   - Verifies unsupported / cross-target TARGET != aarch64-apple-darwin or HOST != TARGET is rejected.
set -euo pipefail

BRIDGE_ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$BRIDGE_ROOT/.." && pwd)"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

mkdir -p "$TMPD/rust_bridge" "$TMPD/aq_pilot"
cp -R "$BRIDGE_ROOT/kova_ffi" "$TMPD/rust_bridge/kova_ffi"
cp -R "$LANG_ROOT/aq_pilot/core" "$TMPD/aq_pilot/core"

mkdir -p "$TMPD/rust_bridge/rust_crate"
cp "$BRIDGE_ROOT/rust_crate/Cargo.toml" "$TMPD/rust_bridge/rust_crate/"
cp "$BRIDGE_ROOT/rust_crate/build.rs" "$TMPD/rust_bridge/rust_crate/"
if [[ -f "$BRIDGE_ROOT/rust_crate/Cargo.lock" ]]; then
  cp "$BRIDGE_ROOT/rust_crate/Cargo.lock" "$TMPD/rust_bridge/rust_crate/"
fi
cp -R "$BRIDGE_ROOT/rust_crate/src" "$TMPD/rust_bridge/rust_crate/src"
cp -R "$BRIDGE_ROOT/rust_crate/tests" "$TMPD/rust_bridge/rust_crate/tests"

CRATE_DIR="$TMPD/rust_bridge/rust_crate"
FFI_DIR="$TMPD/rust_bridge/kova_ffi"

find_header() {
  local found
  found="$(find "$CRATE_DIR/target/debug/build" -name "aq_bridge.h" -path "*/kova_lib/aq_bridge.h" | head -n 1)"
  if [[ -z "$found" || ! -f "$found" ]]; then
    echo "ERROR: could not locate generated aq_bridge.h under $CRATE_DIR/target/debug/build" >&2
    exit 1
  fi
  printf '%s\n' "$found"
}

echo "=== 1. Initial cargo test --no-run in isolated temp copy ==="
(cd "$CRATE_DIR" && cargo test --no-run)

HEADER="$(find_header)"
if grep -q "aq_bridge_added_probe" "$HEADER"; then
  echo "FAIL [B3]: aq_bridge_added_probe unexpectedly present before adding file" >&2
  exit 1
fi

BUILD_OUT_LOG="$(find "$CRATE_DIR/target/debug/build" -name "output" -path "*/aq_kova_bridge-*/output" | head -n 1)"
if [[ -z "$BUILD_OUT_LOG" || ! -f "$BUILD_OUT_LOG" ]]; then
  echo "FAIL [B3]: missing build script output log" >&2
  exit 1
fi

FFI_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$FFI_DIR")"
CORE_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$TMPD/aq_pilot/core")"
KOVA_REAL="$(python3 -c 'import os,shutil; p=shutil.which("kova"); print(os.path.realpath(p))')"

for expected_watch in \
  "cargo:rerun-if-changed=${FFI_REAL}" \
  "cargo:rerun-if-changed=${FFI_REAL}/src" \
  "cargo:rerun-if-changed=${CORE_REAL}" \
  "cargo:rerun-if-changed=${CORE_REAL}/src" \
  "cargo:rerun-if-changed=${KOVA_REAL}"; do
  if ! grep -Fqx "$expected_watch" "$BUILD_OUT_LOG"; then
    echo "FAIL [B3]: missing expected build.rs watch directive: $expected_watch" >&2
    cat "$BUILD_OUT_LOG" >&2
    exit 1
  fi
done
echo "PASS [B3-directives]: directory and resolved binary watches emitted"

echo "=== 2. Adding brand-new src/added_export.kova without touching any existing file ==="
# Brief pause ensures distinct directory mtime even on filesystems with coarse timestamps.
sleep 1
cat > "$FFI_DIR/src/added_export.kova" <<'EOF'
export c fn aq_bridge_added_probe() u32 {
    return 77
}
EOF

(cd "$CRATE_DIR" && cargo test --no-run)

HEADER="$(find_header)"
if ! grep -q "aq_bridge_added_probe" "$HEADER"; then
  echo "FAIL [B3]: Cargo did not rebuild aq_bridge.h after adding src/added_export.kova!" >&2
  cat "$HEADER" >&2
  exit 1
fi
echo "PASS [B3-add]: newly added .kova file triggered Cargo rebuild and appeared in aq_bridge.h"

echo "=== 3. Removing src/added_export.kova without touching any existing file ==="
sleep 1
rm -f "$FFI_DIR/src/added_export.kova"

(cd "$CRATE_DIR" && cargo test --no-run)

HEADER="$(find_header)"
if grep -q "aq_bridge_added_probe" "$HEADER"; then
  echo "FAIL [B3]: Cargo did not rebuild aq_bridge.h after removing src/added_export.kova!" >&2
  cat "$HEADER" >&2
  exit 1
fi
echo "PASS [B3-remove]: removed .kova file triggered Cargo rebuild and disappeared from aq_bridge.h"

echo "=== 4. Verifying F2 target validation rejects unsupported / cross-target builds ==="
BUILD_SCRIPT_BIN="$(find "$CRATE_DIR/target/debug/build" -maxdepth 2 -name "build-script-build" -perm -111 | head -n 1)"
if [[ -z "$BUILD_SCRIPT_BIN" || ! -x "$BUILD_SCRIPT_BIN" ]]; then
  echo "FAIL [F2]: could not locate compiled build-script-build binary" >&2
  exit 1
fi

F2_OUT="$TMPD/f2_linux.err"
set +e
TARGET="x86_64-unknown-linux-gnu" \
HOST="aarch64-apple-darwin" \
CARGO_MANIFEST_DIR="$CRATE_DIR" \
OUT_DIR="$TMPD/f2_out" \
PROFILE="debug" \
  "$BUILD_SCRIPT_BIN" >/dev/null 2>"$F2_OUT"
rc_linux=$?
set -e
if [[ "$rc_linux" -eq 0 ]]; then
  echo "FAIL [F2]: expected build.rs to reject TARGET=x86_64-unknown-linux-gnu" >&2
  exit 1
fi
if ! grep -Fq "aq_kova_bridge currently supports native aarch64-apple-darwin host==target builds; got target=x86_64-unknown-linux-gnu, host=aarch64-apple-darwin" "$F2_OUT"; then
  echo "FAIL [F2]: unexpected error message for unsupported target:" >&2
  cat "$F2_OUT" >&2
  exit 1
fi

F2_CROSS_OUT="$TMPD/f2_cross.err"
set +e
TARGET="aarch64-apple-darwin" \
HOST="x86_64-apple-darwin" \
CARGO_MANIFEST_DIR="$CRATE_DIR" \
OUT_DIR="$TMPD/f2_out" \
PROFILE="debug" \
  "$BUILD_SCRIPT_BIN" >/dev/null 2>"$F2_CROSS_OUT"
rc_cross=$?
set -e
if [[ "$rc_cross" -eq 0 ]]; then
  echo "FAIL [F2]: expected build.rs to reject HOST != TARGET" >&2
  exit 1
fi
if ! grep -Fq "got target=aarch64-apple-darwin, host=x86_64-apple-darwin" "$F2_CROSS_OUT"; then
  echo "FAIL [F2]: unexpected error message for cross host:" >&2
  cat "$F2_CROSS_OUT" >&2
  exit 1
fi
echo "PASS [F2]: rejected TARGET=x86_64-unknown-linux-gnu (rc=$rc_linux) and HOST!=TARGET (rc=$rc_cross)"

echo "=== ALL B3 & F2 REGRESSION TESTS PASSED ==="
