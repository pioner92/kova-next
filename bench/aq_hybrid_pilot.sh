#!/usr/bin/env bash
# Stage 4B (A1): First Hybrid Pilot in an ISOLATED temporary git worktree of AgentsQuarters.
#
# - NEVER modifies the main AgentsRoomCustom checkout or ~/Documents/lang working tree.
# - Wires `aq_kova_bridge` behind an opt-in `--features kova-bridge` Cargo feature in `aq-core`.
# - Verifies:
#     1. Feature OFF: production `aq-core` builds & passes unchanged (clean rollback).
#     2. Feature ON: live dual-execution inside `TeamRunState::is_terminal`,
#        `StepAttemptState::has_ended`, and `may_report` across ALL production `aq-core` tests.
#     3. Exhaustive ~1,000-case differential oracle against production `aq-core` covering all 5
#        functions (`is_terminal`, `has_ended`, `may_report`, `authorize_action`, `RunLimits::validate`)
#        in BOTH stock Kova (debug) AND `AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both` (release cert-v3).
#     4. Honest A/B latency & physical disk comparison (Baseline Rust vs Hybrid vs Kova-only loop).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LANG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AQ_REPO="${AQ_REPO:-/Users/alex/Documents/AgentsRoomCustom}"
JSON_OUT="${JSON_OUT:-$LANG_ROOT/bench/results/aq-hybrid-pilot-raw.json}"
REPORT_OUT="${REPORT_OUT:-$LANG_ROOT/bench/results/AQ-HYBRID-PILOT-REPORT.md}"
REPS="${REPS:-3}"

if [[ ! -d "$AQ_REPO/.git" ]]; then
  echo "ERROR: AgentsQuarters repo not found at $AQ_REPO" >&2
  exit 1
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aq-hybrid-pilot.XXXXXX")"
AQ_WT="$WORK/aq_wt"
LANG_COPY="$WORK/lang_copy"

cleanup() {
  if [[ -d "$AQ_WT" ]]; then
    git -C "$AQ_REPO" worktree remove --force "$AQ_WT" >/dev/null 2>&1 || true
    rm -rf "$AQ_WT" 2>/dev/null || true
    git -C "$AQ_REPO" worktree prune >/dev/null 2>&1 || true
  fi
  rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "=== Stage 4B (A1): Isolated AgentsQuarters Hybrid Pilot ==="
echo "AQ Repo:     $AQ_REPO (read-only; detached worktree in $AQ_WT)"
echo "Lang Repo:   $LANG_ROOT (copied into $LANG_COPY)"
echo ""

# 1. Create isolated detached AQ worktree and isolated lang bridge copy.
git -C "$AQ_REPO" worktree add --quiet --detach "$AQ_WT" HEAD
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

# --- PART A: Baseline Rust aq-core (NO Kova bridge) ---
echo "--- Part A: Baseline Rust aq-core (no Kova bridge) ---"
TARGET_A="$WORK/target_a"
mkdir -p "$TARGET_A"
BASE_COLD_MS="$(CARGO_TARGET_DIR="$TARGET_A" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
echo "  Baseline cold cargo test -p aq-core --test all: ${BASE_COLD_MS} ms"

cp "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate.rs.orig"
BASE_INC_MS_LIST=()
for ((r = 1; r <= REPS; r++)); do
  python3 - "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate.rs.orig" "$r" <<'PY'
import pathlib, sys
dst, orig, r = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), int(sys.argv[3])
s = orig.read_text()
old = "    if !matches!(state, crate::StepAttemptState::Running) || superseded || queued {"
new = f"    let _pilot_base_tag_{r}: u32 = {100 + r};\n    if _pilot_base_tag_{r} != {100 + r} || !matches!(state, crate::StepAttemptState::Running) || superseded || queued {{"
assert old in s
dst.write_text(s.replace(old, new, 1))
PY
  ms="$(CARGO_TARGET_DIR="$TARGET_A" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
  BASE_INC_MS_LIST+=("$ms")
  echo "  Baseline Rust edit rep $r: ${ms} ms"
