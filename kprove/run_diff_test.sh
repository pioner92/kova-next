#!/usr/bin/env bash
set -euo pipefail

SEED_ARG=""
SKIP_SMT=0
SRC=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --seed=*|--replay=*)
      SEED_ARG="$1"
      shift
      ;;
    --skip-smt)
      SKIP_SMT=1
      shift
      ;;
    *)
      SRC="$1"
      shift
      ;;
  esac
done

if [[ -z "$SRC" ]]; then
  echo "usage: $0 [--seed=<u64>|--replay=<u64>] [--skip-smt] <file.kova>"
  exit 2
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KPROVE="${KPROVE:-$ROOT/kprove/kova-out/release/kprove}"
TMPDIR="$(mktemp -d "${TMPDIR:-/tmp}/kprove_diff_XXXXXX")"
trap 'rm -rf "$TMPDIR"' EXIT

if [[ "$SKIP_SMT" -eq 0 ]]; then
  echo "=== 1. Formal SMT proof ($SRC) ==="
  "$KPROVE" "$SRC"
fi

mkdir -p "$TMPDIR/src"
cat > "$TMPDIR/kova.toml" << 'EOF'
name = "kprove_diff_pkg"
version = "0.1.0"
EOF
cp "$SRC" "$TMPDIR/src/subject.kova"

echo "=== 2. Generating property tests from //@ contracts ${SEED_ARG:+($SEED_ARG)} ==="
if [[ -n "$SEED_ARG" ]]; then
  EMIT_OUT="$("$KPROVE" --emit-tests="$TMPDIR/src/subject_prop.test.kova" "$SEED_ARG" "$TMPDIR/src/subject.kova")"
else
  EMIT_OUT="$("$KPROVE" --emit-tests="$TMPDIR/src/subject_prop.test.kova" "$TMPDIR/src/subject.kova")"
fi
echo "$EMIT_OUT"

# R3-025: Fail closed if 0 tests or 0 assertions were emitted, or if any assertion was untranslated.
GEN_N="$(echo "$EMIT_OUT" | sed -n 's/^EMITTED \([0-9][0-9]*\) differential.*/\1/p' | head -1)"
UNTRANS_N="$(echo "$EMIT_OUT" | sed -n 's/.*untranslated=\([0-9][0-9]*\).*/\1/p' | head -1)"
if [[ -z "$GEN_N" || "$GEN_N" -eq 0 ]]; then
  echo "ERROR: R3-025 gate failed — 0 differential subject tests emitted" >&2
  exit 1
fi
if [[ -n "$UNTRANS_N" && "$UNTRANS_N" -gt 0 ]]; then
  echo "ERROR: R3-025 gate failed — $UNTRANS_N untranslated contract assertion(s)" >&2
  exit 1
fi

EXPECTED_MIN=$((GEN_N + 1))

echo "=== 3. Differential run: kova test --sanitize ==="
set +e
SAN_OUT="$(cd "$TMPDIR" && kova test --sanitize 2>&1)"
SAN_RC=$?
set -e
echo "$SAN_OUT"
if [[ "$SAN_RC" -ne 0 ]]; then
  exit "$SAN_RC"
fi
SAN_PASSED="$(echo "$SAN_OUT" | awk '/ passed/ { for (i=1; i<NF; i++) if ($(i+1) ~ /^passed/ && $i ~ /^[0-9]+$/) v=$i } END { print v }')"
if [[ -z "$SAN_PASSED" || "$SAN_PASSED" -lt "$EXPECTED_MIN" ]]; then
  echo "ERROR: R3-025 gate failed — expected >= $EXPECTED_MIN passed sanitize tests, got '${SAN_PASSED:-0}'" >&2
  exit 1
fi

echo "=== 4. Differential run: kova test --release ==="
set +e
REL_OUT="$(cd "$TMPDIR" && kova test --release 2>&1)"
REL_RC=$?
set -e
echo "$REL_OUT"
if [[ "$REL_RC" -ne 0 ]]; then
  exit "$REL_RC"
fi
REL_PASSED="$(echo "$REL_OUT" | awk '/ passed/ { for (i=1; i<NF; i++) if ($(i+1) ~ /^passed/ && $i ~ /^[0-9]+$/) v=$i } END { print v }')"
if [[ -z "$REL_PASSED" || "$REL_PASSED" -lt "$EXPECTED_MIN" ]]; then
  echo "ERROR: R3-025 gate failed — expected >= $EXPECTED_MIN passed release tests, got '${REL_PASSED:-0}'" >&2
  exit 1
fi

echo "=== DIFFERENTIAL PASS (SMT + --sanitize + --release agree across $GEN_N subject test(s)!) ==="
