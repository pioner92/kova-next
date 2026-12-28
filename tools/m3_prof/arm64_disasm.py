"""ARM64 Mach-O disassembly, inner-loop hotspot detection, and zero-alloc audit.

Uses strictly documented macOS binary inspection tools:
- `nm -n` for symbol address discovery
- `otool -tV` for verbose ARM64 disassembly
- `size -m` for Mach-O segment and section byte footprint
"""

from __future__ import annotations

import math
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Inst:
    addr: int
    mnemonic: str
    operands: str
    comment: str
    raw: str


_INST_RE = re.compile(r"^([0-9a-fA-F]{8,16})\s+(\S+)(?:\s+(.*))?$")
_HEX_TARGET_RE = re.compile(r"\b0x([0-9a-fA-F]+)\b")
_STACK_REF_RE = re.compile(r"\[(?:sp|x29|fp)\b")
_SP_REF_RE = re.compile(r"\[sp\b")
_FP_REF_RE = re.compile(r"\[(?:x29|fp)\b")
_VEC_LANE_SUFFIX_RE = re.compile(r"\.(?:16b|8b|8h|4h|4s|2s|2d|1d|b|h|s|d)$")
_VEC_REG_RE = re.compile(r"\b[vq][0-9]+\b")
_Q_REG_RE = re.compile(r"\bq[0-9]+\b")
_CALLEE_SAVE_REG_RE = re.compile(r"\b(?:x(?:19|2[0-9]|30)|d(?:[89]|1[0-5]))\b")

_COND_BRANCHES = {
    "b.eq", "b.ne", "b.cs", "b.hs", "b.cc", "b.lo", "b.mi", "b.pl",
    "b.vs", "b.vc", "b.hi", "b.ls", "b.ge", "b.lt", "b.gt", "b.le",
    "b.al", "cbz", "cbnz", "tbz", "tbnz",
}
_UNCOND_BRANCHES = {"b", "br", "braa", "brab"}
_CALL_MNEMONICS = {"bl", "blr", "blraa", "blrab"}
_TRAP_MNEMONICS = {"brk", "udf", "hlt"}

_FUSED_MLA_BASES = {
    "mla", "mls", "fmla", "fmls", "umlal", "smlal", "umlsl", "smlsl",
    "udot", "sdot", "usdot", "sudot", "bfmla", "bfmlalb", "bfmlalt",
}
_VEC_MEM_BASES = {
    "ld1", "st1", "ld2", "st2", "ld3", "st3", "ld4", "st4",
    "ld1r", "ld2r", "ld3r", "ld4r",
}
_MEM_BASES = {
    "ldr", "ldrb", "ldrh", "ldrsb", "ldrsh", "ldrsw", "ldp", "ldnp",
    "ldur", "ldurb", "ldurh", "ldursb", "ldursh", "ldursw",
    "ldxr", "ldaxr", "ldar", "ldarb", "ldarh",
    "str", "strb", "strh", "stp", "stnp", "stur", "sturb", "sturh",
    "stxr", "stlxr", "stlr", "stlrb", "stlrh",
    "ldadd", "ldadda", "ldaddl", "ldaddal", "cas", "casa", "casl", "casal",
    "swp", "swpa", "swpl", "swpal",
} | _VEC_MEM_BASES

_SCALAR_ALU_BASES = {
    "add", "adds", "adc", "adcs", "sub", "subs", "sbc", "sbcs",
    "mul", "madd", "msub", "mneg", "umull", "smull", "umaddl", "smaddl",
    "umulh", "smulh", "udiv", "sdiv",
    "and", "ands", "orr", "orn", "eor", "eon", "bic", "bics", "tst",
    "lsl", "lslv", "lsr", "lsrv", "asr", "asrv", "ror", "rorv",
    "mov", "movz", "movk", "movn", "mvn", "neg", "negs",
    "cmp", "cmn", "ccmp", "ccmn", "csel", "csinc", "csinv", "csneg",
    "cset", "csetm", "cinc", "cinv", "cneg",
    "ubfm", "sbfm", "bfm", "ubfx", "sbfx", "bfi", "bfxil", "extr",
    "sxtw", "sxth", "sxtb", "uxtw", "uxth", "uxtb",
    "clz", "cls", "rbit", "rev", "rev16", "rev32",
    "adr", "adrp", "nop",
}

