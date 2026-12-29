#!/usr/bin/env python3
"""Reproducible Stage 6 Direct VIR A/B Benchmark Harness (`bench/stage6_vir_ab.py`).

Compares baseline pre-Direct-VIR commit (`5076129`, A) against HEAD (B) using
counterbalanced ABBA repetition order, isolated temp git worktrees (always cleaned up),
and identical solver/compiler binaries.

Modes:
  --mode elseif   Counterbalanced ABBA benchmark on 1 / 12 / 24 / 64 `else if` branch
                  classifiers (wall_ms, verify_ms, RSS, SMT script bytes, declare-const
                  count, and Z3+cvc5 parity). Writes `bench/results/stage6-vir-elseif-ab.json`.
  --mode all      Runs `--mode elseif` AND strictly verifies presence & schema integrity of the
                  complete 4-criteria Stage 6 A/B report (`bench/results/stage6-vir-ab-full.json`,
                  overrideable via `--full-report`), exiting non-zero if missing or incomplete.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

LANG_ROOT = Path(__file__).resolve().parent.parent
CREAD = LANG_ROOT / "vendor/cread/macos-arm64"
DEFAULT_BASE_REV = "5076129"
DEFAULT_ELSEIF_OUT = LANG_ROOT / "bench/results/stage6-vir-elseif-ab.json"
DEFAULT_FULL_REPORT = LANG_ROOT / "bench/results/stage6-vir-ab-full.json"

REQUIRED_FULL_REPORT_SECTIONS = (
    "meta",
    "suite0_kprove_toolchain",
    "suite1_regular_builds_tests",
    "suite2_incremental_verify",
    "suite3_parallel_8_worktrees",
    "suite4_user_binary_and_runtime",
)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def verify_full_report(report_path: Path) -> dict[str, Any]:
    """Validate that the full 4-criteria Stage 6 A/B report exists and has all required sections."""
    if not report_path.is_file():
        raise FileNotFoundError(
            f"missing required full Stage 6 A/B report at {report_path}; "
            "run bench/stage6_vir_full_gate.py first"
        )
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in full report {report_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"full report {report_path} must be a JSON object")
    missing = [
        key
        for key in REQUIRED_FULL_REPORT_SECTIONS
        if key not in data or not isinstance(data[key], dict) or not data[key]
    ]
    if missing:
        raise ValueError(
            f"incomplete full report {report_path}; missing or empty required sections: {', '.join(missing)}"
        )
    return {
        "path": str(report_path),
        "sha256": sha256_file(report_path),
        "sections": list(REQUIRED_FULL_REPORT_SECTIONS),
        "meta": data["meta"],
    }


def percentile(vals: list[float], p: float) -> float:
    s = sorted(vals)
    if not s:
        return 0.0
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * (p / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return s[int(k)]
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(vals: list[float]) -> dict[str, Any]:
    s = sorted(vals)
    return {
        "n": len(s),
        "p50": round(statistics.median(s), 2),
        "p95": round(percentile(s, 95), 2),
        "min": round(s[0], 2),
        "max": round(s[-1], 2),
        "stdev": round(statistics.stdev(s), 2) if len(s) >= 2 else 0.0,
        "runs": [round(x, 2) for x in vals],
    }


def pct_delta(b: float, a: float) -> float:
    if a == 0:
        return 0.0
    return round((b - a) / a * 100.0, 2)


def run_time_l(
    cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None
) -> dict[str, Any]:
    t0 = time.perf_counter()
    p = subprocess.run(
        ["/usr/bin/time", "-l", *cmd],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
    )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    if p.returncode != 0:
        raise RuntimeError(
            f"command failed rc={p.returncode}: {cmd}\nSTDOUT:\n{p.stdout[-1500:]}\nSTDERR:\n{p.stderr[-1500:]}"
        )
    rss = 0
    m = re.search(r"(\d+)\s+maximum resident set size", p.stderr)
    if m:
        rss = int(m.group(1))
    return {
        "wall_ms": wall_ms,
        "rss_mib": rss / (1024 * 1024),
        "stdout": p.stdout,
        "stderr": p.stderr,
    }


def gen_elseif_source(n: int) -> str:
    lines = [
        f"//@ ensures result <= {n}",
        f"//@ ensures x < {n} ==> result == x + 1",
        f"//@ ensures x >= {n} ==> result == 0",
        f"pub fn classify_{n}(x: u32) u32 {{",
        "    var r: u32 = 0",
    ]
    for i in range(n):
        head = "    if" if i == 0 else "    } else if"
        lines.append(f"{head} x == {i} {{")
        lines.append(f"        r = {i + 1}")
    lines.extend(
        [
            "    } else {",
            "        r = 0",
            "    }",
            "    return r",
            "}",
            "",
        ]
    )
    return "\n".join(lines)


def build_kprove_in(repo_dir: Path) -> Path:
    env = os.environ.copy()
    env["LIBRARY_PATH"] = str(CREAD)
    env["CPATH"] = str(CREAD)
    subprocess.run(
        ["kova", "build", "--release"],
        cwd=str(repo_dir / "kprove"),
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return repo_dir / "kprove/kova-out/release/kprove"


def run_elseif_ab(base_rev: str, reps: int, out_path: Path) -> dict[str, Any]:
    head_rev = subprocess.check_output(
        ["git", "-C", str(LANG_ROOT), "rev-parse", "--short", "HEAD"], text=True
    ).strip()
    kova_ver = subprocess.check_output(["kova", "--version"], text=True).strip()
    z3_ver = subprocess.check_output(["z3", "--version"], text=True).strip()
    cvc5_ver = subprocess.check_output(["cvc5", "--version"], text=True).splitlines()[0].strip()

    tmp = Path(tempfile.mkdtemp(prefix="stage6-elseif-ab."))
    wt_a = tmp / "wt_base"
    try:
        subprocess.run(
            ["git", "-C", str(LANG_ROOT), "worktree", "add", "--detach", str(wt_a), base_rev],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        kprove_a = build_kprove_in(wt_a)
        kprove_b = build_kprove_in(LANG_ROOT)

        results: dict[str, Any] = {
            "meta": {
                "rev_A": base_rev,
                "rev_B": f"{head_rev}+worktree",
                "kprove_A_sha256": sha256_file(kprove_a)[:16],
                "kprove_B_sha256": sha256_file(kprove_b)[:16],
                "kova_version": kova_ver,
                "z3_version": z3_ver,
                "cvc5_version": cvc5_ver,
                "reps_per_side": reps,
                "order": "ABBA counterbalanced",
            },
            "branches": {},
        }

        pair_pattern = ["A", "B", "B", "A"]
        schedule: list[str] = []
        a_count = b_count = 0
        idx = 0
        while a_count < reps or b_count < reps:
            side = pair_pattern[idx % 4]
            idx += 1
            if side == "A" and a_count < reps:
                schedule.append("A")
                a_count += 1
            elif side == "B" and b_count < reps:
                schedule.append("B")
                b_count += 1

        for n in (1, 12, 24, 64):
            src_path = tmp / f"classify_{n}.kova"
            src_path.write_text(gen_elseif_source(n), encoding="utf-8")

            probe_path = tmp / f"classify_{n}_probe.kova"
            probe_path.write_text(
                gen_elseif_source(n).replace(f"ensures result <= {n}", f"ensures result < {n}", 1),
                encoding="utf-8",
            )
            smt_stats: dict[str, dict[str, int]] = {}
            for side, kp in (("A", kprove_a), ("B", kprove_b)):
                p_smt = subprocess.run(
                    [str(kp), "--dump-smt", "--no-cache", str(probe_path)],
                    capture_output=True,
                    text=True,
                )
                assert p_smt.returncode == 1, f"{side} probe rc={p_smt.returncode}"
                m_smt = re.search(r"--- smt ---\n(.*?)  --- end ---", p_smt.stdout, re.S)
                txt = m_smt.group(1) if m_smt else p_smt.stdout
                smt_stats[side] = {
                    "smt_bytes": len(txt.encode("utf-8")),
                    "declare_const_count": len(re.findall(r"^\(declare-const ", txt, re.M)),
                    "assert_count": len(re.findall(r"^\(assert ", txt, re.M)),
                }

            subprocess.run(
                [str(kprove_b), "--solver=both", "--no-cache", str(src_path)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            for kp in (kprove_a, kprove_b):
                subprocess.run(
                    [str(kp), "--no-cache", "--json", "--stats", str(src_path)],
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )

            wall: dict[str, list[float]] = {"A": [], "B": []}
            verify: dict[str, list[float]] = {"A": [], "B": []}
            rss: dict[str, list[float]] = {"A": [], "B": []}

            for side in schedule:
                kp = kprove_a if side == "A" else kprove_b
                r = run_time_l([str(kp), "--no-cache", "--json", "--stats", str(src_path)])
                data = json.loads(r["stdout"])
                assert data["exit_code"] == 0, f"{side} failed on n={n}: {data}"
                wall[side].append(r["wall_ms"])
                verify[side].append(float(data["stats"]["verify_ms"]))
                rss[side].append(r["rss_mib"])

            w_a = summarize(wall["A"])
            w_b = summarize(wall["B"])
            v_a = summarize(verify["A"])
            v_b = summarize(verify["B"])
            r_a = summarize(rss["A"])
            r_b = summarize(rss["B"])

            results["branches"][str(n)] = {
                "smt": {
                    "A": smt_stats["A"],
                    "B": smt_stats["B"],
                    "bytes_delta_pct": pct_delta(
                        smt_stats["B"]["smt_bytes"], smt_stats["A"]["smt_bytes"]
                    ),
                },
                "wall_ms": {"A": w_a, "B": w_b, "delta_pct": pct_delta(w_b["p50"], w_a["p50"])},
                "verify_ms": {"A": v_a, "B": v_b, "delta_pct": pct_delta(v_b["p50"], v_a["p50"])},
                "rss_mib": {"A": r_a, "B": r_b, "delta_pct": pct_delta(r_b["p50"], r_a["p50"])},
                "z3_cvc5_both_proved": True,
            }

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        return results
    finally:
        if wt_a.exists():
            subprocess.run(
                ["git", "-C", str(LANG_ROOT), "worktree", "remove", "--force", str(wt_a)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 6 Direct VIR A/B benchmark harness")
    ap.add_argument("--mode", choices=["elseif", "all"], default="elseif")
    ap.add_argument("--base-rev", default=DEFAULT_BASE_REV)
    ap.add_argument("--reps", type=int, default=8)
    ap.add_argument("--out", type=Path, default=DEFAULT_ELSEIF_OUT)
    ap.add_argument(
        "--full-report",
        type=Path,
        default=DEFAULT_FULL_REPORT,
        help="Path to the complete 4-criteria Stage 6 A/B report required by --mode all",
    )
    args = ap.parse_args(argv)

    full_info: dict[str, Any] | None = None
    if args.mode == "all":
        try:
            full_info = verify_full_report(args.full_report)
        except (FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    res = run_elseif_ab(args.base_rev, args.reps, args.out)
    print(f"Wrote {args.out}")
    print(f"rev_A={res['meta']['rev_A']} vs rev_B={res['meta']['rev_B']} (reps={args.reps}, ABBA)")
    print(
        f"{'Branches':>8} | {'Decls A->B':>10} | {'SMT B A->B':>15} | "
        f"{'Wall p50 A->B (delta)':>24} | {'Verify p50 A->B':>17}"
    )
    print("-" * 86)
    for k in ("1", "12", "24", "64"):
        b = res["branches"][k]
        da, db = b["smt"]["A"]["declare_const_count"], b["smt"]["B"]["declare_const_count"]
        sa, sb = b["smt"]["A"]["smt_bytes"], b["smt"]["B"]["smt_bytes"]
        wa, wb, wd = b["wall_ms"]["A"]["p50"], b["wall_ms"]["B"]["p50"], b["wall_ms"]["delta_pct"]
        va, vb = b["verify_ms"]["A"]["p50"], b["verify_ms"]["B"]["p50"]
        print(
            f"{k:>8} | {da:>4} -> {db:<4} | {sa:>6} -> {sb:<6} | "
            f"{wa:>6.2f} -> {wb:<6.2f} ({wd:+.2f}%) | {va:>6.1f} -> {vb:<6.1f}"
        )

    if args.mode == "all":
        try:
            full_info = verify_full_report(args.full_report)
        except (FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(
            f"Verified full Stage 6 A/B report: {full_info['path']} "
            f"(sha256={full_info['sha256'][:16]}, sections={len(full_info['sections'])})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
