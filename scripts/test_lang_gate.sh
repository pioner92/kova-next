#!/usr/bin/env bash
# Regression & end-to-end test suite for scripts/lang-gate.sh:
#   1. --dry-run on --fast, --pr, and --deep (human and --json)
#   2. --fast with --changed and --with-proof on aq_pilot/core
#   3. --pr on aq_pilot/core with --json schema & validity verification
#   4. --deep on rust_bridge/kova_ffi with --audit-fn aq_bridge_dot_u32_simd --audit-fn aq_bridge_may_report
#   5. Negative control: buggy Kova contract -> strict fail-closed non-zero exit (human & --json)
#   6. --fail-at-end: 2 failing checks BOTH reported in a single pass (plus --fail-fast check)
#   7. --evidence-out=<tmp.json> validated by scripts/evidence_v1.py validate (clean git repo + live repo)
#   8. --assurance tier: missing scripts fail closed as infrastructure_error + unified pass with valid evidence
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LANG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
GATE="$SCRIPT_DIR/lang-gate.sh"
EVIDENCE_PY="$SCRIPT_DIR/evidence_v1.py"

if [[ ! -x "$GATE" ]]; then
  echo "ERROR: $GATE is not executable" >&2
  exit 1
fi

TMPD="$(mktemp -d "${TMPDIR:-/tmp}/test-lang-gate.XXXXXX")"
trap 'rm -rf "$TMPD"' EXIT

echo "=== 1. Testing --dry-run (fast / pr / deep, human & JSON) ==="
"$GATE" --fast --package aq_pilot/core --changed src/report_gate.kova --with-proof --dry-run > "$TMPD/dry_fast.out"
grep -Fq "kova-tia.py" "$TMPD/dry_fast.out"
grep -Fq "kprove" "$TMPD/dry_fast.out"

"$GATE" --pr --package aq_pilot/core --dry-run --json > "$TMPD/dry_pr.json"
python3 - "$TMPD/dry_pr.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["tier"] == "pr"
assert d["dry_run"] is True
assert d["ok"] is True
assert d["exit_code"] == 0
names = [s["name"] for s in d["steps"]]
assert names == ["kova_test_sanitize", "kprove_pr", "quint_manifest"], names
PY

"$GATE" --deep --package rust_bridge/kova_ffi \
  --audit-fn aq_bridge_dot_u32_simd --audit-fn aq_bridge_may_report \
  --dry-run --json > "$TMPD/dry_deep.json"
python3 - "$TMPD/dry_deep.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["tier"] == "deep"
assert d["dry_run"] is True
assert d["ok"] is True
names = [s["name"] for s in d["steps"]]
assert names == [
    "kova_test_sanitize",
    "kova_test_release",
    "kprove_cert_both",
    "kova_proved_release",
    "m3_prof_audit",
    "quint_manifest",
], names
PY
echo "PASS [1/8]: --dry-run verified for --fast, --pr, and --deep"

echo "=== 2. Testing --fast with --changed and --with-proof on aq_pilot/core ==="
"$GATE" --fast --package aq_pilot/core --changed src/report_gate.kova --json > "$TMPD/fast_no_proof.json"
python3 - "$TMPD/fast_no_proof.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["ok"] is True and d["exit_code"] == 0
names = [s["name"] for s in d["steps"]]
assert names == ["kova_test_fast"], f"expected 0 SMT steps in default --fast, got {names}"
assert all(s["rc"] == 0 for s in d["steps"])
PY

"$GATE" --fast --package aq_pilot/core --changed src/report_gate.kova --with-proof --json > "$TMPD/fast_with_proof.json"
python3 - "$TMPD/fast_with_proof.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["ok"] is True and d["exit_code"] == 0
names = [s["name"] for s in d["steps"]]
assert names == ["kova_test_fast", "kprove_warm"], names
assert any("--affected=" in tok for tok in d["steps"][1]["cmd"]), d["steps"][1]["cmd"]
PY
echo "PASS [2/8]: --fast (0 ms SMT default + --changed + --with-proof) passed"

echo "=== 3. Testing --pr on aq_pilot/core with --json validity ==="
"$GATE" --pr --package aq_pilot/core --json > "$TMPD/pr_core.json"
python3 - "$TMPD/pr_core.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["tier"] == "pr"
assert d["dry_run"] is False
assert d["ok"] is True
assert d["exit_code"] == 0
assert d["total_elapsed_ms"] > 0
names = [s["name"] for s in d["steps"]]
assert names == ["kova_test_sanitize", "kprove_pr", "quint_manifest"], names
for s in d["steps"]:
    assert s["status"] == "pass" and s["rc"] == 0, s
