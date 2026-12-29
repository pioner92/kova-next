#!/usr/bin/env bash
# Assurance Layer Pillar 4 wrapper: runs the full 10-case differential
# warm vs --no-cache Native Toolchain Matrix, validates kova-evidence-v1 JSON,
# and executes a negative fail-closed self-test with a simulated stale warm build.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KOVA_PROVED="${KOVA_PROVED_BIN:-${ROOT}/src_work/kova-out/release/kova_proved}"
MATRIX_PY="${ROOT}/warm_cold_matrix.py"
EVIDENCE_VALIDATOR="${ROOT}/../scripts/evidence_v1.py"

if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved not found or not executable at $KOVA_PROVED" >&2
  exit 1
fi
if [[ ! -f "$MATRIX_PY" ]]; then
  echo "ERROR: warm_cold_matrix.py not found at $MATRIX_PY" >&2
  exit 1
fi
if [[ ! -f "$EVIDENCE_VALIDATOR" ]]; then
  echo "ERROR: required Evidence v1 validator not found at $EVIDENCE_VALIDATOR" >&2
  exit 1
fi
# Resolve before the nested build processes change their cwd.
KOVA_PROVED="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' "$KOVA_PROVED")"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

EVIDENCE_PATH="${EVIDENCE_OUT:-${TMPD}/warm_cold_evidence.json}"
NEG_EVIDENCE_PATH="${TMPD}/neg_mismatch_evidence.json"
JOBS="${WARM_COLD_MATRIX_JOBS:-1}"

echo "=== Pillar 4: Running Differential Warm vs --no-cache Native Toolchain Matrix ==="
python3 "$MATRIX_PY" \
  --kova-proved="$KOVA_PROVED" \
  --fail-at-end \
  --jobs="$JOBS" \
  --evidence-out="$EVIDENCE_PATH"

echo "=== Validating kova-evidence-v1 JSON (${EVIDENCE_PATH}) ==="
python3 "$EVIDENCE_VALIDATOR" validate --allow-dirty "$EVIDENCE_PATH"
python3 - "$EVIDENCE_PATH" "$KOVA_PROVED" "$MATRIX_PY" "$JOBS" <<'PY'
import json
import re
import sys
from pathlib import Path

ev_path = Path(sys.argv[1])
kova_path = Path(sys.argv[2])
doc = json.loads(ev_path.read_text(encoding="utf-8"))
sys.path.insert(0, str(Path(sys.argv[3]).resolve().parent))
from warm_cold_matrix import sha256_file, validate_case_report, validate_host_tools_identity

def require(condition, message):
    if not condition:
        raise SystemExit(message)

require(doc.get("schema") == "kova-evidence-v1", f"unexpected schema: {doc.get('schema')!r}")
require(doc.get("overall_status") == "pass", f"expected overall_status=pass, got {doc.get('overall_status')!r}")
options = doc.get("options", {})
require(type(options.get("jobs")) is int and options["jobs"] == int(sys.argv[4])
        and options.get("fail_at_end") is True, "matrix execution options differ from wrapper request")

want_sha = sha256_file(kova_path)
got_sha = doc.get("kova_proved_sha256", "")
require(re.fullmatch(r"[0-9a-f]{64}", got_sha), f"invalid sha256 format: {got_sha!r}")
require(got_sha == want_sha, f"kova_proved_sha256 mismatch: {got_sha} != {want_sha}")
provenance = doc.get("tool_provenance") or {}
before = provenance.get("identity_before") or {}
require(provenance.get("identities_match") is True and before == provenance.get("identity_after"),
        "matrix input/tool provenance changed")
validate_host_tools_identity(before, require_m09=True)
for name, tool in before["host_tools"].items():
    paths = doc.get("tool_paths", {})
    digests = doc.get("tool_digests", {})
    versions = doc.get("tool_versions", {})
    if tool is None:
        require(name not in paths and name not in digests and name not in versions,
                f"absent host tool {name} has a reported identity")
    else:
        require(paths.get(name) == tool["path"] and digests.get(name) == tool["sha256"],
                f"host tool {name} differs from captured provenance")
require(before.get("compiler", {}).get("sha256") == got_sha
        and before.get("compiler", {}).get("path") == str(kova_path.resolve()),
        "selected compiler differs from captured provenance")
scope = provenance.get("scope")
require(scope in ("external-tool", "snapshot-bound"), "unknown compiler provenance scope")
require((scope == "snapshot-bound") == isinstance(provenance.get("build_receipt"), dict),
        "snapshot-bound scope requires a matching build receipt")
if scope == "snapshot-bound":
    validate_host_tools_identity(provenance["build_receipt"].get("inputs_before", {}))

