#!/usr/bin/env bash
# Tier-2 incremental content-addressed Quint model-checking & test gate wrapper.
# Zero overhead on daily Kova dev; deduplicates concurrent agents via daemonless mkdir lock.
#
# Usage:
#   scripts/quint-cached.sh --manifest[=<file.tsv>] [--no-cache] [--seed=...] [--backend=...]
#   scripts/quint-cached.sh [--no-cache] [--main=<MODULE>] [--max-samples=2000] [--max-steps=20] \
#     [--seed=...] --invariant=<NAME> [--invariant=<NAME>...] \
#     [--test=<NAME>...] [--test-match=<REGEX>] [--backend=...] [--n-threads=...] <spec.qnt>
set -euo pipefail

CACHE_SCHEMA="quint-cache-v4"
NO_CACHE=0
MAX_SAMPLES="2000"
MAX_STEPS="20"
CLI_MAX_SAMPLES_SET=0
CLI_MAX_STEPS_SET=0
SEED=""
MAIN_MODULE=""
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
  --main=MODULE          Explicit main module passed to quint run/test
  --invariant=NAME       Invariant expression/name passed to quint run (repeatable)
  --test=NAME            Named Quint `run` test verified via exact --match (repeatable)
  --test-match=REGEX     Regex passed to quint test --match (must match >=1 passing test)
  --allow-no-invariant   Explicitly allow bare simulation without --invariant/--test
                         (disallowed in --manifest mode)
  --no-cache             Bypass cache read/write and force a fresh Quint run
  --max-samples=N        Maximum simulation traces (positive integer >= 1, default: 2000)
  --max-steps=N          Maximum steps per trace (positive integer >= 1, default: 20)
  --seed=SEED            Explicit PRNG seed (decimal or 0xHEX); if omitted, a fresh random
                         seed is generated per run and recorded in cache key & receipt
  --backend=NAME         Quint simulation/test backend (optional)
  --n-threads=N          Worker threads for Quint native backend (optional)
  -h, --help             Show this help
EOF
}

validate_positive_int() {
  local flag="$1"
  local val="$2"
  if [[ ! "$val" =~ ^[1-9][0-9]*$ ]]; then
    echo "ERROR: ${flag} must be a positive integer (>= 1), got '${val}'" >&2
    exit 2
  fi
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
    --main=*)
      MAIN_MODULE="${1#*=}"
      if [[ -z "$MAIN_MODULE" ]]; then
        echo "ERROR: --main requires a non-empty module name" >&2
        exit 2
      fi
      shift
      ;;
    --main)
      MAIN_MODULE="${2:?--main requires a value}"
      if [[ -z "$MAIN_MODULE" ]]; then
        echo "ERROR: --main requires a non-empty module name" >&2
        exit 2
      fi
      shift 2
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

# R3-024: Validate simulation sample/step budgets upfront before manifest dispatch or execution.
validate_positive_int "--max-samples" "$MAX_SAMPLES"
validate_positive_int "--max-steps" "$MAX_STEPS"
if [[ -n "$N_THREADS" ]]; then
  validate_positive_int "--n-threads" "$N_THREADS"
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
    if [[ -n "$MAIN_MODULE" ]]; then
      child_args+=("--main=${MAIN_MODULE}")
    fi
    if [[ "$CLI_MAX_SAMPLES_SET" -eq 1 ]]; then
      child_args+=("--max-samples=${MAX_SAMPLES}")
    elif [[ -n "${col_samples:-}" && "$col_samples" != "-" ]]; then
      validate_positive_int "$MANIFEST_FILE:$LINE_NO max_samples" "$col_samples"
      child_args+=("--max-samples=${col_samples}")
    fi
    if [[ "$CLI_MAX_STEPS_SET" -eq 1 ]]; then
      child_args+=("--max-steps=${MAX_STEPS}")
    elif [[ -n "${col_steps:-}" && "$col_steps" != "-" ]]; then
      validate_positive_int "$MANIFEST_FILE:$LINE_NO max_steps" "$col_steps"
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

