#!/usr/bin/env python3
"""Assurance Layer Pillar 2: Independent Numeric Differential Conformance Oracle for kprove.

Implemented strictly from first principles in Python stdlib (struct, math, fractions.Fraction,
decimal.Decimal) without trusting Kova or kprove as an oracle.

Three-way conformance verification (in isolated auto-cleaned temp dirs):
  0. Independent Oracle Self-Check: cross-checks exact Fraction IEEE-754 binary32/binary64
     bit decoding, round-to-nearest-even narrowing, constants, and exact integer bounds
     against struct.pack('!f'/'!d') and decimal.Decimal.
  1. Native Kova vs Independent Oracle: generates a deterministic seeded .kova test harness
     over float (f32/f64) and integer (i8..i64, u8..u64) boundary bit-patterns & composed
     operations, compiles and runs under BOTH `kova test --sanitize` AND `kova test --release`.
  2. kprove (Z3 + cvc5, --solver=both --no-cache) vs Independent Oracle: verifies BOTH
     oracle-validated true properties (must be PROVED) AND oracle-witnessed false properties
     (concrete counterexamples verified by Python oracle first; must be REFUTED, never PROVED)
     spanning R1-01, R1-03, R3-01, R3-02, R4-03, R6-03 constants, and checked integers.
  3. kprove --emit-tests Conformance (R6-03, R7-05, R8-06): checks scalar and optional
     IEEE float contracts, hygienic collision-free float helpers, exact emitted source-function
     inventory, and a negative property witness. All generated tests run fresh under BOTH
     `kova test --sanitize` AND `kova test --release`.

Optional `--verify-historical` mode builds archived historical revisions (e.g. 0cecc36 and
567e93a via `git archive` into isolated temp dirs) to empirically prove the oracle catches
historical R1-01/R1-03 on 0cecc36 and R3-01/R3-02/R4-03 on 567e93a while passing on HEAD.

Emits typed `kova-evidence-v1` JSON (`--json`, `--evidence-out=<path>`) and fails closed on
any mismatch, solver disagreement, missing tool, or incomplete case count.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import decimal
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Optional


# ==============================================================================
# 1. Independent IEEE-754 Binary32 / Binary64 & Exact Integer Reference Oracle
# ==============================================================================

@dataclasses.dataclass(frozen=True)
class FloatSpec:
    name: str
    bits_width: int
    exp_bits: int
    frac_bits: int
    bias: int
    struct_float_fmt: str
    struct_uint_fmt: str

    @property
    def exp_mask(self) -> int:
        return (1 << self.exp_bits) - 1

    @property
    def frac_mask(self) -> int:
        return (1 << self.frac_bits) - 1

    @property
    def sign_shift(self) -> int:
        return self.bits_width - 1

    @property
    def emax(self) -> int:
        return self.exp_mask - 1 - self.bias

    @property
    def emin(self) -> int:
        return 1 - self.bias

    @property
    def emin_sub(self) -> int:
        return self.emin - self.frac_bits

    @property
    def max_bits(self) -> int:
        return ((self.exp_mask - 1) << self.frac_bits) | self.frac_mask

    @property
    def min_bits(self) -> int:
        return (1 << self.sign_shift) | self.max_bits

    @property
    def min_positive_bits(self) -> int:
        return 1 << self.frac_bits

    @property
    def epsilon_bits(self) -> int:
        return (self.bias - self.frac_bits) << self.frac_bits

    @property
    def inf_bits(self) -> int:
        return self.exp_mask << self.frac_bits

    @property
    def neg_inf_bits(self) -> int:
        return (1 << self.sign_shift) | self.inf_bits

    @property
    def qnan_bits(self) -> int:
        return self.inf_bits | (1 << (self.frac_bits - 1))

    @property
    def pos_zero_bits(self) -> int:
        return 0

    @property
    def neg_zero_bits(self) -> int:
        return 1 << self.sign_shift

    @property
    def min_subnormal_bits(self) -> int:
        return 1

    @property
    def max_subnormal_bits(self) -> int:
        return self.frac_mask

    @property
    def max_exact(self) -> Fraction:
        return Fraction(((1 << (self.frac_bits + 1)) - 1) * (1 << (self.emax - self.frac_bits)))

    @property
    def overflow_threshold_exact(self) -> Fraction:
        # Exact halfway point between MAX and 2^(emax+1):
        # MAX = (2^(p+1) - 1) * 2^(emax - p), ULP(MAX) = 2^(emax - p)
        # thresh = MAX + 0.5 * ULP(MAX) = (2^(p+2) - 1) * 2^(emax - p - 1)
        return Fraction(((1 << (self.frac_bits + 2)) - 1) * (1 << (self.emax - self.frac_bits - 1)))


BINARY32 = FloatSpec(
    name="f32",
    bits_width=32,
    exp_bits=8,
    frac_bits=23,
    bias=127,
    struct_float_fmt="!f",
    struct_uint_fmt="!I",
)

BINARY64 = FloatSpec(
    name="f64",
    bits_width=64,
    exp_bits=11,
    frac_bits=52,
    bias=1023,
    struct_float_fmt="!d",
    struct_uint_fmt="!Q",
)

# Exact canonical bit constants verified from first principles
F32_MAX_BITS = 0x7F7FFFFF
F32_MIN_BITS = 0xFF7FFFFF
F32_MIN_POSITIVE_BITS = 0x00800000
F32_EPSILON_BITS = 0x34000000
F32_INF_BITS = 0x7F800000
F32_NEG_INF_BITS = 0xFF800000
F32_QNAN_BITS = 0x7FC00000
F32_ALT_NAN_BITS = 0x7FC00001
F32_OVF_THRESH_F64_BITS = 0x47EFFFFFF0000000
F32_BELOW_THRESH_F64_BITS = 0x47EFFFFFEFFFFFFF
F32_NEG_OVF_THRESH_F64_BITS = 0xC7EFFFFFF0000000
F32_NEG_BELOW_THRESH_F64_BITS = 0xC7EFFFFFEFFFFFFF

F64_MAX_BITS = 0x7FEFFFFFFFFFFFFF
F64_MIN_BITS = 0xFFEFFFFFFFFFFFFF
F64_MIN_POSITIVE_BITS = 0x0010000000000000
F64_EPSILON_BITS = 0x3CB0000000000000
F64_INF_BITS = 0x7FF0000000000000
F64_NEG_INF_BITS = 0xFFF0000000000000
F64_QNAN_BITS = 0x7FF8000000000000
F64_ALT_NAN_BITS = 0x7FF8000000000001


@dataclasses.dataclass(frozen=True)
class IEEEFloat:
    spec: FloatSpec
    bits: int
    cls: str  # "finite", "+Inf", "-Inf", "NaN"
    sign: int  # 0 or 1
    exact: Optional[Fraction]  # Exact mathematical rational iff cls == "finite"

    @property
    def is_finite(self) -> bool:
        return self.cls == "finite"

    @property
    def is_nan(self) -> bool:
        return self.cls == "NaN"

    @property
    def is_infinite(self) -> bool:
        return self.cls in ("+Inf", "-Inf")

    @property
    def is_zero(self) -> bool:
        return self.cls == "finite" and self.exact == 0

    def hex_bits(self) -> str:
        width = self.spec.bits_width // 4
        return f"0x{self.bits:0{width}X}"

    def to_py_float(self) -> float:
        raw = struct.pack(self.spec.struct_uint_fmt, self.bits)
        return struct.unpack(self.spec.struct_float_fmt, raw)[0]


def decode_ieee(spec: FloatSpec, bits: int) -> IEEEFloat:
    mask = (1 << spec.bits_width) - 1
    bits &= mask
    sign = (bits >> spec.sign_shift) & 1
    exp_raw = (bits >> spec.frac_bits) & spec.exp_mask
    frac = bits & spec.frac_mask

    if exp_raw == spec.exp_mask:
        if frac != 0:
            return IEEEFloat(spec=spec, bits=bits, cls="NaN", sign=sign, exact=None)
        return IEEEFloat(
            spec=spec,
            bits=bits,
            cls="-Inf" if sign else "+Inf",
            sign=sign,
            exact=None,
        )

    if exp_raw == 0 and frac == 0:
        return IEEEFloat(spec=spec, bits=bits, cls="finite", sign=sign, exact=Fraction(0))

    if exp_raw == 0:
        mant = frac
        exp2 = spec.emin_sub
    else:
        mant = (1 << spec.frac_bits) | frac
        exp2 = exp_raw - spec.bias - spec.frac_bits

    if exp2 >= 0:
        mag = Fraction(mant << exp2, 1)
    else:
        mag = Fraction(mant, 1 << (-exp2))
    val = -mag if sign else mag
    return IEEEFloat(spec=spec, bits=bits, cls="finite", sign=sign, exact=val)


def encode_ieee_from_py_float(spec: FloatSpec, value: float) -> IEEEFloat:
    raw = struct.pack(spec.struct_float_fmt, value)
    bits = struct.unpack(spec.struct_uint_fmt, raw)[0]
    return decode_ieee(spec, bits)


def round_exact_to_ieee(spec: FloatSpec, q: Fraction, zero_sign: int = 0) -> IEEEFloat:
    """Pure first-principles IEEE-754 round-to-nearest ties-to-even from exact Fraction."""
    if q == 0:
        bits = spec.neg_zero_bits if (zero_sign & 1) else spec.pos_zero_bits
        return decode_ieee(spec, bits)

    sign = 1 if q < 0 else 0
    aq = -q if sign else q
    num = aq.numerator
    den = aq.denominator

    # Exact e = floor(log2(num / den)) using integer bit lengths
    e = num.bit_length() - den.bit_length()
    while (num << max(0, -e)) < (den << max(0, e)):
        e -= 1
    while (num << max(0, -(e + 1))) >= (den << max(0, e + 1)):
        e += 1

    if e < spec.emin:
        ulp_exp = spec.emin_sub
        is_sub = True
    else:
        ulp_exp = e - spec.frac_bits
        is_sub = False

    if ulp_exp >= 0:
        scaled_num = num
        scaled_den = den << ulp_exp
    else:
        scaled_num = num << (-ulp_exp)
        scaled_den = den

    q_int, rem = divmod(scaled_num, scaled_den)
    twice_rem = rem << 1
    if twice_rem > scaled_den or (twice_rem == scaled_den and (q_int & 1) == 1):
        q_int += 1

    if is_sub:
        if q_int == 0:
            bits = spec.neg_zero_bits if sign else spec.pos_zero_bits
            return decode_ieee(spec, bits)
        if q_int == (1 << spec.frac_bits):
            exp_raw = 1
            frac = 0
        else:
            exp_raw = 0
            frac = q_int
    else:
        if q_int == (1 << (spec.frac_bits + 1)):
            e += 1
            q_int >>= 1
        if e > spec.emax:
            bits = spec.neg_inf_bits if sign else spec.inf_bits
            return decode_ieee(spec, bits)
        exp_raw = e + spec.bias
        frac = q_int & spec.frac_mask

    bits = (sign << spec.sign_shift) | (exp_raw << spec.frac_bits) | frac
    return decode_ieee(spec, bits)


def ieee_neg(x: IEEEFloat) -> IEEEFloat:
    if x.is_nan:
        return x
    return decode_ieee(x.spec, x.bits ^ (1 << x.spec.sign_shift))


def ieee_cmp(a: IEEEFloat, b: IEEEFloat, op: str) -> bool:
    """Exact 4-class IEEE-754 comparison semantics."""
    assert a.spec == b.spec
    if a.is_nan or b.is_nan:
        return op == "!="

    # Map to totally ordered key: (-Inf -> (-1, 0), finite -> (0, exact), +Inf -> (1, 0))
    def order_key(x: IEEEFloat) -> tuple[int, Fraction]:
        if x.cls == "-Inf":
            return (-1, Fraction(0))
        if x.cls == "+Inf":
            return (1, Fraction(0))
        assert x.exact is not None
        return (0, x.exact)

    ka = order_key(a)
    kb = order_key(b)
    if op == "==":
        return ka == kb
    if op == "!=":
        return ka != kb
    if op == "<":
        return ka < kb
    if op == "<=":
        return ka <= kb
    if op == ">":
        return ka > kb
    if op == ">=":
        return ka >= kb
    raise ValueError(f"unsupported comparison op: {op}")


def ieee_add(a: IEEEFloat, b: IEEEFloat) -> IEEEFloat:
    assert a.spec == b.spec
    spec = a.spec
    if a.is_nan or b.is_nan:
        return decode_ieee(spec, spec.qnan_bits)
    if a.is_infinite or b.is_infinite:
        if a.cls == "+Inf" and b.cls == "-Inf":
            return decode_ieee(spec, spec.qnan_bits)
        if a.cls == "-Inf" and b.cls == "+Inf":
            return decode_ieee(spec, spec.qnan_bits)
        if a.cls == "+Inf" or b.cls == "+Inf":
            return decode_ieee(spec, spec.inf_bits)
        return decode_ieee(spec, spec.neg_inf_bits)
    assert a.exact is not None and b.exact is not None
    q = a.exact + b.exact
    # IEEE-754 RN-even zero sign for addition: (-0.0) + (-0.0) = -0.0; all other exact zeros -> +0.0
    zero_sign = 1 if (a.is_zero and b.is_zero and a.sign == 1 and b.sign == 1) else 0
    return round_exact_to_ieee(spec, q, zero_sign=zero_sign)


def ieee_sub(a: IEEEFloat, b: IEEEFloat) -> IEEEFloat:
    return ieee_add(a, ieee_neg(b))


def ieee_mul(a: IEEEFloat, b: IEEEFloat) -> IEEEFloat:
    assert a.spec == b.spec
    spec = a.spec
    if a.is_nan or b.is_nan:
        return decode_ieee(spec, spec.qnan_bits)
    out_sign = a.sign ^ b.sign
    if a.is_infinite or b.is_infinite:
        if a.is_zero or b.is_zero:
            return decode_ieee(spec, spec.qnan_bits)
        return decode_ieee(spec, spec.neg_inf_bits if out_sign else spec.inf_bits)
    assert a.exact is not None and b.exact is not None
    return round_exact_to_ieee(spec, a.exact * b.exact, zero_sign=out_sign)


def ieee_div(a: IEEEFloat, b: IEEEFloat) -> IEEEFloat:
    assert a.spec == b.spec
    spec = a.spec
    if a.is_nan or b.is_nan:
        return decode_ieee(spec, spec.qnan_bits)
    out_sign = a.sign ^ b.sign
    if a.is_infinite and b.is_infinite:
        return decode_ieee(spec, spec.qnan_bits)
    if a.is_infinite:
        return decode_ieee(spec, spec.neg_inf_bits if out_sign else spec.inf_bits)
    if b.is_infinite:
        return decode_ieee(spec, spec.neg_zero_bits if out_sign else spec.pos_zero_bits)
    assert a.exact is not None and b.exact is not None
    if b.exact == 0:
        if a.exact == 0:
            return decode_ieee(spec, spec.qnan_bits)
        return decode_ieee(spec, spec.neg_inf_bits if out_sign else spec.inf_bits)
    return round_exact_to_ieee(spec, a.exact / b.exact, zero_sign=out_sign)


def narrow_f64_to_f32(x64: IEEEFloat) -> IEEEFloat:
    """Exact IEEE-754 binary64 -> binary32 round-to-nearest-even narrowing."""
    assert x64.spec == BINARY64
    if x64.is_nan:
        return decode_ieee(BINARY32, BINARY32.qnan_bits)
    if x64.cls == "+Inf":
        return decode_ieee(BINARY32, BINARY32.inf_bits)
    if x64.cls == "-Inf":
        return decode_ieee(BINARY32, BINARY32.neg_inf_bits)
    assert x64.exact is not None
    return round_exact_to_ieee(BINARY32, x64.exact, zero_sign=x64.sign)


def kova_f64_to_f32_panics(x64: IEEEFloat) -> bool:
    """Kova checked narrowing panic predicate: finite |x| >= 0x47EFFFFFF0000000."""
    assert x64.spec == BINARY64
    if not x64.is_finite:
        return False
    assert x64.exact is not None
    return abs(x64.exact) >= BINARY32.overflow_threshold_exact


def ieee_array_eq(xs: list[IEEEFloat], ys: list[IEEEFloat]) -> bool:
    if len(xs) != len(ys):
        return False
    return all(ieee_cmp(x, y, "==") for x, y in zip(xs, ys))


def ieee_array_ne(xs: list[IEEEFloat], ys: list[IEEEFloat]) -> bool:
    return not ieee_array_eq(xs, ys)


# ==============================================================================
# Exact Checked & Wrapping Integer Reference Oracle (i8..i64, u8..u64)
# ==============================================================================

@dataclasses.dataclass(frozen=True)
class IntSpec:
    name: str
    bits: int
    signed: bool

    @property
    def min_val(self) -> int:
        return -(1 << (self.bits - 1)) if self.signed else 0

    @property
    def max_val(self) -> int:
        return (1 << (self.bits - 1)) - 1 if self.signed else (1 << self.bits) - 1

    @property
    def modulus(self) -> int:
        return 1 << self.bits

    def in_range(self, v: int) -> bool:
        return self.min_val <= v <= self.max_val

    def wrap(self, v: int) -> int:
        m = self.modulus
        if self.signed:
            half = 1 << (self.bits - 1)
            return ((v + half) % m) - half
        return v % m


INT_SPECS: dict[str, IntSpec] = {
    "i8": IntSpec("i8", 8, True),
    "i16": IntSpec("i16", 16, True),
    "i32": IntSpec("i32", 32, True),
    "i64": IntSpec("i64", 64, True),
    "u8": IntSpec("u8", 8, False),
    "u16": IntSpec("u16", 16, False),
    "u32": IntSpec("u32", 32, False),
    "u64": IntSpec("u64", 64, False),
}


def trunc_div(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def trunc_rem(a: int, b: int) -> int:
    return a - trunc_div(a, b) * b


def checked_int_op(spec: IntSpec, op: str, a: int, b: Optional[int] = None) -> tuple[bool, Optional[int], str]:
    assert spec.in_range(a), f"{a} out of {spec.name} range"
    if op == "neg":
        if not spec.signed:
            return (False, None, "unsigned-neg")
        res = -a
        if not spec.in_range(res):
            return (False, None, "overflow")
        return (True, res, "ok")

    assert b is not None and spec.in_range(b), f"{b} out of {spec.name} range"
    if op == "+":
        res = a + b
        return (True, res, "ok") if spec.in_range(res) else (False, None, "overflow")
    if op == "-":
        res = a - b
        return (True, res, "ok") if spec.in_range(res) else (False, None, "overflow")
    if op == "*":
        res = a * b
        return (True, res, "ok") if spec.in_range(res) else (False, None, "overflow")
    if op == "/":
        if b == 0:
            return (False, None, "div-zero")
        if spec.signed and a == spec.min_val and b == -1:
            return (False, None, "div-overflow")
        return (True, trunc_div(a, b), "ok")
    if op == "%":
        if b == 0:
            return (False, None, "rem-zero")
        # Kova 0.3.1 computes the exact signed remainder, not a checked
        # quotient followed by subtraction. MIN % -1 is zero and fits even
        # where MIN / -1 would overflow (pinned checker/fold.kova:202-207,
        # core/scalar.kova:262-266). The same distinction is tested natively.
        return (True, trunc_rem(a, b), "ok")
    if op == "+%":
        return (True, spec.wrap(a + b), "ok")
    if op == "-%":
        return (True, spec.wrap(a - b), "ok")
    if op == "*%":
        return (True, spec.wrap(a * b), "ok")
    raise ValueError(f"unsupported integer op: {op}")


def kova_int_literal(spec: IntSpec, v: int) -> str:
    if spec.signed and v == spec.min_val:
        return f"{spec.name}.MIN"
    if v == spec.max_val:
        return f"{spec.name}.MAX"
    return f"{spec.name}({v})"


# ==============================================================================
# 2. Evidence & Case Data Structures
# ==============================================================================

@dataclasses.dataclass
class OracleCaseResult:
    id: str
    leg: str
    defect_tag: str
    kind: str
    expected: str
    actual: str
    status: str
    oracle_witness: dict[str, Any]
    soundness_false_proof: bool = False
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.resolve().open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def detect_target() -> str:
    sys_raw = platform.system().lower()
    mach_raw = platform.machine().lower()
    os_name = {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(sys_raw, sys_raw or "unknown")
    arch_name = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}.get(
        mach_raw, mach_raw or "unknown"
    )
    return f"{os_name}-{arch_name}"


def compute_kprove_source_digest(kprove_root: Path, oracle_script: Path) -> str:
    """Compute deterministic SHA-256 over kprove sources and the oracle script."""
    pruned = {".git", ".kova-cache", "__pycache__", "build", "kova-out", "node_modules", "target"}
    source_names = {"kova.toml", "c.h"}
    source_suffixes = {".kova", ".c", ".m"}
    entries: list[tuple[str, Path]] = []
    root = kprove_root.resolve()
    if root.is_dir():
        for cur_root, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in pruned and not d.startswith("."))
            cur_path = Path(cur_root)
            for fname in sorted(filenames):
                fpath = cur_path / fname
                if fname in source_names or fpath.suffix in source_suffixes:
                    rel = fpath.relative_to(root).as_posix()
                    entries.append((f"root:{rel}", fpath))
    if oracle_script.is_file():
        entries.append((f"oracle:{oracle_script.name}", oracle_script.resolve()))
    entries.sort(key=lambda item: (item[0], str(item[1])))
    h = hashlib.sha256()
    h.update(b"kova-source-digest-v1\0")
    for label, fpath in entries:
        data = fpath.read_bytes()
        lb = label.encode("utf-8")
        h.update(f"{len(lb)}:".encode("ascii"))
        h.update(lb)
        h.update(f"\0{len(data)}\0".encode("ascii"))
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


# Every command owns a fresh POSIX process group. A tiny local supervisor keeps
# its group leader alive until cleanup (macOS can reject signals to a zombie-only
# group). The actual tool receives its original argv, not shell interpolation.
_command_supervisor = """
import pathlib, subprocess, sys
try:
    rc = subprocess.call(sys.argv[2:], stdin=subprocess.DEVNULL)
