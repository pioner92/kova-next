#!/usr/bin/env bash
# Tier-2 incremental content-addressed Quint model-checking & test gate wrapper.
# Zero overhead on daily Kova dev; deduplicates concurrent agents via daemonless mkdir lock.
#
# Usage:
#   scripts/quint-cached.sh --manifest[=<file.tsv>] [--no-cache] [--seed=...] [--backend=...]
#   scripts/quint-cached.sh [--no-cache] [--max-samples=2000] [--max-steps=20] \
#     [--seed=...] --invariant=<NAME> [--invariant=<NAME>...] \
#     [--test=<NAME>...] [--test-match=<REGEX>] [--backend=...] [--n-threads=...] <spec.qnt>
set -euo pipefail

CACHE_SCHEMA="quint-cache-v2"
NO_CACHE=0
MAX_SAMPLES="2000"
MAX_STEPS="20"
CLI_MAX_SAMPLES_SET=0
CLI_MAX_STEPS_SET=0
SEED=""
BACKEND=""
N_THREADS="${QUINT_N_THREADS:-}"
TEST_MATCH=""
ALLOW_NO_INVARIANT=0
MANIFEST_MODE=0
MANIFEST_FILE=""
SPEC_FILE=""
declare -a INVARIANTS=()
declare -a TESTS=()

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF_SCRIPT="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEFAULT_MANIFEST="$REPO_ROOT/specs/quint-manifest.tsv"

usage() {
  cat >&2 <<'EOF'
Usage:
  scripts/quint-cached.sh --manifest[=PATH] [OPTIONS]
  scripts/quint-cached.sh [OPTIONS] <spec.qnt>

Options:
  --manifest[=PATH]      Run all verification entries from TSV manifest
                         (default: specs/quint-manifest.tsv)
  --invariant=NAME       Invariant expression/name passed to quint run (repeatable)
  --test=NAME            Named Quint `run` test verified via exact --match (repeatable)
  --test-match=REGEX     Regex passed to quint test --match (must match >=1 test)
  --allow-no-invariant   Explicitly allow bare simulation without --invariant/--test
                         (disallowed in --manifest mode)
  --no-cache             Bypass cache read/write and force a fresh Quint run
  --max-samples=N        Maximum simulation traces (default: 2000)
  --max-steps=N          Maximum steps per trace (default: 20)
  --seed=SEED            Explicit PRNG seed passed to quint run/test
  --backend=NAME         Quint simulation/test backend (optional)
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
    --manifest=*)
      MANIFEST_MODE=1
      MANIFEST_FILE="${1#*=}"
      shift
      ;;
    --manifest)
      MANIFEST_MODE=1
      if (($# >= 2)) && [[ "$2" != -* ]]; then
        MANIFEST_FILE="$2"
        shift 2
      else
        MANIFEST_FILE="$DEFAULT_MANIFEST"
        shift
      fi
      ;;
    --max-samples=*)
      MAX_SAMPLES="${1#*=}"
      CLI_MAX_SAMPLES_SET=1
      shift
      ;;
    --max-samples)
      MAX_SAMPLES="${2:?--max-samples requires a value}"
      CLI_MAX_SAMPLES_SET=1
      shift 2
      ;;
    --max-steps=*)
      MAX_STEPS="${1#*=}"
      CLI_MAX_STEPS_SET=1
      shift
      ;;
    --max-steps)
      MAX_STEPS="${2:?--max-steps requires a value}"
      CLI_MAX_STEPS_SET=1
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
      val="${1#*=}"
      if [[ -z "$val" ]]; then
        echo "ERROR: --invariant requires a non-empty name" >&2
        exit 2
      fi
      INVARIANTS+=("$val")
      shift
      ;;
    --invariant)
      val="${2:?--invariant requires a value}"
      if [[ -z "$val" ]]; then
        echo "ERROR: --invariant requires a non-empty name" >&2
        exit 2
      fi
      INVARIANTS+=("$val")
      shift 2
      ;;
    --test=*)
      val="${1#*=}"
      if [[ -z "$val" ]]; then
        echo "ERROR: --test requires a non-empty name" >&2
        exit 2
      fi
      TESTS+=("$val")
      shift
      ;;
    --test)
      val="${2:?--test requires a value}"
      if [[ -z "$val" ]]; then
        echo "ERROR: --test requires a non-empty name" >&2
        exit 2
      fi
      TESTS+=("$val")
      shift 2
      ;;
    --test-match=*)
      TEST_MATCH="${1#*=}"
      shift
      ;;
    --test-match)
      TEST_MATCH="${2:?--test-match requires a value}"
      shift 2
      ;;
    --allow-no-invariant)
      ALLOW_NO_INVARIANT=1
      shift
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

