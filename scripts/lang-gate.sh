#!/usr/bin/env bash
# Unified Developer & Agent Gate CLI for the Kova + kprove + kova_proved + Quint + m3_prof stack.
#
# Tiers:
#   --fast       Tier 0 daily loop (0 ms SMT overhead by default; add --with-proof for warm kprove)
#   --pr         Tier 1 pre-commit/PR gate (sanitized tests + kprove --audit-callers + Quint manifest)
#   --deep       Tier 2 pre-merge/certification gate (sanitize + release tests + dual-solver kprove cert
#                + kova_proved --release build + optional m3_prof --audit-fn + Quint manifest)
#   --assurance  Opt-in Assurance Layer gate (numeric oracle + ABI manifest + warm/cold matrix
#                + Quint model and executable replay + domain property checks, Evidence v1)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LANG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

exec python3 - "$LANG_ROOT" "$@" <<'PY'
import time

T_GATE_START = time.monotonic()

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


USAGE = """\
Usage: scripts/lang-gate.sh [--fast | --pr | --deep | --assurance] [OPTIONS]

Tiers (mutually exclusive; default: --fast):
  --fast                     Tier 0 daily loop: kova-tia.py --run (when changed files given)
                             or kova test; 0 ms SMT overhead unless --with-proof is set
  --pr                       Tier 1 pre-commit/PR gate: sanitized tests + kprove --audit-callers
                             + quint-cached.sh --manifest (unless --no-quint); --fail-at-end on
  --deep                     Tier 2 certification gate: kova test --sanitize + kova test --release
                             + kprove --solver=both --emit-proof-cert + kova_proved build --release
                             (if fn main / export c) + optional m3_prof audit + Quint manifest;
                             --fail-at-end on
  --assurance                Opt-in Assurance Layer tier: runs all required assurance checks with
                             --fail-at-end (missing checks fail closed as infrastructure_error) and
                             constructs a unified kova-evidence-v1 report

Options:
  --package <dir>            Target Kova package directory (default: aq_pilot/core)
  --changed <csv>            Comma-separated changed file paths (repeatable)
  --changed-from-git [<ref>] Discover changed + untracked files via git diff [<ref>]
  --with-proof               In --fast mode, also run warm kprove --package [--affected=...]
  --no-cache                 Bypass caches across requested compiler/proof/model/property runs;
                             Assurance warm/cold matrix intentionally retains its warm comparison.
                             ABI and executable replay have no compilation-cache toggle.
  --no-quint                 Skip quint-cached.sh --manifest in --pr and --deep
  --no-proved                Skip kova_proved build --release in --deep
  --cert-out <path>          Write --deep proof certificate to <path> (default: temp file)
  --audit-fn <substr>        Run m3_prof.py audit on built Mach-O artifact in --deep (repeatable)
  --fail-at-end              Run all independent checks in one pass before exiting non-zero
                             (default ON in --pr, --deep, --assurance; opt-in in --fast)
  --fail-fast                Abort on the first failing check (default in --fast)
  --evidence-out <path>      Emit and validate a kova-evidence-v1 JSON report at <path>
  --require-clean            Reject dirty git working trees when validating --evidence-out
  --allow-dirty              Explicitly allow a stable dirty input snapshot for evidence
  --assurance-timeout <sec>  Bound each Assurance model/pillar subprocess (default 900 seconds)
  --assurance-jobs <1|2>     Opt-in parallel Assurance steps; default 1, fail-at-end only.
                             With 2 jobs, WARM_COLD_MATRIX_JOBS must be unset or 1.
  --aq-root <dir>            --assurance: explicitly select external Rust AQ reference checkout
  --aq-rev <full-sha>        --assurance: expected clean revision of that reference (required with --aq-root)
  --dry-run                  Print planned gate steps without executing commands
  --json                     Emit machine-readable JSON summary to stdout
  -h, --help                 Show this help message
"""


def fail_usage(msg: str, json_mode: bool = False) -> None:
    if json_mode:
        print(json.dumps({"ok": False, "error": msg, "exit_code": 2}, indent=2))
    else:
        sys.stderr.write(f"ERROR: {msg}\n")
    sys.exit(2)


def parse_args(argv: list[str]) -> dict:
    cfg = {
        "tier": None,
        "package": "aq_pilot/core",
        "changed": [],
        "changed_from_git": False,
        "git_ref": None,
        "with_proof": False,
        "no_cache": False,
        "no_quint": False,
        "no_proved": False,
        "cert_out": None,
        "audit_fns": [],
        "fail_at_end": None,
        "evidence_out": None,
        "require_clean": False,
        "allow_dirty": False,
        "aq_root": None,
        "aq_rev": None,
        "assurance_timeout": None,
        "assurance_jobs": None,
        "warm_cold_matrix_jobs": None,
        "dry_run": False,
        "json": False,
    }
    json_hint = "--json" in argv
    i = 0
    n = len(argv)
    while i < n:
        arg = argv[i]
        if arg in ("-h", "--help"):
            print(USAGE, end="")
            sys.exit(0)
        elif arg in ("--fast", "--pr", "--deep", "--assurance"):
            t = arg[2:]
            if cfg["tier"] is not None and cfg["tier"] != t:
                fail_usage(
                    f"conflicting tier flags: --{cfg['tier']} and --{t}",
                    json_hint,
                )
            cfg["tier"] = t
        elif arg == "--package":
            if i + 1 >= n:
                fail_usage("--package requires a directory argument", json_hint)
            i += 1
            cfg["package"] = argv[i]
        elif arg.startswith("--package="):
            cfg["package"] = arg.split("=", 1)[1]
        elif arg == "--changed":
            if i + 1 >= n:
                fail_usage("--changed requires a value", json_hint)
            i += 1
            cfg["changed"].append(argv[i])
        elif arg.startswith("--changed="):
            cfg["changed"].append(arg.split("=", 1)[1])
        elif arg == "--changed-from-git":
            cfg["changed_from_git"] = True
            if i + 1 < n and not argv[i + 1].startswith("-"):
                i += 1
                cfg["git_ref"] = argv[i]
        elif arg.startswith("--changed-from-git="):
            cfg["changed_from_git"] = True
            ref = arg.split("=", 1)[1]
            cfg["git_ref"] = ref if ref else None
        elif arg == "--with-proof":
            cfg["with_proof"] = True
        elif arg == "--no-cache":
            cfg["no_cache"] = True
        elif arg == "--no-quint":
            cfg["no_quint"] = True
        elif arg == "--no-proved":
            cfg["no_proved"] = True
        elif arg == "--cert-out":
            if i + 1 >= n:
                fail_usage("--cert-out requires a file path", json_hint)
            i += 1
            cfg["cert_out"] = argv[i]
        elif arg.startswith("--cert-out="):
            cfg["cert_out"] = arg.split("=", 1)[1]
        elif arg == "--audit-fn":
            if i + 1 >= n:
                fail_usage("--audit-fn requires a symbol substring", json_hint)
            i += 1
            cfg["audit_fns"].append(argv[i])
        elif arg.startswith("--audit-fn="):
            cfg["audit_fns"].append(arg.split("=", 1)[1])
        elif arg == "--fail-at-end":
            if cfg["fail_at_end"] is False:
                fail_usage("conflicting flags: --fail-fast and --fail-at-end", json_hint)
            cfg["fail_at_end"] = True
        elif arg == "--fail-fast":
            if cfg["fail_at_end"] is True:
                fail_usage("conflicting flags: --fail-at-end and --fail-fast", json_hint)
            cfg["fail_at_end"] = False
        elif arg == "--evidence-out":
            if i + 1 >= n:
                fail_usage("--evidence-out requires a file path", json_hint)
            i += 1
            val = argv[i].strip()
            if not val:
                fail_usage("--evidence-out requires a non-empty file path", json_hint)
            cfg["evidence_out"] = val
        elif arg.startswith("--evidence-out="):
            val = arg.split("=", 1)[1].strip()
            if not val:
                fail_usage("--evidence-out requires a non-empty file path", json_hint)
            cfg["evidence_out"] = val
        elif arg == "--require-clean":
            if cfg["allow_dirty"]:
                fail_usage("conflicting flags: --allow-dirty and --require-clean", json_hint)
            cfg["require_clean"] = True
        elif arg == "--allow-dirty":
            if cfg["require_clean"]:
                fail_usage("conflicting flags: --require-clean and --allow-dirty", json_hint)
            cfg["allow_dirty"] = True
        elif arg == "--assurance-timeout" or arg.startswith("--assurance-timeout="):
            if arg == "--assurance-timeout":
                if i + 1 >= n:
                    fail_usage("--assurance-timeout requires seconds", json_hint)
                i += 1
                value = argv[i]
            else:
                value = arg.split("=", 1)[1]
            if not re.fullmatch(r"[1-9][0-9]{0,4}", value) or int(value) > 86400:
                fail_usage("--assurance-timeout must be an integer from 1 to 86400 seconds", json_hint)
            cfg["assurance_timeout"] = int(value)
        elif arg == "--assurance-jobs" or arg.startswith("--assurance-jobs="):
            if arg == "--assurance-jobs":
                if i + 1 >= n:
                    fail_usage("--assurance-jobs requires 1 or 2", json_hint)
                i += 1
                value = argv[i]
            else:
                value = arg.split("=", 1)[1]
            if value not in ("1", "2"):
                fail_usage("--assurance-jobs must be 1 or 2", json_hint)
            cfg["assurance_jobs"] = int(value)
        elif arg in ("--aq-root", "--aq-rev"):
            if i + 1 >= n or argv[i + 1].startswith("--"):
                fail_usage(f"{arg} requires a value", json_hint)
            i += 1
            cfg[arg[2:].replace("-", "_")] = argv[i]
        elif arg.startswith(("--aq-root=", "--aq-rev=")):
            flag, value = arg.split("=", 1)
            cfg[flag[2:].replace("-", "_")] = value
        elif arg == "--dry-run":
            cfg["dry_run"] = True
        elif arg == "--json":
            cfg["json"] = True
        else:
            fail_usage(f"unknown option: {arg}", json_hint)
        i += 1

    if cfg["tier"] is None:
        cfg["tier"] = "fast"
    if cfg["assurance_timeout"] is not None and cfg["tier"] != "assurance":
        fail_usage("--assurance-timeout is only supported in --assurance", json_hint)
    if cfg["aq_root"] is not None or cfg["aq_rev"] is not None:
        if cfg["tier"] != "assurance" or not cfg["aq_root"] or not re.fullmatch(r"[0-9a-f]{40}", cfg["aq_rev"] or ""):
            fail_usage("--aq-root and --aq-rev (full immutable SHA) are required together in --assurance", json_hint)
        cfg["aq_root"] = str(Path(cfg["aq_root"]).resolve())
    if cfg["fail_at_end"] is None:
        cfg["fail_at_end"] = cfg["tier"] in ("pr", "deep", "assurance")
    if cfg["assurance_jobs"] is not None and cfg["tier"] != "assurance":
        fail_usage("--assurance-jobs is only supported in --assurance", json_hint)
    if cfg["tier"] == "assurance":
        matrix_jobs = os.environ.get("WARM_COLD_MATRIX_JOBS") or "1"
        if matrix_jobs not in ("1", "2", "3", "4"):
            fail_usage("WARM_COLD_MATRIX_JOBS must be 1..4", json_hint)
        cfg["warm_cold_matrix_jobs"] = int(matrix_jobs)
    if cfg["assurance_jobs"] == 2:
        if not cfg["fail_at_end"]:
            fail_usage("--assurance-jobs=2 requires fail-at-end", json_hint)
        if cfg["warm_cold_matrix_jobs"] != 1:
            fail_usage("--assurance-jobs=2 requires WARM_COLD_MATRIX_JOBS=1 (or unset); nested parallelism is not supported", json_hint)
    return cfg


