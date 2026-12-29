# Kova Verified Systems Stack (`lang`)

A fast, formally verified, Apple Silicon M3 Max-tuned systems engineering stack combining the **Kova `0.3.1`** compiler with SMT contract verification (`kprove`), proof-gated check elision (`kova_proved`), C++/Rust FFI bridges (`kbind`, `rust_bridge`), conservative Test Impact Analysis (`kova-tia.py`), cached Quint protocol checking (`quint-cached.sh`), and ARM64 microarchitecture profiling (`m3_prof`), all unified behind a single developer & agent gate (`scripts/lang-gate.sh`).

---

## Architecture Overview

```text
                        scripts/lang-gate.sh
           (--fast Tier 0  |  --pr Tier 1  |  --deep Tier 2)
                                  │
    ┌─────────────────────────────┼──────────────────────────────┐
    ▼                             ▼                              ▼
Daily Loop (0 ms SMT)      Formal Verification            Hardware & Bridges
• kova 0.3.1 test/build    • kprove (Z3 5.5 + cvc5 1.5)   • kova_proved (Stage 4 fork)
• scripts/kova-tia.py        --package, --affected,         per-fn check elision + M3 Max
  (conservative TIA)         --solver=both, --audit-callers NEON mla & base-offset folding
                           • kprove-cert-v4 SHA-256 certs • tools/m3_prof/m3_prof.py
                           • scripts/quint-cached.sh        ARM64 disasm & zero-alloc audit
                             (Tier 2 protocol invariants) • rust_bridge/ (C-ABI -> Cargo)
                                                          • kbind/kbind.py (C++ -> Kova)
```

- **Tier 0 (`--fast`)** keeps the inner edit-test loop at **0 ms SMT overhead** by default (`kova-tia.py --run` or `kova test`), with opt-in `--with-proof` for warm incremental `kprove --affected`.
- **Tier 1 (`--pr`)** runs ASan/UBSan sanitized tests, `kprove --package --audit-callers`, and cached Quint manifest checks (`specs/quint-manifest.tsv`) with `--fail-at-end` enabled by default.
- **Tier 2 (`--deep`)** runs sanitized + release tests, dual-solver `kprove --solver=both --emit-proof-cert`, proof-gated `kova_proved build --release` (for packages with `fn main` or `export c`), optional `m3_prof.py audit` zero-allocation verification on the built Mach-O binary/dylib, and Quint manifest verification (`--fail-at-end` default ON).
- **Opt-in Assurance Tier (`--assurance`, `--evidence-out=<path>`)** runs the five independent Assurance Layer pillars as six separately reported checks, fail-at-end and validates a canonical `kova-evidence-v1` report (`scripts/evidence_v1.py`): numeric differential oracle (`kprove/assurance_numeric_oracle.py`), ABI v18 manifest validator (`scripts/check-abi-manifest.py` against `specs/abi-manifest.json`), 10-class warm-vs-cold toolchain matrix (`kova_fork/test_warm_cold_matrix.sh`), separate Quint model check and bounded model-trace/live SQLite WAL replay (`specs/aq_engine_queue.qnt`, `aq_engine_slice/test_quint_replay.py`), and 4,000-transition multi-domain GPU/slot-arena property oracle (`libs/gpu_tokens/test_domain_property.py`), all documented in `specs/assurance-coverage-matrix.json` with no default Assurance execution on `--fast`. Release binary parity and performance are measured separately; full-matrix zero regression is not presumed.

---

## Repository Map

