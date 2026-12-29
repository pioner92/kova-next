#!/usr/bin/env bash
# Regression test for Stage 2A static-archive dead-stripping & multi-package proof certification:
#   1. Static archive (.a) built by kova_proved MUST omit N_NO_DEAD_STRIP on C exports so
#      Apple ld64 -dead_strip eliminates unreferenced exports and their transitive deps to 0 bytes.
#   2. Shared library (.dylib) built by kova_proved MUST preserve ALL C exports via
#      -Wl,-exported_symbols_list so dlopen/dlsym callers see every exported function.
#   3. Multi-package kprove-cert-v4 MUST certify transitive dependency functions (libs/*) so
#      kova_proved elides bounds/overflow guards inside imported library packages too.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT/.." && pwd)"
KPROVE="${KPROVE_BIN:-${LANG_ROOT}/kprove/kova-out/release/kprove}"
KOVA_PROVED="${ROOT}/src_work/kova-out/release/kova_proved"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

CERT="${TMPD}/bridge.kproof"
OUT_LIB="${TMPD}/bridge_out"
PROVED_LOG="${TMPD}/proved.log"

echo "=== 1. Multi-package Z3+cvc5 certification on rust_bridge/kova_ffi ==="
"$KPROVE" --package --solver=both --audit-callers --emit-proof-cert="$CERT" --summary \
  "${LANG_ROOT}/rust_bridge/kova_ffi"

CERT_FN_COUNT="$(grep -cvE '^(kprove-cert-v4|@meta|@dep|#|$)' "$CERT")"
DEP_CERT_COUNT="$(grep -c '/libs/' "$CERT" || true)"
echo "Certified functions in bridge.kproof: total=${CERT_FN_COUNT} (in libs/*: ${DEP_CERT_COUNT})"
if (( DEP_CERT_COUNT < 10 )); then
  echo "FAIL: expected multi-package cert to certify >= 10 functions in libs/*, got ${DEP_CERT_COUNT}" >&2
  exit 1
fi
if ! grep -Fq 'model_names.kova	contains_model_ascii' "$CERT"; then
  echo "FAIL: expected libs/text_scan/src/model_names.kova::contains_model_ascii in cert" >&2
  exit 1
fi

echo "=== 2. Building rust_bridge/kova_ffi with kova_proved + multi-package cert ==="
KOVA_PROVED_CERT="$CERT" KOVA_PROVED_LOG=1 \
  "$KOVA_PROVED" build --release --no-cache --out-dir="$OUT_LIB" "${LANG_ROOT}/rust_bridge/kova_ffi" \
  2>"$PROVED_LOG"

VERIFIED_CNT="$(grep -c 'kova-proved: verified cert for ' "$PROVED_LOG" || true)"
STALE_CNT="$(grep -cE 'STALE|MEMBERSHIP MISMATCH|rejecting cert' "$PROVED_LOG" || true)"
echo "kova_proved: verified=${VERIFIED_CNT} rejected_or_stale=${STALE_CNT}"
if (( VERIFIED_CNT < 100 || STALE_CNT != 0 )); then
  echo "FAIL: expected verified >= 100 and rejected_or_stale == 0" >&2
  cat "$PROVED_LOG" >&2
  exit 1
fi

LIB_A="${OUT_LIB}/libaq_bridge.a"
LIB_DYLIB="${OUT_LIB}/libaq_bridge.dylib"

echo "=== 3. Verify static archive (.a) omits N_NO_DEAD_STRIP on C exports ==="
LIB_A_NM_FILE="${TMPD}/lib_a_nm.txt"
if ! nm -m "$LIB_A" > "$LIB_A_NM_FILE"; then
  echo "FAIL: nm -m failed on ${LIB_A}" >&2
  exit 1
fi
if [[ ! -s "$LIB_A_NM_FILE" ]]; then
  echo "FAIL: nm -m produced empty output on ${LIB_A}" >&2
  exit 1
fi
if grep -Fq '[no dead strip] _aq_bridge_' "$LIB_A_NM_FILE"; then
  echo "FAIL: libaq_bridge.a still marks _aq_bridge_* with [no dead strip]!" >&2
  grep -F '[no dead strip]' "$LIB_A_NM_FILE" | head -n 10 >&2
  exit 1
fi
echo "PASS: libaq_bridge.a exports omit N_NO_DEAD_STRIP"

