use std::collections::HashMap;
use std::hash::{BuildHasher, Hasher};

#[derive(Clone, Copy, Default)]
pub struct Stats {
    pub count: u64,
    pub sum_lat: u64,
    pub max_lat: u64,
    pub sum_bytes: u64,
    pub errors: u64,
}

pub struct Entry {
    pub key: String,
    pub stats: Stats,
}

impl Stats {
    fn add(&mut self, lat: u64, nbytes: u64, code: u64) {
        self.count += 1;
        self.sum_lat += lat;
        if lat > self.max_lat {
            self.max_lat = lat;
        }
        self.sum_bytes += nbytes;
        if code >= 500 {
            self.errors += 1;
        }
    }
}

#[derive(Default)]
struct FnvHasher(u64);

impl Hasher for FnvHasher {
    fn finish(&self) -> u64 {
        self.0
    }
    fn write(&mut self, bytes: &[u8]) {
        let mut h = if self.0 == 0 {
            0xcbf29ce484222325
        } else {
            self.0
        };
        for &b in bytes {
            h ^= b as u64;
            h = h.wrapping_mul(0x100000001b3);
        }
        self.0 = h;
    }
}

#[derive(Default, Clone)]
struct FnvBuildHasher;

impl BuildHasher for FnvBuildHasher {
    type Hasher = FnvHasher;
    fn build_hasher(&self) -> FnvHasher {
        FnvHasher(0xcbf29ce484222325)
    }
}

fn find_bytes(hay: &[u8], start: usize, needle: &[u8]) -> Option<usize> {
    let nlen = needle.len();
    if nlen == 0 || start + nlen > hay.len() {
        return None;
    }
    let limit = hay.len() - nlen;
    let first = needle[0];
    let mut i = start;
    while i <= limit {
        if hay[i] == first {
            let mut j = 1;
            while j < nlen && hay[i + j] == needle[j] {
                j += 1;
            }
            if j == nlen {
                return Some(i + nlen);
            }
        }
        i += 1;
    }
    None
}

fn parse_u64_at(line: &[u8], pos: usize) -> u64 {
    let mut i = pos;
    let mut v: u64 = 0;
    while i < line.len() {
        let b = line[i];
        if !(b'0'..=b'9').contains(&b) {
            break;
        }
        v = v * 10 + (b - b'0') as u64;
        i += 1;
    }
    v
}

