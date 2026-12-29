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
import shlex
import statistics
import subprocess
import sys
import tempfile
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
_SOURCE_FILENAMES = frozenset({"kova.toml", "kova.lock", "c.h"})
_NATIVE_TEXT_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".m", ".mm", ".h", ".hh", ".hpp", ".hxx", ".inc", ".inl", ".ipp", ".tcc", ".s", ".S"})
_SOURCE_SUFFIXES = _NATIVE_TEXT_SUFFIXES | frozenset({".kova", ".a", ".o", ".obj", ".lib", ".dylib", ".so", ".tbd", ".bc", ".dll"})
_NATIVE_ENV_NAMES = ("CC", "CXX", "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH", "OBJCPLUS_INCLUDE_PATH", "LIBRARY_PATH", "SDKROOT", "DEVELOPER_DIR", "TOOLCHAINS", "MACOSX_DEPLOYMENT_TARGET", "SOURCE_DATE_EPOCH", "TZ", "TZDIR", "PATH", "CFLAGS", "CXXFLAGS", "LDFLAGS")
_INCLUDE_RE = re.compile(rb'^\s*#\s*(?:include|import)\s*(["<])([^"<>\r\n]+)[">]', re.MULTILINE)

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
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and len(value.strip()) > 0


def _is_hex40(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX40_RE.match(value))


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON numeric constant is forbidden: {token!r}")


def _parse_finite_float(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"non-finite JSON number: {raw!r}")
    return value


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def loads_strict_json(raw: str) -> Any:
    return json.loads(raw, parse_constant=_reject_json_constant, parse_float=_parse_finite_float, object_pairs_hook=_unique_object)


def load_strict_json_file(path: Path) -> Any:
    return loads_strict_json(path.read_text(encoding="utf-8"))


def write_evidence_atomic(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: Path | None = None
    rendered = json.dumps(doc, indent=2, allow_nan=False) + "\n"
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False) as fh:
            tmp = Path(fh.name)
            fh.write(rendered)
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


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
        except ValueError as exc:
            raise ValueError(f"cannot enumerate dependency manifest {manifest_path}: {exc}") from exc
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


def _source_file(path: Path) -> bool:
    return path.name in _SOURCE_FILENAMES or path.suffix in _SOURCE_SUFFIXES or ".so." in path.name


def _native_search_dirs(root: Path) -> tuple[list[Path], list[Path]]:
    """Explicit project/user-supplied native search inputs, not an SDK resolver."""
    include_dirs = [root]
    library_dirs = [root]
    for key in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH", "OBJCPLUS_INCLUDE_PATH"):
        if key in os.environ:
            include_dirs.extend(root / x for x in os.environ[key].split(os.pathsep))
    if "LIBRARY_PATH" in os.environ:
        library_dirs.extend(root / x for x in os.environ["LIBRARY_PATH"].split(os.pathsep))
    # Cover ordinary direct, split and joined driver flags. Response files,
    # implicit compiler search paths and linker internals remain platform scope.
    for key in ("CC", "CXX", "CFLAGS", "CXXFLAGS", "LDFLAGS"):
        words = shlex.split(os.environ.get(key, ""))
        i = 0
        while i < len(words):
            word = words[i]
            for flag, dest in (("-isystem", include_dirs), ("-iquote", include_dirs), ("-I", include_dirs), ("-L", library_dirs)):
                if word == flag and i + 1 < len(words):
                    dest.append(root / words[i + 1]); i += 1
                    break
                if word.startswith(flag) and len(word) > len(flag):
                    dest.append(root / word[len(flag):]); break
            i += 1
    return list(dict.fromkeys(include_dirs)), list(dict.fromkeys(library_dirs))


def _manifest_native_inputs(manifest_path: Path, library_dirs: list[Path]) -> list[Path]:
    if tomllib is None:
        raise ValueError("Python 3.11+ is required for complete manifest input enumeration")
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    c = manifest.get("c", {})
    if not isinstance(c, dict):
        raise ValueError(f"invalid [c] manifest table: {manifest_path}")
    base = manifest_path.parent
    paths: list[Path] = []
    for item in c.get("sources", []):
        if isinstance(item, str):
            paths.append(base / item)
    for key in ("libs", "objc_libs"):
        for item in c.get(key, []):
            if not isinstance(item, str):
                continue
            if "/" in item or Path(item).suffix in _SOURCE_SUFFIXES:
                paths.append(base / item)
            else:
                # Bind existing candidates in local and explicit search paths
                # conservatively; the compiler's implicit SDK resolution is
                # deliberately not claimed by this local content receipt.
                for directory in [base, *library_dirs]:
                    for ext in (".a", ".dylib", ".tbd", ".so", ".lib"):
                        candidate = directory / ("lib" + item + ext)
                        if candidate.is_file():
                            paths.append(candidate)
    return paths


