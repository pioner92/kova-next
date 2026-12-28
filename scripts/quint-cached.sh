#!/usr/bin/env bash
# Tier-2 incremental content-addressed Quint model-checking wrapper.
# Zero overhead on daily Kova dev; deduplicates concurrent agents via daemonless mkdir lock.
#
# Usage:
#   scripts/quint-cached.sh [--no-cache] [--max-samples=2000] [--max-steps=20] \
#     [--seed=...] [--invariant=...] [--backend=...] [--n-threads=...] <spec.qnt>
set -euo pipefail

CACHE_SCHEMA="quint-cache-v1"
NO_CACHE=0
MAX_SAMPLES="2000"
MAX_STEPS="20"
SEED=""
INVARIANT=""
BACKEND=""
N_THREADS="${QUINT_N_THREADS:-}"
SPEC_FILE=""

usage() {
  cat >&2 <<'EOF'
Usage: scripts/quint-cached.sh [OPTIONS] <spec.qnt>

Options:
  --no-cache             Bypass cache read/write and force a fresh Quint run
  --max-samples=N        Maximum simulation traces (default: 2000)
  --max-steps=N          Maximum steps per trace (default: 20)
  --seed=SEED            Explicit PRNG seed passed to quint run
  --invariant=NAME       Invariant expression/name passed to quint run
  --backend=NAME         Quint simulation backend (optional)
  --n-threads=N          Worker threads for Quint native backend (optional)
  -h, --help             Show this help
EOF
}

while (($# > 0)); do
  case "$1" in
    --no-cache)
      NO_CACHE=1
      shift
      ;;
    --max-samples=*)
      MAX_SAMPLES="${1#*=}"
      shift
      ;;
    --max-samples)
      MAX_SAMPLES="${2:?--max-samples requires a value}"
      shift 2
      ;;
    --max-steps=*)
      MAX_STEPS="${1#*=}"
      shift
      ;;
    --max-steps)
      MAX_STEPS="${2:?--max-steps requires a value}"
      shift 2
      ;;
    --seed=*)
      SEED="${1#*=}"
      shift
      ;;
    --seed)
      SEED="${2:?--seed requires a value}"
      shift 2
      ;;
    --invariant=*)
      INVARIANT="${1#*=}"
      shift
      ;;
    --invariant)
      INVARIANT="${2:?--invariant requires a value}"
      shift 2
      ;;
    --backend=*)
      BACKEND="${1#*=}"
      shift
      ;;
    --backend)
      BACKEND="${2:?--backend requires a value}"
      shift 2
      ;;
    --n-threads=*)
      N_THREADS="${1#*=}"
      shift
      ;;
    --n-threads)
      N_THREADS="${2:?--n-threads requires a value}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "ERROR: unknown option: $1" >&2
      usage
      exit 2
      ;;
    *)
      if [[ -n "$SPEC_FILE" ]]; then
        echo "ERROR: expected a single <spec.qnt> argument, got extra '$1'" >&2
        usage
        exit 2
      fi
      SPEC_FILE="$1"
      shift
      ;;
  esac
done

