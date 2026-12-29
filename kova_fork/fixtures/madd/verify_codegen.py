#!/usr/bin/env python3
"""Check function-local instructions (exclude C entry guards and runtime)."""
import pathlib, re, sys

if not __debug__:
    raise RuntimeError("Assertions must be enabled for this regression test")
root=pathlib.Path(sys.argv[1])

def functions(p):
    body={}; name=None
    for line in p.read_text().splitlines():
        if line.startswith('_') and line.endswith(':'):
            name=line[:-1]; body[name]=[]
        elif name is not None:
            m=re.match(r'^[0-9a-f]+\s+([a-z][a-z0-9.]*)\b', line)
            if m:
                body[name].append(m[1])
    return body

p=functions(root/'proved/asm.txt'); c=functions(root/'checked/asm.txt')
for sym, expected in [('decimal','madd'),('byte_scan_step','madd'),('signed_numeric','msub'),('wrapping_add','madd'),('wrapping_sub','msub'),('wrap_i32','madd'),('wrap_i64','msub')]:
    ops=p['_madd_probe::'+sym]
    assert expected in ops, (sym, expected, ops)
    if sym in ('decimal','byte_scan_step','signed_numeric'):
        assert expected not in c['_madd_probe::'+sym], (sym, 'unchecked fusion')
for sym in ('mul_left_sub','two_uses','duplicate_prod','wrap_u16'):
    ops=p['_madd_probe::'+sym]
    assert 'mul' in ops and 'madd' not in ops and 'msub' not in ops, (sym,ops)
ops=p['_madd_probe::float_cancel']
assert 'fmul' in ops and 'fadd' in ops and 'fmadd' not in ops and 'fmsub' not in ops
print('PASS: function-local MADD/MSUB, two-use and wrong-order exclusions, floating-point separate rounding')