| Path | Description |
|---|---|
| [scripts/lang-gate.sh](scripts/lang-gate.sh) | Unified Tier 0 / Tier 1 / Tier 2 / `--assurance` developer & agent verification CLI with `--fail-at-end` and opt-in `--evidence-out` ([test_lang_gate.sh](scripts/test_lang_gate.sh)) |
| [scripts/evidence_v1.py](scripts/evidence_v1.py) | Fail-closed `kova-evidence-v1` schema emitter & validator rejecting forged summaries, dirty trees without `--allow-dirty`, zero-case passes, and missing SHA-256 digests ([test_evidence_v1.py](scripts/test_evidence_v1.py)) |
| [scripts/check-abi-manifest.py](scripts/check-abi-manifest.py) | Cross-language ABI v18 validator checking `specs/abi-manifest.json` (`58` variants + `4` sentinels, `448/448` FFI exports, `decimal_canon` floor, optional `--aq-root`) in `~70 ms` ([test_check_abi_manifest.py](scripts/test_check_abi_manifest.py)) |
| [scripts/kova-tia.py](scripts/kova-tia.py) | Conservative Test Impact Analysis (TIA) for Kova packages ([test_kova_tia.sh](scripts/test_kova_tia.sh)) |
| [scripts/quint-cached.sh](scripts/quint-cached.sh) | Content-addressed Quint model-checking runner with manifest enforcement ([test_quint_cached.sh](scripts/test_quint_cached.sh)) |
| [kprove/](kprove/) | Formal SMT verifier (`Z3` + `cvc5`, `direct-vir-v10` / `kprove-fn-v9`), VIR dumper, payload `enum`s (incl. scalar struct payloads & `VariantField` mutation), `[N]T` struct arrays, `for x in xs`, `//@ decreases` recursion (incl. LHS subscript traversal), parametric/monomorphized generics (`KovaOpaque`), unified 4-state IEEE-754 `f32`/`f64` (exact `MAX`/RN-even overflow boundaries & division) & float-array verification, linear `must_consume` (incl. loop `break`/`continue`), caller/FFI auditor, mutation testing, property-test generator, and `kprove-cert-v4` emitter (exact `prover_semantics` binding; regenerate old certs) |
| [kova_fork/](kova_fork/) | Reproducible Kova `0.3.1` fork (`kova_proved`) adding per-function SHA-256 proof-gated check elision, Apple M3 Max ARM64 NEON optimizations, zero-copy `mmap` runtime asset loading (`-33%` RSS / `-52%` dirty footprint), fail-closed content-addressed no-op release fast-path (`kova-noop-rel-v3`: `7.0–21.0 ms` / `5.7–6.9 MiB` RSS), static `.a` dead-strip (`150,312 B`) / `.dylib` export lists, and macOS Objective-C `.m` (`-fobjc-arc`) + `[c] frameworks` + streaming archive scanner (no 128 MiB cap, zero-alloc borrowed section names, Full/ThinLTO bitcode via `libLTO`, `@response_file`, native `-ObjC`/`-all_load`/`-force_load` coordination, cache-backed `dsymutil`/`dwarfdump` debug provenance, zero global `-Wl,-ObjC` fallback) |
| [kbind/](kbind/) | `kbind.py`: C++/Objective-C -> C ABI -> Kova safe wrapper generator (`--objc-src`, `--objc-categories`, `--framework`, SHA-256 build caching with effective `MACOSX_DEPLOYMENT_TARGET` & Apple SDK sealing, `.d` header tracking, and `--sanitize` / `--strict` modes) |
| [rust_bridge/](rust_bridge/) | Zero-copy C-ABI static/dynamic library (`kova_ffi`) + Cargo crate (`rust_crate` / `aq_kova_bridge`) with transitive Kova dep & `PATH` watching ([test_b3_watch.sh](rust_bridge/test_b3_watch.sh)) |
| [aq_pilot/](aq_pilot/) | AgentsQuarters vertical-slice pilot: Z3+cvc5-proved pure domain core ([aq_pilot/core/](aq_pilot/core/)) + SQLite3 WAL + `yyjson` + loopback HTTP/1.1 ([PILOT-REPORT.md](aq_pilot/PILOT-REPORT.md)) |
| [aq_cli/](aq_cli/) | Standalone native Kova `aq_cli` binary (`status`, `stop`, `pair`, `ext`, `remote` over `0600 control.sock` + `engine.lock` + `libs/yyjson` with LF-canonical JSON framing & escaped JSON key decoding; `42` SMT-proved + `37` static_only / `726` VCs / `audit=0`, `450.5 KiB` vs Rust `1.74 MiB`, `10.6 ms` warm no-op, `25/25` live `AF_UNIX` integration tests) |
| [aq_engine_slice/](aq_engine_slice/) | Standalone native Kova `aq_engine` daemon slice v4 (direct zero-FFI `aq_core` reuse + `0600 control.sock` + `engine.lock` + SQLite WAL w/ linear `TxToken` & transactional `v3->v4` + legacy-hold migrations, unified `source_id` dedup, explicit crash-`paused` state w/ atomic `queue_paused` & authorized `POST /queue/resume`, non-starving bounded queue retry w/ `PendingPreExecCompensate` & strict `seq`-ordered SSE, durable start-intent & pre-retire terminal persistence, paginated catch-up SSE replay, streaming UTF-8 decoder, `CLOCK_MONOTONIC` runtime deadlines w/ wire epoch translation, and streaming CLI provider NDJSON runner w/ `RunSpend` budget `-pgid` cutoff & `unknown_outcome` crash recovery; `156` SMT-proved + `263` static_only / `3,223` VCs / `194` certs, `1,126.2 KiB` binary, `5.44 MiB` live RSS, `16.6 ms` warm no-op / `574.5 ms` real 1-file edit rebuild, `0.139 ms` `/v1/status` during active NDJSON streaming, `12,533 req/s` 8-thread stress, `73/73` live tests PASS on both proved release & `--sanitize`) |
| [libs/](libs/) | Verified reusable libraries (`libs/civil_time`, `libs/json_guard` w/ `(272, +-10256)` backward-compat idempotent decimal canon, `libs/text_scan` w/ exact Unicode 17.0 `is_alphanumeric`, `libs/http_wire`, `libs/path_guard`, `libs/dag_guard` w/ full canonical CSR & `col_idx` bounds checks, `libs/frame_arena`, `libs/slot_arena` w/ `domain_id` `OwnerIdAllocator` & reset `epoch`, `libs/gpu_tokens` w/ `domain_id` `RingIdAllocator`, busy-ring `RingBusy` reset guard, `(domain_id, ring_id, epoch, gen)` & ownership-returning `?CommandBufferToken` abort — `243/243` Z3+cvc5 proved) + safe native C wrappers (`libs/sqlite` with linear `TxToken`, `libs/yyjson` MIT `0.13.0`) |
| [examples/metal_ui_slice/](examples/metal_ui_slice/) | Native macOS Metal + AppKit UI vertical slice (`226.4 KiB` binary, `20.65 MiB` RSS, `7.9 ms` warm no-op, `p95=0.401 ms` = `4.8%` of 120 Hz on M3 Max, `44` SMT-proved + `64` certs, captured `(domain_id, owner_id)` handles, wide `i64` large-origin viewport projection, `60/60x2` tile + `15/15x2` gap + alpha + nonzero-origin GPU verification PASS, `3/3` ASan/UBSan/ARC PASS) |
| [tools/m3_prof/](tools/m3_prof/) | Apple Silicon M3 Max profiler (`m3_prof.py`): `sysctl` topology, `otool -tV` inner-loop profiler, zero-alloc binary audit, and hardware benchmarks |
| [specs/](specs/) | Tier 2 Quint protocol specs (`aq_report_gate.qnt`, `aq_engine_queue.qnt`), gate manifest ([quint-manifest.tsv](specs/quint-manifest.tsv)), canonical ABI v18 manifest ([abi-manifest.json](specs/abi-manifest.json)), and 7-class/81-finding R1–R8 Assurance coverage matrix ([assurance-coverage-matrix.json](specs/assurance-coverage-matrix.json)) |
| [corpus/](corpus/) | Positive & negative `kprove` verification test corpus (Stages 1–4) |
| [bench/](bench/) | Benchmarks & CI gates: [worktree_scale.sh](bench/worktree_scale.sh), [aq_hybrid_pilot.sh](bench/aq_hybrid_pilot.sh), [stage6_vir_ab.py](bench/stage6_vir_ab.py), [stage6_vir_full_gate.py](bench/stage6_vir_full_gate.py), and reports under [bench/results/](bench/results/) |
| [docs/](docs/) | Contract reference ([contracts.md](docs/contracts.md)) and trust/TCB model ([trust.md](docs/trust.md)) |

