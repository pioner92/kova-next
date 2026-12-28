# AgentsQuarters Vertical-Slice Pilot Report (`aq_pilot`)

**Date:** 2026-12-28  
**Hardware:** Apple M3 Max (ARM64 NEON, 128-byte cache line, 10P + 4E cores)  
**Toolchain:** Kova `0.3.1` + `kprove` (Z3 SMT) + `libs/sqlite` (native C SQLite3) + `kova_proved` (Stage 4 fork)  
**Source reference (read-only):** `/Users/alex/Documents/AgentsRoomCustom/` (`crates/core`, `crates/store`)

---

## 1. What Real AgentsQuarters Code Was Ported

We mirrored AgentsQuarters's strict bottom-up architectural boundary (`AGENTS.md` §1 & §2):

- **Pure verified core package (`aq_pilot/core/`, zero I/O, zero SQLite):**
  1. `core/src/report_gate.kova` (238 lines) — ported from `crates/core/src/teams/{report_gate,run_types,rights,progress}.rs`:
     - `TeamRunState.is_terminal`, `StepAttemptState.{stands_still, has_ended, may_report, waits_for_an_answer, is_held, waits_for_the_person, may_be_repeated_by_agents}` (rules **S-12**),
     - `StepRights.once_over` (rules **P-9 / P-18 / BW-13**: granted browser right decays, denials stay),
     - `is_superseded_by` (v2 durable `(node_id, lane_id, entry_id)` + v1 `(node_id, branch_name)` supersession).
  2. `core/src/authority.kova` (236 lines) — ported from `crates/core/src/authority.rs` (rules **AG-233, AG-245, K-8, LB-150**):
     - `AgentKind`, `AgentAction` (all 13 variants), `AgentCapabilities` (all 9 fields), `capabilities()`, `allows()`, `authorize_action()`, `action_behind_tool()`, `parse_agent_kind()`.
  3. `core/src/run_limits.kova` (165 lines) — ported from `crates/core/src/run_limits.rs` (rules **S-12, S-23, S-24, B-13, S-40**):
     - `PermissionMode.strictest`, `WorkspaceAccessKind.{can_edit, allows_writing_commands}`, `resolve_workspace_access`, `is_forbidden_command_byte`, `validate_command_prefix` (quantified byte-loop proof + termination + S-40 `git -` fence).
  4. `core/src/lifecycle.kova` (374 lines) — ported from `crates/core/src/lifecycle.rs` (rule **EN-51**):
     - `LifecycleState` with 3 struct `//@ invariant`s, `is_at_work`, `has_pending_work`, `is_heard_at_work`, `on_client_connect`, `on_client_disconnect`, `set_background_mode`, `request_stop` (`!StopError`), `set_work_counts`, `set_epics_in_work`, `on_tick` — proved with `mut` + `old()`.
  5. `core/src/send_guard.kova` (156 lines) — ported from `crates/core/src/send_guard.rs` & `teams/types.rs` (**US-75**):
     - `SendLimits` (`TEAM_SEND_LIMITS`, `since`, `evaluate`) + `RunSpend` fixed-point budget tracker (`zero`, `add_turn_units`, `budget_reached`, `shown_cents`).
  6. `core/src/domain.test.kova` (341 lines) — exact tests ported from `domain_authority.rs`, `run_limits.rs`, `lifecycle_protocol.rs`, `report_gate.rs`, and `send_guard.rs`.

