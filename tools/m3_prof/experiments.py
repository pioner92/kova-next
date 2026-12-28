"""Empirical Apple Silicon M3 Max benchmark & audit suite (Experiments 1-4).

All temporary builds run in isolated temporary directories so the repository
remains untouched outside the explicitly requested report/JSON outputs.
"""

from __future__ import annotations

import glob
import math
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from typing import Any

from arm64_disasm import compare_binaries, disassemble_binary, inspect_binary, parse_size_m
from hw_topo import measure_command_time_l, query_m3_topology

LANG_ROOT = "/Users/alex/Documents/lang"
BENCHES_DIR = os.path.join(LANG_ROOT, "tools", "m3_prof", "benches")


def resolve_tools() -> dict[str, str]:
    kova = shutil.which("kova") or "/Users/alex/.local/bin/kova"
    rustc = shutil.which("rustc") or "/Users/alex/.cargo/bin/rustc"
    clang = shutil.which("clang") or "/usr/bin/clang"
    kprove = os.path.join(LANG_ROOT, "kprove", "kova-out", "release", "kprove")
    kova_proved = os.path.join(
        LANG_ROOT, "kova_fork", "src_work", "kova-out", "release", "kova_proved"
    )
    for name, path in [
        ("kova", kova),
        ("rustc", rustc),
        ("clang", clang),
        ("kprove", kprove),
        ("kova_proved", kova_proved),
    ]:
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            raise FileNotFoundError(f"Required executable `{name}` not found at {path}")
    return {
        "kova": kova,
        "kova_proved": kova_proved,
        "kprove": kprove,
        "rustc": rustc,
        "clang": clang,
    }


def _tool_versions(tools: dict[str, str]) -> dict[str, str]:
    vers: dict[str, str] = {}
    for name, cmd in [
        ("kova", [tools["kova"], "--version"]),
        ("kova_proved", [tools["kova_proved"], "--version"]),
        ("rustc", [tools["rustc"], "--version"]),
        ("clang", [tools["clang"], "--version"]),
    ]:
        p = subprocess.run(cmd, capture_output=True, text=True, check=False)
        first = (p.stdout or p.stderr).strip().splitlines()
        vers[name] = first[0] if first else "unknown"
    return vers


def _run_checked(
    cmd: list[str],
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    proc = subprocess.run(cmd, cwd=cwd, env=full_env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[:1000]}\nstderr:\n{proc.stderr[:1000]}"
        )
    return proc


# ---------------------------------------------------------------------------
# Experiment 1: ARM64 Inner-Loop Anatomy
# ---------------------------------------------------------------------------

_STAGE4_EXPORTS_KOVA = """export c fn prof_sum_simd_m3(xs: []u32) u32 {
    return sum_simd_m3(xs)
}

export c fn prof_dot_simd_m3(a: []u32, b: []u32) u32 {
    return dot_simd_m3(a, b)
}

export c fn prof_heapsort(a: mut []u64) {
    heapsort(mut a)
}

export c fn prof_sliding_window(a: mut []u64, passes: usize) {
    sliding_window_passes(mut a, passes)
}
"""


