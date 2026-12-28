#!/usr/bin/env python3
"""Strict interleaved A/B acceptance gate: Baseline 5076129 (A) vs Direct VIR (B).

Covers all 4 criteria:
  1. Regular user-project builds & tests (cold/warm kova check, kova build --release, kova test)
  2. Incremental verification (leaf edit & dependent contract edit: VC recompute, cache hit rate,
     full edit -> build -> test -> prove pipeline)
  3. 8 parallel git worktrees (cold, warm, divergent edits: P50/P95, wall-clock, peak concurrent RSS,
     CPU, actual physical disk incl. shared caches + release outputs, zero stale reuse, plus
     interleaved 5-rep kprove compiler-build RSS check)
  4. Real user-project release binary size, cold startup, certificate parity, and representative
     runtime benchmarks (aq_pilot + kova_proved stage4_bench dot_simd/sum_simd/tightloop).
"""

from __future__ import annotations

import concurrent.futures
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
import threading
import time
from pathlib import Path
from typing import Any

LANG = Path(__file__).resolve().parent.parent
CREAD = LANG / "vendor/cread/macos-arm64"
KOVA_PROVED = LANG / "kova_fork/src_work/kova-out/release/kova_proved"
OUT_JSON = LANG / "bench/results/stage6-vir-ab-full.json"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def percentile(vals: list[float], p: float) -> float:
    s = sorted(vals)
    if not s:
        return 0.0
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] + (s[c] - s[f]) * (k - f)


def summarize(vals: list[float]) -> dict[str, Any]:
    s = sorted(vals)
    med = statistics.median(s)
    p95 = percentile(s, 95)
    std = statistics.stdev(s) if len(s) >= 2 else 0.0
    return {
        "n": len(s),
        "p50": round(med, 2),
        "p95": round(p95, 2),
        "min": round(s[0], 2),
        "max": round(s[-1], 2),
        "stdev": round(std, 2),
        "runs": [round(x, 2) for x in vals],
    }


def pct_delta(b: float, a: float) -> float:
    if a == 0:
        return 0.0
    return round((b - a) / a * 100.0, 2)


def run_time_l(
    cmd: list[str], cwd: Path | str | None = None, env: dict[str, str] | None = None, check: bool = True
) -> dict[str, Any]:
    t0 = time.perf_counter()
    p = subprocess.run(
        ["/usr/bin/time", "-l", *cmd],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
    )
    dt_ms = (time.perf_counter() - t0) * 1000.0
    if check and p.returncode != 0:
        raise RuntimeError(
            f"cmd failed rc={p.returncode}: {cmd}\nSTDOUT:\n{p.stdout[-1500:]}\nSTDERR:\n{p.stderr[-1500:]}"
        )
    rss = foot = insts = 0
    m = re.search(r"(\d+)\s+maximum resident set size", p.stderr)
    if m:
        rss = int(m.group(1))
    m = re.search(r"(\d+)\s+peak memory footprint", p.stderr)
    if m:
        foot = int(m.group(1))
    m = re.search(r"(\d+)\s+instructions retired", p.stderr)
    if m:
        insts = int(m.group(1))
    return {
        "rc": p.returncode,
        "wall_ms": dt_ms,
        "rss_mib": rss / (1024 * 1024),
        "footprint_mib": foot / (1024 * 1024),
        "insts_m": insts / 1e6,
        "stdout": p.stdout,
        "stderr": p.stderr,
    }


def du_kib(path: Path) -> int:
    if not path.exists():
        return 0
    out = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, check=True).stdout
    return int(out.split()[0])


def parse_kprove_stats(stdout: str) -> dict[str, int]:
    res: dict[str, int] = {}
    for m in re.finditer(r"\b([a-z_]+)=(\d+)\b", stdout):
        res[m.group(1)] = int(m.group(2))
    return res


def size_m_text(bin_path: Path) -> tuple[int, int]:
    fsize = bin_path.stat().st_size
    out = subprocess.run(["size", "-m", str(bin_path)], capture_output=True, text=True, check=True).stdout
    m = re.search(r"Section __text:\s*(\d+)", out)
    return fsize, int(m.group(1)) if m else 0


class ProcTreeSampler:
    """Samples aggregate RSS (MiB) and CPU (%) of descendant processes while a parallel wave runs."""

    def __init__(self, root_pid: int, interval: float = 0.025):
        self.root_pid = root_pid
        self.interval = interval
        self.peak_rss_mib = 0.0
        self.peak_cpu_pct = 0.0
        self.samples = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> dict[str, float]:
        self._stop.set()
        self._thread.join(timeout=2.0)
        return {
            "peak_concurrent_rss_mib": round(self.peak_rss_mib, 2),
            "peak_concurrent_cpu_pct": round(self.peak_cpu_pct, 1),
            "samples": self.samples,
        }

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                out = subprocess.run(
                    ["ps", "-axo", "pid=,ppid=,rss=,%cpu="],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                ).stdout
                children: dict[int, list[int]] = {}
                stats: dict[int, tuple[int, float]] = {}
                for line in out.splitlines():
                    parts = line.split()
                    if len(parts) != 4:
                        continue
                    pid, ppid = int(parts[0]), int(parts[1])
                    rss_kb, cpu = int(parts[2]), float(parts[3])
                    children.setdefault(ppid, []).append(pid)
                    stats[pid] = (rss_kb, cpu)
                # BFS from root_pid (exclude root python process itself to measure worker+tool RSS/CPU)
                q = list(children.get(self.root_pid, []))
                visited: set[int] = set()
                tot_rss_kb = 0
                tot_cpu = 0.0
                while q:
                    cur = q.pop()
                    if cur in visited:
                        continue
                    visited.add(cur)
                    if cur in stats:
                        tot_rss_kb += stats[cur][0]
                        tot_cpu += stats[cur][1]
                    q.extend(children.get(cur, []))
                rss_mib = tot_rss_kb / 1024.0
                if rss_mib > self.peak_rss_mib:
                    self.peak_rss_mib = rss_mib
                if tot_cpu > self.peak_cpu_pct:
                    self.peak_cpu_pct = tot_cpu
                self.samples += 1
            except Exception:
                pass
            self._stop.wait(self.interval)


