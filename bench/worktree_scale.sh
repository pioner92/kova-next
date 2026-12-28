#!/usr/bin/env bash
# Parallel git worktree scaling benchmark for Kova + kprove (1 / 3 / 6 / 12 worktrees).
# Measures cold single-flight deduplication, incremental 1-function edit + soundness check,
# warm parallel aq_pilot tests + kprove, and exact disk footprint (worktrees + shared caches).
#
# Usage:
#   ./bench/worktree_scale.sh [N1 N2 ...]   # default: 1 3 6 12
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
Usage: ./bench/worktree_scale.sh [COUNT ...]

Measures parallel git worktree scaling across N simultaneous worktrees (default: 1 3 6 12).
Each series uses a fresh, isolated XDG_CACHE_HOME/KOVA_CACHE_DIR and KPROVE_CACHE_DIR
shared across its N worktrees, and cleans up all temporary worktrees on exit.

Environment overrides:
  KOVA_BIN     Path to kova binary (default: kova on PATH)
  KPROVE_BIN   Path to kprove binary (default: kprove/kova-out/release/kprove)
EOF
}

COUNTS=()
for arg in "$@"; do
  case "$arg" in
    -h|--help)
      usage
      exit 0
      ;;
    *)
      if [[ ! "$arg" =~ ^[1-9][0-9]*$ ]]; then
        echo "ERROR: worktree count must be a positive integer, got '$arg'" >&2
        usage
        exit 2
      fi
      COUNTS+=("$arg")
      ;;
  esac
