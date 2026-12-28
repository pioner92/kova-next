# `kprove` Trust Model & Assumptions (`docs/trust.md`)

Inspired by Rattle's `THREAT_MODEL.md`: this document lists everything `kprove` trusts **without mathematical proof**. A `proved` verdict means *"no counterexample exists under the model below"* — not an absolute guarantee beyond this boundary.

## 1. Trusted Computing Base (TCB)

1. **Kova compiler (`kova 0.3.1`, commit `cf2205dfa6ee`):**
   - We trust `kova_compiler`'s lexer, parser, typechecker (`checker` -> `checked::Module`), optimizer (`opt`), code generator (`mir`), linker, and runtime (`libkova-runtime`).
   - `kprove` verifies the checked HIR (`checked::Module`), not emitted ARM64/x86-64 machine code.
2. **Z3 SMT solver (`z3 5.5.0`):**
   - We trust Z3 to be sound: if Z3 returns `unsat`, we trust the negated VC has no satisfying assignment.
   - Timeouts, solver crashes, and `unknown` are **never** accepted as `proved`.
3. **`kprove` itself:**
   - The contract parser, binder, VC generator, and SMT-LIB2 encoder in `kprove/` are unverified Kova code.
   - Soundness regressions are guarded against by an independent adversarial `corpus/bad/` suite (written without inspecting `kprove/`'s implementation) and unit tests for every VC kind.

## 2. Semantic & Execution Boundaries (Outside Proof)

1. **Target pointer width:**
   - Stage 1 assumes 64-bit `usize` and `isize` (`macos-arm64` / `linux-x86_64` / `linux-arm64`). Verifications are not valid for 32-bit targets (`browser-wasm`).
2. **Unverified callers:**
   - `kprove` proves a function *assuming* its `//@ requires` clauses hold on entry.
   - If unverified Kova code (or C/FFI code) calls a proved function without satisfying its `requires`, runtime panics or contract violations can still occur. (Stage 2 adds an unverified-caller audit report.)
3. **Standard library, static checks, and C/FFI boundaries:**
   - SMT verification models read-only slice `.len()` and indexing `xs[i]`, plain scalar structs, bitwise operations (via Z3 `int2bv`/`bv2int`), and loops with inductive invariants. Any other `std` or `import c` call returns `unsupported` during SMT verification.
   - Zero-Z3 static checks (`//@ no_alloc`, `//@ effects`, `//@ max_size`) rely on a conservative classification of `std` symbol names and compiler layout (`TypeDecl.layout`). Foreign C calls (`calls_c`, `ForeignCall`, `PointerCall`) are conservatively treated as both allocating and having effect `c`.
   - For functions annotated *only* with non-`pure` I/O `//@ effects` (and no `//@ no_panic`, `requires`, `ensures`, or `equivalent`), `kprove` verifies the effect boundary statically (`vc_kind: "static-effects"`) and explicitly notes that SMT panic-freedom did not run on the I/O body.
4. **Shared verdict cache:**
   - The content-addressed cache (`~/.cache/kprove/verdicts/`) trusts local filesystem integrity and keys verdicts by schema version + exact `z3 --version` output + exact SMT-LIB2 query + model variables. `unknown` and timeout results are never cached. Passing `--no-cache` bypasses the cache completely.
5. **Resource exhaustion & OS failures:**
   - Out-of-memory (OOM), stack overflow, hardware faults, signals, and OS/hardware bugs are outside the model.
6. **Concurrency & aliasing:**
   - Stage 2 verifies single-threaded functions with read-only slices and value-type structs (no `mut` parameters, no shared mutable state). Kova's single-owner value semantics and non-aliasing views guarantee that distinct read-only slice parameters cannot be mutated during execution.
7. **Specification accuracy:**
   - `kprove` proves that code matches its `//@` contract, not that the contract matches user intent. Contracts must be reviewed by humans (`kprove diff` separates contract changes from code changes).
