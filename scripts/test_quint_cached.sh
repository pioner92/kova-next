#!/usr/bin/env bash
# Regression test for K8 (P1) and R2-018 (P1) in scripts/quint-cached.sh:
#   K8:
#     - Multiline `import Foo\n  from "./dep"` (with comments & prime operators) is parsed
#       and hashed transitively; changing `true -> false` in `dep.qnt` invalidates cache
#       and fails (exit != 0).
#     - Unparseable or unresolved imports bypass cache (fail-safe) and log why.
#   R2-018:
#     - Bare default call without --invariant/--test/--manifest is refused (exit != 0).
#     - Valid specs/aq_report_gate.qnt passes via --manifest both cold (--no-cache / miss)
#       and warm (cached).
#     - Broken `all_invariants` fails gate (exit != 0).
#     - Failing named `run ...Test` fails gate (exit != 0).
#     - Unknown invariant name or unknown test name fails gate (exit != 0).
set -euo pipefail

SCRIPTS_DIR="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$SCRIPTS_DIR/.." && pwd)"
QUINT_CACHED="$SCRIPTS_DIR/quint-cached.sh"
REAL_SPEC="$LANG_ROOT/specs/aq_report_gate.qnt"
REAL_MANIFEST="$LANG_ROOT/specs/quint-manifest.tsv"

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT
export KPROVE_CACHE_DIR="$TMPD/cache"

assert_fail() {
  local label="$1"
  shift
  local err="$TMPD/err_${RANDOM}.log"
  set +e
  "$@" >"$err" 2>&1
  local rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    echo "FAIL [$label]: expected non-zero exit code, got 0! Output:" >&2
    cat "$err" >&2
    exit 1
  fi
  echo "PASS [$label]: failed as expected (rc=$rc)"
}

# ==============================================================================
# K8: Multiline import invalidation & transitive hashing & fail-safe bypass
# ==============================================================================
echo "=== K8.1: Multiline import Foo\\n  from \"./dep\" cache invalidation ==="
K8_DIR="$TMPD/k8_multi"
mkdir -p "$K8_DIR"

cat > "$K8_DIR/dep.qnt" <<'EOF'
module Foo {
  pure val SAFE: bool = true
}
EOF

cat > "$K8_DIR/main.qnt" <<'EOF'
module main {
  var flag: bool
  action init = flag' = Foo::SAFE
  import Foo
    /* multiline comment with "fake" */
    // line comment
    from "./dep"
  action step = flag' = flag
  val inv_safe = flag
}
EOF

OUT1="$("$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=inv_safe "$K8_DIR/main.qnt")"
echo "  cold: $OUT1"
[[ "$OUT1" == QUINT\ RUN\ * ]] || { echo "FAIL [K8.1]: expected QUINT RUN on cold run, got: $OUT1" >&2; exit 1; }

OUT2="$("$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=inv_safe "$K8_DIR/main.qnt")"
echo "  warm: $OUT2"
[[ "$OUT2" == QUINT\ CACHED\ * ]] || { echo "FAIL [K8.1]: expected QUINT CACHED on warm run, got: $OUT2" >&2; exit 1; }

# Flip true -> false in dep.qnt; MUST invalidate cache and fail!
cat > "$K8_DIR/dep.qnt" <<'EOF'
module Foo {
  pure val SAFE: bool = false
}
EOF

assert_fail "K8.1-dep-flip-invalidates-cache" \
  "$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=inv_safe "$K8_DIR/main.qnt"

echo "=== K8.2: Transitive multiline import (main -> mid -> leaf) ==="
K8T="$TMPD/k8_trans"
mkdir -p "$K8T"
cat > "$K8T/leaf.qnt" <<'EOF'
module Leaf {
  pure val OK: bool = true
}
EOF
cat > "$K8T/mid.qnt" <<'EOF'
module Mid {
  import Leaf
    from "./leaf"
  pure val MID_OK: bool = Leaf::OK
}
EOF
cat > "$K8T/top.qnt" <<'EOF'
module top {
  import Mid.*
    from "./mid"
  var ok: bool
  action init = ok' = MID_OK
  action step = ok' = ok
  val inv_ok = ok
}
EOF

OUT_T1="$("$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=inv_ok "$K8T/top.qnt")"
[[ "$OUT_T1" == QUINT\ RUN\ * ]] || { echo "FAIL [K8.2]: expected QUINT RUN" >&2; exit 1; }
OUT_T2="$("$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=inv_ok "$K8T/top.qnt")"
[[ "$OUT_T2" == QUINT\ CACHED\ * ]] || { echo "FAIL [K8.2]: expected QUINT CACHED" >&2; exit 1; }
cat > "$K8T/leaf.qnt" <<'EOF'
module Leaf {
  pure val OK: bool = false
}
EOF
assert_fail "K8.2-transitive-leaf-flip" \
  "$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=inv_ok "$K8T/top.qnt"

echo "=== K8.3: Unrecognized / unresolved import triggers fail-safe cache bypass ==="
K8B="$TMPD/k8_bypass"
mkdir -p "$K8B"
cat > "$K8B/bad_import.qnt" <<'EOF'
module bad_import {
  import Missing
    from "./does_not_exist"
  var x: int
  action init = x' = 0
  action step = x' = x
  val inv = x == 0
}
EOF
BYPASS_LOG="$TMPD/k8_bypass.log"
set +e
"$QUINT_CACHED" --max-samples=10 --max-steps=2 --invariant=inv "$K8B/bad_import.qnt" >"$BYPASS_LOG" 2>&1
rc_b=$?
set -e
if [[ "$rc_b" -eq 0 ]]; then
  echo "FAIL [K8.3]: unresolved import unexpectedly exited 0" >&2
  exit 1
