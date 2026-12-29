#!/usr/bin/env python3
"""Assurance Layer Pillar 4: Differential warm vs --no-cache Native Toolchain Matrix.

Drives the real `kova_proved`, `kbind/kbind.py`, and native `clang`/`ld64` across
10 structured mutation cases covering native toolchain bug classes from R1-R8.
Every case runs in an isolated TemporaryDirectory with isolated
XDG_CACHE_HOME and verifies:
  1. Unchanged warm release builds hit `kova-noop-rel-v3` (inode preserved, v3
     stamp verified, fast) where cacheable.
  2. Mutated warm release builds match fresh `--no-cache` cold oracle builds
     (and native `clang`/`ld64` reference binaries where applicable) on exact
     exit code and stdout, AND reflect the mutation (never stale).
  3. Emits machine-verifiable `kova-evidence-v1` JSON via `--json` and/or
     `--evidence-out=<path>`, with fail-closed exit status and `--fail-at-end`.

Pure Python 3 stdlib (zero third-party runtime dependencies).
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator


SCHEMA_VERSION = "kova-evidence-v1"
BUILD_RECEIPT_SCHEMA = "kova-proved-build-receipt-v1"
HOST_REQUIRED_TOOLS = ("clang", "libtool", "nm", "python")
# M09 uses kbind's clang++ and xcrun; ar is its conditional archive fallback.
# Capture optional PATH candidates without claiming that every one was invoked.
HOST_OPTIONAL_TOOLS = ("clang++", "xcrun", "ar", "git", "bash")
HOST_TOOLS_SCOPE = (
    "Hashes of available PATH-resolved entrypoint files and the Python interpreter, "
    "not an invocation trace. macOS entrypoints may be dispatch stubs; the dispatched "
    "tools, implicit SDK, headers, linker and other transitive inputs are not hashed. "
    "Null optional entries mean no PATH candidate was found."
)
NOOP_STAMP_SCHEMA = "kova-noop-rel-v3"
NOOP_CACHE_SUBDIR = Path("kova") / "noop-rel-v3"
DEFAULT_NOOP_MAX_MS = 1000.0
MAX_MATRIX_JOBS = 4
M10_OVERFLOW_RC = -signal.SIGABRT
# The checked_inc fixture below is kept at this source location.  A launch
# failure, unrelated signal, or another panic is not the expected outcome.
M10_OVERFLOW_STDERR = "panic: integer overflow at src/main.kova:5:14\n"

STRIP_ENV_KEYS = (
    "CC",
    "CXX",
    "CPATH",
    "C_INCLUDE_PATH",
    "CPLUS_INCLUDE_PATH",
    "OBJC_INCLUDE_PATH",
    "OBJCPLUS_INCLUDE_PATH",
    "LIBRARY_PATH",
    "DYLD_LIBRARY_PATH",
    "DYLD_FALLBACK_LIBRARY_PATH",
    "KOVA_PROVED_CERT",
    "KOVA_PROVED_LOG",
    "CFLAGS",
    "CPPFLAGS",
    "LDFLAGS",
    "OBJCFLAGS",
    "MACOSX_DEPLOYMENT_TARGET",
    "SOURCE_DATE_EPOCH",
    "XDG_CACHE_HOME",
)


class MatrixCheckError(AssertionError):
    """Raised when a differential warm-vs-cold invariant fails."""


@dataclasses.dataclass
class CmdResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_ms: float


@dataclasses.dataclass
class NoopHitRecord:
    verified: bool
    stamp_schema: str
    stamp_count: int
    inode_before: int
    inode_after: int
    inode_preserved: bool
    sha_preserved: bool
    latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class StepRecord:
    step: str
    warm_build_ms: float
    cold_build_ms: float
    warm_rc: int
    cold_rc: int
    warm_stdout: str
    cold_stdout: str
    ref_rc: int | None = None
    ref_stdout: str | None = None
    behavior_changed: bool | None = None
    warm_inode_changed: bool | None = None
    ok: bool = True
    notes: str = ""
    warm_artifact_sha256: str | None = None
    cold_artifact_sha256: str | None = None
    ref_artifact_sha256: str | None = None
    warm_stderr: str = ""
    cold_stderr: str = ""
    ref_stderr: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class CaseTracker:
    id: str
    bug_class: str
    description: str
    warm_duration_ms: float = 0.0
    cold_duration_ms: float = 0.0
    warm_noop_ms: float | None = None
    noop_hit: NoopHitRecord | None = None
    steps: list[StepRecord] = dataclasses.field(default_factory=list)
    validations: list[dict[str, Any]] = dataclasses.field(default_factory=list)

    def record_step(self, step: StepRecord) -> None:
        self.steps.append(step)
        self.validations.append({"id": f"step:{step.step}", "ok": step.ok})

    def record_aux(self, name: str, **details: Any) -> None:
        # Called only after the actual independent check succeeds.
        self.validations.append({"id": f"aux:{name}", "ok": True, "details": details})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def file_inode(path: Path) -> int:
    return os.stat(path).st_ino


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_executable(path: Path, text: str) -> None:
    write_text(path, text)
    path.chmod(0o755)


def noop_stamp_key_hex(bin_path: Path) -> str:
    real = os.path.realpath(bin_path)
    h = hashlib.sha256()
    h.update(b"kova-noop-rel-v3-key\x00")
    h.update(real.encode("utf-8"))
    return h.hexdigest()


def parse_v3_stamp(stamp_path: Path) -> dict[str, str]:
    raw = stamp_path.read_text(encoding="utf-8")
    if not raw.endswith("\n"):
        raise MatrixCheckError(f"v3 stamp missing trailing newline: {stamp_path}")
    lines = raw[:-1].split("\n")
    if len(lines) != 5:
        raise MatrixCheckError(f"v3 stamp expected 5 lines, got {len(lines)}: {stamp_path}")
    if lines[0] != NOOP_STAMP_SCHEMA:
        raise MatrixCheckError(
            f"v3 stamp schema mismatch: expected {NOOP_STAMP_SCHEMA!r}, got {lines[0]!r}"
        )
    parsed: dict[str, str] = {"schema": lines[0]}
    for key, line in zip(("input_sha256", "output_sha256", "output_size", "stamp_sha256"), lines[1:]):
        if not line.startswith(f"{key}="):
            raise MatrixCheckError(f"malformed v3 stamp field {key}: {stamp_path}")
        parsed[key] = line.removeprefix(f"{key}=")
    if not all(valid_sha256(parsed[key]) for key in ("input_sha256", "output_sha256", "stamp_sha256")):
        raise MatrixCheckError(f"invalid v3 stamp digest: {stamp_path}")
    if not parsed["output_size"].isascii() or not parsed["output_size"].isdigit() or int(parsed["output_size"]) <= 0:
        raise MatrixCheckError(f"invalid v3 stamp size: {stamp_path}")
    body = "\n".join(lines[:4]) + "\n"
    checksum = hashlib.sha256(b"kova-noop-rel-v3-stamp\n" + body.encode("utf-8")).hexdigest()
    if checksum != parsed["stamp_sha256"]:
        raise MatrixCheckError(f"v3 stamp checksum mismatch: {stamp_path}")
    return parsed


class MatrixHarness:
    def __init__(self, kova_proved: Path, kbind: Path) -> None:
        self.kova_proved = kova_proved.resolve()
        self.kbind = kbind.resolve()
        if not self.kova_proved.is_file() or not os.access(self.kova_proved, os.X_OK):
            raise FileNotFoundError(f"Executable kova_proved not found at {self.kova_proved}")
        if not self.kbind.is_file():
            raise FileNotFoundError(f"kbind.py not found at {self.kbind}")
        self.kova_proved_sha256 = sha256_file(self.kova_proved)
        self.kbind_sha256 = sha256_file(self.kbind)
        self._stop_event: threading.Event | None = None

    def check_cancelled(self) -> None:
        if self._stop_event is not None and self._stop_event.is_set():
            raise MatrixCheckError("matrix execution cancelled")

    def clean_env(self, extra: dict[str, str | None] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        for k in STRIP_ENV_KEYS:
            env.pop(k, None)
        for k in list(env.keys()):
            if k.startswith(("KOVA_INTERNAL_", "KOVA_TRACE_", "KOVA_SELFHOST_", "KOVA_DEBUG_")):
                env.pop(k, None)
        if extra:
            for k, v in extra.items():
                if v is None:
                    env.pop(k, None)
                else:
                    env[k] = v
        return env

    def run_cmd(
        self,
        argv: list[str],
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float = 180.0,
    ) -> CmdResult:
        self.check_cancelled()
        t0 = time.perf_counter()
        # Inherit the caller's process group: terminal Ctrl-C and the outer
        # Assurance gate's group timeout must still reach nested tool processes.
        proc = subprocess.run(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        self.check_cancelled()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return CmdResult(
            argv=argv,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            duration_ms=dt_ms,
        )

    def must_run(
        self,
        argv: list[str],
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        label: str = "command",
    ) -> CmdResult:
        res = self.run_cmd(argv, cwd=cwd, env=env)
        if res.returncode != 0:
            raise MatrixCheckError(
                f"{label} failed (rc={res.returncode}): {' '.join(argv)}\n"
                f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
            )
        return res

    def build_warm(
        self,
        pkg_dir: Path,
        warm_cache: Path,
        *,
        extra_env: dict[str, str | None] | None = None,
        extra_args: list[str] | None = None,
    ) -> CmdResult:
        warm_cache.mkdir(parents=True, exist_ok=True)
        merged: dict[str, str | None] = {"XDG_CACHE_HOME": str(warm_cache)}
        if extra_env:
            merged.update(extra_env)
        env = self.clean_env(merged)
        cmd = [str(self.kova_proved), "build", "--release", *(extra_args or [])]
        return self.must_run(cmd, cwd=pkg_dir, env=env, label="warm kova_proved build --release")

    def build_cold(
        self,
        pkg_dir: Path,
        cold_cache: Path,
        cold_out_dir: Path,
        *,
        extra_env: dict[str, str | None] | None = None,
        extra_args: list[str] | None = None,
    ) -> CmdResult:
        if cold_out_dir.exists():
            shutil.rmtree(cold_out_dir)
        cold_out_dir.mkdir(parents=True, exist_ok=True)
        cold_cache.mkdir(parents=True, exist_ok=True)
        merged: dict[str, str | None] = {"XDG_CACHE_HOME": str(cold_cache)}
        if extra_env:
            merged.update(extra_env)
        env = self.clean_env(merged)
        cmd = [
            str(self.kova_proved),
            "build",
            "--release",
            "--no-cache",
            f"--out-dir={cold_out_dir}",
            *(extra_args or []),
        ]
        res = self.must_run(
            cmd,
            cwd=pkg_dir,
            env=env,
            label="cold kova_proved build --release --no-cache",
        )
        stamps = list((cold_cache / NOOP_CACHE_SUBDIR).glob("*.stamp"))
        if stamps:
            raise MatrixCheckError(
                f"--no-cache build unexpectedly wrote {len(stamps)} noop-rel-v3 stamp(s) in {cold_cache}"
            )
        return res

    def count_v3_stamps(self, cache_dir: Path) -> int:
        d = cache_dir / NOOP_CACHE_SUBDIR
        if not d.exists():
            return 0
        return len(list(d.glob("*.stamp")))

    def verify_noop_v3_hit(
        self,
        pkg_dir: Path,
        bin_path: Path,
        warm_cache: Path,
        *,
        extra_env: dict[str, str | None] | None = None,
        max_latency_ms: float = DEFAULT_NOOP_MAX_MS,
    ) -> NoopHitRecord:
        if not bin_path.is_file():
            raise MatrixCheckError(f"Expected warm binary at {bin_path} before noop check")
        stamp_dir = warm_cache / NOOP_CACHE_SUBDIR
        stamp_key = noop_stamp_key_hex(bin_path)
        stamp_path = stamp_dir / f"{stamp_key}.stamp"
        if not stamp_path.is_file():
            existing = list(stamp_dir.glob("*.stamp")) if stamp_dir.exists() else []
            raise MatrixCheckError(
                f"Expected kova-noop-rel-v3 stamp at {stamp_path} (found {len(existing)} stamps)"
            )
        parsed = parse_v3_stamp(stamp_path)
        stamp_count = len(list(stamp_dir.glob("*.stamp")))

        ino_before = file_inode(bin_path)
        sha_before = sha256_file(bin_path)
        if parsed["output_sha256"] != sha_before:
            raise MatrixCheckError(
                f"v3 stamp output_sha256 ({parsed['output_sha256']}) != binary sha256 ({sha_before})"
            )
        if int(parsed["output_size"]) != bin_path.stat().st_size:
            raise MatrixCheckError("v3 stamp output_size does not match binary size")

        res = self.build_warm(pkg_dir, warm_cache, extra_env=extra_env)

        ino_after = file_inode(bin_path)
        sha_after = sha256_file(bin_path)
        inode_preserved = ino_after == ino_before
        sha_preserved = sha_after == sha_before

        if not inode_preserved:
            raise MatrixCheckError(
                f"Unchanged warm build missed kova-noop-rel-v3: inode changed {ino_before} -> {ino_after}"
            )
        if not sha_preserved:
            raise MatrixCheckError("Unchanged warm build altered output binary SHA-256")
        if res.duration_ms > max_latency_ms:
            raise MatrixCheckError(
                f"Warm noop hit too slow: {res.duration_ms:.2f}ms > {max_latency_ms:.2f}ms"
            )

        return NoopHitRecord(
            verified=True,
            stamp_schema=parsed["schema"],
            stamp_count=stamp_count,
            inode_before=ino_before,
            inode_after=ino_after,
            inode_preserved=inode_preserved,
            sha_preserved=sha_preserved,
            latency_ms=round(res.duration_ms, 3),
        )

    def track_noop(
        self,
        tracker: CaseTracker,
        name: str,
        pkg_dir: Path,
        bin_path: Path,
        warm_cache: Path,
        *,
        extra_env: dict[str, str | None] | None = None,
        primary: bool = False,
    ) -> None:
        noop = self.verify_noop_v3_hit(pkg_dir, bin_path, warm_cache, extra_env=extra_env)
        tracker.record_aux(name, cacheable=True, noop=noop.to_dict())
        if primary:
            tracker.noop_hit = noop
            tracker.warm_noop_ms = noop.latency_ms

    def assert_no_stamps(self, name: str, cache: Path) -> None:
        count = self.count_v3_stamps(cache)
        if count != 0:
            raise MatrixCheckError(f"{name}: unexpectedly wrote {count} noop-rel-v3 stamp(s)")

    def require_no_stamps(self, tracker: CaseTracker, name: str, cache: Path) -> None:
        self.assert_no_stamps(name, cache)
        tracker.record_aux(name, stamp_count=0)

    def track_uncacheable_wrapper(
        self, tracker: CaseTracker, name: str, pkg_dir: Path, bin_path: Path,
        warm_cache: Path, *, extra_env: dict[str, str | None], expected_stdout: str,
    ) -> None:
        # macOS #! drivers are deliberately excluded from noop-rel-v3 because
        # they can introduce linker inputs outside the recognized cache key.
        # An unchanged repeat must still produce exactly the same behavior and
        # bytes, but a shortcut hit/inode preservation is NOT expected.
        self.assert_no_stamps(name, warm_cache)
        before = sha256_file(bin_path)
        res = self.build_warm(pkg_dir, warm_cache, extra_env=extra_env)
        after = sha256_file(bin_path)
        run = self.run_binary(bin_path)
        if run.returncode != 0 or run.stdout != expected_stdout:
            raise MatrixCheckError(f"{name}: unchanged wrapper rebuild returned {run.returncode}, {run.stdout!r}; expected 0, {expected_stdout!r}")
        if after != before or sha256_file(bin_path) != after:
            raise MatrixCheckError(f"{name}: unchanged wrapper rebuild or execution changed output bytes")
        self.assert_no_stamps(name, warm_cache)
        tracker.warm_duration_ms = round(tracker.warm_duration_ms + res.duration_ms, 3)
        tracker.record_aux(name, cacheable=False, stamp_count=0, repeat_returncode=run.returncode,
                           repeat_stdout=run.stdout, repeat_artifact_sha256=after,
                           repeat_build_ms=round(res.duration_ms, 3))

    def run_binary(self, bin_path: Path, args: list[str] | None = None) -> CmdResult:
        return self.run_cmd([str(bin_path), *(args or [])], env=self.clean_env())

    def diff_step(
        self,
        tracker: CaseTracker,
        *,
        step_name: str,
        warm_bin: Path,
        cold_bin: Path,
        warm_build_ms: float,
        cold_build_ms: float,
        run_args: list[str] | None = None,
        ref_bin: Path | None = None,
        expected_stdout: str | None = None,
        expected_rc: int | None = None,
        expected_stderr: str | None = None,
        prev_outcome: tuple[int, str] | None = None,
        expect_change: bool = False,
        prev_inode: int | None = None,
        expect_rebuild: bool = False,
        notes: str = "",
    ) -> tuple[int, str]:
        warm_sha = sha256_file(warm_bin)
        cold_sha = sha256_file(cold_bin)
        ref_sha = sha256_file(ref_bin) if ref_bin is not None else None
        warm_run = self.run_binary(warm_bin, run_args)
        cold_run = self.run_binary(cold_bin, run_args)
        ref_run = self.run_binary(ref_bin, run_args) if ref_bin is not None else None

        warm_ino_changed: bool | None = None
        if prev_inode is not None:
            warm_ino_changed = file_inode(warm_bin) != prev_inode

        outcome = (warm_run.returncode, warm_run.stdout)
        changed = (outcome != prev_outcome) if prev_outcome is not None else None

        tracker.warm_duration_ms = round(tracker.warm_duration_ms + warm_build_ms, 3)
        tracker.cold_duration_ms = round(tracker.cold_duration_ms + cold_build_ms, 3)

        errors: list[str] = []
        if sha256_file(warm_bin) != warm_sha or sha256_file(cold_bin) != cold_sha:
            errors.append("warm or cold executable changed during execution")
        if ref_bin is not None and sha256_file(ref_bin) != ref_sha:
            errors.append("native reference executable changed during execution")
        if warm_run.returncode != cold_run.returncode:
            errors.append(
                f"exit code mismatch: warm={warm_run.returncode} vs cold={cold_run.returncode}"
            )
        if warm_run.stdout != cold_run.stdout:
            errors.append(
                f"stdout mismatch: warm={warm_run.stdout!r} vs cold={cold_run.stdout!r}"
            )
        if ref_run is not None:
            if warm_run.returncode != ref_run.returncode:
                errors.append(
                    f"exit code mismatch vs native clang/ld64 ref: warm={warm_run.returncode} vs ref={ref_run.returncode}"
                )
            if warm_run.stdout != ref_run.stdout:
                errors.append(
                    f"stdout mismatch vs native clang/ld64 ref: warm={warm_run.stdout!r} vs ref={ref_run.stdout!r}"
                )
        if expected_rc is not None and warm_run.returncode != expected_rc:
            errors.append(f"expected rc={expected_rc}, got warm={warm_run.returncode}")
        if expected_stderr is not None:
            for label, run in (("warm", warm_run), ("cold", cold_run), ("ref", ref_run)):
                if run is not None and run.stderr != expected_stderr:
                    errors.append(f"expected stderr={expected_stderr!r}, got {label}={run.stderr!r}")
        if expected_stdout is not None and warm_run.stdout != expected_stdout:
            errors.append(f"expected stdout={expected_stdout!r}, got warm={warm_run.stdout!r}")
        if expect_change and prev_outcome is not None and not changed:
            errors.append(
                f"STALE WARM BUILD: outcome {outcome!r} did not change from previous {prev_outcome!r}"
            )
        if expect_rebuild and prev_inode is not None and not warm_ino_changed:
            errors.append("STALE WARM BUILD: output binary inode did not change after mutation")

        rec = StepRecord(
            step=step_name,
            warm_build_ms=round(warm_build_ms, 3),
            cold_build_ms=round(cold_build_ms, 3),
            warm_rc=warm_run.returncode,
            cold_rc=cold_run.returncode,
            warm_stdout=warm_run.stdout.strip(),
            cold_stdout=cold_run.stdout.strip(),
            ref_rc=ref_run.returncode if ref_run is not None else None,
            ref_stdout=ref_run.stdout.strip() if ref_run is not None else None,
            behavior_changed=changed,
            warm_inode_changed=warm_ino_changed,
            ok=len(errors) == 0,
            notes=notes,
            warm_artifact_sha256=warm_sha,
            cold_artifact_sha256=cold_sha,
            ref_artifact_sha256=ref_sha,
            warm_stderr=warm_run.stderr,
            cold_stderr=cold_run.stderr,
            ref_stderr=ref_run.stderr if ref_run is not None else None,
        )
        tracker.record_step(rec)
        if errors:
            raise MatrixCheckError(f"[{tracker.id}:{step_name}] " + "; ".join(errors))
        return outcome

    def clang_compile_obj(
        self,
        src: Path,
        obj: Path,
        *,
        objc: bool = False,
        extra_flags: list[str] | None = None,
    ) -> None:
        cmd = ["clang", "-O2"]
        if extra_flags:
            cmd.extend(extra_flags)
        if objc:
            cmd.append("-fobjc-arc")
        cmd.extend(["-c", str(src), "-o", str(obj)])
        self.must_run(cmd, label=f"clang -c {src.name}")

    def make_static_archive(self, archive: Path, objs: list[Path]) -> None:
        archive.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["libtool", "-static", "-D", "-o", str(archive), *(str(o) for o in objs)]
        self.must_run(cmd, label=f"libtool {archive.name}")

    def make_dylib(self, src: Path, dylib: Path, *, objc: bool = True) -> None:
        dylib.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["clang", "-O2"]
        if objc:
            cmd.extend(["-fobjc-arc", "-framework", "Foundation"])
        cmd.extend(["-dynamiclib", "-install_name", str(dylib), str(src), "-o", str(dylib)])
        self.must_run(cmd, label=f"clang -dynamiclib {dylib.name}")

    def link_native_clang_ref(
        self,
        main_c: Path,
        out_bin: Path,
        *,
        cc_str: str | None = None,
        lib_name: str,
        extra_env: dict[str, str | None] | None = None,
        objc_flag: bool = True,
    ) -> Path:
        out_bin.parent.mkdir(parents=True, exist_ok=True)
        cc_words = shlex.split(cc_str) if cc_str else ["clang"]
        cmd = [
            *cc_words,
            "-O2",
            str(main_c),
            f"-l{lib_name}",
            "-framework",
            "Foundation",
        ]
        if objc_flag:
            cmd.append("-ObjC")
        cmd.extend(["-o", str(out_bin)])
        self.must_run(cmd, env=self.clean_env(extra_env), label=f"native clang ref ({out_bin.name})")
        return out_bin


# ==============================================================================
# Matrix Cases M01 - M10
# ==============================================================================


def case_m01_noop_hit_c_objc(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M01: Unchanged C + ObjC package hits kova-noop-rel-v3 (inode preserved, v3 stamp, fast)."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m01_") as td:
        base = Path(td)
        pkg = base / "m01_app"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"

        write_text(
            pkg / "kova.toml",
            """name = "m01_app"
