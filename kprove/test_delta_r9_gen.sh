#!/usr/bin/env bash
# R9-05 / R8-06 residual: preserve evaluated predicate definedness and generated-name hygiene.
# Run against the exact built verifier and native compiler: KPROVE=/path/kprove KOVA=/path/kova ./test_delta_r9_gen.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-$ROOT/kova-out/release/kprove}"
KOVA="${KOVA:-kova}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kprove_delta_r9_gen_XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
for name in positive negative; do
  mkdir -p "$WORK/$name/src"
  printf 'name = "r9_gen_%s"\nversion = "0.1.0"\n' "$name" > "$WORK/$name/kova.toml"
done
cat > "$WORK/positive/src/case.kova" <<'KOVA'
const KPROVE_SEED: u64 = 19

//@ ensures result == value
pub fn kprove_sample_opt_f64(value: u64) u64 {
    return value
}

//@ ensures result == value
pub fn kprove_sample_opt_f64_1(value: u64) u64 {
    return value
}

//@ ensures result == 19
pub fn kprove_rng() u64 {
    return KPROVE_SEED
}

//@ ensures result == value
pub fn kprove_prop_eval_1(value: u64) u64 {
    return value
}

//@ requires __kprove_gen_feq.is_finite() && __kprove_gen_feq_1.is_finite()
//@ ensures (flag && result == __kprove_gen_feq) || (!flag && result == __kprove_gen_feq_1)
pub fn float_param_collision(__kprove_gen_feq: f64, __kprove_gen_feq_1: f64, flag: bool) f64 {
    if flag { return __kprove_gen_feq }
    return __kprove_gen_feq_1
}

//@ ensures result == __res
pub fn result_local_collision(__res: u64) u64 {
    return __res
}

//@ requires value != null && value.is_finite()
//@ ensures result == value && result != null && result.is_finite()
pub fn sampled_optional(value: ?f64) ?f64 {
    return value
}

//@ ensures result == null || result.is_finite()
pub fn guard_null_first(flag: bool) ?f64 {
    if flag { return 1.0 }
    return null
}

//@ ensures result == null || !result.is_nan()
pub fn guard_negated(flag: bool) ?f32 {
    if flag { return 1.0 }
    return null
}

//@ ensures result.is_finite()
pub fn evaluated_finite() ?f64 {
    return 1.0
}

//@ ensures result.is_nan()
pub fn evaluated_nan() ?f64 {
    return f64.NAN
}

//@ ensures result.is_infinite()
pub fn evaluated_infinite() ?f64 {
    return f64.INF
}

//@ ensures true || result.is_finite()
pub fn short_circuit_unevaluated() ?f64 {
    return null
}

//@ ensures result == 0.1
pub fn decimal_f32() f32 {
    return 0.1
}

// These are ordinary legal user globals, not reserved names.
//@ ensures result == 7
pub fn r() u64 { return 7 }
//@ ensures result == 8
pub fn state() u64 { return 8 }
//@ ensures result == 9
pub fn x() u64 { return 9 }
//@ ensures result == 10
pub fn hints() u64 { return 10 }
//@ ensures result == 11
pub fn a() u64 { return 11 }
//@ ensures result == 12
pub fn __rng() u64 { return 12 }
//@ ensures result == 13
pub fn __v_value() u64 { return 13 }
//@ ensures result == 14
pub fn generators_sanity() u64 { return 14 }

pub struct T { pub value: u64 }
pub struct KproveFloat1 { pub value: u64 }

//@ ensures result == item.value
pub fn (item: T).read_value() u64 { return item.value }
//@ ensures result == item.value
pub fn (item: KproveFloat1).read_value() u64 { return item.value }
KOVA
cat > "$WORK/positive/src/authored.test.kova" <<'KOVA'
import std::testing

fn __kprove_local_1_r() u64 { return 15 }

test "kprove_diff_generators_sanity" { testing::expect(__kprove_local_1_r() == 15) }
test "kprove_diff_generators_sanity_1" { testing::expect(r() == 7) }
test "kprove_diff_kprove_rng" { testing::expect(kprove_rng() == 19) }
KOVA
cat > "$WORK/negative/src/case.kova" <<'KOVA'
//@ ensures result.is_finite() || result == null
pub fn bad_finite() ?f64 {
    return null
}

//@ ensures result.is_nan() || result == null
pub fn bad_nan() ?f32 {
    return null
}

//@ ensures result.is_infinite() || result == null
pub fn bad_infinite() ?f64 {
    return null
}

//@ ensures result == null || result.is_finite()
pub fn guard_null_first() ?f64 {
    return null
}
KOVA

