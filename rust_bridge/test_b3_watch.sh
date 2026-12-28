#!/usr/bin/env bash
# Regression test for B3 (P1), F2 (minimum target guard), and R3-015 (P1 PATH compiler watch):
#   - Runs inside an isolated temporary copy of rust_bridge + aq_pilot/core (never mutates repo).
#   - Verifies Cargo reruns build.rs when a brand-new .kova file is added to src/ (and when removed),
#     without touching any existing file.
#   - Verifies cargo:rerun-if-env-changed=PATH and cargo:rerun-if-changed are emitted on directories
#     and resolved compiler binaries.
#   - Verifies switching PATH between two controlled kova wrapper binaries triggers a Cargo build.rs
#     rebuild, updates OUT_DIR/toolchain.stamp, and produces identical clean outputs (R3-015).
#   - Verifies unsupported / cross-target TARGET != aarch64-apple-darwin or HOST != TARGET is rejected.
set -euo pipefail

BRIDGE_ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$BRIDGE_ROOT/.." && pwd)"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

mkdir -p "$TMPD/rust_bridge" "$TMPD/aq_pilot" "$TMPD/libs"
cp -R "$BRIDGE_ROOT/kova_ffi" "$TMPD/rust_bridge/kova_ffi"
cp -R "$LANG_ROOT/aq_pilot/core" "$TMPD/aq_pilot/core"
for lib in civil_time dag_guard http_wire json_guard path_guard text_scan; do
  cp -R "$LANG_ROOT/libs/$lib" "$TMPD/libs/$lib"
done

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
  "cargo:rerun-if-env-changed=PATH" \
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

echo "=== 5. Verifying R3-015: switching PATH between two compiler identities triggers Cargo rebuild ==="
WRAP_A="$TMPD/r3_015_path_a"
WRAP_B="$TMPD/r3_015_path_b"
CALLS_A="$TMPD/r3_015_calls_a.log"
CALLS_B="$TMPD/r3_015_calls_b.log"
mkdir -p "$WRAP_A" "$WRAP_B"
: > "$CALLS_A"
: > "$CALLS_B"

make_kova_wrapper() {
  local dir="$1"
  local tag="$2"
  local calls_log="$3"
  cat > "$dir/kova" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$calls_log"
if [[ "\${1:-}" == "--version" ]]; then
  real_ver="\$("$KOVA_REAL" --version | head -n 1 | tr -d '\r')"
  printf '%s [%s]\n' "\$real_ver" "$tag"
  exit 0
fi
exec "$KOVA_REAL" "\$@"
EOF
  chmod +x "$dir/kova"
}

make_kova_wrapper "$WRAP_A" "wrapper-a" "$CALLS_A"
make_kova_wrapper "$WRAP_B" "wrapper-b" "$CALLS_B"

WRAP_A_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$WRAP_A/kova")"
WRAP_B_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$WRAP_B/kova")"

find_stamp() {
  local found
  found="$(find "$CRATE_DIR/target/debug/build" -name "toolchain.stamp" -path "*/aq_kova_bridge-*/out/toolchain.stamp" | head -n 1)"
  if [[ -z "$found" || ! -f "$found" ]]; then
    echo "FAIL [R3-015]: could not locate OUT_DIR/toolchain.stamp" >&2
    exit 1
  fi
  printf '%s\n' "$found"
}

# 5a. Build with PATH preferring wrapper-a
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$WRAP_A:$PATH" cargo test --no-run)
STAMP_PATH="$(find_stamp)"
if ! grep -Fq "kova_canonical=${WRAP_A_REAL}" "$STAMP_PATH" || ! grep -Fq "[wrapper-a]" "$STAMP_PATH"; then
  echo "FAIL [R3-015]: expected toolchain.stamp to record wrapper-a, got:" >&2
  cat "$STAMP_PATH" >&2
  exit 1
fi
A_COUNT_1="$(wc -l < "$CALLS_A" | tr -d ' ')"
if (( A_COUNT_1 < 2 )); then
  echo "FAIL [R3-015]: expected wrapper-a to be called (--version + build), got ${A_COUNT_1} calls" >&2
  exit 1
