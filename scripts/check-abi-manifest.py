#!/usr/bin/env python3
"""Canonical machine-readable ABI manifest validator for the Kova <-> Rust bridge.

Validates specs/abi-manifest.json (`kova-abi-manifest-v1`) against all authoritative
code surfaces in < 100 ms using pure Python 3 stdlib:
  1. aq_pilot/core/src/canonical_tags.kova
  2. rust_bridge/kova_ffi/src/bridge.kova
  3. rust_bridge/rust_crate/{build.rs, src/lib.rs}
  4. libs/json_guard/src/decimal_canon.kova
  5. Optional --aq-root <path>:
     - crates/core/src/kova_bridge/canonical_tags.rs
     - crates/core/src/kova_bridge/batch*.rs (+ policy.rs)
     - crates/core/src/json_numbers.rs

Supports --json, --evidence-out=<path> (`kova-evidence-v1` schema compatible with
scripts/evidence_v1.py), and --fail-at-end.

Without an explicit reference, PASS means the five local surfaces only. To
check cross-repository parity at a known clean commit, pass --aq-root,
--aq-rev <full SHA>, and --reference-required. A bare --aq-root validates an
explicit comparison checkout/fixture but does not establish pinned parity.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any


SCHEMA_MANIFEST = "kova-abi-manifest-v1"
SCHEMA_EVIDENCE = "kova-evidence-v1"
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
SCRIPT_LANG_ROOT = Path(__file__).resolve().parent.parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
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


def read_git_head_fast(repo_dir: Path) -> str:
    """Read HEAD commit hash directly from .git without spawning subprocesses."""
    git_entry = repo_dir / ".git"
    try:
        if git_entry.is_file():
            raw = git_entry.read_text(encoding="utf-8", errors="replace").strip()
            if raw.startswith("gitdir:"):
                git_dir = Path(raw.split(":", 1)[1].strip())
                if not git_dir.is_absolute():
                    git_dir = (repo_dir / git_dir).resolve()
            else:
                return ""
        elif git_entry.is_dir():
            git_dir = git_entry
        else:
            return ""

        head_file = git_dir / "HEAD"
        if not head_file.is_file():
            return ""
        head = head_file.read_text(encoding="utf-8", errors="replace").strip()
        if not head.startswith("ref:"):
            return head.lower() if HEX40_RE.match(head.lower()) else ""
        ref = head.split(":", 1)[1].strip()
        ref_file = git_dir / ref
        if ref_file.is_file():
            val = ref_file.read_text(encoding="utf-8", errors="replace").strip().lower()
            return val if HEX40_RE.match(val) else ""
        packed = git_dir / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("#") or not line.strip():
                    continue
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    val = parts[0].lower()
                    return val if HEX40_RE.match(val) else ""
        return ""
    except OSError:
        return ""


def collect_git_metadata(lang_root: Path) -> tuple[str, bool]:
    """Return (40-char lowercase git SHA, dirty bool) with fallback to SCRIPT_LANG_ROOT."""
    for cand in (lang_root, SCRIPT_LANG_ROOT):
        if not (cand / ".git").exists():
            continue
        sha = read_git_head_fast(cand)
        if not sha:
            try:
                proc = subprocess.run(
                    ["git", "-C", str(cand), "rev-parse", "HEAD"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0:
                    s = proc.stdout.strip().lower()
                    if HEX40_RE.match(s):
                        sha = s
            except (OSError, subprocess.SubprocessError):
                sha = ""
        if not sha:
            continue
        # If validating an isolated temp copy outside the repo, mark dirty=True conservatively
        if cand != lang_root:
            return sha, True
        try:
            st = subprocess.run(
                ["git", "-C", str(cand), "status", "--porcelain"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
                check=False,
            )
            dirty = st.returncode != 0 or len(st.stdout.strip()) > 0
            return sha, dirty
        except (OSError, subprocess.SubprocessError):
            return sha, True
    return "0" * 40, True


def collect_tool_metadata() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Collect tool_versions and tool_digests (including kova and python3)."""
    versions: dict[str, str] = {}
    digests: dict[str, str] = {}
    paths: dict[str, str] = {}

    kova_bin = os.environ.get("KOVA_BIN") or shutil.which("kova") or ""
    if kova_bin:
        kp = Path(shutil.which(kova_bin) or kova_bin)
        if kp.is_file():
            real_kp = kp.resolve()
            kdig = sha256_file(real_kp)
            digests["kova"] = kdig
            paths["kova"] = str(real_kp)
            ver = f"kova-sha256:{kdig[:12]}"
            try:
                proc = subprocess.run(
                    [str(kp), "--version"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0:
                    for line in proc.stdout.splitlines():
                        line = line.strip()
                        if line:
                            ver = line
                            break
            except (OSError, subprocess.SubprocessError):
                pass
            versions["kova"] = ver

    py_path = Path(sys.executable).resolve()
    if py_path.is_file():
        digests["python3"] = sha256_file(py_path)
        versions["python3"] = f"Python {platform.python_version()}"
        paths["python3"] = str(py_path)

    return versions, digests, paths


def compute_surfaces_source_digest(files: list[tuple[str, Path]]) -> str:
    """Deterministic SHA-256 over all inspected ABI manifest and source files."""
    h = hashlib.sha256()
    h.update(b"kova-abi-surfaces-digest-v1\0")
    for label, path in sorted(files, key=lambda x: x[0]):
        if not path.is_file():
            continue
        data = path.read_bytes()
        lb = label.encode("utf-8")
        h.update(f"{len(lb)}:".encode("ascii"))
        h.update(lb)
        h.update(f"\0{len(data)}\0".encode("ascii"))
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


_COMMENT_OR_LIT_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\\n])\'|//[^\n]*|/\*[\s\S]*?\*/'
)


def strip_c_style_comments(text: str) -> str:
    """Strip // and /* ... */ comments while preserving string/char literals and newlines."""

    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok.startswith("//"):
            return ""
        if tok.startswith("/*"):
            return "\n" * tok.count("\n")
        return tok

    return _COMMENT_OR_LIT_RE.sub(_repl, text)


def extract_balanced_braces(text: str, open_idx: int) -> tuple[str, int] | None:
    """Given index of '{', return (inner_body, close_idx) or None if unbalanced."""
    if open_idx >= len(text) or text[open_idx] != "{":
        return None
    depth = 0
    i = open_idx
    n = len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\" and i + 1 < n:
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
        elif c == "'":
            if i + 2 < n and text[i + 1] != "\\" and text[i + 2] == "'":
                i += 3
                continue
            if i + 3 < n and text[i + 1] == "\\" and text[i + 3] == "'":
                i += 4
                continue
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i], i
        i += 1
    return None


def parse_int_literal(raw: str) -> int:
    return int(raw.strip().replace("_", ""), 10)


class ValidationAbort(Exception):
    """Raised internally in fail-fast mode when a surface fails."""


class Checker:
    def __init__(self, fail_at_end: bool, manifest_sha: str | None) -> None:
        self.fail_at_end = fail_at_end
        self.manifest_sha = manifest_sha
        self.checks: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.inspected_files: list[tuple[str, Path]] = []

    def track_file(self, label: str, path: Path) -> None:
        self.inspected_files.append((label, path))

    def add_error(self, surface: str, code: str, message: str, detail: Any = None) -> None:
        entry: dict[str, Any] = {
            "surface": surface,
            "code": code,
            "message": message,
        }
        if detail is not None:
            entry["detail"] = detail
        self.errors.append(entry)

    def finish_surface(
        self,
        surface: str,
        start_err_idx: int,
        t_start: float,
        expected_cases: int,
        oracle: str,
        metrics: dict[str, Any],
    ) -> None:
        dur_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
        surface_errors = self.errors[start_err_idx:]
        passed = len(surface_errors) == 0
        exp = max(1, expected_cases)
        act = exp if passed else max(0, exp - len(surface_errors))
        self.checks.append(
            {
                "id": surface,
                "surface": surface,
                "status": "pass" if passed else "fail",
                "ok": passed,
                "duration_ms": dur_ms,
                "expected_cases": exp,
                "actual_cases": act,
                "oracle": oracle,
                "requires_binary": False,
                "requires_artifact": self.manifest_sha is not None,
                "binary_sha256": None,
                "artifact_sha256": self.manifest_sha,
                "diagnostics": [f"{e['code']}: {e['message']}" for e in surface_errors],
                "error_count": len(surface_errors),
                "metrics": metrics,
            }
        )
        if not passed and not self.fail_at_end:
            raise ValidationAbort()


def run_surface(checker: Checker, surface: str, fn: Any, *args: Any) -> Any:
    """Malformed input is a failed surface, not an unstructured early crash."""
    start_errs = len(checker.errors)
    t0 = time.perf_counter()
    try:
        return fn(*args)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        checker.add_error(
            surface,
            "UNSUPPORTED_OR_INVALID_SURFACE_INPUT",
            f"{type(exc).__name__}: {exc}",
        )
        checker.finish_surface(surface, start_errs, t0, 1, SCHEMA_MANIFEST, {})
        return None