def run_experiment_1(tools: dict[str, str], *, reps: int = 7, warmup: int = 2) -> dict[str, Any]:
    """Compare ARM64 inner loops & runtime across stock Kova, kova_proved, Rust, and Clang."""
    src_stage4 = os.path.join(LANG_ROOT, "bench", "stage4_bench")
    with tempfile.TemporaryDirectory(prefix="m3_prof_exp1_") as td:
        # 1a) Build exact untouched stage4_bench executables (stock Kova vs kova_proved cert-v4)
        exe_pkg = os.path.join(td, "exe_pkg")
        shutil.copytree(src_stage4, exe_pkg, ignore=shutil.ignore_patterns("bin_*", "*.kproof", "kova-out"))
        exe_cert = os.path.join(td, "exe.kproof")
        kp_exe = _run_checked(
            [tools["kprove"], "--package", exe_pkg, f"--emit-proof-cert={exe_cert}", "--summary"]
        )

        out_stock_exe = os.path.join(td, "out_stock_exe")
        out_proved_exe = os.path.join(td, "out_proved_exe")
        _run_checked(
            [tools["kova"], "build", "--release", "--no-cache", f"--out-dir={out_stock_exe}"],
            cwd=exe_pkg,
            env={"XDG_CACHE_HOME": os.path.join(td, "cache_stock_exe")},
        )
        p_proved_exe = _run_checked(
            [tools["kova_proved"], "build", "--release", "--no-cache", f"--out-dir={out_proved_exe}"],
            cwd=exe_pkg,
            env={
                "XDG_CACHE_HOME": os.path.join(td, "cache_proved_exe"),
                "KOVA_PROVED_CERT": exe_cert,
                "KOVA_PROVED_LOG": "1",
            },
        )
        verified_exe_cnt = p_proved_exe.stderr.count("kova-proved: verified cert")
        if verified_exe_cnt < 5:
            raise RuntimeError(
                f"Expected >= 5 verified cert functions in stage4_bench exe, got {verified_exe_cnt}:\n"
                f"{p_proved_exe.stderr}"
            )
        bin_stock = os.path.join(out_stock_exe, "stage4_bench")
        bin_proved = os.path.join(out_proved_exe, "stage4_bench")

        # 1b) Build companion symbolicated dylibs (same simd_m3.kova & tightloop.kova, no main.kova)
        # so nm + otool -tV exposes exact named symbols for stock Kova & kova_proved.
        lib_pkg = os.path.join(td, "lib_pkg")
        os.makedirs(os.path.join(lib_pkg, "src"))
        with open(os.path.join(lib_pkg, "kova.toml"), "w", encoding="utf-8") as f:
            f.write('name = "stage4_lib"\nversion = "0.1.0"\n')
        shutil.copy2(os.path.join(src_stage4, "src", "simd_m3.kova"), os.path.join(lib_pkg, "src", "simd_m3.kova"))
        shutil.copy2(os.path.join(src_stage4, "src", "tightloop.kova"), os.path.join(lib_pkg, "src", "tightloop.kova"))
        with open(os.path.join(lib_pkg, "src", "exports.kova"), "w", encoding="utf-8") as f:
            f.write(_STAGE4_EXPORTS_KOVA)

        lib_cert = os.path.join(td, "lib.kproof")
        _run_checked(
            [tools["kprove"], "--package", lib_pkg, f"--emit-proof-cert={lib_cert}", "--summary"]
        )
        out_stock_lib = os.path.join(td, "out_stock_lib")
        out_proved_lib = os.path.join(td, "out_proved_lib")
        _run_checked(
            [tools["kova"], "build", "--release", "--no-cache", f"--out-dir={out_stock_lib}"],
            cwd=lib_pkg,
            env={"XDG_CACHE_HOME": os.path.join(td, "cache_stock_lib")},
        )
        p_proved_lib = _run_checked(
            [tools["kova_proved"], "build", "--release", "--no-cache", f"--out-dir={out_proved_lib}"],
            cwd=lib_pkg,
            env={
                "XDG_CACHE_HOME": os.path.join(td, "cache_proved_lib"),
                "KOVA_PROVED_CERT": lib_cert,
                "KOVA_PROVED_LOG": "1",
            },
        )
        verified_lib_cnt = p_proved_lib.stderr.count("kova-proved: verified cert")
        dylib_stock = os.path.join(out_stock_lib, "libstage4_lib.dylib")
        dylib_proved = os.path.join(out_proved_lib, "libstage4_lib.dylib")

        # Cross-verify that the stripped proved executable also contains the 4-way fused mla.4s loop.
        proved_exe_auto = inspect_binary(bin_proved, "auto")
        exe_primary = proved_exe_auto["profile"]["primary_loop"]

        # 1c) Build Rust -O3 and Clang -O3 -mcpu=apple-m3 references
        bin_rs = os.path.join(td, "exp1_rs")
        bin_c = os.path.join(td, "exp1_c")
        _run_checked(
            [tools["rustc"], "-C", "opt-level=3", os.path.join(BENCHES_DIR, "exp1_rs.rs"), "-o", bin_rs]
        )
        _run_checked(
            [tools["clang"], "-O3", "-mcpu=apple-m3", os.path.join(BENCHES_DIR, "exp1_c.c"), "-o", bin_c]
        )

        def _inspect_any(bpath: str, queries: list[str]) -> dict[str, Any]:
            last_err: Exception | None = None
            for q in queries:
                try:
                    return inspect_binary(bpath, q)
                except KeyError as exc:
                    last_err = exc
            raise last_err or KeyError(f"None of {queries} found in {bpath}")

        # 1d) Disassemble hot functions across all 4 toolchains
        fn_specs = {
            "dot_simd": {
                "stock_kova": (dylib_stock, ["dot_simd_m3", "prof_dot_simd_m3"]),
                "kova_proved": (dylib_proved, ["dot_simd_m3", "prof_dot_simd_m3"]),
                "rust_o3": (bin_rs, ["dot_rs"]),
                "clang_m3": (bin_c, ["dot_c"]),
            },
            "sum_simd": {
                "stock_kova": (dylib_stock, ["sum_simd_m3", "prof_sum_simd_m3"]),
                "kova_proved": (dylib_proved, ["sum_simd_m3", "prof_sum_simd_m3"]),
                "rust_o3": (bin_rs, ["sum_rs"]),
                "clang_m3": (bin_c, ["sum_c"]),
            },
            "tightloop_sift_down": {
                "stock_kova": (dylib_stock, ["sift_down", "heapsort", "prof_heapsort"]),
                "kova_proved": (dylib_proved, ["sift_down", "heapsort", "prof_heapsort"]),
                "rust_o3": (bin_rs, ["sift_down_rs"]),
                "clang_m3": (bin_c, ["sift_down_c"]),
            },
            "tightloop_sliding_window": {
                "stock_kova": (dylib_stock, ["sliding_window_passes", "prof_sliding_window"]),
                "kova_proved": (dylib_proved, ["sliding_window_passes", "prof_sliding_window"]),
                "rust_o3": (bin_rs, ["sliding_window_rs"]),
                "clang_m3": (bin_c, ["sliding_window_c"]),
            },
        }
        disasm_profiles: dict[str, dict[str, Any]] = {}
        for wk, entries in fn_specs.items():
            disasm_profiles[wk] = {}
            for tc, (bpath, syms) in entries.items():
                info = _inspect_any(bpath, syms)
                prof = info["profile"]
                disasm_profiles[wk][tc] = {
                    "symbol": prof["symbol"],
                    "function": prof["function"],
                    "primary_loop": prof["primary_loop"],
                    "loop_count": prof["loop_count"],
                }

        # Direct compare_binaries check for dot_simd stock vs proved
        dot_compare = compare_binaries(dylib_stock, dylib_proved, "dot_simd_m3", "dot_simd_m3")

        # 1e) Measure runtime & /usr/bin/time -l telemetry across all 4 toolchains
        run_specs = {
            "dot_simd": {
                "stock_kova": [bin_stock, "dot-simd"],
                "kova_proved": [bin_proved, "dot-simd"],
                "rust_o3": [bin_rs, "dot"],
                "clang_m3": [bin_c, "dot"],
            },
            "sum_simd": {
                "stock_kova": [bin_stock, "sum-simd"],
                "kova_proved": [bin_proved, "sum-simd"],
                "rust_o3": [bin_rs, "sum"],
                "clang_m3": [bin_c, "sum"],
            },
            "tightloop": {
                "stock_kova": [bin_stock, "tightloop", "1000000"],
                "kova_proved": [bin_proved, "tightloop", "1000000"],
                "rust_o3": [bin_rs, "tightloop", "1000000"],
                "clang_m3": [bin_c, "tightloop", "1000000"],
            },
        }
        runtime_results: dict[str, dict[str, Any]] = {}
        parity_ok: dict[str, bool] = {}
        for wk, cmds in run_specs.items():
            runtime_results[wk] = {}
            outputs: set[str] = set()
            for tc, cmd in cmds.items():
                m = measure_command_time_l(cmd, reps=reps, warmup=warmup)
                # Strip raw samples list down to compact summary for clean JSON size
                runtime_results[wk][tc] = {k: v for k, v in m.items() if k != "samples"}
                outputs.add(m["stdout"])
            parity_ok[wk] = len(outputs) == 1
            if not parity_ok[wk]:
                raise RuntimeError(f"Experiment 1 output mismatch on {wk}: {outputs}")

        return {
            "cert_format": "kprove-cert-v4",
            "kprove_summary": kp_exe.stdout.strip().splitlines()[-1] if kp_exe.stdout.strip() else "",
            "verified_cert_functions_exe": verified_exe_cnt,
            "verified_cert_functions_lib": verified_lib_cnt,
            "stripped_exe_neon_loop_crosscheck": {
                "symbol": proved_exe_auto["profile"]["symbol"],
                "instructions": exe_primary["instructions"] if exe_primary else 0,
                "fused_mla_ops": exe_primary["fused_mla_ops"] if exe_primary else 0,
                "panic_or_check_guards": exe_primary["panic_or_check_guards"] if exe_primary else 0,
                "stack_spills_total": exe_primary["stack_spills_total"] if exe_primary else 0,
            },
            "binary_sizes": {
                "stock_kova_exe": parse_size_m(bin_stock),
                "kova_proved_exe": parse_size_m(bin_proved),
                "rust_o3_exe": parse_size_m(bin_rs),
                "clang_m3_exe": parse_size_m(bin_c),
            },
            "output_parity_verified": parity_ok,
            "disasm": disasm_profiles,
            "dot_stock_vs_proved_delta": dot_compare["delta"],
            "runtime": runtime_results,
        }


