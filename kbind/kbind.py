#!/usr/bin/env python3
"""kbind: C++ -> C ABI -> Kova bridge generator using clang++ AST JSON.

Zero third-party Python dependencies (uses stdlib + clang++ -Xclang -ast-dump=json).
Generates:
  - <prefix>_bridge.h    (pure C header for Kova's `c.h`)
  - <prefix>_bridge.cpp  (`extern "C"` wrappers catching C++ exceptions)
  - src/<name>.kova      (safe Kova wrapper with `std::Cleanup`, `#c(...)`, `//@ effects c`)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


# --- Type mapping ---

PRIMITIVE_MAP: dict[str, tuple[str, str]] = {
    # cpp_norm -> (c_type, kova_type)
    "void": ("void", "void"),
    "bool": ("bool", "bool"),
    "int8_t": ("int8_t", "i8"),
    "signed char": ("int8_t", "i8"),
    "uint8_t": ("uint8_t", "u8"),
    "unsigned char": ("uint8_t", "u8"),
    "int16_t": ("int16_t", "i16"),
    "short": ("int16_t", "i16"),
    "uint16_t": ("uint16_t", "u16"),
    "unsigned short": ("uint16_t", "u16"),
    "int32_t": ("int32_t", "i32"),
    "int": ("int32_t", "i32"),
    "uint32_t": ("uint32_t", "u32"),
    "unsigned int": ("uint32_t", "u32"),
    "int64_t": ("int64_t", "i64"),
    "long": ("int64_t", "i64"),
    "long long": ("int64_t", "i64"),
    "uint64_t": ("uint64_t", "u64"),
    "unsigned long": ("uint64_t", "u64"),
    "unsigned long long": ("uint64_t", "u64"),
    "size_t": ("size_t", "usize"),
    "ssize_t": ("intptr_t", "isize"),
    "ptrdiff_t": ("intptr_t", "isize"),
    "float": ("float", "f32"),
    "double": ("double", "f64"),
}

KOVA_KEYWORDS: set[str] = {
    "as",
    "break",
    "comptime",
    "const",
    "continue",
    "defer",
    "else",
    "enum",
    "errdefer",
    "false",
    "fn",
    "for",
    "if",
    "implements",
    "import",
    "in",
    "let",
    "match",
    "mut",
    "null",
    "own",
    "pub",
    "return",
    "struct",
    "test",
    "true",
    "try",
    "type",
    "var",
    "while",
}

KBIND_KOVA_HEADER_PREFIX = "//! Auto-generated Kova bindings for `"
KBIND_KOVA_HEADER_SUFFIX = "` via `kbind`."

INCLUDE_DIRECTIVE_RE = re.compile(r'^\s*#\s*(?:include|import)\s*([<"])([^>"]+)[>"]')
FRAMEWORK_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
OBJC_CATEGORY_IMPL_RE = re.compile(r"@implementation\s+[A-Za-z_][A-Za-z0-9_]*\s*\(")
OBJC_LOAD_METHOD_RE = re.compile(r"\+\s*\(\s*void\s*\)\s*load\b")
OBJC_METADATA_SECTIONS = frozenset(
    {
        "__objc_catlist",
        "__objc_catlist2",
        "__objc_nlcatlist",
        "__objc_nlclslist",
        "__objc_classlist",
    }
)
OBJC_METADATA_SEGMENTS = frozenset({"__DATA", "__DATA_CONST", "__OBJC"})
SYSTEM_INCLUDE_PREFIXES = (
    "/Applications/",
    "/Library/Developer/",
    "/usr/include/",
    "/usr/local/include/c++",
    "/System/Library/",
)


@dataclass
class TypeRef:
    kind: str  # "void", "prim", "string", "bytes", "enum"
    cpp_raw: str
    cpp_base: str = ""
    cpp_sig_type: str = ""
    c_type: str = ""
    kova_type: str = ""
    enum_cpp: str = ""
    enum_kova: str = ""
    enum_tag_c: str = ""
    enum_tag_kova: str = ""
    enum_is_signed: bool = True
    enum_idx: int = -1
    is_ref: bool = False
    is_const: bool = False
    is_const_ref: bool = False
    is_mut_ref: bool = False
    is_string_view: bool = False


@dataclass
class ParamInfo:
    name: str
    cpp_name: str
    ty: TypeRef


@dataclass
class EnumAlias:
    cpp_name: str
    kova_const_name: str
    canonical_variant: str
    value: int


@dataclass
class EnumInfo:
    name: str  # Kova enum type name (PascalCase, unique)
    cpp_short: str
    cpp_qual: str
    c_tag_type: str = "int32_t"
    kova_tag_type: str = "i32"
    is_signed: bool = True
    is_bool: bool = False
    enum_idx: int = 0
    variants: list[tuple[str, int]] = field(default_factory=list)  # canonical (kova_variant_name, raw_value)
    aliases: list[EnumAlias] = field(default_factory=list)


@dataclass
class MethodInfo:
    cpp_name: str
    kova_name: str
    is_ctor: bool
    is_const: bool
    is_static: bool
    ref_qual: str  # "", "&"
    ret: TypeRef
    params: list[ParamInfo] = field(default_factory=list)
    cpp_signature: str = ""


@dataclass
class ClassInfo:
    name: str  # Kova struct type name (PascalCase, unique)
    cpp_short: str
    cpp_qual: str
    c_handle_suffix: str  # unique C struct handle suffix after <prefix>_
    c_stem: str  # unique C symbol snake stem after <prefix>_
    ctors: list[MethodInfo] = field(default_factory=list)
    methods: list[MethodInfo] = field(default_factory=list)


@dataclass
class FreeFnInfo:
    cpp_name: str
    kova_name: str
    cpp_qual: str
    ret: TypeRef
    params: list[ParamInfo] = field(default_factory=list)
    cpp_signature: str = ""


@dataclass
class MappedRecord:
    kind: str
    cpp_signature: str
    kova_name: str
    c_symbol: str = ""


@dataclass
class SkippedRecord:
    kind: str
    cpp_signature: str
    reason: str


@dataclass
class ParsedApi:
    header_rel: str
    enums: list[EnumInfo] = field(default_factory=list)
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FreeFnInfo] = field(default_factory=list)
    skipped: list[SkippedRecord] = field(default_factory=list)


class HygienicScope:
    """Allocates unique identifiers avoiding all pre-existing visible names."""

    def __init__(self, reserved: Optional[set[str]] = None) -> None:
        self.used: set[str] = set(reserved or ())

    def alloc(self, preferred: str) -> str:
        cand = preferred
        n = 2
        while cand in self.used:
            cand = f"{preferred}_{n}"
            n += 1
        self.used.add(cand)
        return cand


def to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()
    s2 = re.sub(r"[^a-z0-9_]", "_", s2)
    s2 = re.sub(r"_+", "_", s2).strip("_")
    return s2 or "arg"


def _split_ident_words(token: str) -> list[str]:
    words: list[str] = []
    for chunk in re.split(r"[^A-Za-z0-9]+", token):
        if not chunk:
            continue
        # Split camelCase / PascalCase / ACRONYMWord boundaries
        parts = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z0-9]+|[A-Z]+", chunk)
        for p in parts:
            if p:
                words.append(p)
    return words


def to_kova_pascal(parts: list[str]) -> str:
    """Builds a Kova-compliant PascalCase type/variant identifier (no `_`, no adjacent capitals)."""
    words: list[str] = []
    for part in parts:
        words.extend(_split_ident_words(part))
    if not words:
        return "Item"

    acc = ""
    for w in words:
        if w[0].isdigit():
            if not acc:
                acc = f"N{w}"
            else:
                acc += w
            continue
        cap = w[0].upper() + w[1:].lower()
        if acc and acc[-1].isupper() and cap[0].isupper():
            cap = cap[0].lower() + cap[1:]
        acc += cap

    if not acc or not acc[0].isalpha():
        acc = "T" + acc
    if not acc[0].isupper():
        acc = acc[0].upper() + acc[1:]
    return acc


def to_screaming_snake(name: str) -> str:
    s = to_snake(name).upper()
    if not s or not s[0].isalpha():
        s = f"C_{s}" if s else "CONST_VAL"
    return s


def alloc_unique_pascal(base: str, used: set[str]) -> str:
    if base not in used:
        used.add(base)
        return base
    n = 2
    while f"{base}{n}" in used:
        n += 1
    cand = f"{base}{n}"
    used.add(cand)
    return cand


def alloc_unique_name(base: str, used: set[str]) -> str:
    if base not in used:
        used.add(base)
        return base
    n = 2
    while f"{base}_{n}" in used:
        n += 1
    cand = f"{base}_{n}"
    used.add(cand)
    return cand


def sanitize_kova_param(raw_name: str, idx: int, used: set[str], extra_reserved: set[str]) -> str:
    base = to_snake(raw_name) if raw_name else f"arg_{idx}"
    if not base or not base[0].isalpha():
        base = f"arg_{base}" if base else f"arg_{idx}"
    if base in KOVA_KEYWORDS or base in extra_reserved:
        base = f"p_{base}"
    return alloc_unique_name(base, used)


def alloc_kova_callable_name(
    raw_name: str,
    used: set[str],
    reserved: set[str],
    disambig_prefix: str = "cpp_",
) -> str:
    """Allocates a deterministic Kova method/function name avoiding synthetic and keyword collisions."""
    base = to_snake(raw_name)
    if not base or not base[0].isalpha():
        base = f"{disambig_prefix}{base}" if base else f"{disambig_prefix}fn"
    elif base in KOVA_KEYWORDS or base in reserved:
        base = f"{disambig_prefix}{base}"
    return alloc_unique_name(base, used)


def clean_qual_type(qt: str) -> str:
    s = qt.strip()
    s = re.sub(r"\s+", " ", s)
    s = s.replace(" &&", "&&").replace(" &", "&").replace(" *", "*")
    return s


def strip_const_qual(s: str) -> tuple[str, bool]:
    """Strips top-level leading/trailing `const` and reports whether `const` was present."""
    t = s.strip()
    is_const = False
    while True:
        if t.startswith("const "):
            is_const = True
            t = t[6:].strip()
        elif t.endswith(" const"):
            is_const = True
            t = t[:-6].strip()
        else:
            break
    return t, is_const


def _strip_balanced_spec(text: str, keyword: str) -> str:
    """Removes `keyword(...)` (with balanced parens) occurrences from a qualifier tail."""
    out = text
    while True:
        m = re.search(rf"\b{keyword}\s*\(", out)
        if not m:
            break
        start = m.start()
        depth = 0
        pos = m.end() - 1
        end = len(out)
        while pos < len(out):
            ch = out[pos]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
            pos += 1
        out = (out[:start] + " " + out[end:]).strip()
    return out


def split_fn_qual_type(fn_qual_type: str) -> tuple[str, str]:
    """Splits a Clang function qualType into (return_type_str, trailing_qualifiers_str)."""
    open_idx = fn_qual_type.find("(")
    if open_idx < 0:
        return fn_qual_type.strip(), ""
    depth = 0
    close_idx = -1
    for i in range(open_idx, len(fn_qual_type)):
        ch = fn_qual_type[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                close_idx = i
                break
    ret_str = fn_qual_type[:open_idx].strip()
    tail = fn_qual_type[close_idx + 1 :].strip() if close_idx >= 0 else ""
    return ret_str, tail


def parse_method_qualifiers(fn_qual_type: str) -> tuple[bool, bool, str]:
    """Parses cv-qualifiers and ref-qualifiers separately from exception specifications.

    Returns (is_const, is_volatile, ref_qual) where ref_qual is '', '&', or '&&'.
    """
    _, tail = split_fn_qual_type(fn_qual_type)
    rem = _strip_balanced_spec(tail, "noexcept")
    rem = _strip_balanced_spec(rem, "throw")
    rem = re.sub(r"\bnoexcept\b", " ", rem)
    is_const = bool(re.search(r"\bconst\b", rem))
    is_volatile = bool(re.search(r"\bvolatile\b", rem))
    if "&&" in rem:
        ref_qual = "&&"
    elif "&" in rem:
        ref_qual = "&"
    else:
        ref_qual = ""
    return is_const, is_volatile, ref_qual


def extract_return_type_str(fn_qual_type: str) -> str:
    ret_str, _ = split_fn_qual_type(fn_qual_type)
    return ret_str


def extract_fn_params_str(fn_qual_type: str) -> str:
    """Extracts the parameter list substring inside the outer `(...)` of a Clang function qualType."""
    open_idx = fn_qual_type.find("(")
    if open_idx < 0:
        return ""
    depth = 0
    for i in range(open_idx, len(fn_qual_type)):
        ch = fn_qual_type[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return fn_qual_type[open_idx + 1 : i].strip()
    return ""


def _params_str_has_variadic_ellipsis(params_str: str) -> bool:
    """Checks whether a function parameter list has a top-level variadic `...`."""
    if not params_str:
        return False
    top: list[str] = []
    p_depth = 0
    a_depth = 0
    for ch in params_str:
        if ch == "(":
            p_depth += 1
        elif ch == ")":
            if p_depth > 0:
                p_depth -= 1
        elif ch == "<":
            a_depth += 1
        elif ch == ">":
            if a_depth > 0:
                a_depth -= 1
        elif p_depth == 0 and a_depth == 0:
            top.append(ch)
    top_s = "".join(top).strip()
    return top_s == "..." or top_s.endswith("...")


def is_variadic_decl(node: dict[str, Any]) -> bool:
    """Detects variadic C/C++ declarations from Clang AST metadata and function type (R5-003)."""
    if node.get("variadic") is True:
        return True
    type_obj = node.get("type", {})
    if isinstance(type_obj, dict):
        for key in ("qualType", "desugaredQualType"):
            qt = type_obj.get(key)
            if isinstance(qt, str) and _params_str_has_variadic_ellipsis(extract_fn_params_str(qt)):
                return True
    return False


def is_deleted_decl(node: dict[str, Any]) -> bool:
    """Detects explicitly or implicitly deleted C++ declarations from Clang AST JSON (R5-011)."""
    return bool(
        node.get("deleted")
        or node.get("explicitlyDeleted")
        or node.get("explicitlyDefaulted") == "deleted"
    )


def format_cpp_sig(qual_name: str, fqt: str, is_ctor: bool = False) -> str:
    q = clean_qual_type(fqt)
    idx = q.find("(")
    if idx < 0:
        return f"{qual_name}()" if is_ctor else f"{q} {qual_name}"
    ret_part = q[:idx].strip()
    args_part = q[idx:].strip()
    if is_ctor:
        return f"{qual_name}{args_part}"
    return f"{ret_part} {qual_name}{args_part}"


def format_kova_int(val: int, kova_ty: str) -> str:
    if kova_ty == "i8" and val == -128:
        return "-127 - 1"
    if kova_ty == "i16" and val == -32768:
        return "-32767 - 1"
    if kova_ty == "i32" and val == -2147483648:
        return "-2147483647 - 1"
    if kova_ty == "i64" and val == -9223372036854775808:
        return "-9223372036854775807 - 1"
    return str(val)


def format_cpp_int(val: int, c_ty: str) -> str:
    if c_ty == "int64_t":
        if val == -9223372036854775808:
            return "(-9223372036854775807LL - 1)"
        return f"{val}LL"
    if c_ty == "uint64_t":
        return f"{val}ULL"
    if c_ty == "uint32_t":
        return f"{val}U"
    if c_ty == "int32_t" and val == -2147483648:
        return "(-2147483647 - 1)"
    return str(val)


def map_enum_underlying(
    is_bool: bool,
    is_signed: bool,
    byte_size: int,
) -> Optional[tuple[str, str, int, int]]:
    """Maps C++ enum underlying traits -> (c_type, kova_type, min_val, max_val) or None."""
    if is_bool:
        return ("uint8_t", "u8", 0, 1)
    if byte_size == 1:
        return ("int8_t", "i8", -128, 127) if is_signed else ("uint8_t", "u8", 0, 255)
    if byte_size == 2:
        return ("int16_t", "i16", -32768, 32767) if is_signed else ("uint16_t", "u16", 0, 65535)
    if byte_size == 4:
        return (
            ("int32_t", "i32", -2147483648, 2147483647)
            if is_signed
            else ("uint32_t", "u32", 0, 4294967295)
        )
    if byte_size == 8:
        return (
            ("int64_t", "i64", -9223372036854775808, 9223372036854775807)
            if is_signed
            else ("uint64_t", "u64", 0, 18446744073709551615)
        )
    return None


def _build_cpp_sig_type(
    base_cpp: str,
    *,
    is_ref: bool,
    is_const: bool,
    is_return: bool,
) -> str:
    if is_ref:
        return f"const {base_cpp} &" if is_const else f"{base_cpp} &"
    if is_return and is_const:
        return f"const {base_cpp}"
    return base_cpp


def lookup_enum_in_scope(
    base: str,
    enclosing_ns: list[str],
    enums_by_qual: dict[str, EnumInfo],
    enums_by_short: dict[str, Optional[EnumInfo]],
) -> Optional[EnumInfo]:
    clean = base[2:] if base.startswith("::") else base
    if clean in enums_by_qual:
        return enums_by_qual[clean]
    for depth in range(len(enclosing_ns), -1, -1):
        cand = "::".join(enclosing_ns[:depth] + [clean])
        if cand in enums_by_qual:
            return enums_by_qual[cand]
    short = clean.split("::")[-1]
    return enums_by_short.get(short)


def classify_cpp_type(
    qual_type: str,
    enums_by_qual: dict[str, EnumInfo],
    enums_by_short: dict[str, Optional[EnumInfo]],
    *,
    desugared_qual_type: Optional[str] = None,
    enclosing_ns: Optional[list[str]] = None,
    is_return: bool = False,
    is_ctor_param: bool = False,
    allow_borrowed_ctor_args: bool = False,
) -> tuple[Optional[TypeRef], Optional[str]]:
    q = clean_qual_type(qual_type)
    dq = clean_qual_type(desugared_qual_type) if desugared_qual_type else ""
    ns = enclosing_ns or []
    if not q:
        return None, "empty C++ type"

    # Reject rvalue references explicitly
    if q.endswith("&&") or dq.endswith("&&"):
        return None, f"unsupported rvalue reference `{q}`"

    # Reject raw pointers explicitly
    if "*" in q or "*" in dq:
        return None, f"unsupported pointer type `{q}`"

    is_ref = q.endswith("&")
    inner = q[:-1].strip() if is_ref else q
    base, is_const = strip_const_qual(inner)
    is_mut_ref = is_ref and not is_const
    is_const_ref = is_ref and is_const

    d_is_ref = dq.endswith("&") if dq else False
    d_inner = dq[:-1].strip() if d_is_ref else dq
    d_base, _ = strip_const_qual(d_inner) if d_inner else ("", False)

    if is_return and is_mut_ref:
        return None, f"unsupported non-const reference return type `{q}`"

    if is_ctor_param and not allow_borrowed_ctor_args:
        if base in ("std::string_view", "std::basic_string_view<char>") or d_base in (
            "std::string_view",
            "std::basic_string_view<char>",
        ):
            return (
                None,
                f"constructor parameter takes non-owning view `{q}` which may be retained past the FFI call "
                "(accept `std::string` by value or opt in with `--allow-borrowed-ctor-args`)",
            )
        if is_ref:
            return (
                None,
                f"constructor parameter takes borrowed reference `{q}` which may be retained past the FFI call "
                "(accept by value or opt in with `--allow-borrowed-ctor-args`)",
            )

    def _is_std_string_view(name: str) -> bool:
        return name in (
            "std::string_view",
            "std::basic_string_view<char>",
            "std::__1::basic_string_view<char>",
        )

    def _is_std_string(name: str) -> bool:
        return name in (
            "std::string",
            "std::basic_string<char>",
            "std::__1::basic_string<char>",
        )

    def _is_std_bytes(name: str) -> bool:
        return name in (
            "std::vector<uint8_t>",
            "std::vector<unsigned char>",
            "std::__1::vector<unsigned char>",
            "std::__1::vector<uint8_t>",
        )

    if _is_std_string_view(base) or _is_std_string_view(d_base):
        if is_mut_ref:
            return None, f"unsupported non-const reference parameter `{q}`"
        cpp_sig = _build_cpp_sig_type(
            "std::string_view",
            is_ref=is_ref,
            is_const=is_const,
            is_return=is_return,
        )
        return (
            TypeRef(
                kind="string",
                cpp_raw=q,
                cpp_base="std::string_view",
                cpp_sig_type=cpp_sig,
                c_type="const uint8_t *",
                kova_type="String",
                is_ref=is_ref,
                is_const=is_const,
                is_const_ref=is_const_ref,
                is_mut_ref=False,
                is_string_view=True,
            ),
            None,
        )

    if _is_std_string(base) or _is_std_string(d_base):
        if is_mut_ref:
            return None, f"unsupported non-const reference parameter `{q}`"
        cpp_sig = _build_cpp_sig_type(
            "std::string",
            is_ref=is_ref,
            is_const=is_const,
            is_return=is_return,
        )
        return (
            TypeRef(
                kind="string",
                cpp_raw=q,
                cpp_base="std::string",
                cpp_sig_type=cpp_sig,
                c_type="const uint8_t *",
                kova_type="String",
                is_ref=is_ref,
                is_const=is_const,
                is_const_ref=is_const_ref,
                is_mut_ref=False,
                is_string_view=False,
            ),
            None,
        )

    if _is_std_bytes(base) or _is_std_bytes(d_base):
        if is_mut_ref:
            return None, f"unsupported non-const reference parameter `{q}`"
        cpp_sig = _build_cpp_sig_type(
            "std::vector<uint8_t>",
            is_ref=is_ref,
            is_const=is_const,
            is_return=is_return,
        )
        return (
            TypeRef(
                kind="bytes",
                cpp_raw=q,
                cpp_base="std::vector<uint8_t>",
                cpp_sig_type=cpp_sig,
                c_type="const uint8_t *",
                kova_type="[]u8",
                is_ref=is_ref,
                is_const=is_const,
                is_const_ref=is_const_ref,
                is_mut_ref=False,
            ),
            None,
        )

    prim_key = base if base in PRIMITIVE_MAP else (d_base if d_base in PRIMITIVE_MAP else None)
    if prim_key is not None:
        ct, kt = PRIMITIVE_MAP[prim_key]
        # Prefer desugared built-in type when available so namespace-local typedefs work globally
        # AND exact C++ types (e.g. `long` vs `long long`) match function pointer casts exactly.
        cpp_canon = d_base if d_base in PRIMITIVE_MAP else prim_key
        if kt == "void":
            if is_ref:
                return None, f"unsupported void reference `{q}`"
            return (
                TypeRef(
                    kind="void",
                    cpp_raw=q,
                    cpp_base="void",
                    cpp_sig_type="void",
                    c_type=ct,
                    kova_type=kt,
                ),
                None,
            )
        cpp_sig = _build_cpp_sig_type(
            cpp_canon,
            is_ref=is_ref,
            is_const=is_const,
            is_return=is_return,
        )
        return (
            TypeRef(
                kind="prim",
                cpp_raw=q,
                cpp_base=cpp_canon,
                cpp_sig_type=cpp_sig,
                c_type=ct,
                kova_type=kt,
                is_ref=is_ref,
                is_const=is_const,
                is_const_ref=is_const_ref,
                is_mut_ref=is_mut_ref,
            ),
            None,
        )

    # Check declared enums (respecting namespace scope)
    en = lookup_enum_in_scope(base, ns, enums_by_qual, enums_by_short)
    if en is None and d_base:
        en = lookup_enum_in_scope(d_base, ns, enums_by_qual, enums_by_short)
    if en is not None:
        cpp_sig = _build_cpp_sig_type(
            en.cpp_qual,
            is_ref=is_ref,
            is_const=is_const,
            is_return=is_return,
        )
        return (
            TypeRef(
                kind="enum",
                cpp_raw=q,
                cpp_base=en.cpp_qual,
                cpp_sig_type=cpp_sig,
                c_type=en.c_tag_type,
                kova_type=en.name,
                enum_cpp=en.cpp_qual,
                enum_kova=en.name,
                enum_tag_c=en.c_tag_type,
                enum_tag_kova=en.kova_tag_type,
                enum_is_signed=en.is_signed,
                enum_idx=en.enum_idx,
                is_ref=is_ref,
                is_const=is_const,
                is_const_ref=is_const_ref,
                is_mut_ref=is_mut_ref,
            ),
            None,
        )

    if is_mut_ref:
        return None, f"unsupported non-const reference `{q}`"
    return None, f"unsupported type `{q}`"


def resolve_node_file(node: dict[str, Any], cur_file: Optional[str]) -> Optional[str]:
    loc = node.get("loc")
    if isinstance(loc, dict):
        if "file" in loc:
            return loc["file"]
        exp = loc.get("expansionLoc")
        if isinstance(exp, dict) and "file" in exp:
            return exp["file"]
    return cur_file


def _parse_probe_value(desugared: str) -> Any:
    m = re.search(r"K(Bool|I64|U64)<(-?\d+|true|false)[uUlL]*>", desugared)
    if not m:
        return None
    kind, raw = m.group(1), m.group(2)
    if kind == "Bool":
        return raw == "true"
    return int(raw)


def _extract_probe_alias_vals(ast: Any, *, filtered: bool) -> Optional[dict[str, Any]]:
    """Extracts `__kbind_probe` type-alias probe values from Clang AST JSON.

    When `filtered` is True, requires a single unambiguous `__kbind_probe` NamespaceDecl
    (either as the direct JSON root or as the sole matching child of TranslationUnitDecl)
    and returns None on any unexpected AST shape so caller falls back to full dump.
    """
    if not isinstance(ast, dict):
        return None

    probe_nodes: list[dict[str, Any]] = []
    kind = ast.get("kind")
    if kind == "NamespaceDecl" and ast.get("name") == "__kbind_probe":
        probe_nodes.append(ast)
    elif kind == "TranslationUnitDecl":
        inner = ast.get("inner")
        if not isinstance(inner, list):
            return None
        for node in inner:
            if (
                isinstance(node, dict)
                and node.get("kind") == "NamespaceDecl"
                and node.get("name") == "__kbind_probe"
            ):
                probe_nodes.append(node)
    else:
        return None

    if filtered and len(probe_nodes) != 1:
        return None

    alias_vals: dict[str, Any] = {}
    for pnode in probe_nodes:
        inner = pnode.get("inner")
        if not isinstance(inner, list):
            if filtered:
                return None
            continue
        for child in inner:
            if isinstance(child, dict) and child.get("kind") == "TypeAliasDecl":
                aname = child.get("name", "")
                if not aname:
                    continue
                if filtered and aname in alias_vals:
                    return None
                ty = child.get("type", {})
                if not isinstance(ty, dict):
                    if filtered:
                        return None
                    continue
                desug = ty.get("desugaredQualType") or ty.get("qualType") or ""
                alias_vals[aname] = _parse_probe_value(desug)
    return alias_vals


def _probe_aliases_complete(
    alias_vals: dict[str, Any],
    raw_enums: list[tuple[str, list[str]]],
    raw_classes: list[str],
) -> bool:
    """Checks that every expected probe alias is present and parsed to its expected type."""
    for ei, (_, vnames) in enumerate(raw_enums):
        if not isinstance(alias_vals.get(f"e{ei}_bool"), bool):
            return False
        if not isinstance(alias_vals.get(f"e{ei}_signed"), bool):
            return False
        sz = alias_vals.get(f"e{ei}_size")
        if not isinstance(sz, int) or isinstance(sz, bool):
            return False
        for vi in range(len(vnames)):
            val = alias_vals.get(f"e{ei}_v{vi}")
            if not isinstance(val, int) or isinstance(val, bool):
                return False
    for ci in range(len(raw_classes)):
        if not isinstance(alias_vals.get(f"c{ci}_dest"), bool):
            return False
        if not isinstance(alias_vals.get(f"c{ci}_nt"), bool):
            return False
        if not isinstance(alias_vals.get(f"c{ci}_abs"), bool):
            return False
    return True


def probe_cpp_semantics(
    header_path: Path,
    include_dirs: list[Path],
    std: str,
    raw_enums: list[tuple[str, list[str]]],
    raw_classes: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, bool]]]:
    """Queries clang++ directly for exact enum underlying types, enumerator values, and dtor traits."""
    if not raw_enums and not raw_classes:
        return {}, {}

    escaped_hdr = str(header_path.resolve()).replace("\\", "\\\\").replace('"', '\\"')
    lines: list[str] = [
        f'#include "{escaped_hdr}"',
        "#include <cstddef>",
        "#include <cstdint>",
        "#include <type_traits>",
        "namespace __kbind_probe {",
        "template <bool V> struct KBool {};",
        "template <unsigned long long V> struct KU64 {};",
        "template <long long V> struct KI64 {};",
        "template <typename E, E Val,",
        "          bool Fits64 = (sizeof(typename std::underlying_type<E>::type) <= 8),",
        "          bool IsSigned = std::is_signed<typename std::underlying_type<E>::type>::value>",
        "struct KEnumVal { using type = KU64<0>; };",
        "template <typename E, E Val>",
        "struct KEnumVal<E, Val, true, true> {",
        "    using type = KI64<static_cast<long long>(static_cast<typename std::underlying_type<E>::type>(Val))>;",
        "};",
        "template <typename E, E Val>",
        "struct KEnumVal<E, Val, true, false> {",
        "    using type = KU64<static_cast<unsigned long long>(static_cast<typename std::underlying_type<E>::type>(Val))>;",
        "};",
    ]

    for ei, (cpp_qual, vnames) in enumerate(raw_enums):
        ut = f"typename std::underlying_type<{cpp_qual}>::type"
        lines.append(f"using e{ei}_bool = KBool<std::is_same<{ut}, bool>::value>;")
        lines.append(f"using e{ei}_signed = KBool<std::is_signed<{ut}>::value>;")
        lines.append(f"using e{ei}_size = KU64<sizeof({ut})>;")
        for vi, vname in enumerate(vnames):
            lines.append(f"using e{ei}_v{vi} = typename KEnumVal<{cpp_qual}, {cpp_qual}::{vname}>::type;")

    for ci, cpp_qual in enumerate(raw_classes):
        lines.append(f"using c{ci}_dest = KBool<std::is_destructible<{cpp_qual}>::value>;")
        lines.append(f"using c{ci}_nt = KBool<std::is_nothrow_destructible<{cpp_qual}>::value>;")
        lines.append(f"using c{ci}_abs = KBool<std::is_abstract<{cpp_qual}>::value>;")

    lines.append("} // namespace __kbind_probe")
    probe_src = "\n".join(lines) + "\n"

    inc_flags: list[str] = []
    for inc in include_dirs:
        inc_flags.extend(["-I", str(inc.resolve())])

    alias_vals: Optional[dict[str, Any]] = None
    filtered_cmd = [
        "clang++",
        "-x",
        "c++",
        f"-std={std}",
        "-Xclang",
        "-ast-dump=json",
        "-Xclang",
        "-ast-dump-filter=__kbind_probe",
        "-fsyntax-only",
        *inc_flags,
        "-",
    ]
    filtered_proc = subprocess.run(filtered_cmd, input=probe_src, capture_output=True, text=True)
    if filtered_proc.returncode == 0 and filtered_proc.stdout.strip():
        try:
            filtered_ast = json.loads(filtered_proc.stdout)
        except json.JSONDecodeError:
            filtered_ast = None
        if filtered_ast is not None:
            cand_vals = _extract_probe_alias_vals(filtered_ast, filtered=True)
            if cand_vals is not None and _probe_aliases_complete(cand_vals, raw_enums, raw_classes):
                alias_vals = cand_vals

    if alias_vals is None:
        full_cmd = [
            "clang++",
            "-x",
            "c++",
            f"-std={std}",
            "-Xclang",
            "-ast-dump=json",
            "-fsyntax-only",
            *inc_flags,
            "-",
        ]
        proc = subprocess.run(full_cmd, input=probe_src, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"clang++ semantic probe failed:\n{proc.stderr}")
        ast = json.loads(proc.stdout)
        alias_vals = _extract_probe_alias_vals(ast, filtered=False) or {}

    enum_results: dict[str, dict[str, Any]] = {}
    for ei, (cpp_qual, vnames) in enumerate(raw_enums):
        vals: list[tuple[str, int]] = []
        for vi, vname in enumerate(vnames):
            val = alias_vals.get(f"e{ei}_v{vi}")
            if not isinstance(val, int):
                raise RuntimeError(f"failed to evaluate enumerator `{cpp_qual}::{vname}` from clang AST")
            vals.append((vname, val))
        enum_results[cpp_qual] = {
            "is_bool": bool(alias_vals.get(f"e{ei}_bool", False)),
            "is_signed": bool(alias_vals.get(f"e{ei}_signed", True)),
            "byte_size": int(alias_vals.get(f"e{ei}_size", 4)),
            "values": vals,
        }

    class_results: dict[str, dict[str, bool]] = {}
    for ci, cpp_qual in enumerate(raw_classes):
        class_results[cpp_qual] = {
            "destructible": bool(alias_vals.get(f"c{ci}_dest", False)),
            "nothrow_destructible": bool(alias_vals.get(f"c{ci}_nt", False)),
            "is_abstract": bool(alias_vals.get(f"c{ci}_abs", False)),
        }

    return enum_results, class_results


def parse_depfile(dep_path: Path, base_dir: Optional[Path] = None) -> list[Path]:
    """Parses a clang/Make `.d` dependency file into sorted resolved Paths."""
    raw = dep_path.read_text(encoding="utf-8", errors="ignore")
    joined = re.sub(r"\\\r?\n", " ", raw)
    colon_idx = -1
    i = 0
    while i < len(joined):
        ch = joined[i]
        if ch == "\\" and i + 1 < len(joined):
            i += 2
            continue
        if ch == ":":
            colon_idx = i
            break
        i += 1
    if colon_idx < 0:
        return []
    rhs = joined[colon_idx + 1 :]
    deps: list[Path] = []
    buf: list[str] = []

    def add_dep(token: str) -> None:
        p = Path(token)
        if not p.is_absolute() and base_dir is not None:
            p = base_dir / p
        deps.append(p.resolve())

    i = 0
    n = len(rhs)
    while i < n:
        ch = rhs[i]
        if ch == "\\" and i + 1 < n and rhs[i + 1] in (" ", "\t", "#", ":", "\\"):
            buf.append(rhs[i + 1])
            i += 2
        elif ch in (" ", "\t", "\r", "\n"):
            if buf:
                add_dep("".join(buf))
                buf.clear()
            i += 1
        else:
            buf.append(ch)
            i += 1
    if buf:
        add_dep("".join(buf))
    return sorted(set(deps))


def _is_system_header(path: Path) -> bool:
    s = str(path)
    return any(s.startswith(pref) for pref in SYSTEM_INCLUDE_PREFIXES)


def _parse_env_include_dirs(var_names: tuple[str, ...]) -> list[Path]:
    dirs: list[Path] = []
    for name in var_names:
        raw = os.environ.get(name, "")
        if not raw:
            continue
        for seg in raw.split(os.pathsep):
            p = Path(seg or ".").resolve()
            if p.is_dir():
                dirs.append(p)
    return dirs


def compute_include_resolution_snapshot(
    deps: list[Path],
    include_dirs: list[Path],
    *,
    env_include_vars: tuple[str, ...] = ("CPATH", "CPLUS_INCLUDE_PATH"),
) -> list[str]:
    """Snapshots ordered `-I` and env include dirs + header resolution to catch earlier shadowing."""
    ordered_incs = [d.resolve() for d in include_dirs] + _parse_env_include_dirs(env_include_vars)
    records: list[str] = [f"I[{i}]={inc}" for i, inc in enumerate(ordered_incs)]
    resolved_deps = sorted({p.resolve() for p in deps})

    for dep in resolved_deps:
        # 1. Check whether any earlier `-I` directory now contains a shadowing file with the same relative path
        for i, inc in enumerate(ordered_incs):
            try:
                rel = dep.relative_to(inc)
            except ValueError:
                continue
            rel_posix = rel.as_posix()
            records.append(f"dep_in_I[{i}]:{rel_posix}->{dep}")
            for j in range(i):
                cand = ordered_incs[j] / rel
                records.append(f"shadow[{j}->{i}]:{rel_posix}:exists={cand.is_file()}")

        # 2. Scan direct `#include <...>` / `#include "..."` directives in user-space files
        if not dep.is_file() or _is_system_header(dep):
            continue
        try:
            text = dep.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            m = INCLUDE_DIRECTIVE_RE.match(line)
            if not m:
                continue
            delim, target = m.group(1), m.group(2).strip()
            if delim == "<":
                found = "<external>"
                for k, inc in enumerate(ordered_incs):
                    cand = inc / target
                    if cand.is_file():
                        found = f"I[{k}]:{cand.resolve()}"
                        break
                records.append(f"angle:{dep}:{target}->{found}")
            else:
                found = "<external>"
                search_chain = [dep.parent.resolve()] + ordered_incs
                for k, inc in enumerate(search_chain):
                    cand = inc / target
                    if cand.is_file():
                        found = f"Q[{k}]:{cand.resolve()}"
                        break
                records.append(f"quote:{dep}:{target}->{found}")

    return records


def get_compiler_identity(compiler: str = "clang++") -> tuple[str, str]:
    ver_proc = subprocess.run([compiler, "--version"], capture_output=True, text=True)
    if ver_proc.returncode == 0 and ver_proc.stdout:
        ver_lines = [ln.strip() for ln in ver_proc.stdout.splitlines() if ln.strip()]
        ver = " | ".join(ver_lines)
    else:
        ver = "unknown"
    resolved_bin = ""
    if sys.platform == "darwin":
        find_proc = subprocess.run(["xcrun", "--find", compiler], capture_output=True, text=True)
        if find_proc.returncode == 0 and find_proc.stdout.strip():
            resolved_bin = os.path.realpath(find_proc.stdout.strip())
    if not resolved_bin:
        which_bin = shutil.which(compiler)
        resolved_bin = os.path.realpath(which_bin) if which_bin else "unknown"
    ver_full = f"{ver} | realpath={resolved_bin}"
    tgt_proc = subprocess.run([compiler, "-dumpmachine"], capture_output=True, text=True)
    tgt = tgt_proc.stdout.strip() if tgt_proc.returncode == 0 else "unknown"
    return ver_full, tgt


def _extract_deployment_target_flag(flags: list[str]) -> str:
    min_ver = ""
    target_triple = ""
    i = 0
    while i < len(flags):
        w = flags[i]
        if w.startswith("-mmacosx-version-min="):
            min_ver = w.split("=", 1)[1]
        elif w.startswith("-mmacos-version-min="):
            min_ver = w.split("=", 1)[1]
        elif w.startswith("--target="):
            target_triple = w.split("=", 1)[1]
        elif w == "-target" and i + 1 < len(flags):
            target_triple = flags[i + 1]
            i += 2
            continue
        i += 1
    return f"flag_min={min_ver};flag_target={target_triple}"


def get_macos_target_sdk_meta(flags: list[str], *, lang: str = "cpp") -> list[str]:
    """Captures effective macOS deployment target, SDK version/settings, and toolchain env (R1-05)."""
    if sys.platform != "darwin":
        return [f"platform={sys.platform}"]

    flag_dep = _extract_deployment_target_flag(flags)
    env_dep_raw = os.environ.get("MACOSX_DEPLOYMENT_TARGET")
    effective_dep = (
        flag_dep
        if ("flag_min=;" not in flag_dep and flag_dep != "flag_min=;flag_target=")
        else (f"env_min={env_dep_raw}" if env_dep_raw is not None else "default")
    )

    meta: list[str] = [
        f"macos_effective_deployment_target={effective_dep}",
        f"macos_flag_deployment={flag_dep}",
        f"macos_host_ver={platform.mac_ver()[0]}",
    ]
    env_vars = [
        "MACOSX_DEPLOYMENT_TARGET",
        "SDKROOT",
        "DEVELOPER_DIR",
        "TOOLCHAINS",
        "CPATH",
        "OBJC_INCLUDE_PATH" if lang == "objc" else "CPLUS_INCLUDE_PATH",
    ]
    for ename in env_vars:
        val = os.environ.get(ename)
        meta.append(f"env:{ename}={'set:' + val if val is not None else 'unset'}")

    sdk_path_proc = subprocess.run(["xcrun", "--show-sdk-path"], capture_output=True, text=True)
    sdk_path = sdk_path_proc.stdout.strip() if sdk_path_proc.returncode == 0 else ""
    sdk_ver_proc = subprocess.run(["xcrun", "--show-sdk-version"], capture_output=True, text=True)
    sdk_ver = sdk_ver_proc.stdout.strip() if sdk_ver_proc.returncode == 0 else ""
    sdk_build_proc = subprocess.run(
        ["xcrun", "--show-sdk-build-version"], capture_output=True, text=True
    )
    sdk_build = sdk_build_proc.stdout.strip() if sdk_build_proc.returncode == 0 else ""
    sdk_real = os.path.realpath(sdk_path) if sdk_path and os.path.exists(sdk_path) else ""
    meta.append(f"sdk_path={sdk_path}")
    meta.append(f"sdk_real={sdk_real}")
    meta.append(f"sdk_version={sdk_ver}")
    meta.append(f"sdk_build={sdk_build}")
    if sdk_real:
        sdk_dir = Path(sdk_real)
        for sname in ("SDKSettings.plist", "SDKSettings.json"):
            sp = sdk_dir / sname
            if sp.is_file():
                meta.append(f"sdk_settings:{sname}={sha256_file_hex(sp)}")
            else:
                meta.append(f"sdk_settings:{sname}=absent")
    return meta


def _strip_c_objc_comments_and_strings(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_block = False
    in_line = False
    in_str = False
    in_chr = False
    while i < n:
        ch = text[i]
        if in_block:
            if ch == "*" and i + 1 < n and text[i + 1] == "/":
                in_block = False
                out.append(" ")
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if in_line:
            if ch == "\n":
                in_line = False
                out.append("\n")
            i += 1
            continue
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if in_chr:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                in_chr = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            in_block = True
            i += 2
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            in_line = True
            i += 2
            continue
        if ch == '"':
            in_str = True
            out.append(" ")
            i += 1
            continue
        if ch == "'":
            in_chr = True
            out.append(" ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def objc_source_has_category_or_load(path: Path) -> bool:
    """Detects Objective-C category `@implementation Class (Cat)` or `+load` in a `.m` source."""
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    stripped = _strip_c_objc_comments_and_strings(raw)
    if OBJC_CATEGORY_IMPL_RE.search(stripped):
        return True
    if "@implementation" in stripped and OBJC_LOAD_METHOD_RE.search(stripped):
        return True
    return False


def macho_bytes_has_objc_metadata(data: bytes) -> bool:
    """Inspects Mach-O 64-bit LC_SEGMENT_64 sections for Objective-C category/class metadata."""
    if len(data) < 32:
        return False
    magic = struct.unpack_from("<I", data, 0)[0]
    if magic != 0xFEEDFACF:
        return False
    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    end_cmds = min(len(data), 32 + sizeofcmds)
    pos = 32
    for _ in range(ncmds):
        if pos + 8 > end_cmds:
            break
        cmd, cmdsize = struct.unpack_from("<II", data, pos)
        if cmdsize < 8 or pos + cmdsize > end_cmds:
            break
        if cmd == 0x19 and cmdsize >= 72:  # LC_SEGMENT_64
            nsects = struct.unpack_from("<I", data, pos + 64)[0]
            sec = pos + 72
            for _ in range(nsects):
                if sec + 80 > pos + cmdsize:
                    break
                sectname = data[sec : sec + 16].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                segname = data[sec + 16 : sec + 32].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                if segname in OBJC_METADATA_SEGMENTS and sectname in OBJC_METADATA_SECTIONS:
                    return True
                sec += 80
        pos += cmdsize
    return False


def archive_bytes_has_objc_metadata(data: bytes) -> bool:
    """Inspects thin BSD/GNU `.a` or fat Mach-O static archives for Objective-C metadata."""
    if data.startswith(b"!<arch>\n"):
        off = 8
        n = len(data)
        while off + 60 <= n:
            hdr = data[off : off + 60]
            if hdr[58:60] != b"`\n":
                break
            raw_name = hdr[0:16].decode("ascii", errors="ignore").rstrip(" ")
            try:
                size = int(hdr[48:58].decode("ascii", errors="ignore").strip())
            except ValueError:
                break
            body = off + 60
            end = body + size
            if end > n:
                break
            name = raw_name
            member_start = body
            if raw_name.startswith("#1/"):
                try:
                    ext_len = int(raw_name[3:])
                    if ext_len <= size:
                        name = data[body : body + ext_len].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                        member_start = body + ext_len
                except ValueError:
                    pass
            if name != "/" and not name.startswith("__.SYMDEF"):
                if macho_bytes_has_objc_metadata(data[member_start:end]):
                    return True
            off = end + (end % 2)
        return False
    if len(data) >= 8 and struct.unpack_from(">I", data, 0)[0] == 0xCAFEBABE:
        nfat = struct.unpack_from(">I", data, 4)[0]
        if nfat <= 32:
            for i in range(nfat):
                at = 8 + i * 20
                if at + 20 > len(data):
                    break
                cputype, _sub, slice_off, slice_sz, _align = struct.unpack_from(">IIIII", data, at)
                if cputype == 0x0100000C and slice_off + slice_sz <= len(data):
                    if archive_bytes_has_objc_metadata(data[slice_off : slice_off + slice_sz]):
                        return True
    return False


def archive_has_objc_metadata(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size > 128 * 1024 * 1024:
            return False
        return archive_bytes_has_objc_metadata(path.read_bytes())
    except OSError:
        return False


def format_kova_toml(
    pkg_name: str,
    link_libs: list[str],
    objc_libs: list[str],
    frameworks: list[str],
) -> str:
    libs_toml = ", ".join(f'"{l}"' for l in link_libs)
    toml_lines = [
        f'name = "{pkg_name}"',
        'version = "0.1.0"',
        "",
        "[c]",
        f"libs = [{libs_toml}]",
    ]
    if objc_libs:
        ol_toml = ", ".join(f'"{l}"' for l in objc_libs)
        toml_lines.append(f"objc_libs = [{ol_toml}]")
    if frameworks:
        fws_toml = ", ".join(f'"{fw}"' for fw in frameworks)
        toml_lines.append(f"frameworks = [{fws_toml}]")
    return "\n".join(toml_lines) + "\n"


def parse_cpp_header(
    header_path: Path,
    include_dirs: list[Path],
    std: str = "c++20",
    dep_out: Optional[Path] = None,
    allow_borrowed_ctor_args: bool = False,
) -> ParsedApi:
    cmd = [
        "clang++",
        "-x",
        "c++",
        f"-std={std}",
        "-Xclang",
        "-ast-dump=json",
        "-fsyntax-only",
    ]
    if dep_out is not None:
        dep_out.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["-MMD", "-MF", str(dep_out)])
    for inc in include_dirs:
        cmd.extend(["-I", str(inc.resolve())])
    cmd.append(str(header_path.resolve()))

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"clang++ AST parse failed:\n{proc.stderr}")

    ast = json.loads(proc.stdout)
    target_real = os.path.realpath(str(header_path))
    api = ParsedApi(header_rel=header_path.name)

    def is_target_file(f: Optional[str]) -> bool:
        if not f:
            return False
        return os.path.realpath(f) == target_real

    # Pass 1: collect candidate enums and classes (with namespace qualification)
    raw_enum_decls: list[tuple[list[str], str, str, list[str]]] = []  # (ns, short, cpp_qual, vnames)
    raw_class_decls: list[tuple[list[str], str, str, dict[str, Any]]] = []  # (ns, short, cpp_qual, node)

    def walk_types(nodes: list[dict[str, Any]], ns: list[str], cur_file: Optional[str]) -> Optional[str]:
        f = cur_file
        for n in nodes:
            f = resolve_node_file(n, f)
            kind = n.get("kind")
            if kind == "NamespaceDecl":
                name = n.get("name", "")
                f = walk_types(n.get("inner", []), ns + ([name] if name else []), f)
            elif kind == "LinkageSpecDecl":
                f = walk_types(n.get("inner", []), ns, f)
            elif kind == "EnumDecl" and is_target_file(f):
                ename = n.get("name")
                if not ename:
                    continue
                cpp_qual = "::".join(ns + [ename])
                vnames = [
                    child.get("name", "")
                    for child in n.get("inner", [])
                    if child.get("kind") == "EnumConstantDecl" and child.get("name")
                ]
                if not vnames:
                    api.skipped.append(
                        SkippedRecord(kind="enum", cpp_signature=f"enum {cpp_qual}", reason="enum has no variants")
                    )
                    continue
                raw_enum_decls.append((list(ns), ename, cpp_qual, vnames))
            elif kind == "CXXRecordDecl" and is_target_file(f):
                if n.get("isImplicit") or not n.get("completeDefinition"):
                    continue
                cname = n.get("name")
                if not cname:
                    continue
                cpp_qual = "::".join(ns + [cname])
                raw_class_decls.append((list(ns), cname, cpp_qual, n))
        return f

    walk_types(ast.get("inner", []), [], None)

    # Query clang++ for compiler-evaluated enum traits/values and destructor nothrow traits
    enum_traits, class_traits = probe_cpp_semantics(
        header_path,
        include_dirs,
        std,
        [(cpp_qual, vnames) for _, _, cpp_qual, vnames in raw_enum_decls],
        [cpp_qual for _, _, cpp_qual, _ in raw_class_decls],
    )

    # Count short-name collisions across all enums and classes to preserve short names when unique
    # and namespace-qualify cleanly whenever short names collide (R4-012).
    short_counts: dict[str, int] = {}
    for _, ename, _, _ in raw_enum_decls:
        short_counts[ename] = short_counts.get(ename, 0) + 1
    for _, cname, _, _ in raw_class_decls:
        short_counts[cname] = short_counts.get(cname, 0) + 1

    used_kova_types: set[str] = {"CppError"}
    used_const_names: set[str] = set()
    used_c_handles: set[str] = set()
    used_c_stems: set[str] = set()

    enums_by_qual: dict[str, EnumInfo] = {}
    enums_by_short: dict[str, Optional[EnumInfo]] = {}

    for ns, ename, cpp_qual, _vnames in raw_enum_decls:
        tr = enum_traits[cpp_qual]
        mapped_ut = map_enum_underlying(tr["is_bool"], tr["is_signed"], tr["byte_size"])
        if mapped_ut is None:
            api.skipped.append(
                SkippedRecord(
                    kind="enum",
                    cpp_signature=f"enum {cpp_qual}",
                    reason=f"enum underlying integer width ({tr['byte_size']} bytes) exceeds 64-bit Kova/C ABI representation",
                )
            )
            continue

        c_tag_type, kova_tag_type, min_v, max_v = mapped_ut
        out_of_range = [
            (vn, vv) for vn, vv in tr["values"] if vv < min_v or vv > max_v
        ]
        if out_of_range:
            vn, vv = out_of_range[0]
            api.skipped.append(
                SkippedRecord(
                    kind="enum",
                    cpp_signature=f"enum {cpp_qual}",
                    reason=f"enumerator `{vn} = {vv}` is outside `{kova_tag_type}` range [{min_v}, {max_v}]",
                )
            )
            continue

        if short_counts.get(ename, 0) > 1 and ns:
            kova_base = to_kova_pascal(ns + [ename])
        else:
            kova_base = to_kova_pascal([ename])
        kova_name = alloc_unique_pascal(kova_base, used_kova_types)

        en = EnumInfo(
            name=kova_name,
            cpp_short=ename,
            cpp_qual=cpp_qual,
            c_tag_type=c_tag_type,
            kova_tag_type=kova_tag_type,
            is_signed=tr["is_signed"] and not tr["is_bool"],
            is_bool=tr["is_bool"],
            enum_idx=len(api.enums),
        )

        # Canonical raw-value policy (R4-011): first enumerator per raw value becomes the Kova enum variant;
        # any subsequent enumerator sharing the same raw value becomes a `pub const` alias to that canonical variant.
        seen_vals: dict[int, str] = {}
        used_variants: set[str] = set()
        for cpp_vname, raw_val in tr["values"]:
            if raw_val in seen_vals:
                canon_var = seen_vals[raw_val]
                alias_const = alloc_unique_name(
                    to_screaming_snake(f"{kova_name}_{cpp_vname}"),
                    used_const_names,
                )
                en.aliases.append(
                    EnumAlias(
                        cpp_name=cpp_vname,
                        kova_const_name=alias_const,
                        canonical_variant=canon_var,
                        value=raw_val,
                    )
                )
            else:
                kvar = alloc_unique_pascal(to_kova_pascal([cpp_vname]), used_variants)
                en.variants.append((kvar, raw_val))
                seen_vals[raw_val] = kvar

        api.enums.append(en)
        enums_by_qual[cpp_qual] = en
        if ename in enums_by_short:
            enums_by_short[ename] = None  # ambiguous short name across namespaces
        else:
            enums_by_short[ename] = en

    # Pre-assign unique names and validate destructors/abstractness for classes (R3-022, R4-012, R5-011)
    class_meta_by_qual: dict[str, tuple[str, str, str]] = {}  # cpp_qual -> (kova_name, c_handle_suffix, c_stem)
    class_is_abstract: dict[str, bool] = {}
    rejected_classes: set[str] = set()

    for ns, cname, cpp_qual, node in raw_class_decls:
        ctr = class_traits[cpp_qual]
        if not ctr["destructible"]:
            rejected_classes.add(cpp_qual)
            api.skipped.append(
                SkippedRecord(
                    kind="class",
                    cpp_signature=f"class {cpp_qual}",
                    reason="destructor is deleted or inaccessible for extern \"C\" RAII cleanup",
                )
            )
            continue
        if not ctr["nothrow_destructible"]:
            rejected_classes.add(cpp_qual)
            api.skipped.append(
                SkippedRecord(
                    kind="class",
                    cpp_signature=f"class {cpp_qual}",
                    reason="potentially-throwing destructor (~T() is not noexcept) is unsafe for extern \"C\" RAII cleanup",
                )
            )
            continue

        def_data = node.get("definitionData")
        ast_abstract = bool(isinstance(def_data, dict) and def_data.get("isAbstract"))
        has_pure_member = any(m.get("pure") is True for m in node.get("inner", []))
        class_is_abstract[cpp_qual] = bool(ctr.get("is_abstract") or ast_abstract or has_pure_member)

        collides = short_counts.get(cname, 0) > 1
        if collides and ns:
            kova_base = to_kova_pascal(ns + [cname])
            handle_base = "_".join(ns + [cname])
            stem_base = "_".join(to_snake(p) for p in ns + [cname])
        else:
            kova_base = to_kova_pascal([cname])
            handle_base = cname
            stem_base = to_snake(cname)
        kova_name = alloc_unique_pascal(kova_base, used_kova_types)
        c_handle_suffix = alloc_unique_name(handle_base, used_c_handles)
        c_stem = alloc_unique_name(stem_base, used_c_stems)
        class_meta_by_qual[cpp_qual] = (kova_name, c_handle_suffix, c_stem)

    # Pass 2: collect class members and free functions from target header
    kova_param_base_reserved: set[str] = {
        "c",
        "std",
        "ptr",
        "take_cpp_err",
        "take_cpp_string",
        "take_cpp_bytes",
    }

    def parse_params(
        node: dict[str, Any],
        enclosing_ns: list[str],
        *,
        is_ctor: bool = False,
        extra_reserved: Optional[set[str]] = None,
    ) -> tuple[Optional[list[ParamInfo]], Optional[str]]:
        params: list[ParamInfo] = []
        used_pnames: set[str] = set()
        reserved = set(kova_param_base_reserved) | set(extra_reserved or ())
        idx = 0
        for child in node.get("inner", []):
            if child.get("kind") == "ParmVarDecl":
                raw_pname = child.get("name") or f"arg_{idx}"
                type_obj = child.get("type", {})
                qt = type_obj.get("qualType", "")
                dqt = type_obj.get("desugaredQualType")
                ty, err = classify_cpp_type(
                    qt,
                    enums_by_qual,
                    enums_by_short,
                    desugared_qual_type=dqt,
                    enclosing_ns=enclosing_ns,
                    is_return=False,
                    is_ctor_param=is_ctor,
                    allow_borrowed_ctor_args=allow_borrowed_ctor_args,
                )
                if ty is None:
                    return None, f"{err} (param `{raw_pname}`)"
                if ty.kind == "void":
                    return None, f"unsupported void parameter `{qt}` (param `{raw_pname}`)"
                kname = sanitize_kova_param(raw_pname, idx, used_pnames, reserved)
                params.append(ParamInfo(name=kname, cpp_name=raw_pname, ty=ty))
                idx += 1
        return params, None

    synthetic_free_fn_names: set[str] = {
        "take_cpp_string",
        "take_cpp_bytes",
        "take_cpp_err",
    }
    used_free_fn_names: set[str] = set(synthetic_free_fn_names)
    synthetic_enum_method_names: set[str] = {"to_c_tag", "from_c_tag"}
    used_enum_method_names: dict[str, set[str]] = {
        en.name: set(synthetic_enum_method_names) for en in api.enums
    }

    def walk_decls(nodes: list[dict[str, Any]], ns: list[str], cur_file: Optional[str]) -> Optional[str]:
        f = cur_file
        for n in nodes:
            f = resolve_node_file(n, f)
            kind = n.get("kind")
            if kind == "NamespaceDecl":
                name = n.get("name", "")
                f = walk_decls(n.get("inner", []), ns + ([name] if name else []), f)
            elif kind == "LinkageSpecDecl":
                f = walk_decls(n.get("inner", []), ns, f)
            elif kind == "ClassTemplateDecl" and is_target_file(f):
                tname = n.get("name", "<anonymous>")
                qual = "::".join(ns + [tname])
                api.skipped.append(
                    SkippedRecord(
                        kind="class",
                        cpp_signature=f"template class {qual}",
                        reason="class template declarations are not supported",
                    )
                )
            elif kind == "FunctionTemplateDecl" and is_target_file(f):
                tname = n.get("name", "<anonymous>")
                qual = "::".join(ns + [tname])
                api.skipped.append(
                    SkippedRecord(
                        kind="function",
                        cpp_signature=f"template fn {qual}",
                        reason="function template declarations are not supported",
                    )
                )
            elif kind == "CXXRecordDecl" and is_target_file(f):
                if n.get("isImplicit") or not n.get("completeDefinition"):
                    continue
                cname = n.get("name")
                if not cname:
                    continue
                cpp_qual = "::".join(ns + [cname])
                if cpp_qual in rejected_classes:
                    continue
                kova_name, c_handle_suffix, c_stem = class_meta_by_qual[cpp_qual]
                is_abstract = class_is_abstract.get(cpp_qual, False)
                cls = ClassInfo(
                    name=kova_name,
                    cpp_short=cname,
                    cpp_qual=cpp_qual,
                    c_handle_suffix=c_handle_suffix,
                    c_stem=c_stem,
                )
                access = "public" if n.get("tagUsed") == "struct" else "private"
                for m in n.get("inner", []):
                    mk = m.get("kind")
                    if mk == "AccessSpecDecl":
                        access = m.get("access", access)
                        continue
                    if access != "public" or m.get("isImplicit"):
                        continue
                    if mk == "FunctionTemplateDecl":
                        tname = m.get("name", "<anonymous>")
                        api.skipped.append(
                            SkippedRecord(
                                kind="method",
                                cpp_signature=f"template {cpp_qual}::{tname}",
                                reason="member function templates are not supported",
                            )
                        )
                        continue
                    if mk == "CXXConstructorDecl":
                        fqt = m.get("type", {}).get("qualType", "")
                        csig = format_cpp_sig(cpp_qual, fqt, is_ctor=True)
                        if is_deleted_decl(m):
                            api.skipped.append(
                                SkippedRecord(
                                    kind="constructor",
                                    cpp_signature=csig,
                                    reason="deleted declaration",
                                )
                            )
                            continue
                        if is_abstract:
                            api.skipped.append(
                                SkippedRecord(
                                    kind="constructor",
                                    cpp_signature=csig,
                                    reason="abstract class cannot be instantiated",
                                )
                            )
                            continue
                        if is_variadic_decl(m):
                            api.skipped.append(
                                SkippedRecord(
                                    kind="constructor",
                                    cpp_signature=csig,
                                    reason="variadic C++ declaration unsupported",
                                )
                            )
                            continue
                        params, perr = parse_params(m, ns, is_ctor=True)
                        if params is None:
                            api.skipped.append(
                                SkippedRecord(
                                    kind="constructor",
                                    cpp_signature=csig,
                                    reason=perr or "unsupported parameter",
                                )
                            )
                            continue
                        ctor_name = "new" if len(cls.ctors) == 0 else f"new_{len(cls.ctors) + 1}"
                        cls.ctors.append(
                            MethodInfo(
                                cpp_name=cname,
                                kova_name=ctor_name,
                                is_ctor=True,
                                is_const=False,
                                is_static=True,
                                ref_qual="",
                                ret=TypeRef(
                                    kind="void",
                                    cpp_raw="void",
                                    cpp_base="void",
                                    cpp_sig_type="void",
                                    c_type="void",
                                    kova_type="void",
                                ),
                                params=params,
                                cpp_signature=csig,
                            )
                        )
                    elif mk == "CXXMethodDecl":
                        mname = m.get("name", "")
                        if not mname:
                            continue
                        type_obj = m.get("type", {})
                        fqt = type_obj.get("qualType", "")
                        dfqt = type_obj.get("desugaredQualType")
                        is_static = m.get("storageClass") == "static"
                        mkind = "static_method" if is_static else "method"
                        msig = format_cpp_sig(f"{cpp_qual}::{mname}", fqt)
                        if is_deleted_decl(m):
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason="deleted declaration",
                                )
                            )
                            continue
                        if mname.startswith("operator"):
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason="C++ operator overload not supported",
                                )
                            )
                            continue
                        if is_variadic_decl(m):
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason="variadic C++ declaration unsupported",
                                )
                            )
                            continue
                        is_const, is_volatile, ref_qual = parse_method_qualifiers(fqt)
                        if is_volatile:
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason="unsupported volatile-qualified method",
                                )
                            )
                            continue
                        if ref_qual == "&&":
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason="unsupported rvalue-ref-qualified (&&) method",
                                )
                            )
                            continue
                        ret_str = extract_return_type_str(fqt)
                        dret_str = extract_return_type_str(dfqt) if dfqt else None
                        ret_ty, rerr = classify_cpp_type(
                            ret_str,
                            enums_by_qual,
                            enums_by_short,
                            desugared_qual_type=dret_str,
                            enclosing_ns=ns,
                            is_return=True,
                        )
                        if ret_ty is None:
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason=f"return type: {rerr}",
                                )
                            )
                            continue
                        extra_res = set() if is_static else {"self"}
                        params, perr = parse_params(m, ns, is_ctor=False, extra_reserved=extra_res)
                        if params is None:
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason=perr or "unsupported parameter",
                                )
                            )
                            continue
                        cls.methods.append(
                            MethodInfo(
                                cpp_name=mname,
                                kova_name="",
                                is_ctor=False,
                                is_const=is_const,
                                is_static=is_static,
                                ref_qual=ref_qual,
                                ret=ret_ty,
                                params=params,
                                cpp_signature=msig,
                            )
                        )
                # Reserve synthetic class members (`cleanup`, `raw` field, and all constructors) before naming user methods (R5-010)
                synthetic_class_methods: set[str] = {"cleanup", "raw"} | {c.kova_name for c in cls.ctors}
                used_method_names: set[str] = set(synthetic_class_methods)
                for meth in cls.methods:
                    meth.kova_name = alloc_kova_callable_name(
                        meth.cpp_name, used_method_names, synthetic_class_methods
                    )
                if cls.ctors or cls.methods:
                    api.classes.append(cls)
            elif kind == "FunctionDecl" and is_target_file(f):
                if n.get("isImplicit") or n.get("storageClass") == "static":
                    continue
                fname = n.get("name", "")
                if not fname:
                    continue
                cpp_qual = "::".join(ns + [fname])
                type_obj = n.get("type", {})
                fqt = type_obj.get("qualType", "")
                dfqt = type_obj.get("desugaredQualType")
                fsig = format_cpp_sig(cpp_qual, fqt)
                if is_deleted_decl(n):
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason="deleted declaration",
                        )
                    )
                    continue
                if fname.startswith("operator"):
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason="C++ operator overload not supported",
                        )
                    )
                    continue
                if is_variadic_decl(n):
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason="variadic C++ declaration unsupported",
                        )
                    )
                    continue
                ret_str = extract_return_type_str(fqt)
                dret_str = extract_return_type_str(dfqt) if dfqt else None
                ret_ty, rerr = classify_cpp_type(
                    ret_str,
                    enums_by_qual,
                    enums_by_short,
                    desugared_qual_type=dret_str,
                    enclosing_ns=ns,
                    is_return=True,
                )
                if ret_ty is None:
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason=f"return type: {rerr}",
                        )
                    )
                    continue
                params, perr = parse_params(n, ns, is_ctor=False)
                if params is None:
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason=perr or "unsupported parameter",
                        )
                    )
                    continue
                if params and params[0].ty.kind == "enum":
                    enum_used = used_enum_method_names.setdefault(
                        params[0].ty.kova_type, set(synthetic_enum_method_names)
                    )
                    kname = alloc_kova_callable_name(fname, enum_used, synthetic_enum_method_names)
                else:
                    kname = alloc_kova_callable_name(fname, used_free_fn_names, synthetic_free_fn_names)
                api.functions.append(
                    FreeFnInfo(
                        cpp_name=fname,
                        kova_name=kname,
                        cpp_qual=cpp_qual,
                        ret=ret_ty,
                        params=params,
                        cpp_signature=fsig,
                    )
                )
        return f

    walk_decls(ast.get("inner", []), [], None)
    return api


# --- Code generation ---

def c_param_decls(params: list[ParamInfo]) -> list[str]:
    """Generates hygienic C ABI parameter declarations (`kbind_arg_<idx>`)."""
    out: list[str] = []
    for idx, p in enumerate(params):
        if p.ty.kind in ("string", "bytes"):
            out.append(f"const uint8_t *kbind_arg_{idx}_ptr")
            out.append(f"size_t kbind_arg_{idx}_len")
        elif p.ty.is_mut_ref:
            out.append(f"{p.ty.c_type} *kbind_arg_{idx}")
        else:
            out.append(f"{p.ty.c_type} kbind_arg_{idx}")
    return out


def cpp_prepare_args(params: list[ParamInfo]) -> tuple[list[str], list[str], list[str]]:
    """Prepares C++ argument setup lines, call argument expressions, and post-call enum checks.

    Guarantees:
      - Exact lvalue category for `const T&` (never prvalue temporary that could bind to `T&&`, R4-009)
      - Direct `*ptr` binding for compatible primitive `T&` preserving pointer aliasing (R3-020)
      - Fail-closed runtime alias check when any `T&` uses a conversion buffer (R3-020)
      - Unknown enum tag validation on both input and mutated `Enum&` output (R3-014)
    """
    setup: list[str] = []
    call_args: list[str] = []
    post_checks: list[str] = []

    mut_ref_entries: list[tuple[int, ParamInfo, str]] = []
    for idx, p in enumerate(params):
        if p.ty.is_mut_ref:
            cpp_t = p.ty.enum_cpp if p.ty.kind == "enum" else p.ty.cpp_base
            mut_ref_entries.append((idx, p, cpp_t))
            setup.append(f"        if (!kbind_arg_{idx}) {{")
            setup.append(
                f'            throw std::invalid_argument("null mutable reference argument: {p.cpp_name}");'
            )
            setup.append("        }")
            if p.ty.kind == "enum":
                setup.append(f"        if (!kbind_detail::is_valid_enum_{p.ty.enum_idx}(*kbind_arg_{idx})) {{")
                setup.append(
                    f'            throw std::invalid_argument("unknown {p.ty.enum_cpp} enum value: " + '
                    f"kbind_detail::int_to_str(*kbind_arg_{idx}));"
                )
                setup.append("        }")

    # Pairwise aliasing check whenever either mutable ref parameter requires a conversion buffer (R3-020)
    for a_pos in range(len(mut_ref_entries)):
        idx_a, p_a, cpp_a = mut_ref_entries[a_pos]
        for b_pos in range(a_pos + 1, len(mut_ref_entries)):
            idx_b, p_b, cpp_b = mut_ref_entries[b_pos]
            setup.append(
                f"        kbind_detail::check_no_alias(kbind_arg_{idx_a}, kbind_arg_{idx_b}, "
                f"kbind_detail::MutRefUsesBuffer<{cpp_a}, {p_a.ty.c_type}>::value || "
                f"kbind_detail::MutRefUsesBuffer<{cpp_b}, {p_b.ty.c_type}>::value);"
            )

    for idx, p in enumerate(params):
        if p.ty.kind == "string":
            if p.ty.is_string_view:
                setup.append(
                    f"        const std::string_view kbind_val_{idx} = "
                    f"(kbind_arg_{idx}_len == 0 ? std::string_view() : "
                    f"std::string_view(reinterpret_cast<const char *>(kbind_arg_{idx}_ptr), kbind_arg_{idx}_len));"
                )
                call_args.append(f"kbind_val_{idx}")
            elif p.ty.is_const_ref:
                setup.append(
                    f"        const std::string kbind_val_{idx} = "
                    f"(kbind_arg_{idx}_len == 0 ? std::string() : "
                    f"std::string(reinterpret_cast<const char *>(kbind_arg_{idx}_ptr), kbind_arg_{idx}_len));"
                )
                call_args.append(f"kbind_val_{idx}")
            else:
                setup.append(
                    f"        std::string kbind_val_{idx} = "
                    f"(kbind_arg_{idx}_len == 0 ? std::string() : "
                    f"std::string(reinterpret_cast<const char *>(kbind_arg_{idx}_ptr), kbind_arg_{idx}_len));"
                )
                call_args.append(f"std::move(kbind_val_{idx})")
        elif p.ty.kind == "bytes":
            if p.ty.is_const_ref:
                setup.append(
                    f"        const std::vector<uint8_t> kbind_val_{idx} = "
                    f"(kbind_arg_{idx}_len == 0 ? std::vector<uint8_t>() : "
                    f"std::vector<uint8_t>(kbind_arg_{idx}_ptr, kbind_arg_{idx}_ptr + kbind_arg_{idx}_len));"
                )
                call_args.append(f"kbind_val_{idx}")
            else:
                setup.append(
                    f"        std::vector<uint8_t> kbind_val_{idx} = "
                    f"(kbind_arg_{idx}_len == 0 ? std::vector<uint8_t>() : "
                    f"std::vector<uint8_t>(kbind_arg_{idx}_ptr, kbind_arg_{idx}_ptr + kbind_arg_{idx}_len));"
                )
                call_args.append(f"std::move(kbind_val_{idx})")
        elif p.ty.is_mut_ref:
            cpp_t = p.ty.enum_cpp if p.ty.kind == "enum" else p.ty.cpp_base
            setup.append(f"        kbind_detail::MutRefBridge<{cpp_t}, {p.ty.c_type}> kbind_ref_{idx}(kbind_arg_{idx});")
            call_args.append(f"kbind_ref_{idx}.ref()")
            if p.ty.kind == "enum":
                post_checks.append(
                    f"        auto kbind_post_enum_{idx} = static_cast<{p.ty.c_type}>("
                    f"static_cast<typename std::underlying_type<{cpp_t}>::type>(kbind_ref_{idx}.ref()));"
                )
                post_checks.append(
                    f"        if (!kbind_detail::is_valid_enum_{p.ty.enum_idx}(kbind_post_enum_{idx})) {{"
                )
                post_checks.append(f"            kbind_ref_{idx}.discard();")
                post_checks.append(
                    f'            throw std::range_error("unknown {p.ty.enum_cpp} enum value after call: " + '
                    f"kbind_detail::int_to_str(kbind_post_enum_{idx}));"
                )
                post_checks.append("        }")
        elif p.ty.kind == "enum":
            setup.append(f"        if (!kbind_detail::is_valid_enum_{p.ty.enum_idx}(kbind_arg_{idx})) {{")
            setup.append(
                f'            throw std::invalid_argument("unknown {p.ty.enum_cpp} enum value: " + '
                f"kbind_detail::int_to_str(kbind_arg_{idx}));"
            )
            setup.append("        }")
            qual_prefix = "const " if p.ty.is_const_ref else ""
            setup.append(
                f"        {qual_prefix}{p.ty.enum_cpp} kbind_val_{idx} = "
                f"static_cast<{p.ty.enum_cpp}>(static_cast<typename std::underlying_type<{p.ty.enum_cpp}>::type>(kbind_arg_{idx}));"
            )
            call_args.append(f"kbind_val_{idx}")
        else:
            qual_prefix = "const " if p.ty.is_const_ref else ""
            setup.append(
                f"        {qual_prefix}{p.ty.cpp_base} kbind_val_{idx} = "
                f"static_cast<{p.ty.cpp_base}>(kbind_arg_{idx});"
            )
            call_args.append(f"kbind_val_{idx}")

    return setup, call_args, post_checks


def generate_bridge_files(
    api: ParsedApi,
    pkg_name: str,
    prefix: str,
) -> tuple[str, str, str, list[MappedRecord]]:
    if prefix.startswith("kova_"):
        raise ValueError("C prefix must not start with `kova_` (reserved by Kova runtime)")

    mapped_records: list[MappedRecord] = []

    guard = f"{prefix.upper()}_BRIDGE_H"
    h_lines: list[str] = [
        f"/* Auto-generated by kbind from {api.header_rel}. Do not edit by hand. */",
        f"#ifndef {guard}",
        f"#define {guard}",
        "",
        "#include <stdbool.h>",
        "#include <stddef.h>",
        "#include <stdint.h>",
        "",
        "#ifdef __cplusplus",
        'extern "C" {',
        "#endif",
        "",
        f"void {prefix}_free_buf(uint8_t *kbind_ptr);",
        "",
    ]

    cpp_lines: list[str] = [
        f"// Auto-generated by kbind from {api.header_rel}. Do not edit by hand.",
        f'#include "{prefix}_bridge.h"',
        f'#include "{api.header_rel}"',
        "",
        "#include <cstdlib>",
        "#include <cstring>",
        "#include <exception>",
        "#include <new>",
        "#include <stdexcept>",
        "#include <string>",
        "#if __cplusplus >= 201703L",
        "#include <string_view>",
        "#endif",
        "#include <type_traits>",
        "#include <utility>",
        "#include <vector>",
        "",
        "namespace kbind_detail {",
        "",
        "template <typename CppT, typename CT>",
        "struct MutRefUsesBuffer : std::integral_constant<bool, !std::is_same<CppT, CT>::value> {};",
        "",
        "template <typename CppT, typename CT, bool Direct = std::is_same<CppT, CT>::value>",
        "struct MutRefBridge;",
        "",
        "template <typename CppT, typename CT>",
        "struct MutRefBridge<CppT, CT, true> {",
        "    CT *ptr;",
        "    explicit MutRefBridge(CT *p) : ptr(p) {}",
        "    CppT &ref() noexcept { return *ptr; }",
        "    void discard() noexcept {}",
        "};",
        "",
        "template <typename CppT, typename CT>",
        "struct MutRefBridge<CppT, CT, false> {",
        "    CT *ptr;",
        "    CppT val;",
        "    bool active;",
        "    explicit MutRefBridge(CT *p) : ptr(p), val(static_cast<CppT>(*p)), active(true) {}",
        "    CppT &ref() noexcept { return val; }",
        "    void discard() noexcept { active = false; }",
        "    ~MutRefBridge() {",
        "        if (active) {",
        "            *ptr = static_cast<CT>(val);",
        "        }",
        "    }",
        "};",
        "",
        "inline void check_no_alias(const void *a, const void *b, bool either_buffered) {",
        "    if (either_buffered && a == b) {",
        '        throw std::invalid_argument("aliased mutable reference arguments cannot use conversion buffers");',
        "    }",
        "}",
        "",
        "template <typename T>",
        "inline std::string int_to_str(T v) {",
        "    if (std::is_signed<T>::value) {",
        "        return std::to_string(static_cast<long long>(v));",
        "    }",
        "    return std::to_string(static_cast<unsigned long long>(v));",
        "}",
        "",
        "inline uint8_t *copy_to_c_str_data(const char *data, size_t len, size_t *out_len) {",
        "    uint8_t *buf = new uint8_t[len + 1];",
        "    if (len > 0 && data != nullptr) {",
        "        std::memcpy(buf, data, len);",
        "    }",
        "    buf[len] = 0;",
        "    if (out_len) *out_len = len;",
        "    return buf;",
        "}",
        "",
        "inline uint8_t *copy_to_c_str(const std::string &s, size_t *out_len) {",
        "    return copy_to_c_str_data(s.data(), s.size(), out_len);",
        "}",
        "",
        "#if __cplusplus >= 201703L",
        "inline uint8_t *copy_to_c_str(std::string_view sv, size_t *out_len) {",
        "    return copy_to_c_str_data(sv.data(), sv.size(), out_len);",
        "}",
        "#endif",
        "",
        "inline uint8_t *copy_to_c_bytes(const std::vector<uint8_t> &v, size_t *out_len) {",
        "    if (out_len) *out_len = v.size();",
        "    if (v.empty()) return nullptr;",
        "    uint8_t *buf = new uint8_t[v.size()];",
        "    std::memcpy(buf, v.data(), v.size());",
        "    return buf;",
        "}",
        "",
        "inline void set_err(uint8_t **out_err, const char *msg) {",
        "    if (!out_err) return;",
        '    std::string s(msg ? msg : "unknown C++ exception");',
        "    *out_err = copy_to_c_str(s, nullptr);",
        "}",
        "",
    ]

    # Enum tag validators in kbind_detail (R3-014)
    for en in api.enums:
        cpp_lines.append(f"inline bool is_valid_enum_{en.enum_idx}({en.c_tag_type} v) noexcept {{")
        cpp_lines.append("    switch (v) {")
        for _, vval in en.variants:
            cpp_lines.append(f"        case {format_cpp_int(vval, en.c_tag_type)}:")
        cpp_lines.append("            return true;")
        cpp_lines.append("        default:")
        cpp_lines.append("            return false;")
        cpp_lines.append("    }")
        cpp_lines.append("}")
        cpp_lines.append("")

    cpp_lines.extend([
        "} // namespace kbind_detail",
        "",
        'extern "C" {',
        "",
        f"void {prefix}_free_buf(uint8_t *kbind_ptr) {{",
        "    delete[] kbind_ptr;",
        "}",
        "",
    ])

    needs_take_string = any(
        m.ret.kind == "string" for cls in api.classes for m in cls.methods
    ) or any(fn.ret.kind == "string" for fn in api.functions)
    needs_take_bytes = any(
        m.ret.kind == "bytes" for cls in api.classes for m in cls.methods
    ) or any(fn.ret.kind == "bytes" for fn in api.functions)
    needs_take_err = bool(api.functions) or any(
        bool(cls.ctors) or bool(cls.methods) for cls in api.classes
    )
    needs_cpp_error_type = needs_take_err or bool(api.enums)
    needs_c_import = bool(api.classes) or needs_take_err
    needs_std_import = bool(api.enums) or bool(api.classes) or needs_cpp_error_type
    needs_ptr_import = needs_take_string or needs_take_bytes or needs_take_err

    kova_lines: list[str] = [
        f"{KBIND_KOVA_HEADER_PREFIX}{api.header_rel}{KBIND_KOVA_HEADER_SUFFIX}",
        "",
    ]
    if needs_c_import:
        kova_lines.append("import c")
    if needs_std_import:
        kova_lines.append("import std")
    if needs_ptr_import:
        kova_lines.append("import std::ptr")
    kova_lines.append("")

    if needs_cpp_error_type:
        kova_lines.extend([
            "pub struct CppError implements std::Error {",
            "    pub message: String,",
            "}",
            "",
        ])

    if needs_take_string:
        kova_lines.extend([
            "//@ effects c",
            "#c(never_blocks)",
            "fn take_cpp_string(raw: ?Ptr<u8>, len: usize) String {",
            "    if raw == null {",
            '        return ""',
            "    }",
            "    if len == 0 {",
            f"        c::{prefix}_free_buf(raw)",
            '        return ""',
            "    }",
            "    let out: List<u8> = ptr::read_bytes(raw, len)",
            f"    c::{prefix}_free_buf(raw)",
            "    return String.from(own out)",
            "}",
            "",
        ])

    if needs_take_bytes:
        kova_lines.extend([
            "//@ effects c",
            "#c(never_blocks)",
            "fn take_cpp_bytes(raw: ?Ptr<u8>, len: usize) List<u8> {",
            "    if raw == null || len == 0 {",
            "        if raw != null {",
            f"            c::{prefix}_free_buf(raw)",
            "        }",
            "        return List<u8>.new()",
            "    }",
            "    let out: List<u8> = ptr::read_bytes(raw, len)",
            f"    c::{prefix}_free_buf(raw)",
            "    return out",
            "}",
            "",
        ])

    if needs_take_err:
        kova_lines.extend([
            "//@ effects c",
            "#c(never_blocks)",
            "fn take_cpp_err(raw: ?Ptr<u8>) CppError {",
            "    if raw == null {",
            '        return CppError{ message: "C++ exception" }',
            "    }",
            "    let s: ?String = ptr::read_string(raw)",
            f"    c::{prefix}_free_buf(raw)",
            "    if s == null {",
            '        return CppError{ message: "C++ exception" }',
            "    }",
            "    if s.len() == 0 {",
            '        return CppError{ message: "C++ exception" }',
            "    }",
            "    return CppError{ message: own s }",
            "}",
            "",
        ])

    module_visible_names: set[str] = {
        "c",
        "std",
        "ptr",
        "CppError",
        "take_cpp_string",
        "take_cpp_bytes",
        "take_cpp_err",
    }
    for en in api.enums:
        module_visible_names.add(en.name)
        for al in en.aliases:
            module_visible_names.add(al.kova_const_name)
    for cls in api.classes:
        module_visible_names.add(cls.name)
    for fn in api.functions:
        if not (fn.params and fn.params[0].ty.kind == "enum"):
            module_visible_names.add(fn.kova_name)

    # Enums (R3-014, R3-019, R4-008, R4-011)
    for en in api.enums:
        mapped_records.append(
            MappedRecord(kind="enum", cpp_signature=f"enum {en.cpp_qual}", kova_name=en.name)
        )
        kova_lines.append(f"pub enum {en.name} implements std::Equality {{")
        for vname, _ in en.variants:
            kova_lines.append(f"    {vname},")
        kova_lines.append("}")
        kova_lines.append("")
        if en.aliases:
            for al in en.aliases:
                kova_lines.append(
                    f"pub const {al.kova_const_name}: {en.name} = {en.name}.{al.canonical_variant}"
                )
            kova_lines.append("")
        kova_lines.append("//@ no_alloc")
        kova_lines.append("//@ no_panic")
        kova_lines.append("//@ effects pure")
        kova_lines.append(f"pub fn (e: {en.name}).to_c_tag() {en.kova_tag_type} {{")
        kova_lines.append("    match e {")
        for vname, vval in en.variants:
            lit = format_kova_int(vval, en.kova_tag_type)
            kova_lines.append(f"        {en.name}.{vname} => return {lit}")
        kova_lines.append("    }")
        kova_lines.append("}")
        kova_lines.append("")
        kova_lines.append("//@ no_alloc")
        kova_lines.append("//@ no_panic")
        kova_lines.append("//@ effects pure")
        kova_lines.append(f"pub fn {en.name}.from_c_tag(tag: {en.kova_tag_type}) {en.name}!CppError {{")
        for vname, vval in en.variants:
            lit = format_kova_int(vval, en.kova_tag_type)
            kova_lines.append(f"    if tag == {lit} {{")
            kova_lines.append(f"        return {en.name}.{vname}")
            kova_lines.append("    }")
        kova_lines.append(f'    return CppError{{ message: "unknown {en.name} enum tag" }}')
        kova_lines.append("}")
        kova_lines.append("")

    def emit_fn_pair(
        c_fn: str,
        c_params: list[str],
        params: list[ParamInfo],
        dispatch_setup: list[str],
        cpp_call_expr: str,
        ret: TypeRef,
        *,
        is_ctor_class: Optional[tuple[str, str]] = None,
        require_nonnull_self: bool = False,
    ) -> None:
        all_params = list(c_params)
        if is_ctor_class is not None:
            handle_type = is_ctor_class[0]
            all_params.append(f"{handle_type} **kbind_out_handle")
        elif ret.kind in ("prim", "enum"):
            all_params.append(f"{ret.c_type} *kbind_out_val")
        elif ret.kind in ("string", "bytes"):
            all_params.append("uint8_t **kbind_out_ptr")
            all_params.append("size_t *kbind_out_len")
        all_params.append("uint8_t **kbind_out_err")

        sig = f"int32_t {c_fn}({', '.join(all_params)})"
        h_lines.append(f"{sig};")

        arg_setup, _call_args, post_checks = cpp_prepare_args(params)

        cpp_lines.append(f"{sig} {{")
        cpp_lines.append("    if (kbind_out_err) *kbind_out_err = nullptr;")
        cpp_lines.append("    try {")
        if require_nonnull_self:
            cpp_lines.append("        if (!kbind_self) {")
            cpp_lines.append('            throw std::invalid_argument("null C++ handle");')
            cpp_lines.append("        }")
        cpp_lines.extend(arg_setup)
        cpp_lines.extend(dispatch_setup)

        if is_ctor_class is not None:
            handle_type, cpp_cls = is_ctor_class
            cpp_lines.append(f"        auto *kbind_obj = new {cpp_cls}({cpp_call_expr});")
            cpp_lines.extend(post_checks)
            cpp_lines.append(f"        *kbind_out_handle = reinterpret_cast<{handle_type} *>(kbind_obj);")
        elif ret.kind == "void":
            cpp_lines.append(f"        {cpp_call_expr};")
            cpp_lines.extend(post_checks)
        elif ret.kind == "prim":
            cpp_lines.append(f"        auto kbind_res = static_cast<{ret.c_type}>({cpp_call_expr});")
            cpp_lines.extend(post_checks)
            cpp_lines.append("        *kbind_out_val = kbind_res;")
        elif ret.kind == "enum":
            cpp_lines.append(
                f"        auto kbind_enum_raw = static_cast<{ret.c_type}>("
                f"static_cast<typename std::underlying_type<{ret.enum_cpp}>::type>({cpp_call_expr}));"
            )
            cpp_lines.extend(post_checks)
            cpp_lines.append(f"        if (!kbind_detail::is_valid_enum_{ret.enum_idx}(kbind_enum_raw)) {{")
            cpp_lines.append(
                f'            throw std::range_error("unknown {ret.enum_cpp} enum value: " + '
                "kbind_detail::int_to_str(kbind_enum_raw));"
            )
            cpp_lines.append("        }")
            cpp_lines.append("        *kbind_out_val = kbind_enum_raw;")
        elif ret.kind == "string":
            if ret.is_string_view:
                cpp_lines.append(f"        std::string_view kbind_sv = {cpp_call_expr};")
                cpp_lines.extend(post_checks)
                cpp_lines.append("        *kbind_out_ptr = kbind_detail::copy_to_c_str(kbind_sv, kbind_out_len);")
            else:
                cpp_lines.append(f"        const std::string &kbind_res = {cpp_call_expr};")
                cpp_lines.extend(post_checks)
                cpp_lines.append("        *kbind_out_ptr = kbind_detail::copy_to_c_str(kbind_res, kbind_out_len);")
        elif ret.kind == "bytes":
            cpp_lines.append(f"        const std::vector<uint8_t> &kbind_res = {cpp_call_expr};")
            cpp_lines.extend(post_checks)
            cpp_lines.append("        *kbind_out_ptr = kbind_detail::copy_to_c_bytes(kbind_res, kbind_out_len);")
        cpp_lines.append("        return 0;")
        cpp_lines.append("    } catch (const std::exception &kbind_ex) {")
        cpp_lines.append("        kbind_detail::set_err(kbind_out_err, kbind_ex.what());")
        cpp_lines.append("        return -1;")
        cpp_lines.append("    } catch (...) {")
        cpp_lines.append('        kbind_detail::set_err(kbind_out_err, "unknown non-std C++ exception");')
        cpp_lines.append("        return -1;")
        cpp_lines.append("    }")
        cpp_lines.append("}")
        cpp_lines.append("")

    def kova_param_list(params: list[ParamInfo]) -> str:
        parts: list[str] = []
        for p in params:
            if p.ty.is_mut_ref:
                parts.append(f"{p.name}: mut {p.ty.kova_type}")
            else:
                parts.append(f"{p.name}: {p.ty.kova_type}")
        return ", ".join(parts)

    def make_kova_scope(params: list[ParamInfo], *, has_self: bool = False) -> HygienicScope:
        reserved = set(module_visible_names) | {p.name for p in params}
        if has_self:
            reserved.add("self")
        return HygienicScope(reserved)

    def kova_call_prep_args_post(
        params: list[ParamInfo],
        scope: HygienicScope,
    ) -> tuple[list[str], list[str], list[str]]:
        prep: list[str] = []
        args: list[str] = []
        post: list[str] = []
        for idx, p in enumerate(params):
            if p.ty.kind == "string":
                bvar = scope.alloc(f"kbind_arg_{idx}_b")
                prep.append(f"    let {bvar}: []u8 = {p.name}.bytes()")
                args.append(bvar)
                args.append(f"{bvar}.len()")
            elif p.ty.kind == "bytes":
                args.append(p.name)
                args.append(f"{p.name}.len()")
            elif p.ty.kind == "enum":
                if p.ty.is_mut_ref:
                    tvar = scope.alloc(f"kbind_arg_{idx}_tag")
                    prep.append(f"    var {tvar}: {p.ty.enum_tag_kova} = {p.name}.to_c_tag()")
                    args.append(f"mut {tvar}")
                    post.append(f"    {p.name}.* = try {p.ty.enum_kova}.from_c_tag({tvar})")
                else:
                    args.append(f"{p.name}.to_c_tag()")
            elif p.ty.is_mut_ref:
                args.append(f"mut {p.name}")
            else:
                args.append(p.name)
        return prep, args, post

    def kova_ret_type_str(ret: TypeRef, ctor_cls: Optional[str] = None) -> str:
        if ctor_cls is not None:
            return f"{ctor_cls}!CppError"
        if ret.kind == "void":
            return "!CppError"
        if ret.kind == "bytes":
            return "List<u8>!CppError"
        return f"{ret.kova_type}!CppError"

    def kova_zero_val(ret: TypeRef) -> str:
        if ret.kind == "enum":
            return "0"
        if ret.kova_type == "bool":
            return "false"
        if ret.kova_type in ("f32", "f64"):
            return "0.0"
        return "0"

    def emit_kova_call_body(
        c_fn: str,
        c_args: list[str],
        post: list[str],
        ret: TypeRef,
        scope: HygienicScope,
        err_var: str,
    ) -> None:
        rc_var = scope.alloc("kbind_rc")
        if ret.kind == "void":
            call_args = c_args + [f"mut {err_var}"]
            kova_lines.append(f"    let {rc_var}: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append(f"    if {rc_var} != 0 {{")
            kova_lines.append(f"        return take_cpp_err({err_var})")
            kova_lines.append("    }")
            kova_lines.extend(post)
        elif ret.kind == "prim":
            out_var = scope.alloc("kbind_out_val")
            kova_lines.append(f"    var {out_var}: {ret.kova_type} = {kova_zero_val(ret)}")
            call_args = c_args + [f"mut {out_var}", f"mut {err_var}"]
            kova_lines.append(f"    let {rc_var}: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append(f"    if {rc_var} != 0 {{")
            kova_lines.append(f"        return take_cpp_err({err_var})")
            kova_lines.append("    }")
            kova_lines.extend(post)
            kova_lines.append(f"    return {out_var}")
        elif ret.kind == "enum":
            out_var = scope.alloc("kbind_out_val")
            kova_lines.append(f"    var {out_var}: {ret.enum_tag_kova} = 0")
            call_args = c_args + [f"mut {out_var}", f"mut {err_var}"]
            kova_lines.append(f"    let {rc_var}: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append(f"    if {rc_var} != 0 {{")
            kova_lines.append(f"        return take_cpp_err({err_var})")
            kova_lines.append("    }")
            kova_lines.extend(post)
            kova_lines.append(f"    return try {ret.enum_kova}.from_c_tag({out_var})")
        elif ret.kind in ("string", "bytes"):
            ptr_var = scope.alloc("kbind_out_ptr")
            len_var = scope.alloc("kbind_out_len")
            kova_lines.append(f"    var {ptr_var}: ?Ptr<u8> = null")
            kova_lines.append(f"    var {len_var}: usize = 0")
            call_args = c_args + [f"mut {ptr_var}", f"mut {len_var}", f"mut {err_var}"]
            kova_lines.append(f"    let {rc_var}: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append(f"    if {rc_var} != 0 {{")
            kova_lines.append(f"        if {ptr_var} != null {{")
            kova_lines.append(f"            c::{prefix}_free_buf({ptr_var})")
            kova_lines.append("        }")
            kova_lines.append(f"        return take_cpp_err({err_var})")
            kova_lines.append("    }")
            if post:
                # If a post-call enum decode fails, ensure we still free the returned buffer
                take_fn = "take_cpp_string" if ret.kind == "string" else "take_cpp_bytes"
                ret_ty_s = "String" if ret.kind == "string" else "List<u8>"
                val_var = scope.alloc("kbind_taken")
                kova_lines.append(f"    let {val_var}: {ret_ty_s} = {take_fn}({ptr_var}, {len_var})")
                kova_lines.extend(post)
                kova_lines.append(f"    return {val_var}")
            else:
                take_fn = "take_cpp_string" if ret.kind == "string" else "take_cpp_bytes"
                kova_lines.append(f"    return {take_fn}({ptr_var}, {len_var})")

    # Reserve all synthetic C ABI symbol names before assigning user method/function symbols (R5-010)
    used_c_symbols: set[str] = {f"{prefix}_free_buf"}
    class_handle_c_map: list[str] = []
    class_destroy_c_map: list[str] = []
    class_ctor_c_map: list[list[str]] = []
    for cls in api.classes:
        handle_c = alloc_unique_name(f"{prefix}_{cls.c_handle_suffix}", used_c_symbols)
        destroy_c = alloc_unique_name(f"{prefix}_{cls.c_stem}_destroy", used_c_symbols)
        class_handle_c_map.append(handle_c)
        class_destroy_c_map.append(destroy_c)
    for cls in api.classes:
        ctor_syms: list[str] = []
        for ctor in cls.ctors:
            ctor_syms.append(alloc_unique_name(f"{prefix}_{cls.c_stem}_{ctor.kova_name}", used_c_symbols))
        class_ctor_c_map.append(ctor_syms)

    # Classes
    for cls_idx, cls in enumerate(api.classes):
        handle_c = class_handle_c_map[cls_idx]
        destroy_c = class_destroy_c_map[cls_idx]
        ctor_c_syms = class_ctor_c_map[cls_idx]
        cls_stem = cls.c_stem
        h_lines.append(f"typedef struct {handle_c} {handle_c};")
        h_lines.append(f"void {destroy_c}({handle_c} *kbind_self);")

        cpp_lines.append(
            f'static_assert(std::is_nothrow_destructible<{cls.cpp_qual}>::value, '
            f'"kbind requires non-throwing destructor for RAII cleanup");'
        )
        cpp_lines.append(f"void {destroy_c}({handle_c} *kbind_self) {{")
        cpp_lines.append("    try {")
        cpp_lines.append(f"        delete reinterpret_cast<{cls.cpp_qual} *>(kbind_self);")
        cpp_lines.append("    } catch (...) {")
        cpp_lines.append("        std::abort();")
        cpp_lines.append("    }")
        cpp_lines.append("}")
        cpp_lines.append("")

        kova_lines.append(f"pub struct {cls.name} implements std::Cleanup {{")
        kova_lines.append(f"    raw: ?Ptr<c::{handle_c}>,")
        kova_lines.append("}")
        kova_lines.append("")
        kova_lines.append("//@ effects c")
        kova_lines.append("#c(thread_bound)")
        kova_lines.append(f"fn (self: mut {cls.name})->cleanup() {{")
        kova_lines.append("    if self.raw != null {")
        kova_lines.append(f"        c::{destroy_c}(self.raw)")
        kova_lines.append("        self.raw = null")
        kova_lines.append("    }")
        kova_lines.append("}")
        kova_lines.append("")

        # Constructors
        for ctor_idx, ctor in enumerate(cls.ctors):
            c_fn = ctor_c_syms[ctor_idx]
            mapped_records.append(
                MappedRecord(
                    kind="constructor",
                    cpp_signature=ctor.cpp_signature,
                    kova_name=f"{cls.name}.{ctor.kova_name}",
                    c_symbol=c_fn,
                )
            )
            _, cpp_args, _ = cpp_prepare_args(ctor.params)
            emit_fn_pair(
                c_fn,
                c_param_decls(ctor.params),
                ctor.params,
                [],
                ", ".join(cpp_args),
                ctor.ret,
                is_ctor_class=(handle_c, cls.cpp_qual),
            )
            scope = make_kova_scope(ctor.params, has_self=False)
            prep, c_args, post = kova_call_prep_args_post(ctor.params, scope)
            raw_var = scope.alloc("kbind_raw")
            err_var = scope.alloc("kbind_err_ptr")
            rc_var = scope.alloc("kbind_rc")
            kova_lines.append("//@ effects c")
            kova_lines.append("#c(thread_bound)")
            kova_lines.append(
                f"pub fn {cls.name}.{ctor.kova_name}({kova_param_list(ctor.params)}) {cls.name}!CppError {{"
            )
            kova_lines.extend(prep)
            kova_lines.append(f"    var {raw_var}: ?Ptr<c::{handle_c}> = null")
            kova_lines.append(f"    var {err_var}: ?Ptr<u8> = null")
            call_args = c_args + [f"mut {raw_var}", f"mut {err_var}"]
            kova_lines.append(f"    let {rc_var}: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append(f"    if {rc_var} != 0 || {raw_var} == null {{")
            kova_lines.append(f"        return take_cpp_err({err_var})")
            kova_lines.append("    }")
            kova_lines.extend(post)
            kova_lines.append(f"    return {cls.name}{{ raw: {raw_var} }}")
            kova_lines.append("}")
            kova_lines.append("")

        # Methods
        for meth in cls.methods:
            m_kova = meth.kova_name
            pref_c = f"{prefix}_{cls_stem}_{m_kova}"
            if pref_c in used_c_symbols:
                c_fn = alloc_unique_name(f"{prefix}_{cls_stem}_m_{m_kova}", used_c_symbols)
            else:
                used_c_symbols.add(pref_c)
                c_fn = pref_c
            mapped_records.append(
                MappedRecord(
                    kind="static_method" if meth.is_static else "method",
                    cpp_signature=meth.cpp_signature,
                    kova_name=f"{cls.name}.{m_kova}",
                    c_symbol=c_fn,
                )
            )
            _, cpp_args, _ = cpp_prepare_args(meth.params)
            param_sig_types = ", ".join(p.ty.cpp_sig_type for p in meth.params)
            if meth.is_static:
                c_params = c_param_decls(meth.params)
                dispatch_setup = [
                    f"        auto kbind_fn = static_cast<{meth.ret.cpp_sig_type} (*)({param_sig_types})>(&{cls.cpp_qual}::{meth.cpp_name});"
                ]
                cpp_call = f"kbind_fn({', '.join(cpp_args)})"
            else:
                self_decl = f"const {handle_c} *kbind_self" if meth.is_const else f"{handle_c} *kbind_self"
                c_params = [self_decl] + c_param_decls(meth.params)
                cast_cls = f"const {cls.cpp_qual} *" if meth.is_const else f"{cls.cpp_qual} *"
                cv_ref_parts: list[str] = []
                if meth.is_const:
                    cv_ref_parts.append("const")
                if meth.ref_qual:
                    cv_ref_parts.append(meth.ref_qual)
                cv_ref_str = (" " + " ".join(cv_ref_parts)) if cv_ref_parts else ""
                dispatch_setup = [
                    f"        auto kbind_fn = static_cast<{meth.ret.cpp_sig_type} ({cls.cpp_qual}::*)({param_sig_types}){cv_ref_str}>(&{cls.cpp_qual}::{meth.cpp_name});"
                ]
                cpp_call = (
                    f"((*reinterpret_cast<{cast_cls}>(kbind_self)).*kbind_fn)"
                    f"({', '.join(cpp_args)})"
                )

            emit_fn_pair(
                c_fn,
                c_params,
                meth.params,
                dispatch_setup,
                cpp_call,
                meth.ret,
                require_nonnull_self=not meth.is_static,
            )

            scope = make_kova_scope(meth.params, has_self=not meth.is_static)
            prep, c_args, post = kova_call_prep_args_post(meth.params, scope)
            err_var = scope.alloc("kbind_err_ptr")
            kova_lines.append("//@ effects c")
            kova_lines.append("#c(thread_bound)")
            ret_s = kova_ret_type_str(meth.ret)
            if meth.is_static:
                kova_lines.append(f"pub fn {cls.name}.{m_kova}({kova_param_list(meth.params)}) {ret_s} {{")
            elif meth.is_const:
                kova_lines.append(f"pub fn (self: {cls.name}).{m_kova}({kova_param_list(meth.params)}) {ret_s} {{")
            else:
                kova_lines.append(
                    f"pub fn (self: mut {cls.name})->{m_kova}({kova_param_list(meth.params)}) {ret_s} {{"
                )

            if not meth.is_static:
                kova_lines.append("    if self.raw == null {")
                kova_lines.append('        return CppError{ message: "use of closed C++ handle" }')
                kova_lines.append("    }")
                c_args = ["self.raw"] + c_args
            kova_lines.extend(prep)
            kova_lines.append(f"    var {err_var}: ?Ptr<u8> = null")
            emit_kova_call_body(c_fn, c_args, post, meth.ret, scope, err_var)
            kova_lines.append("}")
            kova_lines.append("")

        h_lines.append("")

    # Free functions
    for fn in api.functions:
        f_kova = fn.kova_name
        c_fn = alloc_unique_name(f"{prefix}_fn_{f_kova}", used_c_symbols)
        attached_enum = bool(fn.params and fn.params[0].ty.kind == "enum")
        mapped_kova_name = (
            f"{fn.params[0].ty.kova_type}.{f_kova}" if attached_enum else f_kova
        )
        mapped_records.append(
            MappedRecord(
                kind="function",
                cpp_signature=fn.cpp_signature,
                kova_name=mapped_kova_name,
                c_symbol=c_fn,
            )
        )
        _, cpp_args, _ = cpp_prepare_args(fn.params)
        param_sig_types = ", ".join(p.ty.cpp_sig_type for p in fn.params)
        dispatch_setup = [
            f"        auto kbind_fn = static_cast<{fn.ret.cpp_sig_type} (*)({param_sig_types})>(&{fn.cpp_qual});"
        ]
        cpp_call = f"kbind_fn({', '.join(cpp_args)})"
        emit_fn_pair(c_fn, c_param_decls(fn.params), fn.params, dispatch_setup, cpp_call, fn.ret)

        scope = make_kova_scope(fn.params, has_self=False)
        prep, c_args, post = kova_call_prep_args_post(fn.params, scope)
        err_var = scope.alloc("kbind_err_ptr")
        kova_lines.append("//@ effects c")
        kova_lines.append("#c(thread_bound)")
        ret_s = kova_ret_type_str(fn.ret)
        if attached_enum:
            p0 = fn.params[0]
            rest_params = kova_param_list(fn.params[1:])
            if p0.ty.is_mut_ref:
                kova_lines.append(
                    f"pub fn ({p0.name}: mut {p0.ty.kova_type})->{f_kova}({rest_params}) {ret_s} {{"
                )
            else:
                kova_lines.append(
                    f"pub fn ({p0.name}: {p0.ty.kova_type}).{f_kova}({rest_params}) {ret_s} {{"
                )
        else:
            kova_lines.append(f"pub fn {f_kova}({kova_param_list(fn.params)}) {ret_s} {{")
        kova_lines.extend(prep)
        kova_lines.append(f"    var {err_var}: ?Ptr<u8> = null")
        emit_kova_call_body(c_fn, c_args, post, fn.ret, scope, err_var)
        kova_lines.append("}")
        kova_lines.append("")

    h_lines.extend([
        "#ifdef __cplusplus",
        "}",
        "#endif",
        "",
        f"#endif /* {guard} */",
        "",
    ])

    cpp_lines.extend([
        '} // extern "C"',
        "",
    ])

    return "\n".join(h_lines), "\n".join(cpp_lines), "\n".join(kova_lines), mapped_records


def compute_fingerprint(tag: str, meta: list[str], files: list[Path]) -> str:
    h = hashlib.sha256()
    h.update(tag.encode("utf-8"))
    h.update(b"\0")
    for m in meta:
        h.update(m.encode("utf-8"))
        h.update(b"\0")
    for f in sorted({p.resolve() for p in files}):
        h.update(str(f).encode("utf-8"))
        h.update(b"\0")
        if f.is_file():
            h.update(f.read_bytes())
        else:
            h.update(b"<missing>")
        h.update(b"\0")
    return h.hexdigest()


def sha256_file_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def infer_lib_name(lib_path: Path) -> str:
    name = lib_path.name
    for suffix in (".a", ".dylib", ".so"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    if name.startswith("lib"):
        name = name[3:]
    if not name:
        raise ValueError(f"cannot infer library name from `{lib_path}`")
    return name


def write_if_changed(path: Path, text: str) -> bool:
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def _files_bytes_equal(src: Path, dst: Path, size: int, chunk_size: int = 262144) -> bool:
    if size <= chunk_size:
        with src.open("rb") as fs, dst.open("rb") as fd:
            return fs.read() == fd.read()
    with src.open("rb") as fs, dst.open("rb") as fd:
        while True:
            b1 = fs.read(chunk_size)
            b2 = fd.read(chunk_size)
            if b1 != b2:
                return False
            if not b1:
                return True


def copy_if_changed(src: Path, dst: Path) -> bool:
    try:
        dst_st = os.stat(dst)
    except OSError:
        dst_st = None
    if dst_st is not None:
        src_st = os.stat(src)
        if os.path.samestat(src_st, dst_st):
            return False
        if dst_st.st_size == src_st.st_size and _files_bytes_equal(src, dst, src_st.st_size):
            return False
    shutil.copy2(src, dst)
    return True


def _load_owned_kova_sources(gen_dir: Path) -> list[str]:
    manifest_path = gen_dir / ".kbind_owned_sources.json"
    if not manifest_path.is_file():
        return []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("owned_sources"), list):
            return [x for x in data["owned_sources"] if isinstance(x, str)]
    except (OSError, json.JSONDecodeError):
        pass
    return []


def _looks_like_kbind_kova_file(path: Path) -> bool:
    try:
        first_line = path.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except (OSError, IndexError):
        return False
    return first_line.startswith(KBIND_KOVA_HEADER_PREFIX) and first_line.endswith(KBIND_KOVA_HEADER_SUFFIX)


def check_kova_target_ownership(gen_dir: Path, kova_path: Path) -> None:
    """Fails closed if `kova_path` exists and is not owned by kbind (R4-023)."""
    if not kova_path.exists():
        return
    prev_owned = set(_load_owned_kova_sources(gen_dir))
    if kova_path.name in prev_owned or _looks_like_kbind_kova_file(kova_path):
        return
    raise ValueError(
        f"refusing to overwrite unowned Kova source file `{kova_path}` "
        "(not tracked in kbind manifest and missing auto-generated header)"
    )


def sync_owned_kova_sources(gen_dir: Path, src_dir: Path, current_kova_path: Path) -> None:
    """Removes stale kbind-owned `.kova` files after `--name` renames without touching user files (R4-023)."""
    prev_owned = _load_owned_kova_sources(gen_dir)
    src_dir_real = src_dir.resolve()
    current_name = current_kova_path.name

    for old_name in prev_owned:
        if old_name == current_name:
            continue
        if Path(old_name).name != old_name or not old_name.endswith(".kova"):
            continue
        old_path = src_dir / old_name
        if old_path.parent.resolve() != src_dir_real:
            continue
        if old_path.is_file() or old_path.is_symlink():
            old_path.unlink()
            print(f"  removed obsolete generated {old_path}")

    manifest_path = gen_dir / ".kbind_owned_sources.json"
    manifest_text = json.dumps({"version": 1, "owned_sources": [current_name]}, indent=2) + "\n"
    write_if_changed(manifest_path, manifest_text)


def validate_frameworks(frameworks: list[str]) -> list[str]:
    """Validates Apple framework names against `[A-Za-z0-9_]+` and deduplicates preserving order."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in frameworks:
        if not FRAMEWORK_NAME_RE.fullmatch(raw):
            raise ValueError(
                f"invalid Apple framework name `{raw}`: must match [A-Za-z0-9_]+ "
                "(no leading `-`, slashes, spaces, or linker flags)"
            )
        if raw not in seen:
            seen.add(raw)
            out.append(raw)
    return out


