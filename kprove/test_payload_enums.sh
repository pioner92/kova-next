#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"
KOVA_PROVED="${KOVA_PROVED_BIN:-${KOVA_PROVED:-$ROOT/../kova_fork/src_work/kova-out/release/kova_proved}}"
ALLOW_MISSING_FORK=0

for arg in "$@"; do
  case "$arg" in
    --allow-missing-fork) ALLOW_MISSING_FORK=1 ;;
    *)
      echo "ERROR: unknown argument '$arg' (supported: --allow-missing-fork)" >&2
      exit 2
      ;;
  esac
done

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

WORK="$(mktemp -d /tmp/kprove_payload_enums_XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

pass=0
fail=0
skipped=0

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
# 1. Positive: single-field, multi-field, String, unit-enum payloads + VIR dump
# ==============================================================================
echo "=== 1. Single & multi-field payload enums + match + no_alloc/no_panic/pure ==="
cat > "$WORK/payload_basic_good.kova" <<'EOF'
import std

pub enum Mode implements std::Equality {
    Fast,
    Safe,
}

pub enum Val implements std::Equality {
    None,
    Int {
        x: i32,
    },
    Pair {
        a: i32,
        b: bool,
    },
    Tagged {
        mode: Mode,
        code: u16,
    },
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires v == Val.Int ==> (v.x >= -1000 && v.x <= 1000)
//@ requires v == Val.Pair ==> (v.a >= -1000 && v.a <= 1000)
//@ ensures v == Val.None ==> result == 0
//@ ensures v == Val.Int ==> result == v.x + 1
//@ ensures (v == Val.Pair && v.b) ==> result == v.a + 2
//@ ensures (v == Val.Pair && !v.b) ==> result == v.a
//@ ensures v == Val.Tagged ==> result >= 0
pub fn (v: Val).eval_val() i32 {
    match v {
        Val.None => return 0
        Val.Int => return v.x + 1
        Val.Pair => {
            if v.b {
                return v.a + 2
            }
            return v.a
        }
        Val.Tagged => {
            match v.mode {
                Mode.Fast => return i32(v.code)
                Mode.Safe => return i32(v.code) + 1
            }
        }
    }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures v == Val.Int ==> result
//@ ensures v != Val.Int ==> !result
pub fn (v: Val).is_int_wildcard() bool {
    match v {
        Val.Int => return true
        _ => return false
    }
}

pub enum Labelled implements std::Equality {
    Blank,
    Named {
        tag: String,
        id: u32,
    },
}

//@ ensures v == Labelled.Named ==> (result == v.tag.len())
//@ ensures v == Labelled.Blank ==> result == 0
pub fn (v: Labelled).labelled_len() usize {
    match v {
        Labelled.Blank => return 0
        Labelled.Named => return v.tag.len()
    }
}
EOF
run_expect "basic-payload-good" 0 "PROVED" "$WORK/payload_basic_good.kova"
run_expect "basic-payload-vir-dump" 0 ".@v1.x" "$WORK/payload_basic_good.kova" --dump-vir

# ==============================================================================
# 2. Positive: helper returning payload enum + caller matching + ==/!= equality
# ==============================================================================
echo "=== 2. Helper returning payload enum + caller match + ==/!= equality ==="
cat > "$WORK/payload_helper_eq.kova" <<'EOF'
import std

pub enum Val implements std::Equality {
    None,
    Int {
        x: i32,
    },
    Pair {
        a: i32,
        b: bool,
    },
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires n >= -100 && n <= 100
//@ ensures n == 0 ==> result == Val.None
//@ ensures n > 0 ==> (result == Val.Int && result.x == n)
//@ ensures n < 0 ==> (result == Val.Pair && result.a == -n && result.b)
pub fn make_val(n: i32) Val {
    if n == 0 {
        return Val.None
    }
    if n > 0 {
        return Val.Int{ x: n }
    }
    return Val.Pair{ a: -n, b: true }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires n >= -100 && n <= 100
//@ ensures result >= 0 && result <= 101
pub fn call_and_match(n: i32) i32 {
    let v: Val = make_val(n)
    match v {
        Val.None => return 0
        Val.Int => return v.x
        Val.Pair => {
            if v.b {
                return v.a + 1
            }
            return v.a
        }
    }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result
pub fn eq_unit_variant_ignores_inactive() bool {
    let a: Val = Val.None
    let b: Val = Val.None
    return a == b && a != Val.Int{ x: 0 }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == (x == y)
pub fn eq_active_payload(x: i32, y: i32) bool {
    let a: Val = Val.Int{ x: x }
    let b: Val = Val.Int{ x: y }
    return a == b
}
EOF
run_expect "helper-return-and-eq" 0 "PROVED" "$WORK/payload_helper_eq.kova"
run_expect "helper-vir-variant-lit" 0 "Val.Pair{a:" "$WORK/payload_helper_eq.kova" --dump-vir

# ==============================================================================
# 3. Positive: mut reassignment, if/match phi-merge, in-place variant field mut
# ==============================================================================
echo "=== 3. mut reassignment, phi-merge, and VariantField mutation ==="
cat > "$WORK/payload_mut_phi.kova" <<'EOF'
import std

pub enum Val implements std::Equality {
    None,
    Int {
        x: i32,
    },
    Pair {
        a: i32,
        b: bool,
    },
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires k >= 0 && k <= 500
//@ ensures flag ==> (result == Val.Int && result.x == k + 10)
//@ ensures !flag ==> (result == Val.Pair && result.a == k && !result.b)
pub fn branch_assign_phi(flag: bool, k: i32) Val {
    var v: Val = Val.None
    if flag {
        v = Val.Int{ x: k }
        match v {
            Val.Int => {
                v.x += 10
            }
            _ => {}
        }
    } else {
        v = Val.Pair{ a: k, b: false }
    }
    return v
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires v == Val.Int && v.x < 1000
//@ ensures v == Val.Int && v.x == old(v.x) + 1
pub fn (v: mut Val)->bump_mut_enum() {
    match v {
        Val.Int => {
            v.x += 1
        }
        _ => {}
    }
}
EOF
run_expect "mut-phi-and-variant-assign" 0 "PROVED" "$WORK/payload_mut_phi.kova"

# ==============================================================================
# 4. Positive: scalar struct payload WITH struct invariant + nested field mut
# ==============================================================================
echo "=== 4. Scalar struct payload with struct //@ invariant ==="
cat > "$WORK/payload_struct_inv_good.kova" <<'EOF'
import std

//@ invariant x >= 0 && y >= 0 && x <= 1000 && y <= 1000
pub struct Point {
    pub x: i32,
    pub y: i32,
}

pub enum Msg {
    Empty,
    Boxed {
        pt: Point,
    },
    Delta {
        dx: i32,
    },
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures m == Msg.Empty ==> result == 0
//@ ensures m == Msg.Boxed ==> (result >= 0 && result <= 2000 && result == m.pt.x + m.pt.y)
pub fn (m: Msg).manhattan() i32 {
    match m {
        Msg.Empty => return 0
        Msg.Boxed => return m.pt.x + m.pt.y
        Msg.Delta => return 0
    }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires x >= 0 && x <= 500 && y >= 0 && y <= 500
//@ ensures result == Msg.Boxed && result.pt.x == x + 1 && result.pt.y == y
pub fn build_and_shift(x: i32, y: i32) Msg {
    var m: Msg = Msg.Boxed{ pt: Point{ x: x, y: y } }
    match m {
        Msg.Boxed => {
            m.pt.x += 1
        }
        _ => {}
    }
    return m
}
EOF
run_expect "struct-payload-inv-good" 0 "PROVED" "$WORK/payload_struct_inv_good.kova"

# ==============================================================================
# 5. Positive: //@ ghost & //@ assert inside match arms + contract helper pred
# ==============================================================================
echo "=== 5. //@ ghost, //@ assert in match arms, and pure contract helper ==="
cat > "$WORK/payload_ghost_helper.kova" <<'EOF'
import std

pub enum Val implements std::Equality {
    None,
    Int {
        x: i32,
    },
    Pair {
        a: i32,
        b: bool,
    },
}

pub fn (v: Val).val_weight() i32 {
    match v {
        Val.None => return 0
        Val.Int => {
            if v.x >= 0 && v.x <= 1000 {
                return v.x
            }
            return 0
        }
        Val.Pair => return 1
    }
}

//@ requires v == Val.Int ==> (v.x >= 0 && v.x <= 1000)
//@ ensures result == v.val_weight()
//@ ensures Val.None.val_weight() == 0
pub fn (v: Val).ghost_in_match() i32 {
    //@ ghost let g = 0
    var out: i32 = 0
    match v {
        Val.None => {
            //@ assert v == Val.None
            //@ ghost g = 0
            out = 0
        }
        Val.Int => {
            //@ assert v == Val.Int && v.x >= 0 && v.x <= 1000
            //@ ghost g = v.x
            out = v.x
        }
        Val.Pair => {
            //@ assert v == Val.Pair
            //@ ghost g = 1
            out = 1
        }
    }
    //@ assert out == g
    return out
}
EOF
run_expect "ghost-assert-helper-good" 0 "PROVED" "$WORK/payload_ghost_helper.kova"

# ==============================================================================
# 6. Positive: //@ must_consume inside match arms on payload enum
# ==============================================================================
echo "=== 6. //@ must_consume inside match arms on payload enum ==="
cat > "$WORK/payload_linear_good.kova" <<'EOF'
import std

//@ must_consume
pub struct Guard {
    pub id: u32,
}

pub fn acquire(id: u32) Guard {
    return Guard{ id: id }
}

//@ consumes g
pub fn (g: Guard).release() u32 {
    return g.id
}

pub enum Cmd {
    Noop,
    Run {
        id: u32,
    },
}

pub fn (cmd: Cmd).handle_linear_ok() u32 {
    match cmd {
        Cmd.Noop => return 0
        Cmd.Run => {
            let g: Guard = acquire(cmd.id)
            return g.release()
        }
    }
}
EOF
run_expect "linear-match-good" 0 "PROVED" "$WORK/payload_linear_good.kova"

# ==============================================================================
# 7. Positive: kprove-cert-v4 emission & kova_proved verification
# ==============================================================================
echo "=== 7. kprove-cert-v4 emission & kova_proved cert verification ==="
mkdir -p "$WORK/cert_pkg/src"
cat > "$WORK/cert_pkg/kova.toml" <<'EOF'
name = "cert_pkg"
version = "0.1.0"
EOF
cat > "$WORK/cert_pkg/src/main.kova" <<'EOF'
import std
import std::stdout

pub enum Op {
    Zero,
    Add {
        a: u32,
        b: u32,
    },
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn (op: Op).eval_op() u64 {
    match op {
        Op.Zero => return 0
        Op.Add => return u64(op.a) + u64(op.b)
    }
}

fn main(io: std::Io) !std::IoError {
    let op: Op = Op.Add{ a: 19, b: 23 }
    let r: u64 = op.eval_op()
    try stdout::print("r=${r}\n", io)
}
EOF
CERT_PATH="$WORK/cert_pkg.kproof"
run_expect "cert-emit-payload-enum" 0 "PROVED" "$WORK/cert_pkg/src/main.kova" --emit-proof-cert="$CERT_PATH"
if ! grep -Fq "kprove-cert-v4" "$CERT_PATH" || ! grep -Fq "Op.eval_op" "$CERT_PATH"; then
  echo "FAIL [cert-contents]: missing kprove-cert-v4 or Op.eval_op in $CERT_PATH"
  cat "$CERT_PATH"
  fail=$((fail + 1))
else
  echo "PASS [cert-contents] (kprove-cert-v4 contains Op.eval_op)"
  pass=$((pass + 1))
fi
if [[ -x "$KOVA_PROVED" ]]; then
  set +e
  cert_build_out=$(cd "$WORK/cert_pkg" && KOVA_PROVED_CERT="$CERT_PATH" KOVA_PROVED_LOG=1 "$KOVA_PROVED" build --release --no-cache 2>&1)
  cb_rc=$?
  set -e
  if [[ "$cb_rc" -ne 0 ]] || ! grep -Fq "verified cert for" <<< "$cert_build_out" || [[ "$("$WORK/cert_pkg/kova-out/release/cert_pkg")" != "r=42" ]]; then
    echo "FAIL [cert-kova-proved-verify]: rc=$cb_rc"
    echo "$cert_build_out" | sed 's/^/  /'
    fail=$((fail + 1))
  else
    echo "PASS [cert-kova-proved-verify] (verified cert and output r=42)"
    pass=$((pass + 1))
  fi
elif [[ "$ALLOW_MISSING_FORK" -eq 1 ]]; then
  echo "SKIP [cert-kova-proved-verify] (PARTIAL / SKIPPED: kova_proved missing at $KOVA_PROVED; --allow-missing-fork enabled)"
  skipped=$((skipped + 1))
else
  echo "FAIL [cert-kova-proved-verify]: kova_proved binary missing or not executable at $KOVA_PROVED (set KOVA_PROVED_BIN/KOVA_PROVED or pass --allow-missing-fork)" >&2
  fail=$((fail + 1))
fi

# ==============================================================================
# 8. Negative: overflow in bound payload variable (MUST REFUTE on Z3 & cvc5!)
# ==============================================================================
echo "=== 8. Negative: overflow in bound payload variable ==="
cat > "$WORK/bad_overflow.kova" <<'EOF'
pub enum Val {
    None,
    Int {
        x: i32,
    },
}

pub fn (v: Val).bad_inc() i32 {
    match v {
        Val.None => return 0
        Val.Int => return v.x + 1
    }
}
EOF
run_expect "neg-payload-overflow" 1 "[overflow]" "$WORK/bad_overflow.kova"

# ==============================================================================
# 9. Negative: wrong postcondition on one variant
# ==============================================================================
echo "=== 9. Negative: wrong postcondition on one variant ==="
cat > "$WORK/bad_ensures.kova" <<'EOF'
pub enum Val {
    None,
    Pair {
        a: i32,
        b: bool,
    },
}

//@ requires v == Val.Pair ==> (v.a >= -100 && v.a <= 100)
//@ ensures v == Val.Pair ==> result == v.a + 1
pub fn (v: Val).bad_pair() i32 {
    match v {
        Val.None => return 0
        Val.Pair => {
            if v.b {
                return v.a + 1
            }
            return v.a
        }
    }
}
EOF
run_expect "neg-wrong-postcondition" 1 "[ensures]" "$WORK/bad_ensures.kova"

# ==============================================================================
# 10. Negative: unguarded assertion relying on inactive payload slot
# ==============================================================================
echo "=== 10. Negative: unguarded assertion on inactive payload slot ==="
cat > "$WORK/bad_inactive_zero.kova" <<'EOF'
pub enum Val {
    None,
    Int {
        x: i32,
    },
}

pub fn bad_inactive_assumes_zero() i32 {
    let v: Val = Val.None
    //@ assert v.x == 0
    return 0
}
EOF
run_expect "neg-inactive-slot-zero" 1 "REFUTED" "$WORK/bad_inactive_zero.kova"

cat > "$WORK/bad_inactive_taut.kova" <<'EOF'
pub enum Val {
    None,
    Int {
        x: i32,
    },
}

pub fn bad_inactive_unguarded() i32 {
    let v: Val = Val.None
    //@ assert v.x == v.x
    return 0
}
EOF
run_expect "neg-inactive-slot-definedness" 1 "[contract-definedness]" "$WORK/bad_inactive_taut.kova"

# ==============================================================================
# 11. Negative: violated struct invariant in payload constructor & mutation
# ==============================================================================
echo "=== 11. Negative: violated struct invariant in payload constructor & mutation ==="
cat > "$WORK/bad_struct_ctor.kova" <<'EOF'
//@ invariant x >= 0 && x <= 100
pub struct Bound {
    pub x: i32,
}

pub enum Msg {
    Empty,
    Boxed {
        b: Bound,
    },
}

pub fn (p: mut Bound)->bad_ctor() Msg {
    p.x = -5
    return Msg.Boxed{ b: p }
}
EOF
run_expect "neg-struct-inv-in-ctor" 1 "[type-invariant]" "$WORK/bad_struct_ctor.kova"

cat > "$WORK/bad_struct_mut.kova" <<'EOF'
//@ invariant x >= 0 && x <= 100
pub struct Bound {
    pub x: i32,
}

pub enum Msg {
    Empty,
    Boxed {
        b: Bound,
    },
}

pub fn (m: mut Msg)->bad_mut_payload() {
    match m {
        Msg.Empty => {}
        Msg.Boxed => {
            m.b.x = 999
        }
    }
}
EOF
run_expect "neg-struct-inv-in-variant-mut" 1 "[type-invariant]" "$WORK/bad_struct_mut.kova"

# ==============================================================================
# 12. Negative: static checks (no_alloc, effects, must_consume) on payload enums
# ==============================================================================
echo "=== 12. Negative: no_alloc, effects, must_consume on payload enums ==="
cat > "$WORK/bad_no_alloc.kova" <<'EOF'
pub enum Label {
    Empty,
    Text {
        s: String,
    },
}

//@ no_alloc
pub fn alloc_in_variant(n: i32) Label {
    return Label.Text{ s: "v=${n}" }
}
EOF
run_expect "neg-no-alloc-in-variant" 1 "[no-alloc]" "$WORK/bad_no_alloc.kova"

cat > "$WORK/bad_effects.kova" <<'EOF'
import std
import std::stdout

pub enum Val {
    None,
    Int {
        x: i32,
    },
}

fn noisy(io: std::Io) i32 {
    if stdout::print("hi\n", io).error != null {
        return 1
    }
    return 0
}

//@ effects pure
pub fn impure_in_variant(io: std::Io) Val {
    return Val.Int{ x: noisy(io) }
}
EOF
run_expect "neg-effects-in-variant" 1 "[effects]" "$WORK/bad_effects.kova"

cat > "$WORK/bad_linear_arm.kova" <<'EOF'
//@ must_consume
pub struct Guard {
    pub id: u32,
}

pub fn acquire(id: u32) Guard {
    return Guard{ id: id }
}

//@ consumes g
pub fn (g: Guard).release() u32 {
    return g.id
}

pub enum Cmd {
    Noop,
    Run {
        id: u32,
    },
}

pub fn (cmd: Cmd).leak_in_arm() u32 {
    match cmd {
        Cmd.Noop => return 0
        Cmd.Run => {
            let g: Guard = acquire(cmd.id)
            if cmd.id == 0 {
                return 0
            }
            return g.release()
        }
    }
}
EOF
run_expect "neg-linear-leak-in-arm" 1 "[must-consume]" "$WORK/bad_linear_arm.kova"

# ==============================================================================
# 13. Negative: contract regression via `kprove diff` on payload enum
# ==============================================================================
echo "=== 13. Negative: kprove diff catches payload enum contract regression ==="
cat > "$WORK/diff_old.kova" <<'EOF'
pub enum Val {
    None,
    Int {
        x: i32,
    },
}

//@ ensures v == Val.Int ==> result == v.x
//@ ensures v == Val.None ==> result == 0
pub fn (v: Val).read_val() i32 {
    match v {
        Val.None => return 0
        Val.Int => return v.x
    }
}
EOF
cat > "$WORK/diff_new.kova" <<'EOF'
pub enum Val {
    None,
    Int {
        x: i32,
    },
}

//@ ensures v == Val.None ==> result == 0
pub fn (v: Val).read_val() i32 {
    match v {
        Val.None => return 0
        Val.Int => return v.x
    }
}
EOF
set +e
diff_out=$("$KPROVE" diff --solver=both --no-cache "$WORK/diff_old.kova" "$WORK/diff_new.kova" 2>&1)
diff_rc=$?
set -e
if [[ "$diff_rc" -eq 0 ]] || ! grep -Fq "REGRESSION" <<< "$diff_out"; then
  echo "FAIL [neg-kprove-diff]: expected non-zero rc + REGRESSION, got rc=$diff_rc"
  echo "$diff_out" | sed 's/^/  /'
  fail=$((fail + 1))
else
  echo "PASS [neg-kprove-diff] (rc=$diff_rc, caught weakened payload enum ensures)"
  pass=$((pass + 1))
fi

# ==============================================================================
# 14. Fail-closed UNSUPPORTED: nested payload enum & List payload
# ==============================================================================
echo "=== 14. Fail-closed UNSUPPORTED on unsupported payload types ==="
cat > "$WORK/unsup_nested.kova" <<'EOF'
pub enum Inner {
    A,
    B {
        v: i32,
    },
}

pub enum Outer {
    Empty,
    Wrap {
        inner: Inner,
    },
}

pub fn (o: Outer).inspect_outer() i32 {
    match o {
        Outer.Empty => return 0
        Outer.Wrap => return 1
    }
}
EOF
run_expect "unsup-nested-payload-enum" 3 "UNSUPPORTED" "$WORK/unsup_nested.kova"

cat > "$WORK/unsup_list_payload.kova" <<'EOF'
pub enum Bag {
    Empty,
    Items {
        xs: List<i32>,
    },
}

pub fn (b: Bag).inspect_bag() usize {
    match b {
        Bag.Empty => return 0
        Bag.Items => return b.xs.len()
    }
}
EOF
run_expect "unsup-list-payload-enum" 3 "UNSUPPORTED" "$WORK/unsup_list_payload.kova"

# ==============================================================================
# 15. Modular fn-cache invalidation when enum variant payload shape changes
# ==============================================================================
echo "=== 15. Modular fn-cache invalidation when enum variant payload type changes ==="
FNC_CACHE="$WORK/fn_cache_dir"
mkdir -p "$FNC_CACHE"
cat > "$WORK/fn_cache_enum.kova" <<'EOF'
pub enum NumBox {
    Empty,
    Num {
        v: i32,
    },
}

//@ requires b == NumBox.Num ==> (b.v >= 0 && b.v <= 100)
//@ ensures result >= 0
pub fn (b: NumBox).read_box() i64 {
    match b {
        NumBox.Empty => return 0
        NumBox.Num => return i64(b.v) + 1
    }
}
EOF
set +e
fc1=$(KPROVE_CACHE_DIR="$FNC_CACHE" "$KPROVE" --solver=both --summary "$WORK/fn_cache_enum.kova" 2>&1)
fc1_rc=$?
fc2=$(KPROVE_CACHE_DIR="$FNC_CACHE" "$KPROVE" --solver=both --summary "$WORK/fn_cache_enum.kova" 2>&1)
fc2_rc=$?
set -e
FNC_COUNT="$(find "$FNC_CACHE/fn_verdicts" -type f -name '*.v1' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$fc1_rc" -ne 0 || "$fc2_rc" -ne 0 || "$FNC_COUNT" -lt 1 ]] || ! grep -Fq "cached)" <<< "$fc2"; then
  echo "FAIL [fn-cache-warm]: fc1_rc=$fc1_rc fc2_rc=$fc2_rc fn_verdicts=$FNC_COUNT"
  echo "$fc2" | sed 's/^/  /'
  fail=$((fail + 1))
else
  # Change payload field type `i32` -> `i64` AND remove upper bound -> MUST invalidate & REFUTE!
  cat > "$WORK/fn_cache_enum.kova" <<'EOF'
pub enum NumBox {
    Empty,
    Num {
        v: i64,
    },
}

//@ requires b == NumBox.Num ==> (b.v >= 0)
//@ ensures result >= 0
pub fn (b: NumBox).read_box() i64 {
    match b {
        NumBox.Empty => return 0
        NumBox.Num => return b.v + 1
    }
}
EOF
  set +e
  fc3=$(KPROVE_CACHE_DIR="$FNC_CACHE" "$KPROVE" --solver=both "$WORK/fn_cache_enum.kova" 2>&1)
  fc3_rc=$?
  set -e
  if [[ "$fc3_rc" -ne 1 ]] || ! grep -Fq "[overflow]" <<< "$fc3"; then
    echo "FAIL [fn-cache-invalidate]: expected rc=1 [overflow], got rc=$fc3_rc"
    echo "$fc3" | sed 's/^/  /'
    fail=$((fail + 1))
  else
    echo "PASS [fn-cache-invalidate] (warm fn-cache hit [${FNC_COUNT} entry], then invalidated & refuted on payload type change)"
    pass=$((pass + 1))
  fi
fi

echo ""
if [[ "$skipped" -gt 0 ]]; then
  echo "=== PAYLOAD ENUM SUMMARY: ${pass} passed, ${fail} failed, ${skipped} skipped (PARTIAL / SKIPPED) ==="
else
  echo "=== PAYLOAD ENUM SUMMARY: ${pass} passed, ${fail} failed ==="
fi
if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
