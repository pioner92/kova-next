#!/usr/bin/env bash
# Adversarial regression suite for the fail-closed, content-addressed no-op
# release build fast-path in kova_proved:
#   1. Cold build -> warm no-op hit (identical stdout, byte-identical binary,
#      preserved inode, low RSS, low wall time, stamp written in XDG_CACHE_HOME).
#   2. Single-byte edit (even preserving size & mtime) in root or submodule
#      .kova source invalidates fast-path and produces updated output.
#   3. Adding or deleting a .kova file in src/ (and focused cmd/<target>/)
#      invalidates fast-path.
#   4. Editing kova.toml (toggling [release] checks) invalidates fast-path.
#   5. Editing or adding a file in a transitive [deps] local path package
#      invalidates fast-path.
#   6. Deleting, 1-byte tampering (preserving size & mtime), chmod -x on output
#      binary, or corrupting the stamp file invalidates fast-path and restores
#      the exact valid binary.
#   7. Switching KOVA_PROVED_CERT (unset -> valid -> warm hit -> KOVA_PROVED_LOG=1
#      bypass -> modified cert -> unset) ALWAYS invalidates fast-path.
#   8. --no-cache ALWAYS bypasses fast-path (never reads or writes stamp).
#   9. C package (c.h + .c + transitive nested .h): warm no-op hit (inode + low RSS),
#      invalidation on .c edit, transitive .h edit, CPATH/LIBRARY_PATH change,
#      output tamper/delete, and KOVA_PROVED_CERT switch.
#  10. Objective-C + Apple framework package (.m + frameworks + .h): warm no-op hit,
#      invalidation on .m edit, .h edit, and [c] frameworks change.
#  11. Transitive [deps] C package: warm hit + invalidation on dep .h edit.
#  12. Fail-closed computed `#include MACRO`: writes 0 stamps and never serves stale.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KOVA_PROVED="${KOVA_PROVED_BIN:-${ROOT}/src_work/kova-out/release/kova_proved}"

if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved not found at $KOVA_PROVED (run build_fork.sh first)" >&2
  exit 1
fi

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

sha256_file() {
  shasum -a 256 "$1" | awk '{print $1}'
}

file_inode() {
  stat -f '%i' "$1"
}

# Measure wall_ms and peak_rss_bytes for a command via /usr/bin/time -l
# without including Python startup overhead inside the measured interval.
# Sets global variables LAST_WALL_MS, LAST_RSS_BYTES, LAST_STDOUT, LAST_STDERR.
measure_cmd() {
  local workdir="$1"
  shift
  local out_file="${TMPD}/cmd.stdout"
  local time_file="${TMPD}/cmd.time"
  local stats_file="${TMPD}/cmd.stats"
  python3 - "$workdir" "$out_file" "$time_file" "$stats_file" "$@" <<'PY'
import os, subprocess, sys, time
workdir, out_file, time_file, stats_file = sys.argv[1:5]
cmd = sys.argv[5:]
t0 = time.perf_counter()
with open(out_file, "wb") as fout, open(time_file, "wb") as ferr:
    p = subprocess.run(["/usr/bin/time", "-l", *cmd], cwd=workdir, stdout=fout, stderr=ferr)
dt_ms = (time.perf_counter() - t0) * 1000.0
open(stats_file, "w").write(f"{dt_ms:.2f}\n")
sys.exit(p.returncode)
PY
  LAST_WALL_MS="$(cat "$stats_file")"
  LAST_RSS_BYTES="$(awk '/maximum resident set size/{print $1; exit}' "$time_file")"
  LAST_STDOUT="$(cat "$out_file")"
  LAST_STDERR="$(awk '/^[[:space:]]*[0-9]+\.[0-9]+ real/{exit} {print}' "$time_file")"
}

# ==============================================================================
# 1. Cold build -> warm no-op fast-path hit (stdout, binary, RSS, latency)
# ==============================================================================
echo "=== 1. Cold build -> warm no-op fast-path hit ==="
APP1="${TMPD}/app1"
CACHE1="${TMPD}/cache1"
mkdir -p "${APP1}/src/helper" "${CACHE1}"

cat > "${APP1}/kova.toml" <<'EOF'
name = "app1"
version = "0.1.0"
EOF

cat > "${APP1}/src/helper/helper.kova" <<'EOF'
pub fn magic_value() i64 {
    return 1001
}
EOF

cat > "${APP1}/src/main.kova" <<'EOF'
import std
import std::stdout
import app1::helper

fn checked_inc(x: i64) i64 {
    return x + 1
}

fn main(args: []String, io: std::Io) !std::IoError {
    if args.len() > 1 && args[1] == "overflow" {
        let y: i64 = checked_inc(i64.MAX)
        try stdout::print("overflow=${y}\n", io)
        return
    }
    let v: i64 = helper::magic_value()
    try stdout::print("val=${v}\n", io)
}
EOF

XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
COLD_OUT="$LAST_STDOUT"
COLD_RSS="$LAST_RSS_BYTES"
COLD_MS="$LAST_WALL_MS"
BIN1="${APP1}/kova-out/release/app1"
SHA_COLD="$(sha256_file "$BIN1")"
INO_COLD="$(file_inode "$BIN1")"

STAMP_COUNT="$(find "${CACHE1}/kova/noop-rel-v3" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$STAMP_COUNT" -ne 1 ]]; then
  echo "FAIL [1]: expected 1 stamp in ${CACHE1}/kova/noop-rel-v3, found ${STAMP_COUNT}" >&2
  exit 1
fi
if [[ "$COLD_OUT" != "kova-out/release/app1" ]]; then
  echo "FAIL [1]: unexpected cold stdout: '${COLD_OUT}'" >&2
  exit 1
fi
if [[ "$("$BIN1")" != "val=1001" ]]; then
  echo "FAIL [1]: unexpected cold program output: '$("$BIN1")'" >&2
  exit 1
fi

XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
WARM_OUT="$LAST_STDOUT"
WARM_RSS="$LAST_RSS_BYTES"
WARM_MS="$LAST_WALL_MS"
SHA_WARM="$(sha256_file "$BIN1")"
INO_WARM="$(file_inode "$BIN1")"

if [[ "$WARM_OUT" != "$COLD_OUT" ]]; then
  echo "FAIL [1]: warm stdout '${WARM_OUT}' != cold stdout '${COLD_OUT}'" >&2
  exit 1
fi
if [[ "$SHA_WARM" != "$SHA_COLD" ]]; then
  echo "FAIL [1]: warm binary SHA mismatch" >&2
  exit 1
fi
if [[ "$INO_WARM" != "$INO_COLD" ]]; then
  echo "FAIL [1]: expected fast-path hit to keep existing binary inode (${INO_COLD} -> ${INO_WARM})" >&2
  exit 1
fi
if (( WARM_RSS >= COLD_RSS / 2 )); then
  echo "FAIL [1]: expected warm no-op RSS (${WARM_RSS} B) < half of cold RSS (${COLD_RSS} B)" >&2
  exit 1
fi
if (( WARM_RSS > 14 * 1024 * 1024 )); then
  echo "FAIL [1]: warm no-op RSS unexpectedly high: ${WARM_RSS} B" >&2
  exit 1
fi
# 1b. Out-of-cwd build preserves exact stderr package banner and relative stdout path
XDG_CACHE_HOME="$CACHE1" measure_cmd "$TMPD" "$KOVA_PROVED" build --release app1
OUT_CWD_STDERR="$LAST_STDERR"
OUT_CWD_STDOUT="$LAST_STDOUT"
if [[ "$OUT_CWD_STDOUT" != "app1/kova-out/release/app1" ]]; then
  echo "FAIL [1b]: unexpected out-of-cwd stdout: '${OUT_CWD_STDOUT}'" >&2
  exit 1
fi
if [[ "$OUT_CWD_STDERR" != *"package app1 at "* ]]; then
  echo "FAIL [1b]: expected package banner on stderr from out-of-cwd hit, got: '${OUT_CWD_STDERR}'" >&2
  exit 1
fi
if [[ "$(file_inode "$BIN1")" != "$INO_COLD" ]]; then
  echo "FAIL [1b]: out-of-cwd warm hit did not reuse binary!" >&2
  exit 1
fi
echo "PASS [1]: cold=${COLD_MS}ms ($((COLD_RSS / 1048576)) MiB) -> warm=${WARM_MS}ms ($((WARM_RSS / 1048576)) MiB), identical binary, inode & out-of-cwd banner"

# ==============================================================================
# 2. Single-byte edit (preserving size & mtime) invalidates fast-path
# ==============================================================================
echo "=== 2. Single-byte edit in submodule .kova (same size & mtime) invalidates fast-path ==="
REF_MTIME="${TMPD}/helper_mtime.ref"
touch -r "${APP1}/src/helper/helper.kova" "$REF_MTIME"
sed -i '' 's/1001/1002/' "${APP1}/src/helper/helper.kova"
touch -r "$REF_MTIME" "${APP1}/src/helper/helper.kova"

XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
INO_EDIT="$(file_inode "$BIN1")"
if [[ "$INO_EDIT" == "$INO_WARM" ]]; then
  echo "FAIL [2]: 1-byte edit in submodule did not trigger rebuild (inode unchanged)!" >&2
  exit 1