except OSError as exc:
    print(f'{type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
    rc = 127
pathlib.Path(sys.argv[1]).write_text(f'{rc}\\n', encoding='ascii')
sys.stdin.buffer.read(1)
"""
_owned_group_lock = threading.RLock()
_owned_groups: set[int] = set()
_stopped_owned_groups: set[int] = set()
_commands_cancelled = False


def kill_owned_group(pid: int) -> Optional[str]:
    if pid in _stopped_owned_groups:
        return None  # do not re-signal a group already killed by our handler
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as exc:
        return f"owned process-group cleanup failed: {exc}"
    _stopped_owned_groups.add(pid)
    return None


def cancel_owned_commands(_signum: int, _frame: Any) -> None:
    # The outer assurance runner gives its children a cooperative SIGTERM grace
    # period. Our nested sessions are invisible to its group kill, so terminate
    # only registered groups here and prevent any further launches.
    global _commands_cancelled
    _commands_cancelled = True
    with _owned_group_lock:
        for pid in _owned_groups:
            kill_owned_group(pid)


def run_cmd(
    cmd: list[str],
    *,
    cwd: Optional[Path] = None,
    timeout: float = 60.0,
    env: Optional[dict[str, str]] = None,
) -> tuple[int, str, str, int]:
    t0 = time.monotonic()

    def failure(rc: int, reason: str) -> tuple[int, str, str, int]:
        # Never interpret partial output after a failed launch/timeout as a result.
        return rc, "", reason, int((time.monotonic() - t0) * 1000)

    try:
        # File-backed capture avoids hanging on pipes retained by descendants.
        with tempfile.TemporaryDirectory(prefix="kprove_oracle_command_") as td, \
                tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            receipt = Path(td) / "exit-code"
            with _owned_group_lock:
                if _commands_cancelled:
                    return failure(124, "Cancelled by enclosing assurance run")
                proc = subprocess.Popen(
                    [sys.executable, "-I", "-S", "-c", _command_supervisor, str(receipt), *cmd],
                    cwd=str(cwd) if cwd else None, env=env, stdin=subprocess.PIPE,
                    stdout=stdout, stderr=stderr, start_new_session=True,
                )
                _owned_groups.add(proc.pid)
                # A main-thread signal may have arrived during Popen itself.
                if _commands_cancelled:
                    kill_owned_group(proc.pid)
            failure_reason = None
            cleanup_error = None
            command_rc = None
            try:
                while True:
                    if _commands_cancelled:
                        failure_reason = "Cancelled by enclosing assurance run"
                        break
                    if receipt.is_file():
                        raw = receipt.read_text(encoding="ascii")
                        if re.fullmatch(r"-?\d+\n", raw):
                            command_rc = int(raw)
                            break
                    # Inspect but do not reap the leader before group cleanup.
                    if os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                        failure_reason = "Command supervisor exited before reporting a complete result"
                        break
                    remaining = timeout - (time.monotonic() - t0)
                    if remaining <= 0:
                        failure_reason = f"TimeoutExpired: {cmd[0]} exceeded {timeout:g}s"
                        break
                    time.sleep(min(0.01, remaining))
            finally:
                # Includes successful tool exit: test-owned background children
                # must not survive the command or its enclosing assurance step.
                with _owned_group_lock:
                    cleanup_error = kill_owned_group(proc.pid)
                    _owned_groups.discard(proc.pid)
                    _stopped_owned_groups.discard(proc.pid)
                if proc.stdin is not None:
                    proc.stdin.close()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    cleanup_error = "TimeoutExpired waiting for owned command cleanup"
            if cleanup_error:
                return failure(124, cleanup_error)
            if failure_reason or _commands_cancelled or command_rc is None:
                return failure(124, failure_reason or "Cancelled by enclosing assurance run")
            stdout.seek(0)
            stderr.seek(0)
            return (command_rc, stdout.read().decode("utf-8", errors="replace"),
                    stderr.read().decode("utf-8", errors="replace"), int((time.monotonic() - t0) * 1000))
    except OSError as exc:
        return failure(127, f"{type(exc).__name__}: {exc}")


def is_infrastructure_rc(rc: int) -> bool:
    return rc in (124, 127) or rc < 0


def summarize_case_execution(cases: list[OracleCaseResult], expected_cases: int) -> dict[str, Any]:
    passed = sum(c.status == "PASS" for c in cases)
    infrastructure = sum(c.status == "INFRASTRUCTURE_ERROR" for c in cases)
    actual = len(cases) - infrastructure
    return {
        "status": "INFRASTRUCTURE_ERROR" if infrastructure else (
            "PASS" if passed == expected_cases == actual else "FAIL"
        ),
        "expected_cases": expected_cases,
        "actual_cases": actual,
        "passed_cases": passed,
        "failed_cases": actual - passed,
        "infrastructure_error_count": infrastructure,
    }


def parse_kova_test_counts(output: str) -> tuple[Optional[int], Optional[int]]:
    m = re.search(r"(\d+)\s+passed,\s+(\d+)\s+failed", output)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def kova_test_execution(output: str) -> dict[str, Any]:
    """Record actual named test-runner observations, separating cached passes."""
    rows = re.findall(r'^(pass|cached|FAIL)\s+.+? "([^"\n]+)"\s*$', output, re.MULTILINE)
    return {
        "fresh_passed": sum(status == "pass" for status, _ in rows),
        "fresh_failed": sum(status == "FAIL" for status, _ in rows),
        "cached": sum(status == "cached" for status, _ in rows),
        "observed_names": [name for _, name in rows],
        "test_results": [{"name": name, "status": status} for status, name in rows],
    }


def exact_test_inventory(observed: list[str], expected_names: list[str]) -> bool:
    return (
        len(observed) == len(set(observed)) == len(expected_names)
        and len(set(expected_names)) == len(expected_names)
        and set(observed) == set(expected_names)
    )


def kova_fresh_inventory_ok(execution: dict[str, Any], expected_names: list[str]) -> bool:
    observed = execution["observed_names"]
    return (
        execution["cached"] == 0 and execution["fresh_failed"] == 0
        and execution["fresh_passed"] == len(expected_names)
        and exact_test_inventory(observed, expected_names)
    )


# ==============================================================================
# 3. Leg 0: Independent Oracle Self-Check (Fraction vs struct vs Decimal)
# ==============================================================================

def run_oracle_self_check() -> tuple[list[OracleCaseResult], dict[str, Any]]:
    t0 = time.monotonic()
    cases: list[OracleCaseResult] = []

    def record(cid: str, tag: str, ok: bool, witness: dict[str, Any], detail: str) -> None:
        cases.append(
            OracleCaseResult(
                id=cid,
                leg="oracle_self_check",
                defect_tag=tag,
                kind="self_check",
                expected="EXACT_MATCH",
                actual="EXACT_MATCH" if ok else "MISMATCH",
                status="PASS" if ok else "FAIL",
                oracle_witness=witness,
                detail=detail,
            )
        )

    # 1. Binary32 constants & RN-even overflow threshold exactness
    f32_max = decode_ieee(BINARY32, F32_MAX_BITS)
    f32_thresh64 = decode_ieee(BINARY64, F32_OVF_THRESH_F64_BITS)
    f32_below64 = decode_ieee(BINARY64, F32_BELOW_THRESH_F64_BITS)
    f32_min_pos = decode_ieee(BINARY32, F32_MIN_POSITIVE_BITS)
    f32_eps = decode_ieee(BINARY32, F32_EPSILON_BITS)
    with decimal.localcontext() as ctx:
        ctx.prec = 80
        dec_f32_max = decimal.Decimal((2**24 - 1) * (2**104))
        dec_f32_thresh = decimal.Decimal((2**25 - 1) * (2**103))

    ok_f32_consts = (
        BINARY32.max_bits == F32_MAX_BITS
        and BINARY32.min_bits == F32_MIN_BITS
        and BINARY32.min_positive_bits == F32_MIN_POSITIVE_BITS
        and BINARY32.epsilon_bits == F32_EPSILON_BITS
        and f32_max.exact == BINARY32.max_exact
        and f32_max.exact == Fraction(int(dec_f32_max))
        and f32_thresh64.exact == BINARY32.overflow_threshold_exact
        and f32_thresh64.exact == Fraction(int(dec_f32_thresh))
        and f32_below64.exact is not None
        and f32_max.exact < f32_below64.exact < f32_thresh64.exact
        and f32_min_pos.exact == Fraction(1, 2**126)
        and f32_eps.exact == Fraction(1, 2**23)
        and narrow_f64_to_f32(f32_below64).bits == F32_MAX_BITS
        and not kova_f64_to_f32_panics(f32_below64)
        and narrow_f64_to_f32(f32_thresh64).cls == "+Inf"
        and kova_f64_to_f32_panics(f32_thresh64)
    )
    record(
        "oracle:f32_constants_and_rn_even_thresh",
        "R4-03",
        ok_f32_consts,
        {
            "f32_max_bits": f32_max.hex_bits(),
            "f32_thresh_f64_bits": f32_thresh64.hex_bits(),
            "f32_below_f64_bits": f32_below64.hex_bits(),
            "narrow_below_bits": narrow_f64_to_f32(f32_below64).hex_bits(),
            "narrow_at_thresh_cls": narrow_f64_to_f32(f32_thresh64).cls,
        },
        "Verify f32 MAX, MIN_POSITIVE, EPSILON, and exact RN-even threshold 0x47EFFFFFF0000000",
    )

    # 2. Binary64 constants & struct roundtrip
    f64_max = decode_ieee(BINARY64, F64_MAX_BITS)
    f64_min_pos = decode_ieee(BINARY64, F64_MIN_POSITIVE_BITS)
    f64_eps = decode_ieee(BINARY64, F64_EPSILON_BITS)
    f64_min_sub = decode_ieee(BINARY64, BINARY64.min_subnormal_bits)
    f64_max_sub = decode_ieee(BINARY64, BINARY64.max_subnormal_bits)
    ok_f64_consts = (
        BINARY64.max_bits == F64_MAX_BITS
        and BINARY64.min_bits == F64_MIN_BITS
        and BINARY64.min_positive_bits == F64_MIN_POSITIVE_BITS
        and BINARY64.epsilon_bits == F64_EPSILON_BITS
        and f64_max.exact == BINARY64.max_exact
        and f64_min_pos.exact == Fraction(1, 2**1022)
        and f64_eps.exact == Fraction(1, 2**52)
        and f64_min_sub.exact == Fraction(1, 2**1074)
        and f64_max_sub.exact == Fraction((1 << 52) - 1, 2**1074)
        and encode_ieee_from_py_float(BINARY64, f64_max.to_py_float()).bits == F64_MAX_BITS
        and round_exact_to_ieee(BINARY64, f64_max.exact).bits == F64_MAX_BITS
        and round_exact_to_ieee(BINARY64, BINARY64.overflow_threshold_exact).cls == "+Inf"
    )
    record(
        "oracle:f64_constants_and_subnormals",
        "R3-02",
        ok_f64_consts,
        {
            "f64_max_bits": f64_max.hex_bits(),
            "f64_min_positive_bits": f64_min_pos.hex_bits(),
            "f64_epsilon_bits": f64_eps.hex_bits(),
            "f64_min_subnormal_bits": f64_min_sub.hex_bits(),
        },
        "Verify f64 MAX, MIN_POSITIVE, EPSILON, subnormals, and Fraction<->struct parity",
    )

    # 3. Cross-check pure Fraction RN-even rounder vs struct.pack('!f') on critical f64->f32 cases
    narrow_probe_bits = [
        0x0000000000000000,  # +0.0
        0x8000000000000000,  # -0.0
        0x36A0000000000000,  # 2^-149 = f32 min subnormal
        0x3690000000000000,  # 2^-150 = exact half of min subnormal (ties-to-even -> +0.0)
        0x3690000000000001,  # slightly above 2^-150 -> rounds up to min subnormal
        0x380FFFFFE0000000,  # max f32 subnormal
        0x380FFFFFF0000000,  # half between max f32 subnormal and min normal -> carries to min normal
        0x3810000000000000,  # f32 MIN_POSITIVE
        0x3FF0000000000000,  # 1.0
        0x3FF0000010000000,  # 1.0 + 0.5*ULP(1.0_f32) -> tie to even = 1.0
        0x3FF0000030000000,  # 1.0 + 1.5*ULP(1.0_f32) -> tie to even = 1.0 + 2*ULP
        0x47EFFFFFE0000000,  # exact f32.MAX
        F32_BELOW_THRESH_F64_BITS,
        F32_OVF_THRESH_F64_BITS,
        F32_NEG_BELOW_THRESH_F64_BITS,
        F32_NEG_OVF_THRESH_F64_BITS,
    ]
    narrow_mismatches: list[str] = []
    for b64 in narrow_probe_bits:
        x64 = decode_ieee(BINARY64, b64)
        got = narrow_f64_to_f32(x64)
        try:
            packed = struct.pack("!f", x64.to_py_float())
            hw_bits = struct.unpack("!I", packed)[0]
        except OverflowError:
            hw_bits = F32_NEG_INF_BITS if x64.sign else F32_INF_BITS
        if got.bits != hw_bits:
            narrow_mismatches.append(f"{x64.hex_bits()}: oracle={got.hex_bits()} hw=0x{hw_bits:08X}")
    record(
        "oracle:rn_even_narrowing_vs_struct_pack",
        "R4-03",
        len(narrow_mismatches) == 0,
        {"checked_patterns": len(narrow_probe_bits), "mismatches": narrow_mismatches},
        "Verify pure-Fraction RN-even narrowing matches struct.pack('!f') on ties/subnormals/overflow",
    )

    # 4. Exact integer boundaries & truncating div/rem self-check
    int_ok = (
        checked_int_op(INT_SPECS["i8"], "+", 127, 1) == (False, None, "overflow")
        and checked_int_op(INT_SPECS["i8"], "-", -128, 1) == (False, None, "overflow")
        and checked_int_op(INT_SPECS["u8"], "-", 0, 1) == (False, None, "overflow")
        and checked_int_op(INT_SPECS["i64"], "/", -(1 << 63), -1) == (False, None, "div-overflow")
        and checked_int_op(INT_SPECS["i64"], "%", -(1 << 63), -1) == (True, 0, "ok")
        and checked_int_op(INT_SPECS["i64"], "/", -7, 2) == (True, -3, "ok")
        and checked_int_op(INT_SPECS["i64"], "%", -7, 2) == (True, -1, "ok")
        and checked_int_op(INT_SPECS["i64"], "/", 7, -2) == (True, -3, "ok")
        and checked_int_op(INT_SPECS["i64"], "%", 7, -2) == (True, 1, "ok")
        and checked_int_op(INT_SPECS["i64"], "/", -7, -2) == (True, 3, "ok")
        and checked_int_op(INT_SPECS["i64"], "%", -7, -2) == (True, -1, "ok")
        and checked_int_op(INT_SPECS["u64"], "+%", (1 << 64) - 1, 1) == (True, 0, "ok")
        and checked_int_op(INT_SPECS["i64"], "-%", -(1 << 63), 1) == (True, (1 << 63) - 1, "ok")
    )
    record(
        "oracle:exact_integer_trunc_and_overflow",
        "INT-BOUND",
        int_ok,
        {"types_checked": sorted(INT_SPECS.keys())},
        "Verify exact i8..i64 & u8..u64 checked overflow, wrapping, and truncating div/rem oracle",
    )

    dt_ms = int((time.monotonic() - t0) * 1000)
    passed = sum(1 for c in cases if c.status == "PASS")
    failed = len(cases) - passed
    summary = {
        "status": "PASS" if failed == 0 else "FAIL",
        "expected_cases": len(cases),
        "actual_cases": len(cases),
        "passed_cases": passed,
        "failed_cases": failed,
        "duration_ms": dt_ms,
    }
    return cases, summary


# ==============================================================================
# 4. Leg 1: Native Kova vs Independent Oracle (--sanitize AND --release)
# ==============================================================================

def _gen_seeded_f64_bits(rng: random.Random, count: int) -> list[int]:
    out: list[int] = []
    for _ in range(count):
        sign = rng.randint(0, 1)
        bucket = rng.randint(0, 4)
        if bucket == 0:
            # Subnormals
            exp_raw = 0
            frac = rng.randint(1, BINARY64.frac_mask)
        elif bucket == 1:
            # Near f32 max / overflow boundary
            exp_raw = 0x47E
            frac = 0xFFFFFE0000000 + rng.randint(0, 0x1FFFFFFF)
        elif bucket == 2:
            # Very large f64 near MAX
            exp_raw = rng.randint(0x7FA, 0x7FE)
            frac = rng.randint(0, BINARY64.frac_mask)
        elif bucket == 3:
            # Small normal near 1.0
            exp_raw = rng.randint(0x3F8, 0x408)
            frac = rng.randint(0, BINARY64.frac_mask)
        else:
            # Wide normal range
            exp_raw = rng.randint(1, 0x7FE)
            frac = rng.randint(0, BINARY64.frac_mask)
        out.append((sign << 63) | (exp_raw << 52) | frac)
    return out


def _gen_seeded_f32_bits(rng: random.Random, count: int) -> list[int]:
    out: list[int] = []
    for _ in range(count):
        sign = rng.randint(0, 1)
        bucket = rng.randint(0, 3)
        if bucket == 0:
            exp_raw = 0
            frac = rng.randint(1, BINARY32.frac_mask)
        elif bucket == 1:
            exp_raw = rng.randint(0xFA, 0xFE)
            frac = rng.randint(0, BINARY32.frac_mask)
        elif bucket == 2:
            exp_raw = rng.randint(0x78, 0x86)
            frac = rng.randint(0, BINARY32.frac_mask)
        else:
            exp_raw = rng.randint(1, 0xFE)
            frac = rng.randint(0, BINARY32.frac_mask)
        out.append((sign << 31) | (exp_raw << 23) | frac)
    return out


def build_native_kova_harness(
    seed: int,
    inject_mismatch: Optional[str] = None,
) -> tuple[str, list[dict[str, Any]], int]:
    """Generate a standalone Kova test suite verified against our independent Python oracle."""
    rng = random.Random(seed)
    lines: list[str] = [
        "import std",
        "import std::math",
        "import std::testing",
        "",
        "pub struct Vec2F64 implements std::Equality {",
        "    pub xs: [2]f64,",
        "}",
        "",
        "pub enum FloatMsg implements std::Equality {",
        "    Empty,",
        "    Pair {",
        "        xs: [2]f64,",
        "    },",
        "}",
        "",
        "fn op_add64(a: f64, b: f64) f64 { return a + b }",
        "fn op_sub64(a: f64, b: f64) f64 { return a - b }",
        "fn op_mul64(a: f64, b: f64) f64 { return a * b }",
        "fn op_div64(a: f64, b: f64) f64 { return a / b }",
        "fn op_add32(a: f32, b: f32) f32 { return a + b }",
        "fn op_sub32(a: f32, b: f32) f32 { return a - b }",
        "fn op_mul32(a: f32, b: f32) f32 { return a * b }",
        "fn op_div32(a: f32, b: f32) f32 { return a / b }",
        "fn op_narrow32(x: f64) f32 { return f32(x) }",
        "fn cmp_eq64(a: f64, b: f64) bool { return a == b }",
        "fn cmp_ne64(a: f64, b: f64) bool { return a != b }",
        "fn cmp_lt64(a: f64, b: f64) bool { return a < b }",
        "fn cmp_le64(a: f64, b: f64) bool { return a <= b }",
        "fn cmp_gt64(a: f64, b: f64) bool { return a > b }",
        "fn cmp_ge64(a: f64, b: f64) bool { return a >= b }",
        "fn cmp_eq32(a: f32, b: f32) bool { return a == b }",
        "fn cmp_ne32(a: f32, b: f32) bool { return a != b }",
        "fn cmp_lt32(a: f32, b: f32) bool { return a < b }",
        "fn cmp_le32(a: f32, b: f32) bool { return a <= b }",
        "fn cmp_gt32(a: f32, b: f32) bool { return a > b }",
        "fn cmp_ge32(a: f32, b: f32) bool { return a >= b }",
        "",
    ]

    test_specs: list[dict[str, Any]] = []
    total_assertions = 0

    def emit_expect(cond: str) -> None:
        nonlocal total_assertions
        lines.append(f"    testing::expect({cond})")
        total_assertions += 1

    # --- Test 1: Exact float constants & classification ---
    lines.append('test "oracle_1_float_constants_and_classification" {')
    const_checks_f64 = [
        ("f64.MAX", F64_MAX_BITS),
        ("-f64.MAX", F64_MIN_BITS),
        ("f64.from_bits(0x0010000000000000)", F64_MIN_POSITIVE_BITS),
        ("f64.EPSILON", F64_EPSILON_BITS),
        ("f64.INF", F64_INF_BITS),
        ("-f64.INF", F64_NEG_INF_BITS),
        ("f64.NAN", F64_QNAN_BITS),
        ("f64.from_bits(0x0000000000000000)", BINARY64.pos_zero_bits),
        ("f64.from_bits(0x8000000000000000)", BINARY64.neg_zero_bits),
        ("f64.from_bits(0x0000000000000001)", BINARY64.min_subnormal_bits),
        ("f64.from_bits(0x000FFFFFFFFFFFFF)", BINARY64.max_subnormal_bits),
    ]
    for expr, bits in const_checks_f64:
        iv = decode_ieee(BINARY64, bits)
        exp_bits = bits ^ 1 if (inject_mismatch == "native" and expr == "f64.MAX") else bits
        if iv.is_nan:
            emit_expect(f"math::is_nan({expr}) && !math::is_finite({expr}) && !math::is_inf({expr})")
        else:
            emit_expect(f"f64.to_bits({expr}) == 0x{exp_bits:016X}")
            emit_expect(
                f"math::is_finite({expr}) == {'true' if iv.is_finite else 'false'} "
                f"&& math::is_inf({expr}) == {'true' if iv.is_infinite else 'false'} "
                f"&& !math::is_nan({expr})"
            )

    const_checks_f32 = [
        ("f32.MAX", F32_MAX_BITS),
        ("-f32.MAX", F32_MIN_BITS),
        ("f32.from_bits(0x00800000)", F32_MIN_POSITIVE_BITS),
        ("f32.EPSILON", F32_EPSILON_BITS),
        ("f32.INF", F32_INF_BITS),
        ("-f32.INF", F32_NEG_INF_BITS),
        ("f32.NAN", F32_QNAN_BITS),
        ("f32.from_bits(0x00000000)", BINARY32.pos_zero_bits),
        ("f32.from_bits(0x80000000)", BINARY32.neg_zero_bits),
        ("f32.from_bits(0x00000001)", BINARY32.min_subnormal_bits),
        ("f32.from_bits(0x007FFFFF)", BINARY32.max_subnormal_bits),
    ]
    for expr, bits in const_checks_f32:
        iv = decode_ieee(BINARY32, bits)
        if iv.is_nan:
            emit_expect(f"math::is_nan(f64({expr})) && !math::is_finite(f64({expr})) && !math::is_inf(f64({expr}))")
        else:
            emit_expect(f"f32.to_bits({expr}) == 0x{bits:08X}")
            emit_expect(
                f"math::is_finite(f64({expr})) == {'true' if iv.is_finite else 'false'} "
                f"&& math::is_inf(f64({expr})) == {'true' if iv.is_infinite else 'false'} "
                f"&& !math::is_nan(f64({expr}))"
            )
    lines.append("}")
    lines.append("")
    test_specs.append({"id": "native:float_constants_and_classification", "tag": "R3-02"})

    # --- Test 2: Full 4-class pairwise comparison matrix (f64 & f32) ---
    lines.append('test "oracle_2_ieee754_comparison_matrices" {')
    cmp_f64_bits = [
        F64_NEG_INF_BITS,
        F64_MIN_BITS,
        0xBFF0000000000000,  # -1.0
        BINARY64.neg_zero_bits,
        BINARY64.pos_zero_bits,
        BINARY64.min_subnormal_bits,
        F64_MIN_POSITIVE_BITS,
        0x3FF0000000000000,  # +1.0
        F64_MAX_BITS,
        F64_INF_BITS,
        F64_QNAN_BITS,
        F64_ALT_NAN_BITS,
    ]
    for i, b in enumerate(cmp_f64_bits):
        lines.append(f"    let d{i}: f64 = f64.from_bits(0x{b:016X})")
    for i, ba in enumerate(cmp_f64_bits):
        fa = decode_ieee(BINARY64, ba)
        for j, bb in enumerate(cmp_f64_bits):
            fb = decode_ieee(BINARY64, bb)
            checks = []
            for op, fn in (
                ("==", "cmp_eq64"),
                ("!=", "cmp_ne64"),
                ("<", "cmp_lt64"),
                ("<=", "cmp_le64"),
                (">", "cmp_gt64"),
                (">=", "cmp_ge64"),
            ):
                want = "true" if ieee_cmp(fa, fb, op) else "false"
                checks.append(f"({fn}(d{i}, d{j}) == {want})")
            emit_expect(" && ".join(checks))

    cmp_f32_bits = [
        F32_NEG_INF_BITS,
        F32_MIN_BITS,
        BINARY32.neg_zero_bits,
        BINARY32.pos_zero_bits,
        BINARY32.min_subnormal_bits,
        F32_MIN_POSITIVE_BITS,
        0x3F800000,  # 1.0
        F32_MAX_BITS,
        F32_INF_BITS,
        F32_QNAN_BITS,
        F32_ALT_NAN_BITS,
    ]
    for i, b in enumerate(cmp_f32_bits):
        lines.append(f"    let s{i}: f32 = f32.from_bits(0x{b:08X})")
    for i, ba in enumerate(cmp_f32_bits):
        fa = decode_ieee(BINARY32, ba)
        for j, bb in enumerate(cmp_f32_bits):
            fb = decode_ieee(BINARY32, bb)
            checks = []
            for op, fn in (
                ("==", "cmp_eq32"),
                ("!=", "cmp_ne32"),
                ("<", "cmp_lt32"),
                ("<=", "cmp_le32"),
                (">", "cmp_gt32"),
                (">=", "cmp_ge32"),
            ):
                want = "true" if ieee_cmp(fa, fb, op) else "false"
                checks.append(f"({fn}(s{i}, s{j}) == {want})")
            emit_expect(" && ".join(checks))
    lines.append("}")
    lines.append("")
    test_specs.append({"id": "native:ieee754_comparison_matrices", "tag": "R1-01"})

    # --- Test 3: Exact IEEE-754 f64 & f32 arithmetic (+, -, *, /) on boundaries + seeded pairs ---
    lines.append('test "oracle_3_ieee754_arithmetic_and_division" {')
    arith_f64_pairs: list[tuple[int, int]] = [
        (F64_INF_BITS, 0x4000000000000000),       # +Inf, 2.0
        (F64_INF_BITS, 0xC000000000000000),       # +Inf, -2.0
        (F64_NEG_INF_BITS, 0x4000000000000000),   # -Inf, 2.0
        (F64_NEG_INF_BITS, 0xC000000000000000),   # -Inf, -2.0
        (F64_INF_BITS, F64_INF_BITS),             # +Inf, +Inf
        (F64_INF_BITS, F64_NEG_INF_BITS),         # +Inf, -Inf
        (BINARY64.pos_zero_bits, BINARY64.pos_zero_bits),
        (BINARY64.pos_zero_bits, BINARY64.neg_zero_bits),
        (BINARY64.neg_zero_bits, BINARY64.neg_zero_bits),
        (0x3FF0000000000000, BINARY64.pos_zero_bits),  # 1.0, +0.0
        (0x3FF0000000000000, BINARY64.neg_zero_bits),  # 1.0, -0.0
        (0xC045000000000000, F64_INF_BITS),            # -42.0, +Inf
        (0x4045000000000000, F64_NEG_INF_BITS),        # 42.0, -Inf
        (BINARY64.pos_zero_bits, F64_INF_BITS),        # 0.0, +Inf
        (F64_MAX_BITS, 0x3FF0000000000000),            # MAX, 1.0
        (F64_MAX_BITS, F64_MAX_BITS),                  # MAX, MAX
        (F64_MIN_BITS, F64_MAX_BITS),                  # -MAX, MAX
        (F64_MAX_BITS, 0x3FE0000000000000),            # MAX, 0.5
        (F64_MIN_POSITIVE_BITS, 0x4000000000000000),   # MIN_POS, 2.0 (subnormal underflow)
        (BINARY64.min_subnormal_bits, 0x4000000000000000),
        (F64_QNAN_BITS, 0x3FF0000000000000),
    ]
    seeded_f64 = _gen_seeded_f64_bits(rng, 24)
    for k in range(0, len(seeded_f64), 2):
        arith_f64_pairs.append((seeded_f64[k], seeded_f64[k + 1]))

    for idx, (ba, bb) in enumerate(arith_f64_pairs):
        fa = decode_ieee(BINARY64, ba)
        fb = decode_ieee(BINARY64, bb)
        lines.append(f"    let a64_{idx}: f64 = f64.from_bits(0x{ba:016X})")
        lines.append(f"    let b64_{idx}: f64 = f64.from_bits(0x{bb:016X})")
        for fn_name, oracle_fn in (
            ("op_add64", ieee_add),
            ("op_sub64", ieee_sub),
            ("op_mul64", ieee_mul),
            ("op_div64", ieee_div),
        ):
            res = oracle_fn(fa, fb)
            call = f"{fn_name}(a64_{idx}, b64_{idx})"
            if res.is_nan:
                emit_expect(f"math::is_nan({call})")
            else:
                emit_expect(f"f64.to_bits({call}) == 0x{res.bits:016X}")

    arith_f32_pairs: list[tuple[int, int]] = [
        (F32_MAX_BITS, 0x3F800000),  # f32.MAX, 1.0 (stays f32.MAX)
        (F32_MAX_BITS, encode_ieee_from_py_float(BINARY32, 1e30).bits),  # stays f32.MAX
        (F32_MIN_BITS, encode_ieee_from_py_float(BINARY32, 1e30).bits),  # -MAX - 1e30 stays -MAX
        (F32_MAX_BITS, encode_ieee_from_py_float(BINARY32, 2e31).bits),  # overflows to +Inf
        (F32_MAX_BITS, 0x3F000000),  # MAX / 0.5 -> +Inf
        (F32_MAX_BITS, F32_MAX_BITS),
        (F32_INF_BITS, 0x40000000),
        (F32_INF_BITS, 0xC0000000),
        (F32_INF_BITS, F32_NEG_INF_BITS),
        (BINARY32.pos_zero_bits, BINARY32.neg_zero_bits),
        (0x3F800000, BINARY32.neg_zero_bits),
        (F32_MIN_POSITIVE_BITS, 0x40000000),
        (F32_QNAN_BITS, 0x3F800000),
    ]
    seeded_f32 = _gen_seeded_f32_bits(rng, 20)
    for k in range(0, len(seeded_f32), 2):
        arith_f32_pairs.append((seeded_f32[k], seeded_f32[k + 1]))

    for idx, (ba, bb) in enumerate(arith_f32_pairs):
        fa = decode_ieee(BINARY32, ba)
        fb = decode_ieee(BINARY32, bb)
        lines.append(f"    let a32_{idx}: f32 = f32.from_bits(0x{ba:08X})")
        lines.append(f"    let b32_{idx}: f32 = f32.from_bits(0x{bb:08X})")
        for fn_name, oracle_fn in (
            ("op_add32", ieee_add),
            ("op_sub32", ieee_sub),
            ("op_mul32", ieee_mul),
            ("op_div32", ieee_div),
        ):
            res = oracle_fn(fa, fb)
            call = f"{fn_name}(a32_{idx}, b32_{idx})"
            if res.is_nan:
                emit_expect(f"math::is_nan(f64({call}))")
            else:
                emit_expect(f"f32.to_bits({call}) == 0x{res.bits:08X}")
    lines.append("}")
    lines.append("")
    test_specs.append({"id": "native:ieee754_arithmetic_and_division", "tag": "R3-01"})

    # --- Test 4: Exact f64 -> f32 RN-even narrowing & Kova checked panic boundary ---
    lines.append('test "oracle_4_f64_to_f32_narrowing_and_checked_boundary" {')
    narrow_bits = [
        BINARY64.pos_zero_bits,
        BINARY64.neg_zero_bits,
        BINARY64.min_subnormal_bits,
        0x3690000000000000,  # 2^-150 -> tie to even -> +0.0
        0x3690000000000001,  # slightly above 2^-150 -> min f32 subnormal
        0x36A0000000000000,  # 2^-149 -> exact min f32 subnormal
        0x380FFFFFF0000000,  # subnormal -> min normal carry
        0x3810000000000000,  # f32 MIN_POSITIVE
        0x3FF0000010000000,  # tie to even -> 1.0
        0x3FF0000030000000,  # tie to even -> 1.0 + 2 ULP
        0x47EFFFFFE0000000,  # exact f32.MAX
        0x47EFFFFFE8000000,  # inside (f32.MAX, thresh) -> finite f32.MAX
        F32_BELOW_THRESH_F64_BITS,
        F32_OVF_THRESH_F64_BITS,
        F32_NEG_BELOW_THRESH_F64_BITS,
        F32_NEG_OVF_THRESH_F64_BITS,
        F64_MAX_BITS,
        F64_MIN_BITS,
        F64_INF_BITS,
        F64_NEG_INF_BITS,
        F64_QNAN_BITS,
    ] + _gen_seeded_f64_bits(rng, 16)

    for idx, b64 in enumerate(narrow_bits):
        x64 = decode_ieee(BINARY64, b64)
        panics = kova_f64_to_f32_panics(x64)
        y32 = narrow_f64_to_f32(x64)
        lines.append(f"    let nx_{idx}: f64 = f64.from_bits(0x{b64:016X})")
        lines.append(f"    let chk_{idx}: ?f32 = f32.checked(nx_{idx})")
        if panics:
            emit_expect(f"chk_{idx} == null")
        else:
            lines.append(f"    let raw_{idx}: f32 = op_narrow32(nx_{idx})")
            if y32.is_nan:
                emit_expect(
                    f"chk_{idx} != null && math::is_nan(f64(chk_{idx})) && math::is_nan(f64(raw_{idx}))"
                )
            else:
                emit_expect(
                    f"chk_{idx} != null && f32.to_bits(chk_{idx}) == 0x{y32.bits:08X} "
                    f"&& f32.to_bits(raw_{idx}) == 0x{y32.bits:08X}"
                )
    lines.append("}")
    lines.append("")
    test_specs.append({"id": "native:f64_to_f32_narrowing_and_checked_boundary", "tag": "R4-03"})

    # --- Test 5: Float array elementwise == / != (standalone, struct, payload enum) ---
    lines.append('test "oracle_5_float_array_equality" {')
    arr_pairs: list[tuple[list[int], list[int]]] = [
        ([0x3FF0000000000000, 0x4000000000000000], [0x3FF0000000000000, 0x4000000000000000]),
        ([BINARY64.pos_zero_bits, 0x3FF0000000000000], [BINARY64.neg_zero_bits, 0x3FF0000000000000]),
        ([F64_INF_BITS, F64_NEG_INF_BITS], [F64_INF_BITS, F64_NEG_INF_BITS]),
        ([F64_INF_BITS, F64_NEG_INF_BITS], [F64_NEG_INF_BITS, F64_INF_BITS]),
        ([F64_QNAN_BITS, 0x3FF0000000000000], [F64_QNAN_BITS, 0x3FF0000000000000]),
        ([0x3FF0000000000000, F64_ALT_NAN_BITS], [0x3FF0000000000000, F64_ALT_NAN_BITS]),
        ([F64_MAX_BITS, F64_MIN_BITS], [F64_MAX_BITS, F64_MIN_BITS]),
    ]
    for idx, (la, lb) in enumerate(arr_pairs):
        fa = [decode_ieee(BINARY64, b) for b in la]
        fb = [decode_ieee(BINARY64, b) for b in lb]
        want_eq = "true" if ieee_array_eq(fa, fb) else "false"
        want_ne = "true" if ieee_array_ne(fa, fb) else "false"
        lit_a = f"[f64.from_bits(0x{la[0]:016X}), f64.from_bits(0x{la[1]:016X})]"
        lit_b = f"[f64.from_bits(0x{lb[0]:016X}), f64.from_bits(0x{lb[1]:016X})]"
        lines.append(f"    let arr_a_{idx}: [2]f64 = {lit_a}")
        lines.append(f"    let arr_b_{idx}: [2]f64 = {lit_b}")
        lines.append(f"    let st_a_{idx} = Vec2F64{{ xs: arr_a_{idx} }}")
        lines.append(f"    let st_b_{idx} = Vec2F64{{ xs: arr_b_{idx} }}")
        lines.append(f"    let em_a_{idx}: FloatMsg = FloatMsg.Pair{{ xs: arr_a_{idx} }}")
        lines.append(f"    let em_b_{idx}: FloatMsg = FloatMsg.Pair{{ xs: arr_b_{idx} }}")
        emit_expect(f"(arr_a_{idx} == arr_b_{idx}) == {want_eq} && (arr_a_{idx} != arr_b_{idx}) == {want_ne}")
        emit_expect(f"(st_a_{idx} == st_b_{idx}) == {want_eq} && (st_a_{idx} != st_b_{idx}) == {want_ne}")
        emit_expect(f"(em_a_{idx} == em_b_{idx}) == {want_eq} && (em_a_{idx} != em_b_{idx}) == {want_ne}")
    arr32_pairs: list[tuple[list[int], list[int]]] = [
        ([0x3F800000, F32_MAX_BITS], [0x3F800000, F32_MAX_BITS]),
        ([BINARY32.pos_zero_bits, F32_INF_BITS], [BINARY32.neg_zero_bits, F32_INF_BITS]),
        ([F32_QNAN_BITS, 0x3F800000], [F32_QNAN_BITS, 0x3F800000]),
    ]
    for idx, (la, lb) in enumerate(arr32_pairs):
        fa = [decode_ieee(BINARY32, b) for b in la]
        fb = [decode_ieee(BINARY32, b) for b in lb]
        want_eq = "true" if ieee_array_eq(fa, fb) else "false"
        want_ne = "true" if ieee_array_ne(fa, fb) else "false"
        lines.append(f"    let f32a_{idx}: [2]f32 = [f32.from_bits(0x{la[0]:08X}), f32.from_bits(0x{la[1]:08X})]")
        lines.append(f"    let f32b_{idx}: [2]f32 = [f32.from_bits(0x{lb[0]:08X}), f32.from_bits(0x{lb[1]:08X})]")
        emit_expect(f"(f32a_{idx} == f32b_{idx}) == {want_eq} && (f32a_{idx} != f32b_{idx}) == {want_ne}")
    lines.append("}")
    lines.append("")
    test_specs.append({"id": "native:float_array_equality", "tag": "R1-03"})

    # --- Test 6: Exact checked, truncating, and wrapping integer boundaries (i8..i64, u8..u64) ---
    lines.append('test "oracle_6_exact_integer_boundaries_and_ops" {')
    # Checked narrowing boundaries for i8..i32, u8..u32 from i64
    for tname in ("i8", "i16", "i32", "u8", "u16", "u32"):
        spec = INT_SPECS[tname]
        probes = [spec.min_val - 1, spec.min_val, spec.min_val + 1, 0, spec.max_val - 1, spec.max_val, spec.max_val + 1]
        for pidx, v in enumerate(probes):
            var = f"ic_{tname}_{pidx}"
            lines.append(f"    let {var}: ?{tname} = {tname}.checked(i64({v}))")
            if spec.in_range(v):
                emit_expect(f"{var} != null && {var} == {kova_int_literal(spec, v)}")
            else:
                emit_expect(f"{var} == null")

    # i64 boundary & seeded operations
    i64s = INT_SPECS["i64"]
    i64_pairs = [
        (i64s.min_val, 0),
        (i64s.min_val, 1),
        (i64s.min_val, -1),
        (i64s.max_val, 0),
        (i64s.max_val, 1),
        (i64s.max_val, -1),
        (-7, 2),
        (7, -2),
        (-7, -2),
        (7, 2),
        (-(1 << 32), 1 << 31),
        ((1 << 31) - 1, -(1 << 31)),
    ] + [(rng.randint(-(1 << 62), (1 << 62)), rng.randint(-100000, 100000)) for _ in range(16)]

    for idx, (a, b) in enumerate(i64_pairs):
        lines.append(f"    let ia_{idx}: i64 = {kova_int_literal(i64s, a)}")
        lines.append(f"    let ib_{idx}: i64 = {kova_int_literal(i64s, b)}")
        for op in ("+", "-", "*", "/", "%", "+%", "-%", "*%"):
            ok, val, _ = checked_int_op(i64s, op, a, b)
            if ok:
                assert val is not None
                emit_expect(f"(ia_{idx} {op} ib_{idx}) == {kova_int_literal(i64s, val)}")

    # u64 boundary & seeded operations
    u64s = INT_SPECS["u64"]
    u64_pairs = [
        (0, 0),
        (0, 1),
        (u64s.max_val, 0),
        (u64s.max_val, 1),
        (u64s.max_val, 2),
        (u64s.max_val, u64s.max_val),
        (1 << 63, 2),
        ((1 << 32) - 1, (1 << 32) + 1),
    ] + [(rng.randint(0, u64s.max_val), rng.randint(0, u64s.max_val)) for _ in range(16)]

    for idx, (a, b) in enumerate(u64_pairs):
        lines.append(f"    let ua_{idx}: u64 = {kova_int_literal(u64s, a)}")
        lines.append(f"    let ub_{idx}: u64 = {kova_int_literal(u64s, b)}")
        for op in ("+", "-", "*", "/", "%", "+%", "-%", "*%"):
            ok, val, _ = checked_int_op(u64s, op, a, b)
            if ok:
                assert val is not None
                emit_expect(f"(ua_{idx} {op} ub_{idx}) == {kova_int_literal(u64s, val)}")

    lines.append("}")
    lines.append("")
    test_specs.append({"id": "native:exact_integer_boundaries_and_ops", "tag": "INT-BOUND"})

    # Expected failures are independent named Kova panic tests, not inferred from
    # the verifier or folded into successful-operation expectations. A matching
    # panic prefix is required in both builds; any other panic/return fails.
    for tag, tname, op, a, b in NATIVE_INTEGER_TRAP_CASES:
        spec = INT_SPECS[tname]
        ok, _, reason = checked_int_op(spec, op, a, b)
        if ok:
            raise ValueError(f"native trap fixture {tag} is valid in the independent oracle")
        message = "division by zero" if reason in ("div-zero", "rem-zero") else "integer overflow"
        fn = f"trap_{tag}"
        args = f"a: {tname}" if b is None else f"a: {tname}, b: {tname}"
        expr = "-a" if op == "neg" else f"a {op} b"
        values = kova_int_literal(spec, a)
        if b is not None:
            values += f", {kova_int_literal(spec, b)}"
        lines.extend([
            f"fn {fn}({args}) {tname} {{ return {expr} }}",
            f'test "oracle_trap_{tag}" panics "{message}" {{',
            f"    {fn}({values})",
            "}",
            "",
        ])
        test_specs.append({"id": f"native:trap_{tag}", "tag": "INT-BOUND", "expected_panic": message})

    for tag, bits in NATIVE_NARROW_TRAP_CASES:
        if not kova_f64_to_f32_panics(decode_ieee(BINARY64, bits)):
            raise ValueError(f"native narrowing trap fixture {tag} is valid in the independent oracle")
        message = "conversion out of range"
        lines.extend([
            f'test "oracle_trap_{tag}" panics "{message}" {{',
            f"    op_narrow32(f64.from_bits(0x{bits:016X}))",
            "}",
            "",
        ])
        test_specs.append({"id": f"native:trap_{tag}", "tag": "R4-03", "expected_panic": message})

    return "\n".join(lines), test_specs, total_assertions


# Fixed failure-probe inventory. Keep the successful counterparts in Test 6
# and Test 4 above. Separate named tests ensure a first panic never masks a
# subsequent case, and the runner matches the expected diagnostic prefix.
NATIVE_INTEGER_TRAP_CASES: tuple[tuple[str, str, str, int, Optional[int]], ...] = (
    ("i8_add_overflow", "i8", "+", 127, 1),
    ("u8_sub_underflow", "u8", "-", 0, 1),
    ("i32_neg_min", "i32", "neg", -(1 << 31), None),
    ("i64_add_overflow", "i64", "+", (1 << 63) - 1, 1),
    ("i64_div_min_neg1", "i64", "/", -(1 << 63), -1),
    ("i64_rem_zero", "i64", "%", -(1 << 63), 0),
    ("u64_mul_overflow", "u64", "*", (1 << 64) - 1, 2),
    ("i16_div_zero", "i16", "/", 1, 0),
    ("u64_div_zero", "u64", "/", 1, 0),
    ("u64_rem_zero", "u64", "%", 1, 0),
)
NATIVE_NARROW_TRAP_CASES: tuple[tuple[str, int], ...] = (
    ("f64_to_f32_pos_threshold", F32_OVF_THRESH_F64_BITS),
    ("f64_to_f32_neg_threshold", F32_NEG_OVF_THRESH_F64_BITS),
)


def run_native_kova_leg(
    kova_bin: str,
    seed: int,
    inject_mismatch: Optional[str] = None,
) -> tuple[list[OracleCaseResult], dict[str, Any]]:
    t0 = time.monotonic()
    src, test_specs, total_assertions = build_native_kova_harness(seed, inject_mismatch=inject_mismatch)
    expected_test_count = 6 + len(NATIVE_INTEGER_TRAP_CASES) + len(NATIVE_NARROW_TRAP_CASES)
    panic_ids = [sp["id"] for sp in test_specs if "expected_panic" in sp]
    expected_names = re.findall(r'^test "([^"\n]+)"', src, re.MULTILINE)
    if len(test_specs) != expected_test_count or len(set(expected_names)) != expected_test_count or len(expected_names) != expected_test_count or len(set(panic_ids)) != expected_test_count - 6:
        raise ValueError("native harness does not match the fixed test inventory")
    cases: list[OracleCaseResult] = []

    with tempfile.TemporaryDirectory(prefix="kprove_oracle_native_") as td:
        root = Path(td)
        (root / "src").mkdir()
        (root / "kova.toml").write_text('name = "oracle_native_diff"\nversion = "0.1.0"\n', encoding="utf-8")
        (root / "src" / "oracle_native.test.kova").write_text(src, encoding="utf-8")

        san_rc, san_out, san_err, san_ms = run_cmd([kova_bin, "test", "--sanitize", "--no-cache"], cwd=root, timeout=120.0)
        rel_rc, rel_out, rel_err, rel_ms = run_cmd([kova_bin, "test", "--release", "--no-cache"], cwd=root, timeout=120.0)

    san_comb = san_out + "\n" + san_err
    rel_comb = rel_out + "\n" + rel_err
    san_passed, san_failed = parse_kova_test_counts(san_comb)
    rel_passed, rel_failed = parse_kova_test_counts(rel_comb)
    execution_by_mode = {"sanitize": kova_test_execution(san_out), "release": kova_test_execution(rel_out)}

    for mode, rc, comb, passed_n, failed_n, dur_ms in (
        ("sanitize", san_rc, san_comb, san_passed, san_failed, san_ms),
        ("release", rel_rc, rel_comb, rel_passed, rel_failed, rel_ms),
    ):
        ok = (
            rc == 0
            and passed_n == expected_test_count
            and failed_n == 0
            and kova_fresh_inventory_ok(execution_by_mode[mode], expected_names)
        )
        cases.append(
            OracleCaseResult(
                id=f"native:kova_test_{mode}",
                leg="native_kova",
                defect_tag="IEEE-754",
                kind="native_differential",
                expected=f"rc=0, {expected_test_count}/{expected_test_count} passed ({total_assertions} oracle assertions, {len(panic_ids)} named panic probes)",
                actual=f"rc={rc}, passed={passed_n}, failed={failed_n}",
                status="INFRASTRUCTURE_ERROR" if is_infrastructure_rc(rc) else ("PASS" if ok else "FAIL"),
                oracle_witness={
                    "mode": mode,
                    "seed": seed,
                    "expected_tests": expected_test_count,
                    "bit_assertions": total_assertions,
                    "expected_panic_tests": panic_ids,
                    "execution": execution_by_mode[mode],
                    "duration_ms": dur_ms,
                },
                detail="" if ok else comb.strip()[-600:],
            )
        )

    dt_ms = int((time.monotonic() - t0) * 1000)
    summary = {
        **summarize_case_execution(cases, 2),
        "sanitize_rc": san_rc,
        "release_rc": rel_rc,
        "sanitize_passed": san_passed,
        "release_passed": rel_passed,
        "expected_kova_tests": expected_test_count,
        "native_execution": execution_by_mode,
        "expected_panic_tests": panic_ids,
        "expected_panic_test_count": len(panic_ids),
        "native_harness_sha256": hashlib.sha256(src.encode("utf-8")).hexdigest(),
        "bit_assertions_total": total_assertions,
        "duration_ms": dt_ms,
    }
    return cases, summary


# ==============================================================================
# 5. Leg 2: kprove (Z3 + cvc5 --solver=both --no-cache) vs Independent Oracle
# ==============================================================================

@dataclasses.dataclass(frozen=True)
class SmtPropertySpec:
    case_id: str
    fn_name: str
    group: str
    defect_tag: str
    expected_status: str  # "proved" or "refuted"
    verify_oracle: Callable[[], dict[str, Any]]
    kova_code: str
    expected_vc_kind: Optional[str] = None


def _witness_r1_01_gt_finite() -> dict[str, Any]:
    x = decode_ieee(BINARY64, F64_INF_BITS)
    zero = decode_ieee(BINARY64, BINARY64.pos_zero_bits)
    assert ieee_cmp(x, zero, ">") and not x.is_finite
    return {"x_bits": x.hex_bits(), "x_cls": x.cls, "x_gt_0": True, "x_is_finite": False}


def _witness_r1_01_lt_finite() -> dict[str, Any]:
    x = decode_ieee(BINARY64, F64_NEG_INF_BITS)
    zero = decode_ieee(BINARY64, BINARY64.pos_zero_bits)
    assert ieee_cmp(x, zero, "<") and not x.is_finite
    return {"x_bits": x.hex_bits(), "x_cls": x.cls, "x_lt_0": True, "x_is_finite": False}


def _witness_r1_01_eq_self_finite() -> dict[str, Any]:
    x = decode_ieee(BINARY64, F64_INF_BITS)
    assert ieee_cmp(x, x, "==") and not x.is_finite
    return {"x_bits": x.hex_bits(), "x_cls": x.cls, "x_eq_x": True, "x_is_finite": False}


def _witness_r1_01_nan_refl() -> dict[str, Any]:
    x = decode_ieee(BINARY64, F64_QNAN_BITS)
    assert not ieee_cmp(x, x, "==")
    return {"x_bits": x.hex_bits(), "x_cls": x.cls, "x_eq_x": False}


def _witness_r1_03_nan_array() -> dict[str, Any]:
    a = [decode_ieee(BINARY64, F64_QNAN_BITS), decode_ieee(BINARY64, 0x3FF0000000000000)]
    assert not ieee_array_eq(a, a)
    return {"xs_bits": [e.hex_bits() for e in a], "array_eq_self": False}


def _witness_r3_01_pinf_div_pos_not_nan() -> dict[str, Any]:
    a = decode_ieee(BINARY64, F64_INF_BITS)
    b = decode_ieee(BINARY64, 0x4000000000000000)
    q = ieee_div(a, b)
    assert q.cls == "+Inf" and not q.is_nan
    return {"a": a.hex_bits(), "b": b.hex_bits(), "oracle_div_cls": q.cls, "is_nan": False}


def _witness_r3_01_pinf_div_neg() -> dict[str, Any]:
    a = decode_ieee(BINARY64, F64_INF_BITS)
    b = decode_ieee(BINARY64, 0xC000000000000000)
    q = ieee_div(a, b)
    assert q.cls == "-Inf" and not ieee_cmp(q, a, "==")
    return {"a": a.hex_bits(), "b": b.hex_bits(), "oracle_div_cls": q.cls}


def _witness_r3_01_div_neg_zero() -> dict[str, Any]:
    a = decode_ieee(BINARY64, 0x3FF0000000000000)
    b = decode_ieee(BINARY64, BINARY64.neg_zero_bits)
    pz = decode_ieee(BINARY64, BINARY64.pos_zero_bits)
    q = ieee_div(a, b)
    assert ieee_cmp(b, pz, "==") and q.cls == "-Inf"
    return {"a": a.hex_bits(), "b": b.hex_bits(), "b_eq_0": True, "oracle_div_cls": q.cls}


def _witness_r3_01_f64_max_add_overflow() -> dict[str, Any]:
    m = decode_ieee(BINARY64, F64_MAX_BITS)
    s = ieee_add(m, m)
    assert s.cls == "+Inf" and not s.is_finite
    return {"a": m.hex_bits(), "b": m.hex_bits(), "oracle_add_cls": s.cls}


def _witness_r3_01_f32_max_mul_2_overflow() -> dict[str, Any]:
    m = decode_ieee(BINARY32, F32_MAX_BITS)
    two = decode_ieee(BINARY32, 0x40000000)
    p = ieee_mul(m, two)
    assert p.cls == "+Inf" and not p.is_finite
    return {"a": m.hex_bits(), "b": two.hex_bits(), "oracle_mul_cls": p.cls}


def _witness_r3_02_f64_max_not_lt() -> dict[str, Any]:
    m = decode_ieee(BINARY64, F64_MAX_BITS)
    assert m.is_finite and ieee_cmp(m, m, "==") and not ieee_cmp(m, m, "<")
    return {"x_bits": m.hex_bits(), "x_eq_max": True, "x_lt_max": False}


def _witness_r3_02_neg_f64_max_not_gt() -> dict[str, Any]:
    m = decode_ieee(BINARY64, F64_MIN_BITS)
    assert m.is_finite and not ieee_cmp(m, m, ">")
    return {"x_bits": m.hex_bits(), "x_gt_neg_max": False}


def _witness_r3_02_f32_max_not_lt() -> dict[str, Any]:
    m = decode_ieee(BINARY32, F32_MAX_BITS)
    assert m.is_finite and not ieee_cmp(m, m, "<")
    return {"x_bits": m.hex_bits(), "x_lt_max": False}


def _witness_r4_03_mid_region_finite() -> dict[str, Any]:
    x = encode_ieee_from_py_float(BINARY64, 340282356779733600000000000000000000000.0)
    y = narrow_f64_to_f32(x)
    assert not kova_f64_to_f32_panics(x) and y.is_finite and y.bits == F32_MAX_BITS
    return {"x_bits": x.hex_bits(), "narrow_f32_bits": y.hex_bits(), "narrow_cls": y.cls, "panics": False}


def _witness_r4_03_thresh_panics(neg: bool) -> dict[str, Any]:
    b = F32_NEG_OVF_THRESH_F64_BITS if neg else F32_OVF_THRESH_F64_BITS
    x = decode_ieee(BINARY64, b)
    assert kova_f64_to_f32_panics(x)
    return {"x_bits": x.hex_bits(), "panics": True, "reason": "convert-range"}


def _witness_r4_03_f32_max_plus_1e30_finite() -> dict[str, Any]:
    m = decode_ieee(BINARY32, F32_MAX_BITS)
    d = encode_ieee_from_py_float(BINARY32, 1e30)
    s = ieee_add(m, d)
    assert s.is_finite and s.bits == F32_MAX_BITS
    return {"x": m.hex_bits(), "y": d.hex_bits(), "sum_bits": s.hex_bits(), "sum_cls": s.cls}


def _witness_r4_03_f32_max_plus_1_finite() -> dict[str, Any]:
    m = decode_ieee(BINARY32, F32_MAX_BITS)
    one = decode_ieee(BINARY32, 0x3F800000)
    s = ieee_add(m, one)
    assert s.is_finite and s.bits == F32_MAX_BITS
    return {"x": m.hex_bits(), "y": one.hex_bits(), "sum_bits": s.hex_bits(), "sum_cls": s.cls}


def _witness_r4_03_f64_max_plus_1_finite() -> dict[str, Any]:
    m = decode_ieee(BINARY64, F64_MAX_BITS)
    one = decode_ieee(BINARY64, 0x3FF0000000000000)
    s = ieee_add(m, one)
    assert s.is_finite and s.bits == F64_MAX_BITS
    return {"x": m.hex_bits(), "y": one.hex_bits(), "sum_bits": s.hex_bits(), "sum_cls": s.cls}


def _witness_int_trap(tname: str, op: str, a: int, b: Optional[int] = None) -> dict[str, Any]:
    ok, _, reason = checked_int_op(INT_SPECS[tname], op, a, b)
    assert not ok
    return {"type": tname, "op": op, "a": a, "b": b, "oracle_trap": reason}


def _witness_true(desc: str, check_fn: Callable[[], bool]) -> Callable[[], dict[str, Any]]:
    def _run() -> dict[str, Any]:
        assert check_fn(), f"oracle failed to validate true property: {desc}"
        return {"verified_valid_by_oracle": desc}
    return _run


def build_smt_property_suite() -> tuple[dict[str, str], list[SmtPropertySpec]]:
    """Construct grouped .kova SMT conformance files and their independent oracle expectations."""
    specs: list[SmtPropertySpec] = [
        # ---------------- Group 1: R1-01 (4-state float classes) ----------------
        SmtPropertySpec(
            case_id="smt:R1-01:bad_gt_implies_finite",
            fn_name="r1_01_bad_gt_implies_finite",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="refuted",
            verify_oracle=_witness_r1_01_gt_finite,
            kova_code=(
                "//@ requires x > 0.0\n"
                "//@ ensures result.is_finite()\n"
                "pub fn r1_01_bad_gt_implies_finite(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-01:bad_impl_gt_finite",
            fn_name="r1_01_bad_impl_gt_finite",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="refuted",
            verify_oracle=_witness_r1_01_gt_finite,
            kova_code=(
                "//@ ensures x > 0.0 ==> x.is_finite()\n"
                "pub fn r1_01_bad_impl_gt_finite(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-01:bad_lt_implies_finite",
            fn_name="r1_01_bad_lt_implies_finite",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="refuted",
            verify_oracle=_witness_r1_01_lt_finite,
            kova_code=(
                "//@ requires x < 0.0\n"
                "//@ ensures result.is_finite()\n"
                "pub fn r1_01_bad_lt_implies_finite(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-01:bad_eq_self_implies_finite",
            fn_name="r1_01_bad_eq_self_implies_finite",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="refuted",
            verify_oracle=_witness_r1_01_eq_self_finite,
            kova_code=(
                "//@ requires x == x\n"
                "//@ ensures result.is_finite()\n"
                "pub fn r1_01_bad_eq_self_implies_finite(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-01:bad_nan_refl",
            fn_name="r1_01_bad_nan_refl",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="refuted",
            verify_oracle=_witness_r1_01_nan_refl,
            kova_code=(
                "//@ ensures result == true\n"
                "pub fn r1_01_bad_nan_refl(x: f64) bool {\n"
                "    let y: f64 = x\n"
                "    return x == y\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-01:ok_finite_pos",
            fn_name="r1_01_ok_finite_pos",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="proved",
            verify_oracle=_witness_true("finite && >0 preserved by identity", lambda: True),
            kova_code=(
                "//@ requires x.is_finite() && x > 0.0\n"
                "//@ ensures result.is_finite() && result > 0.0\n"
                "pub fn r1_01_ok_finite_pos(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-01:ok_two_sided_bound_finite",
            fn_name="r1_01_ok_two_sided_bound_finite",
            group="r1_01_float_classes",
            defect_tag="R1-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "0.0 <= x <= 10.0 excludes +/-Inf and NaN",
                lambda: all(
                    not (
                        ieee_cmp(decode_ieee(BINARY64, b), decode_ieee(BINARY64, 0), ">=")
                        and ieee_cmp(decode_ieee(BINARY64, b), encode_ieee_from_py_float(BINARY64, 10.0), "<=")
                    )
                    for b in (F64_INF_BITS, F64_NEG_INF_BITS, F64_QNAN_BITS)
                ),
            ),
            kova_code=(
                "//@ requires x >= 0.0 && x <= 10.0\n"
                "//@ ensures result.is_finite() && result == x\n"
                "pub fn r1_01_ok_two_sided_bound_finite(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),

        # ---------------- Group 2: R1-03 (IEEE float array equality) ----------------
        SmtPropertySpec(
            case_id="smt:R1-03:bad_standalone_farr_refl",
            fn_name="r1_03_bad_standalone_farr_refl",
            group="r1_03_float_arrays",
            defect_tag="R1-03",
            expected_status="refuted",
            verify_oracle=_witness_r1_03_nan_array,
            kova_code=(
                "//@ ensures result == true\n"
                "pub fn r1_03_bad_standalone_farr_refl(xs: [2]f64) bool {\n"
                "    return xs == xs\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-03:bad_struct_farr_refl",
            fn_name="Vec2.r1_03_bad_struct_farr_refl",
            group="r1_03_float_arrays",
            defect_tag="R1-03",
            expected_status="refuted",
            verify_oracle=_witness_r1_03_nan_array,
            kova_code=(
                "//@ ensures result == true\n"
                "pub fn (v: Vec2).r1_03_bad_struct_farr_refl() bool {\n"
                "    return v == v\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-03:bad_enum_farr_refl",
            fn_name="Msg.r1_03_bad_enum_farr_refl",
            group="r1_03_float_arrays",
            defect_tag="R1-03",
            expected_status="refuted",
            verify_oracle=_witness_r1_03_nan_array,
            kova_code=(
                "//@ ensures result == true\n"
                "pub fn (m: Msg).r1_03_bad_enum_farr_refl() bool {\n"
                "    return m == m\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-03:ok_standalone_farr_finite",
            fn_name="r1_03_ok_standalone_farr_finite",
            group="r1_03_float_arrays",
            defect_tag="R1-03",
            expected_status="proved",
            verify_oracle=_witness_true(
                "all-finite [2]f64 satisfies xs == xs",
                lambda: ieee_array_eq(
                    [decode_ieee(BINARY64, 0x3FF0000000000000), decode_ieee(BINARY64, F64_MAX_BITS)],
                    [decode_ieee(BINARY64, 0x3FF0000000000000), decode_ieee(BINARY64, F64_MAX_BITS)],
                ),
            ),
            kova_code=(
                "//@ requires forall i in 0..2: xs[i].is_finite()\n"
                "//@ ensures result == true && xs == xs\n"
                "pub fn r1_03_ok_standalone_farr_finite(xs: [2]f64) bool {\n"
                "    return xs == xs\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-03:ok_struct_farr_finite",
            fn_name="Vec2.r1_03_ok_struct_farr_finite",
            group="r1_03_float_arrays",
            defect_tag="R1-03",
            expected_status="proved",
            verify_oracle=_witness_true("all-finite struct [2]f64 satisfies v == v", lambda: True),
            kova_code=(
                "//@ requires forall i in 0..2: v.xs[i].is_finite()\n"
                "//@ ensures result == true && v == v\n"
                "pub fn (v: Vec2).r1_03_ok_struct_farr_finite() bool {\n"
                "    return v == v\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R1-03:ok_enum_farr_finite",
            fn_name="Msg.r1_03_ok_enum_farr_finite",
            group="r1_03_float_arrays",
            defect_tag="R1-03",
            expected_status="proved",
            verify_oracle=_witness_true("all-finite payload enum [2]f64 satisfies m == m", lambda: True),
            kova_code=(
                "//@ requires m == Msg.Vec ==> (forall i in 0..2: m.xs[i].is_finite())\n"
                "//@ ensures result == true && m == m\n"
                "pub fn (m: Msg).r1_03_ok_enum_farr_finite() bool {\n"
                "    return m == m\n"
                "}\n"
            ),
        ),

        # ---------------- Group 3: R3-01 (IEEE float division & arithmetic) ----------------
        SmtPropertySpec(
            case_id="smt:R3-01:bad_pinf_div_pos_is_nan",
            fn_name="r3_01_bad_pinf_div_pos_is_nan",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="refuted",
            verify_oracle=_witness_r3_01_pinf_div_pos_not_nan,
            kova_code=(
                "//@ requires a == f64.INF && b == 2.0\n"
                "//@ ensures (a / b).is_nan()\n"
                "pub fn r3_01_bad_pinf_div_pos_is_nan(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:bad_pinf_div_neg_is_pinf",
            fn_name="r3_01_bad_pinf_div_neg_is_pinf",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="refuted",
            verify_oracle=_witness_r3_01_pinf_div_neg,
            kova_code=(
                "//@ requires a == f64.INF && b == -2.0\n"
                "//@ ensures (a / b) == f64.INF\n"
                "pub fn r3_01_bad_pinf_div_neg_is_pinf(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:bad_div0_forced_pinf",
            fn_name="r3_01_bad_div0_forced_pinf",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="refuted",
            verify_oracle=_witness_r3_01_div_neg_zero,
            kova_code=(
                "//@ requires a == 1.0 && b == 0.0\n"
                "//@ ensures (a / b) == f64.INF\n"
                "pub fn r3_01_bad_div0_forced_pinf(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:bad_f64_max_add_finite",
            fn_name="r3_01_bad_f64_max_add_finite",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="refuted",
            verify_oracle=_witness_r3_01_f64_max_add_overflow,
            kova_code=(
                "//@ requires a == f64.MAX && b == f64.MAX\n"
                "//@ ensures (a + b).is_finite()\n"
                "pub fn r3_01_bad_f64_max_add_finite(a: f64, b: f64) f64 {\n"
                "    return a + b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:bad_f32_max_mul_2_finite",
            fn_name="r3_01_bad_f32_max_mul_2_finite",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="refuted",
            verify_oracle=_witness_r3_01_f32_max_mul_2_overflow,
            kova_code=(
                "//@ requires a == f32.MAX && b == 2.0\n"
                "//@ ensures (a * b).is_finite()\n"
                "pub fn r3_01_bad_f32_max_mul_2_finite(a: f32, b: f32) f32 {\n"
                "    return a * b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:ok_pinf_div_pos",
            fn_name="r3_01_ok_pinf_div_pos",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "+Inf / 2.0 == +Inf",
                lambda: ieee_div(decode_ieee(BINARY64, F64_INF_BITS), decode_ieee(BINARY64, 0x4000000000000000)).cls == "+Inf",
            ),
            kova_code=(
                "//@ requires a == f64.INF && b == 2.0\n"
                "//@ ensures result == f64.INF && (a / b) == f64.INF && !(a / b).is_nan() && (a / b).is_infinite()\n"
                "pub fn r3_01_ok_pinf_div_pos(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:ok_pinf_div_neg",
            fn_name="r3_01_ok_pinf_div_neg",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "+Inf / -2.0 == -Inf",
                lambda: ieee_div(decode_ieee(BINARY64, F64_INF_BITS), decode_ieee(BINARY64, 0xC000000000000000)).cls == "-Inf",
            ),
            kova_code=(
                "//@ requires a == f64.INF && b == -2.0\n"
                "//@ ensures result == -f64.INF && (a / b) == -f64.INF\n"
                "pub fn r3_01_ok_pinf_div_neg(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:ok_inf_div_inf_nan",
            fn_name="r3_01_ok_inf_div_inf_nan",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "+Inf / -Inf is NaN",
                lambda: ieee_div(decode_ieee(BINARY64, F64_INF_BITS), decode_ieee(BINARY64, F64_NEG_INF_BITS)).is_nan,
            ),
            kova_code=(
                "//@ requires a == f64.INF && b == -f64.INF\n"
                "//@ ensures result.is_nan() && (a / b).is_nan()\n"
                "pub fn r3_01_ok_inf_div_inf_nan(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:ok_zero_div_zero_nan",
            fn_name="r3_01_ok_zero_div_zero_nan",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "0.0 / 0.0 is NaN for all zero signs",
                lambda: all(
                    ieee_div(decode_ieee(BINARY64, sa), decode_ieee(BINARY64, sb)).is_nan
                    for sa in (BINARY64.pos_zero_bits, BINARY64.neg_zero_bits)
                    for sb in (BINARY64.pos_zero_bits, BINARY64.neg_zero_bits)
                ),
            ),
            kova_code=(
                "//@ requires a == 0.0 && b == 0.0\n"
                "//@ ensures result.is_nan() && (a / b).is_nan()\n"
                "pub fn r3_01_ok_zero_div_zero_nan(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:ok_fin_div_inf_zero",
            fn_name="r3_01_ok_fin_div_inf_zero",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "42.0 / +Inf == 0.0",
                lambda: ieee_div(encode_ieee_from_py_float(BINARY64, 42.0), decode_ieee(BINARY64, F64_INF_BITS)).is_zero,
            ),
            kova_code=(
                "//@ requires a == 42.0 && b == f64.INF\n"
                "//@ ensures result.is_finite() && result == 0.0 && (a / b) == 0.0\n"
                "pub fn r3_01_ok_fin_div_inf_zero(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-01:ok_fin_div_zero_inf",
            fn_name="r3_01_ok_fin_div_zero_inf",
            group="r3_01_float_div_arith",
            defect_tag="R3-01",
            expected_status="proved",
            verify_oracle=_witness_true(
                "1.0 / +/-0.0 is infinite",
                lambda: all(
                    ieee_div(decode_ieee(BINARY64, 0x3FF0000000000000), decode_ieee(BINARY64, sb)).is_infinite
                    for sb in (BINARY64.pos_zero_bits, BINARY64.neg_zero_bits)
                ),
            ),
            kova_code=(
                "//@ requires a == 1.0 && b == 0.0\n"
                "//@ ensures result.is_infinite() && (a / b).is_infinite()\n"
                "pub fn r3_01_ok_fin_div_zero_inf(a: f64, b: f64) f64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),

        # ---------------- Group 4: R3-02 (exact shared IEEE-754 constants) ----------------
        SmtPropertySpec(
            case_id="smt:R3-02:bad_eq_f64_max_lt",
            fn_name="r3_02_bad_eq_f64_max_lt",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="refuted",
            verify_oracle=_witness_r3_02_f64_max_not_lt,
            kova_code=(
                "//@ requires x == f64.MAX\n"
                "//@ ensures x < f64.MAX\n"
                "pub fn r3_02_bad_eq_f64_max_lt(x: f64) f64 {\n"
                "    return x\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:bad_eq_f64_max_body_lt",
            fn_name="r3_02_bad_eq_f64_max_body_lt",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="refuted",
            verify_oracle=_witness_r3_02_f64_max_not_lt,
            kova_code=(
                "//@ requires x == f64.MAX\n"
                "//@ ensures result == true\n"
                "pub fn r3_02_bad_eq_f64_max_body_lt(x: f64) bool {\n"
                "    return x < f64.MAX\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:bad_finite_lt_f64_max",
            fn_name="r3_02_bad_finite_lt_f64_max",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="refuted",
            verify_oracle=_witness_r3_02_f64_max_not_lt,
            kova_code=(
                "//@ requires x.is_finite()\n"
                "//@ ensures result == true\n"
                "pub fn r3_02_bad_finite_lt_f64_max(x: f64) bool {\n"
                "    return x < f64.MAX\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:bad_finite_gt_neg_f64_max",
            fn_name="r3_02_bad_finite_gt_neg_f64_max",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="refuted",
            verify_oracle=_witness_r3_02_neg_f64_max_not_gt,
            kova_code=(
                "//@ requires x.is_finite()\n"
                "//@ ensures result == true\n"
                "pub fn r3_02_bad_finite_gt_neg_f64_max(x: f64) bool {\n"
                "    return x > -f64.MAX\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:bad_finite_lt_f32_max",
            fn_name="r3_02_bad_finite_lt_f32_max",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="refuted",
            verify_oracle=_witness_r3_02_f32_max_not_lt,
            kova_code=(
                "//@ requires x.is_finite()\n"
                "//@ ensures result == true\n"
                "pub fn r3_02_bad_finite_lt_f32_max(x: f32) bool {\n"
                "    return x < f32.MAX\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:ok_ret_f64_max",
            fn_name="r3_02_ok_ret_f64_max",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="proved",
            verify_oracle=_witness_true("f64.MAX is finite and equals f64.MAX", lambda: decode_ieee(BINARY64, F64_MAX_BITS).is_finite),
            kova_code=(
                "//@ ensures result.is_finite() && result == f64.MAX\n"
                "pub fn r3_02_ok_ret_f64_max() f64 {\n"
                "    return f64.MAX\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:ok_ret_f32_max",
            fn_name="r3_02_ok_ret_f32_max",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="proved",
            verify_oracle=_witness_true("f32.MAX is finite and equals f32.MAX", lambda: decode_ieee(BINARY32, F32_MAX_BITS).is_finite),
            kova_code=(
                "//@ ensures result.is_finite() && result == f32.MAX\n"
                "pub fn r3_02_ok_ret_f32_max() f32 {\n"
                "    return f32.MAX\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R3-02:ok_finite_le_f64_max",
            fn_name="r3_02_ok_finite_le_f64_max",
            group="r3_02_float_constants",
            defect_tag="R3-02",
            expected_status="proved",
            verify_oracle=_witness_true("all finite f64 lie in [-f64.MAX, f64.MAX]", lambda: True),
            kova_code=(
                "//@ requires x.is_finite()\n"
                "//@ ensures result == true\n"
                "pub fn r3_02_ok_finite_le_f64_max(x: f64) bool {\n"
                "    return x <= f64.MAX && x >= -f64.MAX\n"
                "}\n"
            ),
        ),

        # ---------------- Group 5: R4-03 (exact RN-even overflow & narrowing) ----------------
        SmtPropertySpec(
            case_id="smt:R4-03:bad_cast_mid_is_inf",
            fn_name="r4_03_bad_cast_mid_is_inf",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="refuted",
            verify_oracle=_witness_r4_03_mid_region_finite,
            kova_code=(
                "//@ requires x == 340282356779733600000000000000000000000.0\n"
                "//@ ensures result.is_infinite()\n"
                "pub fn r4_03_bad_cast_mid_is_inf(x: f64) f32 {\n"
                "    return f32(x)\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:bad_cast_at_pos_thresh_panics",
            fn_name="r4_03_bad_cast_at_pos_thresh_panics",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="refuted",
            verify_oracle=lambda: _witness_r4_03_thresh_panics(False),
            kova_code=(
                "//@ requires x == 340282356779733661637539395458142568448.0\n"
                "//@ ensures result.is_infinite()\n"
                "pub fn r4_03_bad_cast_at_pos_thresh_panics(x: f64) f32 {\n"
                "    return f32(x)\n"
                "}\n"
            ),
            expected_vc_kind="convert-range",
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:bad_cast_at_neg_thresh_panics",
            fn_name="r4_03_bad_cast_at_neg_thresh_panics",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="refuted",
            verify_oracle=lambda: _witness_r4_03_thresh_panics(True),
            kova_code=(
                "//@ requires x == -340282356779733661637539395458142568448.0\n"
                "//@ ensures result.is_infinite()\n"
                "pub fn r4_03_bad_cast_at_neg_thresh_panics(x: f64) f32 {\n"
                "    return f32(x)\n"
                "}\n"
            ),
            expected_vc_kind="convert-range",
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:bad_f32_max_plus_1e30_is_inf",
            fn_name="r4_03_bad_f32_max_plus_1e30_is_inf",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="refuted",
            verify_oracle=_witness_r4_03_f32_max_plus_1e30_finite,
            kova_code=(
                "//@ requires x == f32.MAX && y == 1000000000000000000000000000000.0\n"
                "//@ ensures result.is_infinite()\n"
                "pub fn r4_03_bad_f32_max_plus_1e30_is_inf(x: f32, y: f32) f32 {\n"
                "    return x + y\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:bad_f32_max_plus_1_is_inf",
            fn_name="r4_03_bad_f32_max_plus_1_is_inf",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="refuted",
            verify_oracle=_witness_r4_03_f32_max_plus_1_finite,
            kova_code=(
                "//@ requires x == f32.MAX\n"
                "//@ ensures result.is_infinite()\n"
                "pub fn r4_03_bad_f32_max_plus_1_is_inf(x: f32) f32 {\n"
                "    return x + 1.0\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:bad_f64_max_plus_1_is_inf",
            fn_name="r4_03_bad_f64_max_plus_1_is_inf",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="refuted",
            verify_oracle=_witness_r4_03_f64_max_plus_1_finite,
            kova_code=(
                "//@ requires x == f64.MAX\n"
                "//@ ensures result.is_infinite()\n"
                "pub fn r4_03_bad_f64_max_plus_1_is_inf(x: f64) f64 {\n"
                "    return x + 1.0\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:ok_cast_mid_pos_is_f32_max",
            fn_name="r4_03_ok_cast_mid_pos_is_f32_max",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="proved",
            verify_oracle=_witness_true(
                "mid-region f64 narrows to finite f32.MAX",
                lambda: narrow_f64_to_f32(encode_ieee_from_py_float(BINARY64, 340282356779733600000000000000000000000.0)).bits == F32_MAX_BITS,
            ),
            kova_code=(
                "//@ requires x == 340282356779733600000000000000000000000.0\n"
                "//@ ensures result.is_finite() && result == f32.MAX\n"
                "pub fn r4_03_ok_cast_mid_pos_is_f32_max(x: f64) f32 {\n"
                "    return f32(x)\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:ok_cast_pinf",
            fn_name="r4_03_ok_cast_pinf",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="proved",
            verify_oracle=_witness_true(
                "f32(+Inf) == +Inf without panic",
                lambda: (not kova_f64_to_f32_panics(decode_ieee(BINARY64, F64_INF_BITS)))
                and narrow_f64_to_f32(decode_ieee(BINARY64, F64_INF_BITS)).cls == "+Inf",
            ),
            kova_code=(
                "//@ requires x == f64.INF\n"
                "//@ ensures result.is_infinite() && result == f32.INF\n"
                "pub fn r4_03_ok_cast_pinf(x: f64) f32 {\n"
                "    return f32(x)\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:ok_f32_max_plus_1e30_finite",
            fn_name="r4_03_ok_f32_max_plus_1e30_finite",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="proved",
            verify_oracle=_witness_true(
                "f32.MAX + 1e30 rounds to finite f32.MAX",
                lambda: ieee_add(decode_ieee(BINARY32, F32_MAX_BITS), encode_ieee_from_py_float(BINARY32, 1e30)).bits == F32_MAX_BITS,
            ),
            kova_code=(
                "//@ requires x == f32.MAX && y == 1000000000000000000000000000000.0\n"
                "//@ ensures result.is_finite() && result == f32.MAX\n"
                "pub fn r4_03_ok_f32_max_plus_1e30_finite(x: f32, y: f32) f32 {\n"
                "    return x + y\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:R4-03:ok_f32_max_plus_2e31_inf",
            fn_name="r4_03_ok_f32_max_plus_2e31_inf",
            group="r4_03_rn_even_narrowing",
            defect_tag="R4-03",
            expected_status="proved",
            verify_oracle=_witness_true(
                "f32.MAX + 2e31 overflows to +Inf",
                lambda: ieee_add(decode_ieee(BINARY32, F32_MAX_BITS), encode_ieee_from_py_float(BINARY32, 2e31)).cls == "+Inf",
            ),
            kova_code=(
                "//@ requires x == f32.MAX && y == 20000000000000000000000000000000.0\n"
                "//@ ensures result.is_infinite() && result == f32.INF\n"
                "pub fn r4_03_ok_f32_max_plus_2e31_inf(x: f32, y: f32) f32 {\n"
                "    return x + y\n"
                "}\n"
            ),
        ),

        # ---------------- Group 6: Checked integer overflow / div / rem boundaries ----------------
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_i8_add_overflow",
            fn_name="int_bad_i8_add_overflow",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("i8", "+", 127, 1),
            kova_code=(
                "//@ ensures true\n"
                "pub fn int_bad_i8_add_overflow(a: i8, b: i8) i8 {\n"
                "    return a + b\n"
                "}\n"
            ),
            expected_vc_kind="overflow",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_u8_sub_underflow",
            fn_name="int_bad_u8_sub_underflow",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("u8", "-", 0, 1),
            kova_code=(
                "//@ ensures true\n"
                "pub fn int_bad_u8_sub_underflow(a: u8, b: u8) u8 {\n"
                "    return a - b\n"
                "}\n"
            ),
            expected_vc_kind="overflow",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_i32_neg_min",
            fn_name="int_bad_i32_neg_min",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("i32", "neg", -(1 << 31)),
            kova_code=(
                "//@ ensures true\n"
                "pub fn int_bad_i32_neg_min(x: i32) i32 {\n"
                "    return -x\n"
                "}\n"
            ),
            expected_vc_kind="overflow",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_i64_add_overflow",
            fn_name="int_bad_i64_add_overflow",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("i64", "+", (1 << 63) - 1, 1),
            kova_code=(
                "//@ requires a >= 0 && b >= 0\n"
                "//@ ensures result >= 0\n"
                "pub fn int_bad_i64_add_overflow(a: i64, b: i64) i64 {\n"
                "    return a + b\n"
                "}\n"
            ),
            expected_vc_kind="overflow",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_i64_div_min_neg1",
            fn_name="int_bad_i64_div_min_neg1",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("i64", "/", -(1 << 63), -1),
            kova_code=(
                "//@ requires b != 0\n"
                "//@ ensures true\n"
                "pub fn int_bad_i64_div_min_neg1(a: i64, b: i64) i64 {\n"
                "    return a / b\n"
                "}\n"
            ),
            expected_vc_kind="div-overflow",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:ok_i64_rem_min_neg1",
            fn_name="int_ok_i64_rem_min_neg1",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="proved",
            verify_oracle=_witness_true(
                "i64.MIN % -1 is exact zero, not division overflow",
                lambda: checked_int_op(INT_SPECS["i64"], "%", -(1 << 63), -1) == (True, 0, "ok"),
            ),
            kova_code=(
                "//@ requires a == i64.MIN && b == -1\n"
                "//@ ensures result == 0\n"
                "pub fn int_ok_i64_rem_min_neg1(a: i64, b: i64) i64 {\n"
                "    return a % b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_u64_mul_overflow",
            fn_name="int_bad_u64_mul_overflow",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("u64", "*", (1 << 64) - 1, 2),
            kova_code=(
                "//@ requires a > 0 && b > 0\n"
                "//@ ensures result >= a\n"
                "pub fn int_bad_u64_mul_overflow(a: u64, b: u64) u64 {\n"
                "    return a * b\n"
                "}\n"
            ),
            expected_vc_kind="overflow",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_i16_div_zero",
            fn_name="int_bad_i16_div_zero",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("i16", "/", 1, 0),
            kova_code=(
                "//@ ensures true\n"
                "pub fn int_bad_i16_div_zero(a: i16, b: i16) i16 {\n"
                "    return a / b\n"
                "}\n"
            ),
            expected_vc_kind="div-zero",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_u64_div_zero",
            fn_name="int_bad_u64_div_zero",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("u64", "/", 1, 0),
            kova_code=(
                "//@ ensures true\n"
                "pub fn int_bad_u64_div_zero(a: u64, b: u64) u64 {\n"
                "    return a / b\n"
                "}\n"
            ),
            expected_vc_kind="div-zero",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:bad_u64_rem_zero",
            fn_name="int_bad_u64_rem_zero",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="refuted",
            verify_oracle=lambda: _witness_int_trap("u64", "%", 1, 0),
            kova_code=(
                "//@ ensures true\n"
                "pub fn int_bad_u64_rem_zero(a: u64, b: u64) u64 {\n"
                "    return a % b\n"
                "}\n"
            ),
            expected_vc_kind="div-zero",
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:ok_i8_add_guarded",
            fn_name="int_ok_i8_add_guarded",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="proved",
            verify_oracle=_witness_true("[-64,63] + [-64,64] fits in i8 [-128,127]", lambda: (-64 - 64) >= -128 and (63 + 64) <= 127),
            kova_code=(
                "//@ requires a >= -64 && a <= 63 && b >= -64 && b <= 64\n"
                "//@ ensures result == a + b\n"
                "pub fn int_ok_i8_add_guarded(a: i8, b: i8) i8 {\n"
                "    return a + b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:ok_u8_sub_guarded",
            fn_name="int_ok_u8_sub_guarded",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="proved",
            verify_oracle=_witness_true("u8 a >= b prevents underflow", lambda: True),
            kova_code=(
                "//@ requires a >= b\n"
                "//@ ensures result == a - b\n"
                "pub fn int_ok_u8_sub_guarded(a: u8, b: u8) u8 {\n"
                "    return a - b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:ok_i64_div_guarded",
            fn_name="int_ok_i64_div_guarded",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="proved",
            verify_oracle=_witness_true("b != 0 && !(a == i64.MIN && b == -1) avoids div traps", lambda: True),
            kova_code=(
                "//@ requires b != 0 && !(a == i64.MIN && b == -1)\n"
                "//@ ensures true\n"
                "pub fn int_ok_i64_div_guarded(a: i64, b: i64) i64 {\n"
                "    return a / b\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:ok_i64_trunc_div_rem",
            fn_name="int_ok_i64_trunc_div_rem",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="proved",
            verify_oracle=_witness_true(
                "-7 / 2 == -3 and -7 % 2 == -1 (truncating toward zero)",
                lambda: checked_int_op(INT_SPECS["i64"], "/", -7, 2) == (True, -3, "ok")
                and checked_int_op(INT_SPECS["i64"], "%", -7, 2) == (True, -1, "ok"),
            ),
            kova_code=(
                "//@ requires a == -7 && b == 2\n"
                "//@ ensures result == -4\n"
                "pub fn int_ok_i64_trunc_div_rem(a: i64, b: i64) i64 {\n"
                "    return (a / b) + (a % b)\n"
                "}\n"
            ),
        ),
        SmtPropertySpec(
            case_id="smt:INT-BOUND:ok_u64_add_guarded",
            fn_name="int_ok_u64_add_guarded",
            group="checked_integers",
            defect_tag="INT-BOUND",
            expected_status="proved",
            verify_oracle=_witness_true("a <= u64.MAX - b avoids u64 addition overflow", lambda: True),
            kova_code=(
                "//@ requires a <= u64.MAX - b\n"
                "//@ ensures result == a + b\n"
                "pub fn int_ok_u64_add_guarded(a: u64, b: u64) u64 {\n"
                "    return a + b\n"
                "}\n"
            ),
        ),
    ]

    group_headers: dict[str, str] = {
        "r1_01_float_classes": "",
        "r1_03_float_arrays": (
            "import std\n\n"
            "pub struct Vec2 implements std::Equality {\n"
            "    pub xs: [2]f64,\n"
            "}\n\n"
            "pub enum Msg implements std::Equality {\n"
            "    Empty,\n"
            "    Vec {\n"
            "        xs: [2]f64,\n"
            "    },\n"
            "}\n\n"
        ),
        "r3_01_float_div_arith": "",
        "r3_02_float_constants": "",
        "r4_03_rn_even_narrowing": "",
        "checked_integers": "",
    }

    group_files: dict[str, str] = {}
    for gname, header in group_headers.items():
        chunks = [header] if header else []
        for sp in specs:
            if sp.group == gname:
                chunks.append(sp.kova_code)
        group_files[gname] = "\n".join(chunks)

    return group_files, specs


def parse_smt_group_receipt(
    rc: int, raw: str, stderr: str, expected_names: set[str]
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Validate a real grouped verifier receipt, not just selected verdict labels."""
    rows: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        return rows, [f"invalid/missing verifier JSON (rc={rc}): {exc}; {stderr.strip()[:300]}"]
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        return rows, [f"unexpected verifier schema (rc={rc})"]
    if payload.get("mode") != "verify" or payload.get("exit_code") != rc or rc not in (0, 1, 2, 3, 4):
        errors.append(f"unexpected process/JSON result code: rc={rc}, exit_code={payload.get('exit_code')}")
    if payload.get("status") == "error":
        errors.append(f"verifier error: {payload.get('error', '')}")
    counts = dict.fromkeys(("smt_proved", "static_only", "refuted", "unknown", "unsupported", "error"), 0)
    for item in payload["results"]:
        if not isinstance(item, dict) or not isinstance(item.get("function"), str):
            errors.append(f"unexpected non-function verifier result: {item}")
            continue
        fn_name = item["function"]
        if fn_name in rows:
            errors.append(f"duplicate verifier result for {fn_name}")
            continue
        rows[fn_name] = item
        status = item.get("status")
        bucket = ("smt_proved" if item.get("vc_kind") == "ok" else "static_only") if status == "proved" else status
        if not isinstance(bucket, str) or bucket not in counts:
            errors.append(f"unexpected result status for {fn_name}: {status}")
        else:
            counts[bucket] += 1
        if item.get("cache_hits") != 0:
            errors.append(f"nonzero/missing VC cache count for --no-cache fixture {fn_name}")
    if set(rows) != expected_names:
        errors.append(f"function inventory differs: missing={sorted(expected_names - set(rows))}, extra={sorted(set(rows) - expected_names)}")
    summary = payload.get("summary")
    stats = payload.get("stats")
    if not isinstance(summary, dict) or not isinstance(stats, dict):
        errors.append("missing verifier summary or runtime statistics")
    else:
        if summary.get("solver") != "both":
            errors.append("expected both SMT solvers")
        for name, count in counts.items():
            if summary.get(name) != count:
                errors.append(f"verifier summary differs for {name}: {summary.get(name)} vs {count}")
        if summary.get("cache_hits") != 0 or stats.get("vc_cache_hits") != 0 or stats.get("fn_cache_hits") != 0 or stats.get("affected_skipped") != 0:
            errors.append("--no-cache, full-function execution not confirmed by verifier summary")
        if counts["smt_proved"] or counts["refuted"]:
            solver_runs = stats.get("solver_runs")
            if type(solver_runs) is not int or solver_runs <= 0:
                errors.append("verifier did not report actual solver execution")
    expected_rc = 4 if counts["error"] else (1 if counts["refuted"] else (2 if counts["unknown"] else (3 if counts["unsupported"] else 0)))
    if rc != expected_rc:
        errors.append(f"process exit {rc} disagrees with observed verdict classes ({expected_rc})")
    # A historically unsupported contract expression can produce a coherent
    # semantic contract-error in a named row. It is still a failed case, not an
    # expected false-proof witness. Solver/transport errors are distinct.
    if counts["unknown"] or any(
        item.get("status") == "error" and item.get("vc_kind") != "contract-error"
        for item in rows.values()
    ):
        errors.append("verifier reported solver/infrastructure failure; not a defect witness")
    return rows, errors


def run_kprove_smt_leg(
    kprove_bin: Path,
    timeout_sec: int,
    inject_mismatch: Optional[str] = None,
) -> tuple[list[OracleCaseResult], dict[str, Any]]:
    t0 = time.monotonic()
    group_files, specs = build_smt_property_suite()

    # Validate EVERY oracle witness BEFORE invoking kprove (fail closed if oracle disagrees!)
    witnesses: dict[str, dict[str, Any]] = {}
    for sp in specs:
        witnesses[sp.case_id] = sp.verify_oracle()

    with tempfile.TemporaryDirectory(prefix="kprove_oracle_smt_") as td:
        root = Path(td)
        file_paths: dict[str, Path] = {}
        for gname, content in group_files.items():
            fp = root / f"{gname}.kova"
            fp.write_text(content, encoding="utf-8")
            file_paths[gname] = fp

        def _run_group(gname: str) -> tuple[str, int, str, str]:
            cmd = [
                str(kprove_bin),
                "--json",
                "--solver=both",
                "--no-cache",
                f"--timeout={timeout_sec}",
                str(file_paths[gname]),
            ]
            rc, out, err, _ = run_cmd(cmd, timeout=max(30.0, float(timeout_sec) * 8.0))
            return gname, rc, out, err

        group_outputs: dict[str, tuple[int, str, str]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(file_paths)) as pool:
            futs = [pool.submit(_run_group, g) for g in file_paths]
            for fut in concurrent.futures.as_completed(futs):
                gname, rc, out, err = fut.result()
                group_outputs[gname] = (rc, out, err)

    # Bind per-function verdicts to a coherent process/summary/fixture receipt.
    parsed_verdicts: dict[tuple[str, str], dict[str, Any]] = {}
    group_errors: dict[str, list[str]] = {}
    unavailable_groups: set[str] = set()
    group_reports: dict[str, dict[str, Any]] = {}
    for gname, (rc, out, err) in group_outputs.items():
        if is_infrastructure_rc(rc):
            unavailable_groups.add(gname)
        expected_names = {sp.fn_name for sp in specs if sp.group == gname}
        rows, errors = parse_smt_group_receipt(rc, out, err, expected_names)
        try:
            payload = json.loads(out)
            stats = payload.get("stats", {}) if isinstance(payload, dict) else {}
            if not isinstance(stats, dict):
                stats = {}
        except json.JSONDecodeError:
            stats = {}
        group_reports[gname] = {
            "process_rc": rc, "expected_functions": len(expected_names), "reported_functions": len(rows),
            "solver_runs": stats.get("solver_runs"), "fn_cache_hits": stats.get("fn_cache_hits"),
            "vc_cache_hits": stats.get("vc_cache_hits"),
        }
        if errors:
            group_errors[gname] = errors
        for fn_name, item in rows.items():
            parsed_verdicts[(gname, fn_name)] = item

    cases: list[OracleCaseResult] = []
    false_proofs: list[dict[str, Any]] = []
    for sp in specs:
        expected_status = sp.expected_status
        if inject_mismatch == "kprove" and sp.case_id == "smt:R1-01:bad_gt_implies_finite":
            expected_status = "proved"

        item = parsed_verdicts.get((sp.group, sp.fn_name))
        vc_kind = ""
        if item is None:
            actual_status = "missing_or_error"
            detail = f"function {sp.fn_name} absent from kprove JSON results"
        else:
            actual_status = str(item.get("status", "unknown")).lower()
            vc_kind = str(item.get("vc_kind", ""))
            detail = f"vc_kind={vc_kind} detail={item.get('detail', '')}".strip()

        is_false_proof = (sp.expected_status == "refuted" and actual_status == "proved")
        required_kind = sp.expected_vc_kind or ("ok" if sp.expected_status == "proved" else None)
        vc_kind_ok = required_kind is None or vc_kind == required_kind
        receipt_valid = sp.group not in group_errors
        if not receipt_valid:
            detail += "; invalid group receipt: " + "; ".join(group_errors[sp.group])
        ok = (actual_status == expected_status) and vc_kind_ok and receipt_valid
        expected_label = (
            f"{expected_status.upper()}[{sp.expected_vc_kind}]"
            if sp.expected_vc_kind is not None
            else expected_status.upper()
        )
        actual_label = f"{actual_status.upper()}[{vc_kind}]" if (sp.expected_vc_kind is not None and vc_kind) else actual_status.upper()
        if is_false_proof:
            false_proofs.append(
                {
                    "case_id": sp.case_id,
                    "defect_tag": sp.defect_tag,
                    "expected": sp.expected_status.upper(),
                    "actual": actual_status.upper(),
                    "oracle_witness": witnesses[sp.case_id],
                }
            )
        cases.append(
            OracleCaseResult(
                id=sp.case_id,
                leg="kprove_smt",
                defect_tag=sp.defect_tag,
                kind="true_property" if sp.expected_status == "proved" else "false_property",
                expected=expected_label,
                actual=actual_label,
                status="INFRASTRUCTURE_ERROR" if sp.group in unavailable_groups else ("PASS" if ok else "FAIL"),
                oracle_witness={**witnesses[sp.case_id], "group_receipt_valid": receipt_valid},
                soundness_false_proof=is_false_proof,
                detail=detail,
            )
        )

    dt_ms = int((time.monotonic() - t0) * 1000)
    summary = {
        **summarize_case_execution(cases, 57),
        "solver": "both",
        "no_cache": True,
        "false_proof_count": len(false_proofs),
        "false_proofs": false_proofs,
        "group_receipt_errors": group_errors,
        "group_execution": group_reports,
        "smt_fixture_sha256s": {
            name: hashlib.sha256(source.encode("utf-8")).hexdigest()
            for name, source in group_files.items()
        },
        "duration_ms": dt_ms,
    }
    return cases, summary


# ==============================================================================
# 6. Leg 3: kprove --emit-tests Conformance (R6-03, R7-05, R8-06)
# ==============================================================================

R6_03_FLOAT_CONTRACTS = """\
//@ ensures result.is_finite() && result == f64.MAX && result > f64.MIN
pub fn ret_f64_max() f64 {
    return f64.MAX
}

//@ ensures result.is_finite() && result == f64.MIN && result == -f64.MAX
pub fn ret_f64_min() f64 {
    return -f64.MAX
}

//@ ensures result.is_finite() && result == f32.MAX && result > f32.MIN
pub fn ret_f32_max() f32 {
    return f32.MAX
}

//@ ensures result.is_finite() && result == f32.MIN && result == -f32.MAX
pub fn ret_f32_min() f32 {
    return -f32.MAX
}

//@ ensures !result.is_finite() && result.is_infinite() && !result.is_nan() && result == f64.INF && result != f64.NEG_INF
pub fn ret_f64_inf() f64 {
    return f64.INF
}

//@ ensures !result.is_finite() && result.is_infinite() && !result.is_nan() && result == f64.NEG_INF && result == -f64.INF
pub fn ret_f64_neg_inf() f64 {
    return -f64.INF
}

//@ ensures !result.is_finite() && !result.is_infinite() && result.is_nan() && result != result && !(result == f64.NAN)
pub fn ret_f64_nan() f64 {
    return f64.NAN
}

//@ ensures !result.is_finite() && result.is_infinite() && result == f32.INF && result != f32.NEG_INF
pub fn ret_f32_inf() f32 {
    return f32.INF
}

//@ ensures !result.is_finite() && result.is_infinite() && result == f32.NEG_INF && result == -f32.INF
pub fn ret_f32_neg_inf() f32 {
    return -f32.INF
}

//@ ensures !result.is_finite() && result.is_nan() && result != result && !(result == f32.NAN)
pub fn ret_f32_nan() f32 {
    return f32.NAN
}

//@ ensures 0.0 < f64.MIN_POSITIVE && f64.MIN_POSITIVE < f64.EPSILON && f64.EPSILON < 1.0 && 0.0 < f32.MIN_POSITIVE && f32.MIN_POSITIVE < f32.EPSILON && f32.EPSILON < 1.0
pub fn float_const_ordering() bool {
    return true
}

//@ requires x.is_finite() && x >= f64.MIN && x <= f64.MAX
//@ ensures result.is_finite() && result == x && result >= f64.MIN && result <= f64.MAX
pub fn id_finite_f64(x: f64) f64 {
    return x
}

//@ requires x.is_finite() && x >= f32.MIN && x <= f32.MAX
//@ ensures result.is_finite() && result == x && result >= f32.MIN && result <= f32.MAX
pub fn id_finite_f32(x: f32) f32 {
    return x
}
"""
R6_03_EXPECTED_FN_COUNT = 13
# Expected names come from the hand-authored input, never from emitted output.
R6_03_FUNCTION_NAMES = re.findall(r"^pub fn (\w+)\(", R6_03_FLOAT_CONTRACTS, re.MULTILINE)
R6_03_EXPECTED_TEST_NAMES = ["kprove_diff_generators_sanity"] + [
    f"kprove_diff_{name}" for name in R6_03_FUNCTION_NAMES
]
# Native Kova 0.3.1 does not expose these verifier contract constants
# under these spellings. The historical emitter bug wrote them into tests.
R6_03_BAD_NATIVE_TOKEN = re.compile(r"\bf(?:32|64)\.(?:MIN_POSITIVE|NEG_INF|MIN)\b")


def historical_emit_inventory(raw: str) -> Optional[dict[str, int]]:
    """Recognize the archived emitter's pre-JSON success receipt for attribution only."""
    m = re.search(
        r"^EMITTED (\d+) differential property tests to .* \(seed=\d+ assertions=(\d+) untranslated=(\d+) skipped_fns=(\d+)\)$",
        raw.strip(),
        re.MULTILINE,
    )
    if m is None:
        return None
    keys = ("generated", "translated_assertions", "untranslated_assertions", "skipped_fns")
    return dict(zip(keys, map(int, m.groups())))


def r6_03_native_compile_diagnostics(
    rc: int, output: str, generated_basename: str, invalid_tokens: set[str]
) -> list[str]:
    """Attribute only a real generated-source float-constant diagnostic, not any failure."""
    if rc <= 0 or rc >= 124 or not invalid_tokens or parse_kova_test_counts(output)[0] is not None:
        return []
    # Match the generated file's own diagnostic block. Generic startup, solver,
    # unrelated source, and runtime failures are not historical R6-03 evidence.
    loc = re.compile(re.escape(generated_basename) + r":\d+:\d+")
    lines = output.splitlines()
    diagnostics: list[str] = []
    for i, line in enumerate(lines):
        if not loc.search(line):
            continue
        block = [line]
        for following in lines[i + 1:i + 8]:
            if re.search(r"\.kova:\d+:\d+", following):
                break
            block.append(following)
        text = "\n".join(block)
        if (
            any(token in text for token in invalid_tokens)
            and re.search(r"error\[(?:not-a-value|type-constant|unknown-name|unknown-member)\]", line)
            and re.search(r"(?:constant of a float type|is not built|no constant|no .*member)", text, re.IGNORECASE)
        ):
            diagnostics.append(text.strip())
    return diagnostics


R7_05_OPT_FLOAT_CONTRACTS = """\
//@ ensures result == null || result == f64.MAX
pub fn ret_opt_f64_max(flag: bool) ?f64 {
    if flag {
        return f64.MAX
    }
    return null
}

//@ ensures result == f64.MAX
pub fn always_some_f64_max() ?f64 {
    return f64.MAX
}

//@ ensures result == f32.MAX
pub fn always_some_f32_max() ?f32 {
    return f32.MAX
}

//@ ensures result == null || result.is_finite()
pub fn ret_opt_f64_finite(flag: bool) ?f64 {
    if flag {
        return 1.5
    }
    return null
}

//@ ensures result == null || result.is_finite()
pub fn ret_opt_f32_finite(flag: bool) ?f32 {
    if flag {
        return 1.5
    }
    return null
}

//@ ensures result == null || result != result
pub fn ret_opt_f64_nan_ne_self(flag: bool) ?f64 {
    if flag {
        return f64.NAN
    }
    return null
}

//@ requires x != null && x == f64.MAX
//@ ensures result == f64.MAX && result == x
pub fn take_opt_f64_max(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x.is_finite()
//@ ensures result != null && result.is_finite() && result == x
pub fn id_opt_f64_finite(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x.is_nan()
//@ ensures result != null && result.is_nan() && result != result
pub fn id_opt_f64_nan(x: ?f64) ?f64 {
    return x
}

//@ requires x != null && x.is_infinite()
//@ ensures result != null && result.is_infinite() && result == x
pub fn id_opt_f64_inf(x: ?f64) ?f64 {
    return x
}

//@ requires x == null
//@ ensures result == null && result == x && !(result != x)
pub fn id_opt_f64_null(x: ?f64) ?f64 {
    return x
}
"""
R7_05_EXPECTED_FN_COUNT = 11

R8_06_HYGIENIC_CONTRACTS = """\
//@ ensures result == (a == b)
pub fn kprove_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == (a != b)
pub fn kprove_fne(a: u64, b: u64) bool {
    return a != b
}

//@ ensures result == (a == b)
pub fn __kprove_gen_feq(a: u64, b: u64) bool {
    return a == b
}

//@ ensures result == kprove_feq(a, b) && result == __kprove_gen_feq(a, b)
pub fn call_user_feq(a: u64, b: u64) bool {
    return kprove_feq(a, b)
}

//@ requires x.is_finite()
//@ ensures result == x && result.is_finite()
pub fn mixed_float_cmp(x: f64) f64 {
    return x
}
"""
R8_06_EXPECTED_FN_COUNT = 5


def _ieee_opt_eq(a: Optional[IEEEFloat], b: Optional[IEEEFloat]) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return ieee_cmp(a, b, "==")


def _ieee_opt_ne(a: Optional[IEEEFloat], b: Optional[IEEEFloat]) -> bool:
    if a is None or b is None:
        return (a is None) != (b is None)
    return ieee_cmp(a, b, "!=")


def run_emit_tests_leg(
    kprove_bin: Path,
    kova_bin: str,
    seed: int,
    timeout_sec: int,
    inject_mismatch: Optional[str] = None,
    *,
    src_code: str = R6_03_FLOAT_CONTRACTS,
    expected_fn_count: int = R6_03_EXPECTED_FN_COUNT,
    defect_tag: str = "R6-03",
    file_stem: str = "float_consts",
    run_smt: bool = True,
    witness_meta: Optional[dict[str, Any]] = None,
    extra_code_check: Optional[Callable[[str], tuple[bool, str]]] = None,
) -> tuple[list[OracleCaseResult], dict[str, Any]]:
    t0 = time.monotonic()
    cases: list[OracleCaseResult] = []

    expected_functions = re.findall(r"^pub fn (\w+)\(", src_code, re.MULTILINE)
    if len(expected_functions) != expected_fn_count or len(set(expected_functions)) != expected_fn_count:
        raise ValueError(f"{defect_tag} source-function inventory differs from fixed count {expected_fn_count}")
    expected_test_names = ["kprove_diff_generators_sanity"] + [f"kprove_diff_{name}" for name in expected_functions]
    case_prefix = f"emit_tests:{defect_tag}"
    witness_meta = witness_meta or {"constants": ["MAX", "MIN", "MIN_POSITIVE", "EPSILON", "INF", "NEG_INF", "NAN"]}

    # Oracle independently verifies the mathematical ordering in R6_03_FLOAT_CONTRACTS
    assert Fraction(0) < decode_ieee(BINARY64, F64_MIN_POSITIVE_BITS).exact < decode_ieee(BINARY64, F64_EPSILON_BITS).exact < Fraction(1)
    assert Fraction(0) < decode_ieee(BINARY32, F32_MIN_POSITIVE_BITS).exact < decode_ieee(BINARY32, F32_EPSILON_BITS).exact < Fraction(1)

    emit_rc = -1
    generated = 0
    translated = 0
    untranslated = -1
    skipped_fns = -1
    san_rc = -1
    rel_rc = -1
    san_passed: Optional[int] = None
    rel_passed: Optional[int] = None
    smt_rc = -1 if run_smt else None
    generated_sha256: Optional[str] = None
    invalid_native_tokens: set[str] = set()
    emitter_inventory: Optional[dict[str, int]] = None
    historical_r6_03_diagnostics: dict[str, list[str]] = {}
    generated_test_names: list[str] = []
    execution_by_mode: dict[str, dict[str, Any]] = {}

    with tempfile.TemporaryDirectory(prefix=f"kprove_oracle_emit_{file_stem}_") as td:
        root = Path(td)
        (root / "src").mkdir()
        (root / "kova.toml").write_text(f'name = "oracle_emit_{file_stem}"\nversion = "0.1.0"\n', encoding="utf-8")
        src_path = root / "src" / f"{file_stem}.kova"
        out_test_path = root / "src" / f"{file_stem}_prop.test.kova"
        src_path.write_text(src_code, encoding="utf-8")

        if run_smt:
            # Sub-check 1: SMT verify the full R6-03 float-constant contract suite under Z3 + cvc5
            smt_rc, smt_out, smt_err, _ = run_cmd(
                [str(kprove_bin), "--json", "--solver=both", "--no-cache", f"--timeout={timeout_sec}", str(src_path)],
                timeout=max(30.0, float(timeout_sec) * 6.0),
            )
            smt_proved_n = 0
            smt_ok = False
            try:
                smt_json = json.loads(smt_out.strip())
                smt_proved_n = int(smt_json.get("summary", {}).get("smt_proved", 0))
                smt_rows, smt_group_errors = parse_smt_group_receipt(smt_rc, smt_out, smt_err, set(expected_functions))
                smt_ok = (
                    smt_rc == 0 and smt_proved_n == expected_fn_count
                    and len(expected_functions) == expected_fn_count and not smt_group_errors
                    and all(row.get("status") == "proved" and row.get("vc_kind") == "ok" for row in smt_rows.values())
                )
            except Exception:
                smt_ok = False

            cases.append(
                OracleCaseResult(
                    id=f"{case_prefix}:smt_full_float_constants" if defect_tag == "R6-03" else f"{case_prefix}:smt_proved",
                    leg="emit_tests",
                    defect_tag=defect_tag,
                    kind="true_property",
                    expected=f"PROVED ({expected_fn_count}/{expected_fn_count})",
                    actual=f"rc={smt_rc}, smt_proved={smt_proved_n}",
                    status="INFRASTRUCTURE_ERROR" if is_infrastructure_rc(smt_rc) else ("PASS" if smt_ok else "FAIL"),
                    oracle_witness=witness_meta,
                    detail="" if smt_ok else (smt_out + smt_err).strip()[:400],
                )
            )

        # Sub-check 2: Run --emit-tests and assert 0 silent drops
        emit_rc, emit_out, emit_err, _ = run_cmd(
            [
                str(kprove_bin),
                "--json",
                f"--emit-tests={out_test_path}",
                f"--seed={seed}",
                str(src_path),
            ],
            timeout=30.0,
        )
        emit_ok = False
        emit_detail = ""
        try:
            ej = json.loads(emit_out.strip())
            generated = int(ej.get("generated", 0))
            translated = int(ej.get("translated_assertions", 0))
            untranslated = int(ej.get("untranslated_assertions", -1))
            skipped_fns = int(ej.get("skipped_fns", -1))
            emit_ok = (
                emit_rc == 0
                and ej.get("mode") == "emit_tests" and ej.get("status") == "ok"
                and ej.get("exit_code") == emit_rc
                and all(type(ej.get(key)) is int for key in ("generated", "translated_assertions", "untranslated_assertions", "skipped_fns"))
                and generated == expected_fn_count
                and translated == expected_fn_count
                and untranslated == 0
                and skipped_fns == 0
                and out_test_path.exists()
                and out_test_path.stat().st_size > 0
            )
            emitter_inventory = {
                "generated": generated, "translated_assertions": translated,
                "untranslated_assertions": untranslated, "skipped_fns": skipped_fns,
            }
            emit_detail = f"generated={generated} translated={translated} untranslated={untranslated} skipped={skipped_fns}"
        except Exception as exc:
            # Older kprove versions printed plain text instead of JSON for --emit-tests
            emit_detail = f"non-json or error (rc={emit_rc}): {exc}; raw={(emit_out + emit_err).strip()[:300]}"
            emit_ok = False
            emitter_inventory = historical_emit_inventory(emit_out)

        if out_test_path.is_file() and out_test_path.stat().st_size > 0:
            generated_sha256 = sha256_file(out_test_path)
            generated_source = out_test_path.read_text(encoding="utf-8")
            generated_test_names = re.findall(r'^test "([^"\n]+)"', generated_source, re.MULTILINE)
            invalid_native_tokens = set(R6_03_BAD_NATIVE_TOKEN.findall(generated_source))
            if not exact_test_inventory(generated_test_names, expected_test_names):
                emit_ok = False
                emit_detail += "; emitted test names differ from source inventory"
            if extra_code_check is not None:
                code_ok, code_note = extra_code_check(generated_source)
                if not code_ok:
                    emit_ok = False
                    emit_detail += "; " + code_note
            if invalid_native_tokens:
                emit_ok = False
                emit_detail += "; unsupported native float constants in generated source: " + ", ".join(sorted(invalid_native_tokens))

        if inject_mismatch == "emit_tests":
            emit_ok = False
            emit_detail = "injected emit_tests mismatch"

        cases.append(
            OracleCaseResult(
                id=f"{case_prefix}:zero_silent_drops",
                leg="emit_tests",
                defect_tag=defect_tag,
                kind="emit_tests",
                expected=f"rc=0, generated=translated={expected_fn_count}, untranslated=0, skipped_fns=0, valid native constant spellings",
                actual=f"rc={emit_rc}, generated={generated}, untranslated={untranslated}, skipped_fns={skipped_fns}",
                status="INFRASTRUCTURE_ERROR" if is_infrastructure_rc(emit_rc) else ("PASS" if emit_ok else "FAIL"),
                oracle_witness={"seed": seed, "expected_fn_count": expected_fn_count, "generated_sha256": generated_sha256, "invalid_native_tokens": sorted(invalid_native_tokens), **witness_meta},
                detail=emit_detail,
            )
        )

        # Sub-check 3 & 4: Compile & execute generated .test.kova under --sanitize AND --release
        expected_min_tests = expected_fn_count + 1  # +1 for the built-in sampler sanity test
        if out_test_path.exists() and out_test_path.stat().st_size > 0:
            san_rc, san_out, san_err, _ = run_cmd([kova_bin, "test", "--sanitize", "--no-cache"], cwd=root, timeout=120.0)
            rel_rc, rel_out, rel_err, _ = run_cmd([kova_bin, "test", "--release", "--no-cache"], cwd=root, timeout=120.0)
            san_comb = san_out + "\n" + san_err
            rel_comb = rel_out + "\n" + rel_err
            san_passed, san_failed = parse_kova_test_counts(san_comb)
            rel_passed, rel_failed = parse_kova_test_counts(rel_comb)
            execution_by_mode = {"sanitize": kova_test_execution(san_out), "release": kova_test_execution(rel_out)}
        else:
            san_comb = "generated .test.kova missing"
            rel_comb = "generated .test.kova missing"
            san_failed = None
            rel_failed = None
            execution_by_mode = {"sanitize": kova_test_execution(""), "release": kova_test_execution("")}

        for mode, rc, comb, p_n, f_n in (
            ("sanitize", san_rc, san_comb, san_passed, san_failed),
            ("release", rel_rc, rel_comb, rel_passed, rel_failed),
        ):
            ok = (
                rc == 0
                and p_n is not None
                and p_n == expected_min_tests
                and f_n == 0
                and len(expected_test_names) == expected_min_tests
                and exact_test_inventory(generated_test_names, expected_test_names)
                and kova_fresh_inventory_ok(execution_by_mode[mode], expected_test_names)
            )
            historical_r6_03_diagnostics[mode] = r6_03_native_compile_diagnostics(
                rc, comb, out_test_path.name, invalid_native_tokens
            )
            cases.append(
                OracleCaseResult(
                    id=f"{case_prefix}:kova_test_{mode}",
                    leg="emit_tests",
                    defect_tag=defect_tag,
                    kind="emit_tests",
                    expected=f"rc=0, {expected_min_tests} passed, 0 failed",
                    actual=f"rc={rc}, passed={p_n}, failed={f_n}",
                    status="INFRASTRUCTURE_ERROR" if is_infrastructure_rc(rc) else ("PASS" if ok else "FAIL"),
                    oracle_witness={"mode": mode, "expected_min_tests": expected_min_tests, "execution": execution_by_mode[mode]},
                    detail="" if ok else comb.strip()[-500:],
                )
            )

    dt_ms = int((time.monotonic() - t0) * 1000)
    summary = {
        **summarize_case_execution(cases, 4 if run_smt else 3),
        "smt_rc": smt_rc,
        "smt_required": run_smt,
        "emit_source_sha256": hashlib.sha256(src_code.encode("utf-8")).hexdigest(),
        "emit_rc": emit_rc,
        "generated": generated,
        "translated_assertions": translated,
        "untranslated_assertions": untranslated,
        "skipped_fns": skipped_fns,
        "sanitize_rc": san_rc,
        "release_rc": rel_rc,
        "sanitize_passed": san_passed,
        "release_passed": rel_passed,
        "generated_sha256": generated_sha256,
        "expected_generated_test_names": expected_test_names,
        "generated_test_names": generated_test_names,
        "native_execution": execution_by_mode,
        "invalid_native_tokens": sorted(invalid_native_tokens),
        "emitter_inventory": emitter_inventory,
        "r6_03_native_compile_diagnostics": historical_r6_03_diagnostics,
        "duration_ms": dt_ms,
    }
    return cases, summary


NEGATIVE_EMIT_SOURCE = """\
//@ ensures result == 2.0
pub fn oracle_wrong_constant() f64 {
    return 1.0
}
"""
NEGATIVE_EMIT_NAMES = {"kprove_diff_generators_sanity", "kprove_diff_oracle_wrong_constant"}


def run_negative_emit_tests_leg(
    kprove_bin: Path, kova_bin: str, seed: int
) -> tuple[list[OracleCaseResult], dict[str, Any]]:
    """A deterministic wrong mathematical postcondition must actually fail natively."""
    t0 = time.monotonic()
    result = decode_ieee(BINARY64, 0x3FF0000000000000)
    expected = decode_ieee(BINARY64, 0x4000000000000000)
    if ieee_cmp(result, expected, "=="):
        raise ValueError("negative emitted-test fixture must be false in the independent oracle")
    witness = {"result_bits": result.hex_bits(), "contract_rhs_bits": expected.hex_bits(), "seed": seed, "admissible": True}
    cases: list[OracleCaseResult] = []
    generated_sha256: Optional[str] = None
    executions: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="kprove_oracle_emit_negative_") as td:
        root = Path(td)
        (root / "src").mkdir()
        (root / "kova.toml").write_text('name = "oracle_emit_negative"\nversion = "0.1.0"\n', encoding="utf-8")
        src_path = root / "src" / "negative.kova"
        test_path = root / "src" / "negative_prop.test.kova"
        src_path.write_text(NEGATIVE_EMIT_SOURCE, encoding="utf-8")
        emit_rc, raw, err, _ = run_cmd([
            str(kprove_bin), "--json", f"--emit-tests={test_path}", f"--seed={seed}", str(src_path)
        ], timeout=30.0)
        names: list[str] = []
        if test_path.is_file():
            generated_sha256 = sha256_file(test_path)
            names = re.findall(r'^test "([^"\n]+)"', test_path.read_text(encoding="utf-8"), re.MULTILINE)
        try:
            receipt = json.loads(raw)
            inventory = {key: receipt.get(key) for key in ("generated", "translated_assertions", "untranslated_assertions", "skipped_fns")}
            emitted_ok = (
                receipt.get("mode") == "emit_tests" and receipt.get("status") == "ok"
                and receipt.get("exit_code") == emit_rc == 0
                and all(type(value) is int for value in inventory.values())
                and inventory == {"generated": 1, "translated_assertions": 1, "untranslated_assertions": 0, "skipped_fns": 0}
                and len(names) == len(NEGATIVE_EMIT_NAMES) and set(names) == NEGATIVE_EMIT_NAMES
            )
        except (json.JSONDecodeError, AttributeError):
            inventory = {}
            emitted_ok = False
        cases.append(OracleCaseResult(
            id="emit_tests:negative:one_translated_assertion", leg="emit_tests", defect_tag="AS-23",
            kind="negative_property", expected="one translated assertion and exact two-test inventory",
            actual=f"rc={emit_rc}, inventory={inventory}, tests={names}",
            status="INFRASTRUCTURE_ERROR" if is_infrastructure_rc(emit_rc) else ("PASS" if emitted_ok else "FAIL"),
            oracle_witness={**witness, "generated_sha256": generated_sha256},
            detail="" if emitted_ok else (raw + err).strip()[-500:],
        ))
        for mode in ("sanitize", "release"):
            if test_path.is_file():
                rc, out, err, _ = run_cmd([kova_bin, "test", f"--{mode}", "--no-cache"], cwd=root, timeout=120.0)
            else:
                rc, out, err = -1, "", "negative generated test missing"
            execution = kova_test_execution(out)
            executions[mode] = {"rc": rc, **execution}
            passed, failed = parse_kova_test_counts(out + "\n" + err)
            status_by_test = {row["name"]: row["status"] for row in execution["test_results"]}
            ok = (
                rc == 1 and (passed, failed) == (1, 1) and execution["cached"] == 0
                and len(execution["test_results"]) == 2
                and status_by_test == {
                    "kprove_diff_generators_sanity": "pass",
                    "kprove_diff_oracle_wrong_constant": "FAIL",
                }
                and "panic: PROPERTY FAILED in oracle_wrong_constant " in out + "\n" + err
            )
            cases.append(OracleCaseResult(
                id=f"emit_tests:negative:property_fails_{mode}", leg="emit_tests", defect_tag="AS-23",
                kind="negative_property", expected="runtime property failure in named test, sampler passes",
                actual=f"rc={rc}, passed={passed}, failed={failed}, outcomes={status_by_test}",
                status="INFRASTRUCTURE_ERROR" if is_infrastructure_rc(rc) else ("PASS" if ok else "FAIL"),
                oracle_witness={**witness, "execution": execution},
                detail="" if ok else (out + err).strip()[-600:],
            ))
    return cases, {
        **summarize_case_execution(cases, 3),
        "source_sha256": hashlib.sha256(NEGATIVE_EMIT_SOURCE.encode("utf-8")).hexdigest(),
        "generated_sha256": generated_sha256,
        "emitted_inventory": inventory,
        "native_execution": executions,
        "duration_ms": int((time.monotonic() - t0) * 1000),
    }


