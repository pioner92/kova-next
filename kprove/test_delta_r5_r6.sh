#!/usr/bin/env bash
# Delta Review R5 & R6 Regression Suite:
#   R5-04: Complete RFC 8259 JSON string escaping (\f, \b, 0x00..0x1F -> \u00XX, intact UTF-8)
#          + unambiguous `file` field in `--dump-fn-keys` JSON records
#   R6-04: Centralized `--json` structured error emission across ALL early exit/error paths
#          (`--dump-fn-keys`, `--dump-vir`, `--emit-tests`, `diff`, `--mutate`, `verify`, cert refusal)
#   R6-03: `--emit-tests` exact native Kova 0.3.1 translation of all supported float constants
#          (`f64`/`f32` MAX, MIN, MIN_POSITIVE, EPSILON, INF, NEG_INF, NAN) and predicates
#          (`.is_finite()`, `.is_nan()`, `.is_infinite()`), compiled & executed under BOTH
#          `kova test --sanitize` and `kova test --release`, plus fail-closed untranslated check
#   Docs:  `docs/trust.md` synchronized with the 4-state IEEE-754 float model & boundaries
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT/.." && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"
RUN_DIFF="$ROOT/run_diff_test.sh"

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE" >&2
  exit 1
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/kprove_delta_r5_r6_XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

pass=0
fail=0

ok() {
  echo "PASS [$1]"
  pass=$((pass + 1))
}

bad() {
  echo "FAIL [$1]: $2" >&2
  fail=$((fail + 1))
}

# ==============================================================================
# 1. R5-04: RFC 8259 JSON string escaping + `file` field in `--dump-fn-keys`
# ==============================================================================
echo "=== 1. R5-04: RFC 8259 JSON escaping & file field in --dump-fn-keys ==="

python3 - "$WORK/r5_04_ctrl.kova" <<'PY'
import sys
src = (
    "// header control bytes: \x0c \x08 \x01 \x0b \x1f and unicode caf\u00e9 \u2192 \U0001f600\n"
    "//@ ensures result == x\n"
    "pub fn ctrl_and_unicode(x: u32) u32 {\n"
    "    // body controls: \x0c\x08\x01\x02\x07\x0b\x0e\x1f quote=\" slash=\\ tab=\t caf\u00e9 \u2192 \U0001f600\n"
    "    return x\n"
    "}\n"
)
open(sys.argv[1], "w", encoding="utf-8").write(src)
PY

set +e
OUT_PLAIN="$("$KPROVE" --dump-fn-keys "$WORK/r5_04_ctrl.kova" 2>&1)"
RC_PLAIN=$?
OUT_JSON="$("$KPROVE" --json --dump-fn-keys "$WORK/r5_04_ctrl.kova" 2>&1)"
RC_JSON=$?
set -e

if [[ $RC_PLAIN -eq 0 && $RC_JSON -eq 0 ]] && python3 - "$OUT_PLAIN" "$OUT_JSON" "$WORK/r5_04_ctrl.kova" <<'PY'
import hashlib, json, sys
raw_plain, raw_json, expected_file = sys.argv[1:4]
for label, raw in (("plain", raw_plain), ("json", raw_json)):
    for esc in (r"\f", r"\b", r"\u0001", r"\u0002", r"\u0007", r"\u000b", r"\u000e", r"\u001f", r"\t", r"\"", r"\\"):
        assert esc in raw, f"{label}: missing expected JSON escape {esc!r} in {raw!r}"
    for b in range(0x00, 0x20):
        if b == 0x0a:
            continue
        assert chr(b) not in raw, f"{label}: raw unescaped control byte 0x{b:02x} leaked into JSON"
    entries = json.loads(raw)
    assert isinstance(entries, list) and len(entries) == 1, entries
    e = entries[0]
    assert e["file"] == expected_file, e
    assert e["fn"] == "ctrl_and_unicode", e
    pre = e["preimage"]
    assert "\x0c\x08\x01\x02\x07\x0b\x0e\x1f" in pre, repr(pre)
    assert "caf\u00e9 \u2192 \U0001f600" in pre, repr(pre)
    assert hashlib.sha256(pre.encode("utf-8")).hexdigest() == e["key"], "sha256 preimage mismatch"