fi
if [[ "$("$BIN1")" != "val=1002" ]]; then
  echo "FAIL [2]: expected val=1002 after 1-byte edit, got '$("$BIN1")'" >&2
  exit 1
fi

# Verify warm hit again after rebuild
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$BIN1")" != "$INO_EDIT" ]]; then
  echo "FAIL [2]: second build after edit did not hit fast-path!" >&2
  exit 1
fi
echo "PASS [2]: 1-byte same-size/same-mtime edit invalidated fast-path and produced val=1002"

# ==============================================================================
# 3. Adding or deleting a .kova file in src/ (and cmd/<target>/) invalidates
# ==============================================================================
echo "=== 3. Adding or deleting a .kova file in src/ invalidates fast-path ==="
cat > "${APP1}/src/extra_unused.kova" <<'EOF'
fn never_called_fn() i64 {
    return 7
}
EOF
set +e
(cd "$APP1" && XDG_CACHE_HOME="$CACHE1" "$KOVA_PROVED" build --release >/dev/null 2>"${TMPD}/add_err.log")
rc_add=$?
set -e
if [[ "$rc_add" -eq 0 ]]; then
  echo "FAIL [3a]: adding src/extra_unused.kova (with unused fn warning under --release) unexpectedly succeeded (stale cache hit?)" >&2
  exit 1
fi
rm -f "${APP1}/src/extra_unused.kova"

# Add a valid file in src/helper/ that changes behavior or compiles cleanly, then delete it.
cat > "${APP1}/src/helper/helper_b.kova" <<'EOF'
pub fn bonus_value() i64 {
    return 50
}
EOF
cat > "${APP1}/src/helper/helper.kova" <<'EOF'
pub fn magic_value() i64 {
    return 1002 + bonus_value()
}
EOF
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ "$("$BIN1")" != "val=1052" ]]; then
  echo "FAIL [3b]: expected val=1052 with added helper_b.kova, got '$("$BIN1")'" >&2
  exit 1
fi
# Now delete helper_b.kova without editing helper.kova -> MUST fail to compile!
rm -f "${APP1}/src/helper/helper_b.kova"
set +e
(cd "$APP1" && XDG_CACHE_HOME="$CACHE1" "$KOVA_PROVED" build --release >/dev/null 2>"${TMPD}/del_err.log")
rc_del=$?
set -e
if [[ "$rc_del" -eq 0 ]]; then
  echo "FAIL [3c]: deleting src/helper/helper_b.kova unexpectedly succeeded (stale cache hit?)" >&2
  exit 1
fi
# Restore clean helper.kova
cat > "${APP1}/src/helper/helper.kova" <<'EOF'
pub fn magic_value() i64 {
    return 1002
}
EOF
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ "$("$BIN1")" != "val=1002" ]]; then
  echo "FAIL [3d]: restore failed" >&2
  exit 1
fi

# Focused cmd/<target>/ build + add/edit inside cmd/<target>/
CMD_APP="${TMPD}/cmd_app"
mkdir -p "${CMD_APP}/src" "${CMD_APP}/cmd/tool"
cat > "${CMD_APP}/kova.toml" <<'EOF'
name = "cmd_app"
version = "0.1.0"
EOF
cat > "${CMD_APP}/src/cmd_app.kova" <<'EOF'
pub fn shared() i64 {
    return 10
}
EOF
cat > "${CMD_APP}/cmd/tool/main.kova" <<'EOF'
import std
import std::stdout
import cmd_app

fn main(io: std::Io) !std::IoError {
    let x: i64 = cmd_app::shared()
    try stdout::print("tool=${x}\n", io)
}
EOF
XDG_CACHE_HOME="$CACHE1" measure_cmd "$CMD_APP" "$KOVA_PROVED" build --release cmd/tool
CMD_BIN="${CMD_APP}/kova-out/release/tool"
CMD_INO1="$(file_inode "$CMD_BIN")"
if [[ "$("$CMD_BIN")" != "tool=10" ]]; then
  echo "FAIL [3e]: expected tool=10, got '$("$CMD_BIN")'" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE1" measure_cmd "$CMD_APP" "$KOVA_PROVED" build --release cmd/tool
if [[ "$(file_inode "$CMD_BIN")" != "$CMD_INO1" ]]; then
  echo "FAIL [3f]: warm no-op cmd/tool did not hit fast-path!" >&2
  exit 1
fi
sed -i '' 's/tool=\${x}/tool2=\${x}/' "${CMD_APP}/cmd/tool/main.kova"
XDG_CACHE_HOME="$CACHE1" measure_cmd "$CMD_APP" "$KOVA_PROVED" build --release cmd/tool
if [[ "$("$CMD_BIN")" != "tool2=10" ]]; then
  echo "FAIL [3g]: edit inside cmd/tool/ did not invalidate fast-path!" >&2
  exit 1
fi
echo "PASS [3]: add/delete in src/ and focused cmd/<target>/ invalidated cleanly"

# ==============================================================================
# 4. Editing kova.toml (toggling [release] checks) invalidates fast-path
# ==============================================================================
echo "=== 4. Editing kova.toml ([release] checks) invalidates fast-path ==="
set +e
"$BIN1" overflow >/dev/null 2>&1
rc_ov_checked=$?
set -e
if [[ "$rc_ov_checked" -eq 0 ]]; then
  echo "FAIL [4a]: expected overflow panic with default checks=true" >&2
  exit 1
fi

cat > "${APP1}/kova.toml" <<'EOF'
name = "app1"
version = "0.1.0"

[release]
checks = false
EOF
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
OV_OUT="$("$BIN1" overflow)"
if [[ "$OV_OUT" != overflow=* ]]; then
  echo "FAIL [4b]: expected wrapped overflow output with checks=false, got '${OV_OUT}'" >&2
  exit 1
fi

cat > "${APP1}/kova.toml" <<'EOF'
name = "app1"
version = "0.1.0"

[release]
checks = true
EOF
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
set +e
"$BIN1" overflow >/dev/null 2>&1
rc_ov_back=$?
set -e
if [[ "$rc_ov_back" -eq 0 ]]; then
  echo "FAIL [4c]: expected overflow panic after toggling checks back to true!" >&2
  exit 1
fi
echo "PASS [4]: toggling [release] checks invalidated fast-path in both directions"

# ==============================================================================
# 5. Transitive [deps] local path package edits & additions invalidate fast-path
# ==============================================================================
echo "=== 5. Transitive [deps] local path package invalidation ==="
WS="${TMPD}/deps_ws"
mkdir -p "${WS}/dep_leaf/src" "${WS}/dep_mid/src" "${WS}/root_app/src"

cat > "${WS}/dep_leaf/kova.toml" <<'EOF'
name = "dep_leaf"
version = "0.1.0"
EOF
cat > "${WS}/dep_leaf/src/dep_leaf.kova" <<'EOF'
pub fn leaf_val() i64 {
    return 111
}
EOF

cat > "${WS}/dep_mid/kova.toml" <<'EOF'
name = "dep_mid"
version = "0.1.0"

[deps]
dep_leaf = { path = "../dep_leaf" }
EOF
cat > "${WS}/dep_mid/src/dep_mid.kova" <<'EOF'
import dep_leaf

pub fn mid_val() i64 {
    return dep_leaf::leaf_val() + 200
}
EOF

cat > "${WS}/root_app/kova.toml" <<'EOF'
name = "root_app"
version = "0.1.0"

[deps]
dep_mid = { path = "../dep_mid" }
EOF
cat > "${WS}/root_app/src/main.kova" <<'EOF'
import std
import std::stdout
import dep_mid

fn main(io: std::Io) !std::IoError {
    let v: i64 = dep_mid::mid_val()
    try stdout::print("dep=${v}\n", io)
}
EOF

DEP_BIN="${WS}/root_app/kova-out/release/root_app"
XDG_CACHE_HOME="$CACHE1" measure_cmd "${WS}/root_app" "$KOVA_PROVED" build --release
DEP_INO1="$(file_inode "$DEP_BIN")"
if [[ "$("$DEP_BIN")" != "dep=311" ]]; then
  echo "FAIL [5a]: expected dep=311, got '$("$DEP_BIN")'" >&2
  exit 1
fi
# Warm hit with transitive deps
XDG_CACHE_HOME="$CACHE1" measure_cmd "${WS}/root_app" "$KOVA_PROVED" build --release
DEP_WARM_RSS="$LAST_RSS_BYTES"
if [[ "$(file_inode "$DEP_BIN")" != "$DEP_INO1" ]]; then
  echo "FAIL [5b]: warm transitive-deps build did not hit fast-path!" >&2
  exit 1
fi
if (( DEP_WARM_RSS > 14 * 1024 * 1024 )); then
  echo "FAIL [5b]: warm transitive-deps RSS unexpectedly high: ${DEP_WARM_RSS} B" >&2
  exit 1
fi
# Edit transitive leaf dep
sed -i '' 's/111/444/' "${WS}/dep_leaf/src/dep_leaf.kova"
XDG_CACHE_HOME="$CACHE1" measure_cmd "${WS}/root_app" "$KOVA_PROVED" build --release
if [[ "$("$DEP_BIN")" != "dep=644" ]]; then
  echo "FAIL [5c]: editing transitive dep_leaf did not invalidate fast-path (got '$("$DEP_BIN")')!" >&2
  exit 1