_PANIC_TARGET_PATTERNS = (
    "kova_panic",
    "kova_index_fail",
    "kova_slice_fail",
    "kova_overflow",
    "kova_heap_signal_panic",
    "panic_bounds_check",
    "panic_const",
    "slice_end_index",
    "slice_start_index",
    "slice_index_order",
    "unwrap_failed",
    "expect_failed",
    "panicking",
    "stack_chk_fail",
    "_abort",
)

_ALLOC_TARGET_PATTERNS = (
    "kova_alloc",
    "kova_heap_checked_alloc",
    "kova__mi_malloc",
    "kova__mi_calloc",
    "kova__mi_realloc",
    "kova___mi_heap_malloc",
    "kova___mi_malloc",
    "kova___mi_arena_alloc",
    "kova___mi_os_alloc",
    "kova___mi_os_zalloc",
    "kova___mi_segment_page_alloc",
    "_mi_malloc",
    "_mi_calloc",
    "_mi_realloc",
    "_mi_arena_try_alloc",
    "_default_malloc",
    "_default_realloc",
    "__rust_alloc",
    "__rg_alloc",
    "_malloc",
    "_calloc",
    "_realloc",
    "_posix_memalign",
    "_aligned_alloc",
    "_valloc",
    "__Znwm",
    "__Znam",
)


def _mnemonic_base(mnemonic: str) -> str:
    if mnemonic.startswith("b."):
        return mnemonic
    if "." in mnemonic:
        return mnemonic.split(".", 1)[0]
    return mnemonic


def parse_size_m(binary_path: str) -> dict[str, Any]:
    """Parse `size -m <binary>` into segment/section byte footprints."""
    proc = subprocess.run(
        ["/usr/bin/size", "-m", binary_path],
        capture_output=True,
        text=True,
        check=True,
    )
    segments: dict[str, dict[str, Any]] = {}
    cur_seg: str | None = None
    total_vm = 0
    for line in proc.stdout.splitlines():
        m_seg = re.match(r"^Segment\s+(\S+):\s+(\d+)", line)
        if m_seg:
            cur_seg = m_seg.group(1)
            segments[cur_seg] = {"size_bytes": int(m_seg.group(2)), "sections": {}}
            continue
        m_sec = re.match(r"^\s+Section\s+(\S+):\s+(\d+)", line)
        if m_sec and cur_seg is not None:
            segments[cur_seg]["sections"][m_sec.group(1)] = int(m_sec.group(2))
            continue
        m_tot = re.match(r"^total\s+(\d+)", line)
        if m_tot:
            total_vm = int(m_tot.group(1))

    file_size = os.path.getsize(binary_path)
    text_seg = segments.get("__TEXT", {})
    data_const_seg = segments.get("__DATA_CONST", {})
    data_seg = segments.get("__DATA", {})
    linkedit_seg = segments.get("__LINKEDIT", {})
    return {
        "binary": binary_path,
        "file_size_bytes": file_size,
        "text_segment_bytes": text_seg.get("size_bytes", 0),
        "text_section_bytes": text_seg.get("sections", {}).get("__text", 0),
        "data_const_segment_bytes": data_const_seg.get("size_bytes", 0),
        "data_segment_bytes": data_seg.get("size_bytes", 0),
        "bss_bytes": data_seg.get("sections", {}).get("__bss", 0),
        "linkedit_bytes": linkedit_seg.get("size_bytes", 0),
        "total_vm_bytes": total_vm,
        "segments": segments,
    }


def list_text_symbols(binary_path: str) -> list[tuple[int, str, str]]:
    """Return sorted list of (addr, sym_type, name) for text symbols via `nm -n`."""
    proc = subprocess.run(
        ["/usr/bin/nm", "-n", binary_path],
        capture_output=True,
        text=True,
        check=False,
    )
    syms: list[tuple[int, str, str]] = []
    if proc.returncode != 0:
        return syms
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) == 3 and parts[1] in ("t", "T"):
            try:
                addr = int(parts[0], 16)
            except ValueError:
                continue
            syms.append((addr, parts[1], parts[2]))
    syms.sort(key=lambda x: x[0])
    return syms


