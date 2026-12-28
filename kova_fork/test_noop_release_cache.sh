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
#   9. Editing a .h header included by a [c] .c or .m source NEVER returns a
#      stale C/ObjC binary.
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

STAMP_COUNT="$(find "${CACHE1}/kova/noop-rel-v1" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$STAMP_COUNT" -ne 1 ]]; then
  echo "FAIL [1]: expected 1 stamp in ${CACHE1}/kova/noop-rel-v1, found ${STAMP_COUNT}" >&2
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
for sf in "${CACHE1}/kova/noop-rel-v1/"*.stamp; do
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
# 9. Editing a .h header included by a [c] .c or .m source NEVER returns stale
# ==============================================================================
echo "=== 9. C and Objective-C .h header edits never return stale binaries ==="
C_APP="${TMPD}/c_hdr_app"
CACHE_C="${TMPD}/cache_c"
mkdir -p "${C_APP}/src" "${C_APP}/csrc" "${CACHE_C}"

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
cat > "${C_APP}/csrc/val.h" <<'EOF'
#define C_MAGIC_VAL 111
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

#c(never_blocks)
fn read_magic() i32 {
    return c::get_c_magic()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_magic()
    try stdout::print("c_magic=${v}\n", io)
}
EOF

C_BIN="${C_APP}/kova-out/release/c_hdr_app"
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
if [[ "$("$C_BIN")" != "c_magic=111" ]]; then
  echo "FAIL [9a]: expected c_magic=111, got '$("$C_BIN")'" >&2
  exit 1
fi
# Second build before editing .h
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
C_STAMPS="$(find "${CACHE_C}" -type f -name '*.stamp' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$C_STAMPS" -ne 0 ]]; then
  echo "FAIL [9b]: C package unexpectedly wrote noop stamp (${C_STAMPS})!" >&2
  exit 1
fi
# Edit ONLY csrc/val.h (leaving val.c, c.h, kova.toml, main.kova untouched!)
cat > "${C_APP}/csrc/val.h" <<'EOF'
#define C_MAGIC_VAL 333
EOF
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$C_APP" "$KOVA_PROVED" build --release
if [[ "$("$C_BIN")" != "c_magic=333" ]]; then
  echo "FAIL [9c]: editing csrc/val.h returned STALE C binary ('$("$C_BIN")' != 'c_magic=333')!" >&2
  exit 1
fi

# Also test Objective-C (.m) + Foundation framework header edit
OBJC_APP="${TMPD}/objc_hdr_app"
mkdir -p "${OBJC_APP}/src" "${OBJC_APP}/objc"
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
#include "oval.h"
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
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
if [[ "$("$OBJC_BIN")" != "objc_magic=222" ]]; then
  echo "FAIL [9d]: expected objc_magic=222, got '$("$OBJC_BIN")'" >&2
  exit 1
fi
cat > "${OBJC_APP}/objc/oval.h" <<'EOF'
#define OBJC_MAGIC_VAL 444
EOF
XDG_CACHE_HOME="$CACHE_C" measure_cmd "$OBJC_APP" "$KOVA_PROVED" build --release
if [[ "$("$OBJC_BIN")" != "objc_magic=444" ]]; then
  echo "FAIL [9e]: editing objc/oval.h returned STALE ObjC binary ('$("$OBJC_BIN")' != 'objc_magic=444')!" >&2
  exit 1
fi
echo "PASS [9]: editing .h headers included by [c] .c and .m sources invalidated cleanly (111->333, 222->444)"

echo "=== ALL 9 ADVERSARIAL NO-OP RELEASE CACHE REGRESSION TESTS PASSED ==="
