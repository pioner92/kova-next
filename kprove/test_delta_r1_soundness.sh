#!/usr/bin/env bash
# Delta Review R1 Soundness Regression Suite (Z3 + cvc5 + Native Kova Parity):
#   R1-01: 4-state IEEE-754 float comparisons/equality (finite, +Inf, -Inf, NaN)
#          + native Kova execution parity
#   R1-02: Exhaustive assignment LHS subscript call-graph / mutual-recursion & static checks
#          (slice/array, struct field array, payload enum array + zero cert emission)
#   R1-03: IEEE-754 float array equality (standalone, struct, payload enum) refuting NaN == NaN
#          and proving under `forall i: a[i].is_finite()` + native Kova execution parity
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/kprove_delta_r1_XXXXXX")"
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
# 0. Schema version bump check (>= direct-vir-v7 + >= kprove-fn-v8)
# ==============================================================================
echo "=== 0. Schema version bump check ==="
CUR_SEM="$(sed -n 's/^pub const KPROVE_PROVER_SEMANTICS: String = "direct-vir-v\([0-9]*\)"$/\1/p' "$ROOT/src/cert.kova" | head -n 1)"
CUR_FN="$(sed -n 's/^pub const FN_CACHE_SCHEMA: String = "kprove-fn-v\([0-9]*\)"$/\1/p' "$ROOT/src/fn_cache.kova" | head -n 1)"
if [[ -n "$CUR_SEM" && -n "$CUR_FN" && "$CUR_SEM" -ge 7 && "$CUR_FN" -ge 8 ]]; then
  echo "PASS [schema-bump] (direct-vir-v${CUR_SEM} + kprove-fn-v${CUR_FN})"
  pass=$((pass + 1))
else
  echo "FAIL [schema-bump]: expected direct-vir-v>=7 and kprove-fn-v>=8, got v${CUR_SEM:-?} / v${CUR_FN:-?}"
  fail=$((fail + 1))
fi

# ==============================================================================
# 1. R1-01: Float contract & code comparisons with +Inf / -Inf / NaN
# ==============================================================================
echo "=== 1. R1-01: Float comparisons with +Inf / -Inf / NaN (Z3 + cvc5) ==="

cat > "$WORK/r1_01_pos_inf_refute.kova" <<'EOF'
//@ requires x > 0.0
//@ ensures result.is_finite()
pub fn bad_gt_implies_finite(x: f64) f64 {
    return x
}
EOF
run_expect "R1-01a-gt-implies-finite-refuted" 1 "REFUTED" "$WORK/r1_01_pos_inf_refute.kova"

cat > "$WORK/r1_01_implication_refute.kova" <<'EOF'
//@ ensures x > 0.0 ==> x.is_finite()
pub fn bad_impl_gt_finite(x: f64) f64 {
    return x
}
EOF
run_expect "R1-01b-impl-gt-finite-refuted" 1 "REFUTED" "$WORK/r1_01_implication_refute.kova"

cat > "$WORK/r1_01_neg_inf_refute.kova" <<'EOF'
//@ requires x < 0.0
//@ ensures result.is_finite()
pub fn bad_lt_implies_finite(x: f64) f64 {
    return x
}
EOF
run_expect "R1-01c-lt-implies-finite-refuted" 1 "REFUTED" "$WORK/r1_01_neg_inf_refute.kova"

cat > "$WORK/r1_01_eq_self_implies_finite_refute.kova" <<'EOF'
//@ requires x == x
//@ ensures result.is_finite()
pub fn bad_eq_self_implies_finite(x: f64) f64 {
    return x
}
EOF
run_expect "R1-01d-eq-self-implies-finite-refuted" 1 "REFUTED" "$WORK/r1_01_eq_self_implies_finite_refute.kova"

cat > "$WORK/r1_01_nan_refl_refute.kova" <<'EOF'
//@ ensures result == true
pub fn bad_float_eq_copy(x: f64) bool {
    let y: f64 = x
    return x == y
}
EOF
run_expect "R1-01e-nan-refl-refuted" 1 "REFUTED" "$WORK/r1_01_nan_refl_refute.kova"

cat > "$WORK/r1_01_inf_arith_refute.kova" <<'EOF'
//@ requires x > 0.0
//@ ensures result.is_finite()
pub fn bad_inf_plus_one(x: f64) f64 {
    return x + 1.0
}
EOF
run_expect "R1-01f-inf-plus-one-refuted" 1 "REFUTED" "$WORK/r1_01_inf_arith_refute.kova"

