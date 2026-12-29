# `kprove` Contract Language & Architecture (Stages 1–5)

Version: Stage 5+ (`direct-vir-v5`: `--dump-vir` Typed CFG Verification IR, fixed-size `[N]T` arrays in structs/locals/params, `for x in xs` / `for i, x in xs` (`Stmt.Each`), verified direct self-recursion with mandatory `//@ decreases`, parametric + monomorphized generics via `KovaOpaque`, pragmatic `f32`/`f64` `(Real, finite: Bool)` verification with `.is_finite()` & `float -> int` VCs, `//@ ghost` zero-runtime-cost proof state, `//@ lemma` + `//@ use` reusable SMT-verified lemmas with acyclic DAG & K3 closure, native property shrinking + `--seed`/`--replay`, `--package`, dual-solver `--solver=z3|cvc5|both`, `//@ must_consume` / `//@ consumes` with loop `break`/`continue` & `match r.error` tracking, `--mutate`, `//@ modifies`, pure helper predicates in contracts, `--emit-proof-cert`, `enum` + `match` incl. data-carrying variants, `?T` + `T!E` incl. `?T` struct fields, `String` + `?String`, `--audit-callers`, `mut` + `old()`, bounded `forall`/`exists`, `--emit-tests`, loops, boundary-checked struct invariants, bitwise ops via standard `bv2nat`, static checks, shared cache & solver pool, `//@ equivalent`).
Target compiler: Kova `0.3.1` (`commit cf2205dfa6ee`), Apple Silicon (`arm64`) / 64-bit targets.

## 1. Architectural Decisions (Stage 1.1 & Stage 5A)

### Decision A: Verification IR — Canonical Executable Typed CFG VIR (`src/vir.kova`)
- **Choice:** `kprove` ingests compiler-resolved typed HIR from `kova_compiler::checked` (`checked::Module`, `checked::Function`, `checked::Body`, `checked::Stmt`, `checked::Expr`, `checked::Type`) paired with comments extracted from `kova_compiler::lexer::tokenize(text).comments`, and executes symbolic VC generation through a **single canonical Executable Typed CFG Verification IR engine** (`VirFunction`, `VirBlock`, `VirInstr`, `VirTerm`, inspectable via `--dump-vir`): each verified function is lowered into VIR, validated for CFG integrity and structural proof-statement attachment, and executed directly over `VirFunction.blocks` (`exec_vir_block`, `exec_vir_switch`, `exec_vir_loop`, `exec_vir_range_loop`, flattening `else if` chains sharing the same join block). Inlined pure contract helper predicates and `//@ equivalent` reference targets lower to VIR on demand (without proof-statement attachment) and execute through the same VIR engine.
- **What canonical VIR owns (Stage 5A + Stage 6):** Every structured basic block (`entry`, `if_then`, `if_else`, `if_join`, `match_arm`, `loop_hdr`/`range_hdr`, `loop_body`, `loop_exit`), explicit semantic branch conditions, switch subjects, return operands, loop mutation summaries (`whole_mod_locals`, `elem_mod_locals`, `mod_ghosts`), exact O(1) indexed proof attachments (`//@ assert`, `//@ ghost`, `//@ use`, `//@ invariant`, `//@ decreases` — rejecting any unplaced clause with exit `4` in both verification and `--dump-vir`), and acyclic `//@ lemma` DAG verification (`lemma_has_cycle`). Expression-level evaluation inside VIR instructions/terminators reads compiler-checked `checked::ExprId` handles directly with zero AST cloning.
- **Why not raw `ast`:** Verifying raw AST would require re-implementing Kova's name resolution, type inference, integer literal typing, method resolution, and desugaring — creating a high risk of silent semantic drift (unsoundness).
- **Why not `mir`:** Stage 0 inspection of Kova 0.3.1 proved that `kova_compiler::mir` is a low-level **Machine IR** (register allocation, stack frames, ARM64 instruction selection), not a high-level CFG IR.
- **`checked` -> VIR gives us both:** exact compiler-resolved types (`u8`..`u64`, `i8`..`i64`, `usize`, `isize`, `bool`, `[]T`), explicit checked vs wrapping operators (`+` vs `+%`, `Convert` vs `WrapConvert`), explicit validated CFG blocks, and exact source locations (`Loc { file, line, col }`).

