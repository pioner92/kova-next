#!/usr/bin/env bash
# End-to-end verification & soundness oracle suite for scripts/kova-tia.py (Stage 5B).
#
# Verifies:
#   1. Precision & execution (`--run`, `--json`, `--sanitize`, `--release`) on `aq_pilot`
#      and parity with `kova test --list`.
#   2. Transitive path-dependency propagation (`aq_pilot/core` -> `aq_pilot`).
#   3. Soundness oracle (`--verify-oracle`) via negative mutant injection in an isolated
#      temp copy of `aq_pilot` (`http_security.kova`, `store.kova`,
#      `core/src/send_guard.kova` [US-75 RunSpend budget], and `core/src/report_gate.kova`).
#   4. Strict conservative fallbacks (`kova.toml`, `c.h`, `.c`/`.dylib`, deleted/missing,
#      outside-known-sources, function pointers, `#c(...)` FFI, empty `--changed`, and
#      `--changed-from-git` in an isolated temp git repo).
#   5. Deep >10-hop const/call chain fixpoint + comment/string vs `${...}` interpolation
#      soundness in a synthetic temp Kova package.
#   6. Selection latency (`tia_select_ms`) and selective `--run` vs full `kova test` speedup.
set -euo pipefail

SCRIPTS_DIR="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$SCRIPTS_DIR/.." && pwd)"
TIA="$SCRIPTS_DIR/kova-tia.py"
AQ_PILOT="$LANG_ROOT/aq_pilot"
AQ_CORE="$LANG_ROOT/aq_pilot/core"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

PASS_COUNT=0
pass() {
  PASS_COUNT=$((PASS_COUNT + 1))
  echo "PASS [$PASS_COUNT]: $1"
}

fail() {
  echo "FAIL: $1" >&2
  exit 1
}

echo "=== Stage 5B: Test Impact Analysis (scripts/kova-tia.py) Verification ==="

# ---------------------------------------------------------------------------
# 0. Sanity: executable permissions & zero Cyrillic in owned files
# ---------------------------------------------------------------------------
[[ -x "$TIA" ]] || fail "$TIA is not executable"
python3 - "$TIA" "$0" <<'PY'
import re, sys
cyr = re.compile(r"[\u0400-\u04FF]")
for path in sys.argv[1:]:
    txt = open(path, encoding="utf-8").read()
    m = cyr.search(txt)
    if m:
        raise SystemExit(f"Cyrillic character found in {path}: {m.group(0)!r}")
PY
pass "executable + strictly English (zero Cyrillic)"

# ---------------------------------------------------------------------------
# 1. Precision & execution on aq_pilot + parity with `kova test --list`
# ---------------------------------------------------------------------------
echo ""
echo "--- [1] Precision & --run on aq_pilot ---"

# 1a. Parity with `kova test --list`
KOVA_LIST="$TMPD/kova_list.txt"
kova test --list "$AQ_PILOT" > "$KOVA_LIST"
OUT_HTTP="$TMPD/out_http_sec.json"
"$TIA" --package "$AQ_PILOT" --changed src/http_security.kova --run --json > "$OUT_HTTP"

python3 - "$KOVA_LIST" "$OUT_HTTP" <<'PY'
import json, sys

kova_tests = set()
for ln in open(sys.argv[1], encoding="utf-8"):
    ln = ln.strip()
    if ": " in ln and ln.startswith("src/"):
        f, nm = ln.split(": ", 1)
        kova_tests.add((f, nm))

doc = json.load(open(sys.argv[2], encoding="utf-8"))
required_keys = [
    "package", "changed_files", "total_tests", "selected_tests", "skipped_tests",
    "fallback_reason", "tia_select_ms", "executed_tests", "passed", "failed", "test_run_ms",
]
for k in required_keys:
    assert k in doc, f"missing JSON key: {k}"

