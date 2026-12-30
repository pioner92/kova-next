use std::collections::HashSet;
use std::env;
use std::fs;
use std::io::Read;
#[cfg(unix)]
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::UNIX_EPOCH;

const EXPECTED_ABI_DEFINE: &str = "#define AQ_BRIDGE_ABI_VERSION UINT32_C(23)";
const SUPPORTED_TARGET: &str = "aarch64-apple-darwin";

struct ResolvedBinary {
    raw: PathBuf,
    canon: PathBuf,
    symlink_target: String,
    raw_sha256: String,
    canon_sha256: String,
}

fn validate_target(target: &str, host: &str) {
    if target != SUPPORTED_TARGET || host != target {
        panic!(
            "aq_kova_bridge currently supports native {SUPPORTED_TARGET} host==target builds; got target={target}, host={host}"
        );
    }
}

fn emit_watch(path: &Path, emitted: &mut HashSet<PathBuf>) {
    if emitted.insert(path.to_path_buf()) {
        println!("cargo:rerun-if-changed={}", path.display());
    }
}

fn strip_toml_comment(line: &str) -> &str {
    let bytes = line.as_bytes();
    let mut in_double = false;
    let mut in_single = false;
    let mut i = 0;
    while i < bytes.len() {
        let b = bytes[i];
        if in_double {
            if b == b'\\' {
                i += 2;
                continue;
            }
            if b == b'"' {
                in_double = false;
            }
        } else if in_single {
            if b == b'\'' {
                in_single = false;
            }
        } else if b == b'"' {
            in_double = true;
        } else if b == b'\'' {
            in_single = true;
        } else if b == b'#' {
            return &line[..i];
        }
        i += 1;
    }
    line
}

fn parse_toml_string(raw: &str) -> Option<String> {
    let s = raw.trim();
    if let Some(inner) = s.strip_prefix('\'').and_then(|v| v.strip_suffix('\'')) {
        return Some(inner.to_string());
    }
    let inner = s.strip_prefix('"')?.strip_suffix('"')?;
    let mut out = String::with_capacity(inner.len());
    let mut chars = inner.chars();
    while let Some(c) = chars.next() {
        if c == '\\' {
            match chars.next()? {
                '"' => out.push('"'),
                '\\' => out.push('\\'),
                'n' => out.push('\n'),
                'r' => out.push('\r'),
                't' => out.push('\t'),
                other => out.push(other),
            }
        } else {
            out.push(c);
        }
    }
    Some(out)
}

fn split_outside_quotes(s: &str, delim: u8) -> Vec<&str> {
    let bytes = s.as_bytes();
    let mut parts = Vec::new();
    let mut in_double = false;
    let mut in_single = false;
    let mut brace_depth = 0usize;
    let mut start = 0usize;
    let mut i = 0usize;
    while i < bytes.len() {
        let b = bytes[i];
        if in_double {
            if b == b'\\' {
                i += 2;
                continue;
            }
            if b == b'"' {
                in_double = false;
            }
        } else if in_single {
            if b == b'\'' {
                in_single = false;
            }
        } else {
            match b {
                b'"' => in_double = true,
                b'\'' => in_single = true,
                b'{' => brace_depth += 1,
                b'}' => brace_depth = brace_depth.saturating_sub(1),
                _ if b == delim && brace_depth == 0 => {
                    parts.push(&s[start..i]);
                    start = i + 1;
                }
                _ => {}
            }
        }
        i += 1;
    }
    parts.push(&s[start..]);
    parts
}

fn split_first_eq_outside_quotes(s: &str) -> Option<(&str, &str)> {
    let bytes = s.as_bytes();
    let mut in_double = false;
    let mut in_single = false;
    let mut i = 0usize;
    while i < bytes.len() {
        let b = bytes[i];
        if in_double {
            if b == b'\\' {
                i += 2;
                continue;
            }
            if b == b'"' {
                in_double = false;
            }
        } else if in_single {
            if b == b'\'' {
                in_single = false;
            }
        } else {
            match b {
                b'"' => in_double = true,
                b'\'' => in_single = true,
                b'=' => return Some((&s[..i], &s[i + 1..])),
                _ => {}
            }
        }
        i += 1;
    }
    None
}

