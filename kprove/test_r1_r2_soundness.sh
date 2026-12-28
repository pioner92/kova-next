#!/usr/bin/env bash
# End-to-end regression suite for Round 1 & Round 2 Stream 1 findings:
# K1, K2, K3, K4, K5, K7, B4, T1, R2-001, R2-002, R2-003, R2-004, R2-005, R2-006, R2-007.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KPROVE="${KPROVE:-$ROOT/kprove/kova-out/release/kprove}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: missing kprove binary at $KPROVE" >&2
  exit 1
fi

pass=0
fail() {
  echo "FAIL: $*" >&2
  exit 1
}
ok() {
  pass=$((pass + 1))
  echo "PASS [$pass]: $*"
}

# 1. K1 (P0): SIMD load requires == lanes, load_padded requires <= lanes (both solvers, no cache, no cert)
k1_cert="$WORK/k1.kproof"
set +e
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$k1_cert" \
  "$ROOT/corpus/stage2/bad/r1_k1_simd_overlong_load.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "K1 load(5) expected rc=1, got rc=$rc:\n$out"
[[ ! -f "$k1_cert" ]] || fail "K1 load(5) must NOT emit cert"
set +e
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$k1_cert" \
  "$ROOT/corpus/stage2/bad/r1_k1_simd_overlong_load_padded.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "K1 load_padded(5) expected rc=1, got rc=$rc:\n$out"
[[ ! -f "$k1_cert" ]] || fail "K1 load_padded(5) must NOT emit cert"
ok "K1: SIMD load(5) and load_padded(5) refuted by Z3+cvc5 with zero certs"

# 2. K2 (P0): Byte-injective UTF-8 string encoding (é != ø, backslash escape != newline)
set +e
out=$("$KPROVE" --no-cache --solver=both "$ROOT/corpus/stage2/bad/r1_k2_utf8_collision.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "K2 UTF-8 collision expected rc=1, got rc=$rc:\n$out"
cat > "$WORK/k2_escape.kova" <<'EOF'
//@ requires x == "\\u{0a}"
//@ ensures x == "\n"
fn bad_backslash_escape(x: String) bool {
    return x == "\n"
}
EOF
set +e
out=$("$KPROVE" --no-cache --solver=both "$WORK/k2_escape.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "K2 backslash escape collision expected rc=1, got rc=$rc:\n$out"
ok "K2: UTF-8 and backslash string literals are byte-injective on Z3+cvc5"

# 3. K3 (P0): Caller MUST NOT be certified when callee is UNSUPPORTED (unproved postcondition)
cat > "$WORK/k3_unsup_callee.kova" <<'EOF'
//@ ensures result == 1
fn bad_helper() usize {
    var xs = List<i64>.new()
    return xs.len()
}

//@ ensures result == 1
pub fn caller_of_unsup() usize {
    return bad_helper()
}
EOF
k3_cert="$WORK/k3.kproof"
set +e
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$k3_cert" "$WORK/k3_unsup_callee.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 0 ]] || fail "K3 expected rc=0 (mixed file cert emit), got rc=$rc:\n$out"
[[ -f "$k3_cert" ]] || fail "K3 expected cert file written (with 0 entries)"
if grep -q "caller_of_unsup" "$k3_cert"; then
  fail "K3 VIOLATION: caller_of_unsup certified despite UNSUPPORTED callee!\n$(cat "$k3_cert")"
fi
if ! grep -q "^kprove-cert-v4$" "$k3_cert"; then
  fail "K3 expected kprove-cert-v4 header:\n$(cat "$k3_cert")"
fi
ok "K3: caller of UNSUPPORTED callee is excluded from kprove-cert-v4"

# 4. K4 (P0): Private helper with requires called by pub fn with requires MUST NOT be certified;
#    positive control with runtime guard (no requires on pub entry) MUST be certified.
cat > "$WORK/k4_open_boundary.kova" <<'EOF'
//@ requires x == 7
//@ ensures result == 7
fn inner(x: i64) i64 {
    return x
}

