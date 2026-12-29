#!/usr/bin/env python3
"""Unit and CLI smoke tests for R1-15, R1-16, R1-30, and R2-10 in Stage 6 VIR bench scripts."""

from __future__ import annotations

import copy
import json
import statistics
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH_DIR))

import stage6_vir_ab as ab
import stage6_vir_full_gate as fg


def make_synthetic_macho64(text_payload: bytes) -> bytes:
    """Build a minimal valid 64-bit Mach-O file containing one `__TEXT,__text` section."""
    sect_offset = 32 + 72 + 80
    sect_size = len(text_payload)
    seg_cmd_size = 72 + 80
    header = struct.pack(
        "<IiiIIIII",
        fg.MH_MAGIC_64,
        fg.CPU_TYPE_ARM64,
        0,
        2,
        1,
        seg_cmd_size,
        0,
        0,
    )
    seg_name = b"__TEXT".ljust(16, b"\x00")
    seg_cmd = struct.pack(
        "<II16sQQQQiiII",
        fg.LC_SEGMENT_64,
        seg_cmd_size,
        seg_name,
        0x100000000,
        0x4000,
        0,
        sect_offset + sect_size,
        7,
        5,
        1,
        0,
    )
    sect_name = b"__text".ljust(16, b"\x00")
    sect = struct.pack(
        "<16s16sQQIIIIIIII",
        sect_name,
        seg_name,
        0x100000000 + sect_offset,
        sect_size,
        sect_offset,
        2,
        0,
        0,
        0x80000400,
        0,
        0,
        0,
    )
    return header + seg_cmd + sect + text_payload


