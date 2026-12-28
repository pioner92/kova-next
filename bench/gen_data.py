#!/usr/bin/env python3
"""Generate deterministic JSONL log dataset for Stage 0 benchmarks."""
import os
import sys

OUT_DIR = os.path.join(os.path.dirname(__file__), "data")
OUT_FILE = os.path.join(OUT_DIR, "logs.jsonl")
N_LINES = int(sys.argv[1]) if len(sys.argv) > 1 else 500_000

SERVICES = [
    f"{tier}-{domain}-{i:02d}"
    for tier in ("edge", "api", "core", "worker")
    for domain in ("auth", "billing", "search", "events")
    for i in range(4)
]  # 64 distinct services

LEVELS = ("debug", "info", "warn", "error")
CODES = (200, 200, 200, 200, 201, 204, 400, 404, 429, 500, 502, 503)

os.makedirs(OUT_DIR, exist_ok=True)
state = 0x9E3779B97F4A7C15
mask = (1 << 64) - 1

chunks = []
with open(OUT_FILE, "w", encoding="utf-8", buffering=1024 * 1024) as f:
    for i in range(N_LINES):
        # xorshift64*
        state ^= (state >> 12) & mask
        state ^= (state << 25) & mask
        state ^= (state >> 27) & mask
        r = (state * 0x2545F4914F6CDD1D) & mask

        svc = SERVICES[r & 63]
        lvl = LEVELS[(r >> 6) & 3]
        code = CODES[(r >> 8) % len(CODES)]
        lat = 50 + ((r >> 16) % 25000)
        nbytes = 128 + ((r >> 32) % 65536)
        ts = 1700000000 + (i // 10)
        chunks.append(
            f'{{"ts":{ts},"svc":"{svc}","level":"{lvl}","code":{code},"lat_us":{lat},"bytes":{nbytes}}}\n'
        )
        if len(chunks) >= 10_000:
            f.write("".join(chunks))
            chunks.clear()
    if chunks:
        f.write("".join(chunks))

size_mb = os.path.getsize(OUT_FILE) / (1024 * 1024)
print(f"Generated {OUT_FILE}: {N_LINES} lines ({size_mb:.2f} MiB)")
