#!/usr/bin/env bash
# Stage 5A + 5B-shrink Verification Suite:
#   - Explicit Typed CFG Verification IR (--dump-vir)
#   - Zero-runtime-cost ghost state (//@ ghost let, //@ ghost x = ...)
#   - Reusable SMT-verified lemmas (//@ lemma, //@ use) with purity, acyclicity, K3 cert closure, and --affected
#   - Native property shrinking + deterministic --seed / --replay counterexample reproduction
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="$ROOT/kova-out/release/kprove"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/kprove-stage5.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

if [[ ! -x "$KPROVE" ]]; then
  echo "FAIL: $KPROVE not built; run kova build --release first" >&2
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
# 1. VIR (--dump-vir) + ghost state + loop ghost counter + branch merge + lemma + use
# ---------------------------------------------------------------------------
cat > "$TMP/ghost_lemma_ok.kova" <<'EOF'
//@ lemma
//@ requires a <= b
//@ requires c <= d
//@ requires a <= u32.MAX - c && b <= u32.MAX - d
//@ ensures a + c <= b + d
fn add_mono_lemma(a: u32, b: u32, c: u32, d: u32) bool {
    return a + c <= b + d
}

//@ requires a <= b && c <= d
//@ requires a <= 1000 && b <= 1000 && c <= 1000 && d <= 1000
//@ ensures result == (b + d) - (a + c)
fn use_add_mono(a: u32, b: u32, c: u32, d: u32) u32 {
    //@ use add_mono_lemma(a, b, c, d)
    return (b + d) - (a + c)
}

//@ ensures result <= 2000
pub fn safe_diff_entry(a: u32, b: u32, c: u32, d: u32) u32 {
    if a > b || c > d || a > 1000 || b > 1000 || c > 1000 || d > 1000 {
        return 0
    }
    return use_add_mono(a, b, c, d)
}

//@ ensures result <= 2000
pub fn ghost_loop_double(n: u32) u32 {
    var lim: u32 = n
    if lim > 1000 {
        lim = 1000
    }
    var i: u32 = 0
    var acc: u32 = 0
    //@ ghost let steps = 0
    //@ invariant i <= lim
    //@ invariant steps == i
    //@ invariant acc == steps * 2
    //@ decreases lim - i
    for i < lim {
        acc += 2
        i += 1
        //@ ghost steps = steps + 1
    }
    //@ assert steps == lim
    return acc
}

//@ requires x <= 100
//@ ensures result == g_out
fn ghost_branch_merge(x: u32, flag: bool) u32 {
    //@ ghost let g_out = 0
    var r: u32 = 0
    if flag {
        r = x + 1
        //@ ghost g_out = x + 1
    } else {
        r = x + 2
        //@ ghost g_out = x + 2
    }
    //@ assert r == g_out
    return r
}
EOF

# 1a. Check --dump-vir output structure
VIR_OUT="$("$KPROVE" --dump-vir --no-cache "$TMP/ghost_lemma_ok.kova" 2>&1)" || {
  echo "$VIR_OUT" >&2
  fail "S5-01: --dump-vir exited non-zero"
}
if echo "$VIR_OUT" | grep -q "VIR lemma add_mono_lemma" \
  && echo "$VIR_OUT" | grep -q "use_lemma add_mono_lemma" \
  && echo "$VIR_OUT" | grep -q "ghost_let steps" \
  && echo "$VIR_OUT" | grep -q "ghost_set steps" \
  && echo "$VIR_OUT" | grep -q "mod_ghosts=1" \
  && echo "$VIR_OUT" | grep -q "VIR fn ghost_branch_merge"; then
  pass "S5-01: --dump-vir emits structured CFG blocks, ghost_let/set, mod_ghosts, and use_lemma"
else
  echo "$VIR_OUT" >&2
  fail "S5-01: --dump-vir missing expected VIR nodes"
fi

# 1b. Verify all 5 functions with both Z3 and cvc5 + emit cert
CERT_OK="$TMP/ghost_lemma_ok.kproof"
PROV_OUT="$("$KPROVE" --solver=both --no-cache --summary --emit-proof-cert="$CERT_OK" "$TMP/ghost_lemma_ok.kova" 2>&1)" || {
  echo "$PROV_OUT" >&2
  fail "S5-02: valid ghost + lemma file failed verification"
}
if echo "$PROV_OUT" | grep -q "add_mono_lemma" \
  && echo "$PROV_OUT" | grep -q "use_add_mono" \
  && echo "$PROV_OUT" | grep -q "safe_diff_entry" \
  && echo "$PROV_OUT" | grep -q "ghost_loop_double" \
  && echo "$PROV_OUT" | grep -q "ghost_branch_merge" \
  && echo "$PROV_OUT" | grep -q "smt_proved=5" \
  && echo "$PROV_OUT" | grep -q "refuted=0"; then
  pass "S5-02: ghost loop counter, branch-merged ghost, and lemma+use PROVED on Z3+cvc5"
