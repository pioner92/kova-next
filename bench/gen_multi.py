#!/usr/bin/env python3
"""Generate symmetric 20-module (~2,800 LOC, 100 tests) projects in Kova and Rust."""
import argparse
import os
import shutil

DEFAULT_OUT_DIR = os.path.dirname(os.path.abspath(__file__))

N_MODS = 20


def reset_dir(path: str) -> None:
    if os.path.exists(path):
        shutil.rmtree(path)
    os.makedirs(path, exist_ok=True)


def gen_kova(out_dir: str) -> str:
    kova_dir = os.path.join(out_dir, "multi_kova")
    reset_dir(kova_dir)
    os.makedirs(os.path.join(kova_dir, "src"), exist_ok=True)
    pub_list = ", ".join(f'"m{i:02d}"' for i in range(1, N_MODS + 1))
    with open(os.path.join(kova_dir, "kova.toml"), "w") as f:
        f.write(
            f'name = "multi_kova"\n'
            f'version = "0.1.0"\n'
            f'public = [{pub_list}]\n'
        )

    for i in range(1, N_MODS + 1):
        mdir = os.path.join(kova_dir, "src", f"m{i:02d}")
        os.makedirs(mdir, exist_ok=True)
        deps = [j for j in range(max(1, i - 3), i)]
        imports = ["import std"] + [f"import multi_kova::m{d:02d}" for d in deps]
        dep_calls = []
        for d in deps:
            dep_calls.append(f"    acc = (acc *% 31) +% m{d:02d}::leaf_m{d:02d}(seed +% {i}, 8)")
        dep_block = "\n".join(dep_calls) if dep_calls else "    acc = acc +% seed"

        code = f"""{chr(10).join(imports)}

pub enum Mode{i:02d} implements std::Equality {{
    Fast,
    Checked,
    Strict,
    Archive,
}}

pub struct Record{i:02d} {{
    pub id: u64,
    pub weight: u64,
    pub mode: Mode{i:02d},
    pub label: String,
}}

pub struct Summary{i:02d} {{
    pub total: u64,
    pub max_val: u64,
    pub count: usize,
    pub digest: u64,
}}

pub fn (r: Record{i:02d}).score(factor: u64) u64 {{
    var bonus: u64 = 1
    match r.mode {{
        Mode{i:02d}.Fast => bonus = 3
        Mode{i:02d}.Checked => bonus = 7
        Mode{i:02d}.Strict => bonus = 13
        Mode{i:02d}.Archive => bonus = 19
    }}
    return (r.id *% bonus) +% (r.weight *% factor) +% u64(r.label.len())
}}

pub fn build_records_{i:02d}(seed: u64, n: usize) List<Record{i:02d}> {{
    var out = List<Record{i:02d}>.new()
    out->reserve(n)
    var s: u64 = seed ^ {0x9E3779B97F4A7C15 + i * 7919}
    for k in 0..<n {{
        s ^= s >> 12
        s ^= s << 25
        s ^= s >> 27
        let v: u64 = s *% 0x2545F4914F6CDD1D
        let m: Mode{i:02d}
        match v & 3 {{
            0 => m = Mode{i:02d}.Fast
            1 => m = Mode{i:02d}.Checked
            2 => m = Mode{i:02d}.Strict
            _ => m = Mode{i:02d}.Archive
        }}
        let bucket: u64 = (v >> 4) & 15
        out->push(Record{i:02d}{{
            id: u64(k) +% 1,
            weight: (v >> 8) & 1023,
            mode: m,
            label: "m{i:02d}-item-${{bucket}}",
        }})
    }}
    return out
}}

pub fn summarize_{i:02d}(items: []Record{i:02d}, factor: u64) Summary{i:02d} {{
    var total: u64 = 0
    var max_val: u64 = 0
    var digest: u64 = {i * 1000003}
    var by_label = Map<String, u64>.new()
    for r in items {{
        let sc: u64 = r.score(factor)
        total +%= sc
        if sc > max_val {{
            max_val = sc
        }}
        digest = (digest *% 1315423911) ^ sc
        let cur: ?mut u64 = mut by_label->get(r.label)
        if cur == null {{
            by_label->put(r.label.clone(), sc)
        }} else {{
            cur.* +%= sc
        }}
    }}
    for e in by_label.entries() {{
        digest ^= e.value *% u64(e.key.len())
    }}
    return Summary{i:02d}{{
        total: total,
        max_val: max_val,
        count: items.len(),
        digest: digest,
    }}
}}

pub fn transform_slice_{i:02d}(xs: []u64) List<u64> {{
    var out = List<u64>.new()
    out->reserve(xs.len())
    var prev: u64 = {i * 17 + 3}
    for x in xs {{
        let next: u64 = (x ^ (prev >> 3)) +% {i * 13 + 7}
        out->push(next)
        prev = next
    }}
    out->sort()
    return out
}}

pub fn leaf_m{i:02d}(seed: u64, limit: usize) u64 {{
    let items: List<Record{i:02d}> = build_records_{i:02d}(seed, limit)
    let sum: Summary{i:02d} = summarize_{i:02d}(items, {i + 3})
    var raw = List<u64>.new()
    raw->reserve(limit)
    for idx in 0..<limit {{
        raw->push((sum.digest +% u64(idx) *% {i + 11}) ^ seed)
    }}
    let sorted: List<u64> = transform_slice_{i:02d}(raw)
    var acc: u64 = sum.total ^ sum.max_val ^ sum.digest
    if sorted.len() > 0 {{
        acc +%= sorted[0] ^ sorted[sorted.len() - 1]
    }}
    return acc
}}

pub fn step_m{i:02d}(seed: u64, limit: usize) u64 {{
    var acc: u64 = leaf_m{i:02d}(seed, limit)
{dep_block}
    return acc
}}
"""
        with open(os.path.join(mdir, f"m{i:02d}.kova"), "w") as f:
            f.write(code)

        test_code = f"""import std::testing

test "m{i:02d} record score" {{
    let r = Record{i:02d}{{ id: 10, weight: 5, mode: Mode{i:02d}.Strict, label: "abc" }}
    testing::expect(r.score(2) == 10 * 13 + 5 * 2 + 3)
}}

test "m{i:02d} build and summarize" {{
    let items: List<Record{i:02d}> = build_records_{i:02d}(42, 32)
    let s: Summary{i:02d} = summarize_{i:02d}(items, 3)
    testing::expect(s.count == 32 && s.total > 0 && s.max_val > 0)
}}

test "m{i:02d} transform sorted" {{
    let xs: [5]u64 = [90, 12, 77, 3, 55]
    let out: List<u64> = transform_slice_{i:02d}(xs)
    testing::expect(out.len() == 5 && out[0] <= out[1] && out[3] <= out[4])
}}

test "m{i:02d} step deterministic" {{
    let a: u64 = step_m{i:02d}(12345, 12)
    let b: u64 = step_m{i:02d}(12345, 12)
    testing::expect(a == b)
}}

test "m{i:02d} mode archive" {{
    let r = Record{i:02d}{{ id: 2, weight: 4, mode: Mode{i:02d}.Archive, label: "x" }}
    testing::expect(r.score(5) == 2 * 19 + 4 * 5 + 1)
}}
"""
        with open(os.path.join(mdir, f"m{i:02d}.test.kova"), "w") as f:
            f.write(test_code)

    main_imports = ["import std", "import std::stdout"] + [
        f"import multi_kova::m{i:02d}" for i in range(1, N_MODS + 1)
    ]
    calls = "\n".join(
        f"    acc ^= m{i:02d}::step_m{i:02d}(acc +% {i}, 16)"
        for i in range(1, N_MODS + 1)
    )
    main_code = f"""{chr(10).join(main_imports)}

pub fn run_all(seed: u64) u64 {{
    var acc: u64 = seed
{calls}
    return acc
}}

fn main(io: std::Io) !std::IoError {{
    let res: u64 = run_all(2026)
    try stdout::print("multi_kova=${{res}}\\n", io)
}}
"""
    with open(os.path.join(kova_dir, "src", "main.kova"), "w") as f:
        f.write(main_code)
    return kova_dir


