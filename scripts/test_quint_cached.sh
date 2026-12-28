#!/usr/bin/env bash
# Regression tests for scripts/quint-cached.sh:
#   - K8 (P1): Multiline imports hashed transitively; unresolved imports bypass cache.
#   - R2-018 (P1): Bare runs refused; manifest gate cold/warm; broken invariants/tests fail.
#   - R3-011 (P1): Effective main module identity included in quint-cache-v3 key (no cross-reuse
#     for identical bytes under different filenames / effective main modules).
#   - R3-012 (P1): Exact Quint `.qnt` import resolution when extensionless `foo` and `foo.qnt`
#     coexist in the same directory.
#   - R3-023 (P1): Ignored Quint named test fails gate under both --no-cache and warm, never cached.
#   - R3-024 (P2): --max-samples=0 / --max-steps=0 / invalid counts rejected before run or cache.
#   - R4-019 (P2): Effective seed resolved explicitly before run, recorded in cache key & receipt;
#     unseeded runs generate fresh seeds without cross-reusing another run's sample, while explicit
#     seeds give reproducible cache hits.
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
  local err="$TMPD/err_${RANDOM}_${RANDOM}.log"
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

extract_sha() {
  printf '%s\n' "$1" | sed -E 's/^QUINT (RUN|CACHED) \[([0-9a-f]{64})\].*/\2/'
}