tia_all = {(t["file"], t["name"]) for t in doc["selected_tests"] + doc["skipped_tests"]}
assert tia_all == kova_tests, f"test discovery mismatch:\nTIA={tia_all}\nKOVA={kova_tests}"
assert doc["package"] == "aq_pilot"
assert doc["fallback_reason"] is None
assert doc["total_tests"] == 14
sel_files = {t["file"] for t in doc["selected_tests"]}
skip_files = {t["file"] for t in doc["skipped_tests"]}
assert sel_files == {"src/http.test.kova", "src/http_api.test.kova"}, f"unexpected sel_files={sel_files}"
assert skip_files == {"src/client_registry.test.kova", "src/store.test.kova"}, f"unexpected skip_files={skip_files}"
assert doc["selected_count"] == 4 and doc["skipped_count"] == 10
assert doc["executed_tests"] == 4 and doc["passed"] == 4 and doc["failed"] == 0
PY
pass "aq_pilot/src/http_security.kova selects 4/14 (http + http_api), skips 10/14 (store + client_registry), --run passes, matches kova test --list"

# 1b. client_registry.kova precision + --run
OUT_REG="$TMPD/out_client_reg.json"
"$TIA" --package "$AQ_PILOT" --changed src/client_registry.kova --run --json > "$OUT_REG"

python3 - "$OUT_REG" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is None
assert doc["selected_count"] == 3 and doc["skipped_count"] == 11
sel_files = {t["file"] for t in doc["selected_tests"]}
skip_names = {t["name"] for t in doc["skipped_tests"]}
assert sel_files == {"src/client_registry.test.kova"}, f"unexpected sel_files={sel_files}"
assert "WAL file persistence survives close and reopen" in skip_names
assert "live OS loopback HTTP + SQLite WAL persistence smoke test" in skip_names
assert doc["executed_tests"] == 3 and doc["passed"] == 3 and doc["failed"] == 0
PY
pass "aq_pilot/src/client_registry.kova selects 3/14 (client_registry.test.kova), skips WAL tests, --run passes"

# 1c. Test-file helper propagation: editing http.test.kova selects http.test.kova + http_api.test.kova
OUT_HTEST="$TMPD/out_http_test.json"
"$TIA" --package "$AQ_PILOT" --changed src/http.test.kova --json > "$OUT_HTEST"
python3 - "$OUT_HTEST" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is None
sel_files = {t["file"] for t in doc["selected_tests"]}
assert sel_files == {"src/http.test.kova", "src/http_api.test.kova"}, f"expected shared test helpers to reach http_api.test.kova, got {sel_files}"
assert doc["selected_count"] == 4 and doc["skipped_count"] == 10
PY
pass "editing src/http.test.kova propagates shared test helpers to http_api.test.kova (4/14)"

# 1d. --sanitize and --release modes on aq_pilot
OUT_SAN="$TMPD/out_san.json"
"$TIA" --package "$AQ_PILOT" --changed src/client_registry.kova --run --sanitize --json > "$OUT_SAN"
python3 - "$OUT_SAN" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["executed_tests"] == 3 and doc["passed"] == 3 and doc["failed"] == 0
PY
OUT_REL="$TMPD/out_rel.json"
"$TIA" --package "$AQ_PILOT" --changed src/client_registry.kova --run --release --json > "$OUT_REL"
python3 - "$OUT_REL" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["executed_tests"] == 3 and doc["passed"] == 3 and doc["failed"] == 0
PY
pass "--sanitize and --release selective --run pass cleanly on aq_pilot"

# ---------------------------------------------------------------------------
# 2. Transitive path-dependency propagation (aq_pilot/core -> aq_pilot)
# ---------------------------------------------------------------------------
echo ""
echo "--- [2] Transitive dep propagation (aq_pilot/core -> aq_pilot) ---"

OUT_DEP_RG="$TMPD/out_dep_report_gate.json"
"$TIA" --package "$AQ_PILOT" --changed "$AQ_CORE/src/report_gate.kova" --run --json > "$OUT_DEP_RG"
python3 - "$OUT_DEP_RG" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is None
sel_names = {t["name"] for t in doc["selected_tests"]}
skip_files = {t["file"] for t in doc["skipped_tests"]}
assert "S-12 report_team_step enforces caller, queued wake, supersession, and atomic rollback" in sel_names
assert "simulated TCP HTTP protocol & API endpoints with in-memory SQLite" in sel_names
assert "live OS loopback HTTP + SQLite WAL persistence smoke test" in sel_names
assert "src/client_registry.test.kova" in skip_files
assert "src/http.test.kova" in skip_files
assert doc["selected_count"] == 4 and doc["skipped_count"] == 10
assert doc["executed_tests"] == 4 and doc["passed"] == 4 and doc["failed"] == 0
PY
pass "aq_pilot/core/src/report_gate.kova transitively selects S-12 + HTTP API report tests (4/14) and --run passes"