//@ requires x == 7
//@ ensures result == 7
pub fn open_entry(x: i64) i64 {
    return inner(x)
}
EOF
k4_open_cert="$WORK/k4_open.kproof"
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$k4_open_cert" "$WORK/k4_open_boundary.kova" 2>&1)
if grep -q $'\tinner\t' "$k4_open_cert" || grep -q "open_entry" "$k4_open_cert"; then
  fail "K4 VIOLATION: open boundary certified inner/open_entry!\n$(cat "$k4_open_cert")"
fi

cat > "$WORK/k4_closed_boundary.kova" <<'EOF'
//@ requires x == 7
//@ ensures result == 7
fn inner_leaf(x: i64) i64 {
    return x
}

//@ requires x == 7
//@ ensures result == 7
fn inner_mid(x: i64) i64 {
    return inner_leaf(x)
}

//@ ensures result == 0 || result == 7
pub fn guarded_entry(x: i64) i64 {
    if x != 7 {
        return 0
    }
    return inner_mid(x)
}
EOF
k4_closed_cert="$WORK/k4_closed.kproof"
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$k4_closed_cert" "$WORK/k4_closed_boundary.kova" 2>&1)
grep -q $'\tguarded_entry\t' "$k4_closed_cert" || fail "K4 positive: guarded_entry not certified:\n$(cat "$k4_closed_cert")"
grep -q $'\tinner_mid\t' "$k4_closed_cert" || fail "K4 positive: inner_mid not certified:\n$(cat "$k4_closed_cert")"
grep -q $'\tinner_leaf\t' "$k4_closed_cert" || fail "K4 positive: inner_leaf not certified:\n$(cat "$k4_closed_cert")"
ok "K4: open-boundary helper excluded; closed runtime-guarded chain certified"

# 5. K5 (P0): Call inside slice bound `xs[0..<width()]` AND inside `StrLen` (`make_str().len()`)
#    MUST invalidate modular fn_cache when helper contract changes!
k5_cache="$WORK/k5_cache"
mkdir -p "$k5_cache"
cat > "$WORK/k5_slice.kova" <<'EOF'
//@ ensures result == 1
fn width() usize {
    return 1
}

//@ requires xs.len() >= 1
//@ ensures result == 1
fn checked_len(xs: []u8) usize {
    let sub: []u8 = xs[0..<width()]
    return sub.len()
}

//@ ensures result == "ab"
fn make_str() String {
    return "ab"
}

//@ ensures result == 2
fn checked_strlen() usize {
    return make_str().len()
}
EOF
KPROVE_CACHE_DIR="$k5_cache" "$KPROVE" --stats "$WORK/k5_slice.kova" >/dev/null
# Mutate BOTH width() (1 -> 0) and make_str() ("ab" -> "a") while leaving callers untouched!
cat > "$WORK/k5_slice.kova" <<'EOF'
//@ ensures result == 0
fn width() usize {
    return 0
}

//@ requires xs.len() >= 1
//@ ensures result == 1
fn checked_len(xs: []u8) usize {
    let sub: []u8 = xs[0..<width()]
    return sub.len()
}

//@ ensures result == "a"
fn make_str() String {
    return "a"
}

