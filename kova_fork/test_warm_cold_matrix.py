"""Small independent checks for inventory, orchestration, and build provenance."""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import warm_cold_matrix as matrix


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.case_id = "M02_optional_header_create_remove_shadow"
        self.expected = matrix.CASE_VALIDATIONS[self.case_id]
        self.validations = [{"id": name, "ok": True} for name in self.expected]
        self.steps = [
            {"step": name.removeprefix("step:"), "ok": True}
            for name in self.expected if name.startswith("step:")
        ]

    def test_inventory_covers_all_declared_cases(self):
        self.assertEqual(list(matrix.CASE_VALIDATIONS), [row[0] for row in matrix.MATRIX_CASES])
        for inventory in matrix.CASE_VALIDATIONS.values():
            self.assertTrue(inventory)
            self.assertEqual(len(inventory), len(set(inventory)))
        self.assertEqual([len(ids) for ids in matrix.CASE_VALIDATIONS.values()],
                         [4, 5, 4, 15, 7, 6, 10, 9, 19, 13])

    def test_exact_complete_inventory_passes(self):
        matrix.validate_case_inventory(self.case_id, self.validations, self.steps)

    def test_missing_later_mutation_cannot_reduce_denominator(self):
        with self.assertRaisesRegex(matrix.MatrixCheckError, "inventory mismatch"):
            matrix.validate_case_inventory(self.case_id, self.validations[:-1], self.steps[:-1])
        report = {
            "id": self.case_id, "status": "pass",
            "required_validations": list(self.expected[:-1]),
            "expected_cases": len(self.expected) - 1, "actual_cases": len(self.expected) - 1,
            "validations": self.validations[:-1], "steps": self.steps[:-1],
        }
        with self.assertRaisesRegex(matrix.MatrixCheckError, "inventory/count mismatch"):
            matrix.validate_case_report(report)

    def test_auxiliary_validation_is_required(self):
        without_aux = [v for v in self.validations if not v["id"].startswith("aux:")]
        with self.assertRaisesRegex(matrix.MatrixCheckError, "inventory mismatch"):
            matrix.validate_case_inventory(self.case_id, without_aux, self.steps)

    def test_repeated_reordered_and_failed_records_rejected(self):
        variants = [
            self.validations + [self.validations[-1]],
            list(reversed(self.validations)),
            [{**v, "ok": i != 0} for i, v in enumerate(self.validations)],
        ]
        for validations in variants:
            with self.subTest(validations=validations):
                with self.assertRaises(matrix.MatrixCheckError):
                    matrix.validate_case_inventory(self.case_id, validations, self.steps)
        with self.assertRaisesRegex(matrix.MatrixCheckError, "step records"):
            matrix.validate_case_inventory(self.case_id, self.validations, self.steps[:-1])

    def test_artifact_receipt_matches_each_actual_step(self):
        steps = [
            {**step, "warm_artifact_sha256": "a" * 64, "cold_artifact_sha256": "b" * 64,
             "ref_artifact_sha256": "c" * 64, "ref_rc": 0}
            for step in self.steps
        ]
        report = {
            "id": self.case_id, "status": "pass", "required_validations": list(self.expected),
            "expected_cases": len(self.expected), "actual_cases": len(self.expected),
            "validations": self.validations, "steps": steps, "requires_artifact": True,
            "artifact_sha256": matrix.artifact_receipt_digest(steps),
        }
        matrix.validate_case_report(report)
        changed = [dict(step) for step in steps]
        changed[-1]["cold_artifact_sha256"] = "d" * 64
        with self.assertRaisesRegex(matrix.MatrixCheckError, "artifact receipt mismatch"):
            matrix.validate_case_report({**report, "steps": changed})
        changed[-1]["cold_artifact_sha256"] = None
        with self.assertRaisesRegex(matrix.MatrixCheckError, "missing executable digest"):
            matrix.validate_case_report({**report, "steps": changed})