def disassemble_binary(binary_path: str) -> tuple[dict[str, list[Inst]], bool]:
    """Disassemble (__TEXT,__text) via `otool -tV` into {symbol_name: [Inst, ...]}.

    Returns (functions_map, is_stripped).
    If the binary has no local symbols (e.g. pure-Kova `--release` built-in Mach-O),
    automatically segments instructions into synthetic functions `fn_0x<addr>` at
    ARM64 function prologue boundaries (`sub sp, sp, #...` / `stp x29, x30`).
    """
    proc = subprocess.run(
        ["/usr/bin/otool", "-tV", binary_path],
        capture_output=True,
        text=True,
        check=True,
    )
    funcs: dict[str, list[Inst]] = {}
    cur_sym: str | None = None
    unlabeled: list[Inst] = []
    seen_sym_headers = 0

    for line in proc.stdout.splitlines():
        if not line or line.endswith("(__TEXT,__text) section") or line.startswith(binary_path + ":"):
            continue
        m = _INST_RE.match(line)
        if m:
            addr = int(m.group(1), 16)
            mnemonic = m.group(2)
            rest = (m.group(3) or "").strip()
            if ";" in rest:
                ops_part, comment_part = rest.split(";", 1)
                operands = ops_part.strip()
                comment = comment_part.strip()
            else:
                operands = rest
                comment = ""
            inst = Inst(addr=addr, mnemonic=mnemonic, operands=operands, comment=comment, raw=line.strip())
            if cur_sym is None:
                unlabeled.append(inst)
            else:
                funcs.setdefault(cur_sym, []).append(inst)
        elif line.endswith(":") and not line[0].isspace():
            cur_sym = line[:-1].strip()
            seen_sym_headers += 1
            funcs.setdefault(cur_sym, [])

    # Check whether the binary is effectively stripped (no meaningful local symbols).
    is_stripped = (seen_sym_headers == 0) or (len(unlabeled) > 200 and seen_sym_headers <= 2)
    if unlabeled:
        # Segment unlabeled text instructions by ARM64 prologue starts.
        seg_funcs = _segment_stripped_text(unlabeled)
        funcs.update(seg_funcs)
    return funcs, is_stripped


def _segment_stripped_text(insts: list[Inst]) -> dict[str, list[Inst]]:
    """Split stripped ARM64 __text into synthetic functions at prologue boundaries."""
    starts: list[int] = [0]
    n = len(insts)
    for i in range(1, n):
        cur = insts[i]
        prev = insts[i - 1]
        is_prev_term = prev.mnemonic in ("ret", "retab", "brk", "udf") or prev.mnemonic == "b"
        is_prologue = (
            (cur.mnemonic == "sub" and cur.operands.startswith("sp, sp,"))
            or (cur.mnemonic == "stp" and cur.operands.startswith("x29, x30, [sp"))
            or (cur.mnemonic == "pacibsp")
        )
        if is_prologue and (is_prev_term or (i + 1 < n and insts[i + 1].operands.startswith("x29, x30"))):
            starts.append(i)
    starts.append(n)
    out: dict[str, list[Inst]] = {}
    for a, b in zip(starts, starts[1:]):
        chunk = insts[a:b]
        if chunk:
            out[f"fn_0x{chunk[0].addr:x}"] = chunk
    return out


def _branch_target_addr(inst: Inst) -> int | None:
    if inst.mnemonic not in _COND_BRANCHES and inst.mnemonic not in _UNCOND_BRANCHES:
        return None
    matches = _HEX_TARGET_RE.findall(inst.operands)
    if not matches:
        return None
    try:
        return int(matches[-1], 16)
    except ValueError:
        return None


def _call_target_name(inst: Inst) -> str:
    if inst.mnemonic not in _CALL_MNEMONICS:
        return ""
    if "symbol stub for:" in inst.comment:
        return inst.comment.split("symbol stub for:", 1)[1].strip()
    ops = inst.operands.strip().strip('"')
    return ops


def _is_panic_target(target_name: str) -> bool:
    low = target_name.lower()
    return any(pat in low for pat in _PANIC_TARGET_PATTERNS)