def validate_manifest_self(manifest: dict[str, Any], checker: Checker) -> None:
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "manifest_self"

    if manifest.get("schema") != SCHEMA_MANIFEST:
        checker.add_error(
            surface,
            "SCHEMA_MISMATCH",
            f"expected schema '{SCHEMA_MANIFEST}', got {manifest.get('schema')!r}",
        )

    abi_ver = manifest.get("abi_version")
    if not isinstance(abi_ver, int) or isinstance(abi_ver, bool) or abi_ver <= 0:
        checker.add_error(
            surface,
            "INVALID_ABI_VERSION",
            f"abi_version must be a positive integer, got {abi_ver!r}",
        )
        abi_ver = -1

    ffi = manifest.get("ffi_contract", {})
    if ffi.get("abi_version") != abi_ver:
        checker.add_error(
            surface,
            "ABI_VERSION_INTERNAL_DRIFT",
            f"ffi_contract.abi_version ({ffi.get('abi_version')!r}) != abi_version ({abi_ver!r})",
        )

    expected_define = f"#define AQ_BRIDGE_ABI_VERSION UINT32_C({abi_ver})"
    if ffi.get("build_rs_abi_define") != expected_define:
        checker.add_error(
            surface,
            "BUILD_DEFINE_INTERNAL_DRIFT",
            f"ffi_contract.build_rs_abi_define must be {expected_define!r}, "
            f"got {ffi.get('build_rs_abi_define')!r}",
        )

    export_consts = ffi.get("export_c_consts", {})
    abi_const_entry = export_consts.get("AQ_BRIDGE_ABI_VERSION", {})
    if abi_const_entry.get("value") != abi_ver:
        checker.add_error(
            surface,
            "EXPORT_CONST_ABI_DRIFT",
            f"export_c_consts.AQ_BRIDGE_ABI_VERSION.value ({abi_const_entry.get('value')!r}) "
            f"!= abi_version ({abi_ver!r})",
        )

    enums = manifest.get("canonical_enums", {})
    required_enums = {"WakeSource", "TicketActivity", "ScopeKind", "TroubleKind", "NeedsWordTag"}
    missing_enums = sorted(required_enums - set(enums.keys()))
    if missing_enums:
        checker.add_error(
            surface,
            "MISSING_CANONICAL_ENUMS",
            f"manifest missing required canonical enums: {missing_enums}",
        )

    total_variants = 0
    total_sentinels = 0
    for enum_name, spec in enums.items():
        variants = spec.get("variants", [])
        sentinels = spec.get("sentinels", [])
        total_variants += len(variants)
        total_sentinels += len(sentinels)

        seen_tags: set[int] = set()
        seen_kova: set[str] = set()
        seen_rust: set[str] = set()
        for v in variants:
            tag = v.get("tag")
            kc = v.get("kova_const")
            rv = v.get("rust")
            if not isinstance(tag, int) or isinstance(tag, bool):
                checker.add_error(surface, "BAD_VARIANT_TAG", f"{enum_name}: non-int tag {tag!r}")
                continue
            if tag in seen_tags:
                checker.add_error(surface, "DUP_VARIANT_TAG", f"{enum_name}: duplicate tag {tag}")
            seen_tags.add(tag)
            if kc in seen_kova:
                checker.add_error(surface, "DUP_KOVA_CONST", f"{enum_name}: duplicate const {kc}")
            seen_kova.add(kc)
            if rv in seen_rust:
                checker.add_error(surface, "DUP_RUST_VARIANT", f"{enum_name}: duplicate variant {rv}")
            seen_rust.add(rv)

        min_tag = spec.get("min_tag")
        max_tag = spec.get("max_tag")
        if seen_tags:
            expected_range = set(range(min_tag, max_tag + 1))
            if seen_tags != expected_range:
                checker.add_error(
                    surface,
                    "NON_CONTIGUOUS_ENUM_TAGS",
                    f"{enum_name}: variant tags {sorted(seen_tags)} != {min_tag}..={max_tag}",
                )

        sentinel_tags: set[int] = set()
        for s in sentinels:
            stag = s.get("tag")
            if stag in seen_tags or stag in sentinel_tags:
                checker.add_error(
                    surface,
                    "SENTINEL_TAG_COLLISION",
                    f"{enum_name}: sentinel tag {stag} collides with existing tag",
                )
            sentinel_tags.add(stag)

    dec = manifest.get("decimal_canon", {})
    max_len = dec.get("max_lexeme_len", 0)
    max_exp = dec.get("max_exponent", 0)
    buf_cap = dec.get("buf_cap", 0)
    legacy_len = dec.get("legacy_aq_main_max_len", 0)
    legacy_exp = dec.get("legacy_aq_main_max_exp", 0)
    min_required_len = legacy_len + 16
    min_required_exp = legacy_exp + legacy_len
    if max_len < min_required_len:
        checker.add_error(
            surface,
            "DECIMAL_LEN_NARROWED",
            f"decimal_canon.max_lexeme_len ({max_len}) < legacy compatibility floor "
            f"{min_required_len} ({legacy_len} + 16)",
        )
    if max_exp < min_required_exp:
        checker.add_error(
            surface,
            "DECIMAL_EXP_NARROWED",
            f"decimal_canon.max_exponent ({max_exp}) < legacy compatibility floor "
            f"{min_required_exp} ({legacy_exp} + {legacy_len})",
        )
    if buf_cap < max_len + 8:
        checker.add_error(
            surface,
            "DECIMAL_BUF_CAP_TOO_SMALL",
            f"decimal_canon.buf_cap ({buf_cap}) < max_lexeme_len + 8 ({max_len + 8})",
        )

    exports = ffi.get("exports", [])
    expected_count = ffi.get("expected_export_count")
    prefix = ffi.get("symbol_prefix", "aq_bridge_")
    if len(exports) != expected_count:
        checker.add_error(
            surface,
            "EXPORT_COUNT_INTERNAL_DRIFT",
            f"len(ffi_contract.exports) ({len(exports)}) != expected_export_count ({expected_count})",
        )
    seen_exp: set[str] = set()
    for e in exports:
        name = e.get("name", "")
        count = e.get("c_param_count")
        params = e.get("c_params")
        if (
            type(count) is not int
            or count < 0
            or not isinstance(params, list)
            or any(not isinstance(p, str) or not p for p in params)
            or count != len(params)
        ):
            checker.add_error(
                surface,
                "EXPORT_C_PARAM_COUNT_INTERNAL_DRIFT",
                f"export '{name}': c_param_count {count!r} must equal the length of c_params",
            )
        if not name.startswith(prefix):
            checker.add_error(
                surface,
                "BAD_EXPORT_PREFIX",
                f"export '{name}' does not start with required prefix '{prefix}'",
            )
        if name in seen_exp:
            checker.add_error(surface, "DUP_MANIFEST_EXPORT", f"duplicate export '{name}'")
        seen_exp.add(name)

    checker.finish_surface(
        surface,
        start_errs,
        t0,
        expected_cases=len(enums) + len(exports) + 3,
        oracle="kova-abi-manifest-v1 internal consistency & legacy compatibility invariants",
        metrics={
            "abi_version": abi_ver,
            "canonical_enums": len(enums),
            "enum_variants": total_variants,
            "enum_sentinels": total_sentinels,
            "manifest_exports": len(exports),
        },
    )


