#!/usr/bin/env python3
"""Randomized multi-domain property test for libs/gpu_tokens and libs/slot_arena.

Generates an isolated Kova test package in mktemp -d importing both `gpu_tokens`
and `slot_arena`, mixing two explicit manual domains (`with_domain(1)`,
`with_domain(2)`) with four automatic `new_unique()` instances per library.
The 12 rings and 12 slot tables execute deterministic randomized operation traces;
within each library, the harness checks pairwise namespace disjointness and sampled
cross-domain rejection, comparing every transition against an independent Python
reference oracle under both `kova test --sanitize` and `kova test --release`.

Scope: sequential CPU-model transitions. Concurrent allocation, duplicate manual
IDs, direct state constructors, cross-library ID uniqueness and live GPU execution
are not covered by this harness.

Supports --seeds, --steps, --mode-timeout, --json, and --evidence-out=<path> (`kova-evidence-v1`).
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import math
import os
import platform
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


SCHEMA_EVIDENCE = "kova-evidence-v1"
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
DEFAULT_SEEDS = [101, 2026, 4242, 99991]
DEFAULT_STEPS_PER_DOMAIN = 250  # 250 GPU steps + 250 slot_arena steps = 500 steps/seed
DEFAULT_MODE_TIMEOUT = 120.0
NUM_EXPLICIT_ALLOCATORS = 2  # with_domain(1), with_domain(2)
NUM_AUTO_ALLOCATORS = 4  # 4x new_unique()
NUM_ALLOCATORS = NUM_EXPLICIT_ALLOCATORS + NUM_AUTO_ALLOCATORS  # 6 disjoint domains (2 explicit + 4 auto)
RINGS_PER_ALLOC = 2
NUM_RINGS = NUM_ALLOCATORS * RINGS_PER_ALLOC  # 12 rings across 6 disjoint domains
TABLES_PER_ALLOC = 2
NUM_TABLES = NUM_ALLOCATORS * TABLES_PER_ALLOC  # 12 tables across 6 disjoint domains
SLOT_CAP = 6
SLOT_NONE = 4294967295
U32_MAX = 4294967295
U64_MAX = 18446744073709551615
AUTO_DOMAIN_BIT = 9223372036854775808  # 0x8000_0000_0000_0000 (1 << 63)

# GPU opcodes
GPU_OP_ACQUIRE_PASS_COMMIT = 0
GPU_OP_CROSS_ABORT_RECOVER_ABORT = 1
GPU_OP_CROSS_ABORT_RECOVER_COMMIT = 2
GPU_OP_COMPLETE_RECEIPT = 3
GPU_OP_RESET_RING = 4

# GPU expected outcome codes
GPU_RES_OK = 0
GPU_RES_RING_FULL = 1
GPU_RES_RING_BUSY = 2
GPU_RES_INVALID_TOKEN = 3

# Slot arena opcodes
SLOT_OP_ALLOC = 0
SLOT_OP_LOOKUP_META = 1
SLOT_OP_FREE = 2
SLOT_OP_RESET = 3


def next_slot_gen_oracle(gen: int) -> int:
    if gen == 0 or gen == U32_MAX:
        return 1
    return gen + 1


def pack_slot_gens(gens: list[int]) -> int:
    """Lossless bijective decimal packing of 6 small slot generations (< 1000 each)."""
    val = 0
    mult = 1
    for g in gens:
        assert 0 <= g < 1000, f"slot generation {g} exceeded packing radix 1000"
        val += g * mult
        mult *= 1000
    return val


def pack_slot_links(links: list[int]) -> int:
    """Lossless packing: six radix-7 digits, with 6 representing SLOT_NONE."""
    if len(links) != SLOT_CAP or any(link != SLOT_NONE and not 0 <= link < SLOT_CAP for link in links):
        raise ValueError(f"invalid slot oracle links: {links!r}")
    return sum((SLOT_CAP if link == SLOT_NONE else link) * (SLOT_CAP + 1) ** i for i, link in enumerate(links))


@dataclasses.dataclass
class OracleRing:
    dom_idx: int
    ring_id: int
    epoch: int = 1
    busy: list[bool] = dataclasses.field(default_factory=lambda: [False, False, False])
    slot_gens: list[int] = dataclasses.field(default_factory=lambda: [0, 0, 0])
    next_slot: int = 0
    frame_seq: int = 0

    def in_flight(self) -> int:
        return sum(1 for b in self.busy if b)

    def busy_mask(self) -> int:
        return (1 if self.busy[0] else 0) | (2 if self.busy[1] else 0) | (4 if self.busy[2] else 0)

    def acquire(self) -> tuple[int, int, int] | None:
        slot = self.next_slot % 3
        if self.busy[slot] or self.slot_gens[slot] == U64_MAX:
            return None
        next_gen = self.slot_gens[slot] + 1
        self.busy[slot] = True
        self.slot_gens[slot] = next_gen
        self.next_slot = (slot + 1) % 3
        if self.frame_seq < U64_MAX:
            self.frame_seq += 1
        return slot, next_gen, self.frame_seq

    def complete(self, dom_idx: int, ring_id: int, epoch: int, slot: int, gen: int) -> bool:
        if (
            dom_idx != self.dom_idx
            or ring_id != self.ring_id
            or epoch != self.epoch
            or slot >= 3
            or not self.busy[slot]
            or gen == 0
            or self.slot_gens[slot] != gen
        ):
            return False
        self.busy[slot] = False
        return True

    def reset(self) -> int:
        if any(self.busy):
            return GPU_RES_RING_BUSY
        self.epoch += 1
        for i in range(3):
            self.slot_gens[i] += 1
        self.next_slot = 0
        return GPU_RES_OK


@dataclasses.dataclass
class OracleReceipt:
    ring_idx: int
    dom_idx: int
    ring_id: int
    epoch: int
    slot: int
    gen: int
    frame_seq: int
    draw_calls: int
    live: bool = True


@dataclasses.dataclass
class OracleSlotTable:
    dom_idx: int
    owner_id: int
    epoch: int = 1
    free_head: int = 0
    live_count: int = 0
    gens: list[int] = dataclasses.field(default_factory=lambda: [1] * SLOT_CAP)
    occupied: list[bool] = dataclasses.field(default_factory=lambda: [False] * SLOT_CAP)
    next_free: list[int] = dataclasses.field(
        default_factory=lambda: [1, 2, 3, 4, 5, SLOT_NONE]
    )

    def occ_mask(self) -> int:
        m = 0
        for i, o in enumerate(self.occupied):
            if o:
                m |= 1 << i
        return m

    def gen_packed(self) -> int:
        return pack_slot_gens(self.gens)

    def alloc(self) -> tuple[int, int] | None:
        if self.free_head == SLOT_NONE:
            return None
        idx = self.free_head
        if idx >= SLOT_CAP or self.occupied[idx]:
            return None
        g = self.gens[idx]
        self.occupied[idx] = True
        self.free_head = self.next_free[idx]
        self.live_count += 1
        return idx, g

    def is_valid(self, dom_idx: int, owner_id: int, epoch: int, idx: int, gen: int) -> bool:
        return (
            dom_idx == self.dom_idx
            and owner_id == self.owner_id
            and epoch == self.epoch
            and idx < SLOT_CAP
            and self.occupied[idx]
            and self.gens[idx] == gen
        )

    def free(self, dom_idx: int, owner_id: int, epoch: int, idx: int, gen: int) -> bool:
        if not self.is_valid(dom_idx, owner_id, epoch, idx, gen):
            return False
        self.occupied[idx] = False
        self.gens[idx] = next_slot_gen_oracle(self.gens[idx])
        self.next_free[idx] = self.free_head
        self.free_head = idx
        self.live_count -= 1
        return True

    def reset(self) -> None:
        for i in range(SLOT_CAP):
            self.gens[i] = next_slot_gen_oracle(self.gens[i])
            self.occupied[i] = False
            self.next_free[i] = i + 1 if i + 1 < SLOT_CAP else SLOT_NONE
        self.epoch += 1
        self.free_head = 0
        self.live_count = 0


@dataclasses.dataclass
class OracleSlotHandle:
    table_idx: int
    dom_idx: int
    owner_id: int
    epoch: int
    index: int
    gen: int


def generate_gpu_trace(seed: int, steps: int) -> tuple[list[dict[str, int]], dict[str, int]]:
    """Generate a deterministic randomized GPU multi-domain trace with full oracle expectations."""
    rng = random.Random(seed)
    rings = [
        OracleRing(dom_idx=i // RINGS_PER_ALLOC, ring_id=(i % RINGS_PER_ALLOC) + 1)
        for i in range(NUM_RINGS)
    ]
    receipts: list[OracleReceipt] = []
    trace: list[dict[str, int]] = []
    stats = {
        "acquire_commit_ok": 0,
        "acquire_ring_full": 0,
        "cross_abort_recover_abort": 0,
        "cross_abort_recover_commit": 0,
        "complete_valid": 0,
        "complete_rejected_cross_domain": 0,
        "complete_rejected_explicit_vs_auto": 0,
        "complete_rejected_cross_ring": 0,
        "complete_rejected_prior_epoch": 0,
        "complete_rejected_stale_or_double": 0,
        "cross_abort_explicit_vs_auto": 0,
        "reset_busy_refused": 0,
        "reset_drained_ok": 0,
        "zero_vertex_draws_tested": 0,
    }

    # Pending scripted follow-up steps (used to deterministically guarantee drain -> reset ->
    # reacquire -> stale prior-epoch receipt attacks happen frequently on every seed).
    pending: list[tuple[int, int, int, int]] = []

    def is_explicit_dom(dom_idx: int) -> bool:
        return dom_idx < NUM_EXPLICIT_ALLOCATORS

    def pick_wrong_ring(r: int) -> int:
        # 45% explicit <-> automatic cross-domain ring with IDENTICAL ring_id (exact R1-12 mixed-namespace attack!)
        # 25% any cross-domain ring with IDENTICAL ring_id
        # 30% same-domain different ring_id or arbitrary other ring
        p = rng.random()
        if p < 0.45:
            opp_ns = [
                i
                for i in range(NUM_RINGS)
                if i != r
                and rings[i].ring_id == rings[r].ring_id
                and is_explicit_dom(rings[i].dom_idx) != is_explicit_dom(rings[r].dom_idx)
            ]
            if opp_ns:
                return rng.choice(opp_ns)
        if p < 0.70:
            same_id_others = [i for i in range(NUM_RINGS) if i != r and rings[i].ring_id == rings[r].ring_id]
            return rng.choice(same_id_others)
        others = [i for i in range(NUM_RINGS) if i != r]
        return rng.choice(others)

    for step in range(steps):
        if pending:
            op, r, aux, draw_cfg = pending.pop(0)
        else:
            r = rng.randrange(NUM_RINGS)
            roll = rng.random()
            # Periodically schedule an explicit drain -> reset -> reacquire -> stale attack sequence
            if roll < 0.08 and len(pending) == 0 and step + 6 < steps:
                prior_for_r = [idx for idx, rec in enumerate(receipts) if rec.ring_idx == r]
                live_for_r = [idx for idx, rec in enumerate(receipts) if rec.ring_idx == r and rec.live]
                if prior_for_r:
                    for lidx in live_for_r:
                        pending.append((GPU_OP_COMPLETE_RECEIPT, r, lidx, 0))
                    pending.append((GPU_OP_RESET_RING, r, 0, 0))
                    pending.append((GPU_OP_ACQUIRE_PASS_COMMIT, r, 0, 2))
                    pending.append((GPU_OP_COMPLETE_RECEIPT, r, rng.choice(prior_for_r), 0))
                    op, r, aux, draw_cfg = pending.pop(0)
                else:
                    op, aux, draw_cfg = GPU_OP_ACQUIRE_PASS_COMMIT, 0, rng.randint(0, 4)
            elif roll < 0.36:
                op = GPU_OP_ACQUIRE_PASS_COMMIT
                aux = 0
                # 0..4 valid draws; bit 8 signals inserting a vertices==0 no-op draw check
                draw_cfg = rng.randint(1, 4) | (16 if rng.random() < 0.35 else 0)
            elif roll < 0.52:
                op = GPU_OP_CROSS_ABORT_RECOVER_ABORT
                aux = pick_wrong_ring(r)
                draw_cfg = rng.randint(1, 3)
            elif roll < 0.62:
                op = GPU_OP_CROSS_ABORT_RECOVER_COMMIT
                aux = pick_wrong_ring(r)
                draw_cfg = rng.randint(1, 3)
            elif roll < 0.86 and receipts:
                op = GPU_OP_COMPLETE_RECEIPT
                sub = rng.random()
                live_idxs = [i for i, rec in enumerate(receipts) if rec.live]
                same_epoch_stale = [
                    i
                    for i, rec in enumerate(receipts)
                    if not rec.live and rec.epoch == rings[rec.ring_idx].epoch
                ]
                prior_epoch_idxs = [
                    i
                    for i, rec in enumerate(receipts)
                    if rec.epoch != rings[rec.ring_idx].epoch
                ]
                if sub < 0.38 and live_idxs:
                    aux = rng.choice(live_idxs)
                    r = receipts[aux].ring_idx
                elif sub < 0.62 and receipts:
                    # Cross-domain attack: receipt from another domain with SAME ring_id,
                    # strongly biasing explicit <-> automatic namespace pairs!
                    aux = rng.randrange(len(receipts))
                    rec = receipts[aux]
                    opp_cands = [
                        i
                        for i in range(NUM_RINGS)
                        if rings[i].dom_idx != rec.dom_idx
                        and rings[i].ring_id == rec.ring_id
                        and is_explicit_dom(rings[i].dom_idx) != is_explicit_dom(rec.dom_idx)
                    ]
                    if opp_cands and rng.random() < 0.65:
                        r = rng.choice(opp_cands)
                    else:
                        cands = [
                            i
                            for i in range(NUM_RINGS)
                            if rings[i].dom_idx != rec.dom_idx and rings[i].ring_id == rec.ring_id
                        ]
                        r = rng.choice(cands)
                elif sub < 0.74 and receipts:
                    # Same-domain cross-ring attack: receipt from sibling ring in SAME domain!
                    aux = rng.randrange(len(receipts))
                    rec = receipts[aux]
                    cands = [
                        i
                        for i in range(NUM_RINGS)
                        if rings[i].dom_idx == rec.dom_idx and rings[i].ring_id != rec.ring_id
                    ]
                    r = rng.choice(cands)
                elif sub < 0.88 and same_epoch_stale:
                    aux = rng.choice(same_epoch_stale)
                    r = receipts[aux].ring_idx
                elif prior_epoch_idxs:
                    aux = rng.choice(prior_epoch_idxs)
                    r = receipts[aux].ring_idx
                else:
                    aux = rng.randrange(len(receipts))
                    r = rng.randrange(NUM_RINGS)
                draw_cfg = 0
            else:
                op = GPU_OP_RESET_RING
                # Bias toward testing BOTH busy rings (R5-03) and drained rings
                busy_rings = [i for i in range(NUM_RINGS) if rings[i].in_flight() > 0]
                idle_rings = [i for i in range(NUM_RINGS) if rings[i].in_flight() == 0]
                if busy_rings and (not idle_rings or rng.random() < 0.55):
                    r = rng.choice(busy_rings)
                elif idle_rings:
                    r = rng.choice(idle_rings)
                aux = 0
                draw_cfg = 0

        ring = rings[r]
        exp_res = GPU_RES_OK
        exp_slot = 0
        exp_gen = 0
        exp_draws = 0
        exp_rec_idx = 0

        if op == GPU_OP_ACQUIRE_PASS_COMMIT:
            valid_draws = draw_cfg & 15
            has_zero_draw = (draw_cfg & 16) != 0
            acq = ring.acquire()
            if acq is None:
                exp_res = GPU_RES_RING_FULL
                stats["acquire_ring_full"] += 1
            else:
                slot, gen, fseq = acq
                exp_res = GPU_RES_OK
                exp_slot = slot
                exp_gen = gen
                exp_draws = valid_draws
                exp_rec_idx = len(receipts)
                receipts.append(
                    OracleReceipt(
                        ring_idx=r,
                        dom_idx=ring.dom_idx,
                        ring_id=ring.ring_id,
                        epoch=ring.epoch,
                        slot=slot,
                        gen=gen,
                        frame_seq=fseq,
                        draw_calls=valid_draws,
                        live=True,
                    )
                )
                stats["acquire_commit_ok"] += 1
                if has_zero_draw:
                    stats["zero_vertex_draws_tested"] += 1

        elif op == GPU_OP_CROSS_ABORT_RECOVER_ABORT:
            acq = ring.acquire()
            if acq is None:
                exp_res = GPU_RES_RING_FULL
                stats["acquire_ring_full"] += 1
            else:
                slot, gen, _ = acq
                # Wrong ring aux MUST fail and leave rings[aux] untouched.
                # True owning ring r MUST succeed and release slot!
                assert not rings[aux].complete(ring.dom_idx, ring.ring_id, ring.epoch, slot, gen)
                assert ring.complete(ring.dom_idx, ring.ring_id, ring.epoch, slot, gen)
                exp_res = GPU_RES_OK
                exp_slot = slot
                exp_gen = gen
                exp_draws = draw_cfg & 15
                stats["cross_abort_recover_abort"] += 1
                if is_explicit_dom(ring.dom_idx) != is_explicit_dom(rings[aux].dom_idx):
                    stats["cross_abort_explicit_vs_auto"] += 1

        elif op == GPU_OP_CROSS_ABORT_RECOVER_COMMIT:
            acq = ring.acquire()
            if acq is None:
                exp_res = GPU_RES_RING_FULL
                stats["acquire_ring_full"] += 1
            else:
                slot, gen, fseq = acq
                assert not rings[aux].complete(ring.dom_idx, ring.ring_id, ring.epoch, slot, gen)
                valid_draws = draw_cfg & 15
                exp_res = GPU_RES_OK
                exp_slot = slot
                exp_gen = gen
                exp_draws = valid_draws
                exp_rec_idx = len(receipts)
                receipts.append(
                    OracleReceipt(
                        ring_idx=r,
                        dom_idx=ring.dom_idx,
                        ring_id=ring.ring_id,
                        epoch=ring.epoch,
                        slot=slot,
                        gen=gen,
                        frame_seq=fseq,
                        draw_calls=valid_draws,
                        live=True,
                    )
                )
                stats["cross_abort_recover_commit"] += 1
                if is_explicit_dom(ring.dom_idx) != is_explicit_dom(rings[aux].dom_idx):
                    stats["cross_abort_explicit_vs_auto"] += 1

        elif op == GPU_OP_COMPLETE_RECEIPT:
            rec = receipts[aux]
            ok = ring.complete(rec.dom_idx, rec.ring_id, rec.epoch, rec.slot, rec.gen)
            if ok:
                rec.live = False
                exp_res = GPU_RES_OK
                stats["complete_valid"] += 1
            else:
                exp_res = GPU_RES_INVALID_TOKEN
                if rec.dom_idx != ring.dom_idx:
                    stats["complete_rejected_cross_domain"] += 1
                    if is_explicit_dom(rec.dom_idx) != is_explicit_dom(ring.dom_idx):
                        stats["complete_rejected_explicit_vs_auto"] += 1
                elif rec.ring_id != ring.ring_id:
                    stats["complete_rejected_cross_ring"] += 1
                elif rec.epoch != ring.epoch:
                    stats["complete_rejected_prior_epoch"] += 1
                else:
                    stats["complete_rejected_stale_or_double"] += 1

        elif op == GPU_OP_RESET_RING:
            exp_res = ring.reset()
            if exp_res == GPU_RES_RING_BUSY:
                stats["reset_busy_refused"] += 1
            else:
                for rec in receipts:
                    if rec.ring_idx == r:
                        rec.live = False
                stats["reset_drained_ok"] += 1

        trace.append(
            {
                "op": op,
                "r": r,
                "aux": aux,
                "draw_cfg": draw_cfg,
                "exp_res": exp_res,
                "exp_epoch": ring.epoch,
                "exp_busy_mask": ring.busy_mask(),
                "exp_in_flight": ring.in_flight(),
                "exp_next_slot": ring.next_slot,
                "exp_frame_seq": ring.frame_seq,
                "exp_g0": ring.slot_gens[0],
                "exp_g1": ring.slot_gens[1],
                "exp_g2": ring.slot_gens[2],
                "exp_slot": exp_slot,
                "exp_gen": exp_gen,
                "exp_draws": exp_draws,
                "exp_rec_idx": exp_rec_idx,
            }
        )

    return trace, stats


def generate_slot_trace(seed: int, steps: int) -> tuple[list[dict[str, int]], dict[str, int]]:
    """Generate a deterministic randomized multi-domain slot_arena trace with full oracle expectations."""
    rng = random.Random(seed ^ 0x5A5A5A5A)
    tables = [
        OracleSlotTable(dom_idx=i // TABLES_PER_ALLOC, owner_id=(i % TABLES_PER_ALLOC) + 1)
        for i in range(NUM_TABLES)
    ]
    handles: list[OracleSlotHandle] = []
    trace: list[dict[str, int]] = []
    stats = {
        "alloc_ok": 0,
        "alloc_full": 0,
        "lookup_valid": 0,
        "lookup_rejected_cross_domain": 0,
        "lookup_rejected_explicit_vs_auto": 0,
        "lookup_rejected_cross_table": 0,
        "lookup_rejected_prior_epoch": 0,
        "lookup_rejected_stale_gen": 0,
        "free_ok": 0,
        "free_rejected_cross_domain": 0,
        "free_rejected_explicit_vs_auto": 0,
        "free_rejected_cross_table": 0,
        "free_rejected_prior_epoch": 0,
        "free_rejected_stale_or_double": 0,
        "reset_ok": 0,
    }

    pending: list[tuple[int, int, int]] = []

    def is_explicit_dom(dom_idx: int) -> bool:
        return dom_idx < NUM_EXPLICIT_ALLOCATORS

    for step in range(steps):
        if pending:
            op, t, aux = pending.pop(0)
        else:
            t = rng.randrange(NUM_TABLES)
            roll = rng.random()
            # Periodically schedule reset -> realloc slot 0 -> attack with prior-epoch handle
            if roll < 0.05 and len(pending) == 0 and step + 4 < steps:
                prior = [i for i, h in enumerate(handles) if h.table_idx == t]
                if prior:
                    hidx = rng.choice(prior)
                    pending.append((SLOT_OP_RESET, t, 0))
                    pending.append((SLOT_OP_ALLOC, t, 0))
                    pending.append((SLOT_OP_LOOKUP_META, t, hidx))
                    pending.append((SLOT_OP_FREE, t, hidx))
                    op, t, aux = pending.pop(0)
                else:
                    op, aux = SLOT_OP_ALLOC, 0
            elif roll < 0.48 or not handles:
                op, aux = SLOT_OP_ALLOC, 0
                # Bias slightly toward filling tables with >= 3 live slots so alloc_full triggers often
                busy_tables = [i for i in range(NUM_TABLES) if tables[i].live_count >= 3]
                if busy_tables and rng.random() < 0.45:
                    t = rng.choice(busy_tables)
            elif roll < 0.72:
                op = SLOT_OP_LOOKUP_META
                sub = rng.random()
                live = [
                    i
                    for i, h in enumerate(handles)
                    if tables[h.table_idx].is_valid(h.dom_idx, h.owner_id, h.epoch, h.index, h.gen)
                ]
                if sub < 0.35 and live:
                    aux = rng.choice(live)
                    t = handles[aux].table_idx
                elif sub < 0.65:
                    # Cross-domain same owner_id attack (strongly biasing explicit <-> auto pairs)!
                    aux = rng.randrange(len(handles))
                    h = handles[aux]
                    opp_cands = [
                        i
                        for i in range(NUM_TABLES)
                        if tables[i].dom_idx != h.dom_idx
                        and tables[i].owner_id == h.owner_id
                        and is_explicit_dom(tables[i].dom_idx) != is_explicit_dom(h.dom_idx)
                    ]
                    if opp_cands and rng.random() < 0.65:
                        t = rng.choice(opp_cands)
                    else:
                        cands = [
                            i
                            for i in range(NUM_TABLES)
                            if tables[i].dom_idx != h.dom_idx and tables[i].owner_id == h.owner_id
                        ]
                        t = rng.choice(cands)
                elif sub < 0.80:
                    # Same-domain sibling table attack!
                    aux = rng.randrange(len(handles))
                    h = handles[aux]
                    cands = [
                        i
                        for i in range(NUM_TABLES)
                        if tables[i].dom_idx == h.dom_idx and tables[i].owner_id != h.owner_id
                    ]
                    t = rng.choice(cands)
                else:
                    aux = rng.randrange(len(handles))
                    t = handles[aux].table_idx
            elif roll < 0.96:
                op = SLOT_OP_FREE
                sub = rng.random()
                live = [
                    i
                    for i, h in enumerate(handles)
                    if tables[h.table_idx].is_valid(h.dom_idx, h.owner_id, h.epoch, h.index, h.gen)
                ]
                same_epoch_stale = [
                    i
                    for i, h in enumerate(handles)
                    if h.epoch == tables[h.table_idx].epoch
                    and not tables[h.table_idx].is_valid(
                        h.dom_idx, h.owner_id, h.epoch, h.index, h.gen
                    )
                ]
                if sub < 0.42 and live:
                    aux = rng.choice(live)
                    t = handles[aux].table_idx
                elif sub < 0.62 and same_epoch_stale:
                    # Double-free / stale-gen attack on same table & epoch!
                    aux = rng.choice(same_epoch_stale)
                    t = handles[aux].table_idx
                elif sub < 0.82:
                    # Cross-domain same owner_id free attack (strongly biasing explicit <-> auto pairs)!
                    aux = rng.randrange(len(handles))
                    h = handles[aux]
                    opp_cands = [
                        i
                        for i in range(NUM_TABLES)
                        if tables[i].dom_idx != h.dom_idx
                        and tables[i].owner_id == h.owner_id
                        and is_explicit_dom(tables[i].dom_idx) != is_explicit_dom(h.dom_idx)
                    ]
                    if opp_cands and rng.random() < 0.65:
                        t = rng.choice(opp_cands)
                    else:
                        cands = [
                            i
                            for i in range(NUM_TABLES)
                            if tables[i].dom_idx != h.dom_idx and tables[i].owner_id == h.owner_id
                        ]
                        t = rng.choice(cands)
                elif sub < 0.90:
                    # Same-domain cross-table free attack!
                    aux = rng.randrange(len(handles))
                    h = handles[aux]
                    cands = [
                        i
                        for i in range(NUM_TABLES)
                        if tables[i].dom_idx == h.dom_idx and tables[i].owner_id != h.owner_id
                    ]
                    t = rng.choice(cands)
                else:
                    aux = rng.randrange(len(handles))
                    t = handles[aux].table_idx
            else:
                op, aux = SLOT_OP_RESET, 0

        tbl = tables[t]
        exp_ok = 0
        exp_idx = 0
        exp_gen = 0

        if op == SLOT_OP_ALLOC:
            res = tbl.alloc()
            if res is None:
                exp_ok = 0
                stats["alloc_full"] += 1
            else:
                idx, gen = res
                exp_ok = 1
                exp_idx = idx
                exp_gen = gen
                handles.append(
                    OracleSlotHandle(
                        table_idx=t,
                        dom_idx=tbl.dom_idx,
                        owner_id=tbl.owner_id,
                        epoch=tbl.epoch,
                        index=idx,
                        gen=gen,
                    )
                )
                stats["alloc_ok"] += 1

        elif op == SLOT_OP_LOOKUP_META:
            h = handles[aux]
            valid = tbl.is_valid(h.dom_idx, h.owner_id, h.epoch, h.index, h.gen)
            exp_ok = 1 if valid else 0
            exp_idx = h.index if valid else 0
            if valid:
                stats["lookup_valid"] += 1
            elif h.dom_idx != tbl.dom_idx:
                stats["lookup_rejected_cross_domain"] += 1
                if is_explicit_dom(h.dom_idx) != is_explicit_dom(tbl.dom_idx):
                    stats["lookup_rejected_explicit_vs_auto"] += 1
            elif h.owner_id != tbl.owner_id:
                stats["lookup_rejected_cross_table"] += 1
            elif h.epoch != tbl.epoch:
                stats["lookup_rejected_prior_epoch"] += 1
            else:
                stats["lookup_rejected_stale_gen"] += 1

        elif op == SLOT_OP_FREE:
            h = handles[aux]
            freed = tbl.free(h.dom_idx, h.owner_id, h.epoch, h.index, h.gen)
            exp_ok = 1 if freed else 0
            if freed:
                stats["free_ok"] += 1
            elif h.dom_idx != tbl.dom_idx:
                stats["free_rejected_cross_domain"] += 1
                if is_explicit_dom(h.dom_idx) != is_explicit_dom(tbl.dom_idx):
                    stats["free_rejected_explicit_vs_auto"] += 1
            elif h.owner_id != tbl.owner_id:
                stats["free_rejected_cross_table"] += 1
            elif h.epoch != tbl.epoch:
                stats["free_rejected_prior_epoch"] += 1
            else:
                stats["free_rejected_stale_or_double"] += 1

        elif op == SLOT_OP_RESET:
            tbl.reset()
            exp_ok = 1
            stats["reset_ok"] += 1

        trace.append(
            {
                "op": op,
                "t": t,
                "aux": aux,
                "exp_ok": exp_ok,
                "exp_idx": exp_idx,
                "exp_gen": exp_gen,
                "exp_epoch": tbl.epoch,
                "exp_live": tbl.live_count,
                "exp_free_head": tbl.free_head,
                "exp_occ_mask": tbl.occ_mask(),
                "exp_gen_packed": tbl.gen_packed(),
                "exp_next_packed": pack_slot_links(tbl.next_free),
            }
        )

    return trace, stats


def fmt_kova_array(name: str, elem_ty: str, vals: list[int]) -> str:
    n = len(vals)
    chunks: list[str] = []
    for i in range(0, n, 16):
        chunks.append("        " + ", ".join(str(v) for v in vals[i : i + 16]) + ",")
    body = "\n".join(chunks)
    return f"    let {name}: [{n}]{elem_ty} = [\n{body}\n    ]"


def emit_kova_harness(
    seed_traces: list[tuple[int, list[dict[str, int]], list[dict[str, int]]]],
) -> str:
    """Emit a warning-free Kova test file executing all seeds against the Python oracle traces."""
    lines: list[str] = [
        "//! Auto-generated multi-domain property harness verifying gpu_tokens and slot_arena",
        "//! against an independent Python reference oracle across deterministic seeds.",
        "",
        "import std::testing",
        "import gpu_tokens",
        "import slot_arena",
        "",
        "fn ring_busy_mask(r: gpu_tokens::FrameRingState) u8 {",
        "    var m: u8 = 0",
        "    if r.is_slot_busy(0) {",
        "        m += 1",
        "    }",
        "    if r.is_slot_busy(1) {",
        "        m += 2",
        "    }",
        "    if r.is_slot_busy(2) {",
        "        m += 4",
        "    }",
        "    return m",
        "}",
        "",
        "fn expect_ring_matches(",
        "    r: gpu_tokens::FrameRingState,",
        "    exp_dom: u64,",
        "    exp_ring_id: u64,",
        "    exp_epoch: u64,",
        "    exp_busy_mask: u8,",
        "    exp_in_flight: usize,",
        "    exp_next_slot: usize,",
        "    exp_frame_seq: u64,",
        "    exp_g0: u64,",
        "    exp_g1: u64,",
        "    exp_g2: u64,",
        ") {",
        "    testing::expect(r.domain_id == exp_dom)",
        "    testing::expect(r.ring_id == exp_ring_id)",
        "    testing::expect(r.epoch == exp_epoch)",
        "    testing::expect(ring_busy_mask(r) == exp_busy_mask)",
        "    testing::expect(r.in_flight_count() == exp_in_flight)",
        "    testing::expect(r.next_slot == exp_next_slot)",
        "    testing::expect(r.frame_seq == exp_frame_seq)",
        "    testing::expect(r.slot_generation(0) == exp_g0)",
        "    testing::expect(r.slot_generation(1) == exp_g1)",
        "    testing::expect(r.slot_generation(2) == exp_g2)",
        "    testing::expect(r.can_write_slot(0) == !r.is_slot_busy(0))",
        "    testing::expect(r.can_write_slot(1) == !r.is_slot_busy(1))",
        "    testing::expect(r.can_write_slot(2) == !r.is_slot_busy(2))",
        "}",
        "",
        "fn slot_occ_mask(occ: []bool) u8 {",
        "    var m: u8 = 0",
        "    if occ[0] { m += 1 }",
        "    if occ[1] { m += 2 }",
        "    if occ[2] { m += 4 }",
        "    if occ[3] { m += 8 }",
        "    if occ[4] { m += 16 }",
        "    if occ[5] { m += 32 }",
        "    return m",
        "}",
        "",
        "fn pack_six_gens(gens: []u32) u64 {",
        "    return (",
        "        u64(gens[0])",
        "        + u64(gens[1]) * 1000",
        "        + u64(gens[2]) * 1000000",
        "        + u64(gens[3]) * 1000000000",
        "        + u64(gens[4]) * 1000000000000",
        "        + u64(gens[5]) * 1000000000000000",
        "    )",
        "}",
        "",
        "fn expect_slot_links(links: []u32, expected: u64) {",
        "    var remaining: u64 = expected",
        "    var i: usize = 0",
        "    for i < 6 {",
        "        let digit: u32 = u32(remaining % 7)",
        "        if digit == 6 {",
        "            testing::expect(links[i] == 4294967295)",
        "        } else {",
        "            testing::expect(links[i] == digit)",
        "        }",
        "        remaining = remaining / 7",
        "        i += 1",
        "    }",
        "    testing::expect(remaining == 0)",
        "}",
        "",
        "fn run_gpu_property(",
        "    ops: []u8,",
        "    rs: []usize,",
        "    auxs: []usize,",
        "    draw_cfgs: []u32,",
        "    exp_res: []u8,",
        "    exp_epoch: []u64,",
        "    exp_busy_mask: []u8,",
        "    exp_in_flight: []usize,",
        "    exp_next_slot: []usize,",
        "    exp_frame_seq: []u64,",
        "    exp_g0: []u64,",
        "    exp_g1: []u64,",
        "    exp_g2: []u64,",
        "    exp_slot: []usize,",
        "    exp_gen: []u64,",
        "    exp_draws: []u32,",
        "    exp_rec_idx: []usize,",
        ") !gpu_tokens::GpuError {",
        "    // R1-12 namespace boundary guards: explicit with_domain accepts only [1 ..< AUTO_DOMAIN_BIT].",
        "    testing::expect(gpu_tokens::AUTO_DOMAIN_BIT == 9223372036854775808)",
        "    testing::expect(gpu_tokens::RingIdAllocator.with_domain(0).error == gpu_tokens::GpuError.InvalidToken)",
        "    testing::expect(gpu_tokens::RingIdAllocator.with_domain(gpu_tokens::AUTO_DOMAIN_BIT).error == gpu_tokens::GpuError.InvalidToken)",
        "    testing::expect(gpu_tokens::RingIdAllocator.with_domain(gpu_tokens::AUTO_DOMAIN_BIT + 1).error == gpu_tokens::GpuError.InvalidToken)",
        "    testing::expect(gpu_tokens::RingIdAllocator.with_domain(u64.MAX).error == gpu_tokens::GpuError.InvalidToken)",
        "    let max_manual: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.with_domain(gpu_tokens::AUTO_DOMAIN_BIT - 1)",
        "    testing::expect(max_manual.domain_id == gpu_tokens::AUTO_DOMAIN_BIT - 1)",
        "",
        "    // Mix explicit with_domain(1), with_domain(2), and 4 independent new_unique() allocators!",
        "    var a0: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.with_domain(1)",
        "    var a1: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.with_domain(2)",
        "    var a2: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.new_unique()",
        "    var a3: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.new_unique()",
        "    var a4: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.new_unique()",
        "    var a5: gpu_tokens::RingIdAllocator = try gpu_tokens::RingIdAllocator.new_unique()",
        "    let doms: [6]u64 = [a0.domain_id, a1.domain_id, a2.domain_id, a3.domain_id, a4.domain_id, a5.domain_id]",
        "    testing::expect(",
        "        doms[0] == 1",
        "        && doms[1] == 2",
        "        && doms[0] < gpu_tokens::AUTO_DOMAIN_BIT",
        "        && doms[1] < gpu_tokens::AUTO_DOMAIN_BIT",
        "        && doms[2] > gpu_tokens::AUTO_DOMAIN_BIT",
        "        && doms[2] < doms[3]",
        "        && doms[3] < doms[4]",
        "        && doms[4] < doms[5],",
        "    )",
        "    // Pairwise 0-collision assertion across all 6 explicit + automatic domains.",
        "    var di_a: usize = 0",
        "    for di_a < 6 {",
        "        var di_b: usize = di_a + 1",
        "        for di_b < 6 {",
        "            testing::expect(doms[di_a] != doms[di_b])",
        "            di_b += 1",
        "        }",
        "        di_a += 1",
        "    }",
        "",
        "    let r0: gpu_tokens::FrameRingState = try a0->alloc_frame_ring()",
        "    let r1: gpu_tokens::FrameRingState = try a0->alloc_frame_ring()",
        "    let r2: gpu_tokens::FrameRingState = try a1->alloc_frame_ring()",
        "    let r3: gpu_tokens::FrameRingState = try a1->alloc_frame_ring()",
        "    let r4: gpu_tokens::FrameRingState = try a2->alloc_frame_ring()",
        "    let r5: gpu_tokens::FrameRingState = try a2->alloc_frame_ring()",
        "    let r6: gpu_tokens::FrameRingState = try a3->alloc_frame_ring()",
        "    let r7: gpu_tokens::FrameRingState = try a3->alloc_frame_ring()",
        "    let r8: gpu_tokens::FrameRingState = try a4->alloc_frame_ring()",
        "    let r9: gpu_tokens::FrameRingState = try a4->alloc_frame_ring()",
        "    let r10: gpu_tokens::FrameRingState = try a5->alloc_frame_ring()",
        "    let r11: gpu_tokens::FrameRingState = try a5->alloc_frame_ring()",
        "    var rings: [12]gpu_tokens::FrameRingState = [r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11]",
        "    let expected_ring_ids: [12]u64 = [1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2]",
        "",
        "    // Cross-domain rings share identical ring_id values (1 or 2) and differ ONLY by domain_id.",
        "    var init_i: usize = 0",
        "    for init_i < 12 {",
        "        testing::expect(rings[init_i].domain_id == doms[init_i / 2])",
        "        testing::expect(rings[init_i].ring_id == expected_ring_ids[init_i])",
        "        testing::expect(rings[init_i].epoch == 1 && rings[init_i].in_flight_count() == 0)",
        "        init_i += 1",
        "    }",
        "",
        "    let dummy_rec = gpu_tokens::FrameCompletionReceipt{",
        "        domain_id: 0,",
        "        ring_id: 0,",
        "        epoch: 0,",
        "        frame_seq: 0,",
        "        slot: 0,",
        "        gen: 0,",
        "        draw_calls: 0,",
        "    }",
        "    var receipts: [512]gpu_tokens::FrameCompletionReceipt = [512]gpu_tokens::FrameCompletionReceipt.filled(dummy_rec)",
        "    var rec_count: usize = 0",
        "",
        "    let n: usize = ops.len()",
        "    var step: usize = 0",
        "    for step < n {",
        "        let op: u8 = ops[step]",
        "        let r: usize = rs[step]",
        "        let aux: usize = auxs[step]",
        "        let dcfg: u32 = draw_cfgs[step]",
        "        let dom_r: u64 = doms[r / 2]",
        "        let rid_r: u64 = expected_ring_ids[r]",
        "",
        "        if op == 0 {",
        "            let cmd_res: gpu_tokens::CommandBufferToken!gpu_tokens::GpuError = rings[r]->begin_command_buffer()",
        "            if cmd_res.error != null {",
        "                testing::expect(exp_res[step] == 1 && cmd_res.error == gpu_tokens::GpuError.RingFull)",
        "            } else {",
        "                testing::expect(exp_res[step] == 0)",
        "                var pass: gpu_tokens::RenderPassToken = cmd_res.begin_render_pass()",
        "                let valid_draws: u32 = dcfg & 15",
        "                let do_zero_draw: bool = (dcfg & 16) != 0",
        "                if do_zero_draw {",
        "                    pass = pass.draw(0)",
        "                    testing::expect(!pass.last_draw_ok && pass.draw_calls == 0)",
        "                }",
        "                var di: u32 = 0",
        "                for di < valid_draws {",
        "                    if (di % 2) == 0 {",
        "                        pass = pass.draw(3 + di)",
        "                    } else {",
        "                        pass = pass.record_draw(6 + di)",
        "                    }",
        "                    testing::expect(pass.last_draw_ok && pass.draw_calls == di + 1)",
        "                    di += 1",
        "                }",
        "                let finished: gpu_tokens::CommandBufferToken = pass.end_render_pass()",
        "                let rec: gpu_tokens::FrameCompletionReceipt = finished.commit_command_buffer()",
        "                testing::expect(rec.domain_id == dom_r)",
        "                testing::expect(rec.ring_id == rid_r)",
        "                testing::expect(rec.epoch == exp_epoch[step])",
        "                testing::expect(rec.slot == exp_slot[step])",
        "                testing::expect(rec.gen == exp_gen[step])",
        "                testing::expect(rec.frame_seq == exp_frame_seq[step])",
        "                testing::expect(rec.draw_calls == exp_draws[step])",
        "                testing::expect(rec_count == exp_rec_idx[step] && rec_count < 512)",
        "                receipts[rec_count] = rec",
        "                rec_count += 1",
        "            }",
        "        } else if op == 1 || op == 2 {",
        "            let w: usize = aux",
        "            let w_epoch_before: u64 = rings[w].epoch",
        "            let w_busy_before: u8 = ring_busy_mask(rings[w])",
        "            let w_inf_before: usize = rings[w].in_flight_count()",
        "            let w_next_before: usize = rings[w].next_slot",
        "            let w_seq_before: u64 = rings[w].frame_seq",
        "            let w_g0_before: u64 = rings[w].slot_generation(0)",
        "            let w_g1_before: u64 = rings[w].slot_generation(1)",
        "            let w_g2_before: u64 = rings[w].slot_generation(2)",
        "",
        "            let cmd_res: gpu_tokens::CommandBufferToken!gpu_tokens::GpuError = rings[r]->begin_command_buffer()",
        "            if cmd_res.error != null {",
        "                testing::expect(exp_res[step] == 1 && cmd_res.error == gpu_tokens::GpuError.RingFull)",
        "            } else {",
        "                testing::expect(exp_res[step] == 0)",
        "                var pass: gpu_tokens::RenderPassToken = cmd_res.begin_render_pass()",
        "                let valid_draws: u32 = dcfg & 15",
        "                var di: u32 = 0",
        "                for di < valid_draws {",
        "                    pass = pass.draw(3)",
        "                    di += 1",
        "                }",
        "                let back_cmd: gpu_tokens::CommandBufferToken = pass.end_render_pass()",
        "                // Attempt cross-ring abort against wrong ring w: MUST return unconsumed token!",
        "                let ret_opt: ?gpu_tokens::CommandBufferToken = back_cmd.abort_frame(mut rings[w])",
        "                testing::expect(ret_opt != null)",
        "                expect_ring_matches(",
        "                    rings[w],",
        "                    doms[w / 2],",
        "                    expected_ring_ids[w],",
        "                    w_epoch_before,",
        "                    w_busy_before,",
        "                    w_inf_before,",
        "                    w_next_before,",
        "                    w_seq_before,",
        "                    w_g0_before,",
        "                    w_g1_before,",
        "                    w_g2_before,",
        "                )",
        "                if ret_opt != null {",
        "                    testing::expect(",
        "                        ret_opt.domain_id == dom_r",
        "                        && ret_opt.ring_id == rid_r",
        "                        && ret_opt.epoch == exp_epoch[step]",
        "                        && ret_opt.slot == exp_slot[step]",
        "                        && ret_opt.gen == exp_gen[step]",
        "                        && ret_opt.draw_calls == exp_draws[step],",
        "                    )",
        "                    if op == 1 {",
        "                        let rem: ?gpu_tokens::CommandBufferToken",
        "                        if (step % 2) == 0 {",
        "                            rem = ret_opt.abort_frame(mut rings[r])",
        "                        } else {",
        "                            rem = ret_opt.abort_command_buffer(mut rings[r])",
        "                        }",
        "                        testing::expect(rem == null)",
        "                        if rem != null {",
        "                            rem.commit_command_buffer()",
        "                        }",
        "                    } else {",
        "                        let rec: gpu_tokens::FrameCompletionReceipt = ret_opt.commit_command_buffer()",
        "                        testing::expect(rec.domain_id == dom_r && rec.ring_id == rid_r)",
        "                        testing::expect(rec.draw_calls == exp_draws[step])",
        "                        testing::expect(rec_count == exp_rec_idx[step] && rec_count < 512)",
        "                        receipts[rec_count] = rec",
        "                        rec_count += 1",
        "                    }",
        "                }",
        "            }",
        "        } else if op == 3 {",
        "            let rec: gpu_tokens::FrameCompletionReceipt = receipts[aux]",
        "            let cres: !gpu_tokens::GpuError = rings[r]->complete_frame(rec)",
        "            if exp_res[step] == 0 {",
        "                testing::expect(cres.error == null)",
        "            } else {",
        "                testing::expect(cres.error == gpu_tokens::GpuError.InvalidToken)",
        "            }",
        "        } else if op == 4 {",
        "            let rres: !gpu_tokens::GpuError = rings[r]->reset_frame_ring()",
        "            if exp_res[step] == 2 {",
        "                testing::expect(rres.error == gpu_tokens::GpuError.RingBusy)",
        "            } else {",
        "                testing::expect(rres.error == null)",
        "            }",
        "        }",
        "",
        "        expect_ring_matches(",
        "            rings[r],",
        "            dom_r,",
        "            rid_r,",
        "            exp_epoch[step],",
        "            exp_busy_mask[step],",
        "            exp_in_flight[step],",
        "            exp_next_slot[step],",
        "            exp_frame_seq[step],",
        "            exp_g0[step],",
        "            exp_g1[step],",
        "            exp_g2[step],",
        "        )",
        "        step += 1",
        "    }",
        "}",
        "",
        "fn run_slot_property(",
        "    ops: []u8,",
        "    ts: []usize,",
        "    auxs: []usize,",
        "    exp_ok: []u8,",
        "    exp_idx: []u32,",
        "    exp_gen: []u32,",
        "    exp_epoch: []u64,",
        "    exp_live: []usize,",
        "    exp_free_head: []u32,",
        "    exp_occ_mask: []u8,",
        "    exp_gen_packed: []u64,",
        "    exp_next_packed: []u64,",
        ") !slot_arena::SlotError {",
        "    // R1-12 namespace boundary guards: explicit with_domain accepts only [1 ..< AUTO_DOMAIN_BIT].",
        "    testing::expect(slot_arena::AUTO_DOMAIN_BIT == 9223372036854775808)",
        "    testing::expect(slot_arena::OwnerIdAllocator.with_domain(0).error == slot_arena::SlotError.InvalidDomain)",
        "    testing::expect(slot_arena::OwnerIdAllocator.with_domain(slot_arena::AUTO_DOMAIN_BIT).error == slot_arena::SlotError.InvalidDomain)",
        "    testing::expect(slot_arena::OwnerIdAllocator.with_domain(slot_arena::AUTO_DOMAIN_BIT + 1).error == slot_arena::SlotError.InvalidDomain)",
        "    testing::expect(slot_arena::OwnerIdAllocator.with_domain(u64.MAX).error == slot_arena::SlotError.InvalidDomain)",
        "    let max_manual: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.with_domain(slot_arena::AUTO_DOMAIN_BIT - 1)",
        "    testing::expect(max_manual.domain_id == slot_arena::AUTO_DOMAIN_BIT - 1)",
        "",
        "    // Mix explicit with_domain(1), with_domain(2), and 4 independent new_unique() allocators!",
        "    var o0: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.with_domain(1)",
        "    var o1: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.with_domain(2)",
        "    var o2: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.new_unique()",
        "    var o3: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.new_unique()",
        "    var o4: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.new_unique()",
        "    var o5: slot_arena::OwnerIdAllocator = try slot_arena::OwnerIdAllocator.new_unique()",
        "    let sdoms: [6]u64 = [o0.domain_id, o1.domain_id, o2.domain_id, o3.domain_id, o4.domain_id, o5.domain_id]",
        "    testing::expect(",
        "        sdoms[0] == 1",
        "        && sdoms[1] == 2",
        "        && sdoms[0] < slot_arena::AUTO_DOMAIN_BIT",
        "        && sdoms[1] < slot_arena::AUTO_DOMAIN_BIT",
        "        && sdoms[2] > slot_arena::AUTO_DOMAIN_BIT",
        "        && sdoms[2] < sdoms[3]",
        "        && sdoms[3] < sdoms[4]",
        "        && sdoms[4] < sdoms[5],",
        "    )",
        "    // Pairwise 0-collision assertion across all 6 explicit + automatic domains.",
        "    var si_a: usize = 0",
        "    for si_a < 6 {",
        "        var si_b: usize = si_a + 1",
        "        for si_b < 6 {",
        "            testing::expect(sdoms[si_a] != sdoms[si_b])",
        "            si_b += 1",
        "        }",
        "        si_a += 1",
        "    }",
        "",
        "    let t0: slot_arena::SlotTableState = try o0->alloc_table_state()",
        "    let t1: slot_arena::SlotTableState = try o0->alloc_table_state()",
        "    let t2: slot_arena::SlotTableState = try o1->alloc_table_state()",
        "    let t3: slot_arena::SlotTableState = try o1->alloc_table_state()",
        "    let t4: slot_arena::SlotTableState = try o2->alloc_table_state()",
        "    let t5: slot_arena::SlotTableState = try o2->alloc_table_state()",
        "    let t6: slot_arena::SlotTableState = try o3->alloc_table_state()",
        "    let t7: slot_arena::SlotTableState = try o3->alloc_table_state()",
        "    let t8: slot_arena::SlotTableState = try o4->alloc_table_state()",
        "    let t9: slot_arena::SlotTableState = try o4->alloc_table_state()",
        "    let t10: slot_arena::SlotTableState = try o5->alloc_table_state()",
        "    let t11: slot_arena::SlotTableState = try o5->alloc_table_state()",
        "    var tables: [12]slot_arena::SlotTableState = [t0, t1, t2, t3, t4, t5, t6, t7, t8, t9, t10, t11]",
        "    let expected_owner_ids: [12]u64 = [1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2]",
        "",
        "    var gens: [72]u32 = [72]u32.filled(0)",
        "    var occ: [72]bool = [72]bool.filled(false)",
        "    var nxt: [72]u32 = [72]u32.filled(0)",
        "",
        "    var ti: usize = 0",
        "    for ti < 12 {",
        "        let lo: usize = ti * 6",
        "        let hi: usize = lo + 6",
        "        let head: u32 = tables[ti]->init_slot_table(mut gens[lo..<hi], mut occ[lo..<hi], mut nxt[lo..<hi])",
        "        testing::expect(head == 0 && tables[ti].epoch == 1 && tables[ti].live_count == 0)",
        "        testing::expect(tables[ti].domain_id == sdoms[ti / 2] && tables[ti].owner_id == expected_owner_ids[ti])",
        f"        expect_slot_links(nxt[lo..<hi], {pack_slot_links([1, 2, 3, 4, 5, SLOT_NONE])})",
        "        ti += 1",
        "    }",
        "",
        "    let dummy_h = slot_arena::SlotHandle{ domain_id: 0, owner_id: 0, epoch: 0, index: 0, gen: 0 }",
        "    var handles: [512]slot_arena::SlotHandle = [512]slot_arena::SlotHandle.filled(dummy_h)",
        "    var h_count: usize = 0",
        "",
        "    let n: usize = ops.len()",
        "    var step: usize = 0",
        "    for step < n {",
        "        let op: u8 = ops[step]",
        "        let t: usize = ts[step]",
        "        let aux: usize = auxs[step]",
        "        let lo: usize = t * 6",
        "        let hi: usize = lo + 6",
        "        let dom_t: u64 = sdoms[t / 2]",
        "        let oid_t: u64 = expected_owner_ids[t]",
        "",
        "        if op == 0 {",
        "            let h_opt: ?slot_arena::SlotHandle = tables[t]->slot_alloc(gens[lo..<hi], mut occ[lo..<hi], nxt[lo..<hi])",
        "            if exp_ok[step] == 0 {",
        "                testing::expect(h_opt == null)",
        "            } else {",
        "                testing::expect(h_opt != null)",
        "                if h_opt != null {",
        "                    testing::expect(",
        "                        h_opt.domain_id == dom_t",
        "                        && h_opt.owner_id == oid_t",
        "                        && h_opt.epoch == exp_epoch[step]",
        "                        && h_opt.index == exp_idx[step]",
        "                        && h_opt.gen == exp_gen[step],",
        "                    )",
        "                    testing::expect(h_count < 512)",
        "                    handles[h_count] = h_opt",
        "                    h_count += 1",
        "                }",
        "            }",
        "        } else if op == 1 {",
        "            let h: slot_arena::SlotHandle = handles[aux]",
        "            let valid: bool = h.is_valid_in(tables[t], gens[lo..<hi], occ[lo..<hi])",
        "            let alive: bool = h.is_alive(tables[t], gens[lo..<hi], occ[lo..<hi])",
        "            let looked: ?usize = tables[t].slot_lookup_index(gens[lo..<hi], occ[lo..<hi], h)",
        "            let meta: ?slot_arena::SlotMeta = tables[t].slot_meta_at(gens[lo..<hi], occ[lo..<hi], nxt[lo..<hi], usize(h.index))",
        "            testing::expect(meta != null)",
        "            if exp_ok[step] == 1 {",
        "                testing::expect(valid && alive && looked == usize(exp_idx[step]))",
        "                if meta != null {",
        "                    testing::expect(meta.matches_handle(h))",
        "                }",
        "            } else {",
        "                testing::expect(!valid && !alive && looked == null)",
        "                if meta != null {",
        "                    testing::expect(!meta.matches_handle(h))",
        "                }",
        "            }",
        "        } else if op == 2 {",
        "            let h: slot_arena::SlotHandle = handles[aux]",
        "            let freed: bool = tables[t]->slot_free(mut gens[lo..<hi], mut occ[lo..<hi], mut nxt[lo..<hi], h)",
        "            testing::expect(freed == (exp_ok[step] == 1))",
        "        } else if op == 3 {",
        "            let head: u32 = tables[t]->reset_slot_table(mut gens[lo..<hi], mut occ[lo..<hi], mut nxt[lo..<hi])",
        "            testing::expect(head == 0)",
        "        }",
        "",
        "        testing::expect(tables[t].domain_id == dom_t && tables[t].owner_id == oid_t)",
        "        testing::expect(tables[t].epoch == exp_epoch[step])",
        "        testing::expect(tables[t].live_count == exp_live[step])",
        "        testing::expect(tables[t].free_head == exp_free_head[step])",
        "        testing::expect(slot_occ_mask(occ[lo..<hi]) == exp_occ_mask[step])",
        "        testing::expect(pack_six_gens(gens[lo..<hi]) == exp_gen_packed[step])",
        "        expect_slot_links(nxt[lo..<hi], exp_next_packed[step])",
        "        step += 1",
        "    }",
        "}",
        "",
    ]

    for seed, gpu_trace, slot_trace in seed_traces:
        lines.append(f'test "seed_{seed} multi-domain gpu_tokens + slot_arena oracle property" {{')
        lines.append(fmt_kova_array("g_ops", "u8", [s["op"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_rs", "usize", [s["r"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_auxs", "usize", [s["aux"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_dcfgs", "u32", [s["draw_cfg"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_res", "u8", [s["exp_res"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_epoch", "u64", [s["exp_epoch"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_busy", "u8", [s["exp_busy_mask"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_inf", "usize", [s["exp_in_flight"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_next", "usize", [s["exp_next_slot"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_seq", "u64", [s["exp_frame_seq"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_g0", "u64", [s["exp_g0"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_g1", "u64", [s["exp_g1"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_g2", "u64", [s["exp_g2"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_slot", "usize", [s["exp_slot"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_gen", "u64", [s["exp_gen"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_draws", "u32", [s["exp_draws"] for s in gpu_trace]))
        lines.append(fmt_kova_array("g_exp_ridx", "usize", [s["exp_rec_idx"] for s in gpu_trace]))
        lines.extend(
            [
                "    try run_gpu_property(",
                "        g_ops[0..],",
                "        g_rs[0..],",
                "        g_auxs[0..],",
                "        g_dcfgs[0..],",
                "        g_exp_res[0..],",
                "        g_exp_epoch[0..],",
                "        g_exp_busy[0..],",
                "        g_exp_inf[0..],",
                "        g_exp_next[0..],",
                "        g_exp_seq[0..],",
                "        g_exp_g0[0..],",
                "        g_exp_g1[0..],",
                "        g_exp_g2[0..],",
                "        g_exp_slot[0..],",
                "        g_exp_gen[0..],",
                "        g_exp_draws[0..],",
                "        g_exp_ridx[0..],",
                "    )",
                "",
            ]
        )
        lines.append(fmt_kova_array("s_ops", "u8", [s["op"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_ts", "usize", [s["t"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_auxs", "usize", [s["aux"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_ok", "u8", [s["exp_ok"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_idx", "u32", [s["exp_idx"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_gen", "u32", [s["exp_gen"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_epoch", "u64", [s["exp_epoch"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_live", "usize", [s["exp_live"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_fh", "u32", [s["exp_free_head"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_occ", "u8", [s["exp_occ_mask"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_gpk", "u64", [s["exp_gen_packed"] for s in slot_trace]))
        lines.append(fmt_kova_array("s_exp_npk", "u64", [s["exp_next_packed"] for s in slot_trace]))
        lines.extend(
            [
                "    try run_slot_property(",
                "        s_ops[0..],",
                "        s_ts[0..],",
                "        s_auxs[0..],",
                "        s_exp_ok[0..],",
                "        s_exp_idx[0..],",
                "        s_exp_gen[0..],",
                "        s_exp_epoch[0..],",
                "        s_exp_live[0..],",
                "        s_exp_fh[0..],",
                "        s_exp_occ[0..],",
                "        s_exp_gpk[0..],",
                "        s_exp_npk[0..],",
                "    )",
                "}",
                "",
            ]
        )

    return "\n".join(lines)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def detect_target() -> str:
    sys_raw = platform.system().lower()
    mach_raw = platform.machine().lower()
    os_name = {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(
        sys_raw, sys_raw or "unknown"
    )
    arch_name = {
        "arm64": "arm64",
        "aarch64": "arm64",
        "x86_64": "x86_64",
        "amd64": "x86_64",
    }.get(mach_raw, mach_raw or "unknown")
    return f"{os_name}-{arch_name}"


def collect_git_metadata(repo_dir: Path) -> tuple[str, bool]:
    try:
        sha_proc = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
            check=False,
        )
        if sha_proc.returncode == 0:
            sha = sha_proc.stdout.strip().lower()
            if HEX40_RE.match(sha):
                st_proc = subprocess.run(
                    ["git", "-C", str(repo_dir), "status", "--porcelain"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=5,
                    check=False,
                )
                dirty = st_proc.returncode != 0 or len(st_proc.stdout.strip()) > 0
                return sha, dirty
    except (OSError, subprocess.SubprocessError):
        pass
    return "0" * 40, True


def compute_libs_source_digest(dirs: list[Path]) -> str:
    entries: list[tuple[str, Path]] = []
    for root in sorted(dirs, key=lambda p: p.name):
        if not root.is_dir():
            continue
        for cur_root, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames if not d.startswith(".") and d not in ("kova-out", "target", "__pycache__")
            )
            cur = Path(cur_root)
            for fname in sorted(filenames):
                fp = cur / fname
                if fname in ("kova.toml", "c.h") or fp.suffix in (".kova", ".c", ".m"):
                    rel = fp.relative_to(root).as_posix()
                    entries.append((f"{root.name}:{rel}", fp))
    h = hashlib.sha256()
    h.update(b"kova-domain-property-sources-v1\0")
    for label, fp in sorted(entries, key=lambda x: x[0]):
        data = fp.read_bytes()
        lb = label.encode("utf-8")
        h.update(f"{len(lb)}:".encode("ascii"))
        h.update(lb)
        h.update(f"\0{len(data)}\0".encode("ascii"))
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


def probe_tool_metadata(kova_bin: str) -> tuple[dict[str, str], dict[str, str], dict[str, str], str]:
    versions: dict[str, str] = {}
    digests: dict[str, str] = {}
    paths: dict[str, str] = {}
    kp = Path(kova_bin)
    real_kp = kp.resolve()
    kova_sha = sha256_file(real_kp)
    digests["kova"] = kova_sha
    paths["kova"] = str(real_kp)
    kova_ver = f"kova-sha256:{kova_sha[:12]}"
    try:
        proc = subprocess.run(
            [str(kp), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                if line:
                    kova_ver = line
                    break
    except (OSError, subprocess.SubprocessError):
        pass
    versions["kova"] = kova_ver

    py_path = Path(sys.executable).resolve()
    if py_path.is_file():
        digests["python3"] = sha256_file(py_path)
        versions["python3"] = f"Python {platform.python_version()}"
        paths["python3"] = str(py_path)
    return versions, digests, paths, kova_sha


def write_evidence_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def parse_kova_test_counts(output: str) -> tuple[int, int, int, int] | None:
    # Kova reports cached successful tests in the same pass count. Require
    # exactly one anchored summary and preserve the cached/fresh distinction.
    matches = re.findall(r"^(\d+) tests?: (\d+) passed, (\d+) failed(?:, (\d+) cached)?\s*$", output, re.M)
    if len(matches) != 1:
        return None
    total, passed, failed, cached = (int(value or 0) for value in matches[0])
    if passed + failed != total or cached > passed:
        return None
    return total, passed, failed, cached


def run_test_mode(cmd: list[str], cwd: Path, timeout: float) -> tuple[int, str, str, str]:
    """Bound one mode to an owned process group, including on outer-gate cancellation."""
    proc: subprocess.Popen[str] | None = None
    interrupted: int | None = None
    stopping = False

    def on_interrupt(signum: int, _frame: Any) -> None:
        nonlocal interrupted
        interrupted = signum
        # If interrupted during Popen, defer until the group ID is available.
        if proc is not None and not stopping:
            raise SystemExit(128 + signum)

    def as_text(value: str | bytes | None) -> str:
        return value.decode(errors="replace") if isinstance(value, bytes) else (value or "")

    def stop_owned_group() -> tuple[str, str]:
        nonlocal stopping
        stopping = True
        assert proc is not None
        # No poll/wait before signalling: a live/unreaped group leader reserves
        # its process ID. Never signal an already reaped or unrelated group.
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            return proc.communicate(timeout=1)
        except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
            # Never wait without a bound, including on a broken/retained pipe.
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
            stdout = as_text(getattr(exc, "stdout", None))
            stderr = as_text(getattr(exc, "stderr", None))
            return stdout, stderr + "\n" + str(exc)

    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        for sig in handlers:
            signal.signal(sig, on_interrupt)
        if interrupted is not None:
            raise SystemExit(128 + interrupted)
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, errors="replace", start_new_session=True)
            if interrupted is not None:
                raise SystemExit(128 + interrupted)
            stdout, stderr = proc.communicate(timeout=timeout)
            result = (proc.returncode, stdout, stderr, "completed")
        except subprocess.TimeoutExpired:
            stdout, stderr = stop_owned_group()
            result = (124, stdout, stderr, "timed_out")
        except OSError as exc:
            stdout, stderr = stop_owned_group() if proc is not None else ("", "")
            result = (127, stdout, stderr + "\n" + str(exc), "process_error" if proc is not None else "not_started")
        except BaseException:
            if proc is not None:
                stop_owned_group()
            raise
    finally:
        for sig, old_handler in handlers.items():
            signal.signal(sig, old_handler)
    if interrupted is not None:
        # Outer cancellation is not a local failure: stop launching work.
        raise SystemExit(128 + interrupted)
    return result


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Run multi-domain randomized oracle property tests on gpu_tokens + slot_arena.",
    )
    p.add_argument(
        "--seeds",
        type=str,
        default=",".join(str(s) for s in DEFAULT_SEEDS),
        help="Comma-separated deterministic PRNG seeds (default: 101,2026,4242,99991)",
    )
    p.add_argument(
        "--steps",
        type=int,
        default=DEFAULT_STEPS_PER_DOMAIN,
        help="Randomized steps per domain per seed (default: 250 GPU + 250 slot_arena = 500/seed)",
    )
    p.add_argument(
        "--kova",
        type=str,
        default=None,
        help="Explicit path to kova binary (default: KOVA_BIN env or PATH lookup)",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable kova-evidence-v1 JSON report to stdout",
    )
    p.add_argument("--no-cache", action="store_true", help="Force both Kova test modes to execute without cached test results")
    p.add_argument("--mode-timeout", type=float, default=DEFAULT_MODE_TIMEOUT,
                   help="Timeout in seconds for each test mode independently (default: 120)")
    p.add_argument(
        "--evidence-out",
        type=Path,
        default=None,
        help="Write kova-evidence-v1 JSON report to this path",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    t0 = time.perf_counter()
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if not math.isfinite(args.mode_timeout) or not 0 < args.mode_timeout <= 86400:
        parser.error("--mode-timeout must be a finite number in (0, 86400] seconds")

    gpu_lib_dir = Path(__file__).resolve().parent
    lang_root = gpu_lib_dir.parent.parent
    slot_lib_dir = lang_root / "libs" / "slot_arena"

    selected_kova = args.kova or os.environ.get("KOVA_BIN") or shutil.which("kova") or ""
    kova_bin = os.path.abspath(shutil.which(selected_kova) or selected_kova) if selected_kova else ""
    if not kova_bin or not os.access(kova_bin, os.X_OK):
        msg = f"kova executable not found or not executable: {kova_bin!r}"
        if args.json:
            print(json.dumps({"schema": SCHEMA_EVIDENCE, "ok": False, "status": "fail", "error": msg}, indent=2))
        else:
            print(f"FAIL: {msg}", file=sys.stderr)
        return 1

    seeds = [int(tok.strip()) for tok in args.seeds.split(",") if tok.strip()]
    if not seeds:
        print("FAIL: --seeds must contain at least one integer seed", file=sys.stderr)
        return 2
    if args.steps < 20 or args.steps > 500:
        print("FAIL: --steps must be between 20 and 500 (fixed pool capacity 512)", file=sys.stderr)
        return 2

    seed_traces: list[tuple[int, list[dict[str, int]], list[dict[str, int]]]] = []
    agg_gpu_stats: dict[str, int] = {}
    agg_slot_stats: dict[str, int] = {}
    for seed in seeds:
        g_trace, g_stats = generate_gpu_trace(seed, args.steps)
        s_trace, s_stats = generate_slot_trace(seed, args.steps)
        seed_traces.append((seed, g_trace, s_trace))
        for k, v in g_stats.items():
            agg_gpu_stats[k] = agg_gpu_stats.get(k, 0) + v
        for k, v in s_stats.items():
            agg_slot_stats[k] = agg_slot_stats.get(k, 0) + v

    harness_code = emit_kova_harness(seed_traces)
    harness_sha256 = hashlib.sha256(harness_code.encode("utf-8")).hexdigest()
    tool_versions, tool_digests, tool_paths, kova_sha256 = probe_tool_metadata(kova_bin)
    git_sha, dirty = collect_git_metadata(lang_root)
    source_digest = compute_libs_source_digest([gpu_lib_dir, slot_lib_dir])

    mode_runs: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    expected_steps_per_mode = len(seeds) * args.steps * 2
    cache_policy = "no_cache" if args.no_cache else "default"
    required_checks = ["domain_property_sanitize", "domain_property_release"]

    with tempfile.TemporaryDirectory(prefix="kova_domain_prop.") as td:
        pkg_dir = Path(td).resolve()
        (pkg_dir / "src").mkdir()
        gpu_rel = os.path.relpath(gpu_lib_dir, pkg_dir)
        slot_rel = os.path.relpath(slot_lib_dir, pkg_dir)
        (pkg_dir / "kova.toml").write_text(
            'name = "domain_property_harness"\n'
            'version = "0.1.0"\n\n'
            "[deps]\n"
            f'gpu_tokens = {{ path = "{gpu_rel}" }}\n'
            f'slot_arena = {{ path = "{slot_rel}" }}\n',
            encoding="utf-8",
        )
        (pkg_dir / "src" / "domain_property.test.kova").write_text(harness_code, encoding="utf-8")

        for mode_name, flag in (("sanitize", "--sanitize"), ("release", "--release")):
            mt0 = time.perf_counter()
            cmd = [kova_bin, "test", flag] + (["--no-cache"] if args.no_cache else [])
            rc, stdout, stderr, execution_status = run_test_mode(cmd, pkg_dir, args.mode_timeout)
            mdt = round((time.perf_counter() - mt0) * 1000.0, 2)
            combined = (stdout or "") + ("\n" + stderr if stderr else "")
            # A partial summary on timeout or I/O failure is not completion
            # evidence, even if it happens to contain all passing tests.
            counts = parse_kova_test_counts(combined) if execution_status == "completed" else None
            total_cnt, passed_cnt, failed_cnt, cached_cnt = counts or (0, 0, 0, 0)
            mode_ok = (
                counts is not None and rc == 0
                and total_cnt == passed_cnt == len(seeds) and failed_cnt == 0
                and (not args.no_cache or cached_cnt == 0)
            )
            cid = f"domain_property_{mode_name}"
            diags: list[str] = []
            error_code = "PROPERTY_TEST_FAILED"
            if execution_status == "timed_out":
                error_code = "PROPERTY_TEST_TIMEOUT"
                diags.append(f"kova test {flag} exceeded {args.mode_timeout:g}s timeout; owned group terminated")
            elif execution_status != "completed":
                error_code = "PROPERTY_TEST_EXECUTION_ERROR"
                diags.append(f"kova test {flag} {execution_status}: {stderr.strip()}")
            elif not mode_ok:
                diags.append(
                    f"kova test {flag} failed (rc={rc}, summary={counts}, expected={len(seeds)}, cache_policy={cache_policy})"
                )
            mode_runs.append(
                {
                    "id": cid,
                    "mode": mode_name,
                    "flag": flag,
                    "cmd": cmd,
                    "cache_policy": cache_policy,
                    "status": "pass" if mode_ok else "fail",
                    "ok": mode_ok,
                    "exit_code": rc,
                    "execution_status": execution_status,
                    "timeout_seconds": args.mode_timeout,
                    "tests_passed": passed_cnt,
                    "tests_failed": failed_cnt,
                    "tests_cached": cached_cnt,
                    "tests_fresh": passed_cnt - cached_cnt,
                    "tests_unreported": max(0, len(seeds) - total_cnt),
                    "expected_tests": len(seeds),
                    "expected_cases": expected_steps_per_mode,
                    "actual_cases": expected_steps_per_mode if mode_ok else 0,
                    "unvalidated_cases": 0 if mode_ok else expected_steps_per_mode,
                    "fresh_cases": (passed_cnt - cached_cnt) * args.steps * 2 if mode_ok else 0,
                    "cached_cases": cached_cnt * args.steps * 2 if mode_ok else 0,
                    "oracle": "independent-python-reference-oracle (gpu_tokens + slot_arena)",
                    "requires_binary": True,
                    "requires_artifact": True,
                    "binary_sha256": kova_sha256,
                    "artifact_sha256": harness_sha256,
                    "diagnostics": diags,
                    "duration_ms": mdt,
                }
            )
            if not mode_ok:
                errors.append(
                    {
                        "surface": cid,
                        "code": error_code,
                        "message": diags[0],
                        "output_tail": combined[-2000:],
                    }
                )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    ok = len(errors) == 0 and len(mode_runs) == 2 and all(r["ok"] for r in mode_runs)
    overall_status = "pass" if ok else "fail"

    total_gpu_steps = len(seeds) * args.steps
    total_slot_steps = len(seeds) * args.steps
    evidence: dict[str, Any] = {
        "schema": SCHEMA_EVIDENCE,
        "mode": "assurance",
        "git_sha": git_sha,
        "dirty": dirty,
        "source_digest": source_digest,
        "target": detect_target(),
        "tool_versions": tool_versions,
        "tool_digests": tool_digests,
        "tool_paths": tool_paths,
        "cache_policy": cache_policy,
        "required_checks": required_checks,
        "checks": mode_runs,
        "overall_status": overall_status,
        "pillar": "pillar5-domain-property",
        "check_id": "gpu-tokens-slot-arena-domain-property",
        "ok": ok,
        "status": overall_status,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_ms": elapsed_ms,
        "inputs": {
            "gpu_tokens_dir": str(gpu_lib_dir),
            "slot_arena_dir": str(slot_lib_dir),
            "kova_bin": kova_bin,
            "seeds": seeds,
            "steps_per_domain_per_seed": args.steps,
            "mode_timeout_seconds": args.mode_timeout,
            "harness_sha256": harness_sha256,
        },
        "summary": {
            "seeds_count": len(seeds),
            "explicit_allocators_per_seed": NUM_EXPLICIT_ALLOCATORS,
            "auto_allocators_per_seed": NUM_AUTO_ALLOCATORS,
            "ring_allocators_per_seed": NUM_ALLOCATORS,
            "rings_per_seed": NUM_RINGS,
            "owner_allocators_per_seed": NUM_ALLOCATORS,
            "slot_tables_per_seed": NUM_TABLES,
            "auto_domain_bit": AUTO_DOMAIN_BIT,
            # Pairwise collision assertions run inside each seed/mode, not as a
            # separate statistical measurement. No complete observation on failure.
            "domain_id_collisions": 0 if ok else None,
            "planned_gpu_steps_per_mode": total_gpu_steps,
            "planned_slot_steps_per_mode": total_slot_steps,
            "planned_total_oracle_steps": (total_gpu_steps + total_slot_steps) * len(required_checks),
            "validated_oracle_steps": sum(r["actual_cases"] for r in mode_runs),
            "unvalidated_oracle_steps": sum(r["unvalidated_cases"] for r in mode_runs),
            "total_oracle_checked_steps": sum(r["fresh_cases"] for r in mode_runs),
            "cached_oracle_steps": sum(r["cached_cases"] for r in mode_runs),
            "modes_passed": sum(1 for r in mode_runs if r["ok"]),
            "modes_total": len(mode_runs),
            "operation_breakdown_scope": "planned_trace_per_mode",
            "gpu_op_breakdown": agg_gpu_stats,
            "slot_op_breakdown": agg_slot_stats,
        },
        "scope": {
            "allocation": "mixed_explicit_automatic",
            "domain_id_uniqueness": "per_library_sampled_allocators",
            "execution": "sequential_cpu_model",
            "not_checked": ["concurrent_allocator_calls", "duplicate_explicit_manual_ids", "direct_state_constructors",
                            "cross_library_domain_id_uniqueness", "live_gpu"],
        },
        "errors": errors,
    }

    if args.evidence_out is not None:
        write_evidence_atomic(args.evidence_out, evidence)

    if args.json:
        print(json.dumps(evidence, indent=2))
    else:
        status_word = "PASS" if ok else "FAIL"
        print(
            f"{status_word} [domain-property]: {len(seeds)} seeds x "
            f"({args.steps} gpu + {args.steps} slot) steps across 2 modes "
            f"({evidence['summary']['total_oracle_checked_steps']} fresh oracle-checked transitions, "
            f"{evidence['summary']['cached_oracle_steps']} cached transitions, "
            f"{elapsed_ms:.1f} ms)"
        )
        for run in mode_runs:
            print(
                f"  mode={run['mode']}: {'PASS' if run['ok'] else 'FAIL'} "
                f"({run['tests_passed']}/{run['expected_tests']} tests, {run['duration_ms']:.1f} ms)"
            )
        for err in errors:
            print(f"  ERROR [{err['surface']}]: {err['message']}", file=sys.stderr)
            if "output_tail" in err:
                print(err["output_tail"], file=sys.stderr)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