def _is_alloc_target(target_name: str) -> bool:
    low = target_name.lower()
    if not low:
        return False
    # Exact check for `_malloc` / `_calloc` / `_realloc` or known prefixes.
    for pat in _ALLOC_TARGET_PATTERNS:
        p = pat.lower()
        if p in ("_malloc", "_calloc", "_realloc"):
            if low == p or low.endswith(p) or f" {p}" in low:
                return True
        elif p in low:
            return True
    return False


def _is_neon_mem(inst: Inst) -> bool:
    base = _mnemonic_base(inst.mnemonic)
    if base in _VEC_MEM_BASES:
        return True
    if base in ("ldr", "str", "ldp", "stp", "ldur", "stur"):
        return bool(_Q_REG_RE.search(inst.operands))
    return False


def _is_neon_alu(inst: Inst) -> bool:
    if _is_neon_mem(inst):
        return False
    base = _mnemonic_base(inst.mnemonic)
    if base in _FUSED_MLA_BASES:
        return True
    if _VEC_LANE_SUFFIX_RE.search(inst.mnemonic):
        return True
    if base in (
        "addv", "addp", "uaddlv", "saddlv", "movi", "mvni", "dup", "ins",
        "umov", "smov", "fadd", "fsub", "fmul", "fdiv", "fmadd", "fmsub",
        "scvtf", "ucvtf", "fcvtzs", "fcvtzu", "fcvt", "fmov", "fcmp",
    ):
        return True
    if _VEC_REG_RE.search(inst.operands) and base not in _MEM_BASES:
        return True
    return False


def _is_mem(inst: Inst) -> bool:
    return _mnemonic_base(inst.mnemonic) in _MEM_BASES


def _is_scalar_alu(inst: Inst) -> bool:
    if _is_neon_alu(inst) or _is_mem(inst):
        return False
    if inst.mnemonic in _COND_BRANCHES or inst.mnemonic in _UNCOND_BRANCHES or inst.mnemonic in _CALL_MNEMONICS:
        return False
    return _mnemonic_base(inst.mnemonic) in _SCALAR_ALU_BASES


def _find_prologue_epilogue_indices(insts: list[Inst]) -> tuple[set[int], set[int]]:
    """Identify prologue and epilogue instruction indices so spills exclude frame setup."""
    n = len(insts)
    prologue: set[int] = set()
    i = 0
    while i < min(n, 24):
        ins = insts[i]
        m = ins.mnemonic
        ops = ins.operands
        if m in ("pacibsp", "bti"):
            prologue.add(i)
            i += 1
            continue
        if m == "sub" and ops.startswith("sp, sp,"):
            prologue.add(i)
            i += 1
            continue
        if m == "mov" and ops in ("x29, sp", "fp, sp"):
            prologue.add(i)
            i += 1
            continue
        if m == "add" and (ops.startswith("x29, sp,") or ops.startswith("fp, sp,")):
            prologue.add(i)
            i += 1
            continue
        if m in ("stp", "str") and _STACK_REF_RE.search(ops) and _CALLEE_SAVE_REG_RE.search(ops):
            prologue.add(i)
            i += 1
            continue
        break

    epilogue: set[int] = set()
    for idx, ins in enumerate(insts):
        if ins.mnemonic in ("ret", "retab"):
            epilogue.add(idx)
            j = idx - 1
            steps = 0
            while j >= 0 and steps < 24:
                pj = insts[j]
                pm = pj.mnemonic
                pops = pj.operands
                if pm == "add" and pops.startswith("sp, sp,"):
                    epilogue.add(j)
                    j -= 1
                    steps += 1
                    continue
                if pm == "mov" and pops in ("sp, x29", "sp, fp"):
                    epilogue.add(j)
                    j -= 1
                    steps += 1
                    continue
                if pm in ("ldp", "ldr") and _STACK_REF_RE.search(pops) and _CALLEE_SAVE_REG_RE.search(pops):
                    epilogue.add(j)
                    j -= 1
                    steps += 1
                    continue
                break
    return prologue, epilogue