version = "0.1.0"

[c]
sources = ["native/c_part.c", "native/objc_part.m"]
frameworks = ["Foundation"]
""",
        )
        write_text(
            pkg / "c.h",
            """#include <stdint.h>
int32_t m01_c_val(void);
int32_t m01_objc_val(void);
""",
        )
        write_text(pkg / "native" / "c_part.h", "#define M01_C_CONST 101\n")
        write_text(
            pkg / "native" / "c_part.c",
            """#include "c_part.h"
#include <stdint.h>
int32_t m01_c_val(void) { return M01_C_CONST; }
""",
        )
        write_text(pkg / "native" / "objc_part.h", "#define M01_OBJC_CONST 202\n")
        write_text(
            pkg / "native" / "objc_part.m",
            """#import <Foundation/Foundation.h>
#import "objc_part.h"
#include <stdint.h>
int32_t m01_objc_val(void) {
    @autoreleasepool {
        return [@(M01_OBJC_CONST) intValue];
    }
}
""",
        )
        write_text(
            pkg / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(thread_bound)
fn read_vals(cv: mut i32, mv: mut i32) {
    cv.* = c::m01_c_val()
    mv.* = c::m01_objc_val()
}

fn main(io: std::Io) !std::IoError {
    var cv: i32 = 0
    var mv: i32 = 0
    read_vals(mut cv, mut mv)
    try stdout::print("c=${cv} objc=${mv}\\n", io)
}
""",
        )

        warm_bin = pkg / "kova-out" / "release" / "m01_app"
        w0 = h.build_warm(pkg, warm_cache)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir)
        out0 = h.diff_step(
            tracker,
            step_name="baseline_c_objc",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m01_app",
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="c=101 objc=202\n",
            expected_rc=0,
        )

        h.track_noop(tracker, "baseline_noop", pkg, warm_bin, warm_cache, primary=True)

        # Mutate both C and ObjC headers to confirm invalidation is live
        ino_before = file_inode(warm_bin)
        write_text(pkg / "native" / "c_part.h", "#define M01_C_CONST 404\n")
        write_text(pkg / "native" / "objc_part.h", "#define M01_OBJC_CONST 303\n")
        w1 = h.build_warm(pkg, warm_cache)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir)
        h.diff_step(
            tracker,
            step_name="mutated_c_objc_headers",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m01_app",
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="c=404 objc=303\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino_before,
            expect_rebuild=True,
        )

        # Second unchanged warm no-op after mutation also hits v3
        h.track_noop(tracker, "post_mutation_noop", pkg, warm_bin, warm_cache)


def case_m02_optional_header_create_remove_shadow(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M02 (R1-04): Optional header appears in higher-priority search dir, then removed."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m02_") as td:
        base = Path(td)
        pkg = base / "m02_app"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        inc_hi = base / "inc_hi"
        inc_lo = base / "inc_lo"
        inc_hi.mkdir()
        inc_lo.mkdir()

        write_text(
            pkg / "kova.toml",
            """name = "m02_app"
version = "0.1.0"

[c]
sources = ["csrc/use.c"]
""",
        )
        write_text(
            pkg / "c.h",
            """#include <stdint.h>
int32_t m02_shad_val(void);
""",
        )
        write_text(inc_lo / "qopt.h", "#define QOPT_VAL 10\n")
        write_text(inc_lo / "aopt.h", "#define AOPT_VAL 100\n")
        write_text(
            pkg / "csrc" / "use.c",
            """#include "qopt.h"
#include <aopt.h>
#include <stdint.h>
int32_t m02_shad_val(void) { return QOPT_VAL + AOPT_VAL; }
""",
        )
        write_text(
            pkg / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(never_blocks)
fn read_shad() i32 {
    return c::m02_shad_val()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_shad()
    try stdout::print("shad=${v}\\n", io)
}
""",
        )

        env_cpath = {"CPATH": f"{inc_hi}:{inc_lo}"}
        warm_bin = pkg / "kova-out" / "release" / "m02_app"

        # State 0: baseline
        w0 = h.build_warm(pkg, warm_cache, extra_env=env_cpath)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir, extra_env=env_cpath)
        out0 = h.diff_step(
            tracker,
            step_name="baseline_unshadowed",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m02_app",
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="shad=110\n",
            expected_rc=0,
        )
        h.track_noop(tracker, "baseline_noop", pkg, warm_bin, warm_cache,
                     extra_env=env_cpath, primary=True)

        # State 1: angled optional header appears in higher-priority CPATH dir
        ino1 = file_inode(warm_bin)
        write_text(inc_hi / "aopt.h", "#define AOPT_VAL 200\n")
        w1 = h.build_warm(pkg, warm_cache, extra_env=env_cpath)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir, extra_env=env_cpath)
        out1 = h.diff_step(
            tracker,
            step_name="shadow_angled_cpath_hi",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m02_app",
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="shad=210\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino1,
            expect_rebuild=True,
        )

        # State 2: quoted optional header appears in local csrc/ shadowing inc_lo/qopt.h
        ino2 = file_inode(warm_bin)
        write_text(pkg / "csrc" / "qopt.h", "#define QOPT_VAL 30\n")
        w2 = h.build_warm(pkg, warm_cache, extra_env=env_cpath)
        c2_dir = base / "cold_2"
        c2 = h.build_cold(pkg, cold_cache, c2_dir, extra_env=env_cpath)
        out2 = h.diff_step(
            tracker,
            step_name="shadow_quoted_local_dir",
            warm_bin=warm_bin,
            cold_bin=c2_dir / "m02_app",
            warm_build_ms=w2.duration_ms,
            cold_build_ms=c2.duration_ms,
            expected_stdout="shad=230\n",
            expected_rc=0,
            prev_outcome=out1,
            expect_change=True,
            prev_inode=ino2,
            expect_rebuild=True,
        )

        # State 3: remove both shadowing headers -> reverts cleanly to 110
        ino3 = file_inode(warm_bin)
        (inc_hi / "aopt.h").unlink()
        (pkg / "csrc" / "qopt.h").unlink()
        w3 = h.build_warm(pkg, warm_cache, extra_env=env_cpath)
        c3_dir = base / "cold_3"
        c3 = h.build_cold(pkg, cold_cache, c3_dir, extra_env=env_cpath)
        h.diff_step(
            tracker,
            step_name="remove_shadowing_headers",
            warm_bin=warm_bin,
            cold_bin=c3_dir / "m02_app",
            warm_build_ms=w3.duration_ms,
            cold_build_ms=c3.duration_ms,
            expected_stdout="shad=110\n",
            expected_rc=0,
            prev_outcome=out2,
            expect_change=True,
            prev_inode=ino3,
            expect_rebuild=True,
        )


def case_m03_c_vs_objc_include_paths(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M03 (R2-01): Distinct C_INCLUDE_PATH vs OBJC_INCLUDE_PATH header edits."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m03_") as td:
        base = Path(td)
        pkg = base / "m03_app"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        c_inc = base / "c_only_inc"
        objc_inc = base / "objc_only_inc"

        write_text(c_inc / "lang_shared.h", "#define LANG_SHARED_VAL 100\n")
        write_text(objc_inc / "lang_shared.h", "#define LANG_SHARED_VAL 200\n")
        write_text(
            pkg / "kova.toml",
            """name = "m03_app"
version = "0.1.0"

[c]
sources = ["native/c_side.c", "native/m_side.m"]
frameworks = ["Foundation"]
""",
        )
        write_text(
            pkg / "c.h",
            """#include <stdint.h>
int32_t m03_c_side(void);
int32_t m03_m_side(void);
""",
        )
        write_text(
            pkg / "native" / "c_side.c",
            """#include <lang_shared.h>
#include <stdint.h>
int32_t m03_c_side(void) { return LANG_SHARED_VAL; }
""",
        )
        write_text(
            pkg / "native" / "m_side.m",
            """#import <Foundation/Foundation.h>
#import <lang_shared.h>
#include <stdint.h>
int32_t m03_m_side(void) {
    @autoreleasepool {
        return [@(LANG_SHARED_VAL) intValue];
    }
}
""",
        )
        write_text(
            pkg / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(thread_bound)
fn read_both(cv: mut i32, mv: mut i32) {
    cv.* = c::m03_c_side()
    mv.* = c::m03_m_side()
}

fn main(io: std::Io) !std::IoError {
    var cv: i32 = 0
    var mv: i32 = 0
    read_both(mut cv, mut mv)
    try stdout::print("c=${cv} m=${mv}\\n", io)
}
""",
        )

        env_inc = {"C_INCLUDE_PATH": str(c_inc), "OBJC_INCLUDE_PATH": str(objc_inc)}
        warm_bin = pkg / "kova-out" / "release" / "m03_app"

        # Baseline
        w0 = h.build_warm(pkg, warm_cache, extra_env=env_inc)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir, extra_env=env_inc)
        out0 = h.diff_step(
            tracker,
            step_name="baseline_split_include_paths",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m03_app",
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="c=100 m=200\n",
            expected_rc=0,
        )
        h.track_noop(tracker, "baseline_noop", pkg, warm_bin, warm_cache,
                     extra_env=env_inc, primary=True)

        # Mutate ONLY OBJC_INCLUDE_PATH/lang_shared.h
        ino1 = file_inode(warm_bin)
        write_text(objc_inc / "lang_shared.h", "#define LANG_SHARED_VAL 777\n")
        w1 = h.build_warm(pkg, warm_cache, extra_env=env_inc)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir, extra_env=env_inc)
        out1 = h.diff_step(
            tracker,
            step_name="edit_objc_include_path_only",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m03_app",
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="c=100 m=777\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino1,
            expect_rebuild=True,
        )

        # Mutate ONLY C_INCLUDE_PATH/lang_shared.h
        ino2 = file_inode(warm_bin)
        write_text(c_inc / "lang_shared.h", "#define LANG_SHARED_VAL 555\n")
        w2 = h.build_warm(pkg, warm_cache, extra_env=env_inc)
        c2_dir = base / "cold_2"
        c2 = h.build_cold(pkg, cold_cache, c2_dir, extra_env=env_inc)
        h.diff_step(
            tracker,
            step_name="edit_c_include_path_only",
            warm_bin=warm_bin,
            cold_bin=c2_dir / "m03_app",
            warm_build_ms=w2.duration_ms,
            cold_build_ms=c2.duration_ms,
            expected_stdout="c=555 m=777\n",
            expected_rc=0,
            prev_outcome=out1,
            expect_change=True,
            prev_inode=ino2,
            expect_rebuild=True,
        )


