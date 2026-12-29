#!/usr/bin/env bash
# Opt-in, independent external verification. Never changes the checkout.
set -euo pipefail
# Assert-based corpus integrity must be enabled; never use proof-elided native builds.
unset PYTHONOPTIMIZE KOVA_PROVED_CERT
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export KOVA_LANG_ROOT="${KOVA_LANG_ROOT:-$(cd "$here/../.." && pwd)}"
export KOVA_COMPILER="${KOVA_COMPILER:-$KOVA_LANG_ROOT/kova_fork/src_work/kova-out/release/kova_proved}"
export KPROVE="${KPROVE:-$KOVA_LANG_ROOT/kprove/kova-out/release/kprove}"
if [[ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]]; then
  echo 'This validated profile requires macOS ARM64 Clang LP64.' >&2; exit 1
fi
for bin in "$KOVA_COMPILER" "$KPROVE"; do [[ -x "$bin" ]] || { echo "Missing executable: $bin" >&2; exit 1; }; done
for bin in python3 z3 cvc5 /usr/bin/clang; do command -v "$bin" >/dev/null || exit 1; done
work="$(mktemp -d "${TMPDIR:-/tmp}/kova-svcomp.XXXXXX")"
echo "Evidence directory: $work"
cp "$here/"{translate.py,run.py,run_narrowing_profile.py,check_full_signed_category.py,source-sha.json,signedintegeroverflow-regression.json,run_full_signed_gate.sh,test_full_signed_gate.py,fetch.py} "$work/"
cd "$work"
python3 fetch.py
bash run_full_signed_gate.sh replay | tee gate.log
python3 check_full_signed_category.py replay-overflow replay-narrowing > strict-result.json
python3 -m unittest -v test_full_signed_gate.py
echo "Evidence retained at $work"