fn fnv1a_bytes(bs: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in bs {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

struct ParsedLine {
    svc_start: usize,
    svc_end: usize,
    code: u64,
    lat: u64,
    nbytes: u64,
    ok: bool,
}

fn parse_line(line: &[u8]) -> ParsedLine {
    let Some(svc_pos) = find_bytes(line, 0, b"\"svc\":\"") else {
        return ParsedLine {
            svc_start: 0,
            svc_end: 0,
            code: 0,
            lat: 0,
            nbytes: 0,
            ok: false,
        };
    };
    let mut end = svc_pos;
    while end < line.len() && line[end] != b'"' {
        end += 1;
    }
    let Some(code_pos) = find_bytes(line, end, b"\"code\":") else {
        return ParsedLine {
            svc_start: 0,
            svc_end: 0,
            code: 0,
            lat: 0,
            nbytes: 0,
            ok: false,
        };
    };
    let code = parse_u64_at(line, code_pos);
    let Some(lat_pos) = find_bytes(line, code_pos, b"\"lat_us\":") else {
        return ParsedLine {
            svc_start: 0,
            svc_end: 0,
            code: 0,
            lat: 0,
            nbytes: 0,
            ok: false,
        };
    };
    let lat = parse_u64_at(line, lat_pos);
    let Some(bytes_pos) = find_bytes(line, lat_pos, b"\"bytes\":") else {
        return ParsedLine {
            svc_start: 0,
            svc_end: 0,
            code: 0,
            lat: 0,
            nbytes: 0,
            ok: false,
        };
    };
    let nbytes = parse_u64_at(line, bytes_pos);
    ParsedLine {
        svc_start: svc_pos,
        svc_end: end,
        code,
        lat,
        nbytes,
        ok: true,
    }
}

pub fn aggregate_std_map(text: &str) -> Vec<Entry> {
    let raw = text.as_bytes();
    let mut table: HashMap<String, Stats> = HashMap::new();
    let mut start = 0;
    let mut i = 0;
    while i < raw.len() {
        if raw[i] == b'\n' {
            let line = &raw[start..i];
            let parsed = parse_line(line);
            if parsed.ok {
                let svc = &text[(start + parsed.svc_start)..(start + parsed.svc_end)];
                if let Some(st) = table.get_mut(svc) {
                    st.add(parsed.lat, parsed.nbytes, parsed.code);
                } else {
                    let mut st = Stats::default();
                    st.add(parsed.lat, parsed.nbytes, parsed.code);
                    table.insert(svc.to_owned(), st);
                }
            }
            start = i + 1;
        }
        i += 1;
    }
    let mut entries: Vec<Entry> = table
        .into_iter()
        .map(|(key, stats)| Entry { key, stats })
        .collect();
    entries.sort_by(|a, b| a.key.cmp(&b.key));
    entries
}

pub fn aggregate_fnv_map(text: &str) -> Vec<Entry> {
    let raw = text.as_bytes();
    let mut table: HashMap<String, Stats, FnvBuildHasher> =
        HashMap::with_hasher(FnvBuildHasher);
    let mut start = 0;
    let mut i = 0;
    while i < raw.len() {
        if raw[i] == b'\n' {
            let line = &raw[start..i];
            let parsed = parse_line(line);
            if parsed.ok {
                let svc = &text[(start + parsed.svc_start)..(start + parsed.svc_end)];
                if let Some(st) = table.get_mut(svc) {
                    st.add(parsed.lat, parsed.nbytes, parsed.code);
                } else {
                    let mut st = Stats::default();
                    st.add(parsed.lat, parsed.nbytes, parsed.code);
                    table.insert(svc.to_owned(), st);
                }
            }
            start = i + 1;
        }
        i += 1;
    }
    let mut entries: Vec<Entry> = table
        .into_iter()
        .map(|(key, stats)| Entry { key, stats })
        .collect();
    entries.sort_by(|a, b| a.key.cmp(&b.key));
    entries
}

#[derive(Default)]
struct Slot {
    used: bool,
    hash: u64,
    key: String,
    stats: Stats,
}

pub fn aggregate_fnv_table(text: &str) -> Vec<Entry> {
    let raw = text.as_bytes();
    let cap: usize = 256;
    let mask: usize = cap - 1;
    let mut slots: Vec<Slot> = (0..cap).map(|_| Slot::default()).collect();
    let mut start = 0;
    let mut i = 0;
    while i < raw.len() {
        if raw[i] == b'\n' {
            let line = &raw[start..i];
            let parsed = parse_line(line);
            if parsed.ok {
                let svc_bytes = &line[parsed.svc_start..parsed.svc_end];
                let h = fnv1a_bytes(svc_bytes);
                let mut idx = (h as usize) & mask;
                loop {
                    if !slots[idx].used {
                        slots[idx].used = true;
                        slots[idx].hash = h;
                        slots[idx].key =
                            text[(start + parsed.svc_start)..(start + parsed.svc_end)].to_owned();
                        slots[idx].stats = Stats::default();
                        slots[idx].stats.add(parsed.lat, parsed.nbytes, parsed.code);
                        break;
                    }
                    if slots[idx].hash == h && slots[idx].key.as_bytes() == svc_bytes {
                        slots[idx].stats.add(parsed.lat, parsed.nbytes, parsed.code);
                        break;
                    }
                    idx = (idx + 1) & mask;
                }
            }
            start = i + 1;
        }
        i += 1;
    }
    let mut entries: Vec<Entry> = slots
        .into_iter()
        .filter(|s| s.used)
        .map(|s| Entry {
            key: s.key,
            stats: s.stats,
        })
        .collect();
    entries.sort_by(|a, b| a.key.cmp(&b.key));
    entries
}

pub fn format_entries(entries: &[Entry]) -> String {
    use std::fmt::Write;
    let mut out = String::new();
    let mut total_count: u64 = 0;
    let mut total_lat: u64 = 0;
    let mut total_bytes: u64 = 0;
    let mut total_errors: u64 = 0;
    for e in entries {
        let _ = writeln!(
            out,
            "{} {} {} {} {} {}",
            e.key, e.stats.count, e.stats.sum_lat, e.stats.max_lat, e.stats.sum_bytes, e.stats.errors
        );
        total_count += e.stats.count;
        total_lat += e.stats.sum_lat;
        total_bytes += e.stats.sum_bytes;
        total_errors += e.stats.errors;
    }
    let _ = writeln!(
        out,
        "TOTAL {} {} {} {}",
        total_count, total_lat, total_bytes, total_errors
    );
    out
}
