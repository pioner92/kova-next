use std::env;
use std::hint::black_box;

#[inline(never)]
fn sum_rs(xs: &[u32]) -> u32 {
    let mut acc: u32 = 0;
    for &x in xs {
        acc = acc.wrapping_add(x);
    }
    acc
}

#[inline(never)]
fn dot_rs(a: &[u32], b: &[u32]) -> u32 {
    let mut acc: u32 = 0;
    for (&x, &y) in a.iter().zip(b.iter()) {
        acc = acc.wrapping_add(x.wrapping_mul(y));
    }
    acc
}

fn main() {
    let n: usize = 1_000_003;
    let passes: usize = 60;
    let mut a = Vec::with_capacity(n);
    let mut b = Vec::with_capacity(n);
    let mut s: u64 = 0x9E3779B97F4A7C15;
    for _ in 0..n {
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        let r = s.wrapping_mul(0x2545F4914F6CDD1D);
        a.push(r as u32);
        b.push((r >> 32) as u32);
    }
    let args: Vec<String> = env::args().collect();
    let mode = args[1].as_str();
    let mut out: u32 = 0;
    match mode {
        "sum" => {
            for p in 0..passes {
                out = out.wrapping_add(sum_rs(black_box(&a))).wrapping_add(p as u32);
            }
        }
        "dot" => {
            for p in 0..passes {
                out = out
                    .wrapping_add(dot_rs(black_box(&a), black_box(&b)))
                    .wrapping_add(p as u32);
            }
        }
        _ => {}
    }
    println!("{}={}", mode, out);
}
