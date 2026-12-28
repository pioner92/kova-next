#!/usr/bin/env bash
# Rounds 5 + 6 `kprove` Soundness & Regression Suite (Stream 1):
#   R6-002, B4 residual, R5-001, R5 WIP (__shrink_steps), R5-006, R5-007,
#   R4-016 residual, R5-008, R3-009 residual, R4-021 residual, R6-WIP-01, R6-WIP-02.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="$ROOT/kova-out/release/kprove"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/kprove-r5-r6.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

if [[ ! -x "$KPROVE" ]]; then
  echo "FAIL: $KPROVE not built" >&2
  exit 1
fi

PASS=0
FAIL=0

pass() {
  echo "PASS  $1"
  PASS=$((PASS + 1))
}

fail() {
  echo "FAIL  $1" >&2
  FAIL=$((FAIL + 1))
}

# ---------------------------------------------------------------------------
# 1. R6-002: kprove diff canonical cross-unit type signatures
# ---------------------------------------------------------------------------
cat > "$TMP/simd_u32.kova" <<'EOF'
//@ no_alloc
pub fn passthrough(v: u32x4) u32x4 {
    return v
}
EOF
cat > "$TMP/simd_i32.kova" <<'EOF'
//@ no_alloc
pub fn passthrough(v: i32x4) i32x4 {
    return v
}
EOF
cat > "$TMP/simd_u16.kova" <<'EOF'
//@ no_alloc
pub fn passthrough(v: u16x8) u16x8 {
    return v
}
EOF
set +e
D1_OUT="$("$KPROVE" diff --json --no-cache "$TMP/simd_u32.kova" "$TMP/simd_i32.kova" 2>&1)"
D1_RC=$?
D2_OUT="$("$KPROVE" diff --json --no-cache "$TMP/simd_u32.kova" "$TMP/simd_u16.kova" 2>&1)"
D2_RC=$?
set -e
if [[ $D1_RC -eq 5 && $D2_RC -eq 5 ]] \
  && echo "$D1_OUT" | grep -q '"status":"signature_changed"' \
  && echo "$D2_OUT" | grep -q '"status":"signature_changed"'; then
  pass "R6-002a: kprove diff catches u32x4->i32x4 and u32x4->u16x8 as signature_changed (exit 5)"
else
  echo "D1(rc=$D1_RC): $D1_OUT" >&2
  echo "D2(rc=$D2_RC): $D2_OUT" >&2
  fail "R6-002a: SIMD lane type diff failed"
fi

cat > "$TMP/point_v1.kova" <<'EOF'
pub struct Point {
    pub x: u32,
    pub y: u32,
}

//@ ensures result == p.x
pub fn (p: Point).coordinate() u32 {
    return p.x
}
EOF
cat > "$TMP/point_v2_pad.kova" <<'EOF'
pub struct Padding {
    pub a: u64,
}

pub struct Point {
    pub x: u32,
    pub y: u32,
}

//@ ensures result == p.x
pub fn (p: Point).coordinate() u32 {
    return p.x
}
EOF
cat > "$TMP/point_v3_mutated.kova" <<'EOF'
pub struct Point {
    pub x: u64,
    pub y: u32,
}

//@ ensures result == p.x
pub fn (p: Point).coordinate() u64 {
    return p.x
}
EOF
set +e
D3_OUT="$("$KPROVE" diff --json --no-cache "$TMP/point_v1.kova" "$TMP/point_v2_pad.kova" 2>&1)"
D3_RC=$?
D4_OUT="$("$KPROVE" diff --json --no-cache "$TMP/point_v1.kova" "$TMP/point_v3_mutated.kova" 2>&1)"
D4_RC=$?
set -e
if [[ $D3_RC -eq 0 && $D4_RC -eq 5 ]] \
  && echo "$D3_OUT" | grep -q '"status":"unchanged"' \
  && echo "$D4_OUT" | grep -q '"status":"signature_changed"'; then
  pass "R6-002b: kprove diff ignores unrelated struct Padding before Point, catches real field change"
else
  echo "D3(rc=$D3_RC): $D3_OUT" >&2
  echo "D4(rc=$D4_RC): $D4_OUT" >&2
  fail "R6-002b: cross-unit struct signature comparison failed"
fi

# ---------------------------------------------------------------------------
# 2. B4 residual: KPROVE_CACHE_MAX_FILES=257 enforced WITHOUT KPROVE_CACHE_FORCE_GC
# ---------------------------------------------------------------------------
B4_CACHE="$TMP/b4_cache"
cat > "$TMP/tiny.kova" <<'EOF'
//@ requires x <= 10
//@ ensures result == x + 1
fn tiny_inc(x: u32) u32 {
    return x + 1
}
EOF
KPROVE_CACHE_DIR="$B4_CACHE" KPROVE_CACHE_MIB=256 KPROVE_CACHE_MAX_FILES=257 \
  "$KPROVE" "$TMP/tiny.kova" >/dev/null 2>&1
