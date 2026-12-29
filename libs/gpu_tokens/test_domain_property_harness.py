#!/usr/bin/env python3
"""Focused tests for the property harness itself, not the live GPU."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_domain_property as prop


class DomainPropertyHarnessTests(unittest.TestCase):
    def test_oracle_links_cover_exact_free_chain_after_every_step(self) -> None:
        for seed in prop.DEFAULT_SEEDS:
            trace, _ = prop.generate_slot_trace(seed, prop.DEFAULT_STEPS_PER_DOMAIN)
            for step in trace:
                packed = step["exp_next_packed"]
                links = []
                for _ in range(prop.SLOT_CAP):
                    packed, digit = divmod(packed, prop.SLOT_CAP + 1)
                    links.append(prop.SLOT_NONE if digit == prop.SLOT_CAP else digit)
                self.assertEqual(packed, 0)
                self.assertEqual(prop.pack_slot_links(links), step["exp_next_packed"])

                # Check the model's full chain independently of the link
                # packing, including terminal, membership, and uniqueness.
                cursor = step["exp_free_head"]
                seen = set()
                while cursor != prop.SLOT_NONE:
                    self.assertTrue(0 <= cursor < prop.SLOT_CAP)
                    self.assertNotIn(cursor, seen)
                    seen.add(cursor)
                    cursor = links[cursor]
                free = {i for i in range(prop.SLOT_CAP) if not step["exp_occ_mask"] & (1 << i)}
                self.assertEqual(seen, free)
                self.assertEqual(len(seen) + step["exp_live"], prop.SLOT_CAP)

    def test_default_traces_cover_both_mixed_namespace_directions(self) -> None:
        self.assertEqual((prop.NUM_EXPLICIT_ALLOCATORS, prop.NUM_AUTO_ALLOCATORS,
                          prop.NUM_RINGS, prop.NUM_TABLES), (2, 4, 12, 12))
        def explicit(idx: int) -> bool:
            return idx // 2 < 2

        directions: dict[str, set[bool]] = {k: set() for k in (
            "cross_abort_explicit_vs_auto", "complete_rejected_explicit_vs_auto",
            "lookup_rejected_explicit_vs_auto", "free_rejected_explicit_vs_auto",
        )}
        for seed in prop.DEFAULT_SEEDS:
            gpu_trace, gpu_stats = prop.generate_gpu_trace(seed, prop.DEFAULT_STEPS_PER_DOMAIN)
            slot_trace, slot_stats = prop.generate_slot_trace(seed, prop.DEFAULT_STEPS_PER_DOMAIN)
            counts = {key: 0 for key in directions}
            receipt_rings: list[int] = []
            for step in gpu_trace:
                op, ring, aux, result = (step[k] for k in ("op", "r", "aux", "exp_res"))
                if op in (prop.GPU_OP_ACQUIRE_PASS_COMMIT, prop.GPU_OP_CROSS_ABORT_RECOVER_COMMIT) and result == prop.GPU_RES_OK:
                    self.assertEqual(step["exp_rec_idx"], len(receipt_rings))
                    receipt_rings.append(ring)
                if op in (prop.GPU_OP_CROSS_ABORT_RECOVER_ABORT, prop.GPU_OP_CROSS_ABORT_RECOVER_COMMIT) and result == prop.GPU_RES_OK:
                    source, target, key = ring, aux, "cross_abort_explicit_vs_auto"
                elif op == prop.GPU_OP_COMPLETE_RECEIPT and result == prop.GPU_RES_INVALID_TOKEN:
                    source, target, key = receipt_rings[aux], ring, "complete_rejected_explicit_vs_auto"
                else:
                    continue
                if explicit(source) != explicit(target):
                    counts[key] += 1
                    if source % 2 == target % 2:
                        directions[key].add(explicit(source))
            handle_tables: list[int] = []
            for step in slot_trace:
                op, table, aux, ok = (step[k] for k in ("op", "t", "aux", "exp_ok"))
                if op == prop.SLOT_OP_ALLOC and ok:
                    handle_tables.append(table)
                if op in (prop.SLOT_OP_LOOKUP_META, prop.SLOT_OP_FREE) and not ok:
                    source = handle_tables[aux]
                    key = "lookup_rejected_explicit_vs_auto" if op == prop.SLOT_OP_LOOKUP_META else "free_rejected_explicit_vs_auto"
                    if explicit(source) != explicit(table):
                        counts[key] += 1
                        if source % 2 == table % 2:
                            directions[key].add(explicit(source))
            for key, count in counts.items():
                self.assertEqual(count, (gpu_stats | slot_stats)[key], (seed, key))
        # Every operation class has matching local ring/owner IDs across both
        # explicit->automatic and automatic->explicit domain directions.
        self.assertEqual(directions, {key: {False, True} for key in directions})

    def test_summary_distinguishes_cached_and_invalid_counts(self) -> None:
        self.assertEqual(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed\n'), (4, 4, 0, 0))
        self.assertEqual(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed, 3 cached\n'), (4, 4, 0, 3))
        self.assertIsNone(prop.parse_kova_test_counts('4 tests: 2 passed, 1 failed\n'))
        self.assertIsNone(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed, 5 cached\n'))
        self.assertIsNone(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed\n4 tests: 4 passed, 0 failed\n'))

    @staticmethod
    def _fake_kova(root: Path) -> Path:
        """Benign local process fixture, intentionally not a Kova compiler."""
        late = root / "late"
        started = root / "started"
        release = root / "release"
        kova = root / "fake_kova"
        child = (
            f"from pathlib import Path; import time; Path({str(started)!r}).touch(); "
            f"time.sleep(2); Path({str(late)!r}).touch()"
        )
        kova.write_text(
            f"#!{sys.executable}\n"
            "import subprocess, sys, time\n"
            "from pathlib import Path\n"
            "if '--version' in sys.argv:\n"
            "    print('fixture')\n"
            "elif '--sanitize' in sys.argv:\n"
            f"    child = subprocess.Popen([sys.executable, '-c', {child!r}])\n"
            "    print('1 test: 1 passed, 0 failed', flush=True)\n"
            "    child.wait()\n"
            "elif '--release' in sys.argv:\n"
            f"    Path({str(release)!r}).touch()\n"
            "    print('1 test: 1 passed, 0 failed')\n",
            encoding="utf-8",
        )
        kova.chmod(0o700)
        return kova

    @staticmethod
    def _run_fixture(root: Path, kova: Path) -> tuple[int, dict]:
        captured = io.StringIO()
        receipt = root / "receipt.json"
        with contextlib.redirect_stdout(captured):
            rc = prop.main(["--seeds", "101", "--steps", "20", "--no-cache", "--mode-timeout", "1",
                            "--kova", str(kova), "--json", "--evidence-out", str(receipt)])
        doc = json.loads(captured.getvalue())
        assert doc == json.loads(receipt.read_text())
        return rc, doc

    def test_mode_timeout_is_structured_continues_release_and_stops_owned_children(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kova = self._fake_kova(root)
            rc, receipt = self._run_fixture(root, kova)
            self.assertNotEqual(rc, 0)
            self.assertTrue((root / "started").exists())
            self.assertTrue((root / "release").exists())
            sanitize, release = receipt["checks"]
            self.assertEqual(sanitize["execution_status"], "timed_out")
            self.assertEqual(sanitize["tests_unreported"], 1)
            self.assertEqual(sanitize["tests_passed"], 0)  # partial pass line is not evidence
            self.assertEqual(sanitize["unvalidated_cases"], 40)
            self.assertEqual(sanitize["actual_cases"], 0)
            self.assertEqual(release["actual_cases"], 40)
            self.assertEqual(receipt["errors"][0]["code"], "PROPERTY_TEST_TIMEOUT")
            self.assertEqual(receipt["summary"]["validated_oracle_steps"], 40)
            self.assertEqual(receipt["summary"]["unvalidated_oracle_steps"], 40)
            self.assertIsNone(receipt["summary"]["domain_id_collisions"])
            self.assertEqual(receipt["summary"]["operation_breakdown_scope"], "planned_trace_per_mode")
            time.sleep(1.2)
            self.assertFalse((root / "late").exists())

    def test_outer_term_cleans_nested_owned_group_without_launching_release(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kova = self._fake_kova(root)
            proc = subprocess.Popen(
                [sys.executable, prop.__file__, "--seeds", "101", "--steps", "20", "--mode-timeout", "10",
                 "--kova", str(kova), "--json"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
            try:
                deadline = time.monotonic() + 5
                while not (root / "started").exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue((root / "started").exists())
                proc.terminate()  # models the gate's TERM delivered to this child
                _, stderr = proc.communicate(timeout=3)
                self.assertEqual(proc.returncode, 143, stderr)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    proc.communicate(timeout=3)
            time.sleep(2.1)
            self.assertFalse((root / "late").exists())
            self.assertFalse((root / "release").exists())

    def test_spawn_error_is_structured_and_continues_release(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kova = self._fake_kova(root)
            real_popen = subprocess.Popen

            def fail_sanitize(cmd, *args, **kwargs):
                if "--sanitize" in cmd:
                    raise OSError("fixture spawn failure")
                return real_popen(cmd, *args, **kwargs)

            with mock.patch.object(prop.subprocess, "Popen", side_effect=fail_sanitize):
                rc, receipt = self._run_fixture(root, kova)
            self.assertNotEqual(rc, 0)
            self.assertFalse((root / "started").exists())
            self.assertTrue((root / "release").exists())
            sanitize, release = receipt["checks"]
            self.assertEqual(sanitize["execution_status"], "not_started")
            self.assertEqual(sanitize["tests_unreported"], 1)
            self.assertEqual(sanitize["unvalidated_cases"], 40)
            self.assertEqual(sanitize["actual_cases"], 0)
            self.assertEqual(release["actual_cases"], 40)
            self.assertEqual(receipt["errors"][0]["code"], "PROPERTY_TEST_EXECUTION_ERROR")

    @staticmethod
    def _run_native() -> tuple[int, dict]:
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            rc = prop.main(["--seeds", "101", "--steps", "20", "--no-cache", "--json"])
        return rc, json.loads(captured.getvalue())

    def test_native_final_step_checks_each_link_and_counts_observed_runs(self) -> None:
        rc, receipt = self._run_native()
        self.assertEqual(rc, 0, receipt.get("errors"))
        self.assertEqual(receipt["cache_policy"], "no_cache")
        self.assertEqual(receipt["summary"]["planned_total_oracle_steps"], 80)
        self.assertEqual(receipt["summary"]["validated_oracle_steps"], 80)
        self.assertEqual(receipt["summary"]["total_oracle_checked_steps"], 80)
        self.assertEqual(receipt["summary"]["domain_id_collisions"], 0)
        self.assertEqual(receipt["summary"]["explicit_allocators_per_seed"], 2)
        self.assertEqual(receipt["summary"]["auto_allocators_per_seed"], 4)
        self.assertEqual(receipt["scope"]["allocation"], "mixed_explicit_automatic")
        self.assertEqual(receipt["scope"]["domain_id_uniqueness"], "per_library_sampled_allocators")
        for check in receipt["checks"]:
            self.assertIn("--no-cache", check["cmd"])
            self.assertEqual(check["tests_cached"], 0)

        generate = prop.generate_slot_trace

        def incorrect_last_link(seed: int, steps: int):
            trace, stats = generate(seed, steps)
            # Change only the final expected link digit to another valid
            # link. All earlier operations and expectations stay identical.
            packed = trace[-1]["exp_next_packed"]
            digit = packed % (prop.SLOT_CAP + 1)
            trace[-1]["exp_next_packed"] = packed - digit + ((digit + 1) % (prop.SLOT_CAP + 1))
            return trace, stats

        with mock.patch.object(prop, "generate_slot_trace", side_effect=incorrect_last_link):
            rc, receipt = self._run_native()
        self.assertNotEqual(rc, 0)
        self.assertEqual(len(receipt["checks"]), 2)
        for check in receipt["checks"]:
            self.assertEqual(check["tests_failed"], 1, check)
            self.assertEqual(check["actual_cases"], 0)
            self.assertEqual(check["fresh_cases"], 0)
        self.assertEqual(receipt["summary"]["planned_total_oracle_steps"], 80)
        self.assertEqual(receipt["summary"]["validated_oracle_steps"], 0)
        self.assertEqual(receipt["summary"]["total_oracle_checked_steps"], 0)
        self.assertEqual(receipt["summary"]["cached_oracle_steps"], 0)
        self.assertIsNone(receipt["summary"]["domain_id_collisions"])


if __name__ == "__main__":
    unittest.main()
