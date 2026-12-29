#!/usr/bin/env python3
"""Conservative Test Impact Analysis (TIA) for Kova packages.

Static, zero-dependency Python analyzer designed to complement `kprove --affected`:
- Reads `kova.toml` (including transitive `[deps]` path dependencies) and parses
  all `src/**/*.kova` and `src/**/*.test.kova` files.
- Strips comments and accurately lexes normal, fenced (`\"\"\"`), raw (`r\"...\"`),
  and interpolated (`${...}`) string literals so references inside interpolations
  are never missed while comments and plain strings never pollute the graph.
- Propagates changes across symbols (`fn`, methods, `static_method`, `iterator`,
  `struct`, `enum`, `const`, `type`) and across path dependencies to a true
  worklist fixpoint with no arbitrary hop cap.
- Enforces strict conservative fallback (selecting ALL tests with a non-null
  `fallback_reason`) whenever manifest/C/native/deleted/unknown files change or
  a changed file introduces untracked edges (`#c(...)`, `import c`, `c::`,
  `export c`, `export js`, function pointers/closures, interfaces, `unsafe`, or
  parse ambiguity).
- Supports `--run`, `--sanitize`, `--release`, `--no-cache`, `--json`,
  `--changed-from-git [<base-ref>]`, and `--verify-oracle`.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib
except ImportError:  # pragma: no cover - Python 3.11+ has stdlib tomllib
    tomllib = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Constants & Language Tables
# ---------------------------------------------------------------------------

# Compact integer token kinds for fast tuple-based lexing: (kind, text, extra)
# For TK_STRING, `extra` is `(decoded_str, interp_tokens_or_None)`; else `None`.
TK_IDENT = 0
TK_STRING = 1
TK_CHAR = 2
TK_NUM = 3
TK_OP = 4
TK_NEWLINE = 5

Tok = tuple[int, str, Any]

KOVA_KEYWORDS = frozenset(
    {
        "fn",
        "let",
        "var",
        "const",
        "struct",
        "enum",
        "interface",
        "implements",
        "extends",
        "import",
        "pub",
        "export",
        "packed",
        "indirect",
        "unsafe",
        "test",
        "if",
        "else",
        "match",
        "for",
        "in",
        "break",
        "continue",
        "return",
        "try",
        "lock",
        "as",
        "become",
        "unreachable",
        "mut",
        "own",
        "null",
        "true",
        "false",
        "Self",
        "panic",
        "debug_print",
        "taskgroup",
        "spawn",
        "hold",
        "iterator",
        "yield",
        "type",
        "panics",
    }
)

KOVA_PRIMITIVE_TYPES = frozenset(
    {
        "u8",
        "u16",
        "u32",
        "u64",
        "usize",
        "i8",
        "i16",
        "i32",
        "i64",
        "isize",
        "f32",
        "f64",
        "bool",
        "String",
        "List",
        "Map",
        "Set",
        "Ptr",
        "AnyPtr",
        "Slice",
    }
)

# Built-in compiler-supported value/protocol traits that do not introduce open
# dynamic dispatch tables on their own.
SAFE_BUILTIN_INTERFACES = frozenset(
    {
        "std::Equality",
        "std::Error",
        "std::Order",
        "std::Hash",
        "std::Format",
        "std::Cleanup",
        "std::Serialize",
        "std::Deserialize",
        "std::Clone",
        "std::Default",
        "std::Copy",
        "std::Display",
        "Equality",
        "Error",
        "Order",
        "Hash",
        "Format",
        "Cleanup",
        "Serialize",
        "Deserialize",
        "Clone",
        "Default",
        "Copy",
        "Display",
    }
)

# Protocol methods that the compiler may invoke implicitly (e.g. drop, `==`, `<`,
# hashing, interpolation formatting, iteration) without an explicit `.name()` call.
# Changing any of these marks the receiver type itself as dirty.
IMPLICIT_PROTOCOL_METHODS = frozenset(
    {
        "cleanup",
        "equal",
        "compare",
        "hash",
        "format",
        "fmt",
        "next",
        "iter",
        "message",
        "error_message",
        "serialize",
        "deserialize",
        "clone",
    }
)

FALLBACK_FILENAMES = frozenset({"kova.toml", "kova.lock", "c.h"})
FALLBACK_EXTENSIONS = frozenset(
    {
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".cxx",
        ".hpp",
        ".hh",
        ".s",
        ".S",
        ".a",
        ".dylib",
        ".so",
        ".o",
        ".lib",
        ".dll",
        ".js",
    }
)

CONTINUATION_OPS = frozenset(
    {
        "=",
        "+",
        "-",
        "*",
        "/",
        "%",
        "&&",
        "||",
        "|",
        "&",
        "^",
        "<<",
        ",",
        ".",
        "->",
        "::",
    }
)

MODIFIER_WORDS = frozenset({"pub", "export", "packed", "unsafe", "indirect"})

# Master compiled regex for C-speed scanning of Kova tokens.
# Ordinary single-line strings without `${` interpolation are lexed directly in C;
# fenced (`"""`) or interpolated (`${...}`) strings fall through to `_scan_normal_string`.
_LEX_RE = re.compile(
    r"(?:[ \t\r]+|//[^\n]*)*"
    r"(?:"
    r"(?P<NL>\n)"
    r"|(?P<RAW>r#*(?=\"))"
    r"|(?P<IDENT>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<PLAINSTR>\"(?!\"\")(?:[^\"\\\n$]|\\[^\n]|\$(?!\{))*\")"
    r"|(?P<STR>\")"
    r"|(?P<NUM>[0-9][A-Za-z0-9_]*(?:\.[0-9][A-Za-z0-9_]*)?(?:[eE][+-][0-9][A-Za-z0-9_]*)?)"
    r"|(?P<CHAR>'(?:\\[^\n]|[^'\\\n])*')"
    r"|(?P<BADCHAR>')"
    r"|(?P<OP>\.\.<|\.\.=|\.\.\.|<<=|>>=|\+%=|-%=|\*%=|::|->|=>|==|!=|<=|>=|&&|\|\||<<|\+=|-=|\*=|/=|%=|&=|\|=|\^=|\+\+|--|\*\*|\+%|-%|\*%|\.\.|.)"
    r")",
)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class DeclNode:
    uid: int
    pkg_id: str
    pkg_name: str
    module_key: tuple[str, str]  # (pkg_id, canonical_module_path)
    file_abs: str
    file_rel: str
    kind: str  # fn, method, static_method, iterator, struct, enum, const, type, interface, test
    name: str
    is_pub: bool
    receiver_type: str | None = None
    method_name: str | None = None
    implements_ifaces: list[str] = field(default_factory=list)
    tokens: list[Tok] = field(default_factory=list)


@dataclass(slots=True)
class FileInfo:
    pkg_id: str
    pkg_name: str
    module_key: tuple[str, str]
    rel_path: str
    abs_path: str
    is_test: bool
    imports: dict[str, str] = field(default_factory=dict)  # local_alias -> raw import path
    decls: list[DeclNode] = field(default_factory=list)
    untracked_reasons: set[str] = field(default_factory=set)
    parse_error: str | None = None


@dataclass(slots=True)
class PackageInfo:
    pkg_id: str  # canonical realpath string
    name: str
    dir_path: Path
    manifest_path: Path
    dep_aliases: dict[str, str] = field(default_factory=dict)  # dep_key -> dep_pkg_id
    external_deps: set[str] = field(default_factory=set)
    c_sources: list[Path] = field(default_factory=list)
    files: list[FileInfo] = field(default_factory=list)
    dep_test_files: set[str] = field(default_factory=set)


@dataclass(slots=True)
class TestItem:
    file: str
    name: str
    uid: int

    def to_dict(self) -> dict[str, str]:
        return {"file": self.file, "name": self.name}


# ---------------------------------------------------------------------------
# Minimal TOML Loader (stdlib tomllib + safe fallback)
# ---------------------------------------------------------------------------


def load_toml(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    if tomllib is not None:
        return tomllib.loads(raw.decode("utf-8"))
    data: dict[str, Any] = {}
    section: str | None = None
    for raw_line in raw.decode("utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            data.setdefault(section, {})
            continue
        if "=" not in line:
            continue
        k, v = [p.strip() for p in line.split("=", 1)]
        target = data[section] if section else data
        if v.startswith('"') and v.endswith('"'):
            target[k] = v[1:-1]
        elif v.startswith("{") and v.endswith("}"):
            tbl: dict[str, str] = {}
            for pair in v[1:-1].split(","):
                if "=" in pair:
                    pk, pv = [x.strip() for x in pair.split("=", 1)]
                    tbl[pk] = pv.strip('"')
            target[k] = tbl
        elif v.startswith("[") and v.endswith("]"):
            items = [x.strip().strip('"') for x in v[1:-1].split(",") if x.strip()]
            target[k] = items
    return data


# ---------------------------------------------------------------------------
# Fast Kova Lexer (C-speed regex + exact string & `${...}` scanner)
# ---------------------------------------------------------------------------


def _is_ident_char(ch: str) -> bool:
    return ch == "_" or ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ("0" <= ch <= "9")


def _decode_escapes(body: str) -> str:
    if "\\" not in body:
        return body
    out: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch != "\\" or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        nxt = body[i + 1]
        if nxt == "n":
            out.append("\n")
            i += 2
        elif nxt == "r":
            out.append("\r")
            i += 2
        elif nxt == "t":
            out.append("\t")
            i += 2
        elif nxt == "\\":
            out.append("\\")
            i += 2
        elif nxt == '"':
            out.append('"')
            i += 2
        elif nxt == "'":
            out.append("'")
            i += 2
        elif nxt == "$":
            out.append("$")
            i += 2
        elif nxt == "0":
            out.append("\0")
            i += 2
        elif nxt == "x" and i + 3 < n:
            try:
                out.append(chr(int(body[i + 2 : i + 4], 16)))
                i += 4
            except ValueError:
                out.append(nxt)
                i += 2
        elif nxt == "u" and i + 2 < n and body[i + 2] == "{":
            close = body.find("}", i + 3)
            if close != -1:
                try:
                    out.append(chr(int(body[i + 3 : close], 16)))
                    i = close + 1
                    continue
                except ValueError:
                    pass
            out.append(nxt)
            i += 2
        else:
            out.append(nxt)
            i += 2
    return "".join(out)


def _decode_fenced_body(body: str) -> str:
    if "\n" not in body:
        return _decode_escapes(body)
    text = body
    if text.startswith("\r\n"):
        text = text[2:]
    elif text.startswith("\n"):
        text = text[1:]
    lines = text.split("\n")
    if lines and lines[-1].strip(" \t\r") == "":
        indent = lines[-1]
        lines = lines[:-1]
        dedented = [ln[len(indent) :] if ln.startswith(indent) else ln for ln in lines]
        return _decode_escapes("\n".join(dedented))
    return _decode_escapes(text)


def _try_scan_raw_string(text: str, pos: int) -> tuple[int, str] | None:
    """If a Kova raw string starts at `pos`, return `(end_pos, raw_body)`."""
    n = len(text)
    if pos >= n or text[pos] != "r":
        return None
    if pos > 0 and _is_ident_char(text[pos - 1]):
        return None
    q = pos + 1
    while q < n and text[q] == "#":
        q += 1
    if q >= n or text[q] != '"':
        return None
    hashes = q - pos - 1
    quotes = 3 if text.startswith('"""', q) else 1
    body_start = q + quotes
    closing = ('"' * quotes) + ("#" * hashes)
    if quotes == 1:
        nl = text.find("\n", body_start)
        end_idx = text.find(closing, body_start, nl if nl != -1 else n)
    else:
        end_idx = text.find(closing, body_start)
    if end_idx == -1:
        return (-1, "")
    return (end_idx + len(closing), text[body_start:end_idx])


def _scan_interp_expr(text: str, start: int) -> tuple[int, str] | None:
    """Scan inside `${...}` starting right after `${`."""
    n = len(text)
    i = start
    depth = 0
    expr_end: int | None = None
    while i < n:
        ch = text[i]
        if ch == "\n":
            return None
        if ch == "\\":
            i += 2 if (i + 1 < n and text[i + 1] != "\n") else 1
            continue
        if ch == "r":
            raw = _try_scan_raw_string(text, i)
            if raw is not None:
                if raw[0] < 0:
                    return None
                i = raw[0]
                continue
        if ch == '"':
            fence = 3 if text.startswith('"""', i) else 1
            if fence == 3:
                while i + fence < n and text[i + fence] == '"':
                    fence += 1
            end_s, _, _ = _scan_normal_string(text, i, fence)
            if end_s < 0:
                return None
            i = end_s
            continue
        if ch == "'":
            i += 1
            while i < n and text[i] != "'" and text[i] != "\n":
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                else:
                    i += 1
            if i < n and text[i] == "'":
                i += 1
            continue
        if ch in "{([":
            depth += 1
            i += 1
            continue
        if ch in ")]":
            if depth > 0:
                depth -= 1
            i += 1
            continue
        if ch == "}":
            if depth == 0:
                actual_end = expr_end if expr_end is not None else i
                return (i, text[start:actual_end])
            depth -= 1
            i += 1
            continue
        if ch == ":":
            if i + 1 < n and text[i + 1] == ":":
                i += 2
                continue
            if depth == 0:
                if expr_end is None:
                    expr_end = i
                i += 1
                while i < n and text[i] != "\n" and text[i] != "}":
                    i += 1
                continue
        i += 1
    return None


_STR_SPECIAL_1 = re.compile(r'["\\\n]|\$\{')
_STR_SPECIAL_FENCE = re.compile(r'["\\]|\$\{')


def _scan_normal_string(
    text: str, start: int, fence: int
) -> tuple[int, str, list[str]]:
    """Fast regex-accelerated scan of normal (`\"...\"`) or fenced (`\"\"\"...\"\"\"`) strings."""
    n = len(text)
    body_start = start + fence
    i = body_start
    interps: list[str] = []
    pat = _STR_SPECIAL_1 if fence == 1 else _STR_SPECIAL_FENCE

    while i < n:
        m = pat.search(text, i)
        if m is None:
            return (-1, "", [])
        pos = m.start()
        ch = text[pos]
        if ch == "\n":
            return (-1, "", [])
        if ch == "\\":
            i = pos + (2 if (pos + 1 < n and text[pos + 1] != "\n") else 1)
            continue
        if ch == "$":
            scanned = _scan_interp_expr(text, pos + 2)
            if scanned is None:
                return (-1, "", [])
            close_idx, expr_src = scanned
            interps.append(expr_src)
            i = close_idx + 1
            continue
        # ch == '"'
        if fence == 1:
            return (pos + 1, text[body_start:pos], interps)
        run = 1
        while pos + run < n and text[pos + run] == '"':
            run += 1
        if run >= fence:
            return (pos + run, text[body_start:pos], interps)
        i = pos + run
    return (-1, "", [])


def tokenize_kova(text: str) -> tuple[list[Tok], str | None]:
    """Tokenize Kova source text, stripping `//` comments and preserving `${...}`."""
    tokens: list[Tok] = []
    append = tokens.append
    n = len(text)
    pos = 0
    lex_match = _LEX_RE.match

    while pos < n:
        m = lex_match(text, pos)
        if m is None:
            # Only trailing whitespace/comments remain at EOF
            break
        kind_name = m.lastgroup
        end = m.end()

        if kind_name == "IDENT":
            append((TK_IDENT, m.group(3), None))
            pos = end
            continue
        if kind_name == "OP":
            append((TK_OP, m.group(9), None))
            pos = end
            continue
        if kind_name == "NL":
            append((TK_NEWLINE, "\n", None))
            pos = end
            continue
        if kind_name == "PLAINSTR":
            raw_tok = m.group(4)
            append((TK_STRING, raw_tok, (_decode_escapes(raw_tok[1:-1]), None)))
            pos = end
            continue
        if kind_name == "NUM":
            append((TK_NUM, m.group(6), None))
            pos = end
            continue
        if kind_name == "CHAR":
            append((TK_CHAR, m.group(7), None))
            pos = end
            continue
        if kind_name == "STR":
            str_pos = m.start(5)
            fence = 1
            if text.startswith('"""', str_pos):
                fence = 3
                while str_pos + fence < n and text[str_pos + fence] == '"':
                    fence += 1
            end_pos, raw_body, interps = _scan_normal_string(text, str_pos, fence)
            if end_pos < 0:
                return (
                    tokens,
                    f"unterminated_string_line_{text.count(chr(10), 0, str_pos) + 1}",
                )
            interp_toks: list[Tok] | None = None
            if interps:
                interp_toks = []
                for expr_src in interps:
                    sub_toks, sub_err = tokenize_kova(expr_src)
                    if sub_err is not None:
                        return (tokens, f"interp_{sub_err}")
                    interp_toks.extend(sub_toks)
            decoded = (
                _decode_fenced_body(raw_body)
                if fence >= 3
                else _decode_escapes(raw_body)
            )
            append((TK_STRING, text[str_pos:end_pos], (decoded, interp_toks)))
            pos = end_pos
            continue
        if kind_name == "RAW":
            raw_pos = m.start(2)
            raw = _try_scan_raw_string(text, raw_pos)
            if raw is None or raw[0] < 0:
                return (
                    tokens,
                    f"unterminated_raw_string_line_{text.count(chr(10), 0, raw_pos) + 1}",
                )
            end_pos, raw_body = raw
            append((TK_STRING, text[raw_pos:end_pos], (raw_body, None)))
            pos = end_pos
            continue
        if kind_name == "BADCHAR":
            cpos = m.start(8)
            return (tokens, f"unterminated_char_line_{text.count(chr(10), 0, cpos) + 1}")

        pos = end

    return (tokens, None)


# ---------------------------------------------------------------------------
# File Parser (imports, top-level declarations, untracked-edge detection)
# ---------------------------------------------------------------------------


def _skip_newlines(toks: list[Tok], pos: int) -> int:
    n = len(toks)
    while pos < n and toks[pos][0] == TK_NEWLINE:
        pos += 1
    return pos


def _match_balanced(toks: list[Tok], pos: int, open_ch: str, close_ch: str) -> int:
    """Starting at `toks[pos][1] == open_ch`, return index AFTER matching `close_ch`, or -1."""
    n = len(toks)
    if pos >= n or toks[pos][1] != open_ch:
        return -1
    depth = 0
    i = pos
    while i < n:
        t = toks[i][1]
        if t == open_ch:
            depth += 1
        elif t == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _skip_generic_angles(toks: list[Tok], pos: int) -> int:
    """If `toks[pos]` is `<`, skip balanced `<...>` without crossing `{` or `;`."""
    n = len(toks)
    if pos >= n or toks[pos][1] != "<":
        return pos
    depth = 0
    i = pos
    while i < n:
        t = toks[i][1]
        if t in "{};":
            return pos
        if t == "<":
            depth += 1
        elif t == ">":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return pos


def _read_path(toks: list[Tok], pos: int) -> tuple[str, int]:
    """Read `a::b::c` starting at `pos`."""
    n = len(toks)
    if pos >= n or toks[pos][0] != TK_IDENT:
        return ("", pos)
    parts = [toks[pos][1]]
    i = pos + 1
    while i + 1 < n and toks[i][1] == "::" and toks[i + 1][0] == TK_IDENT:
        parts.append(toks[i + 1][1])
        i += 2
    return ("::".join(parts), i)


def _extract_receiver_type(toks: list[Tok], lparen_pos: int, after_rparen: int) -> str | None:
    """Extract base receiver type name from `(name: [mut|own] [mod::]Type<...>)`."""
    i = lparen_pos + 1
    colon_pos = -1
    while i < after_rparen - 1:
        if toks[i][1] == ":":
            colon_pos = i
            break
        i += 1
    if colon_pos < 0:
        return None
    j = _skip_newlines(toks, colon_pos + 1)
    while j < after_rparen - 1 and toks[j][1] in ("mut", "own", "?", "*", "indirect"):
        j = _skip_newlines(toks, j + 1)
    if j >= after_rparen - 1 or toks[j][0] != TK_IDENT:
        return None
    path, _ = _read_path(toks, j)
    if not path:
        return None
    return path.split("::")[-1]


def _scan_stmt_end(toks: list[Tok], pos: int) -> int:
    """Advance past a top-level `const` or `type` statement to its ending index."""
    n = len(toks)
    i = pos
    paren = 0
    bracket = 0
    brace = 0
    while i < n:
        tk, txt, _ = toks[i]
        if tk == TK_OP:
            if txt == "(":
                paren += 1
            elif txt == ")":
                paren = max(0, paren - 1)
            elif txt == "[":
                bracket += 1
            elif txt == "]":
                bracket = max(0, bracket - 1)
            elif txt == "{":
                brace += 1
            elif txt == "}":
                brace = max(0, brace - 1)
            elif txt == ";" and paren == 0 and bracket == 0 and brace == 0:
                return i + 1
        elif tk == TK_NEWLINE and paren == 0 and bracket == 0 and brace == 0:
            prev_i = i - 1
            while prev_i >= pos and toks[prev_i][0] == TK_NEWLINE:
                prev_i -= 1
            if prev_i >= pos and toks[prev_i][1] in CONTINUATION_OPS:
                i += 1
                continue
            return i + 1
        i += 1
    return n


def _scan_body_untracked_edges(
    toks: list[Tok],
    fn_header_kw_indices: set[int],
    untracked: set[str],
) -> None:
    """Scan all tokens (including string interpolations) for untracked edges."""
    n = len(toks)
    for idx, (tk, txt, extra) in enumerate(toks):
        if tk == TK_STRING and extra is not None and extra[1]:
            _scan_body_untracked_edges(extra[1], set(), untracked)
        elif tk == TK_IDENT:
            if txt == "unsafe":
                untracked.add("unsafe")
            elif txt == "c" and idx + 1 < n and toks[idx + 1][1] == "::":
                untracked.add("c_ffi_call")
            elif txt == "fn" and idx not in fn_header_kw_indices:
                nxt = _skip_newlines(toks, idx + 1)
                if nxt < n and toks[nxt][1] == "(":
                    untracked.add("fn_pointer_or_closure")
        elif tk == TK_OP and txt == "#":
            if idx + 1 < n and toks[idx + 1][0] == TK_IDENT and toks[idx + 1][1] == "c":
                untracked.add("c_ffi_mark")


def parse_kova_file(
    pkg_id: str,
    pkg_name: str,
    module_key: tuple[str, str],
    rel_path: str,
    abs_path: Path,
    is_test: bool,
    uid_counter: list[int],
    scan_untracked: bool = True,
) -> FileInfo:
    finfo = FileInfo(
        pkg_id=pkg_id,
        pkg_name=pkg_name,
        module_key=module_key,
        rel_path=rel_path,
        abs_path=str(abs_path),
        is_test=is_test,
    )
    try:
        text = abs_path.read_text(encoding="utf-8")
    except OSError as exc:
        finfo.parse_error = f"read_error:{exc}"
        return finfo

    toks, lex_err = tokenize_kova(text)
    if lex_err is not None:
        finfo.parse_error = lex_err
        return finfo

    # Verify global brace balance first
    brace_depth = 0
    for tk, txt, _ in toks:
        if tk == TK_OP:
            if txt == "{":
                brace_depth += 1
            elif txt == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    finfo.parse_error = "unbalanced_rbrace"
                    return finfo
    if brace_depth != 0:
        finfo.parse_error = "unbalanced_lbrace_eof"
        return finfo

    n = len(toks)
    i = 0
    fn_header_kw_indices: set[int] = set()

    while i < n:
        i = _skip_newlines(toks, i)
        if i >= n:
            break
        if toks[i][1] == ";":
            i += 1
            continue

        decl_start = i

        # Consume leading `#mark` / `#mark(...)` attributes
        while i < n and toks[i][1] == "#":
            if i + 1 < n and toks[i + 1][0] == TK_IDENT:
                if toks[i + 1][1] == "c":
                    finfo.untracked_reasons.add("c_ffi_mark")
                i += 2
                if i < n and toks[i][1] == "(":
                    after_p = _match_balanced(toks, i, "(", ")")
                    if after_p < 0:
                        finfo.parse_error = "unbalanced_mark_paren"
                        return finfo
                    i = after_p
                i = _skip_newlines(toks, i)
            else:
                i = _skip_newlines(toks, i + 1)

        if i >= n:
            break

        # Consume modifiers: pub, export [c|js], packed, unsafe, indirect
        is_pub = False
        is_export = False
        while i < n and toks[i][0] == TK_IDENT and toks[i][1] in MODIFIER_WORDS:
            mod_word = toks[i][1]
            if mod_word == "pub":
                is_pub = True
                i = _skip_newlines(toks, i + 1)
            elif mod_word == "export":
                is_export = True
                is_pub = True
                i = _skip_newlines(toks, i + 1)
                if i < n and toks[i][0] == TK_IDENT and toks[i][1] in ("c", "js"):
                    finfo.untracked_reasons.add(f"export_{toks[i][1]}")
                    i = _skip_newlines(toks, i + 1)
                else:
                    finfo.untracked_reasons.add("export_decl")
            elif mod_word == "unsafe":
                finfo.untracked_reasons.add("unsafe")
                i = _skip_newlines(toks, i + 1)
            else:
                i = _skip_newlines(toks, i + 1)

        if i >= n:
            break

        kw_kind, word, _ = toks[i]
        if kw_kind != TK_IDENT:
            finfo.parse_error = f"unexpected_top_level_token_{word}"
            return finfo

        # 1. import <path> [as <alias>]
        if word == "import":
            j = _skip_newlines(toks, i + 1)
            imp_path, j = _read_path(toks, j)
            if not imp_path:
                finfo.parse_error = "malformed_import"
                return finfo
            if imp_path == "c":
                finfo.untracked_reasons.add("import_c")
            alias = imp_path.split("::")[-1]
            if j < n and toks[j][0] == TK_IDENT and toks[j][1] == "as":
                j += 1
                if j < n and toks[j][0] == TK_IDENT:
                    alias = toks[j][1]
                    j += 1
            finfo.imports[alias] = imp_path
            i = j
            continue

        # 2. test "<name>" [(params)] [panics "..."] { ... }
        if word == "test":
            j = _skip_newlines(toks, i + 1)
            if j >= n or toks[j][0] != TK_STRING or toks[j][2] is None:
                finfo.parse_error = "malformed_test_name"
                return finfo
            test_name: str = toks[j][2][0]
            j = _skip_newlines(toks, j + 1)
            while j < n and toks[j][1] != "{":
                if toks[j][1] == "(":
                    after_p = _match_balanced(toks, j, "(", ")")
                    if after_p < 0:
                        finfo.parse_error = "unbalanced_test_params"
                        return finfo
                    j = _skip_newlines(toks, after_p)
                else:
                    j += 1
            if j >= n or toks[j][1] != "{":
                finfo.parse_error = "missing_test_body"
                return finfo
            end_blk = _match_balanced(toks, j, "{", "}")
            if end_blk < 0:
                finfo.parse_error = "unbalanced_test_body"
                return finfo
            uid = uid_counter[0]
            uid_counter[0] += 1
            finfo.decls.append(
                DeclNode(
                    uid=uid,
                    pkg_id=pkg_id,
                    pkg_name=pkg_name,
                    module_key=module_key,
                    file_abs=str(abs_path),
                    file_rel=rel_path,
                    kind="test",
                    name=test_name,
                    is_pub=False,
                    tokens=toks[decl_start:end_blk],
                )
            )
            i = end_blk
            continue

        # 3. fn / iterator
        if word in ("fn", "iterator"):
            fn_header_kw_indices.add(i)
            j = _skip_newlines(toks, i + 1)
            decl_kind = "iterator" if word == "iterator" else "fn"
            recv_type: str | None = None
            method_name: str | None = None
            decl_name = ""

            if j < n and toks[j][1] == "(":
                after_recv = _match_balanced(toks, j, "(", ")")
                if after_recv < 0:
                    finfo.parse_error = "unbalanced_receiver"
                    return finfo
                recv_type = _extract_receiver_type(toks, j, after_recv)
                k = _skip_newlines(toks, after_recv)
                if k < n and toks[k][1] in (".", "->"):
                    k = _skip_newlines(toks, k + 1)
                    if k < n and toks[k][0] == TK_IDENT:
                        method_name = toks[k][1]
                        decl_kind = "method"
                        decl_name = f"{recv_type}.{method_name}" if recv_type else method_name
                        j = k + 1
                    else:
                        finfo.parse_error = "missing_method_name"
                        return finfo
                else:
                    finfo.parse_error = "missing_method_dot_or_arrow"
                    return finfo
            elif j < n and toks[j][0] == TK_IDENT:
                first_name = toks[j][1]
                k = _skip_generic_angles(toks, j + 1)
                if k < n and toks[k][1] == "." and k + 1 < n and toks[k + 1][0] == TK_IDENT:
                    recv_type = first_name
                    method_name = toks[k + 1][1]
                    decl_kind = "static_method"
                    decl_name = f"{recv_type}.{method_name}"
                    j = k + 2
                else:
                    decl_name = first_name
                    j = j + 1
            else:
                finfo.parse_error = "malformed_fn_header"
                return finfo

            pdepth = 0
            bdepth = 0
            while j < n:
                t = toks[j][1]
                if t == "(":
                    pdepth += 1
                elif t == ")":
                    pdepth = max(0, pdepth - 1)
                elif t == "[":
                    bdepth += 1
                elif t == "]":
                    bdepth = max(0, bdepth - 1)
                elif t == "{" and pdepth == 0 and bdepth == 0:
                    break
                j += 1
            if j >= n or toks[j][1] != "{":
                finfo.parse_error = "missing_fn_body"
                return finfo
            end_blk = _match_balanced(toks, j, "{", "}")
            if end_blk < 0:
                finfo.parse_error = "unbalanced_fn_body"
                return finfo

            uid = uid_counter[0]
            uid_counter[0] += 1
            finfo.decls.append(
                DeclNode(
                    uid=uid,
                    pkg_id=pkg_id,
                    pkg_name=pkg_name,
                    module_key=module_key,
                    file_abs=str(abs_path),
                    file_rel=rel_path,
                    kind=decl_kind,
                    name=decl_name,
                    is_pub=is_pub or is_export,
                    receiver_type=recv_type,
                    method_name=method_name,
                    tokens=toks[decl_start:end_blk],
                )
            )
            i = end_blk
            continue

        # 4. struct / enum / interface
        if word in ("struct", "enum", "interface"):
            if word == "interface":
                finfo.untracked_reasons.add("interface_decl")
            j = _skip_newlines(toks, i + 1)
            if j >= n or toks[j][0] != TK_IDENT:
                finfo.parse_error = f"malformed_{word}_name"
                return finfo
            type_name = toks[j][1]
            j = _skip_generic_angles(toks, j + 1)
            ifaces: list[str] = []
            while j < n and toks[j][1] != "{":
                if toks[j][0] == TK_IDENT and toks[j][1] in ("implements", "extends"):
                    j = _skip_newlines(toks, j + 1)
                    while j < n and toks[j][1] != "{":
                        if toks[j][0] == TK_IDENT and toks[j][1] == "if":
                            j += 1
                            while j < n and toks[j][1] not in (",", "{"):
                                j += 1
                            if j < n and toks[j][1] == ",":
                                j = _skip_newlines(toks, j + 1)
                            continue
                        if toks[j][0] == TK_IDENT:
                            ipath, j = _read_path(toks, j)
                            if ipath:
                                ifaces.append(ipath)
                                if ipath not in SAFE_BUILTIN_INTERFACES:
                                    finfo.untracked_reasons.add(f"custom_interface_impl:{ipath}")
                            j = _skip_newlines(toks, j)
                            if j < n and toks[j][1] == ",":
                                j = _skip_newlines(toks, j + 1)
                        else:
                            j += 1
                    break
                j += 1
            if j >= n or toks[j][1] != "{":
                finfo.parse_error = f"missing_{word}_body"
                return finfo
            end_blk = _match_balanced(toks, j, "{", "}")
            if end_blk < 0:
                finfo.parse_error = f"unbalanced_{word}_body"
                return finfo
            uid = uid_counter[0]
            uid_counter[0] += 1
            finfo.decls.append(
                DeclNode(
                    uid=uid,
                    pkg_id=pkg_id,
                    pkg_name=pkg_name,
                    module_key=module_key,
                    file_abs=str(abs_path),
                    file_rel=rel_path,
                    kind=word,
                    name=type_name,
                    is_pub=is_pub or is_export,
                    implements_ifaces=ifaces,
                    tokens=toks[decl_start:end_blk],
                )
            )
            i = end_blk
            continue

        # 5. const / type
        if word in ("const", "type"):
            j = _skip_newlines(toks, i + 1)
            if j >= n or toks[j][0] != TK_IDENT:
                finfo.parse_error = f"malformed_{word}_name"
                return finfo
            decl_name = toks[j][1]
            end_stmt = _scan_stmt_end(toks, j + 1)
            uid = uid_counter[0]
            uid_counter[0] += 1
            finfo.decls.append(
                DeclNode(
                    uid=uid,
                    pkg_id=pkg_id,
                    pkg_name=pkg_name,
                    module_key=module_key,
                    file_abs=str(abs_path),
                    file_rel=rel_path,
                    kind=word,
                    name=decl_name,
                    is_pub=is_pub or is_export,
                    tokens=toks[decl_start:end_stmt],
                )
            )
            i = end_stmt
            continue

        finfo.parse_error = f"unknown_top_level_decl_{word}"
        return finfo

    if scan_untracked:
        _scan_body_untracked_edges(toks, fn_header_kw_indices, finfo.untracked_reasons)
    return finfo


# ---------------------------------------------------------------------------
# Package & Dependency Graph Loading
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class FileMeta:
    pkg_id: str
    pkg_name: str
    module_key: tuple[str, str]
    rel_path: str
    abs_path: Path
    is_test: bool


def discover_package_graph(
    root_dir: Path,
) -> tuple[PackageInfo, dict[str, PackageInfo], dict[str, FileMeta]]:
    """Load manifests and discover all `src/**/*.kova` file paths without parsing yet."""
    packages: dict[str, PackageInfo] = {}
    meta_by_abs: dict[str, FileMeta] = {}

    def _discover(pkg_dir: Path, is_root: bool) -> PackageInfo:
        resolved = pkg_dir.resolve()
        pkg_id = str(resolved)
        if pkg_id in packages:
            return packages[pkg_id]

        manifest_path = resolved / "kova.toml"
        if not manifest_path.is_file():
            raise ValueError(f"Missing kova.toml in package directory: {resolved}")

        manifest = load_toml(manifest_path)
        pkg_name = str(manifest.get("name", resolved.name))
        pinfo = PackageInfo(
            pkg_id=pkg_id,
            name=pkg_name,
            dir_path=resolved,
            manifest_path=manifest_path,
        )
        packages[pkg_id] = pinfo

        c_section = manifest.get("c", {})
        if isinstance(c_section, dict):
            c_srcs = c_section.get("sources", [])
            if isinstance(c_srcs, list):
                for s in c_srcs:
                    if isinstance(s, str):
                        pinfo.c_sources.append((resolved / s).resolve())

        deps_section = manifest.get("deps", {})
        if isinstance(deps_section, dict):
            for dep_key, spec in deps_section.items():
                if isinstance(spec, dict) and isinstance(spec.get("path"), str):
                    dep_dir = (resolved / spec["path"]).resolve()
                    dep_pkg = _discover(dep_dir, is_root=False)
                    pinfo.dep_aliases[dep_key] = dep_pkg.pkg_id
                else:
                    pinfo.external_deps.add(dep_key)

        src_dir = resolved / "src"
        if src_dir.is_dir():
            for kfile in sorted(src_dir.rglob("*.kova")):
                if not kfile.is_file():
                    continue
                rel_posix = kfile.relative_to(resolved).as_posix()
                is_test = rel_posix.endswith(".test.kova")
                kabs = kfile.resolve()
                if not is_root and is_test:
                    pinfo.dep_test_files.add(str(kabs))
                    continue

                rel_under_src = kfile.relative_to(src_dir)
                parent_parts = rel_under_src.parent.parts
                mod_path = "::".join([pkg_name, *parent_parts]) if parent_parts else pkg_name
                module_key = (pkg_id, mod_path)

                meta_by_abs[str(kabs)] = FileMeta(
                    pkg_id=pkg_id,
                    pkg_name=pkg_name,
                    module_key=module_key,
                    rel_path=rel_posix,
                    abs_path=kabs,
                    is_test=is_test,
                )

        return pinfo

    root_pkg = _discover(root_dir, is_root=True)
    return (root_pkg, packages, meta_by_abs)


def parse_selected_packages(
    packages: dict[str, PackageInfo],
    meta_by_abs: dict[str, FileMeta],
    pkg_ids_to_parse: set[str],
    only_root_tests: bool = False,
    changed_abs_set: set[str] | None = None,
) -> dict[str, FileInfo]:
    """Parse `.kova` files for the requested packages (or root tests only on fast fallback)."""
    file_by_abs: dict[str, FileInfo] = {}
    uid_counter = [0]
    for abs_str, meta in meta_by_abs.items():
        if meta.pkg_id not in pkg_ids_to_parse:
            continue
        if only_root_tests and not meta.is_test:
            continue
        finfo = parse_kova_file(
            pkg_id=meta.pkg_id,
            pkg_name=meta.pkg_name,
            module_key=meta.module_key,
            rel_path=meta.rel_path,
            abs_path=meta.abs_path,
            is_test=meta.is_test,
            uid_counter=uid_counter,
            scan_untracked=(changed_abs_set is None or abs_str in changed_abs_set),
        )
        packages[meta.pkg_id].files.append(finfo)
        file_by_abs[abs_str] = finfo
    return file_by_abs


def _compute_reverse_affected_pkgs(
    packages: dict[str, PackageInfo],
    seed_pkg_ids: set[str],
) -> set[str]:
    """Return all packages reachable forward from `seed_pkg_ids` along dependent edges."""
    rev_pkg_edges: dict[str, set[str]] = {}
    for pid, pinfo in packages.items():
        for dep_id in pinfo.dep_aliases.values():
            rev_pkg_edges.setdefault(dep_id, set()).add(pid)
    affected: set[str] = set(seed_pkg_ids)
    q: deque[str] = deque(seed_pkg_ids)
    while q:
        cur = q.popleft()
        for parent_id in rev_pkg_edges.get(cur, ()):
            if parent_id not in affected:
                affected.add(parent_id)
                q.append(parent_id)
    return affected


# ---------------------------------------------------------------------------
# Reference Extraction & Reverse Symbol Graph Fixpoint
# ---------------------------------------------------------------------------


def _resolve_import_module(
    pkg: PackageInfo,
    packages: dict[str, PackageInfo],
    raw_import: str,
) -> tuple[str, str] | None:
    parts = raw_import.split("::")
    head = parts[0]
    if head in ("std", "c"):
        return None
    if head == pkg.name:
        return (pkg.pkg_id, raw_import)
    if head in pkg.dep_aliases:
        dep_id = pkg.dep_aliases[head]
        dep_pkg = packages[dep_id]
        canonical = "::".join([dep_pkg.name, *parts[1:]])
        return (dep_id, canonical)
    for dep_id in pkg.dep_aliases.values():
        dep_pkg = packages[dep_id]
        if dep_pkg.name == head:
            return (dep_id, raw_import)
    return None


def _compute_transitive_dep_pkgs(
    packages: dict[str, PackageInfo],
) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for pid in packages:
        seen: set[str] = {pid}
        q: deque[str] = deque([pid])
        while q:
            cur = q.popleft()
            for dep_id in packages[cur].dep_aliases.values():
                if dep_id not in seen:
                    seen.add(dep_id)
                    q.append(dep_id)
        result[pid] = seen
    return result


def _extract_type_alias_target(
    decl: DeclNode,
    resolved_imports: dict[str, tuple[str, str]],
) -> tuple[tuple[str, str], str] | None:
    toks = decl.tokens
    eq_pos = -1
    for idx, t in enumerate(toks):
        if t[1] == "=":
            eq_pos = idx
            break
    if eq_pos < 0:
        return None
    j = _skip_newlines(toks, eq_pos + 1)
    while j < len(toks) and toks[j][1] in ("?", "*", "own", "mut"):
        j = _skip_newlines(toks, j + 1)
    if j >= len(toks) or toks[j][0] != TK_IDENT:
        return None
    path, _ = _read_path(toks, j)
    if not path:
        return None
    parts = path.split("::")
    if len(parts) == 1:
        if parts[0] in KOVA_PRIMITIVE_TYPES or parts[0] in KOVA_KEYWORDS:
            return None
        return (decl.module_key, parts[0])
    target_mod = resolved_imports.get(parts[0])
    if target_mod is None:
        return None
    return (target_mod, parts[-1])


def _collect_refs_from_tokens(
    toks: list[Tok],
    decl: DeclNode,
    resolved_imports: dict[str, tuple[str, str]],
    reachable_pkgs: set[str],
    refs: set[tuple[Any, ...]],
    in_interp: bool = False,
) -> None:
    n = len(toks)
    i = 0
    mod_key = decl.module_key
    recv_type = decl.receiver_type
    add_ref = refs.add

    while i < n:
        tk, txt, extra = toks[i]

        if tk == TK_STRING:
            if extra is not None and extra[1]:
                _collect_refs_from_tokens(
                    extra[1],
                    decl,
                    resolved_imports,
                    reachable_pkgs,
                    refs,
                    in_interp=True,
                )
            i += 1
            continue

        if tk == TK_OP:
            if txt == "->":
                nxt = _skip_newlines(toks, i + 1)
                if nxt < n and toks[nxt][0] == TK_IDENT:
                    mname = toks[nxt][1]
                    add_ref(("imethod_mod", mod_key, mname))
                    for dep_pid in reachable_pkgs:
                        add_ref(("imethod_pkg", dep_pid, mname))
                    i = nxt + 1
                    continue
            elif txt == ".":
                nxt = _skip_newlines(toks, i + 1)
                if nxt < n and toks[nxt][0] == TK_IDENT:
                    mname = toks[nxt][1]
                    after = _skip_generic_angles(toks, nxt + 1)
                    after = _skip_newlines(toks, after)
                    if after < n and toks[after][1] == "(":
                        add_ref(("imethod_mod", mod_key, mname))
                        for dep_pid in reachable_pkgs:
                            add_ref(("imethod_pkg", dep_pid, mname))
                    i = nxt + 1
                    continue
            i += 1
            continue

        if tk != TK_IDENT:
            i += 1
            continue

        name = txt

        if name == "Self" and recv_type:
            add_ref(("sym", mod_key, recv_type))
            k = _skip_generic_angles(toks, i + 1)
            if k < n and toks[k][1] == "." and k + 1 < n and toks[k + 1][0] == TK_IDENT:
                member = toks[k + 1][1]
                add_ref(("member", mod_key, f"{recv_type}.{member}"))
                add_ref(("imethod_mod", mod_key, member))
                for dep_pid in reachable_pkgs:
                    add_ref(("imethod_pkg", dep_pid, member))
                i = k + 2
                continue
            i += 1
            continue

        # Qualified path: `mod_alias::Symbol` or `mod_alias::Type.Member`
        if i + 2 < n and toks[i + 1][1] == "::" and toks[i + 2][0] == TK_IDENT:
            full_path, after_path = _read_path(toks, i)
            parts = full_path.split("::")
            target_mod = resolved_imports.get(parts[0])
            if target_mod is not None:
                sym_name = parts[-1]
                if len(parts) > 2:
                    t_pid, t_mod_str = target_mod
                    target_mod = (t_pid, "::".join([t_mod_str, *parts[1:-1]]))
                add_ref(("sym", target_mod, sym_name))
                k = _skip_generic_angles(toks, after_path)
                if k < n and toks[k][1] == "." and k + 1 < n and toks[k + 1][0] == TK_IDENT:
                    member = toks[k + 1][1]
                    add_ref(("member", target_mod, f"{sym_name}.{member}"))
                    after_m = _skip_generic_angles(toks, k + 2)
                    after_m = _skip_newlines(toks, after_m)
                    if after_m < n and toks[after_m][1] == "(":
                        add_ref(("imethod_mod", target_mod, member))
                        for dep_pid in reachable_pkgs:
                            add_ref(("imethod_pkg", dep_pid, member))
                    i = k + 2
                    continue
                if k < n and toks[k][1] == "->" and k + 1 < n and toks[k + 1][0] == TK_IDENT:
                    member = toks[k + 1][1]
                    add_ref(("member", target_mod, f"{sym_name}.{member}"))
                    add_ref(("imethod_mod", target_mod, member))
                    for dep_pid in reachable_pkgs:
                        add_ref(("imethod_pkg", dep_pid, member))
                    i = k + 2
                    continue
            i = after_path
            continue

        if name in KOVA_KEYWORDS or name in KOVA_PRIMITIVE_TYPES:
            i += 1
            continue

        if not in_interp and i + 1 < n and toks[i + 1][1] == ":":
            i += 1
            continue

        add_ref(("sym", mod_key, name))

        k = _skip_generic_angles(toks, i + 1)
        if k < n and toks[k][1] == "." and k + 1 < n and toks[k + 1][0] == TK_IDENT:
            member = toks[k + 1][1]
            add_ref(("member", mod_key, f"{name}.{member}"))
            after_m = _skip_generic_angles(toks, k + 2)
            after_m = _skip_newlines(toks, after_m)
            if after_m < n and toks[after_m][1] == "(":
                add_ref(("imethod_mod", mod_key, member))
                for dep_pid in reachable_pkgs:
                    add_ref(("imethod_pkg", dep_pid, member))
            i = k + 2
            continue
        if k < n and toks[k][1] == "->" and k + 1 < n and toks[k + 1][0] == TK_IDENT:
            member = toks[k + 1][1]
            add_ref(("member", mod_key, f"{name}.{member}"))
            add_ref(("imethod_mod", mod_key, member))
            for dep_pid in reachable_pkgs:
                add_ref(("imethod_pkg", dep_pid, member))
            i = k + 2
            continue

        i += 1


def _find_git_root(path: Path) -> Path | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return Path(proc.stdout.strip()).resolve()
    except OSError:
        pass
    return None


def _resolve_changed_path(
    raw: str,
    pkg_dir: Path,
    git_root: Path | None,
    base_cwd: Path | None = None,
) -> Path | None:
    p = Path(raw)
    if p.is_absolute():
        return p.resolve() if p.exists() else None
    cwd = base_cwd if base_cwd is not None else Path.cwd()
    candidates = [pkg_dir / p, cwd / p]
    if git_root is not None:
        candidates.append(git_root / p)
    for cand in candidates:
        if cand.exists():
            return cand.resolve()
    return None


def collect_git_changed_files(
    root_pkg: PackageInfo,
    packages: dict[str, PackageInfo],
    base_ref: str | None,
) -> list[str]:
    """Collect changed + untracked files inside root package and its path deps."""
    git_root = _find_git_root(root_pkg.dir_path)
    if git_root is None:
        raise RuntimeError(f"Not inside a git repository: {root_pkg.dir_path}")

    scope_rel_dirs: list[str] = []
    for pinfo in packages.values():
        try:
            rel = pinfo.dir_path.relative_to(git_root).as_posix()
            scope_rel_dirs.append(rel if rel else ".")
        except ValueError:
            continue
    if not scope_rel_dirs:
        scope_rel_dirs = ["."]

    changed: list[str] = []
    seen: set[str] = set()

    def _add_lines(stdout: str) -> None:
        for ln in stdout.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            full = str((git_root / ln).resolve()) if (git_root / ln).exists() else ln
            if full not in seen:
                seen.add(full)
                changed.append(full)

    if base_ref:
        proc = subprocess.run(
            ["git", "-C", str(git_root), "diff", "--name-only", base_ref, "--", *scope_rel_dirs],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"git diff failed for base '{base_ref}': {proc.stderr.strip()}")
        _add_lines(proc.stdout)
    else:
        head_ok = (
            subprocess.run(
                ["git", "-C", str(git_root), "rev-parse", "--verify", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            ).returncode
            == 0
        )
        if head_ok:
            proc = subprocess.run(
                ["git", "-C", str(git_root), "diff", "--name-only", "HEAD", "--", *scope_rel_dirs],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"git diff HEAD failed: {proc.stderr.strip()}")
            _add_lines(proc.stdout)
        else:
            for extra in (["--cached"], []):
                proc = subprocess.run(
                    [
                        "git",
                        "-C",
                        str(git_root),
                        "diff",
                        "--name-only",
                        *extra,
                        "--",
                        *scope_rel_dirs,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                _add_lines(proc.stdout)

    untracked = subprocess.run(
        [
            "git",
            "-C",
            str(git_root),
            "ls-files",
            "--others",
            "--exclude-standard",
            "--",
            *scope_rel_dirs,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if untracked.returncode == 0:
        _add_lines(untracked.stdout)

    return changed


def analyze_impact(
    pkg_dir: Path,
    raw_changed: list[str],
    changed_from_git: str | None = None,
    use_git: bool = False,
    base_cwd: Path | None = None,
) -> dict[str, Any]:
    """Perform conservative TIA and return selection report dict."""
    t0 = time.perf_counter()

    root_pkg, packages, meta_by_abs = discover_package_graph(pkg_dir)

    if use_git:
        effective_raw_changed = collect_git_changed_files(root_pkg, packages, changed_from_git)
    else:
        effective_raw_changed = raw_changed

    def _display_path(raw: str, resolved: Path | None) -> str:
        if resolved is not None:
            try:
                return resolved.relative_to(root_pkg.dir_path).as_posix()
            except ValueError:
                return str(resolved)
        return raw

    def _collect_root_tests() -> list[TestItem]:
        items: list[TestItem] = []
        for finfo in root_pkg.files:
            if not finfo.is_test:
                continue
            for decl in finfo.decls:
                if decl.kind == "test":
                    items.append(TestItem(file=finfo.rel_path, name=decl.name, uid=decl.uid))
        return items

    if not effective_raw_changed:
        parse_selected_packages(packages, meta_by_abs, {root_pkg.pkg_id}, only_root_tests=True)
        all_tests = _collect_root_tests()
        select_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "package": root_pkg.name,
            "package_dir": str(root_pkg.dir_path),
            "changed_files": [],
            "total_tests": len(all_tests),
            "total_count": len(all_tests),
            "selected_count": 0,
            "skipped_count": len(all_tests),
            "selected_tests": [],
            "skipped_tests": [t.to_dict() for t in all_tests],
            "fallback_reason": None,
            "has_untracked_edge": False,
            "reason": "no_changes",
            "tia_select_ms": select_ms,
        }

    git_root: Path | None = None
    fallback_reason: str | None = None
    has_untracked_edge = False
    changed_metas: list[FileMeta] = []
    display_changed: list[str] = []

    for raw in effective_raw_changed:
        raw_name = Path(raw).name
        raw_suffix = Path(raw).suffix
        resolved = _resolve_changed_path(raw, root_pkg.dir_path, git_root, base_cwd=base_cwd)
        if resolved is None and git_root is None:
            git_root = _find_git_root(root_pkg.dir_path)
            if git_root is not None:
                resolved = _resolve_changed_path(raw, root_pkg.dir_path, git_root, base_cwd=base_cwd)

        display_changed.append(_display_path(raw, resolved))

        if fallback_reason is not None:
            continue

        if raw_name in FALLBACK_FILENAMES or raw_suffix in FALLBACK_EXTENSIONS:
            fallback_reason = f"non_kova_build_input:{raw}"
            continue

        if resolved is None or not resolved.is_file():
            fallback_reason = f"deleted_or_missing_file:{raw}"
            continue

        meta = meta_by_abs.get(str(resolved))
        if meta is None:
            fallback_reason = f"outside_known_sources:{raw}"
            continue

        changed_metas.append(meta)

    if fallback_reason is not None:
        parse_selected_packages(packages, meta_by_abs, {root_pkg.pkg_id}, only_root_tests=True)
        all_tests = _collect_root_tests()
        select_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "package": root_pkg.name,
            "package_dir": str(root_pkg.dir_path),
            "changed_files": display_changed,
            "total_tests": len(all_tests),
            "total_count": len(all_tests),
            "selected_count": len(all_tests),
            "skipped_count": 0,
            "selected_tests": [t.to_dict() for t in all_tests],
            "skipped_tests": [],
            "fallback_reason": fallback_reason,
            "has_untracked_edge": has_untracked_edge,
            "reason": "fallback",
            "tia_select_ms": select_ms,
        }

    # Parse only packages that can transitively be affected by the changed files (plus root)
    changed_pkg_ids = {m.pkg_id for m in changed_metas}
    affected_pkg_ids = _compute_reverse_affected_pkgs(packages, changed_pkg_ids)
    affected_pkg_ids.add(root_pkg.pkg_id)

    changed_abs_set = {str(m.abs_path) for m in changed_metas}
    file_by_abs = parse_selected_packages(
        packages, meta_by_abs, affected_pkg_ids, changed_abs_set=changed_abs_set
    )
    all_tests = _collect_root_tests()

    for finfo in file_by_abs.values():
        if finfo.parse_error is not None:
            select_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "package": root_pkg.name,
                "package_dir": str(root_pkg.dir_path),
                "changed_files": display_changed,
                "total_tests": len(all_tests),
                "total_count": len(all_tests),
                "selected_count": len(all_tests),
                "skipped_count": 0,
                "selected_tests": [t.to_dict() for t in all_tests],
                "skipped_tests": [],
                "fallback_reason": f"parse_error:{finfo.rel_path}:{finfo.parse_error}",
                "has_untracked_edge": True,
                "reason": "fallback",
                "tia_select_ms": select_ms,
            }

    types_with_custom_ifaces: set[tuple[tuple[str, str], str]] = set()
    for finfo in file_by_abs.values():
        for decl in finfo.decls:
            if decl.kind in ("struct", "enum"):
                for iface in decl.implements_ifaces:
                    if iface not in SAFE_BUILTIN_INTERFACES:
                        types_with_custom_ifaces.add((decl.module_key, decl.name))

    changed_file_infos: list[FileInfo] = []
    for meta in changed_metas:
        finfo = file_by_abs[str(meta.abs_path)]
        if finfo.untracked_reasons:
            has_untracked_edge = True
            reasons_str = ",".join(sorted(finfo.untracked_reasons))
            fallback_reason = f"untracked_edge:{finfo.rel_path}:{reasons_str}"
            break

        for decl in finfo.decls:
            if decl.kind == "method" and decl.receiver_type:
                if (decl.module_key, decl.receiver_type) in types_with_custom_ifaces:
                    has_untracked_edge = True
                    fallback_reason = (
                        f"untracked_edge:{finfo.rel_path}:custom_interface_method:{decl.name}"
                    )
                    break
        if fallback_reason is not None:
            break

        if not finfo.decls:
            fallback_reason = f"empty_or_no_declarations:{finfo.rel_path}"
            break

        f_pkg = packages[finfo.pkg_id]
        if finfo.pkg_id != root_pkg.pkg_id:
            for imp_path in finfo.imports.values():
                head = imp_path.split("::")[0]
                if head not in ("std", "c", f_pkg.name) and head not in f_pkg.dep_aliases:
                    fallback_reason = f"ambiguous_dep_import:{finfo.rel_path}:{imp_path}"
                    break
            if fallback_reason is not None:
                break

        changed_file_infos.append(finfo)

    if fallback_reason is not None:
        select_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "package": root_pkg.name,
            "package_dir": str(root_pkg.dir_path),
            "changed_files": display_changed,
            "total_tests": len(all_tests),
            "total_count": len(all_tests),
            "selected_count": len(all_tests),
            "skipped_count": 0,
            "selected_tests": [t.to_dict() for t in all_tests],
            "skipped_tests": [],
            "fallback_reason": fallback_reason,
            "has_untracked_edge": has_untracked_edge,
            "reason": "fallback",
            "tia_select_ms": select_ms,
        }

    # Build unified symbol + reverse dependency graph across all packages
    reachable_pkgs_map = _compute_transitive_dep_pkgs(packages)

    file_resolved_imports: dict[str, dict[str, tuple[str, str]]] = {}
    for finfo in file_by_abs.values():
        pkg = packages[finfo.pkg_id]
        rmap: dict[str, tuple[str, str]] = {}
        for alias, raw_imp in finfo.imports.items():
            resolved_mod = _resolve_import_module(pkg, packages, raw_imp)
            if resolved_mod is not None:
                rmap[alias] = resolved_mod
        file_resolved_imports[finfo.abs_path] = rmap

    decl_by_uid: dict[int, DeclNode] = {}
    type_aliases: dict[tuple[tuple[str, str], str], tuple[tuple[str, str], str]] = {}
    for finfo in file_by_abs.values():
        rmap = file_resolved_imports[finfo.abs_path]
        for decl in finfo.decls:
            decl_by_uid[decl.uid] = decl
            if decl.kind == "type":
                target = _extract_type_alias_target(decl, rmap)
                if target is not None:
                    type_aliases[(decl.module_key, decl.name)] = target

    def _expand_alias(mod_key: tuple[str, str], sym: str) -> list[tuple[tuple[str, str], str]]:
        out: list[tuple[tuple[str, str], str]] = [(mod_key, sym)]
        if (mod_key, sym) not in type_aliases:
            return out
        seen: set[tuple[tuple[str, str], str]] = {(mod_key, sym)}
        cur = (mod_key, sym)
        while cur in type_aliases:
            nxt = type_aliases[cur]
            if nxt in seen:
                break
            seen.add(nxt)
            out.append(nxt)
            cur = nxt
        return out

    def _defined_keys(decl: DeclNode) -> list[tuple[Any, ...]]:
        keys: list[tuple[Any, ...]] = []
        if decl.kind in ("fn", "iterator", "struct", "enum", "const", "type", "interface"):
            keys.append(("sym", decl.module_key, decl.name))
        elif decl.kind == "static_method":
            if decl.receiver_type and decl.method_name:
                for tmod, tname in _expand_alias(decl.module_key, decl.receiver_type):
                    keys.append(("member", tmod, f"{tname}.{decl.method_name}"))
                keys.append(("member", decl.module_key, decl.name))
        elif decl.kind == "method":
            if decl.receiver_type and decl.method_name:
                for tmod, tname in _expand_alias(decl.module_key, decl.receiver_type):
                    keys.append(("member", tmod, f"{tname}.{decl.method_name}"))
                keys.append(("member", decl.module_key, decl.name))
                keys.append(("imethod_mod", decl.module_key, decl.method_name))
                if decl.is_pub:
                    keys.append(("imethod_pkg", decl.pkg_id, decl.method_name))
                if decl.method_name in IMPLICIT_PROTOCOL_METHODS:
                    for tmod, tname in _expand_alias(decl.module_key, decl.receiver_type):
                        keys.append(("sym", tmod, tname))
        return keys

    reverse_deps: dict[tuple[Any, ...], set[int]] = {}
    has_aliases = bool(type_aliases)
    for finfo in file_by_abs.values():
        rmap = file_resolved_imports[finfo.abs_path]
        reachable_pkgs = reachable_pkgs_map[finfo.pkg_id]
        for decl in finfo.decls:
            refs: set[tuple[Any, ...]] = set()
            _collect_refs_from_tokens(decl.tokens, decl, rmap, reachable_pkgs, refs)

            if has_aliases:
                expanded_refs: set[tuple[Any, ...]] = set(refs)
                for rkey in refs:
                    tag = rkey[0]
                    if tag == "sym":
                        _, rmod, rsym = rkey
                        if (rmod, rsym) in type_aliases:
                            for tmod, tsym in _expand_alias(rmod, rsym):
                                expanded_refs.add(("sym", tmod, tsym))
                    elif tag == "member":
                        _, rmod, rmem = rkey
                        if "." in rmem:
                            rbase, rfield = rmem.split(".", 1)
                            if (rmod, rbase) in type_aliases:
                                for tmod, tbase in _expand_alias(rmod, rbase):
                                    expanded_refs.add(("member", tmod, f"{tbase}.{rfield}"))
                                    expanded_refs.add(("sym", tmod, tbase))
                final_refs = expanded_refs
            else:
                final_refs = refs

            duid = decl.uid
            for rkey in final_refs:
                bucket = reverse_deps.get(rkey)
                if bucket is None:
                    reverse_deps[rkey] = {duid}
                else:
                    bucket.add(duid)

    # True worklist fixpoint propagation (zero arbitrary hop limit)
    dirty_uids: set[int] = set()
    worklist: deque[int] = deque()

    for finfo in changed_file_infos:
        for decl in finfo.decls:
            if decl.uid not in dirty_uids:
                dirty_uids.add(decl.uid)
                worklist.append(decl.uid)

    while worklist:
        uid = worklist.popleft()
        decl = decl_by_uid[uid]
        for sym_key in _defined_keys(decl):
            dependents = reverse_deps.get(sym_key)
            if not dependents:
                continue
            for dep_uid in dependents:
                if dep_uid in dirty_uids:
                    continue
                dep_decl = decl_by_uid[dep_uid]
                if not decl.is_pub and dep_decl.module_key != decl.module_key:
                    continue
                dirty_uids.add(dep_uid)
                worklist.append(dep_uid)

    selected_tests: list[TestItem] = []
    skipped_tests: list[TestItem] = []
    for t in all_tests:
        if t.uid in dirty_uids:
            selected_tests.append(t)
        else:
            skipped_tests.append(t)

    select_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return {
        "package": root_pkg.name,
        "package_dir": str(root_pkg.dir_path),
        "changed_files": display_changed,
        "total_tests": len(all_tests),
        "total_count": len(all_tests),
        "selected_count": len(selected_tests),
        "skipped_count": len(skipped_tests),
        "selected_tests": [t.to_dict() for t in selected_tests],
        "skipped_tests": [t.to_dict() for t in skipped_tests],
        "fallback_reason": None,
        "has_untracked_edge": False,
        "reason": "symbol_graph",
        "tia_select_ms": select_ms,
    }


# ---------------------------------------------------------------------------
# Test Execution (`--run`) & Soundness Oracle (`--verify-oracle`)
# ---------------------------------------------------------------------------

VERDICT_RE = re.compile(r'^(pass|cached|FAIL)  (.+?) "(.*)"$')


def find_kova_binary(explicit: str | None) -> str:
    if explicit:
        return explicit
    found = shutil.which("kova")
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / "kova"
    if local_bin.is_file():
        return str(local_bin)
    raise RuntimeError("Could not locate `kova` binary on PATH or ~/.local/bin/kova")


def parse_kova_test_output(output: str) -> dict[str, Any]:
    passed = 0
    failed = 0
    cached = 0
    failing_tests: list[dict[str, str]] = []
    executed_list: list[dict[str, str]] = []

    for line in output.splitlines():
        m = VERDICT_RE.match(line)
        if not m:
            continue
        verdict, rel_file, name = m.group(1), m.group(2), m.group(3)
        entry = {"file": rel_file, "name": name}
        executed_list.append(entry)
        if verdict == "pass":
            passed += 1
        elif verdict == "cached":
            passed += 1
            cached += 1
        elif verdict == "FAIL":
            failed += 1
            failing_tests.append(entry)

    return {
        "executed_tests": passed + failed,
        "passed": passed,
        "failed": failed,
        "cached": cached,
        "failing_tests": failing_tests,
        "executed_list": executed_list,
    }


def _invoke_kova_commands(
    kova_bin: str,
    pkg_dir: Path,
    commands: list[list[str]],
) -> dict[str, Any]:
    t0 = time.perf_counter()
    combined_out: list[str] = []
    worst_rc = 0

    for cmd in commands:
        proc = subprocess.run(
            cmd,
            cwd=str(pkg_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.stdout:
            combined_out.append(proc.stdout)
        if proc.stderr:
            combined_out.append(proc.stderr)
        if proc.returncode != 0 and worst_rc == 0:
            worst_rc = proc.returncode

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    full_output = "\n".join(combined_out)
    parsed = parse_kova_test_output(full_output)
    parsed["test_run_ms"] = elapsed_ms
    parsed["returncode"] = worst_rc
    parsed["output"] = full_output
    return parsed


def build_selective_commands(
    kova_bin: str,
    pkg_dir: Path,
    report: dict[str, Any],
    sanitize: bool,
    release: bool,
    no_cache: bool,
) -> list[list[str]]:
    selected: list[dict[str, str]] = report["selected_tests"]
    skipped: list[dict[str, str]] = report["skipped_tests"]
    # A fallback is a demand for a real full-package native run, even if
    # the analyzer failed to discover any test declarations.
    if not selected and report["fallback_reason"] is None:
        return []

    flags: list[str] = []
    if sanitize:
        flags.append("--sanitize")
    if release:
        flags.append("--release")
    if no_cache:
        flags.append("--no-cache")

    if report["fallback_reason"] is not None or len(selected) == report["total_tests"]:
        return [[kova_bin, "test", *flags, str(pkg_dir)]]

    selected_files = sorted({t["file"] for t in selected})
    selected_names = {t["name"] for t in selected}

    has_collision = any(
        t["file"] in selected_files and t["name"] in selected_names for t in skipped
    )
    if not has_collision:
        name_flags = [f"--name={t['name']}" for t in selected]
        file_args = [str(pkg_dir / rel) for rel in selected_files]
        return [[kova_bin, "test", *flags, *name_flags, *file_args]]

    by_file: dict[str, list[str]] = {}
    for t in selected:
        by_file.setdefault(t["file"], []).append(t["name"])
    cmds: list[list[str]] = []
    for rel in sorted(by_file):
        name_flags = [f"--name={nm}" for nm in by_file[rel]]
        cmds.append([kova_bin, "test", *flags, *name_flags, str(pkg_dir / rel)])
    return cmds


def test_inventory_error(planned: list[dict[str, str]], executed: list[dict[str, str]]) -> str | None:
    from collections import Counter

    expected = Counter((t["file"], t["name"]) for t in planned)
    actual = Counter((t["file"], t["name"]) for t in executed)
    if expected == actual:
        return None
    missing = list((expected - actual).elements())
    unexpected = list((actual - expected).elements())
    return f"selected test inventory mismatch: missing={missing}, unexpected={unexpected}"


def run_selected_tests(
    kova_bin: str,
    pkg_dir: Path,
    report: dict[str, Any],
    sanitize: bool,
    release: bool,
    no_cache: bool,
) -> dict[str, Any]:
    if report["selected_count"] == 0 and report["fallback_reason"] is None:
        return {
            "executed_tests": 0,
            "passed": 0,
            "failed": 0,
            "cached": 0,
            "failing_tests": [],
            "test_run_ms": 0.0,
            "returncode": 0,
            "output": "",
        }
    cmds = build_selective_commands(kova_bin, pkg_dir, report, sanitize, release, no_cache)
    res = _invoke_kova_commands(kova_bin, pkg_dir, cmds)
    if res["returncode"] == 0:
        # An exit code and nonzero count alone do not prove the planned
        # inventory ran. Compare exact identities (including multiplicity).
        inventory_error = test_inventory_error(report["selected_tests"], res["executed_list"])
        if (report["fallback_reason"] or "").startswith("parse_error:") and not res["executed_list"]:
            inventory_error = "cannot verify test inventory after TIA parse error: native runner reported no test verdicts"
        if inventory_error:
            res["returncode"] = 1
            res["verification_error"] = inventory_error
    return res


def run_full_tests(
    kova_bin: str,
    pkg_dir: Path,
    sanitize: bool,
    release: bool,
    no_cache: bool,
) -> dict[str, Any]:
    flags: list[str] = []
    if sanitize:
        flags.append("--sanitize")
    if release:
        flags.append("--release")
    if no_cache:
        flags.append("--no-cache")
    cmd = [kova_bin, "test", *flags, str(pkg_dir)]
    return _invoke_kova_commands(kova_bin, pkg_dir, [cmd])


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def format_human_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(
        f"kova-tia package={report['package']} changed={len(report['changed_files'])} "
        f"selected={report['selected_count']}/{report['total_count']} "
        f"skipped={report['skipped_count']} reason={report['reason']} "
        f"tia_select_ms={report['tia_select_ms']:.3f}"
    )
    if report["fallback_reason"] is not None:
        lines.append(f"  fallback_reason: {report['fallback_reason']}")
    for t in report["selected_tests"]:
        lines.append(f"  SELECT  {t['file']}: {t['name']}")
    if "executed_tests" in report:
        lines.append(
            f"  run: executed={report['executed_tests']} passed={report['passed']} "
            f"failed={report['failed']} cached={report.get('cached', 0)} "
            f"test_run_ms={report['test_run_ms']:.3f}"
        )
        if report.get("verification_error"):
            lines.append(f"  ERROR: {report['verification_error']}")
        for ft in report.get("failing_tests", []):
            lines.append(f"  FAIL    {ft['file']}: {ft['name']}")
    if "oracle" in report:
        orc = report["oracle"]
        lines.append(
            f"  oracle: sound={orc['sound']} full_executed={orc['full_executed_tests']} "
            f"full_passed={orc['full_passed']} full_failed={orc['full_failed']} "
            f"missed={len(orc['missed_failing_tests'])} full_run_ms={orc['full_run_ms']:.3f}"
        )
        if orc.get("full_inventory_error"):
            lines.append(f"  ERROR: full oracle: {orc['full_inventory_error']}")
        for mt in orc["missed_failing_tests"]:
            lines.append(f"  MISSED_FAILURE  {mt['file']}: {mt['name']}")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kova-tia.py",
        description="Conservative Test Impact Analysis (TIA) for Kova packages.",
    )
    p.add_argument(
        "--package",
        required=True,
        help="Path to the Kova package directory (containing kova.toml).",
    )
    p.add_argument(
        "--changed",
        action="append",
        default=None,
        help="Comma-separated list of changed file paths (repeatable; empty string for 0 changes).",
    )
    p.add_argument(
        "--changed-from-git",
        nargs="?",
        const="",
        default=None,
        metavar="BASE_REF",
        help="Discover changed + untracked files via git diff [--name-only BASE_REF].",
    )
    p.add_argument(
        "--run",
        action="store_true",
        help="Execute selected tests via `kova test`.",
    )
    p.add_argument(
        "--sanitize",
        action="store_true",
        help="Pass `--sanitize` to `kova test`.",
    )
    p.add_argument(
        "--release",
        action="store_true",
        help="Pass `--release` to `kova test`.",
    )
    p.add_argument(
        "--no-cache",
        action="store_true",
        help="Pass `--no-cache` to `kova test`.",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON to stdout.",
    )
    p.add_argument(
        "--verify-oracle",
        action="store_true",
        help="Run both TIA-selected and full `kova test --no-cache` and assert zero missed failures.",
    )
    p.add_argument(
        "--kova",
        default=None,
        help="Explicit path to `kova` executable.",
    )
    return p


def execute_cli(
    argv: list[str] | None = None,
    *,
    base_cwd: Path | None = None,
) -> tuple[int, str, str]:
    """Run the TIA CLI logic in-process and return (exit_code, stdout, stderr)."""
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    parser = build_arg_parser()
    try:
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            args = parser.parse_args(argv)
            if args.changed is None and args.changed_from_git is None:
                parser.error("One of --changed or --changed-from-git is required.")
            if args.changed is not None and args.changed_from_git is not None:
                parser.error("Use either --changed or --changed-from-git, not both.")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        return code, out_buf.getvalue(), err_buf.getvalue()

    pkg_dir = Path(args.package)
    if not pkg_dir.is_absolute() and base_cwd is not None:
        pkg_dir = (base_cwd / pkg_dir).resolve()
    else:
        pkg_dir = pkg_dir.resolve()
    if not pkg_dir.is_dir() or not (pkg_dir / "kova.toml").is_file():
        msg = f"error: '{args.package}' is not a Kova package directory (missing kova.toml)"
        if args.json:
            out_buf.write(json.dumps({"error": msg}, indent=2) + "\n")
        else:
            err_buf.write(msg + "\n")
        return 2, out_buf.getvalue(), err_buf.getvalue()

    raw_changed: list[str] = []
    use_git = args.changed_from_git is not None
    git_base = args.changed_from_git if (use_git and args.changed_from_git != "") else None
    if not use_git and args.changed is not None:
        for chunk in args.changed:
            for item in chunk.split(","):
                item = item.strip()
                if item:
                    raw_changed.append(item)

    try:
        report = analyze_impact(
            pkg_dir=pkg_dir,
            raw_changed=raw_changed,
            changed_from_git=git_base,
            use_git=use_git,
            base_cwd=base_cwd,
        )
    except Exception as exc:  # noqa: BLE001
        msg = f"error: TIA analysis failed: {exc}"
        if args.json:
            out_buf.write(json.dumps({"error": msg}, indent=2) + "\n")
        else:
            err_buf.write(msg + "\n")
        return 2, out_buf.getvalue(), err_buf.getvalue()

    exit_code = 0

    if args.run or args.verify_oracle:
        try:
            kova_bin = find_kova_binary(args.kova)
        except RuntimeError as exc:
            msg = f"error: {exc}"
            if args.json:
                out_buf.write(json.dumps({"error": msg}, indent=2) + "\n")
            else:
                err_buf.write(msg + "\n")
            return 2, out_buf.getvalue(), err_buf.getvalue()

        effective_no_cache = args.no_cache or args.verify_oracle
        run_res = run_selected_tests(
            kova_bin=kova_bin,
            pkg_dir=pkg_dir,
            report=report,
            sanitize=args.sanitize,
            release=args.release,
            no_cache=effective_no_cache,
        )
        report["executed_tests"] = run_res["executed_tests"]
        report["passed"] = run_res["passed"]
        report["failed"] = run_res["failed"]
        report["cached"] = run_res["cached"]
        report["failing_tests"] = run_res["failing_tests"]
        report["test_run_ms"] = run_res["test_run_ms"]
        report["returncode"] = run_res["returncode"]
        if "verification_error" in run_res:
            report["verification_error"] = run_res["verification_error"]

        if run_res["returncode"] != 0 or run_res["failed"] > 0:
            exit_code = 1

        if args.verify_oracle:
            full_res = run_full_tests(
                kova_bin=kova_bin,
                pkg_dir=pkg_dir,
                sanitize=args.sanitize,
                release=args.release,
                no_cache=True,
            )
            selected_set = {(t["file"], t["name"]) for t in report["selected_tests"]}
            full_fail_set = {(t["file"], t["name"]) for t in full_res["failing_tests"]}
            missed = sorted(full_fail_set - selected_set)

            missed_compile_error = full_res["returncode"] != 0 and run_res["returncode"] == 0
            full_inventory_error = test_inventory_error(
                report["selected_tests"] + report["skipped_tests"], full_res["executed_list"]
            )
            sound = (len(missed) == 0) and (not missed_compile_error) and not full_inventory_error

            report["oracle"] = {
                "sound": sound,
                "full_executed_tests": full_res["executed_tests"],
                "full_passed": full_res["passed"],
                "full_failed": full_res["failed"],
                "full_failing_tests": full_res["failing_tests"],
                "missed_failing_tests": [{"file": f, "name": n} for f, n in missed],
                "missed_compile_error": missed_compile_error,
                "full_inventory_error": full_inventory_error,
                "full_run_ms": full_res["test_run_ms"],
                "full_returncode": full_res["returncode"],
            }

            if not sound:
                exit_code = 3
            elif full_res["returncode"] != 0 or full_res["failed"] > 0:
                exit_code = 1

    if args.json:
        out_buf.write(json.dumps(report, indent=2) + "\n")
    else:
        out_buf.write(format_human_report(report) + "\n")

    return exit_code, out_buf.getvalue(), err_buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    exit_code, out_s, err_s = execute_cli(argv)
    if out_s:
        sys.stdout.write(out_s)
    if err_s:
        sys.stderr.write(err_s)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