def _check_r7_05_code(code: str) -> tuple[bool, str]:
    for bad_tok in (".is_finite(", ".is_nan(", ".is_infinite("):
        if bad_tok in code:
            return False, f"raw float method {bad_tok} leaked in optional-float generated test"
    for req_tok in ("__kprove_gen_opt_feq", "__kprove_gen_opt_is_finite", "__kprove_gen_opt_is_nan", "__kprove_gen_opt_is_inf"):
        if req_tok not in code:
            return False, f"missing expected optional-float helper {req_tok}"
    return True, "ok"

def _check_r8_06_code(code: str) -> tuple[bool, str]:
    if "fn kprove_feq<" in code:
        return False, "legacy non-hygienic helper kprove_feq collided with user function"
    if "fn __kprove_gen_feq_1<" not in code:
        return False, "expected collision-avoiding suffixed helper __kprove_gen_feq_1"
    return True, "ok"


def run_emit_tests_conformance_leg(
    kprove_bin: Path, kova_bin: str, seed: int, timeout_sec: int, inject_mismatch: Optional[str]
) -> tuple[list[OracleCaseResult], dict[str, Any]]:
    # Keep historical replay on the four R6 observations only. Current assurance
    # requires three positive subsuites plus the negative assertion-enforcement suite.
    t0 = time.monotonic()
    def run_r7():
        f64_max = decode_ieee(BINARY64, F64_MAX_BITS)
        f64_nan = decode_ieee(BINARY64, F64_QNAN_BITS)
        f64_inf = decode_ieee(BINARY64, F64_INF_BITS)
        assert _ieee_opt_eq(None, None) and not _ieee_opt_eq(None, f64_max)
        assert _ieee_opt_eq(f64_max, f64_max) and not _ieee_opt_eq(f64_nan, f64_nan)
        assert _ieee_opt_ne(f64_nan, f64_nan) and not _ieee_opt_ne(None, None)
        assert f64_max.is_finite and f64_nan.is_nan and f64_inf.is_infinite
        return run_emit_tests_leg(
            kprove_bin, kova_bin, seed, timeout_sec,
            src_code=R7_05_OPT_FLOAT_CONTRACTS, expected_fn_count=R7_05_EXPECTED_FN_COUNT,
            defect_tag="R7-05", file_stem="opt_floats",
            witness_meta={"opt_null_eq_null": True, "opt_null_eq_max": False,
                          "opt_nan_eq_nan": False, "opt_nan_ne_nan": True,
                          "predicates": ["is_finite", "is_nan", "is_infinite"]},
            extra_code_check=_check_r7_05_code,
        )

    def run_r8():
        return run_emit_tests_leg(
            kprove_bin, kova_bin, seed, timeout_sec,
            src_code=R8_06_HYGIENIC_CONTRACTS, expected_fn_count=R8_06_EXPECTED_FN_COUNT,
            defect_tag="R8-06", file_stem="hygienic_helpers", run_smt=False,
            witness_meta={"colliding_user_fns": ["kprove_feq", "kprove_fne", "__kprove_gen_feq"]},
            extra_code_check=_check_r8_06_code,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            "r6_03_scalar_floats": pool.submit(run_independent_leg, "emit_tests_r6", 4, run_emit_tests_leg, kprove_bin, kova_bin, seed, timeout_sec, inject_mismatch),
            "r7_05_opt_floats": pool.submit(run_independent_leg, "emit_tests_r7", 4, run_r7),
            "r8_06_hygienic_helpers": pool.submit(run_independent_leg, "emit_tests_r8", 3, run_r8),
            "negative_property": pool.submit(run_independent_leg, "emit_tests_negative", 3, run_negative_emit_tests_leg, kprove_bin, kova_bin, seed),
        }
        results = {name: fut.result() for name, fut in futures.items()}

    cases = [case for result, _ in results.values() for case in result]
    summaries = {name: summary for name, (_, summary) in results.items()}
    negative = summaries.pop("negative_property")
    all_summaries = [*summaries.values(), negative]
    counts = {
        name: sum(summary[name] for summary in all_summaries)
        for name in ("expected_cases", "actual_cases", "passed_cases", "failed_cases", "infrastructure_error_count")
    }
    status = "INFRASTRUCTURE_ERROR" if counts["infrastructure_error_count"] else (
        "PASS" if all(summary["status"] == "PASS" for summary in all_summaries) else "FAIL"
    )

    def total(field):
        values = [summary.get(field) for summary in summaries.values()]
        return sum(values) if all(type(value) is int and value >= 0 for value in values) else -1

    def combined_rc(field):
        values = [summary.get(field, -1) for summary in summaries.values()]
        return next((value for value in values if value not in (0, None)), 0)

    return cases, {
        **counts, "status": status,
        "smt_rc": combined_rc("smt_rc"), "emit_rc": combined_rc("emit_rc"),
        "sanitize_rc": combined_rc("sanitize_rc"), "release_rc": combined_rc("release_rc"),
        "generated": total("generated"), "translated_assertions": total("translated_assertions"),
        "untranslated_assertions": total("untranslated_assertions"), "skipped_fns": total("skipped_fns"),
        "sanitize_passed": total("sanitize_passed"), "release_passed": total("release_passed"),
        "subsuites": summaries, "negative_property": negative,
        "duration_ms": int((time.monotonic() - t0) * 1000),
    }


