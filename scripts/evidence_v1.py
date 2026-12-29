#!/usr/bin/env python3
"""Canonical kova-evidence-v1 schema builder, source hasher, and fail-closed validator.

Pure Python 3 standard library implementation (zero external dependencies).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


SCHEMA_VERSION = "kova-evidence-v1"

ALLOWED_MODES = frozenset({"fast", "pr", "deep", "assurance", "exploratory"})
ALLOWED_CHECK_STATUSES = frozenset(
    {
        "pass",
        "fail",
        "skipped",
        "unsupported",
        "not_applicable",
        "infrastructure_error",
    }
)
ALLOWED_OVERALL_STATUSES = frozenset({"pass", "fail", "incomplete"})

HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

_PRUNED_SOURCE_DIRS = frozenset(
    {
        ".git",
        ".kova-cache",
        "__pycache__",
        "build",
        "kova-out",
        "node_modules",
        "target",
    }
)
_SOURCE_FILENAMES = frozenset({"kova.toml", "c.h"})
_SOURCE_SUFFIXES = frozenset({".kova", ".c", ".m"})
_DEP_PATH_RE = re.compile(r'path\s*=\s*"([^"]+)"')


@dataclass(frozen=True)
class ValidationResult:
    """Result of validating a kova-evidence-v1 document.

    Supports boolean truthiness (`if validate_evidence(doc):`),
    attribute access (`res.ok`, `res.errors`), and tuple unpacking
    (`ok, errors = validate_evidence(doc)`).
    """

    ok: bool
    errors: list[str]

    def __bool__(self) -> bool:
        return self.ok

    def __iter__(self):
        yield self.ok
        yield self.errors


def _is_strict_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and len(value.strip()) > 0


def _is_hex40(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX40_RE.match(value))


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON numeric constant is forbidden: {token!r}")


def loads_strict_json(raw: str) -> Any:
    return json.loads(raw, parse_constant=_reject_json_constant)


def load_strict_json_file(path: Path) -> Any:
    return loads_strict_json(path.read_text(encoding="utf-8"))


def compute_file_sha256(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _parse_local_dep_paths(manifest_path: Path) -> list[Path]:
    deps: list[Path] = []
    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except OSError:
        return deps

    if tomllib is not None:
        try:
            data = tomllib.loads(raw)
        except ValueError:
            data = {}
        dep_table = data.get("deps")
        if isinstance(dep_table, dict):
            for spec in dep_table.values():
                if isinstance(spec, dict) and isinstance(spec.get("path"), str):
                    dep_dir = (manifest_path.parent / spec["path"]).resolve()
                    if dep_dir.is_dir():
                        deps.append(dep_dir)
            return sorted(set(deps))

    in_deps = False
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_deps = stripped == "[deps]"
            continue
        if in_deps:
            m = _DEP_PATH_RE.search(stripped)
            if m:
                dep_dir = (manifest_path.parent / m.group(1)).resolve()
                if dep_dir.is_dir():
                    deps.append(dep_dir)
    return sorted(set(deps))


def _collect_package_source_files(root_dir: Path) -> list[tuple[str, Path]]:
    """Collect effective source files across a package and its local path deps."""
    visited_pkgs: set[Path] = set()
    queue: list[tuple[str, Path]] = [("root", root_dir.resolve())]
    entries: list[tuple[str, Path]] = []

    while queue:
        prefix, pkg_dir = queue.pop(0)
        if pkg_dir in visited_pkgs or not pkg_dir.is_dir():
            continue
        visited_pkgs.add(pkg_dir)

        for cur_root, dirnames, filenames in os.walk(pkg_dir):
            dirnames[:] = sorted(
                d for d in dirnames if d not in _PRUNED_SOURCE_DIRS and not d.startswith(".")
            )
            cur_path = Path(cur_root)
            for fname in sorted(filenames):
                fpath = cur_path / fname
                if fname in _SOURCE_FILENAMES or fpath.suffix in _SOURCE_SUFFIXES:
                    rel = fpath.relative_to(pkg_dir).as_posix()
                    entries.append((f"{prefix}:{rel}", fpath))

        manifest = pkg_dir / "kova.toml"
        if manifest.is_file():
            for dep_dir in _parse_local_dep_paths(manifest):
                if dep_dir not in visited_pkgs:
                    rel_dep = Path(os.path.relpath(dep_dir, root_dir.resolve())).as_posix()
                    dep_label = f"dep:{rel_dep}"
                    queue.append((dep_label, dep_dir))

    entries.sort(key=lambda item: (item[0], str(item[1])))
    return entries


def compute_source_digest(
    pkg_dir: Path | str, extra_files: list[Path | str] | None = None
) -> str:
    """Compute SHA-256 over effective package sources (kova.toml, *.kova, c.h, *.c, *.m)."""
    root = Path(pkg_dir).resolve()
    entries = _collect_package_source_files(root)

    seen_real: set[Path] = {p.resolve() for _, p in entries}
    if extra_files:
        resolved_extras: list[Path] = []
        for raw in extra_files:
            p = Path(raw).resolve()
            if p.is_file() and p not in seen_real:
                seen_real.add(p)
                resolved_extras.append(p)
        resolved_extras.sort(key=lambda p: Path(os.path.relpath(p, root)).as_posix())
        for p in resolved_extras:
            rel_extra = Path(os.path.relpath(p, root)).as_posix()
            entries.append((f"extra:{rel_extra}", p))

    h = hashlib.sha256()
    h.update(b"kova-source-digest-v1\0")
    for label, fpath in entries:
        data = fpath.read_bytes()
        label_b = label.encode("utf-8")
        h.update(f"{len(label_b)}:".encode("ascii"))
        h.update(label_b)
        h.update(f"\0{len(data)}\0".encode("ascii"))
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


def detect_target() -> str:
    sys_raw = platform.system().lower()
    mach_raw = platform.machine().lower()
    os_name = {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(
        sys_raw, sys_raw or "unknown"
    )
    arch_name = {
        "arm64": "arm64",
        "aarch64": "arm64",
        "x86_64": "x86_64",
        "amd64": "x86_64",
    }.get(mach_raw, mach_raw or "unknown")
    return f"{os_name}-{arch_name}"


def collect_git_metadata(
    repo_hint: Path | str, fallback_root: Path | str | None = None
) -> tuple[str, bool]:
    """Return (40-char lowercase git SHA, dirty bool). Returns ('', True) if unavailable."""
    candidates: list[Path] = [Path(repo_hint).resolve()]
    if fallback_root is not None:
        fb = Path(fallback_root).resolve()
        if fb not in candidates:
            candidates.append(fb)

    for cand in candidates:
        work_dir = cand if cand.is_dir() else cand.parent
        try:
            sha_proc = subprocess.run(
                ["git", "-C", str(work_dir), "rev-parse", "HEAD"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
            if sha_proc.returncode != 0:
                continue
            sha = sha_proc.stdout.strip().lower()
            if not _is_hex40(sha):
                continue
            status_proc = subprocess.run(
                ["git", "-C", str(work_dir), "status", "--porcelain"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
            if status_proc.returncode != 0:
                return sha, True
            dirty = len(status_proc.stdout.strip()) > 0
            return sha, dirty
        except (OSError, subprocess.SubprocessError):
            continue
    return "", True


def probe_tool_version(tool_name: str, tool_path: Path, digest: str) -> str:
    """Return non-empty version string for a tool binary without failing on unsupported flags."""
    if tool_name == "kprove":
        return f"kprove-sha256:{digest[:12]}"
    try:
        proc = subprocess.run(
            [str(tool_path), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                if line:
                    return line
    except (OSError, subprocess.SubprocessError):
        pass
    return f"{tool_name}-sha256:{digest[:12]}"


def collect_tool_metadata(
    tool_paths: dict[str, Path | str | None],
) -> tuple[dict[str, str], dict[str, str]]:
    """Return (tool_versions, tool_digests) for all present tool binaries."""
    versions: dict[str, str] = {}
    digests: dict[str, str] = {}
    for name, raw_path in tool_paths.items():
        if not raw_path:
            continue
        p = Path(raw_path)
        if not p.is_file():
            continue
        real_p = p.resolve()
        if not real_p.is_file():
            continue
        digest = compute_file_sha256(real_p)
        digests[name] = digest
        versions[name] = probe_tool_version(name, p, digest)
    return versions, digests


def compute_summary(raw_samples: list[int | float]) -> dict[str, float | int]:
    """Compute canonical summary statistics from numeric raw_samples."""
    if not isinstance(raw_samples, list) or not raw_samples:
        raise ValueError("raw_samples must be a non-empty list of finite numbers")
    for idx, sample in enumerate(raw_samples):
        if not _is_strict_number(sample):
            raise ValueError(f"raw_samples[{idx}] must be a finite number (never bool)")
    return {
        "count": len(raw_samples),
        "min": min(raw_samples),
        "median": statistics.median(raw_samples),
        "max": max(raw_samples),
    }


def make_check_record(
    *,
    check_id: str,
    status: str,
    duration_ms: float | int,
    expected_cases: int,
    actual_cases: int,
    oracle: str,
    binary_sha256: str | None = None,
    artifact_sha256: str | None = None,
    requires_binary: bool = False,
    requires_artifact: bool = False,
    diagnostics: list[str] | None = None,
    raw_samples: list[int | float] | None = None,
    summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "id": check_id,
        "status": status,
        "duration_ms": round(float(duration_ms), 3)
        if _is_strict_number(duration_ms)
        else duration_ms,
        "expected_cases": expected_cases,
        "actual_cases": actual_cases,
        "oracle": oracle,
        "requires_binary": requires_binary,
        "requires_artifact": requires_artifact,
        "binary_sha256": binary_sha256,
        "artifact_sha256": artifact_sha256,
        "diagnostics": list(diagnostics) if diagnostics is not None else [],
    }
    if raw_samples is not None:
        rec["raw_samples"] = list(raw_samples)
        if summary is None:
            rec["summary"] = compute_summary(raw_samples)
    if summary is not None:
        rec["summary"] = dict(summary)
    return rec


def infer_overall_status(
    mode: str, required_checks: list[str], checks: list[dict[str, Any]]
) -> str:
    """Compute fail-closed overall_status from mode, required_checks, and check records."""
    by_id: dict[str, dict[str, Any]] = {}
    has_dup = False
    for chk in checks:
        cid = chk.get("id")
        if isinstance(cid, str):
            if cid in by_id:
                has_dup = True
            by_id[cid] = chk

    all_required_present = bool(required_checks) and all(
        rid in by_id for rid in required_checks
    )
    all_checks_pass = bool(checks) and all(chk.get("status") == "pass" for chk in checks)
    all_required_pass = all_required_present and all(
        by_id[rid].get("status") == "pass" for rid in required_checks
    )
    all_counts_ok = all(
        _is_strict_int(chk.get("expected_cases"))
        and _is_strict_int(chk.get("actual_cases"))
        and chk["expected_cases"] > 0
        and chk["actual_cases"] >= chk["expected_cases"]
        for chk in checks
        if chk.get("status") == "pass"
    )
    all_digests_ok = all(
        (not chk.get("requires_binary", False) or _is_hex64(chk.get("binary_sha256")))
        and (
            not chk.get("requires_artifact", False)
            or _is_hex64(chk.get("artifact_sha256"))
        )
        for chk in checks
    )

    clean_pass = (
        not has_dup
        and all_required_pass
        and all_checks_pass
        and all_counts_ok
        and all_digests_ok
    )

    if mode == "exploratory":
        if any(
            chk.get("status") in ("fail", "infrastructure_error") for chk in checks
        ):
            return "fail"
        return "incomplete"

    return "pass" if clean_pass else "fail"


def build_evidence(
    *,
    mode: str,
    git_sha: str,
    dirty: bool,
    source_digest: str,
    target: str,
    tool_versions: dict[str, str],
    tool_digests: dict[str, str],
    required_checks: list[str],
    checks: list[dict[str, Any]],
    overall_status: str | None = None,
) -> dict[str, Any]:
    computed_overall = (
        overall_status
        if overall_status is not None
        else infer_overall_status(mode, required_checks, checks)
    )
    return {
        "schema": SCHEMA_VERSION,
        "mode": mode,
        "git_sha": git_sha,
        "dirty": dirty,
        "source_digest": source_digest,
        "target": target,
        "tool_versions": dict(tool_versions),
        "tool_digests": dict(tool_digests),
        "required_checks": list(required_checks),
        "checks": list(checks),
        "overall_status": computed_overall,
    }


def _validate_core(
    doc: Any,
    *,
    expected_sha: str | None,
    allow_dirty: bool,
    require_pass: bool,
) -> ValidationResult:
    errors: list[str] = []

    if not isinstance(doc, dict):
        return ValidationResult(False, ["evidence document must be a JSON object"])

    # 1. schema
    if doc.get("schema") != SCHEMA_VERSION:
        errors.append(
            f"invalid schema: expected {SCHEMA_VERSION!r}, got {doc.get('schema')!r}"
        )

    # 2. mode
    mode = doc.get("mode")
    if not isinstance(mode, str) or mode not in ALLOWED_MODES:
        errors.append(
            f"invalid mode: {mode!r} (allowed: {sorted(ALLOWED_MODES)})"
        )

    # 3. git_sha & expected_sha
    git_sha = doc.get("git_sha")
    if not _is_hex40(git_sha):
        errors.append(
            f"git_sha must be a 40-char lowercase hex SHA, got {git_sha!r}"
        )
    if expected_sha is not None:
        if not _is_hex40(expected_sha):
            errors.append(
                f"expected_sha must be a 40-char lowercase hex SHA, got {expected_sha!r}"
            )
        elif _is_hex40(git_sha) and git_sha != expected_sha:
            errors.append(
                f"git_sha mismatch: document has {git_sha!r}, expected {expected_sha!r}"
            )

    # 4. dirty
    dirty = doc.get("dirty")
    if not _is_strict_bool(dirty):
        errors.append(f"dirty must be a boolean, got {type(dirty).__name__}")
    elif dirty and not allow_dirty:
        errors.append(
            "dirty working tree (dirty=true) is rejected unless allow_dirty=True"
        )

    # 5. source_digest
    source_digest = doc.get("source_digest")
    if not _is_hex64(source_digest):
        errors.append(
            f"source_digest must be a 64-char lowercase hex SHA-256, got {source_digest!r}"
        )

    # 6. target
    target = doc.get("target")
    if not _is_non_empty_str(target):
        errors.append(f"target must be a non-empty string, got {target!r}")

    # 7. tool_versions & tool_digests
    tool_versions = doc.get("tool_versions")
    if not isinstance(tool_versions, dict) or not tool_versions:
        errors.append("tool_versions must be a non-empty object")
    else:
        if "kova" not in tool_versions:
            errors.append("tool_versions must include 'kova'")
        for k, v in tool_versions.items():
            if not _is_non_empty_str(k) or not _is_non_empty_str(v):
                errors.append(
                    f"tool_versions[{k!r}] must map a non-empty tool name to a non-empty version string"
                )

    tool_digests = doc.get("tool_digests")
    if not isinstance(tool_digests, dict) or not tool_digests:
        errors.append("tool_digests must be a non-empty object")
    else:
        if "kova" not in tool_digests:
            errors.append("tool_digests must include 'kova'")
        for k, v in tool_digests.items():
            if not _is_non_empty_str(k) or not _is_hex64(v):
                errors.append(
                    f"tool_digests[{k!r}] must be a 64-char lowercase hex SHA-256, got {v!r}"
                )
        if isinstance(tool_versions, dict):
            for k in tool_versions:
                if k not in tool_digests:
                    errors.append(
                        f"tool_digests missing binary digest for tool {k!r}"
                    )

    # 8. required_checks
    required_checks = doc.get("required_checks")
    req_list: list[str] = []
    if not isinstance(required_checks, list) or not required_checks:
        errors.append("required_checks must be a non-empty list of check IDs")
    else:
        seen_req: set[str] = set()
        for idx, rid in enumerate(required_checks):
            if not _is_non_empty_str(rid):
                errors.append(
                    f"required_checks[{idx}] must be a non-empty string, got {rid!r}"
                )
                continue
            if rid in seen_req:
                errors.append(f"duplicate required check ID in required_checks: {rid!r}")
                continue
            seen_req.add(rid)
            req_list.append(rid)

    # 9. checks
    checks = doc.get("checks")
    checks_by_id: dict[str, dict[str, Any]] = {}
    duplicate_check_ids: set[str] = set()
    non_pass_checks: list[tuple[str, str]] = []

    if not isinstance(checks, list):
        errors.append("checks must be a list of check records")
    else:
        for idx, chk in enumerate(checks):
            prefix = f"checks[{idx}]"
            if not isinstance(chk, dict):
                errors.append(f"{prefix} must be an object")
                continue

            cid = chk.get("id")
            if not _is_non_empty_str(cid):
                errors.append(f"{prefix}.id must be a non-empty string, got {cid!r}")
                label = prefix
            else:
                label = f"check {cid!r}"
                if cid in checks_by_id:
                    duplicate_check_ids.add(cid)
                    errors.append(f"duplicate check ID in checks: {cid!r}")
                else:
                    checks_by_id[cid] = chk

            status = chk.get("status")
            if not isinstance(status, str) or status not in ALLOWED_CHECK_STATUSES:
                errors.append(
                    f"{label}.status invalid: {status!r} "
                    f"(allowed: {sorted(ALLOWED_CHECK_STATUSES)})"
                )
            elif status != "pass":
                non_pass_checks.append((cid if isinstance(cid, str) else prefix, status))

            dur = chk.get("duration_ms")
            if not _is_strict_number(dur) or float(dur) < 0.0:
                errors.append(
                    f"{label}.duration_ms must be a finite non-negative number (not bool), got {dur!r}"
                )

            exp_cases = chk.get("expected_cases")
            if not _is_strict_int(exp_cases) or exp_cases < 0:
                errors.append(
                    f"{label}.expected_cases must be a non-negative int (not bool), got {exp_cases!r}"
                )

            act_cases = chk.get("actual_cases")
            if not _is_strict_int(act_cases) or act_cases < 0:
                errors.append(
                    f"{label}.actual_cases must be a non-negative int (not bool), got {act_cases!r}"
                )

            if status == "pass" and _is_strict_int(exp_cases) and _is_strict_int(act_cases):
                if exp_cases == 0:
                    errors.append(
                        f"{label} claims status 'pass' with expected_cases == 0"
                    )
                if act_cases < exp_cases:
                    errors.append(
                        f"{label} claims status 'pass' with actual_cases ({act_cases}) < expected_cases ({exp_cases})"
                    )

            oracle = chk.get("oracle")
            if not _is_non_empty_str(oracle):
                errors.append(f"{label}.oracle must be a non-empty string, got {oracle!r}")

            req_bin = chk.get("requires_binary", False)
            if not _is_strict_bool(req_bin):
                errors.append(f"{label}.requires_binary must be a boolean, got {req_bin!r}")
                req_bin = False

            req_art = chk.get("requires_artifact", False)
            if not _is_strict_bool(req_art):
                errors.append(f"{label}.requires_artifact must be a boolean, got {req_art!r}")
                req_art = False

            if "binary_sha256" not in chk:
                errors.append(f"{label} missing required key 'binary_sha256'")
            else:
                bsha = chk["binary_sha256"]
                if bsha is None:
                    if req_bin and (require_pass or status == "pass"):
                        errors.append(
                            f"{label}.binary_sha256 is required (requires_binary=true) but got null"
                        )
                elif not _is_hex64(bsha):
                    errors.append(
                        f"{label}.binary_sha256 must be a 64-char lowercase hex SHA-256 or null, got {bsha!r}"
                    )

            if "artifact_sha256" not in chk:
                errors.append(f"{label} missing required key 'artifact_sha256'")
            else:
                asha = chk["artifact_sha256"]
                if asha is None:
                    if req_art and (require_pass or status == "pass"):
                        errors.append(
                            f"{label}.artifact_sha256 is required (requires_artifact=true) but got null"
                        )
                elif not _is_hex64(asha):
                    errors.append(
                        f"{label}.artifact_sha256 must be a 64-char lowercase hex SHA-256 or null, got {asha!r}"
                    )

            diags = chk.get("diagnostics")
            if not isinstance(diags, list) or any(not isinstance(d, str) for d in diags):
                errors.append(f"{label}.diagnostics must be a list of strings")

            # Optional raw_samples + summary verification
            has_samples = "raw_samples" in chk and chk["raw_samples"] is not None
            has_summary = "summary" in chk and chk["summary"] is not None
            valid_samples: list[float | int] | None = None

            if has_samples:
                raw_samples = chk["raw_samples"]
                if not isinstance(raw_samples, list) or not raw_samples:
                    errors.append(
                        f"{label}.raw_samples must be a non-empty list of finite numbers"
                    )
                else:
                    bad_sample = False
                    for s_idx, s_val in enumerate(raw_samples):
                        if not _is_strict_number(s_val):
                            errors.append(
                                f"{label}.raw_samples[{s_idx}] must be a finite number (not bool), got {s_val!r}"
                            )
                            bad_sample = True
                    if not bad_sample:
                        valid_samples = raw_samples

            if has_summary:
                summary = chk["summary"]
                if not isinstance(summary, dict):
                    errors.append(f"{label}.summary must be an object")
                elif valid_samples is None:
                    errors.append(
                        f"{label}.summary requires valid non-empty raw_samples for verification"
                    )
                else:
                    recomputed = {
                        "min": min(valid_samples),
                        "median": statistics.median(valid_samples),
                        "max": max(valid_samples),
                    }
                    for stat_key, exp_val in recomputed.items():
                        if stat_key not in summary:
                            errors.append(f"{label}.summary missing required key {stat_key!r}")
                            continue
                        claimed = summary[stat_key]
                        if not _is_strict_number(claimed):
                            errors.append(
                                f"{label}.summary.{stat_key} must be a finite number (not bool), got {claimed!r}"
                            )
                            continue
                        if not math.isclose(
                            float(claimed), float(exp_val), rel_tol=1e-9, abs_tol=1e-9
                        ):
                            errors.append(
                                f"{label}.summary.{stat_key} mismatch: claimed {claimed!r}, "
                                f"recomputed {exp_val!r} from raw_samples"
                            )
                    if "count" in summary:
                        cnt = summary["count"]
                        if not _is_strict_int(cnt) or cnt != len(valid_samples):
                            errors.append(
                                f"{label}.summary.count mismatch: claimed {cnt!r}, "
                                f"expected {len(valid_samples)}"
                            )
                    if "mean" in summary:
                        claimed_mean = summary["mean"]
                        exp_mean = statistics.fmean(valid_samples)
                        if not _is_strict_number(claimed_mean) or not math.isclose(
                            float(claimed_mean), float(exp_mean), rel_tol=1e-9, abs_tol=1e-9
                        ):
                            errors.append(
                                f"{label}.summary.mean mismatch: claimed {claimed_mean!r}, "
                                f"recomputed {exp_mean!r} from raw_samples"
                            )

    # 10. overall_status & mode & required_checks enforcement
    overall_status = doc.get("overall_status")
    if not isinstance(overall_status, str) or overall_status not in ALLOWED_OVERALL_STATUSES:
        errors.append(
            f"invalid overall_status: {overall_status!r} "
            f"(allowed: {sorted(ALLOWED_OVERALL_STATUSES)})"
        )

    if mode == "exploratory" and overall_status == "pass":
        errors.append(
            "mode 'exploratory' cannot claim overall_status 'pass' (must be 'incomplete')"
        )

    if overall_status == "pass" and non_pass_checks:
        details = ", ".join(f"{cid}={st}" for cid, st in non_pass_checks)
        errors.append(
            f"overall_status cannot be 'pass' when non-pass checks exist: {details}"
        )

    for rid in req_list:
        if rid not in checks_by_id:
            if require_pass or overall_status == "pass":
                errors.append(f"required check missing from checks: {rid!r}")
            continue
        if rid in duplicate_check_ids:
            errors.append(f"required check duplicated in checks: {rid!r}")
        chk_status = checks_by_id[rid].get("status")
        if chk_status != "pass":
            if require_pass or overall_status == "pass":
                errors.append(
                    f"required check {rid!r} has non-pass status {chk_status!r}"
                )

    if require_pass:
        if mode == "exploratory":
            if overall_status != "incomplete":
                errors.append(
                    f"mode 'exploratory' must have overall_status 'incomplete', got {overall_status!r}"
                )
        elif mode in ALLOWED_MODES:
            if overall_status != "pass":
                errors.append(
                    f"overall_status must be 'pass' for mode {mode!r}, got {overall_status!r}"
                )
        if non_pass_checks:
            details = ", ".join(f"{cid}={st}" for cid, st in non_pass_checks)
            errors.append(f"non-pass checks present in evidence: {details}")

    return ValidationResult(len(errors) == 0, errors)


def validate_evidence(
    doc: Any, expected_sha: str | None = None, allow_dirty: bool = False
) -> ValidationResult:
    """Fail-closed validation of a kova-evidence-v1 document."""
    return _validate_core(
        doc,
        expected_sha=expected_sha,
        allow_dirty=allow_dirty,
        require_pass=True,
    )


def validate_structure(
    doc: Any, expected_sha: str | None = None, allow_dirty: bool = True
) -> ValidationResult:
    """Validate kova-evidence-v1 schema structure (allows overall_status='fail' records)."""
    return _validate_core(
        doc,
        expected_sha=expected_sha,
        allow_dirty=allow_dirty,
        require_pass=False,
    )


def _parse_kv_pair(raw: str, flag: str) -> tuple[str, str]:
    if "=" not in raw:
        raise ValueError(f"{flag} expects NAME=VALUE, got {raw!r}")
    key, val = raw.split("=", 1)
    if not key.strip() or not val.strip():
        raise ValueError(f"{flag} expects non-empty NAME=VALUE, got {raw!r}")
    return key.strip(), val.strip()


def _load_checks_arg(raw: str) -> list[dict[str, Any]]:
    if raw.startswith("@"):
        payload = load_strict_json_file(Path(raw[1:]))
    else:
        payload = loads_strict_json(raw)
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list) and all(isinstance(x, dict) for x in payload):
        return payload
    raise ValueError("--check-json must decode to a JSON object or array of objects")


def _cmd_validate(args: argparse.Namespace) -> int:
    path = Path(args.file)
    try:
        doc = load_strict_json_file(path)
    except (OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [f"failed to load {path}: {exc}"]}, indent=2))
        else:
            sys.stderr.write(f"EVIDENCE INVALID ({path}): failed to load JSON: {exc}\n")
        return 1

    res = validate_evidence(
        doc, expected_sha=args.expected_sha, allow_dirty=args.allow_dirty
    )
    if args.json:
        print(json.dumps({"ok": res.ok, "errors": res.errors, "file": str(path)}, indent=2))
    else:
        if res.ok:
            print(
                f"EVIDENCE VALID ({path}): schema={doc['schema']} mode={doc['mode']} "
                f"git_sha={doc['git_sha'][:12]} dirty={doc['dirty']} "
                f"checks={len(doc['checks'])} overall={doc['overall_status']}"
            )
        else:
            sys.stderr.write(f"EVIDENCE INVALID ({path}): {len(res.errors)} error(s)\n")
            for err in res.errors:
                sys.stderr.write(f"  - {err}\n")
    return 0 if res.ok else 1


def _cmd_emit(args: argparse.Namespace) -> int:
    merged_mode: str | None = args.mode
    merged_git_sha: str | None = args.git_sha
    merged_dirty: bool | None = None
    if args.dirty and args.clean:
        sys.stderr.write("ERROR: --dirty and --clean are mutually exclusive\n")
        return 2
    if args.dirty:
        merged_dirty = True
    elif args.clean:
        merged_dirty = False

    merged_source_digest: str | None = args.source_digest
    merged_target: str | None = args.target
    tool_versions: dict[str, str] = {}
    tool_digests: dict[str, str] = {}
    required_checks: list[str] = []
    checks: list[dict[str, Any]] = []

    for merge_path in args.merge or []:
        try:
            src = load_strict_json_file(Path(merge_path))
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"ERROR: failed to read --merge {merge_path}: {exc}\n")
            return 2
        if not isinstance(src, dict):
            sys.stderr.write(f"ERROR: --merge {merge_path} must be a JSON object\n")
            return 2
        if merged_mode is None and isinstance(src.get("mode"), str):
            merged_mode = src["mode"]
        if merged_git_sha is None and isinstance(src.get("git_sha"), str):
            merged_git_sha = src["git_sha"]
        if merged_dirty is None and _is_strict_bool(src.get("dirty")):
            merged_dirty = src["dirty"]
        if merged_source_digest is None and isinstance(src.get("source_digest"), str):
            merged_source_digest = src["source_digest"]
        if merged_target is None and isinstance(src.get("target"), str):
            merged_target = src["target"]
        if isinstance(src.get("tool_versions"), dict):
            tool_versions.update(src["tool_versions"])
        if isinstance(src.get("tool_digests"), dict):
            tool_digests.update(src["tool_digests"])
        if isinstance(src.get("required_checks"), list):
            for rid in src["required_checks"]:
                if isinstance(rid, str) and rid not in required_checks:
                    required_checks.append(rid)
        if isinstance(src.get("checks"), list):
            checks.extend(src["checks"])

    if args.repo and (merged_git_sha is None or merged_dirty is None):
        sha, dirty = collect_git_metadata(Path(args.repo))
        if merged_git_sha is None:
            merged_git_sha = sha
        if merged_dirty is None:
            merged_dirty = dirty

    if args.package and merged_source_digest is None:
        merged_source_digest = compute_source_digest(Path(args.package))

    if merged_target is None:
        merged_target = detect_target()

    tool_paths: dict[str, str] = {}
    for item in args.tool or []:
        try:
            k, v = _parse_kv_pair(item, "--tool")
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        tool_paths[k] = v
    if tool_paths:
        probed_versions, probed_digests = collect_tool_metadata(tool_paths)
        tool_versions.update(probed_versions)
        tool_digests.update(probed_digests)

    for item in args.tool_version or []:
        try:
            k, v = _parse_kv_pair(item, "--tool-version")
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        tool_versions[k] = v

    for item in args.tool_digest or []:
        try:
            k, v = _parse_kv_pair(item, "--tool-digest")
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        tool_digests[k] = v

    for rid in args.required_check or []:
        if rid not in required_checks:
            required_checks.append(rid)
    for csv in args.required_checks or []:
        for tok in csv.split(","):
            tok = tok.strip()
            if tok and tok not in required_checks:
                required_checks.append(tok)

    for raw_chk in args.check_json or []:
        try:
            checks.extend(_load_checks_arg(raw_chk))
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"ERROR: invalid --check-json: {exc}\n")
            return 2

    if merged_mode is None:
        sys.stderr.write("ERROR: emit requires --mode (or a --merge document with mode)\n")
        return 2
    if merged_git_sha is None:
        merged_git_sha = ""
    if merged_dirty is None:
        merged_dirty = True
    if merged_source_digest is None:
        merged_source_digest = ""

    doc = build_evidence(
        mode=merged_mode,
        git_sha=merged_git_sha,
        dirty=merged_dirty,
        source_digest=merged_source_digest,
        target=merged_target,
        tool_versions=tool_versions,
        tool_digests=tool_digests,
        required_checks=required_checks,
        checks=checks,
        overall_status=args.overall_status,
    )

    rendered = json.dumps(doc, indent=2) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    if args.validate:
        res = validate_evidence(
            doc, expected_sha=args.expected_sha, allow_dirty=args.allow_dirty
        )
        if not res.ok:
            sys.stderr.write(f"EVIDENCE INVALID: {len(res.errors)} error(s)\n")
            for err in res.errors:
                sys.stderr.write(f"  - {err}\n")
            return 1
    return 0


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evidence_v1.py",
        description="Build, merge, and fail-closed validate kova-evidence-v1 JSON documents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Fail-closed validate a kova-evidence-v1 file")
    p_val.add_argument("file", help="Path to evidence JSON file")
    p_val.add_argument(
        "--expected-sha",
        dest="expected_sha",
        default=None,
        help="Expected 40-char lowercase git commit SHA",
    )
    p_val.add_argument(
        "--allow-dirty",
        dest="allow_dirty",
        action="store_true",
        help="Allow dirty=true working tree evidence",
    )
    p_val.add_argument(
        "--json",
        action="store_true",
        help="Emit validation result as JSON",
    )
    p_val.set_defaults(func=_cmd_validate)

    p_emit = sub.add_parser(
        "emit", help="Construct or merge a kova-evidence-v1 JSON document"
    )
    p_emit.add_argument("--out", default=None, help="Output file path (default: stdout)")
    p_emit.add_argument(
        "--mode",
        choices=sorted(ALLOWED_MODES),
        default=None,
        help="Evidence execution mode",
    )
    p_emit.add_argument("--repo", default=None, help="Git repository path for git_sha/dirty")
    p_emit.add_argument("--git-sha", dest="git_sha", default=None, help="Explicit 40-hex git SHA")
    p_emit.add_argument("--dirty", action="store_true", help="Explicitly set dirty=true")
    p_emit.add_argument("--clean", action="store_true", help="Explicitly set dirty=false")
    p_emit.add_argument(
        "--package", default=None, help="Package directory to compute source_digest"
    )
    p_emit.add_argument(
        "--source-digest",
        dest="source_digest",
        default=None,
        help="Explicit 64-hex source digest",
    )
    p_emit.add_argument("--target", default=None, help="Target triple (e.g. macos-arm64)")
    p_emit.add_argument(
        "--tool",
        action="append",
        help="Tool binary mapping NAME=PATH to collect version + SHA-256 (repeatable)",
    )
    p_emit.add_argument(
        "--tool-version",
        dest="tool_version",
        action="append",
        help="Explicit tool version NAME=VERSION (repeatable)",
    )
    p_emit.add_argument(
        "--tool-digest",
        dest="tool_digest",
        action="append",
        help="Explicit tool digest NAME=SHA256 (repeatable)",
    )
    p_emit.add_argument(
        "--required-check",
        dest="required_check",
        action="append",
        help="Required check ID (repeatable)",
    )
    p_emit.add_argument(
        "--required-checks",
        dest="required_checks",
        action="append",
        help="Comma-separated required check IDs (repeatable)",
    )
    p_emit.add_argument(
        "--check-json",
        dest="check_json",
        action="append",
        help="Inline JSON check object/list or @path/to/file.json (repeatable)",
    )
    p_emit.add_argument(
        "--merge",
        action="append",
        help="Existing kova-evidence-v1 JSON file to merge (repeatable)",
    )
    p_emit.add_argument(
        "--overall-status",
        dest="overall_status",
        choices=sorted(ALLOWED_OVERALL_STATUSES),
        default=None,
        help="Explicit overall_status (default: inferred fail-closed)",
    )
    p_emit.add_argument(
        "--validate",
        action="store_true",
        help="Run fail-closed validation on emitted document before exiting",
    )
    p_emit.add_argument(
        "--expected-sha",
        dest="expected_sha",
        default=None,
        help="Expected git SHA when --validate is set",
    )
    p_emit.add_argument(
        "--allow-dirty",
        dest="allow_dirty",
        action="store_true",
        help="Allow dirty=true when --validate is set",
    )
    p_emit.set_defaults(func=_cmd_emit)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_cli_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
