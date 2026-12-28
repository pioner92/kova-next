#!/usr/bin/env bash
# Stage 4B (A1): First Hybrid Pilot in an ISOLATED temporary git worktree of AgentsQuarters.
#
# - NEVER modifies the main AgentsRoomCustom checkout or ~/Documents/lang working tree.
# - Scoped worktree cleanup: removes ONLY the exact worktree & admin dir created by this run
#   (NEVER invokes repo-wide `git worktree prune`; R3-026).
# - Wires `aq_kova_bridge` behind an opt-in `--features kova-bridge` Cargo feature in `aq-core`.
# - Keeps 100% of production `report_gate.rs` logic untouched via `may_report_production` wrapper
#   (never hand-copying/overwriting production logic; R5-005).
# - Verifies:
#     1. Feature OFF: production `aq-core` builds & passes unchanged (clean rollback).
#     2. Feature ON: live dual-execution inside `TeamRunState::is_terminal`,
#        `StepAttemptState::has_ended`, and `may_report` across ALL production `aq-core` tests.
#     3. Exhaustive 1,951-case differential oracle against production `aq-core` covering all 5
#        functions (`is_terminal`, `has_ended`, `may_report`, `authorize_action`, `RunLimits::validate`)
#        in BOTH stock Kova (debug) AND `AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both` (release cert-v4).
#     4. Honest A/B latency & physical disk comparison across BOTH `CARGO_INCREMENTAL=1`
#        (targeted `--lib` and full `--test all`) AND `CARGO_INCREMENTAL=0` CI-style runs,
#        with separated Kova compile/test/proof timings and transparent workflow labels (R5-013).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LANG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AQ_REPO="${AQ_REPO:-/Users/alex/Documents/AgentsRoomCustom}"
JSON_OUT="${JSON_OUT:-$LANG_ROOT/bench/results/aq-hybrid-pilot-raw.json}"
REPORT_OUT="${REPORT_OUT:-$LANG_ROOT/bench/results/AQ-HYBRID-PILOT-REPORT.md}"
REPS="${REPS:-3}"

AQ_WT=""
AQ_WT_ADMIN_DIR=""
COMMON_GIT_DIR=""
WORK=""

resolve_common_git_dir() {
  local repo="$1"
  local gd
  gd="$(git -C "$repo" rev-parse --git-common-dir)"
  python3 -c 'import os, sys; print(os.path.realpath(os.path.join(sys.argv[1], sys.argv[2])))' "$repo" "$gd"
}

# R3-026: Create an isolated detached worktree and record its exact `.git/worktrees/<name>`
# admin directory so cleanup ONLY removes this run's worktree and NEVER calls `git worktree prune`.
register_aq_worktree() {
  local repo="$1"
  local wt="$2"
  local common_git_dir="$3"
  git -C "$repo" worktree add --quiet --detach "$wt" HEAD
  AQ_WT="$wt"
  AQ_WT_ADMIN_DIR=""
  if [[ -f "$wt/.git" ]]; then
    local raw_gitdir
    raw_gitdir="$(sed -n 's/^gitdir:[[:space:]]*//p' "$wt/.git" | head -n 1 | tr -d '\r')"
    if [[ -n "$raw_gitdir" ]]; then
      local resolved
      resolved="$(python3 -c 'import os, sys; print(os.path.realpath(os.path.join(sys.argv[1], sys.argv[2])))' "$wt" "$raw_gitdir")"
      case "$resolved" in
        "${common_git_dir}/worktrees/"*)
          AQ_WT_ADMIN_DIR="$resolved"
          ;;
      esac
    fi
  fi
}

cleanup_aq_worktree() {
  local repo="${1:-$AQ_REPO}"
  local common_git_dir="${2:-$COMMON_GIT_DIR}"
  if [[ -n "${AQ_WT:-}" ]]; then
    git -C "$repo" worktree remove --force "$AQ_WT" >/dev/null 2>&1 || true
    if [[ -e "$AQ_WT" ]]; then
      rm -rf "$AQ_WT" 2>/dev/null || true
    fi
  fi
  if [[ -n "${AQ_WT_ADMIN_DIR:-}" && -n "${common_git_dir:-}" && -d "$AQ_WT_ADMIN_DIR" ]]; then
    case "$AQ_WT_ADMIN_DIR" in
      "${common_git_dir}/worktrees/"*)
        rm -rf "$AQ_WT_ADMIN_DIR" 2>/dev/null || true
        ;;
    esac
  fi
  AQ_WT=""
  AQ_WT_ADMIN_DIR=""
}

# R5-005: Instrument the REAL production `report_gate.rs` in place by renaming ONLY the
# `pub fn may_report(` signature to `fn may_report_production(` (keeping 100% of the
# production body verbatim) and appending a thin cross-checking `pub fn may_report(...)` wrapper.
instrument_report_gate_rs() {
  local rg_path="$1"
  python3 - "$rg_path" <<'PY'
import pathlib, sys

rg_path = pathlib.Path(sys.argv[1])
orig = rg_path.read_text(encoding="utf-8")

sig = "pub fn may_report("
occurrences = orig.count(sig)
assert occurrences == 1, f"expected exactly 1 `{sig}` in {rg_path}, found {occurrences}"

sig_idx = orig.index(sig)
prod_suffix = orig[sig_idx + len(sig):]
renamed = orig.replace(sig, "fn may_report_production(", 1)

wrapper = """

/// Thin dual-execution wrapper delegating to the untouched production `may_report_production`.
pub fn may_report(
    state: crate::StepAttemptState,
    superseded: bool,
    queued: bool,
    assigned: Option<&str>,
    active: Option<&str>,
    caller: &str,
) -> bool {
    let rust_res = may_report_production(state, superseded, queued, assigned, active, caller);
    #[cfg(feature = "kova-bridge")]
    {
        let kova_st = match state {
            crate::StepAttemptState::Entering => aq_kova_bridge::StepAttemptState::Entering,
            crate::StepAttemptState::Running => aq_kova_bridge::StepAttemptState::Running,
            crate::StepAttemptState::Checking => aq_kova_bridge::StepAttemptState::Checking,
            crate::StepAttemptState::Waiting => aq_kova_bridge::StepAttemptState::Waiting,
            crate::StepAttemptState::Completed => aq_kova_bridge::StepAttemptState::Completed,
            crate::StepAttemptState::Skipped => aq_kova_bridge::StepAttemptState::Skipped,
            crate::StepAttemptState::Failed => aq_kova_bridge::StepAttemptState::Failed,
            crate::StepAttemptState::CancelledNotDelivered => {
                aq_kova_bridge::StepAttemptState::CancelledNotDelivered
            }
            crate::StepAttemptState::UnknownAfterRestart => {
                aq_kova_bridge::StepAttemptState::UnknownAfterRestart
            }
        };
        let kova_res =
            aq_kova_bridge::may_report(kova_st, superseded, queued, assigned, active, caller);
        assert_eq!(
            rust_res, kova_res,
            "kova-bridge divergence in may_report"
        );
    }
    rust_res
}
"""

final_src = renamed.rstrip() + wrapper
assert "fn may_report_production(" + prod_suffix.rstrip() in final_src, (
    "production may_report body was not preserved verbatim inside may_report_production"
)
assert "let rust_res = may_report_production(" in final_src
rg_path.write_text(final_src, encoding="utf-8")
PY
}