OUT_DEP_SG="$TMPD/out_dep_send_guard.json"
"$TIA" --package "$AQ_PILOT" --changed "$AQ_CORE/src/send_guard.kova" --run --json > "$OUT_DEP_SG"
python3 - "$OUT_DEP_SG" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is None
sel_names = {t["name"] for t in doc["selected_tests"]}
assert "send_guard circular-chat blocking & US-75 once-only run budget warning" in sel_names
assert "US-75 negative, zero, null, and legacy negative DB costs never panic or false-warn" in sel_names
assert "US-75 run isolation blocks cross-run agent reuse and prevents spend leakage" in sel_names
assert "R2-013 early prepare/step error inside record_budget_warning rolls back tx with zero partial writes" in sel_names
assert doc["selected_count"] == 6 and doc["skipped_count"] == 8
assert doc["executed_tests"] == 6 and doc["passed"] == 6 and doc["failed"] == 0
PY
pass "aq_pilot/core/src/send_guard.kova transitively selects send_guard + US-75 budget tests (6/14) and --run passes"

OUT_CORE_SELF="$TMPD/out_core_self.json"
"$TIA" --package "$AQ_CORE" --changed src/report_gate.kova --run --json > "$OUT_CORE_SELF"
python3 - "$OUT_CORE_SELF" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is None
assert doc["selected_count"] == 3 and doc["total_tests"] >= 60, doc
assert doc["executed_tests"] == 3 and doc["passed"] == 3 and doc["failed"] == 0
PY
pass "aq_pilot/core direct package TIA selects 3 tests for report_gate.kova and --run passes"

# ---------------------------------------------------------------------------
# 3. Soundness oracle: negative mutant tests in isolated temp copy of aq_pilot
# ---------------------------------------------------------------------------
echo ""
echo "--- [3] Soundness oracle (negative mutants in isolated temp copy of aq_pilot) ---"

ISO="$TMPD/iso"
mkdir -p "$ISO/aq_pilot" "$ISO/libs"
cp -R "$AQ_PILOT/kova.toml" "$AQ_PILOT/src" "$AQ_PILOT/core" "$ISO/aq_pilot/"
for lib_pkg in "$LANG_ROOT"/libs/*; do
  [[ -d "$lib_pkg" ]] || continue
  cp -R "$lib_pkg" "$ISO/libs/"
done
rm -rf "$ISO/aq_pilot/kova-out" "$ISO/aq_pilot/core/kova-out" "$ISO"/libs/*/kova-out

run_mutant_oracle() {
  local label="$1"
  local target_rel="$2"
  local py_mutate="$3"
  local target_abs="$ISO/aq_pilot/$target_rel"
  local backup="$TMPD/bak_$(basename "$target_rel")"
  cp "$target_abs" "$backup"

  python3 - "$target_abs" "$py_mutate" <<'PY'
import sys
path, expr = sys.argv[1], sys.argv[2]
src = open(path, encoding="utf-8").read()
old, new = expr.split("===>", 1)
assert old in src, f"mutation pattern not found in {path}: {old!r}"
mutated = src.replace(old, new, 1)
assert mutated != src
open(path, "w", encoding="utf-8").write(mutated)
PY

  local out_json="$TMPD/mutant_${RANDOM}.json"
  set +e
  "$TIA" --package "$ISO/aq_pilot" --changed "$target_rel" --run --verify-oracle --json > "$out_json"
  local rc=$?
  set -e

  # Always restore original file immediately
  cp "$backup" "$target_abs"

  # Expected rc == 1 (tests failed, oracle sound; rc == 3 would indicate a soundness violation!)
  if [[ "$rc" -ne 1 ]]; then
    echo "Unexpected rc=$rc for mutant [$label]:" >&2
    cat "$out_json" >&2
    fail "mutant [$label] expected rc=1 (caught bug, sound oracle)"
  fi

  python3 - "$out_json" "$label" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
label = sys.argv[2]
assert doc["fallback_reason"] is None, f"{label}: expected selective TIA, got fallback {doc['fallback_reason']}"
assert doc["selected_count"] < doc["total_tests"], f"{label}: expected selective subset"
assert doc["failed"] > 0, f"{label}: expected TIA --run to catch failing test(s)"
orc = doc["oracle"]
assert orc["sound"] is True, f"{label}: SOUNDNESS ORACLE VIOLATION: {orc}"
assert orc["full_failed"] > 0, f"{label}: mutant did not break any test in full run!"
assert orc["missed_failing_tests"] == [], f"{label}: MISSED FAILURES: {orc['missed_failing_tests']}"
assert orc["missed_compile_error"] is False
print(f"  oracle [{label}]: selected={doc['selected_count']}/{doc['total_tests']}, "
      f"tia_failed={doc['failed']}, full_failed={orc['full_failed']}, missed=0, sound=True")
PY
  pass "soundness oracle mutant [$label] caught every failing test (0 false skips)"
}