cat > "$WORK/r1_01_valid_ieee.kova" <<'EOF'
//@ requires x.is_finite() && x > 0.0
//@ ensures result.is_finite() && result > 0.0
pub fn finite_pos_ok(x: f64) f64 {
    return x
}

//@ requires x >= 0.0 && x <= 10.0
//@ ensures result.is_finite() && result == x
pub fn two_sided_bound_implies_finite(x: f64) f64 {
    return x
}

//@ ensures result == true
pub fn ieee_special_comparisons() bool {
    let pinf: f64 = f64.INF
    let pinf2: f64 = f64.INF
    let ninf: f64 = -f64.INF
    let ninf2: f64 = -f64.INF
    let nan: f64 = f64.NAN
    let nan2: f64 = f64.NAN
    let c1: bool = pinf > 0.0
    let c2: bool = ninf < 0.0
    let c3: bool = pinf == pinf2
    let c4: bool = ninf == ninf2
    let c5: bool = pinf != ninf
    let c6: bool = !(nan == nan2)
    let c7: bool = nan != nan2
    let c8: bool = !(nan > 0.0)
    let c9: bool = !(nan < 0.0)
    let c10: bool = ninf < pinf
    let c11: bool = pinf >= 1000.0
    let c12: bool = ninf <= -1000.0
    return c1 && c2 && c3 && c4 && c5 && c6 && c7 && c8 && c9 && c10 && c11 && c12
}

//@ ensures !result.is_finite() && result > 0.0 && result == f64.INF
pub fn return_pinf() f64 {
    return f64.INF
}

//@ ensures !result.is_finite() && result < 0.0 && result == -f64.INF
pub fn return_ninf() f64 {
    return -f64.INF
}

//@ ensures !result.is_finite() && result != result && !(result > 0.0) && !(result < 0.0)
pub fn return_nan() f64 {
    return f64.NAN
}

//@ requires a == f64.INF && b == f64.INF
//@ ensures !result.is_finite() && result != result
pub fn inf_sub_inf_is_nan(a: f64, b: f64) f64 {
    return a - b
}

//@ requires a == 1.0 && b == f64.INF
//@ ensures result.is_finite() && result == 0.0
pub fn one_div_inf_is_zero(a: f64, b: f64) f64 {
    return a / b
}
EOF
run_expect "R1-01g-valid-ieee-proved" 0 "PROVED" "$WORK/r1_01_valid_ieee.kova"

# Native Kova execution parity for R1-01
mkdir -p "$WORK/native_r1_01/src"
cat > "$WORK/native_r1_01/kova.toml" <<'EOF'
name = "native_r1_01"
version = "0.1.0"
EOF
cat > "$WORK/native_r1_01/src/main.kova" <<'EOF'
import std
import std::math
import std::stdout

fn sub_f64(a: f64, b: f64) f64 {
    return a - b
}

fn div_f64(a: f64, b: f64) f64 {
    return a / b
}

fn main(io: std::Io) !std::IoError {
    let pinf: f64 = f64.INF
    let pinf2: f64 = f64.INF
    let ninf: f64 = -f64.INF
    let ninf2: f64 = -f64.INF
    let nan: f64 = f64.NAN
    let nan2: f64 = f64.NAN
    let diff: f64 = sub_f64(pinf, pinf2)
    let quot: f64 = div_f64(1.0, pinf)
    let ok: bool = (
        (pinf > 0.0)
        && !math::is_finite(pinf)
        && (ninf < 0.0)
        && !math::is_finite(ninf)
        && (pinf == pinf2)
        && (ninf == ninf2)
        && (pinf != ninf)
        && !(nan == nan2)
        && (nan != nan2)
        && !(nan > 0.0)
        && !(nan < 0.0)
        && !math::is_finite(nan)
        && (ninf < pinf)
        && math::is_nan(diff)
        && math::is_finite(quot)
        && (quot == 0.0)
    )
    if ok {
        try stdout::print("R1_01_NATIVE_OK\n", io)
    } else {
        try stdout::print("R1_01_NATIVE_FAIL\n", io)
    }
}
EOF
set +e
n01_build=$(cd "$WORK/native_r1_01" && kova build --release 2>&1)
n01_brc=$?
n01_out=""
if [[ "$n01_brc" -eq 0 ]]; then
  n01_out=$("$WORK/native_r1_01/kova-out/release/native_r1_01" 2>&1)