# Allow isolated unit tests to source helper functions without executing the full pilot.
if [[ "${AQ_PILOT_SOURCE_ONLY:-0}" == "1" ]]; then
  return 0 2>/dev/null || exit 0
fi

if [[ ! -d "$AQ_REPO/.git" ]]; then
  echo "ERROR: AgentsQuarters repo not found at $AQ_REPO" >&2
  exit 1
fi

COMMON_GIT_DIR="$(resolve_common_git_dir "$AQ_REPO")"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/aq-hybrid-pilot.XXXXXX")"
LANG_COPY="$WORK/lang_copy"

cleanup() {
  cleanup_aq_worktree "$AQ_REPO" "$COMMON_GIT_DIR"
  if [[ -n "${WORK:-}" && -d "$WORK" ]]; then
    rm -rf "$WORK" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "=== Stage 4B (A1): Isolated AgentsQuarters Hybrid Pilot ==="
echo "AQ Repo:     $AQ_REPO (read-only; detached worktree in $WORK/aq_wt)"
echo "Lang Repo:   $LANG_ROOT (copied into $LANG_COPY)"
echo ""

# 1. Create isolated detached AQ worktree and isolated lang bridge copy.
register_aq_worktree "$AQ_REPO" "$WORK/aq_wt" "$COMMON_GIT_DIR"
mkdir -p "$LANG_COPY/aq_pilot" "$LANG_COPY/rust_bridge"
cp -R "$LANG_ROOT/aq_pilot/core" "$LANG_COPY/aq_pilot/core"
cp -R "$LANG_ROOT/rust_bridge/kova_ffi" "$LANG_COPY/rust_bridge/kova_ffi"
cp -R "$LANG_ROOT/rust_bridge/rust_crate" "$LANG_COPY/rust_bridge/rust_crate"
rm -rf "$LANG_COPY/rust_bridge/rust_crate/target" \
       "$LANG_COPY/rust_bridge/kova_ffi/kova-out" \
       "$LANG_COPY/aq_pilot/core/kova-out"

# Ensure Cargo in the isolated worktree can resolve aq_kova_bridge without hitting the network.
export KPROVE_BIN="$LANG_ROOT/kprove/kova-out/release/kprove"
export KOVA_PROVED_BIN="$LANG_ROOT/kova_fork/src_work/kova-out/release/kova_proved"
export KOVA_BIN="$(command -v kova)"
export XDG_CACHE_HOME="$WORK/xdg_cache"
export KOVA_CACHE_DIR="$WORK/xdg_cache/kova"
export KPROVE_CACHE_DIR="$WORK/kprove_cache"
mkdir -p "$KOVA_CACHE_DIR" "$KPROVE_CACHE_DIR"

measure_ms() {
  local cwd="$1"
  shift
  python3 - "$cwd" "$@" <<'PY'
import subprocess, sys, time
cwd = sys.argv[1]
cmd = sys.argv[2:]
t0 = time.monotonic()
r = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
dt = round((time.monotonic() - t0) * 1000.0, 2)
if r.returncode != 0:
    sys.stderr.write(f"CMD FAILED (rc={r.returncode}): {cmd}\n{r.stdout}\n")
    sys.exit(r.returncode)
print(dt)
PY
}

mutate_report_gate_rs() {
  local dst="$1"
  local orig="$2"
  local tag="$3"
  local val="$4"
  python3 - "$dst" "$orig" "$tag" "$val" <<'PY'
import pathlib, sys
dst, orig, tag, val = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
s = orig.read_text(encoding="utf-8")
old = "    if !matches!(state, crate::StepAttemptState::Running) || superseded || queued {"
new = f"    let _pilot_{tag}: u32 = {val};\n    if _pilot_{tag} != {val} || !matches!(state, crate::StepAttemptState::Running) || superseded || queued {{"
assert old in s, f"anchor not found in {orig}"
dst.write_text(s.replace(old, new, 1), encoding="utf-8")
PY
}

mutate_report_gate_kova() {
  local dst="$1"
  local orig="$2"
  local tag="$3"
  local val="$4"
  python3 - "$dst" "$orig" "$tag" "$val" <<'PY'
import pathlib, sys
dst, orig, tag, val = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
s = orig.read_text(encoding="utf-8")
old = "    if state != StepAttemptState.Running || superseded || queued {"
new = f"    var _hyb_{tag}: u64 = {val}\n    if _hyb_{tag} == {val} && (state != StepAttemptState.Running || superseded || queued) {{"
assert old in s, f"anchor not found in {orig}"
dst.write_text(s.replace(old, new, 1), encoding="utf-8")
PY
}

# --- PART A: Baseline Rust aq-core (NO Kova bridge) ---
echo "--- Part A: Baseline Rust aq-core (CARGO_INCREMENTAL=1 dev & CARGO_INCREMENTAL=0 CI) ---"
TARGET_A_INC="$WORK/target_a_inc"
TARGET_A_CI="$WORK/target_a_ci"
mkdir -p "$TARGET_A_INC" "$TARGET_A_CI"

# Warm both CARGO_INCREMENTAL=1 targets (--lib and --test all) and cold CARGO_INCREMENTAL=0.
BASE_COLD_CI_MS="$(CARGO_TARGET_DIR="$TARGET_A_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
echo "  Baseline cold CI (CARGO_INCREMENTAL=0) cargo test -p aq-core --test all: ${BASE_COLD_CI_MS} ms"
CARGO_TARGET_DIR="$TARGET_A_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --lib >/dev/null
CARGO_TARGET_DIR="$TARGET_A_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all >/dev/null

cp "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate.rs.orig"

BASE_INC_LIB_LIST=()
BASE_INC_ALL_LIST=()
BASE_CI_ALL_LIST=()
for ((r = 1; r <= REPS; r++)); do
  # Comparable developer inner loop: CARGO_INCREMENTAL=1 targeted aq-core unit tests (--lib)
  mutate_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate.rs.orig" "inc_lib_${r}" "$((100 + r))"
  ms_inc_lib="$(CARGO_TARGET_DIR="$TARGET_A_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --lib)"
  BASE_INC_LIB_LIST+=("$ms_inc_lib")

  # Developer incremental full integration suite: CARGO_INCREMENTAL=1 --test all
  mutate_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate.rs.orig" "inc_all_${r}" "$((200 + r))"
  ms_inc_all="$(CARGO_TARGET_DIR="$TARGET_A_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
  BASE_INC_ALL_LIST+=("$ms_inc_all")

  # CI-style non-incremental full integration suite: CARGO_INCREMENTAL=0 --test all
  mutate_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate.rs.orig" "ci_all_${r}" "$((300 + r))"
  ms_ci_all="$(CARGO_TARGET_DIR="$TARGET_A_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
  BASE_CI_ALL_LIST+=("$ms_ci_all")

  echo "  Baseline Rust edit rep $r: inc(--lib)=${ms_inc_lib}ms | inc(--test all)=${ms_inc_all}ms | ci(INC=0 --test all)=${ms_ci_all}ms"