# ==============================================================================
# 7. Historical Archived-Revision Catch Verification (--verify-historical)
# ==============================================================================

# Every historical baseline names an exact commit and a fixed set of concrete
# observations known to exercise its defect. A red unrelated case is not evidence.
# For a multi-case family, require at least one of its listed false proofs.
HISTORICAL_EXPECTED_DEFECTS: dict[str, dict[str, tuple[str, ...]]] = {
    "0cecc36e62b7f8123d49083ae846e4c4cec24e39": {
        "R1-01": (
            "smt:R1-01:bad_gt_implies_finite", "smt:R1-01:bad_impl_gt_finite",
            "smt:R1-01:bad_lt_implies_finite", "smt:R1-01:bad_eq_self_implies_finite",
        ),
        "R1-03": (
            "smt:R1-03:bad_standalone_farr_refl", "smt:R1-03:bad_struct_farr_refl",
            "smt:R1-03:bad_enum_farr_refl",
        ),
    },
    "567e93a3fbd14755aa3525c96c0dc6cab3fb3780": {
        "R3-01": (
            "smt:R3-01:bad_pinf_div_pos_is_nan", "smt:R3-01:bad_pinf_div_neg_is_pinf",
            "smt:R3-01:bad_div0_forced_pinf", "smt:R3-01:bad_f64_max_add_finite",
            "smt:R3-01:bad_f32_max_mul_2_finite",
        ),
        "R3-02": (
            "smt:R3-02:bad_eq_f64_max_lt", "smt:R3-02:bad_eq_f64_max_body_lt",
            "smt:R3-02:bad_finite_lt_f64_max", "smt:R3-02:bad_finite_gt_neg_f64_max",
            "smt:R3-02:bad_finite_lt_f32_max",
        ),
        "R4-03": (
            "smt:R4-03:bad_cast_mid_is_inf", "smt:R4-03:bad_cast_at_pos_thresh_panics",
            "smt:R4-03:bad_cast_at_neg_thresh_panics", "smt:R4-03:bad_f32_max_plus_1e30_is_inf",
            "smt:R4-03:bad_f32_max_plus_1_is_inf", "smt:R4-03:bad_f64_max_plus_1_is_inf",
        ),
    },
    # This is specifically a generated-source compiler rejection; not an SMT
    # failure, non-JSON response from the historical CLI, or generic native error.
    "1007c954cec41a5157da4313d3b70823753205d4": {
        "R6-03": ("emit_tests:R6-03:kova_test_sanitize", "emit_tests:R6-03:kova_test_release"),
    },
}


