#!/usr/bin/env bash
# Delta Review R7 & R8 Regression Suite for `kprove --emit-tests`:
#   R7-05: Optional/nullable float (`?f64` / `?f32`) equality, inequality, mixed-width
#          comparison, NaN/null IEEE-754 semantics, and guarded ordering in `--emit-tests`,
#          verified under BOTH `kova test --sanitize` and `kova test --release` plus negative controls.
#   R6-03 (partial): Nullable `?f64` / `?f32` predicates (`.is_finite()`, `.is_nan()`,
#          `.is_infinite()`) in `--emit-tests` (including struct invariants & helper calls),
#          verified under BOTH `--sanitize` and `--release`, plus fail-closed checks on
#          unguarded optional ordering / negated predicates / arithmetic / unknown methods.
#   R8-06: Hygienic, structurally tracked float helper emission (zero substring scanning,
#          collision-free `__kprove_gen_*` naming against user functions/types/consts,
#          and zero stale helper/import leakage from skipped functions).
#   R8-07: Linear scaling of `--emit-tests` on 4,000 `f64` functions vs 4,000 `u64` control
#          (eliminates O(N^2) per-function cloning of `unit_float_fns`).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"
RUN_DIFF="$ROOT/run_diff_test.sh"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/kprove_delta_r7_r8_XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

pass=0
fail=0

ok() {
  echo "PASS [$1]${2:+ $2}"
  pass=$((pass + 1))
}

bad() {
  echo "FAIL [$1]: $2" >&2
  fail=$((fail + 1))
}

# ==============================================================================
# 1. R7-05: Optional/nullable float (`?f64` / `?f32`) equality & guarded ordering
# ==============================================================================
echo "=== 1. R7-05: Optional/nullable float equality, NaN/null semantics & ordering ==="

PKG_R7="$WORK/r7_05_pkg"
mkdir -p "$PKG_R7/src"
cat > "$PKG_R7/kova.toml" <<'EOF'
name = "r7_05_opt_float_eq"
version = "0.1.0"
EOF
cat > "$PKG_R7/src/opt_eq.kova" <<'EOF'
//@ ensures result == null || result == f64.MAX
pub fn ret_opt_f64_max(flag: bool) ?f64 {
    if flag {
        return f64.MAX
    }
    return null
}

//@ ensures result == f64.MAX || result == null
pub fn rev_opt_f64_max(flag: bool) ?f64 {
    if flag {
        return f64.MAX
    }
    return null
}

//@ ensures result == f64.MAX
pub fn always_some_f64_max() ?f64 {
    return f64.MAX
}

//@ ensures result == f32.MAX
pub fn always_some_f32_max() ?f32 {
    return f32.MAX
}

//@ ensures result == null || result == f32.MIN
pub fn ret_opt_f32_min(flag: bool) ?f32 {
    if flag {
        return -f32.MAX
    }
    return null
}

//@ ensures result == null || result != result
pub fn ret_opt_f64_nan_ne_self(flag: bool) ?f64 {
    if flag {
        return f64.NAN
    }
    return null
}

//@ ensures !(result == f64.NAN)
pub fn ret_opt_f64_never_eq_nan(flag: bool) ?f64 {
    if flag {
        return f64.NAN
    }
    return null
}

