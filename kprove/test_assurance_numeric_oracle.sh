#!/usr/bin/env bash
# Assurance Layer Pillar 2 Wrapper & Negative-Control Self-Test Suite:
#   1. Runs `assurance_numeric_oracle.py` on current HEAD with `--json` + `--evidence-out`
#      and strictly validates the `kova-evidence-v1` JSON schema, counts, and PASS verdict.
#   2. Negative control A (end-to-end faulty kprove shim, zero oracle flags): intercepts
#      `r1_01_bad_gt_implies_finite` and rewrites its status to `proved`; asserts the oracle
#      exits non-zero, marks `overall_status=FAIL`, and flags `soundness_false_proof=true`.
#   3. Negative control B (`--inject-mismatch=native`): perturbs a single expected bit in
#      the native Kova differential harness; asserts the oracle exits non-zero and fails
#      closed on `native_kova_vs_oracle`.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT/.." && pwd)"
ORACLE="$ROOT/assurance_numeric_oracle.py"
EVIDENCE_VALIDATOR="$LANG_ROOT/scripts/evidence_v1.py"
KPROVE="${KPROVE_BIN:-${KPROVE:-$ROOT/kova-out/release/kprove}}"
KOVA="${KOVA_BIN:-$(command -v kova || true)}"
SEED="${SEED:-20261229}"

if [[ ! -f "$ORACLE" ]]; then
  echo "ERROR: oracle script not found at $ORACLE" >&2
  exit 1
fi
if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found or not executable at $KPROVE" >&2
  exit 1
fi
if [[ ! -x "$KOVA" ]]; then
  echo "ERROR: kova binary not found or not executable at $KOVA" >&2
  exit 1
fi
if [[ ! -f "$EVIDENCE_VALIDATOR" ]]; then
  echo "ERROR: canonical Evidence validator missing at $EVIDENCE_VALIDATOR" >&2
  exit 1
fi
# Retain the same tool identities when the child creates private fixture cwd.
KPROVE="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' "$KPROVE")"
KOVA="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' "$KOVA")"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/kprove_assurance_p2_XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

pass=0
fail=0

ok() {
  echo "PASS [$1] $2"
  pass=$((pass + 1))
}

bad() {
  echo "FAIL [$1]: $2" >&2
  fail=$((fail + 1))
}

# ==============================================================================
# 1. Positive Verification: Current HEAD Three-Way Numeric Conformance
# ==============================================================================
HEAD_EVIDENCE="$WORK/head_evidence.json"
HEAD_STDOUT="$WORK/head_stdout.json"

set +e
python3 "$ORACLE" \
  --kova="$KOVA" \
  --kprove="$KPROVE" \
  --seed="$SEED" \
  --json \
  --evidence-out="$HEAD_EVIDENCE" > "$HEAD_STDOUT"
HEAD_RC=$?
set -e

if [[ "$HEAD_RC" -eq 0 ]] && python3 - "$HEAD_STDOUT" "$HEAD_EVIDENCE" "$SEED" "$KOVA" "$KPROVE" <<'PY'
import hashlib, json, pathlib, sys

stdout_raw = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
file_raw = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
want_seed = int(sys.argv[3])

assert stdout_raw == file_raw, "stdout JSON does not match --evidence-out file"
ev = json.loads(file_raw)

assert ev["schema"] == "kova-evidence-v1", ev.get("schema")
assert ev["mode"] == "assurance", ev.get("mode")
assert ev["pillar"] == "assurance-pillar-2-numeric-differential-oracle", ev.get("pillar")
assert isinstance(ev["git_sha"], str) and len(ev["git_sha"]) == 40, ev.get("git_sha")
assert isinstance(ev["dirty"], bool), ev.get("dirty")
assert isinstance(ev["source_digest"], str) and len(ev["source_digest"]) == 64
assert isinstance(ev["target"], str) and len(ev["target"]) > 0
assert isinstance(ev["tool_versions"], dict) and "kova" in ev["tool_versions"] and "kprove" in ev["tool_versions"]
assert isinstance(ev["tool_digests"], dict) and "kova" in ev["tool_digests"] and "kprove" in ev["tool_digests"]
assert isinstance(ev["required_checks"], list) and len(ev["required_checks"]) == 4
assert isinstance(ev["checks"], list) and len(ev["checks"]) == 4
assert all(chk["status"] == "pass" for chk in ev["checks"]), ev["checks"]
assert isinstance(ev["kprove_binary_sha256"], str) and len(ev["kprove_binary_sha256"]) == 64
assert ev["seed"] == want_seed, ev.get("seed")
assert ev["inject_mismatch"] is None, ev.get("inject_mismatch")
assert ev["overall_status"] == "pass", ev.get("overall_status")
assert ev["expected_cases"] == 77, ev["expected_cases"]
assert ev["actual_cases"] == ev["expected_cases"], (ev["actual_cases"], ev["expected_cases"])
assert ev["passed_cases"] == ev["expected_cases"], (ev["passed_cases"], ev["expected_cases"])
assert ev["failed_cases"] == 0, ev["failed_cases"]

