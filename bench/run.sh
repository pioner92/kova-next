#!/usr/bin/env bash
set -euo pipefail

ROOT="/Users/alex/Documents/lang/bench"
DATA="$ROOT/data/logs.jsonl"
RES="$ROOT/results"
mkdir -p "$RES"

echo "=== 0. Verify multi_kova vs multi_rust output parity ==="
KOVA_MULTI_OUT=$("$ROOT/multi_kova/kova-out/release/multi_kova" 2>/dev/null || (cd "$ROOT/multi_kova" && kova build --release >/dev/null && ./kova-out/release/multi_kova))
RUST_MULTI_OUT=$("$ROOT/multi_rust/target/release/multi_rust")
echo "Kova multi: $KOVA_MULTI_OUT"
echo "Rust multi: $RUST_MULTI_OUT"

echo "=== 1. Prepare bench/kova_nochecks (safe-input Stage 4 upper-bound only) ==="
rm -rf "$ROOT/kova_nochecks"
mkdir -p "$ROOT/kova_nochecks"
cp -R "$ROOT/kova/src" "$ROOT/kova_nochecks/src"
cat > "$ROOT/kova_nochecks/kova.toml" <<'EOF'
name = "kova_nochecks"
version = "0.1.0"

[release]
checks = false
EOF
(cd "$ROOT/kova_nochecks" && kova build --release >/dev/null)

KOVA="$ROOT/kova/kova-out/release/kova"
KOVA_NC="$ROOT/kova_nochecks/kova-out/release/kova_nochecks"
RUST="$ROOT/rust/target/release/bench_rust"
RUST_SZ="$ROOT/rust/target/release-size/bench_rust"

echo "=== 2. Verify kova_nochecks output parity ==="
diff -u <("$KOVA" jsonl-table "$DATA") <("$KOVA_NC" jsonl-table "$DATA")
diff -u <("$KOVA" tightloop 1000000) <("$KOVA_NC" tightloop 1000000)
echo "kova_nochecks parity OK"

if [[ "${SKIP_RUNTIME:-0}" != "1" ]]; then
echo "=== 3. Runtime benchmarks (hyperfine, 12 runs, 3 warmup, --shell=none) ==="
hyperfine --style=basic --shell=none --warmup 3 --runs 12 --export-json "$RES/runtime_jsonl_std.json" --export-markdown "$RES/runtime_jsonl_std.md" \
  -n "Kova (std Map)" "$KOVA jsonl-std $DATA" \
  -n "Kova (std Map, checks=false)" "$KOVA_NC jsonl-std $DATA" \
  -n "Rust (std HashMap SipHash)" "$RUST jsonl-std $DATA" \
  -n "Rust (HashMap FnvHasher)" "$RUST jsonl-fnv-map $DATA"

hyperfine --style=basic --shell=none --warmup 3 --runs 12 --export-json "$RES/runtime_jsonl_table.json" --export-markdown "$RES/runtime_jsonl_table.md" \
  -n "Kova (FNV table)" "$KOVA jsonl-table $DATA" \
  -n "Kova (FNV table, checks=false)" "$KOVA_NC jsonl-table $DATA" \
  -n "Rust (FNV table)" "$RUST jsonl-table $DATA"

hyperfine --style=basic --shell=none --warmup 3 --runs 12 --export-json "$RES/runtime_tightloop.json" --export-markdown "$RES/runtime_tightloop.md" \
  -n "Kova (tightloop)" "$KOVA tightloop 1000000" \
  -n "Kova (tightloop, checks=false)" "$KOVA_NC tightloop 1000000" \
  -n "Rust (tightloop)" "$RUST tightloop 1000000"
fi

echo "=== 4. Peak RSS (/usr/bin/time -l) ==="
measure_rss() {
  local label="$1"
  shift
  local rss
  rss=$(/usr/bin/time -l "$@" 2>&1 >/dev/null | awk '/maximum resident set size/ {print $1}')
  printf "%-32s %12d bytes (%.2f MiB)\n" "$label" "$rss" "$(awk -v b="$rss" 'BEGIN {printf "%.2f", b/1048576}')"
}
{
  measure_rss "Kova jsonl-table" "$KOVA" jsonl-table "$DATA"
  measure_rss "Rust jsonl-table" "$RUST" jsonl-table "$DATA"
  measure_rss "Kova tightloop 1M" "$KOVA" tightloop 1000000
  measure_rss "Rust tightloop 1M" "$RUST" tightloop 1000000
} | tee "$RES/rss.txt"