# ---------------------------------------------------------------------------
# Experiment 2: Apple Silicon 128-Byte Cache-Line Locality, Hierarchy & False Sharing
# ---------------------------------------------------------------------------


def run_experiment_2(tools: dict[str, str]) -> dict[str, Any]:
    """Run AoS-vs-SoA (Kova), L1/L2/RAM latency staircase (Kova), and 64B-vs-128B false sharing (C)."""
    src_cl = os.path.join(BENCHES_DIR, "cache_locality")
    with tempfile.TemporaryDirectory(prefix="m3_prof_exp2_") as td:
        cl_pkg = os.path.join(td, "cache_locality")
        shutil.copytree(src_cl, cl_pkg, ignore=shutil.ignore_patterns("kova-out"))
        cl_cert = os.path.join(td, "cl.kproof")
        kp = _run_checked(
            [tools["kprove"], "--package", cl_pkg, f"--emit-proof-cert={cl_cert}", "--summary"]
        )
        out_cl = os.path.join(td, "out_cl")
        p_cl = _run_checked(
            [tools["kova_proved"], "build", "--release", "--no-cache", f"--out-dir={out_cl}"],
            cwd=cl_pkg,
            env={
                "XDG_CACHE_HOME": os.path.join(td, "cache_cl"),
                "KOVA_PROVED_CERT": cl_cert,
                "KOVA_PROVED_LOG": "1",
            },
        )
        verified_cl = p_cl.stderr.count("kova-proved: verified cert")
        bin_cl = os.path.join(out_cl, "cache_locality")

        # 2a) AoS vs SoA (5 reps median)
        aos_struct_ns: list[int] = []
        aos_proved_ns: list[int] = []
        soa_scalar_ns: list[int] = []
        soa_4way_ns: list[int] = []
        n_elems = 0
        passes = 0
        checksum = ""
        for rep in range(6):
            r = _run_checked([bin_cl, "aos-soa"])
            line = r.stdout.strip()
            if rep == 0:
                continue  # warmup
            kv = {}
            for tok in line.split("\t")[1:]:
                k, v = tok.split("=", 1)
                kv[k] = v
            n_elems = int(kv["n"])
            passes = int(kv["passes"])
            checksum = kv["checksum"]
            aos_struct_ns.append(int(kv["aos_struct_ns"]))
            aos_proved_ns.append(int(kv["aos_128b_proved_ns"]))
            soa_scalar_ns.append(int(kv["soa_scalar_ns"]))
            soa_4way_ns.append(int(kv["soa_4way_ns"]))

        total_reads = n_elems * passes
        med_aos_struct = statistics.median(aos_struct_ns)
        med_aos_proved = statistics.median(aos_proved_ns)
        med_soa_scalar = statistics.median(soa_scalar_ns)
        med_soa_4way = statistics.median(soa_4way_ns)

        def _layout_row(name: str, med_ns: float, bytes_touched_per_elem: int) -> dict[str, Any]:
            ms = med_ns / 1e6
            ns_elem = med_ns / total_reads
            hot_gibs = (total_reads * 8) / med_ns  # 1e9 / 1e9 = GB/s; convert to GiB/s
            hot_gibs = (total_reads * 8 / (1024**3)) / (med_ns / 1e9)
            bus_gibs = (total_reads * bytes_touched_per_elem / (1024**3)) / (med_ns / 1e9)
            return {
                "layout": name,
                "working_set_mib": round(n_elems * bytes_touched_per_elem / (1024**2), 2),
                "median_ms": round(ms, 3),
                "ns_per_elem": round(ns_elem, 3),
                "effective_hot_gib_s": round(hot_gibs, 2),
                "cacheline_traffic_gib_s": round(bus_gibs, 2),
            }

        aos_soa_result = {
            "n_elements": n_elems,
            "passes": passes,
            "total_hot_reads": total_reads,
            "record_bytes": 128,
            "checksum": checksum,
            "verified_cert_functions": verified_cl,
            "kprove_summary": kp.stdout.strip().splitlines()[-1] if kp.stdout.strip() else "",
            "layouts": {
                "aos_struct_128b": _layout_row("AoS Record128 struct (128B/elem)", med_aos_struct, 128),
                "aos_128b_proved": _layout_row("AoS 128B-strided Z3-proved", med_aos_proved, 128),
                "soa_scalar_proved": _layout_row("SoA hot []u64 scalar Z3-proved", med_soa_scalar, 8),
                "soa_4way_proved": _layout_row("SoA hot []u64 4-way Z3-proved", med_soa_4way, 8),
            },
            "speedup_soa_scalar_vs_aos_proved": round(med_aos_proved / med_soa_scalar, 2),
            "speedup_soa_4way_vs_aos_proved": round(med_aos_proved / med_soa_4way, 2),
            "speedup_soa_4way_vs_aos_struct": round(med_aos_struct / med_soa_4way, 2),
        }

        # 2b) Cache-hierarchy pointer-chasing latency staircase (3 reps median)
        by_size: dict[int, list[float]] = {}
        meta_by_size: dict[int, dict[str, int]] = {}
        for _ in range(3):
            r = _run_checked([bin_cl, "latency"])
            for line in r.stdout.strip().splitlines()[1:]:
                parts = line.split("\t")
                kib = int(parts[0])
                lines_128 = int(parts[1])
                steps = int(parts[2])
                elapsed_ns = int(parts[3])
                by_size.setdefault(kib, []).append(elapsed_ns / steps)
                meta_by_size[kib] = {"num_lines_128b": lines_128, "steps": steps}

        staircase: list[dict[str, Any]] = []
        for kib in sorted(by_size.keys()):
            med_ns = round(statistics.median(by_size[kib]), 3)
            staircase.append(
                {
                    "size_kib": kib,
                    "size_label": f"{kib} KiB" if kib < 1024 else f"{kib // 1024} MiB",
                    "num_lines_128b": meta_by_size[kib]["num_lines_128b"],
                    "steps": meta_by_size[kib]["steps"],
                    "ns_per_access_median": med_ns,
                }
            )

        # 2c) 64B vs 128B false sharing (C pthread atomic benchmark)
        bin_fs = os.path.join(td, "false_sharing")
        _run_checked(
            [
                tools["clang"],
                "-O3",
                "-mcpu=apple-m3",
                "-lpthread",
                os.path.join(BENCHES_DIR, "false_sharing.c"),
                "-o",
                bin_fs,
            ]
        )
        r_fs = _run_checked([bin_fs, "12000000"])
        fs_rows: list[dict[str, Any]] = []
        for line in r_fs.stdout.strip().splitlines()[1:]:
            parts = line.split("\t")
            fs_rows.append(
                {
                    "threads": int(parts[0]),
                    "stride_bytes": int(parts[1]),
                    "iters_per_thread": int(parts[2]),
                    "median_ms": float(parts[3]),
                    "ns_per_op": float(parts[4]),
                    "total_ops": int(parts[5]),
                }
            )
        fs_summary: dict[str, Any] = {}
        for t in (2, 4, 8):
            m = {row["stride_bytes"]: row for row in fs_rows if row["threads"] == t}
            if 8 in m and 64 in m and 128 in m and 256 in m:
                fs_summary[f"{t}_threads"] = {
                    "stride_8b_ns": m[8]["ns_per_op"],
                    "stride_64b_ns": m[64]["ns_per_op"],
                    "stride_128b_ns": m[128]["ns_per_op"],
                    "stride_256b_ns": m[256]["ns_per_op"],
                    "speedup_128b_over_64b": round(m[64]["ns_per_op"] / m[128]["ns_per_op"], 2),
                    "speedup_128b_over_8b": round(m[8]["ns_per_op"] / m[128]["ns_per_op"], 2),
                    "ratio_256b_over_128b": round(m[256]["ns_per_op"] / m[128]["ns_per_op"], 2),
                }

        return {
            "aos_vs_soa": aos_soa_result,
            "latency_staircase": staircase,
            "false_sharing_64b_vs_128b": {
                "rows": fs_rows,
                "summary": fs_summary,
            },
        }