def validate_canonical_tags_kova(
    lang_root: Path,
    manifest: dict[str, Any],
    checker: Checker,
) -> None:
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "canonical_tags_kova"
    rel = manifest["surfaces"]["canonical_tags_kova"]
    path = lang_root / rel
    checker.track_file(f"lang:{rel}", path)
    if not path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {path}")
        checker.finish_surface(
            surface, start_errs, t0, 1, "specs/abi-manifest.json canonical_enums", {"file": rel}
        )
        return

    raw = path.read_text(encoding="utf-8")
    clean = strip_c_style_comments(raw)

    consts: dict[str, tuple[str, int]] = {}
    const_re = re.compile(
        r"^\s*pub\s+const\s+([A-Za-z0-9_]+)\s*:\s*([A-Za-z0-9_]+)\s*=\s*([0-9][0-9_]*)\s*$",
        re.M,
    )
    for m in const_re.finditer(clean):
        cname, ctype, cval_s = m.group(1), m.group(2), m.group(3)
        if cname in consts:
            checker.add_error(surface, "DUP_CONST", f"duplicate pub const {cname} in {rel}")
        consts[cname] = (ctype, parse_int_literal(cval_s))

    expected_consts: dict[str, int] = {}
    for _, spec in manifest["canonical_enums"].items():
        for v in spec["variants"]:
            expected_consts[v["kova_const"]] = v["tag"]
        for s in spec.get("sentinels", []):
            expected_consts[s["kova_const"]] = s["tag"]
        max_c = spec.get("kova_max_tag_const")
        if max_c:
            expected_consts[max_c] = spec["max_tag"]

    for cname, expected_val in expected_consts.items():
        if cname not in consts:
            checker.add_error(
                surface,
                "MISSING_KOVA_TAG_CONST",
                f"{rel}: missing required constant {cname} = {expected_val}",
            )
            continue
        actual_type, actual_val = consts[cname]
        if actual_type != "u8":
            checker.add_error(
                surface,
                "WRONG_KOVA_TAG_TYPE",
                f"{rel}: {cname} has type '{actual_type}', expected 'u8'",
            )
        if actual_val != expected_val:
            checker.add_error(
                surface,
                "TAG_VALUE_MISMATCH",
                f"{rel}: {cname} = {actual_val}, expected {expected_val}",
            )

    extra_consts = sorted(set(consts.keys()) - set(expected_consts.keys()))
    if extra_consts:
        checker.add_error(
            surface,
            "UNTRACKED_KOVA_TAG_CONSTS",
            f"{rel}: untracked pub const(s) not in abi-manifest.json: {extra_consts}",
        )

    decoders_checked = 0
    for enum_name, spec in manifest["canonical_enums"].items():
        dec_fn = spec.get("kova_decoder_fn")
        kova_enum = spec.get("kova_enum")
        if not dec_fn or not kova_enum:
            continue
        fn_m = re.search(rf"pub\s+fn\s+{re.escape(dec_fn)}\s*\([^)]*\)[^{{]*\{{", clean)
        if not fn_m:
            checker.add_error(
                surface,
                "MISSING_KOVA_DECODER",
                f"{rel}: missing decoder function {dec_fn}",
            )
            continue
        blk = extract_balanced_braces(clean, fn_m.end() - 1)
        if blk is None:
            checker.add_error(surface, "UNBALANCED_BRACES", f"{rel}: unbalanced braces in {dec_fn}")
            continue
        body, _ = blk
        arms: dict[int, str] = {}
        arm_re = re.compile(
            rf"^\s*([0-9][0-9_]*)\s*=>\s*return\s+{re.escape(kova_enum)}\.([A-Za-z0-9_]+)\s*$",
            re.M,
        )
        for am in arm_re.finditer(body):
            tag = parse_int_literal(am.group(1))
            var = am.group(2)
            if tag in arms:
                checker.add_error(
                    surface,
                    "DUP_DECODER_ARM",
                    f"{rel}: duplicate match arm tag {tag} in {dec_fn}",
                )
            arms[tag] = var
        expected_arms = {v["tag"]: v["rust"] for v in spec["variants"]}
        if arms != expected_arms:
            checker.add_error(
                surface,
                "KOVA_DECODER_MISMATCH",
                f"{rel}: {dec_fn} match arms drift from manifest for {enum_name}",
                {"expected": expected_arms, "actual": arms},
            )
        # Wire tags outside the manifest range (including sentinels) must
        # decode to null, not an ordinary variant. A wildcard is not a
        # numeric discriminant, and validating literal arms alone misses it.
        defaults = re.findall(r"^\s*_\s*=>\s*([^\r\n]+)$", body, re.M)
        if [re.sub(r"\s+", " ", d.strip()) for d in defaults] != ["return null"]:
            checker.add_error(
                surface,
                "KOVA_DECODER_DEFAULT_MISMATCH",
                f"{rel}: {dec_fn} must have exactly one wildcard arm returning null",
            )
        decoders_checked += 1

        enc_m = re.search(
            rf"pub\s+fn\s+\([A-Za-z0-9_]+\s*:\s*{re.escape(kova_enum)}\)\.to_canonical_tag\s*\(\s*\)\s*u8\s*\{{",
            clean,
        )
        if not enc_m:
            checker.add_error(
                surface,
                "MISSING_KOVA_ENCODER",
                f"{rel}: missing ({kova_enum}).to_canonical_tag() method",
            )
            continue
        enc_blk = extract_balanced_braces(clean, enc_m.end() - 1)
        if enc_blk is None:
            checker.add_error(
                surface,
                "UNBALANCED_BRACES",
                f"{rel}: unbalanced braces in ({kova_enum}).to_canonical_tag()",
            )
            continue
        enc_body, _ = enc_blk
        enc_arms: dict[str, str] = {}
        enc_arm_re = re.compile(
            rf"^\s*{re.escape(kova_enum)}\.([A-Za-z0-9_]+)\s*=>\s*return\s+([A-Za-z0-9_]+)\s*$",
            re.M,
        )
        for em in enc_arm_re.finditer(enc_body):
            enc_arms[em.group(1)] = em.group(2)
        expected_enc = {v["rust"]: v["kova_const"] for v in spec["variants"]}
        if enc_arms != expected_enc:
            checker.add_error(
                surface,
                "KOVA_ENCODER_MISMATCH",
                f"{rel}: ({kova_enum}).to_canonical_tag() arms drift from manifest for {enum_name}",
                {"expected": expected_enc, "actual": enc_arms},
            )

    checker.finish_surface(
        surface,
        start_errs,
        t0,
        expected_cases=len(expected_consts) + decoders_checked * 2,
        oracle="specs/abi-manifest.json canonical_enums -> aq_pilot/core/src/canonical_tags.kova",
        metrics={
            "file": rel,
            "consts_checked": len(expected_consts),
            "decoders_checked": decoders_checked,
        },
    )