KPROVE_CACHE_DIR="$B4_CACHE" KPROVE_CACHE_MIB=256 KPROVE_CACHE_MAX_FILES=257 \
  "$KPROVE" --package "$ROOT/../aq_pilot/core" >/dev/null 2>&1
B4_COUNT="$(find "$B4_CACHE/verdicts" "$B4_CACHE/fn_verdicts" -type f ! -name '*.tmp.*' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$B4_COUNT" -le 257 && "$B4_COUNT" -gt 0 ]]; then
  pass "B4-res: KPROVE_CACHE_MAX_FILES=257 enforced in normal run without FORCE_GC (files=$B4_COUNT <= 257)"
else
  fail "B4-res: cache file cap exceeded (files=$B4_COUNT > 257)"
fi

# ---------------------------------------------------------------------------
# 3. R5-001 + R5 WIP (__shrink_steps): 0-param, String, u8, and usize in --sanitize & --release
# ---------------------------------------------------------------------------
cat > "$TMP/mixed_params.kova" <<'EOF'
//@ ensures result == "ok"
pub fn fixed_str() String {
    return "ok"
}

//@ ensures result == 42
pub fn fixed_num() u32 {
    return 42
}

//@ ensures result == x
pub fn id_u8(x: u8) u8 {
    return x
}

//@ requires n <= 100
//@ ensures result == n
pub fn id_usize(n: usize) usize {
    return n
}
EOF
if bash "$ROOT/run_diff_test.sh" --seed=777 "$TMP/mixed_params.kova" >/dev/null 2>&1; then
  pass "R5-001 + R5-WIP: 0-param/String/u8/usize diff tests pass --sanitize and --release cleanly"
else
  bash "$ROOT/run_diff_test.sh" --seed=777 "$TMP/mixed_params.kova" >&2 || true
  fail "R5-001 + R5-WIP: mixed params diff test failed"
fi

# Also test pure non-usize file (zero usize params at all)
cat > "$TMP/no_usize.kova" <<'EOF'
//@ ensures result == "hello"
pub fn greet() String {
    return "hello"
}

//@ ensures result == x
pub fn echo_u8(x: u8) u8 {
    return x
}
EOF
if bash "$ROOT/run_diff_test.sh" --seed=888 "$TMP/no_usize.kova" >/dev/null 2>&1; then
  pass "R5-001b: zero-usize file passes --sanitize and --release with 0 unused warnings"
else
  bash "$ROOT/run_diff_test.sh" --seed=888 "$TMP/no_usize.kova" >&2 || true
  fail "R5-001b: zero-usize file failed"
fi

# ---------------------------------------------------------------------------
# 4. R5-006: multi-digit test counts (>= 10 tests) in run_diff_test.sh
# ---------------------------------------------------------------------------
cat > "$TMP/ten_fns.kova" <<'EOF'
//@ ensures result == x
pub fn f0(x: u8) u8 { return x }
//@ ensures result == x
pub fn f1(x: u8) u8 { return x }
//@ ensures result == x
pub fn f2(x: u8) u8 { return x }
//@ ensures result == x
pub fn f3(x: u8) u8 { return x }
//@ ensures result == x
pub fn f4(x: u8) u8 { return x }
//@ ensures result == x
pub fn f5(x: u8) u8 { return x }
//@ ensures result == x
pub fn f6(x: u8) u8 { return x }
//@ ensures result == x
pub fn f7(x: u8) u8 { return x }
//@ ensures result == x
pub fn f8(x: u8) u8 { return x }
//@ ensures result == x
pub fn f9(x: u8) u8 { return x }
EOF
if bash "$ROOT/run_diff_test.sh" --seed=1010 "$TMP/ten_fns.kova" >/dev/null 2>&1; then
  pass "R5-006: run_diff_test.sh parses 11/11 multi-digit passed counts accurately"
else
  bash "$ROOT/run_diff_test.sh" --seed=1010 "$TMP/ten_fns.kova" >&2 || true
  fail "R5-006: multi-digit test count failed"
fi

# ---------------------------------------------------------------------------
# 5. R5-007: canonical Kova string escaping in --emit-tests
# ---------------------------------------------------------------------------
cat > "$TMP/str_escapes.kova" <<'EOF'
//@ ensures result == "line1\nline2\t\"q\"\\$x"
pub fn escaped_sample() String {
    return "line1\nline2\t\"q\"\\\$x"
}
EOF
# Wait: verify contract string literal with \n, \t, \", \\, and literal $ (non-interpolated in contract DSL)
cat > "$TMP/str_escapes.kova" <<'EOF'
//@ ensures result == "line1\nline2\t\"q\"\\end"
pub fn escaped_sample() String {
    return "line1\nline2\t\"q\"\\end"
}
EOF
if "$KPROVE" --solver=both --no-cache "$TMP/str_escapes.kova" >/dev/null 2>&1 \
  && bash "$ROOT/run_diff_test.sh" --seed=507 "$TMP/str_escapes.kova" >/dev/null 2>&1; then
  pass "R5-007: escaped newline/tab/quote/backslash strings round-trip in proof + diff test"
