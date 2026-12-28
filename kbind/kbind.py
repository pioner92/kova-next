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
    c_type: str = ""
    kova_type: str = ""
    enum_cpp: str = ""
    enum_kova: str = ""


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
    name: str
    is_ctor: bool
    is_const: bool
    is_static: bool
    ret: TypeRef
    params: list[ParamInfo] = field(default_factory=list)


@dataclass
class ClassInfo:
    name: str
    cpp_qual: str
    ctors: list[MethodInfo] = field(default_factory=list)
    methods: list[MethodInfo] = field(default_factory=list)


@dataclass
class FreeFnInfo:
    name: str
    cpp_qual: str
    ret: TypeRef
    params: list[ParamInfo] = field(default_factory=list)


@dataclass
class ParsedApi:
    header_rel: str
    enums: list[EnumInfo] = field(default_factory=list)
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FreeFnInfo] = field(default_factory=list)


def to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def clean_qual_type(qt: str) -> str:
    s = qt.strip()
    s = re.sub(r"\s+", " ", s)
    s = s.replace(" &", "&").replace(" *", "*")
    return s


def classify_cpp_type(qual_type: str, enums_by_name: dict[str, EnumInfo]) -> Optional[TypeRef]:
    q = clean_qual_type(qual_type)
    # Strip const / ref for value analysis
    base = q
    if base.startswith("const "):
        base = base[6:].strip()
    if base.endswith("&"):
        base = base[:-1].strip()
    if base.endswith(" const"):
        base = base[:-6].strip()

    if base in ("std::string", "std::basic_string<char>", "std::string_view", "std::basic_string_view<char>"):
        return TypeRef(kind="string", cpp_raw=q, c_type="const uint8_t *", kova_type="String")

    if base in ("std::vector<uint8_t>", "std::vector<unsigned char>"):
        return TypeRef(kind="bytes", cpp_raw=q, c_type="const uint8_t *", kova_type="[]u8")

    if base in PRIMITIVE_MAP:
        ct, kt = PRIMITIVE_MAP[base]
        return TypeRef(kind="void" if kt == "void" else "prim", cpp_raw=q, c_type=ct, kova_type=kt)

    # Check declared enums (with or without namespace prefix)
    short = base.split("::")[-1]
    if base in enums_by_name:
        en = enums_by_name[base]
        return TypeRef(
            kind="enum",
            cpp_raw=q,
            c_type="int32_t",
            kova_type=en.name,
            enum_cpp=en.cpp_qual,
            enum_kova=en.name,
        )
    if short in enums_by_name:
        en = enums_by_name[short]
        return TypeRef(
            kind="enum",
            cpp_raw=q,
            c_type="int32_t",
            kova_type=en.name,
            enum_cpp=en.cpp_qual,
            enum_kova=en.name,
        )
    return None


def extract_return_type_str(fn_qual_type: str) -> str:
    # e.g. "int64_t (const std::string &) const" -> "int64_t"
    idx = fn_qual_type.find("(")
    if idx < 0:
        return fn_qual_type.strip()
    return fn_qual_type[:idx].strip()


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