# ---------------------------------------------------------------------------
# Experiment 3: Empirical Verification of R4 Section 6 Compile-Time Scaling
# ---------------------------------------------------------------------------


def _gen_scale_kova_source(n: int) -> str:
    lines = [
        "import std",
        "import std::stdout",
        "",
        "//@ no_alloc",
        "//@ no_panic",
        "//@ effects pure",
        "pub fn unrolled_dot(a: []u32, b: []u32, i: usize) u32 {",
        f"    if a.len() < {n * 4 + 16} || b.len() < {n * 4 + 16} || i > 16 {{",
        "        return 0",
        "    }",
        "    var v0 = u32x4.filled(0)",
        "    var v1 = u32x4.filled(0)",
        "    var v2 = u32x4.filled(0)",
        "    var v3 = u32x4.filled(0)",
    ]
    for k in range(n):
        acc = f"v{k % 4}"
        off = k * 4
        s = "i..<(i + 4)" if off == 0 else f"(i + {off})..<(i + {off + 4})"
        lines.append(f"    {acc} +%= u32x4.load(a[{s}]) *% u32x4.load(b[{s}])")
    lines += [
        "    return u32.wrap(((v0 +% v1) +% (v2 +% v3)).sum())",
        "}",
        "",
        "fn main(io: std::Io) !std::IoError {",
        "    var a = List<u32>.new()",
        "    var b = List<u32>.new()",
        f"    for idx in 0..<{n * 4 + 32} {{",
        "        a->push(u32.wrap(idx + 1))",
        "        b->push(u32.wrap(idx + 2))",
        "    }",
        "    let out: u32 = unrolled_dot(a, b, 0)",
        '    try stdout::print("${out}\\n", io)',
        "}",
        "",
    ]
    return "\n".join(lines)