fi
# Add an untracked .kova file inside transitive leaf dep
cat > "${WS}/dep_leaf/src/extra_leaf.kova" <<'EOF'
pub fn extra_leaf_val() i64 {
    return 1000
}
EOF
DEP_INO_BEFORE_ADD="$(file_inode "$DEP_BIN")"
XDG_CACHE_HOME="$CACHE1" measure_cmd "${WS}/root_app" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$DEP_BIN")" == "$DEP_INO_BEFORE_ADD" ]]; then
  echo "FAIL [5d]: adding a .kova file to transitive dep_leaf did NOT invalidate fast-path!" >&2
  exit 1
fi
echo "PASS [5]: transitive [deps] warm hit ($((DEP_WARM_RSS / 1048576)) MiB), leaf edit, and leaf file addition invalidation verified"

# ==============================================================================
# 6. Deleting, 1-byte tampering, chmod -x on output, or corrupt stamp invalidates
# ==============================================================================
echo "=== 6. Output deletion, 1-byte tamper (same size & mtime), chmod -x, and corrupt stamp ==="
VALID_SHA="$(sha256_file "$BIN1")"

# 6a. Delete output binary
rm -f "$BIN1"
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ ! -x "$BIN1" || "$(sha256_file "$BIN1")" != "$VALID_SHA" ]]; then
  echo "FAIL [6a]: deleting output binary did not restore exact valid binary!" >&2
  exit 1
fi

# 6b. Tamper 1 byte in-place while preserving EXACT size and mtime
BIN_MTIME="${TMPD}/bin_mtime.ref"
touch -r "$BIN1" "$BIN_MTIME"
python3 -c '
p = "'"$BIN1"'"
data = bytearray(open(p, "rb").read())
data[-1] ^= 0xFF
open(p, "wb").write(data)
'
touch -r "$BIN_MTIME" "$BIN1"
if [[ "$(sha256_file "$BIN1")" == "$VALID_SHA" ]]; then
  echo "FAIL [6b]: tamper setup failed" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ "$(sha256_file "$BIN1")" != "$VALID_SHA" || "$("$BIN1")" != "val=1002" ]]; then
  echo "FAIL [6b]: 1-byte tampered output binary was NOT detected and restored!" >&2
  exit 1
fi

# 6c. Remove executable bit (chmod -x)
chmod -x "$BIN1"
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ ! -x "$BIN1" || "$(sha256_file "$BIN1")" != "$VALID_SHA" ]]; then
  echo "FAIL [6c]: chmod -x output binary was NOT detected and restored!" >&2
  exit 1
fi

# 6d. Corrupt stamp file in cache
INO_BEFORE_CORRUPT="$(file_inode "$BIN1")"
for sf in "${CACHE1}/kova/noop-rel-v3/"*.stamp; do
  printf 'corrupted-stamp-garbage\n' > "$sf"
done
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$BIN1")" == "$INO_BEFORE_CORRUPT" ]]; then
  echo "FAIL [6d]: corrupted stamp unexpectedly hit fast-path!" >&2
  exit 1
fi
echo "PASS [6]: output deletion, 1-byte tamper, chmod -x, and corrupt stamp all failed closed and restored exact binary"

# ==============================================================================
# 7. Switching KOVA_PROVED_CERT (unset -> valid -> hit -> LOG=1 -> modified -> unset)
# ==============================================================================
echo "=== 7. KOVA_PROVED_CERT transitions and KOVA_PROVED_LOG=1 bypass ==="
CERT_PROJ="${TMPD}/cert_proj"
CACHE_CERT="${TMPD}/cache_cert"
mkdir -p "${CERT_PROJ}/src" "${CACHE_CERT}"

cat > "${CERT_PROJ}/kova.toml" <<'EOF'
name = "cert_proj"
version = "0.1.0"
EOF

cat > "${CERT_PROJ}/src/main.kova" <<'EOF'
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

C_MAIN_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${CERT_PROJ}/src/main.kova")"
C_TOML_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${CERT_PROJ}/kova.toml")"
C_MAIN_SHA="$(sha256_file "$C_MAIN_REAL")"
C_TOML_SHA="$(sha256_file "$C_TOML_REAL")"
CERT_FILE="${TMPD}/cert_proj.kproof"
cat > "$CERT_FILE" <<EOF
kprove-cert-v4
@meta	kova_version	0.3.1
@meta	prover_semantics	direct-vir-v10
@meta	target	macos-arm64
@meta	dep_count	2
@dep	${C_TOML_REAL}	${C_TOML_SHA}
@dep	${C_MAIN_REAL}	${C_MAIN_SHA}
${C_MAIN_REAL}	checked_inc	${C_MAIN_SHA}
EOF

CERT_BIN="${CERT_PROJ}/kova-out/release/cert_proj"

# 7a. Unset cert -> overflow panics
XDG_CACHE_HOME="$CACHE_CERT" measure_cmd "$CERT_PROJ" "$KOVA_PROVED" build --release
set +e
"$CERT_BIN" overflow >/dev/null 2>&1
rc_c1=$?
set -e
if [[ "$rc_c1" -eq 0 ]]; then
  echo "FAIL [7a]: expected overflow panic with unset KOVA_PROVED_CERT" >&2
  exit 1
fi

# 7b. Switch unset -> valid cert -> MUST invalidate fast-path and elide check
XDG_CACHE_HOME="$CACHE_CERT" KOVA_PROVED_CERT="$CERT_FILE" \
  measure_cmd "$CERT_PROJ" "$KOVA_PROVED" build --release
INO_CERT_VALID="$(file_inode "$CERT_BIN")"
CERT_OV_OUT="$("$CERT_BIN" overflow)"
if [[ "$CERT_OV_OUT" != y=* ]]; then
  echo "FAIL [7b]: expected elided overflow output with valid cert, got '${CERT_OV_OUT}'" >&2
  exit 1
fi

# 7c. Warm no-op with same valid cert -> MUST hit fast-path
XDG_CACHE_HOME="$CACHE_CERT" KOVA_PROVED_CERT="$CERT_FILE" \
  measure_cmd "$CERT_PROJ" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$CERT_BIN")" != "$INO_CERT_VALID" || "$LAST_RSS_BYTES" -gt $((14 * 1024 * 1024)) ]]; then
  echo "FAIL [7c]: warm build with unchanged valid cert did not hit fast-path (rss=${LAST_RSS_BYTES})" >&2
  exit 1
fi

# 7d. KOVA_PROVED_LOG=1 MUST bypass fast-path and emit verified cert log
LOG_BYPASS="${TMPD}/cert_log_bypass.log"
(cd "$CERT_PROJ" && XDG_CACHE_HOME="$CACHE_CERT" KOVA_PROVED_CERT="$CERT_FILE" KOVA_PROVED_LOG=1 \
  "$KOVA_PROVED" build --release >/dev/null 2>"$LOG_BYPASS")
if ! grep -Fq "kova-proved: verified cert for ${C_MAIN_REAL}:checked_inc" "$LOG_BYPASS"; then
  echo "FAIL [7d]: KOVA_PROVED_LOG=1 did not bypass fast-path and emit verified cert log:" >&2
  cat "$LOG_BYPASS" >&2
  exit 1
fi

# 7e. Modify cert (make invalid header) -> MUST invalidate fast-path and restore checks
sed -i '' '1s/kprove-cert-v4/kprove-cert-v3/' "$CERT_FILE"
XDG_CACHE_HOME="$CACHE_CERT" KOVA_PROVED_CERT="$CERT_FILE" \
  measure_cmd "$CERT_PROJ" "$KOVA_PROVED" build --release
set +e
"$CERT_BIN" overflow >/dev/null 2>&1
rc_c2=$?
set -e
if [[ "$rc_c2" -eq 0 ]]; then
  echo "FAIL [7e]: modified (invalid) cert did NOT invalidate fast-path!" >&2
  exit 1
fi

# Restore valid cert, build, then unset KOVA_PROVED_CERT -> MUST invalidate fast-path
sed -i '' '1s/kprove-cert-v3/kprove-cert-v4/' "$CERT_FILE"
XDG_CACHE_HOME="$CACHE_CERT" KOVA_PROVED_CERT="$CERT_FILE" \
  measure_cmd "$CERT_PROJ" "$KOVA_PROVED" build --release
"$CERT_BIN" overflow >/dev/null

# 7f. Switch valid cert -> unset -> MUST invalidate fast-path and restore checks
XDG_CACHE_HOME="$CACHE_CERT" measure_cmd "$CERT_PROJ" "$KOVA_PROVED" build --release
set +e
"$CERT_BIN" overflow >/dev/null 2>&1
rc_c3=$?
set -e
if [[ "$rc_c3" -eq 0 ]]; then
  echo "FAIL [7f]: unsetting KOVA_PROVED_CERT did NOT invalidate fast-path!" >&2
  exit 1
fi
echo "PASS [7]: all KOVA_PROVED_CERT transitions & KOVA_PROVED_LOG=1 bypass verified"