def parse_cpp_header(header_path: Path, include_dirs: list[Path], std: str = "c++20") -> ParsedApi:
    cmd = [
        "clang++",
        "-x",
        "c++",
        f"-std={std}",
        "-Xclang",
        "-ast-dump=json",
        "-fsyntax-only",
    ]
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

    walk_enums(ast.get("inner", []), [], None)

    # Pass 2: collect classes and free functions from target header
    def parse_params(node: dict[str, Any]) -> Optional[list[ParamInfo]]:
        params: list[ParamInfo] = []
        idx = 0
        for child in node.get("inner", []):
            if child.get("kind") == "ParmVarDecl":
                pname = child.get("name") or f"arg{idx}"
                qt = child.get("type", {}).get("qualType", "")
                ty = classify_cpp_type(qt, enums_by_name)
                if ty is None or ty.kind == "void":
                    return None
                params.append(ParamInfo(name=to_snake(pname), ty=ty))
                idx += 1
        return params

    def walk_decls(nodes: list[dict[str, Any]], ns: list[str], cur_file: Optional[str]) -> None:
        f = cur_file
        for n in nodes:
            f = resolve_node_file(n, f)
            kind = n.get("kind")
            if kind == "NamespaceDecl":
                name = n.get("name", "")
                walk_decls(n.get("inner", []), ns + ([name] if name else []), f)
            elif kind == "CXXRecordDecl" and is_target_file(f):
                if n.get("isImplicit") or not n.get("completeDefinition"):
                    continue
                cname = n.get("name")
                if not cname:
                    continue
                cpp_qual = "::".join(ns + [cname])
                cls = ClassInfo(name=cname, cpp_qual=cpp_qual)
                access = "public" if n.get("tagUsed") == "struct" else "private"
                seen_methods: dict[str, int] = {}
                for m in n.get("inner", []):
                    mk = m.get("kind")
                    if mk == "AccessSpecDecl":
                        access = m.get("access", access)
                        continue
                    if access != "public" or m.get("isImplicit") or m.get("deleted"):
                        continue
                    if mk == "CXXConstructorDecl":
                        params = parse_params(m)
                        if params is None:
                            continue
                        cls.ctors.append(
                            MethodInfo(
                                name="new" if len(cls.ctors) == 0 else f"new_{len(cls.ctors)}",
                                is_ctor=True,
                                is_const=False,
                                is_static=True,
                                ret=TypeRef(kind="void", cpp_raw="void", c_type="void", kova_type="void"),
                                params=params,
                            )
                        )
                    elif mk == "CXXMethodDecl":
                        mname = m.get("name", "")
                        if not mname or mname.startswith("operator"):
                            continue
                        fqt = m.get("type", {}).get("qualType", "")
                        ret_str = extract_return_type_str(fqt)
                        ret_ty = classify_cpp_type(ret_str, enums_by_name)
                        if ret_ty is None:
                            continue
                        params = parse_params(m)
                        if params is None:
                            continue
                        is_const = fqt.rstrip().endswith("const")
                        is_static = m.get("storageClass") == "static"
                        kname = to_snake(mname)
                        count = seen_methods.get(kname, 0)
                        seen_methods[kname] = count + 1
                        if count > 0:
                            kname = f"{kname}_{count + 1}"
                        cls.methods.append(
                            MethodInfo(
                                name=kname if count > 0 else mname,
                                is_ctor=False,
                                is_const=is_const,
                                is_static=is_static,
                                ret=ret_ty,
                                params=params,
                            )
                        )
                if cls.ctors or cls.methods:
                    api.classes.append(cls)
            elif kind == "FunctionDecl" and is_target_file(f):
                if n.get("isImplicit") or n.get("storageClass") == "static":
                    continue
                fname = n.get("name", "")
                if not fname or fname.startswith("operator"):
                    continue
                fqt = n.get("type", {}).get("qualType", "")
                ret_str = extract_return_type_str(fqt)
                ret_ty = classify_cpp_type(ret_str, enums_by_name)
                if ret_ty is None:
                    continue
                params = parse_params(n)
                if params is None:
                    continue
                api.functions.append(
                    FreeFnInfo(
                        name=fname,
                        cpp_qual="::".join(ns + [fname]),
                        ret=ret_ty,
                        params=params,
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
        else:
            out.append(f"{p.ty.c_type} {p.name}")
    return out


def cpp_arg_exprs(params: list[ParamInfo]) -> list[str]:
    out: list[str] = []
    for p in params:
        if p.ty.kind == "string":
            out.append(
                f"({p.name}_len == 0 ? std::string() : std::string(reinterpret_cast<const char *>({p.name}_ptr), {p.name}_len))"
            )
        elif p.ty.kind == "bytes":
            out.append(
                f"({p.name}_len == 0 ? std::vector<uint8_t>() : std::vector<uint8_t>({p.name}_ptr, {p.name}_ptr + {p.name}_len))"
            )
        elif p.ty.kind == "enum":
            out.append(f"static_cast<{p.ty.enum_cpp}>({p.name})")
        else:
            out.append(p.name)
    return out


def generate_bridge_files(api: ParsedApi, pkg_name: str, prefix: str) -> tuple[str, str, str]:
    if prefix.startswith("kova_"):
        raise ValueError("C prefix must not start with `kova_` (reserved by Kova runtime)")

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
        "#include <string>",
        "#include <vector>",
        "",
        "namespace {",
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

    kova_lines: list[str] = [
        f"//! Auto-generated Kova bindings for `{api.header_rel}` via `kbind`.",
        "",
        "import c",
        "import std",
        "import std::ptr",
        "",
        "pub struct CppError implements std::Error {",
        "    pub message: String,",
        "}",
        "",
        "//@ effects c",
        "#c(never_blocks)",
        "fn take_cpp_string(raw: ?Ptr<u8>) String {",
        "    if raw == null {",
        '        return ""',
        "    }",
        "    let s: ?String = ptr::read_string(raw)",
        f"    c::{prefix}_free_buf(raw)",
        "    if s == null {",
        '        return ""',
        "    }",
        "    return s",
        "}",
        "",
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
        "//@ effects c",
        "#c(never_blocks)",
        "fn take_cpp_err(raw: ?Ptr<u8>) CppError {",
        "    let msg: String = take_cpp_string(raw)",
        "    if msg.len() == 0 {",
        '        return CppError{ message: "C++ exception" }',
        "    }",
        "    return CppError{ message: own msg }",
        "}",
        "",
    ]

    # Enums
    for en in api.enums:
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
            parts.append(f"{p.name}: {p.ty.kova_type}")
        return ", ".join(parts)

    def kova_call_prep_and_args(params: list[ParamInfo]) -> tuple[list[str], list[str]]:
        prep: list[str] = []
        args: list[str] = []
        for p in params:
            if p.ty.kind == "string":
                prep.append(f"    let __{p.name}_b: []u8 = {p.name}.bytes()")
                args.append(f"__{p.name}_b")
                args.append(f"__{p.name}_b.len()")
            elif p.ty.kind == "bytes":
                args.append(p.name)
                args.append(f"{p.name}.len()")
            elif p.ty.kind == "enum":
                args.append(f"{p.name}.to_c_tag()")
            else:
                args.append(p.name)
        return prep, args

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
            c_fn = f"{prefix}_{cls_snake}_{ctor.name}"
            emit_fn_pair(
                c_fn,
                c_param_decls(ctor.params),
                ", ".join(cpp_arg_exprs(ctor.params)),
                ctor.ret,
                is_ctor_class=(handle_c, cls.cpp_qual),
            )
            prep, c_args = kova_call_prep_and_args(ctor.params)
            kova_lines.append("//@ effects c")
            kova_lines.append("#c(thread_bound)")
            kova_lines.append(
                f"pub fn {cls.name}.{ctor.name}({kova_param_list(ctor.params)}) {cls.name}!CppError {{"
            )
            kova_lines.extend(prep)
            kova_lines.append(f"    var raw: ?Ptr<c::{handle_c}> = null")
            kova_lines.append("    var err_ptr: ?Ptr<u8> = null")
            call_args = c_args + ["mut raw", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append("    if rc != 0 || raw == null {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append(f"    return {cls.name}{{ raw: raw }}")
            kova_lines.append("}")
            kova_lines.append("")

        # Methods
        for meth in cls.methods:
            m_snake = to_snake(meth.name)
            c_fn = f"{prefix}_{cls_snake}_{m_snake}"
            if meth.is_static:
                c_params = c_param_decls(meth.params)
                cpp_call = f"{cls.cpp_qual}::{meth.name}({', '.join(cpp_arg_exprs(meth.params))})"
            else:
                self_decl = f"const {handle_c} *self" if meth.is_const else f"{handle_c} *self"
                c_params = [self_decl] + c_param_decls(meth.params)
                cast_cls = f"const {cls.cpp_qual} *" if meth.is_const else f"{cls.cpp_qual} *"
                cpp_call = f"reinterpret_cast<{cast_cls}>(self)->{meth.name}({', '.join(cpp_arg_exprs(meth.params))})"

            emit_fn_pair(c_fn, c_params, cpp_call, meth.ret)

            prep, c_args = kova_call_prep_and_args(meth.params)
            kova_lines.append("//@ effects c")
            kova_lines.append("#c(thread_bound)")
            ret_s = kova_ret_type_str(meth.ret)
            if meth.is_static:
                kova_lines.append(f"pub fn {cls.name}.{m_snake}({kova_param_list(meth.params)}) {ret_s} {{")
            elif meth.is_const:
                kova_lines.append(f"pub fn (self: {cls.name}).{m_snake}({kova_param_list(meth.params)}) {ret_s} {{")
            else:
                kova_lines.append(f"pub fn (self: mut {cls.name})->{m_snake}({kova_param_list(meth.params)}) {ret_s} {{")

            if not meth.is_static:
                kova_lines.append("    if self.raw == null {")
                kova_lines.append('        return CppError{ message: "use of closed C++ handle" }')
                kova_lines.append("    }")
                c_args = ["self.raw"] + c_args
            kova_lines.extend(prep)
            kova_lines.append("    var err_ptr: ?Ptr<u8> = null")

            if meth.ret.kind == "void":
                call_args = c_args + ["mut err_ptr"]
                kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
                kova_lines.append("    if rc != 0 {")
                kova_lines.append("        return take_cpp_err(err_ptr)")
                kova_lines.append("    }")
            elif meth.ret.kind == "prim":
                kova_lines.append(f"    var out_val: {meth.ret.kova_type} = {kova_zero_val(meth.ret)}")
                call_args = c_args + ["mut out_val", "mut err_ptr"]
                kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
                kova_lines.append("    if rc != 0 {")
                kova_lines.append("        return take_cpp_err(err_ptr)")
                kova_lines.append("    }")
                kova_lines.append("    return out_val")
            elif meth.ret.kind == "enum":
                kova_lines.append("    var out_val: i32 = 0")
                call_args = c_args + ["mut out_val", "mut err_ptr"]
                kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
                kova_lines.append("    if rc != 0 {")
                kova_lines.append("        return take_cpp_err(err_ptr)")
                kova_lines.append("    }")
                kova_lines.append(f"    return {meth.ret.enum_kova}.from_c_tag(out_val)")
            elif meth.ret.kind == "string":
                kova_lines.append("    var out_ptr: ?Ptr<u8> = null")
                kova_lines.append("    var out_len: usize = 0")
                call_args = c_args + ["mut out_ptr", "mut out_len", "mut err_ptr"]
                kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
                kova_lines.append("    if rc != 0 {")
                kova_lines.append("        if out_ptr != null {")
                kova_lines.append(f"            c::{prefix}_free_buf(out_ptr)")
                kova_lines.append("        }")
                kova_lines.append("        return take_cpp_err(err_ptr)")
                kova_lines.append("    }")
                kova_lines.append("    if out_len == 0 && out_ptr == null {")
                kova_lines.append('        return ""')
                kova_lines.append("    }")
                kova_lines.append("    return take_cpp_string(out_ptr)")
            elif meth.ret.kind == "bytes":
                kova_lines.append("    var out_ptr: ?Ptr<u8> = null")
                kova_lines.append("    var out_len: usize = 0")
                call_args = c_args + ["mut out_ptr", "mut out_len", "mut err_ptr"]
                kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
                kova_lines.append("    if rc != 0 {")
                kova_lines.append("        if out_ptr != null {")
                kova_lines.append(f"            c::{prefix}_free_buf(out_ptr)")
                kova_lines.append("        }")
                kova_lines.append("        return take_cpp_err(err_ptr)")
                kova_lines.append("    }")
                kova_lines.append("    return take_cpp_bytes(out_ptr, out_len)")

            kova_lines.append("}")
            kova_lines.append("")

        h_lines.append("")

    # Free functions
    for fn in api.functions:
        f_snake = to_snake(fn.name)
        c_fn = f"{prefix}_fn_{f_snake}"
        cpp_call = f"{fn.cpp_qual}({', '.join(cpp_arg_exprs(fn.params))})"
        emit_fn_pair(c_fn, c_param_decls(fn.params), cpp_call, fn.ret)

        prep, c_args = kova_call_prep_and_args(fn.params)
        kova_lines.append("//@ effects c")
        kova_lines.append("#c(thread_bound)")
        ret_s = kova_ret_type_str(fn.ret)
        kova_lines.append(f"pub fn {f_snake}({kova_param_list(fn.params)}) {ret_s} {{")
        kova_lines.extend(prep)
        kova_lines.append("    var err_ptr: ?Ptr<u8> = null")
        if fn.ret.kind == "void":
            call_args = c_args + ["mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
        elif fn.ret.kind == "prim":
            kova_lines.append(f"    var out_val: {fn.ret.kova_type} = {kova_zero_val(fn.ret)}")
            call_args = c_args + ["mut out_val", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append("    return out_val")
        elif fn.ret.kind == "enum":
            kova_lines.append("    var out_val: i32 = 0")
            call_args = c_args + ["mut out_val", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append(f"    return {fn.ret.enum_kova}.from_c_tag(out_val)")
        elif fn.ret.kind == "string":
            kova_lines.append("    var out_ptr: ?Ptr<u8> = null")
            kova_lines.append("    var out_len: usize = 0")
            call_args = c_args + ["mut out_ptr", "mut out_len", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        if out_ptr != null {")
            kova_lines.append(f"            c::{prefix}_free_buf(out_ptr)")
            kova_lines.append("        }")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append("    if out_len == 0 && out_ptr == null {")
            kova_lines.append('        return ""')
            kova_lines.append("    }")
            kova_lines.append("    return take_cpp_string(out_ptr)")
        elif fn.ret.kind == "bytes":
            kova_lines.append("    var out_ptr: ?Ptr<u8> = null")
            kova_lines.append("    var out_len: usize = 0")
            call_args = c_args + ["mut out_ptr", "mut out_len", "mut err_ptr"]
            kova_lines.append(f"    let rc: i32 = c::{c_fn}({', '.join(call_args)})")
            kova_lines.append("    if rc != 0 {")
            kova_lines.append("        if out_ptr != null {")
            kova_lines.append(f"            c::{prefix}_free_buf(out_ptr)")
            kova_lines.append("        }")
            kova_lines.append("        return take_cpp_err(err_ptr)")
            kova_lines.append("    }")
            kova_lines.append("    return take_cpp_bytes(out_ptr, out_len)")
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

    return "\n".join(h_lines), "\n".join(cpp_lines), "\n".join(kova_lines)


LOCAL_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.MULTILINE)


def collect_local_headers(seed_files: list[Path], include_dirs: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    queue: list[Path] = [p.resolve() for p in seed_files if p.exists()]
    while queue:
        cur = queue.pop()
        if cur in seen:
            continue
        seen.add(cur)
        try:
            text = cur.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        search_dirs = [cur.parent] + include_dirs
        for inc_name in LOCAL_INCLUDE_RE.findall(text):
            for d in search_dirs:
                cand = (d / inc_name).resolve()
                if cand.is_file() and cand not in seen:
                    queue.append(cand)
                    break
    return sorted(seen)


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
    path.write_text(text, encoding="utf-8")
    return True


def copy_if_changed(src: Path, dst: Path) -> bool:
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        if hashlib.sha256(dst.read_bytes()).digest() == hashlib.sha256(src.read_bytes()).digest():
            return False
    shutil.copy2(src, dst)
    return True


def build_static_lib(
    cpp_sources: list[Path],
    include_dirs: list[Path],
    out_lib: Path,
    std: str = "c++20",
    sanitize: bool = False,
    force: bool = False,
) -> bool:
    all_deps = collect_local_headers(cpp_sources, include_dirs)
    lib_fp = compute_fingerprint(
        "kbind-lib-v1",
        [std, "san" if sanitize else "norm", str(out_lib.name)],
        all_deps,
    )
    fp_path = out_lib.parent / f"{out_lib.name}.sha256"
    if not force and out_lib.exists() and fp_path.exists():
        if fp_path.read_text(encoding="utf-8").strip() == lib_fp:
            return False

    obj_dir = out_lib.parent / ("obj_san" if sanitize else "obj")
    obj_dir.mkdir(parents=True, exist_ok=True)
    objs: list[Path] = []
    for src in cpp_sources:
        obj = obj_dir / (src.stem + ".o")
        obj_fp_path = obj_dir / (src.stem + ".o.sha256")
        src_deps = collect_local_headers([src], include_dirs)
        obj_fp = compute_fingerprint(
            "kbind-obj-v1",
            [std, "san" if sanitize else "norm"],
            src_deps,
        )
        if not force and obj.exists() and obj_fp_path.exists():
            if obj_fp_path.read_text(encoding="utf-8").strip() == obj_fp:
                objs.append(obj)
                continue

        cmd = ["clang++", f"-std={std}", "-O2", "-fPIC", "-c", str(src), "-o", str(obj)]
        if sanitize:
            cmd.extend(["-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"])
        for inc in include_dirs:
            cmd.extend(["-I", str(inc)])
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"clang++ compile failed for {src}:\n{proc.stderr}")
        obj_fp_path.write_text(obj_fp + "\n", encoding="utf-8")
        objs.append(obj)

    if out_lib.exists():
        out_lib.unlink()
    ar_cmd = ["ar", "rcs", str(out_lib)] + [str(o) for o in objs]
    proc = subprocess.run(ar_cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ar failed:\n{proc.stderr}")
    fp_path.write_text(lib_fp + "\n", encoding="utf-8")
    return True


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
    args = parser.parse_args(argv)

    header = Path(args.header).resolve()
    out_dir = Path(args.out_dir).resolve()
    pkg_name = args.name
    prefix = args.prefix or f"{pkg_name}_cpp"
    include_dirs = [header.parent] + [Path(d).resolve() for d in args.include_dir]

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

    header_deps = collect_local_headers([header], include_dirs) + [Path(__file__).resolve()]
    gen_fp = compute_fingerprint(
        "kbind-gen-v1",
        [pkg_name, prefix, args.std] + link_libs,
        header_deps,
    )

    gen_cached = (
        not args.force
        and gen_fp_path.exists()
        and gen_fp_path.read_text(encoding="utf-8").strip() == gen_fp
        and h_path.exists()
        and cpp_path.exists()
        and kova_path.exists()
        and ch_path.exists()
        and toml_path.exists()
    )

    if gen_cached:
        print(f"kbind: cached bindings for {header.name} (SHA-256 unchanged)")
    else:
        api = parse_cpp_header(header, include_dirs, std=args.std)
        h_text, cpp_text, kova_text = generate_bridge_files(api, pkg_name, prefix)

        write_if_changed(h_path, h_text)
        write_if_changed(cpp_path, cpp_text)
        write_if_changed(kova_path, kova_text)
        write_if_changed(ch_path, h_text)

        libs_toml = ", ".join(f'"{l}"' for l in link_libs)
        toml_text = f'name = "{pkg_name}"\nversion = "0.1.0"\n\n[c]\nlibs = [{libs_toml}]\n'
        write_if_changed(toml_path, toml_text)
        gen_fp_path.write_text(gen_fp + "\n", encoding="utf-8")

        print(
            f"kbind: parsed {header.name} -> "
            f"{len(api.enums)} enum(s), {len(api.classes)} class(es), {len(api.functions)} free fn(s)"
        )
        print(f"  wrote {h_path}")
        print(f"  wrote {cpp_path}")
        print(f"  wrote {kova_path}")

    if args.build:
        cpp_sources = [cpp_path] + [Path(s).resolve() for s in args.cpp_src]
        lib_dir = out_dir / ("lib_san" if args.sanitize else "lib")
        lib_dir.mkdir(parents=True, exist_ok=True)
        for lp in prebuilt_paths:
            staged = lib_dir / lp.name
            if copy_if_changed(lp, staged):
                print(f"  staged prebuilt {staged}")
        out_lib = lib_dir / f"lib{prefix}_bridge.a"
        rebuilt = build_static_lib(
            cpp_sources,
            include_dirs + [gen_dir],
            out_lib,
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