fi
HEADER_A="$TMPD/header_a.h"
cp "$(find_header)" "$HEADER_A"

# 5b. Repeat with identical PATH -> Cargo stays cached (no unnecessary wrapper-a re-invocation)
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$WRAP_A:$PATH" cargo test --no-run)
A_COUNT_2="$(wc -l < "$CALLS_A" | tr -d ' ')"
if [[ "$A_COUNT_2" != "$A_COUNT_1" ]]; then
  echo "FAIL [R3-015]: unchanged PATH unexpectedly re-invoked wrapper-a (${A_COUNT_1} -> ${A_COUNT_2})" >&2
  exit 1
fi

# 5c. Switch PATH to wrapper-b WITHOUT touching any source file -> MUST trigger build.rs rebuild!
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$WRAP_B:$PATH" cargo test --no-run)
B_COUNT_1="$(wc -l < "$CALLS_B" | tr -d ' ')"
if (( B_COUNT_1 < 2 )); then
  echo "FAIL [R3-015]: switching PATH to wrapper-b did NOT trigger build.rs rebuild (calls=${B_COUNT_1})!" >&2
  exit 1
fi
if ! grep -Fq "kova_canonical=${WRAP_B_REAL}" "$STAMP_PATH" || ! grep -Fq "[wrapper-b]" "$STAMP_PATH"; then
  echo "FAIL [R3-015]: toolchain.stamp did not update to wrapper-b after PATH switch:" >&2
  cat "$STAMP_PATH" >&2
  exit 1
fi
HEADER_B="$TMPD/header_b.h"
cp "$(find_header)" "$HEADER_B"
if ! cmp -s "$HEADER_A" "$HEADER_B"; then
  echo "FAIL [R3-015]: clean generated headers differed between wrapper-a and wrapper-b" >&2
  diff -u "$HEADER_A" "$HEADER_B" >&2 || true
  exit 1
fi

# 5d. Switch PATH back to wrapper-a -> MUST rebuild again and restore wrapper-a identity!
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$WRAP_A:$PATH" cargo test --no-run)
A_COUNT_3="$(wc -l < "$CALLS_A" | tr -d ' ')"
if (( A_COUNT_3 <= A_COUNT_2 )); then
  echo "FAIL [R3-015]: switching PATH back to wrapper-a did NOT trigger build.rs rebuild!" >&2
  exit 1
fi
if ! grep -Fq "kova_canonical=${WRAP_A_REAL}" "$STAMP_PATH" || ! grep -Fq "[wrapper-a]" "$STAMP_PATH"; then
  echo "FAIL [R3-015]: toolchain.stamp did not revert to wrapper-a:" >&2
  cat "$STAMP_PATH" >&2
  exit 1
fi
echo "PASS [R3-015]: PATH compiler switches (wrapper-a -> cached -> wrapper-b -> wrapper-a) triggered exact rebuilds, updated toolchain.stamp, and produced identical headers"

echo "=== 6. Verifying R3-015 residual: new higher-priority shadowing wrapper dropped into existing earlier PATH dir (same PATH string!) ==="
DIR_HI="$TMPD/r3_015_dir_hi"
DIR_LO="$TMPD/r3_015_dir_lo"
SHADOW_CALLS_HI="$TMPD/r3_015_shadow_hi.log"
SHADOW_CALLS_LO="$TMPD/r3_015_shadow_lo.log"
mkdir -p "$DIR_HI" "$DIR_LO"
: > "$SHADOW_CALLS_HI"
: > "$SHADOW_CALLS_LO"

make_transparent_wrapper() {
  local dir="$1"
  local calls_log="$2"
  cat > "$dir/kova" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$calls_log"
exec "$KOVA_REAL" "\$@"
EOF
  chmod +x "$dir/kova"
}

# Initially ONLY dir_lo/kova exists; dir_hi is an existing empty directory earlier in PATH.
make_transparent_wrapper "$DIR_LO" "$SHADOW_CALLS_LO"
FIXED_PATH="${DIR_HI}:${DIR_LO}:${PATH}"
DIR_HI_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$DIR_HI")"
DIR_LO_KOVA_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$DIR_LO/kova")"