def case_m04_directive_splicing_and_timestamp(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M04 (R2 supp): Line-spliced #\\nimport, whitespace #  import, __has_include, __TIMESTAMP__ touch."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m04_") as td:
        base = Path(td)
        cold_cache = base / "cache_cold"

        # Part A: Line-spliced #\nimport, #imp\nort, and whitespace #  import (v3 cacheable!)
        pkg_alt = base / "m04_alt"
        cache_alt = base / "cache_alt"
        write_text(
            pkg_alt / "kova.toml",
            """name = "m04_alt"
version = "0.1.0"

[c]
sources = ["objc/alt.m"]
frameworks = ["Foundation"]
""",
        )
        write_text(pkg_alt / "c.h", "#include <stdint.h>\nint32_t m04_alt_sum(void);\n")
        write_text(pkg_alt / "objc" / "a1.h", "#define A1_V 1\n")
        write_text(pkg_alt / "objc" / "a2.h", "#define A2_V 2\n")
        write_text(pkg_alt / "objc" / "a3.h", "#define A3_V 4\n")
        write_text(
            pkg_alt / "objc" / "alt.m",
            '#   import   "a1.h"\n'
            '#\\\nimport "a2.h"\n'
            '#imp\\\nort "a3.h"\n'
            "#import <Foundation/Foundation.h>\n"
            "#include <stdint.h>\n"
            "int32_t m04_alt_sum(void) { return A1_V + A2_V + A3_V; }\n",
        )
        write_text(
            pkg_alt / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(thread_bound)
fn read_alt() i32 {
    return c::m04_alt_sum()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_alt()
    try stdout::print("alt=${v}\\n", io)
}
""",
        )
        alt_bin = pkg_alt / "kova-out" / "release" / "m04_alt"
        wa0 = h.build_warm(pkg_alt, cache_alt)
        ca0_dir = base / "cold_alt_0"
        ca0 = h.build_cold(pkg_alt, cold_cache, ca0_dir)
        out_a0 = h.diff_step(
            tracker,
            step_name="spliced_and_ws_import_baseline",
            warm_bin=alt_bin,
            cold_bin=ca0_dir / "m04_alt",
            warm_build_ms=wa0.duration_ms,
            cold_build_ms=ca0.duration_ms,
            expected_stdout="alt=7\n",
            expected_rc=0,
        )
        h.track_noop(tracker, "spliced_import_noop", pkg_alt, alt_bin, cache_alt, primary=True)

        # Mutate whitespace #  import header a1.h
        ino_a1 = file_inode(alt_bin)
        write_text(pkg_alt / "objc" / "a1.h", "#define A1_V 10\n")
        wa1 = h.build_warm(pkg_alt, cache_alt)
        ca1_dir = base / "cold_alt_1"
        ca1 = h.build_cold(pkg_alt, cold_cache, ca1_dir)
        out_a1 = h.diff_step(
            tracker,
            step_name="edit_whitespace_import_header",
            warm_bin=alt_bin,
            cold_bin=ca1_dir / "m04_alt",
            warm_build_ms=wa1.duration_ms,
            cold_build_ms=ca1.duration_ms,
            expected_stdout="alt=16\n",
            expected_rc=0,
            prev_outcome=out_a0,
            expect_change=True,
            prev_inode=ino_a1,
            expect_rebuild=True,
        )

        # Mutate line-spliced #\nimport header a2.h
        ino_a2 = file_inode(alt_bin)
        write_text(pkg_alt / "objc" / "a2.h", "#define A2_V 20\n")
        wa2 = h.build_warm(pkg_alt, cache_alt)
        ca2_dir = base / "cold_alt_2"
        ca2 = h.build_cold(pkg_alt, cold_cache, ca2_dir)
        out_a2 = h.diff_step(
            tracker,
            step_name="edit_line_spliced_hash_newline_import",
            warm_bin=alt_bin,
            cold_bin=ca2_dir / "m04_alt",
            warm_build_ms=wa2.duration_ms,
            cold_build_ms=ca2.duration_ms,
            expected_stdout="alt=34\n",
            expected_rc=0,
            prev_outcome=out_a1,
            expect_change=True,
            prev_inode=ino_a2,
            expect_rebuild=True,
        )

        # Mutate mid-keyword line-spliced #imp\nort header a3.h
        ino_a3 = file_inode(alt_bin)
        write_text(pkg_alt / "objc" / "a3.h", "#define A3_V 40\n")
        wa3 = h.build_warm(pkg_alt, cache_alt)
        ca3_dir = base / "cold_alt_3"
        ca3 = h.build_cold(pkg_alt, cold_cache, ca3_dir)
        h.diff_step(
            tracker,
            step_name="edit_line_spliced_keyword_import",
            warm_bin=alt_bin,
            cold_bin=ca3_dir / "m04_alt",
            warm_build_ms=wa3.duration_ms,
            cold_build_ms=ca3.duration_ms,
            expected_stdout="alt=70\n",
            expected_rc=0,
            prev_outcome=out_a2,
            expect_change=True,
            prev_inode=ino_a3,
            expect_rebuild=True,
        )

        # Part B: __has_include appear + disappear (fail-closed, 0 stamps)
        pkg_hi = base / "m04_hi"
        cache_hi = base / "cache_hi"
        write_text(
            pkg_hi / "kova.toml",
            """name = "m04_hi"
version = "0.1.0"

[c]
sources = ["csrc/hi.c"]
""",
        )
        write_text(pkg_hi / "c.h", "#include <stdint.h>\nint32_t m04_hi_val(void);\n")
        write_text(
            pkg_hi / "csrc" / "hi.c",
            """#include <stdint.h>
#if __has_include("maybe_opt.h")
#include "maybe_opt.h"
#else
#define MAYBE_VAL 11
#endif
int32_t m04_hi_val(void) { return MAYBE_VAL; }
""",
        )
        write_text(
            pkg_hi / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(never_blocks)
fn read_hi() i32 {
    return c::m04_hi_val()
}

fn main(io: std::Io) !std::IoError {
    let v: i32 = read_hi()
    try stdout::print("hi=${v}\\n", io)
}
""",
        )
        hi_bin = pkg_hi / "kova-out" / "release" / "m04_hi"
        wh0 = h.build_warm(pkg_hi, cache_hi)
        h.require_no_stamps(tracker, "has_include_absent_no_stamp", cache_hi)
        ch0_dir = base / "cold_hi_0"
        ch0 = h.build_cold(pkg_hi, cold_cache, ch0_dir)
        out_h0 = h.diff_step(
            tracker,
            step_name="has_include_absent",
            warm_bin=hi_bin,
            cold_bin=ch0_dir / "m04_hi",
            warm_build_ms=wh0.duration_ms,
            cold_build_ms=ch0.duration_ms,
            expected_stdout="hi=11\n",
            expected_rc=0,
        )
        write_text(pkg_hi / "csrc" / "maybe_opt.h", "#define MAYBE_VAL 22\n")
        wh1 = h.build_warm(pkg_hi, cache_hi)
        h.require_no_stamps(tracker, "has_include_created_no_stamp", cache_hi)
        ch1_dir = base / "cold_hi_1"
        ch1 = h.build_cold(pkg_hi, cold_cache, ch1_dir)
        out_h1 = h.diff_step(
            tracker,
            step_name="has_include_created",
            warm_bin=hi_bin,
            cold_bin=ch1_dir / "m04_hi",
            warm_build_ms=wh1.duration_ms,
            cold_build_ms=ch1.duration_ms,
            expected_stdout="hi=22\n",
            expected_rc=0,
            prev_outcome=out_h0,
            expect_change=True,
        )
        (pkg_hi / "csrc" / "maybe_opt.h").unlink()
        wh2 = h.build_warm(pkg_hi, cache_hi)
        h.require_no_stamps(tracker, "has_include_removed_no_stamp", cache_hi)
        ch2_dir = base / "cold_hi_2"
        ch2 = h.build_cold(pkg_hi, cold_cache, ch2_dir)
        h.diff_step(
            tracker,
            step_name="has_include_removed",
            warm_bin=hi_bin,
            cold_bin=ch2_dir / "m04_hi",
            warm_build_ms=wh2.duration_ms,
            cold_build_ms=ch2.duration_ms,
            expected_stdout="hi=11\n",
            expected_rc=0,
            prev_outcome=out_h1,
            expect_change=True,
        )

        # Part C: __TIMESTAMP__ mtime-only touch change (bytes identical)
        pkg_ts = base / "m04_ts"
        cache_ts = base / "cache_ts"
        write_text(
            pkg_ts / "kova.toml",
            """name = "m04_ts"
version = "0.1.0"

[c]
sources = ["csrc/ts.c"]
""",
        )
        write_text(
            pkg_ts / "c.h",
            """#include <stddef.h>
#include <stdint.h>
int32_t m04_read_ts(uint8_t *buf, size_t cap);
""",
        )
        ts_c = pkg_ts / "csrc" / "ts.c"
        write_text(
            ts_c,
            """#include <stddef.h>
#include <stdint.h>
#include <string.h>
int32_t m04_read_ts(uint8_t *buf, size_t cap) {
    const char *s = __TIMESTAMP__;
    size_t n = strlen(s);
    if (n >= cap) n = cap - 1;
    memcpy(buf, s, n);
    buf[n] = '\\0';
    return (int32_t)n;
}
""",
        )
        write_text(
            pkg_ts / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(never_blocks)
fn get_ts() String {
    var buf = [128]u8.filled(0)
    let n: i32 = c::m04_read_ts(mut buf[0..], buf.len())
    return String.over(buf[0..<usize(n)]).clone()
}

fn main(io: std::Io) !std::IoError {
    let s: String = get_ts()
    try stdout::print("ts=${s}\\n", io)
}
""",
        )
        ts_bin = pkg_ts / "kova-out" / "release" / "m04_ts"
        t1 = int(datetime.datetime(2024, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc).timestamp())
        t2 = int(datetime.datetime(2025, 6, 7, 8, 9, 10, tzinfo=datetime.timezone.utc).timestamp())
        os.utime(ts_c, (t1, t1))
        wt0 = h.build_warm(pkg_ts, cache_ts)
        h.require_no_stamps(tracker, "timestamp_initial_no_stamp", cache_ts)
        ct0_dir = base / "cold_ts_0"
        ct0 = h.build_cold(pkg_ts, cold_cache, ct0_dir)
        out_t0 = h.diff_step(
            tracker,
            step_name="timestamp_initial_mtime",
            warm_bin=ts_bin,
            cold_bin=ct0_dir / "m04_ts",
            warm_build_ms=wt0.duration_ms,
            cold_build_ms=ct0.duration_ms,
            expected_rc=0,
        )

        # Touch mtime ONLY (zero byte edits)
        os.utime(ts_c, (t2, t2))
        wt1 = h.build_warm(pkg_ts, cache_ts)
        h.require_no_stamps(tracker, "timestamp_touched_no_stamp", cache_ts)
        ct1_dir = base / "cold_ts_1"
        ct1 = h.build_cold(pkg_ts, cold_cache, ct1_dir)
        h.diff_step(
            tracker,
            step_name="timestamp_touched_mtime",
            warm_bin=ts_bin,
            cold_bin=ct1_dir / "m04_ts",
            warm_build_ms=wt1.duration_ms,
            cold_build_ms=ct1.duration_ms,
            expected_rc=0,
            prev_outcome=out_t0,
            expect_change=True,
        )


def case_m05_mixed_c_objc_archive_lazy_c(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M05 (R4-01, R8-01): Mixed archive with colliding unused C object, including both LTO modes."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m05_") as td:
        base = Path(td)
        pkg = base / "m05_app"
        lib_dir = base / "lib"
        obj_dir = base / "objs"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        lib_dir.mkdir()
        obj_dir.mkdir()

        def build_mixed_archive(cat_tag: str, lto_flags: list[str] | None = None) -> None:
            cat_m = obj_dir / "cat.m"
            used_m = obj_dir / "used_c.m"
            unused_c = obj_dir / "unused_dup.c"
            write_text(
                cat_m,
                f"""#import <Foundation/Foundation.h>
@interface NSString (KovaM05Cat)
- (NSString *)kova_m05_decorated;
@end
@implementation NSString (KovaM05Cat)
- (NSString *)kova_m05_decorated {{
    return [NSString stringWithFormat:@"{cat_tag}[%@]", self];
}}
@end
int m05_dead_in_cat_tu(void) {{ return 771122; }}
""",
            )
            write_text(
                used_m,
                """#import <Foundation/Foundation.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
@interface NSString (KovaM05Cat)
- (NSString *)kova_m05_decorated;
@end
int32_t m05_invoke_cat(const char *input, uint8_t *buf, size_t cap) {
    @autoreleasepool {
        NSString *s = [NSString stringWithUTF8String:input ? input : ""];
        NSString *res = [s kova_m05_decorated];
        const char *utf8 = [res UTF8String];
        if (!utf8) return -1;
        size_t n = strlen(utf8);
        if (n >= cap) n = cap - 1;
        memcpy(buf, utf8, n);
        buf[n] = '\\0';
        return (int32_t)n;
    }
}
int32_t m05_used_helper(void) { return 42; }
""",
            )
            write_text(
                unused_c,
                """#include <stdint.h>
int32_t m05_dup_sym(void) { return 9999; }
""",
            )
            h.clang_compile_obj(cat_m, obj_dir / "cat.o", objc=True, extra_flags=lto_flags)
            h.clang_compile_obj(used_m, obj_dir / "used_c.o", objc=True, extra_flags=lto_flags)
            h.clang_compile_obj(unused_c, obj_dir / "unused_dup.o", objc=False, extra_flags=lto_flags)
            h.make_static_archive(
                lib_dir / "libm05_mixed.a",
                [obj_dir / "cat.o", obj_dir / "used_c.o", obj_dir / "unused_dup.o"],
            )

        build_mixed_archive("M05_V1")

        write_text(
            pkg / "local_dup.c",
            """#include <stdint.h>
int32_t m05_dup_sym(void) { return 1234; }
""",
        )
        write_text(
            pkg / "c.h",
            """#include <stddef.h>
#include <stdint.h>
int32_t m05_invoke_cat(const char *input, uint8_t *buf, size_t cap);
int32_t m05_used_helper(void);
int32_t m05_dup_sym(void);
""",
        )
        write_text(
            pkg / "kova.toml",
            """name = "m05_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["m05_mixed"]
objc_libs = ["m05_mixed"]
frameworks = ["Foundation"]
""",
        )
        write_text(
            pkg / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(thread_bound)
fn invoke_cat() String {
    var buf = [128]u8.filled(0)
    let n: i32 = c::m05_invoke_cat("M3", mut buf[0..], buf.len())
    if n < 0 {
        return "ERR"
    }
    return String.over(buf[0..<usize(n)]).clone()
}

#c(never_blocks)
fn invoke_nums(h_out: mut i32, d_out: mut i32) {
    h_out.* = c::m05_used_helper()
    d_out.* = c::m05_dup_sym()
}

fn main(io: std::Io) !std::IoError {
    let s: String = invoke_cat()
    var hv: i32 = 0
    var dv: i32 = 0
    invoke_nums(mut hv, mut dv)
    try stdout::print("${s}:${hv}:${dv}\\n", io)
}
""",
        )

        env_lib = {"LIBRARY_PATH": str(lib_dir)}
        warm_bin = pkg / "kova-out" / "release" / "m05_app"

        # Baseline (explicit objc_libs)
        w0 = h.build_warm(pkg, warm_cache, extra_env=env_lib)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir, extra_env=env_lib)
        out0 = h.diff_step(
            tracker,
            step_name="mixed_archive_explicit_v1",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m05_app",
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="M05_V1[M3]:42:1234\n",
            expected_rc=0,
        )
        nm_out = h.must_run(["nm", str(warm_bin)], label="nm m05_app").stdout
        if "m05_dead_in_cat_tu" in nm_out:
            raise MatrixCheckError("m05_dead_in_cat_tu was not dead-stripped")
        tracker.record_aux("dead_strip_category_tu", symbol="m05_dead_in_cat_tu")

        h.track_noop(tracker, "baseline_noop", pkg, warm_bin, warm_cache,
                     extra_env=env_lib, primary=True)

        # Mutation 1: rebuild static .a with new category output while keeping colliding unused C .o
        ino1 = file_inode(warm_bin)
        build_mixed_archive("M05_V2")
        w1 = h.build_warm(pkg, warm_cache, extra_env=env_lib)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir, extra_env=env_lib)
        out1 = h.diff_step(
            tracker,
            step_name="mixed_archive_mutated_category_v2",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m05_app",
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="M05_V2[M3]:42:1234\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino1,
            expect_rebuild=True,
        )

        # Mutation 2: auto-detected mode (remove objc_libs) + edit local_dup.c
        ino2 = file_inode(warm_bin)
        write_text(
            pkg / "kova.toml",
            """name = "m05_app"
version = "0.1.0"

[c]
sources = ["local_dup.c"]
libs = ["m05_mixed"]
frameworks = ["Foundation"]
""",
        )
        write_text(
            pkg / "local_dup.c",
            """#include <stdint.h>
int32_t m05_dup_sym(void) { return 5678; }
""",
        )
        w2 = h.build_warm(pkg, warm_cache, extra_env=env_lib)
        c2_dir = base / "cold_2"
        c2 = h.build_cold(pkg, cold_cache, c2_dir, extra_env=env_lib)
        out2 = h.diff_step(
            tracker,
            step_name="mixed_archive_auto_mode_local_edit",
            warm_bin=warm_bin,
            cold_bin=c2_dir / "m05_app",
            warm_build_ms=w2.duration_ms,
            cold_build_ms=c2.duration_ms,
            expected_stdout="M05_V2[M3]:42:5678\n",
            expected_rc=0,
            prev_outcome=out1,
            expect_change=True,
            prev_inode=ino2,
            expect_rebuild=True,
        )

        # Mutation 3 (R8-01): Full LTO (-flto) mixed archive retains category and excludes unused C LTO object
        ino3 = file_inode(warm_bin)
        build_mixed_archive("M05_FLTO", lto_flags=["-flto"])
        w3 = h.build_warm(pkg, warm_cache, extra_env=env_lib)
        c3_dir = base / "cold_3"
        c3 = h.build_cold(pkg, cold_cache, c3_dir, extra_env=env_lib)
        out3 = h.diff_step(
            tracker,
            step_name="mixed_archive_r801_full_lto",
            warm_bin=warm_bin,
            cold_bin=c3_dir / "m05_app",
            warm_build_ms=w3.duration_ms,
            cold_build_ms=c3.duration_ms,
            expected_stdout="M05_FLTO[M3]:42:5678\n",
            expected_rc=0,
            prev_outcome=out2,
            expect_change=True,
            prev_inode=ino3,
            expect_rebuild=True,
        )

        # Mutation 4 (R8-01): ThinLTO (-flto=thin) mixed archive retains category and excludes unused C LTO object
        ino4 = file_inode(warm_bin)
        build_mixed_archive("M05_THIN", lto_flags=["-flto=thin"])
        w4 = h.build_warm(pkg, warm_cache, extra_env=env_lib)
        c4_dir = base / "cold_4"
        c4 = h.build_cold(pkg, cold_cache, c4_dir, extra_env=env_lib)
        h.diff_step(
            tracker,
            step_name="mixed_archive_r801_thin_lto",
            warm_bin=warm_bin,
            cold_bin=c4_dir / "m05_app",
            warm_build_ms=w4.duration_ms,
            cold_build_ms=c4.duration_ms,
            expected_stdout="M05_THIN[M3]:42:5678\n",
            expected_rc=0,
            prev_outcome=out3,
            expect_change=True,
            prev_inode=ino4,
            expect_rebuild=True,
        )