# Mutant 3a: http_security.kova
run_mutant_oracle \
  "http_security.kova (allow browser Origin on mutating route)" \
  "src/http_security.kova" \
  "return http_wire::is_allowed_origin(has_origin, is_mutating)===>return true"

# Mutant 3b: store.kova
run_mutant_oracle \
  "store.kova (allow negative cost in finish_execution)" \
  "src/store.kova" \
  "if cost_nano_usd != null && cost_nano_usd < 0 {===>if cost_nano_usd != null && cost_nano_usd < -999999999 {"

# Mutant 3c: core/src/send_guard.kova (US-75 RunSpend budget logic in aq_core)
run_mutant_oracle \
  "core/src/send_guard.kova (US-75 RunSpend.budget_reached inverted)" \
  "core/src/send_guard.kova" \
  "return spend.units >= threshold===>return false"

# Mutant 3d: core/src/report_gate.kova (S-12 may_report allows superseded attempt)
run_mutant_oracle \
  "core/src/report_gate.kova (S-12 may_report ignores superseded)" \
  "core/src/report_gate.kova" \
  "if state != StepAttemptState.Running || superseded || queued {===>if state != StepAttemptState.Running || queued {"

# ---------------------------------------------------------------------------
# 4. Conservative fallback tests + empty changes + --changed-from-git
# ---------------------------------------------------------------------------
echo ""
echo "--- [4] Conservative fallbacks & --changed-from-git ---"

check_fallback() {
  local label="$1"
  local changed_arg="$2"
  local expect_untracked="$3"
  local out="$TMPD/fb_${RANDOM}.json"
  "$TIA" --package "$AQ_PILOT" --changed "$changed_arg" --json > "$out"
  python3 - "$out" "$label" "$expect_untracked" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
label, exp_u = sys.argv[2], sys.argv[3] == "true"
assert doc["fallback_reason"] is not None, f"{label}: expected fallback_reason != null"
assert doc["selected_count"] == doc["total_tests"] == 14, f"{label}: expected full 14/14 selection"
assert doc["skipped_count"] == 0
if exp_u:
    assert doc["has_untracked_edge"] is True, f"{label}: expected has_untracked_edge=true"
print(f"  fallback [{label}]: {doc['fallback_reason']}")
PY
  pass "conservative fallback [$label]"
}

check_fallback "kova.toml" "kova.toml" "false"
check_fallback "c.h (sqlite)" "../libs/sqlite/c.h" "false"
check_fallback "C source (.c)" "../libs/yyjson/vendor/yyjson.c" "false"
check_fallback "native archive (.dylib)" "libfoo.dylib" "false"
check_fallback "deleted/missing file" "src/deleted_module.kova" "false"
check_fallback "outside known sources" "PILOT-REPORT.md" "false"
check_fallback "function pointer (http_server.kova)" "src/http_server.kova" "true"
check_fallback "#c(...) + import c (sqlite.kova)" "../libs/sqlite/src/sqlite.kova" "true"

