#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

WORK="$(mktemp -d /tmp/kprove_track3_XXXXXX)"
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
    echo "FAIL [$label]: missing expected output substring '$want_pat'"
    echo "$out" | sed 's/^/  /'
    fail=$((fail + 1))
    return
  fi
  echo "PASS [$label] (rc=$rc)"
  pass=$((pass + 1))
}

echo "=== 1. Fixed-size array fields [N]T in structs, locals, params (POSITIVE, Z3+cvc5) ==="
cat > "$WORK/arr_good.kova" <<'EOF'
//@ invariant head < 4 && (forall i in 0..<4: counts[i] <= 100)
pub struct Ring {
    pub active: [3]bool,
    pub counts: [4]u32,
    pub head: u32,
}

//@ ensures result.head == 0
//@ ensures forall i in 0..<3: !result.active[i]
//@ ensures forall i in 0..<4: result.counts[i] == 0
pub fn make_ring() Ring {
    return Ring{
        active: [3]bool.filled(false),
        counts: [4]u32.filled(0),
        head: 0,
    }
}

//@ requires idx < 3
//@ modifies r.active
//@ ensures r.active[idx] == val
//@ ensures forall i in 0..<3: (i != idx ==> r.active[i] == old(r.active[i]))
//@ ensures r.head == old(r.head)
//@ ensures forall j in 0..<4: r.counts[j] == old(r.counts[j])
pub fn (r: mut Ring)->set_active(idx: usize, val: bool) {
    r.active[idx] = val
}

//@ requires idx < 4
//@ requires r.counts[idx] < 100
//@ modifies r.counts
//@ ensures r.counts[idx] == old(r.counts[idx]) + 1
//@ ensures forall j in 0..<4: (j != idx ==> r.counts[j] == old(r.counts[j]))
//@ ensures r.active == old(r.active)
pub fn (r: mut Ring)->bump_count(idx: usize) {
    r.counts[idx] += 1
}

//@ requires idx < 3
//@ ensures result >= 10 && result <= 30
pub fn lit_lookup(idx: usize) u32 {
    let vals: [3]u32 = [10, 20, 30]
    return vals[idx]
}

//@ requires forall i in 0..<4: arr[i] <= 1000
//@ ensures result == arr[0] + arr[3]
pub fn sum_ends(arr: [4]u32) u32 {
    let s: []u32 = arr[0..]
    return s[0] + s[3]
}

//@ ensures result[0] == 1 && result[1] == 2 && result[2] == 3
pub fn make_triple() [3]u32 {
    return [1, 2, 3]
}

//@ ensures result == 6
pub fn use_triple() u32 {
    let t: [3]u32 = make_triple()
    return t[0] + t[1] + t[2]
}
EOF
run_expect "arr-good-all" 0 "PROVED" "$WORK/arr_good.kova"

echo "=== 2. Fixed-size array fields [N]T (NEGATIVE / ADVERSARIAL) ==="
cat > "$WORK/arr_oob_read.kova" <<'EOF'
pub struct Ring {
    pub counts: [4]u32,
}

//@ requires idx <= 4
pub fn (r: Ring).bad_read(idx: usize) u32 {
    return r.counts[idx]
}
EOF
run_expect "arr-oob-read" 1 "[bounds]" "$WORK/arr_oob_read.kova"

cat > "$WORK/arr_oob_write.kova" <<'EOF'
pub struct Ring {
    pub active: [3]bool,
}

//@ requires idx <= 3
pub fn (r: mut Ring)->bad_write(idx: usize) {
    r.active[idx] = true
}
EOF
run_expect "arr-oob-write" 1 "[bounds]" "$WORK/arr_oob_write.kova"

cat > "$WORK/arr_bad_inv.kova" <<'EOF'
//@ invariant forall i in 0..<4: counts[i] <= 100
pub struct Ring {
    pub counts: [4]u32,
}

pub fn (r: mut Ring)->break_inv() {
    r.counts[2] = 101
}
EOF
run_expect "arr-break-struct-inv" 1 "[type-invariant]" "$WORK/arr_bad_inv.kova"