extract_seed() {
  printf '%s\n' "$1" | sed -E 's/.*seed=(0x[0-9a-f]+).*/\1/'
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

OUT1="$("$QUINT_CACHED" --seed=0x1337 --max-samples=20 --max-steps=5 --invariant=inv_safe "$K8_DIR/main.qnt")"
echo "  cold: $OUT1"
[[ "$OUT1" == QUINT\ RUN\ * ]] || { echo "FAIL [K8.1]: expected QUINT RUN on cold run, got: $OUT1" >&2; exit 1; }

OUT2="$("$QUINT_CACHED" --seed=0x1337 --max-samples=20 --max-steps=5 --invariant=inv_safe "$K8_DIR/main.qnt")"
echo "  warm: $OUT2"
[[ "$OUT2" == QUINT\ CACHED\ * ]] || { echo "FAIL [K8.1]: expected QUINT CACHED on warm run, got: $OUT2" >&2; exit 1; }

# Flip true -> false in dep.qnt; MUST invalidate cache and fail!
cat > "$K8_DIR/dep.qnt" <<'EOF'
module Foo {
  pure val SAFE: bool = false
}
EOF

assert_fail "K8.1-dep-flip-invalidates-cache" \
  "$QUINT_CACHED" --seed=0x1337 --max-samples=20 --max-steps=5 --invariant=inv_safe "$K8_DIR/main.qnt"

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

OUT_T1="$("$QUINT_CACHED" --seed=0x1337 --max-samples=20 --max-steps=5 --invariant=inv_ok "$K8T/top.qnt")"
[[ "$OUT_T1" == QUINT\ RUN\ * ]] || { echo "FAIL [K8.2]: expected QUINT RUN" >&2; exit 1; }
OUT_T2="$("$QUINT_CACHED" --seed=0x1337 --max-samples=20 --max-steps=5 --invariant=inv_ok "$K8T/top.qnt")"
[[ "$OUT_T2" == QUINT\ CACHED\ * ]] || { echo "FAIL [K8.2]: expected QUINT CACHED" >&2; exit 1; }
cat > "$K8T/leaf.qnt" <<'EOF'
module Leaf {
  pure val OK: bool = false
}
EOF
assert_fail "K8.2-transitive-leaf-flip" \
  "$QUINT_CACHED" --seed=0x1337 --max-samples=20 --max-steps=5 --invariant=inv_ok "$K8T/top.qnt"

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
"$QUINT_CACHED" --seed=0x1337 --max-samples=10 --max-steps=2 --invariant=inv "$K8B/bad_import.qnt" >"$BYPASS_LOG" 2>&1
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
OUT_NC="$("$QUINT_CACHED" --manifest="$REAL_MANIFEST" --seed=0x2026 --no-cache)"
echo "  no-cache: $OUT_NC"
[[ "$OUT_NC" == QUINT\ RUN\ *\[no-cache\] ]] || { echo "FAIL [R2-018.2]: expected QUINT RUN [no-cache], got: $OUT_NC" >&2; exit 1; }

OUT_COLD="$("$QUINT_CACHED" --manifest="$REAL_MANIFEST" --seed=0x2026)"
echo "  cold    : $OUT_COLD"
[[ "$OUT_COLD" == QUINT\ RUN\ * ]] || { echo "FAIL [R2-018.2]: expected QUINT RUN on cold manifest, got: $OUT_COLD" >&2; exit 1; }

OUT_WARM="$("$QUINT_CACHED" --manifest="$REAL_MANIFEST" --seed=0x2026)"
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

# ==============================================================================
# R3-011: Cache key seals resolved effective main module identity (quint-cache-v3)
# ==============================================================================
echo "=== R3-011: Identical bytes under two filenames / effective main modules must NOT cross-reuse ==="
R311_DIR="$TMPD/r3_011"
mkdir -p "$R311_DIR"

cat > "$R311_DIR/good_mod.qnt" <<'EOF'
module good_mod {
  var x: int
  action init = x' = 1
  action step = x' = x
  val inv = x == 1
}

module bad_mod {
  var x: int
  action init = x' = 0
  action step = x' = x
  val inv = x == 1
}
EOF
cp "$R311_DIR/good_mod.qnt" "$R311_DIR/bad_mod.qnt"
cmp -s "$R311_DIR/good_mod.qnt" "$R311_DIR/bad_mod.qnt"

OUT_G1="$("$QUINT_CACHED" --seed=0x42 --max-samples=10 --max-steps=2 --invariant=inv "$R311_DIR/good_mod.qnt")"
[[ "$OUT_G1" == QUINT\ RUN\ * ]] || { echo "FAIL [R3-011]: expected QUINT RUN for good_mod.qnt, got: $OUT_G1" >&2; exit 1; }
OUT_G2="$("$QUINT_CACHED" --seed=0x42 --max-samples=10 --max-steps=2 --invariant=inv "$R311_DIR/good_mod.qnt")"
[[ "$OUT_G2" == QUINT\ CACHED\ * ]] || { echo "FAIL [R3-011]: expected QUINT CACHED for good_mod.qnt, got: $OUT_G2" >&2; exit 1; }

# Identical bytes, different filename -> effective main is `bad_mod` -> MUST FAIL!
assert_fail "R3-011-identical-bytes-different-effective-main-warm" \
  "$QUINT_CACHED" --seed=0x42 --max-samples=10 --max-steps=2 --invariant=inv "$R311_DIR/bad_mod.qnt"
assert_fail "R3-011-identical-bytes-different-effective-main-nocache" \
  "$QUINT_CACHED" --seed=0x42 --no-cache --max-samples=10 --max-steps=2 --invariant=inv "$R311_DIR/bad_mod.qnt"

# Explicit --main overrides filename cleanly without cross-reusing wrong module.
OUT_EXPLICIT_GOOD="$("$QUINT_CACHED" --seed=0x42 --main=good_mod --max-samples=10 --max-steps=2 --invariant=inv "$R311_DIR/bad_mod.qnt")"
[[ "$OUT_EXPLICIT_GOOD" == QUINT\ RUN\ * ]] || { echo "FAIL [R3-011]: expected QUINT RUN for --main=good_mod bad_mod.qnt, got: $OUT_EXPLICIT_GOOD" >&2; exit 1; }
assert_fail "R3-011-explicit-main-bad-on-good-file" \
  "$QUINT_CACHED" --seed=0x42 --main=bad_mod --max-samples=10 --max-steps=2 --invariant=inv "$R311_DIR/good_mod.qnt"
echo "PASS [R3-011]: effective main module identity prevents cross-reuse of identical bytes"

# ==============================================================================
# R3-012: Coexisting extensionless `dep` and `dep.qnt` matches exact Quint resolution
# ==============================================================================
echo "=== R3-012: Extensionless sibling 'dep' beside 'dep.qnt' must NOT fool dependency hashing ==="
R312_DIR="$TMPD/r3_012"
mkdir -p "$R312_DIR"

# Create BOTH extensionless `dep` AND `dep.qnt`
cat > "$R312_DIR/dep" <<'EOF'
module DepMod {
  pure val OK: bool = true
}
EOF
cat > "$R312_DIR/dep.qnt" <<'EOF'
module DepMod {
  pure val OK: bool = true
}
EOF
cat > "$R312_DIR/entry.qnt" <<'EOF'
module entry {
  import DepMod from "./dep"
  var ok: bool
  action init = ok' = DepMod::OK
  action step = ok' = ok
  val inv = ok
}
EOF

OUT_12_1="$("$QUINT_CACHED" --seed=0x55 --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry.qnt")"
[[ "$OUT_12_1" == QUINT\ RUN\ * ]] || { echo "FAIL [R3-012]: expected QUINT RUN, got: $OUT_12_1" >&2; exit 1; }
OUT_12_2="$("$QUINT_CACHED" --seed=0x55 --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry.qnt")"
[[ "$OUT_12_2" == QUINT\ CACHED\ * ]] || { echo "FAIL [R3-012]: expected QUINT CACHED, got: $OUT_12_2" >&2; exit 1; }

