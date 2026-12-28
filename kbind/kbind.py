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
import re
import shutil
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


@dataclass
class TypeRef:
    kind: str  # "void", "prim", "string", "bytes", "enum"
    cpp_raw: str
    cpp_base: str = ""
    c_type: str = ""
    kova_type: str = ""
    enum_cpp: str = ""
    enum_kova: str = ""
    is_mut_ref: bool = False


@dataclass
class ParamInfo:
    name: str
    ty: TypeRef


@dataclass
class EnumInfo:
    name: str
    cpp_qual: str
    variants: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class MethodInfo:
    cpp_name: str
    kova_name: str
    is_ctor: bool
    is_const: bool
    is_static: bool
    ret: TypeRef
    params: list[ParamInfo] = field(default_factory=list)
    cpp_signature: str = ""


@dataclass
class ClassInfo:
    name: str
    cpp_qual: str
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


def to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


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


def classify_cpp_type(
    qual_type: str,
    enums_by_name: dict[str, EnumInfo],
    *,
    is_return: bool = False,
) -> tuple[Optional[TypeRef], Optional[str]]:
    q = clean_qual_type(qual_type)
    if not q:
        return None, "empty C++ type"

    # Reject rvalue references explicitly
    if q.endswith("&&"):
        return None, f"unsupported rvalue reference `{q}`"

    # Reject raw pointers explicitly
    if "*" in q:
        return None, f"unsupported pointer type `{q}`"

    is_ref = q.endswith("&")
    inner = q[:-1].strip() if is_ref else q
    base, is_const = strip_const_qual(inner)
    is_mut_ref = is_ref and not is_const

    if is_return and is_mut_ref:
        return None, f"unsupported non-const reference return type `{q}`"

    if base in ("std::string", "std::basic_string<char>", "std::string_view", "std::basic_string_view<char>"):
        if is_mut_ref:
            return None, f"unsupported non-const reference parameter `{q}`"
        return (
            TypeRef(
                kind="string",
                cpp_raw=q,
                cpp_base=base,
                c_type="const uint8_t *",
                kova_type="String",
                is_mut_ref=False,
            ),
            None,
        )

    if base in ("std::vector<uint8_t>", "std::vector<unsigned char>"):
        if is_mut_ref:
            return None, f"unsupported non-const reference parameter `{q}`"
        return (
            TypeRef(
                kind="bytes",
                cpp_raw=q,
                cpp_base=base,
                c_type="const uint8_t *",
                kova_type="[]u8",
                is_mut_ref=False,
            ),
            None,
        )

    if base in PRIMITIVE_MAP:
        ct, kt = PRIMITIVE_MAP[base]
        if kt == "void":
            if is_ref:
                return None, f"unsupported void reference `{q}`"
            return (
                TypeRef(kind="void", cpp_raw=q, cpp_base=base, c_type=ct, kova_type=kt),
                None,
            )
        return (
            TypeRef(
                kind="prim",
                cpp_raw=q,
                cpp_base=base,
                c_type=ct,
                kova_type=kt,
                is_mut_ref=is_mut_ref,
            ),
            None,
        )

    # Check declared enums (with or without namespace prefix)
    short = base.split("::")[-1]
    en = enums_by_name.get(base) or enums_by_name.get(short)
    if en is not None:
        return (
            TypeRef(
                kind="enum",
                cpp_raw=q,
                cpp_base=en.cpp_qual,
                c_type="int32_t",
                kova_type=en.name,
                enum_cpp=en.cpp_qual,
                enum_kova=en.name,
                is_mut_ref=is_mut_ref,
            ),
            None,
        )

    if is_mut_ref:
        return None, f"unsupported non-const reference `{q}`"
    return None, f"unsupported type `{q}`"


def extract_return_type_str(fn_qual_type: str) -> str:
    # e.g. "int64_t (const std::string &) const" -> "int64_t"
    idx = fn_qual_type.find("(")
    if idx < 0:
        return fn_qual_type.strip()
    return fn_qual_type[:idx].strip()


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


def resolve_node_file(node: dict[str, Any], cur_file: Optional[str]) -> Optional[str]:
    loc = node.get("loc")
    if isinstance(loc, dict):
        if "file" in loc:
            return loc["file"]
        exp = loc.get("expansionLoc")
        if isinstance(exp, dict) and "file" in exp:
            return exp["file"]
    return cur_file


def eval_enum_const(node: dict[str, Any], default_val: int) -> int:
    for child in node.get("inner", []):
        if child.get("kind") == "ConstantExpr" and "value" in child:
            try:
                return int(child["value"])
            except ValueError:
                pass
        if child.get("kind") == "IntegerLiteral" and "value" in child:
            try:
                return int(child["value"])
            except ValueError:
                pass
        if child.get("kind") == "ImplicitCastExpr":
            sub = eval_enum_const(child, default_val)
            if sub != default_val:
                return sub
    return default_val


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