required_legs = (
    "oracle_self_check",
    "native_kova_vs_oracle",
    "kprove_smt_vs_oracle",
    "kprove_emit_tests_conformance",
)
for leg in required_legs:
    assert leg in ev["legs"], f"missing leg {leg}"
    assert ev["legs"][leg]["status"] == "PASS", (leg, ev["legs"][leg])

assert ev["input_identity_status"] == "pass", ev.get("input_identity_errors")
assert ev["cache_policy"] == "always-fresh-native-and-solver"
assert ev["tool_paths"] == ev["tool_paths_after"]
assert ev["tool_digests"] == ev["tool_digests_after"]
assert ev["source_digest"] == ev["source_digest_after"]
assert ev["git_sha"] == ev["git_sha_after"]
assert ev["dirty"] == ev["dirty_after"]
for name, selected in (("kova", sys.argv[4]), ("kprove", sys.argv[5])):
    path = pathlib.Path(selected).resolve(strict=True)
    assert ev["tool_paths"][name] == str(path), ev["tool_paths"]
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    assert ev["tool_digests"][name] == digest.hexdigest()
assert ev["legs"]["kprove_smt_vs_oracle"]["false_proof_count"] == 0
assert ev["legs"]["kprove_smt_vs_oracle"]["expected_cases"] == 57
assert ev["legs"]["kprove_smt_vs_oracle"]["group_receipt_errors"] == {}
assert ev["legs"]["native_kova_vs_oracle"]["expected_panic_test_count"] == 12
assert ev["legs"]["native_kova_vs_oracle"]["expected_kova_tests"] == 18
assert ev["legs"]["native_kova_vs_oracle"]["sanitize_passed"] == 18
assert ev["legs"]["native_kova_vs_oracle"]["release_passed"] == 18
assert ev["legs"]["kprove_emit_tests_conformance"]["untranslated_assertions"] == 0
assert ev["legs"]["kprove_emit_tests_conformance"]["skipped_fns"] == 0
assert ev["legs"]["native_kova_vs_oracle"]["sanitize_rc"] == 0
assert ev["legs"]["native_kova_vs_oracle"]["release_rc"] == 0
assert ev["legs"]["kprove_emit_tests_conformance"]["sanitize_rc"] == 0
assert ev["legs"]["kprove_emit_tests_conformance"]["release_rc"] == 0
emit = ev["legs"]["kprove_emit_tests_conformance"]
assert emit["expected_cases"] == emit["actual_cases"] == 14
assert emit["generated"] == emit["translated_assertions"] == 29
assert emit["sanitize_passed"] == emit["release_passed"] == 32
subsuites = emit["subsuites"]
expected_subsuites = {"r6_03_scalar_floats": (4, 14), "r7_05_opt_floats": (4, 12), "r8_06_hygienic_helpers": (3, 6)}
assert set(subsuites) == set(expected_subsuites)
for name, (case_count, native_count) in expected_subsuites.items():
    sub = subsuites[name]
    assert sub["status"] == "PASS" and sub["expected_cases"] == sub["actual_cases"] == case_count
    assert len(set(sub["expected_generated_test_names"])) == native_count
    assert sorted(sub["expected_generated_test_names"]) == sorted(sub["generated_test_names"])