fn brace_delta_outside_quotes(s: &str) -> isize {
    let bytes = s.as_bytes();
    let mut in_double = false;
    let mut in_single = false;
    let mut delta = 0isize;
    let mut i = 0usize;
    while i < bytes.len() {
        let b = bytes[i];
        if in_double {
            if b == b'\\' {
                i += 2;
                continue;
            }
            if b == b'"' {
                in_double = false;
            }
        } else if in_single {
            if b == b'\'' {
                in_single = false;
            }
        } else {
            match b {
                b'"' => in_double = true,
                b'\'' => in_single = true,
                b'{' => delta += 1,
                b'}' => delta -= 1,
                _ => {}
            }
        }
        i += 1;
    }
    delta
}

/// Parses local `{ path = "..." }` dependencies from `[deps]`, `[deps.<name>]`,
/// `[dependencies]`, or `[dependencies.<name>]` sections in a `kova.toml` manifest.
fn parse_local_path_deps(toml_text: &str) -> Vec<String> {
    #[derive(Clone, Copy, PartialEq, Eq)]
    enum Section {
        Other,
        DepsTable,
        DepSubtable,
    }

    let mut section = Section::Other;
    let mut paths = Vec::new();
    let mut lines = toml_text.lines();

    while let Some(raw_line) = lines.next() {
        let trimmed = strip_toml_comment(raw_line).trim();
        if trimmed.is_empty() {
            continue;
        }
        if let Some(header) = trimmed.strip_prefix('[').and_then(|s| s.strip_suffix(']')) {
            let h = header.trim();
            if h.starts_with('[') && h.ends_with(']') {
                section = Section::Other;
            } else if h == "deps" || h == "dependencies" {
                section = Section::DepsTable;
            } else if h.starts_with("deps.") || h.starts_with("dependencies.") {
                section = Section::DepSubtable;
            } else {
                section = Section::Other;
            }
            continue;
        }

        if section == Section::Other {
            continue;
        }

        let mut stmt = trimmed.to_string();
        let mut depth = brace_delta_outside_quotes(&stmt);
        while depth > 0 {
            let Some(next_raw) = lines.next() else {
                break;
            };
            let next_clean = strip_toml_comment(next_raw).trim();
            if !next_clean.is_empty() {
                stmt.push(' ');
                stmt.push_str(next_clean);
                depth += brace_delta_outside_quotes(next_clean);
            }
        }

        let Some((lhs, rhs)) = split_first_eq_outside_quotes(&stmt) else {
            continue;
        };
        let key = lhs.trim();
        let val = rhs.trim();

        match section {
            Section::DepsTable => {
                if let Some(inner) = val.strip_prefix('{').and_then(|v| v.strip_suffix('}')) {
                    for entry in split_outside_quotes(inner, b',') {
                        if let Some((ek, ev)) = split_first_eq_outside_quotes(entry) {
                            if ek.trim() == "path" {
                                if let Some(p) = parse_toml_string(ev) {
                                    paths.push(p);
                                }
                            }
                        }
                    }
                } else if key.ends_with(".path") {
                    if let Some(p) = parse_toml_string(val) {
                        paths.push(p);
                    }
                }
            }
            Section::DepSubtable => {
                if key == "path" {
                    if let Some(p) = parse_toml_string(val) {
                        paths.push(p);
                    }
                }
            }
            Section::Other => {}
        }
    }

    paths
}

fn watch_src_recursive(dir: &Path, emitted: &mut HashSet<PathBuf>) {
    emit_watch(dir, emitted);
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    let mut paths: Vec<PathBuf> = entries.filter_map(|e| e.ok().map(|e| e.path())).collect();
    paths.sort();
    for p in paths {
        if p.is_dir() {
            let hidden = p
                .file_name()
                .and_then(|n| n.to_str())
                .is_some_and(|n| n.starts_with('.'));
            if !hidden {
                watch_src_recursive(&p, emitted);
            }
        } else if p.is_file() {
            let ext = p.extension().and_then(|s| s.to_str());
            let name = p.file_name().and_then(|s| s.to_str());
            if matches!(ext, Some("kova") | Some("h") | Some("c")) || name == Some("c.h") {
                emit_watch(&p, emitted);
            }
        }
    }
}

