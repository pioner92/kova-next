# Stage 0 (PoC) Results — Kova 0.3.1 vs Rust 1.97.1

Date: 2026-12-28
Host: macOS 26.6.2 (Apple Silicon `arm64`)

## Versions (Task 0.1)

- `kova`: `0.3.1 (commit cf2205dfa6ee)`
- `rustc` / `cargo`: `1.97.1 (8bab26f4f 2026-07-14)`
- `z3`: `5.5.0 (64 bit)`
- `hyperfine`: `2.0.0`

## Early Kill-Checks (Tasks 0.2, 0.3, 0.4)

| Check | Result | Key Findings |
|---|---|---|
| **0.2** `kova test` & `--sanitize` on macOS ARM64 | **PASS** | Both `kova test` and `kova test --sanitize` pass cleanly on `bench/kova` (including `jsonl` and `tightloop`). |
| **0.3** `//@` under `kova check` formatter | **PASS** | Zero diff across two `kova check` runs even when the formatter actively rewrites messy code. Preserves `//@` above `pub fn`, private `fn`, multiple consecutive lines, >120-char lines (no wrapping), inside bodies, and before/inside `for` loops. |
| **0.4** External `kova_compiler` + `libkova_cread.a` | **PASS** | `kprove_probe` added `kova_compiler@0.3.1` via `kova add` (BLAKE3-pinned Git dep), linked pinned `vendor/cread/macos-arm64/libkova_cread.a` via `LIBRARY_PATH`/`CPATH`. **Key architectural findings:** (1) `lexer::tokenize` directly exposes `comments: List<Comment>` with exact byte spans; (2) `kova_compiler::checked` is the full typed HIR (`Module`, `Function`, `Body`, `Stmt`, `Type`) while `mir` is low-level machine IR — `kprove` should verify `checked`, not raw `ast` or `mir`; (3) compiled `kprove_probe` runs lex+parse+typecheck in **7.2 ms / 29.7 MiB** (rebuilding `kprove_probe` itself during dev takes **4.46 s / 926 MiB** due to `kova_compiler` size). |

## Runtime Performance (Task 0.5–0.6, `hyperfine --shell=none --warmup 3 --runs 12`)

All implementations verified byte-for-byte identical on 500,000 JSONL lines (45.73 MiB) and 1,000,000 `u64` elements.

| Benchmark | Kova (`checks=true`, default) | Kova (`checks=false`, safe-input ceiling only) | Rust (`--release`) | Kova / Rust (default) | Kova (`checks=false`) / Rust | Check-elimination ceiling |
|---|---:|---:|---:|---:|---:|---:|
| **JSONL (identical FNV open-addressing table)** | `93.6 ± 5.7 ms` | `78.7 ± 6.0 ms` | `77.8 ± 10.0 ms` | **1.20×** (PASS ≤1.25×) | **1.01×** | **-16.0%** |
| **JSONL (std `Map` vs `HashMap`)** | `112.0 ± 15.3 ms` | `84.6 ± 9.6 ms` | `79.5 ± 7.2 ms` (SipHash) / `79.9 ± 4.3 ms` (FNV) | **1.41×** (FAIL >1.25×) | **1.06×** | **-24.4%** |
| **Tightloop (1M heapsort + 16× sliding window)** | `286.6 ± 22.6 ms` | `187.9 ± 22.5 ms` | `183.9 ± 26.1 ms` | **1.56×** (FAIL >1.25×) | **1.02×** | **-34.4%** |

### Critical Runtime Finding
Kova's custom ARM64 backend without LLVM achieves **1.01×–1.06× of LLVM `-O3`** once check overhead is removed. Virtually the entire runtime deficit (`1.20×` / `1.41×` / `1.56×`) comes from uneliminated bounds and integer-overflow checks kept in release builds. This simultaneously:
1. Causes `tightloop` (`1.56×`) and `jsonl-std` (`1.41×`) to **miss** the pre-committed `≤ 1.25×` runtime gate for unmodified Kova; and
2. Proves the **Stage 4 check-elimination hypothesis** has a massive ceiling (**16%–34%**, well above the 10% fork trigger).

## Peak Runtime Memory (`/usr/bin/time -l`)

| Workload | Kova Peak RSS | Rust Peak RSS |
|---|---:|---:|
| `jsonl-table` (45.73 MiB input) | `47.67 MiB` | `47.38 MiB` |
| `tightloop` (1M `u64`) | `9.22 MiB` | `9.20 MiB` |

## Stripped Binary Sizes (metric, not hard gate)

| Binary | Kova `--release` | Rust `--release` | Rust `release-size` (`opt-level="z"`, LTO) |
|---|---:|---:|---:|
| `bench` | **198.1 KiB** | 383.5 KiB | 312.0 KiB |
| `multi` (20 modules) | **246.3 KiB** | 398.7 KiB | 295.7 KiB |

## Build, Edit+Test, and 8-Worktree Scaling (20 modules, ~3.1–3.5k LOC, 100 unit tests)

