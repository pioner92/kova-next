#!/usr/bin/env bash
# Real ARM64 native regression suite: proof-derived and wrapping integer fusion only.
# Usage: run_tests.sh KOVA_PROVED KPROVE [OUTPUT_DIRECTORY]
set -euo pipefail
# Do not allow a caller-provided certificate to affect the checked lane.
unset KOVA_PROVED_CERT KOVA_PROVED_LOG
[[ $(uname -s) == Darwin && $(uname -m) == arm64 ]] || { echo 'Requires macOS ARM64' >&2; exit 2; }
D=$(cd "$(dirname "$0")" && pwd)
KOVA=$(realpath "$1"); KPROVE=$(realpath "$2")
if [[ $# -ge 3 ]]; then OUT=$3; mkdir -p "$OUT"; else OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT; fi
OUT=$(realpath "$OUT")
cd "$D/probe"
"$KPROVE" --solver=both --no-cache --audit-callers --summary --emit-proof-cert="$OUT/probe.kproof" --package .
"$KOVA" build --release --no-cache --out-dir="$OUT/checked" .
KOVA_PROVED_CERT="$OUT/probe.kproof" KOVA_PROVED_LOG=1 "$KOVA" build --release --no-cache --out-dir="$OUT/proved" .
clang -O3 validate.c -o "$OUT/validate"
for m in checked proved; do
  "$OUT/validate" "$OUT/$m/libmadd_probe.dylib"
  otool -tvV "$OUT/$m/libmadd_probe.dylib" >"$OUT/$m/asm.txt"
done
python3 "$D/verify_codegen.py" "$OUT"
cd "$D/negative"
"$KOVA" build --release --no-cache --out-dir="$OUT/negative" .
clang -O3 run.c -o "$OUT/negative-run"
"$OUT/negative-run" "$OUT/negative/libmadd_negative.dylib" x
ulimit -c 0
for case in m a; do
  if "$OUT/negative-run" "$OUT/negative/libmadd_negative.dylib" "$case" >"$OUT/negative-$case.log" 2>&1; then echo "ERROR: overflow $case failed to panic" >&2; exit 1; fi
  grep -qi 'integer overflow' "$OUT/negative-$case.log"
done
echo 'PASS: checked multiplication and addition overflow preserved'
cd "$D/spill"
"$KOVA" build --release --no-cache --out-dir="$OUT/spill" .
clang -O3 validate.c -o "$OUT/spill-validate"
"$OUT/spill-validate" "$OUT/spill/libmadd_spill.dylib"
