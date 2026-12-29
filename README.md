<h1 align="center">
  <img src="docs/assets/kova-next-logo.png" width="580" alt="Kova Next">
</h1>

**Fast native development. Verifiable by design.**

Kova Next is a native systems language and toolchain designed for short edit-build-test loops and parallel Git worktrees. It is an independent fork of [Kova 0.3.1](https://github.com/kovalang-org/kova/tree/cf2205dfa6ee722a60715d16f8f12e27d02f36a3). Write and test ordinary `.kova` code; use `kprove` to check a function's contract when passing its tests isn't enough. No solver runs during an ordinary build. You can adopt one module behind a C ABI without moving the rest of a Rust or C++ application.

[Quick start](#quick-start) · [What Next adds](#what-next-adds) · [Verification evidence](#verification-evidence) · [Benchmarks](#benchmarks) · [Engineering reference](README-STACK.md)

**Status:** private experimental preview, not an upstream release. The documented host is Apple Silicon macOS. The bundled C reader and the tested proof-aware compiler build target that host; other targets need separate setup and validation.

## Quick start

Start with Git, Python 3, Apple Command Line Tools and the [pinned Kova compiler and matching runtime](https://github.com/kovalang-org/kova/tree/cf2205dfa6ee722a60715d16f8f12e27d02f36a3). The native test needs no SMT solver.

```sh
git clone https://github.com/pioner92/kova-next.git
cd kova-next
kova --version                        # kova 0.3.1 (commit cf2205dfa6ee)
kova test --release --no-cache libs/path_guard
```

### Build the verifier

For the proof below, put Z3 and cvc5 on your PATH (tested versions: Z3 5.5.0 and cvc5 1.5.0). Run from the repository root; the first build may fetch a [pinned compiler dependency](kprove/kova.toml).

```sh
export CPATH="$PWD/vendor/cread/macos-arm64"
export LIBRARY_PATH="$PWD/vendor/cread/macos-arm64"
kova build --release kprove
KPROVE=./kprove/kova-out/release/kprove
"$KPROVE" --solver=both --no-cache corpus/good/slice_at.kova
```

Here is the [entire example](corpus/good/slice_at.kova). Its precondition is the caller's obligation; its postcondition is the function's promise.

```text
//@ requires i < xs.len()
//@ ensures result == xs[i]
pub fn at(xs: []u32, i: usize) u32 {
    return xs[i]
}
```

The verdict is **`PROVED`** (three verification conditions). Now [weaken the guard](corpus/bad/bounds_off_by_one.kova) to `i <= xs.len()` and the read can go out of bounds. Run the negative example to see a real counterexample, not just a failed assertion:

```sh
"$KPROVE" --solver=both --no-cache corpus/bad/bounds_off_by_one.kova
# REFUTED [bounds]: xs.len() = 0, i = 0. Exit code 1 is expected.
```

## What Next adds

Kova supplies the native compiler, single-owner memory model, standard library, C interop and deterministic test runner. Next changes the compiler **and** adds tools around it; it isn't a library you import.

| When you need to… | Use |
| --- | --- |
| Check a function for all inputs covered by its contract | [`kprove`](kprove/) lowers compiler-checked Kova to a typed verification IR and checks the resulting obligations with Z3, cvc5 or both. See the [contract reference](docs/contracts.md) for supported types, loops, invariants and calls. |
| Use a proof in a release build | The [`kova_proved` compiler](kova_fork/) can omit specific runtime checks when a matching certificate covers them. A certificate applies only to the eligible functions it covers, not the whole binary. |
| Iterate in several Git worktrees | The [development gate](scripts/lang-gate.sh) separates fast tests from PR, deep and assurance checks. [Test impact analysis](scripts/kova-tia.py) selects affected tests, and wider runs are still available. |
| Call Kova from an existing application | [`kbind`](kbind/) generates C-ABI bridges for C++ and Objective-C; the [Cargo bridge](rust_bridge/) builds Kova as a native library for Rust. |

### Build the Next compiler

After building `kprove`, run `./kova_fork/build_fork.sh` in a clean checkout. It checks the upstream compiler and runtime identities, applies the Next patch and writes `kova_fork/src_work/kova-out/release/kova_proved`. The two quick-start examples above do not require this step. For proof certificates, caller auditing, optional Quint checks or the assurance gate, follow the [engineering guide](README-STACK.md).

## Verification evidence

**15 of 15 expected verdicts matched** in the complete `c/signedintegeroverflow-regression` directory of the [SV-COMP 2026 corpus](https://sv-comp.sosy-lab.org/2026/benchmarks.php): 5 safe programs proved, 10 unsafe programs refuted. The runner compares the original C program, its native Kova translation and both solver verdicts. The tested Clang ARM64 LP64 profile explicitly handles one implementation-defined signed narrowing; the default translation deliberately rejects that case.

[Reproduce the result](scripts/svcomp-assurance/README.md) with `bash scripts/svcomp-assurance/run.sh` after building both tools. This is external evidence for one signed-overflow directory, **not** a competition score or certification. A proof assumes the stated preconditions, verifier model, solver, compiler and runtime. Unsupported constructs and unknown verdicts aren't proofs; foreign callers still owe the preconditions. See the [trust model](docs/trust.md).

## Benchmarks

How long does a developer wait after editing a native module? This matched fixture uses **20 modules and 100 tests**, comparing Kova Next `6742e9f` with Rust/Cargo 1.97.1 on an Apple M3 Max. Single-worktree times are medians of three runs on December 28, 2026 under concurrent load. No solver or proof certificate was used.

| Developer task | Kova Next | Rust |
| --- | ---: | ---: |
| Cold release build | 54 ms | 606 ms |
| Rebuild after a one-line edit | 48 ms | 236 ms |
| Run the test command after that edit | 26.6 ms | 678.0 ms |
| Warm test command, no changes | 14.9 ms | 41.3 ms |
| Release build + tests across 6 worktrees with distinct edits (one parallel wave) | 121 ms | 3,680 ms |
| Allocated build output and caches after edits in 6 worktrees | 1.85 MiB | 173.73 MiB |

Both complete test controls executed 100 tests. After the edit, Kova ran 5 and reused 95 recorded results; Cargo ran all 100. Without changes, Kova reused all 100 results and Cargo ran the tests. The six-worktree time is one measured wave per tool (not a median), with distinct semantic edits in each worker. Disk counts one shared Kova cache and six outputs versus six Cargo targets plus a private Cargo home, not installed tools or source. Rust used **less memory** in the six-worktree no-change wave (51 MiB vs 195 MiB sampled peak sum). These figures describe developer workflows, not application runtime.

[Raw samples and tool identities](bench/results/DX-NEXT-RUST-2026-12-28-v2-raw.json) · [Ranges, methodology and other workloads](docs/benchmarks.md)

## Explore

- **Use a module:** [Kova libraries and C wrappers](libs/), [a Rust hybrid pilot](aq_pilot/), [native CLI](aq_cli/), [engine slice](aq_engine_slice/) and [a macOS Metal UI example](examples/metal_ui_slice/).
- **Inspect the checks:** [good and bad proof fixtures](corpus/), [protocol models](specs/), [gate commands and architecture](README-STACK.md).
- **Report a problem:** include the commit, tool versions, platform, exact command and a minimal example in a private issue. For performance reports, include the workload, repetition count and cache state. Leave out secrets and production data.

## Attribution and licenses

Upstream [Kova](https://github.com/kovalang-org/kova) is licensed **Apache-2.0 WITH LLVM-exception**. Its notices and the licenses for the bundled C reader and yyjson are in [Third-party notices](THIRD_PARTY_NOTICES.md). Those terms do not grant a new license to the independent Kova Next additions.