# ==============================================================================
# 8. --no-cache ALWAYS bypasses fast-path (neither reads nor writes stamp)
# ==============================================================================
echo "=== 8. --no-cache always bypasses fast-path ==="
CACHE_NC="${TMPD}/cache_nocache"
mkdir -p "$CACHE_NC"
XDG_CACHE_HOME="$CACHE_NC" measure_cmd "$APP1" "$KOVA_PROVED" build --release --no-cache
NC_STAMPS="$(find "${CACHE_NC}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$NC_STAMPS" -ne 0 ]]; then
  echo "FAIL [8a]: --no-cache unexpectedly wrote ${NC_STAMPS} stamp files!" >&2
  exit 1
fi
# Populate warm stamp in CACHE1, then verify --no-cache bypasses it (new inode + full RSS)
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release
INO_WARM_BEFORE_NC="$(file_inode "$BIN1")"
XDG_CACHE_HOME="$CACHE1" measure_cmd "$APP1" "$KOVA_PROVED" build --release --no-cache
INO_AFTER_NC="$(file_inode "$BIN1")"
if [[ "$INO_AFTER_NC" == "$INO_WARM_BEFORE_NC" ]]; then
  echo "FAIL [8b]: --no-cache did not bypass warm stamp (inode unchanged)!" >&2
  exit 1
fi
if (( LAST_RSS_BYTES < 20 * 1024 * 1024 )); then
  echo "FAIL [8b]: --no-cache RSS (${LAST_RSS_BYTES} B) too small for full rebuild!" >&2
  exit 1
fi
echo "PASS [8]: --no-cache bypassed fast-path and wrote zero stamps"

# ==============================================================================
# 9. C package (c.h + .c + transitive .h): warm no-op hit + full invalidation
# ==============================================================================
echo "=== 9. C package (c.h + .c + transitive .h) warm hit & invalidation ==="
C_APP="${TMPD}/c_hdr_app"
CACHE_C="${TMPD}/cache_c"
CPATH_A="${TMPD}/cpath_a"
CPATH_B="${TMPD}/cpath_b"
LIBPATH_A="${TMPD}/libpath_a"
LIBPATH_B="${TMPD}/libpath_b"
mkdir -p "${C_APP}/src" "${C_APP}/csrc/sub" "${CACHE_C}" "$CPATH_A" "$CPATH_B" "$LIBPATH_A" "$LIBPATH_B"

cat > "${C_APP}/kova.toml" <<'EOF'
name = "c_hdr_app"
version = "0.1.0"

[c]
sources = ["csrc/val.c"]
EOF
cat > "${C_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t get_c_magic(void);
EOF
cat > "${C_APP}/csrc/sub/nested.h" <<'EOF'
#define C_NESTED_VAL 111
EOF
cat > "${C_APP}/csrc/val.h" <<'EOF'
#include "sub/nested.h"
#define C_MAGIC_VAL (C_NESTED_VAL + 0)
EOF
cat > "${C_APP}/csrc/val.c" <<'EOF'
#include "val.h"
#include <stdint.h>
int32_t get_c_magic(void) { return C_MAGIC_VAL; }
EOF
cat > "${C_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

fn checked_inc(x: i64) i64 {
    return x + 1
}

#c(never_blocks)
fn read_magic() i32 {
    return c::get_c_magic()
}

fn main(args: []String, io: std::Io) !std::IoError {
    if args.len() > 1 && args[1] == "overflow" {
        let y: i64 = checked_inc(i64.MAX)
        try stdout::print("ov=${y}\n", io)
        return
    }
    let v: i32 = read_magic()
    try stdout::print("c_magic=${v}\n", io)
}
EOF

C_BIN="${C_APP}/kova-out/release/c_hdr_app"
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_COLD_RSS="$LAST_RSS_BYTES"
C_COLD_MS="$LAST_WALL_MS"
C_INO1="$(file_inode "$C_BIN")"
C_SHA1="$(sha256_file "$C_BIN")"
if [[ "$("$C_BIN")" != "c_magic=111" ]]; then
  echo "FAIL [9a]: expected c_magic=111, got '$("$C_BIN")'" >&2
  exit 1
fi
C_STAMPS="$(find "${CACHE_C}/kova/noop-rel-v3" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$C_STAMPS" -ne 1 ]]; then
  echo "FAIL [9b]: expected 1 noop-rel-v3 stamp for C package, found ${C_STAMPS}" >&2
  exit 1
fi

# 9b. Warm no-op hit on C package (preserved inode + low RSS)
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_WARM_RSS="$LAST_RSS_BYTES"
C_WARM_MS="$LAST_WALL_MS"
if [[ "$(file_inode "$C_BIN")" != "$C_INO1" || "$(sha256_file "$C_BIN")" != "$C_SHA1" ]]; then
  echo "FAIL [9c]: warm C package build did not hit noop-rel-v2 fast-path!" >&2
  exit 1
fi
if (( C_WARM_RSS > 14 * 1024 * 1024 )); then
  echo "FAIL [9c]: warm C package RSS unexpectedly high: ${C_WARM_RSS} B" >&2
  exit 1
fi

# 9c. Edit ONLY transitive nested header csrc/sub/nested.h -> MUST invalidate!
cat > "${C_APP}/csrc/sub/nested.h" <<'EOF'
#define C_NESTED_VAL 333
EOF
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
if [[ "$("$C_BIN")" != "c_magic=333" ]]; then
  echo "FAIL [9d]: editing transitive csrc/sub/nested.h returned STALE C binary ('$("$C_BIN")' != 'c_magic=333')!" >&2
  exit 1
fi

# 9d. Edit ONLY .c source -> MUST invalidate!
cat > "${C_APP}/csrc/val.c" <<'EOF'
#include "val.h"
#include <stdint.h>
int32_t get_c_magic(void) { return C_MAGIC_VAL + 10; }
EOF
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_INO_AFTER_C="$(file_inode "$C_BIN")"
C_SHA_AFTER_C="$(sha256_file "$C_BIN")"
if [[ "$("$C_BIN")" != "c_magic=343" ]]; then
  echo "FAIL [9e]: editing csrc/val.c returned STALE C binary ('$("$C_BIN")' != 'c_magic=343')!" >&2
  exit 1
fi

# 9e. Changing CPATH or LIBRARY_PATH MUST invalidate fast-path!
XDG_CACHE_HOME="$CACHE_C" CPATH="$CPATH_A" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_INO_CPATH_A="$(file_inode "$C_BIN")"
if [[ "$C_INO_CPATH_A" == "$C_INO_AFTER_C" ]]; then
  echo "FAIL [9f]: setting CPATH did not invalidate C noop-rel-v2 stamp!" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE_C" CPATH="$CPATH_B" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_INO_CPATH_B="$(file_inode "$C_BIN")"
if [[ "$C_INO_CPATH_B" == "$C_INO_CPATH_A" ]]; then
  echo "FAIL [9g]: changing CPATH A->B did not invalidate C noop-rel-v2 stamp!" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE_C" LIBRARY_PATH="$LIBPATH_A" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_INO_LIB_A="$(file_inode "$C_BIN")"
if [[ "$C_INO_LIB_A" == "$C_INO_CPATH_B" ]]; then
  echo "FAIL [9h]: setting LIBRARY_PATH did not invalidate C noop-rel-v2 stamp!" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE_C" LIBRARY_PATH="$LIBPATH_B" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_INO_LIB_B="$(file_inode "$C_BIN")"
if [[ "$C_INO_LIB_B" == "$C_INO_LIB_A" ]]; then
  echo "FAIL [9i]: changing LIBRARY_PATH A->B did not invalidate C noop-rel-v2 stamp!" >&2
  exit 1
fi

# 9f. Tampering 1 byte in C output binary or deleting it MUST invalidate and restore!
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_GOOD_SHA="$(sha256_file "$C_BIN")"
python3 -c '
p = "'"$C_BIN"'"
data = bytearray(open(p, "rb").read())
data[-1] ^= 0xFF
open(p, "wb").write(data)
'
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
if [[ "$(sha256_file "$C_BIN")" != "$C_GOOD_SHA" || "$("$C_BIN")" != "c_magic=343" ]]; then
  echo "FAIL [9j]: tampered C binary was not detected and restored!" >&2
  exit 1
fi
rm -f "$C_BIN"
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
if [[ ! -x "$C_BIN" || "$(sha256_file "$C_BIN")" != "$C_GOOD_SHA" ]]; then
  echo "FAIL [9k]: deleted C binary was not restored!" >&2
  exit 1
fi

# 9g. Switching KOVA_PROVED_CERT on C package MUST invalidate fast-path!
CAPP_MAIN_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${C_APP}/src/main.kova")"
CAPP_TOML_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${C_APP}/kova.toml")"
CAPP_CH_REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${C_APP}/c.h")"
CAPP_CERT="${TMPD}/c_app.kproof"
cat > "$CAPP_CERT" <<EOF
kprove-cert-v4
@meta	kova_version	0.3.1
@meta	prover_semantics	direct-vir-v10
@meta	target	macos-arm64
@meta	dep_count	3
@dep	${CAPP_CH_REAL}	$(sha256_file "$CAPP_CH_REAL")
@dep	${CAPP_TOML_REAL}	$(sha256_file "$CAPP_TOML_REAL")
@dep	${CAPP_MAIN_REAL}	$(sha256_file "$CAPP_MAIN_REAL")
${CAPP_MAIN_REAL}	checked_inc	$(sha256_file "$CAPP_MAIN_REAL")
EOF
set +e
"$C_BIN" overflow >/dev/null 2>&1
rc_c_ov1=$?
set -e
if [[ "$rc_c_ov1" -eq 0 ]]; then
  echo "FAIL [9l]: expected overflow panic without KOVA_PROVED_CERT on C package" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE_C" KOVA_PROVED_CERT="$CAPP_CERT" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_CERT_OV="$("$C_BIN" overflow)"
