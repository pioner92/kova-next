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

            # Real Mach-O binary check against frozen kprove snapshot if present
            real_kprove = Path("/tmp/aq_r1r2_bin/kprove")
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

            # With --allow-dirty -> explicitly records dirty=True and exact 64-char dirty_diff_sha256
            snap_dirty = fg.prepare_ab_snapshots(repo, root / "ab_dirty", rev_a, rev_b, allow_dirty=True)
            self.assertTrue(snap_dirty["dirty"])
            self.assertEqual(snap_dirty["rev_b_mode"], "dirty_worktree_snapshot")
            self.assertIsNotNone(snap_dirty["dirty_diff_sha256"])
            self.assertEqual(len(snap_dirty["dirty_diff_sha256"]), 64)
            self.assertEqual((snap_dirty["repo_b"] / "a.txt").read_text(), "rev-B-dirty\n")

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

            # Valid complete report passes verify_full_report
            valid = root / "valid.json"
            valid_data = {k: {"ok": True} for k in ab.REQUIRED_FULL_REPORT_SECTIONS}
            valid.write_text(json.dumps(valid_data), encoding="utf-8")
            info = ab.verify_full_report(valid)
            self.assertEqual(len(info["sha256"]), 64)
            self.assertEqual(len(info["sections"]), len(ab.REQUIRED_FULL_REPORT_SECTIONS))


if __name__ == "__main__":
    unittest.main()