def _collect_package_source_files(root_dir: Path) -> list[tuple[str, Path]]:
    """Enumerate local package/dependency sources, headers and declared artifacts.

    This is a conservative input set, not a reconstruction of a C driver's
    complete SDK/implicit search graph. The receipt labels that boundary.
    """
    visited_pkgs: set[Path] = set()
    root = root_dir.resolve()
    queue: list[tuple[str, Path]] = [("root", root)]
    entries: list[tuple[str, Path]] = []
    include_dirs, library_dirs = _native_search_dirs(root)
    known_paths: set[Path] = set()
    while queue:
        prefix, pkg_dir = queue.pop(0)
        if pkg_dir in visited_pkgs or not pkg_dir.is_dir():
            continue
        visited_pkgs.add(pkg_dir)
        for cur_root, dirnames, filenames in os.walk(pkg_dir):
            dirnames[:] = sorted(d for d in dirnames if d not in _PRUNED_SOURCE_DIRS and not d.startswith("."))
            cur_path = Path(cur_root)
            for fname in sorted(filenames):
                fpath = cur_path / fname
                if _source_file(fpath):
                    rel = fpath.relative_to(pkg_dir).as_posix()
                    entries.append((f"{prefix}:{rel}", fpath))
                    known_paths.add(fpath.resolve())
        manifest = pkg_dir / "kova.toml"
        if manifest.is_file():
            for dep_dir in _parse_local_dep_paths(manifest):
                if dep_dir not in visited_pkgs:
                    queue.append((f"dep:{Path(os.path.relpath(dep_dir, root)).as_posix()}", dep_dir))
            for p in _manifest_native_inputs(manifest, library_dirs):
                resolved = p.resolve()
                if resolved not in known_paths:
                    known_paths.add(resolved)
                    entries.append((f"native:{Path(os.path.relpath(p, root)).as_posix()}", p))
    # Follow concrete transitive include/import candidates, including headers
    # outside the package root. Bind every matching candidate conservatively
    # since search precedence and language-specific implicit paths live in CC.
    cursor = 0
    while cursor < len(entries):
        _, p = entries[cursor]; cursor += 1
        if p.suffix not in _NATIVE_TEXT_SUFFIXES or not p.is_file():
            continue
        data = p.read_bytes().replace(b"\\\r\n", b"").replace(b"\\\n", b"")
        for match in _INCLUDE_RE.finditer(data):
            name = os.fsdecode(match.group(2))
            roots = ([p.parent] if match.group(1) == b'"' else []) + include_dirs
            for directory in roots:
                candidate = directory / name
                if candidate.is_file() and candidate.resolve() not in known_paths:
                    known_paths.add(candidate.resolve())
                    entries.append((f"header:{Path(os.path.relpath(candidate, root)).as_posix()}", candidate))
    entries.sort(key=lambda item: (item[0], str(item[1])))
    return entries


def capture_source_receipt(
    pkg_dir: Path | str, extra_files: list[Path | str] | None = None, *,
    repository: bool = False,
) -> dict[str, Any]:
    """Hash the actual enumerated source bytes; record the scope explicitly.

    For the global assurance suite, include every tracked/nonignored worktree
    file plus local package dependencies. For package evidence, include the
    conservative local native closure above. SDK/system headers, computed
    includes and external runtime toolchains need compiler-produced receipts;
    do not label this enumeration a complete resolved build graph.
    """
    root = Path(pkg_dir).resolve()
    entries: list[tuple[str, Path]] = []
    if repository:
        top = Path(subprocess.check_output(["git", "-C", str(root), "rev-parse", "--show-toplevel"], text=True).strip()).resolve()
        if top != root:
            raise ValueError(f"repository source receipt requires its root: {root}")
        listed = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
        rels = sorted(os.fsdecode(name) for name in set(listed.split(b"\0")) if name)
        entries.extend((f"repo:{name}", root / name) for name in rels)
        # Also bind native/local path dependencies referenced by packages,
        # including ignored or external files the Git inventory cannot see.
        for name in rels:
            if Path(name).name == "kova.toml" and (root / name).is_file():
                entries.extend((f"pkg:{name}:{label}", path) for label, path in _collect_package_source_files((root / name).parent))
    else:
        entries = _collect_package_source_files(root)
    # Every explicitly supplied input, including a missing one, gets a record.
    if extra_files:
        entries.extend((f"extra:{Path(os.path.relpath(Path(raw).absolute(), root)).as_posix()}", Path(raw).absolute()) for raw in extra_files)
    by_label = {label: p for label, p in entries}
    h = hashlib.sha256(b"kova-source-receipt-v2\0")
    digests: dict[Path, str] = {}
    for label, fpath in sorted(by_label.items()):
        h.update(label.encode("utf-8", errors="surrogateescape") + b"\0")
        if not fpath.is_file():
            h.update(b"missing-or-non-file\0")
            continue
        resolved = fpath.resolve()
        if resolved not in digests:
            digests[resolved] = compute_file_sha256(resolved)
        if fpath.is_symlink():
            h.update(b"symlink\0" + os.fsencode(os.readlink(fpath)) + b"\0")
        h.update(digests[resolved].encode("ascii") + b"\0")
    env_hash = hashlib.sha256(json.dumps({key: os.environ.get(key) for key in _NATIVE_ENV_NAMES}, sort_keys=True).encode("utf-8")).hexdigest()
    h.update(b"native-env\0" + env_hash.encode("ascii"))
    return {
        "source_digest": h.hexdigest(),
        "file_count": len(by_label),
        "scope": "repository-and-local-inputs" if repository else "package-local-inputs",
        "native_environment_sha256": env_hash,
        "limitations": ["Conservative local source/header/artifact enumeration; compiler-implicit SDK, computed include, external dependency and runtime resolution are not established by this receipt alone."],
    }