assert "smt_proved=" in d["steps"][1]["stdout"]
PY
echo "PASS [3/8]: --pr on aq_pilot/core passed with valid JSON"

echo "=== 4. Testing --deep on rust_bridge/kova_ffi with --audit-fn ==="
CERT_OUT="$TMPD/aq_bridge_deep.kproof"
"$GATE" --deep --package rust_bridge/kova_ffi \
  --cert-out "$CERT_OUT" \
  --audit-fn aq_bridge_dot_u32_simd \
  --audit-fn aq_bridge_may_report \
  --json > "$TMPD/deep_ffi.json"
[[ -s "$CERT_OUT" ]]
python3 - "$TMPD/deep_ffi.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["tier"] == "deep"
assert d["ok"] is True and d["exit_code"] == 0
names = [s["name"] for s in d["steps"]]
assert names == [
    "kova_test_sanitize",
    "kova_test_release",
    "kprove_cert_both",
    "kova_proved_release",
    "m3_prof_audit",
    "quint_manifest",
], names
for s in d["steps"]:
    assert s["status"] == "pass" and s["rc"] == 0, s
proved_step = d["steps"][3]
assert "verified cert" in proved_step["stderr"], proved_step["stderr"]
audit_step = d["steps"][4]
assert "aq_bridge_dot_u32_simd" in audit_step["stdout"], audit_step["stdout"]
assert "aq_bridge_may_report" in audit_step["stdout"], audit_step["stdout"]
PY
echo "PASS [4/8]: --deep on rust_bridge/kova_ffi passed (cert + kova_proved + m3_prof audit + Quint)"

echo "=== 5. Negative control: buggy Kova contract MUST fail closed (non-zero exit) ==="
BUG_PKG="$TMPD/buggy_pkg"
mkdir -p "$BUG_PKG/src"
cat > "$BUG_PKG/kova.toml" <<'EOF'
name = "buggy_pkg"
version = "0.1.0"
EOF
cat > "$BUG_PKG/src/bug.kova" <<'EOF'
//@ requires x < 1000
//@ ensures result == x + 1
pub fn broken_inc(x: u32) u32 {
    return x
}
EOF
cat > "$BUG_PKG/src/bug.test.kova" <<'EOF'
import std::testing

test "runtime check passes so kprove catches the broken contract" {
    testing::expect(broken_inc(5) == 5)
}
EOF

set +e
"$GATE" --pr --no-quint --package "$BUG_PKG" --json > "$TMPD/neg_pr.json"
NEG_RC=$?
set -e
if [[ "$NEG_RC" -eq 0 ]]; then
  echo "FAIL [5/8]: expected non-zero exit for buggy Kova contract, got 0!" >&2
  cat "$TMPD/neg_pr.json" >&2
  exit 1
fi
python3 - "$TMPD/neg_pr.json" "$NEG_RC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
rc = int(sys.argv[2])
assert d["ok"] is False
assert d["exit_code"] == rc and rc != 0
assert d["steps"][0]["name"] == "kova_test_sanitize" and d["steps"][0]["rc"] == 0
assert d["steps"][1]["name"] == "kprove_pr" and d["steps"][1]["status"] == "fail" and d["steps"][1]["rc"] != 0
assert "REFUTED" in d["steps"][1]["stdout"], d["steps"][1]["stdout"]
PY
echo "PASS [5/8]: negative control failed closed with rc=${NEG_RC} (REFUTED detected, JSON valid)"

echo "=== 6. Testing --fail-at-end (2 failing checks BOTH reported in one pass) ==="
DOUBLE_FAIL_PKG="$TMPD/double_fail_pkg"
mkdir -p "$DOUBLE_FAIL_PKG/src"
cat > "$DOUBLE_FAIL_PKG/kova.toml" <<'EOF'
name = "double_fail_pkg"
version = "0.1.0"
EOF
cat > "$DOUBLE_FAIL_PKG/src/bug2.kova" <<'EOF'
//@ requires x < 1000
//@ ensures result == x + 1
pub fn broken_inc2(x: u32) u32 {
    return x
}
EOF
cat > "$DOUBLE_FAIL_PKG/src/bug2.test.kova" <<'EOF'
import std::testing

test "intentionally failing runtime test so both test and kprove fail" {
    testing::expect(broken_inc2(5) == 6)
}
EOF

