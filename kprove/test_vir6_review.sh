#!/usr/bin/env bash
# Stage 6 Direct VIR Review Regression Suite:
#   VIR6-001: Cross-prover modular fn-cache provenance separation (dynamic FN_CACHE_SCHEMA + KPROVE_PROVER_SEMANTICS)
#   VIR6-002: Decouple VIR structural annotation attachment from dynamic CFG reachability
#   VIR6-003: Flatten `else if` chains sharing outer_join (SMT size/decls + mutating conds + Z3/cvc5)
#   RES-001:  Multi-file package unconditional `for { ... break }` line lookup in both file orders
#   RES-002:  Exact `--dump-vir` compound assignment operators and inclusive/exclusive range syntax
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT/.." && pwd)"
KPROVE="$ROOT/kova-out/release/kprove"
CREAD="$LANG_ROOT/vendor/cread/macos-arm64"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/kprove-vir6-review.XXXXXX")"
WT_A=""

cleanup() {
  if [[ -n "$WT_A" && -d "$WT_A" ]]; then
    git -C "$LANG_ROOT" worktree remove --force "$WT_A" >/dev/null 2>&1 || rm -rf "$WT_A"
  fi
  rm -rf "$TMP"
}
trap cleanup EXIT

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
# 1. VIR6-001: Cross-prover modular fn-cache separation (5076129 kprove-fn-v5 -> current HEAD)
# ---------------------------------------------------------------------------
cat > "$TMP/cache_prov.kova" <<'EOF'
//@ ensures result >= a && result >= b
pub fn max2(a: u32, b: u32) u32 {
    if a >= b {
        return a
    }
    return b
}

//@ ensures result <= a && result <= b
pub fn min2(a: u32, b: u32) u32 {
    if a <= b {
        return a
    }
    return b
}
EOF

CACHE_DIR="$TMP/shared_cache"
mkdir -p "$CACHE_DIR"

if [[ "${KPROVE_VIR6_FORCE_ARCHIVE:-0}" != "1" ]] && git -C "$LANG_ROOT" cat-file -e 5076129^{commit} 2>/dev/null; then
  WT_A="$TMP/wt_5076129"
  git -C "$LANG_ROOT" worktree add --detach "$WT_A" 5076129 >/dev/null 2>&1
  (
    cd "$WT_A/kprove"
    LIBRARY_PATH="$CREAD" CPATH="$CREAD" kova build --release >/dev/null 2>&1
  )
  KPROVE_A="$WT_A/kprove/kova-out/release/kprove"

  OUT_A="$(KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE_A" --json --stats "$TMP/cache_prov.kova")"
  OUT_B1="$(KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE" --json --stats "$TMP/cache_prov.kova")"
  OUT_B2="$(KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE" --json --stats "$TMP/cache_prov.kova")"

  python3 - "$OUT_A" "$OUT_B1" "$OUT_B2" <<'PY' && pass "VIR6-001: old kprove-fn-v5 cache from 5076129 does NOT serve HEAD (0 hits / 2 misses on B1, 2 hits / 0 misses on B2)" || fail "VIR6-001: cross-prover fn-cache separation failed"
import json, sys
a = json.loads(sys.argv[1])
b1 = json.loads(sys.argv[2])
b2 = json.loads(sys.argv[3])
assert a["exit_code"] == 0, a
assert b1["exit_code"] == 0, b1
assert b2["exit_code"] == 0, b2
assert a["stats"]["fn_cache_misses"] == 2, a["stats"]
assert b1["stats"]["fn_cache_hits"] == 0, f"expected 0 hits on B1, got {b1['stats']}"
assert b1["stats"]["fn_cache_misses"] == 2, f"expected 2 misses on B1, got {b1['stats']}"
assert b2["stats"]["fn_cache_hits"] == 2, f"expected 2 hits on B2, got {b2['stats']}"
assert b2["stats"]["fn_cache_misses"] == 0, f"expected 0 misses on B2, got {b2['stats']}"
PY
else
  # Fallback when 5076129 is unavailable (source archive / shallow clone / KPROVE_VIR6_FORCE_ARCHIVE=1):
  # Dump the COMPLETE fn_modular_key preimages (fn_cache.kova:363-377), verify unmodified
  # preimages hit the cache (positive control), and verify fixtures differing ONLY in
  # FN_CACHE_SCHEMA or KPROVE_PROVER_SEMANTICS are strictly rejected (0 hits / 2 misses).
  CUR_FN_SCHEMA="$(sed -n 's/^pub const FN_CACHE_SCHEMA: String = "\(.*\)"$/\1/p' "$ROOT/src/fn_cache.kova" | head -n 1)"
  CUR_SEMANTICS="$(sed -n 's/^pub const KPROVE_PROVER_SEMANTICS: String = "\(.*\)"$/\1/p' "$ROOT/src/cert.kova" | head -n 1)"
  CTRL_CACHE_DIR="$TMP/control_cache"
  mkdir -p "$CACHE_DIR/fn_verdicts" "$CTRL_CACHE_DIR/fn_verdicts"
  FN_KEYS_JSON="$(KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE" --dump-fn-keys "$TMP/cache_prov.kova")"
  python3 - "$CUR_FN_SCHEMA" "$CUR_SEMANTICS" "$ROOT/src/fn_cache.kova" "$FN_KEYS_JSON" "$CACHE_DIR/fn_verdicts" "$CTRL_CACHE_DIR/fn_verdicts" <<'PY'
