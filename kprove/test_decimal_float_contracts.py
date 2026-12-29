#!/usr/bin/env python3
"""PRE-01: independent native-width decimal contract regression (Z3+cvc5).

Pass fresh tools with --kprove/--kova, optionally compare the v9 verifier with
--baseline. Native witnesses are hand-written, not produced by --emit-tests.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


# Directly above the midpoint between f32 1.0 and next-up. Parsing through an
# already rounded binary64 loses the sign of this tiny offset and gives 1.0.
MIDPOINT = "1.000000059604644775390625"
ABOVE_MIDPOINT = MIDPOINT + "00000000000000000001"
NEXT_F32 = "1.00000011920928955078125"
EXACT_F64_TENTH = "0.1000000000000000055511151231257827021181583404541015625"
MAX_F32 = "340282346638528859811704183484516925440.0"
# Exact 2^-150, halfway to the smallest f32 subnormal; the tiny next digit
# forces round-to-nearest to select the subnormal (not the even zero).
HALF_SUB = "0." + str(5**150).zfill(150)
ABOVE_HALF_SUB = HALF_SUB + "1"
MIN_SUB = "0." + str(5**149).zfill(149)


def fixtures():
    src, native, expected, names = [], ['import std::testing\nimport std::math\n'], {}, []

    def fn(name, ret, clauses, body, witness, status="proved", kind="ok", params=""):
        src.extend(f"//@ {line}\n" for line in clauses)
        src.append(f"pub fn {name}({params}) {ret} {{\n    {body}\n}}\n\n")
        expected[name] = (status, kind)
        names.append(name)
        native.append(f'test "{name}" {{\n    {witness}\n}}\n')

    fn("decimal64", "f64", [f"ensures result == {EXACT_F64_TENTH}", "ensures result == 0.1"],
       "return 0.1", "testing::expect(f64.to_bits(decimal64()) == 0x3fb999999999999a)")
    fn("decimal32", "f32", ["ensures result == 0.1", "ensures 0.100000001 == result"],
       "return 0.1", "testing::expect(f32.to_bits(decimal32()) == 0x3dcccccd)")
    fn("optional32", "?f32", ["ensures result == 0.1", "ensures 0.1 == result"],
       "return 0.1", "let x: ?f32 = optional32()\n    testing::expect(x != null)\n    if x != null { testing::expect(f32.to_bits(x) == 0x3dcccccd) }")
    fn("optional64", "?f64", ["ensures result == -0.1", "ensures -0.1 == result"],
       "return -0.1", "let x: ?f64 = optional64()\n    testing::expect(x != null)\n    if x != null { testing::expect(f64.to_bits(x) == 0xbfb999999999999a) }")
    fn("null32", "?f32", ["ensures result != 0.1", "ensures 0.1 != result"],
       "return null", "testing::expect(null32() == null)")
    fn("f32_midpoint_even", "f32", [f"ensures result == {MIDPOINT}"],
       "return 1.0", "testing::expect(f32.to_bits(f32_midpoint_even()) == 0x3f800000)")
    fn("f32_midpoint_above", "f32", [f"ensures result == {ABOVE_MIDPOINT}", "ensures result > 1.0"],
       f"return {NEXT_F32}", "testing::expect(f32.to_bits(f32_midpoint_above()) == 0x3f800001)")
    fn("f32_max_decimal", "f32", [f"ensures result == {MAX_F32}"],
       "return f32.MAX", "testing::expect(f32.to_bits(f32_max_decimal()) == 0x7f7fffff)")
    fn("f32_underflow_tie", "f32", [f"ensures result == {HALF_SUB}"],
       "return 0.0", "testing::expect(f32.to_bits(f32_underflow_tie()) == 0x00000000)")
    fn("f32_subnormal_above", "f32", [f"ensures result == {ABOVE_HALF_SUB}"],
       f"return {MIN_SUB}", "testing::expect(f32.to_bits(f32_subnormal_above()) == 0x00000001)")
    # Multiplication by two is exact at this magnitude. Exercise contextual
    # literal-only arithmetic without requiring the separate ULP arithmetic model.
    fn("f32_inline", "f32", ["ensures result == -(0.1 * 2.0)"],
       "return -0.2", "testing::expect(f32.to_bits(f32_inline()) == 0xbe4ccccd)")
    fn("f64_inline", "f64", ["ensures (0.1 * 2.0) == result"],
       "return 0.2", "testing::expect(f64.to_bits(f64_inline()) == 0x3fc999999999999a)")
    # Helper formals, rather than comparison peers, determine the literal width.
    src.append("//@ ensures result == x || (result.is_nan() && x.is_nan())\npub fn identity32(x: f32) f32 { return x }\n\n")
    expected["identity32"] = ("proved", "ok")
    fn("helper32", "f32", ["ensures result == identity32(0.1 * 2.0)"],
       "return 0.2", "testing::expect(f32.to_bits(helper32()) == 0x3e4ccccd)")
    fn("zero", "f64", ["ensures result == 0.0 && result == -0.0"],
       "return -0.0", "testing::expect(zero() == 0.0)")
    fn("infinite", "f64", ["ensures result.is_infinite() && result < 0.1"],
       "return -f64.INF", "testing::expect(infinite() == -f64.INF)")
    fn("nan32", "f32", ["ensures result.is_nan() && result != 0.1 && !(result >= 0.1)"],
       "return f32.NAN", "testing::expect(math::is_nan(nan32()))")
    fn("bad_decimal64", "?f64", ["ensures result != 0.1"],
       "return 0.1", "let x: ?f64 = bad_decimal64()\n    testing::expect(x != null)\n    if x != null { testing::expect(x == 0.1) }", "refuted", "ensures")
    fn("bad_decimal32", "f32", ["ensures 0.1 != result"],
       "return 0.1", "testing::expect(bad_decimal32() == 0.1)", "refuted", "ensures")
    fn("bad_order32", "f32", ["ensures result < 0.100000001"],
       "return 0.1", "testing::expect(!(bad_order32() < 0.100000001))", "refuted", "ensures")
    fn("bad_decimal64_distinct", "f64", ["ensures result == 0.10000000000000006"],
       "return 0.1", "testing::expect(bad_decimal64_distinct() != 0.10000000000000006)", "refuted", "ensures")
    # Both f32 and f64 counterexamples: independently typed native operations
    # round each intermediate, unlike a sum of exact Real representations.
    fn("bad_f32_rounded_sum", "f32", ["ensures result != (0.1 + 0.9)"],
       "return 1.0", "let a: f32 = 0.1\n    let b: f32 = 0.9\n    testing::expect(f32.to_bits(a + b) == 0x3f800000)\n    testing::expect(bad_f32_rounded_sum() == a + b)", "refuted", "ensures")
    fn("bad_f64_rounded_sum", "f64", ["ensures result != (0.1 + 0.2)"],
       "return 0.30000000000000004", "let a: f64 = 0.1\n    let b: f64 = 0.2\n    testing::expect(f64.to_bits(a + b) == 0x3fd3333333333334)\n    testing::expect(bad_f64_rounded_sum() == a + b)", "refuted", "ensures")
    fn("f32_nested_rounding", "f32", ["ensures result == (0.1 + 0.9) - 1.0"],
       "return 0.0", "let a: f32 = 0.1\n    let b: f32 = 0.9\n    testing::expect(f32_nested_rounding() == (a + b) - 1.0)")
    fn("f32_sub_rounding", "f32", ["ensures result == (0.3 - 0.2)"],
       "return 0.10000000894069671630859375", "let a: f32 = 0.3\n    let b: f32 = 0.2\n    testing::expect(f32.to_bits(a - b) == 0x3dccccce)\n    testing::expect(f32_sub_rounding() == a - b)")
    fn("f32_mul_rounding", "f32", ["ensures result == (0.1 * 0.1)"],
       "return 0.010000000707805156707763671875", "let a: f32 = 0.1\n    testing::expect(f32.to_bits(a * a) == 0x3c23d70b)\n    testing::expect(f32_mul_rounding() == a * a)")
    fn("f32_div_rounding", "f32", ["ensures result == (0.3 / 0.1)"],
       "return 3.0", "let a: f32 = 0.3\n    let b: f32 = 0.1\n    testing::expect(f32_div_rounding() == a / b)")
    fn("f32_overflow_tree", "f32", [f"ensures result == ({MAX_F32} * 2.0)"],
       "return f32.INF", "let a: f32 = f32.MAX\n    let b: f32 = 2.0\n    testing::expect(f32_overflow_tree() == a * b)")
    fn("f64_negative_zero_tree", "f64", ["ensures result == (1.0 / -0.0)"],
       "return -f64.INF", "let a: f64 = 1.0\n    let b: f64 = -0.0\n    testing::expect(f64_negative_zero_tree() == a / b)")
    fn("f64_nan_tree", "f64", ["ensures result == (0.0 / 0.0)"],
       "return f64.NAN", "let a: f64 = 0.0\n    let b: f64 = 0.0\n    testing::expect(math::is_nan(a / b))\n    testing::expect(!(f64_nan_tree() == a / b))", "refuted", "ensures")
    fn("f32_underflow_tree", "f32", [f"ensures result == ({MIN_SUB} / 2.0)"],
       "return 0.0", f"let a: f32 = {MIN_SUB}\n    let b: f32 = 2.0\n    testing::expect(f32_underflow_tree() == a / b)")
    # Dynamic operations remain a separate proof-model boundary. A candidate
    # that cannot establish native-rounding consistency must not certify them.
    fn("bad_dynamic_contract", "f32", ["requires x == 0.1", "ensures result != (x + 0.9)"],
       "if x == 0.1 { return 1.0 }\n    return 0.0", "let x: f32 = 0.1\n    let y: f32 = 0.9\n    testing::expect(bad_dynamic_contract(x) == x + y)", "unsupported", "float-rounding-model", params="x: f32")
    fn("bad_dynamic_body", "f32", ["requires x == 0.1", "ensures result != 1.0"],
       "return x + 0.9", "testing::expect(bad_dynamic_body(0.1) == 1.0)", "unsupported", "float-rounding-model", params="x: f32")
    fn("exact_dynamic_identity", "f32", ["requires x == 0.1", "ensures result == x"],
       "return x + 0.0", "testing::expect(exact_dynamic_identity(0.1) == 0.1)", params="x: f32")
    fn("exact_dynamic_dyadic", "f32", ["requires x == 0.5", "ensures result == x + 0.5"],
       "return x + 0.5", "testing::expect(exact_dynamic_dyadic(0.5) == 1.0)", params="x: f32")
    fn("exact_dynamic_saturation", "f32", ["requires x == f32.MAX && y == 1000000000000000000000000000000.0", "ensures result == f32.MAX"],
       "return x + y", "testing::expect(exact_dynamic_saturation(f32.MAX, 1000000000000000000000000000000.0) == f32.MAX)", params="x: f32, y: f32")
    fn("remainder_control", "i64", ["ensures result == 0"],
       "let a: i64 = i64.MIN\n    return a % -1", "testing::expect(remainder_control() == 0)")
    return "".join(src), "\n".join(native), expected, names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kova", default=os.environ.get("KOVA_BIN", "kova"))
    parser.add_argument("--kprove", default=os.environ.get("KPROVE_BIN", str(Path(__file__).parent / "kova-out/release/kprove")))
    parser.add_argument("--baseline")
    args = parser.parse_args()

    def executable(name):
        result = shutil.which(name)
        if result is None:
            parser.error(f"not an executable: {name}")
        return str(Path(result).resolve())

    kova, kprove = executable(args.kova), executable(args.kprove)
    baseline = executable(args.baseline) if args.baseline else None
    outcomes = []

    def require(condition, detail):
        if not condition:
            raise AssertionError(detail)

    def check(label, run):
        try:
            print(f"PASS [{label}] {run()}", flush=True)
            outcomes.append(True)
        except Exception as exc:
            print(f"FAIL [{label}] {exc}", flush=True)
            outcomes.append(False)

    with tempfile.TemporaryDirectory(prefix="kprove_decimal_contracts_") as td:
        root = Path(td)
        pkg = root / "runtime"
        (pkg / "src").mkdir(parents=True)
        (pkg / "kova.toml").write_text('name = "decimal_contracts"\nversion = "0.1.0"\n')
        source, native, expected, names = fixtures()
        require(len(expected) == 37 and len(names) == len(set(names)) == 36, "fixture inventory changed")
        module = pkg / "src/decimal.kova"
        module.write_text(source)
        (pkg / "src/decimal.test.kova").write_text(native)
        env = {**os.environ, "KPROVE_CACHE_DIR": str(root / "cache")}

        def run(cmd, cwd=None):
            return subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=120)

        def verify(exe, path, fresh=True, cert=None):
            cmd = [exe, "--json", "--solver=both", "--timeout=10"]
            if fresh:
                cmd.append("--no-cache")
            if cert:
                cmd.append(f"--emit-proof-cert={cert}")
            p = run(cmd + [str(path)])
            doc = json.loads(p.stdout)
            require(doc.get("mode") == "verify" and doc.get("exit_code") == p.returncode, doc)
            require(doc["summary"]["solver"] == "both", doc)
            require(fresh is False or (doc["stats"]["fn_cache_hits"] == doc["stats"]["vc_cache_hits"] == 0), doc["stats"])
            return p, doc

        def verdicts(doc):
            rows = doc["results"]
            actual = {r["function"]: (r["status"], r["vc_kind"]) for r in rows}
            require(len(rows) == len(actual), rows)
            return actual

        def verify_all():
            p, doc = verify(kprove, module)
            actual = verdicts(doc)
            # kprove's worse_code ranks refuted (1) before unsupported (3).
            # This mixed fixture intentionally contains both verdict classes.
            require(p.returncode == 1, f"unexpected mixed-verdict exit {p.returncode}")
            require(actual == expected, {name: (expected.get(name), actual.get(name)) for name in set(actual) | set(expected) if expected.get(name) != actual.get(name)})
            require(doc["stats"]["solver_runs"] > 0, doc["stats"])
            return f"{len(actual)}/37 both-solver expected verdicts"

        def native_check(mode):
            p = run([kova, "test", f"--{mode}", "--no-cache"], cwd=pkg)
            rows = re.findall(r'^(pass|cached|FAIL)\s+.+? "([^"\n]+)"\s*$', p.stdout, re.MULTILINE)
            require(p.returncode == 0 and len(rows) == len(names) and set(rows) == {("pass", name) for name in names}, p.stdout + p.stderr)
            return f"{len(rows)}/36 native witnesses"

        def fail_closed():
            path = root / "missing_width.kova"
            path.write_text("//@ ensures 0.1 != 0.100000001\npub fn ambiguous() bool { return true }\n"
                            "//@ ensures result != " + "9" * 40 + ".0\npub fn literal_overflow() f32 { return 0.0 }\n")
            p, doc = verify(kprove, path)
            require(p.returncode == 4 and len(doc["results"]) == 2, doc)
            result = {r["function"]: r for r in doc["results"]}
            require(result["ambiguous"]["status"] == "error" and "no typed f32/f64 peer" in result["ambiguous"]["detail"], result)
            require(result["literal_overflow"]["status"] == "error" and "does not fit" in result["literal_overflow"]["detail"], result)
            return "missing precision and overflow rejected"

        def keys(exe, path):
            p = run([exe, "--json", "--dump-fn-keys", "--solver=both", str(path)])
            require(p.returncode == 0, p.stdout + p.stderr)
            rows = json.loads(p.stdout)
            if isinstance(rows, dict):
                rows = rows["entries"]
            require(len(rows) == 1, rows)
            row = rows[0]
            require(hashlib.sha256(row["preimage"].encode()).hexdigest() == row["key"], row)
            return row

        def cache_and_cert():
            path = root / "bad_decimal64.kova"
            path.write_text("//@ ensures result != 0.1\npub fn bad_decimal64() ?f64 { return 0.1 }\n")
            new = keys(kprove, path)
            require(new["preimage"].splitlines()[1] == "PROVER:direct-vir-v10", new["preimage"][:100])
            if baseline:
                old = keys(baseline, path)
                require(old["preimage"].splitlines()[1] == "PROVER:direct-vir-v9", old["preimage"][:100])
                require(old["preimage"].replace("PROVER:direct-vir-v9\n", "PROVER:direct-vir-v10\n", 1) == new["preimage"] and old["key"] != new["key"], "incorrect proof-key separation")
                p, doc = verify(baseline, path, fresh=False)
                require(p.returncode == 0 and verdicts(doc) == {"bad_decimal64": ("proved", "ok")}, doc)
                p, doc = verify(baseline, path, fresh=False)
                require(doc["stats"]["fn_cache_hits"] == 1, doc["stats"])
            cert = root / "candidate.kproof"
            p, doc = verify(kprove, path, fresh=False, cert=cert)
            require(p.returncode == 1 and verdicts(doc) == {"bad_decimal64": ("refuted", "ensures")}, doc)
            require(doc["stats"]["fn_cache_hits"] == 0 and doc["stats"]["solver_runs"] > 0, doc["stats"])
            # Some emitters write an empty valid v4 certificate. It must not contain
            # the refuted function under any circumstance.
            require(not cert.exists() or "\tbad_decimal64\t" not in cert.read_text(), "refuted function certified")
            return "v10 key separates stale proof; false postcondition cannot certify"

        check("both-solvers", verify_all)
        check("native-sanitize", lambda: native_check("sanitize"))
        check("native-release", lambda: native_check("release"))
        check("fail-closed", fail_closed)
        check("cache-and-certificate", cache_and_cert)
    print(f"{sum(outcomes)}/{len(outcomes)} groups passed")
    return 0 if all(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