---

## Quickstart Commands

### 1. Unified Gate (`scripts/lang-gate.sh`)

```bash
# Tier 0: Daily inner loop (0 ms SMT overhead)
./scripts/lang-gate.sh --fast --package aq_pilot/core
./scripts/lang-gate.sh --fast --package aq_pilot/core --changed src/report_gate.kova
./scripts/lang-gate.sh --fast --package aq_pilot/core --changed-from-git HEAD --with-proof

# Tier 1: Pre-commit / PR gate (ASan/UBSan + kprove caller audit + Quint manifest)
./scripts/lang-gate.sh --pr --package aq_pilot/core
./scripts/lang-gate.sh --pr --package aq_pilot/core --json

# Tier 2: Pre-merge certification gate (sanitize + release + Z3/cvc5 cert + kova_proved + m3_prof audit + Quint)
./scripts/lang-gate.sh --deep --package rust_bridge/kova_ffi \
  --audit-fn aq_bridge_dot_u32_simd \
  --audit-fn aq_bridge_may_report

# Opt-in Assurance Layer (five pillars, six checks, fail-closed evidence)
./scripts/lang-gate.sh --assurance --no-cache --evidence-out=/tmp/assurance_evidence.json
# Optional required pinned Rust ABI reference: --aq-root <dir> --aq-rev <full-sha>
# External tool binaries must be explicitly selected; use --assurance-timeout for opt-in check bounds.
# Experimental bounded speed modes (choose one, never nest them):
WARM_COLD_MATRIX_JOBS=3 ./scripts/lang-gate.sh --assurance --no-cache --evidence-out=/tmp/assurance-matrix.json
WARM_COLD_MATRIX_JOBS=1 ./scripts/lang-gate.sh --assurance --assurance-jobs=2 --no-cache --evidence-out=/tmp/assurance-outer.json
# Default remains serial. Use on a sufficiently idle host; matrix timings under
# contention are correctness evidence, not uncontended runtime benchmarks.

# Inspect planned commands without executing
./scripts/lang-gate.sh --deep --package rust_bridge/kova_ffi --dry-run
```

