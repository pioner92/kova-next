use std::collections::HashMap;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode14 {
    Fast,
    Checked,
    Strict,
    Archive,
}

pub struct Record14 {
    pub id: u64,
    pub weight: u64,
    pub mode: Mode14,
    pub label: String,
}

pub struct Summary14 {
    pub total: u64,
    pub max_val: u64,
    pub count: usize,
    pub digest: u64,
}

impl Record14 {
    pub fn score(&self, factor: u64) -> u64 {
        let bonus: u64 = match self.mode {
            Mode14::Fast => 3,
            Mode14::Checked => 7,
            Mode14::Strict => 13,
            Mode14::Archive => 19,
        };
        self.id
            .wrapping_mul(bonus)
            .wrapping_add(self.weight.wrapping_mul(factor))
            .wrapping_add(self.label.len() as u64)
    }
}

pub fn build_records_14(seed: u64, n: usize) -> Vec<Record14> {
    let mut out = Vec::with_capacity(n);
    let mut s: u64 = seed ^ 11400714819323309351u64;
    for k in 0..n {
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        let v = s.wrapping_mul(0x2545F4914F6CDD1D);
        let m = match v & 3 {
            0 => Mode14::Fast,
            1 => Mode14::Checked,
            2 => Mode14::Strict,
            _ => Mode14::Archive,
        };
        let bucket = (v >> 4) & 15;
        out.push(Record14 {
            id: (k as u64).wrapping_add(1),
            weight: (v >> 8) & 1023,
            mode: m,
            label: format!("m14-item-{}", bucket),
        });
    }
    out
}

pub fn summarize_14(items: &[Record14], factor: u64) -> Summary14 {
    let mut total: u64 = 0;
    let mut max_val: u64 = 0;
    let mut digest: u64 = 14000042u64;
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
    Summary14 {
        total,
        max_val,
        count: items.len(),
        digest,
    }
}

pub fn transform_slice_14(xs: &[u64]) -> Vec<u64> {
    let mut out = Vec::with_capacity(xs.len());
    let mut prev: u64 = 241u64;
    for &x in xs {
        let next = (x ^ (prev >> 3)).wrapping_add(189);
        out.push(next);
        prev = next;
    }
    out.sort();
    out
}

pub fn leaf_m14(seed: u64, limit: usize) -> u64 {
    let items = build_records_14(seed, limit);
    let sum = summarize_14(&items, 17);
    let mut raw = Vec::with_capacity(limit);
    for idx in 0..limit {
        raw.push(
            sum.digest
                .wrapping_add((idx as u64).wrapping_mul(25))
                ^ seed,
        );
    }
    let sorted = transform_slice_14(&raw);
    let mut acc = sum.total ^ sum.max_val ^ sum.digest;
    if !sorted.is_empty() {
        acc = acc.wrapping_add(sorted[0] ^ sorted[sorted.len() - 1]);
    }
    acc
}

pub fn step_m14(seed: u64, limit: usize) -> u64 {
    let mut acc = leaf_m14(seed, limit);
    acc = acc.wrapping_mul(31).wrapping_add(crate::m11::leaf_m11(seed.wrapping_add(14), 8));
    acc = acc.wrapping_mul(31).wrapping_add(crate::m12::leaf_m12(seed.wrapping_add(14), 8));
    acc = acc.wrapping_mul(31).wrapping_add(crate::m13::leaf_m13(seed.wrapping_add(14), 8));
    acc
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_record_score() {
        let r = Record14 {
            id: 10,
            weight: 5,
            mode: Mode14::Strict,
            label: "abc".to_string(),
        };
        assert_eq!(r.score(2), 10 * 13 + 5 * 2 + 3);
    }

    #[test]
    fn test_build_and_summarize() {
        let items = build_records_14(42, 32);
        let s = summarize_14(&items, 3);
        assert!(s.count == 32 && s.total > 0 && s.max_val > 0);
    }

    #[test]
    fn test_transform_sorted() {
        let xs = [90u64, 12, 77, 3, 55];
        let out = transform_slice_14(&xs);
        assert!(out.len() == 5 && out[0] <= out[1] && out[3] <= out[4]);
    }

    #[test]
    fn test_step_deterministic() {
        let a = step_m14(12345, 12);
        let b = step_m14(12345, 12);
        assert_eq!(a, b);
    }

    #[test]
    fn test_mode_archive() {
        let r = Record14 {
            id: 2,
            weight: 4,
            mode: Mode14::Archive,
            label: "x".to_string(),
        };
        assert_eq!(r.score(5), 2 * 19 + 4 * 5 + 1);
    }
}