if [[ "$C_CERT_OV" != ov=* ]]; then
  echo "FAIL [9m]: KOVA_PROVED_CERT did not invalidate C package fast-path (got '${C_CERT_OV}')" >&2
  exit 1
fi
echo "PASS [9]: C package cold=${C_COLD_MS}ms ($((C_COLD_RSS / 1048576)) MiB) -> warm=${C_WARM_MS}ms ($((C_WARM_RSS / 1048576)) MiB), nested .h/.c/CPATH/LIBRARY_PATH/tamper/cert invalidations verified"

# ==============================================================================
# 10. Objective-C + Apple framework package: warm hit + .m/.h/frameworks invalidation
# ==============================================================================
echo "=== 10. Objective-C + Apple framework package warm hit & invalidation ==="
OBJC_APP="${TMPD}/objc_hdr_app"
CACHE_OBJC="${TMPD}/cache_objc"
mkdir -p "${OBJC_APP}/src" "${OBJC_APP}/objc" "${CACHE_OBJC}"
cat > "${OBJC_APP}/kova.toml" <<'EOF'
name = "objc_hdr_app"
version = "0.1.0"

[c]
sources = ["objc/oval.m"]
frameworks = ["Foundation"]
EOF
cat > "${OBJC_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t get_objc_magic(void);
EOF
cat > "${OBJC_APP}/objc/oval.h" <<'EOF'
#define OBJC_MAGIC_VAL 222
EOF
cat > "${OBJC_APP}/objc/oval.m" <<'EOF'
#import <Foundation/Foundation.h>
#import "oval.h"
#include <stdint.h>
int32_t get_objc_magic(void) {
    @autoreleasepool {
        NSNumber *n = @(OBJC_MAGIC_VAL);
        return [n intValue];
    }
}
EOF
cat > "${OBJC_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn read_objc_magic() i32 {
    return c::get_objc_magic()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_objc_magic()
    try stdout::print("objc_magic=${v}\n", io)
}
EOF

OBJC_BIN="${OBJC_APP}/kova-out/release/objc_hdr_app"
XDG_CACHE_HOME="$CACHE_OBJC" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
OBJC_COLD_MS="$LAST_WALL_MS"
OBJC_COLD_RSS="$LAST_RSS_BYTES"
OBJC_INO1="$(file_inode "$OBJC_BIN")"
if [[ "$("$OBJC_BIN")" != "objc_magic=222" ]]; then
  echo "FAIL [10a]: expected objc_magic=222, got '$("$OBJC_BIN")'" >&2
  exit 1
fi
OBJC_STAMPS="$(find "${CACHE_OBJC}/kova/noop-rel-v3" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$OBJC_STAMPS" -ne 1 ]]; then
  echo "FAIL [10b]: expected 1 noop-rel-v3 stamp for ObjC package, found ${OBJC_STAMPS}" >&2
  exit 1
fi
# Warm no-op hit on ObjC package
XDG_CACHE_HOME="$CACHE_OBJC" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
OBJC_WARM_MS="$LAST_WALL_MS"
OBJC_WARM_RSS="$LAST_RSS_BYTES"
if [[ "$(file_inode "$OBJC_BIN")" != "$OBJC_INO1" || "$OBJC_WARM_RSS" -gt $((14 * 1024 * 1024)) ]]; then
  echo "FAIL [10c]: warm ObjC package build did not hit fast-path (rss=${OBJC_WARM_RSS})" >&2
  exit 1
fi
# Edit #import "oval.h"
cat > "${OBJC_APP}/objc/oval.h" <<'EOF'
#define OBJC_MAGIC_VAL 444
EOF
XDG_CACHE_HOME="$CACHE_OBJC" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
if [[ "$("$OBJC_BIN")" != "objc_magic=444" ]]; then
  echo "FAIL [10d]: editing objc/oval.h returned STALE ObjC binary ('$("$OBJC_BIN")' != 'objc_magic=444')!" >&2
  exit 1
fi
# Edit objc/oval.m
cat > "${OBJC_APP}/objc/oval.m" <<'EOF'
#import <Foundation/Foundation.h>
#import "oval.h"
#include <stdint.h>
int32_t get_objc_magic(void) {
    @autoreleasepool {
        NSNumber *n = @(OBJC_MAGIC_VAL + 1);
        return [n intValue];
    }
}
EOF
XDG_CACHE_HOME="$CACHE_OBJC" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
OBJC_INO_M="$(file_inode "$OBJC_BIN")"
if [[ "$("$OBJC_BIN")" != "objc_magic=445" ]]; then
  echo "FAIL [10e]: editing objc/oval.m returned STALE ObjC binary ('$("$OBJC_BIN")' != 'objc_magic=445')!" >&2
  exit 1
fi
# Change [c] frameworks in kova.toml -> MUST invalidate!
cat > "${OBJC_APP}/kova.toml" <<'EOF'
name = "objc_hdr_app"
version = "0.1.0"

[c]
sources = ["objc/oval.m"]
frameworks = ["Foundation", "CoreFoundation"]
EOF
XDG_CACHE_HOME="$CACHE_OBJC" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$OBJC_BIN")" == "$OBJC_INO_M" ]]; then
  echo "FAIL [10f]: changing [c] frameworks did NOT invalidate ObjC fast-path!" >&2
  exit 1
fi
echo "PASS [10]: ObjC package cold=${OBJC_COLD_MS}ms ($((OBJC_COLD_RSS / 1048576)) MiB) -> warm=${OBJC_WARM_MS}ms ($((OBJC_WARM_RSS / 1048576)) MiB), .h/.m/frameworks invalidations verified"

# ==============================================================================
# 11. Transitive [deps] C package: warm hit + dep header invalidation
# ==============================================================================
echo "=== 11. Transitive [deps] C package warm hit & dep .h invalidation ==="
CDEP_WS="${TMPD}/cdep_ws"
CACHE_CDEP="${TMPD}/cache_cdep"
mkdir -p "${CDEP_WS}/clib/src" "${CDEP_WS}/clib/native" "${CDEP_WS}/croot/src" "${CACHE_CDEP}"

cat > "${CDEP_WS}/clib/kova.toml" <<'EOF'
name = "clib"
version = "0.1.0"

[c]
sources = ["native/lib.c"]
EOF
cat > "${CDEP_WS}/clib/c.h" <<'EOF'
#include <stdint.h>
int32_t clib_num(void);
EOF
cat > "${CDEP_WS}/clib/native/const.h" <<'EOF'
#define CLIB_CONST 77
EOF
cat > "${CDEP_WS}/clib/native/lib.c" <<'EOF'
#include "const.h"
#include <stdint.h>
int32_t clib_num(void) { return CLIB_CONST; }
EOF
cat > "${CDEP_WS}/clib/src/clib.kova" <<'EOF'
import c

#c(never_blocks)
pub fn read_num() i32 {
    return c::clib_num()
}
EOF

cat > "${CDEP_WS}/croot/kova.toml" <<'EOF'
name = "croot"
version = "0.1.0"

[deps]
clib = { path = "../clib" }
EOF
cat > "${CDEP_WS}/croot/src/main.kova" <<'EOF'
import std
import std::stdout
import clib

fn main(io: std::Io) !std::IoError {
    let v: i32 = clib::read_num()
    try stdout::print("cdep=${v}\n", io)
}
EOF

CDEP_BIN="${CDEP_WS}/croot/kova-out/release/croot"
XDG_CACHE_HOME="$CACHE_CDEP" measure_cmd "${CDEP_WS}/croot" "$KOVA_PROVED" build --release
CDEP_INO1="$(file_inode "$CDEP_BIN")"
if [[ "$("$CDEP_BIN")" != "cdep=77" ]]; then
  echo "FAIL [11a]: expected cdep=77, got '$("$CDEP_BIN")'" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE_CDEP" measure_cmd "${CDEP_WS}/croot" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$CDEP_BIN")" != "$CDEP_INO1" || "$LAST_RSS_BYTES" -gt $((14 * 1024 * 1024)) ]]; then
  echo "FAIL [11b]: warm transitive C dep build did not hit fast-path (rss=${LAST_RSS_BYTES})" >&2
  exit 1
fi
cat > "${CDEP_WS}/clib/native/const.h" <<'EOF'
#define CLIB_CONST 88
EOF
XDG_CACHE_HOME="$CACHE_CDEP" measure_cmd "${CDEP_WS}/croot" "$KOVA_PROVED" build --release
if [[ "$("$CDEP_BIN")" != "cdep=88" ]]; then
  echo "FAIL [11c]: editing transitive dep header native/const.h returned STALE binary ('$("$CDEP_BIN")')!" >&2
  exit 1
