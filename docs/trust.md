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
2. **Unverified callers & Rust/C FFI boundaries:**
   - `kprove` proves a function *assuming* its `//@ requires` clauses and input struct invariants hold on entry.
   - If unverified Kova code (or external Rust/C FFI code calling `export c fn` / `pub fn`) invokes a proved function without satisfying its `requires`, runtime panics or contract violations can still occur.
   - Running `kprove --audit-callers` explicitly flags every `ffi-boundary-requires` (`export c fn`), `pub-boundary-requires` (`pub fn`), and `unverified-caller` (calls from unverified or static-only functions into contracted functions) so boundary obligations are never hidden.
3. **Standard library, static checks, and C/FFI boundaries:**
   - SMT verification models `Int`, `bool`, `String` (equality, `.len()`, literals), unit `enum`s + `match`, single-level `?T` and `T!E` (`try`, `??`, `.error`), read-only and `mut` slices `.len()` / `xs[i]` / `xs[i] = v`, plain structs (with `Int`/`bool`/`String`/`Enum` fields) + `mut` params + `old(...)`, bounded `forall`/`exists`, bitwise operations (via Z3 `int2bv`/`bv2int`), and loops with inductive invariants. Any other `std` or `import c` call returns `unsupported` during SMT verification.
   - Unconstrained `null` optional payloads and inactive `T!E` slots use fresh unconstrained SMT symbols (never concrete `0`), preventing unsound proofs from reading unguarded payloads.
   - Zero-Z3 static checks (`//@ no_alloc`, `//@ effects`, `//@ max_size`) rely on a conservative classification of `std` symbol names and compiler layout (`TypeDecl.layout`). Foreign C calls (`calls_c`, `ForeignCall`, `PointerCall`) are conservatively treated as both allocating and having effect `c`.
   - For functions annotated *only* with non-`pure` I/O `//@ effects` (and no `//@ no_panic`, `requires`, `ensures`, or `equivalent`), `kprove` verifies the effect boundary statically (`vc_kind: "static-effects"`), explicitly notes that SMT panic-freedom did not run on the I/O body, and marks the function as an unverified caller in `--audit-callers`.
   - Differential testing (`kprove --emit-tests=...` + `run_diff_test.sh`) cross-checks SMT verdicts against live execution under both `kova test --sanitize` and `kova test --release` to catch compiler backend or SMT-model drift.
4. **Shared verdict cache:**
   - The content-addressed cache (`~/.cache/kprove/verdicts/`) trusts local filesystem integrity and keys verdicts by schema version + exact `z3 --version` output + exact SMT-LIB2 query + model variables. `unknown` and timeout results are never cached. Passing `--no-cache` bypasses the cache completely.
5. **Resource exhaustion & OS failures:**
   - Out-of-memory (OOM), stack overflow, hardware faults, signals, and OS/hardware bugs are outside the model.
6. **Concurrency & aliasing:**
   - `kprove` verifies single-threaded functions. `mut` parameters (`mut Struct`, `mut []T`, `mut` scalars) are supported modularly via `old(...)` and post-call havoc; passing the same mutable local twice (aliasing two `mut` arguments or aliasing a `mut` argument with a read-only argument at a call site) is rejected. Concurrent access and multi-agent protocol races remain outside SMT function proofs (planned for Quint model checking).
7. **Specification accuracy:**
   - `kprove` proves that code matches its `//@` contract, not that the contract matches user intent. Contracts must be reviewed by humans (`kprove diff` separates contract changes from code changes).
8. **Stage 4 proof-gated check elision (`kova_proved` + `.kproof`):**
   - `kprove --emit-proof-cert` only certifies functions with a full Z3 SMT panic-freedom proof (`vc_kind == "ok"`) that are caller-sound (zero `requires`/struct invariants, or private with every direct caller in the file also SMT-proved).
   - `kova_proved` verifies each certified source file's live disk SHA-256 before eliding checks on that function in `--release` builds, isolates the compiler's worktree cache by certificate digest, and keeps 100% of runtime checks on unproved functions, stale/edited files, `--sanitize` builds, and all dependencies.
   - Any soundness bug in `kprove` itself or in the forked compiler's MIR backend would affect check-elided functions; differential runs (`run_diff_test.sh`: `kova test --sanitize` vs `--release`) and our adversarial `corpus/bad/` suite (0 false proofs) continuously guard this boundary.
