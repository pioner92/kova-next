# Kova Next

**A lightweight native systems language stack with an optional, progressively stricter verification workflow.**

Kova Next builds on [Kova 0.3.1](https://github.com/kovalang-org/kova/tree/cf2205dfa6ee722a60715d16f8f12e27d02f36a3). The aim is to retain Kova's small native artifacts and short edit/build/test loop, then add formal verification, proof-aware native optimization and practical interop for teams of agents working in parallel Git worktrees.

> **Private experimental preview.** This is an independent project based on Kova, not an official upstream release. The language extensions, verifier and bridges are actively being developed. The benchmarks below are scoped to specified workloads and hardware, not production guarantees.

## Why Kova Next?

Large native projects can create a separate, gigabyte-sized build directory in each agent's worktree. Kova Next explores a different workflow: iterate on small native modules, reuse content-addressed compiler/test/proof caches where correct, and run expensive proof and integration checks when they are needed. It is designed to work alongside existing Rust and C++ projects rather than require an immediate rewrite.

The goal is not to trade correctness for speed. Fast tests, deterministic replay, contracts, a conservative proof boundary and explicit checks on cache invalidation are complementary tools.

## What's included

| Area | Upstream Kova 0.3.1 | Kova Next additions |
|---|---|---|
| Core language & development loop | Native compiler and linker, single-owner memory model, no GC, cached builds/tests, built-in standard library, deterministic `testing::World` | Unified [developer gate](scripts/lang-gate.sh) and conservative [test impact analysis](scripts/kova-tia.py) for change-scoped checks; worktree budget and cache regressions |
| Formal verification | Language safety checks and ordinary/simulated tests | [`kprove`](kprove/): contract verification with Z3/cvc5 (`direct-vir-v10`), pre/postconditions, invariants, frame clauses, payload `enum`s (incl. scalar struct payloads with invariants & `VariantField` mutation), fixed `[N]T` array fields, `for x in xs` (`Stmt.Each`), verified recursion (`//@ decreases`), parametric/monomorphized generics (`KovaOpaque`), unified 4-state IEEE-754 `f32`/`f64` verification (exact `MAX`/`MIN` & RN-even overflow boundaries, shared code/contract arithmetic & division, float-array `NaN != NaN` equality, `.is_finite()`, `float -> int` range VCs), linear `//@ must_consume` (incl. loop `break`/`continue` & `match r.error`), call/FFI auditing, incremental proof cache and affected-function checks |
| Verification IR | Native compiler's existing internal representation | Typed executable Verification IR (VIR): control flow and operands, ghost state, lemma use, semantic dump, direct symbolic execution; the Stage 6 implementation removes the former second traversal of the checked statement tree |
| Test confidence | Native test runner and seeded simulation | Property-test generation with seed/replay/shrinking, mutation tests, differential tests, and cached [Quint](https://quint-lang.org/) protocol checks |
| Native optimization | Checks-on native backend and SIMD | [Reproducible `kova_proved` fork](kova_fork/): proof-certificate-gated check elision for supported cases and additional ARM64/M3 Max optimization work; optional hardware [profiling](tools/m3_prof/) |
| Interop | First-class C headers and exported C functions | [C++/ObjC bridge generation](kbind/) (`--objc-src`, `--framework`), Objective-C `.m` (`-fobjc-arc`) & Apple `[c] frameworks = [...]` in `kova_proved`, and [Rust bridge](rust_bridge/) building C-ABI libraries through Cargo with incremental input tracking |
| Example applications & libraries | Existing JSON, HTTP, files, SIMD and other standard modules | Verified reusable packages ([`libs/`](libs/): `civil_time`, `json_guard`, `text_scan`, `http_wire`, `path_guard`, `dag_guard`, `frame_arena`, `slot_arena`, `gpu_tokens`, plus `sqlite` and `yyjson` wrappers), native macOS Metal UI vertical slice ([`examples/metal_ui_slice`](examples/metal_ui_slice/)), standalone native [`aq_cli`](aq_cli/) and [`aq_engine_slice`](aq_engine_slice/), [AgentsQuarters pilot](aq_pilot/), and ABI v18 differential integration experiments |

Kova already supplies a fast development loop, ownership semantics, C interop, a substantial standard library and deterministic simulation. Kova Next does **not** claim credit for creating those upstream capabilities. The new tools are built on them. UI/framework development and complete AgentsQuarters migration are future work, not features of this preview.

### Four verification tiers

- **Fast** — affected tests or ordinary Kova tests; does not invoke an SMT solver unless `--with-proof` is requested.
- **PR** — sanitized tests, package proof with caller auditing, and optional Quint manifest checks (`--fail-at-end` default ON).
- **Deep** — sanitized and release tests, dual-solver proof/certificate generation, proof-aware build and optional native audit; protocol checks where configured (`--fail-at-end` default ON).
- **Assurance (`--assurance`)** — opt-in independent Assurance Layer running five pillars as six separately reported checks with fail-closed `kova-evidence-v1` validation ([`scripts/evidence_v1.py`](scripts/evidence_v1.py)). The Assurance steps are not run by default `--fast` or production builds: (1) independent IEEE-754 + `Fraction` + native 3-way numeric differential oracle ([`kprove/assurance_numeric_oracle.py`](kprove/assurance_numeric_oracle.py)), (2) canonical ABI v18 manifest validator ([`specs/abi-manifest.json`](specs/abi-manifest.json), [`scripts/check-abi-manifest.py`](scripts/check-abi-manifest.py)), (3) warm-vs-cold toolchain differential matrix across 10 mutation classes ([`kova_fork/warm_cold_matrix.py`](kova_fork/warm_cold_matrix.py)), (4) Quint queue/SQLite/SSE model execution + separate bounded model-trace and real SQLite WAL replay ([`specs/aq_engine_queue.qnt`](specs/aq_engine_queue.qnt), [`aq_engine_slice/test_quint_replay.py`](aq_engine_slice/test_quint_replay.py)), and (5) multi-domain GPU/slot-arena property oracle + machine-readable coverage matrix ([`libs/gpu_tokens/test_domain_property.py`](libs/gpu_tokens/test_domain_property.py), [`specs/assurance-coverage-matrix.json`](specs/assurance-coverage-matrix.json)).

The ABI pillar reports local scope by default; use `--aq-root <dir> --aq-rev <full-sha>` to require a pinned Rust reference comparison. Selected external binaries are identified, not presumed source-built. Evidence distinguishes configured model budgets, cached receipts and actual replay checks. Coverage maps historical failure classes; it is not proof of exhaustive detection.

See [contracts](docs/contracts.md), [trust boundaries](docs/trust.md) and the [engineering reference](README-STACK.md) for precise support and examples. A proof result has a defined scope; unsupported, unknown and refuted are not successful proof results. FFI and compiler/runtime assumptions remain part of the trusted computing base.

### External verifier assurance

Kova Next's verifier matched **15/15 (100%)** published [SV-COMP 2026](https://sv-comp.sosy-lab.org/2026/benchmarks.php) `no-overflow` verdicts (5 safe proved, 10 unsafe refuted; zero false proofs) in the complete `c/signedintegeroverflow-regression` directory at tag `svcomp26`. The independently replayed experiment compares original C and actual native Kova execution against dual-solver proof verdicts under an explicit Clang ARM64 LP64 profile, including one terminal signed narrowing. See the [reproducible runner, pinned corpus and scope](scripts/svcomp-assurance/README.md) for tool identities and commands. This is scoped external-corpus parity, not a full SV-COMP result, certification or a universal soundness proof.

## Measured results

All results below are **local measurements on Apple M3 Max, macOS ARM64**, not promised latencies. Benchmark data has its own date, revision and workload. The standalone edit/test/verification loop is intentionally distinguished from full Rust integration and whole-application builds.

### Rust vs Kova Next development workflow — fresh matched benchmark

A bounded fresh run on **Dec 28, 2026** used the current Kova Next `kova_proved` fork (Kova 0.3.1 `cf2205dfa6ee`, source patch at `adb8a59`) and Rust/Cargo 1.97.1, on equivalent generated 20-module applications with 100 unit tests. The existing fork binary's version and SHA-256 were recorded; its compiler source matched the committed patch reapplied to the pinned upstream tree. No proof certificate or SMT step was enabled. This measures the native developer loop, not the additional cost of formal verification.

**Single-worktree results** (means of 3 runs, wall time and measured peak RSS of each invocation; concurrent machine activity, not a controlled performance SLA):

| Workflow | Kova Next time | Rust time | Kova Next peak RSS | Rust peak RSS |
|---|---:|---:|---:|---:|
| Cold release build | **57.0 ms** | 660.1 ms | **54.7 MiB** | 155.6 MiB |
| Fresh edit + incremental release build | **57.7 ms** | 257.1 ms | **55.1 MiB** | 130.7 MiB |
| Fresh edit + all 100 tests | **28.9 ms** | 632.9 ms | **56.8 MiB** | 138.5 MiB |
| Fresh edit + selected module's 5 tests | **29.4 ms** | 656.5 ms | **55.3 MiB** | 138.6 MiB |
| No-op test invocation | **18.5 ms** | 36.5 ms | 47.9 MiB | **20.9 MiB** |

| Retained output, single worktree | Kova Next | Rust |
|---|---:|---:|
| Stripped release binary | **246.3 KiB** | 398.7 KiB |
| Allocated build/cache output after release phase | **0.28 MiB** | 11.31 MiB |
| Allocated build/cache output after release and complete test suite | **0.28 MiB** | 22.49 MiB |

The cold build uses fresh output, `kova build --release --no-cache` versus `cargo clean` + `cargo build --release` (`CARGO_INCREMENTAL=0` for the cold release only). Warm release edits and developer test iterations explicitly use `CARGO_INCREMENTAL=1` for Rust. Equivalent one-line semantic changes and matching generated release program outputs were verified after cold and warm builds. Each language passed all **100/100 tests** in the independent complete test control. The corrected incremental harness verified 5 fresh tests / 95 cached for an affected project edit, 2 fresh / 3 cached for the selected module, and 0 fresh / 100 cached on Kova's no-op path; Cargo re-runs the requested tests. Therefore these are comparable **developer workflows with each tool's normal cache behavior**, not a comparison of forcing 100 identical test bodies to re-execute on every edit.

In this fixture the cold release build took about 11.6× less wall time, the warm release edit 4.5× less, and the affected all-tests edit 21.9× less. The no-op Rust invocation used less peak RSS than the fork; this is included rather than hidden. The disk values count `du -sk` allocated cache + local `kova-out` versus a dedicated Cargo `target/` retained through the stated phase; they exclude source checkouts and installed toolchains.

[Raw fresh samples, validation, exact compiler SHA and methodology](bench/results/DX-NEXT-RUST-2026-12-28-raw.json). The matched fixture is generated by [`bench/gen_multi.py`](bench/gen_multi.py); the incremental run used [`bench/run.sh --incremental-only`](bench/run.sh) with `BENCH_INC_RUNS=3`, `BENCH_INC_WARMUP=1` and `CARGO_INCREMENTAL=1`, with `kova` resolving to the verified fork and isolated temporary caches. Cold and warm release-only tests used the same generator, preformatted the generated Kova sources outside the timer, and measured three repetitions with one warmup. The raw samples record the wall-clock and peak RSS for every invocation.

#### Refreshed v2 run after `kova_proved` zero-copy `mmap` RSS fix (`6742e9f`)

Fixing `std_assets::constant()` to validate the `sha256:` seal via `fs::realpath` (re-enabling zero-copy read-only `mmap` for the symlinked `kova-runtime` while preserving `[release] checks = true`) cut `kova_proved` single-worktree RSS by **35–59%** and eliminated the prior no-op test RSS deficit against Rust ([raw v2 samples, compiler SHA, and methodology](bench/results/DX-NEXT-RUST-2026-12-28-v2-raw.json), 3-run Hyperfine medians + `/usr/bin/time -l` cross-check on Apple M3 Max under concurrent developer load):

| Workflow (v2, 20 modules / 100 tests) | Kova Next v2 time | Rust time | Kova Next v2 peak RSS | Rust peak RSS |
|---|---:|---:|---:|---:|
| Cold release build | **54.0 ms** | 606.0 ms | **35.5 MiB** | 154.2 MiB |
| Fresh edit + incremental release build | **48.1 ms** | 236.3 ms | **35.6 MiB** | 130.1 MiB |
| Fresh edit + all 100 tests | **26.6 ms** | 678.0 ms | **28.8 MiB** | 138.6 MiB |
| Fresh edit + selected module's 5 tests | **27.8 ms** | 697.0 ms | **27.1 MiB** | 138.3 MiB |
| No-op test invocation | **14.9 ms** | 41.3 ms | **19.6 MiB** | 20.9 MiB |

In the matching **6 simultaneous disposable Git worktrees** v2 wave (600 tests/wave, `[release]` + `test` per worker): cold wave dropped to **242.3 ms** / **392.8 MiB** peak sum RSS (vs Rust `4,549.6 ms` / `1,137.7 MiB`, `56.8×` less disk), warm divergent-edit wave ran in **121.3 ms** / **195.8 MiB** (vs Rust `3,680.0 ms` / `1,087.6 MiB`, `93.8×` less disk), and warm no-op ran in **93.9 ms** / `194.8 MiB` (vs Rust `166.1 ms` / `51.3 MiB`, where `cargo build --release` skipped relinking). Adding the subsequent fail-closed content-addressed no-op release fast-path (`kova-noop-rel-v1` in [`kova_fork`](kova_fork/)) then cut single-worktree warm no-op `build --release` to **7.0–7.9 ms / 5.67 MiB RSS** (`3.7×` below Cargo's `20.9 MiB`) and the 6-worktree warm no-op wave (`build --release` + `test`) to **34.6 ms wall / 0.130 s CPU** (`4.8×` faster and `3.1×` less CPU than Rust; 6-way build-only peak sum RSS **27.8 MiB**).

### Six simultaneous Git worktrees — fresh release build + tests

The same current Next fork and Rust/Cargo versions were also tested in **six real, disposable Git worktrees**. Both implementations used the same generated 20-module / 100-test fixture in each worktree; each agent received a distinct one-line semantic edit. Every worker performed a normal release build and then the test command. Rust had explicit `CARGO_INCREMENTAL=1` for both release builds and tests, separate target directories, and offline Cargo (the workload has no external dependencies). Kova used a single shared compiler/test cache; no certificates or proofs. The three phases were fresh cold caches/targets, no-change re-run and a second unique per-worker semantic edit.

**One measured wave per language per phase**, six simultaneous workers. All values below are ms:

| Phase | Kova Next total wave (worker median / max) | Rust total wave (worker median / max) | Kova Next worker median build / test | Rust worker median build / test |
|---|---:|---:|---:|---:|
| Cold, six distinct initial edits | **383.3** (380.9 / 382.7) | 5,143.3 (4,348.1 / 5,142.2) | **202.4 / 178.0** | 2,087.1 / 2,260.3 |
| Warm no-change | **95.5** (93.5 / 94.8) | 125.8 (122.0 / 124.6) | 65.1 / **27.7** | **58.2** / 62.7 |
| Warm, six new divergent edits | **110.0** (107.0 / 109.2) | 2,910.9 (2,114.5 / 2,909.6) | **64.7 / 41.4** | 445.9 / 1,669.1 |

| Phase | Kova Next aggregate child CPU time | Rust aggregate child CPU time | Kova Next sampled peak sum RSS | Rust sampled peak sum RSS |
|---|---:|---:|---:|---:|
| Cold | **1.278 s** | 17.463 s | **712.4 MiB** | 1,213.2 MiB |
| Warm no-change | 0.469 s | **0.336 s** | 323.6 MiB | **177.7 MiB** |
| Warm divergent edits | **0.543 s** | 6.545 s | **234.7 MiB** | 1,193.0 MiB |

| Allocated build/cache output across six worktrees | Kova Next | Rust |
|---|---:|---:|
| After cold wave (release + tests) | **1.85 MiB** | 107.87 MiB |
| After warm divergent edit wave (release + tests) | **1.85 MiB** | 173.63 MiB |

Kova's retained output consisted of six 252 KiB release-output directories plus a single 384 KiB shared compiler/test cache. Rust used six separate incremental `target/` directories plus a private 56 KiB Cargo home. These are `du -sk` allocated output/cache figures; checkout source, shared Git metadata, installed tools and the setup-only cache are excluded. They are not measurements of the whole AgentsQuarters application.

**Validation:** each of the six Kova and Rust release binaries returned matching values on its corresponding variant. Cold outputs were six distinct values, warm no-change outputs stayed identical to their corresponding cold outputs, and every new divergent edit produced a different value. Cold tests: both executed 600/600. No-change: Kova 0 freshly executed / 600 cached, Rust 600 executed. Edit: Kova 30 freshly executed / 570 cached (exactly 5 fresh per worker), Rust 600 executed. All returned successful exit codes; no production files were modified.

In this one observed shared-host run, Rust took about 13.4× as long for the cold wave and 26.5× as long for the warm divergent-edit wave. Kova's no-change invocation used more sampled RSS and CPU than Rust, and its median no-op build was slightly slower. These numbers include each tool's normal caching behavior rather than forcing identical fresh execution of every test. They are not generalized scaling promises or latency percentiles: with six workers in one wave, the table reports median and max rather than P95.

CPU time is the sum of each worker's measured child CPU seconds for release + test, not the sum of worker wall times. RSS is the **sampled simultaneous sum** from a single `ps -axo pgid=,rss=` snapshot over the six worker process groups (shared pages may be counted in multiple processes), not the sum of each process's individual peak. Sampling aimed at 15 ms; actual intervals varied (the short Kova warm/no-op phases had only 2–3 samples, so their observed peaks are lower-bound estimates). The machine was shared with a simulator and other background work; the six-wave run started after the heavy iOS build finished. Raw worker rows, timing samples, RSS sampling counts/gaps, disk components and scope are saved in the [same fresh benchmark artifact](bench/results/DX-NEXT-RUST-2026-12-28-raw.json). The total sampled benchmark scratch footprint was 225.3 MiB, under a 2 GiB limit.

### Earlier native baseline (historical context)

The earlier [Stage 0 report](bench/results/STAGE0-REPORT.md) (commit [`4375d0b`](https://github.com/pioner92/kova-next/commit/4375d0bac924688efa838db1bee7ce9473680cf4)) used the **upstream stock Kova** compiler, not today's Next fork or Direct VIR. It recorded 58.3 vs 627.6 ms median cold release and a separate eight-worktree synthetic comparison: 0.23 vs 3.92 s for test commands, 0.38 vs 95.98 MiB of build/cache output; adding release builds retained 2.34 vs 103.92 MiB. These historical figures predate the hardened cache-freshness checks and are indicative only, especially test execution counts. The historical shared Cargo target result is excluded because parallel worktrees with distinct edits can invalidate it. See [the archived raw data](bench/results/compile_cold.json), [edit/test samples](bench/results/edit_test.json), [binary sizes](bench/results/binary_sizes.txt) and [disk worktree results](bench/results/worktrees.txt). Do not combine old stock Kova and current fork results as a single measurement.

### Agent worktree & native pilot

From the [worktree report](bench/results/WORKTREE-SCALE-REPORT.md), including five repetitions and divergent pilot edits:

| Workload | Recorded P95 |
|---|---:|
| Edit → affected core tests, 1 worktree | 29.8 ms |
| Edit → affected core tests, 10 parallel worktrees, per agent | 56.3 ms |
| Warm proof, 1 worktree | 27.3 ms |
| Affected proof, 10 parallel worktrees, per agent | 86.3 ms |
| Cold release bridge build (static/dynamic library + header), single tree | 129.3 ms |
| Warm release pilot build after one-line edit, single tree | 444.7 ms |
| Full pilot integration tests, 10 worktrees, per agent | 3,280 ms |

The test/proof worktree scenario reported **82.2 MiB** of peak active disk at 10 worktrees (checkout + shared compiler/proof caches; local release outputs were 0 MiB in that workload). This does **not** measure ten concurrent production release builds or all Rust `target/` directories. Release build figures above were measured separately. See the [raw data](bench/results/worktree-scale-raw.json) for scope and accounting.

The same report compares three small native kernels with Rust `-O3`:

| Kernel | Kova Next proved build | Rust -O3 | Kova/Rust runtime |
|---|---:|---:|---:|
| SIMD dot | 11.23 ms | 11.96 ms | 0.939× |
| SIMD sum | 9.10 ms | 9.36 ms | 0.972× |
| Tight loop | 146.73 ms | 149.03 ms | 0.985× |

Geometric mean: **0.965×** runtime for those three workloads. These are not a full-application comparison. The [ARM64 profiling report](bench/results/M3-MAX-PROFILE-REPORT.md) contains additional instruction-count and locality experiments.

The [hybrid pilot report](bench/results/AQ-HYBRID-PILOT-REPORT.md) records a ~59.8 ms standalone Kova edit/test/affected-proof loop for one policy module and ~13.1 s when a Cargo integration/relink is involved. Its ~22.2 s Rust baseline is the full integration suite with incremental compilation explicitly disabled (`CARGO_INCREMENTAL=0`) and a different workload scope, not a like-for-like developer-loop or incremental compiler benchmark. The current benchmark script separates Cargo incremental developer runs from non-incremental CI runs; updated matching results have not been generated here. Its historical differential results cover pilot cases, not the whole production app. Re-run the oracle against the intended reference and actual checkout before making migration decisions.

### Stage 6: Direct VIR, within Kova Next

This is **not** an upstream Kova versus Kova Next benchmark. It is a maintainer-provided A/B measurement from the pre-Direct-VIR Next revision `5076129` to the Direct-VIR revision `adb8a59`, supplemented by its committed follow-up evidence in [LANG-PLAN.md](LANG-PLAN.md). It evaluates verifier costs, not the runtime speed of programs compiled by upstream Kova.

| Metric | Before | Direct VIR | Change |
|---|---:|---:|---:|
| Cold build of verifier (initial median of 3) | 8,179.7 ms | 7,600.4 ms | −7.1% |
| Cold build of verifier (follow-up, 5 runs) | 7,103.8 ms | 6,642.9 ms | −6.5% |
| Cold Z3 proof, AQ core (45 functions / 654 VCs) | 580.8 ms | 526.6 ms | −9.3% |
| Cold Z3+cvc5, same package | 1,199.4 ms | 1,160.7 ms | −3.2% |
| Warm function-cache proof (median of 5) | 45.5 ms | 41.5 ms | −8.8% |
| JSONL core cold Z3 | 97.4 ms | 99.5 ms | +2.1% |
| Rust bridge cold dual-solver (13 functions / 208 VCs) | 511.8 ms | 506.4 ms | −1.1% |
| Stage 1 corpus (66 files) | 3,834.7 ms | 3,471.2 ms | −9.5% |
| Stage 2 corpus (70 files) | 4,284.9 ms | 3,840.1 ms | −10.4% |
| Dump VIR (median of 5) | 20.1 ms | 17.3 ms | −13.6% |
| Verifier release binary | 24,814.8 KiB | 24,830.5 KiB | +0.06% |
| Peak RSS while cold-building the verifier itself (initial trial) | 1,135.0 MiB | 1,331.8 MiB | +17.3% |
| Peak RSS while cold-building the verifier itself (follow-up, 15 pairs, median) | 1,298 MiB | 1,319 MiB | +1.6% |

The ordinary upstream check/test path still has no mandatory SMT invocation. The initial A/B results include a minor JSONL slowdown and an early higher-memory compiler-build measurement. The follow-up in the committed [Stage 6 A/B record](LANG-PLAN.md) used 15 alternating cold build pairs: median compiler peak RSS changed by **+1.6%** (mean +0.34%, observed variation ±90 MiB). The initial +17.3% result did not persist across those repetitions. The final five-run build result is listed separately above. These results still do not establish that all workloads become faster or use less memory.

The same Stage 6 follow-up reports the following **Next-vs-Next** development measurements on `aq_pilot` / `aq_pilot/core`. They are not matched Rust measurements:

| Development workflow | Before Direct VIR | With Direct VIR |
|---|---:|---:|
| Cold native release build, stock compiler | 2,876.0 ms | 2,879.2 ms |
| Warm native release build, stock compiler | 385.0 ms | 379.8 ms |
| Cold / warm native test, stock compiler | 1,609.4 / 867.5 ms | 1,530.5 / 872.2 ms |
| Leaf edit → build → test → affected proof | 468.6 ms | 451.4 ms |
| Contract edit with five callers → build → test → affected proof | 523.2 ms | 509.9 ms |
| 8-worktree cold / warm proof waves, wall time | 733.6 / 36.2 ms | 670.7 / 35.0 ms |
| 8 divergent edits: test + affected proof + release build, cold wave | 3,700 ms | 3,539 ms |
| Same divergent workflow, median peak RSS | 862.6 MiB | 806.0 MiB |
| Physical disk: 8 checkouts + 8 release outputs + shared compiler/proof caches | 79.18 MiB | 79.17 MiB |

This last disk accounting includes 4,672 KiB of release outputs and the checkout/caches, unlike the older Stage 0 artifact-only figure and the 10-worktree proof/test-only report. Do not divide it by the older Rust synthetic-workload target size to claim a disk-reduction ratio.

## Quick start for testers

### Prerequisites

The preview path below has been tested on **Apple Silicon macOS** with:

- Kova **0.3.1**, commit `cf2205dfa6ee` (see [upstream](https://github.com/kovalang-org/kova/tree/cf2205dfa6ee722a60715d16f8f12e27d02f36a3)); use the pinned version, not an arbitrary newer release.
- Apple Command Line Tools/Clang, Python 3 and Git.
- Z3 **5.5.0** and cvc5 **1.5.0** on `PATH` for dual-solver verification.
- Rust/Cargo for the Rust bridge; Quint and Node.js for the optional protocol-checking gate.

Upstream supports additional platforms, but the committed C-reader archive and tested proof-aware fork build here are **macOS ARM64**. Other targets need appropriate matching host archives, toolchain setup and their own validation. A fresh setup may need network access to fetch the pinned compiler package.

### 1. Run a small native package

After accepting your private repository invitation:

```sh
git clone https://github.com/pioner92/kova-next.git
cd kova-next
kova --version
kova test --release --no-cache aq_pilot/core
./scripts/lang-gate.sh --fast --package aq_pilot/core
```

On the preview's source revision, the six core tests and the fast gate passed in a separate clean checkout with an isolated cache. Start here without building the proof-aware fork. The core suite is deliberately small; it does not exercise every runtime feature.

### 2. Build and run the formal verifier

From the repository root:

```sh
export CPATH="$PWD/vendor/cread/macos-arm64"
export LIBRARY_PATH="$PWD/vendor/cread/macos-arm64"

kova build --release kprove

KPROVE=./kprove/kova-out/release/kprove
"$KPROVE" --package --solver=both --no-cache aq_pilot/core
"$KPROVE" --dump-vir --package aq_pilot/core
```

The build pins the compiler's library dependency in [`kprove/kova.toml`](kprove/kova.toml). The first proof command was verified in the same isolated checkout: **45/45 SMT-proved functions, 654 VCs, zero refuted/unknown/unsupported/error results**, no cached verdicts, 31 certified functions. The result is scoped to the contracts and package tested.

### 3. Explore the proof-aware compiler and gates (optional)

When the pinned compiler package is available in Kova's dependency cache:

```sh
./kova_fork/build_fork.sh
./scripts/lang-gate.sh --pr --package aq_pilot/core --no-quint --dry-run
./scripts/lang-gate.sh --deep --package rust_bridge/kova_ffi --dry-run
```

The fork script checks the exact compiler/runtime identity and applies the committed patch. It prepares its generated `kova_fork/src_work/` tree; use it in your own test checkout, not a directory with uncommitted compiler work. Remove `--dry-run` when you have the prerequisites for the selected tier. See the [detailed reference](README-STACK.md) before using proof certificates or benchmarking against Rust.

For further checks after building `kprove`:

```sh
./kprove/run_corpus.sh --no-cache
./kprove/run_stage2_corpus.sh --no-cache
./kprove/test_r5_r6_soundness.sh
./kprove/test_stage5_vir_ghost.sh
```

These are existing regression scripts, not a guarantee of total language correctness. The Stage 6 maintainer report records 136/136 expected no-cache corpus outcomes and the Direct-VIR regression suites; the quickstart smoke described above was independently re-run, not the complete suites.

## Repository map

- [`kprove/`](kprove/) — contracts, verification IR, SMT, proof caches and generated tests.
- [`kova_fork/`](kova_fork/) — patch, reproducible proof-aware compiler build and native regression checks.
- [`kbind/`](kbind/) and [`rust_bridge/`](rust_bridge/) — native interop.
- [`libs/`](libs/) and [`aq_pilot/`](aq_pilot/) — optional library wrappers and small vertical slice.
- [`scripts/`](scripts/) and [`specs/`](specs/) — developer gates, impact analysis and protocol specifications.
- [`corpus/`](corpus/) — positive/negative verifier fixtures.
- [`bench/`](bench/) and [`tools/m3_prof/`](tools/m3_prof/) — reproducible measurement tools and recorded results.
- [`docs/contracts.md`](docs/contracts.md), [`docs/trust.md`](docs/trust.md), [`README-STACK.md`](README-STACK.md) — technical reference and engineering history.

## Help us test

Use the repository's private issues to report unexpected compiler behavior, incorrect proof outcomes, integration regressions or performance differences. Include the commit, Kova/tool versions, target, exact command, a minimal standalone example, expected and actual behavior, and whether caches were cold or warm. If sharing a benchmark, include the workload, hardware, number of repetitions and which artifacts are counted. Do not include production data or secrets.

## Origin and attribution

Kova Next is based on independent upstream [Kova](https://github.com/kovalang-org/kova) by the Kova contributors, pinned at [`cf2205dfa6ee722a60715d16f8f12e27d02f36a3`](https://github.com/kovalang-org/kova/tree/cf2205dfa6ee722a60715d16f8f12e27d02f36a3). Upstream Kova is Apache-2.0 WITH LLVM-exception. The local fork patches and extensions are separate from the original project.

See [third-party attribution and exact license texts](THIRD_PARTY_NOTICES.md) for upstream Kova, the bundled C-reader archive (Aro, Zig, LLVM compiler support and musl notices), and yyjson. Their existing terms are preserved. No new license is assigned here to the independent Kova Next additions; this repository is a private testing preview.