def parse_bridge_kova(
    lang_root: Path,
    manifest: dict[str, Any],
    checker: Checker,
) -> dict[str, tuple[int, list[str], str]]:
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "bridge_kova"
    rel = manifest["surfaces"]["bridge_kova"]
    path = lang_root / rel
    checker.track_file(f"lang:{rel}", path)
    parsed_exports: dict[str, tuple[int, list[str], str]] = {}

    if not path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {path}")
        checker.finish_surface(
            surface, start_errs, t0, 1, "specs/abi-manifest.json ffi_contract", {"file": rel}
        )
        return parsed_exports

    raw = path.read_text(encoding="utf-8")
    clean = strip_c_style_comments(raw)
    ffi = manifest["ffi_contract"]
    type_map: dict[str, list[str]] = ffi["kova_to_c_param_expansion"]
    prefix: str = ffi["symbol_prefix"]

    found_consts: dict[str, tuple[str, int]] = {}
    const_re = re.compile(
        r"^\s*export\s+c\s+const\s+([A-Za-z0-9_]+)\s*:\s*([A-Za-z0-9_]+)\s*=\s*([0-9][0-9_]*)\s*$",
        re.M,
    )
    for m in const_re.finditer(clean):
        cname, ctype, cval_s = m.group(1), m.group(2), m.group(3)
        if cname in found_consts:
            checker.add_error(surface, "DUP_EXPORT_CONST", f"{rel}: duplicate export c const {cname}")
        found_consts[cname] = (ctype, parse_int_literal(cval_s))

    # This source-level ABI inventory supports literal C-export constants.
    # Fail explicitly if a declaration uses a form the validator cannot
    # inventory, rather than disappearing from the comparison.
    declared_const_names = set(re.findall(r"^\s*export\s+c\s+const\s+([A-Za-z0-9_]+)\b", clean, re.M))
    unsupported_consts = sorted(declared_const_names - set(found_consts))
    if unsupported_consts:
        checker.add_error(
            surface,
            "UNSUPPORTED_EXPORT_CONST_DECL",
            f"{rel}: unsupported export c const declaration(s): {unsupported_consts}",
        )

    expected_consts: dict[str, dict[str, Any]] = ffi["export_c_consts"]
    for cname, cspec in expected_consts.items():
        if cname not in found_consts:
            checker.add_error(
                surface,
                "MISSING_EXPORT_CONST",
                f"{rel}: missing export c const {cname}",
            )
            continue
        act_t, act_v = found_consts[cname]
        if act_t != cspec["type"] or act_v != cspec["value"]:
            checker.add_error(
                surface,
                "EXPORT_CONST_MISMATCH",
                f"{rel}: export c const {cname}: {act_t} = {act_v}, "
                f"expected {cspec['type']} = {cspec['value']}",
            )
    extra_consts = sorted(set(found_consts.keys()) - set(expected_consts.keys()))
    if extra_consts:
        checker.add_error(
            surface,
            "UNTRACKED_EXPORT_CONSTS",
            f"{rel}: untracked export c const(s): {extra_consts}",
        )

    ffi_src_dir = path.parent
    # Current ABI v18 bridge is one flat library source directory. Nested
    # package modules require an explicit inventory implementation; don't
    # recursively guess which source files the compiler actually exports.
    if ffi_src_dir.name != "src":
        checker.add_error(surface, "UNSUPPORTED_BRIDGE_LAYOUT", f"expected flat bridge src directory: {rel}")
    if ffi_src_dir.is_dir():
        for other in sorted(ffi_src_dir.iterdir()):
            if other.name.startswith("."):
                continue
            if other.is_dir():
                checker.add_error(
                    surface, "UNSUPPORTED_BRIDGE_LAYOUT",
                    f"{rel}: nested module layout not inventoried: {other.name}",
                )
                continue
            if other == path or other.suffix != ".kova" or other.name.endswith(".test.kova"):
                continue
            other_clean = strip_c_style_comments(other.read_text(encoding="utf-8"))
            checker.track_file(f"lang:{other.relative_to(lang_root)}", other)
            if re.search(r"^\s*export\s+c\s+(fn|const)\b", other_clean, re.M):
                checker.add_error(
                    surface,
                    "UNTRACKED_EXPORT_FILE",
                    f"unexpected export c fn or const outside {rel}: {other.name}",
                )

    lines = raw.splitlines()
    clean_lines = clean.splitlines()
    clean_starts: list[int] = []
    cpos = 0
    for ln in clean_lines:
        clean_starts.append(cpos)
        cpos += len(ln) + 1

    def offset_to_lineno(starts: list[int], off: int) -> int:
        lo, hi = 0, len(starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if starts[mid] <= off:
                lo = mid + 1
            else:
                hi = mid - 1
        return max(0, hi)

    fn_re = re.compile(
        r"^\s*export\s+c\s+fn\s+([A-Za-z0-9_]+)\s*\(([^)]*)\)\s*([^{]*)\{",
        re.M | re.S,
    )
    requires_violations: list[dict[str, Any]] = []
    for m in fn_re.finditer(clean):
        name = m.group(1)
        params_raw = m.group(2).strip()
        ret_raw = re.sub(r"\s+", " ", m.group(3).strip()) or "void"
        start_ln = offset_to_lineno(clean_starts, m.start())
        end_ln = offset_to_lineno(clean_starts, m.end() - 1)

        if not name.startswith(prefix):
            checker.add_error(
                surface,
                "BAD_EXPORT_PREFIX",
                f"{rel}:{start_ln + 1}: export c fn '{name}' must start with '{prefix}'",
            )
        if name in parsed_exports:
            checker.add_error(
                surface,
                "DUP_EXPORT_FN",
                f"{rel}:{start_ln + 1}: duplicate export c fn '{name}'",
            )

        kova_params: list[str] = []
        c_params: list[str] = []
        if params_raw:
            for item in params_raw.split(","):
                item = item.strip()
                if not item:
                    continue
                if ":" not in item:
                    checker.add_error(
                        surface,
                        "MALFORMED_PARAM",
                        f"{rel}:{start_ln + 1}: malformed parameter '{item}' in {name}",
                    )
                    continue
                _, ptype = [x.strip() for x in item.split(":", 1)]
                ptype = re.sub(r"\s+", " ", ptype)
                kova_params.append(ptype)
                if ptype not in type_map:
                    checker.add_error(
                        surface,
                        "UNMAPPED_KOVA_PARAM_TYPE",
                        f"{rel}:{start_ln + 1}: unmapped C-ABI param type '{ptype}' in {name}",
                    )
                else:
                    c_params.extend(type_map[ptype])

        parsed_exports[name] = (len(kova_params), c_params, ret_raw)

        if ffi.get("forbid_requires_on_export_c_fn", True):
            j = start_ln - 1
            while j >= 0:
                s = lines[j].strip()
                if s.startswith("//@"):
                    if re.search(r"\brequires\b", s):
                        requires_violations.append(
                            {"fn": name, "fn_line": start_ln + 1, "requires_line": j + 1, "text": s}
                        )
                    j -= 1
                elif s.startswith("//") or s.startswith("#") or s == "":
                    j -= 1
                else:
                    break
            for k in range(start_ln, min(end_ln + 1, len(lines))):
                s = lines[k].strip()
                if "//@" in s and re.search(r"//\@[^\n]*\brequires\b", s):
                    requires_violations.append(
                        {"fn": name, "fn_line": start_ln + 1, "requires_line": k + 1, "text": s}
                    )

    for v in requires_violations:
        checker.add_error(
            surface,
            "FFI_BOUNDARY_REQUIRES",
            f"{rel}:{v['requires_line']}: forbidden //@ requires on export c fn "
            f"'{v['fn']}' (declared at line {v['fn_line']}): {v['text']}",
            v,
        )

    manifest_map = {e["name"]: e for e in ffi["exports"]}
    if len(parsed_exports) != ffi["expected_export_count"]:
        checker.add_error(
            surface,
            "BRIDGE_EXPORT_COUNT_MISMATCH",
            f"{rel}: found {len(parsed_exports)} export c fn(s), "
            f"manifest expects {ffi['expected_export_count']}",
        )
    missing_in_bridge = sorted(set(manifest_map.keys()) - set(parsed_exports.keys()))
    extra_in_bridge = sorted(set(parsed_exports.keys()) - set(manifest_map.keys()))
    if missing_in_bridge:
        checker.add_error(
            surface,
            "MISSING_BRIDGE_EXPORTS",
            f"{rel}: missing {len(missing_in_bridge)} export c fn(s) required by manifest",
            {"missing": missing_in_bridge[:20], "total_missing": len(missing_in_bridge)},
        )
    if extra_in_bridge:
        checker.add_error(
            surface,
            "EXTRA_BRIDGE_EXPORTS",
            f"{rel}: {len(extra_in_bridge)} extra export c fn(s) not declared in manifest",
            {"extra": extra_in_bridge[:20], "total_extra": len(extra_in_bridge)},
        )

    sig_mismatches = 0
    for name in sorted(set(manifest_map.keys()) & set(parsed_exports.keys())):
        me = manifest_map[name]
        k_cnt, c_params, ret_t = parsed_exports[name]
        if (
            k_cnt != me["kova_param_count"]
            or len(c_params) != me.get("c_param_count")
            or c_params != me["c_params"]
            or ret_t != me["ret"]
        ):
            sig_mismatches += 1
            checker.add_error(
                surface,
                "BRIDGE_SIGNATURE_DRIFT",
                f"{rel}: export c fn '{name}' signature differs from manifest",
                {
                    "expected": {
                        "kova_param_count": me["kova_param_count"],
                        "c_param_count": me.get("c_param_count"),
                        "c_params": me["c_params"],
                        "ret": me["ret"],
                    },
                    "actual": {
                        "kova_param_count": k_cnt,
                        "c_param_count": len(c_params),
                        "c_params": c_params,
                        "ret": ret_t,
                    },
                },
            )

    checker.finish_surface(
        surface,
        start_errs,
        t0,
        expected_cases=len(expected_consts) + ffi["expected_export_count"],
        oracle="specs/abi-manifest.json ffi_contract -> rust_bridge/kova_ffi/src/bridge.kova",
        metrics={
            "file": rel,
            "export_c_consts": len(found_consts),
            "export_c_fns": len(parsed_exports),
            "requires_violations": len(requires_violations),
            "signature_mismatches": sig_mismatches,
        },
    )
    return parsed_exports


def validate_rust_crate(
    lang_root: Path,
    manifest: dict[str, Any],
    bridge_exports: dict[str, tuple[int, list[str], str]],
    checker: Checker,
) -> None:
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "rust_crate"
    build_rel = manifest["surfaces"]["rust_crate_build_rs"]
    lib_rel = manifest["surfaces"]["rust_crate_lib_rs"]
    build_path = lang_root / build_rel
    lib_path = lang_root / lib_rel
    checker.track_file(f"lang:{build_rel}", build_path)
    checker.track_file(f"lang:{lib_rel}", lib_path)

    if not build_path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {build_path}")
    if not lib_path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {lib_path}")
    if not build_path.is_file() or not lib_path.is_file():
        checker.finish_surface(
            surface,
            start_errs,
            t0,
            1,
            "specs/abi-manifest.json ffi_contract + canonical_enums",
            {"build_rs": build_rel, "lib_rs": lib_rel},
        )
        return

    abi_ver: int = manifest["abi_version"]
    ffi = manifest["ffi_contract"]
    expected_define: str = ffi["build_rs_abi_define"]

    build_clean = strip_c_style_comments(build_path.read_text(encoding="utf-8"))
    def_matches = re.findall(
        r'const\s+EXPECTED_ABI_DEFINE\s*:\s*&str\s*=\s*"([^"]+)"\s*;',
        build_clean,
    )
    if len(def_matches) != 1:
        checker.add_error(
            surface,
            "MISSING_BUILD_ABI_DEFINE",
            f"{build_rel}: expected exactly 1 EXPECTED_ABI_DEFINE const, found {len(def_matches)}",
        )
    else:
        actual_def = def_matches[0]
        if actual_def != expected_define:
            checker.add_error(
                surface,
                "BUILD_RS_ABI_MISMATCH",
                f"{build_rel}: EXPECTED_ABI_DEFINE is {actual_def!r}, expected {expected_define!r}",
            )
        u32_m = re.search(r"UINT32_C\((\d+)\)", actual_def)
        if not u32_m or int(u32_m.group(1)) != abi_ver:
            checker.add_error(
                surface,
                "BUILD_RS_UINT32_C_MISMATCH",
                f"{build_rel}: EXPECTED_ABI_DEFINE does not contain UINT32_C({abi_ver})",
            )

    lib_clean = strip_c_style_comments(lib_path.read_text(encoding="utf-8"))
    ver_matches = re.findall(
        r"pub\s+const\s+EXPECTED_ABI_VERSION\s*:\s*u32\s*=\s*([0-9][0-9_]*)\s*;",
        lib_clean,
    )
    if len(ver_matches) != 1:
        checker.add_error(
            surface,
            "MISSING_LIB_ABI_VERSION",
            f"{lib_rel}: expected exactly 1 pub const EXPECTED_ABI_VERSION: u32, found {len(ver_matches)}",
        )
    else:
        lib_abi_ver = parse_int_literal(ver_matches[0])
        if lib_abi_ver != abi_ver:
            checker.add_error(
                surface,
                "LIB_RS_ABI_MISMATCH",
                f"{lib_rel}: EXPECTED_ABI_VERSION = {lib_abi_ver}, expected {abi_ver}",
            )

    rust_externs: dict[str, tuple[list[str], str]] = {}
    extern_re = re.compile(r'extern\s+"C"\s*\{')
    extern_blocks = 0
    fn_decl_re = re.compile(
        r"(?:pub(?:\([^)]*\))?\s+)?fn\s+([A-Za-z0-9_]+)\s*\(([^)]*)\)\s*(?:->\s*([^;]+))?;",
        re.S,
    )
    for em in extern_re.finditer(lib_clean):
        blk = extract_balanced_braces(lib_clean, em.end() - 1)
        if blk is None:
            checker.add_error(surface, "UNBALANCED_EXTERN_C", f"{lib_rel}: unbalanced extern \"C\" block")
            continue
        extern_blocks += 1
        body, _ = blk
        for fm in fn_decl_re.finditer(body):
            name = fm.group(1)
            params_raw = fm.group(2).strip()
            ret_raw = re.sub(r"\s+", " ", (fm.group(3) or "").strip()) or "void"
            if name in rust_externs:
                checker.add_error(
                    surface,
                    "DUP_EXTERN_C_FN",
                    f"{lib_rel}: duplicate extern \"C\" declaration '{name}'",
                )
            rparams: list[str] = []
            if params_raw:
                for item in params_raw.split(","):
                    item = item.strip()
                    if not item:
                        continue
                    if ":" not in item:
                        checker.add_error(
                            surface,
                            "MALFORMED_EXTERN_PARAM",
                            f"{lib_rel}: malformed extern \"C\" parameter '{item}' in '{name}'",
                        )
                        continue
                    _, ptype = [x.strip() for x in item.split(":", 1)]
                    rparams.append(re.sub(r"\s+", " ", ptype))
            rust_externs[name] = (rparams, ret_raw)

    if extern_blocks == 0:
        checker.add_error(surface, "NO_EXTERN_C_BLOCK", f"{lib_rel}: no extern \"C\" block found")

    if bridge_exports:
        missing_in_rust = sorted(set(bridge_exports.keys()) - set(rust_externs.keys()))
        extra_in_rust = sorted(set(rust_externs.keys()) - set(bridge_exports.keys()))
        if missing_in_rust:
            checker.add_error(
                surface,
                "MISSING_RUST_EXTERN_C",
                f"{lib_rel}: missing {len(missing_in_rust)} extern \"C\" symbol(s) exported by bridge.kova",
                {"missing": missing_in_rust[:20], "total_missing": len(missing_in_rust)},
            )
        if extra_in_rust:
            checker.add_error(
                surface,
                "EXTRA_RUST_EXTERN_C",
                f"{lib_rel}: {len(extra_in_rust)} extra extern \"C\" symbol(s) not exported by bridge.kova",
                {"extra": extra_in_rust[:20], "total_extra": len(extra_in_rust)},
            )
        for name in sorted(set(bridge_exports.keys()) & set(rust_externs.keys())):
            _, b_cparams, b_ret = bridge_exports[name]
            r_params, r_ret = rust_externs[name]
            if len(b_cparams) != len(r_params):
                checker.add_error(
                    surface,
                    "FFI_ARITY_MISMATCH",
                    f"{lib_rel}: extern \"C\" '{name}' has {len(r_params)} C params, "
                    f"bridge.kova expands to {len(b_cparams)}",
                    {"bridge_c_params": b_cparams, "rust_c_params": r_params},
                )
            elif b_cparams != r_params:
                checker.add_error(
                    surface,
                    "FFI_PARAM_TYPE_MISMATCH",
                    f"{lib_rel}: extern \"C\" '{name}' param types differ from bridge.kova",
                    {"bridge_c_params": b_cparams, "rust_c_params": r_params},
                )
            if b_ret != r_ret:
                checker.add_error(
                    surface,
                    "FFI_RETURN_TYPE_MISMATCH",
                    f"{lib_rel}: extern \"C\" '{name}' returns '{r_ret}', bridge.kova returns '{b_ret}'",
                )

    manifest_map = {e["name"]: e for e in ffi["exports"]}
    if len(rust_externs) != ffi["expected_export_count"]:
        checker.add_error(
            surface,
            "RUST_EXTERN_COUNT_MISMATCH",
            f"{lib_rel}: found {len(rust_externs)} extern \"C\" fn(s), "
            f"manifest expects {ffi['expected_export_count']}",
        )
    for name in sorted(set(manifest_map.keys()) & set(rust_externs.keys())):
        me = manifest_map[name]
        r_params, r_ret = rust_externs[name]
        if len(r_params) != me.get("c_param_count") or r_params != me["c_params"] or r_ret != me["ret"]:
            checker.add_error(
                surface,
                "RUST_EXTERN_MANIFEST_DRIFT",
                f"{lib_rel}: extern \"C\" '{name}' differs from manifest",
                {
                    "expected": {"c_param_count": me.get("c_param_count"), "c_params": me["c_params"], "ret": me["ret"]},
                    "actual": {"c_param_count": len(r_params), "c_params": r_params, "ret": r_ret},
                },
            )

    enums_checked = 0
    for enum_name, spec in manifest["canonical_enums"].items():
        rust_enum = spec.get("rust_crate_enum")
        if not rust_enum:
            continue
        em = re.search(
            rf"((?:#\[[^\]]+\]\s*)*)pub\s+enum\s+{re.escape(rust_enum)}\s*\{{",
            lib_clean,
        )
        if not em:
            checker.add_error(
                surface,
                "MISSING_RUST_CRATE_ENUM",
                f"{lib_rel}: missing pub enum {rust_enum} (for {enum_name})",
            )
            continue
        attrs = em.group(1)
        expected_repr = spec.get("repr", "u8")
        if not re.search(rf"#\[repr\(\s*{re.escape(expected_repr)}\s*\)\]", attrs):
            checker.add_error(
                surface,
                "MISSING_REPR_ATTR",
                f"{lib_rel}: pub enum {rust_enum} missing #[repr({expected_repr})]",
            )
        blk = extract_balanced_braces(lib_clean, em.end() - 1)
        if blk is None:
            checker.add_error(
                surface,
                "UNBALANCED_ENUM",
                f"{lib_rel}: unbalanced braces in pub enum {rust_enum}",
            )
            continue
        ebody, _ = blk
        actual_variants: dict[str, int] = {}
        for line in ebody.split(","):
            s = line.strip()
            if not s:
                continue
            vm = re.match(r"^(?:#\[[^\]]+\]\s*)*([A-Za-z0-9_]+)\s*=\s*([0-9][0-9_]*)$", s)
            if not vm:
                checker.add_error(
                    surface,
                    "IMPLICIT_OR_MALFORMED_DISCRIMINANT",
                    f"{lib_rel}: enum {rust_enum} entry '{s}' must have explicit numeric discriminant",
                )
                continue
            vname, vval = vm.group(1), parse_int_literal(vm.group(2))
            actual_variants[vname] = vval

        expected_variants = {v["rust"]: v["tag"] for v in spec["variants"]}
        if actual_variants != expected_variants:
            checker.add_error(
                surface,
                "RUST_CRATE_ENUM_MISMATCH",
                f"{lib_rel}: pub enum {rust_enum} discriminants drift from manifest ({enum_name})",
                {"expected": expected_variants, "actual": actual_variants},
            )
        enums_checked += 1

    checker.finish_surface(
        surface,
        start_errs,
        t0,
        expected_cases=ffi["expected_export_count"] + enums_checked + 2,
        oracle="bridge.kova + specs/abi-manifest.json -> rust_bridge/rust_crate/{build.rs,src/lib.rs}",
        metrics={
            "build_rs": build_rel,
            "lib_rs": lib_rel,
            "extern_c_fns": len(rust_externs),
            "rust_crate_enums_checked": enums_checked,
        },
    )


def validate_decimal_canon_kova(
    lang_root: Path,
    manifest: dict[str, Any],
    checker: Checker,
) -> None:
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "decimal_canon_kova"
    rel = manifest["surfaces"]["decimal_canon_kova"]
    path = lang_root / rel
    checker.track_file(f"lang:{rel}", path)
    if not path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {path}")
        checker.finish_surface(
            surface, start_errs, t0, 1, "specs/abi-manifest.json decimal_canon", {"file": rel}
        )
        return

    clean = strip_c_style_comments(path.read_text(encoding="utf-8"))
    dec = manifest["decimal_canon"]
    required_consts = {
        "MAX_DECIMAL_LEXEME_LEN": ("usize", dec["max_lexeme_len"]),
        "MAX_DECIMAL_EXPONENT": ("i64", dec["max_exponent"]),
        "MAX_PLAIN_INT_DIGITS": ("i64", dec["max_plain_int_digits"]),
        "DECIMAL_CANON_BUF_CAP": ("usize", dec["buf_cap"]),
    }

    found: dict[str, tuple[str, int]] = {}
    for m in re.finditer(
        r"^\s*pub\s+const\s+([A-Za-z0-9_]+)\s*:\s*([A-Za-z0-9_]+)\s*=\s*([0-9][0-9_]*)\s*$",
        clean,
        re.M,
    ):
        found[m.group(1)] = (m.group(2), parse_int_literal(m.group(3)))

    for cname, (exp_t, exp_v) in required_consts.items():
        if cname not in found:
            checker.add_error(
                surface,
                "MISSING_DECIMAL_CONST",
                f"{rel}: missing pub const {cname}: {exp_t} = {exp_v}",
            )
            continue
        act_t, act_v = found[cname]
        if act_t != exp_t or act_v != exp_v:
            checker.add_error(
                surface,
                "DECIMAL_CONST_MISMATCH",
                f"{rel}: {cname}: {act_t} = {act_v}, expected {exp_t} = {exp_v}",
            )

    legacy_len = dec["legacy_aq_main_max_len"]
    legacy_exp = dec["legacy_aq_main_max_exp"]
    if "MAX_DECIMAL_LEXEME_LEN" in found and found["MAX_DECIMAL_LEXEME_LEN"][1] < legacy_len + 16:
        checker.add_error(
            surface,
            "DECIMAL_LEN_BELOW_LEGACY_FLOOR",
            f"{rel}: MAX_DECIMAL_LEXEME_LEN ({found['MAX_DECIMAL_LEXEME_LEN'][1]}) "
            f"< {legacy_len + 16} (legacy_aq_main_max_len + 16)",
        )
    if "MAX_DECIMAL_EXPONENT" in found and found["MAX_DECIMAL_EXPONENT"][1] < legacy_exp + legacy_len:
        checker.add_error(
            surface,
            "DECIMAL_EXP_BELOW_LEGACY_FLOOR",
            f"{rel}: MAX_DECIMAL_EXPONENT ({found['MAX_DECIMAL_EXPONENT'][1]}) "
            f"< {legacy_exp + legacy_len} (legacy_aq_main_max_exp + legacy_aq_main_max_len)",
        )

    checker.finish_surface(
        surface,
        start_errs,
        t0,
        expected_cases=len(required_consts),
        oracle="specs/abi-manifest.json decimal_canon -> libs/json_guard/src/decimal_canon.kova",
        metrics={
            "file": rel,
            "consts_checked": len(required_consts),
            "observed": {k: v[1] for k, v in found.items() if k in required_consts},
        },
    )


def validate_aq_root(
    aq_root: Path,
    manifest: dict[str, Any],
    checker: Checker,
) -> None:
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "aq_core_bridge"
    if not aq_root.is_dir():
        checker.add_error(surface, "MISSING_AQ_ROOT", f"--aq-root directory not found: {aq_root}")
        checker.finish_surface(
            surface,
            start_errs,
            t0,
            1,
            "specs/abi-manifest.json -> aq-core kova_bridge + json_numbers.rs",
            {"aq_root": str(aq_root)},
        )
        return

    ct_rel = manifest["surfaces"]["aq_core_canonical_tags_rs"]
    kb_rel = manifest["surfaces"]["aq_core_kova_bridge_dir"]
    jn_rel = manifest["surfaces"]["aq_core_json_numbers_rs"]
    ct_path = aq_root / ct_rel
    kb_dir = aq_root / kb_rel
    jn_path = aq_root / jn_rel
    checker.track_file(f"aq:{ct_rel}", ct_path)
    checker.track_file(f"aq:{jn_rel}", jn_path)

    codecs_checked = 0
    batch_files_scanned = 0
    stale_table_hits = 0

    if not ct_path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {ct_path}")
    else:
        ct_clean = strip_c_style_comments(ct_path.read_text(encoding="utf-8"))
        for enum_name, spec in manifest["canonical_enums"].items():
            aq_enum = spec.get("aq_core_enum")
            aq_codecs = spec.get("aq_core_codecs", [])
            if not aq_enum or not aq_codecs:
                continue
            expected_by_variant = {v["rust"]: v["tag"] for v in spec["variants"]}
            expected_by_tag = {v["tag"]: v["rust"] for v in spec["variants"]}
            bridge_enum = spec.get("rust_crate_enum")

            for fn_name in aq_codecs:
                fm = re.search(rf"fn\s+{re.escape(fn_name)}\s*\([^)]*\)[^{{]*\{{", ct_clean)
                if not fm:
                    checker.add_error(
                        surface,
                        "MISSING_AQ_CODEC",
                        f"{ct_rel}: missing codec function {fn_name} for {enum_name}",
                    )
                    continue
                blk = extract_balanced_braces(ct_clean, fm.end() - 1)
                if blk is None:
                    checker.add_error(
                        surface,
                        "UNBALANCED_AQ_CODEC",
                        f"{ct_rel}: unbalanced braces in {fn_name}",
                    )
                    continue
                body, _ = blk
                codecs_checked += 1

                if fn_name.startswith("encode_"):
                    actual_enc: dict[str, int] = {}
                    arm_re = re.compile(
                        rf"(?<![A-Za-z0-9_]){re.escape(aq_enum)}::([A-Za-z0-9_]+)\s*=>\s*([0-9][0-9_]*)\s*,?"
                    )
                    for am in arm_re.finditer(body):
                        vname, vtag = am.group(1), parse_int_literal(am.group(2))
                        if vname in actual_enc:
                            checker.add_error(
                                surface,
                                "DUP_AQ_CODEC_ARM",
                                f"{ct_rel}: duplicate arm {aq_enum}::{vname} in {fn_name}",
                            )
                        actual_enc[vname] = vtag
                    if actual_enc != expected_by_variant:
                        checker.add_error(
                            surface,
                            "AQ_ENCODE_TAG_MISMATCH",
                            f"{ct_rel}: {fn_name} discriminants drift from manifest ({enum_name})",
                            {"expected": expected_by_variant, "actual": actual_enc},
                        )

                elif fn_name.startswith("decode_"):
                    actual_dec: dict[int, str] = {}
                    arm_re = re.compile(
                        rf"(?<![A-Za-z0-9_])([0-9][0-9_]*)\s*=>\s*Some\(\s*{re.escape(aq_enum)}::([A-Za-z0-9_]+)\s*\)"
                    )
                    for am in arm_re.finditer(body):
                        vtag, vname = parse_int_literal(am.group(1)), am.group(2)
                        if vtag in actual_dec:
                            checker.add_error(
                                surface,
                                "DUP_AQ_DECODE_ARM",
                                f"{ct_rel}: duplicate tag arm {vtag} in {fn_name}",
                            )
                        actual_dec[vtag] = vname
                    if actual_dec != expected_by_tag:
                        checker.add_error(
                            surface,
                            "AQ_DECODE_TAG_MISMATCH",
                            f"{ct_rel}: {fn_name} discriminants drift from manifest ({enum_name})",
                            {"expected": expected_by_tag, "actual": actual_dec},
                        )
                    defaults = re.findall(r"^\s*_\s*=>\s*([^\r\n]+)$", body, re.M)
                    if [d.strip().removesuffix(",").rstrip() for d in defaults] != ["None"]:
                        checker.add_error(
                            surface,
                            "AQ_DECODER_DEFAULT_MISMATCH",
                            f"{ct_rel}: {fn_name} must have one wildcard arm returning None",
                        )

                elif fn_name.startswith("to_bridge_") and bridge_enum:
                    actual_map: dict[str, str] = {}
                    arm_re = re.compile(
                        rf"(?<![A-Za-z0-9_]){re.escape(aq_enum)}::([A-Za-z0-9_]+)\s*=>\s*"
                        rf"(?:aq_kova_bridge::)?{re.escape(bridge_enum)}::([A-Za-z0-9_]+)"
                    )
                    for am in arm_re.finditer(body):
                        actual_map[am.group(1)] = am.group(2)
                    expected_map = {v["rust"]: v["rust"] for v in spec["variants"]}
                    if actual_map != expected_map:
                        checker.add_error(
                            surface,
                            "AQ_BRIDGE_ENUM_MAP_MISMATCH",
                            f"{ct_rel}: {fn_name} variant mapping drifts from manifest ({enum_name})",
                            {"expected": expected_map, "actual": actual_map},
                        )

    if not kb_dir.is_dir():
        checker.add_error(surface, "MISSING_DIR", f"missing directory: {kb_dir}")
    else:
        guarded = manifest.get("aq_core_hygiene", {}).get(
            "guarded_enums",
            ["ScopeKind", "WakeSource", "TicketActivity", "TroubleKind", "NeedsWord"],
        )
        enum_alt = "|".join(re.escape(g) for g in guarded)
        pat_enum_to_int = re.compile(
            rf"(?<![A-Za-z0-9_])({enum_alt})::([A-Za-z0-9_]+)(?:\s*\([^)]*\)|\s*\{{[^}}]*\}})?\s*=>\s*([0-9][0-9_]*)\b"
        )
        pat_int_to_enum = re.compile(
            rf"\b([0-9][0-9_]*)\s*=>\s*(?:Some\(\s*)?(?<![A-Za-z0-9_])({enum_alt})::([A-Za-z0-9_]+)"
        )
        pat_as_u8 = re.compile(
            rf"(?<![A-Za-z0-9_])({enum_alt})::([A-Za-z0-9_]+)\s+as\s+u8\b"
        )

        scan_files = sorted(
            p
            for p in kb_dir.glob("*.rs")
            if p.name.startswith("batch") or p.name == "policy.rs"
        )
        for rs_file in scan_files:
            batch_files_scanned += 1
            checker.track_file(f"aq:{kb_rel}/{rs_file.name}", rs_file)
            rs_clean = strip_c_style_comments(rs_file.read_text(encoding="utf-8"))
            for pat, kind in (
                (pat_enum_to_int, "enum_to_int"),
                (pat_int_to_enum, "int_to_enum"),
                (pat_as_u8, "enum_as_u8"),
            ):
                for hm in pat.finditer(rs_clean):
                    stale_table_hits += 1
                    lineno = rs_clean.count("\n", 0, hm.start()) + 1
                    checker.add_error(
                        surface,
                        "STALE_LOCAL_MAGIC_TAG_TABLE",
                        f"{kb_rel}/{rs_file.name}:{lineno}: forbidden local magic-number tag "
                        f"mapping ({kind}): '{hm.group(0).strip()}' (must use canonical_tags.rs)",
                    )

    if not jn_path.is_file():
        checker.add_error(surface, "MISSING_FILE", f"missing file: {jn_path}")
    else:
        jn_clean = strip_c_style_comments(jn_path.read_text(encoding="utf-8"))
        dec = manifest["decimal_canon"]
        expected_jn = {
            "MAX_DECIMAL_LEXEME_LEN": dec["max_lexeme_len"],
            "MAX_DECIMAL_EXPONENT": dec["max_exponent"],
            "MAX_PLAIN_INT_DIGITS": dec["max_plain_int_digits"],
        }
        found_jn: dict[str, int] = {}
        for m in re.finditer(
            r"^\s*(?:pub(?:\([^)]*\))?\s+)?const\s+([A-Za-z0-9_]+)\s*:\s*[A-Za-z0-9_]+\s*=\s*([0-9][0-9_]*)\s*;",
            jn_clean,
            re.M,
        ):
            found_jn[m.group(1)] = parse_int_literal(m.group(2))
        for cname, exp_v in expected_jn.items():
            if cname not in found_jn:
                checker.add_error(
                    surface,
                    "MISSING_AQ_DECIMAL_CONST",
                    f"{jn_rel}: missing const {cname} = {exp_v}",
                )
            elif found_jn[cname] != exp_v:
                checker.add_error(
                    surface,
                    "AQ_DECIMAL_CONST_MISMATCH",
                    f"{jn_rel}: {cname} = {found_jn[cname]}, expected {exp_v}",
                )

    checker.finish_surface(
        surface,
        start_errs,
        t0,
        expected_cases=codecs_checked + batch_files_scanned + 3,
        oracle="specs/abi-manifest.json -> aq-core canonical_tags.rs + batch*.rs + json_numbers.rs",
        metrics={
            "aq_root": str(aq_root),
            "codecs_checked": codecs_checked,
            "batch_files_scanned": batch_files_scanned,
            "stale_table_hits": stale_table_hits,
            "json_numbers_checked": jn_path.is_file(),
        },
    )


def reference_git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), *args],
        capture_output=True,
        timeout=15,
        check=True,
    )


