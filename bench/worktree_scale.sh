#!/usr/bin/env bash
# Honest parallel git worktree scaling & performance-budget CI gate (B6).
#
# Evaluates Kova + kprove + kova_proved across N parallel worktrees (default: 1 2 6 8 10)
# using genuinely divergent per-worker edits across all 5 aq_pilot/core modules, per-worker
# timing percentiles (P50 / P95 / P99), peak RSS, active-peak physical 4 KiB-allocated disk
# sampling, 100% per-worktree cached-vs---no-cache soundness verification, negative
# contract-refutation control, executed-test manifests on BOTH core and full pilot integration
# steps, strict semantic runtime parity oracle vs Rust -O3, and isolated per-run worktree
# cleanup (NEVER invoking repo-wide `git worktree prune`).
#
# Exits non-zero if ANY budget, parity, or executed-test gate fails
# (pass --no-fail for diagnostic-only baseline runs on latency/disk budgets).
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
Usage: ./bench/worktree_scale.sh [OPTIONS] [N1 N2 ...]

Options:
  --reps=N            Repetitions per latency benchmark (default: 5)
  --json=PATH         Write raw JSON metrics (default: bench/results/worktree-scale-raw.json)
  --report=PATH       Write Markdown report (default: bench/results/WORKTREE-SCALE-REPORT.md)
  --skip-runtime      Explicitly skip the 3-workload runtime geomean check vs Rust
  --no-fail           Report PASS/OVER without exiting non-zero on budget violation
  -h, --help          Show this help

Positional args:
  N1 N2 ...           Worktree counts to test (default: 1 2 6 8 10)
EOF
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${B6_REPO_ROOT:-$(cd "$SCRIPT_DIR/.." && pwd)}"

ACTIVE_WORKTREES=()
ACTIVE_WORKTREE_ADMINS=()
WT_MANIFEST=""

resolve_common_git_dir() {
  local repo="$1"
  local gd
  gd="$(git -C "$repo" rev-parse --git-common-dir)"
  python3 -c 'import os, sys; print(os.path.realpath(os.path.join(sys.argv[1], sys.argv[2])))' "$repo" "$gd"
}

# R3-026: Register every temporary worktree created by THIS run along with its exact
# `.git/worktrees/<name>` admin directory so cleanup ONLY removes worktrees owned by this run
# and NEVER runs repo-wide `git worktree prune`.
register_worktree() {
  local repo="$1"
  local wt="$2"
  local common_git_dir="$3"
  git -C "$repo" worktree add --quiet --detach "$wt" HEAD
  local admin_dir=""
  if [[ -f "$wt/.git" ]]; then
    local raw_gitdir
    raw_gitdir="$(sed -n 's/^gitdir:[[:space:]]*//p' "$wt/.git" | head -n 1 | tr -d '\r')"
    if [[ -n "$raw_gitdir" ]]; then
      admin_dir="$(python3 -c 'import os, sys; print(os.path.realpath(os.path.join(sys.argv[1], sys.argv[2])))' "$wt" "$raw_gitdir")"
      case "$admin_dir" in
        "${common_git_dir}/worktrees/"*) ;;
        *) admin_dir="" ;;
      esac
    fi
  fi
  ACTIVE_WORKTREES+=("$wt")
  ACTIVE_WORKTREE_ADMINS+=("$admin_dir")
  if [[ -n "$WT_MANIFEST" ]]; then
    printf '%s\t%s\n' "$wt" "$admin_dir" >> "$WT_MANIFEST"
  fi
}

cleanup_active_worktrees() {
  local repo="${1:-$REPO_ROOT}"
  local common_git_dir="${2:-${COMMON_GIT_DIR:-}}"
  local idx wt admin_dir
  if (( ${#ACTIVE_WORKTREES[@]} > 0 )); then
    for ((idx = 0; idx < ${#ACTIVE_WORKTREES[@]}; idx++)); do
      wt="${ACTIVE_WORKTREES[$idx]}"
      admin_dir="${ACTIVE_WORKTREE_ADMINS[$idx]:-}"
      git -C "$repo" worktree remove --force "$wt" >/dev/null 2>&1 || true
      if [[ -e "$wt" ]]; then
        rm -rf "$wt" 2>/dev/null || true
      fi
      # Remove ONLY this run's exact worktree admin metadata dir if `worktree remove` left it behind.
      if [[ -n "$admin_dir" && -n "$common_git_dir" && -d "$admin_dir" ]]; then
        case "$admin_dir" in
          "${common_git_dir}/worktrees/"*)
            rm -rf "$admin_dir" 2>/dev/null || true
            ;;
        esac
      fi
    done
    ACTIVE_WORKTREES=()
    ACTIVE_WORKTREE_ADMINS=()
  fi
}

# Strict semantic runtime parity oracle (B6 WIP #5):
# Validates full normalized output lines (mode, sorted_ok==1, first, mid, last, checksum, sum/dot)
# rather than only the last numeric token.
verify_runtime_parity() {
  local workload="$1"
  local kova_out="$2"
  local rust_out="$3"
  python3 - "$workload" "$kova_out" "$rust_out" <<'PY'
import re, sys

workload, kout, rout = sys.argv[1], sys.argv[2].strip(), sys.argv[3].strip()
if not kout or not rout:
    raise SystemExit(f"RUNTIME PARITY ERROR [{workload}]: empty output (kova={kout!r}, rust={rout!r})")
if "\n" in kout or "\n" in rout:
    raise SystemExit(f"RUNTIME PARITY ERROR [{workload}]: unexpected multi-line output (kova={kout!r}, rust={rout!r})")

if workload == "dot_simd_1M_x60":
    km = re.fullmatch(r"dot-simd=([0-9]+)", kout)
    rm = re.fullmatch(r"dot=([0-9]+)", rout)
    if not km or not rm:
        raise SystemExit(f"RUNTIME PARITY ERROR [{workload}]: malformed mode/output (kova={kout!r}, rust={rout!r})")
    if int(km.group(1)) != int(rm.group(1)):
        raise SystemExit(f"RUNTIME PARITY MISMATCH [{workload}]: kova={kout!r} vs rust={rout!r}")
elif workload == "sum_simd_1M_x60":
    km = re.fullmatch(r"sum-simd=([0-9]+)", kout)
    rm = re.fullmatch(r"sum=([0-9]+)", rout)
    if not km or not rm:
        raise SystemExit(f"RUNTIME PARITY ERROR [{workload}]: malformed mode/output (kova={kout!r}, rust={rout!r})")
    if int(km.group(1)) != int(rm.group(1)):
        raise SystemExit(f"RUNTIME PARITY MISMATCH [{workload}]: kova={kout!r} vs rust={rout!r}")
elif workload == "tightloop_1M":
    pat = r"sorted_ok=([01]) first=([0-9]+) mid=([0-9]+) last=([0-9]+) checksum=([0-9]+)"
    km = re.fullmatch(pat, kout)
    rm = re.fullmatch(pat, rout)
    if not km or not rm:
        raise SystemExit(f"RUNTIME PARITY ERROR [{workload}]: malformed output tokens (kova={kout!r}, rust={rout!r})")
    k_vals = [int(g) for g in km.groups()]
    r_vals = [int(g) for g in rm.groups()]
    if k_vals[0] != 1 or r_vals[0] != 1:
        raise SystemExit(f"RUNTIME PARITY ERROR [{workload}]: sorted_ok != 1 (kova={kout!r}, rust={rout!r})")
    if k_vals != r_vals:
        raise SystemExit(f"RUNTIME PARITY MISMATCH [{workload}]: kova={kout!r} vs rust={rout!r}")
else:
    raise SystemExit(f"RUNTIME PARITY ERROR: unknown workload '{workload}'")
PY
}

# Verify executed tests on EVERY worker log and write an explicit executed-test manifest JSON.
verify_test_execution_manifest() {
  local logs_dir="$1"
  local n_workers="$2"
  local min_expected_passed="$3"
  local label="$4"
  local manifest_out="$5"
  python3 - "$logs_dir" "$n_workers" "$min_expected_passed" "$label" "$manifest_out" <<'PY'
import json, pathlib, re, sys

d = pathlib.Path(sys.argv[1])
n = int(sys.argv[2])
min_expected = int(sys.argv[3])
label = sys.argv[4]
out_path = pathlib.Path(sys.argv[5])

workers = []
total_passed = 0
total_executed = 0
total_cached = 0
min_executed = None

for i in range(1, n + 1):
    log_p = d / f"w{i}.log"
    if not log_p.is_file():
        raise SystemExit(f"ERROR [{label}]: missing worker log {log_p}")
    txt = log_p.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"(\d+)\s+passed,\s+(\d+)\s+failed(?:,\s+(\d+)\s+cached)?", txt)
    if not m:
        raise SystemExit(f"ERROR [{label}]: cannot parse kova test summary in {log_p}:\n{txt}")
    passed = int(m.group(1))
    failed = int(m.group(2))
    cached = int(m.group(3)) if m.group(3) else 0
    executed = passed - cached
    if failed != 0 or passed < min_expected or executed < 1:
        raise SystemExit(
            f"ERROR [{label}]: executed-test gate failed in {log_p}: "
            f"passed={passed} (min={min_expected}) failed={failed} cached={cached} executed={executed}"
        )
    workers.append({
        "worker": i,
        "passed": passed,
        "failed": failed,
        "cached": cached,
        "executed": executed,
    })
    total_passed += passed
    total_executed += executed
    total_cached += cached
    min_executed = executed if min_executed is None else min(min_executed, executed)

manifest = {
    "label": label,
    "worker_count": n,
    "min_expected_passed_per_worker": min_expected,
    "total_passed": total_passed,
    "total_executed": total_executed,
    "total_cached": total_cached,
    "min_executed_per_worker": min_executed or 0,
    "all_ok": True,
    "workers": workers,
}
out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
PY
}

# Allow unit tests to source helper functions without executing the full benchmark.
if [[ "${B6_SOURCE_ONLY:-0}" == "1" ]]; then
  return 0 2>/dev/null || exit 0
fi

REPS=5
JSON_OUT="$REPO_ROOT/bench/results/worktree-scale-raw.json"
REPORT_OUT="$REPO_ROOT/bench/results/WORKTREE-SCALE-REPORT.md"
SKIP_RUNTIME=0
NO_FAIL=0
COUNTS=()

for arg in "$@"; do
  case "$arg" in
    --reps=*)
      REPS="${arg#*=}"
      if [[ ! "$REPS" =~ ^[1-9][0-9]*$ ]]; then
        echo "ERROR: --reps must be a positive integer, got '$REPS'" >&2
        exit 2
      fi
      ;;
    --json=*)
      JSON_OUT="${arg#*=}"
      ;;
    --report=*)
      REPORT_OUT="${arg#*=}"
      ;;
    --skip-runtime)
      SKIP_RUNTIME=1
      ;;
    --no-fail)
      NO_FAIL=1
      ;;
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
  COUNTS=(1 2 6 8 10)
