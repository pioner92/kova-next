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
    "stage4_bench_B_sha256",
)

_HEX_GIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_HEX_FULL_GIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

REQUIRED_WORKTREE_COUNT = 8
REQUIRED_ELSEIF_BRANCHES = ("1", "12", "24", "64")
WAVE_CLOCK_ROUNDING_TOL_MS = 0.05

TOOL_DIGEST_KEY_ALIASES = {
    "kova": "kova_bin_sha256",
    "kova_bin_sha256": "kova_bin_sha256",
    "kova_proved": "kova_proved_bin_sha256",
    "kova_proved_bin_sha256": "kova_proved_bin_sha256",
    "z3": "z3_bin_sha256",
    "z3_bin_sha256": "z3_bin_sha256",
    "cvc5": "cvc5_bin_sha256",
    "cvc5_bin_sha256": "cvc5_bin_sha256",
}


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


def _is_full_git_hex_sha(v: Any) -> bool:
    return isinstance(v, str) and bool(_HEX_FULL_GIT_SHA_RE.match(v))


def _is_sha256_hex(v: Any) -> bool:
    return isinstance(v, str) and bool(_HEX_SHA256_RE.match(v))


def _check_delta_pct(
    stored_delta: float,
    a_val: float,
    b_val: float,
    ctx: str,
    *,
    input_eps: float = 0.005,
) -> None:
    if a_val == 0.0:
        expected = 0.0
        tol = 1e-6
    else:
        expected = pct_delta(b_val, a_val)
        prop = ((1.0 + abs(b_val / a_val)) * input_eps / abs(a_val)) * 100.0
        tol = max(0.05, prop + 0.02)
    if abs(stored_delta - expected) > tol:
        raise ValueError(
            f"inconsistent delta_pct at {ctx}: stored={stored_delta} expected={expected} "
            f"(A={a_val}, B={b_val}, tol={tol:.4f})"
        )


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
    return str(val).lower()


def _validate_summary(obj: Any, ctx: str, *, positive_runs: bool = False) -> dict[str, Any]:
    d = _require_dict(obj, ctx)
    n = _require_real_int(d, "n", ctx, min_val=1)
    p50 = _require_real_number(d, "p50", ctx, min_val=0.0)
    p95 = _require_real_number(d, "p95", ctx, min_val=0.0)
    mn = _require_real_number(d, "min", ctx, min_val=0.0)
    mx = _require_real_number(d, "max", ctx, min_val=0.0)
    stdev = _require_real_number(d, "stdev", ctx, min_val=0.0)
    if mn > p50 + 1e-6 or p50 > mx + 1e-6 or mn > p95 + 1e-6 or p95 > mx + 1e-6:
        raise ValueError(f"inconsistent summary quantiles at {ctx}: min={mn} p50={p50} p95={p95} max={mx}")

    runs_raw = d.get("runs")
    samples_raw = d.get("samples")
    if runs_raw is None and samples_raw is not None:
        runs_raw = samples_raw
    if not isinstance(runs_raw, list) or len(runs_raw) != n:
        raise ValueError(f"runs array length mismatch at {ctx}.runs (expected {n})")
    runs_f: list[float] = []
    for i, item in enumerate(runs_raw):
        if not _is_real_number(item) or float(item) < 0.0 or (positive_runs and float(item) == 0.0):
            raise ValueError(f"invalid numeric run sample at {ctx}.runs[{i}]")
        runs_f.append(float(item))
    if samples_raw is not None and runs_raw is not samples_raw:
        if not isinstance(samples_raw, list) or len(samples_raw) != n:
            raise ValueError(f"samples array length mismatch at {ctx}.samples (expected {n})")
        for i, item in enumerate(samples_raw):
            if not _is_real_number(item) or abs(float(item) - runs_f[i]) > 1e-6:
                raise ValueError(f"samples/runs mismatch at {ctx}.samples[{i}]")

    s = sorted(runs_f)
    raw_min = s[0]
    raw_max = s[-1]
    raw_p50 = statistics.median(s)
    raw_p95 = percentile(s, 95)
    raw_stdev = statistics.stdev(s) if n >= 2 else 0.0
    p50_tol = 1e-6 if (n % 2 == 1) else 0.02

    if min(abs(mn - raw_min), abs(mn - round(raw_min, 2))) > 1e-6:
        raise ValueError(f"inconsistent min at {ctx}: stored={mn} recomputed={round(raw_min, 2)}")
    if min(abs(mx - raw_max), abs(mx - round(raw_max, 2))) > 1e-6:
        raise ValueError(f"inconsistent max at {ctx}: stored={mx} recomputed={round(raw_max, 2)}")
    if min(abs(p50 - raw_p50), abs(p50 - round(raw_p50, 2))) > p50_tol:
        raise ValueError(f"inconsistent p50 at {ctx}: stored={p50} recomputed={round(raw_p50, 2)}")
    if min(abs(p95 - raw_p95), abs(p95 - round(raw_p95, 2))) > 0.02:
        raise ValueError(f"inconsistent p95 at {ctx}: stored={p95} recomputed={round(raw_p95, 2)}")
    if min(abs(stdev - raw_stdev), abs(stdev - round(raw_stdev, 2))) > 0.02:
        raise ValueError(f"inconsistent stdev at {ctx}: stored={stdev} recomputed={round(raw_stdev, 2)}")
    if "median" in d:
        stored_med = _require_real_number(d, "median", ctx, min_val=0.0)
        if min(abs(stored_med - raw_p50), abs(stored_med - round(raw_p50, 2))) > p50_tol:
            raise ValueError(
                f"inconsistent median at {ctx}: stored={stored_med} recomputed={round(raw_p50, 2)}"
            )
    if "mean" in d:
        stored_mean = _require_real_number(d, "mean", ctx, min_val=0.0)
        raw_mean = statistics.fmean(s)
        if min(abs(stored_mean - raw_mean), abs(stored_mean - round(raw_mean, 2))) > 0.02:
            raise ValueError(
                f"inconsistent mean at {ctx}: stored={stored_mean} recomputed={round(raw_mean, 2)}"
            )

    return {
        "n": n,
        "p50": p50,
        "p95": p95,
        "min": mn,
        "max": mx,
        "stdev": stdev,
        "runs": runs_f,
    }