# R4-019: Always resolve an explicit deterministic seed BEFORE hashing or running Quint.
# - Explicit --seed=<N> is normalized to canonical lowercase 0x<hex> for deterministic cache hits.
# - Omitted (or --seed=random) generates a fresh random seed so unseeded random runs never
#   silently reuse another run's sample and always record exact reproducible provenance.
if [[ -z "$SEED" || "$SEED" == "random" ]]; then
  EFFECTIVE_SEED="$(python3 -c 'import secrets; print(hex(secrets.randbelow((1 << 52) - 1) + 1))')"
  SEED_SOURCE="generated"
else
  EFFECTIVE_SEED="$(python3 - "$SEED" <<'PY'
import sys
raw = sys.argv[1].strip()
try:
    if raw.startswith(("0x", "0X")):
        val = int(raw, 16)
    elif raw.isdigit():
        val = int(raw, 10)
    else:
        raise ValueError("not an unsigned decimal or 0x-hex integer")
    if val < 0 or val >= (1 << 64):
        raise ValueError("seed out of 64-bit unsigned range")
except ValueError as exc:
    print(f"ERROR: invalid --seed '{raw}': {exc}", file=sys.stderr)
    sys.exit(2)
print(hex(val))
PY
)"
  SEED_SOURCE="explicit"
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

# Quint 0.35.0's Rust runner starts each selected test independently with the
# same explicit seed and sample budget. Its TypeScript runner shares an RNG
# across selected tests instead. Batch only the audited Rust dispatch; retain
# separate exact-match invocations for TypeScript and unknown versions/backends.
BATCH_NAMED_TESTS=0
if [[ "$QUINT_VERSION" == "0.35.0" && ( -z "$BACKEND" || "$BACKEND" == rust ) ]]; then
  BATCH_NAMED_TESTS=1
fi