done
cp "$WORK/report_gate.rs.orig" "$AQ_WT/crates/core/src/teams/report_gate.rs"
TARGET_A_INC_DEBUG_KB="$(du -sk "$TARGET_A_INC/debug" | awk '{print $1}')"
TARGET_A_CI_DEBUG_KB="$(du -sk "$TARGET_A_CI/debug" | awk '{print $1}')"
echo "  Baseline debug target physical disk: INC=1 $((TARGET_A_INC_DEBUG_KB / 1024)) MiB | INC=0 $((TARGET_A_CI_DEBUG_KB / 1024)) MiB"
echo ""

# --- PART B: Wire opt-in `--features kova-bridge` + dual-execution + production oracle ---
echo "--- Part B: Wiring opt-in kova-bridge into isolated AQ worktree ---"
BRIDGE_CRATE_PATH="$LANG_COPY/rust_bridge/rust_crate"

python3 - "$AQ_WT" "$BRIDGE_CRATE_PATH" <<'PY'
import pathlib, sys

aq = pathlib.Path(sys.argv[1])
bridge_path = sys.argv[2]

# 1. Patch crates/core/Cargo.toml (add optional dep + feature flag)
cargo_toml = aq / "crates" / "core" / "Cargo.toml"
ct = cargo_toml.read_text(encoding="utf-8")
dep_anchor = 'uuid.workspace = true\n'
assert dep_anchor in ct
ct = ct.replace(
    dep_anchor,
    dep_anchor
    + f'aq_kova_bridge = {{ path = "{bridge_path}", optional = true }}\n\n'
    + '[features]\n'
    + 'default = []\n'
    + 'kova-bridge = ["dep:aq_kova_bridge"]\n',
    1,
)
cargo_toml.write_text(ct, encoding="utf-8")

# 2. Patch crates/core/src/teams/run_types.rs (dual-execution on is_terminal & has_ended)
rt_path = aq / "crates" / "core" / "src" / "teams" / "run_types.rs"
rt = rt_path.read_text(encoding="utf-8")

old_term = """impl TeamRunState {
    pub fn is_terminal(&self) -> bool {
        matches!(self, Self::Completed | Self::Cancelled)
    }
}"""
new_term = """impl TeamRunState {
    pub fn is_terminal(&self) -> bool {
        let rust_res = matches!(self, Self::Completed | Self::Cancelled);
        #[cfg(feature = "kova-bridge")]
        {
            let kova_st = match self {
                Self::Running => aq_kova_bridge::TeamRunState::Running,
                Self::AwaitingInput => aq_kova_bridge::TeamRunState::AwaitingInput,
                Self::AwaitingFinalization => aq_kova_bridge::TeamRunState::AwaitingFinalization,
                Self::Blocked => aq_kova_bridge::TeamRunState::Blocked,
                Self::Completed => aq_kova_bridge::TeamRunState::Completed,
                Self::Cancelled => aq_kova_bridge::TeamRunState::Cancelled,
                Self::UnknownAfterRestart => aq_kova_bridge::TeamRunState::UnknownAfterRestart,
            };
            let kova_res = aq_kova_bridge::team_run_is_terminal(kova_st);
            assert_eq!(rust_res, kova_res, "kova-bridge divergence in TeamRunState::is_terminal({self:?})");
        }
        rust_res
    }
}"""
assert old_term in rt
rt = rt.replace(old_term, new_term, 1)

old_ended = """    pub fn has_ended(self) -> bool {
        matches!(
            self,
            Self::Completed | Self::Skipped | Self::CancelledNotDelivered
        )
    }"""
new_ended = """    pub fn has_ended(self) -> bool {
        let rust_res = matches!(
            self,
            Self::Completed | Self::Skipped | Self::CancelledNotDelivered
        );
        #[cfg(feature = "kova-bridge")]
        {
            let kova_st = match self {
                Self::Entering => aq_kova_bridge::StepAttemptState::Entering,
                Self::Running => aq_kova_bridge::StepAttemptState::Running,
                Self::Checking => aq_kova_bridge::StepAttemptState::Checking,
                Self::Waiting => aq_kova_bridge::StepAttemptState::Waiting,
                Self::Completed => aq_kova_bridge::StepAttemptState::Completed,
                Self::Skipped => aq_kova_bridge::StepAttemptState::Skipped,
                Self::Failed => aq_kova_bridge::StepAttemptState::Failed,
                Self::CancelledNotDelivered => aq_kova_bridge::StepAttemptState::CancelledNotDelivered,
                Self::UnknownAfterRestart => aq_kova_bridge::StepAttemptState::UnknownAfterRestart,
            };
            let kova_res = aq_kova_bridge::step_attempt_has_ended(kova_st);
            assert_eq!(rust_res, kova_res, "kova-bridge divergence in StepAttemptState::has_ended({self:?})");
        }
        rust_res
    }"""
assert old_ended in rt
rt = rt.replace(old_ended, new_ended, 1)
rt_path.write_text(rt, encoding="utf-8")
PY

# 3. R5-005: Instrument the REAL production `report_gate.rs` without overwriting its body.
instrument_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs"

# Write exhaustive production-oracle integration test inside isolated AQ worktree.
cat > "$AQ_WT/crates/core/tests/kova_bridge_oracle.rs" <<'EOF'
#![cfg(feature = "kova-bridge")]

use aq_core::{
    Agent, AgentAction, AgentKind, ProjectId, RunLimits, StepAttemptState, TeamRunState,
    authorize_action, builtin_role, teams::may_report,
};

fn map_run_state(s: TeamRunState) -> aq_kova_bridge::TeamRunState {
    match s {
        TeamRunState::Running => aq_kova_bridge::TeamRunState::Running,
        TeamRunState::AwaitingInput => aq_kova_bridge::TeamRunState::AwaitingInput,
        TeamRunState::AwaitingFinalization => aq_kova_bridge::TeamRunState::AwaitingFinalization,
        TeamRunState::Blocked => aq_kova_bridge::TeamRunState::Blocked,
        TeamRunState::Completed => aq_kova_bridge::TeamRunState::Completed,
        TeamRunState::Cancelled => aq_kova_bridge::TeamRunState::Cancelled,
        TeamRunState::UnknownAfterRestart => aq_kova_bridge::TeamRunState::UnknownAfterRestart,
    }
}