class SchedulerTests(unittest.TestCase):
    @staticmethod
    def record_validation(tracker, validation):
        kind, name = validation.split(":", 1)
        if kind == "aux":
            tracker.record_aux(name)
        else:
            tracker.record_step(matrix.StepRecord(
                name, 1, 1, 0, 0, "expected", "expected",
                warm_artifact_sha256="a" * 64, cold_artifact_sha256="b" * 64,
            ))

    def test_jobs_bounds_and_parallel_only_for_full_fail_at_end(self):
        self.assertEqual(matrix.parse_args([]).jobs, 1)
        for jobs in range(1, matrix.MAX_MATRIX_JOBS + 1):
            self.assertEqual(matrix.parse_args(["--fail-at-end", "--jobs", str(jobs)]).jobs, jobs)
        for argv in (
            ["--jobs=0", "--fail-at-end"],
            ["--jobs=5", "--fail-at-end"],
            ["--jobs=invalid", "--fail-at-end"],
            ["--jobs=2"],
            ["--jobs=2", "--fail-at-end", "--case", matrix.MATRIX_CASES[0][0]],
            ["--jobs=2", "--fail-at-end", "--list"],
            ["--jobs=2", "--fail-at-end", "--build-work-dir", "/new"],
            ["--jobs=2", "--fail-at-end", "--build-receipt-out", "/new.json"],
        ):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                matrix.parse_args(argv)
            self.assertEqual(exc.exception.code, 2)

    def test_serial_fail_fast_stops_after_first_failed_case(self):
        calls = []

        def fail(_h, tracker):
            calls.append(tracker.id)
            raise matrix.MatrixCheckError("intentional failure")

        selected = [(*case[:4], fail) for case in matrix.MATRIX_CASES[:2]]
        harness = Mock(kova_proved_sha256="a" * 64)
        reports = list(matrix.iter_case_reports(harness, selected, jobs=1, fail_at_end=False))
        self.assertEqual(calls, [selected[0][0]])
        self.assertEqual([r["status"] for r in reports], ["fail"])
        self.assertIn("intentional failure", reports[0]["diagnostics"])

    def test_parallel_full_evidence_reports_every_case_in_canonical_order(self):
        # Force two overlapping cases and out-of-order completion deterministically.
        # Actual fixture actions, inventories, and native checks remain covered
        # by the real matrix; these synthetic callbacks test only orchestration.
        lock = threading.Lock()
        rendezvous = threading.Barrier(2, timeout=5)
        m07_finished = threading.Event()
        started, finished = [], []
        active = 0
        peak = 0

        def run(_h, tracker):
            nonlocal active, peak
            cid = tracker.id
            with lock:
                active += 1
                peak = max(peak, active)
                started.append(cid)
                isolated_m01 = active == 1 and len(started) == 1
            try:
                if cid.startswith("M01_"):
                    if not isolated_m01:
                        raise matrix.MatrixCheckError("M01 ran with other workers")
                if cid.startswith(("M09_", "M07_")):
                    rendezvous.wait()
                if cid.startswith("M09_") and not m07_finished.wait(5):
                    raise matrix.MatrixCheckError("M07 failed to complete first")
                if cid.startswith("M06_"):
                    raise matrix.MatrixCheckError("injected M06 failure")
                for i, validation in enumerate(matrix.CASE_VALIDATIONS[cid]):
                    self.record_validation(tracker, validation)
                    if cid.startswith("M03_") and i == 0:
                        raise matrix.MatrixCheckError("injected partial M03 failure")
            finally:
                with lock:
                    finished.append(cid)
                    active -= 1
                if cid.startswith("M07_"):
                    m07_finished.set()

        selected = [(*case[:4], run) for case in matrix.MATRIX_CASES]
        expected = [case[0] for case in selected]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            compiler, kbind, evidence = root / "compiler", root / "kbind", root / "evidence.json"
            matrix.write_executable(compiler, "compiler fixture")
            matrix.write_text(kbind, "kbind fixture")
            snapshot = {
                "git_sha": "a" * 40, "dirty": False, "source_digest": "a" * 64,
                "compiler": {"sha256": matrix.sha256_file(compiler)},
                "kbind": {"sha256": matrix.sha256_file(kbind)},
                "host_tools_scope": matrix.HOST_TOOLS_SCOPE,
                "host_tools": fixture_host_tools(root),
            }
            stdout = io.StringIO()
            with patch.object(matrix, "MATRIX_CASES", selected), \
                 patch.object(matrix, "capture_matrix_identity", return_value=snapshot) as capture, \
                 patch.object(matrix, "probe_kova_version", return_value="dummy"), \
                 patch.object(matrix, "detect_clang_version", return_value="dummy"), \
                 patch.dict(os.environ, {"KOVA_PROVED_RECEIPT": ""}), \
                 contextlib.redirect_stdout(stdout):
                rc = matrix.main(["--kova-proved", str(compiler), "--kbind", str(kbind),
                                  "--fail-at-end", "--jobs=2", "--json", "--evidence-out", str(evidence)])
            self.assertEqual(capture.call_count, 2)
            report = json.loads(evidence.read_text())
            self.assertEqual(report, json.loads(stdout.getvalue()))
        self.assertEqual(rc, 1)
        self.assertEqual(peak, 2)
        self.assertEqual(started[0], expected[0])
        self.assertEqual(finished[0], expected[0])
        self.assertLess(finished.index(expected[6]), finished.index(expected[8]))
        self.assertCountEqual(finished, expected)
        self.assertEqual(report["options"]["jobs"], 2)
        self.assertEqual(report["required_checks"], expected)
        self.assertEqual([c["id"] for c in report["cases"]], expected)
        self.assertEqual(report["checks"], report["cases"])
        self.assertEqual(report["overall_status"], "fail")
        self.assertEqual(report["summary"]["executed"], 10)
        self.assertEqual(report["summary"]["failed"], 2)
        self.assertEqual(report["cases"][2]["actual_cases"], 1)
        self.assertEqual(report["cases"][5]["actual_cases"], 0)
        self.assertEqual([c["error"] for c in report["cases"] if c["status"] == "fail"],
                         ["injected partial M03 failure", "injected M06 failure"])
        for c in report["cases"]:
            if c["status"] == "pass":
                matrix.validate_case_report(c)


    def test_interruption_cancels_pending_cases_and_stops_active_commands(self):
        # Two workers and the caller rendezvous on the first Future.result.
        # Inject the caller's Ctrl-C deterministically, without OS signals or
        # real process launches. Both workers then try to start another tool.
        barrier = threading.Barrier(3, timeout=5)
        started = []
        lock = threading.Lock()

        def run(h, tracker):
            with lock:
                started.append(tracker.id)
            if tracker.id.startswith("M01_"):
                for validation in matrix.CASE_VALIDATIONS[tracker.id]:
                    self.record_validation(tracker, validation)
                return
            if not tracker.id.startswith(("M09_", "M07_")):
                raise AssertionError("queued fixture was invoked after interruption")
            h.run_cmd(["fixture", tracker.id])
            barrier.wait()
            if not h._stop_event.wait(5):
                raise AssertionError("worker never received cancellation")
            h.run_cmd(["forbidden-next-command", tracker.id])

        def interrupt(_future):
            barrier.wait()
            raise KeyboardInterrupt

        selected = [(*case[:4], run) for case in matrix.MATRIX_CASES]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            compiler, kbind = root / "compiler", root / "kbind"
            matrix.write_executable(compiler, "compiler fixture")
            matrix.write_text(kbind, "kbind fixture")
            h = matrix.MatrixHarness(compiler, kbind)
            completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
            with patch.object(matrix.subprocess, "run", return_value=completed) as command, \
                 patch.object(concurrent.futures.Future, "result", interrupt), \
                 self.assertRaises(KeyboardInterrupt):
                list(matrix.iter_case_reports(h, selected, jobs=2, fail_at_end=True))
            self.assertTrue(h._stop_event.is_set())
            self.assertCountEqual(started, [selected[i][0] for i in (0, 6, 8)])
            self.assertCountEqual([c.args[0] for c in command.call_args_list],
                                  [["fixture", selected[i][0]] for i in (6, 8)])