PY
then
  ok "R5-04a-rfc8259-controls-and-unicode"
else
  bad "R5-04a-rfc8259-controls-and-unicode" "rc=($RC_PLAIN,$RC_JSON) out=$OUT_JSON"
fi

# R5-04b: Equal function names in different files are unambiguously distinguished by `file`
cat > "$WORK/same_a.kova" <<'EOF'
//@ ensures result == x
pub fn same_name(x: u32) u32 {
    return x
}
EOF
cat > "$WORK/same_b.kova" <<'EOF'
//@ requires x < 100
//@ ensures result == x + 1
pub fn same_name(x: u32) u32 {
    return x + 1
}
EOF
set +e
OUT_MULTI="$("$KPROVE" --json --dump-fn-keys "$WORK/same_a.kova" "$WORK/same_b.kova" 2>&1)"
RC_MULTI=$?
set -e
if [[ $RC_MULTI -eq 0 ]] && python3 - "$OUT_MULTI" "$WORK/same_a.kova" "$WORK/same_b.kova" <<'PY'
import json, sys
entries = json.loads(sys.argv[1])
fa, fb = sys.argv[2], sys.argv[3]
assert len(entries) == 2, entries
assert [e["fn"] for e in entries] == ["same_name", "same_name"], entries
assert {e["file"] for e in entries} == {fa, fb}, entries
assert entries[0]["key"] != entries[1]["key"], entries
PY
then
  ok "R5-04b-dump-fn-keys-file-disambiguation"
else
  bad "R5-04b-dump-fn-keys-file-disambiguation" "rc=$RC_MULTI out=$OUT_MULTI"
fi

# R5-04c: Standard verify `--json` escapes control characters inside contract/error text too
python3 - "$WORK/r5_04_verify_ctrl.kova" <<'PY'
import sys
src = (
    "//@ requires x == \"a\x0cb\x08c\x01d\"\n"
    "//@ ensures result == x\n"
    "pub fn echo_ctrl(x: String) String {\n"
    "    return x\n"
    "}\n"
)
open(sys.argv[1], "w", encoding="utf-8").write(src)
PY
set +e
OUT_VCTRL="$("$KPROVE" --json --no-cache "$WORK/r5_04_verify_ctrl.kova" 2>&1)"
RC_VCTRL=$?
set -e
if python3 - "$OUT_VCTRL" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "verify", d
assert len(d["results"]) >= 1, d
PY
then
  ok "R5-04c-verify-json-control-char-escaping"
else
  bad "R5-04c-verify-json-control-char-escaping" "rc=$RC_VCTRL out=$OUT_VCTRL"
fi

# ==============================================================================
# 2. R6-04: Centralized `--json` error emission on ALL exit branches
# ==============================================================================
echo "=== 2. R6-04: Centralized --json structured errors across all CLI modes ==="

cat > "$WORK/r6_04_bind_err.kova" <<'EOF'
//@ requires ??? bad syntax
pub fn broken_contract(x: u32) u32 {
    return x
}
EOF

cat > "$WORK/r6_04_parse_err.kova" <<'EOF'
pub fn broken_kova(x: u32) u32 {
    return x +
}
EOF

cat > "$WORK/r6_04_vir_err.kova" <<'EOF'
//@ ensures result == x
pub fn dead_assert_vir(x: u32) u32 {
    return x
    //@ assert true
}
EOF

cat > "$WORK/r6_04_refuted.kova" <<'EOF'
//@ ensures result > x
pub fn bad_post(x: u32) u32 {
    return x
}
EOF