def validate_objc_sources(objc_paths: list[Path]) -> list[Path]:
    """Validates Objective-C `.m` source paths exist and have `.m` extension."""
    validated: list[Path] = []
    for p in objc_paths:
        if not p.is_file():
            raise FileNotFoundError(f"Objective-C source not found: {p}")
        if p.suffix != ".m":
            raise ValueError(f"Objective-C source `{p}` must have `.m` extension")
        validated.append(p)
    return validated


def validate_prebuilt_libs(prebuilt_paths: list[Path], prefix: str) -> list[str]:
    """Validates prebuilt library existence and rejects collisions with the bridge archive (R4-022)."""
    bridge_lib_name = f"{prefix}_bridge"
    bridge_base_prefix = f"lib{bridge_lib_name}."
    seen_filenames: set[str] = set()
    seen_link_names: set[str] = set()
    link_names: list[str] = []

    for lp in prebuilt_paths:
        if not lp.is_file():
            raise FileNotFoundError(f"prebuilt library not found: {lp}")
        lname = infer_lib_name(lp)
        if lname == bridge_lib_name or lp.name.startswith(bridge_base_prefix):
            raise ValueError(
                f"prebuilt library `{lp}` collides with generated bridge archive `lib{bridge_lib_name}.a` "
                f"(link name `{bridge_lib_name}`); pass a distinct `--prefix` to disambiguate"
            )
        if lp.name in seen_filenames:
            raise ValueError(f"duplicate prebuilt library filename: `{lp.name}`")
        if lname in seen_link_names:
            raise ValueError(f"duplicate prebuilt link library name `{lname}` (from `{lp}`)")
        seen_filenames.add(lp.name)
        seen_link_names.add(lname)
        link_names.append(lname)
    return link_names