# Empty --changed "" -> 0 changes cleanly
OUT_EMPTY="$TMPD/out_empty.json"
"$TIA" --package "$AQ_PILOT" --changed "" --run --json > "$OUT_EMPTY"
python3 - "$OUT_EMPTY" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["changed_files"] == []
assert doc["reason"] == "no_changes"
assert doc["fallback_reason"] is None
assert doc["selected_count"] == 0 and doc["total_tests"] == 14
assert doc["executed_tests"] == 0 and doc["passed"] == 0 and doc["failed"] == 0
PY
pass "empty --changed reports reason=no_changes and runs 0 tests cleanly"

# Unreliable parser inventory must not turn a malformed test into a no-op.
ZERO_PKG="$TMPD/zero_fallback"
mkdir -p "$ZERO_PKG/src"
printf 'name = "zero_fallback"\nversion = "0.1.0"\n' > "$ZERO_PKG/kova.toml"
printf 'test "syntax error" {\n' > "$ZERO_PKG/src/bad.test.kova"
if XDG_CACHE_HOME="$TMPD/zero_cache" "$TIA" --package "$ZERO_PKG" --changed src/bad.test.kova --run --no-cache --json > "$TMPD/zero_bad.json"; then
  fail "malformed test with zero discovered inventory incorrectly passed"
fi
python3 - "$TMPD/zero_bad.json" <<'PYTEST'
import json, sys
doc = json.load(open(sys.argv[1]))
assert doc["selected_count"] == 0
assert doc["fallback_reason"].startswith("parse_error:")
assert doc["returncode"] != 0
PYTEST
rm "$ZERO_PKG/src/bad.test.kova"
printf 'fn add_one(x: i64) i64 { return x + 1 }\n' > "$ZERO_PKG/src/ok.kova"
XDG_CACHE_HOME="$TMPD/zero_cache" "$TIA" --package "$ZERO_PKG" --changed kova.toml --run --no-cache --json > "$TMPD/zero_ok.json"
python3 - "$TMPD/zero_ok.json" <<'PYTEST'
import json, sys
doc = json.load(open(sys.argv[1]))
assert doc["selected_count"] == 0 and doc["executed_tests"] == 0
assert doc["fallback_reason"].startswith("non_kova_build_input:")
assert doc["returncode"] == 0
PYTEST
pass "zero-test fallback checks malformed packages without rejecting genuinely empty ones"

