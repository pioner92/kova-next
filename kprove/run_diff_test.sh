#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "usage: $0 <file.kova>"
  exit 2
fi

SRC="$1"
KPROVE="/Users/alex/Documents/lang/kprove/kova-out/release/kprove"
TMPDIR="$(mktemp -d /tmp/kprove_diff_XXXXXX)"
trap 'rm -rf "$TMPDIR"' EXIT

echo "=== 1. Formal SMT proof ($SRC) ==="
"$KPROVE" "$SRC"

mkdir -p "$TMPDIR/src"
cat > "$TMPDIR/kova.toml" << 'EOF'
name = "kprove_diff_pkg"
version = "0.1.0"
EOF
cp "$SRC" "$TMPDIR/src/subject.kova"

echo "=== 2. Generating property tests from //@ contracts ==="
"$KPROVE" --emit-tests="$TMPDIR/src/subject_prop.test.kova" "$TMPDIR/src/subject.kova"

echo "=== 3. Differential run: kova test --sanitize ==="
(cd "$TMPDIR" && kova test --sanitize)

echo "=== 4. Differential run: kova test --release ==="
(cd "$TMPDIR" && kova test --release)

echo "=== DIFFERENTIAL PASS (SMT + --sanitize + --release agree!) ==="