check_json_error() {
  local label="$1"
  local want_rc="$2"
  local want_mode="$3"
  shift 3
  set +e
  local out
  out="$("$KPROVE" "$@" 2>&1)"
  local rc=$?
  set -e
  if [[ "$rc" -ne "$want_rc" ]]; then
    bad "$label" "expected rc=$want_rc, got rc=$rc; out=$out"
    return
  fi
  if python3 - "$out" "$want_mode" "$want_rc" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
want_mode = sys.argv[2]
want_rc = int(sys.argv[3])
assert isinstance(d, dict), d
assert d.get("mode") == want_mode, f"mode mismatch: {d}"
assert d.get("status") == "error", f"status mismatch: {d}"
assert d.get("code") == want_rc, f"code mismatch: {d}"
assert d.get("exit_code") == want_rc, f"exit_code mismatch: {d}"
assert isinstance(d.get("error"), str) and len(d["error"]) > 0, f"missing error field: {d}"
assert isinstance(d.get("errors"), list) and len(d["errors"]) >= 1, f"missing errors list: {d}"
PY
  then
    ok "$label"
  else
    bad "$label" "invalid or non-conforming JSON: $out"
  fi
}

check_json_error "R6-04a-dump-fn-keys-binding-error"   4 "dump_fn_keys" --json --dump-fn-keys "$WORK/r6_04_bind_err.kova"
check_json_error "R6-04b-dump-fn-keys-missing-file"    4 "dump_fn_keys" --json --dump-fn-keys "$WORK/does_not_exist.kova"
check_json_error "R6-04c-dump-fn-keys-parse-error"     4 "dump_fn_keys" --json --dump-fn-keys "$WORK/r6_04_parse_err.kova"
check_json_error "R6-04d-dump-fn-keys-missing-args"    4 "dump_fn_keys" --json --dump-fn-keys
check_json_error "R6-04e-dump-fn-keys-bad-timeout"     4 "dump_fn_keys" --json --dump-fn-keys --timeout=0 "$WORK/same_a.kova"
check_json_error "R6-04f-dump-vir-binding-error"       4 "dump_vir"     --json --dump-vir "$WORK/r6_04_bind_err.kova"
check_json_error "R6-04g-dump-vir-validation-error"    4 "dump_vir"     --json --dump-vir "$WORK/r6_04_vir_err.kova"
check_json_error "R6-04h-dump-vir-missing-file"        4 "dump_vir"     --json --dump-vir "$WORK/does_not_exist.kova"
check_json_error "R6-04i-emit-tests-binding-error"     4 "emit_tests"   --json --emit-tests="$WORK/unused.test.kova" "$WORK/r6_04_bind_err.kova"
check_json_error "R6-04j-emit-tests-missing-file"      4 "emit_tests"   --json --emit-tests="$WORK/unused.test.kova" "$WORK/does_not_exist.kova"
check_json_error "R6-04k-emit-tests-missing-args"      4 "emit_tests"   --json --emit-tests="$WORK/unused.test.kova"
check_json_error "R6-04l-diff-binding-error"           4 "diff"         diff --json "$WORK/r6_04_bind_err.kova" "$WORK/same_a.kova"
check_json_error "R6-04m-diff-missing-args"            4 "diff"         diff --json "$WORK/same_a.kova"
check_json_error "R6-04n-mutate-missing-file"          4 "mutate"       --mutate --json "$WORK/does_not_exist.kova"
check_json_error "R6-04o-mutate-binding-error"         4 "mutate"       --mutate --json "$WORK/r6_04_bind_err.kova"
check_json_error "R6-04p-verify-missing-args"          4 "verify"       --json
check_json_error "R6-04q-verify-cert-refused-json"     1 "verify"       --json --no-cache --emit-proof-cert="$WORK/refused.kproof" "$WORK/r6_04_refuted.kova"