fi

KOVA_BIN="${KOVA_BIN:-$(command -v kova || true)}"
if [[ -z "$KOVA_BIN" || ! -x "$KOVA_BIN" ]]; then
  echo "ERROR: kova binary not found (set KOVA_BIN or add kova to PATH)" >&2
  exit 127
fi

KPROVE_BIN="${KPROVE_BIN:-$REPO_ROOT/kprove/kova-out/release/kprove}"
if [[ ! -x "$KPROVE_BIN" ]]; then
  echo "ERROR: kprove binary not found at $KPROVE_BIN" >&2
  exit 127
fi

KOVA_PROVED_BIN="${KOVA_PROVED_BIN:-$REPO_ROOT/kova_fork/src_work/kova-out/release/kova_proved}"
COMMON_GIT_DIR="$(resolve_common_git_dir "$REPO_ROOT")"

# Fail fast if runtime comparison is required (default) and any binary is missing.
if (( SKIP_RUNTIME == 0 )); then
  for req_bin in \
    "$KOVA_PROVED_BIN" \
    "$REPO_ROOT/bench/simd_bench/bench_rs" \
    "$REPO_ROOT/bench/rust/target/release/bench_rust"; do
    if [[ ! -x "$req_bin" ]]; then
      echo "ERROR: required runtime benchmark binary missing or not executable: $req_bin (pass --skip-runtime to explicitly skip Part C)" >&2
      exit 1
    fi
  done
fi

BENCH_TMP="$(mktemp -d "${TMPDIR:-/tmp}/kova-b6-gate.XXXXXX")"
WT_MANIFEST="$BENCH_TMP/created_worktrees.tsv"
: > "$WT_MANIFEST"

cleanup_all() {
  cleanup_active_worktrees "$REPO_ROOT" "$COMMON_GIT_DIR"
  if [[ -n "${BENCH_TMP:-}" && -d "$BENCH_TMP" ]]; then
    rm -rf "$BENCH_TMP" 2>/dev/null || true
  fi
}
trap cleanup_all EXIT INT TERM

# Unique per-run random nonce so consecutive runs never reuse stale edits.
RUN_NONCE="$(python3 -c 'import secrets; print(secrets.randbelow(1000000000) + 100000)')"

