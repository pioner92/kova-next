#!/usr/bin/env bash
# End-to-end positive & negative regression suite for kprove UI verifier upgrades:
#   1. Parametric & monomorphized generic verification (`T` -> KovaOpaque, `[]T`, `?T`, `Boxed<T>`)
#   2. Pragmatic `f32`/`f64` verification (NaN/Inf finite guard, ranges, div-zero, float->int casts)
#   3. Linear `//@ must_consume` hardening (`break` / `continue` leak detection + `match r.error`)
# All tests run with `--solver=both --no-cache` (Z3 5.5.0 + cvc5 1.5.0).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KPROVE="${KPROVE:-$ROOT/kprove/kova-out/release/kprove}"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

PASS=0
FAIL=0

check_proved() {
  local name="$1"
  local file="$2"
  local expected_proved="$3"
  kova check --release "$file" >/dev/null
  local out rc=0
  out="$("$KPROVE" --solver=both --no-cache --summary "$file" 2>&1)" || rc=$?
  if [[ "$rc" -ne 0 ]] || ! printf '%s\n' "$out" | grep -q "smt_proved=${expected_proved} static_only=0 refuted=0 unknown=0 unsupported=0 error=0"; then
    echo "FAIL [${name}]: expected rc=0 & smt_proved=${expected_proved} (got rc=${rc})" >&2
    printf '%s\n' "$out" >&2
    FAIL=$((FAIL + 1))
  else
    echo "PASS [${name}]: smt_proved=${expected_proved} (Z3+cvc5, 0 refuted/unknown/unsupported)"
    PASS=$((PASS + 1))
  fi
}

check_refuted() {
  local name="$1"
  local file="$2"
  local expect_pattern="$3"
  kova check "$file" >/dev/null
  local out rc=0
  out="$("$KPROVE" --solver=both --no-cache --summary "$file" 2>&1)" || rc=$?
  if [[ "$rc" -eq 0 ]] || ! printf '%s\n' "$out" | grep -q "REFUTED" || ! printf '%s\n' "$out" | grep -qE "$expect_pattern" || ! printf '%s\n' "$out" | grep -q "error=0"; then
    echo "FAIL [${name}]: expected REFUTED matching /${expect_pattern}/ and error=0 (got rc=${rc})" >&2
    printf '%s\n' "$out" >&2
    FAIL=$((FAIL + 1))
  else
    echo "PASS [${name}]: correctly REFUTED (${expect_pattern})"
    PASS=$((PASS + 1))
  fi
}