set +e
"$GATE" --pr --no-quint --fail-at-end --package "$DOUBLE_FAIL_PKG" --json > "$TMPD/double_fail.json"
DF_RC=$?
set -e
if [[ "$DF_RC" -eq 0 ]]; then
  echo "FAIL [6/8]: expected non-zero exit when both test and kprove fail!" >&2
  exit 1
fi
python3 - "$TMPD/double_fail.json" "$DF_RC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
rc = int(sys.argv[2])
assert d["ok"] is False
assert d["exit_code"] == rc and rc != 0
assert d["fail_at_end"] is True
assert len(d["steps"]) == 2, f"expected both failing steps to run, got {d['steps']}"
assert d["steps"][0]["name"] == "kova_test_sanitize" and d["steps"][0]["status"] == "fail"
assert d["steps"][1]["name"] == "kprove_pr" and d["steps"][1]["status"] == "fail"
assert "REFUTED" in d["steps"][1]["stdout"], d["steps"][1]["stdout"]
assert d["failed_steps"] == ["kova_test_sanitize", "kprove_pr"], d["failed_steps"]
PY

# Verify --fail-fast aborts after the first failure.
set +e
"$GATE" --pr --no-quint --fail-fast --package "$DOUBLE_FAIL_PKG" --json > "$TMPD/fail_fast.json"
FF_RC=$?
set -e
if [[ "$FF_RC" -eq 0 ]]; then
  echo "FAIL [6/8]: expected non-zero exit with --fail-fast!" >&2
  exit 1
fi
python3 - "$TMPD/fail_fast.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["ok"] is False
assert d["fail_at_end"] is False
assert len(d["steps"]) == 1 and d["steps"][0]["name"] == "kova_test_sanitize"
PY
echo "PASS [6/8]: --fail-at-end collected both failures in one pass (and --fail-fast stopped at 1)"

echo "=== 7. Testing --evidence-out=<tmp.json> validated by evidence_v1.py validate ==="
CLEAN_PKG="$TMPD/clean_git_pkg"
mkdir -p "$CLEAN_PKG/src"
cat > "$CLEAN_PKG/kova.toml" <<'EOF'
name = "clean_git_pkg"
version = "0.1.0"
EOF
cat > "$CLEAN_PKG/src/ok.kova" <<'EOF'
//@ requires x < 1000
//@ ensures result == x + 1
pub fn good_inc(x: u32) u32 {
    return x + 1
}
EOF
cat > "$CLEAN_PKG/src/ok.test.kova" <<'EOF'
import std::testing

test "good_inc adds one" {
    testing::expect(good_inc(5) == 6)
}
EOF
git -C "$CLEAN_PKG" init -q
git -C "$CLEAN_PKG" config user.name "Test Runner"
git -C "$CLEAN_PKG" config user.email "test@example.invalid"
git -C "$CLEAN_PKG" add .
git -C "$CLEAN_PKG" commit -q -m "initial clean package"
CLEAN_SHA="$(git -C "$CLEAN_PKG" rev-parse HEAD)"

CLEAN_EV="$TMPD/clean_pr_evidence.json"
"$GATE" --pr --no-quint --package "$CLEAN_PKG" --evidence-out="$CLEAN_EV" --require-clean --json > "$TMPD/clean_pr_out.json"
python3 "$EVIDENCE_PY" validate "$CLEAN_EV" --expected-sha "$CLEAN_SHA" > "$TMPD/clean_ev_val.out"
grep -Fq "EVIDENCE VALID" "$TMPD/clean_ev_val.out"
python3 - "$CLEAN_EV" "$CLEAN_SHA" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1]))
sha = sys.argv[2]
assert ev["schema"] == "kova-evidence-v1"
assert ev["mode"] == "pr"
assert ev["git_sha"] == sha
assert ev["dirty"] is False
assert ev["overall_status"] == "pass"
assert ev["required_checks"] == ["kova_test_sanitize", "kprove_pr"]
assert "kova" in ev["tool_versions"] and "kova" in ev["tool_digests"]
assert "kprove" in ev["tool_versions"] and "kprove" in ev["tool_digests"]
assert ev["checks"][0]["expected_cases"] == 1 and ev["checks"][0]["actual_cases"] == 1
assert ev["checks"][1]["expected_cases"] == 1 and ev["checks"][1]["actual_cases"] == 1
PY

