#!/usr/bin/env python3
"""Lightweight integration checks for the exact named-test batching wrapper.

Uses a controlled CLI stand-in to inspect the actual argv/evidence handling. The
separate test_quint_cached.sh suite exercises real Quint, including full model
runs and deliberately broken specifications.
"""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

WRAPPER = Path(__file__).resolve().with_name("quint-cached.sh")

FAKE_QUINT = r'''#!/usr/bin/env python3
import json
import os
import re
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
if args == ["--version"]:
    print(os.environ["FAKE_VERSION"])
    sys.exit(0)
cmd = args[0]
if cmd == "typecheck":
    sys.exit(0)
if cmd == "run":
    n = next(a.split("=", 1)[1] for a in args if a.startswith("--max-samples="))
    print(f"[ok] No violation found\n{n}/{n} samples")
    sys.exit(0)
assert cmd == "test", args
match = next(a.split("=", 1)[1] for a in args if a.startswith("--match="))
out = Path(next(a.split("=", 1)[1] for a in args if a.startswith("--out=")))
# Quint uses a regex search and returns names in declaration order, not the
# requested order. Include near matches to detect missing anchors/escaping.
names = json.loads(os.environ["FAKE_NAMES"])
passed = [n for n in names if re.search(match, n)]
doc = {"stage": "testing", "passed": passed, "failed": [], "ignored": []}
mode = os.environ.get("FAKE_RESULT", "ok")
if mode == "missing":
    doc["passed"] = passed[:-1]
elif mode == "extra":
    doc["passed"] = passed + ["unexpected"]
elif mode == "duplicate":
    doc["passed"] = passed + passed[:1]
elif mode == "failed":
    doc["failed"] = ["failedCase"]
elif mode == "errors":
    doc["errors"] = ["inconsistent error receipt"]
elif mode == "ignored":
    doc["ignored"] = ["ignoredCase"]
elif mode == "ignored_log":
    print("\x1b[33m  1 ignored\x1b[0m")
elif mode == "bad_stage":
    doc["stage"] = "typechecking"
elif mode == "bad_lists":
    doc["failed"] = {}
elif mode == "missing_field":
    del doc["ignored"]
elif mode == "nonstring":
    doc["passed"] = [42]
elif mode == "empty":
    doc["passed"] = []
elif mode == "no_file":
    sys.exit(0)
elif mode == "bad_json":
    out.write_text("{not valid JSON")
    sys.exit(0)
if not passed:
    doc["errors"] = ["no tests selected"]
out.write_text(json.dumps(doc))
if mode == "nonzero":
    sys.exit(7)
'''


class WrapperBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="quint-batch-tests.")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fake = self.root / "quint"
        self.fake.write_text(FAKE_QUINT, encoding="utf-8")
        self.fake.chmod(0o700)
        self.calls_path = self.root / "calls.jsonl"
        self.env = os.environ.copy()
        self.env.pop("QUINT_N_THREADS", None)
        self.env.update(
            QUINT_BIN=str(self.fake),
            KPROVE_CACHE_DIR=str(self.root / "cache"),
            FAKE_CALLS=str(self.calls_path),
            FAKE_VERSION="0.35.0",
            FAKE_NAMES=json.dumps([
                "beta", "alpha", "alpha_tail", "prefix_alpha", "a.b[1]",
                "axb1", "a.b[1]x", "gamma", "delta",
            ]),
        )
        self.spec = self.write_spec("test_model")

    def write_spec(self, name):
        path = self.root / (name + ".qnt")
        path.write_text(f"module {name} {{\n  val all_invariants = true\n}}\n", encoding="utf-8")
        return path

    def run_wrapper(self, args, **extra_env):
        self.calls_path.unlink(missing_ok=True)
        completed = subprocess.run(
            ["bash", str(WRAPPER), *args], env={**self.env, **extra_env},
            capture_output=True, text=True, timeout=30,
        )
        calls = [json.loads(line) for line in self.calls_path.read_text().splitlines()] if self.calls_path.exists() else []
        return completed, calls

    def assert_ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("QUINT ", result.stdout)

    def assert_not_cached(self):
        self.assertFalse(list((self.root / "cache" / "quint" / "entries").glob("*.ok")))

    def assert_failed(self, result, diagnostic=None):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotRegex(result.stdout, r"^QUINT (?:RUN|CACHED) ")
        self.assert_not_cached()
        if diagnostic:
            self.assertIn(diagnostic, result.stderr)

    def test_batch_per_manifest_spec_and_preserve_budget_seed_and_typecheck(self):
        spec2 = self.write_spec("other_model")
        manifest = self.root / "manifest.tsv"
        manifest.write_text(
            f"{self.spec.name}\tall_invariants\talpha,beta,a.b[1]\t2000\t20\n"
            f"{spec2.name}\tall_invariants\tgamma,delta\t2000\t25\n", encoding="utf-8",
        )
        result, calls = self.run_wrapper([f"--manifest={manifest}", "--no-cache", "--seed=42"])
        self.assert_ok(result)
        self.assertEqual(len(result.stdout.splitlines()), 2)
        self.assertTrue(all("seed=0x2a" in line and "[no-cache]" in line for line in result.stdout.splitlines()))
        self.assertEqual([c[0] for c in calls], ["--version", "typecheck", "run", "test"] * 2)
        tests = [c for c in calls if c[0] == "test"]
        self.assertIn(r"--match=^(?:alpha|beta|a\.b\[1\])$", tests[0])
        self.assertIn("--match=^(?:gamma|delta)$", tests[1])
        for c in tests:
            self.assertIn("--max-samples=2000", c)
            self.assertIn("--seed=0x2a", c)
        runs = [c for c in calls if c[0] == "run"]
        self.assertIn("--max-steps=20", runs[0])
        self.assertIn("--max-steps=25", runs[1])
        for c in runs:
            self.assertIn("--max-samples=2000", c)
            self.assertIn("--seed=0x2a", c)
        self.assert_not_cached()

    def test_audited_rust_explicit_and_unverified_backend_fallback(self):
        for version, backend, expected_count in (
            ("0.35.0", "rust", 1),
            ("0.35.0", "typescript", 2),
            ("0.35.0", "unknown", 2),
            ("0.36.0", "rust", 2),
            ("unknown", None, 2),
        ):
            with self.subTest(version=version, backend=backend):
                args = ["--no-cache", "--test=alpha", "--test=beta", "--seed=0x2a", "--max-samples=2000"]
                if backend:
                    args.append(f"--backend={backend}")
                result, calls = self.run_wrapper([*args, str(self.spec)], FAKE_VERSION=version)
                self.assert_ok(result)
                tests = [c for c in calls if c[0] == "test"]
                self.assertEqual(len(tests), expected_count)
                if expected_count == 2:
                    self.assertIn("--match=^alpha$", tests[0])
                    self.assertIn("--match=^beta$", tests[1])
                for c in tests:
                    self.assertIn("--seed=0x2a", c)
                    self.assertIn("--max-samples=2000", c)
                    if backend:
                        self.assertIn(f"--backend={backend}", c)

    def test_exact_results_fail_closed_on_unexpected_or_partial_receipts(self):
        for mode, diagnostic in (
            ("missing", "expected exact tests"),
            ("extra", "expected exact tests"),
            ("duplicate", "duplicate passing test names"),
            ("failed", "failed test(s)"),
            ("errors", "reported errors"),
            ("ignored", "ignored test(s)"),
            ("ignored_log", "ignored test(s)"),
            ("bad_stage", "stage='testing'"),
            ("bad_lists", "malformed passed/failed/ignored"),
            ("missing_field", "malformed passed/failed/ignored"),
            ("nonstring", "malformed passed/failed/ignored"),
            ("empty", "zero passing tests"),
            ("no_file", "stage='testing'"),
            ("bad_json", "failed to parse"),
            ("nonzero", None),
        ):
            with self.subTest(mode=mode):
                result, calls = self.run_wrapper([
                    "--seed=42", "--test=alpha", "--test=beta", str(self.spec),
                ], FAKE_RESULT=mode)
                self.assert_failed(result, diagnostic)
                self.assertEqual(sum(c[0] == "test" for c in calls), 1)

    def test_missing_and_duplicate_requested_names_fail_before_cache(self):
        result, calls = self.run_wrapper(["--test=alpha", "--test=does_not_exist", "--seed=42", str(self.spec)])
        self.assert_failed(result, "expected exact tests")
        self.assertEqual(sum(c[0] == "test" for c in calls), 1)
        for version in ("0.35.0", "unknown"):
            with self.subTest(version=version):
                result, calls = self.run_wrapper(["--test=alpha", "--test=alpha", "--seed=42", str(self.spec)], FAKE_VERSION=version)
                self.assert_failed(result, "duplicate or empty named-test inventory")
                self.assertEqual(calls, [["--version"]])
        # A multiline name must not alias the newline-delimited cache key
        # of two valid named tests, even when it would otherwise hit cache.
        valid, _ = self.run_wrapper(["--test=alpha", "--test=beta", "--seed=42", str(self.spec)])
        self.assert_ok(valid)
        invalid, calls = self.run_wrapper(["--test=alpha\nbeta", "--seed=42", str(self.spec)])
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("named test must be a single line", invalid.stderr)
        self.assertEqual(calls, [["--version"]])

    def test_additional_regex_match_is_an_independent_invocation(self):
        result, calls = self.run_wrapper(["--no-cache", "--test=alpha", "--test=beta", "--test-match=^gamma$", str(self.spec)])
        self.assert_ok(result)
        matches = [next(a for a in c if a.startswith("--match=")) for c in calls if c[0] == "test"]
        self.assertEqual(matches, ["--match=^(?:alpha|beta)$", "--match=^gamma$"])

    def test_fresh_random_seeds_explicit_cache_and_no_cache_remain_distinct(self):
        base_args = ["--test=alpha", "--test=beta", str(self.spec)]
        result, calls = self.run_wrapper(["--seed=42", *base_args])
        self.assert_ok(result)
        self.assertTrue(result.stdout.startswith("QUINT RUN "))
        self.assertEqual(sum(c[0] == "test" for c in calls), 1)
        entry = list((self.root / "cache" / "quint" / "entries").glob("*.ok"))
        self.assertEqual(len(entry), 1)
        self.assertIn("schema=quint-cache-v4\n", entry[0].read_text())
        result, calls = self.run_wrapper(["--seed=0x2a", *base_args])
        self.assert_ok(result)
        self.assertTrue(result.stdout.startswith("QUINT CACHED "))
        self.assertEqual(calls, [["--version"]])
        result, calls = self.run_wrapper(["--seed=42", "--no-cache", *base_args])
        self.assert_ok(result)
        self.assertTrue(result.stdout.startswith("QUINT RUN "))
        self.assertIn("[no-cache]", result.stdout)
        self.assertEqual(sum(c[0] == "test" for c in calls), 1)
        self.assertEqual(list((self.root / "cache" / "quint" / "entries").glob("*.ok")), entry)
        seeds = []
        for _ in range(2):
            result, calls = self.run_wrapper(base_args)
            self.assert_ok(result)
            self.assertTrue(result.stdout.startswith("QUINT RUN "))
            seed = re.search(r"seed=(0x[0-9a-f]+)", result.stdout).group(1)
            self.assertIn(f"--seed={seed}", next(c for c in calls if c[0] == "test"))
            seeds.append(seed)
        self.assertNotEqual(*seeds)


if __name__ == "__main__":
    unittest.main(verbosity=2)
