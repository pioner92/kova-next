#!/usr/bin/env bash
# Self-test for Stage 5C: Apple Silicon M3 Max Hardware Profiler & Benchmark Suite.
# Verifies:
#   1. `m3_prof.py topo` (hardware topology via sysctl)
#   2. `m3_prof.py inspect` (symbolicated dylib, aq_pilot binary, and stripped binary)
#   3. `m3_prof.py compare` (side-by-side ARM64 microarchitecture diff)
#   4. `m3_prof.py audit` (static disassembly zero-alloc guarantee verification)
#   5. `m3_prof.py suite` (full Experiments 1-4 -> valid JSON + Markdown report)
#   6. Zero Cyrillic characters across all created files.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT_DIR/../.." && pwd)"
PROF="$ROOT_DIR/m3_prof.py"
OUT_JSON="${OUT_JSON:-$LANG_ROOT/bench/results/m3-max-profile-raw.json}"
OUT_MD="${OUT_MD:-$LANG_ROOT/bench/results/M3-MAX-PROFILE-REPORT.md}"

BRIDGE_DYLIB="$(ls -t "$LANG_ROOT"/rust_bridge/rust_crate/target/release/build/aq_kova_bridge-*/out/kova_lib/libaq_bridge.dylib | head -n 1)"
AQ_PILOT_BIN="$LANG_ROOT/aq_pilot/kova-out/release/aq_pilot"
STAGE4_PROVED="$LANG_ROOT/bench/stage4_bench/bin_proved/stage4_bench"
BENCH_RS="$LANG_ROOT/bench/simd_bench/bench_rs"

echo "=== [1/6] Testing m3_prof.py topo ==="
"$PROF" topo
"$PROF" topo --json | python3 -c '
import json, sys
d = json.load(sys.stdin)
cl = d["cacheline_bytes"]
assert cl == 128, f"expected 128B cache line, got {cl}"
assert d["perflevel0"]["l1d_bytes"] > 0
assert d["perflevel0"]["l2_bytes"] > 0
assert d["arm_features"]["neon"] is True
print("PASS [topo]:", d["cpu_brand"], "cacheline=", cl, "B")
'

echo "=== [2/6] Testing m3_prof.py inspect ==="
"$PROF" inspect "$BRIDGE_DYLIB" --fn aq_bridge_dot_u32_simd
"$PROF" inspect "$BRIDGE_DYLIB" --fn aq_bridge_dot_u32_simd --json | python3 -c '
import json, sys
d = json.load(sys.stdin)
p = d["profile"]
assert p["function"]["zero_alloc_verified"] is True, "expected zero_alloc_verified"
lp = p["primary_loop"]
assert lp is not None, "expected primary inner loop"
mla = lp["fused_mla_ops"]
guards = lp["panic_or_check_guards"]
spills = lp["stack_spills_total"]
assert mla == 4, f"expected 4 fused mla.4s ops, got {mla}"
assert guards == 0, f"expected 0 panic guards in loop, got {guards}"
assert spills == 0, f"expected 0 stack spills in loop, got {spills}"
print("PASS [inspect dylib]:", p["symbol"], "loop_insts=", lp["instructions"], "mla=", mla)
'

"$PROF" inspect "$AQ_PILOT_BIN" --fn authorize_action --json | python3 -c '
import json, sys
d = json.load(sys.stdin)
assert d["profile"]["function"]["zero_alloc_verified"] is True
print("PASS [inspect aq_pilot]:", d["profile"]["symbol"], "alloc_calls=0")
'

"$PROF" inspect "$STAGE4_PROVED" --fn auto --json | python3 -c '
import json, sys
d = json.load(sys.stdin)
assert d["is_stripped"] is True
lp = d["profile"]["primary_loop"]
assert lp is not None and lp["fused_mla_ops"] == 4
print("PASS [inspect stripped exe]:", d["profile"]["symbol"], "loop_insts=", lp["instructions"], "mla=", lp["fused_mla_ops"])
'