# Helper: run one command, recording exact elapsed_ms, max_rss_bytes (via /usr/bin/time -l on macOS),
# and exit code to a JSON receipt file + stdout/stderr log.
run_measured_cmd() {
  local receipt_json="$1"
  local log_file="$2"
  local cwd="$3"
  shift 3
  python3 - "$receipt_json" "$log_file" "$cwd" "$@" <<'PY'
import json, os, platform, re, subprocess, sys, time

receipt_path, log_path, cwd = sys.argv[1], sys.argv[2], sys.argv[3]
cmd = sys.argv[4:]
use_bsd_time = platform.system() == "Darwin" and os.path.exists("/usr/bin/time")
full_cmd = ["/usr/bin/time", "-l", *cmd] if use_bsd_time else cmd

t0 = time.monotonic()
proc = subprocess.run(full_cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
elapsed_ms = (time.monotonic() - t0) * 1000.0

stdout_s = proc.stdout.decode("utf-8", errors="replace")
stderr_s = proc.stderr.decode("utf-8", errors="replace")
max_rss_bytes = 0
if use_bsd_time:
    m = re.search(r'(\d+)\s+maximum resident set size', stderr_s)
    if m:
        max_rss_bytes = int(m.group(1))
    # Strip trailing /usr/bin/time -l block so kprove/kova logs stay clean for parsing.
    m_hdr = re.search(r'\n?\s*\d+\.\d+\s+real\s+\d+\.\d+\s+user\s+\d+\.\d+\s+sys\n.*', stderr_s, re.S)
    if m_hdr:
        stderr_clean = stderr_s[:m_hdr.start()]
    else:
        stderr_clean = stderr_s
else:
    stderr_clean = stderr_s

with open(log_path, "w", encoding="utf-8") as lf:
    lf.write(stdout_s)
    if stderr_clean:
        lf.write(stderr_clean)

with open(receipt_path, "w", encoding="utf-8") as rf:
    json.dump({
        "rc": proc.returncode,
        "elapsed_ms": round(elapsed_ms, 3),
        "max_rss_bytes": max_rss_bytes,
        "cmd": cmd,
    }, rf)
sys.exit(proc.returncode)
PY
}

# Apply a unique semantic body edit to one of the 5 aq_pilot/core modules (worker_idx % 5),
# restoring all 5 files from originals first so every repetition starts clean.
# Prints the modified file's absolute path.
apply_divergent_edit() {
  local wt="$1"
  local orig_dir="$2"
  local worker_id="$3"
  local rep_id="$4"
  local nonce="$5"
  python3 - "$wt" "$orig_dir" "$worker_id" "$rep_id" "$nonce" <<'PY'
import pathlib, shutil, sys

wt = pathlib.Path(sys.argv[1])
orig_dir = pathlib.Path(sys.argv[2])
wid = int(sys.argv[3])
rep = int(sys.argv[4])
nonce = int(sys.argv[5])

core_src = wt / "aq_pilot" / "core" / "src"
targets = [
    ("authority.kova",
     '    if archived {',
     '    var wt_tag_{tag}: u64 = {val}\n    if wt_tag_{tag} == {val} && archived {'),
    ("lifecycle.kova",
     '    if sm.phase == EnginePhase.GraceShutdown {',
     '    var wt_tag_{tag}: u64 = {val}\n    if wt_tag_{tag} == {val} && sm.phase == EnginePhase.GraceShutdown {'),
    ("report_gate.kova",
     '    if state != StepAttemptState.Running || superseded || queued {',
     '    var wt_tag_{tag}: u64 = {val}\n    if wt_tag_{tag} == {val} && (state != StepAttemptState.Running || superseded || queued) {'),
    ("run_limits.kova",
     '    if b < 32 || b == 127 {',
     '    var wt_tag_{tag}: u64 = {val}\n    if wt_tag_{tag} == {val} && (b < 32 || b == 127) {'),
    ("send_guard.kova",
     '    if budget_cents == 0 {',
     '    var wt_tag_{tag}: u64 = {val}\n    if wt_tag_{tag} == {val} && budget_cents == 0 {'),
]

for fname, _, _ in targets:
    shutil.copy2(orig_dir / fname, core_src / fname)

fname, old, tmpl = targets[(wid - 1) % len(targets)]
tag = f"w{wid}_r{rep}"
val = nonce + wid * 1009 + rep * 97
p = core_src / fname
src = p.read_text(encoding="utf-8")
if old not in src:
    raise SystemExit(f"ERROR: anchor not found in {p}")
new = tmpl.replace("{tag}", tag).replace("{val}", str(val))
p.write_text(src.replace(old, new, 1), encoding="utf-8")
print(str(p))
PY
}

# Apply a genuine contract-breaking negative edit to send_guard.kova (`>=` -> `>`) to verify
# that BOTH cached --affected kprove AND fresh --no-cache kprove reject it (rc=1).
apply_negative_edit() {
  local wt="$1"
  local orig_dir="$2"
  python3 - "$wt" "$orig_dir" <<'PY'
import pathlib, shutil, sys
wt = pathlib.Path(sys.argv[1])
orig_dir = pathlib.Path(sys.argv[2])
p = wt / "aq_pilot" / "core" / "src" / "send_guard.kova"
shutil.copy2(orig_dir / "send_guard.kova", p)
src = p.read_text(encoding="utf-8")
old = "    return spend.units >= threshold"
new = "    return spend.units > threshold"
if old not in src:
    raise SystemExit("ERROR: negative anchor not found in send_guard.kova")
p.write_text(src.replace(old, new, 1), encoding="utf-8")
print(str(p))
PY
}

restore_core_orig() {
  local wt="$1"
  local orig_dir="$2"
  local f
  for f in authority.kova lifecycle.kova report_gate.kova run_limits.kova send_guard.kova; do
    cp "$orig_dir/$f" "$wt/aq_pilot/core/src/$f"
  done
}

# Sample real physical disk usage (du -sk = 1 KiB allocated blocks) WHILE all N worktrees
# are actively present on disk (BEFORE any cleanup).
sample_active_disk() {
  local phase="$1"
  local out_json="$2"
  local xdg_dir="$3"
  local kprove_dir="$4"
  local checkout_kb="$5"
  shift 5
  local wts=("$@")
  local wt
  for wt in "${wts[@]}"; do
    if [[ ! -d "$wt" ]]; then
      echo "ERROR: disk sample [$phase] expected active worktree at $wt" >&2
      exit 1
    fi
  done
  local wt_total_kb outputs_kb kova_kb kprove_kb total_kb
  wt_total_kb="$(du -sk "${wts[@]}" | awk '{s+=$1} END {print s+0}')"
  outputs_kb=$((wt_total_kb > checkout_kb ? wt_total_kb - checkout_kb : 0))
  kova_kb="$(du -sk "$xdg_dir" | awk '{print $1}')"
  kprove_kb="$(du -sk "$kprove_dir" | awk '{print $1}')"
  total_kb=$((wt_total_kb + kova_kb + kprove_kb))
  python3 - "$phase" "$out_json" "${#wts[@]}" "$checkout_kb" "$outputs_kb" "$kova_kb" "$kprove_kb" "$total_kb" <<'PY'
import json, sys
phase, out_path = sys.argv[1], sys.argv[2]
n_active, checkout_kb, outputs_kb, kova_kb, kprove_kb, total_kb = [int(x) for x in sys.argv[3:9]]
with open(out_path, "w", encoding="utf-8") as f:
    json.dump({
        "phase": phase,
        "scope": "proof+test only",
        "measured_while_active": True,
        "active_worktrees_present": n_active,
        "checkout": checkout_kb,
        "outputs": outputs_kb,
        "kova_cache": kova_kb,
        "kprove_cache": kprove_kb,
        "peak_total": total_kb,
    }, f, indent=2)
PY
}

# R5-012: Sample real physical disk usage (du -sk) AFTER every parallel worker has built its
# own local release binary (`kova build --release` -> `aq_pilot/kova-out/release/aq_pilot`),
# while all N worktrees, per-worker release outputs, and shared caches remain active on disk.
sample_release_output_disk() {
  local phase="$1"
  local out_json="$2"
  local xdg_dir="$3"
  local kprove_dir="$4"
  local checkout_kb="$5"
  shift 5
  local wts=("$@")
  local wt rel_dirs=()
  for wt in "${wts[@]}"; do
    if [[ ! -d "$wt" ]]; then
      echo "ERROR: release disk sample [$phase] expected active worktree at $wt" >&2
      exit 1
    fi
    if [[ ! -x "$wt/aq_pilot/kova-out/release/aq_pilot" ]]; then
      echo "ERROR: release disk sample [$phase] missing per-worker release binary $wt/aq_pilot/kova-out/release/aq_pilot" >&2
      exit 1
    fi
    rel_dirs+=("$wt/aq_pilot/kova-out")
  done
  local wt_total_kb local_rel_kb kova_kb kprove_kb total_kb
  wt_total_kb="$(du -sk "${wts[@]}" | awk '{s+=$1} END {print s+0}')"
  local_rel_kb="$(du -sk "${rel_dirs[@]}" | awk '{s+=$1} END {print s+0}')"
  kova_kb="$(du -sk "$xdg_dir" | awk '{print $1}')"
  kprove_kb="$(du -sk "$kprove_dir" | awk '{print $1}')"
  total_kb=$((wt_total_kb + kova_kb + kprove_kb))
  python3 - "$phase" "$out_json" "${#wts[@]}" "$checkout_kb" "$local_rel_kb" "$kova_kb" "$kprove_kb" "$total_kb" <<'PY'
import json, sys
phase, out_path = sys.argv[1], sys.argv[2]
n_active, checkout_kb, local_rel_kb, kova_kb, kprove_kb, total_kb = [int(x) for x in sys.argv[3:9]]
if local_rel_kb <= 0:
    raise SystemExit(f"ERROR: expected non-zero local_release_outputs_kib after per-worker release builds, got {local_rel_kb}")
with open(out_path, "w", encoding="utf-8") as f:
    json.dump({
        "phase": phase,
        "scope": "proof+test+local_release_outputs",
        "measured_while_active": True,
        "active_worktrees_present": n_active,
        "worktrees_checkout_kib": checkout_kb,
        "local_release_outputs_kib": local_rel_kb,
        "shared_kova_cache_kib": kova_kb,
        "shared_kprove_cache_kib": kprove_kb,
        "total_allocated_kib": total_kb,
    }, f, indent=2)
PY
}

# Run parallel workers with per-worker receipts; sets LAST_SERIES_WALL_MS.
run_parallel_workers() {
  local label="$1"
  local out_dir="$2"
  local mode="$3"
  shift 3
  local wts=("$@")
  mkdir -p "$out_dir"

  local t0 t1 i wt pid rc=0
  local pids=()
  t0="$(python3 -c 'import time; print(time.monotonic())')"
  i=0
  for wt in "${wts[@]}"; do
    i=$((i + 1))
    local rec="$out_dir/w${i}.json"
    local log="$out_dir/w${i}.log"
    case "$mode" in
      kprove_core_full)
        run_measured_cmd "$rec" "$log" "$wt" "$KPROVE_BIN" --stats --package "$wt/aq_pilot/core" &
        ;;
      kprove_core_affected)
        local edited_file
        edited_file="$(cat "$out_dir/w${i}.edited_file")"
        run_measured_cmd "$rec" "$log" "$wt" "$KPROVE_BIN" --stats --package --affected="$edited_file" "$wt/aq_pilot/core" &
        ;;
      kova_test_core)
        run_measured_cmd "$rec" "$log" "$wt/aq_pilot/core" "$KOVA_BIN" test &
        ;;
      kova_test_pilot)
        run_measured_cmd "$rec" "$log" "$wt/aq_pilot" "$KOVA_BIN" test &
        ;;
      kova_build_pilot_release)
        run_measured_cmd "$rec" "$log" "$wt/aq_pilot" "$KOVA_BIN" build --release &
        ;;
      *)
        echo "ERROR: unknown mode '$mode'" >&2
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
      cat "$out_dir/w${i}.log" >&2
      rc=1
    fi
  done
  t1="$(python3 -c 'import time; print(time.monotonic())')"
  if (( rc != 0 )); then
    exit 1
  fi
  LAST_SERIES_WALL_MS="$(python3 -c "print(round(($t1 - $t0) * 1000.0, 3))")"
}