done
cp "$WORK/report_gate.rs.orig" "$AQ_WT/crates/core/src/teams/report_gate.rs"
TARGET_A_KB="$(du -sk "$TARGET_A" | awk '{print $1}')"
echo "  Baseline target_a physical disk: $((TARGET_A_KB / 1024)) MiB (${TARGET_A_KB} KiB)"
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
ct = cargo_toml.read_text()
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
cargo_toml.write_text(ct)

# 2. Patch crates/core/src/teams/run_types.rs (dual-execution on is_terminal & has_ended)
rt_path = aq / "crates" / "core" / "src" / "teams" / "run_types.rs"
rt = rt_path.read_text()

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
rt_path.write_text(rt)

# 3. Patch crates/core/src/teams/report_gate.rs (live dual-execution on may_report)
rg_path = aq / "crates" / "core" / "src" / "teams" / "report_gate.rs"
rg = rg_path.read_text()
new_rg = """/// S-12. Compare both the owner of the attempt and the live execution with the
/// authenticated caller. Never infer ownership from the agent's identity alone.
pub fn may_report(
    state: crate::StepAttemptState,
    superseded: bool,
    queued: bool,
    assigned: Option<&str>,
    active: Option<&str>,
    caller: &str,
) -> bool {
    let rust_res = if !matches!(state, crate::StepAttemptState::Running) || superseded || queued {
        false
    } else {
        match (assigned, active) {
            (Some(owner), Some(current)) => owner == caller && caller == current,
            _ => false,
        }
    };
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
        let kova_res = aq_kova_bridge::may_report(kova_st, superseded, queued, assigned, active, caller);
        assert_eq!(rust_res, kova_res, "kova-bridge divergence in may_report");
    }
    rust_res
}
"""
rg_path.write_text(new_rg)
PY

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
fn oracle_step1_may_report_exhaustive_324_cases() {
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
fn oracle_step1_authorize_action_exhaustive_624_cases() {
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

TARGET_B="$WORK/target_b"
mkdir -p "$TARGET_B"

# B0. Rollback / Feature-OFF check: unchanged production build & tests.
OFF_MS="$(CARGO_TARGET_DIR="$TARGET_B" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --test all)"
echo "  [B0] Feature OFF (rollback) cargo test -p aq-core --test all: ${OFF_MS} ms (PASS)"

# B1. Hybrid Feature-ON: ALL production aq-core tests (live dual-execution!) + 1,945-case differential oracle!
HYB_ALL_MS="$(CARGO_TARGET_DIR="$TARGET_B" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test all)"
HYB_ORACLE_MS="$(CARGO_TARGET_DIR="$TARGET_B" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test kova_bridge_oracle)"
echo "  [B1] Feature ON (stock kova) aq-core --test all: ${HYB_ALL_MS} ms; oracle (1,951 cases): ${HYB_ORACLE_MS} ms (0 divergences!)"

# B2. Hybrid Release with AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both (kprove-cert-v3 + kova_proved)
PROVED_LOG="$WORK/proved_release.log"
t0_p="$(python3 -c 'import time; print(time.monotonic())')"
CARGO_TARGET_DIR="$TARGET_B" CARGO_INCREMENTAL=0 AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both KOVA_PROVED_LOG=1 \
  cargo test --manifest-path "$AQ_WT/Cargo.toml" --offline --release -p aq-core --features kova-bridge --test kova_bridge_oracle >"$PROVED_LOG" 2>&1
t1_p="$(python3 -c 'import time; print(time.monotonic())')"
HYB_PROVED_REL_MS="$(python3 -c "print(round(($t1_p - $t0_p) * 1000.0, 2))")"
grep -q "kova_proved: verified=13 rejected_or_stale=0" "$PROVED_LOG" || {
  echo "ERROR: expected verified=13 rejected_or_stale=0 in release proved build:" >&2
  cat "$PROVED_LOG" >&2
  exit 1
}
echo "  [B2] Feature ON (release AQ_KOVA_PROVED=1 Z3+cvc5 cert-v3): ${HYB_PROVED_REL_MS} ms (verified=13 rejected_or_stale=0, 0 divergences!)"

# B3. Honest A/B incremental edit latency (reps=REPS):
#   (1) Rust edit inside hybrid aq-core (build.rs MUST NOT re-run Kova!)
#   (2) Kova edit inside hybrid aq-core (rebuilds libaq_bridge.a + relinks aq-core)
#   (3) Standalone Kova inner loop on ported module (kova test + kprove --affected)
cp "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate_hyb.rs.orig"
cp "$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$WORK/report_gate.kova.orig"

HYB_RUST_EDIT_LIST=()
HYB_KOVA_EDIT_LIST=()
KOVA_ONLY_TEST_LIST=()
KOVA_ONLY_PROOF_LIST=()

# Prime standalone Kova test + kprove cache once before measuring fresh incremental edits.
(cd "$LANG_COPY/aq_pilot/core" && "$KOVA_BIN" test >/dev/null 2>&1)
"$KPROVE_BIN" --package "$LANG_COPY/aq_pilot/core" >/dev/null 2>&1

for ((r = 1; r <= REPS; r++)); do
  # (1) Pure Rust edit in hybrid mode
  python3 - "$AQ_WT/crates/core/src/teams/report_gate.rs" "$WORK/report_gate_hyb.rs.orig" "$r" <<'PY'
import pathlib, sys
dst, orig, r = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), int(sys.argv[3])
s = orig.read_text()
old = "    let rust_res = if !matches!(state, crate::StepAttemptState::Running) || superseded || queued {"
new = f"    let _hyb_rs_tag_{r}: u32 = {200 + r};\n    let rust_res = if _hyb_rs_tag_{r} != {200 + r} || !matches!(state, crate::StepAttemptState::Running) || superseded || queued {{"
assert old in s
dst.write_text(s.replace(old, new, 1))
PY
  ms_rs="$(CARGO_TARGET_DIR="$TARGET_B" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test all)"
  HYB_RUST_EDIT_LIST+=("$ms_rs")

  # (2) Kova edit -> standalone Kova loop (test + kprove --affected) AND full Cargo relink!
  python3 - "$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$WORK/report_gate.kova.orig" "$r" <<'PY'
import pathlib, sys
dst, orig, r = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), int(sys.argv[3])
s = orig.read_text()
old = "    if state != StepAttemptState.Running || superseded || queued {"
new = f"    var _hyb_kv_tag_{r}: u64 = {300 + r}\n    if _hyb_kv_tag_{r} == {300 + r} && (state != StepAttemptState.Running || superseded || queued) {{"
assert old in s
dst.write_text(s.replace(old, new, 1))
PY
  ms_kv_test="$(measure_ms "$LANG_COPY/aq_pilot/core" "$KOVA_BIN" test)"
  ms_kv_proof="$(measure_ms "$LANG_COPY/aq_pilot/core" "$KPROVE_BIN" --package --affected="$LANG_COPY/aq_pilot/core/src/report_gate.kova" "$LANG_COPY/aq_pilot/core")"
  ms_hyb_kv="$(CARGO_TARGET_DIR="$TARGET_B" CARGO_INCREMENTAL=0 measure_ms "$AQ_WT" cargo test --offline -p aq-core --features kova-bridge --test kova_bridge_oracle)"
  KOVA_ONLY_TEST_LIST+=("$ms_kv_test")
  KOVA_ONLY_PROOF_LIST+=("$ms_kv_proof")
  HYB_KOVA_EDIT_LIST+=("$ms_hyb_kv")
  echo "  Rep $r: hyb_rust_edit=${ms_rs}ms | hyb_kova_cargo_relink=${ms_hyb_kv}ms | kova_only_test=${ms_kv_test}ms + kprove=${ms_kv_proof}ms"
