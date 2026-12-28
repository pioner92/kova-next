=== Parallel Git Worktree Scaling Benchmark ===
Repo:        /Users/alex/Documents/lang
Kova:        kova 0.3.1 (commit cf2205dfa6ee)
kprove:      /Users/alex/Documents/lang/kprove/kova-out/release/kprove (stats=1)
Counts:      1 3 6 12
Overlay:     syncing dirty working-tree aq_pilot/ & libs/ into worktrees

--- Series N=1 parallel worktree(s) ---
  [1] Cold parallel kprove (aq_core):      12.50 s  (vcs=580 cached=36 solver_runs=558 inflight_waits=0 fn_hits=0)
  [2] Incr 1-fn edit (aq_core):           kova test=43 ms, kprove=208 ms, soundness=PASS (cached=574/580 solver_runs=6 fn_hits=44)
  [3] Warm parallel aq_pilot + kprove:    kova test=835 ms (13 passed, 5 cached), kprove=41 ms (cached=580/580 solver_runs=0 fn_hits=45)
  [4] Disk footprint:                     total=11.0 MiB (worktrees=6.9 MiB, kova_cache=1.7 MiB, kprove_cache=2.4 MiB)

--- Series N=3 parallel worktree(s) ---
  [1] Cold parallel kprove (aq_core):      13.24 s  (vcs=1740 cached=1224 solver_runs=558 inflight_waits=1116 fn_hits=0)
  [2] Incr 1-fn edit (aq_core):           kova test=47 ms, kprove=293 ms, soundness=PASS (cached=1722/1740 solver_runs=18 fn_hits=132)
  [3] Warm parallel aq_pilot + kprove:    kova test=1.33 s (39 passed, 15 cached), kprove=46 ms (cached=1740/1740 solver_runs=0 fn_hits=135)
  [4] Disk footprint:                     total=24.8 MiB (worktrees=20.7 MiB, kova_cache=1.7 MiB, kprove_cache=2.4 MiB)

--- Series N=6 parallel worktree(s) ---
  [1] Cold parallel kprove (aq_core):      14.37 s  (vcs=3480 cached=3006 solver_runs=558 inflight_waits=2790 fn_hits=0)
  [2] Incr 1-fn edit (aq_core):           kova test=54 ms, kprove=441 ms, soundness=PASS (cached=3444/3480 solver_runs=36 fn_hits=264)
  [3] Warm parallel aq_pilot + kprove:    kova test=1.86 s (78 passed, 30 cached), kprove=52 ms (cached=3480/3480 solver_runs=0 fn_hits=270)
  [4] Disk footprint:                     total=45.6 MiB (worktrees=41.4 MiB, kova_cache=1.7 MiB, kprove_cache=2.5 MiB)

--- Series N=12 parallel worktree(s) ---
  [1] Cold parallel kprove (aq_core):      15.46 s  (vcs=6960 cached=6570 solver_runs=558 inflight_waits=6011 fn_hits=7)
  [2] Incr 1-fn edit (aq_core):           kova test=63 ms, kprove=797 ms, soundness=PASS (cached=6888/6960 solver_runs=72 fn_hits=528)
  [3] Warm parallel aq_pilot + kprove:    kova test=3.24 s (156 passed, 60 cached), kprove=65 ms (cached=6960/6960 solver_runs=0 fn_hits=540)
  [4] Disk footprint:                     total=87.2 MiB (worktrees=82.8 MiB, kova_cache=1.8 MiB, kprove_cache=2.7 MiB)

### Parallel Worktree Scaling Summary

| Worktrees | Cold `kprove` (`aq_core`) | Cold Stats (`solver` / `waits` / `cached`) | Incr `kova test` (`aq_core`) | Incr `kprove` (`aq_core`) | Soundness | Warm `kova test` (`aq_pilot`) | Warm `kprove` (`aq_core`) | Total Disk (`wt` + `kova` + `kprove`) |
|---:|---:|:---|---:|---:|:---:|---:|---:|---:|
| **1** | 12.50 s | `558 / 0 / 36/580` | 43 ms | 208 ms | **PASS** | 835 ms (5/13 cached) | 41 ms | **11.0 MiB** (6.9 MiB + 1.7 MiB + 2.4 MiB) |
| **3** | 13.24 s | `558 / 1116 / 1224/1740` | 47 ms | 293 ms | **PASS** | 1.33 s (15/39 cached) | 46 ms | **24.8 MiB** (20.7 MiB + 1.7 MiB + 2.4 MiB) |
| **6** | 14.37 s | `558 / 2790 / 3006/3480` | 54 ms | 441 ms | **PASS** | 1.86 s (30/78 cached) | 52 ms | **45.6 MiB** (41.4 MiB + 1.7 MiB + 2.5 MiB) |
| **12** | 15.46 s | `558 / 6011 / 6570/6960` | 63 ms | 797 ms | **PASS** | 3.24 s (60/156 cached) | 65 ms | **87.2 MiB** (82.8 MiB + 1.8 MiB + 2.7 MiB) |

#### Target Budget Check (`< 100ms` / `< 1s` / `< 5s` / `< 5 GiB`)

- **Tier-0 inner loop (`kova test` 1-wt incremental `< 100ms`):** 43 ms — **PASS**
- **Tier-1 warm `kprove` (1-wt `< 100ms`):** 41 ms — **PASS**
- **Tier-1 incremental `kprove` (worst parallel `< 1s`):** 797 ms — **PASS**
- **Warm parallel `aq_pilot` `kova test` (worst parallel `< 5s`):** 3.24 s — **PASS**
- **Cold parallel `kprove` single-flight scaling (1 wt -> 12 wts):** 12.50 s -> 15.46 s (1.24x wall time)
- **Total disk footprint (all N worktrees + shared caches `< 5 GiB`):** 87.2 MiB — **PASS**