# Detect if working tree has uncommitted changes in benchmarked dirs so worktrees stay accurate.
DIRTY_OVERLAY=0
if [[ -n "$(git -C "$REPO_ROOT" status --porcelain -- aq_pilot libs rust_bridge 2>/dev/null || true)" ]]; then
  DIRTY_OVERLAY=1
fi

overlay_dirty_tree() {
  local wt="$1"
  local rel
  for rel in aq_pilot/kova.toml aq_pilot/core/kova.toml aq_pilot/src aq_pilot/core/src libs rust_bridge/kova_ffi; do
    if [[ -d "$REPO_ROOT/$rel" ]]; then
      rm -rf "$wt/$rel"
      cp -R "$REPO_ROOT/$rel" "$wt/$rel"
      find "$wt/$rel" -name "kova-out" -type d -prune -exec rm -rf {} + 2>/dev/null || true
    elif [[ -f "$REPO_ROOT/$rel" ]]; then
      cp "$REPO_ROOT/$rel" "$wt/$rel"
    fi
  done
}

echo "=== Honest Multi-Worktree Performance Budgets Gate (B6) ==="
echo "Repo:        $REPO_ROOT"
echo "Kova:        $("$KOVA_BIN" --version 2>/dev/null | head -n 1)"
echo "kprove:      $KPROVE_BIN"
echo "Scales:      ${COUNTS[*]}  (reps=${REPS}, nonce=${RUN_NONCE})"
echo "JSON out:    $JSON_OUT"
echo "Report out:  $REPORT_OUT"
echo ""

SERIES_JSON_DIR="$BENCH_TMP/series_json"
mkdir -p "$SERIES_JSON_DIR"

# --- PART A: Single-tree build budgets (Cold core release & Warm pilot release) ---
echo "--- Part A: Single-tree build budgets (reps=${REPS}) ---"
BUILD_DIR="$BENCH_TMP/build_budgets"
mkdir -p "$BUILD_DIR"
BUILD_WT="$BUILD_DIR/wt"
register_worktree "$REPO_ROOT" "$BUILD_WT" "$COMMON_GIT_DIR"
if (( DIRTY_OVERLAY == 1 )); then
  overlay_dirty_tree "$BUILD_WT"
fi
BUILD_ORIG="$BUILD_DIR/orig"
mkdir -p "$BUILD_ORIG"
for f in authority.kova lifecycle.kova report_gate.kova run_limits.kova send_guard.kova; do
  cp "$BUILD_WT/aq_pilot/core/src/$f" "$BUILD_ORIG/$f"
done

# A1. Cold core release build (rust_bridge/kova_ffi compiling aq_pilot/core + C-ABI exports)
CORE_CACHE_BASE="$BUILD_DIR/core_xdg_base"
mkdir -p "$CORE_CACHE_BASE/kova"
PRIME_PKG="$BUILD_DIR/prime_pkg"
mkdir -p "$PRIME_PKG/src"
cat > "$PRIME_PKG/kova.toml" <<'EOF'
name = "prime_pkg"
version = "0.1.0"
EOF
cat > "$PRIME_PKG/src/main.kova" <<'EOF'
fn main() {}
EOF
XDG_CACHE_HOME="$CORE_CACHE_BASE" KOVA_CACHE_DIR="$CORE_CACHE_BASE/kova" \
  "$KOVA_BIN" build --release --out-dir="$BUILD_DIR/prime_out" "$PRIME_PKG" >/dev/null 2>&1

COLD_CORE_DIR="$BUILD_DIR/cold_core"
mkdir -p "$COLD_CORE_DIR"
for ((r = 1; r <= REPS; r++)); do
  rep_cache="$COLD_CORE_DIR/xdg_r${r}"
  cp -R "$CORE_CACHE_BASE" "$rep_cache"
  rep_out="$COLD_CORE_DIR/out_r${r}"
  XDG_CACHE_HOME="$rep_cache" KOVA_CACHE_DIR="$rep_cache/kova" \
    run_measured_cmd "$COLD_CORE_DIR/r${r}.json" "$COLD_CORE_DIR/r${r}.log" \
    "$BUILD_WT/rust_bridge/kova_ffi" "$KOVA_BIN" build --release --out-dir="$rep_out"
  [[ -f "$rep_out/libaq_bridge.a" && -f "$rep_out/aq_bridge.h" ]]
done

# A2. Warm pilot release build (full aq_pilot with SQLite + yyjson + HTTP/1.1 after 1-line core edit)
PILOT_CACHE="$BUILD_DIR/pilot_xdg"
mkdir -p "$PILOT_CACHE/kova"
XDG_CACHE_HOME="$PILOT_CACHE" KOVA_CACHE_DIR="$PILOT_CACHE/kova" \
  "$KOVA_BIN" build --release --out-dir="$BUILD_DIR/pilot_prime" "$BUILD_WT/aq_pilot" >/dev/null 2>&1

WARM_PILOT_REL_DIR="$BUILD_DIR/warm_pilot_rel"
mkdir -p "$WARM_PILOT_REL_DIR"
for ((r = 1; r <= REPS; r++)); do
  apply_divergent_edit "$BUILD_WT" "$BUILD_ORIG" "$r" "$r" "$RUN_NONCE" >/dev/null
  rep_out="$WARM_PILOT_REL_DIR/out_r${r}"
  XDG_CACHE_HOME="$PILOT_CACHE" KOVA_CACHE_DIR="$PILOT_CACHE/kova" \
    run_measured_cmd "$WARM_PILOT_REL_DIR/r${r}.json" "$WARM_PILOT_REL_DIR/r${r}.log" \
    "$BUILD_WT/aq_pilot" "$KOVA_BIN" build --release --out-dir="$rep_out"
  [[ -x "$rep_out/aq_pilot" ]]
done

cleanup_active_worktrees "$REPO_ROOT" "$COMMON_GIT_DIR"

# --- PART B: Parallel worktree scaling series (N in COUNTS) ---
for N in "${COUNTS[@]}"; do
  echo "--- Part B: Series N=${N} parallel worktree(s) (reps=${REPS}) ---"
  SERIES_DIR="$BENCH_TMP/series_${N}"
  XDG_DIR="$SERIES_DIR/xdg_cache"
  KOVA_DIR="$XDG_DIR/kova"
  KPROVE_DIR="$SERIES_DIR/kprove_cache"
  LOGS_DIR="$SERIES_DIR/logs"
  DISK_SAMPLES_DIR="$SERIES_DIR/disk_samples"
  MANIFESTS_DIR="$SERIES_DIR/test_manifests"
  ORIG_DIR="$SERIES_DIR/orig"
  mkdir -p "$XDG_DIR" "$KOVA_DIR" "$KPROVE_DIR" "$LOGS_DIR" "$DISK_SAMPLES_DIR" "$MANIFESTS_DIR" "$ORIG_DIR"

  export XDG_CACHE_HOME="$XDG_DIR"
  export KOVA_CACHE_DIR="$KOVA_DIR"
  export KPROVE_CACHE_DIR="$KPROVE_DIR"

  WTS=()
  for ((i = 1; i <= N; i++)); do
    wt="$SERIES_DIR/wt-${i}"
    register_worktree "$REPO_ROOT" "$wt" "$COMMON_GIT_DIR"
    if (( DIRTY_OVERLAY == 1 )); then
      overlay_dirty_tree "$wt"
    fi
    WTS+=("$wt")
  done
  for f in authority.kova lifecycle.kova report_gate.kova run_limits.kova send_guard.kova; do
    cp "${WTS[0]}/aq_pilot/core/src/$f" "$ORIG_DIR/$f"
  done

  CHECKOUT_KB="$(du -sk "${WTS[@]}" | awk '{s+=$1} END {print s+0}')"

  # B1. Cold parallel kprove dedup (identical clean core across N simultaneous agents)
  run_parallel_workers "N=${N} cold kprove" "$LOGS_DIR/cold_kprove" kprove_core_full "${WTS[@]}"
  COLD_WALL_MS="$LAST_SERIES_WALL_MS"
  sample_active_disk "after_cold_kprove" "$DISK_SAMPLES_DIR/01_cold_kprove.json" \
    "$XDG_DIR" "$KPROVE_DIR" "$CHECKOUT_KB" "${WTS[@]}"

  # Prime Kova stdlib + baseline core tests once on wt-1 before fresh divergent edit repetitions.
  (cd "${WTS[0]}/aq_pilot/core" && "$KOVA_BIN" test >/dev/null 2>&1)

  # B2. Warm kprove repetitions (clean unmodified core, N parallel agents, REPS runs)
  for ((r = 1; r <= REPS; r++)); do
    run_parallel_workers "N=${N} warm kprove r${r}" "$LOGS_DIR/warm_kprove_r${r}" kprove_core_full "${WTS[@]}"
  done

  # B3. Divergent per-worktree edits across REPS repetitions:
  #     - kova test (aq_pilot/core) -> verify executed-test manifest on EVERY worker!
  #     - kprove --package --affected=<edited_file> -> per-agent changed proof latency
  #     - kprove --package (full incremental fn_cache) -> on rep 1
  #     - 100% per-worktree cached vs --no-cache soundness oracle -> on rep 1 for ALL N workers!
  for ((r = 1; r <= REPS; r++)); do
    mkdir -p "$LOGS_DIR/inc_test_r${r}" "$LOGS_DIR/inc_aff_r${r}"
    for ((i = 1; i <= N; i++)); do
      edited="$(apply_divergent_edit "${WTS[$((i - 1))]}" "$ORIG_DIR" "$i" "$r" "$RUN_NONCE")"
      printf '%s\n' "$edited" > "$LOGS_DIR/inc_aff_r${r}/w${i}.edited_file"
    done

    run_parallel_workers "N=${N} inc core test r${r}" "$LOGS_DIR/inc_test_r${r}" kova_test_core "${WTS[@]}"
    verify_test_execution_manifest \
      "$LOGS_DIR/inc_test_r${r}" \
      "$N" \
      1 \
      "N=${N} inc_core_test r${r}" \
      "$MANIFESTS_DIR/inc_core_test_r${r}.json"

    run_parallel_workers "N=${N} inc kprove --affected r${r}" "$LOGS_DIR/inc_aff_r${r}" kprove_core_affected "${WTS[@]}"

    if (( r == 1 )); then
      run_parallel_workers "N=${N} inc kprove full r1" "$LOGS_DIR/inc_full_r1" kprove_core_full "${WTS[@]}"
      # Verify EVERY SINGLE modified worktree 1..N against a fresh --no-cache oracle!
      mkdir -p "$LOGS_DIR/oracle_r1"
      for ((i = 1; i <= N; i++)); do
        wt="${WTS[$((i - 1))]}"
        "$KPROVE_BIN" --no-cache --package "$wt/aq_pilot/core" > "$LOGS_DIR/oracle_r1/w${i}.log" 2>&1
      done
      python3 - "$LOGS_DIR/inc_full_r1" "$LOGS_DIR/oracle_r1" "$N" <<'PY'
