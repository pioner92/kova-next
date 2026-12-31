use std::hint::black_box;
use std::time::Instant;

use aq_kova_bridge::{
    abi_version, admit_automatic_trigger_launch, allows_writing_commands, authorize_action,
    budget_reached, canonicalize_decimal_lexeme, check_patch_group_transition, civil_from_days,
    compute_backoff_ms, core_tool_binding, days_from_civil, days_in_month, default_tool_permission,
    dot_u32_simd, is_about_model_ascii, is_group_allowed_with_limits, is_model_name_ascii,
    is_program_command_ascii, launch_reason, library_text_check, looks_like_secret,
    mark_falls_slices, may_report, merge_permission_preserving_lock, must_stand_first_ascii,
    parse_civil_date, permission_strictest, quota_poll_next_ms, quota_window_kind_duration_ms,
    quota_window_kind_from_minutes, raw_authorize_tags, raw_may_report_tag,
    raw_step_attempt_has_ended_tag, raw_team_run_is_terminal_tag, refuse_arranging_agent,
    reject_duplicate_json_keys, resolve_group_cascade, resolve_workspace_access,
    says_no_such_model_ascii, shown_cents, starts_a_command, step_attempt_has_ended,
    team_run_is_terminal, validate_command_prefix, validate_policy_mutation, validate_secret_name,
    weekday_from_days, work_what_differs, work_why_apart, AdmissionVerdict, AgentAction, AgentKind,
    ArrangeRefusal, AuthDenyReason, CivilDate, CoreToolBinding, FolderNeedKind, LaunchReason,
    LibraryTextKind, PatchTransitionVerdict, PermissionMode, QuotaWindowKind, RunSpend,
    SecretShape, StepAttemptState, TeamRunState, ToolGroup, ToolPermission,
    ToolPolicyDecisionSource, WorkApartReason, WorkspaceAccess, EXPECTED_ABI_VERSION,
};

fn rust_ref_dot_u32(a: &[u32], b: &[u32]) -> u64 {
    let n = a.len().min(b.len());
    let mut acc: u32 = 0;
    for i in 0..n {
        acc = acc.wrapping_add(a[i].wrapping_mul(b[i]));
    }
    acc as u64
}

#[test]
fn abi_version_matches() {
    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
}

#[test]
fn lb105_secret_shapes_and_run_limits_abi_v3() {
    assert_eq!(looks_like_secret(""), None);
    assert_eq!(looks_like_secret("ordinary sentence"), None);
    assert_eq!(
        looks_like_secret("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0B\n"),
        Some(SecretShape::PrivateKey)
    );
    assert_eq!(
        looks_like_secret("postgres://app:h7Kq2mZp9@db.shop.internal:5432/main"),
        Some(SecretShape::AddressPassword)
    );
    assert_eq!(
        looks_like_secret("Card 4111 1111 1111 1111, 12/29"),
        Some(SecretShape::CardNumber)
    );
    assert!(validate_secret_name("STRIPE_KEY"));
    assert!(validate_secret_name("  A1  "));
    assert!(!validate_secret_name("bad-name"));

    assert_eq!(
        permission_strictest(PermissionMode::Autonomous, PermissionMode::AcceptEdits),
        PermissionMode::AcceptEdits
    );
    assert_eq!(
        resolve_workspace_access(PermissionMode::Autonomous, false, true, true),
        WorkspaceAccess::Limited { allow_edits: false }
    );
    assert!(allows_writing_commands(WorkspaceAccess::Full));
    assert!(!allows_writing_commands(WorkspaceAccess::Edit));
    assert!(allows_writing_commands(WorkspaceAccess::Limited {
        allow_edits: false
    }));
}

#[test]
fn s29_tool_policy_cascade_and_catalog_abi_v4() {
    assert_eq!(
        default_tool_permission(AgentKind::Worker, ToolGroup::Teams),
        ToolPermission::Deny
    );
    assert_eq!(
        default_tool_permission(AgentKind::ProjectOrchestrator, ToolGroup::Teams),
        ToolPermission::Allow
    );
    let locked = resolve_group_cascade(
        AgentKind::Worker,
        false,
        ToolGroup::DevCommands,
        &[1, 3, 5],
        &[3, 1, 1],
    );
    assert!(!locked.allowed);
    assert!(locked.locked);
    assert_eq!(locked.permission, ToolPermission::LockedDeny);
    assert_eq!(locked.decided_by, ToolPolicyDecisionSource::Global);

    assert_eq!(
        merge_permission_preserving_lock(ToolPermission::LockedDeny, ToolPermission::Allow),
        ToolPermission::LockedDeny
    );
    assert_eq!(
        check_patch_group_transition(
            ToolPermission::LockedDeny,
            ToolPermission::LockedDeny,
            ToolPermission::Allow,
            false,
            true
        ),
        PatchTransitionVerdict::UnlockRequiresConfirmation
    );
    assert_eq!(
        check_patch_group_transition(
            ToolPermission::LockedDeny,
            ToolPermission::LockedDeny,
            ToolPermission::Allow,
            true,
            true
        ),
        PatchTransitionVerdict::Ok
    );
    assert!(!is_group_allowed_with_limits(
        false,
        true,
        true,
        ToolGroup::Browser,
        true
    ));
    assert!(validate_policy_mutation(true));
    assert!(!validate_policy_mutation(false));
    assert_eq!(
        core_tool_binding(" app_map "),
        CoreToolBinding::AlwaysOnCore
    );
    assert_eq!(
        core_tool_binding("backlog_list"),
        CoreToolBinding::Group(ToolGroup::Backlog)
    );
    assert_eq!(
        core_tool_binding("unknown_tool"),
        CoreToolBinding::Unregistered
    );
}

#[test]
fn batch3_triggers_growth_quotas_and_decimal_abi_v5() {
    assert_eq!(
        admit_automatic_trigger_launch(false, true, false, true, true, false, false, false, false),
        AdmissionVerdict::Allow
    );
    assert_eq!(
        admit_automatic_trigger_launch(false, false, true, true, true, false, false, false, false),
        AdmissionVerdict::Allow
    );
    assert_eq!(
        admit_automatic_trigger_launch(true, true, false, true, true, false, false, false, false),
        AdmissionVerdict::Superseded
    );
    assert_eq!(
        admit_automatic_trigger_launch(false, true, false, true, true, false, false, false, true),
        AdmissionVerdict::Superseded
    );

    assert_eq!(launch_reason(false, None, false, "1.1"), LaunchReason::Cold);
    assert_eq!(
        launch_reason(true, Some("1.1"), true, "1.1"),
        LaunchReason::Cold
    );
    assert_eq!(
        launch_reason(true, Some("1.1"), false, "1.1"),
        LaunchReason::Crash
    );
    assert_eq!(
        launch_reason(true, Some("1.0"), false, "1.1"),
        LaunchReason::Update
    );

    let used_flags = [1u8, 0, 1, 1];
    let used_vals = [155_000u64, 0, 31_000, 9_000];
    let comp_flags = [0u8, 1, 0, 0];
    let mut out_flags = [0u8; 4];
    let mut out_vals = [0u64; 4];
    mark_falls_slices(
        &used_flags,
        &used_vals,
        &comp_flags,
        &mut out_flags,
        &mut out_vals,
    );
    assert_eq!(out_flags, [0, 0, 0, 1]);
    assert_eq!(out_vals, [0, 0, 0, 31_000]);

    assert_eq!(
        quota_window_kind_from_minutes(300),
        QuotaWindowKind::Session5h
    );
    assert_eq!(quota_window_kind_from_minutes(1440), QuotaWindowKind::Daily);
    assert_eq!(
        quota_window_kind_from_minutes(10_080),
        QuotaWindowKind::Weekly7d
    );
    assert_eq!(
        quota_window_kind_from_minutes(40_320),
        QuotaWindowKind::Monthly
    );
    assert_eq!(
        quota_window_kind_duration_ms(QuotaWindowKind::Monthly),
        2_419_200_000
    );
    assert_eq!(compute_backoff_ms(0, None), 600_000);
    assert_eq!(compute_backoff_ms(3, None), 2_400_000);
    assert_eq!(compute_backoff_ms(100, None), 3_600_000);
    assert_eq!(compute_backoff_ms(1, Some(99_999_999)), 21_600_000);
    assert_eq!(
        quota_poll_next_ms(5_000, 0, true, None, false, false),
        5_000 + 30 * 60_000
    );
    assert_eq!(
        quota_poll_next_ms(5_000, 0, false, Some(5_001), false, false),
        5_000 + 60_000
    );

    assert_eq!(canonicalize_decimal_lexeme("0.02e2").unwrap(), "2");
    assert_eq!(canonicalize_decimal_lexeme("-0.0").unwrap(), "0");
    assert_eq!(canonicalize_decimal_lexeme("-12.3e40").unwrap(), "-1.23e41");
    assert_eq!(canonicalize_decimal_lexeme("12345e-2").unwrap(), "123.45");
    assert_eq!(canonicalize_decimal_lexeme("1e-10000").unwrap(), "1e-10000");
    assert_eq!(
        canonicalize_decimal_lexeme("12e10000").unwrap(),
        "1.2e10001"
    );
    assert_eq!(canonicalize_decimal_lexeme("10e10000").unwrap(), "1e10001");
    assert!(canonicalize_decimal_lexeme("").is_err());
    assert!(canonicalize_decimal_lexeme("01").is_err());
    assert!(canonicalize_decimal_lexeme("1e10257").is_err());
    assert!(canonicalize_decimal_lexeme("10e10256").is_err());
}

#[test]
fn batch4_calendar_workplace_limits_and_models_abi_v6() {
    assert_eq!(
        civil_from_days(0),
        Some(CivilDate {
            year: 1970,
            month: 1,
            day: 1
        })
    );
    assert_eq!(
        days_from_civil(CivilDate {
            year: 2000,
            month: 2,
            day: 29
        }),
        Some(11_016)
    );
    assert_eq!(days_in_month(2024, 2), 29);
    assert_eq!(days_in_month(2025, 2), 28);
    assert_eq!(weekday_from_days(0), 4);
    assert_eq!(
        parse_civil_date(" 2024-02-29 "),
        Some(CivilDate {
            year: 2024,
            month: 2,
            day: 29
        })
    );
    assert_eq!(parse_civil_date("2025-02-29"), None);

    assert_eq!(
        work_why_apart(
            None,
            FolderNeedKind::Any,
            "",
            true,
            true,
            None,
            false,
            None,
            None,
            None
        ),
        WorkApartReason::Limits
    );
    assert_eq!(
        work_what_differs(
            None,
            FolderNeedKind::Any,
            "",
            true,
            true,
            None,
            None,
            None,
            None
        ),
        WorkApartReason::Fits
    );
    assert_eq!(
        work_why_apart(
            None,
            FolderNeedKind::Any,
            "",
            false,
            true,
            Some("codex"),
            false,
            None,
            None,
            Some("claude")
        ),
        WorkApartReason::AnotherProvider
    );

    let s125 = "a".repeat(125);
    let s130 = "a".repeat(130);
    assert_eq!(
        library_text_check(LibraryTextKind::Name, &s125, None),
        Err(125)
    );
    assert_eq!(
        library_text_check(LibraryTextKind::Name, &s125, Some(&s130)),
        Ok(())
    );
    assert_eq!(
        refuse_arranging_agent(AgentKind::ProjectOrchestrator, false),
        ArrangeRefusal::CoordinatorAboveList
    );
    assert_eq!(
        refuse_arranging_agent(AgentKind::Worker, true),
        ArrangeRefusal::InTeamRun
    );
    assert_eq!(
        refuse_arranging_agent(AgentKind::Worker, false),
        ArrangeRefusal::Allowed
    );

    assert!(is_model_name_ascii("claude-opus-5-5"));
    assert!(!is_model_name_ascii("-p"));
    assert!(says_no_such_model_ascii("claude-opus-9 NOT FOUND"));
    assert!(is_about_model_ascii(
        "The 'gpt-9' model is not supported here"
    ));
    assert!(!is_about_model_ascii(
        "Reasoning effort 'max' is not supported by this model"
    ));

    // Verified libs/text_scan wake_commands + libs/json_guard reject_duplicate_json_keys
    assert!(starts_a_command("/compact"));
    assert!(starts_a_command("$plan"));
    assert!(!starts_a_command("hello /compact"));
    assert!(is_program_command_ascii("/apps/web:deploy prod"));
    assert!(!is_program_command_ascii("/Users/ann"));
    assert!(!is_program_command_ascii("/Users/ann/file.rs:42"));
    assert!(must_stand_first_ascii("$skill"));
    assert!(must_stand_first_ascii("/plan now"));
    assert!(!must_stand_first_ascii("/Users/ann/file.rs"));

    assert!(reject_duplicate_json_keys(r#"{"a":1,"b":{"a":2,"c":[{"a":3}]}}"#).is_ok());
    assert!(reject_duplicate_json_keys(r#"{"a":1,"a":2}"#).is_err());
    assert!(reject_duplicate_json_keys(r#"{"a":1,"\u0061":2}"#).is_err());
    assert!(reject_duplicate_json_keys(r#"{"a":1} extra"#).is_err());
    assert!(reject_duplicate_json_keys(r#""\uD800""#).is_err());
    assert!(reject_duplicate_json_keys(r#""\uD83D\uDE00""#).is_ok());
}

#[test]
fn state_classifiers_match_all_variants_and_invalid_tags() {
    let run_states = [
        (TeamRunState::Running, false),
        (TeamRunState::AwaitingInput, false),
        (TeamRunState::AwaitingFinalization, false),
        (TeamRunState::Blocked, false),
        (TeamRunState::Completed, true),
        (TeamRunState::Cancelled, true),
        (TeamRunState::UnknownAfterRestart, false),
    ];
    for (st, exp) in run_states {
        assert_eq!(team_run_is_terminal(st), exp);
    }
    for bad in [7u8, 8, 42, 255] {
        assert!(!raw_team_run_is_terminal_tag(bad));
    }

    let step_states = [
        (StepAttemptState::Entering, false),
        (StepAttemptState::Running, false),
        (StepAttemptState::Checking, false),
        (StepAttemptState::Waiting, false),
        (StepAttemptState::Completed, true),
        (StepAttemptState::Skipped, true),
        (StepAttemptState::Failed, false),
        (StepAttemptState::CancelledNotDelivered, true),
        (StepAttemptState::UnknownAfterRestart, false),
    ];
    for (st, exp) in step_states {
        assert_eq!(step_attempt_has_ended(st), exp);
    }
    for bad in [9u8, 42, 255] {
        assert!(!raw_step_attempt_has_ended_tag(bad));
    }
}

#[test]
fn s12_may_report_full_matrix() {
    let all_states = [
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
    for st in all_states {
        for superseded in [false, true] {
            for queued in [false, true] {
                for assigned in [None, Some("exec-1"), Some("exec-2")] {
                    for active in [None, Some("exec-1"), Some("exec-2")] {
                        let expected = st == StepAttemptState::Running
                            && !superseded
                            && !queued
                            && assigned == Some("exec-1")
                            && active == Some("exec-1");
                        let got = may_report(st, superseded, queued, assigned, active, "exec-1");
                        assert_eq!(
                            got, expected,
                            "mismatch for st={st:?} sup={superseded} q={queued} asg={assigned:?} act={active:?}"
                        );
                    }
                }
            }
        }
    }
}

#[test]
fn ag233_authorize_action_matrix() {
    assert_eq!(
        authorize_action(
            AgentKind::ProjectOrchestrator,
            Some("proj-a"),
            false,
            AgentAction::DelegateTask,
            Some("proj-a"),
        ),
        AuthDenyReason::Allowed
    );
    assert_eq!(
        authorize_action(
            AgentKind::ProjectOrchestrator,
            Some("proj-a"),
            true,
            AgentAction::DelegateTask,
            Some("proj-a"),
        ),
        AuthDenyReason::Archived
    );
    assert_eq!(
        authorize_action(
            AgentKind::ProjectOrchestrator,
            Some("proj-a"),
            false,
            AgentAction::DelegateTask,
            Some("proj-b"),
        ),
        AuthDenyReason::CrossProjectDenied
    );
    assert_eq!(
        authorize_action(
            AgentKind::ProjectOrchestrator,
            Some("proj-a"),
            false,
            AgentAction::EndWorkerSession,
            None,
        ),
        AuthDenyReason::NeedsProject
    );
    assert_eq!(
        authorize_action(
            AgentKind::Worker,
            Some("proj-a"),
            false,
            AgentAction::DelegateTask,
            Some("proj-a"),
        ),
        AuthDenyReason::InsufficientKind
    );
    assert_eq!(
        authorize_action(
            AgentKind::Worker,
            Some("proj-a"),
            false,
            AgentAction::ReadProjectSummary,
            Some("proj-a"),
        ),
        AuthDenyReason::Allowed
    );
    assert_eq!(
        authorize_action(
            AgentKind::PersonalAssistant,
            None,
            false,
            AgentAction::CrossProjectRead,
            Some("proj-b"),
        ),
        AuthDenyReason::Allowed
    );
}

#[test]
fn s40_validate_command_prefix_unicode_and_fences() {
    assert!(validate_command_prefix("cargo test"));
    assert!(!validate_command_prefix(""));
    assert!(!validate_command_prefix("   \t  "));
    assert!(!validate_command_prefix(
        "git -c core.sshCommand=evil status"
    ));
    assert!(!validate_command_prefix("echo hi; rm -rf /"));
    assert!(!validate_command_prefix("echo hi\0bad"));

    // Finding #06 parity: 65 Unicode chars / 125 UTF-8 bytes must pass!
    let unicode_65 = format!("echo {}", "é".repeat(60));
    assert_eq!(unicode_65.chars().count(), 65);
    assert_eq!(unicode_65.len(), 125);
    assert!(validate_command_prefix(&unicode_65));

    // Exact Unicode scalar boundaries: 119, 120 accepted; 121 rejected.
    assert!(validate_command_prefix(&"é".repeat(119)));
    assert!(validate_command_prefix(&"é".repeat(120)));
    assert!(!validate_command_prefix(&"é".repeat(121)));
}

#[test]
fn us75_run_spend_exact_boundaries() {
    let units_per_cent: u64 = 10_000_000;
    assert!(!budget_reached(
        RunSpend {
            units: 999_999_999,
            partial: false,
        },
        0
    ));
    assert!(!budget_reached(
        RunSpend {
            units: units_per_cent - 1,
            partial: false,
        },
        1
    ));
    assert!(budget_reached(
        RunSpend {
            units: units_per_cent,
            partial: false,
        },
        1
    ));
    assert!(budget_reached(
        RunSpend {
            units: units_per_cent + 1,
            partial: true,
        },
        1
    ));
    assert_eq!(
        shown_cents(RunSpend {
            units: 15_000_000,
            partial: false,
        }),
        2
    );
    assert_eq!(
        shown_cents(RunSpend {
            units: 15_000_000,
            partial: true,
        }),
        1
    );
}

#[test]
fn adversarial_invalid_ffi_tags_and_empty_slices_never_panic() {
    for bad in [9u8, 42, 127, 255] {
        assert!(!raw_may_report_tag(bad, "exec-1"));
        assert!(!raw_may_report_tag(bad, ""));
    }
    assert_eq!(raw_authorize_tags(4, 0), 255);
    assert_eq!(raw_authorize_tags(0, 13), 255);
    assert_eq!(raw_authorize_tags(255, 255), 255);
    assert_eq!(dot_u32_simd(&[], &[]), 0);
    assert_eq!(dot_u32_simd(&[1, 2, 3], &[]), 0);
    assert_eq!(dot_u32_simd(&[], &[1, 2, 3]), 0);
}

#[test]
fn neon_dot_u32_simd_bit_exact_parity_and_perf() {
    for len in [0usize, 1, 3, 4, 15, 16, 17, 31, 32, 33, 1024, 65_537] {
        let a: Vec<u32> = (0..len)
            .map(|i| (i as u32).wrapping_mul(2_654_435_761).wrapping_add(7))
            .collect();
        let b: Vec<u32> = (0..len)
            .map(|i| (i as u32).wrapping_mul(1_013_904_223).wrapping_add(3))
            .collect();
        let expected = rust_ref_dot_u32(&a, &b);
        let got = dot_u32_simd(&a, &b);
        assert_eq!(got, expected, "SIMD dot mismatch at len={len}");
    }
    // Mismatched slice lengths must take min(a.len(), b.len()) safely.
    let a: Vec<u32> = (1..=25).collect();
    let b: Vec<u32> = (10..=28).collect();
    assert_eq!(dot_u32_simd(&a, &b), rust_ref_dot_u32(&a, &b));

    // Apples-to-apples timing diagnostic (visible with --nocapture, guarded with black_box).
    let n = 1_000_000usize;
    let iters = 50u32;
    let a: Vec<u32> = (0..n)
        .map(|i| (i as u32).wrapping_mul(3) ^ 0x5a5a)
        .collect();
    let b: Vec<u32> = (0..n)
        .map(|i| (i as u32).wrapping_mul(7) ^ 0xa5a5)
        .collect();
    // Warm up both implementations so cache state is identical.
    assert_eq!(dot_u32_simd(&a, &b), rust_ref_dot_u32(&a, &b));

    let t0 = Instant::now();
    let mut s_kova = 0u64;
    for _ in 0..iters {
        s_kova = s_kova.wrapping_add(dot_u32_simd(black_box(&a), black_box(&b)));
    }
    let dt_kova = t0.elapsed();

    let t1 = Instant::now();
    let mut s_rust = 0u64;
    for _ in 0..iters {
        s_rust = s_rust.wrapping_add(rust_ref_dot_u32(black_box(&a), black_box(&b)));
    }
    let dt_rust = t1.elapsed();
    assert_eq!(black_box(s_kova), black_box(s_rust));

    // L1/L2-hot compute-bound dot (65_536 u32 = 512 KB total working set, 2000 iters).
    let n_hot = 65_536usize;
    let iters_hot = 2000u32;
    let ah = &a[..n_hot];
    let bh = &b[..n_hot];
    assert_eq!(dot_u32_simd(ah, bh), rust_ref_dot_u32(ah, bh));

    let t2 = Instant::now();
    let mut sh_kova = 0u64;
    for _ in 0..iters_hot {
        sh_kova = sh_kova.wrapping_add(dot_u32_simd(black_box(ah), black_box(bh)));
    }
    let dth_kova = t2.elapsed();

    let t3 = Instant::now();
    let mut sh_rust = 0u64;
    for _ in 0..iters_hot {
        sh_rust = sh_rust.wrapping_add(rust_ref_dot_u32(black_box(ah), black_box(bh)));
    }
    let dth_rust = t3.elapsed();
    assert_eq!(black_box(sh_kova), black_box(sh_rust));

    // Single-call FFI policy latency (1M calls to proved may_report and validate_command_prefix).
    let calls = 1_000_000u32;
    let t4 = Instant::now();
    let mut ok_cnt = 0u64;
    for _ in 0..calls {
        if may_report(
            black_box(StepAttemptState::Running),
            false,
            false,
            Some(black_box("exec-1")),
            Some(black_box("exec-1")),
            black_box("exec-1"),
        ) {
            ok_cnt += 1;
        }
    }
    let dt_policy = t4.elapsed();
    assert_eq!(ok_cnt, u64::from(calls));

    let t5 = Instant::now();
    let mut cmd_ok = 0u64;
    for _ in 0..calls {
        if validate_command_prefix(black_box("cargo test --release")) {
            cmd_ok += 1;
        }
    }
    let dt_cmd = t5.elapsed();
    assert_eq!(cmd_ok, u64::from(calls));

    eprintln!(
        "FFI dot 1M x {iters}: kova={:.2}ms vs rust={:.2}ms ({:.2}x)",
        dt_kova.as_secs_f64() * 1000.0,
        dt_rust.as_secs_f64() * 1000.0,
        dt_kova.as_secs_f64() / dt_rust.as_secs_f64(),
    );
    eprintln!(
        "FFI dot 64K x {iters_hot} (L2-hot): kova={:.2}ms vs rust={:.2}ms ({:.2}x)",
        dth_kova.as_secs_f64() * 1000.0,
        dth_rust.as_secs_f64() * 1000.0,
        dth_kova.as_secs_f64() / dth_rust.as_secs_f64(),
    );
    eprintln!(
        "FFI call latency (1M calls): may_report={:.1}ns/call, validate_command_prefix={:.1}ns/call",
        dt_policy.as_secs_f64() * 1e9 / f64::from(calls),
        dt_cmd.as_secs_f64() * 1e9 / f64::from(calls),
    );
}

#[test]
fn http_wire_and_batch5_abi_v7() {
    use aq_kova_bridge::*;
    // 1. http_wire bound-port host/origin + full engine middleware decision + framing/SSE
    assert!(http_is_allowed_host_for_port(" 127.0.0.1:43120 ", 43120));
    assert!(http_is_allowed_host_for_port("localhost:43120", 43120));
    assert!(http_is_allowed_host_for_port("127.0.0.1", 80));
    assert!(!http_is_allowed_host_for_port("127.0.0.1", 43120));
    assert!(!http_is_allowed_host_for_port("evil.com", 43120));
    assert!(http_is_allowed_origin_for_port(
        "http://localhost:43120",
        43120
    ));
    assert!(!http_is_allowed_origin_for_port(
        "https://localhost:43120",
        43120
    ));

    let base = EngineMiddlewareRequest {
        host: Some("127.0.0.1:43120"),
        bound_port: 43120,
        origin: None,
        is_mutating: true,
        is_post: true,
        path: "/v1/projects",
        sec_fetch_site: None,
        has_xrw_aq: false,
        has_auth: false,
        has_engine_token: false,
    };
    assert_eq!(
        http_check_engine_middleware(EngineMiddlewareRequest { host: None, ..base }),
        MiddlewareVerdict::InvalidHost
    );
    assert_eq!(
        http_check_engine_middleware(EngineMiddlewareRequest {
            origin: Some("https://evil.example"),
            ..base
        }),
        MiddlewareVerdict::ForbiddenOrigin
    );
    assert_eq!(
        http_check_engine_middleware(EngineMiddlewareRequest {
            origin: Some("null"),
            path: "/v1/auth/exchange",
            sec_fetch_site: Some("Cross-Site"),
            ..base
        }),
        MiddlewareVerdict::Allow
    );
    assert_eq!(
        http_check_engine_middleware(EngineMiddlewareRequest {
            sec_fetch_site: Some("cross-site"),
            has_xrw_aq: true,
            ..base
        }),
        MiddlewareVerdict::CrossSiteRejected
    );
    assert_eq!(
        http_check_engine_middleware(base),
        MiddlewareVerdict::MissingCsrf
    );
    assert_eq!(
        http_check_engine_middleware(EngineMiddlewareRequest {
            path: "/mcp/control",
            ..base
        }),
        MiddlewareVerdict::Allow
    );
    assert_eq!(
        http_find_head_end(b"GET / HTTP/1.1\r\nHost: x\r\n\r\nbody"),
        Some(27)
    );
    assert_eq!(http_classify_sse_line(b"data: 1"), SseLineKind::Data);
    assert_eq!(http_classify_sse_line(b": ping"), SseLineKind::Comment);

    // 2. Batch Kova-5: JS safe int, setting_rights, epic_terms, session_choice, day_activity
    assert!(is_js_safe_integer("9007199254740991"));
    assert!(is_js_safe_integer("-9007199254740991"));
    assert!(!is_js_safe_integer("9007199254740992"));
    assert!(!is_js_safe_integer("-0"));
    assert!(!is_js_safe_integer("1.5"));

    assert_eq!(
        setting_hold_at(AgentKind::PersonalAssistant, SettingScopeKind::Global),
        HoldDecision::LedByIt
    );
    assert_eq!(
        setting_hold_at(AgentKind::Worker, SettingScopeKind::Agent),
        HoldDecision::NoneOnlyAssistantOrCoord
    );
    assert_eq!(
        refuse_setting_verdict(false, ChangedByTag::OnlyPerson),
        SettingRefusal::OnlyPerson
    );
    assert!(needs_a_card_decision(
        ChangedByTag::Words,
        true,
        true,
        false
    ));
    assert!(!needs_a_card_decision(
        ChangedByTag::Words,
        true,
        false,
        false
    ));

    assert_eq!(epic_at_once(None), 2);
    assert_eq!(epic_at_once(Some(0)), 1);
    assert_eq!(epic_at_once(Some(99)), 5);
    assert_eq!(epic_check_start(100, 100), EpicStartCheck::MustBeFuture);
    assert_eq!(epic_check_start(200, 100), EpicStartCheck::Ok);

    assert!(!is_specified_ascii(" auto "));
    assert!(is_specified_ascii("claude"));
    assert_eq!(
        validate_reasoning_effort_ascii(" DEFAULT "),
        ReasoningEffortVerdict::NotSpecified
    );
    assert_eq!(
        validate_reasoning_effort_ascii("XHigh"),
        ReasoningEffortVerdict::Valid("xhigh")
    );
    assert_eq!(
        validate_reasoning_effort_ascii("turbo"),
        ReasoningEffortVerdict::Invalid
    );
    assert!(!validate_model_choice_ascii(None, Some("opus")));
    assert!(validate_model_choice_ascii(Some("claude"), Some("opus")));

    assert_eq!(clip_turn_bounds(100, Some(500), 200, 400), Some((200, 400)));
    let mut st = DayActivityState::default();
    st = day_activity_add(st, 100, 300);
    st = day_activity_add(st, 200, 400);
    st = day_activity_add(st, 500, 600);
    assert_eq!(st.agent_work_ms, 500);
    assert_eq!(st.busy_ms, 400);
    assert_eq!(day_activity_idle_until(st, st.last_end_ms), 100);
}

#[test]
fn abi_v8_http_auth_path_guard_and_batch6() {
    use aq_kova_bridge::*;
    // 1. http_wire auth primitives
    assert!(http_constant_time_eq(b"tok-1234", b"tok-1234"));
    assert!(!http_constant_time_eq(b"tok-1234", b"tok-1235"));
    assert!(!http_constant_time_eq(b"tok-1234", b"tok-123"));
    assert_eq!(
        http_extract_bearer_token("Bearer   secret-1  "),
        Some("secret-1")
    );
    assert_eq!(http_extract_bearer_token("bearer tok"), Some("tok"));
    assert_eq!(http_extract_bearer_token("Basic abc"), None);
    assert_eq!(http_extract_bearer_token("Bearer   "), None);
    assert_eq!(
        http_extract_cookie_value("theme=dark; aq_session = sess_42 ; path=/", "aq_session"),
        Some("sess_42")
    );
    assert_eq!(
        http_extract_cookie_value("aq_session=; other=1", "aq_session"),
        None
    );
    assert!(http_is_session_active(99, 100));
    assert!(!http_is_session_active(100, 100));
    assert!(http_is_bootstrap_active(100, 100));
    assert!(!http_is_bootstrap_active(101, 100));

    // 2. libs/path_guard
    assert_eq!(path_validate_relative_cwd("  "), CwdVerdict::OkRoot);
    assert_eq!(path_validate_relative_cwd("."), CwdVerdict::OkRoot);
    assert_eq!(
        path_validate_relative_cwd("apps/web"),
        CwdVerdict::OkRelative
    );
    assert_eq!(
        path_validate_relative_cwd("/etc/passwd"),
        CwdVerdict::ErrNotRelative
    );
    assert_eq!(
        path_validate_relative_cwd("C:\\Windows"),
        CwdVerdict::ErrNotRelative
    );
    assert_eq!(
        path_validate_relative_cwd("apps/../secrets"),
        CwdVerdict::ErrTraversal
    );

    assert_eq!(path_validate_git_branch("feat/kova-6"), BranchVerdict::Ok);
    assert_eq!(path_validate_git_branch(""), BranchVerdict::Empty);
    assert_eq!(path_validate_git_branch("@"), BranchVerdict::AtOnly);
    assert_eq!(path_validate_git_branch("-bad"), BranchVerdict::LeadingDash);
    assert_eq!(path_validate_git_branch("/bad"), BranchVerdict::EdgeSlash);
    assert_eq!(path_validate_git_branch("bad."), BranchVerdict::TrailingDot);
    assert_eq!(path_validate_git_branch("a..b"), BranchVerdict::InvalidSeq);
    assert_eq!(
        path_validate_git_branch("feat:1"),
        BranchVerdict::ForbiddenChar(b':')
    );
    assert_eq!(
        path_validate_git_branch("a/.hidden"),
        BranchVerdict::DotComponent
    );
    assert_eq!(
        path_validate_git_branch("a/b.lock"),
        BranchVerdict::LockComponent
    );

    assert!(path_is_safe_workspace_rel("crates/core/src/lib.rs"));
    assert!(!path_is_safe_workspace_rel(".git/config"));
    assert!(!path_is_safe_workspace_rel("sub/.GiT/HEAD"));
    assert!(!path_is_safe_workspace_rel("../escape"));
    assert!(!path_is_safe_workspace_rel("foo\0bar"));

    // 3. libs/text_scan + aq_pilot/core Batch Kova-6
    assert_eq!(utf8_incomplete_tail_len(b"hello"), 0);
    assert_eq!(utf8_incomplete_tail_len(&[b'a', 0xC3]), 1);
    assert_eq!(utf8_incomplete_tail_len(&[b'a', 0xE2, 0x82]), 2);
    assert_eq!(utf8_incomplete_tail_len(&[b'a', 0xF0, 0x9F, 0x98]), 3);
    assert_eq!(utf8_incomplete_tail_len("é".as_bytes()), 0);
    assert!(is_combining_accent_cp(0x0301));
    assert!(!is_combining_accent_cp('a' as u32));
    let mut folded = [0u8; 16];
    let n = fold_ascii_lower_into(b"AbC-123!", &mut folded);
    assert_eq!(&folded[..n], b"abc-123!");

    let ans = trouble_kind_flags(TroubleKindTag::Answer);
    assert!(ans.is_asked && !ans.is_news && !ans.is_urgent);
    let stopped = trouble_kind_flags(TroubleKindTag::Stopped);
    assert!(!stopped.is_asked && stopped.is_news && stopped.is_urgent);
    let set_time = trouble_kind_flags(TroubleKindTag::SetTime);
    assert!(!set_time.is_asked && !set_time.is_news && !set_time.is_urgent);
    assert_eq!(raw_trouble_kind_flags_tag(17), 255);

    assert_eq!(
        validate_parent_assignment(true, false, BacklogTaskKind::Task, BacklogTaskKind::Epic),
        ParentAssignVerdict::SelfParent
    );
    assert_eq!(
        validate_parent_assignment(false, true, BacklogTaskKind::Task, BacklogTaskKind::Epic),
        ParentAssignVerdict::Cycle
    );
    assert_eq!(
        validate_parent_assignment(false, false, BacklogTaskKind::Epic, BacklogTaskKind::Epic),
        ParentAssignVerdict::EpicCannotHaveParent
    );
    assert_eq!(
        validate_parent_assignment(false, false, BacklogTaskKind::Task, BacklogTaskKind::Epic),
        ParentAssignVerdict::Ok
    );
    assert_eq!(
        validate_parent_assignment(false, false, BacklogTaskKind::Task, BacklogTaskKind::Task),
        ParentAssignVerdict::TaskOnlyUnderEpic
    );
    assert_eq!(
        validate_parent_assignment(
            false,
            false,
            BacklogTaskKind::Subtask,
            BacklogTaskKind::Subtask
        ),
        ParentAssignVerdict::SubtaskCannotUnderSubtask
    );
    assert_eq!(
        validate_parent_assignment(
            false,
            false,
            BacklogTaskKind::Subtask,
            BacklogTaskKind::Task
        ),
        ParentAssignVerdict::Ok
    );
    assert_eq!(raw_validate_parent_assignment_tags(3, 0), 255);
}

#[test]
fn abi_v9_pulls_later_start_live_status_and_list_parts() {
    use aq_kova_bridge::*;

    assert_eq!(
        github_repository_lower("https://github.com/Test/team.dev.git").as_deref(),
        Some("test/team.dev")
    );
    assert_eq!(
        github_repository_lower("ssh://git@github.com/test/team.dev/").as_deref(),
        Some("test/team.dev")
    );
    assert_eq!(
        github_repository_lower("git@github.com:test/team.dev").as_deref(),
        Some("test/team.dev")
    );
    assert_eq!(github_repository_lower("https://github.com/a/.."), None);
    assert_eq!(
        merged_pr_destination(
            MergedPrLaneTag::Done,
            false,
            false,
            true,
            false,
            false,
            false,
            false,
            false,
            false
        ),
        MergeDestinationTag::Done
    );
    assert_eq!(
        merged_pr_destination(
            MergedPrLaneTag::Done,
            false,
            false,
            true,
            false,
            false,
            false,
            false,
            true,
            false
        ),
        MergeDestinationTag::InReview
    );
    assert!(pull_state_is_finished(PullStateTag::Merged));
    assert!(!pull_state_is_finished(PullStateTag::Open));
    assert_eq!(pull_poll_interval_ms(true, PullChecksTag::Pending), 900_000);
    assert_eq!(pull_poll_interval_ms(false, PullChecksTag::Pending), 60_000);
    assert_eq!(pull_poll_interval_ms(false, PullChecksTag::Passed), 180_000);
    assert_eq!(
        pull_changes_mask(
            PullStateTag::Open,
            PullReviewTag::Approved,
            4,
            PullConflictTag::Conflicting,
            PullChecksTag::Passed,
            PullReviewTag::None,
            0,
            PullConflictTag::Clean,
            PullChecksTag::Pending,
            true
        ),
        4 | 16 | 32 | 128
    );

    assert_eq!(
        later_start_check_horizon(100, 100),
        StartHorizonVerdict::AlreadyPassed
    );
    assert_eq!(
        later_start_check_horizon(100 + 365 * 86_400_000, 100),
        StartHorizonVerdict::Ok
    );
    assert_eq!(
        later_start_check_horizon(100 + 365 * 86_400_000 + 1, 100),
        StartHorizonVerdict::TooFarAhead
    );
    assert!(later_start_is_ahead(101, 100));
    assert_eq!(later_start_ahead_duration(1), (1, AheadUnitTag::Minute));
    assert_eq!(
        later_start_ahead_duration(3_600_000),
        (1, AheadUnitTag::Hour)
    );
    assert_eq!(
        later_start_ahead_duration(86_400_001),
        (2, AheadUnitTag::Day)
    );
    assert!(ticket_time_needs_program(true, true, true));
    assert_eq!(ticket_time_begins_at_ms(500, true, true), None);
    assert_eq!(ticket_time_begins_at_ms(500, false, true), Some(500));
    assert_eq!(
        refuse_later_start(BacklogTaskKind::Epic, true),
        LaterStartRefusal::EpicCannotSelfStart
    );
    assert_eq!(
        first_start_obstacle(false, true, true, true),
        StartObstacleKind::Locked
    );

    assert_eq!(
        parse_live_status_tone_ascii(" Amber "),
        Some(LiveStatusToneTag::Amber)
    );
    assert_eq!(parse_live_status_tone_ascii("purple"), None);
    assert_eq!(
        normalize_live_status_ascii("  CI\n running\t\x07now ").as_deref(),
        Some("CI running now")
    );
    assert_eq!(
        normalize_live_status_ascii("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa").as_deref(),
        Some("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\u{2026}")
    );
    assert_eq!(
        decide_live_status_transition(true, true, true, true),
        LiveStatusTransition::KeepWait
    );
    assert_eq!(
        parse_list_version_number("this run.1", "this run", 1),
        Some(1)
    );
    assert_eq!(parse_list_version_number("this run.2", "this run", 1), None);
}

#[test]
fn abi_v10_dag_guard_slug_and_batch8_modules() {
    use aq_kova_bridge::*;

    // 1. text_scan::slug_and_name
    let mut slug_buf = [0u8; 64];
    let n = slugify_ascii_key_into("  Ready for QA!  ", 60, &mut slug_buf);
    assert_eq!(&slug_buf[..n], b"ready_for_qa");
    assert_eq!(slugify_ascii_key_into("...", 60, &mut slug_buf), 0);
    assert!(is_plain_env_file_path(".env.local"));
    assert!(!is_plain_env_file_path("odd name/.env"));
    assert_eq!(
        validate_setup_command("ws-1", "bun install"),
        SetupCommandVerdict::Ok
    );
    assert_eq!(
        validate_setup_command("  ", "bun install"),
        SetupCommandVerdict::EmptyWorkspace
    );
    assert_eq!(
        validate_setup_command("ws-1", "echo \0"),
        SetupCommandVerdict::ContainsNul
    );
    assert!(eq_trimmed_ascii_ci(" Ada ", "ada"));
    assert!(!eq_trimmed_ascii_ci("Ada", "Adam"));
    let mut ws_buf = [0u8; 32];
    let wn = normalize_ascii_ws_into("  Shipped   now \n", &mut ws_buf);
    assert_eq!(&ws_buf[..wn], b"Shipped now");
    assert!(is_builtin_column_slug("in_progress"));
    assert!(!is_builtin_column_slug("qa"));
    assert!(is_valid_column_icon("hourglass"));
    assert!(!is_valid_column_icon("unicorn"));

    // 2. libs/dag_guard (including CSR BFS reachability kernel)
    assert_eq!(dag_plan_budget_consume(10, 3), Some(7));
    assert_eq!(dag_plan_budget_consume(2, 3), None);
    assert_eq!(
        dag_classify_branch_decision(2, 0),
        BranchDecisionVerdict::BranchSplits
    );
    assert_eq!(
        dag_classify_branch_decision(1, 0),
        BranchDecisionVerdict::OkStay
    );
    assert!(dag_is_work_node_kind(TeamNodeKindTag::Agent));
    assert!(!dag_is_work_node_kind(TeamNodeKindTag::End));
    assert!(dag_is_valid_reopen_target(TeamNodeKindTag::End));
    assert!(!dag_is_valid_reopen_target(TeamNodeKindTag::Group));
    assert!(dag_check_exit_set_limit(63, false));
    assert!(!dag_check_exit_set_limit(64, false));
    assert!(dag_check_frontier_union_limit(256, true));
    assert!(dag_check_frontier_contexts_limit(256));
    assert!(!dag_check_frontier_contexts_limit(257));

    // Diamond graph: 0 -> {1, 2}, 1 -> 3, 2 -> 3, stop at 3.
    let row_ptr = [0usize, 2, 3, 4, 4];
    let col_idx = [1usize, 2, 3, 3];
    let stop_mask = [0u8, 0, 0, 1];
    let mut q = [0usize; 4];
    let mut visited = [0u8; 4];
    let mut hits = [0u8; 4];
    let rem = dag_bfs_reach_csr(
        4,
        &row_ptr,
        &col_idx,
        0,
        &stop_mask,
        &mut q,
        &mut visited,
        &mut hits,
        100,
    );
    assert_eq!(rem, 93);
    assert_eq!(visited, [1, 1, 1, 0]);
    assert_eq!(hits, [0, 0, 0, 1]);

    // 3. Batch Kova-8 domain policies
    assert!(ticket_is_reviewed_by(true, true));
    assert!(!ticket_is_with_another(
        true, true, true, false, false, false
    ));
    assert_eq!(
        select_agent_ticket_source(false, true, true, true, true, false, false),
        AgentTicketSource::Turn
    );
    assert!(has_work_type(AgentKind::Worker));
    assert!(!has_work_type(AgentKind::ProjectOrchestrator));
    assert_eq!(
        select_work_type(AgentKind::Worker, true, true),
        WorkTypeChoice::FromTicket
    );
    let sf = setup_state_flags(SetupStateTag::AsIs);
    assert!(!sf.is_going_on && !sf.is_undecided && sf.is_usable);
    assert_eq!(
        setup_note_kind(SetupStateTag::AsIs, true),
        SetupNoteKind::AsIsOpenEpoch
    );
    assert_eq!(
        classify_setup_reason(true, true),
        SetupReasonKind::RedactedSecrets
    );
    assert!(refuse_one_more_assistant(30));
    assert_eq!(
        refuse_return_assistant(false, 31),
        ReturnAssistantVerdict::AtLimit
    );
    assert_eq!(
        compare_assistant_standing(true, None, 9, false, Some(100), 1),
        std::cmp::Ordering::Less
    );
    assert!(is_valid_quota_poll_interval(15));
    assert!(!is_valid_quota_poll_interval(14));
    assert!(window_pin_matches(false, false, true, 1));
    assert!(!window_pin_matches(false, false, true, 2));
    assert!(can_add_custom_column(11));
    assert!(!can_add_custom_column(12));
    assert_eq!(check_column_name_len(80), ColumnNameVerdict::Ok);
    assert_eq!(check_column_name_len(81), ColumnNameVerdict::TooLong);
}

#[test]
fn abi_v11_batch9_and_utf16_enum_codecs() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 11);

    // 1. UTF-8 -> UTF-16 indexing & counting (including BMP & astral surrogate pairs)
    let sample = "hi \u{00E9} \u{1F680} ok"; // h(1) i(1) ' '(1) é(1) ' '(1) 🚀(2) ' '(1) o(1) k(1) = 10 UTF-16 units
    assert_eq!(count_utf16_units(sample), sample.encode_utf16().count());
    for u in 0..=(sample.encode_utf16().count() + 2) {
        let mut units = 0usize;
        let mut expected = sample.len();
        for (at, ch) in sample.char_indices() {
            if units >= u {
                expected = at;
                break;
            }
            units += ch.len_utf16();
        }
        assert_eq!(utf16_byte_offset(sample, u), expected, "utf16 unit {u}");
    }

    // 2. knowledge/enums.rs codecs
    assert_eq!(parse_visibility_scope_tag("shared"), Some(0));
    assert_eq!(parse_visibility_scope_tag("personal"), Some(1));
    assert_eq!(parse_visibility_scope_tag("other"), None);
    assert_eq!(parse_knowledge_scope_kind_tag("global"), Some(0));
    assert_eq!(parse_knowledge_scope_kind_tag("project"), Some(1));
    assert_eq!(parse_note_scope_kind_tag("assistant"), Some(4));
    assert_eq!(parse_note_scope_kind_tag("role"), None);
    assert_eq!(parse_skills_delivery_tag("native"), Some(1));
    assert_eq!(parse_memory_mode_tag("ask"), Some(2));
    assert_eq!(parse_attachment_kind_tag("toolkit"), Some(1));
    assert_eq!(parse_attachment_mode_tag("exclude"), Some(1));
    assert_eq!(parse_prompt_category_tag("engineering"), Some(0));
    assert_eq!(parse_prompt_category_tag("other"), Some(10));
    assert_eq!(parse_prompt_category_tag("unknown"), None);
    assert_eq!(parse_lesson_category_tag("process"), Some(3));
    assert_eq!(parse_lesson_state_tag("refused"), Some(2));

    // 3. provider_word ASCII formatter & setting key classifier
    let mut pw = [0u8; 32];
    assert!(format_provider_word_ascii_into("openai_compat", &mut pw));
    assert_eq!(&pw[.."openai_compat".len()], b"Openai compat");
    assert!(!format_provider_word_ascii_into("caf\u{00E9}", &mut pw));
    assert_eq!(classify_setting_key("provider"), 1);
    assert_eq!(classify_setting_key("env_vars"), 5);
    assert_eq!(classify_setting_key("tickets.new_tickets_auto_merge"), 17);
    assert_eq!(classify_setting_key("tickets.new_tickets_priority"), 19);
    assert_eq!(classify_setting_key("unrelated"), 0);

    // 4. prompt_parts policies
    assert!(prompt_part_is_from_person(false, true, true, true));
    assert!(!prompt_part_is_from_person(true, true, true, true));
    assert!(is_direct_written_entry(false, false, false, false));
    assert!(!is_direct_written_entry(true, false, true, true));
    assert_eq!(
        classify_wake_prompt_entry(true, true, false),
        WakePromptEntryAction::NoticeChannelOrPolicy
    );
    assert_eq!(
        classify_wake_prompt_entry(true, false, false),
        WakePromptEntryAction::PersonNoNotice
    );
    assert!(message_file_belongs_to_part(true, None, 1));
    assert!(!message_file_belongs_to_part(true, Some(2), 1));

    // 5. NoteScopeKind rules (including fail-closed invalid tags)
    assert_eq!(
        note_scope_kind_to_scope_tag(NoteScopeKindTag::Project),
        Some(2)
    );
    assert_eq!(
        note_scope_kind_to_scope_tag(NoteScopeKindTag::Assistant),
        None
    );
    assert!(assistant_note_move_needs_user_words(
        NoteScopeKindTag::Assistant,
        NoteScopeKindTag::Project
    ));
    assert!(!assistant_note_move_needs_user_words(
        NoteScopeKindTag::Assistant,
        NoteScopeKindTag::Agent
    ));
    assert!(raw_assistant_note_move_needs_user_words_tags(99, 1));

    // 6. setting_kinds & setting_cards
    let af = accepts_kind_flags(AcceptsKindTag::Variables);
    assert!(af.is_map && !af.changes_by_entry && af.are_variables);
    let bf = accepts_kind_flags(AcceptsKindTag::ByFolder);
    assert!(bf.is_map && bf.changes_by_entry && !bf.are_variables);
    assert!(brake_is_loosened(
        BrakeKindTag::LowLimit,
        false,
        false,
        false,
        false,
        Some(5),
        Some(0),
        false
    ));
    assert!(raw_brake_is_loosened_tag(99));
    assert!(setting_is_kept_by_agent(true, "provider"));
    assert!(!setting_is_kept_by_agent(true, "env_vars"));
    assert!(setting_changed_by_agents_save(true, "env_vars"));
    assert_eq!(
        setting_reaches_kind(false, false, false, 2, "memory_enabled"),
        SettingReachesKind::ProjectEveryAgent
    );
    assert_eq!(
        setting_holds_from_kind("tickets.new_tickets_auto_merge", false),
        SettingHoldsFromKind::NewTickets
    );
    assert_eq!(
        setting_risk_kind("memory_enabled", true),
        SettingRiskKind::MemoryEnabledOn
    );

    // 7. error_log/troubles
    assert!(troubles_can_add_warning(9, false));
    assert!(!troubles_can_add_warning(10, false));
    assert!(troubles_should_record_said(1));
    assert!(troubles_should_promote_on_told(true, true, false));
    assert!(!troubles_should_promote_on_told(true, true, true));
    assert!(troubles_should_keep_warning(true, false));
    assert_eq!(troubles_promote_overcome_times(u64::MAX - 2, 10), u64::MAX);
    assert_eq!(troubles_inc_open_times(u64::MAX), u64::MAX);
}

#[test]
fn abi_v12_batch10_looks_output_plain_linter_settings_tool_args() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 12);

    // 1. looks/picture.rs
    assert_eq!(parse_picture_type_tag("image/webp"), Some(0));
    assert_eq!(parse_picture_type_tag("image/png"), Some(1));
    assert_eq!(parse_picture_type_tag("image/gif"), None);

    let mut png = b"\x89PNG\r\n\x1a\n".to_vec();
    let mut ihdr = 384u32.to_be_bytes().to_vec();
    ihdr.extend(384u32.to_be_bytes());
    ihdr.extend([8, 6, 0, 0, 0]);
    for (name, data) in [
        (b"IHDR", ihdr),
        (b"IDAT", vec![1u8, 2, 3]),
        (b"IEND", vec![]),
    ] {
        png.extend((data.len() as u32).to_be_bytes());
        png.extend(name);
        png.extend(&data);
        png.extend([0u8; 4]);
    }
    assert_eq!(check_picture_bytes(&png), PictureCheckVerdict::OkPng);
    assert_eq!(
        check_picture_bytes(&png[..10]),
        PictureCheckVerdict::Damaged
    );
    assert_eq!(
        check_picture_bytes(b"not-a-pic"),
        PictureCheckVerdict::UnknownFormat
    );
    assert_eq!(
        check_picture_bytes(&vec![0u8; 512 * 1024 + 1]),
        PictureCheckVerdict::TooLarge
    );

    // 2. looks/mod.rs & looks/named.rs
    let sha = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    assert!(is_picture_id(sha));
    assert!(!is_picture_id(&sha.to_uppercase()));
    assert!(is_color("#a1B2c3"));
    assert!(!is_color("#a1b2cg"));
    assert_eq!(
        classify_portrait("set:qa-engineer"),
        Some(PortraitKindTag::Set)
    );
    assert_eq!(
        classify_portrait(&format!("file:{sha}")),
        Some(PortraitKindTag::File)
    );
    assert_eq!(
        classify_portrait("template:rat-1"),
        Some(PortraitKindTag::Template)
    );
    assert_eq!(classify_portrait("set:"), None);
    assert_eq!(
        classify_color_named("#0A1b2C"),
        Some(ColorNamedMatch::HexColor)
    );
    assert_eq!(
        classify_color_named("VIOLET"),
        Some(ColorNamedMatch::PaletteIndex(6))
    );
    assert_eq!(classify_color_named("reddish"), None);
    assert_eq!(resolve_look_portrait_source(false, true, true), 1);
    assert_eq!(resolve_look_color_source(false, false), 2);
    let keep = own_choice_keep_flags(true, true, true, true, false);
    assert!(keep.keep_portrait && keep.keep_color);

    // 3. ops/output_piece.rs
    let plan = plan_output_piece(&[3, 0, 5], 7, 100, 2, None).expect("plan");
    assert_eq!(
        (
            plan.first_line,
            plan.line_count,
            plan.lines_before,
            plan.before,
            plan.left_out,
            plan.is_cut
        ),
        (1, 2, 8, Some(104), 0, false)
    );

    // 4. plain_line.rs
    assert!(plain_line_is_fence_toggle("```rust"));
    assert!(!plain_line_is_fence_toggle("```inline```"));
    assert!(plain_line_is_drawing("| a | b |"));
    assert!(plain_line_is_drawing("==="));
    assert_eq!(plain_line_code_span("``a`b`` rest"), Some((2, 5, 7)));
    assert_eq!(
        plain_line_up_to_its_end("app/[id]/page.tsx](/a)", b'[', b']'),
        Some(17)
    );
    assert_eq!(
        plain_line_strip_line_mark_offset("> ## - [x] done"),
        Some(11)
    );
    assert_eq!(plain_line_strip_line_mark_offset("> \u{00A0}text"), None);

    // 5. teams/linter_steps.rs
    let wf = team_step_who_works_flags(4, false, false, false, false);
    assert!(wf.agent_missing_role && !wf.agent_and_role);
    let lf =
        team_step_check_limits_flags(3, true, false, false, false, true, Some(0), Some(86_401));
    assert!(
        lf.await_check_unsupported
            && !lf.check_unsupported
            && lf.invalid_silence_limit
            && lf.invalid_time_limit
            && !lf.check_recovery_without_typed_command
            && !lf.invalid_check_retry_delays
            && !lf.check_policy_without_command
    );
    assert!(team_step_entry_skip_target_valid(false, true, 4));
    assert!(!team_step_entry_skip_target_valid(false, true, 0));
    assert_eq!(
        team_step_entry_check_verdict(4, true, true, true, false, false),
        TeamStepEntryCheckVerdict::SkipInvalid
    );
    assert!(team_step_timeout_valid(3, Some(60), true, true));
    assert!(!team_step_timeout_valid(3, Some(0), true, true));

    // 6. setting_values.rs & tool_policy/arguments.rs
    assert_eq!(
        setting_lookup_alias("default_permission_modes"),
        SettingLookupAlias::DefaultPermissionModes
    );
    assert!(setting_lookup_uses_map(AcceptsKindTag::ByProvider));
    assert!(!setting_lookup_uses_map(AcceptsKindTag::ByFolder));
    assert_eq!(
        setting_as_meant_action(AcceptsKindTag::Number, "null"),
        SettingAsMeantAction::ToNull
    );
    assert_eq!(
        setting_as_meant_action(AcceptsKindTag::Model, "opus"),
        SettingAsMeantAction::KeepString
    );
    assert_eq!(
        setting_shown_mode(AcceptsKindTag::VariablesByProvider, true),
        SettingShownMode::VariableNamesByProvider
    );
    assert_eq!(raw_setting_shown_mode_tag(99, true), 1);
    assert!(setting_with_value_overlays(AcceptsKindTag::ByFolder, true));
    assert!(setting_clear_is_empty_object(AcceptsKindTag::Variables));
    assert!(!called_through_is_clear("tools_more", false, true));
    assert!(called_through_is_clear("notes_save", false, true));
    assert_eq!(
        tool_arg_decode_string_action(true, true, true, 1),
        ToolArgDecodeAction::KeepString
    );
    assert_eq!(
        tool_arg_decode_string_action(false, true, false, 1),
        ToolArgDecodeAction::UseParsedArray
    );
}

#[test]
fn abi_v13_batch11_search_likeness_ideas_missing_links_notices_router() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 13);

    // 1. app_map/search.rs (f64 + suffix stem + stop words)
    assert_eq!(app_map_stem_len("running"), 4);
    assert_eq!(app_map_stem_len("roles"), 3);
    assert_eq!(app_map_stem_len("set"), 3);
    assert_eq!(app_map_word_nearness("pause", "pause"), 1.0);
    assert_eq!(app_map_word_nearness("pausing", "paused"), 0.9);
    assert_eq!(app_map_word_nearness("autom", "automate"), 0.7);
    assert_eq!(app_map_word_nearness("auto", "automations"), 0.0);
    assert!(app_map_is_empty_word("settings"));
    assert!(!app_map_is_empty_word("pause"));
    assert!(app_map_is_object_stem("rol"));
    assert_eq!(app_map_adjust_score(10.0, true, true, true), 7.0);
    assert_eq!(app_map_worth_showing_threshold(10.0), 5.5);

    // 2. text_likeness.rs (f64 Dice similarity)
    assert_eq!(text_likeness_dice(0.0, 0.0, 0.0), 0.0);
    assert_eq!(text_likeness_dice(1.0, 2.0, 2.0), 0.5);
    assert!(text_likeness_is_alike(0.35));
    assert!(!text_likeness_is_alike(0.34));
    assert!(text_likeness_word_min_ok(3));
    assert!(!text_likeness_word_min_ok(2));

    // 3. ideas/rules.rs & ideas/types.rs
    assert!(idea_state_is_set_aside(IdeaStateTag::Later));
    assert!(!idea_state_is_set_aside(IdeaStateTag::Open));
    assert!(idea_actor_can_write(IdeaActorTag::OnTheirWords));
    assert!(!idea_actor_can_write(IdeaActorTag::Agent));
    assert_eq!(
        idea_check_change(IdeaActorTag::Agent, false),
        IdeaCheckVerdict::NotYours
    );
    assert_eq!(raw_idea_check_change_tag(99, false), 1);
    assert_eq!(
        idea_check_deletion(IdeaActorTag::Person, true),
        IdeaCheckVerdict::NotNow
    );
    assert_eq!(
        idea_check_return(true, IdeaActorTag::Person, false),
        IdeaCheckVerdict::NotNow
    );
    let sp = idea_change_state_plan(IdeaStateTag::Open, IdeaStateTag::Later, true, false);
    assert_eq!(sp.status, 0);
    assert!(sp.set_why_later && !sp.set_why_dropped);
    let rp = idea_rewrite_plan(false, true, false, true, true, true);
    assert!(!rp.noop && rp.next_is_by_hand && rp.before_action == 1);
    assert_eq!(
        idea_lost_ticket_state(IdeaStateTag::Ticket, true),
        IdeaStateTag::Ticket
    );
    assert_eq!(
        idea_lost_ticket_state(IdeaStateTag::Ticket, false),
        IdeaStateTag::Open
    );

    // 4. tool_policy/missing.rs
    assert!(tool_writes_memory("memory_save"));
    assert!(!tool_writes_memory("memory_list"));
    assert!(tool_is_team_member_tool("team_complete_step"));
    assert_eq!(
        tool_place_of_groups(ToolPolicyDecisionSource::Folder, true),
        0
    );
    let vm = tool_why_missing(
        AgentKind::Worker,
        ToolPolicyMissingInput {
            tool: "agents_save",
            archived: false,
            has_limits: false,
            limits_allows_tool: false,
            ask_user_enabled: true,
            memory_mode_tag: 4,
            reads_named_memory: false,
            in_team_run: false,
            group_allowed_mask: 0,
            group_non_default_mask: 0,
        },
    );
    assert_eq!(vm.code, ToolMissingCode::NotForKind);
    assert_eq!(vm.action, Some(AgentAction::SetUpAgents));
    assert_eq!(raw_tool_why_missing_kind_tag(99, "backlog_list"), 9);
    assert_eq!(
        tool_why_no_browser(false, false, true),
        ToolMissingCode::NeverInRestrictedRun
    );

    // 5. knowledge/prompt_links.rs
    assert_eq!(
        prompt_link_at("hi {{ Prompt : my-name }} ok", 3),
        Some((14, 23, 25))
    );
    assert_eq!(prompt_link_at("{{prompt:a{b}}", 0), None);
    let fi = prompt_fence_line_info("```rust");
    assert_eq!(fi.ticks, 3);
    assert!(fi.opens_fence && !fi.all_ticks && !fi.has_trailing_tick);
    assert!(prompt_check_filled_chars(1_000_000, 0));
    assert!(!prompt_check_filled_chars(1_000_000, 1));
    assert_eq!(prompt_chain_find_loop([1, 2, 3, 2], 4), Some((1, 3)));
    assert_eq!(prompt_chain_find_loop([1, 2, 3, 4], 4), None);

    // 6. notices/words.rs
    let sample = "agent agt-0f8fad5b-d9cb-469f-a165-70867728950e failed";
    assert!(notice_is_uuid_at(sample.as_bytes(), 10));
    assert_eq!(notice_next_uuid_span(sample), Some((6, 46)));
    let ag = notice_agents_together_plan(4, 1);
    assert!(ag.is_needs_you && ag.title_variant == 2 && ag.waiting == 1 && ag.done == 3);
    let lc = notice_long_command_parts(7_500_000);
    assert_eq!((lc.hours, lc.minutes, lc.variant), (2, 5, 2));
    assert_eq!(notice_provider_display_tag("openai_compat"), 4);
    assert_eq!(notice_turn_mode_tag(6), 1);
    assert_eq!(notice_run_what_tag(0, Some(8)), 11);
    assert_eq!(notice_failed_review_what_tag(3, false), 1);

    // 7. teams/router.rs
    assert_eq!(
        team_router_best_edge(&[false, true, true, true], &[10, 2, 2, 5]),
        Some((3, 5))
    );
    assert_eq!(team_router_best_edge(&[true, true], &[2, 2]), Some((0, 2)));
    assert_eq!(
        team_router_check_assign_step(true, false, false, false, 2, false),
        TeamAssignVerdict::AmbiguousBranchLabel
    );
    assert_eq!(
        team_router_validate_message(false, false, true, true, false, false, true),
        TeamMessageRouteVerdict::Allowed
    );
}

#[test]
fn abi_v14_batch12_documents_secrets_folders_variables_memory_lessons_roles_closing_hub() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 14);

    // 1. ops/documents.rs
    assert_eq!(doc_scope_from_str_tag("app"), Some(0));
    assert_eq!(doc_scope_from_str_tag("project"), Some(1));
    assert_eq!(doc_scope_from_str_tag("global"), None);
    assert_eq!(doc_mime_from_str_tag("markdown"), Some(0));
    assert_eq!(doc_mime_from_str_tag("other"), Some(6));
    assert_eq!(doc_mime_from_str_tag("unknown"), None);
    assert_eq!(classify_document_mime_tag("docs/a.MDX"), 0);
    assert_eq!(classify_document_mime_tag(".gitignore"), 6);
    assert_eq!(shown_media_type_tag("site/Page.HTML"), Some(0));
    assert_eq!(shown_media_type_tag("a.md"), None);
    assert_eq!(
        validate_document_title_trimmed(""),
        CharLimitVerdict {
            status: CharLimitStatus::Empty,
            char_count: 0,
        }
    );
    assert_eq!(
        validate_document_title_trimmed("café"),
        CharLimitVerdict {
            status: CharLimitStatus::Ok,
            char_count: 4,
        }
    );

    // 2. ops/secrets.rs (CM-84 / CM-85)
    assert_eq!(secret_scope_from_str_tag("global"), Some(0));
    assert_eq!(secret_scope_from_str_tag("project"), Some(1));
    assert_eq!(secret_scope_from_str_tag("other"), None);
    assert_eq!(is_sensitive_path_checked("~/.ssh/config"), Some(true));
    assert_eq!(
        is_sensitive_path_checked("home/.config/gh/hosts.yml"),
        Some(true)
    );
    assert_eq!(
        is_sensitive_path_checked("web/locales/en/auth.json"),
        Some(false)
    );
    assert_eq!(is_sensitive_path_checked("templates/.env"), Some(true));
    assert_eq!(
        is_sensitive_path_checked(&"x".repeat(600)),
        None,
        "filenames > 512B cleanly request fallback"
    );

    // 3. ops/command_folders.rs
    assert_eq!(
        command_folder_find_verdict(2, true),
        CommandFolderFindVerdict::AmbiguousPathVsName
    );
    assert_eq!(
        command_folder_overflow(35),
        ListOverflowPlan { named: 30, more: 5 }
    );
    assert_eq!(
        command_folder_place_verdict(false, true, true, true, false),
        CommandFolderPlaceVerdict::SelfCycle
    );

    // 4. variables.rs
    assert_eq!(variable_to_tag(true, false), VariableToTag::Proposed);
    assert_eq!(variable_to_tag(false, false), VariableToTag::Written);
    assert_eq!(variable_to_tag(true, true), VariableToTag::Nothing);
    assert_eq!(variable_without_number_len("API_KEY20"), 7);
    assert!(variable_sounds_secret("accessToken"));
    assert!(variable_sounds_secret("JWTToken"));
    assert!(!variable_sounds_secret("MAX_TOKENS"));
    assert!(!variable_sounds_secret("MONKEY2"));
    assert_eq!(
        variable_keep_field_action("name", 2, true),
        VariableKeepFieldAction::KeepString
    );
    assert_eq!(
        variable_keep_field_action("extra", 0, false),
        VariableKeepFieldAction::RedactBoth
    );

    // 5. knowledge/memory_text.rs
    assert_eq!(utf8_first_chars_end("aé!", 2), 3);
    assert_eq!(utf8_last_chars_start("aé!", 2), 1);
    assert_eq!(
        memory_edit_find_unique("aaa", "aa"),
        MemoryEditFind::Ambiguous
    );
    assert_eq!(
        memory_edit_find_unique("hello world", "world"),
        MemoryEditFind::Unique(6)
    );
    assert_eq!(memory_around_plan("hi", 2, 1), None);
    let plan = memory_around_plan("hello world", 6, 11).unwrap();
    assert!(!plan.elided && plan.before_start == 0 && plan.after_end == 11);
    assert_eq!(
        memory_beginning_cut("short"),
        MemoryBeginningCut {
            shown_end: 5,
            truncated: false,
        }
    );

    // 6. knowledge/render.rs & knowledge/lessons.rs
    assert!(is_lessons_note("global/conventions", "user-lessons"));
    assert!(!is_lessons_note("project/conventions", "user-lessons"));
    assert!(lesson_matches_render(1, 1, true));
    assert!(!lesson_matches_render(99, 1, true));
    assert!(lesson_validate_excerpts_count(2));
    assert!(!lesson_validate_excerpts_count(3));
    assert!(lesson_time_counts(1, Some(100), 101));
    assert!(!lesson_time_counts(1, Some(100), 100));
    assert!(!lesson_time_counts(99, None, 100));
    assert_eq!(
        lesson_suggest_plan(0, 1, 0, true, 2),
        Some(LessonSuggestPlan {
            target_is_repeats: false,
            next_recurrence: 2,
            next_repeats: 0,
        })
    );
    assert_eq!(lesson_suggest_plan(99, 1, 0, false, 1), None);
    assert!(lesson_decide_applies(0, 1));
    assert!(!lesson_decide_applies(99, 1));
    assert!(lesson_known_rank(true, 1) < lesson_known_rank(true, 0));

    // 7. roles/{usage,own}.rs, closing.rs, hub/{rules,template_setup}.rs
    assert!(role_use_is_agent(0));
    assert!(!role_use_is_agent(99));
    assert_eq!(
        role_uses_overflow(15),
        ListOverflowPlan { named: 10, more: 5 }
    );
    assert_eq!(
        role_refuse_edit_verdict(1, false, false, true),
        RoleRefuseEditVerdict::OtherProjectUse
    );
    assert!(role_check_points_count(20));
    assert!(!role_check_point_trimmed("a\u{0085}b"));
    assert!(role_check_point_trimmed("a\u{00a0}b"));
    assert_eq!(
        role_check_portrait(3, false),
        RolePortraitVerdict::RefuseTemplate
    );
    assert!(closing_refuse_return(3));
    assert!(!closing_refuse_return(99));
    assert!(closing_has_something_to_save(5, 4));
    assert!(!closing_has_something_to_save(4, 4));
    assert!(hub_template_desc_ok("good"));
    assert_eq!(hub_utilisation_total_ms(u64::MAX, 10), u64::MAX);
    assert_eq!(hub_utilisation_percent_x10(1.0, 2.0), 500.0);
    assert!(hub_template_is_exact_secret_ref("{{secret:API_KEY}}"));
    assert!(!hub_template_is_exact_secret_ref("{{secret: API_KEY}}"));
}

#[test]
fn abi_v15_batch13_bug_reports_errors_triggers_tasks_backlog_portraits_roles_folders_defaults() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 15);

    // 1. bug_reports/{mod,rules}.rs
    assert!(!bug_standing_is_settled(0));
    assert!(!bug_standing_is_settled(2));
    assert!(bug_standing_is_settled(3));
    assert!(bug_standing_is_settled(4));
    assert_eq!(bug_report_standing(1, false, false), 1);
    assert_eq!(bug_report_standing(1, true, false), 2);
    assert_eq!(bug_report_standing(1, true, true), 3);
    assert_eq!(
        bug_report_met_again(2, false, false, Some(100), None, 100),
        1
    );
    assert_eq!(
        bug_report_met_again(2, false, false, Some(99), None, 100),
        2
    );
    assert_eq!(bug_report_met_again(2, false, false, None, None, 100), 2);
    assert_eq!(
        bug_report_check_ticket(3, false),
        BugCheckTicketVerdict::Settled
    );
    assert_eq!(
        bug_report_check_ticket(1, true),
        BugCheckTicketVerdict::AlreadyHasTicket
    );
    assert_eq!(
        bug_check_title_trimmed("abcd"),
        BugTitleVerdict {
            status: BugTitleStatus::TooShort,
            char_count: 4,
        }
    );
    assert_eq!(
        bug_check_title_trimmed("café!"),
        BugTitleVerdict {
            status: BugTitleStatus::Ok,
            char_count: 5,
        }
    );
    assert_eq!(
        bug_check_part_trimmed("", true),
        CharLimitVerdict {
            status: CharLimitStatus::Empty,
            char_count: 0,
        }
    );
    assert_eq!(
        bug_check_part_trimmed("", false),
        CharLimitVerdict {
            status: CharLimitStatus::Ok,
            char_count: 0,
        }
    );
    assert_eq!(
        bug_settle_plan(2, 3, true, 0, false).verdict,
        BugSettleVerdict::RefuseAgentReopen
    );
    assert_eq!(
        bug_settle_plan(2, 3, true, 1, false).verdict,
        BugSettleVerdict::RefuseClosedByPerson
    );
    assert_eq!(
        bug_settle_plan(2, 3, true, 1, true),
        BugSettlePlan {
            verdict: BugSettleVerdict::Ok,
            note_required: false,
            is_reopen: false,
            clears_ticket: true,
        }
    );
    let long_err = "é".repeat(305);
    assert_eq!(bug_error_truncate_end(&long_err), 600);

    // 2. error_log/{mod,waiting}.rs
    assert_eq!(error_kind_parse_tag("mcp_server"), Some(2));
    assert_eq!(error_kind_parse_tag("engine"), Some(8));
    assert_eq!(error_kind_parse_tag("nope"), None);
    assert_eq!(error_category_of_tag(1, "invalid input"), 3);
    assert_eq!(error_category_of_tag(1, "confirmation required"), 2);
    assert_eq!(error_category_of_tag(0, "retry"), 1);
    assert_eq!(error_category_of_tag(8, "warning"), 1);
    assert_eq!(error_category_of_tag(8, "retry"), 0);
    assert_eq!(
        error_waiting_keep_action(false, 500),
        ErrorWaitingKeepAction::OverflowMore
    );
    assert_eq!(error_waiting_drain_count(4, 3), 2);
    assert!(error_waiting_is_more(8, "error_log"));
    assert!(!error_waiting_is_more(1, "error_log"));

    // 3. triggers/{keeping,template,events}.rs
    assert!(trigger_brings_somebody_new(false, true, false));
    assert!(trigger_origin_is_chained(true));
    assert_eq!(
        trigger_refuse_others_verdict(false, false, 2),
        TriggerKeepVerdict::NotOwnOrLeader
    );
    assert_eq!(
        trigger_refuse_run_verdict(false, true, 2, true, true),
        TriggerRunVerdict::NeedsUserConsent
    );
    assert_eq!(
        trigger_refuse_for_itself_verdict(3, false),
        TriggerSelfSaveVerdict::EphemeralCannotKeep
    );
    assert_eq!(
        trigger_save_consent_mode(true, true, true, true, false, true),
        TriggerSaveConsentMode::ForcePendingDisabled
    );
    assert_eq!(
        trigger_template_next_token("hi {{ event.title }}!"),
        TriggerTemplateToken::ClosedPlaceholder { open: 3, close: 18 }
    );
    assert_eq!(
        trigger_var_classify("event.title"),
        TriggerVarKind::EventField { path_offset: 6 }
    );
    assert_eq!(trigger_var_classify("event."), TriggerVarKind::Unknown);
    assert_eq!(
        trigger_var_classify("payload."),
        TriggerVarKind::PayloadField { path_offset: 8 }
    );
    assert!(trigger_event_is_unwanted(true, true, false));
    assert!(trigger_bucket_is_ready(5000, 1000, 6000));
    assert!(!trigger_bucket_is_ready(10, u64::MAX - 5, u64::MAX));
    assert!(trigger_event_in_bucket(u64::MAX, u64::MAX - 5, 10));

    // 4. assistant/tasks.rs, backlog/{activity,ticket_choice,roadmap}.rs
    assert!(assistant_needs_consent_to_give_tasks(0, false));
    assert!(assistant_task_is_recent(100, 200));
    assert_eq!(assistant_task_free_index(3, 0), None);
    assert_eq!(assistant_task_free_index(5, 3), Some(2));
    assert_eq!(assistant_task_wait_minutes(60_101, 100), 2);
    assert_eq!(
        ticket_activity_tag(true, false, false, false, false, false, true, 2),
        7
    );
    assert!(ticket_choice_clears_effort(true, true, true, true, false));
    assert!(ticket_choice_is_replaced(
        true, false, false, false, false, false, true
    ));
    assert!(roadmap_shipped_within(Some(100), 200, 100));
    assert_eq!(roadmap_pace_per_week(5), 2.5);
    assert!(roadmap_can_project_finish(2, 2.5));
    assert_eq!(roadmap_saturating_add_ms(u64::MAX - 5, 100), u64::MAX);

    // 5. looks/portraits.rs, roles/mod.rs, folder_words.rs, ops/defaults.rs
    assert!(is_portrait_of_set("software-architect"));
    assert!(is_portrait_of_set("operations-and-logistics"));
    assert!(!is_portrait_of_set("nonexistent"));
    assert_eq!(role_section_tag(false, 0), 4);
    assert!(role_is_retired(true, false));
    assert!(role_is_offered(false, false, false));
    assert!(folder_is_named_plain_ascii(
        "open ~/work/shop",
        "/opt/dev/work/shop",
        Some("/opt/dev")
    ));
    assert!(!folder_is_named_plain_ascii(
        "open shop.old",
        "/opt/dev/shop",
        None
    ));
    assert!(default_is_name_ascii("db.password-1_a"));
    assert_eq!(
        default_classify_inside_ascii("PW:-?secret"),
        DefaultInsidePlan::ExpandDefault {
            name_end: 2,
            text_start: 4,
        }
    );
    assert_eq!(
        default_classify_inside_ascii("PW:?err"),
        DefaultInsidePlan::KeepNameOnly { name_end: 2 }
    );
}

#[test]
fn abi_v16_batch14_checks_settle_incidents_wakes_and_updates() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 18);

    // Batch 10 / 11 updates (#140, #141)
    let lf = team_step_check_limits_flags(4, false, false, false, true, false, None, None);
    assert!(!lf.await_check_unsupported && !lf.check_unsupported);
    assert!(
        lf.check_recovery_without_typed_command
            && lf.invalid_check_retry_delays
            && lf.check_policy_without_command
    );
    assert_eq!(notice_run_what_tag(0, Some(9)), 13);
    assert_eq!(notice_run_what_tag(4, Some(9)), 0);

    // 1. teams/checks.rs
    assert!(check_recovery_policy_valid(&[]));
    assert!(check_recovery_policy_valid(&[1, 60, 86_400]));
    assert!(!check_recovery_policy_valid(&[0]));
    assert!(!check_recovery_policy_valid(&[86_401]));
    assert!(!check_recovery_policy_valid(&[1; 9]));
    assert!(check_disposition_is_conclusive(0));
    assert!(check_disposition_is_conclusive(1));
    assert!(!check_disposition_is_conclusive(2));
    assert_eq!(check_record_classify(0, Some(0)), 0);
    assert_eq!(check_record_classify(0, Some(1)), 6);
    assert_eq!(check_record_classify(1, Some(75)), 2);
    assert_eq!(check_record_classify(1, Some(76)), 3);
    assert_eq!(check_record_classify(1, Some(42)), 1);
    assert_eq!(check_record_classify(1, Some(126)), 6);
    assert_eq!(check_record_classify(2, None), 4);
    assert_eq!(check_record_classify(3, None), 5);
    assert!(!check_record_passed(0, Some(2)));
    assert!(check_record_passed(1, Some(0)));
    assert!(check_record_passed(0, None));
    assert_eq!(check_record_disposition_for_policy(false, 0, Some(0)), None);
    assert_eq!(
        check_record_disposition_for_policy(true, 1, Some(75)),
        Some(2)
    );

    // 2. teams/settle.rs & teams/run_types.rs
    assert!(settle_check_record_should_hold(true, Some(2)));
    assert!(settle_check_record_should_hold(true, None));
    assert!(!settle_check_record_should_hold(true, Some(0)));
    assert!(!settle_check_record_should_hold(false, None));
    assert!(team_step_attempt_waits_for_person(false, false, 3, Some(1)));
    assert!(team_step_attempt_waits_for_person(false, false, 3, Some(9)));
    assert!(!team_step_attempt_waits_for_person(
        false,
        false,
        3,
        Some(4)
    ));

    // 3. run_incidents.rs
    assert_eq!(incident_condition_from_held_check(0, false), None);
    assert_eq!(incident_condition_from_held_check(2, false), Some(3));
    assert_eq!(incident_condition_from_held_check(3, false), Some(4));
    assert_eq!(incident_condition_from_held_check(4, false), Some(6));
    assert_eq!(incident_condition_from_held_check(5, false), Some(5));
    assert_eq!(incident_condition_from_held_check(6, false), Some(7));
    assert_eq!(incident_condition_from_held_check(2, true), None);
    assert!(run_incident_id_valid("step:att_1.a-Z9"));
    assert!(!run_incident_id_valid(""));
    assert!(!run_incident_id_valid("bad/path"));
    assert!(!run_incident_id_valid(&"a".repeat(129)));
    assert!(run_incident_is_open(3));
    assert!(!run_incident_is_open(8));
    assert!(run_incident_accepts(3, true, 5, 6));
    assert!(!run_incident_accepts(8, true, 5, 6));
    assert!(run_incident_can_deliver_again(3, 0, None, 0));
    assert!(!run_incident_can_deliver_again(3, 3, None, 1_000_000));
    assert!(!run_incident_can_deliver_again(3, 1, Some(500_000), 1_000));
    assert!(run_incident_can_deliver_again(3, 1, Some(1_000), 301_000));

    // 4. wakes.rs
    assert_eq!(wake_source_flags_mask(20), 256);
    assert_eq!(wake_source_flags_mask(23), 0);
    assert!(wake_lets_queue_go(false, false, 10, true, false, false));
    assert!(!wake_lets_queue_go(true, false, 0, true, true, true));
    assert!(wake_has_agent_go_on(false, false, 4, true));
    assert!(!wake_has_agent_go_on(false, false, 18, true));
    assert!(wake_begins_at_once(false, 1, true, false));
    assert!(!wake_begins_at_once(true, 1, true, false));
    assert!(wake_is_wanted_since(false, false, 0, true, None, 100, 50));
    assert!(!wake_is_wanted_since(false, false, 20, true, None, 100, 50));
}

#[test]
fn batch15_abi_v18_parity() {
    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 18);

    assert!(aq_kova_bridge::delegation_state_is_final(6));
    assert_eq!(aq_kova_bridge::delegation_state_next_mask(0, 0), 62);
    assert_eq!(aq_kova_bridge::delegation_state_next_mask(2, 1), 256);
    assert_eq!(aq_kova_bridge::epic_run_free_places(3, 1), 2);
    assert_eq!(aq_kova_bridge::epic_run_how_long_minutes(60_001, 0), 2);
    assert!(aq_kova_bridge::epic_ticket_activity_is_live(3));
    assert!(aq_kova_bridge::epic_word_is_epic_token(b"epics"));
    assert_eq!(
        aq_kova_bridge::session_fork_begins_with(true, true, false, true, true, true),
        1
    );
    assert!(aq_kova_bridge::session_lineage_is_successor(0));
    assert!(aq_kova_bridge::team_scope_valid(2, false, true));
    assert_eq!(
        aq_kova_bridge::team_run_spend_shown_cents(100, 5_000_000_000, 100, false),
        101
    );
    assert_eq!(aq_kova_bridge::team_flag_text_bool_tag(b"TrUe"), 1);
    assert!(aq_kova_bridge::team_lead_calls_person(
        true, false, 1, 1000, 601_000
    ));
    assert_eq!(
        aq_kova_bridge::team_lint_header_flags(true, true, 0, 0, 11),
        15
    );
    assert!(aq_kova_bridge::team_warn_shared_tree_needed(2));
    assert_eq!(aq_kova_bridge::team_flag_command_kind(b"mcp.team_save"), 1);
    assert_eq!(aq_kova_bridge::notice_utf16_len_verdict(300), 1);
    assert_eq!(aq_kova_bridge::notice_setting_key_tag(b"quiet_hours"), 10);
    assert!(aq_kova_bridge::setup_encoded_path_key_valid(b"x:deadBEEF"));
    assert!(aq_kova_bridge::setup_ledger_is_fresh_clean(
        true, false, false, false, false, 0, 0, 0
    ));
    assert_eq!(
        aq_kova_bridge::backlog_why_not_next(false, true, false, false, false, false),
        2
    );
    assert_eq!(
        aq_kova_bridge::backlog_responsible_role(true, false, true, false),
        1
    );
    assert_eq!(
        aq_kova_bridge::trigger_stands_still(false, true, 500, 499),
        2
    );
    assert!(aq_kova_bridge::trigger_built_in_field_editable(b"schedule"));
    assert_eq!(aq_kova_bridge::trigger_filter_operator(b"startsWith"), 3);
    assert_eq!(
        aq_kova_bridge::mcp_server_name_check(b"AgentsQuarters_x"),
        2
    );
    assert_eq!(aq_kova_bridge::knowledge_working_dir_check(b"a/../b"), 3);
    assert!(aq_kova_bridge::lesson_review_line_valid(160, false));
    assert_eq!(
        aq_kova_bridge::ops_code_end_of_text(br#"abc\"def"#, b'"', true),
        3
    );
    assert_eq!(
        aq_kova_bridge::ops_code_end_of_text(br#"abc"def"#, b'"', false),
        3
    );
    assert!(aq_kova_bridge::ops_cut_has_sealed_token(
        b"tok eyJabcdefghij.0123456789abcdef.sig"
    ));
    assert!(aq_kova_bridge::ops_key_block_is_header(
        b"Proc-Type: 4,ENCRYPTED"
    ));
    assert!(aq_kova_bridge::ops_named_is_simple_placeholder(b"$DB_PASS"));
    assert!(aq_kova_bridge::ops_telling_has_login(
        b"postgres://u:p@host/db"
    ));
    assert_eq!(
        aq_kova_bridge::wake_batch_report_deadline(true, 1000, 2999, 1, false),
        3000
    );
    assert_eq!(
        aq_kova_bridge::project_folder_claim_strength(true, false, true),
        4
    );
    assert!(aq_kova_bridge::kept_out_contains_not_kept(
        b"a (not kept) b"
    ));
}

#[test]
fn r1_r2_audit_fixes_parity_and_scaling() {
    use std::time::Instant;

    // R1-11 + R2-04 + R2 supplemental: canonical WakeSource, TicketActivity, ScopeKind, TroubleKind
    assert_eq!(
        aq_kova_bridge::note_scope_kind_to_scope_tag(aq_kova_bridge::NoteScopeKindTag::Agent),
        Some(aq_kova_bridge::SettingScopeKind::Agent as u8)
    );
    assert_eq!(aq_kova_bridge::SettingScopeKind::Role as u8, 3);
    assert_eq!(aq_kova_bridge::SettingScopeKind::Agent as u8, 4);
    assert_eq!(
        aq_kova_bridge::setting_hold_at(
            aq_kova_bridge::AgentKind::ProjectOrchestrator,
            aq_kova_bridge::SettingScopeKind::Agent,
        ),
        aq_kova_bridge::HoldDecision::Leads
    );
    assert_eq!(
        aq_kova_bridge::setting_hold_at(
            aq_kova_bridge::AgentKind::ProjectOrchestrator,
            aq_kova_bridge::SettingScopeKind::Role,
        ),
        aq_kova_bridge::HoldDecision::NoneRoleOrTask
    );
    // WakeSource::Mail == 2, DecisionAnswer == 3, TeamMessage == 10 across batch14 and batch15
    assert!(aq_kova_bridge::wake_batch_is_agent_mail(2, true));
    assert!(!aq_kova_bridge::wake_batch_is_agent_mail(11, true));
    assert!(aq_kova_bridge::wake_batch_past_stop_goes_along(
        false, 3, true, true, false, false
    ));
    assert!(aq_kova_bridge::wake_batch_past_stop_goes_along(
        false, 10, false, false, false, true
    ));
    // TicketActivity composition (batch13 -> batch15)
    let working_tag =
        aq_kova_bridge::ticket_activity_tag(true, true, false, false, false, false, true, 0);
    let waits_others_tag =
        aq_kova_bridge::ticket_activity_tag(true, false, false, false, false, true, true, 0);
    let waits_answer_tag =
        aq_kova_bridge::ticket_activity_tag(true, false, false, false, true, false, true, 0);
    let nobody_tag =
        aq_kova_bridge::ticket_activity_tag(true, false, false, false, false, false, false, 0);
    assert!(aq_kova_bridge::epic_ticket_activity_is_live(working_tag));
    assert!(aq_kova_bridge::epic_ticket_activity_is_live(
        waits_others_tag
    ));
    assert!(!aq_kova_bridge::epic_ticket_activity_is_live(
        waits_answer_tag
    ));
    assert!(aq_kova_bridge::epic_ticket_is_to_begin(1, nobody_tag));
    assert!(!aq_kova_bridge::epic_ticket_is_to_begin(1, working_tag));
    // TroubleKind composition (batch15 -> batch6 trouble_kind_flags)
    let t_ans =
        aq_kova_bridge::epic_ticket_trouble_stage1(false, true, false, 1, false, false, false);
    assert_eq!(t_ans, aq_kova_bridge::TroubleKindTag::Answer as u8);
    assert_eq!(aq_kova_bridge::raw_trouble_kind_flags_tag(t_ans), 1);
    let t_stopped =
        aq_kova_bridge::epic_ticket_trouble_stage2(1, false, false, false, false, false, false);
    assert_eq!(t_stopped, aq_kova_bridge::TroubleKindTag::Stopped as u8);
    assert_eq!(aq_kova_bridge::raw_trouble_kind_flags_tag(t_stopped), 6);
    let t_too_often = aq_kova_bridge::epic_ticket_trouble_queued(
        0,
        false,
        aq_kova_bridge::NeedsWordTag::None,
        true,
        false,
        false,
        false,
    );
    assert_eq!(t_too_often, aq_kova_bridge::TroubleKindTag::TooOften as u8);
    assert_eq!(aq_kova_bridge::raw_trouble_kind_flags_tag(t_too_often), 6);
    // R2-04 Part B: NeedsWord::ManyTurns vs NeedsWord::Consent vs None discrimination
    let t_needs_word = aq_kova_bridge::epic_ticket_trouble_queued(
        0,
        false,
        aq_kova_bridge::NeedsWordTag::ManyTurns,
        true,
        true,
        false,
        true,
    );
    assert_eq!(
        t_needs_word,
        aq_kova_bridge::TroubleKindTag::NeedsWord as u8
    );
    assert_eq!(aq_kova_bridge::raw_trouble_kind_flags_tag(t_needs_word), 2);
    let t_consent = aq_kova_bridge::epic_ticket_trouble_queued(
        0,
        false,
        aq_kova_bridge::NeedsWordTag::Consent,
        true,
        true,
        false,
        true,
    );
    assert_eq!(t_consent, aq_kova_bridge::TroubleKindTag::Consent as u8);
    assert_eq!(aq_kova_bridge::raw_trouble_kind_flags_tag(t_consent), 1);
    assert_eq!(
        aq_kova_bridge::epic_ticket_trouble_queued(
            0,
            true,
            aq_kova_bridge::NeedsWordTag::Consent,
            false,
            false,
            false,
            false,
        ),
        aq_kova_bridge::TroubleKindTag::TakenBack as u8
    );
    assert_eq!(
        aq_kova_bridge::epic_ticket_trouble_queued(
            1,
            false,
            aq_kova_bridge::NeedsWordTag::Consent,
            false,
            false,
            false,
            false,
        ),
        255
    );
    // Adversarial nonzero needs_word_tag fails closed to TroubleKindTag::NeedsWord (12)
    assert_eq!(
        aq_kova_bridge::raw_epic_ticket_trouble_queued(0, false, 99, false, false, false, false),
        aq_kova_bridge::TroubleKindTag::NeedsWord as u8
    );

    // R1-17 + R3-04: 100% backward compat with legacy (len<=256, |raw_exp|<=10000) AND strict idempotence
    let nines_256 = "9".repeat(256);
    let nines_267 = "9".repeat(267);
    let nines_268 = "9".repeat(268);
    let neg_nines_255 = format!("-{}", "9".repeat(255));
    let max_legacy_exp = format!("1{}e10000", "2".repeat(248));
    for (raw, expected) in [
        ("1e10000", "1e10000"),
        ("1.2e10000", "1.2e10000"),
        ("12e9999", "1.2e10000"),
        ("12e10000", "1.2e10001"),
        ("123e9999", "1.23e10001"),
        ("12e-10000", "1.2e-9999"),
        ("1.2e-10000", "1.2e-10000"),
        ("1e-10000", "1e-10000"),
        ("-12.3e40", "-1.23e41"),
        ("1e10256", "1e10256"),
        ("1.2e10256", "1.2e10256"),
        ("12e10255", "1.2e10256"),
        ("1e-10256", "1e-10256"),
        ("1.2e-10256", "1.2e-10256"),
    ] {
        let c1 = aq_kova_bridge::canonicalize_decimal_lexeme(raw).expect(raw);
        assert_eq!(c1, expected, "canonical value mismatch for {raw}");
        let c2 = aq_kova_bridge::canonicalize_decimal_lexeme(&c1).expect(&c1);
        assert_eq!(c1, c2, "idempotence failed for {raw}");
    }
    for raw in [
        nines_256.as_str(),
        neg_nines_255.as_str(),
        max_legacy_exp.as_str(),
        nines_267.as_str(),
    ] {
        let c1 = aq_kova_bridge::canonicalize_decimal_lexeme(raw).expect(raw);
        let c2 = aq_kova_bridge::canonicalize_decimal_lexeme(&c1).expect(&c1);
        assert_eq!(
            c1,
            c2,
            "long-token idempotence failed for len={}",
            raw.len()
        );
    }
    assert!(aq_kova_bridge::canonicalize_decimal_lexeme("12e10256").is_err());
    assert!(aq_kova_bridge::canonicalize_decimal_lexeme("1e10257").is_err());
    assert!(aq_kova_bridge::canonicalize_decimal_lexeme("0.1e-10256").is_err());
    assert!(aq_kova_bridge::canonicalize_decimal_lexeme("1e-10257").is_err());
    assert!(aq_kova_bridge::canonicalize_decimal_lexeme(&nines_268).is_err());
    assert!(aq_kova_bridge::canonicalize_decimal_lexeme(&format!("1{}", "0".repeat(272))).is_err());

    // R1-18: strict RFC 3629 UTF-8 rejection in JSON string scanner
    assert!(aq_kova_bridge::json_scan_string_end(b"\"caf\xC3\xA9\"", 0).is_some());
    assert!(aq_kova_bridge::json_scan_string_end(b"\"\xE2\x82\xAC\"", 0).is_some());
    assert!(aq_kova_bridge::json_scan_string_end(b"\"\xF0\x9F\x98\x80\"", 0).is_some());
    for bad in [
        &b"\"\x80\""[..],
        &b"\"\xC0\xAF\""[..],
        &b"\"\xE0\x80\xAF\""[..],
        &b"\"\xED\xA0\x80\""[..],
        &b"\"\xED\xBF\xBF\""[..],
        &b"\"\xF0\x80\x80\xAF\""[..],
        &b"\"\xF4\x90\x80\x80\""[..],
        &b"\"\xF5\x80\x80\x80\""[..],
        &b"\"\xC3\""[..],
    ] {
        assert!(
            aq_kova_bridge::json_scan_string_end(bad, 0).is_none(),
            "expected non-UTF-8 rejection for {bad:?}"
        );
    }

    // R1-19: EXHAUSTIVE parity over ALL 1,112,064 Unicode scalars vs Rust char::is_alphanumeric()
    for cp in 0u32..=0x10FFFF {
        if let Some(c) = char::from_u32(cp) {
            assert_eq!(
                aq_kova_bridge::is_unicode_alnum_cp(cp),
                c.is_alphanumeric(),
                "Unicode is_alphanumeric mismatch at U+{cp:04X}"
            );
        } else {
            assert!(!aq_kova_bridge::is_unicode_alnum_cp(cp));
        }
    }

    // R1-20: malformed CSR (unused trailing edges, nonzero row_ptr[0]) rejected with -2
    let mut q = [0usize; 2];
    let mut vis = [0u8; 2];
    let mut hits = [0u8; 2];
    let stop = [0u8; 2];
    assert_eq!(
        aq_kova_bridge::dag_bfs_reach_csr(
            2,
            &[0, 1, 1],
            &[1, 0],
            0,
            &stop,
            &mut q,
            &mut vis,
            &mut hits,
            10,
        ),
        -2
    );
    assert_eq!(
        aq_kova_bridge::dag_bfs_reach_csr(
            2,
            &[1, 1, 2],
            &[1, 0],
            0,
            &stop,
            &mut q,
            &mut vis,
            &mut hits,
            10,
        ),
        -2
    );
    // R1-20 residual: out-of-bounds col_idx in an unreachable/unvisited row -> -2
    let mut q3 = [0usize; 3];
    let mut vis3 = [0u8; 3];
    let mut hits3 = [0u8; 3];
    assert_eq!(
        aq_kova_bridge::dag_bfs_reach_csr(
            3,
            &[0, 0, 0, 1],
            &[99],
            0,
            &[0, 0, 0],
            &mut q3,
            &mut vis3,
            &mut hits3,
            10,
        ),
        -2
    );
    assert_eq!(
        aq_kova_bridge::dag_bfs_reach_csr(
            3,
            &[0, 0, 0, 1],
            &[3],
            0,
            &[1, 0, 0],
            &mut q3,
            &mut vis3,
            &mut hits3,
            0,
        ),
        -2
    );

    // R1-24: MCP URL validation matches Rust char::is_whitespace() || char::is_control()
    for bad_ws in [
        '\u{00A0}', '\u{2003}', '\u{3000}', '\u{2028}', '\u{0085}', '\u{009F}',
    ] {
        let u = format!("https://example.com/a{bad_ws}b");
        assert!(
            !aq_kova_bridge::mcp_is_http_url_valid(u.as_bytes()),
            "expected rejection for U+{:04X}",
            bad_ws as u32
        );
    }
    assert!(aq_kova_bridge::mcp_is_http_url_valid(
        "https://example.com/caf\u{00E9}".as_bytes()
    ));

    // R1-25: escaped JSON key decoding parity (mixed UTF-8 + escapes) and O(N) scaling across 8/16/32 KB
    assert!(aq_kova_bridge::reject_duplicate_json_keys(
        "{\"caf\\u00e9\\n\\uD83D\\uDE00\":1,\"caf\u{00E9}\\u000a\u{1F600}\":2}"
    )
    .is_err());
    assert!(aq_kova_bridge::reject_duplicate_json_keys(
        "{\"caf\\u00e9\\n\\uD83D\\uDE00\":1,\"caf\u{00E9}\\t\u{1F600}\":2}"
    )
    .is_ok());
    for kb in [8usize, 16, 32] {
        let payload = format!(
            "{{\"{}\\n\":1,\"{}\\u000a\":2}}",
            "a".repeat(kb * 1024),
            "a".repeat(kb * 1024)
        );
        let t0 = Instant::now();
        let res = aq_kova_bridge::reject_duplicate_json_keys(&payload);
        let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
        eprintln!("[R1-25 bench] {kb} KB escaped key: {dt_ms:.3} ms");
        assert!(res.is_err(), "duplicate escaped key must be rejected");
        assert!(
            dt_ms < 5.0,
            "R1-25 regression: {kb} KB escaped key took {dt_ms:.3} ms (expected << 1 ms)"
        );
    }
}

#[test]
fn batch16_abi_v19_parity() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert!(abi_version() >= 19);

    // 1. backlog/agent_ticket.rs (Ticket #143 / AG-144)
    assert!(!agent_ticket_kind_allows_card(AgentKind::PersonalAssistant));
    assert!(!agent_ticket_kind_allows_card(
        AgentKind::ProjectOrchestrator
    ));
    assert!(agent_ticket_kind_allows_card(AgentKind::Worker));
    assert!(agent_ticket_kind_allows_card(AgentKind::Ephemeral));
    assert!(!raw_agent_ticket_kind_allows_card(99));
    // ProjectOrchestrator & PersonalAssistant NEVER show sticky card tickets
    assert_eq!(
        select_agent_ticket_source_for_kind(
            AgentKind::ProjectOrchestrator,
            true,
            true,
            true,
            true,
            false,
            true,
            false,
        ),
        AgentTicketSource::None
    );
    assert_eq!(
        select_agent_ticket_source_for_kind(
            AgentKind::PersonalAssistant,
            true,
            true,
            true,
            true,
            false,
            true,
            false,
        ),
        AgentTicketSource::None
    );
    assert_eq!(
        raw_select_agent_ticket_source_for_kind(255, true, true, true, true, false, true, false),
        AgentTicketSource::None
    );
    // Worker & Ephemeral preserve AG-142..AG-146
    assert_eq!(
        select_agent_ticket_source_for_kind(
            AgentKind::Worker,
            true,
            true,
            true,
            true,
            false,
            true,
            false,
        ),
        AgentTicketSource::Taken
    );
    assert_eq!(
        select_agent_ticket_source_for_kind(
            AgentKind::Worker,
            false,
            true,
            true,
            true,
            true,
            true,
            false,
        ),
        AgentTicketSource::Turn
    );
    assert_eq!(
        select_agent_ticket_source_for_kind(
            AgentKind::Worker,
            false,
            true,
            false,
            true,
            true,
            true,
            false,
        ),
        AgentTicketSource::None
    );
    assert_eq!(
        select_agent_ticket_source_for_kind(
            AgentKind::Ephemeral,
            false,
            false,
            false,
            false,
            false,
            true,
            false,
        ),
        AgentTicketSource::MadeFor
    );
    assert_eq!(agent_ticket_part(true, true), 1);
    assert_eq!(agent_ticket_part(true, false), 0);
    assert_eq!(agent_ticket_part(false, true), 0);

    // 2. ids.rs
    assert_eq!(ids_prefixed_kind(b"rst-1"), 0);
    assert_eq!(ids_prefixed_kind(b"tsk-1"), 14);
    assert_eq!(ids_prefixed_kind(b"wt-1"), 22);
    assert_eq!(ids_prefixed_kind(b"tm-1"), 23);
    assert_eq!(ids_prefixed_kind(b"tmr-1"), 25);
    assert_eq!(ids_prefixed_kind(b"wake-1"), 42);
    assert_eq!(ids_prefixed_kind(b"nope"), 255);
    assert!(ids_is_uuid_shape(b"4f7cd2bc-b368-46af-9943-5181ea0602de"));
    assert!(!ids_is_uuid_shape(b"4f7cd2bc-b368-46af-9943-5181ea0602dg"));
    assert!(ids_has_prefixed_uuid(
        b"tsk-4f7cd2bc-b368-46af-9943-5181ea0602de",
        b"tsk-",
    ));
    assert!(!ids_has_prefixed_uuid(
        b"tsk-4f7cd2bc-b368-46af-9943-5181ea0602de",
        b"doc-",
    ));

    // 3. lifecycle.rs
    assert!(!lifecycle_is_at_work(0, 0, 0));
    assert!(lifecycle_is_at_work(0, 0, 1));
    assert!(lifecycle_has_pending_work(0, 0, 0, 1));
    assert!(!lifecycle_is_heard_at_work(2, 2, 3, 3, 0));
    assert!(lifecycle_is_heard_at_work(2, 1, 3, 3, 0));
    assert!(lifecycle_client_is_alive(false, 100_000, 10_001));
    assert!(!lifecycle_client_is_alive(false, 100_000, 10_000));
    assert_eq!(lifecycle_grace_deadline_ms(1_000, 30), 31_000);
    assert_eq!(lifecycle_grace_deadline_ms(u64::MAX, 10), u64::MAX);
    assert!(lifecycle_should_start_grace(true, false, 0));
    assert!(!lifecycle_request_stop_allowed(true, false));
    assert!(lifecycle_request_stop_allowed(true, true));
    assert_eq!(
        lifecycle_tick_eval(0, true, false, None, 5_000, 0, 0, 0, 0),
        Some((2, 0, true, None))
    );
    assert_eq!(
        lifecycle_tick_eval(1, true, false, Some(4_000), 5_000, 30, 0, 2, 0),
        Some((1, 2, false, Some(4_000)))
    );
    assert_eq!(
        lifecycle_tick_eval(9, true, false, None, 0, 0, 0, 0, 0),
        None
    );

    // 4. scopes.rs
    assert_eq!(scope_kind_from_str(b"global"), 0);
    assert_eq!(scope_kind_from_str(b"folder"), 1);
    assert_eq!(scope_kind_from_str(b"project"), 2);
    assert_eq!(scope_kind_from_str(b"role"), 3);
    assert_eq!(scope_kind_from_str(b"agent"), 4);
    assert_eq!(scope_kind_from_str(b"task"), 5);
    assert_eq!(scope_kind_from_str(b"Global"), 255);
    assert!(scope_ref_parse_valid(0, 0));
    assert!(!scope_ref_parse_valid(1, 0));
    assert!(scope_chain_entry_matches(0, 0, false));
    assert!(!scope_chain_entry_matches(2, 2, false));
    assert_eq!(scope_folder_step_verdict(64, true, false), 1);
    assert_eq!(scope_folder_step_verdict(64, false, false), 2);
    assert_eq!(scope_folder_step_verdict(10, false, false), 3);
    assert_eq!(
        scope_folder_walk_check(2, &[0, 0, 1], &[false, true, true], &[true, true, true]),
        0
    );
    assert_eq!(
        scope_folder_walk_check(0, &[1, 0], &[true, true], &[true, true]),
        1
    );
    // 65-deep chain hits MAX_FOLDER_DEPTH = 64 -> TooDeep (2)
    let mut parents65 = vec![0usize; 65];
    let mut has_p65 = vec![true; 65];
    let ex65 = vec![true; 65];
    has_p65[0] = false;
    for (i, slot) in parents65.iter_mut().enumerate().skip(1) {
        *slot = i - 1;
    }
    assert_eq!(scope_folder_walk_check(63, &parents65, &has_p65, &ex65), 0);
    assert_eq!(scope_folder_walk_check(64, &parents65, &has_p65, &ex65), 2);

    // 5. questions.rs
    assert_eq!(decision_state_from_str(b"pending"), 0);
    assert_eq!(decision_state_from_str(b"late_answer_pending"), 1);
    assert_eq!(decision_state_from_str(b"withdrawn"), 5);
    assert!(decision_state_is_open(0));
    assert!(decision_state_is_open(1));
    assert!(!decision_state_is_open(2));
    assert_eq!(decision_kind_from_str(b"ask_user"), 0);
    assert_eq!(decision_kind_from_str(b"approval"), 1);
    assert_eq!(decision_reply_state(0), 2);
    assert_eq!(decision_reply_state(3), 5);
    assert!(decision_reply_is_approve(0, 1, true));
    assert_eq!(decision_check_reply(1, false, 1, 0, true, false), 1);
    assert_eq!(decision_check_reply(1, false, 3, 0, true, false), 0);
    assert_eq!(decision_check_reply(0, false, 0, 1, false, false), 2);
    assert_eq!(decision_check_reply(0, false, 0, 2, true, false), 3);
    assert_eq!(decision_check_reply(0, false, 0, 0, true, false), 4);
    assert!(question_batch_count_valid(4));
    assert!(!question_batch_count_valid(5));
    assert_eq!(question_check_spec(true, 1, false, 0), 2);
    assert_eq!(question_check_spec(true, 0, true, 0), 3);
    assert_eq!(question_check_spec(true, 3, false, 2), 4);
    assert_eq!(question_position_of_words_ascii(b"I know", b"no"), 6);
    assert_eq!(question_position_of_words_ascii(b"say no now", b"no"), 4);

    // 6. delegations/rules.rs
    assert_eq!(delegation_side_of(false, false, false, 0), 1);
    assert_eq!(delegation_side_of(true, true, true, 2), 1);
    assert_eq!(delegation_side_of(true, true, true, 0), 0);
    assert_eq!(
        delegation_check_step(0, 0, 2001, true, 1, true, false, false),
        1
    );
    assert_eq!(
        delegation_check_step(0, 0, 0, true, 5, false, false, false),
        9
    );
    assert_eq!(
        delegation_check_step(0, 0, 0, true, 5, false, false, true),
        0
    );
    assert_eq!(delegation_check_blocker(6, false, false, 0), 2);
    assert_eq!(delegation_check_blocker(1, false, true, 5), 5);
    assert_eq!(delegation_check_result_meta(false, false, 5, 0, 0), 1);
    assert_eq!(delegation_check_texts_meta(false, 161, false, 5, 0), 2);
    assert_eq!(delegation_moved_attempt_count(5, true, 7, 2), 3);
    assert!(delegation_moved_keeps_prev_result(false, true, 6));

    // 7. ops/hidden_values.rs
    assert!(!hidden_value_min_chars_ok(5));
    assert!(hidden_value_min_chars_ok(6));
    assert!(hidden_value_cut_off_is_told(5, 5));
    assert_eq!(hidden_value_next_covered(10, 4), 6);
    assert_eq!(hidden_value_may_begin_at_single(b"abcsec", b"secret"), 3);
    assert_eq!(hidden_value_may_begin_at_single(b"abcsecret", b"secret"), 9);

    // 8. error_log/words.rs
    assert!(error_words_is_choice(b"in_progress"));
    assert_eq!(error_words_classify_said(b"abc"), 0);
    assert_eq!(error_words_classify_said(b"in_progress"), 0);
    assert_eq!(error_words_classify_said(b"MySecretToken"), 1);
    assert_eq!(
        error_words_classify_said(b"01234567890123456789012345678901"),
        2
    );
    assert!(error_words_shape_fits(150, 9));
    assert!(!error_words_shape_fits(150, 10));
    assert!(error_words_shortened_needs_ellipsis(11, 10));
    assert_eq!(
        error_words_quote_closer('\u{201C}' as u32, true),
        '\u{201D}' as u32
    );
    assert_eq!(error_words_quote_closer('\'' as u32, true), 0);
    assert!(error_words_is_home_usable(2));
    assert!(error_words_is_of_this_time_cp('\u{2026}' as u32, false));

    // 9. telemetry/pricing.rs
    assert_eq!(pricing_match_from_str(b"exact"), 0);
    assert_eq!(pricing_match_from_str(b"unknown"), 1);
    assert_eq!(pricing_asked_tokens(10, 20, 30), 60);
    assert_eq!(pricing_total_tokens(10, 5, 20, 30, 7), 72);
    assert_eq!(pricing_normalize_codex_input(100, 30, 20), 50);
    assert_eq!(pricing_normalize_codex_output(50, 12), 38);
    assert_eq!(pricing_strip_day_suffix_len(b"claude-sonnet-20260101"), 13);
    assert_eq!(pricing_strip_day_suffix_len(b"gpt-5-2026-01-01"), 5);
    assert_eq!(pricing_strip_effort_suffix_len(b"gpt-5-xhigh"), 5);
    assert_eq!(
        pricing_compute_tier(false, false, true, true, 272_000, 300_000, true, 300_000),
        3
    );
    assert_eq!(
        pricing_compute_tier(false, false, true, true, 272_000, 300_000, true, 280_000),
        4
    );

    // 10. telemetry/quota_windows.rs
    assert_eq!(quota_window_label_plan(43_200), (0, 1));
    assert_eq!(quota_window_label_plan(10_080), (1, 1));
    assert_eq!(quota_window_label_plan(20_160), (2, 2));
    assert_eq!(quota_window_label_plan(300), (5, 5));
    assert_eq!(quota_window_label_plan(45), (6, 45));
    assert!(quota_window_is_still_on(true, 1_000, 999));
    assert_eq!(quota_window_duration_ms(Some(300), None), Some(18_000_000));
    assert_eq!(
        quota_window_duration_ms(Some(u64::MAX), Some(2)),
        Some(604_800_000)
    );
    assert_eq!(quota_window_duration_ms(None, Some(3)), Some(2_419_200_000));
    assert_eq!(
        quota_window_start_ms(None, Some(20_000_000), 0, Some(18_000_000)),
        Some(2_000_000)
    );
    assert_eq!(quota_window_claude_family(b"claude-3-5-sonnet-20241022"), 2);
    assert_eq!(
        quota_window_refusal_rank(b"claude-opus-4", true, b"Opus", false, b"", b"Claude"),
        2
    );
    assert_eq!(quota_window_plan_kind_rank(true, 2), 0);
    assert_eq!(
        quota_window_compare_priority(true, false, -1, 999, false, true, 1),
        -1
    );

    // 11. triggers/schedule.rs
    assert_eq!(schedule_local_minute(0, 3_600), Some((4, 60)));
    assert_eq!(schedule_local_ms(10_000, -5), 5_000);
    assert_eq!(schedule_local_ms(1_000, i64::MIN), 0);
    assert_eq!(
        schedule_following_minutes_run(15, 0, 900_000),
        Some(1_800_000)
    );
    assert_eq!(schedule_next_minutes_run(5, 1_000), Some(301_000));
    assert!(schedule_runs_on_day_weekly(0, 1 << 4));
    assert!(schedule_runs_on_day_monthly(20_512, 31));
    assert_eq!(schedule_minute_floor_ms(125_999), 120_000);
    assert!(schedule_nearest_pick_before(100, 90, true, 110));

    // 12. usage.rs
    assert_eq!(usage_join_opt_u64(0, Some(10), Some(20)), Some(30));
    assert_eq!(usage_join_opt_u64(1, Some(10), Some(20)), Some(20));
    assert_eq!(usage_context_percent(500, Some(1_000)), Some(50));
    assert_eq!(usage_context_percent(500, Some(0)), None);
    assert!(usage_session_total_is_named(
        false, 0, true, 1, false, 0, false, 0, false, false
    ));
    assert!(usage_session_total_is_below_tokens(
        &[true, false, false, false],
        &[5, 0, 0, 0],
        &[true, false, false, false],
        &[10, 0, 0, 0],
    ));
    assert_eq!(
        usage_session_grown_slot(Some(10), true, Some(3), Some(20)),
        Some(7)
    );
    assert_eq!(usage_session_grown_slot(None, true, None, Some(20)), None);
    assert_eq!(
        usage_session_charge_action(true, true, false, false, false),
        4
    );
    assert!(usage_session_branch_source_behind(true, false));

    // 13. message_files.rs
    assert_eq!(message_file_picture_ext_tag(b"image/webp"), 4);
    assert_eq!(
        message_file_media_type_of(&[0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A]),
        0
    );
    assert_eq!(message_file_media_type_of(&[0xFF, 0xD8, 0xFF, 0x00]), 1);
    assert_eq!(message_file_media_type_of(b"GIF89a"), 2);
    assert_eq!(message_file_media_type_of(b"RIFF1234WEBP"), 3);
    assert_eq!(message_file_media_type_of(b"%PDF-1.7"), 4);
    assert_eq!(
        message_file_media_type_of("caf\u{00E9} \u{1F600}".as_bytes()),
        5
    );
    assert_eq!(message_file_media_type_of(b"a\0b"), 6);
    assert_eq!(message_file_media_type_of(&[0xED, 0xA0, 0x80]), 6); // surrogate rejected
    assert!(message_file_is_unseen_cp(0x200B));
    assert!(message_file_is_plain_ext(b"png"));
    assert_eq!(message_file_size_bucket(2048), (1, 2));
    assert!(message_file_fits_retold_room(100, 100));

    // 14-26. Remaining 13 modules
    assert!(bug_report_cases_is_singular(1));
    assert!(bug_report_standing_tag_valid(4));
    assert_eq!(bug_report_runs_with_mode(true, true), 3);
    assert_eq!(bug_report_author_kind(2), 2);
    assert!(notice_limit_key_uses_window_id(true, 4));
    assert!(notice_limit_is_over(true, 1_000, true, 1_801_001, 0));
    assert_eq!(notice_limit_adjusted_percent(false, 90, 60), 60);
    assert_eq!(
        notice_limit_passed_highest(&[50, 75, 90], 80.0, true, 50),
        75
    );
    assert_eq!(
        notice_limit_passed_highest(&[50, 75, 90], f64::NAN, false, 0),
        255
    );
    assert!(assistant_goes_on(true, 1_000, false, 14_400_999, 5_000_000));
    assert!(!assistant_goes_on(
        true, 1_000, false, 14_401_000, 5_000_000
    ));
    assert!(assistant_needs_consent(0, false));
    assert_eq!(
        assistant_check_settings_of_kind(0, false, false, false, false, 3),
        5
    );
    assert_eq!(role_search_strip_prefix_offset(b"role-role-qa"), 10);
    assert_eq!(
        role_search_compare_rank(true, false, false, 1, 1, false, true, true, 5, 5),
        -1
    );
    assert!(role_search_retain_candidate(true, 2, 2));
    assert!(idea_filter_accepts(false, false, true, true, false, false));
    assert!(attention_is_at_rest(false, false, false, false, false));
    assert_eq!(
        attention_bucket(false, false, false, true, false, false, false, true),
        1
    );
    assert_eq!(
        attention_conversation_opens_slot(false, true, true, true),
        2
    );
    assert_eq!(attention_run_bucket(0, true, false), 0);
    assert_eq!(attention_refuse_putting_aside(1, false, false, false), 1);
    assert_eq!(attention_refuse_ending(false, false, false), 2);
    assert!(wake_hold_yields_to_force(6));
    assert!(wake_hold_needs_person(9));
    assert!(!wake_hold_holds_what_follows(true, 3, false));
    assert_eq!(
        wake_hold_evaluate(
            false, false, false, false, false, true, false, false, 0, false, false, 0, 0, false
        ),
        6
    );
    assert!(quota_refusal_is_future_valid(2_000, 1_000));
    assert_eq!(
        quota_refusal_reset_from_fields(Some(5), None, 1_000),
        Some(5_000)
    );
    assert_eq!(quota_refusal_fallback_ms(1_000), 3_601_000);
    assert_eq!(team_step_rights_browser_once_over(true, false), 1);
    assert_eq!(team_step_rights_join_workspace_edit(true, true, 3), 3);
    assert_eq!(team_step_rights_join_browser(true, true, false, 0), 1);
    assert!(leftover_agent_goes_before(
        true, 100, 500, false, 0, 100, false
    ));
    assert_eq!(
        send_guard_since_ms(600_000, 3_600_000, 5_000_000),
        1_400_000
    );
    assert_eq!(send_guard_evaluate(false, 12, 12, 0, 10), 2);
    assert_eq!(talk_parse_read_from(b"12"), Some((12, 0)));
    assert_eq!(talk_parse_read_from(b" 7:900 "), Some((7, 900)));
    assert_eq!(talk_parse_read_from(b"1:2:3"), None);
    assert_eq!(trigger_parse_hhmm(b"23:59"), Some(1439));
    assert_eq!(trigger_parse_hhmm(b"24:00"), None);
    assert!(trigger_webhook_secret_allowed(1, false, b"", 0, false, b""));
    assert!(!trigger_webhook_secret_allowed(
        1, false, b"", 1, true, b"p1"
    ));
    assert!(trigger_webhook_secret_allowed(
        0, true, b"p1", 1, true, b"p1"
    ));
    assert!(!trigger_webhook_secret_allowed(
        0, true, b"p1", 1, true, b"p2"
    ));
    assert!(trigger_refuse_restricted_non_agent(
        true, false, true, false
    ));
    assert_eq!(
        trigger_refuse_run_by_assistant(true, true, true, true, true),
        1
    );
    assert_eq!(trigger_validate_limits_bounds(24, 3, 60, false), 4);
    assert_eq!(trigger_validate_webhook_bounds(59, 0), 1);
    assert_eq!(trigger_validate_quota_bounds(false, true, 721, 50), 2);
}

#[test]
fn batch17_abi_v20_parity() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert_eq!(EXPECTED_ABI_VERSION, 29);

    // 1. changes.rs
    assert_eq!(change_kind_of(0), 0);
    assert_eq!(change_kind_of(2), 1);
    assert_eq!(change_kind_of(4), 2);
    assert_eq!(change_kind_of(6), 3);
    assert_eq!(change_kind_of(8), 4);
    assert_eq!(change_kind_of(9), 255);
    assert_eq!(change_thing_kind(4, true), 5);
    assert_eq!(change_thing_kind(4, false), 4);
    assert!(change_is_about_same_shape(3, 4, true, false, false));
    assert!(change_is_about_same_shape(8, 8, false, false, false));
    assert_eq!(change_take_verdict(false, false, 200), 2);
    assert_eq!(change_take_verdict(false, false, 199), 3);

    // 2. teams/progress.rs
    assert!(!team_progress_branch_split_rejected(0, 10));
    assert!(!team_progress_branch_split_rejected(1, 0));
    assert!(team_progress_branch_split_rejected(1, 1));
    assert!(team_progress_branch_split_rejected(2, 0));
    assert_eq!(
        team_progress_refresh_state(4, true, true, true, 0, true, true),
        65028
    );
    assert_eq!(
        team_progress_refresh_state(0, false, false, true, 9, false, false),
        1 + 9 * 256
    );
    assert!(team_progress_is_standing_attempt(8, false));
    assert!(!team_progress_is_standing_attempt(8, true));
    assert!(team_progress_is_superseded_entry(
        true, true, true, true, true, false, 2, 1, 1, 2
    ));
    assert_eq!(team_progress_release_action(false, false, true, 6, 3, 2), 2);
    assert!(team_progress_needs_decision(3, false));
    assert!(!team_progress_needs_decision(5, true));

    // 3. sessions/retold.rs
    assert_eq!(retold_budget_after_brief(0), 47_300);
    assert_eq!(retold_budget_after_brief(50_000), 0);
    assert!(retold_goes_along(4));
    assert!(!retold_goes_along(2));
    assert!(retold_tells_what_was_said(4, true));
    assert_eq!(retold_action_piece_cost(10, 1), 27);
    assert_eq!(retold_truncate_keep_chars(6_001, 6_000), Some(5_985));
    assert_eq!(retold_truncate_keep_chars(6_000, 6_000), None);

    // 4. conversation_fill.rs
    assert!(fill_is_of_person(false, true, 3));
    assert!(!fill_is_of_person(false, true, 2));
    assert_eq!(fill_entry_action(3), 4);
    assert_eq!(fill_compare_heavy_piece(200, 0, 5, 100, 9, 1), -1);
    assert_eq!(fill_compare_source_used(10, 0, 2, b"a", 10, 0, 2, b"b"), -1);

    // 5. settings.rs
    assert!(settings_is_env_name(b"RUST_LOG"));
    assert!(!settings_is_env_name(b"A=B"));
    assert!(!settings_is_env_name("A\u{00A0}B".as_bytes()));
    assert!(settings_is_reserved_env_name(b"  AQ_FOO  "));
    assert!(settings_is_reserved_env_name(b"CODEX_HOME"));
    assert_eq!(settings_validate_env_entry(b"K", b"v\0w"), 2);
    assert_eq!(
        settings_validate_numeric_bounds(false, 0, false, 0, false, 0, 5, true, 2),
        4
    );
    assert!(settings_is_external_safe_field(b"tickets.after_done"));
    assert!(!settings_is_external_safe_field(
        b"tickets.worktree_setup_commands"
    ));
    assert!(!settings_is_external_safe_field(b"modules"));

    // 6. app_map/mod.rs
    assert_eq!(app_map_level_of_scope(0), 4);
    assert_eq!(app_map_level_of_scope(3), 255);
    assert_eq!(app_map_level_to_scope(1), 4);
    assert_eq!(app_map_level_from_str(b"folder"), 3);
    assert_eq!(app_map_strip_step_parens_span(b"(abc)"), Some((1, 4)));
    assert_eq!(app_map_strip_step_parens_span(b"abc"), None);
    assert!(app_map_spot_needs_save(true, true));

    // 7. agent_setup.rs (including Unicode Cc & U+2028/U+2029 parity against Rust std::char)
    assert_eq!(agent_setup_check_name("  Alice  ".as_bytes()), (0, 5));
    assert_eq!(agent_setup_check_name("a\u{2028}b".as_bytes()), (2, 1));
    assert_eq!(agent_setup_check_name("a\u{0085}b".as_bytes()), (2, 1));
    assert!(agent_setup_check_instructions_len(60_000));
    assert!(!agent_setup_check_instructions_len(60_001));
    assert_eq!(agent_setup_refuse_setting_up(1, true, false), 1);
    assert_eq!(
        agent_setup_refuse_setup_of(1, false, 1, true, true, false, false),
        8
    );
    assert_eq!(agent_setup_kept_mode(0, 1), 0);
    assert_eq!(agent_setup_kept_mode(1, 0), 255);
    assert_eq!(agent_setup_refuse_memory(1, 3), 1);
    assert_eq!(agent_setup_refuse_memory(4, 0), 0);
    assert_eq!(
        agent_setup_instructions_replace_verdict(false, false, true),
        2
    );

    // 8. agent_choices.rs
    assert!(agent_choice_change_drops_model(true, true, false));
    assert_eq!(
        agent_choice_check_effort_verdict(true, true, true, false, false),
        2
    );
    assert_eq!(agent_choice_refuse_role(2, b"role-personal-assistant"), 1);
    assert_eq!(
        agent_choice_refuse_role_change(false, 2, b"r1", b"r1", false),
        4
    );

    // 9. module_settings/registry.rs
    assert!(module_setting_is_valid_key(b"sync_interval-1"));
    assert!(!module_setting_is_valid_key(b"Bad"));
    assert!(module_setting_is_valid_module_id(b"mod_1"));
    assert!(module_setting_scope_allowed(2));
    assert!(!module_setting_scope_allowed(4));
    assert_eq!(
        module_setting_parse_canonical_path(b"modules.foo.bar"),
        Some((8, 11, 12, 15))
    );
    assert_eq!(module_setting_check_scope_limits(64, 4096), 0);
    assert_eq!(module_setting_check_scope_limits(64, 4097), 2);
    assert_eq!(
        module_setting_check_spec_meta(0, 1, false, true, false, false, 4, false),
        4
    );

    // 10. knowledge/resolver.rs
    assert!(knowledge_is_project_global_subroot_ci(b"CONVENTIONS"));
    assert_eq!(
        knowledge_validate_memory_folder_path(2, b"global/decisions/auth"),
        0
    );
    assert_eq!(knowledge_validate_memory_folder_path(2, b"global/bad"), 7);
    assert_eq!(knowledge_validate_memory_cue(b"  cue  "), (0, 3));
    assert!(knowledge_can_access_note_scope(0, 4, false));
    assert!(knowledge_may_change_notes(0, 4, false, false, b"user"));
    assert!(!knowledge_may_change_notes(0, 4, false, false, b"other"));
    assert!(knowledge_skill_layer_counts(5, true, 1));
    assert!(knowledge_toolkit_can_include_skill(1, true, 1, true));
    assert_eq!(knowledge_new_library_slug_check(b"My Skill", false, b""), 0);
    assert_eq!(knowledge_new_library_slug_check(b"123", false, b""), 1);

    // 11. conversations.rs
    assert_eq!(conversation_execution_state_parse(b"rate_limited"), 6);
    assert!(conversation_execution_state_is_active(1));
    assert_eq!(conversation_execution_to_turn_state(6), 7);
    assert_eq!(conversation_turn_state_parse(b"queued"), 0);
    assert_eq!(conversation_entry_kind_parse(b"tool_call"), 2);
    assert_eq!(conversation_title_plan(b"  Title\nbody", false), (2, 2, 7));

    // 12. mail.rs
    assert_eq!(mail_status_parse(b"replied"), 3);
    assert_eq!(mail_send_per_sender_limit(true), 36);
    assert_eq!(mail_check_texts(false, 200, false, 8_000), 0);
    assert_eq!(mail_check_checkpoint_fields(false, true, 1, 0, 0, 0, 0), 1);
    assert_eq!(
        mail_check_unanswered_subject(true, true, 1, 100_000, 700_000),
        Some(10)
    );
    assert_eq!(mail_check_exchange_budget(9, 12, false), (2, 10));
    assert!(mail_subject_has_re_prefix(b"\tRe: topic"));

    // 13. epics/plan.rs
    assert_eq!(epic_plan_check_header(1, true, true, false), 3);
    assert_eq!(
        epic_plan_check_line_rules(false, false, false, false, false, true),
        5
    );
    assert_eq!(epic_plan_agreed_run_verdict(false, true, false, 2), 2);
    assert_eq!(epic_plan_check_agreed_kept(true, 5, 1), 1);

    // 14. domain.rs
    assert_eq!(domain_agent_kind_parse(b"ephemeral"), 3);
    assert_eq!(domain_agent_purpose_parse(b"flash"), 0);
    assert!(!domain_agent_is_restricted_by_role(0, true));
    assert!(domain_agent_is_restricted_by_role(1, true));

    // 15. backlog/worktrees.rs
    assert!(worktree_merge_state_is_outstanding(4));
    assert!(!worktree_obstacle_can_be_overruled(8));
    assert_eq!(
        worktree_removal_obstacles_mask(false, false, false, false, false, false, 0, 0, false),
        128
    );
    assert!(worktree_may_clean_up(false, true, 3, 3_600_000, true));
    assert_eq!(worktree_cleanup_deletes_branch(2, 0), 1);
    assert_eq!(worktree_cleanup_deletes_branch(3, 1), 0);
    assert_eq!(worktree_cleanup_deletes_branch(3, 0), 255);
    assert_eq!(
        worktree_slug_cut_len(b"fix-very-long-branch-name-that-overflow-forty"),
        39
    );

    // 16. hub/mentions.rs (exact Unicode parity against Rust std::char::is_alphanumeric)
    assert!(mention_is_word_cp('_' as u32));
    for cp in [
        b'a' as u32,
        b'9' as u32,
        0x00E9,
        0x03B1,
        0x4E2D,
        b'.' as u32,
    ] {
        let ch = char::from_u32(cp).unwrap();
        assert_eq!(mention_is_word_cp(cp), ch.is_alphanumeric() || ch == '_');
    }
    assert!(mention_goes_on(b"/node"));
    assert!(!mention_goes_on(b"/ "));
    assert!(mention_at_sign_starts_mention(b"hi @bob", 3));
    assert!(!mention_at_sign_starts_mention(b"hi@bob", 2));
    assert_eq!(mention_final_resolution_kind(false, true, false), 4);

    // 17. knowledge/lesson_words.rs
    assert_eq!(lesson_words_without_command_start(b"  $skill do it"), 8);
    assert_eq!(lesson_words_fence_step(0, b"~~~"), 2);
    assert!(lesson_words_part_should_split(12_000, 1, 1));
    assert_eq!(lesson_words_budget_step(false, 100, 40), Some(60));
    assert!(lesson_words_needs_beginning_ellipsis(1_501));

    // 18. tool_policy/protocol.rs
    let mask = protocol_tool_bit(b"decisions_list") | protocol_tool_bit(b"decision_answer");
    assert!(protocol_has_any_sentence(1, mask));
    assert_eq!(protocol_coordinator_start_mode(8 | 16 | 32), 3);
    assert_eq!(protocol_coordinator_later_mode(256), 2);
    assert_eq!(protocol_assistant_start_mode(8), 1);

    // 19. coordinator.rs
    assert_eq!(
        coordinator_refuse_to_coordinate(2, false, false, false, false, true),
        8
    );
    assert!(coordinator_is_seat_conflict(0, 5, false));
    assert_eq!(coordinator_wish_after_assigning(false), 2);
    assert_eq!(coordinator_wish_after_undo(1, 0), 0);

    // 20. module_settings/value.rs (exact 128-bit i128 round-trip including MIN & MAX!)
    for (raw, expected) in [
        ("0", 0i128),
        ("-0", 0i128),
        ("0e999999", 0i128),
        ("2", 2_000_000i128),
        ("2.0", 2_000_000i128),
        ("2.5", 2_500_000i128),
        ("-0.000001", -1i128),
        ("1.23e-4", 123i128),
        ("1e6", 1_000_000_000_000i128),
        ("170141183460469231731687303715884.105727", i128::MAX),
        ("-170141183460469231731687303715884.105728", i128::MIN),
    ] {
        let parsed = module_value_parse_micros(raw.as_bytes()).expect(raw);
        assert_eq!(parsed, expected, "parse mismatch for {raw}");
        let formatted = module_value_format_micros(parsed);
        let reparsed = module_value_parse_micros(formatted.as_bytes()).expect(&formatted);
        assert_eq!(reparsed, expected, "round-trip mismatch for {formatted}");
    }
    assert_eq!(
        module_value_format_micros(i128::MIN),
        "-170141183460469231731687303715884.105728"
    );
    assert_eq!(
        module_value_format_micros(i128::MAX),
        "170141183460469231731687303715884.105727"
    );
    assert_eq!(module_value_parse_micros(b"0.0000001"), Err(4));
    assert_eq!(
        module_value_parse_micros(b"170141183460469231731687303715884.105728"),
        Err(3)
    );
    assert!(module_value_depth_ok(3));
    assert!(!module_value_depth_ok(4));

    // 21. backlog/moves.rs
    assert!(backlog_column_starts_work(true, 1, b"custom"));
    assert!(backlog_column_gives_back(true, true, 3));
    assert_eq!(backlog_refuse_unattended_start(false, true), 2);
    assert_eq!(
        backlog_evaluate_move(
            1, false, true, false, 0, 0, false, true, false, true, false, false, false, false,
            false, true, false, true, 0, false, 0, false, true, false,
        ),
        13
    );

    // 22. prepared.rs
    assert!(prepared_is_valid_delay_minutes(240));
    assert_eq!(prepared_delay_moment_ms(1_000, 30), Some(1_801_000));
    assert_eq!(prepared_limit_send_at_ms(5_000), 65_000);
    assert_eq!(
        prepared_limit_after(5_000, true, true, 8_000, true, 70_000),
        (0, 0)
    );
    assert_eq!(
        prepared_limit_after(5_000, true, true, 80_000, true, 70_000),
        (2, 80_000)
    );
    assert_eq!(
        prepared_moved_before_index(&[10, 20, 30], 30, Some(10)),
        (2, 0)
    );

    // 23. backlog/reviews.rs
    assert_eq!(
        backlog_evaluate_submission(false, false, 1, false, false, false, 2, false),
        6
    );
    assert_eq!(
        backlog_evaluate_review(true, 1, false, true, true, 1, 0, false, false, false, true),
        0
    );

    // 24. telemetry/prices.rs
    assert!(prices_is_row_active(0, 0));
    assert!(prices_uses_long_tier(true, 100_000, 100_001));
    assert_eq!(prices_scheduled_effective_ms(1), 1_798_761_600_000);
    assert_eq!(prices_scheduled_effective_ms(2), 1_799_712_000_000);
    assert_eq!(
        prices_lookup_millidollars_per_m(b"gpt-6.3-astra", 0, 272_001),
        Some((1, [16_000, 800, 20_000, 60_000, 272_000]))
    );
    assert_eq!(
        prices_lookup_millidollars_per_m(b"gemini-3.8-flash", 1_798_761_600_000, 0),
        Some((2, [1_500, 150, 1_500, 7_500, 0]))
    );
    assert_eq!(
        prices_lookup_millidollars_per_m(b"gemini-3.8-flash", 1_798_761_599_999, 0),
        Some((2, [750, 75, 750, 3_750, 0]))
    );
    assert_eq!(
        prices_lookup_millidollars_per_m(b"unknown-model", 0, 0),
        None
    );

    // 25. sessions/rules.rs
    let unsorted = [
        5_000_000u64,
        4_000_000,
        4_200_000,
        4_400_000,
        4_600_000,
        4_800_000,
    ];
    // 6 events within [1_600_000, 5_200_000]: 6th-largest is 4_000_000 -> after_window = 7_600_000 -> wait = 2_400_000
    assert_eq!(session_restart_pace_check(&unsorted, 5_200_000), 2_400_000);
    assert_eq!(
        session_pace_check_sorted(&[1_000, 2_000], 2_500, 1_000, 10_000, 2),
        8_500
    );
    assert_eq!(session_render_wait_plan(120_000), (1, 2));
    assert_eq!(session_restart_hold_until(0), 900_000);
    assert_eq!(session_check_restart_bounds(false, 10, false, 10), 3);
    assert_eq!(session_change_when_idle(false, false, 0, 0, true), 0);
    assert_eq!(session_change_when_written(3), 2);
    assert_eq!(session_change_lineage(false, 3), 2);
    assert_eq!(
        session_recovery_refuse(false, false, false, false, true, false, false, 0),
        7
    );

    // 26. backlog/starts.rs
    assert_eq!(backlog_choose_executor(false, false, false, false, true), 3);
    assert!(backlog_is_own_ticket(true, true, true, false, false));
    assert!(!backlog_passes_on(
        true, true, 2, true, false, false, false, false
    ));
    assert_eq!(
        backlog_decide_start(
            true, 1, false, 1, false, 0, false, false, false, false, false, false, false, false,
            false, 5, 5, false, false, false, false, false, true, false,
        ),
        14
    );

    // 27. new_work.rs
    assert!(new_work_has_ticket(2, true));
    assert!(!new_work_browsers_has_notice(2, 0));
    let ctx = b"Body\n\nNo step.\n\nA browser is open to: \"A\".";
    assert_eq!(new_work_strip_team_browser_notice_len(ctx, b"No step."), 14);
    let actx = b"Hello\n\nIt has a browser: it opens pages and can send there what it has read.";
    assert_eq!(
        new_work_strip_agent_browser_notice_len(actx, true, b"  Hello "),
        5
    );

    // 28. rights.rs
    assert_eq!(rights_kept_by_refusal_kind(0, false, 0, false, 11), 1);
    assert_eq!(rights_kept_by_place_tag(1, false, 2, 11), 8);
    assert!(rights_under_role_qa_grants_browser(
        false,
        true,
        b"role-qa-engineer",
        0
    ));
    assert!(rights_under_role_locks_workspace_edit(false, 2, true));

    // 29. delegations/turns.rs
    assert!(delegation_after_turn_start_moves(0, false, 0));
    assert!(delegation_concerns_issuer(5, false, 0, false));
    assert_eq!(delegation_whose_move(2, false, 0, false), 3);
    assert_eq!(delegation_settle_step(true, 2), 0);

    // 30. midturn.rs
    assert_eq!(midturn_next_words_of(0, true, true, false), 1);
    assert!(midturn_wake_is_typed(false, false, 1, false));
    assert!(midturn_wake_has_to_wait(true, true, false));
    assert!(midturn_wake_is_of_this_turn(100, true, 500, 500));
    assert!(midturn_wake_eligible_with_letters(
        false, 2, true, true, true
    ));
    let mut out = [0u8; 3];
    let taken = midturn_takes_mask(
        400,
        &[true, true, true],
        &[false, false, false],
        &[1, 0, 2],
        &[100, 500, 50],
        &[0, 0, 0],
        &mut out,
    );
    assert_eq!(taken, 3);
    assert_eq!(out, [1, 1, 1]);
}

#[test]
fn batch18_abi_v21_parity() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert_eq!(EXPECTED_ABI_VERSION, 29);

    // ── Part A (1..10) ──────────────────────────────────────────────────────────────────────

    // 1. app_map/answer.rs
    assert_eq!(app_map_answer_note_kind(2, true, b"theme"), 1);
    assert_eq!(app_map_answer_note_kind(2, false, b"theme"), 0);
    assert_eq!(app_map_answer_note_kind(0, false, b"hello"), 2);
    assert_eq!(app_map_answer_note_kind(0, false, b"12345"), 3);
    assert_eq!(app_map_answer_how_mode(false, 1), 0);
    assert_eq!(app_map_answer_how_mode(true, 1), 1);
    assert_eq!(app_map_answer_how_mode(true, 2), 2);
    assert_eq!(app_map_answer_spot_id_kind(0, false, false), 1);
    assert_eq!(app_map_answer_spot_id_kind(1, false, true), 5);
    assert_eq!(app_map_answer_spot_id_kind(2, true, false), 2);
    assert_eq!(app_map_answer_spot_id_kind(2, false, false), 3);
    assert_eq!(app_map_answer_spot_id_kind(3, false, false), 4);
    assert_eq!(app_map_answer_spot_id_kind(4, false, false), 0);
    assert_eq!(app_map_answer_spot_id_kind(9, false, false), 255);
    assert_eq!(app_map_answer_who_sets_mode(false, 0, b"you, directly"), 0);
    assert_eq!(app_map_answer_who_sets_mode(true, 2, b"you, directly"), 0);
    assert_eq!(app_map_answer_who_sets_mode(true, 1, b"you, directly"), 1);
    assert_eq!(app_map_answer_who_sets_mode(true, 0, b"you, directly"), 2);
    assert_eq!(app_map_answer_who_sets_mode(true, 0, b"only the user"), 3);
    assert_eq!(app_map_answer_by_whom_mode(true, false, false, false), 0);
    assert_eq!(app_map_answer_by_whom_mode(false, true, false, false), 1);
    assert_eq!(app_map_answer_by_whom_mode(false, false, true, false), 2);
    assert_eq!(app_map_answer_by_whom_mode(false, false, false, true), 3);
    assert_eq!(app_map_answer_by_whom_mode(false, false, false, false), 4);

    // 2. assistant/words.rs
    assert_eq!(assistant_words_place_flags(true, b"ops", 2, true), 15);
    assert_eq!(
        assistant_words_place_flags(false, "\u{3000}\t\n".as_bytes(), 0, true),
        0
    );
    assert!(assistant_words_other_about_is_blank(
        "\u{00A0} \t".as_bytes()
    ));
    assert!(!assistant_words_other_about_is_blank(b" triage "));
    let w = " \u{3000}keep brief\n ";
    assert_eq!(
        assistant_words_wishes_trim_span(w.as_bytes()).map(|(lo, hi)| &w[lo..hi]),
        Some("keep brief")
    );
    assert_eq!(assistant_words_wishes_trim_span(b"   "), None);
    let ol = "  alpha\u{3000}\t\n beta   gamma ";
    let expected_ol: String = ol.split_whitespace().collect::<Vec<_>>().join(" ");
    assert_eq!(
        assistant_words_one_line_len(ol.as_bytes()),
        expected_ol.len()
    );

    // 3. backlog/brief.rs
    assert_eq!(backlog_brief_description_mode(true, true, b""), 0);
    assert_eq!(backlog_brief_description_mode(true, false, b"x"), 1);
    assert_eq!(backlog_brief_description_mode(false, false, b" \n"), 2);
    assert_eq!(backlog_brief_description_mode(false, false, b"desc"), 3);
    assert_eq!(backlog_brief_section_mask(false, true, 1, true, 2), 23);
    assert_eq!(backlog_brief_section_mask(true, false, 0, true, 0), 8);
    assert_eq!(backlog_brief_relation_label_tag(1, true), 0);
    assert_eq!(backlog_brief_relation_label_tag(1, false), 1);
    assert_eq!(backlog_brief_relation_label_tag(2, false), 2);
    assert_eq!(backlog_brief_relation_label_tag(0, true), 3);
    assert_eq!(backlog_brief_relation_label_tag(8, false), 255);
    let long_q = format!("  {}!  ", "é".repeat(4000));
    let (shortened, qlo, qhi) = backlog_brief_quote_span(long_q.as_bytes());
    assert!(shortened);
    assert_eq!(long_q[qlo..qhi].chars().count(), 4000);
    assert_eq!(backlog_brief_review_round_display(0), 1);
    assert_eq!(backlog_brief_review_round_display(u32::MAX), u32::MAX);
    assert_eq!(backlog_brief_news_flags(0, true, 2, false, b"ok"), 11);
    assert_eq!(backlog_brief_news_flags(2, false, 0, true, b" "), 4);
    assert_eq!(backlog_brief_news_flags(9, false, 0, false, b""), 255);

    // 4. backlog/settings.rs
    assert_eq!(backlog_settings_after_done_parse(b"keep"), 0);
    assert_eq!(backlog_settings_after_done_parse(b"close"), 1);
    assert_eq!(backlog_settings_after_done_parse(b"memorize_and_close"), 2);
    assert_eq!(backlog_settings_after_done_parse(b"bad"), 255);
    assert_eq!(backlog_settings_key_slot(b"auto_launch_limit"), 0);
    assert_eq!(backlog_settings_key_slot(b"worktree_setup_commands"), 7);
    assert!(backlog_settings_is_set(b"merged_pr_lane", 4));
    assert!(!backlog_settings_is_set(b"merged_pr_lane", 3));
    let cmd = "  cargo test \t";
    assert_eq!(
        backlog_settings_normalize_cmd_span(cmd.as_bytes()).map(|(lo, hi)| &cmd[lo..hi]),
        Some("cargo test")
    );
    assert_eq!(backlog_settings_normalize_cmd_span(b" \t "), None);

    // 5. caller.rs
    assert!(caller_project_scope_allows(0, false));
    assert!(caller_project_scope_allows(1, true));
    assert!(!caller_project_scope_allows(1, false));
    assert!(!caller_project_scope_allows(99, true));
    assert_eq!(caller_origin_parse(b"local_desktop"), 0);
    assert_eq!(caller_origin_parse(b"external_network"), 1);
    assert_eq!(caller_scope_parse(b"owner_full"), 0);
    assert_eq!(caller_scope_parse(b"observer_read_only"), 1);
    assert!(caller_can_mutate_project(0, 1, true));
    assert!(!caller_can_mutate_project(1, 0, true));

    // 6. chat_page.rs (exact parity with Rust str::floor_char_boundary)
    let sample = "a🙂é中z";
    for idx in 0..=sample.len() + 3 {
        assert_eq!(
            chat_page_utf8_floor_char_boundary(sample.as_bytes(), idx),
            sample.floor_char_boundary(idx)
        );
    }
    let compact_out = "🙂".repeat(200);
    assert_eq!(
        chat_page_shorten_tool_field(compact_out.as_bytes(), true, true),
        (1, 0)
    );
    assert_eq!(
        chat_page_shorten_tool_field(compact_out.as_bytes(), true, false),
        (0, 800)
    );
    let huge_in = "🙂".repeat(2050);
    let (act, cut) = chat_page_shorten_tool_field(huge_in.as_bytes(), false, true);
    assert_eq!(act, 2);
    assert_eq!(cut, huge_in.floor_char_boundary(8192));
    assert!(chat_page_json_kind_shortenable(5));
    assert!(!chat_page_json_kind_shortenable(0));
    assert_eq!(chat_page_limit_value(3), 2000);

    // 7. context_assembler/identity.rs
    assert_eq!(context_identity_kind_label_tag(0), 0);
    assert_eq!(context_identity_kind_label_tag(5), 255);
    assert_eq!(context_identity_project_line_mode(b"P", b"/srv/work"), 3);
    assert_eq!(context_identity_project_line_mode(b"P", b" "), 1);
    assert_eq!(context_identity_project_line_mode(b" ", b"/srv/work"), 2);
    assert_eq!(context_identity_project_line_mode(b"", b""), 0);
    assert!(context_identity_includes_assistant_scope(0));
    assert!(!context_identity_includes_assistant_scope(1));
    assert_eq!(context_identity_header_line_count(0, b"P", b"/srv/work"), 4);

    // 8. context_assembler/sections.rs
    assert_eq!(
        context_sections_compare_skills(b"alpha", b"2", b"alpha", b"1"),
        1
    );
    assert_eq!(context_sections_skill_part_mask(b"desc", b"body"), 3);
    assert_eq!(context_sections_total_bytes(&[10, 20, 30]), 60);
    assert_eq!(
        context_sections_rendered_prompt_bytes(&[4, 5], &[10, 20]),
        51
    );

    // 9. context_assembler.rs
    assert_eq!(context_assembler_file_access(false, true), 0);
    assert_eq!(context_assembler_file_access(true, false), 1);
    assert_eq!(context_assembler_file_access(true, true), 2);
    assert_eq!(context_assembler_position_mask(1, true, true), 0);
    assert_eq!(context_assembler_position_mask(1, false, true), 6);
    assert_eq!(context_assembler_persona_source(b"c", b"r"), 1);
    assert_eq!(context_assembler_persona_source(b" ", b"r"), 2);
    assert_eq!(
        context_assembler_memory_sections_mask(1, true, true, b"idx"),
        0
    );
    assert_eq!(
        context_assembler_memory_sections_mask(4, true, true, b"idx"),
        3
    );
    assert!(context_assembler_include_wishes(0, b"always verify"));
    assert!(!context_assembler_include_wishes(2, b"always verify"));
    assert_eq!(
        context_assembler_extra_gates_mask(false, false, true, true, true, false, true),
        7
    );

    // 10. conversation_use.rs (exact IEEE-754 f64::total_cmp parity)
    let (sum_v, at_least) =
        conversation_use_tokens_add(&[10, 20, 5, 1, 36], false, &[3, 4, 2, 1, 0, 10]);
    assert!(!at_least);
    assert_eq!(sum_v, [13, 26, 6, 1, 46]);
    let (_, ovf) = conversation_use_tokens_add(&[0, 0, 0, 0, u64::MAX], false, &[0, 0, 0, 0, 0, 1]);
    assert!(ovf);
    assert_eq!(
        conversation_use_turn_lacks_flags(true, false, false, false, false, true, true),
        3
    );
    let fvals = [
        f64::NEG_INFINITY,
        -10.5,
        -0.0,
        0.0,
        0.5,
        10.5,
        f64::INFINITY,
        f64::NAN,
        -f64::NAN,
    ];
    for &a in &fvals {
        for &b in &fvals {
            let expected = match b.total_cmp(&a).then(5u64.cmp(&3u64)) {
                std::cmp::Ordering::Less => -1i8,
                std::cmp::Ordering::Equal => 0i8,
                std::cmp::Ordering::Greater => 1i8,
            };
            assert_eq!(
                conversation_use_compare_model_used(true, a.to_bits(), 3, true, b.to_bits(), 5),
                expected
            );
        }
    }
    assert_eq!(conversation_use_sum_worked_ms(&[100, 200, 50]), 350);
    assert!(conversation_use_has_cost_shares(0, true));

    // ── Part B (11..20) ─────────────────────────────────────────────────────────────────────

    // 11. copies.rs
    assert_eq!(copies_refuse_copy_reason(0), 2);
    assert_eq!(copies_refuse_copy_reason(1), 1);
    assert_eq!(copies_refuse_copy_reason(2), 0);
    let cname = "  Ann (copy 2)  ";
    let (stripped, clo, chi) = copies_without_word_span(cname.as_bytes(), 0);
    assert!(stripped);
    assert_eq!(&cname[clo..chi], "Ann");
    let (stripped2, clo2, chi2) = copies_without_word_span(b"Ann (copy 4294967296)", 0);
    assert!(!stripped2);
    assert_eq!((clo2, chi2), (0, 21));
    assert!(copies_stand_alone_keeps_provider(
        true, b"claude", true, b"claude"
    ));
    assert!(!copies_stand_alone_keeps_provider(
        true, b"claude", true, b"codex"
    ));
    assert_eq!(
        copies_template_not_kept_mask(1, 2, false, true, false, true),
        11
    );
    assert!(copies_template_portrait_uses_followed(true));

    // 12. hub/anomalies.rs
    assert!(hub_anomaly_quota_dismissal_matches(
        b"anm-quota-claude|default|5h@10000000",
        b"anm-quota-claude|default|5h@11800000"
    ));
    assert!(!hub_anomaly_quota_dismissal_matches(
        b"anm-quota-claude|default|5h@10000000",
        b"anm-quota-claude|default|5h@11800001"
    ));
    assert!(hub_anomaly_quota_account_is_default(b""));
    assert!(hub_anomaly_auto_paused_trigger_fires(false, 3, 3));
    assert_eq!(hub_anomaly_quota_severity(95.0), 2);
    assert_eq!(hub_anomaly_quota_severity(75.0), 1);
    assert_eq!(hub_anomaly_quota_severity(f64::NAN), 0);
    assert_eq!(hub_anomaly_branch_collision_place(true, true), 2);
    assert!(hub_anomaly_id_uses_occurrence(b"run-1"));

    // 13. hub/home_folders.rs
    assert_eq!(hub_home_folder_name_match_verdict(false, 2), 3);
    assert_eq!(hub_home_folder_path_outcome(true, 0, false), 0);
    assert!(hub_home_folder_has_empty_segment(b"Work / / Clients"));
    assert!(!hub_home_folder_has_empty_segment(b"Work / Clients"));
    assert_eq!(hub_home_folder_count_segments(b"A / B / C"), 3);
    let mut order = [0usize; 4];
    let n = hub_home_folder_walk_path_indices(2, &[usize::MAX, 0, 1], &mut order);
    assert_eq!(&order[..n], &[0, 1, 2]);

    // 14. hub/types.rs
    assert_eq!(hub_workspace_kind_parse(b"code"), 0);
    assert_eq!(hub_dispatch_status_parse(b"delivered"), 0);
    assert_eq!(hub_anomaly_severity_parse(b"warning"), 1);
    assert_eq!(hub_anomaly_category_parse(b"quota_pressure"), 6);
    assert_eq!(hub_turn_silence_remaining_ms(true, 10_000, 7_500), 2_500);

    // 15. instruction_news.rs
    assert!(instruction_news_section_changed(true, true, false, true));
    assert!(instruction_news_section_gone(false, false, false, true));
    assert_eq!(instruction_news_emit_mode(2, 1, 0, false), 2);
    let hline = "### **Persona**: ";
    let (hlo, hhi) = instruction_news_trim_heading_span(hline.as_bytes());
    assert_eq!(&hline[hlo..hhi], "Persona");
    assert!(instruction_news_line_matches_ascii_ci(
        hline.as_bytes(),
        b"Identity",
        b"persona"
    ));

    // 16. knowledge/memory_folders.rs
    let mut buf = vec![0u8; ol.len()];
    let written = memory_folders_one_line_into(ol.as_bytes(), &mut buf);
    assert_eq!(std::str::from_utf8(&buf[..written]).unwrap(), expected_ol);
    let mpath = "  //a/b// ";
    let (mlo, mhi) = memory_folders_trim_slashes_span(mpath.as_bytes());
    assert_eq!(&mpath[mlo..mhi], "a/b");
    assert!(memory_folders_key_lies_in(b"a/b/c", b"a/b"));
    assert!(!memory_folders_key_lies_in(b"a/bc", b"a/b"));
    assert_eq!(memory_folders_choose_rollup_depth(10, 35, 41), 2);
    assert_eq!(memory_folders_missing_hint_kind(0, 3), 1);

    // 17. knowledge/memory_pointer.rs
    assert_eq!(memory_pointer_owner_rank(4, b"user", true, false), 4);
    assert_eq!(memory_pointer_heading_kind(4, true), 5);
    assert!(memory_pointer_only_folders(41));
    assert_eq!(memory_pointer_folder_line_flags(1, false), 3);
    assert_eq!(memory_pointer_how_to_read_mask(true, true, true), 11);

    // 18. module_settings/patch.rs
    assert_eq!(module_patch_root_kind_verdict(6), 1);
    assert!(module_patch_is_unchanged_echo(false, true, false));
    assert_eq!(module_patch_external_key_verdict(true, false, false), 1);
    assert_eq!(module_patch_apply_key_action(false, true, false, false), 2);
    assert!(module_patch_should_prune_module(0));

    // 19. module_settings/schema.rs (exact 128-bit including i128::MIN / i64::MIN / i64::MAX!)
    assert!(module_schema_map_key_matches(0, 64, b"my_adapter-1"));
    assert!(!module_schema_map_key_matches(0, 64, b"Bad"));
    assert!(module_schema_map_key_matches(1, 8, b"A!@#1234"));
    assert_eq!(module_schema_check_int_range(5_000_000, 1, 10), 0);
    assert_eq!(module_schema_check_int_range(5_000_001, 1, 10), 1);
    assert_eq!(module_schema_check_int_range(11_000_000, 1, 10), 2);
    assert_eq!(
        module_schema_check_int_range(i128::from(i64::MIN) * 1_000_000, i64::MIN, 0),
        0
    );
    assert_eq!(
        module_schema_check_int_range(i128::from(i64::MAX) * 1_000_000, 0, i64::MAX),
        0
    );
    assert_eq!(
        module_schema_check_int_range(i128::MIN, i64::MIN, i64::MAX),
        1
    );
    assert!(module_schema_check_usd_cents_range(2_500_000, 100, 500));
    assert!(module_schema_check_usd_cents_range(
        i128::from(i64::MIN) * 10_000,
        i64::MIN,
        i64::MAX
    ));
    assert!(!module_schema_check_usd_cents_range(
        i128::from(i64::MAX) * 10_000 + 1,
        i64::MIN,
        i64::MAX
    ));
    assert!(module_schema_check_text_len("🙂🙂".as_bytes(), 2));
    assert!(!module_schema_check_text_len("🙂🙂".as_bytes(), 1));
    assert_eq!(
        module_schema_adapter_map_entry_verdict(true, false, true, true),
        1
    );
    assert_eq!(module_schema_check_collection_bounds(3, 10, 10), 0);
    assert_eq!(module_schema_check_collection_bounds(4, 1, 10), 1);

    // 20. project_ref.rs
    assert!(project_ref_is_active(false));
    let pname = "  Core  ";
    assert_eq!(
        project_ref_trim_named_span(Some(pname.as_bytes())).map(|(lo, hi)| &pname[lo..hi]),
        Some("Core")
    );
    assert_eq!(project_ref_trim_named_span(None), None);
    assert_eq!(project_ref_match_verdict(true, false, 1), 1);
    assert!(project_ref_list_is_empty(0));

    // ── Part C (21..30) ─────────────────────────────────────────────────────────────────────

    // 21. protocol.rs
    assert_eq!(protocol_engine_api_compat(), 1);
    assert_eq!(protocol_engine_phase_parse(b"stopping"), 2);
    assert_eq!(protocol_awake_state_parse(b"silent"), 2);
    assert_eq!(protocol_power_source_parse(b"ac"), 0);
    assert_eq!(protocol_error_code_parse(b"idempotency_conflict"), 4);
    assert_eq!(protocol_control_op_parse(b"extension"), 7);

    // 22. questions_evidence.rs
    assert!(questions_evidence_is_eligible(0, 2, false, false, false));
    assert!(!questions_evidence_is_eligible(0, 2, false, true, false));
    assert!(questions_evidence_segment_nonblank(b"yes"));
    assert!(questions_evidence_include_answer_text(
        true,
        true,
        b"go ahead"
    ));

    // 23. sessions/brief.rs
    assert_eq!(session_brief_handover_message_plan(None), (1, 0, 0));
    assert_eq!(session_brief_handover_message_plan(Some(b"  ")), (0, 2, 2));
    assert_eq!(
        session_brief_handover_message_plan(Some(b" hi ")),
        (2, 1, 3)
    );
    assert_eq!(session_brief_handover_budget(100, 50, 200), 15_649);
    assert_eq!(session_brief_said_flags(3), 3);
    assert_eq!(session_brief_bad_end_kind(5), 4);
    let mut dedup = [0u8; 4];
    let dn = session_brief_dedup_earlier_bad_ends(&[2, 4, 3, 4, 6, 5], &mut dedup);
    assert_eq!(&dedup[..dn], &[2, 1, 3, 4]);
    assert_eq!(session_brief_outcome_notice_mask(false, false, 0, 1, 2), 7);

    // 24. sessions/left_folder.rs
    assert_eq!(session_left_why_parse(b"merged"), 1);
    assert_eq!(session_left_reason_parse(b"other_folder"), 0);
    assert!(session_left_reason_is_fork_specific(2));
    assert!(session_left_folder_has_stays_clause(0, true));

    // 25. setting_changes.rs
    assert_eq!(setting_changes_kept_limit(), 50);
    assert!(setting_changes_core_spec_tracked(true, false));
    assert_eq!(setting_changes_diff_mode(false, true), 2);
    assert_eq!(setting_changes_var_entry_action(true, true, false), 2);

    // 26. setting_specs.rs (all 48 keys round-trip)
    let all_keys = [
        "provider",
        "model",
        "reasoning_effort",
        "default_models",
        "default_efforts",
        "pinned_models",
        "program_paths",
        "permission_mode",
        "default_permission_modes",
        "env_vars",
        "provider_env_vars",
        "memory_enabled",
        "memory_mode",
        "skills_delivery",
        "ask_user_enabled",
        "delegation_answers",
        "project_coordinator",
        "restore_commands",
        "chained_turns_limit",
        "skills_mode",
        "agent_counters_from",
        "chat_keep_place",
        "chat_show_actions",
        "chat_unfold_letters",
        "assistant_enabled",
        "assistant_tasks_to_one",
        "assistant_tasks_to_all",
        "keep_awake",
        "notices.without_windows",
        "notices.needs_you",
        "notices.finished",
        "notices.commands",
        "notices.limits",
        "notices.limits_at",
        "notices.limits_by_window",
        "notices.sound",
        "notices.focus",
        "notices.when",
        "notices.quiet_hours",
        "notices.questions_pass",
        "tickets.auto_launch_limit",
        "tickets.resume_after_unblock",
        "tickets.merged_pr_lane",
        "tickets.after_done",
        "tickets.auto_cleanup_worktrees",
        "tickets.new_tickets_use_worktree",
        "tickets.new_tickets_auto_merge",
        "tickets.worktree_setup_commands",
    ];
    for (idx, k) in all_keys.iter().enumerate() {
        assert_eq!(setting_specs_find_index(k.as_bytes()), idx as u8);
        assert_ne!(setting_specs_scope_mask(idx as u8), 0);
        assert!(setting_specs_accepts_kind(idx as u8) <= 13);
        assert!(setting_specs_changed_by_kind(idx as u8) <= 6);
        assert!(setting_specs_flags(idx as u8) <= 23);
    }
    assert_eq!(setting_specs_find_index(b"unknown_key"), 255);
    assert_eq!(setting_specs_scope_mask(48), 0);

    // 27. teams/identity.rs
    assert_eq!(team_identity_branch_slot_kind_parse(b"edge"), 0);
    assert!(team_identity_lane_is_main(b"main"));
    assert_eq!(team_identity_split_state_parse(b"open"), 0);
    assert_eq!(team_identity_branch_state_parse(b"completed"), 1);
    assert_eq!(team_identity_delivery_kind_parse(b"root_start"), 3);
    assert_eq!(team_identity_continuation_state_parse(b"held_cycles"), 1);

    // 28. teams/place.rs
    assert!(team_place_is_ordered_step_kind(4));
    assert!(team_place_go_on_should_visit(false, true, 1, 2));
    assert_eq!(team_place_start_node_index(&[4, 0, 1]), 1);
    assert_eq!(
        team_place_select_run_step(3, &[0, 2], &[true, true], &[false, false], &[100, 100]),
        Some((2, 0))
    );
    assert_eq!(
        team_place_select_run_step(3, &[2, 0], &[false, false], &[false, false], &[100, 200]),
        Some((0, 2))
    );

    // 29. teams/shared.rs
    assert!(team_shared_same_agent(1, 0, 2, 0, 3));
    assert_eq!(
        team_shared_as_worked_inherit_mask(true, false, false, true, false, false),
        51
    );
    assert_eq!(
        team_shared_check_conversation_mask(
            true, true, true, true, false, false, true, true, false, false
        ),
        14
    );
    assert!(team_shared_check_fallback_invalid(true, 2, false));
    assert!(team_shared_warn_own_judge(true, true));

    // 30. telemetry/stats.rs
    assert_eq!(telemetry_stats_format_plan_share_mode(0.3), 1);
    assert_eq!(telemetry_stats_format_plan_share_mode(f64::NAN), 0);
    assert_eq!(
        telemetry_stats_compute_plan_share(50.0, 2.0, 10.0, true),
        10.0
    );
    assert_eq!(
        telemetry_stats_compute_plan_share(50.0, 20.0, 10.0, true),
        50.0
    );
    assert_eq!(
        telemetry_stats_compute_plan_share(50.0, 2.0, 10.0, false),
        -1.0
    );
    assert!(telemetry_stats_efficiency_is_partial(5, 4, false, false));
    assert!(telemetry_stats_nonneg_finite_valid(0.0));
    assert!(!telemetry_stats_nonneg_finite_valid(f64::INFINITY));
    assert_eq!(telemetry_stats_cost_per_shipped(10.0, 4, 2), 2.5);
    assert_eq!(telemetry_stats_cost_per_shipped(10.0, 0, 0), -1.0);
}

#[test]
fn batch19_abi_v22_parity() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert_eq!(EXPECTED_ABI_VERSION, 29);

    // ── Part A (1..9) ───────────────────────────────────────────────────────────────────────

    // 1. effective_settings.rs
    assert_eq!(effective_settings_memory_mode(0, false, 0), 1);
    assert_eq!(effective_settings_memory_mode(1, false, 0), 4);
    assert_eq!(effective_settings_memory_mode(0, true, 2), 2);
    assert_eq!(effective_settings_memory_mode(2, true, 99), 4);
    assert!(effective_settings_bool_flag(true, false, false));
    assert!(!effective_settings_bool_flag(true, true, false));
    assert!(!effective_settings_bool_flag(false, false, true));
    assert!(effective_settings_bool_flag(false, true, true));
    assert_eq!(effective_settings_u32_with_default(false, 5, 60), 60);
    assert_eq!(effective_settings_u32_with_default(true, 0, 60), 0);
    assert_eq!(effective_settings_switched_off_memory(true, false), 1);
    assert_eq!(effective_settings_switched_off_memory(true, true), 255);
    assert_eq!(effective_settings_switched_off_memory(false, false), 255);
    assert_eq!(
        effective_settings_steps_first_insert_pos(3, true, 1, false, 4),
        1
    );
    assert_eq!(
        effective_settings_steps_first_insert_pos(3, true, 1, true, 4),
        usize::MAX
    );
    assert_eq!(
        effective_settings_steps_first_insert_pos(3, false, 0, false, 4),
        3
    );
    assert_eq!(
        effective_settings_steps_first_insert_pos(4, false, 0, false, 4),
        usize::MAX
    );
    assert!(effective_settings_is_for_another_provider(
        4, true, b"claude", true, b"codex"
    ));
    assert!(!effective_settings_is_for_another_provider(
        4, true, b"claude", true, b"claude"
    ));
    assert!(!effective_settings_is_for_another_provider(
        2, true, b"claude", true, b"codex"
    ));

    // 2. effective_settings_redacted.rs
    assert!(effective_settings_redacted_flag());
    assert!(effective_settings_redacted_count_matches(3, 3, 2, 2));
    assert!(!effective_settings_redacted_count_matches(3, 2, 2, 2));
    assert!(effective_settings_redacted_scope_preserved(
        2, 2, b"proj-1", b"proj-1", true
    ));
    assert!(!effective_settings_redacted_scope_preserved(
        2, 2, b"proj-1", b"proj-1", false
    ));
    assert!(!effective_settings_redacted_scope_preserved(
        2, 4, b"proj-1", b"proj-1", true
    ));
    assert!(!effective_settings_redacted_scope_preserved(
        9, 9, b"proj-1", b"proj-1", true
    ));

    // 3. error_log/text.rs
    assert_eq!(error_log_times_header_mode(1), 0);
    assert_eq!(error_log_times_header_mode(2), 1);
    assert_eq!(error_log_times_header_mode(0), 1);
    assert_eq!(error_log_permission_mode_label_tag(false, 0), 255);
    assert_eq!(error_log_permission_mode_label_tag(true, 0), 0);
    assert_eq!(error_log_permission_mode_label_tag(true, 1), 1);
    assert_eq!(error_log_permission_mode_label_tag(true, 2), 255);
    let emask = error_log_case_optional_mask(true, true, false, true, true);
    assert_eq!(emask, 27);
    assert_eq!(error_log_case_line_count(emask, 4), 9);
    assert_eq!(error_log_case_line_count(0, 0), 1);

    // 4. knowledge/profile_changes.rs
    assert!(!profile_changes_validate_nonempty(0));
    assert!(profile_changes_validate_nonempty(1));
    assert_eq!(profile_changes_field_action(false, false), 0);
    assert_eq!(profile_changes_field_action(true, true), 1);
    assert_eq!(profile_changes_field_action(true, false), 2);
    assert!(profile_changes_serialized_is_object(true));
    assert!(!profile_changes_serialized_is_object(false));
    assert_eq!(profile_changes_apply_plan(0, true, true), 1);
    assert_eq!(profile_changes_apply_plan(1, false, true), 2);
    assert_eq!(profile_changes_apply_plan(1, true, false), 3);
    assert_eq!(profile_changes_apply_plan(1, true, true), 0);

    // 5. ops/cut_secrets_exprs.rs
    for pfx in [&b"b"[..], b"br", b"c", b"f", b"fr", b"r", b"rb", b"u"] {
        assert!(cut_secrets_exprs_is_string_prefix(pfx));
    }
    assert!(!cut_secrets_exprs_is_string_prefix(b"R"));
    assert!(!cut_secrets_exprs_is_string_prefix(b"rf"));
    assert!(cut_secrets_exprs_is_default_callee(b"unwrap_or_else"));
    assert!(cut_secrets_exprs_is_default_callee(b"Get_Or_Insert_With"));
    assert!(cut_secrets_exprs_is_default_callee(b"APIKEY"));
    assert!(!cut_secrets_exprs_is_default_callee(b"format"));
    assert!(cut_secrets_exprs_is_behind_sign(b"x || r", b"r"));
    assert!(cut_secrets_exprs_is_behind_sign(b"x else ", b""));
    assert!(!cut_secrets_exprs_is_behind_sign(b"fn_name ", b""));
    assert_eq!(cut_secrets_exprs_skip_generics_offset(b"<Vec<u8>>(x)"), 9);
    assert_eq!(cut_secrets_exprs_skip_generics_offset(b"<bad\n>(x)"), 0);
    assert!(cut_secrets_exprs_is_default_call_open(
        b'(',
        b"coalesce",
        false,
        false
    ));
    assert!(cut_secrets_exprs_is_default_call_open(
        b'(',
        b"MyClient",
        true,
        false
    ));
    assert!(cut_secrets_exprs_is_default_call_open(
        b'{', b"", false, true
    ));
    assert!(!cut_secrets_exprs_is_default_call_open(
        b'[', b"", true, true
    ));
    assert!(!cut_secrets_exprs_quote_is_value(
        true, true, true, b'(', 1, false, true
    ));
    assert!(cut_secrets_exprs_quote_is_value(
        false, true, false, b'(', 1, true, false
    ));
    assert!(!cut_secrets_exprs_quote_is_value(
        false, true, false, b'(', 0, true, false
    ));
    assert!(cut_secrets_exprs_qualifies_unassigned(
        false, false, false, true, false, false, false
    ));
    assert!(!cut_secrets_exprs_qualifies_unassigned(
        true, true, true, true, true, true, true
    ));
    assert!(cut_secrets_exprs_is_multiline_call(
        b"os.getenv",
        b"os.getenv(\n  \"DB_PASS\",\n  \"super_secret_val\"\n)"
    ));
    assert!(!cut_secrets_exprs_is_multiline_call(
        b"ab12",
        b"ab12(\n  \"x\"\n)"
    ));

    // 6. ops/cut_secrets_keys.rs
    assert_eq!(cut_secrets_keys_detect_quote_kind(b"\"a\""), 0);
    assert_eq!(cut_secrets_keys_detect_quote_kind(b"'a'"), 1);
    assert_eq!(cut_secrets_keys_detect_quote_kind(b"`a`"), 2);
    assert_eq!(cut_secrets_keys_detect_quote_kind(b"\\\"a\\\""), 3);
    assert_eq!(cut_secrets_keys_detect_quote_kind(b"\\'a\\'"), 4);
    assert_eq!(cut_secrets_keys_detect_quote_kind(b"plain"), 255);
    assert_eq!(cut_secrets_keys_floor_char_boundary("aé".as_bytes(), 2), 1);
    assert_eq!(
        cut_secrets_keys_parse_quoted_segment(b"x = \"hello\"", 4),
        Some((0, 4, 11, 5, 10))
    );
    assert_eq!(
        cut_secrets_keys_parse_quoted_segment(b"\\\"ab\\\"", 0),
        Some((3, 0, 6, 2, 4))
    );
    assert_eq!(
        cut_secrets_keys_skip_concat_connector(b"\"a\", b\"c\"", 3),
        Some((6, true))
    );
    assert_eq!(
        cut_secrets_keys_skip_concat_connector(b"\"a\" .. \"b\"", 3),
        Some((7, false))
    );
    assert!(cut_secrets_keys_has_private_key_header(
        b"-----BEGIN RSA PRIVATE KEY-----\n"
    ));
    assert!(cut_secrets_keys_has_private_key_header(
        b"-----BEGIN PRIVATE KEY-----"
    ));
    assert!(!cut_secrets_keys_has_private_key_header(
        b"-----BEGIN PUBLIC KEY-----"
    ));
    assert!(!cut_secrets_keys_has_private_key_header(
        b"-----BEGIN RSA  PRIVATE KEY-----"
    ));
    assert!(cut_secrets_keys_contains_private_key_end(
        b"x\n  -----END EC PRIVATE KEY-----  \n"
    ));
    assert_eq!(
        cut_secrets_keys_classify_pem_chunk(b"MIIEvQIBADAN\n-----END PRIVATE KEY-----"),
        2
    );
    assert_eq!(
        cut_secrets_keys_classify_pem_chunk(b"Proc-Type: 4,ENCRYPTED\nMIIEvQIB"),
        1
    );
    assert_eq!(cut_secrets_keys_classify_pem_chunk(b"bad line!"), 0);
    assert!(cut_secrets_keys_should_insert_newline(
        false,
        b"-----BEGIN KEY-----  ",
        b"MIIE"
    ));
    assert!(!cut_secrets_keys_should_insert_newline(
        true, b"abc\n", b"def"
    ));

    // 7. ops/cut_secrets_shell.rs
    assert!(cut_secrets_shell_is_placeholder_decision(
        true,
        false,
        b"",
        false,
        b"OTHER_VAR"
    ));
    assert!(!cut_secrets_shell_is_placeholder_decision(
        true,
        false,
        b":-x",
        false,
        b"OTHER_VAR"
    ));
    assert_eq!(
        cut_secrets_shell_find_balanced_end(b"${A:-${B:-fallback}} rest"),
        20
    );
    assert_eq!(cut_secrets_shell_find_balanced_end(b"${A:-\n}"), 0);
    assert!(cut_secrets_shell_looks_like_new_statement(b"export FOO=1"));
    assert!(!cut_secrets_shell_looks_like_new_statement(b"foo == bar"));
    assert!(!cut_secrets_shell_looks_like_new_statement(b"foo::bar"));
    assert_eq!(
        cut_secrets_shell_multiline_rhs_start(b"SECRET =\n  \"val\"", 8, 7, b"SECRET", false),
        11
    );
    assert_eq!(
        cut_secrets_shell_multiline_rhs_start(b"SECRET=\nOTHER=1", 7, 6, b"SECRET", false),
        usize::MAX
    );
    assert!(cut_secrets_shell_starts_with_new_or_await(
        b"new SecretBox<str>(\"x\")"
    ));
    assert!(cut_secrets_shell_starts_with_new_or_await(
        b"await fetch() ?? \"x\""
    ));
    assert!(!cut_secrets_shell_starts_with_new_or_await(b"plain text"));
    assert!(cut_secrets_shell_is_no_space_colon_expr(
        b"env||\"secret\"",
        true
    ));
    assert!(!cut_secrets_shell_is_no_space_colon_expr(
        b"env||\"secret\"",
        false
    ));
    assert!(cut_secrets_shell_continues_across_newline(
        0,
        b'x' as u32,
        b"foo or",
        b"bar"
    ));
    assert!(cut_secrets_shell_continues_across_newline(
        0,
        b'x' as u32,
        b"foo",
        b"  .bar()"
    ));
    assert!(cut_secrets_shell_is_conditional_or_multiline_code_expr(
        b"a ? \"b\" : \"c\""
    ));
    assert!(cut_secrets_shell_is_conditional_or_multiline_code_expr(
        b"x if ok else \"y\""
    ));
    assert!(!cut_secrets_shell_is_conditional_or_multiline_code_expr(
        b"hello world"
    ));
    assert_eq!(
        cut_secrets_shell_find_quote_end(b"abc\\\"def\"x", b'"', false),
        8
    );
    assert_eq!(cut_secrets_shell_find_quote_end(b"abc\\\"x", b'"', true), 3);

    // 8. ops/hidden_values_fields.rs
    assert_eq!(
        hidden_fields_split_authority(b"user:pass@host.test/path?q=1"),
        19
    );
    assert_eq!(
        hidden_fields_split_path_and_query(b"/v1/items?token=abc#frag"),
        9
    );
    assert_eq!(
        hidden_fields_strip_header_prefix_span(
            b"  Authorization : Bearer tok123  ",
            b"authorization"
        ),
        Some((18, 31))
    );
    assert!(hidden_fields_is_authorization_name(b"Proxy-Authorization"));
    assert!(!hidden_fields_is_authorization_name(b"Content-Type"));
    assert!(hidden_fields_is_simple_key(b"db.user_1-a"));
    assert!(!hidden_fields_is_simple_key(b"bad key"));
    assert!(hidden_fields_is_var_placeholder(b"  ${API_KEY}  "));
    assert!(!hidden_fields_is_var_placeholder(b"${API_KEY:-literal}"));
    assert!(hidden_fields_is_var_placeholder(b"{{secret:prod}}"));
    assert!(hidden_fields_is_var_placeholder(b"<token>"));
    assert!(hidden_fields_is_public_place(b"https://example.test/a"));
    assert!(hidden_fields_is_public_place(b"/opt/ann/config"));
    assert!(!hidden_fields_is_public_place(b"sk-secret-token-12345"));
    assert!(hidden_fields_is_known_auth_scheme(b"Bearer"));
    assert!(hidden_fields_is_known_auth_scheme(b"API-KEY"));
    assert!(!hidden_fields_is_known_auth_scheme(b"Digest"));
    assert_eq!(
        hidden_fields_auth_value_action(false, false, false, true, 4, false, false, false, false),
        1
    );
    assert_eq!(
        hidden_fields_auth_value_action(false, false, false, false, 16, false, false, false, false),
        2
    );
    assert_eq!(
        hidden_fields_auth_value_action(false, false, false, false, 8, false, false, false, false),
        3
    );
    assert_eq!(
        hidden_fields_auth_value_action(false, true, false, true, 20, true, false, false, false),
        0
    );

    // 9. words.rs
    assert!(words_blocker_kind_said_by_agents(4));
    assert!(!words_blocker_kind_said_by_agents(5));
    assert!(words_idea_state_set_by_hand(2));
    assert!(!words_idea_state_set_by_hand(3));
    assert!(!words_bug_state_settled_as(0));
    assert!(words_bug_state_settled_as(3));
    assert!(words_global_executor_of_agents(0));
    assert!(!words_global_executor_of_agents(1));
    assert!(words_memory_mode_of_agents(4));
    assert!(!words_memory_mode_of_agents(2));
    assert_eq!(words_enum_variant_count(18), 7);
    assert_eq!(words_enum_variant_count(20), 0);

    // ── Part B (10..18) ─────────────────────────────────────────────────────────────────────

    // 10. teams/prompts.rs
    assert!(team_prompts_earlier_failure_same_slot(
        true, b"e1", true, b"e1", false, false, 1, 2
    ));
    assert!(team_prompts_earlier_failure_same_slot(
        false, b"", true, b"e1", true, true, 2, 2
    ));
    assert!(team_prompts_failure_include_summary(true, false, 6));
    assert!(!team_prompts_failure_include_summary(true, false, 4));
    assert_eq!(team_prompts_recent_notes_skip(15), 0);
    assert_eq!(team_prompts_recent_notes_skip(25), 5);
    assert_eq!(team_prompts_note_clip_byte_end(b"hello"), 5);
    assert_eq!(team_prompts_step_state_hint_tag(2, false, 0), 0);
    assert_eq!(team_prompts_step_state_hint_tag(3, true, 1), 1);
    assert_eq!(team_prompts_step_state_hint_tag(1, false, 0), 2);
    assert_eq!(team_prompts_step_state_hint_tag(4, false, 0), 3);
    assert_eq!(team_prompts_message_kind_tag(true, false), 0);
    assert_eq!(team_prompts_message_kind_tag(false, true), 1);
    assert_eq!(team_prompts_message_kind_tag(false, false), 2);
    assert_eq!(team_prompts_news_kind_tag(4), 0);
    assert_eq!(team_prompts_news_kind_tag(2), 1);
    assert_eq!(team_prompts_news_kind_tag(3), 2);
    assert!(team_prompts_sentence_needs_stop(b"single line"));
    assert!(!team_prompts_sentence_needs_stop(b"line1\nline2"));

    // 11. teams/prompts_handoff.rs
    assert_eq!(team_handoff_clip_byte_end(b"short"), 5);
    assert!(team_handoff_is_delivered_kind(0));
    assert!(team_handoff_is_delivered_kind(1));
    assert!(!team_handoff_is_delivered_kind(2));
    assert!(!team_handoff_title_is_retry(1));
    assert!(team_handoff_title_is_retry(2));
    assert_eq!(team_handoff_legacy_select_index(1, 7), 7);
    assert_eq!(team_handoff_legacy_select_index(2, 7), usize::MAX);
    assert_eq!(team_handoff_wake_label_mode(true, false, 1), 1);
    assert_eq!(team_handoff_wake_label_mode(false, false, 1), 0);
    assert_eq!(team_handoff_wake_label_mode(false, true, 1), 2);
    assert_eq!(team_handoff_wake_label_mode(false, true, 2), 3);
    assert!(team_handoff_history_skip(false, false, 5, true, false));
    assert!(team_handoff_history_skip(false, false, 7, false, true));
    assert!(!team_handoff_history_skip(false, false, 4, true, false));
    assert_eq!(team_handoff_history_suffix_tag(7, true, false, false), 2);
    assert_eq!(team_handoff_history_suffix_tag(7, false, false, false), 3);
    assert_eq!(team_handoff_history_suffix_tag(4, true, true, false), 4);
    assert_eq!(team_handoff_history_suffix_tag(4, true, false, true), 2);

    // 12. tool_policy/prompt.rs
    assert!(tool_policy_prompt_is_message_required_tool(
        b"backlog_submit_for_review"
    ));
    assert!(!tool_policy_prompt_is_message_required_tool(b"app_map"));
    assert_eq!(tool_policy_prompt_names_header_mode(false, 3, false), 0);
    assert_eq!(tool_policy_prompt_names_header_mode(true, 0, false), 1);
    assert_eq!(tool_policy_prompt_names_header_mode(true, 2, true), 2);
    assert_eq!(tool_policy_prompt_names_header_mode(true, 2, false), 3);
    assert_eq!(tool_policy_prompt_questions_mode(true, false), 1);
    assert_eq!(tool_policy_prompt_questions_mode(false, false), 2);
    assert_eq!(tool_policy_prompt_questions_mode(false, true), 0);
    assert_eq!(tool_policy_prompt_after_turn_mask(true, true), 3);
    assert_eq!(tool_policy_prompt_memory_mode_tag(0, 4, true), 0);
    assert_eq!(tool_policy_prompt_memory_mode_tag(0, 2, true), 1);
    assert_eq!(tool_policy_prompt_memory_mode_tag(0, 1, true), 2);
    assert_eq!(tool_policy_prompt_memory_mode_tag(0, 1, false), 3);
    assert_eq!(tool_policy_prompt_memory_mode_tag(1, 1, true), 5);
    assert_eq!(tool_policy_prompt_memory_mode_tag(1, 4, true), 6);
    assert!(tool_policy_prompt_switched_off_included(false, 16, false));
    assert!(!tool_policy_prompt_switched_off_included(false, 11, false));
    assert_eq!(
        tool_policy_prompt_section_mask(true, true, true, true, true, true, true, true),
        223
    );

    // 13. triggers/admission.rs
    assert!(trigger_admission_is_event_kind(2));
    assert!(trigger_admission_is_event_kind(3));
    assert!(trigger_admission_is_event_kind(6));
    assert!(!trigger_admission_is_event_kind(0));
    assert_eq!(
        trigger_admission_webhook_source_span(b"  github  "),
        Some((2, 8))
    );
    assert_eq!(trigger_admission_webhook_source_span(b"   "), None);
    assert_eq!(trigger_admission_webhook_label_mode(true, true), 3);
    assert_eq!(trigger_admission_arrival_label_mode(1), 1);
    assert_eq!(trigger_admission_agent_closed_parts_mask(true, true), 3);
    assert!(trigger_admission_source_changed(2, 3, true, true, true));
    assert!(!trigger_admission_source_changed(0, 1, false, false, false));

    // 14. triggers/edit.rs
    assert!(trigger_edit_is_editable_field(b"conversation_reset_hours"));
    assert!(!trigger_edit_is_editable_field(b"revision"));
    assert!(trigger_edit_is_identity_field(b"trigger_id"));
    assert!(trigger_edit_is_other_target_field(b"board_action"));
    assert_eq!(trigger_edit_new_defaults(false, 2), [1, 1, 0, 24, 3]);
    assert_eq!(trigger_edit_new_defaults(true, 4), [0, 0, 1, 24, 0]);
    assert_eq!(trigger_edit_string_value_action(b"name", true), 0);
    assert_eq!(trigger_edit_string_value_action(b"model", true), 1);
    assert_eq!(
        trigger_edit_post_change_flags(false, true, false, false, false),
        3
    );

    // 15. triggers/eval.rs
    assert_eq!(
        trigger_eval_quota(
            true, true, 1, 60, 80, true, true, 10_000_000, 85.0, 1_000_000, false, 0, 7_000_000
        ),
        (0, 6_400_000)
    );
    assert_eq!(
        trigger_eval_quota(
            true,
            true,
            1,
            60,
            80,
            true,
            true,
            10_000_000,
            f64::NAN,
            0,
            false,
            0,
            7_000_000
        )
        .0,
        4
    );
    assert_eq!(trigger_eval_missed_schedule(1000, 999, true), 0);
    assert_eq!(trigger_eval_missed_schedule(1000, 601_000, false), 1);
    assert_eq!(trigger_eval_missed_schedule(1000, 601_001, true), 2);
    assert_eq!(trigger_eval_missed_schedule(1000, 601_001, false), 3);
    assert!(trigger_eval_is_within_minutes(2, 22 * 60, 6 * 60, 2, 120));
    assert!(trigger_eval_is_within_hhmm(2, b"22:00", b"06:00", 2, 120));
    assert!(!trigger_eval_is_within_hhmm(2, b"22:00", b"06:00", 2, 400));
    assert!(trigger_eval_failure_autopause(
        &[2, 2, 2, 1],
        &[false, false, false, false],
        3
    ));
    assert!(!trigger_eval_failure_autopause(
        &[2, 2, 2, 1],
        &[false, true, false, false],
        2
    ));
    assert_eq!(trigger_eval_format_downtime(false, 0), (0, 0, 0));
    assert_eq!(trigger_eval_format_downtime(true, 1_800_000), (1, 30, 0));
    assert_eq!(trigger_eval_format_downtime(true, 5_400_000), (2, 1, 30));
    assert_eq!(trigger_eval_format_downtime(true, 180_000_000), (3, 2, 2));

    // 16. triggers/recipes.rs
    assert_eq!(trigger_recipes_count(), 12);
    assert_eq!(trigger_recipes_find_index(b"quota_burn_warning"), 9);
    assert_eq!(trigger_recipes_find_index(b"unknown"), 255);
    assert_eq!(trigger_recipes_meta(7), Some([0, 3, 1, 3, 4]));
    assert_eq!(trigger_recipes_meta(12), None);
    assert!(trigger_recipes_is_restricted(5));
    assert!(!trigger_recipes_is_restricted(4));
    assert_eq!(trigger_recipes_quota_params(9), Some([2, 1, 60, 80]));
    assert_eq!(trigger_recipes_quota_params(0), None);

    // 17. triggers/records.rs
    assert_eq!(trigger_records_default_source_revision(), 1);
    assert_eq!(
        trigger_records_run_outcome_parse(b"unknown_after_restart"),
        6
    );
    assert_eq!(trigger_records_run_outcome_parse(b"bad"), 255);
    assert!(!trigger_records_run_outcome_is_terminal(0));
    assert!(trigger_records_run_outcome_is_terminal(2));
    assert_eq!(trigger_records_event_state_parse(b"retired"), 4);
    assert!(!trigger_records_event_state_is_settled(0));
    assert!(trigger_records_event_state_is_settled(4));

    // 18. wake_prompts.rs
    assert_eq!(wake_prompts_delegation_returned_mode(4, true), 1);
    assert_eq!(wake_prompts_delegation_returned_mode(5, false), 2);
    assert_eq!(wake_prompts_delegation_result_mode(5, true, false), 0);
    assert_eq!(wake_prompts_delegation_result_mode(6, false, false), 3);
    assert_eq!(wake_prompts_blocker_text_mode(6), 6);
    assert_eq!(wake_prompts_blocker_text_mode(7), 255);
    assert_eq!(wake_prompts_answers_header_mode(false, 2, 2, true), 2);
    assert_eq!(wake_prompts_answer_by_tag(false, false, false, true, 2), 3);
    assert_eq!(wake_prompts_decision_text_mode(2, 0, 4), 7);
    assert_eq!(wake_prompts_decision_text_mode(2, 5, 5), 8);
    assert_eq!(
        wake_prompts_waiting_letters_mode(b"/compact", 3, true, true),
        0
    );
    assert_eq!(
        wake_prompts_waiting_letters_mode(b"hello", 1, true, true),
        6
    );
    assert_eq!(
        wake_prompts_waiting_letters_mode(b"hello", 4, false, false),
        7
    );
    assert_eq!(wake_prompts_unanswered_mail_mode(1), 0);
    assert_eq!(wake_prompts_unanswered_mail_mode(2), 4);
    assert_eq!(wake_prompts_unanswered_mail_mode(4), 4);
    assert_eq!(wake_prompts_unanswered_mail_mode(9), 255);
}

#[test]
fn batch20_abi_v23_parity_and_bugfix_regressions() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);
    assert_eq!(EXPECTED_ABI_VERSION, 29);

    // ── Part A: crates/profile/src/ (22 functions) ──────────────────────────────────────────

    // 1. profile/lib.rs — Bug #1 (pid as libc::pid_t wrap to -1 / -pgid)
    assert!(!profile_is_valid_posix_pid(0));
    assert!(profile_is_valid_posix_pid(1));
    assert!(profile_is_valid_posix_pid(i32::MAX as u32));
    assert!(!profile_is_valid_posix_pid((i32::MAX as u32) + 1));
    assert!(!profile_is_valid_posix_pid(u32::MAX));

    // Bug #2 (profile name traversal / absolute override / reserved namespace)
    assert_eq!(profile_validate_name(b"default"), 0);
    assert_eq!(profile_validate_name(b"work_01-a.b"), 0);
    assert_eq!(profile_validate_name(b""), 1);
    let len65 = vec![b'a'; 65];
    assert_eq!(profile_validate_name(&len65), 2);
    assert_eq!(profile_validate_name(b".aq-preserve-isolated-v1"), 3);
    assert_eq!(profile_validate_name(b".AQ-PRESERVE-ISOLATED-V1"), 3);
    assert_eq!(profile_validate_name(b"/etc/passwd"), 4);
    assert_eq!(profile_validate_name(b".."), 4);
    assert_eq!(profile_validate_name(b"."), 4);
    assert_eq!(profile_validate_name(b"a/b"), 4);
    assert_eq!(profile_validate_name(b"a\\b"), 4);
    assert_eq!(profile_validate_name(b"bad name"), 5);
    assert_eq!(profile_validate_name(b"bad\0name"), 5);
    // P2-3: leading '-' blocked to prevent clap flag injection
    assert_eq!(profile_validate_name(b"-flag"), 5);
    assert_eq!(profile_validate_name(b"--profile"), 5);

    // P1-1: EN-69 fail-closed AQ_PROFILE_DIR classification & choice (never falls through on refused)
    assert_eq!(profile_validate_env_dir_override(b""), 0);
    assert_eq!(profile_validate_env_dir_override(b"/tmp/aq-profile"), 1);
    assert_eq!(profile_validate_env_dir_override(b"   \t\r\n"), 2);
    assert_eq!(profile_validate_env_dir_override(b"/tmp/a\0b"), 2);
    assert_eq!(
        profile_validate_env_dir_override(b"/tmp/.aq-preserve-isolated-v1/p"),
        3
    );
    assert_eq!(
        profile_validate_env_dir_override(b"/tmp/.aq-preserve-isolated-v1\0/p"),
        3
    );

    // Directory selection & EN-69 fail-closed present_or_held
    assert_eq!(profile_default_dir_choice(true, 1, true, true), 0);
    assert_eq!(profile_default_dir_choice(true, 3, true, true), 0);
    assert_eq!(profile_default_dir_choice(false, 1, true, true), 1);
    assert_eq!(profile_default_dir_choice(false, 2, true, true), 5);
    assert_eq!(profile_default_dir_choice(false, 3, true, true), 5);
    assert_eq!(profile_default_dir_choice(false, 0, true, true), 2);
    assert_eq!(profile_default_dir_choice(false, 0, false, true), 3);
    assert_eq!(profile_default_dir_choice(false, 0, false, false), 4);
    assert!(profile_present_or_held(false, false));
    assert!(profile_present_or_held(true, true));
    assert!(!profile_present_or_held(true, false));

    // Lock retry schedule (10 attempts, sleep on 0..=8, fail on 9)
    assert_eq!(profile_lock_retry_action(0, 0), 0);
    assert_eq!(profile_lock_retry_action(0, 1), 1);
    assert_eq!(profile_lock_retry_action(8, 1), 1);
    assert_eq!(profile_lock_retry_action(9, 1), 2);
    assert_eq!(profile_lock_retry_action(0, 2), 3);

    // Bug #6 (owner.token must be 64 hex chars after trim, not arbitrary 1-byte/control text)
    let hex64 = b"  0123456789abcdef0123456789abcdef0123456789abcdef0123456789ABCDEF\n";
    assert!(profile_validate_owner_token(hex64));
    assert!(!profile_validate_owner_token(b"x"));
    assert!(!profile_validate_owner_token(
        b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdeg"
    ));

    // InstanceMetadata validation
    assert_eq!(
        profile_validate_instance_metadata(
            b"default",
            b"inst-01",
            4242,
            1_797_900_000_000,
            b"/tmp/aq/control.sock",
            103
        ),
        0
    );
    assert_eq!(
        profile_validate_instance_metadata(
            b"../evil",
            b"inst-01",
            4242,
            1_797_900_000_000,
            b"/tmp/aq/control.sock",
            103
        ),
        1
    );
    assert_eq!(
        profile_validate_instance_metadata(
            b"default",
            b"",
            4242,
            1_797_900_000_000,
            b"/tmp/aq/control.sock",
            103
        ),
        2
    );
    assert_eq!(
        profile_validate_instance_metadata(
            b"default",
            b"inst-01",
            u32::MAX,
            1_797_900_000_000,
            b"/tmp/aq/control.sock",
            103
        ),
        3
    );
    assert_eq!(
        profile_validate_instance_metadata(
            b"default",
            b"inst-01",
            4242,
            0,
            b"/tmp/aq/control.sock",
            103
        ),
        4
    );
    assert_eq!(
        profile_validate_instance_metadata(
            b"default",
            b"inst-01",
            4242,
            1_797_900_000_000,
            b"/tmp/aq/other.sock",
            103
        ),
        5
    );

    // 2. profile/ordinary_path.rs — Bug #3a (NUL byte & component padding downgrade) + Bug #3b (off-by-one pending)
    assert!(profile_is_reserved_component(b".aq-preserve-isolated-v1"));
    assert!(profile_is_reserved_component(b".AQ-Preserve-Isolated-V1"));
    assert!(!profile_is_reserved_component(b".aq-preserve-isolated-v2"));
    assert_eq!(profile_ordinary_check_lexical_path(b"/tmp/ordinary"), 0);
    assert_eq!(
        profile_ordinary_check_lexical_path(b"/tmp/.aq-preserve-isolated-v1/../ordinary"),
        1
    );
    assert_eq!(profile_ordinary_check_lexical_path(b""), 2);
    let over_4096 = vec![b'a'; 4097];
    assert_eq!(profile_ordinary_check_lexical_path(&over_4096), 3);
    assert_eq!(profile_ordinary_check_lexical_path(b"/tmp/a\0b"), 4);
    // P2-3: NUL byte cannot downgrade Reserved to HeldAmbiguous
    assert_eq!(
        profile_ordinary_check_lexical_path(b"/tmp/.aq-preserve-isolated-v1/a\0b"),
        1
    );
    assert_eq!(
        profile_ordinary_check_lexical_path(b"/tmp/.aq-preserve-isolated-v1\0/ordinary"),
        1
    );
    // 130 components without reserved -> HeldTooManyComponents (5)
    let many_comps = "/a".repeat(130);
    assert_eq!(
        profile_ordinary_check_lexical_path(many_comps.as_bytes()),
        5
    );
    // 130 components WITH reserved -> still Reserved (1), never downgraded to Held!
    let padded_reserved = format!("{}/.aq-preserve-isolated-v1", "/a".repeat(130));
    assert_eq!(
        profile_ordinary_check_lexical_path(padded_reserved.as_bytes()),
        1
    );

    assert_eq!(profile_ordinary_step_verdict(255, 256, 32), 0);
    assert_eq!(profile_ordinary_step_verdict(256, 0, 0), 1);
    assert_eq!(profile_ordinary_step_verdict(0, 257, 0), 1);
    assert_eq!(profile_ordinary_step_verdict(0, 0, 33), 2);

    assert_eq!(profile_ordinary_part_transition(0, false, 0, false), 0);
    assert_eq!(profile_ordinary_part_transition(1, true, 0, false), 6);
    assert_eq!(profile_ordinary_part_transition(1, false, 0, false), 3);
    assert_eq!(profile_ordinary_part_transition(2, true, 0, false), 7);
    assert_eq!(profile_ordinary_part_transition(2, false, 0, false), 4);
    assert_eq!(profile_ordinary_part_transition(3, false, 0, true), 5);
    assert_eq!(profile_ordinary_part_transition(3, false, 1, false), 1);
    assert_eq!(profile_ordinary_part_transition(3, false, 2, false), 2);
    assert_eq!(profile_ordinary_part_transition(3, false, 3, false), 8);
    assert_eq!(profile_ordinary_anchor_verdict(10, true, true), 0);
    assert_eq!(profile_ordinary_anchor_verdict(10, true, false), 1);
    assert_eq!(profile_ordinary_anchor_verdict(255, false, false), 0);
    assert_eq!(profile_ordinary_anchor_verdict(256, false, false), 2);
    assert_eq!(profile_ordinary_classify_fault(0), 0);
    assert_eq!(profile_ordinary_classify_fault(1), 1);
    assert_eq!(profile_ordinary_classify_fault(5), 2);

    // 3. profile/ordinary_socket.rs — Bug #4 (Darwin 103 / Linux 107 sun_path + NUL)
    assert_eq!(
        profile_ordinary_socket_validate_path(b"control.sock", 103),
        0
    );
    assert_eq!(
        profile_ordinary_socket_validate_path(b"/tmp/aq/control.sock", 103),
        0
    );
    assert_eq!(profile_ordinary_socket_validate_path(b"", 103), 1);
    assert_eq!(
        profile_ordinary_socket_validate_path(b"/tmp/a\0b/control.sock", 103),
        2
    );
    assert_eq!(
        profile_ordinary_socket_validate_path(b"/tmp/aq/control.sock/", 103),
        3
    );
    assert_eq!(
        profile_ordinary_socket_validate_path(b"/tmp/aq/control.sock/.", 103),
        3
    );
    assert_eq!(
        profile_ordinary_socket_validate_path(b"/tmp/.aq-preserve-isolated-v1/control.sock", 103),
        4
    );
    let sock_103 = format!("/{}/control.sock", "a".repeat(89));
    assert_eq!(sock_103.len(), 103);
    assert_eq!(
        profile_ordinary_socket_validate_path(sock_103.as_bytes(), 103),
        0
    );
    let sock_104 = format!("/{}/control.sock", "a".repeat(90));
    assert_eq!(sock_104.len(), 104);
    assert_eq!(
        profile_ordinary_socket_validate_path(sock_104.as_bytes(), 103),
        5
    );
    assert_eq!(
        profile_ordinary_socket_validate_path(sock_104.as_bytes(), 107),
        0
    );
    let sock_108 = format!("/{}/control.sock", "a".repeat(94));
    assert_eq!(sock_108.len(), 108);
    assert_eq!(
        profile_ordinary_socket_validate_path(sock_108.as_bytes(), 256),
        5
    );
    assert!(profile_ordinary_socket_direct_singular(true, 1));
    assert!(!profile_ordinary_socket_direct_singular(true, 2));
    assert!(profile_ordinary_socket_identity_unchanged(
        7, 42, true, 1, 7, 42, true
    ));
    assert!(!profile_ordinary_socket_identity_unchanged(
        7, 42, true, 1, 7, 43, true
    ));

    // 4. profile/profile_lock.rs
    assert!(profile_lock_direct_file(true, 1));
    assert!(!profile_lock_direct_file(false, 1));
    assert!(!profile_lock_direct_file(true, 2));
    assert!(profile_lock_same_file(true, 1, 9, 100, true, 1, 9, 100));
    assert!(!profile_lock_same_file(true, 1, 9, 100, true, 1, 9, 101));
    assert_eq!(profile_lock_open_precheck(0, true, 1, false), 0);
    assert_eq!(profile_lock_open_precheck(0, true, 2, false), 3);
    assert_eq!(profile_lock_open_precheck(1, false, 0, true), 1);
    assert_eq!(profile_lock_open_precheck(1, false, 0, false), 2);
    assert_eq!(profile_lock_open_precheck(2, false, 0, true), 4);

    // 5. profile/ordinary_probe.rs — Bug #5 (stale dangling symlink + empty instance_id / bad pid)
    assert!(profile_probe_stale_metadata(true, false));
    assert!(profile_probe_stale_metadata(false, true));
    assert!(!profile_probe_stale_metadata(false, false));
    assert_eq!(
        profile_probe_classify_locked(true, true, b"inst-1", 1234, true, true, b"inst-1", 1234),
        0
    );
    assert_eq!(
        profile_probe_classify_locked(false, true, b"inst-1", 1234, true, true, b"inst-1", 1234),
        1
    );
    assert_eq!(
        profile_probe_classify_locked(true, true, b"inst-1", 1234, false, true, b"inst-1", 1234),
        2
    );
    assert_eq!(
        profile_probe_classify_locked(true, true, b"inst-1", 1234, true, false, b"inst-1", 1234),
        3
    );
    assert_eq!(
        profile_probe_classify_locked(true, false, b"", 0, true, true, b"inst-1", 1234),
        4
    );
    assert_eq!(
        profile_probe_classify_locked(true, true, b"", 1234, true, true, b"", 1234),
        5
    );
    assert_eq!(
        profile_probe_classify_locked(true, true, b"inst-1", u32::MAX, true, true, b"inst-1", 1234),
        6
    );

    // ── Part B: crates/scoped-read-api/src/ (16 functions) ──────────────────────────────────

    // 6. query.rs — Bug #7a (overflow-proof exact_page_limit including >8192-byte tokens)
    assert!(scoped_read_valid_selector(b"q"));
    assert!(scoped_read_valid_selector(b"_-aZ09"));
    assert!(scoped_read_valid_selector(&[b'A'; 64]));
    assert!(!scoped_read_valid_selector(b""));
    assert!(!scoped_read_valid_selector(&[b'A'; 65]));
    assert!(!scoped_read_valid_selector(b"a.b"));
    assert!(!scoped_read_valid_selector(b"a/b"));

    for (tok, expected) in [
        ("1", 1usize),
        ("50", 50),
        ("1.0", 1),
        ("50.0000", 50),
        ("0.0001e4", 1),
        ("50e+000", 50),
        ("50E00", 50),
        ("5000e-2", 50),
        ("0.5e1", 5),
        ("10.0e-1", 1),
        ("1000.000e-3", 1),
        ("0", 0),
        ("-0", 0),
        ("-1", 0),
        ("51", 0),
        ("50.1", 0),
        ("0.1", 0),
        ("01", 0),
        ("1.0000000000000000001", 0),
        ("49.9999999999999999999", 0),
        ("1e99999", 0),
        ("1e-99999", 0),
        ("1e9223372036854775807", 0),
        ("1e", 0),
        ("1.", 0),
    ] {
        assert_eq!(
            scoped_read_exact_page_limit(tok.as_bytes()),
            expected,
            "token={tok}"
        );
    }
    let zeros_9000 = "0".repeat(9000);
    // Rust's hardcoded 8194 cap rejected this valid mathematical 1; Kova handles arbitrary length!
    let big_exact = format!("1{zeros_9000}e-9000");
    assert_eq!(scoped_read_exact_page_limit(big_exact.as_bytes()), 1);
    let big_exp_zeros = format!("1e{zeros_9000}");
    assert_eq!(scoped_read_exact_page_limit(big_exp_zeros.as_bytes()), 1);

    assert_eq!(scoped_read_parse_operation(b"projects.list"), 0);
    assert_eq!(scoped_read_parse_operation(b"threads.list"), 1);
    assert_eq!(scoped_read_parse_operation(b"thread.status"), 2);
    assert_eq!(scoped_read_parse_operation(b"backlog.list"), 3);
    assert_eq!(scoped_read_parse_operation(b"backlog.card"), 4);
    assert_eq!(scoped_read_parse_operation(b"backlog.card.text"), 5);
    assert_eq!(scoped_read_parse_operation(b"thread.answers.list"), 6);
    assert_eq!(scoped_read_parse_operation(b"thread.send"), 255);

    assert_eq!(scoped_read_operation_capability(0), 255);
    assert_eq!(scoped_read_operation_capability(3), 0);
    assert_eq!(scoped_read_operation_capability(5), 1);
    assert_eq!(scoped_read_operation_capability(6), 2);
    assert_eq!(scoped_read_operation_capability(7), 254);

    assert!(scoped_read_operation_revision_matches(
        0,
        b"aq.outside.status.v1"
    ));
    assert!(!scoped_read_operation_revision_matches(
        0,
        b"aq.outside.read.v1"
    ));
    assert!(scoped_read_operation_revision_matches(
        3,
        b"aq.outside.read.v1"
    ));
    assert_eq!(scoped_read_operation_request_bytes(0), 4096);
    assert_eq!(scoped_read_operation_request_bytes(3), 8192);
    assert_eq!(scoped_read_operation_response_bytes(0), 16384);
    assert_eq!(scoped_read_operation_response_bytes(6), 65536);
    assert!(scoped_read_object_shape(b" \r\n\t{}"));
    assert!(!scoped_read_object_shape(b"\xc2\xa0{}"));
    assert!(!scoped_read_object_shape(b"[]"));

    // 7. dto.rs & lib.rs — Bug #7b (strict limit 1..=50 + cursor self-loop guard)
    assert_eq!(scoped_read_operation_arg_mask(0), 1);
    assert_eq!(scoped_read_operation_arg_mask(2), 6);
    assert_eq!(scoped_read_operation_arg_mask(5), 10);
    assert_eq!(scoped_read_operation_arg_mask(6), 7);
    assert!(scoped_read_request_envelope_ok(
        0,
        b"aq.outside.status.v1",
        4096,
        true
    ));
    assert!(!scoped_read_request_envelope_ok(
        0,
        b"aq.outside.status.v1",
        4097,
        true
    ));
    assert!(scoped_read_item_text_bounded(8192));
    assert!(!scoped_read_item_text_bounded(8193));
    assert!(scoped_read_valid_page_bounds(
        0, 50, 50, true, false, false, false
    ));
    assert!(!scoped_read_valid_page_bounds(
        0, 0, 0, false, false, false, false
    ));
    assert!(!scoped_read_valid_page_bounds(
        0, 51, 1, false, false, false, false
    ));
    assert!(!scoped_read_valid_page_bounds(
        0, 10, 0, true, false, false, false
    ));
    assert!(!scoped_read_valid_page_bounds(
        0, 10, 2, false, true, false, false
    ));
    assert!(!scoped_read_valid_page_bounds(
        0, 10, 2, true, false, true, true
    ));
    assert!(scoped_read_valid_card_text_excerpts(1, 0, 8192, 0, 0));
    assert!(scoped_read_valid_card_text_excerpts(2, 0, 100, 1, 0));
    assert!(!scoped_read_valid_card_text_excerpts(2, 1, 10, 1, 10));
    assert!(!scoped_read_valid_card_text_excerpts(0, 0, 0, 0, 0));
    assert!(scoped_read_body_matches_operation(5, 5));
    assert!(!scoped_read_body_matches_operation(5, 4));
    assert!(scoped_read_limited_buffer_can_write(10, 6, 16));
    assert!(!scoped_read_limited_buffer_can_write(10, 7, 16));
    assert!(!scoped_read_limited_buffer_can_write(usize::MAX, 1, 16));
    assert!(scoped_read_enum_tag_valid(0, 3));
    assert!(!scoped_read_enum_tag_valid(0, 4));
    assert!(scoped_read_enum_tag_valid(3, 6));
    assert!(!scoped_read_enum_tag_valid(3, 7));

    // ── Part C: crates/cli/src/ (30 functions) ──────────────────────────────────────────────

    // 8. ext.rs — Bug #13 + P2-1 (control.rs / engine-sdk lowercase module <=32 vs dot-op <=64)
    assert_eq!(cli_ext_clamp_timeout_secs(0), 1);
    assert_eq!(cli_ext_clamp_timeout_secs(30), 30);
    assert_eq!(cli_ext_clamp_timeout_secs(u64::MAX), 3600);
    assert!(cli_ext_validate_ident(b"remote", false));
    assert!(cli_ext_validate_ident(b"voice-gemini", false));
    assert!(cli_ext_validate_ident(b"mod_01", false));
    assert!(!cli_ext_validate_ident(b"pair.open", false));
    assert!(cli_ext_validate_ident(b"pair.open", true));
    assert!(cli_ext_validate_ident(b"revoke-device", true));
    assert!(!cli_ext_validate_ident(b"Browser", false));
    assert!(!cli_ext_validate_ident(b"1mod", false));
    assert!(!cli_ext_validate_ident(b"Pair.open", true));
    assert!(!cli_ext_validate_ident(
        b"abcdefghijklmnopqrstuvwxyz0123456",
        false
    ));
    assert!(cli_ext_validate_ident(
        b"abcdefghijklmnopqrstuvwxyz0123456",
        true
    ));
    assert!(!cli_ext_validate_ident(b"", false));
    assert!(!cli_ext_validate_ident(b"-evil", true));
    assert!(!cli_ext_validate_ident(b"a b", true));
    assert_eq!(cli_ext_exit_code(true, true, true), 0);
    assert_eq!(cli_ext_exit_code(false, true, true), 1);

    // 9. ordinary_open.rs — Bug #8 (HTML attribute injection / XSS / redirect guard)
    assert!(cli_open_validate_http_addr(b"127.0.0.1:43210"));
    assert!(cli_open_validate_http_addr(b"localhost:8080"));
    assert!(cli_open_validate_http_addr(b"[::1]:3000"));
    assert!(!cli_open_validate_http_addr(b"127.0.0.1:0"));
    assert!(!cli_open_validate_http_addr(b"127.0.0.1:65536"));
    assert!(!cli_open_validate_http_addr(b"attacker.example:443"));
    assert!(!cli_open_validate_http_addr(
        b"127.0.0.1:80\" onsubmit=\"alert(1)"
    ));
    assert!(cli_open_validate_bootstrap_code(b"code_ABC-123.xyz~"));
    assert!(!cli_open_validate_bootstrap_code(b""));
    assert!(!cli_open_validate_bootstrap_code(
        b"x\" onfocus=\"evil()"
    ));
    assert!(!cli_open_validate_bootstrap_code(b"<script>"));
    assert_eq!(cli_open_wait_step(0, false, false, 100, 60_000), (0, 60_000));
    assert_eq!(cli_open_wait_step(1, true, false, 1_000, 60_000), (3, 6_000));
    assert_eq!(cli_open_wait_step(1, false, true, 6_000, 6_000), (1, 6_000));
    assert_eq!(
        cli_open_wait_step(1, false, false, 60_000, 60_000),
        (2, 60_000)
    );
    assert_eq!(cli_open_probe_action(0), 0);
    assert_eq!(cli_open_probe_action(1), 1);
    assert_eq!(cli_open_probe_action(2), 2);

    // 10. preserve_isolated.rs — Bug #9 + P1-5 (marker::safe_name 1..=40, [A-Za-z0-9_-], no '.', argv '-' guard)
    assert!(cli_preserve_validate_pilot_name(b"pilot-1"));
    assert!(cli_preserve_validate_pilot_name(b"_pilot_ok"));
    assert!(cli_preserve_validate_pilot_name(&[b'a'; 40]));
    assert!(!cli_preserve_validate_pilot_name(&[b'a'; 41]));
    assert!(!cli_preserve_validate_pilot_name(b"pilot.1"));
    assert!(!cli_preserve_validate_pilot_name(b"--evil-flag"));
    assert!(!cli_preserve_validate_pilot_name(
        b".aq-preserve-isolated-v1"
    ));
    assert!(!cli_preserve_validate_pilot_name(b"../escape"));
    assert!(!cli_preserve_valid_frame_len(0));
    assert!(cli_preserve_valid_frame_len(1));
    assert!(cli_preserve_valid_frame_len(32_768));
    assert!(!cli_preserve_valid_frame_len(32_769));
    assert_eq!(cli_preserve_parse_operator_line(b"status\n"), (0, 0, 0));
    assert_eq!(cli_preserve_parse_operator_line(b"output\r\n"), (1, 0, 0));
    assert_eq!(
        cli_preserve_parse_operator_line(b"start job-1\n"),
        (2, 6, 11)
    );
    assert_eq!(
        cli_preserve_parse_operator_line(b"start _job1\n"),
        (2, 6, 11)
    );
    assert_eq!(
        cli_preserve_parse_operator_line(b"start -job1\n"),
        (2, 6, 11)
    );
    assert_eq!(
        cli_preserve_parse_operator_line(b"upgrade job_9\n"),
        (5, 8, 13)
    );
    assert_eq!(
        cli_preserve_parse_operator_line(b"start bad.dot\n"),
        (14, 0, 0)
    );
    let over40 = format!("start {}\n", "a".repeat(41));
    assert_eq!(
        cli_preserve_parse_operator_line(over40.as_bytes()),
        (14, 0, 0)
    );
    assert_eq!(
        cli_preserve_parse_operator_line(b"status extra\n"),
        (13, 0, 0)
    );
    assert_eq!(cli_preserve_parse_operator_line(b"   \n"), (12, 0, 0));
    assert_eq!(cli_preserve_parse_operator_line(b"status"), (11, 0, 0));
    assert_eq!(cli_preserve_parse_operator_line(b""), (10, 0, 0));
    assert_eq!(cli_preserve_next_request_id(1), 2);
    assert_eq!(cli_preserve_next_request_id(u64::MAX), 0);
    assert!(cli_preserve_frame_correlates(5, true, 5, true));
    assert!(!cli_preserve_frame_correlates(5, true, 5, false));

    // 11. remote.rs — Bug #10 (HTTPS origin validation, port 0, entity IDs, revoked_at_ms == 0)
    assert_eq!(cli_remote_parse_transport(b" Tailscale_Direct_TLS "), 0);
    assert_eq!(cli_remote_parse_transport(b"direct_lan"), 1);
    assert_eq!(cli_remote_parse_transport(b"tailscale_serve_fallback"), 2);
    assert_eq!(cli_remote_parse_transport(b"e2ee_relay"), 3);
    assert_eq!(cli_remote_parse_transport(b"http"), 255);
    assert_eq!(cli_remote_parse_scope(b"owner"), 0);
    assert_eq!(cli_remote_parse_scope(b"observer_readonly"), 1);
    assert_eq!(cli_remote_parse_scope(b"root"), 255);
    assert!(cli_remote_parse_sas(b" 042819 "));
    assert!(!cli_remote_parse_sas(b"12345"));
    assert!(!cli_remote_parse_sas(b"12ab56"));

    // P1-2 & P1-3: full parity with crates/remote/src/model/transport.rs:193-283 + 267-byte max
    assert!(cli_remote_validate_https_origin(
        b"https://mac.tailnet.ts.net:43443"
    ));
    assert!(cli_remote_validate_https_origin(
        b"https://100.64.1.2:43443"
    ));
    assert!(cli_remote_validate_https_origin(
        b"https://[fd7a:115c:a1e0::1]:43443"
    ));
    assert!(cli_remote_validate_https_origin(
        b"https://[fd7a:115c:a1e0:ab12:4843:cd96:6251::]:43443"
    ));
    assert!(cli_remote_validate_https_origin(
        b"https://[::1:2:3:4:5:6:7]"
    ));
    assert!(cli_remote_validate_https_origin(
        b"https://[64:ff9b::192.0.2.33]:43443"
    ));
    assert!(cli_remote_validate_https_origin(
        b"https://[::ffff:192.168.1.1]"
    ));
    // Max-length 253-byte DNS + 8-byte "https://" + 6-byte ":43443" = 267 bytes
    let max_dns = format!(
        "https://{}.{}.{}.{}.{}:43443",
        "a".repeat(61),
        "b".repeat(61),
        "c".repeat(61),
        "d".repeat(61),
        "e".repeat(5)
    );
    assert_eq!(max_dns.len(), 267);
    assert!(cli_remote_validate_https_origin(max_dns.as_bytes()));
    // Forbidden hosts per transport.rs:193-283
    for forbidden in [
        "https://[::1]",
        "https://[::]",
        "https://[ff02::1]",
        "https://[::ffff:7f00:1]",
        "https://[::ffff:127.0.0.1]",
        "https://[::127.0.0.1]",
        "https://[::7f00:1]",
        "https://[FD7A::1]",
        "https://127.0.0.1:43443",
        "https://0.0.0.0:43443",
        "https://255.255.255.255:43443",
        "https://224.0.0.1:43443",
        "https://localhost:43443",
        "https://sub.localhost:43443",
        "https://0x7f000001:43443",
        "https://foo.123:43443",
        "https://Mac.Tailnet.ts.net:43443",
        "http://mac.tailnet.ts.net:43443",
        "https://user:pass@mac.tailnet.ts.net",
        "https://mac.tailnet.ts.net/extra",
        "https://mac.tailnet.ts.net:0",
        "https://999.1.2.3:43443",
        "https://[1:2::3::4]",
    ] {
        assert!(
            !cli_remote_validate_https_origin(forbidden.as_bytes()),
            "should reject {forbidden}"
        );
    }
    assert_eq!(cli_remote_effective_port(false, 0), 43_443);
    assert_eq!(cli_remote_effective_port(true, 0), 0);
    assert_eq!(cli_remote_effective_port(true, 8443), 8443);
    assert!(cli_remote_validate_entity_id(b"req-123:win_1"));
    assert!(!cli_remote_validate_entity_id(b""));
    assert!(!cli_remote_validate_entity_id(b"bad id"));
    // P2-2: fail-closed Option::is_some() semantics (Some(0) -> Revoked=1)
    assert_eq!(cli_remote_device_state_tag(false, 0), 0);
    assert_eq!(cli_remote_device_state_tag(true, 0), 1);
    assert_eq!(cli_remote_device_state_tag(true, 1_797_900_000_000), 1);
    assert_eq!(cli_remote_human_format_mode(0, 0), 0);
    assert_eq!(cli_remote_human_format_mode(7, 0), 1);
    assert_eq!(cli_remote_human_format_mode(7, 3), 2);
    assert_eq!(cli_remote_human_format_mode(8, 0), 3);
    assert_eq!(cli_remote_human_format_mode(9, 0), 4);
    assert_eq!(cli_remote_human_format_mode(4, 0), 5);

    // 12. reports.rs — Bug #11 + P1-4 (BR-46 parity: "new" -> 0, invalid -> 255) + Bug #12
    assert_eq!(cli_reports_parse_standing(b"new"), 0);
    assert_eq!(cli_reports_parse_standing(b"confirmed"), 1);
    assert_eq!(cli_reports_parse_standing(b"in_work"), 2);
    assert_eq!(cli_reports_parse_standing(b"fixed"), 3);
    assert_eq!(cli_reports_parse_standing(b"not_a_bug"), 4);
    assert_eq!(cli_reports_parse_standing(b"NEW"), 255);
    assert_eq!(cli_reports_parse_settle_state(b"new"), 0);
    assert_eq!(cli_reports_parse_settle_state(b"confirmed"), 1);
    assert_eq!(cli_reports_parse_settle_state(b"fixed"), 2);
    assert_eq!(cli_reports_parse_settle_state(b"not_a_bug"), 3);
    assert_eq!(cli_reports_parse_settle_state(b"bogus"), 255);
    assert_eq!(cli_reports_response_verdict(true, true, false), 0);
    assert_eq!(cli_reports_response_verdict(true, true, true), 1);
    assert_eq!(cli_reports_response_verdict(false, true, false), 2);
    assert_eq!(cli_reports_response_verdict(true, false, false), 3);
    assert!(cli_reports_filter_matches(0, false, 0));
    assert!(!cli_reports_filter_matches(3, false, 0));
    assert!(cli_reports_filter_matches(3, true, 3));
    assert!(!cli_reports_filter_matches(1, true, 3));
    assert_eq!(cli_reports_line_attribution_mode(b"proj", b"dev"), 1);
    assert_eq!(cli_reports_line_attribution_mode(b"proj", b""), 0);

    // 13. main.rs — Bug #14 (pair TTL 1..=3600 + non-empty safe bootstrap code)
    assert_eq!(cli_status_exit_code(0), 0);
    assert_eq!(cli_status_exit_code(1), 3);
    assert_eq!(cli_status_exit_code(2), 4);
    assert_eq!(cli_stop_probe_action(0), 0);
    assert_eq!(cli_stop_probe_action(1), 1);
    assert_eq!(cli_stop_probe_action(2), 2);
    assert_eq!(cli_stop_response_exit_code(true, true, false), 0);
    assert_eq!(cli_stop_response_exit_code(true, false, true), 2);
    assert_eq!(cli_stop_response_exit_code(true, false, false), 1);
    assert_eq!(cli_stop_response_exit_code(false, true, false), 1);
    assert!(!cli_pair_validate_ttl_secs(0));
    assert!(cli_pair_validate_ttl_secs(60));
    assert!(!cli_pair_validate_ttl_secs(3601));
    assert_eq!(
        cli_pair_response_exit_code(true, true, true, b"pair_code_123"),
        0
    );
    assert_eq!(cli_pair_response_exit_code(true, true, true, b""), 1);
    assert_eq!(
        cli_pair_response_exit_code(true, true, true, b"bad\"code"),
        1
    );
    assert_eq!(
        cli_pair_response_exit_code(true, false, true, b"pair_code_123"),
        1
    );
}

#[test]
fn batch21_outside_mcp_browser_voice_abi_v24_parity_and_bug_fixes() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), 29);
    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART A: crates/outside-mcp/src/ (13 exports, Bug Fixes #1..#4)
    // ═════════════════════════════════════════════════════════════════════════════════

    // 1. Failure::code tag parser
    for (code, expected) in [
        (&b"unsupported_descriptor"[..], 0u8),
        (b"bootstrap_unavailable", 1),
        (b"transport_unavailable", 2),
        (b"frame_timeout", 3),
        (b"write_timeout", 4),
        (b"local_timeout", 5),
        (b"delivery_unknown", 6),
        (b"", 255),
        (b"other", 255),
    ] {
        assert_eq!(outside_mcp_failure_tag(code), expected);
    }

    // 2. Bug Fix #1: exact JSON-RPC numeric ID parser (RFC 8259 WS + arbitrary-exp zero)
    for token in [&b"2"[..], b"2e0", b"2.000", b"200e-2", b" \t2\r\n "] {
        assert_eq!(outside_mcp_parse_id_number(token), Some(2));
    }
    assert_eq!(outside_mcp_parse_id_number(b"-0.000"), Some(0));
    assert_eq!(
        outside_mcp_parse_id_number(b"0e99999999999999999999999"),
        Some(0)
    );
    assert_eq!(
        outside_mcp_parse_id_number(b"0.000000000000000000000001e+24"),
        Some(1)
    );
    assert_eq!(
        outside_mcp_parse_id_number(b"9007199254740991"),
        Some(9_007_199_254_740_991)
    );
    assert_eq!(
        outside_mcp_parse_id_number(b"-9007199254740991"),
        Some(-9_007_199_254_740_991)
    );
    for bad in [
        &b"9007199254740992"[..],
        b"-9007199254740992",
        b"2.000000000000000000000001",
        b"1e300",
        b"0.001",
        b"null",
        b"{}",
        b"+2",
        b"01",
        b"1.",
        b"0e+",
        b"\x0b2",
        b"\xc2\xa02",
        b"",
    ] {
        assert_eq!(outside_mcp_parse_id_number(bad), None, "{bad:?}");
    }

    // 3. Bug Fix #2: string ID rejects empty, NUL, control bytes, >128
    assert!(outside_mcp_validate_id_string(b"req-01"));
    assert!(outside_mcp_validate_id_string(&[b'a'; 128]));
    assert!(!outside_mcp_validate_id_string(b""));
    assert!(!outside_mcp_validate_id_string(&[b'a'; 129]));
    assert!(!outside_mcp_validate_id_string(b"req\x001"));
    assert!(!outside_mcp_validate_id_string(b"req\n1"));
    assert!(!outside_mcp_validate_id_string(b"req\x7f1"));

    // 4. Bug Fix #3: McpSession frame/rate/monotonic clock (non-mutating on close)
    assert_eq!(outside_mcp_session_admit_frame(0, 50, 0, 1, 0), (0, 1, 1, 1));
    assert_eq!(
        outside_mcp_session_admit_frame(63, 50, 1, 1, 63),
        (0, 64, 1, 64)
    );
    assert_eq!(
        outside_mcp_session_admit_frame(64, 50, 1, 1, 64),
        (1, 65, 1, 65)
    );
    // New second resets per-second counter
    assert_eq!(
        outside_mcp_session_admit_frame(65, 50, 1, 2, 65),
        (0, 66, 2, 1)
    );
    // Closing conditions do NOT increment counters
    assert_eq!(
        outside_mcp_session_admit_frame(256, 50, 2, 2, 1),
        (2, 256, 2, 1)
    );
    assert_eq!(
        outside_mcp_session_admit_frame(usize::MAX, 50, 2, 2, 1),
        (2, usize::MAX as u64, 2, 1)
    );
    assert_eq!(
        outside_mcp_session_admit_frame(1, 16_385, 2, 2, 1),
        (2, 1, 2, 1)
    );
    assert_eq!(
        outside_mcp_session_admit_frame(1, 10, 5, 4, 1),
        (2, 1, 5, 1)
    );

    // 5. McpSession method state machine (P2-7: explicit method_params_ok & state-before-params precedence)
    assert_eq!(
        outside_mcp_dispatch_method(0, b"initialize", true, false, false, true, true, true, b""),
        2
    );
    assert_eq!(
        outside_mcp_dispatch_method(0, b"initialize", true, false, false, true, true, false, b""),
        12
    );
    assert_eq!(
        outside_mcp_dispatch_method(0, b"initialize", true, false, false, true, false, true, b""),
        12
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            1,
            b"initialize",
            true,
            false,
            false,
            true,
            false,
            false,
            b""
        ),
        13
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            1,
            b"notifications/initialized",
            false,
            false,
            false,
            true,
            true,
            false,
            b""
        ),
        1
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            1,
            b"notifications/initialized",
            false,
            false,
            false,
            true,
            false,
            false,
            b""
        ),
        0
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            1,
            b"notifications/initialized",
            false,
            true,
            false,
            true,
            true,
            false,
            b""
        ),
        0
    );
    assert_eq!(
        outside_mcp_dispatch_method(0, b"ping", true, false, false, true, true, false, b""),
        3
    );
    assert_eq!(
        outside_mcp_dispatch_method(0, b"ping", true, false, false, true, false, false, b""),
        12
    );
    // P2-7 regression: tools/list in New state with params_ok=true, method_params_ok=false -> 14 (-32001 before -32602)
    assert_eq!(
        outside_mcp_dispatch_method(
            0,
            b"tools/list",
            true,
            false,
            false,
            true,
            false,
            false,
            b""
        ),
        14
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            1,
            b"tools/list",
            true,
            false,
            false,
            true,
            true,
            false,
            b""
        ),
        14
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            2,
            b"tools/list",
            true,
            false,
            false,
            true,
            true,
            false,
            b""
        ),
        4
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            2,
            b"tools/list",
            true,
            false,
            false,
            true,
            false,
            false,
            b""
        ),
        12
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            2,
            b"tools/call",
            true,
            false,
            false,
            true,
            true,
            false,
            b"projects.list"
        ),
        5
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            2,
            b"tools/call",
            true,
            false,
            false,
            true,
            false,
            false,
            b"projects.list"
        ),
        12
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            2,
            b"tools/call",
            true,
            false,
            false,
            true,
            true,
            false,
            b"threads.list"
        ),
        15
    );
    assert_eq!(
        outside_mcp_dispatch_method(
            2,
            b"bogus/method",
            true,
            false,
            false,
            true,
            false,
            false,
            b""
        ),
        16
    );
    assert_eq!(
        outside_mcp_dispatch_method(2, b"ping", true, false, true, true, true, false, b""),
        10
    );
    assert_eq!(
        outside_mcp_dispatch_method(2, b"ping", true, true, false, true, true, false, b""),
        11
    );
    assert_eq!(
        outside_mcp_dispatch_method(9, b"ping", true, false, false, true, true, false, b""),
        255
    );

    // 6-13. Init fields, wire frame bounds, occurrence, pipes, poll, write failure, bootstrap, socket path
    assert!(outside_mcp_validate_init_fields(
        b"2025-11-25",
        true,
        true,
        b"fixture",
        b"1.0",
        true
    ));
    assert!(!outside_mcp_validate_init_fields(
        b"   ",
        true,
        true,
        b"fixture",
        b"1.0",
        true
    ));
    assert!(!outside_mcp_validate_init_fields(
        b"2025-11-25",
        true,
        false,
        b"fixture",
        b"1.0",
        true
    ));
    assert!(outside_mcp_valid_wire_frame(1, 0));
    assert!(outside_mcp_valid_wire_frame(4096, 0));
    assert!(!outside_mcp_valid_wire_frame(4097, 0));
    assert!(outside_mcp_valid_wire_frame(16384, 1));
    assert!(!outside_mcp_valid_wire_frame(16385, 1));
    assert!(outside_mcp_valid_wire_frame(204_800, 2));
    assert!(!outside_mcp_valid_wire_frame(1, 2));
    assert!(outside_mcp_valid_wire_frame(16384, 3));
    assert!(!outside_mcp_valid_wire_frame(1, 9));

    assert_eq!(outside_mcp_next_occurrence(1), 2);
    assert_eq!(outside_mcp_next_occurrence(0), 0);
    assert_eq!(outside_mcp_next_occurrence(u64::MAX), 0);

    assert!(outside_mcp_distinct_pipes(1, 10, 1, 11, 1, 12));
    assert!(!outside_mcp_distinct_pipes(1, 10, 1, 10, 1, 12));
    assert!(!outside_mcp_distinct_pipes(1, 10, 2, 20, 1, 10));
    assert!(!outside_mcp_distinct_pipes(1, 10, 2, 20, 2, 20));

    assert!(!outside_mcp_poll_terminal(false, false, false, false, false));
    assert!(outside_mcp_poll_terminal(true, false, false, false, false));
    assert!(outside_mcp_poll_terminal(false, false, true, false, false));

    assert_eq!(outside_mcp_write_failure_tag(false, 4), 4);
    assert_eq!(outside_mcp_write_failure_tag(true, 4), 6);
    assert_eq!(outside_mcp_write_failure_tag(false, 99), 255);

    assert_eq!(outside_mcp_bootstrap_step(0, 32, false), 0);
    assert_eq!(outside_mcp_bootstrap_step(32, 0, true), 1);
    assert_eq!(outside_mcp_bootstrap_step(31, 0, true), 2);
    assert_eq!(outside_mcp_bootstrap_step(32, 1, false), 2);
    assert_eq!(outside_mcp_bootstrap_step(20, 13, false), 2);

    // Bug Fix #4: socket path length/traversal/NUL
    assert!(outside_mcp_validate_socket_path(b"/tmp/aq-c3/socket"));
    assert!(!outside_mcp_validate_socket_path(b"relative/socket"));
    assert!(!outside_mcp_validate_socket_path(b"/tmp/../etc/socket"));
    assert!(!outside_mcp_validate_socket_path(b"/tmp/./socket"));
    assert!(!outside_mcp_validate_socket_path(b"/tmp/sock\x00x"));
    assert!(!outside_mcp_validate_socket_path(b"/tmp/dir/"));
    let long_sock = format!("/tmp/{}", "a".repeat(99));
    assert_eq!(long_sock.len(), 104);
    assert!(!outside_mcp_validate_socket_path(long_sock.as_bytes()));

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART B: crates/browser/src/ (24 exports, Bug Fixes #5..#13)
    // ═════════════════════════════════════════════════════════════════════════════════

    // 14-15. All 24 allowed browser tools & denied unsafe tools
    let allowed_tools = [
        "browser_navigate",
        "browser_navigate_back",
        "browser_tabs",
        "browser_close",
        "browser_resize",
        "browser_emulate_media",
        "browser_snapshot",
        "browser_take_screenshot",
        "browser_find",
        "browser_click",
        "browser_hover",
        "browser_drag",
        "browser_drop",
        "browser_select_option",
        "browser_type",
        "browser_fill_form",
        "browser_press_key",
        "browser_file_upload",
        "browser_handle_dialog",
        "browser_wait_for",
        "browser_console_messages",
        "browser_network_requests",
        "browser_network_request",
        "browser_evaluate",
    ];
    for (idx, t) in allowed_tools.iter().enumerate() {
        assert_eq!(browser_fence_tool_id(t.as_bytes()), idx as u8);
    }
    for blocked in [
        "browser_run_code_unsafe",
        "browser_run_code",
        "browser_install",
        "browser_shell",
        "",
    ] {
        assert_eq!(browser_fence_tool_id(blocked.as_bytes()), 255);
    }
    assert_eq!(browser_fence_field_kind(0, b"url"), 1); // Address
    assert_eq!(browser_fence_field_kind(2, b"url"), 1); // Address
    assert_eq!(browser_fence_field_kind(2, b"action"), 0); // Plain
    assert_eq!(browser_fence_field_kind(7, b"filename"), 2); // SavedFile
    assert_eq!(browser_fence_field_kind(12, b"paths"), 3); // Uploads
    assert_eq!(browser_fence_field_kind(17, b"paths"), 3); // Uploads
    assert_eq!(browser_fence_field_kind(9, b"script"), 255); // Denied
    assert_eq!(browser_fence_field_kind(3, b"x"), 255);

    // 16-18. Bug Fixes #5 & #6: `"id": null` rejection + bounded string ID & pending cap
    assert_eq!(
        browser_fence_classify_client_method(b"notifications/initialized", false, false),
        0
    );
    assert_eq!(
        browser_fence_classify_client_method(b"notifications/cancelled", false, false),
        0
    );
    assert_eq!(
        browser_fence_classify_client_method(b"notifications/roots/list_changed", false, false),
        1
    );
    // Explicit `"id": null` is NOT a notification -> rejected as InvalidRequest (6)
    assert_eq!(
        browser_fence_classify_client_method(b"notifications/initialized", true, true),
        6
    );
    assert_eq!(
        browser_fence_classify_client_method(b"ping", true, false),
        2
    );
    assert_eq!(
        browser_fence_classify_client_method(b"tools/list", true, false),
        3
    );
    assert_eq!(
        browser_fence_classify_client_method(b"initialize", true, false),
        4
    );
    assert_eq!(
        browser_fence_classify_client_method(b"tools/call", true, false),
        5
    );
    assert_eq!(
        browser_fence_classify_client_method(b"resources/read", true, false),
        7
    );
    assert!(browser_fence_classify_server_notification(
        b"notifications/progress",
        false
    ));
    assert!(browser_fence_classify_server_notification(
        b"notifications/message",
        false
    ));
    assert!(!browser_fence_classify_server_notification(
        b"notifications/progress",
        true
    ));
    assert!(!browser_fence_classify_server_notification(
        b"notifications/tools/list_changed",
        false
    ));

    assert!(browser_fence_validate_id(true, 8, false, false, 0, 0));
    assert!(!browser_fence_validate_id(true, 0, false, false, 0, 0));
    assert!(!browser_fence_validate_id(true, 129, false, false, 0, 0));
    assert!(!browser_fence_validate_id(true, 8, true, false, 0, 0));
    assert!(browser_fence_validate_id(
        false,
        0,
        false,
        true,
        9_007_199_254_740_991,
        255
    ));
    assert!(!browser_fence_validate_id(
        false,
        0,
        false,
        true,
        9_007_199_254_740_992,
        0
    ));
    assert!(!browser_fence_validate_id(false, 0, false, true, 1, 256));

    // 19-21. Bug Fixes #7 & #8: loopback boundary check, scheme-bypass port check, full address classifier
    assert!(browser_fence_is_loopback_bare_host(b"localhost:3000/page"));
    assert!(browser_fence_is_loopback_bare_host(b"LOCALHOST:3000"));
    assert!(browser_fence_is_loopback_bare_host(b"127.0.0.1:8080"));
    assert!(browser_fence_is_loopback_bare_host(b"[::1]:3000/app"));
    assert!(browser_fence_is_loopback_bare_host(b"0.0.0.0:8080"));
    // Bug Fix #7: external lookalike domains must NOT match loopback
    assert!(!browser_fence_is_loopback_bare_host(b"localhost.evil.com"));
    assert!(!browser_fence_is_loopback_bare_host(b"127.evil.com"));
    assert!(!browser_fence_is_loopback_bare_host(b"0.0.0.0.evil.com"));
    assert!(!browser_fence_is_loopback_bare_host(b"127.0.0.256"));

    assert!(browser_fence_names_a_port(b"localhost:3000/page"));
    assert!(browser_fence_names_a_port(b"[::1]:3000/page"));
    assert!(browser_fence_names_a_port(b"example.test:8443/x"));
    // Bug Fix #8: forbidden schemes with numeric payloads & bad ports rejected
    for bypass in [
        &b"javascript:12345"[..],
        b"file:80/etc/passwd",
        b"data:80",
        b"about:80",
        b"blob:80",
        b"chrome:80",
        b"view-source:80",
        b"mailto:80",
        b"example.test:0",
        b"example.test:65536",
        b"user@example.test:80",
        // P1-2: strict RFC 4291 IPv6 negatives
        b"[..::..]:80",
        b"[1:2:3:4:5:6:7:8:9]:80",
        b"[1234567890::1]:80",
        b"[1::2:3:4:5:6:7:8]:80",
        b"[::ffff:999.999.999.999]:80",
        // P2-6: invalid all-numeric final-label IPv4
        b"127.0.0.999:80",
        b"999.999.999.999:80",
    ] {
        assert!(!browser_fence_names_a_port(bypass), "{bypass:?}");
    }

    assert_eq!(browser_fence_classify_address(b"about:blank"), 0);
    assert_eq!(browser_fence_classify_address(b" http://127.0.0.1:3000 "), 1);
    assert_eq!(
        browser_fence_classify_address(b"https://example.test/a?b#c"),
        2
    );
    assert_eq!(browser_fence_classify_address(b"localhost:3000/page"), 3);
    assert_eq!(browser_fence_classify_address(b"127.0.0.1:8080"), 3);
    assert_eq!(browser_fence_classify_address(b"[::1]:3000/page"), 3);
    assert_eq!(browser_fence_classify_address(b"example.test"), 4);
    assert_eq!(browser_fence_classify_address(b"example.test:8443/x"), 4);
    // Bug Fix #7: external lookalike stays PrependHttps (4), never downgraded to PrependHttp (3)
    assert_eq!(browser_fence_classify_address(b"localhost.evil.com"), 4);
    assert_eq!(browser_fence_classify_address(b"127.evil.com"), 4);
    assert_eq!(browser_fence_classify_address(b"0.0.0.0.evil.com"), 4);
    for rejected in [
        &b"file:///etc/hosts"[..],
        b"FILE:/etc/hosts",
        b"fi\nle:///etc/hosts",
        b" \x01file:///etc/hosts",
        b"view-source:file:///etc/hosts",
        b"view-source:https://example.test",
        b"chrome://version",
        b"data:text/html,x",
        b"javascript:alert(1)",
        b"javascript:12345",
        b"file:80/etc/passwd",
        b"blob:https://example.test/1",
        b"about:about",
        b"/etc/hosts",
        b"http://",
        b"http://example.test:0",
        b"[::1::2]:3000",
        // P1-2: strict RFC 4291 IPv6 counterexamples
        b"http://[..::..]:80/",
        b"http://[1:2:3:4:5:6:7:8:9]/",
        b"http://[1234567890::1]/",
        b"http://[1::2:3:4:5:6:7:8]/",
        b"http://[::ffff:999.999.999.999]/",
        b"[..::..]:80",
        b"[1:2:3:4:5:6:7:8:9]:80",
        b"[1234567890::1]:80",
        b"[1::2:3:4:5:6:7:8]:80",
        b"[::ffff:999.999.999.999]:80",
        // P2-6: invalid all-numeric final-label IPv4
        b"http://127.0.0.999",
        b"999.999.999.999",
        b"http://foo.123/",
        b"",
    ] {
        assert_eq!(
            browser_fence_classify_address(rejected),
            255,
            "should reject {rejected:?}"
        );
    }
    assert_eq!(
        browser_fence_classify_address(b"http://[::ffff:192.0.2.1]:80/"),
        1
    );
    assert_eq!(
        browser_fence_classify_address(b"https://[2001:db8::1]/"),
        2
    );

    // 22-33. paths (Bug Fix #9), left (Bug Fix #10), node (Bug Fix #11), places, relay, spec, module
    assert!(browser_paths_validate_saved_name(b"shot.png", b"/tmp/saves"));
    assert!(browser_paths_validate_saved_name(
        b"./shot.png",
        b"/tmp/saves"
    ));
    assert!(browser_paths_validate_saved_name(
        b"/tmp/saves/shot.png",
        b"/tmp/saves"
    ));
    assert!(!browser_paths_validate_saved_name(
        b"/tmp/saves-other/shot.png",
        b"/tmp/saves"
    ));
    assert!(!browser_paths_validate_saved_name(
        b"../work/a.md",
        b"/tmp/saves"
    ));
    assert!(!browser_paths_validate_saved_name(
        b"sub/a.png",
        b"/tmp/saves"
    ));
    assert!(!browser_paths_validate_saved_name(b"..", b"/tmp/saves"));
    assert!(!browser_paths_validate_saved_name(b".", b"/tmp/saves"));
    assert!(!browser_paths_validate_saved_name(b"", b"/tmp/saves"));
    assert!(browser_paths_is_git_component(b".git/config"));
    assert!(browser_paths_is_git_component(b"sub\\.GIT\\HEAD"));
    assert!(browser_paths_is_git_component(b"a\x00b"));
    assert!(!browser_paths_is_git_component(b"docs/gitignore"));
    assert_eq!(browser_paths_next_upload_seq(0), 1);
    assert_eq!(browser_paths_next_upload_seq(usize::MAX), 0);

    // Bug Fix #10: left marker suffix validation
    assert_eq!(
        browser_left_is_stale_marker(b"4242-01ab23cd-0", 4242, true),
        (true, 4242)
    );
    assert_eq!(
        browser_left_is_stale_marker(b"4242-01ab23cd-0", 9999, false),
        (true, 4242)
    );
    assert_eq!(
        browser_left_is_stale_marker(b"4242-01ab23cd-0", 9999, true),
        (false, 4242)
    );
    assert_eq!(
        browser_left_is_stale_marker(b"0-../../etc-0", 9999, false),
        (false, 0)
    );
    assert_eq!(
        browser_left_is_stale_marker(b"+4242-01ab23cd-0", 9999, false),
        (false, 0)
    );
    assert_eq!(
        browser_left_is_stale_marker(b"2147483648-01ab23cd-0", 9999, false),
        (false, 0)
    );

    // Bug Fix #11: Node.js semver check
    assert_eq!(browser_node_version_check(b"v20.11.1\n"), (0, 20));
    assert_eq!(browser_node_version_check(b"22.0.0-nightly.1"), (0, 22));
    assert_eq!(browser_node_version_check(b"v18.20.0"), (1, 18));
    assert_eq!(browser_node_version_check(b"vvvv20.0.0"), (2, 0));
    assert_eq!(browser_node_version_check(b"+20.0.0"), (2, 0));
    assert_eq!(browser_node_version_check(b"20.garbage"), (2, 0));
    assert_eq!(browser_node_version_check(b"20"), (2, 0));

    assert_eq!(
        browser_places_package_match(b"@playwright/mcp", b"0.0.82"),
        0
    );
    assert_eq!(
        browser_places_package_match(b"@playwright/mcp", b"0.0.99"),
        1
    );
    assert_eq!(browser_places_package_match(b"other", b"0.0.82"), 2);
    for env in [&b"PATH"[..], b"HOME", b"USER", b"LANG", b"LC_ALL", b"LC_CTYPE"] {
        assert!(browser_relay_env_allowed(env));
    }
    assert!(!browser_relay_env_allowed(b"PLAYWRIGHT_MCP_USER_DATA_DIR"));
    assert!(!browser_relay_env_allowed(b"GEMINI_API_KEY"));
    assert_eq!(browser_relay_args_mode(6, b"browser-relay"), 1);
    assert_eq!(browser_relay_args_mode(5, b"browser-relay"), 2);
    assert_eq!(browser_relay_args_mode(6, b"daemon"), 0);
    assert!(browser_spec_names_saves_of_browser(
        b"/data/browser/550e8400-e29b-41d4-a716-446655440000/shot.png"
    ));
    assert!(!browser_spec_names_saves_of_browser(
        b"/data/browser/short/shot.png"
    ));
    assert_eq!(browser_spec_lack_remediation(0), 1);
    assert_eq!(browser_spec_lack_remediation(1), 1);
    assert_eq!(browser_spec_lack_remediation(2), 2);
    assert_eq!(browser_spec_lack_remediation(3), 2);
    assert_eq!(browser_spec_lack_remediation(4), 3);
    assert_eq!(browser_spec_lack_remediation(5), 255);
    assert_eq!(browser_spec_eval_status(false, true, true, 0), 0);
    assert_eq!(browser_spec_eval_status(true, true, false, 0), 1);
    assert_eq!(browser_spec_eval_status(true, true, true, 2), 2);
    assert_eq!(browser_spec_eval_status(true, true, true, 0), 3);
    assert!(browser_module_is_save_expired(700_000_000, 1000));
    assert!(!browser_module_is_save_expired(700_000_000, 600_000_000));

    // 34-37. typed.rs (Bug Fixes #12 & #13)
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser__browser_type"),
        1
    );
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser__browser_handle_dialog"),
        2
    );
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser__browser_press_key"),
        3
    );
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser__browser_drop"),
        4
    );
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser__browser_fill_form"),
        5
    );
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser__browser_snapshot"),
        6
    );
    assert_eq!(
        browser_typed_parse_tool(b"mcp__agentsquarters-browser-2__browser_type"),
        0
    );
    // Bug Fix #12: case-insensitive Shift+ + single UTF-8 scalar
    assert!(browser_typed_key_is_letter(b"a"));
    assert!(browser_typed_key_is_letter("é".as_bytes()));
    assert!(browser_typed_key_is_letter(b"Shift+A"));
    assert!(browser_typed_key_is_letter(b"shift+a"));
    assert!(browser_typed_key_is_letter(b"SHIFT+!"));
    assert!(!browser_typed_key_is_letter(b"Enter"));
    assert!(!browser_typed_key_is_letter(b"Control+a"));
    assert!(!browser_typed_key_is_letter(&[0xFF]));
    // Bug Fix #13: empty typed rejected (no infinite loop) & %+a rejected (no + hex sign)
    assert_eq!(
        browser_typed_match_percent_prefix(b"correct+horse%21tail", b"correct horse!"),
        Some(16)
    );
    assert_eq!(browser_typed_match_percent_prefix(b"hello", b""), None);
    assert_eq!(browser_typed_match_percent_prefix(b"%+a", b"\n"), None);
    assert!(browser_typed_code_has_typing_tool(
        b"await tools.b.browser_fill_form(x)"
    ));
    assert!(!browser_typed_code_has_typing_tool(
        b"await tools.b.browser_snapshot({})"
    ));

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART C: crates/voice-driver-api/src/ (18 exports, Bug Fixes #14..#17)
    // ═════════════════════════════════════════════════════════════════════════════════

    assert!(voice_billing_validate_quality(0, 0.0, 0.0));
    assert!(voice_billing_validate_quality(1, 0.50, 0.0));
    assert!(!voice_billing_validate_quality(1, f64::NAN, 0.0));
    assert!(!voice_billing_validate_quality(1, -1.0, 0.0));
    assert!(voice_billing_validate_quality(2, 0.20, 0.10));
    assert!(!voice_billing_validate_quality(2, f64::INFINITY, 0.10));
    assert!(voice_billing_validate_quality(3, 0.0, 0.0));
    assert!(voice_billing_validate_quality(4, 0.0, 0.0));
    assert!(!voice_billing_validate_quality(5, 0.0, 0.0));
    assert!(voice_billing_supports_strict_cap(0));
    assert!(voice_billing_supports_strict_cap(1));
    assert!(voice_billing_supports_strict_cap(2));
    assert!(!voice_billing_supports_strict_cap(3));
    assert!(!voice_billing_supports_strict_cap(4));

    // Bug Fix #14: exact micro-dollar pre-admission reservation
    assert_eq!(
        voice_billing_initial_reservation_micros(0, 0, 0, 30_000),
        10_000
    );
    assert_eq!(
        voice_billing_initial_reservation_micros(1, 250_000, 0, 30_000),
        250_000
    );
    assert_eq!(
        voice_billing_initial_reservation_micros(1, 0, 0, 30_000),
        0
    );
    assert_eq!(
        voice_billing_initial_reservation_micros(2, 200_000, 100_000, 30_000),
        100_000
    );
    assert_eq!(
        voice_billing_initial_reservation_micros(2, 100_000, 40_000, 30_000),
        50_000
    );
    assert_eq!(
        voice_billing_initial_reservation_micros(2, 0, 40_000, 30_000),
        0
    );
    assert_eq!(
        voice_billing_initial_reservation_micros(2, u64::MAX, 1, 120_000),
        0
    );

    assert!(voice_billing_validate_driver(false, 4, 0.0, 0.0, b""));
    assert!(voice_billing_validate_driver(
        true,
        2,
        0.20,
        0.10,
        b"gemini-live-2026-12"
    ));
    assert!(!voice_billing_validate_driver(
        true, 2, 0.20, 0.10, b"   "
    ));

    // Bug Fix #15: VoiceUsageReport validates pricing_version parity, BoundedUpper cost, IDs
    assert!(voice_billing_validate_usage_report(
        b"gemini_live",
        b"gemini-live-1",
        b"v1",
        true,
        2,
        0.20,
        0.10,
        b"v1",
        0,
        1,
        true,
        1.30
    ));
    assert!(!voice_billing_validate_usage_report(
        b"gemini_live",
        b"gemini-live-1",
        b"v2", // mismatched pricing_version!
        true,
        2,
        0.20,
        0.10,
        b"v1",
        0,
        1,
        true,
        1.30
    ));
    assert!(!voice_billing_validate_usage_report(
        b"gemini_live",
        b"gemini-live-1",
        b"v1",
        true,
        1,
        1.0,
        0.0,
        b"v1",
        1, // BoundedUpper without cost_usd!
        1,
        false,
        0.0
    ));
    assert!(!voice_billing_validate_usage_report(
        b"local_fake",
        b"local-1",
        b"free",
        false,
        0,
        0.0,
        0.0,
        b"",
        0,
        0,
        true,
        0.01 // FreeLocal with positive cost!
    ));
    assert!(!voice_billing_validate_usage_report(
        b"gemini_live",
        b"gemini-live-1",
        b"v1",
        true,
        0,
        0.0,
        0.0,
        b"v1",
        0,
        1,
        true,
        f64::NAN
    ));

    // Capabilities & Bug Fix #16 (exact 44.1 kHz duration without bytes_per_ms truncation drift)
    assert!(voice_media_config_is_valid(0, 16_000, 1));
    assert!(voice_media_config_is_valid(0, 24_000, 1));
    assert!(voice_media_config_is_valid(0, 44_100, 2));
    assert!(!voice_media_config_is_valid(1, 16_000, 1));
    assert!(!voice_media_config_is_valid(0, 7_999, 1));
    assert!(!voice_media_config_is_valid(0, 16_000, 3));
    assert_eq!(voice_media_bytes_per_frame(0, 1), 2);
    assert_eq!(voice_media_bytes_per_frame(0, 2), 4);
    assert_eq!(voice_media_bytes_per_frame(0, 0), 0);
    assert_eq!(voice_media_bytes_per_ms(0, 16_000, 1), 32);
    assert_eq!(voice_media_bytes_per_ms(0, 24_000, 1), 48);
    assert_eq!(voice_media_duration_ms(88_200, 0, 44_100, 1), 1_000);
    assert_eq!(voice_media_duration_ms(32_000, 0, 16_000, 1), 1_000);
    assert_eq!(voice_media_duration_ms(0, 0, 16_000, 1), 0);
    assert!(voice_capabilities_validate(0, 0, 1, 1, true, 1, true));
    assert!(!voice_capabilities_validate(2, 0, 1, 1, true, 1, true));

    // Descriptor & Bug Fix #17
    assert!(voice_descriptor_is_valid_identifier(b"gemini_live"));
    assert!(!voice_descriptor_is_valid_identifier(b"1bad"));
    assert!(voice_descriptor_is_valid_secret_slot(b"GEMINI_API_KEY"));
    assert!(!voice_descriptor_is_valid_secret_slot(b"lowercase_bad"));
    assert_eq!(voice_descriptor_parse_locality(b"local_only"), 0);
    assert_eq!(voice_descriptor_parse_locality(b"hybrid"), 1);
    assert_eq!(voice_descriptor_parse_locality(b"cloud"), 2);
    assert_eq!(voice_descriptor_parse_locality(b"remote"), 255);
    assert!(voice_descriptor_validate_option_schema(
        0, 0, 0, 0, 0, false, 0
    ));
    assert!(voice_descriptor_validate_option_schema(
        1, 0, 20, 0, 0, false, 0
    ));
    assert!(!voice_descriptor_validate_option_schema(
        1, 20, 0, 0, 0, false, 0
    ));
    assert!(voice_descriptor_validate_option_schema(
        2, 0, 0, 512, 0, false, 0
    ));
    assert!(!voice_descriptor_validate_option_schema(
        2, 0, 0, 513, 0, false, 0
    ));
    assert!(voice_descriptor_validate_option_schema(
        3, 0, 0, 0, 3, true, 0
    ));
    assert!(voice_descriptor_validate_option_schema(
        4, 0, 0, 24, 0, false, 4
    ));
    assert!(voice_descriptor_validate_option_int(0, 20, 7));
    assert!(!voice_descriptor_validate_option_int(20, 0, 7));
    assert!(voice_descriptor_validate_option_text(3, "aé!".as_bytes()));
    assert!(!voice_descriptor_validate_option_text(2, "aé!".as_bytes()));
    assert!(!voice_descriptor_validate_option_text(5, &[0xFF]));
    assert!(voice_descriptor_validate_locality_rules(0, 0, true, true));
    assert!(!voice_descriptor_validate_locality_rules(0, 1, true, true));
    assert!(voice_descriptor_validate_locality_rules(2, 1, true, false));
    // Bug Fix #17: whitespace-only data_recipient rejected on Cloud/Hybrid
    assert!(!voice_descriptor_validate_locality_rules(
        2, 1, false, false
    ));
    assert!(!voice_descriptor_validate_locality_rules(1, 1, true, true));
    assert!(voice_descriptor_validate_header(
        b"gemini_live",
        b"Gemini Live",
        b"Google LLC policy",
        1,
        3
    ));
    assert!(!voice_descriptor_validate_header(
        b"gemini_live",
        b"   ",
        b"Google LLC policy",
        1,
        3
    ));

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART D: crates/voice-gemini/src/ (18 exports, Bug Fixes #18..#26)
    // ═════════════════════════════════════════════════════════════════════════════════

    // Bug Fix #18: ASCII-CI models/ prefix stripping
    assert_eq!(voice_gemini_lookup_model_tier(b"gemini-live-1"), 1);
    assert_eq!(voice_gemini_lookup_model_tier(b"models/gemini-live-1"), 1);
    assert_eq!(
        voice_gemini_lookup_model_tier(b"  MODELS/GEMINI-LIVE-1  "),
        1
    );
    assert_eq!(voice_gemini_lookup_model_tier(b"gemini-unknown"), 0);

    // 57-58. Bug Fix #19: exact nanodollar 4-rate billing with overflow check
    assert_eq!(
        voice_gemini_total_tokens(100_000, 50_000, 200_000, 100_000, 50_000),
        500_000
    );
    assert_eq!(
        voice_gemini_total_tokens(u64::MAX, 1, 0, 0, 0),
        u64::MAX
    );
    assert_eq!(
        voice_gemini_cost_nanodollars(1, 100_000, 50_000, 200_000, 100_000, 50_000),
        Some(1_300_000_000)
    );
    assert_eq!(voice_gemini_cost_nanodollars(0, 100, 0, 0, 0, 0), None);
    assert_eq!(
        voice_gemini_cost_nanodollars(1, u64::MAX, 0, 0, 0, 0),
        None
    );

    // 59. Bug Fix #20: exact integer protobuf goAway duration parser
    assert_eq!(
        voice_gemini_parse_go_away_duration_ms(b"12.5s"),
        Some(12_500)
    );
    assert_eq!(voice_gemini_parse_go_away_duration_ms(b"0s"), Some(0));
    assert_eq!(
        voice_gemini_parse_go_away_duration_ms(b"9.25s"),
        Some(9_250)
    );
    assert_eq!(
        voice_gemini_parse_go_away_duration_ms(b"0.0005s"),
        Some(1)
    );
    assert_eq!(
        voice_gemini_parse_go_away_duration_ms(b"0.0004s"),
        Some(0)
    );
    assert_eq!(
        voice_gemini_parse_go_away_duration_ms(b"1.9999s"),
        Some(2_000)
    );
    for bad in [
        &b"-1s"[..],
        b"-0s",
        b"+1s",
        b"NaNs",
        b"infs",
        b"1e308s",
        b"18446744073709552s",
        b"12.s",
        b".5s",
        b"invalid",
        b"",
    ] {
        assert_eq!(voice_gemini_parse_go_away_duration_ms(bad), None, "{bad:?}");
    }

    // 60-65. Bug Fixes #21, #22, #23
    assert_eq!(voice_gemini_parse_modality(b"AUDIO"), 1);
    assert_eq!(voice_gemini_parse_modality(b"audio"), 1);
    assert_eq!(voice_gemini_parse_modality(b"TEXT"), 0);
    assert!(voice_gemini_is_audio_mime(b"audio/pcm;rate=24000"));
    assert!(voice_gemini_is_audio_mime(b"AUDIO/PCM;rate=24000"));
    assert!(!voice_gemini_is_audio_mime(b"audio/"));
    assert!(!voice_gemini_is_audio_mime(b"text/plain"));

    assert_eq!(voice_gemini_parse_thinking_level(b"MINIMAL"), 0);
    assert_eq!(voice_gemini_parse_thinking_level(b" LOW "), 1);
    assert_eq!(voice_gemini_parse_thinking_level(b"MEDIUM"), 2);
    assert_eq!(voice_gemini_parse_thinking_level(b"HIGH"), 0);

    assert_eq!(
        voice_gemini_clamp_compression(false, 0, false, 0),
        Some((25_000, 8_000))
    );
    assert_eq!(
        voice_gemini_clamp_compression(true, 18_000, true, 6_000),
        Some((18_000, 6_000))
    );
    assert_eq!(
        voice_gemini_clamp_compression(true, 100, true, 99_999),
        Some((4_000, 4_000))
    );

    // Bug Fix #22: strict BCP-47 language validation
    assert_eq!(voice_gemini_normalize_language_tag(b""), 0);
    assert_eq!(voice_gemini_normalize_language_tag(b"AUTO"), 0);
    assert_eq!(voice_gemini_normalize_language_tag(b"ru"), 1);
    assert_eq!(voice_gemini_normalize_language_tag(b"en"), 2);
    assert_eq!(voice_gemini_normalize_language_tag(b"de"), 3);
    assert_eq!(voice_gemini_normalize_language_tag(b"es"), 4);
    assert_eq!(voice_gemini_normalize_language_tag(b"fr"), 5);
    assert_eq!(voice_gemini_normalize_language_tag(b"ja"), 6);
    assert_eq!(voice_gemini_normalize_language_tag(b"en-US"), 7);
    assert_eq!(voice_gemini_normalize_language_tag(b"zh-Hans-CN"), 7);
    for bad_lang in [&b"-"[..], b"en-", b"-US", b"en-US; drop", b"12-US"] {
        assert_eq!(voice_gemini_normalize_language_tag(bad_lang), 255);
    }

    // Bug Fix #23 + P1-1: even-byte PCM16LE + valid sample rate + exact JSON length <= 8 MiB
    const AUDIO_PREFIX: &str = r#"{"realtimeInput":{"audio":{"data":""#;
    const AUDIO_MID: &str = r#"","mimeType":"audio/pcm;rate="#;
    const AUDIO_SUFFIX: &str = r#""}}}"#;
    assert_eq!(AUDIO_PREFIX.len(), 35);
    assert_eq!(AUDIO_MID.len(), 29);
    assert_eq!(AUDIO_SUFFIX.len(), 4);
    for (pcm_len, rate) in [(640usize, 16_000u32), (2, 8_000), (6_291_398, 96_000)] {
        let b64_len = pcm_len.div_ceil(3) * 4;
        let rate_str = rate.to_string();
        let expected_len =
            AUDIO_PREFIX.len() + b64_len + AUDIO_MID.len() + rate_str.len() + AUDIO_SUFFIX.len();
        assert!(expected_len <= 8 * 1024 * 1024);
        assert_eq!(
            voice_gemini_audio_frame_valid(pcm_len, rate),
            Some(expected_len)
        );
    }
    assert_eq!(voice_gemini_audio_frame_valid(640, 16_000), Some(929));
    assert_eq!(voice_gemini_audio_frame_valid(6_291_400, 16_000), None);
    assert_eq!(voice_gemini_audio_frame_valid(641, 16_000), None);
    assert_eq!(voice_gemini_audio_frame_valid(0, 16_000), None);
    assert_eq!(voice_gemini_audio_frame_valid(640, 0), None);
    assert_eq!(voice_gemini_audio_frame_valid(usize::MAX, 16_000), None);

    // 66-73. Bug Fixes #24, #25, #26
    assert!(voice_gemini_is_loopback_host(b"localhost"));
    assert!(voice_gemini_is_loopback_host(b"LOCALHOST"));
    assert!(voice_gemini_is_loopback_host(b"127.0.0.1"));
    assert!(voice_gemini_is_loopback_host(b"127.12.34.56"));
    assert!(voice_gemini_is_loopback_host(b"::1"));
    assert!(voice_gemini_is_loopback_host(b"[::1]"));
    assert!(voice_gemini_is_loopback_host(b"[0:0:0:0:0:0:0:1]"));
    // Bug Fix #24: brackets strictly for IPv6
    assert!(!voice_gemini_is_loopback_host(b"[localhost]"));
    assert!(!voice_gemini_is_loopback_host(b"[127.0.0.1]"));
    assert!(!voice_gemini_is_loopback_host(b"localhost.evil.com"));
    assert!(!voice_gemini_is_loopback_host(b"[::]"));

    // Bug Fix #25: WS endpoint validator
    assert_eq!(
        voice_gemini_validate_ws_endpoint(
            b"wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent",
            false
        ),
        (0, 443)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(
            b"WSS://generativelanguage.googleapis.com:8443/ws",
            false
        ),
        (0, 8443)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"ws://127.0.0.1:9999/ws", true),
        (1, 9999)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"ws://[::1]:9999/ws", true),
        (1, 9999)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"ws://127.0.0.1:9999/ws", false),
        (2, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"ws://example.com:80/ws", true),
        (3, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"wss://generativelanguage.googleapis.com:0/ws", false),
        (4, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"ws://[localhost]:9999/ws", true),
        (4, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(
            b"wss://generativelanguage.googleapis.com/ws#frag",
            false
        ),
        (4, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(
            b"wss://generativelanguage.googleapis.com/ws?key=AIzaSecret",
            false
        ),
        (5, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(
            b"wss://generativelanguage.googleapis.com/ws?foo=1&API_KEY=secret",
            false
        ),
        (5, 0)
    );
    assert_eq!(
        voice_gemini_validate_ws_endpoint(
            b"wss://user:pass@generativelanguage.googleapis.com/ws",
            false
        ),
        (5, 0)
    );
    // P1-2 & P2-6: strict RFC 4291 IPv6 & canonical IPv4 checks in WS endpoint
    for bad_ws in [
        &b"wss://[..::..]/ws"[..],
        b"wss://[1:2:3:4:5:6:7:8:9]/ws",
        b"wss://[1234567890::1]/ws",
        b"wss://[1::2:3:4:5:6:7:8]/ws",
        b"wss://[::ffff:999.999.999.999]/ws",
        b"wss://999.999.999.999/ws",
        b"wss://127.0.0.999/ws",
    ] {
        assert_eq!(
            voice_gemini_validate_ws_endpoint(bad_ws, false),
            (4, 0),
            "should reject {bad_ws:?}"
        );
    }
    assert_eq!(
        voice_gemini_validate_ws_endpoint(b"wss://[::ffff:192.0.2.1]/ws", false),
        (0, 443)
    );

    assert_eq!(voice_gemini_classify_http_handshake_status(429), 1);
    assert_eq!(voice_gemini_classify_http_handshake_status(401), 2);
    assert_eq!(voice_gemini_classify_http_handshake_status(403), 2);
    assert_eq!(voice_gemini_classify_http_handshake_status(500), 3);
    assert!(voice_gemini_ws_close_is_clean(1000));
    assert!(voice_gemini_ws_close_is_clean(1001));
    assert!(!voice_gemini_ws_close_is_clean(1006));

    // Bug Fix #26 + P2-4: scrub prefix len caps prefix at 253 scalars when >256 OR malformed UTF-8 at 254/255/256
    let exact_256 = "a".repeat(256);
    assert_eq!(voice_gemini_scrub_prefix_len(exact_256.as_bytes()), 256);
    let over_257 = "a".repeat(257);
    assert_eq!(voice_gemini_scrub_prefix_len(over_257.as_bytes()), 253);
    let utf8_over = "é".repeat(260);
    assert_eq!(voice_gemini_scrub_prefix_len(utf8_over.as_bytes()), 253 * 2);
    for malformed_prefix in [254usize, 255, 256] {
        let mut buf = vec![b'a'; malformed_prefix];
        buf.push(0xFF);
        assert_eq!(
            voice_gemini_scrub_prefix_len(&buf),
            253,
            "malformed UTF-8 after {malformed_prefix} scalars must cap at 253 so +\"...\" <= 256"
        );
    }
    let mut short_malformed = vec![b'a'; 253];
    short_malformed.push(0xFF);
    assert_eq!(voice_gemini_scrub_prefix_len(&short_malformed), 253);

    assert_eq!(
        voice_gemini_transcript_append_len(65_534, "aé".as_bytes()),
        1
    );
    assert_eq!(
        voice_gemini_transcript_append_len(65_536, b"hello"),
        0
    );
    assert_eq!(voice_gemini_drain_deadline_ms(false, 0), 10_000);
    assert_eq!(voice_gemini_drain_deadline_ms(true, 4_200), 4_200);
    assert_eq!(voice_gemini_cancelled_ids_next_len(0, false), 1);
    assert_eq!(voice_gemini_cancelled_ids_next_len(127, false), 128);
    assert_eq!(voice_gemini_cancelled_ids_next_len(128, false), 128);
    assert_eq!(voice_gemini_cancelled_ids_next_len(50, true), 50);
}

#[test]
fn batch22_engine_sdk_and_remote_abi_v25_parity_and_bug_fixes() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), 29);
    assert_eq!(abi_version(), EXPECTED_ABI_VERSION);

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART A: crates/engine-sdk/src/ (22 exports, Bug Fixes #1..#5, #30)
    // ═════════════════════════════════════════════════════════════════════════════════

    // 1. sdk_validate_module_id
    for ok in [&b"a"[..], b"remote", b"voice-gemini", b"mod_01", &[b'a'; 32]] {
        assert_eq!(sdk_validate_module_id(ok), 0, "ok={ok:?}");
    }
    assert_eq!(sdk_validate_module_id(b""), 1);
    assert_eq!(sdk_validate_module_id(&[b'a'; 33]), 2);
    assert_eq!(sdk_validate_module_id(b"Browser"), 3);
    assert_eq!(sdk_validate_module_id(b"1mod"), 3);
    assert_eq!(sdk_validate_module_id(b"-mod"), 3);
    assert_eq!(sdk_validate_module_id(b"mod:colon"), 4);
    assert_eq!(sdk_validate_module_id(b"mod.dot"), 4);

    // 2-3. sdk_validate_control_op & sdk_valid_control_frame_len
    for ok in [&b"status"[..], b"pair.open", b"revoke-device", b"kill_all", &[b'z'; 64]] {
        assert_eq!(sdk_validate_control_op(ok), 0, "op={ok:?}");
    }
    assert_eq!(sdk_validate_control_op(b""), 1);
    assert_eq!(sdk_validate_control_op(&[b'z'; 65]), 2);
    assert_eq!(sdk_validate_control_op(b"Status"), 3);
    assert_eq!(sdk_validate_control_op(b"pair/open"), 4);
    assert!(!sdk_valid_control_frame_len(0));
    assert!(sdk_valid_control_frame_len(1));
    assert!(sdk_valid_control_frame_len(262_144));
    assert!(!sdk_valid_control_frame_len(262_145));

    // 4. sdk_validate_module_secret_key (Bug Fix #1: RFC 3629 UTF-8 + Unicode ws/C1/bidi rejected)
    assert!(sdk_validate_module_secret_key(b"host_ed25519_pkcs8"));
    assert!(sdk_validate_module_secret_key("café_ok".as_bytes()));
    assert!(!sdk_validate_module_secret_key(b""));
    assert!(!sdk_validate_module_secret_key(b"a:b"));
    assert!(!sdk_validate_module_secret_key(b"a b"));
    assert!(!sdk_validate_module_secret_key(b"a\tb"));
    assert!(!sdk_validate_module_secret_key(b"a\x00b"));
    assert!(!sdk_validate_module_secret_key(b"a\xc2\xa0b")); // U+00A0 NBSP
    assert!(!sdk_validate_module_secret_key(b"a\xc2\x85b")); // U+0085 NEL (C1)
    assert!(!sdk_validate_module_secret_key(b"a\xe2\x80\xaeb")); // U+202E RLO bidi
    assert!(!sdk_validate_module_secret_key(b"a\xe3\x80\x80b")); // U+3000 ideographic space
    assert!(!sdk_validate_module_secret_key(b"bad\xffkey")); // invalid UTF-8
    assert!(!sdk_validate_module_secret_key(&[b'k'; 257]));

    // 5-7. CallerContext pure helpers
    assert_eq!(sdk_caller_origin_tag(0), 0);
    assert_eq!(sdk_caller_origin_tag(1), 1);
    assert_eq!(sdk_caller_origin_tag(2), 1);
    assert_eq!(sdk_caller_origin_tag(3), 255);
    assert!(sdk_caller_allows_project(0, false));
    assert!(!sdk_caller_allows_project(1, true));
    assert!(sdk_caller_allows_project(2, true));
    assert!(!sdk_caller_allows_project(2, false));
    assert!(!sdk_caller_allows_project(3, true));
    assert_eq!(sdk_caller_verified_auth_tag(0, 0), 0);
    assert_eq!(sdk_caller_verified_auth_tag(0, 1), 1);
    assert_eq!(sdk_caller_verified_auth_tag(2, 1), 1);
    assert_eq!(sdk_caller_verified_auth_tag(1, 0), 255);
    assert_eq!(sdk_caller_verified_auth_tag(0, 2), 255);

    // 8-10. PolicySnapshot & CapabilityStatus
    assert!(sdk_policy_snapshot_bounds_ok(0, 0));
    assert!(sdk_policy_snapshot_bounds_ok(1024, 256));
    assert!(!sdk_policy_snapshot_bounds_ok(1025, 256));
    assert!(!sdk_policy_snapshot_bounds_ok(1024, 257));
    assert_eq!(
        sdk_policy_snapshot_intersect_flags(true, false, true, false, true, false),
        Some([0, 1, 0])
    );
    assert_eq!(
        sdk_policy_snapshot_intersect_flags(true, false, true, true, false, true),
        Some([1, 0, 1])
    );
    assert_eq!(sdk_capability_status_flags(0), 2);
    assert_eq!(sdk_capability_status_flags(1), 1);
    assert_eq!(sdk_capability_status_flags(2), 0);
    assert_eq!(sdk_capability_status_flags(3), 0);
    assert_eq!(sdk_capability_status_flags(4), 255);

    // 11-13. MCP server ident, module naming (Bug Fix #2), owner check
    assert!(sdk_validate_mcp_server_ident(b"agentsquarters-browser-pw"));
    assert!(!sdk_validate_mcp_server_ident(b""));
    assert!(!sdk_validate_mcp_server_ident(b"agentsquarters:browser:pw"));
    assert!(!sdk_validate_mcp_server_ident(&[b'a'; 129]));
    assert!(sdk_validate_module_mcp_server_name(
        b"browser",
        b"agentsquarters-browser"
    ));
    assert!(sdk_validate_module_mcp_server_name(
        b"browser",
        b"agentsquarters-browser-pw"
    ));
    assert!(!sdk_validate_module_mcp_server_name(
        b"browser",
        b"agentsquarters-browser-"
    ));
    assert!(!sdk_validate_module_mcp_server_name(
        b"browser",
        b"agentsquarters-other-pw"
    ));
    // Bug Fix #2: empty or invalid module_id rejected!
    assert!(!sdk_validate_module_mcp_server_name(b"", b"agentsquarters-"));
    assert!(!sdk_validate_module_mcp_server_name(
        b"",
        b"agentsquarters--foo"
    ));
    assert!(!sdk_validate_module_mcp_server_name(
        b"BadMod",
        b"agentsquarters-BadMod-x"
    ));
    assert_eq!(
        sdk_check_mcp_server_owner_name(0, b"", b"agentsquarters-browser"),
        0
    );
    assert_eq!(
        sdk_check_mcp_server_owner_name(1, b"browser", b"agentsquarters-browser-pw"),
        0
    );
    assert_eq!(
        sdk_check_mcp_server_owner_name(1, b"browser", b"github"),
        1
    );
    assert_eq!(sdk_check_mcp_server_owner_name(2, b"", b"github"), 0);
    assert_eq!(
        sdk_check_mcp_server_owner_name(2, b"", b"AgentsQuarters-custom"),
        3
    );
    assert_eq!(sdk_check_mcp_server_owner_name(2, b"", b"bad:name"), 2);
    assert_eq!(sdk_check_mcp_server_owner_name(9, b"", b"github"), 255);

    // 14-15. Route effective methods & WebSocket upgrade (Bug Fix #3)
    assert_eq!(sdk_route_effective_methods_mask(0), 3); // GET -> GET|HEAD
    assert_eq!(sdk_route_effective_methods_mask(6), 3); // WS -> GET|HEAD
    assert_eq!(sdk_route_effective_methods_mask(1), 2); // HEAD
    assert_eq!(sdk_route_effective_methods_mask(2), 4); // POST
    assert_eq!(sdk_route_effective_methods_mask(3), 8); // PUT
    assert_eq!(sdk_route_effective_methods_mask(4), 16); // PATCH
    assert_eq!(sdk_route_effective_methods_mask(5), 32); // DELETE
    assert_eq!(sdk_route_effective_methods_mask(7), 0);
    assert!(sdk_is_websocket_upgrade_header(b"websocket"));
    assert!(sdk_is_websocket_upgrade_header(b"h2c, \tWebSocket "));
    assert!(!sdk_is_websocket_upgrade_header(b"h2c"));
    assert!(!sdk_is_websocket_upgrade_header(b""));
    // Bug Fix #3: rejects CRLF/NUL/NBSP header injection
    assert!(!sdk_is_websocket_upgrade_header(
        b"websocket\r\nX-Inject: 1"
    ));
    assert!(!sdk_is_websocket_upgrade_header(b"websocket\x00"));
    assert!(!sdk_is_websocket_upgrade_header(b"\xc2\xa0websocket"));

    // 16-17. V1 route template validator (Bug Fix #4) & pairwise conflict (Bug Fix #30)
    assert_eq!(
        sdk_validate_v1_route_path(b"/v1/projects/{id}/tasks/{task_id}"),
        (0, [4, 2, 0])
    );
    assert_eq!(sdk_validate_v1_route_path(b"/v1/files/{*rest}"), (0, [2, 1, 1]));
    assert_eq!(sdk_validate_v1_route_path(b"/v2/status").0, 1);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/files/{*rest}/tail").0, 4);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a/{id}/b/{id}").0, 6);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a/{}").0, 3);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a/{1bad}").0, 5);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a/pre{id}").0, 3);
    // Bug Fix #4: ?, #, \, ., .. and >256 bytes rejected
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a?foo=1").0, 2);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a#frag").0, 2);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/a\\b").0, 2);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/../secret").0, 2);
    assert_eq!(sdk_validate_v1_route_path(b"/v1/./status").0, 2);
    let long_route = format!("/v1/{}", "a".repeat(260));
    assert_eq!(sdk_validate_v1_route_path(long_route.as_bytes()).0, 7);
    // Pairwise conflicts including Bug Fix #30 (`{a}/sub1` vs `{b}/sub2` matchit conflict!)
    assert_eq!(
        sdk_v1_route_paths_conflict(b"/v1/items/{a}", false, 3, b"/v1/items/{b}", false, 3, false),
        2
    );
    assert_eq!(
        sdk_v1_route_paths_conflict(b"/v1/items/{a}", false, 0, b"/v1/items/{b}", false, 3, false),
        1
    );
    assert_eq!(
        sdk_v1_route_paths_conflict(b"/v1/items/{a}", false, 3, b"/v1/items/{b}", false, 3, true),
        2
    );
    assert_eq!(
        sdk_v1_route_paths_conflict(b"/v1/status", true, 3, b"/v1/status", false, 4, false),
        3
    );
    assert_eq!(
        sdk_v1_route_paths_conflict(
            b"/v1/items/{a}/sub",
            false,
            3,
            b"/v1/items/{b}/sub",
            false,
            4,
            false
        ),
        4
    );
    assert_eq!(
        sdk_v1_route_paths_conflict(
            b"/v1/files/{id}",
            false,
            3,
            b"/v1/files/{*rest}",
            false,
            3,
            false
        ),
        5
    );
    // Bug Fix #30: matchit 0.8 shared-prefix differing param names caught cleanly!
    assert_eq!(
        sdk_v1_route_paths_conflict(
            b"/v1/items/{a}/sub1",
            false,
            3,
            b"/v1/items/{b}/sub2",
            false,
            3,
            false
        ),
        5
    );
    assert_eq!(
        sdk_v1_route_paths_conflict(
            b"/v1/items/{id}/sub1",
            false,
            3,
            b"/v1/items/{id}/sub2",
            false,
            3,
            false
        ),
        0
    );

    // 18-22. Redaction liveness (Bug Fix #5) & scoped release
    assert!(!sdk_redaction_needs_liveness_probe(
        false, false, true, 1000, 1500, 1000
    ));
    assert!(sdk_redaction_needs_liveness_probe(
        false, false, true, 1000, 2000, 1000
    ));
    // Bug Fix #5: retrograde clock (`now < last`) fails closed (returns true)
    assert!(sdk_redaction_needs_liveness_probe(
        false, false, true, 1000, 900, 1000
    ));
    assert!(sdk_redaction_needs_liveness_probe(
        true, false, true, 1000, 1100, 1000
    ));
    assert_eq!(
        sdk_redaction_finish_liveness(true, 5, true, 5, false, false),
        0
    );
    assert_eq!(
        sdk_redaction_finish_liveness(true, 5, true, 5, true, false),
        1
    );
    assert_eq!(
        sdk_redaction_finish_liveness(true, 5, true, 6, false, false),
        2
    );
    assert!(sdk_redaction_rotate_clears_lock(true, 7, true, 7));
    assert!(!sdk_redaction_rotate_clears_lock(true, 7, true, 8));
    assert!(!sdk_redaction_rotate_clears_lock(false, 7, true, 7));
    assert_eq!(sdk_scoped_frame_header_valid(b"\x00\x00\x00\x02hi"), 0);
    assert_eq!(sdk_scoped_frame_header_valid(b"\x00\x00"), 1);
    assert_eq!(sdk_scoped_frame_header_valid(b"\x01\x00\x00\x00"), 2);
    assert_eq!(sdk_scoped_frame_header_valid(b"\x00\x00\x00\x03hi"), 3);
    assert_eq!(sdk_scoped_frame_header_valid(b"\x00\x00\x00\x02\xff\xfe"), 4);
    assert!(sdk_scoped_release_valid(
        100, true, 90, 1000, 1, true, 1, 2, 2, false, false, 10, 500
    ));
    assert!(!sdk_scoped_release_valid(
        80, true, 90, 1000, 1, true, 1, 2, 2, false, false, 10, 500
    ));
    assert!(!sdk_scoped_release_valid(
        100, true, 90, 1000, 1, true, 1, 2, 2, true, false, 10, 500
    ));

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART B: crates/remote/src/gates & model (25 exports, Bug Fixes #6..#10)
    // ═════════════════════════════════════════════════════════════════════════════════

    // 23. Lifecycle transitions
    assert!(remote_can_transition_lifecycle(0, 1));
    assert!(remote_can_transition_lifecycle(1, 2));
    assert!(remote_can_transition_lifecycle(2, 3));
    assert!(remote_can_transition_lifecycle(3, 2));
    assert!(remote_can_transition_lifecycle(5, 0));
    assert!(!remote_can_transition_lifecycle(0, 2));
    assert!(!remote_can_transition_lifecycle(5, 2));
    assert!(!remote_can_transition_lifecycle(4, 2));

    // 24. Admission gate (Bug Fix #6: host_epoch == 0 rejected)
    assert!(remote_admit_request(
        2, 2, false, false, 0, false, 0, 0, 10, 0, 0, true, false, false, false
    ));
    assert!(remote_admit_request(
        2, 5, true, true, 0, false, 1, 1, 10, 20, 30, true, true, false, false
    ));
    assert!(!remote_admit_request(
        2, 5, true, true, 0, false, 0, 0, 10, 20, 30, true, true, false, false
    )); // Bug Fix #6: epoch 0 rejected
    assert!(!remote_admit_request(
        2, 5, true, true, 2, false, 1, 1, 10, 20, 30, true, true, false, false
    )); // invalid scope > 1 rejected
    assert!(!remote_admit_request(
        2, 5, true, true, 1, false, 1, 1, 10, 20, 30, true, true, false, false
    )); // observer denied OwnerFull
    assert!(remote_admit_request(
        2, 6, true, true, 0, false, 1, 1, 10, 20, 30, true, true, true, true
    ));
    assert!(!remote_admit_request(
        2, 6, true, true, 0, false, 1, 1, 10, 20, 30, true, true, true, false
    ));

    // 25. Pairing claim gate
    assert_eq!(
        remote_evaluate_pairing_claim(
            1000, 120_000, 5000, 125_000, true, 4000, 100, true, true, false, true, true
        ),
        0
    );
    assert_eq!(
        remote_evaluate_pairing_claim(
            1000, 120_000, 5000, 125_000, true, 4000, 5001, true, true, false, true, true
        ),
        3
    );
    assert_eq!(
        remote_evaluate_pairing_claim(
            1000, 120_000, 3999, 125_000, true, 4000, 0, true, true, false, true, true
        ),
        2
    );

    // 26-31. Enum parsers
    assert_eq!(remote_parse_scope(b"owner_full"), 0);
    assert_eq!(remote_parse_scope(b"observer_readonly"), 1);
    assert_eq!(remote_parse_scope(b"admin"), 255);
    assert_eq!(remote_parse_client_kind(b"web_browser"), 0);
    assert_eq!(remote_parse_client_kind(b"ios_native"), 1);
    assert_eq!(remote_parse_client_kind(b"android"), 255);
    assert_eq!(remote_parse_keep_awake_policy(b"work_only"), 0);
    assert_eq!(
        remote_parse_keep_awake_policy(b"while_remote_enabled_on_ac"),
        1
    );
    assert_eq!(remote_parse_keep_awake_policy(b"always"), 255);
    assert_eq!(remote_parse_transport_kind(b"tailscale_direct_tls"), 0);
    assert_eq!(remote_parse_transport_kind(b"direct_lan_tls"), 1);
    assert_eq!(remote_parse_transport_kind(b"tailscale_serve_fallback"), 2);
    assert_eq!(remote_parse_transport_kind(b"e2ee_relay"), 3);
    assert_eq!(remote_parse_transport_kind(b"unknown"), 255);
    assert_eq!(remote_transport_default_priority(1), 10);
    assert_eq!(remote_transport_default_priority(0), 20);
    assert_eq!(remote_transport_default_priority(2), 30);
    assert_eq!(remote_transport_default_priority(3), 40);
    assert_eq!(remote_transport_default_priority(9), 255);
    for (s, tag) in [
        (&b"off"[..], 0u8),
        (b"starting", 1),
        (b"ready", 2),
        (b"degraded", 3),
        (b"stopping", 4),
        (b"fault", 5),
        (b"other", 255),
    ] {
        assert_eq!(remote_parse_transport_phase(s), tag);
    }

    // 32-33. Exhaustive 207-command 7-tier matrix parity check
    let local_only_cmds = [
        "engine.stop",
        "engine.set_background",
        "secret.set",
        "secret.delete",
        "toolkit.save",
        "toolkit.delete",
        "library.copy",
        "project.new",
        "project.create",
        "project.restore",
        "project.location",
        "project.set_root",
        "project.show_folder",
        "workspace.attach",
        "workspace.rebind",
        "bug_report.file",
        "bug_report.settle",
        "bug_report.make_ticket",
        "bug_report.delete",
        "hub.reusable_agent.save",
        "hub.reusable_agent.delete",
        "client.listening",
        "window.answer",
        "settings.put_back",
        "trigger.save",
        "trigger.delete",
        "trigger.forget",
        "worktree.account_retained_original",
        "worktree.ack_external_merge",
        "worktree.set_integration_target",
        "worktree.waive_dependency",
        "worktree.confirm_quiescence",
        "worktree.recover_corrupt_ledger",
        "worktree.resolve_custody",
        "worktree.resolve_setup_files",
    ];
    let self_cmds = ["client.heartbeat", "client.leaving"];
    let step_up_cmds = [
        "project.archive",
        "backlog.task.delete",
        "backlog.column.delete",
        "dev_command.save",
        "dev_command.update",
        "dev_command.delete",
        "dev_command.run",
        "dev_command.stop",
        "dev_command.allow_all",
        "dev_command.pin",
        "command_folder.change",
        "command_folder.delete",
        "command_proposal.answer",
        "worktree.create",
        "worktree.remove",
        "worktree.set_keep",
        "worktree.merge",
        "worktree.prepare",
        "worktree.use_as_it_is",
        "worktree.stop_setup",
        "tool_policy.set",
        "attachment.set",
        "attachment.remove",
        "document.present",
        "document.delete",
        "trigger.toggle",
        "trigger.run_now",
    ];
    let owner_full_cmds = [
        "engine.ping",
        "conversation.create",
        "conversation.send",
        "conversation.quota.answer",
        "conversation.queue.cancel",
        "conversation.queue.send_mail",
        "conversation.queue.flush",
        "execution.cancel",
        "assistant.create",
        "assistant.open",
        "assistant.say",
        "assistant.new_conversation",
        "assistant.dismiss_offer",
        "prepared_message.add",
        "prepared_message.change",
        "prepared_message.edit",
        "prepared_message.time",
        "prepared_message.move",
        "prepared_message.remove",
        "prepared_message.restore",
        "prepared_message.take_back",
        "prepared_message.send",
        "message.send_again",
        "session.change",
        "session.cancel_change",
        "session.release_queue",
        "conversation.start_fresh",
        "conversation.back_to_project",
        "conversation.fork",
        "conversation.undo_succession",
        "decision.answer",
        "task.delegate",
        "delegation.update",
        "mail.send",
        "mail.extend_limit",
        "open_space.mark_reviewed",
        "open_space.agent_opened",
        "open_space.set_parked",
        "open_space.clear_runs",
        "open_space.dispatch",
        "open_space.dismiss_anomaly",
        "backlog.column.apply_set",
        "backlog.column.create",
        "backlog.column.update",
        "backlog.task.create",
        "backlog.task.update",
        "backlog.task.bring_back",
        "backlog.task.move",
        "backlog.task.start_next",
        "backlog.epic.run",
        "backlog.epic.stop",
        "backlog.task.reorder",
        "backlog.task.submit_review",
        "backlog.task.review",
        "backlog.link.add",
        "backlog.link.remove",
        "backlog.checklist.add",
        "backlog.checklist.toggle",
        "backlog.checklist.delete",
        "backlog.comment.add",
        "todo.create",
        "todo.update",
        "todo.delete",
        "idea.create",
        "idea.update",
        "idea.delete",
        "idea.promote",
        "idea.return_tickets",
        "note.save",
        "note.update",
        "note.archive",
        "note.unarchive",
        "note.delete",
        "memory.save",
        "memory.delete",
        "lesson.submit",
        "lesson.review",
        "lesson.review_change",
        "lesson.decide",
        "prompt.save",
        "prompt.update",
        "prompt.delete",
        "prompt.bring_back",
        "skill.save",
        "skill.update",
        "skill.delete",
        "skill.bring_back",
        "agent.create",
        "agent.ensure_coordinator",
        "agent.make_coordinator",
        "agent.duplicate",
        "agent.configure",
        "agent.update_profile",
        "agent.change_role",
        "agent.set_look",
        "agent.close",
        "agent.bring_back",
        "agent.end_session",
        "agent.resume_session",
        "agent.set_pinned",
        "agent.place",
        "agent.rename",
        "agent.restore",
        "agent_group.create",
        "agent_group.rename",
        "agent_group.move",
        "agent_group.delete",
        "hub.reusable_agent.spawn",
        "project.brief",
        "project.set_brief",
        "project.pause",
        "project.resume",
        "project.open_tab",
        "project.close_tab",
        "project.rename",
        "project.set_icon",
        "hub.zone.save",
        "hub.zone.delete",
        "hub.project_metadata.set",
        "settings.set",
        "role.create",
        "role.update",
        "role.replace",
        "role.delete",
        "role.restore",
        "team.save",
        "team.delete",
        "team.run.start",
        "team.run.accept_step",
        "team.run.retry_step",
        "team.run.cancel_branch",
        "team.run.thaw_cycles",
        "team.run.finalize",
        "team.run.reopen",
        "team.run.cancel",
        "team.note.post",
        "trigger.skip_occurrence",
        "pull.inspect",
        "pull.connect",
        "pull.disconnect",
        "pull.start",
        "pull.stop",
        "telemetry.set_quota_prefs",
    ];
    assert_eq!(
        local_only_cmds.len() + self_cmds.len() + step_up_cmds.len() + owner_full_cmds.len(),
        207
    );
    for c in local_only_cmds {
        assert_eq!(remote_classify_command_explicit(c.as_bytes()), 1, "{c}");
        assert_eq!(remote_classify_command(c.as_bytes()), 1, "{c}");
    }
    for c in self_cmds {
        assert_eq!(remote_classify_command_explicit(c.as_bytes()), 3, "{c}");
        assert_eq!(remote_classify_command(c.as_bytes()), 3, "{c}");
    }
    for c in step_up_cmds {
        assert_eq!(remote_classify_command_explicit(c.as_bytes()), 6, "{c}");
        assert_eq!(remote_classify_command(c.as_bytes()), 6, "{c}");
    }
    for c in owner_full_cmds {
        assert_eq!(remote_classify_command_explicit(c.as_bytes()), 5, "{c}");
        assert_eq!(remote_classify_command(c.as_bytes()), 5, "{c}");
    }
    assert_eq!(remote_classify_command_explicit(b"nonexistent.cmd"), 255);
    assert_eq!(remote_classify_command(b"nonexistent.cmd"), 1);

    // 34-35. Exhaustive route matrix + Bug Fix #7 (malformed braces rejected)
    for (method, path, expected) in [
        ("GET", "/mcp/control", 0u8),
        ("POST", "/hooks/anything", 0),
        ("GET", "/v1/local/remote", 0),
        ("POST", "/v1/local/remote/enable", 0),
        ("GET", "/v1/voice/status", 0),
        ("HEAD", "/v1/voice/ws", 0),
        ("POST", "/v1/auth/session", 0),
        ("GET", "/v1/ops/secrets", 0),
        ("GET", "/v1/ops/documents/{id}/web-pass", 0),
        ("GET", "/v1/worktrees/{id}/setup-provenance", 0),
        ("POST", "/v1/notices/{id}/claim", 1),
        ("POST", "/v1/worker-sessions", 1),
        ("POST", "/v1/worker-sessions/{id}", 1),
        ("GET", "/v1/remote/auth/status", 2),
        ("HEAD", "/v1/remote/pair/requests/{req_id}", 2),
        ("POST", "/v1/remote/pair/requests", 2),
        ("POST", "/v1/remote/pair/requests/{req_id}/redeem", 2),
        ("POST", "/v1/remote/auth/refresh", 2),
        ("POST", "/v1/remote/auth/logout", 3),
        ("POST", "/v1/commands", 3),
        ("GET", "/v1/remote/capabilities", 3),
        ("POST", "/v1/commands/receipt", 5),
        ("POST", "/v1/projects/{p}/message-files", 5),
        ("POST", "/v1/assistant/message-files", 5),
        ("POST", "/v1/projects/{p}/files/refresh", 5),
        ("POST", "/v1/worker-sessions/drafts", 5),
        ("POST", "/v1/telemetry/quotas/refresh", 5),
        ("GET", "/v1/worktrees/{id}/setup-output", 5),
        ("GET", "/v1/events", 4),
        ("GET", "/v1/status", 4),
        ("GET", "/v1/roles/{role_id}", 4),
        ("HEAD", "/v1/projects/{p}/conversations/{c}/entries/{e}", 4),
        ("GET", "/v1/projects/{p}/backlog/epics/{e}/run-preview", 4),
        ("GET", "/v1/ops/documents/{doc_id}/file?download=1", 4),
        ("GET", "/v1/worker-sessions/{id}", 4),
    ] {
        assert_eq!(
            remote_classify_route_explicit(method.as_bytes(), path.as_bytes()),
            expected,
            "{method} {path}"
        );
        assert_eq!(
            remote_classify_route(method.as_bytes(), path.as_bytes()),
            expected,
            "{method} {path}"
        );
    }
    // Bug Fix #7: unclosed `{`, stray `}`, `/` inside `{...}`, partial braces, `//`, `#`, `\` rejected!
    for bad_path in [
        "/v1/roles/{unclosed/extra",
        "/v1/roles/{a/b}",
        "/v1/roles/pre{id}",
        "/v1/roles/foo}bar",
        "/v1/roles/{{id}}",
        "/v1//status",
        "/v1/status#frag",
        "/v1/status\\bad",
    ] {
        assert_eq!(
            remote_classify_route_explicit(b"GET", bad_path.as_bytes()),
            255,
            "bad={bad_path}"
        );
        assert_eq!(
            remote_classify_route(b"GET", bad_path.as_bytes()),
            0,
            "bad={bad_path}"
        );
    }

    // 36-42. Exhaustive 38 allowed settings + agent/decision/trigger/exposure guards
    let allowed_settings = [
        "provider",
        "model",
        "reasoning_effort",
        "default_models",
        "default_efforts",
        "pinned_models",
        "memory_enabled",
        "memory_mode",
        "skills_delivery",
        "ask_user_enabled",
        "delegation_answers",
        "project_coordinator",
        "skills_mode",
        "agent_counters_from",
        "chat_keep_place",
        "chat_show_actions",
        "chat_unfold_letters",
        "assistant_enabled",
        "assistant_tasks_to_one",
        "assistant_tasks_to_all",
        "notices.needs_you",
        "notices.finished",
        "notices.commands",
        "notices.limits",
        "notices.limits_at",
        "notices.limits_by_window",
        "notices.sound",
        "notices.focus",
        "notices.when",
        "notices.quiet_hours",
        "notices.questions_pass",
        "tickets.auto_launch_limit",
        "tickets.resume_after_unblock",
        "tickets.merged_pr_lane",
        "tickets.after_done",
        "tickets.auto_cleanup_worktrees",
        "tickets.new_tickets_use_worktree",
        "tickets.new_tickets_auto_merge",
    ];
    assert_eq!(allowed_settings.len(), 38);
    for k in allowed_settings {
        assert!(remote_is_allowed_setting_key(k.as_bytes()), "{k}");
    }
    for priv_k in [
        "env_vars",
        "provider_env_vars",
        "program_paths",
        "permission_mode",
        "default_permission_modes",
        "tickets.worktree_setup_commands",
        "restore_commands",
        "chained_turns_limit",
        "keep_awake",
        "notices.without_windows",
    ] {
        assert!(!remote_is_allowed_setting_key(priv_k.as_bytes()), "{priv_k}");
    }
    for f in [
        "env_vars",
        "permission_mode",
        "working_directories",
        "starts_without_asking",
        "gives_tasks_without_asking",
    ] {
        assert!(remote_is_forbidden_agent_profile_field(f.as_bytes()), "{f}");
    }
    assert!(!remote_is_forbidden_agent_profile_field(b"display_name"));
    assert_eq!(remote_agent_command_guard_mode(b"agent.update_profile"), 2);
    assert_eq!(remote_agent_command_guard_mode(b"agent.create"), 1);
    assert_eq!(remote_agent_command_guard_mode(b"assistant.create"), 1);
    assert_eq!(remote_agent_command_guard_mode(b"conversation.send"), 0);
    assert!(remote_is_decision_answer_allowed(false, false, false, false));
    assert!(!remote_is_decision_answer_allowed(true, true, false, false));
    assert!(!remote_is_decision_answer_allowed(false, false, true, false));
    assert!(!remote_is_decision_answer_allowed(false, false, false, true));
    assert_eq!(
        remote_classify_trigger_command(b"trigger.toggle", 0, true),
        5
    );
    assert_eq!(
        remote_classify_trigger_command(b"trigger.toggle", 0, false),
        6
    );
    assert_eq!(
        remote_classify_trigger_command(b"trigger.toggle", 1, true),
        1
    );
    assert!(remote_is_trigger_op_allowed(
        b"trigger.run_now",
        0,
        false,
        true
    ));
    assert!(!remote_is_trigger_op_allowed(
        b"trigger.run_now",
        0,
        false,
        false
    ));
    assert!(!remote_is_trigger_op_allowed(
        b"trigger.run_now",
        1,
        true,
        true
    ));
    assert!(remote_is_route_allowed_for_exposure(1, 0, b"/v1/status"));
    assert!(!remote_is_route_allowed_for_exposure(0, 0, b"/v1/status"));
    assert!(!remote_is_route_allowed_for_exposure(1, 6, b"/v1/status"));

    // 43-47. Canonical origin (Bug Fix #8), LAN authority, SPKI pin (Bug Fix #9), Profile (Bug Fix #10)
    assert_eq!(
        remote_validate_canonical_origin(b"https://mac.tailnet.ts.net:43443"),
        (0, 43443)
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://mac.tailnet.ts.net"),
        (0, 443)
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://192.168.1.42:43443"),
        (0, 43443)
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://[fd00:1234::42]:43443"),
        (0, 43443)
    );
    // Bug Fix #8: RFC 1035 <=253 DNS, RFC 5952 no leading-zero IPv6, IPv4-mapped/compat/loopback rejected
    let long_dns = format!("https://{}.example.com:443", "a.".repeat(125));
    assert_ne!(remote_validate_canonical_origin(long_dns.as_bytes()).0, 0);
    assert_eq!(
        remote_validate_canonical_origin(b"https://[fd00:0001::42]:43443").0,
        3
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://[::ffff:127.0.0.1]:43443").0,
        3
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://[::127.0.0.1]:43443").0,
        3
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://[::0.0.0.1]:43443").0,
        3
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://[::ffff:224.0.0.1]:43443").0,
        3
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://127.0.0.1:43443").0,
        3
    );
    assert_eq!(
        remote_validate_canonical_origin(b"https://[FD00::1]:43443").0,
        3
    );
    assert_eq!(
        remote_validate_lan_authority(b"192.168.1.42:43443"),
        (0, 43443)
    );
    assert_eq!(remote_validate_lan_authority(b"192.168.1.42").0, 2);

    // Bug Fix #9: strict SPKI SHA-256 pin (44-char b64 padded, 43-char b64url canonical, or 64-char hex)
    let valid_b64_32 = b"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
    let valid_spki = b"sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
    let valid_b64url_32 = b"sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
    let valid_hex64 = b"sha256/0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    assert!(remote_validate_spki_pin(valid_spki));
    assert!(remote_validate_spki_pin(valid_b64_32));
    assert!(remote_validate_spki_pin(valid_b64url_32));
    assert!(remote_validate_spki_pin(valid_hex64));
    assert!(!remote_validate_spki_pin(
        b"============================================"
    )); // all-`=` rejected
    assert!(!remote_validate_spki_pin(
        b"sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB"
    )); // non-canonical trailing bits / unpadded 44-char rejected
    assert!(!remote_validate_spki_pin(
        b"sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=="
    )); // wrong pad count rejected
    assert!(!remote_validate_spki_pin(
        b"sha256/AAAA+AAA_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    )); // mixed std+url alphabet rejected

    // Bug Fix #10: HostConnectionProfile header
    assert_eq!(
        remote_validate_host_profile_header(b"host-123", valid_b64_32, 1, 1),
        0
    );
    assert_eq!(
        remote_validate_host_profile_header(b"host 123", valid_b64_32, 1, 1),
        1
    );
    assert_eq!(
        remote_validate_host_profile_header(b"host-123", b"not-b64", 1, 1),
        2
    );
    assert_eq!(
        remote_validate_host_profile_header(b"host-123", valid_b64_32, 0, 1),
        3
    );
    assert_eq!(
        remote_validate_host_profile_header(b"host-123", valid_b64_32, 1, 33),
        4
    );
    assert_eq!(
        remote_validate_route_advertisement(
            1,
            b"https://192.168.1.42:43443",
            true,
            valid_spki,
            true,
            b"_aq._tcp"
        ),
        0
    );
    assert_eq!(
        remote_validate_route_advertisement(
            1,
            b"https://192.168.1.42:43443",
            false,
            b"",
            true,
            b"_aq._tcp"
        ),
        5
    );

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART C: crates/remote/src/http/ (24 exports, Bug Fixes #11..#19)
    // ═════════════════════════════════════════════════════════════════════════════════

    // 48-50. Pairing SAS & IKM lens
    assert!(remote_validate_pairing_sas_format(b"012345"));
    assert!(!remote_validate_pairing_sas_format(b"12345"));
    assert!(!remote_validate_pairing_sas_format(b"01234a"));
    assert_eq!(remote_format_sas_code(0, 0, 0, 0, 0, 15, 66, 65), 1);
    assert!(remote_validate_pairing_ikm_lens(32, 91));
    assert!(!remote_validate_pairing_ikm_lens(32, 90));

    // 51-53. Headers & transport header policy (Bug Fix #11)
    assert!(remote_is_proxy_forwarding_header(b"X-Forwarded-For"));
    assert!(remote_is_proxy_forwarding_header(b"Forwarded"));
    assert!(!remote_is_proxy_forwarding_header(b"User-Agent"));
    assert!(remote_is_singleton_security_header(b"Sec-Fetch-Site"));
    assert!(remote_is_singleton_security_header(b"Authorization"));
    assert!(!remote_is_singleton_security_header(b"Accept"));
    let orig = b"https://mac.tailnet.ts.net:43443";
    let host = b"mac.tailnet.ts.net:43443";
    assert_eq!(
        remote_validate_transport_header_policy(
            false, false, false, false, false, true, b"DPoP tok123", true, false, true, host,
            false, b"", false, b"", true, orig, orig
        ),
        0
    );
    // Bug Fix #11: empty/ws/ctrl token after `"DPoP "` rejected!
    assert_eq!(
        remote_validate_transport_header_policy(
            false, false, false, false, false, true, b"DPoP ", true, false, true, host, false,
            b"", false, b"", true, orig, orig
        ),
        5
    );
    assert_eq!(
        remote_validate_transport_header_policy(
            false, false, false, false, false, true, b"DPoP bad tok", true, false, true, host,
            false, b"", false, b"", true, orig, orig
        ),
        5
    );
    // Mixing cookie + Authorization rejected!
    assert_eq!(
        remote_validate_transport_header_policy(
            false, false, false, false, true, true, b"DPoP tok123", true, false, true, host,
            false, b"", false, b"", true, orig, orig
        ),
        4
    );

    // 54. Cookie extractor (Bug Fix #12)
    assert_eq!(
        remote_extract_cookie_span(b"a=1; __Host-aq-remote=tok99", 1, false, 0),
        (1, [22, 5])
    );
    assert_eq!(
        remote_extract_cookie_span(b"__Host-aq-remote=a; __Host-aq-remote=b", 2, true, 0).0,
        3
    );
    assert_eq!(
        remote_extract_cookie_span(b"__Host-aq-remote=a", 2, false, 0).0,
        2
    );
    // Bug Fix #12: empty target cookie -> 5, space/ctrl/quote/comma/backslash -> 4, malformed pair -> 4
    assert_eq!(
        remote_extract_cookie_span(b"__Host-aq-remote=", 1, false, 0).0,
        5
    );
    assert_eq!(
        remote_extract_cookie_span(b"__Host-aq-remote=bad tok", 1, false, 0).0,
        4
    );
    assert_eq!(
        remote_extract_cookie_span(b"notapair; __Host-aq-remote=ok", 1, false, 0).0,
        4
    );

    // 55-57. Cookie CSRF & Sec-Fetch-Site (Bug Fixes #13 & #14: non-UTF-8 fails closed!)
    assert!(remote_check_cookie_csrf(
        true,
        true,
        orig,
        true,
        b"AgentsQuarters",
        true,
        true,
        b"same-origin",
        orig
    ));
    assert!(!remote_check_cookie_csrf(
        true,
        true,
        orig,
        true,
        b"AgentsQuarters",
        true,
        false, // Bug Fix #13: present non-UTF-8 Sec-Fetch-Site MUST fail closed!
        b"",
        orig
    ));
    assert!(remote_check_sec_fetch_site(true, true, true, b"same-origin"));
    assert!(!remote_check_sec_fetch_site(false, true, false, b"")); // Bug Fix #14!
    assert!(!remote_check_sec_fetch_site(false, true, true, b"cross-site"));
    assert!(remote_check_public_auth_post_csrf(
        false,
        false,
        b"ios_native",
        b"/v1/remote/pair/requests",
        false,
        b"",
        false,
        b""
    ));

    // 58-60. CSP profile (Bug Fix #15), no-store, frame-ancestors (Bug Fix #16)
    assert_eq!(
        remote_classify_csp_profile(true, b"/v1/ops/documents/doc1/file"),
        1
    );
    assert_eq!(
        remote_classify_csp_profile(true, b"/v1/assistant/message-files/f1"),
        2
    );
    assert_eq!(
        remote_classify_csp_profile(true, b"/v1/projects/p1/message-files/f1"),
        2
    );
    // Bug Fix #15: empty ID / nested slash MUST stay Profile A (0), never downgrade to B/C!
    assert_eq!(
        remote_classify_csp_profile(true, b"/v1/ops/documents//file"),
        0
    );
    assert_eq!(
        remote_classify_csp_profile(true, b"/v1/ops/documents/a/b/file"),
        0
    );
    assert_eq!(
        remote_classify_csp_profile(true, b"/v1/projects/p1/message-files/"),
        0
    );
    assert!(remote_path_requires_no_store(b"/v1/status"));
    assert!(!remote_path_requires_no_store(b"/assets/app.js"));
    assert!(remote_csp_has_frame_ancestors(
        b"default-src 'self'; frame-ancestors 'none'"
    ));
    // Bug Fix #16: directive-name matching prevents substring spoof
    assert!(!remote_csp_has_frame_ancestors(
        b"default-src 'self'; report-uri /frame-ancestors"
    ));
    assert!(!remote_csp_has_frame_ancestors(b"x-frame-ancestors 'none'"));

    // 61-63. DPoP JWS, claims (Bug Fix #17), htu
    assert_eq!(
        remote_validate_dpop_jwt_structure(b"abc.def.ghi"),
        (0, [3, 4, 3, 8, 3])
    );
    assert_ne!(remote_validate_dpop_jwt_structure(b"abc.def").0, 0);
    assert_eq!(
        remote_validate_dpop_claims(
            b"dpop+jwt", b"ES256", b"EC", b"P-256", 32, 32, 64, b"POST", b"POST", 1000, 1030,
            b"jti-1"
        ),
        0
    );
    // Bug Fix #17: whitespace/control jti rejected!
    assert_eq!(
        remote_validate_dpop_claims(
            b"dpop+jwt", b"ES256", b"EC", b"P-256", 32, 32, 64, b"POST", b"POST", 1000, 1030,
            b"   "
        ),
        6
    );
    assert_eq!(
        remote_validate_dpop_claims(
            b"dpop+jwt", b"ES256", b"EC", b"P-256", 32, 32, 64, b"POST", b"POST", 1000, 1030,
            b"bad\njti"
        ),
        6
    );
    assert!(remote_dpop_htu_matches(
        b"https://mac.ts.net/v1/commands",
        b"https://mac.ts.net",
        b"/v1/commands?x=1#y"
    ));

    // 64-71. Step-up (Bug Fix #18), SHA-256, SSE, redact, enable CT (Bug Fix #19)
    assert_eq!(remote_step_up_bind_key_tag(b"worktree.merge"), 6);
    assert!(remote_step_up_verify_version(
        b"project.archive",
        false,
        0,
        0,
        3,
        b"",
        false,
        b"",
        3
    ));
    // Bug Fix #18: host_epoch == 0 and non-canonical "03" / "+3" string epoch rejected!
    assert!(!remote_step_up_verify_version(
        b"project.archive",
        false,
        0,
        0,
        0,
        b"",
        false,
        b"",
        0
    ));
    assert!(!remote_step_up_verify_version(
        b"project.archive",
        false,
        0,
        1,
        0,
        b"03",
        false,
        b"",
        3
    ));
    assert!(!remote_step_up_verify_version(
        b"project.archive",
        false,
        0,
        1,
        0,
        b"+3",
        false,
        b"",
        3
    ));
    assert!(remote_validate_sha256_hex_64(
        b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    ));
    assert!(!remote_validate_sha256_hex_64(b"short"));
    assert!(!remote_sse_should_forward(
        b"window.open_requested",
        0,
        true,
        false,
        b"",
        false,
        b""
    ));
    assert!(remote_sse_should_forward(
        b"command_proposal.requested",
        0,
        true,
        false,
        b"",
        false,
        b""
    ));
    assert!(!remote_sse_should_forward(
        b"command_proposal.requested",
        1,
        true,
        false,
        b"",
        false,
        b""
    ));
    assert!(remote_redact_is_exempt_pubkey_field(b"spki_pin_sha256"));
    assert!(!remote_redact_is_exempt_pubkey_field(b"api_key"));
    assert!(remote_redact_is_absolute_host_path(b"C:\\secret\\file.txt"));
    assert!(remote_redact_is_absolute_host_path(b"/etc/passwd"));
    assert!(!remote_redact_is_absolute_host_path(b"relative/path"));
    assert_eq!(remote_compact_truncate_prefix_len(b"hello"), 5);
    let long_utf8 = "é".repeat(500);
    assert_eq!(
        remote_compact_truncate_prefix_len(long_utf8.as_bytes()),
        256 * 2
    );
    // Bug Fix #19: strict RFC 9110 JSON Content-Type
    assert_eq!(
        remote_enable_validate_field_and_content_type(
            b"transport",
            true,
            b"application/json; charset=utf-8"
        ),
        0
    );
    assert_eq!(
        remote_enable_validate_field_and_content_type(
            b"transport",
            true,
            b"application/problem+json"
        ),
        0
    );
    assert_eq!(
        remote_enable_validate_field_and_content_type(b"transport", true, b"foo+json"),
        1
    );
    assert_eq!(
        remote_enable_validate_field_and_content_type(b"transport", true, b"+json"),
        1
    );

    // ═════════════════════════════════════════════════════════════════════════════════
    // PART D: crates/remote/src/manager, store, transport (28 exports, Bug Fixes #20..#29)
    // ═════════════════════════════════════════════════════════════════════════════════

    // 72-75. Pairing clock jump, charge, effective status (Bug Fix #20)
    assert_eq!(remote_pairing_clock_jump_ms(1000, 3000, 1900), 100);
    assert!(!remote_pairing_window_expired(
        1000, 121_000, 120_000, 2000, 1000
    ));
    assert!(remote_pairing_window_expired(
        1000, 121_000, 120_000, 10_000, 1000
    ));
    assert_eq!(remote_pairing_charge_attempt(0, 0, false, 0), (0, [1, 1, 0]));
    assert_eq!(
        remote_pairing_charge_attempt(10, 1, true, 1),
        (1, [10, 1, 1])
    );
    // Bug Fix #20: backward wall clock before approved_at -> Expired (4)
    assert_eq!(
        remote_pairing_request_effective_status(1, 3999, 100, true, 4000, 34_000, 30_000, false),
        4
    );
    assert_eq!(
        remote_pairing_request_effective_status(2, 5000, 100, true, 4000, 34_000, 30_000, false),
        1
    );

    // 76-77. P-256 SPKI DER (Bug Fix #21 + P2-4: 0 <= X < p, 0 < Y < p) & label sanitize (Bug Fix #22)
    let mut spki_der = [0u8; 91];
    let prefix26: [u8; 26] = [
        48, 89, 48, 19, 6, 7, 42, 134, 72, 206, 61, 2, 1, 6, 8, 42, 134, 72, 206, 61, 3, 1, 7, 3,
        66, 0,
    ];
    spki_der[..26].copy_from_slice(&prefix26);
    spki_der[26] = 0x04;
    spki_der[58] = 1; // X = 1
    spki_der[90] = 2; // Y = 2
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 0);
    // P2-4: valid SEC 1 §3.2.2.1 curve point with X = 0, Y = sqrt(b) mod p accepted!
    spki_der[27..59].fill(0);
    let y_sqrt_b: [u8; 32] = [
        0x66, 0x48, 0x5c, 0x78, 0x0e, 0x2f, 0x83, 0xd7, 0x24, 0x33, 0xbd, 0x5d, 0x84, 0xa0, 0x6b,
        0xb6, 0x54, 0x1c, 0x2a, 0xf3, 0x1d, 0xae, 0x87, 0x17, 0x28, 0xbf, 0x85, 0x6a, 0x17, 0x4f,
        0x93, 0xf4,
    ];
    spki_der[59..91].copy_from_slice(&y_sqrt_b);
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 0);
    // P2-4: (X = 0, Y = 0) and (X = 1, Y = 0) rejected!
    spki_der[59..91].fill(0);
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 3);
    spki_der[58] = 1;
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 3);
    spki_der[90] = 2;
    // X = p (NIST P-256 prime) -> rejected!
    let p256_p: [u8; 32] = [
        0xff, 0xff, 0xff, 0xff, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
        0xff, 0xff,
    ];
    spki_der[27..59].copy_from_slice(&p256_p);
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 3);
    spki_der[58] = 0xfe; // X = p - 1 -> valid field element!
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 0);
    spki_der[59..91].copy_from_slice(&p256_p); // Y = p -> rejected!
    assert_eq!(remote_pairing_validate_p256_spki_der(&spki_der), 3);

    assert_eq!(
        remote_pairing_sanitize_label_span(b"  iPhone 16  "),
        Some([2, 11, 9])
    );
    // Bug Fix #22: control-wrapped spaces -> None (use default label!)
    assert_eq!(
        remote_pairing_sanitize_label_span(b"\x01   \x02"),
        None
    );

    // 78-81. QR URI (Bug Fix #23), QR version, GF(256), BCH bits
    assert_eq!(
        remote_validate_pairing_qr_uri(
            b"https://mac.tailnet.ts.net:43443/pair#v=1&wid=0123456789abcdef0123456789abcdef&fp=0123456789abcdef"
        ),
        0
    );
    assert_eq!(
        remote_validate_pairing_qr_uri(
            b"https://mac.tailnet.ts.net:43443/pair#v=1&wid=SECRET_TOKEN&fp=0123456789abcdef"
        ),
        6
    );
    assert_eq!(
        remote_validate_pairing_qr_uri(
            b"agentsquarters://pair#v=1&wid=0123456789abcdef0123456789abcdef&fp=0123456789abcdef&lan=192.168.1.42:43443&spki=sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        ),
        0
    );
    let (qv1, qs1) = remote_qr_select_version(14);
    assert_eq!(qv1, 1);
    assert_eq!(qs1[0], 21);
    let (qv12, qs12) = remote_qr_select_version(287);
    assert_eq!(qv12, 12);
    assert_eq!(qs12[0], 65);
    assert_eq!(remote_qr_select_version(288).0, 0);
    assert_eq!(remote_qr_gf_mul(0x57, 0x83), 0x31);
    assert_eq!(remote_qr_gf_mul(0x80, 0x02), 0x1d);
    assert_eq!(
        remote_qr_format_and_version_bits(7, 0),
        Some([0x5412, 0x07c94])
    );
    assert_eq!(remote_qr_format_and_version_bits(1, 0), Some([0x5412, 0]));
    assert_eq!(remote_qr_format_and_version_bits(13, 0), None);

    // 82-88. Guards, keep-awake, rolling rotation (Bug Fixes #24 & #25)
    assert_eq!(remote_dpop_jti_decision(false, 0, 16), 0);
    assert_eq!(remote_dpop_jti_decision(true, 0, 16), 1);
    assert_eq!(remote_dpop_jti_decision(false, 16, 16), 2);
    assert!(remote_dpop_jti_is_expired(10, 200));
    assert!(!remote_dpop_jti_is_expired(20, 200));
    assert_eq!(remote_sse_can_acquire(15, 3), 0);
    assert_eq!(remote_sse_can_acquire(16, 0), 1);
    assert_eq!(remote_sse_can_acquire(4, 4), 2);
    assert!(remote_keep_awake_wants_awake(0, 2, 1));
    assert!(!remote_keep_awake_wants_awake(2, 2, 1));

    assert_eq!(
        remote_session_verify_token_step(
            true, false, false, 1, 1, 0, 0, true, 1000, 5000, 9000, 2, false, 0, false, 0
        ),
        (3, [9000, 31_000])
    );
    // Bug Fix #24: host_epoch == 0 rejected!
    assert_eq!(
        remote_session_verify_token_step(
            true, false, false, 0, 0, 0, 0, true, 1000, 5000, 9000, 1, false, 0, false, 0
        )
        .0,
        0
    );
    // Bug Fix #25: staging hash equal to prev_token_hash or pending_token_hash rejected!
    assert_eq!(
        remote_session_stage_pending_step(
            true, false, false, 1, 1, true, 10_000, 50_000, 90_000, true, false, true, false,
            false, 0
        ),
        3
    );
    assert_eq!(
        remote_session_stage_pending_step(
            true, false, false, 1, 1, true, 10_000, 50_000, 90_000, true, false, false, true,
            false, 0
        ),
        3
    );
    assert_eq!(
        remote_refresh_rotate_step(true, false, true, 1, 1, true, 1000, 5000, 9000).0,
        2
    );

    // 89-94. Transport IP, port combine, bind error
    assert!(remote_is_tailscale_ipv4(100, 64, 0, 1));
    assert!(!remote_is_tailscale_ipv4(100, 63, 0, 1));
    assert!(remote_is_tailscale_ipv6(0xfd7a, 0x115c, 0xa1e0));
    assert!(!remote_is_tailscale_ipv6(0xfd7a, 0x115c, 0x0000));
    assert_eq!(remote_validate_lan_bind_ipv4(0, 0, 0, 0, true), 1);
    assert_eq!(remote_validate_lan_bind_ipv4(192, 168, 1, 10, false), 0);
    assert_eq!(
        remote_validate_lan_bind_ipv6(0xfd00, 0, 0, 0, 0, 0, 0, 1, false),
        0
    );
    assert_eq!(
        remote_combine_origin_and_port(b"https://mac.ts.net", 43443),
        (1, 43443)
    );
    assert_eq!(
        remote_combine_origin_and_port(b"https://mac.ts.net:43443", 8443).0,
        3
    );
    assert_eq!(remote_classify_bind_error(b"Address already in use"), 0);
    assert_eq!(remote_classify_bind_error(b"Permission denied"), 1);
    assert_eq!(
        remote_classify_bind_error(b"Cannot assign requested address"),
        2
    );
    assert_eq!(remote_classify_bind_error(b"unexpected failure"), 3);

    // 95. X.509 DER SPKI extractor (Bug Fix #26 + P2-7: strict RFC 5280 TBS tags, SPKI > 2, sigAlg + sigVal)
    let valid_der: [u8; 25] = [
        48, 22, 48, 15, 2, 1, 1, 48, 0, 48, 0, 48, 0, 48, 0, 48, 2, 5, 0, 48, 0, 3, 1, 0, 0,
    ];
    assert_eq!(remote_extract_x509_spki_span(&valid_der[..24]), (0, [15, 4]));
    assert_eq!(remote_extract_x509_spki_span(&valid_der).0, 3); // trailing byte after outer SEQUENCE rejected!
    let bad_der: [u8; 25] = [
        48, 129, 22, 48, 15, 2, 1, 1, 48, 0, 48, 0, 48, 0, 48, 0, 48, 2, 5, 0, 48, 0, 3, 1, 0,
    ];
    assert_eq!(remote_extract_x509_spki_span(&bad_der).0, 1); // non-minimal DER len rejected!
    // P2-7 regressions: missing sigAlg/sigVal, wrong serial tag, empty SPKI, trailing byte inside outer SEQUENCE
    let no_sig_der: [u8; 19] = [
        48, 17, 48, 15, 2, 1, 1, 48, 0, 48, 0, 48, 0, 48, 0, 48, 2, 5, 0,
    ];
    assert_eq!(remote_extract_x509_spki_span(&no_sig_der).0, 1);
    let bad_serial_der: [u8; 24] = [
        48, 22, 48, 15, 48, 1, 1, 48, 0, 48, 0, 48, 0, 48, 0, 48, 2, 5, 0, 48, 0, 3, 1, 0,
    ];
    assert_eq!(remote_extract_x509_spki_span(&bad_serial_der).0, 2);
    let empty_spki_der: [u8; 22] = [
        48, 20, 48, 13, 2, 1, 1, 48, 0, 48, 0, 48, 0, 48, 0, 48, 0, 48, 0, 3, 1, 0,
    ];
    assert_eq!(remote_extract_x509_spki_span(&empty_spki_der).0, 2);
    let inner_trail_der: [u8; 25] = [
        48, 23, 48, 15, 2, 1, 1, 48, 0, 48, 0, 48, 0, 48, 0, 48, 2, 5, 0, 48, 0, 3, 1, 0, 5,
    ];
    assert_eq!(remote_extract_x509_spki_span(&inner_trail_der).0, 3);

    // 96-99. PEM (Bug Fix #27 + P2-5), LocalAPI HTTP (Bug Fix #28 + P2-6), Chunked (Bug Fix #29 + P2-8), NetWatch
    let good_pem = b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n";
    assert_eq!(remote_validate_combined_pem(good_pem), (0, [1, 1]));
    let padded_pem = b"-----BEGIN CERTIFICATE-----\nAA==\n-----END CERTIFICATE-----\n-----BEGIN EC PRIVATE KEY-----\nAAA=\n-----END EC PRIVATE KEY-----\n";
    assert_eq!(remote_validate_combined_pem(padded_pem), (0, [1, 1]));
    let mismatch_pem = b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END PRIVATE KEY-----\n";
    assert_eq!(remote_validate_combined_pem(mismatch_pem).0, 2);
    let unterm_pem = b"-----BEGIN CERTIFICATE-----\nAAAA\n";
    assert_eq!(remote_validate_combined_pem(unterm_pem).0, 4);
    // P2-5 regressions: label start/end, double space, non-CERTIFICATE label, bad base64 body/padding
    for bad_pem in [
        &b"-----BEGIN -CERTIFICATE-----\nAAAA\n-----END -CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n"[..],
        b"-----BEGIN CERTIFICATE -----\nAAAA\n-----END CERTIFICATE -----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n",
        b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE  KEY-----\nBBBB\n-----END PRIVATE  KEY-----\n",
        b"-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n",
        b"-----BEGIN CERTIFICATE-----\nAA!A\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n",
        b"-----BEGIN CERTIFICATE-----\nAA=A\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n",
        b"-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n",
    ] {
        assert_ne!(remote_validate_combined_pem(bad_pem).0, 0, "bad_pem={bad_pem:?}");
    }

    assert_eq!(
        remote_parse_localapi_http_head(
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
        ),
        (0, [47, 1])
    );
    assert_eq!(
        remote_parse_localapi_http_head(
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip, chunked\r\n\r\n0\r\n\r\n"
        ),
        (0, [53, 1])
    );
    // Bug Fix #28: fake 200 in 500 reason phrase rejected; "not-chunked" is NOT chunked!
    assert_eq!(
        remote_parse_localapi_http_head(b"HTTP/1.1 500 Internal 200 Error\r\n\r\n").0,
        3
    );
    assert_eq!(
        remote_parse_localapi_http_head(
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: not-chunked\r\n\r\nbody"
        ),
        (0, [51, 0])
    );
    // P2-6 regressions: bare LF/CR, colonless line, OWS around field-name, non-final `chunked, gzip`, duplicate TE after chunked
    for bad_head in [
        &b"HTTP/1.1 200 OK\nTransfer-Encoding: chunked\r\n\r\n"[..],
        b"HTTP/1.1 200 OK\r\nX-A: 1\nX-B: 2\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nNoColonHeaderLine\r\n\r\n",
        b"HTTP/1.1 200 OK\r\n Transfer-Encoding: chunked\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding : chunked\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked, gzip\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nTransfer-Encoding: gzip\r\n\r\n",
    ] {
        assert_eq!(
            remote_parse_localapi_http_head(bad_head).0,
            2,
            "bad_head={bad_head:?}"
        );
    }

    assert_eq!(
        remote_validate_chunked_body(b"4\r\nWiki\r\n5\r\npedia\r\n0\r\n\r\n"),
        (0, 9)
    );
    assert_eq!(
        remote_validate_chunked_body(b"5;ext=1\r\nhello\r\n0\r\n\r\n"),
        (0, 5)
    );
    // Bug Fix #29 + P2-8: overflow hex, `+5`, bare OWS without `;`, bare `;`, missing final CRLF, garbage trailer all rejected!
    assert_eq!(
        remote_validate_chunked_body(b"ffffffffffffffff\r\nxx\r\n0\r\n\r\n").0,
        3
    );
    assert_eq!(remote_validate_chunked_body(b"+5\r\nhello\r\n0\r\n\r\n").0, 2);
    assert_eq!(remote_validate_chunked_body(b"5 \r\nhello\r\n0\r\n\r\n").0, 2);
    assert_eq!(remote_validate_chunked_body(b"5;\r\nhello\r\n0\r\n\r\n").0, 2);
    assert_eq!(remote_validate_chunked_body(b"5; \r\nhello\r\n0\r\n\r\n").0, 2);
    assert_eq!(remote_validate_chunked_body(b"0\r\n").0, 4);
    assert_eq!(remote_validate_chunked_body(b"0\r\nGARBAGE").0, 4);

    assert_eq!(
        remote_detect_network_change(true, b"HomeWiFi", true, b"CafeWiFi", false, false, true),
        1
    );
    assert_eq!(
        remote_detect_network_change(true, b"HomeWiFi", true, b"HomeWiFi", false, false, false),
        2
    );
    assert_eq!(
        remote_detect_network_change(true, b"HomeWiFi", true, b"HomeWiFi", false, false, true),
        0
    );

    // ═════════════════════════════════════════════════════════════════════════════════
    // ADVERSARIAL REVIEW REGRESSIONS (P1-1, P1-2, P1-3, P2-8)
    // ═════════════════════════════════════════════════════════════════════════════════

    // P1-1: `remote_check_public_auth_post_csrf` scans full slice & rejects non-ASCII / ctrl
    for bad_hdr in [&b"\xff"[..], b"\xc2\xa0", b"a\x00b", b"\r\na", b"ok\xff", b"   "] {
        assert!(
            !remote_check_public_auth_post_csrf(
                false,
                false,
                b"",
                b"/v1/remote/pair/requests/id/redeem",
                true,
                bad_hdr,
                false,
                b""
            ),
            "pairing_secret={bad_hdr:?}"
        );
        assert!(
            !remote_check_public_auth_post_csrf(
                false,
                false,
                b"",
                b"/v1/remote/auth/refresh",
                false,
                b"",
                true,
                bad_hdr
            ),
            "dpop={bad_hdr:?}"
        );
    }
    assert!(remote_check_public_auth_post_csrf(
        false,
        false,
        b"",
        b"/v1/remote/pair/requests/id/redeem",
        true,
        b"  secret_tok_1  ",
        false,
        b""
    ));
    assert!(remote_check_public_auth_post_csrf(
        false,
        false,
        b"",
        b"/v1/remote/auth/refresh",
        false,
        b"",
        true,
        b"aa.bb.cc"
    ));

    // P1-2: strict RFC 5952 §4.2 & §5 canonical IPv6
    for good_v6 in [
        "https://[fd00::1]:43443",
        "https://[2001:db8::1]:43443",
        "https://[fd00:0:0:1::1]:43443",
        "https://[::ffff:192.168.1.1]:43443",
        "https://[1:2:3:4:5:6:7:8]:43443",
        "https://[1:0:2:0:3:0:4:5]:43443",
    ] {
        assert_eq!(
            remote_validate_canonical_origin(good_v6.as_bytes()),
            (0, 43443),
            "should accept canonical RFC 5952 {good_v6}"
        );
    }
    for bad_v6 in [
        "https://[2001:db8:0:0:0:0:0:1]:43443",
        "https://[fd00:0:0:0:1::1]:43443",
        "https://[2001:db8:0:0:1::1]:43443",
        "https://[1:2:3:4:5:6:7::]:43443",
        "https://[1::2:3:4:5:6:7]:43443",
        "https://[fd00::0:1]:43443",
        "https://[::ffff:c0a8:101]:43443",
        "https://[0:0:0:0:0:ffff:192.168.1.1]:43443",
        "https://[2001:db8::192.168.1.1]:43443",
        "https://[::192.168.1.1]:43443",
        "https://[::7f00:1]:43443",
    ] {
        assert_eq!(
            remote_validate_canonical_origin(bad_v6.as_bytes()).0,
            3,
            "should reject non-canonical/forbidden {bad_v6}"
        );
    }

    // P1-3: non-ASCII / invalid UTF-8 / Unicode ctrl/ws & empty cookie name across 6 validators
    assert_eq!(
        remote_extract_cookie_span(b"=junk; __Host-aq-remote=ok", 1, false, 0).0,
        4
    );
    assert_eq!(
        remote_extract_cookie_span(b"a=\xff; __Host-aq-remote=ok", 1, false, 0).0,
        4
    );
    assert_eq!(
        remote_extract_cookie_span(b"__Host-aq-remote=ok\x7f", 1, false, 0).0,
        4
    );
    assert_eq!(
        remote_extract_cookie_span(b"__Host-aq-remote=a\"b", 1, false, 0).0,
        4
    );
    assert_eq!(
        remote_validate_transport_header_policy(
            false, false, false, false, false, true, b"DPoP \xff\xfe", true, false, true, host,
            false, b"", false, b"", true, orig, orig
        ),
        5
    );
    for bad_u8 in [&b"bad\xffx"[..], b"a\xc2\x85b", b"a\xc2\xa0b", b"a\xe2\x80\xaeb"] {
        let mut route = b"/v1/".to_vec();
        route.extend_from_slice(bad_u8);
        assert_eq!(sdk_validate_v1_route_path(&route).0, 2, "route={bad_u8:?}");
        assert_eq!(
            remote_validate_host_profile_header(bad_u8, valid_b64_32, 1, 1),
            1,
            "host_id={bad_u8:?}"
        );
        assert_eq!(
            remote_validate_route_advertisement(
                1,
                b"https://192.168.1.42:43443",
                true,
                valid_spki,
                true,
                bad_u8
            ),
            4,
            "bonjour={bad_u8:?}"
        );
        assert_eq!(
            remote_validate_dpop_claims(
                b"dpop+jwt", b"ES256", b"EC", b"P-256", 32, 32, 64, b"POST", b"POST", 1000, 1030,
                bad_u8
            ),
            6,
            "jti={bad_u8:?}"
        );
    }

    // P2-8: impossible unpadded base64url segment length `len % 4 == 1` in DPoP JWS
    assert_eq!(remote_validate_dpop_jwt_structure(b"a.b.c").0, 3);
    assert_eq!(remote_validate_dpop_jwt_structure(b"aaaaa.bb.cc").0, 3);
    assert_eq!(remote_validate_dpop_jwt_structure(b"aa.bb.cc").0, 0);
}

#[test]
fn batch23_voice_budget_conductor_policy_control_redaction_abi_v26() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), 29);

    // 1. voice_budget_clock_rollback_ok
    assert!(voice_budget_clock_rollback_ok(100_000, 100_000));
    assert!(voice_budget_clock_rollback_ok(160_000, 100_000));
    assert!(!voice_budget_clock_rollback_ok(160_001, 100_000));
    assert!(voice_budget_clock_rollback_ok(u64::MAX, u64::MAX));
    assert!(voice_budget_clock_rollback_ok(u64::MAX, u64::MAX - 50_000));

    // 2. Bug Fix #1: exact micro-USD cent ceiling without f64 drift ((0.06 * 100.0).ceil())
    assert_eq!(voice_budget_ceil_cent_micros(0), 0);
    assert_eq!(voice_budget_ceil_cent_micros(1), 10_000);
    assert_eq!(voice_budget_ceil_cent_micros(60_000), 60_000);
    assert_eq!(voice_budget_ceil_cent_micros(60_001), 70_000);
    assert_eq!(voice_budget_ceil_cent_micros(u64::MAX), u64::MAX);

    // 3. Bug Fix #2: voice_budget_admit_check (exact u64, zero-rate InvalidArgs, overflow-safe)
    assert_eq!(
        voice_budget_admit_check(true, 0, 4, 0, 0, 999_999, 0, 10, 0, false),
        (0, [0, 0])
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 0, 0, 0, 50_000, 10_000, 0, 100_000, false),
        (0, [10_000, 0])
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 0, 0, 0, 95_000, 0, 0, 100_000, false).0,
        1
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 3, 0, 0, 0, 0, 0, 1_000_000, false).0,
        2
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 0, 0, 0, 0, 0, 1, 1_000_000, false).0,
        3
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 1, 0, 0, 0, 0, 0, 1_000_000, false).0,
        4
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 2, 100_000, 0, 0, 0, 0, 1_000_000, false).0,
        4
    );
    assert_eq!(
        voice_budget_admit_check(false, 1, 3, 0, 0, 0, 0, 0, 1_000_000, false),
        (0, [0, 1])
    );
    assert_eq!(
        voice_budget_admit_check(false, 0, 0, 0, 0, u64::MAX, 1, 0, u64::MAX, false).0,
        1
    );

    // 4. Bug Fix #3: voice_budget_mid_call_check (clock rollback, midnight, conservative growth, zero-rate reject)
    assert_eq!(
        voice_budget_mid_call_check(
            false, 0, 0, 0, 0, 10_000, 10_000, 0, 0, 500_000, 1_000, 1, false, false, 0, 100_000,
            200_000
        )
        .0,
        3
    );
    assert_eq!(
        voice_budget_mid_call_check(
            false, 0, 0, 0, 0, 10_000, 10_000, 0, 0, 500_000, 1_000, 1, false, false, 1, 200_000,
            100_000
        )
        .0,
        1
    );
    assert_eq!(
        voice_budget_mid_call_check(
            false, 0, 0, 0, 0, 10_000, 10_000, 0, 0, 500_000, 1_000, 1, true, false, 0, 200_000,
            100_000
        )
        .0,
        2
    );
    assert_eq!(
        voice_budget_mid_call_check(
            false, 0, 2, 100_000, 80_000, 50_000, 100_000, 100_000, 0, 500_000, 90_000, 3, false,
            false, 0, 200_000, 100_000
        ),
        (0, [240_000, 340_000, 200_000])
    );
    assert_eq!(
        voice_budget_mid_call_check(
            false, 0, 2, 0, 80_000, 0, 10_000, 0, 0, 500_000, 1_000, 1, false, false, 0, 200_000,
            100_000
        )
        .0,
        4
    );

    // 5. Bug Fix #4: voice_budget_usage_ingest_step (atomic, mode lock, missing cost preserved, Exact requires cost)
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, false, 0, false, 0, 0, 0, 0, 0, 0, 0, 1, 0, false, 0, true, 15_000, 100, 50, 1,
            2, 3
        ),
        (0, [100, 50, 1, 2, 3, 15_000, 0])
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 5, 0, false, 0, true, 15_000, 100,
            50, 0, 0, 0
        )
        .0,
        1
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 4, 0, false, 0, true, 15_000, 100,
            50, 0, 0, 0
        )
        .0,
        2
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 6, 0, true, 0, true, 0, 100, 50, 0,
            0, 0
        )
        .0,
        3
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 6, 1, false, 0, true, 1_000, 10, 5,
            0, 0, 0
        )
        .0,
        4
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 6, 0, false, 2, false, 0, 120, 60, 0,
            0, 0
        ),
        (0, [120, 60, 0, 0, 0, 15_000, 3])
    );
    // P2-5: malformed reports fail with InvalidArgs (7) BEFORE duplicate/stale sequence checks
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 5, 0, false, 0, false, 0, 120, 60, 0,
            0, 0
        )
        .0,
        7
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 4, 0, true, 0, true, 1, 120, 60, 0,
            0, 0
        )
        .0,
        7
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 0, 100, 50, 0, 0, 0, 15_000, 6, 0, false, 0, true, 14_999, 120,
            60, 0, 0, 0
        )
        .0,
        5
    );
    assert_eq!(
        voice_budget_usage_ingest_step(
            false, true, 5, true, 1, u64::MAX - 5, 0, 0, 0, 0, 0, 6, 1, false, 0, true, 100, 10, 0,
            0, 0, 0
        )
        .0,
        6
    );

    // 6-10. standalone pricing, i64 clamp, budget mode, idle sleep, override active
    assert_eq!(
        voice_budget_standalone_pricing_plan(true, false, false, false, 0, 500, 400),
        (0, [1, 0, 0, 500])
    );
    assert_eq!(
        voice_budget_standalone_pricing_plan(false, false, false, false, 0, 500, 700),
        (1, [0, 0, 1, 700])
    );
    assert_eq!(
        voice_budget_standalone_pricing_plan(false, true, false, false, 25_000, 500, 900),
        (0, [1, 25_000, 0, 900])
    );
    assert_eq!(voice_budget_clamp_i64_token(42), 42);
    assert_eq!(voice_budget_clamp_i64_token(u64::MAX), i64::MAX);
    assert_eq!(voice_budget_parse_mode(b"soft_unpriced"), 1);
    assert_eq!(voice_budget_parse_mode(b"strict_cap"), 0);
    assert_eq!(voice_budget_parse_mode(b"SOFT_UNPRICED"), 0);
    assert_eq!(voice_settings_idle_sleep_ms(0), 15_000);
    assert_eq!(voice_settings_idle_sleep_ms(120), 120_000);
    assert_eq!(voice_settings_idle_sleep_ms(999_999), 600_000);
    assert!(voice_settings_override_active(b"2026-04-12", b"2026-04-12"));
    assert!(!voice_settings_override_active(b"2026-02-29", b"2026-02-29"));
    assert!(voice_settings_override_active(b"2024-02-29", b"2024-02-29"));
    assert!(!voice_settings_override_active(b"2026-04-12", b"2026-04-13"));

    // 11-22. conductor scope, provenance, refusal, Bug Fixes #5..#9
    assert!(voice_conductor_scope_is_active(true, true, false, false));
    assert!(!voice_conductor_scope_is_active(true, true, true, false));
    assert!(voice_conductor_project_accessible(true, false, false, false));
    assert!(!voice_conductor_project_accessible(true, true, false, false));
    assert!(!voice_conductor_project_accessible(true, false, false, true));
    assert!(voice_conductor_provenance_ok(0, false));
    assert!(voice_conductor_provenance_ok(1, true));
    assert!(!voice_conductor_provenance_ok(1, false));
    assert!(!voice_conductor_provenance_ok(2, true));
    assert_eq!(voice_conductor_safe_refusal_code(true, true, false, true, 0), 0);
    assert_eq!(voice_conductor_safe_refusal_code(false, true, false, false, 0), 1);
    assert_eq!(voice_conductor_safe_refusal_code(true, true, false, false, 1), 2);
    assert_eq!(voice_conductor_safe_refusal_code(true, true, false, false, 2), 3);
    // Bug Fix #5: local <-> remote flip bumps epoch even with equal empty project sets
    assert!(voice_conductor_scope_auth_changed(
        true, true, false, false, false, true, true, false, false, true, true, true
    ));
    assert!(!voice_conductor_scope_auth_changed(
        true, true, false, false, false, true, true, false, false, false, true, true
    ));
    assert_eq!(voice_conductor_recheck_flush_action(0, true, 0, true), 0);
    assert_eq!(voice_conductor_recheck_flush_action(3, true, 1, false), 1);
    assert_eq!(voice_conductor_recheck_flush_action(5, true, 0, true), 255);
    assert!(voice_conductor_is_quiet(false, false, false, true, 1_000, 1_000));
    assert!(!voice_conductor_is_quiet(false, false, false, true, 1_001, 1_000));
    // Bug Fix #6 & #7: PCM16 alignment + overflow-safe trim
    assert_eq!(voice_conductor_speech_slice_plan(101, 40), Some([60, 100]));
    assert_eq!(voice_conductor_speech_slice_plan(1, 40), None);
    assert_eq!(voice_conductor_trim_cut_bytes(105, 100, 50), 6);
    assert_eq!(voice_conductor_trim_cut_bytes(usize::MAX, 0, 100), 100);
    assert_eq!(voice_conductor_reconnect_backoff_ms(0), 0);
    assert_eq!(voice_conductor_reconnect_backoff_ms(3), 5_000);
    assert_eq!(voice_conductor_reconnect_backoff_ms(50), 30_000);
    // Bug Fix #8: unified scope stop checks consent & redaction
    assert_eq!(
        voice_conductor_scope_change_stop_reason(false, true, false, false, false, true, 1, 1, true, true),
        2
    );
    assert_eq!(
        voice_conductor_scope_change_stop_reason(false, true, true, false, true, true, 1, 1, true, true),
        5
    );
    assert_eq!(
        voice_conductor_scope_change_stop_reason(false, true, true, false, false, true, 1, 2, true, true),
        3
    );
    // Bug Fix #9: tick V10 mandatory drain at deadline even while AwaitingResponse
    assert_eq!(
        voice_conductor_tick_decision(
            false, 2, 1, 0, 1_000, 600_000, 60_000, false, true, 50_000, false, false, false, true,
            5_000, false, true, 1_000, 30_000, false, 0, 5_000
        )
        .0,
        2
    );
    assert_eq!(
        voice_conductor_tick_decision(
            false, 0, 1, 0, 0, 600_000, 60_000, false, false, 0, false, false, false, false, 0,
            false, true, 0, 30_000, true, 5_000, 5_000
        )
        .0,
        5
    );

    // 23-32. policy, tools, confirm (Bug Fixes #10..#12)
    assert_eq!(voice_policy_error_http_status(0), 403);
    assert_eq!(voice_policy_error_http_status(1), 409);
    assert_eq!(voice_policy_error_http_status(2), 400);
    assert_eq!(voice_policy_error_http_status(3), 503);
    assert_eq!(voice_policy_error_http_status(4), 0);
    // Bug Fix #10: strict UTF-8 / bidi / BOM / @here / ; / length checks
    assert_eq!(voice_policy_validate_message_target(b"coder-1", true, false), 0);
    assert_eq!(voice_policy_validate_message_target(b"coder-1", true, true), 1);
    assert_eq!(voice_policy_validate_message_target(b"coder-1", false, false), 2);
    assert_eq!(voice_policy_validate_message_target(b"@here", true, false), 4);
    assert_eq!(voice_policy_validate_message_target(b"here", true, false), 4);
    assert_eq!(voice_policy_validate_message_target(b"a;b", true, false), 4);
    assert_eq!(voice_policy_validate_message_target(b"a\xe2\x80\xaeb", true, false), 3);
    assert_eq!(voice_policy_validate_message_target(b"\xef\xbb\xbfcoder", true, false), 3);
    assert_eq!(voice_policy_validate_message_target(b"bad\xff", true, false), 3);
    assert_eq!(voice_tools_parse_name(b"voice_app_overview"), 0);
    assert_eq!(voice_tools_parse_name(b"voice_open_view"), 8);
    assert_eq!(voice_tools_parse_name(b"unknown"), 255);
    assert!(voice_tools_is_allowed(b"voice_list_agents", 1, true));
    assert!(!voice_tools_is_allowed(b"voice_open_view", 0, true));
    // Bug Fix #11: exact canonical lowercase snake_case only
    assert_eq!(voice_tools_classify_delegated(b"projects_list"), 0);
    assert_eq!(voice_tools_classify_delegated(b"backlog_list"), 1);
    assert_eq!(voice_tools_classify_delegated(b"memory_get"), 2);
    assert_eq!(voice_tools_classify_delegated(b"memory_save"), 3);
    assert_eq!(voice_tools_classify_delegated(b" PROJECTS_LIST "), 255);
    assert_eq!(voice_tools_classify_delegated(b"Projects_List"), 255);
    assert_eq!(voice_policy_check_delegated_tool(true, 1, b"memory_get", false, false), 1);
    assert_eq!(voice_policy_check_delegated_tool(false, 1, b"memory_get", false, false), 0);
    assert_eq!(voice_policy_check_delegated_tool(false, 1, b"memory_save", false, false), 4);
    assert_eq!(voice_policy_check_delegated_tool(false, 2, b"backlog_list", false, false), 5);
    assert_eq!(
        voice_policy_guard_authorize_tool(true, false, false, true, b"backlog_list", true, true),
        0
    );
    assert_eq!(
        voice_policy_guard_authorize_tool(true, true, true, true, b"backlog_list", true, true),
        2
    );
    assert_eq!(
        voice_policy_guard_authorize_tool(true, false, false, true, b"backlog_list", false, false),
        4
    );
    assert_eq!(
        voice_confirm_check_answerable(false, 0, false, true, true, 5, 1, 2_000, 1_000),
        1
    );
    assert_eq!(
        voice_confirm_check_answerable(true, 0, false, true, true, 3, 2, 2_000, 1_000),
        0
    );
    // Bug Fix #12: draft_proposed_turn_seq == u64::MAX does NOT overflow/wrap, AND override hash mismatch fails closed
    assert_eq!(
        voice_confirm_spoken_step(
            0, true, true, true, true, 1, 1, true, 1, 1, true, 5_000, 4_000, true, u64::MAX,
            u64::MAX, false, true
        ),
        10
    );
    assert_eq!(
        voice_confirm_spoken_step(
            0, true, true, true, true, 1, 1, true, 1, 1, true, 5_000, 4_000, true, 10, 11, true,
            false
        ),
        11
    );
    assert_eq!(
        voice_confirm_spoken_step(
            0, true, true, true, true, 1, 1, true, 1, 1, true, 5_000, 4_000, true, 10, 11, true,
            true
        ),
        0
    );
    assert_eq!(
        voice_confirm_ui_step(true, true, 0, false, true, true, true, 1, 1, true, 1, 1, true, 5_000, 4_000),
        0
    );
    assert_eq!(
        voice_confirm_ui_step(false, true, 0, false, true, true, true, 1, 1, true, 1, 1, true, 5_000, 4_000),
        1
    );

    // 33-48. control, review words (Bug Fix #13), redaction, notice prefix (Bug Fix #14), protocol, preflight, status, consent
    assert!(voice_control_is_window_action(b"voice_set_panel"));
    assert!(!voice_control_is_window_action(b"delete_all"));
    assert_eq!(voice_control_is_allowed_open_place(b"app.answers", false), 1);
    assert_eq!(voice_control_is_allowed_open_place(b"app.answers", true), 0);
    assert_eq!(voice_control_is_allowed_open_place(b"project.backlog", true), 2);
    assert_eq!(voice_control_validate_outcome(0, 0, true, false, 6), (6, 1));
    assert_eq!(voice_control_validate_outcome(4, 0, true, false, 5), (5, 1));
    // Bug Fix #13: ALM U+061C, ZWSP..RLM U+200B..U+200F, BOM U+FEFF rejected
    assert!(voice_control_validate_review_words(b"Looks good\nShip it", 30));
    assert!(!voice_control_validate_review_words(b"a\xd8\x9cb", 30));
    assert!(!voice_control_validate_review_words(b"a\xe2\x80\x8bb", 30));
    assert!(!voice_control_validate_review_words(b"a\xe2\x80\x8fb", 30));
    assert!(!voice_control_validate_review_words(b"\xef\xbb\xbfok", 30));
    assert!(voice_control_change_allowed(0, true, false, false));
    assert!(!voice_control_change_allowed(2, true, false, false));
    assert_eq!(voice_control_desk_expired_status(true, 0, false, 100), 1);
    assert_eq!(voice_control_desk_expired_status(true, 50, true, 100), 2);
    // P1-1: Unicode White_Space trimmed on both ends (NBSP \u{00A0}, Ideographic Space \u{3000})
    assert!(voice_redaction_is_always_sensitive_key(b"  Authorization "));
    assert!(voice_redaction_is_always_sensitive_key(b"\xc2\xa0authorization"));
    assert!(voice_redaction_is_always_sensitive_key(b"api_key\xe3\x80\x80"));
    assert!(!voice_redaction_is_always_sensitive_key(b"content-type"));
    assert!(voice_redaction_number_looks_sensitive(b"1234-5678-9012-34"));
    assert!(!voice_redaction_number_looks_sensitive(b"1234-5678-9012-3"));
    assert_eq!(voice_redaction_utf8_truncate_len("aéb".as_bytes(), 2), 1);
    assert_eq!(voice_redaction_char_truncate_len("aéb".as_bytes(), 2), 3);
    // Bug Fix #14: exact <= max_chars including "..." (800 -> 797 + 3 = 800, not 803)
    assert_eq!(voice_relay_notice_prefix_len(b"abcdef", 5), (2, 1));
    assert_eq!(voice_relay_notice_prefix_len(b"abcde", 5), (5, 0));
    let long_notice = vec![b'x'; 900];
    assert_eq!(voice_relay_notice_prefix_len(&long_notice, 800), (797, 1));
    assert_eq!(voice_protocol_parse_client_msg_kind(b"readiness_ack"), 0);
    assert_eq!(voice_protocol_parse_client_msg_kind(b"ping"), 9);
    assert_eq!(voice_protocol_parse_client_msg_kind(b"bogus"), 255);
    assert_eq!(voice_preflight_validate_negotiated(true, true, true, true, 0, 0), 0);
    assert_eq!(voice_preflight_validate_negotiated(true, false, true, true, 0, 0), 2);
    assert_eq!(voice_status_compute_readiness(true, true, false, 0, true, true), 5);
    assert_eq!(voice_status_compute_readiness(true, true, true, 0, true, true), 0);
    assert_eq!(voice_status_compute_readiness(true, true, false, 1, true, true), 2);
    assert_eq!(voice_relay_status_outcome_tag(true, true, b"opened", false), 1);
    assert_eq!(voice_relay_status_outcome_tag(true, false, b"", true), 7);
    assert_eq!(voice_consent_categories_mask(false, false, false, false, false), 1);
    assert_eq!(voice_consent_categories_mask(true, true, true, true, true), 31);
}

#[test]
fn batch23_runtime_types_quotas_env_access_parsers_process_orphan_custody_abi_v26() {
    use aq_kova_bridge::*;

    // 49-56. outcome, takes_model (Bug Fix #15), base_name, did_not_find (Bug Fix #16), did_not_cut (Bug Fix #17), cut, stream, killed
    assert!(runtime_outcome_closure_confirmed(true, true));
    assert!(!runtime_outcome_closure_confirmed(false, true));
    // Bug Fix #15: reject bare "claude-", controls, whitespace, invalid UTF-8
    assert!(runtime_provider_takes_model(b"claude", b"claude-sonnet-4", false));
    assert!(!runtime_provider_takes_model(b"claude", b"claude-", false));
    assert!(!runtime_provider_takes_model(b"claude", b"claude-a\nb", false));
    assert!(!runtime_provider_takes_model(b"claude", b"claude-\xff", false));
    assert!(runtime_provider_takes_model(b"codex", b"default[1m]", false));
    assert_eq!(runtime_model_base_name_len(b"gpt-5[high]"), 5);
    assert_eq!(runtime_model_base_name_len(b"[bad]"), 0);
    // Bug Fix #16 & #17: empty session_id / place rejected; case-insensitive place match
    assert!(!runtime_did_not_find_session(1, b"", 2, b"file not found"));
    assert!(runtime_did_not_find_session(1, b"sess-42", 2, b"Session sess-42 not found"));
    assert!(!runtime_did_not_cut(3, b"", 2, b"message not found"));
    assert!(runtime_did_not_cut(3, b"MSG-9", 2, b"Target msg-9 was not found"));
    assert!(runtime_cut_validate_new_session_id(b"sess-2", true, b"sess-1"));
    assert!(!runtime_cut_validate_new_session_id(b"sess-1", true, b"sess-1"));
    assert_eq!(runtime_stream_turn_end_classify(true, true, true, true, true, 0), 1);
    assert_eq!(runtime_stream_turn_end_classify(false, false, false, true, true, 0), 0);
    assert_eq!(runtime_stream_turn_end_classify(false, false, false, false, false, 0), 6);
    assert!(runtime_process_was_killed(false, 0));
    assert!(runtime_process_was_killed(true, 137));
    assert!(!runtime_process_was_killed(true, 1));

    // 57-68. quota refusals, RFC3339, u64/decimal ms (Bug Fix #18), window minutes (Bug Fix #19), codex & agy (Bug Fix #20-21)
    assert!(runtime_quota_is_codex_refusal_code(b"usage_limit_reached", b"", b""));
    assert!(!runtime_quota_is_codex_refusal_code(b"prose", b"", b""));
    assert!(runtime_quota_is_http_refusal(429, b"insufficient_quota", false, 0));
    assert!(runtime_quota_is_http_refusal(429, b"rate_limit_exceeded", true, 60));
    assert!(!runtime_quota_is_http_refusal(429, b"rate_limit_exceeded", true, 0));
    assert_eq!(runtime_quota_parse_rfc3339_ms(b"1970-01-01T00:00:01.250Z"), Some(1_250));
    assert_eq!(runtime_quota_parse_rfc3339_ms(b"1970-01-01T01:00:00+01:00"), Some(0));
    assert_eq!(runtime_quota_parse_rfc3339_ms(b"2026-02-29T00:00:00Z"), None);
    assert_eq!(runtime_quota_parse_reset_u64_ms(1_700_000_000), 1_700_000_000_000);
    assert_eq!(runtime_quota_parse_reset_u64_ms(1_700_000_000_123), 1_700_000_000_123);
    // Bug Fix #18: exact decimal ms parser rejects huge values (> 2^53-1) instead of saturating to u64::MAX
    assert_eq!(runtime_quota_parse_reset_decimal_ms(b"1766707200.5"), Some(1_766_707_200_500));
    assert_eq!(runtime_quota_parse_reset_decimal_ms(b"1766707200123.6"), Some(1_766_707_200_124));
    assert_eq!(runtime_quota_parse_reset_decimal_ms(b"99999999999999999999"), None);
    assert_eq!(runtime_quota_parse_reset_decimal_ms(b"-5.0"), None);
    // Bug Fix #19: overflowing numeric prefix rejected instead of silent fallback to 1 hour
    assert_eq!(runtime_quota_window_minutes(b"5h"), Some(300));
    assert_eq!(runtime_quota_window_minutes(b"five_hour"), Some(300));
    assert_eq!(runtime_quota_window_minutes(b"Weekly Limit"), Some(10_080));
    assert_eq!(runtime_quota_window_minutes(b"999999999999999999999999 hours"), None);
    assert_eq!(runtime_quota_codex_normalize_window_minutes(299, 300), 300);
    assert_eq!(runtime_quota_codex_normalize_window_minutes(0, 10_080), 10_080);
    // P2-6: Unicode whitespace trimming & collapsing in Codex depletion classifiers
    assert!(runtime_quota_codex_is_depleted_code(b" credits_depleted "));
    assert!(runtime_quota_codex_is_depleted_code(b"\xc2\xa0credits_depleted\xe3\x80\x80"));
    assert!(!runtime_quota_codex_is_depleted_code(b"rate_limit"));
    assert!(runtime_quota_codex_is_positive_depletion_msg(b"You have run out of credits!"));
    assert!(!runtime_quota_codex_is_positive_depletion_msg(b"Did I run out of credits?"));
    assert!(!runtime_quota_codex_is_positive_depletion_msg(b"You are not out of credits"));
    assert!(!runtime_quota_codex_is_positive_depletion_msg(
        "You are not\u{00A0}out of credits".as_bytes()
    ));
    assert!(!runtime_quota_codex_is_positive_depletion_msg("\u{00A0}\u{3000}".as_bytes()));
    assert!(runtime_quota_codex_in_file_supersedes(true, 100, 5, true, 200, 1));
    assert!(!runtime_quota_codex_in_file_supersedes(true, 200, 1, true, 100, 5));
    // Bug Fix #20: unsorted dated lines still pick true nearest following dated line
    assert_eq!(
        runtime_quota_codex_bracket_undated_ts(7, &[50, 10, 3], &[9_000, 2_000, 1_000], 500),
        2_000
    );
    // Clamping parity with AQ quotas_v4.rs + fail-closed -1.0 on NaN/Inf
    assert_eq!(runtime_quota_agy_used_percent(0.25), 75.0);
    assert_eq!(runtime_quota_agy_used_percent(-0.1), 100.0);
    assert_eq!(runtime_quota_agy_used_percent(1.25), 0.0);
    assert_eq!(runtime_quota_agy_used_percent(f64::NAN), -1.0);
    assert_eq!(runtime_quota_agy_used_percent(f64::INFINITY), -1.0);

    // 69-81. env allowlists, POSIX var name (Bug Fix #22), access, codex sandbox, skills & slug (Bug Fix #23)
    assert!(runtime_env_is_scrubbed_child_var(b"AQ_SECRET"));
    assert!(runtime_env_is_scrubbed_child_var(b"CLAUDECODE"));
    assert!(!runtime_env_is_scrubbed_child_var(b"PATH"));
    assert!(runtime_env_is_limited_claude_auth(b"ANTHROPIC_API_KEY"));
    assert!(!runtime_env_is_limited_claude_auth(b"OPENAI_API_KEY"));
    assert!(runtime_env_is_limited_claude_host(b"SSL_CERT_FILE"));
    assert!(!runtime_env_is_limited_claude_host(b"GITHUB_TOKEN"));
    assert!(runtime_env_is_limited_codex_auth(b"OPENAI_API_KEY"));
    // Bug Fix #22: strict POSIX env var name prevents sh -c command injection
    assert!(runtime_env_is_safe_posix_var_name(b"MY_TOKEN_1"));
    assert!(!runtime_env_is_safe_posix_var_name(b"1BAD"));
    assert!(!runtime_env_is_safe_posix_var_name(b"FOO;rm -rf /"));
    assert!(!runtime_env_is_safe_posix_var_name(b"FOO=$(id)"));
    assert!(runtime_access_is_writing_git_subcmd(b"commit"));
    assert!(!runtime_access_is_writing_git_subcmd(b"status"));
    assert_eq!(runtime_access_classify_shell_cmd(b"rm"), 1);
    assert_eq!(runtime_access_classify_shell_cmd(b"bash -c"), 2);
    assert_eq!(runtime_access_classify_shell_cmd(b"echo"), 0);
    assert!(runtime_access_is_leaking_command(b"curl"));
    assert!(!runtime_access_is_leaking_command(b"true"));
    assert!(runtime_access_is_git_reading_subcmd(b"diff"));
    assert!(!runtime_access_is_git_reading_subcmd(b"push"));
    assert!(runtime_access_claude_is_fenced(4));
    assert!(!runtime_access_claude_is_fenced(0));
    assert_eq!(runtime_access_codex_sandbox_and_enforces(4, false, 0), (2, [0, 1, 1]));
    assert_eq!(runtime_skills_delivery_plan(b"claude", 1, 1, 2, true), 1);
    assert_eq!(runtime_skills_delivery_plan(b"claude", 1, 1, 2, false), 0);
    assert_eq!(runtime_skills_delivery_plan(b"antigravity", 1, 2, 1, true), 4);
    // Bug Fix #23: strict canonical skill slug
    assert!(runtime_skills_validate_slug(b"code-review-2"));
    assert!(!runtime_skills_validate_slug(b""));
    assert!(!runtime_skills_validate_slug(b"-leading"));
    assert!(!runtime_skills_validate_slug(b"double--dash"));

    // 82-89. catalog, ANSI ECMA-48 (Bug Fix #24), versions (Bug Fixes #25..#27), opencode
    assert_eq!(runtime_catalog_effort_rank(b"xhigh"), 5);
    assert_eq!(runtime_catalog_effort_rank(b"unknown"), 9);
    assert_eq!(runtime_catalog_split_agy_effort_suffix(b"gemini-pro-xhigh"), (4, 10));
    assert_eq!(runtime_catalog_split_agy_effort_suffix(b"-high"), (0, 5));
    // Bug Fix #24: CSI '~' (0x7E) & '@' (0x40) final bytes stop cleanly; OSC BEL/ST stripped
    assert_eq!(runtime_catalog_ansi_next_token(b"\x1b[200~gpt", 0), (1, 6));
    assert_eq!(runtime_catalog_ansi_next_token(b"\x1b[200~gpt", 6), (0, 7));
    assert_eq!(runtime_catalog_ansi_next_token(b"\x1b[5@abc", 0), (1, 4));
    assert_eq!(runtime_catalog_ansi_next_token(b"\x1b]0;title\x07ok", 0), (1, 10));
    // Bug Fix #25: strict Claude semver rejects "3.garbage" & "+2.1.268"
    assert_eq!(runtime_claude_version_flags(b"2.1.270 (Claude Code)"), (7, [2, 1, 270]));
    assert_eq!(runtime_claude_version_flags(b"3.garbage").0, 0);
    assert_eq!(runtime_claude_version_flags(b"+2.1.268").0, 0);
    // Bug Fix #26: Agy login status rejects "vvvv1.5.28", "+1.+5.+28", "1.5.28.garbage"
    assert!(runtime_agy_version_has_login_status(b"agy v1.5.28"));
    assert!(!runtime_agy_version_has_login_status(b"agy vvvv1.5.28"));
    assert!(!runtime_agy_version_has_login_status(b"agy +1.+5.+28"));
    assert!(!runtime_agy_version_has_login_status(b"agy 1.5.28.garbage"));
    // Bug Fix #26 & P2-9: token-based OpenCode version check
    assert_eq!(runtime_opencode_version_is_too_old(b"1-beta"), (1, 1));
    assert_eq!(runtime_opencode_version_is_too_old(b"1+dirty"), (1, 1));
    assert_eq!(runtime_opencode_version_is_too_old(b"1.18.3"), (1, 1));
    assert_eq!(runtime_opencode_version_is_too_old(b"opencode2 1.18.3"), (1, 1));
    assert_eq!(runtime_opencode_version_is_too_old(b"opencode 2.0.1"), (0, 2));
    assert_eq!(runtime_opencode_version_is_too_old(b"2.0.1"), (0, 2));
    assert_eq!(runtime_opencode_version_is_too_old(b"error 404: not found").0, 2);
    assert_eq!(runtime_opencode_version_is_too_old(b"local").0, 2);
    assert_eq!(runtime_opencode_version_is_too_old(b"no-digits").0, 2);
    assert!(runtime_opencode_leads_an_agent(b"gpt-5-codex"));
    assert!(!runtime_opencode_leads_an_agent(b"text-embedding-3-large"));
    assert!(runtime_opencode_env_opens_channel(b"OPENCODE_API"));
    assert!(!runtime_opencode_env_opens_channel(b"HOME"));

    // 90-96. TOML (Bug Fix #28), quote len, agy server, SSE, wire, ACP MIME, steering
    assert_eq!(
        runtime_toml_find_top_level_string_span(
            b"model = \"gpt-5\" # ok\n[section]\nmodel = \"other\"\n",
            b"model"
        ),
        (0, [9, 14])
    );
    // Bug Fix #27 & P1-4: unterminated, trailing garbage, triple quotes, and invalid TOML 1.0 escapes rejected
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"unterminated\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"ok\" trailing\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"\"\"triple\"\"\"\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"abc\\\x00def\"\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"\\q\"\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"\\u12\"\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"\\uD800\"\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"\\U00110000\"\n", b"model").0,
        2
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"gpt\\u002d5\"\n", b"model").0,
        0
    );
    assert_eq!(
        runtime_toml_find_top_level_string_span(b"model = \"ok\\U0001F600\"\n", b"model").0,
        0
    );
    assert_eq!(runtime_mcp_toml_quote_len(b"a\"b\n"), Some(8));
    assert_eq!(runtime_mcp_toml_quote_len(b"bad\xff"), None);
    assert_eq!(runtime_agy_shown_server_len(b"github-aq12345678"), 6);
    assert_eq!(runtime_agy_shown_server_len(b"github"), 6);
    assert_eq!(runtime_openai_sse_payload_span(b"data: [DONE]\r\n").0, 1);
    assert_eq!(runtime_openai_sse_payload_span(b"data: {\"ok\":1}\n"), (2, [6, 14]));
    assert!(runtime_wire_refusal_is_permanent(-32601));
    assert!(!runtime_wire_refusal_is_permanent(-32000));
    assert_eq!(runtime_acp_image_mime_tag(b"JPG"), 1);
    assert_eq!(runtime_acp_image_mime_tag(b"webp"), 3);
    assert_eq!(runtime_acp_image_mime_tag(b"png"), 0);
    assert_eq!(runtime_steering_place_transition(0, 0, false), 1);
    assert_eq!(runtime_steering_place_transition(3, 6, false), 6);
    assert_eq!(runtime_steering_place_transition(4, 0, false), 255);

    // 97-106. lines framing (Bug Fix #29), ps etime (Bug Fix #30), same_start (Bug Fix #31), orphan (Bug Fixes #32..#34), custody
    // Bug Fix #29: overflow-safe framing step
    assert_eq!(runtime_lines_framing_step(10, false, 100, 20, true), (1, 30));
    assert_eq!(runtime_lines_framing_step(usize::MAX - 5, false, 100, 20, true), (2, 0));
    // Bug Fix #29 & P2-7: strict POSIX ps etime rejects wrong arity, hh >= 24 unconditionally, mm/ss >= 60, +signs, overflow
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"00:07"), Some(7));
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"12:03"), Some(723));
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"02:00:01"), Some(7_201));
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"3-01:00:00"), Some(262_800));
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"02:30"), Some(150));
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"1-02:03:04"), Some(93_784));
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"7"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"1:2:3:4"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"00:60"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"24:00:00"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"999999:00:00"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"1-24:00:00"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"+01:00"), None);
    assert_eq!(runtime_leftover_parse_ps_etime_secs(b"999999999999999999-00:00:00"), None);
    // Bug Fix #31: overflow-safe same_start_window at u64::MAX
    assert!(runtime_leftover_same_start_window(100, 100, 50_000, 60_000, 10_000, 500));
    assert!(!runtime_leftover_same_start_window(100, 99, 50_000, 60_000, 10_000, 500));
    assert!(runtime_leftover_same_start_window(100, 100, u64::MAX, u64::MAX, 0, 100));
    assert!(runtime_orphan_is_safe_owned_leaf(b"aq-12345"));
    assert!(!runtime_orphan_is_safe_owned_leaf(b"aq-12"));
    // Bug Fix #32: trailing-slash & traversal blocklist bypasses closed
    assert!(runtime_orphan_is_safe_kill_marker(b"/tmp/aq-123456"));
    assert!(!runtime_orphan_is_safe_kill_marker(b"/private/tmp/"));
    assert!(!runtime_orphan_is_safe_kill_marker(b"/tmp/../var/aq-1"));
    assert!(!runtime_orphan_is_safe_kill_marker(b"/tmp//aq-123456"));
    // Bug Fix #32 & P1-3: left/right colon boundaries match; bystander suffix & mid-token blocked
    assert!(runtime_orphan_marker_matches_command(
        b"node /tmp/aq-123456/run.js",
        b"/tmp/aq-123456"
    ));
    assert!(runtime_orphan_marker_matches_command(
        b"docker run -v /tmp/aq-123456:/work",
        b"/tmp/aq-123456"
    ));
    assert!(runtime_orphan_marker_matches_command(
        b"PATH=/tmp/aq-123456:/usr/bin",
        b"/tmp/aq-123456"
    ));
    assert!(runtime_orphan_marker_matches_command(
        b"PATH=/usr/bin:/tmp/aq-123456",
        b"/tmp/aq-123456"
    ));
    assert!(!runtime_orphan_marker_matches_command(
        b"node /tmp/aq-123456_other/run.js",
        b"/tmp/aq-123456"
    ));
    assert!(!runtime_orphan_marker_matches_command(
        b"node /other/tmp/aq-123456/run.js",
        b"/tmp/aq-123456"
    ));
    // Bug Fix #34: signed "+123" PID/PGID rejected
    assert_eq!(
        runtime_orphan_parse_ps_line(b"  4242 4242 /usr/bin/node /tmp/aq-123456"),
        Some(([4242, 4242, 1], [12, 40]))
    );
    assert_eq!(runtime_orphan_parse_ps_line(b" +4242 4242 /usr/bin/node"), None);
    assert_eq!(runtime_orphan_parse_ps_line(b" 4242 +4242 /usr/bin/node"), None);
    // 104-106. custody
    assert!(runtime_custody_validate_identifier(b"turn:123-abc.0"));
    assert!(!runtime_custody_validate_identifier(b".."));
    assert!(runtime_custody_validate_wire_frame_len(32_768));
    assert!(!runtime_custody_validate_wire_frame_len(0));
    assert!(!runtime_custody_validate_wire_frame_len(32_769));
    assert_eq!(
        runtime_custody_authority_step(
            0, true, false, false, false, false, false, 0, true, false, true, false, true, 1, true
        ),
        (0, [1, 1])
    );
    assert_eq!(
        runtime_custody_authority_step(
            2, true, false, true, true, true, false, 4, true, false, true, true, true, 2, true
        ),
        (0, [3, 2])
    );
    // P1-2: Authorize (op=1) and Activate (op=4) denied when eligible == false
    assert_eq!(
        runtime_custody_authority_step(
            1, true, false, true, false, false, false, 1, false, false, true, false, false, 1, true
        )
        .0,
        2
    );
    assert_eq!(
        runtime_custody_authority_step(
            2, true, false, true, true, true, false, 4, true, false, true, true, false, 2, true
        )
        .0,
        2
    );
    assert_eq!(
        runtime_custody_authority_step(
            1, true, false, true, true, false, false, 2, true, false, true, false, true, u64::MAX,
            true
        )
        .0,
        2
    );
}

#[test]
fn batch24_desktop_daemon_store_abi_v27() {
    use aq_kova_bridge::*;

    assert_eq!(EXPECTED_ABI_VERSION, 29);
    assert_eq!(abi_version(), 29);

    // ── Part A: crates/desktop/src/ (1..9, Bug Fixes #1..#4) ──
    let good_code = b"0123456789abcdef0123456789abcdef0123456789abcdef";
    let bad_hex = b"0123456789abcdef0123456789abcdef0123456789abcdeg";
    // 1. desktop_validate_attach_reply
    assert!(desktop_validate_attach_reply(true, true, 43120, good_code, 128, true));
    assert!(desktop_validate_attach_reply(true, true, 1, good_code, 65_536, true));
    assert!(!desktop_validate_attach_reply(false, true, 43120, good_code, 128, true));
    assert!(!desktop_validate_attach_reply(true, false, 43120, good_code, 128, true));
    assert!(!desktop_validate_attach_reply(true, true, 0, good_code, 128, true));
    assert!(!desktop_validate_attach_reply(true, true, 43120, good_code, 0, true));
    assert!(!desktop_validate_attach_reply(true, true, 43120, good_code, 65_537, true));
    assert!(!desktop_validate_attach_reply(true, true, 43120, good_code, 128, false));
    assert!(!desktop_validate_attach_reply(true, true, 43120, bad_hex, 128, true));
    assert!(!desktop_validate_attach_reply(true, true, 43120, b"short", 128, true));

    // 2. desktop_env_should_scrub
    assert!(desktop_env_should_scrub(b"AQ_PROFILE_DIR"));
    assert!(desktop_env_should_scrub(b"CLAUDE_API_KEY"));
    assert!(desktop_env_should_scrub(b"ANTHROPIC_API_KEY"));
    assert!(desktop_env_should_scrub(b"MCP_TOKEN"));
    assert!(desktop_env_should_scrub(b"CARGO_HOME"));
    assert!(!desktop_env_should_scrub(b"HOME"));
    assert!(!desktop_env_should_scrub(b"PATH"));
    assert!(!desktop_env_should_scrub(b"aq_profile"));
    assert!(!desktop_env_should_scrub(b"AQ"));

    // 3. desktop_connect_decision
    assert_eq!(desktop_connect_decision(false, true, false, 0, false, false), 0);
    assert_eq!(desktop_connect_decision(true, true, true, 0, false, false), 1);
    assert_eq!(desktop_connect_decision(false, false, true, 3, true, true), 2);
    assert_eq!(desktop_connect_decision(true, false, true, 3, true, true), 3);
    assert_eq!(desktop_connect_decision(true, false, true, 3, false, true), 4);
    assert_eq!(desktop_connect_decision(true, false, true, 3, true, false), 4);
    assert_eq!(desktop_connect_decision(true, false, true, 1, true, true), 4);
    assert_eq!(desktop_connect_decision(false, false, false, 3, true, true), 4);

    // 4. desktop_spawn_poll_deadline_ms (Bug Fix #1: overflow-safe monotonic clamp)
    assert_eq!(desktop_spawn_poll_deadline_ms(1_000, 1_000, 0, false, false), 61_000);
    assert_eq!(desktop_spawn_poll_deadline_ms(1_000, 5_000, 61_000, true, false), 8_000);
    assert_eq!(desktop_spawn_poll_deadline_ms(1_000, 60_000, 61_000, true, false), 61_000);
    assert_eq!(desktop_spawn_poll_deadline_ms(1_000, 5_000, 61_000, true, true), 61_000);
    assert_eq!(
        desktop_spawn_poll_deadline_ms(u64::MAX - 15, u64::MAX - 15, 0, false, false),
        u64::MAX
    );

    // 5. desktop_default_port (Bug Fix #2: empty AQ_PROFILE_DIR="" uses 43120)
    assert_eq!(desktop_default_port(false, b""), 43120);
    assert_eq!(desktop_default_port(true, b""), 43120);
    assert_eq!(desktop_default_port(true, b"/tmp/custom-profile"), 0);

    // 6. desktop_is_launcher_url (Bug Fix #3: rejects userinfo, port, query, fragment)
    assert!(desktop_is_launcher_url(b"tauri://localhost/"));
    assert!(!desktop_is_launcher_url(b"tauri://user@localhost/"));
    assert!(!desktop_is_launcher_url(b"tauri://localhost:9999/"));
    assert!(!desktop_is_launcher_url(b"tauri://localhost/?x=1"));
    assert!(!desktop_is_launcher_url(b"tauri://localhost/#h"));
    assert!(!desktop_is_launcher_url(b"tauri://localhost/start-engine"));

    // 7. desktop_is_allowed_engine_url (Bug Fix #4: rejects userinfo & leading-zero ports)
    assert!(desktop_is_allowed_engine_url(b"http://127.0.0.1:43120/", 43120));
    assert!(desktop_is_allowed_engine_url(b"http://127.0.0.1:43120/v1/status?a=1#h", 43120));
    assert!(desktop_is_allowed_engine_url(b"http://127.0.0.1:43120", 43120));
    assert!(desktop_is_allowed_engine_url(b"http://127.0.0.1/", 80));
    assert!(desktop_is_allowed_engine_url(b"http://127.0.0.1:80/", 80));
    assert!(!desktop_is_allowed_engine_url(b"http://127.0.0.1/", 43120));
    assert!(!desktop_is_allowed_engine_url(b"http://user:pass@127.0.0.1:43120/", 43120));
    assert!(!desktop_is_allowed_engine_url(b"http://127.0.0.1:43120@evil.example/", 43120));
    assert!(!desktop_is_allowed_engine_url(b"http://127.0.0.1:043120/", 43120));
    assert!(!desktop_is_allowed_engine_url(b"https://127.0.0.1:43120/", 43120));
    assert!(!desktop_is_allowed_engine_url(b"http://127.0.0.1:43120/\n", 43120));
    assert!(!desktop_is_allowed_engine_url(b"http://127.0.0.1:43120/", 0));

    // 8..9. desktop_navigation_action & desktop_page_load_should_enter
    assert_eq!(desktop_navigation_action(b"tauri://localhost/start-engine", 0, true), 2);
    assert_eq!(desktop_navigation_action(b"tauri://localhost/start-engine", 0, false), 0);
    assert_eq!(desktop_navigation_action(b"tauri://localhost/start-engine", 43120, true), 0);
    assert_eq!(desktop_navigation_action(b"tauri://localhost/", 0, false), 1);
    assert_eq!(desktop_navigation_action(b"http://127.0.0.1:43120/app", 43120, false), 1);
    assert_eq!(desktop_navigation_action(b"https://evil.example/", 43120, false), 0);
    assert!(desktop_page_load_should_enter(true, b"tauri://localhost/"));
    assert!(!desktop_page_load_should_enter(false, b"tauri://localhost/"));
    assert!(!desktop_page_load_should_enter(true, b"http://127.0.0.1:43120/"));

    // ── Part B: crates/daemon/src/ (10..14, Bug Fix #5) ──
    assert_eq!(daemon_parse_isolated_role(b"--aq-preserve-finite-worker"), 1);
    assert_eq!(daemon_parse_isolated_role(b"--aq-preserve-isolated-launcher"), 2);
    assert_eq!(daemon_parse_isolated_role(b"--aq-preserve-owner"), 3);
    assert_eq!(daemon_parse_isolated_role(b"--aq-preserve-controller"), 4);
    assert_eq!(daemon_parse_isolated_role(b"--profile"), 0);
    // 11. Bug Fix #5: unexpected arg (even empty/non-UTF8) on owner/controller & invalid launcher name rejected
    assert_eq!(daemon_validate_isolated_role_args(0, false, b"", false), 0);
    assert_eq!(daemon_validate_isolated_role_args(1, false, b"", false), 1);
    assert_eq!(daemon_validate_isolated_role_args(1, true, b"extra", false), 2);
    assert_eq!(daemon_validate_isolated_role_args(2, true, b"pilot_1-ok", false), 3);
    assert_eq!(daemon_validate_isolated_role_args(2, false, b"", false), 2);
    assert_eq!(daemon_validate_isolated_role_args(2, true, b"", false), 2);
    assert_eq!(daemon_validate_isolated_role_args(2, true, b"../bad", false), 2);
    assert_eq!(daemon_validate_isolated_role_args(2, true, b"pilot", true), 2);
    assert_eq!(daemon_validate_isolated_role_args(3, false, b"", false), 3);
    assert_eq!(daemon_validate_isolated_role_args(3, true, b"", false), 2);
    assert_eq!(daemon_validate_isolated_role_args(4, false, b"", false), 3);
    assert_eq!(daemon_validate_isolated_role_args(4, true, b"unexpected", false), 2);
    assert_eq!(daemon_validate_isolated_role_args(5, false, b"", false), 2);
    // 12..14. daemon flags, login shell probe, module capability bitmask
    assert!(daemon_validate_cli_flags(false, false, 0));
    assert!(!daemon_validate_cli_flags(false, true, 0));
    assert!(!daemon_validate_cli_flags(false, false, 1));
    assert!(daemon_validate_cli_flags(true, true, 3));
    assert!(daemon_should_probe_login_shell(false));
    assert!(!daemon_should_probe_login_shell(true));
    assert_eq!(daemon_module_cap_flags(0), 0);
    assert_eq!(daemon_module_cap_flags(1), 7);
    assert_eq!(daemon_module_cap_flags(2), 13);
    assert_eq!(daemon_module_cap_flags(3), 255);

    // ── Part C1: crates/store/src/module_tx (15..25, Bug Fixes #6..#11) ──
    assert!(store_sql_validate_ident(b"label_1"));
    assert!(store_sql_validate_ident(b"_col"));
    assert!(!store_sql_validate_ident(b"1col"));
    assert!(!store_sql_validate_ident(b""));
    assert!(store_sql_validate_table_short_name(b"items_v2"));
    assert!(!store_sql_validate_table_short_name(b"Items"));
    assert!(!store_sql_validate_table_short_name(b"_items"));
    // 17. Bug Fix #6 + P2-8: empty module_id, reserved "sqlite", >32-byte module_id, & bare "<module>_" rejected
    assert!(store_sql_is_owned_or_sequence(b"demo_items", b"demo"));
    assert!(store_sql_is_owned_or_sequence(b"sqlite_sequence", b"demo"));
    assert!(!store_sql_is_owned_or_sequence(b"_items", b""));
    assert!(!store_sql_is_owned_or_sequence(b"sqlite_master", b"sqlite"));
    assert!(store_sql_is_owned_or_sequence(
        b"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa_x",
        b"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    ));
    assert!(!store_sql_is_owned_or_sequence(
        b"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa_x",
        b"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    ));
    assert!(!store_sql_is_owned_or_sequence(b"demo_", b"demo"));
    assert!(!store_sql_is_owned_or_sequence(b"projects", b"demo"));
    // 18. store_sql_authorize_module_action
    assert!(store_sql_authorize_module_action(0, b"projects", b"demo"));
    assert!(store_sql_authorize_module_action(6, b"demo_items", b"demo"));
    assert!(!store_sql_authorize_module_action(6, b"projects", b"demo"));
    assert!(!store_sql_authorize_module_action(9, b"demo_items", b"demo"));
    // 19. store_sql_lex_next_token (Bug Fix #7: odd hex blob & invalid UTF-8 rejected)
    assert_eq!(store_sql_lex_next_token(b"SELECT X'0A'", 0), (1, [0, 6, 6]));
    assert_eq!(store_sql_lex_next_token(b"SELECT X'0A'", 6).0, 4);
    assert_eq!(store_sql_lex_next_token(b"X'0AB'", 0).0, 255);
    assert_eq!(store_sql_lex_next_token(b"'\xff'", 0).0, 255);
    assert_eq!(store_sql_lex_next_token(b"-- \xff\n", 0).0, 255);
    assert_eq!(store_sql_lex_next_token(b"?1where", 0).0, 255);
    assert_eq!(store_sql_lex_next_token(b":a::b", 0).0, 255);
    assert_eq!(store_sql_lex_next_token(b"123where", 0).0, 255);
    assert_eq!(store_sql_lex_next_token(b"1_000", 0).0, 5);
    assert_eq!(store_sql_lex_next_token(b"0x1F", 0).0, 5);
    assert_eq!(store_sql_lex_next_token(b"3.14e-2", 0).0, 5);
    assert_eq!(store_sql_lex_next_token(b"DELETE \x0bFROM x", 6).0, 255);
    assert_eq!(store_sql_lex_next_token(b"\xef\xbb\xbfSELECT", 0).0, 255);
    // 20..23 & 25. keyword classifiers & quoted ident check
    assert!(store_sql_is_allowed_leading_keyword(b"select"));
    assert!(store_sql_is_allowed_leading_keyword(b"WITH"));
    assert!(!store_sql_is_allowed_leading_keyword(b"PRAGMA"));
    assert!(store_sql_is_forbidden_keyword(b"pragma"));
    assert!(store_sql_is_forbidden_keyword(b"LOAD_EXTENSION"));
    assert!(!store_sql_is_forbidden_keyword(b"SELECT"));
    assert!(store_sql_is_from_clause_terminator(b"returning"));
    assert!(!store_sql_is_from_clause_terminator(b"replace"));
    assert!(store_sql_is_conflict_action(b"rollback"));
    assert!(!store_sql_is_conflict_action(b"tasks"));
    assert!(store_sql_quoted_ident_equals_owned(b"\"demo_items\"", b"demo"));
    assert!(store_sql_quoted_ident_equals_owned(b"\"demo_a\"\"b\"", b"demo"));
    assert!(!store_sql_quoted_ident_equals_owned(b"\"demo_\"", b"demo"));
    assert!(!store_sql_quoted_ident_equals_owned(b"\"projects\"", b"demo"));
    // 24. store_sql_validate_owned_sql (Bug Fixes #8..#11)
    assert_eq!(
        store_sql_validate_owned_sql(
            b"demo",
            b"SELECT \"label\", X'0A', 1_000, 0x1F, 3.14e-2 FROM \"demo_items\" WHERE id = ?1 AND label = :name AND label != 'utf8 \xc3\xa9' -- note\n"
        ),
        0
    );
    assert_eq!(
        store_sql_validate_owned_sql(
            b"demo",
            b"SELECT s.label FROM (SELECT label FROM demo_items) s, demo_items d;"
        ),
        0
    );
    assert_eq!(
        store_sql_validate_owned_sql(
            b"demo",
            b"WITH c AS (SELECT id FROM demo_items) SELECT * FROM c"
        ),
        0
    );
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"UPDATE OR IGNORE demo_items SET label = 'ok'"),
        0
    );
    // Bug Fix #8 + P2-8: invalid/empty/reserved "sqlite" module_id & bare prefix
    assert_eq!(store_sql_validate_owned_sql(b"", b"SELECT * FROM _items"), 2);
    assert_eq!(store_sql_validate_owned_sql(b"sqlite", b"SELECT * FROM sqlite_master"), 2);
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"SELECT * FROM demo_"), 8);
    // Bug Fix #9: multiple trailing semicolons rejected
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"SELECT * FROM demo_items;;"), 4);
    // Bug Fix #10: UPDATE OR <non-conflict> rejected
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"UPDATE OR projects demo_items SET x = 1"),
        8
    );
    // Bug Fix #11: unbalanced parens & malformed WITH CTE rejected
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"SELECT * FROM demo_items WHERE (id = 1"),
        7
    );
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"WITH c SELECT * FROM demo_items"),
        7
    );
    assert_eq!(
        store_sql_validate_owned_sql(
            b"demo",
            b"WITH c AS NOT (SELECT 1) SELECT * FROM demo_items"
        ),
        7
    );
    assert_eq!(
        store_sql_validate_owned_sql(
            b"demo",
            b"WITH RECURSIVE a(x) AS MATERIALIZED (SELECT 1), b AS NOT MATERIALIZED (SELECT 2) SELECT * FROM a, b"
        ),
        0
    );
    // Isolation bypass vectors
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"SELECT * FROM projects"), 8);
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"SELECT * FROM main.demo_items"), 8);
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"WITH tasks AS (SELECT 1) DELETE FROM tasks"),
        8
    );
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"SELECT * FROM demo_items, tasks"), 8);
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"SELECT * FROM (tasks)"), 8);
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"SELECT tasks.secret FROM demo_items replace, tasks"),
        8
    );
    assert_eq!(
        store_sql_validate_owned_sql(
            b"demo",
            b"SELECT projects.name FROM demo_items a JOIN demo_items b ON a.id = :where, projects"
        ),
        8
    );
    assert_eq!(store_sql_validate_owned_sql(b"demo", b"PRAGMA foreign_keys = OFF"), 5);
    assert_eq!(
        store_sql_validate_owned_sql(b"demo", b"SELECT * FROM demo_items; DELETE FROM projects"),
        4
    );

    // ── Part C2: crates/store/src/scoped_read (26..41, Bug Fixes #12..#14) ──
    assert_eq!(store_scoped_budget_charge_pool(10, 100, 1024, false, 64), Some(960));
    assert_eq!(store_scoped_budget_charge_pool(100, 100, 1024, false, 64), None);
    assert_eq!(store_scoped_budget_charge_io(10, 100, 5, false), Some(4));
    assert_eq!(store_scoped_budget_charge_io(10, 100, 0, false), None);
    assert_eq!(
        store_scoped_budget_charge_read(10, 100, 5, 5, 4096, false, 0, 512, 4096),
        Some([4, 4, 3584])
    );
    assert_eq!(
        store_scoped_budget_charge_read(10, 100, 5, 5, 4096, false, -1, 512, 4096),
        None
    );
    assert!(store_scoped_attested_file_valid(0, 4096));
    assert!(!store_scoped_attested_file_valid(2, 4096));
    assert!(!store_scoped_attested_file_valid(0, -1));
    assert_eq!(
        store_scoped_vfs_decide(
            3, 0, 1, 10, 0, 0, 512, 2, 1, 10, 0, 4096, 1, 11, 1, 8192, true, 10, 10, 4096
        ),
        (1, [9, 9, 3584, 0])
    );
    assert_eq!(
        store_scoped_vfs_decide(
            3, 1, 1, 10, 0, 0, 0, 2, 1, 10, 0, 4096, 1, 11, 1, 8192, true, 10, 10, 4096
        ),
        (2, [9, 10, 4096, 4096])
    );
    assert_eq!(
        store_scoped_vfs_decide(
            3, 3, 1, 10, 0, 0, 0, 1, 1, 10, 0, 4096, 0, 0, 0, 0, false, 0, 0, 0
        )
        .0,
        4
    );
    // Bug Fix #12: negative attested file bytes refused instead of i64->u64 wraparound
    assert_eq!(
        store_scoped_vfs_decide(
            3, 0, 1, 10, 0, 0, 512, 1, 1, 10, 0, -4096, 0, 0, 0, 0, true, 10, 10, 4096
        )
        .0,
        5
    );
    assert!(store_scoped_structural_work(0).unwrap() > 0);
    assert!(store_scoped_structural_work(33_554_432).unwrap() > 0);
    assert_eq!(store_scoped_structural_work(33_554_433), None);
    assert_eq!(
        store_scoped_account_step(0, 0, 0, false, 0, false, 128, true),
        (true, [128, 128, 0])
    );
    assert_eq!(
        store_scoped_account_step(2, 128, 128, false, 128, true, 256, true),
        (true, [256, 384, 0])
    );
    assert!(store_scoped_account_step(4, 256, 384, false, 0, false, 0, false).0);
    assert!(store_scoped_arena_layout_valid(48));
    assert!(!store_scoped_arena_layout_valid(47));
    assert!(!store_scoped_arena_layout_valid(50));
    assert_eq!(store_scoped_arena_block_sizes(1), Some([16, 48]));
    assert_eq!(store_scoped_arena_block_sizes(0), None);
    // P0-1: exact hex literal 0x7d1a_4d3e_5b62_c8f1 (9_014_602_534_351_980_785)
    assert!(store_scoped_arena_header_valid(32, 64, 0x7d1a_4d3e_5b62_c8f1u64, 16, 48));
    assert!(!store_scoped_arena_header_valid(32, 64, 9_014_602_579_960_056_049u64, 16, 48));
    assert!(!store_scoped_arena_header_valid(32, 40, 0x7d1a_4d3e_5b62_c8f1u64, 16, 48));
    assert!(store_scoped_warm_admissible(true, false, false, 0, 0, 1, 0, true));
    assert!(!store_scoped_warm_admissible(true, false, false, 0, 0, 1, 0, false));
    assert_eq!(store_scoped_warm_shm_mask(3, 2), Some(24));
    assert_eq!(store_scoped_warm_shm_mask(7, 2), None);
    assert_eq!(store_scoped_warm_observe_shm_lock(true, 0, 3, 1, 6), (true, [1, 8]));
    // Bug Fix #13: contradictory LOCK|UNLOCK flags (1|2|4 = 7) faults available=0
    assert_eq!(store_scoped_warm_observe_shm_lock(true, 8, 3, 1, 7), (false, [0, 8]));
    assert_eq!(store_scoped_warm_db_lock_step(true, 0, false, false, 1), Some([0, 1]));
    assert_eq!(store_scoped_warm_db_lock_step(true, 0, true, true, 0), Some([0, 0]));
    assert_eq!(store_scoped_warm_shm_scope_step(true, 0, 0, false, 3, 1, 6), Some(8));
    assert_eq!(store_scoped_warm_shm_scope_step(true, 0, 8, true, 3, 1, 5), Some(0));
    // Bug Fix #14: out-of-range offset rejected without shift overflow
    assert_eq!(store_scoped_warm_shm_scope_step(true, 0, 0, false, 99, 1, 6), None);
    assert!(store_scoped_authorizer_allowed(
        3,
        false,
        3,
        b"main",
        b"projects",
        b"archived_at_ms"
    ));
    assert!(!store_scoped_authorizer_allowed(6, false, 4, b"", b"", b"typeof"));
    assert!(store_scoped_authorizer_allowed(4, false, 4, b"", b"", b"octet_length"));
    assert!(!store_scoped_authorizer_allowed(3, true, 2, b"", b"", b""));

    // ── Part C3: crates/store/src/ops/runs/preserve (42..49, Bug Fix #15) ──
    assert!(store_preserve_is_valid_identifier(b"op-1_a.b:c"));
    assert!(!store_preserve_is_valid_identifier(b"op/1"));
    let hex64 = b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    assert!(store_preserve_validate_artifact_hex(hex64));
    assert!(!store_preserve_validate_artifact_hex(b"0123"));
    assert!(store_preserve_terminal_allowed(3, 4, false, false, 1, true, 0));
    assert!(!store_preserve_terminal_allowed(3, 4, false, false, 1, true, 1));
    assert!(store_preserve_terminal_allowed(0, 0, false, true, 3, false, 0));
    assert_eq!(
        store_preserve_observation_step(
            0, 0, 0, false, false, false, 0, 1, 1, 1, 100, true, b"", 0, false, 0
        ),
        Some([1, 0, 0, 0])
    );
    assert_eq!(
        store_preserve_observation_step(
            3, 0, 0, false, false, false, 3, 4, 4, 4, 200, true, b"ab", 0, false, 0
        ),
        Some([4, 1, 2, 0])
    );
    assert!(store_preserve_is_detach_eligible(3, false, false, false));
    assert!(!store_preserve_is_detach_eligible(3, true, false, false));
    assert!(store_preserve_validate_phase_shape(
        0, true, true, true, false, false, false, false, false, false, false
    ));
    assert!(store_preserve_validate_phase_shape(
        6, false, false, false, false, true, true, true, true, false, true
    ));
    assert!(!store_preserve_validate_phase_shape(
        0, false, false, false, false, false, false, false, false, false, false
    ));
    assert_eq!(
        store_preserve_reconcile_phase_step(0, 1, false, false, 1, 1, 100, true, false, true, true),
        (0, 3)
    );
    // Bug Fix #15: idempotent replay of Detached verifies cur_phase consistency (3..=6)
    assert_eq!(
        store_preserve_reconcile_phase_step(0, 3, true, true, 1, 1, 100, true, false, true, true),
        (1, 3)
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(0, 1, true, true, 1, 1, 100, true, false, true, true).0,
        2
    );
    // P1-4: Ready (op=2) & Active (op=3) enforce checked old_epoch + 1 and reject stale/overflow epochs
    assert_eq!(
        store_preserve_reconcile_phase_step(2, 4, false, false, 1, 2, 100, true, false, true, false),
        (0, 5)
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(2, 4, false, false, 1, 1, 100, true, false, true, false).0,
        2
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(2, 4, false, false, 1, 999, 100, true, false, true, false).0,
        2
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(2, 4, false, false, u64::MAX, 0, 100, true, false, true, false).0,
        2
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(3, 5, false, false, 1, 2, 100, true, false, true, false),
        (0, 6)
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(3, 5, false, false, 1, 1, 100, true, false, true, false).0,
        2
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(3, 5, false, false, 1, 999, 100, true, false, true, false).0,
        2
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(3, 5, false, false, u64::MAX, 0, 100, true, false, true, false).0,
        2
    );
    assert_eq!(
        store_preserve_reconcile_phase_step(3, 6, true, true, 1, 1, 100, true, false, true, false).0,
        2
    );
    assert!(store_preserve_validate_raw_run_row(true, 42, 1000, false, 0, 0, 0));
    assert!(!store_preserve_validate_raw_run_row(true, 4_294_967_296, 1000, false, 0, 0, 0));

    // ── Part C4: store domain parsers & classifiers (50..62, Bug Fix #16) ──
    assert_eq!(store_trigger_parse_scope(b"project"), 0);
    assert_eq!(store_trigger_parse_scope(b"global"), 1);
    assert_eq!(store_trigger_parse_scope(b"bad"), 255);
    assert_eq!(store_trigger_parse_global_executor(b"personal_assistant"), 0);
    assert_eq!(store_trigger_parse_global_executor(b"new_chat"), 1);
    assert_eq!(store_trigger_parse_board_action(b"start_next"), 0);
    assert_eq!(store_trigger_parse_board_action(b"start_event_ticket"), 1);
    assert_eq!(store_trigger_parse_kind(b"agent_closed"), 6);
    assert_eq!(store_trigger_parse_outcome(b"unknown_after_restart"), 6);
    assert_eq!(store_trigger_parse_event_state(b"retired"), 4);
    assert_eq!(store_memory_parse_ledger_state(b"staged"), 0);
    assert_eq!(store_memory_parse_ledger_state(b"owned"), 1);
    assert!(store_error_is_transient_sqlite(5));
    assert!(!store_error_is_transient_sqlite(19));
    assert!(store_error_is_unreadable(0, 19));
    assert!(!store_error_is_unreadable(0, 5));
    assert!(store_error_is_unreadable(3, 0));
    assert_eq!(store_error_to_api_code(11), (3, true));
    assert_eq!(store_error_to_api_code(12), (6, true));
    assert_eq!(store_error_to_api_code(14), (5, false));
    assert_eq!(store_notes_check_seen_version(true, 4, 4), 0);
    assert_eq!(store_notes_check_seen_version(false, 0, 4), 1);
    assert_eq!(store_notes_check_seen_version(true, 3, 4), 2);
    assert!(store_backlog_search_shows_done(false, false, false, true));
    assert!(!store_backlog_search_shows_done(false, false, false, false));
    assert_eq!(store_backlog_parse_ticket_hash_number(b"#42"), Some(42));
    // Bug Fix #16: signed "#+42" rejected
    assert_eq!(store_backlog_parse_ticket_hash_number(b"#+42"), None);
    assert_eq!(store_backlog_parse_ticket_hash_number(b"#"), None);
}

#[test]
fn batch24_engine_abi_v27() {
    use aq_kova_bridge::*;

    assert_eq!(abi_version(), 29);

    // ── Part D1: auth, ws_guard, http errors & webhooks (63..74, Bug Fixes #17..#21) ──
    // 63..64. Bug Fix #17: saturating session expiry
    assert_eq!(engine_auth_session_expires_at_ms(1_000), 2_592_001_000);
    assert_eq!(engine_auth_session_expires_at_ms(u64::MAX), u64::MAX);
    assert_eq!(engine_auth_bootstrap_expires_at_ms(1_000, 15), 16_000);
    assert_eq!(engine_auth_bootstrap_expires_at_ms(1_000, u64::MAX), u64::MAX);

    // 65..67. WS guard (Bug Fixes #18 & #19)
    assert!(engine_ws_fallback_should_reject(true, b"/index.html"));
    assert!(!engine_ws_fallback_should_reject(true, b"/v1/ws"));
    assert_eq!(
        engine_ws_cswsh_verdict(true, true, true, true, 0, 1, b" same-origin\t", 1, true),
        0
    );
    // Bug Fix #18: control byte in Sec-Fetch-Site rejected
    assert_eq!(
        engine_ws_cswsh_verdict(true, true, true, true, 0, 1, b"same-origin\n", 1, true),
        403
    );
    assert_eq!(
        engine_ws_cswsh_verdict(true, true, true, true, 0, 0, b"", 0, false),
        403
    );
    assert_eq!(
        engine_ws_cswsh_verdict(true, true, true, true, 1, 0, b"", 0, false),
        0
    );
    assert_eq!(
        engine_ws_cswsh_verdict(true, false, true, true, 1, 0, b"", 0, false),
        500
    );
    // P1-5: 3-state tag (0=NotProjectPath, 1=ValidProjectId, 2=MalformedProjectSegment)
    assert_eq!(engine_ws_project_id_in_path(b"/v1/projects/proj_1/ws"), (1, [13, 19]));
    assert_eq!(engine_ws_project_id_in_path(b"/v1/ws").0, 0);
    // Bug Fix #19 + P1-5: traversal / empty / control bytes fail closed as MalformedProjectSegment(2)
    assert_eq!(engine_ws_project_id_in_path(b"/v1/projects/../status").0, 2);
    assert_eq!(engine_ws_project_id_in_path(b"/projects/").0, 2);
    assert_eq!(engine_ws_project_id_in_path(b"/v1/projects/a\x00b/ws").0, 2);

    // 68..71. HTTP error bounds
    assert_eq!(engine_http_errors_clamp_limit(false, 0), 100);
    assert_eq!(engine_http_errors_clamp_limit(true, 0), 1);
    assert_eq!(engine_http_errors_clamp_limit(true, 9_999), 500);
    assert!(engine_http_page_errors_batch_ok(20));
    assert!(!engine_http_page_errors_batch_ok(21));
    assert_eq!(engine_http_page_error_clamp_times(false, 0), 1);
    assert_eq!(engine_http_page_error_clamp_times(true, 5_000), 1_000);
    assert_eq!(engine_http_page_error_clamp_at_ms(true, 500, 300), 300);
    assert_eq!(engine_http_page_error_clamp_at_ms(false, 0, 300), 300);

    // 72..74. Webhooks (Bug Fixes #20 & #21)
    assert_eq!(engine_webhook_validate_delivery_id(b" deliv-123 "), Some([1, 10]));
    // Bug Fix #20: ':' delimiter injection in delivery_id rejected
    assert_eq!(engine_webhook_validate_delivery_id(b"foo:bar"), None);
    assert!(engine_webhook_check_replay_window(1_000_000, 995, 10));
    // Bug Fix #21: negative pre-1970 timestamp rejected
    assert!(!engine_webhook_check_replay_window(0, -1, 300));
    let good_sig = b"v1=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    assert_eq!(engine_webhook_extract_v1_signature(good_sig), Some([3, 67]));
    assert_eq!(engine_webhook_extract_v1_signature(b"v1=ABCDEF"), None);

    // ── Part D2: vault_redaction, crash & hang (75..82, Bug Fixes #22..#24) ──
    assert!(engine_vault_is_core_crate_target(b"engine_sdk"));
    assert!(!engine_vault_is_core_crate_target(b"engine-sdk"));
    assert!(engine_vault_is_core_crate_dir(b"engine-sdk"));
    assert!(engine_vault_is_workspace_tracing_target(b"engine::upkeep", false));
    assert!(!engine_vault_is_workspace_tracing_target(b"engine::", false));
    assert!(engine_vault_is_workspace_source_path(b"engine/src/errors/hang.rs", false));
    // P2-6: 6-byte "a/b.rs" valid for 1-char registered module
    assert!(engine_vault_is_workspace_source_path(b"a/b.rs", true));
    assert!(!engine_vault_is_workspace_source_path(b"a/b.rs", false));
    // Bug Fix #22: single-dot segment & bare ".rs" rejected
    assert!(!engine_vault_is_workspace_source_path(b"engine/./a.rs", false));
    assert!(!engine_vault_is_workspace_source_path(b"engine/.rs", false));
    assert!(engine_vault_is_static_place_kind_allowed(3, b"setup", false, false, false, false));
    assert!(!engine_vault_is_static_place_kind_allowed(6, b"srv", true, true, true, true));
    assert_eq!(engine_crash_place_of_span(b"/a/crates/engine/src/lib.rs"), Some([10, 27]));
    // Bug Fix #23: empty tail after /registry/src/crate/ does not yield empty span
    assert_eq!(engine_crash_place_of_span(b"/registry/src/foo/"), Some([0, 18]));
    assert_eq!(engine_crash_lasted_bucket(119_999), (0, 119));
    assert_eq!(engine_crash_lasted_bucket(300_000), (1, 5));
    assert_eq!(engine_crash_lasted_bucket(7_200_000), (2, 2));
    assert!(engine_hang_spans_overlap(10, 20, 15, 25));
    // Bug Fix #24: degenerate/inverted intervals rejected
    assert!(!engine_hang_spans_overlap(20, 10, 15, 25));
    assert!(!engine_hang_spans_overlap(15, 15, 10, 20));

    // ── Part D3: dirfs, msgfiles, portraits, documents, project_files, web_pass (83..94, Bug Fixes #25..#29) ──
    assert_eq!(engine_dirfs_validate_rel_path(b"notes/topic.md", false), 0);
    // Bug Fix #25: non-canonical "//", "/./", trailing "/" rejected
    assert_eq!(engine_dirfs_validate_rel_path(b"notes//topic.md", false), 1);
    assert_eq!(engine_dirfs_validate_rel_path(b"notes/./topic.md", false), 1);
    assert_eq!(engine_dirfs_validate_rel_path(b"notes/", false), 1);
    assert_eq!(engine_dirfs_validate_rel_path(b".aq-tmp-123", false), 2);
    // P0-2: reserved top-level files are "INDEX.md" and ".gitignore" (NOT "MEMORY.md")
    assert_eq!(engine_dirfs_validate_rel_path(b".sync.json", true), 3);
    assert_eq!(engine_dirfs_validate_rel_path(b"INDEX.md", false), 4);
    assert_eq!(engine_dirfs_validate_rel_path(b"INDEX.md", true), 0);
    assert_eq!(engine_dirfs_validate_rel_path(b"MEMORY.md", false), 0);
    assert_eq!(engine_dirfs_validate_rel_path(b".gitignore", false), 4);
    assert_eq!(engine_dirfs_validate_rel_path(b".gitignore", true), 0);
    assert!(engine_msgfiles_is_safe_segment(b"conv_1-a"));
    assert!(!engine_msgfiles_is_safe_segment(b"../conv"));
    assert_eq!(
        engine_portrait_parse_data_url_spans(b"data:image/webp;base64,Zm9v"),
        Some([5, 15, 23, 27])
    );
    // P2-7: non-ASCII graphic bytes rejected in <media_type>
    assert_eq!(engine_portrait_parse_data_url_spans(b"data:image/\xff;base64,AA=="), None);
    assert_eq!(engine_portrait_validate_base64(b"Zm9v"), Some(3));
    assert_eq!(engine_portrait_validate_base64(b"Zg=="), Some(1));
    assert_eq!(engine_portrait_validate_base64(b"Zm8="), Some(2));
    // Bug Fix #26: non-canonical non-zero base64 trailing padding bits rejected
    assert_eq!(engine_portrait_validate_base64(b"Zh=="), None);
    assert_eq!(engine_portrait_validate_base64(b"Zm9="), None);
    // Bug Fix #27: empty & short hex strings rejected as snapshot SHA-256
    let hex64 = b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    assert!(engine_doc_validate_snapshot_sha256(hex64));
    assert!(!engine_doc_validate_snapshot_sha256(b""));
    assert!(!engine_doc_validate_snapshot_sha256(b"deadbeef"));
    // Bug Fix #28: overflow-free tenths of MiB across full u64
    assert_eq!(engine_doc_megabytes_tenths(1_048_576), Some([1, 0]));
    assert_eq!(engine_doc_megabytes_tenths(1_048_577), Some([1, 1]));
    assert_eq!(engine_doc_megabytes_tenths(u64::MAX), Some([17_592_186_044_416, 0]));
    assert!(engine_doc_preview_is_binary(b"a\x00b", 8_000));
    assert!(!engine_doc_preview_is_binary(b"hello", 8_000));
    assert_eq!(engine_doc_page_has_doctype(b"\xef\xbb\xbf<!DOCTYPE html>"), (true, 3));
    // P1-3: Text/Markdown/Csv/Other & non-shown images download (0); only shown images inline (1)
    assert_eq!(engine_doc_file_serve_policy(false, false, 0, true, false, false), 0);
    assert_eq!(engine_doc_file_serve_policy(false, false, 4, true, false, false), 0);
    assert_eq!(engine_doc_file_serve_policy(false, false, 1, true, false, false), 1);
    assert_eq!(engine_doc_file_serve_policy(false, false, 1, false, false, false), 0);
    assert_eq!(engine_doc_file_serve_policy(true, false, 2, true, false, false), 0);
    assert_eq!(engine_doc_file_serve_policy(false, false, 2, true, false, false), 2);
    assert_eq!(engine_doc_file_serve_policy(false, false, 2, false, false, false), 0);
    assert_eq!(engine_doc_file_serve_policy(false, false, 3, true, true, true), 4);
    assert_eq!(engine_doc_file_serve_policy(true, false, 3, true, true, true), 3);
    assert_eq!(engine_doc_file_serve_policy(false, false, 3, false, true, true), 0);
    assert_eq!(engine_doc_file_serve_policy(false, false, 3, true, false, true), 0);
    // Bug Fix #29: backslash rejected in project_files rel path
    assert!(engine_project_files_validate_rel_path(b"src/main.rs"));
    assert!(!engine_project_files_validate_rel_path(b".git/config"));
    assert!(!engine_project_files_validate_rel_path(b".git\\config"));
    assert!(engine_web_pass_can_spend(true, true, true, 100, 200));
    assert!(!engine_web_pass_can_spend(true, true, true, 200, 200));
    assert!(engine_http_msgfile_upload_size_ok(true, 1024, 2048));
    assert!(!engine_http_msgfile_upload_size_ok(true, 4096, 2048));

    // ── Part D4: custody, scan budget, managed preserve, seqlock, policy, SSE, scheduler (95..110, Bug Fixes #30..#32) ──
    // 95. Bug Fix #30: leading '.' & NAME_MAX-unsafe flat names rejected
    assert!(engine_custody_is_safe_flat_name(b"gen-1.obj"));
    assert!(!engine_custody_is_safe_flat_name(b".hidden"));
    assert!(!engine_custody_is_safe_flat_name(&[b'a'; 201]));
    assert!(engine_custody_state_is_held(0));
    assert!(engine_custody_state_is_held(2));
    assert!(!engine_custody_state_is_held(3));
    assert!(engine_custody_quota_allows(499, 134_217_720, 8));
    assert!(!engine_custody_quota_allows(499, 134_217_720, 9));
    assert_eq!(engine_custody_reconcile_pending(0, true, true, false), 1);
    assert_eq!(engine_custody_reconcile_pending(0, true, true, true), 2);
    assert_eq!(engine_custody_reconcile_pending(0, false, false, true), 4);
    assert_eq!(engine_custody_reconcile_pending(0, false, false, false), 5);
    assert_eq!(engine_setup_scan_budget_status(100, 100), 0);
    assert_eq!(engine_setup_scan_budget_status(268_435_457, 100), 1);
    assert_eq!(engine_setup_scan_budget_status(100, 30_001), 2);
    assert!(engine_setup_validate_anchored_rel_bytes(b"a/b/c"));
    assert!(!engine_setup_validate_anchored_rel_bytes(b"a//b"));
    assert!(engine_managed_preserve_safe_name(b"pilot_01"));
    // 102. Bug Fix #31: launcher_pid > i32::MAX rejected
    assert!(engine_managed_preserve_marker_valid(118, 118, 1234, hex64, 0o700, true));
    assert!(!engine_managed_preserve_marker_valid(118, 118, (i32::MAX as u32) + 1, hex64, 0o700, true));
    assert!(!engine_managed_preserve_marker_valid(118, 118, 1234, hex64, 0o755, true));
    assert!(engine_preserve_protocol_accepts(3, 2, 5, 1));
    assert!(!engine_preserve_protocol_accepts(3, 2, 5, 2));
    assert!(!engine_preserve_protocol_accepts(3, 2, 10, 1));
    // P2-9: invalid ctrl_kind rejected even when answer_tag == Refused(9)
    assert!(!engine_preserve_protocol_accepts(3, 99, 9, 0));
    assert!(!engine_preserve_protocol_accepts(4, 10, 9, 0));
    assert!(engine_preserve_protocol_accepts(3, 9, 9, 0));
    assert!(engine_vault_stamp_matches_settled(4, 4));
    assert!(!engine_vault_stamp_matches_settled(3, 3));
    // 105. Bug Fix #32: seqlock saturates at u64::MAX (odd/unsettled) instead of ABA-wrapping to 0
    assert_eq!(engine_vault_seqlock_step(0, true, false), 1);
    assert_eq!(engine_vault_seqlock_step(1, false, false), 2);
    assert_eq!(engine_vault_seqlock_step(1, false, true), 1);
    assert_eq!(engine_vault_seqlock_step(u64::MAX, false, false), u64::MAX);
    assert_eq!(
        engine_policy_authority_step(0, false, false, false, 0, 0, true, false, false),
        (0, [1, 9])
    );
    assert_eq!(
        engine_policy_authority_step(4, true, false, true, 2, 1, false, false, false).0,
        2
    );
    assert_eq!(engine_sse_initial_cursor(100, true, 50, true, 20, false), (false, 50));
    assert_eq!(engine_sse_initial_cursor(100, false, 0, true, 150, false), (true, 100));
    assert!(engine_change_authorize_fenced(false, false, false, 2));
    assert!(!engine_change_authorize_fenced(true, false, true, 1));
    assert!(engine_discovery_is_skip_dir(b"node_modules"));
    assert!(engine_discovery_is_skip_dir(b".git"));
    assert!(!engine_discovery_is_skip_dir(b"my_repo"));
    assert!(engine_worktree_scheduler_can_admit(3, 4, true, false));
    assert!(!engine_worktree_scheduler_can_admit(4, 4, true, false));
}

#[test]
fn batch25_abi_v28_store_and_engine_parity() {
    use aq_kova_bridge::*;
    assert_eq!(EXPECTED_ABI_VERSION, 29);
    assert_eq!(abi_version(), 29);

    // ── Part A1..A3: module_tx (1..10), module_migrations (11..16), session_preferences (17..21) ──
    let uuid_lo = b"01234567-89ab-cdef-0123-456789abcdef";
    let uuid_hi = b"01234567-89AB-CDEF-0123-456789abcdef";
    let new_uuid_lo = b"new-01234567-89ab-cdef-0123-456789abcdef";
    let new_uuid_hi = b"new-01234567-89AB-CDEF-0123-456789abcdef";

    // 1. Bug Fix #1: invisible ZWSP/BOM & invalid UTF-8 rejected in client_id
    assert!(store_module_tx_validate_client_id(b"demo:sess-1"));
    assert!(!store_module_tx_validate_client_id(b""));
    assert!(!store_module_tx_validate_client_id("a\u{200b}b".as_bytes()));
    assert!(!store_module_tx_validate_client_id("\u{feff}a".as_bytes()));
    assert!(!store_module_tx_validate_client_id(&[0xff, b'a']));

    // 2. Bug Fix #2: canonical lowercase UUID only in draft_key
    assert!(store_module_tx_validate_draft_key(uuid_lo));
    assert!(store_module_tx_validate_draft_key(new_uuid_lo));
    assert!(!store_module_tx_validate_draft_key(uuid_hi));
    assert!(!store_module_tx_validate_draft_key(new_uuid_hi));

    // 3. Bug Fix #3: draft prefix enforces <=128, no WS/bidi, no U+10FFFF
    assert!(store_module_tx_validate_draft_prefix(b"demo:"));
    assert!(!store_module_tx_validate_draft_prefix(b"demo :"));
    assert!(!store_module_tx_validate_draft_prefix(&[b'a'; 129]));
    assert!(!store_module_tx_validate_draft_prefix("\u{10ffff}".as_bytes()));

    // 4. Bug Fix #4: channel name rejects raw \r/\n/\t before trimming
    assert_eq!(store_module_tx_validate_channel_name(b"  audio_1-x  "), Some([2, 11]));
    assert_eq!(store_module_tx_validate_channel_name(b"\naudio"), None);
    assert_eq!(store_module_tx_validate_channel_name(b"\taudio"), None);
    assert_eq!(store_module_tx_validate_channel_name(b"Audio"), None);

    // 5. Bug Fix #5: expiry_ms rejects > i64::MAX, expired, and > max_ttl
    assert_eq!(store_module_tx_validate_expiry_ms(false, 0, 1_000, 604_800_000), 0);
    assert_eq!(store_module_tx_validate_expiry_ms(true, 5_000, 1_000, 604_800_000), 0);
    assert_eq!(store_module_tx_validate_expiry_ms(true, (i64::MAX as u64) + 1, 1_000, 0), 1);
    assert_eq!(store_module_tx_validate_expiry_ms(true, 999, 1_000, 604_800_000), 2);
    assert_eq!(store_module_tx_validate_expiry_ms(true, 10_000, 1_000, 5_000), 3);

    // 6..7. policy wake input & label sanitization
    assert_eq!(
        store_module_tx_validate_policy_wake_input(0, false, b" audio ", b" req-1 "),
        (0, [1, 6, 1, 6])
    );
    assert_eq!(
        store_module_tx_validate_policy_wake_input(1, false, b"audio", b"req-1"),
        (2, [0, 0, 0, 0])
    );
    assert_eq!(
        store_module_tx_validate_policy_wake_input(0, true, b"audio", b"req-1"),
        (3, [0, 0, 0, 0])
    );
    assert_eq!(store_module_tx_sanitize_policy_wake_label(0, true), Some([255, 0]));
    assert_eq!(store_module_tx_sanitize_policy_wake_label(1, true), Some([1, 0]));
    assert_eq!(store_module_tx_sanitize_policy_wake_label(2, false), Some([255, 0]));
    assert_eq!(store_module_tx_sanitize_policy_wake_label(99, false), Some([255, 0]));

    // 8..10. Bug Fixes #6 & #7: relayed actor, decision revision overflow, standalone usage
    assert!(store_module_tx_validate_relayed_actor(b"agent-1", b"agent-1", false));
    assert!(!store_module_tx_validate_relayed_actor(b"owner ", b"owner ", false));
    assert!(!store_module_tx_validate_relayed_actor(b"", b"", true));
    assert_eq!(store_module_tx_validate_relayed_decision_state(0, 0, false, true, 5, 5), 0);
    assert_eq!(
        store_module_tx_validate_relayed_decision_state(0, 0, false, false, 0, i64::MAX as u64),
        4
    );
    assert_eq!(
        store_module_tx_validate_standalone_usage(10, 20, 1, 2, 3, 4, 5, true, true, 0, false),
        (0, [0, 0])
    );
    assert_eq!(
        store_module_tx_validate_standalone_usage(10, 20, 1, 2, 3, 4, 5, false, false, 1, false),
        (0, [1, 1])
    );
    assert_eq!(
        store_module_tx_validate_standalone_usage(10, 20, i64::MAX, 1, 0, 0, 0, true, true, 0, false),
        (3, [0, 0])
    );

    // 11..16. module_migrations (Bug Fixes #8, #9, #10)
    assert!(store_module_mig_validate_module_id(b"demo_1-a"));
    assert!(!store_module_mig_validate_module_id(b"sqlite"));
    assert_eq!(store_module_mig_validate_versions(&[]), 0);
    assert_eq!(store_module_mig_validate_versions(&[1, 2, 5]), 0);
    assert_eq!(store_module_mig_validate_versions(&[0, 1]), 1);
    assert_eq!(store_module_mig_validate_versions(&[1, 1]), 2);
    assert_eq!(store_module_mig_validate_versions(&[2, 1]), 3);
    assert_eq!(store_module_mig_check_downgrade(2, 2), 0);
    assert_eq!(store_module_mig_check_downgrade(1, 2), 1);
    assert_eq!(store_module_mig_check_downgrade(3, 2), 2);
    assert_eq!(store_module_mig_check_downgrade(-1, 2), 3);
    assert!(store_module_mig_diff_entry_allowed(b"demo", 0, b"demo_items", b"demo_items", false));
    assert!(!store_module_mig_diff_entry_allowed(b"demo", 0, b"demo_", b"demo_", false));
    assert!(!store_module_mig_diff_entry_allowed(b"sqlite", 0, b"sqlite_master", b"sqlite_master", false));
    assert!(!store_module_mig_diff_entry_allowed(b"demo", 2, b"demo_trig", b"agents", false));
    assert!(store_module_mig_core_fk_allowed(b"demo", b"demo_items", b"agents"));
    assert!(!store_module_mig_core_fk_allowed(b"demo", b"agents", b"demo_items"));
    assert_eq!(store_module_mig_count_pending(&[], 0), (0, 0));
    assert_eq!(store_module_mig_count_pending(&[1, 2, 5], 1), (0, 2));
    assert_eq!(store_module_mig_count_pending(&[], 1), (4, 0));
    assert_eq!(store_module_mig_count_pending(&[1, 2], -1), (5, 0));

    // 17..21. session_preferences (canonical AgentKind: 0=PersonalAssistant, 1=ProjectOrchestrator, 2=Worker, 3=Ephemeral)
    assert!(store_session_pref_is_uuid(uuid_lo));
    assert!(!store_session_pref_is_uuid(uuid_hi));
    assert!(store_session_pref_auto_end_minutes_valid(1440));
    assert!(!store_session_pref_auto_end_minutes_valid(1441));
    assert!(store_session_pref_worker_eligible(2, false, true, true));
    assert!(!store_session_pref_worker_eligible(1, false, true, true));
    assert!(!store_session_pref_worker_eligible(0, false, true, true));
    assert!(store_session_pref_validate_draft_pair(uuid_lo, new_uuid_lo));
    assert!(!store_session_pref_validate_draft_pair(uuid_hi, new_uuid_lo));
    assert_eq!(store_session_pref_should_clear_pending(false, true, 0), 1);
    assert_eq!(store_session_pref_should_clear_pending(false, true, 10), 2);
    assert_eq!(store_session_pref_should_clear_pending(false, true, 1441), 3);

    // ── Part A4..A8: scoped_read (22..30), agent_setup (31..34), knowledge (35..42), worktrees (43..49), prepared & ops (50..56) ──
    // 22..30. Bug Fixes #11, #12, #13, #14
    assert!(store_scoped_mem_validate_internal_id(b"proj-1"));
    assert!(!store_scoped_mem_validate_internal_id(b"proj\n1"));
    assert!(!store_scoped_mem_validate_internal_id("a\u{0085}b".as_bytes()));
    assert!(store_scoped_mem_agent_row_valid(b"worker", b"project", true, 0, true));
    assert!(!store_scoped_mem_agent_row_valid(b"worker", b"project", true, -1, true));
    assert!(store_scoped_mem_conv_row_valid(true, true, true, true, true, 0, true, true, true));
    assert_eq!(store_scoped_vfs_classify_open_flags(0x100), 0);
    assert_eq!(store_scoped_vfs_classify_open_flags(0x80000), 1);
    assert_eq!(store_scoped_vfs_classify_open_flags(0x100 | 0x80000), 2);
    assert_eq!(store_scoped_vfs_classify_open_flags(-1), 2);
    assert!(!store_scoped_vfs_is_extra_pager(0x100, false));
    assert!(store_scoped_vfs_is_extra_pager(0x100, true));
    assert!(store_scoped_vfs_is_extra_pager(0x4000, false));
    assert_eq!(store_scoped_vfs_next_serial(1), Some(2));
    assert_eq!(store_scoped_vfs_next_serial(0), None);
    assert_eq!(store_scoped_vfs_next_serial(u64::MAX), None);
    assert!(store_scoped_vfs_io_methods_valid(true, 3, true, true, true, true, true));
    assert!(!store_scoped_vfs_io_methods_valid(true, 3, false, true, true, true, true));
    assert!(store_scoped_vfs_file_control_allowed(true, 1));
    assert!(!store_scoped_vfs_file_control_allowed(true, 3));
    assert!(store_scoped_vfs_measure_check(true, true, true, true, true, 0, true, 4096, 4096, 8192));
    assert!(!store_scoped_vfs_measure_check(true, true, true, false, false, 0, true, 0, 0, -1));

    // 31..34. agent_setup (canonical MemoryMode 0..=4; canonical NewWork 0=Role,1=Ticket,2=Team)
    assert!(store_agent_setup_effective_ask_user(true, true, false, true));
    assert!(!store_agent_setup_effective_ask_user(false, true, true, true));
    assert_eq!(store_agent_setup_effective_memory_mode(false, 2, 4), 4);
    assert_eq!(store_agent_setup_effective_memory_mode(false, 2, 99), 1);
    assert_eq!(store_agent_setup_browser_if_readable(false, false, true), 0);
    assert_eq!(store_agent_setup_browser_if_readable(false, false, false), 2);
    assert_eq!(store_agent_setup_new_work_dispatch(0, 0), 1);
    assert_eq!(store_agent_setup_new_work_dispatch(1, 0), 2);
    assert_eq!(store_agent_setup_new_work_dispatch(1, 1), 0);
    assert_eq!(store_agent_setup_new_work_dispatch(2, 0), 0);

    // 35..42. knowledge (Bug Fixes #15, #16, #17, #18)
    assert_eq!(store_knowledge_validate_prompt_fields(b"   ", b"Body", false), 1);
    assert_eq!(store_knowledge_validate_prompt_fields(b"Title", b"\t", false), 2);
    assert_eq!(store_knowledge_validate_skill_fields(b"   ", false), 1);
    assert_eq!(store_knowledge_check_revision_match(false, 0, i64::MAX as u64), 2);
    assert_eq!(store_knowledge_note_title_span(b"\t  Hello  \n", 0), (0, [3, 8]));
    assert_eq!(store_knowledge_note_title_span(b"Hello\nWorld", 0), (2, [0, 0]));
    assert_eq!(store_knowledge_note_title_span(&[b'a'; 201], 0), (4, [0, 0]));
    assert_eq!(store_knowledge_note_title_span(&[b'a'; 201], 220), (0, [0, 201]));
    assert_eq!(store_knowledge_note_edit_guard(false, false, false, true, false, true, 1, 1, true, true), 5);
    assert_eq!(store_knowledge_note_delete_guard(true, true, 1, 1), 1);
    assert_eq!(store_knowledge_note_archive_timestamp(true, true, 100, 200), (1, 100));
    assert_eq!(store_knowledge_note_archive_timestamp(true, false, 0, (i64::MAX as u64) + 1), (2, 0));
    assert_eq!(store_knowledge_library_agent_secret_guard(true, false), 2);

    // 43..49. worktrees (Bug Fixes #19, #20)
    assert_eq!(store_worktree_merge_result_outcome(0, true), 0);
    assert_eq!(store_worktree_merge_result_outcome(9, false), 255);
    assert!(store_worktree_can_merge_now(1, false, false));
    assert!(store_worktree_reserve_removal_allowed(true, true, 0, false, false, false, false));
    assert!(store_worktree_validate_ack(true, true, 0, false, 3, false, false, false, false, false, false, true, true));
    assert!(!store_worktree_validate_ack(true, true, 0, false, 4, false, false, false, false, false, false, true, true));
    assert!(store_worktree_ack_receipt_matches(true, false, true, true, b"refs/heads/feat", b"feat", b"refs/heads/main", true, b"main", false, true, true));
    assert!(!store_worktree_ack_receipt_matches(true, false, true, true, b"refs/heads/feat", b"feat", b"refs/heads/", false, b"", true, true, true));
    assert!(store_worktree_setup_arm_cas_ok(0, 2, false, true, true, true, true, 0, false));
    assert_eq!(store_worktree_setup_settle_cas_ok(2, true, true, true, 5, 5, true, true, false, false), Some(3));
    assert_eq!(store_worktree_setup_settle_cas_ok(2, false, false, false, u64::MAX, 0, false, false, false, false), None);

    // 50..56. prepared & ops (Bug Fixes #21, #22)
    assert!(!store_prepared_message_body_valid(b"   ", 0));
    assert!(store_prepared_message_body_valid(b"   ", 1));
    assert_eq!(store_prepared_can_send_due(false, false, true, 100, 100, false), 2);
    assert_eq!(store_prepared_reader_allowed(true, false, false, true, false), 4);
    assert!(store_ownership_state_is_blocking(99, true));
    assert!(!store_ownership_state_is_blocking(3, false));
    assert_eq!(store_ownership_stage_crash_bound(false, 0, true, 900, 100), Some(900));
    assert_eq!(store_ownership_stage_crash_bound(false, 0, true, (i64::MAX as u64) + 1, 100), None);
    assert!(store_ownership_transition_allowed(0, 1));
    assert!(!store_ownership_transition_allowed(3, 1));
    assert!(store_runs_guards_restore_eligible(true, false, true, true, true));

    // ── Part B1..B4: mcp (57..80) & secret_vault (81..86) ──
    assert_eq!(engine_mcp_catalog_tool_place(b"capabilities_get", false), Some([0, 0]));
    assert_eq!(engine_mcp_catalog_tool_place(b"team_delete", false), Some([3, 7]));
    assert!(engine_mcp_catalog_is_always_load(b"tools_more"));
    // Bug Fix #23: most == 0 returns 0 shown tools
    assert_eq!(engine_mcp_catalog_program_split(10, true, 0), Some([0, 0, 0, 10]));
    assert_eq!(engine_mcp_catalog_program_split(10, true, 5), Some([4, 1, 1, 6]));
    assert_eq!(engine_mcp_catalog_first_sentence_end(b"First... Second."), Some(5));
    assert_eq!(engine_mcp_catalog_caller_redaction_flags(2, false), 3);
    assert_eq!(engine_mcp_catalog_caller_redaction_flags(1, true), 0);
    assert!(engine_mcp_catalog_is_only_assistant_tool(b"projects_list"));
    assert_eq!(engine_mcp_catalog_assistant_reach(b"backlog_get"), 1);
    assert_eq!(engine_mcp_catalog_why_out_of_reach(0, b"team_complete_step"), 2);
    assert_eq!(engine_mcp_catalog_why_out_of_reach(2, b"projects_list"), 1);

    assert_eq!(engine_mcp_memory_dispatch_op(b"memory_save"), 3);
    assert_eq!(engine_mcp_memory_read_access_gate(false, false, 0, 1, false, false), 1);
    assert_eq!(engine_mcp_memory_read_access_gate(true, true, 4, 4, true, true), 3);
    // Bug Fix #24: Inherit(0)/Off(1)/Read(3) fail closed; Ask(2)/Write(4) permit writes
    assert_eq!(engine_mcp_memory_consent_mode(0, false, false), 4);
    assert_eq!(engine_mcp_memory_consent_mode(1, false, false), 4);
    assert_eq!(engine_mcp_memory_consent_mode(3, false, false), 4);
    assert_eq!(engine_mcp_memory_consent_mode(2, true, true), 2);
    assert_eq!(engine_mcp_memory_consent_mode(4, false, false), 0);
    assert_eq!(engine_mcp_memory_validate_mode(b"move", true), 4);
    // Bug Fix #25: move rejects restore/find/content/cue; restore rejects find/content/cue
    assert_eq!(engine_mcp_memory_validate_save_args(4, false, false, false, true, true), 7);
    assert_eq!(engine_mcp_memory_validate_save_args(4, false, true, false, true, false), 7);
    assert_eq!(engine_mcp_memory_validate_save_args(1, false, true, false, false, true), 7);
    assert_eq!(engine_mcp_memory_validate_save_args(1, false, false, false, false, true), 8);
    assert_eq!(engine_mcp_memory_reconcile_cas(true, 9, true, true, true, 9), (0, 9));
    assert_eq!(engine_mcp_memory_reconcile_cas(true, 9, true, false, false, 0), (1, 0));
    assert!(engine_mcp_memory_saved_includes_version(1));
    assert!(engine_mcp_memory_saved_includes_version(4));
    assert!(!engine_mcp_memory_saved_includes_version(2));

    assert_eq!(engine_mcp_knowledge_validate_show(b"deleted", 1), 1);
    assert_eq!(engine_mcp_knowledge_withheld_kind(true, true), 1);
    assert!(engine_mcp_knowledge_prompt_scope_allowed(1, true, true));
    // Bug Fix #26: underflow-safe toolkit hidden count
    assert_eq!(engine_mcp_knowledge_toolkit_hidden_count(5, 3), Some(2));
    assert_eq!(engine_mcp_knowledge_toolkit_hidden_count(2, 5), None);
    assert_eq!(engine_mcp_knowledge_lesson_note_kind(b"accepted", 2, false), (2, 1));
    assert_eq!(engine_mcp_commands_dispatch_op(b"commands_run", true), 254);
    assert_eq!(engine_mcp_commands_visible_run_allowed(true, false, false, false), 3);
    assert_eq!(engine_mcp_commands_mutate_guard(true, true, 1, true, false, false), 4);
    // Bug Fix #27: folder name rejects backslash, control, ..
    assert!(engine_mcp_commands_validate_folder_name(b"Backend"));
    assert!(!engine_mcp_commands_validate_folder_name(b"a\\b"));
    assert!(!engine_mcp_commands_validate_folder_name(b".."));

    // Bug Fix #28 & #29: vault_key_id & ARV3 envelope
    assert!(engine_vault_validate_key_id(b"global::API_KEY"));
    assert!(engine_vault_validate_key_id(b"module:demo:TOKEN"));
    assert!(!engine_vault_validate_key_id(b"global::a:b"));
    assert!(!engine_vault_validate_key_id(b"global:p1:API_KEY"));
    assert!(!engine_vault_validate_key_id(b"module:sqlite:TOKEN"));
    assert!(engine_vault_keychain_status_available(0, 3));
    assert_eq!(engine_vault_keychain_item_found(-25300), 0);
    assert_eq!(engine_vault_keychain_creation_error(-25299), 1);
    assert!(engine_vault_cipher_is_current_envelope(
        b"ARV3:00112233445566778899aabbccddeeff00112233445566778899aabb"
    ));
    assert!(!engine_vault_cipher_is_current_envelope(b"ARV3:short"));
    assert_eq!(engine_vault_finish_change_action(false, 0, false, false), 0);

    // ── Part B5..B8: state (87..95), notices (96..101), fixture (102..106), ops (107..112) ──
    assert_eq!(engine_state_awake_for_work(true, 0), 3);
    assert_eq!(engine_state_awake_for_work(false, 1), 2);
    assert_eq!(engine_state_awake_for_work(false, 0), 1);
    assert!(engine_state_is_local_window(0, true));
    assert!(!engine_state_is_local_window(1, true));
    assert_eq!(engine_state_grace_event_kind(true, 1, 0), 1);
    assert_eq!(engine_state_grace_event_kind(true, 0, 1), 2);
    assert_eq!(engine_state_grace_event_kind(true, 3, 1), 0);
    // Bug Fix #30: usize::MAX refcount overflow guarded
    assert_eq!(engine_state_sse_conn_refcount_step(usize::MAX, true), (3, 0));
    assert_eq!(engine_state_journal_drop_actions(5, 5, 6), 3);
    assert_eq!(engine_state_run_silence_threshold_ms(true), 60_000);
    assert_eq!(engine_state_run_silence_threshold_ms(false), 900_000);
    // Bug Fix #31: saturating silence ends_at_ms
    assert_eq!(
        engine_state_run_silence_check(u64::MAX - 15, u64::MAX, 10, true, 100),
        (2, u64::MAX)
    );
    assert_eq!(engine_state_background_kind_to_process(2), 2);
    assert_eq!(engine_state_background_title_span(b"  hello  "), Some([2, 7]));

    // Bug Fix #32: backward clock rejected in Offer::is_open
    assert!(engine_notice_offer_is_open(1_000, 60_999));
    assert!(!engine_notice_offer_is_open(5_000, 4_999));
    assert_eq!(engine_notice_select_channel(true, true, false, false, false), 2);
    assert_eq!(engine_notice_event_project_mode(2), 2);
    assert!(!engine_notice_scope_allowed(false, true, false, false, false, false, false, true, false, false, false));
    assert_eq!(engine_notice_direct_rate_limit(true, 59_999), (1, 1));
    assert_eq!(engine_notice_direct_eligibility(false, true, true, 3), 1);

    // Bug Fixes #33 & #34: outside_fixture admit & release overflow guards
    assert_eq!(engine_fixture_advance_generation(false, 0), Some(1));
    assert_eq!(engine_fixture_advance_generation(false, u64::MAX), None);
    assert!(engine_fixture_connect_allowed(true, false, false, true, true));
    assert!(engine_fixture_approval_valid(true, true, true, true, 10, 20));
    assert_eq!(engine_fixture_admit_step(true, 0, 0, 0, 0, true, true), (0, [0, 0, 0]));
    assert_eq!(engine_fixture_admit_step(true, 1, 1, 0, 0, true, true), (4, [2, 0, 1]));
    assert_eq!(engine_fixture_release_step(true, 0, u64::MAX, true, true, true, 10, 20, true, true, true), 1);
    assert_eq!(engine_fixture_release_step(true, 2, 1, true, true, true, 10, 20, true, true, true), 0);

    // ops launch / restore / receipt
    assert_eq!(engine_ops_launch_can_start(true, 1, true), 1);
    assert_eq!(engine_ops_launch_shell_end_map(0, false, 0), Some([3, 0, 0, 1]));
    assert_eq!(engine_ops_launch_shell_end_map(3, true, 0), Some([1, 1, 0, 0]));
    assert_eq!(engine_ops_launch_shell_end_map(4, true, 1), Some([2, 1, 1, 0]));
    assert_eq!(engine_ops_restore_revalidate_gate(false, false, true, true, true, true, false, true, true, false, true), 7);
    assert!(engine_ops_receipt_is_retryable_store_err(0));
    assert!(!engine_ops_receipt_is_retryable_store_err(1));
    assert!(engine_ops_receipt_is_retryable_store_err(2));
    assert!(engine_ops_receipt_is_retryable_store_err(12));
    assert!(!engine_ops_receipt_is_retryable_store_err(5));
    assert_eq!(engine_ops_receipt_retry_step(true, 0, false), (1, [2, 50, 1]));
    assert_eq!(engine_ops_receipt_retry_step(true, 4, false), (2, [3, 10_000, 4]));
    assert_eq!(engine_ops_receipt_annotate_terminal(true, 99, false, true), 3);
}

#[test]
fn batch26_bugfixes_abi_v29_parity() {
    use aq_kova_bridge::*;
    assert_eq!(abi_version(), 29);
    assert_eq!(EXPECTED_ABI_VERSION, 29);

    // ── Ticket #144: setsid / detached worker subprocess orphan cleanup ──────────────────────
    assert!(runtime_provenance_key_valid(b"AQ_EXEC_TOKEN"));
    assert!(runtime_provenance_key_valid(b"_k0"));
    assert!(!runtime_provenance_key_valid(b""));
    assert!(!runtime_provenance_key_valid(b"9KEY"));
    assert!(!runtime_provenance_key_valid(b"AQ=KEY"));
    assert!(!runtime_provenance_key_valid(b"AQ\0KEY"));
    assert!(runtime_provenance_key_valid(&[b'A'; 64]));
    assert!(!runtime_provenance_key_valid(&[b'A'; 65]));

    assert!(runtime_provenance_token_valid(b"0123456789abcdef"));
    assert!(runtime_provenance_token_valid(b"Run_Token-2026_AZaz09"));
    assert!(runtime_provenance_token_valid(&[b'z'; 64]));
    assert!(!runtime_provenance_token_valid(&[b'z'; 15]));
    assert!(!runtime_provenance_token_valid(&[b'z'; 65]));
    assert!(!runtime_provenance_token_valid(b"012345678=abcdef"));
    assert!(!runtime_provenance_token_valid(b"012345678\0abcdef"));
    assert!(!runtime_provenance_token_valid(b"012345678 abcdef"));
    assert!(!runtime_provenance_token_valid(b"012345678\nabcdef"));

    let key = b"AQ_EXEC_TOKEN";
    let tok = b"exec_token_12345678";
    let env_exact = b"\0PATH=/usr/bin\0\0AQ_EXEC_TOKEN=exec_token_12345678\0HOME=/tmp\0";
    assert!(runtime_environ_has_provenance_cookie(env_exact, key, tok));
    // Missing trailing NUL still matches exact final entry
    assert!(runtime_environ_has_provenance_cookie(
        b"FOO=bar\0AQ_EXEC_TOKEN=exec_token_12345678",
        key,
        tok
    ));
    // Substring / prefix / suffix mismatches MUST NOT match
    assert!(!runtime_environ_has_provenance_cookie(
        b"XAQ_EXEC_TOKEN=exec_token_12345678\0",
        key,
        tok
    ));
    assert!(!runtime_environ_has_provenance_cookie(
        b"AQ_EXEC_TOKEN_2=exec_token_12345678\0",
        key,
        tok
    ));
    assert!(!runtime_environ_has_provenance_cookie(
        b"AQ_EXEC_TOKEN=exec_token_123456789\0",
        key,
        tok
    ));
    assert!(!runtime_environ_has_provenance_cookie(
        b"WRAP=AQ_EXEC_TOKEN=exec_token_12345678\0",
        key,
        tok
    ));
    assert!(!runtime_environ_has_provenance_cookie(
        b"AQ_EXEC_TOKEN=short\0",
        key,
        b"short"
    ));

    // Process cleanup match invariants
    assert_eq!(
        runtime_process_cleanup_match(
            500, 100, 101, 102, 500, 400, 400, false, true, 100_500, 100_000, 110_000
        ),
        1
    );
    assert_eq!(
        runtime_process_cleanup_match(
            600, 100, 101, 102, 600, 600, 400, true, true, 105_000, 100_000, 110_000
        ),
        2
    );
    // Bystander without cookie or self/init/own_pgid/own_sid -> Skip (0)
    assert_eq!(
        runtime_process_cleanup_match(
            601, 100, 101, 102, 601, 601, 400, false, true, 105_000, 100_000, 110_000
        ),
        0
    );
    for (pid, pgid, sid) in [
        (0, 400, 400),
        (1, 400, 400),
        (-1, 400, 400),
        (100, 400, 400),
        (101, 400, 400),
        (102, 400, 400),
        (500, 101, 400),
        (500, 400, 102),
        (500, 100, 400),
        (500, 102, 400),
        (500, 400, 100),
        (500, 400, 101),
        (500, 1, 400),
        (500, 400, 1),
    ] {
        assert_eq!(
            runtime_process_cleanup_match(
                pid, 100, 101, 102, pgid, sid, 400, true, true, 100_500, 100_000, 110_000
            ),
            0,
            "self/init protection failed for pid={pid} pgid={pgid} sid={sid}"
        );
    }
    // Syscall error sentinels (own_* <= 0) MUST fail closed
    for (opid, opgid, osid) in [(0, 101, 102), (-1, 101, 102), (100, 0, 102), (100, -1, 102), (100, 101, 0), (100, 101, -1)] {
        assert_eq!(
            runtime_process_cleanup_match(
                500, opid, opgid, osid, 500, 400, 400, true, true, 100_500, 100_000, 110_000
            ),
            0,
            "own_* <= 0 must fail closed"
        );
        assert!(
            !runtime_process_cleanup_can_signal_group(500, opid, opgid, osid),
            "can_signal_group must fail closed on own_* <= 0"
        );
    }
    // Missing start time or outside [origin - 10s, max(origin, max_end) + 60s] -> Skip
    assert_eq!(
        runtime_process_cleanup_match(
            500, 100, 101, 102, 500, 400, 400, true, false, 100_500, 100_000, 110_000
        ),
        0
    );
    assert_eq!(
        runtime_process_cleanup_match(
            500, 100, 101, 102, 500, 400, 400, true, true, 89_999, 100_000, 110_000
        ),
        0
    );
    assert_eq!(
        runtime_process_cleanup_match(
            500, 100, 101, 102, 500, 400, 400, true, true, 170_001, 100_000, 110_000
        ),
        0
    );
    // Overflow safety near 0 and u64::MAX
    assert_eq!(
        runtime_process_cleanup_match(500, 100, 101, 102, 500, 400, 400, false, true, 0, 500, 500),
        1
    );
    assert_eq!(
        runtime_process_cleanup_match(
            500,
            100,
            101,
            102,
            500,
            400,
            400,
            false,
            true,
            u64::MAX,
            u64::MAX - 10,
            u64::MAX
        ),
        1
    );
    // Invalid target_sid NEVER returns 1
    for bad_target in [-1, 0, 1, 100, 101, 102] {
        assert_ne!(
            runtime_process_cleanup_match(
                500, 100, 101, 102, 500, 500, bad_target, false, true, 100_500, 100_000, 110_000
            ),
            1
        );
    }
    assert!(runtime_process_cleanup_can_signal_group(500, 100, 101, 102));
    assert!(!runtime_process_cleanup_can_signal_group(-1, 100, 101, 102));
    assert!(!runtime_process_cleanup_can_signal_group(0, 100, 101, 102));
    assert!(!runtime_process_cleanup_can_signal_group(1, 100, 101, 102));
    assert!(!runtime_process_cleanup_can_signal_group(101, 100, 101, 102));

    assert_eq!(runtime_process_cleanup_settlement(0, 0, true), 0);
    assert_eq!(runtime_process_cleanup_settlement(0, 0, false), 1);
    assert_eq!(runtime_process_cleanup_settlement(3, 0, false), 1);
    assert_eq!(runtime_process_cleanup_settlement(1, 0, true), 2);
    assert_eq!(runtime_process_cleanup_settlement(0, 1, true), 2);

    // ── Ticket #145: team_cancel_run ticket transition & notification ─────────────────────────
    assert_eq!(TeamRunState::Cancelled as u8, 5);
    assert_eq!(
        store_team_cancel_ticket_transition(5, true, false, false, true, true),
        1
    );
    assert_eq!(
        store_team_cancel_ticket_transition(5, true, false, false, false, true),
        2
    );
    assert_eq!(
        store_team_cancel_ticket_transition(5, true, false, false, false, false),
        0
    );
    for non_cancel in [0u8, 1, 2, 3, 4, 6, 7, 255] {
        assert_eq!(
            store_team_cancel_ticket_transition(non_cancel, true, false, false, true, true),
            0
        );
    }
    assert_eq!(
        store_team_cancel_ticket_transition(5, false, false, false, true, true),
        0
    );
    assert_eq!(
        store_team_cancel_ticket_transition(5, true, true, false, true, true),
        0
    );
    assert_eq!(
        store_team_cancel_ticket_transition(5, true, false, true, true, true),
        0
    );

    assert_eq!(store_team_cancel_ticket_transition_seq(9, true), Some(10));
    assert_eq!(store_team_cancel_ticket_transition_seq(9, false), Some(9));
    assert_eq!(
        store_team_cancel_ticket_transition_seq(i64::MAX as u64 - 1, true),
        Some(i64::MAX as u64)
    );
    assert_eq!(
        store_team_cancel_ticket_transition_seq(i64::MAX as u64, false),
        Some(i64::MAX as u64)
    );
    assert_eq!(
        store_team_cancel_ticket_transition_seq(i64::MAX as u64, true),
        None
    );
    assert_eq!(
        store_team_cancel_ticket_transition_seq(i64::MAX as u64 + 1, false),
        None
    );
    assert_eq!(store_team_cancel_ticket_transition_seq(u64::MAX, true), None);
    assert_eq!(
        store_team_cancel_ticket_transition_seq(u64::MAX, false),
        None
    );
    assert!(store_team_cancel_should_notify_interrupted(true, false, false));
    assert!(store_team_cancel_should_notify_interrupted(false, true, false));
    assert!(store_team_cancel_should_notify_interrupted(false, false, true));
    assert!(!store_team_cancel_should_notify_interrupted(false, false, false));

    // ── Ticket #146: run_incident anti-spam, silence, prompt sanitizer, context flags ───────
    assert_eq!(store_run_incident_last_wake_effective_state(0, false, 0, false), 0);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 0, false), 1);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 1, false), 1);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 2, false), 1);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 3, false), 2);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 4, false), 3);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 5, false), 3);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 6, false), 3);
    assert_eq!(store_run_incident_last_wake_effective_state(2, false, 0, true), 2);
    assert_eq!(store_run_incident_last_wake_effective_state(3, false, 0, true), 2);
    assert_eq!(store_run_incident_last_wake_effective_state(1, true, 4, true), 2);
    assert_eq!(store_run_incident_last_wake_effective_state(0, false, 0, true), 2);
    assert_eq!(store_run_incident_last_wake_effective_state(3, false, 0, false), 3);
    assert_eq!(store_run_incident_last_wake_effective_state(255, false, 0, false), 255);
    assert_eq!(store_run_incident_last_wake_effective_state(77, false, 0, false), 2);

    assert_eq!(
        core_run_incident_can_deliver_v2(1, 0, false, 255, false, false, 0, 1_000_000),
        1
    );
    // Recovered (8) and invalid (>8) NEVER deliver
    assert_eq!(
        core_run_incident_can_deliver_v2(8, 0, true, 255, false, false, 0, 1_000_000),
        0
    );
    assert_eq!(
        core_run_incident_can_deliver_v2(99, 0, true, 255, false, false, 0, 1_000_000),
        0
    );
    // Anti-spam: Queued / Claimed(Completed) / Cancelled / Acknowledged -> Skip (0)
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 1, false, 0, false, true, 1_000, 9_999_999),
        0
    );
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 1, false, 1, false, true, 1_000, 9_999_999),
        0
    );
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 1, false, 2, false, true, 1_000, 9_999_999),
        0
    );
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 1, false, 3, true, true, 1_000, 9_999_999),
        0
    );
    // Failed wake redelivery respects 300_000 ms cooldown & budget < 3
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 1, false, 3, false, true, 1_000, 300_999),
        0
    );
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 1, false, 3, false, true, 1_000, 301_000),
        3
    );
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 3, false, 3, false, true, 1_000, 9_999_999),
        0
    );
    // Seat handover resets budget
    assert_eq!(
        core_run_incident_can_deliver_v2(1, 3, true, 1, true, true, 1_000, 1_001),
        2
    );

    // Silence with active tool patience
    assert!(!engine_run_incident_silence_is_no_progress(
        500, 1_000, 60_000, false, 0, 0
    ));
    assert!(!engine_run_incident_silence_is_no_progress(
        1_000_000, 1_000, 900_000, true, 1_000, 1_800_000
    ));
    assert!(engine_run_incident_silence_is_no_progress(
        1_801_000, 1_000, 900_000, true, 1_000, 1_800_000
    ));
    assert!(engine_run_incident_silence_is_no_progress(
        901_000, 1_000, 900_000, false, 0, 1_800_000
    ));

    // Prompt sanitizer: UTF-8 boundary, bidi/BOM/control stripping, whitespace collapsing
    assert_eq!(
        store_run_incident_prompt_sanitize_label("  Worker\n\t#42\r\n  ".as_bytes(), 64),
        Some("Worker #42".to_string())
    );
    assert_eq!(
        store_run_incident_prompt_sanitize_label(
            "Alice\u{202E}\u{FEFF}\u{200B}\x00\x1bBob".as_bytes(),
            64
        ),
        Some("AliceBob".to_string())
    );
    // Never splits 2-byte or 4-byte UTF-8 scalars
    assert_eq!(
        store_run_incident_prompt_sanitize_label("Fix café 🚀".as_bytes(), 8),
        Some("Fix caf".to_string())
    );
    assert_eq!(
        store_run_incident_prompt_sanitize_label("Fix café 🚀".as_bytes(), 9),
        Some("Fix café".to_string())
    );
    assert_eq!(
        store_run_incident_prompt_sanitize_label(&[0xFF, b'a'], 16),
        None
    );

    assert_eq!(store_run_incident_context_flags(false, false, false), 0);
    assert_eq!(store_run_incident_context_flags(true, true, true), 7);
    assert_eq!(store_run_incident_context_flags(true, false, true), 5);

    // ── Ticket #147: team_complete_step superseded mail & blocker scanner ───────────────────
    assert!(store_team_step_mail_is_superseded(
        2, 1_000, 10, true, true, 1_500, 1, true
    ));
    // Same millisecond: strictly greater SQLite rowid/seq supersedes; <= fails closed (S-11)
    assert!(store_team_step_mail_is_superseded(
        2, 1_000, 10, true, true, 1_000, 11, true
    ));
    assert!(!store_team_step_mail_is_superseded(
        2, 1_000, 10, true, true, 1_000, 10, true
    ));
    assert!(!store_team_step_mail_is_superseded(
        2, 1_000, 10, true, true, 1_000, 9, true
    ));
    assert!(!store_team_step_mail_is_superseded(
        1, 1_000, 10, true, true, 1_500, 11, true
    ));
    assert!(!store_team_step_mail_is_superseded(
        2, 1_000, 10, false, true, 1_500, 11, true
    ));
    assert!(!store_team_step_mail_is_superseded(
        2, 1_000, 10, true, true, 999, 99, true
    ));
    assert!(!store_team_step_mail_is_superseded(
        2, 1_000, 10, true, true, 1_500, 11, false
    ));

    assert_eq!(
        store_team_step_mail_first_blocker(&[2, 3, 2, 1], &[1, 0, 1, 1], &[1, 0, 0, 1]),
        (1, 2)
    );
    assert_eq!(
        store_team_step_mail_blocker_count(&[2, 3, 2, 1], &[1, 0, 1, 1], &[1, 0, 0, 1]),
        (1, [2, 2])
    );
    assert_eq!(
        store_team_step_mail_first_blocker(&[2, 3], &[1, 0], &[1, 0]),
        (0, 0)
    );
    assert_eq!(
        store_team_step_mail_blocker_count(&[2, 3], &[1, 0], &[1, 0]),
        (0, [0, 0])
    );
    // Mismatched lengths & corrupt MailStatus fail closed with 2
    assert_eq!(
        store_team_step_mail_first_blocker(&[2], &[1, 0], &[1, 0]),
        (2, 0)
    );
    assert_eq!(
        store_team_step_mail_blocker_count(&[2, 6], &[1, 0], &[1, 0]),
        (2, [0, 0])
    );

    // ── Ticket #148: trigger_tick bounded Store lock hold ───────────────────────────────────
    assert_eq!(store_ephemeral_close_batch_limit(0, 16), 0);
    assert_eq!(store_ephemeral_close_batch_limit(5, 0), 5);
    assert_eq!(store_ephemeral_close_batch_limit(100, 0), 16);
    assert_eq!(store_ephemeral_close_batch_limit(100, 64), 16);
    assert_eq!(store_ephemeral_close_batch_limit(100, 7), 7);

    assert_eq!(store_ephemeral_close_pass_budget_ms(0), 25);
    assert_eq!(store_ephemeral_close_pass_budget_ms(1), 5);
    assert_eq!(store_ephemeral_close_pass_budget_ms(30), 30);
    assert_eq!(store_ephemeral_close_pass_budget_ms(500), 100);

    assert!(engine_trigger_tick_should_yield_store(0, 0, 0, 25));
    assert!(engine_trigger_tick_should_yield_store(16, 16, 1, 25));
    assert!(engine_trigger_tick_should_yield_store(2, 16, 25, 25));
    assert!(!engine_trigger_tick_should_yield_store(2, 16, 24, 25));
    assert!(engine_trigger_tick_should_yield_store(2, 16, 0, 0));
    assert!(engine_trigger_tick_should_yield_store(2, 16, 100, 0));

    assert!(engine_trigger_tick_next_pass_needed(16, 16, 0, 4));
    assert!(!engine_trigger_tick_next_pass_needed(16, 16, 4, 4));
    assert!(!engine_trigger_tick_next_pass_needed(15, 16, 0, 4));
    assert!(!engine_trigger_tick_next_pass_needed(0, 0, 0, 4));
}
