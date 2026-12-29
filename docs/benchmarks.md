# Kova Next benchmark notes

The [README](../README.md#benchmarks) answers one question: how long does it take to build and test a small native module after an edit? This page gives the workload, samples and counterexamples. A cached test, a full application relink and a formal proof measure different things.

## Matched build and test fixture

The [December 28, 2026 v2 run](../bench/results/DX-NEXT-RUST-2026-12-28-v2-raw.json) compared the Next compiler at `6742e9ffb2fc18d9cb83fc953e865a3ece2c3957` with Rust/Cargo 1.97.1 on an Apple M3 Max running macOS ARM64. The [fixture generator](../bench/gen_multi.py) produces equivalent 20-module programs, one hundred tests and a one-line edit to the same module. Release outputs matched. No SMT solver or proof certificate participated. The machine was doing other work: these are observations on this revision and fixture, not estimates of idle-host performance.

### One worktree

Milliseconds of wall time; median **[min, max]** over three timed invocations after one warm-up, rounded to one decimal. The actual command lines, individual runs, hardware and compiler hash are in the raw JSON above.

| Operation | Kova Next | Rust |
| --- | ---: | ---: |
| Cold release | 54.0 [54.0, 55.2] | 606.0 [604.0, 651.3] |
| Release after an edit | 48.1 [43.5, 49.5] | 236.3 [231.9, 238.1] |
| Test command after an edit | 26.6 [26.2, 29.2] | 678.0 [650.8, 683.6] |
| Selected module's test command after an edit | 27.8 [27.3, 30.1] | 697.0 [622.3, 711.6] |
| Test command without changes | 14.9 [14.3, 15.1] | 41.3 [39.9, 41.7] |

- **Cold:** fresh outputs, `kova build --release --no-cache` versus a clean Cargo release build with `CARGO_INCREMENTAL=0`. After priming, Rust used `CARGO_INCREMENTAL=1` for edit builds and test runs.
- **Tests:** both languages passed an uncached 100-test control. On the edit Kova ran 5/100 and reused 95; when filtering the module it ran 2/5 and reused 3. Cargo executed every selected test body. This compares waiting time with each tool's normal cache, not the throughput of identical executions.
- **Artifacts:** stripped single release binaries were 246.3 KiB (Kova) and 398.7 KiB (Rust). After release and a complete test run, allocated output and caches were 632 KiB and 23,036 KiB, respectively. Neither number includes the source checkout or installed tools.
- **Repeat the test loop:** use [the benchmark driver](../bench/run.sh) with `--incremental-only`, `BENCH_INC_RUNS=3`, `BENCH_INC_WARMUP=1`, `CARGO_INCREMENTAL=1`, and the tested Next compiler selected as `kova` on PATH. The build-only measurement uses the same generator, with formatting outside the timer; see `method` in the raw file.

### Six simultaneous worktrees

Each worker built release and ran tests, with its own semantic edit. Kova used six local outputs and a shared cache; Rust used six separate Cargo targets and a small shared Cargo home. Each row is **one wave per tool**, not a latency distribution.

| Wave | Next wall time | Rust wall time | Next sampled peak sum RSS | Rust sampled peak sum RSS |
| --- | ---: | ---: | ---: | ---: |
| Cold | 242 ms | 4,550 ms | 393 MiB | 1,138 MiB |
| Warm, no changes | 94 ms | 166 ms | 195 MiB | 51 MiB |
| Warm, six divergent edits | 121 ms | 3,680 ms | 196 MiB | 1,088 MiB |

After the last wave, Kova retained 1.85 MiB (six 252 KiB outputs plus 384 KiB of shared cache); Rust retained 173.73 MiB (six 29,640 KiB targets plus 56 KiB of Cargo home). Disk is allocated space, not logical file sizes. The RSS column sums simultaneous process-group samples; shared pages can count twice and short peaks can be missed. Rust used less sampled memory in the no-change wave. Even on this fixture, the relative results depend on which operation and resource you care about.

## Other recorded experiments

| Study | What it tells you | Boundary |
| --- | --- | --- |
| [Earlier matched Next/Rust run](../bench/results/DX-NEXT-RUST-2026-12-28-raw.json) | Earlier compiler build, individual invocations, RSS and worktree output. | Predates the zero-copy runtime-loading fix in v2. Don't combine the two sets of timings. |
| [1–10 worktrees and three runtime kernels](../bench/results/WORKTREE-SCALE-REPORT.md) · [samples](../bench/results/worktree-scale-raw.json) | Five repetitions of a native pilot. At 10 workers the per-worker P95 was 56.3 ms for affected core tests and 86.3 ms for affected proof. SIMD dot, SIMD sum and one tight loop are reported separately for Next and Rust. | The 82.2 MiB peak disk is for checkout + compiler/proof caches in the test/proof scenario, not ten full release builds. Three kernels don't establish language-wide runtime parity. |
| [Direct VIR A/B](../bench/results/stage6-vir-ab-full.json) · [engineering record](../LANG-PLAN.md) | Within Next: the verifier's own cold build median moved from 7.10 s to 6.64 s (five runs); the verifier binary grew 0.06%. | Pre-change `5076129` vs the recorded Direct VIR candidate, later landed at `adb8a59`. This is not a stock Kova or Rust comparison. |
| [Rust hybrid pilot](../bench/results/AQ-HYBRID-PILOT-REPORT.md) · [samples](../bench/results/aq-hybrid-pilot-raw.json) | About 60 ms for one module's standalone edit, test and affected proof. A Kova edit that required a Cargo relink and integration oracle took about 13 s. | The report's 22 s Rust baseline is a different full integration workload with incremental compilation disabled, not a like-for-like speedup. |
| [Stage 0 baseline](../bench/results/STAGE0-REPORT.md) · [cold samples](../bench/results/compile_cold.json) | Historical **stock upstream Kova**, not Next. | Predates the changes in this fork. Don't attribute the numbers to Next. |
| [ARM64 profiling](../bench/results/M3-MAX-PROFILE-REPORT.md) · [raw counters](../bench/results/m3-max-profile-raw.json) | Processor-specific instruction and memory-locality experiments. | Microbenchmarks on Apple M3 Max, not end-to-end application latency. |

For a comparison on your own code, pin both compilers, use equivalent inputs and outputs, record the test bodies actually executed and report host load and cache policy alongside the raw timings. Do not mix artifact-only disk figures with whole checkouts or compare a standalone edit to a full application relink.