neg = emit["negative_property"]
assert neg["status"] == "PASS" and neg["expected_cases"] == neg["actual_cases"] == 3
for mode in ("sanitize", "release"):
    assert ev["legs"]["native_kova_vs_oracle"]["native_execution"][mode]["cached"] == 0
    assert ev["legs"]["native_kova_vs_oracle"]["native_execution"][mode]["fresh_passed"] == 18
    for name, (_, native_count) in expected_subsuites.items():
        execution = subsuites[name]["native_execution"][mode]
        assert execution["cached"] == 0 and execution["fresh_passed"] == native_count
        assert sorted(execution["observed_names"]) == sorted(subsuites[name]["expected_generated_test_names"])
    assert neg["native_execution"][mode]["rc"] == 1 and neg["native_execution"][mode]["cached"] == 0
    assert neg["native_execution"][mode]["fresh_passed"] == neg["native_execution"][mode]["fresh_failed"] == 1

cases = ev["cases"]
assert len(cases) == ev["actual_cases"], (len(cases), ev["actual_cases"])
for c in cases:
    assert c["status"] == "PASS", c
    assert c["soundness_false_proof"] is False, c
    assert isinstance(c["oracle_witness"], dict) and len(c["oracle_witness"]) > 0, c
PY
then
  SUMMARY_LINE="$(python3 - "$HEAD_EVIDENCE" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1], encoding="utf-8"))
print(
    f"(cases={ev['passed_cases']}/{ev['expected_cases']}, "
    f"bit_assertions={ev['legs']['native_kova_vs_oracle']['bit_assertions_total']}, "
    f"native_expected_panics={ev['legs']['native_kova_vs_oracle']['expected_panic_test_count']}, "
    f"emit_generated={ev['legs']['kprove_emit_tests_conformance']['generated']}, "
    f"duration_ms={ev['duration_ms']})"
)
PY
)"
  ok "HEAD-three-way-numeric-conformance" "$SUMMARY_LINE"
else
  bad "HEAD-three-way-numeric-conformance" "rc=$HEAD_RC; head_out=$(head -c 600 "$HEAD_STDOUT")"
fi

if [[ -f "$HEAD_EVIDENCE" ]]; then
  set +e
  VAL_OUT="$(python3 "$EVIDENCE_VALIDATOR" validate --allow-dirty "$HEAD_EVIDENCE" 2>&1)"
  VAL_RC=$?
  set -e
  if [[ "$VAL_RC" -eq 0 ]]; then
    ok "HEAD-evidence-v1-canonical-validator" "($VAL_OUT)"
  else
    bad "HEAD-evidence-v1-canonical-validator" "rc=$VAL_RC out=$VAL_OUT"
  fi
else
  bad "HEAD-evidence-v1-canonical-validator" "numeric evidence file was not generated"
fi

# ==============================================================================
# 2. Negative Controls (run concurrently to keep wrapper wall-clock fast)
# ==============================================================================
# Negative Control A: Faulty kprove shim that falsely marks one refuted property as PROVED
FAULTY_KPROVE="$WORK/faulty_kprove.sh"
cat > "$FAULTY_KPROVE" <<EOF
#!/usr/bin/env bash
set -euo pipefail
REAL_KPROVE="$KPROVE"
set +e
OUT="\$("\$REAL_KPROVE" "\$@")"
RC=\$?
set -e
python3 - "\$OUT" <<'PY'
import json, sys
raw = sys.argv[1]
try:
    d = json.loads(raw)
except Exception:
    sys.stdout.write(raw)
    raise SystemExit(0)
if isinstance(d, dict) and isinstance(d.get("results"), list):
    for item in d["results"]:
        if isinstance(item, dict) and item.get("function") == "r1_01_bad_gt_implies_finite":
            item["status"] = "proved"
            item["vc_kind"] = "ok"
            item["detail"] = "injected-false-proof"
sys.stdout.write(json.dumps(d) + "\n")
PY
exit \$RC
EOF
chmod +x "$FAULTY_KPROVE"

NEG_SHIM_EV="$WORK/neg_shim_evidence.json"
NEG_NATIVE_EV="$WORK/neg_native_evidence.json"

set +e
python3 "$ORACLE" \
  --kova="$KOVA" \
  --kprove="$FAULTY_KPROVE" \
  --seed="$SEED" \
  --json \
  --evidence-out="$NEG_SHIM_EV" > /dev/null 2>&1 &
