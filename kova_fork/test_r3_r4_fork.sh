#!/usr/bin/env bash
# Regression tests for Round 3 & Round 4 findings in kova_fork/:
#   - R4-025 (P2): build_fork.sh missing-source diagnostic must NOT execute `kova check`
#     via shell command substitution.
#   - R4-026 (P2): build_fork.sh fails fast before touching workspace/patching/building when
#     compiler source metadata/hashes, installed kova version/commit, or adjacent kova-runtime
#     commit do not match pinned 0.3.1 (cf2205dfa6ee); also verifies kova_proved rejects a
#     mismatched kova-runtime commit at runtime.
#   - R3-004 (P0 consumer): kprove-cert-v4 exact membership sealing:
#     * Valid kprove-cert-v4 for 1-file package elides certified function (verified=1).
#     * Adding a second `.kova` file to `src/` WITHOUT regenerating cert rejects the entire
#       cert (0 verified, membership mismatch logged, runtime overflow check kept).
#     * Adding an untracked `c.h` WITHOUT regenerating cert rejects the entire cert.
#     * Missing `@meta dep_count`, mismatched `@meta dep_count`, missing `@meta target`,
#       and legacy `kprove-cert-v3` header are ALL rejected (fail closed, checks kept).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD_FORK="$ROOT/build_fork.sh"
KOVA_PROVED="$ROOT/src_work/kova-out/release/kova_proved"
REAL_KSRC="${KOVA_COMPILER_SRC:-$HOME/.cache/kova/deps/b3-e3a685acdd20098f6b1d9b42b36f01ee5459533d9dd231fbdf458d7fb791edc6-d19c0ec68b3cd2ff}"
REAL_KOVA="$(readlink -f "$(command -v kova)")"
REAL_RUNTIME="$(dirname "$REAL_KOVA")/kova-runtime"

if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved not found at $KOVA_PROVED (run build_fork.sh first)" >&2
  exit 1
fi

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

# ==============================================================================
# R4-025: Missing $KSRC must NOT invoke `kova` via backtick command substitution
# ==============================================================================
echo "=== R4-025: Missing source diagnostic does not execute kova check ==="
MOCK_BIN="$TMPD/r4_025_bin"
CALLER_CWD="$TMPD/r4_025_cwd"
MARKER="$TMPD/r4_025_kova_was_executed"
mkdir -p "$MOCK_BIN" "$CALLER_CWD"

cat > "$MOCK_BIN/kova" <<EOF
#!/usr/bin/env bash
touch "$MARKER"
echo "MOCK_KOVA_EXECUTED \$*" >&2
exit 0
EOF
chmod +x "$MOCK_BIN/kova"

R425_OUT="$TMPD/r4_025.out"
set +e
(
  cd "$CALLER_CWD"
  PATH="$MOCK_BIN:/usr/bin:/bin" \
  KOVA_COMPILER_SRC="$TMPD/does_not_exist_ksrc" \
  KOVA_WORK_DIR="$TMPD/r4_025_work" \
    "$BUILD_FORK" >"$R425_OUT" 2>&1
)
rc_425=$?
set -e

if [[ "$rc_425" -eq 0 ]]; then
  echo "FAIL [R4-025]: expected non-zero exit for missing KOVA_COMPILER_SRC" >&2
  exit 1
fi
if [[ -e "$MARKER" ]]; then
  echo "FAIL [R4-025]: mock kova was unexpectedly executed during missing-source diagnostic!" >&2
  cat "$R425_OUT" >&2
  exit 1
fi
if ! grep -Fq 'Run `kova check` inside' "$R425_OUT"; then
  echo "FAIL [R4-025]: expected literal backtick hint in diagnostic, got:" >&2
  cat "$R425_OUT" >&2
  exit 1
fi
if [[ -e "$TMPD/r4_025_work" ]]; then
  echo "FAIL [R4-025]: workspace directory was created despite missing source" >&2
  exit 1
fi
echo "PASS [R4-025]: missing source exited rc=${rc_425}, printed literal hint, zero command execution"

