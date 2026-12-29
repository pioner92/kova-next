#!/usr/bin/env bash
# Delta Review R3 & R4 Soundness Regression Suite (Z3 + cvc5 + Native Kova Parity):
#   R3-01 (+ R1-01 partial): Unified IEEE-754 float arithmetic & division (+, -, *, /)
#                            across BOTH executable bodies and contracts (Inf/finite,
#                            Inf/Inf, 0/0, finite/0 conservative +-Inf, finite/Inf -> 0.0)
#   R3-02: Exact shared IEEE-754 float constants (f64.MAX, f32.MAX, -MAX/MIN, MIN_POSITIVE,
#          EPSILON, INF, NEG_INF, NAN) across BOTH executable lowering and contracts
#   R4-03: Exact IEEE-754 round-to-nearest-even overflow thresholds for f64 -> f32 narrowing
#          and f32/f64 arithmetic ((MAX, OVERFLOW_THRESH) rounds to finite +-MAX, >= THRESH -> +-Inf)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/kprove_delta_r3_r4_XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

pass=0
fail=0

run_expect() {
  local label="$1"
  local want_rc="$2"
  local want_pat="$3"
  local file="$4"
  shift 4
  set +e
  local out
  out=$("$KPROVE" --solver=both --no-cache "$@" "$file" 2>&1)
  local rc=$?
  set -e
  if [[ "$rc" -ne "$want_rc" ]]; then
    echo "FAIL [$label]: expected rc=$want_rc, got rc=$rc"
    echo "$out" | sed 's/^/  /'
    fail=$((fail + 1))
    return
  fi
  if [[ -n "$want_pat" ]] && ! grep -Fq "$want_pat" <<< "$out"; then
    echo "FAIL [$label]: missing expected substring '$want_pat'"
    echo "$out" | sed 's/^/  /'
    fail=$((fail + 1))
    return
  fi
  echo "PASS [$label] (rc=$rc)"
  pass=$((pass + 1))
}

# ==============================================================================
# 0. Schema version bump check (>= direct-vir-v8 + >= kprove-fn-v9)
# ==============================================================================
echo "=== 0. Schema version bump check ==="
CUR_SEM="$(sed -n 's/^pub const KPROVE_PROVER_SEMANTICS: String = "direct-vir-v\([0-9]*\)"$/\1/p' "$ROOT/src/cert.kova" | head -n 1)"
CUR_FN="$(sed -n 's/^pub const FN_CACHE_SCHEMA: String = "kprove-fn-v\([0-9]*\)"$/\1/p' "$ROOT/src/fn_cache.kova" | head -n 1)"
if [[ -n "$CUR_SEM" && -n "$CUR_FN" && "$CUR_SEM" -ge 8 && "$CUR_FN" -ge 9 ]]; then
  echo "PASS [schema-bump] (direct-vir-v${CUR_SEM} + kprove-fn-v${CUR_FN})"
  pass=$((pass + 1))
else
  echo "FAIL [schema-bump]: expected direct-vir-v>=8 and kprove-fn-v>=9, got v${CUR_SEM:-?} / v${CUR_FN:-?}"
  fail=$((fail + 1))
fi

# ==============================================================================
# 1. R3-01 (+ R1-01 partial): Unified float division & arithmetic (Z3 + cvc5)
# ==============================================================================
echo "=== 1. R3-01: Unified contract & executable float division/arithmetic (Z3 + cvc5) ==="