def _build_panic_targets(insts: list[Inst], addr_to_idx: dict[int, int]) -> set[int]:
    """Return addresses within the function whose block leads straight to a panic/trap."""
    panic_addrs: set[int] = set()
    n = len(insts)
    for i in range(n):
        # Scan up to 10 straight-line instructions from i for an unconditional panic call/trap.
        for k in range(i, min(n, i + 10)):
            ins = insts[k]
            if ins.mnemonic in _TRAP_MNEMONICS:
                panic_addrs.add(insts[i].addr)
                break
            if ins.mnemonic in _CALL_MNEMONICS and _is_panic_target(_call_target_name(ins)):
                panic_addrs.add(insts[i].addr)
                break
            if ins.mnemonic in ("ret", "retab"):
                break
            if ins.mnemonic in _COND_BRANCHES:
                break
            if ins.mnemonic in _UNCOND_BRANCHES:
                t = _branch_target_addr(ins)
                if t is not None and t in addr_to_idx:
                    ti = addr_to_idx[t]
                    if ti != i:
                        # One hop check
                        for kk in range(ti, min(n, ti + 6)):
                            kins = insts[kk]
                            if kins.mnemonic in _TRAP_MNEMONICS or (
                                kins.mnemonic in _CALL_MNEMONICS
                                and _is_panic_target(_call_target_name(kins))
                            ):
                                panic_addrs.add(insts[i].addr)
                                break
                            if kins.mnemonic in ("ret", "retab") or kins.mnemonic in _COND_BRANCHES:
                                break
                break
    return panic_addrs


def _classify_slice(
    insts: list[Inst],
    *,
    exclude_spill_indices: set[int],
    panic_addrs: set[int],
    index_offset: int = 0,
    loop_bounds: tuple[int, int] | None = None,
) -> dict[str, Any]:
    total = len(insts)
    code_bytes = total * 4
    neon_alu = 0
    neon_mem = 0
    fused_mla = 0
    scalar_alu = 0
    scalar_mem = 0
    branches_cond = 0
    branches_uncond = 0
    calls = 0
    panic_checks = 0
    sp_spills = 0
    fp_spills = 0
    callees: list[str] = []
    alloc_calls: list[dict[str, Any]] = []
    panic_calls: list[dict[str, Any]] = []

    for local_i, ins in enumerate(insts):
        abs_i = index_offset + local_i
        base = _mnemonic_base(ins.mnemonic)

        if _is_neon_mem(ins):
            neon_mem += 1
        elif _is_neon_alu(ins):
            neon_alu += 1
            if base in _FUSED_MLA_BASES:
                fused_mla += 1
        elif _is_mem(ins):
            scalar_mem += 1
        elif _is_scalar_alu(ins):
            scalar_alu += 1

        if _is_mem(ins) and abs_i not in exclude_spill_indices:
            if _SP_REF_RE.search(ins.operands):
                sp_spills += 1
            elif _FP_REF_RE.search(ins.operands):
                fp_spills += 1

        if ins.mnemonic in _COND_BRANCHES:
            branches_cond += 1
            tgt = _branch_target_addr(ins)
            is_overflow_br = ins.mnemonic == "b.vs"
            leads_to_panic = tgt is not None and tgt in panic_addrs
            # If analyzing a loop body, only count as check guard if target exits loop into panic or is b.vs
            if is_overflow_br or leads_to_panic:
                if loop_bounds is None or tgt is None or tgt < loop_bounds[0] or tgt > loop_bounds[1]:
                    panic_checks += 1
        elif ins.mnemonic in _UNCOND_BRANCHES:
            branches_uncond += 1
        elif ins.mnemonic in _CALL_MNEMONICS:
            calls += 1
            cname = _call_target_name(ins)
            if cname and cname not in callees:
                callees.append(cname)
            if _is_panic_target(cname):
                panic_checks += 1
                panic_calls.append({"addr": f"0x{ins.addr:x}", "target": cname})
            if _is_alloc_target(cname):
                alloc_calls.append({"addr": f"0x{ins.addr:x}", "target": cname})
        elif ins.mnemonic in _TRAP_MNEMONICS:
            panic_checks += 1
            panic_calls.append({"addr": f"0x{ins.addr:x}", "target": ins.mnemonic})

    neon_total = neon_alu + neon_mem
    mem_total = neon_mem + scalar_mem
    stack_spills_total = sp_spills + fp_spills
    return {
        "instructions": total,
        "code_bytes": code_bytes,
        "icache_lines_64b": math.ceil(code_bytes / 64) if code_bytes else 0,
        "icache_lines_128b": math.ceil(code_bytes / 128) if code_bytes else 0,
        "neon_alu_ops": neon_alu,
        "neon_mem_ops": neon_mem,
        "neon_total_ops": neon_total,
        "neon_density_pct": round((100.0 * neon_total / total), 2) if total else 0.0,
        "fused_mla_ops": fused_mla,
        "scalar_alu_ops": scalar_alu,
        "scalar_mem_ops": scalar_mem,
        "total_mem_ops": mem_total,
        "stack_spills_total": stack_spills_total,
        "stack_spills_sp": sp_spills,
        "stack_spills_fp_x29": fp_spills,
        "branches_cond": branches_cond,
        "branches_uncond": branches_uncond,
        "branches_total": branches_cond + branches_uncond,
        "calls": calls,
        "panic_or_check_guards": panic_checks,
        "callees": callees,
        "alloc_calls": alloc_calls,
        "zero_alloc_verified": len(alloc_calls) == 0,
        "panic_calls": panic_calls,
    }


