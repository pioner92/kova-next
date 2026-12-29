#!/usr/bin/env python3
"""PRE-01: semantic invalidation of otherwise matching v4 certificates.

Uses a deliberately fabricated, local certificate to test check-elision
mechanics, not to assert that checked_inc is mathematically proved. If an old
fork is supplied it seeds its existing code/no-op caches before upgrading.
"""

import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile


SEMANTICS = "@meta\tprover_semantics\tdirect-vir-v10\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kova-proved", required=True)
    parser.add_argument("--old-fork")
    args = parser.parse_args()

    def binary(name):
        path = shutil.which(name)
        if path is None:
            parser.error(f"not an executable: {name}")
        return str(Path(path).resolve())

    candidate = binary(args.kova_proved)
    old = binary(args.old_fork) if args.old_fork else None
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        target = "macos-arm64"
    elif platform.system() == "Linux" and platform.machine() in ("aarch64", "arm64"):
        target = "linux-arm64"
    elif platform.system() == "Linux" and platform.machine() == "x86_64":
        target = "linux-x86_64"
    else:
        parser.error("unsupported fixture target")

    def require(ok, detail):
        if not ok:
            raise AssertionError(detail)

    with tempfile.TemporaryDirectory(prefix="kova-proof-semantics-") as temp:
        root = Path(temp)
        pkg = root / "fixture"
        (pkg / "src").mkdir(parents=True)
        toml = pkg / "kova.toml"
        source = pkg / "src/main.kova"
        toml.write_text('name = "proof_semantics"\nversion = "0.1.0"\n')
        source.write_text('''import std
import std::stdout

fn checked_inc(x: i64) i64 {
    return x + 1
}

fn main(args: []String, io: std::Io) !std::IoError {
    let x: i64
    if args.len() > 1 && args[1] == "overflow" {
        x = i64.MAX
    } else {
        x = 41
    }
    let y: i64 = checked_inc(x)
    try stdout::print("y=${y}\\n", io)
}
''')
        digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        base_cert = ("kprove-cert-v4\n"
                     "@meta\tkova_version\t0.3.1\n"
                     f"@meta\ttarget\t{target}\n"
                     "@meta\tdep_count\t2\n"
                     f"@dep\t{toml.resolve()}\t{digest(toml)}\n"
                     f"@dep\t{source.resolve()}\t{digest(source)}\n"
                     f"{source.resolve()}\tchecked_inc\t{digest(source)}\n")
        cert = root / "cert.kproof"
        out = pkg / "kova-out/release/proof_semantics"
        cache = root / "cache"
        cache.mkdir()
        # One shared cache and destination throughout, across old/new tools.
        env = {**os.environ, "XDG_CACHE_HOME": str(cache), "KOVA_PROVED_CERT": str(cert)}
        env.pop("KOVA_PROVED_LOG", None)

        def build(exe, log=False, cold=False):
            args = [exe, "build", "--release"]
            if cold:
                args.append("--no-cache")
            p = subprocess.run(args, cwd=pkg, env={**env, "KOVA_PROVED_LOG": "1" if log else "0"}, text=True, capture_output=True, timeout=120)
            require(p.returncode == 0 and out.is_file(), p.stdout + p.stderr)
            return p

        def execute(*args):
            return subprocess.run([str(out), *args], cwd=pkg, env=env, text=True, capture_output=True, timeout=10)

        def check_normal():
            p = execute()
            require(p.returncode == 0 and p.stdout == "y=42\n", p.stdout + p.stderr)

        def check_trap():
            check_normal()
            p = execute("overflow")
            require(p.returncode != 0 and p.stdout == "" and re.search(r"overflow", p.stderr, re.I), f"expected runtime overflow trap rc={p.returncode}: {p.stdout} {p.stderr}")

        def check_elided():
            check_normal()
            p = execute("overflow")
            require(p.returncode == 0 and p.stdout == "y=-9223372036854775808\n", f"expected known elided result rc={p.returncode}: {p.stdout} {p.stderr}")

        def with_semantics(value):
            return base_cert.replace("kprove-cert-v4\n", "kprove-cert-v4\n" + value, 1)

        outcomes = []

        def check(label, run):
            try:
                run()
                print(f"PASS [{label}]", flush=True)
                outcomes.append(True)
            except Exception as exc:
                print(f"FAIL [{label}] {exc}", flush=True)
                outcomes.append(False)

        def old_to_new():
            cert.write_text(base_cert)
            if old:
                p = build(old, log=True)
                require("verified cert" in p.stderr, p.stderr)
                check_elided()
                # Seed the old tool's ordinary warm no-op path too.
                build(old)
                check_elided()
            build(candidate)
            check_trap()
            build(candidate)
            check_trap()
            p = build(candidate, log=True)
            require("missing required @meta fields" in p.stderr and "prover_semantics" in p.stderr and "verified cert" not in p.stderr, p.stderr)
            check_trap()

        def valid():
            cert.write_text(with_semantics(SEMANTICS))
            p = build(candidate, log=True)
            require("verified cert" in p.stderr, p.stderr)
            check_elided()
            build(candidate)
            check_elided()

        def invalid(meta, msg):
            cert.write_text(with_semantics(meta))
            build(candidate)
            check_trap()
            warm_sha = digest(out)
            p = build(candidate, log=True, cold=True)
            require(msg in p.stderr and "verified cert" not in p.stderr, p.stderr)
            check_trap()
            require(digest(out) == warm_sha, "safe warm/no-cache binaries differ")

        check("legacy-v4-old-to-new-cache", old_to_new)
        check("exact-v10-accepted", valid)
        check("stale-v9-rejected", lambda: invalid(SEMANTICS.replace("v10", "v9"), "invalid or duplicate cert prover_semantics"))
        check("duplicate-v10-rejected", lambda: invalid(SEMANTICS + SEMANTICS, "invalid or duplicate cert prover_semantics"))
        check("legacy-missing-after-valid-rejected", lambda: invalid("", "missing required @meta fields"))
        check("exact-v10-restored", valid)
        print(f"{sum(outcomes)}/{len(outcomes)} groups passed")
        return 0 if all(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