def _time_compile(
    compiler: str,
    pkg_dir: str,
    work_root: str,
    tag: str,
    *,
    reps: int = 3,
    extra_env: dict[str, str] | None = None,
) -> tuple[float, str, str]:
    times: list[float] = []
    last_stderr = ""
    last_bin = ""
    for rep in range(reps):
        out_dir = os.path.join(work_root, f"out_{tag}_{rep}")
        cache_dir = os.path.join(work_root, f"cache_{tag}_{rep}")
        env = {"XDG_CACHE_HOME": cache_dir}
        if extra_env:
            env.update(extra_env)
        t0 = time.perf_counter()
        proc = _run_checked(
            [compiler, "build", "--release", "--no-cache", f"--out-dir={out_dir}"],
            cwd=pkg_dir,
            env=env,
        )
        times.append((time.perf_counter() - t0) * 1000.0)
        last_stderr = proc.stderr
        last_bin = os.path.join(out_dir, "scale_test")
    return round(statistics.median(times), 2), last_stderr, last_bin


def _scaling_exponent(n1: int, t1: float, n2: int, t2: float) -> float | None:
    if n1 <= 0 or n2 <= 0 or t1 <= 0.0 or t2 <= 0.0 or n1 == n2:
        return None
    return round(math.log(t2 / t1) / math.log(n2 / n1), 3)


