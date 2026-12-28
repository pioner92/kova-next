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
| Formal verification | Language safety checks and ordinary/simulated tests | [`kprove`](kprove/): contract verification with Z3/cvc5, pre/postconditions, invariants, frame clauses, call/FFI auditing, incremental proof cache and affected-function checks |
| Verification IR | Native compiler's existing internal representation | Typed executable Verification IR (VIR): control flow and operands, ghost state, lemma use, semantic dump, direct symbolic execution; the Stage 6 implementation removes the former second traversal of the checked statement tree |
| Test confidence | Native test runner and seeded simulation | Property-test generation with seed/replay/shrinking, mutation tests, differential tests, and cached [Quint](https://quint-lang.org/) protocol checks |
| Native optimization | Checks-on native backend and SIMD | [Reproducible `kova_proved` fork](kova_fork/): proof-certificate-gated check elision for supported cases and additional ARM64/M3 Max optimization work; optional hardware [profiling](tools/m3_prof/) |
| Interop | First-class C headers and exported C functions | [C++ bridge generation](kbind/) and [Rust bridge](rust_bridge/) building C-ABI libraries through Cargo, with incremental input tracking |
| Example applications & libraries | Existing JSON, HTTP, files, SIMD and other standard modules | Optional [SQLite and yyjson wrappers](libs/), a small [AgentsQuarters pilot](aq_pilot/) and differential integration experiments |

Kova already supplies a fast development loop, ownership semantics, C interop, a substantial standard library and deterministic simulation. Kova Next does **not** claim credit for creating those upstream capabilities. The new tools are built on them. UI/framework development and complete AgentsQuarters migration are future work, not features of this preview.

### Three verification tiers

- **Fast** — affected tests or ordinary Kova tests; does not invoke an SMT solver unless `--with-proof` is requested.
- **PR** — sanitized tests, package proof with caller auditing, and optional Quint manifest checks.
- **Deep** — sanitized and release tests, dual-solver proof/certificate generation, proof-aware build and optional native audit; protocol checks where configured.

See [contracts](docs/contracts.md), [trust boundaries](docs/trust.md) and the [engineering reference](README-STACK.md) for precise support and examples. A proof result has a defined scope; unsupported, unknown and refuted are not successful proof results. FFI and compiler/runtime assumptions remain part of the trusted computing base.

## Measured results

All results below are **local measurements on Apple M3 Max, macOS ARM64**, not promised latencies. Benchmark data has its own date, revision and workload. The standalone edit/test/verification loop is intentionally distinguished from full Rust integration and whole-application builds.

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

The [hybrid pilot report](bench/results/AQ-HYBRID-PILOT-REPORT.md) records a ~59.8 ms standalone Kova edit/test/affected-proof loop for one policy module and ~13.1 s when a Cargo integration/relink is involved. Its ~22.2 s Rust baseline is a full integration suite with a different workload scope, not a like-for-like incremental compiler benchmark. Its historical differential results cover pilot cases, not the whole production app. Re-run the oracle against the intended reference and actual checkout before making migration decisions.

### Stage 6: Direct VIR, within Kova Next

This is **not** an upstream Kova versus Kova Next benchmark. It is a maintainer-provided A/B measurement from the pre-Direct-VIR Next revision `5076129` to the Direct-VIR revision `adb8a59`. It evaluates verifier costs, not the runtime speed of programs compiled by upstream Kova.

| Metric | Before | Direct VIR | Change |
|---|---:|---:|---:|
| Cold build of verifier (median of 3) | 8,179.7 ms | 7,600.4 ms | −7.1% |
| Cold Z3 proof, AQ core (45 functions / 654 VCs) | 580.8 ms | 526.6 ms | −9.3% |
| Cold Z3+cvc5, same package | 1,199.4 ms | 1,160.7 ms | −3.2% |
| Warm function-cache proof (median of 5) | 45.5 ms | 41.5 ms | −8.8% |
| JSONL core cold Z3 | 97.4 ms | 99.5 ms | +2.1% |
| Rust bridge cold dual-solver (13 functions / 208 VCs) | 511.8 ms | 506.4 ms | −1.1% |
| Stage 1 corpus (66 files) | 3,834.7 ms | 3,471.2 ms | −9.5% |
| Stage 2 corpus (70 files) | 4,284.9 ms | 3,840.1 ms | −10.4% |
| Dump VIR (median of 5) | 20.1 ms | 17.3 ms | −13.6% |
| Verifier release binary | 24,814.8 KiB | 24,830.5 KiB | +0.06% |
| Peak RSS while cold-building the verifier itself | 1,135.0 MiB | 1,331.8 MiB | +17.3% |

The ordinary upstream check/test path still has no mandatory SMT invocation. The A/B results include a minor JSONL slowdown and a higher peak memory cost when compiling the verifier itself. They do not establish that all workloads become faster or use less memory.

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