# Also check valid `--json --dump-vir` returns valid JSON
set +e
OUT_VIR_OK="$("$KPROVE" --json --dump-vir "$WORK/same_a.kova" 2>&1)"
RC_VIR_OK=$?
set -e
if [[ $RC_VIR_OK -eq 0 ]] && python3 - "$OUT_VIR_OK" "$WORK/same_a.kova" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "dump_vir" and d["status"] == "ok" and d["exit_code"] == 0, d
assert len(d["functions"]) == 1 and d["functions"][0]["file"] == sys.argv[2], d
PY
then
  ok "R6-04r-dump-vir-json-ok"
else
  bad "R6-04r-dump-vir-json-ok" "rc=$RC_VIR_OK out=$OUT_VIR_OK"
fi

# ==============================================================================
# 3. R6-03: `--emit-tests` float constants & predicates (`--sanitize` + `--release`)
# ==============================================================================
echo "=== 3. R6-03: --emit-tests float constants & predicates (--sanitize + --release) ==="

cat > "$WORK/r6_03_floats.kova" <<'EOF'
//@ invariant x.is_finite() && x >= f64.MIN && x <= f64.MAX
pub struct FiniteBox {
    pub x: f64,
}

//@ ensures result.is_finite() && result == f64.MAX && result > f64.MIN
pub fn ret_f64_max() f64 {
    return f64.MAX
}

//@ ensures result.is_finite() && result == f64.MIN && result == -f64.MAX
pub fn ret_f64_min() f64 {
    return -f64.MAX
}

//@ ensures result.is_finite() && result == f32.MAX && result > f32.MIN
pub fn ret_f32_max() f32 {
    return f32.MAX
}

//@ ensures result.is_finite() && result == f32.MIN && result == -f32.MAX
pub fn ret_f32_min() f32 {
    return -f32.MAX
}

//@ ensures !result.is_finite() && result.is_infinite() && !result.is_nan() && result == f64.INF && result != f64.NEG_INF
pub fn ret_f64_inf() f64 {
    return f64.INF
}

//@ ensures !result.is_finite() && result.is_infinite() && !result.is_nan() && result == f64.NEG_INF && result == -f64.INF
pub fn ret_f64_neg_inf() f64 {
    return -f64.INF
}

//@ ensures !result.is_finite() && !result.is_infinite() && result.is_nan() && result != result && !(result == f64.NAN)
pub fn ret_f64_nan() f64 {
    return f64.NAN
}

//@ ensures !result.is_finite() && result.is_infinite() && result == f32.INF && result != f32.NEG_INF
pub fn ret_f32_inf() f32 {
    return f32.INF
}

//@ ensures !result.is_finite() && result.is_infinite() && result == f32.NEG_INF && result == -f32.INF
pub fn ret_f32_neg_inf() f32 {
    return -f32.INF
}

//@ ensures !result.is_finite() && result.is_nan() && result != result && !(result == f32.NAN)
pub fn ret_f32_nan() f32 {
    return f32.NAN
}

//@ ensures 0.0 < f64.MIN_POSITIVE && f64.MIN_POSITIVE < f64.EPSILON && f64.EPSILON < 1.0 && 0.0 < f32.MIN_POSITIVE && f32.MIN_POSITIVE < f32.EPSILON && f32.EPSILON < 1.0
pub fn float_const_ordering() bool {
    return true
}

//@ requires x.is_finite() && x >= f64.MIN && x <= f64.MAX
//@ ensures result.is_finite() && result == x && result >= f64.MIN && result <= f64.MAX
pub fn id_finite_f64(x: f64) f64 {
    return x
}

//@ requires x.is_finite() && x >= f32.MIN && x <= f32.MAX
//@ ensures result.is_finite() && result == x && result >= f32.MIN && result <= f32.MAX
pub fn id_finite_f32(x: f32) f32 {
    return x
}

//@ requires x == f64.MAX
//@ ensures result == f64.INF && (x + x) == f64.INF && result.is_infinite()
pub fn f64_max_double(x: f64) f64 {
    return x + x
}

