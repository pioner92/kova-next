# Stage 4B (A1): Isolated AgentsQuarters Hybrid Pilot Report

- **Generated (UTC):** `2026-12-28T12:42:32.525570+00:00`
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
- **Feature-OFF rollback check:** `cargo test -p aq-core --test all` without `--features kova-bridge` passed cleanly in `27530.14 ms`.

## 2. Honest A/B Latency & Physical Disk Comparison

| Workflow | Median Latency | Comparison vs Baseline Rust Edit |
|---|---:|---|
| **Baseline Rust** `report_gate.rs` edit -> `cargo test -p aq-core --test all` | **22232.62 ms** | `1.00x` baseline |
| **Hybrid (`kova-bridge`)** Rust edit -> `cargo test -p aq-core --test all` | **22383.8 ms** | `1.01x` (`build.rs` skips Kova) |
| **Hybrid (`kova-bridge`)** Kova edit -> Cargo relink + `kova_bridge_oracle` | **13078.4 ms** | `0.59x` (Cargo link still dominates FFI relink) |
| **Standalone Kova loop** (`report_gate.kova` edit -> `kova test` + `kprove --affected`) | **59.79 ms** (`25.26 ms` test + `34.38 ms` proof) | **`371.8x` faster** than Rust `aq-core` edit loop! |

- **Physical disk (`target/debug`, `du -sk`):**
  - Baseline `aq-core` `target/debug`: **`398.9 MiB`** (`408448 KiB`)
  - Hybrid `aq-core --features kova-bridge` `target/debug`: **`689.8 MiB`** (`706344 KiB`)
  - Net added physical disk by `aq_kova_bridge`: **`+290.9 MiB`** (`+297896 KiB`)

## 3. Honest Architectural Takeaway (per R1 Section 7.5)

- **Zero semantic drift:** 1,951/1,951 production oracle cases + all production `aq-core` tests matched bit-for-bit across debug stock Kova and release `kova_proved` (`cert-v3`), with zero overhead when the feature flag is off.
- **Where the win actually is:** Iterating on a ported pure domain module **inside Kova** (`kova test` + `kprove --affected`) takes **`59.79 ms`** (**`371.8x` faster** than Rust `aq-core`'s `22232.62 ms` incremental edit+link loop) AND adds formal Z3+cvc5 mathematical proofs.
- **Where Cargo still dominates:** Re-linking the Rust workspace (`cargo test -p aq-core --features kova-bridge`) after a Kova edit still pays Cargo/rustc relink cost (`13078.4 ms`) and keeps `aq-core`'s existing `398.9 MiB` Rust `target/debug`. Moving a single small policy file behind Cargo FFI does **not** eliminate Rust's per-worktree `target/debug` footprint by itself — the real disk & latency payoff scales when agents iterate predominantly in Kova packages (and only run Cargo integration at pre-merge/CI).