else
  echo "$PROV_OUT" >&2
  fail "S5-02: unexpected verification summary for valid ghost+lemma file"
fi

# 1c. Certify that safe_diff_entry (and private use_add_mono) + ghost_loop_double are K3/K4-certified
if grep -q $'\tsafe_diff_entry\t' "$CERT_OK" \
  && grep -q $'\tuse_add_mono\t' "$CERT_OK" \
  && grep -q $'\tghost_loop_double\t' "$CERT_OK"; then
  pass "S5-03: caller using proved lemma + ghost loop are certified in kprove-cert-v4"
else
  cat "$CERT_OK" >&2 || true
  fail "S5-03: expected certified entries missing in $CERT_OK"
fi

# 1d. Confirm zero runtime cost: stock `kova test` runs the file untouched
mkdir -p "$TMP/rt_pkg/src"
cat > "$TMP/rt_pkg/kova.toml" <<'EOF'
name = "rt_pkg"
version = "0.1.0"
EOF
cp "$TMP/ghost_lemma_ok.kova" "$TMP/rt_pkg/src/lib.kova"
cat > "$TMP/rt_pkg/src/main.test.kova" <<'EOF'
import std::testing

test "ghost and lemma have zero runtime cost under stock kova test" {
    testing::expect(safe_diff_entry(3, 5, 7, 10) == 5)
    testing::expect(ghost_loop_double(10) == 20)
    testing::expect(ghost_branch_merge(4, true) == 5)
    testing::expect(ghost_branch_merge(4, false) == 6)
}
EOF
if (cd "$TMP/rt_pkg" && kova test >/dev/null 2>&1); then
  pass "S5-04: stock kova test compiles and passes ghost/lemma file with zero runtime overhead"
else
  (cd "$TMP/rt_pkg" && kova test) >&2 || true
  fail "S5-04: stock kova test failed on ghost/lemma file"
fi

# ---------------------------------------------------------------------------
# 2. Negative control: wrong ghost postcondition -> REFUTED
# ---------------------------------------------------------------------------
cat > "$TMP/ghost_bad_ensures.kova" <<'EOF'
//@ requires n <= 100
//@ ensures result == steps + 1
fn ghost_wrong_ensures(n: u32) u32 {
    var i: u32 = 0
    //@ ghost let steps = 0
    //@ invariant i <= n
    //@ invariant steps == i
    //@ decreases n - i
    for i < n {
        i += 1
        //@ ghost steps = steps + 1
    }
    return i
}
EOF
set +e
BAD_G_OUT="$("$KPROVE" --solver=both --no-cache "$TMP/ghost_bad_ensures.kova" 2>&1)"
BAD_G_RC=$?
set -e
if [[ $BAD_G_RC -eq 1 ]] && echo "$BAD_G_OUT" | grep -q "REFUTED" && echo "$BAD_G_OUT" | grep -q "ensures"; then
  pass "S5-05: wrong ghost postcondition is REFUTED (exit 1)"
else
  echo "rc=$BAD_G_RC" >&2
  echo "$BAD_G_OUT" >&2
  fail "S5-05: wrong ghost postcondition was not REFUTED"
fi

# ---------------------------------------------------------------------------
# 3. Negative control: undeclared ghost set / shadowing real local -> ERROR (exit 4)
# ---------------------------------------------------------------------------
cat > "$TMP/ghost_undeclared.kova" <<'EOF'
//@ requires x <= 10
//@ ensures result == x
fn ghost_undecl(x: u32) u32 {
    //@ ghost missing = x + 1
    return x
}
EOF
set +e
UND_OUT="$("$KPROVE" --no-cache "$TMP/ghost_undeclared.kova" 2>&1)"
UND_RC=$?
set -e
if [[ $UND_RC -eq 4 ]] && echo "$UND_OUT" | grep -q "undeclared ghost variable"; then
  pass "S5-06: undeclared ghost assignment rejected with ERROR (exit 4)"
else
  echo "rc=$UND_RC" >&2
  echo "$UND_OUT" >&2
  fail "S5-06: undeclared ghost assignment not rejected properly"
fi