def case_m06_unrelated_objc_archive_isolation(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M06 (R5-01, R7-01, R7-04): Unrelated ObjC archive outside [c] libs/objc_libs stays isolated,
    while ordinary [c] libs retain BOTH categories and NSClassFromString classes independently of
    [c] objc_libs, and native -Wl,-ObjC / -Wl,-all_load coordinate cleanly."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m06_") as td:
        base = Path(td)
        pkg = base / "m06_app"
        lib_dir = base / "lib"
        obj_dir = base / "objs"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        lib_dir.mkdir()
        obj_dir.mkdir()

        def build_catlib(cat_val: int) -> None:
            cat_impl = obj_dir / "cat_impl.m"
            cat_caller = obj_dir / "cat_caller.m"
            write_text(
                cat_impl,
                f"""#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaM06Cat)
- (int32_t)kova_m06_cat_val;
@end
@implementation NSString (KovaM06Cat)
- (int32_t)kova_m06_cat_val {{ return {cat_val}; }}
@end
""",
            )
            write_text(
                cat_caller,
                """#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaM06Cat)
- (int32_t)kova_m06_cat_val;
@end
int32_t m06_call_cat(void) {
    @autoreleasepool {
        NSString *s = @"m06";
        if ([s respondsToSelector:@selector(kova_m06_cat_val)]) {
            return [s kova_m06_cat_val];
        }
        return 10;
    }
}
""",
            )
            h.clang_compile_obj(cat_impl, obj_dir / "cat_impl.o", objc=True)
            h.clang_compile_obj(cat_caller, obj_dir / "cat_caller.o", objc=True)
            h.make_static_archive(
                lib_dir / "libcatlib.a",
                [obj_dir / "cat_impl.o", obj_dir / "cat_caller.o"],
            )

        def build_r701_ordinary_libs(cat2_val: int, cls_val: int) -> None:
            cat2_m = obj_dir / "cat2.m"
            cls_m = obj_dir / "dyncls.m"
            caller2_m = obj_dir / "caller2.m"
            write_text(
                cat2_m,
                f"""#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaM06Cat2)
- (int32_t)kova_m06_cat2_val;
@end
@implementation NSString (KovaM06Cat2)
- (int32_t)kova_m06_cat2_val {{ return {cat2_val}; }}
@end
""",
            )
            write_text(
                cls_m,
                f"""#import <Foundation/Foundation.h>
#include <stdint.h>
@interface KovaM06DynClass : NSObject
+ (int32_t)m06_cls_val;
@end
@implementation KovaM06DynClass
+ (int32_t)m06_cls_val {{ return {cls_val}; }}
@end
""",
            )
            write_text(
                caller2_m,
                """#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaM06Cat2)
- (int32_t)kova_m06_cat2_val;
@end
@interface KovaM06DynClass : NSObject
+ (int32_t)m06_cls_val;
@end
int32_t m06_call_cat2_and_cls(void) {
    @autoreleasepool {
        NSString *s = @"m06";
        int32_t c2 = [s respondsToSelector:@selector(kova_m06_cat2_val)] ? [s kova_m06_cat2_val] : 0;
        Class cls = NSClassFromString(@"KovaM06DynClass");
        int32_t cv = cls != Nil ? [cls m06_cls_val] : 0;
        return c2 + cv;
    }
}
""",
            )
            h.clang_compile_obj(cat2_m, obj_dir / "cat2.o", objc=True)
            h.clang_compile_obj(cls_m, obj_dir / "dyncls.o", objc=True)
            h.clang_compile_obj(caller2_m, obj_dir / "caller2.o", objc=True)
            h.make_static_archive(
                lib_dir / "libcat2_ordinary.a",
                [obj_dir / "cat2.o", obj_dir / "caller2.o"],
            )
            h.make_static_archive(
                lib_dir / "libdyncls_ordinary.a",
                [obj_dir / "dyncls.o"],
            )

        def build_other_objc_dup(other_val: int) -> None:
            other_used = obj_dir / "other_used.c"
            other_cls_dup = obj_dir / "other_unused_cls_dup.m"
            other_cat_dup = obj_dir / "other_unused_cat_dup.m"
            write_text(
                other_used,
                f"""#include <stdint.h>
int32_t m06_other_used(void) {{ return {other_val}; }}
""",
            )
            write_text(
                other_cls_dup,
                """#import <Foundation/Foundation.h>
#include <stdint.h>
@interface KovaM06UnusedCls : NSObject @end
@implementation KovaM06UnusedCls @end
int32_t m06_dup_cls(void) { return 9991; }
""",
            )
            write_text(
                other_cat_dup,
                """#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaM06UnusedOtherCat)
- (int32_t)kova_m06_unused_other_cat;
@end
@implementation NSString (KovaM06UnusedOtherCat)
- (int32_t)kova_m06_unused_other_cat { return 9992; }
@end
int32_t m06_dup_cat(void) { return 9992; }
""",
            )
            h.clang_compile_obj(other_used, obj_dir / "other_used.o", objc=False)
            h.clang_compile_obj(other_cls_dup, obj_dir / "other_unused_cls_dup.o", objc=True)
            h.clang_compile_obj(other_cat_dup, obj_dir / "other_unused_cat_dup.o", objc=True)
            h.make_static_archive(
                lib_dir / "libother_objc_dup.a",
                [
                    obj_dir / "other_used.o",
                    obj_dir / "other_unused_cls_dup.o",
                    obj_dir / "other_unused_cat_dup.o",
                ],
            )

        build_catlib(17)
        build_r701_ordinary_libs(13, 103)
        build_other_objc_dup(33)

        write_text(
            pkg / "local_dups.c",
            """#include <stdint.h>
int32_t m06_dup_cls(void) { return 111; }
int32_t m06_dup_cat(void) { return 222; }
""",
        )
        write_text(
            pkg / "c.h",
            """#include <stdint.h>
int32_t m06_call_cat(void);
int32_t m06_call_cat2_and_cls(void);
int32_t m06_other_used(void);
int32_t m06_dup_cls(void);
int32_t m06_dup_cat(void);
""",
        )
        write_text(
            pkg / "kova.toml",
            """name = "m06_app"
version = "0.1.0"

[c]
sources = ["local_dups.c"]
libs = ["catlib", "cat2_ordinary", "dyncls_ordinary"]
objc_libs = ["catlib"]
frameworks = ["Foundation"]
""",
        )
        write_text(
            pkg / "src" / "main.kova",
            """import c
import std
import std::stdout

#c(thread_bound)
fn call_cat() i32 {
    return c::m06_call_cat()
}

#c(thread_bound)
fn call_r701() i32 {
    return c::m06_call_cat2_and_cls()
}

#c(never_blocks)
fn call_rest() i32 {
    return c::m06_other_used() + c::m06_dup_cls() + c::m06_dup_cat()
}

fn main(io: std::Io) !std::IoError {
    let a: i32 = call_cat()
    let r: i32 = call_r701()
    let b: i32 = call_rest()
    try stdout::print("${a}:${r}:${b}\\n", io)
}
""",
        )

        # Unrelated colliding ObjC archive passed OUTSIDE [c] libs/objc_libs via CC
        env_r501: dict[str, str | None] = {
            "LIBRARY_PATH": str(lib_dir),
            "CC": f"clang -Wl,{lib_dir / 'libother_objc_dup.a'}",
        }
        warm_bin = pkg / "kova-out" / "release" / "m06_app"

        # Step 0 (R5-01 + R7-01): catlib (17) + ordinary cat2+cls (116) + unrelated archive isolated (366)
        w0 = h.build_warm(pkg, warm_cache, extra_env=env_r501)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir, extra_env=env_r501)
        out0 = h.diff_step(
            tracker,
            step_name="scoped_objc_isolation_and_r701_baseline",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m06_app",
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="17:116:366\n",
            expected_rc=0,
        )
        # The direct -Wl archive argument is outside the supported no-op input
        # closure. A warm build must not publish a reusable no-op stamp for it.
        h.require_no_stamps(tracker, "baseline_direct_archive_no_stamp", warm_cache)

        # Mutation 1: update catlib (17->29) and ordinary cat2+cls (13+103 -> 19+200 = 219)
        ino1 = file_inode(warm_bin)
        build_catlib(29)
        build_r701_ordinary_libs(19, 200)
        w1 = h.build_warm(pkg, warm_cache, extra_env=env_r501)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir, extra_env=env_r501)
        out1 = h.diff_step(
            tracker,
            step_name="mutate_catlib_and_r701_ordinary_libs",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m06_app",
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="29:219:366\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino1,
            expect_rebuild=True,
        )

        # Mutation 2: update used C member in unrelated libother_objc_dup.a (33 -> 44) keeping colliding ObjC members
        ino2 = file_inode(warm_bin)
        build_other_objc_dup(44)
        w2 = h.build_warm(pkg, warm_cache, extra_env=env_r501)
        c2_dir = base / "cold_2"
        c2 = h.build_cold(pkg, cold_cache, c2_dir, extra_env=env_r501)
        out2 = h.diff_step(
            tracker,
            step_name="mutate_unrelated_other_objc_dup",
            warm_bin=warm_bin,
            cold_bin=c2_dir / "m06_app",
            warm_build_ms=w2.duration_ms,
            cold_build_ms=c2.duration_ms,
            expected_stdout="29:219:377\n",
            expected_rc=0,
            prev_outcome=out1,
            expect_change=True,
            prev_inode=ino2,
            expect_rebuild=True,
        )

        # Step 3 (R7-04): Native -Wl,-ObjC and -Wl,-all_load coordinate without duplicate symbols
        # (using clean non-colliding other_used.o so -ObjC/-all_load itself does not collide on local_dups)
        write_text(
            pkg / "local_dups.c",
            """#include <stdint.h>
int32_t m06_other_used(void) { return 55; }
int32_t m06_dup_cls(void) { return 111; }
int32_t m06_dup_cat(void) { return 222; }
""",
        )
        for r704_idx, (r704_name, r704_flag) in enumerate(
            [("r704_native_wl_objc", "-Wl,-ObjC"), ("r704_native_wl_all_load", "-Wl,-all_load")],
            start=3,
        ):
            env_r704: dict[str, str | None] = {
                "LIBRARY_PATH": str(lib_dir),
                "CC": f"clang {r704_flag}",
            }
            ino_r = file_inode(warm_bin)
            wr = h.build_warm(pkg, warm_cache, extra_env=env_r704)
            cr_dir = base / f"cold_{r704_idx}"
            cr = h.build_cold(pkg, cold_cache, cr_dir, extra_env=env_r704)
            out2 = h.diff_step(
                tracker,
                step_name=r704_name,
                warm_bin=warm_bin,
                cold_bin=cr_dir / "m06_app",
                warm_build_ms=wr.duration_ms,
                cold_build_ms=cr.duration_ms,
                expected_stdout="29:219:388\n",
                expected_rc=0,
                prev_outcome=out2 if r704_idx == 3 else None,
                expect_change=(r704_idx == 3),
                prev_inode=ino_r,
                expect_rebuild=True,
            )


def _setup_dylib_vs_static_objc_fixture(
    h: MatrixHarness,
    base: Path,
    app_name: str,
    lib_name: str,
) -> tuple[Path, Path, Path, Path, Path]:
    """Creates dir_a (.a returning 17 with category, 100 without), dir_dylib (.dylib returning 200),
    dir_same (both .a and .dylib), a Kova package, and a native C reference driver."""
    pkg = base / app_name
    dir_a = base / "lib_a"
    dir_dylib = base / "lib_dylib"
    dir_same = base / "lib_same"
    objs = base / "objs"
    for d in (dir_a, dir_dylib, dir_same, objs):
        d.mkdir(parents=True, exist_ok=True)

    cat_m = objs / "cat.m"
    static_m = objs / "static.m"
    dylib_m = objs / "dylib.m"
    write_text(
        cat_m,
        f"""#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaCat_{app_name})
- (int32_t)kova_cat_{app_name};
@end
@implementation NSString (KovaCat_{app_name})
- (int32_t)kova_cat_{app_name} {{ return 17; }}
@end
""",
    )
    write_text(
        static_m,
        f"""#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KovaCat_{app_name})
- (int32_t)kova_cat_{app_name};
@end
int32_t {lib_name}_eval(void) {{
    @autoreleasepool {{
        NSString *s = @"{app_name}";
        if ([s respondsToSelector:@selector(kova_cat_{app_name})]) {{
            return [s kova_cat_{app_name}];
        }}
        return 100;
    }}
}}
""",
    )
    write_text(
        dylib_m,
        f"""#import <Foundation/Foundation.h>
#include <stdint.h>
int32_t {lib_name}_eval(void) {{ return 200; }}
""",
    )

    h.clang_compile_obj(cat_m, objs / "cat.o", objc=True)
    h.clang_compile_obj(static_m, objs / "static.o", objc=True)
    h.make_static_archive(dir_a / f"lib{lib_name}.a", [objs / "cat.o", objs / "static.o"])
    shutil.copy2(dir_a / f"lib{lib_name}.a", dir_same / f"lib{lib_name}.a")
    h.make_dylib(dylib_m, dir_dylib / f"lib{lib_name}.dylib", objc=True)
    h.make_dylib(dylib_m, dir_same / f"lib{lib_name}.dylib", objc=True)

    write_text(
        pkg / "kova.toml",
        f"""name = "{app_name}"
version = "0.1.0"

[c]
libs = ["{lib_name}"]
objc_libs = ["{lib_name}"]
frameworks = ["Foundation"]
""",
    )
    write_text(pkg / "c.h", f"#include <stdint.h>\nint32_t {lib_name}_eval(void);\n")
    write_text(
        pkg / "src" / "main.kova",
        f"""import c
import std
import std::stdout

#c(thread_bound)
fn eval_lib() i32 {{
    return c::{lib_name}_eval()
}}

fn main(io: std::Io) !std::IoError {{
    let v: i32 = eval_lib()
    try stdout::print("${{v}}\\n", io)
}}
""",
    )

    ref_main_c = base / "ref_main.c"
    write_text(
        ref_main_c,
        f"""#include <stdint.h>
#include <stdio.h>
int32_t {lib_name}_eval(void);
int main(void) {{
    printf("%d\\n", {lib_name}_eval());
    return 0;
}}
""",
    )
    return pkg, dir_a, dir_dylib, dir_same, ref_main_c