PID_SHIM=$!

python3 "$ORACLE" \
  --kova="$KOVA" \
  --kprove="$KPROVE" \
  --seed="$SEED" \
  --inject-mismatch=native \
  --json \
  --evidence-out="$NEG_NATIVE_EV" > /dev/null 2>&1 &
PID_NATIVE=$!

wait "$PID_SHIM"
SHIM_RC=$?
wait "$PID_NATIVE"
NATIVE_RC=$?
set -e

if [[ "$SHIM_RC" -ne 0 ]] && python3 - "$NEG_SHIM_EV" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1], encoding="utf-8"))
assert ev["schema"] == "kova-evidence-v1", ev.get("schema")
assert ev["overall_status"] == "fail", ev["overall_status"]
assert ev["failed_cases"] >= 1, ev["failed_cases"]
assert ev["legs"]["kprove_smt_vs_oracle"]["status"] == "FAIL"
assert ev["legs"]["kprove_smt_vs_oracle"]["false_proof_count"] >= 1
fps = [c for c in ev["cases"] if c["id"] == "smt:R1-01:bad_gt_implies_finite"]
assert len(fps) == 1 and fps[0]["status"] == "FAIL" and fps[0]["soundness_false_proof"] is True, fps
PY
then
  ok "NEG-CONTROL-faulty-kprove-false-proof-caught" "(rc=$SHIM_RC, overall_status=fail, soundness_false_proof=true)"
else
  bad "NEG-CONTROL-faulty-kprove-false-proof-caught" "expected non-zero rc and soundness_false_proof=true, got rc=$SHIM_RC"
fi

if [[ "$NATIVE_RC" -ne 0 ]] && python3 - "$NEG_NATIVE_EV" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1], encoding="utf-8"))
assert ev["schema"] == "kova-evidence-v1", ev.get("schema")
assert ev["overall_status"] == "fail", ev["overall_status"]
assert ev["inject_mismatch"] == "native"
assert ev["legs"]["native_kova_vs_oracle"]["status"] == "FAIL"
assert ev["legs"]["native_kova_vs_oracle"]["sanitize_rc"] != 0
assert ev["legs"]["native_kova_vs_oracle"]["release_rc"] != 0
PY
then
  ok "NEG-CONTROL-native-bit-mismatch-caught" "(rc=$NATIVE_RC, sanitize_rc!=0, release_rc!=0)"
else
  bad "NEG-CONTROL-native-bit-mismatch-caught" "expected non-zero rc and native sanitize+release FAIL, got rc=$NATIVE_RC"
fi

# Negative Control C: Missing kprove binary fails closed with valid kova-evidence-v1 JSON
NEG_MISSING_EV="$WORK/neg_missing_evidence.json"
set +e
python3 "$ORACLE" \
  --kova="$KOVA" \
  --kprove="$WORK/no_such_kprove_bin" \
  --seed="$SEED" \
  --json \
  --evidence-out="$NEG_MISSING_EV" > /dev/null 2>&1
MISS_RC=$?
set -e

if [[ "$MISS_RC" -ne 0 ]] && python3 - "$NEG_MISSING_EV" <<'PY'
import json, sys
ev = json.load(open(sys.argv[1], encoding="utf-8"))
assert ev["schema"] == "kova-evidence-v1", ev.get("schema")
assert ev["overall_status"] == "fail", ev["overall_status"]
assert "missing required tool" in ev.get("error", ""), ev.get("error")
PY
then
  ok "NEG-CONTROL-missing-kprove-fail-closed" "(rc=$MISS_RC, overall_status=fail)"
else
  bad "NEG-CONTROL-missing-kprove-fail-closed" "expected non-zero rc and missing-tool FAIL JSON, got rc=$MISS_RC"
fi

if python3 "$ROOT/test_assurance_numeric_receipts.py"; then
  ok "NUMERIC-receipt-unit-tests" "(inventory, process, provenance, historical and fresh/cache checks)"
else
  bad "NUMERIC-receipt-unit-tests" "receipt checks failed"
fi

echo ""
echo "================================================================="
echo "ASSURANCE PILLAR 2 NUMERIC ORACLE SUMMARY: $pass passed, $fail failed"
echo "================================================================="
if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