//@ requires x != null && x == f64.MAX
//@ ensures result == f64.MAX && f64.MAX == result && result == x
pub fn take_opt_f64_max(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x == f32.MAX
//@ ensures result == f32.MAX && f32.MAX == result && result == x
pub fn take_opt_f32_max(x: ?f32) ?f32 {
    return x
}

//@ requires x == null
//@ ensures result == null && result == x && !(result != x) && !(result == 0.0)
pub fn take_opt_f64_null(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x >= f64.MIN && x <= f64.MAX
//@ ensures result != null && result >= f64.MIN && result <= f64.MAX && result == x
pub fn guarded_opt_f64_order(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x >= f32.MIN && x <= f32.MAX
//@ ensures result == null || (result >= f32.MIN && result <= f32.MAX)
pub fn guarded_opt_f32_order(x: ?f32) ?f32 {
    return x
}

//@ ensures result == f32.MAX && !(result == f64.MAX)
pub fn mixed_opt_f32_vs_f64_max() ?f32 {
    return f32.MAX
}

//@ requires x != null && x == 1.0
//@ ensures result == 1.0 && x < f64.MAX
pub fn mixed_opt_f32_lt_f64_max(x: ?f32) ?f32 {
    return x
}

//@ ensures result == f64.MAX
pub fn helper_opt_max() ?f64 {
    return f64.MAX
}

//@ ensures result == helper_opt_max()
pub fn call_helper_opt_max() ?f64 {
    return helper_opt_max()
}
EOF

set +e
R7_SMT="$("$KPROVE" --solver=both --no-cache "$PKG_R7/src/opt_eq.kova" 2>&1)"
R7_SMT_RC=$?
set -e
if [[ $R7_SMT_RC -eq 0 ]] && grep -Fq "PROVED" <<< "$R7_SMT"; then
  ok "R7-05a-smt-proved-z3-cvc5"
else
  bad "R7-05a-smt-proved-z3-cvc5" "rc=$R7_SMT_RC out=$R7_SMT"
fi

set +e
R7_EMIT="$("$KPROVE" --json --emit-tests="$PKG_R7/src/opt_eq_prop.test.kova" --seed=7051 "$PKG_R7/src/opt_eq.kova" 2>&1)"
R7_EMIT_RC=$?
set -e
if [[ $R7_EMIT_RC -eq 0 ]] && python3 - "$R7_EMIT" "$PKG_R7/src/opt_eq_prop.test.kova" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "emit_tests" and d["status"] == "ok" and d["exit_code"] == 0, d
assert d["generated"] == 16 and d["untranslated_assertions"] == 0 and d["skipped_fns"] == 0, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
assert "fn kprove_feq<" not in code, "legacy non-hygienic helper kprove_feq emitted"
for needle in ("__kprove_gen_opt_feq", "__kprove_gen_opt_fne", "__kprove_gen_opt_f32_to_f64"):
    assert needle in code, f"missing expected optional helper {needle}"
PY
then
  ok "R7-05b-emit-tests-zero-drops-and-hygienic-opt-helpers"
else
  bad "R7-05b-emit-tests-zero-drops-and-hygienic-opt-helpers" "rc=$R7_EMIT_RC json=$R7_EMIT"
fi

set +e
R7_SAN="$(cd "$PKG_R7" && kova test --sanitize 2>&1)"
R7_SAN_RC=$?
R7_REL="$(cd "$PKG_R7" && kova test --release 2>&1)"
R7_REL_RC=$?
set -e
if [[ $R7_SAN_RC -eq 0 && $R7_REL_RC -eq 0 ]] \
  && grep -Fq "17 passed, 0 failed" <<< "$R7_SAN" \
  && grep -Fq "17 passed, 0 failed" <<< "$R7_REL"; then
  ok "R7-05c-kova-test-sanitize-and-release-17-of-17"
else
  bad "R7-05c-kova-test-sanitize-and-release-17-of-17" "san=$R7_SAN_RC rel=$R7_REL_RC
SAN: $R7_SAN
REL: $R7_REL"
fi

# Negative control: buggy ?f64 functions MUST fail generated tests on BOTH --sanitize & --release
PKG_R7_NEG="$WORK/r7_05_neg"
mkdir -p "$PKG_R7_NEG/src"
cat > "$PKG_R7_NEG/kova.toml" <<'EOF'
name = "r7_05_neg"
version = "0.1.0"
EOF
cat > "$PKG_R7_NEG/src/neg.kova" <<'EOF'
//@ ensures result == f64.MAX
pub fn buggy_null_vs_max() ?f64 {
    return null
}

//@ ensures result == null || result == result
pub fn buggy_opt_nan_refl() ?f64 {
    return f64.NAN
}

//@ requires x == null
//@ ensures result != x
pub fn buggy_null_ne_null(x: ?f64) ?f64 {
    return x
}
EOF
set +e
R7_NEG_EMIT="$("$KPROVE" --json --emit-tests="$PKG_R7_NEG/src/neg_prop.test.kova" --seed=7052 "$PKG_R7_NEG/src/neg.kova" 2>&1)"
R7_NEG_EMIT_RC=$?
R7_NEG_SAN="$(cd "$PKG_R7_NEG" && kova test --sanitize 2>&1)"
R7_NEG_SAN_RC=$?
R7_NEG_REL="$(cd "$PKG_R7_NEG" && kova test --release 2>&1)"
R7_NEG_REL_RC=$?
set -e
if [[ $R7_NEG_EMIT_RC -eq 0 && $R7_NEG_SAN_RC -ne 0 && $R7_NEG_REL_RC -ne 0 ]] \
  && grep -Fq "1 passed, 3 failed" <<< "$R7_NEG_SAN" \
  && grep -Fq "1 passed, 3 failed" <<< "$R7_NEG_REL"; then
  ok "R7-05d-negative-control-catches-null-and-nan-bugs"
else
  bad "R7-05d-negative-control-catches-null-and-nan-bugs" "emit=$R7_NEG_EMIT_RC san=$R7_NEG_SAN_RC rel=$R7_NEG_REL_RC
SAN: $R7_NEG_SAN
REL: $R7_NEG_REL"
fi

set +e
R7_DIFF="$(bash "$RUN_DIFF" --seed=7053 "$PKG_R7/src/opt_eq.kova" 2>&1)"
R7_DIFF_RC=$?
set -e
if [[ $R7_DIFF_RC -eq 0 ]] && grep -Fq "DIFFERENTIAL PASS" <<< "$R7_DIFF"; then
  ok "R7-05e-run-diff-test-sh-opt-floats"
else
  bad "R7-05e-run-diff-test-sh-opt-floats" "rc=$R7_DIFF_RC out=$R7_DIFF"
fi

# ==============================================================================
# 2. R6-03 partial: Nullable `?f64` / `?f32` predicates & fail-closed checks
# ==============================================================================
echo "=== 2. R6-03 partial: Optional float predicates & fail-closed untranslated checks ==="

PKG_R6="$WORK/r6_03_opt_pkg"
mkdir -p "$PKG_R6/src"
cat > "$PKG_R6/kova.toml" <<'EOF'
name = "r6_03_opt_pred"
version = "0.1.0"
EOF
cat > "$PKG_R6/src/opt_pred.kova" <<'EOF'
//@ invariant x == null || x.is_finite()
pub struct OptFiniteBox {
    pub x: ?f64,
}

//@ invariant y == null || y.is_finite()
pub struct OptFiniteBox32 {
    pub y: ?f32,
}

//@ ensures result == null || result.is_finite()
pub fn ret_opt_f64_finite(flag: bool) ?f64 {
    if flag {
        return 1.5
    }
    return null
}

//@ ensures result == null || result.is_finite()
pub fn ret_opt_f32_finite(flag: bool) ?f32 {
    if flag {
        return 1.5
    }
    return null
}

//@ ensures result == null || !result.is_nan()
pub fn ret_opt_f64_not_nan_guarded(flag: bool) ?f64 {
    if flag {
        return f64.MAX
    }
    return null
}

//@ ensures result.is_finite()
pub fn always_some_f64_finite() ?f64 {
    return 42.0
}

//@ ensures result.is_nan()
pub fn always_some_f64_nan() ?f64 {
    return f64.NAN
}

//@ ensures result.is_infinite()
pub fn always_some_f64_inf() ?f64 {
    return f64.INF
}

//@ requires x != null && x.is_finite()
//@ ensures result != null && result.is_finite() && result == x
pub fn id_opt_f64_finite(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x.is_finite()
//@ ensures result != null && result.is_finite() && result == x
pub fn id_opt_f32_finite(x: ?f32) ?f32 {
    return x
}

//@ requires x != null && x.is_nan()
//@ ensures result != null && result.is_nan() && result != result
pub fn id_opt_f64_nan(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x.is_infinite()
//@ ensures result != null && result.is_infinite() && result == x
pub fn id_opt_f64_inf(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x.is_nan()
//@ ensures result != null && result.is_nan()
pub fn id_opt_f32_nan(x: ?f32) ?f32 {
    return x
}

//@ requires x != null && x.is_infinite()
//@ ensures result != null && result.is_infinite() && result == x
pub fn id_opt_f32_inf(x: ?f32) ?f32 {
    return x
}

//@ ensures result == b.x && (result == null || result.is_finite())
pub fn (b: OptFiniteBox).read_opt_box() ?f64 {
    return b.x
}

//@ ensures result == b.y && (result == null || result.is_finite())
pub fn (b: OptFiniteBox32).read_opt_box32() ?f32 {
    return b.y
}

//@ ensures result == null || result.is_finite()
pub fn call_opt_finite_helper(flag: bool) ?f64 {
    return ret_opt_f64_finite(flag)
}
EOF

set +e
R6_SMT="$("$KPROVE" --solver=both --no-cache "$PKG_R6/src/opt_pred.kova" 2>&1)"
R6_SMT_RC=$?
R6_EMIT="$("$KPROVE" --json --emit-tests="$PKG_R6/src/opt_pred_prop.test.kova" --seed=6031 "$PKG_R6/src/opt_pred.kova" 2>&1)"
R6_EMIT_RC=$?
set -e
if [[ $R6_SMT_RC -eq 0 && $R6_EMIT_RC -eq 0 ]] && python3 - "$R6_EMIT" "$PKG_R6/src/opt_pred_prop.test.kova" <<'PY'
import json, re, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "emit_tests" and d["status"] == "ok" and d["exit_code"] == 0, d
assert d["generated"] == 15 and d["untranslated_assertions"] == 0 and d["skipped_fns"] == 0, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
for forbidden in (r"\.is_finite\s*\(", r"\.is_nan\s*\(", r"\.is_infinite\s*\("):
    assert not re.search(forbidden, code), f"forbidden raw method call {forbidden} in generated test"
for required in (
    "import std::math",
    "__kprove_gen_opt_is_finite",
    "__kprove_gen_opt_is_nan",
    "__kprove_gen_opt_is_inf",
):
    assert required in code, f"missing expected lowering {required}"
PY
then
  ok "R6-03-opt-a-smt-and-emit-tests-valid-opt-predicates"
else
  bad "R6-03-opt-a-smt-and-emit-tests-valid-opt-predicates" "smt=$R6_SMT_RC emit=$R6_EMIT_RC out=$R6_EMIT"
fi

set +e
R6_SAN="$(cd "$PKG_R6" && kova test --sanitize 2>&1)"
R6_SAN_RC=$?
R6_REL="$(cd "$PKG_R6" && kova test --release 2>&1)"
R6_REL_RC=$?
set -e
if [[ $R6_SAN_RC -eq 0 && $R6_REL_RC -eq 0 ]] \
  && grep -Fq "16 passed, 0 failed" <<< "$R6_SAN" \
  && grep -Fq "16 passed, 0 failed" <<< "$R6_REL"; then
  ok "R6-03-opt-b-kova-test-sanitize-and-release-16-of-16"
else
  bad "R6-03-opt-b-kova-test-sanitize-and-release-16-of-16" "san=$R6_SAN_RC rel=$R6_REL_RC
SAN: $R6_SAN
REL: $R6_REL"
fi

# Negative control for optional predicates
PKG_R6_NEG="$WORK/r6_03_opt_neg"
mkdir -p "$PKG_R6_NEG/src"
cat > "$PKG_R6_NEG/kova.toml" <<'EOF'
name = "r6_03_opt_neg"
version = "0.1.0"
EOF
cat > "$PKG_R6_NEG/src/pred_neg.kova" <<'EOF'
//@ ensures result.is_finite()
pub fn buggy_null_not_finite() ?f64 {
    return null
}

//@ ensures result == null || result.is_finite()
pub fn buggy_inf_not_finite() ?f64 {
    return f64.INF
}

//@ ensures result == null || result.is_finite()
pub fn buggy_nan_not_finite() ?f64 {
    return f64.NAN
}
EOF
set +e
R6_NEG_EMIT="$("$KPROVE" --json --emit-tests="$PKG_R6_NEG/src/pred_neg_prop.test.kova" --seed=6032 "$PKG_R6_NEG/src/pred_neg.kova" 2>&1)"
R6_NEG_EMIT_RC=$?
R6_NEG_SAN="$(cd "$PKG_R6_NEG" && kova test --sanitize 2>&1)"
R6_NEG_SAN_RC=$?
R6_NEG_REL="$(cd "$PKG_R6_NEG" && kova test --release 2>&1)"
R6_NEG_REL_RC=$?
set -e
if [[ $R6_NEG_EMIT_RC -eq 0 && $R6_NEG_SAN_RC -ne 0 && $R6_NEG_REL_RC -ne 0 ]] \
  && grep -Fq "1 passed, 3 failed" <<< "$R6_NEG_SAN" \
  && grep -Fq "1 passed, 3 failed" <<< "$R6_NEG_REL"; then
  ok "R6-03-opt-c-negative-control-catches-null-inf-nan"
else
  bad "R6-03-opt-c-negative-control-catches-null-inf-nan" "emit=$R6_NEG_EMIT_RC san=$R6_NEG_SAN_RC rel=$R6_NEG_REL_RC"
fi

# Fail-closed check: unguarded optional ordering, unguarded negated predicate, unguarded opt arith, bad method
PKG_FC="$WORK/r6_03_opt_fc"
mkdir -p "$PKG_FC/src"
cat > "$PKG_FC/kova.toml" <<'EOF'
name = "r6_03_opt_fc"
version = "0.1.0"
EOF
cat > "$PKG_FC/src/opt_fc.kova" <<'EOF'
//@ ensures result > 0.0
pub fn unguarded_opt_gt() ?f64 {
    return 1.0
}

//@ ensures !result.is_nan()
pub fn unguarded_opt_neg_nan() ?f64 {
    return 1.0
}

//@ ensures (result + 1.0) == 2.0
pub fn unguarded_opt_add() ?f64 {
    return 1.0
}

//@ ensures result.bogus_opt_method()
pub fn bad_opt_method() ?f64 {
    return 1.0
}

//@ ensures result == null || result.is_finite()
pub fn valid_opt_fn(flag: bool) ?f64 {
    if flag {
        return 1.0
    }
    return null
}
EOF
set +e
FC_OUT="$("$KPROVE" --json --emit-tests="$PKG_FC/src/opt_fc_prop.test.kova" "$PKG_FC/src/opt_fc.kova" 2>&1)"
FC_RC=$?
FC_SAN="$(cd "$PKG_FC" && kova test --sanitize 2>&1)"
FC_SAN_RC=$?
FC_REL="$(cd "$PKG_FC" && kova test --release 2>&1)"
FC_REL_RC=$?
set -e
if [[ $FC_RC -eq 3 && $FC_SAN_RC -eq 0 && $FC_REL_RC -eq 0 ]] && python3 - "$FC_OUT" "$PKG_FC/src/opt_fc_prop.test.kova" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "emit_tests" and d["status"] == "error" and d["code"] == 3, d
assert d["generated"] == 1 and d["untranslated_assertions"] == 4 and d["skipped_fns"] == 4, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
assert "bogus_opt_method" not in code, code
PY
then
  ok "R6-03-opt-d-fail-closed-unsupported-optional-constructs"
else
  bad "R6-03-opt-d-fail-closed-unsupported-optional-constructs" "fc=$FC_RC san=$FC_SAN_RC rel=$FC_REL_RC out=$FC_OUT"
fi

# ==============================================================================
# 3. R8-06: Hygienic, structurally tracked float helper emission (no collisions)
# ==============================================================================
echo "=== 3. R8-06: Hygienic helper naming & structural demand tracking ==="

# 3a: Integer-only file with functions literally named kprove_f* + __kprove_gen_feq + tricky string literal
PKG_INT_COL="$WORK/r8_06_int_only"
mkdir -p "$PKG_INT_COL/src"
cat > "$PKG_INT_COL/kova.toml" <<'EOF'
name = "r8_06_int_only"
version = "0.1.0"
EOF
cat > "$PKG_INT_COL/src/int_col.kova" <<'EOF'
//@ ensures result == (a == b)
pub fn kprove_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == (a != b)
pub fn kprove_fne(a: u64, b: u64) bool {
    return a != b
}

//@ ensures result == (a < b)
pub fn kprove_flt(a: u64, b: u64) bool {
    return a < b
}

//@ ensures result == (a <= b)
pub fn kprove_fle(a: u64, b: u64) bool {
    return a <= b
}

//@ ensures result == (a > b)
pub fn kprove_fgt(a: u64, b: u64) bool {
    return a > b
}

//@ ensures result == (a >= b)
pub fn kprove_fge(a: u64, b: u64) bool {
    return a >= b
}

//@ ensures result == (a == b)
pub fn __kprove_gen_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == kprove_feq(a, b) && result == __kprove_gen_feq(a, b)
pub fn call_user_named_helpers(a: u64, b: u64) bool {
    return kprove_feq(a, b)
}

//@ ensures result == "math::is_finite(x) kprove_feq(a, b) __kprove_gen_feq(a, b)"
pub fn string_with_helper_tokens() String {
    return "math::is_finite(x) kprove_feq(a, b) __kprove_gen_feq(a, b)"
}
EOF
set +e
R8A_EMIT="$("$KPROVE" --json --emit-tests="$PKG_INT_COL/src/int_col_prop.test.kova" --seed=8061 "$PKG_INT_COL/src/int_col.kova" 2>&1)"
R8A_EMIT_RC=$?
R8A_SAN="$(cd "$PKG_INT_COL" && kova test --sanitize 2>&1)"
R8A_SAN_RC=$?
R8A_REL="$(cd "$PKG_INT_COL" && kova test --release 2>&1)"
R8A_REL_RC=$?
set -e
if [[ $R8A_EMIT_RC -eq 0 && $R8A_SAN_RC -eq 0 && $R8A_REL_RC -eq 0 ]] \
  && grep -Fq "10 passed, 0 failed" <<< "$R8A_SAN" \
  && grep -Fq "10 passed, 0 failed" <<< "$R8A_REL" \
  && python3 - "$R8A_EMIT" "$PKG_INT_COL/src/int_col_prop.test.kova" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["generated"] == 9 and d["untranslated_assertions"] == 0 and d["skipped_fns"] == 0, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
assert "import std::math" not in code, "false import std::math emitted on integer-only file"
assert "import std\n" not in code, "false import std emitted on integer-only file"
assert "fn __kprove_gen_" not in code, "false float helper emitted on integer-only file"
assert "fn kprove_feq" not in code, "legacy kprove_feq emitted"
PY
then
  ok "R8-06a-integer-only-collision-and-literal-immunity"
else
  bad "R8-06a-integer-only-collision-and-literal-immunity" "emit=$R8A_EMIT_RC san=$R8A_SAN_RC rel=$R8A_REL_RC
EMIT: $R8A_EMIT
SAN: $R8A_SAN"
fi

# 3b: Mixed file: user fn kprove_feq + user fn __kprove_gen_feq + user fn __kprove_gen_opt_feq + real float & opt-float contracts
PKG_MIX_COL="$WORK/r8_06_mixed"
mkdir -p "$PKG_MIX_COL/src"
cat > "$PKG_MIX_COL/kova.toml" <<'EOF'
name = "r8_06_mixed"
version = "0.1.0"
EOF
cat > "$PKG_MIX_COL/src/mixed_col.kova" <<'EOF'
//@ ensures result == (a == b)
pub fn __kprove_gen_opt_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == (a == b)
pub fn kprove_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == (a == b)
pub fn __kprove_gen_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == kprove_feq(a, b) && result == __kprove_gen_feq(a, b) && result == __kprove_gen_opt_feq(a, b)
pub fn call_user_feqs(a: u64, b: u64) bool {
    return kprove_feq(a, b)
}

//@ requires x.is_finite()
//@ ensures result == x && result.is_finite()
pub fn real_float_eq(x: f64) f64 {
    return x
}

//@ ensures result == null || result == f64.MAX
pub fn real_opt_float_eq(flag: bool) ?f64 {
    if flag {
        return f64.MAX
    }
    return null
}
EOF
set +e
R8B_EMIT="$("$KPROVE" --json --emit-tests="$PKG_MIX_COL/src/mixed_col_prop.test.kova" --seed=8062 "$PKG_MIX_COL/src/mixed_col.kova" 2>&1)"
R8B_EMIT_RC=$?
R8B_SAN="$(cd "$PKG_MIX_COL" && kova test --sanitize 2>&1)"
R8B_SAN_RC=$?
R8B_REL="$(cd "$PKG_MIX_COL" && kova test --release 2>&1)"
R8B_REL_RC=$?
set -e
if [[ $R8B_EMIT_RC -eq 0 && $R8B_SAN_RC -eq 0 && $R8B_REL_RC -eq 0 ]] \
  && grep -Fq "7 passed, 0 failed" <<< "$R8B_SAN" \
  && grep -Fq "7 passed, 0 failed" <<< "$R8B_REL" \
  && python3 - "$R8B_EMIT" "$PKG_MIX_COL/src/mixed_col_prop.test.kova" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["generated"] == 6 and d["untranslated_assertions"] == 0 and d["skipped_fns"] == 0, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
assert "fn __kprove_gen_feq_1<" in code, "expected suffixed __kprove_gen_feq_1 to avoid user collision"
assert "fn __kprove_gen_opt_feq_1<" in code, "expected suffixed __kprove_gen_opt_feq_1 to avoid user collision"
PY
then
  ok "R8-06b-mixed-user-collisions-suffixed-cleanly"
else
  bad "R8-06b-mixed-user-collisions-suffixed-cleanly" "emit=$R8B_EMIT_RC san=$R8B_SAN_RC rel=$R8B_REL_RC
EMIT: $R8B_EMIT
SAN: $R8B_SAN"
fi

# 3c: Skipped float function must NOT leak stale demand flags/imports
PKG_STALE="$WORK/r8_06_stale"
mkdir -p "$PKG_STALE/src"
cat > "$PKG_STALE/kova.toml" <<'EOF'
name = "r8_06_stale"
version = "0.1.0"
EOF
cat > "$PKG_STALE/src/stale.kova" <<'EOF'
//@ requires x.is_finite()
//@ ensures result == x
//@ ensures forall i in 0..2: true
pub fn skipped_float_with_quant(x: f64) f64 {
    return x
}

//@ ensures result == x
pub fn kept_u64(x: u64) u64 {
    return x
}
EOF
set +e
R8C_EMIT="$("$KPROVE" --json --emit-tests="$PKG_STALE/src/stale_prop.test.kova" "$PKG_STALE/src/stale.kova" 2>&1)"
R8C_EMIT_RC=$?
R8C_SAN="$(cd "$PKG_STALE" && kova test --sanitize 2>&1)"
R8C_SAN_RC=$?
R8C_REL="$(cd "$PKG_STALE" && kova test --release 2>&1)"
R8C_REL_RC=$?
set -e
if [[ $R8C_EMIT_RC -eq 3 && $R8C_SAN_RC -eq 0 && $R8C_REL_RC -eq 0 ]] \
  && grep -Fq "2 passed, 0 failed" <<< "$R8C_SAN" \
  && grep -Fq "2 passed, 0 failed" <<< "$R8C_REL" \
  && python3 - "$PKG_STALE/src/stale_prop.test.kova" <<'PY'
import sys
code = open(sys.argv[1], "r", encoding="utf-8").read()
assert "import std::math" not in code, "stale import std::math leaked from skipped fn"
assert "import std\n" not in code, "stale import std leaked from skipped fn"
assert "__kprove_gen_" not in code, "stale helper leaked from skipped fn"
PY
then
  ok "R8-06c-skipped-fn-no-stale-demand-leakage"
else
  bad "R8-06c-skipped-fn-no-stale-demand-leakage" "emit=$R8C_EMIT_RC san=$R8C_SAN_RC rel=$R8C_REL_RC"
fi

# ==============================================================================
# 4. R8-07: Linear scaling on 4,000 f64 functions vs 4,000 u64 control
# ==============================================================================
echo "=== 4. R8-07: --emit-tests 4,000 f64 vs 4,000 u64 linear-scaling check ==="

set +e
R8_07_OUT="$(python3 - "$KPROVE" "$WORK" <<'PY'
import json, pathlib, platform, resource, statistics, subprocess, sys, time

kprove = sys.argv[1]
work = pathlib.Path(sys.argv[2]) / "r8_07_perf"
work.mkdir(parents=True, exist_ok=True)

def make_fixture(path: pathlib.Path, ty: str, n: int) -> None:
    if ty == "f64":
        lines = [
            f"//@ requires x.is_finite()\n//@ ensures result == x\npub fn f_{i}(x: f64) f64 {{ return x }}\n"
            for i in range(n)
        ]
    else:
        lines = [
            f"//@ requires x < 1000\n//@ ensures result == x\npub fn u_{i}(x: u64) u64 {{ return x }}\n"
            for i in range(n)
        ]
    path.write_text("\n".join(lines), encoding="utf-8")

def run_once(src: pathlib.Path, out: pathlib.Path, want_n: int) -> tuple[float, float, float]:
    t0 = time.perf_counter()
    if platform.system() == "Darwin" and pathlib.Path("/usr/bin/time").is_file():
        p = subprocess.run(
            ["/usr/bin/time", "-l", kprove, "--json", f"--emit-tests={out}", str(src)],
            capture_output=True, text=True,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0
        assert p.returncode == 0, f"rc={p.returncode}: {p.stdout} {p.stderr}"
        d = json.loads(p.stdout.strip())
        assert d["generated"] == want_n and d["untranslated_assertions"] == 0, d
        user_s = sys_s = 0.0
        rss_bytes = 0
        for line in p.stderr.splitlines():
            s = line.strip()
            if "real" in s and "user" in s and "sys" in s:
                toks = s.split()
                for idx, tok in enumerate(toks):
                    if tok == "user":
                        user_s = float(toks[idx - 1])
                    elif tok == "sys":
                        sys_s = float(toks[idx - 1])
            elif "maximum resident set size" in s:
                rss_bytes = int(s.split()[0])
        return (user_s + sys_s) * 1000.0, wall_ms, rss_bytes / (1024.0 * 1024.0)
    else:
        ru0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        p = subprocess.run(
            [kprove, "--json", f"--emit-tests={out}", str(src)],
            capture_output=True, text=True,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0
        ru1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        assert p.returncode == 0, f"rc={p.returncode}: {p.stdout} {p.stderr}"
        d = json.loads(p.stdout.strip())
        assert d["generated"] == want_n and d["untranslated_assertions"] == 0, d
        cpu_ms = ((ru1.ru_utime - ru0.ru_utime) + (ru1.ru_stime - ru0.ru_stime)) * 1000.0
        rss_mib = ru1.ru_maxrss / (1024.0 * 1024.0) if platform.system() == "Darwin" else ru1.ru_maxrss / 1024.0
        return cpu_ms, wall_ms, rss_mib

fixtures = [
    ("f64_1000", "f64", 1000),
    ("f64_2000", "f64", 2000),
    ("f64_4000", "f64", 4000),
    ("u64_4000", "u64", 4000),
]
paths = {}
for name, ty, n in fixtures:
    sp = work / f"{name}.kova"
    make_fixture(sp, ty, n)
    paths[name] = (sp, work / f"{name}.test.kova", n)

stats = {name: {"cpus": [], "walls": [], "rss": []} for name, _, _ in fixtures}
for _ in range(4):
    for name, _, _ in fixtures:
        sp, op, n = paths[name]
        cpu, wall, rss = run_once(sp, op, n)
        stats[name]["cpus"].append(round(cpu, 2))
        stats[name]["walls"].append(round(wall, 2))
        stats[name]["rss"].append(round(rss, 2))

meds = {}
for name, _, _ in fixtures:
    d = stats[name]
    meds[name] = (
        statistics.median(d["cpus"]),
        statistics.median(d["walls"]),
        statistics.median(d["rss"]),
    )
    print(f"  {name:10s}: cpu_med={meds[name][0]:6.1f} ms {d['cpus']} | wall_med={meds[name][1]:6.2f} ms | rss_med={meds[name][2]:5.2f} MiB")

f4_cpu = meds["f64_4000"][0]
u4_cpu = max(meds["u64_4000"][0], 1.0)
ratio = f4_cpu / u4_cpu
print(f"  ratio f64_4000 / u64_4000 CPU = {ratio:.2f}x")
assert ratio <= 1.35, f"R8-07 regression: f64_4000/u64_4000 CPU ratio {ratio:.2f}x > 1.35x"
PY
)"
R8_07_RC=$?
set -e
echo "$R8_07_OUT"
if [[ $R8_07_RC -eq 0 ]]; then
  ok "R8-07-f64-4000-vs-u64-4000-no-quadratic-clone"
else
  bad "R8-07-f64-4000-vs-u64-4000-no-quadratic-clone" "rc=$R8_07_RC"
fi

echo ""
echo "================================================================="
echo "DELTA R7/R8 REGRESSION SUMMARY: $pass passed, $fail failed"
echo "================================================================="
if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