### Native linker compatibility

On macOS, scoped Objective-C archive selection and `--no-cache` use verified content and stable archive observations. An opaque custom `CC` that rejects `-###` may use a verified verbose, early-stop linker-plan probe; the normal native/forwarding path is unchanged. The fallback performs an extra private driver invocation and requires exact requested library order, an identifiable linker plan and expected probe refusal. A wrapper that hides/reorders that plan or has arbitrary external side effects is outside this guarantee: named library resolution fails explicitly rather than guessing. Debug or LTO scoped archives need a writable persistent cache for durable symbolication; a disposable scratch archive is not accepted as debug provenance. Explicit `XDG_CACHE_HOME` is not silently overridden.

### 2. Formal Verifier (`kprove`)

```bash
KPROVE=./kprove/kova-out/release/kprove

# Dual-solver package verification with caller audit, coverage summary, and cache stats
"$KPROVE" --package --solver=both --audit-callers --summary --stats aq_pilot/core

# Inspect Verification IR (VIR) before SMT lowering
"$KPROVE" --dump-vir --package aq_pilot/core

# Specification mutation testing (verify contracts actually kill semantic mutations)
"$KPROVE" --mutate --fn=RunSpend.budget_reached aq_pilot/core/src/send_guard.kova

# Seeded / replayable differential property-test generation
"$KPROVE" --emit-tests=/tmp/gen_props.test.kova --seed=42 aq_pilot/core/src/send_guard.kova
"$KPROVE" --emit-tests=/tmp/gen_props.test.kova --replay=42 aq_pilot/core/src/send_guard.kova

# Emit a tamper-evident SHA-256 proof certificate for kova_proved
"$KPROVE" --package --solver=both --audit-callers --emit-proof-cert=/tmp/bridge.kproof rust_bridge/kova_ffi
KOVA_PROVED_CERT=/tmp/bridge.kproof ./kova_fork/src_work/kova-out/release/kova_proved build --release rust_bridge/kova_ffi
```

### 3. C++ Bridge Generator (`kbind`)

```bash
# Generate and build a Kova safe wrapper + C-ABI bridge from a C++20 header
python3 kbind/kbind.py \
  --header kbind/example/cpp/kv_engine.hpp \
  --cpp-src kbind/example/cpp/kv_engine.cpp \
  --name kv_engine \
  --out-dir /tmp/kv_engine_pkg \
  --build --strict
```

### 4. Apple Silicon M3 Max Profiler (`m3_prof`)

```bash
# Hardware topology (P/E cores, 128B cache line, L1/L2 sizes, ARM64 ISA features)
python3 tools/m3_prof/m3_prof.py topo

# Static ARM64 disassembly & zero-allocation audit on compiled Mach-O artifacts
python3 tools/m3_prof/m3_prof.py audit path/to/libaq_bridge.dylib \
  --fn aq_bridge_dot_u32_simd \
  --fn aq_bridge_may_report

# Inspect inner-loop instructions, fused MLA density, panic guards, and 128B cache-line footprint
python3 tools/m3_prof/m3_prof.py inspect path/to/libaq_bridge.dylib --fn aq_bridge_dot_u32_simd
```

---

## Measured Apple M3 Max Results

