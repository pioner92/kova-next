// Experiment 1 Rust reference benchmark (`rustc -C opt-level=3`).
//
// Implements sum, dot, and tightloop (heapsort + 16x sliding window + checksum)
// with #[inline(never)] hot functions for direct ARM64 disassembly comparison
// against stock Kova, `kova_proved` (cert-v4), and Clang `-O3 -mcpu=apple-m3`.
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

#[inline(never)]
fn sift_down_rs(a: &mut [u64], start: usize, end: usize) {
    let mut root = start;
    let half = end / 2;
    while root < half {
        let left = root * 2 + 1;
        let mut swap = root;
        if a[swap] < a[left] {
            swap = left;
        }
        let right = left + 1;
        if right < end && a[swap] < a[right] {
            swap = right;
        }
        if swap == root {
            break;
        }
        a.swap(root, swap);
        root = swap;
    }
}

#[inline(never)]
fn heapsort_rs(a: &mut [u64]) {
    let n = a.len();
    if n < 2 {
        return;
    }
    let mut start = n / 2;
    while start > 0 {
        start -= 1;
        sift_down_rs(a, start, n);
    }
    let mut end = n;
    while end > 1 {
        end -= 1;
        a.swap(0, end);
        sift_down_rs(a, 0, end);
    }
}

#[inline(never)]
fn sliding_window_rs(arr: &mut [u64], passes: usize) {
    let n = arr.len();
    if n < 3 {
        return;
    }
    let limit = n - 1;
    for pass in 0..passes {
        let mut k = 1;
        while k < limit {
            let x = arr[k - 1];
            let y = arr[k];
            let z = arr[k + 1];
            arr[k] = (y ^ (x >> 3))
                .wrapping_add(z >> 5)
                .wrapping_add(pass as u64);
            k += 1;
        }
    }
}

#[inline(never)]
fn checksum_u64_rs(arr: &[u64]) -> u64 {
    let mut checksum: u64 = 0;
    for &val in arr {
        checksum = checksum.wrapping_mul(1315423911) ^ val;
    }
    checksum
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("usage: exp1_rs <sum|dot|tightloop> [n]");
        std::process::exit(2);
    }
    match args[1].as_str() {
        "sum" | "dot" => {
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
            let mut out: u32 = 0;
            if args[1] == "sum" {
                for p in 0..passes {
                    out = out.wrapping_add(sum_rs(black_box(&a))).wrapping_add(p as u32);
                }
                println!("sum-simd={}", out);
            } else {
                for p in 0..passes {
                    out = out
                        .wrapping_add(dot_rs(black_box(&a), black_box(&b)))
                        .wrapping_add(p as u32);
                }
                println!("dot-simd={}", out);
            }
        }
        "tightloop" => {
            let n: usize = args
                .get(2)
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(1_000_000);
            let mut arr = Vec::with_capacity(n);
            let mut state: u64 = 0x9E3779B97F4A7C15;
            for _ in 0..n {
                state ^= state >> 12;
                state ^= state << 25;
                state ^= state >> 27;
                arr.push(state.wrapping_mul(0x2545F4914F6CDD1D));
            }
            heapsort_rs(black_box(&mut arr));
            let mut sorted_ok: u64 = 1;
            for i in 1..n {
                if arr[i - 1] > arr[i] {
                    sorted_ok = 0;
                    break;
                }
            }
            let first = arr[0];
            let mid = arr[n / 2];
            let last = arr[n - 1];
            sliding_window_rs(black_box(&mut arr), 16);
            let checksum = checksum_u64_rs(black_box(&arr));
            println!(
                "sorted_ok={} first={} mid={} last={} checksum={}",
                sorted_ok, first, mid, last, checksum
            );
        }
        other => {
            eprintln!("unknown mode: {}", other);
            std::process::exit(2);
        }
    }
}