def compute_source_digest(pkg_dir: Path | str, extra_files: list[Path | str] | None = None) -> str:
    return capture_source_receipt(pkg_dir, extra_files)["source_digest"]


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
    if tool_name in ("kprove", "aq_engine_slice", "kbind"):
        # Do not execute an application/runner just to obtain metadata.
        return f"{tool_name}-sha256:{digest[:12]}"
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


ASSURANCE_GATE_CHECKS = frozenset({"assurance_numeric_oracle", "abi_manifest", "warm_cold_matrix", "quint_manifest", "quint_replay", "domain_property"})
_CHILD_REQUIRED_CHECKS: dict[str, frozenset[str]] = {
    "assurance_numeric_oracle": frozenset({"oracle_self_check", "native_kova_vs_oracle", "kprove_smt_vs_oracle", "kprove_emit_tests_conformance"}),
    "abi_manifest": frozenset({"manifest_self", "canonical_tags_kova", "bridge_kova", "rust_crate", "decimal_canon_kova"}),
    "warm_cold_matrix": frozenset({
        "M01_noop_hit_c_objc", "M02_optional_header_create_remove_shadow", "M03_c_vs_objc_include_paths",
        "M04_directive_splicing_and_timestamp", "M05_mixed_c_objc_archive_lazy_c", "M06_unrelated_objc_archive_isolation",
        "M07_split_and_joined_linker_flags_dylib_first", "M08_wrapper_cc_forward_and_inverse",
        "M09_kbind_deployment_target_and_objc_categories", "M10_cert_and_output_tamper",
    }),
    "quint_replay": frozenset("quint_replay.scenario_" + name for name in (
        "a_randomized_replay", "b_crash_restart_resume", "c_legacy_migrations",
        "d_sse_pagination_503", "e_pre_exec_failure_16_fields", "f_observed_model_trace",
        "f_r107_r406_pending_compensation",
    )),
    "domain_property": frozenset({"domain_property_sanitize", "domain_property_release"}),
}
# The default invocations have fixed quantitative inventories as well as IDs.
# A missing numeric case or shortened seeded property run cannot lower this
# denominator just by returning a smaller successful child report.
CHILD_FIXED_COUNTS = {
    "assurance_numeric_oracle": {"oracle_self_check": 4, "native_kova_vs_oracle": 2, "kprove_smt_vs_oracle": 57, "kprove_emit_tests_conformance": 14},
    "warm_cold_matrix": {
        "M01_noop_hit_c_objc": 4, "M02_optional_header_create_remove_shadow": 5,
        "M03_c_vs_objc_include_paths": 4, "M04_directive_splicing_and_timestamp": 15,
        "M05_mixed_c_objc_archive_lazy_c": 7, "M06_unrelated_objc_archive_isolation": 6,
        "M07_split_and_joined_linker_flags_dylib_first": 10, "M08_wrapper_cc_forward_and_inverse": 9,
        "M09_kbind_deployment_target_and_objc_categories": 19, "M10_cert_and_output_tamper": 13,
    },
    "quint_replay": {
        "quint_replay.scenario_b_crash_restart_resume": 4,
        "quint_replay.scenario_c_legacy_migrations": 6,
        "quint_replay.scenario_d_sse_pagination_503": 1,
        "quint_replay.scenario_e_pre_exec_failure_16_fields": 2,
        "quint_replay.scenario_f_observed_model_trace": 21,
        "quint_replay.scenario_f_r107_r406_pending_compensation": 5,
    },
    "domain_property": {"domain_property_sanitize": 2000, "domain_property_release": 2000},
}
# Random replay has a variable, independently planned final queue drain. Each
# default seed must contribute 28 transitions plus its initial checkpoint.
CHILD_MIN_COUNTS = {"quint_replay": {"quint_replay.scenario_a_randomized_replay": 3 * (28 + 1)}}