# Also emit and validate --fast evidence on live aq_pilot/core.
LANG_SHA="$(git -C "$LANG_ROOT" rev-parse HEAD)"
LIVE_EV="$TMPD/live_fast_evidence.json"
"$GATE" --fast --package aq_pilot/core --evidence-out="$LIVE_EV" > "$TMPD/live_fast.out"
python3 "$EVIDENCE_PY" validate "$LIVE_EV" --expected-sha "$LANG_SHA" --allow-dirty > "$TMPD/live_ev_val.out"
grep -Fq "EVIDENCE VALID" "$TMPD/live_ev_val.out"
python3 - "$LIVE_EV" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1]))
assert ev["schema"] == "kova-evidence-v1"
assert ev["mode"] == "fast"
assert ev["overall_status"] == "pass"
assert ev["required_checks"] == ["kova_test_fast"]
assert ev["checks"][0]["expected_cases"] >= 60
assert ev["checks"][0]["actual_cases"] == ev["checks"][0]["expected_cases"]
PY
echo "PASS [7/8]: --evidence-out validated by evidence_v1.py validate (clean repo + live repo)"

echo "=== 8. Testing --assurance tier (missing checks -> infrastructure_error + full pass) ==="
STUBS="$TMPD/assurance_stubs"
mkdir -p "$STUBS"
cat > "$STUBS/pass_oracle.py" <<'EOF'
import json
print("EVIDENCE_CHECK_JSON:" + json.dumps({
    "expected_cases": 12,
    "actual_cases": 12,
    "raw_samples": [1.5, 2.5, 3.5],
    "summary": {"count": 3, "min": 1.5, "median": 2.5, "max": 3.5},
}))
EOF
cat > "$STUBS/pass_abi.py" <<'EOF'
print("expected_cases=4 actual_cases=4")
EOF
cat > "$STUBS/pass_matrix.sh" <<'EOF'
#!/usr/bin/env bash
echo "expected_cases=6 actual_cases=6"
EOF
cat > "$STUBS/fail_matrix.sh" <<'EOF'
#!/usr/bin/env bash
echo "warm/cold mismatch detected" >&2
exit 1
EOF
cat > "$STUBS/pass_quint_replay.py" <<'EOF'
print("expected_cases=3 actual_cases=3")
EOF
cat > "$STUBS/pass_domain.py" <<'EOF'
print("expected_cases=8 actual_cases=8")
EOF
chmod +x "$STUBS/pass_matrix.sh" "$STUBS/fail_matrix.sh"

# 8a. Mixed run: 2 passing + 1 failing + 2 missing -> all 5 reported, missing marked infrastructure_error.
MIXED_EV="$TMPD/assurance_mixed.json"
set +e
ASSURANCE_NUMERIC_ORACLE="$STUBS/pass_oracle.py" \
CHECK_ABI_MANIFEST="$STUBS/pass_abi.py" \
WARM_COLD_MATRIX_TEST="$STUBS/fail_matrix.sh" \
QUINT_REPLAY_TEST="$STUBS/does_not_exist_replay.py" \
DOMAIN_PROPERTY_TEST="$STUBS/does_not_exist_domain.py" \
  "$GATE" --assurance --package "$CLEAN_PKG" --evidence-out="$MIXED_EV" --json > "$TMPD/assurance_mixed_out.json"
MIXED_RC=$?
set -e
if [[ "$MIXED_RC" -eq 0 ]]; then
  echo "FAIL [8/8]: --assurance MUST fail closed when checks fail or are missing!" >&2
  exit 1
fi
python3 - "$MIXED_EV" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1]))
assert ev["schema"] == "kova-evidence-v1"
assert ev["mode"] == "assurance"
assert ev["overall_status"] == "fail"
by_id = {c["id"]: c for c in ev["checks"]}
assert set(ev["required_checks"]) == {
    "assurance_numeric_oracle",
    "abi_manifest",
    "warm_cold_matrix",
    "quint_replay",
    "domain_property",
}
assert by_id["assurance_numeric_oracle"]["status"] == "pass"
assert by_id["abi_manifest"]["status"] == "pass"
assert by_id["warm_cold_matrix"]["status"] == "fail"
assert by_id["quint_replay"]["status"] == "infrastructure_error"
assert by_id["quint_replay"]["binary_sha256"] is None
assert by_id["domain_property"]["status"] == "infrastructure_error"
assert by_id["domain_property"]["binary_sha256"] is None
PY
set +e
python3 "$EVIDENCE_PY" validate "$MIXED_EV" --expected-sha "$CLEAN_SHA" >/dev/null 2>&1
VAL_MIXED_RC=$?
set -e
if [[ "$VAL_MIXED_RC" -eq 0 ]]; then
  echo "FAIL [8/8]: evidence_v1.py validate MUST reject failing/missing assurance evidence!" >&2
  exit 1
