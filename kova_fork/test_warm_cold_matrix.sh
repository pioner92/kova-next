#!/usr/bin/env bash
# Assurance Layer Pillar 4 wrapper: runs the full 10-case differential
# warm vs --no-cache Native Toolchain Matrix, validates kova-evidence-v1 JSON,
# and executes a negative fail-closed self-test with a simulated stale warm build.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KOVA_PROVED="${KOVA_PROVED_BIN:-${ROOT}/src_work/kova-out/release/kova_proved}"
MATRIX_PY="${ROOT}/warm_cold_matrix.py"

if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved not found or not executable at $KOVA_PROVED" >&2
  exit 1
fi
if [[ ! -f "$MATRIX_PY" ]]; then
  echo "ERROR: warm_cold_matrix.py not found at $MATRIX_PY" >&2
  exit 1
fi

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

EVIDENCE_PATH="${EVIDENCE_OUT:-${TMPD}/warm_cold_evidence.json}"
NEG_EVIDENCE_PATH="${TMPD}/neg_mismatch_evidence.json"

echo "=== Pillar 4: Running Differential Warm vs --no-cache Native Toolchain Matrix ==="
python3 "$MATRIX_PY" \
  --kova-proved="$KOVA_PROVED" \
  --fail-at-end \
  --evidence-out="$EVIDENCE_PATH"

echo "=== Validating kova-evidence-v1 JSON (${EVIDENCE_PATH}) ==="
EVIDENCE_VALIDATOR="${ROOT}/../scripts/evidence_v1.py"
if [[ -f "$EVIDENCE_VALIDATOR" ]]; then
  python3 "$EVIDENCE_VALIDATOR" validate --allow-dirty "$EVIDENCE_PATH"
fi
python3 - "$EVIDENCE_PATH" "$KOVA_PROVED" <<'PY'
import hashlib
import json
import re
import sys
from pathlib import Path

ev_path = Path(sys.argv[1])
kova_path = Path(sys.argv[2])
doc = json.loads(ev_path.read_text(encoding="utf-8"))

assert doc.get("schema") == "kova-evidence-v1", f"unexpected schema: {doc.get('schema')!r}"
assert doc.get("overall_status") == "pass", f"expected overall_status=pass, got {doc.get('overall_status')!r}"

want_sha = hashlib.sha256(kova_path.read_bytes()).hexdigest()
got_sha = doc.get("kova_proved_sha256", "")
assert re.fullmatch(r"[0-9a-f]{64}", got_sha), f"invalid sha256 format: {got_sha!r}"
assert got_sha == want_sha, f"kova_proved_sha256 mismatch: {got_sha} != {want_sha}"

summary = doc.get("summary", {})
assert summary.get("total") == 10, f"expected total=10, got {summary.get('total')!r}"
assert summary.get("executed") == 10, f"expected executed=10, got {summary.get('executed')!r}"
assert summary.get("passed") == 10, f"expected passed=10, got {summary.get('passed')!r}"
assert summary.get("failed") == 0, f"expected failed=0, got {summary.get('failed')!r}"
assert isinstance(summary.get("total_duration_ms"), (int, float)) and summary["total_duration_ms"] > 0
assert isinstance(summary.get("warm_noop_latency_ms"), (int, float)) and summary["warm_noop_latency_ms"] >= 0

expected_ids = [
    "M01_noop_hit_c_objc",
    "M02_optional_header_create_remove_shadow",
    "M03_c_vs_objc_include_paths",
    "M04_directive_splicing_and_timestamp",
    "M05_mixed_c_objc_archive_lazy_c",
    "M06_unrelated_objc_archive_isolation",
    "M07_split_and_joined_linker_flags_dylib_first",
    "M08_wrapper_cc_forward_and_inverse",
    "M09_kbind_deployment_target_and_objc_categories",
    "M10_cert_and_output_tamper",
]
cases = doc.get("cases", [])
got_ids = [c.get("id") for c in cases]
assert got_ids == expected_ids, f"case IDs mismatch: {got_ids!r} != {expected_ids!r}"