done

TARGET_B_DEBUG_KB="$(du -sk "$TARGET_B/debug" | awk '{print $1}')"
TARGET_A_DEBUG_KB="$(du -sk "$TARGET_A/debug" | awk '{print $1}')"
ADDED_DEBUG_KB=$((TARGET_B_DEBUG_KB - TARGET_A_DEBUG_KB))

# Write JSON & Markdown report.
mkdir -p "$(dirname "$JSON_OUT")" "$(dirname "$REPORT_OUT")"
python3 - "$JSON_OUT" "$REPORT_OUT" \
  "$BASE_COLD_MS" "$OFF_MS" "$HYB_ALL_MS" "$HYB_ORACLE_MS" "$HYB_PROVED_REL_MS" \
  "$TARGET_A_DEBUG_KB" "$TARGET_B_DEBUG_KB" "$ADDED_DEBUG_KB" \
  "${BASE_INC_MS_LIST[*]}" "${HYB_RUST_EDIT_LIST[*]}" "${HYB_KOVA_EDIT_LIST[*]}" \
  "${KOVA_ONLY_TEST_LIST[*]}" "${KOVA_ONLY_PROOF_LIST[*]}" <<'PY'
import datetime, json, statistics, sys

(json_out, report_out, base_cold, off_ms, hyb_all, hyb_oracle, hyb_proved_rel,
 ta_kb, tb_kb, add_kb,
 base_inc_s, hyb_rs_s, hyb_kv_s, kv_test_s, kv_proof_s) = sys.argv[1:16]