fi
set -e
if [[ "$n01_brc" -eq 0 && "$n01_out" == "R1_01_NATIVE_OK" ]]; then
  echo "PASS [R1-01h-native-parity] ($n01_out)"
  pass=$((pass + 1))
else
  echo "FAIL [R1-01h-native-parity]: build_rc=$n01_brc out='$n01_out'"
  echo "$n01_build" | sed 's/^/  /'
  fail=$((fail + 1))
fi

# ==============================================================================
# 2. R1-02: Mutual recursion & static checks via assignment LHS subscripts
# ==============================================================================
echo "=== 2. R1-02: Call-graph & static checks through assignment LHS subscripts ==="

cat > "$WORK/r1_02_lhs_array_mrec.kova" <<'EOF'
//@ ensures result == 0
pub fn alpha(n: u32) u32 {
    if n == 0 {
        return 0
    }
    var arr: [4]u32 = [0, 0, 0, 0]
    arr[usize(beta(n - 1))] = 1
    return 0
}

//@ ensures result == 0
pub fn beta(n: u32) u32 {
    if n == 0 {
        return 0
    }
    var arr: [4]u32 = [0, 0, 0, 0]
    arr[usize(alpha(n - 1))] = 2
    return 0
}
EOF
run_expect "R1-02a-lhs-array-mrec-rejected" 3 "mutually recursive" "$WORK/r1_02_lhs_array_mrec.kova"
CERT_R02A="$WORK/r1_02a.kproof"
run_expect "R1-02a-cert-zero" 0 "EMITTED 0 proved function certificate(s)" "$WORK/r1_02_lhs_array_mrec.kova" --emit-proof-cert="$CERT_R02A"
if [[ -f "$CERT_R02A" ]] && (grep -Fq "alpha" "$CERT_R02A" || grep -Fq "beta" "$CERT_R02A"); then
  echo "FAIL [R1-02a-no-cert]: mutual recursion functions must NOT receive a certificate!"
  cat "$CERT_R02A"
  fail=$((fail + 1))
else
  echo "PASS [R1-02a-no-cert] (zero cert entries for mutually recursive LHS subscript fns)"
  pass=$((pass + 1))
fi

cat > "$WORK/r1_02_lhs_struct_mrec.kova" <<'EOF'
pub struct BoxArr {
    pub arr: [4]u32,
}

//@ ensures result == 0
pub fn s_alpha(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return s_beta(n - 1)
}

//@ ensures result == 0
pub fn s_beta(n: u32) u32 {
    if n == 0 {
        return 0
    }
    var b = BoxArr{ arr: [0, 0, 0, 0] }
    b.arr[usize(s_alpha(n - 1))] = 7
    return 0
}
EOF
run_expect "R1-02b-lhs-struct-arr-mrec-rejected" 3 "mutually recursive" "$WORK/r1_02_lhs_struct_mrec.kova"
CERT_R02B="$WORK/r1_02b.kproof"
run_expect "R1-02b-cert-zero" 0 "EMITTED 0 proved function certificate(s)" "$WORK/r1_02_lhs_struct_mrec.kova" --emit-proof-cert="$CERT_R02B"
if [[ -f "$CERT_R02B" ]] && (grep -Fq "s_alpha" "$CERT_R02B" || grep -Fq "s_beta" "$CERT_R02B"); then
  echo "FAIL [R1-02b-no-cert]: mutually recursive struct array LHS fns must NOT receive a cert!"
  cat "$CERT_R02B"
  fail=$((fail + 1))
else
  echo "PASS [R1-02b-no-cert] (zero cert entries for struct-field LHS subscript mutual recursion)"
  pass=$((pass + 1))
fi

cat > "$WORK/r1_02_lhs_enum_mrec.kova" <<'EOF'
pub enum Holder {
    Empty,
    Arr {
        xs: [4]u32,
    },
}

//@ ensures result == 0
pub fn e_alpha(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return e_beta(n - 1)
}