def case_m07_split_and_joined_linker_flags_dylib_first(
    h: MatrixHarness, tracker: CaseTracker
) -> None:
    """M07 (R4-02, R6-01, R8-02): Joined, split and response-file linker search flags
    + -Wl,-search_dylibs_first across .dylib (200) vs static ObjC .a (100/category 17)
    matching both --no-cache cold oracle and native clang/ld64 reference."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m07_") as td:
        base = Path(td)
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        pkg, dir_a, dir_dylib, dir_same, ref_main_c = _setup_dylib_vs_static_objc_fixture(
            h, base, "m07_app", "kova_m07"
        )
        warm_bin = pkg / "kova-out" / "release" / "m07_app"

        # Step 0: Cacheable baseline in same dir (both .a and .dylib) -> .dylib wins (200)
        env0: dict[str, str | None] = {"LIBRARY_PATH": str(dir_same)}
        w0 = h.build_warm(pkg, warm_cache, extra_env=env0)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir, extra_env=env0)
        ref0 = h.link_native_clang_ref(
            ref_main_c, base / "ref_0", lib_name="kova_m07", extra_env=env0, objc_flag=True
        )
        prev_out = h.diff_step(
            tracker,
            step_name="same_dir_dylib_first_baseline",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m07_app",
            ref_bin=ref0,
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="200\n",
            expected_rc=0,
        )
        h.track_noop(tracker, "baseline_noop", pkg, warm_bin, warm_cache,
                     extra_env=env0, primary=True)

        flag_steps: list[tuple[str, str, str]] = [
            (
                "joined_wl_L_static_first",
                f"clang -Wl,-L{dir_a} -Wl,-L{dir_dylib}",
                "17\n",
            ),
            (
                "joined_wl_L_search_dylibs_first",
                f"clang -Wl,-L{dir_a} -Wl,-L{dir_dylib} -Wl,-search_dylibs_first",
                "200\n",
            ),
            (
                "split_xlinker_L_static_first",
                f"clang -Xlinker -L -Xlinker {dir_a} -Xlinker -L -Xlinker {dir_dylib}",
                "17\n",
            ),
            (
                "split_xlinker_L_search_dylibs_first",
                f"clang -Xlinker -L -Xlinker {dir_a} -Xlinker -L -Xlinker {dir_dylib} -Wl,-search_dylibs_first",
                "200\n",
            ),
            (
                "comma_wl_L_static_first",
                f"clang -Wl,-L,{dir_a} -Wl,-L,{dir_dylib}",
                "17\n",
            ),
            (
                "comma_wl_L_search_dylibs_first",
                f"clang -Wl,-L,{dir_a} -Wl,-L,{dir_dylib} -Wl,-search_dylibs_first",
                "200\n",
            ),
        ]

        for idx, (step_name, cc_cmd, want_stdout) in enumerate(flag_steps, start=1):
            env_step: dict[str, str | None] = {"CC": cc_cmd, "LIBRARY_PATH": None}
            ino_prev = file_inode(warm_bin)
            ws = h.build_warm(pkg, warm_cache, extra_env=env_step)
            cs_dir = base / f"cold_{idx}"
            cs = h.build_cold(pkg, cold_cache, cs_dir, extra_env=env_step)
            ref_bin = h.link_native_clang_ref(
                ref_main_c,
                base / f"ref_{idx}",
                cc_str=cc_cmd,
                lib_name="kova_m07",
                extra_env={"LIBRARY_PATH": None},
                objc_flag=True,
            )
            prev_out = h.diff_step(
                tracker,
                step_name=step_name,
                warm_bin=warm_bin,
                cold_bin=cs_dir / "m07_app",
                ref_bin=ref_bin,
                warm_build_ms=ws.duration_ms,
                cold_build_ms=cs.duration_ms,
                expected_stdout=want_stdout,
                expected_rc=0,
                prev_outcome=prev_out,
                expect_change=True,
                prev_inode=ino_prev,
                expect_rebuild=True,
            )

        # R8-02: @response_file mutated in-place (static-first 17 -> dylib-first 200)
        rsp_path = base / "link_args.rsp"
        rsp_cc = f"clang @{rsp_path}"
        for rsp_idx, (rsp_step, rsp_body, rsp_want) in enumerate(
            [
                ("response_file_r802_static_first", f"-L{dir_a}\n-L{dir_dylib}\n", "17\n"),
                ("response_file_r802_mutated_dylib_first", f"-L{dir_dylib}\n-L{dir_a}\n", "200\n"),
            ],
            start=len(flag_steps) + 1,
        ):
            write_text(rsp_path, rsp_body)
            env_rsp: dict[str, str | None] = {"CC": rsp_cc, "LIBRARY_PATH": None}
            ino_rsp = file_inode(warm_bin)
            wr = h.build_warm(pkg, warm_cache, extra_env=env_rsp)
            cr_dir = base / f"cold_{rsp_idx}"
            cr = h.build_cold(pkg, cold_cache, cr_dir, extra_env=env_rsp)
            ref_rsp = h.link_native_clang_ref(
                ref_main_c,
                base / f"ref_{rsp_idx}",
                cc_str=rsp_cc,
                lib_name="kova_m07",
                extra_env={"LIBRARY_PATH": None},
                objc_flag=True,
            )
            prev_out = h.diff_step(
                tracker,
                step_name=rsp_step,
                warm_bin=warm_bin,
                cold_bin=cr_dir / "m07_app",
                ref_bin=ref_rsp,
                warm_build_ms=wr.duration_ms,
                cold_build_ms=cr.duration_ms,
                expected_stdout=rsp_want,
                expected_rc=0,
                prev_outcome=prev_out,
                expect_change=True,
                prev_inode=ino_rsp,
                expect_rebuild=True,
            )


def case_m08_wrapper_cc_forward_and_inverse(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M08 (R4-02 partial): Opaque #! wrapper CC in BOTH forward (.dylib wins) and
    inverse (ObjC .a wins + category retained) directions."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m08_") as td:
        base = Path(td)
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        pkg, dir_a, dir_dylib, _dir_same, ref_main_c = _setup_dylib_vs_static_objc_fixture(
            h, base, "m08_app", "kova_m08"
        )
        warm_bin = pkg / "kova-out" / "release" / "m08_app"

        wrap_fwd = base / "cc_wrap_fwd.sh"
        wrap_inv = base / "cc_wrap_inv.sh"
        wrap_mut = base / "cc_wrap_mut.sh"
        wrap_neutral = base / "cc_wrap_neutral.sh"
        write_executable(
            wrap_fwd,
            f'#!/usr/bin/env bash\nexec clang -L"{dir_dylib}" "$@"\n',
        )
        write_executable(
            wrap_inv,
            f'#!/usr/bin/env bash\nexec clang -L"{dir_a}" "$@"\n',
        )
        write_executable(
            wrap_mut,
            f'#!/usr/bin/env bash\nexec clang -L"{dir_dylib}" "$@"\n',
        )
        write_executable(wrap_neutral, '#!/usr/bin/env bash\nexec clang "$@"\n')

        # Step 1: Forward wrapper (-L dir_dylib ahead of LIBRARY_PATH=dir_a) -> .dylib wins (200)
        env_fwd: dict[str, str | None] = {"CC": str(wrap_fwd), "LIBRARY_PATH": str(dir_a)}
        w0 = h.build_warm(pkg, warm_cache, extra_env=env_fwd)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir, extra_env=env_fwd)
        ref0 = h.link_native_clang_ref(
            ref_main_c,
            base / "ref_0",
            cc_str=str(wrap_fwd),
            lib_name="kova_m08",
            extra_env={"LIBRARY_PATH": str(dir_a)},
            objc_flag=True,
        )
        out0 = h.diff_step(
            tracker,
            step_name="wrapper_forward_dylib_wins",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m08_app",
            ref_bin=ref0,
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="200\n",
            expected_rc=0,
        )
        h.track_uncacheable_wrapper(tracker, "forward_wrapper_no_stamp", pkg, warm_bin, warm_cache,
                                    extra_env=env_fwd, expected_stdout="200\n")

        # Step 2: Inverse wrapper (-L dir_a ahead of LIBRARY_PATH=dir_dylib) -> ObjC .a wins + category retained (17)
        ino1 = file_inode(warm_bin)
        env_inv: dict[str, str | None] = {"CC": str(wrap_inv), "LIBRARY_PATH": str(dir_dylib)}
        w1 = h.build_warm(pkg, warm_cache, extra_env=env_inv)
        h.assert_no_stamps("wrapper_inverse_objc_static_category", warm_cache)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir, extra_env=env_inv)
        ref1 = h.link_native_clang_ref(
            ref_main_c,
            base / "ref_1",
            cc_str=str(wrap_inv),
            lib_name="kova_m08",
            extra_env={"LIBRARY_PATH": str(dir_dylib)},
            objc_flag=True,
        )
        out1 = h.diff_step(
            tracker,
            step_name="wrapper_inverse_objc_static_category",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m08_app",
            ref_bin=ref1,
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="17\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino1,
            expect_rebuild=True,
        )

        # Step 3: Mutable wrapper script at constant CC path edited in-place: dylib (200) -> static .a (17)
        env_mut: dict[str, str | None] = {"CC": str(wrap_mut), "LIBRARY_PATH": str(dir_a)}
        ino2 = file_inode(warm_bin)
        w2 = h.build_warm(pkg, warm_cache, extra_env=env_mut)
        c2_dir = base / "cold_2"
        c2 = h.build_cold(pkg, cold_cache, c2_dir, extra_env=env_mut)
        ref2 = h.link_native_clang_ref(
            ref_main_c, base / "ref_2", cc_str=str(wrap_mut), lib_name="kova_m08",
            extra_env={"LIBRARY_PATH": str(dir_a)},
        )
        out2 = h.diff_step(
            tracker,
            step_name="wrapper_inplace_before_edit_dylib",
            warm_bin=warm_bin,
            cold_bin=c2_dir / "m08_app",
            ref_bin=ref2,
            warm_build_ms=w2.duration_ms,
            cold_build_ms=c2.duration_ms,
            expected_stdout="200\n",
            expected_rc=0,
            prev_outcome=out1,
            expect_change=True,
            prev_inode=ino2,
            expect_rebuild=True,
        )
        h.track_uncacheable_wrapper(tracker, "mutable_wrapper_before_edit_no_stamp", pkg, warm_bin,
                                    warm_cache, extra_env=env_mut, expected_stdout="200\n")

        ino3 = file_inode(warm_bin)
        # Change only the script contents: both CC and LIBRARY_PATH are held constant.
        write_executable(
            wrap_mut,
            f'#!/usr/bin/env bash\n# flipped to inverse\nexec clang -L"{dir_a}" "$@"\n',
        )
        w3 = h.build_warm(pkg, warm_cache, extra_env=env_mut)
        h.assert_no_stamps("wrapper_inplace_after_edit_static_category", warm_cache)
        c3_dir = base / "cold_3"
        c3 = h.build_cold(pkg, cold_cache, c3_dir, extra_env=env_mut)
        ref3 = h.link_native_clang_ref(
            ref_main_c, base / "ref_3", cc_str=str(wrap_mut), lib_name="kova_m08",
            extra_env={"LIBRARY_PATH": str(dir_a)},
        )
        out3 = h.diff_step(
            tracker,
            step_name="wrapper_inplace_after_edit_static_category",
            warm_bin=warm_bin,
            cold_bin=c3_dir / "m08_app",
            ref_bin=ref3,
            warm_build_ms=w3.duration_ms,
            cold_build_ms=c3.duration_ms,
            expected_stdout="17\n",
            expected_rc=0,
            prev_outcome=out2,
            expect_change=True,
            prev_inode=ino3,
            expect_rebuild=True,
        )

        # Independent environment-only transition: the neutral wrapper never changes.
        neutral_static = {"CC": str(wrap_neutral), "LIBRARY_PATH": str(dir_a)}
        w4 = h.build_warm(pkg, warm_cache, extra_env=neutral_static)
        c4_dir = base / "cold_4"
        c4 = h.build_cold(pkg, cold_cache, c4_dir, extra_env=neutral_static)
        ref4 = h.link_native_clang_ref(
            ref_main_c, base / "ref_4", cc_str=str(wrap_neutral), lib_name="kova_m08",
            extra_env={"LIBRARY_PATH": str(dir_a)},
        )
        out4 = h.diff_step(
            tracker, step_name="wrapper_environment_only_static_baseline",
            warm_bin=warm_bin, cold_bin=c4_dir / "m08_app", ref_bin=ref4,
            warm_build_ms=w4.duration_ms, cold_build_ms=c4.duration_ms,
            expected_stdout="17\n", expected_rc=0, prev_outcome=out3,
        )
        h.track_uncacheable_wrapper(tracker, "environment_only_baseline_no_stamp", pkg, warm_bin,
                                    warm_cache, extra_env=neutral_static, expected_stdout="17\n")

        ino5 = file_inode(warm_bin)
        neutral_dylib = {"CC": str(wrap_neutral), "LIBRARY_PATH": str(dir_dylib)}
        w5 = h.build_warm(pkg, warm_cache, extra_env=neutral_dylib)
        h.assert_no_stamps("wrapper_environment_only_dylib_wins", warm_cache)
        c5_dir = base / "cold_5"
        c5 = h.build_cold(pkg, cold_cache, c5_dir, extra_env=neutral_dylib)
        ref5 = h.link_native_clang_ref(
            ref_main_c, base / "ref_5", cc_str=str(wrap_neutral), lib_name="kova_m08",
            extra_env={"LIBRARY_PATH": str(dir_dylib)},
        )
        h.diff_step(
            tracker, step_name="wrapper_environment_only_dylib_wins",
            warm_bin=warm_bin, cold_bin=c5_dir / "m08_app", ref_bin=ref5,
            warm_build_ms=w5.duration_ms, cold_build_ms=c5.duration_ms,
            expected_stdout="200\n", expected_rc=0, prev_outcome=out4,
            expect_change=True, prev_inode=ino5, expect_rebuild=True,
        )


def case_m09_kbind_deployment_target_and_objc_categories(
    h: MatrixHarness, tracker: CaseTracker
) -> None:
    """M09 (R1-05, R2-02): kbind.py toggling MACOSX_DEPLOYMENT_TARGET (14.0 -> 15.0 -> 14.0)
    + ObjC category in static .a -> warm matches clean build bit-for-bit & at runtime."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m09_") as td:
        base = Path(td)
        src_dir = base / "src"
        pkg_warm = base / "pkg_warm"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"
        src_dir.mkdir()

        write_text(
            src_dir / "m09_api.hpp",
            """#pragma once
#include <cstdint>
#include <string>

namespace m09bridge {
int32_t cpp_min_macos_ver();
int32_t objc_min_macos_ver();
std::string apply_objc_category(const std::string &text);
} // namespace m09bridge
""",
        )
        write_text(
            src_dir / "m09_api.cpp",
            """#include "m09_api.hpp"
#include <cstdlib>

extern "C" int32_t m09_objc_min_ver(void);
extern "C" char *m09_run_category(const char *s, size_t len);
extern "C" int m09_dead_cpp_fn(void) { return 424242; }

namespace m09bridge {
int32_t cpp_min_macos_ver() {
    return static_cast<int32_t>(__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__);
}
int32_t objc_min_macos_ver() {
    return m09_objc_min_ver();
}
std::string apply_objc_category(const std::string &text) {
    char *raw = m09_run_category(text.data(), text.size());
    std::string out(raw ? raw : "");
    std::free(raw);
    return out;
}
} // namespace m09bridge
""",
        )
        # Separate .m TU defining ONLY an Objective-C category (zero referenced C symbols)
        write_text(
            src_dir / "m09_cat_ext.m",
            """#import <Foundation/Foundation.h>

@interface NSString (KbindM09Ext)
- (NSString *)kbind_m09_tag;
@end

@implementation NSString (KbindM09Ext)
- (NSString *)kbind_m09_tag {
    return [NSString stringWithFormat:@"M09_CAT<%@>", self];
}
@end

int m09_dead_in_cat_tu(void) { return 999888; }
""",
        )
        write_text(
            src_dir / "m09_objc_impl.m",
            """#import <Foundation/Foundation.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

@interface NSString (KbindM09Ext)
- (NSString *)kbind_m09_tag;
@end

int32_t m09_objc_min_ver(void) {
    @autoreleasepool {
        NSNumber *n = @(__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__);
        return [n intValue];
    }
}

char *m09_run_category(const char *s, size_t len) {
    @autoreleasepool {
        NSString *ns = [[NSString alloc] initWithBytes:s length:len encoding:NSUTF8StringEncoding];
        NSString *res = [(ns ?: @"") kbind_m09_tag];
        const char *utf8 = [res UTF8String];
        return strdup(utf8 ? utf8 : "");
    }
}
""",
        )

        main_kova = r"""import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let cv: i32!CppError = cpp_min_macos_ver()
    let mv: i32!CppError = objc_min_macos_ver()
    let tagged: String!CppError = apply_objc_category("Kova")
    if cv.error != null || mv.error != null || tagged.error != null {
        try stdout::print("ERR\n", io)
        return
    }
    try stdout::print("cpp=${cv} objc=${mv} cat=${tagged}\n", io)
}
"""

        def run_kbind_build(out_dir: Path, dep_target: str) -> CmdResult:
            cmd = [
                sys.executable,
                str(h.kbind),
                "--header",
                str(src_dir / "m09_api.hpp"),
                "--name",
                "m09_api",
                "--out-dir",
                str(out_dir),
                "--cpp-src",
                str(src_dir / "m09_api.cpp"),
                "--objc-src",
                str(src_dir / "m09_cat_ext.m"),
                "--objc-src",
                str(src_dir / "m09_objc_impl.m"),
                "--framework",
                "Foundation",
                "--strict",
                "--build",
            ]
            env = h.clean_env({"MACOSX_DEPLOYMENT_TARGET": dep_target})
            return h.must_run(cmd, env=env, label=f"kbind --build ({dep_target})")

        def build_clean_oracle(tag: str, dep_target: str) -> tuple[Path, Path, float]:
            pkg_clean = base / f"pkg_clean_{tag}"
            kc = run_kbind_build(pkg_clean, dep_target)
            write_text(pkg_clean / "src" / "main.kova", main_kova)
            env_c: dict[str, str | None] = {
                "LIBRARY_PATH": str(pkg_clean / "lib"),
                "MACOSX_DEPLOYMENT_TARGET": dep_target,
                "XDG_CACHE_HOME": str(cold_cache),
            }
            h.must_run(
                [str(h.kova_proved), "check"],
                cwd=pkg_clean,
                env=h.clean_env(env_c),
                label=f"kova_proved check clean ({tag})",
            )
            tracker.record_aux(f"clean_check_{tag}")
            out_dir = base / f"cold_out_{tag}"
            bc = h.build_cold(
                pkg_clean,
                cold_cache,
                out_dir,
                extra_env={
                    "LIBRARY_PATH": str(pkg_clean / "lib"),
                    "MACOSX_DEPLOYMENT_TARGET": dep_target,
                },
            )
            return pkg_clean, out_dir / "m09_api", kc.duration_ms + bc.duration_ms

        # Step 1: 14.0 baseline
        kw0 = run_kbind_build(pkg_warm, "14.0")
        if "built " not in kw0.stdout:
            raise MatrixCheckError(f"Expected initial kbind build at 14.0, got:\n{kw0.stdout}")
        tracker.record_aux("kbind_initial_build_14")
        toml_text = (pkg_warm / "kova.toml").read_text(encoding="utf-8")
        if 'objc_libs = ["m09_api_cpp_bridge"]' not in toml_text:
            raise MatrixCheckError(f"Expected auto-detected objc_libs in kova.toml:\n{toml_text}")
        tracker.record_aux("kbind_manifest_objc_libs")

        # Verify kbind warm cache hit on unchanged 14.0 re-run
        kw0_hit = run_kbind_build(pkg_warm, "14.0")
        if "cached " not in kw0_hit.stdout:
            raise MatrixCheckError(f"Expected kbind warm cache hit at 14.0, got:\n{kw0_hit.stdout}")
        tracker.record_aux("kbind_unchanged_cache_hit")

        write_text(pkg_warm / "src" / "main.kova", main_kova)
        env_w14: dict[str, str | None] = {
            "LIBRARY_PATH": str(pkg_warm / "lib"),
            "MACOSX_DEPLOYMENT_TARGET": "14.0",
        }
        h.must_run(
            [str(h.kova_proved), "check"],
            cwd=pkg_warm,
            env=h.clean_env({**env_w14, "XDG_CACHE_HOME": str(warm_cache)}),
            label="kova_proved check warm (14.0)",
        )
        tracker.record_aux("warm_check_14a")
        bw0 = h.build_warm(pkg_warm, warm_cache, extra_env=env_w14)
        warm_bin = pkg_warm / "kova-out" / "release" / "m09_api"

        pkg_c14a, cold_bin_14a, cold_ms_14a = build_clean_oracle("14a", "14.0")
        warm_a_14a = sha256_file(pkg_warm / "lib" / "libm09_api_cpp_bridge.a")
        clean_a_14a = sha256_file(pkg_c14a / "lib" / "libm09_api_cpp_bridge.a")
        if warm_a_14a != clean_a_14a:
            raise MatrixCheckError("14.0 baseline kbind archive differs from clean build")
        tracker.record_aux("archive_sha_parity_14a", warm_sha256=warm_a_14a, cold_sha256=clean_a_14a)

        out0 = h.diff_step(
            tracker,
            step_name="kbind_target_14_0_baseline",
            warm_bin=warm_bin,
            cold_bin=cold_bin_14a,
            warm_build_ms=kw0.duration_ms + bw0.duration_ms,
            cold_build_ms=cold_ms_14a,
            expected_stdout="cpp=140000 objc=140000 cat=M09_CAT<Kova>\n",
            expected_rc=0,
        )
        nm_out = h.must_run(["nm", str(warm_bin)], label="nm m09_api").stdout
        for dead in ("m09_dead_in_cat_tu", "m09_dead_cpp_fn"):
            if dead in nm_out:
                raise MatrixCheckError(f"Dead symbol {dead} was not dead-stripped in m09_api")
        tracker.record_aux("kbind_dead_strip", symbols=["m09_dead_in_cat_tu", "m09_dead_cpp_fn"])

        h.track_noop(tracker, "baseline_noop", pkg_warm, warm_bin, warm_cache,
                     extra_env=env_w14, primary=True)

        # Step 2: Toggle 14.0 -> 15.0 in SAME pkg_warm!
        ino1 = file_inode(warm_bin)
        kw1 = run_kbind_build(pkg_warm, "15.0")
        if "built " not in kw1.stdout:
            raise MatrixCheckError(
                f"Expected kbind rebuild when toggling MACOSX_DEPLOYMENT_TARGET 14.0->15.0:\n{kw1.stdout}"
            )
        tracker.record_aux("kbind_rebuild_15")
        env_w15: dict[str, str | None] = {
            "LIBRARY_PATH": str(pkg_warm / "lib"),
            "MACOSX_DEPLOYMENT_TARGET": "15.0",
        }
        h.must_run(
            [str(h.kova_proved), "check"],
            cwd=pkg_warm,
            env=h.clean_env({**env_w15, "XDG_CACHE_HOME": str(warm_cache)}),
            label="kova_proved check warm (15.0)",
        )
        tracker.record_aux("warm_check_15")
        bw1 = h.build_warm(pkg_warm, warm_cache, extra_env=env_w15)
        pkg_c15, cold_bin_15, cold_ms_15 = build_clean_oracle("15", "15.0")
        warm_a_15 = sha256_file(pkg_warm / "lib" / "libm09_api_cpp_bridge.a")
        clean_a_15 = sha256_file(pkg_c15 / "lib" / "libm09_api_cpp_bridge.a")
        if warm_a_15 != clean_a_15:
            raise MatrixCheckError("15.0 warm-rebuilt kbind archive differs from clean 15.0 build")
        tracker.record_aux("archive_sha_parity_15", warm_sha256=warm_a_15, cold_sha256=clean_a_15)
        out1 = h.diff_step(
            tracker,
            step_name="kbind_toggle_14_0_to_15_0",
            warm_bin=warm_bin,
            cold_bin=cold_bin_15,
            warm_build_ms=kw1.duration_ms + bw1.duration_ms,
            cold_build_ms=cold_ms_15,
            expected_stdout="cpp=150000 objc=150000 cat=M09_CAT<Kova>\n",
            expected_rc=0,
            prev_outcome=out0,
            expect_change=True,
            prev_inode=ino1,
            expect_rebuild=True,
        )

        # Step 3: Toggle 15.0 -> 14.0 in SAME pkg_warm!
        ino2 = file_inode(warm_bin)
        kw2 = run_kbind_build(pkg_warm, "14.0")
        if "built " not in kw2.stdout:
            raise MatrixCheckError(
                f"Expected kbind rebuild when toggling MACOSX_DEPLOYMENT_TARGET 15.0->14.0:\n{kw2.stdout}"
            )
        tracker.record_aux("kbind_rebuild_14")
        h.must_run(
            [str(h.kova_proved), "check"],
            cwd=pkg_warm,
            env=h.clean_env({**env_w14, "XDG_CACHE_HOME": str(warm_cache)}),
            label="kova_proved check warm (14.0 back)",
        )
        tracker.record_aux("warm_check_14b")
        bw2 = h.build_warm(pkg_warm, warm_cache, extra_env=env_w14)
        pkg_c14b, cold_bin_14b, cold_ms_14b = build_clean_oracle("14b", "14.0")
        warm_a_14b = sha256_file(pkg_warm / "lib" / "libm09_api_cpp_bridge.a")
        clean_a_14b = sha256_file(pkg_c14b / "lib" / "libm09_api_cpp_bridge.a")
        if warm_a_14b != clean_a_14b:
            raise MatrixCheckError("14.0 toggled-back kbind archive differs from clean 14.0 build")
        tracker.record_aux("archive_sha_parity_14b", warm_sha256=warm_a_14b, cold_sha256=clean_a_14b)
        h.diff_step(
            tracker,
            step_name="kbind_toggle_15_0_to_14_0",
            warm_bin=warm_bin,
            cold_bin=cold_bin_14b,
            warm_build_ms=kw2.duration_ms + bw2.duration_ms,
            cold_build_ms=cold_ms_14b,
            expected_stdout="cpp=140000 objc=140000 cat=M09_CAT<Kova>\n",
            expected_rc=0,
            prev_outcome=out1,
            expect_change=True,
            prev_inode=ino2,
            expect_rebuild=True,
        )