if (($# > 0)); then
  if [[ -z "$SPEC_FILE" && $# -eq 1 ]]; then
    SPEC_FILE="$1"
  else
    echo "ERROR: unexpected extra arguments: $*" >&2
    usage
    exit 2
  fi
fi

if [[ -z "$SPEC_FILE" ]]; then
  echo "ERROR: missing <spec.qnt> argument" >&2
  usage
  exit 2
fi

if [[ ! -f "$SPEC_FILE" || ! -r "$SPEC_FILE" ]]; then
  echo "ERROR: spec file not readable: $SPEC_FILE" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SPEC_DIR="$(cd "$(dirname "$SPEC_FILE")" && pwd)"

resolve_quint() {
  if [[ -n "${QUINT_BIN:-}" && -x "${QUINT_BIN}" ]]; then
    printf '%s\n' "$QUINT_BIN"
    return 0
  fi
  if command -v quint >/dev/null 2>&1; then
    command -v quint
    return 0
  fi
  local cand
  for cand in \
    "$SPEC_DIR/node_modules/.bin/quint" \
    "$REPO_ROOT/node_modules/.bin/quint" \
    "$REPO_ROOT/../AgentsRoomCustom/specs/quint/node_modules/.bin/quint"; do
    if [[ -x "$cand" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 1
}

if ! QUINT_BIN="$(resolve_quint)"; then
  echo "ERROR: quint not found on PATH (or QUINT_BIN). Install @informalsystems/quint or set QUINT_BIN." >&2
  exit 127
fi

QUINT_VERSION="$("$QUINT_BIN" --version 2>/dev/null | head -n 1 | tr -d '\r')"
if [[ -z "$QUINT_VERSION" ]]; then
  QUINT_VERSION="unknown"
fi

now_ms() {
  python3 -c 'import time; print(int(time.monotonic() * 1000))'
}

# Compute content-addressed SHA-256 over schema, quint version, flags, spec bytes,
# and all recursively resolved imported `.qnt` files. Prints:
#   OK <64-hex-sha256> <file_count>
# or on any unresolved/unparseable file import:
#   BYPASS <reason>
HASH_INFO="$(python3 - "$SPEC_FILE" "$CACHE_SCHEMA" "$QUINT_VERSION" "$MAX_SAMPLES" "$MAX_STEPS" "$SEED" "$INVARIANT" "$BACKEND" <<'PY'
import hashlib
import os
import re
import sys

spec_path, schema, qver, max_samples, max_steps, seed, invariant, backend = sys.argv[1:9]
root_real = os.path.realpath(spec_path)
root_dir = os.path.dirname(root_real)

TOKEN_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*[\s\S]*?\*/'
)
# Match `import ... from ...` or `export ... from ...` statements after comment stripping.
FROM_STMT_RE = re.compile(
    r'(?:^|[;\n])\s*(?:import|export)\b[^;\n]*?\bfrom\b([^\n;]*)'
)
QUOTED_TARGET_RE = re.compile(r'^\s*(?:"([^"]+)"|\'([^\']+)\')\s*$')

def strip_comments(text: str) -> str:
    def repl(m: re.Match) -> str:
        tok = m.group(0)
        if tok.startswith('//'):
            return ''
        if tok.startswith('/*'):
            return '\n' * tok.count('\n')
        return tok
    return TOKEN_RE.sub(repl, text)

def resolve_import_target(cur_dir: str, raw_target: str):
    if not raw_target:
        return None
    cand = os.path.normpath(os.path.join(cur_dir, raw_target))
    if os.path.isfile(cand) and os.access(cand, os.R_OK):
        return os.path.realpath(cand)
    if not cand.endswith('.qnt'):
        cand_qnt = cand + '.qnt'
        if os.path.isfile(cand_qnt) and os.access(cand_qnt, os.R_OK):
            return os.path.realpath(cand_qnt)
    return None

visited = {}  # realpath -> bytes
queue = [root_real]
while queue:
    cur = queue.pop(0)
    if cur in visited:
        continue
    try:
        with open(cur, 'rb') as f:
            raw = f.read()
    except OSError as exc:
        print(f"BYPASS unreadable file: {cur} ({exc})")
        sys.exit(0)
    visited[cur] = raw
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        print(f"BYPASS non-utf8 file: {cur}")
        sys.exit(0)
    stripped = strip_comments(text)
    cur_dir = os.path.dirname(cur)
    for m in FROM_STMT_RE.finditer(stripped):
        tail = m.group(1)
        qm = QUOTED_TARGET_RE.match(tail)
        if not qm:
            print(f"BYPASS unparseable import-from clause in {os.path.basename(cur)}")
            sys.exit(0)
        target = qm.group(1) if qm.group(1) is not None else qm.group(2)
        resolved = resolve_import_target(cur_dir, target)
        if resolved is None:
            print(f"BYPASS unresolved import '{target}' in {os.path.basename(cur)}")
            sys.exit(0)
        if resolved not in visited:
            queue.append(resolved)

def feed(h, tag: str, val: bytes):
    h.update(tag.encode('utf-8'))
    h.update(f":{len(val)}:".encode('utf-8'))
    h.update(val)
    h.update(b'\n')

h = hashlib.sha256()
feed(h, "schema", schema.encode('utf-8'))
feed(h, "quint_version", qver.encode('utf-8'))
feed(h, "max_samples", max_samples.encode('utf-8'))
feed(h, "max_steps", max_steps.encode('utf-8'))
feed(h, "seed", seed.encode('utf-8'))
feed(h, "invariant", invariant.encode('utf-8'))
feed(h, "backend", backend.encode('utf-8'))

# Hash root spec first, then imports sorted by relative path from root_dir so
# identical specs across separate git worktrees always share the exact same key.
feed(h, "root_spec", visited[root_real])
imports = []
for p, raw in visited.items():
    if p == root_real:
        continue
    rel = os.path.relpath(p, root_dir).replace('\\', '/')
    imports.append((rel, raw))
imports.sort(key=lambda kv: kv[0])
for rel, raw in imports:
    feed(h, f"import:{rel}", raw)

print(f"OK {h.hexdigest()} {len(visited)}")
PY
)"

CACHEABLE=0
SHA256=""
BYPASS_REASON=""
if [[ "$HASH_INFO" == OK\ * ]]; then
  CACHEABLE=1
  SHA256="$(printf '%s\n' "$HASH_INFO" | awk '{print $2}')"
else
  BYPASS_REASON="${HASH_INFO#BYPASS }"
fi

RUN_ARGS=("--max-samples=${MAX_SAMPLES}" "--max-steps=${MAX_STEPS}")
if [[ -n "$SEED" ]]; then
  RUN_ARGS+=("--seed=${SEED}")
fi
if [[ -n "$INVARIANT" ]]; then
  RUN_ARGS+=("--invariant=${INVARIANT}")
fi
if [[ -n "$BACKEND" ]]; then
  RUN_ARGS+=("--backend=${BACKEND}")
fi
if [[ -n "$N_THREADS" ]]; then
  RUN_ARGS+=("--n-threads=${N_THREADS}")
fi

CACHE_BASE="${KPROVE_CACHE_DIR:-$HOME/.cache/kprove}/quint"
ENTRIES_DIR="$CACHE_BASE/entries"
LOCKS_DIR="$CACHE_BASE/locks"

OWN_LOCK=0
LOCK_DIR=""
OUT_LOG=""
TMP_ENTRY=""

cleanup() {
  if [[ -n "$TMP_ENTRY" && -f "$TMP_ENTRY" ]]; then
    rm -f "$TMP_ENTRY" 2>/dev/null || true
  fi
  if [[ -n "$OUT_LOG" && -f "$OUT_LOG" ]]; then
    rm -f "$OUT_LOG" 2>/dev/null || true
  fi
  if [[ "$OWN_LOCK" -eq 1 && -n "$LOCK_DIR" && -d "$LOCK_DIR" ]]; then
    rm -rf "$LOCK_DIR" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

run_quint_once() {
  OUT_LOG="$(mktemp "${TMPDIR:-/tmp}/quint-cached.XXXXXX")"
  local t0 t1 rc
  t0="$(now_ms)"
  set +e
  {
    "$QUINT_BIN" typecheck "$SPEC_FILE" &&
      "$QUINT_BIN" run "${RUN_ARGS[@]}" "$SPEC_FILE"
  } >"$OUT_LOG" 2>&1
  rc=$?
  set -e
  t1="$(now_ms)"
  LAST_ELAPSED_MS=$((t1 - t0))
  return "$rc"
}

# Uncacheable (unresolved import) or explicit --no-cache: run directly without reading/writing cache.
if [[ "$CACHEABLE" -eq 0 || "$NO_CACHE" -eq 1 ]]; then
  if run_quint_once; then
    if [[ "$CACHEABLE" -eq 0 ]]; then
      printf 'QUINT RUN [uncached: %s] (%dms)\n' "$BYPASS_REASON" "$LAST_ELAPSED_MS"
    else
      printf 'QUINT RUN [%s] (%dms) [no-cache]\n' "$SHA256" "$LAST_ELAPSED_MS"
    fi
    exit 0
  else
    rc=$?
    cat "$OUT_LOG" >&2
    exit "$rc"
  fi
fi

mkdir -p "$ENTRIES_DIR" "$LOCKS_DIR"
CACHE_ENTRY="$ENTRIES_DIR/${SHA256}.ok"
LOCK_DIR="$LOCKS_DIR/${SHA256}.lock"

# Fast lock-free cache hit.
if [[ -f "$CACHE_ENTRY" ]]; then
  printf 'QUINT CACHED [%s]\n' "$SHA256"
  exit 0
fi

# Daemonless single-flight lock via atomic mkdir with stale-PID recovery.
WAIT_START_MS="$(now_ms)"
MAX_WAIT_MS=300000

is_pid_alive() {
  local p="$1"
  [[ "$p" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$p" 2>/dev/null || ps -p "$p" >/dev/null 2>&1
}

lock_age_sec() {
  python3 - "$1" <<'PY'
import os, sys, time
try:
    st = os.stat(sys.argv[1])
    print(int(max(0, time.time() - st.st_mtime)))
except OSError:
    print(0)
PY
}

while true; do
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    OWN_LOCK=1
    printf '%s\n' "$$" > "$LOCK_DIR/pid.tmp.$$"
    mv -f "$LOCK_DIR/pid.tmp.$$" "$LOCK_DIR/pid"
    break
  fi

  # Another agent is running this exact key; check if it already finished.
  if [[ -f "$CACHE_ENTRY" ]]; then
    wait_ms=$(( $(now_ms) - WAIT_START_MS ))
    printf 'QUINT CACHED [%s] (waited %dms)\n' "$SHA256" "$wait_ms"
    exit 0
  fi

  # Stale-PID recovery: reclaim lock only if holder PID is dead (or pid file missing >5s).
  if [[ -f "$LOCK_DIR/pid" ]]; then
    owner_pid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
    if [[ -n "$owner_pid" ]] && ! is_pid_alive "$owner_pid"; then
      stale_tmp="$LOCKS_DIR/.stale.${SHA256}.$$.${RANDOM}"
      if mv "$LOCK_DIR" "$stale_tmp" 2>/dev/null; then
        rm -rf "$stale_tmp" 2>/dev/null || true
      fi
      continue
    fi
  elif [[ -d "$LOCK_DIR" ]]; then
    age="$(lock_age_sec "$LOCK_DIR")"
    if (( age >= 5 )); then
      stale_tmp="$LOCKS_DIR/.stale.${SHA256}.$$.${RANDOM}"
      if mv "$LOCK_DIR" "$stale_tmp" 2>/dev/null; then
        rm -rf "$stale_tmp" 2>/dev/null || true
      fi
      continue
    fi
  fi

  if (( $(now_ms) - WAIT_START_MS >= MAX_WAIT_MS )); then
    # Fallback: run without lock rather than hanging indefinitely.
    break
  fi
  sleep 0.05
done

# Double-check after acquiring lock in case the prior holder just populated the cache.
if [[ -f "$CACHE_ENTRY" ]]; then
  wait_ms=$(( $(now_ms) - WAIT_START_MS ))
  printf 'QUINT CACHED [%s] (waited %dms)\n' "$SHA256" "$wait_ms"
  exit 0
fi

if run_quint_once; then
  summary_line="$(grep -E '^\[ok\]' "$OUT_LOG" | tail -n 1 || true)"
  TMP_ENTRY="$ENTRIES_DIR/.tmp.${SHA256}.$$.${RANDOM}"
  {
    printf 'schema=%s\n' "$CACHE_SCHEMA"
    printf 'quint_version=%s\n' "$QUINT_VERSION"
    printf 'sha256=%s\n' "$SHA256"
    printf 'elapsed_ms=%d\n' "$LAST_ELAPSED_MS"
    printf 'spec=%s\n' "$(basename "$SPEC_FILE")"
    printf 'summary=%s\n' "$summary_line"
  } > "$TMP_ENTRY"
  mv -f "$TMP_ENTRY" "$CACHE_ENTRY"
  TMP_ENTRY=""
  printf 'QUINT RUN [%s] (%dms)\n' "$SHA256" "$LAST_ELAPSED_MS"
  exit 0
else
  rc=$?
  # Never cache failing runs.
  cat "$OUT_LOG" >&2
  exit "$rc"
fi