# Manifest / verification gate mode: validate and dispatch every entry.
if [[ "$MANIFEST_MODE" -eq 1 ]]; then
  if [[ -n "$SPEC_FILE" ]]; then
    echo "ERROR: cannot pass <spec.qnt> alongside --manifest" >&2
    exit 2
  fi
  if [[ "$ALLOW_NO_INVARIANT" -eq 1 ]]; then
    echo "ERROR: --allow-no-invariant is forbidden in --manifest gate mode" >&2
    exit 2
  fi
  if [[ -z "$MANIFEST_FILE" || ! -f "$MANIFEST_FILE" || ! -r "$MANIFEST_FILE" ]]; then
    echo "ERROR: manifest file not readable: $MANIFEST_FILE" >&2
    exit 2
  fi

  MANIFEST_DIR="$(cd "$(dirname "$MANIFEST_FILE")" && pwd)"
  ENTRY_COUNT=0
  LINE_NO=0

  while IFS= read -r raw_line || [[ -n "$raw_line" ]]; do
    LINE_NO=$((LINE_NO + 1))
    line="${raw_line%$'\r'}"
    trimmed="$(printf '%s' "$line" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    if [[ -z "$trimmed" || "$trimmed" == \#* ]]; then
      continue
    fi

    IFS=$'\t' read -r col_spec col_invs col_tests col_samples col_steps col_extra <<< "$line"
    if [[ -n "${col_extra:-}" ]]; then
      echo "ERROR: $MANIFEST_FILE:$LINE_NO: too many tab-separated columns" >&2
      exit 2
    fi
    if [[ -z "${col_spec:-}" ]]; then
      echo "ERROR: $MANIFEST_FILE:$LINE_NO: missing spec_path column" >&2
      exit 2
    fi
    if [[ -z "${col_invs:-}" || "$col_invs" == "-" ]]; then
      echo "ERROR: $MANIFEST_FILE:$LINE_NO: manifest gate entry '$col_spec' must declare at least one invariant" >&2
      exit 2
    fi

    if [[ "$col_spec" == /* ]]; then
      resolved_spec="$col_spec"
    else
      resolved_spec="$MANIFEST_DIR/$col_spec"
    fi

    declare -a child_args=()
    if [[ "$NO_CACHE" -eq 1 ]]; then
      child_args+=("--no-cache")
    fi
    if [[ "$CLI_MAX_SAMPLES_SET" -eq 1 ]]; then
      child_args+=("--max-samples=${MAX_SAMPLES}")
    elif [[ -n "${col_samples:-}" && "$col_samples" != "-" ]]; then
      child_args+=("--max-samples=${col_samples}")
    fi
    if [[ "$CLI_MAX_STEPS_SET" -eq 1 ]]; then
      child_args+=("--max-steps=${MAX_STEPS}")
    elif [[ -n "${col_steps:-}" && "$col_steps" != "-" ]]; then
      child_args+=("--max-steps=${col_steps}")
    fi
    if [[ -n "$SEED" ]]; then
      child_args+=("--seed=${SEED}")
    fi
    if [[ -n "$BACKEND" ]]; then
      child_args+=("--backend=${BACKEND}")
    fi
    if [[ -n "$N_THREADS" ]]; then
      child_args+=("--n-threads=${N_THREADS}")
    fi

    inv_added=0
    IFS=',' read -r -a row_invs <<< "$col_invs"
    for item in "${row_invs[@]}"; do
      item="$(printf '%s' "$item" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
      if [[ -n "$item" ]]; then
        child_args+=("--invariant=${item}")
        inv_added=$((inv_added + 1))
      fi
    done
    if [[ "$inv_added" -eq 0 ]]; then
      echo "ERROR: $MANIFEST_FILE:$LINE_NO: manifest gate entry '$col_spec' has empty invariant list" >&2
      exit 2
    fi

    if [[ -n "${col_tests:-}" && "$col_tests" != "-" ]]; then
      IFS=',' read -r -a row_tests <<< "$col_tests"
      for item in "${row_tests[@]}"; do
        item="$(printf '%s' "$item" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
        if [[ -n "$item" ]]; then
          child_args+=("--test=${item}")
        fi
      done
    fi

    # Forward any extra CLI invariants/tests if explicitly appended.
    if (( ${#INVARIANTS[@]} > 0 )); then
      for item in "${INVARIANTS[@]}"; do
        child_args+=("--invariant=${item}")
      done
    fi
    if (( ${#TESTS[@]} > 0 )); then
      for item in "${TESTS[@]}"; do
        child_args+=("--test=${item}")
      done
    fi
    if [[ -n "$TEST_MATCH" ]]; then
      child_args+=("--test-match=${TEST_MATCH}")
    fi

    ENTRY_COUNT=$((ENTRY_COUNT + 1))
    "$SELF_SCRIPT" "${child_args[@]}" "$resolved_spec"
  done < "$MANIFEST_FILE"

  if [[ "$ENTRY_COUNT" -eq 0 ]]; then
    echo "ERROR: manifest contains zero verification entries: $MANIFEST_FILE" >&2
    exit 2
  fi
  exit 0
fi

if [[ -z "$SPEC_FILE" ]]; then
  echo "ERROR: missing <spec.qnt> argument (or pass --manifest)" >&2
  usage
  exit 2
fi

if [[ ! -f "$SPEC_FILE" || ! -r "$SPEC_FILE" ]]; then
  echo "ERROR: spec file not readable: $SPEC_FILE" >&2
  exit 2
fi

if (( ${#INVARIANTS[@]} == 0 && ${#TESTS[@]} == 0 )) && [[ -z "$TEST_MATCH" && "$ALLOW_NO_INVARIANT" -eq 0 ]]; then
  echo "ERROR: refusing bare default Quint run without --invariant=<name>, --test=<name>, --test-match=<regex>, or --manifest." >&2
  echo "HINT: run 'scripts/quint-cached.sh --manifest' for the project gate, or pass --invariant=... / --test=... (or --allow-no-invariant for exploratory simulation)." >&2
  exit 2
fi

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

INVARIANTS_JOINED=""
if (( ${#INVARIANTS[@]} > 0 )); then
  INVARIANTS_JOINED="$(printf '%s\n' "${INVARIANTS[@]}")"
fi
TESTS_JOINED=""
if (( ${#TESTS[@]} > 0 )); then
  TESTS_JOINED="$(printf '%s\n' "${TESTS[@]}")"
fi

# Compute content-addressed SHA-256 over schema, quint version, flags, invariants,
# named tests, spec bytes, and all recursively resolved imported `.qnt` files.
# Parses Quint import/export statements across arbitrary newlines and comments.
# Prints:
#   OK <64-hex-sha256> <file_count>
# or on any unresolved/unparseable import:
#   BYPASS <reason>
HASH_INFO="$(python3 - \
  "$SPEC_FILE" \
  "$CACHE_SCHEMA" \
  "$QUINT_VERSION" \
  "$MAX_SAMPLES" \
  "$MAX_STEPS" \
  "$SEED" \
  "$INVARIANTS_JOINED" \
  "$TESTS_JOINED" \
  "$TEST_MATCH" \
  "$ALLOW_NO_INVARIANT" \
  "$BACKEND" <<'PY'
import hashlib
import os
import sys

(
    spec_path,
    schema,
    qver,
    max_samples,
    max_steps,
    seed,
    invariants_joined,
    tests_joined,
    test_match,
    allow_no_inv,
    backend,
) = sys.argv[1:12]

root_real = os.path.realpath(spec_path)
root_dir = os.path.dirname(root_real)

VALID_DECL_NEXT = {
    ("PUNCT", "}"),
    ("PUNCT", ";"),
    ("IDENT", "import"),
    ("IDENT", "export"),
    ("IDENT", "pure"),
    ("IDENT", "val"),
    ("IDENT", "def"),
    ("IDENT", "action"),
    ("IDENT", "temporal"),
    ("IDENT", "var"),
    ("IDENT", "const"),
    ("IDENT", "type"),
    ("IDENT", "assume"),
    ("IDENT", "run"),
    ("IDENT", "module"),
    ("IDENT", "invariant"),
}


def tokenize_quint(text: str, fname: str):
    """Tokenize Quint source into (kind, value) tokens, stripping whitespace & comments.
    Note: single quote `'` is Quint's next-state prime operator, NOT a string delimiter.
    """
    tokens = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                return None, f"unclosed block comment in {fname}"
            i = end + 2
            continue
        if ch == '"':
            i += 1
            buf = []
            closed = False
            while i < n:
                c = text[i]
                if c == "\\":
                    if i + 1 >= n:
                        return None, f"unterminated escape in string in {fname}"
                    nxt = text[i + 1]
                    esc = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
                    buf.append(esc.get(nxt, nxt))
                    i += 2
                elif c == '"':
                    i += 1
                    closed = True
                    break
                elif c == "\n":
                    return None, f"unclosed string literal in {fname}"
                else:
                    buf.append(c)
                    i += 1
            if not closed:
                return None, f"unclosed string literal in {fname}"
            tokens.append(("STR", "".join(buf)))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (text[i].isalnum() or text[i] == "_"):
                i += 1
            tokens.append(("IDENT", text[start:i]))
            continue
        if ch.isdigit():
            start = i
            i += 1
            while i < n and (text[i].isalnum() or text[i] == "_"):
                i += 1
            tokens.append(("NUM", text[start:i]))
            continue
        if ch == ":" and i + 1 < n and text[i + 1] == ":":
            tokens.append(("PUNCT", "::"))
            i += 2
            continue
        tokens.append(("PUNCT", ch))
        i += 1
    return tokens, None


def extract_import_targets(tokens, fname: str):
    """Extract all `from "..."` paths from Quint import/export declarations across newlines/comments.
    Fail-safe: returns (None, reason) if any import/export has unrecognized syntax.
    """
    targets = []
    n = len(tokens)
    i = 0
    brace_depth = 0
    paren_depth = 0
    bracket_depth = 0

    while i < n:
        kind, val = tokens[i]
        if kind == "PUNCT":
            if val == "{":
                brace_depth += 1
            elif val == "}":
                brace_depth -= 1
            elif val == "(":
                paren_depth += 1
            elif val == ")":
                paren_depth -= 1
            elif val == "[":
                bracket_depth += 1
            elif val == "]":
                bracket_depth -= 1
            if brace_depth < 0 or paren_depth < 0 or bracket_depth < 0:
                return None, f"unbalanced delimiters in {fname}"
            i += 1
            continue

        if kind == "IDENT" and val in ("import", "export"):
            prev = tokens[i - 1] if i > 0 else None
            if prev in (("PUNCT", "."), ("PUNCT", "::")):
                i += 1
                continue
            if paren_depth != 0 or bracket_depth != 0 or brace_depth > 1:
                return None, f"unexpected {val} inside nested expression in {fname}"

            stmt_kw = val
            j = i + 1
            if j >= n or tokens[j][0] != "IDENT":
                return None, f"unrecognized {stmt_kw} syntax in {fname}"
            j += 1

            # Optional module instantiation arguments: `import M(a = 1, b = 2)`
            if j < n and tokens[j] == ("PUNCT", "("):
                depth = 0
                while j < n:
                    if tokens[j] == ("PUNCT", "("):
                        depth += 1
                    elif tokens[j] == ("PUNCT", ")"):
                        depth -= 1
                        if depth == 0:
                            j += 1
                            break
                    j += 1
                if depth != 0:
                    return None, f"unclosed '(' in {stmt_kw} statement in {fname}"

            # Optional `.ident` chain or terminal `.*`
            while j < n and tokens[j] == ("PUNCT", "."):
                j += 1
                if j >= n:
                    return None, f"incomplete {stmt_kw} selector in {fname}"
                if tokens[j] == ("PUNCT", "*"):
                    j += 1
                    break
                if tokens[j][0] == "IDENT":
                    j += 1
                else:
                    return None, f"unrecognized {stmt_kw} selector in {fname}"

            # Optional `as Alias`
            if j < n and tokens[j] == ("IDENT", "as"):
                j += 1
                if j >= n or tokens[j][0] != "IDENT":
                    return None, f"unrecognized {stmt_kw} alias in {fname}"
                j += 1

            # Optional `from "path"`
            if j < n and tokens[j] == ("IDENT", "from"):
                j += 1
                if j >= n or tokens[j][0] != "STR":
                    return None, f"unparseable {stmt_kw}-from target in {fname}"
                target_str = tokens[j][1]
                if not target_str:
                    return None, f"empty {stmt_kw}-from target in {fname}"
                targets.append(target_str)
                j += 1

            # Fail-safe boundary check: anything unexpected following an import/export
            # bypasses cache rather than risking a missed dependency.
            if j < n and tokens[j] not in VALID_DECL_NEXT:
                return None, (
                    f"unrecognized token '{tokens[j][1]}' following {stmt_kw} statement in {fname}"
                )

            i = j
            continue

        i += 1

    if brace_depth != 0 or paren_depth != 0 or bracket_depth != 0:
        return None, f"unbalanced delimiters in {fname}"
    return targets, None


def resolve_import_target(cur_dir: str, raw_target: str):
    if not raw_target:
        return None
    cand = os.path.normpath(os.path.join(cur_dir, raw_target))
    if os.path.isfile(cand) and os.access(cand, os.R_OK):
        return os.path.realpath(cand)
    if not cand.endswith(".qnt"):
        cand_qnt = cand + ".qnt"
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
        with open(cur, "rb") as f:
            raw = f.read()
    except OSError as exc:
        print(f"BYPASS unreadable file: {cur} ({exc})")
        sys.exit(0)
    visited[cur] = raw
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        print(f"BYPASS non-utf8 file: {cur}")
        sys.exit(0)

    fname = os.path.basename(cur)
    tokens, tok_err = tokenize_quint(text, fname)
    if tok_err is not None:
        print(f"BYPASS {tok_err}")
        sys.exit(0)

    targets, parse_err = extract_import_targets(tokens, fname)
    if parse_err is not None:
        print(f"BYPASS {parse_err}")
        sys.exit(0)

    cur_dir = os.path.dirname(cur)
    for target in targets:
        resolved = resolve_import_target(cur_dir, target)
        if resolved is None:
            print(f"BYPASS unresolved import '{target}' in {fname}")
            sys.exit(0)
        if resolved not in visited:
            queue.append(resolved)


def feed(h, tag: str, val: bytes):
    h.update(tag.encode("utf-8"))
    h.update(f":{len(val)}:".encode("utf-8"))
    h.update(val)
    h.update(b"\n")


h = hashlib.sha256()
feed(h, "schema", schema.encode("utf-8"))
feed(h, "quint_version", qver.encode("utf-8"))
feed(h, "max_samples", max_samples.encode("utf-8"))
feed(h, "max_steps", max_steps.encode("utf-8"))
feed(h, "seed", seed.encode("utf-8"))
feed(h, "invariants", invariants_joined.encode("utf-8"))
feed(h, "tests", tests_joined.encode("utf-8"))
feed(h, "test_match", test_match.encode("utf-8"))
feed(h, "allow_no_invariant", allow_no_inv.encode("utf-8"))
feed(h, "backend", backend.encode("utf-8"))

# Hash root spec first, then imports sorted by relative path from root_dir so
# identical specs across separate git worktrees share the exact same key.
feed(h, "root_spec", visited[root_real])
imports = []
for p, raw in visited.items():
    if p == root_real:
        continue
    rel = os.path.relpath(p, root_dir).replace("\\", "/")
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
TEST_ARGS=("--max-samples=${MAX_SAMPLES}")
if [[ -n "$SEED" ]]; then
  RUN_ARGS+=("--seed=${SEED}")
  TEST_ARGS+=("--seed=${SEED}")
fi
if [[ -n "$BACKEND" ]]; then
  RUN_ARGS+=("--backend=${BACKEND}")
  TEST_ARGS+=("--backend=${BACKEND}")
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

escape_regex() {
  python3 -c 'import re, sys; print(re.escape(sys.argv[1]))' "$1"
}

run_quint_once() {
  OUT_LOG="$(mktemp "${TMPDIR:-/tmp}/quint-cached.XXXXXX")"
  local t0 t1 rc
  t0="$(now_ms)"
  set +e
  (
    "$QUINT_BIN" typecheck "$SPEC_FILE" || exit $?
    if (( ${#INVARIANTS[@]} > 0 )); then
      for inv in "${INVARIANTS[@]}"; do
        "$QUINT_BIN" run "${RUN_ARGS[@]}" "--invariant=${inv}" "$SPEC_FILE" || exit $?
      done
    elif [[ "$ALLOW_NO_INVARIANT" -eq 1 ]]; then
      "$QUINT_BIN" run "${RUN_ARGS[@]}" "$SPEC_FILE" || exit $?
    fi
    if (( ${#TESTS[@]} > 0 )); then
      for tst in "${TESTS[@]}"; do
        tst_re="$(escape_regex "$tst")"
        "$QUINT_BIN" test "${TEST_ARGS[@]}" "--match=^${tst_re}$" "$SPEC_FILE" || exit $?
      done
    fi
    if [[ -n "$TEST_MATCH" ]]; then
      "$QUINT_BIN" test "${TEST_ARGS[@]}" "--match=${TEST_MATCH}" "$SPEC_FILE" || exit $?
    fi
  ) >"$OUT_LOG" 2>&1
  rc=$?
  set -e
  t1="$(now_ms)"
  LAST_ELAPSED_MS=$((t1 - t0))
  return "$rc"
}

# Uncacheable (unparseable/unresolved import) or explicit --no-cache: run directly without cache.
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
    if [[ "$CACHEABLE" -eq 0 ]]; then
      printf 'QUINT FAIL [uncached: %s] (%dms)\n' "$BYPASS_REASON" "$LAST_ELAPSED_MS" >&2
    fi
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
  summary_line="$(grep -E '^\[ok\]|passing' "$OUT_LOG" | tail -n 1 || true)"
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
