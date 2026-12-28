#!/usr/bin/env bash
set -euo pipefail

# Resolve repository and benchmark roots relative to this script (zero hardcoded paths).
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BENCH_DIR="$ROOT/bench"
DATA="$BENCH_DIR/data/logs.jsonl"
RES="${BENCH_RESULTS_DIR:-$BENCH_DIR/results}"
ONLY_INCREMENTAL=0

while (($# > 0)); do
  case "$1" in
    --incremental-only)
      ONLY_INCREMENTAL=1
      shift
      ;;
    -h|--help)
      cat >&2 <<'EOF'
Usage: bench/run.sh [--incremental-only]

Options:
  --incremental-only   Run only the isolated Section 7 (no-op vs fresh incremental edit)
                       verification and benchmark inside a temporary workspace.
Environment:
  BENCH_RESULTS_DIR    Override output directory (default: <repo>/bench/results)
  SKIP_RUNTIME=1       Skip Section 3 hyperfine runtime benchmarks
  BENCH_INC_RUNS=N     Number of hyperfine runs in Section 7 (default: 10)
  BENCH_INC_WARMUP=N   Number of hyperfine warmup runs in Section 7 (default: 2)
EOF
      exit 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

mkdir -p "$RES"

# Isolate ALL mutating benchmark steps inside a temporary workspace so running from any
# clone or copy never modifies files under the repository checkout.
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

KOVA_WORK="$WORK/kova"
KOVA_NC_WORK="$WORK/kova_nochecks"
MULTI_KOVA="$WORK/multi_kova"
MULTI_RUST="$WORK/multi_rust"
TMP_BIN="$WORK/bin"
mkdir -p "$TMP_BIN"

echo "=== Generating isolated 20-module benchmark projects in $WORK ==="
python3 "$BENCH_DIR/gen_multi.py" --out-dir "$WORK" >/dev/null

# Helper: assert Kova test execution counts so incremental benchmarks never silently
# measure 100% cache hits as fresh edits (R2-019).
VERIFY_KOVA_COUNTS="$WORK/verify_kova_counts.py"
cat > "$VERIFY_KOVA_COUNTS" <<'PY'
import re
import subprocess
import sys

# Usage: verify_kova_counts.py <cwd> <cache_dir> <min_executed> <max_cached> <expected_passed> [kova test args...]
cwd = sys.argv[1]
cache_dir = sys.argv[2]
min_executed = int(sys.argv[3])
max_cached = int(sys.argv[4])
expected_passed = int(sys.argv[5])
extra_args = sys.argv[6:]

env = dict(**__import__("os").environ)
env["XDG_CACHE_HOME"] = cache_dir

proc = subprocess.run(
    ["kova", "test", *extra_args],
    cwd=cwd,
    env=env,
    capture_output=True,
    text=True,
)
if proc.returncode != 0:
    sys.stderr.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    raise SystemExit(f"kova test failed with exit code {proc.returncode}")

lines = proc.stdout.splitlines()
executed = sum(1 for ln in lines if ln.startswith("pass  "))
cached = sum(1 for ln in lines if ln.startswith("cached  "))
total_passed = executed + cached

# Cross-check summary line if present.
summary = lines[-1] if lines else ""
m_passed = re.search(r"(\d+)\s+passed", summary)
if m_passed:
    assert int(m_passed.group(1)) == expected_passed, (
        f"expected {expected_passed} passed in summary, got: {summary!r}"
    )

assert total_passed == expected_passed, (
    f"expected {expected_passed} total passed test lines, got {total_passed} "
    f"(executed={executed}, cached={cached}); summary={summary!r}"
)
assert executed >= min_executed, (
    f"POSTCONDITION FAILED: expected >= {min_executed} freshly executed (non-cached) tests, "
    f"got executed={executed}, cached={cached}; summary={summary!r}"
)
assert cached <= max_cached, (
    f"POSTCONDITION FAILED: expected <= {max_cached} cached tests, "
    f"got executed={executed}, cached={cached}; summary={summary!r}"
)
print(f"VERIFIED kova test {' '.join(extra_args) or '(all)'}: executed={executed}, cached={cached}, passed={total_passed}")
PY