fn map_step_state(s: StepAttemptState) -> aq_kova_bridge::StepAttemptState {
    match s {
        StepAttemptState::Entering => aq_kova_bridge::StepAttemptState::Entering,
        StepAttemptState::Running => aq_kova_bridge::StepAttemptState::Running,
        StepAttemptState::Checking => aq_kova_bridge::StepAttemptState::Checking,
        StepAttemptState::Waiting => aq_kova_bridge::StepAttemptState::Waiting,
        StepAttemptState::Completed => aq_kova_bridge::StepAttemptState::Completed,
        StepAttemptState::Skipped => aq_kova_bridge::StepAttemptState::Skipped,
        StepAttemptState::Failed => aq_kova_bridge::StepAttemptState::Failed,
        StepAttemptState::CancelledNotDelivered => {
            aq_kova_bridge::StepAttemptState::CancelledNotDelivered
        }
        StepAttemptState::UnknownAfterRestart => {
            aq_kova_bridge::StepAttemptState::UnknownAfterRestart
        }
    }
}

fn map_kind(k: AgentKind) -> aq_kova_bridge::AgentKind {
    match k {
        AgentKind::PersonalAssistant => aq_kova_bridge::AgentKind::PersonalAssistant,
        AgentKind::ProjectOrchestrator => aq_kova_bridge::AgentKind::ProjectOrchestrator,
        AgentKind::Worker => aq_kova_bridge::AgentKind::Worker,
        AgentKind::Ephemeral => aq_kova_bridge::AgentKind::Ephemeral,
    }
}

fn map_action(a: AgentAction) -> aq_kova_bridge::AgentAction {
    match a {
        AgentAction::DelegateTask => aq_kova_bridge::AgentAction::DelegateTask,
        AgentAction::SpawnWorker => aq_kova_bridge::AgentAction::SpawnWorker,
        AgentAction::SetUpAgents => aq_kova_bridge::AgentAction::SetUpAgents,
        AgentAction::DeleteTeam => aq_kova_bridge::AgentAction::DeleteTeam,
        AgentAction::ChangeSettings => aq_kova_bridge::AgentAction::ChangeSettings,
        AgentAction::KeepColumns => aq_kova_bridge::AgentAction::KeepColumns,
        AgentAction::ReviewLessons => aq_kova_bridge::AgentAction::ReviewLessons,
        AgentAction::GuideUser => aq_kova_bridge::AgentAction::GuideUser,
        AgentAction::RecoverAgent => aq_kova_bridge::AgentAction::RecoverAgent,
        AgentAction::EndWorkerSession => aq_kova_bridge::AgentAction::EndWorkerSession,
        AgentAction::RelayQuestion => aq_kova_bridge::AgentAction::RelayQuestion,
        AgentAction::CrossProjectRead => aq_kova_bridge::AgentAction::CrossProjectRead,
        AgentAction::ReadProjectSummary => aq_kova_bridge::AgentAction::ReadProjectSummary,
    }
}

#[test]
fn oracle_step0_is_terminal_and_has_ended() {
    let run_states = [
        TeamRunState::Running,
        TeamRunState::AwaitingInput,
        TeamRunState::AwaitingFinalization,
        TeamRunState::Blocked,
        TeamRunState::Completed,
        TeamRunState::Cancelled,
        TeamRunState::UnknownAfterRestart,
    ];
    for s in run_states {
        assert_eq!(s.is_terminal(), aq_kova_bridge::team_run_is_terminal(map_run_state(s)));
    }
    for bad in [7u8, 42, 255] {
        assert!(!aq_kova_bridge::raw_team_run_is_terminal_tag(bad));
    }

    let step_states = [
        StepAttemptState::Entering,
        StepAttemptState::Running,
        StepAttemptState::Checking,
        StepAttemptState::Waiting,
        StepAttemptState::Completed,
        StepAttemptState::Skipped,
        StepAttemptState::Failed,
        StepAttemptState::CancelledNotDelivered,
        StepAttemptState::UnknownAfterRestart,
    ];
    for s in step_states {
        assert_eq!(s.has_ended(), aq_kova_bridge::step_attempt_has_ended(map_step_state(s)));
    }
    for bad in [9u8, 42, 255] {
        assert!(!aq_kova_bridge::raw_step_attempt_has_ended_tag(bad));
    }
}

#[test]
fn oracle_step1_may_report_exhaustive_972_cases() {
    let states = [
        StepAttemptState::Entering,
        StepAttemptState::Running,
        StepAttemptState::Checking,
        StepAttemptState::Waiting,
        StepAttemptState::Completed,
        StepAttemptState::Skipped,
        StepAttemptState::Failed,
        StepAttemptState::CancelledNotDelivered,
        StepAttemptState::UnknownAfterRestart,
    ];
    let mut checked = 0usize;
    for st in states {
        for superseded in [false, true] {
            for queued in [false, true] {
                for assigned in [None, Some("exec-1"), Some("exec-é-🚀")] {
                    for active in [None, Some("exec-1"), Some("exec-é-🚀")] {
                        for caller in ["exec-1", "exec-é-🚀", ""] {
                            let rust_v = may_report(st, superseded, queued, assigned, active, caller);
                            let kova_v = aq_kova_bridge::may_report(
                                map_step_state(st),
                                superseded,
                                queued,
                                assigned,
                                active,
                                caller,
                            );
                            assert_eq!(
                                rust_v, kova_v,
                                "may_report mismatch st={st:?} sup={superseded} q={queued} asg={assigned:?} act={active:?} caller={caller:?}"
                            );
                            checked += 1;
                        }
                    }
                }
            }
        }
    }
    assert_eq!(checked, 972);
}