fi
if ! grep -Fq "uncached: unresolved import './does_not_exist'" "$BYPASS_LOG"; then
  echo "FAIL [K8.3]: expected fail-safe uncached bypass log, got:" >&2
  cat "$BYPASS_LOG" >&2
  exit 1
fi
echo "PASS [K8.3]: unresolved import bypassed cache and logged reason"

# ==============================================================================
# R2-018: Mandatory invariants, named tests, manifest gate, bare-run refusal
# ==============================================================================
echo "=== R2-018.1: Bare default invocation without --invariant/--test/--manifest is refused ==="
assert_fail "R2-018.1-refuse-bare-default" \
  "$QUINT_CACHED" "$REAL_SPEC"

echo "=== R2-018.2: Valid specs/aq_report_gate.qnt passes via --manifest cold & warm ==="
OUT_NC="$("$QUINT_CACHED" --manifest="$REAL_MANIFEST" --no-cache)"
echo "  no-cache: $OUT_NC"
[[ "$OUT_NC" == QUINT\ RUN\ *\[no-cache\] ]] || { echo "FAIL [R2-018.2]: expected QUINT RUN [no-cache], got: $OUT_NC" >&2; exit 1; }

OUT_COLD="$("$QUINT_CACHED" --manifest="$REAL_MANIFEST")"
echo "  cold    : $OUT_COLD"
[[ "$OUT_COLD" == QUINT\ RUN\ * ]] || { echo "FAIL [R2-018.2]: expected QUINT RUN on cold manifest, got: $OUT_COLD" >&2; exit 1; }

OUT_WARM="$("$QUINT_CACHED" --manifest="$REAL_MANIFEST")"
echo "  warm    : $OUT_WARM"
[[ "$OUT_WARM" == QUINT\ CACHED\ * ]] || { echo "FAIL [R2-018.2]: expected QUINT CACHED on warm manifest, got: $OUT_WARM" >&2; exit 1; }

echo "=== R2-018.3: Broken all_invariants fails gate ==="
BROKEN_INV_DIR="$TMPD/r2_broken_inv"
mkdir -p "$BROKEN_INV_DIR"
python3 - "$REAL_SPEC" "$BROKEN_INV_DIR/aq_report_gate.qnt" <<'PY'
import pathlib, re, sys
src = pathlib.Path(sys.argv[1]).read_text()
broken, cnt = re.subn(
    r"val all_invariants = and \{[\s\S]*?\}",
    "val all_invariants = false",
    src,
    count=1,
)
assert cnt == 1
pathlib.Path(sys.argv[2]).write_text(broken)
PY
cp "$REAL_MANIFEST" "$BROKEN_INV_DIR/quint-manifest.tsv"
assert_fail "R2-018.3-broken-all_invariants" \
  "$QUINT_CACHED" --manifest="$BROKEN_INV_DIR/quint-manifest.tsv" --no-cache

echo "=== R2-018.4: Failing named run ...Test fails gate ==="
BROKEN_TEST_DIR="$TMPD/r2_broken_test"
mkdir -p "$BROKEN_TEST_DIR"
cat > "$BROKEN_TEST_DIR/sample.qnt" <<'EOF'
module sample {
  var x: int
  action init = x' = 0
  action step = x' = x + 1
  val all_invariants = x >= 0
  run passingCaseTest = init.then(step).expect(x == 1)
  run failingCaseTest = init.then(step).expect(x == 999)
}
EOF
cat > "$BROKEN_TEST_DIR/manifest.tsv" <<'EOF'
sample.qnt	all_invariants	passingCaseTest,failingCaseTest	50	5
EOF
assert_fail "R2-018.4-failing-named-Test" \
  "$QUINT_CACHED" --manifest="$BROKEN_TEST_DIR/manifest.tsv" --no-cache

# Also verify breaking an existing named test inside aq_report_gate.qnt fails the gate!
BROKEN_AQ_TEST="$TMPD/r2_broken_aq_test"
mkdir -p "$BROKEN_AQ_TEST"
python3 - "$REAL_SPEC" "$BROKEN_AQ_TEST/aq_report_gate.qnt" <<'PY'
import pathlib, sys
src = pathlib.Path(sys.argv[1]).read_text()
assert "s.rejected_reports == 1" in src
pathlib.Path(sys.argv[2]).write_text(src.replace("s.rejected_reports == 1", "s.rejected_reports == 99", 1))
PY
cp "$REAL_MANIFEST" "$BROKEN_AQ_TEST/quint-manifest.tsv"
assert_fail "R2-018.4b-broken-aq-named-test" \
  "$QUINT_CACHED" --manifest="$BROKEN_AQ_TEST/quint-manifest.tsv" --no-cache

echo "=== R2-018.5: Unknown invariant name & unknown test name fail gate ==="
assert_fail "R2-018.5a-unknown-invariant" \
  "$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=does_not_exist_inv "$REAL_SPEC"

assert_fail "R2-018.5b-unknown-test" \
  "$QUINT_CACHED" --max-samples=20 --max-steps=5 --invariant=all_invariants --test=does_not_existTest "$REAL_SPEC"

BAD_MAN="$TMPD/bad_manifest.tsv"
cat > "$BAD_MAN" <<EOF
$REAL_SPEC	-	test_supersede_blocks_stale_exec1	20	5
EOF
assert_fail "R2-018.5c-manifest-missing-invariant" \
  "$QUINT_CACHED" --manifest="$BAD_MAN"

echo "=== ALL K8 & R2-018 REGRESSION TESTS PASSED ==="