//@ requires x == f32.MIN
//@ ensures result == f32.NEG_INF && (x + x) == f32.NEG_INF && result.is_infinite()
pub fn f32_min_double(x: f32) f32 {
    return x + x
}

//@ ensures result.is_finite() && result == b.x
pub fn (b: FiniteBox).read_finite_box() f64 {
    return b.x
}
EOF

# Step 1: Prove all float functions on BOTH Z3 and cvc5
set +e
SMT_OUT="$("$KPROVE" --solver=both --no-cache "$WORK/r6_03_floats.kova" 2>&1)"
SMT_RC=$?
set -e
if [[ $SMT_RC -eq 0 ]] && grep -Fq "PROVED" <<< "$SMT_OUT"; then
  ok "R6-03a-smt-proved-z3-cvc5"
else
  bad "R6-03a-smt-proved-z3-cvc5" "rc=$SMT_RC out=$SMT_OUT"
fi

# Step 2: Run `--emit-tests` + inspect emitted file + run `kova test --sanitize` & `kova test --release`
PKG_DIR="$WORK/r6_03_pkg"
mkdir -p "$PKG_DIR/src"
cat > "$PKG_DIR/kova.toml" <<'EOF'
name = "r6_03_float_diff"
version = "0.1.0"
EOF
cp "$WORK/r6_03_floats.kova" "$PKG_DIR/src/floats.kova"

set +e
EMIT_JSON="$("$KPROVE" --json --emit-tests="$PKG_DIR/src/floats_prop.test.kova" --seed=5656 "$PKG_DIR/src/floats.kova" 2>&1)"
EMIT_RC=$?
set -e
if [[ $EMIT_RC -eq 0 ]] && python3 - "$EMIT_JSON" "$PKG_DIR/src/floats_prop.test.kova" <<'PY'
import json, re, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "emit_tests" and d["status"] == "ok" and d["exit_code"] == 0, d
assert d["generated"] == 16, d
assert d["untranslated_assertions"] == 0, d
assert d["skipped_fns"] == 0, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
# Must NOT contain non-existent Kova 0.3.1 float constants or float methods!
for forbidden in (
    r"\bf64\.MIN\b",
    r"\bf64\.MIN_POSITIVE\b",
    r"\bf64\.NEG_INF\b",
    r"\bf32\.MIN\b",
    r"\bf32\.MIN_POSITIVE\b",
    r"\bf32\.NEG_INF\b",
    r"\.is_finite\s*\(",
    r"\.is_nan\s*\(",
    r"\.is_infinite\s*\(",
):
    assert not re.search(forbidden, code), f"forbidden non-compilable token {forbidden} found in generated test"
# Must contain exact native Kova 0.3.1 lowerings!
for required in (
    "(-f64.MAX)",
    "(-f32.MAX)",
    "(-f64.INF)",
    "(-f32.INF)",
    "f64.from_bits(0x0010000000000000)",
    "f32.from_bits(0x00800000)",
    "math::is_finite(",
    "math::is_nan(",
    "math::is_inf(",
):
    assert required in code, f"missing expected lowering {required!r} in generated test"
PY
then
  ok "R6-03b-emit-tests-valid-kova-expressions"
else
  bad "R6-03b-emit-tests-valid-kova-expressions" "rc=$EMIT_RC json=$EMIT_JSON"
fi

# Step 3: Compile & run generated `.test.kova` with BOTH `kova test --sanitize` AND `kova test --release`
set +e
SAN_OUT="$(cd "$PKG_DIR" && kova test --sanitize 2>&1)"
SAN_RC=$?
REL_OUT="$(cd "$PKG_DIR" && kova test --release 2>&1)"
REL_RC=$?
set -e
if [[ $SAN_RC -eq 0 && $REL_RC -eq 0 ]] \
  && grep -Fq "17 passed, 0 failed" <<< "$SAN_OUT" \
  && grep -Fq "17 passed, 0 failed" <<< "$REL_OUT"; then
  ok "R6-03c-kova-test-sanitize-and-release-17-of-17"