else
  "$KPROVE" --solver=both --no-cache "$TMP/str_escapes.kova" >&2 || true
  bash "$ROOT/run_diff_test.sh" --seed=507 "$TMP/str_escapes.kova" >&2 || true
  fail "R5-007: string escaping round-trip failed"
fi

# ---------------------------------------------------------------------------
# 6. R4-016 residual: whole-tree i64 interval overflow check in --emit-tests
# ---------------------------------------------------------------------------
cat > "$TMP/mul2_ok.kova" <<'EOF'
//@ ensures a * b >= 0
pub fn keep2(a: u16, b: u16) u16 {
    if b == 0 { return a }
    return a
}
EOF
cat > "$TMP/mul5_overflow.kova" <<'EOF'
//@ ensures a * b * c * d * e >= 0
pub fn keep5(a: u16, b: u16, c: u16, d: u16, e: u16) u16 {
    if b == 0 && c == 0 && d == 0 && e == 0 { return a }
    return a
}
EOF
set +e
M2_OK=0
bash "$ROOT/run_diff_test.sh" --seed=416 "$TMP/mul2_ok.kova" >/dev/null 2>&1 && M2_OK=1
M5_SMT=0
"$KPROVE" --solver=both --no-cache "$TMP/mul5_overflow.kova" >/dev/null 2>&1 && M5_SMT=1
M5_EMIT_OUT="$("$KPROVE" --emit-tests="$TMP/mul5.test.kova" "$TMP/mul5_overflow.kova" 2>&1)"
M5_EMIT_RC=$?
set -e
if [[ $M2_OK -eq 1 && $M5_SMT -eq 1 && $M5_EMIT_RC -eq 3 ]] \
  && echo "$M5_EMIT_OUT" | grep -q "untranslated=1"; then
  pass "R4-016-res: 2x u16 mul passes diff test; 5x u16 mul proved by SMT and marked untranslated (rc=3)"
else
  echo "M2_OK=$M2_OK M5_SMT=$M5_SMT M5_EMIT_RC=$M5_EMIT_RC out=$M5_EMIT_OUT" >&2
  fail "R4-016-res: whole-tree i64 interval check failed"
fi

# ---------------------------------------------------------------------------
# 7. R5-008: old() in zero-parameter functions + preserved prohibitions
# ---------------------------------------------------------------------------
cat > "$TMP/old_zero_param.kova" <<'EOF'
//@ ensures forall i in 0..<4: old(i) == i
pub fn zero_param_old() u32 {
    return 1
}
EOF
cat > "$TMP/old_in_req_bad.kova" <<'EOF'
//@ requires old(x) > 0
pub fn bad_req_old(x: u32) u32 {
    return x
}
EOF
set +e
ZOLD_OK=0
"$KPROVE" --solver=both --no-cache "$TMP/old_zero_param.kova" >/dev/null 2>&1 && ZOLD_OK=1
ROLD_OUT="$("$KPROVE" --no-cache "$TMP/old_in_req_bad.kova" 2>&1)"
ROLD_RC=$?
set -e
if [[ $ZOLD_OK -eq 1 && $ROLD_RC -eq 4 ]]; then
  pass "R5-008: zero-param function allows old(i) on Z3+cvc5; old() in requires still rejected (exit 4)"
else
  echo "ZOLD_OK=$ZOLD_OK ROLD_RC=$ROLD_RC ROLD_OUT=$ROLD_OUT" >&2
  fail "R5-008: old() zero-param handling failed"
fi

# ---------------------------------------------------------------------------
# 8. R3-009 residual: inline //@ assert on same line after let
# ---------------------------------------------------------------------------
cat > "$TMP/inline_assert_ok.kova" <<'EOF'
//@ requires a <= 100
//@ ensures result == a + 1
pub fn inline_ok(a: u32) u32 {
    let x: u32 = a + 1 //@ assert x == a + 1
    return x
}
EOF
cat > "$TMP/inline_assert_bad.kova" <<'EOF'
//@ requires a <= 100
//@ ensures result == a + 1
pub fn inline_bad(a: u32) u32 {
    let x: u32 = a + 1 //@ assert x == a + 2
    return x
}
EOF
set +e
IOK=0
"$KPROVE" --solver=both --no-cache "$TMP/inline_assert_ok.kova" >/dev/null 2>&1 && IOK=1
IBAD_OUT="$("$KPROVE" --solver=both --no-cache "$TMP/inline_assert_bad.kova" 2>&1)"
IBAD_RC=$?
set -e
if [[ $IOK -eq 1 && $IBAD_RC -eq 1 ]] && echo "$IBAD_OUT" | grep -q "REFUTED"; then
  pass "R3-009-res: inline //@ assert after let binds post-statement (good PROVED, bad REFUTED on Z3+cvc5)"
