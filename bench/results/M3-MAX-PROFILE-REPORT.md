# Stage 5C: Apple Silicon M3 Max Hardware Profile & Microarchitecture Report

- **Generated (UTC):** `2026-12-28T14:06:34.749625+00:00`
- **Host:** `Apple M3 Max` · macOS `26.6.2` (`25.6.0 arm64`) · `96.0 GiB` unified memory
- **Profiler:** `tools/m3_prof/m3_prof.py` (sanctioned macOS user-space telemetry: `sysctl`, `otool -tV`, `nm -n`, `size -m`, `/usr/bin/time -l`)
- **Suite Runtime:** `83.12 s`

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
| **`dot_simd` (1M u32 x 60)** | Stock Kova | `26.49` | `28.16 ± 2.97` | **`1.00x`** | `384.6M` | `77.1M` | `4.99` | `9.23 MiB` |
| **`dot_simd` (1M u32 x 60)** | **kova_proved (cert-v4)** | `13.35` | `13.46 ± 0.54` | **`1.99x`** | `117.3M` | `31.2M` | `3.75` | `9.22 MiB` |
| **`dot_simd` (1M u32 x 60)** | Rust `-O3` | `14.02` | `14.21 ± 1.19` | **`1.89x`** | `78.0M` | `32.1M` | `2.45` | `9.25 MiB` |
| **`dot_simd` (1M u32 x 60)** | Clang `-O3 -mcpu=apple-m3` | `13.94` | `14.66 ± 1.85` | **`1.90x`** | `62.8M` | `31.3M` | `2.01` | `9.05 MiB` |
| **`sum_simd` (1M u32 x 60)** | Stock Kova | `18.52` | `18.88 ± 0.78` | **`1.00x`** | `226.1M` | `47.5M` | `4.76` | `9.23 MiB` |
| **`sum_simd` (1M u32 x 60)** | **kova_proved (cert-v4)** | `12.70` | `13.08 ± 1.45` | **`1.46x`** | `98.6M` | `24.5M` | `4.02` | `9.22 MiB` |
| **`sum_simd` (1M u32 x 60)** | Rust `-O3` | `11.95` | `12.26 ± 1.16` | **`1.55x`** | `70.2M` | `23.4M` | `2.99` | `9.25 MiB` |
| **`sum_simd` (1M u32 x 60)** | Clang `-O3 -mcpu=apple-m3` | `11.88` | `12.99 ± 1.82` | **`1.56x`** | `55.1M` | `23.5M` | `2.34` | `9.05 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | Stock Kova | `187.33` | `189.44 ± 7.58` | **`1.00x`** | `1014.2M` | `638.8M` | `1.59` | `9.22 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | **kova_proved (cert-v4)** | `153.07` | `153.59 ± 5.02` | **`1.22x`** | `664.8M` | `526.5M` | `1.26` | `9.20 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | Rust `-O3` | `189.97` | `193.63 ± 12.61` | **`0.99x`** | `865.7M` | `649.0M` | `1.33` | `9.22 MiB` |
| **`tightloop` (1M u64 sort + 16x win)** | Clang `-O3 -mcpu=apple-m3` | `134.01` | `134.74 ± 8.77` | **`1.40x`** | `567.4M` | `463.8M` | `1.22` | `9.02 MiB` |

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
| AoS Record128 struct (128B/elem) | `32.00 MiB` | `25.641` | `2.445 ns` | `3.05 GiB/s` | `48.75 GiB/s` | **`0.98x`** |
| AoS 128B-strided Z3-proved | `32.00 MiB` | `25.240` | `2.407 ns` | `3.10 GiB/s` | `49.52 GiB/s` | **`1.00x`** |
| SoA hot []u64 scalar Z3-proved | `2.00 MiB` | `2.969` | `0.283 ns` | `26.31 GiB/s` | `26.31 GiB/s` | **`8.50x`** |
| SoA hot []u64 4-way Z3-proved | `2.00 MiB` | `1.372` | `0.131 ns` | `56.94 GiB/s` | `56.94 GiB/s` | **`18.40x`** |

**Takeaway:** Packing hot `u64` fields into SoA shrinks the working set from `32.00 MiB` (spilling M3 Max's `16 MiB` P-core L2) to `2.00 MiB` (100% L2-resident, 16 hot fields per 128-byte cache line), delivering **`8.50x`** speedup scalar and **`18.40x`** 4-way unrolled with zero bounds-check confounder.

### 3.2 M3 Max Cache-Hierarchy Pointer-Chasing Latency Staircase (Kova Z3-Proved, 128B Stride)

Sattolo single-cycle random permutation defeating hardware stride prefetchers (`4,000,000` dependent loads per size, median of 3 runs):

| Working Set | 128B Cache Lines | Median Latency (ns/access) | Hardware Tier Interpretation |
|---|---:|---:|---|
| `4 KiB` | `32` | **`1.30 ns`** | P-core L1D hit (128 KiB) |
| `16 KiB` | `128` | **`1.30 ns`** | P-core L1D hit (128 KiB) |
| `32 KiB` | `256` | **`1.34 ns`** | P-core L1D hit (128 KiB) |
| `64 KiB` | `512` | **`1.31 ns`** | P-core L1D hit (128 KiB) |
| `128 KiB` | `1,024` | **`1.29 ns`** | P-core L1D boundary (128 KiB) |
| `256 KiB` | `2,048` | **`5.47 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `512 KiB` | `4,096` | **`6.68 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `1 MiB` | `8,192` | **`7.16 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `2 MiB` | `16,384` | **`7.38 ns`** | P-core L2 hit (16 MiB) + L1 DTLB hit |
| `4 MiB` | `32,768` | **`10.37 ns`** | L2 hit + L1 DTLB reach knee (256 x 16 KiB pages = 4 MiB) |
| `8 MiB` | `65,536` | **`26.91 ns`** | Shared L2 / L2 TLB pressure transition |
| `16 MiB` | `131,072` | **`100.61 ns`** | Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM |
| `32 MiB` | `262,144` | **`117.47 ns`** | Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM |
| `64 MiB` | `524,288` | **`122.06 ns`** | Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM |

### 3.3 Apple Silicon 128B vs x86 64B False Sharing (`clang -O3 -mcpu=apple-m3`, atomic relaxed fetch-add)

| Threads | 8 B Stride (ns/op) | 64 B Stride / x86 `alignas(64)` (ns/op) | **128 B Stride / M3 Max Line (ns/op)** | 256 B Stride (ns/op) | Speedup 128B vs 64B | Speedup 128B vs 8B |
|---:|---:|---:|---:|---:|---:|---:|
| 2 | `8.29` | `2.66` | **`1.95`** | `1.99` | **`1.36x`** | **`4.24x`** |
| 4 | `37.37` | `3.35` | **`2.17`** | `2.02` | **`1.54x`** | **`17.21x`** |
| 8 | `168.78` | `5.14` | **`2.59`** | `2.92` | **`1.98x`** | **`65.14x`** |

**Takeaway:** Padding concurrent counters to x86's `64 B` still places pairs of threads on the **same Apple Silicon 128-byte coherence line**, incurring up to a **`1.36x`** latency penalty on 2 threads. Padding to `128 B` eliminates coherence ping-pong completely, and `256 B` shows a flat plateau (`1.02x`), empirically confirming `hw.cachelinesize = 128`.

## 4. Experiment 3 — Empirical Verdict on R4 Section 6 (`select_memory.kova` Compile-Time Scaling)

- **Hypothesis tested:** Round 4 Section 6 flagged a potential quadratic (`O(N^2)`) forward address-selection scan in `stage4_proved_m3max.patch` (`select_memory.kova`: `defer_vec_addr_arith` / `val_only_feeds_vec_ptr` scanning `for j in (k+1)..<block_end`).
- **Verdict:** **`LINEAR_OR_NEGLIGIBLE`**
- **Runtime parity sanity check:** `N=64 stock=5658112 == proved=5658112`

