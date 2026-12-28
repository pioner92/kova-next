# `kprove` Trust Model & Assumptions (`docs/trust.md`)

Inspired by Rattle's `THREAT_MODEL.md`: this document lists everything `kprove` trusts **without mathematical proof**. A `proved` verdict means *"no counterexample exists under the model below"* — not an absolute guarantee beyond this boundary.

## 1. Trusted Computing Base (TCB)

1. **Kova compiler (`kova 0.3.1`, commit `cf2205dfa6ee`):**
   - We trust `kova_compiler`'s lexer, parser, typechecker (`checker` -> `checked::Module`), optimizer (`opt`), code generator (`mir`), linker, and runtime (`libkova-runtime`).
   - `kprove` verifies the checked HIR (`checked::Module`), not emitted ARM64/x86-64 machine code.
2. **SMT solver(s) (`z3 5.5.0`, optional `cvc5 1.5.0`):**
   - By default (`--solver=z3`) we trust Z3 to be sound: if Z3 returns `unsat`, we trust the negated VC has no satisfying assignment.
   - For critical domain code, `--solver=both` runs **two independent SMT solvers** (`z3 5.5.0` and `cvc5 1.5.0`) on every VC and aborts with `UNKNOWN [SOLVER_DISAGREEMENT]` if they disagree, dramatically reducing trust in any single solver implementation.
   - Timeouts, solver crashes, disagreements, and `unknown` are **never** accepted as `proved`.