# ==============================================================================
# R4-026: Bootstrap validates pinned source, compiler version/commit, and runtime
# ==============================================================================
echo "=== R4-026.1: Reject incompatible compiler version/commit before workspace creation ==="
BAD_KOVA_DIR="$TMPD/r4_026_bad_kova"
mkdir -p "$BAD_KOVA_DIR/kova-runtime"
cat > "$BAD_KOVA_DIR/kova" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "--version" ]]; then
  echo "kova 0.3.2 (commit deadbeef0000)"
  exit 0
fi
exit 99
EOF
chmod +x "$BAD_KOVA_DIR/kova"
printf 'cf2205dfa6ee722a60715d16f8f12e27d02f36a3\n' > "$BAD_KOVA_DIR/kova-runtime/commit"
touch "$BAD_KOVA_DIR/kova-runtime/std.inputs"

R426_1_OUT="$TMPD/r4_026_1.out"
set +e
KOVA_BIN="$BAD_KOVA_DIR/kova" \
KOVA_COMPILER_SRC="$REAL_KSRC" \
KOVA_WORK_DIR="$TMPD/r4_026_work1" \
  "$BUILD_FORK" >"$R426_1_OUT" 2>&1
rc_426_1=$?
set -e
if [[ "$rc_426_1" -eq 0 ]]; then
  echo "FAIL [R4-026.1]: expected failure for mismatched kova version" >&2
  exit 1
fi
if ! grep -Fq "installed kova version/commit mismatch" "$R426_1_OUT"; then
  echo "FAIL [R4-026.1]: unexpected diagnostic:" >&2
  cat "$R426_1_OUT" >&2
  exit 1
fi
if [[ -e "$TMPD/r4_026_work1" ]]; then
  echo "FAIL [R4-026.1]: workspace created despite version mismatch" >&2
  exit 1
fi
echo "PASS [R4-026.1]: rejected incompatible kova version (rc=${rc_426_1}) before touching workspace"

echo "=== R4-026.2: Reject mismatched adjacent kova-runtime commit ==="
BAD_RT_DIR="$TMPD/r4_026_bad_rt"
mkdir -p "$BAD_RT_DIR/kova-runtime"
cat > "$BAD_RT_DIR/kova" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "--version" ]]; then
  echo "kova 0.3.1 (commit cf2205dfa6ee)"
  exit 0
fi
exit 99
EOF
chmod +x "$BAD_RT_DIR/kova"
printf '0000000000000000000000000000000000000000\n' > "$BAD_RT_DIR/kova-runtime/commit"
touch "$BAD_RT_DIR/kova-runtime/std.inputs"

R426_2_OUT="$TMPD/r4_026_2.out"
set +e
KOVA_BIN="$BAD_RT_DIR/kova" \
KOVA_COMPILER_SRC="$REAL_KSRC" \
KOVA_WORK_DIR="$TMPD/r4_026_work2" \
  "$BUILD_FORK" >"$R426_2_OUT" 2>&1
rc_426_2=$?
set -e
if [[ "$rc_426_2" -eq 0 ]]; then
  echo "FAIL [R4-026.2]: expected failure for mismatched kova-runtime commit" >&2
  exit 1
fi
if ! grep -Fq "paired kova-runtime commit mismatch" "$R426_2_OUT"; then
  echo "FAIL [R4-026.2]: unexpected diagnostic:" >&2
  cat "$R426_2_OUT" >&2
  exit 1
fi
echo "PASS [R4-026.2]: rejected mismatched kova-runtime commit (rc=${rc_426_2})"

echo "=== R4-026.3: Reject tampered/mismatched pinned compiler source kova.toml ==="
BAD_KSRC="$TMPD/r4_026_bad_ksrc"
mkdir -p "$BAD_KSRC/src"
sed 's/version = "0.3.1"/version = "0.3.9"/' "$REAL_KSRC/kova.toml" > "$BAD_KSRC/kova.toml"
cp "$REAL_KSRC/src/start.kova" "$BAD_KSRC/src/start.kova"
cp "$REAL_KSRC/c.h" "$BAD_KSRC/c.h"