import pathlib, re, sys
cached_dir = pathlib.Path(sys.argv[1])
oracle_dir = pathlib.Path(sys.argv[2])
n = int(sys.argv[3])

def norm(p):
    out = []
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if ln.startswith("STATS ") or ln.startswith("STATS:"):
            continue
        ln = re.sub(r'\((\d+ VCs),\s*\d+ cached\)', r'(\1)', ln)
        if ln.startswith("COVERAGE "):
            ln = re.sub(r'\s+cached=\d+', '', ln)
            ln = re.sub(r'\s+fn_cached=\d+', '', ln)
        out.append(ln)
    return "\n".join(out)

for i in range(1, n + 1):
    a = norm(cached_dir / f"w{i}.log")
    b = norm(oracle_dir / f"w{i}.log")
    if a != b:
        raise SystemExit(f"ERROR: SOUNDNESS MISMATCH on worker {i} (cached vs --no-cache)!")
PY
    fi
  done

  sample_active_disk "after_divergent_edits_and_proofs" "$DISK_SAMPLES_DIR/02_divergent_core.json" \
    "$XDG_DIR" "$KPROVE_DIR" "$CHECKOUT_KB" "${WTS[@]}"

  # B4. Negative soundness control on wt-1: break send_guard.kova (`>=` -> `>`) and assert
  #     BOTH cached --affected kprove AND fresh --no-cache kprove reject with rc=1!
  NEG_FILE="$(apply_negative_edit "${WTS[0]}" "$ORIG_DIR")"
  set +e
  "$KPROVE_BIN" --package --affected="$NEG_FILE" "${WTS[0]}/aq_pilot/core" > "$LOGS_DIR/neg_cached.log" 2>&1
  neg_rc_cached=$?
  "$KPROVE_BIN" --no-cache --package "${WTS[0]}/aq_pilot/core" > "$LOGS_DIR/neg_nocache.log" 2>&1
  neg_rc_nocache=$?
  set -e
  if [[ "$neg_rc_cached" -ne 1 || "$neg_rc_nocache" -ne 1 ]]; then
    echo "ERROR: negative soundness control failed on N=${N}: cached_rc=$neg_rc_cached nocache_rc=$neg_rc_nocache" >&2
    exit 1
  fi

  # Restore clean core files and prime aq_pilot C deps (sqlite/yyjson) once on wt-1.
  for wt in "${WTS[@]}"; do
    restore_core_orig "$wt" "$ORIG_DIR"
  done
  (cd "${WTS[0]}/aq_pilot" && "$KOVA_BIN" test >/dev/null 2>&1)

  # B5. Full pilot integration test (SQLite WAL + sim TCP + live loopback HTTP)
  # Apply a unique divergent core edit per worker/rep so Kova reuses C deps while genuinely
  # executing tests (never passing via 0-executed cached replay), and assert executed-test manifest!
  PILOT_REPS="$REPS"
  if (( PILOT_REPS > 3 && N >= 6 )); then
    PILOT_REPS=3
  fi
  for ((r = 1; r <= PILOT_REPS; r++)); do
    for ((i = 1; i <= N; i++)); do
      apply_divergent_edit "${WTS[$((i - 1))]}" "$ORIG_DIR" "$i" "$((r + 100))" "$RUN_NONCE" >/dev/null
    done
    run_parallel_workers "N=${N} full pilot integration r${r}" "$LOGS_DIR/pilot_int_r${r}" kova_test_pilot "${WTS[@]}"
    verify_test_execution_manifest \
      "$LOGS_DIR/pilot_int_r${r}" \
      "$N" \
      1 \
      "N=${N} pilot_integration r${r}" \
      "$MANIFESTS_DIR/pilot_integration_r${r}.json"
  done

  # B6. Real peak physical disk sampling for proof+test only WHILE ALL N worktrees + caches
  #     are active (BEFORE any cleanup/deletion!).
  sample_active_disk "after_pilot_integration" "$DISK_SAMPLES_DIR/03_pilot_integration.json" \
    "$XDG_DIR" "$KPROVE_DIR" "$CHECKOUT_KB" "${WTS[@]}"

  # B7. R5-012: Per-worker `kova build --release` on the divergent worktrees so real per-worker
  #     `aq_pilot/kova-out/release/aq_pilot` binaries are materialized and measured honestly.
  run_parallel_workers "N=${N} parallel pilot release build" "$LOGS_DIR/pilot_rel" kova_build_pilot_release "${WTS[@]}"
  sample_release_output_disk "after_parallel_release_builds" "$DISK_SAMPLES_DIR/04_parallel_release_outputs.json" \
    "$XDG_DIR" "$KPROVE_DIR" "$CHECKOUT_KB" "${WTS[@]}"

  # Aggregate this series into JSON before cleaning up worktrees.
  python3 - "$N" "$REPS" "$PILOT_REPS" "$COLD_WALL_MS" \
    "$DISK_SAMPLES_DIR" "$MANIFESTS_DIR" "$LOGS_DIR" "$SERIES_JSON_DIR/series_${N}.json" <<'PY'
import glob, json, math, os, re, sys

N = int(sys.argv[1])
REPS = int(sys.argv[2])
PILOT_REPS = int(sys.argv[3])
cold_wall_ms = float(sys.argv[4])
disk_samples_dir = sys.argv[5]
manifests_dir = sys.argv[6]
logs_dir = sys.argv[7]
out_path = sys.argv[8]

def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = max(0, min(len(s) - 1, math.ceil((p / 100.0) * len(s)) - 1))
    return round(s[idx], 2)

def summarize_receipts(pattern):
    ms_list = []
    rss_max = 0
    for p in sorted(glob.glob(pattern)):
        d = json.load(open(p))
        ms_list.append(float(d["elapsed_ms"]))
        rss_max = max(rss_max, int(d.get("max_rss_bytes", 0)))
    return {
        "samples": len(ms_list),
        "p50_ms": pct(ms_list, 50),
        "p95_ms": pct(ms_list, 95),
        "p99_ms": pct(ms_list, 99),
        "max_ms": round(max(ms_list), 2) if ms_list else 0.0,
        "peak_rss_mib": round(rss_max / (1024.0 * 1024.0), 1),
    }