class ArchiveMutationTests(unittest.TestCase):
    def run_case(self, case_id, fn):
        # Observe the actual Python scenario orchestration. Native integration
        # independently establishes emitted binaries and outputs.
        h = Mock(spec=matrix.MatrixHarness)
        response_inputs = []

        def warm_run(pkg, cache, *, extra_env):
            binary = pkg / "kova-out/release" / pkg.name
            matrix.write_executable(binary, "fixture")
            cc = extra_env.get("CC", "")
            if cc.startswith("clang @"):
                response_inputs.append((dict(extra_env), Path(cc.removeprefix("clang @")).read_bytes()))
            return matrix.CmdResult([], 0, "", "", 1)

        def diff(tracker, *, step_name, expected_stdout, expected_rc, **_):
            tracker.record_step(matrix.StepRecord(
                step_name, 1, 1, expected_rc, expected_rc, expected_stdout, expected_stdout,
            ))
            return expected_rc, expected_stdout

        h.build_warm.side_effect = warm_run
        h.build_cold.return_value = matrix.CmdResult([], 0, "", "", 1)
        h.must_run.return_value = matrix.CmdResult([], 0, "", "", 1)
        h.make_static_archive.side_effect = lambda archive, _objs: matrix.write_text(archive, "fixture")
        h.diff_step.side_effect = diff
        h.track_noop.side_effect = lambda tracker, name, *_args, **_kw: tracker.record_aux(name)
        h.count_v3_stamps.return_value = 0
        h.require_no_stamps.side_effect = lambda *args: matrix.MatrixHarness.require_no_stamps(h, *args)
        tracker = matrix.CaseTracker(case_id, "test", "test")
        fn(h, tracker)
        matrix.validate_case_inventory(tracker.id, tracker.validations, [s.to_dict() for s in tracker.steps])
        return h, tracker, response_inputs

    def test_mixed_archive_exercises_both_lto_modes(self):
        h, tracker, _ = self.run_case("M05_mixed_c_objc_archive_lazy_c", matrix.case_m05_mixed_c_objc_archive_lazy_c)
        self.assertEqual([call.kwargs["extra_flags"] for call in h.clang_compile_obj.call_args_list[-6:]],
                         [["-flto"]] * 3 + [["-flto=thin"]] * 3)
        self.assertEqual([s.warm_stdout for s in tracker.steps[-2:]],
                         ["M05_FLTO[M3]:42:5678\n", "M05_THIN[M3]:42:5678\n"])

    def test_direct_archive_is_uncacheable_and_native_flags_retained(self):
        h, tracker, _ = self.run_case("M06_unrelated_objc_archive_isolation", matrix.case_m06_unrelated_objc_archive_isolation)
        envs = [call.kwargs["extra_env"] for call in h.build_warm.call_args_list]
        self.assertEqual(envs[:3], [envs[0]] * 3)
        self.assertIn("-Wl,", envs[0]["CC"])
        self.assertEqual([env["CC"] for env in envs[-2:]], ["clang -Wl,-ObjC", "clang -Wl,-all_load"])
        self.assertEqual(tracker.validations[1], {"id": "aux:baseline_direct_archive_no_stamp", "ok": True,
                                                  "details": {"stamp_count": 0}})
        h.track_noop.assert_not_called()
        self.assertEqual([s.warm_stdout for s in tracker.steps],
                         ["17:116:366\n", "29:219:366\n", "29:219:377\n", "29:219:388\n", "29:219:388\n"])

    def test_response_file_mutates_only_contents_and_retains_native_oracle(self):
        h, tracker, inputs = self.run_case("M07_split_and_joined_linker_flags_dylib_first",
                                           matrix.case_m07_split_and_joined_linker_flags_dylib_first)
        self.assertEqual(len(inputs), 2)
        self.assertEqual(inputs[0][0], inputs[1][0])
        self.assertEqual(inputs[0][1].splitlines(), list(reversed(inputs[1][1].splitlines())))
        self.assertNotEqual(inputs[0][1], inputs[1][1])
        self.assertEqual([s.warm_stdout for s in tracker.steps[-2:]], ["17\n", "200\n"])
        self.assertEqual([call.kwargs["cc_str"] for call in h.link_native_clang_ref.call_args_list[-2:]],
                         [inputs[0][0]["CC"]] * 2)