echo "=== 5. Stripped binary sizes ==="
(cd "$ROOT/multi_kova" && kova build --release >/dev/null)
(cd "$ROOT/multi_rust" && cargo build --release >/dev/null && cargo build --profile release-size >/dev/null)
TMP_BIN=$(mktemp -d)
trap 'rm -rf "$TMP_BIN"' EXIT
cp "$KOVA" "$TMP_BIN/bench_kova"
cp "$RUST" "$TMP_BIN/bench_rust_rel"
cp "$RUST_SZ" "$TMP_BIN/bench_rust_sz"
cp "$ROOT/multi_kova/kova-out/release/multi_kova" "$TMP_BIN/multi_kova"
cp "$ROOT/multi_rust/target/release/multi_rust" "$TMP_BIN/multi_rust_rel"
cp "$ROOT/multi_rust/target/release-size/multi_rust" "$TMP_BIN/multi_rust_sz"
strip "$TMP_BIN/bench_kova" "$TMP_BIN/bench_rust_rel" "$TMP_BIN/multi_kova" "$TMP_BIN/multi_rust_rel" 2>/dev/null || true
{
  for f in bench_kova bench_rust_rel bench_rust_sz multi_kova multi_rust_rel multi_rust_sz; do
    sz=$(stat -f%z "$TMP_BIN/$f")
    printf "%-20s %10d bytes (%.1f KiB)\n" "$f" "$sz" "$(awk -v b="$sz" 'BEGIN {printf "%.1f", b/1024}')"
  done
} | tee "$RES/binary_sizes.txt"

echo "=== 6. Cold release build (20-module project) ==="
hyperfine --style=basic --shell=default --warmup 1 --runs 5 --export-json "$RES/compile_cold.json" --export-markdown "$RES/compile_cold.md" \
  -n "Kova multi cold release (--no-cache)" \
    --prepare "rm -rf $ROOT/multi_kova/kova-out" \
    "cd $ROOT/multi_kova && kova build --release --no-cache" \
  -n "Rust multi cold release" \
    --prepare "cd $ROOT/multi_rust && cargo clean" \
    "cd $ROOT/multi_rust && cargo build --release"

echo "=== 7. Edit 1 line in m10 (unique semantic edit per run!) + run tests (20 modules, 100 tests) ==="
python3 "$ROOT/gen_multi.py" >/dev/null
(cd "$ROOT/multi_kova" && kova check >/dev/null && kova test >/dev/null)
(cd "$ROOT/multi_rust" && cargo test >/dev/null 2>&1)

# Helper scripts: inject a strictly monotonic unique semantic constant in build_records_10
# so content-addressed caches CANNOT replay an earlier run's test results!
KOVA_TOGGLE="$TMP_BIN/toggle_kova.py"
RUST_TOGGLE="$TMP_BIN/toggle_rust.py"
KOVA_CTR="$TMP_BIN/kova_ctr.txt"
RUST_CTR="$TMP_BIN/rust_ctr.txt"
echo 1 > "$KOVA_CTR"
echo 1 > "$RUST_CTR"

cat > "$KOVA_TOGGLE" <<PY
import pathlib, re
ctr_p = pathlib.Path("$KOVA_CTR")
n = int(ctr_p.read_text().strip()) + 1
ctr_p.write_text(str(n))
p = pathlib.Path("/Users/alex/Documents/lang/bench/multi_kova/src/m10/m10.kova")
s = p.read_text()
s2, cnt = re.subn(r"var s: u64 = seed \^ \d+", f"var s: u64 = seed ^ {11400714819323277675 + n}", s, count=1)
assert cnt == 1
p.write_text(s2)
PY

cat > "$RUST_TOGGLE" <<PY
import pathlib, re
ctr_p = pathlib.Path("$RUST_CTR")
n = int(ctr_p.read_text().strip()) + 1
ctr_p.write_text(str(n))
p = pathlib.Path("/Users/alex/Documents/lang/bench/multi_rust/src/m10.rs")
s = p.read_text()
s2, cnt = re.subn(r"let mut s: u64 = seed \^ \d+u64;", f"let mut s: u64 = seed ^ {11400714819323277675 + n}u64;", s, count=1)
assert cnt == 1
p.write_text(s2)
PY

# Sanity check: print actual Kova test summary on 1 unique edit
python3 "$KOVA_TOGGLE"
echo "--- Kova single unique semantic edit output ---"
(cd "$ROOT/multi_kova" && kova test | tail -n 5)