def case_m10_cert_and_output_tamper(h: MatrixHarness, tracker: CaseTracker) -> None:
    """M10: Modifying/deleting output binary or changing KOVA_PROVED_CERT invalidates warm no-op."""
    with tempfile.TemporaryDirectory(prefix="kova_wc_m10_") as td:
        base = Path(td)
        pkg = base / "m10_app"
        warm_cache = base / "cache_warm"
        cold_cache = base / "cache_cold"

        write_text(
            pkg / "kova.toml",
            """name = "m10_app"
version = "0.1.0"
""",
        )
        write_text(
            pkg / "src" / "main.kova",
            """import std
import std::stdout

fn checked_inc(x: i64) i64 {
    return x + 1
}

fn main(args: []String, io: std::Io) !std::IoError {
    if args.len() > 1 && args[1] == "overflow" {
        let y: i64 = checked_inc(i64.MAX)
        try stdout::print("ov=${y}\\n", io)
        return
    }
    let z: i64 = checked_inc(41)
    try stdout::print("val=${z}\\n", io)
}
""",
        )

        main_real = os.path.realpath(pkg / "src" / "main.kova")
        toml_real = os.path.realpath(pkg / "kova.toml")
        main_sha = sha256_file(Path(main_real))
        toml_sha = sha256_file(Path(toml_real))
        cert_file = base / "m10.kproof"
        valid_cert = (
            "kprove-cert-v4\n"
            "@meta\tkova_version\t0.3.1\n"
            "@meta\tprover_semantics\tdirect-vir-v10\n"
            "@meta\ttarget\tmacos-arm64\n"
            "@meta\tdep_count\t2\n"
            f"@dep\t{toml_real}\t{toml_sha}\n"
            f"@dep\t{main_real}\t{main_sha}\n"
            f"{main_real}\tchecked_inc\t{main_sha}\n"
        )
        write_text(cert_file, valid_cert)

        warm_bin = pkg / "kova-out" / "release" / "m10_app"

        # Step 0: Uncertified baseline -> normal prints val=42, overflow panics at checked_inc.
        w0 = h.build_warm(pkg, warm_cache)
        c0_dir = base / "cold_0"
        c0 = h.build_cold(pkg, cold_cache, c0_dir)
        valid_uncert_sha = sha256_file(warm_bin)
        h.diff_step(
            tracker,
            step_name="uncertified_normal",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m10_app",
            warm_build_ms=w0.duration_ms,
            cold_build_ms=c0.duration_ms,
            expected_stdout="val=42\n",
            expected_rc=0,
        )
        ov0 = h.diff_step(
            tracker,
            step_name="uncertified_overflow_traps",
            warm_bin=warm_bin,
            cold_bin=c0_dir / "m10_app",
            run_args=["overflow"],
            warm_build_ms=0.0,
            cold_build_ms=0.0,
            expected_rc=M10_OVERFLOW_RC,
            expected_stdout="",
            expected_stderr=M10_OVERFLOW_STDERR,
        )
        h.track_noop(tracker, "baseline_noop", pkg, warm_bin, warm_cache, primary=True)

        # Step 1: 1-byte tamper in-place preserving exact size & mtime -> MUST invalidate and restore
        st_orig = os.stat(warm_bin)
        buf = bytearray(warm_bin.read_bytes())
        buf[-1] ^= 0xFF
        warm_bin.write_bytes(bytes(buf))
        os.utime(warm_bin, ns=(st_orig.st_atime_ns, st_orig.st_mtime_ns))
        if sha256_file(warm_bin) == valid_uncert_sha:
            raise MatrixCheckError("Tamper setup did not change binary SHA-256")
        tracker.record_aux("output_change_setup")
        w1 = h.build_warm(pkg, warm_cache)
        c1_dir = base / "cold_1"
        c1 = h.build_cold(pkg, cold_cache, c1_dir)
        if sha256_file(warm_bin) != valid_uncert_sha:
            raise MatrixCheckError("1-byte tampered output binary was not restored to exact valid SHA-256")
        tracker.record_aux("output_changed_sha_restored", binary_sha256=valid_uncert_sha)
        h.diff_step(
            tracker,
            step_name="output_tamper_1byte_restored",
            warm_bin=warm_bin,
            cold_bin=c1_dir / "m10_app",
            warm_build_ms=w1.duration_ms,
            cold_build_ms=c1.duration_ms,
            expected_stdout="val=42\n",
            expected_rc=0,
        )

        # Step 2: Delete output binary -> MUST rebuild and restore exact valid binary
        warm_bin.unlink()
        w2 = h.build_warm(pkg, warm_cache)
        c2_dir = base / "cold_2"
        c2 = h.build_cold(pkg, cold_cache, c2_dir)
        if sha256_file(warm_bin) != valid_uncert_sha:
            raise MatrixCheckError("Deleted output binary was not restored to exact valid SHA-256")
        tracker.record_aux("output_deleted_sha_restored", binary_sha256=valid_uncert_sha)
        h.diff_step(
            tracker,
            step_name="output_deleted_restored",
            warm_bin=warm_bin,
            cold_bin=c2_dir / "m10_app",
            warm_build_ms=w2.duration_ms,
            cold_build_ms=c2.duration_ms,
            expected_stdout="val=42\n",
            expected_rc=0,
        )

        # Step 3: Set valid KOVA_PROVED_CERT -> invalidates no-op, elides overflow check
        env_cert: dict[str, str | None] = {"KOVA_PROVED_CERT": str(cert_file)}
        ino3 = file_inode(warm_bin)
        w3 = h.build_warm(pkg, warm_cache, extra_env=env_cert)
        c3_dir = base / "cold_3"
        c3 = h.build_cold(pkg, cold_cache, c3_dir, extra_env=env_cert)
        ov3 = h.diff_step(
            tracker,
            step_name="cert_valid_elides_overflow",
            warm_bin=warm_bin,
            cold_bin=c3_dir / "m10_app",
            run_args=["overflow"],
            warm_build_ms=w3.duration_ms,
            cold_build_ms=c3.duration_ms,
            expected_stdout="ov=-9223372036854775808\n",
            expected_rc=0,
            prev_outcome=ov0,
            expect_change=True,
            prev_inode=ino3,
            expect_rebuild=True,
        )
        # Verify unchanged warm no-op ALSO hits v3 when valid cert stays unchanged
        h.track_noop(tracker, "certified_noop", pkg, warm_bin, warm_cache, extra_env=env_cert)

        # Step 4: Modify KOVA_PROVED_CERT content (downgrade header v4 -> v3) -> MUST fail closed & restore check
        ino4 = file_inode(warm_bin)
        write_text(cert_file, valid_cert.replace("kprove-cert-v4", "kprove-cert-v3", 1))
        w4 = h.build_warm(pkg, warm_cache, extra_env=env_cert)
        c4_dir = base / "cold_4"
        c4 = h.build_cold(pkg, cold_cache, c4_dir, extra_env=env_cert)
        ov4 = h.diff_step(
            tracker,
            step_name="cert_modified_invalid_restores_trap",
            warm_bin=warm_bin,
            cold_bin=c4_dir / "m10_app",
            run_args=["overflow"],
            warm_build_ms=w4.duration_ms,
            cold_build_ms=c4.duration_ms,
            expected_rc=M10_OVERFLOW_RC,
            expected_stdout="",
            expected_stderr=M10_OVERFLOW_STDERR,
            prev_outcome=ov3,
            expect_change=True,
            prev_inode=ino4,
            expect_rebuild=True,
        )

        # Step 5: Restore valid cert, build warm, then UNSET KOVA_PROVED_CERT -> MUST invalidate & trap again
        write_text(cert_file, valid_cert)
        h.build_warm(pkg, warm_cache, extra_env=env_cert)
        check_elided = h.run_binary(warm_bin, ["overflow"])
        if check_elided.returncode != 0:
            raise MatrixCheckError("Expected elided overflow after restoring valid cert")
        tracker.record_aux("cert_restored_control")
        ino5 = file_inode(warm_bin)
        w5 = h.build_warm(pkg, warm_cache, extra_env={"KOVA_PROVED_CERT": None})
        c5_dir = base / "cold_5"
        c5 = h.build_cold(pkg, cold_cache, c5_dir, extra_env={"KOVA_PROVED_CERT": None})
        h.diff_step(
            tracker,
            step_name="cert_unset_restores_trap",
            warm_bin=warm_bin,
            cold_bin=c5_dir / "m10_app",
            run_args=["overflow"],
            warm_build_ms=w5.duration_ms,
            cold_build_ms=c5.duration_ms,
            expected_rc=M10_OVERFLOW_RC,
            expected_stdout="",
            expected_stderr=M10_OVERFLOW_STDERR,
            prev_outcome=(check_elided.returncode, check_elided.stdout),
            expect_change=True,
            prev_inode=ino5,
            expect_rebuild=True,
        )
        _ = ov4


MatrixCase = tuple[str, str, str, str, Callable[[MatrixHarness, CaseTracker], None]]