cat > "$WORK/arr_bad_modifies.kova" <<'EOF'
pub struct Ring {
    pub active: [3]bool,
    pub counts: [4]u32,
}

//@ modifies r.active
pub fn (r: mut Ring)->bad_frame() {
    r.counts[0] = 7
}
EOF
run_expect "arr-bad-modifies-frame" 1 "[modifies-frame]" "$WORK/arr_bad_modifies.kova"

cat > "$WORK/arr_lit_oob.kova" <<'EOF'
//@ requires idx <= 3
pub fn bad_lit(idx: usize) u32 {
    let vals: [3]u32 = [1, 2, 3]
    return vals[idx]
}
EOF
run_expect "arr-lit-oob" 1 "[bounds]" "$WORK/arr_lit_oob.kova"

echo "=== 3. Stmt.Each (for x in xs / for i, x in xs) over slices & arrays (POSITIVE, Z3+cvc5) ==="
cat > "$WORK/each_good.kova" <<'EOF'
//@ requires forall i in 0..<xs.len(): xs[i] <= 100
//@ ensures result
pub fn all_bounded(xs: []u32) bool {
    for x in xs {
        //@ assert x <= 100
        if x > 100 {
            return false
        }
    }
    return true
}

//@ requires xs.len() <= 1000
//@ requires forall k in 0..<xs.len(): xs[k] <= 100
//@ ensures result <= xs.len() * 100
pub fn sum_slice_indexed(xs: []u32) u64 {
    var total: u64 = 0
    //@ invariant 0 <= i && i <= xs.len()
    //@ invariant total <= i * 100
    for i, x in xs {
        total += u64(x)
    }
    return total
}

//@ requires forall k in 0..<4: arr[k] <= 50
//@ ensures result <= 200
pub fn sum_fixed_array(arr: [4]u32) u32 {
    var total: u32 = 0
    //@ invariant 0 <= i && i <= 4
    //@ invariant total <= i * 50
    for i, x in arr {
        total += x
    }
    return total
}

//@ requires xs.len() <= 100
//@ requires forall k in 0..<xs.len(): xs[k] <= 10
//@ ensures result <= xs.len() * 10
pub fn sum_with_break_continue(xs: []u32) u32 {
    var acc: u32 = 0
    //@ invariant 0 <= i && i <= xs.len()
    //@ invariant acc <= i * 10
    for i, x in xs {
        if x == 0 {
            continue
        }
        if x == 9 {
            break
        }
        acc += x
    }
    return acc
}

//@ invariant forall k in 0..<4: counts[k] <= 50
pub struct Bucket {
    pub counts: [4]u32,
}

//@ ensures result <= 200
pub fn (b: Bucket).sum_counts() u32 {
    var total: u32 = 0
    //@ invariant 0 <= i && i <= 4
    //@ invariant total <= i * 50
    for i, c in b.counts {
        total += c
    }
    return total
}
EOF
run_expect "each-good-all" 0 "PROVED" "$WORK/each_good.kova"
run_expect "each-dump-vir" 0 "each=" "$WORK/each_good.kova" --dump-vir

cat > "$WORK/each_linear_good.kova" <<'EOF'
//@ must_consume
pub struct Token {
    pub id: u32,
}

pub fn make_tok(id: u32) Token {
    return Token{ id: id }
}

//@ consumes t
pub fn (t: Token).drop_tok() u32 {
    return t.id
}

//@ requires xs.len() <= 100
pub fn linear_each_ok(xs: []u32) u32 {
    var sum: u32 = 0
    //@ invariant sum >= 0
    for x in xs {
        let t: Token = make_tok(x)
        sum +%= t.drop_tok()
    }
    return sum
}
EOF
run_expect "each-linear-good" 0 "PROVED" "$WORK/each_linear_good.kova"

cat > "$WORK/each_linear_bad_break.kova" <<'EOF'
//@ must_consume
pub struct Token {
    pub id: u32,
}