summary = doc.get("summary", {})
for key, expected in (("total", 10), ("executed", 10), ("passed", 10), ("failed", 0)):
    require(summary.get(key) == expected, f"expected {key}={expected}, got {summary.get(key)!r}")
require(isinstance(summary.get("total_duration_ms"), (int, float)) and summary["total_duration_ms"] > 0,
        "invalid total duration")
require(isinstance(summary.get("warm_noop_latency_ms"), (int, float)) and summary["warm_noop_latency_ms"] >= 0,
        "invalid no-op latency")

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
require(got_ids == expected_ids, f"case IDs mismatch: {got_ids!r} != {expected_ids!r}")
require(doc.get("required_checks") == expected_ids, "required case inventory mismatch")
require(doc.get("checks") == cases, "canonical checks and detailed cases differ")

for c in cases:
    validate_case_report(c)
    require(c.get("binary_sha256") == got_sha, f"tested compiler mismatch for {c['id']}")
    require(isinstance(c.get("warm_duration_ms"), (int, float)) and c["warm_duration_ms"] > 0,
            f"invalid warm duration for {c['id']}")
    require(isinstance(c.get("cold_duration_ms"), (int, float)) and c["cold_duration_ms"] > 0,
            f"invalid cold duration for {c['id']}")

m01_noop = cases[0].get("noop_hit")
require(m01_noop and m01_noop.get("verified") is True, f"M01 noop hit not verified: {m01_noop!r}")
require(m01_noop.get("stamp_schema") == "kova-noop-rel-v3", "M01 stamp schema mismatch")
require(m01_noop.get("inode_preserved") is True, "M01 inode not preserved")

print(
    f"PASS: kova-evidence-v1 valid (10/10 pass, sha256={got_sha[:12]}..., "
    f"total={summary['total_duration_ms']:.1f}ms, "
    f"M01_noop={summary['warm_noop_latency_ms']:.2f}ms)"
)
PY

echo "=== Pillar 4 Negative Self-Test: Forced Stale Warm-vs-Cold Mismatch Must Fail Closed ==="
STALE_WRAPPER="${TMPD}/stale_kova_proved.sh"
cat > "$STALE_WRAPPER" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
REAL_KOVA="${MATRIX_REAL_KOVA:?}"
for arg in "$@"; do
  if [[ "$arg" == "--no-cache" ]]; then
    exec "$REAL_KOVA" "$@"
  fi
done
# Simulate a stale warm build bug: once kova-out/release/<bin> exists, return
# exit 0 without rebuilding so warm diverges from the --no-cache cold oracle.
if [[ -d "kova-out/release" ]]; then
  for f in kova-out/release/*; do
    if [[ -f "$f" && -x "$f" ]]; then
      echo "$f"
      exit 0
    fi
  done
fi
exec "$REAL_KOVA" "$@"
EOF
chmod +x "$STALE_WRAPPER"

set +e
env -u KOVA_PROVED_RECEIPT MATRIX_REAL_KOVA="$KOVA_PROVED" python3 "$MATRIX_PY" \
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

if [[ ! -f "$EVIDENCE_VALIDATOR" ]]; then
  echo "ERROR: required Evidence v1 validator disappeared before negative validation" >&2
  exit 1
fi
if python3 "$EVIDENCE_VALIDATOR" validate --allow-dirty "$NEG_EVIDENCE_PATH" >/dev/null 2>&1; then
  echo "FAIL: evidence_v1 validator unexpectedly accepted failed negative evidence!" >&2
  exit 1
fi

python3 - "$NEG_EVIDENCE_PATH" "${TMPD}/neg_stdout.json" <<'PY'
import json
import sys
from pathlib import Path

ev = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
def require(condition, message):
    if not condition:
        raise SystemExit(message)

require(ev == out, "--json stdout and --evidence-out differ")
require(ev.get("schema") == "kova-evidence-v1", "unexpected schema")
require(ev.get("options", {}).get("jobs") == 1, "negative control must remain serial")
require(ev.get("overall_status") == "fail", f"expected overall_status=fail, got {ev.get('overall_status')!r}")
require(ev.get("summary", {}).get("failed") == 1, "negative case did not fail")
case = ev["cases"][0]
require(case["id"] == "M02_optional_header_create_remove_shadow", "unexpected negative case")
require(case["status"] == "fail", "negative case unexpectedly passed")
err = case.get("error") or ""
require("stdout mismatch" in err, f"expected stdout mismatch in failure error, got: {err!r}")
print(f"PASS: negative fail-closed self-test exited non-zero and reported: {err}")
PY

echo "=== ALL PILLAR 4 WARM/COLD MATRIX CHECKS PASSED ==="
