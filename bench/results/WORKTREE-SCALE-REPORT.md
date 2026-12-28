# Parallel Git Worktree Scaling & Performance Budgets Report (B6)

- **Generated (UTC):** `2026-12-28T13:07:55.695406+00:00`
- **Platform:** `Darwin-arm64` | **Repetitions:** `5` | **Run nonce:** `363806130`
- **Methodology:** Independent divergent edits across all 5 `aq_pilot/core` modules per worker/rep; 100% per-worktree cached vs `--no-cache` soundness oracle; negative contract-refutation control per series; executed-test manifest on BOTH core and full pilot integration runs; active-phase peak physical APFS block accounting (`du -sk` before cleanup); strict full-token semantic parity oracle vs Rust `-O3`; isolated per-run worktree cleanup (no repo-wide `git worktree prune`); raw JSON in `bench/results/worktree-scale-raw.json`.

## 1. Performance Budgets Gate

| Metric | Actual | Budget | Status |
|---|---:|---:|:---:|
| Edit -> affected core tests P95 (1 wt) | **29.8 ms** | <= 100.0 ms | **PASS** |
| Warm proof P95 (1 wt) | **27.28 ms** | <= 150.0 ms | **PASS** |
| 10 parallel divergent core edits P95/agent | **56.34 ms** | <= 250.0 ms | **PASS** |
| Changed proof (--affected) @ 10 wt P95 | **86.25 ms** | <= 1000.0 ms | **PASS** |
| Cold core release build P95 | **129.28 ms** | <= 200.0 ms | **PASS** |
| Warm pilot release build P95 | **444.69 ms** | <= 1000.0 ms | **PASS** |
| Full pilot integration @ 10 wt P95 | **3280.05 ms** | <= 5000.0 ms | **PASS** |
| Peak active physical disk (all caches + artifacts @ 10 wt) | **82.2 MiB** | <= 5120.0 MiB | **PASS** |
| Runtime geomean vs Rust -O3 (kova_proved cert-v4) | **0.965 x** | <= 1.1 x | **PASS** |

## 2. Worktree Scaling Matrix (Per-Agent P50 / P95 / P99)

| N | Cold `kprove` wall (solver / waits) | Incr `kova test` P50 / P95 / P99 (exec) | Warm `kprove` P50 / P95 | Changed `--affected` P50 / P95 / P99 | Full pilot integration P50 / P95 (exec) | Peak Active Disk (`wt` + `out` + `kova` + `kprove`) | Peak RSS | Oracle / Neg |
|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| **1** | 0.79 s (`56` / `0`) | 27.29 / **29.8** / 29.8 ms (`5`) | 25.46 / **27.28** ms | 44.82 / **50.78** / 50.78 ms | 809.54 / **1035.96** ms (`45`) | **12.9 MiB** (7.4+0.0+1.8+3.6) | 67.0 MiB | PASS / PASS |
| **2** | 0.80 s (`56` / `666`) | 28.21 / **32.77** / 32.77 ms (`10`) | 27.19 / **34.17** ms | 42.74 / **55.98** / 55.98 ms | 1010.54 / **1321.46** ms (`105`) | **20.5 MiB** (14.8+0.0+1.8+3.8) | 68.4 MiB | PASS / PASS |
| **6** | 0.86 s (`56` / `3330`) | 37.0 / **45.81** / 47.44 ms (`31`) | 32.9 / **38.64** ms | 50.48 / **68.37** / 75.97 ms | 1681.76 / **2427.61** ms (`171`) | **51.6 MiB** (44.5+0.0+1.9+5.2) | 68.4 MiB | PASS / PASS |
| **8** | 0.84 s (`56` / `4662`) | 34.18 / **45.41** / 49.58 ms (`42`) | 32.05 / **36.26** ms | 51.35 / **65.73** / 72.0 ms | 1623.37 / **2593.19** ms (`234`) | **67.0 MiB** (59.3+0.0+1.9+5.8) | 68.6 MiB | PASS / PASS |
| **10** | 0.88 s (`56` / `5994`) | 39.65 / **56.34** / 60.58 ms (`52`) | 36.11 / **45.22** ms | 59.35 / **86.25** / 92.82 ms | 2049.02 / **3280.05** ms (`288`) | **82.2 MiB** (74.1+0.0+1.9+6.1) | 68.6 MiB | PASS / PASS |

## 3. Single-Tree Release Builds

- **Cold core release (`rust_bridge/kova_ffi` -> `.a` + `.dylib` + `.h`):** P50=`122.31 ms`, P95=**`129.28 ms`**, P99=`129.28 ms` (peak RSS `36.0 MiB`)
- **Warm pilot release (`aq_pilot` SQLite + yyjson + HTTP/1.1 after 1-line edit):** P50=`424.46 ms`, P95=**`444.69 ms`**, P99=`444.69 ms` (peak RSS `69.9 MiB`)

## 4. Runtime vs Rust `-O3` (`kova_proved` + `kprove-cert-v4`)

| Workload | `kova_proved` median | Rust `-O3` median | Ratio | Full-Token Semantic Parity |
|---|---:|---:|---:|:---:|
| `dot_simd_1M_x60` | 11.23 ms | 11.96 ms | **0.939x** | PASS |
| `sum_simd_1M_x60` | 9.1 ms | 9.36 ms | **0.972x** | PASS |
| `tightloop_1M` | 146.73 ms | 149.03 ms | **0.985x** | PASS |

- **Geometric mean vs Rust `-O3`:** **`0.965x`** (budget `<= 1.10x`)
