use std::env;
use std::fs;
#[cfg(unix)]
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::UNIX_EPOCH;

const EXPECTED_ABI_DEFINE: &str = "#define AQ_BRIDGE_ABI_VERSION UINT32_C(2)";
const SUPPORTED_TARGET: &str = "aarch64-apple-darwin";

fn validate_target(target: &str, host: &str) {
    if target != SUPPORTED_TARGET || host != target {
        panic!(
            "aq_kova_bridge currently supports native {SUPPORTED_TARGET} host==target builds; got target={target}, host={host}"
        );
    }
}

fn watch_dir_recursive(dir: &Path) {
    println!("cargo:rerun-if-changed={}", dir.display());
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
                watch_dir_recursive(&p);
            }
        } else if p.is_file() {
            let ext = p.extension().and_then(|s| s.to_str());
            let name = p.file_name().and_then(|s| s.to_str());
            if ext == Some("kova") || name == Some("c.h") || ext == Some("h") {
                println!("cargo:rerun-if-changed={}", p.display());
            }
        }
    }
}

fn watch_kova_tree(dir: &Path) {
    // Watch the package root directory so creating or deleting `kova.toml` or `c.h` invalidates Cargo.
    println!("cargo:rerun-if-changed={}", dir.display());
    for root_file in ["kova.toml", "c.h"] {
        let p = dir.join(root_file);
        if p.is_file() {
            println!("cargo:rerun-if-changed={}", p.display());
        }
    }
    let src_dir = dir.join("src");
    if src_dir.is_dir() {
        watch_dir_recursive(&src_dir);
    }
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

fn resolve_binary_path(bin: &str) -> Option<PathBuf> {
    let p = Path::new(bin);
    if p.is_absolute() || p.components().count() > 1 {
        return is_executable_file(p).then(|| p.to_path_buf());
    }
    let path_os = env::var_os("PATH")?;
    for entry in env::split_paths(&path_os) {
        let cand = entry.join(bin);
        if is_executable_file(&cand) {
            return Some(cand);
        }
    }
    None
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

fn watch_resolved_binary(bin: &str) -> Option<(PathBuf, PathBuf)> {
    let raw = resolve_binary_path(bin)?;
    if raw.is_absolute() && raw.is_file() {
        println!("cargo:rerun-if-changed={}", raw.display());
    }
    let canon = fs::canonicalize(&raw).unwrap_or_else(|_| raw.clone());
    if canon != raw && canon.is_absolute() && canon.is_file() {
        println!("cargo:rerun-if-changed={}", canon.display());
    }
    Some((raw, canon))
}

fn query_binary_version(bin: &Path, label: &str) -> String {
    let out = Command::new(bin)
        .arg("--version")
        .output()
        .unwrap_or_else(|e| panic!("failed to execute `{label} --version` at `{}`: {e}", bin.display()));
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
    let aq_core_dir = manifest_dir
        .join("../../aq_pilot/core")
        .canonicalize()
        .expect("locate aq_pilot/core");
    let lang_root = manifest_dir
        .join("../..")
        .canonicalize()
        .expect("locate lang root");

    watch_kova_tree(&kova_ffi_dir);
    watch_kova_tree(&aq_core_dir);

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
    let resolved_kprove = watch_resolved_binary(&kprove_bin);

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
    let (kova_raw, kova_canon) = watch_resolved_binary(&kova_bin).unwrap_or_else(|| {
        panic!("could not locate executable `{kova_bin}` (check PATH / KOVA_BIN / KOVA_PROVED_BIN)")
    });
    let kova_version = query_binary_version(&kova_raw, &kova_bin);

    let kprove_stamp = if run_verify {
        let (kp_raw, kp_canon) = resolved_kprove.clone().unwrap_or_else(|| {
            panic!("could not locate executable kprove `{kprove_bin}` (check PATH / KPROVE_BIN)")
        });
        format!(
            "raw={};canon={};meta={}",
            kp_raw.display(),
            kp_canon.display(),
            file_identity_meta(&kp_canon)
        )
    } else {
        "inactive".to_string()
    };

    let toolchain_stamp = format!(
        "target={target}\nprofile={profile}\nuse_proved={use_proved}\nrun_verify={run_verify}\nkova_input={kova_bin}\nkova_raw={}\nkova_canonical={}\nkova_version={kova_version}\nkova_meta={}\nkprove={kprove_stamp}\n",
        kova_raw.display(),
        kova_canon.display(),
        file_identity_meta(&kova_canon),
    );
    let stamp_path = out_dir.join("toolchain.stamp");
    let prev_stamp = fs::read_to_string(&stamp_path).ok();
    if prev_stamp.as_deref() != Some(toolchain_stamp.as_str()) {
        // Toolchain identity changed (e.g. PATH resolution switched compiler binary or version).
        // Remove stale generated artifacts so the fresh build + ABI check cannot see leftovers.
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
        let (kp_raw, _) = resolved_kprove.expect("validated kprove binary");
        let solver = env::var("AQ_KOVA_SOLVER").unwrap_or_else(|_| "z3".to_string());
        let mut cmd = Command::new(&kp_raw);
        cmd.arg("--package")
            .arg("--audit-callers")
            .arg(format!("--solver={solver}"));
        if use_proved {
            cmd.arg(format!("--emit-proof-cert={}", cert_path.display()));
        }
        cmd.arg(&kova_ffi_dir);

        let output = cmd.output().unwrap_or_else(|e| {
            panic!("failed to execute kprove at `{}`: {e}", kp_raw.display());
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

    let mut build_cmd = Command::new(&kova_raw);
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
            kova_raw.display(),
            kova_ffi_dir.display()
        );
    });
    if !build_out.status.success() {
        let stdout = String::from_utf8_lossy(&build_out.stdout);
        let stderr = String::from_utf8_lossy(&build_out.stderr);
        panic!("`{} build` failed:\n{stdout}\n{stderr}", kova_raw.display());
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