_CHILD_TOOLS = {
    "assurance_numeric_oracle": {"kova": "kova", "kprove": "kprove", "z3": "z3", "cvc5": "cvc5"},
    "abi_manifest": {"kova": "kova", "python3": "python3"},
    "warm_cold_matrix": {"kova": "kova_proved", "kova_proved": "kova_proved", "clang": "clang", "kbind": "kbind", "libtool": "libtool", "nm": "nm", "python": "python3"},
    "quint_replay": {"kova": "kova", "aq_engine_slice": "aq_engine_slice", "quint": "quint"},
    "domain_property": {"kova": "kova", "python3": "python3"},
}


def receipt_digest(doc: dict) -> str:
    """Digest the retained child JSON's canonical UTF-8 serialization."""
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def validate_assurance_child(
    name: str, doc: Any, *, expected_sha: str, expected_dirty: bool,
    target: str, expected_digests: dict[str, str], abi_scope: str,
    aq_rev: str | None, require_pass: bool,
    expected_paths: dict[str, str] | None = None,
) -> ValidationResult:
    # Child contexts can have distinct, narrower source digests and tool roles.
    # Validate them independently; never overwrite them with the parent context.
    if not isinstance(doc, dict) or doc.get("mode") != "assurance" or doc.get("assurance_profile"):
        return ValidationResult(False, ["expected standalone assurance pillar receipt"])
    result = _validate_core(doc, expected_sha=expected_sha, allow_dirty=expected_dirty, require_pass=require_pass)
    errors = list(result.errors)
    if doc.get("dirty") != expected_dirty or doc.get("target") != target:
        errors.append("child receipt dirty/target context differs from gate")
    required = _CHILD_REQUIRED_CHECKS.get(name)
    if required is None:
        errors.append(f"unknown child assurance pillar {name!r}")
    else:
        if name == "abi_manifest" and abi_scope == "cross_repo":
            required = required | {"aq_core_bridge"}
        claims = doc.get("required_checks")
        if not isinstance(claims, list) or not all(isinstance(x, str) for x in claims) or set(claims) != required:
            errors.append(f"child receipt required inventory mismatch for {name}")
        if require_pass:
            checks = doc.get("checks")
            if not isinstance(checks, list) or not all(isinstance(row, dict) and isinstance(row.get("id"), str) for row in checks) or {row["id"] for row in checks} != required:
                errors.append(f"child receipt executed inventory mismatch for {name}")
    if require_pass and name in CHILD_FIXED_COUNTS:
        inventory = CHILD_FIXED_COUNTS[name]
        rows = doc.get("checks")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"] in inventory:
                    count = inventory[row["id"]]
                    if row.get("expected_cases") != count or row.get("actual_cases") != count:
                        errors.append(f"child check {row['id']!r} default case inventory mismatch (expected {count})")
        if name == "assurance_numeric_oracle":
            total = sum(inventory.values())
            cases = doc.get("cases")
            if doc.get("expected_cases") != total or doc.get("actual_cases") != total or doc.get("passed_cases") != total or doc.get("failed_cases") != 0 or not isinstance(cases, list) or len(cases) != total or not all(isinstance(c, dict) and c.get("status") == "PASS" for c in cases):
                errors.append(f"numeric oracle receipt does not establish all {total} required successful cases")
    if require_pass and name == "quint_replay":
        rows = doc.get("checks")
        if isinstance(rows, list):
            randomized_id = "quint_replay.scenario_a_randomized_replay"
            row = next((r for r in rows if isinstance(r, dict) and r.get("id") == randomized_id), {})
            count = row.get("expected_cases")
            scenarios = doc.get("scenarios")
            randomized = scenarios.get("scenario_a_randomized_replay") if isinstance(scenarios, dict) else None
            per_seed = randomized.get("per_seed") if isinstance(randomized, dict) else None
            seeds = [42, 1337, 9001]
            if (not _is_strict_int(count) or count < CHILD_MIN_COUNTS[name][randomized_id]
                or row.get("actual_cases") != count or doc.get("seeds") != seeds
                or not isinstance(per_seed, list) or len(per_seed) != len(seeds)
                or not all(isinstance(item, dict) and item.get("seed") == seed
                           and _is_strict_int(item.get("steps")) and item["steps"] >= 28
                           for item, seed in zip(per_seed, seeds))
                or count != sum(item["steps"] + 1 for item in per_seed)):
                errors.append("randomized replay receipt lacks all default seed checkpoints and planned final drains")
    if require_pass and name == "domain_property":
        scope = doc.get("scope")
        summary = doc.get("summary")
        if (not isinstance(scope, dict) or scope.get("allocation") != "mixed_explicit_automatic"
            or scope.get("execution") != "sequential_cpu_model" or not isinstance(scope.get("not_checked"), list)
            or not {"concurrent_allocator_calls", "duplicate_explicit_manual_ids", "direct_state_constructors", "live_gpu"}.issubset(
                v for v in scope["not_checked"] if isinstance(v, str))
            or not isinstance(summary, dict) or any(summary.get(k) != v for k, v in {
                "seeds_count": 4, "explicit_allocators_per_seed": 2, "auto_allocators_per_seed": 4,
                "ring_allocators_per_seed": 6, "owner_allocators_per_seed": 6,
                "rings_per_seed": 12, "slot_tables_per_seed": 12, "domain_id_collisions": 0,
                "validated_oracle_steps": 4000, "unvalidated_oracle_steps": 0,
            }.items())):
            errors.append("domain property receipt lacks default mixed-domain CPU model coverage or explicit scope limits")
    digests = doc.get("tool_digests", {})
    if isinstance(digests, dict):
        for child_name, gate_name in _CHILD_TOOLS.get(name, {}).items():
            expected = expected_digests.get(gate_name)
            if not _is_hex64(expected) or digests.get(child_name) != expected:
                errors.append(f"child receipt actual {child_name} digest differs from selected {gate_name}")
            child_paths = doc.get("tool_paths")
            if expected_paths is not None and require_pass and (not isinstance(child_paths, dict) or child_paths.get(child_name) != expected_paths.get(gate_name)):
                errors.append(f"child receipt actual {child_name} path differs from selected {gate_name}")
    if isinstance(digests, dict) and require_pass:
        rows = doc.get("checks")
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                cid = row.get("id")
                role = None
                if name == "assurance_numeric_oracle":
                    role = {"native_kova_vs_oracle": "kova", "kprove_smt_vs_oracle": "kprove", "kprove_emit_tests_conformance": "kprove"}.get(cid)
                elif name == "warm_cold_matrix":
                    role = "kova_proved"
                elif name == "quint_replay":
                    role = "aq_engine_slice"
                elif name == "domain_property":
                    role = "kova"
                if role and (row.get("requires_binary") is not True or row.get("binary_sha256") != digests.get(role)):
                    errors.append(f"child check {cid!r} is not bound to actual {role} binary")
    if name == "abi_manifest":
        if doc.get("abi_scope") != abi_scope:
            errors.append("ABI receipt scope does not match the requested gate scope")
        if abi_scope == "cross_repo":
            ref = doc.get("reference")
            if not isinstance(ref, dict) or ref.get("expected_sha") != aq_rev or ref.get("git_sha") != aq_rev or ref.get("dirty") is not False or doc.get("reference_status") != "verified":
                errors.append("ABI receipt lacks clean verified requested Rust reference revision")
        elif doc.get("reference_status") != "not_checked" or doc.get("reference") is not None:
            errors.append("local ABI receipt must explicitly disclaim cross-repo verification")
    return ValidationResult(not errors, errors)