def get_compiler_identity(compiler: str = "clang++") -> tuple[str, str]:
    ver_proc = subprocess.run([compiler, "--version"], capture_output=True, text=True)
    ver = (
        ver_proc.stdout.splitlines()[0].strip()
        if ver_proc.returncode == 0 and ver_proc.stdout
        else "unknown"
    )
    tgt_proc = subprocess.run([compiler, "-dumpmachine"], capture_output=True, text=True)
    tgt = tgt_proc.stdout.strip() if tgt_proc.returncode == 0 else "unknown"
    return ver, tgt


def parse_cpp_header(
    header_path: Path,
    include_dirs: list[Path],
    std: str = "c++20",
    dep_out: Optional[Path] = None,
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
        cmd.extend(["-I", str(inc)])
    cmd.append(str(header_path))

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"clang++ AST parse failed:\n{proc.stderr}")

    ast = json.loads(proc.stdout)
    target_real = os.path.realpath(str(header_path))
    api = ParsedApi(header_rel=header_path.name)
    enums_by_name: dict[str, EnumInfo] = {}

    def is_target_file(f: Optional[str]) -> bool:
        if not f:
            return False
        return os.path.realpath(f) == target_real

    # Pass 1: collect enums from target header
    def walk_enums(nodes: list[dict[str, Any]], ns: list[str], cur_file: Optional[str]) -> None:
        f = cur_file
        for n in nodes:
            f = resolve_node_file(n, f)
            kind = n.get("kind")
            if kind == "NamespaceDecl":
                name = n.get("name", "")
                walk_enums(n.get("inner", []), ns + ([name] if name else []), f)
            elif kind == "EnumDecl" and is_target_file(f):
                ename = n.get("name")
                if not ename:
                    continue
                cpp_qual = "::".join(ns + [ename])
                en = EnumInfo(name=ename, cpp_qual=cpp_qual)
                next_val = 0
                for child in n.get("inner", []):
                    if child.get("kind") == "EnumConstantDecl":
                        vname = child.get("name", "")
                        val = eval_enum_const(child, next_val)
                        en.variants.append((vname, val))
                        next_val = val + 1
                if en.variants:
                    api.enums.append(en)
                    enums_by_name[cpp_qual] = en
                    enums_by_name[ename] = en
                else:
                    api.skipped.append(
                        SkippedRecord(kind="enum", cpp_signature=f"enum {cpp_qual}", reason="enum has no variants")
                    )

    walk_enums(ast.get("inner", []), [], None)

    # Pass 2: collect classes and free functions from target header
    def parse_params(node: dict[str, Any]) -> tuple[Optional[list[ParamInfo]], Optional[str]]:
        params: list[ParamInfo] = []
        idx = 0
        for child in node.get("inner", []):
            if child.get("kind") == "ParmVarDecl":
                pname = child.get("name") or f"arg{idx}"
                qt = child.get("type", {}).get("qualType", "")
                ty, err = classify_cpp_type(qt, enums_by_name, is_return=False)
                if ty is None:
                    return None, f"{err} (param `{pname}`)"
                if ty.kind == "void":
                    return None, f"unsupported void parameter `{qt}` (param `{pname}`)"
                params.append(ParamInfo(name=to_snake(pname), ty=ty))
                idx += 1
        return params, None

    used_free_fn_names: set[str] = set()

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

    def walk_decls(nodes: list[dict[str, Any]], ns: list[str], cur_file: Optional[str]) -> None:
        f = cur_file
        for n in nodes:
            f = resolve_node_file(n, f)
            kind = n.get("kind")
            if kind == "NamespaceDecl":
                name = n.get("name", "")
                walk_decls(n.get("inner", []), ns + ([name] if name else []), f)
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
                cls = ClassInfo(name=cname, cpp_qual=cpp_qual)
                access = "public" if n.get("tagUsed") == "struct" else "private"
                used_method_names: set[str] = set()
                for m in n.get("inner", []):
                    mk = m.get("kind")
                    if mk == "AccessSpecDecl":
                        access = m.get("access", access)
                        continue
                    if access != "public" or m.get("isImplicit") or m.get("deleted"):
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
                        params, perr = parse_params(m)
                        if params is None:
                            api.skipped.append(
                                SkippedRecord(kind="constructor", cpp_signature=csig, reason=perr or "unsupported parameter")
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
                                ret=TypeRef(kind="void", cpp_raw="void", cpp_base="void", c_type="void", kova_type="void"),
                                params=params,
                                cpp_signature=csig,
                            )
                        )
                    elif mk == "CXXMethodDecl":
                        mname = m.get("name", "")
                        if not mname:
                            continue
                        fqt = m.get("type", {}).get("qualType", "")
                        is_static = m.get("storageClass") == "static"
                        mkind = "static_method" if is_static else "method"
                        msig = format_cpp_sig(f"{cpp_qual}::{mname}", fqt)
                        if mname.startswith("operator"):
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason="C++ operator overload not supported",
                                )
                            )
                            continue
                        ret_str = extract_return_type_str(fqt)
                        ret_ty, rerr = classify_cpp_type(ret_str, enums_by_name, is_return=True)
                        if ret_ty is None:
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason=f"return type: {rerr}",
                                )
                            )
                            continue
                        params, perr = parse_params(m)
                        if params is None:
                            api.skipped.append(
                                SkippedRecord(
                                    kind=mkind,
                                    cpp_signature=msig,
                                    reason=perr or "unsupported parameter",
                                )
                            )
                            continue
                        is_const = fqt.rstrip().endswith("const")
                        kname = alloc_unique_name(to_snake(mname), used_method_names)
                        cls.methods.append(
                            MethodInfo(
                                cpp_name=mname,
                                kova_name=kname,
                                is_ctor=False,
                                is_const=is_const,
                                is_static=is_static,
                                ret=ret_ty,
                                params=params,
                                cpp_signature=msig,
                            )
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
                fqt = n.get("type", {}).get("qualType", "")
                fsig = format_cpp_sig(cpp_qual, fqt)
                if fname.startswith("operator"):
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason="C++ operator overload not supported",
                        )
                    )
                    continue
                ret_str = extract_return_type_str(fqt)
                ret_ty, rerr = classify_cpp_type(ret_str, enums_by_name, is_return=True)
                if ret_ty is None:
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason=f"return type: {rerr}",
                        )
                    )
                    continue
                params, perr = parse_params(n)
                if params is None:
                    api.skipped.append(
                        SkippedRecord(
                            kind="function",
                            cpp_signature=fsig,
                            reason=perr or "unsupported parameter",
                        )
                    )
                    continue
                kname = alloc_unique_name(to_snake(fname), used_free_fn_names)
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

    walk_decls(ast.get("inner", []), [], None)
    return api


