#!/usr/bin/env bash
# Unified Developer & Agent Gate CLI for the Kova + kprove + kova_proved + Quint + m3_prof stack.
#
# Tiers:
#   --fast  Tier 0 daily loop (0 ms SMT overhead by default; add --with-proof for warm kprove)
#   --pr    Tier 1 pre-commit/PR gate (sanitized tests + kprove --audit-callers + Quint manifest)
#   --deep  Tier 2 pre-merge/certification gate (sanitize + release tests + dual-solver kprove cert
#           + kova_proved --release build + optional m3_prof --audit-fn + Quint manifest)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LANG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

exec python3 - "$LANG_ROOT" "$@" <<'PY'
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


USAGE = """\
Usage: scripts/lang-gate.sh [--fast | --pr | --deep] [OPTIONS]

Tiers (mutually exclusive; default: --fast):
  --fast                     Tier 0 daily loop: kova-tia.py --run (when changed files given)
                             or kova test; 0 ms SMT overhead unless --with-proof is set
  --pr                       Tier 1 pre-commit/PR gate: sanitized tests + kprove --audit-callers
                             + quint-cached.sh --manifest (unless --no-quint)
  --deep                     Tier 2 certification gate: kova test --sanitize + kova test --release
                             + kprove --solver=both --emit-proof-cert + kova_proved build --release
                             (if fn main / export c) + optional m3_prof audit + Quint manifest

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
        elif arg in ("--fast", "--pr", "--deep"):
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
        elif arg == "--dry-run":
            cfg["dry_run"] = True
        elif arg == "--json":
            cfg["json"] = True
        else:
            fail_usage(f"unknown option: {arg}", json_hint)
        i += 1

    if cfg["tier"] is None:
        cfg["tier"] = "fast"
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
        # Fallback to unstaged diff if HEAD does not exist yet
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
                # Unknown/deleted file: be conservative and run full proof.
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
            # Manifest, lockfile, C header, or non-Kova file changed -> full proof.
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

    # 1. Prefer linked Mach-O dynamic library (.dylib) for C-ABI packages (symbolicated for otool).
    for p in candidates:
        if p.suffix == ".dylib":
            return p
    # 2. Otherwise prefer an executable binary (not .a/.h/.kproof).
    for p in candidates:
        if p.suffix in (".a", ".h", ".c", ".kproof", ".o", ".d", ".txt", ".json"):
            continue
        if os.access(p, os.X_OK):
            return p
    return None


def main() -> None:
    lang_root = Path(sys.argv[1]).resolve()
    cfg = parse_args(sys.argv[2:])
    json_mode: bool = cfg["json"]
    dry_run: bool = cfg["dry_run"]
    tier: str = cfg["tier"]
    pkg_dir = resolve_package_dir(cfg["package"], lang_root, json_mode)

    kova_bin = os.environ.get("KOVA_BIN") or shutil.which("kova") or ""
    kprove_bin = os.environ.get("KPROVE_BIN") or str(lang_root / "kprove/kova-out/release/kprove")
    kova_proved_bin = os.environ.get("KOVA_PROVED_BIN") or str(
        lang_root / "kova_fork/src_work/kova-out/release/kova_proved"
    )
    kova_tia = os.environ.get("KOVA_TIA") or str(lang_root / "scripts/kova-tia.py")
    quint_cached = os.environ.get("QUINT_CACHED") or str(lang_root / "scripts/quint-cached.sh")
    quint_manifest = os.environ.get("QUINT_MANIFEST") or str(lang_root / "specs/quint-manifest.tsv")
    m3_prof = os.environ.get("M3_PROF") or str(lang_root / "tools/m3_prof/m3_prof.py")

    if not kova_bin or not os.access(kova_bin, os.X_OK):
        fail_usage("kova executable not found (set KOVA_BIN or add kova to PATH)", json_mode)

    has_changed_selector = bool(cfg["changed"]) or cfg["changed_from_git"]
    has_buildable = package_has_buildable_entry(pkg_dir)

    if cfg["audit_fns"] and tier != "deep":
        fail_usage("--audit-fn is only supported in --deep mode", json_mode)
    if cfg["audit_fns"] and (cfg["no_proved"] or not has_buildable):
        fail_usage(
            "--audit-fn requires a kova_proved Mach-O build (package must have `fn main` or `export c`, and --no-proved must not be set)",
            json_mode,
        )

    scratch_dir = Path(tempfile.mkdtemp(prefix="lang-gate."))
    try:
        cert_path = (
            Path(cfg["cert_out"]).resolve()
            if cfg["cert_out"]
            else (scratch_dir / f"{pkg_dir.name}.kproof")
        )
        proved_out_dir = scratch_dir / "proved_out"

        affected_files = (
            resolve_affected_kova_files(
                pkg_dir, lang_root, cfg["changed"], cfg["changed_from_git"], cfg["git_ref"]
            )
            if has_changed_selector
            else None
        )

        # Build ordered plan of gate steps.
        steps: list[dict] = []

        def build_tia_or_test_step(name: str, sanitize: bool = False, release: bool = False) -> dict:
            if has_changed_selector and not release:
                cmd = [sys.executable, kova_tia, "--package", str(pkg_dir), "--run"]
                for csv in cfg["changed"]:
                    cmd.extend(["--changed", csv])
                if cfg["changed_from_git"]:
                    cmd.append("--changed-from-git")
                    if cfg["git_ref"]:
                        cmd.append(cfg["git_ref"])
                if sanitize:
                    cmd.append("--sanitize")
                if cfg["no_cache"]:
                    cmd.append("--no-cache")
                cmd.extend(["--kova", kova_bin])
                return {"name": name, "cmd": cmd, "cwd": str(lang_root), "env": {}}
            cmd = [kova_bin, "test"]
            if sanitize:
                cmd.append("--sanitize")
            if release:
                cmd.append("--release")
            if cfg["no_cache"]:
                cmd.append("--no-cache")
            return {"name": name, "cmd": cmd, "cwd": str(pkg_dir), "env": {}}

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
            return {
                "name": name,
                "cmd": cmd,
                "cwd": str(lang_root),
                "env": {},
                "check_ffi_audit": audit_callers,
            }

        def build_quint_step() -> dict:
            cmd = ["bash", quint_cached, f"--manifest={quint_manifest}"]
            if cfg["no_cache"]:
                cmd.append("--no-cache")
            return {"name": "quint_manifest", "cmd": cmd, "cwd": str(lang_root), "env": {}}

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
                }
            )
            steps.append(
                {
                    "name": "kova_test_release",
                    "cmd": [kova_bin, "test", "--release"]
                    + (["--no-cache"] if cfg["no_cache"] else []),
                    "cwd": str(pkg_dir),
                    "env": {},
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
                        }
                    )
            if not cfg["no_quint"]:
                steps.append(build_quint_step())

        if dry_run:
            results = [
                {
                    "name": st["name"],
                    "cmd": st["cmd"],
                    "cwd": st["cwd"],
                    "env": st["env"],
                    "status": "dry_run",
                    "rc": 0,
                    "elapsed_ms": 0.0,
                }
                for st in steps
            ]
            if json_mode:
                print(
                    json.dumps(
                        {
                            "tier": tier,
                            "package": str(pkg_dir),
                            "dry_run": True,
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
                    print(f"  [{idx}/{len(steps)}] {st['name']}: {full}")
            sys.exit(0)

        # Execute steps fail-closed.
        t_total_start = time.monotonic()
        step_results: list[dict] = []
        last_proved_stdout = ""
        overall_rc = 0
        total_steps = len(steps)

        if not json_mode:
            print(f"=== lang-gate --{tier} | package={pkg_dir} ===")

        for idx, st in enumerate(steps, 1):
            cmd = list(st["cmd"])
            if st.get("resolve_macho_placeholder"):
                artifact = find_macho_artifact(last_proved_stdout, proved_out_dir)
                if artifact is None:
                    err_msg = f"could not locate built Mach-O binary/dylib under {proved_out_dir} for m3_prof audit"
                    step_results.append(
                        {
                            "name": st["name"],
                            "cmd": cmd,
                            "status": "fail",
                            "rc": 2,
                            "elapsed_ms": 0.0,
                            "stdout": "",
                            "stderr": err_msg,
                        }
                    )
                    overall_rc = 2
                    if not json_mode:
                        sys.stderr.write(f"  [{idx}/{total_steps}] FAIL {st['name']}: {err_msg}\n")
                    break
                cmd = [str(artifact) if tok == "<built-macho-artifact>" else tok for tok in cmd]

            env = os.environ.copy()
            env.update(st["env"])
            if not json_mode:
                print(f"[{idx}/{total_steps}] {st['name']} ...")

            t0 = time.monotonic()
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
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)

            extra_fail_reason = ""
            if rc == 0 and st.get("check_ffi_audit"):
                if "AUDIT [ffi-boundary-requires]" in stdout_s:
                    rc = 5
                    extra_fail_reason = "kprove boundary audit reported unproved FFI preconditions (AUDIT [ffi-boundary-requires])"
            if rc == 0 and st.get("check_proved_log"):
                last_proved_stdout = stdout_s
                for line in stderr_s.splitlines():
                    if "kova-proved:" in line and "verified cert" not in line:
                        rc = 6
                        extra_fail_reason = f"kova_proved certificate verification issue: {line.strip()}"
                        break

            if extra_fail_reason:
                stderr_s = (stderr_s + "\n" + extra_fail_reason).strip() + "\n"

            status = "pass" if rc == 0 else "fail"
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

            if not json_mode:
                if stdout_s.strip():
                    for ln in stdout_s.strip().splitlines()[-12:]:
                        print(f"    {ln}")
                if stderr_s.strip() and rc != 0:
                    for ln in stderr_s.strip().splitlines()[-12:]:
                        sys.stderr.write(f"    {ln}\n")
                label = "PASS" if rc == 0 else f"FAIL (rc={rc})"
                print(f"  -> {label} [{elapsed_ms} ms]")

            if rc != 0:
                overall_rc = rc
                break

        total_ms = round((time.monotonic() - t_total_start) * 1000.0, 2)
        if json_mode:
            payload = {
                "tier": tier,
                "package": str(pkg_dir),
                "dry_run": False,
                "ok": overall_rc == 0,
                "exit_code": overall_rc,
                "total_elapsed_ms": total_ms,
                "cert_path": str(cert_path) if (tier == "deep" and cfg["cert_out"]) else None,
                "steps": step_results,
            }
            print(json.dumps(payload, indent=2))
        else:
            verdict = "PASS" if overall_rc == 0 else f"FAIL (exit={overall_rc})"
            print(f"=== lang-gate --{tier}: {verdict} ({total_ms} ms) ===")

        sys.exit(overall_rc)
    finally:
        shutil.rmtree(scratch_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
PY
