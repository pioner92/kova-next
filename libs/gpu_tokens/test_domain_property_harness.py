#!/usr/bin/env python3
"""Focused tests for the property harness itself, not the live GPU."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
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

    def test_summary_distinguishes_cached_and_invalid_counts(self) -> None:
        self.assertEqual(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed\n'), (4, 4, 0, 0))
        self.assertEqual(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed, 3 cached\n'), (4, 4, 0, 3))
        self.assertIsNone(prop.parse_kova_test_counts('4 tests: 2 passed, 1 failed\n'))
        self.assertIsNone(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed, 5 cached\n'))
        self.assertIsNone(prop.parse_kova_test_counts('4 tests: 4 passed, 0 failed\n4 tests: 4 passed, 0 failed\n'))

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


if __name__ == "__main__":
    unittest.main()