def _validate_ab_summary(
    obj: Any,
    ctx: str,
    *,
    require_delta: bool = True,
    expected_n: int | None = None,
    min_n: int = 1,
    positive_runs: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    d = _require_dict(obj, ctx)
    sa = _validate_summary(d.get("A"), f"{ctx}.A", positive_runs=positive_runs)
    sb = _validate_summary(d.get("B"), f"{ctx}.B", positive_runs=positive_runs)
    if sa["n"] < min_n or sb["n"] < min_n:
        raise ValueError(
            f"insufficient sample count at {ctx}: A.n={sa['n']} B.n={sb['n']} (expected >= {min_n})"
        )
    if sa["n"] != sb["n"]:
        raise ValueError(
            f"unbalanced A/B sample count at {ctx}: A.n={sa['n']} != B.n={sb['n']}"
        )
    if expected_n is not None and sa["n"] != expected_n:
        raise ValueError(
            f"sample count mismatch at {ctx}: A.n={sa['n']} B.n={sb['n']} expected={expected_n}"
        )
    if require_delta or "delta_pct" in d:
        stored_delta = _require_real_number(d, "delta_pct", ctx)
        _check_delta_pct(stored_delta, sa["p50"], sb["p50"], f"{ctx}.delta_pct", input_eps=0.005)
    return sa, sb


def _validate_ab_numeric_pair(
    obj: Any,
    ctx: str,
    *,
    require_delta: bool = True,
    positive: bool = False,
    min_val: float | None = None,
    max_val: float | None = None,
    input_eps: float = 0.005,
) -> tuple[float, float]:
    d = _require_dict(obj, ctx)
    a_val = _require_real_number(d, "A", ctx, positive=positive, min_val=min_val, max_val=max_val)
    b_val = _require_real_number(d, "B", ctx, positive=positive, min_val=min_val, max_val=max_val)
    if require_delta or "delta_pct" in d:
        stored_delta = _require_real_number(d, "delta_pct", ctx)
        _check_delta_pct(stored_delta, a_val, b_val, f"{ctx}.delta_pct", input_eps=input_eps)
    return a_val, b_val


def _validate_ab_int_pair(obj: Any, ctx: str, *, min_val: int = 0) -> tuple[int, int]:
    d = _require_dict(obj, ctx)
    a_val = _require_real_int(d, "A", ctx, min_val=min_val)
    b_val = _require_real_int(d, "B", ctx, min_val=min_val)
    return a_val, b_val


def _validate_ab_sha256_pair(obj: Any, ctx: str) -> tuple[str, str]:
    d = _require_dict(obj, ctx)
    sha_a = _require_sha256(d, "A", ctx)
    sha_b = _require_sha256(d, "B", ctx)
    return sha_a, sha_b


def _validate_binary_parity(obj: Any, ctx: str) -> dict[str, Any]:
    d = _require_dict(obj, ctx)
    bin_a, bin_b = _validate_ab_numeric_pair(
        d.get("bin_bytes"), f"{ctx}.bin_bytes", positive=True, input_eps=0.0
    )
    txt_a, txt_b = _validate_ab_numeric_pair(
        d.get("text_bytes"), f"{ctx}.text_bytes", positive=True, input_eps=0.0
    )
    if "bin_kib" in d:
        bk_a, bk_b = _validate_ab_numeric_pair(
            d.get("bin_kib"), f"{ctx}.bin_kib", positive=True, input_eps=0.05
        )
        if abs(bk_a - round(bin_a / 1024.0, 1)) > 0.15 or abs(bk_b - round(bin_b / 1024.0, 1)) > 0.15:
            raise ValueError(f"inconsistent bin_kib vs bin_bytes at {ctx}")
    if "text_kib" in d:
        tk_a, tk_b = _validate_ab_numeric_pair(
            d.get("text_kib"), f"{ctx}.text_kib", positive=True, input_eps=0.05
        )
        if abs(tk_a - round(txt_a / 1024.0, 1)) > 0.15 or abs(tk_b - round(txt_b / 1024.0, 1)) > 0.15:
            raise ValueError(f"inconsistent text_kib vs text_bytes at {ctx}")
    bin_sha_a, bin_sha_b = _validate_ab_sha256_pair(d.get("bin_sha256"), f"{ctx}.bin_sha256")
    txt_sha_a, txt_sha_b = _validate_ab_sha256_pair(d.get("text_sha256"), f"{ctx}.text_sha256")
    if not isinstance(d.get("bin_exact_match"), bool):
        raise ValueError(f"missing boolean {ctx}.bin_exact_match")
    if not isinstance(d.get("text_exact_match"), bool):
        raise ValueError(f"missing boolean {ctx}.text_exact_match")

    bin_digests_match = bin_sha_a == bin_sha_b
    if d["bin_exact_match"] != bin_digests_match:
        raise ValueError(
            f"inconsistent {ctx}.bin_exact_match={d['bin_exact_match']} for digests "
            f"A={bin_sha_a} B={bin_sha_b}"
        )
    if d["bin_exact_match"] and abs(bin_a - bin_b) > 1e-6:
        raise ValueError(f"inconsistent {ctx}.bin_exact_match=True with bin_bytes A={bin_a} != B={bin_b}")

    txt_digests_match = txt_sha_a == txt_sha_b
    if d["text_exact_match"] != txt_digests_match:
        raise ValueError(
            f"inconsistent {ctx}.text_exact_match={d['text_exact_match']} for digests "
            f"A={txt_sha_a} B={txt_sha_b}"
        )
    if d["text_exact_match"] and abs(txt_a - txt_b) > 1e-6:
        raise ValueError(f"inconsistent {ctx}.text_exact_match=True with text_bytes A={txt_a} != B={txt_b}")

    return {
        "bin_bytes": (bin_a, bin_b),
        "text_bytes": (txt_a, txt_b),
        "bin_sha256": (bin_sha_a, bin_sha_b),
        "text_sha256": (txt_sha_a, txt_sha_b),
    }


def _resolve_expected_rev(rev: str, repo: Path | None) -> str:
    if repo is not None and repo.exists():
        p = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", f"{rev}^{{commit}}"],
            capture_output=True,
            text=True,
        )
        if p.returncode == 0 and _is_full_git_hex_sha(p.stdout.strip()):
            return p.stdout.strip().lower()
    return rev.strip().lower()


def _rev_matches(actual_sha: str, expected_rev: str, repo: Path | None) -> bool:
    actual = actual_sha.strip().lower()
    expected = _resolve_expected_rev(expected_rev, repo)
    if not _is_git_hex_sha(actual) or not _is_git_hex_sha(expected):
        return False
    if len(actual) == 40 and len(expected) == 40:
        return actual == expected
    return actual == expected or actual.startswith(expected) or expected.startswith(actual)