def run_experiment_3(
    tools: dict[str, str],
    *,
    sizes: list[int] | None = None,
    reps: int = 3,
) -> dict[str, Any]:
    """Empirically test R4 Section 6 quadratic address-selection scan hypothesis."""
    ns = sizes or [64, 256, 512, 1024, 2048]
    rows: list[dict[str, Any]] = []
    n64_runtime_check = ""

    for n in ns:
        with tempfile.TemporaryDirectory(prefix=f"m3_prof_exp3_n{n}_") as td:
            # 3a) Standard package (checks=true default, plus kprove-cert-v4)
            pkg = os.path.join(td, "pkg")
            os.makedirs(os.path.join(pkg, "src"))
            with open(os.path.join(pkg, "kova.toml"), "w", encoding="utf-8") as f:
                f.write('name = "scale_test"\nversion = "0.1.0"\n')
            with open(os.path.join(pkg, "src", "main.kova"), "w", encoding="utf-8") as f:
                f.write(_gen_scale_kova_source(n))

            # Canonicalize formatting via `kova check` before generating proof cert or timing.
            _run_checked(
                [tools["kova"], "check"],
                cwd=pkg,
                env={"XDG_CACHE_HOME": os.path.join(td, "cache_fmt")},
            )

            cert_path = os.path.join(td, "scale.kproof")
            t0 = time.perf_counter()
            _run_checked(
                [tools["kprove"], "--package", pkg, f"--emit-proof-cert={cert_path}", "--summary"]
            )
            kprove_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            stock_checked_ms, _, bin_stock_n = _time_compile(
                tools["kova"], pkg, td, "stock_chk", reps=reps
            )
            proved_nocert_ms, _, _ = _time_compile(
                tools["kova_proved"], pkg, td, "proved_nc", reps=reps
            )
            proved_cert_ms, cert_stderr, bin_proved_n = _time_compile(
                tools["kova_proved"],
                pkg,
                td,
                "proved_cert",
                reps=reps,
                extra_env={"KOVA_PROVED_CERT": cert_path, "KOVA_PROVED_LOG": "1"},
            )
            verified = "kova-proved: verified cert" in cert_stderr

            if n == ns[0]:
                out1 = _run_checked([bin_stock_n]).stdout.strip()
                out2 = _run_checked([bin_proved_n]).stdout.strip()
                if out1 != out2:
                    raise RuntimeError(f"Exp3 output mismatch at N={n}: {out1} != {out2}")
                n64_runtime_check = f"N={n} stock={out1} == proved={out2}"

            # 3b) Single-block control (`[release] checks = false`) isolating select_memory.kova
            # on IDENTICAL single-block MIR for stock kova vs kova_proved!
            pkg_sb = os.path.join(td, "pkg_sb")
            shutil.copytree(pkg, pkg_sb)
            with open(os.path.join(pkg_sb, "kova.toml"), "w", encoding="utf-8") as f:
                f.write('name = "scale_test"\nversion = "0.1.0"\n\n[release]\nchecks = false\n')

            stock_sb_ms, _, _ = _time_compile(
                tools["kova"], pkg_sb, td, "stock_sb", reps=reps
            )
            proved_sb_ms, _, _ = _time_compile(
                tools["kova_proved"], pkg_sb, td, "proved_sb", reps=reps
            )

            patch_delta_ms = round(proved_sb_ms - stock_sb_ms, 2)
            rows.append(
                {
                    "n_loads": n,
                    "kprove_ms": kprove_ms,
                    "cert_verified": verified,
                    "stock_checked_ms": stock_checked_ms,
                    "proved_nocert_ms": proved_nocert_ms,
                    "proved_cert_v4_ms": proved_cert_ms,
                    "ratio_proved_cert_over_stock_checked": round(
                        proved_cert_ms / stock_checked_ms, 3
                    ),
                    "stock_single_block_ms": stock_sb_ms,
                    "proved_single_block_ms": proved_sb_ms,
                    "ratio_single_block_proved_over_stock": round(
                        proved_sb_ms / stock_sb_ms, 3
                    ),
                    "isolated_patch_delta_ms": patch_delta_ms,
                }
            )

    # Compute consecutive and overall scaling exponents
    transitions: list[dict[str, Any]] = []
    for a, b in zip(rows, rows[1:]):
        n1, n2 = a["n_loads"], b["n_loads"]
        transitions.append(
            {
                "from_n": n1,
                "to_n": n2,
                "alpha_stock_checked": _scaling_exponent(
                    n1, a["stock_checked_ms"], n2, b["stock_checked_ms"]
                ),
                "alpha_proved_cert_v4": _scaling_exponent(
                    n1, a["proved_cert_v4_ms"], n2, b["proved_cert_v4_ms"]
                ),
                "alpha_stock_single_block": _scaling_exponent(
                    n1, a["stock_single_block_ms"], n2, b["stock_single_block_ms"]
                ),
                "alpha_proved_single_block": _scaling_exponent(
                    n1, a["proved_single_block_ms"], n2, b["proved_single_block_ms"]
                ),
                "alpha_isolated_patch_delta": _scaling_exponent(
                    n1,
                    max(a["isolated_patch_delta_ms"], 0.01),
                    n2,
                    max(b["isolated_patch_delta_ms"], 0.01),
                ),
            }
        )

    last_tr = transitions[-1] if transitions else {}
    last_row = rows[-1] if rows else {}
    is_superlinear = (
        (last_tr.get("alpha_proved_cert_v4") or 0.0) >= 1.8
        and (last_row.get("ratio_single_block_proved_over_stock") or 1.0) >= 2.0
    )

    return {
        "reps_per_point": reps,
        "runtime_parity_check": n64_runtime_check,
        "rows": rows,
        "transitions": transitions,
        "overall_exponent_256_to_2048": {
            "stock_single_block": _scaling_exponent(
                rows[1]["n_loads"],
                rows[1]["stock_single_block_ms"],
                rows[-1]["n_loads"],
                rows[-1]["stock_single_block_ms"],
            )
            if len(rows) >= 2
            else None,
            "proved_single_block": _scaling_exponent(
                rows[1]["n_loads"],
                rows[1]["proved_single_block_ms"],
                rows[-1]["n_loads"],
                rows[-1]["proved_single_block_ms"],
            )
            if len(rows) >= 2
            else None,
            "isolated_patch_delta": _scaling_exponent(
                rows[1]["n_loads"],
                max(rows[1]["isolated_patch_delta_ms"], 0.01),
                rows[-1]["n_loads"],
                max(rows[-1]["isolated_patch_delta_ms"], 0.01),
            )
            if len(rows) >= 2
            else None,
        },
        "verdict": (
            "CONFIRMED_SUPERLINEAR_AT_LARGE_SINGLE_BLOCK"
            if is_superlinear
            else "LINEAR_OR_NEGLIGIBLE"
        ),
    }