hyperfine --style=basic --shell=default --warmup 2 --runs 10 --export-json "$RES/edit_test.json" --export-markdown "$RES/edit_test.md" \
  -n "Kova unique edit m10 + kova test (all 100)" \
    --prepare "python3 $KOVA_TOGGLE" \
    "cd $ROOT/multi_kova && kova test" \
  -n "Kova unique edit m10 + kova test src/m10" \
    --prepare "python3 $KOVA_TOGGLE" \
    "cd $ROOT/multi_kova && kova test src/m10/m10.test.kova" \
  -n "Rust unique edit m10 + cargo test (all 100)" \
    --prepare "python3 $RUST_TOGGLE" \
    "cd $ROOT/multi_rust && cargo test" \
  -n "Rust unique edit m10 + cargo test m10::" \
    --prepare "python3 $RUST_TOGGLE" \
    "cd $ROOT/multi_rust && cargo test m10::"

# Restore clean generated files after toggle
python3 "$ROOT/gen_multi.py" >/dev/null
(cd "$ROOT/multi_kova" && kova check >/dev/null)

echo "=== 8. 8 parallel git worktrees (disk & wall-clock) ==="
WT_BASE="$TMP_BIN/wt_bench"
mkdir -p "$WT_BASE/repo"
cp -R "$ROOT/multi_kova" "$WT_BASE/repo/multi_kova"
cp -R "$ROOT/multi_rust" "$WT_BASE/repo/multi_rust"
rm -rf "$WT_BASE/repo/multi_kova/kova-out" "$WT_BASE/repo/multi_rust/target"
(
  cd "$WT_BASE/repo"
  git init -q
  git config user.email "bench@local"
  git config user.name "bench"
  git add .
  git commit -qm "init"
  for i in 1 2 3 4 5 6 7 8; do
    git worktree add -q -b "wt-$i" "$WT_BASE/wt-$i"
    # Distinct unique semantic 1-line edit in each worktree (positive fits signed 64-bit!)
    sed -i '' "s/var s: u64 = seed \^ [0-9]*/var s: u64 = seed ^ $((1000000000 + i * 97))/" "$WT_BASE/wt-$i/multi_kova/src/m10/m10.kova"
    sed -i '' "s/let mut s: u64 = seed \^ [0-9]*u64;/let mut s: u64 = seed ^ $((1000000000 + i * 97))u64;/" "$WT_BASE/wt-$i/multi_rust/src/m10.rs"
  done
)

# Measure Kova 8 worktrees (isolated XDG_CACHE_HOME so we measure exact cache footprint too!)
KOVA_CACHE="$WT_BASE/kova_cache"
mkdir -p "$KOVA_CACHE"
T0=$(python3 -c 'import time; print(time.monotonic())')
PIDS=()
for i in 1 2 3 4 5 6 7 8; do
  (cd "$WT_BASE/wt-$i/multi_kova" && XDG_CACHE_HOME="$KOVA_CACHE" kova test >/dev/null) &
  PIDS+=($!)
done
for pid in "${PIDS[@]}"; do wait "$pid"; done
T1=$(python3 -c 'import time; print(time.monotonic())')
KOVA_WT_SEC=$(python3 -c "print(f'{$T1 - $T0:.2f}')")
KOVA_WT_OUT_KB=$(find "$WT_BASE" -maxdepth 3 -name "kova-out" -exec du -sk {} + 2>/dev/null | awk '{s+=$1} END {print s+0}')
KOVA_CACHE_KB=$(du -sk "$KOVA_CACHE" | awk '{print $1}')

# Also measure Kova 8 worktrees release build
T0=$(python3 -c 'import time; print(time.monotonic())')
PIDS=()
for i in 1 2 3 4 5 6 7 8; do
  (cd "$WT_BASE/wt-$i/multi_kova" && XDG_CACHE_HOME="$KOVA_CACHE" kova build --release >/dev/null) &
  PIDS+=($!)
done
for pid in "${PIDS[@]}"; do wait "$pid"; done
T1=$(python3 -c 'import time; print(time.monotonic())')
KOVA_WT_REL_SEC=$(python3 -c "print(f'{$T1 - $T0:.2f}')")
KOVA_WT_REL_KB=$(find "$WT_BASE" -maxdepth 3 -name "kova-out" -exec du -sk {} + 2>/dev/null | awk '{s+=$1} END {print s+0}')
KOVA_CACHE_AFTER_KB=$(du -sk "$KOVA_CACHE" | awk '{print $1}')