# Both solvers must agree on positive controls and refute each actually evaluated null predicate.
(cd "$WORK/positive" && "$KPROVE" --no-cache --solver=both src/case.kova) > "$WORK/positive/smt.log" 2>&1 || { cat "$WORK/positive/smt.log"; exit 1; }
set +e
(cd "$WORK/negative" && "$KPROVE" --no-cache --solver=both src/case.kova) > "$WORK/negative/smt.log" 2>&1
smt_rc=$?
set -e
cat "$WORK/positive/smt.log" "$WORK/negative/smt.log"
[[ "$smt_rc" -ne 0 ]]
for fn in bad_finite bad_nan bad_infinite; do
  grep -E "^REFUTED.* ${fn}( |$)" "$WORK/negative/smt.log"
done
grep -E '^PROVED.* guard_null_first( |$)' "$WORK/negative/smt.log"

for name in positive negative; do
  (cd "$WORK/$name" && "$KPROVE" --json --seed=7054 --emit-tests=src/case_prop.test.kova src/case.kova) > "$WORK/$name/emit.json"
  cp "$WORK/$name/src/case_prop.test.kova" "$WORK/$name/generated-first.txt"
  (cd "$WORK/$name" && "$KPROVE" --json --seed=7054 --emit-tests=src/case_prop.test.kova src/case.kova) > "$WORK/$name/emit-again.json"
  cmp "$WORK/$name/generated-first.txt" "$WORK/$name/src/case_prop.test.kova"
  cmp "$WORK/$name/emit.json" "$WORK/$name/emit-again.json"
done
python3 - "$WORK" <<'PY'
import json, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
for name, count in [("positive", 24), ("negative", 4)]:
    data = json.loads((root / name / "emit.json").read_text())
    assert data["status"] == "ok" and data["exit_code"] == 0, data
    assert data["generated"] == count and data["translated_assertions"] == count, data
    assert data["untranslated_assertions"] == 0 and data["skipped_fns"] == 0, data
    generated = (root / name / "src/case_prop.test.kova").read_text()
    authored = (root / name / "src/case.kova").read_text()
    expected = ["kprove_diff_generators_sanity"] + ["kprove_diff_" + fn for fn in re.findall(r"^pub fn (\w+)\(", authored, re.M)]
    expected += [f"kprove_diff_{owner}.{fn}" for owner, fn in re.findall(r"^pub fn \(\w+: (\w+)\)\.(\w+)\(", authored, re.M)]
    if name == "positive":
        # Authored tests reserve the base and _1; the generated sanity and property
        # must take _2 and _3, and kprove_rng's property must take _1.
        expected = [v for v in expected if v not in ("kprove_diff_generators_sanity", "kprove_diff_kprove_rng")]
        expected += ["kprove_diff_generators_sanity_2", "kprove_diff_generators_sanity_3", "kprove_diff_kprove_rng_1"]
    actual = re.findall(r'^test "([^"]+)"', generated, re.M)
    assert sorted(actual) == sorted(expected), (actual, expected)
    if name == "positive":
        for declaration in (
            "const KPROVE_SEED_1:", "fn kprove_rng_1(",
            "fn kprove_sample_opt_f64_2(", "fn kprove_prop_eval_1_1(",
            "fn __kprove_gen_feq_2<KproveFloat2:", "let __res_1 =",
            "fn kprove_rng_1(__kprove_local_2_state:", "var __kprove_local_2_x:",
            "fn kprove_sample_opt_f64_2(__kprove_local_2_r:",
            "var __kprove_local_2___rng:", "var __kprove_local_2___v_value:",
        ):
            assert declaration in generated, declaration
PY
for mode in sanitize release; do
  (cd "$WORK/positive" && "$KOVA" test "--$mode") > "$WORK/positive/$mode.log" 2>&1 || { cat "$WORK/positive/$mode.log"; exit 1; }
  grep -F '28 passed, 0 failed' "$WORK/positive/$mode.log"
  set +e
  (cd "$WORK/negative" && "$KOVA" test "--$mode") > "$WORK/negative/$mode.log" 2>&1
  native_rc=$?
  set -e
  cat "$WORK/negative/$mode.log"
  [[ "$native_rc" -ne 0 ]]
  grep -F '2 passed, 3 failed' "$WORK/negative/$mode.log"
  grep -F 'UNDEFINED CONTRACT: nullable float predicate evaluated on null' "$WORK/negative/$mode.log"
done
echo 'PASS: R9-05 definedness and R8-06 helper hygiene (both solvers, sanitize, release)'