def _validate_provenance_meta(
    meta: dict[str, Any],
    report_path: Path,
    *,
    expected_rev_a: str | None = None,
    expected_rev_b: str | None = None,
    repo: Path | None = None,
    allow_dirty: bool = False,
    require_kova_proved: bool = True,
    require_snapshot_provenance: bool = False,
    expected_provenance: dict[str, Any] | None = None,
    expected_tool_digests: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate commit SHAs, clean/dirty provenance, snapshot metadata, and tool binary digests."""
    rev_a = meta.get("rev_A")
    rev_b = meta.get("rev_B")
    if not _is_full_git_hex_sha(rev_a):
        raise ValueError(
            f"incomplete full report {report_path}: meta.rev_A must be a valid 40-char hex git SHA, got {rev_a!r}"
        )
    if not _is_full_git_hex_sha(rev_b):
        raise ValueError(
            f"incomplete full report {report_path}: meta.rev_B must be a valid 40-char hex git SHA, got {rev_b!r}"
        )
    rev_a_norm = str(rev_a).lower()
    rev_b_norm = str(rev_b).lower()
    if expected_rev_a is not None and not _rev_matches(rev_a_norm, expected_rev_a, repo):
        raise ValueError(
            f"full report {report_path} revision mismatch for rev_A: expected {expected_rev_a!r}, report has {rev_a!r}"
        )
    if expected_rev_b is not None and not _rev_matches(rev_b_norm, expected_rev_b, repo):
        raise ValueError(
            f"full report {report_path} revision mismatch for rev_B: expected {expected_rev_b!r}, report has {rev_b!r}"
        )

    for ver_key in ("kova_version", "z3_version", "cvc5_version"):
        if not _is_nonempty_str(meta.get(ver_key)):
            raise ValueError(f"incomplete full report {report_path}: missing meta.{ver_key}")

    required_sha_keys = ["kova_bin_sha256", "z3_bin_sha256", "cvc5_bin_sha256", "diff_A_to_B_sha256"]
    if require_kova_proved:
        required_sha_keys.insert(1, "kova_proved_bin_sha256")
    recorded_shas: dict[str, str] = {}
    for sha_key in required_sha_keys:
        recorded_shas[sha_key] = _require_sha256(meta, sha_key, "meta")

    dirty = meta.get("dirty")
    if not isinstance(dirty, bool):
        raise ValueError(f"incomplete full report {report_path}: missing boolean meta.dirty")
    if "repo_dirty" in meta:
        if not isinstance(meta["repo_dirty"], bool) or meta["repo_dirty"] != dirty:
            raise ValueError(
                f"inconsistent dirty provenance in {report_path}: meta.dirty={dirty} vs meta.repo_dirty={meta['repo_dirty']!r}"
            )

    dirty_diff = meta.get("dirty_diff_sha256")
    if "diff_sha256" in meta:
        alias_diff = meta["diff_sha256"]
        if (alias_diff or None) != (dirty_diff or None):
            raise ValueError(
                f"inconsistent diff fingerprint in {report_path}: meta.dirty_diff_sha256={dirty_diff!r} vs meta.diff_sha256={alias_diff!r}"
            )

    rev_b_mode = meta.get("rev_B_mode")
    if dirty:
        dirty_diff_norm: str | None = _require_sha256(meta, "dirty_diff_sha256", "meta")
        if rev_b_mode is not None and rev_b_mode != "dirty_worktree_snapshot":
            raise ValueError(
                f"inconsistent dirty provenance in {report_path}: meta.dirty=true with meta.rev_B_mode={rev_b_mode!r}"
            )
        if not allow_dirty:
            raise ValueError(
                f"report {report_path} was produced from a dirty working tree (meta.dirty=true, "
                f"dirty_diff_sha256={dirty_diff_norm[:16]}); pass --allow-dirty to accept dirty reports"
            )
    else:
        if dirty_diff is not None and dirty_diff != "":
            raise ValueError(
                f"report {report_path} claims meta.dirty=false but carries non-empty working-tree "
                f"diff fingerprint meta.dirty_diff_sha256={dirty_diff!r}"
            )
        dirty_diff_norm = None
        if "dirty_status_count" in meta:
            dsc = _require_real_int(meta, "dirty_status_count", "meta", min_val=0)
            if dsc != 0:
                raise ValueError(
                    f"report {report_path} claims meta.dirty=false with meta.dirty_status_count={dsc}"
                )
        if rev_b_mode is not None and rev_b_mode != "immutable_git_archive":
            raise ValueError(
                f"report {report_path} claims meta.dirty=false with non-immutable meta.rev_B_mode={rev_b_mode!r}"
            )

    sp_raw = meta.get("snapshot_provenance")
    if require_snapshot_provenance or sp_raw is not None:
        sp = _require_dict(sp_raw, "meta.snapshot_provenance")
        sp_rev_a = sp.get("rev_A")
        sp_rev_b = sp.get("rev_B")
        if not _is_full_git_hex_sha(sp_rev_a) or str(sp_rev_a).lower() != rev_a_norm:
            raise ValueError(
                f"snapshot provenance mismatch in {report_path}: meta.snapshot_provenance.rev_A={sp_rev_a!r} != meta.rev_A={rev_a_norm!r}"
            )
        if not _is_full_git_hex_sha(sp_rev_b) or str(sp_rev_b).lower() != rev_b_norm:
            raise ValueError(
                f"snapshot provenance mismatch in {report_path}: meta.snapshot_provenance.rev_B={sp_rev_b!r} != meta.rev_B={rev_b_norm!r}"
            )
        _require_sha256(sp, "rev_A_archive_sha256", "meta.snapshot_provenance")
        sp_diff = _require_sha256(sp, "diff_A_to_B_sha256", "meta.snapshot_provenance")
        if sp_diff != recorded_shas["diff_A_to_B_sha256"]:
            raise ValueError(
                f"snapshot provenance mismatch in {report_path}: diff_A_to_B_sha256 disagrees between meta and snapshot_provenance"
            )
        if not isinstance(sp.get("dirty"), bool) or sp["dirty"] != dirty:
            raise ValueError(
                f"snapshot provenance mismatch in {report_path}: dirty disagrees between meta and snapshot_provenance"
            )
        if dirty:
            sp_dd = _require_sha256(sp, "dirty_diff_sha256", "meta.snapshot_provenance")
            if sp_dd != dirty_diff_norm:
                raise ValueError(
                    f"snapshot provenance mismatch in {report_path}: dirty_diff_sha256 disagrees between meta and snapshot_provenance"
                )
            if "rev_B_mode" in sp and sp["rev_B_mode"] != "dirty_worktree_snapshot":
                raise ValueError(
                    f"snapshot provenance mismatch in {report_path}: invalid dirty rev_B_mode={sp['rev_B_mode']!r}"
                )
        else:
            _require_sha256(sp, "rev_B_archive_sha256", "meta.snapshot_provenance")
            if sp.get("dirty_diff_sha256") not in (None, ""):
                raise ValueError(
                    f"snapshot provenance mismatch in {report_path}: clean snapshot_provenance carries non-empty dirty_diff_sha256"
                )
            if "rev_B_mode" in sp and sp["rev_B_mode"] != "immutable_git_archive":
                raise ValueError(
                    f"snapshot provenance mismatch in {report_path}: invalid clean rev_B_mode={sp['rev_B_mode']!r}"
                )
        _require_sha256(sp, "snapshot_A_tree_sha256", "meta.snapshot_provenance")
        _require_sha256(sp, "snapshot_B_tree_sha256", "meta.snapshot_provenance")
        if sp.get("rev_B_mode") != rev_b_mode or rev_b_mode not in ("immutable_git_archive", "dirty_worktree_snapshot"):
            raise ValueError(f"snapshot provenance mismatch in {report_path}: rev_B_mode missing or inconsistent")
        if dirty and sp.get("rev_B_archive_sha256") is not None:
            raise ValueError(f"snapshot provenance mismatch in {report_path}: dirty snapshot cannot have an immutable B archive")

    if expected_tool_digests is not None:
        for raw_key, exp_digest in expected_tool_digests.items():
            norm_key = TOOL_DIGEST_KEY_ALIASES.get(raw_key)
            if norm_key is None:
                raise ValueError(f"unknown tool digest key in expected_tool_digests: {raw_key!r}")
            if not _is_sha256_hex(exp_digest):
                raise ValueError(f"invalid expected SHA-256 digest for {raw_key!r}: {exp_digest!r}")
            actual_digest = meta.get(norm_key)
            if not _is_sha256_hex(actual_digest):
                raise ValueError(
                    f"tool binary provenance missing or invalid in {report_path}: meta.{norm_key}"
                )
            if str(actual_digest).lower() != str(exp_digest).lower():
                raise ValueError(
                    f"tool binary provenance mismatch in {report_path} for {norm_key}: "
                    f"expected={str(exp_digest).lower()} report={str(actual_digest).lower()}"
                )

    if expected_provenance is not None:
        exp_ra = expected_provenance.get("rev_A")
        exp_rb = expected_provenance.get("rev_B")
        if not _is_full_git_hex_sha(exp_ra) or str(exp_ra).lower() != rev_a_norm:
            raise ValueError(
                f"actual snapshot provenance mismatch in {report_path} for rev_A: "
                f"runner={exp_ra!r} report={rev_a_norm!r}"
            )
        if not _is_full_git_hex_sha(exp_rb) or str(exp_rb).lower() != rev_b_norm:
            raise ValueError(
                f"actual snapshot provenance mismatch in {report_path} for rev_B: "
                f"runner={exp_rb!r} report={rev_b_norm!r}"
            )
        if "dirty" in expected_provenance and expected_provenance["dirty"] != dirty:
            raise ValueError(
                f"actual snapshot provenance mismatch in {report_path} for dirty: "
                f"runner={expected_provenance['dirty']!r} report={dirty!r}"
            )
        if "dirty_diff_sha256" in expected_provenance:
            exp_dd = expected_provenance["dirty_diff_sha256"] or None
            if (exp_dd.lower() if isinstance(exp_dd, str) else None) != dirty_diff_norm:
                raise ValueError(
                    f"actual snapshot provenance mismatch in {report_path} for dirty_diff_sha256: "
                    f"runner={exp_dd!r} report={dirty_diff_norm!r}"
                )
        if "diff_A_to_B_sha256" in expected_provenance:
            exp_diff = expected_provenance["diff_A_to_B_sha256"]
            if not _is_sha256_hex(exp_diff) or str(exp_diff).lower() != recorded_shas["diff_A_to_B_sha256"]:
                raise ValueError(
                    f"actual snapshot provenance mismatch in {report_path} for diff_A_to_B_sha256: "
                    f"runner={exp_diff!r} report={recorded_shas['diff_A_to_B_sha256']!r}"
                )
        common_tools = ["kova_bin_sha256", "z3_bin_sha256", "cvc5_bin_sha256"]
        if "kova_proved_bin_sha256" in expected_provenance:
            common_tools.append("kova_proved_bin_sha256")
        for tk in common_tools:
            exp_tv = _require_sha256(expected_provenance, tk, "runner")
            act_tv = _require_sha256(meta, tk, "meta")
            if exp_tv != act_tv:
                raise ValueError(
                    f"tool binary provenance mismatch in {report_path} for {tk}: "
                    f"runner={exp_tv!r} report={act_tv!r}"
                )
        exp_sp = _require_dict(expected_provenance.get("snapshot_provenance"), "runner.snapshot_provenance")
        sp = _require_dict(sp_raw, "meta.snapshot_provenance")
        for spk in ("rev_A", "rev_B", "rev_A_archive_sha256", "rev_B_archive_sha256",
                    "snapshot_A_tree_sha256", "snapshot_B_tree_sha256", "rev_B_mode", "dirty",
                    "dirty_diff_sha256", "diff_A_to_B_sha256"):
            if spk not in exp_sp or spk not in sp or sp[spk] != exp_sp[spk]:
                raise ValueError(
                    f"actual snapshot provenance mismatch in {report_path} for snapshot_provenance.{spk}: "
                    f"runner={exp_sp.get(spk)!r} report={sp.get(spk)!r}"
                )

    return meta


def verify_full_report(
    report_path: Path,
    *,
    expected_rev_a: str | None = None,
    expected_rev_b: str | None = None,
    repo: Path | None = None,
    allow_dirty: bool = False,
    expected_provenance: dict[str, Any] | None = None,
    expected_tool_digests: dict[str, str] | None = None,
    expected_reps: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Validate full-report structure; compare actual provenance when supplied by the fresh runner."""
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

    # 1. meta: immutable 40-char git SHAs, clean/dirty provenance, snapshot metadata & tool digests
    meta = _require_dict(data["meta"], "meta")
    _validate_provenance_meta(
        meta,
        report_path,
        expected_rev_a=expected_rev_a,
        expected_rev_b=expected_rev_b,
        repo=repo,
        allow_dirty=allow_dirty,
        require_kova_proved=True,
        require_snapshot_provenance=True,
        expected_provenance=expected_provenance,
        expected_tool_digests=expected_tool_digests,
    )
    input_digests = _require_dict(meta.get("input_digests"), "meta.input_digests")
    for dk in REQUIRED_INPUT_DIGEST_KEYS:
        _require_sha256(input_digests, dk, "meta.input_digests")

    if expected_provenance is not None:
        runner_inputs = _require_dict(expected_provenance.get("input_digests"), "runner.input_digests")
        for dk in REQUIRED_INPUT_DIGEST_KEYS:
            if _require_sha256(input_digests, dk, "meta.input_digests") != _require_sha256(runner_inputs, dk, "runner.input_digests"):
                raise ValueError(f"actual snapshot input digest mismatch for {dk}")

    # The canonical runner has a fixed coverage schedule. An older report or
    # a report declaring fewer repetitions must not satisfy the full gate.
    rep_expectations = dict(full_gate.FULL_EXPECTED_REPS)
    meta_reps = _require_dict(meta.get("expected_reps"), "meta.expected_reps")
    for key, n in rep_expectations.items():
        if _require_real_int(meta_reps, key, "meta.expected_reps", min_val=1) != n:
            raise ValueError(f"expected_reps mismatch for {key}: canonical runner requires {n}")
    if expected_reps is not None:
        for key, n in expected_reps.items():
            if not _is_real_int(n) or rep_expectations.get(key) != n:
                raise ValueError(f"expected_reps mismatch for {key}: canonical runner requires {rep_expectations.get(key)}")

    def _exp_reps(key: str, entry: dict[str, Any] | None = None) -> int | None:
        exp_val = rep_expectations.get(key)
        if entry is not None and "reps" in entry:
            entry_reps = _require_real_int(entry, "reps", key, min_val=1)
            if exp_val is not None and entry_reps != exp_val:
                raise ValueError(f"reps mismatch at {key}: entry.reps={entry_reps} != expected={exp_val}")
            return entry_reps
        return exp_val

    # 2. suite0_kprove_toolchain (compiler RSS, cold build timing, toolchain Mach-O digests)
    s0 = _require_dict(data["suite0_kprove_toolchain"], "suite0_kprove_toolchain")
    kp_a_sha = _require_sha256(s0, "kprove_a_sha256", "suite0_kprove_toolchain")
    kp_b_sha = _require_sha256(s0, "kprove_b_sha256", "suite0_kprove_toolchain")
    if expected_provenance is not None:
        for side, actual in (("A", kp_a_sha), ("B", kp_b_sha)):
            key = f"kprove_{side}_sha256"
            if actual != _require_sha256(expected_provenance, key, "runner"):
                raise ValueError(f"kprove binary provenance mismatch for {key}")
    kp_bin_parity = _validate_binary_parity(
        s0.get("kprove_binary_parity"), "suite0_kprove_toolchain.kprove_binary_parity"
    )
    if kp_bin_parity["bin_sha256"] != (kp_a_sha, kp_b_sha):
        raise ValueError(
            "suite0_kprove_toolchain kprove_a/b_sha256 disagrees with kprove_binary_parity.bin_sha256"
        )
    kp_bk_a, kp_bk_b = _validate_ab_numeric_pair(
        s0.get("kprove_bin_kib"), "suite0_kprove_toolchain.kprove_bin_kib", positive=True, input_eps=0.05
    )
    kp_tk_a, kp_tk_b = _validate_ab_numeric_pair(
        s0.get("kprove_text_kib"), "suite0_kprove_toolchain.kprove_text_kib", positive=True, input_eps=0.05
    )
    if (
        abs(kp_bk_a - round(kp_bin_parity["bin_bytes"][0] / 1024.0, 1)) > 0.15
        or abs(kp_bk_b - round(kp_bin_parity["bin_bytes"][1] / 1024.0, 1)) > 0.15
        or abs(kp_tk_a - round(kp_bin_parity["text_bytes"][0] / 1024.0, 1)) > 0.15
        or abs(kp_tk_b - round(kp_bin_parity["text_bytes"][1] / 1024.0, 1)) > 0.15
    ):
        raise ValueError("suite0_kprove_toolchain KiB metrics disagree with kprove_binary_parity byte counts")
    s0_exp_n = _exp_reps("suite0_kprove_cold_build", s0)
    s0_ms_a, _ = _validate_ab_summary(
        s0.get("kprove_cold_build_ms"), "suite0_kprove_toolchain.kprove_cold_build_ms", expected_n=s0_exp_n
    )
    s0_rss_a, _ = _validate_ab_summary(
        s0.get("kprove_cold_build_rss_mib"),
        "suite0_kprove_toolchain.kprove_cold_build_rss_mib",
        expected_n=s0_ms_a["n"], positive_runs=True,
    )
    s0_foot_a, _ = _validate_ab_summary(
        s0.get("kprove_cold_build_footprint_mib"),
        "suite0_kprove_toolchain.kprove_cold_build_footprint_mib",
        expected_n=s0_ms_a["n"], positive_runs=True,
    )
    if s0_rss_a["n"] != s0_ms_a["n"] or s0_foot_a["n"] != s0_ms_a["n"]:
        raise ValueError("suite0_kprove_toolchain cold build metric sample counts disagree")

    # 3. suite1_regular_builds_tests (user_project builds & tests)
    s1 = _require_dict(data["suite1_regular_builds_tests"], "suite1_regular_builds_tests")
    for wl in REQUIRED_SUITE1_WORKLOADS:
        entry = _require_dict(s1.get(wl), f"suite1_regular_builds_tests.{wl}")
        wl_exp_n = _exp_reps("suite1_regular_builds_tests", entry)
        w_a, _ = _validate_ab_summary(
            entry.get("wall_ms"), f"suite1_regular_builds_tests.{wl}.wall_ms", expected_n=wl_exp_n
        )
        _validate_ab_summary(
            entry.get("rss_mib"), f"suite1_regular_builds_tests.{wl}.rss_mib", expected_n=w_a["n"], positive_runs=True
        )

    # 4. suite2_incremental_verify (incremental verification metrics)
    s2 = _require_dict(data["suite2_incremental_verify"], "suite2_incremental_verify")
    for sc in REQUIRED_SUITE2_SCENARIOS:
        entry = _require_dict(s2.get(sc), f"suite2_incremental_verify.{sc}")
        sc_exp_n = _exp_reps("suite2_incremental_verify", entry)
        p_a, _ = _validate_ab_summary(
            entry.get("prove_ms"), f"suite2_incremental_verify.{sc}.prove_ms", expected_n=sc_exp_n
        )
        _validate_ab_summary(
            entry.get("e2e_edit_build_test_prove_ms"),
            f"suite2_incremental_verify.{sc}.e2e_edit_build_test_prove_ms",
            expected_n=p_a["n"],
        )
        _validate_ab_summary(
            entry.get("rss_mib"),
            f"suite2_incremental_verify.{sc}.rss_mib",
            positive_runs=True,
            require_delta=False,
            expected_n=p_a["n"],
        )
        tot_a, tot_b = _validate_ab_int_pair(
            entry.get("vcs_total_median"), f"suite2_incremental_verify.{sc}.vcs_total_median", min_val=1
        )
        rec_a, rec_b = _validate_ab_int_pair(
            entry.get("vcs_recomputed_median"),
            f"suite2_incremental_verify.{sc}.vcs_recomputed_median",
            min_val=0,
        )
        if rec_a > tot_a or rec_b > tot_b:
            raise ValueError(
                f"suite2_incremental_verify.{sc} vcs_recomputed_median exceeds vcs_total_median"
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
    n_wt = _require_real_int(s3, "n_worktrees", "suite3_parallel_8_worktrees", min_val=1)
    if n_wt != REQUIRED_WORKTREE_COUNT:
        raise ValueError(
            f"suite3_parallel_8_worktrees.n_worktrees must be {REQUIRED_WORKTREE_COUNT}, got {n_wt}"
        )
    s3_wc = _require_real_int(s3, "worker_count", "suite3_parallel_8_worktrees", min_val=1)
    if s3_wc != REQUIRED_WORKTREE_COUNT:
        raise ValueError(
            f"suite3_parallel_8_worktrees.worker_count must be {REQUIRED_WORKTREE_COUNT}, got {s3_wc}"
        )
    s3_workers = s3.get("workers")
    if (
        not isinstance(s3_workers, list)
        or len(s3_workers) != REQUIRED_WORKTREE_COUNT
        or len({str(x) for x in s3_workers if _is_nonempty_str(x)}) != REQUIRED_WORKTREE_COUNT
    ):
        raise ValueError(
            f"suite3_parallel_8_worktrees.workers must contain {REQUIRED_WORKTREE_COUNT} distinct non-empty worker IDs"
        )
    for wave_name in REQUIRED_SUITE3_WAVES:
        w = _require_dict(s3.get(wave_name), f"suite3_parallel_8_worktrees.{wave_name}")
        wall_delta = _require_real_number(w, "wall_delta_pct", f"suite3_parallel_8_worktrees.{wave_name}")
        wave_exp_n = _exp_reps("suite3_parallel_8_worktrees", w)
        wave_totals: dict[str, dict[str, Any]] = {}
        for side in ("A", "B"):
            wctx = f"suite3_parallel_8_worktrees.{wave_name}.{side}"
            ws = _require_dict(w.get(side), wctx)
            wc = _require_real_int(ws, "worker_count", wctx, min_val=1)
            if wc != REQUIRED_WORKTREE_COUNT:
                raise ValueError(f"{wctx}.worker_count must be {REQUIRED_WORKTREE_COUNT}, got {wc}")
            w_workers = ws.get("workers")
            if (
                not isinstance(w_workers, list)
                or len(w_workers) != REQUIRED_WORKTREE_COUNT
                or len({str(x) for x in w_workers if _is_nonempty_str(x)}) != REQUIRED_WORKTREE_COUNT
            ):
                raise ValueError(
                    f"{wctx}.workers must contain {REQUIRED_WORKTREE_COUNT} distinct non-empty worker IDs"
                )
            metric_summaries: dict[str, dict[str, Any]] = {}
            for metric in (
                "total_wall_ms",
                "worker_p50_ms",
                "worker_p95_ms",
                "peak_concurrent_rss_mib",
                "peak_concurrent_cpu_pct",
            ):
                metric_summaries[metric] = _validate_summary(ws.get(metric), f"{wctx}.{metric}", positive_runs=metric == "peak_concurrent_rss_mib")
            wave_n = metric_summaries["total_wall_ms"]["n"]
            if wave_exp_n is not None and wave_n != wave_exp_n:
                raise ValueError(
                    f"sample count mismatch at {wctx}.total_wall_ms: n={wave_n} expected={wave_exp_n}"
                )
            for metric, ms in metric_summaries.items():
                if ms["n"] != wave_n:
                    raise ValueError(
                        f"{wctx}.{metric}.n={ms['n']} disagrees with total_wall_ms.n={wave_n}"
                    )
            worker_max_summary: dict[str, Any] | None = None
            if "worker_max_ms" in ws:
                worker_max_summary = _validate_summary(ws.get("worker_max_ms"), f"{wctx}.worker_max_ms")
                if worker_max_summary["n"] != wave_n:
                    raise ValueError(
                        f"{wctx}.worker_max_ms.n={worker_max_summary['n']} disagrees with total_wall_ms.n={wave_n}"
                    )
            per_wave_lats = ws.get("worker_latencies_per_wave")
            if not isinstance(per_wave_lats, list) or len(per_wave_lats) != wave_n:
                raise ValueError(
                    f"{wctx}.worker_latencies_per_wave must have length {wave_n} matching total_wall_ms.n"
                )
            for wi, wlats in enumerate(per_wave_lats):
                if not isinstance(wlats, list) or len(wlats) != REQUIRED_WORKTREE_COUNT:
                    raise ValueError(
                        f"{wctx}.worker_latencies_per_wave[{wi}] must have {REQUIRED_WORKTREE_COUNT} worker samples"
                    )
                wlats_f: list[float] = []
                for wj, sample in enumerate(wlats):
                    if not _is_real_number(sample) or float(sample) < 0.0:
                        raise ValueError(
                            f"invalid numeric worker sample at {wctx}.worker_latencies_per_wave[{wi}][{wj}]"
                        )
                    wlats_f.append(float(sample))
                exp_wp50 = round(statistics.median(wlats_f), 2)
                exp_wp95 = round(percentile(wlats_f, 95), 2)
                max_worker_ms = max(wlats_f)
                stored_wp50 = metric_summaries["worker_p50_ms"]["runs"][wi]
                stored_wp95 = metric_summaries["worker_p95_ms"]["runs"][wi]
                wave_wall_ms = metric_summaries["total_wall_ms"]["runs"][wi]
                if abs(stored_wp50 - exp_wp50) > 0.02:
                    raise ValueError(
                        f"inconsistent {wctx}.worker_p50_ms.runs[{wi}]: stored={stored_wp50} recomputed={exp_wp50}"
                    )
                if abs(stored_wp95 - exp_wp95) > 0.02:
                    raise ValueError(
                        f"inconsistent {wctx}.worker_p95_ms.runs[{wi}]: stored={stored_wp95} recomputed={exp_wp95}"
                    )
                if worker_max_summary is not None:
                    stored_wmax = worker_max_summary["runs"][wi]
                    exp_wmax = round(max_worker_ms, 2)
                    if abs(stored_wmax - exp_wmax) > 0.02:
                        raise ValueError(
                            f"inconsistent {wctx}.worker_max_ms.runs[{wi}]: stored={stored_wmax} recomputed={exp_wmax}"
                        )
                # R1-30 temporal consistency: parallel wave total wall time cannot be shorter
                # than any individual worker's duration (modulo sub-0.05 ms rounding).
                if wave_wall_ms + WAVE_CLOCK_ROUNDING_TOL_MS < max_worker_ms:
                    raise ValueError(
                        f"temporally inconsistent parallel wave at {wctx} wave[{wi}]: "
                        f"total_wall_ms={wave_wall_ms} < max_worker_ms={round(max_worker_ms, 2)}"
                    )
                if (
                    wave_wall_ms + WAVE_CLOCK_ROUNDING_TOL_MS < stored_wp95
                    or wave_wall_ms + WAVE_CLOCK_ROUNDING_TOL_MS < stored_wp50
                ):
                    raise ValueError(
                        f"temporally inconsistent parallel wave summary at {wctx} wave[{wi}]: "
                        f"total_wall_ms={wave_wall_ms} < worker_p50/p95 ({stored_wp50}/{stored_wp95})"
                    )
            _require_real_int(ws, "solver_runs_median", wctx, min_val=0)
            _require_real_int(ws, "inflight_waits_median", wctx, min_val=0)
            wave_totals[side] = metric_summaries["total_wall_ms"]
        if wave_totals["A"]["n"] != wave_totals["B"]["n"]:
            raise ValueError(
                f"unbalanced A/B sample count at suite3_parallel_8_worktrees.{wave_name}: "
                f"A.n={wave_totals['A']['n']} != B.n={wave_totals['B']['n']}"
            )
        _check_delta_pct(
            wall_delta,
            wave_totals["A"]["p50"],
            wave_totals["B"]["p50"],
            f"suite3_parallel_8_worktrees.{wave_name}.wall_delta_pct",
            input_eps=0.005,
        )
    disk = _require_dict(s3.get("disk"), "suite3_parallel_8_worktrees.disk")
    disk_total_delta = _require_real_number(disk, "total_delta_pct", "suite3_parallel_8_worktrees.disk")
    disk_cache_delta = _require_real_number(disk, "kprove_cache_delta_pct", "suite3_parallel_8_worktrees.disk")
    disk_sides: dict[str, dict[str, float]] = {}
    for side in ("A", "B"):
        dctx = f"suite3_parallel_8_worktrees.disk.{side}"
        ds = _require_dict(disk.get(side), dctx)
        vals: dict[str, float] = {}
        for dk in (
            "worktrees_total_kib",
            "local_release_outputs_kib",
            "shared_kova_cache_kib",
            "shared_kprove_cache_kib",
            "grand_total_mib",
        ):
            vals[dk] = _require_real_number(ds, dk, dctx, min_val=0.0)
        exp_mib = round(
            (vals["worktrees_total_kib"] + vals["shared_kova_cache_kib"] + vals["shared_kprove_cache_kib"])
            / 1024.0,
            2,
        )
        if abs(vals["grand_total_mib"] - exp_mib) > 0.05:
            raise ValueError(
                f"inconsistent {dctx}.grand_total_mib: stored={vals['grand_total_mib']} recomputed={exp_mib}"
            )
        disk_sides[side] = vals
    _check_delta_pct(
        disk_total_delta,
        disk_sides["A"]["grand_total_mib"],
        disk_sides["B"]["grand_total_mib"],
        "suite3_parallel_8_worktrees.disk.total_delta_pct",
        input_eps=0.005,
    )
    _check_delta_pct(
        disk_cache_delta,
        disk_sides["A"]["shared_kprove_cache_kib"],
        disk_sides["B"]["shared_kprove_cache_kib"],
        "suite3_parallel_8_worktrees.disk.kprove_cache_delta_pct",
        input_eps=0.0,
    )
    stale = _require_dict(s3.get("stale_rejection_pass"), "suite3_parallel_8_worktrees.stale_rejection_pass")
    if stale.get("A") is not True or stale.get("B") is not True:
        raise ValueError("suite3_parallel_8_worktrees.stale_rejection_pass must be true for both A and B")

    # 6. suite4_user_binary_and_runtime (artifacts: binary digests, cert parity, startup & runtime benchmarks)
    s4 = _require_dict(data["suite4_user_binary_and_runtime"], "suite4_user_binary_and_runtime")
    s4_kib: dict[str, tuple[float, float]] = {}
    for size_key in (
        "aq_pilot_bin_kib",
        "aq_pilot_text_kib",
        "stage4_bench_bin_kib",
        "stage4_bench_text_kib",
    ):
        s4_kib[size_key] = _validate_ab_numeric_pair(
            s4.get(size_key), f"suite4_user_binary_and_runtime.{size_key}", positive=True, input_eps=0.05
        )
    aq_bp = _validate_binary_parity(
        s4.get("aq_pilot_binary_parity"),
        "suite4_user_binary_and_runtime.aq_pilot_binary_parity",
    )
    sb_bp = _validate_binary_parity(
        s4.get("stage4_bench_binary_parity"),
        "suite4_user_binary_and_runtime.stage4_bench_binary_parity",
    )
    for kib_key, byte_pair in (
        ("aq_pilot_bin_kib", aq_bp["bin_bytes"]),
        ("aq_pilot_text_kib", aq_bp["text_bytes"]),
        ("stage4_bench_bin_kib", sb_bp["bin_bytes"]),
        ("stage4_bench_text_kib", sb_bp["text_bytes"]),
    ):
        if (
            abs(s4_kib[kib_key][0] - round(byte_pair[0] / 1024.0, 1)) > 0.15
            or abs(s4_kib[kib_key][1] - round(byte_pair[1] / 1024.0, 1)) > 0.15
        ):
            raise ValueError(f"suite4_user_binary_and_runtime.{kib_key} disagrees with binary_parity byte counts")

    cert = _require_dict(s4.get("cert_parity"), "suite4_user_binary_and_runtime.cert_parity")
    cert_count_a = _require_real_int(cert, "count_A", "suite4_user_binary_and_runtime.cert_parity", min_val=1)
    cert_count_b = _require_real_int(cert, "count_B", "suite4_user_binary_and_runtime.cert_parity", min_val=1)
    if cert_count_a != cert_count_b:
        raise ValueError(
            f"suite4_user_binary_and_runtime.cert_parity count mismatch: count_A={cert_count_a} != count_B={cert_count_b}"
        )
    raw_cert_a, raw_cert_b = _validate_ab_sha256_pair(
        cert.get("raw_sha256"), "suite4_user_binary_and_runtime.cert_parity.raw_sha256"
    )
    norm_cert_a, norm_cert_b = _validate_ab_sha256_pair(
        cert.get("normalized_sha256"),
        "suite4_user_binary_and_runtime.cert_parity.normalized_sha256",
    )
    if "raw_bytes_exact_match" in cert:
        if not isinstance(cert["raw_bytes_exact_match"], bool):
            raise ValueError("suite4_user_binary_and_runtime.cert_parity.raw_bytes_exact_match must be boolean")
        if cert["raw_bytes_exact_match"] != (raw_cert_a == raw_cert_b):
            raise ValueError(
                f"suite4_user_binary_and_runtime.cert_parity.raw_bytes_exact_match disagrees with raw_sha256 "
                f"(A={raw_cert_a}, B={raw_cert_b})"
            )
    if cert.get("semantic_exact_match") is not True or cert.get("exact_match") is not True:
        raise ValueError("suite4_user_binary_and_runtime.cert_parity must have exact semantic match == true")
    if norm_cert_a != norm_cert_b:
        raise ValueError(
            f"suite4_user_binary_and_runtime.cert_parity claims exact_match=true with mismatched "
            f"normalized_sha256 (A={norm_cert_a} != B={norm_cert_b})"
        )

    for app_key, rep_key in (
        ("cold_startup_stage4_bench", "suite4_cold_startup"),
        ("aq_pilot_full_workload", "suite4_aq_pilot_full_workload"),
    ):
        app = _require_dict(s4.get(app_key), f"suite4_user_binary_and_runtime.{app_key}")
        app_exp_n = _exp_reps(rep_key, app)
        app_w_a, _ = _validate_ab_summary(
            app.get("wall_ms"),
            f"suite4_user_binary_and_runtime.{app_key}.wall_ms",
            expected_n=app_exp_n,
        )
        _validate_ab_summary(
            app.get("rss_mib"),
            f"suite4_user_binary_and_runtime.{app_key}.rss_mib",
            positive_runs=True,
            require_delta=False,
            expected_n=app_w_a["n"],
        )

    rt = _require_dict(s4.get("runtime_benchmarks"), "suite4_user_binary_and_runtime.runtime_benchmarks")
    for mode in REQUIRED_RUNTIME_MODES:
        mctx = f"suite4_user_binary_and_runtime.runtime_benchmarks.{mode}"
        m = _require_dict(rt.get(mode), mctx)
        rt_exp_n = _exp_reps("suite4_runtime_benchmarks", m)
        _require_sha256(m, "reference_stdout_sha256", mctx)
        if m.get("all_runs_digest_match") is not True:
            raise ValueError(f"{mctx}.all_runs_digest_match must be true")
        mismatches = _require_real_int(m, "mismatch_count", mctx, min_val=0)
        if mismatches != 0:
            raise ValueError(f"{mctx}.mismatch_count must be 0")
        warm_a, warm_b = _validate_ab_int_pair(
            m.get("warmup_runs_verified"), f"{mctx}.warmup_runs_verified", min_val=1
        )
        timed_a, timed_b = _validate_ab_int_pair(
            m.get("timed_runs_verified"), f"{mctx}.timed_runs_verified", min_val=1
        )
        if warm_a != warm_b:
            raise ValueError(f"{mctx}.warmup_runs_verified unbalanced: A={warm_a} != B={warm_b}")
        if timed_a != timed_b:
            raise ValueError(f"{mctx}.timed_runs_verified unbalanced: A={timed_a} != B={timed_b}")
        total_verified = _require_real_int(m, "total_runs_verified", mctx, min_val=2)
        wall_a, wall_b = _validate_ab_summary(m.get("wall_ms"), f"{mctx}.wall_ms", expected_n=rt_exp_n)
        rss_a, rss_b = _validate_ab_summary(
            m.get("rss_mib"), f"{mctx}.rss_mib", require_delta=False, expected_n=wall_a["n"], positive_runs=True
        )
        if timed_a != wall_a["n"] or timed_b != wall_b["n"]:
            raise ValueError(
                f"{mctx}.timed_runs_verified ({timed_a}/{timed_b}) disagrees with wall_ms sample counts "
                f"({wall_a['n']}/{wall_b['n']})"
            )
        if timed_a != rss_a["n"] or timed_b != rss_b["n"]:
            raise ValueError(
                f"{mctx}.timed_runs_verified ({timed_a}/{timed_b}) disagrees with rss_mib sample counts "
                f"({rss_a['n']}/{rss_b['n']})"
            )
        expected_total_verified = warm_a + warm_b + timed_a + timed_b
        if total_verified != expected_total_verified:
            raise ValueError(
                f"{mctx}.total_runs_verified mismatch: stored={total_verified} "
                f"expected={expected_total_verified} (warmup={warm_a}+{warm_b}, timed={timed_a}+{timed_b})"
            )
        if "verified_runs" in m:
            vr = _require_real_int(m, "verified_runs", mctx, min_val=2)
            if vr != expected_total_verified:
                raise ValueError(
                    f"{mctx}.verified_runs mismatch: stored={vr} expected={expected_total_verified}"
                )
        if "warmup" in m:
            w_val = _require_real_int(m, "warmup", mctx, min_val=1)
            if w_val != warm_a:
                raise ValueError(f"{mctx}.warmup={w_val} disagrees with warmup_runs_verified={warm_a}")
        if "reps" in m:
            r_val = _require_real_int(m, "reps", mctx, min_val=1)
            if r_val != timed_a:
                raise ValueError(f"{mctx}.reps={r_val} disagrees with timed_runs_verified={timed_a}")

    return {
        "path": str(report_path),
        "sha256": sha256_file(report_path),
        "sections": list(REQUIRED_FULL_REPORT_SECTIONS),
        "runtime_provenance_compared": expected_provenance is not None,
        "meta": meta,
    }


def verify_elseif_report(
    report_path: Path,
    *,
    expected_rev_a: str | None = None,
    expected_rev_b: str | None = None,
    repo: Path | None = None,
    allow_dirty: bool = False,
    expected_reps: int | None = None,
    expected_tool_digests: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate provenance, sample cardinality, and statistics of an elseif A/B report."""
    if not report_path.is_file():
        raise FileNotFoundError(f"missing elseif Stage 6 A/B report at {report_path}")
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in elseif report {report_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"elseif report {report_path} must be a JSON object")

    meta = _require_dict(data.get("meta"), "meta")
    _validate_provenance_meta(
        meta,
        report_path,
        expected_rev_a=expected_rev_a,
        expected_rev_b=expected_rev_b,
        repo=repo,
        allow_dirty=allow_dirty,
        require_kova_proved=False,
        require_snapshot_provenance=True,
        expected_tool_digests=expected_tool_digests,
    )
    input_digests = _require_dict(meta.get("input_digests"), "meta.input_digests")
    for key in REQUIRED_INPUT_DIGEST_KEYS:
        _require_sha256(input_digests, key, "meta.input_digests")
    _require_sha256(meta, "kprove_A_sha256", "meta")
    _require_sha256(meta, "kprove_B_sha256", "meta")
    reps = _require_real_int(meta, "reps_per_side", "meta", min_val=1)
    if expected_reps is not None and reps != expected_reps:
        raise ValueError(
            f"elseif report {report_path} reps_per_side mismatch: stored={reps} expected={expected_reps}"
        )

    branches = _require_dict(data.get("branches"), "branches")
    for bkey in REQUIRED_ELSEIF_BRANCHES:
        bctx = f"branches.{bkey}"
        b = _require_dict(branches.get(bkey), bctx)
        if b.get("z3_cvc5_both_proved") is not True:
            raise ValueError(f"{bctx}.z3_cvc5_both_proved must be true")
        _validate_ab_summary(b.get("wall_ms"), f"{bctx}.wall_ms", expected_n=reps)
        _validate_ab_summary(b.get("verify_ms"), f"{bctx}.verify_ms", expected_n=reps)
        _validate_ab_summary(b.get("rss_mib"), f"{bctx}.rss_mib", expected_n=reps, positive_runs=True)

    return {
        "path": str(report_path),
        "sha256": sha256_file(report_path),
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
    m = re.search(r"(\d+)\s+maximum resident set size", p.stderr)
    if not m or int(m.group(1)) <= 0:
        raise RuntimeError(f"missing or zero maximum resident set size: {cmd}")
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
    *,
    rev_a_input: str | None = None,
    rev_b_input: str | None = None,
) -> dict[str, Any]:
    """Snapshot Side A and Side B from immutable `git archive` revisions (rejecting dirty B by default)."""
    return full_gate.prepare_ab_snapshots(
        repo=repo,
        ab_root=ab_root,
        rev_a=rev_a,
        rev_b=rev_b,
        allow_dirty=allow_dirty,
        rev_a_input=rev_a_input,
        rev_b_input=rev_b_input,
    )


def build_kprove_in(repo_dir: Path, cread_fallback: Path = CREAD, *, kova_bin: str, tool_env: dict[str, str]) -> Path:
    cread_dir = repo_dir / "vendor/cread/macos-arm64"
    if not cread_dir.is_dir():
        cread_dir = cread_fallback
    env = tool_env.copy()
    env["LIBRARY_PATH"] = str(cread_dir)
    env["CPATH"] = str(cread_dir)
    subprocess.run(
        [kova_bin, "build", "--release"],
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
    rev_a_input: str | None = None,
    rev_b_input: str | None = None,
) -> dict[str, Any]:
    if not _is_real_int(reps) or reps < 1:
        raise ValueError(f"reps must be a positive integer, got {reps!r}")
    repo_root = repo.resolve()
    # Resolve both refs ONCE up-front to immutable 40-char commit SHAs (R7-06).
    resolved_a = full_gate.resolve_git_commit_sha(repo_root, base_rev)
    resolved_b = full_gate.resolve_git_commit_sha(repo_root, rev_b)
    tmp = Path(tempfile.mkdtemp(prefix="stage6-elseif-ab."))
    try:
        snaps = prepare_elseif_snapshots(
            repo=repo_root,
            ab_root=tmp,
            rev_a=resolved_a,
            rev_b=resolved_b,
            allow_dirty=allow_dirty,
            rev_a_input=rev_a_input if rev_a_input is not None else base_rev,
            rev_b_input=rev_b_input if rev_b_input is not None else rev_b,
        )
        tool_env = full_gate.runner_tool_environment()
        tool_ids = {name: full_gate.resolve_tool_sha256(name, env=tool_env) for name in ("kova", "z3", "cvc5")}
        kova_path, kova_sha256 = tool_ids["kova"]
        z3_path, z3_sha256 = tool_ids["z3"]
        cvc5_path, cvc5_sha256 = tool_ids["cvc5"]
        kova_ver = subprocess.check_output([kova_path, "--version"], env=tool_env, text=True).strip()
        z3_ver = subprocess.check_output([z3_path, "--version"], env=tool_env, text=True).strip()
        cvc5_ver = subprocess.check_output([cvc5_path, "--version"], env=tool_env, text=True).splitlines()[0].strip()

        input_digests = full_gate.capture_snapshot_input_digests(snaps["repo_a"], snaps["repo_b"])
        cread_fallback = repo_root / "vendor/cread/macos-arm64"
        kprove_a = build_kprove_in(snaps["repo_a"], cread_fallback=cread_fallback, kova_bin=kova_path, tool_env=tool_env)
        kprove_b = build_kprove_in(snaps["repo_b"], cread_fallback=cread_fallback, kova_bin=kova_path, tool_env=tool_env)

        results: dict[str, Any] = {
            "meta": {
                "rev_A": snaps["rev_a_full"],
                "rev_A_input": snaps["rev_a_input"],
                "rev_B": snaps["rev_b_full"],
                "rev_B_input": snaps["rev_b_input"],
                "rev_B_mode": snaps["rev_b_mode"],
                "dirty": snaps["dirty"],
                "dirty_diff_sha256": snaps["dirty_diff_sha256"],
                "dirty_status_count": snaps["dirty_status_count"],
                "diff_A_to_B_sha256": snaps["diff_a_to_b_sha256"],
                "snapshot_provenance": snaps["snapshot_provenance"],
                "input_digests": input_digests,
                "kprove_A_sha256": sha256_file(kprove_a),
                "kprove_B_sha256": sha256_file(kprove_b),
                "kova_version": kova_ver,
                "kova_bin_path": kova_path,
                "kova_bin_sha256": kova_sha256,
                "z3_version": z3_ver,
                "z3_bin_path": z3_path,
                "z3_bin_sha256": z3_sha256,
                "cvc5_version": cvc5_ver,
                "cvc5_bin_path": cvc5_path,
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
                    env=tool_env,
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
                env=tool_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            for kp in (kprove_a, kprove_b):
                subprocess.run(
                    [str(kp), "--no-cache", "--json", "--stats", str(src_path)],
                    check=True,
                    env=tool_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )

            wall: dict[str, list[float]] = {"A": [], "B": []}
            verify: dict[str, list[float]] = {"A": [], "B": []}
            rss: dict[str, list[float]] = {"A": [], "B": []}

            for side in schedule:
                kp = kprove_a if side == "A" else kprove_b
                r = run_time_l([str(kp), "--no-cache", "--json", "--stats", str(src_path)], env=tool_env)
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

        full_gate.require_stable_toolchain(tool_ids, tool_env)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        verify_elseif_report(
            out_path,
            expected_rev_a=snaps["rev_a_full"],
            expected_rev_b=snaps["rev_b_full"],
            allow_dirty=allow_dirty,
            expected_reps=reps,
            expected_tool_digests={
                "kova": kova_sha256,
                "z3": z3_sha256,
                "cvc5": cvc5_sha256,
            },
        )
        return results
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def resolve_proved_identity(path: Path) -> tuple[str, str]:
    """Use the explicitly selected compiler, never a fallback or report path."""
    resolved = path.resolve(strict=True)
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise ValueError(f"selected kova_proved is not an executable file: {resolved}")
    return full_gate.resolve_tool_sha256(resolved)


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
    ap.add_argument("--kova-proved", type=Path, default=full_gate.KOVA_PROVED,
                    help="Path to the kova_proved binary used by the full benchmark (--mode all)")
    args = ap.parse_args(argv)
    if args.reps < 1:
        print(f"ERROR: --reps must be >= 1, got {args.reps}", file=sys.stderr)
        return 2
    repo_root = args.repo.resolve()
    rev_a_input = args.rev_a if args.rev_a is not None else DEFAULT_BASE_REV
    rev_b_input = args.rev_b if args.rev_b is not None else DEFAULT_REV_B
    # R7-06: Resolve both refs ONCE up-front to immutable 40-char commit SHAs before invoking any runner.
    resolved_rev_a = _resolve_expected_rev(rev_a_input, repo_root)
    resolved_rev_b = _resolve_expected_rev(rev_b_input, repo_root)

    full_info: dict[str, Any] | None = None
    proved_identity: tuple[str, str] | None = None
    if args.mode == "all":
        try:
            full_info = verify_full_report(
                args.full_report,
                expected_rev_a=resolved_rev_a,
                expected_rev_b=resolved_rev_b,
                repo=repo_root,
                allow_dirty=args.allow_dirty,
            )
            # This tool is used only by the full runner, not by elseif.
            # Bind it explicitly before spending time running the benchmark.
            proved_identity = resolve_proved_identity(args.kova_proved)
            if proved_identity[1].lower() != full_info["meta"]["kova_proved_bin_sha256"].lower():
                raise ValueError("tool binary provenance mismatch for kova_proved_bin_sha256")
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if not _is_full_git_hex_sha(resolved_rev_a):
        print(
            f"ERROR: failed to resolve --rev-a {rev_a_input!r} to an immutable 40-char git commit SHA in {repo_root}",
            file=sys.stderr,
        )
        return 2
    if not _is_full_git_hex_sha(resolved_rev_b):
        print(
            f"ERROR: failed to resolve --rev-b {rev_b_input!r} to an immutable 40-char git commit SHA in {repo_root}",
            file=sys.stderr,
        )
        return 2

    try:
        res = run_elseif_ab(
            resolved_rev_a,
            args.reps,
            args.out,
            rev_b=resolved_rev_b,
            repo=repo_root,
            allow_dirty=args.allow_dirty,
            rev_a_input=rev_a_input,
            rev_b_input=rev_b_input,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    # R7-06: Verify actual snapshotted revisions recorded by the runner match the up-front resolved SHAs.
    actual_meta = res.get("meta") if isinstance(res, dict) else None
    if not isinstance(actual_meta, dict):
        print("ERROR: elseif benchmark runner returned malformed metadata", file=sys.stderr)
        return 1
    actual_rev_a = str(actual_meta.get("rev_A", "")).lower()
    actual_rev_b = str(actual_meta.get("rev_B", "")).lower()
    if actual_rev_a != resolved_rev_a.lower() or actual_rev_b != resolved_rev_b.lower():
        print(
            f"ERROR: snapshot revision mismatch between resolved SHAs "
            f"({resolved_rev_a}, {resolved_rev_b}) and actual runner provenance "
            f"({actual_rev_a}, {actual_rev_b})",
            file=sys.stderr,
        )
        return 1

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
            if proved_identity is None or resolve_proved_identity(args.kova_proved) != proved_identity:
                raise ValueError("selected kova_proved identity changed during benchmark")
            full_info = verify_full_report(
                args.full_report,
                expected_rev_a=actual_rev_a,
                expected_rev_b=actual_rev_b,
                repo=repo_root,
                allow_dirty=args.allow_dirty,
                expected_provenance=actual_meta,
                expected_tool_digests={"kova_proved": proved_identity[1]},
            )
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(
            f"Verified full Stage 6 A/B report: {full_info['path']} "
            f"(sha256={full_info['sha256'][:16]}, sections={len(full_info['sections'])})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
