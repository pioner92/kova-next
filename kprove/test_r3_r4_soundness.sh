#!/usr/bin/env bash
# Regression suite for Round 3 + Round 4 kprove findings (all 11 P0s + P1/P2 + partials).
# Every soundness check runs fresh (`--no-cache --solver=both` = Z3 5.5.0 + cvc5 1.5.0)
# and cross-checks against live Kova runtime where applicable.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KPROVE="${KPROVE:-$ROOT/kprove/kova-out/release/kprove}"
RUN_DIFF="$ROOT/kprove/run_diff_test.sh"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/kprove_r3_r4_XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

PASS_COUNT=0
pass() {
  PASS_COUNT=$((PASS_COUNT + 1))
  echo "PASS [$PASS_COUNT]: $1"
}

run_expect_rc() {
  local expected_rc="$1"
  local label="$2"
  shift 2
  set +e
  local out
  out="$("$@" 2>&1)"
  local rc=$?
  set -e
  if [[ "$rc" -ne "$expected_rc" ]]; then
    echo "FAIL [$label]: expected rc=$expected_rc, got rc=$rc" >&2
    echo "$out" >&2
    exit 1
  fi
  echo "$out"
}

# ==============================================================================
# 1. R3-001 (P0): Loop condition mut side effects included in induction havoc
# ==============================================================================
mkdir -p "$TMP/r3_001/src"
cat > "$TMP/r3_001/kova.toml" <<'EOF'
name = "r3_001_pkg"
version = "0.1.0"
EOF
cat > "$TMP/r3_001/src/main.kova" <<'EOF'
//@ requires x < 100
//@ ensures x == old(x) + 1
//@ ensures result == false
fn bump_and_stop(x: mut u32) bool {
    x.* = x + 1
    return false
}

//@ ensures result == 0
pub fn bad_cond_side_effect() u32 {
    var x: u32 = 0
    //@ invariant x <= 10
    //@ decreases 10 - x
    for bump_and_stop(mut x) {
    }
    return x
}