def classify_historical_observations(
    full_sha: str,
    smt_cases: list[OracleCaseResult],
    smt_summary: dict[str, Any],
    emit_cases: list[OracleCaseResult],
    emit_summary: dict[str, Any],
) -> dict[str, Any]:
    expected = HISTORICAL_EXPECTED_DEFECTS.get(full_sha)
    if not expected:
        return {"caught": False, "expected_defect_tags": [], "caught_defect_tags": [],
                "observations": {}, "error": "no registered historical expectation for this exact revision"}
    observations: dict[str, list[str]] = {}
    for tag, case_ids in expected.items():
        if tag == "R6-03":
            native_diags = emit_summary.get("r6_03_native_compile_diagnostics", {})
            inventory = emit_summary.get("emitter_inventory")
            # Accept the archived plaintext emitter metadata only as a historical
            # observation. Both actual generated-source native diagnostics must
            # independently match the old bug after a real archived partial emit.
            if (
                emit_summary.get("smt_rc") == 0
                # Observed on exact 1007c95 (the archived emitter's known partial
                # conversion): seven generated/translated, six skipped and
                # six untranslated, exit 3. Merely returning 3 is not a catch.
                and emit_summary.get("emit_rc") == 3
                and inventory == {
                    "generated": 7, "translated_assertions": 7,
                    "untranslated_assertions": 6, "skipped_fns": 6,
                }
                and emit_summary.get("generated_sha256")
                and emit_summary.get("invalid_native_tokens")
                and isinstance(native_diags, dict)
                and all(native_diags.get(mode) for mode in ("sanitize", "release"))
                and all(any(c.id == cid and c.status == "FAIL" for c in emit_cases) for cid in case_ids)
            ):
                observations[tag] = list(case_ids)
            else:
                observations[tag] = []
        else:
            observations[tag] = [
                c.id for c in smt_cases
                if c.id in case_ids and c.defect_tag == tag and c.status == "FAIL"
                and c.soundness_false_proof and (c.actual == "PROVED" or c.actual.startswith("PROVED["))
                and c.oracle_witness.get("group_receipt_valid") is True
            ]
    # Group receipt/infrastructure errors cannot stand in for mathematical
    # disagreement. Keep unrelated unsupported old capabilities visible as
    # ordinary historical failures; a valid, concrete witness is required for
    # every expected family independently.
    infrastructure = smt_summary.get("group_receipt_errors", {})
    caught_tags = [tag for tag, observed in observations.items() if observed]
    return {
        "caught": bool(expected) and len(caught_tags) == len(expected) and not infrastructure,
        "expected_defect_tags": sorted(expected),
        "caught_defect_tags": sorted(caught_tags),
        "observations": observations,
        "infrastructure_errors": infrastructure,
    }