fi
echo "PASS [11]: transitive [deps] C package warm hit & dep .h invalidation verified (77->88)"

# ==============================================================================
# 12. Fail-closed computed `#include MACRO`: writes 0 stamps & never stale
# ==============================================================================
echo "=== 12. Fail-closed computed #include MACRO ==="
CMAC_APP="${TMPD}/cmac_app"
CACHE_CMAC="${TMPD}/cache_cmac"
mkdir -p "${CMAC_APP}/src" "${CMAC_APP}/csrc" "${CACHE_CMAC}"

cat > "${CMAC_APP}/kova.toml" <<'EOF'
name = "cmac_app"
version = "0.1.0"

[c]
sources = ["csrc/m.c"]
EOF
cat > "${CMAC_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t get_macro_val(void);
EOF
cat > "${CMAC_APP}/csrc/dyn.h" <<'EOF'
#define DYN_VAL 501
EOF
cat > "${CMAC_APP}/csrc/m.c" <<'EOF'
#include <stdint.h>
#define DYN_HDR "dyn.h"
#ifdef DYN_HDR
#include DYN_HDR
#endif
int32_t get_macro_val(void) { return DYN_VAL; }
EOF
cat > "${CMAC_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn read_m() i32 {
    return c::get_macro_val()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_m()
    try stdout::print("mac=${v}\n", io)
}
EOF

CMAC_BIN="${CMAC_APP}/kova-out/release/cmac_app"
XDG_CACHE_HOME="$CACHE_CMAC" measure_cmd "$CMAC_APP" "$KOVA_PROVED" build --release
if [[ "$("$CMAC_BIN")" != "mac=501" ]]; then
  echo "FAIL [12a]: expected mac=501, got '$("$CMAC_BIN")'" >&2
  exit 1
fi
CMAC_STAMPS="$(find "${CACHE_CMAC}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$CMAC_STAMPS" -ne 0 ]]; then
  echo "FAIL [12b]: computed #include MACRO unexpectedly wrote ${CMAC_STAMPS} stamp(s)!" >&2
  exit 1
fi
cat > "${CMAC_APP}/csrc/dyn.h" <<'EOF'
#define DYN_VAL 502
EOF
XDG_CACHE_HOME="$CACHE_CMAC" measure_cmd "$CMAC_APP" "$KOVA_PROVED" build --release
if [[ "$("$CMAC_BIN")" != "mac=502" ]]; then
  echo "FAIL [12c]: computed #include MACRO returned STALE binary ('$("$CMAC_BIN")')!" >&2
  exit 1
fi
echo "PASS [12]: computed #include MACRO failed closed (0 stamps, 501->502 rebuilt cleanly)"

# ==============================================================================
# 13. R1-04: Optional header appearing/disappearing in higher-priority dir
# ==============================================================================
echo "=== 13. R1-04: Negative header presence / search-path shadowing ==="
SHAD_APP="${TMPD}/shad_app"
CACHE_SHAD="${TMPD}/cache_shad"
INC_HI="${TMPD}/inc_hi"
INC_LO="${TMPD}/inc_lo"
OUT_SHAD_CLEAN="${TMPD}/out_shad_clean"
mkdir -p "${SHAD_APP}/src" "${SHAD_APP}/csrc" "${CACHE_SHAD}" "${INC_HI}" "${INC_LO}" "${OUT_SHAD_CLEAN}"

cat > "${SHAD_APP}/kova.toml" <<'EOF'
name = "shad_app"
version = "0.1.0"

[c]
sources = ["csrc/use.c"]
EOF
cat > "${SHAD_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t shad_values(void);
EOF
cat > "${INC_LO}/qopt.h" <<'EOF'
#define QOPT_VAL 10
EOF
cat > "${INC_LO}/aopt.h" <<'EOF'
#define AOPT_VAL 100
EOF
cat > "${SHAD_APP}/csrc/use.c" <<'EOF'
#include "qopt.h"
#include <aopt.h>
#include <stdint.h>
int32_t shad_values(void) { return QOPT_VAL + AOPT_VAL; }
EOF
cat > "${SHAD_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn read_shad() i32 {
    return c::shad_values()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_shad()
    try stdout::print("shad=${v}\n", io)
}
EOF

SHAD_BIN="${SHAD_APP}/kova-out/release/shad_app"
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release
SHAD_INO1="$(file_inode "$SHAD_BIN")"
if [[ "$("$SHAD_BIN")" != "shad=110" ]]; then
  echo "FAIL [13a]: expected shad=110, got '$("$SHAD_BIN")'" >&2
  exit 1
fi
# Warm no-op hit before shadowing
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$SHAD_BIN")" != "$SHAD_INO1" || "$LAST_RSS_BYTES" -gt $((14 * 1024 * 1024)) ]]; then
  echo "FAIL [13b]: warm build did not hit noop-rel-v3 fast-path (rss=${LAST_RSS_BYTES})" >&2
  exit 1
fi
# Create shadowing angled header in higher-priority CPATH dir (INC_HI)
cat > "${INC_HI}/aopt.h" <<'EOF'
#define AOPT_VAL 200
EOF
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_SHAD_CLEAN"
if [[ "$("$SHAD_BIN")" != "shad=210" || "$("$SHAD_BIN")" != "$("${OUT_SHAD_CLEAN}/shad_app")" ]]; then
  echo "FAIL [13c]: higher-priority CPATH shadowing header returned stale binary ('$("$SHAD_BIN")' vs '$("${OUT_SHAD_CLEAN}/shad_app")')!" >&2
  exit 1
fi
# Also create shadowing quoted header in cur_dir (csrc/qopt.h shadowing pkg_dir/qopt.h)
cat > "${SHAD_APP}/csrc/qopt.h" <<'EOF'
#define QOPT_VAL 30
EOF
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_SHAD_CLEAN"
if [[ "$("$SHAD_BIN")" != "shad=230" || "$("$SHAD_BIN")" != "$("${OUT_SHAD_CLEAN}/shad_app")" ]]; then
  echo "FAIL [13d]: cur_dir quoted shadowing header returned stale binary ('$("$SHAD_BIN")')!" >&2
  exit 1
fi
# Delete BOTH shadowing headers -> MUST invalidate back to 110!
rm -f "${INC_HI}/aopt.h" "${SHAD_APP}/csrc/qopt.h"
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_SHAD" CPATH="${INC_HI}:${INC_LO}" measure_cmd "$SHAD_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_SHAD_CLEAN"
if [[ "$("$SHAD_BIN")" != "shad=110" || "$("$SHAD_BIN")" != "$("${OUT_SHAD_CLEAN}/shad_app")" ]]; then
  echo "FAIL [13e]: deleting shadowing headers returned stale binary ('$("$SHAD_BIN")')!" >&2
  exit 1
fi
echo "PASS [13]: R1-04 negative lookup sealing (appear & disappear in CPATH and cur_dir) matches clean build"

# ==============================================================================
# 14. R2-01: Per-language C_INCLUDE_PATH vs OBJC_INCLUDE_PATH isolation
# ==============================================================================
echo "=== 14. R2-01: Per-language C_INCLUDE_PATH vs OBJC_INCLUDE_PATH ==="
LANG_APP="${TMPD}/lang_inc_app"
CACHE_LANG="${TMPD}/cache_lang"
C_ONLY_INC="${TMPD}/c_only_inc"
OBJC_ONLY_INC="${TMPD}/objc_only_inc"
OUT_LANG_CLEAN="${TMPD}/out_lang_clean"
mkdir -p "${LANG_APP}/src" "${LANG_APP}/native" "${CACHE_LANG}" "${C_ONLY_INC}" "${OBJC_ONLY_INC}" "${OUT_LANG_CLEAN}"

cat > "${C_ONLY_INC}/lang_shared.h" <<'EOF'
#define LANG_SHARED_VAL 100
EOF
cat > "${OBJC_ONLY_INC}/lang_shared.h" <<'EOF'
#define LANG_SHARED_VAL 200
EOF
cat > "${LANG_APP}/kova.toml" <<'EOF'
name = "lang_inc_app"
version = "0.1.0"

[c]
sources = ["native/c_side.c", "native/m_side.m"]
frameworks = ["Foundation"]
EOF
cat > "${LANG_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t read_c_side(void);
int32_t read_m_side(void);
EOF
cat > "${LANG_APP}/native/c_side.c" <<'EOF'
#include <lang_shared.h>
#include <stdint.h>
int32_t read_c_side(void) { return LANG_SHARED_VAL; }
EOF
cat > "${LANG_APP}/native/m_side.m" <<'EOF'
#import <Foundation/Foundation.h>
#import <lang_shared.h>
#include <stdint.h>
int32_t read_m_side(void) {
    @autoreleasepool {
        return [@(LANG_SHARED_VAL) intValue];
    }
}
EOF
cat > "${LANG_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn call_both(c_out: mut i32, m_out: mut i32) {
    c_out.* = c::read_c_side()
    m_out.* = c::read_m_side()
}

fn main(io: std::Io) !std::IoError {
    var cv: i32 = 0
    var mv: i32 = 0
    call_both(mut cv, mut mv)
    try stdout::print("c=${cv} m=${mv}\n", io)
}
EOF

