#!/usr/bin/env python3
"""Cheap independent tests of numeric assurance's inventory and receipt semantics."""

import concurrent.futures
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import assurance_numeric_oracle as oracle


class NumericAssuranceTests(unittest.TestCase):
    def test_native_panic_inventory_and_exact_remainder(self):
        harness, specs, assertions = oracle.build_native_kova_harness(20261229)
        panic_names = {s["id"]: s["expected_panic"] for s in specs if "expected_panic" in s}
        self.assertEqual(len(specs), 18)
        self.assertEqual(len(panic_names), 12)
        self.assertEqual(assertions, 985)
        for name, message in panic_names.items():
            self.assertIn(f'test "oracle_{name.removeprefix("native:")}" panics "{message}" {{', harness)
        self.assertNotIn("native:trap_i64_rem_min_neg1", panic_names)
        i64 = oracle.INT_SPECS["i64"]
        self.assertEqual(oracle.checked_int_op(i64, "%", i64.min_val, -1), (True, 0, "ok"))
        self.assertEqual(oracle.checked_int_op(i64, "/", i64.min_val, -1), (False, None, "div-overflow"))

    def test_relevant_smt_obligation_classes_are_fixed(self):
        _, specs = oracle.build_smt_property_suite()
        integer = {s.fn_name: s for s in specs if s.defect_tag == "INT-BOUND"}
        expected = {
            "int_bad_i8_add_overflow": "overflow", "int_bad_u8_sub_underflow": "overflow",
            "int_bad_i32_neg_min": "overflow", "int_bad_i64_add_overflow": "overflow",
            "int_bad_i64_div_min_neg1": "div-overflow", "int_bad_u64_mul_overflow": "overflow",
            "int_bad_i16_div_zero": "div-zero", "int_bad_u64_div_zero": "div-zero",
            "int_bad_u64_rem_zero": "div-zero",
        }
        self.assertEqual(len(specs), 57)
        self.assertEqual({name: case.expected_vc_kind for name, case in integer.items() if case.expected_status == "refuted"}, expected)
        self.assertEqual(integer["int_ok_i64_rem_min_neg1"].expected_status, "proved")

    def test_relative_tool_selection_and_solver_paths(self):
        # Only resolve real existing executable identities; no helper is run.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            actual = Path(sys.executable).resolve()
            for name in ("compiler", "verifier", "z3", "cvc5"):
                (root / name).symlink_to(actual)
            with patch.dict(os.environ, {"PATH": td, "Z3_BIN": str(root / "z3"), "CVC5_BIN": str(root / "cvc5")}):
                paths, errors = oracle.resolve_numeric_tools(str(root / "compiler"), str(root / "verifier"))
                self.assertEqual(errors, [])
                self.assertEqual(paths, dict.fromkeys(("kova", "kprove", "z3", "cvc5"), actual))
                hashes, digest_errors = oracle.hash_numeric_tools(paths)
                self.assertEqual(digest_errors, [])
                self.assertEqual(len(set(hashes.values())), 1)
            with patch.dict(os.environ, {"PATH": td, "Z3_BIN": str(root / "missing"), "CVC5_BIN": str(root / "cvc5")}):
                _, errors = oracle.resolve_numeric_tools(str(root / "compiler"), str(root / "verifier"))
                self.assertTrue(any("Z3_BIN" in error for error in errors))

    def test_smt_group_receipt_uses_actual_inventory_and_status(self):
        rows = [
            {"function": "square", "status": "proved", "vc_kind": "ok", "cache_hits": 0},
            {"function": "uncertain", "status": "refuted", "vc_kind": "overflow", "cache_hits": 0},
        ]
        receipt = {
            "mode": "verify", "exit_code": 1,
            "summary": {"solver": "both", "smt_proved": 1, "static_only": 0, "refuted": 1,
                        "unknown": 0, "unsupported": 0, "error": 0, "cache_hits": 0},
            "stats": {"fn_cache_hits": 0, "vc_cache_hits": 0, "solver_runs": 2, "affected_skipped": 0}, "results": rows,
        }
        names = {"square", "uncertain"}
        parsed, issues = oracle.parse_smt_group_receipt(1, json.dumps(receipt), "", names)
        self.assertEqual(set(parsed), names)
        self.assertEqual(issues, [])
        _, issues = oracle.parse_smt_group_receipt(4, json.dumps(receipt), "", names)
        self.assertTrue(issues)
        _, issues = oracle.parse_smt_group_receipt(1, json.dumps(receipt), "", names | {"missing"})
        self.assertTrue(any("inventory" in issue for issue in issues))
        receipt["results"] = rows + [rows[0]]
        _, issues = oracle.parse_smt_group_receipt(1, json.dumps(receipt), "", names)
        self.assertTrue(any("duplicate" in issue for issue in issues))

    def test_fresh_native_inventory_distinguishes_cached_results(self):
        output = 'pass  src/test.kova "a"\ncached  src/test.kova "b"\n2 tests: 2 passed, 0 failed\n'
        execution = oracle.kova_test_execution(output)
        self.assertEqual(execution["cached"], 1)
        self.assertFalse(oracle.kova_fresh_inventory_ok(execution, ["a", "b"]))
        fresh = oracle.kova_test_execution(output.replace("cached", "pass"))
        self.assertTrue(oracle.kova_fresh_inventory_ok(fresh, ["a", "b"]))
        self.assertFalse(oracle.kova_fresh_inventory_ok(fresh, ["a", "c"]))

    def test_timeout_and_spawn_error_keep_structured_infrastructure_counts(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out, err, _ = oracle.run_cmd([str(Path(td) / "unavailable")], timeout=0.1)
            self.assertEqual(rc, 127)
            self.assertEqual(out, "")
            self.assertTrue(err)
        rc, out, err, _ = oracle.run_cmd([sys.executable, "-c", "import time; time.sleep(0.5)"], timeout=0.01)
        self.assertEqual(rc, 124)
        self.assertEqual(out, "")
        self.assertIn("TimeoutExpired", err)
        def unavailable():
            raise OSError("fixture initialization failed")
        def independent_success():
            case = oracle.OracleCaseResult("success", "other", "ordinary", "test", "ok", "ok", "PASS", {})
            return [case], oracle.summarize_case_execution([case], 1)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(oracle.run_independent_leg, "unavailable", 5, unavailable)
            second = pool.submit(oracle.run_independent_leg, "other", 1, independent_success)
            _, failure = first.result()
            _, success = second.result()
        self.assertEqual(failure["status"], "INFRASTRUCTURE_ERROR")
        self.assertEqual((failure["expected_cases"], failure["actual_cases"]), (5, 0))
        self.assertEqual(success["status"], "PASS")

    def test_historical_math_observations_require_registered_cases(self):
        commit = "0cecc36e62b7f8123d49083ae846e4c4cec24e39"
        def observation(cid, tag, coherent=True):
            return oracle.OracleCaseResult(cid, "kprove_smt", tag, "false_property", "REFUTED", "PROVED",
                                          "FAIL", {"group_receipt_valid": coherent}, True)
        r101 = observation("smt:R1-01:bad_gt_implies_finite", "R1-01")
        r103 = observation("smt:R1-03:bad_struct_farr_refl", "R1-03")
        self.assertTrue(oracle.classify_historical_observations(commit, [r101, r103], {}, [], {})["caught"])
        unrelated = observation("smt:unrelated", "R1-03")
        self.assertFalse(oracle.classify_historical_observations(commit, [r101, unrelated], {}, [], {})["caught"])
        self.assertFalse(oracle.classify_historical_observations(commit, [r101, r103], {"group_receipt_errors": {"test": ["timeout"]}}, [], {})["caught"])
        self.assertFalse(oracle.classify_historical_observations("f" * 40, [r101, r103], {}, [], {})["caught"])

    def test_historical_emitter_requires_actual_generated_source_diagnostics(self):
        commit = "1007c954cec41a5157da4313d3b70823753205d4"
        output = (
            "src/generated.test.kova:1:5: error[not-a-value]: `f64` is a type, not a value\n"
            "   f64.MIN_POSITIVE\n"
            "  fix: for a constant of a float type, write the supported spelling\n"
        )
        valid = oracle.r6_03_native_compile_diagnostics(1, output, "generated.test.kova", {"f64.MIN_POSITIVE"})
        self.assertTrue(valid)
        self.assertEqual(oracle.r6_03_native_compile_diagnostics(127, output, "generated.test.kova", {"f64.MIN_POSITIVE"}), [])
        self.assertEqual(oracle.r6_03_native_compile_diagnostics(1, output, "other.test.kova", {"f64.MIN_POSITIVE"}), [])
        inventory = oracle.historical_emit_inventory("EMITTED 7 differential property tests to file.test.kova (seed=3 assertions=7 untranslated=6 skipped_fns=6)")
        summary = {"smt_rc": 0, "emit_rc": 3, "emitter_inventory": inventory, "generated_sha256": "0" * 64,
                   "invalid_native_tokens": ["f64.MIN_POSITIVE"], "r6_03_native_compile_diagnostics": {"sanitize": valid, "release": valid}}
        cases = [oracle.OracleCaseResult(f"emit_tests:R6-03:kova_test_{mode}", "emit_tests", "R6-03", "emit_tests",
                                        "PASS", "FAIL", "FAIL", {}) for mode in ("sanitize", "release")]
        self.assertTrue(oracle.classify_historical_observations(commit, [], {}, cases, summary)["caught"])
        self.assertFalse(oracle.classify_historical_observations(commit, [], {}, cases, {**summary, "emit_rc": 127})["caught"])
        self.assertFalse(oracle.classify_historical_observations(commit, [], {}, cases, {**summary, "r6_03_native_compile_diagnostics": {"sanitize": valid}})["caught"])


if __name__ == "__main__":
    unittest.main()