| Metric | Kova | Rust | Speedup / Ratio |
|---|---:|---:|---:|
| **Cold release build** (5 runs, median / mean) | `58.3 ms` (`58.1 ± 5.9 ms`), `32.5 MiB` RSS | `627.6 ms` median (`1386.5 ms` mean w/ 1st-run outlier), `154.5 MiB` RSS | **10.8× faster** (median), **4.8× less RAM** |
| **Unique semantic 1-line edit in `m10` + test all 100** (10 runs) | `32.7 ± 7.8 ms` (`26.7 MiB` RSS; 5 affected tests run, 95 cached) | `755.5 ± 101.0 ms` (`138.4 MiB` RSS) | **23.1× faster** (PASS ≥5×) |
| **Unique semantic 1-line edit in `m10` + test `m10` only** (10 runs) | `32.3 ± 7.7 ms` (`25.1 MiB` RSS) | `741.0 ± 95.5 ms` (`138.9 MiB` RSS) | **22.9× faster** (PASS ≥5×) |
| **8 parallel git worktrees — `test` (all 800 tests)** | `0.23 s`, **0.38 MiB** total (shared cache) | `3.92 s`, **95.98 MiB** (8× `target/`) / `0.94 s`, **11.20 MiB** (shared `CARGO_TARGET_DIR`) | **17× faster / 256× less disk** (vs separate) or **4.1× faster / 30× less disk** (vs shared) |
| **8 parallel git worktrees — `+ release build`** | `0.14 s`, **2.34 MiB** total | `1.44 s`, **103.92 MiB** (8× `target/`) | **10.3× faster / 44× less disk** |

## Agent DX Notes (Task 0.5)

- Wrote ~650 hand-crafted LOC (`probe`, `kprove_probe`, `jsonl`, `tightloop`, `main`, tests) + 3,121-LOC 20-module project.
- Total compiler errors hit from Rust/general habits: **3** (`10u32` literal suffix, `testing::assert` vs `expect`, `for true {` vs `for {`). Every error gave an exact `fix:`.
- One workflow quirk to remember for coding agents: dev `kova check`/`kova run` edits files in place (`formatted` and `typed`, inserting missing local type annotations). Agents doing exact text-patch edits right after `kova run` must re-read the file or write explicit local type annotations upfront.
- `kova doc --list` and `kova doc <topic>#<section>` worked reliably as a self-contained reference.

## Stage 0 Gate Verdict

- **Build / Edit+Test / Worktree Disk (≥5×):** **STRONG PASS** (23× faster edit+test, 10.8× faster cold release, 30–256× less disk across 8 worktrees).
- **Correctness / Sanitizer / `//@` / `kova_compiler` (0.2–0.4):** **PASS** (zero miscompilations; `checked` HIR + `lexer::Comment` work out of the box at 7.2 ms).
- **Agent DX:** **PASS** (low friction, actionable diagnostics).
- **Runtime (≤1.25× on both benchmarks with default `checks=true`):** **MIXED / CONDITIONAL FAIL** — `jsonl-table` passes (**1.20×**), while `tightloop` (**1.56×**) and `jsonl-std` (**1.41×**) exceed `1.25×` strictly due to uneliminated runtime checks (`checks=false` hits **1.01×–1.06×** of Rust!).

**Decision needed before Stage 1:** Proceed to Stage 1 (`kprove`) accepting that unmodified Kova sits at `1.20–1.56×` on check-heavy loops (with a proven 16–34% ceiling if proven checks are later removed in Stage 4), OR stop strictly on the pre-committed `≤ 1.25×` gate and invest in Rust + Verus.

## M3 Max NEON `std::simd` Follow-Up (1,000,003 `u32` × 60 passes, L2-hot)

Measured on Apple M3 Max (10 P-cores, 4 E-cores, 128-bit NEON, 128-byte cache line), `hyperfine --shell=none --warmup 3 --runs 12`, byte-for-byte identical outputs:

| Workload | Kova scalar (`checks=true`) | Kova `std::simd` (`checks=true`) | Kova `std::simd` (`checks=false` ceiling) | Rust `-O3` (auto-NEON) | C `clang -O3 -mcpu=apple-m3` |
|---|---:|---:|---:|---:|---:|
| **Wrapping sum (`u32`)** | `22.2 ms` (`2.85×`) | `14.6 ms` (`1.87×`) | **`9.2 ms` (`1.18×`)** | `7.8 ms` | `4.7 ms` |
| **Dot product (`u32`)** | `29.3 ms` (`3.02×`) | `22.3 ms` (`2.30×`) | **`9.8 ms` (`1.01×`)** | `9.7 ms` | `4.7 ms` |

**Takeaway:** Manual `std::simd` alone with `checks=true` loses 37% (`sum`) to 56% (`dot`) of its speed to slice/load bounds checks inside the vector loop. Once those checks are eliminated (`checks=false` ceiling), Kova's manual NEON matches Rust `-O3` (`1.01×–1.18×`) — validating that `std::simd` + proven check elimination (or `import c` for extreme kernels) avoids needing a custom auto-vectorizer (`peak`).