pub fn make_tok(id: u32) Token {
    return Token{ id: id }
}

//@ consumes t
pub fn (t: Token).drop_tok() u32 {
    return t.id
}

//@ requires xs.len() <= 100
pub fn linear_each_leak_break(xs: []u32) u32 {
    var sum: u32 = 0
    //@ invariant sum >= 0
    for x in xs {
        let t: Token = make_tok(x)
        if x == 0 {
            break
        }
        sum +%= t.drop_tok()
    }
    return sum
}
EOF
run_expect "each-linear-bad-break" 1 "[must-consume]" "$WORK/each_linear_bad_break.kova"

echo "=== 4. Stmt.Each (NEGATIVE / ADVERSARIAL) ==="
cat > "$WORK/each_bad_inv.kova" <<'EOF'
//@ requires xs.len() <= 100
pub fn bad_each_inv(xs: []u32) u64 {
    var total: u64 = 0
    //@ invariant 0 <= i && i <= xs.len()
    //@ invariant total <= i * 10
    for i, x in xs {
        if x <= 100 {
            total += u64(x)
        }
    }
    return total
}
EOF
run_expect "each-bad-inv-preserved" 1 "[loop-invariant-preserved]" "$WORK/each_bad_inv.kova"

cat > "$WORK/each_bad_continue.kova" <<'EOF'
//@ requires xs.len() <= 100
pub fn bad_each_continue(xs: []u32) u32 {
    var total: u32 = 0
    //@ invariant 0 <= i && i <= xs.len()
    //@ invariant total == i
    for i, x in xs {
        if x == 0 {
            continue
        }
        total += 1
    }
    return total
}
EOF
run_expect "each-bad-continue" 1 "[loop-invariant-preserved]" "$WORK/each_bad_continue.kova"

cat > "$WORK/each_no_inv_mut.kova" <<'EOF'
//@ requires xs.len() == 0
//@ ensures result == 0
pub fn each_no_inv(xs: []u32) u32 {
    var total: u32 = 0
    for x in xs {
        total +%= x
    }
    return total
}
EOF
run_expect "each-missing-inv-unsupported" 3 "UNSUPPORTED" "$WORK/each_no_inv_mut.kova"

cat > "$WORK/each_list_unsupported.kova" <<'EOF'
pub fn each_list(xs: List<u32>) u32 {
    var total: u32 = 0
    //@ invariant total >= 0
    for x in xs {
        total +%= x
    }
    return total
}
EOF
run_expect "each-list-unsupported" 3 "UNSUPPORTED" "$WORK/each_list_unsupported.kova"

echo "=== 5. Verified Recursion with //@ decreases (POSITIVE, Z3+cvc5) ==="
cat > "$WORK/rec_good.kova" <<'EOF'
//@ decreases n
//@ ensures result == 0
pub fn countdown(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return countdown(n - 1)
}

//@ requires n <= 1000
//@ decreases n
//@ ensures result == n * (n + 1) / 2
pub fn sum_to(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return n + sum_to(n - 1)
}

//@ requires a > 0 && b > 0
//@ decreases b
//@ ensures result > 0
pub fn gcd_pos(a: u32, b: u32) u32 {
    let r: u32 = a % b
    if r == 0 {
        return b
    }
    return gcd_pos(b, r)
}
EOF
run_expect "rec-good-all" 0 "PROVED" "$WORK/rec_good.kova"

# Verify --emit-proof-cert handles self-recursive functions cleanly without infinite loops!
CERT_OUT="$WORK/rec.kproof"
run_expect "rec-emit-cert" 0 "PROVED" "$WORK/rec_good.kova" --emit-proof-cert="$CERT_OUT"
if [[ ! -f "$CERT_OUT" ]] || ! grep -Fq "countdown" "$CERT_OUT"; then
  echo "FAIL [rec-cert-contents]: expected countdown in $CERT_OUT"
  fail=$((fail + 1))
else
  echo "PASS [rec-cert-contents]: countdown emitted in kprove-cert-v4"
  pass=$((pass + 1))