cat > "$TMP/ghost_shadow.kova" <<'EOF'
//@ requires x <= 10
//@ ensures result == x
fn ghost_shadow_local(x: u32) u32 {
    //@ ghost let x = 0
    return x
}
EOF
set +e
SHD_OUT="$("$KPROVE" --no-cache "$TMP/ghost_shadow.kova" 2>&1)"
SHD_RC=$?
set -e
if [[ $SHD_RC -eq 4 ]] && echo "$SHD_OUT" | grep -q "shadows an existing variable or ghost"; then
  pass "S5-07: ghost variable shadowing program local rejected with ERROR (exit 4)"
else
  echo "rc=$SHD_RC" >&2
  echo "$SHD_OUT" >&2
  fail "S5-07: ghost shadowing not rejected properly"
fi

# ---------------------------------------------------------------------------
# 4. Negative control: unsatisfied lemma-requires at //@ use -> REFUTED
# ---------------------------------------------------------------------------
cat > "$TMP/lemma_bad_req.kova" <<'EOF'
//@ lemma
//@ requires a > 0
//@ ensures a >= 1
fn pos_lemma(a: u32) bool {
    return a >= 1
}

//@ ensures result == x
fn caller_bad_req(x: u32) u32 {
    //@ use pos_lemma(x)
    return x
}
EOF
set +e
LREQ_OUT="$("$KPROVE" --solver=both --no-cache "$TMP/lemma_bad_req.kova" 2>&1)"
LREQ_RC=$?
set -e
if [[ $LREQ_RC -eq 1 ]] && echo "$LREQ_OUT" | grep -q "REFUTED" && echo "$LREQ_OUT" | grep -q "lemma-requires"; then
  pass "S5-08: unsatisfied lemma-requires at //@ use is REFUTED (exit 1)"
else
  echo "rc=$LREQ_RC" >&2
  echo "$LREQ_OUT" >&2
  fail "S5-08: unsatisfied lemma-requires was not REFUTED"
fi

# ---------------------------------------------------------------------------
# 5. Negative control: false lemma REFUTED AND blocks K3 certification of zero-requires caller!
# ---------------------------------------------------------------------------
cat > "$TMP/lemma_false.kova" <<'EOF'
//@ lemma
//@ requires x <= 100
//@ ensures x == 42
fn bogus_lemma(x: u32) bool {
    return x == 42
}

//@ ensures result == 42
pub fn caller_of_bogus(x: u32) u32 {
    if x > 100 {
        return 42
    }
    //@ use bogus_lemma(x)
    return x
}
EOF
CERT_BOGUS="$TMP/lemma_false.kproof"
set +e
LBOG_OUT="$("$KPROVE" --solver=both --no-cache --emit-proof-cert="$CERT_BOGUS" "$TMP/lemma_false.kova" 2>&1)"
LBOG_RC=$?
set -e
if [[ $LBOG_RC -eq 1 ]] && echo "$LBOG_OUT" | grep -q "bogus_lemma" && echo "$LBOG_OUT" | grep -q "REFUTED" \
  && ! grep -q $'\tcaller_of_bogus\t' "$CERT_BOGUS" 2>/dev/null; then
  pass "S5-09: false lemma is REFUTED and K3 cert closure blocks certifying its zero-requires caller"
else
  echo "rc=$LBOG_RC" >&2
  echo "$LBOG_OUT" >&2
  cat "$CERT_BOGUS" >&2 || true
  fail "S5-09: false lemma or K3 cert closure check failed"
fi

# ---------------------------------------------------------------------------
# 6. Negative control: circular lemma DAG -> ERROR (exit 4)
# ---------------------------------------------------------------------------
cat > "$TMP/lemma_cycle.kova" <<'EOF'
//@ lemma
//@ requires x <= 10
//@ ensures x <= 10
fn lem_a(x: u32) bool {
    //@ use lem_b(x)
    return x <= 10
}

//@ lemma
//@ requires x <= 10
//@ ensures x <= 10
fn lem_b(x: u32) bool {
    //@ use lem_a(x)
    return x <= 10
}
EOF
set +e
CYC_OUT="$("$KPROVE" --no-cache "$TMP/lemma_cycle.kova" 2>&1)"
CYC_RC=$?
set -e
if [[ $CYC_RC -eq 4 ]] && echo "$CYC_OUT" | grep -q "circular"; then
  pass "S5-10: circular lemma DAG rejected with ERROR (exit 4)"
else
  echo "rc=$CYC_RC" >&2
  echo "$CYC_OUT" >&2
  fail "S5-10: circular lemma DAG not rejected properly"