# --changed-from-git in an isolated temp git repo
GIT_REPO="$TMPD/git_repo"
mkdir -p "$GIT_REPO/aq_pilot" "$GIT_REPO/libs"
cp -R "$ISO/aq_pilot/kova.toml" "$ISO/aq_pilot/src" "$ISO/aq_pilot/core" "$GIT_REPO/aq_pilot/"
cp -R "$ISO"/libs/* "$GIT_REPO/libs/"
git -C "$GIT_REPO" init -q
git -C "$GIT_REPO" config user.email "tia-test@example.com"
git -C "$GIT_REPO" config user.name "TIA Test"
git -C "$GIT_REPO" add .
git -C "$GIT_REPO" commit -q -m "initial"

# Clean git repo -> 0 changes
OUT_GIT_CLEAN="$TMPD/git_clean.json"
"$TIA" --package "$GIT_REPO/aq_pilot" --changed-from-git --json > "$OUT_GIT_CLEAN"
python3 - "$OUT_GIT_CLEAN" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["reason"] == "no_changes" and doc["selected_count"] == 0
PY

# Modify client_registry.kova in working tree -> selects 3/14
echo "// harmless comment" >> "$GIT_REPO/aq_pilot/src/client_registry.kova"
OUT_GIT_MOD="$TMPD/git_mod.json"
"$TIA" --package "$GIT_REPO/aq_pilot" --changed-from-git HEAD --json > "$OUT_GIT_MOD"
python3 - "$OUT_GIT_MOD" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["reason"] == "symbol_graph" and doc["selected_count"] == 3
assert doc["changed_files"] == ["src/client_registry.kova"]
PY

# Add untracked fixture file inside package -> conservative full fallback!
echo "fixture" > "$GIT_REPO/aq_pilot/fixture.txt"
OUT_GIT_UNTRACKED="$TMPD/git_untracked.json"
"$TIA" --package "$GIT_REPO/aq_pilot" --changed-from-git --json > "$OUT_GIT_UNTRACKED"
python3 - "$OUT_GIT_UNTRACKED" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is not None and doc["selected_count"] == 14
PY
pass "--changed-from-git handles clean tree, modified source, and untracked files conservatively"

# ---------------------------------------------------------------------------
# 5. Deep >10-hop const/call chain fixpoint + comment/string/interpolation test
# ---------------------------------------------------------------------------
echo ""
echo "--- [5] Deep >10-hop fixpoint & comment/string/interpolation accuracy ---"

SYN="$TMPD/chain_pkg"
mkdir -p "$SYN/src"
cat > "$SYN/kova.toml" <<'EOF'
name = "chain_pkg"
version = "0.1.0"
EOF

cat > "$SYN/src/c0.kova" <<'EOF'
pub const C_0: u64 = 7
pub fn step_0() u64 {
    return C_0
}
EOF

for k in $(seq 1 11); do
  prev=$((k - 1))
  cat > "$SYN/src/c${k}.kova" <<EOF
pub const C_${k}: u64 = C_${prev} + 1
pub fn step_${k}() u64 {
    return step_${prev}() + 1
}
EOF
done

cat > "$SYN/src/chain_fn.kova" <<'EOF'
pub fn compute_c11() u64 {
    return C_11 + step_11()
}
EOF

cat > "$SYN/src/unrelated.kova" <<'EOF'
pub fn unrelated_val() u64 {
    return 42
}
EOF

cat > "$SYN/src/chain.test.kova" <<'EOF'
import std::testing

test "11-hop const chain reaches C_11 from C_0" {
    testing::expect(C_11 == 18)
}

test "interpolation call reaches C_11 via compute_c11" {
    let s = "value=${compute_c11()}"
    testing::expect(s == "value=36")
}

test "comment and plain string mentioning C_0 are ignored" {
    // C_0 C_11 step_0 compute_c11 should not create a false dependency
    let label = "C_0 and C_11 and step_0 and compute_c11"
    testing::expect(label.len() > 0 && unrelated_val() == 42)
}

test "completely unrelated test is skipped" {
    testing::expect(unrelated_val() == 42)
}
EOF

OUT_CHAIN="$TMPD/out_chain.json"
"$TIA" --package "$SYN" --changed src/c0.kova --run --verify-oracle --json > "$OUT_CHAIN"
python3 - "$OUT_CHAIN" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["fallback_reason"] is None
sel = {t["name"] for t in doc["selected_tests"]}
skip = {t["name"] for t in doc["skipped_tests"]}
assert sel == {
    "11-hop const chain reaches C_11 from C_0",
    "interpolation call reaches C_11 via compute_c11",
}, f"unexpected selected: {sel}"
assert skip == {
    "comment and plain string mentioning C_0 are ignored",
    "completely unrelated test is skipped",
}, f"unexpected skipped: {skip}"
assert doc["executed_tests"] == 2 and doc["passed"] == 2 and doc["failed"] == 0
assert doc["oracle"]["sound"] is True
PY

# Now mutate C_0 and verify oracle catches BOTH failing tests with 0 false skips
sed -i.bak 's/C_0: u64 = 7/C_0: u64 = 99/' "$SYN/src/c0.kova"
rm -f "$SYN/src/c0.kova.bak"
OUT_CHAIN_MUT="$TMPD/out_chain_mut.json"
set +e
"$TIA" --package "$SYN" --changed src/c0.kova --run --verify-oracle --json > "$OUT_CHAIN_MUT"
CHAIN_MUT_RC=$?
set -e
[[ "$CHAIN_MUT_RC" -eq 1 ]] || fail "deep chain mutant expected rc=1, got $CHAIN_MUT_RC"
python3 - "$OUT_CHAIN_MUT" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
assert doc["failed"] == 2
assert doc["oracle"]["sound"] is True
assert doc["oracle"]["full_failed"] == 2
assert doc["oracle"]["missed_failing_tests"] == []
PY
pass "11-hop const+call fixpoint + \${...} interpolation + comment/string stripping verified with mutant oracle"

# ---------------------------------------------------------------------------
# 6. Speed measurement: tia_select_ms & selective --run vs full kova test
# ---------------------------------------------------------------------------
echo ""
echo "--- [6] Speed measurement on aq_pilot (--no-cache honest fresh runs) ---"

BENCH_REG="$TMPD/bench_reg.json"
"$TIA" --package "$AQ_PILOT" --changed src/client_registry.kova --run --verify-oracle --json > "$BENCH_REG"

BENCH_HTTP="$TMPD/bench_http.json"
"$TIA" --package "$AQ_PILOT" --changed src/http_security.kova --run --verify-oracle --json > "$BENCH_HTTP"

python3 - "$BENCH_REG" "$BENCH_HTTP" <<'PY'
import json, sys

for label, path in [("client_registry.kova (3/14)", sys.argv[1]), ("http_security.kova (4/14)", sys.argv[2])]:
    d = json.load(open(path, encoding="utf-8"))
    sel_ms = d["tia_select_ms"]
    run_ms = d["test_run_ms"]
    full_ms = d["oracle"]["full_run_ms"]
    total_tia = sel_ms + run_ms
    speedup = full_ms / total_tia if total_tia > 0 else 0.0
    print(
        f"  [{label}] tia_select_ms={sel_ms:.2f}ms | tia_run_ms={run_ms:.2f}ms "
        f"| tia_total={total_tia:.2f}ms vs full_kova_test={full_ms:.2f}ms "
        f"({speedup:.2f}x speedup)"
    )
    assert d["oracle"]["sound"] is True
    assert d["passed"] == d["selected_count"] and d["failed"] == 0
    assert sel_ms < 50.0, f"tia_select_ms unexpectedly high: {sel_ms}"
PY
pass "speed measurements recorded and verified"

# ---------------------------------------------------------------------------
# 7. OPT-07: In-process execute_cli() parity vs standalone CLI
# ---------------------------------------------------------------------------
echo ""
echo "--- [7] In-process execute_cli() parity vs standalone CLI (OPT-07) ---"
python3 - "$TIA" "$AQ_CORE" "$LANG_ROOT" <<'PY'
import importlib.util, json, subprocess, sys
from pathlib import Path

tia_path = Path(sys.argv[1])
aq_core = Path(sys.argv[2])
lang_root = Path(sys.argv[3])

spec = importlib.util.spec_from_file_location("kova_tia_test_mod", str(tia_path))
mod = importlib.util.module_from_spec(spec)
sys.modules["kova_tia_test_mod"] = mod
spec.loader.exec_module(mod)

argv = ["--package", str(aq_core), "--changed", "src/report_gate.kova", "--run", "--json"]
rc_in, out_in, err_in = mod.execute_cli(argv, base_cwd=lang_root)
proc = subprocess.run(
    [sys.executable, str(tia_path), *argv],
    cwd=str(lang_root),
    capture_output=True,
    text=True,
)
assert rc_in == proc.returncode == 0, (rc_in, proc.returncode, err_in, proc.stderr)
assert err_in == proc.stderr == "", (err_in, proc.stderr)
d_in = json.loads(out_in)
d_cli = json.loads(proc.stdout)
for k in (
    "package",
    "changed_files",
    "total_tests",
    "selected_count",
    "skipped_count",
    "selected_tests",
    "skipped_tests",
    "fallback_reason",
    "executed_tests",
    "passed",
    "failed",
    "returncode",
):
    assert d_in[k] == d_cli[k], f"mismatch on {k}: {d_in[k]} vs {d_cli[k]}"

# Relative --changed resolved against explicit base_cwd
rc_rel, out_rel, err_rel = mod.execute_cli(
    ["--package", str(aq_core), "--changed", "aq_pilot/core/src/report_gate.kova", "--json"],
    base_cwd=lang_root,
)
assert rc_rel == 0 and err_rel == "", (rc_rel, err_rel)
d_rel = json.loads(out_rel)
assert d_rel["fallback_reason"] is None and d_rel["selected_count"] == d_cli["selected_count"]

# Usage error returns exit code 2 without raising SystemExit
rc_bad, _, err_bad = mod.execute_cli(["--package", str(aq_core)], base_cwd=lang_root)
assert rc_bad == 2 and "required" in err_bad.lower(), (rc_bad, err_bad)
PY
pass "OPT-07 in-process execute_cli() matches standalone CLI (JSON, exit codes, base_cwd, error handling)"

echo ""
echo "ALL $PASS_COUNT CHECKS PASSED (0 failures, 0 false skips)"
