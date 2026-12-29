#!/usr/bin/env python3
"""Strict interleaved A/B acceptance gate: Baseline 5076129 (A) vs Direct VIR (B).

Covers all 4 criteria:
  1. Regular user-project builds & tests (cold/warm kova check, kova build --release, kova test)
  2. Incremental verification (leaf edit & dependent contract edit: VC recompute, cache hit rate,
     full edit -> build -> test -> prove pipeline)
  3. 8 parallel git worktrees (cold, warm, divergent edits: P50/P95, wall-clock, peak concurrent RSS,
     CPU, actual physical disk incl. shared caches + release outputs, zero stale reuse, plus
     interleaved 5-rep kprove compiler-build RSS check)
  4. Real user-project release binary size, full Mach-O & __TEXT,__text SHA-256 digests, full
     proof-certificate content SHA-256 parity, cold startup, and per-run digest-verified runtime
     benchmarks (aq_pilot + kova_proved stage4_bench dot_simd/sum_simd/tightloop).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import math
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

LANG = Path(__file__).resolve().parent.parent
CREAD = LANG / "vendor/cread/macos-arm64"
KOVA_PROVED = LANG / "kova_fork/src_work/kova-out/release/kova_proved"
OUT_JSON = LANG / "bench/results/stage6-vir-ab-full.json"
DEFAULT_REV_A = "5076129"
DEFAULT_REV_B = "HEAD"
FULL_EXPECTED_REPS = {
    "suite0_kprove_cold_build": 5,
    "suite1_regular_builds_tests": 5,
    "suite2_incremental_verify": 7,
    "suite3_parallel_8_worktrees": 3,
    "suite4_cold_startup": 15,
    "suite4_aq_pilot_full_workload": 5,
    "suite4_runtime_benchmarks": 7,
}

MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
FAT_CIGAM = 0xBEBAFECA
CPU_TYPE_ARM64 = 0x0100000C
LC_SEGMENT_64 = 0x19


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def hash_directory_tree(
    root: Path,
    ignore_names: tuple[str, ...] = (".git", "kova-out", "target", "__pycache__"),
) -> str:
    """Compute a deterministic SHA-256 digest over all files under `root`."""
    if not root.exists():
        raise FileNotFoundError(f"cannot hash missing directory: {root}")
    h = hashlib.sha256()
    ignore_set = set(ignore_names)
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in ignore_set)
        for fn in sorted(filenames):
            if fn in ignore_set:
                continue
            files.append(Path(dirpath) / fn)
    for fp in sorted(files):
        rel = fp.relative_to(root).as_posix()
        if fp.is_symlink():
            target = os.readlink(fp)
            h.update(f"L\0{rel}\0{target}\n".encode("utf-8"))
        elif fp.is_file():
            st = fp.stat()
            digest = sha256_file(fp)
            h.update(f"F\0{rel}\0{st.st_size}\0{digest}\n".encode("utf-8"))
    return h.hexdigest()


def capture_snapshot_input_digests(repo_a: Path, repo_b: Path) -> dict[str, str]:
    """Record the identical input inventory for both independent runners."""
    return {
        f"{name}_{side}_sha256": hash_directory_tree(repo / rel)
        for name, rel, sides in (
            ("kprove", "kprove", (("A", repo_a), ("B", repo_b))),
            ("aq_pilot", "aq_pilot", (("A", repo_a), ("B", repo_b))),
            ("libs", "libs", (("A", repo_a), ("B", repo_b))),
            ("stage4_bench", "bench/stage4_bench", (("B", repo_b),)),
        )
        for side, repo in sides
    }


def _extract_macho64_text_slice(data: bytes, base_off: int, slice_size: int) -> bytes:
    if slice_size < 32 or base_off + slice_size > len(data):
        raise ValueError("Mach-O 64-bit slice truncated")
    magic, _cputype, _cpusub, _ft, ncmds, sizeofcmds, _flags, _res = struct.unpack_from(
        "<IiiIIIII", data, base_off
    )
    if magic != MH_MAGIC_64:
        raise ValueError(f"unsupported Mach-O magic: 0x{magic:08x}")
    cmd_off = base_off + 32
    cmds_end = cmd_off + sizeofcmds
    if cmds_end > base_off + slice_size:
        raise ValueError("Mach-O load commands exceed slice size")
    for _ in range(ncmds):
        if cmd_off + 8 > cmds_end:
            raise ValueError("Mach-O load command truncated")
        cmd, cmdsize = struct.unpack_from("<II", data, cmd_off)
        if cmdsize < 8 or cmd_off + cmdsize > cmds_end:
            raise ValueError("invalid Mach-O load command size")
        if cmd == LC_SEGMENT_64:
            if cmdsize < 72:
                raise ValueError("LC_SEGMENT_64 command truncated")
            segname = data[cmd_off + 8 : cmd_off + 24].split(b"\x00", 1)[0]
            (nsects,) = struct.unpack_from("<I", data, cmd_off + 64)
            if segname == b"__TEXT":
                sect_off = cmd_off + 72
                for _si in range(nsects):
                    if sect_off + 80 > cmd_off + cmdsize:
                        raise ValueError("section_64 entry truncated")
                    sectname = data[sect_off : sect_off + 16].split(b"\x00", 1)[0]
                    s_segname = data[sect_off + 16 : sect_off + 32].split(b"\x00", 1)[0]
                    _addr, s_size, s_offset = struct.unpack_from("<QQI", data, sect_off + 32)
                    if sectname == b"__text" and s_segname == b"__TEXT":
                        abs_start = base_off + s_offset
                        abs_end = abs_start + s_size
                        if abs_end > base_off + slice_size:
                            raise ValueError("__TEXT,__text section extends past file end")
                        return data[abs_start:abs_end]
                    sect_off += 80
        cmd_off += cmdsize
    raise ValueError("__TEXT,__text section not found in Mach-O binary")


def extract_macho_text_section(bin_path: Path) -> bytes:
    """Extract raw bytes of the `__TEXT,__text` section from a 64-bit Mach-O binary."""
    data = bin_path.read_bytes()
    if len(data) < 4:
        raise ValueError(f"file too small to be Mach-O: {bin_path}")
    (magic_le,) = struct.unpack_from("<I", data, 0)
    if magic_le == MH_MAGIC_64:
        return _extract_macho64_text_slice(data, 0, len(data))
    (magic_be,) = struct.unpack_from(">I", data, 0)
    if magic_be in (FAT_MAGIC, FAT_CIGAM):
        if len(data) < 8:
            raise ValueError(f"truncated fat Mach-O header: {bin_path}")
        (nfat_arch,) = struct.unpack_from(">I", data, 4)
        off = 8
        chosen: tuple[int, int] | None = None
        for _ in range(nfat_arch):
            if off + 20 > len(data):
                raise ValueError(f"truncated fat_arch table: {bin_path}")
            cputype, _sub, slice_off, slice_sz, _align = struct.unpack_from(">IIIII", data, off)
            if chosen is None or cputype == CPU_TYPE_ARM64:
                chosen = (slice_off, slice_sz)
                if cputype == CPU_TYPE_ARM64:
                    break
            off += 20
        if chosen is None:
            raise ValueError(f"empty fat Mach-O binary: {bin_path}")
        return _extract_macho64_text_slice(data, chosen[0], chosen[1])
    raise ValueError(f"not a supported 64-bit Mach-O binary: {bin_path} (magic=0x{magic_le:08x})")


def inspect_macho_binary(bin_path: Path) -> dict[str, Any]:
    """Return full file and `__TEXT,__text` byte sizes plus SHA-256 digests."""
    raw = bin_path.read_bytes()
    text_bytes = extract_macho_text_section(bin_path)
    return {
        "path": str(bin_path),
        "bin_bytes": len(raw),
        "bin_kib": round(len(raw) / 1024.0, 1),
        "bin_sha256": sha256_bytes(raw),
        "text_bytes": len(text_bytes),
        "text_kib": round(len(text_bytes) / 1024.0, 1),
        "text_sha256": sha256_bytes(text_bytes),
    }


def compare_macho_binaries(info_a: dict[str, Any], info_b: dict[str, Any]) -> dict[str, Any]:
    """Compare two Mach-O binaries strictly by full binary and `__TEXT,__text` SHA-256 digests."""
    return {
        "bin_bytes": {
            "A": info_a["bin_bytes"],
            "B": info_b["bin_bytes"],
            "delta_pct": pct_delta(info_b["bin_bytes"], info_a["bin_bytes"]),
        },
        "bin_kib": {
            "A": info_a["bin_kib"],
            "B": info_b["bin_kib"],
            "delta_pct": pct_delta(info_b["bin_bytes"], info_a["bin_bytes"]),
        },
        "bin_sha256": {"A": info_a["bin_sha256"], "B": info_b["bin_sha256"]},
        "bin_exact_match": info_a["bin_sha256"] == info_b["bin_sha256"],
        "text_bytes": {
            "A": info_a["text_bytes"],
            "B": info_b["text_bytes"],
            "delta_pct": pct_delta(info_b["text_bytes"], info_a["text_bytes"]),
        },
        "text_kib": {
            "A": info_a["text_kib"],
            "B": info_b["text_kib"],
            "delta_pct": pct_delta(info_b["text_bytes"], info_a["text_bytes"]),
        },
        "text_sha256": {"A": info_a["text_sha256"], "B": info_b["text_sha256"]},
        "text_exact_match": info_a["text_sha256"] == info_b["text_sha256"],
    }


def _normalize_cert_path(raw_path: str, workspace_root: Path) -> str:
    norm_raw = os.path.normpath(raw_path)
    roots = [os.path.normpath(str(workspace_root))]
    try:
        resolved = os.path.normpath(str(workspace_root.resolve()))
        if resolved not in roots:
            roots.append(resolved)
    except OSError:
        pass
    for r in roots:
        prefix = r.rstrip("/") + "/"
        if norm_raw.startswith(prefix):
            return "<ROOT>/" + norm_raw[len(prefix) :]
        if norm_raw == r:
            return "<ROOT>"
    return norm_raw


def inspect_proof_cert(cert_path: Path, workspace_root: Path) -> dict[str, Any]:
    """Compute raw SHA-256 and normalized semantic SHA-256 (with full provenance/hashes) of a `.kproof` cert."""
    raw_bytes = cert_path.read_bytes()
    raw_sha256 = sha256_bytes(raw_bytes)
    lines = [ln for ln in raw_bytes.decode("utf-8").splitlines() if ln.strip()]
    if not lines:
        raise ValueError(f"empty proof certificate: {cert_path}")
    header = lines[0]
    meta_lines: list[str] = []
    dep_entries: list[str] = []
    fn_entries: list[str] = []
    for ln in lines[1:]:
        parts = ln.split("\t")
        if parts[0] == "@meta":
            meta_lines.append("\t".join(parts))
        elif parts[0] == "@dep":
            if len(parts) < 3:
                raise ValueError(f"malformed @dep line in {cert_path}: {ln}")
            norm_p = _normalize_cert_path(parts[1], workspace_root)
            dep_entries.append("\t".join(["@dep", norm_p, *parts[2:]]))
        elif ln.startswith("@"):
            meta_lines.append(ln)
        else:
            if len(parts) < 3:
                raise ValueError(f"malformed function cert line in {cert_path}: {ln}")
            norm_p = _normalize_cert_path(parts[0], workspace_root)
            fn_entries.append("\t".join([norm_p, *parts[1:]]))

    canonical_lines = [header, *sorted(meta_lines), *sorted(dep_entries), *sorted(fn_entries)]
    normalized_payload = ("\n".join(canonical_lines) + "\n").encode("utf-8")
    return {
        "raw_bytes_len": len(raw_bytes),
        "raw_sha256": raw_sha256,
        "normalized_sha256": sha256_bytes(normalized_payload),
        "header": header,
        "meta_lines": sorted(meta_lines),
        "dep_entries": sorted(dep_entries),
        "fn_entries": sorted(fn_entries),
        "fn_count": len(fn_entries),
    }


def compare_proof_certs(cert_a: dict[str, Any], cert_b: dict[str, Any]) -> dict[str, Any]:
    """Compare two certificates strictly by raw bytes SHA-256 and normalized semantic content SHA-256."""
    raw_exact = cert_a["raw_sha256"] == cert_b["raw_sha256"]
    semantic_exact = (
        cert_a["normalized_sha256"] == cert_b["normalized_sha256"]
        and cert_a["header"] == cert_b["header"]
        and cert_a["meta_lines"] == cert_b["meta_lines"]
        and cert_a["dep_entries"] == cert_b["dep_entries"]
        and cert_a["fn_entries"] == cert_b["fn_entries"]
    )
    return {
        "count_A": cert_a["fn_count"],
        "count_B": cert_b["fn_count"],
        "raw_bytes_len": {"A": cert_a["raw_bytes_len"], "B": cert_b["raw_bytes_len"]},
        "raw_sha256": {"A": cert_a["raw_sha256"], "B": cert_b["raw_sha256"]},
        "raw_bytes_exact_match": raw_exact,
        "normalized_sha256": {
            "A": cert_a["normalized_sha256"],
            "B": cert_b["normalized_sha256"],
        },
        "semantic_exact_match": semantic_exact,
        "exact_match": semantic_exact,
    }


def inspect_git_worktree_state(repo: Path) -> dict[str, Any]:
    """Inspect whether `repo` has uncommitted tracked changes or untracked files."""
    head_rev = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    status_out = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain=v1"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    status_lines = [ln for ln in status_out.splitlines() if ln.strip()]
    if not status_lines:
        return {
            "head_rev": head_rev,
            "dirty": False,
            "status_lines": [],
            "dirty_diff_sha256": None,
        }

    h = hashlib.sha256()
    tracked_diff = subprocess.run(
        ["git", "-C", str(repo), "diff", "HEAD"],
        capture_output=True,
        check=True,
    ).stdout
    h.update(b"TRACKED_DIFF\0")
    h.update(tracked_diff)
    untracked_out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    for raw_rel in sorted(x for x in untracked_out.split(b"\x00") if x):
        rel = raw_rel.decode("utf-8", errors="surrogateescape")
        fp = repo / rel
        h.update(b"UNTRACKED\0" + raw_rel + b"\0")
        if fp.is_file():
            h.update(sha256_file(fp).encode("ascii"))
        elif fp.is_symlink():
            h.update(os.readlink(fp).encode("utf-8", errors="surrogateescape"))
        h.update(b"\n")
    return {
        "head_rev": head_rev,
        "dirty": True,
        "status_lines": status_lines,
        "dirty_diff_sha256": h.hexdigest(),
    }


def resolve_git_commit_sha(repo: Path, rev: str) -> str:
    """Resolve `rev` once to an immutable 40-char lowercase hex commit SHA."""
    p = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{rev}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    sha = p.stdout.strip().lower()
    if p.returncode != 0 or not re.match(r"^[0-9a-f]{40}$", sha):
        raise RuntimeError(
            f"failed to resolve git commit revision {rev!r} in {repo}: {p.stderr.strip()}"
        )
    return sha


def snapshot_git_revision_with_digest(repo: Path, rev: str, dest: Path) -> tuple[str, str]:
    """Create an immutable snapshot of git commit `rev` in `dest` and return `(full_sha, archive_sha256)`."""
    full_sha = resolve_git_commit_sha(repo, rev)
    archive_bytes = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", full_sha],
        capture_output=True,
        check=True,
    ).stdout
    archive_sha256 = sha256_bytes(archive_bytes)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:") as tf:
        try:
            tf.extractall(path=dest, filter="data")
        except TypeError:
            tf.extractall(path=dest)
    return full_sha, archive_sha256


def snapshot_git_revision(repo: Path, rev: str, dest: Path) -> str:
    """Create an immutable snapshot of git commit `rev` in `dest` using `git archive`."""
    full_sha, _archive_sha256 = snapshot_git_revision_with_digest(repo, rev, dest)
    return full_sha


def prepare_ab_snapshots(
    repo: Path,
    ab_root: Path,
    rev_a: str,
    rev_b: str,
    allow_dirty: bool,
    *,
    rev_a_input: str | None = None,
    rev_b_input: str | None = None,
) -> dict[str, Any]:
    """Snapshot Side A and Side B cleanly from immutable git revisions (rejecting dirty B by default)."""
    wt_state = inspect_git_worktree_state(repo)
    if wt_state["dirty"] and not allow_dirty:
        preview = "; ".join(wt_state["status_lines"][:5])
        raise RuntimeError(
            f"Refusing to run A/B gate on dirty working tree for Side B ({len(wt_state['status_lines'])} "
            f"dirty path(s): {preview}). Commit/stash changes or explicitly pass --allow-dirty."
        )

    # Resolve both refs ONCE up-front to immutable 40-char commit SHAs (R7-06).
    resolved_rev_a = resolve_git_commit_sha(repo, rev_a)
    resolved_rev_b = resolve_git_commit_sha(repo, rev_b)

    repo_a = ab_root / "repo_A"
    repo_b = ab_root / "repo_B"
    rev_a_full, rev_a_archive_sha256 = snapshot_git_revision_with_digest(repo, resolved_rev_a, repo_a)
    if rev_a_full != resolved_rev_a:
        raise RuntimeError(
            f"Side A snapshot SHA mismatch: resolved={resolved_rev_a} snapshotted={rev_a_full}"
        )
    snapshot_a_tree_sha256 = hash_directory_tree(repo_a)

    if wt_state["dirty"]:
        rev_b_full = wt_state["head_rev"].lower()
        rev_b_archive_sha256: str | None = None
        shutil.copytree(
            repo,
            repo_b,
            symlinks=True,
            ignore=shutil.ignore_patterns(".git", "kova-out", "target", "__pycache__"),
        )
        snapshot_b_tree_sha256 = hash_directory_tree(repo_b)
        diff_a_to_b_bytes = subprocess.run(
            ["git", "-C", str(repo), "diff", rev_a_full],
            capture_output=True,
            check=True,
        ).stdout
        diff_a_to_b_sha256 = sha256_bytes(
            diff_a_to_b_bytes + b"\0DIRTY\0" + (wt_state["dirty_diff_sha256"] or "").encode("ascii")
        )
        rev_b_mode = "dirty_worktree_snapshot"
    else:
        rev_b_full, rev_b_archive_sha256 = snapshot_git_revision_with_digest(
            repo, resolved_rev_b, repo_b
        )
        if rev_b_full != resolved_rev_b:
            raise RuntimeError(
                f"Side B snapshot SHA mismatch: resolved={resolved_rev_b} snapshotted={rev_b_full}"
            )
        snapshot_b_tree_sha256 = hash_directory_tree(repo_b)
        diff_a_to_b_bytes = subprocess.run(
            ["git", "-C", str(repo), "diff", rev_a_full, rev_b_full],
            capture_output=True,
            check=True,
        ).stdout
        diff_a_to_b_sha256 = sha256_bytes(diff_a_to_b_bytes)
        rev_b_mode = "immutable_git_archive"

    snapshot_provenance = {
        "rev_A": rev_a_full,
        "rev_B": rev_b_full,
        "rev_A_archive_sha256": rev_a_archive_sha256,
        "rev_B_archive_sha256": rev_b_archive_sha256,
        "snapshot_A_tree_sha256": snapshot_a_tree_sha256,
        "snapshot_B_tree_sha256": snapshot_b_tree_sha256,
        "rev_B_mode": rev_b_mode,
        "dirty": wt_state["dirty"],
        "dirty_diff_sha256": wt_state["dirty_diff_sha256"],
        "diff_A_to_B_sha256": diff_a_to_b_sha256,
    }

    return {
        "repo_a": repo_a,
        "repo_b": repo_b,
        "rev_a_input": rev_a_input if rev_a_input is not None else rev_a,
        "rev_a_full": rev_a_full,
        "rev_a_archive_sha256": rev_a_archive_sha256,
        "snapshot_a_tree_sha256": snapshot_a_tree_sha256,
        "rev_b_input": rev_b_input if rev_b_input is not None else rev_b,
        "rev_b_full": rev_b_full,
        "rev_b_mode": rev_b_mode,
        "rev_b_archive_sha256": rev_b_archive_sha256,
        "snapshot_b_tree_sha256": snapshot_b_tree_sha256,
        "dirty": wt_state["dirty"],
        "dirty_diff_sha256": wt_state["dirty_diff_sha256"],
        "dirty_status_count": len(wt_state["status_lines"]),
        "diff_a_to_b_sha256": diff_a_to_b_sha256,
        "snapshot_provenance": snapshot_provenance,
    }


def run_verified_ab_benchmark(
    mode_name: str,
    run_fn_a: Callable[[], dict[str, Any]],
    run_fn_b: Callable[[], dict[str, Any]],
    warmup_reps: int = 1,
    timed_reps: int = 7,
    forbidden_substring: str = "unknown mode",
) -> dict[str, Any]:
    """Run interleaved A/B warmups + timed iterations, verifying stdout SHA-256 on EVERY run."""
    if warmup_reps < 1 or timed_reps < 1:
        raise ValueError("warmup_reps and timed_reps must be >= 1")

    ref_digest: str | None = None
    ref_preview: str = ""
    warmup_checked = {"A": 0, "B": 0}
    timed_checked = {"A": 0, "B": 0}
    ms_a: list[float] = []
    ms_b: list[float] = []
    rss_a: list[float] = []
    rss_b: list[float] = []

    def check_output(phase: str, side: str, idx: int, stdout: str) -> None:
        nonlocal ref_digest, ref_preview
        if forbidden_substring and forbidden_substring in stdout:
            raise RuntimeError(
                f"benchmark {mode_name} {phase} {side}[{idx}] contained forbidden output "
                f"({forbidden_substring!r}): {stdout.strip()!r}"
            )
        digest = sha256_bytes(stdout.encode("utf-8"))
        if ref_digest is None:
            ref_digest = digest
            ref_preview = stdout.strip()
        elif digest != ref_digest:
            raise RuntimeError(
                f"runtime output digest mismatch in {mode_name} ({phase} side={side} run={idx}): "
                f"expected_sha256={ref_digest} actual_sha256={digest} actual_out={stdout.strip()!r}"
            )

    for wi in range(warmup_reps):
        for side, fn in (("A", run_fn_a), ("B", run_fn_b)):
            r = fn()
            check_output("warmup", side, wi, r["stdout"])
            warmup_checked[side] += 1

    for ti in range(timed_reps):
        for side, fn, l_ms, l_rss in (
            ("A", run_fn_a, ms_a, rss_a),
            ("B", run_fn_b, ms_b, rss_b),
        ):
            r = fn()
            check_output("timed", side, ti, r["stdout"])
            timed_checked[side] += 1
            l_ms.append(r["wall_ms"])
            l_rss.append(r["rss_mib"])

    assert ref_digest is not None
    total_verified = (
        warmup_checked["A"] + warmup_checked["B"] + timed_checked["A"] + timed_checked["B"]
    )
    return {
        "parity": f"bit-exact-all-runs ({ref_preview})",
        "reference_stdout_sha256": ref_digest,
        "warmup_runs_verified": warmup_checked,
        "timed_runs_verified": timed_checked,
        "total_runs_verified": total_verified,
        "all_runs_digest_match": True,
        "mismatch_count": 0,
        "wall_ms": {
            "A": summarize(ms_a),
            "B": summarize(ms_b),
            "delta_pct": pct_delta(statistics.median(ms_b), statistics.median(ms_a)),
        },
        "rss_mib": {"A": summarize(rss_a), "B": summarize(rss_b)},
    }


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
    insts = 0
    m = re.search(r"(\d+)\s+maximum resident set size", p.stderr)
    if not m or int(m.group(1)) <= 0:
        raise RuntimeError(f"missing or zero maximum resident set size: {cmd}")
    rss = int(m.group(1))
    m = re.search(r"(\d+)\s+peak memory footprint", p.stderr)
    foot = int(m.group(1)) if m and int(m.group(1)) > 0 else None
    m = re.search(r"(\d+)\s+instructions retired", p.stderr)
    if m:
        insts = int(m.group(1))
    return {
        "rc": p.returncode,
        "wall_ms": dt_ms,
        "rss_mib": rss / (1024 * 1024),
        "footprint_mib": foot / (1024 * 1024) if foot is not None else None,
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


def absolute_tool_spelling(path: str) -> str:
    # Preserve symlink/.. traversal exactly as the OS would resolve it.
    return path if os.path.isabs(path) else os.path.join(os.getcwd(), path or os.curdir)


def runner_tool_environment() -> dict[str, str]:
    """Freeze PATH against the caller cwd before running in isolated worktrees."""
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(absolute_tool_spelling(part) for part in os.get_exec_path(env))
    return env


def resolve_tool_sha256(name_or_path: str | Path, *, env: dict[str, str] | None = None) -> tuple[str, str]:
    # Bare command strings follow execvp/PATH lookup; a Path or qualified
    # string explicitly names a file. Never prefer an unrelated cwd file.
    raw = os.fspath(name_or_path)
    if isinstance(name_or_path, str) and not os.path.dirname(raw):
        found = shutil.which(raw, path=env.get("PATH") if env is not None else None)
        if found is None:
            raise FileNotFoundError(f"tool binary not found on PATH: {raw}")
        raw = found
    selected = Path(absolute_tool_spelling(raw))
    if not selected.is_file() or not os.access(selected, os.X_OK):
        raise FileNotFoundError(f"tool binary not executable: {selected}")
    # Keep the absolute executable spelling for argv[0]/symlink dispatch,
    # while the digest reads the actual target bytes.
    return str(selected), sha256_file(selected)


def require_stable_toolchain(identities: dict[str | Path, tuple[str, str]], env: dict[str, str]) -> None:
    for selector, expected in identities.items():
        if resolve_tool_sha256(selector, env=env) != expected:
            raise RuntimeError(f"tool binary identity changed during benchmark: {selector}")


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
        if self._thread.is_alive() or not self.samples or self.peak_rss_mib <= 0:
            raise RuntimeError("parallel wave resource sampling missing or incomplete")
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


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Strict interleaved Stage 6 Direct VIR A/B acceptance gate")
    ap.add_argument("--repo", type=Path, default=LANG, help="Git repository root to snapshot A and B from")
    ap.add_argument("--rev-a", default=DEFAULT_REV_A, help="Immutable baseline git revision for Side A")
    ap.add_argument("--rev-b", default=DEFAULT_REV_B, help="Immutable candidate git revision for Side B")
    ap.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Explicitly allow benchmarking a dirty working tree as Side B (records dirty=true and diff hash)",
    )
    ap.add_argument("--out", type=Path, default=OUT_JSON, help="Output JSON report path")
    ap.add_argument("--kova-proved", type=Path, default=KOVA_PROVED, help="Path to kova_proved binary")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    repo_root = args.repo.resolve()
    cread_dir = repo_root / "vendor/cread/macos-arm64"
    kova_proved_bin = args.kova_proved.resolve()

    ab_root = Path(tempfile.mkdtemp(prefix="stage6-ab-"))
    try:
        print(f"=== Workspace: {ab_root} ===", flush=True)
        try:
            resolved_rev_a = resolve_git_commit_sha(repo_root, args.rev_a)
            resolved_rev_b = resolve_git_commit_sha(repo_root, args.rev_b)
            snaps = prepare_ab_snapshots(
                repo=repo_root,
                ab_root=ab_root,
                rev_a=resolved_rev_a,
                rev_b=resolved_rev_b,
                allow_dirty=args.allow_dirty,
                rev_a_input=args.rev_a,
                rev_b_input=args.rev_b,
            )
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

        repo_a: Path = snaps["repo_a"]
        repo_b: Path = snaps["repo_b"]

        # Bind the actual PATH selection and use it in every worktree.
        tool_env = runner_tool_environment()
        tool_ids = {name: resolve_tool_sha256(name, env=tool_env)
                    for name in ("kova", "z3", "cvc5", kova_proved_bin)}
        kova_bin_path, kova_bin_sha256 = tool_ids["kova"]
        kova_proved_path, kova_proved_sha256 = tool_ids[kova_proved_bin]
        z3_bin_path, z3_bin_sha256 = tool_ids["z3"]
        cvc5_bin_path, cvc5_bin_sha256 = tool_ids["cvc5"]
        kova_ver = subprocess.run([kova_bin_path, "--version"], env=tool_env, capture_output=True, text=True, check=True).stdout.strip()
        z3_ver = subprocess.run([z3_bin_path, "--version"], env=tool_env, capture_output=True, text=True, check=True).stdout.strip()
        cvc5_ver = subprocess.run([cvc5_bin_path, "--version"], env=tool_env, capture_output=True, text=True, check=True).stdout.splitlines()[0].strip()

        input_digests = capture_snapshot_input_digests(repo_a, repo_b)

        # ------------------------------------------------------------------
        # 0. Interleaved 5-rep clean kprove build (checks build time & RSS!)
        # ------------------------------------------------------------------
        print("=== [0/4] Interleaved 5-rep kprove cold build (A vs B) ===", flush=True)
        env_base = {**tool_env, "LIBRARY_PATH": str(cread_dir), "CPATH": str(cread_dir)}
        build_a_ms, build_b_ms = [], []
        build_a_rss, build_b_rss = [], []
        build_a_foot, build_b_foot = [], []
        kprove_a_bin = repo_a / "kprove/kova-out/release/kprove"
        kprove_b_bin = repo_b / "kprove/kova-out/release/kprove"

        for rep in range(5):
            for _label, kdir, l_ms, l_rss, l_foot in [
                ("A", repo_a / "kprove", build_a_ms, build_a_rss, build_a_foot),
                ("B", repo_b / "kprove", build_b_ms, build_b_rss, build_b_foot),
            ]:
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    xdg = make_isolated_xdg(Path(td))
                    r = run_time_l(
                        [kova_bin_path, "build", "--release"],
                        cwd=kdir,
                        env={**env_base, "XDG_CACHE_HOME": str(xdg)},
                    )
                    l_ms.append(r["wall_ms"])
                    l_rss.append(r["rss_mib"])
                    if r["footprint_mib"] is None:
                        raise RuntimeError("missing or zero peak memory footprint for kprove cold build")
                    l_foot.append(r["footprint_mib"])
            print(
                f"  rep {rep+1}/5: A={build_a_ms[-1]:.0f}ms ({build_a_rss[-1]:.0f}MiB) | "
                f"B={build_b_ms[-1]:.0f}ms ({build_b_rss[-1]:.0f}MiB)",
                flush=True,
            )

        ka_info = inspect_macho_binary(kprove_a_bin)
        kb_info = inspect_macho_binary(kprove_b_bin)
        kprove_cmp = compare_macho_binaries(ka_info, kb_info)
        suite0 = {
            "kprove_a_sha256": ka_info["bin_sha256"],
            "kprove_b_sha256": kb_info["bin_sha256"],
            "kprove_binary_parity": kprove_cmp,
            "kprove_bin_kib": kprove_cmp["bin_kib"],
            "kprove_text_kib": kprove_cmp["text_kib"],
            "kprove_cold_build_ms": {
                "A": summarize(build_a_ms),
                "B": summarize(build_b_ms),
                "delta_pct": pct_delta(statistics.median(build_b_ms), statistics.median(build_a_ms)),
            },
            "kprove_cold_build_rss_mib": {
                "A": summarize(build_a_rss),
                "B": summarize(build_b_rss),
                "delta_pct": pct_delta(statistics.median(build_b_rss), statistics.median(build_a_rss)),
            },
            "kprove_cold_build_footprint_mib": {
                "A": summarize(build_a_foot),
                "B": summarize(build_b_foot),
                "delta_pct": pct_delta(statistics.median(build_b_foot), statistics.median(build_a_foot)),
            },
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

        def copy_user_proj(dest: Path, src_repo: Path) -> Path:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src_repo / "aq_pilot", dest / "aq_pilot", ignore=shutil.ignore_patterns("kova-out"))
            shutil.copytree(src_repo / "libs", dest / "libs", ignore=shutil.ignore_patterns("kova-out"))
            return dest / "aq_pilot"

        for _rep in range(5):
            for side, src_repo in [("A", repo_a), ("B", repo_b)]:
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    tdp = Path(td)
                    proj = copy_user_proj(tdp / "ws", src_repo)
                    xdg = make_isolated_xdg(tdp)
                    env = {**tool_env, "XDG_CACHE_HOME": str(xdg)}
                    r = run_time_l([kova_bin_path, "check"], cwd=proj, env=env)
                    s1_metrics["cold_check"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["cold_check"][f"{side}_rss"].append(r["rss_mib"])
                    r = run_time_l([kova_bin_path, "check"], cwd=proj, env=env)
                    s1_metrics["warm_check"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["warm_check"][f"{side}_rss"].append(r["rss_mib"])
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    tdp = Path(td)
                    proj = copy_user_proj(tdp / "ws", src_repo)
                    xdg = make_isolated_xdg(tdp)
                    env = {**tool_env, "XDG_CACHE_HOME": str(xdg)}
                    r = run_time_l([kova_bin_path, "build", "--release"], cwd=proj, env=env)
                    s1_metrics["cold_build_rel"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["cold_build_rel"][f"{side}_rss"].append(r["rss_mib"])
                    r = run_time_l([kova_bin_path, "build", "--release"], cwd=proj, env=env)
                    s1_metrics["warm_build_rel"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["warm_build_rel"][f"{side}_rss"].append(r["rss_mib"])
                with tempfile.TemporaryDirectory(dir=ab_root) as td:
                    tdp = Path(td)
                    proj = copy_user_proj(tdp / "ws", src_repo)
                    xdg = make_isolated_xdg(tdp)
                    env = {**tool_env, "XDG_CACHE_HOME": str(xdg)}
                    r = run_time_l([kova_bin_path, "test"], cwd=proj, env=env)
                    s1_metrics["cold_test"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["cold_test"][f"{side}_rss"].append(r["rss_mib"])
                    r = run_time_l([kova_bin_path, "test"], cwd=proj, env=env)
                    s1_metrics["warm_test"][f"{side}_ms"].append(r["wall_ms"])
                    s1_metrics["warm_test"][f"{side}_rss"].append(r["rss_mib"])

        suite1 = {}
        for k, d in s1_metrics.items():
            suite1[k] = {
                "wall_ms": {
                    "A": summarize(d["A_ms"]),
                    "B": summarize(d["B_ms"]),
                    "delta_pct": pct_delta(statistics.median(d["B_ms"]), statistics.median(d["A_ms"])),
                },
                "rss_mib": {
                    "A": summarize(d["A_rss"]),
                    "B": summarize(d["B_rss"]),
                    "delta_pct": pct_delta(statistics.median(d["B_rss"]), statistics.median(d["A_rss"])),
                },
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
        for side, src_repo, kp_bin in [("A", repo_a, kprove_a_bin), ("B", repo_b, kprove_b_bin)]:
            sd = s2_dir / side
            proj = copy_user_proj(sd / "ws", src_repo)
            xdg = make_isolated_xdg(sd)
            kcache = sd / "kprove_cache"
            kcache.mkdir(parents=True, exist_ok=True)
            env = {**tool_env, "XDG_CACHE_HOME": str(xdg), "KPROVE_CACHE_DIR": str(kcache)}
            run_time_l([kova_bin_path, "build", "--release"], cwd=proj, env=env)
            run_time_l([kova_bin_path, "test"], cwd=proj, env=env)
            run_time_l([str(kp_bin), "--package", "--summary", "--stats", str(proj / "core")], env=env)
            s2_ws[side] = {"proj": proj, "xdg": xdg, "kcache": kcache, "kp": kp_bin}

        orig_send = (s2_ws["A"]["proj"] / "core/src/send_guard.kova").read_text()
        leaf_res: dict[str, dict[str, Any]] = {
            "A": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
            "B": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
        }
        anchor_leaf = "    let half: u64 = UNITS_PER_CENT / 2"
        assert anchor_leaf in orig_send, "anchor_leaf not found in send_guard.kova"
        for rep in range(7):
            mut_expr = f"    let _pad_{rep}: u64 = {rep + 1}\n    let half: u64 = (UNITS_PER_CENT / 2) + _pad_{rep} - _pad_{rep}"
            new_send = orig_send.replace(anchor_leaf, mut_expr, 1)
            for side in ["A", "B"]:
                ws = s2_ws[side]
                env = {**tool_env, "XDG_CACHE_HOME": str(ws["xdg"]), "KPROVE_CACHE_DIR": str(ws["kcache"])}
                sg = ws["proj"] / "core/src/send_guard.kova"
                sg.write_text(new_send)
                t0 = time.perf_counter()
                run_time_l([kova_bin_path, "build", "--release"], cwd=ws["proj"], env=env)
                run_time_l([kova_bin_path, "test"], cwd=ws["proj"] / "core", env=env)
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
        for side in ["A", "B"]:
            (s2_ws[side]["proj"] / "core/src/send_guard.kova").write_text(orig_send)

        orig_lc = (s2_ws["A"]["proj"] / "core/src/lifecycle.kova").read_text()
        dep_anchor = "//@ ensures result.should_exit == should_exit"
        assert dep_anchor in orig_lc, "dep_anchor not found in lifecycle.kova"
        dep_res: dict[str, dict[str, Any]] = {
            "A": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "selected": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
            "B": {"prove_ms": [], "e2e_ms": [], "rss": [], "vcs_tot": [], "vcs_recomp": [], "hit_rate": [], "selected": [], "fn_hits": [], "fn_misses": [], "solver_runs": []},
        }
        for rep in range(7):
            new_lc = orig_lc.replace(
                dep_anchor,
                f"//@ ensures result.should_exit == should_exit && ({rep + 1} > 0)",
                1,
            )
            for side in ["A", "B"]:
                ws = s2_ws[side]
                env = {**tool_env, "XDG_CACHE_HOME": str(ws["xdg"]), "KPROVE_CACHE_DIR": str(ws["kcache"])}
                lc = ws["proj"] / "core/src/lifecycle.kova"
                lc.write_text(new_lc)
                t0 = time.perf_counter()
                run_time_l([kova_bin_path, "build", "--release"], cwd=ws["proj"], env=env)
                run_time_l([kova_bin_path, "test"], cwd=ws["proj"] / "core", env=env)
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
        s3_root = ab_root / "suite3"
        s3_root.mkdir(parents=True, exist_ok=True)
        seed_repo = s3_root / "seed.git"
        subprocess.run(["git", "clone", "--bare", str(repo_root), str(seed_repo)], check=True, capture_output=True)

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
                    ["git", "--git-dir", str(seed_repo), "worktree", "add", "--detach", str(wt), snaps["rev_a_full"]],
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
            env = {**tool_env, "XDG_CACHE_HOME": str(caches["xdg"]), "KPROVE_CACHE_DIR": str(caches["kcache"])}
            r = run_time_l([str(kp_bin), "--package", "--summary", "--stats", str(wt / "aq_pilot/core")], env=env)
            st = parse_kprove_stats(r["stdout"])
            assert st.get("smt_proved") == 45 and st.get("refuted") == 0, f"wt {wi} unexpected verdict: {r['stdout'][-400:]}"
            return {"wall_ms": r["wall_ms"], **st}

        s3_cold: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}
        s3_warm: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}
        s3_div: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}

        for rep in range(3):
            for side, kp_bin in [("A", kprove_a_bin), ("B", kprove_b_bin)]:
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

        div_targets = [
            ("core/src/send_guard.kova", "    let half: u64 = UNITS_PER_CENT / 2", "    let _w{wi}_{rep}: u64 = {v}\n    let half: u64 = (UNITS_PER_CENT / 2) + _w{wi}_{rep} - _w{wi}_{rep}"),
            ("core/src/report_gate.kova", "    if state != StepAttemptState.Running || superseded || queued {", "    let _w{wi}_{rep}: u32 = {v}\n    if state != StepAttemptState.Running || superseded || queued || (_w{wi}_{rep} == 0) {{"),
            ("core/src/run_limits.kova", "    if b < 32 || b == 127 {", "    let _w{wi}_{rep}: u32 = {v}\n    if b < 32 || b == 127 || (_w{wi}_{rep} == 0) {{"),
            ("core/src/lifecycle.kova", "    return sm.active_executions > 0 || sm.queued_tasks > 0 || sm.running_commands > 0", "    let _w{wi}_{rep}: u32 = {v}\n    return sm.active_executions > 0 || sm.queued_tasks > 0 || sm.running_commands > 0 || (_w{wi}_{rep} == 0)"),
            ("core/src/authority.kova", "    if archived {", "    let _w{wi}_{rep}: u32 = {v}\n    if archived || (_w{wi}_{rep} == 0) {{"),
        ]
        for rel, anch, _ in div_targets:
            txt = (wt_dirs["A"][0] / "aq_pilot" / rel).read_text()
            assert anch in txt, f"anchor not found in {rel}: {anch}"

        orig_core_texts = {
            rel: (wt_dirs["A"][0] / "aq_pilot" / rel).read_text() for rel, _, _ in div_targets
        }

        for rep in range(3):
            for side, kp_bin in [("A", kprove_a_bin), ("B", kprove_b_bin)]:
                edited_rels: list[str] = []
                for wi in range(N_WT):
                    rel, anch, tmpl = div_targets[wi % len(div_targets)]
                    v = rep * 100 + wi + 1
                    mut = tmpl.format(wi=wi, rep=rep, v=v)
                    (wt_dirs[side][wi] / "aq_pilot" / rel).write_text(orig_core_texts[rel].replace(anch, mut, 1))
                    edited_rels.append(rel)

                def task_div(wi: int, wt: Path, kp: Path, caches: dict[str, Path]) -> dict[str, Any]:
                    env = {**tool_env, "XDG_CACHE_HOME": str(caches["xdg"]), "KPROVE_CACHE_DIR": str(caches["kcache"])}
                    t0 = time.perf_counter()
                    run_time_l([kova_bin_path, "test"], cwd=wt / "aq_pilot/core", env=env)
                    eff_file = wt / "aq_pilot" / edited_rels[wi]
                    pr = run_time_l(
                        [str(kp), "--package", f"--affected={eff_file}", "--summary", "--stats", str(wt / "aq_pilot/core")],
                        env=env,
                    )
                    run_time_l([kova_bin_path, "build", "--release"], cwd=wt / "aq_pilot", env=env)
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

        s3_disk: dict[str, dict[str, Any]] = {}
        for side in ["A", "B"]:
            wt_kib = sum(du_kib(wt) for wt in wt_dirs[side])
            rel_out_kib = sum(du_kib(wt / "aq_pilot/kova-out") for wt in wt_dirs[side])
            xdg_kib = du_kib(wt_caches[side]["xdg"])
            kprove_cache_kib = du_kib(wt_caches[side]["kcache"])
            s3_disk[side] = {
                "worktrees_total_kib": wt_kib,
                "local_release_outputs_kib": rel_out_kib,
                "shared_kova_cache_kib": xdg_kib,
                "shared_kprove_cache_kib": kprove_cache_kib,
                "grand_total_mib": round((wt_kib + xdg_kib + kprove_cache_kib) / 1024.0, 2),
            }

        stale_check: dict[str, bool] = {}
        bad_send = orig_core_texts["core/src/send_guard.kova"].replace(
            "        return spend.units / UNITS_PER_CENT", "        return 0", 1
        )
        for side, kp_bin in [("A", kprove_a_bin), ("B", kprove_b_bin)]:
            wt = wt_dirs[side][7]
            sg = wt / "aq_pilot/core/src/send_guard.kova"
            sg.write_text(bad_send)
            env = {**tool_env, "XDG_CACHE_HOME": str(wt_caches[side]["xdg"]), "KPROVE_CACHE_DIR": str(wt_caches[side]["kcache"])}
            r = run_time_l(
                [str(kp_bin), "--package", f"--affected={sg}", str(wt / "aq_pilot/core")],
                env=env,
                check=False,
            )
            stale_check[side] = (r["rc"] == 1 and "REFUTED" in r["stdout"])
            assert stale_check[side], f"STALE REUSE ON {side}: rc={r['rc']}\n{r['stdout'][-500:]}"

        def agg_waves(waves: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "worker_count": N_WT,
                "workers": [f"wt_{wi}" for wi in range(N_WT)],
                "worker_latencies_per_wave": [w["worker_latencies"] for w in waves],
                "total_wall_ms": summarize([w["total_wall_ms"] for w in waves]),
                "worker_p50_ms": summarize([w["worker_p50_ms"] for w in waves]),
                "worker_p95_ms": summarize([w["worker_p95_ms"] for w in waves]),
                "worker_max_ms": summarize([max(w["worker_latencies"]) for w in waves]),
                "peak_concurrent_rss_mib": summarize([w["peak_concurrent_rss_mib"] for w in waves]),
                "peak_concurrent_cpu_pct": summarize([w["peak_concurrent_cpu_pct"] for w in waves]),
                "solver_runs_median": int(statistics.median([w["solver_runs_total"] for w in waves])),
                "inflight_waits_median": int(statistics.median([w["inflight_waits_total"] for w in waves])),
            }

        suite3 = {
            "n_worktrees": N_WT,
            "worker_count": N_WT,
            "workers": [f"wt_{wi}" for wi in range(N_WT)],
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
        for side, src_repo, kp_bin in [("A", repo_a, kprove_a_bin), ("B", repo_b, kprove_b_bin)]:
            sd = s4_root / side
            proj = copy_user_proj(sd / "ws", src_repo)
            xdg = make_isolated_xdg(sd)
            env = {**tool_env, "XDG_CACHE_HOME": str(xdg)}
            run_time_l([kova_bin_path, "build", "--release"], cwd=proj, env=env)
            aq_bin = proj / "kova-out/release/aq_pilot"
            aq_info = inspect_macho_binary(aq_bin)

            # Copy stage4_bench from the immutable snapshot B so both A & B prove identical inputs
            sb_dir = sd / "stage4_bench"
            shutil.copytree(repo_b / "bench/stage4_bench", sb_dir, ignore=shutil.ignore_patterns("kova-out"))
            cert_path = sd / "stage4.kproof"
            run_time_l([str(kp_bin), "--package", "--no-cache", f"--emit-proof-cert={cert_path}", str(sb_dir)], env=env)
            cert_info = inspect_proof_cert(cert_path, sb_dir)
            r_build = run_time_l(
                [kova_proved_path, "build", "--release"],
                cwd=sb_dir,
                env={**env, "KOVA_PROVED_CERT": str(cert_path), "KOVA_PROVED_LOG": "1"},
            )
            assert "kova-proved: verified cert" in r_build["stderr"], f"cert not verified on {side}: {r_build['stderr']}"
            sb_bin = sb_dir / "kova-out/release/stage4_bench"
            sb_info = inspect_macho_binary(sb_bin)
            s4_bins[side] = {
                "aq_bin": aq_bin,
                "aq_info": aq_info,
                "sb_bin": sb_bin,
                "sb_info": sb_info,
                "cert_info": cert_info,
            }

        cert_parity = compare_proof_certs(s4_bins["A"]["cert_info"], s4_bins["B"]["cert_info"])
        if not cert_parity["semantic_exact_match"]:
            raise RuntimeError(
                f"Proof certificate content digest mismatch: "
                f"A={cert_parity['normalized_sha256']['A']} vs B={cert_parity['normalized_sha256']['B']}"
            )
        aq_bin_parity = compare_macho_binaries(s4_bins["A"]["aq_info"], s4_bins["B"]["aq_info"])
        sb_bin_parity = compare_macho_binaries(s4_bins["A"]["sb_info"], s4_bins["B"]["sb_info"])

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

        # Interleaved 1-warmup + 7-timed runtime workloads with per-run SHA-256 verification on EVERY run
        rt_runs: dict[str, dict[str, Any]] = {}
        for mode in ["dot-simd", "sum-simd", "tightloop"]:
            rt_runs[mode] = run_verified_ab_benchmark(
                mode_name=mode,
                run_fn_a=lambda m=mode: run_time_l([str(s4_bins["A"]["sb_bin"]), m]),
                run_fn_b=lambda m=mode: run_time_l([str(s4_bins["B"]["sb_bin"]), m]),
                warmup_reps=1,
                timed_reps=7,
            )
            print(
                f"  runtime {mode:10s}: A={rt_runs[mode]['wall_ms']['A']['p50']:6.2f}ms | "
                f"B={rt_runs[mode]['wall_ms']['B']['p50']:6.2f}ms ({rt_runs[mode]['wall_ms']['delta_pct']:+.2f}%) | "
                f"verified={rt_runs[mode]['total_runs_verified']} runs sha256={rt_runs[mode]['reference_stdout_sha256'][:16]}",
                flush=True,
            )

        suite4 = {
            "aq_pilot_bin_kib": aq_bin_parity["bin_kib"],
            "aq_pilot_text_kib": aq_bin_parity["text_kib"],
            "aq_pilot_binary_parity": aq_bin_parity,
            "stage4_bench_bin_kib": sb_bin_parity["bin_kib"],
            "stage4_bench_text_kib": sb_bin_parity["text_kib"],
            "stage4_bench_binary_parity": sb_bin_parity,
            "cert_parity": cert_parity,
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
                "expected_reps": dict(FULL_EXPECTED_REPS),
                "kova_version": kova_ver,
                "kova_bin_path": kova_bin_path,
                "kova_bin_sha256": kova_bin_sha256,
                "kova_proved_bin_path": kova_proved_path,
                "kova_proved_bin_sha256": kova_proved_sha256,
                "z3_version": z3_ver,
                "z3_bin_path": z3_bin_path,
                "z3_bin_sha256": z3_bin_sha256,
                "cvc5_version": cvc5_ver,
                "cvc5_bin_path": cvc5_bin_path,
                "cvc5_bin_sha256": cvc5_bin_sha256,
                "input_digests": input_digests,
            },
            "suite0_kprove_toolchain": suite0,
            "suite1_regular_builds_tests": suite1,
            "suite2_incremental_verify": suite2,
            "suite3_parallel_8_worktrees": suite3,
            "suite4_user_binary_and_runtime": suite4,
        }
        require_stable_toolchain(tool_ids, tool_env)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"=== COMPLETE: wrote {args.out} ===", flush=True)
        return 0
    finally:
        shutil.rmtree(ab_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