MATRIX_CASES: list[MatrixCase] = [
    (
        "M01_noop_hit_c_objc",
        "noop-rel-v3",
        "Unchanged C + ObjC package hits kova-noop-rel-v3 (inode preserved, v3 stamp, fast)",
        "kova_proved --no-cache",
        case_m01_noop_hit_c_objc,
    ),
    (
        "M02_optional_header_create_remove_shadow",
        "R1-04",
        "Optional header appears in higher-priority search dir then removed",
        "kova_proved --no-cache",
        case_m02_optional_header_create_remove_shadow,
    ),
    (
        "M03_c_vs_objc_include_paths",
        "R2-01",
        "Distinct C_INCLUDE_PATH vs OBJC_INCLUDE_PATH header edits",
        "kova_proved --no-cache",
        case_m03_c_vs_objc_include_paths,
    ),
    (
        "M04_directive_splicing_and_timestamp",
        "R2-supp",
        "Line-spliced #\\nimport, whitespace #  import, __has_include, and __TIMESTAMP__ touch",
        "kova_proved --no-cache",
        case_m04_directive_splicing_and_timestamp,
    ),
    (
        "M05_mixed_c_objc_archive_lazy_c",
        "R4-01,R8-01",
        "Mixed C + ObjC .a with unused colliding C .o, full LTO and ThinLTO",
        "kova_proved --no-cache",
        case_m05_mixed_c_objc_archive_lazy_c,
    ),
    (
        "M06_unrelated_objc_archive_isolation",
        "R5-01,R7-01,R7-04",
        "Unrelated direct linker archive stays isolated; ordinary libs retain ObjC classes/categories; native linker flags",
        "kova_proved --no-cache",
        case_m06_unrelated_objc_archive_isolation,
    ),
    (
        "M07_split_and_joined_linker_flags_dylib_first",
        "R4-02,R6-01,R8-02",
        "Joined, split and response-file -L flags + -Wl,-search_dylibs_first vs .dylib and static ObjC .a",
        "kova_proved --no-cache + native clang/ld64",
        case_m07_split_and_joined_linker_flags_dylib_first,
    ),
    (
        "M08_wrapper_cc_forward_and_inverse",
        "R4-02-partial",
        "Opaque #! wrapper CC in forward (.dylib wins) and inverse (ObjC .a + category) directions",
        "kova_proved --no-cache + native clang/ld64",
        case_m08_wrapper_cc_forward_and_inverse,
    ),
    (
        "M09_kbind_deployment_target_and_objc_categories",
        "R1-05,R2-02",
        "kbind.py MACOSX_DEPLOYMENT_TARGET 14.0->15.0->14.0 + ObjC category in static .a",
        "kbind clean + kova_proved --no-cache",
        case_m09_kbind_deployment_target_and_objc_categories,
    ),
    (
        "M10_cert_and_output_tamper",
        "cert-and-tamper",
        "Output binary 1-byte tamper/delete and KOVA_PROVED_CERT transitions invalidate warm no-op",
        "kova_proved --no-cache",
        case_m10_cert_and_output_tamper,
    ),
]

# The required inventory is independent of observed runtime records.  In
# particular, deleting a later mutation (or a dead-strip/no-op validation)
# must not silently lower the expected count of a passing case.
CASE_VALIDATIONS: dict[str, tuple[str, ...]] = {
    "M01_noop_hit_c_objc": (
        "step:baseline_c_objc", "aux:baseline_noop",
        "step:mutated_c_objc_headers", "aux:post_mutation_noop",
    ),
    "M02_optional_header_create_remove_shadow": (
        "step:baseline_unshadowed", "aux:baseline_noop",
        "step:shadow_angled_cpath_hi", "step:shadow_quoted_local_dir",
        "step:remove_shadowing_headers",
    ),
    "M03_c_vs_objc_include_paths": (
        "step:baseline_split_include_paths", "aux:baseline_noop",
        "step:edit_objc_include_path_only", "step:edit_c_include_path_only",
    ),
    "M04_directive_splicing_and_timestamp": (
        "step:spliced_and_ws_import_baseline", "aux:spliced_import_noop",
        "step:edit_whitespace_import_header",
        "step:edit_line_spliced_hash_newline_import",
        "step:edit_line_spliced_keyword_import",
        "aux:has_include_absent_no_stamp", "step:has_include_absent",
        "aux:has_include_created_no_stamp", "step:has_include_created",
        "aux:has_include_removed_no_stamp", "step:has_include_removed",
        "aux:timestamp_initial_no_stamp", "step:timestamp_initial_mtime",
        "aux:timestamp_touched_no_stamp", "step:timestamp_touched_mtime",
    ),
    "M05_mixed_c_objc_archive_lazy_c": (
        "step:mixed_archive_explicit_v1", "aux:dead_strip_category_tu",
        "aux:baseline_noop", "step:mixed_archive_mutated_category_v2",
        "step:mixed_archive_auto_mode_local_edit",
        "step:mixed_archive_r801_full_lto", "step:mixed_archive_r801_thin_lto",
    ),
    "M06_unrelated_objc_archive_isolation": (
        "step:scoped_objc_isolation_and_r701_baseline", "aux:baseline_direct_archive_no_stamp",
        "step:mutate_catlib_and_r701_ordinary_libs", "step:mutate_unrelated_other_objc_dup",
        "step:r704_native_wl_objc", "step:r704_native_wl_all_load",
    ),
    "M07_split_and_joined_linker_flags_dylib_first": (
        "step:same_dir_dylib_first_baseline", "aux:baseline_noop",
        "step:joined_wl_L_static_first", "step:joined_wl_L_search_dylibs_first",
        "step:split_xlinker_L_static_first", "step:split_xlinker_L_search_dylibs_first",
        "step:comma_wl_L_static_first", "step:comma_wl_L_search_dylibs_first",
        "step:response_file_r802_static_first", "step:response_file_r802_mutated_dylib_first",
    ),
    "M08_wrapper_cc_forward_and_inverse": (
        "step:wrapper_forward_dylib_wins", "aux:forward_wrapper_no_stamp",
        "step:wrapper_inverse_objc_static_category",
        "step:wrapper_inplace_before_edit_dylib", "aux:mutable_wrapper_before_edit_no_stamp",
        "step:wrapper_inplace_after_edit_static_category",
        "step:wrapper_environment_only_static_baseline", "aux:environment_only_baseline_no_stamp",
        "step:wrapper_environment_only_dylib_wins",
    ),
    "M09_kbind_deployment_target_and_objc_categories": (
        "aux:kbind_initial_build_14", "aux:kbind_manifest_objc_libs", "aux:kbind_unchanged_cache_hit",
        "aux:warm_check_14a", "aux:clean_check_14a", "aux:archive_sha_parity_14a",
        "step:kbind_target_14_0_baseline", "aux:kbind_dead_strip", "aux:baseline_noop",
        "aux:kbind_rebuild_15", "aux:warm_check_15", "aux:clean_check_15",
        "aux:archive_sha_parity_15", "step:kbind_toggle_14_0_to_15_0",
        "aux:kbind_rebuild_14", "aux:warm_check_14b", "aux:clean_check_14b",
        "aux:archive_sha_parity_14b", "step:kbind_toggle_15_0_to_14_0",
    ),
    "M10_cert_and_output_tamper": (
        "step:uncertified_normal", "step:uncertified_overflow_traps", "aux:baseline_noop",
        "aux:output_change_setup", "aux:output_changed_sha_restored",
        "step:output_tamper_1byte_restored", "aux:output_deleted_sha_restored",
        "step:output_deleted_restored", "step:cert_valid_elides_overflow",
        "aux:certified_noop", "step:cert_modified_invalid_restores_trap",
        "aux:cert_restored_control", "step:cert_unset_restores_trap",
    ),
}


def validate_case_inventory(
    case_id: str, validations: list[dict[str, Any]], steps: list[dict[str, Any]]
) -> None:
    expected = CASE_VALIDATIONS[case_id]
    actual = tuple(v.get("id") for v in validations)
    if actual != expected:
        raise MatrixCheckError(
            f"[{case_id}] validation inventory mismatch: expected {expected!r}, got {actual!r}"
        )
    if any(v.get("ok") is not True for v in validations):
        raise MatrixCheckError(f"[{case_id}] required validation did not pass")
    expected_steps = tuple(i.removeprefix("step:") for i in expected if i.startswith("step:"))
    actual_steps = tuple(s.get("step") for s in steps)
    if actual_steps != expected_steps or any(s.get("ok") is not True for s in steps):
        raise MatrixCheckError(f"[{case_id}] differential step records do not match passed inventory")


def validate_case_report(case: dict[str, Any]) -> None:
    """Recheck the report against the static inventory, not its own denominator."""
    case_id = case["id"]
    expected = CASE_VALIDATIONS[case_id]
    if (
        case.get("status") != "pass"
        or case.get("required_validations") != list(expected)
        or case.get("expected_cases") != len(expected)
        or case.get("actual_cases") != len(expected)
    ):
        raise MatrixCheckError(f"[{case_id}] reported validation inventory/count mismatch")
    validate_case_inventory(case_id, case["validations"], case["steps"])
    if (
        case.get("requires_artifact") is not True
        or case.get("artifact_sha256") != artifact_receipt_digest(case["steps"])
    ):
        raise MatrixCheckError(f"[{case_id}] reported artifact receipt mismatch")