| N Sequential `u32x4` Loads + `mla` | `kprove` Z3 (ms) | Stock `kova` Checked (ms) | `kova_proved` No-Cert (ms) | **`kova_proved` + `cert-v4` (ms)** | `cert-v4` / Stock Checked | Control: Stock Single-Block (ms) | Control: `kova_proved` Single-Block (ms) | Single-Block Ratio | Isolated Patch Delta (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `64` | `533.1` | `17.3` | `20.0` | **`19.2`** | `1.11x` | `15.6` | `17.5` | **`1.12x`** | `+1.9` |
| `256` | `808.1` | `28.6` | `31.8` | **`26.5`** | `0.93x` | `21.5` | `25.8` | **`1.20x`** | `+4.3` |
| `512` | `2483.1` | `50.6` | `52.1` | **`35.3`** | `0.70x` | `32.6` | `32.8` | **`1.00x`** | `+0.1` |
| `1024` | `6342.9` | `189.0` | `181.8` | **`49.8`** | `0.26x` | `48.5` | `51.2` | **`1.06x`** | `+2.8` |
| `2048` | `29706.5` | `130.8` | `137.4` | **`102.5`** | `0.78x` | `97.2` | `98.9` | **`1.02x`** | `+1.8` |

### 4.1 Empirical Scaling Exponents (`alpha = log(t2/t1) / log(N2/N1)`)

| Interval | Stock Checked `alpha` | `kova_proved` + `cert-v4` `alpha` | Control Stock Single-Block `alpha` | Control `kova_proved` Single-Block `alpha` | Isolated Patch Delta `alpha` |
|---|---:|---:|---:|---:|---:|
| `N = 64 -> 256` | `0.362` | **`0.233`** | `0.229` | **`0.279`** | **`0.59`** |
| `N = 256 -> 512` | `0.824` | **`0.416`** | `0.604` | **`0.344`** | **`-4.858`** |
| `N = 512 -> 1024` | `1.901` | **`0.495`** | `0.571` | **`0.645`** | **`4.202`** |
| `N = 1024 -> 2048` | `-0.531` | **`1.041`** | `1.003` | **`0.95`** | **`-0.633`** |

- **Overall `N = 256 -> 2048` single-block scaling:** Stock Kova `alpha = 0.726` vs `kova_proved` `alpha = 0.646` — **strictly linear/sub-linear** with negligible isolated patch delta (`+1.8 ms` at `N = 2048`, ratio `1.02x`).
- **Why `select_memory.kova` scales cleanly now:** `val_only_feeds_vec_ptr` and `defer_vec_addr_arith` use `O(1)` `s.sole(v)` for single-use values and a bounded 64-instruction forward scan with immediate `seen == total` early exit for multi-use values. At `N = 2048`, `kova_proved` + `cert-v4` compiles in **`102.5 ms`** (`0.78x` faster than checked stock Kova's `130.8 ms`, down from `807.3 ms` pre-fix).

## 5. Experiment 4 — Allocation & Memory Footprint Audit (`aq_pilot` & `rust_bridge`)

### 5.1 Mach-O Segment Footprint (`size -m`) & Dynamic Peak RSS (`/usr/bin/time -l`)

| Artifact | File Size | `__TEXT` (`__text`) | `__DATA_CONST` | `__DATA` (`__bss`) | Dynamic Wall (ms) | Peak RSS | Peak Physical Footprint | Hardware IPC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `aq_pilot` (Kova full HTTP+SQLite+policy slice) | `577.4 KiB` | `496.0 KiB` (`448.8 KiB`) | `16.0 KiB` | `176.0 KiB` (`150.6 KiB`) | `339.2` | **`4.09 MiB`** | `3.19 MiB` | `3.85` |
| `libaq_bridge.dylib` (Kova C-ABI FFI library) | `148.0 KiB` | `96.0 KiB` (`84.6 KiB`) | `16.0 KiB` | `48.0 KiB` (`22.4 KiB`) | — | — | — | — |
| `libaq_bridge.a` (static FFI archive) | `610.1 KiB` | — | — | — | — | — | — | — |
| `ffi_parity` (Rust release exe + `libaq_bridge.a`) | `1067.9 KiB` | `736.0 KiB` (`577.5 KiB`) | `48.0 KiB` | `48.0 KiB` (`22.5 KiB`) | `82.2` | **`10.38 MiB`** | `9.47 MiB` | `4.84` |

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