def validate_pinned_aq_root(
    aq_root: Path | None,
    expected_rev: str | None,
    manifest: dict[str, Any],
    checker: Checker,
    snapshot_root: Path,
    receipt: dict[str, Any],
) -> None:
    """Validate the explicitly selected clean reference via immutable Git objects."""
    t0 = time.perf_counter()
    start_errs = len(checker.errors)
    surface = "aq_core_bridge"
    if aq_root is None or not aq_root.is_dir():
        checker.add_error(surface, "MISSING_AQ_ROOT", "pinned reference requires an existing --aq-root")
    if expected_rev is None or not HEX40_RE.fullmatch(expected_rev):
        checker.add_error(surface, "MISSING_OR_INVALID_AQ_REV", "pinned reference requires --aq-rev <full Git SHA>")
    if len(checker.errors) == start_errs:
        assert aq_root is not None and expected_rev is not None
        try:
            top = Path(reference_git(aq_root, "rev-parse", "--show-toplevel").stdout.decode().strip()).resolve()
            if top != aq_root:
                checker.add_error(surface, "AQ_REFERENCE_ROOT_MISMATCH", "--aq-root must identify the Git checkout root")
            sha = reference_git(aq_root, "rev-parse", "HEAD").stdout.decode().strip().lower()
            dirty = bool(reference_git(aq_root, "status", "--porcelain", "--untracked-files=all").stdout)
            receipt["git_sha"] = sha
            receipt["dirty"] = dirty
            if sha != expected_rev:
                checker.add_error(surface, "AQ_REFERENCE_REV_MISMATCH", f"expected AQ {expected_rev}, observed {sha}")
            if dirty:
                checker.add_error(surface, "AQ_REFERENCE_DIRTY", "pinned cross-repo reference requires a clean checkout")
            if len(checker.errors) == start_errs:
                # Read only the needed reference files directly from the
                # requested revision, never mutable live source bytes. Limit
                # extraction to ordinary files at the requested paths.
                rels = manifest["surfaces"]
                paths = sorted({rels["aq_core_kova_bridge_dir"], rels["aq_core_json_numbers_rs"], rels["aq_core_canonical_tags_rs"]})
                paths = [p for p in paths if not any(p.startswith(other + "/") for other in paths if p != other)]
                if any(Path(p).is_absolute() or ".." in Path(p).parts for p in paths):
                    raise ValueError("reference manifest paths must be checkout-relative")
                archive = reference_git(aq_root, "archive", "--format=tar", expected_rev, "--", *paths).stdout
                with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tf:
                    for member in tf:
                        if member.isdir():
                            continue
                        rel = Path(member.name)
                        if not member.isfile() or rel.is_absolute() or ".." in rel.parts:
                            raise ValueError(f"unsupported reference archive entry: {member.name}")
                        if not any(member.name == p or member.name.startswith(p + "/") for p in paths):
                            raise ValueError(f"unexpected reference archive entry: {member.name}")
                        data = tf.extractfile(member)
                        if data is None:
                            raise ValueError(f"missing reference archive bytes: {member.name}")
                        dst = snapshot_root / rel
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(data.read())
                # Report the real selected checkout path, but compare the
                # immutable committed files in the private snapshot.
                try:
                    validate_aq_root(snapshot_root, manifest, checker)
                finally:
                    for check in checker.checks:
                        if check["id"] == surface:
                            check["metrics"]["aq_root"] = receipt["path"]
                return
        except (OSError, ValueError, TypeError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
            checker.add_error(surface, "AQ_REFERENCE_UNAVAILABLE", f"{type(exc).__name__}: {exc}")
    checker.finish_surface(surface, start_errs, t0, 1, SCHEMA_MANIFEST, {"aq_root": receipt["path"]})


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Validate specs/abi-manifest.json against Kova, Rust bridge, and optional aq-core surfaces.",
    )
    p.add_argument(
        "--lang-root",
        type=Path,
        default=None,
        help="Path to lang repo root (default: parent directory of scripts/)",
    )
    p.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Path to abi-manifest.json (default: <lang-root>/specs/abi-manifest.json)",
    )
    p.add_argument(
        "--aq-root",
        type=Path,
        default=None,
        help="Explicit path to AgentsQuarters checkout or comparison fixture; never auto-selected",
    )
    p.add_argument(
        "--aq-rev",
        type=str,
        default=None,
        help="Full Git SHA of the clean AQ reference at --aq-root (requires pinned parity)",
    )
    p.add_argument(
        "--reference-required",
        action="store_true",
        help="Require --aq-root and --aq-rev; no local-only or unpinned reference pass",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable kova-evidence-v1 JSON summary to stdout",
    )
    p.add_argument(
        "--evidence-out",
        type=Path,
        default=None,
        help="Write kova-evidence-v1 JSON report to this path",
    )
    p.add_argument(
        "--fail-at-end",
        action="store_true",
        help="Run all surface checks and report all failures instead of stopping at the first failing surface",
    )
    return p


