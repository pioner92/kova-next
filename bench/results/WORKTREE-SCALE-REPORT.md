# Parallel Git Worktree Scaling & Performance Budgets Report (B6)

- **Generated (UTC):** `2026-12-28T12:29:36.565747+00:00`
- **Platform:** `Darwin-arm64` | **Repetitions:** `5` | **Run nonce:** `836853186`
- **Methodology:** Independent divergent edits across all 5 `aq_pilot/core` modules per worker/rep; 100% per-worktree cached vs `--no-cache` soundness oracle; negative contract-refutation control per series; non-zero executed-test postcondition; physical APFS block accounting (`du -sk`); raw JSON in `bench/results/worktree-scale-raw.json`.

## 1. Performance Budgets Gate

| Metric | Actual | Budget | Status |
|---|---:|---:|:---:|
| Edit -> affected core tests P95 (1 wt) | **26.8 ms** | <= 100.0 ms | **PASS** |
| Warm proof P95 (1 wt) | **23.1 ms** | <= 150.0 ms | **PASS** |
| 10 parallel divergent core edits P95/agent | **44.8 ms** | <= 250.0 ms | **PASS** |
| Changed proof (--affected) @ 10 wt P95 | **61.25 ms** | <= 1000.0 ms | **PASS** |
| Cold core release build P95 | **125.53 ms** | <= 200.0 ms | **PASS** |
| Warm pilot release build P95 | **389.11 ms** | <= 1000.0 ms | **PASS** |
| Full pilot integration @ 10 wt P95 | **2623.39 ms** | <= 5000.0 ms | **PASS** |
| Total physical disk (all caches + artifacts @ 10 wt) | **80.6 MiB** | <= 5120.0 MiB | **PASS** |
| Runtime geomean vs Rust -O3 (kova_proved cert-v3) | **0.992 x** | <= 1.1 x | **PASS** |

## 2. Worktree Scaling Matrix (Per-Agent P50 / P95 / P99)

| N | Cold `kprove` wall (solver / waits) | Incr `kova test` P50 / P95 / P99 | Warm `kprove` P50 / P95 | Changed `--affected` P50 / P95 / P99 | Full pilot integration P50 / P95 | Physical Disk (`wt` + `out` + `kova` + `kprove`) | Peak RSS | Oracle / Neg |
|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| **1** | 0.72 s (`56` / `0`) | 25.94 / **26.8** / 26.8 ms | 22.06 / **23.1** ms | 43.81 / **53.58** / 53.58 ms | 638.39 / **841.49** ms | **12.4 MiB** (7.3+0.0+1.7+3.4) | 59.1 MiB | PASS / PASS |
| **2** | 0.74 s (`56` / `592`) | 26.97 / **35.31** / 35.31 ms | 24.7 / **25.84** ms | 34.15 / **41.41** / 41.41 ms | 860.72 / **1115.72** ms | **19.9 MiB** (14.6+0.0+1.7+3.6) | 59.3 MiB | PASS / PASS |
| **6** | 0.79 s (`56` / `2960`) | 31.52 / **60.07** / 60.66 ms | 32.26 / **35.76** ms | 42.08 / **52.47** / 56.9 ms | 1332.7 / **2003.86** ms | **50.5 MiB** (43.8+0.0+1.8+5.0) | 59.0 MiB | PASS / PASS |
| **8** | 0.81 s (`56` / `4144`) | 33.97 / **41.77** / 42.81 ms | 31.85 / **37.98** ms | 44.0 / **52.77** / 59.38 ms | 1594.81 / **2238.59** ms | **65.7 MiB** (58.3+0.0+1.8+5.6) | 59.6 MiB | PASS / PASS |
| **10** | 0.83 s (`56` / `5328`) | 38.99 / **44.8** / 46.13 ms | 34.78 / **41.46** ms | 48.47 / **61.25** / 67.24 ms | 1755.08 / **2623.39** ms | **80.6 MiB** (72.9+0.0+1.8+5.9) | 59.8 MiB | PASS / PASS |

## 3. Single-Tree Release Builds

- **Cold core release (`rust_bridge/kova_ffi` -> `.a` + `.dylib` + `.h`):** P50=`119.17 ms`, P95=**`125.53 ms`**, P99=`125.53 ms` (peak RSS `35.8 MiB`)
- **Warm pilot release (`aq_pilot` SQLite + yyjson + HTTP/1.1 after 1-line edit):** P50=`380.56 ms`, P95=**`389.11 ms`**, P99=`389.11 ms` (peak RSS `61.6 MiB`)

## 4. Runtime vs Rust `-O3` (`kova_proved` + `kprove-cert-v3`)

| Workload | `kova_proved` median | Rust `-O3` median | Ratio | Bit-Exact Parity |
|---|---:|---:|---:|:---:|
| `dot_simd_1M_x60` | 11.75 ms | 10.54 ms | **1.115x** | PASS |
| `sum_simd_1M_x60` | 8.1 ms | 9.39 ms | **0.863x** | PASS |
| `tightloop_1M` | 146.56 ms | 144.34 ms | **1.015x** | PASS |

- **Geometric mean vs Rust `-O3`:** **`0.992x`** (budget `<= 1.10x`)