QUEUE_MODEL_TESTS = frozenset({
    "test_enqueue_dedup_and_sse_order", "test_pre_exec_retry_exhaust_and_fail",
    "test_transient_compensate_and_recovery", "test_crash_pause_restart_and_resume",
    "test_cancel_ownership_preserves_timers", "test_daemon_sigkill_reconcile_starting",
})


def model_inventory(path: Path) -> list[dict[str, Any]]:
    """Record the required model inputs and named runs in the selected manifest."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        columns = line.split("\t")
        if len(columns) != 5:
            raise ValueError(f"unsupported Quint manifest row: {line!r}")
        spec, invs, names, samples, steps = columns
        spec_path = (path.parent / spec).resolve()
        rows.append({"path": str(spec_path), "sha256": compute_file_sha256(spec_path),
                     "invariants": invs.split(","), "named_tests": [] if names == "-" else names.split(","),
                     "max_samples": int(samples) if samples != "-" else 2000,
                     "max_steps": int(steps) if steps != "-" else 20})
    return rows


def has_required_queue_model(rows: Any, queue_path: str | None = None) -> bool:
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            continue
        if (row["path"] == queue_path if queue_path is not None else Path(row["path"]).name == "aq_engine_queue.qnt"):
            tests, invs = row.get("named_tests"), row.get("invariants")
            if isinstance(tests, list) and all(isinstance(t, str) for t in tests) and QUEUE_MODEL_TESTS <= set(tests) and isinstance(invs, list) and "all_invariants" in invs and _is_strict_int(row.get("max_samples")) and row["max_samples"] >= 2000 and _is_strict_int(row.get("max_steps")) and row["max_steps"] >= 25 and _is_hex64(row.get("sha256")):
                return True
    return False


def validate_child_cache_policy(name: str, child: dict, no_cache: bool) -> list[str]:
    errors: list[str] = []
    child_rows = child.get("checks", [])
    if name == "domain_property":
        if child.get("cache_policy") != ("no_cache" if no_cache else "default"):
            errors.append("domain property receipt does not match requested compilation cache policy")
        if isinstance(child_rows, list):
            for mode_row in child_rows:
                if not isinstance(mode_row, dict):
                    continue
                fresh, cached = mode_row.get("fresh_cases"), mode_row.get("cached_cases")
                if not _is_strict_int(fresh) or not _is_strict_int(cached) or fresh + cached != mode_row.get("actual_cases") or (no_cache and cached):
                    errors.append("domain property fresh/cache coverage counts mismatch")
    elif name == "warm_cold_matrix" and child.get("cache_policy") != "deliberate-warm-and-no-cache-comparison":
        errors.append("matrix receipt does not identify deliberate warm vs no-cache comparison")
    elif name == "assurance_numeric_oracle" and child.get("cache_policy") != "always-fresh-native-and-solver":
        errors.append("numeric receipt does not identify its always-fresh native/solver policy")
    return errors


def validate_matrix_job_count(child: dict, expected_jobs: int) -> list[str]:
    options = child.get("options")
    jobs = options.get("jobs") if isinstance(options, dict) else None
    if not _is_strict_int(jobs) or jobs != expected_jobs:
        return ["matrix receipt job count differs from selected gate setting"]
    return []


def _validate_gate_context(doc: dict, checks_by_id: dict, require_complete: bool) -> list[str]:
    errors: list[str] = []
    identity = doc.get("input_identity")
    if not isinstance(identity, dict):
        if doc.get("assurance_profile"):
            errors.append("aggregate assurance report missing input identity")
        return errors
    before, after = identity.get("before"), identity.get("after")
    if not isinstance(before, dict):
        return ["invalid pre-run input identity"]
    if require_complete and (before != after or identity.get("errors") != []):
        errors.append("gate input identity is incomplete or changed during execution")
    for key in ("git_sha", "dirty", "target"):
        if before.get(key) != doc.get(key):
            errors.append(f"gate input identity {key} mismatch")
    source = before.get("source")
    if not isinstance(source, dict) or source.get("source_digest") != doc.get("source_digest") or source != doc.get("source_receipt"):
        errors.append("gate source receipt mismatch")
    tools = before.get("tools")
    digests = doc.get("tool_digests")
    if not isinstance(tools, dict) or not isinstance(digests, dict):
        return errors + ["invalid pre-run tool identity"]
    for key, info in tools.items():
        if not isinstance(info, dict) or not _is_hex64(info.get("sha256")) or info["sha256"] != digests.get(key):
            if require_complete:
                errors.append(f"gate selected tool {key!r} identity is missing or differs")
    if doc.get("assurance_profile") != "assurance-gate-v1":
        if doc.get("assurance_profile") is not None:
            errors.append("unknown aggregate assurance profile")
        return errors
    matrix_child = checks_by_id.get("warm_cold_matrix", {}).get("child_evidence")
    matrix_options = matrix_child.get("options") if isinstance(matrix_child, dict) else None
    # Older receipts predate both the parent settings and the child jobs option.
    # New job-aware receipts must carry both parent settings; do not silently
    # accept a dropped field or an unverified advertised matrix job count.
    job_aware = ("assurance_jobs" in doc or "warm_cold_matrix_jobs" in doc
                 or (isinstance(matrix_options, dict) and "jobs" in matrix_options))
    assurance_jobs = doc.get("assurance_jobs")
    matrix_jobs = doc.get("warm_cold_matrix_jobs")
    if job_aware:
        if not _is_strict_int(assurance_jobs) or assurance_jobs not in (1, 2):
            errors.append("invalid aggregate assurance_jobs (expected 1 or 2)")
        if not _is_strict_int(matrix_jobs) or matrix_jobs not in (1, 2, 3, 4):
            errors.append("invalid aggregate warm_cold_matrix_jobs (expected 1..4)")
        if assurance_jobs == 2 and matrix_jobs != 1:
            errors.append("aggregate assurance receipt cannot claim nested parallel jobs")
    claims = doc.get("required_checks")
    if not isinstance(claims, list) or not all(isinstance(x, str) for x in claims) or set(claims) != ASSURANCE_GATE_CHECKS:
        errors.append("aggregate assurance gate requires the complete independent model and pillar inventory")
    scope = doc.get("abi_scope")
    if scope not in ("local", "cross_repo") or doc.get("runner_scope") not in ("canonical", "custom-checks"):
        errors.append("aggregate assurance gate scope is invalid")
    aq_rev = doc.get("aq_reference_rev")
    if scope == "cross_repo":
        ref = before.get("reference")
        if not _is_hex40(aq_rev) or not isinstance(ref, dict) or ref.get("git_sha") != aq_rev or ref.get("dirty") is not False:
            if require_complete:
                errors.append("aggregate reference was not pinned cleanly")
    elif aq_rev is not None:
        errors.append("local assurance gate must not claim external reference revision")
    for name in _CHILD_REQUIRED_CHECKS:
        row = checks_by_id.get(name)
        if row is None:
            continue
        child = row.get("child_evidence")
        if not isinstance(child, dict):
            if row.get("status") == "pass" or require_complete:
                errors.append(f"{name}: missing validated child receipt")
            continue
        try:
            if row.get("artifact_sha256") != receipt_digest(child):
                errors.append(f"{name}: child receipt digest mismatch")
        except (ValueError, UnicodeError) as exc:
            errors.append(f"{name}: invalid child receipt serialization: {exc}")
        if row.get("status") == "pass" or require_complete:
            validation = validate_assurance_child(name, child, expected_sha=before.get("git_sha"), expected_dirty=before.get("dirty"), target=before.get("target"), expected_digests=digests, abi_scope=scope, aq_rev=aq_rev, require_pass=True,
                expected_paths={key: info.get("resolved_path") for key, info in tools.items() if isinstance(info, dict)})
            errors.extend(f"{name}: {msg}" for msg in validation.errors)
            if name == "abi_manifest" and scope == "cross_repo" and isinstance(before.get("reference"), dict):
                child_ref = child.get("reference")
                if not isinstance(child_ref, dict) or child_ref.get("path") != before["reference"].get("path"):
                    errors.append("ABI receipt reference path differs from selected reference")
            cache_policy = doc.get("cache_policy")
            child_rows = child.get("checks", [])
            if isinstance(cache_policy, dict):
                errors.extend(validate_child_cache_policy(name, child, cache_policy.get("no_cache_requested") is True))
            if name == "warm_cold_matrix" and job_aware:
                errors.extend(validate_matrix_job_count(child, matrix_jobs))
            if isinstance(child_rows, list) and all(isinstance(r, dict) and _is_strict_int(r.get("expected_cases")) and _is_strict_int(r.get("actual_cases")) for r in child_rows):
                if sum(r["expected_cases"] for r in child_rows) != row.get("expected_cases") or sum(r["actual_cases"] for r in child_rows) != row.get("actual_cases"):
                    errors.append(f"{name}: aggregate counts do not match validated child rows")
    model = checks_by_id.get("quint_manifest")
    if model is not None and (model.get("status") == "pass" or require_complete):
        receipt = model.get("model_receipt")
        if not isinstance(receipt, dict) or receipt.get("manifest_sha256") != model.get("artifact_sha256") or not _is_hex64(receipt.get("manifest_sha256")) or not _is_hex64(receipt.get("runner_sha256")) or not isinstance(receipt.get("observed_run_lines"), list) or len(receipt["observed_run_lines"]) != model.get("expected_cases") or not all(isinstance(line, str) and re.match(r"^QUINT (?:RUN|CACHED) \[", line) for line in receipt["observed_run_lines"]) or not has_required_queue_model(receipt.get("specifications")) or receipt.get("tool_sha256") != digests.get("quint") or not isinstance(receipt.get("specifications"), list) or len(receipt["specifications"]) != model.get("expected_cases"):
            errors.append("missing complete distinct Quint model receipt")
        else:
            fresh_count = sum(line.startswith("QUINT RUN ") for line in receipt["observed_run_lines"])
            cached_count = len(receipt["observed_run_lines"]) - fresh_count
            if receipt.get("fresh_runs") != fresh_count or receipt.get("cached_runs") != cached_count or (receipt.get("no_cache_requested") is True and cached_count):
                errors.append("Quint model cache receipt/count mismatch")
            replay = checks_by_id.get("quint_replay", {}).get("child_evidence")
            spec = replay.get("quint_spec") if isinstance(replay, dict) else None
            queue_rows = [r for r in receipt["specifications"] if isinstance(r, dict) and isinstance(r.get("path"), str) and Path(r["path"]).name == "aq_engine_queue.qnt"]
            if require_complete and (not isinstance(spec, dict) or len(queue_rows) != 1 or spec.get("sha256") != queue_rows[0].get("sha256") or spec.get("path") != queue_rows[0].get("path") or spec.get("manifest_sha256") != receipt.get("manifest_sha256")):
                errors.append("Quint model and executable replay receipts are not tied to the same spec/manifest")
    return errors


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
    if ("assurance_jobs" in doc or "warm_cold_matrix_jobs" in doc) and (mode != "assurance" or doc.get("assurance_profile") != "assurance-gate-v1"):
        errors.append("job settings are only valid on aggregate assurance evidence")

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

    if doc.get("validation_errors") and overall_status == "pass":
        errors.append("overall_status cannot be 'pass' with validation errors")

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

    errors.extend(_validate_gate_context(doc, checks_by_id, require_pass or overall_status == "pass"))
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
    merge_context: dict[str, Any] | None = None
    context_fields = ("source_receipt", "input_identity", "assurance_profile", "abi_scope",
                      "runner_scope", "aq_reference_rev", "cache_policy", "tool_paths",
                      "assurance_jobs", "warm_cold_matrix_jobs")
    merged_verdicts: list[str] = []
    merged_validation_errors: list[str] = []

    for merge_path in args.merge or []:
        try:
            src = load_strict_json_file(Path(merge_path))
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"ERROR: failed to read --merge {merge_path}: {exc}\n")
            return 2
        if not isinstance(src, dict):
            sys.stderr.write(f"ERROR: --merge {merge_path} must be a JSON object\n")
            return 2
        # A combined document has one run context. Never collapse checks from
        # different revisions, source sets, targets or incompatible toolchains.
        structure = validate_structure(src, allow_dirty=True)
        if not structure.ok:
            sys.stderr.write(f"ERROR: invalid evidence to merge {merge_path}: {'; '.join(structure.errors)}\n")
            return 2
        identities = {"mode": merged_mode, "git_sha": merged_git_sha, "dirty": merged_dirty,
                      "source_digest": merged_source_digest, "target": merged_target}
        incompatible = [k for k, v in identities.items() if v is not None and src.get(k) != v]
        if merge_context is not None:
            incompatible.extend(k for k in context_fields if merge_context.get(k) != src.get(k))
        for field, prior in (("tool_versions", tool_versions), ("tool_digests", tool_digests)):
            incompatible.extend(f"{field}.{k}" for k, v in src[field].items() if k in prior and prior[k] != v)
        if incompatible:
            sys.stderr.write(f"ERROR: incompatible evidence merge context {merge_path}: {', '.join(incompatible)}\n")
            return 2
        if merge_context is None:
            merge_context = src
        merged_verdicts.append(src["overall_status"])
        if "validation_errors" in src:
            diagnostics = src["validation_errors"]
            if not isinstance(diagnostics, list) or not all(isinstance(d, str) for d in diagnostics):
                sys.stderr.write(f"ERROR: invalid evidence validation diagnostics in {merge_path}\n")
                return 2
            merged_validation_errors.extend(d for d in diagnostics if d not in merged_validation_errors)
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
        if merge_context is not None and any(
            name in prior and prior[name] != value for prior, incoming in ((tool_versions, probed_versions), (tool_digests, probed_digests)) for name, value in incoming.items()
        ):
            sys.stderr.write("ERROR: supplied tool identity conflicts with merged evidence\n")
            return 2
        tool_versions.update(probed_versions)
        tool_digests.update(probed_digests)

    for item in args.tool_version or []:
        try:
            k, v = _parse_kv_pair(item, "--tool-version")
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        if merge_context is not None and k in tool_versions and tool_versions[k] != v:
            sys.stderr.write(f"ERROR: supplied tool version conflicts with merged evidence: {k}\n")
            return 2
        tool_versions[k] = v

    for item in args.tool_digest or []:
        try:
            k, v = _parse_kv_pair(item, "--tool-digest")
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        if merge_context is not None and k in tool_digests and tool_digests[k] != v:
            sys.stderr.write(f"ERROR: supplied tool digest conflicts with merged evidence: {k}\n")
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

    if merge_context is not None:
        for key in context_fields:
            if key in merge_context:
                doc[key] = merge_context[key]
        # A combined receipt cannot silently promote a failed/incomplete run.
        if merged_validation_errors or "fail" in merged_verdicts:
            doc["overall_status"] = "fail"
        elif "incomplete" in merged_verdicts and doc["overall_status"] == "pass":
            doc["overall_status"] = "incomplete"
        if merged_validation_errors:
            doc["validation_errors"] = merged_validation_errors
    rc = 0
    if args.validate:
        res = validate_evidence(doc, expected_sha=args.expected_sha, allow_dirty=args.allow_dirty)
        if not res.ok:
            doc["overall_status"] = "fail"
            doc["validation_errors"] = list(dict.fromkeys([*merged_validation_errors, *res.errors]))
            sys.stderr.write(f"EVIDENCE INVALID: {len(res.errors)} error(s)\n")
            for err in res.errors:
                sys.stderr.write(f"  - {err}\n")
            rc = 1
    try:
        if args.out:
            write_evidence_atomic(Path(args.out), doc)
        else:
            sys.stdout.write(json.dumps(doc, indent=2, allow_nan=False) + "\n")
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"ERROR: could not publish evidence: {exc}\n")
        return 2
    return rc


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