fi

# Verify K4 excludes a private self-only recursive helper with requires (no non-self caller)
cat > "$WORK/rec_k4_self_only.kova" <<'EOF'
//@ requires n <= 10
//@ decreases n
//@ ensures result == 0
fn dead_self_rec(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return dead_self_rec(n - 1)
}

//@ ensures result == 1
pub fn ok_entry() u32 {
    return 1
}
EOF
CERT_K4="$WORK/rec_k4.kproof"
run_expect "rec-k4-self-only-verify" 0 "PROVED" "$WORK/rec_k4_self_only.kova" --emit-proof-cert="$CERT_K4"
if grep -Fq "dead_self_rec" "$CERT_K4" || ! grep -Fq "ok_entry" "$CERT_K4"; then
  echo "FAIL [rec-k4-self-only-cert]: dead_self_rec must NOT be certified; ok_entry must be"
  cat "$CERT_K4" | sed 's/^/  /'
  fail=$((fail + 1))
else
  echo "PASS [rec-k4-self-only-cert]: private self-only recursive fn excluded from cert"
  pass=$((pass + 1))
fi

echo "=== 6. Verified Recursion (NEGATIVE / ADVERSARIAL) ==="
cat > "$WORK/rec_nondecreasing.kova" <<'EOF'
//@ decreases n
//@ ensures result == 0
pub fn stuck(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return stuck(n)
}
EOF
run_expect "rec-nondecreasing" 1 "[decreases-strict]" "$WORK/rec_nondecreasing.kova"

cat > "$WORK/rec_increasing.kova" <<'EOF'
//@ requires n <= 100
//@ decreases n
//@ ensures result == 0
pub fn diverge(n: u32) u32 {
    if n == 0 || n >= 100 {
        return 0
    }
    return diverge(n + 1)
}
EOF
run_expect "rec-increasing" 1 "[decreases-strict]" "$WORK/rec_increasing.kova"

cat > "$WORK/rec_negative_dec.kova" <<'EOF'
//@ requires n <= 10
//@ decreases n - 5
//@ ensures result == 0
pub fn neg_measure(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return neg_measure(n - 1)
}
EOF
run_expect "rec-negative-measure" 1 "[decreases-nonneg]" "$WORK/rec_negative_dec.kova"

cat > "$WORK/rec_bad_ensures.kova" <<'EOF'
//@ requires n <= 100
//@ decreases n
//@ ensures result == n + 1
pub fn bad_post(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return n + bad_post(n - 1)
}
EOF
run_expect "rec-bad-ensures" 1 "[ensures]" "$WORK/rec_bad_ensures.kova"

cat > "$WORK/rec_missing_dec.kova" <<'EOF'
//@ requires n <= 10
//@ ensures result == 0
pub fn no_dec_rec(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return no_dec_rec(n - 1)
}
EOF
run_expect "rec-missing-decreases-unsupported" 3 "UNSUPPORTED" "$WORK/rec_missing_dec.kova"

cat > "$WORK/rec_mutual.kova" <<'EOF'
//@ decreases n
//@ ensures result == 0
pub fn even_rec(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return odd_rec(n - 1)
}

//@ decreases n
//@ ensures result == 0
pub fn odd_rec(n: u32) u32 {
    if n == 0 {
        return 0
    }
    return even_rec(n - 1)
}
EOF
run_expect "rec-mutual-unsupported" 3 "UNSUPPORTED" "$WORK/rec_mutual.kova"

cat > "$WORK/rec_unattached_dec.kova" <<'EOF'
//@ decreases n

pub fn floating_dec(n: u32) u32 {
    return n
}
EOF
run_expect "rec-unattached-decreases-error" 4 "decreases" "$WORK/rec_unattached_dec.kova"

echo ""
echo "=== TRACK 3 EXTENSIONS SUMMARY: ${pass} passed, ${fail} failed ==="
if [[ "$fail" -gt 0 ]]; then
  exit 1
fi