def make_isolated_xdg(td: Path) -> Path:
    xdg = td / "xdg"
    (xdg / "kova").mkdir(parents=True, exist_ok=True)
    os.symlink(os.path.expanduser("~/.cache/kova/deps"), xdg / "kova/deps")
    return xdg


def main() -> int:
    ab_root = Path(tempfile.mkdtemp(prefix="stage6-ab-"))
    repo_a = ab_root / "repo_A"
    try:
        print(f"=== Workspace: {ab_root} ===", flush=True)
        # Checkout clean Revision A (5076129) in detached worktree
        subprocess.run(
            ["git", "-C", str(LANG), "worktree", "add", "--detach", str(repo_a), "5076129"],
            check=True,
            capture_output=True,
        )

        # Toolchain versions
        kova_ver = subprocess.run(["kova", "--version"], capture_output=True, text=True, check=True).stdout.strip()
        z3_ver = subprocess.run(["z3", "--version"], capture_output=True, text=True, check=True).stdout.strip()
        cvc5_ver = subprocess.run(["cvc5", "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0].strip()
        diff_hash = hashlib.sha256(
            subprocess.run(["git", "-C", str(LANG), "diff", "5076129"], capture_output=True, check=True).stdout
        ).hexdigest()[:16]

        # ------------------------------------------------------------------
        # 0. Interleaved 5-rep clean kprove build (checks build time & RSS!)
        # ------------------------------------------------------------------
        print("=== [0/4] Interleaved 5-rep kprove cold build (A vs B) ===", flush=True)
        env_base = {**os.environ, "LIBRARY_PATH": str(CREAD), "CPATH": str(CREAD)}
        build_a_ms, build_b_ms = [], []
        build_a_rss, build_b_rss = [], []
        build_a_foot, build_b_foot = [], []
        kprove_a_bin = repo_a / "kprove/kova-out/release/kprove"
        kprove_b_bin = LANG / "kprove/kova-out/release/kprove"

        for rep in range(5):
            for label, kdir, l_ms, l_rss, l_foot in [
                ("A", repo_a / "kprove", build_a_ms, build_a_rss, build_a_foot),
                ("B", LANG / "kprove", build_b_ms, build_b_rss, build_b_foot),
            ]:
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    xdg = make_isolated_xdg(Path(td))
                    r = run_time_l(
                        ["kova", "build", "--release"],
                        cwd=kdir,
                        env={**env_base, "XDG_CACHE_HOME": str(xdg)},
                    )
                    l_ms.append(r["wall_ms"])
                    l_rss.append(r["rss_mib"])
                    l_foot.append(r["footprint_mib"])
            print(
                f"  rep {rep+1}/5: A={build_a_ms[-1]:.0f}ms ({build_a_rss[-1]:.0f}MiB) | "
                f"B={build_b_ms[-1]:.0f}ms ({build_b_rss[-1]:.0f}MiB)",
                flush=True,
            )

        ka_sz, ka_txt = size_m_text(kprove_a_bin)
        kb_sz, kb_txt = size_m_text(kprove_b_bin)
        suite0 = {
            "kprove_a_sha256": sha256_file(kprove_a_bin)[:16],
            "kprove_b_sha256": sha256_file(kprove_b_bin)[:16],
            "kprove_bin_kib": {"A": round(ka_sz / 1024, 1), "B": round(kb_sz / 1024, 1), "delta_pct": pct_delta(kb_sz, ka_sz)},
            "kprove_text_kib": {"A": round(ka_txt / 1024, 1), "B": round(kb_txt / 1024, 1), "delta_pct": pct_delta(kb_txt, ka_txt)},
            "kprove_cold_build_ms": {"A": summarize(build_a_ms), "B": summarize(build_b_ms), "delta_pct": pct_delta(statistics.median(build_b_ms), statistics.median(build_a_ms))},
            "kprove_cold_build_rss_mib": {"A": summarize(build_a_rss), "B": summarize(build_b_rss), "delta_pct": pct_delta(statistics.median(build_b_rss), statistics.median(build_a_rss))},
            "kprove_cold_build_footprint_mib": {"A": summarize(build_a_foot), "B": summarize(build_b_foot), "delta_pct": pct_delta(statistics.median(build_b_foot), statistics.median(build_a_foot))},
        }

        # ------------------------------------------------------------------
        # 1. Suite 1: Regular user-project builds & tests (0% overhead check)
        #    Measured on aq_pilot (real app: aq_core + sqlite + yyjson)
        # ------------------------------------------------------------------
        print("=== [1/4] Interleaved 5-rep regular user-project builds & tests (aq_pilot) ===", flush=True)
        s1_metrics: dict[str, dict[str, list[float]]] = {
            k: {"A_ms": [], "B_ms": [], "A_rss": [], "B_rss": []}
            for k in ["cold_check", "warm_check", "cold_build_rel", "warm_build_rel", "cold_test", "warm_test"]
        }
        # Prepare two clean copies of the repo subset needed by aq_pilot (aq_pilot + libs)
        def copy_user_proj(dest: Path, src_repo: Path) -> Path:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src_repo / "aq_pilot", dest / "aq_pilot", ignore=shutil.ignore_patterns("kova-out"))
            shutil.copytree(src_repo / "libs", dest / "libs", ignore=shutil.ignore_patterns("kova-out"))
            return dest / "aq_pilot"

        for rep in range(5):
            for side, src_repo in [("A", repo_a), ("B", LANG)]:
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    tdp = Path(td)
                    proj = copy_user_proj(tdp / "ws", src_repo)
                    xdg = make_isolated_xdg(tdp)
                    env = {**os.environ, "XDG_CACHE_HOME": str(xdg)}
                    # Cold check -> warm check
                    r = run_time_l(["kova", "check"], cwd=proj, env=env)
                    s1_metrics["cold_check"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["cold_check"][f"{side}_rss"].append(r["rss_mib"])
                    r = run_time_l(["kova", "check"], cwd=proj, env=env)
                    s1_metrics["warm_check"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["warm_check"][f"{side}_rss"].append(r["rss_mib"])
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    tdp = Path(td)
                    proj = copy_user_proj(tdp / "ws", src_repo)
                    xdg = make_isolated_xdg(tdp)
                    env = {**os.environ, "XDG_CACHE_HOME": str(xdg)}
                    # Cold build --release -> warm build --release
                    r = run_time_l(["kova", "build", "--release"], cwd=proj, env=env)
                    s1_metrics["cold_build_rel"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["cold_build_rel"][f"{side}_rss"].append(r["rss_mib"])
                    r = run_time_l(["kova", "build", "--release"], cwd=proj, env=env)
                    s1_metrics["warm_build_rel"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["warm_build_rel"][f"{side}_rss"].append(r["rss_mib"])
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    tdp = Path(td)
                    proj = copy_user_proj(tdp / "ws", src_repo)
                    xdg = make_isolated_xdg(tdp)
                    env = {**os.environ, "XDG_CACHE_HOME": str(xdg)}
                    # Cold test -> warm test
                    r = run_time_l(["kova", "test"], cwd=proj, env=env)
                    s1_metrics["cold_test"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["cold_test"][f"{side}_rss"].append(r["rss_mib"])
                    r = run_time_l(["kova", "test"], cwd=proj, env=env)
                    s1_metrics["warm_test"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["warm_test"][f"{side}_rss"].append(r["rss_mib"])

        suite1 = {}
        for k, d in s1_metrics.items():
            suite1[k] = {
                "wall_ms": {"A": summarize(d["A_ms"]), "B": summarize(d["B_ms"]), "delta_pct": pct_delta(statistics.median(d["B_ms"]), statistics.median(d["A_ms"]))},
                "rss_mib": {"A": summarize(d["A_rss"]), "B": summarize(d["B_rss"]), "delta_pct": pct_delta(statistics.median(d["B_rss"]), statistics.median(d["A_rss"]))},
            }
            print(
                f"  {k:16s}: A={suite1[k]['wall_ms']['A']['p50']:6.1f}ms | "
                f"B={suite1[k]['wall_ms']['B']['p50']:6.1f}ms ({suite1[k]['wall_ms']['delta_pct']:+.1f}%)",
                flush=True,
            )

        # ------------------------------------------------------------------
        # 2. Suite 2: Incremental verification (leaf edit & dependent contract edit)
        # ------------------------------------------------------------------
        print("=== [2/4] Interleaved 5-rep incremental verification (leaf & dependent edit) ===", flush=True)
        s2_dir = ab_root / "suite2"
        s2_ws: dict[str, dict[str, Path]] = {}
        for side, src_repo, kp_bin in [("A", repo_a, kprove_a_bin), ("B", LANG, kprove_b_bin)]:
            sd = s2_dir / side
            proj = copy_user_proj(sd / "ws", src_repo)
            xdg = make_isolated_xdg(sd)
            kcache = sd / "kprove_cache"
            kcache.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "XDG_CACHE_HOME": str(xdg), "KPROVE_CACHE_DIR": str(kcache)}
            # Warm build, test, and kprove cache on baseline
            run_time_l(["kova", "build", "--release"], cwd=proj, env=env)
            run_time_l(["kova", "test"], cwd=proj, env=env)
            run_time_l([str(kp_bin), "--package", "--summary", "--stats", str(proj / "core")], env=env)
            s2_ws[side] = {"proj": proj, "xdg": xdg, "kcache": kcache, "kp": kp_bin}

        # 2a. Leaf function edit in aq_pilot/core/src/send_guard.kova (shown_cents body tweak)
        orig_send = (s2_ws["A"]["proj"] / "core/src/send_guard.kova").read_text()
        leaf_res: dict[str, dict[str, Any]] = {
            "A": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
            "B": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
        }
        anchor_leaf = "    let half: u64 = UNITS_PER_CENT / 2"
        assert anchor_leaf in orig_send, "anchor_leaf not found in send_guard.kova"
        for rep in range(7):
            # Unique body edit (provably overflow-free & semantically equivalent, forces fresh fn_cache miss & VC re-check on 1 leaf fn!)
            mut_expr = f"    let _pad_{rep}: u64 = {rep + 1}\n    let half: u64 = (UNITS_PER_CENT / 2) + _pad_{rep} - _pad_{rep}"
            new_send = orig_send.replace(anchor_leaf, mut_expr, 1)
            for side in ["A", "B"]:
                ws = s2_ws[side]
                env = {**os.environ, "XDG_CACHE_HOME": str(ws["xdg"]), "KPROVE_CACHE_DIR": str(ws["kcache"])}
                sg = ws["proj"] / "core/src/send_guard.kova"
                sg.write_text(new_send)
                t0 = time.perf_counter()
                run_time_l(["kova", "build", "--release"], cwd=ws["proj"], env=env)
                run_time_l(["kova", "test"], cwd=ws["proj"] / "core", env=env)
                pr = run_time_l(
                    [str(ws["kp"]), "--package", f"--affected={sg}", "--summary", "--stats", str(ws["proj"] / "core")],
                    env=env,
                )
                e2e_ms = (time.perf_counter() - t0) * 1000.0
                st = parse_kprove_stats(pr["stdout"])
                vcs_tot = st.get("vcs", 0)
                vc_hits = st.get("vc_cache_hits", 0)
                fn_h = st.get("fn_cache_hits", 0)
                fn_m = st.get("fn_cache_misses", 0)
                recomp = max(0, vcs_tot - vc_hits)
                hr = (vc_hits / vcs_tot * 100.0) if vcs_tot > 0 else 100.0
                leaf_res[side]["prove_ms"].append(pr["wall_ms"])
                leaf_res[side]["e2e_ms"].append(e2e_ms)
                leaf_res[side]["rss"].append(pr["rss_mib"])
                leaf_res[side]["vcs_tot"].append(vcs_tot)
                leaf_res[side]["vcs_recomp"].append(recomp)
                leaf_res[side]["hit_rate"].append(hr)
                leaf_res[side]["fn_hits"].append(fn_h)
                leaf_res[side]["fn_misses"].append(fn_m)
                leaf_res[side]["solver_runs"].append(st.get("solver_runs", 0))
        # Restore send_guard.kova
        for side in ["A", "B"]:
            (s2_ws[side]["proj"] / "core/src/send_guard.kova").write_text(orig_send)

        # 2b. Dependent function / contract edit in aq_pilot/core/src/lifecycle.kova
        # (make_transition is called by 5 mut/old() callers: on_client_connect, on_client_disconnect,
        # set_background_mode, request_stop, on_tick; changing its ensures contract forces make_transition
        # AND all 5 callers to miss fn_cache and re-verify while unaffected functions in lifecycle.kova stay cached!)
        orig_lc = (s2_ws["A"]["proj"] / "core/src/lifecycle.kova").read_text()
        dep_anchor = "//@ ensures result.should_exit == should_exit"
        assert dep_anchor in orig_lc, "dep_anchor not found in lifecycle.kova"
        dep_res: dict[str, dict[str, Any]] = {
            "A": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "selected": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
            "B": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "selected": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
        }
        for rep in range(7):
            # Unique contract conjunct so callee contract hash changes on every rep!
            new_lc = orig_lc.replace(
                dep_anchor,
                f"//@ ensures result.should_exit == should_exit && ({rep + 1} > 0)",
                1,
            )
            for side in ["A", "B"]:
                ws = s2_ws[side]
                env = {**os.environ, "XDG_CACHE_HOME": str(ws["xdg"]), "KPROVE_CACHE_DIR": str(ws["kcache"])}
                lc = ws["proj"] / "core/src/lifecycle.kova"
                lc.write_text(new_lc)
                t0 = time.perf_counter()
                run_time_l(["kova", "build", "--release"], cwd=ws["proj"], env=env)
                run_time_l(["kova", "test"], cwd=ws["proj"] / "core", env=env)
                pr = run_time_l(
                    [str(ws["kp"]), "--package", f"--affected={lc}", "--summary", "--stats", str(ws["proj"] / "core")],
                    env=env,
                )
                e2e_ms = (time.perf_counter() - t0) * 1000.0
                st = parse_kprove_stats(pr["stdout"])
                vcs_tot = st.get("vcs", 0)
                vc_hits = st.get("vc_cache_hits", 0)
                hr = (vc_hits / vcs_tot * 100.0) if vcs_tot > 0 else 100.0
                dep_res[side]["prove_ms"].append(pr["wall_ms"])
                dep_res[side]["e2e_ms"].append(e2e_ms)
                dep_res[side]["rss"].append(pr["rss_mib"])
                dep_res[side]["vcs_tot"].append(vcs_tot)
                dep_res[side]["vcs_recomp"].append(max(0, vcs_tot - vc_hits))
                dep_res[side]["hit_rate"].append(hr)
                dep_res[side]["selected"].append(st.get("affected_selected", 0))
                dep_res[side]["fn_hits"].append(st.get("fn_cache_hits", 0))
                dep_res[side]["fn_misses"].append(st.get("fn_cache_misses", 0))
                dep_res[side]["solver_runs"].append(st.get("solver_runs", 0))
        for side in ["A", "B"]:
            (s2_ws[side]["proj"] / "core/src/lifecycle.kova").write_text(orig_lc)

        suite2 = {
            "leaf_edit_send_guard": {
                "prove_ms": {"A": summarize(leaf_res["A"]["prove_ms"]), "B": summarize(leaf_res["B"]["prove_ms"]), "delta_pct": pct_delta(statistics.median(leaf_res["B"]["prove_ms"]), statistics.median(leaf_res["A"]["prove_ms"]))},
                "e2e_edit_build_test_prove_ms": {"A": summarize(leaf_res["A"]["e2e_ms"]), "B": summarize(leaf_res["B"]["e2e_ms"]), "delta_pct": pct_delta(statistics.median(leaf_res["B"]["e2e_ms"]), statistics.median(leaf_res["A"]["e2e_ms"]))},
                "rss_mib": {"A": summarize(leaf_res["A"]["rss"]), "B": summarize(leaf_res["B"]["rss"])},
                "vcs_total_median": {"A": int(statistics.median(leaf_res["A"]["vcs_tot"])), "B": int(statistics.median(leaf_res["B"]["vcs_tot"]))},
                "vcs_recomputed_median": {"A": int(statistics.median(leaf_res["A"]["vcs_recomp"])), "B": int(statistics.median(leaf_res["B"]["vcs_recomp"]))},
                "vc_cache_hit_rate_pct_median": {"A": round(statistics.median(leaf_res["A"]["hit_rate"]), 1), "B": round(statistics.median(leaf_res["B"]["hit_rate"]), 1)},
                "solver_runs_median": {"A": int(statistics.median(leaf_res["A"]["solver_runs"])), "B": int(statistics.median(leaf_res["B"]["solver_runs"]))},
                "fn_cache_hits_misses": {
                    "A": f"{int(statistics.median(leaf_res['A']['fn_hits']))} hits / {int(statistics.median(leaf_res['A']['fn_misses']))} miss",
                    "B": f"{int(statistics.median(leaf_res['B']['fn_hits']))} hits / {int(statistics.median(leaf_res['B']['fn_misses']))} miss",
                },
            },
            "dependent_contract_edit_lifecycle": {
                "prove_ms": {"A": summarize(dep_res["A"]["prove_ms"]), "B": summarize(dep_res["B"]["prove_ms"]), "delta_pct": pct_delta(statistics.median(dep_res["B"]["prove_ms"]), statistics.median(dep_res["A"]["prove_ms"]))},
                "e2e_edit_build_test_prove_ms": {"A": summarize(dep_res["A"]["e2e_ms"]), "B": summarize(dep_res["B"]["e2e_ms"]), "delta_pct": pct_delta(statistics.median(dep_res["B"]["e2e_ms"]), statistics.median(dep_res["A"]["e2e_ms"]))},
                "rss_mib": {"A": summarize(dep_res["A"]["rss"]), "B": summarize(dep_res["B"]["rss"])},
                "affected_selected": {"A": int(statistics.median(dep_res["A"]["selected"])), "B": int(statistics.median(dep_res["B"]["selected"]))},
                "vcs_total_median": {"A": int(statistics.median(dep_res["A"]["vcs_tot"])), "B": int(statistics.median(dep_res["B"]["vcs_tot"]))},
                "vcs_recomputed_median": {"A": int(statistics.median(dep_res["A"]["vcs_recomp"])), "B": int(statistics.median(dep_res["B"]["vcs_recomp"]))},
                "vc_cache_hit_rate_pct_median": {"A": round(statistics.median(dep_res["A"]["hit_rate"]), 1), "B": round(statistics.median(dep_res["B"]["hit_rate"]), 1)},
                "fn_cache_hits_misses": {
                    "A": f"{int(statistics.median(dep_res['A']['fn_hits']))} hits / {int(statistics.median(dep_res['A']['fn_misses']))} miss",
                    "B": f"{int(statistics.median(dep_res['B']['fn_hits']))} hits / {int(statistics.median(dep_res['B']['fn_misses']))} miss",
                },
                "solver_runs_median": {"A": int(statistics.median(dep_res["A"]["solver_runs"])), "B": int(statistics.median(dep_res["B"]["solver_runs"]))},
            },
        }
        print(
            f"  leaf prove: A={suite2['leaf_edit_send_guard']['prove_ms']['A']['p50']}ms | "
            f"B={suite2['leaf_edit_send_guard']['prove_ms']['B']['p50']}ms ({suite2['leaf_edit_send_guard']['prove_ms']['delta_pct']:+.1f}%) | "
            f"e2e: A={suite2['leaf_edit_send_guard']['e2e_edit_build_test_prove_ms']['A']['p50']}ms vs B={suite2['leaf_edit_send_guard']['e2e_edit_build_test_prove_ms']['B']['p50']}ms",
            flush=True,
        )
        print(
            f"  dep  prove: A={suite2['dependent_contract_edit_lifecycle']['prove_ms']['A']['p50']}ms | "
            f"B={suite2['dependent_contract_edit_lifecycle']['prove_ms']['B']['p50']}ms ({suite2['dependent_contract_edit_lifecycle']['prove_ms']['delta_pct']:+.1f}%) | "
            f"fn_cache A={suite2['dependent_contract_edit_lifecycle']['fn_cache_hits_misses']['A']} B={suite2['dependent_contract_edit_lifecycle']['fn_cache_hits_misses']['B']}",
            flush=True,
        )

        # ------------------------------------------------------------------
        # 3. Suite 3: 8 parallel git worktrees (cold, warm, divergent edits)
        # ------------------------------------------------------------------
        N_WT = 8
        print(f"=== [3/4] Interleaved 3-rep {N_WT} parallel git worktrees (cold, warm, divergent) ===", flush=True)
        # Build isolated local bare clone so creating/removing 8 worktrees NEVER touches LANG's .git
        s3_root = ab_root / "suite3"
        s3_root.mkdir(parents=True, exist_ok=True)
        seed_repo = s3_root / "seed.git"
        subprocess.run(["git", "clone", "--bare", str(LANG), str(seed_repo)], check=True, capture_output=True)

        wt_dirs: dict[str, list[Path]] = {"A": [], "B": []}
        wt_caches: dict[str, dict[str, Path]] = {}
        for side in ["A", "B"]:
            sd = s3_root / side
            sd.mkdir(parents=True, exist_ok=True)
            xdg = make_isolated_xdg(sd)
            kcache = sd / "kprove_cache"
            kcache.mkdir(parents=True, exist_ok=True)
            wt_caches[side] = {"xdg": xdg, "kcache": kcache}
            for wi in range(N_WT):
                wt = sd / f"wt_{wi}"
                subprocess.run(
                    ["git", "--git-dir", str(seed_repo), "worktree", "add", "--detach", str(wt), "5076129"],
                    check=True,
                    capture_output=True,
                )
                wt_dirs[side].append(wt)

        def run_parallel_wave(side: str, kp_bin: Path, task_fn) -> dict[str, Any]:
            sampler = ProcTreeSampler(os.getpid())
            sampler.start()
            t0 = time.perf_counter()
            results = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=N_WT) as ex:
                futs = [ex.submit(task_fn, wi, wt_dirs[side][wi], kp_bin, wt_caches[side]) for wi in range(N_WT)]
                for f in futs:
                    results.append(f.result())
            total_wall_ms = (time.perf_counter() - t0) * 1000.0
            hw = sampler.stop()
            latencies = [r["wall_ms"] for r in results]
            tot_solvers = sum(r.get("solver_runs", 0) for r in results)
            tot_inflight = sum(r.get("inflight_waits", 0) for r in results)
            tot_fn_hits = sum(r.get("fn_cache_hits", 0) for r in results)
            return {
                "total_wall_ms": round(total_wall_ms, 2),
                "worker_p50_ms": round(statistics.median(latencies), 2),
                "worker_p95_ms": round(percentile(latencies, 95), 2),
                "worker_latencies": [round(x, 2) for x in latencies],
                "solver_runs_total": tot_solvers,
                "inflight_waits_total": tot_inflight,
                "fn_cache_hits_total": tot_fn_hits,
                **hw,
            }

        def task_kprove_pkg(wi: int, wt: Path, kp_bin: Path, caches: dict[str, Path]) -> dict[str, Any]:
            env = {**os.environ, "XDG_CACHE_HOME": str(caches["xdg"]), "KPROVE_CACHE_DIR": str(caches["kcache"])}
            r = run_time_l([str(kp_bin), "--package", "--summary", "--stats", str(wt / "aq_pilot/core")], env=env)
            st = parse_kprove_stats(r["stdout"])
            assert st.get("smt_proved") == 45 and st.get("refuted") == 0, f"wt {wi} unexpected verdict: {r['stdout'][-400:]}"
            return {"wall_ms": r["wall_ms"], **st}

        s3_cold: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}
        s3_warm: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}
        s3_div: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}

        # 3a + 3b: Cold & Warm 8-worktree parallel waves (3 interleaved reps!)
        for rep in range(3):
            for side, kp_bin in [("A", kprove_a_bin), ("B", kprove_b_bin)]:
                # Clear kprove cache before cold wave
                shutil.rmtree(wt_caches[side]["kcache"], ignore_errors=True)
                wt_caches[side]["kcache"].mkdir(parents=True, exist_ok=True)
                cw = run_parallel_wave(side, kp_bin, task_kprove_pkg)
                s3_cold[side].append(cw)
                ww = run_parallel_wave(side, kp_bin, task_kprove_pkg)
                s3_warm[side].append(ww)
            print(
                f"  rep {rep+1}/3 cold wall: A={s3_cold['A'][-1]['total_wall_ms']:.0f}ms (solvers={s3_cold['A'][-1]['solver_runs_total']}) | "
                f"B={s3_cold['B'][-1]['total_wall_ms']:.0f}ms (solvers={s3_cold['B'][-1]['solver_runs_total']}) | "
                f"warm wall: A={s3_warm['A'][-1]['total_wall_ms']:.0f}ms | B={s3_warm['B'][-1]['total_wall_ms']:.0f}ms",
                flush=True,
            )

        # 3c: 8 divergent edits (edit unique function per worker -> kova test + kprove --affected + kova build --release)
        # Map each worker to one of the 5 core files with a unique valid edit!
        div_targets = [
            ("core/src/send_guard.kova", "    let half: u64 = UNITS_PER_CENT / 2", "    let _w{wi}_{rep}: u64 = {v}\n    let half: u64 = (UNITS_PER_CENT / 2) + _w{wi}_{rep} - _w{wi}_{rep}"),
            ("core/src/report_gate.kova", "    if state != StepAttemptState.Running || superseded || queued {", "    let _w{wi}_{rep}: u32 = {v}\n    if state != StepAttemptState.Running || superseded || queued || (_w{wi}_{rep} == 0) {{"),
            ("core/src/run_limits.kova", "    if b < 32 || b == 127 {", "    let _w{wi}_{rep}: u32 = {v}\n    if b < 32 || b == 127 || (_w{wi}_{rep} == 0) {{"),
            ("core/src/lifecycle.kova", "    return sm.active_executions > 0 || sm.queued_tasks > 0 || sm.running_commands > 0", "    let _w{wi}_{rep}: u32 = {v}\n    return sm.active_executions > 0 || sm.queued_tasks > 0 || sm.running_commands > 0 || (_w{wi}_{rep} == 0)"),
            ("core/src/authority.kova", "    if archived {", "    let _w{wi}_{rep}: u32 = {v}\n    if archived || (_w{wi}_{rep} == 0) {{"),
        ]
        # Verify anchors exist
        for rel, anch, _ in div_targets:
            txt = (wt_dirs["A"][0] / "aq_pilot" / rel).read_text()
            assert anch in txt, f"anchor not found in {rel}: {anch}"

        orig_core_texts = {
            rel: (wt_dirs["A"][0] / "aq_pilot" / rel).read_text() for rel, _, _ in div_targets
        }

        for rep in range(3):
            for side, kp_bin in [("A", kprove_a_bin), ("B", kprove_b_bin)]:
                # Apply 8 distinct valid edits (one per worktree)
                edited_rels: list[str] = []
                for wi in range(N_WT):
                    rel, anch, tmpl = div_targets[wi % len(div_targets)]
                    v = rep * 100 + wi + 1
                    mut = tmpl.format(wi=wi, rep=rep, v=v)
                    (wt_dirs[side][wi] / "aq_pilot" / rel).write_text(orig_core_texts[rel].replace(anch, mut, 1))
                    edited_rels.append(rel)

                def task_div(wi: int, wt: Path, kp: Path, caches: dict[str, Path]) -> dict[str, Any]:
                    env = {**os.environ, "XDG_CACHE_HOME": str(caches["xdg"]), "KPROVE_CACHE_DIR": str(caches["kcache"])}
                    t0 = time.perf_counter()
                    run_time_l(["kova", "test"], cwd=wt / "aq_pilot/core", env=env)
                    eff_file = wt / "aq_pilot" / edited_rels[wi]
                    pr = run_time_l(
                        [str(kp), "--package", f"--affected={eff_file}", "--summary", "--stats", str(wt / "aq_pilot/core")],
                        env=env,
                    )
                    run_time_l(["kova", "build", "--release"], cwd=wt / "aq_pilot", env=env)
                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    st = parse_kprove_stats(pr["stdout"])
                    assert st.get("refuted") == 0 and st.get("error") == 0, f"wt {wi} div failed: {pr['stdout'][-400:]}"
                    return {"wall_ms": dt_ms, **st}

                dw = run_parallel_wave(side, kp_bin, task_div)
                s3_div[side].append(dw)
            print(
                f"  rep {rep+1}/3 divergent 8-wt wall: A={s3_div['A'][-1]['total_wall_ms']:.0f}ms (p95={s3_div['A'][-1]['worker_p95_ms']:.0f}ms, rss={s3_div['A'][-1]['peak_concurrent_rss_mib']:.0f}MiB) | "
                f"B={s3_div['B'][-1]['total_wall_ms']:.0f}ms (p95={s3_div['B'][-1]['worker_p95_ms']:.0f}ms, rss={s3_div['B'][-1]['peak_concurrent_rss_mib']:.0f}MiB)",
                flush=True,
            )

        # Measure actual physical disk (du -sk) on all 8 worktrees + shared caches + local release outputs
        s3_disk: dict[str, dict[str, Any]] = {}
        for side in ["A", "B"]:
            wt_kib = sum(du_kib(wt) for wt in wt_dirs[side])
            rel_out_kib = sum(du_kib(wt / "aq_pilot/kova-out") for wt in wt_dirs[side])
            kova_cache_kib = du_kib(wt_caches[side]["xdg"] / "kova/builds") + du_kib(wt_caches[side]["xdg"] / "kova/test") + du_kib(wt_caches[side]["xdg"] / "kova/reuse")
            # Measure entire xdg minus symlinked deps (du -sk does not follow symlinks!)
            xdg_kib = du_kib(wt_caches[side]["xdg"])
            kprove_cache_kib = du_kib(wt_caches[side]["kcache"])
            s3_disk[side] = {
                "worktrees_total_kib": wt_kib,
                "local_release_outputs_kib": rel_out_kib,
                "shared_kova_cache_kib": xdg_kib,
                "shared_kprove_cache_kib": kprove_cache_kib,
                "grand_total_mib": round((wt_kib + xdg_kib + kprove_cache_kib) / 1024.0, 2),
            }

        # Stale-cache soundness check on worker 7: break postcondition, assert REFUTED (rc=1) for BOTH A & B!
        stale_check: dict[str, bool] = {}
        bad_send = orig_core_texts["core/src/send_guard.kova"].replace(
            "        return spend.units / UNITS_PER_CENT", "        return 0", 1
        )
        for side, kp_bin in [("A", kprove_a_bin), ("B", kprove_b_bin)]:
            wt = wt_dirs[side][7]
            sg = wt / "aq_pilot/core/src/send_guard.kova"
            sg.write_text(bad_send)
            env = {**os.environ, "XDG_CACHE_HOME": str(wt_caches[side]["xdg"]), "KPROVE_CACHE_DIR": str(wt_caches[side]["kcache"])}
            r = run_time_l(
                [str(kp_bin), "--package", f"--affected={sg}", str(wt / "aq_pilot/core")],
                env=env,
                check=False,
            )
            stale_check[side] = (r["rc"] == 1 and "REFUTED" in r["stdout"])
            assert stale_check[side], f"STALE REUSE ON {side}: rc={r['rc']}\n{r['stdout'][-500:]}"

        def agg_waves(waves: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "total_wall_ms": summarize([w["total_wall_ms"] for w in waves]),
                "worker_p50_ms": summarize([w["worker_p50_ms"] for w in waves]),
                "worker_p95_ms": summarize([w["worker_p95_ms"] for w in waves]),
                "peak_concurrent_rss_mib": summarize([w["peak_concurrent_rss_mib"] for w in waves]),
                "peak_concurrent_cpu_pct": summarize([w["peak_concurrent_cpu_pct"] for w in waves]),
                "solver_runs_median": int(statistics.median([w["solver_runs_total"] for w in waves])),
                "inflight_waits_median": int(statistics.median([w["inflight_waits_total"] for w in waves])),
            }

        suite3 = {
            "n_worktrees": N_WT,
            "cold_8wt": {"A": agg_waves(s3_cold["A"]), "B": agg_waves(s3_cold["B"]), "wall_delta_pct": pct_delta(statistics.median([w["total_wall_ms"] for w in s3_cold["B"]]), statistics.median([w["total_wall_ms"] for w in s3_cold["A"]]))},
            "warm_8wt": {"A": agg_waves(s3_warm["A"]), "B": agg_waves(s3_warm["B"]), "wall_delta_pct": pct_delta(statistics.median([w["total_wall_ms"] for w in s3_warm["B"]]), statistics.median([w["total_wall_ms"] for w in s3_warm["A"]]))},
            "divergent_8wt": {"A": agg_waves(s3_div["A"]), "B": agg_waves(s3_div["B"]), "wall_delta_pct": pct_delta(statistics.median([w["total_wall_ms"] for w in s3_div["B"]]), statistics.median([w["total_wall_ms"] for w in s3_div["A"]]))},
            "disk": {**s3_disk, "total_delta_pct": pct_delta(s3_disk["B"]["grand_total_mib"], s3_disk["A"]["grand_total_mib"]), "kprove_cache_delta_pct": pct_delta(s3_disk["B"]["shared_kprove_cache_kib"], s3_disk["A"]["shared_kprove_cache_kib"])},
            "stale_rejection_pass": stale_check,
        }

        # ------------------------------------------------------------------
        # 4. Suite 4: Real user release binary, cold startup, certs & runtime benchmarks
        # ------------------------------------------------------------------
        print("=== [4/4] Interleaved user-project release binary, certs & runtime benchmarks ===", flush=True)
        s4_root = ab_root / "suite4"
        s4_bins: dict[str, dict[str, Any]] = {}
        for side, src_repo, kp_bin in [("A", repo_a, kprove_a_bin), ("B", LANG, kprove_b_bin)]:
            sd = s4_root / side
            proj = copy_user_proj(sd / "ws", src_repo)
            xdg = make_isolated_xdg(sd)
            env = {**os.environ, "XDG_CACHE_HOME": str(xdg)}
            run_time_l(["kova", "build", "--release"], cwd=proj, env=env)
            aq_bin = proj / "kova-out/release/aq_pilot"
            aq_sz, aq_txt = size_m_text(aq_bin)

            # Build stage4_bench with kova_proved using kprove-cert-v4 emitted by kp_bin!
            sb_dir = sd / "stage4_bench"
            shutil.copytree(LANG / "bench/stage4_bench", sb_dir, ignore=shutil.ignore_patterns("kova-out"))
            cert_path = sd / "stage4.kproof"
            run_time_l([str(kp_bin), "--package", "--no-cache", f"--emit-proof-cert={cert_path}", str(sb_dir)], env=env)
            cert_lines = [ln for ln in cert_path.read_text().splitlines() if ln and not ln.startswith("@") and not ln.startswith("kprove-cert-")]
            r_build = run_time_l(
                [str(KOVA_PROVED), "build", "--release"],
                cwd=sb_dir,
                env={**env, "KOVA_PROVED_CERT": str(cert_path), "KOVA_PROVED_LOG": "1"},
            )
            assert "kova-proved: verified cert" in r_build["stderr"], f"cert not verified on {side}: {r_build['stderr']}"
            sb_bin = sb_dir / "kova-out/release/stage4_bench"
            sb_sz, sb_txt = size_m_text(sb_bin)
            s4_bins[side] = {
                "aq_bin": aq_bin,
                "aq_size_kib": round(aq_sz / 1024, 1),
                "aq_text_kib": round(aq_txt / 1024, 1),
                "sb_bin": sb_bin,
                "sb_size_kib": round(sb_sz / 1024, 1),
                "sb_text_kib": round(sb_txt / 1024, 1),
                "cert_fn_count": len(cert_lines),
                "cert_fns_sorted": sorted(ln.split("\t")[1] for ln in cert_lines),
            }

        assert s4_bins["A"]["cert_fns_sorted"] == s4_bins["B"]["cert_fns_sorted"], (
            f"Cert mismatch A={s4_bins['A']['cert_fns_sorted']} vs B={s4_bins['B']['cert_fns_sorted']}"
        )

        # Interleaved 15-rep cold startup (stage4_bench no-args: pure binary load + exit 0)
        startup_run = {"A_ms": [], "B_ms": [], "A_rss": [], "B_rss": []}
        for _ in range(15):
            for side in ["A", "B"]:
                r = run_time_l([str(s4_bins[side]["sb_bin"])])
                startup_run[f"{side}_ms"].append(r["wall_ms"])
                startup_run[f"{side}_rss"].append(r["rss_mib"])

        # Interleaved 5-rep aq_pilot full workload (200k pure checks + 1k SQLite WAL tx + 900 loopback HTTP reqs)
        aq_run = {"A_ms": [], "B_ms": [], "A_rss": [], "B_rss": []}
        for _ in range(5):
            for side in ["A", "B"]:
                r = run_time_l([str(s4_bins[side]["aq_bin"])])
                aq_run[f"{side}_ms"].append(r["wall_ms"])
                aq_run[f"{side}_rss"].append(r["rss_mib"])

        # Interleaved 7-rep representative runtime workloads (dot-simd, sum-simd, tightloop)
        rt_runs: dict[str, dict[str, Any]] = {}
        for mode in ["dot-simd", "sum-simd", "tightloop"]:
            ms_a, ms_b, rss_a, rss_b = [], [], [], []
            out_a = out_b = ""
            # 1 warmup each
            for side in ["A", "B"]:
                run_time_l([str(s4_bins[side]["sb_bin"]), mode])
            for _ in range(7):
                for side, l_ms, l_rss in [("A", ms_a, rss_a), ("B", ms_b, rss_b)]:
                    r = run_time_l([str(s4_bins[side]["sb_bin"]), mode])
                    l_ms.append(r["wall_ms"])
                    l_rss.append(r["rss_mib"])
                    if side == "A":
                        out_a = r["stdout"].strip()
                    else:
                        out_b = r["stdout"].strip()
            assert out_a == out_b and "unknown mode" not in out_a, f"runtime output mismatch in {mode}: A={out_a} vs B={out_b}"
            rt_runs[mode] = {
                "parity": f"bit-exact ({out_a})",
                "wall_ms": {"A": summarize(ms_a), "B": summarize(ms_b), "delta_pct": pct_delta(statistics.median(ms_b), statistics.median(ms_a))},
                "rss_mib": {"A": summarize(rss_a), "B": summarize(rss_b)},
            }
            print(
                f"  runtime {mode:10s}: A={rt_runs[mode]['wall_ms']['A']['p50']:6.2f}ms | "
                f"B={rt_runs[mode]['wall_ms']['B']['p50']:6.2f}ms ({rt_runs[mode]['wall_ms']['delta_pct']:+.2f}%) | {rt_runs[mode]['parity']}",
                flush=True,
            )

        suite4 = {
            "aq_pilot_bin_kib": {"A": s4_bins["A"]["aq_size_kib"], "B": s4_bins["B"]["aq_size_kib"], "delta_pct": pct_delta(s4_bins["B"]["aq_size_kib"], s4_bins["A"]["aq_size_kib"])},
            "aq_pilot_text_kib": {"A": s4_bins["A"]["aq_text_kib"], "B": s4_bins["B"]["aq_text_kib"], "delta_pct": pct_delta(s4_bins["B"]["aq_text_kib"], s4_bins["A"]["aq_text_kib"])},
            "stage4_bench_bin_kib": {"A": s4_bins["A"]["sb_size_kib"], "B": s4_bins["B"]["sb_size_kib"], "delta_pct": pct_delta(s4_bins["B"]["sb_size_kib"], s4_bins["A"]["sb_size_kib"])},
            "stage4_bench_text_kib": {"A": s4_bins["A"]["sb_text_kib"], "B": s4_bins["B"]["sb_text_kib"], "delta_pct": pct_delta(s4_bins["B"]["sb_text_kib"], s4_bins["A"]["sb_text_kib"])},
            "cert_parity": {"count_A": s4_bins["A"]["cert_fn_count"], "count_B": s4_bins["B"]["cert_fn_count"], "exact_match": True},
            "cold_startup_stage4_bench": {
                "wall_ms": {"A": summarize(startup_run["A_ms"]), "B": summarize(startup_run["B_ms"]), "delta_pct": pct_delta(statistics.median(startup_run["B_ms"]), statistics.median(startup_run["A_ms"]))},
                "rss_mib": {"A": summarize(startup_run["A_rss"]), "B": summarize(startup_run["B_rss"])},
            },
            "aq_pilot_full_workload": {
                "wall_ms": {"A": summarize(aq_run["A_ms"]), "B": summarize(aq_run["B_ms"]), "delta_pct": pct_delta(statistics.median(aq_run["B_ms"]), statistics.median(aq_run["A_ms"]))},
                "rss_mib": {"A": summarize(aq_run["A_rss"]), "B": summarize(aq_run["B_rss"])},
            },
            "runtime_benchmarks": rt_runs,
        }

        report = {
            "meta": {
                "rev_A": "5076129",
                "rev_B": f"5076129+direct-vir (diff-sha256:{diff_hash})",
                "kova_version": kova_ver,
                "z3_version": z3_ver,
                "cvc5_version": cvc5_ver,
            },
            "suite0_kprove_toolchain": suite0,
            "suite1_regular_builds_tests": suite1,
            "suite2_incremental_verify": suite2,
            "suite3_parallel_8_worktrees": suite3,
            "suite4_user_binary_and_runtime": suite4,
        }
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"=== COMPLETE: wrote {OUT_JSON} ===", flush=True)
        return 0
    finally:
        # Scoped cleanup: remove ONLY our detached repo_A worktree and temp dir (never git worktree prune!)
        subprocess.run(
            ["git", "-C", str(LANG), "worktree", "remove", "--force", str(repo_a)],
            capture_output=True,
        )
        shutil.rmtree(ab_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
