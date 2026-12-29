#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE_BIN:-/Users/alex/Documents/lang/kprove/kova-out/release/kprove}"

echo "=== 1. Generate & build C++20 bridge (normal + sanitize) ==="
python3 "$ROOT/kbind.py" \
  --header "$ROOT/example/cpp/kv_engine.hpp" \
  --name kv_engine \
  --out-dir "$ROOT/example/pkg" \
  --cpp-src "$ROOT/example/cpp/kv_engine.cpp" \
  --build

python3 "$ROOT/kbind.py" \
  --header "$ROOT/example/cpp/kv_engine.hpp" \
  --name kv_engine \
  --out-dir "$ROOT/example/pkg" \
  --cpp-src "$ROOT/example/cpp/kv_engine.cpp" \
  --build --sanitize

echo "=== 2. kova check + kova test --sanitize (ASan/LSan/UBSan across Kova + C++) ==="
(cd "$ROOT/example/pkg" && LIBRARY_PATH="$PWD/lib" kova check && LIBRARY_PATH="$PWD/lib_san" kova test --sanitize)

echo "=== 3. kova test --release ==="
(cd "$ROOT/example/pkg" && LIBRARY_PATH="$PWD/lib" kova test --release)

echo "=== 4. kprove --audit-callers on generated Kova wrapper ==="
"$KPROVE" --audit-callers "$ROOT/example/pkg/src/kv_engine.kova"

echo "=== KBIND END-TO-END PASS ==="