def kprove_stats(pattern):
    solver_runs = 0
    inflight_waits = 0
    fn_hits = 0
    vc_hits = 0
    vcs = 0
    for p in sorted(glob.glob(pattern)):
        t = open(p, encoding="utf-8", errors="replace").read()
        m = re.search(r'COVERAGE\b[^\n]*\bvcs=(\d+)\s+cached=(\d+)', t)
        if m:
            vcs += int(m.group(1))
            vc_hits += int(m.group(2))
        for k, pat in [
            ("s", r'\bsolver_runs=(\d+)'),
            ("w", r'\binflight_waits=(\d+)'),
            ("f", r'\bfn_cache_hits=(\d+)'),
        ]:
            ms = re.findall(pat, t)
            tot = sum(int(x) for x in ms)
            if k == "s": solver_runs += tot
            elif k == "w": inflight_waits += tot
            elif k == "f": fn_hits += tot
    return {
        "vcs": vcs,
        "vc_hits": vc_hits,
        "solver_runs": solver_runs,
        "inflight_waits": inflight_waits,
        "fn_cache_hits": fn_hits,
    }

proof_test_disk_samples = [
    json.load(open(p))
    for p in sorted(glob.glob(f"{disk_samples_dir}/0[123]_*.json"))
]
if not proof_test_disk_samples or not all(
    s.get("measured_while_active") and s.get("active_worktrees_present") == N
    for s in proof_test_disk_samples
):
    raise SystemExit(f"ERROR: missing valid active-phase proof+test disk samples for N={N}")
peak_sample = max(proof_test_disk_samples, key=lambda s: int(s["peak_total"]))

rel_disk_path = f"{disk_samples_dir}/04_parallel_release_outputs.json"
if not os.path.isfile(rel_disk_path):
    raise SystemExit(f"ERROR: missing release-outputs disk sample {rel_disk_path} for N={N}")
release_disk = json.load(open(rel_disk_path))
if (
    not release_disk.get("measured_while_active")
    or release_disk.get("active_worktrees_present") != N
    or int(release_disk.get("local_release_outputs_kib", 0)) <= 0
):
    raise SystemExit(f"ERROR: invalid release-outputs disk sample for N={N}: {release_disk}")
disk_samples = proof_test_disk_samples + [release_disk]

def load_manifests(pattern, expected_reps):
    items = [json.load(open(p)) for p in sorted(glob.glob(pattern))]
    if len(items) != expected_reps:
        raise SystemExit(f"ERROR: expected {expected_reps} test manifests for {pattern}, got {len(items)}")
    for item in items:
        if not item.get("all_ok") or item.get("min_executed_per_worker", 0) < 1:
            raise SystemExit(f"ERROR: invalid executed-test manifest: {item}")
    return {
        "reps": len(items),
        "total_executed": sum(int(x["total_executed"]) for x in items),
        "total_passed": sum(int(x["total_passed"]) for x in items),
        "total_cached": sum(int(x["total_cached"]) for x in items),
        "min_executed_per_worker": min(int(x["min_executed_per_worker"]) for x in items),
        "all_ok": True,
        "runs": items,
    }

inc_test_manifest = load_manifests(f"{manifests_dir}/inc_core_test_r*.json", REPS)
pilot_test_manifest = load_manifests(f"{manifests_dir}/pilot_integration_r*.json", PILOT_REPS)

data = {
    "n": N,
    "reps": REPS,
    "pilot_reps": PILOT_REPS,
    "cold_kprove_wall_ms": round(cold_wall_ms, 2),
    "cold_kprove_worker": summarize_receipts(f"{logs_dir}/cold_kprove/w*.json"),
    "cold_kprove_stats": kprove_stats(f"{logs_dir}/cold_kprove/w*.log"),
    "warm_kprove": summarize_receipts(f"{logs_dir}/warm_kprove_r*/w*.json"),
    "warm_kprove_stats": kprove_stats(f"{logs_dir}/warm_kprove_r1/w*.log"),
    "inc_core_test": summarize_receipts(f"{logs_dir}/inc_test_r*/w*.json"),
    "inc_core_test_manifest": inc_test_manifest,
    "inc_kprove_affected": summarize_receipts(f"{logs_dir}/inc_aff_r*/w*.json"),
    "inc_kprove_affected_stats": kprove_stats(f"{logs_dir}/inc_aff_r1/w*.log"),
    "inc_kprove_full_r1": summarize_receipts(f"{logs_dir}/inc_full_r1/w*.json"),
    "pilot_integration": summarize_receipts(f"{logs_dir}/pilot_int_r*/w*.json"),
    "pilot_integration_test_manifest": pilot_test_manifest,
    "parallel_pilot_release": summarize_receipts(f"{logs_dir}/pilot_rel/w*.json"),
    "soundness_all_workers_ok": True,
    "negative_control_refuted_ok": True,
    "disk_peak_phase": peak_sample["phase"],
    "disk_kib": {
        "scope": "proof+test only",
        "measured_while_active": True,
        "active_worktrees_present": N,
        "checkout": peak_sample["checkout"],
        "outputs": peak_sample["outputs"],
        "kova_cache": peak_sample["kova_cache"],
        "kprove_cache": peak_sample["kprove_cache"],
        "peak_total": peak_sample["peak_total"],
    },
    "disk_with_release_outputs_kib": {
        "scope": "proof+test+local_release_outputs",
        "measured_while_active": True,
        "active_worktrees_present": N,
        "worktrees_checkout_kib": release_disk["worktrees_checkout_kib"],
        "local_release_outputs_kib": release_disk["local_release_outputs_kib"],
        "shared_kova_cache_kib": release_disk["shared_kova_cache_kib"],
        "shared_kprove_cache_kib": release_disk["shared_kprove_cache_kib"],
        "total_allocated_kib": release_disk["total_allocated_kib"],
    },
    "disk_samples_kib": disk_samples,
}
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)
print(
    f"  N={N}: inc_core_test P95={data['inc_core_test']['p95_ms']}ms "
    f"(exec={inc_test_manifest['total_executed']}) | "
    f"warm_proof P95={data['warm_kprove']['p95_ms']}ms | "
    f"changed_proof(--affected) P95={data['inc_kprove_affected']['p95_ms']}ms | "
    f"pilot_int P95={data['pilot_integration']['p95_ms']}ms "
    f"(exec={pilot_test_manifest['total_executed']}) | "
    f"disk(proof+test)={peak_sample['peak_total']/1024:.1f} MiB | "
    f"disk(+release_out)={release_disk['total_allocated_kib']/1024:.1f} MiB "
    f"(local_out={release_disk['local_release_outputs_kib']} KiB) "
    f"(all {N} workers oracle=PASS, neg=PASS)"
)
PY

  cleanup_active_worktrees "$REPO_ROOT" "$COMMON_GIT_DIR"
  rm -rf "$SERIES_DIR"
done

# --- PART C: Honest 3-workload runtime geomean vs Rust -O3 (kova_proved cert-v4) ---
RUNTIME_JSON="$BENCH_TMP/runtime.json"
if (( SKIP_RUNTIME == 0 )); then
  echo "--- Part C: 3-workload runtime geomean (kova_proved cert-v4 vs Rust -O3) ---"
  RT_DIR="$BENCH_TMP/runtime_bench"
  mkdir -p "$RT_DIR/stage4"
  cp -R "$REPO_ROOT/bench/stage4_bench/kova.toml" "$REPO_ROOT/bench/stage4_bench/src" "$RT_DIR/stage4/"
  RT_CERT="$RT_DIR/stage4.kproof"
  "$KPROVE_BIN" --package --emit-proof-cert="$RT_CERT" "$RT_DIR/stage4" >/dev/null
  KOVA_PROVED_CERT="$RT_CERT" "$KOVA_PROVED_BIN" build --release --out-dir="$RT_DIR/bin_proved" "$RT_DIR/stage4" >/dev/null
  if [[ ! -x "$RT_DIR/bin_proved/stage4_bench" ]]; then
    echo "ERROR: kova_proved did not produce executable $RT_DIR/bin_proved/stage4_bench" >&2
    exit 1
  fi
  python3 - "$RT_DIR/bin_proved/stage4_bench" "$REPO_ROOT/bench/simd_bench/bench_rs" \
    "$REPO_ROOT/bench/rust/target/release/bench_rust" "$RUNTIME_JSON" <<'PY'