run_section_7_incremental() {
  echo "=== 7. Isolated no-op (100% cached) vs fresh incremental edit in m10 (20 modules, 100 tests) ==="

  local inc_cache="$WORK/inc_kova_cache"
  local inc_runs="${BENCH_INC_RUNS:-10}"
  local inc_warmup="${BENCH_INC_WARMUP:-2}"
  mkdir -p "$inc_cache"

  # Fresh per-run random 48-bit salt ensures constants can never collide across runs.
  local run_nonce
  run_nonce="$(python3 -c 'import secrets; print(secrets.randbelow(1 << 48) + (1 << 48))')"

  # Prime both isolated projects once.
  (cd "$MULTI_KOVA" && XDG_CACHE_HOME="$inc_cache" kova check >/dev/null && XDG_CACHE_HOME="$inc_cache" kova test >/dev/null)
  (cd "$MULTI_RUST" && cargo test >/dev/null 2>&1)

  # 7a. Verify and measure no-op (100% cache hit) separately from incremental edits.
  python3 "$VERIFY_KOVA_COUNTS" "$MULTI_KOVA" "$inc_cache" 0 100 100
  local noop_out
  noop_out="$(cd "$MULTI_KOVA" && XDG_CACHE_HOME="$inc_cache" kova test)"
  local noop_cached
  noop_cached="$(printf '%s\n' "$noop_out" | grep -c '^cached  ' || true)"
  if [[ "$noop_cached" -ne 100 ]]; then
    echo "ERROR: expected 100/100 cached hits on no-op run, got $noop_cached" >&2
    exit 1
  fi
  echo "VERIFIED no-op warm run: executed=0, cached=$noop_cached"

  hyperfine --style=basic --shell=default --warmup 1 --runs "$inc_runs" \
    --export-json "$RES/noop_test.json" --export-markdown "$RES/noop_test.md" \
    -n "Kova no-op kova test (100% cached)" \
      "cd '$MULTI_KOVA' && XDG_CACHE_HOME='$inc_cache' kova test" \
    -n "Rust no-op cargo test (all 100)" \
      "cd '$MULTI_RUST' && cargo test"

  # 7b. Fresh incremental edit: unique per-run salt + strictly monotonic counter in m10.
  local kova_toggle="$WORK/toggle_kova.py"
  local rust_toggle="$WORK/toggle_rust.py"
  local kova_ctr="$WORK/kova_ctr.txt"
  local rust_ctr="$WORK/rust_ctr.txt"
  echo 0 > "$kova_ctr"
  echo 0 > "$rust_ctr"

  cat > "$kova_toggle" <<PY
import hashlib
import pathlib
import re

ctr_p = pathlib.Path(r"$kova_ctr")
n = int(ctr_p.read_text().strip()) + 1
ctr_p.write_text(str(n))

nonce = $run_nonce
val = (11400714819323277675 ^ ((nonce << 16) | n)) & ((1 << 64) - 1)
p = pathlib.Path(r"$MULTI_KOVA/src/m10/m10.kova")
before = p.read_text()
after, cnt = re.subn(
    r"var s: u64 = seed \^ \d+",
    f"var s: u64 = seed ^ {val}",
    before,
    count=1,
)
assert cnt == 1, "failed to locate seed expression in m10.kova"
assert hashlib.sha256(before.encode()).digest() != hashlib.sha256(after.encode()).digest(), (
    "toggle_kova produced identical file content"
)
p.write_text(after)
PY

  cat > "$rust_toggle" <<PY
import hashlib
import pathlib
import re

ctr_p = pathlib.Path(r"$rust_ctr")
n = int(ctr_p.read_text().strip()) + 1
ctr_p.write_text(str(n))

nonce = $run_nonce
val = (11400714819323277675 ^ ((nonce << 16) | n)) & ((1 << 64) - 1)
p = pathlib.Path(r"$MULTI_RUST/src/m10.rs")
before = p.read_text()
after, cnt = re.subn(
    r"let mut s: u64 = seed \^ \d+u64;",
    f"let mut s: u64 = seed ^ {val}u64;",
    before,
    count=1,
)
assert cnt == 1, "failed to locate seed expression in m10.rs"
assert hashlib.sha256(before.encode()).digest() != hashlib.sha256(after.encode()).digest(), (
    "toggle_rust produced identical file content"
)
p.write_text(after)
PY

  # Pre-hyperfine postcondition check on TWO consecutive unique edits (all 100 & m10-only):
  # m10 edits must execute >=5 tests across all 100 (m10..m13 dependents) and >=2 in m10.
  echo "--- Verifying honest fresh incremental edits (2 consecutive edits) ---"
  python3 "$kova_toggle"
  python3 "$VERIFY_KOVA_COUNTS" "$MULTI_KOVA" "$inc_cache" 5 95 100
  python3 "$kova_toggle"
  python3 "$VERIFY_KOVA_COUNTS" "$MULTI_KOVA" "$inc_cache" 5 95 100
  python3 "$kova_toggle"
  python3 "$VERIFY_KOVA_COUNTS" "$MULTI_KOVA" "$inc_cache" 2 3 5 "src/m10/m10.test.kova"
  python3 "$kova_toggle"
  python3 "$VERIFY_KOVA_COUNTS" "$MULTI_KOVA" "$inc_cache" 2 3 5 "src/m10/m10.test.kova"

  hyperfine --style=basic --shell=default --warmup "$inc_warmup" --runs "$inc_runs" \
    --export-json "$RES/edit_test.json" --export-markdown "$RES/edit_test.md" \
    -n "Kova fresh edit m10 + kova test (all 100)" \
      --prepare "python3 '$kova_toggle'" \
      "cd '$MULTI_KOVA' && XDG_CACHE_HOME='$inc_cache' kova test" \
    -n "Kova fresh edit m10 + kova test src/m10" \
      --prepare "python3 '$kova_toggle'" \
      "cd '$MULTI_KOVA' && XDG_CACHE_HOME='$inc_cache' kova test src/m10/m10.test.kova" \
    -n "Rust fresh edit m10 + cargo test (all 100)" \
      --prepare "python3 '$rust_toggle'" \
      "cd '$MULTI_RUST' && cargo test" \
    -n "Rust fresh edit m10 + cargo test m10::" \
      --prepare "python3 '$rust_toggle'" \
      "cd '$MULTI_RUST' && cargo test m10::"

  # Post-hyperfine postcondition check: confirm subsequent edit still executes non-cached tests.
  python3 "$kova_toggle"
  python3 "$VERIFY_KOVA_COUNTS" "$MULTI_KOVA" "$inc_cache" 5 95 100
}