# 6a. Build once with PATH=dir_hi:dir_lo:... -> resolves to dir_lo/kova and watches dir_hi.
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$FIXED_PATH" cargo test --offline --no-run)
LO_COUNT_1="$(wc -l < "$SHADOW_CALLS_LO" | tr -d ' ')"
if (( LO_COUNT_1 < 2 )); then
  echo "FAIL [R3-015-shadow]: expected dir_lo/kova to be invoked, got ${LO_COUNT_1} calls" >&2
  exit 1
fi
STAMP_PATH="$(find_stamp)"
if ! grep -Fq "kova_canonical=${DIR_LO_KOVA_REAL}" "$STAMP_PATH"; then
  echo "FAIL [R3-015-shadow]: toolchain.stamp did not record dir_lo/kova:" >&2
  cat "$STAMP_PATH" >&2
  exit 1
fi
if ! grep -Fq "kova_symlink_target=" "$STAMP_PATH" || ! grep -Fq "kova_raw_sha256=" "$STAMP_PATH"; then
  echo "FAIL [R3-015-shadow]: toolchain.stamp missing symlink_target or sha256 fields:" >&2
  cat "$STAMP_PATH" >&2
  exit 1
fi
BUILD_OUT_LOG="$(find "$CRATE_DIR/target/debug/build" -name "output" -path "*/aq_kova_bridge-*/output" | head -n 1)"
if ! grep -Fqx "cargo:rerun-if-changed=${DIR_HI_REAL}" "$BUILD_OUT_LOG"; then
  echo "FAIL [R3-015-shadow]: build.rs did not emit rerun-if-changed for earlier PATH dir ${DIR_HI_REAL}" >&2
  cat "$BUILD_OUT_LOG" >&2
  exit 1
fi

# 6b. Repeat with identical PATH and unchanged dirs -> MUST stay Fresh!
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$FIXED_PATH" cargo test --offline --no-run)
LO_COUNT_2="$(wc -l < "$SHADOW_CALLS_LO" | tr -d ' ')"
if [[ "$LO_COUNT_2" != "$LO_COUNT_1" ]]; then
  echo "FAIL [R3-015-shadow]: no-op rerun unexpectedly re-invoked dir_lo/kova (${LO_COUNT_1} -> ${LO_COUNT_2})" >&2
  exit 1
fi

# 6c. Drop a new transparent delegating wrapper into dir_hi/kova WITHOUT changing PATH string!
sleep 1
make_transparent_wrapper "$DIR_HI" "$SHADOW_CALLS_HI"
DIR_HI_KOVA_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$DIR_HI/kova")"