# --- Code generation ---

def c_param_decls(params: list[ParamInfo]) -> list[str]:
    out: list[str] = []
    for p in params:
        if p.ty.kind in ("string", "bytes"):
            out.append(f"const uint8_t *{p.name}_ptr")
            out.append(f"size_t {p.name}_len")
        elif p.ty.is_mut_ref:
            out.append(f"{p.ty.c_type} *{p.name}")
        else:
            out.append(f"{p.ty.c_type} {p.name}")
    return out


def cpp_mut_ref_setup(params: list[ParamInfo]) -> list[str]:
    lines: list[str] = []
    for p in params:
        if p.ty.is_mut_ref:
            cpp_t = p.ty.enum_cpp if p.ty.kind == "enum" else p.ty.cpp_base
            lines.append(f"        if (!{p.name}) {{")
            lines.append(f'            throw std::invalid_argument("null mutable reference argument: {p.name}");')
            lines.append("        }")
            lines.append(f"        MutRefBridge<{cpp_t}, {p.ty.c_type}> __ref_{p.name}({p.name});")
    return lines


def cpp_arg_exprs(params: list[ParamInfo]) -> list[str]:
    out: list[str] = []
    for p in params:
        if p.ty.kind == "string":
            if p.ty.cpp_base in ("std::string_view", "std::basic_string_view<char>"):
                out.append(
                    f"({p.name}_len == 0 ? std::string_view() : std::string_view(reinterpret_cast<const char *>({p.name}_ptr), {p.name}_len))"
                )
            else:
                out.append(
                    f"({p.name}_len == 0 ? std::string() : std::string(reinterpret_cast<const char *>({p.name}_ptr), {p.name}_len))"
                )
        elif p.ty.kind == "bytes":
            out.append(
                f"({p.name}_len == 0 ? std::vector<uint8_t>() : std::vector<uint8_t>({p.name}_ptr, {p.name}_ptr + {p.name}_len))"
            )
        elif p.ty.is_mut_ref:
            out.append(f"__ref_{p.name}.val")
        elif p.ty.kind == "enum":
            out.append(f"static_cast<{p.ty.enum_cpp}>({p.name})")
        else:
            out.append(f"static_cast<{p.ty.cpp_base}>({p.name})")
    return out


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
        f"void {prefix}_free_buf(uint8_t *ptr);",
        "",
    ]

    cpp_lines: list[str] = [
        f"// Auto-generated by kbind from {api.header_rel}. Do not edit by hand.",
        f'#include "{prefix}_bridge.h"',
        f'#include "{api.header_rel}"',
        "",
        "#include <cstring>",
        "#include <exception>",
        "#include <new>",
        "#include <stdexcept>",
        "#include <string>",
        "#if __cplusplus >= 201703L",
        "#include <string_view>",
        "#endif",
        "#include <vector>",
        "",
        "namespace {",
        "template <typename CppT, typename CT>",
        "struct MutRefBridge {",
        "    CT *ptr;",
        "    CppT val;",
        "    explicit MutRefBridge(CT *p) : ptr(p), val(static_cast<CppT>(*p)) {}",
        "    ~MutRefBridge() { *ptr = static_cast<CT>(val); }",
        "};",
        "",
        "uint8_t *copy_to_c_str(const std::string &s, size_t *out_len) {",
        "    uint8_t *buf = new uint8_t[s.size() + 1];",
        "    if (!s.empty()) {",
        "        std::memcpy(buf, s.data(), s.size());",
        "    }",
        "    buf[s.size()] = 0;",
        "    if (out_len) *out_len = s.size();",
        "    return buf;",
        "}",
        "",
        "uint8_t *copy_to_c_bytes(const std::vector<uint8_t> &v, size_t *out_len) {",
        "    if (out_len) *out_len = v.size();",
        "    if (v.empty()) return nullptr;",
        "    uint8_t *buf = new uint8_t[v.size()];",
        "    std::memcpy(buf, v.data(), v.size());",
        "    return buf;",
        "}",
        "",
        "void set_err(uint8_t **out_err, const char *msg) {",
        "    if (!out_err) return;",
        "    std::string s(msg ? msg : \"unknown C++ exception\");",
        "    *out_err = copy_to_c_str(s, nullptr);",
        "}",
        "} // namespace",
        "",
        'extern "C" {',
        "",
        f"void {prefix}_free_buf(uint8_t *ptr) {{",
        "    delete[] ptr;",
        "}",
        "",
    ]

    needs_take_string = any(
        m.ret.kind == "string" for cls in api.classes for m in cls.methods
    ) or any(fn.ret.kind == "string" for fn in api.functions)
    needs_take_bytes = any(
        m.ret.kind == "bytes" for cls in api.classes for m in cls.methods
    ) or any(fn.ret.kind == "bytes" for fn in api.functions)
    needs_take_err = bool(api.functions) or any(
        bool(cls.ctors) or bool(cls.methods) for cls in api.classes
    )
    needs_c_import = bool(api.classes) or needs_take_err
    needs_std_import = bool(api.enums) or bool(api.classes) or needs_take_err
    needs_ptr_import = needs_take_string or needs_take_bytes or needs_take_err

    kova_lines: list[str] = [
        f"//! Auto-generated Kova bindings for `{api.header_rel}` via `kbind`.",
        "",
    ]
    if needs_c_import:
        kova_lines.append("import c")
    if needs_std_import:
        kova_lines.append("import std")
    if needs_ptr_import:
        kova_lines.append("import std::ptr")
    kova_lines.append("")

    if needs_take_err:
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

    # Enums
    for en in api.enums:
        mapped_records.append(
            MappedRecord(kind="enum", cpp_signature=f"enum {en.cpp_qual}", kova_name=en.name)
        )
        kova_lines.append(f"pub enum {en.name} implements std::Equality {{")
        for vname, _ in en.variants:
            kova_lines.append(f"    {vname},")
        kova_lines.append("}")
        kova_lines.append("")
        kova_lines.append("//@ no_alloc")
        kova_lines.append("//@ no_panic")
        kova_lines.append("//@ effects pure")
        kova_lines.append(f"pub fn (e: {en.name}).to_c_tag() i32 {{")
        kova_lines.append("    match e {")
        for vname, vval in en.variants:
            kova_lines.append(f"        {en.name}.{vname} => return {vval}")
        kova_lines.append("    }")
        kova_lines.append("}")
        kova_lines.append("")
        kova_lines.append("//@ no_alloc")
        kova_lines.append("//@ no_panic")
        kova_lines.append("//@ effects pure")
        kova_lines.append(f"pub fn {en.name}.from_c_tag(tag: i32) {en.name} {{")
        for vname, vval in en.variants[:-1]:
            kova_lines.append(f"    if tag == {vval} {{")
            kova_lines.append(f"        return {en.name}.{vname}")
            kova_lines.append("    }")
        kova_lines.append(f"    return {en.name}.{en.variants[-1][0]}")
        kova_lines.append("}")
        kova_lines.append("")

    def emit_fn_pair(
        c_fn: str,
        c_params: list[str],
        params: list[ParamInfo],
        cpp_call_stmt: str,
        ret: TypeRef,
        is_ctor_class: Optional[tuple[str, str]] = None,
    ) -> None:
        all_params = list(c_params)
        if is_ctor_class is not None:
            handle_type = is_ctor_class[0]
            all_params.append(f"{handle_type} **out_handle")
        elif ret.kind == "prim" or ret.kind == "enum":
            all_params.append(f"{ret.c_type} *out_val")
        elif ret.kind == "string":
            all_params.append("uint8_t **out_ptr")
            all_params.append("size_t *out_len")
        elif ret.kind == "bytes":
            all_params.append("uint8_t **out_ptr")
            all_params.append("size_t *out_len")
        all_params.append("uint8_t **out_err")

        sig = f"int32_t {c_fn}({', '.join(all_params)})"
        h_lines.append(f"{sig};")

        cpp_lines.append(f"{sig} {{")
        cpp_lines.append("    if (out_err) *out_err = nullptr;")
        cpp_lines.append("    try {")
        cpp_lines.extend(cpp_mut_ref_setup(params))
        if is_ctor_class is not None:
            handle_type, cpp_cls = is_ctor_class
            cpp_lines.append(f"        auto *obj = new {cpp_cls}({cpp_call_stmt});")
            cpp_lines.append(f"        *out_handle = reinterpret_cast<{handle_type} *>(obj);")
        elif ret.kind == "void":
            cpp_lines.append(f"        {cpp_call_stmt};")
        elif ret.kind == "prim":
            cpp_lines.append(f"        *out_val = static_cast<{ret.c_type}>({cpp_call_stmt});")
        elif ret.kind == "enum":
            cpp_lines.append(f"        *out_val = static_cast<int32_t>({cpp_call_stmt});")
        elif ret.kind == "string":
            cpp_lines.append(f"        std::string res = {cpp_call_stmt};")
            cpp_lines.append("        *out_ptr = copy_to_c_str(res, out_len);")
        elif ret.kind == "bytes":
            cpp_lines.append(f"        std::vector<uint8_t> res = {cpp_call_stmt};")
            cpp_lines.append("        *out_ptr = copy_to_c_bytes(res, out_len);")
        cpp_lines.append("        return 0;")
        cpp_lines.append("    } catch (const std::exception &e) {")
        cpp_lines.append("        set_err(out_err, e.what());")
        cpp_lines.append("        return -1;")
        cpp_lines.append("    } catch (...) {")
        cpp_lines.append('        set_err(out_err, "unknown non-std C++ exception");')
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

    def kova_call_prep_args_post(params: list[ParamInfo]) -> tuple[list[str], list[str], list[str]]:
        prep: list[str] = []
        args: list[str] = []
        post: list[str] = []
        for p in params:
            if p.ty.kind == "string":
                prep.append(f"    let __{p.name}_b: []u8 = {p.name}.bytes()")
                args.append(f"__{p.name}_b")
                args.append(f"__{p.name}_b.len()")
            elif p.ty.kind == "bytes":
                args.append(p.name)
                args.append(f"{p.name}.len()")
            elif p.ty.kind == "enum":
                if p.ty.is_mut_ref:
                    prep.append(f"    var __{p.name}_tag: i32 = {p.name}.to_c_tag()")
                    args.append(f"mut __{p.name}_tag")
                    post.append(f"    {p.name}.* = {p.ty.enum_kova}.from_c_tag(__{p.name}_tag)")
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

    def emit_kova_call_body(c_fn: str, c_args: list[str], post: list[str], ret: TypeRef) -> None:
        if ret.kind == "void":
            call_args = c_args + ["mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.extend(post)
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
        elif ret.kind == "prim":
            kova_lines.append(f"    var out_val: {ret.kova_type} = {kova_zero_val(ret)}")
            call_args = c_args + ["mut out_val", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.extend(post)
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append("    return out_val")
        elif ret.kind == "enum":
            kova_lines.append("    var out_val: i32 = 0")
            call_args = c_args + ["mut out_val", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.extend(post)
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append(f"    return {ret.enum_kova}.from_c_tag(out_val)")
        elif ret.kind == "string":
            kova_lines.append("    var out_ptr: ?Ptr<u8> = null")
            kova_lines.append("    var out_len: usize = 0")
            call_args = c_args + ["mut out_ptr", "mut out_len", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.extend(post)
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        if out_ptr != null {")
            kova_lines.append(f"            c::{prefix}_free_buf(out_ptr)")
            kova_lines.append("        }")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append("    return take_cpp_string(out_ptr, out_len)")
        elif ret.kind == "bytes":
            kova_lines.append("    var out_ptr: ?Ptr<u8> = null")
            kova_lines.append("    var out_len: usize = 0")
            call_args = c_args + ["mut out_ptr", "mut out_len", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.extend(post)
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        if out_ptr != null {")
            kova_lines.append(f"            c::{prefix}_free_buf(out_ptr)")
            kova_lines.append("        }")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append("    return take_cpp_bytes(out_ptr, out_len)")

    # Classes
    for cls in api.classes:
        handle_c = f"{prefix}_{cls.name}"
        cls_snake = to_snake(cls.name)
        h_lines.append(f"typedef struct {handle_c} {handle_c};")
        h_lines.append(f"void {prefix}_{cls_snake}_destroy({handle_c} *self);")

        cpp_lines.append(f"void {prefix}_{cls_snake}_destroy({handle_c} *self) {{")
        cpp_lines.append(f"    delete reinterpret_cast<{cls.cpp_qual} *>(self);")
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
        kova_lines.append(f"        c::{prefix}_{cls_snake}_destroy(self.raw)")
        kova_lines.append("        self.raw = null")
        kova_lines.append("    }")
        kova_lines.append("}")
        kova_lines.append("")

        # Constructors
        for ctor in cls.ctors:
            c_fn = f"{prefix}_{cls_snake}_{ctor.kova_name}"
            mapped_records.append(
                MappedRecord(
                    kind="constructor",
                    cpp_signature=ctor.cpp_signature,
                    kova_name=f"{cls.name}.{ctor.kova_name}",
                    c_symbol=c_fn,
                )
            )
            emit_fn_pair(
                c_fn,
                c_param_decls(ctor.params),
                ctor.params,
                ", ".join(cpp_arg_exprs(ctor.params)),
                ctor.ret,
                is_ctor_class=(handle_c, cls.cpp_qual),
            )
            prep, c_args, post = kova_call_prep_args_post(ctor.params)
            kova_lines.append("//@ effects c")
            kova_lines.append("#c(thread_bound)")
            kova_lines.append(
                f"pub fn {cls.name}.{ctor.kova_name}({kova_param_list(ctor.params)}) {cls.name}!CppError {{"
            )
            kova_lines.extend(prep)
            kova_lines.append(f"    var raw: ?Ptr<c::{handle_c}> = null")
            kova_lines.append("    var err_ptr: ?Ptr<u8> = null")
            call_args = c_args + ["mut raw", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.extend(post)
            kova_lines.append("    if rc != 0 || raw == null {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append(f"    return {cls.name}{{ raw: raw }}")
            kova_lines.append("}")
            kova_lines.append("")

        # Methods
        for meth in cls.methods:
            m_kova = meth.kova_name
            c_fn = f"{prefix}_{cls_snake}_{m_kova}"
            mapped_records.append(
                MappedRecord(
                    kind="static_method" if meth.is_static else "method",
                    cpp_signature=meth.cpp_signature,
                    kova_name=f"{cls.name}.{m_kova}",
                    c_symbol=c_fn,
                )
            )
            if meth.is_static:
                c_params = c_param_decls(meth.params)
                cpp_call = f"{cls.cpp_qual}::{meth.cpp_name}({', '.join(cpp_arg_exprs(meth.params))})"
            else:
                self_decl = f"const {handle_c} *self" if meth.is_const else f"{handle_c} *self"
                c_params = [self_decl] + c_param_decls(meth.params)
                cast_cls = f"const {cls.cpp_qual} *" if meth.is_const else f"{cls.cpp_qual} *"
                cpp_call = (
                    f"reinterpret_cast<{cast_cls}>(self)->{meth.cpp_name}"
                    f"({', '.join(cpp_arg_exprs(meth.params))})"
                )

            emit_fn_pair(c_fn, c_params, meth.params, cpp_call, meth.ret)

            prep, c_args, post = kova_call_prep_args_post(meth.params)
            kova_lines.append("//@ effects c")
            kova_lines.append("#c(thread_bound)")
            ret_s = kova_ret_type_str(meth.ret)
            if meth.is_static:
                kova_lines.append(f"pub fn {cls.name}.{m_kova}({kova_param_list(meth.params)}) {ret_s} {{")
            elif meth.is_const:
                kova_lines.append(f"pub fn (self: {cls.name}).{m_kova}({kova_param_list(meth.params)}) {ret_s} {{")
            else:
                kova_lines.append(f"pub fn (self: mut {cls.name})->{m_kova}({kova_param_list(meth.params)}) {ret_s} {{")

            if not meth.is_static:
                kova_lines.append("    if self.raw == null {")
                kova_lines.append('        return CppError{ message: "use of closed C++ handle" }')
                kova_lines.append("    }")
                c_args = ["self.raw"] + c_args
            kova_lines.extend(prep)
            kova_lines.append("    var err_ptr: ?Ptr<u8> = null")
            emit_kova_call_body(c_fn, c_args, post, meth.ret)
            kova_lines.append("}")
            kova_lines.append("")

        h_lines.append("")

    # Free functions
    for fn in api.functions:
        f_kova = fn.kova_name
        c_fn = f"{prefix}_fn_{f_kova}"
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
        cpp_call = f"{fn.cpp_qual}({', '.join(cpp_arg_exprs(fn.params))})"
        emit_fn_pair(c_fn, c_param_decls(fn.params), fn.params, cpp_call, fn.ret)

        prep, c_args, post = kova_call_prep_args_post(fn.params)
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
        kova_lines.append("    var err_ptr: ?Ptr<u8> = null")
        emit_kova_call_body(c_fn, c_args, post, fn.ret)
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


def copy_if_changed(src: Path, dst: Path) -> bool:
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        if hashlib.sha256(dst.read_bytes()).digest() == hashlib.sha256(src.read_bytes()).digest():
            return False
    shutil.copy2(src, dst)
    return True


def sync_managed_prebuilts(lib_dir: Path, prebuilt_paths: list[Path]) -> None:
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

    current_names: list[str] = []
    seen_names: set[str] = set()
    for lp in prebuilt_paths:
        if lp.name in seen_names:
            raise ValueError(f"duplicate staged library filename: `{lp.name}`")
        seen_names.add(lp.name)
        current_names.append(lp.name)

    lib_dir_real = lib_dir.resolve()
    for old_name in prev_managed:
        if old_name in seen_names:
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
) -> bool:
    obj_dir = out_lib.parent / ("obj_san" if sanitize else "obj")
    obj_dir.mkdir(parents=True, exist_ok=True)

    # Deduplicate resolved sources while keeping deterministic order by relative key
    unique_sources: list[tuple[str, Path]] = []
    seen_src: set[Path] = set()
    for s in cpp_sources:
        sr = s.resolve()
        if sr in seen_src:
            continue
        seen_src.add(sr)
        unique_sources.append((compute_source_key(sr, out_dir, src_root), sr))
    unique_sources.sort(key=lambda item: item[0])

    base_flags = [
        f"-std={std}",
        "-O2",
        "-fPIC",
        f"-ffile-prefix-map={src_root.resolve()}=/kbind_src",
        f"-ffile-prefix-map={out_dir.resolve()}=/kbind_out",
        "-fdebug-compilation-dir=/kbind_build",
    ]
    if sanitize:
        base_flags.extend(["-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"])

    inc_flags: list[str] = []
    for inc in include_dirs:
        inc_flags.extend(["-I", str(inc.resolve())])

    fp_flag_meta = [
        compiler_ver,
        compiler_tgt,
        std,
        "san" if sanitize else "norm",
        *[f for f in base_flags if not f.startswith("-ffile-prefix-map=")],
        *inc_flags,
    ]

    objs: list[Path] = []
    all_deps: set[Path] = set()
    obj_entries: list[str] = []
    any_recompiled = False

    for rel_key, src in unique_sources:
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

        obj_meta = fp_flag_meta + [rel_key]
        cache_hit = False
        cached_deps: list[Path] = []
        if not force and obj.exists() and dep_path.exists() and obj_fp_path.exists():
            cached_deps = parse_depfile(dep_path, base_dir=compile_cwd)
            if cached_deps and all(d.is_file() for d in cached_deps):
                expected_fp = compute_fingerprint("kbind-obj-v2", obj_meta, cached_deps)
                if obj_fp_path.read_text(encoding="utf-8").strip() == expected_fp:
                    cache_hit = True
                    all_deps.update(cached_deps)
                    obj_entries.append(f"{obj.name}:{expected_fp}")

        if not cache_hit:
            cmd = (
                ["clang++"]
                + base_flags
                + inc_flags
                + ["-MMD", "-MF", str(dep_path), "-c", compile_src_arg, "-o", str(obj)]
            )
            proc = subprocess.run(cmd, cwd=compile_cwd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(f"clang++ compile failed for {src}:\n{proc.stderr}")
            new_deps = parse_depfile(dep_path, base_dir=compile_cwd) if dep_path.exists() else [src]
            if src not in new_deps:
                new_deps.append(src)
            obj_fp = compute_fingerprint("kbind-obj-v2", obj_meta, new_deps)
            obj_fp_path.write_text(obj_fp + "\n", encoding="utf-8")
            all_deps.update(new_deps)
            obj_entries.append(f"{obj.name}:{obj_fp}")
            any_recompiled = True

        objs.append(obj)

    lib_fp = compute_fingerprint(
        "kbind-lib-v2",
        fp_flag_meta + [out_lib.name] + sorted(obj_entries),
        sorted(all_deps),
    )
    fp_path = out_lib.parent / f"{out_lib.name}.sha256"
    if not force and not any_recompiled and out_lib.exists() and fp_path.exists():
        if fp_path.read_text(encoding="utf-8").strip() == lib_fp:
            return False

    create_deterministic_archive(out_lib, objs)
    fp_path.write_text(lib_fp + "\n", encoding="utf-8")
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
    parser.add_argument("--cpp-src", action="append", default=[], help="C++ implementation .cpp files to compile into bridge static lib")
    parser.add_argument("--prebuilt-lib", action="append", default=[], help="Path to precompiled C/C++ library (.a/.dylib/.so); staged into out-dir/lib* and linked automatically")
    parser.add_argument("--link-lib", action="append", default=[], help="Extra library name to link via -l<name> (e.g. sqlite3, z)")
    parser.add_argument("--std", default="c++20", help="C++ standard (default: c++20)")
    parser.add_argument("--build", action="store_true", help="Compile static library lib<prefix>_bridge.a (cached via SHA-256)")
    parser.add_argument("--sanitize", action="store_true", help="Compile static library with ASan+UBSan for `kova test --sanitize`")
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
    out_dir = Path(args.out_dir).resolve()
    pkg_name = args.name
    prefix = args.prefix or f"{pkg_name}_cpp"
    include_dirs = [header.parent] + [Path(d).resolve() for d in args.include_dir]
    user_cpp_sources = [Path(s).resolve() for s in args.cpp_src]

    src_roots = [str(header.parent)] + [str(s.parent) for s in user_cpp_sources]
    src_root = Path(os.path.commonpath(src_roots)).resolve()

    prebuilt_paths = [Path(p).resolve() for p in args.prebuilt_lib]
    link_libs: list[str] = [f"{prefix}_bridge"]
    for lp in prebuilt_paths:
        if not lp.is_file():
            raise FileNotFoundError(f"prebuilt library not found: {lp}")
        lname = infer_lib_name(lp)
        if lname not in link_libs:
            link_libs.append(lname)
    for lname in args.link_lib:
        if lname not in link_libs:
            link_libs.append(lname)
    if "c++" not in link_libs:
        link_libs.append("c++")

    gen_dir = out_dir / "cpp_gen"
    src_dir = out_dir / "src"
    gen_dir.mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)

    h_path = gen_dir / f"{prefix}_bridge.h"
    cpp_path = gen_dir / f"{prefix}_bridge.cpp"
    kova_path = src_dir / f"{pkg_name}.kova"
    ch_path = out_dir / "c.h"
    toml_path = out_dir / "kova.toml"
    gen_fp_path = gen_dir / ".kbind.sha256"
    gen_dep_path = gen_dir / ".kbind.d"
    default_report_path = gen_dir / f"{prefix}_report.json"

    compiler_ver, compiler_tgt = get_compiler_identity("clang++")
    gen_meta = [
        compiler_ver,
        compiler_tgt,
        pkg_name,
        prefix,
        args.std,
        *[str(d) for d in include_dirs],
        *link_libs,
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
        if cached_hdr_deps and all(d.is_file() for d in cached_hdr_deps):
            expected_gen_fp = compute_fingerprint(
                "kbind-gen-v2",
                gen_meta,
                cached_hdr_deps + [Path(__file__).resolve()],
            )
            if gen_fp_path.read_text(encoding="utf-8").strip() == expected_gen_fp:
                try:
                    report_data = json.loads(default_report_path.read_text(encoding="utf-8"))
                    gen_cached = True
                except (OSError, json.JSONDecodeError):
                    gen_cached = False

    if gen_cached and report_data is not None:
        print_report_summary(report_data, cached=True)
    else:
        api = parse_cpp_header(header, include_dirs, std=args.std, dep_out=gen_dep_path)
        h_text, cpp_text, kova_text, mapped_records = generate_bridge_files(api, pkg_name, prefix)
        report_data = build_report_dict(api, pkg_name, prefix, mapped_records)

        write_if_changed(h_path, h_text)
        write_if_changed(cpp_path, cpp_text)
        write_if_changed(kova_path, kova_text)
        write_if_changed(ch_path, h_text)

        libs_toml = ", ".join(f'"{l}"' for l in link_libs)
        toml_text = f'name = "{pkg_name}"\nversion = "0.1.0"\n\n[c]\nlibs = [{libs_toml}]\n'
        write_if_changed(toml_path, toml_text)

        report_json_text = json.dumps(report_data, indent=2) + "\n"
        write_if_changed(default_report_path, report_json_text)

        hdr_deps = parse_depfile(gen_dep_path) if gen_dep_path.exists() else [header]
        if header not in hdr_deps:
            hdr_deps.append(header)
        gen_fp = compute_fingerprint(
            "kbind-gen-v2",
            gen_meta,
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
        cpp_sources = [cpp_path] + user_cpp_sources
        lib_dir = out_dir / ("lib_san" if args.sanitize else "lib")
        lib_dir.mkdir(parents=True, exist_ok=True)
        sync_managed_prebuilts(lib_dir, prebuilt_paths)
        out_lib = lib_dir / f"lib{prefix}_bridge.a"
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
        )
        if rebuilt:
            print(f"  built {out_lib}")
        else:
            print(f"  cached {out_lib} (SHA-256 unchanged)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