# Validate the complete inventory before any cache lookup, including duplicate
# requested names on the separate-test fallback. Generate the literal selectors
# in a single process even when dispatching separate tests.
NAMED_TEST_MATCHES=""
if (( ${#TESTS[@]} > 0 )); then
  NAMED_TEST_MATCHES="$(python3 - "$BATCH_NAMED_TESTS" "${TESTS[@]}" <<'PYREGEX'
import re, sys
batch = sys.argv[1] == "1"
names = sys.argv[2:]
if not names or not all(names) or len(set(names)) != len(names):
    print("ERROR: duplicate or empty named-test inventory", file=sys.stderr)
    sys.exit(2)
# Named tests are identifiers, not multiline expressions. Reject line breaks
# before the legacy newline-delimited cache-key input is constructed.
if any("\n" in name or "\r" in name for name in names):
    print("ERROR: named test must be a single line", file=sys.stderr)
    sys.exit(2)
# The explicit anchors and escaped literals are important: --match otherwise
# accepts arbitrary regexes and may accidentally select a different test.
escaped = [re.escape(name) for name in names]
if batch and len(escaped) > 1:
    print("^(?:" + "|".join(escaped) + ")$")
else:
    for name in escaped:
        print("^" + name + "$")
PYREGEX
)" || exit $?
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

# Compute content-addressed SHA-256 (quint-cache-v4) over schema, quint version,
# explicit & effective main module identity (R3-011), subcommands, flags, effective seed (R4-019),
# invariants, named tests, spec bytes, and all recursively resolved imported `.qnt` files using
# Quint's exact `.qnt` import resolution rule (R3-012).
# Prints:
#   OK <64-hex-sha256> <file_count> <effective_main>
# or on any unresolved/ambiguous/unparseable import:
#   BYPASS <reason>
HASH_INFO="$(python3 - \
  "$SPEC_FILE" \
  "$CACHE_SCHEMA" \
  "$QUINT_VERSION" \
  "$MAX_SAMPLES" \
  "$MAX_STEPS" \
  "$EFFECTIVE_SEED" \
  "$INVARIANTS_JOINED" \
  "$TESTS_JOINED" \
  "$TEST_MATCH" \
  "$ALLOW_NO_INVARIANT" \
  "$BACKEND" \
  "$MAIN_MODULE" \
  "$N_THREADS" <<'PY'
import hashlib
import os
import sys

(
    spec_path,
    schema,
    qver,
    max_samples,
    max_steps,
    effective_seed,
    invariants_joined,
    tests_joined,
    test_match,
    allow_no_inv,
    backend,
    explicit_main,
    n_threads,
) = sys.argv[1:14]

root_real = os.path.realpath(spec_path)
root_dir = os.path.dirname(root_real)

# Match Node's `path.basename(spec_path, '.qnt')` used by Quint cliHelpers.js:78.
spec_base = os.path.basename(spec_path)
spec_stem = spec_base[:-4] if spec_base.endswith(".qnt") else spec_base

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


def extract_top_level_modules(tokens):
    """Return top-level module names declared at brace_depth == 0 in declaration order."""
    modules = []
    brace_depth = 0
    paren_depth = 0
    bracket_depth = 0
    n = len(tokens)
    i = 0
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
            i += 1
            continue
        if (
            brace_depth == 0
            and paren_depth == 0
            and bracket_depth == 0
            and kind == "IDENT"
            and val == "module"
            and i + 1 < n
            and tokens[i + 1][0] == "IDENT"
        ):
            modules.append(tokens[i + 1][1])
            i += 2
            continue
        i += 1
    return modules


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
    """Match Quint's exact parser resolution (`quintParserFrontend.js:159`):
    Quint ALWAYS loads `path.normalize(path.join(stemPath, decl.fromSource + '.qnt'))`.
    Never prefer an extensionless sibling file `foo` over `foo.qnt` (R3-012).
    """
    if not raw_target:
        return None, "empty import target"
    cand_qnt = os.path.normpath(os.path.join(cur_dir, raw_target + ".qnt"))
    if raw_target.endswith(".qnt"):
        cand_exact = os.path.normpath(os.path.join(cur_dir, raw_target))
        if os.path.isfile(cand_exact):
            return None, f"ambiguous .qnt-suffixed import '{raw_target}'"
        if os.path.isfile(cand_qnt) and os.access(cand_qnt, os.R_OK):
            return os.path.realpath(cand_qnt), None
        return None, f"unresolved import '{raw_target}'"
    if os.path.isfile(cand_qnt) and os.access(cand_qnt, os.R_OK):
        return os.path.realpath(cand_qnt), None
    return None, f"unresolved import '{raw_target}'"


visited = {}  # realpath -> bytes
root_modules = None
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

    if cur == root_real:
        root_modules = extract_top_level_modules(tokens)

    targets, parse_err = extract_import_targets(tokens, fname)
    if parse_err is not None:
        print(f"BYPASS {parse_err}")
        sys.exit(0)

    cur_dir = os.path.dirname(cur)
    for target in targets:
        resolved, res_err = resolve_import_target(cur_dir, target)
        if resolved is None:
            print(f"BYPASS {res_err} in {fname}")
            sys.exit(0)
        if resolved not in visited:
            queue.append(resolved)

# R3-011: Exact Quint effective main module resolution (cliHelpers.js:68-79):
#   1. Explicit --main if provided
#   2. Single module name if the root spec declares exactly one module
#   3. Otherwise basename(input, '.qnt')
if explicit_main:
    effective_main = explicit_main
elif root_modules is not None and len(root_modules) == 1:
    effective_main = root_modules[0]
else:
    effective_main = spec_stem

subcommands = ["typecheck"]
if invariants_joined or allow_no_inv == "1":
    subcommands.append("run")
if tests_joined or test_match:
    subcommands.append("test")


def feed(h, tag: str, val: bytes):
    h.update(tag.encode("utf-8"))
    h.update(f":{len(val)}:".encode("utf-8"))
    h.update(val)
    h.update(b"\n")


h = hashlib.sha256()
feed(h, "schema", schema.encode("utf-8"))
feed(h, "quint_version", qver.encode("utf-8"))
feed(h, "explicit_main", explicit_main.encode("utf-8"))
feed(h, "spec_stem", spec_stem.encode("utf-8"))
feed(h, "effective_main", effective_main.encode("utf-8"))
feed(h, "subcommands", ",".join(subcommands).encode("utf-8"))
feed(h, "max_samples", max_samples.encode("utf-8"))
feed(h, "max_steps", max_steps.encode("utf-8"))
feed(h, "effective_seed", effective_seed.encode("utf-8"))
feed(h, "invariants", invariants_joined.encode("utf-8"))
feed(h, "tests", tests_joined.encode("utf-8"))
feed(h, "test_match", test_match.encode("utf-8"))
feed(h, "allow_no_invariant", allow_no_inv.encode("utf-8"))
feed(h, "backend", backend.encode("utf-8"))
feed(h, "n_threads", n_threads.encode("utf-8"))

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

print(f"OK {h.hexdigest()} {len(visited)} {effective_main}")
PY
)"

CACHEABLE=0
SHA256=""
EFFECTIVE_MAIN=""
BYPASS_REASON=""
if [[ "$HASH_INFO" == OK\ * ]]; then
  CACHEABLE=1
  SHA256="$(printf '%s\n' "$HASH_INFO" | awk '{print $2}')"
  EFFECTIVE_MAIN="$(printf '%s\n' "$HASH_INFO" | awk '{print $4}')"
else
  BYPASS_REASON="${HASH_INFO#BYPASS }"
fi

RUN_ARGS=("--max-samples=${MAX_SAMPLES}" "--max-steps=${MAX_STEPS}" "--seed=${EFFECTIVE_SEED}")
TEST_ARGS=("--max-samples=${MAX_SAMPLES}" "--seed=${EFFECTIVE_SEED}")
if [[ -n "$MAIN_MODULE" ]]; then
  RUN_ARGS+=("--main=${MAIN_MODULE}")
  TEST_ARGS+=("--main=${MAIN_MODULE}")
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
STEP_DIR=""
TMP_ENTRY=""

cleanup() {
  if [[ -n "$TMP_ENTRY" && -f "$TMP_ENTRY" ]]; then
    rm -f "$TMP_ENTRY" 2>/dev/null || true
  fi
  if [[ -n "$OUT_LOG" && -f "$OUT_LOG" ]]; then
    rm -f "$OUT_LOG" 2>/dev/null || true
  fi
  if [[ -n "$STEP_DIR" && -d "$STEP_DIR" ]]; then
    rm -rf "$STEP_DIR" 2>/dev/null || true
  fi
  if [[ "$OWN_LOCK" -eq 1 && -n "$LOCK_DIR" && -d "$LOCK_DIR" ]]; then
    rm -rf "$LOCK_DIR" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

verify_run_output() {
  local log_path="$1"
  local label="$2"
  python3 - "$log_path" "$label" <<'PY'
import pathlib, re, sys

log_path, label = sys.argv[1], sys.argv[2]
raw = pathlib.Path(log_path).read_text(encoding="utf-8", errors="replace")
clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw)

if "[ok] No violation found" not in clean and "[observed]" not in clean:
    print(f"ERROR: quint run ({label}) did not report [ok] or [observed]", file=sys.stderr)
    sys.exit(1)

if re.search(r"\b0/0\s+samples\b", clean):
    print(f"ERROR: quint run ({label}) executed 0 samples", file=sys.stderr)
    sys.exit(1)

sample_matches = re.findall(r"\b(\d+)/(\d+)\s+samples\b", clean)
if sample_matches:
    done, total = int(sample_matches[-1][0]), int(sample_matches[-1][1])
    if total < 1 or done < 1:
        print(f"ERROR: quint run ({label}) executed insufficient samples ({done}/{total})", file=sys.stderr)
        sys.exit(1)

m_trace = re.search(r"Trace length statistics:\s*max=(\d+),\s*min=(\d+)", clean)
if m_trace:
    if int(m_trace.group(1)) < 1:
        print(f"ERROR: quint run ({label}) reported zero-length traces", file=sys.stderr)
        sys.exit(1)
PY
}

verify_test_json() {
  local json_path="$1"
  local log_path="$2"
  local quint_rc="$3"
  shift 3
  python3 - "$json_path" "$log_path" "$quint_rc" "$@" <<'PY'
import json, pathlib, re, sys

json_path, log_path, rc_s = sys.argv[1:4]
expected_names = sys.argv[4:]
quint_rc = int(rc_s)
raw_log = pathlib.Path(log_path).read_text(encoding="utf-8", errors="replace") if pathlib.Path(log_path).exists() else ""
clean_log = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw_log)

data = None
if pathlib.Path(json_path).is_file():
    try:
        data = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR: failed to parse quint test JSON output: {exc}", file=sys.stderr)
        sys.exit(1)

if quint_rc != 0:
    if isinstance(data, dict):
        msg = data.get("message")
        errs = data.get("errors") or []
        if msg:
            print(f"quint test error: {msg}", file=sys.stderr)
        for e in errs:
            print(f"  {e}", file=sys.stderr)
    sys.exit(quint_rc)

if not isinstance(data, dict) or data.get("stage") != "testing":
    print(f"ERROR: missing or invalid quint test result JSON (expected stage='testing')", file=sys.stderr)
    sys.exit(1)

passed = data.get("passed")
failed = data.get("failed")
ignored = data.get("ignored")

if not all(isinstance(items, list) and all(isinstance(name, str) and name for name in items)
           for items in (passed, failed, ignored)):
    print("ERROR: malformed passed/failed/ignored lists in quint test JSON", file=sys.stderr)
    sys.exit(1)

if len(failed) > 0:
    print(f"ERROR: quint test reported failed test(s): {failed}", file=sys.stderr)
    sys.exit(1)
if "errors" in data and data["errors"] != []:
    print(f"ERROR: quint test reported errors: {data['errors']}", file=sys.stderr)
    sys.exit(1)

# R3-023: Never accept or cache ignored/skipped tests as gate passes.
if len(ignored) > 0 or re.search(r"(?m)^\s*[1-9][0-9]*\s+ignored\b", clean_log):
    print(f"ERROR: quint test reported ignored test(s): {ignored} (refusing to pass or cache)", file=sys.stderr)
    sys.exit(1)

if len(passed) < 1:
    print("ERROR: quint test executed zero passing tests (refusing to pass or cache)", file=sys.stderr)
    sys.exit(1)

if len(set(passed)) != len(passed):
    print(f"ERROR: duplicate passing test names in quint test JSON: {passed}", file=sys.stderr)
    sys.exit(1)

if expected_names and (len(passed) != len(expected_names) or set(passed) != set(expected_names)):
    print(f"ERROR: expected exact tests {expected_names} to execute and pass, got passed={passed}", file=sys.stderr)
    sys.exit(1)
PY
}

