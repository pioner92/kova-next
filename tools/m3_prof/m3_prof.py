#!/usr/bin/env python3
"""Apple Silicon M3 Max Hardware Profiler & Microarchitecture Benchmark Suite.

CLI modes:
  m3_prof.py topo [--json]
  m3_prof.py inspect <binary> [--fn <symbol_substr>] [--json]
  m3_prof.py compare --left <bin1> --right <bin2> [--fn <sym1>] [--fn2 <sym2>] [--json]
  m3_prof.py audit <binary> --fn <sym1> [--fn <sym2> ...] [--json]
  m3_prof.py suite --out-json <raw.json> --out-md <report.md>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

# Ensure sibling modules under tools/m3_prof/ are importable regardless of CWD.
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from arm64_disasm import compare_binaries, inspect_binary
from experiments import run_full_suite
from hw_topo import query_m3_topology
from report_md import render_markdown_report


def _print_topo_human(topo: dict[str, Any]) -> None:
    p0 = topo["perflevel0"]
    p1 = topo["perflevel1"]
    print(f"CPU: {topo['cpu_brand']} ({topo['physical_cpu']} cores: {p0['cores']}P + {p1['cores']}E)")
    print(f"OS:  macOS {topo['macos_version']} ({topo['kernel']}) | Memory: {topo['memsize_gib']} GiB")
    print(f"Cache line: {topo['cacheline_bytes']} B")
    print(
        f"  P-cores: L1I={p0['l1i_bytes']//1024} KiB, L1D={p0['l1d_bytes']//1024} KiB, "
        f"L2={p0['l2_bytes']//(1024*1024)} MiB ({p0['cpus_per_l2']} cores/L2, {p0['l2_clusters']} clusters)"
    )
    print(
        f"  E-cores: L1I={p1['l1i_bytes']//1024} KiB, L1D={p1['l1d_bytes']//1024} KiB, "
        f"L2={p1['l2_bytes']//(1024*1024)} MiB ({p1['cpus_per_l2']} cores/L2)"
    )
    feats = topo["arm_features"]
    on = [k for k, v in feats.items() if isinstance(v, bool) and v]
    off = [k for k, v in feats.items() if isinstance(v, bool) and not v]
    print(f"  ISA ON:  {', '.join(on)}")
    print(f"  ISA OFF: {', '.join(off)}")


def _print_inspect_human(res: dict[str, Any]) -> None:
    prof = res["profile"]
    fn = prof["function"]
    lp = prof["primary_loop"]
    print(f"Binary: {res['binary']} (stripped={res['is_stripped']})")
    print(f"Symbol: {prof['symbol']} [{prof['start_addr']}..{prof['end_addr']}]")
    print(
        f"Function: {fn['instructions']} insts ({fn['code_bytes']} B, "
        f"{fn['icache_lines_64b']}x64B / {fn['icache_lines_128b']}x128B icache lines)"
    )
    print(
        f"  NEON: {fn['neon_total_ops']} total ({fn['neon_alu_ops']} ALU, "
        f"{fn['fused_mla_ops']} fused MLA, {fn['neon_mem_ops']} vec mem, "
        f"{fn['neon_density_pct']}% density)"
    )
    print(
        f"  Scalar: {fn['scalar_alu_ops']} ALU, {fn['scalar_mem_ops']} mem | "
        f"Branches: {fn['branches_total']} ({fn['branches_cond']} cond) | "
        f"Panic/check guards: {fn['panic_or_check_guards']}"
    )
    print(
        f"  Body stack spills (excl prologue/epilogue): {fn['stack_spills_total']} "
        f"(sp={fn['stack_spills_sp']}, x29/fp={fn['stack_spills_fp_x29']})"
    )
    print(
        f"  Calls: {fn['calls']} ({', '.join(fn['callees']) if fn['callees'] else 'none'}) | "
        f"Zero-alloc verified: {fn['zero_alloc_verified']} (alloc_calls={len(fn['alloc_calls'])})"
    )
    if lp:
        print(
            f"Primary Inner Loop [{lp['start_addr']}..{lp['end_addr']}] "
            f"(backedge={lp['backedge_mnemonic']}, loops_detected={prof['loop_count']}):"
        )
        print(
            f"  {lp['instructions']} insts ({lp['code_bytes']} B, {lp['icache_lines_128b']}x128B lines) | "
            f"NEON={lp['neon_total_ops']} (MLA={lp['fused_mla_ops']}, {lp['neon_density_pct']}%) | "
            f"Guards={lp['panic_or_check_guards']} | Spills={lp['stack_spills_total']} "
            f"(sp={lp['stack_spills_sp']}, fp={lp['stack_spills_fp_x29']})"
        )
    else:
        print("Primary Inner Loop: none detected (branchless / straight-line function)")


def _print_compare_human(res: dict[str, Any]) -> None:
    lf = res["left"]["profile"]
    rf = res["right"]["profile"]
    ll = lf["primary_loop"]
    rl = rf["primary_loop"]
    d = res["delta"]
    print(f"LEFT:  {res['left']['binary']} :: {lf['symbol']}")
    print(f"RIGHT: {res['right']['binary']} :: {rf['symbol']}")
    print(
        f"Function insts: {lf['function']['instructions']} -> {rf['function']['instructions']} "
        f"(delta {d['function_instructions_delta']:+d}, bytes {d['function_code_bytes_delta']:+d})"
    )
    print(
        f"Function panic guards: {lf['function']['panic_or_check_guards']} -> "
        f"{rf['function']['panic_or_check_guards']} (delta {d['function_panic_guards_delta']:+d})"
    )
    if ll and rl:
        print(
            f"Inner Loop insts: {ll['instructions']} -> {rl['instructions']} "
            f"(delta {d['loop_instructions_delta']:+d}, ratio {d.get('loop_instruction_ratio_right_over_left')}x)"
        )
        print(
            f"Inner Loop fused MLA: {ll['fused_mla_ops']} -> {rl['fused_mla_ops']} "
            f"(delta {d['loop_fused_mla_delta']:+d}) | NEON density: "
            f"{ll['neon_density_pct']}% -> {rl['neon_density_pct']}%"
        )
        print(
            f"Inner Loop panic guards: {ll['panic_or_check_guards']} -> {rl['panic_or_check_guards']} "
            f"(delta {d['loop_panic_guards_delta']:+d}) | Stack spills: "
            f"{ll['stack_spills_total']} -> {rl['stack_spills_total']} (delta {d['loop_stack_spills_delta']:+d})"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="m3_prof.py",
        description="Apple Silicon M3 Max ARM64 Disassembly Profiler & Microarchitecture Benchmark Suite",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_topo = sub.add_parser("topo", help="Query Apple Silicon hardware topology via sysctl")
    p_topo.add_argument("--json", action="store_true", help="Output JSON")

    p_ins = sub.add_parser("inspect", help="Disassemble and profile a compiled Mach-O function")
    p_ins.add_argument("binary", help="Path to Mach-O executable or dylib")
    p_ins.add_argument("--fn", default="auto", help="Symbol substring to inspect (default: auto hottest)")
    p_ins.add_argument("--json", action="store_true", help="Output JSON")

    p_cmp = sub.add_parser("compare", help="Compare two compiled Mach-O functions side-by-side")
    p_cmp.add_argument("--left", required=True, help="Left Mach-O binary")
    p_cmp.add_argument("--right", required=True, help="Right Mach-O binary")
    p_cmp.add_argument("--fn", default="auto", help="Left symbol substring (and default for right)")
    p_cmp.add_argument("--fn2", default=None, help="Right symbol substring (defaults to --fn)")
    p_cmp.add_argument("--json", action="store_true", help="Output JSON")

    p_aud = sub.add_parser("audit", help="Verify zero-allocation disassembly on one or more functions")
    p_aud.add_argument("binary", help="Path to Mach-O binary or dylib")
    p_aud.add_argument("--fn", action="append", required=True, help="Function substring to audit (repeatable)")
    p_aud.add_argument("--json", action="store_true", help="Output JSON")

    p_suite = sub.add_parser("suite", help="Run full empirical M3 Max benchmark suite (Experiments 1-4)")
    p_suite.add_argument("--out-json", required=True, help="Path to write raw JSON results")
    p_suite.add_argument("--out-md", required=True, help="Path to write Markdown report")

    args = parser.parse_args(argv)

    if args.cmd == "topo":
        topo = query_m3_topology()
        if args.json:
            print(json.dumps(topo, indent=2))
        else:
            _print_topo_human(topo)
        return 0

    if args.cmd == "inspect":
        res = inspect_binary(args.binary, args.fn)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            _print_inspect_human(res)
        return 0

    if args.cmd == "compare":
        res = compare_binaries(args.left, args.right, args.fn, args.fn2)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            _print_compare_human(res)
        return 0

    if args.cmd == "audit":
        rows = []
        all_ok = True
        for q in args.fn:
            info = inspect_binary(args.binary, q)
            f = info["profile"]["function"]
            ok = bool(f["zero_alloc_verified"])
            if not ok:
                all_ok = False
            rows.append(
                {
                    "query": q,
                    "symbol": info["profile"]["symbol"],
                    "instructions": f["instructions"],
                    "callees": f["callees"],
                    "alloc_calls": f["alloc_calls"],
                    "zero_alloc_verified": ok,
                }
            )
        payload = {"binary": os.path.abspath(args.binary), "all_zero_alloc_verified": all_ok, "functions": rows}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            for r in rows:
                status = "PASS (0 alloc calls)" if r["zero_alloc_verified"] else f"FAIL ({r['alloc_calls']})"
                print(f"{r['symbol']}: {status} | insts={r['instructions']} | callees={r['callees']}")
        return 0 if all_ok else 1

    if args.cmd == "suite":
        data = run_full_suite()
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
        os.makedirs(os.path.dirname(os.path.abspath(args.out_md)), exist_ok=True)
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        md = render_markdown_report(data)
        with open(args.out_md, "w", encoding="utf-8") as f:
            f.write(md)
        print(f"Wrote raw JSON: {args.out_json}")
        print(f"Wrote Markdown: {args.out_md}")
        print(f"Suite duration: {data['suite_duration_s']} s")
        print(f"R4 s6 verdict:  {data['experiment_3_r4_s6_scaling']['verdict']}")
        print(f"Zero-alloc:     {data['experiment_4_footprint_and_zero_alloc']['zero_alloc_audit']['all_zero_alloc_verified']}")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