echo "=== [3/6] Testing m3_prof.py compare ==="
"$PROF" compare --left "$BENCH_RS" --right "$BRIDGE_DYLIB" --fn dot_rs --fn2 aq_bridge_dot_u32_simd
"$PROF" compare --left "$BENCH_RS" --right "$BRIDGE_DYLIB" --fn dot_rs --fn2 aq_bridge_dot_u32_simd --json | python3 -c '
import json, sys
d = json.load(sys.stdin)
assert "loop_instructions_delta" in d["delta"]
assert d["right"]["profile"]["primary_loop"]["fused_mla_ops"] == 4
print("PASS [compare]: delta=", d["delta"])
'

echo "=== [4/6] Testing m3_prof.py audit (zero-alloc disassembly check) ==="
"$PROF" audit "$BRIDGE_DYLIB" \
  --fn aq_bridge_dot_u32_simd \
  --fn aq_bridge_may_report \
  --fn aq_bridge_authorize_action \
  --fn AgentKind.authorize_action
"$PROF" audit "$AQ_PILOT_BIN" \
  --fn AgentKind.authorize_action \
  --fn validate_command_prefix

echo "=== [5/6] Running full m3_prof.py suite ==="
"$PROF" suite --out-json "$OUT_JSON" --out-md "$OUT_MD"

python3 - "$OUT_JSON" "$OUT_MD" <<'PY'
import json, os, sys

json_path, md_path = sys.argv[1], sys.argv[2]
with open(json_path, "r", encoding="utf-8") as f:
    data = json.load(f)

assert data["schema_version"] == "m3-prof-v1"
assert data["hardware"]["cacheline_bytes"] == 128

e1 = data["experiment_1_arm64_inner_loops"]
assert all(e1["output_parity_verified"].values()), "Exp 1 output parity failed"
assert e1["disasm"]["dot_simd"]["kova_proved"]["primary_loop"]["fused_mla_ops"] == 4
assert e1["disasm"]["dot_simd"]["kova_proved"]["primary_loop"]["panic_or_check_guards"] == 0

e2 = data["experiment_2_cache_locality"]
assert e2["aos_vs_soa"]["speedup_soa_4way_vs_aos_proved"] > 2.0
assert len(e2["latency_staircase"]) >= 10
assert e2["false_sharing_64b_vs_128b"]["summary"]["2_threads"]["speedup_128b_over_64b"] > 1.2

e3 = data["experiment_3_r4_s6_scaling"]
assert [r["n_loads"] for r in e3["rows"]] == [64, 256, 512, 1024, 2048]
assert all(r["cert_verified"] for r in e3["rows"]), "All Exp 3 cert-v4 builds must verify"

e4 = data["experiment_4_footprint_and_zero_alloc"]
assert e4["zero_alloc_audit"]["all_zero_alloc_verified"] is True
assert e4["zero_alloc_audit"]["total_audited"] >= 10

with open(md_path, "r", encoding="utf-8") as f:
    md = f.read()
for heading in [
    "## 1. M3 Max Hardware Topology",
    "## 2. Experiment 1",
    "## 3. Experiment 2",
    "## 4. Experiment 3",
    "## 5. Experiment 4",
]:
    assert heading in md, f"Missing report heading: {heading}"

print("PASS [suite validation]: JSON and Markdown reports verified cleanly.")
PY

echo "=== [6/6] Checking zero Cyrillic across all created files ==="
python3 - "$ROOT_DIR" "$OUT_JSON" "$OUT_MD" <<'PY'
import os, re, sys

cyr = re.compile(r"[\u0400-\u04FF]")
paths = []
root_dir = sys.argv[1]
for dirpath, _, filenames in os.walk(root_dir):
    for fn in filenames:
        if fn.endswith((".pyc", ".o", ".dylib", ".a")):
            continue
        paths.append(os.path.join(dirpath, fn))
paths.extend(sys.argv[2:])

bad = []
for p in sorted(set(paths)):
    if not os.path.isfile(p):
        continue
    try:
        txt = open(p, "r", encoding="utf-8").read()
    except UnicodeDecodeError:
        continue
    m = cyr.search(txt)
    if m:
        bad.append((p, m.group(0)))

if bad:
    print("FAIL: Cyrillic found:", bad, file=sys.stderr)
    sys.exit(1)
print(f"PASS [zero-cyrillic]: checked {len(paths)} files, 0 Cyrillic characters found.")
PY

echo "=== ALL STAGE 5C M3_PROF SELF-TESTS PASSED ==="
