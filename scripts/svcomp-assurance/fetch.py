"""Fetch the pinned official corpus, or copy a locally cached exact source tree.
Only the small, hash-checked manifest is tracked in this repository.
"""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import urllib.request

BASE = "https://gitlab.com/sosy-lab/benchmarking/sv-benchmarks/-/raw/7efe28dd29576b46927b7a34e8f742bd90966a75/"
manifest = json.loads(Path("source-sha.json").read_text())
cache = os.environ.get("SVCOMP_SOURCE_DIR")

def fetch(entry):
    name, expected = entry
    destination = Path("source") / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if cache:
        data = (Path(cache) / name).read_bytes()
    else:
        with urllib.request.urlopen(BASE + name, timeout=30) as reply:
            data = reply.read(1_000_001)
    if len(data) > 1_000_000 or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Incorrect pinned source: {name}")
    destination.write_bytes(data)

with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
    list(executor.map(fetch, manifest.items()))
print(f'Validated {len(manifest)} original corpus files')