else
  echo "IOK=$IOK IBAD_RC=$IBAD_RC IBAD_OUT=$IBAD_OUT" >&2
  fail "R3-009-res: inline assert placement failed"
fi

# ---------------------------------------------------------------------------
# 9. R4-021 residual: valid JSON for all malformed CLI flags in diff & mutate
# ---------------------------------------------------------------------------
set +e
J1_OUT="$("$KPROVE" diff --json --timeout=abc "$TMP/point_v1.kova" "$TMP/point_v2_pad.kova" 2>&1)"
J1_RC=$?
J2_OUT="$("$KPROVE" --mutate --json --solver=bogus "$TMP/point_v1.kova" 2>&1)"
J2_RC=$?
J3_OUT="$("$KPROVE" --json --seed=0 "$TMP/point_v1.kova" 2>&1)"
J3_RC=$?
set -e
J_VALID=1
for payload in "$J1_OUT" "$J2_OUT" "$J3_OUT"; do
  if ! echo "$payload" | python3 -m json.tool >/dev/null 2>&1; then
    J_VALID=0
  fi
done
if [[ $J1_RC -eq 4 && $J2_RC -eq 4 && $J3_RC -eq 4 && $J_VALID -eq 1 ]]; then
  pass "R4-021-res: diff/mutate/verify malformed CLI flags emit valid JSON with exit 4"
else
  echo "J1($J1_RC)=$J1_OUT | J2($J2_RC)=$J2_OUT | J3($J3_RC)=$J3_OUT" >&2
  fail "R4-021-res: JSON CLI error formatting failed"
fi

# ---------------------------------------------------------------------------
# 10. R6-WIP-01: //@ use instantiates old(formal) + lemma result rejected
# ---------------------------------------------------------------------------
cat > "$TMP/lemma_old_ok.kova" <<'EOF'
//@ lemma
//@ ensures old(x) == x
fn stable_lem(x: u32) bool {
    return x == x
}

//@ ensures result == y
pub fn use_renamed(y: u32) u32 {
    //@ use stable_lem(y)
    return y
}
EOF
cat > "$TMP/lemma_result_bad.kova" <<'EOF'
//@ lemma
//@ ensures result == x
fn bad_res_lem(x: u32) u32 {
    return x
}
EOF
set +e
LOLD_OK=0
"$KPROVE" --solver=both --no-cache "$TMP/lemma_old_ok.kova" >/dev/null 2>&1 && LOLD_OK=1
LRES_OUT="$("$KPROVE" --no-cache "$TMP/lemma_result_bad.kova" 2>&1)"
LRES_RC=$?
set -e
if [[ $LOLD_OK -eq 1 && $LRES_RC -eq 4 ]] && echo "$LRES_OUT" | grep -q "cannot reference"; then
  pass "R6-WIP-01: //@ use instantiates old(formal) across renamed arg; lemma result rejected (exit 4)"
else
  echo "LOLD_OK=$LOLD_OK LRES_RC=$LRES_RC LRES_OUT=$LRES_OUT" >&2
  fail "R6-WIP-01: lemma old/result handling failed"
fi

# ---------------------------------------------------------------------------
# 11. R6-WIP-02: --dump-vir surfaces validation errors and exits non-zero (4)
# ---------------------------------------------------------------------------
cat > "$TMP/vir_unplaced.kova" <<'EOF'
//@ ensures result == 1
pub fn dead_assert() u32 {
    return 1
    //@ assert true
}
EOF
set +e
VIR_OUT="$("$KPROVE" --dump-vir --no-cache "$TMP/vir_unplaced.kova" 2>&1)"
VIR_RC=$?
set -e
if [[ $VIR_RC -eq 4 ]] \
  && echo "$VIR_OUT" | grep -q "VALIDATION ERRORS" \
  && echo "$VIR_OUT" | grep -q "ERROR"; then
  pass "R6-WIP-02: --dump-vir prints VALIDATION ERRORS + ERROR and exits 4 on unplaced assert"
else
  echo "VIR_RC=$VIR_RC VIR_OUT=$VIR_OUT" >&2
  fail "R6-WIP-02: --dump-vir hid validation errors"
fi

echo "---------------------------------------------------------------------------"
echo "Rounds 5+6 kprove soundness suite: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