if [[ "$ONLY_INCREMENTAL" -eq 1 ]]; then
  run_section_7_incremental
  echo "=== ISOLATED INCREMENTAL BENCHMARK COMPLETE ==="
  exit 0
fi

echo "=== 0. Verify multi_kova vs multi_rust output parity (isolated workspace) ==="
(cd "$MULTI_KOVA" && kova build --release >/dev/null)
(cd "$MULTI_RUST" && cargo build --release >/dev/null && cargo build --profile release-size >/dev/null)
KOVA_MULTI_OUT="$("$MULTI_KOVA/kova-out/release/multi_kova")"
RUST_MULTI_OUT="$("$MULTI_RUST/target/release/multi_rust")"
echo "Kova multi: $KOVA_MULTI_OUT"
echo "Rust multi: $RUST_MULTI_OUT"

echo "=== 1. Prepare isolated kova & kova_nochecks (safe-input Stage 4 upper-bound only) ==="
cp -R "$BENCH_DIR/kova" "$KOVA_WORK"
rm -rf "$KOVA_WORK/kova-out"
(cd "$KOVA_WORK" && kova build --release >/dev/null)

mkdir -p "$KOVA_NC_WORK"
cp -R "$BENCH_DIR/kova/src" "$KOVA_NC_WORK/src"
cat > "$KOVA_NC_WORK/kova.toml" <<'EOF'
name = "kova_nochecks"
version = "0.1.0"

[release]
checks = false
EOF
(cd "$KOVA_NC_WORK" && kova build --release >/dev/null)

KOVA="$KOVA_WORK/kova-out/release/kova"
KOVA_NC="$KOVA_NC_WORK/kova-out/release/kova_nochecks"