def resolve_package_dir(raw_pkg: str, lang_root: Path, json_mode: bool) -> Path:
    candidates = [Path(raw_pkg)]
    if not Path(raw_pkg).is_absolute():
        candidates.append(lang_root / raw_pkg)
    for cand in candidates:
        if cand.is_dir() and (cand / "kova.toml").is_file():
            return cand.resolve()
    fail_usage(
        f"Kova package directory with kova.toml not found: {raw_pkg}",
        json_mode,
    )
    raise AssertionError("unreachable")


def package_has_buildable_entry(pkg_dir: Path) -> bool:
    search_roots = [pkg_dir / "src", pkg_dir / "cmd"]
    main_re = re.compile(r"^\s*(?:pub\s+)?fn\s+main\s*\(", re.MULTILINE)
    export_re = re.compile(r"^\s*export\s+c\s+fn\b", re.MULTILINE)
    for root in search_roots:
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*.kova")):
            if p.name.endswith(".test.kova"):
                continue
            try:
                txt = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if main_re.search(txt) or export_re.search(txt):
                return True
    return False


def discover_git_changed_files(pkg_dir: Path, git_ref: str | None) -> tuple[list[Path], bool]:
    """Return (resolved_files, ok) from git diff + untracked files."""
    try:
        top = subprocess.check_output(
            ["git", "-C", str(pkg_dir), "rev-parse", "--show-toplevel"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (subprocess.CalledProcessError, OSError):
        return [], False
    repo_root = Path(top).resolve()
    diff_cmd = ["git", "-C", str(repo_root), "diff", "--name-only"]
    if git_ref:
        diff_cmd.append(git_ref)
    else:
        diff_cmd.append("HEAD")
    files: set[Path] = set()
    try:
        out = subprocess.check_output(diff_cmd, stderr=subprocess.DEVNULL, text=True)
        for line in out.splitlines():
            line = line.strip()
            if line:
                files.add((repo_root / line).resolve())
    except subprocess.CalledProcessError:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "diff", "--name-only"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for line in out.splitlines():
            line = line.strip()
            if line:
                files.add((repo_root / line).resolve())
    try:
        untracked = subprocess.check_output(
            ["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for line in untracked.splitlines():
            line = line.strip()
            if line:
                files.add((repo_root / line).resolve())
    except subprocess.CalledProcessError:
        pass
    return sorted(files), True


def resolve_affected_kova_files(
    pkg_dir: Path,
    lang_root: Path,
    changed_csvs: list[str],
    changed_from_git: bool,
    git_ref: str | None,
) -> list[str] | None:
    """
    Returns list of resolved .kova paths for `kprove --affected=...`,
    or None to indicate conservative full-package verification.
    """
    raw_paths: list[Path] = []
    for csv in changed_csvs:
        for part in csv.split(","):
            tok = part.strip()
            if not tok:
                continue
            p = Path(tok)
            if p.is_absolute():
                raw_paths.append(p.resolve())
            elif p.exists():
                raw_paths.append(p.resolve())
            elif (pkg_dir / p).exists():
                raw_paths.append((pkg_dir / p).resolve())
            elif (lang_root / p).exists():
                raw_paths.append((lang_root / p).resolve())
            else:
                return None

    if changed_from_git:
        git_files, ok = discover_git_changed_files(pkg_dir, git_ref)
        if not ok:
            return None
        for gf in git_files:
            try:
                gf.relative_to(pkg_dir)
                raw_paths.append(gf)
            except ValueError:
                pass

    if not raw_paths:
        return None

    kova_files: list[str] = []
    seen: set[str] = set()
    for rp in raw_paths:
        if rp.suffix != ".kova" or rp.name in ("kova.toml", "kova.lock", "c.h"):
            return None
        s = str(rp)
        if s not in seen:
            seen.add(s)
            kova_files.append(s)
    return kova_files if kova_files else None


def find_macho_artifact(build_stdout: str, out_dir: Path) -> Path | None:
    candidates: list[Path] = []
    for line in build_stdout.splitlines():
        tok = line.strip()
        if not tok:
            continue
        p = Path(tok)
        if p.is_file():
            candidates.append(p.resolve())
    if out_dir.is_dir():
        for p in sorted(out_dir.rglob("*")):
            if p.is_file() and p.resolve() not in candidates:
                candidates.append(p.resolve())

    for p in candidates:
        if p.suffix == ".dylib":
            return p
    for p in candidates:
        if p.suffix in (".a", ".h", ".c", ".kproof", ".o", ".d", ".txt", ".json"):
            continue
        if os.access(p, os.X_OK):
            return p
    return None


def find_proved_artifact(build_stdout: str, out_dir: Path) -> Path | None:
    macho = find_macho_artifact(build_stdout, out_dir)
    if macho is not None:
        return macho
    if out_dir.is_dir():
        for p in sorted(out_dir.rglob("*")):
            if p.is_file() and p.suffix in (".a", ".dylib", ".so"):
                return p.resolve()
        for p in sorted(out_dir.rglob("*")):
            if p.is_file():
                return p.resolve()
    return None


def resolve_quint_bin(lang_root: Path) -> str | None:
    env_q = os.environ.get("QUINT_BIN")
    if env_q and os.access(env_q, os.X_OK):
        return env_q
    found = shutil.which("quint")
    if found:
        return found
    for cand in (
        lang_root / "specs/node_modules/.bin/quint",
        lang_root / "node_modules/.bin/quint",
        lang_root.parent / "AgentsRoomCustom/specs/quint/node_modules/.bin/quint",
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def count_quint_manifest_entries(manifest_path: Path) -> int:
    if not manifest_path.is_file():
        return 0
    count = 0
    try:
        for line in manifest_path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            count += 1
    except OSError:
        return 0
    return count


def parse_step_metrics(
    st: dict,
    status: str,
    rc: int,
    stdout_s: str,
    stderr_s: str,
    quint_manifest_path: Path,
    audit_fn_count: int,
) -> dict:
    """Extract expected_cases, actual_cases, diagnostics, and optional sample/artifact fields."""
    kind = st.get("kind", "")
    combined = f"{stdout_s}\n{stderr_s}"
    expected = 1
    actual = 1 if status == "pass" else 0
    extra_diags: list[str] = []
    raw_samples = None
    summary = None
    artifact_sha_override = None
    requires_artifact_override = None
    status_override = None

    if kind == "kova_tia":
        m_sel = re.search(r"selected=(\d+)/(\d+)", stdout_s)
        m_run = re.search(r"run:\s+executed=(\d+)\s+passed=(\d+)\s+failed=(\d+)", stdout_s)
        if m_run:
            expected = int(m_sel.group(1)) if m_sel else int(m_run.group(1))
            actual = int(m_run.group(2))
        elif m_sel:
            expected = int(m_sel.group(1))
            actual = expected if status == "pass" else 0
    elif kind == "kova_test":
        matches = list(
            re.finditer(r"(\d+)\s+tests?:\s+(\d+)\s+passed,\s+(\d+)\s+failed", combined)
        )
        if matches:
            m = matches[-1]
            expected = int(m.group(1))
            actual = int(m.group(2))
    elif kind == "kprove":
        m_cov = re.search(
            r"COVERAGE\s+\[[^\]]+\]:\s+smt_proved=(\d+)\s+static_only=(\d+)\s+"
            r"refuted=(\d+)\s+unknown=(\d+)\s+unsupported=(\d+)\s+error=(\d+)",
            stdout_s,
        )
        if m_cov:
            smt_p = int(m_cov.group(1))
            stat_p = int(m_cov.group(2))
            refuted = int(m_cov.group(3))
            unknown = int(m_cov.group(4))
            unsupported = int(m_cov.group(5))
            err_cnt = int(m_cov.group(6))
            expected = smt_p + stat_p + refuted + unknown + unsupported + err_cnt
            actual = smt_p + stat_p
            if unsupported > 0 and refuted == 0 and err_cnt == 0:
                status_override = "unsupported"
                extra_diags.append(f"kprove reported unsupported={unsupported}")
    elif kind == "kova_proved":
        expected = 1
        actual = 1 if status == "pass" else 0
    elif kind == "m3_prof_audit":
        expected = max(1, audit_fn_count)
        actual = expected if status == "pass" else 0
    elif kind == "quint_manifest":
        manifest_entries = count_quint_manifest_entries(quint_manifest_path)
        expected = manifest_entries if manifest_entries > 0 else 1
        ran_hits = len(re.findall(r"^QUINT (?:RUN|CACHED) \[", stdout_s, re.MULTILINE))
        actual = ran_hits
        if status == "pass" and (manifest_entries == 0 or actual != expected):
            status_override = "fail"
            extra_diags.append(f"Quint receipt count {actual} differs from manifest inventory {manifest_entries}")
    elif kind == "assurance_script":
        # Counts must come from the validated machine-readable child receipt.
        expected = 1
        actual = 0

    return {
        "expected_cases": expected,
        "actual_cases": actual,
        "diagnostics": extra_diags,
        "raw_samples": raw_samples,
        "summary": summary,
        "artifact_sha_override": artifact_sha_override,
        "requires_artifact_override": requires_artifact_override,
        "status_override": status_override,
    }


def collect_diagnostics(stderr_s: str, stdout_s: str, status: str, extra: list[str]) -> list[str]:
    diags = list(extra)
    if status != "pass":
        for ln in stderr_s.splitlines():
            s = ln.strip()
            if s:
                diags.append(s)
        if not diags:
            for ln in stdout_s.splitlines()[-8:]:
                s = ln.strip()
                if s:
                    diags.append(s)
    return diags[:20]


def absolute_executable(value: str | None) -> str | None:
    if not value:
        return None
    # Keep the invocation's absolute lexical path (some tools use argv[0]),
    # hash/record the resolved file identity separately.
    return os.path.abspath(shutil.which(value) or value)


def capture_tool_identity(evidence, paths: dict) -> dict:
    identity = {}
    for key, raw in paths.items():
        if not raw:
            identity[key] = None
            continue
        p = Path(raw)
        resolved = p.resolve()
        identity[key] = {
            "path": str(p), "resolved_path": str(resolved),
            "sha256": evidence.compute_file_sha256(resolved) if resolved.is_file() else None,
        }
    return identity


def manifest_source_files(path: Path) -> list[Path]:
    files = [path]
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                files.append(path.parent / line.split("\t", 1)[0].strip())
    return files


def capture_input_identity(evidence, pkg_dir, lang_root, tier, extra_files, paths, aq_root):
    root = lang_root if tier == "assurance" else pkg_dir
    revision, dirty = evidence.collect_git_metadata(root)
    source = evidence.capture_source_receipt(root, extra_files, repository=tier == "assurance")
    reference = None
    if aq_root:
        aq_path = Path(aq_root)
        ref_sha, ref_dirty = evidence.collect_git_metadata(aq_path)
        reference = {"path": aq_root, "git_sha": ref_sha, "dirty": ref_dirty,
                     "source": evidence.capture_source_receipt(aq_path, repository=True)}
    return {"git_sha": revision, "dirty": dirty, "source": source,
            "tools": capture_tool_identity(evidence, paths), "reference": reference,
            "target": evidence.detect_target()}


def validate_child_receipt(evidence, step, result, input_identity, abi_scope, aq_rev):
    """Use the child machine-readable receipt, never infer a pass from summary text."""
    try:
        doc = evidence.load_strict_json_file(Path(step["receipt_path"]))
    except (OSError, ValueError) as exc:
        return None, [f"missing/invalid required child evidence: {exc}"]
    if not isinstance(doc, dict):
        return None, ["child evidence must be a JSON object"]
    expected_digests = {
        k: data["sha256"] for k, data in input_identity["tools"].items()
        if isinstance(data, dict) and data["sha256"]
    }
    validation = evidence.validate_assurance_child(
        step["name"], doc, expected_sha=input_identity["git_sha"],
        expected_dirty=input_identity["dirty"], target=input_identity["target"],
        expected_digests=expected_digests, abi_scope=abi_scope, aq_rev=aq_rev,
        expected_paths={key: info["resolved_path"] for key, info in input_identity["tools"].items() if isinstance(info, dict)},
        require_pass=result["status"] == "pass",
    )
    return doc, validation.errors


def assurance_step_metrics(evidence, step, result, input_identity, abi_scope, aq_rev, quint_manifest, no_cache):
    """Resolve required evidence before reporting an Assurance step's verdict."""
    st, r, sname = step, result, step["name"]
    metrics = parse_step_metrics(st, r["status"], r["rc"], r["stdout"], r["stderr"], Path(quint_manifest), 0)
    child_doc = None
    if st.get("receipt_path"):
        child_doc, child_errors = validate_child_receipt(evidence, st, r, input_identity, abi_scope, aq_rev)
        metrics["diagnostics"].extend(child_errors)
        if child_errors:
            metrics["status_override"] = "fail"
        if child_doc is not None:
            if r["status"] == "pass":
                context_errors = evidence.validate_child_cache_policy(sname, child_doc, no_cache)
                if sname == "warm_cold_matrix":
                    context_errors.extend(evidence.validate_matrix_job_count(child_doc, int(st["env"]["WARM_COLD_MATRIX_JOBS"])))
                reference = input_identity.get("reference")
                if sname == "abi_manifest" and abi_scope == "cross_repo" and isinstance(reference, dict):
                    child_ref = child_doc.get("reference")
                    if not isinstance(child_ref, dict) or child_ref.get("path") != reference.get("path"):
                        context_errors.append("ABI receipt reference path differs from selected reference")
                if context_errors:
                    metrics["diagnostics"].extend(context_errors)
                    metrics["status_override"] = "fail"
            rows = child_doc.get("checks")
            if isinstance(rows, list) and all(isinstance(row, dict) and type(row.get("expected_cases")) is int and type(row.get("actual_cases")) is int for row in rows):
                metrics["expected_cases"] = sum(row["expected_cases"] for row in rows)
                metrics["actual_cases"] = sum(row["actual_cases"] for row in rows)
            if sname in evidence.CHILD_FIXED_COUNTS:
                fixed = sum(evidence.CHILD_FIXED_COUNTS[sname].values())
                lower_bounds = evidence.CHILD_MIN_COUNTS.get(sname)
                metrics["expected_cases"] = max(metrics["expected_cases"], fixed + sum(lower_bounds.values())) if lower_bounds else fixed
            # Human summaries are not the machine evidence; keep the
            # canonical child record and its independently verifiable hash.
            metrics["raw_samples"] = None
            metrics["summary"] = None
            try:
                metrics["artifact_sha_override"] = evidence.receipt_digest(child_doc)
            except (ValueError, UnicodeError) as exc:
                metrics["status_override"] = "fail"
                metrics["diagnostics"].append(f"invalid child receipt serialization: {exc}")
                child_doc = None
            metrics["requires_artifact_override"] = True
        elif r["status"] == "pass":
            metrics["status_override"] = "fail"
    if st.get("kind") == "quint_manifest" and no_cache and re.search(r"^QUINT CACHED \[", r["stdout"], re.MULTILINE):
        metrics["status_override"] = "fail"
        metrics["diagnostics"].append("Quint reported a cached model run despite --no-cache")
    return metrics, child_doc


def run_assurance_step(cmd, cwd, env, timeout_seconds, cancelled=None):
    """Bound the owned subprocess group; reserve its leader PID until cleanup."""
    import signal
    # Files avoid a surviving child's pipe preventing completion. waitid without
    # reaping keeps the process-group identifier tied to our own child until all
    # signals have been delivered, even if the script exits after an inner timeout.
    if cancelled is not None and cancelled():
        return 124, "", "assurance execution cancelled before launch\n", True
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=output, stderr=errors,
                                start_new_session=True)

        def exited():
            return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None

        def wait_until(deadline, observe_cancellation=False):
            while not exited():
                if observe_cancellation and cancelled is not None and cancelled():
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                time.sleep(min(remaining, 0.02))
            return True

        def signal_group(sig):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
            except PermissionError:
                # Darwin may return EPERM for a group containing only the
                # dead (unreaped) leader. A live owned leader must remain
                # signalable; do not treat inability to stop it as success.
                if not exited():
                    raise

        def stop_group(already_exited):
            signal_group(signal.SIGTERM)
            if not already_exited:
                # Give the child a bounded chance to clean its own nested sessions.
                wait_until(time.monotonic() + 3)
            else:
                time.sleep(0.05)
            # Even a child that already exited can leave same-group descendants.
            # The unreaped session leader prevents accidental PID/PGID reuse here.
            signal_group(signal.SIGKILL)
            proc.wait(timeout=3)

        try:
            completed = wait_until(time.monotonic() + timeout_seconds, observe_cancellation=True)
        except ChildProcessError as exc:
            # A reaped/lost leader no longer reserves its group ID. Never send
            # a signal to a potentially recycled ID; report infrastructure fail.
            raise OSError(f"lost owned assurance child before cleanup: {exc}") from exc
        except BaseException:
            stop_group(False)
            raise
        try:
            stop_group(completed)
        except subprocess.TimeoutExpired:
            completed = False
        output.seek(0)
        errors.seek(0)
        stdout = output.read().decode("utf-8", errors="replace")
        stderr = errors.read().decode("utf-8", errors="replace")
        if not completed:
            if cancelled is not None and cancelled():
                return 124, stdout, stderr + "\nassurance execution cancelled; owned process group terminated\n", True
            return 124, stdout, stderr + f"\nassurance step exceeded {timeout_seconds}s timeout; owned process group terminated\n", True
        return proc.returncode, stdout, stderr, False


def run_assurance_serial(cmd, cwd, env, timeout_seconds):
    """Cancel the owned child session if the serial gate receives a signal."""
    import signal

    interrupted = 0

    def on_interrupt(signum, _frame):
        nonlocal interrupted
        interrupted = interrupted or signum

    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        for sig in handlers:
            signal.signal(sig, on_interrupt)
        result = run_assurance_step(cmd, cwd, env, timeout_seconds, cancelled=lambda: bool(interrupted))
        if interrupted:
            raise SystemExit(128 + interrupted)
        return result
    finally:
        for sig, old_handler in handlers.items():
            signal.signal(sig, old_handler)


def run_assurance_parallel(steps, timeout_seconds):
    """Two independent process-owning workers; the main thread alone handles signals.

    Results are reduced later in the original plan order, not completion order.
    Each worker preserves the serial runner's timeout and group cleanup, including
    the cooperative SIGTERM grace for runners that own nested sessions.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import signal

    interrupted = 0
    stopping = False

    def on_interrupt(signum, _frame):
        # A plain flag is enough for the workers' bounded polling loop, and
        # unlike locking/cancelling futures is safe inside a signal handler.
        nonlocal interrupted
        interrupted = interrupted or signum

    def cancelled():
        return bool(interrupted) or stopping

    def execute(st):
        t0 = time.monotonic()
        spawn_error = False
        env = os.environ.copy()
        env.update(st["env"])
        try:
            rc, stdout, stderr, timed_out = run_assurance_step(
                list(st["cmd"]), st["cwd"], env, timeout_seconds, cancelled=cancelled
            )
        except OSError as exc:
            rc, stdout, stderr = 127, "", f"failed to execute {st['cmd'][0]}: {exc}\n"
            timed_out = False
            spawn_error = True
        return rc, stdout, stderr, timed_out, spawn_error, round((time.monotonic() - t0) * 1000.0, 2)

    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        for sig in handlers:
            signal.signal(sig, on_interrupt)
        # The matrix is the longest check by far. Start it alongside the
        # first ordinary step instead of leaving it on the critical path at
        # the end. Worker count stays fixed, and inner matrix jobs must be 1.
        independently_runnable = [st for st in steps if not st.get("require_script_exists") or Path(st["script_path"]).is_file()]
        launch_order = sorted(independently_runnable, key=lambda st: st["name"] != "warm_cold_matrix")
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="assurance") as executor:
            futures = {}
            try:
                for st in launch_order:
                    if cancelled():
                        break
                    futures[st["name"]] = executor.submit(execute, st)
                names_by_future = {future: name for name, future in futures.items()}
                results = {names_by_future[future]: future.result() for future in as_completed(names_by_future)}
            finally:
                # If any worker unexpectedly raises, do not wait indefinitely
                # for the other worker or permit a queued task to launch.
                stopping = True
                for future in futures.values():
                    future.cancel()
                # The executor context exits only after every started worker
                # has terminated/reaped its group. Scratch cleanup comes after.
        if interrupted:
            raise SystemExit(128 + interrupted)
        return results
    finally:
        for sig, old_handler in handlers.items():
            signal.signal(sig, old_handler)


def main() -> None:
    lang_root = Path(sys.argv[1]).resolve()
    cfg = parse_args(sys.argv[2:])
    json_mode: bool = cfg["json"]
    dry_run: bool = cfg["dry_run"]
    tier: str = cfg["tier"]
    fail_at_end: bool = cfg["fail_at_end"]
    evidence_out: str | None = cfg["evidence_out"]
    need_evidence: bool = bool(evidence_out) or tier == "assurance"

    if dry_run and evidence_out:
        fail_usage("--evidence-out cannot be combined with --dry-run", json_mode)

    pkg_dir = resolve_package_dir(cfg["package"], lang_root, json_mode)

    kova_bin = os.environ.get("KOVA_BIN") or shutil.which("kova") or ""
    kprove_bin = os.environ.get("KPROVE_BIN") or str(lang_root / "kprove/kova-out/release/kprove")
    kova_proved_bin = os.environ.get("KOVA_PROVED_BIN") or str(
        lang_root / "kova_fork/src_work/kova-out/release/kova_proved"
    )
    default_kova_tia = (lang_root / "scripts/kova-tia.py").resolve()
    kova_tia_env = os.environ.get("KOVA_TIA")
    # Explicit overrides retain the historical subprocess cwd (lang_root),
    # including when the caller has an identically named file or symlink.
    kova_tia = str(lang_root / kova_tia_env) if kova_tia_env else str(default_kova_tia)
    use_inprocess_tia = not kova_tia_env and default_kova_tia.is_file()
    quint_cached = os.environ.get("QUINT_CACHED") or str(lang_root / "scripts/quint-cached.sh")
    quint_manifest = os.environ.get("QUINT_MANIFEST") or str(lang_root / "specs/quint-manifest.tsv")
    m3_prof = os.environ.get("M3_PROF") or str(lang_root / "tools/m3_prof/m3_prof.py")

    abi_scope = "cross_repo" if cfg["aq_root"] else "local"
    selected_paths: dict = {}
    selected_errors: list[str] = []
    if need_evidence:
        kova_bin = absolute_executable(kova_bin)
        kprove_bin = absolute_executable(kprove_bin)
        kova_proved_bin = absolute_executable(kova_proved_bin)
        kova_tia = os.path.abspath(kova_tia)
        quint_cached = os.path.abspath(quint_cached)
        quint_manifest = os.path.abspath(quint_manifest)
        m3_prof = os.path.abspath(m3_prof)
        selected_paths["kova"] = kova_bin
        selected_paths["python3"] = absolute_executable(sys.executable)
        proof_used = tier in ("pr", "deep", "assurance") or cfg["with_proof"]
        if proof_used:
            selected_paths["kprove"] = kprove_bin
            # kprove invokes solver names on PATH. An inconsistent override is
            # not evidence that the named solver was actually used.
            for key in ("z3", "cvc5") if tier in ("deep", "assurance") else ("z3",):
                actual = absolute_executable(shutil.which(key))
                override = os.environ.get(key.upper() + "_BIN")
                if override and (actual is None or Path(absolute_executable(override)).resolve() != Path(actual).resolve()):
                    selected_errors.append(f"{key.upper()}_BIN does not identify the solver {key} resolved on PATH")
                selected_paths[key] = actual
        if tier in ("pr", "deep", "assurance") and (tier == "assurance" or not cfg["no_quint"]):
            q = resolve_quint_bin(lang_root)
            if os.environ.get("QUINT_BIN") and (q is None or Path(absolute_executable(os.environ["QUINT_BIN"])).resolve() != Path(q).resolve()):
                selected_errors.append("QUINT_BIN does not resolve to the selected Quint executable")
            selected_paths["quint"] = absolute_executable(q)
        if tier == "assurance":
            selected_paths["kova_proved"] = kova_proved_bin
            selected_paths["aq_engine_slice"] = absolute_executable(os.environ.get("AQ_ENGINE_BIN") or str(lang_root / "aq_engine_slice/kova-out/release/aq_engine_slice"))
            selected_paths["clang"] = absolute_executable(shutil.which("clang"))
            selected_paths["kbind"] = str(lang_root / "kbind/kbind.py")
            selected_paths["libtool"] = absolute_executable(shutil.which("libtool"))
            selected_paths["nm"] = absolute_executable(shutil.which("nm"))

    if not kova_bin or not os.access(kova_bin, os.X_OK):
        fail_usage("kova executable not found (set KOVA_BIN or add kova to PATH)", json_mode)

    has_changed_selector = bool(cfg["changed"]) or cfg["changed_from_git"]
    if cfg["audit_fns"] and tier != "deep":
        fail_usage("--audit-fn is only supported in --deep mode", json_mode)

    has_buildable = (
        package_has_buildable_entry(pkg_dir) if (tier == "deep" and not cfg["no_proved"]) else False
    )
    if cfg["audit_fns"] and (cfg["no_proved"] or not has_buildable):
        fail_usage(
            "--audit-fn requires a kova_proved Mach-O build (package must have `fn main` or `export c`, and --no-proved must not be set)",
            json_mode,
        )

    scratch_dir: Path | None = (
        Path(tempfile.mkdtemp(prefix="lang-gate.")) if tier in ("deep", "assurance") else None
    )
    try:
        cert_path: Path | None = None
        proved_out_dir: Path | None = None
        if tier == "deep":
            assert scratch_dir is not None
            cert_path = (
                Path(cfg["cert_out"]).resolve()
                if cfg["cert_out"]
                else (scratch_dir / f"{pkg_dir.name}.kproof")
            )
            proved_out_dir = scratch_dir / "proved_out"

        need_proof_affected = has_changed_selector and (
            tier == "pr" or (tier == "fast" and cfg["with_proof"])
        )
        affected_files = (
            resolve_affected_kova_files(
                pkg_dir, lang_root, cfg["changed"], cfg["changed_from_git"], cfg["git_ref"]
            )
            if need_proof_affected
            else None
        )

        # Build ordered plan of gate steps.
        steps: list[dict] = []

        def build_tia_or_test_step(name: str, sanitize: bool = False, release: bool = False) -> dict:
            if has_changed_selector and not release:
                tia_argv = ["--package", str(pkg_dir), "--run"]
                for csv in cfg["changed"]:
                    tia_argv.extend(["--changed", csv])
                if cfg["changed_from_git"]:
                    tia_argv.append("--changed-from-git")
                    if cfg["git_ref"]:
                        tia_argv.append(cfg["git_ref"])
                if sanitize:
                    tia_argv.append("--sanitize")
                if cfg["no_cache"]:
                    tia_argv.append("--no-cache")
                tia_argv.extend(["--kova", kova_bin])
                cmd = [sys.executable, kova_tia, *tia_argv]
                step_rec = {
                    "name": name,
                    "cmd": cmd,
                    "cwd": str(lang_root),
                    "env": {},
                    "kind": "kova_tia",
                    "oracle": "kova-tia",
                    "tool_key": "kova",
                }
                if use_inprocess_tia:
                    step_rec["inprocess_tia_argv"] = tia_argv
                return step_rec
            cmd = [kova_bin, "test"]
            if sanitize:
                cmd.append("--sanitize")
            if release:
                cmd.append("--release")
            if cfg["no_cache"]:
                cmd.append("--no-cache")
            return {
                "name": name,
                "cmd": cmd,
                "cwd": str(pkg_dir),
                "env": {},
                "kind": "kova_test",
                "oracle": "kova-test",
                "tool_key": "kova",
            }

        def build_kprove_step(
            name: str,
            solver: str | None = None,
            audit_callers: bool = False,
            use_affected: bool = False,
            emit_cert: Path | None = None,
        ) -> dict:
            cmd = [kprove_bin, "--package"]
            if solver:
                cmd.append(f"--solver={solver}")
            if audit_callers:
                cmd.append("--audit-callers")
            if use_affected and affected_files:
                cmd.append(f"--affected={','.join(affected_files)}")
            if cfg["no_cache"]:
                cmd.append("--no-cache")
            cmd.extend(["--summary", "--stats"])
            if emit_cert is not None:
                cmd.append(f"--emit-proof-cert={emit_cert}")
            cmd.append(str(pkg_dir))
            oracle = (
                "kprove-z3-cvc5"
                if solver == "both"
                else (f"kprove-{solver}" if solver else "kprove-z3")
            )
            return {
                "name": name,
                "cmd": cmd,
                "cwd": str(lang_root),
                "env": {},
                "check_ffi_audit": audit_callers,
                "kind": "kprove",
                "oracle": oracle,
                "tool_key": "kprove",
                "cert_path": emit_cert,
            }

        def build_quint_step() -> dict:
            cmd = ["bash", quint_cached, f"--manifest={quint_manifest}"]
            if cfg["no_cache"]:
                cmd.append("--no-cache")
            return {
                "name": "quint_manifest",
                "cmd": cmd,
                "cwd": str(lang_root),
                "env": {"QUINT_BIN": selected_paths["quint"]} if selected_paths.get("quint") else {},
                "kind": "quint_manifest",
                "oracle": "quint-manifest",
                "tool_key": "quint",
            }

        assurance_script_paths: list[Path] = []
        if tier == "fast":
            steps.append(build_tia_or_test_step("kova_test_fast", sanitize=False, release=False))
            if cfg["with_proof"]:
                steps.append(
                    build_kprove_step(
                        "kprove_warm",
                        solver=None,
                        audit_callers=False,
                        use_affected=True,
                        emit_cert=None,
                    )
                )
        elif tier == "pr":
            steps.append(build_tia_or_test_step("kova_test_sanitize", sanitize=True, release=False))
            steps.append(
                build_kprove_step(
                    "kprove_pr",
                    solver=None,
                    audit_callers=True,
                    use_affected=True,
                    emit_cert=None,
                )
            )
            if not cfg["no_quint"]:
                steps.append(build_quint_step())
        elif tier == "deep":
            steps.append(
                {
                    "name": "kova_test_sanitize",
                    "cmd": [kova_bin, "test", "--sanitize"]
                    + (["--no-cache"] if cfg["no_cache"] else []),
                    "cwd": str(pkg_dir),
                    "env": {},
                    "kind": "kova_test",
                    "oracle": "kova-test",
                    "tool_key": "kova",
                }
            )
            steps.append(
                {
                    "name": "kova_test_release",
                    "cmd": [kova_bin, "test", "--release"]
                    + (["--no-cache"] if cfg["no_cache"] else []),
                    "cwd": str(pkg_dir),
                    "env": {},
                    "kind": "kova_test",
                    "oracle": "kova-test",
                    "tool_key": "kova",
                }
            )
            steps.append(
                build_kprove_step(
                    "kprove_cert_both",
                    solver="both",
                    audit_callers=True,
                    use_affected=False,
                    emit_cert=cert_path,
                )
            )
            if has_buildable and not cfg["no_proved"]:
                assert proved_out_dir is not None and cert_path is not None
                proved_cmd = [
                    kova_proved_bin,
                    "build",
                    "--release",
                    f"--out-dir={proved_out_dir}",
                ]
                if cfg["no_cache"]:
                    proved_cmd.append("--no-cache")
                proved_cmd.append(str(pkg_dir))
                steps.append(
                    {
                        "name": "kova_proved_release",
                        "cmd": proved_cmd,
                        "cwd": str(lang_root),
                        "env": {
                            "KOVA_PROVED_CERT": str(cert_path),
                            "KOVA_PROVED_LOG": "1",
                        },
                        "check_proved_log": True,
                        "depends_on": "kprove_cert_both",
                        "kind": "kova_proved",
                        "oracle": "kova-proved",
                        "tool_key": "kova_proved",
                    }
                )
                if cfg["audit_fns"]:
                    audit_cmd = [sys.executable, m3_prof, "audit", "<built-macho-artifact>"]
                    for fn_sub in cfg["audit_fns"]:
                        audit_cmd.extend(["--fn", fn_sub])
                    steps.append(
                        {
                            "name": "m3_prof_audit",
                            "cmd": audit_cmd,
                            "cwd": str(lang_root),
                            "env": {},
                            "resolve_macho_placeholder": True,
                            "depends_on": "kova_proved_release",
                            "kind": "m3_prof_audit",
                            "oracle": "m3-prof-audit",
                            "script_path": Path(m3_prof),
                        }
                    )
            if not cfg["no_quint"]:
                steps.append(build_quint_step())
        elif tier == "assurance":
            assert scratch_dir is not None
            # The actual model run has its own receipt, distinct from replay.
            steps.append(build_quint_step())
            assurance_specs = [
                ("assurance_numeric_oracle", "ASSURANCE_NUMERIC_ORACLE", "kprove/assurance_numeric_oracle.py", "ieee754-fraction-oracle"),
                ("abi_manifest", "CHECK_ABI_MANIFEST", "scripts/check-abi-manifest.py", f"abi-manifest-{abi_scope}"),
                ("warm_cold_matrix", "WARM_COLD_MATRIX_TEST", "kova_fork/test_warm_cold_matrix.sh", "warm-cold-matrix"),
                ("quint_replay", "QUINT_REPLAY_TEST", "aq_engine_slice/test_quint_replay.py", "quint-executable-replay"),
                ("domain_property", "DOMAIN_PROPERTY_TEST", "libs/gpu_tokens/test_domain_property.py", "domain-property"),
            ]
            runner_scope = "canonical" if Path(quint_manifest).resolve() == (lang_root / "specs/quint-manifest.tsv").resolve() and Path(quint_cached).resolve() == (lang_root / "scripts/quint-cached.sh").resolve() else "custom-checks"
            for chk_id, env_key, rel_path, oracle_name in assurance_specs:
                sp = Path(os.environ.get(env_key) or (lang_root / rel_path)).absolute()
                if sp.resolve() != (lang_root / rel_path).resolve():
                    runner_scope = "custom-checks"
                assurance_script_paths.append(sp)
                receipt_path = scratch_dir / f"{chk_id}.json"
                child_env = {key: selected_paths[tool] for key, tool in (
                    ("KOVA_BIN", "kova"), ("KPROVE_BIN", "kprove"), ("KOVA_PROVED_BIN", "kova_proved"),
                    ("QUINT_BIN", "quint"), ("Z3_BIN", "z3"), ("CVC5_BIN", "cvc5"),
                ) if selected_paths.get(tool)}
                if sp.suffix == ".py":
                    cmd = [sys.executable, str(sp), "--json", "--evidence-out", str(receipt_path)]
                elif sp.suffix == ".sh":
                    cmd = ["bash", str(sp)]
                    child_env["EVIDENCE_OUT"] = str(receipt_path)
                else:
                    cmd = [str(sp)]
                    child_env["EVIDENCE_OUT"] = str(receipt_path)
                if chk_id == "warm_cold_matrix" and os.environ.get("KOVA_PROVED_RECEIPT"):
                    child_env["KOVA_PROVED_RECEIPT"] = str(Path(os.environ["KOVA_PROVED_RECEIPT"]).resolve())
                if chk_id == "warm_cold_matrix":
                    child_env["WARM_COLD_MATRIX_JOBS"] = str(cfg["warm_cold_matrix_jobs"])
                if chk_id == "assurance_numeric_oracle":
                    cmd.extend(["--kova", kova_bin, "--kprove", kprove_bin])
                elif chk_id == "abi_manifest" and cfg["aq_root"]:
                    cmd.extend(["--aq-root", cfg["aq_root"], "--aq-rev", cfg["aq_rev"], "--reference-required"])
                elif chk_id == "quint_replay":
                    cmd.extend(["--engine-bin", selected_paths["aq_engine_slice"]])
                elif chk_id == "domain_property":
                    cmd.extend(["--kova", kova_bin])
                    if cfg["no_cache"]:
                        cmd.append("--no-cache")
                steps.append({"name": chk_id, "cmd": cmd, "cwd": str(lang_root), "env": child_env,
                              "kind": "assurance_script", "oracle": oracle_name, "script_path": sp,
                              "receipt_path": receipt_path, "require_script_exists": True})

        if dry_run:
            results = []
            for st in steps:
                item = {
                    "name": st["name"],
                    "cmd": st["cmd"],
                    "cwd": st["cwd"],
                    "env": st["env"],
                    "status": "dry_run",
                    "rc": 0,
                    "elapsed_ms": 0.0,
                }
                if st.get("require_script_exists"):
                    item["script_exists"] = Path(st["script_path"]).is_file()
                results.append(item)
            if json_mode:
                print(
                    json.dumps(
                        {
                            "tier": tier,
                            "package": str(pkg_dir),
                            "dry_run": True,
                            "fail_at_end": fail_at_end,
                            "ok": True,
                            "exit_code": 0,
                            "total_elapsed_ms": 0.0,
                            "steps": results,
                            **({"assurance_jobs": cfg["assurance_jobs"] or 1,
                                "warm_cold_matrix_jobs": cfg["warm_cold_matrix_jobs"]} if tier == "assurance" else {}),
                        },
                        indent=2,
                    )
                )
            else:
                print(f"=== lang-gate --{tier} (DRY RUN) | package={pkg_dir} ===")
                for idx, st in enumerate(steps, 1):
                    env_prefix = " ".join(f"{k}={v}" for k, v in st["env"].items())
                    cmd_str = " ".join(st["cmd"])
                    full = f"{env_prefix} {cmd_str}".strip()
                    suffix = ""
                    if st.get("require_script_exists") and not Path(st["script_path"]).is_file():
                        suffix = " [MISSING -> infrastructure_error]"
                    print(f"  [{idx}/{len(steps)}] {st['name']}: {full}{suffix}")
            sys.exit(0)

        input_identity = None
        if need_evidence:
            scripts_dir = lang_root / "scripts"
            if str(scripts_dir) not in sys.path:
                sys.path.insert(0, str(scripts_dir))
            import evidence_v1  # only opt-in assurance/evidence; default fast unchanged
            extra_source_files = [scripts_dir / "lang-gate.sh", scripts_dir / "evidence_v1.py"]
            extra_source_files.extend(assurance_script_paths)
            if any(st.get("kind") == "kova_tia" for st in steps):
                extra_source_files.append(Path(kova_tia))
            if any(st.get("kind") == "quint_manifest" for st in steps):
                extra_source_files.extend([Path(quint_cached), *manifest_source_files(Path(quint_manifest))])
            if any(st.get("kind") == "kova_proved" for st in steps):
                selected_paths["kova_proved"] = kova_proved_bin
            if any(st.get("kind") == "m3_prof_audit" for st in steps):
                extra_source_files.append(Path(m3_prof))
            if tier == "assurance" and os.environ.get("KOVA_PROVED_RECEIPT"):
                extra_source_files.append(Path(os.environ["KOVA_PROVED_RECEIPT"]))
            try:
                input_identity = capture_input_identity(evidence_v1, pkg_dir, lang_root, tier, extra_source_files, selected_paths, cfg["aq_root"])
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                fail_usage(f"cannot capture evidence input identity: {exc}", json_mode)
            model_rows = []
            if tier == "assurance":
                try:
                    model_rows = evidence_v1.model_inventory(Path(quint_manifest))
                    if not evidence_v1.has_required_queue_model(model_rows, str((lang_root / "specs/aq_engine_queue.qnt").resolve())):
                        selected_errors.append("selected manifest lacks required queue model, named tests or simulation budgets")
                except (OSError, ValueError) as exc:
                    selected_errors.append(f"cannot capture model inventory: {exc}")
            tool_versions, tool_digests = evidence_v1.collect_tool_metadata(selected_paths)
            selected_errors.extend(f"missing/unreadable selected tool: {key}" for key, data in input_identity["tools"].items() if not data or not data["sha256"])
            if input_identity["dirty"] and not cfg["allow_dirty"]:
                selected_errors.append("dirty input snapshot (explicit --allow-dirty required for evidence)")
            if cfg["aq_root"]:
                ref = input_identity["reference"]
                if ref["git_sha"] != cfg["aq_rev"] or ref["dirty"]:
                    selected_errors.append("AQ reference does not match the requested clean revision")

        # Execute steps fail-closed (with optional --fail-at-end).
        t_steps_start = time.monotonic()
        planning_ms = round((t_steps_start - T_GATE_START) * 1000.0, 2)
        tia_inproc_mod = None
        step_results: list[dict] = []
        step_status_by_name: dict[str, str] = {}
        assurance_observations: dict[str, tuple[dict, dict | None]] = {}
        failed_steps: list[str] = []
        last_proved_stdout = ""
        audited_macho_path: Path | None = None
        built_proved_artifact: Path | None = None
        overall_rc = 0
        total_steps = len(steps)

        if not json_mode:
            mode_note = " | fail-at-end" if fail_at_end else ""
            print(f"=== lang-gate --{tier} | package={pkg_dir}{mode_note} ===")

        parallel_results = None
        if tier == "assurance" and cfg["assurance_jobs"] == 2:
            if any(st.get("depends_on") for st in steps):
                fail_usage("parallel Assurance plan contains dependent checks", json_mode)
            if not json_mode:
                print("Running independent checks with up to 2 jobs (matrix jobs=1); results in plan order.", flush=True)
            parallel_results = run_assurance_parallel(steps, cfg["assurance_timeout"] or 900)

        for idx, st in enumerate(steps, 1):
            dep = st.get("depends_on")
            if dep and step_status_by_name.get(dep) != "pass":
                err_msg = f"prerequisite check '{dep}' did not pass (status={step_status_by_name.get(dep, 'missing')})"
                rec = {
                    "name": st["name"],
                    "cmd": list(st["cmd"]),
                    "status": "skipped",
                    "rc": 1,
                    "elapsed_ms": 0.0,
                    "stdout": "",
                    "stderr": err_msg + "\n",
                }
                step_results.append(rec)
                step_status_by_name[st["name"]] = "skipped"
                failed_steps.append(st["name"])
                if overall_rc == 0:
                    overall_rc = 1
                if not json_mode:
                    print(f"[{idx}/{total_steps}] {st['name']} ...")
                    sys.stderr.write(f"    {err_msg}\n")
                    print("  -> SKIPPED (blocked by failed prerequisite) [0.0 ms]")
                if not fail_at_end:
                    break
                continue

            if st.get("require_script_exists"):
                sp = Path(st["script_path"])
                if not sp.is_file():
                    err_msg = f"required assurance check script not found: {sp}"
                    rec = {
                        "name": st["name"],
                        "cmd": list(st["cmd"]),
                        "status": "infrastructure_error",
                        "rc": 127,
                        "elapsed_ms": 0.0,
                        "stdout": "",
                        "stderr": err_msg + "\n",
                    }
                    step_results.append(rec)
                    step_status_by_name[st["name"]] = "infrastructure_error"
                    failed_steps.append(st["name"])
                    if overall_rc == 0:
                        overall_rc = 127
                    if not json_mode:
                        print(f"[{idx}/{total_steps}] {st['name']} ...")
                        sys.stderr.write(f"    {err_msg}\n")
                        print("  -> INFRASTRUCTURE_ERROR (missing script) [0.0 ms]")
                    if not fail_at_end:
                        break
                    continue

            cmd = list(st["cmd"])
            if st.get("resolve_macho_placeholder"):
                assert proved_out_dir is not None
                artifact = find_macho_artifact(last_proved_stdout, proved_out_dir)
                if artifact is None:
                    err_msg = f"could not locate built Mach-O binary/dylib under {proved_out_dir} for m3_prof audit"
                    rec = {
                        "name": st["name"],
                        "cmd": cmd,
                        "status": "fail",
                        "rc": 2,
                        "elapsed_ms": 0.0,
                        "stdout": "",
                        "stderr": err_msg + "\n",
                    }
                    step_results.append(rec)
                    step_status_by_name[st["name"]] = "fail"
                    failed_steps.append(st["name"])
                    if overall_rc == 0:
                        overall_rc = 2
                    if not json_mode:
                        sys.stderr.write(f"  [{idx}/{total_steps}] FAIL {st['name']}: {err_msg}\n")
                    if not fail_at_end:
                        break
                    continue
                audited_macho_path = artifact
                cmd = [str(artifact) if tok == "<built-macho-artifact>" else tok for tok in cmd]

            env = os.environ.copy()
            env.update(st["env"])
            if not json_mode:
                print(f"[{idx}/{total_steps}] {st['name']} ...")

            spawn_error = False
            timed_out = False
            worker_elapsed_ms = None
            t0 = time.monotonic()
            try:
                if parallel_results is not None:
                    rc, stdout_s, stderr_s, timed_out, spawn_error, worker_elapsed_ms = parallel_results.get(
                        st["name"], (127, "", "required assurance check was not dispatched\n", False, True, 0.0)
                    )
                elif tier == "assurance":
                    rc, stdout_s, stderr_s, timed_out = run_assurance_serial(
                        cmd, st["cwd"], env, cfg["assurance_timeout"] or 900
                    )
                elif st.get("inprocess_tia_argv") is not None and not st["env"]:
                    try:
                        if tia_inproc_mod is None:
                            import importlib.util

                            spec = importlib.util.spec_from_file_location(
                                "kova_tia_inproc", str(default_kova_tia)
                            )
                            if spec is None or spec.loader is None:
                                raise OSError(f"cannot load module spec from {default_kova_tia}")
                            mod = importlib.util.module_from_spec(spec)
                            sys.modules["kova_tia_inproc"] = mod
                            try:
                                # Source is the evidence input. Never reuse timestamp/size
                                # bytecode or create a pyc in the selected checkout.
                                code = compile(default_kova_tia.read_bytes(), str(default_kova_tia), "exec", dont_inherit=True)
                                exec(code, mod.__dict__)
                            except BaseException:
                                sys.modules.pop("kova_tia_inproc", None)
                                raise
                            tia_inproc_mod = mod
                        rc, stdout_s, stderr_s = tia_inproc_mod.execute_cli(
                            st["inprocess_tia_argv"],
                            base_cwd=Path(st["cwd"]),
                        )
                    except OSError:
                        raise
                    except (Exception, SystemExit) as exc:
                        # A normal Python failure must be a failed step, just as
                        # in subprocess mode. Do not swallow KeyboardInterrupt.
                        rc, stdout_s, stderr_s = 1, "", f"{type(exc).__name__}: {exc}\n"
                else:
                    proc = subprocess.run(
                        cmd,
                        cwd=st["cwd"],
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                    )
                    rc = proc.returncode
                    stdout_s = proc.stdout
                    stderr_s = proc.stderr
            except OSError as exc:
                rc = 127
                stdout_s = ""
                stderr_s = f"failed to execute {cmd[0]}: {exc}\n"
                spawn_error = True
            elapsed_ms = worker_elapsed_ms if worker_elapsed_ms is not None else round((time.monotonic() - t0) * 1000.0, 2)

            extra_fail_reason = ""
            if rc == 0 and st.get("check_ffi_audit"):
                if "AUDIT [ffi-boundary-requires]" in stdout_s:
                    rc = 5
                    extra_fail_reason = "kprove boundary audit reported unproved FFI preconditions (AUDIT [ffi-boundary-requires])"
            if rc == 0 and st.get("check_proved_log"):
                last_proved_stdout = stdout_s
                if proved_out_dir is not None:
                    built_proved_artifact = find_proved_artifact(stdout_s, proved_out_dir)
                for line in stderr_s.splitlines():
                    if "kova-proved:" in line and "verified cert" not in line:
                        rc = 6
                        extra_fail_reason = f"kova_proved certificate verification issue: {line.strip()}"
                        break

            if extra_fail_reason:
                stderr_s = (stderr_s + "\n" + extra_fail_reason).strip() + "\n"

            if spawn_error or timed_out:
                status = "infrastructure_error"
            elif rc == 0:
                status = "pass"
            else:
                status = "fail"

            rec = {
                "name": st["name"],
                "cmd": cmd,
                "status": status,
                "rc": rc,
                "elapsed_ms": elapsed_ms,
                "stdout": stdout_s,
                "stderr": stderr_s,
            }
            if timed_out:
                rec["timed_out"] = True
            if tier == "assurance":
                metrics, child_doc = assurance_step_metrics(evidence_v1, st, rec, input_identity, abi_scope, cfg["aq_rev"], quint_manifest, cfg["no_cache"])
                assurance_observations[st["name"]] = (metrics, child_doc)
                if status not in ("infrastructure_error", "skipped"):
                    status = metrics["status_override"] or status
                    if status == "pass" and (metrics["expected_cases"] <= 0 or metrics["actual_cases"] < metrics["expected_cases"]):
                        status = "fail"
                        metrics["diagnostics"].append("required evidence case count is incomplete")
                if status != "pass" and rc == 0:
                    rc = 5
                if metrics["diagnostics"]:
                    stderr_s += "\n" + "\n".join(metrics["diagnostics"]) + "\n"
                rec.update(status=status, rc=rc, stderr=stderr_s)
            step_results.append(rec)
            step_status_by_name[st["name"]] = status

            if not json_mode:
                if stdout_s.strip():
                    for ln in stdout_s.strip().splitlines()[-12:]:
                        print(f"    {ln}")
                if stderr_s.strip() and rc != 0:
                    for ln in stderr_s.strip().splitlines()[-12:]:
                        sys.stderr.write(f"    {ln}\n")
                label = "PASS" if status == "pass" else f"{status.upper()} (rc={rc})"
                print(f"  -> {label} [{elapsed_ms} ms]")

            if status != "pass":
                failed_steps.append(st["name"])
                if overall_rc == 0:
                    overall_rc = rc if rc != 0 else 1
                if not fail_at_end:
                    break

        # Opt-in Evidence v1 generation & fail-closed validation (0 overhead on default --fast!).
        evidence_doc: dict | None = None
        evidence_validation_error: str | None = None
        if need_evidence:
            assert input_identity is not None
            git_sha, dirty = input_identity["git_sha"], input_identity["dirty"]
            source_digest = input_identity["source"]["source_digest"]
            target = input_identity["target"]
            try:
                after_identity = capture_input_identity(evidence_v1, pkg_dir, lang_root, tier, extra_source_files, selected_paths, cfg["aq_root"])
                for key in ("git_sha", "dirty", "source", "tools", "reference", "target"):
                    if input_identity[key] != after_identity[key]:
                        selected_errors.append(f"input identity changed during gate: {key}")
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                after_identity = None
                selected_errors.append(f"cannot recheck input identity: {exc}")
            if any(data and data["sha256"] != tool_digests.get(name) for name, data in input_identity["tools"].items()):
                selected_errors.append("selected tool identity changed during metadata collection")

            step_by_name = {st["name"]: st for st in steps}
            res_by_name = {r["name"]: r for r in step_results}
            required_checks = [st["name"] for st in steps]
            evidence_checks: list[dict] = []

            for st in steps:
                sname = st["name"]
                r = res_by_name.get(sname)
                if r is None:
                    # Step did not execute because --fail-fast aborted earlier.
                    evidence_checks.append(
                        evidence_v1.make_check_record(
                            check_id=sname,
                            status="skipped",
                            duration_ms=0.0,
                            expected_cases=1,
                            actual_cases=0,
                            oracle=st.get("oracle", sname),
                            binary_sha256=None,
                            artifact_sha256=None,
                            requires_binary=True,
                            requires_artifact=False,
                            diagnostics=["not executed due to earlier failure (--fail-fast)"],
                        )
                    )
                    continue

                metrics = parse_step_metrics(
                    st,
                    r["status"],
                    r["rc"],
                    r["stdout"],
                    r["stderr"],
                    Path(quint_manifest),
                    len(cfg["audit_fns"]),
                )
                child_doc = None
                if sname in assurance_observations:
                    metrics, child_doc = assurance_observations[sname]
                eff_status = r["status"] if r["status"] in ("infrastructure_error", "skipped") else metrics["status_override"] or r["status"]
                if eff_status == "pass" and (metrics["expected_cases"] <= 0 or metrics["actual_cases"] < metrics["expected_cases"]):
                    metrics["diagnostics"].append("required evidence case count is incomplete")
                    eff_status = "fail"
                r["status"] = eff_status
                if eff_status != "pass":
                    if overall_rc == 0:
                        overall_rc = 5
                    if sname not in failed_steps:
                        failed_steps.append(sname)

                binary_sha: str | None = None
                requires_binary = True
                tkey = st.get("tool_key")
                if tkey and tkey in tool_digests:
                    binary_sha = tool_digests[tkey]
                elif st.get("script_path") and Path(st["script_path"]).is_file():
                    binary_sha = evidence_v1.compute_file_sha256(Path(st["script_path"]).resolve())

                artifact_sha: str | None = metrics["artifact_sha_override"]
                requires_artifact = bool(metrics["requires_artifact_override"])
                kind = st.get("kind")
                if kind == "kprove" and st.get("cert_path") is not None:
                    requires_artifact = True
                    cp = Path(st["cert_path"])
                    if cp.is_file():
                        artifact_sha = evidence_v1.compute_file_sha256(cp)
                elif kind == "kova_proved":
                    requires_artifact = True
                    if built_proved_artifact is not None and built_proved_artifact.is_file():
                        artifact_sha = evidence_v1.compute_file_sha256(built_proved_artifact)
                elif kind == "m3_prof_audit":
                    requires_artifact = True
                    if audited_macho_path is not None and audited_macho_path.is_file():
                        artifact_sha = evidence_v1.compute_file_sha256(audited_macho_path)
                elif kind == "quint_manifest":
                    qm = Path(quint_manifest)
                    if qm.is_file():
                        artifact_sha = evidence_v1.compute_file_sha256(qm)

                diags = collect_diagnostics(
                    r["stderr"], r["stdout"], eff_status, metrics["diagnostics"]
                )
                check = evidence_v1.make_check_record(
                        check_id=sname,
                        status=eff_status,
                        duration_ms=r["elapsed_ms"],
                        expected_cases=metrics["expected_cases"],
                        actual_cases=metrics["actual_cases"],
                        oracle=st.get("oracle", sname),
                        binary_sha256=binary_sha,
                        artifact_sha256=artifact_sha,
                        requires_binary=requires_binary,
                        requires_artifact=requires_artifact,
                        diagnostics=diags,
                        raw_samples=metrics["raw_samples"],
                        summary=metrics["summary"],
                    )
                if child_doc is not None:
                    check["child_evidence"] = child_doc
                if kind == "quint_manifest":
                    observed = [line for line in r["stdout"].splitlines() if re.match(r"^QUINT (?:RUN|CACHED) \[", line)]
                    fresh_runs = sum(line.startswith("QUINT RUN ") for line in observed)
                    cached_runs = len(observed) - fresh_runs
                    check["model_receipt"] = {"manifest_sha256": artifact_sha,
                        "tool_sha256": tool_digests.get("quint"), "specifications": model_rows,
                        "runner_sha256": evidence_v1.compute_file_sha256(Path(quint_cached)) if Path(quint_cached).is_file() else None,
                        "observed_run_lines": observed, "fresh_runs": fresh_runs, "cached_runs": cached_runs,
                        "no_cache_requested": cfg["no_cache"],
                        "count_scope": "completed manifest entries (not trace/sample counts)",
                        "simulation_budget_scope": "configured maxima; actual observed samples/trace lengths not reported by this runner"}
                    check["requires_artifact"] = True
                evidence_checks.append(check)

            evidence_doc = evidence_v1.build_evidence(
                mode=tier,
                git_sha=git_sha,
                dirty=dirty,
                source_digest=source_digest,
                target=target,
                tool_versions=tool_versions,
                tool_digests=tool_digests,
                required_checks=required_checks,
                checks=evidence_checks,
                overall_status="fail" if selected_errors else None,
            )
            evidence_doc["source_receipt"] = input_identity["source"]
            evidence_doc["input_identity"] = {"before": input_identity, "after": after_identity, "errors": selected_errors,
                "tool_source_scope": "exact selected executable bytes; source-built linkage only where independently established by child receipt"}
            if tier == "assurance":
                evidence_doc["assurance_profile"] = "assurance-gate-v1"
                evidence_doc["assurance_jobs"] = cfg["assurance_jobs"] or 1
                evidence_doc["warm_cold_matrix_jobs"] = cfg["warm_cold_matrix_jobs"]
                evidence_doc["abi_scope"] = abi_scope
                evidence_doc["runner_scope"] = runner_scope
                evidence_doc["aq_reference_rev"] = cfg["aq_rev"]
                evidence_doc["cache_policy"] = {
                    "no_cache_requested": cfg["no_cache"],
                    "assurance_numeric_oracle": "always-fresh-native-and-solver",
                    "abi_manifest": "static-input-audit-no-compilation-cache",
                    "warm_cold_matrix": "deliberate-warm-and-no-cache-comparison",
                    "quint_manifest": "no-cache" if cfg["no_cache"] else "manifest-cache-allowed-counts-in-model-receipt",
                    "quint_replay": "runtime-replay-of-selected-binary-no-compilation-cache",
                    "domain_property": "no_cache" if cfg["no_cache"] else "default",
                }
            if selected_errors:
                overall_rc = overall_rc or 7
                evidence_validation_error = "; ".join(selected_errors)
                if not json_mode:
                    sys.stderr.write(f"EVIDENCE INPUT IDENTITY FAILED: {evidence_validation_error}\n")

            # Validate before publication. A failing validation always changes
            # the evidence's own verdict, not just the shell exit code.
            if overall_rc == 0:
                validation = evidence_v1.validate_evidence(evidence_doc, expected_sha=git_sha if git_sha else None, allow_dirty=cfg["allow_dirty"])
            else:
                evidence_doc["overall_status"] = "fail"
                validation = evidence_v1.validate_structure(evidence_doc, expected_sha=git_sha if git_sha else None, allow_dirty=True)
            if not validation.ok:
                overall_rc = overall_rc or 7
                evidence_doc["overall_status"] = "fail"
                evidence_validation_error = "; ".join(filter(None, [evidence_validation_error, *validation.errors]))
            if overall_rc != 0:
                evidence_doc["overall_status"] = "fail"
                if evidence_validation_error:
                    evidence_doc["validation_errors"] = [evidence_validation_error]
                    if not json_mode:
                        sys.stderr.write(f"EVIDENCE VALIDATION FAILED: {evidence_validation_error}\n")
            if evidence_out:
                try:
                    evidence_v1.write_evidence_atomic(Path(evidence_out), evidence_doc)
                except (OSError, ValueError) as exc:
                    overall_rc = overall_rc or 7
                    evidence_doc["overall_status"] = "fail"
                    error = f"cannot publish evidence: {exc}"
                    evidence_doc.setdefault("validation_errors", []).append(error)
                    evidence_validation_error = "; ".join(filter(None, [evidence_validation_error, error]))
                    if not json_mode:
                        sys.stderr.write(error + "\n")

        total_ms = round((time.monotonic() - T_GATE_START) * 1000.0, 2)
        steps_ms = round(sum(r["elapsed_ms"] for r in step_results), 2)
        if json_mode:
            payload: dict = {
                "tier": tier,
                "package": str(pkg_dir),
                "dry_run": False,
                "fail_at_end": fail_at_end,
                "ok": overall_rc == 0,
                "exit_code": overall_rc,
                "total_elapsed_ms": total_ms,
                "planning_elapsed_ms": planning_ms,
                "steps_elapsed_ms": steps_ms,
                "cert_path": str(cert_path) if (tier == "deep" and cfg["cert_out"]) else None,
                "failed_steps": failed_steps,
                "steps": step_results,
                **({"assurance_jobs": cfg["assurance_jobs"] or 1,
                    "warm_cold_matrix_jobs": cfg["warm_cold_matrix_jobs"]} if tier == "assurance" else {}),
            }
            if evidence_out:
                payload["evidence_out"] = str(Path(evidence_out).resolve())
            if evidence_validation_error:
                payload["evidence_validation_error"] = evidence_validation_error
            if tier == "assurance" and evidence_doc is not None:
                payload["evidence"] = evidence_doc
            print(json.dumps(payload, indent=2))
        else:
            if failed_steps and fail_at_end:
                sys.stderr.write(
                    f"FAILED CHECKS ({len(failed_steps)}/{total_steps}): {', '.join(failed_steps)}\n"
                )
            if evidence_out:
                print(f"Evidence v1 written: {evidence_out}")
            verdict = "PASS" if overall_rc == 0 else f"FAIL (exit={overall_rc})"
            print(
                f"=== lang-gate --{tier}: {verdict} ({total_ms} ms total, {steps_ms} ms {'sum of parallel steps' if parallel_results is not None else 'steps'}) ==="
            )

        sys.exit(overall_rc)
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
PY