import hashlib, json, os, re, sys
fn_schema, semantics, fn_cache_src, keys_json, verdicts_dir, ctrl_dir = sys.argv[1:7]
m_fn = re.fullmatch(r"kprove-fn-v(\d+)", fn_schema)
m_sem = re.fullmatch(r"direct-vir-v(\d+)", semantics)
assert m_fn and int(m_fn.group(1)) > 5, f"unexpected FN_CACHE_SCHEMA={fn_schema!r}"
assert m_sem and int(m_sem.group(1)) >= 1, f"unexpected KPROVE_PROVER_SEMANTICS={semantics!r}"
src_text = open(fn_cache_src, "r", encoding="utf-8").read()
assert "${FN_CACHE_SCHEMA}" in src_text and "${KPROVE_PROVER_SEMANTICS}" in src_text, "fn_cache.kova must hash both schema and prover semantics"

entries = json.loads(keys_json)
assert sorted(e["fn"] for e in entries) == ["max2", "min2"], entries

cur_fn_ver = int(m_fn.group(1))
cur_sem_ver = int(m_sem.group(1))
old_schemas = {
    ("kprove-fn-v5", "direct-vir-v1"),
    (f"kprove-fn-v{cur_fn_ver - 1}", semantics),
}
if cur_sem_ver > 1:
    old_schemas.add((fn_schema, f"direct-vir-v{cur_sem_ver - 1}"))

required_prefixes = (
    "KOVA:", "TARGET:", "SOLVER:", "Z3:", "CVC5:", "TO:", "TYPES:", "SELF_SIG:", "SELF_SRC:", "END_SELF"
)

for e in entries:
    pre = e["preimage"]
    key = e["key"]
    assert hashlib.sha256(pre.encode("utf-8")).hexdigest() == key, f"preimage digest mismatch for {e['fn']}"
    first_nl = pre.index("\n")
    second_nl = pre.index("\n", first_nl + 1)
    assert pre[:first_nl] == fn_schema, f"line 0 mismatch: {pre[:first_nl]!r}"
    assert pre[first_nl + 1:second_nl] == f"PROVER:{semantics}", f"line 1 mismatch: {pre[first_nl+1:second_nl]!r}"
    rest = pre[second_nl + 1:]
    for req in required_prefixes:
        assert req in rest, f"complete fn_modular_key preimage missing {req!r}"

    # Positive control: exact complete current-version key MUST hit the fn cache.
    with open(os.path.join(ctrl_dir, f"{key}.v1"), "w", encoding="utf-8") as fh:
        fh.write("PROVED_OK\n777\n")

    # Negative fixtures: COMPLETE fn_modular_key preimage differing ONLY in version prefix lines.
    for old_fn, old_sem in old_schemas:
        old_pre = f"{old_fn}\nPROVER:{old_sem}\n{rest}"
        old_key = hashlib.sha256(old_pre.encode("utf-8")).hexdigest()
        assert old_key != key
        with open(os.path.join(verdicts_dir, f"{old_key}.v1"), "w", encoding="utf-8") as fh:
            fh.write("PROVED_OK\n999\n")