def sync_managed_prebuilts(lib_dir: Path, prebuilt_paths: list[Path], bridge_lib_name: str) -> None:
    """Stages prebuilt libs into `lib_dir` and removes ONLY obsolete kbind-managed staged libs."""
    manifest_path = lib_dir / ".kbind_managed_libs.json"
    prev_managed: list[str] = []
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("staged_prebuilts"), list):
                prev_managed = [x for x in data["staged_prebuilts"] if isinstance(x, str)]
        except (OSError, json.JSONDecodeError):
            prev_managed = []

    bridge_archive_name = f"lib{bridge_lib_name}.a"
    current_names: list[str] = []
    seen_names: set[str] = set()
    for lp in prebuilt_paths:
        if lp.name == bridge_archive_name or infer_lib_name(lp) == bridge_lib_name:
            raise ValueError(
                f"prebuilt library `{lp}` collides with generated bridge archive `{bridge_archive_name}`"
            )
        if lp.name in seen_names:
            raise ValueError(f"duplicate staged library filename: `{lp.name}`")
        seen_names.add(lp.name)
        current_names.append(lp.name)

    lib_dir_real = lib_dir.resolve()
    for old_name in prev_managed:
        if old_name in seen_names or old_name == bridge_archive_name:
            continue
        if Path(old_name).name != old_name or old_name in ("", ".", ".."):
            continue
        old_path = lib_dir / old_name
        if old_path.parent.resolve() != lib_dir_real:
            continue
        if old_path.is_file() or old_path.is_symlink():
            old_path.unlink()
            print(f"  removed obsolete staged {old_path}")

    for lp in prebuilt_paths:
        staged = lib_dir / lp.name
        if staged.resolve() == lp.resolve():
            continue
        if copy_if_changed(lp, staged):
            print(f"  staged prebuilt {staged}")

    manifest_text = (
        json.dumps({"version": 1, "staged_prebuilts": sorted(current_names)}, indent=2) + "\n"
    )
    write_if_changed(manifest_path, manifest_text)