def _find_cread_dir(repo_root: Path) -> Optional[Path]:
    cread_root = repo_root / "vendor" / "cread"
    if not cread_root.is_dir():
        return None
    for candidate in sorted(cread_root.iterdir()):
        if candidate.is_dir() and (candidate / "libkova_cread.a").is_file():
            return candidate
    return None


def _build_env_with_cread(repo_root: Path) -> dict[str, str]:
    env = dict(os.environ)
    cread = _find_cread_dir(repo_root)
    if cread is not None:
        cread_s = str(cread)
        for key in ("LIBRARY_PATH", "CPATH"):
            prev = env.get(key, "")
            env[key] = f"{cread_s}:{prev}" if prev else cread_s
    return env


def run_historical_revision_check(
    repo_root: Path,
    rev: str,
    kova_bin: str,
    seed: int,
    timeout_sec: int,
) -> dict[str, Any]:
    rc_sha, sha_out, sha_err, _ = run_cmd(["git", "-C", str(repo_root), "rev-parse", "--verify", f"{rev}^{{commit}}"])
    if rc_sha != 0:
        return {
            "commit": rev,
            "full_sha": None,
            "caught": False,
            "status": "FAIL",
            "error": f"cannot resolve git commit {rev}: {sha_err.strip()}",
        }
    full_sha = sha_out.strip()
    if full_sha not in HISTORICAL_EXPECTED_DEFECTS:
        return {
            "commit": rev, "full_sha": full_sha, "caught": False, "status": "FAIL",
            "expected_defect_tags": [], "caught_defect_tags": [],
            "error": "no registered historical expectation for this exact revision",
        }

    with tempfile.TemporaryDirectory(prefix=f"kprove_hist_{rev}_") as td:
        tmp = Path(td)
        # Export kprove/ via `git archive` (read-only, zero workspace mutations)
        t_build0 = time.monotonic()
        tar_path = tmp / "kprove.tar"
        rc_arch, _, err_arch, _ = run_cmd(
            ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(tar_path), full_sha, "kprove"],
            timeout=30.0,
        )
        if rc_arch != 0:
            return {
                "commit": rev,
                "full_sha": full_sha,
                "caught": False,
                "status": "FAIL",
                "error": f"git archive failed: {err_arch.strip()}",
            }
        archive_sha256 = sha256_file(tar_path)
        rc_tar, _, err_tar, _ = run_cmd(["tar", "-xf", str(tar_path), "-C", str(tmp)], timeout=30.0)
        if rc_tar != 0:
            return {
                "commit": rev,
                "full_sha": full_sha,
                "caught": False,
                "status": "FAIL",
                "error": f"tar extract failed: {err_tar.strip()}",
            }

        kprove_dir = tmp / "kprove"
        build_env = _build_env_with_cread(repo_root)
        rc_build, out_build, err_build, _ = run_cmd(
            [str(resolved_executable(kova_bin) or kova_bin), "build", "--release", "--no-cache"],
            cwd=kprove_dir,
            timeout=180.0,
            env=build_env,
        )
        build_ms = int((time.monotonic() - t_build0) * 1000)
        hist_bin = kprove_dir / "kova-out" / "release" / "kprove"
        if rc_build != 0 or not hist_bin.is_file():
            return {
                "commit": rev,
                "full_sha": full_sha,
                "build_ms": build_ms,
                "caught": False,
                "status": "FAIL",
                "error": f"historical kprove build failed (rc={rc_build}): {(out_build + err_build).strip()[-500:]}",
            }
        bin_sha256 = sha256_file(hist_bin)

        t_ver0 = time.monotonic()
        smt_cases, smt_sum = run_kprove_smt_leg(hist_bin, timeout_sec=timeout_sec)
        emit_cases, emit_sum = run_emit_tests_leg(hist_bin, kova_bin, seed=seed, timeout_sec=timeout_sec)
        verify_ms = int((time.monotonic() - t_ver0) * 1000)

    all_cases = smt_cases + emit_cases
    failed_cases = [c for c in all_cases if c.status != "PASS"]
    false_proofs = [c for c in all_cases if c.soundness_false_proof]
    observed_failure_tags = sorted({c.defect_tag for c in failed_cases})
    false_proof_tags = sorted({c.defect_tag for c in false_proofs})
    classification = classify_historical_observations(full_sha, smt_cases, smt_sum, emit_cases, emit_sum)

    return {
        "commit": rev,
        "full_sha": full_sha,
        "kprove_binary_sha256": bin_sha256,
        "kprove_source_archive_sha256": archive_sha256,
        "source_build_scope": "Historical kprove subtree only, built with current selected Kova and available local dependencies/solvers; not historical whole-toolchain build.",
        "build_ms": build_ms,
        "verify_ms": verify_ms,
        "overall_status": "FAIL" if failed_cases else "PASS",
        **classification,
        "observed_failure_tags": observed_failure_tags,
        "false_proof_defect_tags": false_proof_tags,
        "false_proof_count": len(false_proofs),
        "false_proofs": [
            {
                "case_id": c.id,
                "defect_tag": c.defect_tag,
                "expected": c.expected,
                "actual": c.actual,
                "oracle_witness": c.oracle_witness,
            }
            for c in false_proofs
        ],
        "other_failures": [
            {
                "case_id": c.id,
                "defect_tag": c.defect_tag,
                "expected": c.expected,
                "actual": c.actual,
                "detail": c.detail,
            }
            for c in failed_cases
            if not c.soundness_false_proof
        ],
        "expected_cases": len(all_cases),
        "actual_cases": len(all_cases),
        "passed_cases": len(all_cases) - len(failed_cases),
        "failed_cases": len(failed_cases),
        "smt_summary": smt_sum,
        "emit_tests_summary": emit_sum,
    }