LANG_BIN="${LANG_APP}/kova-out/release/lang_inc_app"
XDG_CACHE_HOME="$CACHE_LANG" C_INCLUDE_PATH="$C_ONLY_INC" OBJC_INCLUDE_PATH="$OBJC_ONLY_INC" \
  measure_cmd "$LANG_APP" "$KOVA_PROVED" build --release
LANG_INO1="$(file_inode "$LANG_BIN")"
if [[ "$("$LANG_BIN")" != "c=100 m=200" ]]; then
  echo "FAIL [14a]: expected 'c=100 m=200', got '$("$LANG_BIN")'" >&2
  exit 1
fi
# Warm hit
XDG_CACHE_HOME="$CACHE_LANG" C_INCLUDE_PATH="$C_ONLY_INC" OBJC_INCLUDE_PATH="$OBJC_ONLY_INC" \
  measure_cmd "$LANG_APP" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$LANG_BIN")" != "$LANG_INO1" || "$LAST_RSS_BYTES" -gt $((14 * 1024 * 1024)) ]]; then
  echo "FAIL [14b]: warm mixed C/ObjC build did not hit fast-path (rss=${LAST_RSS_BYTES})" >&2
  exit 1
fi
# Edit ONLY OBJC_INCLUDE_PATH/lang_shared.h (200 -> 777) while C_INCLUDE_PATH/lang_shared.h stays 100!
cat > "${OBJC_ONLY_INC}/lang_shared.h" <<'EOF'
#define LANG_SHARED_VAL 777
EOF
XDG_CACHE_HOME="$CACHE_LANG" C_INCLUDE_PATH="$C_ONLY_INC" OBJC_INCLUDE_PATH="$OBJC_ONLY_INC" \
  measure_cmd "$LANG_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_LANG" C_INCLUDE_PATH="$C_ONLY_INC" OBJC_INCLUDE_PATH="$OBJC_ONLY_INC" \
  measure_cmd "$LANG_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_LANG_CLEAN"
if [[ "$("$LANG_BIN")" != "c=100 m=777" || "$("$LANG_BIN")" != "$("${OUT_LANG_CLEAN}/lang_inc_app")" ]]; then
  echo "FAIL [14c]: editing OBJC_INCLUDE_PATH header returned stale output ('$("$LANG_BIN")' vs '$("${OUT_LANG_CLEAN}/lang_inc_app")')!" >&2
  exit 1
fi
# Edit ONLY C_INCLUDE_PATH/lang_shared.h (100 -> 555)
cat > "${C_ONLY_INC}/lang_shared.h" <<'EOF'
#define LANG_SHARED_VAL 555
EOF
XDG_CACHE_HOME="$CACHE_LANG" C_INCLUDE_PATH="$C_ONLY_INC" OBJC_INCLUDE_PATH="$OBJC_ONLY_INC" \
  measure_cmd "$LANG_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_LANG" C_INCLUDE_PATH="$C_ONLY_INC" OBJC_INCLUDE_PATH="$OBJC_ONLY_INC" \
  measure_cmd "$LANG_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_LANG_CLEAN"
if [[ "$("$LANG_BIN")" != "c=555 m=777" || "$("$LANG_BIN")" != "$("${OUT_LANG_CLEAN}/lang_inc_app")" ]]; then
  echo "FAIL [14d]: editing C_INCLUDE_PATH header returned stale output ('$("$LANG_BIN")')!" >&2
  exit 1
fi
echo "PASS [14]: R2-01 per-language C_INCLUDE_PATH vs OBJC_INCLUDE_PATH isolation verified"

# ==============================================================================
# 15. R2 Supplemental: Alternative directive spellings + __has_include + digraph
# ==============================================================================
echo "=== 15. R2 Supplemental: #  import / line-spliced directives / __has_include ==="
ALT_APP="${TMPD}/alt_dir_app"
CACHE_ALT="${TMPD}/cache_alt"
mkdir -p "${ALT_APP}/src" "${ALT_APP}/objc" "${CACHE_ALT}"
cat > "${ALT_APP}/kova.toml" <<'EOF'
name = "alt_dir_app"
version = "0.1.0"

[c]
sources = ["objc/alt.m"]
frameworks = ["Foundation"]
EOF
cat > "${ALT_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t alt_sum(void);
EOF
cat > "${ALT_APP}/objc/a1.h" <<'EOF'
#define A1_V 1
EOF
cat > "${ALT_APP}/objc/a2.h" <<'EOF'
#define A2_V 2
EOF
cat > "${ALT_APP}/objc/a3.h" <<'EOF'
#define A3_V 4
EOF
printf '#   import   "a1.h"\n#\t/* comment */ include "a2.h"\n#imp\\\nort "a3.h"\n#import <Foundation/Foundation.h>\n#include <stdint.h>\nint32_t alt_sum(void) { return A1_V + A2_V + A3_V; }\n' > "${ALT_APP}/objc/alt.m"
cat > "${ALT_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(thread_bound)
fn read_alt() i32 {
    return c::alt_sum()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_alt()
    try stdout::print("alt=${v}\n", io)
}
EOF
ALT_BIN="${ALT_APP}/kova-out/release/alt_dir_app"
XDG_CACHE_HOME="$CACHE_ALT" measure_cmd "$ALT_APP" "$KOVA_PROVED" build --release
ALT_INO1="$(file_inode "$ALT_BIN")"
if [[ "$("$ALT_BIN")" != "alt=7" ]]; then
  echo "FAIL [15a]: expected alt=7, got '$("$ALT_BIN")'" >&2
  exit 1
fi
XDG_CACHE_HOME="$CACHE_ALT" measure_cmd "$ALT_APP" "$KOVA_PROVED" build --release
if [[ "$(file_inode "$ALT_BIN")" != "$ALT_INO1" ]]; then
  echo "FAIL [15b]: warm build with #  import / line-spliced #import did not hit fast-path!" >&2
  exit 1
fi
cat > "${ALT_APP}/objc/a1.h" <<'EOF'
#define A1_V 10
EOF
XDG_CACHE_HOME="$CACHE_ALT" measure_cmd "$ALT_APP" "$KOVA_PROVED" build --release
if [[ "$("$ALT_BIN")" != "alt=16" ]]; then
  echo "FAIL [15c]: editing a1.h (via #   import) returned stale binary ('$("$ALT_BIN")')!" >&2
  exit 1
fi
cat > "${ALT_APP}/objc/a3.h" <<'EOF'
#define A3_V 40
EOF
XDG_CACHE_HOME="$CACHE_ALT" measure_cmd "$ALT_APP" "$KOVA_PROVED" build --release
if [[ "$("$ALT_BIN")" != "alt=52" ]]; then
  echo "FAIL [15d]: editing a3.h (via line-spliced #imp\\nort) returned stale binary ('$("$ALT_BIN")')!" >&2
  exit 1
fi

# 15e. Direct __has_include MUST fail closed (0 stamps) and react immediately to file appear/disappear
HI_APP="${TMPD}/has_inc_app"
CACHE_HI="${TMPD}/cache_hi"
OUT_HI_CLEAN="${TMPD}/out_hi_clean"
mkdir -p "${HI_APP}/src" "${HI_APP}/csrc" "${CACHE_HI}" "${OUT_HI_CLEAN}"
cat > "${HI_APP}/kova.toml" <<'EOF'
name = "has_inc_app"
version = "0.1.0"

[c]
sources = ["csrc/hi.c"]
EOF
cat > "${HI_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t hi_val(void);
EOF
cat > "${HI_APP}/csrc/hi.c" <<'EOF'
#include <stdint.h>
#if __has_include("maybe_opt.h")
#include "maybe_opt.h"
#else
#define MAYBE_VAL 11
#endif
int32_t hi_val(void) { return MAYBE_VAL; }
EOF
cat > "${HI_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn read_hi() i32 {
    return c::hi_val()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_hi()
    try stdout::print("hi=${v}\n", io)
}
EOF
HI_BIN="${HI_APP}/kova-out/release/has_inc_app"
XDG_CACHE_HOME="$CACHE_HI" measure_cmd "$HI_APP" "$KOVA_PROVED" build --release
if [[ "$("$HI_BIN")" != "hi=11" ]]; then
  echo "FAIL [15e]: expected hi=11, got '$("$HI_BIN")'" >&2
  exit 1
fi
HI_STAMPS="$(find "${CACHE_HI}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$HI_STAMPS" -ne 0 ]]; then
  echo "FAIL [15f]: direct __has_include unexpectedly wrote ${HI_STAMPS} stamp(s)!" >&2
  exit 1
fi
cat > "${HI_APP}/csrc/maybe_opt.h" <<'EOF'
#define MAYBE_VAL 22
EOF
XDG_CACHE_HOME="$CACHE_HI" measure_cmd "$HI_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_HI" measure_cmd "$HI_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_HI_CLEAN"
if [[ "$("$HI_BIN")" != "hi=22" || "$("$HI_BIN")" != "$("${OUT_HI_CLEAN}/has_inc_app")" ]]; then
  echo "FAIL [15g]: __has_include appearing header returned stale output ('$("$HI_BIN")')!" >&2
  exit 1