# Flip ONLY `dep.qnt` to false while extensionless `dep` stays true -> MUST invalidate and FAIL!
cat > "$R312_DIR/dep.qnt" <<'EOF'
module DepMod {
  pure val OK: bool = false
}
EOF
assert_fail "R3-012-flip-dep-qnt-warm-invalidates" \
  "$QUINT_CACHED" --seed=0x55 --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry.qnt"
assert_fail "R3-012-flip-dep-qnt-nocache" \
  "$QUINT_CACHED" --seed=0x55 --no-cache --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry.qnt"

# Restore `dep.qnt` to true and corrupt extensionless `dep` -> Quint uses `dep.qnt`, so warm & fresh PASS!
cat > "$R312_DIR/dep.qnt" <<'EOF'
module DepMod {
  pure val OK: bool = true
}
EOF
cat > "$R312_DIR/dep" <<'EOF'
not valid quint at all {{{
EOF
OUT_12_3="$("$QUINT_CACHED" --seed=0x55 --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry.qnt")"
[[ "$OUT_12_3" == QUINT\ CACHED\ * ]] || { echo "FAIL [R3-012]: expected QUINT CACHED when only unused extensionless dep changed, got: $OUT_12_3" >&2; exit 1; }
OUT_12_4="$("$QUINT_CACHED" --seed=0x55 --no-cache --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry.qnt")"
[[ "$OUT_12_4" == QUINT\ RUN\ * ]] || { echo "FAIL [R3-012]: fresh Quint run failed unexpectedly: $OUT_12_4" >&2; exit 1; }

# Ambiguous `.qnt`-suffixed import target must bypass cache safely (fail closed, matching Quint).
cat > "$R312_DIR/entry_qnt_suffix.qnt" <<'EOF'
module entry_qnt_suffix {
  import DepMod from "./dep.qnt"
  var ok: bool
  action init = ok' = DepMod::OK
  action step = ok' = ok
  val inv = ok
}
EOF
R312_AMBIG_LOG="$TMPD/r3_012_ambig.log"
set +e
"$QUINT_CACHED" --seed=0x55 --max-samples=10 --max-steps=2 --invariant=inv "$R312_DIR/entry_qnt_suffix.qnt" >"$R312_AMBIG_LOG" 2>&1
rc_amb=$?
set -e
if [[ "$rc_amb" -eq 0 ]]; then
  echo "FAIL [R3-012]: expected ambiguous .qnt-suffixed import to fail (matching Quint)" >&2
  exit 1
fi
if ! grep -Fq "uncached: ambiguous .qnt-suffixed import './dep.qnt'" "$R312_AMBIG_LOG"; then
  echo "FAIL [R3-012]: expected bypass reason for ambiguous .qnt suffix, got:" >&2
  cat "$R312_AMBIG_LOG" >&2
  exit 1
fi
echo "PASS [R3-012]: import resolution matches Quint exactly when extensionless and .qnt files coexist"

# ==============================================================================
# R3-023: Ignored Quint named test fails gate (never cached green!)
# ==============================================================================
echo "=== R3-023: Ignored named test fails under --no-cache and warm, never cached ==="
R323_DIR="$TMPD/r3_023"
mkdir -p "$R323_DIR"
cat > "$R323_DIR/ign_spec.qnt" <<'EOF'
module ign_spec {
  var x: int
  action init = x' = 0
  action step = x' = x + 1
  val inv_ok = x >= 0
  run passCaseTest = init.then(step).expect(x == 1)
  val ignoredCaseTest = 42
}
EOF

# Snapshot cache entry count before running ignored tests
ENTRIES_BEFORE="$(find "$KPROVE_CACHE_DIR/quint/entries" -name '*.ok' 2>/dev/null | wc -l | tr -d ' ')"

IGN_ERR_NC="$TMPD/r3_023_nc.log"
set +e
"$QUINT_CACHED" --backend=typescript --seed=0x77 --no-cache --max-samples=5 --test=ignoredCaseTest "$R323_DIR/ign_spec.qnt" >"$IGN_ERR_NC" 2>&1
rc_ign_nc=$?
set -e
if [[ "$rc_ign_nc" -eq 0 ]]; then
  echo "FAIL [R3-023]: ignored named test unexpectedly passed under --no-cache!" >&2
  cat "$IGN_ERR_NC" >&2
  exit 1
fi
if ! grep -Fq "ignored test(s)" "$IGN_ERR_NC"; then
  echo "FAIL [R3-023]: expected explicit ignored test diagnostic under --no-cache, got:" >&2
  cat "$IGN_ERR_NC" >&2
  exit 1
fi

# Cache-enabled run 1 & run 2 MUST BOTH FAIL and MUST write ZERO cache entries!
assert_fail "R3-023-ignored-named-test-cache-run1" \
  "$QUINT_CACHED" --backend=typescript --seed=0x77 --max-samples=5 --test=ignoredCaseTest "$R323_DIR/ign_spec.qnt"
assert_fail "R3-023-ignored-named-test-cache-run2" \
  "$QUINT_CACHED" --backend=typescript --seed=0x77 --max-samples=5 --test=ignoredCaseTest "$R323_DIR/ign_spec.qnt"

# Mixed --test-match matching 1 passing + 1 ignored MUST ALSO FAIL!
assert_fail "R3-023-test-match-with-ignored-fails" \
  "$QUINT_CACHED" --backend=typescript --seed=0x77 --max-samples=5 --test-match='CaseTest$' "$R323_DIR/ign_spec.qnt"

ENTRIES_AFTER="$(find "$KPROVE_CACHE_DIR/quint/entries" -name '*.ok' 2>/dev/null | wc -l | tr -d ' ')"
if [[ "$ENTRIES_BEFORE" != "$ENTRIES_AFTER" ]]; then
  echo "FAIL [R3-023]: ignored test run wrote a cache entry (${ENTRIES_BEFORE} -> ${ENTRIES_AFTER})!" >&2
  exit 1
fi

# Positive control: valid passing named test passes and caches cleanly!
OUT_23_OK1="$("$QUINT_CACHED" --backend=typescript --seed=0x77 --max-samples=5 --test=passCaseTest "$R323_DIR/ign_spec.qnt")"
[[ "$OUT_23_OK1" == QUINT\ RUN\ * ]] || { echo "FAIL [R3-023]: positive control expected QUINT RUN, got: $OUT_23_OK1" >&2; exit 1; }
OUT_23_OK2="$("$QUINT_CACHED" --backend=typescript --seed=0x77 --max-samples=5 --test=passCaseTest "$R323_DIR/ign_spec.qnt")"
[[ "$OUT_23_OK2" == QUINT\ CACHED\ * ]] || { echo "FAIL [R3-023]: positive control expected QUINT CACHED, got: $OUT_23_OK2" >&2; exit 1; }
echo "PASS [R3-023]: ignored named tests and mixed matches rejected under --no-cache and warm with zero cache writes"

# ==============================================================================
# R3-024: --max-samples=0 / --max-steps=0 rejected before running or caching
# ==============================================================================
echo "=== R3-024: Zero/invalid max-samples and max-steps rejected before execution ==="
R324_DIR="$TMPD/r3_024"
mkdir -p "$R324_DIR"
cat > "$R324_DIR/broken.qnt" <<'EOF'
module broken {
  var x: int
  action init = x' = 0
  action step = x' = x + 1
  val inv = x < 0
}
EOF

assert_fail "R3-024-reject-max-samples-0" \
  "$QUINT_CACHED" --seed=0x88 --max-samples=0 --max-steps=5 --invariant=inv "$R324_DIR/broken.qnt"
assert_fail "R3-024-reject-max-steps-0" \
  "$QUINT_CACHED" --seed=0x88 --max-samples=10 --max-steps=0 --invariant=inv "$R324_DIR/broken.qnt"
assert_fail "R3-024-reject-max-samples-negative" \
  "$QUINT_CACHED" --seed=0x88 --max-samples=-5 --max-steps=5 --invariant=inv "$R324_DIR/broken.qnt"
assert_fail "R3-024-reject-max-samples-nonint" \
  "$QUINT_CACHED" --seed=0x88 --max-samples=abc --max-steps=5 --invariant=inv "$R324_DIR/broken.qnt"

cat > "$R324_DIR/bad_samples_manifest.tsv" <<'EOF'
broken.qnt	inv	-	0	5
EOF
assert_fail "R3-024-reject-manifest-samples-0" \
  "$QUINT_CACHED" --manifest="$R324_DIR/bad_samples_manifest.tsv"

# Real positive sample count catches the violated invariant!
assert_fail "R3-024-real-samples-catch-violation" \
  "$QUINT_CACHED" --seed=0x88 --max-samples=10 --max-steps=2 --invariant=inv "$R324_DIR/broken.qnt"
echo "PASS [R3-024]: zero/invalid sample & step counts rejected before execution and real runs catch violations"

# ==============================================================================
# R4-019: Explicit deterministic seed resolved & recorded in cache key & receipt
# ==============================================================================
echo "=== R4-019: Unseeded runs generate distinct recorded seeds; explicit seeds hit cache ==="
R419_DIR="$TMPD/r4_019"
mkdir -p "$R419_DIR"
cat > "$R419_DIR/seed_spec.qnt" <<'EOF'
module seed_spec {
  var x: int
  action init = x' = 0
  action step = x' = x + 1
  val inv = x >= 0
}
EOF

# Two unseeded runs MUST generate distinct explicit seeds, execute freshly, and record receipts.
U1="$("$QUINT_CACHED" --max-samples=10 --max-steps=3 --invariant=inv "$R419_DIR/seed_spec.qnt")"
U2="$("$QUINT_CACHED" --max-samples=10 --max-steps=3 --invariant=inv "$R419_DIR/seed_spec.qnt")"
echo "  unseeded 1: $U1"
echo "  unseeded 2: $U2"
[[ "$U1" == QUINT\ RUN\ * ]] || { echo "FAIL [R4-019]: expected unseeded run 1 to execute freshly, got: $U1" >&2; exit 1; }
[[ "$U2" == QUINT\ RUN\ * ]] || { echo "FAIL [R4-019]: expected unseeded run 2 to execute freshly (no cross-reuse), got: $U2" >&2; exit 1; }

S1="$(extract_seed "$U1")"
S2="$(extract_seed "$U2")"
H1="$(extract_sha "$U1")"
H2="$(extract_sha "$U2")"
if [[ -z "$S1" || -z "$S2" || "$S1" == "$S2" || "$H1" == "$H2" ]]; then
  echo "FAIL [R4-019]: expected distinct non-empty seeds and cache keys (S1=$S1 S2=$S2 H1=$H1 H2=$H2)" >&2
  exit 1
fi

RECEIPT_1="$KPROVE_CACHE_DIR/quint/entries/${H1}.ok"
for field in "schema=quint-cache-v3" "effective_main=seed_spec" "effective_seed=${S1}" "seed_source=generated"; do
  if ! grep -Fqx "$field" "$RECEIPT_1"; then
    echo "FAIL [R4-019]: receipt missing '$field':" >&2
    cat "$RECEIPT_1" >&2
    exit 1
  fi
done

# Replaying with the exact recorded seed from run 1 hits cache deterministically!
U1_REPLAY="$("$QUINT_CACHED" --seed="$S1" --max-samples=10 --max-steps=3 --invariant=inv "$R419_DIR/seed_spec.qnt")"
echo "  replay S1 : $U1_REPLAY"
[[ "$U1_REPLAY" == "QUINT CACHED [${H1}] seed=${S1}" ]] || { echo "FAIL [R4-019]: replay with S1 did not hit exact cached entry: $U1_REPLAY" >&2; exit 1; }

# Explicit seeds: same seed (hex or equivalent decimal) hits cache; different seed gets distinct key & receipt.
E1="$("$QUINT_CACHED" --seed=0x1111 --max-samples=10 --max-steps=3 --invariant=inv "$R419_DIR/seed_spec.qnt")"
E1_HIT="$("$QUINT_CACHED" --seed=4369 --max-samples=10 --max-steps=3 --invariant=inv "$R419_DIR/seed_spec.qnt")"
E2="$("$QUINT_CACHED" --seed=0x2222 --max-samples=10 --max-steps=3 --invariant=inv "$R419_DIR/seed_spec.qnt")"
EH1="$(extract_sha "$E1")"
EH1_HIT="$(extract_sha "$E1_HIT")"
EH2="$(extract_sha "$E2")"
[[ "$E1" == QUINT\ RUN\ * ]] || { echo "FAIL [R4-019]: expected E1 QUINT RUN, got: $E1" >&2; exit 1; }
[[ "$E1_HIT" == QUINT\ CACHED\ * && "$EH1" == "$EH1_HIT" ]] || { echo "FAIL [R4-019]: expected normalized decimal 4369 == 0x1111 cache hit, got: $E1_HIT" >&2; exit 1; }
[[ "$E2" == QUINT\ RUN\ * && "$EH2" != "$EH1" ]] || { echo "FAIL [R4-019]: expected distinct key for 0x2222 vs 0x1111, got: $E2" >&2; exit 1; }

RECEIPT_E1="$KPROVE_CACHE_DIR/quint/entries/${EH1}.ok"
if ! grep -Fqx "effective_seed=0x1111" "$RECEIPT_E1" || ! grep -Fqx "seed_source=explicit" "$RECEIPT_E1"; then
  echo "FAIL [R4-019]: explicit seed receipt malformed:" >&2
  cat "$RECEIPT_E1" >&2
  exit 1
fi
echo "PASS [R4-019]: effective_seed recorded in key and receipt; unseeded runs fresh, explicit seeds reproducible"

echo "=== ALL K8, R2-018, R3-011, R3-012, R3-023, R3-024 & R4-019 QUINT CACHE TESTS PASSED ==="
