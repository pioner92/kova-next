#!/usr/bin/env python3
"""Reproducible Stage 6 Direct VIR A/B Benchmark Harness (`bench/stage6_vir_ab.py`).

Compares baseline pre-Direct-VIR commit (`5076129`, A) against `--rev-b` (`HEAD`, B) using
counterbalanced ABBA repetition order, immutable `git archive` snapshots for BOTH sides
(rejecting dirty working trees unless `--allow-dirty` is explicitly passed), and identical
solver/compiler binaries.

Modes:
  --mode elseif   Counterbalanced ABBA benchmark on 1 / 12 / 24 / 64 `else if` branch
                  classifiers (wall_ms, verify_ms, RSS, SMT script bytes, declare-const
                  count, and Z3+cvc5 parity). Writes `bench/results/stage6-vir-elseif-ab.json`.
  --mode all      Runs `--mode elseif` AND strictly validates substantive schema & provenance
                  integrity of the complete 4-criteria Stage 6 A/B report
                  (`bench/results/stage6-vir-ab-full.json`, overrideable via `--full-report`),
                  exiting non-zero if missing, placeholder, malformed, or revision-mismatched.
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

BENCH_DIR = Path(__file__).resolve().parent
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import stage6_vir_full_gate as full_gate

LANG_ROOT = BENCH_DIR.parent
CREAD = LANG_ROOT / "vendor/cread/macos-arm64"
DEFAULT_BASE_REV = "5076129"
DEFAULT_REV_B = "HEAD"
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

REQUIRED_SUITE1_WORKLOADS = (
    "cold_check",
    "warm_check",
    "cold_build_rel",
    "warm_build_rel",
    "cold_test",
    "warm_test",
)

REQUIRED_SUITE2_SCENARIOS = (
    "leaf_edit_send_guard",
    "dependent_contract_edit_lifecycle",
)

REQUIRED_SUITE3_WAVES = (
    "cold_8wt",
    "warm_8wt",
    "divergent_8wt",
)

REQUIRED_RUNTIME_MODES = (
    "dot-simd",
    "sum-simd",
    "tightloop",
)

REQUIRED_INPUT_DIGEST_KEYS = (
    "kprove_A_sha256",
    "kprove_B_sha256",
    "aq_pilot_A_sha256",
    "aq_pilot_B_sha256",
    "libs_A_sha256",
    "libs_B_sha256",
)

_HEX_GIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_HEX_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _is_real_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_real_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _is_nonempty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _is_git_hex_sha(v: Any) -> bool:
    return isinstance(v, str) and bool(_HEX_GIT_SHA_RE.match(v))


def _is_sha256_hex(v: Any) -> bool:
    return isinstance(v, str) and bool(_HEX_SHA256_RE.match(v))


def _require_dict(obj: Any, ctx: str) -> dict[str, Any]:
    if not isinstance(obj, dict) or not obj:
        raise ValueError(f"invalid or empty object at {ctx}")
    return obj


def _require_real_number(obj: dict[str, Any], key: str, ctx: str, *, min_val: float | None = None, max_val: float | None = None, positive: bool = False) -> float:
    if key not in obj or not _is_real_number(obj[key]):
        raise ValueError(f"missing or non-numeric value at {ctx}.{key}")
    val = float(obj[key])
    if positive and val <= 0.0:
        raise ValueError(f"expected positive number at {ctx}.{key}, got {val}")
    if min_val is not None and val < min_val:
        raise ValueError(f"expected value >= {min_val} at {ctx}.{key}, got {val}")
    if max_val is not None and val > max_val:
        raise ValueError(f"expected value <= {max_val} at {ctx}.{key}, got {val}")
    return val


def _require_real_int(obj: dict[str, Any], key: str, ctx: str, *, min_val: int | None = None) -> int:
    if key not in obj or not _is_real_int(obj[key]):
        raise ValueError(f"missing or non-integer value at {ctx}.{key}")
    val = int(obj[key])
    if min_val is not None and val < min_val:
        raise ValueError(f"expected integer >= {min_val} at {ctx}.{key}, got {val}")
    return val


def _require_sha256(obj: dict[str, Any], key: str, ctx: str) -> str:
    val = obj.get(key)
    if not _is_sha256_hex(val):
        raise ValueError(f"missing or invalid 64-hex SHA-256 digest at {ctx}.{key}")
    return str(val)


def _validate_summary(obj: Any, ctx: str) -> None:
    d = _require_dict(obj, ctx)
    n = _require_real_int(d, "n", ctx, min_val=1)
    p50 = _require_real_number(d, "p50", ctx, min_val=0.0)
    p95 = _require_real_number(d, "p95", ctx, min_val=0.0)
    mn = _require_real_number(d, "min", ctx, min_val=0.0)
    mx = _require_real_number(d, "max", ctx, min_val=0.0)
    _require_real_number(d, "stdev", ctx, min_val=0.0)
    if mn > p50 + 1e-6 or p50 > mx + 1e-6 or mn > p95 + 1e-6 or p95 > mx + 1e-6:
        raise ValueError(f"inconsistent summary quantiles at {ctx}: min={mn} p50={p50} p95={p95} max={mx}")
    runs = d.get("runs")
    if not isinstance(runs, list) or len(runs) != n:
        raise ValueError(f"runs array length mismatch at {ctx}.runs (expected {n})")
    for i, item in enumerate(runs):
        if not _is_real_number(item) or float(item) < 0.0:
            raise ValueError(f"invalid numeric run sample at {ctx}.runs[{i}]")


def _validate_ab_summary(obj: Any, ctx: str, *, require_delta: bool = True) -> None:
    d = _require_dict(obj, ctx)
    _validate_summary(d.get("A"), f"{ctx}.A")
    _validate_summary(d.get("B"), f"{ctx}.B")
    if require_delta:
        _require_real_number(d, "delta_pct", ctx)


def _validate_ab_numeric_pair(
    obj: Any,
    ctx: str,
    *,
    require_delta: bool = True,
    positive: bool = False,
    min_val: float | None = None,
    max_val: float | None = None,
) -> None:
    d = _require_dict(obj, ctx)
    _require_real_number(d, "A", ctx, positive=positive, min_val=min_val, max_val=max_val)
    _require_real_number(d, "B", ctx, positive=positive, min_val=min_val, max_val=max_val)
    if require_delta:
        _require_real_number(d, "delta_pct", ctx)


def _validate_ab_int_pair(obj: Any, ctx: str, *, min_val: int = 0) -> None:
    d = _require_dict(obj, ctx)
    _require_real_int(d, "A", ctx, min_val=min_val)
    _require_real_int(d, "B", ctx, min_val=min_val)


def _validate_ab_sha256_pair(obj: Any, ctx: str) -> None:
    d = _require_dict(obj, ctx)
    _require_sha256(d, "A", ctx)
    _require_sha256(d, "B", ctx)


def _validate_binary_parity(obj: Any, ctx: str) -> None:
    d = _require_dict(obj, ctx)
    _validate_ab_numeric_pair(d.get("bin_bytes"), f"{ctx}.bin_bytes", positive=True)
    _validate_ab_numeric_pair(d.get("text_bytes"), f"{ctx}.text_bytes", positive=True)
    _validate_ab_sha256_pair(d.get("bin_sha256"), f"{ctx}.bin_sha256")
    _validate_ab_sha256_pair(d.get("text_sha256"), f"{ctx}.text_sha256")
    if not isinstance(d.get("bin_exact_match"), bool):
        raise ValueError(f"missing boolean {ctx}.bin_exact_match")
    if not isinstance(d.get("text_exact_match"), bool):
        raise ValueError(f"missing boolean {ctx}.text_exact_match")


def _resolve_expected_rev(rev: str, repo: Path | None) -> str:
    if repo is not None and (repo / ".git").exists():
        p = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", f"{rev}^{{commit}}"],
            capture_output=True,
            text=True,
        )
        if p.returncode == 0 and _is_git_hex_sha(p.stdout.strip()):
            return p.stdout.strip().lower()
    return rev.strip().lower()


def _rev_matches(actual_sha: str, expected_rev: str, repo: Path | None) -> bool:
    actual = actual_sha.strip().lower()
    expected = _resolve_expected_rev(expected_rev, repo)
    if not _is_git_hex_sha(expected):
        return False
    return actual == expected or actual.startswith(expected) or expected.startswith(actual)


def verify_full_report(
    report_path: Path,
    *,
    expected_rev_a: str | None = None,
    expected_rev_b: str | None = None,
    repo: Path | None = None,
) -> dict[str, Any]:
    """Validate that the full 4-criteria Stage 6 A/B report exists and has valid substantive schema & provenance."""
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

    # 1. meta: valid git hex SHAs for A & B, optional requested revision matching, and compiler/solver provenance digests
    meta = _require_dict(data["meta"], "meta")
    rev_a = meta.get("rev_A")
    rev_b = meta.get("rev_B")
    if not _is_git_hex_sha(rev_a):
        raise ValueError(f"incomplete full report {report_path}: meta.rev_A must be a valid hex git SHA, got {rev_a!r}")
    if not _is_git_hex_sha(rev_b):
        raise ValueError(f"incomplete full report {report_path}: meta.rev_B must be a valid hex git SHA, got {rev_b!r}")
    if expected_rev_a is not None and not _rev_matches(str(rev_a), expected_rev_a, repo):
        raise ValueError(
            f"full report {report_path} revision mismatch for rev_A: expected {expected_rev_a!r}, report has {rev_a!r}"
        )
    if expected_rev_b is not None and not _rev_matches(str(rev_b), expected_rev_b, repo):
        raise ValueError(
            f"full report {report_path} revision mismatch for rev_B: expected {expected_rev_b!r}, report has {rev_b!r}"
        )
    for ver_key in ("kova_version", "z3_version", "cvc5_version"):
        if not _is_nonempty_str(meta.get(ver_key)):
            raise ValueError(f"incomplete full report {report_path}: missing meta.{ver_key}")
    for sha_key in (
        "kova_bin_sha256",
        "kova_proved_bin_sha256",
        "z3_bin_sha256",
        "cvc5_bin_sha256",
        "diff_A_to_B_sha256",
    ):
        _require_sha256(meta, sha_key, "meta")
    if not isinstance(meta.get("dirty"), bool):
        raise ValueError(f"incomplete full report {report_path}: missing boolean meta.dirty")
    if meta["dirty"]:
        _require_sha256(meta, "dirty_diff_sha256", "meta")
    input_digests = _require_dict(meta.get("input_digests"), "meta.input_digests")
    for dk in REQUIRED_INPUT_DIGEST_KEYS:
        _require_sha256(input_digests, dk, "meta.input_digests")

    # 2. suite0_kprove_toolchain (compiler RSS, cold build timing, toolchain Mach-O digests)
    s0 = _require_dict(data["suite0_kprove_toolchain"], "suite0_kprove_toolchain")
    _require_sha256(s0, "kprove_a_sha256", "suite0_kprove_toolchain")
    _require_sha256(s0, "kprove_b_sha256", "suite0_kprove_toolchain")
    _validate_binary_parity(s0.get("kprove_binary_parity"), "suite0_kprove_toolchain.kprove_binary_parity")
    _validate_ab_numeric_pair(s0.get("kprove_bin_kib"), "suite0_kprove_toolchain.kprove_bin_kib", positive=True)
    _validate_ab_numeric_pair(s0.get("kprove_text_kib"), "suite0_kprove_toolchain.kprove_text_kib", positive=True)
    _validate_ab_summary(s0.get("kprove_cold_build_ms"), "suite0_kprove_toolchain.kprove_cold_build_ms")
    _validate_ab_summary(s0.get("kprove_cold_build_rss_mib"), "suite0_kprove_toolchain.kprove_cold_build_rss_mib")
    _validate_ab_summary(
        s0.get("kprove_cold_build_footprint_mib"),
        "suite0_kprove_toolchain.kprove_cold_build_footprint_mib",
    )

    # 3. suite1_regular_builds_tests (user_project builds & tests)
    s1 = _require_dict(data["suite1_regular_builds_tests"], "suite1_regular_builds_tests")
    for wl in REQUIRED_SUITE1_WORKLOADS:
        entry = _require_dict(s1.get(wl), f"suite1_regular_builds_tests.{wl}")
        _validate_ab_summary(entry.get("wall_ms"), f"suite1_regular_builds_tests.{wl}.wall_ms")
        _validate_ab_summary(entry.get("rss_mib"), f"suite1_regular_builds_tests.{wl}.rss_mib")

    # 4. suite2_incremental_verify (incremental verification metrics)
    s2 = _require_dict(data["suite2_incremental_verify"], "suite2_incremental_verify")
    for sc in REQUIRED_SUITE2_SCENARIOS:
        entry = _require_dict(s2.get(sc), f"suite2_incremental_verify.{sc}")
        _validate_ab_summary(entry.get("prove_ms"), f"suite2_incremental_verify.{sc}.prove_ms")
        _validate_ab_summary(
            entry.get("e2e_edit_build_test_prove_ms"),
            f"suite2_incremental_verify.{sc}.e2e_edit_build_test_prove_ms",
        )
        _validate_ab_summary(entry.get("rss_mib"), f"suite2_incremental_verify.{sc}.rss_mib", require_delta=False)
        _validate_ab_int_pair(entry.get("vcs_total_median"), f"suite2_incremental_verify.{sc}.vcs_total_median", min_val=1)
        _validate_ab_int_pair(
            entry.get("vcs_recomputed_median"),
            f"suite2_incremental_verify.{sc}.vcs_recomputed_median",
            min_val=0,
        )
        _validate_ab_numeric_pair(
            entry.get("vc_cache_hit_rate_pct_median"),
            f"suite2_incremental_verify.{sc}.vc_cache_hit_rate_pct_median",
            require_delta=False,
            min_val=0.0,
            max_val=100.0,
        )
        _validate_ab_int_pair(
            entry.get("solver_runs_median"),
            f"suite2_incremental_verify.{sc}.solver_runs_median",
            min_val=0,
        )

    # 5. suite3_parallel_8_worktrees (parallel worktree concurrency, RSS, disk, stale rejection)
    s3 = _require_dict(data["suite3_parallel_8_worktrees"], "suite3_parallel_8_worktrees")
    _require_real_int(s3, "n_worktrees", "suite3_parallel_8_worktrees", min_val=2)
    for wave_name in REQUIRED_SUITE3_WAVES:
        w = _require_dict(s3.get(wave_name), f"suite3_parallel_8_worktrees.{wave_name}")
        _require_real_number(w, "wall_delta_pct", f"suite3_parallel_8_worktrees.{wave_name}")
        for side in ("A", "B"):
            ws = _require_dict(w.get(side), f"suite3_parallel_8_worktrees.{wave_name}.{side}")
            for metric in (
                "total_wall_ms",
                "worker_p50_ms",
                "worker_p95_ms",
                "peak_concurrent_rss_mib",
                "peak_concurrent_cpu_pct",
            ):
                _validate_summary(ws.get(metric), f"suite3_parallel_8_worktrees.{wave_name}.{side}.{metric}")
            _require_real_int(
                ws,
                "solver_runs_median",
                f"suite3_parallel_8_worktrees.{wave_name}.{side}",
                min_val=0,
            )
            _require_real_int(
                ws,
                "inflight_waits_median",
                f"suite3_parallel_8_worktrees.{wave_name}.{side}",
                min_val=0,
            )
    disk = _require_dict(s3.get("disk"), "suite3_parallel_8_worktrees.disk")
    _require_real_number(disk, "total_delta_pct", "suite3_parallel_8_worktrees.disk")
    _require_real_number(disk, "kprove_cache_delta_pct", "suite3_parallel_8_worktrees.disk")
    for side in ("A", "B"):
        ds = _require_dict(disk.get(side), f"suite3_parallel_8_worktrees.disk.{side}")
        for dk in (
            "worktrees_total_kib",
            "local_release_outputs_kib",
            "shared_kova_cache_kib",
            "shared_kprove_cache_kib",
            "grand_total_mib",
        ):
            _require_real_number(ds, dk, f"suite3_parallel_8_worktrees.disk.{side}", min_val=0.0)
    stale = _require_dict(s3.get("stale_rejection_pass"), "suite3_parallel_8_worktrees.stale_rejection_pass")
    if stale.get("A") is not True or stale.get("B") is not True:
        raise ValueError("suite3_parallel_8_worktrees.stale_rejection_pass must be true for both A and B")

    # 6. suite4_user_binary_and_runtime (artifacts: binary digests, cert parity, startup & runtime benchmarks)
    s4 = _require_dict(data["suite4_user_binary_and_runtime"], "suite4_user_binary_and_runtime")
    for size_key in (
        "aq_pilot_bin_kib",
        "aq_pilot_text_kib",
        "stage4_bench_bin_kib",
        "stage4_bench_text_kib",
    ):
        _validate_ab_numeric_pair(s4.get(size_key), f"suite4_user_binary_and_runtime.{size_key}", positive=True)
    _validate_binary_parity(
        s4.get("aq_pilot_binary_parity"),
        "suite4_user_binary_and_runtime.aq_pilot_binary_parity",
    )
    _validate_binary_parity(
        s4.get("stage4_bench_binary_parity"),
        "suite4_user_binary_and_runtime.stage4_bench_binary_parity",
    )
    cert = _require_dict(s4.get("cert_parity"), "suite4_user_binary_and_runtime.cert_parity")
    _require_real_int(cert, "count_A", "suite4_user_binary_and_runtime.cert_parity", min_val=1)
    _require_real_int(cert, "count_B", "suite4_user_binary_and_runtime.cert_parity", min_val=1)
    _validate_ab_sha256_pair(cert.get("raw_sha256"), "suite4_user_binary_and_runtime.cert_parity.raw_sha256")
    _validate_ab_sha256_pair(
        cert.get("normalized_sha256"),
        "suite4_user_binary_and_runtime.cert_parity.normalized_sha256",
    )
    if cert.get("semantic_exact_match") is not True or cert.get("exact_match") is not True:
        raise ValueError("suite4_user_binary_and_runtime.cert_parity must have exact semantic match == true")

    for app_key in ("cold_startup_stage4_bench", "aq_pilot_full_workload"):
        app = _require_dict(s4.get(app_key), f"suite4_user_binary_and_runtime.{app_key}")
        _validate_ab_summary(app.get("wall_ms"), f"suite4_user_binary_and_runtime.{app_key}.wall_ms")
        _validate_ab_summary(
            app.get("rss_mib"),
            f"suite4_user_binary_and_runtime.{app_key}.rss_mib",
            require_delta=False,
        )

    rt = _require_dict(s4.get("runtime_benchmarks"), "suite4_user_binary_and_runtime.runtime_benchmarks")
    for mode in REQUIRED_RUNTIME_MODES:
        m = _require_dict(rt.get(mode), f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}")
        _require_sha256(m, "reference_stdout_sha256", f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}")
        if m.get("all_runs_digest_match") is not True:
            raise ValueError(
                f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}.all_runs_digest_match must be true"
            )
        mismatches = _require_real_int(
            m,
            "mismatch_count",
            f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}",
            min_val=0,
        )
        if mismatches != 0:
            raise ValueError(
                f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}.mismatch_count must be 0"
            )
        _require_real_int(
            m,
            "total_runs_verified",
            f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}",
            min_val=2,
        )
        _validate_ab_summary(
            m.get("wall_ms"),
            f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}.wall_ms",
        )
        _validate_ab_summary(
            m.get("rss_mib"),
            f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}.rss_mib",
            require_delta=False,
        )

    return {
        "path": str(report_path),
        "sha256": sha256_file(report_path),
        "sections": list(REQUIRED_FULL_REPORT_SECTIONS),
        "meta": meta,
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


def prepare_elseif_snapshots(
    repo: Path,
    ab_root: Path,
    rev_a: str,
    rev_b: str,
    allow_dirty: bool,
) -> dict[str, Any]:
    """Snapshot Side A and Side B from immutable `git archive` revisions (rejecting dirty B by default)."""
    return full_gate.prepare_ab_snapshots(
        repo=repo,
        ab_root=ab_root,
        rev_a=rev_a,
        rev_b=rev_b,
        allow_dirty=allow_dirty,
    )


def build_kprove_in(repo_dir: Path, cread_fallback: Path = CREAD) -> Path:
    cread_dir = repo_dir / "vendor/cread/macos-arm64"
    if not cread_dir.is_dir():
        cread_dir = cread_fallback
    env = os.environ.copy()
    env["LIBRARY_PATH"] = str(cread_dir)
    env["CPATH"] = str(cread_dir)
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


def run_elseif_ab(
    base_rev: str,
    reps: int,
    out_path: Path,
    *,
    rev_b: str = DEFAULT_REV_B,
    repo: Path = LANG_ROOT,
    allow_dirty: bool = False,
) -> dict[str, Any]:
    repo_root = repo.resolve()
    tmp = Path(tempfile.mkdtemp(prefix="stage6-elseif-ab."))
    try:
        snaps = prepare_elseif_snapshots(
            repo=repo_root,
            ab_root=tmp,
            rev_a=base_rev,
            rev_b=rev_b,
            allow_dirty=allow_dirty,
        )
        kova_ver = subprocess.check_output(["kova", "--version"], text=True).strip()
        z3_ver = subprocess.check_output(["z3", "--version"], text=True).strip()
        cvc5_ver = subprocess.check_output(["cvc5", "--version"], text=True).splitlines()[0].strip()
        _kova_path, kova_sha256 = full_gate.resolve_tool_sha256("kova")
        _z3_path, z3_sha256 = full_gate.resolve_tool_sha256("z3")
        _cvc5_path, cvc5_sha256 = full_gate.resolve_tool_sha256("cvc5")

        cread_fallback = repo_root / "vendor/cread/macos-arm64"
        kprove_a = build_kprove_in(snaps["repo_a"], cread_fallback=cread_fallback)
        kprove_b = build_kprove_in(snaps["repo_b"], cread_fallback=cread_fallback)

        results: dict[str, Any] = {
            "meta": {
                "rev_A": snaps["rev_a_full"],
                "rev_A_input": snaps["rev_a_input"],
                "rev_B": snaps["rev_b_full"],
                "rev_B_input": snaps["rev_b_input"],
                "rev_B_mode": snaps["rev_b_mode"],
                "dirty": snaps["dirty"],
                "dirty_diff_sha256": snaps["dirty_diff_sha256"],
                "diff_A_to_B_sha256": snaps["diff_a_to_b_sha256"],
                "kprove_A_sha256": sha256_file(kprove_a),
                "kprove_B_sha256": sha256_file(kprove_b),
                "kova_version": kova_ver,
                "kova_bin_sha256": kova_sha256,
                "z3_version": z3_ver,
                "z3_bin_sha256": z3_sha256,
                "cvc5_version": cvc5_ver,
                "cvc5_bin_sha256": cvc5_sha256,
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
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 6 Direct VIR A/B benchmark harness")
    ap.add_argument("--mode", choices=["elseif", "all"], default="elseif")
    ap.add_argument("--repo", type=Path, default=LANG_ROOT, help="Git repository root to snapshot A and B from")
    ap.add_argument("--rev-a", "--base-rev", dest="rev_a", default=None, help="Immutable baseline git revision for Side A")
    ap.add_argument("--rev-b", default=None, help="Immutable candidate git revision for Side B")
    ap.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Explicitly allow benchmarking a dirty working tree as Side B (records dirty=true and diff hash)",
    )
    ap.add_argument("--reps", type=int, default=8)
    ap.add_argument("--out", type=Path, default=DEFAULT_ELSEIF_OUT)
    ap.add_argument(
        "--full-report",
        type=Path,
        default=DEFAULT_FULL_REPORT,
        help="Path to the complete 4-criteria Stage 6 A/B report required by --mode all",
    )
    args = ap.parse_args(argv)
    repo_root = args.repo.resolve()
    rev_a = args.rev_a if args.rev_a is not None else DEFAULT_BASE_REV
    rev_b = args.rev_b if args.rev_b is not None else DEFAULT_REV_B

    full_info: dict[str, Any] | None = None
    if args.mode == "all":
        try:
            full_info = verify_full_report(
                args.full_report,
                expected_rev_a=args.rev_a,
                expected_rev_b=args.rev_b,
                repo=repo_root,
            )
        except (FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    try:
        res = run_elseif_ab(
            rev_a,
            args.reps,
            args.out,
            rev_b=rev_b,
            repo=repo_root,
            allow_dirty=args.allow_dirty,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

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
            full_info = verify_full_report(
                args.full_report,
                expected_rev_a=args.rev_a,
                expected_rev_b=args.rev_b,
                repo=repo_root,
            )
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