def artifact_receipt_digest(steps: list[dict[str, Any]]) -> str:
    """Canonical identity of the actual executables observed at each step."""
    records = []
    for step in steps:
        warm = step.get("warm_artifact_sha256")
        cold = step.get("cold_artifact_sha256")
        ref = step.get("ref_artifact_sha256")
        if not valid_sha256(warm) or not valid_sha256(cold):
            raise MatrixCheckError(f"missing executable digest for {step.get('step')!r}")
        if (step.get("ref_rc") is not None and not valid_sha256(ref)) or (
            step.get("ref_rc") is None and ref is not None
        ):
            raise MatrixCheckError(f"missing or unexpected reference digest for {step.get('step')!r}")
        records.append([step["step"], warm, cold, ref])
    if not records:
        raise MatrixCheckError("empty artifact receipt")
    data = json.dumps(records, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(b"kova-matrix-artifact-receipt-v1\0" + data).hexdigest()


def detect_clang_version() -> str:
    try:
        out = subprocess.check_output(["clang", "--version"], text=True, stderr=subprocess.STDOUT)
        return out.splitlines()[0].strip() if out else "unknown"
    except Exception:
        return "unknown"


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


def collect_git_state(repo_dir: Path) -> tuple[str, bool]:
    try:
        sha_p = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        sha = sha_p.stdout.strip().lower() if sha_p.returncode == 0 else ""
        if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
            return "0" * 40, True
        st_p = subprocess.run(
            ["git", "-C", str(repo_dir), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        dirty = True if st_p.returncode != 0 else bool(st_p.stdout.strip())
        return sha, dirty
    except Exception:
        return "0" * 40, True


def probe_kova_version(kova_bin: Path, digest: str) -> str:
    try:
        p = subprocess.run(
            [str(kova_bin), "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if p.returncode == 0:
            for line in (p.stdout or p.stderr).splitlines():
                line = line.strip()
                if line:
                    return line
    except Exception:
        pass
    return f"kova_proved-sha256:{digest[:12]}"


def compute_matrix_source_digest(script_path: Path, kbind_path: Path) -> str:
    h = hashlib.sha256()
    h.update(b"kova-warm-cold-matrix-src-v1\0")
    candidates = [
        script_path.resolve(),
        kbind_path.resolve(),
        (script_path.resolve().parent / "patches" / "stage4_proved_m3max.patch").resolve(),
    ]
    for p in candidates:
        if p.is_file():
            data = p.read_bytes()
            h.update(p.name.encode("utf-8"))
            h.update(f"\0{len(data)}\0".encode("ascii"))
            h.update(data)
            h.update(b"\0")
    return h.hexdigest()


def digest_paths(root: Path, paths: list[Path]) -> str:
    """Content identity for named inputs (not mtimes or a version string)."""
    h = hashlib.sha256(b"kova-matrix-input-files-v1\0")
    for path in sorted(paths, key=lambda p: p.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix().encode("utf-8")
        if not path.is_file():
            raise MatrixCheckError(f"required input missing: {path}")
        h.update(rel + b"\0" + sha256_file(path).encode("ascii") + b"\0")
    return h.hexdigest()


def tree_identity(root: Path) -> dict[str, str]:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise MatrixCheckError(f"expected source/runtime directory: {root}")
    files = []
    for path in root.rglob("*"):
        if path.is_symlink():
            # Do not silently omit linked directory contents or claim a
            # complete closure for an unmodeled source/runtime layout.
            raise MatrixCheckError(f"linked tree input is not supported by the receipt: {path}")
        if path.is_file():
            files.append(path)
    return {"path": str(root), "sha256": digest_paths(root, files)}


def executable_identity(path: Path) -> dict[str, Any]:
    real = path.resolve(strict=True)
    runtime = real.parent / "kova-runtime"
    return {
        "path": str(real),
        "sha256": sha256_file(real),
        "runtime": tree_identity(runtime) if runtime.is_dir() else None,
    }


def repo_compiler_inputs_digest(repo: Path) -> str:
    # These are the repository-side inputs to build_fork.sh; the separately
    # supplied pinned compiler checkout and bootstrap/runtime are captured in
    # the actual build receipt as external build inputs.
    inputs = [
        repo / "kova_fork/build_fork.sh",
        repo / "kova_fork/cmd/kova_proved/main.kova",
        repo / "kova_fork/patches/stage4_proved_m3max.patch",
        repo / "vendor/cread/macos-arm64/kova_cread.h",
        repo / "vendor/cread/macos-arm64/libkova_cread.a",
    ]
    return digest_paths(repo, inputs)


def host_tools_identity() -> dict[str, dict[str, str] | None]:
    tools = {}
    for name in HOST_REQUIRED_TOOLS + HOST_OPTIONAL_TOOLS:
        found = sys.executable if name == "python" else shutil.which(name)
        if not found:
            if name in HOST_REQUIRED_TOOLS:
                raise MatrixCheckError(f"required host tool unavailable: {name}")
            tools[name] = None
            continue
        path = Path(found).resolve(strict=True)
        tools[name] = {"path": str(path), "sha256": sha256_file(path)}
    return tools


def validate_host_tools_identity(identity: dict[str, Any], *, require_m09: bool = False) -> None:
    tools = identity.get("host_tools")
    if identity.get("host_tools_scope") != HOST_TOOLS_SCOPE or not isinstance(tools, dict):
        raise MatrixCheckError("host tool identity lacks entrypoint-only scope")
    if set(tools) != set(HOST_REQUIRED_TOOLS + HOST_OPTIONAL_TOOLS):
        raise MatrixCheckError("host tool identity inventory mismatch")
    required = set(HOST_REQUIRED_TOOLS)
    if require_m09:
        required.update(("clang++", "xcrun"))
    for name, tool in tools.items():
        if tool is None and name not in required:
            continue
        if (not isinstance(tool, dict) or not valid_sha256(tool.get("sha256"))
                or not isinstance(tool.get("path"), str) or not Path(tool["path"]).is_absolute()):
            raise MatrixCheckError(f"host tool identity missing or invalid: {name}")


def capture_matrix_identity(script: Path, harness: MatrixHarness) -> dict[str, Any]:
    repo = script.parent.parent
    sha, dirty = collect_git_state(repo)
    return {
        "git_sha": sha,
        "dirty": dirty,
        "source_digest": compute_matrix_source_digest(script, harness.kbind),
        "repo_compiler_inputs_sha256": repo_compiler_inputs_digest(repo),
        "compiler": executable_identity(harness.kova_proved),
        "kbind": {"path": str(harness.kbind), "sha256": sha256_file(harness.kbind)},
        "host_tools": host_tools_identity(),
        "host_tools_scope": HOST_TOOLS_SCOPE,
    }


def load_build_receipt(path: Path, identity: dict[str, Any]) -> dict[str, Any]:
    """Verify a local successful-build record against the actual selected output.

    This is a local provenance receipt, not a cryptographic attestation of an
    arbitrary third-party builder.  Use the opt-in producer below, not a
    hand-authored installed-binary digest masquerading as a fresh build.
    """
    receipt = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(receipt, dict) or receipt.get("schema") != BUILD_RECEIPT_SCHEMA:
        raise MatrixCheckError("unsupported compiler build receipt schema")
    before = receipt.get("inputs_before")
    after = receipt.get("inputs_after")
    result = receipt.get("build_result")
    if not isinstance(before, dict) or before != after:
        raise MatrixCheckError("compiler build receipt lacks matching pre/post build inputs")
    if (
        not isinstance(result, dict)
        or type(result.get("returncode")) is not int
        or result["returncode"] != 0
        or result.get("command") != ["bash", "kova_fork/build_fork.sh"]
        or not isinstance(before.get("compiler_source"), dict)
        or not isinstance(before.get("bootstrap"), dict)
        or not isinstance(before.get("host_tools"), dict)
    ):
        raise MatrixCheckError("compiler build receipt is missing successful build/input evidence")
    validate_host_tools_identity(before)
    for label in ("compiler_source", "bootstrap"):
        obj = before[label]
        digest = obj.get("sha256")
        if not isinstance(obj.get("path"), str) or not valid_sha256(digest):
            raise MatrixCheckError(f"compiler build receipt lacks {label} identity")
    runtime = before["bootstrap"].get("runtime")
    if not isinstance(runtime, dict) or not valid_sha256(runtime.get("sha256")):
        raise MatrixCheckError("compiler build receipt lacks bootstrap runtime identity")
    if (
        identity["dirty"] is not False
        or before.get("dirty") is not False
        or before.get("git_sha") != identity["git_sha"]
        or before.get("repo_compiler_inputs_sha256") != identity["repo_compiler_inputs_sha256"]
        or identity["git_sha"] == "0" * 40
    ):
        raise MatrixCheckError("compiler build receipt does not bind to this clean source snapshot")
    if (
        receipt.get("compiler") != identity["compiler"]
        or identity["compiler"].get("runtime") is None
    ):
        raise MatrixCheckError("compiler build receipt does not match selected compiler/runtime bytes")
    return receipt


def valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def produce_build_receipt(args: argparse.Namespace, repo: Path) -> int:
    """Opt-in: invoke the existing fork builder in an explicitly fresh external directory."""
    if args.build_work_dir is None or args.build_receipt_out is None:
        raise MatrixCheckError("receipt production requires --build-work-dir and --build-receipt-out")
    work = args.build_work_dir.absolute().resolve()
    out = args.build_receipt_out.absolute().resolve()
    if work.is_relative_to(repo) or out.is_relative_to(repo) or out.is_relative_to(work):
        raise MatrixCheckError("receipt and fresh build directory must be outside the source checkout")
    if work.exists() or out.exists():
        raise MatrixCheckError("refusing to overwrite an existing build directory or receipt")
    source_arg = args.compiler_source or os.environ.get("KOVA_COMPILER_SRC")
    if not source_arg:
        raise MatrixCheckError("receipt production requires --compiler-source or KOVA_COMPILER_SRC")
    source = Path(source_arg).resolve(strict=True)
    bootstrap_arg = os.environ.get("KOVA_BIN") or shutil.which("kova")
    if not bootstrap_arg:
        raise MatrixCheckError("receipt production requires installed KOVA_BIN")
    bootstrap = Path(bootstrap_arg).resolve(strict=True)
    if work.is_relative_to(source) or out.is_relative_to(source):
        raise MatrixCheckError("receipt output must not modify the pinned upstream source")
    bootstrap_runtime = (bootstrap.parent / "kova-runtime").resolve(strict=True)
    if work.is_relative_to(bootstrap_runtime) or out.is_relative_to(bootstrap_runtime):
        raise MatrixCheckError("receipt output must not modify the bootstrap runtime")

    def build_inputs() -> dict[str, Any]:
        sha, dirty = collect_git_state(repo)
        if dirty or sha == "0" * 40:
            raise MatrixCheckError("compiler build receipt requires a clean Git snapshot")
        return {
            "git_sha": sha, "dirty": dirty,
            "repo_compiler_inputs_sha256": repo_compiler_inputs_digest(repo),
            "compiler_source": tree_identity(source),
            "bootstrap": executable_identity(bootstrap),
            "host_tools": host_tools_identity(),
            "host_tools_scope": HOST_TOOLS_SCOPE,
        }

    before = build_inputs()
    validate_host_tools_identity(before)
    work.mkdir(parents=False)
    env = {
        **os.environ,
        "KOVA_WORK_DIR": str(work),
        "KOVA_COMPILER_SRC": str(source),
        "KOVA_BIN": str(bootstrap),
    }
    command = ["bash", "kova_fork/build_fork.sh"]
    proc = subprocess.run(command, cwd=repo, env=env)
    if proc.returncode != 0:
        raise MatrixCheckError(f"fork build failed (rc={proc.returncode}); no receipt produced")
    after = build_inputs()
    if before != after:
        raise MatrixCheckError("fork build input identity changed during build; no receipt produced")
    compiler = executable_identity(work / "kova-out/release/kova_proved")
    if compiler["runtime"] is None:
        raise MatrixCheckError("built compiler has no adjacent runtime; no receipt produced")
    receipt = {
        "schema": BUILD_RECEIPT_SCHEMA,
        "inputs_before": before,
        "inputs_after": after,
        "build_result": {"command": command, "returncode": proc.returncode},
        "compiler": compiler,
    }
    with out.open("x", encoding="utf-8") as fh:
        fh.write(json.dumps(receipt, indent=2) + "\n")
    print(f"Built compiler: {compiler['path']}\nLocal build receipt: {out}")
    return 0


def execute_case(harness: MatrixHarness, case: MatrixCase) -> dict[str, Any]:
    cid, bug_class, desc, oracle, fn = case
    tracker = CaseTracker(id=cid, bug_class=bug_class, description=desc)
    t_case = time.perf_counter()
    status = "pass"
    err_msg: str | None = None
    artifact_sha: str | None = None
    try:
        harness.check_cancelled()
        fn(harness, tracker)
        step_dicts = [s.to_dict() for s in tracker.steps]
        validate_case_inventory(cid, tracker.validations, step_dicts)
        artifact_sha = artifact_receipt_digest(step_dicts)
    except Exception as exc:
        status = "fail"
        err_msg = str(exc)
    case_ms = round((time.perf_counter() - t_case) * 1000.0, 3)

    expected = CASE_VALIDATIONS[cid]
    # A duplicate/unexpected record never increases passed coverage; the
    # exact ordered inventory above separately rejects such a case.
    completed = {v["id"] for v in tracker.validations if v["ok"] is True}
    actual = sum(1 for i in expected if i in completed)
    return {
        "id": cid,
        "status": status,
        "duration_ms": case_ms,
        "expected_cases": len(expected),
        "actual_cases": actual,
        "oracle": oracle,
        "requires_binary": True,
        "requires_artifact": True,
        "binary_sha256": harness.kova_proved_sha256,
        "artifact_sha256": artifact_sha,
        "diagnostics": [] if err_msg is None else [err_msg],
        "bug_class": bug_class,
        "description": desc,
        "warm_duration_ms": round(tracker.warm_duration_ms, 3),
        "cold_duration_ms": round(tracker.cold_duration_ms, 3),
        "warm_noop_ms": tracker.warm_noop_ms,
        "noop_hit": tracker.noop_hit.to_dict() if tracker.noop_hit is not None else None,
        "steps": [s.to_dict() for s in tracker.steps],
        "required_validations": list(expected),
        "validations": tracker.validations,
        "error": err_msg,
    }


def iter_case_reports(harness: MatrixHarness, selected: list[MatrixCase], *, jobs: int,
                      fail_at_end: bool) -> Iterator[dict[str, Any]]:
    if jobs == 1:
        for case in selected:
            report = execute_case(harness, case)
            yield report
            if report["status"] == "fail" and not fail_at_end:
                return
        return

    from concurrent.futures import ThreadPoolExecutor

    # Only the complete fail-at-end gate requests parallelism. Keep M01's
    # primary no-op latency check isolated from the other matrix workers.
    # Every remaining case owns its temporary dirs and warm/cold caches;
    # do not parallelize mutations/builds within a case or share caches.
    yield execute_case(harness, selected[0])
    # Start historically expensive cases first; this affects scheduling only,
    # never the case inventory, report order or individual validation order.
    heavy_first = {prefix: i for i, prefix in enumerate(
        ("M09", "M07", "M04", "M08", "M06", "M05", "M03", "M10", "M02")
    )}
    pending = sorted(selected[1:], key=lambda c: heavy_first.get(c[0].split("_", 1)[0], len(heavy_first)))
    stop = threading.Event()
    harness._stop_event = stop
    pool = ThreadPoolExecutor(max_workers=jobs)
    try:
        futures = {case[0]: pool.submit(execute_case, harness, case) for case in pending}
        # Await in canonical order, regardless of completion order. Individual
        # case failures are reports, not reasons to abandon other cases.
        for case in selected[1:]:
            yield futures[case[0]].result()
    except BaseException:
        # KeyboardInterrupt / generator close is not an ordinary case failure.
        # Cancel queued work before waiting. Active fixtures finish their
        # current command (which retains the caller's process-group semantics)
        # and stop before launching another, unwinding their temporary dirs.
        stop.set()
        pool.shutdown(wait=True, cancel_futures=True)
        raise
    else:
        pool.shutdown(wait=True)
        harness._stop_event = None


def parse_args(argv: list[str]) -> argparse.Namespace:
    script_dir = Path(__file__).resolve().parent
    default_kova = Path(
        os.environ.get(
            "KOVA_PROVED_BIN",
            str(script_dir / "src_work" / "kova-out" / "release" / "kova_proved"),
        )
    )
    default_kbind = script_dir.parent / "kbind" / "kbind.py"

    parser = argparse.ArgumentParser(
        description="Assurance Layer Pillar 4: Differential warm vs --no-cache Native Toolchain Matrix"
    )
    parser.add_argument(
        "--kova-proved",
        type=Path,
        default=default_kova,
        help=f"Path to kova_proved binary (default: {default_kova})",
    )
    parser.add_argument(
        "--kbind",
        type=Path,
        default=default_kbind,
        help=f"Path to kbind.py (default: {default_kbind})",
    )
    parser.add_argument(
        "--compiler-receipt", type=Path,
        default=os.environ.get("KOVA_PROVED_RECEIPT") or None,
        help="Local clean-snapshot build receipt; without it compiler behavior is external-tool scoped",
    )
    parser.add_argument(
        "--build-work-dir", type=Path,
        help="Opt-in receipt production: fresh directory outside the checkout for the existing fork builder",
    )
    parser.add_argument(
        "--build-receipt-out", type=Path,
        help="Opt-in receipt production: new JSON path outside the checkout and build directory",
    )
    parser.add_argument(
        "--compiler-source", type=Path,
        help="Pinned upstream compiler source for receipt production (or KOVA_COMPILER_SRC)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit kova-evidence-v1 JSON report to stdout",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=None,
        help="Write kova-evidence-v1 JSON report to path",
    )
    parser.add_argument(
        "--fail-at-end",
        action="store_true",
        help="Run all selected matrix cases even after failures and report all failures",
    )
    parser.add_argument(
        "--jobs", type=int, choices=range(1, MAX_MATRIX_JOBS + 1), default=1,
        help="Parallel case workers (default: 1; >1 requires the full --fail-at-end matrix; M01 runs alone first)",
    )
    parser.add_argument(
        "--case",
        action="append",
        default=[],
        help="Run only specified case ID(s) (repeatable)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all matrix case IDs and exit",
    )
    args = parser.parse_args(argv)
    if args.jobs > 1 and (not args.fail_at_end or args.case or args.list
                          or args.build_work_dir is not None or args.build_receipt_out is not None):
        parser.error("--jobs > 1 requires the full --fail-at-end matrix")
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    script_path = Path(__file__).resolve()
    repo_root = script_path.parent.parent

    if args.build_work_dir is not None or args.build_receipt_out is not None:
        if args.list or args.case or args.evidence_out or args.json or args.compiler_receipt:
            raise MatrixCheckError("receipt production is a separate build command, not a matrix run")
        return produce_build_receipt(args, repo_root)

    if args.list:
        for cid, bug_class, desc, _oracle, _fn in MATRIX_CASES:
            print(f"{cid}\t[{bug_class}]\t{desc}")
        return 0

    if args.case:
        known = {c[0] for c in MATRIX_CASES}
        unknown = [c for c in args.case if c not in known]
        if unknown:
            sys.stderr.write(f"ERROR: unknown matrix case ID(s): {', '.join(unknown)}\n")
            return 2
        selected = [c for c in MATRIX_CASES if c[0] in set(args.case)]
    else:
        selected = list(MATRIX_CASES)

    harness = MatrixHarness(args.kova_proved, args.kbind)
    before = capture_matrix_identity(script_path, harness)
    # Confirm the digest used by the run corresponds to the captured inputs.
    if (
        before["compiler"]["sha256"] != harness.kova_proved_sha256
        or before["kbind"]["sha256"] != harness.kbind_sha256
    ):
        raise MatrixCheckError("selected tools changed before the matrix started")
    receipt = None
    receipt_path = args.compiler_receipt.resolve(strict=True) if args.compiler_receipt else None
    receipt_sha = sha256_file(receipt_path) if receipt_path else None
    if receipt_path is not None:
        receipt = load_build_receipt(receipt_path, before)
        if sha256_file(receipt_path) != receipt_sha:
            raise MatrixCheckError("compiler build receipt changed before the matrix started")
    kova_ver = probe_kova_version(harness.kova_proved, harness.kova_proved_sha256)
    clang_ver = detect_clang_version()

    t_all = time.perf_counter()
    case_reports: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    noop_latencies: list[float] = []

    for report in iter_case_reports(harness, selected, jobs=args.jobs, fail_at_end=args.fail_at_end):
        case_reports.append(report)
        if report["status"] == "pass":
            passed += 1
        else:
            failed += 1
        if report["warm_noop_ms"] is not None:
            noop_latencies.append(report["warm_noop_ms"])

        if not args.json:
            noop_ms = report["warm_noop_ms"]
            noop_str = f" noop={noop_ms:.2f}ms" if noop_ms is not None else ""
            tag = "PASS" if report["status"] == "pass" else "FAIL"
            print(
                f"[{tag}] {report['id']} ({report['bug_class']}): "
                f"total={report['duration_ms']:.1f}ms warm={report['warm_duration_ms']:.1f}ms "
                f"cold={report['cold_duration_ms']:.1f}ms{noop_str}",
                flush=True,
            )
            if report["error"]:
                sys.stderr.write(f"  ERROR [{report['id']}]: {report['error']}\n")

    total_ms = round((time.perf_counter() - t_all) * 1000.0, 3)
    provenance_error = None
    try:
        validate_host_tools_identity(before, require_m09=any(
            c["id"] == "M09_kbind_deployment_target_and_objc_categories" and c["status"] == "pass"
            for c in case_reports
        ))
        after = capture_matrix_identity(script_path, harness)
        if after != before:
            provenance_error = "matrix input/tool identity changed during the run"
        elif receipt_path is not None and sha256_file(receipt_path) != receipt_sha:
            provenance_error = "compiler build receipt changed during the run"
    except Exception as exc:
        after = None
        provenance_error = f"could not recapture matrix input/tool identity: {exc}"
    overall_status = (
        "pass" if failed == 0 and passed == len(selected) and provenance_error is None else "fail"
    )
    primary_noop_ms = (
        case_reports[0]["warm_noop_ms"]
        if case_reports and case_reports[0]["id"] == "M01_noop_hit_c_objc"
        and case_reports[0]["warm_noop_ms"] is not None
        else (noop_latencies[0] if noop_latencies else None)
    )
    avg_noop_ms = (
        round(sum(noop_latencies) / len(noop_latencies), 3) if noop_latencies else None
    )

    tool_versions: dict[str, str] = {
        "kova": kova_ver,
        "kova_proved": kova_ver,
        "kbind": f"kbind-sha256:{harness.kbind_sha256[:12]}",
    }
    tool_digests: dict[str, str] = {
        "kova": harness.kova_proved_sha256,
        "kova_proved": harness.kova_proved_sha256,
        "kbind": harness.kbind_sha256,
    }
    tool_paths = {
        "kova": str(harness.kova_proved),
        "kova_proved": str(harness.kova_proved),
        "kbind": str(harness.kbind),
    }
    for name, tool in before["host_tools"].items():
        if tool is None:
            continue
        tool_paths[name] = tool["path"]
        tool_digests[name] = tool["sha256"]
        tool_versions[name] = clang_ver if name == "clang" else (
            platform.python_version() if name == "python" else f"{name}-sha256:{tool['sha256'][:12]}"
        )

    evidence: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "mode": "assurance",
        "git_sha": before["git_sha"],
        "dirty": before["dirty"],
        "source_digest": before["source_digest"],
        "target": detect_target(),
        "tool_versions": tool_versions,
        "tool_digests": tool_digests,
        "tool_paths": tool_paths,
        "required_checks": [c[0] for c in selected],
        "checks": case_reports,
        "overall_status": overall_status,
        "pillar": "pillar4_warm_cold_matrix",
        "cache_policy": "deliberate-warm-and-no-cache-comparison",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "kova_proved_path": str(harness.kova_proved),
        "kova_proved_sha256": harness.kova_proved_sha256,
        "kbind_path": str(harness.kbind),
        "kbind_sha256": harness.kbind_sha256,
        "tool_provenance": {
            "scope": "snapshot-bound" if receipt is not None else "external-tool",
            "scope_note": (
                "Local successful-build receipt matched the selected compiler/runtime and clean snapshot."
                if receipt is not None else
                "Observed behavior of the exact selected compiler; no assertion it was built from this Git revision."
            ),
            "identity_before": before,
            "identity_after": after,
            "identities_match": provenance_error is None,
            "build_receipt": receipt,
            "receipt_path": str(receipt_path) if receipt_path else None,
            "receipt_sha256": receipt_sha,
            "error": provenance_error,
        },
        "host": {
            "platform": sys.platform,
            "machine": platform.machine(),
            "macos_version": platform.mac_ver()[0],
            "python_version": platform.python_version(),
            "clang_version": clang_ver,
        },
        "options": {
            "fail_at_end": bool(args.fail_at_end),
            "jobs": args.jobs,
            "selected_cases": [c[0] for c in selected],
        },
        "summary": {
            "total": len(selected),
            "executed": len(case_reports),
            "passed": passed,
            "failed": failed,
            "total_duration_ms": total_ms,
            "warm_noop_latency_ms": primary_noop_ms,
            "mean_warm_noop_latency_ms": avg_noop_ms,
        },
        "cases": case_reports,
    }

    if args.evidence_out is not None:
        args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = args.evidence_out.with_suffix(args.evidence_out.suffix + ".tmp")
        tmp_out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        tmp_out.replace(args.evidence_out)

    if args.json:
        print(json.dumps(evidence, indent=2))
    else:
        noop_summary = (
            f", warm_noop={primary_noop_ms:.2f}ms (mean={avg_noop_ms:.2f}ms)"
            if primary_noop_ms is not None and avg_noop_ms is not None
            else ""
        )
        print(
            f"=== WARM/COLD MATRIX {overall_status.upper()}: "
            f"{passed}/{len(selected)} passed, {failed} failed, "
            f"total={total_ms:.1f}ms{noop_summary} ==="
        )

    return 0 if overall_status == "pass" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
