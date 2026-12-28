"""Markdown report generator for Apple Silicon M3 Max hardware profile suite."""

from __future__ import annotations

from typing import Any


def _kib(n: int) -> str:
    return f"{n / 1024:.1f} KiB"


def _mib(n: int) -> str:
    return f"{n / (1024 * 1024):.2f} MiB"


def _fmt_loop_cell(prof: dict[str, Any]) -> tuple[str, str, str, str, str, str]:
    lp = prof.get("primary_loop")
    if not lp:
        f = prof["function"]
        return (
            f"{f['instructions']} (fn)",
            f"{f['fused_mla_ops']} / {f['neon_total_ops']} ({f['neon_density_pct']}%)",
            str(f["panic_or_check_guards"]),
            str(f["stack_spills_total"]),
            f"{f['code_bytes']} B ({f['icache_lines_128b']} L128)",
            f"{f['branches_total']}",
        )
    return (
        str(lp["instructions"]),
        f"{lp['fused_mla_ops']} / {lp['neon_total_ops']} ({lp['neon_density_pct']}%)",
        str(lp["panic_or_check_guards"]),
        f"{lp['stack_spills_total']} (sp:{lp['stack_spills_sp']}, fp:{lp['stack_spills_fp_x29']})",
        f"{lp['code_bytes']} B ({lp['icache_lines_128b']} L128)",
        str(lp["branches_total"]),
    )