PY
  OUT_CTRL="$(KPROVE_CACHE_DIR="$CTRL_CACHE_DIR" "$KPROVE" --json --stats "$TMP/cache_prov.kova")"
  OUT_B1="$(KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE" --json --stats "$TMP/cache_prov.kova")"
  OUT_B2="$(KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE" --json --stats "$TMP/cache_prov.kova")"
  python3 - "$OUT_CTRL" "$OUT_B1" "$OUT_B2" "$FN_KEYS_JSON" "$CACHE_DIR/fn_verdicts" <<'PY' && pass "VIR6-001: archive-mode full-preimage schema check ($CUR_FN_SCHEMA + $CUR_SEMANTICS) hits positive control (2/2) and rejects version-only old fixtures (0 hits / 2 misses on B1, 2 hits / 0 misses on B2)" || fail "VIR6-001: archive-mode full-preimage schema check failed ($CUR_FN_SCHEMA + $CUR_SEMANTICS)"
import json, os, sys
ctrl = json.loads(sys.argv[1])
b1 = json.loads(sys.argv[2])
b2 = json.loads(sys.argv[3])
entries = json.loads(sys.argv[4])
verdicts_dir = sys.argv[5]
assert ctrl["exit_code"] == 0, ctrl
assert ctrl["stats"]["fn_cache_hits"] == 2, f"positive control expected 2 hits, got {ctrl['stats']}"
assert ctrl["stats"]["fn_cache_misses"] == 0, f"positive control expected 0 misses, got {ctrl['stats']}"
assert all(r["vcs_checked"] == 777 for r in ctrl["results"]), ctrl["results"]
assert b1["exit_code"] == 0, b1
assert b2["exit_code"] == 0, b2
assert b1["stats"]["fn_cache_hits"] == 0, f"expected 0 hits on B1, got {b1['stats']}"
assert b1["stats"]["fn_cache_misses"] == 2, f"expected 2 misses on B1, got {b1['stats']}"
assert all(r["vcs_checked"] != 999 for r in b1["results"]), b1["results"]
for e in entries:
    assert os.path.isfile(os.path.join(verdicts_dir, f"{e['key']}.v1")), f"missing live cache key {e['key']}"
assert b2["stats"]["fn_cache_hits"] == 2, f"expected 2 hits on B2, got {b2['stats']}"
assert b2["stats"]["fn_cache_misses"] == 0, f"expected 0 misses on B2, got {b2['stats']}"
PY
fi

# Verify .kproof cert remains consumer-compatible (kprove-cert-v4)
CERT_V4="$TMP/cache_prov.kproof"
KPROVE_CACHE_DIR="$CACHE_DIR" "$KPROVE" --emit-proof-cert="$CERT_V4" "$TMP/cache_prov.kova" >/dev/null
if head -n 1 "$CERT_V4" | grep -q "^kprove-cert-v4$" && grep -q "max2" "$CERT_V4" && grep -q "min2" "$CERT_V4"; then
  pass "VIR6-001b: emitted certificate stays kprove-cert-v4 consumer-compatible"
else
  cat "$CERT_V4" >&2
  fail "VIR6-001b: unexpected .kproof header or entries"
fi

# ---------------------------------------------------------------------------
# 2. VIR6-002: Structural annotation attachment vs dynamic CFG reachability
# ---------------------------------------------------------------------------
cat > "$TMP/vir_unreachable_join.kova" <<'EOF'
//@ ensures result == x
pub fn both_branches_return(c: bool, x: u32) u32 {
    if c {
        return x
    } else {
        return x
    }
    //@ assert true
}
EOF

set +e
D2A="$("$KPROVE" --dump-vir --no-cache "$TMP/vir_unreachable_join.kova" 2>&1)"
RC_D2A=$?
V2A="$("$KPROVE" --solver=both --no-cache "$TMP/vir_unreachable_join.kova" 2>&1)"
RC_V2A=$?
set -e
if [[ $RC_D2A -eq 0 && $RC_V2A -eq 0 ]] && echo "$V2A" | grep -q "PROVED"; then
  pass "VIR6-002a: structurally attached assert in unreachable if_join succeeds in both --dump-vir (rc=0) and Z3+cvc5 verify (rc=0)"
else
  echo "RC_D2A=$RC_D2A RC_V2A=$RC_V2A" >&2
  echo "$D2A" >&2
  echo "$V2A" >&2
  fail "VIR6-002a: unreachable if_join mismatch"
fi

