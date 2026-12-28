"""Apple Silicon M3 Max hardware topology & dynamic execution telemetry.

Uses strictly documented, sanctioned macOS user-space tools:
- `sysctl`, `sw_vers`, `uname` for hardware and OS topology
- `/usr/bin/time -l` + `time.perf_counter()` for dynamic runtime, RSS,
  page faults, context switches, and retired instructions / elapsed cycles.
"""

from __future__ import annotations

import os
import re
import statistics
import subprocess
import time
from typing import Any


def _sysctl_raw(keys: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key in keys:
        proc = subprocess.run(
            ["/usr/sbin/sysctl", "-n", key],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            val = proc.stdout.strip()
            if val != "":
                out[key] = val
    return out


def _as_int(d: dict[str, str], key: str, default: int = 0) -> int:
    try:
        return int(d[key])
    except (KeyError, ValueError):
        return default


def query_m3_topology() -> dict[str, Any]:
    """Query Apple Silicon CPU, cache hierarchy, memory, and ISA flags via sysctl."""
    keys = [
        "machdep.cpu.brand_string",
        "hw.ncpu",
        "hw.physicalcpu",
        "hw.logicalcpu",
        "hw.memsize",
        "hw.cachelinesize",
        "hw.l1icachesize",
        "hw.l1dcachesize",
        "hw.l2cachesize",
        "hw.perflevel0.name",
        "hw.perflevel0.physicalcpu",
        "hw.perflevel0.logicalcpu",
        "hw.perflevel0.l1icachesize",
        "hw.perflevel0.l1dcachesize",
        "hw.perflevel0.l2cachesize",
        "hw.perflevel0.cpusperl2",
        "hw.perflevel1.name",
        "hw.perflevel1.physicalcpu",
        "hw.perflevel1.logicalcpu",
        "hw.perflevel1.l1icachesize",
        "hw.perflevel1.l1dcachesize",
        "hw.perflevel1.l2cachesize",
        "hw.perflevel1.cpusperl2",
        "hw.optional.neon",
        "hw.optional.arm.AdvSIMD",
        "hw.optional.arm.FEAT_DotProd",
        "hw.optional.arm.FEAT_BF16",
        "hw.optional.arm.FEAT_I8MM",
        "hw.optional.arm.FEAT_FP16",
        "hw.optional.arm.FEAT_LSE",
        "hw.optional.arm.FEAT_LSE2",
        "hw.optional.arm.FEAT_CRC32",
        "hw.optional.arm.FEAT_AES",
        "hw.optional.arm.FEAT_SHA256",
        "hw.optional.arm.FEAT_SHA3",
        "hw.optional.arm.FEAT_BTI",
        "hw.optional.arm.FEAT_PAuth",
        "hw.optional.arm.FEAT_SME",
        "hw.optional.arm.FEAT_SME2",
        "hw.optional.arm.FEAT_SVE_B16B16",
        "hw.optional.arm.sme_max_svl_b",
    ]
    raw = _sysctl_raw(keys)

    macos_ver = subprocess.run(
        ["/usr/bin/sw_vers", "-productVersion"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    uname_rm = subprocess.run(
        ["/usr/bin/uname", "-rm"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()

    p_cores = _as_int(raw, "hw.perflevel0.physicalcpu")
    p_per_l2 = _as_int(raw, "hw.perflevel0.cpusperl2")
    e_cores = _as_int(raw, "hw.perflevel1.physicalcpu")
    e_per_l2 = _as_int(raw, "hw.perflevel1.cpusperl2")
    mem_bytes = _as_int(raw, "hw.memsize")

    feature_keys = [
        ("neon", "hw.optional.neon"),
        ("AdvSIMD", "hw.optional.arm.AdvSIMD"),
        ("FEAT_DotProd", "hw.optional.arm.FEAT_DotProd"),
        ("FEAT_BF16", "hw.optional.arm.FEAT_BF16"),
        ("FEAT_I8MM", "hw.optional.arm.FEAT_I8MM"),
        ("FEAT_FP16", "hw.optional.arm.FEAT_FP16"),
        ("FEAT_LSE", "hw.optional.arm.FEAT_LSE"),
        ("FEAT_LSE2", "hw.optional.arm.FEAT_LSE2"),
        ("FEAT_CRC32", "hw.optional.arm.FEAT_CRC32"),
        ("FEAT_AES", "hw.optional.arm.FEAT_AES"),
        ("FEAT_SHA256", "hw.optional.arm.FEAT_SHA256"),
        ("FEAT_SHA3", "hw.optional.arm.FEAT_SHA3"),
        ("FEAT_BTI", "hw.optional.arm.FEAT_BTI"),
        ("FEAT_PAuth", "hw.optional.arm.FEAT_PAuth"),
        ("FEAT_SME", "hw.optional.arm.FEAT_SME"),
        ("FEAT_SME2", "hw.optional.arm.FEAT_SME2"),
        ("FEAT_SVE_B16B16", "hw.optional.arm.FEAT_SVE_B16B16"),
    ]
    features = {name: (_as_int(raw, k) == 1) for name, k in feature_keys}
    features["sme_max_svl_bytes"] = _as_int(raw, "hw.optional.arm.sme_max_svl_b")

    return {
        "cpu_brand": raw.get("machdep.cpu.brand_string", "unknown"),
        "macos_version": macos_ver,
        "kernel": uname_rm,
        "ncpu": _as_int(raw, "hw.ncpu"),
        "physical_cpu": _as_int(raw, "hw.physicalcpu"),
        "logical_cpu": _as_int(raw, "hw.logicalcpu"),
        "memsize_bytes": mem_bytes,
        "memsize_gib": round(mem_bytes / (1024**3), 2) if mem_bytes else 0.0,
        "cacheline_bytes": _as_int(raw, "hw.cachelinesize"),
        "perflevel0": {
            "name": raw.get("hw.perflevel0.name", "Performance"),
            "cores": p_cores,
            "l1i_bytes": _as_int(raw, "hw.perflevel0.l1icachesize"),
            "l1d_bytes": _as_int(raw, "hw.perflevel0.l1dcachesize"),
            "l2_bytes": _as_int(raw, "hw.perflevel0.l2cachesize"),
            "cpus_per_l2": p_per_l2,
            "l2_clusters": (p_cores // p_per_l2) if p_per_l2 > 0 else 0,
        },
        "perflevel1": {
            "name": raw.get("hw.perflevel1.name", "Efficiency"),
            "cores": e_cores,
            "l1i_bytes": _as_int(raw, "hw.perflevel1.l1icachesize"),
            "l1d_bytes": _as_int(raw, "hw.perflevel1.l1dcachesize"),
            "l2_bytes": _as_int(raw, "hw.perflevel1.l2cachesize"),
            "cpus_per_l2": e_per_l2,
            "l2_clusters": (e_cores // e_per_l2) if e_per_l2 > 0 else 0,
        },
        "arm_features": features,
    }


_TIME_REAL_RE = re.compile(
    r"^\s*([0-9]+(?:\.[0-9]+)?)\s+real\s+([0-9]+(?:\.[0-9]+)?)\s+user\s+([0-9]+(?:\.[0-9]+)?)\s+sys\s*$"
)
_TIME_METRIC_RE = re.compile(r"^\s*([0-9]+)\s+(.+?)\s*$")

_METRIC_MAP = {
    "maximum resident set size": "max_rss_bytes",
    "peak memory footprint": "peak_memory_footprint_bytes",
    "page reclaims": "page_reclaims",
    "page faults": "page_faults",
    "swaps": "swaps",
    "voluntary context switches": "voluntary_ctx_switches",
    "involuntary context switches": "involuntary_ctx_switches",
    "instructions retired": "instructions_retired",
    "cycles elapsed": "cycles_elapsed",
}


def parse_time_l_stderr(stderr_text: str) -> dict[str, Any]:
    """Parse `/usr/bin/time -l` stderr output into structured metrics."""
    res: dict[str, Any] = {}
    for line in stderr_text.splitlines():
        m = _TIME_REAL_RE.match(line)
        if m:
            res["real_s"] = float(m.group(1))
            res["user_s"] = float(m.group(2))
            res["sys_s"] = float(m.group(3))
            continue
        mm = _TIME_METRIC_RE.match(line)
        if mm:
            val = int(mm.group(1))
            label = mm.group(2).strip().lower()
            if label in _METRIC_MAP:
                res[_METRIC_MAP[label]] = val
    ins = res.get("instructions_retired")
    cyc = res.get("cycles_elapsed")
    if isinstance(ins, int) and isinstance(cyc, int) and cyc > 0:
        res["ipc"] = round(ins / cyc, 4)
    return res


def measure_command_time_l(
    cmd: list[str],
    *,
    reps: int = 7,
    warmup: int = 1,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run a command with `/usr/bin/time -l` across multiple reps and aggregate stats."""
    full_env = os.environ.copy()
    if env:
        full_env.update(env)

    for _ in range(warmup):
        w = subprocess.run(cmd, cwd=cwd, env=full_env, capture_output=True, text=True, check=False)
        if w.returncode != 0:
            raise RuntimeError(
                f"Warmup command failed (rc={w.returncode}): {' '.join(cmd)}\n"
                f"stdout={w.stdout[:400]}\nstderr={w.stderr[:400]}"
            )

    samples: list[dict[str, Any]] = []
    first_stdout = ""
    for i in range(reps):
        t0 = time.perf_counter()
        proc = subprocess.run(
            ["/usr/bin/time", "-l", *cmd],
            cwd=cwd,
            env=full_env,
            capture_output=True,
            text=True,
            check=False,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0:
            raise RuntimeError(
                f"Timed command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
                f"stdout={proc.stdout[:400]}\nstderr={proc.stderr[:400]}"
            )
        if i == 0:
            first_stdout = proc.stdout.strip()
        parsed = parse_time_l_stderr(proc.stderr)
        parsed["wall_ms"] = round(wall_ms, 3)
        samples.append(parsed)

    def _med(field: str) -> Any:
        vals = [s[field] for s in samples if field in s]
        if not vals:
            return None
        v = statistics.median(vals)
        return round(v, 4) if isinstance(v, float) else v

    wall_vals = [s["wall_ms"] for s in samples]
    summary: dict[str, Any] = {
        "cmd": cmd,
        "reps": reps,
        "warmup": warmup,
        "stdout": first_stdout,
        "wall_ms_median": round(statistics.median(wall_vals), 3),
        "wall_ms_mean": round(statistics.mean(wall_vals), 3),
        "wall_ms_min": round(min(wall_vals), 3),
        "wall_ms_max": round(max(wall_vals), 3),
        "wall_ms_stdev": round(statistics.stdev(wall_vals), 3) if len(wall_vals) > 1 else 0.0,
        "user_s_median": _med("user_s"),
        "sys_s_median": _med("sys_s"),
        "max_rss_bytes_median": _med("max_rss_bytes"),
        "peak_memory_footprint_bytes_median": _med("peak_memory_footprint_bytes"),
        "page_reclaims_median": _med("page_reclaims"),
        "page_faults_median": _med("page_faults"),
        "voluntary_ctx_switches_median": _med("voluntary_ctx_switches"),
        "involuntary_ctx_switches_median": _med("involuntary_ctx_switches"),
        "instructions_retired_median": _med("instructions_retired"),
        "cycles_elapsed_median": _med("cycles_elapsed"),
        "ipc_median": _med("ipc"),
        "samples": samples,
    }
    return summary