fi

# ---------------------------------------------------------------------------
# 7. Negative control: mut-parameter lemma rejected
# ---------------------------------------------------------------------------
cat > "$TMP/lemma_mut.kova" <<'EOF'
//@ lemma
//@ ensures x == old(x)
fn bad_mut_lemma(x: mut u32) {
    if x == 0 {}
}
EOF
set +e
LMUT_OUT="$("$KPROVE" --no-cache "$TMP/lemma_mut.kova" 2>&1)"
LMUT_RC=$?
set -e
if [[ $LMUT_RC -eq 4 ]] && echo "$LMUT_OUT" | grep -q "pure and non-mutating"; then
  pass "S5-11: mut-parameter lemma rejected with ERROR (exit 4)"
else
  echo "rc=$LMUT_RC" >&2
  echo "$LMUT_OUT" >&2
  fail "S5-11: mut-parameter lemma not rejected properly"
fi

# ---------------------------------------------------------------------------
# 8. --affected tracks cross-file reverse lemma edges!
# ---------------------------------------------------------------------------
AFF_DIR="$TMP/aff_pkg"
mkdir -p "$AFF_DIR/src"
cat > "$AFF_DIR/kova.toml" <<'EOF'
name = "aff_pkg"
version = "0.1.0"
EOF
cat > "$AFF_DIR/src/lemmas.kova" <<'EOF'
//@ lemma
//@ requires a <= b && b <= 100
//@ ensures a <= 100
pub fn bound_lem(a: u32, b: u32) bool {
    return a <= b && b <= 100
}
EOF
cat > "$AFF_DIR/src/caller.kova" <<'EOF'
//@ requires a <= b && b <= 100
//@ ensures result == b - a
pub fn caller_a(a: u32, b: u32) u32 {
    //@ use bound_lem(a, b)
    return b - a
}
EOF
cat > "$AFF_DIR/src/other.kova" <<'EOF'
//@ requires x <= 50
//@ ensures result == x + 1
pub fn unrelated_fn(x: u32) u32 {
    return x + 1
}

fn main() {}
EOF
AFF_CACHE="$TMP/aff_cache"
KPROVE_CACHE_DIR="$AFF_CACHE" "$KPROVE" --package "$AFF_DIR" >/dev/null 2>&1
# Edit only src/lemmas.kova and verify --affected selects bound_lem AND caller_a while skipping unrelated_fn!
cat > "$AFF_DIR/src/lemmas.kova" <<'EOF'
//@ lemma
//@ requires a <= b && b <= 100
//@ ensures a <= 100 && a <= b
pub fn bound_lem(a: u32, b: u32) bool {
    return a <= b && b <= 100
}
EOF
AFF_OUT="$(KPROVE_CACHE_DIR="$AFF_CACHE" "$KPROVE" --package --affected="$AFF_DIR/src/lemmas.kova" "$AFF_DIR" 2>&1)" || {
  echo "$AFF_OUT" >&2
  fail "S5-12: --affected exited non-zero after lemma edit"
}
if echo "$AFF_OUT" | grep -q "caller_a" && ! echo "$AFF_OUT" | grep -q "unrelated_fn"; then
  pass "S5-12: --affected re-verifies caller_a on lemma edit while skipping unrelated_fn"
else
  echo "$AFF_OUT" >&2
  fail "S5-12: --affected did not track lemma->caller reverse edge accurately"
fi

# ---------------------------------------------------------------------------
# 9. Stage 5B-shrink: native Kova shrinking + deterministic --seed / --replay
# ---------------------------------------------------------------------------
cat > "$TMP/diff_ok.kova" <<'EOF'
//@ requires a <= 100 && b <= 100
//@ ensures result == a + b
fn add_small(a: u32, b: u32) u32 {
    return a + b
}
EOF
if bash "$ROOT/run_diff_test.sh" --seed=12345 "$TMP/diff_ok.kova" >/dev/null 2>&1; then
  pass "S5-13: run_diff_test.sh --seed=12345 passes valid function under --sanitize and --release"
else
  bash "$ROOT/run_diff_test.sh" --seed=12345 "$TMP/diff_ok.kova" >&2 || true
  fail "S5-13: run_diff_test.sh --seed=12345 failed on valid function"
fi