def compute_source_key(src: Path, out_dir: Path, src_root: Path) -> str:
    """Returns a stable relative key independent of out_dir so B1 and R2-020 both hold."""
    src_r = src.resolve()
    out_r = out_dir.resolve()
    try:
        rel_out = src_r.relative_to(out_r).as_posix()
        return f"out/{rel_out}"
    except ValueError:
        pass
    try:
        rel_src = src_r.relative_to(src_root.resolve()).as_posix()
        return f"src/{rel_src}"
    except ValueError:
        return src_r.as_posix()


def make_object_stem(src: Path, rel_key: str) -> str:
    digest = hashlib.sha256(rel_key.encode("utf-8")).hexdigest()[:12]
    safe_stem = re.sub(r"[^A-Za-z0-9_.-]", "_", src.stem)
    return f"{safe_stem}_{digest}"


def create_deterministic_archive(out_lib: Path, objs: list[Path]) -> None:
    """Creates a reproducible static library archive without timestamps or non-deterministic order."""
    if out_lib.exists():
        out_lib.unlink()
    sorted_objs = sorted(objs, key=lambda p: p.name)
    if sys.platform == "darwin" and shutil.which("libtool"):
        cmd = ["libtool", "-static", "-D", "-o", str(out_lib)] + [str(o) for o in sorted_objs]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"libtool -static -D failed:\n{proc.stderr}")
        return

    env = os.environ.copy()
    env["ZERO_AR_DATE"] = "1"
    ar_cmd = ["ar", "rcsD", str(out_lib)] + [str(o) for o in sorted_objs]
    proc = subprocess.run(ar_cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        # Fallback for BSD ar without 'D' modifier
        ar_cmd_fb = ["ar", "rcs", str(out_lib)] + [str(o) for o in sorted_objs]
        proc2 = subprocess.run(ar_cmd_fb, capture_output=True, text=True, env=env)
        if proc2.returncode != 0:
            raise RuntimeError(f"ar failed:\n{proc2.stderr}")


def build_static_lib(
    cpp_sources: list[Path],
    include_dirs: list[Path],
    out_lib: Path,
    out_dir: Path,
    src_root: Path,
    compiler_ver: str,
    compiler_tgt: str,
    std: str = "c++20",
    sanitize: bool = False,
    force: bool = False,
    objc_sources: Optional[list[Path]] = None,
    objc_compiler_ver: str = "",
    objc_compiler_tgt: str = "",
) -> bool:
    obj_dir = out_lib.parent / ("obj_san" if sanitize else "obj")
    obj_dir.mkdir(parents=True, exist_ok=True)

    # Deduplicate resolved C++ and Objective-C sources while keeping deterministic order by relative key
    unique_sources: list[tuple[str, str, Path]] = []  # (rel_key, lang, path)
    seen_src: set[Path] = set()
    for s in cpp_sources:
        sr = s.resolve()
        if sr in seen_src:
            continue
        seen_src.add(sr)
        unique_sources.append((compute_source_key(sr, out_dir, src_root), "cpp", sr))
    for s in (objc_sources or []):
        sr = s.resolve()
        if sr in seen_src:
            continue
        seen_src.add(sr)
        unique_sources.append((compute_source_key(sr, out_dir, src_root), "objc", sr))
    unique_sources.sort(key=lambda item: (item[0], item[1]))

    common_flags = [
        "-O2",
        "-fPIC",
        f"-ffile-prefix-map={src_root.resolve()}=/kbind_src",
        f"-ffile-prefix-map={out_dir.resolve()}=/kbind_out",
        "-fdebug-compilation-dir=/kbind_build",
    ]
    if sanitize:
        common_flags.extend(["-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"])

    cpp_base_flags = [f"-std={std}"] + common_flags
    objc_base_flags = ["-fobjc-arc"] + common_flags

    resolved_incs = [inc.resolve() for inc in include_dirs]
    inc_flags: list[str] = []
    for inc in resolved_incs:
        inc_flags.extend(["-I", str(inc)])

    has_objc = any(lang == "objc" for _, lang, _ in unique_sources)
    cpp_sdk_meta = get_macos_target_sdk_meta(cpp_base_flags, lang="cpp")
    cpp_fp_flag_meta = [
        compiler_ver,
        compiler_tgt,
        std,
        "san" if sanitize else "norm",
        *[f for f in cpp_base_flags if not f.startswith("-ffile-prefix-map=")],
        *inc_flags,
        *cpp_sdk_meta,
    ]
    objc_fp_flag_meta: list[str] = []
    if has_objc:
        objc_sdk_meta = get_macos_target_sdk_meta(objc_base_flags, lang="objc")
        objc_fp_flag_meta = [
            objc_compiler_ver or compiler_ver,
            objc_compiler_tgt or compiler_tgt,
            "objc-arc",
            "san" if sanitize else "norm",
            *[f for f in objc_base_flags if not f.startswith("-ffile-prefix-map=")],
            *inc_flags,
            *objc_sdk_meta,
        ]

    objs: list[Path] = []
    objc_objs: list[Path] = []
    all_deps: set[Path] = set()
    obj_entries: list[str] = []
    any_recompiled = False

    for rel_key, lang, src in unique_sources:
        is_objc = lang == "objc"
        stem = make_object_stem(src, rel_key)
        obj = obj_dir / f"{stem}.o"
        dep_path = obj_dir / f"{stem}.d"
        obj_fp_path = obj_dir / f"{stem}.o.sha256"

        # Compile using a stable relative input path so ASan/UBSan metadata is path-independent
        compile_cwd: Path
        compile_src_arg: str
        if rel_key.startswith("out/"):
            compile_cwd = out_dir.resolve()
            compile_src_arg = rel_key[4:]
        elif rel_key.startswith("src/"):
            compile_cwd = src_root.resolve()
            compile_src_arg = rel_key[4:]
        else:
            compile_cwd = src.parent
            compile_src_arg = src.name

        fp_tag = "kbind-objc-obj-v2" if is_objc else "kbind-obj-v4"
        env_inc_vars = ("CPATH", "OBJC_INCLUDE_PATH") if is_objc else ("CPATH", "CPLUS_INCLUDE_PATH")
        obj_meta = (objc_fp_flag_meta if is_objc else cpp_fp_flag_meta) + [lang, rel_key]
        cache_hit = False
        cached_deps: list[Path] = []
        if not force and obj.exists() and dep_path.exists() and obj_fp_path.exists():
            cached_deps = parse_depfile(dep_path, base_dir=compile_cwd)
            if cached_deps and all(d.is_file() for d in cached_deps):
                res_snapshot = compute_include_resolution_snapshot(
                    cached_deps, resolved_incs, env_include_vars=env_inc_vars
                )
                expected_fp = compute_fingerprint(fp_tag, obj_meta + res_snapshot, cached_deps)
                if obj_fp_path.read_text(encoding="utf-8").strip() == expected_fp:
                    cache_hit = True
                    all_deps.update(cached_deps)
                    obj_entries.append(f"{obj.name}:{expected_fp}")

        if not cache_hit:
            compiler_bin = "clang" if is_objc else "clang++"
            lang_flags = objc_base_flags if is_objc else cpp_base_flags
            cmd = (
                [compiler_bin]
                + lang_flags
                + inc_flags
                + ["-MMD", "-MF", str(dep_path), "-c", compile_src_arg, "-o", str(obj)]
            )
            proc = subprocess.run(cmd, cwd=compile_cwd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(f"{compiler_bin} compile failed for {src}:\n{proc.stderr}")
            new_deps = parse_depfile(dep_path, base_dir=compile_cwd) if dep_path.exists() else [src]
            if src not in new_deps:
                new_deps.append(src)
            res_snapshot = compute_include_resolution_snapshot(
                new_deps, resolved_incs, env_include_vars=env_inc_vars
            )
            obj_fp = compute_fingerprint(fp_tag, obj_meta + res_snapshot, new_deps)
            obj_fp_path.write_text(obj_fp + "\n", encoding="utf-8")
            all_deps.update(new_deps)
            obj_entries.append(f"{obj.name}:{obj_fp}")
            any_recompiled = True

        objs.append(obj)
        if is_objc:
            objc_objs.append(obj)

    lib_meta = list(cpp_fp_flag_meta)
    if has_objc:
        lib_meta.extend(["objc-enabled"] + objc_fp_flag_meta)
    lib_fp = compute_fingerprint(
        "kbind-lib-v4",
        lib_meta + [out_lib.name] + sorted(obj_entries),
        sorted(all_deps),
    )
    fp_path = out_lib.parent / f"{out_lib.name}.sha256"
    if not force and not any_recompiled and out_lib.exists() and fp_path.exists():
        saved = fp_path.read_text(encoding="utf-8").strip().split()
        if len(saved) == 2 and saved[0] == lib_fp and saved[1] == sha256_file_hex(out_lib):
            return False

    create_deterministic_archive(out_lib, objs)
    fp_path.write_text(f"{lib_fp} {sha256_file_hex(out_lib)}\n", encoding="utf-8")
    return True


def build_report_dict(
    api: ParsedApi,
    pkg_name: str,
    prefix: str,
    mapped_records: list[MappedRecord],
) -> dict[str, Any]:
    return {
        "header": api.header_rel,
        "package": pkg_name,
        "prefix": prefix,
        "summary": {
            "enums": len(api.enums),
            "classes": len(api.classes),
            "functions": len(api.functions),
            "mapped_count": len(mapped_records),
            "skipped_count": len(api.skipped),
        },
        "mapped": [
            {
                "kind": r.kind,
                "cpp_signature": r.cpp_signature,
                "kova_name": r.kova_name,
                "c_symbol": r.c_symbol,
            }
            for r in mapped_records
        ],
        "skipped": [
            {
                "kind": r.kind,
                "cpp_signature": r.cpp_signature,
                "reason": r.reason,
            }
            for r in api.skipped
        ],
    }


def is_ignored_skipped(entry: dict[str, Any], ignore_patterns: list[str]) -> bool:
    sig = str(entry.get("cpp_signature", ""))
    for pat in ignore_patterns:
        if pat and pat in sig:
            return True
    return False


def print_report_summary(report: dict[str, Any], cached: bool) -> None:
    s = report["summary"]
    hdr = report["header"]
    if cached:
        print(
            f"kbind: cached bindings for {hdr} (SHA-256 unchanged; "
            f"mapped: {s['mapped_count']}, skipped: {s['skipped_count']})"
        )
    else:
        print(
            f"kbind: parsed {hdr} -> "
            f"{s['enums']} enum(s), {s['classes']} class(es), {s['functions']} free fn(s) "
            f"(mapped: {s['mapped_count']}, skipped: {s['skipped_count']})"
        )
    skipped = report.get("skipped", [])
    if skipped:
        print(f"kbind: skipped {len(skipped)} signature(s):")
        for item in skipped:
            print(f"  - [{item['kind']}] {item['cpp_signature']} -> {item['reason']}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="kbind: C++ -> C ABI -> Kova bridge generator")
    parser.add_argument("--header", required=True, help="Path to C++ header (.hpp)")
    parser.add_argument("--name", required=True, help="Kova package / module name")
    parser.add_argument("--prefix", help="C symbol prefix (default: <name>_cpp)")
    parser.add_argument("--out-dir", required=True, help="Target Kova package directory")
    parser.add_argument("--include-dir", action="append", default=[], help="Extra C++ include dirs")
    parser.add_argument(
        "--cpp-src",
        action="append",
        default=[],
        help="C++ implementation .cpp files to compile into bridge static lib",
    )
    parser.add_argument(
        "--objc-src",
        action="append",
        default=[],
        help="Objective-C .m source files to compile with clang -fobjc-arc into bridge static lib",
    )
    parser.add_argument(
        "--objc-categories",
        action="store_true",
        help="Emit scoped [c] objc_libs retention in kova.toml for Objective-C static archives",
    )
    parser.add_argument(
        "--framework",
        action="append",
        default=[],
        help="Apple framework name ([A-Za-z0-9_]+) emitted into kova.toml [c] frameworks",
    )
    parser.add_argument(
        "--prebuilt-lib",
        action="append",
        default=[],
        help="Path to precompiled C/C++ library (.a/.dylib/.so); staged into out-dir/lib* and linked automatically",
    )
    parser.add_argument(
        "--link-lib",
        action="append",
        default=[],
        help="Extra library name to link via -l<name> (e.g. sqlite3, z)",
    )
    parser.add_argument("--std", default="c++20", help="C++ standard (default: c++20)")
    parser.add_argument(
        "--allow-borrowed-ctor-args",
        action="store_true",
        help="Allow constructors taking borrowed references or non-owning views (caller asserts non-retention)",
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Compile static library lib<prefix>_bridge.a (cached via SHA-256)",
    )
    parser.add_argument(
        "--sanitize",
        action="store_true",
        help="Compile static library with ASan+UBSan for `kova test --sanitize`",
    )
    parser.add_argument("--force", action="store_true", help="Bypass SHA-256 cache and force regeneration/rebuild")
    parser.add_argument("--report", help="Write JSON mapped/skipped signature report to this path")
    parser.add_argument("--strict", action="store_true", help="Fail (exit 2) if any non-ignored C++ signature is skipped")
    parser.add_argument(
        "--ignore-skipped",
        action="append",
        default=[],
        help="Substring pattern for skipped C++ signatures to ignore under --strict",
    )
    args = parser.parse_args(argv)

    header = Path(args.header).resolve()
    if not header.is_file():
        print(f"kbind: header not found: {header}", file=sys.stderr)
        return 2
    header_real = Path(os.path.realpath(str(header)))
    header_sha256 = sha256_file_hex(header)

    out_dir = Path(args.out_dir).resolve()
    pkg_name = args.name
    prefix = args.prefix or f"{pkg_name}_cpp"
    include_dirs = [header.parent.resolve()] + [Path(d).resolve() for d in args.include_dir]
    user_cpp_sources = [Path(s).resolve() for s in args.cpp_src]
    try:
        user_objc_sources = validate_objc_sources([Path(s).resolve() for s in args.objc_src])
        frameworks = validate_frameworks(args.framework)
    except (FileNotFoundError, ValueError) as exc:
        print(f"kbind: {exc}", file=sys.stderr)
        return 2

    src_roots = (
        [str(header.parent)]
        + [str(s.parent) for s in user_cpp_sources]
        + [str(s.parent) for s in user_objc_sources]
    )
    src_root = Path(os.path.commonpath(src_roots)).resolve()

    prebuilt_paths = [Path(p).resolve() for p in args.prebuilt_lib]
    try:
        prebuilt_link_names = validate_prebuilt_libs(prebuilt_paths, prefix)
    except (FileNotFoundError, ValueError) as exc:
        print(f"kbind: {exc}", file=sys.stderr)
        return 2

    bridge_lib_name = f"{prefix}_bridge"
    link_libs: list[str] = [bridge_lib_name]
    for lname in prebuilt_link_names:
        if lname not in link_libs:
            link_libs.append(lname)
    for lname in args.link_lib:
        if lname not in link_libs:
            link_libs.append(lname)
    if "c++" not in link_libs:
        link_libs.append("c++")

    objc_libs: list[str] = []
    if args.objc_categories or any(objc_source_has_category_or_load(s) for s in user_objc_sources):
        objc_libs.append(bridge_lib_name)
    for prebuilt_p, lname in zip(prebuilt_paths, prebuilt_link_names):
        if prebuilt_p.suffix == ".a" and archive_has_objc_metadata(prebuilt_p):
            if lname not in objc_libs:
                objc_libs.append(lname)

    gen_dir = out_dir / "cpp_gen"
    src_dir = out_dir / "src"
    h_path = gen_dir / f"{prefix}_bridge.h"
    cpp_path = gen_dir / f"{prefix}_bridge.cpp"
    kova_path = src_dir / f"{pkg_name}.kova"
    ch_path = out_dir / "c.h"
    toml_path = out_dir / "kova.toml"
    gen_fp_path = gen_dir / ".kbind.sha256"
    gen_dep_path = gen_dir / ".kbind.d"
    default_report_path = gen_dir / f"{prefix}_report.json"

    # Fail closed before modifying anything if target `.kova` exists and is unowned (R4-023)
    try:
        check_kova_target_ownership(gen_dir, kova_path)
    except ValueError as exc:
        print(f"kbind: {exc}", file=sys.stderr)
        return 2

    gen_dir.mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)

    # Preserve detected ObjC category retention if a previously built bridge archive has Mach-O
    # ObjC metadata (e.g. from macro/header-defined categories) and --objc-src is still active.
    if user_objc_sources and bridge_lib_name not in objc_libs:
        existing_lib = out_dir / ("lib_san" if args.sanitize else "lib") / f"lib{bridge_lib_name}.a"
        if existing_lib.is_file() and archive_has_objc_metadata(existing_lib):
            objc_libs.append(bridge_lib_name)

    compiler_ver, compiler_tgt = get_compiler_identity("clang++")
    gen_sdk_meta = get_macos_target_sdk_meta([f"-std={args.std}"], lang="cpp")
    gen_meta = [
        compiler_ver,
        compiler_tgt,
        pkg_name,
        prefix,
        args.std,
        f"root_header={header}",
        f"root_header_real={header_real}",
        f"root_header_sha256={header_sha256}",
        f"allow_borrowed_ctor_args={args.allow_borrowed_ctor_args}",
        f"objc_categories={args.objc_categories}",
        *[f"inc={d}" for d in include_dirs],
        *link_libs,
        *[f"objc_lib={ol}" for ol in objc_libs],
        *[f"framework={fw}" for fw in frameworks],
        *gen_sdk_meta,
    ]

    gen_cached = False
    report_data: Optional[dict[str, Any]] = None
    if (
        not args.force
        and gen_fp_path.exists()
        and gen_dep_path.exists()
        and default_report_path.exists()
        and h_path.exists()
        and cpp_path.exists()
        and kova_path.exists()
        and ch_path.exists()
        and toml_path.exists()
    ):
        cached_hdr_deps = parse_depfile(gen_dep_path)
        if cached_hdr_deps and header in cached_hdr_deps and all(d.is_file() for d in cached_hdr_deps):
            res_snapshot = compute_include_resolution_snapshot(cached_hdr_deps, include_dirs)
            expected_gen_fp = compute_fingerprint(
                "kbind-gen-v4",
                gen_meta + res_snapshot,
                cached_hdr_deps + [Path(__file__).resolve()],
            )
            if gen_fp_path.read_text(encoding="utf-8").strip() == expected_gen_fp:
                try:
                    report_data = json.loads(default_report_path.read_text(encoding="utf-8"))
                    gen_cached = True
                except (OSError, json.JSONDecodeError):
                    gen_cached = False

    if gen_cached and report_data is not None:
        sync_owned_kova_sources(gen_dir, src_dir, kova_path)
        print_report_summary(report_data, cached=True)
    else:
        api = parse_cpp_header(
            header,
            include_dirs,
            std=args.std,
            dep_out=gen_dep_path,
            allow_borrowed_ctor_args=args.allow_borrowed_ctor_args,
        )
        h_text, cpp_text, kova_text, mapped_records = generate_bridge_files(api, pkg_name, prefix)
        report_data = build_report_dict(api, pkg_name, prefix, mapped_records)

        write_if_changed(h_path, h_text)
        write_if_changed(cpp_path, cpp_text)
        write_if_changed(kova_path, kova_text)
        write_if_changed(ch_path, h_text)

        toml_text = format_kova_toml(pkg_name, link_libs, objc_libs, frameworks)
        write_if_changed(toml_path, toml_text)

        sync_owned_kova_sources(gen_dir, src_dir, kova_path)

        report_json_text = json.dumps(report_data, indent=2) + "\n"
        write_if_changed(default_report_path, report_json_text)

        hdr_deps = parse_depfile(gen_dep_path) if gen_dep_path.exists() else [header]
        if header not in hdr_deps:
            hdr_deps.append(header)
        res_snapshot = compute_include_resolution_snapshot(hdr_deps, include_dirs)
        gen_fp = compute_fingerprint(
            "kbind-gen-v4",
            gen_meta + res_snapshot,
            hdr_deps + [Path(__file__).resolve()],
        )
        gen_fp_path.write_text(gen_fp + "\n", encoding="utf-8")

        print_report_summary(report_data, cached=False)
        print(f"  wrote {h_path}")
        print(f"  wrote {cpp_path}")
        print(f"  wrote {kova_path}")
        print(f"  wrote {default_report_path}")

    if args.report:
        report_json_text = json.dumps(report_data, indent=2) + "\n"
        if args.report == "-":
            print(report_json_text, end="")
        else:
            rpath = Path(args.report).resolve()
            write_if_changed(rpath, report_json_text)
            print(f"  wrote report {rpath}")

    if args.strict:
        non_ignored = [
            item
            for item in report_data.get("skipped", [])
            if not is_ignored_skipped(item, args.ignore_skipped)
        ]
        if non_ignored:
            print(
                f"kbind: --strict failed: {len(non_ignored)} non-ignored skipped signature(s)",
                file=sys.stderr,
            )
            return 2

    if args.build:
        if user_objc_sources and sys.platform != "darwin":
            print("kbind: --objc-src is supported only on macOS (darwin)", file=sys.stderr)
            return 2
        cpp_sources = [cpp_path] + user_cpp_sources
        objc_compiler_ver, objc_compiler_tgt = (
            get_compiler_identity("clang") if user_objc_sources else ("", "")
        )
        lib_dir = out_dir / ("lib_san" if args.sanitize else "lib")
        lib_dir.mkdir(parents=True, exist_ok=True)
        try:
            sync_managed_prebuilts(lib_dir, prebuilt_paths, bridge_lib_name)
        except ValueError as exc:
            print(f"kbind: {exc}", file=sys.stderr)
            return 2
        out_lib = lib_dir / f"lib{bridge_lib_name}.a"
        rebuilt = build_static_lib(
            cpp_sources,
            include_dirs + [gen_dir],
            out_lib,
            out_dir=out_dir,
            src_root=src_root,
            compiler_ver=compiler_ver,
            compiler_tgt=compiler_tgt,
            std=args.std,
            sanitize=args.sanitize,
            force=args.force,
            objc_sources=user_objc_sources,
            objc_compiler_ver=objc_compiler_ver,
            objc_compiler_tgt=objc_compiler_tgt,
        )
        # Post-build Mach-O inspection catches ObjC categories/classes defined via headers/macros
        # and drops auto-added `objc_libs` if categories were removed (unless `--objc-categories`).
        if user_objc_sources:
            has_macho_objc = archive_has_objc_metadata(out_lib)
            toml_changed = False
            if has_macho_objc and bridge_lib_name not in objc_libs:
                objc_libs.append(bridge_lib_name)
                toml_changed = True
            elif (
                not has_macho_objc
                and not args.objc_categories
                and bridge_lib_name in objc_libs
                and not any(objc_source_has_category_or_load(s) for s in user_objc_sources)
            ):
                objc_libs.remove(bridge_lib_name)
                toml_changed = True
            if toml_changed:
                toml_text = format_kova_toml(pkg_name, link_libs, objc_libs, frameworks)
                write_if_changed(toml_path, toml_text)
                hdr_deps = parse_depfile(gen_dep_path) if gen_dep_path.exists() else [header]
                if header not in hdr_deps:
                    hdr_deps.append(header)
                res_snapshot = compute_include_resolution_snapshot(hdr_deps, include_dirs)
                updated_gen_meta = [
                    m for m in gen_meta if not m.startswith("objc_lib=")
                ] + [f"objc_lib={ol}" for ol in objc_libs]
                updated_gen_fp = compute_fingerprint(
                    "kbind-gen-v4",
                    updated_gen_meta + res_snapshot,
                    hdr_deps + [Path(__file__).resolve()],
                )
                gen_fp_path.write_text(updated_gen_fp + "\n", encoding="utf-8")
        if rebuilt:
            print(f"  built {out_lib}")
        else:
            print(f"  cached {out_lib} (SHA-256 unchanged)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