(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$FIXED_PATH" cargo test --offline --no-run)
HI_COUNT_1="$(wc -l < "$SHADOW_CALLS_HI" | tr -d ' ')"
if (( HI_COUNT_1 < 2 )); then
  echo "FAIL [R3-015-shadow]: dropping shadowing wrapper in dir_hi/kova (same PATH!) did NOT trigger build.rs rebuild (hi_calls=${HI_COUNT_1})!" >&2
  exit 1
fi
if ! grep -Fq "kova_canonical=${DIR_HI_KOVA_REAL}" "$STAMP_PATH"; then
  echo "FAIL [R3-015-shadow]: toolchain.stamp did not update to dir_hi/kova after shadowing wrapper appeared:" >&2
  cat "$STAMP_PATH" >&2
  exit 1
fi

# 6d. Subsequent no-op rerun with same PATH -> MUST stay Fresh!
(cd "$CRATE_DIR" && env -u KOVA_BIN PATH="$FIXED_PATH" cargo test --offline --no-run)
HI_COUNT_2="$(wc -l < "$SHADOW_CALLS_HI" | tr -d ' ')"
if [[ "$HI_COUNT_2" != "$HI_COUNT_1" ]]; then
  echo "FAIL [R3-015-shadow]: post-shadow no-op rerun unexpectedly re-invoked dir_hi/kova (${HI_COUNT_1} -> ${HI_COUNT_2})" >&2
  exit 1
fi
echo "PASS [R3-015-shadow]: dropping higher-priority wrapper into earlier PATH dir (unchanged PATH string) re-ran build.rs, updated toolchain.stamp, and subsequent no-op stayed Fresh"

echo "=== 7. Verifying R5-004: transitive Kova path dependencies (kova_ffi -> aq_core -> extra_dep) ==="
R5_ROOT="$TMPD/r5_004"
mkdir -p "$R5_ROOT/rust_bridge" "$R5_ROOT/aq_pilot" "$R5_ROOT/libs" "$R5_ROOT/extra_dep/src"
cp -R "$BRIDGE_ROOT/kova_ffi" "$R5_ROOT/rust_bridge/kova_ffi"
cp -R "$LANG_ROOT/aq_pilot/core" "$R5_ROOT/aq_pilot/core"
for lib in civil_time dag_guard http_wire json_guard path_guard text_scan; do
  cp -R "$LANG_ROOT/libs/$lib" "$R5_ROOT/libs/$lib"
done
mkdir -p "$R5_ROOT/rust_bridge/rust_crate"
cp "$BRIDGE_ROOT/rust_crate/Cargo.toml" "$R5_ROOT/rust_bridge/rust_crate/"
cp "$BRIDGE_ROOT/rust_crate/build.rs" "$R5_ROOT/rust_bridge/rust_crate/"
if [[ -f "$BRIDGE_ROOT/rust_crate/Cargo.lock" ]]; then
  cp "$BRIDGE_ROOT/rust_crate/Cargo.lock" "$R5_ROOT/rust_bridge/rust_crate/"
fi
cp -R "$BRIDGE_ROOT/rust_crate/src" "$R5_ROOT/rust_bridge/rust_crate/src"
cp -R "$BRIDGE_ROOT/rust_crate/tests" "$R5_ROOT/rust_bridge/rust_crate/tests"

# Create 3rd local Kova package (extra_dep) as a transitive dependency of aq_pilot/core.
cat > "$R5_ROOT/extra_dep/kova.toml" <<'EOF'
name = "extra_dep"
version = "0.1.0"
EOF
cat > "$R5_ROOT/extra_dep/src/val.kova" <<'EOF'
pub fn magic_value() u32 {
    return 9
}
EOF

# Wire aq_pilot/core -> extra_dep -> kova_ffi -> Rust test probe.
if ! grep -q '^\[deps\]' "$R5_ROOT/aq_pilot/core/kova.toml"; then
  printf '\n[deps]\n' >> "$R5_ROOT/aq_pilot/core/kova.toml"
fi
cat >> "$R5_ROOT/aq_pilot/core/kova.toml" <<'EOF'
extra_dep = { path = "../../extra_dep" }
EOF
cat > "$R5_ROOT/aq_pilot/core/src/extra_hook.kova" <<'EOF'
import extra_dep

pub fn transitive_extra_value() u32 {
    return extra_dep::magic_value()
}
EOF
cat > "$R5_ROOT/rust_bridge/kova_ffi/src/extra_export.kova" <<'EOF'
import aq_core

export c fn aq_bridge_extra_value() u32 {
    return aq_core::transitive_extra_value()
}
EOF
cat > "$R5_ROOT/rust_bridge/rust_crate/tests/extra_dep_probe.rs" <<'EOF'
extern crate aq_kova_bridge;

extern "C" {
    fn aq_bridge_extra_value() -> u32;
}

#[test]
fn reads_expected_transitive_value() {
    assert_eq!(
        aq_kova_bridge::abi_version(),
        aq_kova_bridge::EXPECTED_ABI_VERSION
    );
    let expected: u32 = std::env::var("EXPECTED_EXTRA_VAL")
        .expect("EXPECTED_EXTRA_VAL")
        .parse()
        .expect("parse u32");
    let got = unsafe { aq_bridge_extra_value() };
    assert_eq!(got, expected, "transitive extra_dep value mismatch");
}
EOF

R5_CRATE="$R5_ROOT/rust_bridge/rust_crate"
R5_WRAP_DIR="$TMPD/r5_004_wrap"
R5_CALLS="$TMPD/r5_004_kova_calls.log"
mkdir -p "$R5_WRAP_DIR"
: > "$R5_CALLS"
make_transparent_wrapper "$R5_WRAP_DIR" "$R5_CALLS"
R5_PATH="${R5_WRAP_DIR}:${PATH}"

# 7a. Initial build & test reading value 9 from transitive extra_dep.
(cd "$R5_CRATE" && env -u KOVA_BIN PATH="$R5_PATH" EXPECTED_EXTRA_VAL=9 cargo test --offline --test extra_dep_probe)
R5_CALLS_1="$(wc -l < "$R5_CALLS" | tr -d ' ')"
if (( R5_CALLS_1 < 2 )); then
  echo "FAIL [R5-004]: expected initial kova invocation, got ${R5_CALLS_1}" >&2
  exit 1
fi
EXTRA_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$R5_ROOT/extra_dep")"
R5_OUT_LOG="$(find "$R5_CRATE/target/debug/build" -name "output" -path "*/aq_kova_bridge-*/output" | head -n 1)"
for expected_watch in \
  "cargo:rerun-if-changed=${EXTRA_REAL}" \
  "cargo:rerun-if-changed=${EXTRA_REAL}/kova.toml" \
  "cargo:rerun-if-changed=${EXTRA_REAL}/src" \
  "cargo:rerun-if-changed=${EXTRA_REAL}/src/val.kova"; do
  if ! grep -Fqx "$expected_watch" "$R5_OUT_LOG"; then
    echo "FAIL [R5-004]: missing transitive watch directive: $expected_watch" >&2
    cat "$R5_OUT_LOG" >&2
    exit 1
  fi
done

# 7b. Mutate ONLY extra_dep/src/val.kova from 9 -> 11; incremental Cargo test MUST rebuild & return 11!
sleep 1
cat > "$R5_ROOT/extra_dep/src/val.kova" <<'EOF'
pub fn magic_value() u32 {
    return 11
}
EOF
(cd "$R5_CRATE" && env -u KOVA_BIN PATH="$R5_PATH" EXPECTED_EXTRA_VAL=11 cargo test --offline --test extra_dep_probe)
R5_CALLS_2="$(wc -l < "$R5_CALLS" | tr -d ' ')"
if (( R5_CALLS_2 <= R5_CALLS_1 )); then
  echo "FAIL [R5-004]: mutating transitive extra_dep did NOT trigger build.rs rebuild (${R5_CALLS_1} -> ${R5_CALLS_2})!" >&2
  exit 1
fi

# 7c. Verify incremental result matches a fresh clean build.
(cd "$R5_CRATE" && env -u KOVA_BIN PATH="$R5_PATH" CARGO_TARGET_DIR="$TMPD/r5_004_clean_target" EXPECTED_EXTRA_VAL=11 cargo test --offline --test extra_dep_probe)
R5_CALLS_3="$(wc -l < "$R5_CALLS" | tr -d ' ')"

# 7d. Subsequent no-op incremental run MUST stay Fresh (0 additional kova calls)!
(cd "$R5_CRATE" && env -u KOVA_BIN PATH="$R5_PATH" EXPECTED_EXTRA_VAL=11 cargo test --offline --test extra_dep_probe)
R5_CALLS_4="$(wc -l < "$R5_CALLS" | tr -d ' ')"
if [[ "$R5_CALLS_4" != "$R5_CALLS_3" ]]; then
  echo "FAIL [R5-004]: subsequent no-op incremental run did NOT stay Fresh (${R5_CALLS_3} -> ${R5_CALLS_4})!" >&2
  exit 1
fi
echo "PASS [R5-004]: transitive Kova path dependency (extra_dep: 9 -> 11) triggered exact incremental rebuild matching clean build, and subsequent no-op stayed Fresh"

echo "=== ALL B3, F2, R3-015 & R5-004 REGRESSION TESTS PASSED ==="