# Measure Rust 8 worktrees (separate target/ per worktree — standard Cargo behavior)
T0=$(python3 -c 'import time; print(time.monotonic())')
PIDS=()
for i in 1 2 3 4 5 6 7 8; do
  (cd "$WT_BASE/wt-$i/multi_rust" && cargo test >/dev/null 2>&1) &
  PIDS+=($!)
done
for pid in "${PIDS[@]}"; do wait "$pid"; done
T1=$(python3 -c 'import time; print(time.monotonic())')
RUST_WT_SEP_SEC=$(python3 -c "print(f'{$T1 - $T0:.2f}')")
RUST_WT_SEP_KB=$(du -sk "$WT_BASE"/wt-*/multi_rust/target | awk '{s+=$1} END {print s+0}')

# Also measure Rust 8 worktrees release build (separate target/)
T0=$(python3 -c 'import time; print(time.monotonic())')
PIDS=()
for i in 1 2 3 4 5 6 7 8; do
  (cd "$WT_BASE/wt-$i/multi_rust" && cargo build --release >/dev/null 2>&1) &
  PIDS+=($!)
done
for pid in "${PIDS[@]}"; do wait "$pid"; done
T1=$(python3 -c 'import time; print(time.monotonic())')
RUST_WT_REL_SEC=$(python3 -c "print(f'{$T1 - $T0:.2f}')")
RUST_WT_REL_KB=$(du -sk "$WT_BASE"/wt-*/multi_rust/target | awk '{s+=$1} END {print s+0}')

# Measure Rust 8 worktrees (shared CARGO_TARGET_DIR)
RUST_SHARED="$WT_BASE/rust_shared_target"
mkdir -p "$RUST_SHARED"
T0=$(python3 -c 'import time; print(time.monotonic())')
PIDS=()
for i in 1 2 3 4 5 6 7 8; do
  (cd "$WT_BASE/wt-$i/multi_rust" && CARGO_TARGET_DIR="$RUST_SHARED" cargo test >/dev/null 2>&1) &
  PIDS+=($!)
done
for pid in "${PIDS[@]}"; do wait "$pid"; done
T1=$(python3 -c 'import time; print(time.monotonic())')
RUST_WT_SHARED_SEC=$(python3 -c "print(f'{$T1 - $T0:.2f}')")
RUST_WT_SHARED_KB=$(du -sk "$RUST_SHARED" | awk '{print $1}')

{
  echo "8 parallel git worktrees (20-module project, 100 tests each, distinct semantic edit per worktree):"
  printf "  Kova test (shared cache)       : wall=%ss, kova-out=%d KiB, cache=%d KiB, total=%.2f MiB\n" \
    "$KOVA_WT_SEC" "$KOVA_WT_OUT_KB" "$KOVA_CACHE_KB" "$(awk -v a="$KOVA_WT_OUT_KB" -v b="$KOVA_CACHE_KB" 'BEGIN {printf "%.2f", (a+b)/1024}')"
  printf "  Kova +release (shared cache)   : wall=%ss, kova-out=%d KiB, cache=%d KiB, total=%.2f MiB\n" \
    "$KOVA_WT_REL_SEC" "$KOVA_WT_REL_KB" "$KOVA_CACHE_AFTER_KB" "$(awk -v a="$KOVA_WT_REL_KB" -v b="$KOVA_CACHE_AFTER_KB" 'BEGIN {printf "%.2f", (a+b)/1024}')"
  printf "  Rust test (8 separate target/) : wall=%ss, total=%d KiB (%.2f MiB)\n" \
    "$RUST_WT_SEP_SEC" "$RUST_WT_SEP_KB" "$(awk -v a="$RUST_WT_SEP_KB" 'BEGIN {printf "%.2f", a/1024}')"
  printf "  Rust +release (8 target/)      : wall=%ss, total=%d KiB (%.2f MiB)\n" \
    "$RUST_WT_REL_SEC" "$RUST_WT_REL_KB" "$(awk -v a="$RUST_WT_REL_KB" 'BEGIN {printf "%.2f", a/1024}')"
  printf "  Rust test (shared TARGET_DIR)  : wall=%ss, total=%d KiB (%.2f MiB)\n" \
    "$RUST_WT_SHARED_SEC" "$RUST_WT_SHARED_KB" "$(awk -v a="$RUST_WT_SHARED_KB" 'BEGIN {printf "%.2f", a/1024}')"
} | tee "$RES/worktrees.txt"

echo "=== ALL STAGE 0 BENCHMARKS COMPLETE ==="