//@ ensures result == 0
pub fn e_beta(n: u32) u32 {
    if n == 0 {
        return 0
    }
    var h: Holder = Holder.Arr{ xs: [0, 0, 0, 0] }
    match h {
        Holder.Empty => return 0
        Holder.Arr => {
            h.xs[usize(e_alpha(n - 1))] = 9
            return 0
        }
    }
}
EOF
run_expect "R1-02c-lhs-enum-arr-mrec-rejected" 3 "mutually recursive" "$WORK/r1_02_lhs_enum_mrec.kova"
CERT_R02C="$WORK/r1_02c.kproof"
run_expect "R1-02c-cert-zero" 0 "EMITTED 0 proved function certificate(s)" "$WORK/r1_02_lhs_enum_mrec.kova" --emit-proof-cert="$CERT_R02C"
if [[ -f "$CERT_R02C" ]] && (grep -Fq "e_alpha" "$CERT_R02C" || grep -Fq "e_beta" "$CERT_R02C"); then
  echo "FAIL [R1-02c-no-cert]: mutually recursive enum payload array LHS fns must NOT receive a cert!"
  cat "$CERT_R02C"
  fail=$((fail + 1))
else
  echo "PASS [R1-02c-no-cert] (zero cert entries for enum-payload LHS subscript mutual recursion)"
  pass=$((pass + 1))
fi

cat > "$WORK/r1_02_lhs_no_alloc.kova" <<'EOF'
fn alloc_idx(n: u32) usize {
    let s: String = "v=${n}"
    if s.len() > 0 {
        return 0
    }
    return 0
}

//@ no_alloc
pub fn bad_no_alloc_lhs(n: u32) u32 {
    var arr: [4]u32 = [0, 0, 0, 0]
    arr[alloc_idx(n)] = 1
    return arr[0]
}
EOF
run_expect "R1-02d-lhs-no-alloc-refuted" 1 "[no-alloc]" "$WORK/r1_02_lhs_no_alloc.kova"

cat > "$WORK/r1_02_lhs_nonrec_ok.kova" <<'EOF'
//@ ensures result == n % 4 && result < 4
pub fn safe_idx(n: u32) usize {
    return usize(n % 4)
}

//@ ensures result == 9
pub fn nonrec_lhs_ok(n: u32) u32 {
    var arr: [4]u32 = [0, 0, 0, 0]
    let i: usize = safe_idx(n)
    arr[safe_idx(n)] = 9
    return arr[i]
}
EOF
CERT_R02E="$WORK/r1_02e.kproof"
run_expect "R1-02e-lhs-nonrec-proved" 0 "EMITTED 2 proved function certificate(s)" "$WORK/r1_02_lhs_nonrec_ok.kova" --emit-proof-cert="$CERT_R02E"
if [[ -f "$CERT_R02E" ]] && grep -Fq "nonrec_lhs_ok" "$CERT_R02E"; then
  echo "PASS [R1-02e-cert-ok] (non-recursive LHS subscript function proved & certified)"
  pass=$((pass + 1))
else
  echo "FAIL [R1-02e-cert-ok]: expected nonrec_lhs_ok in $CERT_R02E"
  fail=$((fail + 1))
fi

# ==============================================================================
# 3. R1-03: Float array equality (standalone, struct, payload enum) + NaN parity
# ==============================================================================
echo "=== 3. R1-03: Float array equality under IEEE-754 NaN (Z3 + cvc5) ==="

cat > "$WORK/r1_03_enum_nan_refute.kova" <<'EOF'
import std

pub enum Msg implements std::Equality {
    Empty,
    Vec {
        xs: [2]f64,
    },
}

//@ ensures result == true
pub fn (m: Msg).enum_farr_refl_bug() bool {
    return m == m
}
EOF
run_expect "R1-03a-enum-farr-nan-refuted" 1 "REFUTED" "$WORK/r1_03_enum_nan_refute.kova"

cat > "$WORK/r1_03_enum_contract_nan_refute.kova" <<'EOF'
import std

pub enum Msg implements std::Equality {
    Empty,
    Vec {
        xs: [2]f64,
    },
}

//@ ensures m == m
pub fn (m: Msg).enum_farr_contract_refl_bug() u32 {
    return 0
}
EOF
run_expect "R1-03b-enum-farr-contract-nan-refuted" 1 "REFUTED" "$WORK/r1_03_enum_contract_nan_refute.kova"

cat > "$WORK/r1_03_struct_nan_refute.kova" <<'EOF'
import std

pub struct Vec2 implements std::Equality {
    pub xs: [2]f64,
}

//@ ensures result == true
pub fn (v: Vec2).struct_farr_refl_bug() bool {
    return v == v
}
EOF
run_expect "R1-03c-struct-farr-nan-refuted" 1 "REFUTED" "$WORK/r1_03_struct_nan_refute.kova"

cat > "$WORK/r1_03_standalone_nan_refute.kova" <<'EOF'
//@ ensures result == true
pub fn standalone_farr_refl_bug(xs: [2]f64) bool {
    return xs == xs
}
EOF
run_expect "R1-03d-standalone-farr-nan-refuted" 1 "REFUTED" "$WORK/r1_03_standalone_nan_refute.kova"

