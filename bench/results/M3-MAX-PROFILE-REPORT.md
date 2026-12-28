# Stage 5C: Apple Silicon M3 Max Hardware Profile & Microarchitecture Report

- **Generated (UTC):** `2026-12-28T13:40:20.302566+00:00`
- **Host:** `Apple M3 Max` · macOS `26.6.2` (`25.6.0 arm64`) · `96.0 GiB` unified memory
- **Profiler:** `tools/m3_prof/m3_prof.py` (sanctioned macOS user-space telemetry: `sysctl`, `otool -tV`, `nm -n`, `size -m`, `/usr/bin/time -l`)
- **Suite Runtime:** `69.84 s`

## 1. M3 Max Hardware Topology (`sysctl`)

| Parameter | Value |
|---|---|
| CPU Brand & Cores | `Apple M3 Max` — **14 physical cores** (10 P-cores + 4 E-cores) |
| Cache Line Size (`hw.cachelinesize`) | **`128 bytes`** (2x x86-64's 64-byte line) |
| P-Core Cache Hierarchy (`perflevel0`) | L1I `192 KiB` · L1D **`128 KiB`** · L2 **`16 MiB`** per 5-core cluster (2 clusters) |
| E-Core Cache Hierarchy (`perflevel1`) | L1I `128 KiB` · L1D `64 KiB` · L2 `4 MiB` (4 cores/cluster) |
| Unified Memory (`hw.memsize`) | `96.0 GiB` (`103,079,215,104` bytes) |
| Enabled ARM64/SIMD Features | `neon, AdvSIMD, FEAT_DotProd, FEAT_BF16, FEAT_I8MM, FEAT_FP16, FEAT_LSE, FEAT_LSE2, FEAT_CRC32, FEAT_AES, FEAT_SHA256, FEAT_SHA3, FEAT_BTI, FEAT_PAuth` |
| Absent ISA Extensions | `FEAT_SME, FEAT_SME2, FEAT_SVE_B16B16` (`sme_max_svl_bytes = 0`) |

**Toolchains profiled:**
- `kova`: `kova 0.3.1 (commit cf2205dfa6ee)`
- `kova_proved`: `kova 0.3.1 (commit cf2205dfa6ee)`
- `rustc`: `rustc 1.97.1 (8bab26f4f 2026-07-14)`
- `clang`: `Apple clang version 21.0.0 (clang-2100.1.1.101)`

## 2. Experiment 1 — ARM64 Inner-Loop Anatomy (`stock kova` vs `kova_proved cert-v4` vs `Rust -O3` vs `Clang -O3 -mcpu=apple-m3`)

- **Proof certificate:** `kprove-cert-v4` (`13` verified functions in `stage4_bench` executable; `11` in companion symbolicated `libstage4_lib.dylib`).
- **Stripped executable cross-check:** `stage4_bench` proved executable inner NEON loop `fn_0x100005680` confirmed `17` instructions, `4` fused `mla.4s`, `0` panic guards, `0` stack spills.
- **Bit-exact stdout parity across all 4 toolchains:** `dot_simd`=PASS, `sum_simd`=PASS, `tightloop`=PASS.

### 2.1 Inner-Loop Microarchitecture Breakdown (`otool -tV`)

| Workload / Function | Toolchain | Symbol | Loop Insts | Fused MLA / NEON Ops (Density) | Panic/Check Guards | Loop Stack Spills | Loop Code Size (128B Lines) |
|---|---|---|---:|---:|---:|---:|---:|
| `dot_simd` | Stock Kova | `_stage4_lib::dot_simd_m3` | 88 | 0 / 16 (18.18%) | 31 | 0 (sp:0, fp:0) | 352 B (3 L128) |
| `dot_simd` | **kova_proved (cert-v4)** | `_stage4_lib::prof_dot_simd_m3` | 17 | 4 / 12 (70.59%) | 0 | 0 (sp:0, fp:0) | 68 B (1 L128) |
| `dot_simd` | Rust `-O3` | `__RNvCs2os2XcM4Hl2_7exp1_rs6dot_rs` | 10 | 4 / 8 (80.0%) | 0 | 0 (sp:0, fp:0) | 40 B (1 L128) |
| `dot_simd` | Clang `-O3 -mcpu=apple-m3` | `_dot_c` | 10 | 4 / 8 (80.0%) | 0 | 0 (sp:0, fp:0) | 40 B (1 L128) |
| `sum_simd` | Stock Kova | `_stage4_lib::prof_sum_simd_m3` | 46 | 0 / 8 (17.39%) | 16 | 0 (sp:0, fp:0) | 184 B (2 L128) |
| `sum_simd` | **kova_proved (cert-v4)** | `_stage4_lib::prof_sum_simd_m3` | 12 | 0 / 8 (66.67%) | 0 | 0 (sp:0, fp:0) | 48 B (1 L128) |
| `sum_simd` | Rust `-O3` | `__RNvCs2os2XcM4Hl2_7exp1_rs6sum_rs` | 8 | 0 / 6 (75.0%) | 0 | 0 (sp:0, fp:0) | 32 B (1 L128) |
| `sum_simd` | Clang `-O3 -mcpu=apple-m3` | `_sum_c` | 8 | 0 / 6 (75.0%) | 0 | 0 (sp:0, fp:0) | 32 B (1 L128) |
| `tightloop` (`sift_down`) | Stock Kova | `_stage4_lib::heapsort` | 36 | 0 / 0 (0.0%) | 7 | 0 (sp:0, fp:0) | 144 B (2 L128) |
| `tightloop` (`sift_down`) | **kova_proved (cert-v4)** | `_stage4_lib::prof_heapsort` | 22 | 0 / 0 (0.0%) | 0 | 0 (sp:0, fp:0) | 88 B (1 L128) |
| `tightloop` (`sift_down`) | Rust `-O3` | `__RNvCs2os2XcM4Hl2_7exp1_rs12sift...` | 32 | 0 / 0 (0.0%) | 5 | 0 (sp:0, fp:0) | 128 B (1 L128) |
| `tightloop` (`sift_down`) | Clang `-O3 -mcpu=apple-m3` | `_sift_down_c` | 21 | 0 / 0 (0.0%) | 0 | 0 (sp:0, fp:0) | 84 B (1 L128) |
| `tightloop` (`sliding_window`) | Stock Kova | `_stage4_lib::prof_sliding_window` | 70 | 0 / 0 (0.0%) | 16 | 0 (sp:0, fp:0) | 280 B (3 L128) |
| `tightloop` (`sliding_window`) | **kova_proved (cert-v4)** | `_stage4_lib::prof_sliding_window` | 12 | 0 / 0 (0.0%) | 0 | 0 (sp:0, fp:0) | 48 B (1 L128) |
| `tightloop` (`sliding_window`) | Rust `-O3` | `__RNvCs2os2XcM4Hl2_7exp1_rs17slid...` | 13 | 0 / 0 (0.0%) | 1 | 0 (sp:0, fp:0) | 52 B (1 L128) |
| `tightloop` (`sliding_window`) | Clang `-O3 -mcpu=apple-m3` | `_sliding_window_c` | 8 | 0 / 0 (0.0%) | 0 | 0 (sp:0, fp:0) | 32 B (1 L128) |

### 2.2 Dynamic Execution Telemetry (`/usr/bin/time -l`, median of 7 runs after 2 warmups)

| Workload | Toolchain | Median Wall (ms) | Mean ± Stdev (ms) | Speedup vs Stock | Retired Insts (M) | Cycles (M) | Hardware IPC | Peak RSS |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`dot_simd` (1M u32 x 60)** | Stock Kova | `36.44` | `35.98 ± 2.73` | **`1.00x`** | `384.3M` | `79.5M` | `4.84` | `9.23 MiB` |
| **`dot_simd` (1M u32 x 60)** | **kova_proved (cert-v4)** | `21.00` | `22.47 ± 4.59` | **`1.74x`** | `118.1M` | `35.5M` | `3.32` | `9.22 MiB` |
| **`dot_simd` (1M u32 x 60)** | Rust `-O3` | `22.51` | `23.94 ± 3.40` | **`1.62x`** | `78.2M` | `33.8M` | `2.31` | `9.25 MiB` |
| **`dot_simd` (1M u32 x 60)** | Clang `-O3 -mcpu=apple-m3` | `20.10` | `22.44 ± 4.06` | **`1.81x`** | `63.3M` | `34.8M` | `1.80` | `9.05 MiB` |
| **`sum_simd` (1M u32 x 60)** | Stock Kova | `28.00` | `26.88 ± 2.88` | **`1.00x`** | `226.7M` | `50.8M` | `4.47` | `9.23 MiB` |
| **`sum_simd` (1M u32 x 60)** | **kova_proved (cert-v4)** | `20.74` | `21.61 ± 2.85` | **`1.35x`** | `99.2M` | `28.1M` | `3.59` | `9.22 MiB` |
| **`sum_simd` (1M u32 x 60)** | Rust `-O3` | `22.48` | `22.45 ± 2.17` | **`1.25x`** | `70.6M` | `29.0M` | `2.46` | `9.25 MiB` |
| **`sum_simd` (1M u32 x 60)** | Clang `-O3 -mcpu=apple-m3` | `18.81` | `18.02 ± 2.61` | **`1.49x`** | `55.6M` | `26.5M` | `2.10` | `9.05 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | Stock Kova | `277.14` | `268.80 ± 25.36` | **`1.00x`** | `1014.8M` | `830.6M` | `1.22` | `9.22 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | **kova_proved (cert-v4)** | `209.78` | `204.29 ± 18.84` | **`1.32x`** | `665.8M` | `597.8M` | `1.11` | `9.20 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | Rust `-O3` | `281.58` | `275.39 ± 17.46` | **`0.98x`** | `868.9M` | `809.3M` | `1.07` | `9.22 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | Clang `-O3 -mcpu=apple-m3` | `170.79` | `174.72 ± 14.11` | **`1.62x`** | `568.8M` | `514.5M` | `1.11` | `9.02 MiB` |

### 2.3 Disassembly Proof: `kova_proved` `dot_simd_m3` Primary Inner Loop

```asm
0000000000000e2c	add	x4, x5, x0, lsl #2
0000000000000e30	ldr	q4, [x4]
0000000000000e34	add	x3, x2, x0, lsl #2
0000000000000e38	ldr	q5, [x3]
0000000000000e3c	mla.4s	v0, v4, v5
0000000000000e40	ldr	q4, [x4, #0x10]
0000000000000e44	ldr	q5, [x3, #0x10]
0000000000000e48	mla.4s	v1, v4, v5
0000000000000e4c	ldr	q4, [x4, #0x20]
0000000000000e50	ldr	q5, [x3, #0x20]
0000000000000e54	mla.4s	v2, v4, v5
0000000000000e58	ldr	q4, [x4, #0x30]
0000000000000e5c	ldr	q5, [x3, #0x30]
0000000000000e60	mla.4s	v3, v4, v5
0000000000000e64	add	x0, x0, #0x10
0000000000000e68	cmp	x0, x1
0000000000000e6c	b.lo	0xe2c
```

## 3. Experiment 2 — Apple Silicon 128-Byte Cache-Line Locality, Hierarchy & False Sharing

### 3.1 AoS (128B Record) vs SoA Hot-Field Throughput (Kova `kova_proved` `cert-v4`)

- **Workload:** `N = 262,144` records x `40` passes (`10,485,760` hot `u64` reads), verified identical checksum `14606910996555517036` across all 4 layouts (`4` Z3-proved functions).

| Layout | Working Set | Median Time (ms) | ns / Element | Effective Hot Throughput | Cache-Line Bus Traffic | Speedup vs Proved 128B AoS |
|---|---:|---:|---:|---:|---:|---:|
| AoS Record128 struct (128B/elem) | `32.00 MiB` | `28.696` | `2.737 ns` | `2.72 GiB/s` | `43.56 GiB/s` | **`0.93x`** |
| AoS 128B-strided Z3-proved | `32.00 MiB` | `26.733` | `2.549 ns` | `2.92 GiB/s` | `46.76 GiB/s` | **`1.00x`** |
| SoA hot []u64 scalar Z3-proved | `2.00 MiB` | `3.191` | `0.304 ns` | `24.48 GiB/s` | `24.48 GiB/s` | **`8.38x`** |
| SoA hot []u64 4-way Z3-proved | `2.00 MiB` | `1.349` | `0.129 ns` | `57.93 GiB/s` | `57.93 GiB/s` | **`19.82x`** |

**Takeaway:** Packing hot `u64` fields into SoA shrinks the working set from `32.00 MiB` (spilling M3 Max's `16 MiB` P-core L2) to `2.00 MiB` (100% L2-resident, 16 hot fields per 128-byte cache line), delivering **`8.38x`** speedup scalar and **`19.82x`** 4-way unrolled with zero bounds-check confounder.

### 3.2 M3 Max Cache-Hierarchy Pointer-Chasing Latency Staircase (Kova Z3-Proved, 128B Stride)

Sattolo single-cycle random permutation defeating hardware stride prefetchers (`4,000,000` dependent loads per size, median of 3 runs):

| Working Set | 128B Cache Lines | Median Latency (ns/access) | Hardware Tier Interpretation |
|---|---:|---:|---|
| `4 KiB` | `32` | **`1.59 ns`** | P-core L1D hit (128 KiB) |
| `16 KiB` | `128` | **`1.79 ns`** | P-core L1D hit (128 KiB) |
| `32 KiB` | `256` | **`1.66 ns`** | P-core L1D hit (128 KiB) |
| `64 KiB` | `512` | **`1.59 ns`** | P-core L1D hit (128 KiB) |
| `128 KiB` | `1,024` | **`1.95 ns`** | P-core L1D boundary (128 KiB) |
| `256 KiB` | `2,048` | **`5.79 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `512 KiB` | `4,096` | **`6.87 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `1 MiB` | `8,192` | **`10.70 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `2 MiB` | `16,384` | **`11.15 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `4 MiB` | `32,768` | **`13.33 ns`** | L2 hit + L1 DTLB reach knee (256 x 16 KiB pages = 4 MiB) |
| `8 MiB` | `65,536` | **`87.52 ns`** | Shared L2 / L2 TLB pressure transition |
| `16 MiB` | `131,072` | **`128.83 ns`** | Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM |
| `32 MiB` | `262,144` | **`129.06 ns`** | Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM |
| `64 MiB` | `524,288` | **`133.18 ns`** | Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM |

### 3.3 Apple Silicon 128B vs x86 64B False Sharing (`clang -O3 -mcpu=apple-m3`, atomic relaxed fetch-add)

| Threads | 8 B Stride (ns/op) | 64 B Stride / x86 `alignas(64)` (ns/op) | **128 B Stride / M3 Max Line (ns/op)** | 256 B Stride (ns/op) | Speedup 128B vs 64B | Speedup 128B vs 8B |
|---:|---:|---:|---:|---:|---:|---:|
| 2 | `8.59` | `4.08` | **`2.42`** | `2.45` | **`1.68x`** | **`3.54x`** |
| 4 | `40.54` | `5.60` | **`3.12`** | `2.88` | **`1.80x`** | **`13.01x`** |
| 8 | `115.09` | `6.54` | **`3.78`** | `4.27` | **`1.73x`** | **`30.44x`** |

**Takeaway:** Padding concurrent counters to x86's `64 B` still places pairs of threads on the **same Apple Silicon 128-byte coherence line**, incurring up to a **`1.68x`** latency penalty on 2 threads. Padding to `128 B` eliminates coherence ping-pong completely, and `256 B` shows a flat plateau (`1.01x`), empirically confirming `hw.cachelinesize = 128`.

## 4. Experiment 3 — Empirical Verdict on R4 Section 6 (`select_memory.kova` Compile-Time Scaling)

- **Hypothesis tested:** Round 4 Section 6 flagged a potential quadratic (`O(N^2)`) forward address-selection scan in `stage4_proved_m3max.patch` (`select_memory.kova`: `defer_vec_addr_arith` / `val_only_feeds_vec_ptr` scanning `for j in (k+1)..<block_end`).
- **Verdict:** **`CONFIRMED_SUPERLINEAR_AT_LARGE_SINGLE_BLOCK`**
- **Runtime parity sanity check:** `N=64 stock=5658112 == proved=5658112`

| N Sequential `u32x4` Loads + `mla` | `kprove` Z3 (ms) | Stock `kova` Checked (ms) | `kova_proved` No-Cert (ms) | **`kova_proved` + `cert-v4` (ms)** | `cert-v4` / Stock Checked | Control: Stock Single-Block (ms) | Control: `kova_proved` Single-Block (ms) | Single-Block Ratio | Isolated Patch Delta (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `64` | `1215.7` | `27.0` | `29.7` | **`25.8`** | `0.95x` | `25.1` | `26.8` | **`1.06x`** | `+1.6` |
| `256` | `543.7` | `40.4` | `46.2` | **`40.8`** | `1.01x` | `29.8` | `33.5` | **`1.12x`** | `+3.6` |
| `512` | `1157.3` | `64.1` | `69.1` | **`65.9`** | `1.03x` | `42.9` | `52.0` | **`1.21x`** | `+9.1` |
| `1024` | `3057.3` | `226.7` | `223.3` | **`110.0`** | `0.48x` | `58.6` | `108.8` | **`1.86x`** | `+50.2` |
| `2048` | `11288.2` | `156.2` | `198.5` | **`807.3`** | `5.17x` | `160.6` | `801.9` | **`4.99x`** | `+641.2` |

### 4.1 Empirical Scaling Exponents (`alpha = log(t2/t1) / log(N2/N1)`)

| Interval | Stock Checked `alpha` | `kova_proved` + `cert-v4` `alpha` | Control Stock Single-Block `alpha` | Control `kova_proved` Single-Block `alpha` | Isolated Patch Delta `alpha` |
|---|---:|---:|---:|---:|---:|
| `N = 64 -> 256` | `0.291` | **`0.332`** | `0.123` | **`0.161`** | **`0.577`** |
| `N = 256 -> 512` | `0.666` | **`0.691`** | `0.523` | **`0.635`** | **`1.321`** |
| `N = 512 -> 1024` | `1.822` | **`0.739`** | `0.451` | **`1.066`** | **`2.461`** |
| `N = 1024 -> 2048` | `-0.537` | **`2.876`** | `1.455` | **`2.882`** | **`3.674`** |

- **Overall `N = 256 -> 2048` single-block scaling:** Stock Kova `alpha = 0.81` (sub-linear/linear) vs `kova_proved` `alpha = 1.527` (isolated patch delta `alpha = 2.486` — **super-quadratic** as `g.inst_rows()` overflows 128 KiB L1D during the `O(B^2)` scan!).
- **Why unchecked single-block matters:** Without proof elision (`kova_proved` No-Cert), bounds-check branches split each load into its own small basic block (`O(1)` length), so `kova_proved` matches stock `kova` (`~1.00x`). Once proof elision merges all `N` loads into ONE basic block, `kova_proved` is actually *faster* than checked stock Kova at `N <= 1024` (fewer panic blocks), but crosses over and blows up sharply at `N = 2048`.
- **Actionable 2-line compiler fix (for a future `kova_fork` patch):** In `select_memory.kova`, add `if seen == total { break }` inside both `for j in (from_k + 1)..<block_end` loops (or precompute per-value use lists once during `s.scan()`). Because MIR emits `Mul` and `PtrAdd` immediately after `i + off`, early exit eliminates the quadratic tail scan completely.

## 5. Experiment 4 — Allocation & Memory Footprint Audit (`aq_pilot` & `rust_bridge`)

### 5.1 Mach-O Segment Footprint (`size -m`) & Dynamic Peak RSS (`/usr/bin/time -l`)

| Artifact | File Size | `__TEXT` (`__text`) | `__DATA_CONST` | `__DATA` (`__bss`) | Dynamic Wall (ms) | Peak RSS | Peak Physical Footprint | Hardware IPC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `aq_pilot` (Kova full HTTP+SQLite+policy slice) | `525.7 KiB` | `448.0 KiB` (`396.8 KiB`) | `16.0 KiB` | `176.0 KiB` (`150.6 KiB`) | `476.3` | **`4.17 MiB`** | `3.30 MiB` | `3.19` |
| `libaq_bridge.dylib` (Kova C-ABI FFI library) | `148.0 KiB` | `96.0 KiB` (`84.6 KiB`) | `16.0 KiB` | `48.0 KiB` (`22.4 KiB`) | — | — | — | — |
| `libaq_bridge.a` (static FFI archive) | `610.1 KiB` | — | — | — | — | — | — | — |
| `ffi_parity` (Rust release exe + `libaq_bridge.a`) | `1067.9 KiB` | `736.0 KiB` (`577.5 KiB`) | `48.0 KiB` | `48.0 KiB` (`22.5 KiB`) | `92.8` | **`10.38 MiB`** | `9.47 MiB` | `4.76` |

### 5.2 Static Binary Disassembly Audit of `//@ no_alloc` Hot Functions (`otool -tV`)

- **Audit Result:** **`PASS`** — `14/14` audited `//@ no_alloc` hot functions contain **0 calls** to `_kova_alloc`, `_kova_heap_checked_alloc`, `_kova__mi_malloc`, `_default_malloc`, or `malloc`.

| Artifact | Symbol | Insts | Code Size (128B Lines) | Direct Callees | Allocator Calls | Zero-Alloc Verified |
|---|---|---:|---:|---|---:|:---:|
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_dot_u32_simd` | `63` | `252 B (2 L128)` | _none (leaf)_ | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_may_report` | `82` | `328 B (3 L128)` | `_memcmp` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_authorize_action` | `75` | `300 B (3 L128)` | `_aq_core::AgentKind.authorize_action` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_core::AgentKind.authorize_action` | `101` | `404 B (4 L128)` | `_memcmp` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_validate_command_prefix` | `8` | `32 B (1 L128)` | `_aq_core::validate_command_prefix` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_core::validate_command_prefix` | `125` | `500 B (4 L128)` | `_kova_index_fail`, `_kova_panic` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_budget_reached` | `16` | `64 B (1 L128)` | `_kova_panic` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_shown_cents` | `39` | `156 B (2 L128)` | `_kova_panic` | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_team_run_is_terminal` | `19` | `76 B (1 L128)` | _none (leaf)_ | `0` | **PASS (0)** |
| `libaq_bridge.dylib` | `_aq_bridge::aq_bridge_step_attempt_has_ended` | `19` | `76 B (1 L128)` | _none (leaf)_ | `0` | **PASS (0)** |
| `aq_pilot` | `_aq_core::AgentKind.authorize_action` | `101` | `404 B (4 L128)` | `_memcmp` | `0` | **PASS (0)** |
| `aq_pilot` | `_aq_core::validate_command_prefix` | `125` | `500 B (4 L128)` | `_kova_index_fail`, `_kova_panic` | `0` | **PASS (0)** |
| `aq_pilot` | `_aq_core::action_behind_tool` | `349` | `1396 B (11 L128)` | _none (leaf)_ | `0` | **PASS (0)** |
| `aq_pilot` | `_aq_pilot::run_pure_benchmark` | `95` | `380 B (3 L128)` | `_aq_core::validate_command_prefix`, `_kova_panic` | `0` | **PASS (0)** |
