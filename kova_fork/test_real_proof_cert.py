#!/usr/bin/env python3
"""A genuine proof-to-native release test on macOS ARM64 (no fabricated certs)."""
import argparse
import os
import platform
from pathlib import Path
import shutil
import subprocess
import tempfile

if not __debug__:
    raise RuntimeError("Assertions must be enabled for this regression test")

SOURCE = '''//@ requires i < xs.len()
//@ ensures result == xs[i]
//@ no_panic
fn private_at(xs: []u32, i: usize) u32 {
    return xs[i]
}

//@ no_panic
export c fn choose(xs: []u32, i: usize) u32 {
    if i < xs.len() {
        return private_at(xs, i)
    }
    return 0
}

//@ requires a < 100
//@ ensures result == a + 1
//@ no_panic
fn private_inc(a: u32) u32 {
    return a + 1
}

//@ no_panic
export c fn safe_inc(a: u32) u32 {
    if a < 100 {
        return private_inc(a)
    }
    return 0
}

//@ requires i < xs.len()
//@ no_panic
export c fn externally_contracted(xs: []u32, i: usize) u32 {
    return xs[i]
}
'''
DRIVER = '''#include <assert.h>
#include <stdint.h>
#include <stddef.h>
extern uint32_t choose(const uint32_t*,size_t,size_t);
extern uint32_t safe_inc(uint32_t);
extern uint32_t externally_contracted(const uint32_t*,size_t,size_t);
int main(void) {
  const uint32_t a[] = {7,21,42};
  for(size_t n=0;n<=3;++n)for(size_t i=0;i<6;++i)assert(choose(a,n,i)==(i<n?a[i]:0));
  for(uint32_t x=0;x<200;++x)assert(safe_inc(x)==(x<100?x+1:0));
  assert(safe_inc(UINT32_MAX)==0);
  for(size_t i=0;i<3;++i)assert(externally_contracted(a,3,i)==a[i]);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kprove', required=True)
    parser.add_argument('--kova-proved', required=True)
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ('Darwin', 'arm64'):
        parser.error('this assembly witness requires macOS ARM64')
    def exe(value):
        path = shutil.which(value)
        if path is None:
            parser.error(f'executable not found: {value}')
        return str(Path(path).resolve())
    kprove, compiler = exe(args.kprove), exe(args.kova_proved)
    with tempfile.TemporaryDirectory(prefix='kova-real-cert-') as tmp:
        root = Path(tmp).resolve()
        (root / 'src').mkdir()
        src = root / 'src/main.kova'
        src.write_text(SOURCE)
        (root / 'kova.toml').write_text('name = "cert_audit"\nversion = "0.1.0"\n')
        (root / 'driver.c').write_text(DRIVER)
        cert = root / 'cert.kproof'
        env = dict(os.environ, XDG_CACHE_HOME=str(root / 'cache'))
        for key in ('KOVA_PROVED_CERT', 'KOVA_PROVED_LOG'):
            env.pop(key, None)

        def run(*cmd, mode_env=None):
            p = subprocess.run(cmd, cwd=root, env=mode_env or env, text=True, capture_output=True, timeout=120)
            if p.returncode:
                raise AssertionError(f'command failed: {cmd}\n{p.stdout}\n{p.stderr}')
            return p.stdout + p.stderr

        proof = run(kprove, '--package', '--solver=both', '--no-cache', '--audit-callers',
                    f'--emit-proof-cert={cert}', '--summary', str(root))
        expected = {'private_at', 'choose', 'safe_inc', 'private_inc'}
        records = {r.split('\t')[1] for r in cert.read_text().splitlines()[1:] if not r.startswith('@')}
        assert records == expected, (records, proof)
        assert 'ffi-boundary-requires' in proof, proof
        assert 'smt_proved=5' in proof, proof
        print('PASS genuine closed proof and open boundary not certified')

        def body(assembly, name):
            return assembly.split(f'_cert_audit::{name}:\n', 1)[1].split('\n_')[0]

        for mode, option, present in [('checked', '--release', False), ('proved', '--release', True),
                                        ('stale', '--release', True), ('sanitize', '--sanitize', True)]:
            if mode == 'stale':
                src.write_text(SOURCE + '\n// harmless edit invalidates exact source hash\n')
            if mode == 'sanitize':
                src.write_text(SOURCE)
            out = root / mode
            local = dict(env, KOVA_PROVED_LOG='1')
            if present:
                local['KOVA_PROVED_CERT'] = str(cert)
            build = run(compiler, 'build', option, '--no-cache', f'--out-dir={out}', str(root), mode_env=local)
            if mode == 'proved':
                assert all(f':{name}' in build for name in expected), build
                assert 'verified cert' in build and ':externally_contracted' not in build, build
            else:
                assert 'verified cert' not in build, build
            if mode == 'stale':
                assert 'STALE' in build, build
            flags = ['-fsanitize=address,undefined'] if mode == 'sanitize' else []
            run('clang', '-O3', *flags, str(root / 'driver.c'), str(out / 'libcert_audit.a'), '-o', str(out / 'driver'))
            run(str(out / 'driver'))
            if mode != 'sanitize':
                asm = run('otool', '-tvV', str(out / 'libcert_audit.dylib'))
                # The open-boundary function's proof only holds conditional on caller's input;
                # it must still have a bounds check, irrespective of proof-guided optimization elsewhere.
                assert '_kova_index_fail' in body(asm, 'externally_contracted'), mode
                if mode == 'proved':
                    # No dependence on instruction counts: any future static range analysis can
                    # naturally remove the same redundant checks without a certificate.
                    assert '_kova_index_fail' not in body(asm, 'choose'), mode
                    assert '_kova_panic' not in body(asm, 'safe_inc'), mode
            print(f'PASS {mode}: 228 native output assertions')


if __name__ == '__main__':
    main()