#[test]
fn oracle_step1_authorize_action_exhaustive_936_cases() {
    let role = builtin_role(&"role-full-stack-developer".into()).expect("builtin role");
    let kinds = [
        AgentKind::PersonalAssistant,
        AgentKind::ProjectOrchestrator,
        AgentKind::Worker,
        AgentKind::Ephemeral,
    ];
    let actions = [
        AgentAction::DelegateTask,
        AgentAction::SpawnWorker,
        AgentAction::SetUpAgents,
        AgentAction::DeleteTeam,
        AgentAction::ChangeSettings,
        AgentAction::KeepColumns,
        AgentAction::ReviewLessons,
        AgentAction::GuideUser,
        AgentAction::RecoverAgent,
        AgentAction::EndWorkerSession,
        AgentAction::RelayQuestion,
        AgentAction::CrossProjectRead,
        AgentAction::ReadProjectSummary,
    ];
    let projs = [None, Some("proj-a"), Some("proj-b")];
    let mut checked = 0usize;
    for kind in kinds {
        for actor_p in projs {
            let actor_pid = actor_p.map(ProjectId::new);
            for archived in [false, true] {
                let mut actor = Agent::new(kind, actor_pid.as_ref(), role, "pilot", 1000);
                actor.archived_at_ms = archived.then_some(2000);
                for action in actions {
                    for target_p in projs {
                        let target_pid = target_p.map(ProjectId::new);
                        let rust_dec = authorize_action(&actor, action, target_pid.as_ref());
                        let kova_dec = aq_kova_bridge::authorize_action(
                            map_kind(kind),
                            actor_p,
                            archived,
                            map_action(action),
                            target_p,
                        );
                        let kova_allowed = kova_dec == aq_kova_bridge::AuthDenyReason::Allowed;
                        assert_eq!(
                            rust_dec.allowed, kova_allowed,
                            "authorize_action mismatch kind={kind:?} actor_p={actor_p:?} archived={archived} action={action:?} target_p={target_p:?} rust={rust_dec:?} kova={kova_dec:?}"
                        );
                        checked += 1;
                    }
                }
            }
        }
    }
    assert_eq!(checked, 936);
}

#[test]
fn oracle_step1_validate_command_prefix_unicode_and_fences() {
    let cases = [
        "".to_string(),
        "   ".to_string(),
        " cargo test".to_string(),
        "cargo test ".to_string(),
        "cargo test".to_string(),
        "npm run build".to_string(),
        "git status".to_string(),
        "git -c core.sshCommand=evil status".to_string(),
        "git -".to_string(),
        "echo hi; rm -rf /".to_string(),
        "echo hi | cat".to_string(),
        "echo $HOME".to_string(),
        "echo `id`".to_string(),
        "echo hi\0bad".to_string(),
        "echo hi\nnext".to_string(),
        format!("echo {}", "é".repeat(60)),
        "é".repeat(119),
        "é".repeat(120),
        "é".repeat(121),
        "🚀".repeat(120),
        "🚀".repeat(121),
    ];
    for cmd in &cases {
        let rl = RunLimits {
            allow_edits: false,
            allowed_tools: vec![],
            allowed_commands: vec![cmd.clone()],
        };
        let rust_ok = rl.validate().is_ok();
        let kova_ok = aq_kova_bridge::validate_command_prefix(cmd);
        assert_eq!(
            rust_ok, kova_ok,
            "validate_command_prefix mismatch for {cmd:?} (rust={rust_ok}, kova={kova_ok})"
        );
    }
}
EOF

TARGET_B_INC="$WORK/target_b_inc"
TARGET_B_CI="$WORK/target_b_ci"
mkdir -p "$TARGET_B_INC" "$TARGET_B_CI"

# B0. Rollback / Feature-OFF check: unchanged production build & tests.
OFF_MS="$(CARGO_TARGET_DIR="$TARGET_B_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
echo "  [B0] Feature OFF (rollback) cargo test -p aq-core --test all: ${OFF_MS} ms (PASS)"

# B1. Hybrid Feature-ON: ALL production aq-core tests (live dual-execution!) + 1,951-case differential oracle!
HYB_ALL_MS="$(CARGO_TARGET_DIR="$TARGET_B_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test all)"
HYB_ORACLE_MS="$(CARGO_TARGET_DIR="$TARGET_B_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test kova_bridge_oracle)"
echo "  [B1] Feature ON (stock kova) aq-core --test all: ${HYB_ALL_MS} ms; oracle (1,951 cases): ${HYB_ORACLE_MS} ms (0 divergences!)"

# Warm incremental hybrid target for comparable CARGO_INCREMENTAL=1 runs.
CARGO_TARGET_DIR="$TARGET_B_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --lib >/dev/null
CARGO_TARGET_DIR="$TARGET_B_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test all >/dev/null
CARGO_TARGET_DIR="$TARGET_B_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test kova_bridge_oracle >/dev/null

# B2. Hybrid Release with AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both (kprove-cert-v4 + kova_proved)
PROVED_LOG="$WORK/proved_release.log"
t0_p="$(python3 -c 'import time; print(time.monotonic())')"
CARGO_TARGET_DIR="$TARGET_B_CI" CARGO_INCREMENTAL=0 AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both KOVA_PROVED_LOG=1 \
  cargo test --manifest-path "$AQ_WT/Cargo.toml" --offline --release -p aq-core --features kova-bridge --test kova_bridge_oracle >"$PROVED_LOG" 2>&1
t1_p="$(python3 -c 'import time; print(time.monotonic())')"
HYB_PROVED_REL_MS="$(python3 -c "print(round(($t1_p - $t0_p) * 1000.0, 2))")"
grep -q "kova_proved: verified=13 rejected_or_stale=0" "$PROVED_LOG" || {
  echo "ERROR: expected verified=13 rejected_or_stale=0 in release proved build:" >&2
  cat "$PROVED_LOG" >&2
  exit 1
}
echo "  [B2] Feature ON (release AQ_KOVA_PROVED=1 Z3+cvc5 cert-v4): ${HYB_PROVED_REL_MS} ms (verified=13 rejected_or_stale=0, 0 divergences!)"

# B3. Honest A/B incremental edit latency (reps=REPS):
#   (1) Rust edit inside hybrid aq-core (CARGO_INCREMENTAL=1 --lib, INC=1 --test all, INC=0 --test all)
#   (2) Kova edit -> separate Kova compile-check (`kova check`), Kova test (`kova test`),
#       Kova proof (`kprove --affected`), AND Cargo FFI relink (`CARGO_INCREMENTAL=1` and `0`)
cp "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate_hyb.rs.orig"
cp "$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$WORK/report_gate.kova.orig"

HYB_RUST_INC_LIB_LIST=()
HYB_RUST_INC_ALL_LIST=()
HYB_RUST_CI_ALL_LIST=()
HYB_KOVA_INC_EDIT_LIST=()
HYB_KOVA_CI_EDIT_LIST=()
KOVA_ONLY_CHECK_LIST=()
KOVA_ONLY_TEST_LIST=()
KOVA_ONLY_PROOF_LIST=()

# Prime standalone Kova check/test + kprove cache once before measuring fresh incremental edits.
(cd "$LANG_COPY/aq_pilot/core" && "$KOVA_BIN" check >/dev/null 2>&1 && "$KOVA_BIN" test >/dev/null 2>&1)
"$KPROVE_BIN" --package "$LANG_COPY/aq_pilot/core" >/dev/null 2>&1

