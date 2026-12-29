#!/usr/bin/env python3
"""Comprehensive mutation and CLI tests for scripts/evidence_v1.py (kova-evidence-v1)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_v1  # noqa: E402


SHA40_A = "a" * 40
SHA40_B = "b" * 40
SHA64_1 = "1" * 64
SHA64_2 = "2" * 64
SHA64_3 = "3" * 64
SHA64_4 = "4" * 64


def make_valid_evidence() -> dict:
    samples = [10.0, 20.0, 30.0, 40.0]
    return evidence_v1.build_evidence(
        mode="pr",
        git_sha=SHA40_A,
        dirty=False,
        source_digest=SHA64_1,
        target="macos-arm64",
        tool_versions={
            "kova": "kova 0.3.1 (commit cf2205dfa6ee)",
            "kprove": "kprove-sha256:222222222222",
            "z3": "Z3 version 5.5.0 - 64 bit",
        },
        tool_digests={
            "kova": SHA64_2,
            "kprove": SHA64_3,
            "z3": SHA64_4,
        },
        required_checks=["kova_test_sanitize", "kprove_pr"],
        checks=[
            evidence_v1.make_check_record(
                check_id="kova_test_sanitize",
                status="pass",
                duration_ms=42.5,
                expected_cases=62,
                actual_cases=62,
                oracle="kova-test",
                binary_sha256=SHA64_2,
                artifact_sha256=None,
                requires_binary=True,
                requires_artifact=False,
                diagnostics=[],
                raw_samples=samples,
                summary=evidence_v1.compute_summary(samples),
            ),
            evidence_v1.make_check_record(
                check_id="kprove_pr",
                status="pass",
                duration_ms=128.75,
                expected_cases=11,
                actual_cases=11,
                oracle="kprove-z3",
                binary_sha256=SHA64_3,
                artifact_sha256=SHA64_4,
                requires_binary=True,
                requires_artifact=True,
                diagnostics=[],
            ),
        ],
    )


class TestEvidenceV1Validation(unittest.TestCase):
    def test_valid_complete_evidence_passes(self) -> None:
        doc = make_valid_evidence()
        res = evidence_v1.validate_evidence(doc, expected_sha=SHA40_A, allow_dirty=False)
        self.assertTrue(res.ok, res.errors)
        self.assertTrue(bool(res))
        ok, errs = res
        self.assertTrue(ok)
        self.assertEqual(errs, [])

    def test_valid_odd_raw_samples_summary_passes(self) -> None:
        doc = make_valid_evidence()
        doc["checks"][0]["raw_samples"] = [3.0, 1.0, 9.0]
        doc["checks"][0]["summary"] = {
            "count": 3,
            "min": 1.0,
            "median": 3.0,
            "max": 9.0,
            "mean": 13.0 / 3.0,
        }
        res = evidence_v1.validate_evidence(doc, expected_sha=SHA40_A)
        self.assertTrue(res.ok, res.errors)

    def test_rejects_wrong_schema(self) -> None:
        doc = make_valid_evidence()
        doc["schema"] = "kova-evidence-v0"
        res = evidence_v1.validate_evidence(doc)
        self.assertFalse(res.ok)
        self.assertTrue(any("schema" in e for e in res.errors), res.errors)

    def test_rejects_wrong_git_sha_formats_and_mismatch(self) -> None:
        for bad_sha in ("deadbeef", "A" * 40, "z" * 40, "a" * 39, "a" * 41, "", 12345):
            doc = make_valid_evidence()
            doc["git_sha"] = bad_sha
            res = evidence_v1.validate_evidence(doc)
            self.assertFalse(res.ok, f"expected rejection for git_sha={bad_sha!r}")

        doc = make_valid_evidence()
        res = evidence_v1.validate_evidence(doc, expected_sha=SHA40_B)
        self.assertFalse(res.ok)
        self.assertTrue(any("git_sha mismatch" in e for e in res.errors), res.errors)

        res_bad_exp = evidence_v1.validate_evidence(doc, expected_sha="not-a-sha")
        self.assertFalse(res_bad_exp.ok)

    def test_rejects_dirty_without_allow_dirty_and_accepts_with_flag(self) -> None:
        doc = make_valid_evidence()
        doc["dirty"] = True
        res_strict = evidence_v1.validate_evidence(doc, expected_sha=SHA40_A, allow_dirty=False)
        self.assertFalse(res_strict.ok)
        self.assertTrue(any("dirty" in e for e in res_strict.errors), res_strict.errors)

        res_allowed = evidence_v1.validate_evidence(doc, expected_sha=SHA40_A, allow_dirty=True)
        self.assertTrue(res_allowed.ok, res_allowed.errors)

        doc_bad_type = make_valid_evidence()
        doc_bad_type["dirty"] = 0
        res_bad = evidence_v1.validate_evidence(doc_bad_type, allow_dirty=True)
        self.assertFalse(res_bad.ok)

    def test_rejects_missing_and_duplicate_required_check(self) -> None:
        doc_missing = make_valid_evidence()
        doc_missing["required_checks"].append("quint_manifest")
        res = evidence_v1.validate_evidence(doc_missing)
        self.assertFalse(res.ok)
        self.assertTrue(any("missing" in e for e in res.errors), res.errors)

        doc_dup = make_valid_evidence()
        doc_dup["checks"].append(copy.deepcopy(doc_dup["checks"][0]))
        res_dup = evidence_v1.validate_evidence(doc_dup)
        self.assertFalse(res_dup.ok)
        self.assertTrue(any("duplicate" in e for e in res_dup.errors), res_dup.errors)

        doc_empty_req = make_valid_evidence()
        doc_empty_req["required_checks"] = []
        self.assertFalse(evidence_v1.validate_evidence(doc_empty_req).ok)

    def test_rejects_non_pass_required_check_statuses(self) -> None:
        for bad_status in (
            "skipped",
            "unsupported",
            "fail",
            "not_applicable",
            "infrastructure_error",
        ):
            doc = make_valid_evidence()
            doc["checks"][0]["status"] = bad_status
            res = evidence_v1.validate_evidence(doc)
            self.assertFalse(res.ok, f"expected rejection for status={bad_status!r}")
            self.assertTrue(
                any(bad_status in e for e in res.errors),
                f"expected error mentioning {bad_status!r}, got {res.errors}",
            )

    def test_rejects_unsupported_generated_test_even_if_non_required(self) -> None:
        doc = make_valid_evidence()
        doc["checks"].append(
            evidence_v1.make_check_record(
                check_id="kprove_generated_tests",
                status="unsupported",
                duration_ms=5.0,
                expected_cases=10,
                actual_cases=8,
                oracle="kprove-gen-tests",
                binary_sha256=SHA64_3,
                artifact_sha256=None,
                requires_binary=True,
                requires_artifact=False,
                diagnostics=["2 generated tests unsupported"],
            )
        )
        res = evidence_v1.validate_evidence(doc)
        self.assertFalse(res.ok)
        self.assertTrue(
            any("overall_status cannot be 'pass'" in e for e in res.errors), res.errors
        )

    def test_rejects_missing_or_malformed_binary_and_artifact_sha256(self) -> None:
        doc_no_bin = make_valid_evidence()
        doc_no_bin["checks"][0]["requires_binary"] = True
        doc_no_bin["checks"][0]["binary_sha256"] = None
        res_bin = evidence_v1.validate_evidence(doc_no_bin)
        self.assertFalse(res_bin.ok)
        self.assertTrue(any("binary_sha256" in e for e in res_bin.errors), res_bin.errors)

        doc_no_art = make_valid_evidence()
        doc_no_art["checks"][1]["requires_artifact"] = True
        doc_no_art["checks"][1]["artifact_sha256"] = None
        res_art = evidence_v1.validate_evidence(doc_no_art)
        self.assertFalse(res_art.ok)
        self.assertTrue(any("artifact_sha256" in e for e in res_art.errors), res_art.errors)

        doc_bad_hex = make_valid_evidence()
        doc_bad_hex["checks"][0]["binary_sha256"] = "abc123"
        self.assertFalse(evidence_v1.validate_evidence(doc_bad_hex).ok)

        doc_upper_hex = make_valid_evidence()
        doc_upper_hex["checks"][1]["artifact_sha256"] = "A" * 64
        self.assertFalse(evidence_v1.validate_evidence(doc_upper_hex).ok)

    def test_rejects_actual_less_than_expected_or_zero_expected_on_pass(self) -> None:
        doc_short = make_valid_evidence()
        doc_short["checks"][0]["expected_cases"] = 62
        doc_short["checks"][0]["actual_cases"] = 61
        res_short = evidence_v1.validate_evidence(doc_short)
        self.assertFalse(res_short.ok)
        self.assertTrue(any("actual_cases" in e for e in res_short.errors), res_short.errors)

        doc_zero = make_valid_evidence()
        doc_zero["checks"][0]["expected_cases"] = 0
        doc_zero["checks"][0]["actual_cases"] = 0
        res_zero = evidence_v1.validate_evidence(doc_zero)
        self.assertFalse(res_zero.ok)
        self.assertTrue(any("expected_cases == 0" in e for e in res_zero.errors), res_zero.errors)

    def test_rejects_booleans_masquerading_as_numbers(self) -> None:
        mutations = [
            ("duration_ms=True", lambda d: d["checks"][0].__setitem__("duration_ms", True)),
            ("duration_ms=False", lambda d: d["checks"][0].__setitem__("duration_ms", False)),
            ("expected_cases=True", lambda d: d["checks"][0].__setitem__("expected_cases", True)),
            ("actual_cases=True", lambda d: d["checks"][0].__setitem__("actual_cases", True)),
            (
                "raw_samples contains True",
                lambda d: d["checks"][0].__setitem__("raw_samples", [1.0, True, 3.0]),
            ),
            (
                "summary.min=False",
                lambda d: d["checks"][0]["summary"].__setitem__("min", False),
            ),
            (
                "summary.count=True",
                lambda d: d["checks"][0]["summary"].__setitem__("count", True),
            ),
            ("duration_ms negative", lambda d: d["checks"][0].__setitem__("duration_ms", -1.0)),
            ("duration_ms NaN", lambda d: d["checks"][0].__setitem__("duration_ms", float("nan"))),
            ("expected_cases float", lambda d: d["checks"][0].__setitem__("expected_cases", 62.0)),
        ]
        for label, mutate in mutations:
            doc = make_valid_evidence()
            mutate(doc)
            res = evidence_v1.validate_evidence(doc)
            self.assertFalse(res.ok, f"expected rejection for {label}")

    def test_rejects_forged_summary_against_raw_samples(self) -> None:
        for field, forged in (("median", 15.0), ("min", 5.0), ("max", 99.0), ("count", 99)):
            doc = make_valid_evidence()
            doc["checks"][0]["summary"][field] = forged
            res = evidence_v1.validate_evidence(doc)
            self.assertFalse(res.ok, f"expected rejection for forged summary.{field}")
            self.assertTrue(
                any(f"summary.{field}" in e for e in res.errors),
                f"expected mismatch message for {field}, got {res.errors}",
            )

        doc_no_samples = make_valid_evidence()
        del doc_no_samples["checks"][0]["raw_samples"]
        res_no_samples = evidence_v1.validate_evidence(doc_no_samples)
        self.assertFalse(res_no_samples.ok)
        self.assertTrue(any("raw_samples" in e for e in res_no_samples.errors), res_no_samples.errors)

        doc_empty_samples = make_valid_evidence()
        doc_empty_samples["checks"][0]["raw_samples"] = []
        self.assertFalse(evidence_v1.validate_evidence(doc_empty_samples).ok)

    def test_exploratory_mode_cannot_claim_pass_and_must_be_incomplete(self) -> None:
        doc_bad = make_valid_evidence()
        doc_bad["mode"] = "exploratory"
        doc_bad["overall_status"] = "pass"
        res_bad = evidence_v1.validate_evidence(doc_bad)
        self.assertFalse(res_bad.ok)
        self.assertTrue(any("exploratory" in e for e in res_bad.errors), res_bad.errors)

        doc_ok = make_valid_evidence()
        doc_ok["mode"] = "exploratory"
        doc_ok["overall_status"] = "incomplete"
        res_ok = evidence_v1.validate_evidence(doc_ok)
        self.assertTrue(res_ok.ok, res_ok.errors)

    def test_missing_tool_digest_or_kova_entry_rejected(self) -> None:
        doc_no_kova = make_valid_evidence()
        del doc_no_kova["tool_versions"]["kova"]
        self.assertFalse(evidence_v1.validate_evidence(doc_no_kova).ok)

        doc_missing_digest = make_valid_evidence()
        del doc_missing_digest["tool_digests"]["z3"]
        res = evidence_v1.validate_evidence(doc_missing_digest)
        self.assertFalse(res.ok)
        self.assertTrue(any("tool_digests missing" in e for e in res.errors), res.errors)

    def test_structure_validator_accepts_well_formed_failure_record(self) -> None:
        doc = make_valid_evidence()
        doc["checks"][0]["status"] = "infrastructure_error"
        doc["checks"][0]["binary_sha256"] = None
        doc["checks"][0]["actual_cases"] = 0
        doc["checks"][0]["diagnostics"] = ["missing script"]
        doc["overall_status"] = "fail"

        self.assertFalse(evidence_v1.validate_evidence(doc).ok)
        struct_res = evidence_v1.validate_structure(doc, expected_sha=SHA40_A, allow_dirty=False)
        self.assertTrue(struct_res.ok, struct_res.errors)


class TestEvidenceV1HelpersAndCLI(unittest.TestCase):
    def test_source_digest_tracks_kova_c_m_and_ignores_build_outputs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ev-src-") as td:
            pkg = Path(td) / "pkg"
            (pkg / "src").mkdir(parents=True)
            (pkg / "kova-out" / "release").mkdir(parents=True)
            (pkg / "kova.toml").write_text('name = "pkg"\nversion = "0.1.0"\n', encoding="utf-8")
            (pkg / "src" / "main.kova").write_text("pub fn f() u32 { return 1 }\n", encoding="utf-8")
            (pkg / "c.h").write_text("int c_fn(void);\n", encoding="utf-8")
            (pkg / "shim.c").write_text("int c_fn(void) { return 1; }\n", encoding="utf-8")
            (pkg / "bridge.m").write_text("int m_fn(void) { return 2; }\n", encoding="utf-8")

            d1 = evidence_v1.compute_source_digest(pkg)
            self.assertRegex(d1, r"^[0-9a-f]{64}$")

            # Build outputs under kova-out/ MUST NOT change source_digest.
            (pkg / "kova-out" / "release" / "bin").write_bytes(b"\x00\x01\x02")
            d2 = evidence_v1.compute_source_digest(pkg)
            self.assertEqual(d1, d2)

            # Mutating .m, .c, c.h, or .kova MUST change source_digest.
            (pkg / "bridge.m").write_text("int m_fn(void) { return 3; }\n", encoding="utf-8")
            d3 = evidence_v1.compute_source_digest(pkg)
            self.assertNotEqual(d1, d3)

    def test_source_digest_binds_local_native_inputs_and_transitive_headers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ev-native-") as td:
            root = Path(td)
            pkg = root / "pkg"
            pkg.mkdir()
            (pkg / "kova.toml").write_text('name = "pkg"\nversion = "0.1.0"\n[c]\nsources = ["bridge.cpp"]\nlibs = ["fixture"]\n')
            (pkg / "bridge.cpp").write_text('#include "local.hpp"\n')
            (pkg / "local.hpp").write_text('#include "../external.h"\n')
            external = root / "external.h"
            external.write_text('#define BASE 1\n')
            archive = pkg / "libfixture.a"
            archive.write_bytes(b"first archive fixture")
            before = evidence_v1.compute_source_digest(pkg)
            for path, replacement in ((external, b"#define BASE 2\n"), (pkg / "local.hpp", b"#include \"../external.h\"\n// edit\n"), (pkg / "bridge.cpp", b"#include \"local.hpp\"\n// edit\n"), (archive, b"changed archive fixture")):
                path.write_bytes(replacement)
                after = evidence_v1.compute_source_digest(pkg)
                self.assertNotEqual(before, after, f"source change not represented: {path.name}")
                before = after
            self.assertTrue(evidence_v1.capture_source_receipt(pkg)["limitations"])

    def test_merge_accepts_compatible_reports_and_rejects_context_drift(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ev-merge-") as td:
            root = Path(td)
            a = make_valid_evidence()
            b = copy.deepcopy(a)
            for doc, idx in ((a, 0), (b, 1)):
                doc["checks"] = [doc["checks"][idx]]
                doc["required_checks"] = [doc["checks"][0]["id"]]
            pa, pb = root / "a.json", root / "b.json"
            pa.write_text(json.dumps(a))
            cli = [sys.executable, str(SCRIPTS_DIR / "evidence_v1.py"), "emit", "--merge", str(pa), "--merge", str(pb), "--validate"]
            pb.write_text(json.dumps(b))
            result = subprocess.run(cli, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(json.loads(result.stdout)["checks"]), 2)
            for field, update in (
                ("git_sha", SHA40_B), ("source_digest", SHA64_4),
                ("dirty", True), ("target", "linux-x86_64"),
                ("tool_digests", {**b["tool_digests"], "kova": SHA64_4}),
                ("cache_policy", {"no_cache_requested": True}),
                ("aq_reference_rev", SHA40_B),
            ):
                incompatible = copy.deepcopy(b)
                incompatible[field] = update
                pb.write_text(json.dumps(incompatible))
                result = subprocess.run(cli, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, field)
                self.assertIn("incompatible evidence merge context", result.stderr)

    def test_merge_retains_failed_diagnostics_and_verdict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ev-merge-failed-") as td:
            record = make_valid_evidence()
            record.update(overall_status="fail", validation_errors=["fixture input validation failed"])
            path = Path(td) / "failed.json"
            path.write_text(json.dumps(record))
            args = [sys.executable, str(SCRIPTS_DIR / "evidence_v1.py"), "emit", "--merge", str(path)]
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), record)
            result = subprocess.run([*args, "--validate"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            merged = json.loads(result.stdout)
            self.assertEqual(merged["overall_status"], "fail")
            self.assertIn(record["validation_errors"][0], merged["validation_errors"])

    def test_cli_validate_and_emit_merge_roundtrip(self) -> None:
        ev_cli = str(SCRIPTS_DIR / "evidence_v1.py")
        with tempfile.TemporaryDirectory(prefix="ev-cli-") as td:
            tmp = Path(td)
            pkg = tmp / "mini_pkg"
            (pkg / "src").mkdir(parents=True)
            (pkg / "kova.toml").write_text('name = "mini"\nversion = "0.1.0"\n', encoding="utf-8")
            (pkg / "src" / "a.kova").write_text("pub fn id(x: u32) u32 { return x }\n", encoding="utf-8")

            part1 = tmp / "part1.json"
            part2 = tmp / "part2.json"
            merged = tmp / "merged.json"

            chk1 = json.dumps(
                evidence_v1.make_check_record(
                    check_id="assurance_numeric_oracle",
                    status="pass",
                    duration_ms=12.3,
                    expected_cases=50,
                    actual_cases=50,
                    oracle="ieee754-fraction-oracle",
                    binary_sha256=SHA64_2,
                    requires_binary=True,
                )
            )
            chk2 = json.dumps(
                evidence_v1.make_check_record(
                    check_id="abi_manifest",
                    status="pass",
                    duration_ms=8.1,
                    expected_cases=5,
                    actual_cases=5,
                    oracle="abi-manifest",
                    binary_sha256=SHA64_3,
                    requires_binary=True,
                )
            )

            p1 = subprocess.run(
                [
                    sys.executable,
                    ev_cli,
                    "emit",
                    "--mode",
                    "assurance",
                    "--git-sha",
                    SHA40_A,
                    "--clean",
                    "--package",
                    str(pkg),
                    "--tool-version",
                    "kova=0.3.1",
                    "--tool-digest",
                    f"kova={SHA64_2}",
                    "--required-check",
                    "assurance_numeric_oracle",
                    "--check-json",
                    chk1,
                    "--out",
                    str(part1),
                    "--validate",
                    "--expected-sha",
                    SHA40_A,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)

            p2 = subprocess.run(
                [
                    sys.executable,
                    ev_cli,
                    "emit",
                    "--merge",
                    str(part1),
                    "--required-check",
                    "abi_manifest",
                    "--check-json",
                    chk2,
                    "--out",
                    str(merged),
                    "--validate",
                    "--expected-sha",
                    SHA40_A,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)

            pv = subprocess.run(
                [
                    sys.executable,
                    ev_cli,
                    "validate",
                    str(merged),
                    "--expected-sha",
                    SHA40_A,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(pv.returncode, 0, pv.stderr)
            self.assertIn("EVIDENCE VALID", pv.stdout)

            # Mutate dirty=true on disk -> strict validate fails, --allow-dirty passes.
            doc = json.loads(merged.read_text(encoding="utf-8"))
            doc["dirty"] = True
            part2.write_text(json.dumps(doc), encoding="utf-8")

            pv_dirty_fail = subprocess.run(
                [sys.executable, ev_cli, "validate", str(part2), "--expected-sha", SHA40_A],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertNotEqual(pv_dirty_fail.returncode, 0)

            pv_dirty_ok = subprocess.run(
                [
                    sys.executable,
                    ev_cli,
                    "validate",
                    str(part2),
                    "--expected-sha",
                    SHA40_A,
                    "--allow-dirty",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(pv_dirty_ok.returncode, 0, pv_dirty_ok.stderr)

            # Reject non-standard JSON NaN constant in CLI validate.
            nan_file = tmp / "nan.json"
            nan_file.write_text('{"schema": "kova-evidence-v1", "x": NaN}', encoding="utf-8")
            pv_nan = subprocess.run(
                [sys.executable, ev_cli, "validate", str(nan_file)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertNotEqual(pv_nan.returncode, 0)


if __name__ == "__main__":
    unittest.main()