# ---------------------------------------------------------------------------
# Experiment 4: Allocation & Memory Footprint Audit of aq_pilot & rust_bridge
# ---------------------------------------------------------------------------


def _find_single(pattern: str, *, exclude_suffix: str = "") -> str:
    matches = sorted(glob.glob(pattern))
    if exclude_suffix:
        matches = [m for m in matches if not m.endswith(exclude_suffix)]
    if not matches:
        raise FileNotFoundError(f"No binary matched pattern: {pattern}")
    # Prefer most recently modified artifact
    matches.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return matches[0]


def run_experiment_4() -> dict[str, Any]:
    """Audit binary sizes, peak RSS, and static zero-allocation disassembly in aq_pilot & rust_bridge."""
    aq_pilot_bin = os.path.join(LANG_ROOT, "aq_pilot", "kova-out", "release", "aq_pilot")
    bridge_dylib = _find_single(
        os.path.join(
            LANG_ROOT,
            "rust_bridge",
            "rust_crate",
            "target",
            "release",
            "build",
            "aq_kova_bridge-*",
            "out",
            "kova_lib",
            "libaq_bridge.dylib",
        )
    )
    bridge_static = os.path.join(os.path.dirname(bridge_dylib), "libaq_bridge.a")
    ffi_parity_bin = _find_single(
        os.path.join(
            LANG_ROOT,
            "rust_bridge",
            "rust_crate",
            "target",
            "release",
            "deps",
            "ffi_parity-*",
        ),
        exclude_suffix=".d",
    )

    # Binary size & Mach-O segment footprints
    sizes = {
        "aq_pilot": parse_size_m(aq_pilot_bin),
        "libaq_bridge_dylib": parse_size_m(bridge_dylib),
        "libaq_bridge_a_bytes": os.path.getsize(bridge_static) if os.path.isfile(bridge_static) else 0,
        "rust_ffi_parity_exe": parse_size_m(ffi_parity_bin),
    }

    # Dynamic RSS & PMU telemetry
    aq_pilot_dyn = measure_command_time_l([aq_pilot_bin], reps=3, warmup=0)
    ffi_parity_dyn = measure_command_time_l([ffi_parity_bin], reps=5, warmup=1)

    # Static disassembly zero-alloc verification on //@ no_alloc hot functions
    audit_targets = [
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_dot_u32_simd"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_may_report"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_authorize_action"),
        ("libaq_bridge.dylib", bridge_dylib, "AgentKind.authorize_action"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_validate_command_prefix"),
        ("libaq_bridge.dylib", bridge_dylib, "validate_command_prefix"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_budget_reached"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_shown_cents"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_team_run_is_terminal"),
        ("libaq_bridge.dylib", bridge_dylib, "aq_bridge_step_attempt_has_ended"),
        ("aq_pilot", aq_pilot_bin, "AgentKind.authorize_action"),
        ("aq_pilot", aq_pilot_bin, "validate_command_prefix"),
        ("aq_pilot", aq_pilot_bin, "action_behind_tool"),
        ("aq_pilot", aq_pilot_bin, "run_pure_benchmark"),
    ]

    # Cache disassembly per binary to avoid redundant otool runs
    disasm_cache: dict[str, dict[str, Any]] = {}
    audited_functions: list[dict[str, Any]] = []
    all_zero_alloc = True

    for bin_label, bpath, fn_query in audit_targets:
        if bpath not in disasm_cache:
            funcs, is_stripped = disassemble_binary(bpath)
            disasm_cache[bpath] = {"funcs": funcs, "is_stripped": is_stripped}
        info = inspect_binary(bpath, fn_query)
        prof = info["profile"]
        f = prof["function"]
        lp = prof["primary_loop"]
        if not f["zero_alloc_verified"]:
            all_zero_alloc = False
        audited_functions.append(
            {
                "artifact": bin_label,
                "query": fn_query,
                "symbol": prof["symbol"],
                "instructions": f["instructions"],
                "code_bytes": f["code_bytes"],
                "icache_lines_128b": f["icache_lines_128b"],
                "calls": f["calls"],
                "callees": f["callees"],
                "alloc_calls": f["alloc_calls"],
                "zero_alloc_verified": f["zero_alloc_verified"],
                "panic_or_check_guards": f["panic_or_check_guards"],
                "primary_loop_summary": (
                    {
                        "instructions": lp["instructions"],
                        "fused_mla_ops": lp["fused_mla_ops"],
                        "neon_total_ops": lp["neon_total_ops"],
                        "panic_or_check_guards": lp["panic_or_check_guards"],
                        "stack_spills_total": lp["stack_spills_total"],
                    }
                    if lp
                    else None
                ),
            }
        )

    return {
        "artifacts": {
            "aq_pilot": aq_pilot_bin,
            "libaq_bridge_dylib": bridge_dylib,
            "libaq_bridge_a": bridge_static,
            "rust_ffi_parity_exe": ffi_parity_bin,
        },
        "binary_sizes": sizes,
        "dynamic_telemetry": {
            "aq_pilot_full_slice": {k: v for k, v in aq_pilot_dyn.items() if k != "samples"},
            "rust_ffi_parity": {k: v for k, v in ffi_parity_dyn.items() if k != "samples"},
        },
        "zero_alloc_audit": {
            "all_zero_alloc_verified": all_zero_alloc,
            "total_audited": len(audited_functions),
            "functions": audited_functions,
        },
    }


def run_full_suite() -> dict[str, Any]:
    """Run hardware topology probe + Experiments 1-4 and return full raw JSON payload."""
    tools = resolve_tools()
    t0 = time.perf_counter()
    topo = query_m3_topology()
    versions = _tool_versions(tools)
    exp1 = run_experiment_1(tools)
    exp2 = run_experiment_2(tools)
    exp3 = run_experiment_3(tools)
    exp4 = run_experiment_4()
    total_s = round(time.perf_counter() - t0, 2)
    return {
        "schema_version": "m3-prof-v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "suite_duration_s": total_s,
        "hardware": topo,
        "toolchain_versions": versions,
        "experiment_1_arm64_inner_loops": exp1,
        "experiment_2_cache_locality": exp2,
        "experiment_3_r4_s6_scaling": exp3,
        "experiment_4_footprint_and_zero_alloc": exp4,
    }