cat > "$TMP/vir_reachable_join_ok.kova" <<'EOF'
//@ ensures result == x
pub fn one_branch_returns_ok(c: bool, x: u32) u32 {
    var r: u32 = 0
    if c {
        return x
    } else {
        r = x
    }
    //@ assert r == x
    return r
}
EOF

cat > "$TMP/vir_reachable_join_bad.kova" <<'EOF'
//@ ensures result == x
pub fn one_branch_returns_bad(c: bool, x: u32) u32 {
    var r: u32 = 0
    if c {
        return x
    } else {
        r = x
    }
    //@ assert false
    return r
}
EOF

J2B_OK="$("$KPROVE" --solver=both --no-cache --json "$TMP/vir_reachable_join_ok.kova")"
set +e
V2B_BAD="$("$KPROVE" --solver=both --no-cache "$TMP/vir_reachable_join_bad.kova" 2>&1)"
RC_V2B_BAD=$?
set -e
if python3 - "$J2B_OK" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["exit_code"] == 0, d
assert d["results"][0]["status"] == "proved", d["results"][0]
assert d["results"][0]["vcs_checked"] == 3, d["results"][0]
PY
then
  if [[ $RC_V2B_BAD -eq 1 ]] && echo "$V2B_BAD" | grep -q "REFUTED"; then
    pass "VIR6-002b: reachable if_join checks 3 VCs on valid assert and refutes assert false (rc=1) on Z3+cvc5"
  else
    echo "RC_V2B_BAD=$RC_V2B_BAD $V2B_BAD" >&2
    fail "VIR6-002b: reachable assert false was not refuted"
  fi
else
  echo "$J2B_OK" >&2
  fail "VIR6-002b: reachable join ok did not check 3 VCs"
fi

cat > "$TMP/vir_direct_return_unplaced.kova" <<'EOF'
//@ ensures result == x
pub fn direct_ret_unplaced(x: u32) u32 {
    return x
    //@ assert true
}
EOF

set +e
D2C="$("$KPROVE" --dump-vir --no-cache "$TMP/vir_direct_return_unplaced.kova" 2>&1)"
RC_D2C=$?
V2C="$("$KPROVE" --json --no-cache "$TMP/vir_direct_return_unplaced.kova" 2>&1)"
RC_V2C=$?
set -e
if [[ $RC_D2C -eq 4 && $RC_V2C -eq 4 ]] \
  && echo "$D2C" | grep -q "VALIDATION ERRORS" \
  && echo "$V2C" | grep -q '"vc_kind":"vir-validation"'; then
  pass "VIR6-002c: unplaced assert after direct return fails consistently with rc=4 in both --dump-vir and verify"
else
  echo "RC_D2C=$RC_D2C RC_V2C=$RC_V2C" >&2
  echo "$D2C" >&2
  echo "$V2C" >&2
  fail "VIR6-002c: direct return unplaced assert mismatch"
fi

# ---------------------------------------------------------------------------
# 3. VIR6-003: Flattened `else if` chains (decls, 12/64 branches, mutating conds, nested else{if})
# ---------------------------------------------------------------------------
gen_elseif() {
  local n="$1"
  local out="$2"
  {
    echo "//@ ensures result <= ${n}"
    echo "//@ ensures x < ${n} ==> result == x + 1"
    echo "//@ ensures x >= ${n} ==> result == 0"
    echo "pub fn classify_${n}(x: u32) u32 {"
    echo "    var r: u32 = 0"
    for ((i = 0; i < n; i++)); do
      if [[ $i -eq 0 ]]; then
        echo "    if x == ${i} {"
      else
        echo "    } else if x == ${i} {"
      fi
      echo "        r = $((i + 1))"
    done
    echo "    } else {"
    echo "        r = 0"
    echo "    }"
    echo "    return r"
    echo "}"
  } > "$out"
}

gen_elseif 12 "$TMP/elseif_12.kova"
gen_elseif 64 "$TMP/elseif_64.kova"