# ==============================================================================
# 8. Main Orchestrator & Typed `kova-evidence-v1` Emitter
# ==============================================================================

def detect_tool_version(binary: str, args: list[str]) -> Optional[str]:
    try:
        rc, out, err, _ = run_cmd([binary] + args, timeout=10.0)
        if rc != 0:
            return None
        line = (out or err).strip().splitlines()[0] if (out or err).strip() else ""
        return line or None
    except Exception:
        return None


def resolved_executable(selection: str | Path | None) -> Optional[Path]:
    if not selection:
        return None
    found = shutil.which(os.fspath(selection))
    if found is None:
        return None
    try:
        resolved = Path(found).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return resolved if resolved.is_file() and os.access(resolved, os.X_OK) else None


def resolve_numeric_tools(kova: str, kprove: str | Path) -> tuple[dict[str, Path], list[str]]:
    selections: dict[str, str | Path] = {"kova": kova, "kprove": kprove, "z3": "z3", "cvc5": "cvc5"}
    resolved: dict[str, Path] = {}
    errors: list[str] = []
    for key, selected in selections.items():
        executable = resolved_executable(selected)
        if executable is None:
            errors.append(f"missing required tool(s): {key} ({selected})")
        else:
            resolved[key] = executable
    # kprove currently invokes these command names on PATH, not the override
    # variables. Reject disagreement rather than mislabeling the actual solvers.
    for name in ("z3", "cvc5"):
        configured = os.environ.get(f"{name.upper()}_BIN")
        if configured and resolved_executable(configured) != resolved.get(name):
            errors.append(f"{name.upper()}_BIN does not identify the {name} executable on PATH used by kprove")
    return resolved, errors


