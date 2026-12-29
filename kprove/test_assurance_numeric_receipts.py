#!/usr/bin/env python3
"""Cheap independent tests of numeric assurance's inventory and receipt semantics."""

import concurrent.futures
import json
import os
from pathlib import Path
import sys
import tempfile
import subprocess
import time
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

    def test_positive_emit_inventory_is_independent_of_generated_names(self):
        expected = oracle.R6_03_EXPECTED_TEST_NAMES
        self.assertEqual(len(expected), 14)
        self.assertEqual(set(expected), {"kprove_diff_generators_sanity", "kprove_diff_float_const_ordering",
            "kprove_diff_id_finite_f32", "kprove_diff_id_finite_f64", *(
                f"kprove_diff_ret_{typ}_{op}" for typ in ("f32", "f64")
                for op in ("max", "min", "inf", "neg_inf", "nan")
            )})
        renamed = expected[:-1] + ["unrelated_passing_test"]
        duplicate = expected[:-1] + expected[:1]
        self.assertTrue(oracle.exact_test_inventory(expected, expected))
        self.assertFalse(oracle.exact_test_inventory(renamed, expected))
        self.assertFalse(oracle.exact_test_inventory(duplicate, expected))
        # Even if the runner really executes a same-size, renamed inventory, that
        # does not satisfy the independent expectation from the source functions.
        output = "\n".join(f'pass src/test.kova "{name}"' for name in renamed)
        self.assertFalse(oracle.kova_fresh_inventory_ok(oracle.kova_test_execution(output), expected))

    def test_new_emit_subsuites_keep_fixed_independent_inventory(self):
        fixtures = (
            (oracle.R7_05_OPT_FLOAT_CONTRACTS, oracle.R7_05_EXPECTED_FN_COUNT, {
                "ret_opt_f64_max", "always_some_f64_max", "always_some_f32_max",
                "ret_opt_f64_finite", "ret_opt_f32_finite", "ret_opt_f64_nan_ne_self",
                "take_opt_f64_max", "id_opt_f64_finite", "id_opt_f64_nan", "id_opt_f64_inf", "id_opt_f64_null",
            }),
            (oracle.R8_06_HYGIENIC_CONTRACTS, oracle.R8_06_EXPECTED_FN_COUNT, {
                "kprove_feq", "kprove_fne", "__kprove_gen_feq", "call_user_feq", "mixed_float_cmp",
            }),
        )
        import re
        for source, fn_count, fixture_names in fixtures:
            names = re.findall(r"^pub fn (\w+)\(", source, re.MULTILINE)
            self.assertEqual(len(names), fn_count)
            self.assertEqual(set(names), fixture_names)
        with patch.object(oracle, "run_emit_tests_leg", side_effect=OSError("positive fixture unavailable")), \
                patch.object(oracle, "run_negative_emit_tests_leg", side_effect=OSError("negative fixture unavailable")):
            cases, summary = oracle.run_emit_tests_conformance_leg(Path("unused"), "unused", 1, 1, None)
        self.assertEqual((summary["expected_cases"], summary["actual_cases"], summary["infrastructure_error_count"]), (14, 0, 4))
        self.assertEqual(len(cases), 4)
        self.assertEqual(summary["status"], "INFRASTRUCTURE_ERROR")
        self.assertEqual(set(summary["subsuites"]), {"r6_03_scalar_floats", "r7_05_opt_floats", "r8_06_hygienic_helpers"})

    def test_owned_descendants_are_cleaned_on_success_timeout_and_outer_term(self):
        # The harmless descendant writes a marker only after receiving a file
        # handshake. It also exits independently after two seconds, even if a test
        # fails; no process outside this fixture is signalled.
        descendant = (
            "from pathlib import Path; import sys,time\n"
            "root=Path(sys.argv[1]); (root/'ready').touch(); end=time.monotonic()+2\n"
            "while time.monotonic()<end:\n"
            " if (root/'trigger').exists(): (root/'survived').touch(); break\n"
            " time.sleep(.01)\n"
        )
        parent = (
            "from pathlib import Path; import sys,subprocess,time\n"
            "root=Path(sys.argv[2]); subprocess.Popen([sys.executable,'-c',sys.argv[1],str(root)], "
            "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
            "end=time.monotonic()+2\n"
            "while not (root/'ready').exists() and time.monotonic()<end: time.sleep(.01)\n"
            "if sys.argv[3]=='wait': time.sleep(2)\n"
        )
        def check_cleanup(root):
            self.assertTrue((root / "ready").is_file(), "descendant actually started")
            (root / "trigger").touch()
            time.sleep(.2)
            self.assertFalse((root / "survived").exists(), "owned descendant survived command")

        for label, wait, timeout, expected_rc in (("normal", "exit", 2.0, 0), ("timeout", "wait", 0.5, 124)):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                cmd = [sys.executable, "-c", parent, descendant, td, wait]
                rc, _, err, _ = oracle.run_cmd(cmd, timeout=timeout)
                self.assertEqual(rc, expected_rc, err)
                check_cleanup(root)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cmd = [sys.executable, "-c", parent, descendant, td, "wait"]
            wrapper = (
                "import assurance_numeric_oracle as o, signal, sys, json\n"
                "signal.signal(signal.SIGTERM,o.cancel_owned_commands)\n"
                "print(json.dumps(o.run_cmd(sys.argv[1:],timeout=3)))\n"
            )
            with subprocess.Popen([sys.executable, "-c", wrapper, *cmd], cwd=Path(__file__).parent,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
                try:
                    deadline = time.monotonic() + 2
                    while not (root / "ready").exists() and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue((root / "ready").is_file())
                    proc.terminate()  # only this test's wrapper receives the outer signal
                    out, err = proc.communicate(timeout=3)
                    self.assertEqual(proc.returncode, 0, err)
                    rc, _, reason, _ = json.loads(out)
                    self.assertEqual(rc, 124)
                    self.assertIn("Cancelled", reason)
                    check_cleanup(root)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=3)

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
