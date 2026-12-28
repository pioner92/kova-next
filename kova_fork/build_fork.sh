#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LANG_ROOT="$(cd "$ROOT/.." && pwd)"

EXPECTED_KOVA_VERSION="0.3.1"
EXPECTED_KOVA_COMMIT_SHORT="cf2205dfa6ee"
EXPECTED_KOVA_COMMIT_FULL="cf2205dfa6ee722a60715d16f8f12e27d02f36a3"
EXPECTED_KOVA_VERSION_LINE="kova ${EXPECTED_KOVA_VERSION} (commit ${EXPECTED_KOVA_COMMIT_SHORT})"
EXPECTED_KSRC_TOML_SHA256="e02c3a191c417e7a4a3ee6fb3791cda7e53bcf4713aab116a6e07e10002c65b7"
EXPECTED_KSRC_START_SHA256="ddc0e2d9b64a535d0f5ddc5fa412b048fd0d1dfdc9a7a78562ef90314bc92bba"
EXPECTED_KSRC_CH_SHA256="bd02d9692e2132e40d8deb0d7d2714d247f51eb8c1cda990a4c27c4d5751edbc"

KSRC="${KOVA_COMPILER_SRC:-$HOME/.cache/kova/deps/b3-e3a685acdd20098f6b1d9b42b36f01ee5459533d9dd231fbdf458d7fb791edc6-d19c0ec68b3cd2ff}"
CREAD="$LANG_ROOT/vendor/cread/macos-arm64"
WORK="${KOVA_WORK_DIR:-$ROOT/src_work}"

sha256_file() {
  shasum -a 256 "$1" | awk '{print $1}'
}

# R4-025: Never use backticks inside double-quoted strings; emit literal diagnostics via printf.
if [[ ! -d "$KSRC/src" ]]; then
  printf '%s\n' \
    "ERROR: pinned kova_compiler@${EXPECTED_KOVA_VERSION} source not found at ${KSRC}" \
    'Run `kova check` inside '"${LANG_ROOT}/kprove"' first to populate the BLAKE3 dep cache.' >&2
  exit 1
fi

# R4-026: Strictly validate pinned compiler source identity BEFORE touching workspace/patching/building.
for req_file in "$KSRC/kova.toml" "$KSRC/src/start.kova" "$KSRC/c.h"; do
  if [[ ! -f "$req_file" ]]; then
    printf '%s\n' "ERROR: pinned kova_compiler source missing required file: ${req_file}" >&2
    exit 1
  fi
done

if ! grep -Eq '^name[[:space:]]*=[[:space:]]*"kova_compiler"[[:space:]]*$' "$KSRC/kova.toml"; then
  printf '%s\n' "ERROR: ${KSRC}/kova.toml does not declare name = \"kova_compiler\"" >&2
  exit 1
fi
if ! grep -Eq "^version[[:space:]]*=[[:space:]]*\"${EXPECTED_KOVA_VERSION}\"[[:space:]]*$" "$KSRC/kova.toml"; then
  printf '%s\n' "ERROR: ${KSRC}/kova.toml version mismatch (expected version = \"${EXPECTED_KOVA_VERSION}\")" >&2
  exit 1
fi
if ! grep -Fq "const COMPILER_VERSION: String = \"${EXPECTED_KOVA_VERSION}\"" "$KSRC/src/start.kova"; then
  printf '%s\n' "ERROR: ${KSRC}/src/start.kova COMPILER_VERSION mismatch (expected \"${EXPECTED_KOVA_VERSION}\")" >&2
  exit 1
fi

ACTUAL_TOML_SHA="$(sha256_file "$KSRC/kova.toml")"
ACTUAL_START_SHA="$(sha256_file "$KSRC/src/start.kova")"
ACTUAL_CH_SHA="$(sha256_file "$KSRC/c.h")"
if [[ "$ACTUAL_TOML_SHA" != "$EXPECTED_KSRC_TOML_SHA256" ]]; then
  printf '%s\n' "ERROR: pinned source kova.toml SHA-256 mismatch (got ${ACTUAL_TOML_SHA}, expected ${EXPECTED_KSRC_TOML_SHA256})" >&2
  exit 1
fi
if [[ "$ACTUAL_START_SHA" != "$EXPECTED_KSRC_START_SHA256" ]]; then
  printf '%s\n' "ERROR: pinned source src/start.kova SHA-256 mismatch (got ${ACTUAL_START_SHA}, expected ${EXPECTED_KSRC_START_SHA256})" >&2
  exit 1
fi
if [[ "$ACTUAL_CH_SHA" != "$EXPECTED_KSRC_CH_SHA256" ]]; then
  printf '%s\n' "ERROR: pinned source c.h SHA-256 mismatch (got ${ACTUAL_CH_SHA}, expected ${EXPECTED_KSRC_CH_SHA256})" >&2
  exit 1
fi