for c in cases:
    assert c.get("status") == "pass", f"case {c.get('id')} did not pass: {c.get('error')}"
    assert isinstance(c.get("warm_duration_ms"), (int, float)) and c["warm_duration_ms"] > 0
    assert isinstance(c.get("cold_duration_ms"), (int, float)) and c["cold_duration_ms"] > 0
    assert len(c.get("steps", [])) >= 1, f"case {c.get('id')} recorded zero differential steps"

m01_noop = cases[0].get("noop_hit")
assert m01_noop and m01_noop.get("verified") is True, f"M01 noop hit not verified: {m01_noop!r}"
assert m01_noop.get("stamp_schema") == "kova-noop-rel-v3"
assert m01_noop.get("inode_preserved") is True

print(
    f"PASS: kova-evidence-v1 valid (10/10 pass, sha256={got_sha[:12]}..., "
    f"total={summary['total_duration_ms']:.1f}ms, "
    f"M01_noop={summary['warm_noop_latency_ms']:.2f}ms)"
)
PY

echo "=== Pillar 4 Negative Self-Test: Forced Stale Warm-vs-Cold Mismatch Must Fail Closed ==="
STALE_WRAPPER="${TMPD}/stale_kova_proved.sh"
cat > "$STALE_WRAPPER" <<EOF
#!/usr/bin/env bash
set -euo pipefail
REAL_KOVA="${KOVA_PROVED}"
for arg in "\$@"; do
  if [[ "\$arg" == "--no-cache" ]]; then
    exec "\$REAL_KOVA" "\$@"
  fi
done
# Simulate a stale warm build bug: once kova-out/release/<bin> exists, return
# exit 0 without rebuilding so warm diverges from the --no-cache cold oracle.
if [[ -d "kova-out/release" ]]; then
  for f in kova-out/release/*; do
    if [[ -f "\$f" && -x "\$f" ]]; then
      echo "\$f"
      exit 0
    fi
  done
fi
exec "\$REAL_KOVA" "\$@"
EOF
chmod +x "$STALE_WRAPPER"

set +e
python3 "$MATRIX_PY" \
  --kova-proved="$STALE_WRAPPER" \
  --case=M02_optional_header_create_remove_shadow \
  --fail-at-end \
  --json \
  --evidence-out="$NEG_EVIDENCE_PATH" >"${TMPD}/neg_stdout.json" 2>"${TMPD}/neg_stderr.log"
neg_rc=$?
set -e

if [[ "$neg_rc" -eq 0 ]]; then
  echo "FAIL: negative self-test unexpectedly exited 0 on forced warm-vs-cold mismatch!" >&2
  exit 1
fi

if [[ -f "$EVIDENCE_VALIDATOR" ]]; then
  if python3 "$EVIDENCE_VALIDATOR" validate --allow-dirty "$NEG_EVIDENCE_PATH" >/dev/null 2>&1; then
    echo "FAIL: evidence_v1 validator unexpectedly accepted failed negative evidence!" >&2
    exit 1
  fi
fi

python3 - "$NEG_EVIDENCE_PATH" "${TMPD}/neg_stdout.json" <<'PY'
import json
import sys
from pathlib import Path

ev = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
assert ev == out, "--json stdout and --evidence-out differ"
assert ev.get("schema") == "kova-evidence-v1"
assert ev.get("overall_status") == "fail", f"expected overall_status=fail, got {ev.get('overall_status')!r}"
assert ev.get("summary", {}).get("failed") == 1
case = ev["cases"][0]
assert case["id"] == "M02_optional_header_create_remove_shadow"
assert case["status"] == "fail"
err = case.get("error") or ""
assert "stdout mismatch" in err, f"expected stdout mismatch in failure error, got: {err!r}"
print(f"PASS: negative fail-closed self-test exited non-zero and reported: {err}")
PY

echo "=== ALL PILLAR 4 WARM/COLD MATRIX CHECKS PASSED ==="
