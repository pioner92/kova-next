#!/usr/bin/env python3
"""Signed remainder MIN%-1 parity; preserve division overflow and both zero guards.

Usage: python3 kprove/test_signed_remainder.py --kprove /path/to/fresh/kprove
Optional --baseline verifies the prior false red, cross-version cache isolation,
and proof/size comparisons against a freshly built previous verifier.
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
import time

WIDTHS = ("i8", "i16", "i32", "i64", "isize")  # The host Kova integer model uses 64-bit isize.
SOLVERS = ("z3", "cvc5", "both")


def fixtures():
    source, native, expected, controls, certs = [], [], {}, [], []
    native.append('''import std
import std::env
import std::testing

fn runtime_minus_one(io: std::Io) i64 {
    let operand: ?String = env::get("KPROVE_SIGNED_REM_RUNTIME", io)
    if operand != null && operand == "minus-one" {
        return -1
    }
    panic("missing runtime operand")
}
''')
    names = []

    def fn(name, typ, op, clauses, verdict, kind):
        block = "".join(f"//@ {line}\n" for line in clauses)
        block += f"pub fn {name}(a: {typ}, b: {typ}) {typ} {{\n    return a {op} b\n}}\n\n"
        source.append(block)
        expected[name] = (verdict, kind)
        return block

    def test(name, body, panic=None):
        names.append(name)
        suffix = f' panics "{panic}"' if panic else ""
        native.append(f'test "{name}" (io: std::Io){suffix} {{\n{body}\n}}\n')

    for typ in WIDTHS:
        rem, div = f"rem_guarded_{typ}", f"div_guarded_{typ}"
        fn(rem, typ, "%", ["requires b != 0",
            f"ensures a == {typ}.MIN && b == -1 ==> result == 0",
            "ensures a == -7 && b == 2 ==> result == -1",
            "ensures a == -7 && b == -2 ==> result == -1",
            "ensures a == 7 && b == -2 ==> result == 1"], "proved", "ok")
        controls.append(fn(div, typ, "/", [f"requires b != 0 && !(a == {typ}.MIN && b == -1)",
            "ensures a == -7 && b == 2 ==> result == -3"], "proved", "ok"))
        fn(f"rem_zero_{typ}", typ, "%", ["requires a == 5 && b == 0", "ensures true"], "refuted", "div-zero")
        fn(f"div_zero_{typ}", typ, "/", ["requires a == 5 && b == 0", "ensures true"], "refuted", "div-zero")
        fn(f"div_overflow_{typ}", typ, "/", [f"requires a == {typ}.MIN && b == -1", "ensures true"], "refuted", "div-overflow")
        certs.append(f"//@ ensures result == 0\npub fn rem_minus_one_{typ}(a: {typ}) {typ} {{\n    return a % -1\n}}\n\n")

        test(f"{typ}_remainder_values", f'''    let n: {typ} = {typ}(runtime_minus_one(io))
    testing::expect(n == -1)
    testing::expect({rem}({typ}.MIN, n) == 0)
    testing::expect({rem}(-7, -n * 2) == -1)
    testing::expect({rem}(-7, n * 2) == -1)
    testing::expect({rem}(7, n * 2) == 1)
    testing::expect({div}(-7, -n * 2) == -3)''')
        test(f"{typ}_remainder_zero", f'''    let b: {typ} = {typ}(runtime_minus_one(io) + 1)
    rem_zero_{typ}(5, b)''', "division by zero")
        test(f"{typ}_division_zero", f'''    let b: {typ} = {typ}(runtime_minus_one(io) + 1)
    div_zero_{typ}(5, b)''', "division by zero")
        test(f"{typ}_division_overflow", f'''    let b: {typ} = {typ}(runtime_minus_one(io))
    div_overflow_{typ}({typ}.MIN, b)''', "integer overflow")

    # Unsigned controls ensure the shared divisor check is untouched for both ops.
    typ = "u64"
    fn("rem_guarded_u64", typ, "%", ["requires b != 0", "ensures a == 7 && b == 2 ==> result == 1"], "proved", "ok")
    controls.append(fn("div_guarded_u64", typ, "/", ["requires b != 0", "ensures a == 7 && b == 2 ==> result == 3"], "proved", "ok"))
    for op, name in (("%", "rem_zero_u64"), ("/", "div_zero_u64")):
        fn(name, typ, op, ["requires a == 5 && b == 0", "ensures true"], "refuted", "div-zero")
    test("u64_values", '''    let b: u64 = u64(-runtime_minus_one(io) * 2)
    testing::expect(rem_guarded_u64(7, b) == 1)
    testing::expect(div_guarded_u64(7, b) == 3)''')
    for kind in ("rem", "div"):
        test(f"u64_{kind}_zero", f'''    let b: u64 = u64(runtime_minus_one(io) + 1)
    {kind}_zero_u64(5, b)''', "division by zero")
    return "".join(source), "\n".join(native), expected, names, "".join(controls), "".join(certs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kova", default=os.environ.get("KOVA_BIN", "kova"))
    parser.add_argument("--kprove", default=os.environ.get("KPROVE_BIN", str(Path(__file__).parent / "kova-out/release/kprove")))
    parser.add_argument("--baseline")
    args = parser.parse_args()

    def binary(name):
        path = shutil.which(name)
        if path is None:
            parser.error(f"not an executable: {name}")
        return str(Path(path).resolve())

    kova, kprove = binary(args.kova), binary(args.kprove)
    baseline = binary(args.baseline) if args.baseline else None
    outcomes = []

    def check(label, fn):
        try:
            detail = fn()
            print(f"PASS [{label}] {detail or ''}", flush=True)
            outcomes.append(True)
        except Exception as exc:
            print(f"FAIL [{label}] {exc}", flush=True)
            outcomes.append(False)

    def require(condition, detail):
        if not condition:
            raise AssertionError(detail)

    with tempfile.TemporaryDirectory(prefix="kprove_signed_remainder_") as td:
        root = Path(td)
        pkg = root / "runtime"
        (pkg / "src").mkdir(parents=True)
        (pkg / "kova.toml").write_text('name = "signed_remainder"\nversion = "0.1.0"\n')
        source, native, expected, names, control, cert_source = fixtures()
        require(len(expected) == 29 and len(names) == len(set(names)) == 23, "fixed fixture inventory changed")
        module = pkg / "src/remainder.kova"
        module.write_text(source)
        (pkg / "src/remainder.test.kova").write_text(native)
        control_file, cert_file = root / "safe_div.kova", root / "cert_rem.kova"
        control_file.write_text(control)
        cert_file.write_text(cert_source)
        env = {**os.environ, "KPROVE_SIGNED_REM_RUNTIME": "minus-one", "KPROVE_CACHE_DIR": str(root / "cache")}

        def run(cmd, cwd=None):
            t = time.perf_counter()
            proc = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=120)
            return proc, (time.perf_counter() - t) * 1000

        def verify(exe, solver, file=module, cache=False, cert=None):
            cmd = [exe, "--json", f"--solver={solver}", "--timeout=10"]
            if not cache:
                cmd.append("--no-cache")
            if cert:
                cmd.append(f"--emit-proof-cert={cert}")
            proc, elapsed = run(cmd + [str(file)])
            try:
                doc = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                raise AssertionError(f"invalid solver JSON rc={proc.returncode}: {proc.stdout[-1000:]} {proc.stderr[-1000:]}") from exc
            require(proc.returncode == doc.get("exit_code") and doc.get("mode") == "verify", doc)
            require(doc.get("summary", {}).get("solver") == solver, doc)
            return proc, doc, elapsed

        def validate(proc, doc, want, fresh=True):
            results = doc.get("results", [])
            actual = {row["function"]: (row["status"], row["vc_kind"]) for row in results}
            require(len(results) == len(actual) == len(want), f"inventory differs: {len(results)} vs {len(want)}")
            require(actual == want, {name: (want.get(name), actual.get(name)) for name in set(want) | set(actual) if want.get(name) != actual.get(name)})
            nproved = sum(status == "proved" for status, _ in want.values())
            nrefuted = len(want) - nproved
            summary, stats = doc["summary"], doc["stats"]
            require((summary["smt_proved"], summary["refuted"], summary["unsupported"], summary["unknown"], summary["error"]) == (nproved, nrefuted, 0, 0, 0), summary)
            require(proc.returncode == (1 if nrefuted else 0), proc.returncode)
            if fresh:
                require(stats["fn_cache_hits"] == stats["vc_cache_hits"] == 0 and stats["solver_runs"] > 0, stats)
            return f"proved={nproved}, refuted={nrefuted}, VCs={summary['vcs_total']}, solver_runs={stats['solver_runs']}"

        def native_check(mode):
            proc, elapsed = run([kova, "test", f"--{mode}", "--no-cache"], cwd=pkg)
            text = proc.stdout + "\n" + proc.stderr
            rows = re.findall(r'^(pass|cached|FAIL)\s+.+? "([^"\n]+)"\s*$', proc.stdout, re.MULTILINE)
            require(proc.returncode == 0 and len(rows) == len(names) and set(rows) == {("pass", name) for name in names}, text[-5000:])
            require(re.search(r"23\s+passed,\s+0\s+failed", text), text[-1000:])
            return f"23/23 fresh (15 expected signed panics + 2 unsigned zero panics), {elapsed:.1f} ms"

        for mode in ("sanitize", "release"):
            check(f"native-{mode}", lambda mode=mode: native_check(mode))

        old_expected = dict(expected)
        for typ in WIDTHS:
            old_expected[f"rem_guarded_{typ}"] = ("refuted", "div-overflow")

        def solver_check(exe, solver, want):
            proc, doc, elapsed = verify(exe, solver)
            return f"{validate(proc, doc, want)}, {elapsed:.1f} ms"

        for solver in SOLVERS:
            if baseline:
                check(f"baseline-{solver}", lambda solver=solver: solver_check(baseline, solver, old_expected))
            check(f"candidate-{solver}", lambda solver=solver: solver_check(kprove, solver, expected))

        cert_names = {f"rem_minus_one_{typ}" for typ in WIDTHS}
        def certificate(exe, old=False):
            path = root / ("old.kproof" if old else "new.kproof")
            proc, doc, elapsed = verify(exe, "both", cert_file, cert=path)
            want = {name: ("refuted", "div-overflow") if old else ("proved", "ok") for name in cert_names}
            detail = validate(proc, doc, want)
            if old:
                require(not path.exists(), "baseline may not certify known refuted remainder")
            else:
                lines = path.read_text().splitlines()
                entries = [line.split("\t") for line in lines[1:] if not line.startswith("@")]
                require(lines[0] == "kprove-cert-v4" and {row[1] for row in entries} == cert_names and len(entries) == len(cert_names), lines)
                require(lines.count("@meta\tprover_semantics\tdirect-vir-v10") == 1, lines)
                require(all(row[2] == hashlib.sha256(cert_file.read_bytes()).hexdigest() for row in entries), entries)
            return detail
        if baseline:
            check("baseline-cert-refusal", lambda: certificate(baseline, True))
        check("candidate-cert-eligible", lambda: certificate(kprove))

        def cache_check():
            old, old_doc, _ = verify(baseline, "both", cache=True)
            validate(old, old_doc, old_expected, fresh=False)
            require(old_doc["stats"]["fn_cache_hits"] == 0, old_doc["stats"])
            cache_dir = Path(env["KPROVE_CACHE_DIR"])
            require(any(p.read_text().startswith("REFUTED") for p in (cache_dir / "verdicts").glob("*.v1")), "baseline failed to populate real REFUTED VC cache entries")
            old_keys = set(p.name for p in (cache_dir / "fn_verdicts").glob("*.v1"))
            require(old_keys, "baseline failed to populate real proved function cache entries")
            first, first_doc, _ = verify(kprove, "both", cache=True)
            validate(first, first_doc, expected, fresh=False)
            # Per-VC cache keys seal exact SMT scripts. Removing an unnecessary VC
            # may leave every remaining query already solved in the baseline's cache.
            # The prior function verdicts must still miss, and independent --no-cache
            # runs above establish the corrected semantics from fresh solver execution.
            require(first_doc["stats"]["fn_cache_hits"] == 0 and
                    (first_doc["stats"]["solver_runs"] > 0 or first_doc["stats"]["vc_cache_hits"] > 0), first_doc["stats"])
            second, second_doc, _ = verify(kprove, "both", cache=True)
            validate(second, second_doc, expected, fresh=False)
            require(second_doc["stats"]["fn_cache_hits"] == 12, second_doc["stats"])
            return f"baseline fn hits=0, new first=0, new repeat=12; old REFUTED and proved caches exercised, candidate first solver_runs={first_doc['stats']['solver_runs']}, exact VC hits={first_doc['stats']['vc_cache_hits']}"

        def key_check():
            def keys(exe):
                proc, _ = run([exe, "--json", "--dump-fn-keys", "--solver=both", str(control_file)])
                require(proc.returncode == 0, proc.stdout + proc.stderr)
                data = json.loads(proc.stdout)
                entries = data if isinstance(data, list) else data["entries"]
                require(len(entries) == 6, entries)
                require(all(hashlib.sha256(e["preimage"].encode()).hexdigest() == e["key"] for e in entries), entries)
                return {e["fn"]: e for e in entries}
            old, new = keys(baseline), keys(kprove)
            require(old.keys() == new.keys(), (old.keys(), new.keys()))
            for name in old:
                require(old[name]["preimage"].splitlines()[1] == "PROVER:direct-vir-v8", old[name]["preimage"][:150])
                candidate_semantics = new[name]["preimage"].splitlines()[1]
                version = re.fullmatch(r"PROVER:direct-vir-v(\d+)", candidate_semantics)
                require(version is not None and int(version[1]) >= 9, candidate_semantics)
                require(old[name]["preimage"].replace("PROVER:direct-vir-v8\n", candidate_semantics + "\n", 1) == new[name]["preimage"] and old[name]["key"] != new[name]["key"], name)
            return "6/6 real modular preimages differ only by prover semantics; keys separated"

        if baseline:
            check("real-cross-version-cache", cache_check)
            check("real-prover-key-provenance", key_check)
            def compare_control():
                want = {f"div_guarded_{typ}": ("proved", "ok") for typ in (*WIDTHS, "u64")}
                observations = []
                for label, exe in (("baseline", baseline), ("candidate", kprove), ("candidate", kprove), ("baseline", baseline)):
                    proc, doc, elapsed = verify(exe, "both", control_file)
                    validate(proc, doc, want)
                    observations.append((label, round(elapsed, 2), doc["summary"]["vcs_total"], doc["stats"]["solver_runs"]))
                require(len({(vcs, runs) for _, _, vcs, runs in observations}) == 1, observations)
                return f"ABBA unchanged division control (ms, VCs, solver runs): {observations}"
            check("unchanged-division-control-abba", compare_control)

    print(f"SIGNED REMAINDER REGRESSION: {sum(outcomes)}/{len(outcomes)} passed")
    return 0 if all(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
