pub struct TightResult {
    pub sorted_ok: bool,
    pub first: u64,
    pub mid: u64,
    pub last: u64,
    pub checksum: u64,
}

fn sift_down(a: &mut [u64], start: usize, end: usize) {
    let mut root = start;
    loop {
        let left = root * 2 + 1;
        if left >= end {
            break;
        }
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
        let tmp = a[root];
        a[root] = a[swap];
        a[swap] = tmp;
        root = swap;
    }
}

fn heapsort(a: &mut [u64]) {
    let n = a.len();
    if n < 2 {
        return;
    }
    let mut start = n / 2;
    while start > 0 {
        start -= 1;
        sift_down(a, start, n);
    }
    let mut end = n;
    while end > 1 {
        end -= 1;
        let tmp = a[end];
        a[end] = a[0];
        a[0] = tmp;
        sift_down(a, 0, end);
    }
}

pub fn run_tightloop(n: usize) -> TightResult {
    let mut arr = Vec::with_capacity(n);
    let mut state: u64 = 0x9E3779B97F4A7C15;
    for _ in 0..n {
        state ^= state >> 12;
        state ^= state << 25;
        state ^= state >> 27;
        let v = state.wrapping_mul(0x2545F4914F6CDD1D);
        arr.push(v);
    }

    heapsort(&mut arr);

    let mut sorted_ok = true;
    let mut i = 1;
    while i < n {
        if arr[i - 1] > arr[i] {
            sorted_ok = false;
            break;
        }
        i += 1;
    }

    let first = arr[0];
    let mid = arr[n / 2];
    let last = arr[n - 1];

    // 16 passes of sliding-window array arithmetic + bounds checks
    for pass in 0..16usize {
        let limit = n - 1;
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

    let mut checksum: u64 = 0;
    for &val in &arr {
        checksum = checksum.wrapping_mul(1315423911) ^ val;
    }
    TightResult {
        sorted_ok,
        first,
        mid,
        last,
        checksum,
    }
}