# ── 1. Generic verification (positive) ───────────────────────────────────────────────────────
cat > "$TMPD/gen_good.kova" <<'EOF'
pub struct Boxed<T> {
    pub value: T,
    pub tag: u32,
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == b.tag
pub fn (b: Boxed<T>).get_tag() u32 {
    return b.tag
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == xs.len()
pub fn count_any<T>(xs: []T) usize {
    return xs.len()
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures idx < xs.len() ==> result != null
//@ ensures idx >= xs.len() ==> result == null
pub fn safe_get<T>(xs: []T, idx: usize) ?T in xs {
    if idx < xs.len() {
        return xs[idx]
    }
    return null
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result <= src.len() && result <= dst.len() && result <= n
pub fn copy_prefix_len<T>(src: []T, dst: []T, n: usize) usize {
    var limit: usize = n
    if src.len() < limit {
        limit = src.len()
    }
    if dst.len() < limit {
        limit = dst.len()
    }
    return limit
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result <= 10
pub fn concrete_caller(xs: []u32) usize {
    let b = Boxed<u32>{ value: 42, tag: 7 }
    let g: ?u32 = safe_get(xs, 0)
    if g != null && b.get_tag() == 7 {
        return copy_prefix_len(xs, xs, 10)
    }
    return 0
}
EOF
# Note: concrete_caller monomorphizes Boxed.get_tag, safe_get, copy_prefix_len (template + instance)
kova check --release "$TMPD/gen_good.kova" >/dev/null
GEN_OUT="$("$KPROVE" --solver=both --no-cache --summary "$TMPD/gen_good.kova" 2>&1)"
if printf '%s\n' "$GEN_OUT" | grep -q "static_only=0 refuted=0 unknown=0 unsupported=0 error=0"; then
  GEN_PROVED="$(printf '%s\n' "$GEN_OUT" | sed -n 's/.*smt_proved=\([0-9]*\).*/\1/p')"
  echo "PASS [gen_good]: parametric + monomorphized generics smt_proved=${GEN_PROVED} (Z3+cvc5)"
  PASS=$((PASS + 1))
else
  echo "FAIL [gen_good]:" >&2
  printf '%s\n' "$GEN_OUT" >&2
  FAIL=$((FAIL + 1))
fi

# ── 2. Generic verification (negative: OOB & bad postcondition) ──────────────────────────────
cat > "$TMPD/gen_bad_oob.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
pub fn unsafe_get<T>(xs: []T, idx: usize) ?T in xs {
    return xs[idx]
}
EOF
check_refuted "gen_bad_oob" "$TMPD/gen_bad_oob.kova" "bounds"

cat > "$TMPD/gen_bad_post.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == xs.len() + 1
pub fn wrong_len<T>(xs: []T) usize {
    return xs.len()
}
EOF
check_refuted "gen_bad_post" "$TMPD/gen_bad_post.kova" "ensures"

# ── 3. Float verification (positive: clamp01, lerp, safe float->int, safe div) ───────────────
cat > "$TMPD/float_good.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires x.is_finite()
//@ ensures result.is_finite() && result >= 0.0 && result <= 1.0
pub fn clamp01_f32(x: f32) f32 {
    if x < 0.0 {
        return 0.0
    }
    if x > 1.0 {
        return 1.0
    }
    return x
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires a >= 0.0 && a <= 1000.0 && b >= 0.0 && b <= 1000.0 && t >= 0.0 && t <= 1.0
//@ ensures result.is_finite() && result >= 0.0 && result <= 1000.0
pub fn lerp_f32(a: f32, b: f32, t: f32) f32 {
    return a + (b - a) * t
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires x >= 0.0 && x <= 4096.0
//@ ensures result <= 4096
pub fn safe_px_to_usize(x: f32) usize {
    return usize(x)
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires num >= 0.0 && num <= 100.0 && den >= 1.0 && den <= 100.0
//@ ensures result.is_finite() && result >= 0.0 && result <= 100.0
pub fn safe_ratio_f64(num: f64, den: f64) f64 {
    return num / den
}
EOF
check_proved "float_good" "$TMPD/float_good.kova" 4

# ── 4. Float verification (negative: NaN leak, div by zero, negative float->usize) ───────────
cat > "$TMPD/float_bad_nan.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result >= 0.0 && result <= 1.0
pub fn clamp01_nan_bug(x: f32) f32 {
    if x < 0.0 {
        return 0.0
    }
    if x > 1.0 {
        return 1.0
    }
    return x
}
EOF
check_refuted "float_bad_nan" "$TMPD/float_bad_nan.kova" "ensures"

cat > "$TMPD/float_bad_div0.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires a.is_finite() && b.is_finite()
//@ ensures result.is_finite()
pub fn div_zero_bug(a: f32, b: f32) f32 {
    return a / b
}
EOF
check_refuted "float_bad_div0" "$TMPD/float_bad_div0.kova" "ensures"

cat > "$TMPD/float_bad_cast.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ requires x.is_finite()
pub fn neg_float_to_usize(x: f32) usize {
    return usize(x)
}
EOF
check_refuted "float_bad_cast" "$TMPD/float_bad_cast.kova" "float-to-int"

# ── 5. Linear `//@ must_consume` hardening (`match r.error`, `break`, `continue`) ────────────
cat > "$TMPD/lin_match_good.kova" <<'EOF'
import std

pub enum LinErr implements std::Error, std::Equality {
    Busy,
}

//@ must_consume
pub struct PassTok {
    pub id: u32,
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn acquire(ok: bool) PassTok!LinErr {
    if !ok {
        return LinErr.Busy
    }
    return PassTok{ id: 1 }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ consumes tok
pub fn (tok: PassTok).finish() u32 {
    return tok.id
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn use_with_match(ok: bool) u32 {
    let tok: PassTok!LinErr = acquire(ok)
    match tok.error {
        null => return tok.finish()
        LinErr.Busy => return 0
    }
}
EOF
check_proved "lin_match_good" "$TMPD/lin_match_good.kova" 3

cat > "$TMPD/lin_bad_break.kova" <<'EOF'
//@ must_consume
pub struct PassTok {
    pub id: u32,
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn make_tok(id: u32) PassTok {
    return PassTok{ id: id }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ consumes tok
pub fn (tok: PassTok).finish() {
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn leak_on_break(n: u32) u32 {
    var i: u32 = 0
    for i < n {
        let tok: PassTok = make_tok(i)
        if i == 0 {
            break
        }
        tok.finish()
        i += 1
    }
    return i
}
EOF
check_refuted "lin_bad_break" "$TMPD/lin_bad_break.kova" "must-consume"

cat > "$TMPD/lin_bad_continue.kova" <<'EOF'
//@ must_consume
pub struct PassTok {
    pub id: u32,
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn make_tok(id: u32) PassTok {
    return PassTok{ id: id }
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ consumes tok
pub fn (tok: PassTok).finish() {
}

//@ no_alloc
//@ no_panic
//@ effects pure
pub fn leak_on_continue(n: u32) u32 {
    var i: u32 = 0
    for i < n {
        let tok: PassTok = make_tok(i)
        if i == 0 {
            i += 1
            continue
        }
        tok.finish()
        i += 1
    }
    return i
}
EOF
check_refuted "lin_bad_continue" "$TMPD/lin_bad_continue.kova" "must-consume"

echo ""
echo "=== UI VERIFIER SUITE: ${PASS} passed, ${FAIL} failed ==="
[[ "$FAIL" -eq 0 ]]