def init_temp_git_repo(repo: Path) -> tuple[str, str]:
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test User"], check=True)
    (repo / "a.txt").write_text("rev-A\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "A"], check=True, capture_output=True)
    rev_a = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    (repo / "a.txt").write_text("rev-B\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "B"], check=True, capture_output=True)
    rev_b = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    return rev_a, rev_b


class Stage6VirGatesTest(unittest.TestCase):
    def test_r1_15_cert_and_macho_digests(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ws_a = root / "ws_a"
            ws_b = root / "ws_b"
            ws_a.mkdir()
            ws_b.mkdir()

            # Identical semantic cert across different workspace roots -> semantic_exact_match=True
            cert_a_txt = (
                "kprove-cert-v4\n"
                "@meta\tkova_version\t0.3.1\n"
                f"@dep\t{ws_a}/src/foo.kova\taaa111\n"
                f"{ws_a}/src/foo.kova\tfn_one\taaa111\n"
            )
            cert_b_same_txt = (
                "kprove-cert-v4\n"
                "@meta\tkova_version\t0.3.1\n"
                f"@dep\t{ws_b}/src/foo.kova\taaa111\n"
                f"{ws_b}/src/foo.kova\tfn_one\taaa111\n"
            )
            # Same function names, DIFFERENT provenance hash -> MUST NOT be exact_match!
            cert_b_tampered_txt = (
                "kprove-cert-v4\n"
                "@meta\tkova_version\t0.3.1\n"
                f"@dep\t{ws_b}/src/foo.kova\tbbb222\n"
                f"{ws_b}/src/foo.kova\tfn_one\tbbb222\n"
            )

            p_a = root / "a.kproof"
            p_b_same = root / "b_same.kproof"
            p_b_bad = root / "b_bad.kproof"
            p_a.write_text(cert_a_txt, encoding="utf-8")
            p_b_same.write_text(cert_b_same_txt, encoding="utf-8")
            p_b_bad.write_text(cert_b_tampered_txt, encoding="utf-8")

            info_a = fg.inspect_proof_cert(p_a, ws_a)
            info_b_same = fg.inspect_proof_cert(p_b_same, ws_b)
            info_b_bad = fg.inspect_proof_cert(p_b_bad, ws_b)

            cmp_ok = fg.compare_proof_certs(info_a, info_b_same)
            self.assertTrue(cmp_ok["semantic_exact_match"])
            self.assertTrue(cmp_ok["exact_match"])
            self.assertFalse(cmp_ok["raw_bytes_exact_match"])
            self.assertEqual(len(cmp_ok["raw_sha256"]["A"]), 64)
            self.assertEqual(len(cmp_ok["normalized_sha256"]["A"]), 64)

            cmp_bad = fg.compare_proof_certs(info_a, info_b_bad)
            self.assertFalse(cmp_bad["semantic_exact_match"])
            self.assertFalse(cmp_bad["exact_match"])
            self.assertNotEqual(cmp_bad["normalized_sha256"]["A"], cmp_bad["normalized_sha256"]["B"])

            # Mach-O __TEXT,__text digest: identical size with 1 byte flipped MUST NOT be exact_match!
            bin1 = root / "bin1"
            bin2 = root / "bin2"
            bin3 = root / "bin3"
            bin1.write_bytes(make_synthetic_macho64(b"\x10\x20\x30\x40" * 4))
            bin2.write_bytes(make_synthetic_macho64(b"\x10\x20\x30\x40" * 4))
            bin3.write_bytes(make_synthetic_macho64(b"\x10\x20\x30\x41" + b"\x10\x20\x30\x40" * 3))

            m1 = fg.inspect_macho_binary(bin1)
            m2 = fg.inspect_macho_binary(bin2)
            m3 = fg.inspect_macho_binary(bin3)
            c_same = fg.compare_macho_binaries(m1, m2)
            self.assertTrue(c_same["bin_exact_match"])
            self.assertTrue(c_same["text_exact_match"])

            c_diff = fg.compare_macho_binaries(m1, m3)
            self.assertEqual(c_diff["bin_bytes"]["A"], c_diff["bin_bytes"]["B"])
            self.assertEqual(c_diff["text_bytes"]["A"], c_diff["text_bytes"]["B"])
            self.assertFalse(c_diff["bin_exact_match"])
            self.assertFalse(c_diff["text_exact_match"])

            # Real Mach-O binary check against repo-local kprove release binary if present
            real_kprove = BENCH_DIR.parent / "kprove/kova-out/release/kprove"
            if real_kprove.is_file():
                rm = fg.inspect_macho_binary(real_kprove)
                self.assertGreater(rm["text_bytes"], 1024)
                self.assertEqual(len(rm["text_sha256"]), 64)
                self.assertEqual(len(rm["bin_sha256"]), 64)

    def test_r1_16_immutable_snapshots_and_dirty_b_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            rev_a, rev_b = init_temp_git_repo(repo)

            # Clean repo: immutable snapshots of BOTH A and B succeed with dirty=False
            snap_clean = fg.prepare_ab_snapshots(repo, root / "ab_clean", rev_a, rev_b, allow_dirty=False)
            self.assertFalse(snap_clean["dirty"])
            self.assertIsNone(snap_clean["dirty_diff_sha256"])
            self.assertEqual(snap_clean["rev_b_mode"], "immutable_git_archive")
            self.assertEqual((snap_clean["repo_a"] / "a.txt").read_text(), "rev-A\n")
            self.assertEqual((snap_clean["repo_b"] / "a.txt").read_text(), "rev-B\n")

            # Make working tree dirty -> default MUST reject both via helper AND via CLI!
            (repo / "a.txt").write_text("rev-B-dirty\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "dirty working tree"):
                fg.prepare_ab_snapshots(repo, root / "ab_reject", rev_a, rev_b, allow_dirty=False)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_full_gate.py"),
                    "--repo",
                    str(repo),
                    "--rev-a",
                    rev_a,
                    "--rev-b",
                    rev_b,
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("dirty working tree", proc.stderr)

            # R1-16 sibling: stage6_vir_ab.py MUST ALSO build Side B from immutable git archive
            # and reject a dirty working tree by default (both helper AND CLI)!
            with self.assertRaisesRegex(RuntimeError, "dirty working tree"):
                ab.prepare_elseif_snapshots(repo, root / "ab_elseif_reject", rev_a, rev_b, allow_dirty=False)

            proc_ab_dirty = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "elseif",
                    "--repo",
                    str(repo),
                    "--rev-a",
                    rev_a,
                    "--rev-b",
                    rev_b,
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_ab_dirty.returncode, 0)
            self.assertIn("dirty working tree", proc_ab_dirty.stderr)

            # With --allow-dirty -> explicitly records dirty=True and exact 64-char dirty_diff_sha256
            snap_dirty = fg.prepare_ab_snapshots(repo, root / "ab_dirty", rev_a, rev_b, allow_dirty=True)
            self.assertTrue(snap_dirty["dirty"])
            self.assertEqual(snap_dirty["rev_b_mode"], "dirty_worktree_snapshot")
            self.assertIsNotNone(snap_dirty["dirty_diff_sha256"])
            self.assertEqual(len(snap_dirty["dirty_diff_sha256"]), 64)
            self.assertEqual((snap_dirty["repo_b"] / "a.txt").read_text(), "rev-B-dirty\n")

            snap_ab_dirty = ab.prepare_elseif_snapshots(repo, root / "ab_elseif_dirty", rev_a, rev_b, allow_dirty=True)
            self.assertTrue(snap_ab_dirty["dirty"])
            self.assertEqual(snap_ab_dirty["rev_b_mode"], "dirty_worktree_snapshot")
            self.assertEqual((snap_ab_dirty["repo_b"] / "a.txt").read_text(), "rev-B-dirty\n")

            # Restore clean repo and confirm stage6_vir_ab.py snapshots BOTH A and B via immutable_git_archive
            (repo / "a.txt").write_text("rev-B\n", encoding="utf-8")
            snap_ab_clean = ab.prepare_elseif_snapshots(repo, root / "ab_elseif_clean", rev_a, rev_b, allow_dirty=False)
            self.assertFalse(snap_ab_clean["dirty"])
            self.assertEqual(snap_ab_clean["rev_b_mode"], "immutable_git_archive")
            self.assertEqual((snap_ab_clean["repo_a"] / "a.txt").read_text(), "rev-A\n")
            self.assertEqual((snap_ab_clean["repo_b"] / "a.txt").read_text(), "rev-B\n")

    def test_r2_10_every_warmup_and_timed_run_digest_verified(self) -> None:
        # 1. All runs matching -> succeeds and counts every warmup + timed run
        res = fg.run_verified_ab_benchmark(
            mode_name="dot-simd",
            run_fn_a=lambda: {"wall_ms": 10.0, "rss_mib": 12.0, "stdout": "sum=42\n"},
            run_fn_b=lambda: {"wall_ms": 9.5, "rss_mib": 12.0, "stdout": "sum=42\n"},
            warmup_reps=2,
            timed_reps=7,
        )
        self.assertTrue(res["all_runs_digest_match"])
        self.assertEqual(res["mismatch_count"], 0)
        self.assertEqual(res["warmup_runs_verified"], {"A": 2, "B": 2})
        self.assertEqual(res["timed_runs_verified"], {"A": 7, "B": 7})
        self.assertEqual(res["total_runs_verified"], 18)
        self.assertEqual(len(res["reference_stdout_sha256"]), 64)

        # 2. Warmup mismatch on side B MUST fail immediately
        with self.assertRaisesRegex(RuntimeError, r"warmup side=B run=0"):
            fg.run_verified_ab_benchmark(
                mode_name="sum-simd",
                run_fn_a=lambda: {"wall_ms": 10.0, "rss_mib": 12.0, "stdout": "sum=42\n"},
                run_fn_b=lambda: {"wall_ms": 10.0, "rss_mib": 12.0, "stdout": "sum=99\n"},
                warmup_reps=1,
                timed_reps=3,
            )

        # 3. Mid-series mismatch on timed run 2 of 7 (while final run 6 matches!) MUST fail!
        b_calls = {"n": 0}

        def flaky_b() -> dict[str, object]:
            idx = b_calls["n"]
            b_calls["n"] += 1
            # idx 0 = warmup, idx 1..7 = timed 0..6; corrupt ONLY timed run 2 (idx == 3)
            out = "sum=CORRUPT\n" if idx == 3 else "sum=42\n"
            return {"wall_ms": 9.0, "rss_mib": 12.0, "stdout": out}

        with self.assertRaisesRegex(RuntimeError, r"timed side=B run=2"):
            fg.run_verified_ab_benchmark(
                mode_name="tightloop",
                run_fn_a=lambda: {"wall_ms": 10.0, "rss_mib": 12.0, "stdout": "sum=42\n"},
                run_fn_b=flaky_b,
                warmup_reps=1,
                timed_reps=7,
            )

    def test_r1_30_mode_all_requires_valid_full_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            missing = root / "does_not_exist.json"
            proc_missing = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--full-report",
                    str(missing),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_missing.returncode, 0)
            self.assertIn("missing required full Stage 6 A/B report", proc_missing.stderr)

            # Incomplete JSON report MUST also fail non-zero
            incomplete = root / "incomplete.json"
            incomplete.write_text(json.dumps({"meta": {"rev_A": "x"}}), encoding="utf-8")
            proc_inc = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--full-report",
                    str(incomplete),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_inc.returncode, 0)
            self.assertIn("incomplete full report", proc_inc.stderr)

            # Placeholder {"ok": true} sections MUST be REJECTED (both helper AND CLI)!
            placeholder = root / "placeholder.json"
            placeholder_data = {k: {"ok": True} for k in ab.REQUIRED_FULL_REPORT_SECTIONS}
            placeholder.write_text(json.dumps(placeholder_data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "rev_A"):
                ab.verify_full_report(placeholder)
            proc_ph = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--full-report",
                    str(placeholder),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_ph.returncode, 0)
            self.assertIn("rev_A", proc_ph.stderr)

            # Build a real structured Stage 6 full report matching stage6_vir_full_gate.py's schema
            sha_a = "a" * 64
            sha_b = "b" * 64
            sha_c = "c" * 64
            real_rev_a = ab._resolve_expected_rev(ab.DEFAULT_BASE_REV, ab.LANG_ROOT)
            real_rev_b = ab._resolve_expected_rev(ab.DEFAULT_REV_B, ab.LANG_ROOT)
            rev_a_sha = real_rev_a if ab._is_full_git_hex_sha(real_rev_a) else "507612901234567890abcdef1234567890abcdef"
            rev_b_sha = "fedcba0987654321fedcba0987654321fedcba09"
            if rev_b_sha == real_rev_b:
                rev_b_sha = "0123456789abcdef0123456789abcdef01234567"

            def mk_summary(vals: list[float]) -> dict[str, object]:
                return fg.summarize(vals)

            def mk_ab_summary(a_vals: list[float], b_vals: list[float], with_delta: bool = True) -> dict[str, object]:
                sa = mk_summary(a_vals)
                sb = mk_summary(b_vals)
                out: dict[str, object] = {"A": sa, "B": sb}
                if with_delta:
                    out["delta_pct"] = fg.pct_delta(statistics.median(b_vals), statistics.median(a_vals))
                return out

            def mk_bin_parity(
                sz_a: int,
                txt_a: int,
                *,
                sz_b: int | None = None,
                txt_b: int | None = None,
                bin_sha_a: str = sha_a,
                bin_sha_b: str = sha_a,
                txt_sha_a: str = sha_b,
                txt_sha_b: str = sha_b,
            ) -> dict[str, object]:
                sb = sz_a if sz_b is None else sz_b
                tb = txt_a if txt_b is None else txt_b
                return {
                    "bin_bytes": {"A": sz_a, "B": sb, "delta_pct": fg.pct_delta(sb, sz_a)},
                    "bin_kib": {
                        "A": round(sz_a / 1024.0, 1),
                        "B": round(sb / 1024.0, 1),
                        "delta_pct": fg.pct_delta(sb, sz_a),
                    },
                    "bin_sha256": {"A": bin_sha_a, "B": bin_sha_b},
                    "bin_exact_match": bin_sha_a == bin_sha_b,
                    "text_bytes": {"A": txt_a, "B": tb, "delta_pct": fg.pct_delta(tb, txt_a)},
                    "text_kib": {
                        "A": round(txt_a / 1024.0, 1),
                        "B": round(tb / 1024.0, 1),
                        "delta_pct": fg.pct_delta(tb, txt_a),
                    },
                    "text_sha256": {"A": txt_sha_a, "B": txt_sha_b},
                    "text_exact_match": txt_sha_a == txt_sha_b,
                }

            def mk_wave() -> dict[str, object]:
                wave_lats = [
                    [570.0, 574.0, 578.0, 580.0, 582.0, 586.0, 590.0, 596.0],
                    [580.0, 584.0, 588.0, 590.0, 592.0, 596.0, 600.0, 606.0],
                    [590.0, 594.0, 598.0, 600.0, 602.0, 606.0, 610.0, 616.0],
                ]
                wp50_runs = [round(statistics.median(w), 2) for w in wave_lats]
                wp95_runs = [round(fg.percentile(w, 95), 2) for w in wave_lats]
                side_obj = {
                    "worker_count": 8,
                    "workers": [f"wt_{i}" for i in range(8)],
                    "worker_latencies_per_wave": copy.deepcopy(wave_lats),
                    "total_wall_ms": mk_summary([600.0, 610.0, 620.0]),
                    "worker_p50_ms": mk_summary(wp50_runs),
                    "worker_p95_ms": mk_summary(wp95_runs),
                    "peak_concurrent_rss_mib": mk_summary([320.0, 330.0, 340.0]),
                    "peak_concurrent_cpu_pct": mk_summary([95.0, 96.0, 97.0]),
                    "solver_runs_median": 8,
                    "inflight_waits_median": 0,
                }
                return {"A": copy.deepcopy(side_obj), "B": copy.deepcopy(side_obj), "wall_delta_pct": 0.0}

            def mk_valid_report() -> dict[str, object]:
                kp_bp = mk_bin_parity(
                    25000000,
                    22000000,
                    sz_b=25010000,
                    txt_b=22008000,
                    bin_sha_a=sha_a,
                    bin_sha_b=sha_b,
                    txt_sha_a=sha_a,
                    txt_sha_b=sha_b,
                )
                aq_bp = mk_bin_parity(591257, 459571)
                sb_bp = mk_bin_parity(186265, 127180)
                return {
                    "meta": {
                        "rev_A": rev_a_sha,
                        "rev_A_input": "5076129",
                        "rev_B": rev_b_sha,
                        "rev_B_input": "HEAD",
                        "rev_B_mode": "immutable_git_archive",
                        "dirty": False,
                        "dirty_diff_sha256": None,
                        "dirty_status_count": 0,
                        "diff_A_to_B_sha256": sha_c,
                        "kova_version": "kova 0.3.1",
                        "kova_bin_sha256": sha_a,
                        "kova_proved_bin_sha256": sha_b,
                        "z3_version": "Z3 version 5.5.0",
                        "z3_bin_sha256": sha_a,
                        "cvc5_version": "cvc5 1.5.0",
                        "cvc5_bin_sha256": sha_b,
                        "input_digests": {
                            "kprove_A_sha256": sha_a,
                            "kprove_B_sha256": sha_b,
                            "aq_pilot_A_sha256": sha_a,
                            "aq_pilot_B_sha256": sha_a,
                            "libs_A_sha256": sha_a,
                            "libs_B_sha256": sha_a,
                        },
                    },
                    "suite0_kprove_toolchain": {
                        "kprove_a_sha256": sha_a,
                        "kprove_b_sha256": sha_b,
                        "kprove_binary_parity": kp_bp,
                        "kprove_bin_kib": kp_bp["bin_kib"],
                        "kprove_text_kib": kp_bp["text_kib"],
                        "kprove_cold_build_ms": mk_ab_summary([7000.0, 7100.0], [6800.0, 6900.0]),
                        "kprove_cold_build_rss_mib": mk_ab_summary([1250.0, 1260.0], [1260.0, 1270.0]),
                        "kprove_cold_build_footprint_mib": mk_ab_summary([900.0, 910.0], [910.0, 920.0]),
                    },
                    "suite1_regular_builds_tests": {
                        wl: {
                            "wall_ms": mk_ab_summary([50.0, 52.0], [50.0, 51.0]),
                            "rss_mib": mk_ab_summary([60.0, 61.0], [60.0, 61.0]),
                        }
                        for wl in ab.REQUIRED_SUITE1_WORKLOADS
                    },
                    "suite2_incremental_verify": {
                        sc: {
                            "prove_ms": mk_ab_summary([35.0, 36.0], [34.0, 35.0]),
                            "e2e_edit_build_test_prove_ms": mk_ab_summary([450.0, 460.0], [440.0, 450.0]),
                            "rss_mib": mk_ab_summary([35.0, 36.0], [35.0, 36.0], with_delta=False),
                            "vcs_total_median": {"A": 136, "B": 136},
                            "vcs_recomputed_median": {"A": 14, "B": 14},
                            "vc_cache_hit_rate_pct_median": {"A": 89.7, "B": 89.7},
                            "solver_runs_median": {"A": 1, "B": 1},
                        }
                        for sc in ab.REQUIRED_SUITE2_SCENARIOS
                    },
                    "suite3_parallel_8_worktrees": {
                        "n_worktrees": 8,
                        "worker_count": 8,
                        "workers": [f"wt_{i}" for i in range(8)],
                        "cold_8wt": mk_wave(),
                        "warm_8wt": mk_wave(),
                        "divergent_8wt": mk_wave(),
                        "disk": {
                            "A": {
                                "worktrees_total_kib": 74000,
                                "local_release_outputs_kib": 4600,
                                "shared_kova_cache_kib": 2200,
                                "shared_kprove_cache_kib": 4400,
                                "grand_total_mib": round((74000 + 2200 + 4400) / 1024.0, 2),
                            },
                            "B": {
                                "worktrees_total_kib": 74000,
                                "local_release_outputs_kib": 4600,
                                "shared_kova_cache_kib": 2200,
                                "shared_kprove_cache_kib": 4400,
                                "grand_total_mib": round((74000 + 2200 + 4400) / 1024.0, 2),
                            },
                            "total_delta_pct": 0.0,
                            "kprove_cache_delta_pct": 0.0,
                        },
                        "stale_rejection_pass": {"A": True, "B": True},
                    },
                    "suite4_user_binary_and_runtime": {
                        "aq_pilot_bin_kib": aq_bp["bin_kib"],
                        "aq_pilot_text_kib": aq_bp["text_kib"],
                        "aq_pilot_binary_parity": aq_bp,
                        "stage4_bench_bin_kib": sb_bp["bin_kib"],
                        "stage4_bench_text_kib": sb_bp["text_kib"],
                        "stage4_bench_binary_parity": sb_bp,
                        "cert_parity": {
                            "count_A": 13,
                            "count_B": 13,
                            "raw_sha256": {"A": sha_a, "B": sha_a},
                            "raw_bytes_exact_match": True,
                            "normalized_sha256": {"A": sha_b, "B": sha_b},
                            "semantic_exact_match": True,
                            "exact_match": True,
                        },
                        "cold_startup_stage4_bench": {
                            "wall_ms": mk_ab_summary([5.5, 5.6], [5.4, 5.5]),
                            "rss_mib": mk_ab_summary([1.56, 1.56], [1.56, 1.56], with_delta=False),
                        },
                        "aq_pilot_full_workload": {
                            "wall_ms": mk_ab_summary([380.0, 382.0], [375.0, 378.0]),
                            "rss_mib": mk_ab_summary([4.08, 4.09], [4.08, 4.09], with_delta=False),
                        },
                        "runtime_benchmarks": {
                            mode: {
                                "reference_stdout_sha256": sha_c,
                                "all_runs_digest_match": True,
                                "mismatch_count": 0,
                                "warmup_runs_verified": {"A": 1, "B": 1},
                                "timed_runs_verified": {"A": 7, "B": 7},
                                "total_runs_verified": 16,
                                "wall_ms": mk_ab_summary(
                                    [13.0, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6],
                                    [12.9, 13.0, 13.1, 13.2, 13.3, 13.4, 13.5],
                                ),
                                "rss_mib": mk_ab_summary(
                                    [9.22] * 7,
                                    [9.22] * 7,
                                    with_delta=False,
                                ),
                            }
                            for mode in ab.REQUIRED_RUNTIME_MODES
                        },
                    },
                }

            # Real structured report passes verify_full_report (including matching rev_a & rev_b)
            valid = root / "valid.json"
            valid_data = mk_valid_report()
            valid.write_text(json.dumps(valid_data), encoding="utf-8")
            info = ab.verify_full_report(valid, expected_rev_a=rev_a_sha, expected_rev_b=rev_b_sha)
            self.assertEqual(len(info["sha256"]), 64)
            self.assertEqual(len(info["sections"]), len(ab.REQUIRED_FULL_REPORT_SECTIONS))

            # Revision mismatch when expected_rev_a / expected_rev_b differs MUST be rejected (helper AND CLI)!
            with self.assertRaisesRegex(ValueError, "revision mismatch for rev_A"):
                ab.verify_full_report(valid, expected_rev_a="deadbeef")
            with self.assertRaisesRegex(ValueError, "revision mismatch for rev_B"):
                ab.verify_full_report(valid, expected_rev_b="1234567")

            proc_rev_a = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--rev-a",
                    "deadbeef",
                    "--full-report",
                    str(valid),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_rev_a.returncode, 0)
            self.assertIn("revision mismatch for rev_A", proc_rev_a.stderr)

            proc_rev_b = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--rev-a",
                    rev_a_sha,
                    "--rev-b",
                    "1234567",
                    "--full-report",
                    str(valid),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_rev_b.returncode, 0)
            self.assertIn("revision mismatch for rev_B", proc_rev_b.stderr)

            # Variant 1 (R1-30 / R6): Default CLI invocation (`--mode all` with NO --rev-a / --rev-b)
            # MUST resolve default rev_a (`5076129`) and rev_b (`HEAD`) via `git rev-parse` to exact
            # 40-char SHAs and REJECT a report for an unrelated rev_B OR spoofed rev_A prefix!
            proc_default_unrelated_b = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--full-report",
                    str(valid),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_default_unrelated_b.returncode, 0)
            self.assertIn("revision mismatch for rev_B", proc_default_unrelated_b.stderr)

            spoofed_a = mk_valid_report()
            spoofed_a["meta"]["rev_A"] = "507612901234567890abcdef1234567890abcdef"  # type: ignore[index]
            spoofed_a_path = root / "spoofed_a.json"
            spoofed_a_path.write_text(json.dumps(spoofed_a), encoding="utf-8")
            proc_default_spoofed_a = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--full-report",
                    str(spoofed_a_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_default_spoofed_a.returncode, 0)
            self.assertIn("revision mismatch for rev_A", proc_default_spoofed_a.stderr)

            # Also verify default `--rev-b` (`HEAD`) resolution against an isolated temp git repo
            tmp_repo = root / "tmp_git_repo"
            tmp_a, tmp_b = init_temp_git_repo(tmp_repo)
            wrong_head_rep = mk_valid_report()
            wrong_head_rep["meta"]["rev_A"] = tmp_a  # type: ignore[index]
            wrong_head_rep["meta"]["rev_B"] = tmp_a  # stale: HEAD is tmp_b, not tmp_a!  # type: ignore[index]
            wrong_head_path = root / "wrong_head.json"
            wrong_head_path.write_text(json.dumps(wrong_head_rep), encoding="utf-8")
            proc_tmp_default_b = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--repo",
                    str(tmp_repo),
                    "--rev-a",
                    tmp_a,
                    "--full-report",
                    str(wrong_head_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_tmp_default_b.returncode, 0)
            self.assertIn("revision mismatch for rev_B", proc_tmp_default_b.stderr)
            self.assertIn(tmp_b, proc_tmp_default_b.stderr)

            # Variant 2 (R1-30 / R6): Mismatched cert counts/hashes or binary hashes claiming exact_match=True MUST be REJECTED!
            bad_cert_cnt = mk_valid_report()
            bad_cert_cnt["suite4_user_binary_and_runtime"]["cert_parity"]["count_B"] = 12  # type: ignore[index]
            p_cert_cnt = root / "bad_cert_cnt.json"
            p_cert_cnt.write_text(json.dumps(bad_cert_cnt), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cert_parity count mismatch"):
                ab.verify_full_report(p_cert_cnt)

            bad_cert_hash = mk_valid_report()
            bad_cert_hash["suite4_user_binary_and_runtime"]["cert_parity"]["normalized_sha256"]["B"] = sha_c  # type: ignore[index]
            p_cert_hash = root / "bad_cert_hash.json"
            p_cert_hash.write_text(json.dumps(bad_cert_hash), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mismatched normalized_sha256"):
                ab.verify_full_report(p_cert_hash)

            bad_cert_raw = mk_valid_report()
            bad_cert_raw["suite4_user_binary_and_runtime"]["cert_parity"]["raw_sha256"]["B"] = sha_c  # type: ignore[index]
            p_cert_raw = root / "bad_cert_raw.json"
            p_cert_raw.write_text(json.dumps(bad_cert_raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "raw_bytes_exact_match disagrees"):
                ab.verify_full_report(p_cert_raw)

            bad_bin_hash = mk_valid_report()
            bad_bin_hash["suite4_user_binary_and_runtime"]["aq_pilot_binary_parity"]["bin_sha256"]["B"] = sha_c  # type: ignore[index]
            p_bin_hash = root / "bad_bin_hash.json"
            p_bin_hash.write_text(json.dumps(bad_bin_hash), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "bin_exact_match=True"):
                ab.verify_full_report(p_bin_hash)

            bad_text_hash = mk_valid_report()
            bad_text_hash["suite4_user_binary_and_runtime"]["stage4_bench_binary_parity"]["text_sha256"]["B"] = sha_c  # type: ignore[index]
            p_text_hash = root / "bad_text_hash.json"
            p_text_hash.write_text(json.dumps(bad_text_hash), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "text_exact_match=True"):
                ab.verify_full_report(p_text_hash)

            bad_s0_sha = mk_valid_report()
            bad_s0_sha["suite0_kprove_toolchain"]["kprove_b_sha256"] = sha_c  # type: ignore[index]
            p_s0_sha = root / "bad_s0_sha.json"
            p_s0_sha.write_text(json.dumps(bad_s0_sha), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disagrees with kprove_binary_parity"):
                ab.verify_full_report(p_s0_sha)

            # Variant 3 (R1-30 / R6): Summary statistics disagreeing with raw samples MUST be REJECTED!
            bad_p50 = mk_valid_report()
            bad_p50["suite1_regular_builds_tests"]["cold_check"]["wall_ms"]["A"]["p50"] = 50.25  # type: ignore[index]
            p_p50 = root / "bad_p50.json"
            p_p50.write_text(json.dumps(bad_p50), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent p50"):
                ab.verify_full_report(p_p50)

            bad_p95 = mk_valid_report()
            bad_p95["suite1_regular_builds_tests"]["cold_check"]["wall_ms"]["A"]["p95"] = 51.0  # type: ignore[index]
            p_p95 = root / "bad_p95.json"
            p_p95.write_text(json.dumps(bad_p95), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent p95"):
                ab.verify_full_report(p_p95)

            bad_stdev = mk_valid_report()
            bad_stdev["suite1_regular_builds_tests"]["cold_check"]["wall_ms"]["A"]["stdev"] = 9.99  # type: ignore[index]
            p_stdev = root / "bad_stdev.json"
            p_stdev.write_text(json.dumps(bad_stdev), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent stdev"):
                ab.verify_full_report(p_stdev)

            bad_mean = mk_valid_report()
            bad_mean["suite1_regular_builds_tests"]["cold_check"]["wall_ms"]["A"]["mean"] = 49.0  # type: ignore[index]
            p_mean = root / "bad_mean.json"
            p_mean.write_text(json.dumps(bad_mean), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent mean"):
                ab.verify_full_report(p_mean)

            bad_delta = mk_valid_report()
            bad_delta["suite1_regular_builds_tests"]["cold_check"]["wall_ms"]["delta_pct"] = 25.0  # type: ignore[index]
            p_delta = root / "bad_delta.json"
            p_delta.write_text(json.dumps(bad_delta), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent delta_pct"):
                ab.verify_full_report(p_delta)

            bad_wp50 = mk_valid_report()
            bad_wp50["suite3_parallel_8_worktrees"]["cold_8wt"]["A"]["worker_latencies_per_wave"][0][0] = 100.0  # type: ignore[index]
            bad_wp50["suite3_parallel_8_worktrees"]["cold_8wt"]["A"]["worker_latencies_per_wave"][0][7] = 999.0  # type: ignore[index]
            p_wp50 = root / "bad_wp50.json"
            p_wp50.write_text(json.dumps(bad_wp50), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent .*worker_p95_ms"):
                ab.verify_full_report(p_wp50)

            # Variant 4 (R1-30 / R6): 2-worktree stub AND wrong verified-run count MUST be REJECTED!
            stub_2wt = mk_valid_report()
            stub_2wt["suite3_parallel_8_worktrees"]["n_worktrees"] = 2  # type: ignore[index]
            stub_2wt["suite3_parallel_8_worktrees"]["worker_count"] = 2  # type: ignore[index]
            stub_2wt["suite3_parallel_8_worktrees"]["workers"] = ["wt_0", "wt_1"]  # type: ignore[index]
            p_2wt = root / "stub_2wt.json"
            p_2wt.write_text(json.dumps(stub_2wt), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "n_worktrees must be 8"):
                ab.verify_full_report(p_2wt)

            stub_2workers = mk_valid_report()
            stub_2workers["suite3_parallel_8_worktrees"]["workers"] = ["wt_0", "wt_1"]  # type: ignore[index]
            p_2workers = root / "stub_2workers.json"
            p_2workers.write_text(json.dumps(stub_2workers), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "workers must contain 8"):
                ab.verify_full_report(p_2workers)

            stub_2lats = mk_valid_report()
            stub_2lats["suite3_parallel_8_worktrees"]["warm_8wt"]["B"]["worker_latencies_per_wave"][0] = [580.0, 595.0]  # type: ignore[index]
            p_2lats = root / "stub_2lats.json"
            p_2lats.write_text(json.dumps(stub_2lats), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must have 8 worker samples"):
                ab.verify_full_report(p_2lats)

            bad_total_runs = mk_valid_report()
            bad_total_runs["suite4_user_binary_and_runtime"]["runtime_benchmarks"]["dot-simd"]["total_runs_verified"] = 12  # type: ignore[index]
            p_total_runs = root / "bad_total_runs.json"
            p_total_runs.write_text(json.dumps(bad_total_runs), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "total_runs_verified mismatch"):
                ab.verify_full_report(p_total_runs)

            bad_timed_runs = mk_valid_report()
            bad_timed_runs["suite4_user_binary_and_runtime"]["runtime_benchmarks"]["sum-simd"]["timed_runs_verified"] = {"A": 3, "B": 3}  # type: ignore[index]
            bad_timed_runs["suite4_user_binary_and_runtime"]["runtime_benchmarks"]["sum-simd"]["total_runs_verified"] = 8  # type: ignore[index]
            p_timed_runs = root / "bad_timed_runs.json"
            p_timed_runs.write_text(json.dumps(bad_timed_runs), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disagrees with wall_ms sample counts"):
                ab.verify_full_report(p_timed_runs)

            # Stub boolean masquerading as a numeric timing/metric value MUST be rejected!
            bad_bool = mk_valid_report()
            bad_bool["suite0_kprove_toolchain"]["kprove_cold_build_rss_mib"]["A"]["p50"] = True  # type: ignore[index]
            bad_bool_path = root / "bad_bool.json"
            bad_bool_path.write_text(json.dumps(bad_bool), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-numeric"):
                ab.verify_full_report(bad_bool_path)

            # Non-hex rev_B suffix like "+direct-vir" MUST be rejected!
            bad_rev = mk_valid_report()
            bad_rev["meta"]["rev_B"] = "5076129+direct-vir"  # type: ignore[index]
            bad_rev_path = root / "bad_rev.json"
            bad_rev_path.write_text(json.dumps(bad_rev), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "meta.rev_B must be a valid 40-char hex git SHA"):
                ab.verify_full_report(bad_rev_path)

            # Stub {"ok": True} in ANY substantive suite (suite0..suite4) MUST be rejected!
            for sec_key in ab.REQUIRED_FULL_REPORT_SECTIONS[1:]:
                bad_sec = mk_valid_report()
                bad_sec[sec_key] = {"ok": True}
                bad_sec_path = root / f"bad_{sec_key}.json"
                bad_sec_path.write_text(json.dumps(bad_sec), encoding="utf-8")
                with self.assertRaises(ValueError, msg=f"stub {sec_key} must be rejected"):
                    ab.verify_full_report(bad_sec_path)

    def _build_consistent_full_report(
        self, rev_a_sha: str, rev_b_sha: str
    ) -> dict[str, object]:
        sha_a = "a" * 64
        sha_b = "b" * 64
        sha_c = "c" * 64

        def mk_ab(a_vals: list[float], b_vals: list[float], with_delta: bool = True) -> dict[str, object]:
            out: dict[str, object] = {"A": fg.summarize(a_vals), "B": fg.summarize(b_vals)}
            if with_delta:
                out["delta_pct"] = fg.pct_delta(statistics.median(b_vals), statistics.median(a_vals))
            return out

        def mk_bp(
            sz_a: int,
            txt_a: int,
            *,
            sz_b: int | None = None,
            txt_b: int | None = None,
            bin_sha_a: str = sha_a,
            bin_sha_b: str = sha_a,
            txt_sha_a: str = sha_b,
            txt_sha_b: str = sha_b,
        ) -> dict[str, object]:
            sb = sz_a if sz_b is None else sz_b
            tb = txt_a if txt_b is None else txt_b
            return {
                "bin_bytes": {"A": sz_a, "B": sb, "delta_pct": fg.pct_delta(sb, sz_a)},
                "bin_kib": {
                    "A": round(sz_a / 1024.0, 1),
                    "B": round(sb / 1024.0, 1),
                    "delta_pct": fg.pct_delta(sb, sz_a),
                },
                "bin_sha256": {"A": bin_sha_a, "B": bin_sha_b},
                "bin_exact_match": bin_sha_a == bin_sha_b,
                "text_bytes": {"A": txt_a, "B": tb, "delta_pct": fg.pct_delta(tb, txt_a)},
                "text_kib": {
                    "A": round(txt_a / 1024.0, 1),
                    "B": round(tb / 1024.0, 1),
                    "delta_pct": fg.pct_delta(tb, txt_a),
                },
                "text_sha256": {"A": txt_sha_a, "B": txt_sha_b},
                "text_exact_match": txt_sha_a == txt_sha_b,
            }

        def mk_wave() -> dict[str, object]:
            wave_lats = [
                [570.0, 574.0, 578.0, 580.0, 582.0, 586.0, 590.0, 596.0],
                [580.0, 584.0, 588.0, 590.0, 592.0, 596.0, 600.0, 606.0],
                [590.0, 594.0, 598.0, 600.0, 602.0, 606.0, 610.0, 616.0],
            ]
            wp50_runs = [round(statistics.median(w), 2) for w in wave_lats]
            wp95_runs = [round(fg.percentile(w, 95), 2) for w in wave_lats]
            side_obj = {
                "worker_count": 8,
                "workers": [f"wt_{i}" for i in range(8)],
                "worker_latencies_per_wave": copy.deepcopy(wave_lats),
                "total_wall_ms": fg.summarize([600.0, 610.0, 620.0]),
                "worker_p50_ms": fg.summarize(wp50_runs),
                "worker_p95_ms": fg.summarize(wp95_runs),
                "peak_concurrent_rss_mib": fg.summarize([320.0, 330.0, 340.0]),
                "peak_concurrent_cpu_pct": fg.summarize([95.0, 96.0, 97.0]),
                "solver_runs_median": 8,
                "inflight_waits_median": 0,
            }
            return {"A": copy.deepcopy(side_obj), "B": copy.deepcopy(side_obj), "wall_delta_pct": 0.0}

        kp_bp = mk_bp(
            25000000,
            22000000,
            sz_b=25010000,
            txt_b=22008000,
            bin_sha_a=sha_a,
            bin_sha_b=sha_b,
            txt_sha_a=sha_a,
            txt_sha_b=sha_b,
        )
        aq_bp = mk_bp(591257, 459571)
        sb_bp = mk_bp(186265, 127180)
        return {
            "meta": {
                "rev_A": rev_a_sha,
                "rev_A_input": "5076129",
                "rev_B": rev_b_sha,
                "rev_B_input": "HEAD",
                "rev_B_mode": "immutable_git_archive",
                "dirty": False,
                "dirty_diff_sha256": None,
                "dirty_status_count": 0,
                "diff_A_to_B_sha256": sha_c,
                "kova_version": "kova 0.3.1",
                "kova_bin_sha256": sha_a,
                "kova_proved_bin_sha256": sha_b,
                "z3_version": "Z3 version 5.5.0",
                "z3_bin_sha256": sha_a,
                "cvc5_version": "cvc5 1.5.0",
                "cvc5_bin_sha256": sha_b,
                "input_digests": {
                    "kprove_A_sha256": sha_a,
                    "kprove_B_sha256": sha_b,
                    "aq_pilot_A_sha256": sha_a,
                    "aq_pilot_B_sha256": sha_a,
                    "libs_A_sha256": sha_a,
                    "libs_B_sha256": sha_a,
                },
            },
            "suite0_kprove_toolchain": {
                "kprove_a_sha256": sha_a,
                "kprove_b_sha256": sha_b,
                "kprove_binary_parity": kp_bp,
                "kprove_bin_kib": kp_bp["bin_kib"],
                "kprove_text_kib": kp_bp["text_kib"],
                "kprove_cold_build_ms": mk_ab([7000.0, 7100.0], [6800.0, 6900.0]),
                "kprove_cold_build_rss_mib": mk_ab([1250.0, 1260.0], [1260.0, 1270.0]),
                "kprove_cold_build_footprint_mib": mk_ab([900.0, 910.0], [910.0, 920.0]),
            },
            "suite1_regular_builds_tests": {
                wl: {
                    "wall_ms": mk_ab([50.0, 52.0], [50.0, 51.0]),
                    "rss_mib": mk_ab([60.0, 61.0], [60.0, 61.0]),
                }
                for wl in ab.REQUIRED_SUITE1_WORKLOADS
            },
            "suite2_incremental_verify": {
                sc: {
                    "prove_ms": mk_ab([35.0, 36.0], [34.0, 35.0]),
                    "e2e_edit_build_test_prove_ms": mk_ab([450.0, 460.0], [440.0, 450.0]),
                    "rss_mib": mk_ab([35.0, 36.0], [35.0, 36.0], with_delta=False),
                    "vcs_total_median": {"A": 136, "B": 136},
                    "vcs_recomputed_median": {"A": 14, "B": 14},
                    "vc_cache_hit_rate_pct_median": {"A": 89.7, "B": 89.7},
                    "solver_runs_median": {"A": 1, "B": 1},
                }
                for sc in ab.REQUIRED_SUITE2_SCENARIOS
            },
            "suite3_parallel_8_worktrees": {
                "n_worktrees": 8,
                "worker_count": 8,
                "workers": [f"wt_{i}" for i in range(8)],
                "cold_8wt": mk_wave(),
                "warm_8wt": mk_wave(),
                "divergent_8wt": mk_wave(),
                "disk": {
                    "A": {
                        "worktrees_total_kib": 74000,
                        "local_release_outputs_kib": 4600,
                        "shared_kova_cache_kib": 2200,
                        "shared_kprove_cache_kib": 4400,
                        "grand_total_mib": round((74000 + 2200 + 4400) / 1024.0, 2),
                    },
                    "B": {
                        "worktrees_total_kib": 74000,
                        "local_release_outputs_kib": 4600,
                        "shared_kova_cache_kib": 2200,
                        "shared_kprove_cache_kib": 4400,
                        "grand_total_mib": round((74000 + 2200 + 4400) / 1024.0, 2),
                    },
                    "total_delta_pct": 0.0,
                    "kprove_cache_delta_pct": 0.0,
                },
                "stale_rejection_pass": {"A": True, "B": True},
            },
            "suite4_user_binary_and_runtime": {
                "aq_pilot_bin_kib": aq_bp["bin_kib"],
                "aq_pilot_text_kib": aq_bp["text_kib"],
                "aq_pilot_binary_parity": aq_bp,
                "stage4_bench_bin_kib": sb_bp["bin_kib"],
                "stage4_bench_text_kib": sb_bp["text_kib"],
                "stage4_bench_binary_parity": sb_bp,
                "cert_parity": {
                    "count_A": 13,
                    "count_B": 13,
                    "raw_sha256": {"A": sha_a, "B": sha_a},
                    "raw_bytes_exact_match": True,
                    "normalized_sha256": {"A": sha_b, "B": sha_b},
                    "semantic_exact_match": True,
                    "exact_match": True,
                },
                "cold_startup_stage4_bench": {
                    "wall_ms": mk_ab([5.5, 5.6], [5.4, 5.5]),
                    "rss_mib": mk_ab([1.56, 1.56], [1.56, 1.56], with_delta=False),
                },
                "aq_pilot_full_workload": {
                    "wall_ms": mk_ab([380.0, 382.0], [375.0, 378.0]),
                    "rss_mib": mk_ab([4.08, 4.09], [4.08, 4.09], with_delta=False),
                },
                "runtime_benchmarks": {
                    mode: {
                        "reference_stdout_sha256": sha_c,
                        "all_runs_digest_match": True,
                        "mismatch_count": 0,
                        "warmup_runs_verified": {"A": 1, "B": 1},
                        "timed_runs_verified": {"A": 7, "B": 7},
                        "total_runs_verified": 16,
                        "wall_ms": mk_ab(
                            [13.0, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6],
                            [12.9, 13.0, 13.1, 13.2, 13.3, 13.4, 13.5],
                        ),
                        "rss_mib": mk_ab([9.22] * 7, [9.22] * 7, with_delta=False),
                    }
                    for mode in ab.REQUIRED_RUNTIME_MODES
                },
            },
        }

    def test_r6_default_cli_revision_provenance_rejects_unrelated_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            rev_a, rev_b = init_temp_git_repo(repo)
            unrelated = "9" * 40
            if unrelated in (rev_a, rev_b):
                unrelated = "8" * 40

            rep = self._build_consistent_full_report(rev_a, unrelated)
            rep_path = root / "unrelated_head.json"
            rep_path.write_text(json.dumps(rep), encoding="utf-8")

            # Omitting --rev-b MUST resolve default HEAD via git rev-parse and reject unrelated rev_B!
            proc = subprocess.run(
                [
                    sys.executable,
                    str(BENCH_DIR / "stage6_vir_ab.py"),
                    "--mode",
                    "all",
                    "--repo",
                    str(repo),
                    "--rev-a",
                    rev_a,
                    "--full-report",
                    str(rep_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("revision mismatch for rev_B", proc.stderr)
            self.assertIn(rev_b, proc.stderr)

            # Matching actual full SHAs passes verify_full_report cleanly.
            good_rep = self._build_consistent_full_report(rev_a, rev_b)
            good_path = root / "matching.json"
            good_path.write_text(json.dumps(good_rep), encoding="utf-8")
            info = ab.verify_full_report(good_path, expected_rev_a=rev_a, expected_rev_b="HEAD", repo=repo)
            self.assertEqual(info["meta"]["rev_B"], rev_b)

    def test_r6_rejects_forged_cert_and_binary_parity_booleans(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rev_a = "1" * 40
            rev_b = "2" * 40

            # 1. cert_parity count mismatch with exact_match=True
            r1 = self._build_consistent_full_report(rev_a, rev_b)
            r1["suite4_user_binary_and_runtime"]["cert_parity"]["count_B"] = 9  # type: ignore[index]
            p1 = root / "r1.json"
            p1.write_text(json.dumps(r1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cert_parity count mismatch"):
                ab.verify_full_report(p1)

            # 2. cert_parity normalized_sha256 mismatch with exact_match=True
            r2 = self._build_consistent_full_report(rev_a, rev_b)
            r2["suite4_user_binary_and_runtime"]["cert_parity"]["normalized_sha256"]["B"] = "f" * 64  # type: ignore[index]
            p2 = root / "r2.json"
            p2.write_text(json.dumps(r2), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mismatched normalized_sha256"):
                ab.verify_full_report(p2)

            # 3. Mach-O bin_exact_match=True with different bin_sha256
            r3 = self._build_consistent_full_report(rev_a, rev_b)
            r3["suite4_user_binary_and_runtime"]["aq_pilot_binary_parity"]["bin_sha256"]["B"] = "d" * 64  # type: ignore[index]
            p3 = root / "r3.json"
            p3.write_text(json.dumps(r3), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "bin_exact_match=True"):
                ab.verify_full_report(p3)

            # 4. Mach-O __text text_exact_match=True with different text_sha256
            r4 = self._build_consistent_full_report(rev_a, rev_b)
            r4["suite4_user_binary_and_runtime"]["stage4_bench_binary_parity"]["text_sha256"]["B"] = "e" * 64  # type: ignore[index]
            p4 = root / "r4.json"
            p4.write_text(json.dumps(r4), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "text_exact_match=True"):
                ab.verify_full_report(p4)

    def test_r6_recomputes_summary_statistics_from_raw_samples(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rev_a = "1" * 40
            rev_b = "2" * 40

            # 1. Tampered median/p50 vs raw runs
            r1 = self._build_consistent_full_report(rev_a, rev_b)
            r1["suite2_incremental_verify"]["leaf_edit_send_guard"]["prove_ms"]["B"]["p50"] = 34.1  # type: ignore[index]
            p1 = root / "bad_med.json"
            p1.write_text(json.dumps(r1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent p50"):
                ab.verify_full_report(p1)

            # 2. Tampered p95 vs raw runs
            r2 = self._build_consistent_full_report(rev_a, rev_b)
            r2["suite4_user_binary_and_runtime"]["runtime_benchmarks"]["dot-simd"]["wall_ms"]["A"]["p95"] = 13.0  # type: ignore[index]
            p2 = root / "bad_p95.json"
            p2.write_text(json.dumps(r2), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent p95"):
                ab.verify_full_report(p2)

            # 3. Tampered delta_pct vs recomputed A/B medians
            r3 = self._build_consistent_full_report(rev_a, rev_b)
            r3["suite0_kprove_toolchain"]["kprove_cold_build_ms"]["delta_pct"] = -15.0  # type: ignore[index]
            p3 = root / "bad_delta.json"
            p3.write_text(json.dumps(r3), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent delta_pct"):
                ab.verify_full_report(p3)

            # 4. Tampered suite3 wall_delta_pct vs wave total_wall_ms
            r4 = self._build_consistent_full_report(rev_a, rev_b)
            r4["suite3_parallel_8_worktrees"]["divergent_8wt"]["wall_delta_pct"] = -9.5  # type: ignore[index]
            p4 = root / "bad_wave_delta.json"
            p4.write_text(json.dumps(r4), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent delta_pct"):
                ab.verify_full_report(p4)

    def test_r6_rejects_2_worktree_stub_and_mismatched_verified_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rev_a = "1" * 40
            rev_b = "2" * 40

            # 1. 2-worktree stub in suite3_parallel_8_worktrees
            r1 = self._build_consistent_full_report(rev_a, rev_b)
            r1["suite3_parallel_8_worktrees"]["n_worktrees"] = 2  # type: ignore[index]
            r1["suite3_parallel_8_worktrees"]["worker_count"] = 2  # type: ignore[index]
            r1["suite3_parallel_8_worktrees"]["workers"] = ["wt_0", "wt_1"]  # type: ignore[index]
            p1 = root / "wt2.json"
            p1.write_text(json.dumps(r1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "n_worktrees must be 8"):
                ab.verify_full_report(p1)

            # 2. Wave side claiming worker_count=2 with 2 workers
            r2 = self._build_consistent_full_report(rev_a, rev_b)
            r2["suite3_parallel_8_worktrees"]["cold_8wt"]["A"]["worker_count"] = 2  # type: ignore[index]
            r2["suite3_parallel_8_worktrees"]["cold_8wt"]["A"]["workers"] = ["wt_0", "wt_1"]  # type: ignore[index]
            p2 = root / "wt2_wave.json"
            p2.write_text(json.dumps(r2), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "worker_count must be 8"):
                ab.verify_full_report(p2)

            # 3. Runtime benchmark verified_runs / total_runs_verified != warmup + timed
            r3 = self._build_consistent_full_report(rev_a, rev_b)
            r3["suite4_user_binary_and_runtime"]["runtime_benchmarks"]["tightloop"]["verified_runs"] = 10  # type: ignore[index]
            p3 = root / "bad_vr.json"
            p3.write_text(json.dumps(r3), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "verified_runs mismatch"):
                ab.verify_full_report(p3)

            r4 = self._build_consistent_full_report(rev_a, rev_b)
            r4["suite4_user_binary_and_runtime"]["runtime_benchmarks"]["tightloop"]["total_runs_verified"] = 14  # type: ignore[index]
            p4 = root / "bad_total.json"
            p4.write_text(json.dumps(r4), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "total_runs_verified mismatch"):
                ab.verify_full_report(p4)


if __name__ == "__main__":
    unittest.main()