done
if (( ${#COUNTS[@]} == 0 )); then
  COUNTS=(1 3 6 12)
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

KOVA_BIN="${KOVA_BIN:-$(command -v kova || true)}"
if [[ -z "$KOVA_BIN" || ! -x "$KOVA_BIN" ]]; then
  echo "ERROR: kova binary not found (set KOVA_BIN or add kova to PATH)" >&2
  exit 127
fi

if [[ -n "${KPROVE_BIN:-}" ]]; then
  :
elif [[ -x "$REPO_ROOT/kprove/kova-out/release/kprove" ]]; then
  KPROVE_BIN="$REPO_ROOT/kprove/kova-out/release/kprove"
elif command -v kprove >/dev/null 2>&1; then
  KPROVE_BIN="$(command -v kprove)"
else
  echo "ERROR: kprove binary not found; build it with '(cd kprove && kova build --release)' or set KPROVE_BIN" >&2
  exit 127
fi

BENCH_TMP="$(mktemp -d "${TMPDIR:-/tmp}/kova-wt-scale.XXXXXX")"
ACTIVE_WORKTREES=()

cleanup_active_worktrees() {
  local wt
  if (( ${#ACTIVE_WORKTREES[@]} > 0 )); then
    for wt in "${ACTIVE_WORKTREES[@]}"; do
      git -C "$REPO_ROOT" worktree remove --force "$wt" >/dev/null 2>&1 || true
      rm -rf "$wt" 2>/dev/null || true
    done
    ACTIVE_WORKTREES=()
    git -C "$REPO_ROOT" worktree prune >/dev/null 2>&1 || true
  fi
}

cleanup_all() {
  cleanup_active_worktrees
  if [[ -n "${BENCH_TMP:-}" && -d "$BENCH_TMP" ]]; then
    rm -rf "$BENCH_TMP" 2>/dev/null || true
  fi
}
trap cleanup_all EXIT INT TERM

now_ms() {
  python3 -c 'import time; print(int(time.monotonic() * 1000))'
}

fmt_ms() {
  python3 - "$1" <<'PY'
import sys
ms = int(sys.argv[1])
if ms < 1000:
    print(f"{ms} ms")
else:
    print(f"{ms / 1000:.2f} s")
PY
}

fmt_kb() {
  python3 - "$1" <<'PY'
import sys
kb = int(sys.argv[1])
mib = kb / 1024.0
if mib >= 1024.0:
    print(f"{mib / 1024.0:.2f} GiB")
else:
    print(f"{mib:.1f} MiB")
PY
}

# Probe whether kprove supports `--stats` (Workstream 1 single-flight / fn-cache telemetry).
KPROVE_STATS_SUPPORTED=0
KPROVE_STATS_ARGS=()
cat > "$BENCH_TMP/probe_stats.kova" <<'EOF'
//@ no_alloc
//@ no_panic
//@ effects pure
//@ ensures result == x
pub fn probe_id(x: u32) u32 {
    return x
}
EOF
if "$KPROVE_BIN" --stats --no-cache "$BENCH_TMP/probe_stats.kova" >/dev/null 2>&1; then
  KPROVE_STATS_SUPPORTED=1
  KPROVE_STATS_ARGS=(--stats)
fi

# Detect if aq_pilot or libs has dirty working-tree changes to overlay into detached worktrees.
DIRTY_OVERLAY=0
if [[ -n "$(git -C "$REPO_ROOT" status --porcelain -- aq_pilot libs 2>/dev/null || true)" ]]; then
  DIRTY_OVERLAY=1
fi

overlay_dirty_tree() {
  local wt="$1"
  local rel
  for rel in aq_pilot/kova.toml aq_pilot/core/kova.toml aq_pilot/src aq_pilot/core/src libs; do
    if [[ -d "$REPO_ROOT/$rel" ]]; then
      rm -rf "$wt/$rel"
      cp -R "$REPO_ROOT/$rel" "$wt/$rel"
      find "$wt/$rel" -name "kova-out" -type d -prune -exec rm -rf {} + 2>/dev/null || true
    elif [[ -f "$REPO_ROOT/$rel" ]]; then
      cp "$REPO_ROOT/$rel" "$wt/$rel"
    fi
  done
}

apply_incremental_edit() {
  local file_path="$1"
  local worker_id="$2"
  python3 - "$file_path" "$worker_id" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
wid = sys.argv[2]
src = p.read_text()
old = "pub fn is_forbidden_command_byte(b: u8) bool {\n    if b < 32 || b == 127 {"
new = (
    f"pub fn is_forbidden_command_byte(b: u8) bool {{\n"
    f"    // worktree-scale-edit-{wid}\n"
    f"    let wt_tag_{wid}: u32 = {wid}\n"
    f"    if wt_tag_{wid} == {wid} && (b < 32 || b == 127) {{"
)
if old not in src:
    raise SystemExit(f"ERROR: expected anchor not found in {p}")
p.write_text(src.replace(old, new, 1))
PY
}

# Normalize kprove output for soundness comparison (cached vs --no-cache).
# Keeps every function's verdict status, file, line, function name, VC count,
# and COVERAGE non-cache counters; strips only cached counts & STATS telemetry.
normalize_kprove_verdict() {
  python3 - "$1" <<'PY'
import pathlib, re, sys
lines = pathlib.Path(sys.argv[1]).read_text().splitlines()
out = []
for ln in lines:
    if ln.startswith("STATS ") or ln.startswith("STATS:"):
        continue
    # PROVED <file>:<line> <fn> (54 VCs, 54 cached) -> PROVED <file>:<line> <fn> (54 VCs)
    ln = re.sub(r'\((\d+ VCs),\s*\d+ cached\)', r'(\1)', ln)
    # Strip cached=<N> and fn_cached=<N> from COVERAGE summary line
    if ln.startswith("COVERAGE "):
        ln = re.sub(r'\s+cached=\d+', '', ln)
        ln = re.sub(r'\s+fn_cached=\d+', '', ln)
    out.append(ln)
print("\n".join(out))
PY
}

# Summarize kprove logs across all N workers in a directory.
# Prints: vcs_sum cached_sum solver_runs inflight_waits fn_cache_hits
summarize_kprove_logs() {
  python3 - "$1" "$2" <<'PY'
import glob, os, re, sys
log_dir, has_stats = sys.argv[1], sys.argv[2] == "1"
vcs_sum = 0
cached_sum = 0
solver_runs = 0
inflight_waits = 0
fn_cache_hits = 0
saw_solver = False
saw_inflight = False
saw_fn = False

for path in sorted(glob.glob(os.path.join(log_dir, "*.log"))):
    text = open(path, "r", encoding="utf-8", errors="replace").read()
    m = re.search(r'COVERAGE\b[^\n]*\bvcs=(\d+)\s+cached=(\d+)', text)
    if m:
        vcs_sum += int(m.group(1))
        cached_sum += int(m.group(2))
    if has_stats:
        ms = re.findall(r'\b(?:solver_runs|z3_runs|smt_runs)[=:](\d+)', text)
        if ms:
            saw_solver = True
            solver_runs += sum(int(x) for x in ms)
        mw = re.findall(r'\binflight_waits[=:](\d+)', text)
        if mw:
            saw_inflight = True
            inflight_waits += sum(int(x) for x in mw)
        mf = re.findall(r'\b(?:fn_cache_hits|fn_hits)[=:](\d+)', text)
        if mf:
            saw_fn = True
            fn_cache_hits += sum(int(x) for x in mf)

s_str = str(solver_runs) if saw_solver else "n/a"
w_str = str(inflight_waits) if saw_inflight else "n/a"
f_str = str(fn_cache_hits) if saw_fn else "n/a"
print(f"{vcs_sum} {cached_sum} {s_str} {w_str} {f_str}")
PY
}

# Summarize kova test logs across N workers: passed_sum cached_sum
summarize_kova_test_logs() {
  python3 - "$1" <<'PY'
import glob, os, re, sys
passed = 0
cached = 0
for path in sorted(glob.glob(os.path.join(sys.argv[1], "*.log"))):
    text = open(path, "r", encoding="utf-8", errors="replace").read()
    m = re.search(r'(\d+)\s+passed,\s+(\d+)\s+failed(?:,\s+(\d+)\s+cached)?', text)
    if m:
        passed += int(m.group(1))
        if m.group(3):
            cached += int(m.group(3))
print(f"{passed} {cached}")
PY
}

run_parallel_and_wait() {
  # Args: label log_dir cmd_template (with {WT} placeholder) worktree_dirs...
  local label="$1"
  local log_dir="$2"
  local mode="$3"
  shift 3
  local wts=("$@")
  mkdir -p "$log_dir"

  local t0 t1 i wt pid rc=0
  local pids=()
  t0="$(now_ms)"
  i=0
  for wt in "${wts[@]}"; do
    i=$((i + 1))
    local log_file="$log_dir/w${i}.log"
    case "$mode" in
      kprove_core)
        "$KPROVE_BIN" ${KPROVE_STATS_ARGS[@]+"${KPROVE_STATS_ARGS[@]}"} --package "$wt/aq_pilot/core" >"$log_file" 2>&1 &
        ;;
      kova_test_core)
        (cd "$wt/aq_pilot/core" && "$KOVA_BIN" test) >"$log_file" 2>&1 &
        ;;
      kova_test_pilot)
        (cd "$wt/aq_pilot" && "$KOVA_BIN" test) >"$log_file" 2>&1 &
        ;;
      *)
        echo "ERROR: unknown worker mode '$mode'" >&2
        exit 2
        ;;
    esac
    pids+=($!)
  done

  i=0
  for pid in "${pids[@]}"; do
    i=$((i + 1))
    if ! wait "$pid"; then
      echo "ERROR: [$label] worker $i failed; log:" >&2
      cat "$log_dir/w${i}.log" >&2
      rc=1
    fi
  done
  t1="$(now_ms)"
  if (( rc != 0 )); then
    exit 1
  fi
  LAST_WALL_MS=$((t1 - t0))
}

echo "=== Parallel Git Worktree Scaling Benchmark ==="
echo "Repo:        $REPO_ROOT"
echo "Kova:        $("$KOVA_BIN" --version 2>/dev/null | head -n 1)"
echo "kprove:      $KPROVE_BIN (stats=${KPROVE_STATS_SUPPORTED})"
echo "Counts:      ${COUNTS[*]}"
if (( DIRTY_OVERLAY == 1 )); then
  echo "Overlay:     syncing dirty working-tree aq_pilot/ & libs/ into worktrees"
fi
echo ""

RESULTS_TSV="$BENCH_TMP/results.tsv"
: > "$RESULTS_TSV"

for N in "${COUNTS[@]}"; do
  echo "--- Series N=${N} parallel worktree(s) ---"
  SERIES_DIR="$BENCH_TMP/series_${N}"
  XDG_DIR="$SERIES_DIR/xdg_cache"
  KOVA_DIR="$XDG_DIR/kova"
  KPROVE_DIR="$SERIES_DIR/kprove_cache"
  LOGS_DIR="$SERIES_DIR/logs"
  mkdir -p "$XDG_DIR" "$KOVA_DIR" "$KPROVE_DIR" "$LOGS_DIR"

  export XDG_CACHE_HOME="$XDG_DIR"
  export KOVA_CACHE_DIR="$KOVA_DIR"
  export KPROVE_CACHE_DIR="$KPROVE_DIR"

  WTS=()
  for ((i = 1; i <= N; i++)); do
    wt="$SERIES_DIR/wt-${i}"
    git -C "$REPO_ROOT" worktree add --quiet --detach "$wt" HEAD
    ACTIVE_WORKTREES+=("$wt")
    if (( DIRTY_OVERLAY == 1 )); then
      overlay_dirty_tree "$wt"
    fi
    WTS+=("$wt")
  done
  cp "${WTS[0]}/aq_pilot/core/src/run_limits.kova" "$SERIES_DIR/run_limits.kova.orig"

  # 1. Cold parallel kprove --package aq_pilot/core
  run_parallel_and_wait "N=${N} cold kprove" "$LOGS_DIR/cold_kprove" kprove_core "${WTS[@]}"
  COLD_KPROVE_MS="$LAST_WALL_MS"
  read -r COLD_VCS COLD_CACHED COLD_SOLVER COLD_WAITS COLD_FNHITS \
    <<< "$(summarize_kprove_logs "$LOGS_DIR/cold_kprove" "$KPROVE_STATS_SUPPORTED")"
  printf "  [1] Cold parallel kprove (aq_core):     %8s  (vcs=%s cached=%s solver_runs=%s inflight_waits=%s fn_hits=%s)\n" \
    "$(fmt_ms "$COLD_KPROVE_MS")" "$COLD_VCS" "$COLD_CACHED" "$COLD_SOLVER" "$COLD_WAITS" "$COLD_FNHITS"

  # Prime Kova stdlib cache on wt-1 before incremental edit (does not touch KPROVE_CACHE_DIR).
  (cd "${WTS[0]}/aq_pilot/core" && "$KOVA_BIN" test >/dev/null 2>&1)

  # 2. Incremental distinct 1-function body edit in run_limits.kova + kova test + kprove + soundness check
  for ((i = 1; i <= N; i++)); do
    apply_incremental_edit "${WTS[$((i - 1))]}/aq_pilot/core/src/run_limits.kova" "$i"
  done

  run_parallel_and_wait "N=${N} incr kova test" "$LOGS_DIR/inc_kova" kova_test_core "${WTS[@]}"
  INC_KOVA_MS="$LAST_WALL_MS"

  run_parallel_and_wait "N=${N} incr kprove" "$LOGS_DIR/inc_kprove" kprove_core "${WTS[@]}"
  INC_KPROVE_MS="$LAST_WALL_MS"
  read -r INC_VCS INC_CACHED INC_SOLVER INC_WAITS INC_FNHITS \
    <<< "$(summarize_kprove_logs "$LOGS_DIR/inc_kprove" "$KPROVE_STATS_SUPPORTED")"

  # Soundness check on wt-1: compare cached verdict vs fresh --no-cache run.
  NOCACHE_LOG="$LOGS_DIR/wt1_nocache.log"
  "$KPROVE_BIN" --no-cache --package "${WTS[0]}/aq_pilot/core" >"$NOCACHE_LOG" 2>&1
  NORM_CACHED="$LOGS_DIR/wt1_cached.norm"
  NORM_NOCACHE="$LOGS_DIR/wt1_nocache.norm"
  normalize_kprove_verdict "$LOGS_DIR/inc_kprove/w1.log" > "$NORM_CACHED"
  normalize_kprove_verdict "$NOCACHE_LOG" > "$NORM_NOCACHE"
  if diff -u "$NORM_NOCACHE" "$NORM_CACHED" > "$LOGS_DIR/soundness.diff"; then
    SOUNDNESS="PASS"
  else
    echo "ERROR: SOUNDNESS MISMATCH on N=${N} wt-1 (cached vs --no-cache):" >&2
    cat "$LOGS_DIR/soundness.diff" >&2
    exit 1
  fi
  printf "  [2] Incr 1-fn edit (aq_core):           kova test=%s, kprove=%s, soundness=%s (cached=%s/%s solver_runs=%s fn_hits=%s)\n" \
    "$(fmt_ms "$INC_KOVA_MS")" "$(fmt_ms "$INC_KPROVE_MS")" "$SOUNDNESS" "$INC_CACHED" "$INC_VCS" "$INC_SOLVER" "$INC_FNHITS"

  # Restore clean run_limits.kova and prime aq_pilot cache once on wt-1 for true warm parallel measurement.
  for wt in "${WTS[@]}"; do
    cp "$SERIES_DIR/run_limits.kova.orig" "$wt/aq_pilot/core/src/run_limits.kova"
  done
  (cd "${WTS[0]}/aq_pilot" && "$KOVA_BIN" test >/dev/null 2>&1)

  # 3. Warm parallel kova test (aq_pilot) + kprove (aq_pilot/core)
  run_parallel_and_wait "N=${N} warm aq_pilot test" "$LOGS_DIR/warm_pilot_test" kova_test_pilot "${WTS[@]}"
  WARM_PILOT_MS="$LAST_WALL_MS"
  read -r WARM_PASSED WARM_TEST_CACHED <<< "$(summarize_kova_test_logs "$LOGS_DIR/warm_pilot_test")"

  run_parallel_and_wait "N=${N} warm kprove" "$LOGS_DIR/warm_kprove" kprove_core "${WTS[@]}"
  WARM_KPROVE_MS="$LAST_WALL_MS"
  read -r WARM_VCS WARM_CACHED WARM_SOLVER WARM_WAITS WARM_FNHITS \
    <<< "$(summarize_kprove_logs "$LOGS_DIR/warm_kprove" "$KPROVE_STATS_SUPPORTED")"
  printf "  [3] Warm parallel aq_pilot + kprove:    kova test=%s (%s passed, %s cached), kprove=%s (cached=%s/%s solver_runs=%s fn_hits=%s)\n" \
    "$(fmt_ms "$WARM_PILOT_MS")" "$WARM_PASSED" "$WARM_TEST_CACHED" "$(fmt_ms "$WARM_KPROVE_MS")" \
    "$WARM_CACHED" "$WARM_VCS" "$WARM_SOLVER" "$WARM_FNHITS"

  # 4. Disk usage across all N worktrees + shared Kova cache + shared kprove cache
  WT_KB="$(du -sk "${WTS[@]}" | awk '{s+=$1} END {print s+0}')"
  KOVA_CACHE_KB="$(du -sk "$XDG_DIR" | awk '{print $1}')"
  KPROVE_CACHE_KB="$(du -sk "$KPROVE_DIR" | awk '{print $1}')"
  TOTAL_KB=$((WT_KB + KOVA_CACHE_KB + KPROVE_CACHE_KB))
  printf "  [4] Disk footprint:                     total=%s (worktrees=%s, kova_cache=%s, kprove_cache=%s)\n\n" \
    "$(fmt_kb "$TOTAL_KB")" "$(fmt_kb "$WT_KB")" "$(fmt_kb "$KOVA_CACHE_KB")" "$(fmt_kb "$KPROVE_CACHE_KB")"

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$N" "$COLD_KPROVE_MS" "$COLD_SOLVER" "$COLD_WAITS" "$COLD_CACHED" "$COLD_VCS" \
    "$INC_KOVA_MS" "$INC_KPROVE_MS" "$SOUNDNESS" \
    "$WARM_PILOT_MS" "$WARM_PASSED" "$WARM_TEST_CACHED" "$WARM_KPROVE_MS" \
    "$WT_KB" "$KOVA_CACHE_KB" "$KPROVE_CACHE_KB" "$TOTAL_KB" "$WARM_FNHITS" >> "$RESULTS_TSV"

  # Clean up this series's worktrees and caches immediately before starting the next N.
  cleanup_active_worktrees
  rm -rf "$SERIES_DIR"
done

echo "### Parallel Worktree Scaling Summary"
echo ""
python3 - "$RESULTS_TSV" "$KPROVE_STATS_SUPPORTED" <<'PY'
import sys

rows = []
with open(sys.argv[1], "r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        rows.append(line.split("\t"))
has_stats = sys.argv[2] == "1"

def fmt_ms(ms_s):
    ms = int(ms_s)
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:.2f} s"

def fmt_kb(kb_s):
    mib = int(kb_s) / 1024.0
    return f"{mib / 1024.0:.2f} GiB" if mib >= 1024.0 else f"{mib:.1f} MiB"

print("| Worktrees | Cold `kprove` (`aq_core`) | Cold Stats (`solver` / `waits` / `cached`) | Incr `kova test` (`aq_core`) | Incr `kprove` (`aq_core`) | Soundness | Warm `kova test` (`aq_pilot`) | Warm `kprove` (`aq_core`) | Total Disk (`wt` + `kova` + `kprove`) |")
print("|---:|---:|:---|---:|---:|:---:|---:|---:|---:|")

max_disk_kb = 0
single_inc_kova = None
single_warm_kprove = None
max_inc_kprove = 0
max_cold_kprove = 0
max_warm_pilot = 0

for r in rows:
    (n, cold_ms, cold_solver, cold_waits, cold_cached, cold_vcs,
     inc_kova_ms, inc_kprove_ms, soundness,
     warm_pilot_ms, warm_passed, warm_tcached, warm_kprove_ms,
     wt_kb, kova_kb, kprove_kb, total_kb, warm_fnhits) = r

    if int(n) == 1:
        single_inc_kova = int(inc_kova_ms)
        single_warm_kprove = int(warm_kprove_ms)
    max_inc_kprove = max(max_inc_kprove, int(inc_kprove_ms))
    max_cold_kprove = max(max_cold_kprove, int(cold_ms))
    max_warm_pilot = max(max_warm_pilot, int(warm_pilot_ms))
    max_disk_kb = max(max_disk_kb, int(total_kb))

    stats_cell = (
        f"{cold_solver} / {cold_waits} / {cold_cached}/{cold_vcs}"
        if has_stats
        else f"n/a / n/a / {cold_cached}/{cold_vcs}"
    )
    disk_cell = f"**{fmt_kb(total_kb)}** ({fmt_kb(wt_kb)} + {fmt_kb(kova_kb)} + {fmt_kb(kprove_kb)})"
    warm_test_cell = f"{fmt_ms(warm_pilot_ms)} ({warm_tcached}/{warm_passed} cached)"

    print(
        f"| **{n}** | {fmt_ms(cold_ms)} | `{stats_cell}` | {fmt_ms(inc_kova_ms)} | "
        f"{fmt_ms(inc_kprove_ms)} | **{soundness}** | {warm_test_cell} | "
        f"{fmt_ms(warm_kprove_ms)} | {disk_cell} |"
    )

print("")
print("#### Target Budget Check (`< 100ms` / `< 1s` / `< 5s` / `< 5 GiB`)")
print("")
def status(ok):
    return "PASS" if ok else "OVER"

if single_inc_kova is not None:
    print(f"- **Tier-0 inner loop (`kova test` 1-wt incremental `< 100ms`):** {fmt_ms(single_inc_kova)} — **{status(single_inc_kova < 100)}**")
if single_warm_kprove is not None:
    print(f"- **Tier-1 warm `kprove` (1-wt `< 100ms`):** {fmt_ms(single_warm_kprove)} — **{status(single_warm_kprove < 100)}**")
print(f"- **Tier-1 incremental `kprove` (worst parallel `< 1s`):** {fmt_ms(max_inc_kprove)} — **{status(max_inc_kprove < 1000)}**")
print(f"- **Warm parallel `aq_pilot` `kova test` (worst parallel `< 5s`):** {fmt_ms(max_warm_pilot)} — **{status(max_warm_pilot < 5000)}**")
if len(rows) > 1 and int(rows[0][0]) == 1:
    base_cold = max(1, int(rows[0][1]))
    ratio = max_cold_kprove / base_cold
    print(f"- **Cold parallel `kprove` single-flight scaling (1 wt -> {rows[-1][0]} wts):** {fmt_ms(base_cold)} -> {fmt_ms(max_cold_kprove)} ({ratio:.2f}x wall time)")
print(f"- **Total disk footprint (all N worktrees + shared caches `< 5 GiB`):** {fmt_kb(max_disk_kb)} — **{status(max_disk_kb < 5 * 1024 * 1024)}**")
if not has_stats:
    print("- _Note: `kprove --stats` not yet enabled in this binary (`solver_runs`/`inflight_waits` will populate automatically once Workstream 1 lands)._")
PY