if [[ -x "$BENCH_DIR/rust/target/release/bench_rust" && -x "$BENCH_DIR/rust/target/release-size/bench_rust" ]]; then
  cp "$BENCH_DIR/rust/target/release/bench_rust" "$TMP_BIN/bench_rust_rel_run"
  cp "$BENCH_DIR/rust/target/release-size/bench_rust" "$TMP_BIN/bench_rust_sz_run"
  RUST="$TMP_BIN/bench_rust_rel_run"
  RUST_SZ="$TMP_BIN/bench_rust_sz_run"
else
  RUST_WORK="$WORK/rust"
  mkdir -p "$RUST_WORK"
  cp "$BENCH_DIR/rust/Cargo.toml" "$RUST_WORK/Cargo.toml"
  if [[ -f "$BENCH_DIR/rust/Cargo.lock" ]]; then
    cp "$BENCH_DIR/rust/Cargo.lock" "$RUST_WORK/Cargo.lock"
  fi
  cp -R "$BENCH_DIR/rust/src" "$RUST_WORK/src"
  (cd "$RUST_WORK" && cargo build --release >/dev/null && cargo build --profile release-size >/dev/null)
  RUST="$RUST_WORK/target/release/bench_rust"
  RUST_SZ="$RUST_WORK/target/release-size/bench_rust"
fi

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
cp "$KOVA" "$TMP_BIN/bench_kova"
cp "$RUST" "$TMP_BIN/bench_rust_rel"
cp "$RUST_SZ" "$TMP_BIN/bench_rust_sz"
cp "$MULTI_KOVA/kova-out/release/multi_kova" "$TMP_BIN/multi_kova"
cp "$MULTI_RUST/target/release/multi_rust" "$TMP_BIN/multi_rust_rel"
cp "$MULTI_RUST/target/release-size/multi_rust" "$TMP_BIN/multi_rust_sz"
strip "$TMP_BIN/bench_kova" "$TMP_BIN/bench_rust_rel" "$TMP_BIN/multi_kova" "$TMP_BIN/multi_rust_rel" 2>/dev/null || true
{
  for f in bench_kova bench_rust_rel bench_rust_sz multi_kova multi_rust_rel multi_rust_sz; do
    sz=$(stat -f%z "$TMP_BIN/$f")
    printf "%-20s %10d bytes (%.1f KiB)\n" "$f" "$sz" "$(awk -v b="$sz" 'BEGIN {printf "%.1f", b/1024}')"
  done
} | tee "$RES/binary_sizes.txt"

echo "=== 6. Cold release build (20-module project, isolated workspace) ==="
hyperfine --style=basic --shell=default --warmup 1 --runs 5 --export-json "$RES/compile_cold.json" --export-markdown "$RES/compile_cold.md" \
  -n "Kova multi cold release (--no-cache)" \
    --prepare "rm -rf '$MULTI_KOVA/kova-out'" \
    "cd '$MULTI_KOVA' && kova build --release --no-cache" \
  -n "Rust multi cold release" \
    --prepare "cd '$MULTI_RUST' && cargo clean" \
    "cd '$MULTI_RUST' && cargo build --release"

run_section_7_incremental

# Regenerate clean isolated projects for Section 8 worktree benchmark.
WT_GEN="$WORK/wt_src"
mkdir -p "$WT_GEN"
python3 "$BENCH_DIR/gen_multi.py" --out-dir "$WT_GEN" >/dev/null

echo "=== 8. 8 parallel git worktrees (disk & wall-clock) ==="
WT_BASE="$WORK/wt_bench"
mkdir -p "$WT_BASE/repo"
cp -R "$WT_GEN/multi_kova" "$WT_BASE/repo/multi_kova"
cp -R "$WT_GEN/multi_rust" "$WT_BASE/repo/multi_rust"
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

# NOTE (Audit Finding #04): Do NOT use a shared CARGO_TARGET_DIR across parallel Rust worktrees
# with distinct semantic edits in the same crate — Cargo can cross-contaminate test binaries across
# worktrees. Always use separate per-worktree `target/` directories for valid Rust worktree timings.
# Each worktree's exit status is checked strictly (nonzero aborts the benchmark run).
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
  echo "  (shared CARGO_TARGET_DIR excluded: unsafe across parallel worktrees with distinct edits)"
} | tee "$RES/worktrees.txt"

echo "=== ALL STAGE 0 BENCHMARKS COMPLETE ==="
