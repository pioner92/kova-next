//! Safe Rust bindings over the Z3+cvc5-proved Kova `aq_bridge` C-ABI static library.

use std::ffi::c_char;

pub const EXPECTED_ABI_VERSION: u32 = 3;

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

        pub fn aq_bridge_looks_like_secret(text: *const u8, text_len: usize) -> u8;
        pub fn aq_bridge_validate_secret_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_permission_strictest(a_tag: u8, b_tag: u8) -> u8;
        pub fn aq_bridge_resolve_workspace_access(
            mode_tag: u8,
            can_edit: bool,
            has_limits: bool,
            limits_allow_edits: bool,
        ) -> u8;
        pub fn aq_bridge_allows_writing_commands(access_tag: u8) -> bool;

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

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SecretShape {
    PrivateKey = 1,
    ServiceKey = 2,
    AddressPassword = 3,
    CardNumber = 4,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PermissionMode {
    AcceptEdits = 0,
    Autonomous = 1,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WorkspaceAccess {
    Full,
    Edit,
    Review,
    ReadOnly,
    Limited { allow_edits: bool },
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

/// Calls the Z3+cvc5-proved LB-105 zero-allocation secret-shape detector in Kova.
pub fn looks_like_secret(text: &str) -> Option<SecretShape> {
    let bytes = text.as_bytes();
    let code = unsafe { ffi::aq_bridge_looks_like_secret(bytes.as_ptr(), bytes.len()) };
    match code {
        1 => Some(SecretShape::PrivateKey),
        2 => Some(SecretShape::ServiceKey),
        3 => Some(SecretShape::AddressPassword),
        4 => Some(SecretShape::CardNumber),
        _ => None,
    }
}

/// Calls the Z3+cvc5-proved CM-73 secret-name validator in Kova.
pub fn validate_secret_name(name: &str) -> bool {
    let bytes = name.as_bytes();
    unsafe { ffi::aq_bridge_validate_secret_name(bytes.as_ptr(), bytes.len()) }
}

/// Calls the Z3+cvc5-proved S-12/S-23/S-24 strictest permission mode resolver in Kova.
pub fn permission_strictest(a: PermissionMode, b: PermissionMode) -> PermissionMode {
    let code = unsafe { ffi::aq_bridge_permission_strictest(a as u8, b as u8) };
    match code {
        1 => PermissionMode::Autonomous,
        _ => PermissionMode::AcceptEdits,
    }
}

/// Calls the Z3+cvc5-proved workspace-access resolver in Kova.
pub fn resolve_workspace_access(
    mode: PermissionMode,
    can_edit: bool,
    has_limits: bool,
    limits_allow_edits: bool,
) -> WorkspaceAccess {
    let code = unsafe {
        ffi::aq_bridge_resolve_workspace_access(
            mode as u8,
            can_edit,
            has_limits,
            limits_allow_edits,
        )
    };
    match code {
        0 => WorkspaceAccess::Full,
        1 => WorkspaceAccess::Edit,
        2 => WorkspaceAccess::Review,
        4 => WorkspaceAccess::Limited { allow_edits: false },
        5 => WorkspaceAccess::Limited { allow_edits: true },
        _ => WorkspaceAccess::ReadOnly,
    }
}

/// Calls the Z3+cvc5-proved `WorkspaceAccess::allows_writing_commands` predicate in Kova.
pub fn allows_writing_commands(access: WorkspaceAccess) -> bool {
    let tag: u8 = match access {
        WorkspaceAccess::Full => 0,
        WorkspaceAccess::Edit => 1,
        WorkspaceAccess::Review => 2,
        WorkspaceAccess::ReadOnly => 3,
        WorkspaceAccess::Limited { allow_edits: false } => 4,
        WorkspaceAccess::Limited { allow_edits: true } => 5,
    };
    unsafe { ffi::aq_bridge_allows_writing_commands(tag) }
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