- **SQLite3 persistence & CLI package (`aq_pilot/src/`, depends on `aq_core` + `../libs/sqlite`):**
  - `src/store.kova` (381 lines): forward-only schema migration mirroring AgentsQuarters tables (`schema_migrations`, `projects`, `agents`, `executions`, `team_runs`, `team_step_attempts` with `idx_team_attempts_entry`, `agent_wakes`, `team_messages`, `journal_events`), `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, immediate transactions, RAII cleanup.
  - `src/store_teams.kova` (330 lines): atomic `report_team_step` (calls Z3-proved `may_report` + `is_superseded_by` + `agent_wakes` + live `executions` check, rolls back cleanly on S-12 violation) & `retry_team_step` (calls Z3-proved `may_be_repeated_by_agents` and creates superseding `attempt_no + 1`).
  - `src/store_guards.kova` (195 lines): `authorize_agent_tool`, `send_team_message` (circular-chat guard), `check_run_budget` (US-75 once-only warning), `journal_count`.
  - `src/store.test.kova` (269 lines): full SQLite integration tests (S-12 spoofing/queued/supersession attacks, atomic rollback, FK constraint enforcement, WAL reopen persistence, retry guard, anti-loop chat blocking, US-75 once-only warning).
  - `src/main.kova` (109 lines): vertical-slice runner & microbenchmark.

Every single `.kova` file in `aq_pilot` is under the 450-line AgentsQuarters limit (max: `381` lines).

---

## 2. Verification & Security Gate Results

| Check | Result | Details |
|---|---|---|
| `kprove --audit-callers` (`aq_core`, 5 files) | **PASS (43 / 43 PROVED)** | 449 VCs checked, 0 REFUTED, 0 UNKNOWN, 0 UNSUPPORTED |
| `kprove --emit-proof-cert=aq_pilot.kproof` | **PASS (31 / 43 certified)** | Correctly emitted only caller-sound zero-obligation functions; withheld 12 public functions with struct invariants / `requires` (`AUDIT [pub-boundary-requires]`) |
| `kprove diff` on weakened S-12 `may_report` | **CAUGHT (exit 5)** | `CONTRACT_REGRESSION: weakened-ensures` with exact counterexample (`state=Running, superseded=true, result=true`) |
| `kprove/run_diff_test.sh` (all 5 core files) | **PASS (5 / 5 modules)** | 15 auto-generated property tests agreed across SMT + `--sanitize` + `--release` |
| `kova test` (`default`, `--sanitize`, `--release`) | **PASS (10 / 10 tests)** | 6/6 `aq_core` + 4/4 `aq_pilot` SQLite tests clean under ASan/LSan/UBSan across Kova + C SQLite3 |
| `kova_proved build --release` (`KOVA_PROVED_LOG=1`) | **PASS (31 / 31 verified)** | Verified all 31 SHA-256 certs across `aq_pilot -> aq_core` package boundary |
| 1-byte tamper test on `core/src/run_limits.kova` | **CAUGHT** | Logged `STALE cert (SHA-256 mismatch)` for all 6 functions in `run_limits.kova` and retained runtime checks |

---

## 3. Measured Performance & Developer Ergonomics (Apple M3 Max)

| Metric | Measured Value | Notes |
|---|---|---|
| `aq_core` edit + `kova test` (5 modules, 6 test suites) | **15.0 ± 1.0 ms** (21.3 MiB) | Real semantic edit in `report_gate.kova`, zero C link overhead |
| `aq_pilot` edit + `kova test` (`store.kova` + SQLite3 + WAL disk test) | **469.8 ms** (min 406.5 ms, 53.3 MiB) | Includes compiling store + running full SQLite/WAL integration tests |
| `aq_pilot` edit + `kova_proved build --release` | **179.6 ± 3.1 ms** (71.5 MiB) | Full release link with SQLite3 + live SHA-256 cert verification |
| `kprove --no-cache` (all 5 core files, 43 fns / 449 VCs) | **4.22 ± 0.24 s** (34.0 MiB) | Cold Z3 verification across all 5 policies |
| `kprove` warm (shared SQLite proof cache) | **46 ± 7 ms** (33.5 MiB) | **91.7× faster** (`-98.9%`) on repeated / multi-agent checks |
| Release binary size (`kova-out/release/aq_pilot`) | **219 KB** | Complete native ARM64 binary linking system `libsqlite3` |
| Total `aq_pilot/` directory size (code + `kova-out/`) | **356 KB** | Shared Kova compiler cache keeps per-worktree overhead sub-MB (`AgentsRoomCustom/target` is `15 GB` for comparison on the full Rust workspace) |
| Pure policy throughput (`may_report` + `authorize_action` + `validate_command_prefix`) | **600,000 checks in 3.86–4.04 ms** | ~6.5 ns/check on dynamic runtime slice inputs |
| Full ACID SQLite3 `report_team_step` throughput (in-memory) | **1,000 reports in ~147–155 ms** | ~6,500 full multi-table transactions/sec (incl. supersession scan + wake check + journal insert) |

### Positive ARM64 Codegen Surprise
Disassembling `_aq_pilot::run_pure_benchmark` (`objdump -d`) on dynamic runtime slices revealed that **stock Kova `--release` already**:
1. Eliminated all slice bounds and `i += 1` overflow traps inside `validate_command_prefix` (`if n == 0 || n > 120`, `for i < n`);
2. Synthesized a **256-byte lookup table** (`ldrb w8, [x11, x12]`) replacing all 15 byte comparisons in `is_forbidden_command_byte`.

Consequently, stock `kova` and `kova_proved` produced identical ARM64 code on these pure branchy policy functions. Proof-gated check elision (`kova_proved`) yields its speed gains on **numeric/SIMD/non-trivial-index hot loops** (Stage 4: `-17.5%` to `-55.1%`), whereas on AgentsQuarters domain policies `kprove`'s value is **mathematical soundness** (eliminating security/state-machine regressions at compile/verify time).

---

## 4. Pilot Friction & Gap Closure Log

Porting real AgentsQuarters modules exposed concrete P0/P1 gaps — **all three P0 gaps and both high-impact P1 gaps were subsequently implemented in `kprove` and verified directly on workaround-free `aq_pilot` + 116-file corpus (`0` false proofs)**:

### Closed in `kprove` (Verified on `aq_pilot` + 116/116 Corpus)
1. **CLOSED (P0) — Cross-package `kprove` loader (`kova.toml` `[deps]` + per-package `c.h`):**
   `kprove/src/compiler.kova` now discovers the enclosing `kova.toml`, loads sibling `src/*.kova` files + `[deps]` via `kova_compiler::package` (`local_files` + `add_dependencies`) and per-package C headers via `kova_compiler::read_headers`, and binds `//@` contracts across all loaded package files.
   - `kprove --audit-callers src/store_guards.kova` now **proves** `can_send_team_msg_now` across the `aq_pilot -> aq_core` package boundary (7 VCs, using `aq_core`'s `SendLimits` invariant and `evaluate` ensures) AND flags `AUDIT [unverified-caller]` where unverified SQLite store code calls contracted `aq_core` methods.
   - `kprove --audit-callers ../libs/sqlite/src/sqlite.kova` passes **31/31 PROVED** in full package mode.
2. **CLOSED (P0) — Boundary-checked struct `//@ invariant`s:**
   `kprove` now defers struct invariant verification from individual field writes (`sm.field = val`) to observability boundaries (`StructLit`/`ZeroRecord`, outgoing value & `mut` call arguments, `return` values including `?Struct`/`Struct!E`, `try` error exits, and `mut` function exits).
   - `core/src/lifecycle.kova` deleted all five 12-field `sm.* = LifecycleState{ ... }` workarounds in favor of idiomatic coupled mutations (`sm.phase = EnginePhase.GraceShutdown; sm.grace_deadline_ms = deadline;`), shrinking from 374 → 309 lines while still catching leaked broken invariants (`corpus/stage2/bad/p0_boundary_invariant_leak_call.kova`, `struct_bad_invariant_mutate.kova`).
3. **CLOSED (P0) — Optional fields `?T` inside structs & data-carrying `enum`s:**
   - `ScalarVal` now encodes `?Int`, `?Bool`, `?String`, and `?UnitEnum` inside struct fields: `StepRights` uses exact Rust `browser: ?bool` (deleted `BrowserRight` workaround), and `LifecycleState` uses exact Rust `grace_deadline_ms: ?u64` (deleted synthetic `has_grace_deadline: bool`).
   - `Sval.Enum` / `Cval.Enum` now encode tagged enum payload fields (`ExprKind.Variant` with fields, `ExprKind.Field` with `k.arm != null`, payload access in `//@ ensures`, structural enum equality, branch merging): `core/src/run_limits.kova` uses exact AgentsQuarters `WorkspaceAccess.Limited { allow_edits: bool }` (deleted flattened `WorkspaceAccessKind`).
4. **CLOSED (P1) — Top-level `const` bindings in `//@` contracts:**
   `UNITS_PER_CENT` (`send_guard.kova`) and `MAX_COMMAND_BYTES` (`run_limits.kova`) now resolve natively inside `//@ ensures` (from `checked::Module` `image.constants` + source-level `const` declarations).
5. **CLOSED (P1) — Struct / optional / static-method support in `kprove --emit-tests`:**
   Differential property test generation across the 5 `aq_core` modules increased from **15 → 32 property tests** (`report_gate` 10, `authority` 5, `run_limits` 4, `lifecycle` 7, `send_guard` 6 — previously 0), all **100% PASS** across SMT + `--sanitize` + `--release`.

### Remaining Gaps (P1/P2, Scoped for Future Work)
- **P1 — Pure helper predicates in `//@` contracts & automatic frame clauses:** Calling pure user predicates (`result.can_edit()`, `is_forbidden_command_byte(cmd[i])`) directly inside `//@ ensures` and inferring unmodified struct fields on `mut` helpers are not yet implemented.
- **P2 — Full `crates/engine` runtime ecosystem (beyond `core` + `store`):**
  - No `u128` in Kova/`kprove` (`RunSpend` US-75 uses billionths of a dollar in `u64`, exact up to `~$18.4B`).
  - No `serde`/JSON derive (real AgentsQuarters stores JSON columns and speaks JSON over HTTP/SSE/MCP — needs a Kova JSON library or `kbind` wrapper over `yyjson`/`simdjson`).
  - No async HTTP/SSE server + Unix domain socket + subprocess supervisor runtime comparable to Tokio/Axum yet (`crates/engine`).