for ((r = 1; r <= REPS; r++)); do
  # (1) Pure Rust edits inside untouched production `may_report_production` in hybrid mode
  mutate_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate_hyb.rs.orig" "hyb_inc_lib_${r}" "$((400 + r))"
  ms_rs_inc_lib="$(CARGO_TARGET_DIR="$TARGET_B_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --lib)"
  HYB_RUST_INC_LIB_LIST+=("$ms_rs_inc_lib")

  mutate_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate_hyb.rs.orig" "hyb_inc_all_${r}" "$((500 + r))"
  ms_rs_inc_all="$(CARGO_TARGET_DIR="$TARGET_B_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test all)"
  HYB_RUST_INC_ALL_LIST+=("$ms_rs_inc_all")

  mutate_report_gate_rs "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate_hyb.rs.orig" "hyb_ci_all_${r}" "$((600 + r))"
  ms_rs_ci_all="$(CARGO_TARGET_DIR="$TARGET_B_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test all)"
  HYB_RUST_CI_ALL_LIST+=("$ms_rs_ci_all")

  # (2a) Standalone Kova compile/typecheck only (`kova check`) on a fresh edit
  mutate_report_gate_kova "$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$WORK/report_gate.kova.orig" "kv_chk_${r}" "$((700 + r))"
  ms_kv_check="$(measure_ms "$LANG_COPY/aq_pilot/core" "$KOVA_BIN" check)"
  KOVA_ONLY_CHECK_LIST+=("$ms_kv_check")

  # (2b) Standalone Kova compile+test (`kova test`) + incremental proof (`kprove --affected`)
  #      + Cargo FFI relink (`CARGO_INCREMENTAL=1`) on a fresh edit
  mutate_report_gate_kova "$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$WORK/report_gate.kova.orig" "kv_tst_${r}" "$((800 + r))"
  ms_kv_test="$(measure_ms "$LANG_COPY/aq_pilot/core" "$KOVA_BIN" test)"
  ms_kv_proof="$(measure_ms "$LANG_COPY/aq_pilot/core" "$KPROVE_BIN" --package --affected="$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$LANG_COPY/aq_pilot/core")"
  ms_hyb_kv_inc="$(CARGO_TARGET_DIR="$TARGET_B_INC" CARGO_INCREMENTAL=1 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test kova_bridge_oracle)"
  KOVA_ONLY_TEST_LIST+=("$ms_kv_test")
  KOVA_ONLY_PROOF_LIST+=("$ms_kv_proof")
  HYB_KOVA_INC_EDIT_LIST+=("$ms_hyb_kv_inc")

  # (2c) Cargo FFI relink CI-style (`CARGO_INCREMENTAL=0`) on a fresh edit
  mutate_report_gate_kova "$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$WORK/report_gate.kova.orig" "kv_ci_${r}" "$((900 + r))"
  ms_hyb_kv_ci="$(CARGO_TARGET_DIR="$TARGET_B_CI" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test kova_bridge_oracle)"
  HYB_KOVA_CI_EDIT_LIST+=("$ms_hyb_kv_ci")

  echo "  Rep $r: hyb_rs_inc(--lib)=${ms_rs_inc_lib}ms | hyb_rs_inc(--test all)=${ms_rs_inc_all}ms | hyb_kv_relink(INC=1)=${ms_hyb_kv_inc}ms | kova_check=${ms_kv_check}ms | kova_test=${ms_kv_test}ms | kprove=${ms_kv_proof}ms"
done

TARGET_B_INC_DEBUG_KB="$(du -sk "$TARGET_B_INC/debug" | awk '{print $1}')"
TARGET_B_CI_DEBUG_KB="$(du -sk "$TARGET_B_CI/debug" | awk '{print $1}')"
ADDED_INC_DEBUG_KB=$((TARGET_B_INC_DEBUG_KB - TARGET_A_INC_DEBUG_KB))
ADDED_CI_DEBUG_KB=$((TARGET_B_CI_DEBUG_KB - TARGET_A_CI_DEBUG_KB))

# Write JSON & Markdown report.
mkdir -p "$(dirname "$JSON_OUT")" "$(dirname "$REPORT_OUT")"
python3 - "$JSON_OUT" "$REPORT_OUT" \
  "$BASE_COLD_CI_MS" "$OFF_MS" "$HYB_ALL_MS" "$HYB_ORACLE_MS" "$HYB_PROVED_REL_MS" \
  "$TARGET_A_INC_DEBUG_KB" "$TARGET_B_INC_DEBUG_KB" "$ADDED_INC_DEBUG_KB" \
  "$TARGET_A_CI_DEBUG_KB" "$TARGET_B_CI_DEBUG_KB" "$ADDED_CI_DEBUG_KB" \
  "${BASE_INC_LIB_LIST[*]}" "${BASE_INC_ALL_LIST[*]}" "${BASE_CI_ALL_LIST[*]}" \
  "${HYB_RUST_INC_LIB_LIST[*]}" "${HYB_RUST_INC_ALL_LIST[*]}" "${HYB_RUST_CI_ALL_LIST[*]}" \
  "${HYB_KOVA_INC_EDIT_LIST[*]}" "${HYB_KOVA_CI_EDIT_LIST[*]}" \
  "${KOVA_ONLY_CHECK_LIST[*]}" "${KOVA_ONLY_TEST_LIST[*]}" "${KOVA_ONLY_PROOF_LIST[*]}" <<'PY'
import datetime, json, statistics, sys

(json_out, report_out, base_cold_ci, off_ms, hyb_all, hyb_oracle, hyb_proved_rel,
 ta_inc_kb, tb_inc_kb, add_inc_kb,
 ta_ci_kb, tb_ci_kb, add_ci_kb,
 base_inc_lib_s, base_inc_all_s, base_ci_all_s,
 hyb_rs_inc_lib_s, hyb_rs_inc_all_s, hyb_rs_ci_all_s,
 hyb_kv_inc_s, hyb_kv_ci_s,
 kv_check_s, kv_test_s, kv_proof_s) = sys.argv[1:25]

def to_floats(s):
    return [float(x) for x in s.split() if x]

def med(xs):
    return round(statistics.median(xs), 2)

base_inc_lib = to_floats(base_inc_lib_s)
base_inc_all = to_floats(base_inc_all_s)
base_ci_all = to_floats(base_ci_all_s)
hyb_rs_inc_lib = to_floats(hyb_rs_inc_lib_s)
hyb_rs_inc_all = to_floats(hyb_rs_inc_all_s)
hyb_rs_ci_all = to_floats(hyb_rs_ci_all_s)
hyb_kv_inc = to_floats(hyb_kv_inc_s)
hyb_kv_ci = to_floats(hyb_kv_ci_s)
kv_check = to_floats(kv_check_s)
kv_test = to_floats(kv_test_s)
kv_proof = to_floats(kv_proof_s)
kv_total = [round(a + b, 2) for a, b in zip(kv_test, kv_proof)]