echo "=== 4. Verify ld64 -dead_strip eliminates unused exports & libs/* to zero ==="
EXPECTED_ABI="$(sed -nE 's/^export c const AQ_BRIDGE_ABI_VERSION: u32 = ([0-9]+).*/\1/p' "${LANG_ROOT}/rust_bridge/kova_ffi/src/bridge.kova" | head -n 1)"
if [[ -z "$EXPECTED_ABI" ]]; then
  echo "FAIL: could not parse AQ_BRIDGE_ABI_VERSION from bridge.kova" >&2
  exit 1
fi
cat > "${TMPD}/probe.c" <<EOF
extern unsigned int aq_bridge_abi_version(void);
int main(void) {
    return (int)aq_bridge_abi_version() - ${EXPECTED_ABI};
}
EOF
clang -O2 -Wl,-dead_strip "${TMPD}/probe.c" "$LIB_A" -o "${TMPD}/probe_strip"
"${TMPD}/probe_strip"
PROBE_SYMS="$(nm "${TMPD}/probe_strip")"
for forbidden in looks_like_secret civil_from_days canonicalize_decimal_lexeme_bytes is_about_model_ascii check_engine_middleware validate_git_branch_name_bytes extract_cookie_value_span github_repository_lower_into normalize_live_status_ascii_into bfs_reach_csr slugify_ascii_key_into utf16_byte_offset parse_prompt_category classify_setting_key; do
  if printf '%s\n' "$PROBE_SYMS" | grep -Fq "$forbidden"; then
    echo "FAIL: dead-stripped binary still contains unreferenced symbol: ${forbidden}" >&2
    exit 1
  fi
done
PROBE_SIZE="$(stat -f%z "${TMPD}/probe_strip")"
PROBE_TEXT="$(size "${TMPD}/probe_strip" | awk 'NR==2{print $1}')"
echo "PASS: dead-stripped C binary calling only aq_bridge_abi_version(): file=${PROBE_SIZE} B, __TEXT=${PROBE_TEXT} B (0 unused libs/*)"

echo "=== 5. Verify shared library (.dylib) retains ALL C exports for dlopen/dlsym ==="
EXPECTED_EXPORTS="$(grep -c '^export c fn ' "${LANG_ROOT}/rust_bridge/kova_ffi/src/bridge.kova")"
DYLIB_NM_FILE="${TMPD}/dylib_nm.txt"
if ! nm -gU "$LIB_DYLIB" > "$DYLIB_NM_FILE"; then
  echo "FAIL: nm -gU failed on ${LIB_DYLIB}" >&2
  exit 1
fi
DYLIB_EXPORTS="$(grep -c ' T _aq_bridge_' "$DYLIB_NM_FILE" || true)"
echo "libaq_bridge.dylib exported _aq_bridge_* symbols: ${DYLIB_EXPORTS} (expected ${EXPECTED_EXPORTS})"
if [[ "$DYLIB_EXPORTS" != "$EXPECTED_EXPORTS" ]]; then
  echo "FAIL: libaq_bridge.dylib export count mismatch (got ${DYLIB_EXPORTS}, expected ${EXPECTED_EXPORTS})" >&2
  exit 1
fi
echo "PASS: libaq_bridge.dylib retains all ${DYLIB_EXPORTS}/${EXPECTED_EXPORTS} _aq_bridge_* exports"

echo "=== 6. Verify ARM64 NEON cmeq.16b + shrn.8b and zero panic traps in text_scan::contains_model_ascii ==="
otool -tV "$LIB_A" > "${TMPD}/disasm.txt"
DISASM="$(awk '/_text_scan::contains_model_ascii:/{p=1; next} p && /^_/{exit} p{print}' "${TMPD}/disasm.txt")"
if ! printf '%s\n' "$DISASM" | grep -Fq 'cmeq.16b' || ! printf '%s\n' "$DISASM" | grep -Fq 'shrn.8b'; then
  echo "FAIL: expected ARM64 NEON cmeq.16b + shrn.8b in _text_scan::contains_model_ascii:" >&2
  printf '%s\n' "$DISASM" | head -n 60 >&2
  exit 1
fi
BRK_CNT="$(printf '%s\n' "$DISASM" | grep -c 'brk' || true)"
INST_CNT="$(printf '%s\n' "$DISASM" | grep -c '^0000' || true)"
echo "text_scan::contains_model_ascii: ${INST_CNT} ARM64 insts, NEON cmeq.16b+shrn.8b present, panic brk traps=${BRK_CNT}"
if (( BRK_CNT != 0 )); then
  echo "FAIL: expected 0 panic brk traps in certified _text_scan::contains_model_ascii, got ${BRK_CNT}" >&2
  printf '%s\n' "$DISASM" >&2
  exit 1
fi
echo "=== ALL STATIC DEAD-STRIP, MULTI-PACKAGE CERT & NEON TESTS PASSED ==="