fi

# 8b. Full passing assurance run against clean git repo -> validates cleanly without --allow-dirty!
PASS_EV="$TMPD/assurance_pass.json"
ASSURANCE_NUMERIC_ORACLE="$STUBS/pass_oracle.py" \
CHECK_ABI_MANIFEST="$STUBS/pass_abi.py" \
WARM_COLD_MATRIX_TEST="$STUBS/pass_matrix.sh" \
QUINT_REPLAY_TEST="$STUBS/pass_quint_replay.py" \
DOMAIN_PROPERTY_TEST="$STUBS/pass_domain.py" \
  "$GATE" --assurance --package "$CLEAN_PKG" --evidence-out="$PASS_EV" --require-clean > "$TMPD/assurance_pass.out"
python3 "$EVIDENCE_PY" validate "$PASS_EV" --expected-sha "$CLEAN_SHA" > "$TMPD/assurance_pass_val.out"
grep -Fq "EVIDENCE VALID" "$TMPD/assurance_pass_val.out"
echo "PASS [8/8]: --assurance tier verified (missing->infrastructure_error + full passing unified evidence)"

echo "=== 9. Testing OPT-07 (external KOVA_TIA override + in-process parity) and OPT-11 (honest timing + lazy fast plan) ==="
# 9a. External KOVA_TIA override MUST execute via subprocess (never bypassed by in-process import).
CUSTOM_TIA="$TMPD/custom_tia_override.py"
CUSTOM_TIA_MARKER="$TMPD/custom_tia_called.txt"
cat > "$CUSTOM_TIA" <<EOF
#!/usr/bin/env python3
import pathlib, sys
pathlib.Path("${CUSTOM_TIA_MARKER}").write_text(" ".join(sys.argv[1:]) + "\\n", encoding="utf-8")
print("kova-tia package=aq_core changed=1 selected=1/1 skipped=0 reason=override tia_select_ms=0.100")
print("  run: executed=1 passed=1 failed=0 cached=1 test_run_ms=0.100")
EOF
chmod +x "$CUSTOM_TIA"
KOVA_TIA="$CUSTOM_TIA" "$GATE" --fast --package aq_pilot/core --changed src/report_gate.kova --json > "$TMPD/opt07_override.json"
[[ -f "$CUSTOM_TIA_MARKER" ]]
python3 - "$TMPD/opt07_override.json" "$CUSTOM_TIA_MARKER" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
marker = open(sys.argv[2]).read()
assert d["ok"] is True and d["exit_code"] == 0
assert "--run" in marker and "src/report_gate.kova" in marker, marker
assert "reason=override" in d["steps"][0]["stdout"], d["steps"][0]["stdout"]
assert d["total_elapsed_ms"] >= d["steps_elapsed_ms"] >= 0.0
assert d["planning_elapsed_ms"] >= 0.0
PY

# 9b. Default in-process TIA + OPT-11 lazy fast planning (no git subprocess in lang-gate planning when --with-proof is off).
FAKE_BIN="$TMPD/opt11_fake_bin"
mkdir -p "$FAKE_BIN"
GIT_CALLED="$TMPD/opt11_git_called.log"
REAL_GIT="$(command -v git)"
cat > "$FAKE_BIN/git" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GIT_CALLED"
exec "$REAL_GIT" "\$@"
EOF
chmod +x "$FAKE_BIN/git"
: > "$GIT_CALLED"
PATH="$FAKE_BIN:$PATH" "$GATE" --fast --package aq_pilot/core --changed src/report_gate.kova --json > "$TMPD/opt11_fast.json"
python3 - "$TMPD/opt11_fast.json" "$GIT_CALLED" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
git_log = open(sys.argv[2]).read().strip()
assert d["ok"] is True and d["exit_code"] == 0
assert git_log == "", f"expected 0 git calls in --fast --changed without --with-proof, got:\n{git_log}"
assert d["total_elapsed_ms"] >= d["steps_elapsed_ms"] > 0.0
assert d["planning_elapsed_ms"] >= 0.0
assert "selected=3/62" in d["steps"][0]["stdout"], d["steps"][0]["stdout"]
PY
echo "PASS [9/9]: OPT-07 (in-process TIA + KOVA_TIA override) & OPT-11 (lazy fast plan + honest timing) passed"

echo "=== ALL 9 lang-gate.sh TESTS PASSED ==="