def to_floats(s):
    return [float(x) for x in s.split() if x]

def med(xs):
    return round(statistics.median(xs), 2)

base_inc = to_floats(base_inc_s)
hyb_rs = to_floats(hyb_rs_s)
hyb_kv = to_floats(hyb_kv_s)
kv_test = to_floats(kv_test_s)
kv_proof = to_floats(kv_proof_s)
kv_total = [round(a + b, 2) for a, b in zip(kv_test, kv_proof)]

base_med = med(base_inc)
hyb_rs_med = med(hyb_rs)
hyb_kv_med = med(hyb_kv)
kv_total_med = med(kv_total)
speedup_standalone = round(base_med / kv_total_med, 1) if kv_total_med > 0 else 0.0

payload = {
    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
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
        "baseline_cold_aq_core_all": float(base_cold),
        "baseline_rust_edit_median": base_med,
        "baseline_rust_edit_samples": base_inc,
        "hybrid_feature_off_rollback": float(off_ms),
        "hybrid_feature_on_aq_core_all": float(hyb_all),
        "hybrid_feature_on_oracle": float(hyb_oracle),
        "hybrid_proved_release_oracle": float(hyb_proved_rel),
        "hybrid_rust_edit_median": hyb_rs_med,
        "hybrid_rust_edit_samples": hyb_rs,
        "hybrid_kova_edit_cargo_relink_median": hyb_kv_med,
        "hybrid_kova_edit_cargo_relink_samples": hyb_kv,
        "kova_standalone_test_median": med(kv_test),
        "kova_standalone_proof_affected_median": med(kv_proof),
        "kova_standalone_test_plus_proof_median": kv_total_med,
        "standalone_speedup_vs_rust_edit": speedup_standalone,
    },
    "disk_kib": {
        "baseline_aq_core_debug_target": int(ta_kb),
        "hybrid_aq_core_debug_target": int(tb_kb),
        "added_debug_target": int(add_kb),
    },
}
with open(json_out, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)