R426_3_OUT="$TMPD/r4_026_3.out"
set +e
KOVA_COMPILER_SRC="$BAD_KSRC" \
KOVA_WORK_DIR="$TMPD/r4_026_work3" \
  "$BUILD_FORK" >"$R426_3_OUT" 2>&1
rc_426_3=$?
set -e
if [[ "$rc_426_3" -eq 0 ]]; then
  echo "FAIL [R4-026.3]: expected failure for mismatched KSRC kova.toml version" >&2
  exit 1
fi
if ! grep -Fq "kova.toml version mismatch" "$R426_3_OUT"; then
  echo "FAIL [R4-026.3]: unexpected diagnostic:" >&2
  cat "$R426_3_OUT" >&2
  exit 1
fi
echo "PASS [R4-026.3]: rejected mismatched KSRC version (rc=${rc_426_3})"

echo "=== R4-026.4: Built kova_proved rejects mismatched kova-runtime commit at runtime ==="
FAKE_INSTALL="$TMPD/r4_026_fake_install"
mkdir -p "$FAKE_INSTALL"
cp "$KOVA_PROVED" "$FAKE_INSTALL/kova_proved"
cp -R "$REAL_RUNTIME" "$FAKE_INSTALL/kova-runtime"
printf '1111111111111111111111111111111111111111\n' > "$FAKE_INSTALL/kova-runtime/commit"
R426_4_OUT="$TMPD/r4_026_4.out"
set +e
"$FAKE_INSTALL/kova_proved" --version >"$R426_4_OUT" 2>&1
rc_426_4=$?
set -e
if [[ "$rc_426_4" -eq 0 ]]; then
  echo "FAIL [R4-026.4]: kova_proved unexpectedly accepted mismatched kova-runtime commit!" >&2
  cat "$R426_4_OUT" >&2
  exit 1
fi
echo "PASS [R4-026.4]: kova_proved rejected mismatched kova-runtime commit at runtime (rc=${rc_426_4})"

# ==============================================================================
# R3-004 (P0 consumer): kprove-cert-v4 exact membership sealing
# ==============================================================================
echo "=== R3-004.1: Valid kprove-cert-v4 elides certified function (verified=1) ==="
PROJ="$TMPD/r3_004_pkg"
mkdir -p "$PROJ/src"

cat > "$PROJ/kova.toml" <<'EOF'
name = "r3_004_pkg"
version = "0.1.0"
EOF

cat > "$PROJ/src/main.kova" <<'EOF'
import std
import std::stdout

fn checked_inc(x: i64) i64 {
    return x + 1
}

fn main(args: []String, io: std::Io) !std::IoError {
    let x: i64
    if args.len() > 1 && args[1] == "overflow" {
        x = i64.MAX
    } else {
        x = 41
    }
    let y: i64 = checked_inc(x)
    try stdout::print("y=${y}\n", io)
}
EOF

MAIN_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$PROJ/src/main.kova")"
TOML_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$PROJ/kova.toml")"
MAIN_SHA="$(shasum -a 256 "$MAIN_REAL" | awk '{print $1}')"
TOML_SHA="$(shasum -a 256 "$TOML_REAL" | awk '{print $1}')"

CERT_V4="$TMPD/valid_v4.kproof"
cat > "$CERT_V4" <<EOF
kprove-cert-v4
@meta	kova_version	0.3.1
@meta	prover_semantics	direct-vir-v10
@meta	target	macos-arm64
@meta	dep_count	2
@dep	${TOML_REAL}	${TOML_SHA}
@dep	${MAIN_REAL}	${MAIN_SHA}
${MAIN_REAL}	checked_inc	${MAIN_SHA}
EOF