Measured on **Apple M3 Max** (10 P-cores + 4 E-cores, 128-byte cache line, 128 KiB L1D / 16 MiB L2 per P-core cluster, macOS ARM64):

| Dimension | Metric | Measured Result | Budget / Reference | Report |
|---|---|---:|---|---|
| **Inner Loop (1 wt)** | Edit -> affected `aq_core` tests P95 | **29.8 ms** | `<= 100 ms` (PASS) | [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md) |
| **Parallel Agents (10 wt)** | 10 divergent `aq_core` edits P95 / agent | **56.3 ms** | `<= 250 ms` (PASS) | [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md) |
| **Incremental Proof** | Warm `kprove` P95 (1 wt) / `--affected` @ 10 wt P95 | **27.3 ms** / **86.3 ms** | `<= 150 ms` / `<= 1000 ms` (PASS) | [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md) |
| **Release Builds** | Cold `kova_ffi` P95 / Warm `aq_pilot` P95 | **129.3 ms** / **444.7 ms** | `<= 200 ms` / `<= 1000 ms` (PASS) | [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md) |
| **Multi-Worktree Disk** | 10 active worktrees (`proof+test` + caches) | **82.2 MiB** (+~5.5 MiB local release bins) | `<= 5120 MiB` (PASS) | [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md) |
| **Runtime vs Rust `-O3`** | 3-workload geomean (`kova_proved` `cert-v4`) | **0.965x** (`dot` `0.939x`, `sum` `0.972x`, `tightloop` `0.985x`) | `<= 1.10x` (PASS) | [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md), [STAGE4-REPORT.md](bench/results/STAGE4-REPORT.md) |
| **ARM64 Inner Loop** | `dot_simd` (`kova_proved` `cert-v4` vs stock) | **17 insts / 68 B (1 L128)**, 4 `mla.4s`, **0 guards** | Down from 88 insts / 31 guards | [M3-MAX-PROFILE-REPORT.md](bench/results/M3-MAX-PROFILE-REPORT.md) |
| **Zero-Alloc Audit** | Static `otool -tV` audit of `//@ no_alloc` hot fns | **14 / 14 PASS** (`0` allocator calls) | `aq_pilot` + `libaq_bridge.dylib` | [M3-MAX-PROFILE-REPORT.md](bench/results/M3-MAX-PROFILE-REPORT.md) |
| **128B Cache Locality** | SoA vs 128B AoS / 128B vs 64B atomic stride | **8.38x–19.82x** / **1.68x–1.80x** | Empirical M3 Max `hw.cachelinesize=128` | [M3-MAX-PROFILE-REPORT.md](bench/results/M3-MAX-PROFILE-REPORT.md) |
| **AQ Production Bridge (ABI v18)** | `aq_kova_bridge` (`431` live `aq-core` + `aq-engine` fns across Batches Kova-1..15 + 6 `libs/*`, canonical typed codecs incl. `NeedsWordTag` & `(272, +-10256)` backward-compat idempotent decimal canon, **`127/239` = `53.1%`** `aq-core` domain files, portable `kova/` vendored in `feat/kova-bridge-pilot`) | **956/956 `aq-core` ON + 910/910 OFF + `aq-store` (`18/18`) + `aq-engine` (`team_checks` `15/15` + `auth`/`middleware`) PASS (`0` divergences)**; **`1,150/1,150` multi-pkg certs** (`0` `.a` bloat via `ld64 -dead_strip` = `150,312 B`, `448/448` `.dylib` exports, `0` hardcoded paths) | `folder_is_named` **0.30x**, `slugify_key` **0.30x**, `http_wire` **0.35x**, `word_search::fold` **0.37x**, `normalize_live_status` **0.41x**, `provider_word` **0.42x**, `is_sensitive_path` **0.49x**, `sounds_secret` **0.49x**, `picture_parser` (PNG+WebP) **0.50x**, `civil_date` **0.53x**, `is_same_name` **0.65x**, `app_map_search` **0.78x**, `utf16_byte_offset` **0.84x**, `git_branch` **0.86x**, `decimal_canon` **0.94x**, `classify_document_mime` **0.99x**, NEON `is_about_model` **0.99x**, `dag_bfs_csr` **1.01x** vs Rust `-O3`; O(N) escaped JSON keys (`0.079 ms` @ 32 KB) | [AQ-HYBRID-PILOT-REPORT.md](bench/results/AQ-HYBRID-PILOT-REPORT.md) |
| **Standalone Native `aq_engine_slice` v4** | Autonomous Kova `aq-engine` daemon (direct zero-FFI `aq_core` reuse + `control.sock` + `engine.lock` + SQLite WAL `v3->v4` causal migration + auth + strict `seq`-ordered & paginated catch-up SSE + MCP + unified `source_id` retryable send queue w/ atomic `paused`/`resume` & `503 compensation_pending` + streaming NDJSON CLI provider runner w/ durable start intent, `RunSpend` cutoff & crash recovery) | **`1,175.8 KiB` binary**, **`5.42 MiB` live RSS**, warm no-op **`19.1–21.0 ms`** (`kova-noop-rel-v3`); `/v1/status` during active NDJSON streaming **`0.194 ms` p50 / `0.277 ms` p95**; 8-thread stress **`14,067 req/s`** (`0` drops/zombies/FD leaks) | `159` SMT-proved + `271` static_only (`3,264` VCs, `audit=0`, `197` certs), `35/35` san/rel + **`27/27` v4 live tests PASS on both proved release & `--sanitize`** + `6/6` Quint replay scenarios (`148` steps) | [aq_engine_slice/](aq_engine_slice/) |
| **Standalone Native `aq_cli`** | Native Kova `aq_cli` (`kova_proved`) vs Rust `aq-cli` (`-O3`) on live `AF_UNIX` | **450.5 KiB vs 1,782.6 KiB (`0.25x` / `3.96x` smaller)**; warm 1-file build **389.5 ms vs 1,262.5 ms (`3.24x` faster)**; live `AF_UNIX` `status` **4.39 ms vs 5.03 ms (`0.87x`)**, `remote status` **4.35 ms vs 5.19 ms (`0.84x`)** | `36/36` Z3+cvc5 proved (`564` VCs, `audit=0`), `9/9` san/rel unit + `23/23` live `AF_UNIX` integration tests PASS, byte-for-byte CLI parity with Rust `aq-cli` | [aq_cli/](aq_cli/) |
| **Direct VIR Engine (Stage 6)** | `kprove` cold-build RSS (15-pair ABBA) & 64-branch `else if` A/B vs `5076129` | **1,298 -> 1,319 MiB (+1.6% med, +0.34% mean)**; 64-br **+0.35% wall / 0.00% SMT B / 3 decls** | Supersedes early single-run `+17.3%` RSS blip; bit-exact Mach-O/`__text` parity (no unintended artifact drift) | [stage6-vir-ab-full.json](bench/results/stage6-vir-ab-full.json), [stage6-vir-elseif-ab.json](bench/results/stage6-vir-elseif-ab.json) |