# R4-026: Strictly validate installed kova binary and paired adjacent kova-runtime version/commit.
KOVA_CAND="${KOVA_BIN:-$(command -v kova || true)}"
if [[ -z "$KOVA_CAND" || ! -x "$KOVA_CAND" ]]; then
  printf '%s\n' "ERROR: installed kova compiler binary not found or not executable (set KOVA_BIN or PATH)" >&2
  exit 1
fi
KOVA_BIN_REAL="$(readlink -f "$KOVA_CAND")"
if [[ ! -x "$KOVA_BIN_REAL" ]]; then
  printf '%s\n' "ERROR: resolved kova compiler binary is not executable: ${KOVA_BIN_REAL}" >&2
  exit 1
fi

ACTUAL_KOVA_VERSION_LINE="$("$KOVA_BIN_REAL" --version 2>&1 | head -n 1 | tr -d '\r')"
if [[ "$ACTUAL_KOVA_VERSION_LINE" != "$EXPECTED_KOVA_VERSION_LINE" ]]; then
  printf '%s\n' \
    "ERROR: installed kova version/commit mismatch at ${KOVA_BIN_REAL}" \
    "  expected: ${EXPECTED_KOVA_VERSION_LINE}" \
    "  actual:   ${ACTUAL_KOVA_VERSION_LINE}" >&2
  exit 1
fi

KOVA_BIN_DIR="$(dirname "$KOVA_BIN_REAL")"
KOVA_RUNTIME="${KOVA_BIN_DIR}/kova-runtime"
if [[ ! -d "$KOVA_RUNTIME" ]]; then
  printf '%s\n' "ERROR: paired kova-runtime directory missing beside ${KOVA_BIN_REAL} (expected ${KOVA_RUNTIME})" >&2
  exit 1
fi
if [[ ! -f "$KOVA_RUNTIME/commit" || ! -f "$KOVA_RUNTIME/std.inputs" ]]; then
  printf '%s\n' "ERROR: paired kova-runtime at ${KOVA_RUNTIME} is incomplete or stale (missing commit or std.inputs)" >&2
  exit 1
fi
ACTUAL_RUNTIME_COMMIT="$(tr -d '[:space:]' < "$KOVA_RUNTIME/commit")"
if [[ "$ACTUAL_RUNTIME_COMMIT" != "$EXPECTED_KOVA_COMMIT_FULL" ]]; then
  printf '%s\n' \
    "ERROR: paired kova-runtime commit mismatch at ${KOVA_RUNTIME}/commit" \
    "  expected: ${EXPECTED_KOVA_COMMIT_FULL}" \
    "  actual:   ${ACTUAL_RUNTIME_COMMIT}" >&2
  exit 1
fi
if [[ "$ACTUAL_RUNTIME_COMMIT" != "${EXPECTED_KOVA_COMMIT_SHORT}"* ]]; then
  printf '%s\n' "ERROR: paired kova-runtime commit (${ACTUAL_RUNTIME_COMMIT}) does not match compiler commit prefix (${EXPECTED_KOVA_COMMIT_SHORT})" >&2
  exit 1
fi

printf '%s\n' "=== 0. Verified pinned Kova ${EXPECTED_KOVA_VERSION} (${EXPECTED_KOVA_COMMIT_SHORT}) source, compiler, and runtime ==="
printf '%s\n' "=== 1. Preparing fresh Stage 4 Kova fork workspace (${WORK}) ==="
rm -rf "$WORK"
mkdir -p "$WORK/cmd/kova_proved"
cp -R "$KSRC"/* "$WORK/"
cp "$ROOT/cmd/kova_proved/main.kova" "$WORK/cmd/kova_proved/main.kova"

printf '%s\n' "=== 2. Applying patches/stage4_proved_m3max.patch ==="
(cd "$WORK" && patch -p1 < "$ROOT/patches/stage4_proved_m3max.patch")

printf '%s\n' "=== 3. Building kova_proved (--release) ==="
(cd "$WORK" && LIBRARY_PATH="$CREAD" CPATH="$CREAD" "$KOVA_BIN_REAL" build --release cmd/kova_proved)
ln -sfn "$KOVA_RUNTIME" "$WORK/kova-out/release/kova-runtime"

printf '%s\n' "=== 4. Verifying binary ==="
BUILT_VERSION_LINE="$("$WORK/kova-out/release/kova_proved" --version 2>&1 | head -n 1 | tr -d '\r')"
printf '%s\n' "$BUILT_VERSION_LINE"
if [[ "$BUILT_VERSION_LINE" != "$EXPECTED_KOVA_VERSION_LINE" ]]; then
  printf '%s\n' \
    "ERROR: built kova_proved version/commit mismatch" \
    "  expected: ${EXPECTED_KOVA_VERSION_LINE}" \
    "  actual:   ${BUILT_VERSION_LINE}" >&2
  exit 1
fi
printf '%s\n' "Built: ${WORK}/kova-out/release/kova_proved"