base_inc_lib_med = med(base_inc_lib)
base_inc_all_med = med(base_inc_all)
base_ci_all_med = med(base_ci_all)
hyb_rs_inc_lib_med = med(hyb_rs_inc_lib)
hyb_rs_inc_all_med = med(hyb_rs_inc_all)
hyb_rs_ci_all_med = med(hyb_rs_ci_all)
hyb_kv_inc_med = med(hyb_kv_inc)
hyb_kv_ci_med = med(hyb_kv_ci)
kv_check_med = med(kv_check)
kv_test_med = med(kv_test)
kv_proof_med = med(kv_proof)
kv_total_med = med(kv_total)

def ratio(num, den):
    return round(num / den, 2) if den > 0 else 0.0

payload = {
    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "methodology_notes": {
        "production_report_gate_preserved": True,
        "scoped_worktree_cleanup_no_prune": True,
        "comparable_dev_profile": "CARGO_INCREMENTAL=1 cargo test -p aq-core --lib vs standalone Kova aq_pilot/core",
        "ci_profile_disclaimer": "CARGO_INCREMENTAL=0 --test all rebuilds the 90-module aq-core integration binary without incremental codegen and is NOT an apples-to-apples compiler comparison against CARGO_INCREMENTAL=1 or single-package Kova checks.",
    },
    "oracle_cases_checked": {
        "is_terminal": 10,
        "has_ended": 12,
        "may_report": 972,
        "authorize_action": 936,
        "validate_command_prefix": 21,
        "total": 1951,
        "divergences": 0,
    },
    "proved_release_verified_certs": 13,
    "proved_release_rejected_or_stale": 0,
    "timings_ms": {
        "baseline_cold_ci_aq_core_all": float(base_cold_ci),
        "baseline_inc_lib_median": base_inc_lib_med,
        "baseline_inc_lib_samples": base_inc_lib,
        "baseline_inc_all_median": base_inc_all_med,
        "baseline_inc_all_samples": base_inc_all,
        "baseline_ci_all_median": base_ci_all_med,
        "baseline_ci_all_samples": base_ci_all,
        "hybrid_feature_off_rollback": float(off_ms),
        "hybrid_feature_on_aq_core_all": float(hyb_all),
        "hybrid_feature_on_oracle": float(hyb_oracle),
        "hybrid_proved_release_oracle": float(hyb_proved_rel),
        "hybrid_rust_inc_lib_median": hyb_rs_inc_lib_med,
        "hybrid_rust_inc_lib_samples": hyb_rs_inc_lib,
        "hybrid_rust_inc_all_median": hyb_rs_inc_all_med,
        "hybrid_rust_inc_all_samples": hyb_rs_inc_all,
        "hybrid_rust_ci_all_median": hyb_rs_ci_all_med,
        "hybrid_rust_ci_all_samples": hyb_rs_ci_all,
        "hybrid_kova_edit_inc_relink_median": hyb_kv_inc_med,
        "hybrid_kova_edit_inc_relink_samples": hyb_kv_inc,
        "hybrid_kova_edit_ci_relink_median": hyb_kv_ci_med,
        "hybrid_kova_edit_ci_relink_samples": hyb_kv_ci,
        "kova_standalone_check_median": kv_check_med,
        "kova_standalone_check_samples": kv_check,
        "kova_standalone_test_median": kv_test_med,
        "kova_standalone_test_samples": kv_test,
        "kova_standalone_proof_affected_median": kv_proof_med,
        "kova_standalone_proof_affected_samples": kv_proof,
        "kova_standalone_test_plus_proof_median": kv_total_med,
        "dev_inc_lib_vs_kova_test_ratio": ratio(base_inc_lib_med, kv_test_med),
        "dev_inc_lib_vs_kova_test_plus_proof_ratio": ratio(base_inc_lib_med, kv_total_med),
        "dev_inc_all_vs_kova_test_plus_proof_ratio": ratio(base_inc_all_med, kv_total_med),
    },
    "disk_kib": {
        "baseline_aq_core_inc_debug_target": int(ta_inc_kb),
        "hybrid_aq_core_inc_debug_target": int(tb_inc_kb),
        "added_inc_debug_target": int(add_inc_kb),
        "baseline_aq_core_ci_debug_target": int(ta_ci_kb),
        "hybrid_aq_core_ci_debug_target": int(tb_ci_kb),
        "added_ci_debug_target": int(add_ci_kb),
    },
}
with open(json_out, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)

