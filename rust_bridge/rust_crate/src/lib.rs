//! Safe Rust bindings over the Z3+cvc5-proved Kova `aq_bridge` C-ABI static library.

use std::ffi::c_char;

pub const EXPECTED_ABI_VERSION: u32 = 29;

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

        pub fn aq_bridge_default_tool_permission(kind_tag: u8, group_tag: u8) -> u8;
        pub fn aq_bridge_resolve_group_cascade(
            kind_tag: u8,
            archived: bool,
            group_tag: u8,
            layer_scopes: *const u8,
            layer_scopes_len: usize,
            layer_perms: *const u8,
            layer_perms_len: usize,
        ) -> u16;
        pub fn aq_bridge_merge_permission(base_tag: u8, layer_tag: u8) -> u8;
        pub fn aq_bridge_check_patch_transition(
            cur_tag: u8,
            exp_tag: u8,
            next_tag: u8,
            unlock_confirmed: bool,
            rev_matches: bool,
        ) -> u8;
        pub fn aq_bridge_is_group_allowed_with_limits(
            archived: bool,
            has_limits: bool,
            limits_allow_edits: bool,
            group_tag: u8,
            group_allowed: bool,
        ) -> bool;
        pub fn aq_bridge_validate_policy_mutation(actor_is_human: bool) -> bool;
        pub fn aq_bridge_core_tool_binding(
            trimmed: *const c_char,
            trimmed_len: usize,
            trimmed_bytes: *const u8,
            trimmed_bytes_len: usize,
        ) -> u8;

        pub fn aq_bridge_admit_automatic_trigger_launch(
            deleted: bool,
            enabled: bool,
            self_disarmed: bool,
            rev_matches: bool,
            source_rev_matches: bool,
            project_archived: bool,
            project_paused: bool,
            occasion_pre_resume: bool,
            has_active_run: bool,
        ) -> bool;

        pub fn aq_bridge_launch_reason(
            has_previous: bool,
            has_prev_version: bool,
            prev_version: *const c_char,
            prev_version_len: usize,
            stopped_cleanly: bool,
            current_version: *const c_char,
            current_version_len: usize,
        ) -> u8;

        pub fn aq_bridge_mark_falls(
            used_flags: *const u8,
            used_flags_len: usize,
            used_vals: *const u64,
            used_vals_len: usize,
            comp_flags: *const u8,
            comp_flags_len: usize,
            out_fell_flags: *mut u8,
            out_fell_flags_len: usize,
            out_fell_vals: *mut u64,
            out_fell_vals_len: usize,
        );

        pub fn aq_bridge_quota_window_kind_from_minutes(minutes: u64) -> u8;
        pub fn aq_bridge_quota_window_kind_duration_ms(kind_tag: u8) -> u64;
        pub fn aq_bridge_compute_backoff_ms(
            strikes: u32,
            has_retry_after: bool,
            retry_after_ms: u64,
        ) -> u64;
        pub fn aq_bridge_quota_poll_next_ms(
            asked_at_ms: u64,
            retry_at_ms: u64,
            is_local_cli: bool,
            has_reset: bool,
            reset_ms: u64,
            requested: bool,
            manual: bool,
        ) -> u64;

        pub fn aq_bridge_canonicalize_decimal_lexeme(
            raw: *const u8,
            raw_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> i32;

        pub fn aq_bridge_civil_from_days(
            days: i64,
            out_year: *mut i64,
            out_year_len: usize,
            out_md: *mut u32,
            out_md_len: usize,
        ) -> bool;
        pub fn aq_bridge_days_from_civil(
            year: i64,
            month: u32,
            day: u32,
            out_days: *mut i64,
            out_days_len: usize,
        ) -> bool;
        pub fn aq_bridge_days_in_month(year: i64, month: u32) -> u32;
        pub fn aq_bridge_weekday_from_days(days: i64) -> u8;
        pub fn aq_bridge_parse_civil_date_trimmed(
            trimmed: *const u8,
            trimmed_len: usize,
            out_year: *mut i64,
            out_year_len: usize,
            out_md: *mut u32,
            out_md_len: usize,
        ) -> bool;

        pub fn aq_bridge_work_what_differs(
            needs_has_workspace: bool,
            needs_workspace: *const c_char,
            needs_workspace_len: usize,
            needs_folder_tag: u8,
            needs_folder_ticket: *const c_char,
            needs_folder_ticket_len: usize,
            needs_has_limits: bool,
            limits_match: bool,
            needs_has_provider: bool,
            needs_provider: *const c_char,
            needs_provider_len: usize,
            talk_has_workspace: bool,
            talk_workspace: *const c_char,
            talk_workspace_len: usize,
            talk_has_folder_of: bool,
            talk_folder_of: *const c_char,
            talk_folder_of_len: usize,
            talk_has_provider: bool,
            talk_provider: *const c_char,
            talk_provider_len: usize,
        ) -> u8;

        pub fn aq_bridge_work_why_apart(
            needs_has_workspace: bool,
            needs_workspace: *const c_char,
            needs_workspace_len: usize,
            needs_folder_tag: u8,
            needs_folder_ticket: *const c_char,
            needs_folder_ticket_len: usize,
            needs_has_limits: bool,
            limits_match: bool,
            needs_has_provider: bool,
            needs_provider: *const c_char,
            needs_provider_len: usize,
            needs_is_fresh: bool,
            talk_has_workspace: bool,
            talk_workspace: *const c_char,
            talk_workspace_len: usize,
            talk_has_folder_of: bool,
            talk_folder_of: *const c_char,
            talk_folder_of_len: usize,
            talk_has_provider: bool,
            talk_provider: *const c_char,
            talk_provider_len: usize,
        ) -> u8;

        pub fn aq_bridge_library_text_check(
            kind_tag: u8,
            text: *const u8,
            text_len: usize,
            has_prev: bool,
            prev: *const u8,
            prev_len: usize,
            out_count: *mut usize,
            out_count_len: usize,
        ) -> u8;

        pub fn aq_bridge_refuse_arranging_agent(kind_tag: u8, in_team_run: bool) -> u8;
        pub fn aq_bridge_is_model_name_ascii(bytes: *const u8, bytes_len: usize) -> bool;
        pub fn aq_bridge_says_no_such_model_ascii(words: *const u8, words_len: usize) -> bool;
        pub fn aq_bridge_is_about_model_ascii(words: *const u8, words_len: usize) -> bool;

        pub fn aq_bridge_starts_a_command(prompt: *const u8, prompt_len: usize) -> bool;
        pub fn aq_bridge_is_program_command_ascii(text: *const u8, text_len: usize) -> bool;
        pub fn aq_bridge_must_stand_first_ascii(prompt: *const u8, prompt_len: usize) -> bool;

        pub fn aq_bridge_json_skip_ws(raw: *const u8, raw_len: usize, pos: usize) -> usize;
        pub fn aq_bridge_json_scan_string_end(
            raw: *const u8,
            raw_len: usize,
            start: usize,
            out_next: *mut usize,
            out_next_len: usize,
        ) -> bool;
        pub fn aq_bridge_json_scan_number_end(
            raw: *const u8,
            raw_len: usize,
            start: usize,
            out_next: *mut usize,
            out_next_len: usize,
        ) -> bool;
        pub fn aq_bridge_json_scan_literal_end(
            raw: *const u8,
            raw_len: usize,
            start: usize,
            out_next: *mut usize,
            out_next_len: usize,
        ) -> bool;
        pub fn aq_bridge_json_parse_hex4(raw: *const u8, raw_len: usize, pos: usize) -> i32;
        pub fn aq_bridge_is_js_safe_integer(raw: *const u8, raw_len: usize) -> bool;

        pub fn aq_bridge_http_is_allowed_host_for_port(
            host: *const u8,
            host_len: usize,
            bound_port: u16,
        ) -> bool;
        pub fn aq_bridge_http_is_allowed_origin_for_port(
            origin: *const u8,
            origin_len: usize,
            bound_port: u16,
        ) -> bool;
        pub fn aq_bridge_http_check_engine_middleware(
            has_host: bool,
            host: *const u8,
            host_len: usize,
            bound_port: u16,
            has_origin: bool,
            origin: *const u8,
            origin_len: usize,
            is_mutating: bool,
            is_post: bool,
            path: *const u8,
            path_len: usize,
            has_sec_fetch_site: bool,
            sec_fetch_site: *const u8,
            sec_fetch_site_len: usize,
            has_xrw_aq: bool,
            has_auth: bool,
            has_engine_token: bool,
        ) -> u8;
        pub fn aq_bridge_http_find_head_end(
            buf: *const u8,
            buf_len: usize,
            out_pos: *mut usize,
            out_pos_len: usize,
        ) -> bool;
        pub fn aq_bridge_http_classify_sse_line(line: *const u8, line_len: usize) -> u8;

        pub fn aq_bridge_setting_hold_at(kind_tag: u8, scope_tag: u8) -> u8;
        pub fn aq_bridge_refuse_setting_verdict(hold_is_none: bool, changed_by_tag: u8) -> u8;
        pub fn aq_bridge_needs_a_card_decision(
            changed_by_tag: u8,
            hold_is_led_by_it: bool,
            steers: bool,
            brake_loosened: bool,
        ) -> u8;
        pub fn aq_bridge_epic_at_once(has_wish: bool, wish: u32) -> u32;
        pub fn aq_bridge_epic_check_start(starts_at_ms: u64, now_ms: u64) -> u8;
        pub fn aq_bridge_is_specified_ascii(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_validate_reasoning_effort_ascii(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_validate_model_choice_ascii(
            has_provider: bool,
            provider: *const u8,
            provider_len: usize,
            has_model: bool,
            model: *const u8,
            model_len: usize,
        ) -> bool;
        pub fn aq_bridge_clip_turn_bounds(
            start_ms: u64,
            has_end: bool,
            end_ms: u64,
            from_ms: u64,
            to_ms: u64,
            out_pair: *mut u64,
            out_pair_len: usize,
        ) -> bool;
        pub fn aq_bridge_day_activity_add(
            in_out_state: *mut u64,
            in_out_state_len: usize,
            has_first_start: bool,
            start_ms: u64,
            end_ms: u64,
        ) -> bool;
        pub fn aq_bridge_day_activity_idle_until(
            has_first_start: bool,
            first_start_ms: u64,
            busy_ms: u64,
            until_ms: u64,
        ) -> u64;

        pub fn aq_bridge_http_constant_time_eq(
            a: *const u8,
            a_len: usize,
            b: *const u8,
            b_len: usize,
        ) -> bool;
        pub fn aq_bridge_http_extract_bearer_token_span(
            auth_val: *const u8,
            auth_val_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_http_extract_cookie_value_span(
            cookie_header: *const u8,
            cookie_header_len: usize,
            name: *const u8,
            name_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_http_is_session_active(now_ms: u64, expires_at_ms: u64) -> bool;
        pub fn aq_bridge_http_is_bootstrap_active(now_ms: u64, expires_at_ms: u64) -> bool;

        pub fn aq_bridge_path_validate_relative_cwd(cwd: *const u8, cwd_len: usize) -> u8;
        pub fn aq_bridge_path_validate_git_branch(
            branch: *const u8,
            branch_len: usize,
            out_bad_byte: *mut u8,
            out_bad_byte_len: usize,
        ) -> u8;
        pub fn aq_bridge_path_is_safe_workspace_rel(rel: *const u8, rel_len: usize) -> bool;

        pub fn aq_bridge_utf8_incomplete_tail_len(bs: *const u8, bs_len: usize) -> usize;
        pub fn aq_bridge_is_combining_accent_cp(cp: u32) -> bool;
        pub fn aq_bridge_is_unicode_alnum_cp(cp: u32) -> bool;
        pub fn aq_bridge_fold_ascii_lower_into(
            src: *const u8,
            src_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> usize;

        pub fn aq_bridge_trouble_kind_flags(tag: u8) -> u8;
        pub fn aq_bridge_validate_parent_assignment(
            is_self: bool,
            in_ancestors: bool,
            task_kind_tag: u8,
            parent_kind_tag: u8,
        ) -> u8;

        pub fn aq_bridge_parse_github_repository_span(
            origin: *const u8,
            origin_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_github_repository_lower_into(
            origin: *const u8,
            origin_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> usize;
        pub fn aq_bridge_merged_pr_destination(
            lane_tag: u8,
            is_epic: bool,
            agent_locked: bool,
            seq_matches: bool,
            in_done_col: bool,
            in_review_col: bool,
            held: bool,
            open_steps: bool,
            has_reviewer: bool,
            would_merge_locally: bool,
        ) -> u8;
        pub fn aq_bridge_pull_state_is_finished(state_tag: u8) -> bool;
        pub fn aq_bridge_pull_poll_interval_ms(failed: bool, checks_tag: u8) -> u64;
        pub fn aq_bridge_pull_changes_mask(
            now_state_tag: u8,
            now_review_tag: u8,
            now_activity: u64,
            now_conflict_tag: u8,
            now_checks_tag: u8,
            old_review_tag: u8,
            old_activity: u64,
            old_conflict_tag: u8,
            old_checks_tag: u8,
            commit_changed: bool,
        ) -> u8;

        pub fn aq_bridge_later_start_check_horizon(at_ms: u64, now_ms: u64) -> u8;
        pub fn aq_bridge_later_start_is_ahead(starts_at_ms: u64, now_ms: u64) -> bool;
        pub fn aq_bridge_later_start_ahead_duration(
            left_ms: u64,
            out_count: *mut u64,
            out_count_len: usize,
        ) -> u8;
        pub fn aq_bridge_ticket_time_needs_program(
            has_come: bool,
            has_held_by: bool,
            held_is_program: bool,
        ) -> bool;
        pub fn aq_bridge_ticket_time_begins_at_ms(
            at_ms: u64,
            has_come: bool,
            has_held_by: bool,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_refuse_later_start(task_kind_tag: u8, is_col_todo: bool) -> u8;
        pub fn aq_bridge_first_start_obstacle(
            is_paused: bool,
            is_locked: bool,
            has_waits_for: bool,
            has_not_ready: bool,
        ) -> u8;

        pub fn aq_bridge_parse_live_status_tone_ascii(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_normalize_live_status_ascii_into(
            raw: *const u8,
            raw_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> usize;
        pub fn aq_bridge_decide_live_status_transition(
            has_text: bool,
            while_waiting: bool,
            same_conv: bool,
            same_as_prev_slot: bool,
        ) -> u8;

        pub fn aq_bridge_parse_list_version_number(
            version: *const u8,
            version_len: usize,
            name: *const u8,
            name_len: usize,
            current_version: u64,
            out_num: *mut u64,
            out_num_len: usize,
        ) -> bool;

        pub fn aq_bridge_slugify_ascii_key_into(
            name: *const u8,
            name_len: usize,
            max_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> usize;
        pub fn aq_bridge_is_plain_env_file_path(path: *const u8, path_len: usize) -> bool;
        pub fn aq_bridge_validate_setup_command(
            ws_id: *const u8,
            ws_id_len: usize,
            cmd: *const u8,
            cmd_len: usize,
        ) -> u8;
        pub fn aq_bridge_eq_trimmed_ascii_ci(
            a: *const u8,
            a_len: usize,
            b: *const u8,
            b_len: usize,
        ) -> bool;
        pub fn aq_bridge_normalize_ascii_ws_into(
            raw: *const u8,
            raw_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> usize;
        pub fn aq_bridge_is_builtin_column_slug(slug: *const u8, slug_len: usize) -> bool;
        pub fn aq_bridge_is_valid_column_icon(icon: *const u8, icon_len: usize) -> bool;

        pub fn aq_bridge_dag_plan_budget_consume(
            remaining: usize,
            units: usize,
            out_next: *mut usize,
            out_next_len: usize,
        ) -> bool;
        pub fn aq_bridge_dag_classify_branch_decision(stay_count: usize, leave_count: usize) -> u8;
        pub fn aq_bridge_dag_is_work_node_kind(kind_tag: u8) -> bool;
        pub fn aq_bridge_dag_is_valid_reopen_target(kind_tag: u8) -> bool;
        pub fn aq_bridge_dag_check_exit_set_limit(
            current_len: usize,
            already_contains: bool,
        ) -> bool;
        pub fn aq_bridge_dag_check_frontier_union_limit(
            current_len: usize,
            already_contains: bool,
        ) -> bool;
        pub fn aq_bridge_dag_check_frontier_contexts_limit(visited_len: usize) -> bool;
        pub fn aq_bridge_dag_bfs_reach_csr(
            num_nodes: usize,
            row_ptr: *const usize,
            row_ptr_len: usize,
            col_idx: *const usize,
            col_idx_len: usize,
            start: usize,
            stop_mask: *const u8,
            stop_mask_len: usize,
            queue_buf: *mut usize,
            queue_buf_len: usize,
            out_visited: *mut u8,
            out_visited_len: usize,
            out_hits: *mut u8,
            out_hits_len: usize,
            budget: usize,
        ) -> i64;

        pub fn aq_bridge_ticket_is_reviewed_by(
            in_review: bool,
            reviewer_matches_principal: bool,
        ) -> bool;
        pub fn aq_bridge_ticket_is_with_another(
            in_review: bool,
            reviewer_matches_principal: bool,
            has_worker: bool,
            worker_matches_agent: bool,
            ticket_has_team_run: bool,
            team_run_matches: bool,
        ) -> bool;
        pub fn aq_bridge_select_agent_ticket_source(
            has_unfinished_taken: bool,
            has_turn: bool,
            turn_is_running: bool,
            turn_has_ticket: bool,
            turn_with_another: bool,
            has_made_for: bool,
            made_for_with_another: bool,
        ) -> u8;
        pub fn aq_bridge_has_work_type(kind_tag: u8) -> bool;
        pub fn aq_bridge_select_work_type(
            kind_tag: u8,
            ticket_has_type: bool,
            has_named: bool,
        ) -> u8;
        pub fn aq_bridge_setup_state_flags(state_tag: u8) -> u8;
        pub fn aq_bridge_setup_note_kind(state_tag: u8, writer_epoch_open: bool) -> u8;
        pub fn aq_bridge_classify_setup_reason(has_nonblank_output: bool, uses_secrets: bool)
            -> u8;
        pub fn aq_bridge_refuse_one_more_assistant(others: usize) -> bool;
        pub fn aq_bridge_refuse_return_assistant(name_taken: bool, at_work_count: usize) -> u8;
        pub fn aq_bridge_compare_assistant_standing(
            a_main: bool,
            a_has_ans: bool,
            a_ans_ms: u64,
            a_created_ms: u64,
            b_main: bool,
            b_has_ans: bool,
            b_ans_ms: u64,
            b_created_ms: u64,
        ) -> i8;
        pub fn aq_bridge_is_valid_quota_poll_interval(secs: u64) -> bool;
        pub fn aq_bridge_window_pin_matches(
            pin_has_window_id: bool,
            window_id_matches: bool,
            scope_label_matches: bool,
            scope_label_count: usize,
        ) -> bool;
        pub fn aq_bridge_can_add_custom_column(custom_count: usize) -> bool;
        pub fn aq_bridge_check_column_name_len(char_count: usize) -> u8;

        pub fn aq_bridge_utf16_byte_offset(
            utf8: *const u8,
            utf8_len: usize,
            utf16_units: usize,
        ) -> usize;
        pub fn aq_bridge_count_utf16_units(utf8: *const u8, utf8_len: usize) -> usize;
        pub fn aq_bridge_parse_visibility_scope(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_knowledge_scope_kind(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_note_scope_kind(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_skills_delivery(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_memory_mode(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_attachment_kind(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_attachment_mode(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_prompt_category(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_lesson_category(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_parse_lesson_state(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_format_provider_word_ascii_into(
            id: *const u8,
            id_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> bool;
        pub fn aq_bridge_classify_setting_key(key: *const u8, key_len: usize) -> u8;

        pub fn aq_bridge_prompt_part_is_from_person(
            has_channel: bool,
            has_source: bool,
            source_is_from_person: bool,
            from_is_person: bool,
        ) -> bool;
        pub fn aq_bridge_is_direct_written_entry(
            has_channel: bool,
            has_policy: bool,
            has_from_person: bool,
            from_person_val: bool,
        ) -> bool;
        pub fn aq_bridge_classify_wake_prompt_entry(
            source_is_from_person: bool,
            is_channel_or_policy: bool,
            is_command: bool,
        ) -> u8;
        pub fn aq_bridge_message_file_belongs_to_part(
            is_message: bool,
            file_has_msg_num: bool,
            file_msg_num: u32,
            part_msg_num: u32,
        ) -> bool;
        pub fn aq_bridge_note_scope_kind_to_scope_tag(note_scope_tag: u8) -> u8;
        pub fn aq_bridge_assistant_note_move_needs_user_words(src_tag: u8, dest_tag: u8) -> bool;
        pub fn aq_bridge_accepts_kind_flags(accepts_tag: u8) -> u8;
        pub fn aq_bridge_brake_is_loosened(
            brake_tag: u8,
            held_is_true: bool,
            held_is_false: bool,
            holds_is_true: bool,
            holds_is_false: bool,
            held_has_u64: bool,
            held_u64: u64,
            holds_has_u64: bool,
            holds_u64: u64,
            any_command_changed: bool,
        ) -> bool;
        pub fn aq_bridge_setting_is_kept_by_agent(
            scope_is_agent: bool,
            key: *const u8,
            key_len: usize,
        ) -> bool;
        pub fn aq_bridge_setting_changed_by_agents_save(
            scope_is_agent: bool,
            key: *const u8,
            key_len: usize,
        ) -> bool;
        pub fn aq_bridge_setting_reaches_kind(
            is_by_folder: bool,
            page_is_assistant: bool,
            page_is_backlog: bool,
            scope_tag: u8,
            key: *const u8,
            key_len: usize,
        ) -> u8;
        pub fn aq_bridge_setting_holds_from_kind(
            key: *const u8,
            key_len: usize,
            page_is_backlog_or_assistant: bool,
        ) -> u8;
        pub fn aq_bridge_setting_risk_kind(
            key: *const u8,
            key_len: usize,
            holds_is_true: bool,
        ) -> u8;
        pub fn aq_bridge_troubles_can_add_warning(
            current_len: usize,
            already_contains: bool,
        ) -> bool;
        pub fn aq_bridge_troubles_should_record_said(open_times: u64) -> bool;
        pub fn aq_bridge_troubles_should_promote_on_told(
            has_ended_with: bool,
            said_trimmed_nonempty: bool,
            end_contains_said: bool,
        ) -> bool;
        pub fn aq_bridge_troubles_should_keep_warning(
            has_ended_with: bool,
            end_contains_words: bool,
        ) -> bool;
        pub fn aq_bridge_troubles_promote_overcome_times(
            overcome_times: u64,
            open_times: u64,
        ) -> u64;
        pub fn aq_bridge_troubles_inc_open_times(open_times: u64) -> u64;

        // Batch Kova-10 (ABI v12)
        pub fn aq_bridge_parse_picture_type(mime: *const u8, mime_len: usize) -> u8;
        pub fn aq_bridge_check_picture_bytes(bytes: *const u8, bytes_len: usize) -> u8;
        pub fn aq_bridge_is_picture_id(bs: *const u8, bs_len: usize) -> bool;
        pub fn aq_bridge_is_color(bs: *const u8, bs_len: usize) -> bool;
        pub fn aq_bridge_classify_portrait(bs: *const u8, bs_len: usize) -> u8;
        pub fn aq_bridge_classify_color_named(trimmed: *const u8, trimmed_len: usize) -> u8;
        pub fn aq_bridge_resolve_look_portrait_source(
            own_has: bool,
            source_has: bool,
            role_has: bool,
        ) -> u8;
        pub fn aq_bridge_resolve_look_color_source(own_has: bool, source_has: bool) -> u8;
        pub fn aq_bridge_own_choice_keep_flags(
            own_has_portrait: bool,
            own_follows_template: bool,
            own_portrait_eq_given: bool,
            own_has_color: bool,
            own_color_eq_given_ci: bool,
        ) -> u8;
        pub fn aq_bridge_plan_output_piece(
            line_chars: *const u64,
            line_chars_len: usize,
            lost_lines: u64,
            lost_chars: u64,
            count: usize,
            has_before: bool,
            before_val: u64,
            out: *mut u64,
            out_len: usize,
        ) -> bool;
        pub fn aq_bridge_plain_line_is_fence_toggle(line: *const u8, line_len: usize) -> bool;
        pub fn aq_bridge_plain_line_is_drawing(line: *const u8, line_len: usize) -> bool;
        pub fn aq_bridge_plain_line_code_span(
            bs: *const u8,
            bs_len: usize,
            out_bounds: *mut usize,
            out_bounds_len: usize,
        ) -> bool;
        pub fn aq_bridge_plain_line_up_to_its_end(
            bs: *const u8,
            bs_len: usize,
            open: u8,
            close: u8,
            out_end: *mut usize,
            out_end_len: usize,
        ) -> bool;
        pub fn aq_bridge_plain_line_strip_line_mark_offset(
            bs: *const u8,
            bs_len: usize,
            out_offset: *mut usize,
            out_offset_len: usize,
        ) -> bool;
        pub fn aq_bridge_team_step_who_works_flags(
            kind_tag: u8,
            has_role_id: bool,
            has_agent_id: bool,
            has_custom_name: bool,
            has_continues_step: bool,
        ) -> u8;
        pub fn aq_bridge_team_step_check_limits_flags(
            kind_tag: u8,
            has_check: bool,
            has_check_flag: bool,
            has_check_failure_policy: bool,
            has_check_recovery_policy: bool,
            recovery_valid: bool,
            has_silence_limit: bool,
            silence_limit: u32,
            has_time_limit: bool,
            time_limit: u32,
        ) -> u8;
        pub fn aq_bridge_team_step_entry_skip_target_valid(
            same_as_self: bool,
            target_exists: bool,
            target_kind_tag: u8,
        ) -> bool;
        pub fn aq_bridge_team_step_entry_check_verdict(
            kind_tag: u8,
            has_entry_cmd: bool,
            has_entry_policy: bool,
            policy_is_skip: bool,
            has_skip_target: bool,
            skip_target_valid: bool,
        ) -> u8;
        pub fn aq_bridge_team_step_timeout_valid(
            kind_tag: u8,
            has_minutes: bool,
            minutes: u32,
            has_edge: bool,
            edge_exists_from_node: bool,
        ) -> bool;
        pub fn aq_bridge_setting_lookup_alias(key: *const u8, key_len: usize) -> u8;
        pub fn aq_bridge_setting_lookup_uses_map(accepts_tag: u8) -> bool;
        pub fn aq_bridge_setting_as_meant_action(
            accepts_tag: u8,
            trimmed: *const u8,
            trimmed_len: usize,
        ) -> u8;
        pub fn aq_bridge_setting_shown_mode(accepts_tag: u8, value_is_object: bool) -> u8;
        pub fn aq_bridge_setting_with_value_overlays(
            accepts_tag: u8,
            coerced_is_object: bool,
        ) -> bool;
        pub fn aq_bridge_setting_clear_is_empty_object(accepts_tag: u8) -> bool;
        pub fn aq_bridge_called_through_is_clear(
            called: *const u8,
            called_len: usize,
            has_about: bool,
            inner_is_object: bool,
        ) -> bool;
        pub fn aq_bridge_tool_arg_decode_string_action(
            takes_string: bool,
            takes_array: bool,
            takes_object: bool,
            parsed_kind: u8,
        ) -> u8;

        // Batch Kova-11 (ABI v13)
        pub fn aq_bridge_app_map_stem_len(word: *const u8, word_len: usize) -> usize;
        pub fn aq_bridge_app_map_word_nearness(
            a: *const u8,
            a_len: usize,
            b: *const u8,
            b_len: usize,
        ) -> f64;
        pub fn aq_bridge_app_map_is_empty_word(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_app_map_is_object_stem(stem: *const u8, stem_len: usize) -> bool;
        pub fn aq_bridge_app_map_adjust_score(
            score: f64,
            has_about: bool,
            has_own: bool,
            disjoint: bool,
        ) -> f64;
        pub fn aq_bridge_app_map_worth_showing_threshold(best: f64) -> f64;

        pub fn aq_bridge_text_likeness_dice(inter_sum: f64, a_sum: f64, b_sum: f64) -> f64;
        pub fn aq_bridge_text_likeness_is_alike(score: f64) -> bool;
        pub fn aq_bridge_text_likeness_word_min_ok(char_count: usize) -> bool;

        pub fn aq_bridge_idea_state_is_set_aside(state_tag: u8) -> bool;
        pub fn aq_bridge_idea_actor_can_write(actor_tag: u8) -> bool;
        pub fn aq_bridge_idea_check_change(actor_tag: u8, has_ticket: bool) -> u8;
        pub fn aq_bridge_idea_check_promotion(has_ticket: bool) -> bool;
        pub fn aq_bridge_idea_check_deletion(actor_tag: u8, has_ticket: bool) -> u8;
        pub fn aq_bridge_idea_check_return(is_epic: bool, actor_tag: u8, agent_locked: bool) -> u8;
        pub fn aq_bridge_idea_change_state_plan(
            current_tag: u8,
            target_tag: u8,
            has_reason: bool,
            has_nonempty_reason: bool,
        ) -> u8;
        pub fn aq_bridge_idea_rewrite_plan(
            same_content: bool,
            by_other: bool,
            cur_is_by_hand: bool,
            has_before: bool,
            before_is_by_hand: bool,
            matches_old_before: bool,
        ) -> u8;
        pub fn aq_bridge_idea_lost_ticket_state(current_tag: u8, was_done: bool) -> u8;

        pub fn aq_bridge_tool_writes_memory(tool: *const u8, tool_len: usize) -> bool;
        pub fn aq_bridge_tool_is_team_member_tool(tool: *const u8, tool_len: usize) -> bool;
        pub fn aq_bridge_tool_place_of_groups(source_tag: u8, of_is_agent: bool) -> u8;
        pub fn aq_bridge_tool_why_closed(
            tool: *const c_char,
            tool_len: usize,
            tool_bytes: *const u8,
            tool_bytes_len: usize,
            archived: bool,
            has_limits: bool,
            limits_allows_tool: bool,
            ask_user_enabled: bool,
            memory_mode_tag: u8,
            reads_named_memory: bool,
            in_team_run: bool,
            group_allowed_mask: u32,
            group_non_default_mask: u32,
            out_extra: *mut u8,
            out_extra_len: usize,
        ) -> u8;
        pub fn aq_bridge_tool_why_missing(
            kind_tag: u8,
            tool: *const c_char,
            tool_len: usize,
            tool_bytes: *const u8,
            tool_bytes_len: usize,
            archived: bool,
            has_limits: bool,
            limits_allows_tool: bool,
            ask_user_enabled: bool,
            memory_mode_tag: u8,
            reads_named_memory: bool,
            in_team_run: bool,
            group_allowed_mask: u32,
            group_non_default_mask: u32,
            out_extra: *mut u8,
            out_extra_len: usize,
        ) -> u8;
        pub fn aq_bridge_tool_why_no_browser(
            browser_allowed: bool,
            archived: bool,
            has_limits: bool,
        ) -> u8;

        pub fn aq_bridge_prompt_link_at(
            text: *const u8,
            text_len: usize,
            start: usize,
            out_bounds: *mut usize,
            out_bounds_len: usize,
        ) -> bool;
        pub fn aq_bridge_prompt_fence_line_info(
            bare: *const u8,
            bare_len: usize,
            out_ticks: *mut usize,
            out_ticks_len: usize,
        ) -> u8;
        pub fn aq_bridge_prompt_check_filled_chars(current: usize, added: usize) -> bool;
        pub fn aq_bridge_prompt_chain_find_loop(
            n0: u32,
            n1: u32,
            n2: u32,
            n3: u32,
            len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;

        pub fn aq_bridge_notice_is_uuid_at(text: *const u8, text_len: usize, at: usize) -> bool;
        pub fn aq_bridge_notice_next_uuid_span(
            text: *const u8,
            text_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_notice_agents_together_plan(
            total: usize,
            waiting: usize,
            out_counts: *mut usize,
            out_counts_len: usize,
        ) -> u8;
        pub fn aq_bridge_notice_long_command_parts(
            took_ms: u64,
            out_hm: *mut u64,
            out_hm_len: usize,
        ) -> u8;
        pub fn aq_bridge_notice_provider_display_tag(
            provider: *const u8,
            provider_len: usize,
        ) -> u8;
        pub fn aq_bridge_notice_turn_mode_tag(exec_state_tag: u8) -> u8;
        pub fn aq_bridge_notice_run_what_tag(
            run_state_tag: u8,
            has_stall: bool,
            stall_tag: u8,
        ) -> u8;
        pub fn aq_bridge_notice_failed_review_what_tag(outcome_tag: u8, is_off: bool) -> u8;

        pub fn aq_bridge_team_router_best_edge(
            matched: *const bool,
            matched_len: usize,
            specificity: *const usize,
            specificity_len: usize,
            out_best: *mut usize,
            out_best_len: usize,
        ) -> bool;
        pub fn aq_bridge_team_router_check_assign_step(
            assigns_branches: bool,
            has_edge_id: bool,
            edge_id_found: bool,
            label_empty: bool,
            label_matches: usize,
            already_named: bool,
        ) -> u8;
        pub fn aq_bridge_team_router_validate_message(
            same_node: bool,
            same_agent: bool,
            from_is_agent: bool,
            to_is_agent: bool,
            routing_is_open: bool,
            linked: bool,
            wrote_before: bool,
        ) -> u8;

        // Batch Kova-12 (ABI v14)
        pub fn aq_bridge_doc_scope_from_str(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_doc_mime_from_str(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_classify_document_mime(path: *const u8, path_len: usize) -> u8;
        pub fn aq_bridge_shown_media_type_tag(path: *const u8, path_len: usize) -> u8;
        pub fn aq_bridge_validate_document_title_trimmed(
            trimmed: *const u8,
            trimmed_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_secret_scope_from_str(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_is_sensitive_path(
            path: *const u8,
            path_len: usize,
            scratch: *mut u8,
            scratch_len: usize,
        ) -> u8;
        pub fn aq_bridge_command_folder_find_verdict(
            match_count: usize,
            said_has_slash: bool,
        ) -> u8;
        pub fn aq_bridge_command_folder_overflow(
            total: usize,
            out_counts: *mut usize,
            out_counts_len: usize,
        ) -> bool;
        pub fn aq_bridge_command_folder_place_verdict(
            name_empty: bool,
            has_parent: bool,
            parent_exists: bool,
            is_self_cycle: bool,
            has_duplicate_sibling: bool,
        ) -> u8;
        pub fn aq_bridge_variable_to_tag(has_value: bool, remove: bool) -> u8;
        pub fn aq_bridge_variable_without_number_len(word: *const u8, word_len: usize) -> usize;
        pub fn aq_bridge_variable_sounds_secret(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_variable_keep_field_action(
            field: *const u8,
            field_len: usize,
            value_kind: u8,
            value_is_valid_env_name: bool,
        ) -> u8;
        pub fn aq_bridge_utf8_first_chars_end(
            text: *const u8,
            text_len: usize,
            most: usize,
        ) -> usize;
        pub fn aq_bridge_utf8_last_chars_start(
            text: *const u8,
            text_len: usize,
            most: usize,
        ) -> usize;
        pub fn aq_bridge_memory_edit_find_unique(
            old: *const u8,
            old_len: usize,
            find: *const u8,
            find_len: usize,
            out_at: *mut usize,
            out_at_len: usize,
        ) -> u8;
        pub fn aq_bridge_memory_around_plan(
            text: *const u8,
            text_len: usize,
            from: usize,
            to: usize,
            out_plan: *mut usize,
            out_plan_len: usize,
        ) -> bool;
        pub fn aq_bridge_memory_beginning_cut(
            text: *const u8,
            text_len: usize,
            out_end: *mut usize,
            out_end_len: usize,
        ) -> bool;
        pub fn aq_bridge_is_lessons_note(
            folder_path: *const u8,
            folder_path_len: usize,
            slug: *const u8,
            slug_len: usize,
        ) -> bool;
        pub fn aq_bridge_lesson_matches_render(
            state_tag: u8,
            category_tag: u8,
            pitfalls: bool,
        ) -> bool;
        pub fn aq_bridge_lesson_validate_rule_trimmed(
            trimmed: *const u8,
            trimmed_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_lesson_validate_excerpts_count(count: usize) -> bool;
        pub fn aq_bridge_lesson_validate_excerpt(
            excerpt: *const u8,
            excerpt_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_lesson_time_counts(
            state_tag: u8,
            has_decided: bool,
            decided_at_ms: u64,
            at_ms: u64,
        ) -> bool;
        pub fn aq_bridge_lesson_suggest_plan(
            state_tag: u8,
            recurrence_count: u32,
            repeats_since_accepted: u32,
            counted_empty: bool,
            new_times_count: u32,
            out_plan: *mut u32,
            out_plan_len: usize,
        ) -> bool;
        pub fn aq_bridge_lesson_decide_applies(current_state: u8, decision_state: u8) -> bool;
        pub fn aq_bridge_lesson_known_rank(is_current_text: bool, state_tag: u8) -> u8;
        pub fn aq_bridge_role_use_is_agent(kind_tag: u8) -> bool;
        pub fn aq_bridge_role_uses_overflow(
            total: usize,
            out_counts: *mut usize,
            out_counts_len: usize,
        ) -> bool;
        pub fn aq_bridge_role_refuse_edit_verdict(
            by_kind_tag: u8,
            same_role_as_self: bool,
            any_assistant_use: bool,
            has_other_project_use: bool,
        ) -> u8;
        pub fn aq_bridge_role_check_description_trimmed(
            trimmed: *const u8,
            trimmed_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_role_check_points_count(count: usize) -> bool;
        pub fn aq_bridge_role_check_point_trimmed(trimmed: *const u8, trimmed_len: usize) -> bool;
        pub fn aq_bridge_role_check_portrait(kind_tag: u8, is_default_set: bool) -> u8;
        pub fn aq_bridge_closing_refuse_return(kind_tag: u8) -> bool;
        pub fn aq_bridge_closing_has_something_to_save(turns: u32, memory_mode_tag: u8) -> bool;
        pub fn aq_bridge_hub_template_desc_ok(desc: *const u8, desc_len: usize) -> bool;
        pub fn aq_bridge_hub_utilisation_total_ms(active_ms: u64, idle_ms: u64) -> u64;
        pub fn aq_bridge_hub_utilisation_percent_x10(active_f: f64, total_f: f64) -> f64;
        pub fn aq_bridge_hub_template_is_exact_secret_ref(
            value: *const u8,
            value_len: usize,
        ) -> bool;

        pub fn aq_bridge_bug_standing_is_settled(standing_tag: u8) -> bool;
        pub fn aq_bridge_bug_report_standing(
            state_tag: u8,
            has_ticket: bool,
            ticket_shipped: bool,
        ) -> u8;
        pub fn aq_bridge_bug_report_met_again(
            state_tag: u8,
            has_ticket: bool,
            ticket_shipped: bool,
            has_decided_at: bool,
            decided_at_ms: u64,
            ticket_shipped_at_ms: u64,
            engine_started_at_ms: u64,
        ) -> u8;
        pub fn aq_bridge_bug_report_check_ticket(standing_tag: u8, has_ticket: bool) -> u8;
        pub fn aq_bridge_bug_check_title_trimmed(
            trimmed: *const u8,
            trimmed_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_bug_check_part_trimmed(
            trimmed: *const u8,
            trimmed_len: usize,
            required: bool,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_bug_settle_plan(
            current_state_tag: u8,
            current_standing_tag: u8,
            decided_by_person: bool,
            to_state_tag: u8,
            by_is_person: bool,
            out_flags: *mut u8,
            out_flags_len: usize,
        ) -> u8;
        pub fn aq_bridge_bug_error_truncate_end(message: *const u8, message_len: usize) -> usize;
        pub fn aq_bridge_error_kind_parse(word: *const u8, word_len: usize) -> u8;
        pub fn aq_bridge_error_category_of(kind_tag: u8, code: *const u8, code_len: usize) -> u8;
        pub fn aq_bridge_error_waiting_keep_action(has_existing: bool, current_len: usize) -> u8;
        pub fn aq_bridge_error_waiting_drain_count(
            current_cases: usize,
            added_cases: usize,
        ) -> usize;
        pub fn aq_bridge_error_waiting_is_more(
            kind_tag: u8,
            place: *const u8,
            place_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_brings_somebody_new(
            has_role: bool,
            has_team: bool,
            has_board_action: bool,
        ) -> bool;
        pub fn aq_bridge_trigger_origin_is_chained(saved_by_agent: bool) -> bool;
        pub fn aq_bridge_trigger_refuse_others_verdict(
            is_built_in: bool,
            is_own: bool,
            by_kind_tag: u8,
        ) -> u8;
        pub fn aq_bridge_trigger_refuse_run_verdict(
            is_built_in: bool,
            is_own: bool,
            by_kind_tag: u8,
            needs_consent: bool,
            brings_new: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_refuse_for_itself_verdict(
            by_kind_tag: u8,
            runs_on_changed: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_save_consent_mode(
            needs_consent: bool,
            brings_new: bool,
            has_before: bool,
            same_as_before: bool,
            before_enabled: bool,
            after_enabled: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_template_next_token(
            text: *const u8,
            text_len: usize,
            out_bounds: *mut usize,
            out_bounds_len: usize,
        ) -> u8;
        pub fn aq_bridge_trigger_var_classify(
            name: *const u8,
            name_len: usize,
            out_offset: *mut usize,
            out_offset_len: usize,
        ) -> u8;
        pub fn aq_bridge_trigger_event_is_unwanted(
            has_hours: bool,
            drop_outside: bool,
            open_at_arrival: bool,
        ) -> bool;
        pub fn aq_bridge_trigger_bucket_is_ready(
            coalesce_ms: u64,
            min_arrived_ms: u64,
            now_ms: u64,
        ) -> bool;
        pub fn aq_bridge_trigger_event_in_bucket(
            arrived_ms: u64,
            min_arrived_ms: u64,
            coalesce_ms: u64,
        ) -> bool;
        pub fn aq_bridge_assistant_needs_consent_to_give_tasks(
            by_kind_tag: u8,
            gives_tasks_without_asking: bool,
        ) -> bool;
        pub fn aq_bridge_assistant_task_is_recent(now_ms: u64, task_at_ms: u64) -> bool;
        pub fn aq_bridge_assistant_task_free_index(
            given_count: usize,
            limit: u32,
            out_index: *mut usize,
            out_index_len: usize,
        ) -> bool;
        pub fn aq_bridge_assistant_task_wait_minutes(at_ms: u64, now_ms: u64) -> u64;
        pub fn aq_bridge_ticket_activity(
            needs_worker: bool,
            running: bool,
            queued: bool,
            team_running: bool,
            open_question: bool,
            waits_for_others: bool,
            has_worker: bool,
            last_outcome_tag: u8,
        ) -> u8;
        pub fn aq_bridge_ticket_choice_clears_effort(
            self_has_provider: bool,
            provider_changed: bool,
            by_has_provider: bool,
            next_has_provider: bool,
            by_has_effort: bool,
        ) -> bool;
        pub fn aq_bridge_ticket_choice_is_replaced(
            col_has_provider: bool,
            ticket_is_open: bool,
            col_is_open: bool,
            choices_equal: bool,
            ticket_has_effort: bool,
            col_has_effort: bool,
            efforts_equal: bool,
        ) -> bool;
        pub fn aq_bridge_roadmap_shipped_within(
            has_shipped: bool,
            shipped_at_ms: u64,
            now_ms: u64,
            window_ms: u64,
        ) -> bool;
        pub fn aq_bridge_roadmap_pace_per_week(shipped_last_14_days: u64) -> f64;
        pub fn aq_bridge_roadmap_can_project_finish(open_count: u64, pace_per_week: f64) -> bool;
        pub fn aq_bridge_roadmap_saturating_add_ms(now_ms: u64, delta_ms: u64) -> u64;
        pub fn aq_bridge_is_portrait_of_set(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_role_section(builtin: bool, category_tag: u8) -> u8;
        pub fn aq_bridge_role_is_retired(builtin: bool, found_in_builtin: bool) -> bool;
        pub fn aq_bridge_role_is_offered(
            is_retired: bool,
            deleted: bool,
            worker_refused: bool,
        ) -> bool;
        pub fn aq_bridge_folder_is_named_plain_ascii(
            words: *const u8,
            words_len: usize,
            path: *const u8,
            path_len: usize,
            has_home: bool,
            home: *const u8,
            home_len: usize,
        ) -> bool;
        pub fn aq_bridge_default_is_name_ascii(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_default_classify_inside_ascii(
            inside: *const u8,
            inside_len: usize,
            out_bounds: *mut usize,
            out_bounds_len: usize,
        ) -> u8;

        pub fn aq_bridge_check_recovery_policy_valid(delays: *const u32, delays_len: usize)
            -> bool;
        pub fn aq_bridge_check_disposition_is_conclusive(disp_tag: u8) -> bool;
        pub fn aq_bridge_check_record_classify(
            outcome_tag: u8,
            has_exit_code: bool,
            exit_code: i32,
        ) -> u8;
        pub fn aq_bridge_check_record_passed(outcome_tag: u8, has_disp: bool, disp_tag: u8)
            -> bool;
        pub fn aq_bridge_check_record_disposition_for_policy(
            has_policy: bool,
            outcome_tag: u8,
            has_exit_code: bool,
            exit_code: i32,
        ) -> u8;
        pub fn aq_bridge_settle_check_record_should_hold(
            has_policy: bool,
            has_disp: bool,
            disp_tag: u8,
        ) -> bool;
        pub fn aq_bridge_team_step_attempt_waits_for_person(
            waits_for_answer: bool,
            is_held: bool,
            state_tag: u8,
            has_waits_for: bool,
            waits_for_tag: u8,
        ) -> bool;
        pub fn aq_bridge_incident_condition_from_held_check(
            disp_tag: u8,
            retry_scheduled: bool,
        ) -> u8;
        pub fn aq_bridge_run_incident_id_valid(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_run_incident_is_open(cond_tag: u8) -> bool;
        pub fn aq_bridge_run_incident_accepts(
            cond_tag: u8,
            keys_equal: bool,
            cur_rev: u64,
            next_rev: u64,
        ) -> bool;
        pub fn aq_bridge_run_incident_can_deliver_again(
            cond_tag: u8,
            deliveries: u32,
            has_last_settled: bool,
            last_settled_ms: u64,
            now_ms: u64,
        ) -> bool;
        pub fn aq_bridge_wake_source_flags_mask(source_tag: u8) -> u16;
        pub fn aq_bridge_wake_lets_queue_go(
            is_policy: bool,
            is_channel: bool,
            source_tag: u8,
            is_root: bool,
            has_released: bool,
            is_by_person: bool,
        ) -> bool;
        pub fn aq_bridge_wake_has_agent_go_on(
            is_policy: bool,
            is_channel: bool,
            source_tag: u8,
            is_by_person: bool,
        ) -> bool;
        pub fn aq_bridge_wake_begins_at_once(
            is_policy: bool,
            source_tag: u8,
            forced: bool,
            has_released: bool,
        ) -> bool;
        pub fn aq_bridge_wake_is_wanted_since(
            is_policy: bool,
            is_channel: bool,
            source_tag: u8,
            is_root: bool,
            has_released: bool,
            released_at_ms: u64,
            created_at_ms: u64,
            paused_at_ms: u64,
        ) -> bool;

        // Batch Kova-15 (ABI v17)
        pub fn aq_bridge_delegation_state_is_final(state_tag: u8) -> bool;
        pub fn aq_bridge_delegation_state_is_with_delegate(state_tag: u8) -> bool;
        pub fn aq_bridge_delegation_state_next_mask(state_tag: u8, side_tag: u8) -> u16;
        pub fn aq_bridge_delegation_blocker_ends_by_itself(kind_tag: u8, has_ref: bool) -> bool;
        pub fn aq_bridge_epic_run_free_places(at_once: u32, taken: usize) -> usize;
        pub fn aq_bridge_epic_run_ticket_is_whole(
            has_parts: bool,
            is_held: bool,
            is_going: bool,
            stands_tag: u8,
            has_open_part: bool,
        ) -> bool;
        pub fn aq_bridge_epic_run_next_step_kind(
            closed: bool,
            has_held_by: bool,
            open_empty: bool,
            has_whole: bool,
            has_ready: bool,
            has_place: bool,
            any_going: bool,
            has_first_reset: bool,
            only_times: bool,
        ) -> u8;
        pub fn aq_bridge_epic_run_is_next_by_itself(step_kind: u8, any_can_merge: bool) -> bool;
        pub fn aq_bridge_epic_run_how_long_minutes(until_ms: u64, now_ms: u64) -> u64;
        pub fn aq_bridge_epic_ticket_activity_is_live(activity_tag: u8) -> bool;
        pub fn aq_bridge_epic_ticket_is_held(
            waits_for_answer: bool,
            has_inside: bool,
            has_outside: bool,
        ) -> bool;
        pub fn aq_bridge_epic_ticket_is_going(
            stands_tag: u8,
            activity_tag: u8,
            has_turn_held: bool,
            not_merged_failed: bool,
        ) -> bool;
        pub fn aq_bridge_epic_ticket_is_to_begin(stands_tag: u8, activity_tag: u8) -> bool;
        pub fn aq_bridge_epic_ticket_takes_place(
            stands_tag: u8,
            has_parts: bool,
            is_going: bool,
        ) -> bool;
        pub fn aq_bridge_epic_ticket_is_free(
            stands_tag: u8,
            started_too_often: bool,
            has_could_not_start: bool,
            may_try: bool,
            has_taken_back: bool,
            has_needs_word: bool,
        ) -> bool;
        pub fn aq_bridge_epic_ticket_clock_holds(
            has_time: bool,
            time_has_come: bool,
            is_free: bool,
            has_limit: bool,
        ) -> bool;
        pub fn aq_bridge_epic_ticket_could_start(
            locked: bool,
            has_parts: bool,
            is_held: bool,
            is_free: bool,
            clock_holds: bool,
        ) -> bool;
        pub fn aq_bridge_epic_ticket_trouble_stage1(
            is_going: bool,
            waits_for_answer: bool,
            has_turn_held: bool,
            stands_tag: u8,
            in_review_has_reviewer: bool,
            aside_parked: bool,
            has_circle: bool,
        ) -> u8;
        pub fn aq_bridge_epic_ticket_trouble_stage2(
            stands_tag: u8,
            has_parts: bool,
            has_open_part: bool,
            has_waits_outside: bool,
            locked: bool,
            is_held: bool,
            clock_holds: bool,
        ) -> u8;
        pub fn aq_bridge_epic_ticket_trouble_queued(
            stands_tag: u8,
            has_taken_back: bool,
            needs_word_tag: u8,
            started_too_often: bool,
            has_could_not_start: bool,
            may_try: bool,
            has_limit: bool,
        ) -> u8;
        pub fn aq_bridge_epic_word_is_epic_token(token: *const u8, token_len: usize) -> bool;
        pub fn aq_bridge_epic_word_is_mark(token: *const u8, token_len: usize) -> bool;
        pub fn aq_bridge_epic_word_is_between(token: *const u8, token_len: usize) -> bool;
        pub fn aq_bridge_session_fork_begins_with(
            has_session: bool,
            provider_matches: bool,
            cannot_branch: bool,
            cuts: bool,
            has_mark: bool,
            goes_on: bool,
        ) -> u8;
        pub fn aq_bridge_session_lineage_is_successor(kind_tag: u8) -> bool;
        pub fn aq_bridge_session_brief_hands_over(source_tag: u8, something_was_said: bool)
            -> bool;
        pub fn aq_bridge_session_change_is_pending(state_tag: u8) -> bool;
        pub fn aq_bridge_team_retry_has_fallback(has_provider: bool, has_model: bool) -> bool;
        pub fn aq_bridge_team_node_is_accepted_by_person(kind_tag: u8, handoff_tag: u8) -> bool;
        pub fn aq_bridge_team_node_may_repeat(
            has_policy: bool,
            trigger_matched: bool,
            attempts: usize,
            max_attempts: u32,
        ) -> bool;
        pub fn aq_bridge_team_scope_valid(
            scope_tag: u8,
            has_folder: bool,
            has_project: bool,
        ) -> bool;
        pub fn aq_bridge_team_run_spend_shown_cents(
            units_cents: u64,
            units_rem: u64,
            budget_cents: u32,
            partial: bool,
        ) -> u64;
        pub fn aq_bridge_team_edge_cond_specificity(mode_tag: u8, test_count: usize) -> usize;
        pub fn aq_bridge_team_edge_cond_holds(
            mode_tag: u8,
            total_tests: usize,
            matched_tests: usize,
        ) -> bool;
        pub fn aq_bridge_team_flag_text_bool_tag(trimmed: *const u8, trimmed_len: usize) -> u8;
        pub fn aq_bridge_team_lead_answers_covers(answers_tag: u8, node_kind_tag: u8) -> bool;
        pub fn aq_bridge_team_lead_part_state_matches(
            has_part: bool,
            state_tag: u8,
            expected_tag: u8,
        ) -> bool;
        pub fn aq_bridge_team_lead_calls_person(
            is_there: bool,
            step_goes_on: bool,
            news_tag: u8,
            since_ms: u64,
            now_ms: u64,
        ) -> bool;
        pub fn aq_bridge_team_lead_attempt_hides_wait(
            waits_for_answer: bool,
            has_lead: bool,
            lead_state_tag: u8,
        ) -> bool;
        pub fn aq_bridge_team_lead_run_appears_running(
            run_state_tag: u8,
            has_standing_step: bool,
        ) -> bool;
        pub fn aq_bridge_team_lint_header_flags(
            name_blank: bool,
            has_budget: bool,
            budget_cents: u32,
            max_cycles: u32,
            extra_cycles: u32,
        ) -> u8;
        pub fn aq_bridge_team_lint_edge_flags(
            from_valid: bool,
            to_valid: bool,
            to_is_start: bool,
            self_loop: bool,
        ) -> u8;
        pub fn aq_bridge_team_lint_start_outgoing_ok(
            outgoing_count: usize,
            first_has_condition: bool,
        ) -> bool;
        pub fn aq_bridge_team_lint_retry_policy_valid(
            max_attempts: u32,
            has_triggers: bool,
            check_failed_without_check: bool,
        ) -> bool;
        pub fn aq_bridge_team_lint_assigns_branches_valid(
            assigns_branches: bool,
            open_edge_count: usize,
        ) -> bool;
        pub fn aq_bridge_team_warn_unreachable(
            has_reachable: bool,
            node_kind_tag: u8,
            is_reachable: bool,
        ) -> bool;
        pub fn aq_bridge_team_warn_no_fallback(conditional_count: usize, open_count: usize)
            -> bool;
        pub fn aq_bridge_team_warn_shared_tree_needed(writer_slot_count: usize) -> bool;
        pub fn aq_bridge_team_flag_command_kind(kind: *const u8, kind_len: usize) -> u8;
        pub fn aq_bridge_notice_utf16_len_verdict(utf16_len: usize) -> u8;
        pub fn aq_bridge_notice_place_group(place_tag: u8) -> u8;
        pub fn aq_bridge_notice_is_too_long(has_since: bool, since_ms: u64, now_ms: u64) -> bool;
        pub fn aq_bridge_notice_should_bundle(count: usize) -> bool;
        pub fn aq_bridge_notice_waiting_action(
            is_first_look: bool,
            telling_tag: u8,
            is_too_long_unheard: bool,
            is_heard: bool,
        ) -> u8;
        pub fn aq_bridge_notice_sound_is_heard(sound_tag: u8, kind_tag: u8) -> bool;
        pub fn aq_bridge_notice_setting_key_tag(key: *const u8, key_len: usize) -> u8;
        pub fn aq_bridge_notice_percents_first_invalid(
            percents: *const u8,
            percents_len: usize,
        ) -> usize;
        pub fn aq_bridge_notice_quiet_days_first_invalid(days: *const u8, days_len: usize)
            -> usize;
        pub fn aq_bridge_notice_rules_is_quiet(
            when_tag: u8,
            focus: bool,
            in_quiet_hours: bool,
        ) -> bool;
        pub fn aq_bridge_notice_rules_announce(
            kind_tag: u8,
            kind_is_on: bool,
            questions_pass: bool,
            is_quiet: bool,
        ) -> bool;
        pub fn aq_bridge_setup_hex_nibble(b: u8) -> u8;
        pub fn aq_bridge_setup_encoded_path_key_valid(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_setup_fingerprint_is_comparable_leaf(
            kind_tag: u8,
            has_digest: bool,
            has_unsupported: bool,
        ) -> bool;
        pub fn aq_bridge_setup_provenance_is_clear(
            has_hold: bool,
            writer_epoch_open: bool,
            undecided_count: usize,
            retained_originals_count: usize,
            legacy_unknown: bool,
            corrupt_ledger: bool,
            unknown_reason_count: usize,
            custody_count: usize,
        ) -> bool;
        pub fn aq_bridge_setup_ledger_is_fresh_clean(
            fresh_never_started: bool,
            writer_epoch_open: bool,
            legacy_unknown: bool,
            legacy_untagged_empty: bool,
            is_corrupt: bool,
            unknown_reason_count: usize,
            entry_count: usize,
            custody_count: usize,
        ) -> bool;
        pub fn aq_bridge_setup_ledger_entry_blocks(kind_tag: u8, retained_original: bool) -> bool;
        pub fn aq_bridge_setup_ledger_has_hold(
            undecided_count: usize,
            retained_originals_count: usize,
            legacy_unknown: bool,
            legacy_untagged_empty: bool,
            is_corrupt: bool,
            unknown_reason_count: usize,
        ) -> bool;
        pub fn aq_bridge_backlog_queued_is_ready(
            has_held_by: bool,
            locked: bool,
            started_too_often: bool,
            has_could_not_start: bool,
            has_parts: bool,
            has_waiting_epic: bool,
        ) -> bool;
        pub fn aq_bridge_backlog_epic_column_action(slug: *const u8, slug_len: usize) -> u8;
        pub fn aq_bridge_backlog_why_not_next(
            has_blocked: bool,
            has_locked: bool,
            has_waiting_epics: bool,
            has_started_too_often: bool,
            has_could_not_start: bool,
            has_split: bool,
        ) -> u8;
        pub fn aq_bridge_backlog_responsible_role(
            is_in_review: bool,
            starts_work: bool,
            has_reviewer: bool,
            has_worker: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_kind_waits_for_events(kind_tag: u8) -> bool;
        pub fn aq_bridge_trigger_is_over(kind_tag: u8, is_once: bool, has_next_run: bool) -> bool;
        pub fn aq_bridge_trigger_is_for_assistant(scope_tag: u8, exec_tag: u8) -> bool;
        pub fn aq_bridge_trigger_starts_agent(
            is_assistant: bool,
            has_agent: bool,
            has_role: bool,
            targets_coordinator: bool,
        ) -> bool;
        pub fn aq_bridge_trigger_stands_still(
            has_paused: bool,
            has_resumed: bool,
            resumed_at_ms: u64,
            at_ms: u64,
        ) -> u8;
        pub fn aq_bridge_trigger_reads_foreign_text(kind_tag: u8, is_idea_arrival: bool) -> bool;
        pub fn aq_bridge_trigger_built_in_parse(word: *const u8, word_len: usize) -> u8;
        pub fn aq_bridge_trigger_built_in_field_editable(
            field: *const u8,
            field_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_filter_operator(word: *const u8, word_len: usize) -> u8;
        pub fn aq_bridge_trigger_filter_joint(quoted: bool, word: *const u8, word_len: usize)
            -> u8;
        pub fn aq_bridge_trigger_filter_missing_holds(op_tag: u8) -> bool;
        pub fn aq_bridge_mcp_key_is_private_extra(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_mcp_server_name_check(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_mcp_is_shell_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_mcp_is_http_header_valid(
            name: *const u8,
            name_len: usize,
            value: *const u8,
            value_len: usize,
        ) -> bool;
        pub fn aq_bridge_mcp_is_http_url_valid(url: *const u8, url_len: usize) -> bool;
        pub fn aq_bridge_mcp_transport_kind(has_kind: bool, kind: *const u8, kind_len: usize)
            -> u8;
        pub fn aq_bridge_knowledge_is_windows_drive_path(path: *const u8, path_len: usize) -> bool;
        pub fn aq_bridge_knowledge_working_dir_check(trimmed: *const u8, trimmed_len: usize) -> u8;
        pub fn aq_bridge_lesson_review_line_valid(trimmed_chars: usize, has_newline: bool) -> bool;
        pub fn aq_bridge_lesson_review_index_in_bounds(index: usize, count: usize) -> bool;
        pub fn aq_bridge_lesson_review_count_exceeds(there: usize, most: usize) -> bool;
        pub fn aq_bridge_ops_code_is_one_of_two(behind: *const u8, behind_len: usize) -> bool;
        pub fn aq_bridge_ops_code_end_of_text(
            rest: *const u8,
            rest_len: usize,
            quote: u8,
            is_of_json: bool,
        ) -> usize;
        pub fn aq_bridge_ops_code_is_prefix_word(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_ops_code_is_with_digits_word(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_ops_cut_is_paired_key_word(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_ops_cut_has_sealed_token(text: *const u8, text_len: usize) -> bool;
        pub fn aq_bridge_ops_cut_is_card_digits_long(digits: usize) -> bool;
        pub fn aq_bridge_ops_key_block_is_header(line: *const u8, line_len: usize) -> bool;
        pub fn aq_bridge_ops_key_block_is_key_byte(b: u8) -> bool;
        pub fn aq_bridge_ops_key_block_find_dashes(
            text: *const u8,
            text_len: usize,
            from: usize,
            to: usize,
        ) -> usize;
        pub fn aq_bridge_ops_key_block_find_end_marker(text: *const u8, text_len: usize) -> usize;
        pub fn aq_bridge_ops_named_is_value(text: *const u8, text_len: usize) -> bool;
        pub fn aq_bridge_ops_named_is_nothing_word(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_ops_named_is_number_token(bare: *const u8, bare_len: usize) -> bool;
        pub fn aq_bridge_ops_named_is_simple_placeholder(
            value: *const u8,
            value_len: usize,
        ) -> bool;
        pub fn aq_bridge_ops_telling_is_authorization(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_ops_telling_has_random_run(line: *const u8, line_len: usize) -> bool;
        pub fn aq_bridge_ops_telling_looks_random(line: *const u8, line_len: usize) -> bool;
        pub fn aq_bridge_ops_telling_has_login(line: *const u8, line_len: usize) -> bool;
        pub fn aq_bridge_wake_batch_is_agent_mail(
            source_tag: u8,
            is_agent_sender_with_id: bool,
        ) -> bool;
        pub fn aq_bridge_wake_batch_report_deadline(
            has_first: bool,
            first_created_ms: u64,
            now_ms: u64,
            len: usize,
            any_disqualifying: bool,
        ) -> u64;
        pub fn aq_bridge_wake_batch_origin_is_root(
            is_policy: bool,
            is_channel: bool,
            is_root: bool,
        ) -> bool;
        pub fn aq_bridge_wake_batch_past_stop_goes_along(
            forced: bool,
            source_tag: u8,
            wake_names_work: bool,
            first_names_work: bool,
            is_other_work: bool,
            first_is_team_msg: bool,
        ) -> bool;
        pub fn aq_bridge_project_folder_claim_strength(
            is_open: bool,
            same_folder: bool,
            same_path: bool,
        ) -> u8;
        pub fn aq_bridge_project_returns_paused(
            was_paused: bool,
            queued: u32,
            team_runs: u32,
            triggers: u32,
        ) -> bool;
        pub fn aq_bridge_kept_out_contains_not_kept(value: *const u8, value_len: usize) -> bool;
        pub fn aq_bridge_kept_out_is_variable_field(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_kept_out_server_field_action(name: *const u8, name_len: usize) -> u8;

        // Batch Kova-16 (ABI v19)
        pub fn aq_bridge_agent_ticket_kind_allows_card(kind_tag: u8) -> bool;
        pub fn aq_bridge_select_agent_ticket_source_for_kind(
            kind_tag: u8,
            has_unfinished_taken: bool,
            has_turn: bool,
            turn_is_running: bool,
            turn_has_ticket: bool,
            turn_with_another: bool,
            has_made_for: bool,
            made_for_with_another: bool,
        ) -> u8;
        pub fn aq_bridge_agent_ticket_part(in_review: bool, reviewer_matches_principal: bool)
            -> u8;
        pub fn aq_bridge_ids_prefixed_kind(id: *const u8, id_len: usize) -> u8;
        pub fn aq_bridge_ids_is_uuid_shape(s: *const u8, s_len: usize) -> bool;
        pub fn aq_bridge_ids_has_prefixed_uuid(
            id: *const u8,
            id_len: usize,
            prefix: *const u8,
            prefix_len: usize,
        ) -> bool;
        pub fn aq_bridge_lifecycle_is_at_work(
            active_executions: usize,
            queued_tasks: usize,
            running_commands: usize,
        ) -> bool;
        pub fn aq_bridge_lifecycle_has_pending_work(
            active_executions: usize,
            queued_tasks: usize,
            running_commands: usize,
            pending_decisions: usize,
        ) -> bool;
        pub fn aq_bridge_lifecycle_is_heard_at_work(
            active_executions: usize,
            silent: usize,
            queued_tasks: usize,
            epics_in_work: usize,
            running_commands: usize,
        ) -> bool;
        pub fn aq_bridge_lifecycle_client_is_alive(
            connected: bool,
            now_ms: u64,
            last_seen_ms: u64,
        ) -> bool;
        pub fn aq_bridge_lifecycle_grace_deadline_ms(now_ms: u64, idle_grace_secs: u64) -> u64;
        pub fn aq_bridge_lifecycle_should_start_grace(
            clients_empty: bool,
            background_mode: bool,
            phase_tag: u8,
        ) -> bool;
        pub fn aq_bridge_lifecycle_request_stop_allowed(
            has_pending_work: bool,
            confirm_active: bool,
        ) -> bool;
        pub fn aq_bridge_lifecycle_tick_eval(
            phase_tag: u8,
            clients_empty: bool,
            background_mode: bool,
            has_deadline: bool,
            deadline_ms: u64,
            now_ms: u64,
            idle_grace_secs: u64,
            active_executions: usize,
            queued_tasks: usize,
            running_commands: usize,
            out_u8: *mut u8,
            out_u8_len: usize,
            out_deadline_ms: *mut u64,
            out_deadline_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_scope_kind_from_str(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_scope_ref_parse_valid(kind_tag: u8, trimmed_id_len: usize) -> bool;
        pub fn aq_bridge_scope_chain_entry_matches(
            entry_kind: u8,
            query_kind: u8,
            ids_equal: bool,
        ) -> bool;
        pub fn aq_bridge_scope_folder_step_verdict(
            path_len: usize,
            in_path: bool,
            exists: bool,
        ) -> u8;
        pub fn aq_bridge_scope_folder_walk_check(
            start_idx: usize,
            parent_idx: *const usize,
            parent_idx_len: usize,
            has_parent: *const bool,
            has_parent_len: usize,
            node_exists: *const bool,
            node_exists_len: usize,
        ) -> u8;
        pub fn aq_bridge_decision_state_from_str(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_decision_state_is_open(state_tag: u8) -> bool;
        pub fn aq_bridge_decision_kind_from_str(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_decision_reply_state(reply_tag: u8) -> u8;
        pub fn aq_bridge_decision_reply_is_approve(
            reply_tag: u8,
            option_count: usize,
            first_is_approve: bool,
        ) -> bool;
        pub fn aq_bridge_decision_check_reply(
            kind_tag: u8,
            multi_select: bool,
            reply_tag: u8,
            option_count: usize,
            all_options_known: bool,
            has_text: bool,
        ) -> u8;
        pub fn aq_bridge_question_batch_count_valid(count: usize) -> bool;
        pub fn aq_bridge_question_check_spec(
            prompt_nonempty: bool,
            option_count: usize,
            multi_select: bool,
            recommended_count: usize,
        ) -> u8;
        pub fn aq_bridge_question_position_of_words_ascii(
            text: *const u8,
            text_len: usize,
            words: *const u8,
            words_len: usize,
        ) -> usize;
        pub fn aq_bridge_delegation_side_of(
            has_agent: bool,
            is_issuer: bool,
            is_assignee: bool,
            state_tag: u8,
        ) -> u8;
        pub fn aq_bridge_delegation_check_step(
            cur_state: u8,
            side_tag: u8,
            note_chars: usize,
            has_next: bool,
            next_state: u8,
            has_note: bool,
            has_blocked_on: bool,
            has_result: bool,
        ) -> u8;
        pub fn aq_bridge_delegation_check_blocker(
            kind_tag: u8,
            has_ref: bool,
            has_note: bool,
            note_chars: usize,
        ) -> u8;
        pub fn aq_bridge_delegation_check_result_meta(
            has_outcome: bool,
            summary_blank: bool,
            summary_chars: usize,
            evidence_len: usize,
            decisions_len: usize,
        ) -> u8;
        pub fn aq_bridge_delegation_check_texts_meta(
            title_blank: bool,
            title_chars: usize,
            brief_blank: bool,
            brief_chars: usize,
            criteria_len: usize,
        ) -> u8;
        pub fn aq_bridge_delegation_moved_attempt_count(
            cur_state: u8,
            has_next: bool,
            next_state: u8,
            attempt_count: u32,
        ) -> u32;
        pub fn aq_bridge_delegation_moved_keeps_prev_result(
            has_step_result: bool,
            has_next: bool,
            next_state: u8,
        ) -> bool;
        pub fn aq_bridge_hidden_value_min_chars_ok(trimmed_chars: usize) -> bool;
        pub fn aq_bridge_hidden_value_cut_off_is_told(covered: usize, held_len: usize) -> bool;
        pub fn aq_bridge_hidden_value_next_covered(at: usize, end: usize) -> usize;
        pub fn aq_bridge_hidden_value_may_begin_at_single(
            text: *const u8,
            text_len: usize,
            needle: *const u8,
            needle_len: usize,
        ) -> usize;
        pub fn aq_bridge_error_words_is_choice(words: *const u8, words_len: usize) -> bool;
        pub fn aq_bridge_error_words_classify_said(trimmed: *const u8, trimmed_len: usize) -> u8;
        pub fn aq_bridge_error_words_shape_fits(shape_chars: usize, word_chars: usize) -> bool;
        pub fn aq_bridge_error_words_shortened_needs_ellipsis(
            char_count: usize,
            most: usize,
        ) -> bool;
        pub fn aq_bridge_error_words_quote_closer(cp: u32, in_word: bool) -> u32;
        pub fn aq_bridge_error_words_is_home_usable(home_len: usize) -> bool;
        pub fn aq_bridge_error_words_is_of_this_time_cp(cp: u32, is_unicode_numeric: bool) -> bool;
        pub fn aq_bridge_pricing_match_from_str(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_pricing_asked_tokens(input: u64, cache_read: u64, cache_write: u64)
            -> u64;
        pub fn aq_bridge_pricing_total_tokens(
            input: u64,
            output: u64,
            cache_read: u64,
            cache_write: u64,
            reasoning: u64,
        ) -> u64;
        pub fn aq_bridge_pricing_normalize_codex_input(
            raw_input: u64,
            cached_input: u64,
            cache_write: u64,
        ) -> u64;
        pub fn aq_bridge_pricing_normalize_codex_output(
            raw_output: u64,
            reasoning_output: u64,
        ) -> u64;
        pub fn aq_bridge_pricing_strip_day_suffix_len(name: *const u8, name_len: usize) -> usize;
        pub fn aq_bridge_pricing_strip_effort_suffix_len(name: *const u8, name_len: usize)
            -> usize;
        pub fn aq_bridge_pricing_compute_tier(
            has_reported: bool,
            reported_valid: bool,
            has_row: bool,
            has_long: bool,
            above_tokens: u64,
            asked_tokens: u64,
            has_largest: bool,
            largest_tokens: u64,
        ) -> u8;
        pub fn aq_bridge_quota_window_label_plan(
            minutes: u64,
            out_count: *mut u64,
            out_count_len: usize,
        ) -> u8;
        pub fn aq_bridge_quota_window_is_still_on(
            has_reset: bool,
            resets_at_ms: u64,
            now_ms: u64,
        ) -> bool;
        pub fn aq_bridge_quota_window_duration_ms(
            has_minutes: bool,
            minutes: u64,
            has_kind: bool,
            kind_tag: u8,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_quota_window_start_ms(
            has_start: bool,
            starts_at_ms: u64,
            has_reset: bool,
            resets_at_ms: u64,
            now_ms: u64,
            has_dur: bool,
            dur_ms: u64,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_quota_window_claude_family(text: *const u8, text_len: usize) -> u8;
        pub fn aq_bridge_quota_window_refusal_rank(
            needle: *const u8,
            needle_len: usize,
            has_group_id: bool,
            group_id: *const u8,
            group_id_len: usize,
            has_scope: bool,
            scope: *const u8,
            scope_len: usize,
            provider: *const u8,
            provider_len: usize,
        ) -> u8;
        pub fn aq_bridge_quota_window_plan_kind_rank(has_kind: bool, kind_tag: u8) -> u8;
        pub fn aq_bridge_quota_window_compare_priority(
            a_used_up: bool,
            a_for_plan: bool,
            a_pct_cmp_b: i8,
            a_dur_ms: u64,
            b_used_up: bool,
            b_for_plan: bool,
            b_dur_ms: u64,
        ) -> i8;
        pub fn aq_bridge_schedule_local_minute(
            now_ms: u64,
            offset_secs: i64,
            out_u32: *mut u32,
            out_u32_len: usize,
        ) -> bool;
        pub fn aq_bridge_schedule_local_ms(now_ms: u64, offset_secs: i64) -> u64;
        pub fn aq_bridge_schedule_following_minutes_run(
            every: u32,
            slot_ms: u64,
            now_ms: u64,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_schedule_next_minutes_run(
            every: u32,
            after_ms: u64,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_schedule_runs_on_day_weekly(day: i64, weekday_mask: u8) -> bool;
        pub fn aq_bridge_schedule_runs_on_day_monthly(day: i64, day_of_month: u8) -> bool;
        pub fn aq_bridge_schedule_minute_floor_ms(at_ms: u64) -> u64;
        pub fn aq_bridge_schedule_nearest_pick_before(
            minute_ms: u64,
            run_ms: u64,
            has_later: bool,
            later_ms: u64,
        ) -> bool;
        pub fn aq_bridge_usage_join_opt_u64(
            mode: u8,
            a_some: bool,
            a: u64,
            b_some: bool,
            b: u64,
            out_val: *mut u64,
            out_val_len: usize,
        ) -> bool;
        pub fn aq_bridge_usage_context_percent(
            used_tokens: u64,
            has_window: bool,
            window_tokens: u64,
            out_pct: *mut u64,
            out_pct_len: usize,
        ) -> bool;
        pub fn aq_bridge_usage_session_total_is_named(
            t0_some: bool,
            t0: u64,
            t1_some: bool,
            t1: u64,
            t2_some: bool,
            t2: u64,
            t3_some: bool,
            t3: u64,
            has_cost: bool,
            cost_pos: bool,
        ) -> bool;
        pub fn aq_bridge_usage_session_total_is_below_tokens(
            cur_some: *const bool,
            cur_some_len: usize,
            cur: *const u64,
            cur_len: usize,
            last_some: *const bool,
            last_some_len: usize,
            last: *const u64,
            last_len: usize,
        ) -> bool;
        pub fn aq_bridge_usage_session_grown_slot(
            last_some: bool,
            last: u64,
            total_named: bool,
            charged_some: bool,
            charged: u64,
            now_some: bool,
            now: u64,
            out_val: *mut u64,
            out_val_len: usize,
        ) -> bool;
        pub fn aq_bridge_usage_session_charge_action(
            has_session: bool,
            total_is_named: bool,
            is_told_by_turn: bool,
            is_source_behind: bool,
            is_below: bool,
        ) -> u8;
        pub fn aq_bridge_usage_session_branch_source_behind(
            is_behind: bool,
            is_source_behind: bool,
        ) -> bool;
        pub fn aq_bridge_message_file_picture_ext_tag(
            media_type: *const u8,
            media_type_len: usize,
        ) -> u8;
        pub fn aq_bridge_message_file_media_type_of(contents: *const u8, contents_len: usize)
            -> u8;
        pub fn aq_bridge_message_file_is_unseen_cp(cp: u32) -> bool;
        pub fn aq_bridge_message_file_is_plain_ext(ext: *const u8, ext_len: usize) -> bool;
        pub fn aq_bridge_message_file_size_bucket(
            bytes: u64,
            out_val: *mut u64,
            out_val_len: usize,
        ) -> u8;
        pub fn aq_bridge_message_file_fits_retold_room(line_chars: usize, room_left: usize)
            -> bool;
        pub fn aq_bridge_bug_report_cases_is_singular(case_count: usize) -> bool;
        pub fn aq_bridge_bug_report_standing_tag_valid(standing_tag: u8) -> bool;
        pub fn aq_bridge_bug_report_runs_with_mode(has_provider: bool, has_model: bool) -> u8;
        pub fn aq_bridge_bug_report_author_kind(author_tag: u8) -> u8;
        pub fn aq_bridge_notice_limit_key_uses_window_id(
            has_window_id: bool,
            window_id_len: usize,
        ) -> bool;
        pub fn aq_bridge_notice_limit_is_over(
            has_then: bool,
            then_ms: u64,
            has_now: bool,
            now_ms: u64,
            read_at_ms: u64,
        ) -> bool;
        pub fn aq_bridge_notice_limit_adjusted_percent(
            has_reset: bool,
            prev_percent: u8,
            fall_cap_percent: u8,
        ) -> u8;
        pub fn aq_bridge_notice_limit_passed_highest(
            chosen: *const u8,
            chosen_len: usize,
            used_percent: f64,
            has_told: bool,
            told_percent: u8,
        ) -> u8;
        pub fn aq_bridge_assistant_goes_on(
            has_last_said: bool,
            last_said_ms: u64,
            is_running: bool,
            now_ms: u64,
            day_start_ms: u64,
        ) -> bool;
        pub fn aq_bridge_assistant_needs_consent(kind_tag: u8, starts_without_asking: bool)
            -> bool;
        pub fn aq_bridge_assistant_check_settings_of_kind(
            kind_tag: u8,
            starts_without_asking: bool,
            gives_tasks_without_asking: bool,
            has_about: bool,
            has_standing: bool,
            memory_mode_tag: u8,
        ) -> u8;
        pub fn aq_bridge_role_search_strip_prefix_offset(
            role_id: *const u8,
            role_id_len: usize,
        ) -> usize;
        pub fn aq_bridge_role_search_compare_rank(
            a_is_name: bool,
            a_in_words: bool,
            a_is_own: bool,
            a_words: usize,
            a_words_in_name: usize,
            b_is_name: bool,
            b_in_words: bool,
            b_is_own: bool,
            b_words: usize,
            b_words_in_name: usize,
        ) -> i8;
        pub fn aq_bridge_role_search_retain_candidate(
            any_full_match: bool,
            matched_words: usize,
            wanted_len: usize,
        ) -> bool;
        pub fn aq_bridge_idea_filter_accepts(
            has_state_filter: bool,
            state_matches: bool,
            has_tag_filter: bool,
            tag_matches: bool,
            has_query_filter: bool,
            query_matches: bool,
        ) -> bool;
        pub fn aq_bridge_attention_is_at_rest(
            waits_for_person: bool,
            is_working: bool,
            waits_for_agent: bool,
            has_unseen_result: bool,
            waits_for_verdict: bool,
        ) -> bool;
        pub fn aq_bridge_attention_bucket(
            waits_for_person: bool,
            is_working: bool,
            waits_for_agent: bool,
            has_unseen_result: bool,
            waits_for_verdict: bool,
            is_parked: bool,
            session_ended: bool,
            has_worked: bool,
        ) -> u8;
        pub fn aq_bridge_attention_conversation_opens_slot(
            has_asks_in: bool,
            current_is_unseen: bool,
            has_any_unseen: bool,
            has_current: bool,
        ) -> u8;
        pub fn aq_bridge_attention_run_bucket(
            team_run_state_tag: u8,
            is_asking: bool,
            seen: bool,
        ) -> u8;
        pub fn aq_bridge_attention_refuse_putting_aside(
            kind_tag: u8,
            waits_for_person: bool,
            is_working: bool,
            session_ended: bool,
        ) -> u8;
        pub fn aq_bridge_attention_refuse_ending(
            in_team_run: bool,
            has_worked: bool,
            session_ended: bool,
        ) -> u8;
        pub fn aq_bridge_wake_hold_yields_to_force(hold_tag: u8) -> bool;
        pub fn aq_bridge_wake_hold_needs_person(hold_tag: u8) -> bool;
        pub fn aq_bridge_wake_hold_holds_what_follows(
            has_last_outcome: bool,
            exec_state_tag: u8,
            stopped_by_person: bool,
        ) -> bool;
        pub fn aq_bridge_wake_hold_evaluate(
            assistant_off: bool,
            agent_busy: bool,
            ticket_busy: bool,
            folder_in_setup: bool,
            handoff_hold: bool,
            session_ended: bool,
            kept_answers: bool,
            has_last_outcome: bool,
            exec_state_tag: u8,
            stopped_by_person: bool,
            is_chained_origin: bool,
            chained_turns: u32,
            chained_turns_limit: u32,
            forced: bool,
        ) -> u8;
        pub fn aq_bridge_quota_refusal_is_future_valid(at_ms: u64, now_ms: u64) -> bool;
        pub fn aq_bridge_quota_refusal_reset_from_fields(
            has_resets_at: bool,
            resets_at_secs: u64,
            has_retry_after: bool,
            retry_after_secs: u64,
            now_ms: u64,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_quota_refusal_fallback_ms(now_ms: u64) -> u64;
        pub fn aq_bridge_team_step_rights_browser_once_over(
            has_browser: bool,
            browser_open: bool,
        ) -> u8;
        pub fn aq_bridge_team_step_rights_join_workspace_edit(
            read_only: bool,
            has_own: bool,
            own_perm_tag: u8,
        ) -> u8;
        pub fn aq_bridge_team_step_rights_join_browser(
            has_step_browser: bool,
            step_browser_open: bool,
            has_own: bool,
            own_perm_tag: u8,
        ) -> u8;
        pub fn aq_bridge_leftover_agent_goes_before(
            a_has_worked: bool,
            a_worked_ms: u64,
            a_created_ms: u64,
            b_has_worked: bool,
            b_worked_ms: u64,
            b_created_ms: u64,
            a_id_lt_b_id: bool,
        ) -> bool;
        pub fn aq_bridge_send_guard_since_ms(window_ms: u64, repeat_ms: u64, now_ms: u64) -> u64;
        pub fn aq_bridge_send_guard_evaluate(
            has_recent_duplicate: bool,
            sender_recent_count: usize,
            per_sender: usize,
            pair_recent_count: usize,
            per_pair: usize,
        ) -> u8;
        pub fn aq_bridge_talk_parse_read_from(
            text: *const u8,
            text_len: usize,
            out_seq: *mut u64,
            out_seq_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_parse_hhmm(
            value: *const u8,
            value_len: usize,
            out_minute: *mut u32,
            out_minute_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_webhook_secret_allowed(
            trigger_scope_tag: u8,
            has_trigger_project: bool,
            trigger_project: *const u8,
            trigger_project_len: usize,
            secret_scope_tag: u8,
            has_secret_scope_id: bool,
            secret_scope_id: *const u8,
            secret_scope_id_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_refuse_restricted_non_agent(
            restriction_enabled: bool,
            is_for_assistant: bool,
            has_target_team: bool,
            has_board_action: bool,
        ) -> bool;
        pub fn aq_bridge_trigger_refuse_run_by_assistant(
            is_global_scope: bool,
            is_new_chat_exec: bool,
            is_for_assistant: bool,
            restriction_enabled: bool,
            has_model_override: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_validate_limits_bounds(
            reset_hours: u32,
            pause_after_failures: u32,
            auto_close_idle_minutes: u32,
            has_target_role: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_validate_webhook_bounds(
            replay_window_secs: u32,
            coalesce_ms: u64,
        ) -> u8;
        pub fn aq_bridge_trigger_validate_quota_bounds(
            provider_blank: bool,
            is_before_reset: bool,
            lead_minutes: u32,
            min_percent: u8,
        ) -> u8;

        // Batch Kova-17 (ABI v20)
        pub fn aq_bridge_change_kind_of(change_tag: u8) -> u8;
        pub fn aq_bridge_change_thing_kind(change_tag: u8, has_provider: bool) -> u8;
        pub fn aq_bridge_change_is_about_same_shape(
            a_tag: u8,
            b_tag: u8,
            same_var_owner_and_name: bool,
            same_setting_key: bool,
            same_payload: bool,
        ) -> bool;
        pub fn aq_bridge_change_take_verdict(
            found_existing: bool,
            same_as_existing: bool,
            current_len: usize,
        ) -> u8;
        pub fn aq_bridge_team_progress_branch_split_rejected(
            stay_count: usize,
            leave_count: usize,
        ) -> bool;
        pub fn aq_bridge_team_progress_refresh_state(
            cur_run_state_tag: u8,
            has_unknown: bool,
            has_failed: bool,
            has_waiting: bool,
            waiting_reason_tag: u8,
            has_working: bool,
            has_waiting_routes: bool,
        ) -> u16;
        pub fn aq_bridge_team_progress_is_standing_attempt(
            attempt_state_tag: u8,
            superseded: bool,
        ) -> bool;
        pub fn aq_bridge_team_progress_is_superseded_entry(
            same_node: bool,
            a_has_lane: bool,
            b_has_lane: bool,
            same_lane: bool,
            both_same_entry: bool,
            same_branch: bool,
            a_cycle: u32,
            a_attempt_no: u32,
            b_cycle: u32,
            b_attempt_no: u32,
        ) -> bool;
        pub fn aq_bridge_team_progress_release_action(
            has_branch: bool,
            branch_open: bool,
            all_branches_joined: bool,
            next_cycle: u32,
            max_cycles: u32,
            extra_cycles: u32,
        ) -> u8;
        pub fn aq_bridge_team_progress_needs_decision(
            run_state_tag: u8,
            any_non_answer_standing: bool,
        ) -> bool;
        pub fn aq_bridge_retold_budget_after_brief(brief_chars: usize) -> usize;
        pub fn aq_bridge_retold_goes_along(entry_kind_tag: u8) -> bool;
        pub fn aq_bridge_retold_tells_what_was_said(
            entry_kind_tag: u8,
            has_brief_payload: bool,
        ) -> bool;
        pub fn aq_bridge_retold_action_piece_cost(line_chars: usize, prev_piece_tag: u8) -> usize;
        pub fn aq_bridge_retold_truncate_keep_chars(
            char_count: usize,
            max_chars: usize,
            out_keep: *mut usize,
            out_keep_len: usize,
        ) -> bool;
        pub fn aq_bridge_fill_is_of_person(
            part_is_from_person: bool,
            has_source: bool,
            source_tag: u8,
        ) -> bool;
        pub fn aq_bridge_fill_entry_action(entry_kind_tag: u8) -> u8;
        pub fn aq_bridge_fill_compare_heavy_piece(
            a_bytes: u64,
            a_pictures: u64,
            a_seq: u64,
            b_bytes: u64,
            b_pictures: u64,
            b_seq: u64,
        ) -> i8;
        pub fn aq_bridge_fill_compare_source_used(
            a_bytes: u64,
            a_pictures: u64,
            a_times: u64,
            a_name: *const u8,
            a_name_len: usize,
            b_bytes: u64,
            b_pictures: u64,
            b_times: u64,
            b_name: *const u8,
            b_name_len: usize,
        ) -> i8;
        pub fn aq_bridge_settings_is_env_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_settings_is_reserved_env_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_settings_validate_env_entry(
            name: *const u8,
            name_len: usize,
            value: *const u8,
            value_len: usize,
        ) -> u8;
        pub fn aq_bridge_settings_validate_numeric_bounds(
            has_agent_counters: bool,
            agent_counters_from: u32,
            has_to_one: bool,
            to_one: u32,
            has_to_all: bool,
            to_all: u32,
            scope_tag: u8,
            has_memory_mode: bool,
            memory_mode_tag: u8,
        ) -> u8;
        pub fn aq_bridge_settings_is_external_safe_field(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_app_map_level_of_scope(scope_tag: u8) -> u8;
        pub fn aq_bridge_app_map_level_to_scope(level_tag: u8) -> u8;
        pub fn aq_bridge_app_map_level_from_str(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_app_map_strip_step_parens_span(
            step: *const u8,
            step_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_app_map_spot_needs_save(screen_save: bool, has_commands: bool) -> bool;
        pub fn aq_bridge_agent_setup_check_name(
            name: *const u8,
            name_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_agent_setup_check_instructions_len(char_count: usize) -> bool;
        pub fn aq_bridge_agent_setup_refuse_setting_up(
            by_kind_tag: u8,
            has_target_project: bool,
            same_project: bool,
        ) -> u8;
        pub fn aq_bridge_agent_setup_refuse_setup_of(
            by_kind_tag: u8,
            same_agent: bool,
            whom_kind_tag: u8,
            whom_has_project: bool,
            same_project: bool,
            whom_archived: bool,
            in_team_run: bool,
        ) -> u8;
        pub fn aq_bridge_agent_setup_kept_mode(before_tag: u8, after_tag: u8) -> u8;
        pub fn aq_bridge_agent_setup_refuse_memory(now_tag: u8, next_tag: u8) -> u8;
        pub fn aq_bridge_agent_setup_instructions_replace_verdict(
            has_read_version: bool,
            read_matches_current: bool,
            by_agent: bool,
        ) -> u8;
        pub fn aq_bridge_agent_choice_change_drops_model(
            has_provider_change: bool,
            provider_changed: bool,
            has_model_change: bool,
        ) -> bool;
        pub fn aq_bridge_agent_choice_check_effort_verdict(
            effort_specified: bool,
            has_catalogue: bool,
            catalogue_empty: bool,
            effort_in_catalogue: bool,
            model_specified: bool,
        ) -> u8;
        pub fn aq_bridge_agent_choice_refuse_role(
            kind_tag: u8,
            role_id: *const u8,
            role_id_len: usize,
        ) -> u8;
        pub fn aq_bridge_agent_choice_refuse_role_change(
            is_main: bool,
            kind_tag: u8,
            new_role_id: *const u8,
            new_role_id_len: usize,
            current_role_id: *const u8,
            current_role_id_len: usize,
            in_team_run: bool,
        ) -> u8;
        pub fn aq_bridge_module_setting_is_valid_key(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_module_setting_is_valid_module_id(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_module_setting_scope_allowed(scope_tag: u8) -> bool;
        pub fn aq_bridge_module_setting_parse_canonical_path(
            path: *const u8,
            path_len: usize,
            out_spans: *mut usize,
            out_spans_len: usize,
        ) -> bool;
        pub fn aq_bridge_module_setting_check_scope_limits(
            key_count: usize,
            encoded_bytes: usize,
        ) -> u8;
        pub fn aq_bridge_module_setting_check_spec_meta(
            existing_count: usize,
            adding_count: usize,
            scopes_empty: bool,
            all_scopes_allowed: bool,
            title_blank: bool,
            about_blank: bool,
            schema_depth: usize,
            spot_invalid: bool,
        ) -> u8;
        pub fn aq_bridge_knowledge_is_project_global_subroot_ci(
            seg: *const u8,
            seg_len: usize,
        ) -> bool;
        pub fn aq_bridge_knowledge_validate_memory_folder_path(
            note_scope_tag: u8,
            folder_path: *const u8,
            folder_path_len: usize,
        ) -> u8;
        pub fn aq_bridge_knowledge_validate_memory_cue(
            cue: *const u8,
            cue_len: usize,
            out_chars: *mut usize,
            out_chars_len: usize,
        ) -> u8;
        pub fn aq_bridge_knowledge_can_access_note_scope(
            agent_kind_tag: u8,
            note_scope_tag: u8,
            in_chain: bool,
        ) -> bool;
        pub fn aq_bridge_knowledge_may_change_notes(
            agent_kind_tag: u8,
            note_scope_tag: u8,
            in_chain: bool,
            is_own: bool,
            scope_id: *const u8,
            scope_id_len: usize,
        ) -> bool;
        pub fn aq_bridge_knowledge_skill_layer_counts(
            scope_tag: u8,
            skip_ambient: bool,
            skills_mode_tag: u8,
        ) -> bool;
        pub fn aq_bridge_knowledge_toolkit_can_include_skill(
            tk_scope_tag: u8,
            tk_has_project: bool,
            skill_scope_tag: u8,
            same_project: bool,
        ) -> bool;
        pub fn aq_bridge_knowledge_new_library_slug_check(
            raw_title: *const u8,
            raw_title_len: usize,
            has_given: bool,
            given: *const u8,
            given_len: usize,
        ) -> u8;
        pub fn aq_bridge_conversation_execution_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_conversation_execution_state_is_active(state_tag: u8) -> bool;
        pub fn aq_bridge_conversation_execution_to_turn_state(exec_state_tag: u8) -> u8;
        pub fn aq_bridge_conversation_turn_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_conversation_entry_kind_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_conversation_title_plan(
            message: *const u8,
            message_len: usize,
            has_files: bool,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> u8;
        pub fn aq_bridge_mail_status_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_mail_send_per_sender_limit(is_coordinator: bool) -> usize;
        pub fn aq_bridge_mail_check_texts(
            subject_blank: bool,
            subject_chars: usize,
            body_blank: bool,
            body_chars: usize,
        ) -> u8;
        pub fn aq_bridge_mail_check_checkpoint_fields(
            state_blank: bool,
            next_action_blank: bool,
            state_chars: usize,
            decisions_chars: usize,
            evidence_chars: usize,
            blockers_chars: usize,
            next_action_chars: usize,
        ) -> u8;
        pub fn aq_bridge_mail_check_unanswered_subject(
            has_last: bool,
            is_mine: bool,
            status_tag: u8,
            last_at_ms: u64,
            now_ms: u64,
            out_minutes: *mut u64,
            out_minutes_len: usize,
        ) -> bool;
        pub fn aq_bridge_mail_check_exchange_budget(
            current_count: u32,
            limit: u32,
            has_checkpoint: bool,
            out_next: *mut u32,
            out_next_len: usize,
        ) -> u8;
        pub fn aq_bridge_mail_subject_has_re_prefix(subject: *const u8, subject_len: usize)
            -> bool;
        pub fn aq_bridge_epic_plan_check_header(
            line_count: usize,
            has_epic: bool,
            epic_title_blank: bool,
            has_run: bool,
        ) -> u8;
        pub fn aq_bridge_epic_plan_check_line_rules(
            title_blank: bool,
            has_agent: bool,
            has_team: bool,
            self_ref: bool,
            unknown_ref: bool,
            parent_is_part: bool,
        ) -> u8;
        pub fn aq_bridge_epic_plan_agreed_run_verdict(
            epic_runs_already: bool,
            has_epic: bool,
            has_plan_run: bool,
            terms_run_tag: u8,
        ) -> u8;
        pub fn aq_bridge_epic_plan_check_agreed_kept(
            unknown_leave_out: bool,
            total_lines: usize,
            gone_count: usize,
        ) -> u8;
        pub fn aq_bridge_domain_agent_kind_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_domain_agent_purpose_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_domain_agent_is_restricted_by_role(
            agent_kind_tag: u8,
            role_restricted: bool,
        ) -> bool;
        pub fn aq_bridge_worktree_merge_state_is_outstanding(state_tag: u8) -> bool;
        pub fn aq_bridge_worktree_obstacle_can_be_overruled(obstacle_tag: u8) -> bool;
        pub fn aq_bridge_worktree_removal_obstacles_mask(
            agent_working: bool,
            command_running: bool,
            in_setup: bool,
            ticket_open: bool,
            merge_outstanding: bool,
            condition_ok: bool,
            uncommitted_files: usize,
            unmerged_commits: usize,
            delete_branch: bool,
        ) -> u16;
        pub fn aq_bridge_worktree_may_clean_up(
            keep: bool,
            has_ticket: bool,
            merge_state_tag: u8,
            idle_ms: u64,
            obstacles_empty: bool,
        ) -> bool;
        pub fn aq_bridge_worktree_cleanup_deletes_branch(
            merge_state_tag: u8,
            provenance_tag: u8,
        ) -> u8;
        pub fn aq_bridge_worktree_slug_cut_len(slug: *const u8, slug_len: usize) -> usize;
        pub fn aq_bridge_mention_is_word_cp(cp: u32) -> bool;
        pub fn aq_bridge_mention_goes_on(rest: *const u8, rest_len: usize) -> bool;
        pub fn aq_bridge_mention_at_sign_starts_mention(
            text: *const u8,
            text_len: usize,
            at_byte: usize,
        ) -> bool;
        pub fn aq_bridge_mention_final_resolution_kind(
            everyone: bool,
            readers_empty: bool,
            has_valid_selected: bool,
        ) -> u8;
        pub fn aq_bridge_lesson_words_without_command_start(
            text: *const u8,
            text_len: usize,
        ) -> usize;
        pub fn aq_bridge_lesson_words_fence_step(
            fence_state: u8,
            trimmed_line: *const u8,
            trimmed_line_len: usize,
        ) -> u8;
        pub fn aq_bridge_lesson_words_part_should_split(
            current_chars: usize,
            next_msg_chars: usize,
            msgs_in_part: usize,
        ) -> bool;
        pub fn aq_bridge_lesson_words_budget_step(
            is_full: bool,
            room: usize,
            msg_chars: usize,
            out_room: *mut usize,
            out_room_len: usize,
        ) -> bool;
        pub fn aq_bridge_lesson_words_needs_beginning_ellipsis(char_count: usize) -> bool;
        pub fn aq_bridge_protocol_tool_bit(name: *const u8, name_len: usize) -> u32;
        pub fn aq_bridge_protocol_has_any_sentence(kind_tag: u8, tool_mask: u32) -> bool;
        pub fn aq_bridge_protocol_coordinator_start_mode(tool_mask: u32) -> u8;
        pub fn aq_bridge_protocol_coordinator_later_mode(tool_mask: u32) -> u8;
        pub fn aq_bridge_protocol_assistant_start_mode(tool_mask: u32) -> u8;
        pub fn aq_bridge_coordinator_refuse_to_coordinate(
            kind_tag: u8,
            archived: bool,
            is_leaving: bool,
            in_team_run: bool,
            has_tickets: bool,
            has_delegations: bool,
        ) -> u8;
        pub fn aq_bridge_coordinator_is_seat_conflict(
            group_tag: u8,
            decided_by_tag: u8,
            allowed: bool,
        ) -> bool;
        pub fn aq_bridge_coordinator_wish_after_assigning(app_wants: bool) -> u8;
        pub fn aq_bridge_coordinator_wish_after_undo(now_tag: u8, before_tag: u8) -> u8;
        pub fn aq_bridge_module_value_parse_micros(
            raw: *const u8,
            raw_len: usize,
            out_words: *mut u64,
            out_words_len: usize,
        ) -> u8;
        pub fn aq_bridge_module_value_format_micros_into(
            lo: u64,
            hi: u64,
            out: *mut u8,
            out_len: usize,
        ) -> usize;
        pub fn aq_bridge_module_value_depth_ok(depth: usize) -> bool;
        pub fn aq_bridge_backlog_column_starts_work(
            has_prompt_rule: bool,
            prompt_mode_tag: u8,
            col_slug: *const u8,
            col_slug_len: usize,
        ) -> bool;
        pub fn aq_bridge_backlog_column_gives_back(
            enabled: bool,
            has_prompt_rule: bool,
            prompt_mode_tag: u8,
        ) -> bool;
        pub fn aq_bridge_backlog_refuse_unattended_start(agent_locked: bool, blocked: bool) -> u8;
        pub fn aq_bridge_backlog_evaluate_move(
            actor_tag: u8,
            agent_limited: bool,
            actor_is_author: bool,
            has_expected_seq: bool,
            expected_seq: u64,
            task_seq: u64,
            has_if_col: bool,
            if_col_matches: bool,
            same_col: bool,
            to_enabled: bool,
            to_starts_work: bool,
            task_locked: bool,
            blocked: bool,
            task_is_epic: bool,
            has_reviewer: bool,
            from_is_review: bool,
            to_is_review: bool,
            to_is_done: bool,
            open_checklist: usize,
            ack_checklist: bool,
            open_children: usize,
            ack_children: bool,
            has_author: bool,
            feedback_blank: bool,
        ) -> u8;
        pub fn aq_bridge_prepared_is_valid_delay_minutes(minutes: u32) -> bool;
        pub fn aq_bridge_prepared_delay_moment_ms(
            now_ms: u64,
            minutes: u32,
            out_ms: *mut u64,
            out_ms_len: usize,
        ) -> bool;
        pub fn aq_bridge_prepared_limit_send_at_ms(resets_at_ms: u64) -> u64;
        pub fn aq_bridge_prepared_limit_after(
            self_resets_at_ms: u64,
            self_is_used_up: bool,
            has_read_window: bool,
            read_resets_at_ms: u64,
            read_is_used_up: bool,
            now_ms: u64,
            out_resets_at_ms: *mut u64,
            out_resets_at_ms_len: usize,
        ) -> u8;
        pub fn aq_bridge_prepared_moved_before_index(
            order: *const u64,
            order_len: usize,
            moved: u64,
            has_before: bool,
            before: u64,
            out_insert_at: *mut usize,
            out_insert_at_len: usize,
        ) -> u8;
        pub fn aq_bridge_backlog_evaluate_submission(
            col_is_review: bool,
            col_is_done: bool,
            task_kind_tag: u8,
            has_author: bool,
            reviewer_is_author: bool,
            summary_blank: bool,
            open_checklist: usize,
            ack_checklist: bool,
        ) -> u8;
        pub fn aq_bridge_backlog_evaluate_review(
            col_is_review: bool,
            actor_tag: u8,
            actor_is_author: bool,
            actor_is_reviewer: bool,
            approved: bool,
            task_kind_tag: u8,
            open_children: usize,
            ack_children: bool,
            feedback_blank: bool,
            task_locked: bool,
            author_reachable: bool,
        ) -> u8;
        pub fn aq_bridge_prices_is_row_active(row_from_ms: u64, at_ms: u64) -> bool;
        pub fn aq_bridge_prices_uses_long_tier(
            has_long: bool,
            above_tokens: u64,
            asked_tokens: u64,
        ) -> bool;
        pub fn aq_bridge_prices_scheduled_effective_ms(kind_tag: u8) -> u64;
        pub fn aq_bridge_prices_lookup_millidollars_per_m(
            model: *const u8,
            model_len: usize,
            at_ms: u64,
            asked_tokens: u64,
            out_rates: *mut u64,
            out_rates_len: usize,
        ) -> u8;
        pub fn aq_bridge_session_pace_check_sorted(
            sorted_earlier_ms: *const u64,
            sorted_earlier_ms_len: usize,
            now_ms: u64,
            gap_ms: u64,
            window_ms: u64,
            most: usize,
        ) -> u64;
        pub fn aq_bridge_session_restart_pace_check(
            earlier_ms: *const u64,
            earlier_ms_len: usize,
            now_ms: u64,
        ) -> u64;
        pub fn aq_bridge_session_render_wait_plan(
            wait_ms: u64,
            out_value: *mut u64,
            out_value_len: usize,
        ) -> u8;
        pub fn aq_bridge_session_restart_hold_until(since_ms: u64) -> u64;
        pub fn aq_bridge_session_check_restart_bounds(
            prompt_blank: bool,
            prompt_chars: usize,
            metadata_is_object: bool,
            metadata_bytes: usize,
        ) -> u8;
        pub fn aq_bridge_session_change_when_idle(
            is_own_restart: bool,
            has_ended: bool,
            ended_state_tag: u8,
            brief_source_tag: u8,
            something_was_said: bool,
        ) -> u8;
        pub fn aq_bridge_session_change_when_written(ended_state_tag: u8) -> u8;
        pub fn aq_bridge_session_change_lineage(has_target: bool, brief_source_tag: u8) -> u8;
        pub fn aq_bridge_session_recovery_refuse(
            is_caller: bool,
            is_closed: bool,
            session_ended: bool,
            runs_team_step: bool,
            has_conversation: bool,
            waits_for_person: bool,
            is_running: bool,
            action_tag: u8,
        ) -> u8;
        pub fn aq_bridge_backlog_choose_executor(
            has_column: bool,
            column_overrides: bool,
            has_assignee: bool,
            has_previous_worker: bool,
            has_fallback: bool,
        ) -> u8;
        pub fn aq_bridge_backlog_is_own_ticket(
            actor_works_on_tickets: bool,
            has_worker: bool,
            actor_is_worker: bool,
            has_assignee: bool,
            actor_is_assignee: bool,
        ) -> bool;
        pub fn aq_bridge_backlog_passes_on(
            again: bool,
            has_mode: bool,
            mode_tag: u8,
            has_worker: bool,
            has_returns_to: bool,
            returns_to_is_actor: bool,
            column_agent_matches_template: bool,
            column_agent_is_actor_or_principal: bool,
        ) -> bool;
        pub fn aq_bridge_backlog_decide_start(
            column_starts_work: bool,
            task_kind_tag: u8,
            status_only: bool,
            actor_tag: u8,
            has_eff_mode: bool,
            eff_mode_tag: u8,
            again: bool,
            has_message: bool,
            column_has_instruction: bool,
            caller_is_outside: bool,
            actor_is_own_ticket: bool,
            actor_passes_on: bool,
            has_worker: bool,
            worker_busy: bool,
            team_running: bool,
            agent_starts_24h: u32,
            agent_start_limit: u32,
            rule_overrides_ticket: bool,
            rule_has_agent: bool,
            task_has_team: bool,
            has_returns_to: bool,
            returns_to_is_worker: bool,
            has_template: bool,
            template_matches_worker_or_principal: bool,
        ) -> u8;
        pub fn aq_bridge_new_work_has_ticket(work_kind_tag: u8, has_optional_task_id: bool)
            -> bool;
        pub fn aq_bridge_new_work_browsers_has_notice(
            browsers_kind_tag: u8,
            steps_count: usize,
        ) -> bool;
        pub fn aq_bridge_new_work_strip_team_browser_notice_len(
            old_context: *const u8,
            old_context_len: usize,
            acceptance: *const u8,
            acceptance_len: usize,
        ) -> usize;
        pub fn aq_bridge_new_work_strip_agent_browser_notice_len(
            old_context: *const u8,
            old_context_len: usize,
            has_last_text: bool,
            last_text: *const u8,
            last_text_len: usize,
        ) -> usize;
        pub fn aq_bridge_rights_kept_by_refusal_kind(
            kept_kind_tag: u8,
            role_builtin: bool,
            rule_scope_tag: u8,
            rule_locked: bool,
            right_group_tag: u8,
        ) -> u8;
        pub fn aq_bridge_rights_kept_by_place_tag(
            kept_kind_tag: u8,
            role_builtin: bool,
            rule_scope_tag: u8,
            right_group_tag: u8,
        ) -> u8;
        pub fn aq_bridge_rights_under_role_qa_grants_browser(
            policy_archived: bool,
            role_builtin: bool,
            role_id: *const u8,
            role_id_len: usize,
            browser_decided_by_tag: u8,
        ) -> bool;
        pub fn aq_bridge_rights_under_role_locks_workspace_edit(
            policy_archived: bool,
            agent_kind_tag: u8,
            role_restricted: bool,
        ) -> bool;
        pub fn aq_bridge_delegation_after_turn_start_moves(
            state_tag: u8,
            has_blocker: bool,
            blocker_kind_tag: u8,
        ) -> bool;
        pub fn aq_bridge_delegation_concerns_issuer(
            state_tag: u8,
            has_blocker: bool,
            blocker_kind_tag: u8,
            blocker_has_ref: bool,
        ) -> bool;
        pub fn aq_bridge_delegation_whose_move(
            state_tag: u8,
            has_blocker: bool,
            blocker_kind_tag: u8,
            blocker_has_ref: bool,
        ) -> u8;
        pub fn aq_bridge_delegation_settle_step(has_lacks: bool, outcome_tag: u8) -> u8;
        pub fn aq_bridge_midturn_next_words_of(
            reads_tag: u8,
            opens_files: bool,
            is_program_cmd: bool,
            has_files: bool,
        ) -> u8;
        pub fn aq_bridge_midturn_wake_is_typed(
            is_policy: bool,
            is_channel: bool,
            source_tag: u8,
            from_is_agent: bool,
        ) -> bool;
        pub fn aq_bridge_midturn_wake_has_to_wait(
            is_typed_command: bool,
            turn_opens_files: bool,
            has_files: bool,
        ) -> bool;
        pub fn aq_bridge_midturn_wake_is_of_this_turn(
            created_at_ms: u64,
            has_released_at: bool,
            released_at_ms: u64,
            turn_started_at_ms: u64,
        ) -> bool;
        pub fn aq_bridge_midturn_wake_eligible_with_letters(
            is_typed: bool,
            source_tag: u8,
            has_turn: bool,
            steer_into_matches_turn: bool,
            from_is_agent: bool,
        ) -> bool;
        pub fn aq_bridge_midturn_takes_mask(
            started_at_ms: u64,
            eligible: *const bool,
            eligible_len: usize,
            has_to_wait: *const bool,
            has_to_wait_len: usize,
            source_tags: *const u8,
            source_tags_len: usize,
            created_at_ms: *const u64,
            created_at_ms_len: usize,
            released_at_ms: *const u64,
            released_at_ms_len: usize,
            out_take: *mut u8,
            out_take_len: usize,
        ) -> usize;

        // Batch Kova-18 (ABI v21)
        pub fn aq_bridge_app_map_answer_note_kind(
            found_count: usize,
            any_has_on: bool,
            question: *const u8,
            question_len: usize,
        ) -> u8;
        pub fn aq_bridge_app_map_answer_how_mode(has_how: bool, found_count: usize) -> u8;
        pub fn aq_bridge_app_map_answer_spot_id_kind(
            level_tag: u8,
            has_project_id: bool,
            has_assistant_id: bool,
        ) -> u8;
        pub fn aq_bridge_app_map_answer_who_sets_mode(
            has_set_tool: bool,
            hand_tag: u8,
            who: *const u8,
            who_len: usize,
        ) -> u8;
        pub fn aq_bridge_app_map_answer_by_whom_mode(
            has_any_has: bool,
            has_any_off: bool,
            has_why: bool,
            has_who: bool,
        ) -> u8;
        pub fn aq_bridge_assistant_words_place_flags(
            is_main: bool,
            about: *const u8,
            about_len: usize,
            others_count: usize,
            gives_tasks: bool,
        ) -> u8;
        pub fn aq_bridge_assistant_words_other_about_is_blank(
            about: *const u8,
            about_len: usize,
        ) -> bool;
        pub fn aq_bridge_assistant_words_wishes_trim_span(
            instructions: *const u8,
            instructions_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_assistant_words_one_line_len(text: *const u8, text_len: usize) -> usize;
        pub fn aq_bridge_backlog_brief_description_mode(
            continued: bool,
            takes_prompts: bool,
            description: *const u8,
            description_len: usize,
        ) -> u8;
        pub fn aq_bridge_backlog_brief_section_mask(
            continued: bool,
            has_meanwhile: bool,
            review_round: u32,
            has_related: bool,
            earlier_comments: usize,
        ) -> u8;
        pub fn aq_bridge_backlog_brief_relation_label_tag(link_kind_tag: u8, outgoing: bool) -> u8;
        pub fn aq_bridge_backlog_brief_quote_span(
            text: *const u8,
            text_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_backlog_brief_review_round_display(review_round: u32) -> u32;
        pub fn aq_bridge_backlog_brief_news_flags(
            news_kind_tag: u8,
            merged: bool,
            ready_count: usize,
            has_why: bool,
            last_words: *const u8,
            last_words_len: usize,
        ) -> u8;
        pub fn aq_bridge_backlog_settings_after_done_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_backlog_settings_key_slot(key: *const u8, key_len: usize) -> u8;
        pub fn aq_bridge_backlog_settings_is_set(
            key: *const u8,
            key_len: usize,
            present_mask: u8,
        ) -> bool;
        pub fn aq_bridge_backlog_settings_normalize_cmd_span(
            command: *const u8,
            command_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_caller_project_scope_allows(scope_tag: u8, in_allowed_set: bool) -> bool;
        pub fn aq_bridge_caller_origin_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_caller_scope_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_caller_can_mutate_project(
            caller_scope_tag: u8,
            project_scope_tag: u8,
            in_allowed_set: bool,
        ) -> bool;
        pub fn aq_bridge_chat_page_utf8_floor_char_boundary(
            text: *const u8,
            text_len: usize,
            index: usize,
        ) -> usize;
        pub fn aq_bridge_chat_page_shorten_tool_field(
            text: *const u8,
            text_len: usize,
            is_output: bool,
            compact: bool,
            out_cut: *mut usize,
            out_cut_len: usize,
        ) -> u8;
        pub fn aq_bridge_chat_page_json_kind_shortenable(json_kind_tag: u8) -> bool;
        pub fn aq_bridge_chat_page_limit_value(kind_tag: u8) -> usize;
        pub fn aq_bridge_context_identity_kind_label_tag(kind_tag: u8) -> u8;
        pub fn aq_bridge_context_identity_project_line_mode(
            project_name: *const u8,
            project_name_len: usize,
            project_path: *const u8,
            project_path_len: usize,
        ) -> u8;
        pub fn aq_bridge_context_identity_includes_assistant_scope(kind_tag: u8) -> bool;
        pub fn aq_bridge_context_identity_header_line_count(
            kind_tag: u8,
            project_name: *const u8,
            project_name_len: usize,
            project_path: *const u8,
            project_path_len: usize,
        ) -> usize;
        pub fn aq_bridge_context_sections_compare_skills(
            slug_a: *const u8,
            slug_a_len: usize,
            id_a: *const u8,
            id_a_len: usize,
            slug_b: *const u8,
            slug_b_len: usize,
            id_b: *const u8,
            id_b_len: usize,
        ) -> i8;
        pub fn aq_bridge_context_sections_skill_part_mask(
            description: *const u8,
            description_len: usize,
            body_md: *const u8,
            body_md_len: usize,
        ) -> u8;
        pub fn aq_bridge_context_sections_total_bytes(
            section_bytes: *const usize,
            section_bytes_len: usize,
        ) -> usize;
        pub fn aq_bridge_context_sections_rendered_prompt_bytes(
            title_bytes: *const usize,
            title_bytes_len: usize,
            content_bytes: *const usize,
            content_bytes_len: usize,
        ) -> usize;
        pub fn aq_bridge_context_assembler_file_access(
            has_enabled_tools: bool,
            workspace_edit_allowed: bool,
        ) -> u8;
        pub fn aq_bridge_context_assembler_position_mask(
            kind_tag: u8,
            has_limits: bool,
            has_seat_news: bool,
        ) -> u8;
        pub fn aq_bridge_context_assembler_persona_source(
            custom_prompt: *const u8,
            custom_prompt_len: usize,
            role_instructions: *const u8,
            role_instructions_len: usize,
        ) -> u8;
        pub fn aq_bridge_context_assembler_memory_sections_mask(
            memory_mode_tag: u8,
            always_memorize: bool,
            has_memory_save: bool,
            memory_index_md: *const u8,
            memory_index_md_len: usize,
        ) -> u8;
        pub fn aq_bridge_context_assembler_include_wishes(
            kind_tag: u8,
            standing_instructions: *const u8,
            standing_instructions_len: usize,
        ) -> bool;
        pub fn aq_bridge_context_assembler_extra_gates_mask(
            minimal: bool,
            include_in_minimal: bool,
            shares_folder: bool,
            has_enabled_tools: bool,
            workspace_edit_allowed: bool,
            has_task_type: bool,
            has_work_type: bool,
        ) -> u8;
        pub fn aq_bridge_conversation_use_tokens_add(
            cur_vals: *const u64,
            cur_vals_len: usize,
            cur_at_least: bool,
            add_vals: *const u64,
            add_vals_len: usize,
            out_vals: *mut u64,
            out_vals_len: usize,
        ) -> bool;
        pub fn aq_bridge_conversation_use_turn_lacks_flags(
            is_over: bool,
            cur_lacks_tokens: bool,
            cur_lacks_cost: bool,
            has_tokens: bool,
            are_tokens_at_least: bool,
            has_cost: bool,
            is_cost_at_least: bool,
        ) -> u8;
        pub fn aq_bridge_conversation_use_compare_model_used(
            a_has_cost: bool,
            a_cost_bits: u64,
            a_turns: u64,
            b_has_cost: bool,
            b_cost_bits: u64,
            b_turns: u64,
        ) -> i8;
        pub fn aq_bridge_conversation_use_sum_worked_ms(
            worked_ms: *const u64,
            worked_ms_len: usize,
        ) -> u64;
        pub fn aq_bridge_conversation_use_has_cost_shares(
            without_price_count: usize,
            shares_present: bool,
        ) -> bool;
        pub fn aq_bridge_copies_refuse_copy_reason(kind_tag: u8) -> u8;
        pub fn aq_bridge_copies_without_word_span(
            name: *const u8,
            name_len: usize,
            word_tag: u8,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_copies_stand_alone_keeps_provider(
            own_has_provider: bool,
            own_provider: *const u8,
            own_provider_len: usize,
            saved_has_provider: bool,
            saved_provider: *const u8,
            saved_provider_len: usize,
        ) -> bool;
        pub fn aq_bridge_copies_template_not_kept_mask(
            setup_env_len: usize,
            profile_env_len: usize,
            beside_group: bool,
            profile_has_group: bool,
            beside_first_message: bool,
            beside_memory: bool,
        ) -> u8;
        pub fn aq_bridge_copies_template_portrait_uses_followed(portrait_is_template: bool)
            -> bool;
        pub fn aq_bridge_hub_anomaly_quota_dismissal_matches(
            finding_id: *const u8,
            finding_id_len: usize,
            stored_id: *const u8,
            stored_id_len: usize,
        ) -> bool;
        pub fn aq_bridge_hub_anomaly_quota_account_is_default(
            account_key: *const u8,
            account_key_len: usize,
        ) -> bool;
        pub fn aq_bridge_hub_anomaly_auto_paused_trigger_fires(
            enabled: bool,
            consecutive_failures: u32,
            pause_after_failures: u32,
        ) -> bool;
        pub fn aq_bridge_hub_anomaly_quota_severity(used_percent: f64) -> u8;
        pub fn aq_bridge_hub_anomaly_branch_collision_place(
            has_project_id: bool,
            has_task_id: bool,
        ) -> u8;
        pub fn aq_bridge_hub_anomaly_id_uses_occurrence(occ: *const u8, occ_len: usize) -> bool;
        pub fn aq_bridge_hub_home_folder_name_match_verdict(
            exact_id_found: bool,
            fitting_count: usize,
        ) -> u8;
        pub fn aq_bridge_hub_home_folder_path_outcome(
            has_inside: bool,
            missing_count: usize,
            any_missing_empty: bool,
        ) -> u8;
        pub fn aq_bridge_hub_home_folder_has_empty_segment(
            path: *const u8,
            path_len: usize,
        ) -> bool;
        pub fn aq_bridge_hub_home_folder_count_segments(path: *const u8, path_len: usize) -> usize;
        pub fn aq_bridge_hub_home_folder_walk_path_indices(
            start_idx: usize,
            parent_idx: *const usize,
            parent_idx_len: usize,
            out_order: *mut usize,
            out_order_len: usize,
        ) -> usize;
        pub fn aq_bridge_hub_workspace_kind_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_hub_dispatch_status_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_hub_anomaly_severity_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_hub_anomaly_category_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_hub_turn_silence_remaining_ms(
            has_ends_at: bool,
            ends_at_ms: u64,
            now_ms: u64,
        ) -> u64;
        pub fn aq_bridge_instruction_news_section_changed(
            was_present: bool,
            content_eq: bool,
            arrived: bool,
            was_spoken_of: bool,
        ) -> bool;
        pub fn aq_bridge_instruction_news_section_gone(
            in_after: bool,
            in_known: bool,
            arrived: bool,
            was_spoken_of: bool,
        ) -> bool;
        pub fn aq_bridge_instruction_news_emit_mode(
            now_len: usize,
            changed_len: usize,
            gone_len: usize,
            any_names_another: bool,
        ) -> u8;
        pub fn aq_bridge_instruction_news_trim_heading_span(
            line: *const u8,
            line_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_instruction_news_line_matches_ascii_ci(
            line: *const u8,
            line_len: usize,
            own_title: *const u8,
            own_title_len: usize,
            other_title: *const u8,
            other_title_len: usize,
        ) -> bool;
        pub fn aq_bridge_memory_folders_one_line_into(
            text: *const u8,
            text_len: usize,
            out: *mut u8,
            out_len: usize,
        ) -> usize;
        pub fn aq_bridge_memory_folders_trim_slashes_span(
            path: *const u8,
            path_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_memory_folders_key_lies_in(
            path_key: *const u8,
            path_key_len: usize,
            folder_key: *const u8,
            folder_key_len: usize,
        ) -> bool;
        pub fn aq_bridge_memory_folders_choose_rollup_depth(
            count_d1: usize,
            count_d2: usize,
            count_d3: usize,
        ) -> u8;
        pub fn aq_bridge_memory_folders_missing_hint_kind(
            folders_count: usize,
            paths_count: usize,
        ) -> u8;
        pub fn aq_bridge_memory_pointer_owner_rank(
            note_scope_tag: u8,
            scope_id: *const u8,
            scope_id_len: usize,
            in_names: bool,
            in_own: bool,
        ) -> u8;
        pub fn aq_bridge_memory_pointer_heading_kind(rank: u8, is_assistant_kind: bool) -> u8;
        pub fn aq_bridge_memory_pointer_only_folders(notes_count: usize) -> bool;
        pub fn aq_bridge_memory_pointer_folder_line_flags(count: usize, folder_empty: bool) -> u8;
        pub fn aq_bridge_memory_pointer_how_to_read_mask(
            only_folders: bool,
            has_memory_list: bool,
            has_memory_get: bool,
        ) -> u8;
        pub fn aq_bridge_module_patch_root_kind_verdict(json_kind_tag: u8) -> u8;
        pub fn aq_bridge_module_patch_is_unchanged_echo(
            has_before: bool,
            is_clear: bool,
            parsed_or_canon_eq: bool,
        ) -> bool;
        pub fn aq_bridge_module_patch_external_key_verdict(
            patch_present: bool,
            unchanged_echo: bool,
            remote_writable: bool,
        ) -> u8;
        pub fn aq_bridge_module_patch_apply_key_action(
            unchanged_echo: bool,
            is_registered: bool,
            scope_allowed: bool,
            is_clear: bool,
        ) -> u8;
        pub fn aq_bridge_module_patch_should_prune_module(remaining_keys: usize) -> bool;
        pub fn aq_bridge_module_schema_map_key_matches(
            pattern_tag: u8,
            max_len: usize,
            key: *const u8,
            key_len: usize,
        ) -> bool;
        pub fn aq_bridge_module_schema_check_int_range(
            micros_lo: u64,
            micros_hi: u64,
            min_val: i64,
            max_val: i64,
        ) -> u8;
        pub fn aq_bridge_module_schema_check_usd_cents_range(
            micros_lo: u64,
            micros_hi: u64,
            min_cents: i64,
            max_cents: i64,
        ) -> bool;
        pub fn aq_bridge_module_schema_check_text_len(
            text: *const u8,
            text_len: usize,
            max_chars: usize,
        ) -> bool;
        pub fn aq_bridge_module_schema_adapter_map_entry_verdict(
            key_valid: bool,
            has_schema: bool,
            has_prev: bool,
            prev_eq_val: bool,
        ) -> u8;
        pub fn aq_bridge_module_schema_check_collection_bounds(
            depth: usize,
            len: usize,
            max_len: usize,
        ) -> u8;
        pub fn aq_bridge_project_ref_is_active(has_archived_at: bool) -> bool;
        pub fn aq_bridge_project_ref_trim_named_span(
            has_named: bool,
            named: *const u8,
            named_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_project_ref_match_verdict(
            has_nonempty_name: bool,
            exact_id_found: bool,
            same_name_count: usize,
        ) -> u8;
        pub fn aq_bridge_project_ref_list_is_empty(count: usize) -> bool;
        pub fn aq_bridge_protocol_engine_api_compat() -> u32;
        pub fn aq_bridge_protocol_engine_phase_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_protocol_awake_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_protocol_power_source_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_protocol_error_code_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_protocol_control_op_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_questions_evidence_is_eligible(
            kind_tag: u8,
            state_tag: u8,
            has_action: bool,
            has_relayed_by: bool,
            has_lead: bool,
        ) -> bool;
        pub fn aq_bridge_questions_evidence_segment_nonblank(
            text: *const u8,
            text_len: usize,
        ) -> bool;
        pub fn aq_bridge_questions_evidence_include_answer_text(
            eligible: bool,
            has_answer_text: bool,
            answer_text: *const u8,
            answer_text_len: usize,
        ) -> bool;
        pub fn aq_bridge_session_brief_handover_message_plan(
            has_own: bool,
            own_msg: *const u8,
            own_msg_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> u8;
        pub fn aq_bridge_session_brief_handover_budget(
            head_chars: usize,
            title_chars: usize,
            request_chars: usize,
        ) -> usize;
        pub fn aq_bridge_session_brief_said_flags(said_tag: u8) -> u8;
        pub fn aq_bridge_session_brief_bad_end_kind(exec_state_tag: u8) -> u8;
        pub fn aq_bridge_session_brief_dedup_earlier_bad_ends(
            earlier_tags: *const u8,
            earlier_tags_len: usize,
            out_kinds: *mut u8,
            out_kinds_len: usize,
        ) -> usize;
        pub fn aq_bridge_session_brief_outcome_notice_mask(
            alone: bool,
            prompt_must_stand_first: bool,
            about_forks: usize,
            total_notice: usize,
            unanswered_count: usize,
        ) -> u8;
        pub fn aq_bridge_session_left_why_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_session_left_reason_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_session_left_reason_is_fork_specific(reason_tag: u8) -> bool;
        pub fn aq_bridge_session_left_folder_has_stays_clause(why_tag: u8, has_path: bool) -> bool;
        pub fn aq_bridge_setting_changes_kept_limit() -> usize;
        pub fn aq_bridge_setting_changes_core_spec_tracked(
            scope_in_spec: bool,
            is_kept_by_agent: bool,
        ) -> bool;
        pub fn aq_bridge_setting_changes_diff_mode(values_equal: bool, are_variables: bool) -> u8;
        pub fn aq_bridge_setting_changes_var_entry_action(
            in_before: bool,
            in_after: bool,
            values_equal: bool,
        ) -> u8;
        pub fn aq_bridge_setting_specs_find_index(key: *const u8, key_len: usize) -> u8;
        pub fn aq_bridge_setting_specs_scope_mask(idx: u8) -> u8;
        pub fn aq_bridge_setting_specs_accepts_kind(idx: u8) -> u8;
        pub fn aq_bridge_setting_specs_changed_by_kind(idx: u8) -> u8;
        pub fn aq_bridge_setting_specs_flags(idx: u8) -> u8;
        pub fn aq_bridge_team_identity_branch_slot_kind_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_team_identity_lane_is_main(
            root_discriminator: *const u8,
            root_discriminator_len: usize,
        ) -> bool;
        pub fn aq_bridge_team_identity_split_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_team_identity_branch_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_team_identity_delivery_kind_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_team_identity_continuation_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_team_place_is_ordered_step_kind(node_kind_tag: u8) -> bool;
        pub fn aq_bridge_team_place_go_on_should_visit(
            in_path: bool,
            has_known_depth: bool,
            known_depth: usize,
            path_len: usize,
        ) -> bool;
        pub fn aq_bridge_team_place_start_node_index(
            node_kinds: *const u8,
            node_kinds_len: usize,
        ) -> usize;
        pub fn aq_bridge_team_place_select_run_step(
            steps_count: usize,
            order_pos: *const usize,
            order_pos_len: usize,
            ended: *const bool,
            ended_len: usize,
            superseded: *const bool,
            superseded_len: usize,
            created_at_ms: *const u64,
            created_at_ms_len: usize,
            out_place: *mut usize,
            out_place_len: usize,
        ) -> bool;
        pub fn aq_bridge_team_shared_same_agent(
            node_idx: usize,
            node_continues_idx: usize,
            other_idx: usize,
            other_continues_idx: usize,
            node_count: usize,
        ) -> bool;
        pub fn aq_bridge_team_shared_as_worked_inherit_mask(
            has_first: bool,
            node_has_role: bool,
            node_has_prompt: bool,
            node_has_model: bool,
            node_has_effort: bool,
            node_has_provider: bool,
        ) -> u8;
        pub fn aq_bridge_team_shared_check_conversation_mask(
            has_continues: bool,
            node_is_agent: bool,
            first_exists: bool,
            first_is_agent: bool,
            same_node: bool,
            first_has_continues: bool,
            node_has_agent_id: bool,
            node_has_provider: bool,
            provider_matches_first: bool,
            follow_each_other: bool,
        ) -> u8;
        pub fn aq_bridge_team_shared_check_fallback_invalid(
            has_fallback_provider: bool,
            shared_steps_count: usize,
            effective_provider_matches_fallback: bool,
        ) -> bool;
        pub fn aq_bridge_team_shared_warn_own_judge(
            read_only: bool,
            has_continues_step: bool,
        ) -> bool;
        pub fn aq_bridge_telemetry_stats_format_plan_share_mode(percent: f64) -> u8;
        pub fn aq_bridge_telemetry_stats_compute_plan_share(
            window_used_percent: f64,
            subject_cost_usd: f64,
            window_total_cost_usd: f64,
            has_window_kind: bool,
        ) -> f64;
        pub fn aq_bridge_telemetry_stats_efficiency_is_partial(
            shipped: u64,
            measured: u64,
            any_item_partial: bool,
            any_period_partial: bool,
        ) -> bool;
        pub fn aq_bridge_telemetry_stats_nonneg_finite_valid(val: f64) -> bool;
        pub fn aq_bridge_telemetry_stats_cost_per_shipped(
            attributable_sum: f64,
            shipped: u64,
            measured: u64,
        ) -> f64;

        // Batch Kova-19 (ABI v22 — 115 C-ABI exports)
        pub fn aq_bridge_effective_settings_memory_mode(
            agent_kind_tag: u8,
            has_explicit: bool,
            explicit_mode_tag: u8,
        ) -> u8;
        pub fn aq_bridge_effective_settings_bool_flag(
            default_on: bool,
            has_sourced: bool,
            sourced_value: bool,
        ) -> bool;
        pub fn aq_bridge_effective_settings_u32_with_default(
            has_sourced: bool,
            sourced_value: u32,
            default_value: u32,
        ) -> u32;
        pub fn aq_bridge_effective_settings_switched_off_memory(
            has_memory_enabled: bool,
            memory_enabled: bool,
        ) -> u8;
        pub fn aq_bridge_effective_settings_steps_first_insert_pos(
            gives_way_idx: usize,
            has_own_idx: bool,
            own_idx: usize,
            own_names_program: bool,
            layer_count: usize,
        ) -> usize;
        pub fn aq_bridge_effective_settings_is_for_another_provider(
            last_scope_kind_tag: u8,
            has_usual_provider: bool,
            usual_provider: *const u8,
            usual_provider_len: usize,
            has_runs_on: bool,
            runs_on: *const u8,
            runs_on_len: usize,
        ) -> bool;
        pub fn aq_bridge_effective_settings_redacted_flag() -> bool;
        pub fn aq_bridge_effective_settings_redacted_count_matches(
            raw_env_count: usize,
            redacted_env_count: usize,
            raw_provider_env_count: usize,
            redacted_provider_env_count: usize,
        ) -> bool;
        pub fn aq_bridge_effective_settings_redacted_scope_preserved(
            raw_scope_tag: u8,
            redacted_scope_tag: u8,
            raw_scope_id: *const u8,
            raw_scope_id_len: usize,
            redacted_scope_id: *const u8,
            redacted_scope_id_len: usize,
            redacted_flag: bool,
        ) -> bool;
        pub fn aq_bridge_error_log_times_header_mode(times: u32) -> u8;
        pub fn aq_bridge_error_log_permission_mode_label_tag(has_mode: bool, mode_tag: u8) -> u8;
        pub fn aq_bridge_error_log_case_optional_mask(
            has_agent_name: bool,
            has_ran_with: bool,
            has_conversation_id: bool,
            has_turn_id: bool,
            has_exit_code: bool,
        ) -> u8;
        pub fn aq_bridge_error_log_case_line_count(optional_mask: u8, stack_len: usize) -> usize;
        pub fn aq_bridge_profile_changes_validate_nonempty(change_count: usize) -> bool;
        pub fn aq_bridge_profile_changes_field_action(
            field_exists: bool,
            value_is_null: bool,
        ) -> u8;
        pub fn aq_bridge_profile_changes_serialized_is_object(is_json_object: bool) -> bool;
        pub fn aq_bridge_profile_changes_apply_plan(
            change_count: usize,
            profile_is_object: bool,
            all_keys_exist: bool,
        ) -> u8;
        pub fn aq_bridge_cut_secrets_exprs_is_string_prefix(
            word: *const u8,
            word_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_exprs_is_default_callee(
            word: *const u8,
            word_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_exprs_is_behind_sign(
            before: *const u8,
            before_len: usize,
            prefix: *const u8,
            prefix_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_exprs_skip_generics_offset(
            rest: *const u8,
            rest_len: usize,
        ) -> usize;
        pub fn aq_bridge_cut_secrets_exprs_is_default_call_open(
            open_char: u8,
            callee: *const u8,
            callee_len: usize,
            saw_new: bool,
            parent_is_default_call: bool,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_exprs_quote_is_value(
            compares: bool,
            has_frame: bool,
            top_is_default_call: bool,
            top_open_char: u8,
            top_arg_index: usize,
            inside_names_secret_key: bool,
            behind_sign: bool,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_exprs_qualifies_unassigned(
            starts_redacted: bool,
            is_one_of_two: bool,
            is_code_expr: bool,
            starts_new_or_await: bool,
            is_no_space_colon: bool,
            is_cond_or_multiline: bool,
            is_line_of_env: bool,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_exprs_is_multiline_call(
            value: *const u8,
            value_len: usize,
            rest: *const u8,
            rest_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_keys_detect_quote_kind(rest: *const u8, rest_len: usize)
            -> u8;
        pub fn aq_bridge_cut_secrets_keys_floor_char_boundary(
            text: *const u8,
            text_len: usize,
            max_bytes: usize,
        ) -> usize;
        pub fn aq_bridge_cut_secrets_keys_parse_quoted_segment(
            text: *const u8,
            text_len: usize,
            start: usize,
            out_bounds: *mut usize,
            out_bounds_len: usize,
        ) -> u8;
        pub fn aq_bridge_cut_secrets_keys_skip_concat_connector(
            text: *const u8,
            text_len: usize,
            from: usize,
            out_res: *mut usize,
            out_res_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_keys_has_private_key_header(
            text: *const u8,
            text_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_keys_contains_private_key_end(
            text: *const u8,
            text_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_keys_classify_pem_chunk(
            unescaped: *const u8,
            unescaped_len: usize,
        ) -> u8;
        pub fn aq_bridge_cut_secrets_keys_should_insert_newline(
            comma_sep: bool,
            combined: *const u8,
            combined_len: usize,
            unescaped: *const u8,
            unescaped_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_is_placeholder_decision(
            long_enough: bool,
            is_placeholder_val: bool,
            op_rest: *const u8,
            op_rest_len: usize,
            tells_secret_name: bool,
            trimmed_text: *const u8,
            trimmed_text_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_find_balanced_end(
            window: *const u8,
            window_len: usize,
        ) -> usize;
        pub fn aq_bridge_cut_secrets_shell_looks_like_new_statement(
            line: *const u8,
            line_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_multiline_rhs_start(
            text: *const u8,
            text_len: usize,
            from: usize,
            sign_at: usize,
            name: *const u8,
            name_len: usize,
            name_has_lowercase: bool,
        ) -> usize;
        pub fn aq_bridge_cut_secrets_shell_starts_with_new_or_await(
            rest: *const u8,
            rest_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_is_no_space_colon_expr(
            rest: *const u8,
            rest_len: usize,
            is_glued: bool,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_continues_across_newline(
            open_depth: usize,
            last_non_ws_cp: u32,
            before_nl: *const u8,
            before_nl_len: usize,
            after_nl: *const u8,
            after_nl_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_is_conditional_or_multiline_code_expr(
            rest: *const u8,
            rest_len: usize,
        ) -> bool;
        pub fn aq_bridge_cut_secrets_shell_find_quote_end(
            rest: *const u8,
            rest_len: usize,
            quote_byte: u8,
            is_of_json: bool,
        ) -> usize;
        pub fn aq_bridge_hidden_fields_split_authority(
            after_scheme: *const u8,
            after_scheme_len: usize,
        ) -> usize;
        pub fn aq_bridge_hidden_fields_split_path_and_query(
            rest: *const u8,
            rest_len: usize,
        ) -> usize;
        pub fn aq_bridge_hidden_fields_strip_header_prefix_span(
            value: *const u8,
            value_len: usize,
            header: *const u8,
            header_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_hidden_fields_is_authorization_name(
            name: *const u8,
            name_len: usize,
        ) -> bool;
        pub fn aq_bridge_hidden_fields_is_simple_key(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_hidden_fields_is_var_placeholder(
            value: *const u8,
            value_len: usize,
        ) -> bool;
        pub fn aq_bridge_hidden_fields_is_public_place(value: *const u8, value_len: usize) -> bool;
        pub fn aq_bridge_hidden_fields_is_known_auth_scheme(
            scheme: *const u8,
            scheme_len: usize,
        ) -> bool;
        pub fn aq_bridge_hidden_fields_auth_value_action(
            bare_empty: bool,
            is_var_ph: bool,
            is_public: bool,
            has_placeholder: bool,
            bare_chars: usize,
            looks_secret: bool,
            has_whitespace: bool,
            is_auth_name: bool,
            sounds_sec: bool,
        ) -> u8;
        pub fn aq_bridge_words_blocker_kind_said_by_agents(blocker_tag: u8) -> bool;
        pub fn aq_bridge_words_idea_state_set_by_hand(idea_state_tag: u8) -> bool;
        pub fn aq_bridge_words_bug_state_settled_as(bug_state_tag: u8) -> bool;
        pub fn aq_bridge_words_global_executor_of_agents(exec_tag: u8) -> bool;
        pub fn aq_bridge_words_memory_mode_of_agents(mode_tag: u8) -> bool;
        pub fn aq_bridge_words_enum_variant_count(catalog_tag: u8) -> usize;
        pub fn aq_bridge_team_prompts_earlier_failure_same_slot(
            has_a_entry: bool,
            a_entry: *const u8,
            a_entry_len: usize,
            has_b_entry: bool,
            b_entry: *const u8,
            b_entry_len: usize,
            same_node: bool,
            same_branch: bool,
            a_cycle: u32,
            b_cycle: u32,
        ) -> bool;
        pub fn aq_bridge_team_prompts_failure_include_summary(
            has_summary: bool,
            summary_equals_attention: bool,
            attempt_state_tag: u8,
        ) -> bool;
        pub fn aq_bridge_team_prompts_recent_notes_skip(notes_len: usize) -> usize;
        pub fn aq_bridge_team_prompts_note_clip_byte_end(
            content: *const u8,
            content_len: usize,
        ) -> usize;
        pub fn aq_bridge_team_prompts_step_state_hint_tag(
            attempt_state_tag: u8,
            has_waits_for: bool,
            waits_for_tag: u8,
        ) -> u8;
        pub fn aq_bridge_team_prompts_message_kind_tag(
            has_reply_to: bool,
            expects_reply: bool,
        ) -> u8;
        pub fn aq_bridge_team_prompts_news_kind_tag(run_state_tag: u8) -> u8;
        pub fn aq_bridge_team_prompts_sentence_needs_stop(
            words: *const u8,
            words_len: usize,
        ) -> bool;
        pub fn aq_bridge_team_handoff_clip_byte_end(text: *const u8, text_len: usize) -> usize;
        pub fn aq_bridge_team_handoff_is_delivered_kind(delivery_kind_tag: u8) -> bool;
        pub fn aq_bridge_team_handoff_title_is_retry(cycle: u32) -> bool;
        pub fn aq_bridge_team_handoff_legacy_select_index(
            candidate_count: usize,
            first_idx: usize,
        ) -> usize;
        pub fn aq_bridge_team_handoff_wake_label_mode(
            has_returned_by: bool,
            has_primary: bool,
            cycle: u32,
        ) -> u8;
        pub fn aq_bridge_team_handoff_history_skip(
            is_primary: bool,
            in_contribs: bool,
            other_state_tag: u8,
            same_node: bool,
            in_cancelled_branches: bool,
        ) -> bool;
        pub fn aq_bridge_team_handoff_history_suffix_tag(
            other_state_tag: u8,
            has_branch_name: bool,
            has_v2_contribs: bool,
            branch_in_cancelled: bool,
        ) -> u8;
        pub fn aq_bridge_tool_policy_prompt_is_message_required_tool(
            name: *const u8,
            name_len: usize,
        ) -> bool;
        pub fn aq_bridge_tool_policy_prompt_names_header_mode(
            has_enabled: bool,
            taken_count: usize,
            shown: bool,
        ) -> u8;
        pub fn aq_bridge_tool_policy_prompt_questions_mode(
            has_ask_user_tool: bool,
            ask_user_enabled: bool,
        ) -> u8;
        pub fn aq_bridge_tool_policy_prompt_after_turn_mask(
            has_commands_run: bool,
            has_trigger_save: bool,
        ) -> u8;
        pub fn aq_bridge_tool_policy_prompt_memory_mode_tag(
            agent_kind_tag: u8,
            memory_mode_tag: u8,
            has_memory_save: bool,
        ) -> u8;
        pub fn aq_bridge_tool_policy_prompt_switched_off_included(
            allowed: bool,
            group_tag: u8,
            hidden: bool,
        ) -> bool;
        pub fn aq_bridge_tool_policy_prompt_section_mask(
            has_agents_and_roles_save: bool,
            has_app_map: bool,
            has_session_update: bool,
            names_work_type: bool,
            may_edit: bool,
            is_assistant: bool,
            has_bug_report_file: bool,
            has_bug_reports_list: bool,
        ) -> u16;
        pub fn aq_bridge_trigger_admission_is_event_kind(kind_tag: u8) -> bool;
        pub fn aq_bridge_trigger_admission_webhook_source_span(
            raw_source: *const u8,
            raw_source_len: usize,
            out_span: *mut usize,
            out_span_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_admission_webhook_label_mode(
            source_nonempty: bool,
            filter_nonempty: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_admission_arrival_label_mode(arrival_tag: u8) -> u8;
        pub fn aq_bridge_trigger_admission_agent_closed_parts_mask(
            has_nonempty_roles: bool,
            has_started_by_trigger: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_admission_source_changed(
            before_kind_tag: u8,
            after_kind_tag: u8,
            before_has_sig: bool,
            after_has_sig: bool,
            sig_payload_equal: bool,
        ) -> bool;
        pub fn aq_bridge_trigger_edit_is_editable_field(field: *const u8, field_len: usize)
            -> bool;
        pub fn aq_bridge_trigger_edit_is_identity_field(field: *const u8, field_len: usize)
            -> bool;
        pub fn aq_bridge_trigger_edit_is_other_target_field(
            field: *const u8,
            field_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_edit_new_defaults(
            has_project: bool,
            kind_tag: u8,
            out_defaults: *mut u32,
            out_defaults_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_edit_string_value_action(
            key: *const u8,
            key_len: usize,
            trimmed_is_empty: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_edit_post_change_flags(
            before_reads_foreign: bool,
            after_reads_foreign: bool,
            named_has_restriction: bool,
            after_has_target_role: bool,
            named_has_auto_close: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_eval_quota(
            enabled: bool,
            has_quota: bool,
            mode_tag: u8,
            lead_minutes: u32,
            min_percent: u8,
            has_window: bool,
            has_resets_at: bool,
            resets_at_ms: u64,
            used_percent: f64,
            waits_since_ms: u64,
            has_last_run: bool,
            last_run_at_ms: u64,
            now_ms: u64,
            out_window_at_ms: *mut u64,
            out_window_at_ms_len: usize,
        ) -> u8;
        pub fn aq_bridge_trigger_eval_missed_schedule(
            scheduled_at_ms: u64,
            now_ms: u64,
            catch_up: bool,
        ) -> u8;
        pub fn aq_bridge_trigger_eval_is_within_minutes(
            days_mask: u8,
            start_min: u16,
            end_min: u16,
            weekday: u8,
            minute_of_day: u16,
        ) -> bool;
        pub fn aq_bridge_trigger_eval_is_within_hhmm(
            days_mask: u8,
            start_hhmm: *const u8,
            start_hhmm_len: usize,
            end_hhmm: *const u8,
            end_hhmm_len: usize,
            weekday: u8,
            minute_of_day: u16,
        ) -> bool;
        pub fn aq_bridge_trigger_eval_failure_autopause(
            outcomes: *const u8,
            outcomes_len: usize,
            paused_flags: *const bool,
            paused_flags_len: usize,
            threshold: u32,
        ) -> bool;
        pub fn aq_bridge_trigger_eval_format_downtime(
            has_ms: bool,
            downtime_ms: u64,
            out_parts: *mut u64,
            out_parts_len: usize,
        ) -> u8;
        pub fn aq_bridge_trigger_recipes_count() -> usize;
        pub fn aq_bridge_trigger_recipes_find_index(id: *const u8, id_len: usize) -> u8;
        pub fn aq_bridge_trigger_recipes_meta(
            idx: u8,
            out_meta: *mut u8,
            out_meta_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_recipes_is_restricted(idx: u8) -> bool;
        pub fn aq_bridge_trigger_recipes_quota_params(
            idx: u8,
            out_params: *mut u32,
            out_params_len: usize,
        ) -> bool;
        pub fn aq_bridge_trigger_records_default_source_revision() -> u32;
        pub fn aq_bridge_trigger_records_run_outcome_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_trigger_records_run_outcome_is_terminal(outcome_tag: u8) -> bool;
        pub fn aq_bridge_trigger_records_event_state_parse(s: *const u8, s_len: usize) -> u8;
        pub fn aq_bridge_trigger_records_event_state_is_settled(state_tag: u8) -> bool;
        pub fn aq_bridge_wake_prompts_delegation_returned_mode(
            before_state_tag: u8,
            has_by: bool,
        ) -> u8;
        pub fn aq_bridge_wake_prompts_delegation_result_mode(
            state_tag: u8,
            has_result: bool,
            has_blocker: bool,
        ) -> u8;
        pub fn aq_bridge_wake_prompts_blocker_text_mode(blocker_kind_tag: u8) -> u8;
        pub fn aq_bridge_wake_prompts_answers_header_mode(
            has_issuer: bool,
            lead_count: usize,
            total_count: usize,
            has_relayed_by: bool,
        ) -> u8;
        pub fn aq_bridge_wake_prompts_answer_by_tag(
            answered_by_issuer: bool,
            by_lead: bool,
            is_all_by_lead: bool,
            has_any_issuer: bool,
            state_tag: u8,
        ) -> u8;
        pub fn aq_bridge_wake_prompts_decision_text_mode(
            state_tag: u8,
            approved_action_tag: u8,
            action_tag: u8,
        ) -> u8;
        pub fn aq_bridge_wake_prompts_waiting_letters_mode(
            prompt: *const u8,
            prompt_len: usize,
            count: usize,
            brought: bool,
            review: bool,
        ) -> u8;
        pub fn aq_bridge_wake_prompts_unanswered_mail_mode(mail_status_tag: u8) -> u8;

        // Batch Kova-20 (ABI v23)
        pub fn aq_bridge_profile_is_valid_posix_pid(pid: u32) -> bool;
        pub fn aq_bridge_profile_validate_name(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_profile_validate_env_dir_override(val: *const u8, val_len: usize) -> u8;
        pub fn aq_bridge_profile_default_dir_choice(has_explicit_dir: bool, env_override_tag: u8, primary_present_or_held: bool, legacy_present_or_held: bool) -> u8;
        pub fn aq_bridge_profile_present_or_held(authorized_ok: bool, exists_or_non_notfound: bool) -> bool;
        pub fn aq_bridge_profile_lock_retry_action(attempt: u8, lock_result_tag: u8) -> u8;
        pub fn aq_bridge_profile_validate_owner_token(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_profile_validate_instance_metadata(profile_name: *const u8, profile_name_len: usize, instance_id: *const u8, instance_id_len: usize, pid: u32, started_at_ms: u64, control_socket: *const u8, control_socket_len: usize, max_sun_path: usize) -> u8;
        pub fn aq_bridge_profile_is_reserved_component(comp: *const u8, comp_len: usize) -> bool;
        pub fn aq_bridge_profile_ordinary_check_lexical_path(path: *const u8, path_len: usize) -> u8;
        pub fn aq_bridge_profile_ordinary_step_verdict(steps_so_far: usize, pending_len: usize, link_hops: usize) -> u8;
        pub fn aq_bridge_profile_ordinary_part_transition(part_tag: u8, has_missing: bool, entry_kind_tag: u8, is_reserved_name: bool) -> u8;
        pub fn aq_bridge_profile_ordinary_anchor_verdict(anchor_count: usize, found_existing: bool, identity_matches: bool) -> u8;
        pub fn aq_bridge_profile_ordinary_classify_fault(fault_tag: u8) -> u8;
        pub fn aq_bridge_profile_ordinary_socket_validate_path(path: *const u8, path_len: usize, max_sun_path_bytes: usize) -> u8;
        pub fn aq_bridge_profile_ordinary_socket_direct_singular(is_socket: bool, nlink: u64) -> bool;
        pub fn aq_bridge_profile_ordinary_socket_identity_unchanged(init_dev: u64, init_ino: u64, cur_is_socket: bool, cur_nlink: u64, cur_dev: u64, cur_ino: u64, canon_matches: bool) -> bool;
        pub fn aq_bridge_profile_lock_direct_file(is_regular_file: bool, nlink: u64) -> bool;
        pub fn aq_bridge_profile_lock_same_file(open_is_file: bool, open_nlink: u64, open_dev: u64, open_ino: u64, named_is_file: bool, named_nlink: u64, named_dev: u64, named_ino: u64) -> bool;
        pub fn aq_bridge_profile_lock_open_precheck(stat_tag: u8, is_regular_file: bool, nlink: u64, create: bool) -> u8;
        pub fn aq_bridge_profile_probe_stale_metadata(inst_entry_exists: bool, sock_entry_exists: bool) -> bool;
        pub fn aq_bridge_profile_probe_classify_locked(recheck_ok: bool, has_meta: bool, meta_instance_id: *const u8, meta_instance_id_len: usize, meta_pid: u32, resp_ok: bool, has_status: bool, status_instance_id: *const u8, status_instance_id_len: usize, status_pid: u32) -> u8;
        pub fn aq_bridge_scoped_read_valid_selector(value: *const u8, value_len: usize) -> bool;
        pub fn aq_bridge_scoped_read_exact_page_limit(raw: *const u8, raw_len: usize) -> usize;
        pub fn aq_bridge_scoped_read_parse_operation(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_scoped_read_operation_capability(op_tag: u8) -> u8;
        pub fn aq_bridge_scoped_read_operation_revision_matches(op_tag: u8, revision: *const u8, revision_len: usize) -> bool;
        pub fn aq_bridge_scoped_read_operation_request_bytes(op_tag: u8) -> usize;
        pub fn aq_bridge_scoped_read_operation_response_bytes(op_tag: u8) -> usize;
        pub fn aq_bridge_scoped_read_object_shape(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_scoped_read_operation_arg_mask(op_tag: u8) -> u8;
        pub fn aq_bridge_scoped_read_request_envelope_ok(op_tag: u8, revision: *const u8, revision_len: usize, raw_len: usize, is_object: bool) -> bool;
        pub fn aq_bridge_scoped_read_item_text_bounded(byte_len: usize) -> bool;
        pub fn aq_bridge_scoped_read_valid_page_bounds(op_tag: u8, query_limit: usize, item_count: usize, has_next_cursor: bool, has_duplicate_key: bool, has_query_cursor: bool, next_cursor_equals_query: bool) -> bool;
        pub fn aq_bridge_scoped_read_valid_card_text_excerpts(excerpt_count: usize, field0_tag: u8, text0_bytes: usize, field1_tag: u8, text1_bytes: usize) -> bool;
        pub fn aq_bridge_scoped_read_body_matches_operation(op_tag: u8, body_tag: u8) -> bool;
        pub fn aq_bridge_scoped_read_limited_buffer_can_write(used: usize, add: usize, limit: usize) -> bool;
        pub fn aq_bridge_scoped_read_enum_tag_valid(enum_kind: u8, tag: u8) -> bool;
        pub fn aq_bridge_cli_ext_clamp_timeout_secs(timeout_secs: u64) -> u64;
        pub fn aq_bridge_cli_ext_validate_ident(s: *const u8, s_len: usize, allow_dot_op: bool) -> bool;
        pub fn aq_bridge_cli_ext_exit_code(json_valid: bool, request_ok: bool, resp_ok: bool) -> i32;
        pub fn aq_bridge_cli_open_validate_http_addr(addr: *const u8, addr_len: usize) -> bool;
        pub fn aq_bridge_cli_open_validate_bootstrap_code(code: *const u8, code_len: usize) -> bool;
        pub fn aq_bridge_cli_open_wait_step(probe_tag: u8, child_exited_now: bool, already_exited: bool, now_ms: u64, deadline_ms: u64, out_deadline: *mut u64, out_deadline_len: usize) -> u8;
        pub fn aq_bridge_cli_open_probe_action(probe_tag: u8) -> u8;
        pub fn aq_bridge_cli_preserve_validate_pilot_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_cli_preserve_valid_frame_len(len: usize) -> bool;
        pub fn aq_bridge_cli_preserve_parse_operator_line(line: *const u8, line_len: usize, out_key_span: *mut usize, out_key_span_len: usize) -> u8;
        pub fn aq_bridge_cli_preserve_next_request_id(cur_id: u64) -> u64;
        pub fn aq_bridge_cli_preserve_frame_correlates(expected_id: u64, has_resp_id: bool, resp_id: u64, has_bool_ok: bool) -> bool;
        pub fn aq_bridge_cli_remote_parse_transport(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_cli_remote_parse_scope(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_cli_remote_parse_sas(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_cli_remote_validate_https_origin(origin: *const u8, origin_len: usize) -> bool;
        pub fn aq_bridge_cli_remote_effective_port(has_port: bool, port: u16) -> u16;
        pub fn aq_bridge_cli_remote_validate_entity_id(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_cli_remote_device_state_tag(has_revoked_at: bool, revoked_at_ms: u64) -> u8;
        pub fn aq_bridge_cli_remote_human_format_mode(cmd_tag: u8, devices_count: usize) -> u8;
        pub fn aq_bridge_cli_reports_parse_standing(word: *const u8, word_len: usize) -> u8;
        pub fn aq_bridge_cli_reports_parse_settle_state(word: *const u8, word_len: usize) -> u8;
        pub fn aq_bridge_cli_reports_response_verdict(resp_ok: bool, has_data: bool, has_error: bool) -> u8;
        pub fn aq_bridge_cli_reports_filter_matches(view_standing_tag: u8, has_filter: bool, filter_standing_tag: u8) -> bool;
        pub fn aq_bridge_cli_reports_line_attribution_mode(project_name: *const u8, project_name_len: usize, agent_name: *const u8, agent_name_len: usize) -> u8;
        pub fn aq_bridge_cli_status_exit_code(probe_tag: u8) -> i32;
        pub fn aq_bridge_cli_stop_probe_action(probe_tag: u8) -> u8;
        pub fn aq_bridge_cli_stop_response_exit_code(transport_ok: bool, resp_ok: bool, err_is_confirmation_required: bool) -> i32;
        pub fn aq_bridge_cli_pair_validate_ttl_secs(ttl_secs: u64) -> bool;
        pub fn aq_bridge_cli_pair_response_exit_code(transport_ok: bool, resp_ok: bool, has_code: bool, code: *const u8, code_len: usize) -> i32;


        // Batch Kova-21 (ABI v24): outside-mcp, browser, voice-driver-api, voice-gemini
        pub fn aq_bridge_outside_mcp_failure_tag(code: *const u8, code_len: usize) -> u8;
        pub fn aq_bridge_outside_mcp_parse_id_number(raw: *const u8, raw_len: usize, out_id: *mut i64, out_id_len: usize) -> bool;
        pub fn aq_bridge_outside_mcp_validate_id_string(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_outside_mcp_session_admit_frame(frames: usize, frame_len: usize, last_second: u64, cur_second: u64, in_second: usize, out_state: *mut u64, out_state_len: usize) -> u8;
        pub fn aq_bridge_outside_mcp_dispatch_method(state_tag: u8, method: *const u8, method_len: usize, has_id: bool, limited: bool, dup_id: bool, params_ok: bool, method_params_ok: bool, init_valid: bool, tool_name: *const u8, tool_name_len: usize) -> u8;
        pub fn aq_bridge_outside_mcp_validate_init_fields(proto_ver: *const u8, proto_ver_len: usize, caps_is_obj: bool, client_info_is_obj: bool, client_name: *const u8, client_name_len: usize, client_ver: *const u8, client_ver_len: usize, meta_ok: bool) -> bool;
        pub fn aq_bridge_outside_mcp_valid_wire_frame(len: usize, kind_tag: u8) -> bool;
        pub fn aq_bridge_outside_mcp_next_occurrence(cur: u64) -> u64;
        pub fn aq_bridge_outside_mcp_distinct_pipes(dev0: u64, ino0: u64, dev1: u64, ino1: u64, dev2: u64, ino2: u64) -> bool;
        pub fn aq_bridge_outside_mcp_poll_terminal(in_err: bool, in_nval: bool, out_hup: bool, out_err: bool, out_nval: bool) -> bool;
        pub fn aq_bridge_outside_mcp_write_failure_tag(submitted: bool, raw_failure_tag: u8) -> u8;
        pub fn aq_bridge_outside_mcp_bootstrap_step(offset: usize, read_n: usize, is_eof: bool) -> u8;
        pub fn aq_bridge_outside_mcp_validate_socket_path(path: *const u8, path_len: usize) -> bool;
        pub fn aq_bridge_browser_fence_tool_id(tool: *const u8, tool_len: usize) -> u8;
        pub fn aq_bridge_browser_fence_field_kind(tool_id: u8, field: *const u8, field_len: usize) -> u8;
        pub fn aq_bridge_browser_fence_classify_client_method(method: *const u8, method_len: usize, has_id: bool, id_is_null: bool) -> u8;
        pub fn aq_bridge_browser_fence_classify_server_notification(method: *const u8, method_len: usize, has_id: bool) -> bool;
        pub fn aq_bridge_browser_fence_validate_id(is_string: bool, str_len: usize, has_nul_or_ctrl: bool, is_i64: bool, num_val: i64, pending_count: usize) -> bool;
        pub fn aq_bridge_browser_fence_is_loopback_bare_host(said: *const u8, said_len: usize) -> bool;
        pub fn aq_bridge_browser_fence_names_a_port(said: *const u8, said_len: usize) -> bool;
        pub fn aq_bridge_browser_fence_classify_address(said: *const u8, said_len: usize) -> u8;
        pub fn aq_bridge_browser_paths_validate_saved_name(name: *const u8, name_len: usize, saves_prefix: *const u8, saves_prefix_len: usize) -> bool;
        pub fn aq_bridge_browser_paths_is_git_component(within: *const u8, within_len: usize) -> bool;
        pub fn aq_bridge_browser_paths_next_upload_seq(copied: usize) -> usize;
        pub fn aq_bridge_browser_left_is_stale_marker(suffix: *const u8, suffix_len: usize, self_pid: u32, pid_alive: bool, out_pid: *mut u32, out_pid_len: usize) -> bool;
        pub fn aq_bridge_browser_node_version_check(raw: *const u8, raw_len: usize, out_major: *mut u32, out_major_len: usize) -> u8;
        pub fn aq_bridge_browser_places_package_match(name: *const u8, name_len: usize, version: *const u8, version_len: usize) -> u8;
        pub fn aq_bridge_browser_relay_env_allowed(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_browser_relay_args_mode(argc: usize, arg1: *const u8, arg1_len: usize) -> u8;
        pub fn aq_bridge_browser_spec_names_saves_of_browser(text: *const u8, text_len: usize) -> bool;
        pub fn aq_bridge_browser_spec_lack_remediation(lack_tag: u8) -> u8;
        pub fn aq_bridge_browser_spec_eval_status(group_allowed: bool, has_driver: bool, takes_browser: bool, lacks_count: usize) -> u8;
        pub fn aq_bridge_browser_module_is_save_expired(now_ms: u64, modified_ms: u64) -> bool;
        pub fn aq_bridge_browser_typed_parse_tool(full_name: *const u8, full_name_len: usize) -> u8;
        pub fn aq_bridge_browser_typed_key_is_letter(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_browser_typed_match_percent_prefix(text: *const u8, text_len: usize, typed: *const u8, typed_len: usize, out_len: *mut usize, out_len_len: usize) -> bool;
        pub fn aq_bridge_browser_typed_code_has_typing_tool(code: *const u8, code_len: usize) -> bool;
        pub fn aq_bridge_voice_billing_validate_quality(kind_tag: u8, p1: f64, p2: f64) -> bool;
        pub fn aq_bridge_voice_billing_supports_strict_cap(kind_tag: u8) -> bool;
        pub fn aq_bridge_voice_billing_initial_reservation_micros(kind_tag: u8, p1_micros: u64, p2_micros: u64, stop_buffer_ms: u64) -> u64;
        pub fn aq_bridge_voice_billing_validate_driver(is_paid: bool, quality_tag: u8, p1: f64, p2: f64, pricing_version: *const u8, pricing_version_len: usize) -> bool;
        pub fn aq_bridge_voice_billing_validate_usage_report(provider_id: *const u8, provider_id_len: usize, model_id: *const u8, model_id_len: usize, report_pricing_ver: *const u8, report_pricing_ver_len: usize, is_paid: bool, quality_tag: u8, p1: f64, p2: f64, billing_pricing_ver: *const u8, billing_pricing_ver_len: usize, meas_quality_tag: u8, mode_tag: u8, has_cost: bool, cost_usd: f64) -> bool;
        pub fn aq_bridge_voice_media_config_is_valid(format_tag: u8, sample_rate_hz: u32, channels: u8) -> bool;
        pub fn aq_bridge_voice_media_bytes_per_frame(format_tag: u8, channels: u8) -> usize;
        pub fn aq_bridge_voice_media_bytes_per_ms(format_tag: u8, sample_rate_hz: u32, channels: u8) -> usize;
        pub fn aq_bridge_voice_media_duration_ms(byte_len: u64, format_tag: u8, sample_rate_hz: u32, channels: u8) -> u64;
        pub fn aq_bridge_voice_capabilities_validate(topology_tag: u8, turn_end_tag: u8, transcript_mode_tag: u8, input_count: usize, all_inputs_valid: bool, output_count: usize, all_outputs_valid: bool) -> bool;
        pub fn aq_bridge_voice_descriptor_is_valid_identifier(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_voice_descriptor_is_valid_secret_slot(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_voice_descriptor_parse_locality(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_voice_descriptor_validate_option_schema(kind_tag: u8, int_min: i64, int_max: i64, max_chars: usize, choices_count: usize, choices_unique_nonempty: bool, max_items: usize) -> bool;
        pub fn aq_bridge_voice_descriptor_validate_option_int(min_val: i64, max_val: i64, val: i64) -> bool;
        pub fn aq_bridge_voice_descriptor_validate_option_text(max_chars: usize, text: *const u8, text_len: usize) -> bool;
        pub fn aq_bridge_voice_descriptor_validate_locality_rules(locality_tag: u8, recipients_count: usize, all_recipients_nonempty: bool, is_free_local_billing: bool) -> bool;
        pub fn aq_bridge_voice_descriptor_validate_header(provider_id: *const u8, provider_id_len: usize, display_name: *const u8, display_name_len: usize, retention_policy: *const u8, retention_policy_len: usize, models_count: usize, options_count: usize) -> bool;
        pub fn aq_bridge_voice_gemini_lookup_model_tier(model_id: *const u8, model_id_len: usize) -> u8;
        pub fn aq_bridge_voice_gemini_total_tokens(audio_in: u64, audio_out: u64, text_in: u64, text_out: u64, reasoning: u64) -> u64;
        pub fn aq_bridge_voice_gemini_cost_nanodollars(model_tier: u8, audio_in: u64, audio_out: u64, text_in: u64, text_out: u64, reasoning: u64, out_nanos: *mut u64, out_nanos_len: usize) -> bool;
        pub fn aq_bridge_voice_gemini_parse_go_away_duration_ms(raw: *const u8, raw_len: usize, out_ms: *mut u64, out_ms_len: usize) -> bool;
        pub fn aq_bridge_voice_gemini_parse_modality(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_voice_gemini_is_audio_mime(mime: *const u8, mime_len: usize) -> bool;
        pub fn aq_bridge_voice_gemini_parse_thinking_level(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_voice_gemini_clamp_compression(has_trigger: bool, raw_trigger: i64, has_target: bool, raw_target: i64, out_pair: *mut i64, out_pair_len: usize) -> bool;
        pub fn aq_bridge_voice_gemini_normalize_language_tag(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_voice_gemini_audio_frame_valid(pcm_len: usize, sample_rate_hz: u32, out_json_len: *mut usize, out_json_len_len: usize) -> bool;
        pub fn aq_bridge_voice_gemini_is_loopback_host(host: *const u8, host_len: usize) -> bool;
        pub fn aq_bridge_voice_gemini_validate_ws_endpoint(url: *const u8, url_len: usize, allow_loopback_plaintext: bool, out_port: *mut u32, out_port_len: usize) -> u8;
        pub fn aq_bridge_voice_gemini_classify_http_handshake_status(status: u16) -> u8;
        pub fn aq_bridge_voice_gemini_ws_close_is_clean(code: u16) -> bool;
        pub fn aq_bridge_voice_gemini_scrub_prefix_len(cleaned_utf8: *const u8, cleaned_utf8_len: usize) -> usize;
        pub fn aq_bridge_voice_gemini_transcript_append_len(buf_len: usize, chunk: *const u8, chunk_len: usize) -> usize;
        pub fn aq_bridge_voice_gemini_drain_deadline_ms(has_time_left: bool, time_left_ms: u64) -> u64;
        pub fn aq_bridge_voice_gemini_cancelled_ids_next_len(cur_len: usize, already_present: bool) -> usize;


        // Batch Kova-22 (ABI v25): engine-sdk & remote
        pub fn aq_bridge_sdk_validate_module_id(id: *const u8, id_len: usize) -> u8;
        pub fn aq_bridge_sdk_validate_control_op(op: *const u8, op_len: usize) -> u8;
        pub fn aq_bridge_sdk_valid_control_frame_len(len: usize) -> bool;
        pub fn aq_bridge_sdk_validate_module_secret_key(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_sdk_caller_origin_tag(caller_tag: u8) -> u8;
        pub fn aq_bridge_sdk_caller_allows_project(caller_tag: u8, scope_allows: bool) -> bool;
        pub fn aq_bridge_sdk_caller_verified_auth_tag(caller_tag: u8, auth_tag: u8) -> u8;
        pub fn aq_bridge_sdk_policy_snapshot_bounds_ok(projects_len: usize, tools_len: usize) -> bool;
        pub fn aq_bridge_sdk_policy_snapshot_intersect_flags(cur_enabled: bool, cur_hides_deleted: bool, cur_allows_disk: bool, init_enabled: bool, init_hides_deleted: bool, init_allows_disk: bool, out_flags: *mut u8, out_flags_len: usize) -> bool;
        pub fn aq_bridge_sdk_capability_status_flags(status_tag: u8) -> u8;
        pub fn aq_bridge_sdk_validate_mcp_server_ident(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_sdk_validate_module_mcp_server_name(module_id: *const u8, module_id_len: usize, server_name: *const u8, server_name_len: usize) -> bool;
        pub fn aq_bridge_sdk_check_mcp_server_owner_name(owner_kind: u8, module_id: *const u8, module_id_len: usize, server_name: *const u8, server_name_len: usize) -> u8;
        pub fn aq_bridge_sdk_route_effective_methods_mask(method_tag: u8) -> u8;
        pub fn aq_bridge_sdk_is_websocket_upgrade_header(upgrade_val: *const u8, upgrade_val_len: usize) -> bool;
        pub fn aq_bridge_sdk_validate_v1_route_path(path: *const u8, path_len: usize, out_counts: *mut usize, out_counts_len: usize) -> u8;
        pub fn aq_bridge_sdk_v1_route_paths_conflict(path_a: *const u8, path_a_len: usize, owner_a_is_core: bool, method_mask_a: u8, path_b: *const u8, path_b_len: usize, owner_b_is_core: bool, method_mask_b: u8, same_owner: bool) -> u8;
        pub fn aq_bridge_sdk_redaction_needs_liveness_probe(is_stale: bool, is_locked: bool, has_sample: bool, ttl_ms: u64, now_ms: u64, last_sample_ms: u64) -> bool;
        pub fn aq_bridge_sdk_redaction_finish_liveness(has_observed: bool, observed_inv: u64, has_current: bool, current_inv: u64, is_locked: bool, is_stale: bool) -> u8;
        pub fn aq_bridge_sdk_redaction_rotate_clears_lock(has_started: bool, started_inv: u64, has_current: bool, current_inv: u64) -> bool;
        pub fn aq_bridge_sdk_scoped_frame_header_valid(frame: *const u8, frame_len: usize) -> u8;
        pub fn aq_bridge_sdk_scoped_release_valid(now_ms: u64, has_last: bool, last_checked_ms: u64, expires_ms: u64, frame_inv: u64, has_cur_inv: bool, cur_inv: u64, frame_epoch: u64, cur_epoch: u64, is_locked: bool, is_stale: bool, needle_count: usize, total_needle_bytes: usize) -> bool;
        pub fn aq_bridge_remote_can_transition_lifecycle(from_phase: u8, to_phase: u8) -> bool;
        pub fn aq_bridge_remote_admit_request(transport_phase: u8, policy: u8, is_authenticated: bool, has_scope: bool, scope: u8, session_revoked: bool, session_epoch: u64, host_epoch: u64, now_ms: u64, idle_expires_at_ms: u64, abs_expires_at_ms: u64, origin_ok: bool, csrf_or_dpop_ok: bool, step_up_enabled: bool, step_up_hash_ok: bool) -> bool;
        pub fn aq_bridge_remote_evaluate_pairing_claim(mono_now_ms: u64, mono_expires_ms: u64, wall_now_ms: u64, wall_expires_ms: u64, has_approved_at: bool, approved_at_ms: u64, clock_jump_ms: u64, window_open: bool, approved_by_local_owner: bool, already_redeemed: bool, fp_valid: bool, pop_valid: bool) -> u8;
        pub fn aq_bridge_remote_parse_scope(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_remote_parse_client_kind(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_remote_parse_keep_awake_policy(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_remote_parse_transport_kind(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_remote_transport_default_priority(kind: u8) -> u8;
        pub fn aq_bridge_remote_parse_transport_phase(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_remote_classify_command_explicit(kind: *const u8, kind_len: usize) -> u8;
        pub fn aq_bridge_remote_classify_command(kind: *const u8, kind_len: usize) -> u8;
        pub fn aq_bridge_remote_classify_route_explicit(method: *const u8, method_len: usize, path_pattern: *const u8, path_pattern_len: usize) -> u8;
        pub fn aq_bridge_remote_classify_route(method: *const u8, method_len: usize, path_pattern: *const u8, path_pattern_len: usize) -> u8;
        pub fn aq_bridge_remote_is_allowed_setting_key(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_remote_is_forbidden_agent_profile_field(field: *const u8, field_len: usize) -> bool;
        pub fn aq_bridge_remote_agent_command_guard_mode(kind: *const u8, kind_len: usize) -> u8;
        pub fn aq_bridge_remote_is_decision_answer_allowed(has_action: bool, action_is_change: bool, start_without_asking: bool, sets_new_assistant_perm_mode: bool) -> bool;
        pub fn aq_bridge_remote_classify_trigger_command(kind: *const u8, kind_len: usize, trigger_kind: u8, restricted: bool) -> u8;
        pub fn aq_bridge_remote_is_trigger_op_allowed(kind: *const u8, kind_len: usize, trigger_kind: u8, restricted: bool, step_up_enabled: bool) -> bool;
        pub fn aq_bridge_remote_is_route_allowed_for_exposure(exposure_tag: u8, method_tag: u8, path_pattern: *const u8, path_pattern_len: usize) -> bool;
        pub fn aq_bridge_remote_validate_canonical_origin(origin: *const u8, origin_len: usize, out_port: *mut u32, out_port_len: usize) -> u8;
        pub fn aq_bridge_remote_validate_lan_authority(authority: *const u8, authority_len: usize, out_port: *mut u32, out_port_len: usize) -> u8;
        pub fn aq_bridge_remote_validate_spki_pin(pin: *const u8, pin_len: usize) -> bool;
        pub fn aq_bridge_remote_validate_host_profile_header(host_id: *const u8, host_id_len: usize, host_pubkey_b64: *const u8, host_pubkey_b64_len: usize, master_epoch: u64, route_count: usize) -> u8;
        pub fn aq_bridge_remote_validate_route_advertisement(kind: u8, url: *const u8, url_len: usize, has_spki: bool, spki_pin: *const u8, spki_pin_len: usize, has_bonjour: bool, bonjour_service: *const u8, bonjour_service_len: usize) -> u8;
        pub fn aq_bridge_remote_validate_pairing_sas_format(sas: *const u8, sas_len: usize) -> bool;
        pub fn aq_bridge_remote_format_sas_code(b0: u8, b1: u8, b2: u8, b3: u8, b4: u8, b5: u8, b6: u8, b7: u8) -> u32;
        pub fn aq_bridge_remote_validate_pairing_ikm_lens(engine_pub_len: usize, client_pub_len: usize) -> bool;
        pub fn aq_bridge_remote_is_proxy_forwarding_header(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_remote_is_singleton_security_header(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_remote_validate_transport_header_policy(has_engine_token: bool, has_proxy_fwd: bool, is_serve_fallback: bool, has_dup_security_hdr: bool, has_any_remote_cookie: bool, has_auth_hdr: bool, auth_hdr: *const u8, auth_hdr_len: usize, has_dpop_hdr: bool, is_http2: bool, has_host_hdr: bool, host_hdr: *const u8, host_hdr_len: usize, has_uri_auth: bool, uri_auth: *const u8, uri_auth_len: usize, has_uri_scheme: bool, uri_scheme: *const u8, uri_scheme_len: usize, has_origin_hdr: bool, origin_hdr: *const u8, origin_hdr_len: usize, canonical_origin: *const u8, canonical_origin_len: usize) -> u8;
        pub fn aq_bridge_remote_extract_cookie_span(joined_cookies: *const u8, joined_cookies_len: usize, header_count: usize, is_http2: bool, target_kind: u8, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_remote_check_cookie_csrf(is_mutating: bool, has_origin: bool, origin: *const u8, origin_len: usize, has_xrw: bool, xrw: *const u8, xrw_len: usize, has_sfs: bool, sfs_valid_utf8: bool, sfs: *const u8, sfs_len: usize, canonical_origin: *const u8, canonical_origin_len: usize) -> bool;
        pub fn aq_bridge_remote_check_sec_fetch_site(is_mutating: bool, has_sfs: bool, sfs_valid_utf8: bool, sfs: *const u8, sfs_len: usize) -> bool;
        pub fn aq_bridge_remote_check_public_auth_post_csrf(has_browser_hdrs: bool, cookie_csrf_ok: bool, x_aq_client: *const u8, x_aq_client_len: usize, full_pattern: *const u8, full_pattern_len: usize, has_pairing_secret: bool, pairing_secret: *const u8, pairing_secret_len: usize, has_dpop: bool, dpop: *const u8, dpop_len: usize) -> bool;
        pub fn aq_bridge_remote_classify_csp_profile(method_is_get_or_head: bool, path: *const u8, path_len: usize) -> u8;
        pub fn aq_bridge_remote_path_requires_no_store(path: *const u8, path_len: usize) -> bool;
        pub fn aq_bridge_remote_csp_has_frame_ancestors(csp: *const u8, csp_len: usize) -> bool;
        pub fn aq_bridge_remote_validate_dpop_jwt_structure(jwt: *const u8, jwt_len: usize, out_spans: *mut usize, out_spans_len: usize) -> u8;
        pub fn aq_bridge_remote_validate_dpop_claims(typ: *const u8, typ_len: usize, alg: *const u8, alg_len: usize, kty: *const u8, kty_len: usize, crv: *const u8, crv_len: usize, x_len: usize, y_len: usize, sig_len: usize, htm: *const u8, htm_len: usize, expected_method: *const u8, expected_method_len: usize, iat: i64, now_secs: u64, jti: *const u8, jti_len: usize) -> u8;
        pub fn aq_bridge_remote_dpop_htu_matches(claimed_htu: *const u8, claimed_htu_len: usize, canonical_origin: *const u8, canonical_origin_len: usize, uri_path: *const u8, uri_path_len: usize) -> bool;
        pub fn aq_bridge_remote_step_up_bind_key_tag(kind: *const u8, kind_len: usize) -> u8;
        pub fn aq_bridge_remote_step_up_verify_version(kind: *const u8, kind_len: usize, has_payload_exp_ver: bool, payload_exp_ver: u64, step_ver_kind: u8, step_ver_u64: u64, step_ver_str: *const u8, step_ver_str_len: usize, has_bound_val: bool, bound_val: *const u8, bound_val_len: usize, host_epoch: u64) -> bool;
        pub fn aq_bridge_remote_validate_sha256_hex_64(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_remote_sse_should_forward(event_kind: *const u8, event_kind_len: usize, scope: u8, step_up_enabled: bool, has_project_filter: bool, wanted_project: *const u8, wanted_project_len: usize, has_event_project: bool, event_project: *const u8, event_project_len: usize) -> bool;
        pub fn aq_bridge_remote_redact_is_exempt_pubkey_field(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_remote_redact_is_absolute_host_path(path: *const u8, path_len: usize) -> bool;
        pub fn aq_bridge_remote_compact_truncate_prefix_len(text_utf8: *const u8, text_utf8_len: usize) -> usize;
        pub fn aq_bridge_remote_enable_validate_field_and_content_type(field_name: *const u8, field_name_len: usize, has_ct: bool, ct_val: *const u8, ct_val_len: usize) -> u8;
        pub fn aq_bridge_remote_pairing_clock_jump_ms(opened_wall_ms: u64, now_wall_ms: u64, elapsed_mono_ms: u64) -> u64;
        pub fn aq_bridge_remote_pairing_window_expired(opened_wall_ms: u64, wall_expires_ms: u64, mono_expires_ms: u64, now_wall_ms: u64, elapsed_mono_ms: u64) -> bool;
        pub fn aq_bridge_remote_pairing_charge_attempt(total_requests: usize, tracked_ip_count: usize, ip_known: bool, ip_count: usize, out_next: *mut usize, out_next_len: usize) -> u8;
        pub fn aq_bridge_remote_pairing_request_effective_status(status: u8, now_wall_ms: u64, elapsed_mono_ms: u64, has_approved_at: bool, approved_at_ms: u64, redeem_exp_wall_ms: u64, redeem_exp_mono_ms: u64, is_abort_redeem: bool) -> u8;
        pub fn aq_bridge_remote_pairing_validate_p256_spki_der(der: *const u8, der_len: usize) -> u8;
        pub fn aq_bridge_remote_pairing_sanitize_label_span(raw_utf8: *const u8, raw_utf8_len: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_remote_validate_pairing_qr_uri(uri: *const u8, uri_len: usize) -> u8;
        pub fn aq_bridge_remote_qr_select_version(byte_len: usize, out_spec: *mut usize, out_spec_len: usize) -> u8;
        pub fn aq_bridge_remote_qr_gf_mul(a: u8, b: u8) -> u8;
        pub fn aq_bridge_remote_qr_format_and_version_bits(version: u8, mask: u8, out_bits: *mut u32, out_bits_len: usize) -> bool;
        pub fn aq_bridge_remote_dpop_jti_decision(already_seen: bool, active_count: usize, cap_per_device: usize) -> u8;
        pub fn aq_bridge_remote_dpop_jti_is_expired(entry_ts_secs: u64, now_secs: u64) -> bool;
        pub fn aq_bridge_remote_sse_can_acquire(total_active: usize, device_active: usize) -> u8;
        pub fn aq_bridge_remote_keep_awake_wants_awake(power_tag: u8, transport_phase: u8, policy_tag: u8) -> bool;
        pub fn aq_bridge_remote_session_verify_token_step(config_enabled: bool, device_revoked: bool, session_revoked: bool, session_epoch: u64, host_epoch: u64, device_kind: u8, expected_kind: u8, origin_matches: bool, now_ms: u64, idle_exp_ms: u64, abs_exp_ms: u64, match_slot: u8, has_pending_issued: bool, pending_issued_ms: u64, has_prev_grace: bool, prev_grace_until_ms: u64, out_times: *mut u64, out_times_len: usize) -> u8;
        pub fn aq_bridge_remote_session_stage_pending_step(config_enabled: bool, device_revoked: bool, session_revoked: bool, session_epoch: u64, host_epoch: u64, kind_and_origin_ok: bool, now_ms: u64, idle_exp_ms: u64, abs_exp_ms: u64, pending_hash_valid: bool, eq_active_hash: bool, eq_prev_hash: bool, eq_pending_hash: bool, has_pending_issued: bool, pending_issued_ms: u64) -> u8;
        pub fn aq_bridge_remote_refresh_rotate_step(config_enabled: bool, device_revoked: bool, old_revoked: bool, session_epoch: u64, host_epoch: u64, kind_and_origin_ok: bool, now_ms: u64, idle_exp_ms: u64, abs_exp_ms: u64, out_next_idle: *mut u64, out_next_idle_len: usize) -> u8;
        pub fn aq_bridge_remote_is_tailscale_ipv4(a: u8, b: u8, c: u8, d: u8) -> bool;
        pub fn aq_bridge_remote_is_tailscale_ipv6(s0: u16, s1: u16, s2: u16) -> bool;
        pub fn aq_bridge_remote_validate_lan_bind_ipv4(a: u8, b: u8, c: u8, d: u8, allow_loopback: bool) -> u8;
        pub fn aq_bridge_remote_validate_lan_bind_ipv6(s0: u16, s1: u16, s2: u16, s3: u16, s4: u16, s5: u16, s6: u16, s7: u16, allow_loopback: bool) -> u8;
        pub fn aq_bridge_remote_combine_origin_and_port(canonical_origin: *const u8, canonical_origin_len: usize, requested_port: u16, out_port: *mut u32, out_port_len: usize) -> u8;
        pub fn aq_bridge_remote_classify_bind_error(err_msg: *const u8, err_msg_len: usize) -> u8;
        pub fn aq_bridge_remote_extract_x509_spki_span(cert_der: *const u8, cert_der_len: usize, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_remote_validate_combined_pem(combined: *const u8, combined_len: usize, out_counts: *mut usize, out_counts_len: usize) -> u8;
        pub fn aq_bridge_remote_parse_localapi_http_head(buf: *const u8, buf_len: usize, out_meta: *mut usize, out_meta_len: usize) -> u8;
        pub fn aq_bridge_remote_validate_chunked_body(input: *const u8, input_len: usize, out_decoded_len: *mut usize, out_decoded_len_len: usize) -> u8;
        pub fn aq_bridge_remote_detect_network_change(base_has_ssid: bool, base_ssid: *const u8, base_ssid_len: usize, cur_has_ssid: bool, cur_ssid: *const u8, cur_ssid_len: usize, bound_is_loopback: bool, cur_ips_empty: bool, cur_ips_has_bound: bool) -> u8;

        // Batch Kova-23 (ABI v26): crates/voice (48) + crates/runtime (58)
        pub fn aq_bridge_voice_budget_clock_rollback_ok(max_recorded_ms: u64, now_ms: u64) -> bool;
        pub fn aq_bridge_voice_budget_ceil_cent_micros(raw_micros: u64) -> u64;
        pub fn aq_bridge_voice_budget_admit_check(is_free_local: bool, budget_mode_tag: u8, billing_quality_tag: u8, p1_micros: u64, p2_micros: u64, committed_micros: u64, active_reserved_micros: u64, unknown_cost_rows: u64, daily_cap_micros: u64, override_active: bool, out_meta: *mut u64, out_meta_len: usize) -> u8;
        pub fn aq_bridge_voice_budget_mid_call_check(is_free_local: bool, budget_mode_tag: u8, billing_quality_tag: u8, max_per_min_micros: u64, max_per_turn_micros: u64, accumulated_micros: u64, prev_reserved_micros: u64, committed_micros: u64, other_reserved_micros: u64, daily_cap_micros: u64, elapsed_ms: u64, turn_count: u64, saw_unpriced: bool, override_active: bool, day_cmp: i8, now_ms: u64, last_wall_ms: u64, out_meta: *mut u64, out_meta_len: usize) -> u8;
        pub fn aq_bridge_voice_budget_usage_ingest_step(acc_is_free_local: bool, has_prev_seq: bool, prev_seq: u64, has_prev_mode: bool, prev_mode_tag: u8, prev_in: u64, prev_out: u64, prev_cr: u64, prev_cw: u64, prev_reas: u64, prev_cost_micros: u64, rep_seq: u64, rep_mode_tag: u8, rep_is_free_local: bool, rep_quality_tag: u8, rep_has_cost: bool, rep_cost_micros: u64, rep_in: u64, rep_out: u64, rep_cr: u64, rep_cw: u64, rep_reas: u64, out_next: *mut u64, out_next_len: usize) -> u8;
        pub fn aq_bridge_voice_budget_standalone_pricing_plan(is_free_local: bool, has_received_usage: bool, saw_unknown_cost: bool, saw_estimate_or_partial: bool, total_known_cost_micros: u64, started_at_ms: u64, ended_at_ms: u64, out_meta: *mut u64, out_meta_len: usize) -> u8;
        pub fn aq_bridge_voice_budget_clamp_i64_token(raw: u64) -> i64;
        pub fn aq_bridge_voice_budget_parse_mode(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_voice_settings_idle_sleep_ms(idle_sleep_secs: u64) -> u64;
        pub fn aq_bridge_voice_settings_override_active(override_day: *const u8, override_day_len: usize, today: *const u8, today_len: usize) -> bool;
        pub fn aq_bridge_voice_conductor_scope_is_active(voice_enabled: bool, route_consent_valid: bool, vault_locked: bool, sanitizer_failed: bool) -> bool;
        pub fn aq_bridge_voice_conductor_project_accessible(in_accessible: bool, is_remote: bool, in_remote_allowed: bool, deleted: bool) -> bool;
        pub fn aq_bridge_voice_conductor_provenance_ok(prov_tag: u8, all_projects_accessible: bool) -> bool;
        pub fn aq_bridge_voice_conductor_safe_refusal_code(voice_enabled: bool, route_consent_valid: bool, vault_locked: bool, sanitizer_failed: bool, prov_tag: u8) -> u8;
        pub fn aq_bridge_voice_conductor_scope_auth_changed(prev_enabled: bool, prev_consent: bool, prev_vault_locked: bool, prev_sanitizer_failed: bool, prev_is_remote: bool, next_enabled: bool, next_consent: bool, next_vault_locked: bool, next_sanitizer_failed: bool, next_is_remote: bool, remote_projects_equal: bool, allowed_hash_equal: bool) -> bool;
        pub fn aq_bridge_voice_conductor_recheck_flush_action(item_tag: u8, scope_active: bool, prov_tag: u8, all_projects_accessible: bool) -> u8;
        pub fn aq_bridge_voice_conductor_is_quiet(model_turn_open: bool, user_speaking: bool, playing: bool, has_awaiting_until: bool, awaiting_until_ms: u64, now_ms: u64) -> bool;
        pub fn aq_bridge_voice_conductor_speech_slice_plan(pcm_len: usize, max_buffered_bytes: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_voice_conductor_trim_cut_bytes(total_bytes: usize, max_buffered_bytes: usize, chunk_len: usize) -> usize;
        pub fn aq_bridge_voice_conductor_reconnect_backoff_ms(failures: usize) -> u64;
        pub fn aq_bridge_voice_conductor_scope_change_stop_reason(hard_stopped: bool, voice_enabled: bool, route_consent_valid: bool, vault_locked: bool, sanitizer_failed: bool, has_bound_epoch: bool, bound_epoch: u64, scope_epoch: u64, has_bound_hash: bool, hashes_equal: bool) -> u8;
        pub fn aq_bridge_voice_conductor_tick_decision(hard_stopped: bool, link_tag: u8, active_sessions: u8, scope_stop_tag: u8, session_started_ms: u64, session_cap_ms: u64, session_cap_warn_ms: u64, cap_warned: bool, has_awaiting: bool, awaiting_until_ms: u64, model_turn_open: bool, user_speaking: bool, playing: bool, has_drain: bool, drain_deadline_ms: u64, has_pending_notices: bool, scope_active: bool, last_interaction_ms: u64, idle_sleep_ms: u64, has_demand: bool, retry_at_ms: u64, now_ms: u64, out_meta: *mut u64, out_meta_len: usize) -> u8;
        pub fn aq_bridge_voice_policy_error_http_status(err_tag: u8) -> u16;
        pub fn aq_bridge_voice_policy_validate_message_target(recipient: *const u8, recipient_len: usize, project_accessible: bool, as_owner: bool) -> u8;
        pub fn aq_bridge_voice_tools_parse_name(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_voice_tools_is_allowed(name: *const u8, name_len: usize, role_tag: u8, is_remote: bool) -> bool;
        pub fn aq_bridge_voice_tools_classify_delegated(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_voice_policy_check_delegated_tool(from_person: bool, memory_mode_tag: u8, mcp_tool_name: *const u8, mcp_tool_name_len: usize, has_target_project: bool, target_project_accessible: bool) -> u8;
        pub fn aq_bridge_voice_policy_guard_authorize_tool(snapshot_enabled: bool, is_pre_place: bool, is_more_tools: bool, tool_in_snapshot: bool, mcp_tool_name: *const u8, mcp_tool_name_len: usize, has_project: bool, project_in_snapshot: bool) -> u8;
        pub fn aq_bridge_voice_confirm_check_answerable(project_accessible: bool, decision_kind_tag: u8, has_action: bool, decision_is_open: bool, has_fresh_user_turn: bool, current_turn_seq: u64, decision_created_turn_seq: u64, utterance_at_ms: u64, decision_created_at_ms: u64) -> u8;
        pub fn aq_bridge_voice_confirm_spoken_step(answerable_tag: u8, confirmed: bool, can_evidence_readback: bool, has_pending_draft: bool, draft_session_matches: bool, draft_generation: u64, ctx_generation: u64, draft_decision_matches: bool, draft_expected_rev: u64, decision_rev: u64, draft_recipient_matches: bool, draft_expires_at_ms: u64, now_ms: u64, readback_evidenced: bool, draft_proposed_turn_seq: u64, current_turn_seq: u64, has_override_reply: bool, reply_hash_matches: bool) -> u8;
        pub fn aq_bridge_voice_confirm_ui_step(confirmed: bool, project_accessible: bool, decision_kind_tag: u8, has_action: bool, decision_is_open: bool, has_pending_draft: bool, draft_session_matches: bool, draft_generation: u64, ctx_generation: u64, draft_decision_matches: bool, draft_expected_rev: u64, decision_rev: u64, draft_recipient_matches: bool, draft_expires_at_ms: u64, now_ms: u64) -> u8;
        pub fn aq_bridge_voice_control_is_window_action(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_voice_control_is_allowed_open_place(place: *const u8, place_len: usize, has_project_arg: bool) -> u8;
        pub fn aq_bridge_voice_control_validate_outcome(action_tag: u8, change_tag: u8, authorized: bool, panel_open: bool, status_tag: u8, out_ok: *mut u8, out_ok_len: usize) -> u8;
        pub fn aq_bridge_voice_control_validate_review_words(text: *const u8, text_len: usize, max_chars: usize) -> bool;
        pub fn aq_bridge_voice_control_change_allowed(change_tag: u8, grant_draft: bool, grant_send: bool, grant_backlog: bool) -> bool;
        pub fn aq_bridge_voice_control_desk_expired_status(has_pending: bool, expires_at_ms: u64, authorized: bool, now_ms: u64) -> u8;
        pub fn aq_bridge_voice_redaction_is_always_sensitive_key(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_voice_redaction_number_looks_sensitive(digits: *const u8, digits_len: usize) -> bool;
        pub fn aq_bridge_voice_redaction_utf8_truncate_len(text: *const u8, text_len: usize, max_bytes: usize) -> usize;
        pub fn aq_bridge_voice_redaction_char_truncate_len(text: *const u8, text_len: usize, max_chars: usize) -> usize;
        pub fn aq_bridge_voice_relay_notice_prefix_len(text: *const u8, text_len: usize, max_chars: usize, out_needs_ellipsis: *mut u8, out_needs_ellipsis_len: usize) -> usize;
        pub fn aq_bridge_voice_protocol_parse_client_msg_kind(kind: *const u8, kind_len: usize) -> u8;
        pub fn aq_bridge_voice_preflight_validate_negotiated(neg_valid: bool, neg_verified_before_media: bool, input_supported: bool, output_supported: bool, neg_topology_tag: u8, expected_topology_tag: u8) -> u8;
        pub fn aq_bridge_voice_status_compute_readiness(has_provider: bool, has_model: bool, vault_locked: bool, missing_creds_count: usize, consent_granted: bool, voice_enabled: bool) -> u8;
        pub fn aq_bridge_voice_relay_status_outcome_tag(ok: bool, has_status_str: bool, status_str: *const u8, status_str_len: usize, sent_is_true: bool) -> u8;
        pub fn aq_bridge_voice_consent_categories_mask(share_personal_context: bool, pa_memory_enabled: bool, supports_native_tools: bool, web_search_enabled: bool, supports_web_search: bool) -> u8;
        pub fn aq_bridge_runtime_outcome_closure_confirmed(prior_confirmed: bool, current_confirmed: bool) -> bool;
        pub fn aq_bridge_runtime_provider_takes_model(provider_id: *const u8, provider_id_len: usize, model: *const u8, model_len: usize, listed_match: bool) -> bool;
        pub fn aq_bridge_runtime_model_base_name_len(model: *const u8, model_len: usize) -> usize;
        pub fn aq_bridge_runtime_did_not_find_session(session_kind_tag: u8, session_id: *const u8, session_id_len: usize, end_tag: u8, message: *const u8, message_len: usize) -> bool;
        pub fn aq_bridge_runtime_did_not_cut(session_kind_tag: u8, place: *const u8, place_len: usize, end_tag: u8, message: *const u8, message_len: usize) -> bool;
        pub fn aq_bridge_runtime_cut_validate_new_session_id(new_id: *const u8, new_id_len: usize, has_old: bool, old_id: *const u8, old_id_len: usize) -> bool;
        pub fn aq_bridge_runtime_stream_turn_end_classify(cancelled: bool, has_refusal: bool, has_error: bool, saw_turn_finished: bool, has_exit_code: bool, exit_code: i32) -> u8;
        pub fn aq_bridge_runtime_process_was_killed(has_exit_code: bool, exit_code: i32) -> bool;
        pub fn aq_bridge_runtime_quota_is_codex_refusal_code(code: *const u8, code_len: usize, err_type: *const u8, err_type_len: usize, codex_err_info: *const u8, codex_err_info_len: usize) -> bool;
        pub fn aq_bridge_runtime_quota_is_http_refusal(http_status: u16, code: *const u8, code_len: usize, has_delay: bool, delay_secs: u64) -> bool;
        pub fn aq_bridge_runtime_quota_parse_rfc3339_ms(raw: *const u8, raw_len: usize, out_ms: *mut u64, out_ms_len: usize) -> bool;
        pub fn aq_bridge_runtime_quota_parse_reset_u64_ms(val: u64) -> u64;
        pub fn aq_bridge_runtime_quota_parse_reset_decimal_ms(raw: *const u8, raw_len: usize, out_ms: *mut u64, out_ms_len: usize) -> bool;
        pub fn aq_bridge_runtime_quota_window_minutes(text: *const u8, text_len: usize, out_minutes: *mut u64, out_minutes_len: usize) -> bool;
        pub fn aq_bridge_runtime_quota_codex_normalize_window_minutes(raw_minutes: u64, usual_minutes: u64) -> u64;
        pub fn aq_bridge_runtime_quota_codex_is_depleted_code(raw: *const u8, raw_len: usize) -> bool;
        pub fn aq_bridge_runtime_quota_codex_is_positive_depletion_msg(msg: *const u8, msg_len: usize) -> bool;
        pub fn aq_bridge_runtime_quota_codex_in_file_supersedes(prev_has_ts: bool, prev_ts: u64, prev_line: usize, next_has_ts: bool, next_ts: u64, next_line: usize) -> bool;
        pub fn aq_bridge_runtime_quota_codex_bracket_undated_ts(line_idx: usize, dated_line_idxs: *const usize, dated_line_idxs_len: usize, dated_ts: *const u64, dated_ts_len: usize, written_at_ms: u64) -> u64;
        pub fn aq_bridge_runtime_quota_agy_used_percent(remaining_fraction: f64) -> f64;
        pub fn aq_bridge_runtime_env_is_scrubbed_child_var(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_runtime_env_is_limited_claude_auth(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_runtime_env_is_limited_claude_host(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_runtime_env_is_limited_codex_auth(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_runtime_env_is_safe_posix_var_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_runtime_access_is_writing_git_subcmd(subcmd: *const u8, subcmd_len: usize) -> bool;
        pub fn aq_bridge_runtime_access_classify_shell_cmd(cmd: *const u8, cmd_len: usize) -> u8;
        pub fn aq_bridge_runtime_access_is_leaking_command(cmd: *const u8, cmd_len: usize) -> bool;
        pub fn aq_bridge_runtime_access_is_git_reading_subcmd(subcmd: *const u8, subcmd_len: usize) -> bool;
        pub fn aq_bridge_runtime_access_claude_is_fenced(access_tag: u8) -> bool;
        pub fn aq_bridge_runtime_access_codex_sandbox_and_enforces(access_tag: u8, allow_edits: bool, allowed_commands_count: usize, out_flags: *mut u8, out_flags_len: usize) -> u8;
        pub fn aq_bridge_runtime_skills_delivery_plan(provider_id: *const u8, provider_id_len: usize, access_tag: u8, choice_tag: u8, attached_count: usize, all_slugs_valid: bool) -> u8;
        pub fn aq_bridge_runtime_skills_validate_slug(slug: *const u8, slug_len: usize) -> bool;
        pub fn aq_bridge_runtime_catalog_effort_rank(effort: *const u8, effort_len: usize) -> u8;
        pub fn aq_bridge_runtime_catalog_split_agy_effort_suffix(id: *const u8, id_len: usize, out_base_len: *mut usize, out_base_len_len: usize) -> u8;
        pub fn aq_bridge_runtime_catalog_ansi_next_token(s: *const u8, s_len: usize, pos: usize, out_end: *mut usize, out_end_len: usize) -> u8;
        pub fn aq_bridge_runtime_claude_version_flags(version: *const u8, version_len: usize, out_semver: *mut u32, out_semver_len: usize) -> u8;
        pub fn aq_bridge_runtime_agy_version_has_login_status(version: *const u8, version_len: usize) -> bool;
        pub fn aq_bridge_runtime_opencode_version_is_too_old(version: *const u8, version_len: usize, out_major: *mut u32, out_major_len: usize) -> u8;
        pub fn aq_bridge_runtime_opencode_leads_an_agent(model: *const u8, model_len: usize) -> bool;
        pub fn aq_bridge_runtime_opencode_env_opens_channel(variable: *const u8, variable_len: usize) -> bool;
        pub fn aq_bridge_runtime_toml_find_top_level_string_span(toml: *const u8, toml_len: usize, key: *const u8, key_len: usize, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_runtime_mcp_toml_quote_len(s: *const u8, s_len: usize, out_len: *mut usize, out_len_len: usize) -> bool;
        pub fn aq_bridge_runtime_agy_shown_server_len(name: *const u8, name_len: usize) -> usize;
        pub fn aq_bridge_runtime_openai_sse_payload_span(line: *const u8, line_len: usize, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_runtime_wire_refusal_is_permanent(code: i64) -> bool;
        pub fn aq_bridge_runtime_acp_image_mime_tag(ext: *const u8, ext_len: usize) -> u8;
        pub fn aq_bridge_runtime_steering_place_transition(place_tag: u8, event_tag: u8, in_conversation: bool) -> u8;
        pub fn aq_bridge_runtime_lines_framing_step(cur_line_len: usize, overflowed: bool, max_line_bytes: usize, chunk_content_len: usize, has_newline: bool, out_next_len: *mut usize, out_next_len_len: usize) -> u8;
        pub fn aq_bridge_runtime_leftover_parse_ps_etime_secs(shown: *const u8, shown_len: usize, out_secs: *mut u64, out_secs_len: usize) -> bool;
        pub fn aq_bridge_runtime_leftover_same_start_window(pid: u32, pgid: u32, started_at_ms: u64, now_ms: u64, age_ms: u64, query_elapsed_ms: u64) -> bool;
        pub fn aq_bridge_runtime_orphan_is_safe_owned_leaf(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_runtime_orphan_is_safe_kill_marker(marker: *const u8, marker_len: usize) -> bool;
        pub fn aq_bridge_runtime_orphan_marker_matches_command(command: *const u8, command_len: usize, marker: *const u8, marker_len: usize) -> bool;
        pub fn aq_bridge_runtime_orphan_parse_ps_line(line: *const u8, line_len: usize, out_pids: *mut u32, out_pids_len: usize, out_cmd_span: *mut usize, out_cmd_span_len: usize) -> bool;
        pub fn aq_bridge_runtime_custody_validate_identifier(value: *const u8, value_len: usize) -> bool;
        pub fn aq_bridge_runtime_custody_validate_wire_frame_len(frame_len: usize) -> bool;
        pub fn aq_bridge_runtime_custody_authority_step(phase_tag: u8, available: bool, withdrawn: bool, has_transfer: bool, has_authorized: bool, has_adopted: bool, has_activated: bool, op_tag: u8, caller_is_current: bool, caller_is_old: bool, same_binding: bool, same_occurrence: bool, eligible: bool, epoch: u64, prefix_extends: bool, out_next: *mut u64, out_next_len: usize) -> u8;


        // Batch Kova-24 (ABI v27): desktop, daemon, store & engine
        pub fn aq_bridge_desktop_validate_attach_reply(ok: bool, is_loopback: bool, port: u16, code: *const u8, code_len: usize, line_len: usize, ends_with_lf: bool) -> bool;
        pub fn aq_bridge_desktop_env_should_scrub(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_desktop_connect_decision(clicked: bool, has_attach: bool, status_known: bool, status_code: i32, has_engine_bin: bool, has_web_index: bool) -> u8;
        pub fn aq_bridge_desktop_spawn_poll_deadline_ms(started_ms: u64, now_ms: u64, current_deadline_ms: u64, child_exited_now: bool, already_exited: bool) -> u64;
        pub fn aq_bridge_desktop_default_port(has_profile_dir_env: bool, profile_dir_env: *const u8, profile_dir_env_len: usize) -> u16;
        pub fn aq_bridge_desktop_is_launcher_url(url: *const u8, url_len: usize) -> bool;
        pub fn aq_bridge_desktop_is_allowed_engine_url(url: *const u8, url_len: usize, current_port: u16) -> bool;
        pub fn aq_bridge_desktop_navigation_action(url: *const u8, url_len: usize, current_port: u16, offered: bool) -> u8;
        pub fn aq_bridge_desktop_page_load_should_enter(finished: bool, url: *const u8, url_len: usize) -> bool;
        pub fn aq_bridge_daemon_parse_isolated_role(arg: *const u8, arg_len: usize) -> u8;
        pub fn aq_bridge_daemon_validate_isolated_role_args(role_tag: u8, has_name: bool, name: *const u8, name_len: usize, has_extra_arg: bool) -> u8;
        pub fn aq_bridge_daemon_validate_cli_flags(test_profile: bool, test_disable_http: bool, test_active_executions: usize) -> bool;
        pub fn aq_bridge_daemon_should_probe_login_shell(test_profile: bool) -> bool;
        pub fn aq_bridge_daemon_module_cap_flags(module_tag: u8) -> u8;
        pub fn aq_bridge_store_sql_validate_ident(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_store_sql_validate_table_short_name(short_name: *const u8, short_name_len: usize) -> bool;
        pub fn aq_bridge_store_sql_is_owned_or_sequence(table_name: *const u8, table_name_len: usize, module_id: *const u8, module_id_len: usize) -> bool;
        pub fn aq_bridge_store_sql_authorize_module_action(action_tag: u8, table_name: *const u8, table_name_len: usize, module_id: *const u8, module_id_len: usize) -> bool;
        pub fn aq_bridge_store_sql_lex_next_token(sql: *const u8, sql_len: usize, pos: usize, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_store_sql_is_allowed_leading_keyword(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_store_sql_is_forbidden_keyword(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_store_sql_is_from_clause_terminator(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_store_sql_is_conflict_action(word: *const u8, word_len: usize) -> bool;
        pub fn aq_bridge_store_sql_quoted_ident_equals_owned(raw_quoted: *const u8, raw_quoted_len: usize, module_id: *const u8, module_id_len: usize) -> bool;
        pub fn aq_bridge_store_sql_validate_owned_sql(module_id: *const u8, module_id_len: usize, sql: *const u8, sql_len: usize) -> u8;
        pub fn aq_bridge_store_scoped_budget_charge_pool(now_ms: u64, deadline_ms: u64, pool_left: usize, failed: bool, block_bytes: usize, out_next: *mut usize, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_budget_charge_io(now_ms: u64, deadline_ms: u64, ops_left: u32, failed: bool, out_next_ops: *mut u32, out_next_ops_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_budget_charge_read(now_ms: u64, deadline_ms: u64, ops_left: u32, reads_left: u32, bytes_left: u64, failed: bool, offset: i64, bytes: i32, admitted_file_bytes: u64, out_next: *mut u64, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_attested_file_valid(kind_tag: u8, bytes: i64) -> bool;
        pub fn aq_bridge_store_scoped_vfs_decide(scope_tag: u8, req_tag: u8, req_vfs: usize, req_seq: u64, req_kind: u8, read_offset: i64, read_bytes: i32, file_count: u8, f0_vfs: usize, f0_seq: u64, f0_kind: u8, f0_bytes: i64, f1_vfs: usize, f1_seq: u64, f1_kind: u8, f1_bytes: i64, budget_ready: bool, ops_left: u32, reads_left: u32, bytes_left: u64, out_state: *mut u64, out_state_len: usize) -> u8;
        pub fn aq_bridge_store_scoped_structural_work(high: u64, out_work: *mut u64, out_work_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_account_step(op_tag: u8, current: u64, high: u64, unknown: bool, old_size: i32, has_old: bool, new_size: i32, has_new: bool, out_next: *mut u64, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_arena_layout_valid(capacity: usize) -> bool;
        pub fn aq_bridge_store_scoped_arena_block_sizes(requested: i32, out_sizes: *mut usize, out_sizes_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_arena_header_valid(offset: usize, bump: usize, marker: u64, payload_size: usize, block_size: usize) -> bool;
        pub fn aq_bridge_store_scoped_warm_admissible(available: bool, cleanup_uncertain: bool, scoped_lock: bool, scoped_shm: u8, normal_shm: u8, normal_lock: i32, kind_tag: u8, has_region0: bool) -> bool;
        pub fn aq_bridge_store_scoped_warm_shm_mask(offset: i32, count: i32, out_mask: *mut u8, out_mask_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_warm_observe_shm_lock(available: bool, normal_shm: u8, offset: i32, count: i32, flags: i32, out_next: *mut u8, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_warm_db_lock_step(available: bool, normal_lock: i32, scoped_lock: bool, is_unlock: bool, lock_level: i32, out_next: *mut i64, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_warm_shm_scope_step(available: bool, normal_shm: u8, scoped_shm: u8, is_unlock: bool, offset: i32, count: i32, flags: i32, out_next_shm: *mut u8, out_next_shm_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_authorizer_allowed(phase: u8, has_accessor: bool, action_tag: u8, db_name: *const u8, db_name_len: usize, table_name: *const u8, table_name_len: usize, col_or_fn: *const u8, col_or_fn_len: usize) -> bool;
        pub fn aq_bridge_store_preserve_is_valid_identifier(value: *const u8, value_len: usize) -> bool;
        pub fn aq_bridge_store_preserve_validate_artifact_hex(artifact: *const u8, artifact_len: usize) -> bool;
        pub fn aq_bridge_store_preserve_terminal_allowed(data_count: usize, byte_count: usize, pressure: bool, stop: bool, state_tag: u8, has_exit: bool, exit_code: i32) -> bool;
        pub fn aq_bridge_store_preserve_observation_step(seq: usize, data_count: usize, byte_count: usize, pressure: bool, stop: bool, has_terminal: bool, obs_kind: u8, expected_ordinal: usize, obs_ordinal: usize, obs_run_seq: usize, obs_ms: u64, binding_matches: bool, data_text: *const u8, data_text_len: usize, term_state: u8, has_exit: bool, exit_code: i32, out_next: *mut usize, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_preserve_is_detach_eligible(seq: usize, pressure: bool, stop: bool, has_terminal: bool) -> bool;
        pub fn aq_bridge_store_preserve_validate_phase_shape(phase_tag: u8, managed: bool, has_initial_bound: bool, has_managed_start: bool, has_managed_restart: bool, has_detached: bool, has_adopted: bool, has_ready: bool, has_activated: bool, has_withdrawn: bool, has_applied: bool) -> bool;
        pub fn aq_bridge_store_preserve_reconcile_phase_step(op_tag: u8, cur_phase: u8, has_existing_receipt: bool, existing_matches: bool, old_epoch: u64, receipt_epoch: u64, now_ms: u64, occurrence_matches: bool, occurrence_is_new: bool, prefix_ok: bool, detach_eligible: bool, out_next_phase: *mut u8, out_next_phase_len: usize) -> u8;
        pub fn aq_bridge_store_preserve_validate_raw_run_row(has_pid: bool, pid_i64: i64, started_at_ms: i64, has_ended: bool, ended_at_ms: i64, uses_secrets: i64, cut_off: i64) -> bool;
        pub fn aq_bridge_store_trigger_parse_scope(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_trigger_parse_global_executor(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_trigger_parse_board_action(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_trigger_parse_kind(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_trigger_parse_outcome(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_trigger_parse_event_state(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_memory_parse_ledger_state(raw: *const u8, raw_len: usize) -> u8;
        pub fn aq_bridge_store_error_is_transient_sqlite(sqlite_code: i32) -> bool;
        pub fn aq_bridge_store_error_is_unreadable(error_kind: u8, sqlite_code: i32) -> bool;
        pub fn aq_bridge_store_error_to_api_code(error_kind: u8, out_retryable: *mut u8, out_retryable_len: usize) -> u8;
        pub fn aq_bridge_store_notes_check_seen_version(has_seen: bool, seen_version: u64, now_version: u64) -> u8;
        pub fn aq_bridge_store_backlog_search_shows_done(with_done: bool, has_column: bool, has_parent: bool, has_query: bool) -> bool;
        pub fn aq_bridge_store_backlog_parse_ticket_hash_number(word: *const u8, word_len: usize, out_num: *mut u64, out_num_len: usize) -> bool;
        pub fn aq_bridge_engine_auth_session_expires_at_ms(now_ms: u64) -> u64;
        pub fn aq_bridge_engine_auth_bootstrap_expires_at_ms(now_ms: u64, ttl_secs: u64) -> u64;
        pub fn aq_bridge_engine_ws_fallback_should_reject(is_ws_upgrade: bool, path: *const u8, path_len: usize) -> bool;
        pub fn aq_bridge_engine_ws_cswsh_verdict(is_ws_upgrade: bool, has_meta: bool, is_ws_route: bool, has_caller: bool, auth_method_tag: u8, sfs_state: u8, sfs_value: *const u8, sfs_value_len: usize, origin_state: u8, origin_matches: bool) -> u16;
        pub fn aq_bridge_engine_ws_project_id_in_path(path: *const u8, path_len: usize, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_engine_http_errors_clamp_limit(has_limit: bool, limit: usize) -> usize;
        pub fn aq_bridge_engine_http_page_errors_batch_ok(count: usize) -> bool;
        pub fn aq_bridge_engine_http_page_error_clamp_times(has_times: bool, times: usize) -> usize;
        pub fn aq_bridge_engine_http_page_error_clamp_at_ms(has_at_ms: bool, at_ms: u64, now_ms: u64) -> u64;
        pub fn aq_bridge_engine_webhook_validate_delivery_id(raw_id: *const u8, raw_id_len: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_engine_webhook_check_replay_window(now_ms: u64, timestamp_secs: i64, replay_window_secs: u32) -> bool;
        pub fn aq_bridge_engine_webhook_extract_v1_signature(raw_sig: *const u8, raw_sig_len: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_engine_vault_is_core_crate_target(root: *const u8, root_len: usize) -> bool;
        pub fn aq_bridge_engine_vault_is_core_crate_dir(root: *const u8, root_len: usize) -> bool;
        pub fn aq_bridge_engine_vault_is_workspace_tracing_target(place: *const u8, place_len: usize, root_is_registered_module: bool) -> bool;
        pub fn aq_bridge_engine_vault_is_workspace_source_path(place: *const u8, place_len: usize, root_is_registered_module: bool) -> bool;
        pub fn aq_bridge_engine_vault_is_static_place_kind_allowed(kind_tag: u8, place: *const u8, place_len: usize, is_registered_route_or_cmd: bool, is_core_tool: bool, is_registered_module: bool, is_registered_provider: bool) -> bool;
        pub fn aq_bridge_engine_crash_place_of_span(file_path: *const u8, file_path_len: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_engine_crash_lasted_bucket(elapsed_ms: u64, out_value: *mut u64, out_value_len: usize) -> u8;
        pub fn aq_bridge_engine_hang_spans_overlap(a_start: u64, a_end: u64, b_start: u64, b_end: u64) -> bool;
        pub fn aq_bridge_engine_dirfs_validate_rel_path(rel: *const u8, rel_len: usize, allow_reserved: bool) -> u8;
        pub fn aq_bridge_engine_msgfiles_is_safe_segment(value: *const u8, value_len: usize) -> bool;
        pub fn aq_bridge_engine_portrait_parse_data_url_spans(data_url: *const u8, data_url_len: usize, out_spans: *mut usize, out_spans_len: usize) -> bool;
        pub fn aq_bridge_engine_portrait_validate_base64(encoded: *const u8, encoded_len: usize, out_decoded_len: *mut usize, out_decoded_len_len: usize) -> bool;
        pub fn aq_bridge_engine_doc_validate_snapshot_sha256(sha256: *const u8, sha256_len: usize) -> bool;
        pub fn aq_bridge_engine_doc_megabytes_tenths(bytes: u64, out_parts: *mut u64, out_parts_len: usize) -> bool;
        pub fn aq_bridge_engine_doc_preview_is_binary(bytes: *const u8, bytes_len: usize, max_scan: usize) -> bool;
        pub fn aq_bridge_engine_doc_page_has_doctype(page: *const u8, page_len: usize, out_body_start: *mut usize, out_body_start_len: usize) -> bool;
        pub fn aq_bridge_engine_doc_file_serve_policy(is_external: bool, download: bool, mime_kind: u8, has_shown_media_type: bool, in_frame: bool, has_valid_pass: bool) -> u8;
        pub fn aq_bridge_engine_project_files_validate_rel_path(rel: *const u8, rel_len: usize) -> bool;
        pub fn aq_bridge_engine_web_pass_can_spend(pass_matches: bool, doc_matches: bool, version_matches: bool, now_ms: u64, until_ms: u64) -> bool;
        pub fn aq_bridge_engine_http_msgfile_upload_size_ok(has_content_length: bool, content_length: usize, max_bytes: usize) -> bool;
        pub fn aq_bridge_engine_custody_is_safe_flat_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_engine_custody_state_is_held(state_tag: u8) -> bool;
        pub fn aq_bridge_engine_custody_quota_allows(held_items: usize, held_bytes: u64, add_bytes: u64) -> bool;
        pub fn aq_bridge_engine_custody_reconcile_pending(state_tag: u8, slot_exists: bool, fingerprint_matches: bool, src_exists: bool) -> u8;
        pub fn aq_bridge_engine_setup_scan_budget_status(total_bytes: u64, elapsed_ms: u64) -> u8;
        pub fn aq_bridge_engine_setup_validate_anchored_rel_bytes(rel: *const u8, rel_len: usize) -> bool;
        pub fn aq_bridge_engine_managed_preserve_safe_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_engine_managed_preserve_marker_valid(schema: i64, expected_schema: i64, launcher_pid: u32, artifact_hex: *const u8, artifact_hex_len: usize, file_mode: u32, require_private_mode: bool) -> bool;
        pub fn aq_bridge_engine_preserve_protocol_accepts(call_tag: u8, ctrl_kind: u8, answer_tag: u8, receipt_kind: u8) -> bool;
        pub fn aq_bridge_engine_vault_stamp_matches_settled(before_seq: u64, after_seq: u64) -> bool;
        pub fn aq_bridge_engine_vault_seqlock_step(seq: u64, is_enter: bool, pending: bool) -> u64;
        pub fn aq_bridge_engine_policy_authority_step(op_tag: u8, active: bool, retired: bool, cur_enabled: bool, generation: u64, expected_gen: u64, next_enabled: bool, next_changed: bool, refresh_err: bool, out_next: *mut u64, out_next_len: usize) -> u8;
        pub fn aq_bridge_engine_sse_initial_cursor(latest: u64, has_last_event_id: bool, last_event_id: u64, has_after: bool, after: u64, journal_mismatch: bool, out_cursor: *mut u64, out_cursor_len: usize) -> bool;
        pub fn aq_bridge_engine_change_authorize_fenced(has_caller: bool, has_limits: bool, has_policy: bool, gate_tag: u8) -> bool;
        pub fn aq_bridge_engine_discovery_is_skip_dir(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_engine_worktree_scheduler_can_admit(active_count: usize, max_concurrency: usize, has_repo: bool, repo_is_busy: bool) -> bool;

        // Batch Kova-25 (ABI v28): store (56) & engine (56)
        pub fn aq_bridge_store_module_tx_validate_client_id(client_id: *const u8, client_id_len: usize) -> bool;
        pub fn aq_bridge_store_module_tx_validate_draft_key(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_store_module_tx_validate_draft_prefix(prefix: *const u8, prefix_len: usize) -> bool;
        pub fn aq_bridge_store_module_tx_validate_channel_name(channel: *const u8, channel_len: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_store_module_tx_validate_expiry_ms(has_expiry: bool, expires_at_ms: u64, now_ms: u64, max_ttl_ms: u64) -> u8;
        pub fn aq_bridge_store_module_tx_validate_policy_wake_input(source_tag: u8, has_task_id: bool, channel: *const u8, channel_len: usize, source_id: *const u8, source_id_len: usize, out_spans: *mut usize, out_spans_len: usize) -> u8;
        pub fn aq_bridge_store_module_tx_sanitize_policy_wake_label(from_tag: u8, has_steer_into: bool, out_sanitized: *mut u8, out_sanitized_len: usize) -> bool;
        pub fn aq_bridge_store_module_tx_validate_relayed_actor(actor: *const u8, actor_len: usize, relayed_by: *const u8, relayed_by_len: usize, is_mail: bool) -> bool;
        pub fn aq_bridge_store_module_tx_validate_relayed_decision_state(state_tag: u8, kind_tag: u8, has_action: bool, has_expected_rev: bool, expected_rev: u64, current_rev: u64) -> u8;
        pub fn aq_bridge_store_module_tx_validate_standalone_usage(started_at_ms: u64, ended_at_ms: u64, t0: i64, t1: i64, t2: i64, t3: i64, t4: i64, has_cost: bool, cost_is_finite_nonneg: bool, pricing_tag: u8, is_partial: bool, out_flags: *mut u8, out_flags_len: usize) -> u8;
        pub fn aq_bridge_store_module_mig_validate_module_id(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_store_module_mig_validate_versions(versions: *const i64, versions_len: usize) -> u8;
        pub fn aq_bridge_store_module_mig_check_downgrade(current_version: i64, max_compiled: i64) -> u8;
        pub fn aq_bridge_store_module_mig_diff_entry_allowed(module_id: *const u8, module_id_len: usize, obj_type_tag: u8, name: *const u8, name_len: usize, tbl_name: *const u8, tbl_name_len: usize, is_removal: bool) -> bool;
        pub fn aq_bridge_store_module_mig_core_fk_allowed(module_id: *const u8, module_id_len: usize, core_table: *const u8, core_table_len: usize, referenced_table: *const u8, referenced_table_len: usize) -> bool;
        pub fn aq_bridge_store_module_mig_count_pending(versions: *const i64, versions_len: usize, current_version: i64, out_count: *mut usize, out_count_len: usize) -> u8;
        pub fn aq_bridge_store_session_pref_is_uuid(id: *const u8, id_len: usize) -> bool;
        pub fn aq_bridge_store_session_pref_auto_end_minutes_valid(minutes: u32) -> bool;
        pub fn aq_bridge_store_session_pref_worker_eligible(agent_kind_tag: u8, is_archived: bool, has_project: bool, project_is_open: bool) -> bool;
        pub fn aq_bridge_store_session_pref_validate_draft_pair(client_id: *const u8, client_id_len: usize, draft_key: *const u8, draft_key_len: usize) -> bool;
        pub fn aq_bridge_store_session_pref_should_clear_pending(old_enabled: bool, new_enabled: bool, minutes: u32) -> u8;
        pub fn aq_bridge_store_scoped_mem_validate_internal_id(bytes: *const u8, bytes_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_mem_agent_row_valid(kind: *const u8, kind_len: usize, scope_kind: *const u8, scope_kind_len: usize, archived_is_null: bool, occurrence: i64, id_matches_selected: bool) -> bool;
        pub fn aq_bridge_store_scoped_mem_conv_row_valid(put_away_null: bool, parent_null: bool, lineage_null: bool, fork_session_null: bool, fork_place_null: bool, occurrence: i64, id_matches_selected: bool, project_matches: bool, agent_matches: bool) -> bool;
        pub fn aq_bridge_store_scoped_vfs_classify_open_flags(flags: i32) -> u8;
        pub fn aq_bridge_store_scoped_vfs_is_extra_pager(flags: i32, main_already_seen: bool) -> bool;
        pub fn aq_bridge_store_scoped_vfs_next_serial(current: u64, out_next: *mut u64, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_scoped_vfs_io_methods_valid(is_main_db: bool, i_version: i32, has_shm_map: bool, has_required_v1: bool, has_shm_rest: bool, has_fetch: bool, has_unfetch: bool) -> bool;
        pub fn aq_bridge_store_scoped_vfs_file_control_allowed(is_ordinary: bool, op: i32) -> bool;
        pub fn aq_bridge_store_scoped_vfs_measure_check(warm_matches: bool, budget_ok: bool, identity_matches: bool, is_database: bool, moved_rc_ok: bool, moved_val: i32, size_rc_ok: bool, size: i64, path_size: i64, limit: i64) -> bool;
        pub fn aq_bridge_store_agent_setup_effective_ask_user(is_archived: bool, base_ask_user: bool, setting_ask_user: bool, asks_nobody: bool) -> bool;
        pub fn aq_bridge_store_agent_setup_effective_memory_mode(is_archived: bool, base_mode_tag: u8, setting_mode_tag: u8) -> u8;
        pub fn aq_bridge_store_agent_setup_browser_if_readable(is_ok: bool, ok_val: bool, err_is_unreadable: bool) -> u8;
        pub fn aq_bridge_store_agent_setup_new_work_dispatch(work_kind_tag: u8, executor_kind_tag: u8) -> u8;
        pub fn aq_bridge_store_knowledge_validate_prompt_fields(title: *const u8, title_len: usize, content: *const u8, content_len: usize, has_secret: bool) -> u8;
        pub fn aq_bridge_store_knowledge_validate_skill_fields(name: *const u8, name_len: usize, has_secret: bool) -> u8;
        pub fn aq_bridge_store_knowledge_check_revision_match(has_seen: bool, seen: u64, current: u64) -> u8;
        pub fn aq_bridge_store_knowledge_note_title_span(raw_title: *const u8, raw_title_len: usize, prev_chars: usize, out_span: *mut usize, out_span_len: usize) -> u8;
        pub fn aq_bridge_store_knowledge_note_edit_guard(is_archived: bool, is_move: bool, has_title: bool, has_text: bool, is_partial: bool, has_seen: bool, seen: u64, current_version: u64, is_wiped: bool, is_agent: bool) -> u8;
        pub fn aq_bridge_store_knowledge_note_delete_guard(is_agent: bool, is_archived: bool, seen: u64, current_version: u64) -> u8;
        pub fn aq_bridge_store_knowledge_note_archive_timestamp(is_archived: bool, has_existing_at: bool, existing_at_ms: u64, now_ms: u64, out_ts: *mut u64, out_ts_len: usize) -> u8;
        pub fn aq_bridge_store_knowledge_library_agent_secret_guard(has_secret: bool, is_restore: bool) -> u8;
        pub fn aq_bridge_store_worktree_merge_result_outcome(kind_tag: u8, has_commit: bool) -> u8;
        pub fn aq_bridge_store_worktree_can_merge_now(merge_state_tag: u8, agent_working: bool, in_setup: bool) -> bool;
        pub fn aq_bridge_store_worktree_reserve_removal_allowed(wt_matches: bool, seq_matches: bool, state_tag: u8, agent_working: bool, command_running: bool, in_setup: bool, team_running: bool) -> bool;
        pub fn aq_bridge_store_worktree_validate_ack(project_open: bool, has_task: bool, state_tag: u8, keep: bool, merge_state_tag: u8, agent_working: bool, command_running: bool, ticket_open: bool, in_setup: bool, setup_undecided: bool, team_running: bool, wt_matches: bool, result_available: bool) -> bool;
        pub fn aq_bridge_store_worktree_ack_receipt_matches(is_owner_actor: bool, has_exec_id: bool, seq_matches: bool, provenance_is_ext_verified: bool, source_ref: *const u8, source_ref_len: usize, branch_name: *const u8, branch_name_len: usize, target_ref: *const u8, target_ref_len: usize, has_expected_target: bool, expected_target: *const u8, expected_target_len: usize, retarget: bool, repo_matches: bool, checkout_matches: bool) -> bool;
        pub fn aq_bridge_store_worktree_setup_arm_cas_ok(wt_state_tag: u8, setup_state_tag: u8, ledger_corrupt: bool, gen_matches: bool, rev_matches: bool, has_attempt: bool, attempt_matches: bool, attempt_phase_tag: u8, attempt_cancelled: bool) -> bool;
        pub fn aq_bridge_store_worktree_setup_settle_cas_ok(setup_state_tag: u8, has_expected_gen: bool, gen_matches: bool, has_expected_rev: bool, ledger_rev: u64, expected_rev: u64, has_expected_attempt: bool, attempt_matches: bool, has_failure: bool, is_engine_ended: bool, out_next_state: *mut u8, out_next_state_len: usize) -> bool;
        pub fn aq_bridge_store_prepared_message_body_valid(text: *const u8, text_len: usize, file_count: usize) -> bool;
        pub fn aq_bridge_store_prepared_can_send_due(has_last_turn_ahead: bool, is_edited: bool, has_send_at: bool, send_at_ms: u64, now_ms: u64, is_paused: bool) -> u8;
        pub fn aq_bridge_store_prepared_reader_allowed(has_project: bool, from_eq_to: bool, reader_is_other: bool, reader_is_fork: bool, has_conversation: bool) -> u8;
        pub fn aq_bridge_store_ownership_state_is_blocking(state_tag: u8, folder_scoped: bool) -> bool;
        pub fn aq_bridge_store_ownership_stage_crash_bound(has_existing_bound: bool, existing_bound_ms: u64, has_last_alive: bool, last_alive_ms: u64, started_at_ms: u64, out_bound: *mut u64, out_bound_len: usize) -> bool;
        pub fn aq_bridge_store_ownership_transition_allowed(current_state_tag: u8, target_state_tag: u8) -> bool;
        pub fn aq_bridge_store_runs_guards_restore_eligible(cut_off: bool, has_stop_requested: bool, is_process_kind: bool, project_open_unpaused: bool, setting_restores_commands: bool) -> bool;
        pub fn aq_bridge_engine_mcp_catalog_tool_place(name: *const u8, name_len: usize, is_needed_group: bool, out_place: *mut usize, out_place_len: usize) -> bool;
        pub fn aq_bridge_engine_mcp_catalog_is_always_load(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_engine_mcp_catalog_program_split(total_tools: usize, has_most: bool, most: usize, out_plan: *mut usize, out_plan_len: usize) -> bool;
        pub fn aq_bridge_engine_mcp_catalog_first_sentence_end(description: *const u8, description_len: usize, out_end: *mut usize, out_end_len: usize) -> bool;
        pub fn aq_bridge_engine_mcp_catalog_caller_redaction_flags(agent_kind_tag: u8, has_agents_save: bool) -> u8;
        pub fn aq_bridge_engine_mcp_catalog_is_only_assistant_tool(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_engine_mcp_catalog_assistant_reach(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_engine_mcp_catalog_why_out_of_reach(agent_kind_tag: u8, name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_engine_mcp_memory_dispatch_op(name: *const u8, name_len: usize) -> u8;
        pub fn aq_bridge_engine_mcp_memory_read_access_gate(has_named_project: bool, has_kind: bool, kind_tag: u8, memory_mode_tag: u8, sees_assistant_notes: bool, project_memory_enabled: bool) -> u8;
        pub fn aq_bridge_engine_mcp_memory_consent_mode(memory_mode_tag: u8, touches_global: bool, is_assistant: bool) -> u8;
        pub fn aq_bridge_engine_mcp_memory_validate_mode(mode: *const u8, mode_len: usize, allow_move: bool) -> u8;
        pub fn aq_bridge_engine_mcp_memory_validate_save_args(mode_tag: u8, has_find: bool, has_content: bool, has_cue: bool, has_move_field: bool, has_restore_version: bool) -> u8;
        pub fn aq_bridge_engine_mcp_memory_reconcile_cas(has_rev: bool, rev_ver: u64, has_explicit_id: bool, ids_match: bool, has_explicit_ver: bool, explicit_ver: u64, out_ver: *mut u64, out_ver_len: usize) -> u8;
        pub fn aq_bridge_engine_mcp_memory_saved_includes_version(mode_tag: u8) -> bool;
        pub fn aq_bridge_engine_mcp_knowledge_validate_show(word: *const u8, word_len: usize, allowed_mask: u8) -> u8;
        pub fn aq_bridge_engine_mcp_knowledge_withheld_kind(has_secret_shape: bool, has_hidden_value: bool) -> u8;
        pub fn aq_bridge_engine_mcp_knowledge_prompt_scope_allowed(scope_kind_tag: u8, caller_has_project: bool, project_ids_match: bool) -> bool;
        pub fn aq_bridge_engine_mcp_knowledge_toolkit_hidden_count(total_skill_ids: usize, visible_included: usize, out_hidden: *mut usize, out_hidden_len: usize) -> bool;
        pub fn aq_bridge_engine_mcp_knowledge_lesson_note_kind(state: *const u8, state_len: usize, counted: u64, all_found: bool, out_flags: *mut u8, out_flags_len: usize) -> u8;
        pub fn aq_bridge_engine_mcp_commands_dispatch_op(name: *const u8, name_len: usize, is_restricted: bool) -> u8;
        pub fn aq_bridge_engine_mcp_commands_visible_run_allowed(project_matches: bool, has_command_id: bool, command_visible: bool, started_by_caller: bool) -> u8;
        pub fn aq_bridge_engine_mcp_commands_mutate_guard(can_write_commands: bool, command_visible: bool, scope_kind_tag: u8, existing_has_secret: bool, new_line_has_secret: bool, is_folder_move: bool) -> u8;
        pub fn aq_bridge_engine_mcp_commands_validate_folder_name(name: *const u8, name_len: usize) -> bool;
        pub fn aq_bridge_engine_vault_validate_key_id(key_id: *const u8, key_id_len: usize) -> bool;
        pub fn aq_bridge_engine_vault_keychain_status_available(sec_status: i32, flags: u32) -> bool;
        pub fn aq_bridge_engine_vault_keychain_item_found(sec_status: i32) -> u8;
        pub fn aq_bridge_engine_vault_keychain_creation_error(sec_status: i32) -> u8;
        pub fn aq_bridge_engine_vault_cipher_is_current_envelope(sealed: *const u8, sealed_len: usize) -> bool;
        pub fn aq_bridge_engine_vault_finish_change_action(pending: bool, next_state_tag: u8, has_valid_command: bool, was_accepted: bool) -> u8;
        pub fn aq_bridge_engine_state_awake_for_work(is_heard_at_work: bool, silent_turns: usize) -> u8;
        pub fn aq_bridge_engine_state_is_local_window(origin_tag: u8, client_known: bool) -> bool;
        pub fn aq_bridge_engine_state_grace_event_kind(changed: bool, prev_phase_tag: u8, next_phase_tag: u8) -> u8;
        pub fn aq_bridge_engine_state_sse_conn_refcount_step(current_count: usize, is_connect: bool, out_next: *mut usize, out_next_len: usize) -> u8;
        pub fn aq_bridge_engine_state_journal_drop_actions(raw_changes_before: u64, changes_before: u64, now_changes: u64) -> u8;
        pub fn aq_bridge_engine_state_run_silence_threshold_ms(is_http_model: bool) -> u64;
        pub fn aq_bridge_engine_state_run_silence_check(last_sign_ms: u64, now_ms: u64, may_be_silent_ms: u64, has_patience: bool, patience_ms: u64, out_ends: *mut u64, out_ends_len: usize) -> u8;
        pub fn aq_bridge_engine_state_background_kind_to_process(bg_kind_tag: u8) -> u8;
        pub fn aq_bridge_engine_state_background_title_span(raw_title: *const u8, raw_title_len: usize, out_span: *mut usize, out_span_len: usize) -> bool;
        pub fn aq_bridge_engine_notice_offer_is_open(since_ms: u64, now_ms: u64) -> bool;
        pub fn aq_bridge_engine_notice_select_channel(has_open_window: bool, has_known_listener: bool, app_rules_ok: bool, without_windows: bool, helper_available: bool) -> u8;
        pub fn aq_bridge_engine_notice_event_project_mode(project_id_count: usize) -> u8;
        pub fn aq_bridge_engine_notice_scope_allowed(scope_is_all: bool, is_raised_kind: bool, has_event_project: bool, event_project_allowed: bool, has_remembered: bool, remembered_nonempty: bool, remembered_all_allowed: bool, tag_is_bundled: bool, place_is_open_space: bool, has_place_project: bool, place_project_allowed: bool) -> bool;
        pub fn aq_bridge_engine_notice_direct_rate_limit(has_last: bool, elapsed_ms: u64, out_retry_secs: *mut u64, out_retry_secs_len: usize) -> u8;
        pub fn aq_bridge_engine_notice_direct_eligibility(rate_limited: bool, needs_you_enabled: bool, announces_now: bool, channel_tag: u8) -> u8;
        pub fn aq_bridge_engine_fixture_advance_generation(retired: bool, generation: u64, out_next: *mut u64, out_next_len: usize) -> bool;
        pub fn aq_bridge_engine_fixture_connect_allowed(peer_matches: bool, retired: bool, has_connection: bool, has_challenge: bool, challenge_matches: bool) -> bool;
        pub fn aq_bridge_engine_fixture_approval_valid(connected: bool, expected_alive: bool, gen_matches: bool, occ_matches: bool, now_ms: u64, expires_ms: u64) -> bool;
        pub fn aq_bridge_engine_fixture_admit_step(connected: bool, occurrence: u64, expected_next: u64, elapsed_since_rate_ms: u64, cur_rate: u32, request_valid: bool, has_active_grant: bool, out_next: *mut u64, out_next_len: usize) -> u8;
        pub fn aq_bridge_engine_fixture_release_step(connected: bool, next_occ: u64, req_occ: u64, grant_ptr_eq: bool, grant_conn_eq: bool, peer_matches: bool, now_ms: u64, expires_ms: u64, has_screened_bytes: bool, frame_matches: bool, write_ok: bool) -> u8;
        pub fn aq_bridge_engine_ops_launch_can_start(supervisor_closed: bool, scope_kind_tag: u8, project_matches: bool) -> u8;
        pub fn aq_bridge_engine_ops_launch_shell_end_map(end_kind_tag: u8, has_exit_code: bool, exit_code: i32, out_outcome: *mut i64, out_outcome_len: usize) -> bool;
        pub fn aq_bridge_engine_ops_restore_revalidate_gate(has_stop_intent: bool, ownership_blocked: bool, has_persisted_canon: bool, persisted_is_dir: bool, has_expected_key: bool, folder_key_matches: bool, has_task_id: bool, has_recorded_ws: bool, ws_matches: bool, within_root: bool, canon_matches: bool) -> u8;
        pub fn aq_bridge_engine_ops_receipt_is_retryable_store_err(err_kind_tag: u8) -> bool;
        pub fn aq_bridge_engine_ops_receipt_retry_step(retryable: bool, fast_idx: usize, is_stopping: bool, out_next: *mut u64, out_next_len: usize) -> u8;
        pub fn aq_bridge_engine_ops_receipt_annotate_terminal(has_pending_receipt: bool, pending_status_tag: u8, is_ending: bool, run_is_active: bool) -> u8;

        // Batch Kova-26 (ABI v29 — AQ bug-fix kernels #144..#148, 21 exports)
        pub fn aq_bridge_runtime_provenance_key_valid(key: *const u8, key_len: usize) -> bool;
        pub fn aq_bridge_runtime_provenance_token_valid(token: *const u8, token_len: usize) -> bool;
        pub fn aq_bridge_runtime_environ_has_provenance_cookie(environ: *const u8, environ_len: usize, key: *const u8, key_len: usize, token: *const u8, token_len: usize) -> bool;
        pub fn aq_bridge_runtime_process_cleanup_match(pid: i32, own_pid: i32, own_pgid: i32, own_sid: i32, proc_pgid: i32, proc_sid: i32, target_sid: i32, has_cookie_match: bool, has_proc_start: bool, proc_start_ms: u64, origin_start_ms: u64, max_end_ms: u64) -> u8;
        pub fn aq_bridge_runtime_process_cleanup_can_signal_group(proc_pgid: i32, own_pid: i32, own_pgid: i32, own_sid: i32) -> bool;
        pub fn aq_bridge_runtime_process_cleanup_settlement(remaining_same_session: usize, remaining_escaped: usize, scan_ok: bool) -> u8;
        pub fn aq_bridge_store_team_cancel_ticket_transition(run_state_tag: u8, column_starts_work: bool, is_pending_col: bool, is_done_col: bool, has_pending_column: bool, has_todo_column: bool) -> u8;
        pub fn aq_bridge_store_team_cancel_ticket_transition_seq(current_seq: u64, moved: bool, out_next: *mut u64, out_next_len: usize) -> bool;
        pub fn aq_bridge_store_team_cancel_should_notify_interrupted(column_starts_work: bool, is_pending_col: bool, moved_out_of_starts_work: bool) -> bool;
        pub fn aq_bridge_store_run_incident_last_wake_effective_state(wake_state_tag: u8, has_execution: bool, exec_state_tag: u8, cancelled_by_person: bool) -> u8;
        pub fn aq_bridge_core_run_incident_can_deliver_v2(cond_tag: u8, deliveries: u32, seat_changed: bool, last_wake_state_tag: u8, acknowledged_by_coordinator: bool, has_last_settled: bool, last_settled_ms: u64, now_ms: u64) -> u8;
        pub fn aq_bridge_engine_run_incident_silence_is_no_progress(now_ms: u64, last_sign_ms: u64, may_be_silent_ms: u64, has_active_tool_call: bool, active_tool_since_ms: u64, tool_patience_ms: u64) -> bool;
        pub fn aq_bridge_store_run_incident_prompt_sanitize_label(raw: *const u8, raw_len: usize, max_bytes: usize, out_buf: *mut u8, out_buf_len: usize, out_len: *mut usize, out_len_len: usize) -> bool;
        pub fn aq_bridge_store_run_incident_context_flags(has_agent_name: bool, has_ticket_number: bool, has_team_run_id: bool) -> u8;
        pub fn aq_bridge_store_team_step_mail_is_superseded(letter_status_tag: u8, letter_created_ms: u64, letter_seq: u64, letter_recipient_eq_replier: bool, has_newer_reply_from_recipient: bool, newer_reply_created_ms: u64, newer_reply_seq: u64, newer_reply_heard: bool) -> bool;
        pub fn aq_bridge_store_team_step_mail_first_blocker(letter_statuses: *const u8, letter_statuses_len: usize, letter_coming: *const u8, letter_coming_len: usize, letter_superseded: *const u8, letter_superseded_len: usize, out_index: *mut usize, out_index_len: usize) -> u8;
        pub fn aq_bridge_store_team_step_mail_blocker_count(letter_statuses: *const u8, letter_statuses_len: usize, letter_coming: *const u8, letter_coming_len: usize, letter_superseded: *const u8, letter_superseded_len: usize, out_summary: *mut usize, out_summary_len: usize) -> u8;
        pub fn aq_bridge_store_ephemeral_close_batch_limit(pending_candidates: usize, requested_limit: usize) -> usize;
        pub fn aq_bridge_store_ephemeral_close_pass_budget_ms(requested_budget_ms: u64) -> u64;
        pub fn aq_bridge_engine_trigger_tick_should_yield_store(processed_in_batch: usize, batch_limit: usize, elapsed_ms: u64, lock_budget_ms: u64) -> bool;
        pub fn aq_bridge_engine_trigger_tick_next_pass_needed(fetched_count: usize, batch_limit: usize, total_passes: usize, max_passes_per_tick: usize) -> bool;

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

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToolGroup {
    Orchestration = 0,
    AgentManagement = 1,
    QuotasAndStats = 2,
    Backlog = 3,
    Ideas = 4,
    Knowledge = 5,
    Documents = 6,
    DevCommands = 7,
    Worktrees = 8,
    Teams = 9,
    Automations = 10,
    WorkspaceEdit = 11,
    Settings = 12,
    BugReports = 13,
    BugReportReview = 14,
    ErrorLog = 15,
    Browser = 16,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToolPermission {
    Inherit = 0,
    Allow = 1,
    Deny = 2,
    LockedDeny = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToolPolicyDecisionSource {
    Default = 0,
    Global = 1,
    Folder = 2,
    Project = 3,
    Role = 4,
    Agent = 5,
    Task = 6,
    Step = 7,
    SecurityCeiling = 8,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ResolvedGroupDecision {
    pub allowed: bool,
    pub permission: ToolPermission,
    pub decided_by: ToolPolicyDecisionSource,
    pub locked: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PatchTransitionVerdict {
    Ok,
    StaleExpected,
    UnlockRequiresConfirmation,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CoreToolBinding {
    AlwaysOnCore,
    Group(ToolGroup),
    Unregistered,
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

fn decode_perm(code: u8) -> ToolPermission {
    match code {
        1 => ToolPermission::Allow,
        2 => ToolPermission::Deny,
        3 => ToolPermission::LockedDeny,
        _ => ToolPermission::Inherit,
    }
}

fn decode_source(code: u8) -> ToolPolicyDecisionSource {
    match code {
        1 => ToolPolicyDecisionSource::Global,
        2 => ToolPolicyDecisionSource::Folder,
        3 => ToolPolicyDecisionSource::Project,
        4 => ToolPolicyDecisionSource::Role,
        5 => ToolPolicyDecisionSource::Agent,
        6 => ToolPolicyDecisionSource::Task,
        7 => ToolPolicyDecisionSource::Step,
        8 => ToolPolicyDecisionSource::SecurityCeiling,
        _ => ToolPolicyDecisionSource::Default,
    }
}

/// Calls the Z3+cvc5-proved S-29 default tool-group permission table in Kova.
pub fn default_tool_permission(kind: AgentKind, group: ToolGroup) -> ToolPermission {
    let code = unsafe { ffi::aq_bridge_default_tool_permission(kind as u8, group as u8) };
    match code {
        1 => ToolPermission::Allow,
        _ => ToolPermission::Deny,
    }
}

/// Calls the Z3+cvc5-proved S-29 cascade resolver (with `LockedDeny` & `SecurityCeiling` proofs).
pub fn resolve_group_cascade(
    kind: AgentKind,
    archived: bool,
    group: ToolGroup,
    layer_scopes: &[u8],
    layer_perms: &[u8],
) -> ResolvedGroupDecision {
    let packed = unsafe {
        ffi::aq_bridge_resolve_group_cascade(
            kind as u8,
            archived,
            group as u8,
            layer_scopes.as_ptr(),
            layer_scopes.len(),
            layer_perms.as_ptr(),
            layer_perms.len(),
        )
    };
    let src = decode_source((packed >> 4) as u8);
    let perm = decode_perm(((packed >> 1) & 0x7) as u8);
    let allowed = (packed & 1) != 0;
    ResolvedGroupDecision {
        allowed,
        permission: perm,
        decided_by: src,
        locked: perm == ToolPermission::LockedDeny,
    }
}

/// Calls the Z3+cvc5-proved AG-40/S-29 lock-preserving permission merge in Kova.
pub fn merge_permission_preserving_lock(
    base: ToolPermission,
    layer: ToolPermission,
) -> ToolPermission {
    let code = unsafe { ffi::aq_bridge_merge_permission(base as u8, layer as u8) };
    decode_perm(code)
}

/// Calls the Z3+cvc5-proved S-29 CAS & revision-bound unlock transition check in Kova.
pub fn check_patch_group_transition(
    cur: ToolPermission,
    exp: ToolPermission,
    next: ToolPermission,
    unlock_confirmed: bool,
    rev_matches: bool,
) -> PatchTransitionVerdict {
    let code = unsafe {
        ffi::aq_bridge_check_patch_transition(
            cur as u8,
            exp as u8,
            next as u8,
            unlock_confirmed,
            rev_matches,
        )
    };
    match code {
        0 => PatchTransitionVerdict::Ok,
        1 => PatchTransitionVerdict::StaleExpected,
        _ => PatchTransitionVerdict::UnlockRequiresConfirmation,
    }
}

/// Calls the Z3+cvc5-proved BW-3/S-29 limited-run group allowance check in Kova.
pub fn is_group_allowed_with_limits(
    archived: bool,
    has_limits: bool,
    limits_allow_edits: bool,
    group: ToolGroup,
    group_allowed: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_is_group_allowed_with_limits(
            archived,
            has_limits,
            limits_allow_edits,
            group as u8,
            group_allowed,
        )
    }
}

/// Calls the Z3+cvc5-proved policy mutation operator check in Kova.
pub fn validate_policy_mutation(actor_is_human: bool) -> bool {
    unsafe { ffi::aq_bridge_validate_policy_mutation(actor_is_human) }
}

/// Calls the Z3+cvc5-proved fail-closed MCP tool-name classifier in Kova.
pub fn core_tool_binding(tool_name: &str) -> CoreToolBinding {
    let trimmed = tool_name.trim();
    let bytes = trimmed.as_bytes();
    let code = unsafe {
        ffi::aq_bridge_core_tool_binding(
            bytes.as_ptr().cast::<c_char>(),
            bytes.len(),
            bytes.as_ptr(),
            bytes.len(),
        )
    };
    match code {
        0 => CoreToolBinding::Group(ToolGroup::Orchestration),
        1 => CoreToolBinding::Group(ToolGroup::AgentManagement),
        2 => CoreToolBinding::Group(ToolGroup::QuotasAndStats),
        3 => CoreToolBinding::Group(ToolGroup::Backlog),
        4 => CoreToolBinding::Group(ToolGroup::Ideas),
        5 => CoreToolBinding::Group(ToolGroup::Knowledge),
        6 => CoreToolBinding::Group(ToolGroup::Documents),
        7 => CoreToolBinding::Group(ToolGroup::DevCommands),
        8 => CoreToolBinding::Group(ToolGroup::Worktrees),
        9 => CoreToolBinding::Group(ToolGroup::Teams),
        10 => CoreToolBinding::Group(ToolGroup::Automations),
        11 => CoreToolBinding::Group(ToolGroup::WorkspaceEdit),
        12 => CoreToolBinding::Group(ToolGroup::Settings),
        13 => CoreToolBinding::Group(ToolGroup::BugReports),
        14 => CoreToolBinding::Group(ToolGroup::BugReportReview),
        15 => CoreToolBinding::Group(ToolGroup::ErrorLog),
        16 => CoreToolBinding::Group(ToolGroup::Browser),
        17 => CoreToolBinding::AlwaysOnCore,
        _ => CoreToolBinding::Unregistered,
    }
}

/// Calls the Z3+cvc5-proved M3 Max 4-way NEON `u32x4` dot product in Kova.
pub fn dot_u32_simd(a: &[u32], b: &[u32]) -> u64 {
    unsafe { ffi::aq_bridge_dot_u32_simd(a.as_ptr(), a.len(), b.as_ptr(), b.len()) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AdmissionVerdict {
    Allow = 0,
    Superseded = 1,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LaunchReason {
    Cold = 0,
    Update = 1,
    Crash = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QuotaWindowKind {
    Session5h = 0,
    Daily = 1,
    Weekly7d = 2,
    Monthly = 3,
}

/// Calls the Z3+cvc5-proved fail-closed automatic trigger launch admission gate in Kova.
#[allow(clippy::too_many_arguments)]
pub fn admit_automatic_trigger_launch(
    deleted: bool,
    enabled: bool,
    self_disarmed: bool,
    rev_matches: bool,
    source_rev_matches: bool,
    project_archived: bool,
    project_paused: bool,
    occasion_pre_resume: bool,
    has_active_run: bool,
) -> AdmissionVerdict {
    let ok = unsafe {
        ffi::aq_bridge_admit_automatic_trigger_launch(
            deleted,
            enabled,
            self_disarmed,
            rev_matches,
            source_rev_matches,
            project_archived,
            project_paused,
            occasion_pre_resume,
            has_active_run,
        )
    };
    if ok {
        AdmissionVerdict::Allow
    } else {
        AdmissionVerdict::Superseded
    }
}

/// Calls the Z3+cvc5-proved engine launch reason classifier in Kova.
pub fn launch_reason(
    has_previous: bool,
    prev_version: Option<&str>,
    stopped_cleanly: bool,
    current_version: &str,
) -> LaunchReason {
    let pv = prev_version.unwrap_or("");
    let code = unsafe {
        ffi::aq_bridge_launch_reason(
            has_previous,
            prev_version.is_some(),
            pv.as_ptr().cast::<c_char>(),
            pv.len(),
            stopped_cleanly,
            current_version.as_ptr().cast::<c_char>(),
            current_version.len(),
        )
    };
    match code {
        1 => LaunchReason::Update,
        2 => LaunchReason::Crash,
        _ => LaunchReason::Cold,
    }
}

/// Calls the Z3+cvc5-proved US-101 silent context-compaction detector across caller-provided slices.
pub fn mark_falls_slices(
    used_flags: &[u8],
    used_vals: &[u64],
    comp_flags: &[u8],
    out_fell_flags: &mut [u8],
    out_fell_vals: &mut [u64],
) {
    unsafe {
        ffi::aq_bridge_mark_falls(
            used_flags.as_ptr(),
            used_flags.len(),
            used_vals.as_ptr(),
            used_vals.len(),
            comp_flags.as_ptr(),
            comp_flags.len(),
            out_fell_flags.as_mut_ptr(),
            out_fell_flags.len(),
            out_fell_vals.as_mut_ptr(),
            out_fell_vals.len(),
        );
    }
}

/// Calls the Z3+cvc5-proved `QuotaWindowKind::from_minutes` classifier in Kova.
pub fn quota_window_kind_from_minutes(minutes: u64) -> QuotaWindowKind {
    match unsafe { ffi::aq_bridge_quota_window_kind_from_minutes(minutes) } {
        1 => QuotaWindowKind::Daily,
        2 => QuotaWindowKind::Weekly7d,
        3 => QuotaWindowKind::Monthly,
        _ => QuotaWindowKind::Session5h,
    }
}

/// Calls the Z3+cvc5-proved `QuotaWindowKind::duration_ms` lookup in Kova.
pub fn quota_window_kind_duration_ms(kind: QuotaWindowKind) -> u64 {
    unsafe { ffi::aq_bridge_quota_window_kind_duration_ms(kind as u8) }
}

/// Calls the Z3+cvc5-proved exponential + retry-after backoff calculation in Kova.
pub fn compute_backoff_ms(strikes: u32, retry_after_ms: Option<u64>) -> u64 {
    unsafe {
        ffi::aq_bridge_compute_backoff_ms(
            strikes,
            retry_after_ms.is_some(),
            retry_after_ms.unwrap_or(0),
        )
    }
}

/// Calls the Z3+cvc5-proved `QuotaPoll::next_ms` scheduler in Kova.
pub fn quota_poll_next_ms(
    asked_at_ms: u64,
    retry_at_ms: u64,
    is_local_cli: bool,
    reset: Option<u64>,
    requested: bool,
    manual: bool,
) -> u64 {
    unsafe {
        ffi::aq_bridge_quota_poll_next_ms(
            asked_at_ms,
            retry_at_ms,
            is_local_cli,
            reset.is_some(),
            reset.unwrap_or(0),
            requested,
            manual,
        )
    }
}

/// Calls the Z3+cvc5-proved zero-allocation exact JSON decimal canonicalizer in Kova using a
/// stack `[u8; 280]` buffer (zero intermediate heap allocations).
pub fn canonicalize_decimal_lexeme(raw: &str) -> Result<String, String> {
    let mut out = [0u8; 280];
    let rc = unsafe {
        ffi::aq_bridge_canonicalize_decimal_lexeme(
            raw.as_ptr(),
            raw.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    if rc > 0 {
        let len = rc as usize;
        // Kova writes strictly ASCII digits, '-', '.', and 'e'.
        let s = std::str::from_utf8(&out[..len])
            .map_err(|_| format!("invalid canonical UTF-8 for '{raw}'"))?;
        return Ok(s.to_string());
    }
    match rc {
        -1 => Err("numeric token length out of bounds".to_string()),
        -2 => Err(format!("malformed numeric token '{raw}'")),
        -3 => Err(format!("malformed fractional digits in '{raw}'")),
        -4 => Err(format!("malformed integer digits in '{raw}'")),
        -5 => Err(format!("leading zero in numeric token '{raw}'")),
        -6 => Err(format!("empty exponent in '{raw}'")),
        -7 => Err(format!("exponent out of range in '{raw}'")),
        -8 => Err(format!("exponent magnitude exceeds limit in '{raw}'")),
        -9 => Err(format!("normalized exponent out of bounds in '{raw}'")),
        _ => Err(format!("canonicalization buffer error for '{raw}'")),
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CivilDate {
    pub year: i64,
    pub month: u32,
    pub day: u32,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FolderNeedKind {
    Any = 0,
    Project = 1,
    Ticket = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WorkApartReason {
    Fits = 0,
    Limits = 1,
    CleanSheet = 2,
    AnotherFolder = 3,
    AnotherProvider = 4,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LibraryTextKind {
    Name = 0,
    Description = 1,
    NoteTitle = 2,
    Body = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ArrangeRefusal {
    Allowed = 0,
    CoordinatorAboveList = 1,
    AssistantNoProject = 2,
    InTeamRun = 3,
}

/// Calls the Z3+cvc5-proved Howard Hinnant `civil_from_days` in Kova.
pub fn civil_from_days(days: i64) -> Option<CivilDate> {
    let mut y = [0i64; 1];
    let mut md = [0u32; 2];
    let ok = unsafe { ffi::aq_bridge_civil_from_days(days, y.as_mut_ptr(), 1, md.as_mut_ptr(), 2) };
    ok.then_some(CivilDate {
        year: y[0],
        month: md[0],
        day: md[1],
    })
}

/// Calls the Z3+cvc5-proved Howard Hinnant `days_from_civil` in Kova.
pub fn days_from_civil(date: CivilDate) -> Option<i64> {
    let mut d = [0i64; 1];
    let ok = unsafe {
        ffi::aq_bridge_days_from_civil(date.year, date.month, date.day, d.as_mut_ptr(), 1)
    };
    ok.then_some(d[0])
}

/// Calls the Z3+cvc5-proved `days_in_month` in Kova.
pub fn days_in_month(year: i64, month: u32) -> u32 {
    unsafe { ffi::aq_bridge_days_in_month(year, month) }
}

/// Calls the Z3+cvc5-proved overflow-free `weekday_from_days` in Kova (`0` = Sunday .. `6` = Saturday).
pub fn weekday_from_days(days: i64) -> u8 {
    unsafe { ffi::aq_bridge_weekday_from_days(days) }
}

/// Calls the Z3+cvc5-proved zero-allocation `YYYY-MM-DD` parser in Kova.
pub fn parse_civil_date(text: &str) -> Option<CivilDate> {
    let trimmed = text.trim().as_bytes();
    let mut y = [0i64; 1];
    let mut md = [0u32; 2];
    let ok = unsafe {
        ffi::aq_bridge_parse_civil_date_trimmed(
            trimmed.as_ptr(),
            trimmed.len(),
            y.as_mut_ptr(),
            1,
            md.as_mut_ptr(),
            2,
        )
    };
    ok.then_some(CivilDate {
        year: y[0],
        month: md[0],
        day: md[1],
    })
}

fn decode_work_apart(code: u8) -> WorkApartReason {
    match code {
        0 => WorkApartReason::Fits,
        1 => WorkApartReason::Limits,
        2 => WorkApartReason::CleanSheet,
        3 => WorkApartReason::AnotherFolder,
        _ => WorkApartReason::AnotherProvider,
    }
}

/// Calls the Z3+cvc5-proved `WorkNeeds::what_differs` placement check in Kova.
#[allow(clippy::too_many_arguments)]
pub fn work_what_differs(
    needs_workspace: Option<&str>,
    needs_folder: FolderNeedKind,
    needs_folder_ticket: &str,
    needs_has_limits: bool,
    limits_match: bool,
    needs_provider: Option<&str>,
    talk_workspace: Option<&str>,
    talk_folder_of: Option<&str>,
    talk_provider: Option<&str>,
) -> WorkApartReason {
    let nws = needs_workspace.unwrap_or("");
    let np = needs_provider.unwrap_or("");
    let tws = talk_workspace.unwrap_or("");
    let tf = talk_folder_of.unwrap_or("");
    let tp = talk_provider.unwrap_or("");
    let code = unsafe {
        ffi::aq_bridge_work_what_differs(
            needs_workspace.is_some(),
            nws.as_ptr().cast::<c_char>(),
            nws.len(),
            needs_folder as u8,
            needs_folder_ticket.as_ptr().cast::<c_char>(),
            needs_folder_ticket.len(),
            needs_has_limits,
            limits_match,
            needs_provider.is_some(),
            np.as_ptr().cast::<c_char>(),
            np.len(),
            talk_workspace.is_some(),
            tws.as_ptr().cast::<c_char>(),
            tws.len(),
            talk_folder_of.is_some(),
            tf.as_ptr().cast::<c_char>(),
            tf.len(),
            talk_provider.is_some(),
            tp.as_ptr().cast::<c_char>(),
            tp.len(),
        )
    };
    decode_work_apart(code)
}

/// Calls the Z3+cvc5-proved `WorkNeeds::why_apart` conversation isolation check in Kova.
#[allow(clippy::too_many_arguments)]
pub fn work_why_apart(
    needs_workspace: Option<&str>,
    needs_folder: FolderNeedKind,
    needs_folder_ticket: &str,
    needs_has_limits: bool,
    limits_match: bool,
    needs_provider: Option<&str>,
    needs_is_fresh: bool,
    talk_workspace: Option<&str>,
    talk_folder_of: Option<&str>,
    talk_provider: Option<&str>,
) -> WorkApartReason {
    let nws = needs_workspace.unwrap_or("");
    let np = needs_provider.unwrap_or("");
    let tws = talk_workspace.unwrap_or("");
    let tf = talk_folder_of.unwrap_or("");
    let tp = talk_provider.unwrap_or("");
    let code = unsafe {
        ffi::aq_bridge_work_why_apart(
            needs_workspace.is_some(),
            nws.as_ptr().cast::<c_char>(),
            nws.len(),
            needs_folder as u8,
            needs_folder_ticket.as_ptr().cast::<c_char>(),
            needs_folder_ticket.len(),
            needs_has_limits,
            limits_match,
            needs_provider.is_some(),
            np.as_ptr().cast::<c_char>(),
            np.len(),
            needs_is_fresh,
            talk_workspace.is_some(),
            tws.as_ptr().cast::<c_char>(),
            tws.len(),
            talk_folder_of.is_some(),
            tf.as_ptr().cast::<c_char>(),
            tf.len(),
            talk_provider.is_some(),
            tp.as_ptr().cast::<c_char>(),
            tp.len(),
        )
    };
    decode_work_apart(code)
}

/// Calls the Z3+cvc5-proved zero-allocation `LB-10` text-limit check in Kova.
/// Returns `Ok(())` when permitted or `Err(char_count)` when exceeding the limit.
pub fn library_text_check(
    kind: LibraryTextKind,
    text: &str,
    previous: Option<&str>,
) -> Result<(), usize> {
    let tb = text.as_bytes();
    let pb = previous.unwrap_or("").as_bytes();
    let mut cnt = [0usize; 1];
    let rc = unsafe {
        ffi::aq_bridge_library_text_check(
            kind as u8,
            tb.as_ptr(),
            tb.len(),
            previous.is_some(),
            pb.as_ptr(),
            pb.len(),
            cnt.as_mut_ptr(),
            1,
        )
    };
    if rc == 0 {
        Ok(())
    } else {
        Err(cnt[0])
    }
}

/// Calls the Z3+cvc5-proved `refuse_arranging` classifier in Kova.
pub fn refuse_arranging_agent(kind: AgentKind, in_team_run: bool) -> ArrangeRefusal {
    match unsafe { ffi::aq_bridge_refuse_arranging_agent(kind as u8, in_team_run) } {
        0 => ArrangeRefusal::Allowed,
        1 => ArrangeRefusal::CoordinatorAboveList,
        2 => ArrangeRefusal::AssistantNoProject,
        _ => ArrangeRefusal::InTeamRun,
    }
}

/// Calls the Z3+cvc5-proved zero-allocation PV-3 ASCII model-name validator in Kova.
pub fn is_model_name_ascii(name: &str) -> bool {
    let b = name.as_bytes();
    unsafe { ffi::aq_bridge_is_model_name_ascii(b.as_ptr(), b.len()) }
}

/// Calls the Z3+cvc5-proved zero-allocation PV-5 ASCII no-such-model matcher in Kova.
pub fn says_no_such_model_ascii(words: &str) -> bool {
    let b = words.as_bytes();
    unsafe { ffi::aq_bridge_says_no_such_model_ascii(b.as_ptr(), b.len()) }
}

/// Calls the Z3+cvc5-proved zero-allocation PV-5 ASCII model-error classifier in Kova.
pub fn is_about_model_ascii(words: &str) -> bool {
    let b = words.as_bytes();
    unsafe { ffi::aq_bridge_is_about_model_ascii(b.as_ptr(), b.len()) }
}

/// Calls the Z3+cvc5-proved T-20 command/skill prefix check in Kova.
pub fn starts_a_command(prompt: &str) -> bool {
    let b = prompt.as_bytes();
    unsafe { ffi::aq_bridge_starts_a_command(b.as_ptr(), b.len()) }
}

/// Calls the Z3+cvc5-proved zero-allocation T-20/E-1 ASCII program-command classifier in Kova.
pub fn is_program_command_ascii(text: &str) -> bool {
    let b = text.as_bytes();
    unsafe { ffi::aq_bridge_is_program_command_ascii(b.as_ptr(), b.len()) }
}

/// Calls the Z3+cvc5-proved zero-allocation E-1 ASCII must-stand-first classifier in Kova.
pub fn must_stand_first_ascii(prompt: &str) -> bool {
    let b = prompt.as_bytes();
    unsafe { ffi::aq_bridge_must_stand_first_ascii(b.as_ptr(), b.len()) }
}

fn decode_valid_json_key(raw: &[u8], start: usize, end_excl: usize) -> String {
    let inner = &raw[start + 1..end_excl - 1];
    if !inner.contains(&b'\\') {
        return std::str::from_utf8(inner).unwrap_or("").to_string();
    }
    let mut out = String::with_capacity(inner.len());
    let mut i = start + 1;
    let body_end = end_excl - 1;
    while i < body_end {
        if raw[i] != b'\\' {
            // Consume the entire contiguous unescaped UTF-8 slice in one O(len) pass.
            let seg_len = raw[i..body_end]
                .iter()
                .position(|&c| c == b'\\')
                .unwrap_or(body_end - i);
            let seg = &raw[i..i + seg_len];
            if let Ok(s) = std::str::from_utf8(seg) {
                out.push_str(s);
            } else {
                out.push_str(&String::from_utf8_lossy(seg));
            }
            i += seg_len;
            continue;
        }
        let esc = raw[i + 1];
        match esc {
            b'"' => {
                out.push('"');
                i += 2;
            }
            b'\\' => {
                out.push('\\');
                i += 2;
            }
            b'/' => {
                out.push('/');
                i += 2;
            }
            b'b' => {
                out.push('\u{0008}');
                i += 2;
            }
            b'f' => {
                out.push('\u{000C}');
                i += 2;
            }
            b'n' => {
                out.push('\n');
                i += 2;
            }
            b'r' => {
                out.push('\r');
                i += 2;
            }
            b't' => {
                out.push('\t');
                i += 2;
            }
            _ => {
                let u1 = unsafe { ffi::aq_bridge_json_parse_hex4(raw.as_ptr(), raw.len(), i + 2) }
                    as u32;
                i += 6;
                if (0xD800..=0xDBFF).contains(&u1) {
                    let u2 =
                        unsafe { ffi::aq_bridge_json_parse_hex4(raw.as_ptr(), raw.len(), i + 2) }
                            as u32;
                    i += 6;
                    let cp = 0x10000 + ((u1 - 0xD800) << 10) + (u2 - 0xDC00);
                    if let Some(ch) = char::from_u32(cp) {
                        out.push(ch);
                    }
                } else if let Some(ch) = char::from_u32(u1) {
                    out.push(ch);
                }
            }
        }
    }
    out
}

/// Scans an RFC 8259 JSON string at `raw[start]` with strict RFC 3629 UTF-8 validation.
/// Returns `Some(next_index_after_closing_quote)` on valid string, or `None` on invalid JSON/UTF-8.
pub fn json_scan_string_end(raw: &[u8], start: usize) -> Option<usize> {
    let mut next_buf = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_json_scan_string_end(
            raw.as_ptr(),
            raw.len(),
            start,
            next_buf.as_mut_ptr(),
            1,
        )
    };
    ok.then_some(next_buf[0])
}

/// Strict RFC 8259 duplicate-JSON-key rejection driven by Z3+cvc5-proved Kova `json_guard`
/// byte-slice scanners (zero `serde_json` dependency, iterative depth cap `<= 128`).
pub fn reject_duplicate_json_keys(raw: &str) -> Result<(), String> {
    use std::collections::BTreeSet;
    const MAX_DEPTH: usize = 128;

    let bytes = raw.as_bytes();
    let n = bytes.len();
    let mut pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, 0) };
    if pos >= n {
        return Err("EOF while parsing JSON value".to_string());
    }

    let mut stack: Vec<u8> = Vec::new();
    let mut obj_keys: Vec<BTreeSet<String>> = Vec::new();
    let mut state: u8 = 0;
    let mut next_buf = [0usize; 1];

    loop {
        pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, pos) };
        if state == 0 {
            if pos >= n {
                return Err("EOF while parsing JSON value".to_string());
            }
            match bytes[pos] {
                b'{' => {
                    if stack.len() >= MAX_DEPTH {
                        return Err("JSON recursion limit exceeded".to_string());
                    }
                    pos += 1;
                    pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, pos) };
                    if pos < n && bytes[pos] == b'}' {
                        pos += 1;
                        state = 1;
                    } else {
                        stack.push(2);
                        let mut ks = BTreeSet::new();
                        let ok = unsafe {
                            ffi::aq_bridge_json_scan_string_end(
                                bytes.as_ptr(),
                                n,
                                pos,
                                next_buf.as_mut_ptr(),
                                1,
                            )
                        };
                        if !ok {
                            return Err("expected JSON object key string".to_string());
                        }
                        let end_excl = next_buf[0];
                        ks.insert(decode_valid_json_key(bytes, pos, end_excl));
                        obj_keys.push(ks);
                        pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, end_excl) };
                        if pos >= n || bytes[pos] != b':' {
                            return Err("expected ':' after JSON object key".to_string());
                        }
                        pos += 1;
                        state = 0;
                    }
                }
                b'[' => {
                    if stack.len() >= MAX_DEPTH {
                        return Err("JSON recursion limit exceeded".to_string());
                    }
                    pos += 1;
                    pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, pos) };
                    if pos < n && bytes[pos] == b']' {
                        pos += 1;
                        state = 1;
                    } else {
                        stack.push(1);
                        state = 0;
                    }
                }
                b'"' => {
                    let ok = unsafe {
                        ffi::aq_bridge_json_scan_string_end(
                            bytes.as_ptr(),
                            n,
                            pos,
                            next_buf.as_mut_ptr(),
                            1,
                        )
                    };
                    if !ok {
                        return Err("invalid JSON string".to_string());
                    }
                    pos = next_buf[0];
                    state = 1;
                }
                b'-' | b'0'..=b'9' => {
                    let ok = unsafe {
                        ffi::aq_bridge_json_scan_number_end(
                            bytes.as_ptr(),
                            n,
                            pos,
                            next_buf.as_mut_ptr(),
                            1,
                        )
                    };
                    if !ok {
                        return Err("invalid JSON number".to_string());
                    }
                    pos = next_buf[0];
                    state = 1;
                }
                b't' | b'f' | b'n' => {
                    let ok = unsafe {
                        ffi::aq_bridge_json_scan_literal_end(
                            bytes.as_ptr(),
                            n,
                            pos,
                            next_buf.as_mut_ptr(),
                            1,
                        )
                    };
                    if !ok {
                        return Err("invalid JSON literal".to_string());
                    }
                    pos = next_buf[0];
                    state = 1;
                }
                _ => return Err("unexpected JSON token".to_string()),
            }
        } else {
            let Some(&top_kind) = stack.last() else {
                if pos != n {
                    return Err("trailing characters after JSON value".to_string());
                }
                return Ok(());
            };
            if pos >= n {
                return Err("EOF while parsing JSON container".to_string());
            }
            if top_kind == 1 {
                match bytes[pos] {
                    b',' => {
                        pos += 1;
                        state = 0;
                    }
                    b']' => {
                        pos += 1;
                        stack.pop();
                        state = 1;
                    }
                    _ => return Err("expected ',' or ']' in JSON array".to_string()),
                }
            } else {
                match bytes[pos] {
                    b',' => {
                        pos += 1;
                        pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, pos) };
                        let ok = unsafe {
                            ffi::aq_bridge_json_scan_string_end(
                                bytes.as_ptr(),
                                n,
                                pos,
                                next_buf.as_mut_ptr(),
                                1,
                            )
                        };
                        if !ok {
                            return Err("expected JSON object key string".to_string());
                        }
                        let end_excl = next_buf[0];
                        let key = decode_valid_json_key(bytes, pos, end_excl);
                        let ks = obj_keys.last_mut().expect("object key set");
                        if !ks.insert(key.clone()) {
                            return Err(format!("duplicate JSON key '{key}'"));
                        }
                        pos = unsafe { ffi::aq_bridge_json_skip_ws(bytes.as_ptr(), n, end_excl) };
                        if pos >= n || bytes[pos] != b':' {
                            return Err("expected ':' after JSON object key".to_string());
                        }
                        pos += 1;
                        state = 0;
                    }
                    b'}' => {
                        pos += 1;
                        stack.pop();
                        obj_keys.pop();
                        state = 1;
                    }
                    _ => return Err("expected ',' or '}' in JSON object".to_string()),
                }
            }
        }
    }
}

/// Outcome of `http_wire::check_engine_middleware`.
#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MiddlewareVerdict {
    Allow = 0,
    InvalidHost = 1,
    ForbiddenOrigin = 2,
    CrossSiteRejected = 3,
    MissingCsrf = 4,
}

/// Classification of one stripped SSE wire line (`http_wire::classify_sse_line`).
#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SseLineKind {
    EmptyDispatch = 0,
    Comment = 1,
    Data = 2,
    Event = 3,
    Id = 4,
    Retry = 5,
    Unknown = 6,
}

/// Canonical `ScopeKind` wire tags matching `aq_core/canonical_tags.kova` and
/// `crates/core/src/scopes.rs::ScopeKind`.
#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingScopeKind {
    Global = 0,
    Folder = 1,
    Project = 2,
    Role = 3,
    Agent = 4,
    Task = 5,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HoldDecision {
    NoneRoleOrTask = 0,
    NoneOnlyAssistantOrCoord = 1,
    NoneNotOwn = 2,
    Leads = 3,
    LedByIt = 4,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ChangedByTag {
    OnlyPerson = 0,
    Card = 1,
    Tool = 2,
    Words = 3,
    WordsToHoldBack = 4,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingRefusal {
    Allow = 0,
    NoHold = 1,
    OnlyPerson = 2,
    ToolOnly = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EpicStartCheck {
    Ok = 0,
    MustBeFuture = 1,
    TooFarAhead = 2,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct DayActivityState {
    pub agent_work_ms: u64,
    pub busy_ms: u64,
    pub first_start_ms: Option<u64>,
    pub last_end_ms: u64,
}

/// W-1 JS-safe base-10 integer check (`|v| <= 2^53 - 1`, rejects `"-0"`, `.`, `e`, `E`).
pub fn is_js_safe_integer(raw: &str) -> bool {
    let b = raw.as_bytes();
    unsafe { ffi::aq_bridge_is_js_safe_integer(b.as_ptr(), b.len()) }
}

/// Zero-allocation exact bound-port `Host` check (`http_wire::is_allowed_host_for_port`).
pub fn http_is_allowed_host_for_port(host: &str, bound_port: u16) -> bool {
    let b = host.as_bytes();
    unsafe { ffi::aq_bridge_http_is_allowed_host_for_port(b.as_ptr(), b.len(), bound_port) }
}

/// Zero-allocation exact bound-port `Origin` check (`http_wire::is_allowed_origin_for_port`).
pub fn http_is_allowed_origin_for_port(origin: &str, bound_port: u16) -> bool {
    let b = origin.as_bytes();
    unsafe { ffi::aq_bridge_http_is_allowed_origin_for_port(b.as_ptr(), b.len(), bound_port) }
}

/// Inputs to the zero-allocation Host/Origin/CSRF middleware check.
#[derive(Debug, Clone, Copy)]
pub struct EngineMiddlewareRequest<'a> {
    pub host: Option<&'a str>,
    pub bound_port: u16,
    pub origin: Option<&'a str>,
    pub is_mutating: bool,
    pub is_post: bool,
    pub path: &'a str,
    pub sec_fetch_site: Option<&'a str>,
    pub has_xrw_aq: bool,
    pub has_auth: bool,
    pub has_engine_token: bool,
}

/// Zero-allocation Host/Origin/CSRF middleware decision (`http_wire::check_engine_middleware`).
pub fn http_check_engine_middleware(req: EngineMiddlewareRequest<'_>) -> MiddlewareVerdict {
    let (has_host, host_b) = match req.host {
        Some(h) => (true, h.as_bytes()),
        None => (false, &[][..]),
    };
    let (has_origin, origin_b) = match req.origin {
        Some(o) => (true, o.as_bytes()),
        None => (false, &[][..]),
    };
    let path_b = req.path.as_bytes();
    let (has_sfs, sfs_b) = match req.sec_fetch_site {
        Some(s) => (true, s.as_bytes()),
        None => (false, &[][..]),
    };
    let tag = unsafe {
        ffi::aq_bridge_http_check_engine_middleware(
            has_host,
            host_b.as_ptr(),
            host_b.len(),
            req.bound_port,
            has_origin,
            origin_b.as_ptr(),
            origin_b.len(),
            req.is_mutating,
            req.is_post,
            path_b.as_ptr(),
            path_b.len(),
            has_sfs,
            sfs_b.as_ptr(),
            sfs_b.len(),
            req.has_xrw_aq,
            req.has_auth,
            req.has_engine_token,
        )
    };
    match tag {
        0 => MiddlewareVerdict::Allow,
        1 => MiddlewareVerdict::InvalidHost,
        2 => MiddlewareVerdict::ForbiddenOrigin,
        3 => MiddlewareVerdict::CrossSiteRejected,
        _ => MiddlewareVerdict::MissingCsrf,
    }
}

/// Finds the byte offset immediately after `\r\n\r\n` (capped at `16 KiB`).
pub fn http_find_head_end(buf: &[u8]) -> Option<usize> {
    let mut out = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_http_find_head_end(buf.as_ptr(), buf.len(), out.as_mut_ptr(), out.len())
    };
    ok.then_some(out[0])
}

/// Classifies one stripped SSE wire line (`http_wire::classify_sse_line`).
pub fn http_classify_sse_line(line: &[u8]) -> SseLineKind {
    match unsafe { ffi::aq_bridge_http_classify_sse_line(line.as_ptr(), line.len()) } {
        0 => SseLineKind::EmptyDispatch,
        1 => SseLineKind::Comment,
        2 => SseLineKind::Data,
        3 => SseLineKind::Event,
        4 => SseLineKind::Id,
        5 => SseLineKind::Retry,
        _ => SseLineKind::Unknown,
    }
}

/// S-32..S-36 `Hold::at` authorization decision.
pub fn setting_hold_at(kind: AgentKind, scope: SettingScopeKind) -> HoldDecision {
    match unsafe { ffi::aq_bridge_setting_hold_at(kind as u8, scope as u8) } {
        0 => HoldDecision::NoneRoleOrTask,
        1 => HoldDecision::NoneOnlyAssistantOrCoord,
        2 => HoldDecision::NoneNotOwn,
        3 => HoldDecision::Leads,
        4 => HoldDecision::LedByIt,
        _ => HoldDecision::NoneOnlyAssistantOrCoord,
    }
}

/// S-34..S-35 `refuse_setting` verdict.
pub fn refuse_setting_verdict(hold_is_none: bool, changed_by: ChangedByTag) -> SettingRefusal {
    match unsafe { ffi::aq_bridge_refuse_setting_verdict(hold_is_none, changed_by as u8) } {
        0 => SettingRefusal::Allow,
        1 => SettingRefusal::NoHold,
        2 => SettingRefusal::OnlyPerson,
        _ => SettingRefusal::ToolOnly,
    }
}

/// S-36..S-39 `needs_a_card` decision.
pub fn needs_a_card_decision(
    changed_by: ChangedByTag,
    hold_is_led_by_it: bool,
    steers: bool,
    brake_loosened: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_needs_a_card_decision(
            changed_by as u8,
            hold_is_led_by_it,
            steers,
            brake_loosened,
        ) == 1
    }
}

/// EP-1 `epics::terms::at_once`.
pub fn epic_at_once(wish: Option<u32>) -> u32 {
    unsafe { ffi::aq_bridge_epic_at_once(wish.is_some(), wish.unwrap_or(0)) }
}

/// EP-15 `epics::terms::check_start`.
pub fn epic_check_start(starts_at_ms: u64, now_ms: u64) -> EpicStartCheck {
    match unsafe { ffi::aq_bridge_epic_check_start(starts_at_ms, now_ms) } {
        0 => EpicStartCheck::Ok,
        1 => EpicStartCheck::MustBeFuture,
        _ => EpicStartCheck::TooFarAhead,
    }
}

/// `session_choice::specified` ASCII check.
pub fn is_specified_ascii(raw: &str) -> bool {
    let b = raw.as_bytes();
    unsafe { ffi::aq_bridge_is_specified_ascii(b.as_ptr(), b.len()) }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReasoningEffortVerdict {
    NotSpecified,
    Valid(&'static str),
    Invalid,
}

/// `session_choice::validate_reasoning_effort` ASCII classifier.
pub fn validate_reasoning_effort_ascii(raw: &str) -> ReasoningEffortVerdict {
    let b = raw.as_bytes();
    match unsafe { ffi::aq_bridge_validate_reasoning_effort_ascii(b.as_ptr(), b.len()) } {
        0 => ReasoningEffortVerdict::NotSpecified,
        1 => ReasoningEffortVerdict::Valid("none"),
        2 => ReasoningEffortVerdict::Valid("minimal"),
        3 => ReasoningEffortVerdict::Valid("low"),
        4 => ReasoningEffortVerdict::Valid("medium"),
        5 => ReasoningEffortVerdict::Valid("high"),
        6 => ReasoningEffortVerdict::Valid("xhigh"),
        7 => ReasoningEffortVerdict::Valid("max"),
        8 => ReasoningEffortVerdict::Valid("ultra"),
        9 => ReasoningEffortVerdict::Valid("persistent"),
        _ => ReasoningEffortVerdict::Invalid,
    }
}

/// `session_choice::validate_model_choice` ASCII check.
pub fn validate_model_choice_ascii(provider: Option<&str>, model: Option<&str>) -> bool {
    let (hp, pb) = match provider {
        Some(p) => (true, p.as_bytes()),
        None => (false, &[][..]),
    };
    let (hm, mb) = match model {
        Some(m) => (true, m.as_bytes()),
        None => (false, &[][..]),
    };
    unsafe {
        ffi::aq_bridge_validate_model_choice_ascii(
            hp,
            pb.as_ptr(),
            pb.len(),
            hm,
            mb.as_ptr(),
            mb.len(),
        )
    }
}

/// US-33 `telemetry::activity::clip_turn`.
pub fn clip_turn_bounds(
    start_ms: u64,
    end_ms: Option<u64>,
    from_ms: u64,
    to_ms: u64,
) -> Option<(u64, u64)> {
    let mut pair = [0u64; 2];
    let ok = unsafe {
        ffi::aq_bridge_clip_turn_bounds(
            start_ms,
            end_ms.is_some(),
            end_ms.unwrap_or(0),
            from_ms,
            to_ms,
            pair.as_mut_ptr(),
            pair.len(),
        )
    };
    ok.then_some((pair[0], pair[1]))
}

/// US-33 `DayActivity::add`.
pub fn day_activity_add(state: DayActivityState, start_ms: u64, end_ms: u64) -> DayActivityState {
    let mut buf = [
        state.agent_work_ms,
        state.busy_ms,
        state.first_start_ms.unwrap_or(0),
        state.last_end_ms,
    ];
    let ok = unsafe {
        ffi::aq_bridge_day_activity_add(
            buf.as_mut_ptr(),
            buf.len(),
            state.first_start_ms.is_some(),
            start_ms,
            end_ms,
        )
    };
    debug_assert!(ok);
    DayActivityState {
        agent_work_ms: buf[0],
        busy_ms: buf[1],
        first_start_ms: Some(buf[2]),
        last_end_ms: buf[3],
    }
}

/// US-33 `DayActivity::idle_until`.
pub fn day_activity_idle_until(state: DayActivityState, until_ms: u64) -> u64 {
    unsafe {
        ffi::aq_bridge_day_activity_idle_until(
            state.first_start_ms.is_some(),
            state.first_start_ms.unwrap_or(0),
            state.busy_ms,
            until_ms,
        )
    }
}

/// Constant-time equality over equal-length byte slices (`http_wire::constant_time_eq`).
pub fn http_constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_http_constant_time_eq(a.as_ptr(), a.len(), b.as_ptr(), b.len()) }
}

/// Zero-copy `Authorization: Bearer <token>` extractor (`http_wire::extract_bearer_token_span`).
pub fn http_extract_bearer_token(auth_val: &str) -> Option<&str> {
    let b = auth_val.as_bytes();
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_http_extract_bearer_token_span(
            b.as_ptr(),
            b.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    if !ok {
        return None;
    }
    auth_val.get(span[0]..span[1])
}

/// Zero-copy `Cookie:` header key lookup (`http_wire::extract_cookie_value_span`).
pub fn http_extract_cookie_value<'a>(cookie_header: &'a str, name: &str) -> Option<&'a str> {
    let hb = cookie_header.as_bytes();
    let nb = name.as_bytes();
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_http_extract_cookie_value_span(
            hb.as_ptr(),
            hb.len(),
            nb.as_ptr(),
            nb.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    if !ok {
        return None;
    }
    cookie_header.get(span[0]..span[1])
}

/// Exact session expiry check (`now_ms < expires_at_ms`).
pub fn http_is_session_active(now_ms: u64, expires_at_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_http_is_session_active(now_ms, expires_at_ms) }
}

/// Exact bootstrap code expiry check (`now_ms <= expires_at_ms`).
pub fn http_is_bootstrap_active(now_ms: u64, expires_at_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_http_is_bootstrap_active(now_ms, expires_at_ms) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CwdVerdict {
    OkRoot = 0,
    OkRelative = 1,
    ErrNotRelative = 2,
    ErrTraversal = 3,
}

/// Relative CWD validation (`path_guard::validate_relative_cwd_bytes`).
pub fn path_validate_relative_cwd(cwd: &str) -> CwdVerdict {
    let b = cwd.as_bytes();
    match unsafe { ffi::aq_bridge_path_validate_relative_cwd(b.as_ptr(), b.len()) } {
        0 => CwdVerdict::OkRoot,
        1 => CwdVerdict::OkRelative,
        2 => CwdVerdict::ErrNotRelative,
        _ => CwdVerdict::ErrTraversal,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BranchVerdict {
    Ok,
    Empty,
    AtOnly,
    LeadingDash,
    EdgeSlash,
    TrailingDot,
    InvalidSeq,
    ForbiddenChar(u8),
    EmptyComponent,
    DotComponent,
    LockComponent,
}

/// Git branch name validation (`path_guard::validate_git_branch_name_bytes`).
pub fn path_validate_git_branch(branch: &str) -> BranchVerdict {
    let b = branch.as_bytes();
    let mut bad = [0u8; 1];
    match unsafe {
        ffi::aq_bridge_path_validate_git_branch(b.as_ptr(), b.len(), bad.as_mut_ptr(), bad.len())
    } {
        0 => BranchVerdict::Ok,
        1 => BranchVerdict::Empty,
        2 => BranchVerdict::AtOnly,
        3 => BranchVerdict::LeadingDash,
        4 => BranchVerdict::EdgeSlash,
        5 => BranchVerdict::TrailingDot,
        6 => BranchVerdict::InvalidSeq,
        7 => BranchVerdict::ForbiddenChar(bad[0]),
        8 => BranchVerdict::EmptyComponent,
        9 => BranchVerdict::DotComponent,
        _ => BranchVerdict::LockComponent,
    }
}

/// Reusable workspace-relative lexical safety predicate (`path_guard::is_safe_workspace_rel_path`).
pub fn path_is_safe_workspace_rel(rel: &str) -> bool {
    let b = rel.as_bytes();
    unsafe { ffi::aq_bridge_path_is_safe_workspace_rel(b.as_ptr(), b.len()) }
}

/// Trailing incomplete UTF-8 lead sequence length (`0..=3`, `text_scan::utf8_incomplete_tail_len`).
pub fn utf8_incomplete_tail_len(bs: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_utf8_incomplete_tail_len(bs.as_ptr(), bs.len()) }
}

/// Combining-diacritical accent code point check (`text_scan::is_combining_accent_cp`).
pub fn is_combining_accent_cp(cp: u32) -> bool {
    unsafe { ffi::aq_bridge_is_combining_accent_cp(cp) }
}

/// Exact Unicode 17.0 `char::is_alphanumeric()` check (`text_scan::is_unicode_alnum_cp`).
pub fn is_unicode_alnum_cp(cp: u32) -> bool {
    unsafe { ffi::aq_bridge_is_unicode_alnum_cp(cp) }
}

/// Zero-allocation ASCII lowercase fold into `out` (`text_scan::fold_ascii_lower_into`).
pub fn fold_ascii_lower_into(src: &[u8], out: &mut [u8]) -> usize {
    unsafe {
        ffi::aq_bridge_fold_ascii_lower_into(src.as_ptr(), src.len(), out.as_mut_ptr(), out.len())
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TroubleKindTag {
    Stopped = 0,
    NotStarted = 1,
    TooOften = 2,
    NotMerged = 3,
    NotReviewed = 4,
    Locked = 5,
    Aside = 6,
    Waits = 7,
    Review = 8,
    Answer = 9,
    TurnHeld = 10,
    TakenBack = 11,
    NeedsWord = 12,
    Consent = 13,
    Circle = 14,
    Limit = 15,
    SetTime = 16,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TroubleFlags {
    pub is_asked: bool,
    pub is_news: bool,
    pub is_urgent: bool,
}

/// EP-7 / EP-8 / EP-11 `TroubleKind` flags (`is_asked`, `is_news`, `is_urgent`).
pub fn trouble_kind_flags(kind: TroubleKindTag) -> TroubleFlags {
    let bits = unsafe { ffi::aq_bridge_trouble_kind_flags(kind as u8) };
    TroubleFlags {
        is_asked: (bits & 1) != 0,
        is_news: (bits & 2) != 0,
        is_urgent: (bits & 4) != 0,
    }
}

pub fn raw_trouble_kind_flags_tag(tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_trouble_kind_flags(tag) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BacklogTaskKind {
    Epic = 0,
    Task = 1,
    Subtask = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ParentAssignVerdict {
    Ok = 0,
    SelfParent = 1,
    Cycle = 2,
    EpicCannotHaveParent = 3,
    TaskOnlyUnderEpic = 4,
    SubtaskCannotUnderSubtask = 5,
}

/// Backlog task parent assignment hierarchy & cycle rules.
pub fn validate_parent_assignment(
    is_self: bool,
    in_ancestors: bool,
    task_kind: BacklogTaskKind,
    parent_kind: BacklogTaskKind,
) -> ParentAssignVerdict {
    match unsafe {
        ffi::aq_bridge_validate_parent_assignment(
            is_self,
            in_ancestors,
            task_kind as u8,
            parent_kind as u8,
        )
    } {
        0 => ParentAssignVerdict::Ok,
        1 => ParentAssignVerdict::SelfParent,
        2 => ParentAssignVerdict::Cycle,
        3 => ParentAssignVerdict::EpicCannotHaveParent,
        4 => ParentAssignVerdict::TaskOnlyUnderEpic,
        _ => ParentAssignVerdict::SubtaskCannotUnderSubtask,
    }
}

pub fn raw_validate_parent_assignment_tags(task_kind_tag: u8, parent_kind_tag: u8) -> u8 {
    unsafe {
        ffi::aq_bridge_validate_parent_assignment(false, false, task_kind_tag, parent_kind_tag)
    }
}

/// Zero-copy GitHub remote origin span parser (`path_guard::parse_github_repository_span`).
pub fn parse_github_repository_span(origin: &str) -> Option<&str> {
    let b = origin.as_bytes();
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_parse_github_repository_span(
            b.as_ptr(),
            b.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    if !ok {
        return None;
    }
    origin.get(span[0]..span[1])
}

/// Zero-allocation-parse GitHub remote origin parser & lowercaser.
pub fn github_repository_lower(origin: &str) -> Option<String> {
    parse_github_repository_span(origin).map(str::to_ascii_lowercase)
}

/// Stack-buffer lowercasing entry point (`path_guard::github_repository_lower_into`).
pub fn github_repository_lower_into_buf(origin: &str, out: &mut [u8]) -> usize {
    let b = origin.as_bytes();
    unsafe {
        ffi::aq_bridge_github_repository_lower_into(
            b.as_ptr(),
            b.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MergedPrLaneTag {
    Off = 0,
    InReview = 1,
    Done = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MergeDestinationTag {
    None = 0,
    InReview = 1,
    Done = 2,
}

/// K-20..K-24 `MergedPrLane::destination`.
#[allow(clippy::too_many_arguments)]
pub fn merged_pr_destination(
    lane: MergedPrLaneTag,
    is_epic: bool,
    agent_locked: bool,
    seq_matches: bool,
    in_done_col: bool,
    in_review_col: bool,
    held: bool,
    open_steps: bool,
    has_reviewer: bool,
    would_merge_locally: bool,
) -> MergeDestinationTag {
    match unsafe {
        ffi::aq_bridge_merged_pr_destination(
            lane as u8,
            is_epic,
            agent_locked,
            seq_matches,
            in_done_col,
            in_review_col,
            held,
            open_steps,
            has_reviewer,
            would_merge_locally,
        )
    } {
        1 => MergeDestinationTag::InReview,
        2 => MergeDestinationTag::Done,
        _ => MergeDestinationTag::None,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PullStateTag {
    Draft = 0,
    Open = 1,
    Closed = 2,
    Merged = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PullReviewTag {
    None = 0,
    Approved = 1,
    ChangesRequested = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PullChecksTag {
    None = 0,
    Pending = 1,
    Passed = 2,
    Failed = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PullConflictTag {
    Unknown = 0,
    Clean = 1,
    Conflicting = 2,
}

/// `PullStatus::finished`.
pub fn pull_state_is_finished(state: PullStateTag) -> bool {
    unsafe { ffi::aq_bridge_pull_state_is_finished(state as u8) }
}

/// `PullStatus::interval_ms`.
pub fn pull_poll_interval_ms(failed: bool, checks: PullChecksTag) -> u64 {
    unsafe { ffi::aq_bridge_pull_poll_interval_ms(failed, checks as u8) }
}

/// `PullStatus::changes_from` exact bitmask (`1=merged, 2=closed, 4=approved, 8=changes_req, 16=activity, 32=passed, 64=failed, 128=conflict`).
#[allow(clippy::too_many_arguments)]
pub fn pull_changes_mask(
    now_state: PullStateTag,
    now_review: PullReviewTag,
    now_activity: u64,
    now_conflict: PullConflictTag,
    now_checks: PullChecksTag,
    old_review: PullReviewTag,
    old_activity: u64,
    old_conflict: PullConflictTag,
    old_checks: PullChecksTag,
    commit_changed: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_pull_changes_mask(
            now_state as u8,
            now_review as u8,
            now_activity,
            now_conflict as u8,
            now_checks as u8,
            old_review as u8,
            old_activity,
            old_conflict as u8,
            old_checks as u8,
            commit_changed,
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StartHorizonVerdict {
    Ok = 0,
    AlreadyPassed = 1,
    TooFarAhead = 2,
}

/// W-36..W-42 `StartTime::moment` horizon check.
pub fn later_start_check_horizon(at_ms: u64, now_ms: u64) -> StartHorizonVerdict {
    match unsafe { ffi::aq_bridge_later_start_check_horizon(at_ms, now_ms) } {
        0 => StartHorizonVerdict::Ok,
        1 => StartHorizonVerdict::AlreadyPassed,
        _ => StartHorizonVerdict::TooFarAhead,
    }
}

/// `LaterStart::is_ahead`.
pub fn later_start_is_ahead(starts_at_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_later_start_is_ahead(starts_at_ms, now_ms) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AheadUnitTag {
    Minute = 0,
    Hour = 1,
    Day = 2,
}

/// Overflow-free `later_start::ahead` rounded-up `(count, unit)`.
pub fn later_start_ahead_duration(left_ms: u64) -> (u64, AheadUnitTag) {
    let mut cnt = [0u64; 1];
    let u = unsafe { ffi::aq_bridge_later_start_ahead_duration(left_ms, cnt.as_mut_ptr(), 1) };
    let unit = match u {
        0 => AheadUnitTag::Minute,
        1 => AheadUnitTag::Hour,
        _ => AheadUnitTag::Day,
    };
    (cnt[0], unit)
}

/// `TicketTime::needs_program`.
pub fn ticket_time_needs_program(has_come: bool, has_held_by: bool, held_is_program: bool) -> bool {
    unsafe { ffi::aq_bridge_ticket_time_needs_program(has_come, has_held_by, held_is_program) }
}

/// `TicketTime::begins_at_ms`.
pub fn ticket_time_begins_at_ms(at_ms: u64, has_come: bool, has_held_by: bool) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_ticket_time_begins_at_ms(at_ms, has_come, has_held_by, out.as_mut_ptr(), 1)
    };
    ok.then_some(out[0])
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LaterStartRefusal {
    Allowed = 0,
    EpicCannotSelfStart = 1,
    NotInTodo = 2,
}

/// Rule W-36 `refuse_later_start`.
pub fn refuse_later_start(task_kind: BacklogTaskKind, is_col_todo: bool) -> LaterStartRefusal {
    match unsafe { ffi::aq_bridge_refuse_later_start(task_kind as u8, is_col_todo) } {
        0 => LaterStartRefusal::Allowed,
        1 => LaterStartRefusal::EpicCannotSelfStart,
        _ => LaterStartRefusal::NotInTodo,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StartObstacleKind {
    None = 0,
    Paused = 1,
    Locked = 2,
    WaitsFor = 3,
    NotReady = 4,
}

/// Rule W-38 `StartObstacles::first` priority.
pub fn first_start_obstacle(
    is_paused: bool,
    is_locked: bool,
    has_waits_for: bool,
    has_not_ready: bool,
) -> StartObstacleKind {
    match unsafe {
        ffi::aq_bridge_first_start_obstacle(is_paused, is_locked, has_waits_for, has_not_ready)
    } {
        1 => StartObstacleKind::Paused,
        2 => StartObstacleKind::Locked,
        3 => StartObstacleKind::WaitsFor,
        4 => StartObstacleKind::NotReady,
        _ => StartObstacleKind::None,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LiveStatusToneTag {
    Green = 1,
    Amber = 2,
    Red = 3,
    Gray = 4,
}

/// Zero-allocation ASCII `LiveStatusTone::from_str_tone`.
pub fn parse_live_status_tone_ascii(raw: &str) -> Option<LiveStatusToneTag> {
    let b = raw.as_bytes();
    match unsafe { ffi::aq_bridge_parse_live_status_tone_ascii(b.as_ptr(), b.len()) } {
        1 => Some(LiveStatusToneTag::Green),
        2 => Some(LiveStatusToneTag::Amber),
        3 => Some(LiveStatusToneTag::Red),
        4 => Some(LiveStatusToneTag::Gray),
        _ => None,
    }
}

/// Zero-allocation single-pass ASCII `normalize_live_status` using a stack `[u8; 44]` buffer.
pub fn normalize_live_status_ascii(raw: &str) -> Option<String> {
    let b = raw.as_bytes();
    let mut out = [0u8; 44];
    let n = unsafe {
        ffi::aq_bridge_normalize_live_status_ascii_into(
            b.as_ptr(),
            b.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    if n == 0 {
        return None;
    }
    std::str::from_utf8(&out[..n]).ok().map(str::to_string)
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LiveStatusTransition {
    Clear = 0,
    KeepWait = 1,
    SetWait = 2,
    KeepWork = 3,
    SetWork = 4,
}

/// `LiveStatusRecord::reported` transition decision.
pub fn decide_live_status_transition(
    has_text: bool,
    while_waiting: bool,
    same_conv: bool,
    same_as_prev_slot: bool,
) -> LiveStatusTransition {
    match unsafe {
        ffi::aq_bridge_decide_live_status_transition(
            has_text,
            while_waiting,
            same_conv,
            same_as_prev_slot,
        )
    } {
        1 => LiveStatusTransition::KeepWait,
        2 => LiveStatusTransition::SetWait,
        3 => LiveStatusTransition::KeepWork,
        4 => LiveStatusTransition::SetWork,
        _ => LiveStatusTransition::Clear,
    }
}

/// Zero-allocation `ListMemory::number_of` parser.
pub fn parse_list_version_number(version: &str, name: &str, current_version: u64) -> Option<u64> {
    let vb = version.as_bytes();
    let nb = name.as_bytes();
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_parse_list_version_number(
            vb.as_ptr(),
            vb.len(),
            nb.as_ptr(),
            nb.len(),
            current_version,
            out.as_mut_ptr(),
            1,
        )
    };
    ok.then_some(out[0])
}

/// Single-pass column key slugifier into caller buffer `out` (`text_scan::slugify_ascii_key_into`).
pub fn slugify_ascii_key_into(name: &str, max_len: usize, out: &mut [u8]) -> usize {
    let b = name.as_bytes();
    unsafe {
        ffi::aq_bridge_slugify_ascii_key_into(
            b.as_ptr(),
            b.len(),
            max_len,
            out.as_mut_ptr(),
            out.len(),
        )
    }
}

/// Plain env-file path predicate (`text_scan::is_plain_env_file_path`).
pub fn is_plain_env_file_path(path: &str) -> bool {
    let b = path.as_bytes();
    unsafe { ffi::aq_bridge_is_plain_env_file_path(b.as_ptr(), b.len()) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SetupCommandVerdict {
    Ok = 0,
    EmptyWorkspace = 1,
    ContainsNul = 2,
    TooLong = 3,
}

/// Setup command validator (`text_scan::validate_setup_command_bytes`).
pub fn validate_setup_command(ws_id: &str, cmd: &str) -> SetupCommandVerdict {
    let wb = ws_id.as_bytes();
    let cb = cmd.as_bytes();
    match unsafe {
        ffi::aq_bridge_validate_setup_command(wb.as_ptr(), wb.len(), cb.as_ptr(), cb.len())
    } {
        0 => SetupCommandVerdict::Ok,
        1 => SetupCommandVerdict::EmptyWorkspace,
        2 => SetupCommandVerdict::ContainsNul,
        _ => SetupCommandVerdict::TooLong,
    }
}

/// Zero-allocation trimmed ASCII case-insensitive equality (`text_scan::eq_trimmed_ascii_ci`).
pub fn eq_trimmed_ascii_ci(a: &str, b: &str) -> bool {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    unsafe { ffi::aq_bridge_eq_trimmed_ascii_ci(ab.as_ptr(), ab.len(), bb.as_ptr(), bb.len()) }
}

/// Zero-allocation ASCII whitespace collapser into `out` (`text_scan::normalize_ascii_ws_into`).
pub fn normalize_ascii_ws_into(raw: &str, out: &mut [u8]) -> usize {
    let b = raw.as_bytes();
    unsafe {
        ffi::aq_bridge_normalize_ascii_ws_into(b.as_ptr(), b.len(), out.as_mut_ptr(), out.len())
    }
}

/// Built-in backlog column slug check (`todo`, `in_progress`, `pending`, `in_review`, `done`).
pub fn is_builtin_column_slug(slug: &str) -> bool {
    let b = slug.as_bytes();
    unsafe { ffi::aq_bridge_is_builtin_column_slug(b.as_ptr(), b.len()) }
}

/// Valid backlog column icon check (all 28 `COLUMN_ICONS`).
pub fn is_valid_column_icon(icon: &str) -> bool {
    let b = icon.as_bytes();
    unsafe { ffi::aq_bridge_is_valid_column_icon(b.as_ptr(), b.len()) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BranchDecisionVerdict {
    OkTerminate = 0,
    OkStay = 1,
    OkLeave = 2,
    BranchSplits = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TeamNodeKindTag {
    Start = 0,
    Agent = 1,
    Await = 2,
    Group = 3,
    End = 4,
}

/// Bounded planning work-budget deduction (`dag_guard::plan_budget_consume`).
pub fn dag_plan_budget_consume(remaining: usize, units: usize) -> Option<usize> {
    let mut out = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_dag_plan_budget_consume(remaining, units, out.as_mut_ptr(), out.len())
    };
    ok.then_some(out[0])
}

/// Private-branch routing decision classifier (`dag_guard::classify_branch_decision`).
pub fn dag_classify_branch_decision(
    stay_count: usize,
    leave_count: usize,
) -> BranchDecisionVerdict {
    match unsafe { ffi::aq_bridge_dag_classify_branch_decision(stay_count, leave_count) } {
        0 => BranchDecisionVerdict::OkTerminate,
        1 => BranchDecisionVerdict::OkStay,
        2 => BranchDecisionVerdict::OkLeave,
        _ => BranchDecisionVerdict::BranchSplits,
    }
}

/// Runnable team work node kind (`Agent` or `Await`).
pub fn dag_is_work_node_kind(kind: TeamNodeKindTag) -> bool {
    unsafe { ffi::aq_bridge_dag_is_work_node_kind(kind as u8) }
}

/// Valid reopen exit target kind (`Agent`, `Await`, or `End`).
pub fn dag_is_valid_reopen_target(kind: TeamNodeKindTag) -> bool {
    unsafe { ffi::aq_bridge_dag_is_valid_reopen_target(kind as u8) }
}

/// Exit-set capacity check (`MAX_EXIT_SETS_PER_LANE = 64`).
pub fn dag_check_exit_set_limit(current_len: usize, already_contains: bool) -> bool {
    unsafe { ffi::aq_bridge_dag_check_exit_set_limit(current_len, already_contains) }
}

/// Frontier union product capacity check (`MAX_FRONTIER_UNION_PRODUCTS = 256`).
pub fn dag_check_frontier_union_limit(current_len: usize, already_contains: bool) -> bool {
    unsafe { ffi::aq_bridge_dag_check_frontier_union_limit(current_len, already_contains) }
}

/// Synthetic frontier context capacity check (`MAX_FRONTIER_CONTEXTS = 256`).
pub fn dag_check_frontier_contexts_limit(visited_len: usize) -> bool {
    unsafe { ffi::aq_bridge_dag_check_frontier_contexts_limit(visited_len) }
}

/// Zero-allocation bounded CSR BFS reachability kernel (`dag_guard::bfs_reach_csr`).
#[allow(clippy::too_many_arguments)]
pub fn dag_bfs_reach_csr(
    num_nodes: usize,
    row_ptr: &[usize],
    col_idx: &[usize],
    start: usize,
    stop_mask: &[u8],
    queue_buf: &mut [usize],
    out_visited: &mut [u8],
    out_hits: &mut [u8],
    budget: usize,
) -> i64 {
    unsafe {
        ffi::aq_bridge_dag_bfs_reach_csr(
            num_nodes,
            row_ptr.as_ptr(),
            row_ptr.len(),
            col_idx.as_ptr(),
            col_idx.len(),
            start,
            stop_mask.as_ptr(),
            stop_mask.len(),
            queue_buf.as_mut_ptr(),
            queue_buf.len(),
            out_visited.as_mut_ptr(),
            out_visited.len(),
            out_hits.as_mut_ptr(),
            out_hits.len(),
            budget,
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AgentTicketSource {
    None = 0,
    Taken = 1,
    Turn = 2,
    MadeFor = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WorkTypeChoice {
    None = 0,
    FromTicket = 1,
    FromNamed = 2,
}

/// `agent_ticket::is_reviewed_by`.
pub fn ticket_is_reviewed_by(in_review: bool, reviewer_matches_principal: bool) -> bool {
    unsafe { ffi::aq_bridge_ticket_is_reviewed_by(in_review, reviewer_matches_principal) }
}

/// `agent_ticket::is_with_another`.
pub fn ticket_is_with_another(
    in_review: bool,
    reviewer_matches_principal: bool,
    has_worker: bool,
    worker_matches_agent: bool,
    ticket_has_team_run: bool,
    team_run_matches: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_ticket_is_with_another(
            in_review,
            reviewer_matches_principal,
            has_worker,
            worker_matches_agent,
            ticket_has_team_run,
            team_run_matches,
        )
    }
}

/// `agent_ticket::ticket_of_agent` source selector.
#[allow(clippy::too_many_arguments)]
pub fn select_agent_ticket_source(
    has_unfinished_taken: bool,
    has_turn: bool,
    turn_is_running: bool,
    turn_has_ticket: bool,
    turn_with_another: bool,
    has_made_for: bool,
    made_for_with_another: bool,
) -> AgentTicketSource {
    match unsafe {
        ffi::aq_bridge_select_agent_ticket_source(
            has_unfinished_taken,
            has_turn,
            turn_is_running,
            turn_has_ticket,
            turn_with_another,
            has_made_for,
            made_for_with_another,
        )
    } {
        1 => AgentTicketSource::Taken,
        2 => AgentTicketSource::Turn,
        3 => AgentTicketSource::MadeFor,
        _ => AgentTicketSource::None,
    }
}

/// `agent_ticket::has_work_type`.
pub fn has_work_type(kind: AgentKind) -> bool {
    unsafe { ffi::aq_bridge_has_work_type(kind as u8) }
}

/// `agent_ticket::work_type_of_agent` selector.
pub fn select_work_type(kind: AgentKind, ticket_has_type: bool, has_named: bool) -> WorkTypeChoice {
    match unsafe { ffi::aq_bridge_select_work_type(kind as u8, ticket_has_type, has_named) } {
        1 => WorkTypeChoice::FromTicket,
        2 => WorkTypeChoice::FromNamed,
        _ => WorkTypeChoice::None,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SetupStateTag {
    None = 0,
    Waiting = 1,
    Running = 2,
    Ready = 3,
    Failed = 4,
    Interrupted = 5,
    AsIs = 6,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SetupStateFlags {
    pub is_going_on: bool,
    pub is_undecided: bool,
    pub is_usable: bool,
}

/// G-21 `SetupState` flags (`is_going_on`, `is_undecided`, `is_usable`).
pub fn setup_state_flags(state: SetupStateTag) -> SetupStateFlags {
    let bits = unsafe { ffi::aq_bridge_setup_state_flags(state as u8) };
    SetupStateFlags {
        is_going_on: (bits & 1) != 0,
        is_undecided: (bits & 2) != 0,
        is_usable: (bits & 4) != 0,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SetupNoteKind {
    NoNote = 0,
    MissingIgnoredFiles = 1,
    AsIsClosedEpoch = 2,
    AsIsOpenEpoch = 3,
}

/// `FolderSetup::note` kind.
pub fn setup_note_kind(state: SetupStateTag, writer_epoch_open: bool) -> SetupNoteKind {
    match unsafe { ffi::aq_bridge_setup_note_kind(state as u8, writer_epoch_open) } {
        1 => SetupNoteKind::MissingIgnoredFiles,
        2 => SetupNoteKind::AsIsClosedEpoch,
        3 => SetupNoteKind::AsIsOpenEpoch,
        _ => SetupNoteKind::NoNote,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SetupReasonKind {
    DescribeOnly = 0,
    RedactedSecrets = 1,
    IncludeLastLines = 2,
}

/// `SetupFailure::reason` classifier.
pub fn classify_setup_reason(has_nonblank_output: bool, uses_secrets: bool) -> SetupReasonKind {
    match unsafe { ffi::aq_bridge_classify_setup_reason(has_nonblank_output, uses_secrets) } {
        1 => SetupReasonKind::RedactedSecrets,
        2 => SetupReasonKind::IncludeLastLines,
        _ => SetupReasonKind::DescribeOnly,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReturnAssistantVerdict {
    Allowed = 0,
    NameTaken = 1,
    AtLimit = 2,
}

/// AG-228 `refuse_one_more`.
pub fn refuse_one_more_assistant(others: usize) -> bool {
    unsafe { ffi::aq_bridge_refuse_one_more_assistant(others) }
}

/// AG-228 `refuse_return_of_assistant`.
pub fn refuse_return_assistant(name_taken: bool, at_work_count: usize) -> ReturnAssistantVerdict {
    match unsafe { ffi::aq_bridge_refuse_return_assistant(name_taken, at_work_count) } {
        1 => ReturnAssistantVerdict::NameTaken,
        2 => ReturnAssistantVerdict::AtLimit,
        _ => ReturnAssistantVerdict::Allowed,
    }
}

/// AG-217 `AssistantStanding` comparator (`std::cmp::Ordering`).
#[allow(clippy::too_many_arguments)]
pub fn compare_assistant_standing(
    a_main: bool,
    a_answered_at_ms: Option<u64>,
    a_created_at_ms: u64,
    b_main: bool,
    b_answered_at_ms: Option<u64>,
    b_created_at_ms: u64,
) -> std::cmp::Ordering {
    match unsafe {
        ffi::aq_bridge_compare_assistant_standing(
            a_main,
            a_answered_at_ms.is_some(),
            a_answered_at_ms.unwrap_or(0),
            a_created_at_ms,
            b_main,
            b_answered_at_ms.is_some(),
            b_answered_at_ms.unwrap_or(0),
            b_created_at_ms,
        )
    } {
        x if x < 0 => std::cmp::Ordering::Less,
        x if x > 0 => std::cmp::Ordering::Greater,
        _ => std::cmp::Ordering::Equal,
    }
}

/// US-46 `QuotaDisplayPrefs.poll_interval_secs` range check (`15..=3600`).
pub fn is_valid_quota_poll_interval(secs: u64) -> bool {
    unsafe { ffi::aq_bridge_is_valid_quota_poll_interval(secs) }
}

/// US-46 `WindowPin::matches` rule.
pub fn window_pin_matches(
    pin_has_window_id: bool,
    window_id_matches: bool,
    scope_label_matches: bool,
    scope_label_count: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_window_pin_matches(
            pin_has_window_id,
            window_id_matches,
            scope_label_matches,
            scope_label_count,
        )
    }
}

/// K-1 `MAX_CUSTOM_COLUMNS = 12` board capacity check.
pub fn can_add_custom_column(custom_count: usize) -> bool {
    unsafe { ffi::aq_bridge_can_add_custom_column(custom_count) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ColumnNameVerdict {
    Ok = 0,
    Empty = 1,
    TooLong = 2,
}

/// K-2 column name length check (`1..=80` chars).
pub fn check_column_name_len(char_count: usize) -> ColumnNameVerdict {
    match unsafe { ffi::aq_bridge_check_column_name_len(char_count) } {
        1 => ColumnNameVerdict::Empty,
        2 => ColumnNameVerdict::TooLong,
        _ => ColumnNameVerdict::Ok,
    }
}

// ── ABI v11 (Batch Kova-9) safe Rust wrappers ────────────────────────────────────────────────

/// UTF-8 byte offset at UTF-16 code-unit index (`prompt_parts::byte_at`).
pub fn utf16_byte_offset(text: &str, utf16_units: usize) -> usize {
    let b = text.as_bytes();
    unsafe { ffi::aq_bridge_utf16_byte_offset(b.as_ptr(), b.len(), utf16_units) }
}

/// Counts UTF-16 code units in a UTF-8 string (`str::encode_utf16().count()`).
pub fn count_utf16_units(text: &str) -> usize {
    let b = text.as_bytes();
    unsafe { ffi::aq_bridge_count_utf16_units(b.as_ptr(), b.len()) }
}

/// `VisibilityScope::from_str_scope` tag (`Some(0..=1)` or `None`).
pub fn parse_visibility_scope_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_visibility_scope(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

/// `KnowledgeScopeKind::from_str_kind` tag (`Some(0..=1)` or `None`).
pub fn parse_knowledge_scope_kind_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_knowledge_scope_kind(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

/// `NoteScopeKind::from_str_kind` tag (`Some(0..=4)` or `None`).
pub fn parse_note_scope_kind_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_note_scope_kind(b.as_ptr(), b.len()) };
    (tag <= 4).then_some(tag)
}

/// `SkillsDelivery::from_str_delivery` tag (`Some(0..=2)` or `None`).
pub fn parse_skills_delivery_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_skills_delivery(b.as_ptr(), b.len()) };
    (tag <= 2).then_some(tag)
}

/// `MemoryMode::from_str_mode` tag (`Some(0..=4)` or `None`).
pub fn parse_memory_mode_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_memory_mode(b.as_ptr(), b.len()) };
    (tag <= 4).then_some(tag)
}

/// `AttachmentKind::from_str_kind` tag (`Some(0..=1)` or `None`).
pub fn parse_attachment_kind_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_attachment_kind(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

/// `AttachmentMode::from_str_mode` tag (`Some(0..=1)` or `None`).
pub fn parse_attachment_mode_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_attachment_mode(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

/// `PromptCategory::from_str_category` tag (`Some(0..=10)` or `None`).
pub fn parse_prompt_category_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_prompt_category(b.as_ptr(), b.len()) };
    (tag <= 10).then_some(tag)
}

/// `LessonCategory::from_str_category` tag (`Some(0..=3)` or `None`).
pub fn parse_lesson_category_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_lesson_category(b.as_ptr(), b.len()) };
    (tag <= 3).then_some(tag)
}

/// `LessonState::from_str_state` tag (`Some(0..=2)` or `None`).
pub fn parse_lesson_state_tag(s: &str) -> Option<u8> {
    let b = s.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_lesson_state(b.as_ptr(), b.len()) };
    (tag <= 2).then_some(tag)
}

/// Zero-alloc ASCII formatter for `setting_cards::provider_word`.
/// Returns `true` and writes `id.len()` ASCII bytes into `out[..id.len()]` when `id` is pure ASCII
/// and fits in `out`; otherwise returns `false` so caller uses Unicode fallback.
pub fn format_provider_word_ascii_into(id: &str, out: &mut [u8]) -> bool {
    let b = id.as_bytes();
    unsafe {
        ffi::aq_bridge_format_provider_word_ascii_into(
            b.as_ptr(),
            b.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    }
}

/// Setting-key classifier (`0..=19`).
pub fn classify_setting_key(key: &str) -> u8 {
    let b = key.as_bytes();
    unsafe { ffi::aq_bridge_classify_setting_key(b.as_ptr(), b.len()) }
}

/// `PromptPart::is_from_person` (S-9, RFC-001 §3.6.1).
pub fn prompt_part_is_from_person(
    has_channel: bool,
    has_source: bool,
    source_is_from_person: bool,
    from_is_person: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_prompt_part_is_from_person(
            has_channel,
            has_source,
            source_is_from_person,
            from_is_person,
        )
    }
}

/// `prompt_parts::is_direct_written_entry` (RFC-001 §3.6.1).
pub fn is_direct_written_entry(
    has_channel: bool,
    has_policy: bool,
    has_from_person: bool,
    from_person_val: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_is_direct_written_entry(
            has_channel,
            has_policy,
            has_from_person,
            from_person_val,
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WakePromptEntryAction {
    PersonNoNotice = 0,
    NoticeChannelOrPolicy = 1,
    NoticeSource = 2,
    CommandNoNotice = 3,
}

/// `render_wake_prompt` action selector (S-10, RFC-001 §3.6.1).
pub fn classify_wake_prompt_entry(
    source_is_from_person: bool,
    is_channel_or_policy: bool,
    is_command: bool,
) -> WakePromptEntryAction {
    match unsafe {
        ffi::aq_bridge_classify_wake_prompt_entry(
            source_is_from_person,
            is_channel_or_policy,
            is_command,
        )
    } {
        0 => WakePromptEntryAction::PersonNoNotice,
        1 => WakePromptEntryAction::NoticeChannelOrPolicy,
        3 => WakePromptEntryAction::CommandNoNotice,
        _ => WakePromptEntryAction::NoticeSource,
    }
}

/// `prompt_parts` message-file ownership predicate.
pub fn message_file_belongs_to_part(
    is_message: bool,
    file_msg_num: Option<u32>,
    part_msg_num: u32,
) -> bool {
    unsafe {
        ffi::aq_bridge_message_file_belongs_to_part(
            is_message,
            file_msg_num.is_some(),
            file_msg_num.unwrap_or(0),
            part_msg_num,
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NoteScopeKindTag {
    Global = 0,
    Folder = 1,
    Project = 2,
    Agent = 3,
    Assistant = 4,
}

/// Projects `NoteScopeKind` to canonical `ScopeKind` tag
/// (`Some(0=Global | 1=Folder | 2=Project | 4=Agent)` or `None` for `Assistant`).
pub fn note_scope_kind_to_scope_tag(kind: NoteScopeKindTag) -> Option<u8> {
    let tag = unsafe { ffi::aq_bridge_note_scope_kind_to_scope_tag(kind as u8) };
    (tag <= 5).then_some(tag)
}

/// LB-68 / AG-238 `NoteScopeKind::assistant_note_move_needs_user_words`.
pub fn assistant_note_move_needs_user_words(src: NoteScopeKindTag, dest: NoteScopeKindTag) -> bool {
    unsafe { ffi::aq_bridge_assistant_note_move_needs_user_words(src as u8, dest as u8) }
}

/// Raw adversarial helper verifying invalid `NoteScopeKind` tags fail closed (`true`).
pub fn raw_assistant_note_move_needs_user_words_tags(src_tag: u8, dest_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_assistant_note_move_needs_user_words(src_tag, dest_tag) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AcceptsKindTag {
    OnOff = 0,
    OneOf = 1,
    Number = 2,
    Limit = 3,
    Provider = 4,
    Model = 5,
    Effort = 6,
    ByProvider = 7,
    ByFolder = 8,
    Variables = 9,
    VariablesByProvider = 10,
    QuietHours = 11,
    Percents = 12,
    PercentsByLimit = 13,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct AcceptsKindFlags {
    pub is_map: bool,
    pub changes_by_entry: bool,
    pub are_variables: bool,
}

/// `setting_kinds::Accepts` predicates (`is_map`, `changes_by_entry`, `are_variables`).
pub fn accepts_kind_flags(kind: AcceptsKindTag) -> AcceptsKindFlags {
    let bits = unsafe { ffi::aq_bridge_accepts_kind_flags(kind as u8) };
    AcceptsKindFlags {
        is_map: (bits & 1) != 0,
        changes_by_entry: (bits & 2) != 0,
        are_variables: (bits & 4) != 0,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BrakeKindTag {
    Off = 0,
    On = 1,
    LowLimit = 2,
    NoCommand = 3,
}

/// S-35 `Brake::is_loosened`.
#[allow(clippy::too_many_arguments)]
pub fn brake_is_loosened(
    brake: BrakeKindTag,
    held_is_true: bool,
    held_is_false: bool,
    holds_is_true: bool,
    holds_is_false: bool,
    held_u64: Option<u64>,
    holds_u64: Option<u64>,
    any_command_changed: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_brake_is_loosened(
            brake as u8,
            held_is_true,
            held_is_false,
            holds_is_true,
            holds_is_false,
            held_u64.is_some(),
            held_u64.unwrap_or(0),
            holds_u64.is_some(),
            holds_u64.unwrap_or(0),
            any_command_changed,
        )
    }
}

/// Raw adversarial helper verifying invalid `BrakeKind` tags fail closed (`true`).
pub fn raw_brake_is_loosened_tag(brake_tag: u8) -> bool {
    unsafe {
        ffi::aq_bridge_brake_is_loosened(
            brake_tag, false, false, false, false, false, 0, false, 0, false,
        )
    }
}

/// AG-243/275 `SettingSpec::is_kept_by_agent`.
pub fn setting_is_kept_by_agent(scope_is_agent: bool, key: &str) -> bool {
    let b = key.as_bytes();
    unsafe { ffi::aq_bridge_setting_is_kept_by_agent(scope_is_agent, b.as_ptr(), b.len()) }
}

/// AG-298 `SettingSpec::changed_by` override to `agents_save`.
pub fn setting_changed_by_agents_save(scope_is_agent: bool, key: &str) -> bool {
    let b = key.as_bytes();
    unsafe { ffi::aq_bridge_setting_changed_by_agents_save(scope_is_agent, b.as_ptr(), b.len()) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingReachesKind {
    None = 0,
    WorktreeByFolder = 1,
    EveryAssistant = 2,
    GlobalTickets = 3,
    GlobalAll = 4,
    FolderTickets = 5,
    FolderAll = 6,
    ProjectTickets = 7,
    ProjectEveryAgent = 8,
    ProjectAgentsDefault = 9,
}

/// S-39 `setting_cards::reaches` kind.
pub fn setting_reaches_kind(
    is_by_folder: bool,
    page_is_assistant: bool,
    page_is_backlog: bool,
    scope_tag: u8,
    key: &str,
) -> SettingReachesKind {
    let b = key.as_bytes();
    match unsafe {
        ffi::aq_bridge_setting_reaches_kind(
            is_by_folder,
            page_is_assistant,
            page_is_backlog,
            scope_tag,
            b.as_ptr(),
            b.len(),
        )
    } {
        1 => SettingReachesKind::WorktreeByFolder,
        2 => SettingReachesKind::EveryAssistant,
        3 => SettingReachesKind::GlobalTickets,
        4 => SettingReachesKind::GlobalAll,
        5 => SettingReachesKind::FolderTickets,
        6 => SettingReachesKind::FolderAll,
        7 => SettingReachesKind::ProjectTickets,
        8 => SettingReachesKind::ProjectEveryAgent,
        9 => SettingReachesKind::ProjectAgentsDefault,
        _ => SettingReachesKind::None,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingHoldsFromKind {
    AtOnce = 0,
    NextTurn = 1,
    NextConversation = 2,
    NewTickets = 3,
    NextSetup = 4,
}

/// S-39 `setting_cards::holds_from` kind.
pub fn setting_holds_from_kind(
    key: &str,
    page_is_backlog_or_assistant: bool,
) -> SettingHoldsFromKind {
    let b = key.as_bytes();
    match unsafe {
        ffi::aq_bridge_setting_holds_from_kind(b.as_ptr(), b.len(), page_is_backlog_or_assistant)
    } {
        0 => SettingHoldsFromKind::AtOnce,
        2 => SettingHoldsFromKind::NextConversation,
        3 => SettingHoldsFromKind::NewTickets,
        4 => SettingHoldsFromKind::NextSetup,
        _ => SettingHoldsFromKind::NextTurn,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingRiskKind {
    None = 0,
    Provider = 1,
    DefaultModels = 2,
    DefaultEfforts = 3,
    MemoryEnabledOn = 4,
    MemoryEnabledOff = 5,
    AskUserEnabledOn = 6,
    AskUserEnabledOff = 7,
    SkillsDelivery = 8,
    AssistantTasks = 9,
    ChainedTurnsLimit = 10,
    AutoLaunchLimit = 11,
    ResumeAfterUnblock = 12,
    AutoCleanupWorktrees = 13,
    NewTicketsAutoMerge = 14,
    WorktreeSetupCommands = 15,
}

/// S-39 `setting_cards::risk` kind.
pub fn setting_risk_kind(key: &str, holds_is_true: bool) -> SettingRiskKind {
    let b = key.as_bytes();
    match unsafe { ffi::aq_bridge_setting_risk_kind(b.as_ptr(), b.len(), holds_is_true) } {
        1 => SettingRiskKind::Provider,
        2 => SettingRiskKind::DefaultModels,
        3 => SettingRiskKind::DefaultEfforts,
        4 => SettingRiskKind::MemoryEnabledOn,
        5 => SettingRiskKind::MemoryEnabledOff,
        6 => SettingRiskKind::AskUserEnabledOn,
        7 => SettingRiskKind::AskUserEnabledOff,
        8 => SettingRiskKind::SkillsDelivery,
        9 => SettingRiskKind::AssistantTasks,
        10 => SettingRiskKind::ChainedTurnsLimit,
        11 => SettingRiskKind::AutoLaunchLimit,
        12 => SettingRiskKind::ResumeAfterUnblock,
        13 => SettingRiskKind::AutoCleanupWorktrees,
        14 => SettingRiskKind::NewTicketsAutoMerge,
        15 => SettingRiskKind::WorktreeSetupCommands,
        _ => SettingRiskKind::None,
    }
}

/// ER-13 `TroublesOfTurn::warned` guard (`len < 10 && !contains`).
pub fn troubles_can_add_warning(current_len: usize, already_contains: bool) -> bool {
    unsafe { ffi::aq_bridge_troubles_can_add_warning(current_len, already_contains) }
}

/// ER-13 `TroublesOfTurn::said` guard (`open_times > 0`).
pub fn troubles_should_record_said(open_times: u64) -> bool {
    unsafe { ffi::aq_bridge_troubles_should_record_said(open_times) }
}

/// ER-13 `TroublesOfTurn::told` open-to-overcome promotion predicate.
pub fn troubles_should_promote_on_told(
    has_ended_with: bool,
    said_trimmed_nonempty: bool,
    end_contains_said: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_troubles_should_promote_on_told(
            has_ended_with,
            said_trimmed_nonempty,
            end_contains_said,
        )
    }
}

/// ER-13 `TroublesOfTurn::told` warning filter predicate.
pub fn troubles_should_keep_warning(has_ended_with: bool, end_contains_words: bool) -> bool {
    unsafe { ffi::aq_bridge_troubles_should_keep_warning(has_ended_with, end_contains_words) }
}

/// ER-13 overflow-safe `overcome.times += open.times`.
pub fn troubles_promote_overcome_times(overcome_times: u64, open_times: u64) -> u64 {
    unsafe { ffi::aq_bridge_troubles_promote_overcome_times(overcome_times, open_times) }
}

/// ER-13 overflow-safe `open.times += 1`.
pub fn troubles_inc_open_times(open_times: u64) -> u64 {
    unsafe { ffi::aq_bridge_troubles_inc_open_times(open_times) }
}

// ── Batch Kova-10 (ABI v12) ──────────────────────────────────────────────────────────────────

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PictureCheckVerdict {
    OkWebp = 0,
    OkPng = 1,
    TooLarge = 2,
    UnknownFormat = 3,
    Damaged = 4,
    Animated = 5,
    BadSize = 6,
}

/// AG-100 / HM-149 `PictureType::from_str_type` (`0=Webp, 1=Png`).
pub fn parse_picture_type_tag(mime: &str) -> Option<u8> {
    let b = mime.as_bytes();
    let tag = unsafe { ffi::aq_bridge_parse_picture_type(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

/// AG-100 / HM-149 zero-alloc binary PNG & WebP header parser + validator.
pub fn check_picture_bytes(bytes: &[u8]) -> PictureCheckVerdict {
    match unsafe { ffi::aq_bridge_check_picture_bytes(bytes.as_ptr(), bytes.len()) } {
        0 => PictureCheckVerdict::OkWebp,
        1 => PictureCheckVerdict::OkPng,
        2 => PictureCheckVerdict::TooLarge,
        3 => PictureCheckVerdict::UnknownFormat,
        5 => PictureCheckVerdict::Animated,
        6 => PictureCheckVerdict::BadSize,
        _ => PictureCheckVerdict::Damaged,
    }
}

/// `looks::is_picture_id`: 64 lowercase hex digits.
pub fn is_picture_id(id: &str) -> bool {
    let b = id.as_bytes();
    unsafe { ffi::aq_bridge_is_picture_id(b.as_ptr(), b.len()) }
}

/// `looks::is_color`: 7-byte `#rrggbb` ASCII hex.
pub fn is_color(text: &str) -> bool {
    let b = text.as_bytes();
    unsafe { ffi::aq_bridge_is_color(b.as_ptr(), b.len()) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PortraitKindTag {
    Set = 0,
    File = 1,
    Template = 2,
}

/// `Portrait::try_from` format classifier.
pub fn classify_portrait(text: &str) -> Option<PortraitKindTag> {
    let b = text.as_bytes();
    match unsafe { ffi::aq_bridge_classify_portrait(b.as_ptr(), b.len()) } {
        0 => Some(PortraitKindTag::Set),
        1 => Some(PortraitKindTag::File),
        2 => Some(PortraitKindTag::Template),
        _ => None,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ColorNamedMatch {
    HexColor,
    PaletteIndex(usize),
}

/// AG-292 `looks/named::color_named` classifier on trimmed text.
pub fn classify_color_named(trimmed: &str) -> Option<ColorNamedMatch> {
    let b = trimmed.as_bytes();
    match unsafe { ffi::aq_bridge_classify_color_named(b.as_ptr(), b.len()) } {
        8 => Some(ColorNamedMatch::HexColor),
        idx @ 0..=7 => Some(ColorNamedMatch::PaletteIndex(usize::from(idx))),
        _ => None,
    }
}

/// AG-29 portrait inheritance precedence (`0=Own, 1=Source, 2=Role, 3=Default`).
pub fn resolve_look_portrait_source(own_has: bool, source_has: bool, role_has: bool) -> u8 {
    unsafe { ffi::aq_bridge_resolve_look_portrait_source(own_has, source_has, role_has) }
}

/// AG-29 color inheritance precedence (`0=Own, 1=Source, 2=Role`).
pub fn resolve_look_color_source(own_has: bool, source_has: bool) -> u8 {
    unsafe { ffi::aq_bridge_resolve_look_color_source(own_has, source_has) }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct OwnChoiceKeepFlags {
    pub keep_portrait: bool,
    pub keep_color: bool,
}

/// AG-99 / AG-102 `LookFacts::own_choice` deduplication flags.
pub fn own_choice_keep_flags(
    own_has_portrait: bool,
    own_follows_template: bool,
    own_portrait_eq_given: bool,
    own_has_color: bool,
    own_color_eq_given_ci: bool,
) -> OwnChoiceKeepFlags {
    let f = unsafe {
        ffi::aq_bridge_own_choice_keep_flags(
            own_has_portrait,
            own_follows_template,
            own_portrait_eq_given,
            own_has_color,
            own_color_eq_given_ci,
        )
    };
    OwnChoiceKeepFlags {
        keep_portrait: (f & 1) != 0,
        keep_color: (f & 2) != 0,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct OutputPiecePlan {
    pub first_line: usize,
    pub line_count: usize,
    pub last_line_skip: usize,
    pub last_line_take: usize,
    pub lines_before: u64,
    pub before: Option<u64>,
    pub left_out: usize,
    pub is_cut: bool,
}

/// CM-38 `ops/output_piece::KeptOutput::piece` zero-alloc backward window planner.
pub fn plan_output_piece(
    line_chars: &[u64],
    lost_lines: u64,
    lost_chars: u64,
    count: usize,
    before: Option<u64>,
) -> Option<OutputPiecePlan> {
    let mut out = [0u64; 9];
    let ok = unsafe {
        ffi::aq_bridge_plan_output_piece(
            line_chars.as_ptr(),
            line_chars.len(),
            lost_lines,
            lost_chars,
            count,
            before.is_some(),
            before.unwrap_or(0),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    if !ok {
        return None;
    }
    Some(OutputPiecePlan {
        first_line: out[0] as usize,
        line_count: out[1] as usize,
        last_line_skip: out[2] as usize,
        last_line_take: out[3] as usize,
        lines_before: out[4],
        before: (out[5] != 0).then_some(out[6]),
        left_out: out[7] as usize,
        is_cut: out[8] != 0,
    })
}

/// AG-216 `plain_line` fenced code block toggle detector.
pub fn plain_line_is_fence_toggle(line: &str) -> bool {
    let b = line.as_bytes();
    unsafe { ffi::aq_bridge_plain_line_is_fence_toggle(b.as_ptr(), b.len()) }
}

/// AG-216 `plain_line` table row / horizontal rule detector.
pub fn plain_line_is_drawing(line: &str) -> bool {
    let b = line.as_bytes();
    unsafe { ffi::aq_bridge_plain_line_is_drawing(b.as_ptr(), b.len()) }
}

/// AG-216 `plain_line::code` backtick span matcher -> `(content_start, content_end, after_end)`.
pub fn plain_line_code_span(text: &str) -> Option<(usize, usize, usize)> {
    let b = text.as_bytes();
    let mut out = [0usize; 3];
    let ok = unsafe {
        ffi::aq_bridge_plain_line_code_span(b.as_ptr(), b.len(), out.as_mut_ptr(), out.len())
    };
    ok.then_some((out[0], out[1], out[2]))
}

/// AG-216 `plain_line::up_to_its_end` nested ASCII bracket matcher -> byte index of `close`.
pub fn plain_line_up_to_its_end(text: &str, open: u8, close: u8) -> Option<usize> {
    let b = text.as_bytes();
    let mut out = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_plain_line_up_to_its_end(
            b.as_ptr(),
            b.len(),
            open,
            close,
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

/// AG-216 `plain_line::without_mark_of_line` prefix byte offset (`None` if Unicode whitespace fallback needed).
pub fn plain_line_strip_line_mark_offset(text: &str) -> Option<usize> {
    let b = text.as_bytes();
    let mut out = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_plain_line_strip_line_mark_offset(
            b.as_ptr(),
            b.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TeamStepWhoWorksFlags {
    pub agent_missing_role: bool,
    pub agent_and_role: bool,
}

/// `teams/linter_steps::check_who_works` diagnostic flags.
pub fn team_step_who_works_flags(
    kind_tag: u8,
    has_role_id: bool,
    has_agent_id: bool,
    has_custom_name: bool,
    has_continues_step: bool,
) -> TeamStepWhoWorksFlags {
    let f = unsafe {
        ffi::aq_bridge_team_step_who_works_flags(
            kind_tag,
            has_role_id,
            has_agent_id,
            has_custom_name,
            has_continues_step,
        )
    };
    TeamStepWhoWorksFlags {
        agent_missing_role: (f & 1) != 0,
        agent_and_role: (f & 2) != 0,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TeamStepCheckLimitsFlags {
    pub await_check_unsupported: bool,
    pub check_unsupported: bool,
    pub invalid_silence_limit: bool,
    pub invalid_time_limit: bool,
    pub check_recovery_without_typed_command: bool,
    pub invalid_check_retry_delays: bool,
    pub check_policy_without_command: bool,
}

/// `teams/linter_steps::check_limits` diagnostic flags (#140 / #141).
#[allow(clippy::too_many_arguments)]
pub fn team_step_check_limits_flags(
    kind_tag: u8,
    has_check: bool,
    has_check_flag: bool,
    has_check_failure_policy: bool,
    has_check_recovery_policy: bool,
    recovery_valid: bool,
    silence_limit: Option<u32>,
    time_limit: Option<u32>,
) -> TeamStepCheckLimitsFlags {
    let f = unsafe {
        ffi::aq_bridge_team_step_check_limits_flags(
            kind_tag,
            has_check,
            has_check_flag,
            has_check_failure_policy,
            has_check_recovery_policy,
            recovery_valid,
            silence_limit.is_some(),
            silence_limit.unwrap_or(0),
            time_limit.is_some(),
            time_limit.unwrap_or(0),
        )
    };
    TeamStepCheckLimitsFlags {
        await_check_unsupported: (f & 1) != 0,
        check_unsupported: (f & 2) != 0,
        invalid_silence_limit: (f & 4) != 0,
        invalid_time_limit: (f & 8) != 0,
        check_recovery_without_typed_command: (f & 16) != 0,
        invalid_check_retry_delays: (f & 32) != 0,
        check_policy_without_command: (f & 64) != 0,
    }
}

/// `teams/linter_steps::check_entry` skip-target validity predicate.
pub fn team_step_entry_skip_target_valid(
    same_as_self: bool,
    target_exists: bool,
    target_kind_tag: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_step_entry_skip_target_valid(
            same_as_self,
            target_exists,
            target_kind_tag,
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TeamStepEntryCheckVerdict {
    Ok = 0,
    WithoutCommand = 1,
    SkipInvalid = 2,
}

/// `teams/linter_steps::check_entry` verdict.
pub fn team_step_entry_check_verdict(
    kind_tag: u8,
    has_entry_cmd: bool,
    has_entry_policy: bool,
    policy_is_skip: bool,
    has_skip_target: bool,
    skip_target_valid: bool,
) -> TeamStepEntryCheckVerdict {
    match unsafe {
        ffi::aq_bridge_team_step_entry_check_verdict(
            kind_tag,
            has_entry_cmd,
            has_entry_policy,
            policy_is_skip,
            has_skip_target,
            skip_target_valid,
        )
    } {
        0 => TeamStepEntryCheckVerdict::Ok,
        1 => TeamStepEntryCheckVerdict::WithoutCommand,
        _ => TeamStepEntryCheckVerdict::SkipInvalid,
    }
}

/// `teams/linter_steps::check_timeout` validity predicate.
pub fn team_step_timeout_valid(
    kind_tag: u8,
    minutes: Option<u32>,
    has_edge: bool,
    edge_exists_from_node: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_step_timeout_valid(
            kind_tag,
            minutes.is_some(),
            minutes.unwrap_or(0),
            has_edge,
            edge_exists_from_node,
        )
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingLookupAlias {
    OwnPointer = 0,
    DefaultModels = 1,
    DefaultEfforts = 2,
    DefaultPermissionModes = 3,
    ProviderEnvVars = 4,
}

/// S-30 `setting_values::SettingsAt::look_up` pointer alias.
pub fn setting_lookup_alias(key: &str) -> SettingLookupAlias {
    let b = key.as_bytes();
    match unsafe { ffi::aq_bridge_setting_lookup_alias(b.as_ptr(), b.len()) } {
        1 => SettingLookupAlias::DefaultModels,
        2 => SettingLookupAlias::DefaultEfforts,
        3 => SettingLookupAlias::DefaultPermissionModes,
        4 => SettingLookupAlias::ProviderEnvVars,
        _ => SettingLookupAlias::OwnPointer,
    }
}

/// S-30 `setting_values::SettingsAt::look_up` map predicate.
pub fn setting_lookup_uses_map(accepts: AcceptsKindTag) -> bool {
    unsafe { ffi::aq_bridge_setting_lookup_uses_map(accepts as u8) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingAsMeantAction {
    ToNull = 0,
    KeepString = 1,
    ParseJsonOrString = 2,
}

/// S-30 `setting_values::SettingSpec::as_meant` string coercion dispatch.
pub fn setting_as_meant_action(accepts: AcceptsKindTag, trimmed: &str) -> SettingAsMeantAction {
    let b = trimmed.as_bytes();
    match unsafe { ffi::aq_bridge_setting_as_meant_action(accepts as u8, b.as_ptr(), b.len()) } {
        0 => SettingAsMeantAction::ToNull,
        2 => SettingAsMeantAction::ParseJsonOrString,
        _ => SettingAsMeantAction::KeepString,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingShownMode {
    AsIs = 0,
    VariableNames = 1,
    VariableNamesByProvider = 2,
}

/// S-30 `setting_values::shown` variable-masking dispatch.
pub fn setting_shown_mode(accepts: AcceptsKindTag, value_is_object: bool) -> SettingShownMode {
    match unsafe { ffi::aq_bridge_setting_shown_mode(accepts as u8, value_is_object) } {
        0 => SettingShownMode::AsIs,
        2 => SettingShownMode::VariableNamesByProvider,
        _ => SettingShownMode::VariableNames,
    }
}

/// S-30 `ScopeSettings::with_value` per-entry overlay predicate.
pub fn setting_with_value_overlays(accepts: AcceptsKindTag, coerced_is_object: bool) -> bool {
    unsafe { ffi::aq_bridge_setting_with_value_overlays(accepts as u8, coerced_is_object) }
}

/// S-30 `ScopeSettings::with_exactly` clear-to-empty-object predicate.
pub fn setting_clear_is_empty_object(accepts: AcceptsKindTag) -> bool {
    unsafe { ffi::aq_bridge_setting_clear_is_empty_object(accepts as u8) }
}

/// LB-127 / LB-128 `tool_policy/arguments::called_through` unwrap guard.
pub fn called_through_is_clear(called: &str, has_about: bool, inner_is_object: bool) -> bool {
    let b = called.as_bytes();
    unsafe {
        ffi::aq_bridge_called_through_is_clear(b.as_ptr(), b.len(), has_about, inner_is_object)
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToolArgDecodeAction {
    KeepString = 0,
    UseParsedArray = 1,
    UseParsedObject = 2,
}

/// LB-136 `tool_policy/arguments::decoded` schema-type coercion policy.
/// `parsed_kind`: `0=Other/Err, 1=Array, 2=Object`.
pub fn tool_arg_decode_string_action(
    takes_string: bool,
    takes_array: bool,
    takes_object: bool,
    parsed_kind: u8,
) -> ToolArgDecodeAction {
    match unsafe {
        ffi::aq_bridge_tool_arg_decode_string_action(
            takes_string,
            takes_array,
            takes_object,
            parsed_kind,
        )
    } {
        1 => ToolArgDecodeAction::UseParsedArray,
        2 => ToolArgDecodeAction::UseParsedObject,
        _ => ToolArgDecodeAction::KeepString,
    }
}

/// Raw adversarial test entry points for invalid Batch 10 tags.
pub fn raw_setting_shown_mode_tag(accepts_tag: u8, value_is_object: bool) -> u8 {
    unsafe { ffi::aq_bridge_setting_shown_mode(accepts_tag, value_is_object) }
}

// ── Batch Kova-11 (ABI v13) safe Rust wrappers ───────────────────────────────────────────────

/// AG-331 `app_map/search::stem` byte length.
pub fn app_map_stem_len(word: &str) -> usize {
    let b = word.as_bytes();
    unsafe { ffi::aq_bridge_app_map_stem_len(b.as_ptr(), b.len()) }
}

/// AG-331 `app_map/search::nearness` (`1.0`, `0.9`, `0.7`, or `0.0`).
pub fn app_map_word_nearness(a: &str, b: &str) -> f64 {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    unsafe { ffi::aq_bridge_app_map_word_nearness(ab.as_ptr(), ab.len(), bb.as_ptr(), bb.len()) }
}

/// AG-331 `app_map/search::EMPTY` stop-word predicate.
pub fn app_map_is_empty_word(word: &str) -> bool {
    let b = word.as_bytes();
    unsafe { ffi::aq_bridge_app_map_is_empty_word(b.as_ptr(), b.len()) }
}

/// AG-331 `app_map/search::OBJECTS` domain-object stem classifier.
pub fn app_map_is_object_stem(stem: &str) -> bool {
    let b = stem.as_bytes();
    unsafe { ffi::aq_bridge_app_map_is_object_stem(b.as_ptr(), b.len()) }
}

/// AG-331 disjoint-object penalty (`ANOTHER_OBJECT = 0.7`).
pub fn app_map_adjust_score(score: f64, has_about: bool, has_own: bool, disjoint: bool) -> f64 {
    unsafe { ffi::aq_bridge_app_map_adjust_score(score, has_about, has_own, disjoint) }
}

/// AG-331 relevance cutoff threshold (`WORTH_SHOWING = 0.55`).
pub fn app_map_worth_showing_threshold(best: f64) -> f64 {
    unsafe { ffi::aq_bridge_app_map_worth_showing_threshold(best) }
}

/// `text_likeness::WordWeights::likeness` Dice-Sorensen `f64` kernel.
pub fn text_likeness_dice(inter_sum: f64, a_sum: f64, b_sum: f64) -> f64 {
    unsafe { ffi::aq_bridge_text_likeness_dice(inter_sum, a_sum, b_sum) }
}

/// `text_likeness::ALIKE_FROM` (`0.35`) threshold predicate.
pub fn text_likeness_is_alike(score: f64) -> bool {
    unsafe { ffi::aq_bridge_text_likeness_is_alike(score) }
}

/// `text_likeness::MIN_WORD_CHARS` (`3`) predicate.
pub fn text_likeness_word_min_ok(char_count: usize) -> bool {
    unsafe { ffi::aq_bridge_text_likeness_word_min_ok(char_count) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IdeaStateTag {
    Open = 0,
    Later = 1,
    Dropped = 2,
    Ticket = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IdeaActorTag {
    Person = 0,
    OnTheirWords = 1,
    Agent = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IdeaCheckVerdict {
    Allowed = 0,
    NotYours = 1,
    NotNow = 2,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct IdeaStatePlan {
    /// `0 = Ok`, `1 = WrongBecomesTicket`, `2 = WrongReasonOnlySetAside`.
    pub status: u8,
    pub set_why_later: bool,
    pub set_why_dropped: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct IdeaRewritePlan {
    pub noop: bool,
    pub next_is_by_hand: bool,
    /// `0 = KeepUnchanged`, `1 = Clear`, `2 = UpdateOlderMetadata`, `3 = ReplaceWithStood`.
    pub before_action: u8,
}

fn decode_idea_verdict(tag: u8) -> IdeaCheckVerdict {
    match tag {
        0 => IdeaCheckVerdict::Allowed,
        2 => IdeaCheckVerdict::NotNow,
        _ => IdeaCheckVerdict::NotYours,
    }
}

pub fn idea_state_is_set_aside(state: IdeaStateTag) -> bool {
    unsafe { ffi::aq_bridge_idea_state_is_set_aside(state as u8) }
}

pub fn idea_actor_can_write(actor: IdeaActorTag) -> bool {
    unsafe { ffi::aq_bridge_idea_actor_can_write(actor as u8) }
}

pub fn idea_check_change(actor: IdeaActorTag, has_ticket: bool) -> IdeaCheckVerdict {
    decode_idea_verdict(unsafe { ffi::aq_bridge_idea_check_change(actor as u8, has_ticket) })
}

pub fn idea_check_promotion(has_ticket: bool) -> bool {
    unsafe { ffi::aq_bridge_idea_check_promotion(has_ticket) }
}

pub fn idea_check_deletion(actor: IdeaActorTag, has_ticket: bool) -> IdeaCheckVerdict {
    decode_idea_verdict(unsafe { ffi::aq_bridge_idea_check_deletion(actor as u8, has_ticket) })
}

pub fn idea_check_return(
    is_epic: bool,
    actor: IdeaActorTag,
    agent_locked: bool,
) -> IdeaCheckVerdict {
    decode_idea_verdict(unsafe {
        ffi::aq_bridge_idea_check_return(is_epic, actor as u8, agent_locked)
    })
}

pub fn idea_change_state_plan(
    current: IdeaStateTag,
    target: IdeaStateTag,
    has_reason: bool,
    has_nonempty_reason: bool,
) -> IdeaStatePlan {
    let bits = unsafe {
        ffi::aq_bridge_idea_change_state_plan(
            current as u8,
            target as u8,
            has_reason,
            has_nonempty_reason,
        )
    };
    IdeaStatePlan {
        status: bits & 0x03,
        set_why_later: (bits & 0x04) != 0,
        set_why_dropped: (bits & 0x08) != 0,
    }
}

pub fn idea_rewrite_plan(
    same_content: bool,
    by_other: bool,
    cur_is_by_hand: bool,
    has_before: bool,
    before_is_by_hand: bool,
    matches_old_before: bool,
) -> IdeaRewritePlan {
    let bits = unsafe {
        ffi::aq_bridge_idea_rewrite_plan(
            same_content,
            by_other,
            cur_is_by_hand,
            has_before,
            before_is_by_hand,
            matches_old_before,
        )
    };
    IdeaRewritePlan {
        before_action: bits & 0x03,
        noop: (bits & 0x04) != 0,
        next_is_by_hand: (bits & 0x08) != 0,
    }
}

pub fn idea_lost_ticket_state(current: IdeaStateTag, was_done: bool) -> IdeaStateTag {
    match unsafe { ffi::aq_bridge_idea_lost_ticket_state(current as u8, was_done) } {
        1 => IdeaStateTag::Later,
        2 => IdeaStateTag::Dropped,
        3 => IdeaStateTag::Ticket,
        _ => IdeaStateTag::Open,
    }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToolMissingCode {
    Allowed = 0,
    Archived = 1,
    NotNamedForRun = 2,
    NeverInRestrictedRun = 3,
    QuestionsOff = 4,
    MemoryOff = 5,
    MemoryOnlyRead = 6,
    OnlyInTeamRun = 7,
    OnlyInReview = 8,
    UnknownTool = 9,
    GroupClosed = 10,
    NotForKind = 11,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ToolMissingVerdict {
    pub code: ToolMissingCode,
    pub group: Option<ToolGroup>,
    pub action: Option<AgentAction>,
}

fn decode_tool_missing_code(tag: u8) -> ToolMissingCode {
    match tag {
        0 => ToolMissingCode::Allowed,
        1 => ToolMissingCode::Archived,
        2 => ToolMissingCode::NotNamedForRun,
        3 => ToolMissingCode::NeverInRestrictedRun,
        4 => ToolMissingCode::QuestionsOff,
        5 => ToolMissingCode::MemoryOff,
        6 => ToolMissingCode::MemoryOnlyRead,
        7 => ToolMissingCode::OnlyInTeamRun,
        8 => ToolMissingCode::OnlyInReview,
        10 => ToolMissingCode::GroupClosed,
        11 => ToolMissingCode::NotForKind,
        _ => ToolMissingCode::UnknownTool,
    }
}

fn decode_opt_tool_group(tag: u8) -> Option<ToolGroup> {
    match tag {
        0 => Some(ToolGroup::Orchestration),
        1 => Some(ToolGroup::AgentManagement),
        2 => Some(ToolGroup::QuotasAndStats),
        3 => Some(ToolGroup::Backlog),
        4 => Some(ToolGroup::Ideas),
        5 => Some(ToolGroup::Knowledge),
        6 => Some(ToolGroup::Documents),
        7 => Some(ToolGroup::DevCommands),
        8 => Some(ToolGroup::Worktrees),
        9 => Some(ToolGroup::Teams),
        10 => Some(ToolGroup::Automations),
        11 => Some(ToolGroup::WorkspaceEdit),
        12 => Some(ToolGroup::Settings),
        13 => Some(ToolGroup::BugReports),
        14 => Some(ToolGroup::BugReportReview),
        15 => Some(ToolGroup::ErrorLog),
        16 => Some(ToolGroup::Browser),
        _ => None,
    }
}

fn decode_opt_agent_action(tag: u8) -> Option<AgentAction> {
    match tag {
        0 => Some(AgentAction::DelegateTask),
        1 => Some(AgentAction::SpawnWorker),
        2 => Some(AgentAction::SetUpAgents),
        3 => Some(AgentAction::DeleteTeam),
        4 => Some(AgentAction::ChangeSettings),
        5 => Some(AgentAction::KeepColumns),
        6 => Some(AgentAction::ReviewLessons),
        7 => Some(AgentAction::GuideUser),
        8 => Some(AgentAction::RecoverAgent),
        9 => Some(AgentAction::EndWorkerSession),
        10 => Some(AgentAction::RelayQuestion),
        11 => Some(AgentAction::CrossProjectRead),
        12 => Some(AgentAction::ReadProjectSummary),
        _ => None,
    }
}

pub fn tool_writes_memory(tool: &str) -> bool {
    let b = tool.as_bytes();
    unsafe { ffi::aq_bridge_tool_writes_memory(b.as_ptr(), b.len()) }
}

pub fn tool_is_team_member_tool(tool: &str) -> bool {
    let b = tool.as_bytes();
    unsafe { ffi::aq_bridge_tool_is_team_member_tool(b.as_ptr(), b.len()) }
}

pub fn tool_place_of_groups(source: ToolPolicyDecisionSource, of_is_agent: bool) -> u8 {
    unsafe { ffi::aq_bridge_tool_place_of_groups(source as u8, of_is_agent) }
}

#[derive(Debug, Clone, Copy)]
pub struct ToolPolicyMissingInput<'a> {
    pub tool: &'a str,
    pub archived: bool,
    pub has_limits: bool,
    pub limits_allows_tool: bool,
    pub ask_user_enabled: bool,
    pub memory_mode_tag: u8,
    pub reads_named_memory: bool,
    pub in_team_run: bool,
    pub group_allowed_mask: u32,
    pub group_non_default_mask: u32,
}

pub fn tool_why_closed(input: ToolPolicyMissingInput<'_>) -> ToolMissingVerdict {
    let b = input.tool.as_bytes();
    let mut extra = [255u8; 2];
    let code = unsafe {
        ffi::aq_bridge_tool_why_closed(
            b.as_ptr().cast::<c_char>(),
            b.len(),
            b.as_ptr(),
            b.len(),
            input.archived,
            input.has_limits,
            input.limits_allows_tool,
            input.ask_user_enabled,
            input.memory_mode_tag,
            input.reads_named_memory,
            input.in_team_run,
            input.group_allowed_mask,
            input.group_non_default_mask,
            extra.as_mut_ptr(),
            extra.len(),
        )
    };
    ToolMissingVerdict {
        code: decode_tool_missing_code(code),
        group: decode_opt_tool_group(extra[0]),
        action: decode_opt_agent_action(extra[1]),
    }
}

pub fn tool_why_missing(kind: AgentKind, input: ToolPolicyMissingInput<'_>) -> ToolMissingVerdict {
    let b = input.tool.as_bytes();
    let mut extra = [255u8; 2];
    let code = unsafe {
        ffi::aq_bridge_tool_why_missing(
            kind as u8,
            b.as_ptr().cast::<c_char>(),
            b.len(),
            b.as_ptr(),
            b.len(),
            input.archived,
            input.has_limits,
            input.limits_allows_tool,
            input.ask_user_enabled,
            input.memory_mode_tag,
            input.reads_named_memory,
            input.in_team_run,
            input.group_allowed_mask,
            input.group_non_default_mask,
            extra.as_mut_ptr(),
            extra.len(),
        )
    };
    ToolMissingVerdict {
        code: decode_tool_missing_code(code),
        group: decode_opt_tool_group(extra[0]),
        action: decode_opt_agent_action(extra[1]),
    }
}

pub fn tool_why_no_browser(
    browser_allowed: bool,
    archived: bool,
    has_limits: bool,
) -> ToolMissingCode {
    decode_tool_missing_code(unsafe {
        ffi::aq_bridge_tool_why_no_browser(browser_allowed, archived, has_limits)
    })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PromptFenceLineInfo {
    pub ticks: usize,
    pub all_ticks: bool,
    pub has_trailing_tick: bool,
    pub opens_fence: bool,
}

/// LB-12 `knowledge/prompt_links::link_at` -> `Some((raw_name_start, raw_name_end, link_end))`.
pub fn prompt_link_at(text: &str, start: usize) -> Option<(usize, usize, usize)> {
    let b = text.as_bytes();
    let mut bounds = [0usize; 3];
    let ok = unsafe {
        ffi::aq_bridge_prompt_link_at(
            b.as_ptr(),
            b.len(),
            start,
            bounds.as_mut_ptr(),
            bounds.len(),
        )
    };
    ok.then_some((bounds[0], bounds[1], bounds[2]))
}

/// LB-12 `knowledge/prompt_links::code_in` fence line classifier.
pub fn prompt_fence_line_info(bare: &str) -> PromptFenceLineInfo {
    let b = bare.as_bytes();
    let mut ticks = [0usize; 1];
    let flags = unsafe {
        ffi::aq_bridge_prompt_fence_line_info(b.as_ptr(), b.len(), ticks.as_mut_ptr(), ticks.len())
    };
    PromptFenceLineInfo {
        ticks: ticks[0],
        all_ticks: (flags & 0x01) != 0,
        has_trailing_tick: (flags & 0x02) != 0,
        opens_fence: (flags & 0x04) != 0,
    }
}

/// LB-117 overflow-safe `MAX_FILLED_CHARS` check.
pub fn prompt_check_filled_chars(current: usize, added: usize) -> bool {
    unsafe { ffi::aq_bridge_prompt_check_filled_chars(current, added) }
}

/// LB-109 verified recursive loop finder over a prompt chain of length `<= 4`.
pub fn prompt_chain_find_loop(nodes: [u32; 4], len: usize) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_prompt_chain_find_loop(
            nodes[0],
            nodes[1],
            nodes[2],
            nodes[3],
            len,
            span.as_mut_ptr(),
            span.len(),
        )
    };
    ok.then_some((span[0], span[1]))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct AgentsTogetherPlan {
    pub is_needs_you: bool,
    pub title_variant: u8,
    pub waiting: usize,
    pub done: usize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LongCommandParts {
    pub hours: u64,
    pub minutes: u64,
    pub variant: u8,
}

pub fn notice_is_uuid_at(text: &[u8], at: usize) -> bool {
    unsafe { ffi::aq_bridge_notice_is_uuid_at(text.as_ptr(), text.len(), at) }
}

pub fn notice_next_uuid_span(text: &str) -> Option<(usize, usize)> {
    let b = text.as_bytes();
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_notice_next_uuid_span(b.as_ptr(), b.len(), span.as_mut_ptr(), span.len())
    };
    ok.then_some((span[0], span[1]))
}

pub fn notice_agents_together_plan(total: usize, waiting: usize) -> AgentsTogetherPlan {
    let mut counts = [0usize; 2];
    let bits = unsafe {
        ffi::aq_bridge_notice_agents_together_plan(
            total,
            waiting,
            counts.as_mut_ptr(),
            counts.len(),
        )
    };
    AgentsTogetherPlan {
        is_needs_you: (bits & 0x08) != 0,
        title_variant: bits & 0x07,
        waiting: counts[0],
        done: counts[1],
    }
}

pub fn notice_long_command_parts(took_ms: u64) -> LongCommandParts {
    let mut hm = [0u64; 2];
    let variant =
        unsafe { ffi::aq_bridge_notice_long_command_parts(took_ms, hm.as_mut_ptr(), hm.len()) };
    LongCommandParts {
        hours: hm[0],
        minutes: hm[1],
        variant,
    }
}

pub fn notice_provider_display_tag(provider: &str) -> u8 {
    let b = provider.as_bytes();
    unsafe { ffi::aq_bridge_notice_provider_display_tag(b.as_ptr(), b.len()) }
}

pub fn notice_turn_mode_tag(exec_state_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_notice_turn_mode_tag(exec_state_tag) }
}

pub fn notice_run_what_tag(run_state_tag: u8, stall_tag: Option<u8>) -> u8 {
    unsafe {
        ffi::aq_bridge_notice_run_what_tag(
            run_state_tag,
            stall_tag.is_some(),
            stall_tag.unwrap_or(255),
        )
    }
}

pub fn notice_failed_review_what_tag(outcome_tag: u8, is_off: bool) -> u8 {
    unsafe { ffi::aq_bridge_notice_failed_review_what_tag(outcome_tag, is_off) }
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TeamAssignVerdict {
    Ok = 0,
    StepDoesNotSplit = 1,
    UnknownEdgeId = 2,
    MissingBranchName = 3,
    UnknownBranchLabel = 4,
    AmbiguousBranchLabel = 5,
    DuplicateBranch = 6,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TeamMessageRouteVerdict {
    Allowed = 0,
    SelfWrite = 1,
    SameAgent = 2,
    NoTeammate = 3,
    NotLinkedOrReplied = 4,
}

pub fn team_router_best_edge(matched: &[bool], specificity: &[usize]) -> Option<(usize, usize)> {
    let mut best = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_team_router_best_edge(
            matched.as_ptr(),
            matched.len(),
            specificity.as_ptr(),
            specificity.len(),
            best.as_mut_ptr(),
            best.len(),
        )
    };
    ok.then_some((best[0], best[1]))
}

pub fn team_router_check_assign_step(
    assigns_branches: bool,
    has_edge_id: bool,
    edge_id_found: bool,
    label_empty: bool,
    label_matches: usize,
    already_named: bool,
) -> TeamAssignVerdict {
    match unsafe {
        ffi::aq_bridge_team_router_check_assign_step(
            assigns_branches,
            has_edge_id,
            edge_id_found,
            label_empty,
            label_matches,
            already_named,
        )
    } {
        0 => TeamAssignVerdict::Ok,
        1 => TeamAssignVerdict::StepDoesNotSplit,
        2 => TeamAssignVerdict::UnknownEdgeId,
        3 => TeamAssignVerdict::MissingBranchName,
        4 => TeamAssignVerdict::UnknownBranchLabel,
        5 => TeamAssignVerdict::AmbiguousBranchLabel,
        _ => TeamAssignVerdict::DuplicateBranch,
    }
}

pub fn team_router_validate_message(
    same_node: bool,
    same_agent: bool,
    from_is_agent: bool,
    to_is_agent: bool,
    routing_is_open: bool,
    linked: bool,
    wrote_before: bool,
) -> TeamMessageRouteVerdict {
    match unsafe {
        ffi::aq_bridge_team_router_validate_message(
            same_node,
            same_agent,
            from_is_agent,
            to_is_agent,
            routing_is_open,
            linked,
            wrote_before,
        )
    } {
        0 => TeamMessageRouteVerdict::Allowed,
        1 => TeamMessageRouteVerdict::SelfWrite,
        2 => TeamMessageRouteVerdict::SameAgent,
        3 => TeamMessageRouteVerdict::NoTeammate,
        _ => TeamMessageRouteVerdict::NotLinkedOrReplied,
    }
}

/// Raw adversarial test entry points for invalid Batch 11 tags.
pub fn raw_idea_check_change_tag(actor_tag: u8, has_ticket: bool) -> u8 {
    unsafe { ffi::aq_bridge_idea_check_change(actor_tag, has_ticket) }
}

pub fn raw_tool_why_missing_kind_tag(kind_tag: u8, tool: &str) -> u8 {
    let b = tool.as_bytes();
    let mut extra = [255u8; 2];
    unsafe {
        ffi::aq_bridge_tool_why_missing(
            kind_tag,
            b.as_ptr().cast::<c_char>(),
            b.len(),
            b.as_ptr(),
            b.len(),
            false,
            false,
            false,
            true,
            4,
            false,
            false,
            0,
            0,
            extra.as_mut_ptr(),
            extra.len(),
        )
    }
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

// ── Batch Kova-12 (ABI v14) Safe Rust Wrappers ───────────────────────────────────────────────

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CharLimitStatus {
    Ok = 0,
    Empty = 1,
    TooLong = 2,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CharLimitVerdict {
    pub status: CharLimitStatus,
    pub char_count: usize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ListOverflowPlan {
    pub named: usize,
    pub more: usize,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CommandFolderFindVerdict {
    NotFound = 0,
    Unique = 1,
    AmbiguousPathVsName = 2,
    AmbiguousName = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CommandFolderPlaceVerdict {
    Ok = 0,
    EmptyName = 1,
    MissingParent = 2,
    SelfCycle = 3,
    DuplicateSibling = 4,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VariableToTag {
    Proposed = 0,
    Written = 1,
    Nothing = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VariableKeepFieldAction {
    KeepString = 0,
    KeepBool = 1,
    KeepNull = 2,
    RedactValue = 3,
    RedactBoth = 4,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MemoryEditFind {
    EmptyFind,
    NotFound,
    Ambiguous,
    Unique(usize),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MemoryAroundPlan {
    pub before_start: usize,
    pub head_end: usize,
    pub tail_start: usize,
    pub after_end: usize,
    pub elided: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MemoryBeginningCut {
    pub shown_end: usize,
    pub truncated: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LessonSuggestPlan {
    pub target_is_repeats: bool,
    pub next_recurrence: u32,
    pub next_repeats: u32,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RoleRefuseEditVerdict {
    Allowed = 0,
    SelfRole = 1,
    AssistantUse = 2,
    OtherProjectUse = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RolePortraitVerdict {
    RefuseTemplate = 0,
    Keep = 1,
    ClearToNone = 2,
}

fn decode_char_limit(status: u8, char_count: usize) -> CharLimitVerdict {
    let status = match status {
        0 => CharLimitStatus::Ok,
        1 => CharLimitStatus::Empty,
        _ => CharLimitStatus::TooLong,
    };
    CharLimitVerdict { status, char_count }
}

pub fn doc_scope_from_str_tag(raw: &str) -> Option<u8> {
    let b = raw.as_bytes();
    let tag = unsafe { ffi::aq_bridge_doc_scope_from_str(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

pub fn doc_mime_from_str_tag(raw: &str) -> Option<u8> {
    let b = raw.as_bytes();
    let tag = unsafe { ffi::aq_bridge_doc_mime_from_str(b.as_ptr(), b.len()) };
    (tag <= 6).then_some(tag)
}

pub fn classify_document_mime_tag(path: &str) -> u8 {
    let b = path.as_bytes();
    unsafe { ffi::aq_bridge_classify_document_mime(b.as_ptr(), b.len()) }
}

pub fn shown_media_type_tag(path: &str) -> Option<u8> {
    let b = path.as_bytes();
    let tag = unsafe { ffi::aq_bridge_shown_media_type_tag(b.as_ptr(), b.len()) };
    (tag <= 6).then_some(tag)
}

pub fn validate_document_title_trimmed(trimmed: &str) -> CharLimitVerdict {
    let b = trimmed.as_bytes();
    let mut chars = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_validate_document_title_trimmed(
            b.as_ptr(),
            b.len(),
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    decode_char_limit(status, chars[0])
}

pub fn secret_scope_from_str_tag(raw: &str) -> Option<u8> {
    let b = raw.as_bytes();
    let tag = unsafe { ffi::aq_bridge_secret_scope_from_str(b.as_ptr(), b.len()) };
    (tag <= 1).then_some(tag)
}

/// Zero-alloc `ops/secrets::is_sensitive_path` via 512-byte stack scratch.
/// Returns `Some(bool)` for all filenames <= 512 bytes, or `None` if caller fallback is needed.
pub fn is_sensitive_path_checked(path: &str) -> Option<bool> {
    let b = path.as_bytes();
    let mut scratch = [0u8; 512];
    match unsafe {
        ffi::aq_bridge_is_sensitive_path(b.as_ptr(), b.len(), scratch.as_mut_ptr(), scratch.len())
    } {
        0 => Some(false),
        1 => Some(true),
        _ => None,
    }
}

pub fn command_folder_find_verdict(
    match_count: usize,
    said_has_slash: bool,
) -> CommandFolderFindVerdict {
    match unsafe { ffi::aq_bridge_command_folder_find_verdict(match_count, said_has_slash) } {
        0 => CommandFolderFindVerdict::NotFound,
        1 => CommandFolderFindVerdict::Unique,
        2 => CommandFolderFindVerdict::AmbiguousPathVsName,
        _ => CommandFolderFindVerdict::AmbiguousName,
    }
}

pub fn command_folder_overflow(total: usize) -> ListOverflowPlan {
    let mut counts = [0usize; 2];
    unsafe {
        ffi::aq_bridge_command_folder_overflow(total, counts.as_mut_ptr(), counts.len());
    }
    ListOverflowPlan {
        named: counts[0],
        more: counts[1],
    }
}

pub fn command_folder_place_verdict(
    name_empty: bool,
    has_parent: bool,
    parent_exists: bool,
    is_self_cycle: bool,
    has_duplicate_sibling: bool,
) -> CommandFolderPlaceVerdict {
    match unsafe {
        ffi::aq_bridge_command_folder_place_verdict(
            name_empty,
            has_parent,
            parent_exists,
            is_self_cycle,
            has_duplicate_sibling,
        )
    } {
        0 => CommandFolderPlaceVerdict::Ok,
        1 => CommandFolderPlaceVerdict::EmptyName,
        2 => CommandFolderPlaceVerdict::MissingParent,
        3 => CommandFolderPlaceVerdict::SelfCycle,
        _ => CommandFolderPlaceVerdict::DuplicateSibling,
    }
}

pub fn variable_to_tag(has_value: bool, remove: bool) -> VariableToTag {
    match unsafe { ffi::aq_bridge_variable_to_tag(has_value, remove) } {
        0 => VariableToTag::Proposed,
        1 => VariableToTag::Written,
        _ => VariableToTag::Nothing,
    }
}

pub fn variable_without_number_len(word: &str) -> usize {
    let b = word.as_bytes();
    unsafe { ffi::aq_bridge_variable_without_number_len(b.as_ptr(), b.len()) }
}

pub fn variable_sounds_secret(name: &str) -> bool {
    let b = name.as_bytes();
    unsafe { ffi::aq_bridge_variable_sounds_secret(b.as_ptr(), b.len()) }
}

pub fn variable_keep_field_action(
    field: &str,
    value_kind: u8,
    value_is_valid_env_name: bool,
) -> VariableKeepFieldAction {
    let b = field.as_bytes();
    match unsafe {
        ffi::aq_bridge_variable_keep_field_action(
            b.as_ptr(),
            b.len(),
            value_kind,
            value_is_valid_env_name,
        )
    } {
        0 => VariableKeepFieldAction::KeepString,
        1 => VariableKeepFieldAction::KeepBool,
        2 => VariableKeepFieldAction::KeepNull,
        3 => VariableKeepFieldAction::RedactValue,
        _ => VariableKeepFieldAction::RedactBoth,
    }
}

pub fn utf8_first_chars_end(text: &str, most: usize) -> usize {
    let b = text.as_bytes();
    unsafe { ffi::aq_bridge_utf8_first_chars_end(b.as_ptr(), b.len(), most) }
}

pub fn utf8_last_chars_start(text: &str, most: usize) -> usize {
    let b = text.as_bytes();
    unsafe { ffi::aq_bridge_utf8_last_chars_start(b.as_ptr(), b.len(), most) }
}

pub fn memory_edit_find_unique(old: &str, find: &str) -> MemoryEditFind {
    let ob = old.as_bytes();
    let fb = find.as_bytes();
    let mut at = [0usize; 1];
    match unsafe {
        ffi::aq_bridge_memory_edit_find_unique(
            ob.as_ptr(),
            ob.len(),
            fb.as_ptr(),
            fb.len(),
            at.as_mut_ptr(),
            at.len(),
        )
    } {
        0 => MemoryEditFind::EmptyFind,
        1 => MemoryEditFind::NotFound,
        2 => MemoryEditFind::Ambiguous,
        _ => MemoryEditFind::Unique(at[0]),
    }
}

pub fn memory_around_plan(text: &str, from: usize, to: usize) -> Option<MemoryAroundPlan> {
    let b = text.as_bytes();
    let mut plan = [0usize; 5];
    let ok = unsafe {
        ffi::aq_bridge_memory_around_plan(
            b.as_ptr(),
            b.len(),
            from,
            to,
            plan.as_mut_ptr(),
            plan.len(),
        )
    };
    ok.then_some(MemoryAroundPlan {
        before_start: plan[0],
        head_end: plan[1],
        tail_start: plan[2],
        after_end: plan[3],
        elided: plan[4] != 0,
    })
}

pub fn memory_beginning_cut(text: &str) -> MemoryBeginningCut {
    let b = text.as_bytes();
    let mut end = [0usize; 1];
    let truncated = unsafe {
        ffi::aq_bridge_memory_beginning_cut(b.as_ptr(), b.len(), end.as_mut_ptr(), end.len())
    };
    MemoryBeginningCut {
        shown_end: end[0],
        truncated,
    }
}

pub fn is_lessons_note(folder_path: &str, slug: &str) -> bool {
    let fb = folder_path.as_bytes();
    let sb = slug.as_bytes();
    unsafe { ffi::aq_bridge_is_lessons_note(fb.as_ptr(), fb.len(), sb.as_ptr(), sb.len()) }
}

pub fn lesson_matches_render(state_tag: u8, category_tag: u8, pitfalls: bool) -> bool {
    unsafe { ffi::aq_bridge_lesson_matches_render(state_tag, category_tag, pitfalls) }
}

pub fn lesson_validate_rule_trimmed(trimmed: &str) -> CharLimitVerdict {
    let b = trimmed.as_bytes();
    let mut chars = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_lesson_validate_rule_trimmed(
            b.as_ptr(),
            b.len(),
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    decode_char_limit(status, chars[0])
}

pub fn lesson_validate_excerpts_count(count: usize) -> bool {
    unsafe { ffi::aq_bridge_lesson_validate_excerpts_count(count) }
}

pub fn lesson_validate_excerpt(excerpt: &str) -> CharLimitVerdict {
    let b = excerpt.as_bytes();
    let mut chars = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_lesson_validate_excerpt(b.as_ptr(), b.len(), chars.as_mut_ptr(), chars.len())
    };
    decode_char_limit(status, chars[0])
}

pub fn lesson_time_counts(state_tag: u8, decided_at_ms: Option<u64>, at_ms: u64) -> bool {
    unsafe {
        ffi::aq_bridge_lesson_time_counts(
            state_tag,
            decided_at_ms.is_some(),
            decided_at_ms.unwrap_or(0),
            at_ms,
        )
    }
}

pub fn lesson_suggest_plan(
    state_tag: u8,
    recurrence_count: u32,
    repeats_since_accepted: u32,
    counted_empty: bool,
    new_times_count: u32,
) -> Option<LessonSuggestPlan> {
    let mut plan = [0u32; 3];
    let ok = unsafe {
        ffi::aq_bridge_lesson_suggest_plan(
            state_tag,
            recurrence_count,
            repeats_since_accepted,
            counted_empty,
            new_times_count,
            plan.as_mut_ptr(),
            plan.len(),
        )
    };
    ok.then_some(LessonSuggestPlan {
        target_is_repeats: plan[0] != 0,
        next_recurrence: plan[1],
        next_repeats: plan[2],
    })
}

pub fn lesson_decide_applies(current_state: u8, decision_state: u8) -> bool {
    unsafe { ffi::aq_bridge_lesson_decide_applies(current_state, decision_state) }
}

pub fn lesson_known_rank(is_current_text: bool, state_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_lesson_known_rank(is_current_text, state_tag) }
}

pub fn role_use_is_agent(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_role_use_is_agent(kind_tag) }
}

pub fn role_uses_overflow(total: usize) -> ListOverflowPlan {
    let mut counts = [0usize; 2];
    unsafe {
        ffi::aq_bridge_role_uses_overflow(total, counts.as_mut_ptr(), counts.len());
    }
    ListOverflowPlan {
        named: counts[0],
        more: counts[1],
    }
}

pub fn role_refuse_edit_verdict(
    by_kind_tag: u8,
    same_role_as_self: bool,
    any_assistant_use: bool,
    has_other_project_use: bool,
) -> RoleRefuseEditVerdict {
    match unsafe {
        ffi::aq_bridge_role_refuse_edit_verdict(
            by_kind_tag,
            same_role_as_self,
            any_assistant_use,
            has_other_project_use,
        )
    } {
        0 => RoleRefuseEditVerdict::Allowed,
        1 => RoleRefuseEditVerdict::SelfRole,
        2 => RoleRefuseEditVerdict::AssistantUse,
        _ => RoleRefuseEditVerdict::OtherProjectUse,
    }
}

pub fn role_check_description_trimmed(trimmed: &str) -> CharLimitVerdict {
    let b = trimmed.as_bytes();
    let mut chars = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_role_check_description_trimmed(
            b.as_ptr(),
            b.len(),
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    decode_char_limit(status, chars[0])
}

pub fn role_check_points_count(count: usize) -> bool {
    unsafe { ffi::aq_bridge_role_check_points_count(count) }
}

pub fn role_check_point_trimmed(trimmed: &str) -> bool {
    let b = trimmed.as_bytes();
    unsafe { ffi::aq_bridge_role_check_point_trimmed(b.as_ptr(), b.len()) }
}

pub fn role_check_portrait(kind_tag: u8, is_default_set: bool) -> RolePortraitVerdict {
    match unsafe { ffi::aq_bridge_role_check_portrait(kind_tag, is_default_set) } {
        0 => RolePortraitVerdict::RefuseTemplate,
        1 => RolePortraitVerdict::Keep,
        _ => RolePortraitVerdict::ClearToNone,
    }
}

pub fn closing_refuse_return(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_closing_refuse_return(kind_tag) }
}

pub fn closing_has_something_to_save(turns: u32, memory_mode_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_closing_has_something_to_save(turns, memory_mode_tag) }
}

pub fn hub_template_desc_ok(desc: &str) -> bool {
    let b = desc.as_bytes();
    unsafe { ffi::aq_bridge_hub_template_desc_ok(b.as_ptr(), b.len()) }
}

pub fn hub_utilisation_total_ms(active_ms: u64, idle_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_hub_utilisation_total_ms(active_ms, idle_ms) }
}

pub fn hub_utilisation_percent_x10(active_f: f64, total_f: f64) -> f64 {
    unsafe { ffi::aq_bridge_hub_utilisation_percent_x10(active_f, total_f) }
}

pub fn hub_template_is_exact_secret_ref(value: &str) -> bool {
    let b = value.as_bytes();
    unsafe { ffi::aq_bridge_hub_template_is_exact_secret_ref(b.as_ptr(), b.len()) }
}

// ── Batch Kova-13 (ABI v15) ──────────────────────────────────────────────────────────────────

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BugTitleStatus {
    Ok = 0,
    TooShort = 1,
    TooLong = 2,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct BugTitleVerdict {
    pub status: BugTitleStatus,
    pub char_count: usize,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BugCheckTicketVerdict {
    Ok = 0,
    Settled = 1,
    AlreadyHasTicket = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BugSettleVerdict {
    Ok = 0,
    RefuseAgentReopen = 1,
    RefuseClosedByPerson = 2,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct BugSettlePlan {
    pub verdict: BugSettleVerdict,
    pub note_required: bool,
    pub is_reopen: bool,
    pub clears_ticket: bool,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ErrorWaitingKeepAction {
    UpdateExisting = 0,
    InsertNew = 1,
    OverflowMore = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerKeepVerdict {
    Ok = 0,
    BuiltIn = 1,
    NotOwnOrLeader = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerRunVerdict {
    Ok = 0,
    BuiltIn = 1,
    NotOwnOrLeader = 2,
    NeedsUserConsent = 3,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerSelfSaveVerdict {
    Ok = 0,
    EphemeralCannotKeep = 1,
    CannotChooseRunsOn = 2,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerSaveConsentMode {
    KeepAfter = 0,
    PreserveBeforeWaits = 1,
    ForcePendingDisabled = 2,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerTemplateToken {
    NoOpen,
    UnclosedOpen { open: usize },
    ClosedPlaceholder { open: usize, close: usize },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerVarKind {
    Date,
    Time,
    Datetime,
    LaunchReason,
    Downtime,
    PayloadRoot,
    EventField { path_offset: usize },
    PayloadField { path_offset: usize },
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DefaultInsidePlan {
    NotDefault,
    KeepNameOnly { name_end: usize },
    ExpandDefault { name_end: usize, text_start: usize },
}

pub fn bug_standing_is_settled(standing_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_bug_standing_is_settled(standing_tag) }
}

pub fn bug_report_standing(state_tag: u8, has_ticket: bool, ticket_shipped: bool) -> u8 {
    unsafe { ffi::aq_bridge_bug_report_standing(state_tag, has_ticket, ticket_shipped) }
}

pub fn bug_report_met_again(
    state_tag: u8,
    has_ticket: bool,
    ticket_shipped: bool,
    decided_at_ms: Option<u64>,
    ticket_shipped_at_ms: Option<u64>,
    engine_started_at_ms: u64,
) -> u8 {
    unsafe {
        ffi::aq_bridge_bug_report_met_again(
            state_tag,
            has_ticket,
            ticket_shipped,
            decided_at_ms.is_some(),
            decided_at_ms.unwrap_or(0),
            ticket_shipped_at_ms.unwrap_or(0),
            engine_started_at_ms,
        )
    }
}

pub fn bug_report_check_ticket(standing_tag: u8, has_ticket: bool) -> BugCheckTicketVerdict {
    match unsafe { ffi::aq_bridge_bug_report_check_ticket(standing_tag, has_ticket) } {
        0 => BugCheckTicketVerdict::Ok,
        1 => BugCheckTicketVerdict::Settled,
        _ => BugCheckTicketVerdict::AlreadyHasTicket,
    }
}

pub fn bug_check_title_trimmed(trimmed: &str) -> BugTitleVerdict {
    let b = trimmed.as_bytes();
    let mut chars = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_bug_check_title_trimmed(b.as_ptr(), b.len(), chars.as_mut_ptr(), chars.len())
    };
    let status = match status {
        0 => BugTitleStatus::Ok,
        1 => BugTitleStatus::TooShort,
        _ => BugTitleStatus::TooLong,
    };
    BugTitleVerdict {
        status,
        char_count: chars[0],
    }
}

pub fn bug_check_part_trimmed(trimmed: &str, required: bool) -> CharLimitVerdict {
    let b = trimmed.as_bytes();
    let mut chars = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_bug_check_part_trimmed(
            b.as_ptr(),
            b.len(),
            required,
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    decode_char_limit(status, chars[0])
}

pub fn bug_settle_plan(
    current_state_tag: u8,
    current_standing_tag: u8,
    decided_by_person: bool,
    to_state_tag: u8,
    by_is_person: bool,
) -> BugSettlePlan {
    let mut flags = [0u8; 3];
    let verdict = unsafe {
        ffi::aq_bridge_bug_settle_plan(
            current_state_tag,
            current_standing_tag,
            decided_by_person,
            to_state_tag,
            by_is_person,
            flags.as_mut_ptr(),
            flags.len(),
        )
    };
    let verdict = match verdict {
        0 => BugSettleVerdict::Ok,
        1 => BugSettleVerdict::RefuseAgentReopen,
        _ => BugSettleVerdict::RefuseClosedByPerson,
    };
    BugSettlePlan {
        verdict,
        note_required: flags[0] != 0,
        is_reopen: flags[1] != 0,
        clears_ticket: flags[2] != 0,
    }
}

pub fn bug_error_truncate_end(message: &str) -> usize {
    let b = message.as_bytes();
    unsafe { ffi::aq_bridge_bug_error_truncate_end(b.as_ptr(), b.len()) }
}

pub fn error_kind_parse_tag(word: &str) -> Option<u8> {
    let b = word.as_bytes();
    let tag = unsafe { ffi::aq_bridge_error_kind_parse(b.as_ptr(), b.len()) };
    (tag <= 8).then_some(tag)
}

pub fn error_category_of_tag(kind_tag: u8, code: &str) -> u8 {
    let b = code.as_bytes();
    unsafe { ffi::aq_bridge_error_category_of(kind_tag, b.as_ptr(), b.len()) }
}

pub fn error_waiting_keep_action(has_existing: bool, current_len: usize) -> ErrorWaitingKeepAction {
    match unsafe { ffi::aq_bridge_error_waiting_keep_action(has_existing, current_len) } {
        0 => ErrorWaitingKeepAction::UpdateExisting,
        1 => ErrorWaitingKeepAction::InsertNew,
        _ => ErrorWaitingKeepAction::OverflowMore,
    }
}

pub fn error_waiting_drain_count(current_cases: usize, added_cases: usize) -> usize {
    unsafe { ffi::aq_bridge_error_waiting_drain_count(current_cases, added_cases) }
}

pub fn error_waiting_is_more(kind_tag: u8, place: &str) -> bool {
    let b = place.as_bytes();
    unsafe { ffi::aq_bridge_error_waiting_is_more(kind_tag, b.as_ptr(), b.len()) }
}

pub fn trigger_brings_somebody_new(has_role: bool, has_team: bool, has_board_action: bool) -> bool {
    unsafe { ffi::aq_bridge_trigger_brings_somebody_new(has_role, has_team, has_board_action) }
}

pub fn trigger_origin_is_chained(saved_by_agent: bool) -> bool {
    unsafe { ffi::aq_bridge_trigger_origin_is_chained(saved_by_agent) }
}

pub fn trigger_refuse_others_verdict(
    is_built_in: bool,
    is_own: bool,
    by_kind_tag: u8,
) -> TriggerKeepVerdict {
    match unsafe { ffi::aq_bridge_trigger_refuse_others_verdict(is_built_in, is_own, by_kind_tag) }
    {
        0 => TriggerKeepVerdict::Ok,
        1 => TriggerKeepVerdict::BuiltIn,
        _ => TriggerKeepVerdict::NotOwnOrLeader,
    }
}

pub fn trigger_refuse_run_verdict(
    is_built_in: bool,
    is_own: bool,
    by_kind_tag: u8,
    needs_consent: bool,
    brings_new: bool,
) -> TriggerRunVerdict {
    match unsafe {
        ffi::aq_bridge_trigger_refuse_run_verdict(
            is_built_in,
            is_own,
            by_kind_tag,
            needs_consent,
            brings_new,
        )
    } {
        0 => TriggerRunVerdict::Ok,
        1 => TriggerRunVerdict::BuiltIn,
        2 => TriggerRunVerdict::NotOwnOrLeader,
        _ => TriggerRunVerdict::NeedsUserConsent,
    }
}

pub fn trigger_refuse_for_itself_verdict(
    by_kind_tag: u8,
    runs_on_changed: bool,
) -> TriggerSelfSaveVerdict {
    match unsafe { ffi::aq_bridge_trigger_refuse_for_itself_verdict(by_kind_tag, runs_on_changed) }
    {
        0 => TriggerSelfSaveVerdict::Ok,
        1 => TriggerSelfSaveVerdict::EphemeralCannotKeep,
        _ => TriggerSelfSaveVerdict::CannotChooseRunsOn,
    }
}

pub fn trigger_save_consent_mode(
    needs_consent: bool,
    brings_new: bool,
    has_before: bool,
    same_as_before: bool,
    before_enabled: bool,
    after_enabled: bool,
) -> TriggerSaveConsentMode {
    match unsafe {
        ffi::aq_bridge_trigger_save_consent_mode(
            needs_consent,
            brings_new,
            has_before,
            same_as_before,
            before_enabled,
            after_enabled,
        )
    } {
        0 => TriggerSaveConsentMode::KeepAfter,
        1 => TriggerSaveConsentMode::PreserveBeforeWaits,
        _ => TriggerSaveConsentMode::ForcePendingDisabled,
    }
}

pub fn trigger_template_next_token(text: &str) -> TriggerTemplateToken {
    let b = text.as_bytes();
    let mut bounds = [0usize; 2];
    match unsafe {
        ffi::aq_bridge_trigger_template_next_token(
            b.as_ptr(),
            b.len(),
            bounds.as_mut_ptr(),
            bounds.len(),
        )
    } {
        0 => TriggerTemplateToken::NoOpen,
        1 => TriggerTemplateToken::UnclosedOpen { open: bounds[0] },
        _ => TriggerTemplateToken::ClosedPlaceholder {
            open: bounds[0],
            close: bounds[1],
        },
    }
}

pub fn trigger_var_classify(name: &str) -> TriggerVarKind {
    let b = name.as_bytes();
    let mut offset = [0usize; 1];
    match unsafe {
        ffi::aq_bridge_trigger_var_classify(b.as_ptr(), b.len(), offset.as_mut_ptr(), offset.len())
    } {
        0 => TriggerVarKind::Date,
        1 => TriggerVarKind::Time,
        2 => TriggerVarKind::Datetime,
        3 => TriggerVarKind::LaunchReason,
        4 => TriggerVarKind::Downtime,
        5 => TriggerVarKind::PayloadRoot,
        6 => TriggerVarKind::EventField {
            path_offset: offset[0],
        },
        7 => TriggerVarKind::PayloadField {
            path_offset: offset[0],
        },
        _ => TriggerVarKind::Unknown,
    }
}

pub fn trigger_event_is_unwanted(
    has_hours: bool,
    drop_outside: bool,
    open_at_arrival: bool,
) -> bool {
    unsafe { ffi::aq_bridge_trigger_event_is_unwanted(has_hours, drop_outside, open_at_arrival) }
}

pub fn trigger_bucket_is_ready(coalesce_ms: u64, min_arrived_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_trigger_bucket_is_ready(coalesce_ms, min_arrived_ms, now_ms) }
}

pub fn trigger_event_in_bucket(arrived_ms: u64, min_arrived_ms: u64, coalesce_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_trigger_event_in_bucket(arrived_ms, min_arrived_ms, coalesce_ms) }
}

pub fn assistant_needs_consent_to_give_tasks(
    by_kind_tag: u8,
    gives_tasks_without_asking: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_assistant_needs_consent_to_give_tasks(
            by_kind_tag,
            gives_tasks_without_asking,
        )
    }
}

pub fn assistant_task_is_recent(now_ms: u64, task_at_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_assistant_task_is_recent(now_ms, task_at_ms) }
}

pub fn assistant_task_free_index(given_count: usize, limit: u32) -> Option<usize> {
    let mut index = [0usize; 1];
    let blocked = unsafe {
        ffi::aq_bridge_assistant_task_free_index(
            given_count,
            limit,
            index.as_mut_ptr(),
            index.len(),
        )
    };
    blocked.then_some(index[0])
}

pub fn assistant_task_wait_minutes(at_ms: u64, now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_assistant_task_wait_minutes(at_ms, now_ms) }
}

#[allow(clippy::too_many_arguments)]
pub fn ticket_activity_tag(
    needs_worker: bool,
    running: bool,
    queued: bool,
    team_running: bool,
    open_question: bool,
    waits_for_others: bool,
    has_worker: bool,
    last_outcome_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_ticket_activity(
            needs_worker,
            running,
            queued,
            team_running,
            open_question,
            waits_for_others,
            has_worker,
            last_outcome_tag,
        )
    }
}

pub fn ticket_choice_clears_effort(
    self_has_provider: bool,
    provider_changed: bool,
    by_has_provider: bool,
    next_has_provider: bool,
    by_has_effort: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_ticket_choice_clears_effort(
            self_has_provider,
            provider_changed,
            by_has_provider,
            next_has_provider,
            by_has_effort,
        )
    }
}

pub fn ticket_choice_is_replaced(
    col_has_provider: bool,
    ticket_is_open: bool,
    col_is_open: bool,
    choices_equal: bool,
    ticket_has_effort: bool,
    col_has_effort: bool,
    efforts_equal: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_ticket_choice_is_replaced(
            col_has_provider,
            ticket_is_open,
            col_is_open,
            choices_equal,
            ticket_has_effort,
            col_has_effort,
            efforts_equal,
        )
    }
}

pub fn roadmap_shipped_within(shipped_at_ms: Option<u64>, now_ms: u64, window_ms: u64) -> bool {
    unsafe {
        ffi::aq_bridge_roadmap_shipped_within(
            shipped_at_ms.is_some(),
            shipped_at_ms.unwrap_or(0),
            now_ms,
            window_ms,
        )
    }
}

pub fn roadmap_pace_per_week(shipped_last_14_days: u64) -> f64 {
    unsafe { ffi::aq_bridge_roadmap_pace_per_week(shipped_last_14_days) }
}

pub fn roadmap_can_project_finish(open_count: u64, pace_per_week: f64) -> bool {
    unsafe { ffi::aq_bridge_roadmap_can_project_finish(open_count, pace_per_week) }
}

pub fn roadmap_saturating_add_ms(now_ms: u64, delta_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_roadmap_saturating_add_ms(now_ms, delta_ms) }
}

pub fn is_portrait_of_set(id: &str) -> bool {
    let b = id.as_bytes();
    unsafe { ffi::aq_bridge_is_portrait_of_set(b.as_ptr(), b.len()) }
}

pub fn role_section_tag(builtin: bool, category_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_role_section(builtin, category_tag) }
}

pub fn role_is_retired(builtin: bool, found_in_builtin: bool) -> bool {
    unsafe { ffi::aq_bridge_role_is_retired(builtin, found_in_builtin) }
}

pub fn role_is_offered(is_retired: bool, deleted: bool, worker_refused: bool) -> bool {
    unsafe { ffi::aq_bridge_role_is_offered(is_retired, deleted, worker_refused) }
}

pub fn folder_is_named_plain_ascii(words: &str, path: &str, home: Option<&str>) -> bool {
    let wb = words.as_bytes();
    let pb = path.as_bytes();
    let hb = home.map(str::as_bytes).unwrap_or(&[]);
    unsafe {
        ffi::aq_bridge_folder_is_named_plain_ascii(
            wb.as_ptr(),
            wb.len(),
            pb.as_ptr(),
            pb.len(),
            home.is_some(),
            hb.as_ptr(),
            hb.len(),
        )
    }
}

pub fn default_is_name_ascii(name: &str) -> bool {
    let b = name.as_bytes();
    unsafe { ffi::aq_bridge_default_is_name_ascii(b.as_ptr(), b.len()) }
}

pub fn default_classify_inside_ascii(inside: &str) -> DefaultInsidePlan {
    let b = inside.as_bytes();
    let mut bounds = [0usize; 2];
    match unsafe {
        ffi::aq_bridge_default_classify_inside_ascii(
            b.as_ptr(),
            b.len(),
            bounds.as_mut_ptr(),
            bounds.len(),
        )
    } {
        1 => DefaultInsidePlan::KeepNameOnly {
            name_end: bounds[0],
        },
        2 => DefaultInsidePlan::ExpandDefault {
            name_end: bounds[0],
            text_start: bounds[1],
        },
        _ => DefaultInsidePlan::NotDefault,
    }
}

// ── Batch Kova-14 (ABI v16): #132/#140/#141/#142 ─────────────────────────────────────────────

pub fn check_recovery_policy_valid(delays: &[u32]) -> bool {
    unsafe { ffi::aq_bridge_check_recovery_policy_valid(delays.as_ptr(), delays.len()) }
}

pub fn check_disposition_is_conclusive(disp_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_check_disposition_is_conclusive(disp_tag) }
}

pub fn check_record_classify(outcome_tag: u8, exit_code: Option<i32>) -> u8 {
    unsafe {
        ffi::aq_bridge_check_record_classify(
            outcome_tag,
            exit_code.is_some(),
            exit_code.unwrap_or(0),
        )
    }
}

pub fn check_record_passed(outcome_tag: u8, disp_tag: Option<u8>) -> bool {
    unsafe {
        ffi::aq_bridge_check_record_passed(outcome_tag, disp_tag.is_some(), disp_tag.unwrap_or(255))
    }
}

pub fn check_record_disposition_for_policy(
    has_policy: bool,
    outcome_tag: u8,
    exit_code: Option<i32>,
) -> Option<u8> {
    let tag = unsafe {
        ffi::aq_bridge_check_record_disposition_for_policy(
            has_policy,
            outcome_tag,
            exit_code.is_some(),
            exit_code.unwrap_or(0),
        )
    };
    (tag != 255).then_some(tag)
}

pub fn settle_check_record_should_hold(has_policy: bool, disp_tag: Option<u8>) -> bool {
    unsafe {
        ffi::aq_bridge_settle_check_record_should_hold(
            has_policy,
            disp_tag.is_some(),
            disp_tag.unwrap_or(255),
        )
    }
}

pub fn team_step_attempt_waits_for_person(
    waits_for_answer: bool,
    is_held: bool,
    state_tag: u8,
    waits_for_tag: Option<u8>,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_step_attempt_waits_for_person(
            waits_for_answer,
            is_held,
            state_tag,
            waits_for_tag.is_some(),
            waits_for_tag.unwrap_or(255),
        )
    }
}

pub fn incident_condition_from_held_check(disp_tag: u8, retry_scheduled: bool) -> Option<u8> {
    let tag =
        unsafe { ffi::aq_bridge_incident_condition_from_held_check(disp_tag, retry_scheduled) };
    (tag != 255).then_some(tag)
}

pub fn run_incident_id_valid(raw: &str) -> bool {
    let b = raw.as_bytes();
    unsafe { ffi::aq_bridge_run_incident_id_valid(b.as_ptr(), b.len()) }
}

pub fn run_incident_is_open(cond_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_run_incident_is_open(cond_tag) }
}

pub fn run_incident_accepts(cond_tag: u8, keys_equal: bool, cur_rev: u64, next_rev: u64) -> bool {
    unsafe { ffi::aq_bridge_run_incident_accepts(cond_tag, keys_equal, cur_rev, next_rev) }
}

pub fn run_incident_can_deliver_again(
    cond_tag: u8,
    deliveries: u32,
    last_settled_ms: Option<u64>,
    now_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_run_incident_can_deliver_again(
            cond_tag,
            deliveries,
            last_settled_ms.is_some(),
            last_settled_ms.unwrap_or(0),
            now_ms,
        )
    }
}

pub fn wake_source_flags_mask(source_tag: u8) -> u16 {
    unsafe { ffi::aq_bridge_wake_source_flags_mask(source_tag) }
}

pub fn wake_lets_queue_go(
    is_policy: bool,
    is_channel: bool,
    source_tag: u8,
    is_root: bool,
    has_released: bool,
    is_by_person: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_wake_lets_queue_go(
            is_policy,
            is_channel,
            source_tag,
            is_root,
            has_released,
            is_by_person,
        )
    }
}

pub fn wake_has_agent_go_on(
    is_policy: bool,
    is_channel: bool,
    source_tag: u8,
    is_by_person: bool,
) -> bool {
    unsafe { ffi::aq_bridge_wake_has_agent_go_on(is_policy, is_channel, source_tag, is_by_person) }
}

pub fn wake_begins_at_once(
    is_policy: bool,
    source_tag: u8,
    forced: bool,
    has_released: bool,
) -> bool {
    unsafe { ffi::aq_bridge_wake_begins_at_once(is_policy, source_tag, forced, has_released) }
}

#[allow(clippy::too_many_arguments)]
pub fn wake_is_wanted_since(
    is_policy: bool,
    is_channel: bool,
    source_tag: u8,
    is_root: bool,
    released_at_ms: Option<u64>,
    created_at_ms: u64,
    paused_at_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_wake_is_wanted_since(
            is_policy,
            is_channel,
            source_tag,
            is_root,
            released_at_ms.is_some(),
            released_at_ms.unwrap_or(0),
            created_at_ms,
            paused_at_ms,
        )
    }
}

// ── Batch Kova-15 (ABI v17) ────────────────────────────────────────────────────────────────

pub fn delegation_state_is_final(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_delegation_state_is_final(state_tag) }
}

pub fn delegation_state_is_with_delegate(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_delegation_state_is_with_delegate(state_tag) }
}

pub fn delegation_state_next_mask(state_tag: u8, side_tag: u8) -> u16 {
    unsafe { ffi::aq_bridge_delegation_state_next_mask(state_tag, side_tag) }
}

pub fn delegation_blocker_ends_by_itself(kind_tag: u8, has_ref: bool) -> bool {
    unsafe { ffi::aq_bridge_delegation_blocker_ends_by_itself(kind_tag, has_ref) }
}

pub fn epic_run_free_places(at_once: u32, taken: usize) -> usize {
    unsafe { ffi::aq_bridge_epic_run_free_places(at_once, taken) }
}

pub fn epic_run_ticket_is_whole(
    has_parts: bool,
    is_held: bool,
    is_going: bool,
    stands_tag: u8,
    has_open_part: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_epic_run_ticket_is_whole(
            has_parts,
            is_held,
            is_going,
            stands_tag,
            has_open_part,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn epic_run_next_step_kind(
    closed: bool,
    has_held_by: bool,
    open_empty: bool,
    has_whole: bool,
    has_ready: bool,
    has_place: bool,
    any_going: bool,
    has_first_reset: bool,
    only_times: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_run_next_step_kind(
            closed,
            has_held_by,
            open_empty,
            has_whole,
            has_ready,
            has_place,
            any_going,
            has_first_reset,
            only_times,
        )
    }
}

pub fn epic_run_is_next_by_itself(step_kind: u8, any_can_merge: bool) -> bool {
    unsafe { ffi::aq_bridge_epic_run_is_next_by_itself(step_kind, any_can_merge) }
}

pub fn epic_run_how_long_minutes(until_ms: u64, now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_epic_run_how_long_minutes(until_ms, now_ms) }
}

pub fn epic_ticket_activity_is_live(activity_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_epic_ticket_activity_is_live(activity_tag) }
}

pub fn epic_ticket_is_held(waits_for_answer: bool, has_inside: bool, has_outside: bool) -> bool {
    unsafe { ffi::aq_bridge_epic_ticket_is_held(waits_for_answer, has_inside, has_outside) }
}

pub fn epic_ticket_is_going(
    stands_tag: u8,
    activity_tag: u8,
    has_turn_held: bool,
    not_merged_failed: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_epic_ticket_is_going(
            stands_tag,
            activity_tag,
            has_turn_held,
            not_merged_failed,
        )
    }
}

pub fn epic_ticket_is_to_begin(stands_tag: u8, activity_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_epic_ticket_is_to_begin(stands_tag, activity_tag) }
}

pub fn epic_ticket_takes_place(stands_tag: u8, has_parts: bool, is_going: bool) -> bool {
    unsafe { ffi::aq_bridge_epic_ticket_takes_place(stands_tag, has_parts, is_going) }
}

pub fn epic_ticket_is_free(
    stands_tag: u8,
    started_too_often: bool,
    has_could_not_start: bool,
    may_try: bool,
    has_taken_back: bool,
    has_needs_word: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_epic_ticket_is_free(
            stands_tag,
            started_too_often,
            has_could_not_start,
            may_try,
            has_taken_back,
            has_needs_word,
        )
    }
}

pub fn epic_ticket_clock_holds(
    has_time: bool,
    time_has_come: bool,
    is_free: bool,
    has_limit: bool,
) -> bool {
    unsafe { ffi::aq_bridge_epic_ticket_clock_holds(has_time, time_has_come, is_free, has_limit) }
}

pub fn epic_ticket_could_start(
    locked: bool,
    has_parts: bool,
    is_held: bool,
    is_free: bool,
    clock_holds: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_epic_ticket_could_start(locked, has_parts, is_held, is_free, clock_holds)
    }
}

pub fn epic_ticket_trouble_stage1(
    is_going: bool,
    waits_for_answer: bool,
    has_turn_held: bool,
    stands_tag: u8,
    in_review_has_reviewer: bool,
    aside_parked: bool,
    has_circle: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_ticket_trouble_stage1(
            is_going,
            waits_for_answer,
            has_turn_held,
            stands_tag,
            in_review_has_reviewer,
            aside_parked,
            has_circle,
        )
    }
}

pub fn epic_ticket_trouble_stage2(
    stands_tag: u8,
    has_parts: bool,
    has_open_part: bool,
    has_waits_outside: bool,
    locked: bool,
    is_held: bool,
    clock_holds: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_ticket_trouble_stage2(
            stands_tag,
            has_parts,
            has_open_part,
            has_waits_outside,
            locked,
            is_held,
            clock_holds,
        )
    }
}

/// Canonical `Option<NeedsWord>` discriminator for `epic_ticket_trouble_queued`:
/// `None (0)`, `ManyTurns (1 -> TroubleKind::NeedsWord)`, `Consent (2 -> TroubleKind::Consent)`.
#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NeedsWordTag {
    None = 0,
    ManyTurns = 1,
    Consent = 2,
}

pub fn epic_ticket_trouble_queued(
    stands_tag: u8,
    has_taken_back: bool,
    needs_word: NeedsWordTag,
    started_too_often: bool,
    has_could_not_start: bool,
    may_try: bool,
    has_limit: bool,
) -> u8 {
    raw_epic_ticket_trouble_queued(
        stands_tag,
        has_taken_back,
        needs_word as u8,
        started_too_often,
        has_could_not_start,
        may_try,
        has_limit,
    )
}

/// Raw adversarial helper exercising `aq_bridge_epic_ticket_trouble_queued` with arbitrary
/// `needs_word_tag` values (unknown nonzero tags fail closed to `TroubleKindTag::NeedsWord = 12`).
pub fn raw_epic_ticket_trouble_queued(
    stands_tag: u8,
    has_taken_back: bool,
    needs_word_tag: u8,
    started_too_often: bool,
    has_could_not_start: bool,
    may_try: bool,
    has_limit: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_ticket_trouble_queued(
            stands_tag,
            has_taken_back,
            needs_word_tag,
            started_too_often,
            has_could_not_start,
            may_try,
            has_limit,
        )
    }
}

pub fn epic_word_is_epic_token(token: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_epic_word_is_epic_token(token.as_ptr(), token.len()) }
}

pub fn epic_word_is_mark(token: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_epic_word_is_mark(token.as_ptr(), token.len()) }
}

pub fn epic_word_is_between(token: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_epic_word_is_between(token.as_ptr(), token.len()) }
}

pub fn session_fork_begins_with(
    has_session: bool,
    provider_matches: bool,
    cannot_branch: bool,
    cuts: bool,
    has_mark: bool,
    goes_on: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_session_fork_begins_with(
            has_session,
            provider_matches,
            cannot_branch,
            cuts,
            has_mark,
            goes_on,
        )
    }
}

pub fn session_lineage_is_successor(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_session_lineage_is_successor(kind_tag) }
}

pub fn session_brief_hands_over(source_tag: u8, something_was_said: bool) -> bool {
    unsafe { ffi::aq_bridge_session_brief_hands_over(source_tag, something_was_said) }
}

pub fn session_change_is_pending(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_session_change_is_pending(state_tag) }
}

pub fn team_retry_has_fallback(has_provider: bool, has_model: bool) -> bool {
    unsafe { ffi::aq_bridge_team_retry_has_fallback(has_provider, has_model) }
}

pub fn team_node_is_accepted_by_person(kind_tag: u8, handoff_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_team_node_is_accepted_by_person(kind_tag, handoff_tag) }
}

pub fn team_node_may_repeat(
    has_policy: bool,
    trigger_matched: bool,
    attempts: usize,
    max_attempts: u32,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_node_may_repeat(has_policy, trigger_matched, attempts, max_attempts)
    }
}

pub fn team_scope_valid(scope_tag: u8, has_folder: bool, has_project: bool) -> bool {
    unsafe { ffi::aq_bridge_team_scope_valid(scope_tag, has_folder, has_project) }
}

pub fn team_run_spend_shown_cents(
    units_cents: u64,
    units_rem: u64,
    budget_cents: u32,
    partial: bool,
) -> u64 {
    unsafe {
        ffi::aq_bridge_team_run_spend_shown_cents(units_cents, units_rem, budget_cents, partial)
    }
}

pub fn team_edge_cond_specificity(mode_tag: u8, test_count: usize) -> usize {
    unsafe { ffi::aq_bridge_team_edge_cond_specificity(mode_tag, test_count) }
}

pub fn team_edge_cond_holds(mode_tag: u8, total_tests: usize, matched_tests: usize) -> bool {
    unsafe { ffi::aq_bridge_team_edge_cond_holds(mode_tag, total_tests, matched_tests) }
}

pub fn team_flag_text_bool_tag(trimmed: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_flag_text_bool_tag(trimmed.as_ptr(), trimmed.len()) }
}

pub fn team_lead_answers_covers(answers_tag: u8, node_kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_team_lead_answers_covers(answers_tag, node_kind_tag) }
}

pub fn team_lead_part_state_matches(has_part: bool, state_tag: u8, expected_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_team_lead_part_state_matches(has_part, state_tag, expected_tag) }
}

pub fn team_lead_calls_person(
    is_there: bool,
    step_goes_on: bool,
    news_tag: u8,
    since_ms: u64,
    now_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_lead_calls_person(is_there, step_goes_on, news_tag, since_ms, now_ms)
    }
}

pub fn team_lead_attempt_hides_wait(
    waits_for_answer: bool,
    has_lead: bool,
    lead_state_tag: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_lead_attempt_hides_wait(waits_for_answer, has_lead, lead_state_tag)
    }
}

pub fn team_lead_run_appears_running(run_state_tag: u8, has_standing_step: bool) -> bool {
    unsafe { ffi::aq_bridge_team_lead_run_appears_running(run_state_tag, has_standing_step) }
}

pub fn team_lint_header_flags(
    name_blank: bool,
    has_budget: bool,
    budget_cents: u32,
    max_cycles: u32,
    extra_cycles: u32,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_lint_header_flags(
            name_blank,
            has_budget,
            budget_cents,
            max_cycles,
            extra_cycles,
        )
    }
}

pub fn team_lint_edge_flags(
    from_valid: bool,
    to_valid: bool,
    to_is_start: bool,
    self_loop: bool,
) -> u8 {
    unsafe { ffi::aq_bridge_team_lint_edge_flags(from_valid, to_valid, to_is_start, self_loop) }
}

pub fn team_lint_start_outgoing_ok(outgoing_count: usize, first_has_condition: bool) -> bool {
    unsafe { ffi::aq_bridge_team_lint_start_outgoing_ok(outgoing_count, first_has_condition) }
}

pub fn team_lint_retry_policy_valid(
    max_attempts: u32,
    has_triggers: bool,
    check_failed_without_check: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_lint_retry_policy_valid(
            max_attempts,
            has_triggers,
            check_failed_without_check,
        )
    }
}

pub fn team_lint_assigns_branches_valid(assigns_branches: bool, open_edge_count: usize) -> bool {
    unsafe { ffi::aq_bridge_team_lint_assigns_branches_valid(assigns_branches, open_edge_count) }
}

pub fn team_warn_unreachable(has_reachable: bool, node_kind_tag: u8, is_reachable: bool) -> bool {
    unsafe { ffi::aq_bridge_team_warn_unreachable(has_reachable, node_kind_tag, is_reachable) }
}

pub fn team_warn_no_fallback(conditional_count: usize, open_count: usize) -> bool {
    unsafe { ffi::aq_bridge_team_warn_no_fallback(conditional_count, open_count) }
}

pub fn team_warn_shared_tree_needed(writer_slot_count: usize) -> bool {
    unsafe { ffi::aq_bridge_team_warn_shared_tree_needed(writer_slot_count) }
}

pub fn team_flag_command_kind(kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_flag_command_kind(kind.as_ptr(), kind.len()) }
}

pub fn notice_utf16_len_verdict(utf16_len: usize) -> u8 {
    unsafe { ffi::aq_bridge_notice_utf16_len_verdict(utf16_len) }
}

pub fn notice_place_group(place_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_notice_place_group(place_tag) }
}

pub fn notice_is_too_long(has_since: bool, since_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_notice_is_too_long(has_since, since_ms, now_ms) }
}

pub fn notice_should_bundle(count: usize) -> bool {
    unsafe { ffi::aq_bridge_notice_should_bundle(count) }
}

pub fn notice_waiting_action(
    is_first_look: bool,
    telling_tag: u8,
    is_too_long_unheard: bool,
    is_heard: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_notice_waiting_action(
            is_first_look,
            telling_tag,
            is_too_long_unheard,
            is_heard,
        )
    }
}

pub fn notice_sound_is_heard(sound_tag: u8, kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_notice_sound_is_heard(sound_tag, kind_tag) }
}

pub fn notice_setting_key_tag(key: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_notice_setting_key_tag(key.as_ptr(), key.len()) }
}

pub fn notice_percents_first_invalid(percents: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_notice_percents_first_invalid(percents.as_ptr(), percents.len()) }
}

pub fn notice_quiet_days_first_invalid(days: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_notice_quiet_days_first_invalid(days.as_ptr(), days.len()) }
}

pub fn notice_rules_is_quiet(when_tag: u8, focus: bool, in_quiet_hours: bool) -> bool {
    unsafe { ffi::aq_bridge_notice_rules_is_quiet(when_tag, focus, in_quiet_hours) }
}

pub fn notice_rules_announce(
    kind_tag: u8,
    kind_is_on: bool,
    questions_pass: bool,
    is_quiet: bool,
) -> bool {
    unsafe { ffi::aq_bridge_notice_rules_announce(kind_tag, kind_is_on, questions_pass, is_quiet) }
}

pub fn setup_hex_nibble(b: u8) -> u8 {
    unsafe { ffi::aq_bridge_setup_hex_nibble(b) }
}

pub fn setup_encoded_path_key_valid(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_setup_encoded_path_key_valid(key.as_ptr(), key.len()) }
}

pub fn setup_fingerprint_is_comparable_leaf(
    kind_tag: u8,
    has_digest: bool,
    has_unsupported: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_setup_fingerprint_is_comparable_leaf(kind_tag, has_digest, has_unsupported)
    }
}

#[allow(clippy::too_many_arguments)]
pub fn setup_provenance_is_clear(
    has_hold: bool,
    writer_epoch_open: bool,
    undecided_count: usize,
    retained_originals_count: usize,
    legacy_unknown: bool,
    corrupt_ledger: bool,
    unknown_reason_count: usize,
    custody_count: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_setup_provenance_is_clear(
            has_hold,
            writer_epoch_open,
            undecided_count,
            retained_originals_count,
            legacy_unknown,
            corrupt_ledger,
            unknown_reason_count,
            custody_count,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn setup_ledger_is_fresh_clean(
    fresh_never_started: bool,
    writer_epoch_open: bool,
    legacy_unknown: bool,
    legacy_untagged_empty: bool,
    is_corrupt: bool,
    unknown_reason_count: usize,
    entry_count: usize,
    custody_count: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_setup_ledger_is_fresh_clean(
            fresh_never_started,
            writer_epoch_open,
            legacy_unknown,
            legacy_untagged_empty,
            is_corrupt,
            unknown_reason_count,
            entry_count,
            custody_count,
        )
    }
}

pub fn setup_ledger_entry_blocks(kind_tag: u8, retained_original: bool) -> bool {
    unsafe { ffi::aq_bridge_setup_ledger_entry_blocks(kind_tag, retained_original) }
}

pub fn setup_ledger_has_hold(
    undecided_count: usize,
    retained_originals_count: usize,
    legacy_unknown: bool,
    legacy_untagged_empty: bool,
    is_corrupt: bool,
    unknown_reason_count: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_setup_ledger_has_hold(
            undecided_count,
            retained_originals_count,
            legacy_unknown,
            legacy_untagged_empty,
            is_corrupt,
            unknown_reason_count,
        )
    }
}

pub fn backlog_queued_is_ready(
    has_held_by: bool,
    locked: bool,
    started_too_often: bool,
    has_could_not_start: bool,
    has_parts: bool,
    has_waiting_epic: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_backlog_queued_is_ready(
            has_held_by,
            locked,
            started_too_often,
            has_could_not_start,
            has_parts,
            has_waiting_epic,
        )
    }
}

pub fn backlog_epic_column_action(slug: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_backlog_epic_column_action(slug.as_ptr(), slug.len()) }
}

pub fn backlog_why_not_next(
    has_blocked: bool,
    has_locked: bool,
    has_waiting_epics: bool,
    has_started_too_often: bool,
    has_could_not_start: bool,
    has_split: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_why_not_next(
            has_blocked,
            has_locked,
            has_waiting_epics,
            has_started_too_often,
            has_could_not_start,
            has_split,
        )
    }
}

pub fn backlog_responsible_role(
    is_in_review: bool,
    starts_work: bool,
    has_reviewer: bool,
    has_worker: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_responsible_role(is_in_review, starts_work, has_reviewer, has_worker)
    }
}

pub fn trigger_kind_waits_for_events(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_kind_waits_for_events(kind_tag) }
}

pub fn trigger_is_over(kind_tag: u8, is_once: bool, has_next_run: bool) -> bool {
    unsafe { ffi::aq_bridge_trigger_is_over(kind_tag, is_once, has_next_run) }
}

pub fn trigger_is_for_assistant(scope_tag: u8, exec_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_is_for_assistant(scope_tag, exec_tag) }
}

pub fn trigger_starts_agent(
    is_assistant: bool,
    has_agent: bool,
    has_role: bool,
    targets_coordinator: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_starts_agent(is_assistant, has_agent, has_role, targets_coordinator)
    }
}

pub fn trigger_stands_still(
    has_paused: bool,
    has_resumed: bool,
    resumed_at_ms: u64,
    at_ms: u64,
) -> u8 {
    unsafe { ffi::aq_bridge_trigger_stands_still(has_paused, has_resumed, resumed_at_ms, at_ms) }
}

pub fn trigger_reads_foreign_text(kind_tag: u8, is_idea_arrival: bool) -> bool {
    unsafe { ffi::aq_bridge_trigger_reads_foreign_text(kind_tag, is_idea_arrival) }
}

pub fn trigger_built_in_parse(word: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_trigger_built_in_parse(word.as_ptr(), word.len()) }
}

pub fn trigger_built_in_field_editable(field: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_trigger_built_in_field_editable(field.as_ptr(), field.len()) }
}

pub fn trigger_filter_operator(word: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_trigger_filter_operator(word.as_ptr(), word.len()) }
}

pub fn trigger_filter_joint(quoted: bool, word: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_trigger_filter_joint(quoted, word.as_ptr(), word.len()) }
}

pub fn trigger_filter_missing_holds(op_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_filter_missing_holds(op_tag) }
}

pub fn mcp_key_is_private_extra(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_mcp_key_is_private_extra(name.as_ptr(), name.len()) }
}

pub fn mcp_server_name_check(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_mcp_server_name_check(name.as_ptr(), name.len()) }
}

pub fn mcp_is_shell_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_mcp_is_shell_name(name.as_ptr(), name.len()) }
}

pub fn mcp_is_http_header_valid(name: &[u8], value: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_mcp_is_http_header_valid(
            name.as_ptr(),
            name.len(),
            value.as_ptr(),
            value.len(),
        )
    }
}

pub fn mcp_is_http_url_valid(url: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_mcp_is_http_url_valid(url.as_ptr(), url.len()) }
}

pub fn mcp_transport_kind(has_kind: bool, kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_mcp_transport_kind(has_kind, kind.as_ptr(), kind.len()) }
}

pub fn knowledge_is_windows_drive_path(path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_knowledge_is_windows_drive_path(path.as_ptr(), path.len()) }
}

pub fn knowledge_working_dir_check(trimmed: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_knowledge_working_dir_check(trimmed.as_ptr(), trimmed.len()) }
}

pub fn lesson_review_line_valid(trimmed_chars: usize, has_newline: bool) -> bool {
    unsafe { ffi::aq_bridge_lesson_review_line_valid(trimmed_chars, has_newline) }
}

pub fn lesson_review_index_in_bounds(index: usize, count: usize) -> bool {
    unsafe { ffi::aq_bridge_lesson_review_index_in_bounds(index, count) }
}

pub fn lesson_review_count_exceeds(there: usize, most: usize) -> bool {
    unsafe { ffi::aq_bridge_lesson_review_count_exceeds(there, most) }
}

pub fn ops_code_is_one_of_two(behind: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_code_is_one_of_two(behind.as_ptr(), behind.len()) }
}

pub fn ops_code_end_of_text(rest: &[u8], quote: u8, is_of_json: bool) -> usize {
    unsafe { ffi::aq_bridge_ops_code_end_of_text(rest.as_ptr(), rest.len(), quote, is_of_json) }
}

pub fn ops_code_is_prefix_word(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_code_is_prefix_word(word.as_ptr(), word.len()) }
}

pub fn ops_code_is_with_digits_word(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_code_is_with_digits_word(word.as_ptr(), word.len()) }
}

pub fn ops_cut_is_paired_key_word(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_cut_is_paired_key_word(word.as_ptr(), word.len()) }
}

pub fn ops_cut_has_sealed_token(text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_cut_has_sealed_token(text.as_ptr(), text.len()) }
}

pub fn ops_cut_is_card_digits_long(digits: usize) -> bool {
    unsafe { ffi::aq_bridge_ops_cut_is_card_digits_long(digits) }
}

pub fn ops_key_block_is_header(line: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_key_block_is_header(line.as_ptr(), line.len()) }
}

pub fn ops_key_block_is_key_byte(b: u8) -> bool {
    unsafe { ffi::aq_bridge_ops_key_block_is_key_byte(b) }
}

pub fn ops_key_block_find_dashes(text: &[u8], from: usize, to: usize) -> usize {
    unsafe { ffi::aq_bridge_ops_key_block_find_dashes(text.as_ptr(), text.len(), from, to) }
}

pub fn ops_key_block_find_end_marker(text: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_ops_key_block_find_end_marker(text.as_ptr(), text.len()) }
}

pub fn ops_named_is_value(text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_named_is_value(text.as_ptr(), text.len()) }
}

pub fn ops_named_is_nothing_word(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_named_is_nothing_word(word.as_ptr(), word.len()) }
}

pub fn ops_named_is_number_token(bare: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_named_is_number_token(bare.as_ptr(), bare.len()) }
}

pub fn ops_named_is_simple_placeholder(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_named_is_simple_placeholder(value.as_ptr(), value.len()) }
}

pub fn ops_telling_is_authorization(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_telling_is_authorization(name.as_ptr(), name.len()) }
}

pub fn ops_telling_has_random_run(line: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_telling_has_random_run(line.as_ptr(), line.len()) }
}

pub fn ops_telling_looks_random(line: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_telling_looks_random(line.as_ptr(), line.len()) }
}

pub fn ops_telling_has_login(line: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ops_telling_has_login(line.as_ptr(), line.len()) }
}

pub fn wake_batch_is_agent_mail(source_tag: u8, is_agent_sender_with_id: bool) -> bool {
    unsafe { ffi::aq_bridge_wake_batch_is_agent_mail(source_tag, is_agent_sender_with_id) }
}

pub fn wake_batch_report_deadline(
    has_first: bool,
    first_created_ms: u64,
    now_ms: u64,
    len: usize,
    any_disqualifying: bool,
) -> u64 {
    unsafe {
        ffi::aq_bridge_wake_batch_report_deadline(
            has_first,
            first_created_ms,
            now_ms,
            len,
            any_disqualifying,
        )
    }
}

pub fn wake_batch_origin_is_root(is_policy: bool, is_channel: bool, is_root: bool) -> bool {
    unsafe { ffi::aq_bridge_wake_batch_origin_is_root(is_policy, is_channel, is_root) }
}

pub fn wake_batch_past_stop_goes_along(
    forced: bool,
    source_tag: u8,
    wake_names_work: bool,
    first_names_work: bool,
    is_other_work: bool,
    first_is_team_msg: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_wake_batch_past_stop_goes_along(
            forced,
            source_tag,
            wake_names_work,
            first_names_work,
            is_other_work,
            first_is_team_msg,
        )
    }
}

pub fn project_folder_claim_strength(is_open: bool, same_folder: bool, same_path: bool) -> u8 {
    unsafe { ffi::aq_bridge_project_folder_claim_strength(is_open, same_folder, same_path) }
}

pub fn project_returns_paused(
    was_paused: bool,
    queued: u32,
    team_runs: u32,
    triggers: u32,
) -> bool {
    unsafe { ffi::aq_bridge_project_returns_paused(was_paused, queued, team_runs, triggers) }
}

pub fn kept_out_contains_not_kept(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_kept_out_contains_not_kept(value.as_ptr(), value.len()) }
}

pub fn kept_out_is_variable_field(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_kept_out_is_variable_field(name.as_ptr(), name.len()) }
}

pub fn kept_out_server_field_action(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_kept_out_server_field_action(name.as_ptr(), name.len()) }
}

// ── Batch Kova-16 (ABI v19 — 25 unmigrated aq-core files + Ticket #143 AG-144) ──────────────

/// Ticket #143 / AG-144: true iff `kind` may display a single backlog ticket on its card.
pub fn agent_ticket_kind_allows_card(kind: AgentKind) -> bool {
    unsafe { ffi::aq_bridge_agent_ticket_kind_allows_card(kind as u8) }
}

/// Raw tag entry point for `agent_ticket_kind_allows_card` (invalid tags fail closed to `false`).
pub fn raw_agent_ticket_kind_allows_card(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_agent_ticket_kind_allows_card(kind_tag) }
}

/// Ticket #143 / AG-144: `ticket_of_agent` source selector gated by `AgentKind`.
/// Excludes `ProjectOrchestrator` and `PersonalAssistant` unconditionally.
#[allow(clippy::too_many_arguments)]
pub fn select_agent_ticket_source_for_kind(
    kind: AgentKind,
    has_unfinished_taken: bool,
    has_turn: bool,
    turn_is_running: bool,
    turn_has_ticket: bool,
    turn_with_another: bool,
    has_made_for: bool,
    made_for_with_another: bool,
) -> AgentTicketSource {
    raw_select_agent_ticket_source_for_kind(
        kind as u8,
        has_unfinished_taken,
        has_turn,
        turn_is_running,
        turn_has_ticket,
        turn_with_another,
        has_made_for,
        made_for_with_another,
    )
}

/// Raw tag entry point for `select_agent_ticket_source_for_kind`.
#[allow(clippy::too_many_arguments)]
pub fn raw_select_agent_ticket_source_for_kind(
    kind_tag: u8,
    has_unfinished_taken: bool,
    has_turn: bool,
    turn_is_running: bool,
    turn_has_ticket: bool,
    turn_with_another: bool,
    has_made_for: bool,
    made_for_with_another: bool,
) -> AgentTicketSource {
    match unsafe {
        ffi::aq_bridge_select_agent_ticket_source_for_kind(
            kind_tag,
            has_unfinished_taken,
            has_turn,
            turn_is_running,
            turn_has_ticket,
            turn_with_another,
            has_made_for,
            made_for_with_another,
        )
    } {
        1 => AgentTicketSource::Taken,
        2 => AgentTicketSource::Turn,
        3 => AgentTicketSource::MadeFor,
        _ => AgentTicketSource::None,
    }
}

pub fn agent_ticket_part(in_review: bool, reviewer_matches_principal: bool) -> u8 {
    unsafe { ffi::aq_bridge_agent_ticket_part(in_review, reviewer_matches_principal) }
}

pub fn ids_prefixed_kind(id: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_ids_prefixed_kind(id.as_ptr(), id.len()) }
}

pub fn ids_is_uuid_shape(s: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_ids_is_uuid_shape(s.as_ptr(), s.len()) }
}

pub fn ids_has_prefixed_uuid(id: &[u8], prefix: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_ids_has_prefixed_uuid(id.as_ptr(), id.len(), prefix.as_ptr(), prefix.len())
    }
}

pub fn lifecycle_is_at_work(
    active_executions: usize,
    queued_tasks: usize,
    running_commands: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_lifecycle_is_at_work(active_executions, queued_tasks, running_commands)
    }
}

pub fn lifecycle_has_pending_work(
    active_executions: usize,
    queued_tasks: usize,
    running_commands: usize,
    pending_decisions: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_lifecycle_has_pending_work(
            active_executions,
            queued_tasks,
            running_commands,
            pending_decisions,
        )
    }
}

pub fn lifecycle_is_heard_at_work(
    active_executions: usize,
    silent: usize,
    queued_tasks: usize,
    epics_in_work: usize,
    running_commands: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_lifecycle_is_heard_at_work(
            active_executions,
            silent,
            queued_tasks,
            epics_in_work,
            running_commands,
        )
    }
}

pub fn lifecycle_client_is_alive(connected: bool, now_ms: u64, last_seen_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_lifecycle_client_is_alive(connected, now_ms, last_seen_ms) }
}

pub fn lifecycle_grace_deadline_ms(now_ms: u64, idle_grace_secs: u64) -> u64 {
    unsafe { ffi::aq_bridge_lifecycle_grace_deadline_ms(now_ms, idle_grace_secs) }
}

pub fn lifecycle_should_start_grace(
    clients_empty: bool,
    background_mode: bool,
    phase_tag: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_lifecycle_should_start_grace(clients_empty, background_mode, phase_tag)
    }
}

pub fn lifecycle_request_stop_allowed(has_pending_work: bool, confirm_active: bool) -> bool {
    unsafe { ffi::aq_bridge_lifecycle_request_stop_allowed(has_pending_work, confirm_active) }
}

/// Evaluates one `LifecycleStateMachine::on_tick` step.
/// Returns `Some((next_phase, waiting_action, should_exit, next_deadline_ms))` when `phase_tag <= 2`.
#[allow(clippy::too_many_arguments)]
pub fn lifecycle_tick_eval(
    phase_tag: u8,
    clients_empty: bool,
    background_mode: bool,
    deadline_ms: Option<u64>,
    now_ms: u64,
    idle_grace_secs: u64,
    active_executions: usize,
    queued_tasks: usize,
    running_commands: usize,
) -> Option<(u8, u8, bool, Option<u64>)> {
    let mut out_u8 = [0u8; 4];
    let mut out_dl = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_lifecycle_tick_eval(
            phase_tag,
            clients_empty,
            background_mode,
            deadline_ms.is_some(),
            deadline_ms.unwrap_or(0),
            now_ms,
            idle_grace_secs,
            active_executions,
            queued_tasks,
            running_commands,
            out_u8.as_mut_ptr(),
            out_u8.len(),
            out_dl.as_mut_ptr(),
            out_dl.len(),
        )
    };
    if !ok {
        return None;
    }
    let next_dl = if out_u8[3] != 0 {
        Some(out_dl[0])
    } else {
        None
    };
    Some((out_u8[0], out_u8[1], out_u8[2] != 0, next_dl))
}

pub fn scope_kind_from_str(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_scope_kind_from_str(raw.as_ptr(), raw.len()) }
}

pub fn scope_ref_parse_valid(kind_tag: u8, trimmed_id_len: usize) -> bool {
    unsafe { ffi::aq_bridge_scope_ref_parse_valid(kind_tag, trimmed_id_len) }
}

pub fn scope_chain_entry_matches(entry_kind: u8, query_kind: u8, ids_equal: bool) -> bool {
    unsafe { ffi::aq_bridge_scope_chain_entry_matches(entry_kind, query_kind, ids_equal) }
}

pub fn scope_folder_step_verdict(path_len: usize, in_path: bool, exists: bool) -> u8 {
    unsafe { ffi::aq_bridge_scope_folder_step_verdict(path_len, in_path, exists) }
}

pub fn scope_folder_walk_check(
    start_idx: usize,
    parent_idx: &[usize],
    has_parent: &[bool],
    node_exists: &[bool],
) -> u8 {
    unsafe {
        ffi::aq_bridge_scope_folder_walk_check(
            start_idx,
            parent_idx.as_ptr(),
            parent_idx.len(),
            has_parent.as_ptr(),
            has_parent.len(),
            node_exists.as_ptr(),
            node_exists.len(),
        )
    }
}

pub fn decision_state_from_str(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_decision_state_from_str(s.as_ptr(), s.len()) }
}

pub fn decision_state_is_open(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_decision_state_is_open(state_tag) }
}

pub fn decision_kind_from_str(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_decision_kind_from_str(s.as_ptr(), s.len()) }
}

pub fn decision_reply_state(reply_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_decision_reply_state(reply_tag) }
}

pub fn decision_reply_is_approve(
    reply_tag: u8,
    option_count: usize,
    first_is_approve: bool,
) -> bool {
    unsafe { ffi::aq_bridge_decision_reply_is_approve(reply_tag, option_count, first_is_approve) }
}

pub fn decision_check_reply(
    kind_tag: u8,
    multi_select: bool,
    reply_tag: u8,
    option_count: usize,
    all_options_known: bool,
    has_text: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_decision_check_reply(
            kind_tag,
            multi_select,
            reply_tag,
            option_count,
            all_options_known,
            has_text,
        )
    }
}

pub fn question_batch_count_valid(count: usize) -> bool {
    unsafe { ffi::aq_bridge_question_batch_count_valid(count) }
}

pub fn question_check_spec(
    prompt_nonempty: bool,
    option_count: usize,
    multi_select: bool,
    recommended_count: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_question_check_spec(
            prompt_nonempty,
            option_count,
            multi_select,
            recommended_count,
        )
    }
}

pub fn question_position_of_words_ascii(text: &[u8], words: &[u8]) -> usize {
    unsafe {
        ffi::aq_bridge_question_position_of_words_ascii(
            text.as_ptr(),
            text.len(),
            words.as_ptr(),
            words.len(),
        )
    }
}

pub fn delegation_side_of(
    has_agent: bool,
    is_issuer: bool,
    is_assignee: bool,
    state_tag: u8,
) -> u8 {
    unsafe { ffi::aq_bridge_delegation_side_of(has_agent, is_issuer, is_assignee, state_tag) }
}

#[allow(clippy::too_many_arguments)]
pub fn delegation_check_step(
    cur_state: u8,
    side_tag: u8,
    note_chars: usize,
    has_next: bool,
    next_state: u8,
    has_note: bool,
    has_blocked_on: bool,
    has_result: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_delegation_check_step(
            cur_state,
            side_tag,
            note_chars,
            has_next,
            next_state,
            has_note,
            has_blocked_on,
            has_result,
        )
    }
}

pub fn delegation_check_blocker(
    kind_tag: u8,
    has_ref: bool,
    has_note: bool,
    note_chars: usize,
) -> u8 {
    unsafe { ffi::aq_bridge_delegation_check_blocker(kind_tag, has_ref, has_note, note_chars) }
}

pub fn delegation_check_result_meta(
    has_outcome: bool,
    summary_blank: bool,
    summary_chars: usize,
    evidence_len: usize,
    decisions_len: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_delegation_check_result_meta(
            has_outcome,
            summary_blank,
            summary_chars,
            evidence_len,
            decisions_len,
        )
    }
}

pub fn delegation_check_texts_meta(
    title_blank: bool,
    title_chars: usize,
    brief_blank: bool,
    brief_chars: usize,
    criteria_len: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_delegation_check_texts_meta(
            title_blank,
            title_chars,
            brief_blank,
            brief_chars,
            criteria_len,
        )
    }
}

pub fn delegation_moved_attempt_count(
    cur_state: u8,
    has_next: bool,
    next_state: u8,
    attempt_count: u32,
) -> u32 {
    unsafe {
        ffi::aq_bridge_delegation_moved_attempt_count(
            cur_state,
            has_next,
            next_state,
            attempt_count,
        )
    }
}

pub fn delegation_moved_keeps_prev_result(
    has_step_result: bool,
    has_next: bool,
    next_state: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_delegation_moved_keeps_prev_result(has_step_result, has_next, next_state)
    }
}

pub fn hidden_value_min_chars_ok(trimmed_chars: usize) -> bool {
    unsafe { ffi::aq_bridge_hidden_value_min_chars_ok(trimmed_chars) }
}

pub fn hidden_value_cut_off_is_told(covered: usize, held_len: usize) -> bool {
    unsafe { ffi::aq_bridge_hidden_value_cut_off_is_told(covered, held_len) }
}

pub fn hidden_value_next_covered(at: usize, end: usize) -> usize {
    unsafe { ffi::aq_bridge_hidden_value_next_covered(at, end) }
}

pub fn hidden_value_may_begin_at_single(text: &[u8], needle: &[u8]) -> usize {
    unsafe {
        ffi::aq_bridge_hidden_value_may_begin_at_single(
            text.as_ptr(),
            text.len(),
            needle.as_ptr(),
            needle.len(),
        )
    }
}

pub fn error_words_is_choice(words: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_error_words_is_choice(words.as_ptr(), words.len()) }
}

pub fn error_words_classify_said(trimmed: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_error_words_classify_said(trimmed.as_ptr(), trimmed.len()) }
}

pub fn error_words_shape_fits(shape_chars: usize, word_chars: usize) -> bool {
    unsafe { ffi::aq_bridge_error_words_shape_fits(shape_chars, word_chars) }
}

pub fn error_words_shortened_needs_ellipsis(char_count: usize, most: usize) -> bool {
    unsafe { ffi::aq_bridge_error_words_shortened_needs_ellipsis(char_count, most) }
}

pub fn error_words_quote_closer(cp: u32, in_word: bool) -> u32 {
    unsafe { ffi::aq_bridge_error_words_quote_closer(cp, in_word) }
}

pub fn error_words_is_home_usable(home_len: usize) -> bool {
    unsafe { ffi::aq_bridge_error_words_is_home_usable(home_len) }
}

pub fn error_words_is_of_this_time_cp(cp: u32, is_unicode_numeric: bool) -> bool {
    unsafe { ffi::aq_bridge_error_words_is_of_this_time_cp(cp, is_unicode_numeric) }
}

pub fn pricing_match_from_str(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_pricing_match_from_str(s.as_ptr(), s.len()) }
}

pub fn pricing_asked_tokens(input: u64, cache_read: u64, cache_write: u64) -> u64 {
    unsafe { ffi::aq_bridge_pricing_asked_tokens(input, cache_read, cache_write) }
}

pub fn pricing_total_tokens(
    input: u64,
    output: u64,
    cache_read: u64,
    cache_write: u64,
    reasoning: u64,
) -> u64 {
    unsafe {
        ffi::aq_bridge_pricing_total_tokens(input, output, cache_read, cache_write, reasoning)
    }
}

pub fn pricing_normalize_codex_input(raw_input: u64, cached_input: u64, cache_write: u64) -> u64 {
    unsafe { ffi::aq_bridge_pricing_normalize_codex_input(raw_input, cached_input, cache_write) }
}

pub fn pricing_normalize_codex_output(raw_output: u64, reasoning_output: u64) -> u64 {
    unsafe { ffi::aq_bridge_pricing_normalize_codex_output(raw_output, reasoning_output) }
}

pub fn pricing_strip_day_suffix_len(name: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_pricing_strip_day_suffix_len(name.as_ptr(), name.len()) }
}

pub fn pricing_strip_effort_suffix_len(name: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_pricing_strip_effort_suffix_len(name.as_ptr(), name.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn pricing_compute_tier(
    has_reported: bool,
    reported_valid: bool,
    has_row: bool,
    has_long: bool,
    above_tokens: u64,
    asked_tokens: u64,
    has_largest: bool,
    largest_tokens: u64,
) -> u8 {
    unsafe {
        ffi::aq_bridge_pricing_compute_tier(
            has_reported,
            reported_valid,
            has_row,
            has_long,
            above_tokens,
            asked_tokens,
            has_largest,
            largest_tokens,
        )
    }
}

/// `quota_window_label` planner returning `(kind_tag, count)`.
pub fn quota_window_label_plan(minutes: u64) -> (u8, u64) {
    let mut out = [0u64; 1];
    let tag =
        unsafe { ffi::aq_bridge_quota_window_label_plan(minutes, out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn quota_window_is_still_on(has_reset: bool, resets_at_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_quota_window_is_still_on(has_reset, resets_at_ms, now_ms) }
}

/// `QuotaWindow::duration_ms` with checked minute conversion and `window_kind` fallback.
pub fn quota_window_duration_ms(minutes: Option<u64>, kind_tag: Option<u8>) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_quota_window_duration_ms(
            minutes.is_some(),
            minutes.unwrap_or(0),
            kind_tag.is_some(),
            kind_tag.unwrap_or(255),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

/// `QuotaWindow::window_start_ms`.
pub fn quota_window_start_ms(
    starts_at_ms: Option<u64>,
    resets_at_ms: Option<u64>,
    now_ms: u64,
    dur_ms: Option<u64>,
) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_quota_window_start_ms(
            starts_at_ms.is_some(),
            starts_at_ms.unwrap_or(0),
            resets_at_ms.is_some(),
            resets_at_ms.unwrap_or(0),
            now_ms,
            dur_ms.is_some(),
            dur_ms.unwrap_or(0),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

pub fn quota_window_claude_family(text: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_quota_window_claude_family(text.as_ptr(), text.len()) }
}

pub fn quota_window_refusal_rank(
    needle: &[u8],
    has_group_id: bool,
    group_id: &[u8],
    has_scope: bool,
    scope: &[u8],
    provider: &[u8],
) -> u8 {
    unsafe {
        ffi::aq_bridge_quota_window_refusal_rank(
            needle.as_ptr(),
            needle.len(),
            has_group_id,
            group_id.as_ptr(),
            group_id.len(),
            has_scope,
            scope.as_ptr(),
            scope.len(),
            provider.as_ptr(),
            provider.len(),
        )
    }
}

pub fn quota_window_plan_kind_rank(has_kind: bool, kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_quota_window_plan_kind_rank(has_kind, kind_tag) }
}

pub fn quota_window_compare_priority(
    a_used_up: bool,
    a_for_plan: bool,
    a_pct_cmp_b: i8,
    a_dur_ms: u64,
    b_used_up: bool,
    b_for_plan: bool,
    b_dur_ms: u64,
) -> i8 {
    unsafe {
        ffi::aq_bridge_quota_window_compare_priority(
            a_used_up,
            a_for_plan,
            a_pct_cmp_b,
            a_dur_ms,
            b_used_up,
            b_for_plan,
            b_dur_ms,
        )
    }
}

/// `triggers/schedule.rs::local_minute`: returns `Some((weekday 0..=6, minute_of_day 0..=1439))`.
pub fn schedule_local_minute(now_ms: u64, offset_secs: i64) -> Option<(u8, u16)> {
    let mut out = [0u32; 2];
    let ok = unsafe {
        ffi::aq_bridge_schedule_local_minute(now_ms, offset_secs, out.as_mut_ptr(), out.len())
    };
    ok.then_some((out[0] as u8, out[1] as u16))
}

pub fn schedule_local_ms(now_ms: u64, offset_secs: i64) -> u64 {
    unsafe { ffi::aq_bridge_schedule_local_ms(now_ms, offset_secs) }
}

/// `following_schedule_run` for `ScheduleFrequency::Minutes`.
pub fn schedule_following_minutes_run(every: u32, slot_ms: u64, now_ms: u64) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_schedule_following_minutes_run(
            every,
            slot_ms,
            now_ms,
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

/// `next_schedule_run` for `ScheduleFrequency::Minutes`.
pub fn schedule_next_minutes_run(every: u32, after_ms: u64) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_schedule_next_minutes_run(every, after_ms, out.as_mut_ptr(), out.len())
    };
    ok.then_some(out[0])
}

pub fn schedule_runs_on_day_weekly(day: i64, weekday_mask: u8) -> bool {
    unsafe { ffi::aq_bridge_schedule_runs_on_day_weekly(day, weekday_mask) }
}

pub fn schedule_runs_on_day_monthly(day: i64, day_of_month: u8) -> bool {
    unsafe { ffi::aq_bridge_schedule_runs_on_day_monthly(day, day_of_month) }
}

pub fn schedule_minute_floor_ms(at_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_schedule_minute_floor_ms(at_ms) }
}

pub fn schedule_nearest_pick_before(
    minute_ms: u64,
    run_ms: u64,
    has_later: bool,
    later_ms: u64,
) -> bool {
    unsafe { ffi::aq_bridge_schedule_nearest_pick_before(minute_ms, run_ms, has_later, later_ms) }
}

/// Single-slot `usage.rs::join_tokens` (`mode 0 = saturating_add`, `mode 1 = max`).
pub fn usage_join_opt_u64(mode: u8, a: Option<u64>, b: Option<u64>) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_usage_join_opt_u64(
            mode,
            a.is_some(),
            a.unwrap_or(0),
            b.is_some(),
            b.unwrap_or(0),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

/// C-1 `UsageStats::context_use` percent.
pub fn usage_context_percent(used_tokens: u64, window_tokens: Option<u64>) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_usage_context_percent(
            used_tokens,
            window_tokens.is_some(),
            window_tokens.unwrap_or(0),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

#[allow(clippy::too_many_arguments)]
pub fn usage_session_total_is_named(
    t0_some: bool,
    t0: u64,
    t1_some: bool,
    t1: u64,
    t2_some: bool,
    t2: u64,
    t3_some: bool,
    t3: u64,
    has_cost: bool,
    cost_pos: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_usage_session_total_is_named(
            t0_some, t0, t1_some, t1, t2_some, t2, t3_some, t3, has_cost, cost_pos,
        )
    }
}

pub fn usage_session_total_is_below_tokens(
    cur_some: &[bool],
    cur: &[u64],
    last_some: &[bool],
    last: &[u64],
) -> bool {
    unsafe {
        ffi::aq_bridge_usage_session_total_is_below_tokens(
            cur_some.as_ptr(),
            cur_some.len(),
            cur.as_ptr(),
            cur.len(),
            last_some.as_ptr(),
            last_some.len(),
            last.as_ptr(),
            last.len(),
        )
    }
}

/// Single-slot `SessionCount::grown`.
pub fn usage_session_grown_slot(
    last: Option<u64>,
    total_named: bool,
    charged: Option<u64>,
    now: Option<u64>,
) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_usage_session_grown_slot(
            last.is_some(),
            last.unwrap_or(0),
            total_named,
            charged.is_some(),
            charged.unwrap_or(0),
            now.is_some(),
            now.unwrap_or(0),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

pub fn usage_session_charge_action(
    has_session: bool,
    total_is_named: bool,
    is_told_by_turn: bool,
    is_source_behind: bool,
    is_below: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_usage_session_charge_action(
            has_session,
            total_is_named,
            is_told_by_turn,
            is_source_behind,
            is_below,
        )
    }
}

pub fn usage_session_branch_source_behind(is_behind: bool, is_source_behind: bool) -> bool {
    unsafe { ffi::aq_bridge_usage_session_branch_source_behind(is_behind, is_source_behind) }
}

pub fn message_file_picture_ext_tag(media_type: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_message_file_picture_ext_tag(media_type.as_ptr(), media_type.len()) }
}

pub fn message_file_media_type_of(contents: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_message_file_media_type_of(contents.as_ptr(), contents.len()) }
}

pub fn message_file_is_unseen_cp(cp: u32) -> bool {
    unsafe { ffi::aq_bridge_message_file_is_unseen_cp(cp) }
}

pub fn message_file_is_plain_ext(ext: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_message_file_is_plain_ext(ext.as_ptr(), ext.len()) }
}

/// `message_files.rs::size_text` bucket: `(0=B, 1=KB, 2=MB)` and unit value.
pub fn message_file_size_bucket(bytes: u64) -> (u8, u64) {
    let mut out = [0u64; 1];
    let tag =
        unsafe { ffi::aq_bridge_message_file_size_bucket(bytes, out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn message_file_fits_retold_room(line_chars: usize, room_left: usize) -> bool {
    unsafe { ffi::aq_bridge_message_file_fits_retold_room(line_chars, room_left) }
}

pub fn bug_report_cases_is_singular(case_count: usize) -> bool {
    unsafe { ffi::aq_bridge_bug_report_cases_is_singular(case_count) }
}

pub fn bug_report_standing_tag_valid(standing_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_bug_report_standing_tag_valid(standing_tag) }
}

pub fn bug_report_runs_with_mode(has_provider: bool, has_model: bool) -> u8 {
    unsafe { ffi::aq_bridge_bug_report_runs_with_mode(has_provider, has_model) }
}

pub fn bug_report_author_kind(author_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_bug_report_author_kind(author_tag) }
}

pub fn notice_limit_key_uses_window_id(has_window_id: bool, window_id_len: usize) -> bool {
    unsafe { ffi::aq_bridge_notice_limit_key_uses_window_id(has_window_id, window_id_len) }
}

pub fn notice_limit_is_over(
    has_then: bool,
    then_ms: u64,
    has_now: bool,
    now_ms: u64,
    read_at_ms: u64,
) -> bool {
    unsafe { ffi::aq_bridge_notice_limit_is_over(has_then, then_ms, has_now, now_ms, read_at_ms) }
}

pub fn notice_limit_adjusted_percent(
    has_reset: bool,
    prev_percent: u8,
    fall_cap_percent: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_notice_limit_adjusted_percent(has_reset, prev_percent, fall_cap_percent)
    }
}

pub fn notice_limit_passed_highest(
    chosen: &[u8],
    used_percent: f64,
    has_told: bool,
    told_percent: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_notice_limit_passed_highest(
            chosen.as_ptr(),
            chosen.len(),
            used_percent,
            has_told,
            told_percent,
        )
    }
}

pub fn assistant_goes_on(
    has_last_said: bool,
    last_said_ms: u64,
    is_running: bool,
    now_ms: u64,
    day_start_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_assistant_goes_on(
            has_last_said,
            last_said_ms,
            is_running,
            now_ms,
            day_start_ms,
        )
    }
}

pub fn assistant_needs_consent(kind_tag: u8, starts_without_asking: bool) -> bool {
    unsafe { ffi::aq_bridge_assistant_needs_consent(kind_tag, starts_without_asking) }
}

pub fn assistant_check_settings_of_kind(
    kind_tag: u8,
    starts_without_asking: bool,
    gives_tasks_without_asking: bool,
    has_about: bool,
    has_standing: bool,
    memory_mode_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_assistant_check_settings_of_kind(
            kind_tag,
            starts_without_asking,
            gives_tasks_without_asking,
            has_about,
            has_standing,
            memory_mode_tag,
        )
    }
}

pub fn role_search_strip_prefix_offset(role_id: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_role_search_strip_prefix_offset(role_id.as_ptr(), role_id.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn role_search_compare_rank(
    a_is_name: bool,
    a_in_words: bool,
    a_is_own: bool,
    a_words: usize,
    a_words_in_name: usize,
    b_is_name: bool,
    b_in_words: bool,
    b_is_own: bool,
    b_words: usize,
    b_words_in_name: usize,
) -> i8 {
    unsafe {
        ffi::aq_bridge_role_search_compare_rank(
            a_is_name,
            a_in_words,
            a_is_own,
            a_words,
            a_words_in_name,
            b_is_name,
            b_in_words,
            b_is_own,
            b_words,
            b_words_in_name,
        )
    }
}

pub fn role_search_retain_candidate(
    any_full_match: bool,
    matched_words: usize,
    wanted_len: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_role_search_retain_candidate(any_full_match, matched_words, wanted_len)
    }
}

pub fn idea_filter_accepts(
    has_state_filter: bool,
    state_matches: bool,
    has_tag_filter: bool,
    tag_matches: bool,
    has_query_filter: bool,
    query_matches: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_idea_filter_accepts(
            has_state_filter,
            state_matches,
            has_tag_filter,
            tag_matches,
            has_query_filter,
            query_matches,
        )
    }
}

pub fn attention_is_at_rest(
    waits_for_person: bool,
    is_working: bool,
    waits_for_agent: bool,
    has_unseen_result: bool,
    waits_for_verdict: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_attention_is_at_rest(
            waits_for_person,
            is_working,
            waits_for_agent,
            has_unseen_result,
            waits_for_verdict,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn attention_bucket(
    waits_for_person: bool,
    is_working: bool,
    waits_for_agent: bool,
    has_unseen_result: bool,
    waits_for_verdict: bool,
    is_parked: bool,
    session_ended: bool,
    has_worked: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_attention_bucket(
            waits_for_person,
            is_working,
            waits_for_agent,
            has_unseen_result,
            waits_for_verdict,
            is_parked,
            session_ended,
            has_worked,
        )
    }
}

pub fn attention_conversation_opens_slot(
    has_asks_in: bool,
    current_is_unseen: bool,
    has_any_unseen: bool,
    has_current: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_attention_conversation_opens_slot(
            has_asks_in,
            current_is_unseen,
            has_any_unseen,
            has_current,
        )
    }
}

pub fn attention_run_bucket(team_run_state_tag: u8, is_asking: bool, seen: bool) -> u8 {
    unsafe { ffi::aq_bridge_attention_run_bucket(team_run_state_tag, is_asking, seen) }
}

pub fn attention_refuse_putting_aside(
    kind_tag: u8,
    waits_for_person: bool,
    is_working: bool,
    session_ended: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_attention_refuse_putting_aside(
            kind_tag,
            waits_for_person,
            is_working,
            session_ended,
        )
    }
}

pub fn attention_refuse_ending(in_team_run: bool, has_worked: bool, session_ended: bool) -> u8 {
    unsafe { ffi::aq_bridge_attention_refuse_ending(in_team_run, has_worked, session_ended) }
}

pub fn wake_hold_yields_to_force(hold_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_wake_hold_yields_to_force(hold_tag) }
}

pub fn wake_hold_needs_person(hold_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_wake_hold_needs_person(hold_tag) }
}

pub fn wake_hold_holds_what_follows(
    has_last_outcome: bool,
    exec_state_tag: u8,
    stopped_by_person: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_wake_hold_holds_what_follows(
            has_last_outcome,
            exec_state_tag,
            stopped_by_person,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn wake_hold_evaluate(
    assistant_off: bool,
    agent_busy: bool,
    ticket_busy: bool,
    folder_in_setup: bool,
    handoff_hold: bool,
    session_ended: bool,
    kept_answers: bool,
    has_last_outcome: bool,
    exec_state_tag: u8,
    stopped_by_person: bool,
    is_chained_origin: bool,
    chained_turns: u32,
    chained_turns_limit: u32,
    forced: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_wake_hold_evaluate(
            assistant_off,
            agent_busy,
            ticket_busy,
            folder_in_setup,
            handoff_hold,
            session_ended,
            kept_answers,
            has_last_outcome,
            exec_state_tag,
            stopped_by_person,
            is_chained_origin,
            chained_turns,
            chained_turns_limit,
            forced,
        )
    }
}

pub fn quota_refusal_is_future_valid(at_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_quota_refusal_is_future_valid(at_ms, now_ms) }
}

/// `QuotaRefusal::reset_ms` provider-field resolution (`resets_at` / `retry_after` seconds).
pub fn quota_refusal_reset_from_fields(
    resets_at_secs: Option<u64>,
    retry_after_secs: Option<u64>,
    now_ms: u64,
) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_quota_refusal_reset_from_fields(
            resets_at_secs.is_some(),
            resets_at_secs.unwrap_or(0),
            retry_after_secs.is_some(),
            retry_after_secs.unwrap_or(0),
            now_ms,
            out.as_mut_ptr(),
            out.len(),
        )
    };
    ok.then_some(out[0])
}

pub fn quota_refusal_fallback_ms(now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_quota_refusal_fallback_ms(now_ms) }
}

pub fn team_step_rights_browser_once_over(has_browser: bool, browser_open: bool) -> u8 {
    unsafe { ffi::aq_bridge_team_step_rights_browser_once_over(has_browser, browser_open) }
}

pub fn team_step_rights_join_workspace_edit(
    read_only: bool,
    has_own: bool,
    own_perm_tag: u8,
) -> u8 {
    unsafe { ffi::aq_bridge_team_step_rights_join_workspace_edit(read_only, has_own, own_perm_tag) }
}

pub fn team_step_rights_join_browser(
    has_step_browser: bool,
    step_browser_open: bool,
    has_own: bool,
    own_perm_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_step_rights_join_browser(
            has_step_browser,
            step_browser_open,
            has_own,
            own_perm_tag,
        )
    }
}

pub fn leftover_agent_goes_before(
    a_has_worked: bool,
    a_worked_ms: u64,
    a_created_ms: u64,
    b_has_worked: bool,
    b_worked_ms: u64,
    b_created_ms: u64,
    a_id_lt_b_id: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_leftover_agent_goes_before(
            a_has_worked,
            a_worked_ms,
            a_created_ms,
            b_has_worked,
            b_worked_ms,
            b_created_ms,
            a_id_lt_b_id,
        )
    }
}

pub fn send_guard_since_ms(window_ms: u64, repeat_ms: u64, now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_send_guard_since_ms(window_ms, repeat_ms, now_ms) }
}

pub fn send_guard_evaluate(
    has_recent_duplicate: bool,
    sender_recent_count: usize,
    per_sender: usize,
    pair_recent_count: usize,
    per_pair: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_send_guard_evaluate(
            has_recent_duplicate,
            sender_recent_count,
            per_sender,
            pair_recent_count,
            per_pair,
        )
    }
}

/// AG-312 `talk.rs::ReadFrom::from_str` (`"seq"` or `"seq:chars"`).
pub fn talk_parse_read_from(text: &[u8]) -> Option<(u64, usize)> {
    let mut seq = [0u64; 1];
    let mut chars = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_talk_parse_read_from(
            text.as_ptr(),
            text.len(),
            seq.as_mut_ptr(),
            seq.len(),
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    ok.then_some((seq[0], chars[0]))
}

/// `triggers/rules.rs::parse_hhmm`: returns minute of day (`0..=1439`).
pub fn trigger_parse_hhmm(value: &[u8]) -> Option<u16> {
    let mut out = [0u32; 1];
    let ok = unsafe {
        ffi::aq_bridge_trigger_parse_hhmm(value.as_ptr(), value.len(), out.as_mut_ptr(), out.len())
    };
    ok.then_some(out[0] as u16)
}

pub fn trigger_webhook_secret_allowed(
    trigger_scope_tag: u8,
    has_trigger_project: bool,
    trigger_project: &[u8],
    secret_scope_tag: u8,
    has_secret_scope_id: bool,
    secret_scope_id: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_webhook_secret_allowed(
            trigger_scope_tag,
            has_trigger_project,
            trigger_project.as_ptr(),
            trigger_project.len(),
            secret_scope_tag,
            has_secret_scope_id,
            secret_scope_id.as_ptr(),
            secret_scope_id.len(),
        )
    }
}

pub fn trigger_refuse_restricted_non_agent(
    restriction_enabled: bool,
    is_for_assistant: bool,
    has_target_team: bool,
    has_board_action: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_refuse_restricted_non_agent(
            restriction_enabled,
            is_for_assistant,
            has_target_team,
            has_board_action,
        )
    }
}

pub fn trigger_refuse_run_by_assistant(
    is_global_scope: bool,
    is_new_chat_exec: bool,
    is_for_assistant: bool,
    restriction_enabled: bool,
    has_model_override: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_trigger_refuse_run_by_assistant(
            is_global_scope,
            is_new_chat_exec,
            is_for_assistant,
            restriction_enabled,
            has_model_override,
        )
    }
}

pub fn trigger_validate_limits_bounds(
    reset_hours: u32,
    pause_after_failures: u32,
    auto_close_idle_minutes: u32,
    has_target_role: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_trigger_validate_limits_bounds(
            reset_hours,
            pause_after_failures,
            auto_close_idle_minutes,
            has_target_role,
        )
    }
}

pub fn trigger_validate_webhook_bounds(replay_window_secs: u32, coalesce_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_trigger_validate_webhook_bounds(replay_window_secs, coalesce_ms) }
}

pub fn trigger_validate_quota_bounds(
    provider_blank: bool,
    is_before_reset: bool,
    lead_minutes: u32,
    min_percent: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_trigger_validate_quota_bounds(
            provider_blank,
            is_before_reset,
            lead_minutes,
            min_percent,
        )
    }
}

// ── Batch Kova-17 (ABI v20 — 30 unmigrated aq-core domain files, >75% coverage) ──────────────

pub fn change_kind_of(change_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_change_kind_of(change_tag) }
}

pub fn change_thing_kind(change_tag: u8, has_provider: bool) -> u8 {
    unsafe { ffi::aq_bridge_change_thing_kind(change_tag, has_provider) }
}

pub fn change_is_about_same_shape(
    a_tag: u8,
    b_tag: u8,
    same_var_owner_and_name: bool,
    same_setting_key: bool,
    same_payload: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_change_is_about_same_shape(
            a_tag,
            b_tag,
            same_var_owner_and_name,
            same_setting_key,
            same_payload,
        )
    }
}

pub fn change_take_verdict(found_existing: bool, same_as_existing: bool, current_len: usize) -> u8 {
    unsafe { ffi::aq_bridge_change_take_verdict(found_existing, same_as_existing, current_len) }
}

pub fn team_progress_branch_split_rejected(stay_count: usize, leave_count: usize) -> bool {
    unsafe { ffi::aq_bridge_team_progress_branch_split_rejected(stay_count, leave_count) }
}

pub fn team_progress_refresh_state(
    cur_run_state_tag: u8,
    has_unknown: bool,
    has_failed: bool,
    has_waiting: bool,
    waiting_reason_tag: u8,
    has_working: bool,
    has_waiting_routes: bool,
) -> u16 {
    unsafe {
        ffi::aq_bridge_team_progress_refresh_state(
            cur_run_state_tag,
            has_unknown,
            has_failed,
            has_waiting,
            waiting_reason_tag,
            has_working,
            has_waiting_routes,
        )
    }
}

pub fn team_progress_is_standing_attempt(attempt_state_tag: u8, superseded: bool) -> bool {
    unsafe { ffi::aq_bridge_team_progress_is_standing_attempt(attempt_state_tag, superseded) }
}

#[allow(clippy::too_many_arguments)]
pub fn team_progress_is_superseded_entry(
    same_node: bool,
    a_has_lane: bool,
    b_has_lane: bool,
    same_lane: bool,
    both_same_entry: bool,
    same_branch: bool,
    a_cycle: u32,
    a_attempt_no: u32,
    b_cycle: u32,
    b_attempt_no: u32,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_progress_is_superseded_entry(
            same_node,
            a_has_lane,
            b_has_lane,
            same_lane,
            both_same_entry,
            same_branch,
            a_cycle,
            a_attempt_no,
            b_cycle,
            b_attempt_no,
        )
    }
}

pub fn team_progress_release_action(
    has_branch: bool,
    branch_open: bool,
    all_branches_joined: bool,
    next_cycle: u32,
    max_cycles: u32,
    extra_cycles: u32,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_progress_release_action(
            has_branch,
            branch_open,
            all_branches_joined,
            next_cycle,
            max_cycles,
            extra_cycles,
        )
    }
}

pub fn team_progress_needs_decision(run_state_tag: u8, any_non_answer_standing: bool) -> bool {
    unsafe { ffi::aq_bridge_team_progress_needs_decision(run_state_tag, any_non_answer_standing) }
}

pub fn retold_budget_after_brief(brief_chars: usize) -> usize {
    unsafe { ffi::aq_bridge_retold_budget_after_brief(brief_chars) }
}

pub fn retold_goes_along(entry_kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_retold_goes_along(entry_kind_tag) }
}

pub fn retold_tells_what_was_said(entry_kind_tag: u8, has_brief_payload: bool) -> bool {
    unsafe { ffi::aq_bridge_retold_tells_what_was_said(entry_kind_tag, has_brief_payload) }
}

pub fn retold_action_piece_cost(line_chars: usize, prev_piece_tag: u8) -> usize {
    unsafe { ffi::aq_bridge_retold_action_piece_cost(line_chars, prev_piece_tag) }
}

pub fn retold_truncate_keep_chars(char_count: usize, max_chars: usize) -> Option<usize> {
    let mut keep = [0usize; 1];
    let truncated = unsafe {
        ffi::aq_bridge_retold_truncate_keep_chars(
            char_count,
            max_chars,
            keep.as_mut_ptr(),
            keep.len(),
        )
    };
    truncated.then_some(keep[0])
}

pub fn fill_is_of_person(part_is_from_person: bool, has_source: bool, source_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_fill_is_of_person(part_is_from_person, has_source, source_tag) }
}

pub fn fill_entry_action(entry_kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_fill_entry_action(entry_kind_tag) }
}

pub fn fill_compare_heavy_piece(
    a_bytes: u64,
    a_pictures: u64,
    a_seq: u64,
    b_bytes: u64,
    b_pictures: u64,
    b_seq: u64,
) -> i8 {
    unsafe {
        ffi::aq_bridge_fill_compare_heavy_piece(
            a_bytes, a_pictures, a_seq, b_bytes, b_pictures, b_seq,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn fill_compare_source_used(
    a_bytes: u64,
    a_pictures: u64,
    a_times: u64,
    a_name: &[u8],
    b_bytes: u64,
    b_pictures: u64,
    b_times: u64,
    b_name: &[u8],
) -> i8 {
    unsafe {
        ffi::aq_bridge_fill_compare_source_used(
            a_bytes,
            a_pictures,
            a_times,
            a_name.as_ptr(),
            a_name.len(),
            b_bytes,
            b_pictures,
            b_times,
            b_name.as_ptr(),
            b_name.len(),
        )
    }
}

pub fn settings_is_env_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_settings_is_env_name(name.as_ptr(), name.len()) }
}

pub fn settings_is_reserved_env_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_settings_is_reserved_env_name(name.as_ptr(), name.len()) }
}

pub fn settings_validate_env_entry(name: &[u8], value: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_settings_validate_env_entry(
            name.as_ptr(),
            name.len(),
            value.as_ptr(),
            value.len(),
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn settings_validate_numeric_bounds(
    has_agent_counters: bool,
    agent_counters_from: u32,
    has_to_one: bool,
    to_one: u32,
    has_to_all: bool,
    to_all: u32,
    scope_tag: u8,
    has_memory_mode: bool,
    memory_mode_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_settings_validate_numeric_bounds(
            has_agent_counters,
            agent_counters_from,
            has_to_one,
            to_one,
            has_to_all,
            to_all,
            scope_tag,
            has_memory_mode,
            memory_mode_tag,
        )
    }
}

pub fn settings_is_external_safe_field(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_settings_is_external_safe_field(key.as_ptr(), key.len()) }
}

pub fn app_map_level_of_scope(scope_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_app_map_level_of_scope(scope_tag) }
}

pub fn app_map_level_to_scope(level_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_app_map_level_to_scope(level_tag) }
}

pub fn app_map_level_from_str(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_app_map_level_from_str(s.as_ptr(), s.len()) }
}

pub fn app_map_strip_step_parens_span(step: &[u8]) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let stripped = unsafe {
        ffi::aq_bridge_app_map_strip_step_parens_span(
            step.as_ptr(),
            step.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    stripped.then_some((span[0], span[1]))
}

pub fn app_map_spot_needs_save(screen_save: bool, has_commands: bool) -> bool {
    unsafe { ffi::aq_bridge_app_map_spot_needs_save(screen_save, has_commands) }
}

pub fn agent_setup_check_name(name: &[u8]) -> (u8, usize) {
    let mut chars = [0usize; 1];
    let code = unsafe {
        ffi::aq_bridge_agent_setup_check_name(
            name.as_ptr(),
            name.len(),
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    (code, chars[0])
}

pub fn agent_setup_check_instructions_len(char_count: usize) -> bool {
    unsafe { ffi::aq_bridge_agent_setup_check_instructions_len(char_count) }
}

pub fn agent_setup_refuse_setting_up(
    by_kind_tag: u8,
    has_target_project: bool,
    same_project: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_agent_setup_refuse_setting_up(by_kind_tag, has_target_project, same_project)
    }
}

pub fn agent_setup_refuse_setup_of(
    by_kind_tag: u8,
    same_agent: bool,
    whom_kind_tag: u8,
    whom_has_project: bool,
    same_project: bool,
    whom_archived: bool,
    in_team_run: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_agent_setup_refuse_setup_of(
            by_kind_tag,
            same_agent,
            whom_kind_tag,
            whom_has_project,
            same_project,
            whom_archived,
            in_team_run,
        )
    }
}

pub fn agent_setup_kept_mode(before_tag: u8, after_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_agent_setup_kept_mode(before_tag, after_tag) }
}

pub fn agent_setup_refuse_memory(now_tag: u8, next_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_agent_setup_refuse_memory(now_tag, next_tag) }
}

pub fn agent_setup_instructions_replace_verdict(
    has_read_version: bool,
    read_matches_current: bool,
    by_agent: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_agent_setup_instructions_replace_verdict(
            has_read_version,
            read_matches_current,
            by_agent,
        )
    }
}

pub fn agent_choice_change_drops_model(
    has_provider_change: bool,
    provider_changed: bool,
    has_model_change: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_agent_choice_change_drops_model(
            has_provider_change,
            provider_changed,
            has_model_change,
        )
    }
}

pub fn agent_choice_check_effort_verdict(
    effort_specified: bool,
    has_catalogue: bool,
    catalogue_empty: bool,
    effort_in_catalogue: bool,
    model_specified: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_agent_choice_check_effort_verdict(
            effort_specified,
            has_catalogue,
            catalogue_empty,
            effort_in_catalogue,
            model_specified,
        )
    }
}

pub fn agent_choice_refuse_role(kind_tag: u8, role_id: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_agent_choice_refuse_role(kind_tag, role_id.as_ptr(), role_id.len()) }
}

pub fn agent_choice_refuse_role_change(
    is_main: bool,
    kind_tag: u8,
    new_role_id: &[u8],
    current_role_id: &[u8],
    in_team_run: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_agent_choice_refuse_role_change(
            is_main,
            kind_tag,
            new_role_id.as_ptr(),
            new_role_id.len(),
            current_role_id.as_ptr(),
            current_role_id.len(),
            in_team_run,
        )
    }
}

pub fn module_setting_is_valid_key(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_module_setting_is_valid_key(key.as_ptr(), key.len()) }
}

pub fn module_setting_is_valid_module_id(id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_module_setting_is_valid_module_id(id.as_ptr(), id.len()) }
}

pub fn module_setting_scope_allowed(scope_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_module_setting_scope_allowed(scope_tag) }
}

pub fn module_setting_parse_canonical_path(path: &[u8]) -> Option<(usize, usize, usize, usize)> {
    let mut spans = [0usize; 4];
    let ok = unsafe {
        ffi::aq_bridge_module_setting_parse_canonical_path(
            path.as_ptr(),
            path.len(),
            spans.as_mut_ptr(),
            spans.len(),
        )
    };
    ok.then_some((spans[0], spans[1], spans[2], spans[3]))
}

pub fn module_setting_check_scope_limits(key_count: usize, encoded_bytes: usize) -> u8 {
    unsafe { ffi::aq_bridge_module_setting_check_scope_limits(key_count, encoded_bytes) }
}

#[allow(clippy::too_many_arguments)]
pub fn module_setting_check_spec_meta(
    existing_count: usize,
    adding_count: usize,
    scopes_empty: bool,
    all_scopes_allowed: bool,
    title_blank: bool,
    about_blank: bool,
    schema_depth: usize,
    spot_invalid: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_module_setting_check_spec_meta(
            existing_count,
            adding_count,
            scopes_empty,
            all_scopes_allowed,
            title_blank,
            about_blank,
            schema_depth,
            spot_invalid,
        )
    }
}

pub fn knowledge_is_project_global_subroot_ci(seg: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_knowledge_is_project_global_subroot_ci(seg.as_ptr(), seg.len()) }
}

pub fn knowledge_validate_memory_folder_path(note_scope_tag: u8, folder_path: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_knowledge_validate_memory_folder_path(
            note_scope_tag,
            folder_path.as_ptr(),
            folder_path.len(),
        )
    }
}

pub fn knowledge_validate_memory_cue(cue: &[u8]) -> (u8, usize) {
    let mut chars = [0usize; 1];
    let code = unsafe {
        ffi::aq_bridge_knowledge_validate_memory_cue(
            cue.as_ptr(),
            cue.len(),
            chars.as_mut_ptr(),
            chars.len(),
        )
    };
    (code, chars[0])
}

pub fn knowledge_can_access_note_scope(
    agent_kind_tag: u8,
    note_scope_tag: u8,
    in_chain: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_knowledge_can_access_note_scope(agent_kind_tag, note_scope_tag, in_chain)
    }
}

pub fn knowledge_may_change_notes(
    agent_kind_tag: u8,
    note_scope_tag: u8,
    in_chain: bool,
    is_own: bool,
    scope_id: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_knowledge_may_change_notes(
            agent_kind_tag,
            note_scope_tag,
            in_chain,
            is_own,
            scope_id.as_ptr(),
            scope_id.len(),
        )
    }
}

pub fn knowledge_skill_layer_counts(
    scope_tag: u8,
    skip_ambient: bool,
    skills_mode_tag: u8,
) -> bool {
    unsafe { ffi::aq_bridge_knowledge_skill_layer_counts(scope_tag, skip_ambient, skills_mode_tag) }
}

pub fn knowledge_toolkit_can_include_skill(
    tk_scope_tag: u8,
    tk_has_project: bool,
    skill_scope_tag: u8,
    same_project: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_knowledge_toolkit_can_include_skill(
            tk_scope_tag,
            tk_has_project,
            skill_scope_tag,
            same_project,
        )
    }
}

pub fn knowledge_new_library_slug_check(raw_title: &[u8], has_given: bool, given: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_knowledge_new_library_slug_check(
            raw_title.as_ptr(),
            raw_title.len(),
            has_given,
            given.as_ptr(),
            given.len(),
        )
    }
}

pub fn conversation_execution_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_conversation_execution_state_parse(s.as_ptr(), s.len()) }
}

pub fn conversation_execution_state_is_active(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_conversation_execution_state_is_active(state_tag) }
}

pub fn conversation_execution_to_turn_state(exec_state_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_conversation_execution_to_turn_state(exec_state_tag) }
}

pub fn conversation_turn_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_conversation_turn_state_parse(s.as_ptr(), s.len()) }
}

pub fn conversation_entry_kind_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_conversation_entry_kind_parse(s.as_ptr(), s.len()) }
}

pub fn conversation_title_plan(message: &[u8], has_files: bool) -> (u8, usize, usize) {
    let mut span = [0usize; 2];
    let kind = unsafe {
        ffi::aq_bridge_conversation_title_plan(
            message.as_ptr(),
            message.len(),
            has_files,
            span.as_mut_ptr(),
            span.len(),
        )
    };
    (kind, span[0], span[1])
}

pub fn mail_status_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_mail_status_parse(s.as_ptr(), s.len()) }
}

pub fn mail_send_per_sender_limit(is_coordinator: bool) -> usize {
    unsafe { ffi::aq_bridge_mail_send_per_sender_limit(is_coordinator) }
}

pub fn mail_check_texts(
    subject_blank: bool,
    subject_chars: usize,
    body_blank: bool,
    body_chars: usize,
) -> u8 {
    unsafe { ffi::aq_bridge_mail_check_texts(subject_blank, subject_chars, body_blank, body_chars) }
}

pub fn mail_check_checkpoint_fields(
    state_blank: bool,
    next_action_blank: bool,
    state_chars: usize,
    decisions_chars: usize,
    evidence_chars: usize,
    blockers_chars: usize,
    next_action_chars: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_mail_check_checkpoint_fields(
            state_blank,
            next_action_blank,
            state_chars,
            decisions_chars,
            evidence_chars,
            blockers_chars,
            next_action_chars,
        )
    }
}

pub fn mail_check_unanswered_subject(
    has_last: bool,
    is_mine: bool,
    status_tag: u8,
    last_at_ms: u64,
    now_ms: u64,
) -> Option<u64> {
    let mut mins = [0u64; 1];
    let blocked = unsafe {
        ffi::aq_bridge_mail_check_unanswered_subject(
            has_last,
            is_mine,
            status_tag,
            last_at_ms,
            now_ms,
            mins.as_mut_ptr(),
            mins.len(),
        )
    };
    blocked.then_some(mins[0])
}

pub fn mail_check_exchange_budget(
    current_count: u32,
    limit: u32,
    has_checkpoint: bool,
) -> (u8, u32) {
    let mut next = [0u32; 1];
    let verdict = unsafe {
        ffi::aq_bridge_mail_check_exchange_budget(
            current_count,
            limit,
            has_checkpoint,
            next.as_mut_ptr(),
            next.len(),
        )
    };
    (verdict, next[0])
}

pub fn mail_subject_has_re_prefix(subject: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_mail_subject_has_re_prefix(subject.as_ptr(), subject.len()) }
}

pub fn epic_plan_check_header(
    line_count: usize,
    has_epic: bool,
    epic_title_blank: bool,
    has_run: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_plan_check_header(line_count, has_epic, epic_title_blank, has_run)
    }
}

pub fn epic_plan_check_line_rules(
    title_blank: bool,
    has_agent: bool,
    has_team: bool,
    self_ref: bool,
    unknown_ref: bool,
    parent_is_part: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_plan_check_line_rules(
            title_blank,
            has_agent,
            has_team,
            self_ref,
            unknown_ref,
            parent_is_part,
        )
    }
}

pub fn epic_plan_agreed_run_verdict(
    epic_runs_already: bool,
    has_epic: bool,
    has_plan_run: bool,
    terms_run_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_plan_agreed_run_verdict(
            epic_runs_already,
            has_epic,
            has_plan_run,
            terms_run_tag,
        )
    }
}

pub fn epic_plan_check_agreed_kept(
    unknown_leave_out: bool,
    total_lines: usize,
    gone_count: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_epic_plan_check_agreed_kept(unknown_leave_out, total_lines, gone_count)
    }
}

pub fn domain_agent_kind_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_domain_agent_kind_parse(s.as_ptr(), s.len()) }
}

pub fn domain_agent_purpose_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_domain_agent_purpose_parse(s.as_ptr(), s.len()) }
}

pub fn domain_agent_is_restricted_by_role(agent_kind_tag: u8, role_restricted: bool) -> bool {
    unsafe { ffi::aq_bridge_domain_agent_is_restricted_by_role(agent_kind_tag, role_restricted) }
}

pub fn worktree_merge_state_is_outstanding(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_worktree_merge_state_is_outstanding(state_tag) }
}

pub fn worktree_obstacle_can_be_overruled(obstacle_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_worktree_obstacle_can_be_overruled(obstacle_tag) }
}

#[allow(clippy::too_many_arguments)]
pub fn worktree_removal_obstacles_mask(
    agent_working: bool,
    command_running: bool,
    in_setup: bool,
    ticket_open: bool,
    merge_outstanding: bool,
    condition_ok: bool,
    uncommitted_files: usize,
    unmerged_commits: usize,
    delete_branch: bool,
) -> u16 {
    unsafe {
        ffi::aq_bridge_worktree_removal_obstacles_mask(
            agent_working,
            command_running,
            in_setup,
            ticket_open,
            merge_outstanding,
            condition_ok,
            uncommitted_files,
            unmerged_commits,
            delete_branch,
        )
    }
}

pub fn worktree_may_clean_up(
    keep: bool,
    has_ticket: bool,
    merge_state_tag: u8,
    idle_ms: u64,
    obstacles_empty: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_worktree_may_clean_up(
            keep,
            has_ticket,
            merge_state_tag,
            idle_ms,
            obstacles_empty,
        )
    }
}

pub fn worktree_cleanup_deletes_branch(merge_state_tag: u8, provenance_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_worktree_cleanup_deletes_branch(merge_state_tag, provenance_tag) }
}

pub fn worktree_slug_cut_len(slug: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_worktree_slug_cut_len(slug.as_ptr(), slug.len()) }
}

pub fn mention_is_word_cp(cp: u32) -> bool {
    unsafe { ffi::aq_bridge_mention_is_word_cp(cp) }
}

pub fn mention_goes_on(rest: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_mention_goes_on(rest.as_ptr(), rest.len()) }
}

pub fn mention_at_sign_starts_mention(text: &[u8], at_byte: usize) -> bool {
    unsafe { ffi::aq_bridge_mention_at_sign_starts_mention(text.as_ptr(), text.len(), at_byte) }
}

pub fn mention_final_resolution_kind(
    everyone: bool,
    readers_empty: bool,
    has_valid_selected: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_mention_final_resolution_kind(everyone, readers_empty, has_valid_selected)
    }
}

pub fn lesson_words_without_command_start(text: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_lesson_words_without_command_start(text.as_ptr(), text.len()) }
}

pub fn lesson_words_fence_step(fence_state: u8, trimmed_line: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_lesson_words_fence_step(
            fence_state,
            trimmed_line.as_ptr(),
            trimmed_line.len(),
        )
    }
}

pub fn lesson_words_part_should_split(
    current_chars: usize,
    next_msg_chars: usize,
    msgs_in_part: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_lesson_words_part_should_split(current_chars, next_msg_chars, msgs_in_part)
    }
}

pub fn lesson_words_budget_step(is_full: bool, room: usize, msg_chars: usize) -> Option<usize> {
    let mut out_room = [0usize; 1];
    let fits = unsafe {
        ffi::aq_bridge_lesson_words_budget_step(
            is_full,
            room,
            msg_chars,
            out_room.as_mut_ptr(),
            out_room.len(),
        )
    };
    fits.then_some(out_room[0])
}

pub fn lesson_words_needs_beginning_ellipsis(char_count: usize) -> bool {
    unsafe { ffi::aq_bridge_lesson_words_needs_beginning_ellipsis(char_count) }
}

pub fn protocol_tool_bit(name: &[u8]) -> u32 {
    unsafe { ffi::aq_bridge_protocol_tool_bit(name.as_ptr(), name.len()) }
}

pub fn protocol_has_any_sentence(kind_tag: u8, tool_mask: u32) -> bool {
    unsafe { ffi::aq_bridge_protocol_has_any_sentence(kind_tag, tool_mask) }
}

pub fn protocol_coordinator_start_mode(tool_mask: u32) -> u8 {
    unsafe { ffi::aq_bridge_protocol_coordinator_start_mode(tool_mask) }
}

pub fn protocol_coordinator_later_mode(tool_mask: u32) -> u8 {
    unsafe { ffi::aq_bridge_protocol_coordinator_later_mode(tool_mask) }
}

pub fn protocol_assistant_start_mode(tool_mask: u32) -> u8 {
    unsafe { ffi::aq_bridge_protocol_assistant_start_mode(tool_mask) }
}

pub fn coordinator_refuse_to_coordinate(
    kind_tag: u8,
    archived: bool,
    is_leaving: bool,
    in_team_run: bool,
    has_tickets: bool,
    has_delegations: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_coordinator_refuse_to_coordinate(
            kind_tag,
            archived,
            is_leaving,
            in_team_run,
            has_tickets,
            has_delegations,
        )
    }
}

pub fn coordinator_is_seat_conflict(group_tag: u8, decided_by_tag: u8, allowed: bool) -> bool {
    unsafe { ffi::aq_bridge_coordinator_is_seat_conflict(group_tag, decided_by_tag, allowed) }
}

pub fn coordinator_wish_after_assigning(app_wants: bool) -> u8 {
    unsafe { ffi::aq_bridge_coordinator_wish_after_assigning(app_wants) }
}

pub fn coordinator_wish_after_undo(now_tag: u8, before_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_coordinator_wish_after_undo(now_tag, before_tag) }
}

pub fn module_value_parse_micros(raw: &[u8]) -> Result<i128, u8> {
    let mut words = [0u64; 2];
    let status = unsafe {
        ffi::aq_bridge_module_value_parse_micros(
            raw.as_ptr(),
            raw.len(),
            words.as_mut_ptr(),
            words.len(),
        )
    };
    if status == 0 {
        let bits = (u128::from(words[1]) << 64) | u128::from(words[0]);
        Ok(bits as i128)
    } else {
        Err(status)
    }
}

pub fn module_value_format_micros(micros: i128) -> String {
    let bits = micros as u128;
    let lo = bits as u64;
    let hi = (bits >> 64) as u64;
    let mut buf = [0u8; 64];
    let len = unsafe {
        ffi::aq_bridge_module_value_format_micros_into(lo, hi, buf.as_mut_ptr(), buf.len())
    };
    String::from_utf8(buf[..len].to_vec()).expect("formatted micros is always valid ASCII")
}

pub fn module_value_depth_ok(depth: usize) -> bool {
    unsafe { ffi::aq_bridge_module_value_depth_ok(depth) }
}

pub fn backlog_column_starts_work(
    has_prompt_rule: bool,
    prompt_mode_tag: u8,
    col_slug: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_backlog_column_starts_work(
            has_prompt_rule,
            prompt_mode_tag,
            col_slug.as_ptr(),
            col_slug.len(),
        )
    }
}

pub fn backlog_column_gives_back(
    enabled: bool,
    has_prompt_rule: bool,
    prompt_mode_tag: u8,
) -> bool {
    unsafe { ffi::aq_bridge_backlog_column_gives_back(enabled, has_prompt_rule, prompt_mode_tag) }
}

pub fn backlog_refuse_unattended_start(agent_locked: bool, blocked: bool) -> u8 {
    unsafe { ffi::aq_bridge_backlog_refuse_unattended_start(agent_locked, blocked) }
}

#[allow(clippy::too_many_arguments)]
pub fn backlog_evaluate_move(
    actor_tag: u8,
    agent_limited: bool,
    actor_is_author: bool,
    has_expected_seq: bool,
    expected_seq: u64,
    task_seq: u64,
    has_if_col: bool,
    if_col_matches: bool,
    same_col: bool,
    to_enabled: bool,
    to_starts_work: bool,
    task_locked: bool,
    blocked: bool,
    task_is_epic: bool,
    has_reviewer: bool,
    from_is_review: bool,
    to_is_review: bool,
    to_is_done: bool,
    open_checklist: usize,
    ack_checklist: bool,
    open_children: usize,
    ack_children: bool,
    has_author: bool,
    feedback_blank: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_evaluate_move(
            actor_tag,
            agent_limited,
            actor_is_author,
            has_expected_seq,
            expected_seq,
            task_seq,
            has_if_col,
            if_col_matches,
            same_col,
            to_enabled,
            to_starts_work,
            task_locked,
            blocked,
            task_is_epic,
            has_reviewer,
            from_is_review,
            to_is_review,
            to_is_done,
            open_checklist,
            ack_checklist,
            open_children,
            ack_children,
            has_author,
            feedback_blank,
        )
    }
}

pub fn prepared_is_valid_delay_minutes(minutes: u32) -> bool {
    unsafe { ffi::aq_bridge_prepared_is_valid_delay_minutes(minutes) }
}

pub fn prepared_delay_moment_ms(now_ms: u64, minutes: u32) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_prepared_delay_moment_ms(now_ms, minutes, out.as_mut_ptr(), out.len())
    };
    ok.then_some(out[0])
}

pub fn prepared_limit_send_at_ms(resets_at_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_prepared_limit_send_at_ms(resets_at_ms) }
}

pub fn prepared_limit_after(
    self_resets_at_ms: u64,
    self_is_used_up: bool,
    has_read_window: bool,
    read_resets_at_ms: u64,
    read_is_used_up: bool,
    now_ms: u64,
) -> (u8, u64) {
    let mut out_reset = [0u64; 1];
    let action = unsafe {
        ffi::aq_bridge_prepared_limit_after(
            self_resets_at_ms,
            self_is_used_up,
            has_read_window,
            read_resets_at_ms,
            read_is_used_up,
            now_ms,
            out_reset.as_mut_ptr(),
            out_reset.len(),
        )
    };
    (action, out_reset[0])
}

pub fn prepared_moved_before_index(order: &[u64], moved: u64, before: Option<u64>) -> (u8, usize) {
    let mut insert_at = [0usize; 1];
    let (has_before, before_val) = match before {
        Some(v) => (true, v),
        None => (false, 0),
    };
    let kind = unsafe {
        ffi::aq_bridge_prepared_moved_before_index(
            order.as_ptr(),
            order.len(),
            moved,
            has_before,
            before_val,
            insert_at.as_mut_ptr(),
            insert_at.len(),
        )
    };
    (kind, insert_at[0])
}

#[allow(clippy::too_many_arguments)]
pub fn backlog_evaluate_submission(
    col_is_review: bool,
    col_is_done: bool,
    task_kind_tag: u8,
    has_author: bool,
    reviewer_is_author: bool,
    summary_blank: bool,
    open_checklist: usize,
    ack_checklist: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_evaluate_submission(
            col_is_review,
            col_is_done,
            task_kind_tag,
            has_author,
            reviewer_is_author,
            summary_blank,
            open_checklist,
            ack_checklist,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn backlog_evaluate_review(
    col_is_review: bool,
    actor_tag: u8,
    actor_is_author: bool,
    actor_is_reviewer: bool,
    approved: bool,
    task_kind_tag: u8,
    open_children: usize,
    ack_children: bool,
    feedback_blank: bool,
    task_locked: bool,
    author_reachable: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_evaluate_review(
            col_is_review,
            actor_tag,
            actor_is_author,
            actor_is_reviewer,
            approved,
            task_kind_tag,
            open_children,
            ack_children,
            feedback_blank,
            task_locked,
            author_reachable,
        )
    }
}

pub fn prices_is_row_active(row_from_ms: u64, at_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_prices_is_row_active(row_from_ms, at_ms) }
}

pub fn prices_uses_long_tier(has_long: bool, above_tokens: u64, asked_tokens: u64) -> bool {
    unsafe { ffi::aq_bridge_prices_uses_long_tier(has_long, above_tokens, asked_tokens) }
}

pub fn prices_scheduled_effective_ms(kind_tag: u8) -> u64 {
    unsafe { ffi::aq_bridge_prices_scheduled_effective_ms(kind_tag) }
}

pub fn prices_lookup_millidollars_per_m(
    model: &[u8],
    at_ms: u64,
    asked_tokens: u64,
) -> Option<(u8, [u64; 5])> {
    let mut rates = [0u64; 5];
    let vendor = unsafe {
        ffi::aq_bridge_prices_lookup_millidollars_per_m(
            model.as_ptr(),
            model.len(),
            at_ms,
            asked_tokens,
            rates.as_mut_ptr(),
            rates.len(),
        )
    };
    (vendor <= 2).then_some((vendor, rates))
}

pub fn session_pace_check_sorted(
    sorted_earlier_ms: &[u64],
    now_ms: u64,
    gap_ms: u64,
    window_ms: u64,
    most: usize,
) -> u64 {
    unsafe {
        ffi::aq_bridge_session_pace_check_sorted(
            sorted_earlier_ms.as_ptr(),
            sorted_earlier_ms.len(),
            now_ms,
            gap_ms,
            window_ms,
            most,
        )
    }
}

pub fn session_restart_pace_check(earlier_ms: &[u64], now_ms: u64) -> u64 {
    unsafe {
        ffi::aq_bridge_session_restart_pace_check(earlier_ms.as_ptr(), earlier_ms.len(), now_ms)
    }
}

pub fn session_render_wait_plan(wait_ms: u64) -> (u8, u64) {
    let mut val = [0u64; 1];
    let unit =
        unsafe { ffi::aq_bridge_session_render_wait_plan(wait_ms, val.as_mut_ptr(), val.len()) };
    (unit, val[0])
}

pub fn session_restart_hold_until(since_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_session_restart_hold_until(since_ms) }
}

pub fn session_check_restart_bounds(
    prompt_blank: bool,
    prompt_chars: usize,
    metadata_is_object: bool,
    metadata_bytes: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_session_check_restart_bounds(
            prompt_blank,
            prompt_chars,
            metadata_is_object,
            metadata_bytes,
        )
    }
}

pub fn session_change_when_idle(
    is_own_restart: bool,
    has_ended: bool,
    ended_state_tag: u8,
    brief_source_tag: u8,
    something_was_said: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_session_change_when_idle(
            is_own_restart,
            has_ended,
            ended_state_tag,
            brief_source_tag,
            something_was_said,
        )
    }
}

pub fn session_change_when_written(ended_state_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_session_change_when_written(ended_state_tag) }
}

pub fn session_change_lineage(has_target: bool, brief_source_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_session_change_lineage(has_target, brief_source_tag) }
}

#[allow(clippy::too_many_arguments)]
pub fn session_recovery_refuse(
    is_caller: bool,
    is_closed: bool,
    session_ended: bool,
    runs_team_step: bool,
    has_conversation: bool,
    waits_for_person: bool,
    is_running: bool,
    action_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_session_recovery_refuse(
            is_caller,
            is_closed,
            session_ended,
            runs_team_step,
            has_conversation,
            waits_for_person,
            is_running,
            action_tag,
        )
    }
}

pub fn backlog_choose_executor(
    has_column: bool,
    column_overrides: bool,
    has_assignee: bool,
    has_previous_worker: bool,
    has_fallback: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_choose_executor(
            has_column,
            column_overrides,
            has_assignee,
            has_previous_worker,
            has_fallback,
        )
    }
}

pub fn backlog_is_own_ticket(
    actor_works_on_tickets: bool,
    has_worker: bool,
    actor_is_worker: bool,
    has_assignee: bool,
    actor_is_assignee: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_backlog_is_own_ticket(
            actor_works_on_tickets,
            has_worker,
            actor_is_worker,
            has_assignee,
            actor_is_assignee,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn backlog_passes_on(
    again: bool,
    has_mode: bool,
    mode_tag: u8,
    has_worker: bool,
    has_returns_to: bool,
    returns_to_is_actor: bool,
    column_agent_matches_template: bool,
    column_agent_is_actor_or_principal: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_backlog_passes_on(
            again,
            has_mode,
            mode_tag,
            has_worker,
            has_returns_to,
            returns_to_is_actor,
            column_agent_matches_template,
            column_agent_is_actor_or_principal,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn backlog_decide_start(
    column_starts_work: bool,
    task_kind_tag: u8,
    status_only: bool,
    actor_tag: u8,
    has_eff_mode: bool,
    eff_mode_tag: u8,
    again: bool,
    has_message: bool,
    column_has_instruction: bool,
    caller_is_outside: bool,
    actor_is_own_ticket: bool,
    actor_passes_on: bool,
    has_worker: bool,
    worker_busy: bool,
    team_running: bool,
    agent_starts_24h: u32,
    agent_start_limit: u32,
    rule_overrides_ticket: bool,
    rule_has_agent: bool,
    task_has_team: bool,
    has_returns_to: bool,
    returns_to_is_worker: bool,
    has_template: bool,
    template_matches_worker_or_principal: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_decide_start(
            column_starts_work,
            task_kind_tag,
            status_only,
            actor_tag,
            has_eff_mode,
            eff_mode_tag,
            again,
            has_message,
            column_has_instruction,
            caller_is_outside,
            actor_is_own_ticket,
            actor_passes_on,
            has_worker,
            worker_busy,
            team_running,
            agent_starts_24h,
            agent_start_limit,
            rule_overrides_ticket,
            rule_has_agent,
            task_has_team,
            has_returns_to,
            returns_to_is_worker,
            has_template,
            template_matches_worker_or_principal,
        )
    }
}

pub fn new_work_has_ticket(work_kind_tag: u8, has_optional_task_id: bool) -> bool {
    unsafe { ffi::aq_bridge_new_work_has_ticket(work_kind_tag, has_optional_task_id) }
}

pub fn new_work_browsers_has_notice(browsers_kind_tag: u8, steps_count: usize) -> bool {
    unsafe { ffi::aq_bridge_new_work_browsers_has_notice(browsers_kind_tag, steps_count) }
}

pub fn new_work_strip_team_browser_notice_len(old_context: &[u8], acceptance: &[u8]) -> usize {
    unsafe {
        ffi::aq_bridge_new_work_strip_team_browser_notice_len(
            old_context.as_ptr(),
            old_context.len(),
            acceptance.as_ptr(),
            acceptance.len(),
        )
    }
}

pub fn new_work_strip_agent_browser_notice_len(
    old_context: &[u8],
    has_last_text: bool,
    last_text: &[u8],
) -> usize {
    unsafe {
        ffi::aq_bridge_new_work_strip_agent_browser_notice_len(
            old_context.as_ptr(),
            old_context.len(),
            has_last_text,
            last_text.as_ptr(),
            last_text.len(),
        )
    }
}

pub fn rights_kept_by_refusal_kind(
    kept_kind_tag: u8,
    role_builtin: bool,
    rule_scope_tag: u8,
    rule_locked: bool,
    right_group_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_rights_kept_by_refusal_kind(
            kept_kind_tag,
            role_builtin,
            rule_scope_tag,
            rule_locked,
            right_group_tag,
        )
    }
}

pub fn rights_kept_by_place_tag(
    kept_kind_tag: u8,
    role_builtin: bool,
    rule_scope_tag: u8,
    right_group_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_rights_kept_by_place_tag(
            kept_kind_tag,
            role_builtin,
            rule_scope_tag,
            right_group_tag,
        )
    }
}

pub fn rights_under_role_qa_grants_browser(
    policy_archived: bool,
    role_builtin: bool,
    role_id: &[u8],
    browser_decided_by_tag: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_rights_under_role_qa_grants_browser(
            policy_archived,
            role_builtin,
            role_id.as_ptr(),
            role_id.len(),
            browser_decided_by_tag,
        )
    }
}

pub fn rights_under_role_locks_workspace_edit(
    policy_archived: bool,
    agent_kind_tag: u8,
    role_restricted: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_rights_under_role_locks_workspace_edit(
            policy_archived,
            agent_kind_tag,
            role_restricted,
        )
    }
}

pub fn delegation_after_turn_start_moves(
    state_tag: u8,
    has_blocker: bool,
    blocker_kind_tag: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_delegation_after_turn_start_moves(state_tag, has_blocker, blocker_kind_tag)
    }
}

pub fn delegation_concerns_issuer(
    state_tag: u8,
    has_blocker: bool,
    blocker_kind_tag: u8,
    blocker_has_ref: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_delegation_concerns_issuer(
            state_tag,
            has_blocker,
            blocker_kind_tag,
            blocker_has_ref,
        )
    }
}

pub fn delegation_whose_move(
    state_tag: u8,
    has_blocker: bool,
    blocker_kind_tag: u8,
    blocker_has_ref: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_delegation_whose_move(
            state_tag,
            has_blocker,
            blocker_kind_tag,
            blocker_has_ref,
        )
    }
}

pub fn delegation_settle_step(has_lacks: bool, outcome_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_delegation_settle_step(has_lacks, outcome_tag) }
}

pub fn midturn_next_words_of(
    reads_tag: u8,
    opens_files: bool,
    is_program_cmd: bool,
    has_files: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_midturn_next_words_of(reads_tag, opens_files, is_program_cmd, has_files)
    }
}

pub fn midturn_wake_is_typed(
    is_policy: bool,
    is_channel: bool,
    source_tag: u8,
    from_is_agent: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_midturn_wake_is_typed(is_policy, is_channel, source_tag, from_is_agent)
    }
}

pub fn midturn_wake_has_to_wait(
    is_typed_command: bool,
    turn_opens_files: bool,
    has_files: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_midturn_wake_has_to_wait(is_typed_command, turn_opens_files, has_files)
    }
}

pub fn midturn_wake_is_of_this_turn(
    created_at_ms: u64,
    has_released_at: bool,
    released_at_ms: u64,
    turn_started_at_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_midturn_wake_is_of_this_turn(
            created_at_ms,
            has_released_at,
            released_at_ms,
            turn_started_at_ms,
        )
    }
}

pub fn midturn_wake_eligible_with_letters(
    is_typed: bool,
    source_tag: u8,
    has_turn: bool,
    steer_into_matches_turn: bool,
    from_is_agent: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_midturn_wake_eligible_with_letters(
            is_typed,
            source_tag,
            has_turn,
            steer_into_matches_turn,
            from_is_agent,
        )
    }
}

pub fn midturn_takes_mask(
    started_at_ms: u64,
    eligible: &[bool],
    has_to_wait: &[bool],
    source_tags: &[u8],
    created_at_ms: &[u64],
    released_at_ms: &[u64],
    out_take: &mut [u8],
) -> usize {
    unsafe {
        ffi::aq_bridge_midturn_takes_mask(
            started_at_ms,
            eligible.as_ptr(),
            eligible.len(),
            has_to_wait.as_ptr(),
            has_to_wait.len(),
            source_tags.as_ptr(),
            source_tags.len(),
            created_at_ms.as_ptr(),
            created_at_ms.len(),
            released_at_ms.as_ptr(),
            released_at_ms.len(),
            out_take.as_mut_ptr(),
            out_take.len(),
        )
    }
}

// ── Batch Kova-18 (ABI v21) safe Rust wrappers ──────────────────────────────────────────

pub fn app_map_answer_note_kind(found_count: usize, any_has_on: bool, question: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_app_map_answer_note_kind(
            found_count,
            any_has_on,
            question.as_ptr(),
            question.len(),
        )
    }
}

pub fn app_map_answer_how_mode(has_how: bool, found_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_app_map_answer_how_mode(has_how, found_count) }
}

pub fn app_map_answer_spot_id_kind(
    level_tag: u8,
    has_project_id: bool,
    has_assistant_id: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_app_map_answer_spot_id_kind(level_tag, has_project_id, has_assistant_id)
    }
}

pub fn app_map_answer_who_sets_mode(has_set_tool: bool, hand_tag: u8, who: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_app_map_answer_who_sets_mode(has_set_tool, hand_tag, who.as_ptr(), who.len())
    }
}

pub fn app_map_answer_by_whom_mode(
    has_any_has: bool,
    has_any_off: bool,
    has_why: bool,
    has_who: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_app_map_answer_by_whom_mode(has_any_has, has_any_off, has_why, has_who)
    }
}

pub fn assistant_words_place_flags(
    is_main: bool,
    about: &[u8],
    others_count: usize,
    gives_tasks: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_assistant_words_place_flags(
            is_main,
            about.as_ptr(),
            about.len(),
            others_count,
            gives_tasks,
        )
    }
}

pub fn assistant_words_other_about_is_blank(about: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_assistant_words_other_about_is_blank(about.as_ptr(), about.len()) }
}

pub fn assistant_words_wishes_trim_span(instructions: &[u8]) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let non_empty = unsafe {
        ffi::aq_bridge_assistant_words_wishes_trim_span(
            instructions.as_ptr(),
            instructions.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    non_empty.then_some((span[0], span[1]))
}

pub fn assistant_words_one_line_len(text: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_assistant_words_one_line_len(text.as_ptr(), text.len()) }
}

pub fn backlog_brief_description_mode(
    continued: bool,
    takes_prompts: bool,
    description: &[u8],
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_brief_description_mode(
            continued,
            takes_prompts,
            description.as_ptr(),
            description.len(),
        )
    }
}

pub fn backlog_brief_section_mask(
    continued: bool,
    has_meanwhile: bool,
    review_round: u32,
    has_related: bool,
    earlier_comments: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_brief_section_mask(
            continued,
            has_meanwhile,
            review_round,
            has_related,
            earlier_comments,
        )
    }
}

pub fn backlog_brief_relation_label_tag(link_kind_tag: u8, outgoing: bool) -> u8 {
    unsafe { ffi::aq_bridge_backlog_brief_relation_label_tag(link_kind_tag, outgoing) }
}

pub fn backlog_brief_quote_span(text: &[u8]) -> (bool, usize, usize) {
    let mut span = [0usize; 2];
    let shortened = unsafe {
        ffi::aq_bridge_backlog_brief_quote_span(
            text.as_ptr(),
            text.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    (shortened, span[0], span[1])
}

pub fn backlog_brief_review_round_display(review_round: u32) -> u32 {
    unsafe { ffi::aq_bridge_backlog_brief_review_round_display(review_round) }
}

pub fn backlog_brief_news_flags(
    news_kind_tag: u8,
    merged: bool,
    ready_count: usize,
    has_why: bool,
    last_words: &[u8],
) -> u8 {
    unsafe {
        ffi::aq_bridge_backlog_brief_news_flags(
            news_kind_tag,
            merged,
            ready_count,
            has_why,
            last_words.as_ptr(),
            last_words.len(),
        )
    }
}

pub fn backlog_settings_after_done_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_backlog_settings_after_done_parse(s.as_ptr(), s.len()) }
}

pub fn backlog_settings_key_slot(key: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_backlog_settings_key_slot(key.as_ptr(), key.len()) }
}

pub fn backlog_settings_is_set(key: &[u8], present_mask: u8) -> bool {
    unsafe { ffi::aq_bridge_backlog_settings_is_set(key.as_ptr(), key.len(), present_mask) }
}

pub fn backlog_settings_normalize_cmd_span(command: &[u8]) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let non_empty = unsafe {
        ffi::aq_bridge_backlog_settings_normalize_cmd_span(
            command.as_ptr(),
            command.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    non_empty.then_some((span[0], span[1]))
}

pub fn caller_project_scope_allows(scope_tag: u8, in_allowed_set: bool) -> bool {
    unsafe { ffi::aq_bridge_caller_project_scope_allows(scope_tag, in_allowed_set) }
}

pub fn caller_origin_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_caller_origin_parse(s.as_ptr(), s.len()) }
}

pub fn caller_scope_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_caller_scope_parse(s.as_ptr(), s.len()) }
}

pub fn caller_can_mutate_project(
    caller_scope_tag: u8,
    project_scope_tag: u8,
    in_allowed_set: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_caller_can_mutate_project(
            caller_scope_tag,
            project_scope_tag,
            in_allowed_set,
        )
    }
}

pub fn chat_page_utf8_floor_char_boundary(text: &[u8], index: usize) -> usize {
    unsafe { ffi::aq_bridge_chat_page_utf8_floor_char_boundary(text.as_ptr(), text.len(), index) }
}

pub fn chat_page_shorten_tool_field(text: &[u8], is_output: bool, compact: bool) -> (u8, usize) {
    let mut cut = [0usize; 1];
    let action = unsafe {
        ffi::aq_bridge_chat_page_shorten_tool_field(
            text.as_ptr(),
            text.len(),
            is_output,
            compact,
            cut.as_mut_ptr(),
            cut.len(),
        )
    };
    (action, cut[0])
}

pub fn chat_page_json_kind_shortenable(json_kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_chat_page_json_kind_shortenable(json_kind_tag) }
}

pub fn chat_page_limit_value(kind_tag: u8) -> usize {
    unsafe { ffi::aq_bridge_chat_page_limit_value(kind_tag) }
}

pub fn context_identity_kind_label_tag(kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_context_identity_kind_label_tag(kind_tag) }
}

pub fn context_identity_project_line_mode(project_name: &[u8], project_path: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_context_identity_project_line_mode(
            project_name.as_ptr(),
            project_name.len(),
            project_path.as_ptr(),
            project_path.len(),
        )
    }
}

pub fn context_identity_includes_assistant_scope(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_context_identity_includes_assistant_scope(kind_tag) }
}

pub fn context_identity_header_line_count(
    kind_tag: u8,
    project_name: &[u8],
    project_path: &[u8],
) -> usize {
    unsafe {
        ffi::aq_bridge_context_identity_header_line_count(
            kind_tag,
            project_name.as_ptr(),
            project_name.len(),
            project_path.as_ptr(),
            project_path.len(),
        )
    }
}

pub fn context_sections_compare_skills(
    slug_a: &[u8],
    id_a: &[u8],
    slug_b: &[u8],
    id_b: &[u8],
) -> i8 {
    unsafe {
        ffi::aq_bridge_context_sections_compare_skills(
            slug_a.as_ptr(),
            slug_a.len(),
            id_a.as_ptr(),
            id_a.len(),
            slug_b.as_ptr(),
            slug_b.len(),
            id_b.as_ptr(),
            id_b.len(),
        )
    }
}

pub fn context_sections_skill_part_mask(description: &[u8], body_md: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_context_sections_skill_part_mask(
            description.as_ptr(),
            description.len(),
            body_md.as_ptr(),
            body_md.len(),
        )
    }
}

pub fn context_sections_total_bytes(section_bytes: &[usize]) -> usize {
    unsafe {
        ffi::aq_bridge_context_sections_total_bytes(section_bytes.as_ptr(), section_bytes.len())
    }
}

pub fn context_sections_rendered_prompt_bytes(
    title_bytes: &[usize],
    content_bytes: &[usize],
) -> usize {
    unsafe {
        ffi::aq_bridge_context_sections_rendered_prompt_bytes(
            title_bytes.as_ptr(),
            title_bytes.len(),
            content_bytes.as_ptr(),
            content_bytes.len(),
        )
    }
}

pub fn context_assembler_file_access(has_enabled_tools: bool, workspace_edit_allowed: bool) -> u8 {
    unsafe {
        ffi::aq_bridge_context_assembler_file_access(has_enabled_tools, workspace_edit_allowed)
    }
}

pub fn context_assembler_position_mask(kind_tag: u8, has_limits: bool, has_seat_news: bool) -> u8 {
    unsafe { ffi::aq_bridge_context_assembler_position_mask(kind_tag, has_limits, has_seat_news) }
}

pub fn context_assembler_persona_source(custom_prompt: &[u8], role_instructions: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_context_assembler_persona_source(
            custom_prompt.as_ptr(),
            custom_prompt.len(),
            role_instructions.as_ptr(),
            role_instructions.len(),
        )
    }
}

pub fn context_assembler_memory_sections_mask(
    memory_mode_tag: u8,
    always_memorize: bool,
    has_memory_save: bool,
    memory_index_md: &[u8],
) -> u8 {
    unsafe {
        ffi::aq_bridge_context_assembler_memory_sections_mask(
            memory_mode_tag,
            always_memorize,
            has_memory_save,
            memory_index_md.as_ptr(),
            memory_index_md.len(),
        )
    }
}

pub fn context_assembler_include_wishes(kind_tag: u8, standing_instructions: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_context_assembler_include_wishes(
            kind_tag,
            standing_instructions.as_ptr(),
            standing_instructions.len(),
        )
    }
}

pub fn context_assembler_extra_gates_mask(
    minimal: bool,
    include_in_minimal: bool,
    shares_folder: bool,
    has_enabled_tools: bool,
    workspace_edit_allowed: bool,
    has_task_type: bool,
    has_work_type: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_context_assembler_extra_gates_mask(
            minimal,
            include_in_minimal,
            shares_folder,
            has_enabled_tools,
            workspace_edit_allowed,
            has_task_type,
            has_work_type,
        )
    }
}

pub fn conversation_use_tokens_add(
    cur_vals: &[u64; 5],
    cur_at_least: bool,
    add_vals: &[u64; 6],
) -> ([u64; 5], bool) {
    let mut out = [0u64; 5];
    let at_least = unsafe {
        ffi::aq_bridge_conversation_use_tokens_add(
            cur_vals.as_ptr(),
            cur_vals.len(),
            cur_at_least,
            add_vals.as_ptr(),
            add_vals.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    (out, at_least)
}

pub fn conversation_use_turn_lacks_flags(
    is_over: bool,
    cur_lacks_tokens: bool,
    cur_lacks_cost: bool,
    has_tokens: bool,
    are_tokens_at_least: bool,
    has_cost: bool,
    is_cost_at_least: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_conversation_use_turn_lacks_flags(
            is_over,
            cur_lacks_tokens,
            cur_lacks_cost,
            has_tokens,
            are_tokens_at_least,
            has_cost,
            is_cost_at_least,
        )
    }
}

pub fn conversation_use_compare_model_used(
    a_has_cost: bool,
    a_cost_bits: u64,
    a_turns: u64,
    b_has_cost: bool,
    b_cost_bits: u64,
    b_turns: u64,
) -> i8 {
    unsafe {
        ffi::aq_bridge_conversation_use_compare_model_used(
            a_has_cost,
            a_cost_bits,
            a_turns,
            b_has_cost,
            b_cost_bits,
            b_turns,
        )
    }
}

pub fn conversation_use_sum_worked_ms(worked_ms: &[u64]) -> u64 {
    unsafe { ffi::aq_bridge_conversation_use_sum_worked_ms(worked_ms.as_ptr(), worked_ms.len()) }
}

pub fn conversation_use_has_cost_shares(without_price_count: usize, shares_present: bool) -> bool {
    unsafe { ffi::aq_bridge_conversation_use_has_cost_shares(without_price_count, shares_present) }
}

pub fn copies_refuse_copy_reason(kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_copies_refuse_copy_reason(kind_tag) }
}

pub fn copies_without_word_span(name: &[u8], word_tag: u8) -> (bool, usize, usize) {
    let mut span = [0usize; 2];
    let stripped = unsafe {
        ffi::aq_bridge_copies_without_word_span(
            name.as_ptr(),
            name.len(),
            word_tag,
            span.as_mut_ptr(),
            span.len(),
        )
    };
    (stripped, span[0], span[1])
}

pub fn copies_stand_alone_keeps_provider(
    own_has_provider: bool,
    own_provider: &[u8],
    saved_has_provider: bool,
    saved_provider: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_copies_stand_alone_keeps_provider(
            own_has_provider,
            own_provider.as_ptr(),
            own_provider.len(),
            saved_has_provider,
            saved_provider.as_ptr(),
            saved_provider.len(),
        )
    }
}

pub fn copies_template_not_kept_mask(
    setup_env_len: usize,
    profile_env_len: usize,
    beside_group: bool,
    profile_has_group: bool,
    beside_first_message: bool,
    beside_memory: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_copies_template_not_kept_mask(
            setup_env_len,
            profile_env_len,
            beside_group,
            profile_has_group,
            beside_first_message,
            beside_memory,
        )
    }
}

pub fn copies_template_portrait_uses_followed(portrait_is_template: bool) -> bool {
    unsafe { ffi::aq_bridge_copies_template_portrait_uses_followed(portrait_is_template) }
}

pub fn hub_anomaly_quota_dismissal_matches(finding_id: &[u8], stored_id: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_hub_anomaly_quota_dismissal_matches(
            finding_id.as_ptr(),
            finding_id.len(),
            stored_id.as_ptr(),
            stored_id.len(),
        )
    }
}

pub fn hub_anomaly_quota_account_is_default(account_key: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_hub_anomaly_quota_account_is_default(account_key.as_ptr(), account_key.len())
    }
}

pub fn hub_anomaly_auto_paused_trigger_fires(
    enabled: bool,
    consecutive_failures: u32,
    pause_after_failures: u32,
) -> bool {
    unsafe {
        ffi::aq_bridge_hub_anomaly_auto_paused_trigger_fires(
            enabled,
            consecutive_failures,
            pause_after_failures,
        )
    }
}

pub fn hub_anomaly_quota_severity(used_percent: f64) -> u8 {
    unsafe { ffi::aq_bridge_hub_anomaly_quota_severity(used_percent) }
}

pub fn hub_anomaly_branch_collision_place(has_project_id: bool, has_task_id: bool) -> u8 {
    unsafe { ffi::aq_bridge_hub_anomaly_branch_collision_place(has_project_id, has_task_id) }
}

pub fn hub_anomaly_id_uses_occurrence(occ: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hub_anomaly_id_uses_occurrence(occ.as_ptr(), occ.len()) }
}

pub fn hub_home_folder_name_match_verdict(exact_id_found: bool, fitting_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_hub_home_folder_name_match_verdict(exact_id_found, fitting_count) }
}

pub fn hub_home_folder_path_outcome(
    has_inside: bool,
    missing_count: usize,
    any_missing_empty: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_hub_home_folder_path_outcome(has_inside, missing_count, any_missing_empty)
    }
}

pub fn hub_home_folder_has_empty_segment(path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hub_home_folder_has_empty_segment(path.as_ptr(), path.len()) }
}

pub fn hub_home_folder_count_segments(path: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_hub_home_folder_count_segments(path.as_ptr(), path.len()) }
}

pub fn hub_home_folder_walk_path_indices(
    start_idx: usize,
    parent_idx: &[usize],
    out_order: &mut [usize],
) -> usize {
    unsafe {
        ffi::aq_bridge_hub_home_folder_walk_path_indices(
            start_idx,
            parent_idx.as_ptr(),
            parent_idx.len(),
            out_order.as_mut_ptr(),
            out_order.len(),
        )
    }
}

pub fn hub_workspace_kind_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_hub_workspace_kind_parse(s.as_ptr(), s.len()) }
}

pub fn hub_dispatch_status_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_hub_dispatch_status_parse(s.as_ptr(), s.len()) }
}

pub fn hub_anomaly_severity_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_hub_anomaly_severity_parse(s.as_ptr(), s.len()) }
}

pub fn hub_anomaly_category_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_hub_anomaly_category_parse(s.as_ptr(), s.len()) }
}

pub fn hub_turn_silence_remaining_ms(has_ends_at: bool, ends_at_ms: u64, now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_hub_turn_silence_remaining_ms(has_ends_at, ends_at_ms, now_ms) }
}

pub fn instruction_news_section_changed(
    was_present: bool,
    content_eq: bool,
    arrived: bool,
    was_spoken_of: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_instruction_news_section_changed(
            was_present,
            content_eq,
            arrived,
            was_spoken_of,
        )
    }
}

pub fn instruction_news_section_gone(
    in_after: bool,
    in_known: bool,
    arrived: bool,
    was_spoken_of: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_instruction_news_section_gone(in_after, in_known, arrived, was_spoken_of)
    }
}

pub fn instruction_news_emit_mode(
    now_len: usize,
    changed_len: usize,
    gone_len: usize,
    any_names_another: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_instruction_news_emit_mode(now_len, changed_len, gone_len, any_names_another)
    }
}

pub fn instruction_news_trim_heading_span(line: &[u8]) -> (usize, usize) {
    let mut span = [0usize; 2];
    let _ = unsafe {
        ffi::aq_bridge_instruction_news_trim_heading_span(
            line.as_ptr(),
            line.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    (span[0], span[1])
}

pub fn instruction_news_line_matches_ascii_ci(
    line: &[u8],
    own_title: &[u8],
    other_title: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_instruction_news_line_matches_ascii_ci(
            line.as_ptr(),
            line.len(),
            own_title.as_ptr(),
            own_title.len(),
            other_title.as_ptr(),
            other_title.len(),
        )
    }
}

pub fn memory_folders_one_line_into(text: &[u8], out: &mut [u8]) -> usize {
    unsafe {
        ffi::aq_bridge_memory_folders_one_line_into(
            text.as_ptr(),
            text.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    }
}

pub fn memory_folders_trim_slashes_span(path: &[u8]) -> (usize, usize) {
    let mut span = [0usize; 2];
    let _ = unsafe {
        ffi::aq_bridge_memory_folders_trim_slashes_span(
            path.as_ptr(),
            path.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    (span[0], span[1])
}

pub fn memory_folders_key_lies_in(path_key: &[u8], folder_key: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_memory_folders_key_lies_in(
            path_key.as_ptr(),
            path_key.len(),
            folder_key.as_ptr(),
            folder_key.len(),
        )
    }
}

pub fn memory_folders_choose_rollup_depth(count_d1: usize, count_d2: usize, count_d3: usize) -> u8 {
    unsafe { ffi::aq_bridge_memory_folders_choose_rollup_depth(count_d1, count_d2, count_d3) }
}

pub fn memory_folders_missing_hint_kind(folders_count: usize, paths_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_memory_folders_missing_hint_kind(folders_count, paths_count) }
}

pub fn memory_pointer_owner_rank(
    note_scope_tag: u8,
    scope_id: &[u8],
    in_names: bool,
    in_own: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_memory_pointer_owner_rank(
            note_scope_tag,
            scope_id.as_ptr(),
            scope_id.len(),
            in_names,
            in_own,
        )
    }
}

pub fn memory_pointer_heading_kind(rank: u8, is_assistant_kind: bool) -> u8 {
    unsafe { ffi::aq_bridge_memory_pointer_heading_kind(rank, is_assistant_kind) }
}

pub fn memory_pointer_only_folders(notes_count: usize) -> bool {
    unsafe { ffi::aq_bridge_memory_pointer_only_folders(notes_count) }
}

pub fn memory_pointer_folder_line_flags(count: usize, folder_empty: bool) -> u8 {
    unsafe { ffi::aq_bridge_memory_pointer_folder_line_flags(count, folder_empty) }
}

pub fn memory_pointer_how_to_read_mask(
    only_folders: bool,
    has_memory_list: bool,
    has_memory_get: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_memory_pointer_how_to_read_mask(
            only_folders,
            has_memory_list,
            has_memory_get,
        )
    }
}

pub fn module_patch_root_kind_verdict(json_kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_module_patch_root_kind_verdict(json_kind_tag) }
}

pub fn module_patch_is_unchanged_echo(
    has_before: bool,
    is_clear: bool,
    parsed_or_canon_eq: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_module_patch_is_unchanged_echo(has_before, is_clear, parsed_or_canon_eq)
    }
}

pub fn module_patch_external_key_verdict(
    patch_present: bool,
    unchanged_echo: bool,
    remote_writable: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_module_patch_external_key_verdict(
            patch_present,
            unchanged_echo,
            remote_writable,
        )
    }
}

pub fn module_patch_apply_key_action(
    unchanged_echo: bool,
    is_registered: bool,
    scope_allowed: bool,
    is_clear: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_module_patch_apply_key_action(
            unchanged_echo,
            is_registered,
            scope_allowed,
            is_clear,
        )
    }
}

pub fn module_patch_should_prune_module(remaining_keys: usize) -> bool {
    unsafe { ffi::aq_bridge_module_patch_should_prune_module(remaining_keys) }
}

pub fn module_schema_map_key_matches(pattern_tag: u8, max_len: usize, key: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_module_schema_map_key_matches(pattern_tag, max_len, key.as_ptr(), key.len())
    }
}

pub fn module_schema_check_int_range(micros: i128, min_val: i64, max_val: i64) -> u8 {
    let bits = micros as u128;
    let lo = bits as u64;
    let hi = (bits >> 64) as u64;
    unsafe { ffi::aq_bridge_module_schema_check_int_range(lo, hi, min_val, max_val) }
}

pub fn module_schema_check_usd_cents_range(micros: i128, min_cents: i64, max_cents: i64) -> bool {
    let bits = micros as u128;
    let lo = bits as u64;
    let hi = (bits >> 64) as u64;
    unsafe { ffi::aq_bridge_module_schema_check_usd_cents_range(lo, hi, min_cents, max_cents) }
}

pub fn module_schema_check_text_len(text: &[u8], max_chars: usize) -> bool {
    unsafe { ffi::aq_bridge_module_schema_check_text_len(text.as_ptr(), text.len(), max_chars) }
}

pub fn module_schema_adapter_map_entry_verdict(
    key_valid: bool,
    has_schema: bool,
    has_prev: bool,
    prev_eq_val: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_module_schema_adapter_map_entry_verdict(
            key_valid,
            has_schema,
            has_prev,
            prev_eq_val,
        )
    }
}

pub fn module_schema_check_collection_bounds(depth: usize, len: usize, max_len: usize) -> u8 {
    unsafe { ffi::aq_bridge_module_schema_check_collection_bounds(depth, len, max_len) }
}

pub fn project_ref_is_active(has_archived_at: bool) -> bool {
    unsafe { ffi::aq_bridge_project_ref_is_active(has_archived_at) }
}

pub fn project_ref_trim_named_span(named: Option<&[u8]>) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let (has_named, bytes): (bool, &[u8]) = match named {
        Some(b) => (true, b),
        None => (false, &[]),
    };
    let non_empty = unsafe {
        ffi::aq_bridge_project_ref_trim_named_span(
            has_named,
            bytes.as_ptr(),
            bytes.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    non_empty.then_some((span[0], span[1]))
}

pub fn project_ref_match_verdict(
    has_nonempty_name: bool,
    exact_id_found: bool,
    same_name_count: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_project_ref_match_verdict(has_nonempty_name, exact_id_found, same_name_count)
    }
}

pub fn project_ref_list_is_empty(count: usize) -> bool {
    unsafe { ffi::aq_bridge_project_ref_list_is_empty(count) }
}

pub fn protocol_engine_api_compat() -> u32 {
    unsafe { ffi::aq_bridge_protocol_engine_api_compat() }
}

pub fn protocol_engine_phase_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_protocol_engine_phase_parse(s.as_ptr(), s.len()) }
}

pub fn protocol_awake_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_protocol_awake_state_parse(s.as_ptr(), s.len()) }
}

pub fn protocol_power_source_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_protocol_power_source_parse(s.as_ptr(), s.len()) }
}

pub fn protocol_error_code_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_protocol_error_code_parse(s.as_ptr(), s.len()) }
}

pub fn protocol_control_op_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_protocol_control_op_parse(s.as_ptr(), s.len()) }
}

pub fn questions_evidence_is_eligible(
    kind_tag: u8,
    state_tag: u8,
    has_action: bool,
    has_relayed_by: bool,
    has_lead: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_questions_evidence_is_eligible(
            kind_tag,
            state_tag,
            has_action,
            has_relayed_by,
            has_lead,
        )
    }
}

pub fn questions_evidence_segment_nonblank(text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_questions_evidence_segment_nonblank(text.as_ptr(), text.len()) }
}

pub fn questions_evidence_include_answer_text(
    eligible: bool,
    has_answer_text: bool,
    answer_text: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_questions_evidence_include_answer_text(
            eligible,
            has_answer_text,
            answer_text.as_ptr(),
            answer_text.len(),
        )
    }
}

pub fn session_brief_handover_message_plan(own_msg: Option<&[u8]>) -> (u8, usize, usize) {
    let mut span = [0usize; 2];
    let (has_own, bytes): (bool, &[u8]) = match own_msg {
        Some(b) => (true, b),
        None => (false, &[]),
    };
    let mode = unsafe {
        ffi::aq_bridge_session_brief_handover_message_plan(
            has_own,
            bytes.as_ptr(),
            bytes.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    (mode, span[0], span[1])
}

pub fn session_brief_handover_budget(
    head_chars: usize,
    title_chars: usize,
    request_chars: usize,
) -> usize {
    unsafe { ffi::aq_bridge_session_brief_handover_budget(head_chars, title_chars, request_chars) }
}

pub fn session_brief_said_flags(said_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_session_brief_said_flags(said_tag) }
}

pub fn session_brief_bad_end_kind(exec_state_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_session_brief_bad_end_kind(exec_state_tag) }
}

pub fn session_brief_dedup_earlier_bad_ends(earlier_tags: &[u8], out_kinds: &mut [u8]) -> usize {
    unsafe {
        ffi::aq_bridge_session_brief_dedup_earlier_bad_ends(
            earlier_tags.as_ptr(),
            earlier_tags.len(),
            out_kinds.as_mut_ptr(),
            out_kinds.len(),
        )
    }
}

pub fn session_brief_outcome_notice_mask(
    alone: bool,
    prompt_must_stand_first: bool,
    about_forks: usize,
    total_notice: usize,
    unanswered_count: usize,
) -> u8 {
    unsafe {
        ffi::aq_bridge_session_brief_outcome_notice_mask(
            alone,
            prompt_must_stand_first,
            about_forks,
            total_notice,
            unanswered_count,
        )
    }
}

pub fn session_left_why_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_session_left_why_parse(s.as_ptr(), s.len()) }
}

pub fn session_left_reason_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_session_left_reason_parse(s.as_ptr(), s.len()) }
}

pub fn session_left_reason_is_fork_specific(reason_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_session_left_reason_is_fork_specific(reason_tag) }
}

pub fn session_left_folder_has_stays_clause(why_tag: u8, has_path: bool) -> bool {
    unsafe { ffi::aq_bridge_session_left_folder_has_stays_clause(why_tag, has_path) }
}

pub fn setting_changes_kept_limit() -> usize {
    unsafe { ffi::aq_bridge_setting_changes_kept_limit() }
}

pub fn setting_changes_core_spec_tracked(scope_in_spec: bool, is_kept_by_agent: bool) -> bool {
    unsafe { ffi::aq_bridge_setting_changes_core_spec_tracked(scope_in_spec, is_kept_by_agent) }
}

pub fn setting_changes_diff_mode(values_equal: bool, are_variables: bool) -> u8 {
    unsafe { ffi::aq_bridge_setting_changes_diff_mode(values_equal, are_variables) }
}

pub fn setting_changes_var_entry_action(in_before: bool, in_after: bool, values_equal: bool) -> u8 {
    unsafe { ffi::aq_bridge_setting_changes_var_entry_action(in_before, in_after, values_equal) }
}

pub fn setting_specs_find_index(key: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_setting_specs_find_index(key.as_ptr(), key.len()) }
}

pub fn setting_specs_scope_mask(idx: u8) -> u8 {
    unsafe { ffi::aq_bridge_setting_specs_scope_mask(idx) }
}

pub fn setting_specs_accepts_kind(idx: u8) -> u8 {
    unsafe { ffi::aq_bridge_setting_specs_accepts_kind(idx) }
}

pub fn setting_specs_changed_by_kind(idx: u8) -> u8 {
    unsafe { ffi::aq_bridge_setting_specs_changed_by_kind(idx) }
}

pub fn setting_specs_flags(idx: u8) -> u8 {
    unsafe { ffi::aq_bridge_setting_specs_flags(idx) }
}

pub fn team_identity_branch_slot_kind_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_identity_branch_slot_kind_parse(s.as_ptr(), s.len()) }
}

pub fn team_identity_lane_is_main(root_discriminator: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_team_identity_lane_is_main(
            root_discriminator.as_ptr(),
            root_discriminator.len(),
        )
    }
}

pub fn team_identity_split_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_identity_split_state_parse(s.as_ptr(), s.len()) }
}

pub fn team_identity_branch_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_identity_branch_state_parse(s.as_ptr(), s.len()) }
}

pub fn team_identity_delivery_kind_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_identity_delivery_kind_parse(s.as_ptr(), s.len()) }
}

pub fn team_identity_continuation_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_team_identity_continuation_state_parse(s.as_ptr(), s.len()) }
}

pub fn team_place_is_ordered_step_kind(node_kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_team_place_is_ordered_step_kind(node_kind_tag) }
}

pub fn team_place_go_on_should_visit(
    in_path: bool,
    has_known_depth: bool,
    known_depth: usize,
    path_len: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_place_go_on_should_visit(
            in_path,
            has_known_depth,
            known_depth,
            path_len,
        )
    }
}

pub fn team_place_start_node_index(node_kinds: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_team_place_start_node_index(node_kinds.as_ptr(), node_kinds.len()) }
}

pub fn team_place_select_run_step(
    steps_count: usize,
    order_pos: &[usize],
    ended: &[bool],
    superseded: &[bool],
    created_at_ms: &[u64],
) -> Option<(usize, usize)> {
    let mut out = [0usize; 2];
    let found = unsafe {
        ffi::aq_bridge_team_place_select_run_step(
            steps_count,
            order_pos.as_ptr(),
            order_pos.len(),
            ended.as_ptr(),
            ended.len(),
            superseded.as_ptr(),
            superseded.len(),
            created_at_ms.as_ptr(),
            created_at_ms.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    found.then_some((out[0], out[1]))
}

pub fn team_shared_same_agent(
    node_idx: usize,
    node_continues_idx: usize,
    other_idx: usize,
    other_continues_idx: usize,
    node_count: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_shared_same_agent(
            node_idx,
            node_continues_idx,
            other_idx,
            other_continues_idx,
            node_count,
        )
    }
}

pub fn team_shared_as_worked_inherit_mask(
    has_first: bool,
    node_has_role: bool,
    node_has_prompt: bool,
    node_has_model: bool,
    node_has_effort: bool,
    node_has_provider: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_shared_as_worked_inherit_mask(
            has_first,
            node_has_role,
            node_has_prompt,
            node_has_model,
            node_has_effort,
            node_has_provider,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn team_shared_check_conversation_mask(
    has_continues: bool,
    node_is_agent: bool,
    first_exists: bool,
    first_is_agent: bool,
    same_node: bool,
    first_has_continues: bool,
    node_has_agent_id: bool,
    node_has_provider: bool,
    provider_matches_first: bool,
    follow_each_other: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_shared_check_conversation_mask(
            has_continues,
            node_is_agent,
            first_exists,
            first_is_agent,
            same_node,
            first_has_continues,
            node_has_agent_id,
            node_has_provider,
            provider_matches_first,
            follow_each_other,
        )
    }
}

pub fn team_shared_check_fallback_invalid(
    has_fallback_provider: bool,
    shared_steps_count: usize,
    effective_provider_matches_fallback: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_shared_check_fallback_invalid(
            has_fallback_provider,
            shared_steps_count,
            effective_provider_matches_fallback,
        )
    }
}

pub fn team_shared_warn_own_judge(read_only: bool, has_continues_step: bool) -> bool {
    unsafe { ffi::aq_bridge_team_shared_warn_own_judge(read_only, has_continues_step) }
}

pub fn telemetry_stats_format_plan_share_mode(percent: f64) -> u8 {
    unsafe { ffi::aq_bridge_telemetry_stats_format_plan_share_mode(percent) }
}

pub fn telemetry_stats_compute_plan_share(
    window_used_percent: f64,
    subject_cost_usd: f64,
    window_total_cost_usd: f64,
    has_window_kind: bool,
) -> f64 {
    unsafe {
        ffi::aq_bridge_telemetry_stats_compute_plan_share(
            window_used_percent,
            subject_cost_usd,
            window_total_cost_usd,
            has_window_kind,
        )
    }
}

pub fn telemetry_stats_efficiency_is_partial(
    shipped: u64,
    measured: u64,
    any_item_partial: bool,
    any_period_partial: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_telemetry_stats_efficiency_is_partial(
            shipped,
            measured,
            any_item_partial,
            any_period_partial,
        )
    }
}

pub fn telemetry_stats_nonneg_finite_valid(val: f64) -> bool {
    unsafe { ffi::aq_bridge_telemetry_stats_nonneg_finite_valid(val) }
}

pub fn telemetry_stats_cost_per_shipped(attributable_sum: f64, shipped: u64, measured: u64) -> f64 {
    unsafe { ffi::aq_bridge_telemetry_stats_cost_per_shipped(attributable_sum, shipped, measured) }
}

// ── Batch Kova-19 (ABI v22 — final 18 logic-bearing aq-core modules) ─────────────────────────

pub fn effective_settings_memory_mode(
    agent_kind_tag: u8,
    has_explicit: bool,
    explicit_mode_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_effective_settings_memory_mode(
            agent_kind_tag,
            has_explicit,
            explicit_mode_tag,
        )
    }
}

pub fn effective_settings_bool_flag(
    default_on: bool,
    has_sourced: bool,
    sourced_value: bool,
) -> bool {
    unsafe { ffi::aq_bridge_effective_settings_bool_flag(default_on, has_sourced, sourced_value) }
}

pub fn effective_settings_u32_with_default(
    has_sourced: bool,
    sourced_value: u32,
    default_value: u32,
) -> u32 {
    unsafe {
        ffi::aq_bridge_effective_settings_u32_with_default(
            has_sourced,
            sourced_value,
            default_value,
        )
    }
}

pub fn effective_settings_switched_off_memory(
    has_memory_enabled: bool,
    memory_enabled: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_effective_settings_switched_off_memory(has_memory_enabled, memory_enabled)
    }
}

pub fn effective_settings_steps_first_insert_pos(
    gives_way_idx: usize,
    has_own_idx: bool,
    own_idx: usize,
    own_names_program: bool,
    layer_count: usize,
) -> usize {
    unsafe {
        ffi::aq_bridge_effective_settings_steps_first_insert_pos(
            gives_way_idx,
            has_own_idx,
            own_idx,
            own_names_program,
            layer_count,
        )
    }
}

pub fn effective_settings_is_for_another_provider(
    last_scope_kind_tag: u8,
    has_usual_provider: bool,
    usual_provider: &[u8],
    has_runs_on: bool,
    runs_on: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_effective_settings_is_for_another_provider(
            last_scope_kind_tag,
            has_usual_provider,
            usual_provider.as_ptr(),
            usual_provider.len(),
            has_runs_on,
            runs_on.as_ptr(),
            runs_on.len(),
        )
    }
}

pub fn effective_settings_redacted_flag() -> bool {
    unsafe { ffi::aq_bridge_effective_settings_redacted_flag() }
}

pub fn effective_settings_redacted_count_matches(
    raw_env_count: usize,
    redacted_env_count: usize,
    raw_provider_env_count: usize,
    redacted_provider_env_count: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_effective_settings_redacted_count_matches(
            raw_env_count,
            redacted_env_count,
            raw_provider_env_count,
            redacted_provider_env_count,
        )
    }
}

pub fn effective_settings_redacted_scope_preserved(
    raw_scope_tag: u8,
    redacted_scope_tag: u8,
    raw_scope_id: &[u8],
    redacted_scope_id: &[u8],
    redacted_flag: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_effective_settings_redacted_scope_preserved(
            raw_scope_tag,
            redacted_scope_tag,
            raw_scope_id.as_ptr(),
            raw_scope_id.len(),
            redacted_scope_id.as_ptr(),
            redacted_scope_id.len(),
            redacted_flag,
        )
    }
}

pub fn error_log_times_header_mode(times: u32) -> u8 {
    unsafe { ffi::aq_bridge_error_log_times_header_mode(times) }
}

pub fn error_log_permission_mode_label_tag(has_mode: bool, mode_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_error_log_permission_mode_label_tag(has_mode, mode_tag) }
}

pub fn error_log_case_optional_mask(
    has_agent_name: bool,
    has_ran_with: bool,
    has_conversation_id: bool,
    has_turn_id: bool,
    has_exit_code: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_error_log_case_optional_mask(
            has_agent_name,
            has_ran_with,
            has_conversation_id,
            has_turn_id,
            has_exit_code,
        )
    }
}

pub fn error_log_case_line_count(optional_mask: u8, stack_len: usize) -> usize {
    unsafe { ffi::aq_bridge_error_log_case_line_count(optional_mask, stack_len) }
}

pub fn profile_changes_validate_nonempty(change_count: usize) -> bool {
    unsafe { ffi::aq_bridge_profile_changes_validate_nonempty(change_count) }
}

pub fn profile_changes_field_action(field_exists: bool, value_is_null: bool) -> u8 {
    unsafe { ffi::aq_bridge_profile_changes_field_action(field_exists, value_is_null) }
}

pub fn profile_changes_serialized_is_object(is_json_object: bool) -> bool {
    unsafe { ffi::aq_bridge_profile_changes_serialized_is_object(is_json_object) }
}

pub fn profile_changes_apply_plan(
    change_count: usize,
    profile_is_object: bool,
    all_keys_exist: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_profile_changes_apply_plan(change_count, profile_is_object, all_keys_exist)
    }
}

pub fn cut_secrets_exprs_is_string_prefix(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cut_secrets_exprs_is_string_prefix(word.as_ptr(), word.len()) }
}

pub fn cut_secrets_exprs_is_default_callee(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cut_secrets_exprs_is_default_callee(word.as_ptr(), word.len()) }
}

pub fn cut_secrets_exprs_is_behind_sign(before: &[u8], prefix: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_exprs_is_behind_sign(
            before.as_ptr(),
            before.len(),
            prefix.as_ptr(),
            prefix.len(),
        )
    }
}

pub fn cut_secrets_exprs_skip_generics_offset(rest: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_cut_secrets_exprs_skip_generics_offset(rest.as_ptr(), rest.len()) }
}

pub fn cut_secrets_exprs_is_default_call_open(
    open_char: u8,
    callee: &[u8],
    saw_new: bool,
    parent_is_default_call: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_exprs_is_default_call_open(
            open_char,
            callee.as_ptr(),
            callee.len(),
            saw_new,
            parent_is_default_call,
        )
    }
}

pub fn cut_secrets_exprs_quote_is_value(
    compares: bool,
    has_frame: bool,
    top_is_default_call: bool,
    top_open_char: u8,
    top_arg_index: usize,
    inside_names_secret_key: bool,
    behind_sign: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_exprs_quote_is_value(
            compares,
            has_frame,
            top_is_default_call,
            top_open_char,
            top_arg_index,
            inside_names_secret_key,
            behind_sign,
        )
    }
}

pub fn cut_secrets_exprs_qualifies_unassigned(
    starts_redacted: bool,
    is_one_of_two: bool,
    is_code_expr: bool,
    starts_new_or_await: bool,
    is_no_space_colon: bool,
    is_cond_or_multiline: bool,
    is_line_of_env: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_exprs_qualifies_unassigned(
            starts_redacted,
            is_one_of_two,
            is_code_expr,
            starts_new_or_await,
            is_no_space_colon,
            is_cond_or_multiline,
            is_line_of_env,
        )
    }
}

pub fn cut_secrets_exprs_is_multiline_call(value: &[u8], rest: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_exprs_is_multiline_call(
            value.as_ptr(),
            value.len(),
            rest.as_ptr(),
            rest.len(),
        )
    }
}

pub fn cut_secrets_keys_detect_quote_kind(rest: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_cut_secrets_keys_detect_quote_kind(rest.as_ptr(), rest.len()) }
}

pub fn cut_secrets_keys_floor_char_boundary(text: &[u8], max_bytes: usize) -> usize {
    unsafe {
        ffi::aq_bridge_cut_secrets_keys_floor_char_boundary(text.as_ptr(), text.len(), max_bytes)
    }
}

pub fn cut_secrets_keys_parse_quoted_segment(
    text: &[u8],
    start: usize,
) -> Option<(u8, usize, usize, usize, usize)> {
    let mut bounds = [0usize; 4];
    let kind = unsafe {
        ffi::aq_bridge_cut_secrets_keys_parse_quoted_segment(
            text.as_ptr(),
            text.len(),
            start,
            bounds.as_mut_ptr(),
            bounds.len(),
        )
    };
    (kind != 255).then_some((kind, bounds[0], bounds[1], bounds[2], bounds[3]))
}

pub fn cut_secrets_keys_skip_concat_connector(text: &[u8], from: usize) -> Option<(usize, bool)> {
    let mut res = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_cut_secrets_keys_skip_concat_connector(
            text.as_ptr(),
            text.len(),
            from,
            res.as_mut_ptr(),
            res.len(),
        )
    };
    ok.then_some((res[0], res[1] != 0))
}

pub fn cut_secrets_keys_has_private_key_header(text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cut_secrets_keys_has_private_key_header(text.as_ptr(), text.len()) }
}

pub fn cut_secrets_keys_contains_private_key_end(text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cut_secrets_keys_contains_private_key_end(text.as_ptr(), text.len()) }
}

pub fn cut_secrets_keys_classify_pem_chunk(unescaped: &[u8]) -> u8 {
    unsafe {
        ffi::aq_bridge_cut_secrets_keys_classify_pem_chunk(unescaped.as_ptr(), unescaped.len())
    }
}

pub fn cut_secrets_keys_should_insert_newline(
    comma_sep: bool,
    combined: &[u8],
    unescaped: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_keys_should_insert_newline(
            comma_sep,
            combined.as_ptr(),
            combined.len(),
            unescaped.as_ptr(),
            unescaped.len(),
        )
    }
}

pub fn cut_secrets_shell_is_placeholder_decision(
    long_enough: bool,
    is_placeholder_val: bool,
    op_rest: &[u8],
    tells_secret_name: bool,
    trimmed_text: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_shell_is_placeholder_decision(
            long_enough,
            is_placeholder_val,
            op_rest.as_ptr(),
            op_rest.len(),
            tells_secret_name,
            trimmed_text.as_ptr(),
            trimmed_text.len(),
        )
    }
}

pub fn cut_secrets_shell_find_balanced_end(window: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_cut_secrets_shell_find_balanced_end(window.as_ptr(), window.len()) }
}

pub fn cut_secrets_shell_looks_like_new_statement(line: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cut_secrets_shell_looks_like_new_statement(line.as_ptr(), line.len()) }
}

pub fn cut_secrets_shell_multiline_rhs_start(
    text: &[u8],
    from: usize,
    sign_at: usize,
    name: &[u8],
    name_has_lowercase: bool,
) -> usize {
    unsafe {
        ffi::aq_bridge_cut_secrets_shell_multiline_rhs_start(
            text.as_ptr(),
            text.len(),
            from,
            sign_at,
            name.as_ptr(),
            name.len(),
            name_has_lowercase,
        )
    }
}

pub fn cut_secrets_shell_starts_with_new_or_await(rest: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cut_secrets_shell_starts_with_new_or_await(rest.as_ptr(), rest.len()) }
}

pub fn cut_secrets_shell_is_no_space_colon_expr(rest: &[u8], is_glued: bool) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_shell_is_no_space_colon_expr(rest.as_ptr(), rest.len(), is_glued)
    }
}

pub fn cut_secrets_shell_continues_across_newline(
    open_depth: usize,
    last_non_ws_cp: u32,
    before_nl: &[u8],
    after_nl: &[u8],
) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_shell_continues_across_newline(
            open_depth,
            last_non_ws_cp,
            before_nl.as_ptr(),
            before_nl.len(),
            after_nl.as_ptr(),
            after_nl.len(),
        )
    }
}

pub fn cut_secrets_shell_is_conditional_or_multiline_code_expr(rest: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_cut_secrets_shell_is_conditional_or_multiline_code_expr(
            rest.as_ptr(),
            rest.len(),
        )
    }
}

pub fn cut_secrets_shell_find_quote_end(rest: &[u8], quote_byte: u8, is_of_json: bool) -> usize {
    unsafe {
        ffi::aq_bridge_cut_secrets_shell_find_quote_end(
            rest.as_ptr(),
            rest.len(),
            quote_byte,
            is_of_json,
        )
    }
}

pub fn hidden_fields_split_authority(after_scheme: &[u8]) -> usize {
    unsafe {
        ffi::aq_bridge_hidden_fields_split_authority(after_scheme.as_ptr(), after_scheme.len())
    }
}

pub fn hidden_fields_split_path_and_query(rest: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_hidden_fields_split_path_and_query(rest.as_ptr(), rest.len()) }
}

pub fn hidden_fields_strip_header_prefix_span(
    value: &[u8],
    header: &[u8],
) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_hidden_fields_strip_header_prefix_span(
            value.as_ptr(),
            value.len(),
            header.as_ptr(),
            header.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    ok.then_some((span[0], span[1]))
}

pub fn hidden_fields_is_authorization_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hidden_fields_is_authorization_name(name.as_ptr(), name.len()) }
}

pub fn hidden_fields_is_simple_key(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hidden_fields_is_simple_key(key.as_ptr(), key.len()) }
}

pub fn hidden_fields_is_var_placeholder(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hidden_fields_is_var_placeholder(value.as_ptr(), value.len()) }
}

pub fn hidden_fields_is_public_place(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hidden_fields_is_public_place(value.as_ptr(), value.len()) }
}

pub fn hidden_fields_is_known_auth_scheme(scheme: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_hidden_fields_is_known_auth_scheme(scheme.as_ptr(), scheme.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn hidden_fields_auth_value_action(
    bare_empty: bool,
    is_var_ph: bool,
    is_public: bool,
    has_placeholder: bool,
    bare_chars: usize,
    looks_secret: bool,
    has_whitespace: bool,
    is_auth_name: bool,
    sounds_sec: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_hidden_fields_auth_value_action(
            bare_empty,
            is_var_ph,
            is_public,
            has_placeholder,
            bare_chars,
            looks_secret,
            has_whitespace,
            is_auth_name,
            sounds_sec,
        )
    }
}

pub fn words_blocker_kind_said_by_agents(blocker_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_words_blocker_kind_said_by_agents(blocker_tag) }
}

pub fn words_idea_state_set_by_hand(idea_state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_words_idea_state_set_by_hand(idea_state_tag) }
}

pub fn words_bug_state_settled_as(bug_state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_words_bug_state_settled_as(bug_state_tag) }
}

pub fn words_global_executor_of_agents(exec_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_words_global_executor_of_agents(exec_tag) }
}

pub fn words_memory_mode_of_agents(mode_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_words_memory_mode_of_agents(mode_tag) }
}

pub fn words_enum_variant_count(catalog_tag: u8) -> usize {
    unsafe { ffi::aq_bridge_words_enum_variant_count(catalog_tag) }
}

#[allow(clippy::too_many_arguments)]
pub fn team_prompts_earlier_failure_same_slot(
    has_a_entry: bool,
    a_entry: &[u8],
    has_b_entry: bool,
    b_entry: &[u8],
    same_node: bool,
    same_branch: bool,
    a_cycle: u32,
    b_cycle: u32,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_prompts_earlier_failure_same_slot(
            has_a_entry,
            a_entry.as_ptr(),
            a_entry.len(),
            has_b_entry,
            b_entry.as_ptr(),
            b_entry.len(),
            same_node,
            same_branch,
            a_cycle,
            b_cycle,
        )
    }
}

pub fn team_prompts_failure_include_summary(
    has_summary: bool,
    summary_equals_attention: bool,
    attempt_state_tag: u8,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_prompts_failure_include_summary(
            has_summary,
            summary_equals_attention,
            attempt_state_tag,
        )
    }
}

pub fn team_prompts_recent_notes_skip(notes_len: usize) -> usize {
    unsafe { ffi::aq_bridge_team_prompts_recent_notes_skip(notes_len) }
}

pub fn team_prompts_note_clip_byte_end(content: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_team_prompts_note_clip_byte_end(content.as_ptr(), content.len()) }
}

pub fn team_prompts_step_state_hint_tag(
    attempt_state_tag: u8,
    has_waits_for: bool,
    waits_for_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_prompts_step_state_hint_tag(
            attempt_state_tag,
            has_waits_for,
            waits_for_tag,
        )
    }
}

pub fn team_prompts_message_kind_tag(has_reply_to: bool, expects_reply: bool) -> u8 {
    unsafe { ffi::aq_bridge_team_prompts_message_kind_tag(has_reply_to, expects_reply) }
}

pub fn team_prompts_news_kind_tag(run_state_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_team_prompts_news_kind_tag(run_state_tag) }
}

pub fn team_prompts_sentence_needs_stop(words: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_team_prompts_sentence_needs_stop(words.as_ptr(), words.len()) }
}

pub fn team_handoff_clip_byte_end(text: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_team_handoff_clip_byte_end(text.as_ptr(), text.len()) }
}

pub fn team_handoff_is_delivered_kind(delivery_kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_team_handoff_is_delivered_kind(delivery_kind_tag) }
}

pub fn team_handoff_title_is_retry(cycle: u32) -> bool {
    unsafe { ffi::aq_bridge_team_handoff_title_is_retry(cycle) }
}

pub fn team_handoff_legacy_select_index(candidate_count: usize, first_idx: usize) -> usize {
    unsafe { ffi::aq_bridge_team_handoff_legacy_select_index(candidate_count, first_idx) }
}

pub fn team_handoff_wake_label_mode(has_returned_by: bool, has_primary: bool, cycle: u32) -> u8 {
    unsafe { ffi::aq_bridge_team_handoff_wake_label_mode(has_returned_by, has_primary, cycle) }
}

pub fn team_handoff_history_skip(
    is_primary: bool,
    in_contribs: bool,
    other_state_tag: u8,
    same_node: bool,
    in_cancelled_branches: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_team_handoff_history_skip(
            is_primary,
            in_contribs,
            other_state_tag,
            same_node,
            in_cancelled_branches,
        )
    }
}

pub fn team_handoff_history_suffix_tag(
    other_state_tag: u8,
    has_branch_name: bool,
    has_v2_contribs: bool,
    branch_in_cancelled: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_team_handoff_history_suffix_tag(
            other_state_tag,
            has_branch_name,
            has_v2_contribs,
            branch_in_cancelled,
        )
    }
}

pub fn tool_policy_prompt_is_message_required_tool(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_tool_policy_prompt_is_message_required_tool(name.as_ptr(), name.len()) }
}

pub fn tool_policy_prompt_names_header_mode(
    has_enabled: bool,
    taken_count: usize,
    shown: bool,
) -> u8 {
    unsafe { ffi::aq_bridge_tool_policy_prompt_names_header_mode(has_enabled, taken_count, shown) }
}

pub fn tool_policy_prompt_questions_mode(has_ask_user_tool: bool, ask_user_enabled: bool) -> u8 {
    unsafe { ffi::aq_bridge_tool_policy_prompt_questions_mode(has_ask_user_tool, ask_user_enabled) }
}

pub fn tool_policy_prompt_after_turn_mask(has_commands_run: bool, has_trigger_save: bool) -> u8 {
    unsafe { ffi::aq_bridge_tool_policy_prompt_after_turn_mask(has_commands_run, has_trigger_save) }
}

pub fn tool_policy_prompt_memory_mode_tag(
    agent_kind_tag: u8,
    memory_mode_tag: u8,
    has_memory_save: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_tool_policy_prompt_memory_mode_tag(
            agent_kind_tag,
            memory_mode_tag,
            has_memory_save,
        )
    }
}

pub fn tool_policy_prompt_switched_off_included(
    allowed: bool,
    group_tag: u8,
    hidden: bool,
) -> bool {
    unsafe { ffi::aq_bridge_tool_policy_prompt_switched_off_included(allowed, group_tag, hidden) }
}

#[allow(clippy::too_many_arguments)]
pub fn tool_policy_prompt_section_mask(
    has_agents_and_roles_save: bool,
    has_app_map: bool,
    has_session_update: bool,
    names_work_type: bool,
    may_edit: bool,
    is_assistant: bool,
    has_bug_report_file: bool,
    has_bug_reports_list: bool,
) -> u16 {
    unsafe {
        ffi::aq_bridge_tool_policy_prompt_section_mask(
            has_agents_and_roles_save,
            has_app_map,
            has_session_update,
            names_work_type,
            may_edit,
            is_assistant,
            has_bug_report_file,
            has_bug_reports_list,
        )
    }
}

pub fn trigger_admission_is_event_kind(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_admission_is_event_kind(kind_tag) }
}

pub fn trigger_admission_webhook_source_span(raw_source: &[u8]) -> Option<(usize, usize)> {
    let mut span = [0usize; 2];
    let ok = unsafe {
        ffi::aq_bridge_trigger_admission_webhook_source_span(
            raw_source.as_ptr(),
            raw_source.len(),
            span.as_mut_ptr(),
            span.len(),
        )
    };
    ok.then_some((span[0], span[1]))
}

pub fn trigger_admission_webhook_label_mode(source_nonempty: bool, filter_nonempty: bool) -> u8 {
    unsafe { ffi::aq_bridge_trigger_admission_webhook_label_mode(source_nonempty, filter_nonempty) }
}

pub fn trigger_admission_arrival_label_mode(arrival_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_trigger_admission_arrival_label_mode(arrival_tag) }
}

pub fn trigger_admission_agent_closed_parts_mask(
    has_nonempty_roles: bool,
    has_started_by_trigger: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_trigger_admission_agent_closed_parts_mask(
            has_nonempty_roles,
            has_started_by_trigger,
        )
    }
}

pub fn trigger_admission_source_changed(
    before_kind_tag: u8,
    after_kind_tag: u8,
    before_has_sig: bool,
    after_has_sig: bool,
    sig_payload_equal: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_admission_source_changed(
            before_kind_tag,
            after_kind_tag,
            before_has_sig,
            after_has_sig,
            sig_payload_equal,
        )
    }
}

pub fn trigger_edit_is_editable_field(field: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_trigger_edit_is_editable_field(field.as_ptr(), field.len()) }
}

pub fn trigger_edit_is_identity_field(field: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_trigger_edit_is_identity_field(field.as_ptr(), field.len()) }
}

pub fn trigger_edit_is_other_target_field(field: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_trigger_edit_is_other_target_field(field.as_ptr(), field.len()) }
}

pub fn trigger_edit_new_defaults(has_project: bool, kind_tag: u8) -> [u32; 5] {
    let mut out = [0u32; 5];
    unsafe {
        ffi::aq_bridge_trigger_edit_new_defaults(
            has_project,
            kind_tag,
            out.as_mut_ptr(),
            out.len(),
        );
    }
    out
}

pub fn trigger_edit_string_value_action(key: &[u8], trimmed_is_empty: bool) -> u8 {
    unsafe {
        ffi::aq_bridge_trigger_edit_string_value_action(key.as_ptr(), key.len(), trimmed_is_empty)
    }
}

pub fn trigger_edit_post_change_flags(
    before_reads_foreign: bool,
    after_reads_foreign: bool,
    named_has_restriction: bool,
    after_has_target_role: bool,
    named_has_auto_close: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_trigger_edit_post_change_flags(
            before_reads_foreign,
            after_reads_foreign,
            named_has_restriction,
            after_has_target_role,
            named_has_auto_close,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn trigger_eval_quota(
    enabled: bool,
    has_quota: bool,
    mode_tag: u8,
    lead_minutes: u32,
    min_percent: u8,
    has_window: bool,
    has_resets_at: bool,
    resets_at_ms: u64,
    used_percent: f64,
    waits_since_ms: u64,
    has_last_run: bool,
    last_run_at_ms: u64,
    now_ms: u64,
) -> (u8, u64) {
    let mut window_at_ms = [0u64; 1];
    let verdict = unsafe {
        ffi::aq_bridge_trigger_eval_quota(
            enabled,
            has_quota,
            mode_tag,
            lead_minutes,
            min_percent,
            has_window,
            has_resets_at,
            resets_at_ms,
            used_percent,
            waits_since_ms,
            has_last_run,
            last_run_at_ms,
            now_ms,
            window_at_ms.as_mut_ptr(),
            window_at_ms.len(),
        )
    };
    (verdict, window_at_ms[0])
}

pub fn trigger_eval_missed_schedule(scheduled_at_ms: u64, now_ms: u64, catch_up: bool) -> u8 {
    unsafe { ffi::aq_bridge_trigger_eval_missed_schedule(scheduled_at_ms, now_ms, catch_up) }
}

pub fn trigger_eval_is_within_minutes(
    days_mask: u8,
    start_min: u16,
    end_min: u16,
    weekday: u8,
    minute_of_day: u16,
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_eval_is_within_minutes(
            days_mask,
            start_min,
            end_min,
            weekday,
            minute_of_day,
        )
    }
}

pub fn trigger_eval_is_within_hhmm(
    days_mask: u8,
    start_hhmm: &[u8],
    end_hhmm: &[u8],
    weekday: u8,
    minute_of_day: u16,
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_eval_is_within_hhmm(
            days_mask,
            start_hhmm.as_ptr(),
            start_hhmm.len(),
            end_hhmm.as_ptr(),
            end_hhmm.len(),
            weekday,
            minute_of_day,
        )
    }
}

pub fn trigger_eval_failure_autopause(
    outcomes: &[u8],
    paused_flags: &[bool],
    threshold: u32,
) -> bool {
    unsafe {
        ffi::aq_bridge_trigger_eval_failure_autopause(
            outcomes.as_ptr(),
            outcomes.len(),
            paused_flags.as_ptr(),
            paused_flags.len(),
            threshold,
        )
    }
}

pub fn trigger_eval_format_downtime(has_ms: bool, downtime_ms: u64) -> (u8, u64, u64) {
    let mut parts = [0u64; 2];
    let mode = unsafe {
        ffi::aq_bridge_trigger_eval_format_downtime(
            has_ms,
            downtime_ms,
            parts.as_mut_ptr(),
            parts.len(),
        )
    };
    (mode, parts[0], parts[1])
}

pub fn trigger_recipes_count() -> usize {
    unsafe { ffi::aq_bridge_trigger_recipes_count() }
}

pub fn trigger_recipes_find_index(id: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_trigger_recipes_find_index(id.as_ptr(), id.len()) }
}

pub fn trigger_recipes_meta(idx: u8) -> Option<[u8; 5]> {
    let mut out = [0u8; 5];
    let ok = unsafe { ffi::aq_bridge_trigger_recipes_meta(idx, out.as_mut_ptr(), out.len()) };
    ok.then_some(out)
}

pub fn trigger_recipes_is_restricted(idx: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_recipes_is_restricted(idx) }
}

pub fn trigger_recipes_quota_params(idx: u8) -> Option<[u32; 4]> {
    let mut out = [0u32; 4];
    let ok =
        unsafe { ffi::aq_bridge_trigger_recipes_quota_params(idx, out.as_mut_ptr(), out.len()) };
    ok.then_some(out)
}

pub fn trigger_records_default_source_revision() -> u32 {
    unsafe { ffi::aq_bridge_trigger_records_default_source_revision() }
}

pub fn trigger_records_run_outcome_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_trigger_records_run_outcome_parse(s.as_ptr(), s.len()) }
}

pub fn trigger_records_run_outcome_is_terminal(outcome_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_records_run_outcome_is_terminal(outcome_tag) }
}

pub fn trigger_records_event_state_parse(s: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_trigger_records_event_state_parse(s.as_ptr(), s.len()) }
}

pub fn trigger_records_event_state_is_settled(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_trigger_records_event_state_is_settled(state_tag) }
}

pub fn wake_prompts_delegation_returned_mode(before_state_tag: u8, has_by: bool) -> u8 {
    unsafe { ffi::aq_bridge_wake_prompts_delegation_returned_mode(before_state_tag, has_by) }
}

pub fn wake_prompts_delegation_result_mode(
    state_tag: u8,
    has_result: bool,
    has_blocker: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_wake_prompts_delegation_result_mode(state_tag, has_result, has_blocker)
    }
}

pub fn wake_prompts_blocker_text_mode(blocker_kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_wake_prompts_blocker_text_mode(blocker_kind_tag) }
}

pub fn wake_prompts_answers_header_mode(
    has_issuer: bool,
    lead_count: usize,
    total_count: usize,
    has_relayed_by: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_wake_prompts_answers_header_mode(
            has_issuer,
            lead_count,
            total_count,
            has_relayed_by,
        )
    }
}

pub fn wake_prompts_answer_by_tag(
    answered_by_issuer: bool,
    by_lead: bool,
    is_all_by_lead: bool,
    has_any_issuer: bool,
    state_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_wake_prompts_answer_by_tag(
            answered_by_issuer,
            by_lead,
            is_all_by_lead,
            has_any_issuer,
            state_tag,
        )
    }
}

pub fn wake_prompts_decision_text_mode(
    state_tag: u8,
    approved_action_tag: u8,
    action_tag: u8,
) -> u8 {
    unsafe {
        ffi::aq_bridge_wake_prompts_decision_text_mode(state_tag, approved_action_tag, action_tag)
    }
}

pub fn wake_prompts_waiting_letters_mode(
    prompt: &[u8],
    count: usize,
    brought: bool,
    review: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_wake_prompts_waiting_letters_mode(
            prompt.as_ptr(),
            prompt.len(),
            count,
            brought,
            review,
        )
    }
}

pub fn wake_prompts_unanswered_mail_mode(mail_status_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_wake_prompts_unanswered_mail_mode(mail_status_tag) }
}

// ── Batch Kova-20 (ABI v23: crates/profile, crates/scoped-read-api, crates/cli) ────────────

pub fn profile_is_valid_posix_pid(pid: u32) -> bool {
    unsafe { ffi::aq_bridge_profile_is_valid_posix_pid(pid) }
}

pub fn profile_validate_name(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_profile_validate_name(name.as_ptr(), name.len()) }
}

pub fn profile_validate_env_dir_override(val: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_profile_validate_env_dir_override(val.as_ptr(), val.len()) }
}

pub fn profile_default_dir_choice(has_explicit_dir: bool, env_override_tag: u8, primary_present_or_held: bool, legacy_present_or_held: bool) -> u8 {
    unsafe { ffi::aq_bridge_profile_default_dir_choice(has_explicit_dir, env_override_tag, primary_present_or_held, legacy_present_or_held) }
}

pub fn profile_present_or_held(authorized_ok: bool, exists_or_non_notfound: bool) -> bool {
    unsafe { ffi::aq_bridge_profile_present_or_held(authorized_ok, exists_or_non_notfound) }
}

pub fn profile_lock_retry_action(attempt: u8, lock_result_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_profile_lock_retry_action(attempt, lock_result_tag) }
}

pub fn profile_validate_owner_token(raw: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_profile_validate_owner_token(raw.as_ptr(), raw.len()) }
}

pub fn profile_validate_instance_metadata(profile_name: &[u8], instance_id: &[u8], pid: u32, started_at_ms: u64, control_socket: &[u8], max_sun_path: usize) -> u8 {
    unsafe { ffi::aq_bridge_profile_validate_instance_metadata(profile_name.as_ptr(), profile_name.len(), instance_id.as_ptr(), instance_id.len(), pid, started_at_ms, control_socket.as_ptr(), control_socket.len(), max_sun_path) }
}

pub fn profile_is_reserved_component(comp: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_profile_is_reserved_component(comp.as_ptr(), comp.len()) }
}

pub fn profile_ordinary_check_lexical_path(path: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_profile_ordinary_check_lexical_path(path.as_ptr(), path.len()) }
}

pub fn profile_ordinary_step_verdict(steps_so_far: usize, pending_len: usize, link_hops: usize) -> u8 {
    unsafe { ffi::aq_bridge_profile_ordinary_step_verdict(steps_so_far, pending_len, link_hops) }
}

pub fn profile_ordinary_part_transition(part_tag: u8, has_missing: bool, entry_kind_tag: u8, is_reserved_name: bool) -> u8 {
    unsafe { ffi::aq_bridge_profile_ordinary_part_transition(part_tag, has_missing, entry_kind_tag, is_reserved_name) }
}

pub fn profile_ordinary_anchor_verdict(anchor_count: usize, found_existing: bool, identity_matches: bool) -> u8 {
    unsafe { ffi::aq_bridge_profile_ordinary_anchor_verdict(anchor_count, found_existing, identity_matches) }
}

pub fn profile_ordinary_classify_fault(fault_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_profile_ordinary_classify_fault(fault_tag) }
}

pub fn profile_ordinary_socket_validate_path(path: &[u8], max_sun_path_bytes: usize) -> u8 {
    unsafe { ffi::aq_bridge_profile_ordinary_socket_validate_path(path.as_ptr(), path.len(), max_sun_path_bytes) }
}

pub fn profile_ordinary_socket_direct_singular(is_socket: bool, nlink: u64) -> bool {
    unsafe { ffi::aq_bridge_profile_ordinary_socket_direct_singular(is_socket, nlink) }
}

pub fn profile_ordinary_socket_identity_unchanged(init_dev: u64, init_ino: u64, cur_is_socket: bool, cur_nlink: u64, cur_dev: u64, cur_ino: u64, canon_matches: bool) -> bool {
    unsafe { ffi::aq_bridge_profile_ordinary_socket_identity_unchanged(init_dev, init_ino, cur_is_socket, cur_nlink, cur_dev, cur_ino, canon_matches) }
}

pub fn profile_lock_direct_file(is_regular_file: bool, nlink: u64) -> bool {
    unsafe { ffi::aq_bridge_profile_lock_direct_file(is_regular_file, nlink) }
}

#[allow(clippy::too_many_arguments)]
pub fn profile_lock_same_file(open_is_file: bool, open_nlink: u64, open_dev: u64, open_ino: u64, named_is_file: bool, named_nlink: u64, named_dev: u64, named_ino: u64) -> bool {
    unsafe { ffi::aq_bridge_profile_lock_same_file(open_is_file, open_nlink, open_dev, open_ino, named_is_file, named_nlink, named_dev, named_ino) }
}

pub fn profile_lock_open_precheck(stat_tag: u8, is_regular_file: bool, nlink: u64, create: bool) -> u8 {
    unsafe { ffi::aq_bridge_profile_lock_open_precheck(stat_tag, is_regular_file, nlink, create) }
}

pub fn profile_probe_stale_metadata(inst_entry_exists: bool, sock_entry_exists: bool) -> bool {
    unsafe { ffi::aq_bridge_profile_probe_stale_metadata(inst_entry_exists, sock_entry_exists) }
}

#[allow(clippy::too_many_arguments)]
pub fn profile_probe_classify_locked(recheck_ok: bool, has_meta: bool, meta_instance_id: &[u8], meta_pid: u32, resp_ok: bool, has_status: bool, status_instance_id: &[u8], status_pid: u32) -> u8 {
    unsafe { ffi::aq_bridge_profile_probe_classify_locked(recheck_ok, has_meta, meta_instance_id.as_ptr(), meta_instance_id.len(), meta_pid, resp_ok, has_status, status_instance_id.as_ptr(), status_instance_id.len(), status_pid) }
}

pub fn scoped_read_valid_selector(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_valid_selector(value.as_ptr(), value.len()) }
}

pub fn scoped_read_exact_page_limit(raw: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_scoped_read_exact_page_limit(raw.as_ptr(), raw.len()) }
}

pub fn scoped_read_parse_operation(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_scoped_read_parse_operation(name.as_ptr(), name.len()) }
}

pub fn scoped_read_operation_capability(op_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_scoped_read_operation_capability(op_tag) }
}

pub fn scoped_read_operation_revision_matches(op_tag: u8, revision: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_operation_revision_matches(op_tag, revision.as_ptr(), revision.len()) }
}

pub fn scoped_read_operation_request_bytes(op_tag: u8) -> usize {
    unsafe { ffi::aq_bridge_scoped_read_operation_request_bytes(op_tag) }
}

pub fn scoped_read_operation_response_bytes(op_tag: u8) -> usize {
    unsafe { ffi::aq_bridge_scoped_read_operation_response_bytes(op_tag) }
}

pub fn scoped_read_object_shape(raw: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_object_shape(raw.as_ptr(), raw.len()) }
}

pub fn scoped_read_operation_arg_mask(op_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_scoped_read_operation_arg_mask(op_tag) }
}

pub fn scoped_read_request_envelope_ok(op_tag: u8, revision: &[u8], raw_len: usize, is_object: bool) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_request_envelope_ok(op_tag, revision.as_ptr(), revision.len(), raw_len, is_object) }
}

pub fn scoped_read_item_text_bounded(byte_len: usize) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_item_text_bounded(byte_len) }
}

pub fn scoped_read_valid_page_bounds(op_tag: u8, query_limit: usize, item_count: usize, has_next_cursor: bool, has_duplicate_key: bool, has_query_cursor: bool, next_cursor_equals_query: bool) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_valid_page_bounds(op_tag, query_limit, item_count, has_next_cursor, has_duplicate_key, has_query_cursor, next_cursor_equals_query) }
}

pub fn scoped_read_valid_card_text_excerpts(excerpt_count: usize, field0_tag: u8, text0_bytes: usize, field1_tag: u8, text1_bytes: usize) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_valid_card_text_excerpts(excerpt_count, field0_tag, text0_bytes, field1_tag, text1_bytes) }
}

pub fn scoped_read_body_matches_operation(op_tag: u8, body_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_body_matches_operation(op_tag, body_tag) }
}

pub fn scoped_read_limited_buffer_can_write(used: usize, add: usize, limit: usize) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_limited_buffer_can_write(used, add, limit) }
}

pub fn scoped_read_enum_tag_valid(enum_kind: u8, tag: u8) -> bool {
    unsafe { ffi::aq_bridge_scoped_read_enum_tag_valid(enum_kind, tag) }
}

pub fn cli_ext_clamp_timeout_secs(timeout_secs: u64) -> u64 {
    unsafe { ffi::aq_bridge_cli_ext_clamp_timeout_secs(timeout_secs) }
}

pub fn cli_ext_validate_ident(s: &[u8], allow_dot_op: bool) -> bool {
    unsafe { ffi::aq_bridge_cli_ext_validate_ident(s.as_ptr(), s.len(), allow_dot_op) }
}

pub fn cli_ext_exit_code(json_valid: bool, request_ok: bool, resp_ok: bool) -> i32 {
    unsafe { ffi::aq_bridge_cli_ext_exit_code(json_valid, request_ok, resp_ok) }
}

pub fn cli_open_validate_http_addr(addr: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cli_open_validate_http_addr(addr.as_ptr(), addr.len()) }
}

pub fn cli_open_validate_bootstrap_code(code: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cli_open_validate_bootstrap_code(code.as_ptr(), code.len()) }
}

pub fn cli_open_wait_step(
    probe_tag: u8,
    child_exited_now: bool,
    already_exited: bool,
    now_ms: u64,
    deadline_ms: u64,
) -> (u8, u64) {
    let mut out = [0u64; 1];
    let tag = unsafe {
        ffi::aq_bridge_cli_open_wait_step(
            probe_tag,
            child_exited_now,
            already_exited,
            now_ms,
            deadline_ms,
            out.as_mut_ptr(),
            out.len(),
        )
    };
    (tag, out[0])
}

pub fn cli_open_probe_action(probe_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_cli_open_probe_action(probe_tag) }
}

pub fn cli_preserve_validate_pilot_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cli_preserve_validate_pilot_name(name.as_ptr(), name.len()) }
}

pub fn cli_preserve_valid_frame_len(len: usize) -> bool {
    unsafe { ffi::aq_bridge_cli_preserve_valid_frame_len(len) }
}

pub fn cli_preserve_parse_operator_line(line: &[u8]) -> (u8, usize, usize) {
    let mut out = [0usize; 2];
    let tag = unsafe {
        ffi::aq_bridge_cli_preserve_parse_operator_line(
            line.as_ptr(),
            line.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    (tag, out[0], out[1])
}

pub fn cli_preserve_next_request_id(cur_id: u64) -> u64 {
    unsafe { ffi::aq_bridge_cli_preserve_next_request_id(cur_id) }
}

pub fn cli_preserve_frame_correlates(expected_id: u64, has_resp_id: bool, resp_id: u64, has_bool_ok: bool) -> bool {
    unsafe { ffi::aq_bridge_cli_preserve_frame_correlates(expected_id, has_resp_id, resp_id, has_bool_ok) }
}

pub fn cli_remote_parse_transport(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_cli_remote_parse_transport(raw.as_ptr(), raw.len()) }
}

pub fn cli_remote_parse_scope(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_cli_remote_parse_scope(raw.as_ptr(), raw.len()) }
}

pub fn cli_remote_parse_sas(raw: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cli_remote_parse_sas(raw.as_ptr(), raw.len()) }
}

pub fn cli_remote_validate_https_origin(origin: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cli_remote_validate_https_origin(origin.as_ptr(), origin.len()) }
}

pub fn cli_remote_effective_port(has_port: bool, port: u16) -> u16 {
    unsafe { ffi::aq_bridge_cli_remote_effective_port(has_port, port) }
}

pub fn cli_remote_validate_entity_id(id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_cli_remote_validate_entity_id(id.as_ptr(), id.len()) }
}

pub fn cli_remote_device_state_tag(has_revoked_at: bool, revoked_at_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_cli_remote_device_state_tag(has_revoked_at, revoked_at_ms) }
}

pub fn cli_remote_human_format_mode(cmd_tag: u8, devices_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_cli_remote_human_format_mode(cmd_tag, devices_count) }
}

pub fn cli_reports_parse_standing(word: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_cli_reports_parse_standing(word.as_ptr(), word.len()) }
}

pub fn cli_reports_parse_settle_state(word: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_cli_reports_parse_settle_state(word.as_ptr(), word.len()) }
}

pub fn cli_reports_response_verdict(resp_ok: bool, has_data: bool, has_error: bool) -> u8 {
    unsafe { ffi::aq_bridge_cli_reports_response_verdict(resp_ok, has_data, has_error) }
}

pub fn cli_reports_filter_matches(view_standing_tag: u8, has_filter: bool, filter_standing_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_cli_reports_filter_matches(view_standing_tag, has_filter, filter_standing_tag) }
}

pub fn cli_reports_line_attribution_mode(project_name: &[u8], agent_name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_cli_reports_line_attribution_mode(project_name.as_ptr(), project_name.len(), agent_name.as_ptr(), agent_name.len()) }
}

pub fn cli_status_exit_code(probe_tag: u8) -> i32 {
    unsafe { ffi::aq_bridge_cli_status_exit_code(probe_tag) }
}

pub fn cli_stop_probe_action(probe_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_cli_stop_probe_action(probe_tag) }
}

pub fn cli_stop_response_exit_code(transport_ok: bool, resp_ok: bool, err_is_confirmation_required: bool) -> i32 {
    unsafe { ffi::aq_bridge_cli_stop_response_exit_code(transport_ok, resp_ok, err_is_confirmation_required) }
}

pub fn cli_pair_validate_ttl_secs(ttl_secs: u64) -> bool {
    unsafe { ffi::aq_bridge_cli_pair_validate_ttl_secs(ttl_secs) }
}

pub fn cli_pair_response_exit_code(transport_ok: bool, resp_ok: bool, has_code: bool, code: &[u8]) -> i32 {
    unsafe { ffi::aq_bridge_cli_pair_response_exit_code(transport_ok, resp_ok, has_code, code.as_ptr(), code.len()) }
}

// ── Batch Kova-21 (ABI v24): outside-mcp, browser, voice-driver-api, voice-gemini ───────────
pub fn outside_mcp_failure_tag(code: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_outside_mcp_failure_tag(code.as_ptr(), code.len()) }
}

pub fn outside_mcp_parse_id_number(raw: &[u8]) -> Option<i64> {
    let mut out = [0i64; 1];
    let ok = unsafe { ffi::aq_bridge_outside_mcp_parse_id_number(raw.as_ptr(), raw.len(), out.as_mut_ptr(), out.len()) };
    ok.then_some(out[0])
}

pub fn outside_mcp_validate_id_string(id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_outside_mcp_validate_id_string(id.as_ptr(), id.len()) }
}

pub fn outside_mcp_session_admit_frame(frames: usize, frame_len: usize, last_second: u64, cur_second: u64, in_second: usize) -> (u8, u64, u64, u64) {
    let mut out = [0u64; 3];
    let tag = unsafe { ffi::aq_bridge_outside_mcp_session_admit_frame(frames, frame_len, last_second, cur_second, in_second, out.as_mut_ptr(), out.len()) };
    (tag, out[0], out[1], out[2])
}

#[allow(clippy::too_many_arguments)]
pub fn outside_mcp_dispatch_method(state_tag: u8, method: &[u8], has_id: bool, limited: bool, dup_id: bool, params_ok: bool, method_params_ok: bool, init_valid: bool, tool_name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_outside_mcp_dispatch_method(state_tag, method.as_ptr(), method.len(), has_id, limited, dup_id, params_ok, method_params_ok, init_valid, tool_name.as_ptr(), tool_name.len()) }
}

pub fn outside_mcp_validate_init_fields(proto_ver: &[u8], caps_is_obj: bool, client_info_is_obj: bool, client_name: &[u8], client_ver: &[u8], meta_ok: bool) -> bool {
    unsafe { ffi::aq_bridge_outside_mcp_validate_init_fields(proto_ver.as_ptr(), proto_ver.len(), caps_is_obj, client_info_is_obj, client_name.as_ptr(), client_name.len(), client_ver.as_ptr(), client_ver.len(), meta_ok) }
}

pub fn outside_mcp_valid_wire_frame(len: usize, kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_outside_mcp_valid_wire_frame(len, kind_tag) }
}

pub fn outside_mcp_next_occurrence(cur: u64) -> u64 {
    unsafe { ffi::aq_bridge_outside_mcp_next_occurrence(cur) }
}

pub fn outside_mcp_distinct_pipes(dev0: u64, ino0: u64, dev1: u64, ino1: u64, dev2: u64, ino2: u64) -> bool {
    unsafe { ffi::aq_bridge_outside_mcp_distinct_pipes(dev0, ino0, dev1, ino1, dev2, ino2) }
}

pub fn outside_mcp_poll_terminal(in_err: bool, in_nval: bool, out_hup: bool, out_err: bool, out_nval: bool) -> bool {
    unsafe { ffi::aq_bridge_outside_mcp_poll_terminal(in_err, in_nval, out_hup, out_err, out_nval) }
}

pub fn outside_mcp_write_failure_tag(submitted: bool, raw_failure_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_outside_mcp_write_failure_tag(submitted, raw_failure_tag) }
}

pub fn outside_mcp_bootstrap_step(offset: usize, read_n: usize, is_eof: bool) -> u8 {
    unsafe { ffi::aq_bridge_outside_mcp_bootstrap_step(offset, read_n, is_eof) }
}

pub fn outside_mcp_validate_socket_path(path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_outside_mcp_validate_socket_path(path.as_ptr(), path.len()) }
}

pub fn browser_fence_tool_id(tool: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_browser_fence_tool_id(tool.as_ptr(), tool.len()) }
}

pub fn browser_fence_field_kind(tool_id: u8, field: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_browser_fence_field_kind(tool_id, field.as_ptr(), field.len()) }
}

pub fn browser_fence_classify_client_method(method: &[u8], has_id: bool, id_is_null: bool) -> u8 {
    unsafe { ffi::aq_bridge_browser_fence_classify_client_method(method.as_ptr(), method.len(), has_id, id_is_null) }
}

pub fn browser_fence_classify_server_notification(method: &[u8], has_id: bool) -> bool {
    unsafe { ffi::aq_bridge_browser_fence_classify_server_notification(method.as_ptr(), method.len(), has_id) }
}

pub fn browser_fence_validate_id(is_string: bool, str_len: usize, has_nul_or_ctrl: bool, is_i64: bool, num_val: i64, pending_count: usize) -> bool {
    unsafe { ffi::aq_bridge_browser_fence_validate_id(is_string, str_len, has_nul_or_ctrl, is_i64, num_val, pending_count) }
}

pub fn browser_fence_is_loopback_bare_host(said: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_fence_is_loopback_bare_host(said.as_ptr(), said.len()) }
}

pub fn browser_fence_names_a_port(said: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_fence_names_a_port(said.as_ptr(), said.len()) }
}

pub fn browser_fence_classify_address(said: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_browser_fence_classify_address(said.as_ptr(), said.len()) }
}

pub fn browser_paths_validate_saved_name(name: &[u8], saves_prefix: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_paths_validate_saved_name(name.as_ptr(), name.len(), saves_prefix.as_ptr(), saves_prefix.len()) }
}

pub fn browser_paths_is_git_component(within: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_paths_is_git_component(within.as_ptr(), within.len()) }
}

pub fn browser_paths_next_upload_seq(copied: usize) -> usize {
    unsafe { ffi::aq_bridge_browser_paths_next_upload_seq(copied) }
}

pub fn browser_left_is_stale_marker(suffix: &[u8], self_pid: u32, pid_alive: bool) -> (bool, u32) {
    let mut out = [0u32; 1];
    let ok = unsafe { ffi::aq_bridge_browser_left_is_stale_marker(suffix.as_ptr(), suffix.len(), self_pid, pid_alive, out.as_mut_ptr(), out.len()) };
    (ok, out[0])
}

pub fn browser_node_version_check(raw: &[u8]) -> (u8, u32) {
    let mut out = [0u32; 1];
    let tag = unsafe { ffi::aq_bridge_browser_node_version_check(raw.as_ptr(), raw.len(), out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn browser_places_package_match(name: &[u8], version: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_browser_places_package_match(name.as_ptr(), name.len(), version.as_ptr(), version.len()) }
}

pub fn browser_relay_env_allowed(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_relay_env_allowed(name.as_ptr(), name.len()) }
}

pub fn browser_relay_args_mode(argc: usize, arg1: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_browser_relay_args_mode(argc, arg1.as_ptr(), arg1.len()) }
}

pub fn browser_spec_names_saves_of_browser(text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_spec_names_saves_of_browser(text.as_ptr(), text.len()) }
}

pub fn browser_spec_lack_remediation(lack_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_browser_spec_lack_remediation(lack_tag) }
}

pub fn browser_spec_eval_status(group_allowed: bool, has_driver: bool, takes_browser: bool, lacks_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_browser_spec_eval_status(group_allowed, has_driver, takes_browser, lacks_count) }
}

pub fn browser_module_is_save_expired(now_ms: u64, modified_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_browser_module_is_save_expired(now_ms, modified_ms) }
}

pub fn browser_typed_parse_tool(full_name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_browser_typed_parse_tool(full_name.as_ptr(), full_name.len()) }
}

pub fn browser_typed_key_is_letter(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_typed_key_is_letter(key.as_ptr(), key.len()) }
}

pub fn browser_typed_match_percent_prefix(text: &[u8], typed: &[u8]) -> Option<usize> {
    let mut out = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_browser_typed_match_percent_prefix(text.as_ptr(), text.len(), typed.as_ptr(), typed.len(), out.as_mut_ptr(), out.len()) };
    ok.then_some(out[0])
}

pub fn browser_typed_code_has_typing_tool(code: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_browser_typed_code_has_typing_tool(code.as_ptr(), code.len()) }
}

pub fn voice_billing_validate_quality(kind_tag: u8, p1: f64, p2: f64) -> bool {
    unsafe { ffi::aq_bridge_voice_billing_validate_quality(kind_tag, p1, p2) }
}

pub fn voice_billing_supports_strict_cap(kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_voice_billing_supports_strict_cap(kind_tag) }
}

pub fn voice_billing_initial_reservation_micros(kind_tag: u8, p1_micros: u64, p2_micros: u64, stop_buffer_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_voice_billing_initial_reservation_micros(kind_tag, p1_micros, p2_micros, stop_buffer_ms) }
}

pub fn voice_billing_validate_driver(is_paid: bool, quality_tag: u8, p1: f64, p2: f64, pricing_version: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_billing_validate_driver(is_paid, quality_tag, p1, p2, pricing_version.as_ptr(), pricing_version.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_billing_validate_usage_report(provider_id: &[u8], model_id: &[u8], report_pricing_ver: &[u8], is_paid: bool, quality_tag: u8, p1: f64, p2: f64, billing_pricing_ver: &[u8], meas_quality_tag: u8, mode_tag: u8, has_cost: bool, cost_usd: f64) -> bool {
    unsafe { ffi::aq_bridge_voice_billing_validate_usage_report(provider_id.as_ptr(), provider_id.len(), model_id.as_ptr(), model_id.len(), report_pricing_ver.as_ptr(), report_pricing_ver.len(), is_paid, quality_tag, p1, p2, billing_pricing_ver.as_ptr(), billing_pricing_ver.len(), meas_quality_tag, mode_tag, has_cost, cost_usd) }
}

pub fn voice_media_config_is_valid(format_tag: u8, sample_rate_hz: u32, channels: u8) -> bool {
    unsafe { ffi::aq_bridge_voice_media_config_is_valid(format_tag, sample_rate_hz, channels) }
}

pub fn voice_media_bytes_per_frame(format_tag: u8, channels: u8) -> usize {
    unsafe { ffi::aq_bridge_voice_media_bytes_per_frame(format_tag, channels) }
}

pub fn voice_media_bytes_per_ms(format_tag: u8, sample_rate_hz: u32, channels: u8) -> usize {
    unsafe { ffi::aq_bridge_voice_media_bytes_per_ms(format_tag, sample_rate_hz, channels) }
}

pub fn voice_media_duration_ms(byte_len: u64, format_tag: u8, sample_rate_hz: u32, channels: u8) -> u64 {
    unsafe { ffi::aq_bridge_voice_media_duration_ms(byte_len, format_tag, sample_rate_hz, channels) }
}

pub fn voice_capabilities_validate(topology_tag: u8, turn_end_tag: u8, transcript_mode_tag: u8, input_count: usize, all_inputs_valid: bool, output_count: usize, all_outputs_valid: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_capabilities_validate(topology_tag, turn_end_tag, transcript_mode_tag, input_count, all_inputs_valid, output_count, all_outputs_valid) }
}

pub fn voice_descriptor_is_valid_identifier(id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_is_valid_identifier(id.as_ptr(), id.len()) }
}

pub fn voice_descriptor_is_valid_secret_slot(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_is_valid_secret_slot(name.as_ptr(), name.len()) }
}

pub fn voice_descriptor_parse_locality(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_descriptor_parse_locality(raw.as_ptr(), raw.len()) }
}

pub fn voice_descriptor_validate_option_schema(kind_tag: u8, int_min: i64, int_max: i64, max_chars: usize, choices_count: usize, choices_unique_nonempty: bool, max_items: usize) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_validate_option_schema(kind_tag, int_min, int_max, max_chars, choices_count, choices_unique_nonempty, max_items) }
}

pub fn voice_descriptor_validate_option_int(min_val: i64, max_val: i64, val: i64) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_validate_option_int(min_val, max_val, val) }
}

pub fn voice_descriptor_validate_option_text(max_chars: usize, text: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_validate_option_text(max_chars, text.as_ptr(), text.len()) }
}

pub fn voice_descriptor_validate_locality_rules(locality_tag: u8, recipients_count: usize, all_recipients_nonempty: bool, is_free_local_billing: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_validate_locality_rules(locality_tag, recipients_count, all_recipients_nonempty, is_free_local_billing) }
}

pub fn voice_descriptor_validate_header(provider_id: &[u8], display_name: &[u8], retention_policy: &[u8], models_count: usize, options_count: usize) -> bool {
    unsafe { ffi::aq_bridge_voice_descriptor_validate_header(provider_id.as_ptr(), provider_id.len(), display_name.as_ptr(), display_name.len(), retention_policy.as_ptr(), retention_policy.len(), models_count, options_count) }
}

pub fn voice_gemini_lookup_model_tier(model_id: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_gemini_lookup_model_tier(model_id.as_ptr(), model_id.len()) }
}

pub fn voice_gemini_total_tokens(audio_in: u64, audio_out: u64, text_in: u64, text_out: u64, reasoning: u64) -> u64 {
    unsafe { ffi::aq_bridge_voice_gemini_total_tokens(audio_in, audio_out, text_in, text_out, reasoning) }
}

pub fn voice_gemini_cost_nanodollars(model_tier: u8, audio_in: u64, audio_out: u64, text_in: u64, text_out: u64, reasoning: u64) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_voice_gemini_cost_nanodollars(model_tier, audio_in, audio_out, text_in, text_out, reasoning, out.as_mut_ptr(), out.len()) };
    ok.then_some(out[0])
}

pub fn voice_gemini_parse_go_away_duration_ms(raw: &[u8]) -> Option<u64> {
    let mut out = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_voice_gemini_parse_go_away_duration_ms(raw.as_ptr(), raw.len(), out.as_mut_ptr(), out.len()) };
    ok.then_some(out[0])
}

pub fn voice_gemini_parse_modality(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_gemini_parse_modality(raw.as_ptr(), raw.len()) }
}

pub fn voice_gemini_is_audio_mime(mime: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_gemini_is_audio_mime(mime.as_ptr(), mime.len()) }
}

pub fn voice_gemini_parse_thinking_level(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_gemini_parse_thinking_level(raw.as_ptr(), raw.len()) }
}

pub fn voice_gemini_clamp_compression(has_trigger: bool, raw_trigger: i64, has_target: bool, raw_target: i64) -> Option<(i64, i64)> {
    let mut out = [0i64; 2];
    let ok = unsafe { ffi::aq_bridge_voice_gemini_clamp_compression(has_trigger, raw_trigger, has_target, raw_target, out.as_mut_ptr(), out.len()) };
    ok.then_some((out[0], out[1]))
}

pub fn voice_gemini_normalize_language_tag(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_gemini_normalize_language_tag(raw.as_ptr(), raw.len()) }
}

pub fn voice_gemini_audio_frame_valid(pcm_len: usize, sample_rate_hz: u32) -> Option<usize> {
    let mut out = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_voice_gemini_audio_frame_valid(pcm_len, sample_rate_hz, out.as_mut_ptr(), out.len()) };
    ok.then_some(out[0])
}

pub fn voice_gemini_is_loopback_host(host: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_gemini_is_loopback_host(host.as_ptr(), host.len()) }
}

pub fn voice_gemini_validate_ws_endpoint(url: &[u8], allow_loopback_plaintext: bool) -> (u8, u32) {
    let mut out = [0u32; 1];
    let tag = unsafe { ffi::aq_bridge_voice_gemini_validate_ws_endpoint(url.as_ptr(), url.len(), allow_loopback_plaintext, out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn voice_gemini_classify_http_handshake_status(status: u16) -> u8 {
    unsafe { ffi::aq_bridge_voice_gemini_classify_http_handshake_status(status) }
}

pub fn voice_gemini_ws_close_is_clean(code: u16) -> bool {
    unsafe { ffi::aq_bridge_voice_gemini_ws_close_is_clean(code) }
}

pub fn voice_gemini_scrub_prefix_len(cleaned_utf8: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_voice_gemini_scrub_prefix_len(cleaned_utf8.as_ptr(), cleaned_utf8.len()) }
}

pub fn voice_gemini_transcript_append_len(buf_len: usize, chunk: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_voice_gemini_transcript_append_len(buf_len, chunk.as_ptr(), chunk.len()) }
}

pub fn voice_gemini_drain_deadline_ms(has_time_left: bool, time_left_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_voice_gemini_drain_deadline_ms(has_time_left, time_left_ms) }
}

pub fn voice_gemini_cancelled_ids_next_len(cur_len: usize, already_present: bool) -> usize {
    unsafe { ffi::aq_bridge_voice_gemini_cancelled_ids_next_len(cur_len, already_present) }
}

// ── Batch Kova-22 (ABI v25): engine-sdk & remote ──────────────────────────────────────────
pub fn sdk_validate_module_id(id: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_sdk_validate_module_id(id.as_ptr(), id.len()) }
}

pub fn sdk_validate_control_op(op: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_sdk_validate_control_op(op.as_ptr(), op.len()) }
}

pub fn sdk_valid_control_frame_len(len: usize) -> bool {
    unsafe { ffi::aq_bridge_sdk_valid_control_frame_len(len) }
}

pub fn sdk_validate_module_secret_key(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_sdk_validate_module_secret_key(key.as_ptr(), key.len()) }
}

pub fn sdk_caller_origin_tag(caller_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_sdk_caller_origin_tag(caller_tag) }
}

pub fn sdk_caller_allows_project(caller_tag: u8, scope_allows: bool) -> bool {
    unsafe { ffi::aq_bridge_sdk_caller_allows_project(caller_tag, scope_allows) }
}

pub fn sdk_caller_verified_auth_tag(caller_tag: u8, auth_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_sdk_caller_verified_auth_tag(caller_tag, auth_tag) }
}

pub fn sdk_policy_snapshot_bounds_ok(projects_len: usize, tools_len: usize) -> bool {
    unsafe { ffi::aq_bridge_sdk_policy_snapshot_bounds_ok(projects_len, tools_len) }
}

pub fn sdk_policy_snapshot_intersect_flags(cur_enabled: bool, cur_hides_deleted: bool, cur_allows_disk: bool, init_enabled: bool, init_hides_deleted: bool, init_allows_disk: bool) -> Option<[u8; 3]> {
    let mut out = [0u8; 3];
    let ok = unsafe { ffi::aq_bridge_sdk_policy_snapshot_intersect_flags(cur_enabled, cur_hides_deleted, cur_allows_disk, init_enabled, init_hides_deleted, init_allows_disk, out.as_mut_ptr(), out.len()) };
    ok.then_some(out)
}

pub fn sdk_capability_status_flags(status_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_sdk_capability_status_flags(status_tag) }
}

pub fn sdk_validate_mcp_server_ident(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_sdk_validate_mcp_server_ident(name.as_ptr(), name.len()) }
}

pub fn sdk_validate_module_mcp_server_name(module_id: &[u8], server_name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_sdk_validate_module_mcp_server_name(module_id.as_ptr(), module_id.len(), server_name.as_ptr(), server_name.len()) }
}

pub fn sdk_check_mcp_server_owner_name(owner_kind: u8, module_id: &[u8], server_name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_sdk_check_mcp_server_owner_name(owner_kind, module_id.as_ptr(), module_id.len(), server_name.as_ptr(), server_name.len()) }
}

pub fn sdk_route_effective_methods_mask(method_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_sdk_route_effective_methods_mask(method_tag) }
}

pub fn sdk_is_websocket_upgrade_header(upgrade_val: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_sdk_is_websocket_upgrade_header(upgrade_val.as_ptr(), upgrade_val.len()) }
}

pub fn sdk_validate_v1_route_path(path: &[u8]) -> (u8, [usize; 3]) {
    let mut out = [0usize; 3];
    let tag = unsafe { ffi::aq_bridge_sdk_validate_v1_route_path(path.as_ptr(), path.len(), out.as_mut_ptr(), out.len()) };
    (tag, out)
}

pub fn sdk_v1_route_paths_conflict(path_a: &[u8], owner_a_is_core: bool, method_mask_a: u8, path_b: &[u8], owner_b_is_core: bool, method_mask_b: u8, same_owner: bool) -> u8 {
    unsafe { ffi::aq_bridge_sdk_v1_route_paths_conflict(path_a.as_ptr(), path_a.len(), owner_a_is_core, method_mask_a, path_b.as_ptr(), path_b.len(), owner_b_is_core, method_mask_b, same_owner) }
}

pub fn sdk_redaction_needs_liveness_probe(is_stale: bool, is_locked: bool, has_sample: bool, ttl_ms: u64, now_ms: u64, last_sample_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_sdk_redaction_needs_liveness_probe(is_stale, is_locked, has_sample, ttl_ms, now_ms, last_sample_ms) }
}

pub fn sdk_redaction_finish_liveness(has_observed: bool, observed_inv: u64, has_current: bool, current_inv: u64, is_locked: bool, is_stale: bool) -> u8 {
    unsafe { ffi::aq_bridge_sdk_redaction_finish_liveness(has_observed, observed_inv, has_current, current_inv, is_locked, is_stale) }
}

pub fn sdk_redaction_rotate_clears_lock(has_started: bool, started_inv: u64, has_current: bool, current_inv: u64) -> bool {
    unsafe { ffi::aq_bridge_sdk_redaction_rotate_clears_lock(has_started, started_inv, has_current, current_inv) }
}

pub fn sdk_scoped_frame_header_valid(frame: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_sdk_scoped_frame_header_valid(frame.as_ptr(), frame.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn sdk_scoped_release_valid(now_ms: u64, has_last: bool, last_checked_ms: u64, expires_ms: u64, frame_inv: u64, has_cur_inv: bool, cur_inv: u64, frame_epoch: u64, cur_epoch: u64, is_locked: bool, is_stale: bool, needle_count: usize, total_needle_bytes: usize) -> bool {
    unsafe { ffi::aq_bridge_sdk_scoped_release_valid(now_ms, has_last, last_checked_ms, expires_ms, frame_inv, has_cur_inv, cur_inv, frame_epoch, cur_epoch, is_locked, is_stale, needle_count, total_needle_bytes) }
}

pub fn remote_can_transition_lifecycle(from_phase: u8, to_phase: u8) -> bool {
    unsafe { ffi::aq_bridge_remote_can_transition_lifecycle(from_phase, to_phase) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_admit_request(transport_phase: u8, policy: u8, is_authenticated: bool, has_scope: bool, scope: u8, session_revoked: bool, session_epoch: u64, host_epoch: u64, now_ms: u64, idle_expires_at_ms: u64, abs_expires_at_ms: u64, origin_ok: bool, csrf_or_dpop_ok: bool, step_up_enabled: bool, step_up_hash_ok: bool) -> bool {
    unsafe { ffi::aq_bridge_remote_admit_request(transport_phase, policy, is_authenticated, has_scope, scope, session_revoked, session_epoch, host_epoch, now_ms, idle_expires_at_ms, abs_expires_at_ms, origin_ok, csrf_or_dpop_ok, step_up_enabled, step_up_hash_ok) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_evaluate_pairing_claim(mono_now_ms: u64, mono_expires_ms: u64, wall_now_ms: u64, wall_expires_ms: u64, has_approved_at: bool, approved_at_ms: u64, clock_jump_ms: u64, window_open: bool, approved_by_local_owner: bool, already_redeemed: bool, fp_valid: bool, pop_valid: bool) -> u8 {
    unsafe { ffi::aq_bridge_remote_evaluate_pairing_claim(mono_now_ms, mono_expires_ms, wall_now_ms, wall_expires_ms, has_approved_at, approved_at_ms, clock_jump_ms, window_open, approved_by_local_owner, already_redeemed, fp_valid, pop_valid) }
}

pub fn remote_parse_scope(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_parse_scope(raw.as_ptr(), raw.len()) }
}

pub fn remote_parse_client_kind(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_parse_client_kind(raw.as_ptr(), raw.len()) }
}

pub fn remote_parse_keep_awake_policy(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_parse_keep_awake_policy(raw.as_ptr(), raw.len()) }
}

pub fn remote_parse_transport_kind(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_parse_transport_kind(raw.as_ptr(), raw.len()) }
}

pub fn remote_transport_default_priority(kind: u8) -> u8 {
    unsafe { ffi::aq_bridge_remote_transport_default_priority(kind) }
}

pub fn remote_parse_transport_phase(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_parse_transport_phase(raw.as_ptr(), raw.len()) }
}

pub fn remote_classify_command_explicit(kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_command_explicit(kind.as_ptr(), kind.len()) }
}

pub fn remote_classify_command(kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_command(kind.as_ptr(), kind.len()) }
}

pub fn remote_classify_route_explicit(method: &[u8], path_pattern: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_route_explicit(method.as_ptr(), method.len(), path_pattern.as_ptr(), path_pattern.len()) }
}

pub fn remote_classify_route(method: &[u8], path_pattern: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_route(method.as_ptr(), method.len(), path_pattern.as_ptr(), path_pattern.len()) }
}

pub fn remote_is_allowed_setting_key(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_is_allowed_setting_key(key.as_ptr(), key.len()) }
}

pub fn remote_is_forbidden_agent_profile_field(field: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_is_forbidden_agent_profile_field(field.as_ptr(), field.len()) }
}

pub fn remote_agent_command_guard_mode(kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_agent_command_guard_mode(kind.as_ptr(), kind.len()) }
}

pub fn remote_is_decision_answer_allowed(has_action: bool, action_is_change: bool, start_without_asking: bool, sets_new_assistant_perm_mode: bool) -> bool {
    unsafe { ffi::aq_bridge_remote_is_decision_answer_allowed(has_action, action_is_change, start_without_asking, sets_new_assistant_perm_mode) }
}

pub fn remote_classify_trigger_command(kind: &[u8], trigger_kind: u8, restricted: bool) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_trigger_command(kind.as_ptr(), kind.len(), trigger_kind, restricted) }
}

pub fn remote_is_trigger_op_allowed(kind: &[u8], trigger_kind: u8, restricted: bool, step_up_enabled: bool) -> bool {
    unsafe { ffi::aq_bridge_remote_is_trigger_op_allowed(kind.as_ptr(), kind.len(), trigger_kind, restricted, step_up_enabled) }
}

pub fn remote_is_route_allowed_for_exposure(exposure_tag: u8, method_tag: u8, path_pattern: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_is_route_allowed_for_exposure(exposure_tag, method_tag, path_pattern.as_ptr(), path_pattern.len()) }
}

pub fn remote_validate_canonical_origin(origin: &[u8]) -> (u8, u32) {
    let mut out = [0u32; 1];
    let tag = unsafe { ffi::aq_bridge_remote_validate_canonical_origin(origin.as_ptr(), origin.len(), out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn remote_validate_lan_authority(authority: &[u8]) -> (u8, u32) {
    let mut out = [0u32; 1];
    let tag = unsafe { ffi::aq_bridge_remote_validate_lan_authority(authority.as_ptr(), authority.len(), out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn remote_validate_spki_pin(pin: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_validate_spki_pin(pin.as_ptr(), pin.len()) }
}

pub fn remote_validate_host_profile_header(host_id: &[u8], host_pubkey_b64: &[u8], master_epoch: u64, route_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_host_profile_header(host_id.as_ptr(), host_id.len(), host_pubkey_b64.as_ptr(), host_pubkey_b64.len(), master_epoch, route_count) }
}

pub fn remote_validate_route_advertisement(kind: u8, url: &[u8], has_spki: bool, spki_pin: &[u8], has_bonjour: bool, bonjour_service: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_route_advertisement(kind, url.as_ptr(), url.len(), has_spki, spki_pin.as_ptr(), spki_pin.len(), has_bonjour, bonjour_service.as_ptr(), bonjour_service.len()) }
}

pub fn remote_validate_pairing_sas_format(sas: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_validate_pairing_sas_format(sas.as_ptr(), sas.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_format_sas_code(b0: u8, b1: u8, b2: u8, b3: u8, b4: u8, b5: u8, b6: u8, b7: u8) -> u32 {
    unsafe { ffi::aq_bridge_remote_format_sas_code(b0, b1, b2, b3, b4, b5, b6, b7) }
}

pub fn remote_validate_pairing_ikm_lens(engine_pub_len: usize, client_pub_len: usize) -> bool {
    unsafe { ffi::aq_bridge_remote_validate_pairing_ikm_lens(engine_pub_len, client_pub_len) }
}

pub fn remote_is_proxy_forwarding_header(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_is_proxy_forwarding_header(name.as_ptr(), name.len()) }
}

pub fn remote_is_singleton_security_header(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_is_singleton_security_header(name.as_ptr(), name.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_validate_transport_header_policy(has_engine_token: bool, has_proxy_fwd: bool, is_serve_fallback: bool, has_dup_security_hdr: bool, has_any_remote_cookie: bool, has_auth_hdr: bool, auth_hdr: &[u8], has_dpop_hdr: bool, is_http2: bool, has_host_hdr: bool, host_hdr: &[u8], has_uri_auth: bool, uri_auth: &[u8], has_uri_scheme: bool, uri_scheme: &[u8], has_origin_hdr: bool, origin_hdr: &[u8], canonical_origin: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_transport_header_policy(has_engine_token, has_proxy_fwd, is_serve_fallback, has_dup_security_hdr, has_any_remote_cookie, has_auth_hdr, auth_hdr.as_ptr(), auth_hdr.len(), has_dpop_hdr, is_http2, has_host_hdr, host_hdr.as_ptr(), host_hdr.len(), has_uri_auth, uri_auth.as_ptr(), uri_auth.len(), has_uri_scheme, uri_scheme.as_ptr(), uri_scheme.len(), has_origin_hdr, origin_hdr.as_ptr(), origin_hdr.len(), canonical_origin.as_ptr(), canonical_origin.len()) }
}

pub fn remote_extract_cookie_span(joined_cookies: &[u8], header_count: usize, is_http2: bool, target_kind: u8) -> (u8, [usize; 2]) {
    let mut out = [0usize; 2];
    let tag = unsafe { ffi::aq_bridge_remote_extract_cookie_span(joined_cookies.as_ptr(), joined_cookies.len(), header_count, is_http2, target_kind, out.as_mut_ptr(), out.len()) };
    (tag, out)
}

#[allow(clippy::too_many_arguments)]
pub fn remote_check_cookie_csrf(is_mutating: bool, has_origin: bool, origin: &[u8], has_xrw: bool, xrw: &[u8], has_sfs: bool, sfs_valid_utf8: bool, sfs: &[u8], canonical_origin: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_check_cookie_csrf(is_mutating, has_origin, origin.as_ptr(), origin.len(), has_xrw, xrw.as_ptr(), xrw.len(), has_sfs, sfs_valid_utf8, sfs.as_ptr(), sfs.len(), canonical_origin.as_ptr(), canonical_origin.len()) }
}

pub fn remote_check_sec_fetch_site(is_mutating: bool, has_sfs: bool, sfs_valid_utf8: bool, sfs: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_check_sec_fetch_site(is_mutating, has_sfs, sfs_valid_utf8, sfs.as_ptr(), sfs.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_check_public_auth_post_csrf(has_browser_hdrs: bool, cookie_csrf_ok: bool, x_aq_client: &[u8], full_pattern: &[u8], has_pairing_secret: bool, pairing_secret: &[u8], has_dpop: bool, dpop: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_check_public_auth_post_csrf(has_browser_hdrs, cookie_csrf_ok, x_aq_client.as_ptr(), x_aq_client.len(), full_pattern.as_ptr(), full_pattern.len(), has_pairing_secret, pairing_secret.as_ptr(), pairing_secret.len(), has_dpop, dpop.as_ptr(), dpop.len()) }
}

pub fn remote_classify_csp_profile(method_is_get_or_head: bool, path: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_csp_profile(method_is_get_or_head, path.as_ptr(), path.len()) }
}

pub fn remote_path_requires_no_store(path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_path_requires_no_store(path.as_ptr(), path.len()) }
}

pub fn remote_csp_has_frame_ancestors(csp: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_csp_has_frame_ancestors(csp.as_ptr(), csp.len()) }
}

pub fn remote_validate_dpop_jwt_structure(jwt: &[u8]) -> (u8, [usize; 5]) {
    let mut out = [0usize; 5];
    let tag = unsafe { ffi::aq_bridge_remote_validate_dpop_jwt_structure(jwt.as_ptr(), jwt.len(), out.as_mut_ptr(), out.len()) };
    (tag, out)
}

#[allow(clippy::too_many_arguments)]
pub fn remote_validate_dpop_claims(typ: &[u8], alg: &[u8], kty: &[u8], crv: &[u8], x_len: usize, y_len: usize, sig_len: usize, htm: &[u8], expected_method: &[u8], iat: i64, now_secs: u64, jti: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_dpop_claims(typ.as_ptr(), typ.len(), alg.as_ptr(), alg.len(), kty.as_ptr(), kty.len(), crv.as_ptr(), crv.len(), x_len, y_len, sig_len, htm.as_ptr(), htm.len(), expected_method.as_ptr(), expected_method.len(), iat, now_secs, jti.as_ptr(), jti.len()) }
}

pub fn remote_dpop_htu_matches(claimed_htu: &[u8], canonical_origin: &[u8], uri_path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_dpop_htu_matches(claimed_htu.as_ptr(), claimed_htu.len(), canonical_origin.as_ptr(), canonical_origin.len(), uri_path.as_ptr(), uri_path.len()) }
}

pub fn remote_step_up_bind_key_tag(kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_step_up_bind_key_tag(kind.as_ptr(), kind.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_step_up_verify_version(kind: &[u8], has_payload_exp_ver: bool, payload_exp_ver: u64, step_ver_kind: u8, step_ver_u64: u64, step_ver_str: &[u8], has_bound_val: bool, bound_val: &[u8], host_epoch: u64) -> bool {
    unsafe { ffi::aq_bridge_remote_step_up_verify_version(kind.as_ptr(), kind.len(), has_payload_exp_ver, payload_exp_ver, step_ver_kind, step_ver_u64, step_ver_str.as_ptr(), step_ver_str.len(), has_bound_val, bound_val.as_ptr(), bound_val.len(), host_epoch) }
}

pub fn remote_validate_sha256_hex_64(raw: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_validate_sha256_hex_64(raw.as_ptr(), raw.len()) }
}

pub fn remote_sse_should_forward(event_kind: &[u8], scope: u8, step_up_enabled: bool, has_project_filter: bool, wanted_project: &[u8], has_event_project: bool, event_project: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_sse_should_forward(event_kind.as_ptr(), event_kind.len(), scope, step_up_enabled, has_project_filter, wanted_project.as_ptr(), wanted_project.len(), has_event_project, event_project.as_ptr(), event_project.len()) }
}

pub fn remote_redact_is_exempt_pubkey_field(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_redact_is_exempt_pubkey_field(key.as_ptr(), key.len()) }
}

pub fn remote_redact_is_absolute_host_path(path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_remote_redact_is_absolute_host_path(path.as_ptr(), path.len()) }
}

pub fn remote_compact_truncate_prefix_len(text_utf8: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_remote_compact_truncate_prefix_len(text_utf8.as_ptr(), text_utf8.len()) }
}

pub fn remote_enable_validate_field_and_content_type(field_name: &[u8], has_ct: bool, ct_val: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_enable_validate_field_and_content_type(field_name.as_ptr(), field_name.len(), has_ct, ct_val.as_ptr(), ct_val.len()) }
}

pub fn remote_pairing_clock_jump_ms(opened_wall_ms: u64, now_wall_ms: u64, elapsed_mono_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_remote_pairing_clock_jump_ms(opened_wall_ms, now_wall_ms, elapsed_mono_ms) }
}

pub fn remote_pairing_window_expired(opened_wall_ms: u64, wall_expires_ms: u64, mono_expires_ms: u64, now_wall_ms: u64, elapsed_mono_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_remote_pairing_window_expired(opened_wall_ms, wall_expires_ms, mono_expires_ms, now_wall_ms, elapsed_mono_ms) }
}

pub fn remote_pairing_charge_attempt(total_requests: usize, tracked_ip_count: usize, ip_known: bool, ip_count: usize) -> (u8, [usize; 3]) {
    let mut out = [0usize; 3];
    let tag = unsafe { ffi::aq_bridge_remote_pairing_charge_attempt(total_requests, tracked_ip_count, ip_known, ip_count, out.as_mut_ptr(), out.len()) };
    (tag, out)
}

#[allow(clippy::too_many_arguments)]
pub fn remote_pairing_request_effective_status(status: u8, now_wall_ms: u64, elapsed_mono_ms: u64, has_approved_at: bool, approved_at_ms: u64, redeem_exp_wall_ms: u64, redeem_exp_mono_ms: u64, is_abort_redeem: bool) -> u8 {
    unsafe { ffi::aq_bridge_remote_pairing_request_effective_status(status, now_wall_ms, elapsed_mono_ms, has_approved_at, approved_at_ms, redeem_exp_wall_ms, redeem_exp_mono_ms, is_abort_redeem) }
}

pub fn remote_pairing_validate_p256_spki_der(der: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_pairing_validate_p256_spki_der(der.as_ptr(), der.len()) }
}

pub fn remote_pairing_sanitize_label_span(raw_utf8: &[u8]) -> Option<[usize; 3]> {
    let mut out = [0usize; 3];
    let ok = unsafe { ffi::aq_bridge_remote_pairing_sanitize_label_span(raw_utf8.as_ptr(), raw_utf8.len(), out.as_mut_ptr(), out.len()) };
    ok.then_some(out)
}

pub fn remote_validate_pairing_qr_uri(uri: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_pairing_qr_uri(uri.as_ptr(), uri.len()) }
}

pub fn remote_qr_select_version(byte_len: usize) -> (u8, [usize; 7]) {
    let mut out = [0usize; 7];
    let tag = unsafe { ffi::aq_bridge_remote_qr_select_version(byte_len, out.as_mut_ptr(), out.len()) };
    (tag, out)
}

pub fn remote_qr_gf_mul(a: u8, b: u8) -> u8 {
    unsafe { ffi::aq_bridge_remote_qr_gf_mul(a, b) }
}

pub fn remote_qr_format_and_version_bits(version: u8, mask: u8) -> Option<[u32; 2]> {
    let mut out = [0u32; 2];
    let ok = unsafe { ffi::aq_bridge_remote_qr_format_and_version_bits(version, mask, out.as_mut_ptr(), out.len()) };
    ok.then_some(out)
}

pub fn remote_dpop_jti_decision(already_seen: bool, active_count: usize, cap_per_device: usize) -> u8 {
    unsafe { ffi::aq_bridge_remote_dpop_jti_decision(already_seen, active_count, cap_per_device) }
}

pub fn remote_dpop_jti_is_expired(entry_ts_secs: u64, now_secs: u64) -> bool {
    unsafe { ffi::aq_bridge_remote_dpop_jti_is_expired(entry_ts_secs, now_secs) }
}

pub fn remote_sse_can_acquire(total_active: usize, device_active: usize) -> u8 {
    unsafe { ffi::aq_bridge_remote_sse_can_acquire(total_active, device_active) }
}

pub fn remote_keep_awake_wants_awake(power_tag: u8, transport_phase: u8, policy_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_remote_keep_awake_wants_awake(power_tag, transport_phase, policy_tag) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_session_verify_token_step(config_enabled: bool, device_revoked: bool, session_revoked: bool, session_epoch: u64, host_epoch: u64, device_kind: u8, expected_kind: u8, origin_matches: bool, now_ms: u64, idle_exp_ms: u64, abs_exp_ms: u64, match_slot: u8, has_pending_issued: bool, pending_issued_ms: u64, has_prev_grace: bool, prev_grace_until_ms: u64) -> (u8, [u64; 2]) {
    let mut out = [0u64; 2];
    let tag = unsafe { ffi::aq_bridge_remote_session_verify_token_step(config_enabled, device_revoked, session_revoked, session_epoch, host_epoch, device_kind, expected_kind, origin_matches, now_ms, idle_exp_ms, abs_exp_ms, match_slot, has_pending_issued, pending_issued_ms, has_prev_grace, prev_grace_until_ms, out.as_mut_ptr(), out.len()) };
    (tag, out)
}

#[allow(clippy::too_many_arguments)]
pub fn remote_session_stage_pending_step(config_enabled: bool, device_revoked: bool, session_revoked: bool, session_epoch: u64, host_epoch: u64, kind_and_origin_ok: bool, now_ms: u64, idle_exp_ms: u64, abs_exp_ms: u64, pending_hash_valid: bool, eq_active_hash: bool, eq_prev_hash: bool, eq_pending_hash: bool, has_pending_issued: bool, pending_issued_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_remote_session_stage_pending_step(config_enabled, device_revoked, session_revoked, session_epoch, host_epoch, kind_and_origin_ok, now_ms, idle_exp_ms, abs_exp_ms, pending_hash_valid, eq_active_hash, eq_prev_hash, eq_pending_hash, has_pending_issued, pending_issued_ms) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_refresh_rotate_step(config_enabled: bool, device_revoked: bool, old_revoked: bool, session_epoch: u64, host_epoch: u64, kind_and_origin_ok: bool, now_ms: u64, idle_exp_ms: u64, abs_exp_ms: u64) -> (u8, u64) {
    let mut out = [0u64; 1];
    let tag = unsafe { ffi::aq_bridge_remote_refresh_rotate_step(config_enabled, device_revoked, old_revoked, session_epoch, host_epoch, kind_and_origin_ok, now_ms, idle_exp_ms, abs_exp_ms, out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn remote_is_tailscale_ipv4(a: u8, b: u8, c: u8, d: u8) -> bool {
    unsafe { ffi::aq_bridge_remote_is_tailscale_ipv4(a, b, c, d) }
}

pub fn remote_is_tailscale_ipv6(s0: u16, s1: u16, s2: u16) -> bool {
    unsafe { ffi::aq_bridge_remote_is_tailscale_ipv6(s0, s1, s2) }
}

pub fn remote_validate_lan_bind_ipv4(a: u8, b: u8, c: u8, d: u8, allow_loopback: bool) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_lan_bind_ipv4(a, b, c, d, allow_loopback) }
}

#[allow(clippy::too_many_arguments)]
pub fn remote_validate_lan_bind_ipv6(s0: u16, s1: u16, s2: u16, s3: u16, s4: u16, s5: u16, s6: u16, s7: u16, allow_loopback: bool) -> u8 {
    unsafe { ffi::aq_bridge_remote_validate_lan_bind_ipv6(s0, s1, s2, s3, s4, s5, s6, s7, allow_loopback) }
}

pub fn remote_combine_origin_and_port(canonical_origin: &[u8], requested_port: u16) -> (u8, u32) {
    let mut out = [0u32; 1];
    let tag = unsafe { ffi::aq_bridge_remote_combine_origin_and_port(canonical_origin.as_ptr(), canonical_origin.len(), requested_port, out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn remote_classify_bind_error(err_msg: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_remote_classify_bind_error(err_msg.as_ptr(), err_msg.len()) }
}

pub fn remote_extract_x509_spki_span(cert_der: &[u8]) -> (u8, [usize; 2]) {
    let mut out = [0usize; 2];
    let tag = unsafe { ffi::aq_bridge_remote_extract_x509_spki_span(cert_der.as_ptr(), cert_der.len(), out.as_mut_ptr(), out.len()) };
    (tag, out)
}

pub fn remote_validate_combined_pem(combined: &[u8]) -> (u8, [usize; 2]) {
    let mut out = [0usize; 2];
    let tag = unsafe { ffi::aq_bridge_remote_validate_combined_pem(combined.as_ptr(), combined.len(), out.as_mut_ptr(), out.len()) };
    (tag, out)
}

pub fn remote_parse_localapi_http_head(buf: &[u8]) -> (u8, [usize; 2]) {
    let mut out = [0usize; 2];
    let tag = unsafe { ffi::aq_bridge_remote_parse_localapi_http_head(buf.as_ptr(), buf.len(), out.as_mut_ptr(), out.len()) };
    (tag, out)
}

pub fn remote_validate_chunked_body(input: &[u8]) -> (u8, usize) {
    let mut out = [0usize; 1];
    let tag = unsafe { ffi::aq_bridge_remote_validate_chunked_body(input.as_ptr(), input.len(), out.as_mut_ptr(), out.len()) };
    (tag, out[0])
}

pub fn remote_detect_network_change(base_has_ssid: bool, base_ssid: &[u8], cur_has_ssid: bool, cur_ssid: &[u8], bound_is_loopback: bool, cur_ips_empty: bool, cur_ips_has_bound: bool) -> u8 {
    unsafe { ffi::aq_bridge_remote_detect_network_change(base_has_ssid, base_ssid.as_ptr(), base_ssid.len(), cur_has_ssid, cur_ssid.as_ptr(), cur_ssid.len(), bound_is_loopback, cur_ips_empty, cur_ips_has_bound) }
}

// --- Batch Kova-23 (ABI v26): crates/voice (48) + crates/runtime (58) ---

pub fn voice_budget_clock_rollback_ok(max_recorded_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_voice_budget_clock_rollback_ok(max_recorded_ms, now_ms) }
}

pub fn voice_budget_ceil_cent_micros(raw_micros: u64) -> u64 {
    unsafe { ffi::aq_bridge_voice_budget_ceil_cent_micros(raw_micros) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_budget_admit_check(is_free_local: bool, budget_mode_tag: u8, billing_quality_tag: u8, p1_micros: u64, p2_micros: u64, committed_micros: u64, active_reserved_micros: u64, unknown_cost_rows: u64, daily_cap_micros: u64, override_active: bool) -> (u8, [u64; 2]) {
    let mut out_meta = [0u64; 2];
    let tag = unsafe { ffi::aq_bridge_voice_budget_admit_check(is_free_local, budget_mode_tag, billing_quality_tag, p1_micros, p2_micros, committed_micros, active_reserved_micros, unknown_cost_rows, daily_cap_micros, override_active, out_meta.as_mut_ptr(), out_meta.len()) };
    (tag, out_meta)
}

#[allow(clippy::too_many_arguments)]
pub fn voice_budget_mid_call_check(is_free_local: bool, budget_mode_tag: u8, billing_quality_tag: u8, max_per_min_micros: u64, max_per_turn_micros: u64, accumulated_micros: u64, prev_reserved_micros: u64, committed_micros: u64, other_reserved_micros: u64, daily_cap_micros: u64, elapsed_ms: u64, turn_count: u64, saw_unpriced: bool, override_active: bool, day_cmp: i8, now_ms: u64, last_wall_ms: u64) -> (u8, [u64; 3]) {
    let mut out_meta = [0u64; 3];
    let tag = unsafe { ffi::aq_bridge_voice_budget_mid_call_check(is_free_local, budget_mode_tag, billing_quality_tag, max_per_min_micros, max_per_turn_micros, accumulated_micros, prev_reserved_micros, committed_micros, other_reserved_micros, daily_cap_micros, elapsed_ms, turn_count, saw_unpriced, override_active, day_cmp, now_ms, last_wall_ms, out_meta.as_mut_ptr(), out_meta.len()) };
    (tag, out_meta)
}

#[allow(clippy::too_many_arguments)]
pub fn voice_budget_usage_ingest_step(acc_is_free_local: bool, has_prev_seq: bool, prev_seq: u64, has_prev_mode: bool, prev_mode_tag: u8, prev_in: u64, prev_out: u64, prev_cr: u64, prev_cw: u64, prev_reas: u64, prev_cost_micros: u64, rep_seq: u64, rep_mode_tag: u8, rep_is_free_local: bool, rep_quality_tag: u8, rep_has_cost: bool, rep_cost_micros: u64, rep_in: u64, rep_out: u64, rep_cr: u64, rep_cw: u64, rep_reas: u64) -> (u8, [u64; 7]) {
    let mut out_next = [0u64; 7];
    let tag = unsafe { ffi::aq_bridge_voice_budget_usage_ingest_step(acc_is_free_local, has_prev_seq, prev_seq, has_prev_mode, prev_mode_tag, prev_in, prev_out, prev_cr, prev_cw, prev_reas, prev_cost_micros, rep_seq, rep_mode_tag, rep_is_free_local, rep_quality_tag, rep_has_cost, rep_cost_micros, rep_in, rep_out, rep_cr, rep_cw, rep_reas, out_next.as_mut_ptr(), out_next.len()) };
    (tag, out_next)
}

pub fn voice_budget_standalone_pricing_plan(is_free_local: bool, has_received_usage: bool, saw_unknown_cost: bool, saw_estimate_or_partial: bool, total_known_cost_micros: u64, started_at_ms: u64, ended_at_ms: u64) -> (u8, [u64; 4]) {
    let mut out_meta = [0u64; 4];
    let tag = unsafe { ffi::aq_bridge_voice_budget_standalone_pricing_plan(is_free_local, has_received_usage, saw_unknown_cost, saw_estimate_or_partial, total_known_cost_micros, started_at_ms, ended_at_ms, out_meta.as_mut_ptr(), out_meta.len()) };
    (tag, out_meta)
}

pub fn voice_budget_clamp_i64_token(raw: u64) -> i64 {
    unsafe { ffi::aq_bridge_voice_budget_clamp_i64_token(raw) }
}

pub fn voice_budget_parse_mode(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_budget_parse_mode(raw.as_ptr(), raw.len()) }
}

pub fn voice_settings_idle_sleep_ms(idle_sleep_secs: u64) -> u64 {
    unsafe { ffi::aq_bridge_voice_settings_idle_sleep_ms(idle_sleep_secs) }
}

pub fn voice_settings_override_active(override_day: &[u8], today: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_settings_override_active(override_day.as_ptr(), override_day.len(), today.as_ptr(), today.len()) }
}

pub fn voice_conductor_scope_is_active(voice_enabled: bool, route_consent_valid: bool, vault_locked: bool, sanitizer_failed: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_conductor_scope_is_active(voice_enabled, route_consent_valid, vault_locked, sanitizer_failed) }
}

pub fn voice_conductor_project_accessible(in_accessible: bool, is_remote: bool, in_remote_allowed: bool, deleted: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_conductor_project_accessible(in_accessible, is_remote, in_remote_allowed, deleted) }
}

pub fn voice_conductor_provenance_ok(prov_tag: u8, all_projects_accessible: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_conductor_provenance_ok(prov_tag, all_projects_accessible) }
}

pub fn voice_conductor_safe_refusal_code(voice_enabled: bool, route_consent_valid: bool, vault_locked: bool, sanitizer_failed: bool, prov_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_voice_conductor_safe_refusal_code(voice_enabled, route_consent_valid, vault_locked, sanitizer_failed, prov_tag) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_conductor_scope_auth_changed(prev_enabled: bool, prev_consent: bool, prev_vault_locked: bool, prev_sanitizer_failed: bool, prev_is_remote: bool, next_enabled: bool, next_consent: bool, next_vault_locked: bool, next_sanitizer_failed: bool, next_is_remote: bool, remote_projects_equal: bool, allowed_hash_equal: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_conductor_scope_auth_changed(prev_enabled, prev_consent, prev_vault_locked, prev_sanitizer_failed, prev_is_remote, next_enabled, next_consent, next_vault_locked, next_sanitizer_failed, next_is_remote, remote_projects_equal, allowed_hash_equal) }
}

pub fn voice_conductor_recheck_flush_action(item_tag: u8, scope_active: bool, prov_tag: u8, all_projects_accessible: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_conductor_recheck_flush_action(item_tag, scope_active, prov_tag, all_projects_accessible) }
}

pub fn voice_conductor_is_quiet(model_turn_open: bool, user_speaking: bool, playing: bool, has_awaiting_until: bool, awaiting_until_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_voice_conductor_is_quiet(model_turn_open, user_speaking, playing, has_awaiting_until, awaiting_until_ms, now_ms) }
}

pub fn voice_conductor_speech_slice_plan(pcm_len: usize, max_buffered_bytes: usize) -> Option<[usize; 2]> {
    let mut out_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_voice_conductor_speech_slice_plan(pcm_len, max_buffered_bytes, out_span.as_mut_ptr(), out_span.len()) };
    ok.then_some(out_span)
}

pub fn voice_conductor_trim_cut_bytes(total_bytes: usize, max_buffered_bytes: usize, chunk_len: usize) -> usize {
    unsafe { ffi::aq_bridge_voice_conductor_trim_cut_bytes(total_bytes, max_buffered_bytes, chunk_len) }
}

pub fn voice_conductor_reconnect_backoff_ms(failures: usize) -> u64 {
    unsafe { ffi::aq_bridge_voice_conductor_reconnect_backoff_ms(failures) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_conductor_scope_change_stop_reason(hard_stopped: bool, voice_enabled: bool, route_consent_valid: bool, vault_locked: bool, sanitizer_failed: bool, has_bound_epoch: bool, bound_epoch: u64, scope_epoch: u64, has_bound_hash: bool, hashes_equal: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_conductor_scope_change_stop_reason(hard_stopped, voice_enabled, route_consent_valid, vault_locked, sanitizer_failed, has_bound_epoch, bound_epoch, scope_epoch, has_bound_hash, hashes_equal) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_conductor_tick_decision(hard_stopped: bool, link_tag: u8, active_sessions: u8, scope_stop_tag: u8, session_started_ms: u64, session_cap_ms: u64, session_cap_warn_ms: u64, cap_warned: bool, has_awaiting: bool, awaiting_until_ms: u64, model_turn_open: bool, user_speaking: bool, playing: bool, has_drain: bool, drain_deadline_ms: u64, has_pending_notices: bool, scope_active: bool, last_interaction_ms: u64, idle_sleep_ms: u64, has_demand: bool, retry_at_ms: u64, now_ms: u64) -> (u8, [u64; 3]) {
    let mut out_meta = [0u64; 3];
    let tag = unsafe { ffi::aq_bridge_voice_conductor_tick_decision(hard_stopped, link_tag, active_sessions, scope_stop_tag, session_started_ms, session_cap_ms, session_cap_warn_ms, cap_warned, has_awaiting, awaiting_until_ms, model_turn_open, user_speaking, playing, has_drain, drain_deadline_ms, has_pending_notices, scope_active, last_interaction_ms, idle_sleep_ms, has_demand, retry_at_ms, now_ms, out_meta.as_mut_ptr(), out_meta.len()) };
    (tag, out_meta)
}

pub fn voice_policy_error_http_status(err_tag: u8) -> u16 {
    unsafe { ffi::aq_bridge_voice_policy_error_http_status(err_tag) }
}

pub fn voice_policy_validate_message_target(recipient: &[u8], project_accessible: bool, as_owner: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_policy_validate_message_target(recipient.as_ptr(), recipient.len(), project_accessible, as_owner) }
}

pub fn voice_tools_parse_name(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_tools_parse_name(name.as_ptr(), name.len()) }
}

pub fn voice_tools_is_allowed(name: &[u8], role_tag: u8, is_remote: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_tools_is_allowed(name.as_ptr(), name.len(), role_tag, is_remote) }
}

pub fn voice_tools_classify_delegated(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_tools_classify_delegated(name.as_ptr(), name.len()) }
}

pub fn voice_policy_check_delegated_tool(from_person: bool, memory_mode_tag: u8, mcp_tool_name: &[u8], has_target_project: bool, target_project_accessible: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_policy_check_delegated_tool(from_person, memory_mode_tag, mcp_tool_name.as_ptr(), mcp_tool_name.len(), has_target_project, target_project_accessible) }
}

pub fn voice_policy_guard_authorize_tool(snapshot_enabled: bool, is_pre_place: bool, is_more_tools: bool, tool_in_snapshot: bool, mcp_tool_name: &[u8], has_project: bool, project_in_snapshot: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_policy_guard_authorize_tool(snapshot_enabled, is_pre_place, is_more_tools, tool_in_snapshot, mcp_tool_name.as_ptr(), mcp_tool_name.len(), has_project, project_in_snapshot) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_confirm_check_answerable(project_accessible: bool, decision_kind_tag: u8, has_action: bool, decision_is_open: bool, has_fresh_user_turn: bool, current_turn_seq: u64, decision_created_turn_seq: u64, utterance_at_ms: u64, decision_created_at_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_voice_confirm_check_answerable(project_accessible, decision_kind_tag, has_action, decision_is_open, has_fresh_user_turn, current_turn_seq, decision_created_turn_seq, utterance_at_ms, decision_created_at_ms) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_confirm_spoken_step(answerable_tag: u8, confirmed: bool, can_evidence_readback: bool, has_pending_draft: bool, draft_session_matches: bool, draft_generation: u64, ctx_generation: u64, draft_decision_matches: bool, draft_expected_rev: u64, decision_rev: u64, draft_recipient_matches: bool, draft_expires_at_ms: u64, now_ms: u64, readback_evidenced: bool, draft_proposed_turn_seq: u64, current_turn_seq: u64, has_override_reply: bool, reply_hash_matches: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_confirm_spoken_step(answerable_tag, confirmed, can_evidence_readback, has_pending_draft, draft_session_matches, draft_generation, ctx_generation, draft_decision_matches, draft_expected_rev, decision_rev, draft_recipient_matches, draft_expires_at_ms, now_ms, readback_evidenced, draft_proposed_turn_seq, current_turn_seq, has_override_reply, reply_hash_matches) }
}

#[allow(clippy::too_many_arguments)]
pub fn voice_confirm_ui_step(confirmed: bool, project_accessible: bool, decision_kind_tag: u8, has_action: bool, decision_is_open: bool, has_pending_draft: bool, draft_session_matches: bool, draft_generation: u64, ctx_generation: u64, draft_decision_matches: bool, draft_expected_rev: u64, decision_rev: u64, draft_recipient_matches: bool, draft_expires_at_ms: u64, now_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_voice_confirm_ui_step(confirmed, project_accessible, decision_kind_tag, has_action, decision_is_open, has_pending_draft, draft_session_matches, draft_generation, ctx_generation, draft_decision_matches, draft_expected_rev, decision_rev, draft_recipient_matches, draft_expires_at_ms, now_ms) }
}

pub fn voice_control_is_window_action(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_control_is_window_action(name.as_ptr(), name.len()) }
}

pub fn voice_control_is_allowed_open_place(place: &[u8], has_project_arg: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_control_is_allowed_open_place(place.as_ptr(), place.len(), has_project_arg) }
}

pub fn voice_control_validate_outcome(action_tag: u8, change_tag: u8, authorized: bool, panel_open: bool, status_tag: u8) -> (u8, u8) {
    let mut out_ok = [0u8; 1];
    let tag = unsafe { ffi::aq_bridge_voice_control_validate_outcome(action_tag, change_tag, authorized, panel_open, status_tag, out_ok.as_mut_ptr(), out_ok.len()) };
    (tag, out_ok[0])
}

pub fn voice_control_validate_review_words(text: &[u8], max_chars: usize) -> bool {
    unsafe { ffi::aq_bridge_voice_control_validate_review_words(text.as_ptr(), text.len(), max_chars) }
}

pub fn voice_control_change_allowed(change_tag: u8, grant_draft: bool, grant_send: bool, grant_backlog: bool) -> bool {
    unsafe { ffi::aq_bridge_voice_control_change_allowed(change_tag, grant_draft, grant_send, grant_backlog) }
}

pub fn voice_control_desk_expired_status(has_pending: bool, expires_at_ms: u64, authorized: bool, now_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_voice_control_desk_expired_status(has_pending, expires_at_ms, authorized, now_ms) }
}

pub fn voice_redaction_is_always_sensitive_key(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_redaction_is_always_sensitive_key(key.as_ptr(), key.len()) }
}

pub fn voice_redaction_number_looks_sensitive(digits: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_voice_redaction_number_looks_sensitive(digits.as_ptr(), digits.len()) }
}

pub fn voice_redaction_utf8_truncate_len(text: &[u8], max_bytes: usize) -> usize {
    unsafe { ffi::aq_bridge_voice_redaction_utf8_truncate_len(text.as_ptr(), text.len(), max_bytes) }
}

pub fn voice_redaction_char_truncate_len(text: &[u8], max_chars: usize) -> usize {
    unsafe { ffi::aq_bridge_voice_redaction_char_truncate_len(text.as_ptr(), text.len(), max_chars) }
}

pub fn voice_relay_notice_prefix_len(text: &[u8], max_chars: usize) -> (usize, u8) {
    let mut out_needs_ellipsis = [0u8; 1];
    let tag = unsafe { ffi::aq_bridge_voice_relay_notice_prefix_len(text.as_ptr(), text.len(), max_chars, out_needs_ellipsis.as_mut_ptr(), out_needs_ellipsis.len()) };
    (tag, out_needs_ellipsis[0])
}

pub fn voice_protocol_parse_client_msg_kind(kind: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_voice_protocol_parse_client_msg_kind(kind.as_ptr(), kind.len()) }
}

pub fn voice_preflight_validate_negotiated(neg_valid: bool, neg_verified_before_media: bool, input_supported: bool, output_supported: bool, neg_topology_tag: u8, expected_topology_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_voice_preflight_validate_negotiated(neg_valid, neg_verified_before_media, input_supported, output_supported, neg_topology_tag, expected_topology_tag) }
}

pub fn voice_status_compute_readiness(has_provider: bool, has_model: bool, vault_locked: bool, missing_creds_count: usize, consent_granted: bool, voice_enabled: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_status_compute_readiness(has_provider, has_model, vault_locked, missing_creds_count, consent_granted, voice_enabled) }
}

pub fn voice_relay_status_outcome_tag(ok: bool, has_status_str: bool, status_str: &[u8], sent_is_true: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_relay_status_outcome_tag(ok, has_status_str, status_str.as_ptr(), status_str.len(), sent_is_true) }
}

pub fn voice_consent_categories_mask(share_personal_context: bool, pa_memory_enabled: bool, supports_native_tools: bool, web_search_enabled: bool, supports_web_search: bool) -> u8 {
    unsafe { ffi::aq_bridge_voice_consent_categories_mask(share_personal_context, pa_memory_enabled, supports_native_tools, web_search_enabled, supports_web_search) }
}

pub fn runtime_outcome_closure_confirmed(prior_confirmed: bool, current_confirmed: bool) -> bool {
    unsafe { ffi::aq_bridge_runtime_outcome_closure_confirmed(prior_confirmed, current_confirmed) }
}

pub fn runtime_provider_takes_model(provider_id: &[u8], model: &[u8], listed_match: bool) -> bool {
    unsafe { ffi::aq_bridge_runtime_provider_takes_model(provider_id.as_ptr(), provider_id.len(), model.as_ptr(), model.len(), listed_match) }
}

pub fn runtime_model_base_name_len(model: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_runtime_model_base_name_len(model.as_ptr(), model.len()) }
}

pub fn runtime_did_not_find_session(session_kind_tag: u8, session_id: &[u8], end_tag: u8, message: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_did_not_find_session(session_kind_tag, session_id.as_ptr(), session_id.len(), end_tag, message.as_ptr(), message.len()) }
}

pub fn runtime_did_not_cut(session_kind_tag: u8, place: &[u8], end_tag: u8, message: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_did_not_cut(session_kind_tag, place.as_ptr(), place.len(), end_tag, message.as_ptr(), message.len()) }
}

pub fn runtime_cut_validate_new_session_id(new_id: &[u8], has_old: bool, old_id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_cut_validate_new_session_id(new_id.as_ptr(), new_id.len(), has_old, old_id.as_ptr(), old_id.len()) }
}

pub fn runtime_stream_turn_end_classify(cancelled: bool, has_refusal: bool, has_error: bool, saw_turn_finished: bool, has_exit_code: bool, exit_code: i32) -> u8 {
    unsafe { ffi::aq_bridge_runtime_stream_turn_end_classify(cancelled, has_refusal, has_error, saw_turn_finished, has_exit_code, exit_code) }
}

pub fn runtime_process_was_killed(has_exit_code: bool, exit_code: i32) -> bool {
    unsafe { ffi::aq_bridge_runtime_process_was_killed(has_exit_code, exit_code) }
}

pub fn runtime_quota_is_codex_refusal_code(code: &[u8], err_type: &[u8], codex_err_info: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_quota_is_codex_refusal_code(code.as_ptr(), code.len(), err_type.as_ptr(), err_type.len(), codex_err_info.as_ptr(), codex_err_info.len()) }
}

pub fn runtime_quota_is_http_refusal(http_status: u16, code: &[u8], has_delay: bool, delay_secs: u64) -> bool {
    unsafe { ffi::aq_bridge_runtime_quota_is_http_refusal(http_status, code.as_ptr(), code.len(), has_delay, delay_secs) }
}

pub fn runtime_quota_parse_rfc3339_ms(raw: &[u8]) -> Option<u64> {
    let mut out_ms = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_runtime_quota_parse_rfc3339_ms(raw.as_ptr(), raw.len(), out_ms.as_mut_ptr(), out_ms.len()) };
    ok.then_some(out_ms[0])
}

pub fn runtime_quota_parse_reset_u64_ms(val: u64) -> u64 {
    unsafe { ffi::aq_bridge_runtime_quota_parse_reset_u64_ms(val) }
}

pub fn runtime_quota_parse_reset_decimal_ms(raw: &[u8]) -> Option<u64> {
    let mut out_ms = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_runtime_quota_parse_reset_decimal_ms(raw.as_ptr(), raw.len(), out_ms.as_mut_ptr(), out_ms.len()) };
    ok.then_some(out_ms[0])
}

pub fn runtime_quota_window_minutes(text: &[u8]) -> Option<u64> {
    let mut out_minutes = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_runtime_quota_window_minutes(text.as_ptr(), text.len(), out_minutes.as_mut_ptr(), out_minutes.len()) };
    ok.then_some(out_minutes[0])
}

pub fn runtime_quota_codex_normalize_window_minutes(raw_minutes: u64, usual_minutes: u64) -> u64 {
    unsafe { ffi::aq_bridge_runtime_quota_codex_normalize_window_minutes(raw_minutes, usual_minutes) }
}

pub fn runtime_quota_codex_is_depleted_code(raw: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_quota_codex_is_depleted_code(raw.as_ptr(), raw.len()) }
}

pub fn runtime_quota_codex_is_positive_depletion_msg(msg: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_quota_codex_is_positive_depletion_msg(msg.as_ptr(), msg.len()) }
}

pub fn runtime_quota_codex_in_file_supersedes(prev_has_ts: bool, prev_ts: u64, prev_line: usize, next_has_ts: bool, next_ts: u64, next_line: usize) -> bool {
    unsafe { ffi::aq_bridge_runtime_quota_codex_in_file_supersedes(prev_has_ts, prev_ts, prev_line, next_has_ts, next_ts, next_line) }
}

pub fn runtime_quota_codex_bracket_undated_ts(line_idx: usize, dated_line_idxs: &[usize], dated_ts: &[u64], written_at_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_runtime_quota_codex_bracket_undated_ts(line_idx, dated_line_idxs.as_ptr(), dated_line_idxs.len(), dated_ts.as_ptr(), dated_ts.len(), written_at_ms) }
}

pub fn runtime_quota_agy_used_percent(remaining_fraction: f64) -> f64 {
    unsafe { ffi::aq_bridge_runtime_quota_agy_used_percent(remaining_fraction) }
}

pub fn runtime_env_is_scrubbed_child_var(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_env_is_scrubbed_child_var(name.as_ptr(), name.len()) }
}

pub fn runtime_env_is_limited_claude_auth(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_env_is_limited_claude_auth(name.as_ptr(), name.len()) }
}

pub fn runtime_env_is_limited_claude_host(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_env_is_limited_claude_host(name.as_ptr(), name.len()) }
}

pub fn runtime_env_is_limited_codex_auth(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_env_is_limited_codex_auth(name.as_ptr(), name.len()) }
}

pub fn runtime_env_is_safe_posix_var_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_env_is_safe_posix_var_name(name.as_ptr(), name.len()) }
}

pub fn runtime_access_is_writing_git_subcmd(subcmd: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_access_is_writing_git_subcmd(subcmd.as_ptr(), subcmd.len()) }
}

pub fn runtime_access_classify_shell_cmd(cmd: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_runtime_access_classify_shell_cmd(cmd.as_ptr(), cmd.len()) }
}

pub fn runtime_access_is_leaking_command(cmd: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_access_is_leaking_command(cmd.as_ptr(), cmd.len()) }
}

pub fn runtime_access_is_git_reading_subcmd(subcmd: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_access_is_git_reading_subcmd(subcmd.as_ptr(), subcmd.len()) }
}

pub fn runtime_access_claude_is_fenced(access_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_runtime_access_claude_is_fenced(access_tag) }
}

pub fn runtime_access_codex_sandbox_and_enforces(access_tag: u8, allow_edits: bool, allowed_commands_count: usize) -> (u8, [u8; 3]) {
    let mut out_flags = [0u8; 3];
    let tag = unsafe { ffi::aq_bridge_runtime_access_codex_sandbox_and_enforces(access_tag, allow_edits, allowed_commands_count, out_flags.as_mut_ptr(), out_flags.len()) };
    (tag, out_flags)
}

pub fn runtime_skills_delivery_plan(provider_id: &[u8], access_tag: u8, choice_tag: u8, attached_count: usize, all_slugs_valid: bool) -> u8 {
    unsafe { ffi::aq_bridge_runtime_skills_delivery_plan(provider_id.as_ptr(), provider_id.len(), access_tag, choice_tag, attached_count, all_slugs_valid) }
}

pub fn runtime_skills_validate_slug(slug: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_skills_validate_slug(slug.as_ptr(), slug.len()) }
}

pub fn runtime_catalog_effort_rank(effort: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_runtime_catalog_effort_rank(effort.as_ptr(), effort.len()) }
}

pub fn runtime_catalog_split_agy_effort_suffix(id: &[u8]) -> (u8, usize) {
    let mut out_base_len = [0usize; 1];
    let tag = unsafe { ffi::aq_bridge_runtime_catalog_split_agy_effort_suffix(id.as_ptr(), id.len(), out_base_len.as_mut_ptr(), out_base_len.len()) };
    (tag, out_base_len[0])
}

pub fn runtime_catalog_ansi_next_token(s: &[u8], pos: usize) -> (u8, usize) {
    let mut out_end = [0usize; 1];
    let tag = unsafe { ffi::aq_bridge_runtime_catalog_ansi_next_token(s.as_ptr(), s.len(), pos, out_end.as_mut_ptr(), out_end.len()) };
    (tag, out_end[0])
}

pub fn runtime_claude_version_flags(version: &[u8]) -> (u8, [u32; 3]) {
    let mut out_semver = [0u32; 3];
    let tag = unsafe { ffi::aq_bridge_runtime_claude_version_flags(version.as_ptr(), version.len(), out_semver.as_mut_ptr(), out_semver.len()) };
    (tag, out_semver)
}

pub fn runtime_agy_version_has_login_status(version: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_agy_version_has_login_status(version.as_ptr(), version.len()) }
}

pub fn runtime_opencode_version_is_too_old(version: &[u8]) -> (u8, u32) {
    let mut out_major = [0u32; 1];
    let tag = unsafe { ffi::aq_bridge_runtime_opencode_version_is_too_old(version.as_ptr(), version.len(), out_major.as_mut_ptr(), out_major.len()) };
    (tag, out_major[0])
}

pub fn runtime_opencode_leads_an_agent(model: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_opencode_leads_an_agent(model.as_ptr(), model.len()) }
}

pub fn runtime_opencode_env_opens_channel(variable: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_opencode_env_opens_channel(variable.as_ptr(), variable.len()) }
}

pub fn runtime_toml_find_top_level_string_span(toml: &[u8], key: &[u8]) -> (u8, [usize; 2]) {
    let mut out_span = [0usize; 2];
    let tag = unsafe { ffi::aq_bridge_runtime_toml_find_top_level_string_span(toml.as_ptr(), toml.len(), key.as_ptr(), key.len(), out_span.as_mut_ptr(), out_span.len()) };
    (tag, out_span)
}

pub fn runtime_mcp_toml_quote_len(s: &[u8]) -> Option<usize> {
    let mut out_len = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_runtime_mcp_toml_quote_len(s.as_ptr(), s.len(), out_len.as_mut_ptr(), out_len.len()) };
    ok.then_some(out_len[0])
}

pub fn runtime_agy_shown_server_len(name: &[u8]) -> usize {
    unsafe { ffi::aq_bridge_runtime_agy_shown_server_len(name.as_ptr(), name.len()) }
}

pub fn runtime_openai_sse_payload_span(line: &[u8]) -> (u8, [usize; 2]) {
    let mut out_span = [0usize; 2];
    let tag = unsafe { ffi::aq_bridge_runtime_openai_sse_payload_span(line.as_ptr(), line.len(), out_span.as_mut_ptr(), out_span.len()) };
    (tag, out_span)
}

pub fn runtime_wire_refusal_is_permanent(code: i64) -> bool {
    unsafe { ffi::aq_bridge_runtime_wire_refusal_is_permanent(code) }
}

pub fn runtime_acp_image_mime_tag(ext: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_runtime_acp_image_mime_tag(ext.as_ptr(), ext.len()) }
}

pub fn runtime_steering_place_transition(place_tag: u8, event_tag: u8, in_conversation: bool) -> u8 {
    unsafe { ffi::aq_bridge_runtime_steering_place_transition(place_tag, event_tag, in_conversation) }
}

pub fn runtime_lines_framing_step(cur_line_len: usize, overflowed: bool, max_line_bytes: usize, chunk_content_len: usize, has_newline: bool) -> (u8, usize) {
    let mut out_next_len = [0usize; 1];
    let tag = unsafe { ffi::aq_bridge_runtime_lines_framing_step(cur_line_len, overflowed, max_line_bytes, chunk_content_len, has_newline, out_next_len.as_mut_ptr(), out_next_len.len()) };
    (tag, out_next_len[0])
}

pub fn runtime_leftover_parse_ps_etime_secs(shown: &[u8]) -> Option<u64> {
    let mut out_secs = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_runtime_leftover_parse_ps_etime_secs(shown.as_ptr(), shown.len(), out_secs.as_mut_ptr(), out_secs.len()) };
    ok.then_some(out_secs[0])
}

pub fn runtime_leftover_same_start_window(pid: u32, pgid: u32, started_at_ms: u64, now_ms: u64, age_ms: u64, query_elapsed_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_runtime_leftover_same_start_window(pid, pgid, started_at_ms, now_ms, age_ms, query_elapsed_ms) }
}

pub fn runtime_orphan_is_safe_owned_leaf(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_orphan_is_safe_owned_leaf(name.as_ptr(), name.len()) }
}

pub fn runtime_orphan_is_safe_kill_marker(marker: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_orphan_is_safe_kill_marker(marker.as_ptr(), marker.len()) }
}

pub fn runtime_orphan_marker_matches_command(command: &[u8], marker: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_orphan_marker_matches_command(command.as_ptr(), command.len(), marker.as_ptr(), marker.len()) }
}

pub fn runtime_orphan_parse_ps_line(line: &[u8]) -> Option<([u32; 3], [usize; 2])> {
    let mut out_pids = [0u32; 3];
    let mut out_cmd_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_runtime_orphan_parse_ps_line(line.as_ptr(), line.len(), out_pids.as_mut_ptr(), out_pids.len(), out_cmd_span.as_mut_ptr(), out_cmd_span.len()) };
    ok.then_some((out_pids, out_cmd_span))
}

pub fn runtime_custody_validate_identifier(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_custody_validate_identifier(value.as_ptr(), value.len()) }
}

pub fn runtime_custody_validate_wire_frame_len(frame_len: usize) -> bool {
    unsafe { ffi::aq_bridge_runtime_custody_validate_wire_frame_len(frame_len) }
}

#[allow(clippy::too_many_arguments)]
pub fn runtime_custody_authority_step(phase_tag: u8, available: bool, withdrawn: bool, has_transfer: bool, has_authorized: bool, has_adopted: bool, has_activated: bool, op_tag: u8, caller_is_current: bool, caller_is_old: bool, same_binding: bool, same_occurrence: bool, eligible: bool, epoch: u64, prefix_extends: bool) -> (u8, [u64; 2]) {
    let mut out_next = [0u64; 2];
    let tag = unsafe { ffi::aq_bridge_runtime_custody_authority_step(phase_tag, available, withdrawn, has_transfer, has_authorized, has_adopted, has_activated, op_tag, caller_is_current, caller_is_old, same_binding, same_occurrence, eligible, epoch, prefix_extends, out_next.as_mut_ptr(), out_next.len()) };
    (tag, out_next)
}

// ── Batch Kova-24 (ABI v27): desktop (9), daemon (5), store (48), engine (48) ───────────

pub fn desktop_validate_attach_reply(ok: bool, is_loopback: bool, port: u16, code: &[u8], line_len: usize, ends_with_lf: bool) -> bool {
    unsafe { ffi::aq_bridge_desktop_validate_attach_reply(ok, is_loopback, port, code.as_ptr(), code.len(), line_len, ends_with_lf) }
}

pub fn desktop_env_should_scrub(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_desktop_env_should_scrub(name.as_ptr(), name.len()) }
}

pub fn desktop_connect_decision(clicked: bool, has_attach: bool, status_known: bool, status_code: i32, has_engine_bin: bool, has_web_index: bool) -> u8 {
    unsafe { ffi::aq_bridge_desktop_connect_decision(clicked, has_attach, status_known, status_code, has_engine_bin, has_web_index) }
}

pub fn desktop_spawn_poll_deadline_ms(started_ms: u64, now_ms: u64, current_deadline_ms: u64, child_exited_now: bool, already_exited: bool) -> u64 {
    unsafe { ffi::aq_bridge_desktop_spawn_poll_deadline_ms(started_ms, now_ms, current_deadline_ms, child_exited_now, already_exited) }
}

pub fn desktop_default_port(has_profile_dir_env: bool, profile_dir_env: &[u8]) -> u16 {
    unsafe { ffi::aq_bridge_desktop_default_port(has_profile_dir_env, profile_dir_env.as_ptr(), profile_dir_env.len()) }
}

pub fn desktop_is_launcher_url(url: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_desktop_is_launcher_url(url.as_ptr(), url.len()) }
}

pub fn desktop_is_allowed_engine_url(url: &[u8], current_port: u16) -> bool {
    unsafe { ffi::aq_bridge_desktop_is_allowed_engine_url(url.as_ptr(), url.len(), current_port) }
}

pub fn desktop_navigation_action(url: &[u8], current_port: u16, offered: bool) -> u8 {
    unsafe { ffi::aq_bridge_desktop_navigation_action(url.as_ptr(), url.len(), current_port, offered) }
}

pub fn desktop_page_load_should_enter(finished: bool, url: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_desktop_page_load_should_enter(finished, url.as_ptr(), url.len()) }
}

pub fn daemon_parse_isolated_role(arg: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_daemon_parse_isolated_role(arg.as_ptr(), arg.len()) }
}

pub fn daemon_validate_isolated_role_args(role_tag: u8, has_name: bool, name: &[u8], has_extra_arg: bool) -> u8 {
    unsafe { ffi::aq_bridge_daemon_validate_isolated_role_args(role_tag, has_name, name.as_ptr(), name.len(), has_extra_arg) }
}

pub fn daemon_validate_cli_flags(test_profile: bool, test_disable_http: bool, test_active_executions: usize) -> bool {
    unsafe { ffi::aq_bridge_daemon_validate_cli_flags(test_profile, test_disable_http, test_active_executions) }
}

pub fn daemon_should_probe_login_shell(test_profile: bool) -> bool {
    unsafe { ffi::aq_bridge_daemon_should_probe_login_shell(test_profile) }
}

pub fn daemon_module_cap_flags(module_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_daemon_module_cap_flags(module_tag) }
}

pub fn store_sql_validate_ident(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_validate_ident(name.as_ptr(), name.len()) }
}

pub fn store_sql_validate_table_short_name(short_name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_validate_table_short_name(short_name.as_ptr(), short_name.len()) }
}

pub fn store_sql_is_owned_or_sequence(table_name: &[u8], module_id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_is_owned_or_sequence(table_name.as_ptr(), table_name.len(), module_id.as_ptr(), module_id.len()) }
}

pub fn store_sql_authorize_module_action(action_tag: u8, table_name: &[u8], module_id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_authorize_module_action(action_tag, table_name.as_ptr(), table_name.len(), module_id.as_ptr(), module_id.len()) }
}

pub fn store_sql_lex_next_token(sql: &[u8], pos: usize) -> (u8, [usize; 3]) {
    let mut out_span = [0usize; 3];
    let res = unsafe { ffi::aq_bridge_store_sql_lex_next_token(sql.as_ptr(), sql.len(), pos, out_span.as_mut_ptr(), out_span.len()) };
    (res, out_span)
}

pub fn store_sql_is_allowed_leading_keyword(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_is_allowed_leading_keyword(word.as_ptr(), word.len()) }
}

pub fn store_sql_is_forbidden_keyword(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_is_forbidden_keyword(word.as_ptr(), word.len()) }
}

pub fn store_sql_is_from_clause_terminator(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_is_from_clause_terminator(word.as_ptr(), word.len()) }
}

pub fn store_sql_is_conflict_action(word: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_is_conflict_action(word.as_ptr(), word.len()) }
}

pub fn store_sql_quoted_ident_equals_owned(raw_quoted: &[u8], module_id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_sql_quoted_ident_equals_owned(raw_quoted.as_ptr(), raw_quoted.len(), module_id.as_ptr(), module_id.len()) }
}

pub fn store_sql_validate_owned_sql(module_id: &[u8], sql: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_sql_validate_owned_sql(module_id.as_ptr(), module_id.len(), sql.as_ptr(), sql.len()) }
}

pub fn store_scoped_budget_charge_pool(now_ms: u64, deadline_ms: u64, pool_left: usize, failed: bool, block_bytes: usize) -> Option<usize> {
    let mut out_next = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_store_scoped_budget_charge_pool(now_ms, deadline_ms, pool_left, failed, block_bytes, out_next.as_mut_ptr(), out_next.len()) };
    ok.then_some(out_next[0])
}

pub fn store_scoped_budget_charge_io(now_ms: u64, deadline_ms: u64, ops_left: u32, failed: bool) -> Option<u32> {
    let mut out_next_ops = [0u32; 1];
    let ok = unsafe { ffi::aq_bridge_store_scoped_budget_charge_io(now_ms, deadline_ms, ops_left, failed, out_next_ops.as_mut_ptr(), out_next_ops.len()) };
    ok.then_some(out_next_ops[0])
}

#[allow(clippy::too_many_arguments)]
pub fn store_scoped_budget_charge_read(now_ms: u64, deadline_ms: u64, ops_left: u32, reads_left: u32, bytes_left: u64, failed: bool, offset: i64, bytes: i32, admitted_file_bytes: u64) -> Option<[u64; 3]> {
    let mut out_next = [0u64; 3];
    let ok = unsafe { ffi::aq_bridge_store_scoped_budget_charge_read(now_ms, deadline_ms, ops_left, reads_left, bytes_left, failed, offset, bytes, admitted_file_bytes, out_next.as_mut_ptr(), out_next.len()) };
    ok.then_some(out_next)
}

pub fn store_scoped_attested_file_valid(kind_tag: u8, bytes: i64) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_attested_file_valid(kind_tag, bytes) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_scoped_vfs_decide(scope_tag: u8, req_tag: u8, req_vfs: usize, req_seq: u64, req_kind: u8, read_offset: i64, read_bytes: i32, file_count: u8, f0_vfs: usize, f0_seq: u64, f0_kind: u8, f0_bytes: i64, f1_vfs: usize, f1_seq: u64, f1_kind: u8, f1_bytes: i64, budget_ready: bool, ops_left: u32, reads_left: u32, bytes_left: u64) -> (u8, [u64; 4]) {
    let mut out_state = [0u64; 4];
    let res = unsafe { ffi::aq_bridge_store_scoped_vfs_decide(scope_tag, req_tag, req_vfs, req_seq, req_kind, read_offset, read_bytes, file_count, f0_vfs, f0_seq, f0_kind, f0_bytes, f1_vfs, f1_seq, f1_kind, f1_bytes, budget_ready, ops_left, reads_left, bytes_left, out_state.as_mut_ptr(), out_state.len()) };
    (res, out_state)
}

pub fn store_scoped_structural_work(high: u64) -> Option<u64> {
    let mut out_work = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_store_scoped_structural_work(high, out_work.as_mut_ptr(), out_work.len()) };
    ok.then_some(out_work[0])
}

#[allow(clippy::too_many_arguments)]
pub fn store_scoped_account_step(op_tag: u8, current: u64, high: u64, unknown: bool, old_size: i32, has_old: bool, new_size: i32, has_new: bool) -> (bool, [u64; 3]) {
    let mut out_next = [0u64; 3];
    let res = unsafe { ffi::aq_bridge_store_scoped_account_step(op_tag, current, high, unknown, old_size, has_old, new_size, has_new, out_next.as_mut_ptr(), out_next.len()) };
    (res, out_next)
}

pub fn store_scoped_arena_layout_valid(capacity: usize) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_arena_layout_valid(capacity) }
}

pub fn store_scoped_arena_block_sizes(requested: i32) -> Option<[usize; 2]> {
    let mut out_sizes = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_store_scoped_arena_block_sizes(requested, out_sizes.as_mut_ptr(), out_sizes.len()) };
    ok.then_some(out_sizes)
}

pub fn store_scoped_arena_header_valid(offset: usize, bump: usize, marker: u64, payload_size: usize, block_size: usize) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_arena_header_valid(offset, bump, marker, payload_size, block_size) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_scoped_warm_admissible(available: bool, cleanup_uncertain: bool, scoped_lock: bool, scoped_shm: u8, normal_shm: u8, normal_lock: i32, kind_tag: u8, has_region0: bool) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_warm_admissible(available, cleanup_uncertain, scoped_lock, scoped_shm, normal_shm, normal_lock, kind_tag, has_region0) }
}

pub fn store_scoped_warm_shm_mask(offset: i32, count: i32) -> Option<u8> {
    let mut out_mask = [0u8; 1];
    let ok = unsafe { ffi::aq_bridge_store_scoped_warm_shm_mask(offset, count, out_mask.as_mut_ptr(), out_mask.len()) };
    ok.then_some(out_mask[0])
}

pub fn store_scoped_warm_observe_shm_lock(available: bool, normal_shm: u8, offset: i32, count: i32, flags: i32) -> (bool, [u8; 2]) {
    let mut out_next = [0u8; 2];
    let res = unsafe { ffi::aq_bridge_store_scoped_warm_observe_shm_lock(available, normal_shm, offset, count, flags, out_next.as_mut_ptr(), out_next.len()) };
    (res, out_next)
}

pub fn store_scoped_warm_db_lock_step(available: bool, normal_lock: i32, scoped_lock: bool, is_unlock: bool, lock_level: i32) -> Option<[i64; 2]> {
    let mut out_next = [0i64; 2];
    let ok = unsafe { ffi::aq_bridge_store_scoped_warm_db_lock_step(available, normal_lock, scoped_lock, is_unlock, lock_level, out_next.as_mut_ptr(), out_next.len()) };
    ok.then_some(out_next)
}

pub fn store_scoped_warm_shm_scope_step(available: bool, normal_shm: u8, scoped_shm: u8, is_unlock: bool, offset: i32, count: i32, flags: i32) -> Option<u8> {
    let mut out_next_shm = [0u8; 1];
    let ok = unsafe { ffi::aq_bridge_store_scoped_warm_shm_scope_step(available, normal_shm, scoped_shm, is_unlock, offset, count, flags, out_next_shm.as_mut_ptr(), out_next_shm.len()) };
    ok.then_some(out_next_shm[0])
}

pub fn store_scoped_authorizer_allowed(phase: u8, has_accessor: bool, action_tag: u8, db_name: &[u8], table_name: &[u8], col_or_fn: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_authorizer_allowed(phase, has_accessor, action_tag, db_name.as_ptr(), db_name.len(), table_name.as_ptr(), table_name.len(), col_or_fn.as_ptr(), col_or_fn.len()) }
}

pub fn store_preserve_is_valid_identifier(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_preserve_is_valid_identifier(value.as_ptr(), value.len()) }
}

pub fn store_preserve_validate_artifact_hex(artifact: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_preserve_validate_artifact_hex(artifact.as_ptr(), artifact.len()) }
}

pub fn store_preserve_terminal_allowed(data_count: usize, byte_count: usize, pressure: bool, stop: bool, state_tag: u8, has_exit: bool, exit_code: i32) -> bool {
    unsafe { ffi::aq_bridge_store_preserve_terminal_allowed(data_count, byte_count, pressure, stop, state_tag, has_exit, exit_code) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_preserve_observation_step(seq: usize, data_count: usize, byte_count: usize, pressure: bool, stop: bool, has_terminal: bool, obs_kind: u8, expected_ordinal: usize, obs_ordinal: usize, obs_run_seq: usize, obs_ms: u64, binding_matches: bool, data_text: &[u8], term_state: u8, has_exit: bool, exit_code: i32) -> Option<[usize; 4]> {
    let mut out_next = [0usize; 4];
    let ok = unsafe { ffi::aq_bridge_store_preserve_observation_step(seq, data_count, byte_count, pressure, stop, has_terminal, obs_kind, expected_ordinal, obs_ordinal, obs_run_seq, obs_ms, binding_matches, data_text.as_ptr(), data_text.len(), term_state, has_exit, exit_code, out_next.as_mut_ptr(), out_next.len()) };
    ok.then_some(out_next)
}

pub fn store_preserve_is_detach_eligible(seq: usize, pressure: bool, stop: bool, has_terminal: bool) -> bool {
    unsafe { ffi::aq_bridge_store_preserve_is_detach_eligible(seq, pressure, stop, has_terminal) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_preserve_validate_phase_shape(phase_tag: u8, managed: bool, has_initial_bound: bool, has_managed_start: bool, has_managed_restart: bool, has_detached: bool, has_adopted: bool, has_ready: bool, has_activated: bool, has_withdrawn: bool, has_applied: bool) -> bool {
    unsafe { ffi::aq_bridge_store_preserve_validate_phase_shape(phase_tag, managed, has_initial_bound, has_managed_start, has_managed_restart, has_detached, has_adopted, has_ready, has_activated, has_withdrawn, has_applied) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_preserve_reconcile_phase_step(op_tag: u8, cur_phase: u8, has_existing_receipt: bool, existing_matches: bool, old_epoch: u64, receipt_epoch: u64, now_ms: u64, occurrence_matches: bool, occurrence_is_new: bool, prefix_ok: bool, detach_eligible: bool) -> (u8, u8) {
    let mut out_next_phase = [0u8; 1];
    let res = unsafe { ffi::aq_bridge_store_preserve_reconcile_phase_step(op_tag, cur_phase, has_existing_receipt, existing_matches, old_epoch, receipt_epoch, now_ms, occurrence_matches, occurrence_is_new, prefix_ok, detach_eligible, out_next_phase.as_mut_ptr(), out_next_phase.len()) };
    (res, out_next_phase[0])
}

pub fn store_preserve_validate_raw_run_row(has_pid: bool, pid_i64: i64, started_at_ms: i64, has_ended: bool, ended_at_ms: i64, uses_secrets: i64, cut_off: i64) -> bool {
    unsafe { ffi::aq_bridge_store_preserve_validate_raw_run_row(has_pid, pid_i64, started_at_ms, has_ended, ended_at_ms, uses_secrets, cut_off) }
}

pub fn store_trigger_parse_scope(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_trigger_parse_scope(raw.as_ptr(), raw.len()) }
}

pub fn store_trigger_parse_global_executor(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_trigger_parse_global_executor(raw.as_ptr(), raw.len()) }
}

pub fn store_trigger_parse_board_action(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_trigger_parse_board_action(raw.as_ptr(), raw.len()) }
}

pub fn store_trigger_parse_kind(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_trigger_parse_kind(raw.as_ptr(), raw.len()) }
}

pub fn store_trigger_parse_outcome(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_trigger_parse_outcome(raw.as_ptr(), raw.len()) }
}

pub fn store_trigger_parse_event_state(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_trigger_parse_event_state(raw.as_ptr(), raw.len()) }
}

pub fn store_memory_parse_ledger_state(raw: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_store_memory_parse_ledger_state(raw.as_ptr(), raw.len()) }
}

pub fn store_error_is_transient_sqlite(sqlite_code: i32) -> bool {
    unsafe { ffi::aq_bridge_store_error_is_transient_sqlite(sqlite_code) }
}

pub fn store_error_is_unreadable(error_kind: u8, sqlite_code: i32) -> bool {
    unsafe { ffi::aq_bridge_store_error_is_unreadable(error_kind, sqlite_code) }
}

pub fn store_error_to_api_code(error_kind: u8) -> (u8, bool) {
    let mut out_retryable = [0u8; 1];
    let res = unsafe { ffi::aq_bridge_store_error_to_api_code(error_kind, out_retryable.as_mut_ptr(), out_retryable.len()) };
    (res, out_retryable[0] != 0)
}

pub fn store_notes_check_seen_version(has_seen: bool, seen_version: u64, now_version: u64) -> u8 {
    unsafe { ffi::aq_bridge_store_notes_check_seen_version(has_seen, seen_version, now_version) }
}

pub fn store_backlog_search_shows_done(with_done: bool, has_column: bool, has_parent: bool, has_query: bool) -> bool {
    unsafe { ffi::aq_bridge_store_backlog_search_shows_done(with_done, has_column, has_parent, has_query) }
}

pub fn store_backlog_parse_ticket_hash_number(word: &[u8]) -> Option<u64> {
    let mut out_num = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_store_backlog_parse_ticket_hash_number(word.as_ptr(), word.len(), out_num.as_mut_ptr(), out_num.len()) };
    ok.then_some(out_num[0])
}

pub fn engine_auth_session_expires_at_ms(now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_engine_auth_session_expires_at_ms(now_ms) }
}

pub fn engine_auth_bootstrap_expires_at_ms(now_ms: u64, ttl_secs: u64) -> u64 {
    unsafe { ffi::aq_bridge_engine_auth_bootstrap_expires_at_ms(now_ms, ttl_secs) }
}

pub fn engine_ws_fallback_should_reject(is_ws_upgrade: bool, path: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_ws_fallback_should_reject(is_ws_upgrade, path.as_ptr(), path.len()) }
}

#[allow(clippy::too_many_arguments)]
pub fn engine_ws_cswsh_verdict(is_ws_upgrade: bool, has_meta: bool, is_ws_route: bool, has_caller: bool, auth_method_tag: u8, sfs_state: u8, sfs_value: &[u8], origin_state: u8, origin_matches: bool) -> u16 {
    unsafe { ffi::aq_bridge_engine_ws_cswsh_verdict(is_ws_upgrade, has_meta, is_ws_route, has_caller, auth_method_tag, sfs_state, sfs_value.as_ptr(), sfs_value.len(), origin_state, origin_matches) }
}

pub fn engine_ws_project_id_in_path(path: &[u8]) -> (u8, [usize; 2]) {
    let mut out_span = [0usize; 2];
    let res = unsafe { ffi::aq_bridge_engine_ws_project_id_in_path(path.as_ptr(), path.len(), out_span.as_mut_ptr(), out_span.len()) };
    (res, out_span)
}

pub fn engine_http_errors_clamp_limit(has_limit: bool, limit: usize) -> usize {
    unsafe { ffi::aq_bridge_engine_http_errors_clamp_limit(has_limit, limit) }
}

pub fn engine_http_page_errors_batch_ok(count: usize) -> bool {
    unsafe { ffi::aq_bridge_engine_http_page_errors_batch_ok(count) }
}

pub fn engine_http_page_error_clamp_times(has_times: bool, times: usize) -> usize {
    unsafe { ffi::aq_bridge_engine_http_page_error_clamp_times(has_times, times) }
}

pub fn engine_http_page_error_clamp_at_ms(has_at_ms: bool, at_ms: u64, now_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_engine_http_page_error_clamp_at_ms(has_at_ms, at_ms, now_ms) }
}

pub fn engine_webhook_validate_delivery_id(raw_id: &[u8]) -> Option<[usize; 2]> {
    let mut out_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_engine_webhook_validate_delivery_id(raw_id.as_ptr(), raw_id.len(), out_span.as_mut_ptr(), out_span.len()) };
    ok.then_some(out_span)
}

pub fn engine_webhook_check_replay_window(now_ms: u64, timestamp_secs: i64, replay_window_secs: u32) -> bool {
    unsafe { ffi::aq_bridge_engine_webhook_check_replay_window(now_ms, timestamp_secs, replay_window_secs) }
}

pub fn engine_webhook_extract_v1_signature(raw_sig: &[u8]) -> Option<[usize; 2]> {
    let mut out_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_engine_webhook_extract_v1_signature(raw_sig.as_ptr(), raw_sig.len(), out_span.as_mut_ptr(), out_span.len()) };
    ok.then_some(out_span)
}

pub fn engine_vault_is_core_crate_target(root: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_is_core_crate_target(root.as_ptr(), root.len()) }
}

pub fn engine_vault_is_core_crate_dir(root: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_is_core_crate_dir(root.as_ptr(), root.len()) }
}

pub fn engine_vault_is_workspace_tracing_target(place: &[u8], root_is_registered_module: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_is_workspace_tracing_target(place.as_ptr(), place.len(), root_is_registered_module) }
}

pub fn engine_vault_is_workspace_source_path(place: &[u8], root_is_registered_module: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_is_workspace_source_path(place.as_ptr(), place.len(), root_is_registered_module) }
}

pub fn engine_vault_is_static_place_kind_allowed(kind_tag: u8, place: &[u8], is_registered_route_or_cmd: bool, is_core_tool: bool, is_registered_module: bool, is_registered_provider: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_is_static_place_kind_allowed(kind_tag, place.as_ptr(), place.len(), is_registered_route_or_cmd, is_core_tool, is_registered_module, is_registered_provider) }
}

pub fn engine_crash_place_of_span(file_path: &[u8]) -> Option<[usize; 2]> {
    let mut out_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_engine_crash_place_of_span(file_path.as_ptr(), file_path.len(), out_span.as_mut_ptr(), out_span.len()) };
    ok.then_some(out_span)
}

pub fn engine_crash_lasted_bucket(elapsed_ms: u64) -> (u8, u64) {
    let mut out_value = [0u64; 1];
    let res = unsafe { ffi::aq_bridge_engine_crash_lasted_bucket(elapsed_ms, out_value.as_mut_ptr(), out_value.len()) };
    (res, out_value[0])
}

pub fn engine_hang_spans_overlap(a_start: u64, a_end: u64, b_start: u64, b_end: u64) -> bool {
    unsafe { ffi::aq_bridge_engine_hang_spans_overlap(a_start, a_end, b_start, b_end) }
}

pub fn engine_dirfs_validate_rel_path(rel: &[u8], allow_reserved: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_dirfs_validate_rel_path(rel.as_ptr(), rel.len(), allow_reserved) }
}

pub fn engine_msgfiles_is_safe_segment(value: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_msgfiles_is_safe_segment(value.as_ptr(), value.len()) }
}

pub fn engine_portrait_parse_data_url_spans(data_url: &[u8]) -> Option<[usize; 4]> {
    let mut out_spans = [0usize; 4];
    let ok = unsafe { ffi::aq_bridge_engine_portrait_parse_data_url_spans(data_url.as_ptr(), data_url.len(), out_spans.as_mut_ptr(), out_spans.len()) };
    ok.then_some(out_spans)
}

pub fn engine_portrait_validate_base64(encoded: &[u8]) -> Option<usize> {
    let mut out_decoded_len = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_engine_portrait_validate_base64(encoded.as_ptr(), encoded.len(), out_decoded_len.as_mut_ptr(), out_decoded_len.len()) };
    ok.then_some(out_decoded_len[0])
}

pub fn engine_doc_validate_snapshot_sha256(sha256: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_doc_validate_snapshot_sha256(sha256.as_ptr(), sha256.len()) }
}

pub fn engine_doc_megabytes_tenths(bytes: u64) -> Option<[u64; 2]> {
    let mut out_parts = [0u64; 2];
    let ok = unsafe { ffi::aq_bridge_engine_doc_megabytes_tenths(bytes, out_parts.as_mut_ptr(), out_parts.len()) };
    ok.then_some(out_parts)
}

pub fn engine_doc_preview_is_binary(bytes: &[u8], max_scan: usize) -> bool {
    unsafe { ffi::aq_bridge_engine_doc_preview_is_binary(bytes.as_ptr(), bytes.len(), max_scan) }
}

pub fn engine_doc_page_has_doctype(page: &[u8]) -> (bool, usize) {
    let mut out_body_start = [0usize; 1];
    let res = unsafe { ffi::aq_bridge_engine_doc_page_has_doctype(page.as_ptr(), page.len(), out_body_start.as_mut_ptr(), out_body_start.len()) };
    (res, out_body_start[0])
}

pub fn engine_doc_file_serve_policy(is_external: bool, download: bool, mime_kind: u8, has_shown_media_type: bool, in_frame: bool, has_valid_pass: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_doc_file_serve_policy(is_external, download, mime_kind, has_shown_media_type, in_frame, has_valid_pass) }
}

pub fn engine_project_files_validate_rel_path(rel: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_project_files_validate_rel_path(rel.as_ptr(), rel.len()) }
}

pub fn engine_web_pass_can_spend(pass_matches: bool, doc_matches: bool, version_matches: bool, now_ms: u64, until_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_engine_web_pass_can_spend(pass_matches, doc_matches, version_matches, now_ms, until_ms) }
}

pub fn engine_http_msgfile_upload_size_ok(has_content_length: bool, content_length: usize, max_bytes: usize) -> bool {
    unsafe { ffi::aq_bridge_engine_http_msgfile_upload_size_ok(has_content_length, content_length, max_bytes) }
}

pub fn engine_custody_is_safe_flat_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_custody_is_safe_flat_name(name.as_ptr(), name.len()) }
}

pub fn engine_custody_state_is_held(state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_engine_custody_state_is_held(state_tag) }
}

pub fn engine_custody_quota_allows(held_items: usize, held_bytes: u64, add_bytes: u64) -> bool {
    unsafe { ffi::aq_bridge_engine_custody_quota_allows(held_items, held_bytes, add_bytes) }
}

pub fn engine_custody_reconcile_pending(state_tag: u8, slot_exists: bool, fingerprint_matches: bool, src_exists: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_custody_reconcile_pending(state_tag, slot_exists, fingerprint_matches, src_exists) }
}

pub fn engine_setup_scan_budget_status(total_bytes: u64, elapsed_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_engine_setup_scan_budget_status(total_bytes, elapsed_ms) }
}

pub fn engine_setup_validate_anchored_rel_bytes(rel: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_setup_validate_anchored_rel_bytes(rel.as_ptr(), rel.len()) }
}

pub fn engine_managed_preserve_safe_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_managed_preserve_safe_name(name.as_ptr(), name.len()) }
}

pub fn engine_managed_preserve_marker_valid(schema: i64, expected_schema: i64, launcher_pid: u32, artifact_hex: &[u8], file_mode: u32, require_private_mode: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_managed_preserve_marker_valid(schema, expected_schema, launcher_pid, artifact_hex.as_ptr(), artifact_hex.len(), file_mode, require_private_mode) }
}

pub fn engine_preserve_protocol_accepts(call_tag: u8, ctrl_kind: u8, answer_tag: u8, receipt_kind: u8) -> bool {
    unsafe { ffi::aq_bridge_engine_preserve_protocol_accepts(call_tag, ctrl_kind, answer_tag, receipt_kind) }
}

pub fn engine_vault_stamp_matches_settled(before_seq: u64, after_seq: u64) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_stamp_matches_settled(before_seq, after_seq) }
}

pub fn engine_vault_seqlock_step(seq: u64, is_enter: bool, pending: bool) -> u64 {
    unsafe { ffi::aq_bridge_engine_vault_seqlock_step(seq, is_enter, pending) }
}

#[allow(clippy::too_many_arguments)]
pub fn engine_policy_authority_step(op_tag: u8, active: bool, retired: bool, cur_enabled: bool, generation: u64, expected_gen: u64, next_enabled: bool, next_changed: bool, refresh_err: bool) -> (u8, [u64; 2]) {
    let mut out_next = [0u64; 2];
    let res = unsafe { ffi::aq_bridge_engine_policy_authority_step(op_tag, active, retired, cur_enabled, generation, expected_gen, next_enabled, next_changed, refresh_err, out_next.as_mut_ptr(), out_next.len()) };
    (res, out_next)
}

pub fn engine_sse_initial_cursor(latest: u64, has_last_event_id: bool, last_event_id: u64, has_after: bool, after: u64, journal_mismatch: bool) -> (bool, u64) {
    let mut out_cursor = [0u64; 1];
    let res = unsafe { ffi::aq_bridge_engine_sse_initial_cursor(latest, has_last_event_id, last_event_id, has_after, after, journal_mismatch, out_cursor.as_mut_ptr(), out_cursor.len()) };
    (res, out_cursor[0])
}

pub fn engine_change_authorize_fenced(has_caller: bool, has_limits: bool, has_policy: bool, gate_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_engine_change_authorize_fenced(has_caller, has_limits, has_policy, gate_tag) }
}

pub fn engine_discovery_is_skip_dir(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_discovery_is_skip_dir(name.as_ptr(), name.len()) }
}

pub fn engine_worktree_scheduler_can_admit(active_count: usize, max_concurrency: usize, has_repo: bool, repo_is_busy: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_worktree_scheduler_can_admit(active_count, max_concurrency, has_repo, repo_is_busy) }
}

// ── Batch Kova-25 (ABI v28): store (56) & engine (56) ───────────────────────────────────────

pub fn store_module_tx_validate_client_id(client_id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_module_tx_validate_client_id(client_id.as_ptr(), client_id.len()) }
}

pub fn store_module_tx_validate_draft_key(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_module_tx_validate_draft_key(key.as_ptr(), key.len()) }
}

pub fn store_module_tx_validate_draft_prefix(prefix: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_module_tx_validate_draft_prefix(prefix.as_ptr(), prefix.len()) }
}

pub fn store_module_tx_validate_channel_name(channel: &[u8]) -> Option<[usize; 2]> {
    let mut out_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_store_module_tx_validate_channel_name(channel.as_ptr(), channel.len(), out_span.as_mut_ptr(), out_span.len()) };
    ok.then_some(out_span)
}

pub fn store_module_tx_validate_expiry_ms(has_expiry: bool, expires_at_ms: u64, now_ms: u64, max_ttl_ms: u64) -> u8 {
    unsafe { ffi::aq_bridge_store_module_tx_validate_expiry_ms(has_expiry, expires_at_ms, now_ms, max_ttl_ms) }
}

pub fn store_module_tx_validate_policy_wake_input(source_tag: u8, has_task_id: bool, channel: &[u8], source_id: &[u8]) -> (u8, [usize; 4]) {
    let mut out_spans = [0usize; 4];
    let res = unsafe { ffi::aq_bridge_store_module_tx_validate_policy_wake_input(source_tag, has_task_id, channel.as_ptr(), channel.len(), source_id.as_ptr(), source_id.len(), out_spans.as_mut_ptr(), out_spans.len()) };
    (res, out_spans)
}

pub fn store_module_tx_sanitize_policy_wake_label(from_tag: u8, has_steer_into: bool) -> Option<[u8; 2]> {
    let mut out_sanitized = [0u8; 2];
    let ok = unsafe { ffi::aq_bridge_store_module_tx_sanitize_policy_wake_label(from_tag, has_steer_into, out_sanitized.as_mut_ptr(), out_sanitized.len()) };
    ok.then_some(out_sanitized)
}

pub fn store_module_tx_validate_relayed_actor(actor: &[u8], relayed_by: &[u8], is_mail: bool) -> bool {
    unsafe { ffi::aq_bridge_store_module_tx_validate_relayed_actor(actor.as_ptr(), actor.len(), relayed_by.as_ptr(), relayed_by.len(), is_mail) }
}

pub fn store_module_tx_validate_relayed_decision_state(state_tag: u8, kind_tag: u8, has_action: bool, has_expected_rev: bool, expected_rev: u64, current_rev: u64) -> u8 {
    unsafe { ffi::aq_bridge_store_module_tx_validate_relayed_decision_state(state_tag, kind_tag, has_action, has_expected_rev, expected_rev, current_rev) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_module_tx_validate_standalone_usage(started_at_ms: u64, ended_at_ms: u64, t0: i64, t1: i64, t2: i64, t3: i64, t4: i64, has_cost: bool, cost_is_finite_nonneg: bool, pricing_tag: u8, is_partial: bool) -> (u8, [u8; 2]) {
    let mut out_flags = [0u8; 2];
    let res = unsafe { ffi::aq_bridge_store_module_tx_validate_standalone_usage(started_at_ms, ended_at_ms, t0, t1, t2, t3, t4, has_cost, cost_is_finite_nonneg, pricing_tag, is_partial, out_flags.as_mut_ptr(), out_flags.len()) };
    (res, out_flags)
}

pub fn store_module_mig_validate_module_id(id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_module_mig_validate_module_id(id.as_ptr(), id.len()) }
}

pub fn store_module_mig_validate_versions(versions: &[i64]) -> u8 {
    unsafe { ffi::aq_bridge_store_module_mig_validate_versions(versions.as_ptr(), versions.len()) }
}

pub fn store_module_mig_check_downgrade(current_version: i64, max_compiled: i64) -> u8 {
    unsafe { ffi::aq_bridge_store_module_mig_check_downgrade(current_version, max_compiled) }
}

pub fn store_module_mig_diff_entry_allowed(module_id: &[u8], obj_type_tag: u8, name: &[u8], tbl_name: &[u8], is_removal: bool) -> bool {
    unsafe { ffi::aq_bridge_store_module_mig_diff_entry_allowed(module_id.as_ptr(), module_id.len(), obj_type_tag, name.as_ptr(), name.len(), tbl_name.as_ptr(), tbl_name.len(), is_removal) }
}

pub fn store_module_mig_core_fk_allowed(module_id: &[u8], core_table: &[u8], referenced_table: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_module_mig_core_fk_allowed(module_id.as_ptr(), module_id.len(), core_table.as_ptr(), core_table.len(), referenced_table.as_ptr(), referenced_table.len()) }
}

pub fn store_module_mig_count_pending(versions: &[i64], current_version: i64) -> (u8, usize) {
    let mut out_count = [0usize; 1];
    let res = unsafe { ffi::aq_bridge_store_module_mig_count_pending(versions.as_ptr(), versions.len(), current_version, out_count.as_mut_ptr(), out_count.len()) };
    (res, out_count[0])
}

pub fn store_session_pref_is_uuid(id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_session_pref_is_uuid(id.as_ptr(), id.len()) }
}

pub fn store_session_pref_auto_end_minutes_valid(minutes: u32) -> bool {
    unsafe { ffi::aq_bridge_store_session_pref_auto_end_minutes_valid(minutes) }
}

pub fn store_session_pref_worker_eligible(agent_kind_tag: u8, is_archived: bool, has_project: bool, project_is_open: bool) -> bool {
    unsafe { ffi::aq_bridge_store_session_pref_worker_eligible(agent_kind_tag, is_archived, has_project, project_is_open) }
}

pub fn store_session_pref_validate_draft_pair(client_id: &[u8], draft_key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_session_pref_validate_draft_pair(client_id.as_ptr(), client_id.len(), draft_key.as_ptr(), draft_key.len()) }
}

pub fn store_session_pref_should_clear_pending(old_enabled: bool, new_enabled: bool, minutes: u32) -> u8 {
    unsafe { ffi::aq_bridge_store_session_pref_should_clear_pending(old_enabled, new_enabled, minutes) }
}

pub fn store_scoped_mem_validate_internal_id(bytes: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_mem_validate_internal_id(bytes.as_ptr(), bytes.len()) }
}

pub fn store_scoped_mem_agent_row_valid(kind: &[u8], scope_kind: &[u8], archived_is_null: bool, occurrence: i64, id_matches_selected: bool) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_mem_agent_row_valid(kind.as_ptr(), kind.len(), scope_kind.as_ptr(), scope_kind.len(), archived_is_null, occurrence, id_matches_selected) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_scoped_mem_conv_row_valid(put_away_null: bool, parent_null: bool, lineage_null: bool, fork_session_null: bool, fork_place_null: bool, occurrence: i64, id_matches_selected: bool, project_matches: bool, agent_matches: bool) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_mem_conv_row_valid(put_away_null, parent_null, lineage_null, fork_session_null, fork_place_null, occurrence, id_matches_selected, project_matches, agent_matches) }
}

pub fn store_scoped_vfs_classify_open_flags(flags: i32) -> u8 {
    unsafe { ffi::aq_bridge_store_scoped_vfs_classify_open_flags(flags) }
}

pub fn store_scoped_vfs_is_extra_pager(flags: i32, main_already_seen: bool) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_vfs_is_extra_pager(flags, main_already_seen) }
}

pub fn store_scoped_vfs_next_serial(current: u64) -> Option<u64> {
    let mut out_next = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_store_scoped_vfs_next_serial(current, out_next.as_mut_ptr(), out_next.len()) };
    ok.then_some(out_next[0])
}

pub fn store_scoped_vfs_io_methods_valid(is_main_db: bool, i_version: i32, has_shm_map: bool, has_required_v1: bool, has_shm_rest: bool, has_fetch: bool, has_unfetch: bool) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_vfs_io_methods_valid(is_main_db, i_version, has_shm_map, has_required_v1, has_shm_rest, has_fetch, has_unfetch) }
}

pub fn store_scoped_vfs_file_control_allowed(is_ordinary: bool, op: i32) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_vfs_file_control_allowed(is_ordinary, op) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_scoped_vfs_measure_check(warm_matches: bool, budget_ok: bool, identity_matches: bool, is_database: bool, moved_rc_ok: bool, moved_val: i32, size_rc_ok: bool, size: i64, path_size: i64, limit: i64) -> bool {
    unsafe { ffi::aq_bridge_store_scoped_vfs_measure_check(warm_matches, budget_ok, identity_matches, is_database, moved_rc_ok, moved_val, size_rc_ok, size, path_size, limit) }
}

pub fn store_agent_setup_effective_ask_user(is_archived: bool, base_ask_user: bool, setting_ask_user: bool, asks_nobody: bool) -> bool {
    unsafe { ffi::aq_bridge_store_agent_setup_effective_ask_user(is_archived, base_ask_user, setting_ask_user, asks_nobody) }
}

pub fn store_agent_setup_effective_memory_mode(is_archived: bool, base_mode_tag: u8, setting_mode_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_store_agent_setup_effective_memory_mode(is_archived, base_mode_tag, setting_mode_tag) }
}

pub fn store_agent_setup_browser_if_readable(is_ok: bool, ok_val: bool, err_is_unreadable: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_agent_setup_browser_if_readable(is_ok, ok_val, err_is_unreadable) }
}

pub fn store_agent_setup_new_work_dispatch(work_kind_tag: u8, executor_kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_store_agent_setup_new_work_dispatch(work_kind_tag, executor_kind_tag) }
}

pub fn store_knowledge_validate_prompt_fields(title: &[u8], content: &[u8], has_secret: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_knowledge_validate_prompt_fields(title.as_ptr(), title.len(), content.as_ptr(), content.len(), has_secret) }
}

pub fn store_knowledge_validate_skill_fields(name: &[u8], has_secret: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_knowledge_validate_skill_fields(name.as_ptr(), name.len(), has_secret) }
}

pub fn store_knowledge_check_revision_match(has_seen: bool, seen: u64, current: u64) -> u8 {
    unsafe { ffi::aq_bridge_store_knowledge_check_revision_match(has_seen, seen, current) }
}

pub fn store_knowledge_note_title_span(raw_title: &[u8], prev_chars: usize) -> (u8, [usize; 2]) {
    let mut out_span = [0usize; 2];
    let res = unsafe { ffi::aq_bridge_store_knowledge_note_title_span(raw_title.as_ptr(), raw_title.len(), prev_chars, out_span.as_mut_ptr(), out_span.len()) };
    (res, out_span)
}

#[allow(clippy::too_many_arguments)]
pub fn store_knowledge_note_edit_guard(is_archived: bool, is_move: bool, has_title: bool, has_text: bool, is_partial: bool, has_seen: bool, seen: u64, current_version: u64, is_wiped: bool, is_agent: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_knowledge_note_edit_guard(is_archived, is_move, has_title, has_text, is_partial, has_seen, seen, current_version, is_wiped, is_agent) }
}

pub fn store_knowledge_note_delete_guard(is_agent: bool, is_archived: bool, seen: u64, current_version: u64) -> u8 {
    unsafe { ffi::aq_bridge_store_knowledge_note_delete_guard(is_agent, is_archived, seen, current_version) }
}

pub fn store_knowledge_note_archive_timestamp(is_archived: bool, has_existing_at: bool, existing_at_ms: u64, now_ms: u64) -> (u8, u64) {
    let mut out_ts = [0u64; 1];
    let res = unsafe { ffi::aq_bridge_store_knowledge_note_archive_timestamp(is_archived, has_existing_at, existing_at_ms, now_ms, out_ts.as_mut_ptr(), out_ts.len()) };
    (res, out_ts[0])
}

pub fn store_knowledge_library_agent_secret_guard(has_secret: bool, is_restore: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_knowledge_library_agent_secret_guard(has_secret, is_restore) }
}

pub fn store_worktree_merge_result_outcome(kind_tag: u8, has_commit: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_worktree_merge_result_outcome(kind_tag, has_commit) }
}

pub fn store_worktree_can_merge_now(merge_state_tag: u8, agent_working: bool, in_setup: bool) -> bool {
    unsafe { ffi::aq_bridge_store_worktree_can_merge_now(merge_state_tag, agent_working, in_setup) }
}

pub fn store_worktree_reserve_removal_allowed(wt_matches: bool, seq_matches: bool, state_tag: u8, agent_working: bool, command_running: bool, in_setup: bool, team_running: bool) -> bool {
    unsafe { ffi::aq_bridge_store_worktree_reserve_removal_allowed(wt_matches, seq_matches, state_tag, agent_working, command_running, in_setup, team_running) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_worktree_validate_ack(project_open: bool, has_task: bool, state_tag: u8, keep: bool, merge_state_tag: u8, agent_working: bool, command_running: bool, ticket_open: bool, in_setup: bool, setup_undecided: bool, team_running: bool, wt_matches: bool, result_available: bool) -> bool {
    unsafe { ffi::aq_bridge_store_worktree_validate_ack(project_open, has_task, state_tag, keep, merge_state_tag, agent_working, command_running, ticket_open, in_setup, setup_undecided, team_running, wt_matches, result_available) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_worktree_ack_receipt_matches(is_owner_actor: bool, has_exec_id: bool, seq_matches: bool, provenance_is_ext_verified: bool, source_ref: &[u8], branch_name: &[u8], target_ref: &[u8], has_expected_target: bool, expected_target: &[u8], retarget: bool, repo_matches: bool, checkout_matches: bool) -> bool {
    unsafe { ffi::aq_bridge_store_worktree_ack_receipt_matches(is_owner_actor, has_exec_id, seq_matches, provenance_is_ext_verified, source_ref.as_ptr(), source_ref.len(), branch_name.as_ptr(), branch_name.len(), target_ref.as_ptr(), target_ref.len(), has_expected_target, expected_target.as_ptr(), expected_target.len(), retarget, repo_matches, checkout_matches) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_worktree_setup_arm_cas_ok(wt_state_tag: u8, setup_state_tag: u8, ledger_corrupt: bool, gen_matches: bool, rev_matches: bool, has_attempt: bool, attempt_matches: bool, attempt_phase_tag: u8, attempt_cancelled: bool) -> bool {
    unsafe { ffi::aq_bridge_store_worktree_setup_arm_cas_ok(wt_state_tag, setup_state_tag, ledger_corrupt, gen_matches, rev_matches, has_attempt, attempt_matches, attempt_phase_tag, attempt_cancelled) }
}

#[allow(clippy::too_many_arguments)]
pub fn store_worktree_setup_settle_cas_ok(setup_state_tag: u8, has_expected_gen: bool, gen_matches: bool, has_expected_rev: bool, ledger_rev: u64, expected_rev: u64, has_expected_attempt: bool, attempt_matches: bool, has_failure: bool, is_engine_ended: bool) -> Option<u8> {
    let mut out_next_state = [0u8; 1];
    let ok = unsafe { ffi::aq_bridge_store_worktree_setup_settle_cas_ok(setup_state_tag, has_expected_gen, gen_matches, has_expected_rev, ledger_rev, expected_rev, has_expected_attempt, attempt_matches, has_failure, is_engine_ended, out_next_state.as_mut_ptr(), out_next_state.len()) };
    ok.then_some(out_next_state[0])
}

pub fn store_prepared_message_body_valid(text: &[u8], file_count: usize) -> bool {
    unsafe { ffi::aq_bridge_store_prepared_message_body_valid(text.as_ptr(), text.len(), file_count) }
}

pub fn store_prepared_can_send_due(has_last_turn_ahead: bool, is_edited: bool, has_send_at: bool, send_at_ms: u64, now_ms: u64, is_paused: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_prepared_can_send_due(has_last_turn_ahead, is_edited, has_send_at, send_at_ms, now_ms, is_paused) }
}

pub fn store_prepared_reader_allowed(has_project: bool, from_eq_to: bool, reader_is_other: bool, reader_is_fork: bool, has_conversation: bool) -> u8 {
    unsafe { ffi::aq_bridge_store_prepared_reader_allowed(has_project, from_eq_to, reader_is_other, reader_is_fork, has_conversation) }
}

pub fn store_ownership_state_is_blocking(state_tag: u8, folder_scoped: bool) -> bool {
    unsafe { ffi::aq_bridge_store_ownership_state_is_blocking(state_tag, folder_scoped) }
}

pub fn store_ownership_stage_crash_bound(has_existing_bound: bool, existing_bound_ms: u64, has_last_alive: bool, last_alive_ms: u64, started_at_ms: u64) -> Option<u64> {
    let mut out_bound = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_store_ownership_stage_crash_bound(has_existing_bound, existing_bound_ms, has_last_alive, last_alive_ms, started_at_ms, out_bound.as_mut_ptr(), out_bound.len()) };
    ok.then_some(out_bound[0])
}

pub fn store_ownership_transition_allowed(current_state_tag: u8, target_state_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_store_ownership_transition_allowed(current_state_tag, target_state_tag) }
}

pub fn store_runs_guards_restore_eligible(cut_off: bool, has_stop_requested: bool, is_process_kind: bool, project_open_unpaused: bool, setting_restores_commands: bool) -> bool {
    unsafe { ffi::aq_bridge_store_runs_guards_restore_eligible(cut_off, has_stop_requested, is_process_kind, project_open_unpaused, setting_restores_commands) }
}

pub fn engine_mcp_catalog_tool_place(name: &[u8], is_needed_group: bool) -> Option<[usize; 2]> {
    let mut out_place = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_engine_mcp_catalog_tool_place(name.as_ptr(), name.len(), is_needed_group, out_place.as_mut_ptr(), out_place.len()) };
    ok.then_some(out_place)
}

pub fn engine_mcp_catalog_is_always_load(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_mcp_catalog_is_always_load(name.as_ptr(), name.len()) }
}

pub fn engine_mcp_catalog_program_split(total_tools: usize, has_most: bool, most: usize) -> Option<[usize; 4]> {
    let mut out_plan = [0usize; 4];
    let ok = unsafe { ffi::aq_bridge_engine_mcp_catalog_program_split(total_tools, has_most, most, out_plan.as_mut_ptr(), out_plan.len()) };
    ok.then_some(out_plan)
}

pub fn engine_mcp_catalog_first_sentence_end(description: &[u8]) -> Option<usize> {
    let mut out_end = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_engine_mcp_catalog_first_sentence_end(description.as_ptr(), description.len(), out_end.as_mut_ptr(), out_end.len()) };
    ok.then_some(out_end[0])
}

pub fn engine_mcp_catalog_caller_redaction_flags(agent_kind_tag: u8, has_agents_save: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_catalog_caller_redaction_flags(agent_kind_tag, has_agents_save) }
}

pub fn engine_mcp_catalog_is_only_assistant_tool(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_mcp_catalog_is_only_assistant_tool(name.as_ptr(), name.len()) }
}

pub fn engine_mcp_catalog_assistant_reach(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_catalog_assistant_reach(name.as_ptr(), name.len()) }
}

pub fn engine_mcp_catalog_why_out_of_reach(agent_kind_tag: u8, name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_catalog_why_out_of_reach(agent_kind_tag, name.as_ptr(), name.len()) }
}

pub fn engine_mcp_memory_dispatch_op(name: &[u8]) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_memory_dispatch_op(name.as_ptr(), name.len()) }
}

pub fn engine_mcp_memory_read_access_gate(has_named_project: bool, has_kind: bool, kind_tag: u8, memory_mode_tag: u8, sees_assistant_notes: bool, project_memory_enabled: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_memory_read_access_gate(has_named_project, has_kind, kind_tag, memory_mode_tag, sees_assistant_notes, project_memory_enabled) }
}

pub fn engine_mcp_memory_consent_mode(memory_mode_tag: u8, touches_global: bool, is_assistant: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_memory_consent_mode(memory_mode_tag, touches_global, is_assistant) }
}

pub fn engine_mcp_memory_validate_mode(mode: &[u8], allow_move: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_memory_validate_mode(mode.as_ptr(), mode.len(), allow_move) }
}

pub fn engine_mcp_memory_validate_save_args(mode_tag: u8, has_find: bool, has_content: bool, has_cue: bool, has_move_field: bool, has_restore_version: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_memory_validate_save_args(mode_tag, has_find, has_content, has_cue, has_move_field, has_restore_version) }
}

pub fn engine_mcp_memory_reconcile_cas(has_rev: bool, rev_ver: u64, has_explicit_id: bool, ids_match: bool, has_explicit_ver: bool, explicit_ver: u64) -> (u8, u64) {
    let mut out_ver = [0u64; 1];
    let res = unsafe { ffi::aq_bridge_engine_mcp_memory_reconcile_cas(has_rev, rev_ver, has_explicit_id, ids_match, has_explicit_ver, explicit_ver, out_ver.as_mut_ptr(), out_ver.len()) };
    (res, out_ver[0])
}

pub fn engine_mcp_memory_saved_includes_version(mode_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_engine_mcp_memory_saved_includes_version(mode_tag) }
}

pub fn engine_mcp_knowledge_validate_show(word: &[u8], allowed_mask: u8) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_knowledge_validate_show(word.as_ptr(), word.len(), allowed_mask) }
}

pub fn engine_mcp_knowledge_withheld_kind(has_secret_shape: bool, has_hidden_value: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_knowledge_withheld_kind(has_secret_shape, has_hidden_value) }
}

pub fn engine_mcp_knowledge_prompt_scope_allowed(scope_kind_tag: u8, caller_has_project: bool, project_ids_match: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_mcp_knowledge_prompt_scope_allowed(scope_kind_tag, caller_has_project, project_ids_match) }
}

pub fn engine_mcp_knowledge_toolkit_hidden_count(total_skill_ids: usize, visible_included: usize) -> Option<usize> {
    let mut out_hidden = [0usize; 1];
    let ok = unsafe { ffi::aq_bridge_engine_mcp_knowledge_toolkit_hidden_count(total_skill_ids, visible_included, out_hidden.as_mut_ptr(), out_hidden.len()) };
    ok.then_some(out_hidden[0])
}

pub fn engine_mcp_knowledge_lesson_note_kind(state: &[u8], counted: u64, all_found: bool) -> (u8, u8) {
    let mut out_flags = [0u8; 1];
    let res = unsafe { ffi::aq_bridge_engine_mcp_knowledge_lesson_note_kind(state.as_ptr(), state.len(), counted, all_found, out_flags.as_mut_ptr(), out_flags.len()) };
    (res, out_flags[0])
}

pub fn engine_mcp_commands_dispatch_op(name: &[u8], is_restricted: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_commands_dispatch_op(name.as_ptr(), name.len(), is_restricted) }
}

pub fn engine_mcp_commands_visible_run_allowed(project_matches: bool, has_command_id: bool, command_visible: bool, started_by_caller: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_commands_visible_run_allowed(project_matches, has_command_id, command_visible, started_by_caller) }
}

pub fn engine_mcp_commands_mutate_guard(can_write_commands: bool, command_visible: bool, scope_kind_tag: u8, existing_has_secret: bool, new_line_has_secret: bool, is_folder_move: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_mcp_commands_mutate_guard(can_write_commands, command_visible, scope_kind_tag, existing_has_secret, new_line_has_secret, is_folder_move) }
}

pub fn engine_mcp_commands_validate_folder_name(name: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_mcp_commands_validate_folder_name(name.as_ptr(), name.len()) }
}

pub fn engine_vault_validate_key_id(key_id: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_validate_key_id(key_id.as_ptr(), key_id.len()) }
}

pub fn engine_vault_keychain_status_available(sec_status: i32, flags: u32) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_keychain_status_available(sec_status, flags) }
}

pub fn engine_vault_keychain_item_found(sec_status: i32) -> u8 {
    unsafe { ffi::aq_bridge_engine_vault_keychain_item_found(sec_status) }
}

pub fn engine_vault_keychain_creation_error(sec_status: i32) -> u8 {
    unsafe { ffi::aq_bridge_engine_vault_keychain_creation_error(sec_status) }
}

pub fn engine_vault_cipher_is_current_envelope(sealed: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_engine_vault_cipher_is_current_envelope(sealed.as_ptr(), sealed.len()) }
}

pub fn engine_vault_finish_change_action(pending: bool, next_state_tag: u8, has_valid_command: bool, was_accepted: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_vault_finish_change_action(pending, next_state_tag, has_valid_command, was_accepted) }
}

pub fn engine_state_awake_for_work(is_heard_at_work: bool, silent_turns: usize) -> u8 {
    unsafe { ffi::aq_bridge_engine_state_awake_for_work(is_heard_at_work, silent_turns) }
}

pub fn engine_state_is_local_window(origin_tag: u8, client_known: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_state_is_local_window(origin_tag, client_known) }
}

pub fn engine_state_grace_event_kind(changed: bool, prev_phase_tag: u8, next_phase_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_engine_state_grace_event_kind(changed, prev_phase_tag, next_phase_tag) }
}

pub fn engine_state_sse_conn_refcount_step(current_count: usize, is_connect: bool) -> (u8, usize) {
    let mut out_next = [0usize; 1];
    let res = unsafe { ffi::aq_bridge_engine_state_sse_conn_refcount_step(current_count, is_connect, out_next.as_mut_ptr(), out_next.len()) };
    (res, out_next[0])
}

pub fn engine_state_journal_drop_actions(raw_changes_before: u64, changes_before: u64, now_changes: u64) -> u8 {
    unsafe { ffi::aq_bridge_engine_state_journal_drop_actions(raw_changes_before, changes_before, now_changes) }
}

pub fn engine_state_run_silence_threshold_ms(is_http_model: bool) -> u64 {
    unsafe { ffi::aq_bridge_engine_state_run_silence_threshold_ms(is_http_model) }
}

pub fn engine_state_run_silence_check(last_sign_ms: u64, now_ms: u64, may_be_silent_ms: u64, has_patience: bool, patience_ms: u64) -> (u8, u64) {
    let mut out_ends = [0u64; 1];
    let res = unsafe { ffi::aq_bridge_engine_state_run_silence_check(last_sign_ms, now_ms, may_be_silent_ms, has_patience, patience_ms, out_ends.as_mut_ptr(), out_ends.len()) };
    (res, out_ends[0])
}

pub fn engine_state_background_kind_to_process(bg_kind_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_engine_state_background_kind_to_process(bg_kind_tag) }
}

pub fn engine_state_background_title_span(raw_title: &[u8]) -> Option<[usize; 2]> {
    let mut out_span = [0usize; 2];
    let ok = unsafe { ffi::aq_bridge_engine_state_background_title_span(raw_title.as_ptr(), raw_title.len(), out_span.as_mut_ptr(), out_span.len()) };
    ok.then_some(out_span)
}

pub fn engine_notice_offer_is_open(since_ms: u64, now_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_engine_notice_offer_is_open(since_ms, now_ms) }
}

pub fn engine_notice_select_channel(has_open_window: bool, has_known_listener: bool, app_rules_ok: bool, without_windows: bool, helper_available: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_notice_select_channel(has_open_window, has_known_listener, app_rules_ok, without_windows, helper_available) }
}

pub fn engine_notice_event_project_mode(project_id_count: usize) -> u8 {
    unsafe { ffi::aq_bridge_engine_notice_event_project_mode(project_id_count) }
}

#[allow(clippy::too_many_arguments)]
pub fn engine_notice_scope_allowed(scope_is_all: bool, is_raised_kind: bool, has_event_project: bool, event_project_allowed: bool, has_remembered: bool, remembered_nonempty: bool, remembered_all_allowed: bool, tag_is_bundled: bool, place_is_open_space: bool, has_place_project: bool, place_project_allowed: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_notice_scope_allowed(scope_is_all, is_raised_kind, has_event_project, event_project_allowed, has_remembered, remembered_nonempty, remembered_all_allowed, tag_is_bundled, place_is_open_space, has_place_project, place_project_allowed) }
}

pub fn engine_notice_direct_rate_limit(has_last: bool, elapsed_ms: u64) -> (u8, u64) {
    let mut out_retry_secs = [0u64; 1];
    let res = unsafe { ffi::aq_bridge_engine_notice_direct_rate_limit(has_last, elapsed_ms, out_retry_secs.as_mut_ptr(), out_retry_secs.len()) };
    (res, out_retry_secs[0])
}

pub fn engine_notice_direct_eligibility(rate_limited: bool, needs_you_enabled: bool, announces_now: bool, channel_tag: u8) -> u8 {
    unsafe { ffi::aq_bridge_engine_notice_direct_eligibility(rate_limited, needs_you_enabled, announces_now, channel_tag) }
}

pub fn engine_fixture_advance_generation(retired: bool, generation: u64) -> Option<u64> {
    let mut out_next = [0u64; 1];
    let ok = unsafe { ffi::aq_bridge_engine_fixture_advance_generation(retired, generation, out_next.as_mut_ptr(), out_next.len()) };
    ok.then_some(out_next[0])
}

pub fn engine_fixture_connect_allowed(peer_matches: bool, retired: bool, has_connection: bool, has_challenge: bool, challenge_matches: bool) -> bool {
    unsafe { ffi::aq_bridge_engine_fixture_connect_allowed(peer_matches, retired, has_connection, has_challenge, challenge_matches) }
}

pub fn engine_fixture_approval_valid(connected: bool, expected_alive: bool, gen_matches: bool, occ_matches: bool, now_ms: u64, expires_ms: u64) -> bool {
    unsafe { ffi::aq_bridge_engine_fixture_approval_valid(connected, expected_alive, gen_matches, occ_matches, now_ms, expires_ms) }
}

pub fn engine_fixture_admit_step(connected: bool, occurrence: u64, expected_next: u64, elapsed_since_rate_ms: u64, cur_rate: u32, request_valid: bool, has_active_grant: bool) -> (u8, [u64; 3]) {
    let mut out_next = [0u64; 3];
    let res = unsafe { ffi::aq_bridge_engine_fixture_admit_step(connected, occurrence, expected_next, elapsed_since_rate_ms, cur_rate, request_valid, has_active_grant, out_next.as_mut_ptr(), out_next.len()) };
    (res, out_next)
}

#[allow(clippy::too_many_arguments)]
pub fn engine_fixture_release_step(connected: bool, next_occ: u64, req_occ: u64, grant_ptr_eq: bool, grant_conn_eq: bool, peer_matches: bool, now_ms: u64, expires_ms: u64, has_screened_bytes: bool, frame_matches: bool, write_ok: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_fixture_release_step(connected, next_occ, req_occ, grant_ptr_eq, grant_conn_eq, peer_matches, now_ms, expires_ms, has_screened_bytes, frame_matches, write_ok) }
}

pub fn engine_ops_launch_can_start(supervisor_closed: bool, scope_kind_tag: u8, project_matches: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_ops_launch_can_start(supervisor_closed, scope_kind_tag, project_matches) }
}

pub fn engine_ops_launch_shell_end_map(end_kind_tag: u8, has_exit_code: bool, exit_code: i32) -> Option<[i64; 4]> {
    let mut out_outcome = [0i64; 4];
    let ok = unsafe { ffi::aq_bridge_engine_ops_launch_shell_end_map(end_kind_tag, has_exit_code, exit_code, out_outcome.as_mut_ptr(), out_outcome.len()) };
    ok.then_some(out_outcome)
}

#[allow(clippy::too_many_arguments)]
pub fn engine_ops_restore_revalidate_gate(has_stop_intent: bool, ownership_blocked: bool, has_persisted_canon: bool, persisted_is_dir: bool, has_expected_key: bool, folder_key_matches: bool, has_task_id: bool, has_recorded_ws: bool, ws_matches: bool, within_root: bool, canon_matches: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_ops_restore_revalidate_gate(has_stop_intent, ownership_blocked, has_persisted_canon, persisted_is_dir, has_expected_key, folder_key_matches, has_task_id, has_recorded_ws, ws_matches, within_root, canon_matches) }
}

pub fn engine_ops_receipt_is_retryable_store_err(err_kind_tag: u8) -> bool {
    unsafe { ffi::aq_bridge_engine_ops_receipt_is_retryable_store_err(err_kind_tag) }
}

pub fn engine_ops_receipt_retry_step(retryable: bool, fast_idx: usize, is_stopping: bool) -> (u8, [u64; 3]) {
    let mut out_next = [0u64; 3];
    let res = unsafe { ffi::aq_bridge_engine_ops_receipt_retry_step(retryable, fast_idx, is_stopping, out_next.as_mut_ptr(), out_next.len()) };
    (res, out_next)
}

pub fn engine_ops_receipt_annotate_terminal(has_pending_receipt: bool, pending_status_tag: u8, is_ending: bool, run_is_active: bool) -> u8 {
    unsafe { ffi::aq_bridge_engine_ops_receipt_annotate_terminal(has_pending_receipt, pending_status_tag, is_ending, run_is_active) }
}

// ── Batch Kova-26 (ABI v29 — AQ bug-fix kernels #144..#148, 21 wrappers) ────────────────────

pub fn runtime_provenance_key_valid(key: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_provenance_key_valid(key.as_ptr(), key.len()) }
}

pub fn runtime_provenance_token_valid(token: &[u8]) -> bool {
    unsafe { ffi::aq_bridge_runtime_provenance_token_valid(token.as_ptr(), token.len()) }
}

pub fn runtime_environ_has_provenance_cookie(environ: &[u8], key: &[u8], token: &[u8]) -> bool {
    unsafe {
        ffi::aq_bridge_runtime_environ_has_provenance_cookie(
            environ.as_ptr(),
            environ.len(),
            key.as_ptr(),
            key.len(),
            token.as_ptr(),
            token.len(),
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn runtime_process_cleanup_match(
    pid: i32,
    own_pid: i32,
    own_pgid: i32,
    own_sid: i32,
    proc_pgid: i32,
    proc_sid: i32,
    target_sid: i32,
    has_cookie_match: bool,
    has_proc_start: bool,
    proc_start_ms: u64,
    origin_start_ms: u64,
    max_end_ms: u64,
) -> u8 {
    unsafe {
        ffi::aq_bridge_runtime_process_cleanup_match(
            pid,
            own_pid,
            own_pgid,
            own_sid,
            proc_pgid,
            proc_sid,
            target_sid,
            has_cookie_match,
            has_proc_start,
            proc_start_ms,
            origin_start_ms,
            max_end_ms,
        )
    }
}

pub fn runtime_process_cleanup_can_signal_group(
    proc_pgid: i32,
    own_pid: i32,
    own_pgid: i32,
    own_sid: i32,
) -> bool {
    unsafe {
        ffi::aq_bridge_runtime_process_cleanup_can_signal_group(
            proc_pgid, own_pid, own_pgid, own_sid,
        )
    }
}

pub fn runtime_process_cleanup_settlement(
    remaining_same_session: usize,
    remaining_escaped: usize,
    scan_ok: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_runtime_process_cleanup_settlement(
            remaining_same_session,
            remaining_escaped,
            scan_ok,
        )
    }
}

pub fn store_team_cancel_ticket_transition(
    run_state_tag: u8,
    column_starts_work: bool,
    is_pending_col: bool,
    is_done_col: bool,
    has_pending_column: bool,
    has_todo_column: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_store_team_cancel_ticket_transition(
            run_state_tag,
            column_starts_work,
            is_pending_col,
            is_done_col,
            has_pending_column,
            has_todo_column,
        )
    }
}

pub fn store_team_cancel_ticket_transition_seq(current_seq: u64, moved: bool) -> Option<u64> {
    let mut out_next = [0u64; 1];
    let ok = unsafe {
        ffi::aq_bridge_store_team_cancel_ticket_transition_seq(
            current_seq,
            moved,
            out_next.as_mut_ptr(),
            out_next.len(),
        )
    };
    ok.then_some(out_next[0])
}

pub fn store_team_cancel_should_notify_interrupted(
    column_starts_work: bool,
    is_pending_col: bool,
    moved_out_of_starts_work: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_store_team_cancel_should_notify_interrupted(
            column_starts_work,
            is_pending_col,
            moved_out_of_starts_work,
        )
    }
}

pub fn store_run_incident_last_wake_effective_state(
    wake_state_tag: u8,
    has_execution: bool,
    exec_state_tag: u8,
    cancelled_by_person: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_store_run_incident_last_wake_effective_state(
            wake_state_tag,
            has_execution,
            exec_state_tag,
            cancelled_by_person,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn core_run_incident_can_deliver_v2(
    cond_tag: u8,
    deliveries: u32,
    seat_changed: bool,
    last_wake_state_tag: u8,
    acknowledged_by_coordinator: bool,
    has_last_settled: bool,
    last_settled_ms: u64,
    now_ms: u64,
) -> u8 {
    unsafe {
        ffi::aq_bridge_core_run_incident_can_deliver_v2(
            cond_tag,
            deliveries,
            seat_changed,
            last_wake_state_tag,
            acknowledged_by_coordinator,
            has_last_settled,
            last_settled_ms,
            now_ms,
        )
    }
}

pub fn engine_run_incident_silence_is_no_progress(
    now_ms: u64,
    last_sign_ms: u64,
    may_be_silent_ms: u64,
    has_active_tool_call: bool,
    active_tool_since_ms: u64,
    tool_patience_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_engine_run_incident_silence_is_no_progress(
            now_ms,
            last_sign_ms,
            may_be_silent_ms,
            has_active_tool_call,
            active_tool_since_ms,
            tool_patience_ms,
        )
    }
}

pub fn store_run_incident_prompt_sanitize_label(raw: &[u8], max_bytes: usize) -> Option<String> {
    let cap = max_bytes.min(raw.len());
    let mut out_buf = vec![0u8; cap];
    let mut out_len = [0usize; 1];
    let ok = unsafe {
        ffi::aq_bridge_store_run_incident_prompt_sanitize_label(
            raw.as_ptr(),
            raw.len(),
            max_bytes,
            out_buf.as_mut_ptr(),
            out_buf.len(),
            out_len.as_mut_ptr(),
            out_len.len(),
        )
    };
    if !ok {
        return None;
    }
    out_buf.truncate(out_len[0]);
    String::from_utf8(out_buf).ok()
}

pub fn store_run_incident_context_flags(
    has_agent_name: bool,
    has_ticket_number: bool,
    has_team_run_id: bool,
) -> u8 {
    unsafe {
        ffi::aq_bridge_store_run_incident_context_flags(
            has_agent_name,
            has_ticket_number,
            has_team_run_id,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn store_team_step_mail_is_superseded(
    letter_status_tag: u8,
    letter_created_ms: u64,
    letter_seq: u64,
    letter_recipient_eq_replier: bool,
    has_newer_reply_from_recipient: bool,
    newer_reply_created_ms: u64,
    newer_reply_seq: u64,
    newer_reply_heard: bool,
) -> bool {
    unsafe {
        ffi::aq_bridge_store_team_step_mail_is_superseded(
            letter_status_tag,
            letter_created_ms,
            letter_seq,
            letter_recipient_eq_replier,
            has_newer_reply_from_recipient,
            newer_reply_created_ms,
            newer_reply_seq,
            newer_reply_heard,
        )
    }
}

pub fn store_team_step_mail_first_blocker(
    letter_statuses: &[u8],
    letter_coming: &[u8],
    letter_superseded: &[u8],
) -> (u8, usize) {
    let mut out_index = [0usize; 1];
    let status = unsafe {
        ffi::aq_bridge_store_team_step_mail_first_blocker(
            letter_statuses.as_ptr(),
            letter_statuses.len(),
            letter_coming.as_ptr(),
            letter_coming.len(),
            letter_superseded.as_ptr(),
            letter_superseded.len(),
            out_index.as_mut_ptr(),
            out_index.len(),
        )
    };
    (status, out_index[0])
}

pub fn store_team_step_mail_blocker_count(
    letter_statuses: &[u8],
    letter_coming: &[u8],
    letter_superseded: &[u8],
) -> (u8, [usize; 2]) {
    let mut out_summary = [0usize; 2];
    let status = unsafe {
        ffi::aq_bridge_store_team_step_mail_blocker_count(
            letter_statuses.as_ptr(),
            letter_statuses.len(),
            letter_coming.as_ptr(),
            letter_coming.len(),
            letter_superseded.as_ptr(),
            letter_superseded.len(),
            out_summary.as_mut_ptr(),
            out_summary.len(),
        )
    };
    (status, out_summary)
}

pub fn store_ephemeral_close_batch_limit(
    pending_candidates: usize,
    requested_limit: usize,
) -> usize {
    unsafe {
        ffi::aq_bridge_store_ephemeral_close_batch_limit(pending_candidates, requested_limit)
    }
}

pub fn store_ephemeral_close_pass_budget_ms(requested_budget_ms: u64) -> u64 {
    unsafe { ffi::aq_bridge_store_ephemeral_close_pass_budget_ms(requested_budget_ms) }
}

pub fn engine_trigger_tick_should_yield_store(
    processed_in_batch: usize,
    batch_limit: usize,
    elapsed_ms: u64,
    lock_budget_ms: u64,
) -> bool {
    unsafe {
        ffi::aq_bridge_engine_trigger_tick_should_yield_store(
            processed_in_batch,
            batch_limit,
            elapsed_ms,
            lock_budget_ms,
        )
    }
}

pub fn engine_trigger_tick_next_pass_needed(
    fetched_count: usize,
    batch_limit: usize,
    total_passes: usize,
    max_passes_per_tick: usize,
) -> bool {
    unsafe {
        ffi::aq_bridge_engine_trigger_tick_next_pass_needed(
            fetched_count,
            batch_limit,
            total_passes,
            max_passes_per_tick,
        )
    }
}