class WrapperMutationTests(unittest.TestCase):
    def test_wrapper_content_and_environment_transitions_are_independent(self):
        # This unit fixture observes the orchestration; native matrix separately
        # establishes actual emitted binaries/outputs.
        h = Mock(spec=matrix.MatrixHarness)
        warm = []
        cold = []
        def fixture(_h, base, app_name, _lib_name):
            pkg = base / app_name
            pkg.mkdir()
            dirs = [base / name for name in ("static", "dylib", "both")]
            for d in dirs:
                d.mkdir()
            return pkg, *dirs, base / "reference.c"

        def observe(records, pkg, env):
            wrapper = Path(env["CC"])
            records.append((dict(env), wrapper.read_bytes()))
            binary = pkg / "kova-out/release/m08_app"
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.touch()
            return matrix.CmdResult([], 0, "", "", 1)

        def warm_run(pkg, cache, *, extra_env):
            return observe(warm, pkg, extra_env)

        def cold_run(pkg, cache, out, *, extra_env):
            return observe(cold, pkg, extra_env)

        def diff(tracker, *, step_name, expected_stdout, expected_rc, **_):
            tracker.record_step(matrix.StepRecord(
                step_name, 1, 1, expected_rc, expected_rc, expected_stdout, expected_stdout,
            ))
            return expected_rc, expected_stdout

        h.build_warm.side_effect = warm_run
        h.build_cold.side_effect = cold_run
        h.diff_step.side_effect = diff
        h.track_uncacheable_wrapper.side_effect = lambda tracker, name, *_args, **_kw: tracker.record_aux(name)
        tracker = matrix.CaseTracker("M08_wrapper_cc_forward_and_inverse", "test", "test")
        with patch.object(matrix, "_setup_dylib_vs_static_objc_fixture", side_effect=fixture):
            matrix.case_m08_wrapper_cc_forward_and_inverse(h, tracker)
        matrix.validate_case_inventory(tracker.id, tracker.validations, [s.to_dict() for s in tracker.steps])

        self.assertEqual(len(warm), 6)
        self.assertEqual(warm, cold)
        # Same wrapper path and LIBRARY_PATH, but script contents differ.
        self.assertEqual(warm[2][0], warm[3][0])
        self.assertNotEqual(warm[2][1], warm[3][1])
        # Only LIBRARY_PATH changes; wrapper path and bytes remain unchanged.
        self.assertEqual(warm[4][0]["CC"], warm[5][0]["CC"])
        self.assertEqual(warm[4][1], warm[5][1])
        self.assertNotEqual(warm[4][0]["LIBRARY_PATH"], warm[5][0]["LIBRARY_PATH"])
        self.assertEqual([s.warm_stdout for s in tracker.steps], ["200\n", "17\n", "200\n", "17\n", "17\n", "200\n"])
        self.assertEqual([call.kwargs["expected_stdout"] for call in h.track_uncacheable_wrapper.call_args_list],
                         ["200\n", "200\n", "17\n"])
        h.track_noop.assert_not_called()

    def test_missing_common_validator_fails_before_native_run(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fork = root / "kova_fork"
            fork.mkdir()
            original = Path(matrix.__file__).parent
            shutil.copy2(original / "test_warm_cold_matrix.sh", fork)
            shutil.copy2(original / "warm_cold_matrix.py", fork)
            proc = subprocess.run(
                ["bash", str(fork / "test_warm_cold_matrix.sh")],
                env={**os.environ, "KOVA_PROVED_BIN": "/usr/bin/true"},
                capture_output=True, text=True, timeout=10,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("required Evidence v1 validator not found", proc.stderr)


class UncacheableWrapperTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = self.root / "app"
        matrix.write_executable(self.binary, "fixture bytes")
        self.harness = matrix.MatrixHarness(self.binary, self.binary)
        self.tracker = matrix.CaseTracker("M08_wrapper_cc_forward_and_inverse", "test", "test")

    def repeat(self, counts, result):
        with patch.object(self.harness, "count_v3_stamps", side_effect=counts), \
             patch.object(self.harness, "build_warm", return_value=matrix.CmdResult([], 0, "", "", 1)), \
             patch.object(self.harness, "run_binary", return_value=result):
            self.harness.track_uncacheable_wrapper(
                self.tracker, "wrapper_no_stamp", self.root, self.binary, self.root,
                extra_env={"CC": "fixture-wrapper"}, expected_stdout="200\n",
            )

    def test_repeat_without_stamp_preserves_output_and_artifact(self):
        self.repeat([0, 0], matrix.CmdResult([], 0, "200\n", "", 1))
        details = self.tracker.validations[0]["details"]
        self.assertEqual(details["stamp_count"], 0)
        self.assertEqual(details["repeat_artifact_sha256"], matrix.sha256_file(self.binary))
        self.assertFalse(details["cacheable"])

    def test_stamp_or_wrong_repeat_output_is_rejected(self):
        for counts, result in (
            ([1], matrix.CmdResult([], 0, "200\n", "", 1)),
            ([0, 1], matrix.CmdResult([], 0, "200\n", "", 1)),
            ([0, 0], matrix.CmdResult([], 0, "17\n", "", 1)),
        ):
            with self.subTest(counts=counts, result=result), self.assertRaises(matrix.MatrixCheckError):
                self.repeat(counts, result)
            self.assertFalse(self.tracker.validations)


class FailureOracleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.warm, self.cold = root / "warm", root / "cold"
        matrix.write_executable(self.warm, "warm fixture")
        matrix.write_executable(self.cold, "cold fixture")
        self.harness = matrix.MatrixHarness(self.warm, self.cold)
        self.tracker = matrix.CaseTracker("M10_cert_and_output_tamper", "test", "test")

    def diff(self, warm, cold):
        with patch.object(self.harness, "run_binary", side_effect=[warm, cold]):
            return self.harness.diff_step(
                self.tracker, step_name="uncertified_overflow_traps",
                warm_bin=self.warm, cold_bin=self.cold, warm_build_ms=1, cold_build_ms=1,
                expected_rc=matrix.M10_OVERFLOW_RC, expected_stdout="",
                expected_stderr=matrix.M10_OVERFLOW_STDERR,
            )

    def test_exact_overflow_panic_passes_and_records_diagnostic(self):
        result = matrix.CmdResult([], matrix.M10_OVERFLOW_RC, "", matrix.M10_OVERFLOW_STDERR, 1)
        self.assertEqual(self.diff(result, result), (matrix.M10_OVERFLOW_RC, ""))
        self.assertEqual(self.tracker.steps[0].warm_stderr, matrix.M10_OVERFLOW_STDERR)
        self.assertEqual(self.tracker.steps[0].cold_stderr, matrix.M10_OVERFLOW_STDERR)
        self.assertTrue(self.tracker.steps[0].ok)

    def test_other_nonzero_status_is_not_an_overflow_panic(self):
        result = matrix.CmdResult([], 1, "", matrix.M10_OVERFLOW_STDERR, 1)
        with self.assertRaisesRegex(matrix.MatrixCheckError, "expected rc"):
            self.diff(result, result)
        self.assertFalse(self.tracker.steps[0].ok)

    def test_same_abort_status_with_unrelated_diagnostic_fails(self):
        result = matrix.CmdResult([], matrix.M10_OVERFLOW_RC, "", "panic: other error\n", 1)
        with self.assertRaisesRegex(matrix.MatrixCheckError, "expected stderr"):
            self.diff(result, result)
        self.assertFalse(self.tracker.steps[0].ok)

    def test_cold_diagnostic_must_also_match(self):
        warm = matrix.CmdResult([], matrix.M10_OVERFLOW_RC, "", matrix.M10_OVERFLOW_STDERR, 1)
        cold = matrix.CmdResult([], matrix.M10_OVERFLOW_RC, "", "", 1)
        with self.assertRaisesRegex(matrix.MatrixCheckError, "got cold"):
            self.diff(warm, cold)

    def test_launch_failure_not_counted_as_a_pass(self):
        with patch.object(self.harness, "run_binary", side_effect=FileNotFoundError("missing executable")):
            with self.assertRaises(FileNotFoundError):
                self.harness.diff_step(
                    self.tracker, step_name="uncertified_overflow_traps",
                    warm_bin=self.warm, cold_bin=self.cold, warm_build_ms=1, cold_build_ms=1,
                    expected_rc=matrix.M10_OVERFLOW_RC, expected_stderr=matrix.M10_OVERFLOW_STDERR,
                )
        self.assertEqual(self.tracker.validations, [])


def fixture_host_tools(root: Path):
    return {
        name: {"path": str(root / name), "sha256": "a" * 64}
        for name in matrix.HOST_REQUIRED_TOOLS + matrix.HOST_OPTIONAL_TOOLS
    }


class HostToolIdentityTests(unittest.TestCase):
    def test_direct_entrypoints_and_absent_optional_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            available = set(matrix.HOST_REQUIRED_TOOLS) | {"clang++", "xcrun"}
            for name in available:
                matrix.write_executable(root / name, name)
            with patch.object(matrix.shutil, "which", side_effect=lambda n: str(root / n) if n in available else None), \
                 patch.object(matrix.sys, "executable", str(root / "python")):
                captured = matrix.host_tools_identity()
                for name in available:
                    self.assertEqual(captured[name], {"path": str((root / name).resolve()),
                                                       "sha256": matrix.sha256_file(root / name)})
                for name in ("ar", "git", "bash"):
                    self.assertIsNone(captured[name])
                matrix.validate_host_tools_identity({"host_tools_scope": matrix.HOST_TOOLS_SCOPE,
                                                     "host_tools": captured}, require_m09=True)
                matrix.write_executable(root / "clang++", "new clang++ entrypoint")
                self.assertNotEqual(captured["clang++"], matrix.host_tools_identity()["clang++"])

    def test_m09_requires_available_clang_cpp_and_xcrun(self):
        tools = fixture_host_tools(Path("/test"))
        for name in ("clang++", "xcrun"):
            with self.subTest(name=name):
                identity = {"host_tools_scope": matrix.HOST_TOOLS_SCOPE, "host_tools": {**tools, name: None}}
                matrix.validate_host_tools_identity(identity)
                with self.assertRaisesRegex(matrix.MatrixCheckError, f"identity missing or invalid: {name}"):
                    matrix.validate_host_tools_identity(identity, require_m09=True)

    def test_incomplete_inventory_or_missing_scope_fails(self):
        tools = fixture_host_tools(Path("/test"))
        with self.assertRaisesRegex(matrix.MatrixCheckError, "entrypoint-only scope"):
            matrix.validate_host_tools_identity({"host_tools": tools})
        del tools["ar"]
        with self.assertRaisesRegex(matrix.MatrixCheckError, "inventory mismatch"):
            matrix.validate_host_tools_identity({"host_tools_scope": matrix.HOST_TOOLS_SCOPE, "host_tools": tools})


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "source-checkout"
        for name in (
            "kova_fork/build_fork.sh", "kova_fork/cmd/kova_proved/main.kova",
            "kova_fork/patches/stage4_proved_m3max.patch", "vendor/cread/macos-arm64/kova_cread.h",
            "vendor/cread/macos-arm64/libkova_cread.a",
        ):
            matrix.write_text(self.repo / name, name)
        self.source = self.root / "pinned-source"
        matrix.write_text(self.source / "main.kova", "test")
        self.bootstrap = self.root / "bootstrap/kova"
        matrix.write_executable(self.bootstrap, "test bootstrap")
        matrix.write_text(self.bootstrap.parent / "kova-runtime/commit", "test bootstrap runtime")
        self.work = self.root / "fresh-work"
        self.receipt = self.root / "receipt.json"
        self.Args = argparse.Namespace(
            build_work_dir=self.work, build_receipt_out=self.receipt, compiler_source=self.source,
        )
        self.sha = "a" * 40

    def fake_build(self, _command, *, cwd, env):
        self.assertEqual(cwd, self.repo)
        self.assertEqual(env["KOVA_WORK_DIR"], str(self.work.resolve()))
        self.assertEqual(env["KOVA_COMPILER_SRC"], str(self.source.resolve()))
        matrix.write_executable(self.work / "kova-out/release/kova_proved", "test compiled output")
        matrix.write_text(self.work / "kova-out/release/kova-runtime/commit", "test compiled runtime")
        return subprocess.CompletedProcess(_command, 0)

    def produce_fixture(self):
        # The producer's plumbing is exercised with a mock build; no native
        # compilation or actual source linkage is claimed by this unit test.
        with patch.object(matrix, "collect_git_state", return_value=(self.sha, False)), \
             patch.object(matrix, "host_tools_identity", return_value=fixture_host_tools(self.root)), \
             patch.object(matrix.subprocess, "run", side_effect=self.fake_build), \
             patch.dict(os.environ, {"KOVA_BIN": str(self.bootstrap)}), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(matrix.produce_build_receipt(self.Args, self.repo), 0)
        return {
            "git_sha": self.sha, "dirty": False,
            "repo_compiler_inputs_sha256": matrix.repo_compiler_inputs_digest(self.repo),
            "compiler": matrix.executable_identity(self.work / "kova-out/release/kova_proved"),
        }

    def test_local_producer_receipt_matches_exact_compiler_and_snapshot(self):
        identity = self.produce_fixture()
        receipt = matrix.load_build_receipt(self.receipt, identity)
        self.assertEqual(receipt["compiler"], identity["compiler"])
        self.assertEqual(receipt["inputs_before"], receipt["inputs_after"])
        self.assertEqual(receipt["inputs_before"]["host_tools_scope"], matrix.HOST_TOOLS_SCOPE)

    def test_build_receipt_without_direct_host_tool_inventory_rejected(self):
        identity = self.produce_fixture()
        receipt = json.loads(self.receipt.read_text())
        for key in ("inputs_before", "inputs_after"):
            del receipt[key]["host_tools"]["xcrun"]
        self.receipt.write_text(json.dumps(receipt))
        with self.assertRaisesRegex(matrix.MatrixCheckError, "host tool identity inventory mismatch"):
            matrix.load_build_receipt(self.receipt, identity)

    def test_changed_source_commit_or_bytes_rejected(self):
        identity = self.produce_fixture()
        for bad in (
            {**identity, "git_sha": "b" * 40},
            {**identity, "dirty": True},
            {**identity, "repo_compiler_inputs_sha256": "b" * 64},
        ):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(matrix.MatrixCheckError, "clean source snapshot"):
                    matrix.load_build_receipt(self.receipt, bad)

    def test_selected_binary_runtime_changes_rejected(self):
        identity = self.produce_fixture()
        compiler = Path(identity["compiler"]["path"])
        matrix.write_text(compiler.parent / "kova-runtime/commit", "different runtime")
        with self.assertRaisesRegex(matrix.MatrixCheckError, "selected compiler/runtime bytes"):
            matrix.load_build_receipt(self.receipt, {**identity, "compiler": matrix.executable_identity(compiler)})
        matrix.write_text(compiler, "different binary")
        with self.assertRaisesRegex(matrix.MatrixCheckError, "selected compiler/runtime bytes"):
            matrix.load_build_receipt(self.receipt, {**identity, "compiler": matrix.executable_identity(compiler)})

    def test_incomplete_build_record_rejected(self):
        identity = self.produce_fixture()
        minimal = {"schema": matrix.BUILD_RECEIPT_SCHEMA, "compiler": identity["compiler"]}
        self.receipt.write_text(json.dumps(minimal))
        with self.assertRaisesRegex(matrix.MatrixCheckError, "pre/post"):
            matrix.load_build_receipt(self.receipt, identity)

    def test_dirty_source_never_invokes_builder(self):
        with patch.object(matrix, "collect_git_state", return_value=(self.sha, True)), \
             patch.dict(os.environ, {"KOVA_BIN": str(self.bootstrap)}), \
             patch.object(matrix.subprocess, "run") as build:
            with self.assertRaisesRegex(matrix.MatrixCheckError, "clean Git snapshot"):
                matrix.produce_build_receipt(self.Args, self.repo)
            build.assert_not_called()
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.work.exists())

    def test_failed_build_produces_no_receipt(self):
        with patch.object(matrix, "collect_git_state", return_value=(self.sha, False)), \
             patch.object(matrix, "host_tools_identity", return_value=fixture_host_tools(self.root)), \
             patch.object(matrix.subprocess, "run", return_value=subprocess.CompletedProcess([], 3)), \
             patch.dict(os.environ, {"KOVA_BIN": str(self.bootstrap)}):
            with self.assertRaisesRegex(matrix.MatrixCheckError, "fork build failed"):
                matrix.produce_build_receipt(self.Args, self.repo)
        self.assertFalse(self.receipt.exists())


if __name__ == "__main__":
    unittest.main()
