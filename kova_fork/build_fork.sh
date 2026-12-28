#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT/.." && pwd)"
KSRC="${KOVA_COMPILER_SRC:-$HOME/.cache/kova/deps/b3-e3a685acdd20098f6b1d9b42b36f01ee5459533d9dd231fbdf458d7fb791edc6-d19c0ec68b3cd2ff}"
CREAD="$LANG_ROOT/vendor/cread/macos-arm64"
WORK="$ROOT/src_work"
KOVA_BIN="$(readlink -f "$(command -v kova)")"
KOVA_RUNTIME="$(dirname "$KOVA_BIN")/kova-runtime"

if [[ ! -d "$KSRC/src" ]]; then
  echo "ERROR: pinned kova_compiler@0.3.1 source not found at $KSRC"
  echo "Run `kova check` inside $LANG_ROOT/kprove first to populate the BLAKE3 dep cache."
  exit 1
fi

echo "=== 1. Preparing fresh Stage 4 Kova fork workspace ($WORK) ==="
rm -rf "$WORK"
mkdir -p "$WORK/cmd/kova_proved"
cp -R "$KSRC"/* "$WORK/"
cp "$ROOT/cmd/kova_proved/main.kova" "$WORK/cmd/kova_proved/main.kova"

echo "=== 2. Applying patches/stage4_proved_m3max.patch ==="
(cd "$WORK" && patch -p1 < "$ROOT/patches/stage4_proved_m3max.patch")

echo "=== 3. Building kova_proved (--release) ==="
(cd "$WORK" && LIBRARY_PATH="$CREAD" CPATH="$CREAD" kova build --release cmd/kova_proved)
ln -sfn "$KOVA_RUNTIME" "$WORK/kova-out/release/kova-runtime"

echo "=== 4. Verifying binary ==="
"$WORK/kova-out/release/kova_proved" --version
echo "Built: $WORK/kova-out/release/kova_proved"