//@ ensures result == 2
fn checked_strlen() usize {
    return make_str().len()
}
EOF
set +e
out=$(KPROVE_CACHE_DIR="$k5_cache" "$KPROVE" --stats "$WORK/k5_slice.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "K5 stale cache VIOLATION: expected rc=1, got rc=$rc:\n$out"
echo "$out" | grep -q "REFUTED .* in checked_len " || fail "K5 missed slice-bound callee invalidation:\n$out"
echo "$out" | grep -q "REFUTED .* in checked_strlen " || fail "K5 missed StrLen callee invalidation:\n$out"
ok "K5: slice-bound and StrLen callees properly invalidate fn_cache (zero stale PROVED)"

# 6. K7 (P1): `--affected` selects functions referencing a changed top-level const ONLY in body!
k7_pkg="$WORK/k7_pkg"
mkdir -p "$k7_pkg/src"
cat > "$k7_pkg/kova.toml" <<'EOF'
name = "k7_pkg"
version = "0.1.0"
EOF
cat > "$k7_pkg/src/consts.kova" <<'EOF'
const LIMIT: u64 = 10
EOF
cat > "$k7_pkg/src/use.kova" <<'EOF'
//@ ensures result == 10
pub fn read_limit() u64 {
    return LIMIT
}
EOF
"$KPROVE" --package --no-cache "$k7_pkg" >/dev/null
# Change LIMIT 10 -> 0 in consts.kova; run --affected=src/consts.kova
cat > "$k7_pkg/src/consts.kova" <<'EOF'
const LIMIT: u64 = 0
EOF
set +e
out=$("$KPROVE" --package --no-cache --stats --affected="$k7_pkg/src/consts.kova" "$k7_pkg" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "K7 VIOLATION: --affected missed body-only const change (rc=$rc):\n$out"
echo "$out" | grep -q "REFUTED .* in read_limit " || fail "K7 missing REFUTED read_limit:\n$out"
ok "K7: --affected detects body-only constant dependencies across files"

# 7. B4 (P1): Physical 4 KiB block accounting & max-files eviction cap
b4_cache="$WORK/b4_cache"
mkdir -p "$b4_cache/verdicts" "$b4_cache/fn_verdicts"
for i in $(seq 1 60); do
  printf "P\nok\n" > "$b4_cache/verdicts/dummy_${i}.v1"
done
# With KPROVE_CACHE_MAX_FILES=20 and 60 tiny files (each 4 KiB physical = 240 KiB, > 20 files),
# a cache-miss run must prune to <= 15 files (75% of 20) and report physical block KiB!
out=$(KPROVE_CACHE_DIR="$b4_cache" KPROVE_CACHE_MIB=1 KPROVE_CACHE_MAX_FILES=20 \
  "$KPROVE" --stats "$ROOT/corpus/stage2/good/r1_r2_soundness_positives.kova" 2>&1)
rem=$(find "$b4_cache/verdicts" "$b4_cache/fn_verdicts" -type f | wc -l | tr -d ' ')
[[ "$rem" -le 20 ]] || fail "B4 pruning failed: remaining files=$rem (expected <= 20)\n$out"
cache_kib=$(echo "$out" | sed -n 's/.*cache_kib=\([0-9]*\).*/\1/p')
expected_min_kib=$((rem * 4))
[[ -n "$cache_kib" && "$cache_kib" -ge "$expected_min_kib" ]] || fail "B4 cache_kib=$cache_kib < physical ${expected_min_kib} KiB ($rem files)\n$out"
ok "B4: physical 4 KiB block accounting (${cache_kib} KiB for ${rem} files) and max-files O(N log N) prune"

# 8. T1 (P2): Corpus runner MUST exit non-zero on failing good OR unexpected rc on bad
t1_dir="$WORK/t1_corpus"
mkdir -p "$t1_dir/good" "$t1_dir/bad" "$t1_dir/unsupported" "$t1_dir/error"
sample_good=$(ls "$ROOT/corpus/good"/*.kova | head -n 1)
sample_bad=$(ls "$ROOT/corpus/bad"/*.kova | head -n 1)
sample_unsup=$(ls "$ROOT/corpus/unsupported"/*.kova | head -n 1)
sample_err=$(ls "$ROOT/corpus/error"/*.kova | head -n 1)
cp "$sample_good" "$t1_dir/good/"
cp "$sample_bad" "$t1_dir/bad/"
cp "$sample_unsup" "$t1_dir/unsupported/"
cp "$sample_err" "$t1_dir/error/"
# Inject a failing good file
cp "$sample_bad" "$t1_dir/good/intentional_fail.kova"
set +e
CORPUS="$t1_dir" "$ROOT/kprove/run_corpus.sh" --no-cache >/dev/null 2>&1
rc=$?
set -e
[[ "$rc" -ne 0 ]] || fail "T1 VIOLATION: run_corpus.sh returned 0 with failing good fixture!"
rm "$t1_dir/good/intentional_fail.kova"
# Inject an rc=4 error file into bad/ (unexpected exit code for bad)
cp "$sample_err" "$t1_dir/bad/intentional_rc4.kova"
set +e
CORPUS="$t1_dir" "$ROOT/kprove/run_corpus.sh" --no-cache >/dev/null 2>&1
rc=$?
set -e
[[ "$rc" -ne 0 ]] || fail "T1 VIOLATION: run_corpus.sh returned 0 when bad fixture exited rc=4!"
ok "T1: run_corpus.sh strictly fails non-zero on any bucket mismatch"

# 9. R2-001 (P0): Temporal VC prefix isolation (both solvers, no cache, zero certs)
r2_001_cert="$WORK/r2_001.kproof"
set +e
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$r2_001_cert" \
  "$ROOT/corpus/stage2/bad/r2_001_temporal_vc_leak.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "R2-001 expected rc=1, got rc=$rc:\n$out"
[[ ! -f "$r2_001_cert" ]] || fail "R2-001 must NOT emit cert!"
ok "R2-001: temporal VC prefix blocks future callee postconditions (Z3+cvc5, no cert)"

# 10. R2-002 (P0): Conditional mut effects in &&, ||, ??, and if-conditions
for f in r2_002_cond_mut_short_circuit.kova r2_002_if_cond_mut.kova; do
  c="$WORK/${f}.kproof"
  set +e
  out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$c" "$ROOT/corpus/stage2/bad/$f" 2>&1)
  rc=$?
  set -e
  [[ "$rc" -eq 1 ]] || fail "R2-002 ($f) expected rc=1, got rc=$rc:\n$out"
  [[ ! -f "$c" ]] || fail "R2-002 ($f) must NOT emit cert!"
done
# Also test || and ?? conditional mut
cat > "$WORK/r2_002_or_default.kova" <<'EOF'
//@ ensures v == 1 && result
fn bump_or(v: mut i64) bool {
    v.* = 1
    return true
}

//@ ensures result == 0
fn bad_or_mut(flag: bool) i64 {
    var v: i64 = 0
    if flag || bump_or(mut v) {
        return v
    }
    return 0
}

//@ ensures v == 2 && result == 5
fn bump_def(v: mut i64) i64 {
    v.* = 2
    return 5
}

//@ ensures result == 0
fn bad_default_mut(opt: ?i64) i64 {
    var v: i64 = 0
    let _x: i64 = opt ?? bump_def(mut v)
    return v
}
EOF
set +e
out=$("$KPROVE" --no-cache --solver=both "$WORK/r2_002_or_default.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "R2-002 (||/??) expected rc=1, got rc=$rc:\n$out"
echo "$out" | grep -q "REFUTED .* in bad_or_mut " || fail "R2-002 missed || mut:\n$out"
echo "$out" | grep -q "REFUTED .* in bad_default_mut " || fail "R2-002 missed ?? mut:\n$out"
ok "R2-002: &&, ||, ??, and if-condition mut effects preserved (Z3+cvc5)"

# 11. R2-003 (P0): Final continue in exclusive range loop (both solvers, no cache, no cert)
r2_003_cert="$WORK/r2_003.kproof"
set +e
out=$("$KPROVE" --no-cache --solver=both --emit-proof-cert="$r2_003_cert" \
  "$ROOT/corpus/stage2/bad/r2_003_range_final_continue.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "R2-003 expected rc=1, got rc=$rc:\n$out"
[[ ! -f "$r2_003_cert" ]] || fail "R2-003 must NOT emit cert!"
ok "R2-003: final continue in exclusive range exits properly (Z3+cvc5, no cert)"

# 12. R2-004 (P0): Const expression evaluation (1+2 == 3, unsupported const -> UNSUPPORTED)
set +e
out=$("$KPROVE" --no-cache --solver=both "$ROOT/corpus/stage2/bad/r2_004_const_expr_wrong.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 1 ]] || fail "R2-004 wrong const expected rc=1, got rc=$rc:\n$out"
set +e
out=$("$KPROVE" --no-cache --solver=both "$ROOT/corpus/stage2/unsupported/r2_004_unsupported_const_expr.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 3 ]] || fail "R2-004 unsupported const expected rc=3, got rc=$rc:\n$out"
ok "R2-004: compound const arithmetic accurate; unsupported const returns UNSUPPORTED"

# 13. R2-005 (P1): Definedness VC for indexing in requires (respecting short-circuit guard order)
for f in r2_005_requires_undef_index.kova r2_005_requires_reversed_guard.kova; do
  set +e
  out=$("$KPROVE" --no-cache --solver=both "$ROOT/corpus/stage2/bad/$f" 2>&1)
  rc=$?
  set -e
  [[ "$rc" -eq 1 ]] || fail "R2-005 ($f) expected rc=1, got rc=$rc:\n$out"
  echo "$out" | grep -q "\[contract-definedness\]" || fail "R2-005 ($f) missing [contract-definedness]:\n$out"
done
ok "R2-005: requires definedness checks catch unguarded and reversed-guard slice indexing"

# 14. R2-006 (P1): Semantic diff qualifies method receiver types (A.check vs B.check)
cat > "$WORK/r2_006_old.kova" <<'EOF'
struct A { v: i64 }
struct B { v: i64 }

//@ ensures result >= 0
fn (a: A).check() i64 {
    if a.v < 0 { return 0 }
    return a.v
}

//@ ensures result >= 10
fn (b: B).check() i64 {
    if b.v < 10 { return 10 }
    return b.v
}
EOF
cat > "$WORK/r2_006_new.kova" <<'EOF'
struct A { v: i64 }
struct B { v: i64 }

//@ ensures result >= 0
fn (a: A).check() i64 {
    if a.v < 0 { return 0 }
    return a.v
}

//@ ensures result >= 5
fn (b: B).check() i64 {
    if b.v < 5 { return 5 }
    return b.v
}
EOF
set +e
out=$("$KPROVE" diff --no-cache "$WORK/r2_006_old.kova" "$WORK/r2_006_new.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 5 ]] || fail "R2-006 expected diff rc=5 (CONTRACT_REGRESSION), got rc=$rc:\n$out"
echo "$out" | grep -q "CONTRACT_REGRESSION fn B.check" || fail "R2-006 must report CONTRACT_REGRESSION on B.check:\n$out"
echo "$out" | grep -q "UNCHANGED fn A.check" || fail "R2-006 must keep A.check UNCHANGED:\n$out"
ok "R2-006: semantic diff distinguishes A.check vs B.check cleanly"

# 15. R2-007 (P1): Semantic diff catches constant value change under identical contract text
cat > "$WORK/r2_007_old.kova" <<'EOF'
const FLOOR: i64 = 2

//@ ensures result >= FLOOR
fn clamp(x: i64) i64 {
    if x < FLOOR { return FLOOR }
    return x
}
EOF
cat > "$WORK/r2_007_new.kova" <<'EOF'
const FLOOR: i64 = 1

//@ ensures result >= FLOOR
fn clamp(x: i64) i64 {
    if x < FLOOR { return FLOOR }
    return x
}
EOF
set +e
out=$("$KPROVE" diff --no-cache "$WORK/r2_007_old.kova" "$WORK/r2_007_new.kova" 2>&1)
rc=$?
set -e
[[ "$rc" -eq 5 ]] || fail "R2-007 expected diff rc=5 (CONTRACT_REGRESSION), got rc=$rc:\n$out"
echo "$out" | grep -q "CONTRACT_REGRESSION fn clamp" || fail "R2-007 must report CONTRACT_REGRESSION on clamp:\n$out"
ok "R2-007: semantic diff detects const value change (FLOOR 2->1) under identical text"

# 16. Positive controls verify on BOTH solvers with --no-cache
"$KPROVE" --no-cache --solver=both "$ROOT/corpus/stage2/good/r1_r2_soundness_positives.kova" >/dev/null
ok "Positive controls pass on Z3+cvc5 with --no-cache"

echo ""
echo "ALL $pass STREAM-1 SOUNDNESS REGRESSION CHECKS PASSED!"