def write_evidence_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    t0 = time.perf_counter()
    args = build_arg_parser().parse_args(argv)

    lang_root = (
        args.lang_root.resolve()
        if args.lang_root is not None
        else SCRIPT_LANG_ROOT
    )
    manifest_path = (
        args.manifest.resolve()
        if args.manifest is not None
        else (lang_root / "specs" / "abi-manifest.json")
    )
    aq_root = args.aq_root.resolve() if args.aq_root is not None else None
    expected_aq_rev = args.aq_rev.lower() if args.aq_rev is not None else None
    pinned_reference = args.reference_required or expected_aq_rev is not None
    reference_requested = pinned_reference or aq_root is not None
    abi_scope = "cross_repo" if pinned_reference else "comparison" if aq_root is not None else "local"
    reference: dict[str, Any] | None = None
    if reference_requested:
        reference = {
            "path": str(aq_root) if aq_root is not None else None,
            "expected_sha": expected_aq_rev,
            "git_sha": None,
            "dirty": None,
            "status": "failed",
        }

    manifest: dict[str, Any] | None = None
    manifest_sha: str | None = None
    if manifest_path.is_file():
        manifest_sha = sha256_file(manifest_path)

    checker = Checker(fail_at_end=args.fail_at_end, manifest_sha=manifest_sha)
    checker.track_file("manifest:abi-manifest.json", manifest_path)

    required_checks = [
        "manifest_self",
        "canonical_tags_kova",
        "bridge_kova",
        "rust_crate",
        "decimal_canon_kova",
    ]
    if reference_requested:
        required_checks.append("aq_core_bridge")

    if not manifest_path.is_file():
        t_load = time.perf_counter()
        checker.add_error("manifest_load", "MISSING_MANIFEST", f"manifest not found: {manifest_path}")
        checker.checks.append(
            {
                "id": "manifest_load",
                "surface": "manifest_load",
                "status": "fail",
                "ok": False,
                "duration_ms": round((time.perf_counter() - t_load) * 1000.0, 3),
                "expected_cases": 1,
                "actual_cases": 0,
                "oracle": "specs/abi-manifest.json",
                "requires_binary": False,
                "requires_artifact": False,
                "binary_sha256": None,
                "artifact_sha256": None,
                "diagnostics": [f"MISSING_MANIFEST: manifest not found: {manifest_path}"],
                "error_count": 1,
                "metrics": {"file": str(manifest_path)},
            }
        )
    else:
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("ABI manifest must be a JSON object")
            manifest = loaded
        except (OSError, ValueError) as exc:
            t_load = time.perf_counter()
            checker.add_error("manifest_load", "INVALID_MANIFEST_JSON", f"failed to parse manifest: {exc}")
            checker.checks.append(
                {
                    "id": "manifest_load",
                    "surface": "manifest_load",
                    "status": "fail",
                    "ok": False,
                    "duration_ms": round((time.perf_counter() - t_load) * 1000.0, 3),
                    "expected_cases": 1,
                    "actual_cases": 0,
                    "oracle": "specs/abi-manifest.json",
                    "requires_binary": False,
                    "requires_artifact": False,
                    "binary_sha256": None,
                    "artifact_sha256": manifest_sha,
                    "diagnostics": [f"INVALID_MANIFEST_JSON: failed to parse manifest: {exc}"],
                    "error_count": 1,
                    "metrics": {"file": str(manifest_path)},
                }
            )

    reference_snapshot: tempfile.TemporaryDirectory[str] | None = None
    try:
        if manifest is not None:
            try:
                run_surface(checker, "manifest_self", validate_manifest_self, manifest, checker)
                run_surface(checker, "canonical_tags_kova", validate_canonical_tags_kova, lang_root, manifest, checker)
                bridge_exports = run_surface(checker, "bridge_kova", parse_bridge_kova, lang_root, manifest, checker)
                run_surface(checker, "rust_crate", validate_rust_crate, lang_root, manifest, bridge_exports or {}, checker)
                run_surface(checker, "decimal_canon_kova", validate_decimal_canon_kova, lang_root, manifest, checker)
                if pinned_reference:
                    assert reference is not None
                    reference_snapshot = tempfile.TemporaryDirectory(prefix="abi_pinned_reference.")
                    run_surface(
                        checker, "aq_core_bridge", validate_pinned_aq_root,
                        aq_root, expected_aq_rev, manifest, checker,
                        Path(reference_snapshot.name), reference,
                    )
                elif aq_root is not None:
                    run_surface(checker, "aq_core_bridge", validate_aq_root, aq_root, manifest, checker)
            except ValidationAbort:
                pass

        # Include the bytes checked from the reference snapshot in the digest
        # before deleting it. Local-only mode never creates that snapshot.
        source_digest = compute_surfaces_source_digest(checker.inspected_files)
    finally:
        if reference_snapshot is not None:
            reference_snapshot.cleanup()

    git_sha, dirty = collect_git_metadata(lang_root)
    tool_versions, tool_digests, tool_paths = collect_tool_metadata()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    by_id = {c["id"]: c for c in checker.checks}
    all_req_pass = all(rid in by_id and by_id[rid]["status"] == "pass" for rid in required_checks)
    ok = len(checker.errors) == 0 and all_req_pass
    overall_status = "pass" if ok else "fail"
    reference_status = "not_checked"
    if reference is not None:
        if by_id.get("aq_core_bridge", {}).get("status") == "pass":
            reference_status = "verified" if pinned_reference else "checked_unpinned"
        else:
            reference_status = "failed"
        reference["status"] = reference_status

    totals: dict[str, Any] = {
        "abi_version": manifest.get("abi_version") if manifest else None,
        "surfaces_checked": len(checker.checks),
        "surfaces_passed": sum(1 for c in checker.checks if c["ok"]),
        "error_count": len(checker.errors),
        "fail_at_end": args.fail_at_end,
        "abi_scope": abi_scope,
        "reference_status": reference_status,
    }
    if manifest is not None:
        enums = manifest.get("canonical_enums", {})
        if isinstance(enums, dict):
            totals["canonical_enums"] = len(enums)
            totals["canonical_enum_variants"] = sum(len(e["variants"]) for e in enums.values() if isinstance(e, dict) and isinstance(e.get("variants"), list))
            totals["canonical_enum_sentinels"] = sum(len(e["sentinels"]) for e in enums.values() if isinstance(e, dict) and isinstance(e.get("sentinels"), list))
        ffi_contract = manifest.get("ffi_contract")
        if isinstance(ffi_contract, dict):
            totals["expected_exports"] = ffi_contract.get("expected_export_count")

    evidence: dict[str, Any] = {
        "schema": SCHEMA_EVIDENCE,
        "mode": "assurance",
        "git_sha": git_sha,
        "dirty": dirty,
        "source_digest": source_digest,
        "target": detect_target(),
        "tool_versions": tool_versions,
        "tool_digests": tool_digests,
        "tool_paths": tool_paths,
        "compiler_used_for_validation": False,
        "abi_scope": abi_scope,
        "reference_status": reference_status,
        "reference": reference,
        "required_checks": required_checks,
        "checks": checker.checks,
        "overall_status": overall_status,
        "pillar": "pillar5-abi-manifest",
        "check_id": "abi-manifest-validator",
        "ok": ok,
        "status": overall_status,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_ms": elapsed_ms,
        "inputs": {
            "lang_root": str(lang_root),
            "manifest": str(manifest_path),
            "manifest_sha256": manifest_sha,
            "aq_root": str(aq_root) if aq_root is not None else None,
            "aq_rev": expected_aq_rev,
        },
        "summary": totals,
        "errors": checker.errors,
    }

    if args.evidence_out is not None:
        write_evidence_atomic(args.evidence_out, evidence)

    if args.json:
        print(json.dumps(evidence, indent=2))
    else:
        status_word = "PASS" if ok else "FAIL"
        print(
            f"{status_word} [abi-manifest v{totals['abi_version']} {abi_scope}; reference={reference_status}]: "
            f"{totals['surfaces_passed']}/{totals['surfaces_checked']} surfaces, "
            f"{totals.get('canonical_enums', 0)} enums "
            f"({totals.get('canonical_enum_variants', 0)} variants, "
            f"{totals.get('canonical_enum_sentinels', 0)} sentinels), "
            f"{totals.get('expected_exports', 0)} FFI exports, "
            f"{totals['error_count']} errors ({elapsed_ms:.2f} ms)"
        )
        for err in checker.errors:
            print(f"  ERROR [{err['surface']}::{err['code']}]: {err['message']}", file=sys.stderr)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