# Build an identical 12-branch probe with one false postcondition so `--dump-smt` emits the
# full SMT-LIB2 script and lets us assert exact `declare-const` count (3, down from 25).
sed 's|ensures result <= 12|ensures result < 12|' "$TMP/elseif_12.kova" > "$TMP/elseif_12_probe.kova"
set +e
SMT12="$("$KPROVE" --dump-smt --no-cache "$TMP/elseif_12_probe.kova" 2>&1)"
RC_PROBE=$?
set -e
DECL12="$(echo "$SMT12" | grep -c "^(declare-const " || true)"
if [[ "$RC_PROBE" -eq 1 && "$DECL12" -eq 3 ]] \
  && "$KPROVE" --solver=both --no-cache "$TMP/elseif_12.kova" >/dev/null 2>&1 \
  && "$KPROVE" --solver=both --no-cache "$TMP/elseif_64.kova" >/dev/null 2>&1; then
  pass "VIR6-003a: 12-branch else-if emits exactly 3 declare-const (down from 25) and 12+64 branch classifiers PROVED on Z3+cvc5"
else
  echo "RC_PROBE=$RC_PROBE DECL12=$DECL12 (expected rc=1, decls=3)" >&2
  fail "VIR6-003a: else-if decl count or Z3+cvc5 proof failed"
fi

cat > "$TMP/elseif_mut_cond.kova" <<'EOF'
//@ requires x < 100
//@ ensures x == old(x) + 1
//@ ensures result == (old(x) == 0)
fn bump_eq0(x: mut u32) bool {
    let prev: u32 = x
    x.* += 1
    return prev == 0
}

//@ requires x < 100
//@ ensures x == old(x) + 1
//@ ensures result == (old(x) == 2)
fn bump_eq2(x: mut u32) bool {
    let prev: u32 = x
    x.* += 1
    return prev == 2
}

//@ requires a < 50
//@ ensures old(a) == 0 ==> (a == 1 && result == 10)
//@ ensures old(a) == 2 ==> (a == 4 && result == 30)
//@ ensures old(a) == 1 ==> (a == 3 && result == 20)
//@ ensures old(a) >= 3 ==> (a == old(a) + 2 && result == 30)
pub fn chain_mut_cond_ok(a: mut u32) u32 {
    var r: u32 = 0
    if bump_eq0(mut a) {
        r = 10
    } else if bump_eq2(mut a) {
        r = 20
    } else {
        r = 30
    }
    return r
}
EOF

cat > "$TMP/elseif_mut_cond_bad.kova" <<'EOF'
//@ requires x < 100
//@ ensures x == old(x) + 1
//@ ensures result == (old(x) == 0)
fn bump_eq0(x: mut u32) bool {
    let prev: u32 = x
    x.* += 1
    return prev == 0
}

//@ requires x < 100
//@ ensures x == old(x) + 1
//@ ensures result == (old(x) == 2)
fn bump_eq2(x: mut u32) bool {
    let prev: u32 = x
    x.* += 1
    return prev == 2
}

//@ requires a < 50
//@ ensures a == old(a) + 1
pub fn chain_mut_cond_bad(a: mut u32) u32 {
    var r: u32 = 0
    if bump_eq0(mut a) {
        r = 10
    } else if bump_eq2(mut a) {
        r = 20
    } else {
        r = 30
    }
    return r
}
EOF

set +e
"$KPROVE" --solver=both --no-cache "$TMP/elseif_mut_cond.kova" >/dev/null 2>&1
RC_MUT_OK=$?
"$KPROVE" --solver=both --no-cache "$TMP/elseif_mut_cond_bad.kova" >/dev/null 2>&1
RC_MUT_BAD=$?
set -e
if [[ $RC_MUT_OK -eq 0 && $RC_MUT_BAD -eq 1 ]]; then
  pass "VIR6-003b: flattened else-if preserves mutating condition side effects across Z3+cvc5 (ok=0, wrong=1)"
else
  echo "RC_MUT_OK=$RC_MUT_OK RC_MUT_BAD=$RC_MUT_BAD" >&2
  fail "VIR6-003b: mutating condition side effects failed"
fi

cat > "$TMP/nested_else_if.kova" <<'EOF'
//@ ensures result <= 3
pub fn nested_else_block_ok(x: u32) u32 {
    var r: u32 = 0
    if x == 0 {
        r = 1
    } else {
        if x == 1 {
            r = 2
        } else {
            r = 3
        }
        //@ assert r >= 2
    }
    return r
}
EOF

cat > "$TMP/nested_else_if_bad.kova" <<'EOF'
//@ ensures result <= 3
pub fn nested_else_block_bad(x: u32) u32 {
    var r: u32 = 0
    if x == 0 {
        r = 1
    } else {
        if x == 1 {
            r = 2
        } else {
            r = 3
        }
        //@ assert r == 2
    }
    return r
}
EOF

set +e
"$KPROVE" --solver=both --no-cache "$TMP/nested_else_if.kova" >/dev/null 2>&1
RC_NE_OK=$?
"$KPROVE" --solver=both --no-cache "$TMP/nested_else_if_bad.kova" >/dev/null 2>&1
RC_NE_BAD=$?
set -e
if [[ $RC_NE_OK -eq 0 && $RC_NE_BAD -eq 1 ]]; then
  pass "VIR6-003c: nested else { if ... //@ assert ... } keeps distinct join_bb and checks inner assert (ok=0, bad=1)"
else
  echo "RC_NE_OK=$RC_NE_OK RC_NE_BAD=$RC_NE_BAD" >&2
  fail "VIR6-003c: nested else { if } check failed"
fi

# ---------------------------------------------------------------------------
# 4. RES-001: Multi-file package unconditional `for { ... break }` in both file orders
# ---------------------------------------------------------------------------
make_pkg_for_test() {
  local dir="$1"
  local helper_name="$2"
  local loop_name="$3"
  local bad_inv="$4"
  mkdir -p "$dir/src"
  cat > "$dir/kova.toml" <<'EOF'
name = "res001_pkg"
version = "0.1.0"
EOF
  cat > "$dir/src/${helper_name}.kova" <<'EOF'
// Many filler lines so line numbers do not accidentally align with the loop file.
//@ ensures result == x
pub fn pad1(x: u32) u32 {
    return x
}

//@ ensures result == x
pub fn pad2(x: u32) u32 {
    return x
}

//@ ensures result == x
pub fn pad3(x: u32) u32 {
    return x
}

//@ ensures result == x
pub fn pad4(x: u32) u32 {
    return x
}

//@ ensures result == x
pub fn pad5(x: u32) u32 {
    return x
}
EOF
  local inv_line="//@ invariant i <= n"
  if [[ "$bad_inv" == "1" ]]; then
    inv_line="//@ invariant i < n"
  fi
  cat > "$dir/src/${loop_name}.kova" <<EOF
//@ requires n <= 100
//@ ensures result == n
pub fn count_uncond(n: u32) u32 {
    var i: u32 = 0
    ${inv_line}
    //@ decreases n - i
    for {
        if i >= n {
            break
        }
        i += 1
    }
    return i
}
EOF
}

make_pkg_for_test "$TMP/pkg_ab" "a_pad" "z_loop" "0"
make_pkg_for_test "$TMP/pkg_ba" "z_pad" "a_loop" "0"
make_pkg_for_test "$TMP/pkg_bad" "a_pad" "z_loop" "1"

set +e
"$KPROVE" --package --solver=both --no-cache "$TMP/pkg_ab" >/dev/null 2>&1
RC_P_AB=$?
"$KPROVE" --package --solver=both --no-cache "$TMP/pkg_ba" >/dev/null 2>&1
RC_P_BA=$?
"$KPROVE" --solver=both --no-cache "$TMP/pkg_ab/src/z_loop.kova" >/dev/null 2>&1
RC_P_SINGLE=$?
"$KPROVE" --package --solver=both --no-cache "$TMP/pkg_bad" >/dev/null 2>&1
RC_P_BAD=$?
set -e
if [[ $RC_P_AB -eq 0 && $RC_P_BA -eq 0 && $RC_P_SINGLE -eq 0 && $RC_P_BAD -eq 1 ]]; then
  pass "RES-001: unconditional for { ... break } proves in 2-file packages in both file orders, single-file, and refutes bad invariant on Z3+cvc5"
else
  echo "RC_P_AB=$RC_P_AB RC_P_BA=$RC_P_BA RC_P_SINGLE=$RC_P_SINGLE RC_P_BAD=$RC_P_BAD" >&2
  fail "RES-001: multi-file unconditional for loop failed"
fi

# ---------------------------------------------------------------------------
# 5. RES-002: Exact `--dump-vir` compound assignment operators and inclusive/exclusive ranges
# ---------------------------------------------------------------------------
cat > "$TMP/vir_ops_ranges.kova" <<'EOF'
pub struct Pair {
    pub a: u32,
    pub b: u32,
}

//@ requires x < 100
//@ ensures result == x + 1
pub fn inc_assign(x: u32) u32 {
    var v: u32 = x
    v += 1
    return v
}

//@ requires x > 0
//@ ensures result == x - 1
pub fn dec_assign(x: u32) u32 {
    var v: u32 = x
    v -= 1
    return v
}

//@ requires p.a < 100 && p.b < 100
//@ ensures p.a == old(p.a) + 2 && p.b == old(p.b)
pub fn (p: mut Pair)->field_assign() {
    p.a += 2
}

//@ requires n <= 10
//@ ensures result == n
pub fn loop_excl(n: u32) u32 {
    var c: u32 = 0
    //@ invariant c == i
    for i in 0..<n {
        c = i + 1
    }
    return c
}

//@ requires n <= 10
//@ ensures result == n + 1
pub fn loop_incl(n: u32) u32 {
    var c: u32 = 0
    //@ invariant c == i
    for i in 0..=n {
        c = i + 1
    }
    return c
}
EOF

VIR_OP_OUT="$("$KPROVE" --dump-vir --no-cache "$TMP/vir_ops_ranges.kova" 2>&1)"
if echo "$VIR_OP_OUT" | grep -q "assign %1 += 1 (field=false, elem=false, op=+=)" \
  && echo "$VIR_OP_OUT" | grep -q "assign %1 -= 1 (field=false, elem=false, op=-=)" \
  && echo "$VIR_OP_OUT" | grep -q "assign %0.#0 += 2 (field=true, elem=false, op=+=)" \
  && echo "$VIR_OP_OUT" | grep -q "range=0..<n" \
  && echo "$VIR_OP_OUT" | grep -q "range=0..=n" \
  && "$KPROVE" --solver=both --no-cache "$TMP/vir_ops_ranges.kova" >/dev/null 2>&1; then
  pass "RES-002: --dump-vir distinguishes += vs -=, field .#0, and ..< vs ..= ranges (all PROVED on Z3+cvc5)"
else
  echo "$VIR_OP_OUT" >&2
  fail "RES-002: --dump-vir operator or range formatting mismatch"
fi

# ---------------------------------------------------------------------------
# 6. StrBytes: `"lit".bytes()` and symbolic `s.bytes()` SMT + no_alloc soundness
# ---------------------------------------------------------------------------
cat > "$TMP/str_bytes_ok.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == 97
pub fn first_lit_byte() u8 {
    let bs: []u8 = "abc".bytes()
    return bs[0]
}

//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == s.len()
pub fn sym_bytes_len(s: String) usize {
    let bs: []u8 = s.bytes()
    return bs.len()
}
EOF

cat > "$TMP/str_bytes_bad_val.kova" <<'EOF'
//@ ensures result == 99
pub fn bad_lit_byte() u8 {
    let bs: []u8 = "abc".bytes()
    return bs[0]
}
EOF

cat > "$TMP/str_bytes_bad_oob.kova" <<'EOF'
pub fn bad_lit_oob() u8 {
    let bs: []u8 = "abc".bytes()
    return bs[3]
}
EOF

cat > "$TMP/str_bytes_bad_alloc.kova" <<'EOF'
//@ no_alloc
pub fn bad_interp_bytes(x: u32) usize {
    return "v=${x}".bytes().len()
}
EOF

set +e
"$KPROVE" --solver=both --no-cache "$TMP/str_bytes_ok.kova" >/dev/null 2>&1
RC_SB_OK=$?
"$KPROVE" --solver=both --no-cache "$TMP/str_bytes_bad_val.kova" >/dev/null 2>&1
RC_SB_VAL=$?
"$KPROVE" --solver=both --no-cache "$TMP/str_bytes_bad_oob.kova" >/dev/null 2>&1
RC_SB_OOB=$?
"$KPROVE" --no-cache "$TMP/str_bytes_bad_alloc.kova" >/dev/null 2>&1
RC_SB_ALLOC=$?
set -e
if [[ $RC_SB_OK -eq 0 && $RC_SB_VAL -eq 1 && $RC_SB_OOB -eq 1 && $RC_SB_ALLOC -eq 1 ]]; then
  pass "STRBYTES-001: .bytes() proves exact literal bytes & symbolic len on Z3+cvc5, refutes wrong byte/OOB, and catches interp alloc under no_alloc"
else
  echo "RC_SB_OK=$RC_SB_OK RC_SB_VAL=$RC_SB_VAL RC_SB_OOB=$RC_SB_OOB RC_SB_ALLOC=$RC_SB_ALLOC" >&2
  fail "STRBYTES-001: .bytes() soundness checks failed"
fi

echo "---------------------------------------------------------------------------"
echo "Stage 6 Direct VIR review regression suite: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