else
  bad "R6-03c-kova-test-sanitize-and-release-17-of-17" "san=($SAN_RC) rel=($REL_RC)
SAN: $SAN_OUT
REL: $REL_OUT"
fi

# Step 4: End-to-end `run_diff_test.sh` on the float suite
set +e
DIFF_OUT="$(bash "$RUN_DIFF" --seed=9999 "$WORK/r6_03_floats.kova" 2>&1)"
DIFF_RC=$?
set -e
if [[ $DIFF_RC -eq 0 ]] && grep -Fq "DIFFERENTIAL PASS" <<< "$DIFF_OUT"; then
  ok "R6-03d-run-diff-test-sh-floats"
else
  bad "R6-03d-run-diff-test-sh-floats" "rc=$DIFF_RC out=$DIFF_OUT"
fi

# Step 5: Fail-closed behavior on unsupported float constant / unsupported float method
PKG_FC="$WORK/r6_03_fail_closed"
mkdir -p "$PKG_FC/src"
cat > "$PKG_FC/kova.toml" <<'EOF'
name = "r6_03_fc"
version = "0.1.0"
EOF
cat > "$PKG_FC/src/fc.kova" <<'EOF'
//@ ensures result == f64.BOGUS
pub fn bad_const() f64 {
    return 1.0
}

//@ ensures x.not_a_float_method()
pub fn bad_method(x: f64) f64 {
    return x
}

//@ ensures result == 1.0
pub fn ok_const() f64 {
    return 1.0
}
EOF
set +e
FC_OUT="$("$KPROVE" --json --emit-tests="$PKG_FC/src/fc_prop.test.kova" "$PKG_FC/src/fc.kova" 2>&1)"
FC_RC=$?
FC_SAN="$(cd "$PKG_FC" && kova test --sanitize 2>&1)"
FC_SAN_RC=$?
set -e
if [[ $FC_RC -eq 3 && $FC_SAN_RC -eq 0 ]] && python3 - "$FC_OUT" "$PKG_FC/src/fc_prop.test.kova" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["mode"] == "emit_tests" and d["status"] == "error" and d["code"] == 3, d
assert d["generated"] == 1 and d["untranslated_assertions"] == 2 and d["skipped_fns"] == 2, d
code = open(sys.argv[2], "r", encoding="utf-8").read()
assert "f64.BOGUS" not in code and "not_a_float_method" not in code, code
PY
then
  ok "R6-03e-unsupported-float-const-and-method-fail-closed"
else
  bad "R6-03e-unsupported-float-const-and-method-fail-closed" "fc_rc=$FC_RC san_rc=$FC_SAN_RC out=$FC_OUT san=$FC_SAN"
fi

# ==============================================================================
# 4. Documentation sync: `docs/trust.md`
# ==============================================================================
echo "=== 4. docs/trust.md float model synchronization ==="
TRUST_MD="$LANG_ROOT/docs/trust.md"
if python3 - "$TRUST_MD" <<'PY'
import sys
txt = open(sys.argv[1], "r", encoding="utf-8").read()
assert "(Real, finite: Bool)" not in txt, "stale 2-state float model still in trust.md"
for needle in (
    "4-state",
    "0x47EFFFFFF0000000",
    "(2^54 - 1) * 2^970",
    "NaN != NaN",
    "ULP rounding",
):
    assert needle in txt, f"missing expected trust.md detail: {needle!r}"
PY
then
  ok "DOCS-trust-md-4-state-float-sync"
else
  bad "DOCS-trust-md-4-state-float-sync" "trust.md missing expected 4-state float documentation"
fi

echo ""
echo "================================================================="
echo "DELTA R5/R6 REGRESSION SUMMARY: $pass passed, $fail failed"
echo "================================================================="
if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