def _trim_literal_pools(insts: list[Inst]) -> list[Inst]:
    """Exclude unreachable trailing inline string/constant pools and alignment `udf` padding."""
    if not insts:
        return insts
    # If function uses indirect register branch (e.g. jump table), only trim trailing .long/udf padding.
    has_indirect_br = any(ins.mnemonic in ("br", "braa", "brab") for ins in insts)
    if has_indirect_br:
        end = len(insts)
        while end > 0 and (
            insts[end - 1].mnemonic.startswith(".")
            or insts[end - 1].mnemonic in ("udf", "nop")
        ):
            end -= 1
        return insts[:end] if end > 0 else insts

    addr_to_idx = {ins.addr: i for i, ins in enumerate(insts)}
    n = len(insts)
    reachable: set[int] = set()
    stack = [0]
    while stack:
        i = stack.pop()
        if i < 0 or i >= n or i in reachable:
            continue
        ins = insts[i]
        if ins.mnemonic.startswith("."):
            continue
        reachable.add(i)
        m = ins.mnemonic
        if m in ("ret", "retab", "brk", "udf", "hlt"):
            continue
        if m in _UNCOND_BRANCHES:
            tgt = _branch_target_addr(ins)
            if tgt is not None and tgt in addr_to_idx:
                stack.append(addr_to_idx[tgt])
            continue
        if m in _COND_BRANCHES:
            tgt = _branch_target_addr(ins)
            if tgt is not None and tgt in addr_to_idx:
                stack.append(addr_to_idx[tgt])
            stack.append(i + 1)
            continue
        if m in _CALL_MNEMONICS:
            if _is_panic_target(_call_target_name(ins)):
                # Panic call does not return, though next instruction may be brk #0x1; stop here.
                continue
            stack.append(i + 1)
            continue
        stack.append(i + 1)

    trimmed = [insts[i] for i in range(n) if i in reachable]
    return trimmed if trimmed else insts