fi
rm -f "${HI_APP}/csrc/maybe_opt.h"
XDG_CACHE_HOME="$CACHE_HI" measure_cmd "$HI_APP" "$KOVA_PROVED" build --release
if [[ "$("$HI_BIN")" != "hi=11" ]]; then
  echo "FAIL [15h]: __has_include disappearing header returned stale output ('$("$HI_BIN")')!" >&2
  exit 1
fi

# 15i. Digraph %:include MUST fail closed (0 stamps) and never serve stale
DG_APP="${TMPD}/digraph_app"
CACHE_DG="${TMPD}/cache_dg"
mkdir -p "${DG_APP}/src" "${DG_APP}/csrc" "${CACHE_DG}"
cat > "${DG_APP}/kova.toml" <<'EOF'
name = "digraph_app"
version = "0.1.0"

[c]
sources = ["csrc/dg.c"]
EOF
cat > "${DG_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t dg_val(void);
EOF
cat > "${DG_APP}/csrc/dg_hdr.h" <<'EOF'
#define DG_NUM 61
EOF
cat > "${DG_APP}/csrc/dg.c" <<'EOF'
#include <stdint.h>
%:include "dg_hdr.h"
int32_t dg_val(void) { return DG_NUM; }
EOF
cat > "${DG_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn read_dg() i32 {
    return c::dg_val()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_dg()
    try stdout::print("dg=${v}\n", io)
}
EOF
DG_BIN="${DG_APP}/kova-out/release/digraph_app"
XDG_CACHE_HOME="$CACHE_DG" measure_cmd "$DG_APP" "$KOVA_PROVED" build --release
if [[ "$("$DG_BIN")" != "dg=61" ]]; then
  echo "FAIL [15i]: expected dg=61, got '$("$DG_BIN")'" >&2
  exit 1
fi
DG_STAMPS="$(find "${CACHE_DG}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$DG_STAMPS" -ne 0 ]]; then
  echo "FAIL [15j]: digraph %:include unexpectedly wrote ${DG_STAMPS} stamp(s)!" >&2
  exit 1
fi
cat > "${DG_APP}/csrc/dg_hdr.h" <<'EOF'
#define DG_NUM 62
EOF
XDG_CACHE_HOME="$CACHE_DG" measure_cmd "$DG_APP" "$KOVA_PROVED" build --release
if [[ "$("$DG_BIN")" != "dg=62" ]]; then
  echo "FAIL [15k]: digraph %:include returned stale output ('$("$DG_BIN")')!" >&2
  exit 1
fi
echo "PASS [15]: #  import, line-spliced #import, direct __has_include, and digraph %:include verified"

# ==============================================================================
# 16. R2 Supplemental: __TIMESTAMP__ mtime changes & __DATE__/__TIME__ fail-closed
# ==============================================================================
echo "=== 16. R2 Supplemental: __TIMESTAMP__ mtime invalidation & __DATE__/__TIME__ ==="
TS_APP="${TMPD}/ts_app"
CACHE_TS="${TMPD}/cache_ts"
OUT_TS_CLEAN="${TMPD}/out_ts_clean"
mkdir -p "${TS_APP}/src" "${TS_APP}/csrc" "${CACHE_TS}" "${OUT_TS_CLEAN}"
cat > "${TS_APP}/kova.toml" <<'EOF'
name = "ts_app"
version = "0.1.0"

[c]
sources = ["csrc/ts.c"]
EOF
cat > "${TS_APP}/c.h" <<'EOF'
#include <stddef.h>
#include <stdint.h>
int32_t read_ts(uint8_t *buf, size_t cap);
EOF
cat > "${TS_APP}/csrc/ts.c" <<'EOF'
#include <stddef.h>
#include <stdint.h>
#include <string.h>
int32_t read_ts(uint8_t *buf, size_t cap) {
    const char *s = __TIMESTAMP__;
    size_t n = strlen(s);
    if (n >= cap) n = cap - 1;
    memcpy(buf, s, n);
    buf[n] = '\0';
    return (int32_t)n;
}
EOF
cat > "${TS_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn get_ts() String {
    var buf = [128]u8.filled(0)
    let n: i32 = c::read_ts(mut buf[0..], buf.len())
    return String.over(buf[0..<usize(n)]).clone()
}

fn main(io: std::Io) !std::IoError {
    let s: String = get_ts()
    try stdout::print("ts=${s}\n", io)
}
EOF
TS_BIN="${TS_APP}/kova-out/release/ts_app"
touch -t 202401020304.05 "${TS_APP}/csrc/ts.c"
XDG_CACHE_HOME="$CACHE_TS" measure_cmd "$TS_APP" "$KOVA_PROVED" build --release
TS_OUT1="$("$TS_BIN")"
TS_STAMPS="$(find "${CACHE_TS}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$TS_STAMPS" -ne 0 ]]; then
  echo "FAIL [16a]: __TIMESTAMP__ unexpectedly wrote ${TS_STAMPS} stamp(s)!" >&2
  exit 1
fi
# Change ONLY mtime (bytes identical) -> MUST match clean build with new timestamp!
touch -t 202506070809.10 "${TS_APP}/csrc/ts.c"
XDG_CACHE_HOME="$CACHE_TS" measure_cmd "$TS_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_TS" measure_cmd "$TS_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_TS_CLEAN"
TS_OUT2="$("$TS_BIN")"
TS_CLEAN2="$("${OUT_TS_CLEAN}/ts_app")"
if [[ "$TS_OUT2" == "$TS_OUT1" || "$TS_OUT2" != "$TS_CLEAN2" ]]; then
  echo "FAIL [16b]: __TIMESTAMP__ mtime change mismatch (out1='${TS_OUT1}', out2='${TS_OUT2}', clean='${TS_CLEAN2}')" >&2
  exit 1
fi

# 16c. Even token-pasted CAT(__TIME, STAMP__) invalidates on mtime touch via mtime-in-fingerprint!
cat > "${TS_APP}/csrc/ts.c" <<'EOF'
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define PASTE2(a, b) a##b
#define PASTE(a, b) PASTE2(a, b)
int32_t read_ts(uint8_t *buf, size_t cap) {
    const char *s = PASTE(__TIME, STAMP__);
    size_t n = strlen(s);
    if (n >= cap) n = cap - 1;
    memcpy(buf, s, n);
    buf[n] = '\0';
    return (int32_t)n;
}
EOF
touch -t 202402030405.06 "${TS_APP}/csrc/ts.c"
XDG_CACHE_HOME="$CACHE_TS" measure_cmd "$TS_APP" "$KOVA_PROVED" build --release
TS_PASTE1="$("$TS_BIN")"
touch -t 202511121314.15 "${TS_APP}/csrc/ts.c"
XDG_CACHE_HOME="$CACHE_TS" measure_cmd "$TS_APP" "$KOVA_PROVED" build --release
XDG_CACHE_HOME="$CACHE_TS" measure_cmd "$TS_APP" "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_TS_CLEAN"
TS_PASTE2="$("$TS_BIN")"
TS_PASTE_CLEAN2="$("${OUT_TS_CLEAN}/ts_app")"
if [[ "$TS_PASTE2" == "$TS_PASTE1" || "$TS_PASTE2" != "$TS_PASTE_CLEAN2" ]]; then
  echo "FAIL [16c]: token-pasted __TIMESTAMP__ mtime change mismatch (p1='${TS_PASTE1}', p2='${TS_PASTE2}', clean='${TS_PASTE_CLEAN2}')" >&2
  exit 1
fi

# 16d. __DATE__ and __TIME__ MUST fail closed (0 stamps)
DT_APP="${TMPD}/dt_app"
CACHE_DT="${TMPD}/cache_dt"
mkdir -p "${DT_APP}/src" "${DT_APP}/csrc" "${CACHE_DT}"
cat > "${DT_APP}/kova.toml" <<'EOF'
name = "dt_app"
version = "0.1.0"

[c]
sources = ["csrc/dt.c"]
EOF
cat > "${DT_APP}/c.h" <<'EOF'
#include <stdint.h>
int32_t dt_len(void);
EOF
cat > "${DT_APP}/csrc/dt.c" <<'EOF'
#include <stdint.h>
#include <string.h>
int32_t dt_len(void) { return (int32_t)(strlen(__DATE__) + strlen(__TIME__)); }
EOF
cat > "${DT_APP}/src/main.kova" <<'EOF'
import c
import std
import std::stdout

#c(never_blocks)
fn read_dt() i32 {
    return c::dt_len()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_dt()
    try stdout::print("dt=${v}\n", io)
}
EOF
XDG_CACHE_HOME="$CACHE_DT" measure_cmd "$DT_APP" "$KOVA_PROVED" build --release
DT_STAMPS="$(find "${CACHE_DT}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$DT_STAMPS" -ne 0 ]]; then
  echo "FAIL [16d]: __DATE__/__TIME__ unexpectedly wrote ${DT_STAMPS} stamp(s)!" >&2
  exit 1
fi
echo "PASS [16]: __TIMESTAMP__ (direct & token-pasted) mtime invalidation and __DATE__/__TIME__ fail-closed verified"

echo "=== ALL 16 ADVERSARIAL NO-OP RELEASE CACHE (v3) REGRESSION TESTS PASSED ==="