# Buggy function with hidden threshold >= 37 (not in requires/ensures!) -> shrinker MUST take >0 steps down to exact x=37!
cat > "$TMP/diff_bug_u32.kova" <<'EOF'
//@ requires x <= 1000000
//@ ensures result > 0
fn buggy_threshold_37(x: u32) u32 {
    if x >= 37 {
        return 0
    }
    return x + 1
}
EOF
set +e
SHR1_OUT="$(bash "$ROOT/run_diff_test.sh" --skip-smt --seed=12345 "$TMP/diff_bug_u32.kova" 2>&1)"
SHR1_RC=$?
SHR2_OUT="$(bash "$ROOT/run_diff_test.sh" --skip-smt --replay=12345 "$TMP/diff_bug_u32.kova" 2>&1)"
SHR2_RC=$?
set -e
MIN1="$(echo "$SHR1_OUT" | grep "PROPERTY FAILED" | head -n 1 || true)"
MIN2="$(echo "$SHR2_OUT" | grep "PROPERTY FAILED" | head -n 1 || true)"
if [[ $SHR1_RC -ne 0 && $SHR2_RC -ne 0 ]] \
  && echo "$MIN1" | grep -q "(x=37)" \
  && echo "$MIN1" | grep -qE "shrunk in [1-9][0-9]* step" \
  && echo "$MIN1" | grep -q "replay: --replay=12345" \
  && [[ "$MIN1" == "$MIN2" ]]; then
  pass "S5-14: native shrinker minimized u32 counterexample to exact (x=37) in multiple steps + deterministic --replay=12345"
else
  echo "rc1=$SHR1_RC rc2=$SHR2_RC" >&2
  echo "MIN1: $MIN1" >&2
  echo "MIN2: $MIN2" >&2
  echo "$SHR1_OUT" >&2
  fail "S5-14: u32 shrinking or deterministic replay failed"
fi

# Buggy function on slice: fails whenever xs.len() >= 2 -> shrinker MUST shrink slice down to len=2!
cat > "$TMP/diff_bug_slice.kova" <<'EOF'
//@ ensures result < 2
fn buggy_slice_len(xs: []u32) usize {
    return xs.len()
}
EOF
set +e
SSHR_OUT="$(bash "$ROOT/run_diff_test.sh" --skip-smt --seed=99999 "$TMP/diff_bug_slice.kova" 2>&1)"
SSHR_RC=$?
set -e
SMIN="$(echo "$SSHR_OUT" | grep "PROPERTY FAILED" | head -n 1 || true)"
if [[ $SSHR_RC -ne 0 ]] \
  && echo "$SMIN" | grep -q "(xs.len=2)" \
  && echo "$SMIN" | grep -qE "shrunk in [1-9][0-9]* step" \
  && echo "$SMIN" | grep -q "replay: --replay=99999"; then
  pass "S5-15: native shrinker minimized slice counterexample to exact (xs.len=2) + --replay=99999"
else
  echo "rc=$SSHR_RC" >&2
  echo "SMIN: $SMIN" >&2
  echo "$SSHR_OUT" >&2
  fail "S5-15: slice shrinking failed"
fi

# ---------------------------------------------------------------------------
# 10. Stage 6: Canonical VIR semantic dump distinguishes choose_min vs choose_max
# ---------------------------------------------------------------------------
cat > "$TMP/vir_semantic_choose.kova" <<'EOF'
//@ ensures result <= x && result <= y
pub fn choose_min(x: u32, y: u32) u32 {
    if x < y { return x }
    return y
}

//@ ensures result >= x && result >= y
pub fn choose_max(x: u32, y: u32) u32 {
    if x > y { return x }
    return y
}
EOF
VIR_CH_OUT="$("$KPROVE" --dump-vir --no-cache "$TMP/vir_semantic_choose.kova" 2>&1)" || {
  echo "$VIR_CH_OUT" >&2
  fail "S5-16: --dump-vir failed on choose_min/choose_max"
}
if echo "$VIR_CH_OUT" | grep -q "cond=(x < y)" \
  && echo "$VIR_CH_OUT" | grep -q "cond=(x > y)" \
  && echo "$VIR_CH_OUT" | grep -q "return x (val=true)" \
  && echo "$VIR_CH_OUT" | grep -q "return y (val=true)" \
  && "$KPROVE" --solver=both --no-cache "$TMP/vir_semantic_choose.kova" >/dev/null 2>&1; then
  pass "S5-16: canonical VIR distinguishes choose_min (x < y) vs choose_max (x > y) and proves both on Z3+cvc5"
else
  echo "$VIR_CH_OUT" >&2
  fail "S5-16: semantic VIR dump did not distinguish choose_min vs choose_max"
fi

echo "---------------------------------------------------------------------------"
echo "Stage 5A+5B-shrink+6 suite: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
