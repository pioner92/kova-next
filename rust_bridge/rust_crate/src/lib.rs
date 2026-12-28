//! Safe Rust bindings over the Z3+cvc5-proved Kova `aq_bridge` C-ABI static library.

use std::ffi::c_char;

pub const EXPECTED_ABI_VERSION: u32 = 2;

mod ffi {
    use std::ffi::c_char;

    extern "C" {
        pub fn aq_bridge_abi_version() -> u32;
        pub fn aq_bridge_team_run_is_terminal(state_tag: u8) -> bool;
        pub fn aq_bridge_step_attempt_has_ended(state_tag: u8) -> bool;

        pub fn aq_bridge_may_report(
            state_tag: u8,
            superseded: bool,
            queued: bool,
            has_assigned: bool,
            assigned: *const c_char,
            assigned_len: usize,
            has_active: bool,
            active: *const c_char,
            active_len: usize,
            caller: *const c_char,
            caller_len: usize,
        ) -> bool;

        pub fn aq_bridge_authorize_action(
            kind_tag: u8,
            has_actor_project: bool,
            actor_project: *const c_char,
            actor_project_len: usize,
            archived: bool,
            action_tag: u8,
            has_target_project: bool,
            target_project: *const c_char,
            target_project_len: usize,
        ) -> u8;

        pub fn aq_bridge_validate_command_prefix(cmd: *const u8, cmd_len: usize) -> bool;

        pub fn aq_bridge_budget_reached(units: u64, partial: bool, budget_cents: u32) -> bool;

        pub fn aq_bridge_shown_cents(units: u64, partial: bool) -> u64;

        pub fn aq_bridge_dot_u32_simd(
            a: *const u32,
            a_len: usize,
            b: *const u32,
            b_len: usize,
        ) -> u64;
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TeamRunState {
    Running = 0,
    AwaitingInput = 1,
    AwaitingFinalization = 2,
    Blocked = 3,
    Completed = 4,
    Cancelled = 5,
    UnknownAfterRestart = 6,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StepAttemptState {
    Entering = 0,
    Running = 1,
    Checking = 2,
    Waiting = 3,
    Completed = 4,
    Skipped = 5,
    Failed = 6,
    CancelledNotDelivered = 7,
    UnknownAfterRestart = 8,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AgentKind {
    PersonalAssistant = 0,
    ProjectOrchestrator = 1,
    Worker = 2,
    Ephemeral = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AgentAction {
    DelegateTask = 0,
    SpawnWorker = 1,
    SetUpAgents = 2,
    DeleteTeam = 3,
    ChangeSettings = 4,
    KeepColumns = 5,
    ReviewLessons = 6,
    GuideUser = 7,
    RecoverAgent = 8,
    EndWorkerSession = 9,
    RelayQuestion = 10,
    CrossProjectRead = 11,
    ReadProjectSummary = 12,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AuthDenyReason {
    Allowed,
    Archived,
    CrossProjectDenied,
    NeedsProject,
    InsufficientKind,
    InvalidTag,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RunSpend {
    pub units: u64,
    pub partial: bool,
}

pub fn abi_version() -> u32 {
    unsafe { ffi::aq_bridge_abi_version() }
}

/// Calls the Z3+cvc5-proved `TeamRunState::is_terminal` classifier in Kova.
pub fn team_run_is_terminal(state: TeamRunState) -> bool {
    unsafe { ffi::aq_bridge_team_run_is_terminal(state as u8) }
}

/// Calls the Z3+cvc5-proved `StepAttemptState::has_ended` classifier in Kova.
pub fn step_attempt_has_ended(state: StepAttemptState) -> bool {
    unsafe { ffi::aq_bridge_step_attempt_has_ended(state as u8) }
}

pub fn raw_team_run_is_terminal_tag(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_team_run_is_terminal(state_tag) }
}

pub fn raw_step_attempt_has_ended_tag(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_step_attempt_has_ended(state_tag) }
}

/// Calls the Z3+cvc5-proved S-12 report gate in Kova (zero copy, zero allocation).
pub fn may_report(
    state: StepAttemptState,
    superseded: bool,
    queued: bool,
    assigned: Option<&str>,
    active: Option<&str>,
    caller: &str,
) -> bool {
    let (has_assigned, assigned_s) = match assigned {
        Some(s) => (true, s),
        None => (false, ""),
    };
    let (has_active, active_s) = match active {
        Some(s) => (true, s),
        None => (false, ""),
    };
    unsafe {
        ffi::aq_bridge_may_report(
            state as u8,
            superseded,
            queued,
            has_assigned,
            assigned_s.as_ptr().cast::<c_char>(),
            assigned_s.len(),
            has_active,
            active_s.as_ptr().cast::<c_char>(),
            active_s.len(),
            caller.as_ptr().cast::<c_char>(),
            caller.len(),
        )
    }
}

/// Calls the Z3+cvc5-proved AG-233 / AG-245 / K-8 authorization matrix in Kova.
pub fn authorize_action(
    kind: AgentKind,
    actor_project: Option<&str>,
    archived: bool,
    action: AgentAction,
    target_project: Option<&str>,
) -> AuthDenyReason {
    let (has_actor, actor_s) = match actor_project {
        Some(s) => (true, s),
        None => (false, ""),
    };
    let (has_target, target_s) = match target_project {
        Some(s) => (true, s),
        None => (false, ""),
    };
    let code = unsafe {
        ffi::aq_bridge_authorize_action(
            kind as u8,
            has_actor,
            actor_s.as_ptr().cast::<c_char>(),
            actor_s.len(),
            archived,
            action as u8,
            has_target,
            target_s.as_ptr().cast::<c_char>(),
            target_s.len(),
        )
    };
    match code {
        0 => AuthDenyReason::Allowed,
        1 => AuthDenyReason::Archived,
        2 => AuthDenyReason::CrossProjectDenied,
        3 => AuthDenyReason::NeedsProject,
        4 => AuthDenyReason::InsufficientKind,
        _ => AuthDenyReason::InvalidTag,
    }
}

/// Calls the Z3+cvc5-proved S-40 Unicode command prefix validator in Kova.
pub fn validate_command_prefix(cmd: &str) -> bool {
    let bytes = cmd.as_bytes();
    unsafe { ffi::aq_bridge_validate_command_prefix(bytes.as_ptr(), bytes.len()) }
}

/// Calls the Z3+cvc5-proved US-75 budget threshold check in Kova.
pub fn budget_reached(spend: RunSpend, budget_cents: u32) -> bool {
    unsafe { ffi::aq_bridge_budget_reached(spend.units, spend.partial, budget_cents) }
}

/// Calls the Z3+cvc5-proved US-75 cent rounding helper in Kova.
pub fn shown_cents(spend: RunSpend) -> u64 {
    unsafe { ffi::aq_bridge_shown_cents(spend.units, spend.partial) }
}

/// Calls the Z3+cvc5-proved M3 Max 4-way NEON `u32x4` dot product in Kova.
pub fn dot_u32_simd(a: &[u32], b: &[u32]) -> u64 {
    unsafe { ffi::aq_bridge_dot_u32_simd(a.as_ptr(), a.len(), b.as_ptr(), b.len()) }
}

/// Raw adversarial test entry points exposing invalid `u8` tags cleanly to integration tests.
pub fn raw_may_report_tag(state_tag: u8, caller: &str) -> bool {
    unsafe {
        ffi::aq_bridge_may_report(
            state_tag,
            false,
            false,
            true,
            caller.as_ptr().cast::<c_char>(),
            caller.len(),
            true,
            caller.as_ptr().cast::<c_char>(),
            caller.len(),
            caller.as_ptr().cast::<c_char>(),
            caller.len(),
        )
    }
}

pub fn raw_authorize_tags(kind_tag: u8, action_tag: u8) -> u8 {
    let empty = "";
    unsafe {
        ffi::aq_bridge_authorize_action(
            kind_tag,
            false,
            empty.as_ptr().cast::<c_char>(),
            0,
            false,
            action_tag,
            false,
            empty.as_ptr().cast::<c_char>(),
            0,
        )
    }
}