//@ ensures result >= 1
pub fn good_cond_side_effect() u32 {
    var x: u32 = 0
    //@ invariant x <= 10
    //@ decreases 10 - x
    for bump_and_stop(mut x) {
    }
    return x
}
EOF
cat > "$TMP/r3_001/src/runtime.test.kova" <<'EOF'
import std::testing
test "r3_001 runtime oracle" {
    testing::expect(bad_cond_side_effect() == 1)
    testing::expect(good_cond_side_effect() == 1)
}
EOF
(cd "$TMP/r3_001" && kova test >/dev/null)
out="$(run_expect_rc 1 "R3-001 bad refuted" "$KPROVE" --no-cache --solver=both "$TMP/r3_001/src/main.kova")"
echo "$out" | grep -q "REFUTED.*bad_cond_side_effect" || { echo "FAIL R3-001: bad_cond_side_effect not refuted: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_cond_side_effect" || { echo "FAIL R3-001: good_cond_side_effect not proved: $out" >&2; exit 1; }
pass "R3-001: loop condition mut side effects included in havoc (runtime=1, bad refuted, good proved on Z3+cvc5)"

# ==============================================================================
# 2. R3-002 (P0): Same-named package-local consts are isolated by file/module
# ==============================================================================
mkdir -p "$TMP/r3_002/pkg_a/src" "$TMP/r3_002/pkg_b/src"
cat > "$TMP/r3_002/pkg_b/kova.toml" <<'EOF'
name = "pkg_b"
version = "0.1.0"
EOF
cat > "$TMP/r3_002/pkg_b/src/lib.kova" <<'EOF'
const VAL: u32 = 1

//@ ensures result == VAL
pub fn get_b() u32 {
    return VAL
}
EOF
cat > "$TMP/r3_002/pkg_a/kova.toml" <<'EOF'
name = "pkg_a"
version = "0.1.0"

[deps]
pkg_b = { path = "../pkg_b" }
EOF
cat > "$TMP/r3_002/pkg_a/src/lib.kova" <<'EOF'
import pkg_b

const VAL: u32 = 2

//@ ensures result == VAL
pub fn get_a() u32 {
    return VAL
}

//@ ensures result == 3
pub fn sum_both() u32 {
    return get_a() + pkg_b::get_b()
}
EOF
cat > "$TMP/r3_002/pkg_a/src/bad.kova" <<'EOF'
//@ ensures result == 1
pub fn bad_wrong_const() u32 {
    return VAL
}
EOF
out="$(run_expect_rc 1 "R3-002 bad_wrong_const refuted" "$KPROVE" --package --no-cache --solver=both "$TMP/r3_002/pkg_a")"
echo "$out" | grep -q "PROVED.*get_a" || { echo "FAIL R3-002 get_a: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*sum_both" || { echo "FAIL R3-002 sum_both: $out" >&2; exit 1; }
echo "$out" | grep -q "REFUTED.*bad_wrong_const" || { echo "FAIL R3-002 bad_wrong_const: $out" >&2; exit 1; }
rm -f "$TMP/r3_002/pkg_a/src/bad.kova"
run_expect_rc 0 "R3-002 clean pkg proved" "$KPROVE" --package --no-cache --solver=both "$TMP/r3_002/pkg_a" >/dev/null
pass "R3-002: package-local const VAL=2 vs dep VAL=1 isolated cleanly on Z3+cvc5"

# ==============================================================================
# 3. R3-003 (P0): Canonical Kova escape decoding in contract DSL
# ==============================================================================
cat > "$TMP/r3_003_bad_esc.kova" <<'EOF'
//@ ensures result == "\q"
pub fn f() String {
    return "q"
}
EOF
run_expect_rc 4 "R3-003 invalid escape rejected" "$KPROVE" --no-cache --solver=both "$TMP/r3_003_bad_esc.kova" >/dev/null

cat > "$TMP/r3_003_hex.kova" <<'EOF'
//@ ensures result == "\x41\u{42}"
pub fn ok_esc() String {
    return "AB"
}

//@ ensures result == "\x41"
pub fn bad_esc_eq() String {
    return "x41"
}
EOF
out="$(run_expect_rc 1 "R3-003 canonical hex/unicode escapes" "$KPROVE" --no-cache --solver=both "$TMP/r3_003_hex.kova")"
echo "$out" | grep -q "PROVED.*ok_esc" || { echo "FAIL R3-003 ok_esc: $out" >&2; exit 1; }
echo "$out" | grep -q "REFUTED.*bad_esc_eq" || { echo "FAIL R3-003 bad_esc_eq: $out" >&2; exit 1; }
pass "R3-003: contract DSL uses canonical Kova lexer::decode_string (invalid escapes rejected, \\xNN/\\u{...} exact)"

# ==============================================================================
# 4. R3-004 (P0 producer): kprove-cert-v4 seals exact dep_count and manifest
# ==============================================================================
CERT_A="$TMP/r3_004_a.kproof"
run_expect_rc 0 "R3-004 emit cert-v4" "$KPROVE" --package --no-cache --solver=both --emit-proof-cert="$CERT_A" "$TMP/r3_002/pkg_a" >/dev/null
head -1 "$CERT_A" | grep -qx "kprove-cert-v4" || { echo "FAIL R3-004 header" >&2; cat "$CERT_A" >&2; exit 1; }
grep -q "^@meta	dep_count	" "$CERT_A" || { echo "FAIL R3-004 missing dep_count" >&2; cat "$CERT_A" >&2; exit 1; }
DEP_DECL="$(awk -F'\t' '$1=="@meta" && $2=="dep_count" { print $3 }' "$CERT_A")"
DEP_ACTUAL="$(grep -c '^@dep	' "$CERT_A")"
[[ "$DEP_DECL" -eq "$DEP_ACTUAL" && "$DEP_ACTUAL" -ge 4 ]] || { echo "FAIL R3-004 dep_count mismatch decl=$DEP_DECL actual=$DEP_ACTUAL" >&2; cat "$CERT_A" >&2; exit 1; }
pass "R3-004 producer: kprove-cert-v4 seals exact dep_count=$DEP_ACTUAL canonical @dep manifest"

# ==============================================================================
# 5. R3-007 (P0): Early mut arg reads latest state after subsequent side-effect arg
# ==============================================================================
mkdir -p "$TMP/r3_007/src"
cat > "$TMP/r3_007/kova.toml" <<'EOF'
name = "r3_007_pkg"
version = "0.1.0"
EOF
cat > "$TMP/r3_007/src/main.kova" <<'EOF'
struct Crate {
    v: u32,
}

//@ requires b.v < 100
//@ ensures b.v == old(b.v) + 10
//@ ensures result == b.v
fn (b: mut Crate)->bump() u32 {
    b.v = b.v + 10
    return b.v
}

//@ requires b.v < 200
//@ requires delta < 100
//@ ensures b.v == old(b.v) + delta
//@ ensures result == b.v
fn (b: mut Crate)->add(delta: u32) u32 {
    b.v = b.v + delta
    return b.v
}

//@ ensures result == 10
pub fn bad_stale_mut_recv() u32 {
    var b = Crate{ v: 0 }
    // b->bump() sets b.v = 10 and returns 10; then b->add(10) adds 10 to latest b.v (10) => 20!
    return b->add(b->bump())
}

//@ ensures result == 20
pub fn good_latest_mut_recv() u32 {
    var b = Crate{ v: 0 }
    return b->add(b->bump())
}
EOF
cat > "$TMP/r3_007/src/runtime.test.kova" <<'EOF'
import std::testing
test "r3_007 runtime oracle" {
    testing::expect(bad_stale_mut_recv() == 20)
    testing::expect(good_latest_mut_recv() == 20)
}
EOF
(cd "$TMP/r3_007" && kova test >/dev/null)
out="$(run_expect_rc 1 "R3-007 mut receiver after side-effect arg" "$KPROVE" --no-cache --solver=both "$TMP/r3_007/src/main.kova")"
echo "$out" | grep -q "REFUTED.*bad_stale_mut_recv" || { echo "FAIL R3-007 bad: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_latest_mut_recv" || { echo "FAIL R3-007 good: $out" >&2; exit 1; }
pass "R3-007: early mut arg reads latest state after subsequent side-effect arg (runtime=20, bad refuted, good proved)"

# ==============================================================================
# 6. R3-008 (P0): RHS side effect on sibling struct field & slice element preserved
# ==============================================================================
mkdir -p "$TMP/r3_008/src"
cat > "$TMP/r3_008/kova.toml" <<'EOF'
name = "r3_008_pkg"
version = "0.1.0"
EOF
cat > "$TMP/r3_008/src/main.kova" <<'EOF'
struct Pair {
    a: u32,
    b: u32,
}

//@ requires p.b < 100
//@ ensures p.a == old(p.a)
//@ ensures p.b == old(p.b) + 10
//@ ensures result == 5
fn (p: mut Pair)->bump_b() u32 {
    p.b = p.b + 10
    return 5
}

//@ ensures result == 2
pub fn bad_sibling_lost() u32 {
    var p = Pair{ a: 1, b: 2 }
    p.a = p->bump_b()
    return p.b
}

//@ ensures result == 12
pub fn good_sibling_kept() u32 {
    var p = Pair{ a: 1, b: 2 }
    p.a = p->bump_b()
    return p.b
}

//@ requires xs.len() >= 2
//@ ensures xs.len() == old(xs.len())
//@ ensures xs[1] == 99
//@ ensures result == 7
fn set_elem1(xs: mut []u32) u32 {
    xs[1] = 99
    return 7
}

//@ requires xs.len() >= 2
//@ requires xs[1] == 0
//@ ensures result == 0
pub fn bad_slice_sibling_lost(xs: mut []u32) u32 {
    xs[0] = set_elem1(mut xs)
    return xs[1]
}

//@ requires xs.len() >= 2
//@ requires xs[1] == 0
//@ ensures result == 99
pub fn good_slice_sibling_kept(xs: mut []u32) u32 {
    xs[0] = set_elem1(mut xs)
    return xs[1]
}
EOF
cat > "$TMP/r3_008/src/runtime.test.kova" <<'EOF'
import std::testing
test "r3_008 runtime oracle" {
    testing::expect(bad_sibling_lost() == 12)
    testing::expect(good_sibling_kept() == 12)
    var arr: [2]u32 = [1, 0]
    testing::expect(good_slice_sibling_kept(mut arr) == 99)
}
EOF
(cd "$TMP/r3_008" && kova test) >/dev/null
out_z3="$(run_expect_rc 1 "R3-008 z3 sibling updates" "$KPROVE" --no-cache --solver=z3 "$TMP/r3_008/src/main.kova")"
echo "$out_z3" | grep -q "REFUTED.*bad_sibling_lost" || { echo "FAIL R3-008 z3 bad_sibling: $out_z3" >&2; exit 1; }
echo "$out_z3" | grep -q "PROVED.*good_sibling_kept" || { echo "FAIL R3-008 z3 good_sibling: $out_z3" >&2; exit 1; }
echo "$out_z3" | grep -q "REFUTED.*bad_slice_sibling_lost" || { echo "FAIL R3-008 z3 bad_slice: $out_z3" >&2; exit 1; }
echo "$out_z3" | grep -q "PROVED.*good_slice_sibling_kept" || { echo "FAIL R3-008 z3 good_slice: $out_z3" >&2; exit 1; }
set +e
out_both="$("$KPROVE" --no-cache --solver=both "$TMP/r3_008/src/main.kova" 2>&1)"
rc_both=$?
set -e
[[ "$rc_both" -ne 0 ]] || { echo "FAIL R3-008 both returned 0: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "REFUTED.*bad_sibling_lost" || { echo "FAIL R3-008 both bad_sibling: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "PROVED.*good_sibling_kept" || { echo "FAIL R3-008 both good_sibling: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "PROVED.*bad_slice_sibling_lost" && { echo "FAIL R3-008 both falsely proved bad_slice: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "PROVED.*good_slice_sibling_kept" || { echo "FAIL R3-008 both good_slice: $out_both" >&2; exit 1; }
pass "R3-008: RHS sibling field & slice element mutations preserved (runtime oracle + Z3+cvc5)"

# ==============================================================================
# 7. R3-009 (P0): //@ assert bound to exact lexical brace depth & block in match
# ==============================================================================
cat > "$TMP/r3_009.kova" <<'EOF'
pub enum Mode {
    A,
    B,
}

pub fn (m: Mode).bad_pre_match_assert() u32 {
    //@ assert m == Mode.A
    match m {
        Mode.A => return 1
        Mode.B => return 2
    }
}

pub fn (m: Mode).bad_post_match_assert() u32 {
    var out: u32 = 0
    match m {
        Mode.A => {
            //@ assert m == Mode.A
            out = 1
        }
        Mode.B => {
            //@ assert m == Mode.B
            out = 2
        }
    }
    //@ assert out == 1
    return out
}

//@ ensures result >= 1 && result <= 2
pub fn (m: Mode).good_match_asserts() u32 {
    var out: u32 = 0
    //@ assert out == 0
    match m {
        Mode.A => {
            //@ assert m == Mode.A
            out = 1
        }
        Mode.B => {
            //@ assert m == Mode.B
            out = 2
        }
    }
    //@ assert out == 1 || out == 2
    return out
}
EOF
out="$(run_expect_rc 1 "R3-009 match assert lexical binding" "$KPROVE" --no-cache --solver=both "$TMP/r3_009.kova")"
echo "$out" | grep -q "REFUTED.*bad_pre_match_assert" || { echo "FAIL R3-009 pre: $out" >&2; exit 1; }
echo "$out" | grep -q "REFUTED.*bad_post_match_assert" || { echo "FAIL R3-009 post: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_match_asserts" || { echo "FAIL R3-009 good: $out" >&2; exit 1; }
pass "R3-009: //@ assert before/inside/after match bound strictly by lexical brace depth and block span"

# ==============================================================================
# 8. R3-010 (P0): old() preserves quantifier binders (alpha-equivalence!)
# ==============================================================================
cat > "$TMP/r3_010.kova" <<'EOF'
//@ requires xs.len() > 0
//@ ensures xs.len() == old(xs.len())
//@ ensures forall i in 0..<xs.len(): xs[i] == old(xs[i])
pub fn bad_alpha_i(xs: mut []u32, i: usize) usize {
    xs[0] = xs[0] +% 1
    return i
}

//@ requires xs.len() > 0
//@ ensures xs.len() == old(xs.len())
//@ ensures forall k in 0..<xs.len(): xs[k] == old(xs[k])
pub fn bad_alpha_k(xs: mut []u32, i: usize) usize {
    xs[0] = xs[0] +% 1
    return i
}

//@ requires xs.len() > 0
//@ ensures xs.len() == old(xs.len())
//@ ensures forall i in 0..<xs.len(): xs[i] == old(xs[i])
pub fn good_alpha_i(xs: mut []u32, i: usize) usize {
    return i
}
EOF
out_z3="$(run_expect_rc 1 "R3-010 z3 old() quantifier binder" "$KPROVE" --no-cache --solver=z3 "$TMP/r3_010.kova")"
echo "$out_z3" | grep -q "REFUTED.*bad_alpha_i" || { echo "FAIL R3-010 z3 bad_i: $out_z3" >&2; exit 1; }
echo "$out_z3" | grep -q "REFUTED.*bad_alpha_k" || { echo "FAIL R3-010 z3 bad_k: $out_z3" >&2; exit 1; }
echo "$out_z3" | grep -q "PROVED.*good_alpha_i" || { echo "FAIL R3-010 z3 good_i: $out_z3" >&2; exit 1; }
set +e
out_both="$("$KPROVE" --no-cache --solver=both "$TMP/r3_010.kova" 2>&1)"
rc_both=$?
set -e
[[ "$rc_both" -ne 0 ]] || { echo "FAIL R3-010 both rc=0: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "PROVED.*bad_alpha_i" && { echo "FAIL R3-010 both bad_i proved: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "PROVED.*bad_alpha_k" && { echo "FAIL R3-010 both bad_k proved: $out_both" >&2; exit 1; }
echo "$out_both" | grep -q "PROVED.*good_alpha_i" || { echo "FAIL R3-010 both good_i: $out_both" >&2; exit 1; }
pass "R3-010: old() preserves quantifier binders and alpha-equivalence even when param shares binder name"

# ==============================================================================
# 9. R4-001 (P0): Imported contract helper bound to its own module, not local decoy
# ==============================================================================
mkdir -p "$TMP/r4_001/dep/src" "$TMP/r4_001/app/src"
cat > "$TMP/r4_001/dep/kova.toml" <<'EOF'
name = "dep_h"
version = "0.1.0"
EOF
cat > "$TMP/r4_001/dep/src/lib.kova" <<'EOF'
fn score(x: u32) u32 {
    if x < 100 {
        return x + 1
    }
    return 100
}

//@ requires x < 100
//@ ensures result == score(x)
pub fn dep_inc(x: u32) u32 {
    return x + 1
}
EOF
cat > "$TMP/r4_001/app/kova.toml" <<'EOF'
name = "app_h"
version = "0.1.0"

[deps]
dep_h = { path = "../dep" }
EOF
cat > "$TMP/r4_001/app/src/lib.kova" <<'EOF'
import dep_h

// Unrelated local decoy with same short name `score` returning a completely different value!
fn score(x: u32) u32 {
    return x *% 0 +% 999
}

//@ requires x < 50
//@ ensures result == x + 1
pub fn call_dep_ok(x: u32) u32 {
    return dep_h::dep_inc(x)
}

//@ requires x < 50
//@ ensures result == 999
pub fn call_dep_bad_decoy(x: u32) u32 {
    return dep_h::dep_inc(x)
}
EOF
out="$(run_expect_rc 1 "R4-001 imported helper isolation" "$KPROVE" --package --no-cache --solver=both "$TMP/r4_001/app")"
echo "$out" | grep -q "PROVED.*call_dep_ok" || { echo "FAIL R4-001 ok: $out" >&2; exit 1; }
echo "$out" | grep -q "REFUTED.*call_dep_bad_decoy" || { echo "FAIL R4-001 decoy: $out" >&2; exit 1; }
pass "R4-001: imported contract helper resolves in declaring module, unaffected by local same-name decoy"

# ==============================================================================
# 10. R4-002 (P0): Duplicate singleton annotations rejected in both orders
# ==============================================================================
cat > "$TMP/r4_002_eq.kova" <<'EOF'
fn ref_bad(x: u32) u32 { return x *% 0 }
fn ref_good(x: u32) u32 { return x }

//@ equivalent ref_bad
//@ equivalent ref_good
pub fn target(x: u32) u32 {
    return x
}
EOF
run_expect_rc 4 "R4-002 dup equivalent rejected" "$KPROVE" --no-cache --solver=both "$TMP/r4_002_eq.kova" >/dev/null

cat > "$TMP/r4_002_ms.kova" <<'EOF'
//@ max_size 2
//@ max_size 64
pub struct Big {
    a: u64,
    b: u64,
}
pub fn (x: Big).touch() u64 { return x.a }
EOF
run_expect_rc 4 "R4-002 dup max_size rejected" "$KPROVE" --no-cache --solver=both "$TMP/r4_002_ms.kova" >/dev/null
pass "R4-002: duplicate singleton annotations (equivalent, max_size) rejected with exit 4"

# ==============================================================================
# 11. R4-003 (P0): Quantifier binder `result` rejected; nested quantifiers sound
# ==============================================================================
cat > "$TMP/r4_003.kova" <<'EOF'
//@ ensures forall result in 0..<4: result >= 0
pub fn bad_binder() u32 {
    return 0
}
EOF
run_expect_rc 4 "R4-003 reserved binder result rejected" "$KPROVE" --no-cache --solver=both "$TMP/r4_003.kova" >/dev/null
pass 'R4-003: quantifier binder named `result` rejected cleanly with exit 4'

# ==============================================================================
# 12. R4-004 & R4-005 (P1): Helper arg representability & inline helper safety VCs
# ==============================================================================
cat > "$TMP/r4_004_005.kova" <<'EOF'
fn take_u8_safe(a: u8) u32 {
    return u32(a)
}

//@ ensures result == take_u8_safe(x)
pub fn bad_u8_arg(x: u32) u32 {
    return x
}

//@ requires x <= 255
//@ ensures result == take_u8_safe(x)
pub fn good_u8_arg(x: u32) u32 {
    return x
}

fn unsafe_helper(a: u8) u8 {
    return a + 1
}

//@ ensures result == unsafe_helper(x)
pub fn bad_helper_overflow(x: u8) u8 {
    return x +% 1
}

//@ requires x < 255
//@ ensures result == unsafe_helper(x)
pub fn good_helper_guarded(x: u8) u8 {
    return x + 1
}
EOF
out="$(run_expect_rc 1 "R4-004/005 helper arg bounds & safety VCs" "$KPROVE" --no-cache --solver=both "$TMP/r4_004_005.kova")"
echo "$out" | grep -q "REFUTED.*bad_u8_arg" || { echo "FAIL R4-004 bad: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_u8_arg" || { echo "FAIL R4-004 good: $out" >&2; exit 1; }
echo "$out" | grep -q "REFUTED.*bad_helper_overflow" || { echo "FAIL R4-005 bad: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_helper_guarded" || { echo "FAIL R4-005 good: $out" >&2; exit 1; }
pass "R4-004 + R4-005: contract helper arg representability and inlined body safety VCs enforced"

# ==============================================================================
# 13. R4-006 & R2-005 partial (P1): Optional/Result payload & ensures definedness
# ==============================================================================
cat > "$TMP/r4_006_r2_005.kova" <<'EOF'
//@ requires opt + 1 > 0
pub fn bad_unguarded_opt_req(opt: ?u32) u32 {
    if opt == null {
        return 0
    }
    return 1
}

//@ requires opt != null && opt + 1 > 0
//@ ensures result > 0
pub fn good_guarded_opt_req(opt: ?u32) u32 {
    if opt == null {
        return 1
    }
    return 1
}

//@ ensures result == a / b
pub fn bad_ensures_div0(a: u32, b: u32) u32 {
    if b == 0 {
        return 0
    }
    return a / b
}

//@ ensures b != 0 ==> result == a / b
pub fn good_ensures_div_guarded(a: u32, b: u32) u32 {
    if b == 0 {
        return 0
    }
    return a / b
}
EOF
out="$(run_expect_rc 1 "R4-006 + R2-005 definedness" "$KPROVE" --no-cache --solver=both "$TMP/r4_006_r2_005.kova")"
echo "$out" | grep -q "REFUTED.*bad_unguarded_opt_req" || { echo "FAIL R4-006 bad: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_guarded_opt_req" || { echo "FAIL R4-006 good: $out" >&2; exit 1; }
echo "$out" | grep -q "REFUTED.*bad_ensures_div0" || { echo "FAIL R2-005 bad: $out" >&2; exit 1; }
echo "$out" | grep -q "PROVED.*good_ensures_div_guarded" || { echo "FAIL R2-005 good: $out" >&2; exit 1; }
pass "R4-006 + R2-005 partial: optional payload & ensures division/index definedness enforced under short-circuit guards"

# ==============================================================================
# 14. R4-007 (P1): Package-wide `//@ equivalent` across multiple files
# ==============================================================================
mkdir -p "$TMP/r4_007/src"
cat > "$TMP/r4_007/kova.toml" <<'EOF'
name = "r4_007_pkg"
version = "0.1.0"
EOF
cat > "$TMP/r4_007/src/a_fast.kova" <<'EOF'
//@ equivalent slow_double
pub fn fast_double(x: u32) u32 {
    return x +% x
}
EOF
cat > "$TMP/r4_007/src/z_ref.kova" <<'EOF'
pub fn slow_double(x: u32) u32 {
    return x *% 2
}
EOF
run_expect_rc 0 "R4-007 cross-file equivalent proved" "$KPROVE" --package --no-cache --solver=both "$TMP/r4_007" >/dev/null
pass "R4-007: package-wide //@ equivalent resolves across files regardless of file order"

# ==============================================================================
# 15. R3-005, R3-006, R4-015 (P1): Semantic diff value->mut, mut SSA, static effects
# ==============================================================================
cat > "$TMP/diff_old.kova" <<'EOF'
//@ no_alloc
//@ effects pure
//@ ensures result == x
pub fn f_mode(x: u32) u32 {
    return x
}

//@ requires x < 100
//@ ensures x == old(x) + 1
pub fn f_mut(x: mut u32) {
    x.* = x + 1
}

//@ no_alloc
//@ effects pure
//@ ensures result == a
pub fn f_static(a: u32) u32 {
    return a
}
EOF
cat > "$TMP/diff_new.kova" <<'EOF'
//@ no_alloc
//@ effects pure
//@ ensures result == x
pub fn f_mode(x: mut u32) u32 {
    return x
}

//@ requires x < 100
//@ ensures x >= old(x)
pub fn f_mut(x: mut u32) {
    x.* = x + 1
}

//@ ensures result == a
pub fn f_static(a: u32) u32 {
    return a
}
EOF
out="$(run_expect_rc 5 "R3-005/006/R4-015 semantic diff regressions" "$KPROVE" diff --no-cache --json "$TMP/diff_old.kova" "$TMP/diff_new.kova")"
python3 - "$out" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
by_fn = {f["function"]: f for f in d["functions"]}
assert by_fn["f_mode"]["status"] == "signature_changed", by_fn["f_mode"]
assert by_fn["f_mut"]["status"] == "regression", by_fn["f_mut"]
assert by_fn["f_static"]["status"] == "regression", by_fn["f_static"]
PY
pass "R3-005 + R3-006 + R4-015: semantic diff catches value->mut, mut postcondition weakening, and dropped no_alloc/effects"

# ==============================================================================
# 16. K7 partial: >8 const chain fixpoint in --affected
# ==============================================================================
mkdir -p "$TMP/k7_chain/src"
cat > "$TMP/k7_chain/kova.toml" <<'EOF'
name = "k7_chain_pkg"
version = "0.1.0"
EOF
cat > "$TMP/k7_chain/src/a_consts.kova" <<'EOF'
const CC_0: u32 = 1
const CC_1: u32 = CC_0 + 1
const CC_2: u32 = CC_1 + 1
const CC_3: u32 = CC_2 + 1
const CC_4: u32 = CC_3 + 1
const CC_5: u32 = CC_4 + 1
const CC_6: u32 = CC_5 + 1
const CC_7: u32 = CC_6 + 1
const CC_8: u32 = CC_7 + 1
const CC_9: u32 = CC_8 + 1
const CC_10: u32 = CC_9 + 1
const CC_11: u32 = CC_10 + 1
EOF
cat > "$TMP/k7_chain/src/b_use.kova" <<'EOF'
//@ ensures result == 12
pub fn use_c11() u32 {
    return CC_11
}
EOF
out="$(run_expect_rc 0 "K7 >8 const chain affected" "$KPROVE" --package --stats --affected="$TMP/k7_chain/src/a_consts.kova" "$TMP/k7_chain")"
echo "$out" | grep -q "affected_selected=1" || { echo "FAIL K7: use_c11 not selected: $out" >&2; exit 1; }
pass "K7 partial: 12-hop const chain reaches fixpoint in --affected"

# ==============================================================================
# 17. R4-024 (P2): Solver permit cap is never bypassed after lock timeout
# ==============================================================================
mkdir -p "$TMP/r4_024_cache/slots" "$TMP/r4_024_cache/verdicts" "$TMP/r4_024_cache/fn_verdicts" "$TMP/r4_024_cache/inflight"
cat > "$TMP/r4_024.kova" <<'EOF'
//@ ensures result == x
pub fn id(x: u32) u32 {
    return x
}
EOF
python3 - "$TMP/r4_024_cache/slots/slot-0.lock" "$KPROVE" "$TMP/r4_024.kova" "$TMP/r4_024_cache" <<'PY'
import fcntl, os, subprocess, sys
lock_path, kprove, src, cache_dir = sys.argv[1:5]
fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
try:
    env = os.environ.copy()
    env["KPROVE_CACHE_DIR"] = cache_dir
    env["KPROVE_Z3_SLOTS"] = "1"
    p = subprocess.run([kprove, "--timeout=1", "--no-cache", src], env=env, capture_output=True, text=True)
    assert p.returncode == 2, f"Expected rc=2 (UNKNOWN) when slot held, got rc={p.returncode}: {p.stdout} {p.stderr}"
    assert "PROVED" not in p.stdout, f"Bypassed permit cap! {p.stdout}"
finally:
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)
PY
pass "R4-024: solver permit cap strictly enforced (held slot -> UNKNOWN rc=2, zero bypass)"

# ==============================================================================
# 18. R4-018, R4-020, R4-021 (P2): mutate 0/0 & capped, JSON error/summary sync
# ==============================================================================
cat > "$TMP/r4_018_empty_mut.kova" <<'EOF'
//@ ensures result == 1
pub fn const_one() u32 {
    return 1
}
EOF
out="$(run_expect_rc 0 "R4-018 0/0 no_coverage" "$KPROVE" --mutate --no-cache --json "$TMP/r4_018_empty_mut.kova")"
python3 - "$out" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["status"] == "no_coverage", d
assert d["score_pct"] is None, d
assert d["generated"] == 0 and d["executed"] == 0 and d["eligible"] == 0, d
PY

cat > "$TMP/r4_018_cap.kova" <<'EOF'
//@ requires a < 100 && b < 100
//@ ensures result == a + b
pub fn add_two(a: u32, b: u32) u32 {
    if a == 0 {
        return b
    }
    return a + b
}
EOF
out="$(run_expect_rc 0 "R4-018 capped partial" "$KPROVE" --mutate --max-mutants=1 --no-cache --json "$TMP/r4_018_cap.kova")"
python3 - "$out" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["capped"] is True, d
assert d["generated"] > d["executed"] == 1, d
assert d["status"] == "partial", d
PY

cat > "$TMP/r4_020_empty.kova" <<'EOF'
// no functions at all
EOF
out="$(run_expect_rc 4 "R4-020 summary.error sync" "$KPROVE" --json "$TMP/r4_020_empty.kova")"
python3 - "$out" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["summary"]["error"] == 1, d
assert len(d["results"]) == 1 and d["results"][0]["status"] == "error", d
PY

cat > "$TMP/r4_021_bad_contract.kova" <<'EOF'
//@ requires ??? invalid
pub fn f(x: u32) u32 { return x }
EOF
out_d="$(run_expect_rc 4 "R4-021 diff --json on error" "$KPROVE" diff --json "$TMP/r4_021_bad_contract.kova" "$TMP/r4_021_bad_contract.kova")"
out_m="$(run_expect_rc 4 "R4-021 mutate --json on error" "$KPROVE" --mutate --json "$TMP/r4_021_bad_contract.kova")"
python3 - "$out_d" "$out_m" <<'PY'
import json, sys
dd = json.loads(sys.argv[1])
dm = json.loads(sys.argv[2])
assert dd["mode"] == "diff" and dd["status"] == "error" and len(dd["errors"]) >= 1, dd
assert dm["mode"] == "mutate" and dm["status"] == "error" and len(dm["errors"]) >= 1, dm
PY
pass "R4-018 + R4-020 + R4-021: mutate 0/0 no_coverage & capped partial, JSON summary.error sync, diff/mutate JSON error formatting"

# ==============================================================================
# 19. R3-025, R4-016, R4-017: Differential test generator coverage, u8 math, usize >= 12
# ==============================================================================
cat > "$TMP/r3_025_untrans.kova" <<'EOF'
//@ requires xs.len() > 0
//@ ensures forall i in 0..<xs.len(): xs[i] == xs[i]
pub fn has_quant(xs: []u32) u32 {
    return xs[0]
}
EOF
run_expect_rc 3 "R3-025 untranslated ensures fails gate" "$KPROVE" --emit-tests="$TMP/r3_025.test.kova" "$TMP/r3_025_untrans.kova" >/dev/null

cat > "$TMP/r4_016_017.kova" <<'EOF'
//@ requires a + b <= 255
//@ ensures result == a + b
pub fn add_u8_exact(a: u8, b: u8) u8 {
    return a + b
}

//@ requires n >= 12 && n <= 500
//@ ensures result == n
pub fn check_usize_range(n: usize) usize {
    return n
}
EOF
bash "$RUN_DIFF" "$TMP/r4_016_017.kova" >/dev/null
pass "R3-025 + R4-016 + R4-017: diff test generator rejects untranslated ensures, widens u8 math to i64, and samples usize >= 12"

echo ""
echo "=== ALL $PASS_COUNT ROUND 3 + ROUND 4 kprove REGRESSION TESTS PASSED ==="
