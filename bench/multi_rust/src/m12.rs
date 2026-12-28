use std::collections::HashMap;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode12 {
    Fast,
    Checked,
    Strict,
    Archive,
}

pub struct Record12 {
    pub id: u64,
    pub weight: u64,
    pub mode: Mode12,
    pub label: String,
}

pub struct Summary12 {
    pub total: u64,
    pub max_val: u64,
    pub count: usize,
    pub digest: u64,
}

impl Record12 {
    pub fn score(&self, factor: u64) -> u64 {
        let bonus: u64 = match self.mode {
            Mode12::Fast => 3,
            Mode12::Checked => 7,
            Mode12::Strict => 13,
            Mode12::Archive => 19,
        };
        self.id
            .wrapping_mul(bonus)
            .wrapping_add(self.weight.wrapping_mul(factor))
            .wrapping_add(self.label.len() as u64)
    }
}

pub fn build_records_12(seed: u64, n: usize) -> Vec<Record12> {
    let mut out = Vec::with_capacity(n);
    let mut s: u64 = seed ^ 11400714819323293513u64;
    for k in 0..n {
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        let v = s.wrapping_mul(0x2545F4914F6CDD1D);
        let m = match v & 3 {
            0 => Mode12::Fast,
            1 => Mode12::Checked,
            2 => Mode12::Strict,
            _ => Mode12::Archive,
        };
        let bucket = (v >> 4) & 15;
        out.push(Record12 {
            id: (k as u64).wrapping_add(1),
            weight: (v >> 8) & 1023,
            mode: m,
            label: format!("m12-item-{}", bucket),
        });
    }
    out
}

pub fn summarize_12(items: &[Record12], factor: u64) -> Summary12 {
    let mut total: u64 = 0;
    let mut max_val: u64 = 0;
    let mut digest: u64 = 12000036u64;
    let mut by_label: HashMap<String, u64> = HashMap::new();
    for r in items {
        let sc = r.score(factor);
        total = total.wrapping_add(sc);
        if sc > max_val {
            max_val = sc;
        }
        digest = digest.wrapping_mul(1315423911) ^ sc;
        if let Some(cur) = by_label.get_mut(&r.label) {
            *cur = cur.wrapping_add(sc);
        } else {
            by_label.insert(r.label.clone(), sc);
        }
    }
    for (k, v) in &by_label {
        digest ^= v.wrapping_mul(k.len() as u64);
    }
    Summary12 {
        total,
        max_val,
        count: items.len(),
        digest,
    }
}

pub fn transform_slice_12(xs: &[u64]) -> Vec<u64> {
    let mut out = Vec::with_capacity(xs.len());
    let mut prev: u64 = 207u64;
    for &x in xs {
        let next = (x ^ (prev >> 3)).wrapping_add(163);
        out.push(next);
        prev = next;
    }
    out.sort();
    out
}

pub fn leaf_m12(seed: u64, limit: usize) -> u64 {
    let items = build_records_12(seed, limit);
    let sum = summarize_12(&items, 15);
    let mut raw = Vec::with_capacity(limit);
    for idx in 0..limit {
        raw.push(
            sum.digest
                .wrapping_add((idx as u64).wrapping_mul(23))
                ^ seed,
        );
    }
    let sorted = transform_slice_12(&raw);
    let mut acc = sum.total ^ sum.max_val ^ sum.digest;
    if !sorted.is_empty() {
        acc = acc.wrapping_add(sorted[0] ^ sorted[sorted.len() - 1]);
    }
    acc
}

pub fn step_m12(seed: u64, limit: usize) -> u64 {
    let mut acc = leaf_m12(seed, limit);
    acc = acc.wrapping_mul(31).wrapping_add(crate::m09::leaf_m09(seed.wrapping_add(12), 8));
    acc = acc.wrapping_mul(31).wrapping_add(crate::m10::leaf_m10(seed.wrapping_add(12), 8));
    acc = acc.wrapping_mul(31).wrapping_add(crate::m11::leaf_m11(seed.wrapping_add(12), 8));
    acc
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_record_score() {
        let r = Record12 {
            id: 10,
            weight: 5,
            mode: Mode12::Strict,
            label: "abc".to_string(),
        };
        assert_eq!(r.score(2), 10 * 13 + 5 * 2 + 3);
    }

    #[test]
    fn test_build_and_summarize() {
        let items = build_records_12(42, 32);
        let s = summarize_12(&items, 3);
        assert!(s.count == 32 && s.total > 0 && s.max_val > 0);
    }

    #[test]
    fn test_transform_sorted() {
        let xs = [90u64, 12, 77, 3, 55];
        let out = transform_slice_12(&xs);
        assert!(out.len() == 5 && out[0] <= out[1] && out[3] <= out[4]);
    }

    #[test]
    fn test_step_deterministic() {
        let a = step_m12(12345, 12);
        let b = step_m12(12345, 12);
        assert_eq!(a, b);
    }

    #[test]
    fn test_mode_archive() {
        let r = Record12 {
            id: 2,
            weight: 4,
            mode: Mode12::Archive,
            label: "x".to_string(),
        };
        assert_eq!(r.score(5), 2 * 19 + 4 * 5 + 1);
    }
}