fn watch_kova_package_graph(
    pkg_dir: &Path,
    visited: &mut HashSet<PathBuf>,
    emitted: &mut HashSet<PathBuf>,
) {
    let canon = match fs::canonicalize(pkg_dir) {
        Ok(c) => c,
        Err(_) => {
            emit_watch(pkg_dir, emitted);
            return;
        }
    };
    if !visited.insert(canon.clone()) {
        return;
    }

    // Watch package root dir so adding/removing kova.toml, kova.lock, c.h, or src/ invalidates Cargo.
    emit_watch(&canon, emitted);
    for root_file in ["kova.toml", "kova.lock", "c.h"] {
        let p = canon.join(root_file);
        if p.is_file() {
            emit_watch(&p, emitted);
        }
    }
    let src_dir = canon.join("src");
    if src_dir.is_dir() {
        watch_src_recursive(&src_dir, emitted);
    }

    let manifest_path = canon.join("kova.toml");
    let Ok(toml_text) = fs::read_to_string(&manifest_path) else {
        return;
    };
    let mut dep_dirs: Vec<PathBuf> = parse_local_path_deps(&toml_text)
        .into_iter()
        .map(|rel| canon.join(rel))
        .collect();
    dep_dirs.sort();
    for dep_dir in dep_dirs {
        watch_kova_package_graph(&dep_dir, visited, emitted);
    }
}

struct StreamingSha256 {
    h: [u32; 8],
    buf: [u8; 64],
    buf_len: usize,
    total_len: u64,
}