cat > "$WORK/r1_03_store_nan_refute.kova" <<'EOF'
//@ requires forall i in 0..2: xs[i].is_finite()
//@ ensures result == true
pub fn store_nan_breaks_refl(xs: [2]f64) bool {
    var ys: [2]f64 = xs
    ys[0] = f64.NAN
    return ys == ys
}
EOF
run_expect "R1-03e-store-nan-breaks-refl-refuted" 1 "REFUTED" "$WORK/r1_03_store_nan_refute.kova"

cat > "$WORK/r1_03_finite_proved.kova" <<'EOF'
import std

pub enum Msg implements std::Equality {
    Empty,
    Vec {
        xs: [2]f64,
    },
}

pub struct Vec2 implements std::Equality {
    pub xs: [2]f64,
}

//@ requires m == Msg.Vec ==> (forall i in 0..2: m.xs[i].is_finite())
//@ ensures result == true && m == m
pub fn (m: Msg).enum_farr_finite_ok() bool {
    return m == m
}

//@ requires forall i in 0..2: v.xs[i].is_finite()
//@ ensures result == true && v == v
pub fn (v: Vec2).struct_farr_finite_ok() bool {
    return v == v
}

//@ requires forall i in 0..2: xs[i].is_finite()
//@ ensures result == true && xs == xs
pub fn standalone_farr_finite_ok(xs: [2]f64) bool {
    return xs == xs
}

//@ ensures result == true
pub fn inf_farr_eq_ok() bool {
    let m: Msg = Msg.Vec{ xs: [f64.INF, -f64.INF] }
    return m == m
}

//@ ensures result == false
pub fn nan_farr_eq_is_false() bool {
    let m: Msg = Msg.Vec{ xs: [f64.NAN, 1.0] }
    return m == m
}
EOF
run_expect "R1-03f-finite-and-ieee-array-eq-proved" 0 "PROVED" "$WORK/r1_03_finite_proved.kova"

# Native Kova execution parity for R1-03 (float array in payload enum & struct)
mkdir -p "$WORK/native_r1_03/src"
cat > "$WORK/native_r1_03/kova.toml" <<'EOF'
name = "native_r1_03"
version = "0.1.0"
EOF
cat > "$WORK/native_r1_03/src/main.kova" <<'EOF'
import std
import std::stdout

pub enum Msg implements std::Equality {
    Empty,
    Vec {
        xs: [2]f64,
    },
}

pub struct Vec2 implements std::Equality {
    pub xs: [2]f64,
}

fn main(io: std::Io) !std::IoError {
    let m_nan: Msg = Msg.Vec{ xs: [f64.NAN, 1.0] }
    let m_inf: Msg = Msg.Vec{ xs: [f64.INF, -f64.INF] }
    let m_fin: Msg = Msg.Vec{ xs: [1.5, 2.5] }
    let s_nan = Vec2{ xs: [1.0, f64.NAN] }
    let s_fin = Vec2{ xs: [1.0, 2.0] }
    let ok: bool = (
        !(m_nan == m_nan)
        && (m_nan != m_nan)
        && (m_inf == m_inf)
        && (m_fin == m_fin)
        && !(s_nan == s_nan)
        && (s_fin == s_fin)
    )
    if ok {
        try stdout::print("R1_03_NATIVE_OK\n", io)
    } else {
        try stdout::print("R1_03_NATIVE_FAIL\n", io)
    }
}
EOF
set +e
n03_build=$(cd "$WORK/native_r1_03" && kova build --release 2>&1)
n03_brc=$?
n03_out=""
if [[ "$n03_brc" -eq 0 ]]; then
  n03_out=$("$WORK/native_r1_03/kova-out/release/native_r1_03" 2>&1)
fi
set -e
if [[ "$n03_brc" -eq 0 && "$n03_out" == "R1_03_NATIVE_OK" ]]; then
  echo "PASS [R1-03g-native-parity] ($n03_out)"
  pass=$((pass + 1))
else
  echo "FAIL [R1-03g-native-parity]: build_rc=$n03_brc out='$n03_out'"
  echo "$n03_build" | sed 's/^/  /'
  fail=$((fail + 1))
fi

echo ""
echo "=== DELTA R1 SOUNDNESS SUMMARY: ${pass} passed, ${fail} failed ==="
if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