---

## Documentation & Reports

- [docs/contracts.md](docs/contracts.md) — `//@` contract syntax, invariants, frame clauses, `no_alloc`, and solver semantics
- [docs/trust.md](docs/trust.md) — Trusted Computing Base (TCB), proof certificate verification (`kprove-cert-v4`), and soundness boundaries
- [aq_pilot/PILOT-REPORT.md](aq_pilot/PILOT-REPORT.md) — AgentsQuarters vertical-slice port (`aq_pilot/core`, SQLite WAL, `yyjson`, HTTP/1.1)
- [bench/results/STAGE4-REPORT.md](bench/results/STAGE4-REPORT.md) — Proof-gated check elision & Apple M3 Max NEON backend ensemble
- [bench/results/WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md) — Parallel git worktree scaling (1–10 agents) & performance budget gate
- [bench/results/M3-MAX-PROFILE-REPORT.md](bench/results/M3-MAX-PROFILE-REPORT.md) — M3 Max hardware topology, ARM64 disassembly, cache hierarchy, and allocation audit
- [bench/results/AQ-HYBRID-PILOT-REPORT.md](bench/results/AQ-HYBRID-PILOT-REPORT.md) — Isolated AgentsQuarters hybrid Rust + Kova differential oracle & workflow latency study
- [bench/stage6_vir_ab.py](bench/stage6_vir_ab.py) & [bench/stage6_vir_full_gate.py](bench/stage6_vir_full_gate.py) — Reproducible Stage 6 Direct VIR A/B harnesses and raw JSON outputs ([stage6-vir-ab-full.json](bench/results/stage6-vir-ab-full.json), [stage6-vir-elseif-ab.json](bench/results/stage6-vir-elseif-ab.json))