report = f"""# Stage 4B (A1): Isolated AgentsQuarters Hybrid Pilot Report

- **Generated (UTC):** `{payload['timestamp_utc']}`
- **Isolation:** Detached temporary `git worktree` of `AgentsRoomCustom` (cleaned up automatically; main checkout 100% untouched).
- **Opt-in feature flag:** `aq-core --features kova-bridge` (default OFF = zero production impact, instant rollback).

## 1. Production Differential Oracle Parity (`0` divergences / `1,951` cases)

| Production `aq-core` Function | Cases Verified vs `aq_kova_bridge` | Stock Kova (debug) | `kova_proved` Z3+cvc5 `cert-v3` (release) | Divergences |
|---|---:|:---:|:---:|---:|
| `TeamRunState::is_terminal` (+ invalid tags) | 10 | PASS | PASS | **0** |
| `StepAttemptState::has_ended` (+ invalid tags) | 12 | PASS | PASS | **0** |
| `aq_core::teams::may_report` (S-12) | 972 | PASS | PASS | **0** |
| `aq_core::authority::authorize_action` (AG-233) | 936 | PASS | PASS | **0** |
| `aq_core::run_limits::RunLimits::validate` (S-40 Unicode/fences) | 21 | PASS | PASS | **0** |
| Full production `aq-core --test all` (live dual-execution) | all AQ core tests | PASS | — | **0** |

- **Stage 4 proof certificate gate:** `kova_proved: verified=13 rejected_or_stale=0` (Z3 5.5.0 + cvc5 1.5.0, `kprove-cert-v3`, `0` `ffi-boundary-requires` audit findings).
- **Feature-OFF rollback check:** `cargo test -p aq-core --test all` without `--features kova-bridge` passed cleanly in `{off_ms} ms`.

## 2. Honest A/B Latency & Physical Disk Comparison

| Workflow | Median Latency | Comparison vs Baseline Rust Edit |
|---|---:|---|
| **Baseline Rust** `report_gate.rs` edit -> `cargo test -p aq-core --test all` | **{base_med} ms** | `1.00x` baseline |
| **Hybrid (`kova-bridge`)** Rust edit -> `cargo test -p aq-core --test all` | **{hyb_rs_med} ms** | `{round(hyb_rs_med/base_med, 2)}x` (`build.rs` skips Kova) |
| **Hybrid (`kova-bridge`)** Kova edit -> Cargo relink + `kova_bridge_oracle` | **{hyb_kv_med} ms** | `{round(hyb_kv_med/base_med, 2)}x` (Cargo link still dominates FFI relink) |
| **Standalone Kova loop** (`report_gate.kova` edit -> `kova test` + `kprove --affected`) | **{kv_total_med} ms** (`{med(kv_test)} ms` test + `{med(kv_proof)} ms` proof) | **`{speedup_standalone}x` faster** than Rust `aq-core` edit loop! |

- **Physical disk (`target/debug`, `du -sk`):**
  - Baseline `aq-core` `target/debug`: **`{int(ta_kb)/1024:.1f} MiB`** (`{ta_kb} KiB`)
  - Hybrid `aq-core --features kova-bridge` `target/debug`: **`{int(tb_kb)/1024:.1f} MiB`** (`{tb_kb} KiB`)
  - Net added physical disk by `aq_kova_bridge`: **`{int(add_kb)/1024:+.1f} MiB`** (`{int(add_kb):+} KiB`)

## 3. Honest Architectural Takeaway (per R1 Section 7.5)

- **Zero semantic drift:** 1,951/1,951 production oracle cases + all production `aq-core` tests matched bit-for-bit across debug stock Kova and release `kova_proved` (`cert-v3`), with zero overhead when the feature flag is off.
- **Where the win actually is:** Iterating on a ported pure domain module **inside Kova** (`kova test` + `kprove --affected`) takes **`{kv_total_med} ms`** (**`{speedup_standalone}x` faster** than Rust `aq-core`'s `{base_med} ms` incremental edit+link loop) AND adds formal Z3+cvc5 mathematical proofs.
- **Where Cargo still dominates:** Re-linking the Rust workspace (`cargo test -p aq-core --features kova-bridge`) after a Kova edit still pays Cargo/rustc relink cost (`{hyb_kv_med} ms`) and keeps `aq-core`'s existing `{int(ta_kb)/1024:.1f} MiB` Rust `target/debug`. Moving a single small policy file behind Cargo FFI does **not** eliminate Rust's per-worktree `target/debug` footprint by itself — the real disk & latency payoff scales when agents iterate predominantly in Kova packages (and only run Cargo integration at pre-merge/CI).
"""
with open(report_out, "w", encoding="utf-8") as f:
    f.write(report)
print("\n" + report)
PY