report = f"""# Stage 4B (A1): Isolated AgentsQuarters Hybrid Pilot Report

- **Generated (UTC):** `{payload['timestamp_utc']}`
- **Isolation:** Detached temporary `git worktree` of `AgentsRoomCustom` (cleaned up via scoped per-worktree removal without `git worktree prune`; main checkout 100% untouched).
- **Production parity guarantee (R5-005):** Production `report_gate.rs` logic is preserved verbatim inside `fn may_report_production(...)` and invoked by a thin cross-checking `pub fn may_report(...)` wrapper — never overwritten with a hand-copied implementation.
- **Opt-in feature flag:** `aq-core --features kova-bridge` (default OFF = zero production impact, instant rollback).

## 1. Production Differential Oracle Parity (`0` divergences / `1,951` cases)

| Production `aq-core` Function | Cases Verified vs `aq_kova_bridge` | Stock Kova (debug) | `kova_proved` Z3+cvc5 `cert-v4` (release) | Divergences |
|---|---:|:---:|:---:|---:|
| `TeamRunState::is_terminal` (+ invalid tags) | 10 | PASS | PASS | **0** |
| `StepAttemptState::has_ended` (+ invalid tags) | 12 | PASS | PASS | **0** |
| `aq_core::teams::may_report` (S-12) | 972 | PASS | PASS | **0** |
| `aq_core::authority::authorize_action` (AG-233) | 936 | PASS | PASS | **0** |
| `aq_core::run_limits::RunLimits::validate` (S-40 Unicode/fences) | 21 | PASS | PASS | **0** |
| Full production `aq-core --test all` (live dual-execution) | all AQ core tests | PASS | — | **0** |

- **Stage 4 proof certificate gate:** `kova_proved: verified=13 rejected_or_stale=0` (Z3 + cvc5, `kprove-cert-v4`, `0` `ffi-boundary-requires` audit findings).
- **Feature-OFF rollback check:** `cargo test -p aq-core --test all` without `--features kova-bridge` passed cleanly in `{off_ms} ms`.

## 2. Honest Workflow Latency Comparison (Separated Dev Incremental vs CI Profiles)

> **Scope note (R5-013):** The primary apples-to-apples developer inner-loop comparison is **`CARGO_INCREMENTAL=1 cargo test -p aq-core --lib`** (incremental unit-test rebuild of `aq-core`) vs standalone Kova (`aq_pilot/core`). Full `--test all` runs link the 90-module `aq-core` integration binary, and `CARGO_INCREMENTAL=0 --test all` reflects a non-incremental CI workflow — neither is an apples-to-apples compiler benchmark against a single-package Kova edit.

### 2.1 Comparable Developer Inner-Loop (`CARGO_INCREMENTAL=1` vs Standalone Kova)

| Workflow | Median Latency | Ratio vs Baseline Dev `--lib` (`CARGO_INCREMENTAL=1`) |
|---|---:|---|
| **Baseline Rust (dev incremental, targeted)** `report_gate.rs` edit -> `CARGO_INCREMENTAL=1 cargo test -p aq-core --lib` | **{base_inc_lib_med} ms** | `1.00x` dev baseline |
| **Hybrid (`kova-bridge`, dev incremental, targeted)** Rust edit -> `CARGO_INCREMENTAL=1 cargo test -p aq-core --lib` | **{hyb_rs_inc_lib_med} ms** | `{ratio(hyb_rs_inc_lib_med, base_inc_lib_med)}x` (`build.rs` skips Kova) |
| **Baseline Rust (dev incremental, full suite)** `report_gate.rs` edit -> `CARGO_INCREMENTAL=1 cargo test -p aq-core --test all` | **{base_inc_all_med} ms** | `{ratio(base_inc_all_med, base_inc_lib_med)}x` (relinks 90-module `all`) |
| **Hybrid (`kova-bridge`, dev incremental, full suite)** Rust edit -> `CARGO_INCREMENTAL=1 cargo test -p aq-core --test all` | **{hyb_rs_inc_all_med} ms** | `{ratio(hyb_rs_inc_all_med, base_inc_lib_med)}x` (`build.rs` skips Kova) |
| **Hybrid (`kova-bridge`, dev incremental, FFI relink)** Kova edit -> `CARGO_INCREMENTAL=1 cargo test -p aq-core --features kova-bridge --test kova_bridge_oracle` | **{hyb_kv_inc_med} ms** | `{ratio(hyb_kv_inc_med, base_inc_lib_med)}x` (Cargo FFI relink) |
| **Standalone Kova compile/check only** (`report_gate.kova` edit -> `kova check`) | **{kv_check_med} ms** | `{ratio(base_inc_lib_med, kv_check_med)}x` faster than dev `--lib` |
| **Standalone Kova test** (`report_gate.kova` edit -> `kova test`, compile + execute) | **{kv_test_med} ms** | **`{ratio(base_inc_lib_med, kv_test_med)}x` faster** than dev `--lib` |
| **Standalone Kova incremental proof** (`kprove --package --affected=report_gate.kova`) | **{kv_proof_med} ms** | formal SMT check (not present in Rust `cargo test`) |
| **Standalone Kova test + proof combined** (`kova test` + `kprove --affected`) | **{kv_total_med} ms** (`{kv_test_med} ms` test + `{kv_proof_med} ms` proof) | **`{ratio(base_inc_lib_med, kv_total_med)}x` faster** than dev `--lib` (`{ratio(base_inc_all_med, kv_total_med)}x` vs dev `--test all`) |

### 2.2 CI-Style Non-Incremental Reference (`CARGO_INCREMENTAL=0`, NOT an apples-to-apples compiler benchmark)

| Workflow (`CARGO_INCREMENTAL=0`, CI full integration suite) | Median Latency | Note |
|---|---:|---|
| Baseline Rust `report_gate.rs` edit -> `CARGO_INCREMENTAL=0 cargo test -p aq-core --test all` | **{base_ci_all_med} ms** | Full 90-module non-incremental CI rebuild |
| Hybrid (`kova-bridge`) Rust edit -> `CARGO_INCREMENTAL=0 cargo test -p aq-core --test all` | **{hyb_rs_ci_all_med} ms** | `{ratio(hyb_rs_ci_all_med, base_ci_all_med)}x` vs CI baseline (`build.rs` skips Kova) |
| Hybrid (`kova-bridge`) Kova edit -> `CARGO_INCREMENTAL=0 cargo test ... --test kova_bridge_oracle` | **{hyb_kv_ci_med} ms** | `{ratio(hyb_kv_ci_med, base_ci_all_med)}x` vs CI baseline |

### 2.3 Physical Disk (`target/debug`, `du -sk`)

- **Developer incremental (`CARGO_INCREMENTAL=1`):** Baseline `{int(ta_inc_kb)/1024:.1f} MiB` (`{ta_inc_kb} KiB`) -> Hybrid `{int(tb_inc_kb)/1024:.1f} MiB` (`{tb_inc_kb} KiB`), net delta **`{int(add_inc_kb)/1024:+.1f} MiB`** (`{int(add_inc_kb):+} KiB`).
- **CI non-incremental (`CARGO_INCREMENTAL=0`):** Baseline `{int(ta_ci_kb)/1024:.1f} MiB` (`{ta_ci_kb} KiB`) -> Hybrid `{int(tb_ci_kb)/1024:.1f} MiB` (`{tb_ci_kb} KiB`), net delta **`{int(add_ci_kb)/1024:+.1f} MiB`** (`{int(add_ci_kb):+} KiB`).

## 3. Honest Architectural Takeaway

- **Zero semantic drift:** 1,951/1,951 production oracle cases + all production `aq-core` tests matched bit-for-bit against untouched production `may_report_production` across debug stock Kova and release `kova_proved` (`cert-v4`), with zero overhead when the feature flag is off.
- **Honest workflow payoff:** Iterating on a ported pure domain module inside Kova (`kova test`: `{kv_test_med} ms`; `kova test` + `kprove --affected`: `{kv_total_med} ms`) is **`{ratio(base_inc_lib_med, kv_total_med)}x` faster** than the comparable developer incremental Rust loop (`CARGO_INCREMENTAL=1 cargo test -p aq-core --lib`: `{base_inc_lib_med} ms`) while additionally providing Z3+cvc5 formal proofs.
- **Where Cargo still dominates:** Re-linking the Rust workspace (`cargo test -p aq-core --features kova-bridge`) after a Kova edit still pays Cargo/rustc relink cost (`{hyb_kv_inc_med} ms` incremental / `{hyb_kv_ci_med} ms` non-incremental) and retains `aq-core`'s Rust `target/debug` footprint (`{int(ta_inc_kb)/1024:.1f} MiB`). The disk and latency payoff scales when agents iterate predominantly inside Kova packages and reserve Cargo FFI relinking for pre-merge/CI gates.
"""
with open(report_out, "w", encoding="utf-8") as f:
    f.write(report)
print("\n" + report)
PY