import json, math, re, subprocess, sys, time

kova_bin, simd_rs, rust_bin, out_path = sys.argv[1:5]

def bench_median(cmd, reps=7):
    out0 = subprocess.check_output(cmd, text=True).strip()
    if not out0:
        raise SystemExit(f"ERROR: empty stdout from runtime workload {cmd}")
    times = []
    for _ in range(reps):
        t0 = time.monotonic()
        out = subprocess.check_output(cmd, text=True).strip()
        times.append((time.monotonic() - t0) * 1000.0)
        if out != out0:
            raise SystemExit(f"Non-deterministic output for {cmd}: {out0!r} vs {out!r}")
    times.sort()
    return round(times[len(times) // 2], 2), out0

def verify_parity(name, kout, rout):
    if not kout or not rout or "\n" in kout or "\n" in rout:
        raise SystemExit(f"RUNTIME PARITY ERROR [{name}]: invalid lines kova={kout!r} rust={rout!r}")
    if name == "dot_simd_1M_x60":
        km = re.fullmatch(r"dot-simd=([0-9]+)", kout)
        rm = re.fullmatch(r"dot=([0-9]+)", rout)
        if not km or not rm or int(km.group(1)) != int(rm.group(1)):
            raise SystemExit(f"RUNTIME PARITY MISMATCH [{name}]: kova={kout!r} vs rust={rout!r}")
    elif name == "sum_simd_1M_x60":
        km = re.fullmatch(r"sum-simd=([0-9]+)", kout)
        rm = re.fullmatch(r"sum=([0-9]+)", rout)
        if not km or not rm or int(km.group(1)) != int(rm.group(1)):
            raise SystemExit(f"RUNTIME PARITY MISMATCH [{name}]: kova={kout!r} vs rust={rout!r}")
    elif name == "tightloop_1M":
        pat = r"sorted_ok=([01]) first=([0-9]+) mid=([0-9]+) last=([0-9]+) checksum=([0-9]+)"
        km = re.fullmatch(pat, kout)
        rm = re.fullmatch(pat, rout)
        if not km or not rm:
            raise SystemExit(f"RUNTIME PARITY ERROR [{name}]: malformed tokens kova={kout!r} rust={rout!r}")
        kv = [int(g) for g in km.groups()]
        rv = [int(g) for g in rm.groups()]
        if kv[0] != 1 or rv[0] != 1 or kv != rv:
            raise SystemExit(f"RUNTIME PARITY MISMATCH [{name}]: kova={kout!r} vs rust={rout!r}")
    else:
        raise SystemExit(f"Unknown workload {name}")

workloads = [
    ("dot_simd_1M_x60", [kova_bin, "dot-simd"], [simd_rs, "dot"]),
    ("sum_simd_1M_x60", [kova_bin, "sum-simd"], [simd_rs, "sum"]),
    ("tightloop_1M",    [kova_bin, "tightloop"], [rust_bin, "tightloop", "1000000"]),
]

rows = []
ratios = []
for name, kcmd, rcmd in workloads:
    kms, kout = bench_median(kcmd)
    rms, rout = bench_median(rcmd)
    verify_parity(name, kout, rout)
    if rms <= 0.0:
        raise SystemExit(f"ERROR: invalid zero Rust timing on {name}")
    ratio = kms / rms
    ratios.append(ratio)
    rows.append({
        "workload": name,
        "kova_proved_ms": kms,
        "rust_ms": rms,
        "ratio": round(ratio, 3),
        "kova_output": kout,
        "rust_output": rout,
        "parity_ok": True,
    })
    print(f"  {name}: kova_proved={kms:.2f}ms vs rust={rms:.2f}ms ({ratio:.2f}x, full-token parity=OK)")

if len(rows) != 3:
    raise SystemExit(f"ERROR: expected 3 runtime workloads, got {len(rows)}")

geomean = round(math.exp(sum(math.log(r) for r in ratios) / len(ratios)), 3)
print(f"  Runtime geometric mean vs Rust -O3: {geomean:.3f}x")
with open(out_path, "w", encoding="utf-8") as f:
    json.dump({"skipped": False, "workloads": rows, "geomean_vs_rust": geomean}, f, indent=2)
PY
else
  echo '{"skipped": true, "workloads": [], "geomean_vs_rust": null}' > "$RUNTIME_JSON"
fi

# --- PART D: Aggregate raw JSON, generate Markdown report, enforce strict CI budgets ---
mkdir -p "$(dirname "$JSON_OUT")" "$(dirname "$REPORT_OUT")"
set +e
python3 - "$SERIES_JSON_DIR" "$COLD_CORE_DIR" "$WARM_PILOT_REL_DIR" "$RUNTIME_JSON" \
  "$JSON_OUT" "$REPORT_OUT" "$NO_FAIL" "$RUN_NONCE" "$REPS" "$SKIP_RUNTIME" <<'PY'
import datetime, glob, json, math, os, platform, sys

series_dir, cold_core_dir, warm_pilot_dir, runtime_json, json_out, report_out, no_fail_s, nonce, reps, skip_rt_s = sys.argv[1:11]
no_fail = no_fail_s == "1"
skip_runtime = skip_rt_s == "1"

def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = max(0, min(len(s) - 1, math.ceil((p / 100.0) * len(s)) - 1))
    return round(s[idx], 2)

def summarize_dir(d):
    ms_list = []
    rss_max = 0
    for p in sorted(glob.glob(f"{d}/r*.json")):
        rec = json.load(open(p))
        ms_list.append(float(rec["elapsed_ms"]))
        rss_max = max(rss_max, int(rec.get("max_rss_bytes", 0)))
    return {
        "samples": len(ms_list),
        "p50_ms": pct(ms_list, 50),
        "p95_ms": pct(ms_list, 95),
        "p99_ms": pct(ms_list, 99),
        "peak_rss_mib": round(rss_max / (1024.0 * 1024.0), 1),
    }

cold_core = summarize_dir(cold_core_dir)
warm_pilot_rel = summarize_dir(warm_pilot_dir)
runtime = json.load(open(runtime_json))

# Hard-fail if runtime comparison was NOT explicitly skipped but any workload is missing!
if not skip_runtime:
    expected_wl = {"dot_simd_1M_x60", "sum_simd_1M_x60", "tightloop_1M"}
    actual_wls = {w["workload"] for w in runtime.get("workloads", []) if w.get("parity_ok") is True}
    if actual_wls != expected_wl or runtime.get("geomean_vs_rust") is None:
        raise SystemExit(
            f"ERROR: missing or unverified runtime workloads (expected={sorted(expected_wl)}, actual={sorted(actual_wls)})"
        )

series = []
for p in sorted(glob.glob(f"{series_dir}/series_*.json"), key=lambda x: int(os.path.basename(x).split("_")[1].split(".")[0])):
    series.append(json.load(open(p)))

by_n = {s["n"]: s for s in series}
max_n = max(by_n.keys())
s1 = by_n.get(1)
s_hi = by_n.get(10, by_n[max_n])

budgets = []
def check_budget(metric_id, label, actual, limit, unit):
    ok = (actual is not None) and (actual <= limit)
    budgets.append({
        "id": metric_id,
        "label": label,
        "actual": actual,
        "limit": limit,
        "unit": unit,
        "status": "PASS" if ok else "OVER",
    })

if s1:
    check_budget("edit_core_test_1wt_p95", "Edit -> affected core tests P95 (1 wt)", s1["inc_core_test"]["p95_ms"], 100.0, "ms")
    check_budget("warm_proof_1wt_p95", "Warm proof P95 (1 wt)", s1["warm_kprove"]["p95_ms"], 150.0, "ms")

check_budget("edit_core_test_hi_p95", f"{s_hi['n']} parallel divergent core edits P95/agent", s_hi["inc_core_test"]["p95_ms"], 250.0, "ms")
check_budget("changed_proof_hi_p95", f"Changed proof (--affected) @ {s_hi['n']} wt P95", s_hi["inc_kprove_affected"]["p95_ms"], 1000.0, "ms")
check_budget("cold_core_release_p95", "Cold core release build P95", cold_core["p95_ms"], 200.0, "ms")
check_budget("warm_pilot_release_p95", "Warm pilot release build P95", warm_pilot_rel["p95_ms"], 1000.0, "ms")
check_budget("full_pilot_integration_hi_p95", f"Full pilot integration @ {s_hi['n']} wt P95", s_hi["pilot_integration"]["p95_ms"], 5000.0, "ms")
check_budget("total_disk_hi_mib", f"Peak active physical disk (worktrees + local release outputs + caches @ {s_hi['n']} wt)", round(s_hi["disk_with_release_outputs_kib"]["total_allocated_kib"] / 1024.0, 1), 5120.0, "MiB")
if not skip_runtime:
    check_budget("runtime_geomean_vs_rust", "Runtime geomean vs Rust -O3 (kova_proved cert-v4)", runtime["geomean_vs_rust"], 1.10, "x")

all_pass = all(b["status"] == "PASS" for b in budgets)

executed_test_manifest = {
    str(s["n"]): {
        "inc_core_test": s["inc_core_test_manifest"],
        "pilot_integration": s["pilot_integration_test_manifest"],
    }
    for s in series
}

payload = {
    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "platform": f"{platform.system()}-{platform.machine()}",
    "run_nonce": int(nonce),
    "reps": int(reps),
    "runtime_skipped": skip_runtime,
    "cold_core_release": cold_core,
    "warm_pilot_release": warm_pilot_rel,
    "series": series,
    "executed_test_manifest": executed_test_manifest,
    "runtime": runtime,
    "budgets": budgets,
    "all_budgets_pass": all_pass,
}
with open(json_out, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)

lines = [
    "# Parallel Git Worktree Scaling & Performance Budgets Report (B6)",
    "",
    f"- **Generated (UTC):** `{payload['timestamp_utc']}`",
    f"- **Platform:** `{payload['platform']}` | **Repetitions:** `{reps}` | **Run nonce:** `{nonce}`",
    "- **Methodology:** Independent divergent edits across all 5 `aq_pilot/core` modules per worker/rep; 100% per-worktree cached vs `--no-cache` soundness oracle; negative contract-refutation control per series; executed-test manifest on BOTH core and full pilot integration runs; active-phase peak physical APFS block accounting (`du -sk` before cleanup); strict full-token semantic parity oracle vs Rust `-O3`; isolated per-run worktree cleanup (no repo-wide `git worktree prune`); raw JSON in `bench/results/worktree-scale-raw.json`.",
    "",
    "## 1. Performance Budgets Gate",
    "",
    "| Metric | Actual | Budget | Status |",
    "|---|---:|---:|:---:|",
]
for b in budgets:
    lines.append(f"| {b['label']} | **{b['actual']} {b['unit']}** | <= {b['limit']} {b['unit']} | **{b['status']}** |")

lines += [
    "",
    "## 2. Worktree Scaling Matrix (Per-Agent P50 / P95 / P99)",
    "",
    "| N | Cold `kprove` wall (solver / waits) | Incr `kova test` P50 / P95 / P99 (exec) | Warm `kprove` P50 / P95 | Changed `--affected` P50 / P95 / P99 | Full pilot integration P50 / P95 (exec) | Peak Active Disk [proof+test only] (`wt` + `out` + `kova` + `kprove`) | Peak RSS | Oracle / Neg |",
    "|---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
]
for s in series:
    dk = s["disk_kib"]
    disk_str = f"**{dk['peak_total']/1024:.1f} MiB** ({dk['checkout']/1024:.1f}+{dk['outputs']/1024:.1f}+{dk['kova_cache']/1024:.1f}+{dk['kprove_cache']/1024:.1f})"
    cs = s["cold_kprove_stats"]
    peak_rss = max(
        s["cold_kprove_worker"]["peak_rss_mib"],
        s["inc_core_test"]["peak_rss_mib"],
        s["inc_kprove_affected"]["peak_rss_mib"],
        s["pilot_integration"]["peak_rss_mib"],
        s["parallel_pilot_release"]["peak_rss_mib"],
    )
    inc_exec = s["inc_core_test_manifest"]["total_executed"]
    pil_exec = s["pilot_integration_test_manifest"]["total_executed"]
    lines.append(
        f"| **{s['n']}** | {s['cold_kprove_wall_ms']/1000:.2f} s (`{cs['solver_runs']}` / `{cs['inflight_waits']}`) "
        f"| {s['inc_core_test']['p50_ms']} / **{s['inc_core_test']['p95_ms']}** / {s['inc_core_test']['p99_ms']} ms (`{inc_exec}`) "
        f"| {s['warm_kprove']['p50_ms']} / **{s['warm_kprove']['p95_ms']}** ms "
        f"| {s['inc_kprove_affected']['p50_ms']} / **{s['inc_kprove_affected']['p95_ms']}** / {s['inc_kprove_affected']['p99_ms']} ms "
        f"| {s['pilot_integration']['p50_ms']} / **{s['pilot_integration']['p95_ms']}** ms (`{pil_exec}`) "
        f"| {disk_str} | {peak_rss:.1f} MiB | PASS / PASS |"
    )

lines += [
    "",
    "### 2.1 Active Physical Disk Including Per-Worker Release Outputs (`kova build --release`, R5-012)",
    "",
    "The matrix above measures `proof+test only` disk (where `kova test` stores cached test artifacts in the shared Kova cache, leaving `out=0.0 MiB` inside worktrees). To account honestly for per-worker release binaries, each divergent worktree additionally runs `kova build --release` in parallel (`aq_pilot/kova-out/release/aq_pilot`) and is measured via `du -sk` while all N worktrees remain active:",
    "",
    "| N | Parallel `kova build --release` P50 / P95 | `worktrees_checkout_kib` | `local_release_outputs_kib` | `shared_kova_cache_kib` | `shared_kprove_cache_kib` | `total_allocated_kib` (Total MiB) |",
    "|---:|---:|---:|---:|---:|---:|---:|",
]
for s in series:
    dr = s["disk_with_release_outputs_kib"]
    pr = s["parallel_pilot_release"]
    lines.append(
        f"| **{s['n']}** | {pr['p50_ms']} / **{pr['p95_ms']}** ms "
        f"| {dr['worktrees_checkout_kib']} KiB ({dr['worktrees_checkout_kib']/1024:.1f} MiB) "
        f"| **{dr['local_release_outputs_kib']} KiB** ({dr['local_release_outputs_kib']/1024:.2f} MiB) "
        f"| {dr['shared_kova_cache_kib']} KiB ({dr['shared_kova_cache_kib']/1024:.1f} MiB) "
        f"| {dr['shared_kprove_cache_kib']} KiB ({dr['shared_kprove_cache_kib']/1024:.1f} MiB) "
        f"| **{dr['total_allocated_kib']} KiB ({dr['total_allocated_kib']/1024:.1f} MiB)** |"
    )

lines += [
    "",
    "## 3. Single-Tree Release Builds",
    "",
    f"- **Cold core release (`rust_bridge/kova_ffi` -> `.a` + `.dylib` + `.h`):** P50=`{cold_core['p50_ms']} ms`, P95=**`{cold_core['p95_ms']} ms`**, P99=`{cold_core['p99_ms']} ms` (peak RSS `{cold_core['peak_rss_mib']} MiB`)",
    f"- **Warm pilot release (`aq_pilot` SQLite + yyjson + HTTP/1.1 after 1-line edit):** P50=`{warm_pilot_rel['p50_ms']} ms`, P95=**`{warm_pilot_rel['p95_ms']} ms`**, P99=`{warm_pilot_rel['p99_ms']} ms` (peak RSS `{warm_pilot_rel['peak_rss_mib']} MiB`)",
    "",
]
if not skip_runtime:
    lines += [
        "## 4. Runtime vs Rust `-O3` (`kova_proved` + `kprove-cert-v4`)",
        "",
        "| Workload | `kova_proved` median | Rust `-O3` median | Ratio | Full-Token Semantic Parity |",
        "|---|---:|---:|---:|:---:|",
    ]
    for w in runtime["workloads"]:
        lines.append(f"| `{w['workload']}` | {w['kova_proved_ms']} ms | {w['rust_ms']} ms | **{w['ratio']}x** | PASS |")
    lines.append(f"\n- **Geometric mean vs Rust `-O3`:** **`{runtime['geomean_vs_rust']}x`** (budget `<= 1.10x`)")
else:
    lines += [
        "## 4. Runtime vs Rust `-O3`",
        "",
        "- Explicitly skipped via `--skip-runtime`.",
    ]

report_txt = "\n".join(lines) + "\n"
with open(report_out, "w", encoding="utf-8") as f:
    f.write(report_txt)

print("\n" + report_txt)
if not all_pass and not no_fail:
    print("BUDGET GATE FAILED: one or more budgets exceeded (re-run with --no-fail for diagnostic mode).", file=sys.stderr)
    sys.exit(1)
PY
gate_rc=$?
set -e
exit "$gate_rc"
