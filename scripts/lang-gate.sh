#!/usr/bin/env bash
# Unified Developer & Agent Gate CLI for the Kova + kprove + kova_proved + Quint + m3_prof stack.
#
# Tiers:
#   --fast       Tier 0 daily loop (0 ms SMT overhead by default; add --with-proof for warm kprove)
#   --pr         Tier 1 pre-commit/PR gate (sanitized tests + kprove --audit-callers + Quint manifest)
#   --deep       Tier 2 pre-merge/certification gate (sanitize + release tests + dual-solver kprove cert
#                + kova_proved --release build + optional m3_prof --audit-fn + Quint manifest)
#   --assurance  Opt-in Assurance Layer gate (numeric oracle + ABI manifest + warm/cold matrix
#                + Quint replay + domain property checks, unified kova-evidence-v1 output)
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
  --no-cache                 Bypass caches across kova/kova-tia, kprove, kova_proved, and Quint
  --no-quint                 Skip quint-cached.sh --manifest in --pr and --deep
  --no-proved                Skip kova_proved build --release in --deep
  --cert-out <path>          Write --deep proof certificate to <path> (default: temp file)
  --audit-fn <substr>        Run m3_prof.py audit on built Mach-O artifact in --deep (repeatable)
  --fail-at-end              Run all independent checks in one pass before exiting non-zero
                             (default ON in --pr, --deep, --assurance; opt-in in --fast)
  --fail-fast                Abort on the first failing check (default in --fast)
  --evidence-out <path>      Emit and validate a kova-evidence-v1 JSON report at <path>
  --require-clean            Reject dirty git working trees when validating --evidence-out
  --allow-dirty              Allow dirty git working trees during self-validation of --evidence-out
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
        elif arg == "--dry-run":
            cfg["dry_run"] = True
        elif arg == "--json":
            cfg["json"] = True
        else:
            fail_usage(f"unknown option: {arg}", json_hint)
        i += 1

    if cfg["tier"] is None:
        cfg["tier"] = "fast"
    if cfg["fail_at_end"] is None:
        cfg["fail_at_end"] = cfg["tier"] in ("pr", "deep", "assurance")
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
            expected = int(m_run.group(1))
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
        if ran_hits > 0:
            actual = ran_hits
        else:
            actual = expected if status == "pass" else 0
    elif kind == "assurance_script":
        parsed_json = None
        for line in reversed(stdout_s.splitlines()):
            s = line.strip()
            if s.startswith("EVIDENCE_CHECK_JSON:"):
                try:
                    cand = json.loads(s[len("EVIDENCE_CHECK_JSON:") :].strip())
                    if isinstance(cand, dict):
                        parsed_json = cand
                        break
                except ValueError:
                    pass
        if parsed_json is None and stdout_s.strip().startswith("{"):
            try:
                cand = json.loads(stdout_s)
                if isinstance(cand, dict) and (
                    "expected_cases" in cand or "actual_cases" in cand
                ):
                    parsed_json = cand
            except ValueError:
                pass

        if parsed_json is not None:
            if isinstance(parsed_json.get("expected_cases"), int) and not isinstance(
                parsed_json.get("expected_cases"), bool
            ):
                expected = parsed_json["expected_cases"]
            if isinstance(parsed_json.get("actual_cases"), int) and not isinstance(
                parsed_json.get("actual_cases"), bool
            ):
                actual = parsed_json["actual_cases"]
            if isinstance(parsed_json.get("raw_samples"), list):
                raw_samples = parsed_json["raw_samples"]
            if isinstance(parsed_json.get("summary"), dict):
                summary = parsed_json["summary"]
            if isinstance(parsed_json.get("artifact_sha256"), str):
                artifact_sha_override = parsed_json["artifact_sha256"]
            if isinstance(parsed_json.get("requires_artifact"), bool):
                requires_artifact_override = parsed_json["requires_artifact"]
            if isinstance(parsed_json.get("diagnostics"), list):
                extra_diags.extend(str(x) for x in parsed_json["diagnostics"])
            if isinstance(parsed_json.get("status"), str) and parsed_json["status"] != "pass":
                status_override = parsed_json["status"]
        else:
            m_kv = re.search(r"expected_cases=(\d+).*?actual_cases=(\d+)", combined)
            m_ut = re.search(r"Ran\s+(\d+)\s+tests?\s+in\s+", combined)
            m_kt = list(
                re.finditer(r"(\d+)\s+tests?:\s+(\d+)\s+passed,\s+(\d+)\s+failed", combined)
            )
            m_frac = list(
                re.finditer(r"\b(\d+)/(\d+)\s+(?:cases|surfaces|passed|scenarios)\b", stdout_s)
            )
            m_trans = re.search(r"\b(\d+)\s+oracle-checked\s+transitions\b", stdout_s)
            if m_kv:
                expected = int(m_kv.group(1))
                actual = int(m_kv.group(2))
            elif m_ut:
                expected = int(m_ut.group(1))
                m_skip = re.search(r"skipped=(\d+)", combined)
                skipped_cnt = int(m_skip.group(1)) if m_skip else 0
                if rc == 0:
                    actual = max(0, expected - skipped_cnt)
                    if skipped_cnt > 0:
                        status_override = "skipped"
                        extra_diags.append(
                            f"unittest reported skipped={skipped_cnt} tests (fail-closed)"
                        )
                else:
                    m_fail = re.search(r"failures=(\d+)", combined)
                    m_err = re.search(r"errors=(\d+)", combined)
                    bad = (int(m_fail.group(1)) if m_fail else 0) + (
                        int(m_err.group(1)) if m_err else 0
                    )
                    actual = max(0, expected - bad - skipped_cnt)
            elif m_kt:
                m = m_kt[-1]
                expected = int(m.group(1))
                actual = int(m.group(2))
            elif m_frac:
                m = m_frac[-1]
                actual = int(m.group(1))
                expected = int(m.group(2))
            elif m_trans:
                expected = int(m_trans.group(1))
                actual = expected if status == "pass" else 0
            else:
                expected = 1
                actual = 1 if status == "pass" else 0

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
    kova_tia = kova_tia_env or str(default_kova_tia)
    use_inprocess_tia = (
        not kova_tia_env
        or (Path(kova_tia_env).exists() and Path(kova_tia_env).resolve() == default_kova_tia)
    ) and default_kova_tia.is_file()
    quint_cached = os.environ.get("QUINT_CACHED") or str(lang_root / "scripts/quint-cached.sh")
    quint_manifest = os.environ.get("QUINT_MANIFEST") or str(lang_root / "specs/quint-manifest.tsv")
    m3_prof = os.environ.get("M3_PROF") or str(lang_root / "tools/m3_prof/m3_prof.py")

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
        Path(tempfile.mkdtemp(prefix="lang-gate.")) if tier == "deep" else None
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
                "env": {},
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
            assurance_specs = [
                (
                    "assurance_numeric_oracle",
                    os.environ.get("ASSURANCE_NUMERIC_ORACLE")
                    or str(lang_root / "kprove/assurance_numeric_oracle.py"),
                    "ieee754-fraction-oracle",
                ),
                (
                    "abi_manifest",
                    os.environ.get("CHECK_ABI_MANIFEST")
                    or str(lang_root / "scripts/check-abi-manifest.py"),
                    "abi-manifest",
                ),
                (
                    "warm_cold_matrix",
                    os.environ.get("WARM_COLD_MATRIX_TEST")
                    or str(lang_root / "kova_fork/test_warm_cold_matrix.sh"),
                    "warm-cold-matrix",
                ),
                (
                    "quint_replay",
                    os.environ.get("QUINT_REPLAY_TEST")
                    or str(lang_root / "aq_engine_slice/test_quint_replay.py"),
                    "quint-replay",
                ),
                (
                    "domain_property",
                    os.environ.get("DOMAIN_PROPERTY_TEST")
                    or str(lang_root / "libs/gpu_tokens/test_domain_property.py"),
                    "domain-property",
                ),
            ]
            for chk_id, raw_script, oracle_name in assurance_specs:
                sp = Path(raw_script)
                if sp.is_file():
                    assurance_script_paths.append(sp)
                if sp.suffix == ".py":
                    cmd = [sys.executable, str(sp)]
                elif sp.suffix == ".sh":
                    cmd = ["bash", str(sp)]
                else:
                    cmd = [str(sp)]
                steps.append(
                    {
                        "name": chk_id,
                        "cmd": cmd,
                        "cwd": str(lang_root),
                        "env": {},
                        "kind": "assurance_script",
                        "oracle": oracle_name,
                        "script_path": sp,
                        "require_script_exists": True,
                    }
                )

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

        # Execute steps fail-closed (with optional --fail-at-end).
        t_steps_start = time.monotonic()
        planning_ms = round((t_steps_start - T_GATE_START) * 1000.0, 2)
        tia_inproc_mod = None
        step_results: list[dict] = []
        step_status_by_name: dict[str, str] = {}
        failed_steps: list[str] = []
        last_proved_stdout = ""
        audited_macho_path: Path | None = None
        built_proved_artifact: Path | None = None
        overall_rc = 0
        total_steps = len(steps)

        if not json_mode:
            mode_note = " | fail-at-end" if fail_at_end else ""
            print(f"=== lang-gate --{tier} | package={pkg_dir}{mode_note} ===")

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
            t0 = time.monotonic()
            if st.get("inprocess_tia_argv") is not None and not st["env"]:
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
                        spec.loader.exec_module(mod)
                        tia_inproc_mod = mod
                    rc, stdout_s, stderr_s = tia_inproc_mod.execute_cli(
                        st["inprocess_tia_argv"],
                        base_cwd=Path(st["cwd"]),
                    )
                except OSError as exc:
                    rc = 127
                    stdout_s = ""
                    stderr_s = f"failed to execute {cmd[0]}: {exc}\n"
                    spawn_error = True
            else:
                try:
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
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)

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

            if spawn_error:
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
            scripts_dir = lang_root / "scripts"
            if str(scripts_dir) not in sys.path:
                sys.path.insert(0, str(scripts_dir))
            import evidence_v1  # lazy import: never loaded on default --fast

            git_sha, dirty = evidence_v1.collect_git_metadata(pkg_dir, fallback_root=lang_root)

            extra_source_files: list[Path] = []
            if tier == "assurance":
                extra_source_files.extend(assurance_script_paths)
            if any(st["name"] == "quint_manifest" for st in steps) or tier == "assurance":
                qm_path = Path(quint_manifest)
                if qm_path.is_file():
                    extra_source_files.append(qm_path)
            source_digest = evidence_v1.compute_source_digest(
                pkg_dir, extra_files=extra_source_files
            )
            target = evidence_v1.detect_target()

            tool_paths: dict[str, str | Path | None] = {"kova": kova_bin}
            uses_kprove = any(st.get("kind") == "kprove" for st in steps) or tier == "assurance"
            uses_proved = any(st.get("kind") == "kova_proved" for st in steps)
            uses_quint = (
                any(st.get("kind") == "quint_manifest" for st in steps) or tier == "assurance"
            )
            if uses_kprove:
                tool_paths["kprove"] = kprove_bin
                tool_paths["z3"] = os.environ.get("Z3_BIN") or shutil.which("z3")
            if tier in ("deep", "assurance"):
                tool_paths["cvc5"] = os.environ.get("CVC5_BIN") or shutil.which("cvc5")
            if uses_proved:
                tool_paths["kova_proved"] = kova_proved_bin
            if uses_quint:
                tool_paths["quint"] = resolve_quint_bin(lang_root)

            tool_versions, tool_digests = evidence_v1.collect_tool_metadata(tool_paths)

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
                eff_status = metrics["status_override"] or r["status"]
                r["status"] = eff_status
                if eff_status != "pass" and overall_rc == 0:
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
                evidence_checks.append(
                    evidence_v1.make_check_record(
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
                )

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
            )

            if evidence_out:
                out_path = Path(evidence_out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(evidence_doc, indent=2) + "\n", encoding="utf-8")

                if overall_rc == 0:
                    val_cmd = [
                        sys.executable,
                        str(lang_root / "scripts/evidence_v1.py"),
                        "validate",
                        str(out_path),
                    ]
                    if git_sha:
                        val_cmd.extend(["--expected-sha", git_sha])
                    if dirty and not cfg["require_clean"]:
                        val_cmd.append("--allow-dirty")
                    val_proc = subprocess.run(
                        val_cmd,
                        cwd=str(lang_root),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                    )
                    if val_proc.returncode != 0:
                        overall_rc = 7
                        evidence_validation_error = (
                            val_proc.stderr.strip() or val_proc.stdout.strip()
                        )
                        if not json_mode:
                            sys.stderr.write(
                                f"EVIDENCE VALIDATION FAILED ({out_path}):\n{evidence_validation_error}\n"
                            )
                else:
                    struct_res = evidence_v1.validate_structure(
                        evidence_doc,
                        expected_sha=git_sha if git_sha else None,
                        allow_dirty=True,
                    )
                    if not struct_res.ok:
                        evidence_validation_error = "; ".join(struct_res.errors)
                        if not json_mode:
                            sys.stderr.write(
                                f"EVIDENCE SCHEMA ERROR ({out_path}): {evidence_validation_error}\n"
                            )
            else:
                # --assurance without --evidence-out: still validate internally when passing.
                if overall_rc == 0:
                    in_mem_res = evidence_v1.validate_evidence(
                        evidence_doc,
                        expected_sha=git_sha if git_sha else None,
                        allow_dirty=(dirty and not cfg["require_clean"]),
                    )
                    if not in_mem_res.ok:
                        overall_rc = 7
                        evidence_validation_error = "; ".join(in_mem_res.errors)
                        if not json_mode:
                            sys.stderr.write(
                                f"EVIDENCE VALIDATION FAILED: {evidence_validation_error}\n"
                            )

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
                f"=== lang-gate --{tier}: {verdict} ({total_ms} ms total, {steps_ms} ms steps) ==="
            )

        sys.exit(overall_rc)
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
PY