### Decision B: SMT Integer Encoding — Bounded Mathematical `Int` (with Exact Truncation & Shift Semantics)
- **Choice:** Encode all Kova integer types (`u8`..`u64`, `i8`..`i64`, `usize`, `isize` on 64-bit target) as SMT-LIB `Int` with explicit range invariants `min(T) <= x <= max(T)`, using exact SMT helper definitions for Kova's truncating `/` and `%` and bit-exact shift semantics.
- **Why not pure `BitVec`:** Pure `BitVec` handles bitwise ops natively, but Stage 2 introduces `forall` quantifiers over slice index ranges (`(Array Int Int)`). Z3's `LIA` + `Array Int Int` solver is dramatically faster and more stable under quantifiers than `BV` + `Array BV BV`, and produces human-readable decimal counterexamples.
- **Critical soundness rules in `Int` encoding:**
  1. **Checked arithmetic (`+`, `-`, `*`, unary `-`):** VC proves the exact mathematical result stays within `[min(T), max(T)]`.
  2. **Wrapping arithmetic (`+%`, `-%`, `*%`, `T.wrap(x)`):** Exact modulo reduction `mod(v, 2^W)` (unsigned) or `mod(v + 2^(W-1), 2^W) - 2^(W-1)` (signed).
  3. **Truncating division & remainder (`/`, `%`):** SMT-LIB `div`/`mod` is *Euclidean* (`(-7) div 2 == -4`), whereas Kova `/` *truncates toward zero* (`(-7) / 2 == -3`, `(-7) % 2 == -1`). `kprove` defines `kova_tdiv` / `kova_trem` explicitly to match Kova's exact semantics!
     - Panic VCs: `rhs != 0`, and for signed types `!(lhs == min(T) && rhs == -1)`.
  4. **Shifts (`<<`, `>>`):**
     - Panic VC: `0 <= rhs && rhs < bit_width(T)`.
     - Value semantics: exact `kova_pow2(rhs)` lookup for `0 <= rhs < 64`:
       - unsigned `<<`: `mod(lhs * pow2(rhs), 2^W)`;
       - signed `<<`: signed two's-complement wrap of `lhs * pow2(rhs)`;
       - unsigned `>>`: `div(lhs, pow2(rhs))`;
       - signed `>>` (arithmetic shift right): Euclidean `div(lhs, pow2(rhs))` (matches floor division by `2^rhs`, e.g. `-1 >> 1 == -1`, `-7 >> 1 == -4`).
  5. **Narrowing/checked conversion `T(x)` (`Convert`):** In Kova, `T(x)` panics on out-of-range values. `kprove` emits a range VC `min(T) <= x <= max(T)` (except `bool` -> integer, which maps `false -> 0`, `true -> 1` and cannot panic).
  6. **Bitwise `&`, `|`, `^`, `~` (Stage 2):** Encoded via standard SMT-LIB fixed-width conversion `((_ int2bv W) x)` and `(bv2nat ...)` (compatible with both Z3 `5.5.0` and cvc5 `1.5.0`, with signed two's-complement reconstruction for signed widths), plus explicit type-range facts so bitwise operations in hashes (e.g., FNV-1a) and masks verify cleanly without losing `Int` arithmetic reasoning. Complex bit-twiddling queries that exceed the solver timeout return `unknown` (exit `2`), never `proved`.
  7. **Arithmetic inside contracts (`//@`):** Evaluated in unbounded mathematical integers (`Int`) so specifications like `//@ requires a + b <= u32.MAX` or `//@ ensures result == a + b` can be written naturally without spurious overflow inside the specification itself. Indexing `xs[i]` inside a contract is well-defined only when `0 <= i < xs.len()`; `kprove` checks contract well-formedness where applicable (Stage 1 checks bounds on contract indexing under preceding `requires` guards).

---

## 2. Supported Kova Subset (Stages 1 & 2+)

Any construct outside this subset produces outcome **`unsupported`** (never silently ignored, never `proved`), except for functions whose *only* contract is a non-`pure` I/O `//@ effects` boundary (which is verified statically over the call graph, and flagged by `--audit-callers` whenever it calls a contracted function).

- **Types:** `u8`, `u16`, `u32`, `u64`, `usize` (64-bit), `i8`, `i16`, `i32`, `i64`, `isize` (64-bit), `f32`, `f64` (pragmatic `(Real, finite: Bool)` model: exact native-width IEEE-754 decimal literal parsing (`f32.parse` or `f64.parse`, chosen by the typed peer or helper formal, rejecting expressions with no unambiguous float width) and binary64 bit decoding; decimal-only arithmetic rounds each operation natively, and newly rounded decimal proofs with unestablished dynamic intermediate rounding return `unsupported`, rather than treating approximate arithmetic as proof, `.is_finite()` contract predicate, `+`/`-`/`*`/`/` with division-by-zero non-finite tracking, NaN/Inf-sound ordered comparisons, and checked `float -> int` finiteness/range VCs), `bool`, `String` (equality, inequality, `.len()`, `.bytes()`, literals), unit and data-carrying tagged `enum`s (`Enum.Variant` / `Enum.Variant{ ... }` + exhaustive/wildcard `match` with payload bindings), single-level optionals `?T` (`T` in `Int`, `Float`, `bool`, `String`, `Enum`, `KovaOpaque`, plain `struct`), error unions `T!E` (`T` in `void`/`Int`/`Float`/`bool`/`String`/`Enum`/`KovaOpaque`/`struct`, `E` unit or data-carrying `enum`), read-only and `mut` slices `[]T` (`Int`/`Float`/`bool`/`KovaOpaque`) including sub-slicing `xs[lo..<hi]` with exact bounds VCs, fixed-size arrays `[N]T` (`Int`/`Float`/`bool`/`KovaOpaque`) as locals, parameters, returns, and struct fields (`[1, 2, 3]`, `[N]T.filled(v)`, `s.arr[i] = v`, `old(s.arr[i])`, `//@ modifies s.arr`, `forall`/`exists`), parametric generic type parameters `T` (uninterpreted sort `KovaOpaque` across templates plus concrete type verification on every monomorphized instantiation), 128-bit `std::simd` vectors (`u8x16`/`u16x8`/`u32x4`/`u64x2`/`i8x16`/`i16x8`/`i32x4`/`i64x2`/`f32x4`/`f64x2` — `.filled`, `.load` with exact lane-count bounds VC, `.load_padded`, `.sum`, wrapping `+%`/`-%`/`*%`, `min`/`max`, `mask8x16` `.any()`/`.all()`), `mut` scalar/struct/slice parameters, top-level `const` values in contracts, and plain user-defined `struct`s (including generic structs with `KovaOpaque` fields and structs with `[N]T` array fields, methods `fn (s: S).m(...)` / `fn (s: mut S)->m(...)`, and boundary-checked `//@ invariant`s).
- **Statements:**
  - `let x: T = expr` / `let x: T` / `var x: T = expr`
  - Local variable assignment (`x = expr`, compound ops), `mut` parameter updates (`p.* = expr`, `s.field = expr`, `s.field += expr` re-checking struct `//@ invariant`s), and mutable slice element writes (`xs[i] = expr`, `xs[i] += expr` checking bounds and updating SMT `(store arr idx val)`)
  - `if cond { ... } else if cond2 { ... } else { ... }`
  - `match subject { ... }` over unit `enum`s, integers/ranges, `String`s, and `?T` (`null` vs narrowed non-null arm)
  - `for cond { ... }` (`Stmt.Loop`) with `//@ invariant` and `//@ decreases`
  - `for i in start..<end { ... }` and `for i in start..=end { ... }` (`Stmt.Range`) with automatic counter bounds/termination plus optional user `//@ invariant` and `//@ decreases` (loop-only `xs[i]` writes preserve `xs.len()` automatically while havocing only array contents)
  - `for x in xs { ... }` and `for i, x in xs { ... }` (`Stmt.Each`) over slices `[]T` and fixed arrays `[N]T` (including struct `[N]T` fields) with inductive `//@ invariant`, optional `//@ decreases`, `break`/`continue`, and linear `LinLoopFrame` leak checks
  - Direct self-recursion when declared with `//@ decreases <expr>` above `fn` (proves `decreases_entry >= 0` on entry and `0 <= decreases(args) < decreases_entry` at every recursive call before assuming inductive `ensures`)
  - `break` and `continue` inside loops (`continue` proves invariant preservation and strict decrease; `break` merges into post-loop exit branches)
  - `return expr` / `return`, nested blocks `{ ... }`, `panic(...)`
- **Expressions:**
  - Integer, character, `bool`, `String`, and `null` literals, `T.MIN`, `T.MAX`, `Enum.Variant`
  - Local variables & parameters, struct literals `S{ ... }`, zero-default records `S{ .. }`, struct field access `s.field`, struct/optional/string/enum equality `==` / `!=`
  - Optionals & error unions: implicit wrap, `null`, `??` (`Default`), `.error` (`ErrorOf`), `fail E.Variant`, `try expr` (checks `ensures` on early error propagation path and narrows happy path), checked payload deref (`null-deref` / `err-deref` VCs)
  - Unary `-`, `!`, `~`
  - Binary `+`, `-`, `*`, `/`, `%`, `+%`, `-%`, `*%`, `<<`, `>>`, `&`, `|`, `^`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `&&`, `||` (exact short-circuiting)
  - Conversions `T(x)` (checked), `T.wrap(x)` (wrapping)
  - Slice `.len()` and `xs[i]`, `String.len()`
  - Modular calls to user functions (including `mut` arguments with aliasing rejection, `old(...)` pre-state binding, post-call havoc + callee `ensures` assumption, and returned struct invariants)

Currently `unsupported` (returns exit `3`): `for x in collection` over `List<T>`/`Map<K,V>` or reversed/chunked/mut-ref `Stmt.Each`, unannotated self-recursion or mutual recursion, nested `??T`, IEEE-754 rounding/bit-cast float intrinsics, interface-dispatched generic methods inside SMT, string slicing/concatenation in SMT expressions (static `no_alloc`/`effects`/`must_consume` inspect them), function pointers, C/std calls outside `.len()` / `.bytes()` / `.is_finite()` / `std::simd`, helper predicates inside quantifiers or with `requires`/loops, and `//@ equivalent` on functions containing loops.

---

## 3. Contract Grammar (`//@`)

Contracts live in `//@` line comments immediately preceding a function declaration (optional regular `//` doc comments and Kova `#c(...)` C-call marks may appear between `//@` and the `fn` / `pub fn` header, and blank lines must not separate the block from the header). When verifying a file inside a package containing `c.h`, `kprove` automatically loads `c.h` via `kova_compiler::check_c_header(...)` so pure SMT proofs and `//@ effects c` C-FFI wrappers can be verified together in the same module.

An unattached `//@` comment (not directly above a `fn` declaration, or containing a syntax/type error) is a **hard error**, never silently skipped.

### EBNF

```ebnf
contract_line ::= "//@" ws* clause eol
clause        ::= "requires"     ws+ expr                     (* above fn *)
                | "ensures"      ws+ expr                     (* above fn *)
                | "modifies"     ws+ mod_list                 (* above fn: frame clause for mut structs *)
                | "assert"       ws+ expr                     (* inside fn body *)
                | "ghost"        ws+ "let" ws+ IDENT ws* "=" ws* expr (* zero-runtime-cost ghost decl *)
                | "ghost"        ws+ IDENT ws* "=" ws* expr   (* zero-runtime-cost ghost update *)
                | "lemma"                                     (* above pure non-mutating lemma fn *)
                | "use"          ws+ IDENT "(" arg_list? ")"  (* inside fn body: instantiate lemma *)
                | "invariant"    ws+ expr                     (* above struct OR before `for` loop *)
                | "decreases"    ws+ expr                     (* above recursive `fn` OR before `for` loop *)
                | "no_alloc"                                  (* above fn: zero-Z3 static check *)
                | "no_panic"                                  (* above fn: requires full SMT panic proof *)
                | "max_size"     ws+ INT                      (* above struct: zero-Z3 layout bound *)
                | "must_consume"                              (* above struct: zero-Z3 linear resource *)
                | "consumes"     ws+ IDENT                    (* above fn: authorized terminal consumer *)
                | "effects"      ws+ eff ( "," ws* eff )*     (* above fn: zero-Z3 call-graph check *)
                | "equivalent"   ws+ IDENT                    (* above loop-free fn: SMT equivalence *)

mod_list      ::= "none" | mod_target ( "," ws* mod_target )*
mod_target    ::= IDENT "." IDENT

eff           ::= "pure" | "fs.read" | "fs.write" | "stdio"
                | "net" | "process" | "clock" | "random" | "env" | "c"

expr          ::= quant_expr | iff_expr
quant_expr    ::= ("forall" | "exists") ws+ IDENT ws+ "in" ws+ add_expr (".." | "..<") add_expr ":" expr
iff_expr      ::= imp_expr ( "<==>" imp_expr )*
imp_expr      ::= or_expr  ( "==>" imp_expr )?        (* right-associative *)
or_expr       ::= and_expr ( "||"  and_expr )*
and_expr      ::= cmp_expr ( "&&"  cmp_expr )*
cmp_expr      ::= add_expr ( ("==" | "!=" | "<" | "<=" | ">" | ">=") add_expr )?
add_expr      ::= mul_expr ( ("+" | "-") mul_expr )*
mul_expr      ::= unary    ( ("*" | "/" | "%") unary )*
unary         ::= "!" unary
                | "-" unary
                | postfix
postfix       ::= primary ( ".len()" | ".is_finite()" | ".error" | "." IDENT "(" arg_list? ")" | "." IDENT | "[" expr "]" )*
arg_list      ::= expr ( "," expr )*
primary       ::= INT
                | FLOAT
                | STRING
                | "true" | "false" | "null"
                | "result"                (* allowed only in `ensures` *)
                | "old" "(" expr ")"      (* allowed in `ensures`, `invariant`, `assert`; rejected in `requires` *)
                | ENUM "." VARIANT
                | TYPE "." ("MIN" | "MAX")
                | IDENT "(" arg_list? ")" (* pure, total, loop-free helper call *)
                | IDENT
                | "(" expr ")"
```

### Clause Semantics & Examples

1. **`//@ requires <bool-expr>`** — Precondition assumed on entry to the function and **proved** at every call site (with actual arguments substituted for parameters).
   - Must not reference `result`.
   - Multiple `requires` lines are conjoined (`P1 && P2 && ...`).
   - Example:
     ```kova
     //@ requires b != 0
     //@ requires !(a == i64.MIN && b == -1)
     //@ ensures result == a / b
     fn safe_div(a: i64, b: i64) i64 {
         return a / b
     }
     ```

2. **`//@ ensures <bool-expr>`** — Postcondition **proved** at every `return` path of the function and **assumed** by callers after a call returns.
   - May reference parameters and `result` (the returned value, if the function returns a non-void value).
   - Multiple `ensures` lines are conjoined.
   - Example:
     ```kova
     //@ requires i < xs.len()
     //@ ensures result == xs[i]
     pub fn at(xs: []u32, i: usize) u32 {
         return xs[i]
     }
     ```

3. **`//@ assert <bool-expr>`** *(inside function body)* — Proved at the exact statement immediately following the comment (or at block end) under the current path condition, and then assumed for subsequent statements.
   - Example:
     ```kova
     //@ requires a <= 100
     //@ requires b <= 100
     //@ ensures result <= 200
     fn bounded_add(a: u32, b: u32) u32 {
         let s: u32 = a + b
         //@ assert s <= 200
         return s
     }
     ```

4. **Implication (`==>`) and Equivalence (`<==>`)**
   - Example:
     ```kova
     //@ ensures result >= a && result >= b
     //@ ensures (a >= b ==> result == a) && (b >= a ==> result == b)
     fn max_u32(a: u32, b: u32) u32 {
         if a >= b {
             return a
         }
         return b
     }
     ```

5. **Modular function calls**
   - When `caller` calls `callee(e1, e2)`:
     1. All safety VCs inside `e1`, `e2` are proved left-to-right.
     2. Every `requires` clause of `callee` (with params substituted by `e1`, `e2`) is proved as a VC at the call site.
     3. The return value is introduced as a fresh SMT symbol constrained by `callee`'s return type range AND every `ensures` clause of `callee`.
   - Example:
     ```kova
     //@ requires x <= 100
     //@ ensures result == x + 1
     fn inc(x: u32) u32 {
         return x + 1
     }

     //@ requires a <= 50
     //@ ensures result == a + 2
     fn inc2(a: u32) u32 {
         let b: u32 = inc(a)
         return inc(b)
     }
     ```

---

## 4. Verification Conditions Checked (Task 1.3 & 1.7)

Even functions with **zero `//@` annotations** are automatically checked for panic-freedom (SPARK/Ada model). Contracts are only required when safety depends on caller preconditions or to express functional postconditions.

For every function being verified, `kprove` checks:

| VC Kind | Condition Proved |
|---|---|
| `vacuous-requires` | Preconditions (`requires` + parameter type bounds) are **satisfiable** (`sat`), rejecting contradictory preconditions from which anything would vacuously follow |
| `bounds` | For `xs[i]`: `0 <= i && i < xs.len()` |
| `overflow` | For checked `+`, `-`, `*`, unary `-`: `min(T) <= math_val <= max(T)` |
| `div-zero` | For `/` and `%`: `rhs != 0` |
| `div-overflow` | For signed `/` only: `!(lhs == min(T) && rhs == -1)`; `min(T) % -1` is zero and cannot overflow |
| `shift-range` | For `<<` and `>>`: `0 <= rhs && rhs < bit_width(T)` |
| `convert-range` | For checked `T(x)`: `min(T) <= x <= max(T)` (and for `float -> int` casts, `x.is_finite()` plus exact representable range) |
| `null-deref` | For payload dereference of `?T`: value is proven non-`null` under current path condition |
| `err-deref` | For payload dereference of `T!E`: `val.error == null` under current path condition |
| `panic-unreachable` | For explicit `panic(...)`: current path condition is unsatisfiable (`false`) |
| `call-requires` | At every call `f(args...)`: `f`'s preconditions hold under current path condition |
| `assert` | At `//@ assert P`: `P` holds under current path condition |
| `ghost` | *(Zero runtime cost)* `//@ ghost let g = expr` introduces a specification-only variable (forbidding shadowing of program locals/ghosts); `//@ ghost g = expr` updates `g` across branches (merged with SMT `ite`) and loops (havoced per VIR `mod_ghosts` and constrained by loop `//@ invariant`s). Ghost variables are usable in `assert`, `invariant`, `decreases`, `use`, and `ensures`, and emit zero instructions in compiled binaries |
| `lemma-requires` | At `//@ use lem(args...)`: `lem` must be a pure, non-mutating, acyclic `//@ lemma` function; `lem`'s preconditions are proved at the use site, and its postconditions are then assumed under the active path condition (tracked in K3 `.kproof` closure, `kprove-fn-v6`, and `--affected`) |
| `ensures` | At every `return e`: function's postconditions hold with `result = e` |
| `loop-invariant-entry` | Loop `//@ invariant` holds on entering the loop |
| `loop-invariant-preserved` | Loop `//@ invariant` is preserved at end of body and before every `continue` |
| `decreases-nonneg` | Loop or recursive `fn` `//@ decreases` variant is `>= 0` on entry / each iteration / each recursive call |
| `decreases-strict` | Loop `//@ decreases` variant strictly decreases at end of body / `continue`, or recursive `fn` variant strictly decreases at each self-call (`decreases(args) < decreases_entry`) |
| `type-invariant` | Struct `//@ invariant` holds at every `StructLit`, `ZeroRecord`, `return`, outgoing call, and `mut` exit (boundary-checked so coupled multi-field mutations don't trip midway); assumed on entry parameters and call returns |
| `modifies-frame` | For `//@ modifies p.f1, p.f2`: every unlisted field `f` of `mut` struct `p` satisfies `p.f == old(p.f)` on all return/exit paths (and is automatically assumed by callers after the call!) |
| `equivalent` | For `//@ equivalent ref_fn`: loop-free function returns the exact same value as `ref_fn` on all inputs satisfying `requires` |
| `must-consume` | *(Zero-Z3)* Path-sensitive linear resource check on `//@ must_consume` structs: forbids leaks on early `return`, `try` error exits, loop `break`/`continue` (via `LinLoopFrame`), discarded return values, overwrites, double-consume, and tracks `match r.error` / `match opt` narrowing; terminal consumers declare `//@ consumes <param>` |
| `max-size` | *(Zero-Z3)* `sizeof(S) <= N` bytes from compiler layout |
| `no-alloc` | *(Zero-Z3)* Transitive call graph contains no heap-allocating std/C calls or string interpolation/format/clone |
| `effects` | *(Zero-Z3)* Transitive call graph uses only declared effects (`pure`, `fs.read`, `fs.write`, `stdio`, `net`, `process`, `clock`, `random`, `env`, `c`) |

## 5. Outcomes, Caching, Dual-Solver Pool, `--json`, `diff`, and `--mutate`

### Shared Cache, Batched Incremental SMT, Single-Flight Deduplication, Modular Fn-Cache & Daemonless Solver Pool (Stage 2 + Phase A + Stage 4)
- **Batched incremental SMT (`kprove/src/smt.kova`):** All uncached VCs of a function run inside a single incremental solver process via `(push 1)/(pop 1)` (`(set-option :incremental true)` emitted for cvc5; Z3 is incremental by default), preserving exact `R2-001` temporal fact prefixes for each VC and checking both solvers under `--solver=both`. Any non-`unsat` VC falls back to isolated individual `check_vc` solving so counterexample extraction and timeout handling stay identical.
- **VC verdict cache (`~/.cache/kprove/verdicts/` or `$KPROVE_CACHE_DIR`):** Content-addressed SHA-256 key (`kprove-smt-v4`) over solver mode (`z3`/`cvc5`/`both`) + exact `z3 --version` / `cvc5 --version` + normalized SMT script + queried model vars, plus batch verdict keys (`b_<batch_key>.v1`). Atomic writes via temp-file + POSIX `rename` (`write_cache_file_atomic`, avoiding per-file macOS APFS `F_FULLFSYNC` stalls while skipping `.tmp.*` entries during scans). Never caches `unknown`/timeouts.
- **Modular function-level proof cache (`~/.cache/kprove/fn_verdicts/`):** Content-addressed SHA-256 (`kprove-fn-v9` + `PROVER:direct-vir-v10`) over prover semantics + `kova_version` + `target` + `solver` + `timeout` + unit struct/enum/invariant/const digest + function source + `//@ decreases` / `//@ lemma` / `//@ ghost` / `//@ use` clauses + exhaustive IR-collected direct callees' and used lemmas' **signatures & contracts only** (disabling reuse on indirect/untracked calls, enabling modular proof reuse when a callee's or lemma's body changes while its contract holds), while transitively hashing the **full body** of any pure helper predicate inlined in contracts and any `//@ equivalent` target. Prover-engine upgrades bump `KPROVE_PROVER_SEMANTICS` (and `FN_CACHE_SCHEMA` when the cache schema changes) so pre-upgrade entries (`kprove-fn-v5` or older `direct-vir-v*`) never silently satisfy post-upgrade runs, while low-level `kprove-smt-v4` stays content-addressed by exact SMT script + solver versions and `.kproof` (`kprove-cert-v4`) requires the same exact prover semantics in producer and consumer (old certificates must be regenerated) (generic template rows `f.generic == true` are excluded from `.kproof` elision certs so only concrete compiled functions are certified). Zero-Z3 static checks (`no_alloc`, `effects`, `must_consume`) ALWAYS execute live before consulting `fn_verdicts/`. Caches only `PROVED (ok)`.
- **Cross-agent single-flight deduplication (`~/.cache/kprove/inflight/sf-00..ff.lock`):** 256 persistent lock stripes (zero unlink race, strict outer-to-inner lock order `inflight -> slots` preventing deadlocks). When 6–12 concurrent agents hit the same cold VC simultaneously, 1 solves it and all waiters immediately read the atomic verdict on lock release (`0` duplicate solver runs).
- **Cache budget (`KPROVE_CACHE_MIB`, default `256` MiB; `KPROVE_CACHE_MAX_FILES`, default `8192`; `0` = unlimited):** Accounts real filesystem allocation (`du -sk` + 4 KiB blocks), pruning oldest entries in bounded O(N log N) sweeps back to 75% of cap. Bypass all caches cleanly with `--no-cache`.
- **Dual-solver verification (`--solver=z3|cvc5|both`):** Default `z3` (`5.5.0`); `--solver=cvc5` runs `cvc5` (`1.5.0`, `--lang=smt2 --tlimit=<ms>`); `--solver=both` runs **both** Z3 and cvc5 independently on every VC and fails with `UNKNOWN [SOLVER_DISAGREEMENT]` if the two solvers ever disagree.
- **Concurrency pool (`~/.cache/kprove/slots/`):** Daemonless `KPROVE_Z3_SLOTS` slot pool (default `6`) shared by both Z3 and cvc5 via non-blocking `fs::Lock.open` probe + strictly bounded blocking wait (never bypassing the permit cap on timeout — returns `UNKNOWN`), plus `-memory:512` per Z3 process so 12–16+ parallel agents cannot exhaust RAM or CPU cores.

Each function yields one of five outcomes (file/project status is the worst across all verified functions):

| Outcome | Meaning | Exit Code |
|---|---|---:|
| `proved` | `requires` is satisfiable AND every VC returned `unsat` from the active solver(s) within timeout | `0` |
| `refuted` | Contradictory `requires` (`vacuous-requires`), linear resource leak (`must-consume`), static violation, OR at least one VC returned `sat` with concrete counterexample | `1` |
| `unknown` | Solver returned `unknown`, timed out, crashed, or Z3 and cvc5 disagreed (NEVER treated as proved!) | `2` |
| `unsupported` | Function uses a construct outside the SMT subset (names exact construct and line) | `3` |
| `error` | Invalid/unattached `//@` contract, parse error, or Kova typecheck error | `4` |
| `contract-regression` | (`kprove diff` only) New version strengthened `requires` or weakened `ensures` | `5` |
| `mutant-survived` | (`kprove --mutate` only) At least one code mutant still proved under the function's contract | `6` |

### CLI Modes
- `kprove [--package [dir]] [--affected=f1,f2] [--solver=z3|cvc5|both] [--summary] [--stats] [--timeout=5] [--no-cache] [--json] [--dump-smt] [--dump-vir] [--audit-callers] <file.kova>...` — verify single files or whole `kova.toml` packages in one compiler pass (`--package`); `--dump-vir` lowers every function/lemma into explicit Typed CFG VIR (`VirFunction` / `VirBlock`) and prints blocks, instructions, terminators, `mod_locals`, `mod_ghosts`, and `use_lemma` nodes; `--affected=<csv>` restricts verification to functions in changed files plus conservative reverse callers, lemma users, and struct/const/predicate users (automatically refuses `--emit-proof-cert` if any function is skipped); `--summary` prints unified `COVERAGE`, `--stats` prints timing & cache/single-flight telemetry (`total_ms`, `load_ms`, `verify_ms`, `fn_cache_hits`, `inflight_waits`, `solver_runs`, `cache_kib`, always included in `--json` `"stats"`).
- `kprove --mutate [--fn=<name>] [--max-mutants=N] [--solver=z3|cvc5|both] [--json] <file.kova>` — in-memory contract strength auditor (zero temp files on disk): mutates operators/booleans inside every baseline-PROVED function carrying `//@ ensures` or `//@ assert` (optionally scoped to one function via `--fn=<name>`) and verifies that the contract kills each mutant (exit `0` on 100% kill score, exit `6` if any mutant survives).
- `kprove --emit-proof-cert=<out.kproof> [--package [dir] | <file.kova>...]` — emit a SHA-256-sealed Stage 4 proof certificate (`kprove-cert-v4`: `@meta` compiler/target/solver/exact `prover_semantics` and `dep_count` bindings + sorted canonical `@dep` transitive `.kova`/`kova.toml`/`c.h` manifest + per-function entries) strictly for closed SMT-proved functions (`vc_kind == "ok"`, every transitive user callee and `//@ use` lemma across root/dependency files also proved, and private helpers closed against open external `pub`/`export` preconditions), consumed by `KOVA_PROVED_CERT=<out.kproof> kova_proved build --release` (which rejects `v1`/`v2`/`v3`, legacy or mismatched `v4` prover semantics, and enforces exact set membership). Refuses to emit if any `refuted`, `unknown`, or `error` verdict occurs.
- `kprove --emit-tests=<out.test.kova> [--seed=<u64>|--replay=<u64>] <file.kova>` — generate runnable property tests from `//@ requires`/`ensures`/`equivalent` contracts with native Kova deterministic counterexample shrinking (up to 64 rounds across unsigned/signed integers, strings, optionals, and slices, printing exact minimal counterexamples and `--replay=<seed>` reproduction commands), exact widened `i64` arithmetic for narrow integers, `requires`-guided boundary sampling, explicit `NO_SAMPLES` detection, and strict nonzero exit `3` if 0 tests generated or any assertion is untranslatable (automated by `kprove/run_diff_test.sh [--seed=N|--replay=N|--skip-smt]`).
- `kprove diff [--timeout=5] [--no-cache] [--json] <old.kova> <new.kova>` — lists every changed/added/removed contract separately from code changes, compares cross-unit canonical type signatures (independent of local `type_raw` IDs and sensitive to SIMD lane element types such as `u32x4` vs `i32x4`, struct/enum fields, and value↔`mut` mode), catches dropped `no_alloc`/`no_panic`/`effects`/`consumes` guarantees, and checks via SMT with separate pre/post SSA state for `mut` parameters that `old_requires ==> new_requires` and `old_requires && new_ensures ==> old_ensures`.

### Text Diagnostic Format (Task 1.5)
Every failure prints file, line, function name, VC kind, exact condition, and concrete parameter values from Z3's model so an agent can fix the bug in one turn:

```text
REFUTED src/math.kova:12:12 in fn safe_div [div-zero]
  condition: b != 0
  counterexample:
    a = 0
    b = 0
```