LOG_OK="$TMPD/r3_004_ok.log"
OUT_OK="$TMPD/out_ok"
CACHE_OK="$TMPD/cache_ok"
mkdir -p "$CACHE_OK"
(cd "$PROJ" && XDG_CACHE_HOME="$CACHE_OK" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$CERT_V4" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_OK" >/dev/null 2>"$LOG_OK")
VERIFIED_CNT="$(grep -c "kova-proved: verified cert" "$LOG_OK" || true)"
if [[ "$VERIFIED_CNT" -ne 1 ]]; then
  echo "FAIL [R3-004.1]: expected verified=1, got ${VERIFIED_CNT}; log:" >&2
  cat "$LOG_OK" >&2
  exit 1
fi
OK_OVERFLOW_OUT="$("$OUT_OK/r3_004_pkg" overflow)"
echo "PASS [R3-004.1]: valid kprove-cert-v4 verified=1 and elided checked_inc (output: ${OK_OVERFLOW_OUT})"

echo "=== R3-004.2: Adding a second .kova file to src/ WITHOUT regenerating cert REJECTS entire cert ==="
cat > "$PROJ/src/extra_helper.kova" <<'EOF'
pub const EXTRA_MAGIC: u64 = 12345

pub fn extra_caller(v: i64) i64 {
    return checked_inc(v)
}
EOF

LOG_ADDED="$TMPD/r3_004_added.log"
OUT_ADDED="$TMPD/out_added"
CACHE_ADDED="$TMPD/cache_added"
mkdir -p "$CACHE_ADDED"
if ! (cd "$PROJ" && XDG_CACHE_HOME="$CACHE_ADDED" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$CERT_V4" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_ADDED" >/dev/null 2>"$LOG_ADDED"); then
  echo "FAIL [R3-004.2]: build unexpectedly failed:" >&2
  cat "$LOG_ADDED" >&2
  exit 1
fi
VERIFIED_ADDED="$(grep -c "kova-proved: verified cert" "$LOG_ADDED" || true)"
if [[ "$VERIFIED_ADDED" -ne 0 ]]; then
  echo "FAIL [R3-004.2]: expected verified=0 after adding src/extra_helper.kova, got ${VERIFIED_ADDED}; log:" >&2
  cat "$LOG_ADDED" >&2
  exit 1
fi
if ! grep -Fq "MEMBERSHIP MISMATCH" "$LOG_ADDED"; then
  echo "FAIL [R3-004.2]: expected MEMBERSHIP MISMATCH log, got:" >&2
  cat "$LOG_ADDED" >&2
  exit 1
fi
set +e
"$OUT_ADDED/r3_004_pkg" overflow >/dev/null 2>&1
rc_added=$?
set -e
if [[ "$rc_added" -eq 0 ]]; then
  echo "FAIL [R3-004.2]: overflow did not panic — checks were elided despite added untracked .kova file!" >&2
  exit 1
fi
echo "PASS [R3-004.2]: added src/extra_helper.kova rejected cert (verified=0, MEMBERSHIP MISMATCH, overflow trapped rc=${rc_added})"

echo "=== R3-004.3: Adding a const-only second .kova file ALSO rejects entire cert ==="
cat > "$PROJ/src/extra_helper.kova" <<'EOF'
pub const ONLY_A_CONST: u64 = 999
EOF
LOG_CONST="$TMPD/r3_004_const.log"
OUT_CONST="$TMPD/out_const"
CACHE_CONST="$TMPD/cache_const"
mkdir -p "$CACHE_CONST"
if ! (cd "$PROJ" && XDG_CACHE_HOME="$CACHE_CONST" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$CERT_V4" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_CONST" >/dev/null 2>"$LOG_CONST"); then
  echo "FAIL [R3-004.3]: build unexpectedly failed:" >&2
  cat "$LOG_CONST" >&2
  exit 1
fi
if grep -q "kova-proved: verified cert" "$LOG_CONST"; then
  echo "FAIL [R3-004.3]: const-only added .kova file unexpectedly allowed elision:" >&2
  cat "$LOG_CONST" >&2
  exit 1