cat > "$WORK/r3_01_valid.kova" <<'EOF'
//@ requires a == f64.INF && b == 2.0
//@ ensures result == f64.INF && result == a / b && (a / b) == f64.INF && !(a / b).is_nan() && (a / b).is_infinite()
pub fn pinf_div_pos(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == f64.INF && b == -2.0
//@ ensures result == -f64.INF && result == a / b && (a / b) == -f64.INF && (a / b) == f64.NEG_INF
pub fn pinf_div_neg(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == -f64.INF && b == 2.0
//@ ensures result == -f64.INF && result == a / b && (a / b) == -f64.INF
pub fn ninf_div_pos(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == -f64.INF && b == -2.0
//@ ensures result == f64.INF && result == a / b && (a / b) == f64.INF
pub fn ninf_div_neg(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == f64.INF && b == -f64.INF
//@ ensures result.is_nan() && (a / b).is_nan()
pub fn inf_div_inf(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == 0.0 && b == 0.0
//@ ensures result.is_nan() && (a / b).is_nan()
pub fn zero_div_zero(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == 1.0 && b == 0.0
//@ ensures result.is_infinite() && (a / b).is_infinite() && !result.is_nan() && !(a / b).is_nan()
pub fn fin_div_zero_is_inf(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == f64.INF && b == 0.0
//@ ensures result.is_infinite() && (a / b).is_infinite()
pub fn inf_div_zero_is_inf(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == 42.0 && b == f64.INF
//@ ensures result.is_finite() && result == 0.0 && (a / b).is_finite() && (a / b) == 0.0 && result == a / b
pub fn fin_div_pinf_is_zero(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == -42.0 && b == -f64.INF
//@ ensures result.is_finite() && result == 0.0 && (a / b).is_finite() && (a / b) == 0.0 && result == a / b
pub fn fin_div_ninf_is_zero(a: f64, b: f64) f64 {
    return a / b
}

//@ requires a == f32.MAX && b == f32.MAX
//@ ensures result == f32.INF && (a + b) == f32.INF && result == a + b
pub fn f32_add_overflow_parity(a: f32, b: f32) f32 {
    return a + b
}

//@ requires a == f64.MAX && b == f64.MAX
//@ ensures result == f64.INF && (a + b) == f64.INF && result == a + b
pub fn f64_add_overflow_parity(a: f64, b: f64) f64 {
    return a + b
}

//@ requires a == f64.INF && b == -2.0
//@ ensures result == -f64.INF && (a * b) == -f64.INF && result == a * b
pub fn f64_mul_inf_neg_parity(a: f64, b: f64) f64 {
    return a * b
}

//@ requires a == 0.0 && b == f64.INF
//@ ensures result.is_nan() && (a * b).is_nan()
pub fn f64_mul_zero_inf_nan(a: f64, b: f64) f64 {
    return a * b
}

//@ requires a == f64.INF && b == -f64.INF
//@ ensures result == f64.INF && (a - b) == f64.INF && result == a - b
pub fn f64_sub_inf_ninf_parity(a: f64, b: f64) f64 {
    return a - b
}
EOF
run_expect "R3-01a-valid-unified-arith-div" 0 "PROVED" "$WORK/r3_01_valid.kova"

cat > "$WORK/r3_01_bad_pinf_div_nan.kova" <<'EOF'
//@ requires a == f64.INF && b == 2.0
//@ ensures (a / b).is_nan()
pub fn bad_pinf_div_pos_is_nan(a: f64, b: f64) f64 {
    return a / b
}
EOF
run_expect "R3-01b-pinf-div-pos-is-nan-refuted" 1 "REFUTED" "$WORK/r3_01_bad_pinf_div_nan.kova"

cat > "$WORK/r3_01_bad_pinf_div_neg_pos.kova" <<'EOF'
//@ requires a == f64.INF && b == -2.0
//@ ensures (a / b) == f64.INF
pub fn bad_pinf_div_neg_is_pos(a: f64, b: f64) f64 {
    return a / b
}
EOF
run_expect "R3-01c-pinf-div-neg-is-pinf-refuted" 1 "REFUTED" "$WORK/r3_01_bad_pinf_div_neg_pos.kova"

cat > "$WORK/r3_01_bad_div0_body_pinf.kova" <<'EOF'
//@ requires a == 1.0 && b == 0.0
//@ ensures result == f64.INF
pub fn bad_div0_body_forced_pinf(a: f64, b: f64) f64 {
    return a / b
}
EOF
run_expect "R3-01d-div0-body-forced-pinf-refuted" 1 "REFUTED" "$WORK/r3_01_bad_div0_body_pinf.kova"

cat > "$WORK/r3_01_bad_div0_contract_pinf.kova" <<'EOF'
//@ requires a == 1.0 && b == 0.0
//@ ensures (a / b) == f64.INF
pub fn bad_div0_contract_forced_pinf(a: f64, b: f64) f64 {
    return a / b
}
EOF
run_expect "R3-01e-div0-contract-forced-pinf-refuted" 1 "REFUTED" "$WORK/r3_01_bad_div0_contract_pinf.kova"

cat > "$WORK/r3_01_bad_div0_contract_ninf.kova" <<'EOF'
//@ requires a == 1.0 && b == 0.0
//@ ensures (a / b) == -f64.INF
pub fn bad_div0_contract_forced_ninf(a: f64, b: f64) f64 {
    return a / b
}
EOF
run_expect "R3-01f-div0-contract-forced-ninf-refuted" 1 "REFUTED" "$WORK/r3_01_bad_div0_contract_ninf.kova"

cat > "$WORK/r3_01_bad_contract_add_ovf.kova" <<'EOF'
//@ requires a == f64.MAX && b == f64.MAX
//@ ensures (a + b).is_finite()
pub fn bad_contract_add_overflow_finite(a: f64, b: f64) f64 {
    return a + b
}
EOF
run_expect "R3-01g-contract-add-overflow-finite-refuted" 1 "REFUTED" "$WORK/r3_01_bad_contract_add_ovf.kova"

cat > "$WORK/r3_01_bad_contract_f32_mul_ovf.kova" <<'EOF'
//@ requires a == f32.MAX && b == 2.0
//@ ensures (a * b).is_finite()
pub fn bad_contract_f32_mul_overflow_finite(a: f32, b: f32) f32 {
    return a * b
}
EOF
run_expect "R3-01h-contract-f32-mul-overflow-finite-refuted" 1 "REFUTED" "$WORK/r3_01_bad_contract_f32_mul_ovf.kova"

# ==============================================================================
# 2. R3-02: Exact shared IEEE-754 float constants (Z3 + cvc5)
# ==============================================================================
echo "=== 2. R3-02: Exact shared IEEE-754 float constants (Z3 + cvc5) ==="

cat > "$WORK/r3_02_valid.kova" <<'EOF'
//@ ensures result.is_finite() && result == f64.MAX
pub fn ret_f64_max() f64 {
    return f64.MAX
}

//@ requires x == f64.MAX
//@ ensures result == true
pub fn eq_f64_max(x: f64) bool {
    return x == f64.MAX
}

//@ requires x == -f64.MAX && x == f64.MIN
//@ ensures result == true
pub fn eq_neg_f64_max(x: f64) bool {
    return x == -f64.MAX
}

//@ ensures result.is_finite() && result == f32.MAX
pub fn ret_f32_max() f32 {
    return f32.MAX
}

//@ requires x == f32.MAX
//@ ensures result == true
pub fn eq_f32_max(x: f32) bool {
    return x == f32.MAX
}

//@ requires x == -f32.MAX && x == f32.MIN
//@ ensures result == true
pub fn eq_neg_f32_max(x: f32) bool {
    return x == -f32.MAX
}

//@ ensures result.is_finite() && result == f64.EPSILON && result > 0.0 && result < 1.0
pub fn ret_f64_eps() f64 {
    return f64.EPSILON
}

//@ ensures result.is_finite() && result == f32.EPSILON && result > 0.0 && result < 1.0
pub fn ret_f32_eps() f32 {
    return f32.EPSILON
}

//@ ensures 0.0 < f64.MIN_POSITIVE && f64.MIN_POSITIVE < f64.EPSILON && 0.0 < f32.MIN_POSITIVE && f32.MIN_POSITIVE < f32.EPSILON
pub fn min_positive_order() bool {
    return true
}

//@ requires x.is_finite()
//@ ensures result == true
pub fn finite_le_f64_max(x: f64) bool {
    return x <= f64.MAX && x >= -f64.MAX
}
EOF
run_expect "R3-02a-valid-exact-constants" 0 "PROVED" "$WORK/r3_02_valid.kova"

cat > "$WORK/r3_02_bad_lt_f64_max.kova" <<'EOF'
//@ requires x.is_finite()
//@ ensures result == true
pub fn bad_finite_lt_f64_max(x: f64) bool {
    return x < f64.MAX
}
EOF
run_expect "R3-02b-finite-lt-f64-max-refuted" 1 "REFUTED" "$WORK/r3_02_bad_lt_f64_max.kova"

cat > "$WORK/r3_02_bad_eq_lt_f64_max.kova" <<'EOF'
//@ requires x == f64.MAX
//@ ensures x < f64.MAX
pub fn bad_eq_f64_max_lt(x: f64) f64 {
    return x
}
EOF
run_expect "R3-02c-eq-f64-max-lt-refuted" 1 "REFUTED" "$WORK/r3_02_bad_eq_lt_f64_max.kova"

cat > "$WORK/r3_02_bad_gt_neg_f64_max.kova" <<'EOF'
//@ requires x.is_finite()
//@ ensures result == true
pub fn bad_finite_gt_neg_f64_max(x: f64) bool {
    return x > -f64.MAX
}
EOF
run_expect "R3-02d-finite-gt-neg-f64-max-refuted" 1 "REFUTED" "$WORK/r3_02_bad_gt_neg_f64_max.kova"

cat > "$WORK/r3_02_bad_lt_f32_max.kova" <<'EOF'
//@ requires x.is_finite()
//@ ensures result == true
pub fn bad_finite_lt_f32_max(x: f32) bool {
    return x < f32.MAX
}
EOF
run_expect "R3-02e-finite-lt-f32-max-refuted" 1 "REFUTED" "$WORK/r3_02_bad_lt_f32_max.kova"

cat > "$WORK/r3_02_bad_gt_neg_f32_max.kova" <<'EOF'
//@ requires x.is_finite()
//@ ensures result == true
pub fn bad_finite_gt_neg_f32_max(x: f32) bool {
    return x > -f32.MAX
}
EOF
run_expect "R3-02f-finite-gt-neg-f32-max-refuted" 1 "REFUTED" "$WORK/r3_02_bad_gt_neg_f32_max.kova"

# ==============================================================================
# 3. R4-03: Exact IEEE-754 RN-even overflow boundary (Z3 + cvc5)
# ==============================================================================
echo "=== 3. R4-03: IEEE-754 RN-even overflow boundary for f64->f32 and f32/f64 arith (Z3 + cvc5) ==="

cat > "$WORK/r4_03_valid.kova" <<'EOF'
//@ requires x == 340282356779733600000000000000000000000.0
//@ ensures result.is_finite() && result == f32.MAX
pub fn cast_mid_region_pos(x: f64) f32 {
    return f32(x)
}

//@ requires x == -340282356779733600000000000000000000000.0
//@ ensures result.is_finite() && result == -f32.MAX
pub fn cast_mid_region_neg(x: f64) f32 {
    return f32(x)
}

//@ ensures result.is_finite() && result == f32.MAX
pub fn cast_mid_region_lit() f32 {
    let x: f64 = 340282356779733600000000000000000000000.0
    return f32(x)
}

//@ requires x == f64.INF
//@ ensures result.is_infinite() && result == f32.INF
pub fn cast_pinf(x: f64) f32 {
    return f32(x)
}

//@ requires x == -f64.INF
//@ ensures result.is_infinite() && result == -f32.INF
pub fn cast_ninf(x: f64) f32 {
    return f32(x)
}

//@ requires x.is_nan()
//@ ensures result.is_nan()
pub fn cast_nan(x: f64) f32 {
    return f32(x)
}

//@ requires x == f32.MAX
//@ ensures result.is_finite() && result == f32.MAX
pub fn f32_max_plus_one(x: f32) f32 {
    return x + 1.0
}

//@ requires x == f32.MAX && y == 1000000000000000000000000000000.0
//@ ensures result.is_finite() && result == f32.MAX
pub fn f32_max_plus_1e30(x: f32, y: f32) f32 {
    return x + y
}

//@ requires x == -f32.MAX && y == 1000000000000000000000000000000.0
//@ ensures result.is_finite() && result == -f32.MAX
pub fn f32_neg_max_minus_1e30(x: f32, y: f32) f32 {
    return x - y
}

//@ requires x == f32.MAX && y == 20000000000000000000000000000000.0
//@ ensures result.is_infinite() && result == f32.INF
pub fn f32_max_plus_2e31_inf(x: f32, y: f32) f32 {
    return x + y
}

//@ requires x == f32.MAX && y == 0.5
//@ ensures result.is_infinite() && result == f32.INF
pub fn f32_max_div_half_inf(x: f32, y: f32) f32 {
    return x / y
}

//@ requires x == f64.MAX
//@ ensures result.is_finite() && result == f64.MAX
pub fn f64_max_plus_one(x: f64) f64 {
    return x + 1.0
}
EOF
run_expect "R4-03a-valid-overflow-boundary" 0 "PROVED" "$WORK/r4_03_valid.kova"

cat > "$WORK/r4_03_bad_cast_mid_inf.kova" <<'EOF'
//@ requires x == 340282356779733600000000000000000000000.0
//@ ensures result.is_infinite()
pub fn bad_cast_mid_is_inf(x: f64) f32 {
    return f32(x)
}
EOF
run_expect "R4-03b-cast-mid-is-inf-refuted" 1 "REFUTED" "$WORK/r4_03_bad_cast_mid_inf.kova"

cat > "$WORK/r4_03_bad_cast_mid_ne_max.kova" <<'EOF'
//@ requires x == 340282356779733600000000000000000000000.0
//@ ensures result != f32.MAX
pub fn bad_cast_mid_ne_max(x: f64) f32 {
    return f32(x)
}
EOF
run_expect "R4-03c-cast-mid-ne-max-refuted" 1 "REFUTED" "$WORK/r4_03_bad_cast_mid_ne_max.kova"

cat > "$WORK/r4_03_bad_cast_thresh_pos.kova" <<'EOF'
//@ requires x == 340282356779733661637539395458142568448.0
//@ ensures result.is_infinite()
pub fn bad_cast_thresh_pos_panics(x: f64) f32 {
    return f32(x)
}
EOF
run_expect "R4-03d1-cast-at-pos-thresh-convert-range-refuted" 1 "[convert-range]" "$WORK/r4_03_bad_cast_thresh_pos.kova"

cat > "$WORK/r4_03_bad_cast_thresh_neg.kova" <<'EOF'
//@ requires x == -340282356779733661637539395458142568448.0
//@ ensures result.is_infinite()
pub fn bad_cast_thresh_neg_panics(x: f64) f32 {
    return f32(x)
}
EOF
run_expect "R4-03d2-cast-at-neg-thresh-convert-range-refuted" 1 "[convert-range]" "$WORK/r4_03_bad_cast_thresh_neg.kova"

cat > "$WORK/r4_03_bad_cast_unconstrained.kova" <<'EOF'
//@ ensures true
pub fn bad_cast_unconstrained_panics(x: f64) f32 {
    return f32(x)
}
EOF
run_expect "R4-03d3-cast-unconstrained-convert-range-refuted" 1 "[convert-range]" "$WORK/r4_03_bad_cast_unconstrained.kova"

cat > "$WORK/r4_03_bad_f32_plus_1_inf.kova" <<'EOF'
//@ requires x == f32.MAX
//@ ensures result.is_infinite()
pub fn bad_f32_max_plus_1_is_inf(x: f32) f32 {
    return x + 1.0
}
EOF
run_expect "R4-03e-f32-max-plus-1-is-inf-refuted" 1 "REFUTED" "$WORK/r4_03_bad_f32_plus_1_inf.kova"

cat > "$WORK/r4_03_bad_f32_plus_1e30_gt.kova" <<'EOF'
//@ requires x == f32.MAX && y == 1000000000000000000000000000000.0
//@ ensures result > f32.MAX
pub fn bad_f32_max_plus_1e30_gt_max(x: f32, y: f32) f32 {
    return x + y
}
EOF
run_expect "R4-03f-f32-max-plus-1e30-gt-max-refuted" 1 "REFUTED" "$WORK/r4_03_bad_f32_plus_1e30_gt.kova"

cat > "$WORK/r4_03_bad_f32_plus_1e30_inf.kova" <<'EOF'
//@ requires x == f32.MAX && y == 1000000000000000000000000000000.0
//@ ensures result.is_infinite()
pub fn bad_f32_max_plus_1e30_is_inf(x: f32, y: f32) f32 {
    return x + y
}
EOF
run_expect "R4-03g-f32-max-plus-1e30-is-inf-refuted" 1 "REFUTED" "$WORK/r4_03_bad_f32_plus_1e30_inf.kova"

cat > "$WORK/r4_03_bad_f64_plus_1_inf.kova" <<'EOF'
//@ requires x == f64.MAX
//@ ensures result.is_infinite()
pub fn bad_f64_max_plus_1_is_inf(x: f64) f64 {
    return x + 1.0
}
EOF
run_expect "R4-03h-f64-max-plus-1-is-inf-refuted" 1 "REFUTED" "$WORK/r4_03_bad_f64_plus_1_inf.kova"

cat > "$WORK/r4_03_bad_f64_plus_1_gt.kova" <<'EOF'
//@ requires x == f64.MAX
//@ ensures result > f64.MAX
pub fn bad_f64_max_plus_1_gt_max(x: f64) f64 {
    return x + 1.0
}
EOF
run_expect "R4-03i-f64-max-plus-1-gt-max-refuted" 1 "REFUTED" "$WORK/r4_03_bad_f64_plus_1_gt.kova"

# ==============================================================================
# 4. Native Kova Execution Parity for R3-01, R3-02, and R4-03
# ==============================================================================
echo "=== 4. Native Kova execution parity (R3-01, R3-02, R4-03) ==="

mkdir -p "$WORK/native_r3_r4/src"
cat > "$WORK/native_r3_r4/kova.toml" <<'EOF'
name = "native_r3_r4"
version = "0.1.0"
EOF
cat > "$WORK/native_r3_r4/src/main.kova" <<'EOF'
import std
import std::math
import std::stdout

fn div64(a: f64, b: f64) f64 {
    return a / b
}

fn add64(a: f64, b: f64) f64 {
    return a + b
}

fn add32(a: f32, b: f32) f32 {
    return a + b
}

fn sub32(a: f32, b: f32) f32 {
    return a - b
}

fn div32(a: f32, b: f32) f32 {
    return a / b
}

fn narrow32(x: f64) f32 {
    return f32(x)
}

fn main(io: std::Io) !std::IoError {
    // R3-01 parity: division and arithmetic special cases
    let pzero: f64 = f64.from_bits(0x0000000000000000)
    let nzero: f64 = f64.from_bits(0x8000000000000000)
    let r3_01_ok: bool = (
        (div64(f64.INF, 2.0) == f64.INF)
        && !math::is_nan(div64(f64.INF, 2.0))
        && (div64(f64.INF, -2.0) == -f64.INF)
        && (div64(-f64.INF, 2.0) == -f64.INF)
        && (div64(-f64.INF, -2.0) == f64.INF)
        && math::is_nan(div64(f64.INF, -f64.INF))
        && math::is_nan(div64(pzero, pzero))
        && (div64(1.0, pzero) == f64.INF)
        && (div64(1.0, nzero) == -f64.INF)
        && (div64(42.0, f64.INF) == 0.0)
        && math::is_finite(div64(42.0, f64.INF))
        && (div64(-42.0, -f64.INF) == 0.0)
        && math::is_finite(div64(-42.0, -f64.INF))
        && (add32(f32.MAX, f32.MAX) == f32.INF)
        && (add64(f64.MAX, f64.MAX) == f64.INF)
    )

    // R3-02 parity: exact IEEE-754 constants
    let m64: f64 = f64.MAX
    let nm64: f64 = -f64.MAX
    let m32: f32 = f32.MAX
    let nm32: f32 = -f32.MAX
    let r3_02_ok: bool = (
        (f64.to_bits(m64) == 0x7FEFFFFFFFFFFFFF)
        && (f32.to_bits(m32) == 0x7F7FFFFF)
        && (m64 == f64.MAX)
        && !(m64 < f64.MAX)
        && (nm64 == -f64.MAX)
        && !(nm64 > -f64.MAX)
        && (m32 == f32.MAX)
        && !(m32 < f32.MAX)
        && (nm32 == -f32.MAX)
        && !(nm32 > -f32.MAX)
        && (f64.EPSILON > 0.0)
        && (f32.EPSILON > 0.0)
    )

    // R4-03 parity: exact RN-even overflow boundary
    // In Kova, f32(x) succeeds for finite |x| < 0x47EFFFFFF0000000 (rounding (f32.MAX, thresh)
    // to finite +-f32.MAX) and for non-finite +-Inf/NaN, while finite |x| >= 0x47EFFFFFF0000000
    // traps (`panic: conversion out of range`) and f32.checked(x) returns null.
    let mid_pos: f32 = narrow32(340282356779733600000000000000000000000.0)
    let mid_neg: f32 = narrow32(-340282356779733600000000000000000000000.0)
    let below_thresh: f32 = narrow32(f64.from_bits(0x47EFFFFFEFFFFFFF))
    let chk_below: ?f32 = f32.checked(f64.from_bits(0x47EFFFFFEFFFFFFF))
    let chk_at_pos: ?f32 = f32.checked(f64.from_bits(0x47EFFFFFF0000000))
    let chk_at_neg: ?f32 = f32.checked(f64.from_bits(0xC7EFFFFFF0000000))
    let cast_pinf: f32 = narrow32(f64.INF)
    let cast_ninf: f32 = narrow32(-f64.INF)
    let cast_nan: f32 = narrow32(f64.NAN)
    let f32_p1: f32 = add32(f32.MAX, 1.0)
    let f32_p1e30: f32 = add32(f32.MAX, 1e30)
    let f32_nm_1e30: f32 = sub32(-f32.MAX, 1e30)
    let f32_p2e31: f32 = add32(f32.MAX, 2e31)
    let f32_dhalf: f32 = div32(f32.MAX, 0.5)
    let f64_p1: f64 = add64(f64.MAX, 1.0)
    let r4_03_ok: bool = (
        math::is_finite(f64(mid_pos))
        && (mid_pos == f32.MAX)
        && math::is_finite(f64(mid_neg))
        && (mid_neg == -f32.MAX)
        && math::is_finite(f64(below_thresh))
        && (below_thresh == f32.MAX)
        && (chk_below != null && chk_below == f32.MAX)
        && (chk_at_pos == null)
        && (chk_at_neg == null)
        && (cast_pinf == f32.INF)
        && (cast_ninf == -f32.INF)
        && math::is_nan(f64(cast_nan))
        && math::is_finite(f64(f32_p1))
        && (f32_p1 == f32.MAX)
        && math::is_finite(f64(f32_p1e30))
        && (f32_p1e30 == f32.MAX)
        && math::is_finite(f64(f32_nm_1e30))
        && (f32_nm_1e30 == -f32.MAX)
        && (f32_p2e31 == f32.INF)
        && (f32_dhalf == f32.INF)
        && math::is_finite(f64_p1)
        && (f64_p1 == f64.MAX)
    )

    if r3_01_ok && r3_02_ok && r4_03_ok {
        try stdout::print("R3_R4_NATIVE_OK\n", io)
    } else {
        try stdout::print("R3_R4_NATIVE_FAIL\n", io)
    }
}
EOF
set +e
n_build=$(cd "$WORK/native_r3_r4" && kova build --release 2>&1)
n_brc=$?
n_out=""
if [[ "$n_brc" -eq 0 ]]; then
  n_out=$("$WORK/native_r3_r4/kova-out/release/native_r3_r4" 2>&1)
fi
set -e
if [[ "$n_brc" -eq 0 && "$n_out" == "R3_R4_NATIVE_OK" ]]; then
  echo "PASS [R3-R4-native-parity] ($n_out)"
  pass=$((pass + 1))
else
  echo "FAIL [R3-R4-native-parity]: build_rc=$n_brc out='$n_out'"
  echo "$n_build" | sed 's/^/  /'
  fail=$((fail + 1))
fi

# Verify checked f32(0x47EFFFFFF0000000) panics natively in Kova (matching kprove [convert-range])
# AND unchecked hardware narrowing ([release] checks = false) returns +Inf!
mkdir -p "$WORK/native_f32_trap/src" "$WORK/native_f32_unck/src"
cat > "$WORK/native_f32_trap/kova.toml" <<'EOF'
name = "native_f32_trap"
version = "0.1.0"
EOF
cat > "$WORK/native_f32_trap/src/main.kova" <<'EOF'
import std
import std::stdout

fn narrow32(x: f64) f32 {
    return f32(x)
}

fn main(io: std::Io) !std::IoError {
    let r: f32 = narrow32(f64.from_bits(0x47EFFFFFF0000000))
    if r == f32.INF {
        try stdout::print("UNCHECKED_PINF\n", io)
    } else {
        try stdout::print("UNEXPECTED\n", io)
    }
}
EOF
cat > "$WORK/native_f32_unck/kova.toml" <<'EOF'
name = "native_f32_unck"
version = "0.1.0"

[release]
checks = false
EOF
cp "$WORK/native_f32_trap/src/main.kova" "$WORK/native_f32_unck/src/main.kova"
set +e
(cd "$WORK/native_f32_trap" && kova build --release >/dev/null 2>&1)
trap_brc=$?
trap_out=""
trap_rc=0
if [[ "$trap_brc" -eq 0 ]]; then
  trap_out=$("$WORK/native_f32_trap/kova-out/release/native_f32_trap" 2>&1)
  trap_rc=$?
fi
(cd "$WORK/native_f32_unck" && kova build --release >/dev/null 2>&1)
unck_brc=$?
unck_out=""
unck_rc=0
if [[ "$unck_brc" -eq 0 ]]; then
  unck_out=$("$WORK/native_f32_unck/kova-out/release/native_f32_unck" 2>&1)
  unck_rc=$?
fi
set -e
if [[ "$trap_brc" -eq 0 && "$trap_rc" -ne 0 && "$trap_out" == *"conversion out of range"* ]] \
  && [[ "$unck_brc" -eq 0 && "$unck_rc" -eq 0 && "$unck_out" == "UNCHECKED_PINF" ]]; then
  echo "PASS [R4-03-native-thresh-trap-and-hw-inf] (checked=panic rc=$trap_rc, unchecked=$unck_out)"
  pass=$((pass + 1))
else
  echo "FAIL [R4-03-native-thresh-trap-and-hw-inf]: trap=($trap_brc,$trap_rc,'$trap_out') unck=($unck_brc,$unck_rc,'$unck_out')"
  fail=$((fail + 1))
fi

echo ""
echo "================================================================="
echo "DELTA R3/R4 SOUNDNESS SUMMARY: $pass passed, $fail failed"
echo "================================================================="
if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