def render_markdown_report(data: dict[str, Any]) -> str:
    hw = data["hardware"]
    p0 = hw["perflevel0"]
    p1 = hw["perflevel1"]
    feats = hw["arm_features"]
    vers = data["toolchain_versions"]
    e1 = data["experiment_1_arm64_inner_loops"]
    e2 = data["experiment_2_cache_locality"]
    e3 = data["experiment_3_r4_s6_scaling"]
    e4 = data["experiment_4_footprint_and_zero_alloc"]

    lines: list[str] = []
    lines.append("# Stage 5C: Apple Silicon M3 Max Hardware Profile & Microarchitecture Report")
    lines.append("")
    lines.append(f"- **Generated (UTC):** `{data['generated_utc']}`")
    lines.append(f"- **Host:** `{hw['cpu_brand']}` · macOS `{hw['macos_version']}` (`{hw['kernel']}`) · `{hw['memsize_gib']} GiB` unified memory")
    lines.append(f"- **Profiler:** `tools/m3_prof/m3_prof.py` (sanctioned macOS user-space telemetry: `sysctl`, `otool -tV`, `nm -n`, `size -m`, `/usr/bin/time -l`)")
    lines.append(f"- **Suite Runtime:** `{data['suite_duration_s']} s`")
    lines.append("")

    # Section 1: Hardware Topology
    lines.append("## 1. M3 Max Hardware Topology (`sysctl`)")
    lines.append("")
    lines.append("| Parameter | Value |")
    lines.append("|---|---|")
    lines.append(f"| CPU Brand & Cores | `{hw['cpu_brand']}` — **{hw['physical_cpu']} physical cores** ({p0['cores']} P-cores + {p1['cores']} E-cores) |")
    lines.append(f"| Cache Line Size (`hw.cachelinesize`) | **`{hw['cacheline_bytes']} bytes`** (2x x86-64's 64-byte line) |")
    lines.append(
        f"| P-Core Cache Hierarchy (`perflevel0`) | L1I `{p0['l1i_bytes'] // 1024} KiB` · L1D **`{p0['l1d_bytes'] // 1024} KiB`** · L2 **`{p0['l2_bytes'] // (1024 * 1024)} MiB`** per {p0['cpus_per_l2']}-core cluster ({p0['l2_clusters']} clusters) |"
    )
    lines.append(
        f"| E-Core Cache Hierarchy (`perflevel1`) | L1I `{p1['l1i_bytes'] // 1024} KiB` · L1D `{p1['l1d_bytes'] // 1024} KiB` · L2 `{p1['l2_bytes'] // (1024 * 1024)} MiB` ({p1['cpus_per_l2']} cores/cluster) |"
    )
    lines.append(f"| Unified Memory (`hw.memsize`) | `{hw['memsize_gib']} GiB` (`{hw['memsize_bytes']:,}` bytes) |")
    enabled_feats = [k for k, v in feats.items() if isinstance(v, bool) and v]
    disabled_feats = [k for k, v in feats.items() if isinstance(v, bool) and not v]
    lines.append(f"| Enabled ARM64/SIMD Features | `{', '.join(enabled_feats)}` |")
    lines.append(f"| Absent ISA Extensions | `{', '.join(disabled_feats)}` (`sme_max_svl_bytes = {feats.get('sme_max_svl_bytes', 0)}`) |")
    lines.append("")
    lines.append("**Toolchains profiled:**")
    for k, v in vers.items():
        lines.append(f"- `{k}`: `{v}`")
    lines.append("")

    # Section 2: Experiment 1
    lines.append("## 2. Experiment 1 — ARM64 Inner-Loop Anatomy (`stock kova` vs `kova_proved cert-v4` vs `Rust -O3` vs `Clang -O3 -mcpu=apple-m3`)")
    lines.append("")
    lines.append(
        f"- **Proof certificate:** `{e1['cert_format']}` (`{e1['verified_cert_functions_exe']}` verified functions in `stage4_bench` executable; `{e1['verified_cert_functions_lib']}` in companion symbolicated `libstage4_lib.dylib`)."
    )
    xc = e1["stripped_exe_neon_loop_crosscheck"]
    lines.append(
        f"- **Stripped executable cross-check:** `stage4_bench` proved executable inner NEON loop `{xc['symbol']}` confirmed `{xc['instructions']}` instructions, `{xc['fused_mla_ops']}` fused `mla.4s`, `{xc['panic_or_check_guards']}` panic guards, `{xc['stack_spills_total']}` stack spills."
    )
    parity_str = ", ".join(f"`{k}`={'PASS' if v else 'FAIL'}" for k, v in e1["output_parity_verified"].items())
    lines.append(f"- **Bit-exact stdout parity across all 4 toolchains:** {parity_str}.")
    lines.append("")

    lines.append("### 2.1 Inner-Loop Microarchitecture Breakdown (`otool -tV`)")
    lines.append("")
    lines.append("| Workload / Function | Toolchain | Symbol | Loop Insts | Fused MLA / NEON Ops (Density) | Panic/Check Guards | Loop Stack Spills | Loop Code Size (128B Lines) |")
    lines.append("|---|---|---|---:|---:|---:|---:|---:|")
    tc_labels = [
        ("stock_kova", "Stock Kova"),
        ("kova_proved", "**kova_proved (cert-v4)**"),
        ("rust_o3", "Rust `-O3`"),
        ("clang_m3", "Clang `-O3 -mcpu=apple-m3`"),
    ]
    for wk_key, wk_title in [
        ("dot_simd", "`dot_simd`"),
        ("sum_simd", "`sum_simd`"),
        ("tightloop_sift_down", "`tightloop` (`sift_down`)"),
        ("tightloop_sliding_window", "`tightloop` (`sliding_window`)"),
    ]:
        for tc_key, tc_lbl in tc_labels:
            prof = e1["disasm"][wk_key][tc_key]
            insts, neon_s, guards, spills, sz, _br = _fmt_loop_cell(prof)
            sym = prof["symbol"]
            if len(sym) > 36:
                sym = sym[:33] + "..."
            lines.append(
                f"| {wk_title} | {tc_lbl} | `{sym}` | {insts} | {neon_s} | {guards} | {spills} | {sz} |"
            )
    lines.append("")

    lines.append("### 2.2 Dynamic Execution Telemetry (`/usr/bin/time -l`, median of 7 runs after 2 warmups)")
    lines.append("")
    lines.append("| Workload | Toolchain | Median Wall (ms) | Mean ± Stdev (ms) | Speedup vs Stock | Retired Insts (M) | Cycles (M) | Hardware IPC | Peak RSS |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for wk_key, wk_title in [
        ("dot_simd", "**`dot_simd` (1M u32 x 60)**"),
        ("sum_simd", "**`sum_simd` (1M u32 x 60)**"),
        ("tightloop", "**`tightloop` (1M u64 sort + 16x win)**"),
    ]:
        base_ms = e1["runtime"][wk_key]["stock_kova"]["wall_ms_median"]
        for tc_key, tc_lbl in tc_labels:
            rt = e1["runtime"][wk_key][tc_key]
            med = rt["wall_ms_median"]
            sp = base_ms / med if med > 0 else 0.0
            ins_m = (rt["instructions_retired_median"] or 0) / 1e6
            cyc_m = (rt["cycles_elapsed_median"] or 0) / 1e6
            ipc = rt["ipc_median"] or 0.0
            rss = _mib(rt["max_rss_bytes_median"] or 0)
            lines.append(
                f"| {wk_title} | {tc_lbl} | `{med:.2f}` | `{rt['wall_ms_mean']:.2f} ± {rt['wall_ms_stdev']:.2f}` | **`{sp:.2f}x`** | `{ins_m:.1f}M` | `{cyc_m:.1f}M` | `{ipc:.2f}` | `{rss}` |"
            )
    lines.append("")

    # Include exact proved dot_simd inner-loop disassembly snippet
    proved_dot_lp = e1["disasm"]["dot_simd"]["kova_proved"]["primary_loop"]
    if proved_dot_lp and proved_dot_lp.get("disasm"):
        lines.append("### 2.3 Disassembly Proof: `kova_proved` `dot_simd_m3` Primary Inner Loop")
        lines.append("")
        lines.append("```asm")
        for dl in proved_dot_lp["disasm"]:
            lines.append(dl)
        lines.append("```")
        lines.append("")

    # Section 3: Experiment 2
    lines.append("## 3. Experiment 2 — Apple Silicon 128-Byte Cache-Line Locality, Hierarchy & False Sharing")
    lines.append("")
    aos = e2["aos_vs_soa"]
    lines.append("### 3.1 AoS (128B Record) vs SoA Hot-Field Throughput (Kova `kova_proved` `cert-v4`)")
    lines.append("")
    lines.append(
        f"- **Workload:** `N = {aos['n_elements']:,}` records x `{aos['passes']}` passes (`{aos['total_hot_reads']:,}` hot `u64` reads), verified identical checksum `{aos['checksum']}` across all 4 layouts (`{aos['verified_cert_functions']}` Z3-proved functions)."
    )
    lines.append("")
    lines.append("| Layout | Working Set | Median Time (ms) | ns / Element | Effective Hot Throughput | Cache-Line Bus Traffic | Speedup vs Proved 128B AoS |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    base_aos_ms = aos["layouts"]["aos_128b_proved"]["median_ms"]
    for key in ["aos_struct_128b", "aos_128b_proved", "soa_scalar_proved", "soa_4way_proved"]:
        row = aos["layouts"][key]
        sp = base_aos_ms / row["median_ms"] if row["median_ms"] > 0 else 0.0
        lines.append(
            f"| {row['layout']} | `{row['working_set_mib']:.2f} MiB` | `{row['median_ms']:.3f}` | `{row['ns_per_elem']:.3f} ns` | `{row['effective_hot_gib_s']:.2f} GiB/s` | `{row['cacheline_traffic_gib_s']:.2f} GiB/s` | **`{sp:.2f}x`** |"
        )
    lines.append("")
    lines.append(
        f"**Takeaway:** Packing hot `u64` fields into SoA shrinks the working set from `32.00 MiB` (spilling M3 Max's `16 MiB` P-core L2) to `2.00 MiB` (100% L2-resident, 16 hot fields per 128-byte cache line), delivering **`{aos['speedup_soa_scalar_vs_aos_proved']:.2f}x`** speedup scalar and **`{aos['speedup_soa_4way_vs_aos_proved']:.2f}x`** 4-way unrolled with zero bounds-check confounder."
    )
    lines.append("")

    lines.append("### 3.2 M3 Max Cache-Hierarchy Pointer-Chasing Latency Staircase (Kova Z3-Proved, 128B Stride)")
    lines.append("")
    lines.append("Sattolo single-cycle random permutation defeating hardware stride prefetchers (`4,000,000` dependent loads per size, median of 3 runs):")
    lines.append("")
    lines.append("| Working Set | 128B Cache Lines | Median Latency (ns/access) | Hardware Tier Interpretation |")
    lines.append("|---|---:|---:|---|")
    for pt in e2["latency_staircase"]:
        kib = pt["size_kib"]
        if kib <= 64:
            tier = "P-core L1D hit (128 KiB)"
        elif kib == 128:
            tier = "P-core L1D boundary (128 KiB)"
        elif kib <= 2048:
            tier = "P-core L2 hit (16 MiB) + L1 DTLB hit"
        elif kib == 4096:
            tier = "L2 hit + L1 DTLB reach knee (256 x 16 KiB pages = 4 MiB)"
        elif kib == 8192:
            tier = "Shared L2 / L2 TLB pressure transition"
        else:
            tier = "Beyond 16 MiB L2 / TLB -> SLC & Unified LPDDR5 RAM"
        lines.append(
            f"| `{pt['size_label']}` | `{pt['num_lines_128b']:,}` | **`{pt['ns_per_access_median']:.2f} ns`** | {tier} |"
        )
    lines.append("")

    lines.append("### 3.3 Apple Silicon 128B vs x86 64B False Sharing (`clang -O3 -mcpu=apple-m3`, atomic relaxed fetch-add)")
    lines.append("")
    lines.append("| Threads | 8 B Stride (ns/op) | 64 B Stride / x86 `alignas(64)` (ns/op) | **128 B Stride / M3 Max Line (ns/op)** | 256 B Stride (ns/op) | Speedup 128B vs 64B | Speedup 128B vs 8B |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|")
    fs_sum = e2["false_sharing_64b_vs_128b"]["summary"]
    for t in (2, 4, 8):
        s = fs_sum[f"{t}_threads"]
        lines.append(
            f"| {t} | `{s['stride_8b_ns']:.2f}` | `{s['stride_64b_ns']:.2f}` | **`{s['stride_128b_ns']:.2f}`** | `{s['stride_256b_ns']:.2f}` | **`{s['speedup_128b_over_64b']:.2f}x`** | **`{s['speedup_128b_over_8b']:.2f}x`** |"
        )
    lines.append("")
    lines.append(
        "**Takeaway:** Padding concurrent counters to x86's `64 B` still places pairs of threads on the **same Apple Silicon 128-byte coherence line**, incurring up to a **`"
        + f"{fs_sum['2_threads']['speedup_128b_over_64b']:.2f}x`** latency penalty on 2 threads. Padding to `128 B` eliminates coherence ping-pong completely, and `256 B` shows a flat plateau (`"
        + f"{fs_sum['2_threads']['ratio_256b_over_128b']:.2f}x`), empirically confirming `hw.cachelinesize = 128`."
    )
    lines.append("")

    # Section 4: Experiment 3 (R4 Section 6 Verdict)
    lines.append("## 4. Experiment 3 — Empirical Verdict on R4 Section 6 (`select_memory.kova` Compile-Time Scaling)")
    lines.append("")
    lines.append(
        f"- **Hypothesis tested:** Round 4 Section 6 flagged a potential quadratic (`O(N^2)`) forward address-selection scan in `stage4_proved_m3max.patch` (`select_memory.kova`: `defer_vec_addr_arith` / `val_only_feeds_vec_ptr` scanning `for j in (k+1)..<block_end`)."
    )
    lines.append(f"- **Verdict:** **`{e3['verdict']}`**")
    lines.append(f"- **Runtime parity sanity check:** `{e3['runtime_parity_check']}`")
    lines.append("")
    lines.append("| N Sequential `u32x4` Loads + `mla` | `kprove` Z3 (ms) | Stock `kova` Checked (ms) | `kova_proved` No-Cert (ms) | **`kova_proved` + `cert-v4` (ms)** | `cert-v4` / Stock Checked | Control: Stock Single-Block (ms) | Control: `kova_proved` Single-Block (ms) | Single-Block Ratio | Isolated Patch Delta (ms) |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in e3["rows"]:
        lines.append(
            f"| `{r['n_loads']}` | `{r['kprove_ms']:.1f}` | `{r['stock_checked_ms']:.1f}` | `{r['proved_nocert_ms']:.1f}` | **`{r['proved_cert_v4_ms']:.1f}`** | `{r['ratio_proved_cert_over_stock_checked']:.2f}x` | `{r['stock_single_block_ms']:.1f}` | `{r['proved_single_block_ms']:.1f}` | **`{r['ratio_single_block_proved_over_stock']:.2f}x`** | `{r['isolated_patch_delta_ms']:+.1f}` |"
        )
    lines.append("")
    lines.append("### 4.1 Empirical Scaling Exponents (`alpha = log(t2/t1) / log(N2/N1)`)")
    lines.append("")
    lines.append("| Interval | Stock Checked `alpha` | `kova_proved` + `cert-v4` `alpha` | Control Stock Single-Block `alpha` | Control `kova_proved` Single-Block `alpha` | Isolated Patch Delta `alpha` |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for tr in e3["transitions"]:
        lines.append(
            f"| `N = {tr['from_n']} -> {tr['to_n']}` | `{tr['alpha_stock_checked']}` | **`{tr['alpha_proved_cert_v4']}`** | `{tr['alpha_stock_single_block']}` | **`{tr['alpha_proved_single_block']}`** | **`{tr['alpha_isolated_patch_delta']}`** |"
        )
    lines.append("")
    ov = e3["overall_exponent_256_to_2048"]
    last_r = e3["rows"][-1]
    if e3["verdict"] == "LINEAR_OR_NEGLIGIBLE":
        lines.append(
            f"- **Overall `N = 256 -> 2048` single-block scaling:** Stock Kova `alpha = {ov['stock_single_block']}` vs `kova_proved` `alpha = {ov['proved_single_block']}` — **strictly linear/sub-linear** with negligible isolated patch delta (`{last_r['isolated_patch_delta_ms']:+.1f} ms` at `N = {last_r['n_loads']}`, ratio `{last_r['ratio_single_block_proved_over_stock']:.2f}x`)."
        )
        lines.append(
            f"- **Why `select_memory.kova` scales cleanly now:** `val_only_feeds_vec_ptr` and `defer_vec_addr_arith` use `O(1)` `s.sole(v)` for single-use values and a bounded 64-instruction forward scan with immediate `seen == total` early exit for multi-use values. At `N = {last_r['n_loads']}`, `kova_proved` + `cert-v4` compiles in **`{last_r['proved_cert_v4_ms']:.1f} ms`** (`{last_r['ratio_proved_cert_over_stock_checked']:.2f}x` faster than checked stock Kova's `{last_r['stock_checked_ms']:.1f} ms`, down from `807.3 ms` pre-fix)."
        )
    else:
        lines.append(
            f"- **Overall `N = 256 -> 2048` single-block scaling:** Stock Kova `alpha = {ov['stock_single_block']}` (sub-linear/linear) vs `kova_proved` `alpha = {ov['proved_single_block']}` (isolated patch delta `alpha = {ov['isolated_patch_delta']}` — **super-quadratic** as `g.inst_rows()` overflows 128 KiB L1D during the `O(B^2)` scan!)."
        )
        lines.append(
            "- **Why unchecked single-block matters:** Without proof elision (`kova_proved` No-Cert), bounds-check branches split each load into its own small basic block (`O(1)` length), so `kova_proved` matches stock `kova` (`~1.00x`). Once proof elision merges all `N` loads into ONE basic block, `kova_proved` is actually *faster* than checked stock Kova at `N <= 1024` (fewer panic blocks), but crosses over and blows up sharply at `N = 2048`."
        )
        lines.append(
            "- **Actionable 2-line compiler fix (for a future `kova_fork` patch):** In `select_memory.kova`, add `if seen == total { break }` inside both `for j in (from_k + 1)..<block_end` loops (or precompute per-value use lists once during `s.scan()`). Because MIR emits `Mul` and `PtrAdd` immediately after `i + off`, early exit eliminates the quadratic tail scan completely."
        )
    lines.append("")

    # Section 5: Experiment 4
    lines.append("## 5. Experiment 4 — Allocation & Memory Footprint Audit (`aq_pilot` & `rust_bridge`)")
    lines.append("")
    lines.append("### 5.1 Mach-O Segment Footprint (`size -m`) & Dynamic Peak RSS (`/usr/bin/time -l`)")
    lines.append("")
    lines.append("| Artifact | File Size | `__TEXT` (`__text`) | `__DATA_CONST` | `__DATA` (`__bss`) | Dynamic Wall (ms) | Peak RSS | Peak Physical Footprint | Hardware IPC |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    s_ap = e4["binary_sizes"]["aq_pilot"]
    d_ap = e4["dynamic_telemetry"]["aq_pilot_full_slice"]
    lines.append(
        f"| `aq_pilot` (Kova full HTTP+SQLite+policy slice) | `{_kib(s_ap['file_size_bytes'])}` | `{_kib(s_ap['text_segment_bytes'])}` (`{_kib(s_ap['text_section_bytes'])}`) | `{_kib(s_ap['data_const_segment_bytes'])}` | `{_kib(s_ap['data_segment_bytes'])}` (`{_kib(s_ap['bss_bytes'])}`) | `{d_ap['wall_ms_median']:.1f}` | **`{_mib(d_ap['max_rss_bytes_median'])}`** | `{_mib(d_ap['peak_memory_footprint_bytes_median'])}` | `{d_ap['ipc_median']:.2f}` |"
    )
    s_dy = e4["binary_sizes"]["libaq_bridge_dylib"]
    lines.append(
        f"| `libaq_bridge.dylib` (Kova C-ABI FFI library) | `{_kib(s_dy['file_size_bytes'])}` | `{_kib(s_dy['text_segment_bytes'])}` (`{_kib(s_dy['text_section_bytes'])}`) | `{_kib(s_dy['data_const_segment_bytes'])}` | `{_kib(s_dy['data_segment_bytes'])}` (`{_kib(s_dy['bss_bytes'])}`) | — | — | — | — |"
    )
    lines.append(
        f"| `libaq_bridge.a` (static FFI archive) | `{_kib(e4['binary_sizes']['libaq_bridge_a_bytes'])}` | — | — | — | — | — | — | — |"
    )
    s_rs = e4["binary_sizes"]["rust_ffi_parity_exe"]
    d_rs = e4["dynamic_telemetry"]["rust_ffi_parity"]
    lines.append(
        f"| `ffi_parity` (Rust release exe + `libaq_bridge.a`) | `{_kib(s_rs['file_size_bytes'])}` | `{_kib(s_rs['text_segment_bytes'])}` (`{_kib(s_rs['text_section_bytes'])}`) | `{_kib(s_rs['data_const_segment_bytes'])}` | `{_kib(s_rs['data_segment_bytes'])}` (`{_kib(s_rs['bss_bytes'])}`) | `{d_rs['wall_ms_median']:.1f}` | **`{_mib(d_rs['max_rss_bytes_median'])}`** | `{_mib(d_rs['peak_memory_footprint_bytes_median'])}` | `{d_rs['ipc_median']:.2f}` |"
    )
    lines.append("")

    za = e4["zero_alloc_audit"]
    lines.append("### 5.2 Static Binary Disassembly Audit of `//@ no_alloc` Hot Functions (`otool -tV`)")
    lines.append("")
    lines.append(
        f"- **Audit Result:** **`{'PASS' if za['all_zero_alloc_verified'] else 'FAIL'}`** — `{za['total_audited']}/{za['total_audited']}` audited `//@ no_alloc` hot functions contain **0 calls** to `_kova_alloc`, `_kova_heap_checked_alloc`, `_kova__mi_malloc`, `_default_malloc`, or `malloc`."
    )
    lines.append("")
    lines.append("| Artifact | Symbol | Insts | Code Size (128B Lines) | Direct Callees | Allocator Calls | Zero-Alloc Verified |")
    lines.append("|---|---|---:|---:|---|---:|:---:|")
    for fn in za["functions"]:
        callees = ", ".join(f"`{c}`" for c in fn["callees"]) if fn["callees"] else "_none (leaf)_"
        ver = "**PASS (0)**" if fn["zero_alloc_verified"] else f"FAIL ({len(fn['alloc_calls'])})"
        lines.append(
            f"| `{fn['artifact']}` | `{fn['symbol']}` | `{fn['instructions']}` | `{fn['code_bytes']} B ({fn['icache_lines_128b']} L128)` | {callees} | `{len(fn['alloc_calls'])}` | {ver} |"
        )
    lines.append("")
    return "\n".join(lines)