def gen_rust(out_dir: str) -> str:
    rust_dir = os.path.join(out_dir, "multi_rust")
    reset_dir(rust_dir)
    os.makedirs(os.path.join(rust_dir, "src"), exist_ok=True)
    with open(os.path.join(rust_dir, "Cargo.toml"), "w") as f:
        f.write(
            '[package]\n'
            'name = "multi_rust"\n'
            'version = "0.1.0"\n'
            'edition = "2024"\n\n'
            '[profile.release]\n'
            'opt-level = 3\n\n'
            '[profile.release-size]\n'
            'inherits = "release"\n'
            'opt-level = "z"\n'
            'lto = true\n'
            'codegen-units = 1\n'
            'panic = "abort"\n'
            'strip = true\n'
        )

    for i in range(1, N_MODS + 1):
        deps = [j for j in range(max(1, i - 3), i)]
        dep_calls = []
        for d in deps:
            dep_calls.append(
                f"    acc = acc.wrapping_mul(31).wrapping_add(crate::m{d:02d}::leaf_m{d:02d}(seed.wrapping_add({i}), 8));"
            )
        dep_block = "\n".join(dep_calls) if dep_calls else "    acc = acc.wrapping_add(seed);"

        code = f"""use std::collections::HashMap;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode{i:02d} {{
    Fast,
    Checked,
    Strict,
    Archive,
}}

pub struct Record{i:02d} {{
    pub id: u64,
    pub weight: u64,
    pub mode: Mode{i:02d},
    pub label: String,
}}

pub struct Summary{i:02d} {{
    pub total: u64,
    pub max_val: u64,
    pub count: usize,
    pub digest: u64,
}}

impl Record{i:02d} {{
    pub fn score(&self, factor: u64) -> u64 {{
        let bonus: u64 = match self.mode {{
            Mode{i:02d}::Fast => 3,
            Mode{i:02d}::Checked => 7,
            Mode{i:02d}::Strict => 13,
            Mode{i:02d}::Archive => 19,
        }};
        self.id
            .wrapping_mul(bonus)
            .wrapping_add(self.weight.wrapping_mul(factor))
            .wrapping_add(self.label.len() as u64)
    }}
}}

pub fn build_records_{i:02d}(seed: u64, n: usize) -> Vec<Record{i:02d}> {{
    let mut out = Vec::with_capacity(n);
    let mut s: u64 = seed ^ {0x9E3779B97F4A7C15 + i * 7919}u64;
    for k in 0..n {{
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        let v = s.wrapping_mul(0x2545F4914F6CDD1D);
        let m = match v & 3 {{
            0 => Mode{i:02d}::Fast,
            1 => Mode{i:02d}::Checked,
            2 => Mode{i:02d}::Strict,
            _ => Mode{i:02d}::Archive,
        }};
        let bucket = (v >> 4) & 15;
        out.push(Record{i:02d} {{
            id: (k as u64).wrapping_add(1),
            weight: (v >> 8) & 1023,
            mode: m,
            label: format!("m{i:02d}-item-{{}}", bucket),
        }});
    }}
    out
}}

pub fn summarize_{i:02d}(items: &[Record{i:02d}], factor: u64) -> Summary{i:02d} {{
    let mut total: u64 = 0;
    let mut max_val: u64 = 0;
    let mut digest: u64 = {i * 1000003}u64;
    let mut by_label: HashMap<String, u64> = HashMap::new();
    for r in items {{
        let sc = r.score(factor);
        total = total.wrapping_add(sc);
        if sc > max_val {{
            max_val = sc;
        }}
        digest = digest.wrapping_mul(1315423911) ^ sc;
        if let Some(cur) = by_label.get_mut(&r.label) {{
            *cur = cur.wrapping_add(sc);
        }} else {{
            by_label.insert(r.label.clone(), sc);
        }}
    }}
    for (k, v) in &by_label {{
        digest ^= v.wrapping_mul(k.len() as u64);
    }}
    Summary{i:02d} {{
        total,
        max_val,
        count: items.len(),
        digest,
    }}
}}

pub fn transform_slice_{i:02d}(xs: &[u64]) -> Vec<u64> {{
    let mut out = Vec::with_capacity(xs.len());
    let mut prev: u64 = {i * 17 + 3}u64;
    for &x in xs {{
        let next = (x ^ (prev >> 3)).wrapping_add({i * 13 + 7});
        out.push(next);
        prev = next;
    }}
    out.sort();
    out
}}

pub fn leaf_m{i:02d}(seed: u64, limit: usize) -> u64 {{
    let items = build_records_{i:02d}(seed, limit);
    let sum = summarize_{i:02d}(&items, {i + 3});
    let mut raw = Vec::with_capacity(limit);
    for idx in 0..limit {{
        raw.push(
            sum.digest
                .wrapping_add((idx as u64).wrapping_mul({i + 11}))
                ^ seed,
        );
    }}
    let sorted = transform_slice_{i:02d}(&raw);
    let mut acc = sum.total ^ sum.max_val ^ sum.digest;
    if !sorted.is_empty() {{
        acc = acc.wrapping_add(sorted[0] ^ sorted[sorted.len() - 1]);
    }}
    acc
}}

pub fn step_m{i:02d}(seed: u64, limit: usize) -> u64 {{
    let mut acc = leaf_m{i:02d}(seed, limit);
{dep_block}
    acc
}}

#[cfg(test)]
mod tests {{
    use super::*;

    #[test]
    fn test_record_score() {{
        let r = Record{i:02d} {{
            id: 10,
            weight: 5,
            mode: Mode{i:02d}::Strict,
            label: "abc".to_string(),
        }};
        assert_eq!(r.score(2), 10 * 13 + 5 * 2 + 3);
    }}

    #[test]
    fn test_build_and_summarize() {{
        let items = build_records_{i:02d}(42, 32);
        let s = summarize_{i:02d}(&items, 3);
        assert!(s.count == 32 && s.total > 0 && s.max_val > 0);
    }}

    #[test]
    fn test_transform_sorted() {{
        let xs = [90u64, 12, 77, 3, 55];
        let out = transform_slice_{i:02d}(&xs);
        assert!(out.len() == 5 && out[0] <= out[1] && out[3] <= out[4]);
    }}

    #[test]
    fn test_step_deterministic() {{
        let a = step_m{i:02d}(12345, 12);
        let b = step_m{i:02d}(12345, 12);
        assert_eq!(a, b);
    }}

    #[test]
    fn test_mode_archive() {{
        let r = Record{i:02d} {{
            id: 2,
            weight: 4,
            mode: Mode{i:02d}::Archive,
            label: "x".to_string(),
        }};
        assert_eq!(r.score(5), 2 * 19 + 4 * 5 + 1);
    }}
}}
"""
        with open(os.path.join(rust_dir, "src", f"m{i:02d}.rs"), "w") as f:
            f.write(code)

    mods = "\n".join(f"pub mod m{i:02d};" for i in range(1, N_MODS + 1))
    calls = "\n".join(
        f"    acc ^= m{i:02d}::step_m{i:02d}(acc.wrapping_add({i}), 16);"
        for i in range(1, N_MODS + 1)
    )
    main_code = f"""{mods}

pub fn run_all(seed: u64) -> u64 {{
    let mut acc = seed;
{calls}
    acc
}}

fn main() {{
    let res = run_all(2026);
    println!("multi_rust={{}}", res);
}}
"""
    with open(os.path.join(rust_dir, "src", "main.rs"), "w") as f:
        f.write(main_code)
    return rust_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate symmetric 20-module benchmark projects in Kova and Rust."
    )
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help="Destination directory for multi_kova and multi_rust (default: bench directory)",
    )
    args = parser.parse_args()
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    kova_dir = gen_kova(out_dir)
    rust_dir = gen_rust(out_dir)
    print(f"Generated {kova_dir} and {rust_dir} ({N_MODS} modules, {N_MODS * 5} tests each)")


if __name__ == "__main__":
    main()