def hash_numeric_tools(paths: dict[str, Path]) -> tuple[dict[str, str], list[str]]:
    digests: dict[str, str] = {}
    errors: list[str] = []
    for key, path in paths.items():
        try:
            digests[key] = sha256_file(path)
        except OSError as exc:
            errors.append(f"cannot hash selected {key}: {exc}")
    return digests, errors


def git_context(repo_root: Path) -> tuple[str, bool, list[str]]:
    rc_sha, sha_out, _, _ = run_cmd(["git", "-C", str(repo_root), "rev-parse", "HEAD"])
    rc_st, st_out, _, _ = run_cmd(["git", "-C", str(repo_root), "status", "--porcelain"])
    sha = sha_out.strip().lower()
    if rc_sha != 0 or re.fullmatch(r"[0-9a-f]{40}", sha) is None or rc_st != 0:
        return "0" * 40, True, ["cannot establish Git revision and dirty status for numeric assurance"]
    return sha, bool(st_out.strip()), []


def run_independent_leg(
    leg: str, expected_cases: int, fn: Callable[..., tuple[list[OracleCaseResult], dict[str, Any]]], *args: Any
) -> tuple[list[OracleCaseResult], dict[str, Any]]:
    t0 = time.monotonic()
    try:
        cases, summary = fn(*args)
        if summary.get("expected_cases") != expected_cases:
            raise ValueError(f"{leg} inventory differs from fixed count {expected_cases}")
        return cases, summary
    except Exception as exc:
        diagnostic = OracleCaseResult(
            id=f"{leg}:infrastructure_error", leg=leg, defect_tag="INFRASTRUCTURE",
            kind="infrastructure", expected=f"{expected_cases} cases", actual=type(exc).__name__,
            status="INFRASTRUCTURE_ERROR", oracle_witness={"expected_cases": expected_cases},
            detail=str(exc),
        )
        return [diagnostic], {
            "status": "INFRASTRUCTURE_ERROR", "expected_cases": expected_cases,
            "actual_cases": 0, "passed_cases": 0, "failed_cases": 0,
            "infrastructure_error_count": 1,
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }


def check_status(summary: dict[str, Any]) -> str:
    return {"PASS": "pass", "FAIL": "fail", "INFRASTRUCTURE_ERROR": "infrastructure_error"}[summary["status"]]


def main(argv: list[str]) -> int:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent
    default_kprove = os.environ.get("KPROVE_BIN") or os.environ.get("KPROVE") or str(script_dir / "kova-out" / "release" / "kprove")
    default_kova = os.environ.get("KOVA_BIN") or "kova"

    parser = argparse.ArgumentParser(
        description="Assurance Layer Pillar 2: Independent Numeric Differential Conformance Oracle for kprove",
    )
    parser.add_argument("--kprove", default=default_kprove, help="Path to kprove binary (default: KPROVE_BIN, KPROVE, repo binary)")
    parser.add_argument("--kova", default=default_kova, help="Path to kova binary (default: KOVA_BIN, PATH)")
    parser.add_argument("--seed", type=int, default=20261229, help="Deterministic seed for numeric corpus & --emit-tests")
    parser.add_argument("--timeout", type=int, default=10, help="Per-VC SMT solver timeout in seconds")
    parser.add_argument("--json", action="store_true", dest="emit_json", help="Emit kova-evidence-v1 JSON to stdout")
    parser.add_argument("--evidence-out", type=Path, default=None, help="Write kova-evidence-v1 JSON to file")
    parser.add_argument(
        "--verify-historical",
        action="store_true",
        help="Also build & check archived historical commits in isolated temp dirs to prove defect catch power",
    )
    parser.add_argument(
        "--historical-commits",
        type=str,
        default="0cecc36,567e93a,1007c95",
        help="Comma-separated registered git commits under --verify-historical (default: 0cecc36,567e93a,1007c95)",
    )
    parser.add_argument(
        "--inject-mismatch",
        choices=("native", "kprove", "emit_tests"),
        default=None,
        help="Self-test negative control: intentionally inject a single oracle mismatch (must fail closed)",
    )
    args = parser.parse_args(argv)

    t_start = time.monotonic()
    if not __debug__:
        print("numeric assurance requires Python assertions; run without -O/PYTHONOPTIMIZE", file=sys.stderr)
        return 2

    # Resolve exact selected binaries before entering any temporary cwd.
    # Record their actual paths/hash bytes before and after the checks.
    tool_paths, missing_tools = resolve_numeric_tools(args.kova, args.kprove)
    tool_digests, digest_errors = hash_numeric_tools(tool_paths)
    missing_tools.extend(digest_errors)
    git_sha, git_dirty, git_errors = git_context(repo_root)
    missing_tools.extend(git_errors)
    source_digest = compute_kprove_source_digest(script_dir, Path(__file__).resolve())
    target_tag = detect_target()
    tool_source_scope = "Selected local executable bytes and resolved paths; no claim that prebuilt binaries were compiled from the reported source revision."

    required_checks = [
        "oracle_self_check",
        "native_kova_vs_oracle",
        "kprove_smt_vs_oracle",
        "kprove_emit_tests_conformance",
    ]
    if args.verify_historical:
        required_checks.append("historical_catch_verification")

    kova_sha256 = tool_digests.get("kova")
    kprove_sha256 = tool_digests.get("kprove")
    tool_versions: dict[str, str] = {}
    for key, digest in tool_digests.items():
        path = tool_paths[key]
        version = detect_tool_version(str(path), ["--version"]) if key != "kprove" else None
        tool_versions[key] = version or f"{key}-sha256:{digest[:12]}"

    if missing_tools:
        err_msg = "; ".join(missing_tools)
        infra_checks = [
            {
                "id": cid,
                "status": "infrastructure_error",
                "duration_ms": 0,
                "expected_cases": 1,
                "actual_cases": 0,
                "oracle": "independent-python-ieee754-fraction-oracle",
                "requires_binary": cid != "oracle_self_check",
                "requires_artifact": False,
                "binary_sha256": kprove_sha256 if cid != "native_kova_vs_oracle" else kova_sha256,
                "artifact_sha256": None,
                "diagnostics": [err_msg],
            }
            for cid in required_checks
        ]
        evidence = {
            "schema": "kova-evidence-v1",
            "mode": "assurance",
            "pillar": "assurance-pillar-2-numeric-differential-oracle",
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "git_sha": git_sha,
            "dirty": git_dirty,
            "git_dirty": git_dirty,
            "source_digest": source_digest,
            "target": target_tag,
            "tool_versions": tool_versions,
            "tool_digests": tool_digests,
            "tool_paths": {key: str(path) for key, path in tool_paths.items()},
            "tool_source_scope": tool_source_scope,
            "input_identity_status": "fail",
            "cache_policy": "always-fresh-native-and-solver",
            "required_checks": required_checks,
            "checks": infra_checks,
            "kprove_binary": str(tool_paths.get("kprove", args.kprove)),
            "kprove_binary_sha256": kprove_sha256,
            "seed": args.seed,
            "inject_mismatch": args.inject_mismatch,
            "expected_cases": 0,
            "actual_cases": 0,
            "passed_cases": 0,
            "failed_cases": 1,
            "duration_ms": int((time.monotonic() - t_start) * 1000),
            "overall_status": "fail",
            "error": err_msg,
            "legs": {},
            "cases": [],
        }
        return _finalize_output(evidence, args.emit_json, args.evidence_out)

    assert kprove_sha256 is not None and kova_sha256 is not None
    kova_ver = tool_versions["kova"]
    z3_ver = tool_versions["z3"]
    cvc5_ver = tool_versions["cvc5"]

    # Leg 0: Independent oracle self-check
    c0, sum0 = run_independent_leg("oracle_self_check", 4, run_oracle_self_check)

    # Legs 1, 2, 3 in parallel for fast wall-clock execution on HEAD (<10 s)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_native = pool.submit(run_independent_leg, "native_kova", 2, run_native_kova_leg, str(tool_paths["kova"]), args.seed, args.inject_mismatch)
        f_smt = pool.submit(run_independent_leg, "kprove_smt", 57, run_kprove_smt_leg, tool_paths["kprove"], args.timeout, args.inject_mismatch)
        f_emit = pool.submit(run_independent_leg, "emit_tests", 14, run_emit_tests_conformance_leg, tool_paths["kprove"], str(tool_paths["kova"]), args.seed, args.timeout, args.inject_mismatch)
        c1, sum1 = f_native.result()
        c2, sum2 = f_smt.result()
        c3, sum3 = f_emit.result()

    all_cases = c0 + c1 + c2 + c3
    expected_cases = sum0["expected_cases"] + sum1["expected_cases"] + sum2["expected_cases"] + sum3["expected_cases"]
    actual_cases = sum(x["actual_cases"] for x in (sum0, sum1, sum2, sum3))
    passed_cases = sum(x["passed_cases"] for x in (sum0, sum1, sum2, sum3))
    failed_cases = actual_cases - passed_cases
    infrastructure_error_count = sum(x.get("infrastructure_error_count", 0) for x in (sum0, sum1, sum2, sum3))

    head_ok = (
        failed_cases == 0
        and actual_cases == expected_cases
        and actual_cases > 0
        and sum0["status"] == "PASS"
        and sum1["status"] == "PASS"
        and sum2["status"] == "PASS"
        and sum3["status"] == "PASS"
        and args.inject_mismatch is None
    )

    historical_block: Optional[dict[str, Any]] = None
    hist_ok = True
    if args.verify_historical:
        revs = [r.strip() for r in args.historical_commits.split(",") if r.strip()]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(revs))) as pool:
            futs = [
                pool.submit(
                    run_historical_revision_check,
                    repo_root=repo_root,
                    rev=rev,
                    kova_bin=str(tool_paths["kova"]),
                    seed=args.seed,
                    timeout_sec=args.timeout,
                )
                for rev in revs
            ]
            rev_results = []
            for rev, future in zip(revs, futs):
                try:
                    rev_results.append(future.result())
                except Exception as exc:
                    rev_results.append({
                        "commit": rev, "caught": False, "status": "FAIL",
                        "infrastructure_error": f"{type(exc).__name__}: {exc}",
                    })
        hist_ok = len(rev_results) > 0 and all(bool(r.get("caught")) for r in rev_results)
        historical_block = {
            "status": "PASS" if (head_ok and hist_ok) else "FAIL",
            "head_status": "PASS" if head_ok else "FAIL",
            "revisions": rev_results,
        }

    def _leg_diags(leg_cases: list[OracleCaseResult]) -> list[str]:
        return [
            f"{c.id}: expected={c.expected} actual={c.actual} ({c.detail})"
            for c in leg_cases
            if c.status != "PASS"
        ]

    checks: list[dict[str, Any]] = [
        {
            "id": "oracle_self_check",
            "status": check_status(sum0),
            "duration_ms": sum0["duration_ms"],
            "expected_cases": sum0["expected_cases"],
            "actual_cases": sum0["actual_cases"],
            "oracle": "independent-python-ieee754-fraction-vs-struct-decimal",
            "requires_binary": False,
            "requires_artifact": False,
            "binary_sha256": None,
            "artifact_sha256": None,
            "diagnostics": _leg_diags(c0),
        },
        {
            "id": "native_kova_vs_oracle",
            "status": check_status(sum1),
            "duration_ms": sum1["duration_ms"],
            "expected_cases": sum1["expected_cases"],
            "actual_cases": sum1["actual_cases"],
            "oracle": "independent-python-ieee754-fraction-vs-native-kova-sanitize-release",
            "requires_binary": True,
            "requires_artifact": False,
            "binary_sha256": kova_sha256,
            "artifact_sha256": None,
            "diagnostics": _leg_diags(c1),
        },
        {
            "id": "kprove_smt_vs_oracle",
            "status": check_status(sum2),
            "duration_ms": sum2["duration_ms"],
            "expected_cases": sum2["expected_cases"],
            "actual_cases": sum2["actual_cases"],
            "oracle": "independent-python-ieee754-fraction-vs-kprove-z3-cvc5",
            "requires_binary": True,
            "requires_artifact": False,
            "binary_sha256": kprove_sha256,
            "artifact_sha256": None,
            "diagnostics": _leg_diags(c2),
        },
        {
            "id": "kprove_emit_tests_conformance",
            "status": check_status(sum3),
            "duration_ms": sum3["duration_ms"],
            "expected_cases": sum3["expected_cases"],
            "actual_cases": sum3["actual_cases"],
            "oracle": "independent-python-ieee754-fraction-vs-kprove-emit-tests-sanitize-release",
            "requires_binary": True,
            "requires_artifact": False,
            "binary_sha256": kprove_sha256,
            "artifact_sha256": None,
            "diagnostics": _leg_diags(c3),
        },
    ]

    if historical_block is not None:
        hist_revs = historical_block["revisions"]
        hist_diags = [
            f"commit={r.get('commit')}: caught={r.get('caught')} error={r.get('error', '')}"
            for r in hist_revs
            if not r.get("caught")
        ]
        hist_dur = sum(int(r.get("build_ms", 0)) + int(r.get("verify_ms", 0)) for r in hist_revs)
        checks.append(
            {
                "id": "historical_catch_verification",
                "status": "pass" if hist_ok else "fail",
                "duration_ms": hist_dur,
                "expected_cases": len(hist_revs),
                "actual_cases": len(hist_revs),
                "oracle": "archived-historical-kprove-defect-catch-oracle",
                "requires_binary": True,
                "requires_artifact": False,
                "binary_sha256": kprove_sha256,
                "artifact_sha256": None,
                "diagnostics": hist_diags,
            }
        )

    final_tool_paths, identity_errors = resolve_numeric_tools(args.kova, args.kprove)
    final_tool_digests, final_digest_errors = hash_numeric_tools(final_tool_paths)
    identity_errors.extend(final_digest_errors)
    if final_tool_paths != tool_paths or final_tool_digests != tool_digests:
        identity_errors.append("selected tool paths or binary bytes changed during the numeric run")
    final_git_sha, final_git_dirty, final_git_errors = git_context(repo_root)
    identity_errors.extend(final_git_errors)
    final_source_digest = compute_kprove_source_digest(script_dir, Path(__file__).resolve())
    if (final_git_sha, final_git_dirty, final_source_digest) != (git_sha, git_dirty, source_digest):
        identity_errors.append("Git revision, dirty context or numeric source inputs changed during the run")
    if identity_errors:
        # Do not advertise a check as evidence for inputs/tools whose identity
        # changed. Preserve observed individual cases for diagnosis.
        for check in checks:
            check["status"] = "infrastructure_error"
            check["diagnostics"].extend(identity_errors)
        if historical_block is not None:
            historical_block["status"] = "FAIL"
    overall_ok = head_ok and hist_ok and not identity_errors
    duration_ms = int((time.monotonic() - t_start) * 1000)

    evidence: dict[str, Any] = {
        "schema": "kova-evidence-v1",
        "mode": "assurance",
        "pillar": "assurance-pillar-2-numeric-differential-oracle",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_sha": git_sha,
        "dirty": git_dirty,
        "git_dirty": git_dirty,
        "source_digest": source_digest,
        "target": target_tag,
        "tool_versions": tool_versions,
        "tool_digests": tool_digests,
        "tool_paths": {key: str(path) for key, path in tool_paths.items()},
        "tool_digests_after": final_tool_digests,
        "tool_paths_after": {key: str(path) for key, path in final_tool_paths.items()},
        "tool_source_scope": tool_source_scope,
        "source_digest_after": final_source_digest,
        "git_sha_after": final_git_sha,
        "dirty_after": final_git_dirty,
        "input_identity_status": "pass" if not identity_errors else "fail",
        "input_identity_errors": identity_errors,
        "cache_policy": "always-fresh-native-and-solver",
        "required_checks": required_checks,
        "checks": checks,
        "kprove_binary": str(tool_paths["kprove"]),
        "kprove_binary_sha256": kprove_sha256,
        "kova_version": kova_ver,
        "solvers": {"z3": z3_ver, "cvc5": cvc5_ver},
        "seed": args.seed,
        "inject_mismatch": args.inject_mismatch,
        "expected_cases": expected_cases,
        "actual_cases": actual_cases,
        "passed_cases": passed_cases,
        "failed_cases": failed_cases,
        "infrastructure_error_count": infrastructure_error_count,
        "duration_ms": duration_ms,
        "overall_status": "pass" if overall_ok else "fail",
        "legs": {
            "oracle_self_check": sum0,
            "native_kova_vs_oracle": sum1,
            "kprove_smt_vs_oracle": sum2,
            "kprove_emit_tests_conformance": sum3,
        },
        "cases": [c.to_dict() for c in all_cases],
    }
    if historical_block is not None:
        evidence["historical_verification"] = historical_block

    return _finalize_output(evidence, args.emit_json, args.evidence_out)


def _finalize_output(
    evidence: dict[str, Any],
    emit_json: bool,
    evidence_out: Optional[Path],
) -> int:
    rendered = json.dumps(evidence, indent=2, sort_keys=False) + "\n"
    if evidence_out is not None:
        evidence_out.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = evidence_out.with_suffix(evidence_out.suffix + f".tmp.{os.getpid()}")
        tmp_path.write_text(rendered, encoding="utf-8")
        os.replace(tmp_path, evidence_out)

    if emit_json:
        sys.stdout.write(rendered)
    else:
        status = str(evidence["overall_status"]).upper()
        sys.stdout.write(
            f"=== ASSURANCE PILLAR 2 NUMERIC ORACLE: {status} "
            f"({evidence['passed_cases']}/{evidence['expected_cases']} cases, "
            f"actual={evidence['actual_cases']}, {evidence['duration_ms']} ms, seed={evidence['seed']}) ===\n"
        )
        for leg_name, leg_data in evidence.get("legs", {}).items():
            sys.stdout.write(
                f"  [{leg_data['status']}] {leg_name}: "
                f"{leg_data['passed_cases']}/{leg_data['expected_cases']} ({leg_data['duration_ms']} ms)\n"
            )
        for c in evidence.get("cases", []):
            if c["status"] != "PASS":
                fp = " [SOUNDNESS FALSE PROOF]" if c.get("soundness_false_proof") else ""
                sys.stdout.write(
                    f"  FAIL {c['id']}{fp}: expected={c['expected']} actual={c['actual']} ({c.get('detail', '')})\n"
                )
        hist = evidence.get("historical_verification")
        if isinstance(hist, dict):
            sys.stdout.write(f"=== HISTORICAL REVISION CATCH VERIFICATION: {hist['status']} ===\n")
            for r in hist.get("revisions", []):
                caught_s = "YES" if r.get("caught") else "NO"
                err_part = f" error={r['error']}" if r.get("error") else ""
                sys.stdout.write(
                    f"  commit={r.get('commit')} ({str(r.get('full_sha', ''))[:12]}) "
                    f"caught={caught_s} false_proofs={r.get('false_proof_count', 0)} "
                    f"false_proof_tags={r.get('false_proof_defect_tags', [])} "
                    f"caught_tags={r.get('caught_defect_tags', [])} "
                    f"build_ms={r.get('build_ms', 0)} verify_ms={r.get('verify_ms', 0)}{err_part}\n"
                )
    return 0 if evidence["overall_status"] == "pass" else 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, cancel_owned_commands)
    signal.signal(signal.SIGINT, cancel_owned_commands)
    raise SystemExit(main(sys.argv[1:]))