def analyze_function(symbol: str, insts: list[Inst]) -> dict[str, Any]:
    """Produce a full ARM64 microarchitecture profile for one disassembled function."""
    if not insts:
        raise ValueError(f"Empty instruction stream for symbol {symbol}")
    insts = _trim_literal_pools(insts)
    addr_to_idx = {ins.addr: i for i, ins in enumerate(insts)}
    fn_start = insts[0].addr
    fn_end = insts[-1].addr
    prologue, epilogue = _find_prologue_epilogue_indices(insts)
    exclude_spills = prologue | epilogue
    panic_addrs = _build_panic_targets(insts, addr_to_idx)

    whole = _classify_slice(
        insts,
        exclude_spill_indices=exclude_spills,
        panic_addrs=panic_addrs,
        index_offset=0,
    )

    # Detect natural inner loops via backward branches (target_addr < branch_addr, within function).
    raw_loops: list[tuple[int, int, str]] = []
    for idx, ins in enumerate(insts):
        if ins.mnemonic in _COND_BRANCHES or ins.mnemonic in _UNCOND_BRANCHES:
            tgt = _branch_target_addr(ins)
            if tgt is not None and fn_start <= tgt < ins.addr and tgt in addr_to_idx:
                t_idx = addr_to_idx[tgt]
                raw_loops.append((t_idx, idx, ins.mnemonic))

    # Deduplicate overlapping back-edges with the same header by keeping the tightest/outer spans clearly.
    seen_spans: set[tuple[int, int]] = set()
    loops: list[dict[str, Any]] = []
    for t_idx, b_idx, b_mnem in sorted(raw_loops, key=lambda x: (x[1] - x[0], x[0])):
        if (t_idx, b_idx) in seen_spans:
            continue
        seen_spans.add((t_idx, b_idx))
        body = insts[t_idx : b_idx + 1]
        metrics = _classify_slice(
            body,
            exclude_spill_indices=exclude_spills,
            panic_addrs=panic_addrs,
            index_offset=t_idx,
            loop_bounds=(body[0].addr, body[-1].addr),
        )
        # Skip degenerate panic/cleanup loops if any.
        loop_info = {
            "start_addr": f"0x{body[0].addr:x}",
            "end_addr": f"0x{body[-1].addr:x}",
            "backedge_mnemonic": b_mnem,
            "is_innermost": True,
            **metrics,
            "disasm": [ins.raw for ins in body[:80]],
        }
        loops.append(loop_info)

    # Mark loops that strictly enclose another loop as non-innermost.
    for i, li in enumerate(loops):
        si, ei = int(li["start_addr"], 16), int(li["end_addr"], 16)
        for j, lj in enumerate(loops):
            if i == j:
                continue
            sj, ej = int(lj["start_addr"], 16), int(lj["end_addr"], 16)
            if si <= sj and ej <= ei and (si < sj or ej < ei):
                li["is_innermost"] = False
                break

    # Select primary hotspot inner loop:
    # 1) Among innermost loops, prefer NEON-bearing loop (most NEON ops),
    # 2) Otherwise prefer the innermost loop with the most work instructions (excluding tiny 2-3 inst spin/tail if a main loop exists).
    primary_loop: dict[str, Any] | None = None
    if loops:
        innermost = [lp for lp in loops if lp["is_innermost"]] or loops
        neon_loops = [lp for lp in innermost if lp["neon_total_ops"] > 0]
        if neon_loops:
            # Prefer highest fused_mla, then highest neon_total_ops, then tightest instruction count
            primary_loop = sorted(
                neon_loops,
                key=lambda lp: (-lp["fused_mla_ops"], -lp["neon_total_ops"], lp["instructions"]),
            )[0]
        else:
            # Prefer a substantial loop (>= 4 instructions) with highest instruction count among innermost loops
            primary_loop = sorted(
                innermost,
                key=lambda lp: (-(1 if lp["instructions"] >= 4 else 0), -lp["total_mem_ops"], -lp["instructions"]),
            )[0]

    return {
        "symbol": symbol,
        "start_addr": f"0x{fn_start:x}",
        "end_addr": f"0x{fn_end:x}",
        "prologue_instructions": len(prologue),
        "epilogue_instructions": len(epilogue),
        "function": whole,
        "loop_count": len(loops),
        "primary_loop": primary_loop,
        "loops": loops,
    }