fi
set +e
"$OUT_CONST/r3_004_pkg" overflow >/dev/null 2>&1
rc_const=$?
set -e
if [[ "$rc_const" -eq 0 ]]; then
  echo "FAIL [R3-004.3]: overflow did not panic with const-only untracked .kova file!" >&2
  exit 1
fi
echo "PASS [R3-004.3]: const-only untracked .kova rejected cert and kept checks (rc=${rc_const})"

rm -f "$PROJ/src/extra_helper.kova"

echo "=== R3-004.4: Adding an untracked c.h WITHOUT regenerating cert REJECTS entire cert ==="
cat > "$PROJ/c.h" <<'EOF'
#define UNTRACKED_HEADER 1
EOF
LOG_CH="$TMPD/r3_004_ch.log"
OUT_CH="$TMPD/out_ch"
CACHE_CH="$TMPD/cache_ch"
mkdir -p "$CACHE_CH"
(cd "$PROJ" && XDG_CACHE_HOME="$CACHE_CH" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$CERT_V4" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_CH" >/dev/null 2>"$LOG_CH")
if grep -q "kova-proved: verified cert" "$LOG_CH"; then
  echo "FAIL [R3-004.4]: untracked c.h unexpectedly allowed elision:" >&2
  cat "$LOG_CH" >&2
  exit 1
fi
set +e
"$OUT_CH/r3_004_pkg" overflow >/dev/null 2>&1
rc_ch=$?
set -e
if [[ "$rc_ch" -eq 0 ]]; then
  echo "FAIL [R3-004.4]: overflow did not panic with untracked c.h!" >&2
  exit 1
fi
echo "PASS [R3-004.4]: untracked c.h rejected cert and kept checks (rc=${rc_ch})"
rm -f "$PROJ/c.h"

echo "=== R3-004.5: Reject kprove-cert-v3, missing dep_count, wrong dep_count, and missing target ==="
CERT_V3="$TMPD/bad_v3.kproof"
sed '1s/kprove-cert-v4/kprove-cert-v3/' "$CERT_V4" > "$CERT_V3"

CERT_NO_DC="$TMPD/bad_no_dep_count.kproof"
grep -v '^@meta	dep_count' "$CERT_V4" > "$CERT_NO_DC"

CERT_WRONG_DC="$TMPD/bad_wrong_dep_count.kproof"
sed 's/@meta	dep_count	2/@meta	dep_count	3/' "$CERT_V4" > "$CERT_WRONG_DC"

CERT_NO_TARGET="$TMPD/bad_no_target.kproof"
grep -v '^@meta	target' "$CERT_V4" > "$CERT_NO_TARGET"

for pair in \
  "v3:$CERT_V3" \
  "no_dep_count:$CERT_NO_DC" \
  "wrong_dep_count:$CERT_WRONG_DC" \
  "no_target:$CERT_NO_TARGET"; do
  label="${pair%%:*}"
  cfile="${pair#*:}"
  lg="$TMPD/r3_004_${label}.log"
  od="$TMPD/out_${label}"
  cd_cache="$TMPD/cache_${label}"
  mkdir -p "$cd_cache"
  (cd "$PROJ" && XDG_CACHE_HOME="$cd_cache" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$cfile" \
    "$KOVA_PROVED" build --release --out-dir="$od" >/dev/null 2>"$lg")
  if grep -q "kova-proved: verified cert" "$lg"; then
    echo "FAIL [R3-004.5-${label}]: malformed/stale cert was unexpectedly verified:" >&2
    cat "$lg" >&2
    exit 1
  fi
  set +e
  "$od/r3_004_pkg" overflow >/dev/null 2>&1
  rc_bad=$?
  set -e
  if [[ "$rc_bad" -eq 0 ]]; then
    echo "FAIL [R3-004.5-${label}]: overflow did not panic — checks elided on invalid cert!" >&2
    exit 1
  fi
  echo "PASS [R3-004.5-${label}]: rejected cert and kept runtime overflow checks (rc=${rc_bad})"
done

echo "=== ALL R4-025, R4-026 & R3-004 FORK REGRESSION TESTS PASSED ==="