impl StreamingSha256 {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];

    fn new() -> Self {
        Self {
            h: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
                0x5be0cd19,
            ],
            buf: [0u8; 64],
            buf_len: 0,
            total_len: 0,
        }
    }

    fn compress(h: &mut [u32; 8], chunk: &[u8]) {
        let mut w = [0u32; 64];
        for (i, slot) in w.iter_mut().enumerate().take(16) {
            let j = i * 4;
            *slot = u32::from_be_bytes([chunk[j], chunk[j + 1], chunk[j + 2], chunk[j + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = *h;
        for (&wi, &ki) in w.iter().zip(Self::K.iter()) {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(ki)
                .wrapping_add(wi);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        for (slot, val) in h.iter_mut().zip([a, b, c, d, e, f, g, hh]) {
            *slot = slot.wrapping_add(val);
        }
    }

    fn update(&mut self, mut data: &[u8]) {
        self.total_len = self.total_len.wrapping_add(data.len() as u64);
        if self.buf_len > 0 {
            let take = (64 - self.buf_len).min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                Self::compress(&mut self.h, &self.buf);
                self.buf_len = 0;
            }
        }
        let mut chunks = data.chunks_exact(64);
        for chunk in &mut chunks {
            Self::compress(&mut self.h, chunk);
        }
        let rem = chunks.remainder();
        if !rem.is_empty() {
            self.buf[..rem.len()].copy_from_slice(rem);
            self.buf_len = rem.len();
        }
    }

    fn finalize_hex(mut self) -> String {
        let bit_len = self.total_len.wrapping_mul(8);
        self.buf[self.buf_len] = 0x80;
        self.buf_len += 1;
        if self.buf_len > 56 {
            self.buf[self.buf_len..64].fill(0);
            Self::compress(&mut self.h, &self.buf);
            self.buf_len = 0;
        }
        self.buf[self.buf_len..56].fill(0);
        self.buf[56..64].copy_from_slice(&bit_len.to_be_bytes());
        Self::compress(&mut self.h, &self.buf);

        let mut out = String::with_capacity(64);
        for word in self.h {
            use std::fmt::Write;
            let _ = write!(&mut out, "{word:08x}");
        }
        out
    }
}

fn sha256_file(p: &Path) -> String {
    let Ok(mut file) = fs::File::open(p) else {
        return "missing".to_string();
    };
    let mut hasher = StreamingSha256::new();
    let mut buf = [0u8; 64 * 1024];
    loop {
        match file.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => hasher.update(&buf[..n]),
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => return "missing".to_string(),
        }
    }
    hasher.finalize_hex()
}

fn is_executable_file(p: &Path) -> bool {
    let Ok(meta) = fs::metadata(p) else {
        return false;
    };
    if !meta.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        (meta.permissions().mode() & 0o111) != 0
    }
    #[cfg(not(unix))]
    {
        true
    }
}

fn file_identity_meta(p: &Path) -> String {
    match fs::metadata(p) {
        Ok(meta) => {
            let mtime = meta
                .modified()
                .ok()
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                .map(|d| format!("{}.{:09}", d.as_secs(), d.subsec_nanos()))
                .unwrap_or_else(|| "0".to_string());
            format!("len={},mtime={mtime}", meta.len())
        }
        Err(_) => "missing".to_string(),
    }
}

fn watch_resolved_binary(bin: &str, emitted: &mut HashSet<PathBuf>) -> Option<ResolvedBinary> {
    let p = Path::new(bin);
    let raw = if p.is_absolute() || p.components().count() > 1 {
        if !is_executable_file(p) {
            return None;
        }
        let abs = if p.is_absolute() {
            p.to_path_buf()
        } else {
            env::current_dir().ok()?.join(p)
        };
        if fs::read_link(&abs).is_ok() {
            if let Some(parent) = abs.parent() {
                if parent.is_dir() {
                    let parent_canon =
                        fs::canonicalize(parent).unwrap_or_else(|_| parent.to_path_buf());
                    emit_watch(&parent_canon, emitted);
                }
            }
        }
        abs
    } else {
        let path_os = env::var_os("PATH")?;
        let cwd = env::current_dir().ok();
        let mut prefix_dirs = Vec::new();
        let mut found = None;
        for entry in env::split_paths(&path_os) {
            let dir = if entry.as_os_str().is_empty() {
                match &cwd {
                    Some(c) => c.clone(),
                    None => continue,
                }
            } else if entry.is_absolute() {
                entry
            } else {
                match &cwd {
                    Some(c) => c.join(entry),
                    None => continue,
                }
            };
            if dir.is_dir() {
                prefix_dirs.push(dir.clone());
            }
            let cand = dir.join(bin);
            if is_executable_file(&cand) {
                found = Some(cand);
                break;
            }
        }
        let resolved = found?;
        // R3-015: Watch every existing PATH directory preceding (and including) the winning
        // directory so dropping a new shadowing wrapper earlier in PATH re-runs build.rs even
        // when the PATH string itself does not change.
        for dir in prefix_dirs {
            let dir_canon = fs::canonicalize(&dir).unwrap_or_else(|_| dir.clone());
            emit_watch(&dir_canon, emitted);
            if dir != dir_canon && dir.is_absolute() {
                emit_watch(&dir, emitted);
            }
        }
        resolved
    };

    if raw.is_absolute() && raw.is_file() {
        emit_watch(&raw, emitted);
    }
    let canon = fs::canonicalize(&raw).unwrap_or_else(|_| raw.clone());
    if canon != raw && canon.is_absolute() && canon.is_file() {
        emit_watch(&canon, emitted);
    }
    let symlink_target = fs::read_link(&raw)
        .map(|t| t.display().to_string())
        .unwrap_or_else(|_| "none".to_string());
    let raw_sha256 = sha256_file(&raw);
    let canon_sha256 = if canon == raw {
        raw_sha256.clone()
    } else {
        sha256_file(&canon)
    };
    Some(ResolvedBinary {
        raw,
        canon,
        symlink_target,
        raw_sha256,
        canon_sha256,
    })
}

fn query_binary_version(bin: &Path, label: &str) -> String {
    let out = Command::new(bin)
        .arg("--version")
        .output()
        .unwrap_or_else(|e| {
            panic!(
                "failed to execute `{label} --version` at `{}`: {e}",
                bin.display()
            )
        });
    if !out.status.success() {
        let stdout = String::from_utf8_lossy(&out.stdout);
        let stderr = String::from_utf8_lossy(&out.stderr);
        panic!(
            "`{label} --version` at `{}` failed (status={}):\n{stdout}\n{stderr}",
            bin.display(),
            out.status
        );
    }
    let stdout = String::from_utf8_lossy(&out.stdout);
    let stderr = String::from_utf8_lossy(&out.stderr);
    stdout
        .lines()
        .chain(stderr.lines())
        .map(str::trim)
        .find(|l| !l.is_empty())
        .unwrap_or("unknown")
        .to_string()
}

fn env_truthy(name: &str) -> bool {
    matches!(
        env::var(name).ok().as_deref(),
        Some("1") | Some("true") | Some("TRUE") | Some("yes")
    )
}

fn main() {
    let target = env::var("TARGET").expect("TARGET");
    let host = env::var("HOST").expect("HOST");
    validate_target(&target, &host);

    for var in [
        "PATH",
        "AQ_KOVA_VERIFY",
        "AQ_KOVA_PROVED",
        "AQ_KOVA_SOLVER",
        "KOVA_BIN",
        "KOVA_PROVED_BIN",
        "KOVA_PROVED_LOG",
        "KPROVE_BIN",
    ] {
        println!("cargo:rerun-if-env-changed={var}");
    }

    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR"));
    let kova_ffi_dir = manifest_dir
        .join("../kova_ffi")
        .canonicalize()
        .expect("locate rust_bridge/kova_ffi");
    let lang_root = manifest_dir
        .join("../..")
        .canonicalize()
        .expect("locate lang root");

    let mut visited_pkgs = HashSet::new();
    let mut emitted_watches = HashSet::new();
    watch_kova_package_graph(&kova_ffi_dir, &mut visited_pkgs, &mut emitted_watches);

    let out_dir = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR"));
    let kova_out_dir = out_dir.join("kova_lib");
    fs::create_dir_all(&kova_out_dir).expect("create OUT_DIR/kova_lib");

    let use_proved = env_truthy("AQ_KOVA_PROVED");
    let run_verify = use_proved || env_truthy("AQ_KOVA_VERIFY");
    let profile = env::var("PROFILE").unwrap_or_else(|_| "debug".to_string());
    let is_release = profile == "release" || use_proved;

    let cert_path = out_dir.join("aq_bridge.kproof");

    let kprove_bin = env::var("KPROVE_BIN").unwrap_or_else(|_| {
        lang_root
            .join("kprove/kova-out/release/kprove")
            .display()
            .to_string()
    });
    let resolved_kprove = if run_verify {
        watch_resolved_binary(&kprove_bin, &mut emitted_watches)
    } else {
        None
    };

    let kova_bin = if use_proved {
        env::var("KOVA_PROVED_BIN").unwrap_or_else(|_| {
            lang_root
                .join("kova_fork/src_work/kova-out/release/kova_proved")
                .display()
                .to_string()
        })
    } else {
        env::var("KOVA_BIN").unwrap_or_else(|_| "kova".to_string())
    };
    let kova = watch_resolved_binary(&kova_bin, &mut emitted_watches).unwrap_or_else(|| {
        panic!("could not locate executable `{kova_bin}` (check PATH / KOVA_BIN / KOVA_PROVED_BIN)")
    });
    let kova_version = query_binary_version(&kova.raw, &kova_bin);

    let kprove_stamp = if run_verify {
        let kp = resolved_kprove.as_ref().unwrap_or_else(|| {
            panic!("could not locate executable kprove `{kprove_bin}` (check PATH / KPROVE_BIN)")
        });
        format!(
            "raw={};symlink={};canon={};raw_sha256={};canon_sha256={};meta={}",
            kp.raw.display(),
            kp.symlink_target,
            kp.canon.display(),
            kp.raw_sha256,
            kp.canon_sha256,
            file_identity_meta(&kp.canon)
        )
    } else {
        "inactive".to_string()
    };

    let toolchain_stamp = format!(
        "target={target}\nprofile={profile}\nuse_proved={use_proved}\nrun_verify={run_verify}\nkova_input={kova_bin}\nkova_raw={}\nkova_symlink_target={}\nkova_canonical={}\nkova_raw_sha256={}\nkova_canonical_sha256={}\nkova_version={kova_version}\nkova_meta={}\nkprove={kprove_stamp}\n",
        kova.raw.display(),
        kova.symlink_target,
        kova.canon.display(),
        kova.raw_sha256,
        kova.canon_sha256,
        file_identity_meta(&kova.canon),
    );
    let stamp_path = out_dir.join("toolchain.stamp");
    let prev_stamp = fs::read_to_string(&stamp_path).ok();
    if prev_stamp.as_deref() != Some(toolchain_stamp.as_str()) {
        for stale in [
            kova_out_dir.join("aq_bridge.h"),
            kova_out_dir.join("libaq_bridge.a"),
            kova_out_dir.join("libaq_bridge.dylib"),
            cert_path.clone(),
        ] {
            let _ = fs::remove_file(&stale);
        }
    }

    if run_verify {
        let kp = resolved_kprove.expect("validated kprove binary");
        let solver = env::var("AQ_KOVA_SOLVER").unwrap_or_else(|_| "z3".to_string());
        let mut cmd = Command::new(&kp.raw);
        cmd.arg("--package")
            .arg("--audit-callers")
            .arg(format!("--solver={solver}"));
        if use_proved {
            cmd.arg(format!("--emit-proof-cert={}", cert_path.display()));
        }
        cmd.arg(&kova_ffi_dir);

        let output = cmd.output().unwrap_or_else(|e| {
            panic!("failed to execute kprove at `{}`: {e}", kp.raw.display());
        });
        let stdout = String::from_utf8_lossy(&output.stdout);
        let stderr = String::from_utf8_lossy(&output.stderr);
        if !output.status.success() {
            panic!("kprove verification failed for aq_bridge:\n{stdout}\n{stderr}");
        }
        if stdout.contains("AUDIT [ffi-boundary-requires]") {
            panic!(
                "kprove boundary audit found unproved FFI preconditions on export c fn:\n{stdout}"
            );
        }
    }

    let mut build_cmd = Command::new(&kova.raw);
    build_cmd.current_dir(&kova_ffi_dir).arg("build");
    if is_release {
        build_cmd.arg("--release");
    }
    build_cmd.arg(format!("--out-dir={}", kova_out_dir.display()));
    if use_proved {
        build_cmd.env("KOVA_PROVED_CERT", &cert_path);
        if env_truthy("KOVA_PROVED_LOG") {
            build_cmd.env("KOVA_PROVED_LOG", "1");
        }
    }

    let build_out = build_cmd.output().unwrap_or_else(|e| {
        panic!(
            "failed to execute `{} build` in `{}`: {e}",
            kova.raw.display(),
            kova_ffi_dir.display()
        );
    });
    if !build_out.status.success() {
        let stdout = String::from_utf8_lossy(&build_out.stdout);
        let stderr = String::from_utf8_lossy(&build_out.stderr);
        panic!("`{} build` failed:\n{stdout}\n{stderr}", kova.raw.display());
    }
    if use_proved && env_truthy("KOVA_PROVED_LOG") {
        let stderr = String::from_utf8_lossy(&build_out.stderr);
        let verified_count = stderr
            .lines()
            .filter(|l| l.contains("kova-proved: verified cert"))
            .count();
        let rejected_count = stderr
            .lines()
            .filter(|l| l.contains("kova-proved:") && !l.contains("verified cert"))
            .count();
        println!(
            "cargo:warning=kova_proved: verified={verified_count} rejected_or_stale={rejected_count}"
        );
    }

    let header_path = kova_out_dir.join("aq_bridge.h");
    let header_text = fs::read_to_string(&header_path)
        .unwrap_or_else(|e| panic!("expected generated header `{}`: {e}", header_path.display()));
    assert!(
        header_text.contains(EXPECTED_ABI_DEFINE),
        "ABI mismatch in `{}`: missing `{EXPECTED_ABI_DEFINE}`",
        header_path.display()
    );

    let stamp_tmp = out_dir.join("toolchain.stamp.tmp");
    fs::write(&stamp_tmp, &toolchain_stamp).expect("write OUT_DIR/toolchain.stamp.tmp");
    fs::rename(&stamp_tmp, &stamp_path).expect("commit OUT_DIR/toolchain.stamp");

    println!("cargo:rustc-link-search=native={}", kova_out_dir.display());
    println!("cargo:rustc-link-lib=static=aq_bridge");

    // Forward any system libraries listed in the Kova header's `// Link libaq_bridge.a with ...` line.
    for line in header_text.lines().take(5) {
        if let Some(rest) = line.strip_prefix("// Link libaq_bridge.a with ") {
            let before_comma = rest.split(',').next().unwrap_or(rest);
            for tok in before_comma.split_whitespace() {
                if let Some(lib) = tok.strip_prefix("-l") {
                    let clean = lib.trim_end_matches('.');
                    if !clean.is_empty() {
                        println!("cargo:rustc-link-lib={clean}");
                    }
                }
            }
        }
    }
}