3. **`kprove` itself:**
   - The contract parser, binder, VC generator, and SMT-LIB2 encoder in `kprove/` are unverified Kova code.
   - Soundness regressions are guarded against by an independent adversarial `corpus/bad/` suite (written without inspecting `kprove/`'s implementation) and unit tests for every VC kind.

## 2. Semantic & Execution Boundaries (Outside Proof)

1. **Target pointer width:**
   - Stage 1 assumes 64-bit `usize` and `isize` (`macos-arm64` / `linux-x86_64` / `linux-arm64`). Verifications are not valid for 32-bit targets (`browser-wasm`).
2. **Unverified callers & Rust/C FFI boundaries:**
   - `kprove` proves a function *assuming* its `//@ requires` clauses and input struct invariants hold on entry.
   - If unverified Kova code (or external Rust/C FFI code calling `export c fn` / `pub fn`) invokes a proved function without satisfying its `requires`, runtime panics or contract violations can still occur.
   - Running `kprove --audit-callers` explicitly flags every `ffi-boundary-requires` (`export c fn`), `pub-boundary-requires` (`pub fn`), and `unverified-caller` (calls from unverified or static-only functions into contracted functions) so boundary obligations are never hidden.
3. **Standard library, static checks, linear resources, and C/FFI boundaries:**
   - SMT verification models `Int`, `bool`, `String` (equality, `.len()`, byte-injective `\u{xx}` literals for all raw bytes `0..255`), unit and data-carrying tagged `enum`s + `match`, single-level `?T` and `T!E` (`try`, `??`, `.error`), read-only and `mut` slices `.len()` / `xs[i]` / `xs[i] = v` / `xs[lo..<hi]`, `std::simd` NEON vectors (exact `== lanes` for `.load`, `<= lanes` for `.load_padded`), plain structs (with `Int`/`bool`/`String`/`Enum`/`?T` fields) + `mut` params (including branch-joined mutations inside `&&`, `||`, `??`, and `if` conditions) + `old(...)` + `//@ modifies` frame clauses, pure total loop-free helper predicates in contracts (depth ≤ 3, zero `requires`), bounded `forall`/`exists`, bitwise operations (via standard SMT-LIB `int2bv`/`bv2nat`), loops with inductive invariants (including final-iteration `continue` exits in exclusive ranges), evaluated constant expressions (marking unsupported const initializers `UNSUPPORTED` rather than truncating), temporal VC fact-prefix isolation, and `requires` definedness checking under short-circuit guard order. Any other `std` or `import c` call returns `unsupported` during SMT verification.
   - Unconstrained `null` optional payloads and inactive `T!E` slots use fresh unconstrained SMT symbols (never concrete `0`), preventing unsound proofs from reading unguarded payloads.
   - Zero-Z3 static checks (`//@ no_alloc`, `//@ effects`, `//@ max_size`, `//@ must_consume` / `//@ consumes`) rely on conservative call-graph/layout/dataflow analysis over `checked::Module`. Foreign C calls (`calls_c`, `ForeignCall`, `PointerCall`) are conservatively treated as both allocating and having effect `c`.
   - `//@ must_consume` verifies linear consumption along all single-threaded control-flow paths (`return`, `try`, branches, loops, overwrites, discards, double-consume). Functions marked `//@ consumes <param>` are trusted as authorized terminal consumers (e.g., `commit`/`rollback`) and must be audited by humans.
   - For functions annotated *only* with non-`pure` I/O `//@ effects` (or `//@ consumes` without SMT contracts), `kprove` verifies the static boundary (`vc_kind: "static-effects"`), never emits a Stage 4 `.kproof` check-elision certificate for them, and marks them as unverified callers in `--audit-callers`.
   - Differential testing (`kprove --emit-tests=...` + `run_diff_test.sh`) cross-checks SMT verdicts against live execution under both `kova test --sanitize` and `kova test --release` to catch compiler backend or SMT-model drift.
4. **Shared verdict & modular function caches:**
   - Both the VC verdict cache (`~/.cache/kprove/verdicts/`, schema `kprove-smt-v3`) and the modular function-level cache (`~/.cache/kprove/fn_verdicts/`, schema `kprove-fn-v2`) trust local filesystem integrity and key entries by schema + compiler/target/solver versions + exact SMT or modular contract/type/inlined-predicate fingerprints built via an exhaustive `checked::Module` IR walker (disabling reuse on any indirect/untracked call edge). Zero-Z3 transitive static checks (`no_alloc`, `effects`, `must_consume`) always execute live before any function-cache hit; `unknown`, timeouts, and `--dump-smt` are never cached; `--no-cache` bypasses all caches; `KPROVE_CACHE_MIB` and `KPROVE_CACHE_MAX_FILES` bound physical 4 KiB block allocation with O(N log N) eviction; `--affected` tracks body-level constant references and refuses certificate emission if any function was skipped.
5. **Resource exhaustion & OS failures:**
   - Out-of-memory (OOM), stack overflow, hardware faults, signals, and OS/hardware bugs are outside the model.
6. **Concurrency & aliasing:**
   - `kprove` verifies single-threaded functions. `mut` parameters (`mut Struct`, `mut []T`, `mut` scalars) are supported modularly via `old(...)` and post-call havoc; passing the same mutable local twice (aliasing two `mut` arguments or aliasing a `mut` argument with a read-only argument at a call site) is rejected. Concurrent access and multi-agent protocol races remain outside SMT function proofs (planned for Quint model checking).
7. **Specification accuracy:**
   - `kprove` proves that code matches its `//@` contract, not that the contract matches user intent. Contracts must be reviewed by humans (`kprove diff` separates contract changes from code changes, and `kprove --mutate` exposes weak `ensures` clauses by reporting surviving code mutants).
8. **Stage 4 proof-gated check elision (`kova_proved` + `.kproof` v3):**
   - `kprove --emit-proof-cert` emits `kprove-cert-v3`, sealing `@meta` (`kova_version`, `target`, `solver`, solver versions), `@dep` (live SHA-256 of **every** root and transitive dependency source file in the verified unit), and per-function entries strictly for closed SMT-proved sets (`vc_kind == "ok"`, zero untracked indirect edges, every transitive direct user callee across root and dependency files also `PROVED`, and for private helpers with preconditions, every transitive caller closed against open external `pub`/`export` boundaries).
   - `kova_proved` accepts **only** `kprove-cert-v3` (rejecting legacy `v1`/`v2`), verifies `kova_version`, `target`, EVERY transitive `@dep` file's live disk SHA-256, AND each certified function's source file SHA-256 before eliding checks in `--release` builds, and restricts ARM64 NEON MLA fusion strictly to bit-exact integer lanes (`16b`/`8h`/`4s`, never implicit float `fmla`/`fmls`). Any mismatch (even in a sibling module or dependency file) immediately invalidates elision and keeps 100% of runtime checks. The compiler's worktree cache is isolated by certificate digest, and unproved functions, `--sanitize` builds, and all dependencies always keep 100% runtime checks.
   - Any soundness bug in `kprove` itself or in the forked compiler's MIR backend would affect check-elided functions; differential runs (`run_diff_test.sh`: `kova test --sanitize` vs `--release`), `--solver=both` (Z3 + cvc5), and our adversarial `corpus/bad/` suite (136/136, 0 false proofs) continuously guard this boundary.
