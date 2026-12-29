#!/usr/bin/env python3
"""Unit and CLI smoke tests for R1-15, R1-16, R1-30, and R2-10 in Stage 6 VIR bench scripts."""

from __future__ import annotations

import json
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
            rev_a_sha = "507612901234567890abcdef1234567890abcdef"
            rev_b_sha = "fedcba0987654321fedcba0987654321fedcba09"

            def mk_summary(vals: list[float]) -> dict[str, object]:
                return fg.summarize(vals)

            def mk_ab_summary(a_vals: list[float], b_vals: list[float], with_delta: bool = True) -> dict[str, object]:
                out: dict[str, object] = {"A": mk_summary(a_vals), "B": mk_summary(b_vals)}
                if with_delta:
                    out["delta_pct"] = fg.pct_delta(b_vals[0], a_vals[0])
                return out

            def mk_bin_parity(sz: int, txt: int) -> dict[str, object]:
                return {
                    "bin_bytes": {"A": sz, "B": sz, "delta_pct": 0.0},
                    "bin_kib": {"A": round(sz / 1024.0, 1), "B": round(sz / 1024.0, 1), "delta_pct": 0.0},
                    "bin_sha256": {"A": sha_a, "B": sha_a},
                    "bin_exact_match": True,
                    "text_bytes": {"A": txt, "B": txt, "delta_pct": 0.0},
                    "text_kib": {"A": round(txt / 1024.0, 1), "B": round(txt / 1024.0, 1), "delta_pct": 0.0},
                    "text_sha256": {"A": sha_b, "B": sha_b},
                    "text_exact_match": True,
                }

            def mk_wave() -> dict[str, object]:
                side_obj = {
                    "total_wall_ms": mk_summary([600.0, 610.0, 620.0]),
                    "worker_p50_ms": mk_summary([580.0, 590.0, 600.0]),
                    "worker_p95_ms": mk_summary([595.0, 605.0, 615.0]),
                    "peak_concurrent_rss_mib": mk_summary([320.0, 330.0, 340.0]),
                    "peak_concurrent_cpu_pct": mk_summary([95.0, 96.0, 97.0]),
                    "solver_runs_median": 8,
                    "inflight_waits_median": 0,
                }
                return {"A": side_obj, "B": side_obj, "wall_delta_pct": 0.0}

            def mk_valid_report() -> dict[str, object]:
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
                        "kprove_binary_parity": mk_bin_parity(25000000, 22000000),
                        "kprove_bin_kib": {"A": 24414.1, "B": 24414.1, "delta_pct": 0.0},
                        "kprove_text_kib": {"A": 21484.4, "B": 21484.4, "delta_pct": 0.0},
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
                        "cold_8wt": mk_wave(),
                        "warm_8wt": mk_wave(),
                        "divergent_8wt": mk_wave(),
                        "disk": {
                            "A": {
                                "worktrees_total_kib": 74000,
                                "local_release_outputs_kib": 4600,
                                "shared_kova_cache_kib": 2200,
                                "shared_kprove_cache_kib": 4400,
                                "grand_total_mib": 78.7,
                            },
                            "B": {
                                "worktrees_total_kib": 74000,
                                "local_release_outputs_kib": 4600,
                                "shared_kova_cache_kib": 2200,
                                "shared_kprove_cache_kib": 4400,
                                "grand_total_mib": 78.7,
                            },
                            "total_delta_pct": 0.0,
                            "kprove_cache_delta_pct": 0.0,
                        },
                        "stale_rejection_pass": {"A": True, "B": True},
                    },
                    "suite4_user_binary_and_runtime": {
                        "aq_pilot_bin_kib": {"A": 577.4, "B": 577.4, "delta_pct": 0.0},
                        "aq_pilot_text_kib": {"A": 448.8, "B": 448.8, "delta_pct": 0.0},
                        "aq_pilot_binary_parity": mk_bin_parity(591257, 459571),
                        "stage4_bench_bin_kib": {"A": 181.9, "B": 181.9, "delta_pct": 0.0},
                        "stage4_bench_text_kib": {"A": 124.2, "B": 124.2, "delta_pct": 0.0},
                        "stage4_bench_binary_parity": mk_bin_parity(186265, 127180),
                        "cert_parity": {
                            "count_A": 13,
                            "count_B": 13,
                            "raw_sha256": {"A": sha_a, "B": sha_a},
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
                                "total_runs_verified": 16,
                                "wall_ms": mk_ab_summary([13.0, 13.2], [12.9, 13.1]),
                                "rss_mib": mk_ab_summary([9.22, 9.22], [9.22, 9.22], with_delta=False),
                            }
                            for mode in ab.REQUIRED_RUNTIME_MODES
                        },
                    },
                }

            # Real structured report passes verify_full_report (including matching rev_a & rev_b)
            valid = root / "valid.json"
            valid_data = mk_valid_report()
            valid.write_text(json.dumps(valid_data), encoding="utf-8")
            info = ab.verify_full_report(valid, expected_rev_a="5076129", expected_rev_b=rev_b_sha)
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
            with self.assertRaisesRegex(ValueError, "meta.rev_B must be a valid hex git SHA"):
                ab.verify_full_report(bad_rev_path)

            # Stub {"ok": True} in ANY substantive suite (suite0..suite4) MUST be rejected!
            for sec_key in ab.REQUIRED_FULL_REPORT_SECTIONS[1:]:
                bad_sec = mk_valid_report()
                bad_sec[sec_key] = {"ok": True}
                bad_sec_path = root / f"bad_{sec_key}.json"
                bad_sec_path.write_text(json.dumps(bad_sec), encoding="utf-8")
                with self.assertRaises(ValueError, msg=f"stub {sec_key} must be rejected"):
                    ab.verify_full_report(bad_sec_path)


if __name__ == "__main__":
    unittest.main()