def resolve_symbol(funcs: dict[str, list[Inst]], query: str | None) -> tuple[str, list[Inst]]:
    """Resolve a target symbol by exact name, substring match, or hottest auto-detection."""
    if not funcs:
        raise ValueError("No functions found in disassembly")
    if query is None or query == "auto":
        # Pick the hottest function: prioritize functions with NEON loops, else largest inner loop.
        best_sym = None
        best_score = (-1, -1, -1)
        for sym, insts in funcs.items():
            if len(insts) < 4:
                continue
            prof = analyze_function(sym, insts)
            lp = prof["primary_loop"]
            if lp is None:
                continue
            score = (lp["fused_mla_ops"], lp["neon_total_ops"], lp["instructions"])
            if score > best_score:
                best_score = score
                best_sym = sym
        if best_sym is not None:
            return best_sym, funcs[best_sym]
        largest = max(funcs.items(), key=lambda kv: len(kv[1]))
        return largest

    # 1) Explicit exact symbol match when caller prefixes `_` or includes `::`
    if query.startswith("_") or "::" in query:
        for cand in (query, f"_{query}"):
            if cand in funcs:
                return cand, funcs[cand]

    # 2) Prefer qualified implementation `_pkg::fn` / `_pkg::Type.fn` over thin C trampoline `_fn`
    qual_matches = [
        (sym, insts)
        for sym, insts in funcs.items()
        if sym.endswith(f"::{query}") or sym.endswith(f".{query}")
    ]
    if qual_matches:
        qual_matches.sort(key=lambda kv: len(kv[1]), reverse=True)
        return qual_matches[0]

    # 3) Exact C/unqualified symbol match (`_dot_c`, `dot_c`)
    for cand in (query, f"_{query}"):
        if cand in funcs:
            return cand, funcs[cand]

    # 4) Substring fallback
    matches = [(sym, insts) for sym, insts in funcs.items() if query in sym]
    if not matches:
        # Case-insensitive fallback
        qlow = query.lower()
        matches = [(sym, insts) for sym, insts in funcs.items() if qlow in sym.lower()]
    if not matches:
        avail = ", ".join(list(funcs.keys())[:15])
        raise KeyError(f"Symbol matching '{query}' not found. Sample symbols: {avail}")

    def _rank(item: tuple[str, list[Inst]]) -> tuple[int, int, int]:
        sym, insts = item
        is_exact_tail = 1 if (sym.endswith(f"::{query}") or sym.endswith(f".{query}") or sym == f"_{query}") else 0
        is_kova_impl = 1 if "::" in sym else 0
        return (is_exact_tail, is_kova_impl, len(insts))

    matches.sort(key=_rank, reverse=True)
    return matches[0]


def inspect_binary(binary_path: str, fn_query: str | None = None) -> dict[str, Any]:
    """Disassemble a binary and inspect one target (or auto-matched hot) function."""
    funcs, is_stripped = disassemble_binary(binary_path)
    sym, insts = resolve_symbol(funcs, fn_query)
    profile = analyze_function(sym, insts)
    size_info = parse_size_m(binary_path)
    return {
        "binary": os.path.abspath(binary_path),
        "is_stripped": is_stripped,
        "total_functions_disassembled": len(funcs),
        "binary_size": size_info,
        "profile": profile,
    }


def compare_binaries(
    left_bin: str,
    right_bin: str,
    left_fn: str | None,
    right_fn: str | None,
) -> dict[str, Any]:
    """Compare ARM64 microarchitecture profiles of two compiled functions side-by-side."""
    left = inspect_binary(left_bin, left_fn)
    right = inspect_binary(right_bin, right_fn or left_fn)

    lf = left["profile"]["function"]
    rf = right["profile"]["function"]
    ll = left["profile"]["primary_loop"]
    rl = right["profile"]["primary_loop"]

    delta: dict[str, Any] = {
        "function_instructions_delta": rf["instructions"] - lf["instructions"],
        "function_code_bytes_delta": rf["code_bytes"] - lf["code_bytes"],
        "function_panic_guards_delta": rf["panic_or_check_guards"] - lf["panic_or_check_guards"],
        "function_stack_spills_delta": rf["stack_spills_total"] - lf["stack_spills_total"],
    }
    if ll and rl:
        delta["loop_instructions_delta"] = rl["instructions"] - ll["instructions"]
        delta["loop_code_bytes_delta"] = rl["code_bytes"] - ll["code_bytes"]
        delta["loop_fused_mla_delta"] = rl["fused_mla_ops"] - ll["fused_mla_ops"]
        delta["loop_neon_ops_delta"] = rl["neon_total_ops"] - ll["neon_total_ops"]
        delta["loop_panic_guards_delta"] = rl["panic_or_check_guards"] - ll["panic_or_check_guards"]
        delta["loop_stack_spills_delta"] = rl["stack_spills_total"] - ll["stack_spills_total"]
        if ll["instructions"] > 0:
            delta["loop_instruction_ratio_right_over_left"] = round(
                rl["instructions"] / ll["instructions"], 3
            )

    return {
        "left": left,
        "right": right,
        "delta": delta,
    }