# Use one isolated result/log per invocation, preserving the existing failure
# diagnostics and never producing a success receipt from a partial inventory.
run_test_step() {
  local match="$1"
  shift
  local step_log step_json step_rc
  step_idx=$((step_idx + 1))
  step_log="$STEP_DIR/test_${step_idx}.log"
  step_json="$STEP_DIR/test_${step_idx}.json"
  "$QUINT_BIN" test "${TEST_ARGS[@]}" "--match=${match}" "--out=${step_json}" "$SPEC_FILE" >"$step_log" 2>&1
  step_rc=$?
  cat "$step_log"
  verify_test_json "$step_json" "$step_log" "$step_rc" "$@"
}

run_quint_once() {
  OUT_LOG="$(mktemp "${TMPDIR:-/tmp}/quint-cached.XXXXXX")"
  STEP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/quint-steps.XXXXXX")"
  local t0 t1 rc step_idx=0
  t0="$(now_ms)"
  set +e
  (
    "$QUINT_BIN" typecheck "$SPEC_FILE" || exit $?
    if (( ${#INVARIANTS[@]} > 0 )); then
      for inv in "${INVARIANTS[@]}"; do
        step_idx=$((step_idx + 1))
        step_log="$STEP_DIR/run_${step_idx}.log"
        "$QUINT_BIN" run "${RUN_ARGS[@]}" "--invariant=${inv}" "$SPEC_FILE" >"$step_log" 2>&1
        step_rc=$?
        cat "$step_log"
        if [[ "$step_rc" -ne 0 ]]; then
          exit "$step_rc"
        fi
        verify_run_output "$step_log" "invariant=${inv}" || exit 1
      done
    elif [[ "$ALLOW_NO_INVARIANT" -eq 1 ]]; then
      step_idx=$((step_idx + 1))
      step_log="$STEP_DIR/run_${step_idx}.log"
      "$QUINT_BIN" run "${RUN_ARGS[@]}" "$SPEC_FILE" >"$step_log" 2>&1
      step_rc=$?
      cat "$step_log"
      if [[ "$step_rc" -ne 0 ]]; then
        exit "$step_rc"
      fi
      verify_run_output "$step_log" "allow-no-invariant" || exit 1
    fi
    if (( ${#TESTS[@]} > 0 )); then
      if [[ "$BATCH_NAMED_TESTS" -eq 1 ]]; then
        run_test_step "$NAMED_TEST_MATCHES" "${TESTS[@]}" || exit $?
      else
        declare -a named_regexes=()
        while IFS= read -r tst_re; do
          named_regexes+=("$tst_re")
        done <<< "$NAMED_TEST_MATCHES"
        if [[ "${#named_regexes[@]}" -ne "${#TESTS[@]}" ]]; then
          echo "ERROR: incomplete named-test dispatch" >&2
          exit 1
        fi
        for ((named_index=0; named_index<${#TESTS[@]}; named_index++)); do
          run_test_step "${named_regexes[$named_index]}" "${TESTS[$named_index]}" || exit $?
        done
      fi
    fi
    if [[ -n "$TEST_MATCH" ]]; then
      run_test_step "$TEST_MATCH" || exit $?
    fi
  ) >"$OUT_LOG" 2>&1
  rc=$?
  set -e
  t1="$(now_ms)"
  LAST_ELAPSED_MS=$((t1 - t0))
  return "$rc"
}

# Uncacheable (unparseable/ambiguous/unresolved import) or explicit --no-cache: run directly without cache.
if [[ "$CACHEABLE" -eq 0 || "$NO_CACHE" -eq 1 ]]; then
  if run_quint_once; then
    if [[ "$CACHEABLE" -eq 0 ]]; then
      printf 'QUINT RUN [uncached: %s] seed=%s (%dms)\n' "$BYPASS_REASON" "$EFFECTIVE_SEED" "$LAST_ELAPSED_MS"
    else
      printf 'QUINT RUN [%s] seed=%s (%dms) [no-cache]\n' "$SHA256" "$EFFECTIVE_SEED" "$LAST_ELAPSED_MS"
    fi
    exit 0
  else
    rc=$?
    if [[ "$CACHEABLE" -eq 0 ]]; then
      printf 'QUINT FAIL [uncached: %s] seed=%s (%dms)\n' "$BYPASS_REASON" "$EFFECTIVE_SEED" "$LAST_ELAPSED_MS" >&2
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
  printf 'QUINT CACHED [%s] seed=%s\n' "$SHA256" "$EFFECTIVE_SEED"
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
    printf 'QUINT CACHED [%s] seed=%s (waited %dms)\n' "$SHA256" "$EFFECTIVE_SEED" "$wait_ms"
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
  printf 'QUINT CACHED [%s] seed=%s (waited %dms)\n' "$SHA256" "$EFFECTIVE_SEED" "$wait_ms"
  exit 0
fi

if run_quint_once; then
  summary_line="$(grep -E '^\[ok\]|passing' "$OUT_LOG" | tail -n 1 || true)"
  TMP_ENTRY="$ENTRIES_DIR/.tmp.${SHA256}.$$.${RANDOM}"
  {
    printf 'schema=%s\n' "$CACHE_SCHEMA"
    printf 'quint_version=%s\n' "$QUINT_VERSION"
    printf 'sha256=%s\n' "$SHA256"
    printf 'effective_main=%s\n' "$EFFECTIVE_MAIN"
    printf 'effective_seed=%s\n' "$EFFECTIVE_SEED"
    printf 'seed_source=%s\n' "$SEED_SOURCE"
    printf 'max_samples=%s\n' "$MAX_SAMPLES"
    printf 'max_steps=%s\n' "$MAX_STEPS"
    printf 'elapsed_ms=%d\n' "$LAST_ELAPSED_MS"
    printf 'spec=%s\n' "$(basename "$SPEC_FILE")"
    printf 'summary=%s\n' "$summary_line"
  } > "$TMP_ENTRY"
  mv -f "$TMP_ENTRY" "$CACHE_ENTRY"
  TMP_ENTRY=""
  printf 'QUINT RUN [%s] seed=%s (%dms)\n' "$SHA256" "$EFFECTIVE_SEED" "$LAST_ELAPSED_MS"
  exit 0
else
  rc=$?
  # Never cache failing runs.
  cat "$OUT_LOG" >&2
  exit "$rc"
fi
