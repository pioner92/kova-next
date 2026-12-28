#!/usr/bin/env bash
# Regression & end-to-end test suite for scripts/lang-gate.sh:
#   1. --dry-run on --fast, --pr, and --deep (human and --json)
#   2. --fast with --changed and --with-proof on aq_pilot/core
#   3. --pr on aq_pilot/core with --json schema & validity verification
#   4. --deep on rust_bridge/kova_ffi with --audit-fn aq_bridge_dot_u32_simd --audit-fn aq_bridge_may_report
#   5. Negative control: buggy Kova contract -> strict fail-closed non-zero exit (human & --json)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LANG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
GATE="$SCRIPT_DIR/lang-gate.sh"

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
echo "PASS [1/5]: --dry-run verified for --fast, --pr, and --deep"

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
echo "PASS [2/5]: --fast (0 ms SMT default + --changed + --with-proof) passed"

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
echo "PASS [3/5]: --pr on aq_pilot/core passed with valid JSON"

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
echo "PASS [4/5]: --deep on rust_bridge/kova_ffi passed (cert + kova_proved + m3_prof audit + Quint)"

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
  echo "FAIL [5/5]: expected non-zero exit for buggy Kova contract, got 0!" >&2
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
echo "PASS [5/5]: negative control failed closed with rc=${NEG_RC} (REFUTED detected, JSON valid)"

echo "=== ALL 5 lang-gate.sh TESTS PASSED ==="
