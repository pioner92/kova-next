#!/usr/bin/env bash
# Regression test for K6 (P1):
#   1. Disabling implicit float FMA (fmla/fmls) in kova_proved preserves exact IEEE-754
#      double-rounding for f32x4 and f64x2 cancellation (0.0, NOT 4.0 / -4.0 / 2.0), matching
#      stock `kova --release` bit-for-bit, while preserving integer NEON mla/mls.
#   2. Certificate version bump: kova_proved rejects kprove-cert-v1, kprove-cert-v2, and
#      kprove-cert-v3 (keeping runtime checks enabled) and accepts kprove-cert-v4.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KOVA_PROVED="$ROOT/src_work/kova-out/release/kova_proved"

if [[ ! -x "$KOVA_PROVED" ]]; then
  echo "ERROR: kova_proved not found at $KOVA_PROVED (run build_fork.sh first)" >&2
  exit 1
fi

TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT

# --- Part 1: Float SIMD cancellation parity (stock kova vs kova_proved) ---
PROJ="$TMPD/k6_float"
mkdir -p "$PROJ/src"

cat > "$PROJ/kova.toml" <<'EOF'
name = "k6_float"
version = "0.1.0"
EOF

cat > "$PROJ/src/main.kova" <<'EOF'
import std
import std::stdout

fn f32x4_add_cancel(a: []f32, b: []f32, c: []f32) f32 {
    var acc = f32x4.load(c[0..<4])
    acc = acc + f32x4.load(a[0..<4]) * f32x4.load(b[0..<4])
    return acc.sum()
}

fn f32x4_sub_cancel(a: []f32, b: []f32, c: []f32) f32 {
    var acc = f32x4.load(c[0..<4])
    acc = acc - f32x4.load(a[0..<4]) * f32x4.load(b[0..<4])
    return acc.sum()
}

fn f64x2_add_cancel(a: []f64, b: []f64, c: []f64) f64 {
    var acc = f64x2.load(c[0..<2])
    acc = acc + f64x2.load(a[0..<2]) * f64x2.load(b[0..<2])
    return acc.sum()
}

fn u32x4_dot(a: []u32, b: []u32) u32 {
    var acc = u32x4.filled(0)
    let n: usize = a.len() - (a.len() % 4)
    var i: usize = 0
    for i < n {
        acc +%= u32x4.load(a[i..<(i + 4)]) *% u32x4.load(b[i..<(i + 4)])
        i += 4
    }
    return u32.wrap(acc.sum())
}

fn main(args: []String, io: std::Io) !std::IoError {
    var a32 = List<f32>.new()
    var b32 = List<f32>.new()
    var c32_neg = List<f32>.new()
    var c32_pos = List<f32>.new()
    let base32: f32
    let prod32: f32
    if args.len() > 99 {
        base32 = 1.0
        prod32 = 1.0
    } else {
        base32 = 4097.0
        prod32 = 16785408.0
    }
    for _ in 0..<4 {
        a32->push(base32)
        b32->push(base32)
        c32_neg->push(-prod32)
        c32_pos->push(prod32)
    }

    var a64 = List<f64>.new()
    var b64 = List<f64>.new()
    var c64_neg = List<f64>.new()
    let base64: f64
    let prod64: f64
    if args.len() > 99 {
        base64 = 1.0
        prod64 = 1.0
    } else {
        base64 = 134217729.0
        prod64 = 18014398777917440.0
    }
    for _ in 0..<2 {
        a64->push(base64)
        b64->push(base64)
        c64_neg->push(-prod64)
    }

    var ua = List<u32>.new()
    var ub = List<u32>.new()
    for i in 0..<16 {
        ua->push(u32.wrap(i + 1))
        ub->push(u32.wrap(i * 3 + 2))
    }

    let r_add32: f32 = f32x4_add_cancel(a32, b32, c32_neg)
    let r_sub32: f32 = f32x4_sub_cancel(a32, b32, c32_pos)
    let r_add64: f64 = f64x2_add_cancel(a64, b64, c64_neg)
    let r_dot: u32 = u32x4_dot(ua, ub)
    let b_add32: u32 = f32.to_bits(r_add32)
    let b_sub32: u32 = f32.to_bits(r_sub32)
    let b_add64: u64 = f64.to_bits(r_add64)

    try stdout::print(
        "add32=${r_add32} bits=${b_add32} sub32=${r_sub32} bits=${b_sub32} add64=${r_add64} bits=${b_add64} dot=${r_dot}\n",
        io,
    )
}
EOF

CACHE_STOCK="$TMPD/cache_stock"
CACHE_PROVED="$TMPD/cache_proved"
mkdir -p "$CACHE_STOCK" "$CACHE_PROVED"

echo "=== 1. Building K6 float cancellation probe with stock kova --release ==="
(cd "$PROJ" && XDG_CACHE_HOME="$CACHE_STOCK" kova build --release --out-dir="$TMPD/out_stock" >/dev/null)
echo "=== 2. Building K6 float cancellation probe with kova_proved --release ==="
(cd "$PROJ" && XDG_CACHE_HOME="$CACHE_PROVED" "$KOVA_PROVED" build --release --out-dir="$TMPD/out_proved" >/dev/null)

STOCK_OUT="$("$TMPD/out_stock/k6_float")"
PROVED_OUT="$("$TMPD/out_proved/k6_float")"
echo "stock  : $STOCK_OUT"
echo "proved : $PROVED_OUT"

if [[ "$STOCK_OUT" != "$PROVED_OUT" ]]; then
  echo "FAIL [K6]: kova_proved output differs from stock kova!" >&2
  exit 1
fi

EXPECTED="add32=0.0 bits=0 sub32=0.0 bits=0 add64=0.0 bits=0 dot=4352"
if [[ "$PROVED_OUT" != "$EXPECTED" ]]; then
  echo "FAIL [K6]: expected '$EXPECTED', got '$PROVED_OUT'" >&2
  exit 1
fi

# Verify machine code: zero NEON fmla/fmls (.4s/.2d/.2s) in kova_proved binary, while integer mla.4s remains emitted.
DISASM="$TMPD/proved.disasm"
otool -tV "$TMPD/out_proved/k6_float" > "$DISASM"
if grep -E '\b(fmla|fmls)\.(2s|4s|2d)\b' "$DISASM" >/dev/null; then
  echo "FAIL [K6]: unexpected NEON fmla/fmls instruction found in kova_proved disassembly!" >&2
  grep -nE '\b(fmla|fmls)\.(2s|4s|2d)\b' "$DISASM" >&2
  exit 1
fi
if ! grep -E '\bmla\.4s\b' "$DISASM" >/dev/null; then
  echo "FAIL [K6]: expected integer NEON mla.4s to remain active in u32x4_dot!" >&2
  exit 1
fi
echo "PASS [K6-float]: bit-exact IEEE-754 parity (0.0, 0 bits), zero fmla/fmls, integer mla.4s active"

# --- Part 2: Cert version gate (reject v1, v2 & v3, accept v4) ---
CERT_PROJ="$TMPD/k6_cert"
mkdir -p "$CERT_PROJ/src"

cat > "$CERT_PROJ/kova.toml" <<'EOF'
name = "k6_cert"
version = "0.1.0"
EOF

cat > "$CERT_PROJ/src/main.kova" <<'EOF'
import std
import std::stdout

fn checked_inc(x: i64) i64 {
    return x + 1
}

fn main(args: []String, io: std::Io) !std::IoError {
    let x: i64
    if args.len() > 1 && args[1] == "overflow" {
        x = i64.MAX
    } else {
        x = 41
    }
    let y: i64 = checked_inc(x)
    try stdout::print("y=${y}\n", io)
}
EOF

MAIN_REAL="$(python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$CERT_PROJ/src/main.kova")"
TOML_REAL="$(python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$CERT_PROJ/kova.toml")"
MAIN_SHA="$(shasum -a 256 "$MAIN_REAL" | awk '{print $1}')"
TOML_SHA="$(shasum -a 256 "$TOML_REAL" | awk '{print $1}')"

write_cert() {
  local header="$1"
  local out_path="$2"
  cat > "$out_path" <<EOF
${header}
@meta	kova_version	0.3.1
@meta	prover_semantics	direct-vir-v10
@meta	target	macos-arm64
@meta	dep_count	2
@dep	${TOML_REAL}	${TOML_SHA}
@dep	${MAIN_REAL}	${MAIN_SHA}
${MAIN_REAL}	checked_inc	${MAIN_SHA}
EOF
}

write_cert "kprove-cert-v1" "$TMPD/v1.kproof"
write_cert "kprove-cert-v2" "$TMPD/v2.kproof"
write_cert "kprove-cert-v3" "$TMPD/v3.kproof"
write_cert "kprove-cert-v4" "$TMPD/v4.kproof"

for ver in v1 v2 v3; do
  echo "=== 3. Verifying kprove-cert-${ver} is REJECTED (checks kept) ==="
  LOG="$TMPD/${ver}.log"
  OUT_DIR="$TMPD/out_${ver}"
  CACHE_V="$TMPD/cache_${ver}"
  mkdir -p "$CACHE_V"
  (cd "$CERT_PROJ" && XDG_CACHE_HOME="$CACHE_V" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$TMPD/${ver}.kproof" \
    "$KOVA_PROVED" build --release --out-dir="$OUT_DIR" >/dev/null 2>"$LOG")
  if ! grep -q "invalid cert header \`kprove-cert-${ver}\`" "$LOG"; then
    echo "FAIL [cert-${ver}]: expected invalid cert header log, got:" >&2
    cat "$LOG" >&2
    exit 1
  fi
  if grep -q "verified cert" "$LOG"; then
    echo "FAIL [cert-${ver}]: stale cert was unexpectedly verified:" >&2
    cat "$LOG" >&2
    exit 1
  fi
  set +e
  "$OUT_DIR/k6_cert" overflow >/dev/null 2>&1
  rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    echo "FAIL [cert-${ver}]: overflow did not panic — checks were elided despite stale cert!" >&2
    exit 1
  fi
  echo "PASS [cert-${ver}]: rejected header and runtime overflow check remained enabled (rc=$rc)"
done

echo "=== 4. Verifying kprove-cert-v4 is ACCEPTED ==="
LOG_V4="$TMPD/v4.log"
OUT_V4="$TMPD/out_v4"
CACHE_V4="$TMPD/cache_v4"
mkdir -p "$CACHE_V4"
(cd "$CERT_PROJ" && XDG_CACHE_HOME="$CACHE_V4" KOVA_PROVED_LOG=1 KOVA_PROVED_CERT="$TMPD/v4.kproof" \
  "$KOVA_PROVED" build --release --out-dir="$OUT_V4" >/dev/null 2>"$LOG_V4")
if ! grep -q "verified cert for ${MAIN_REAL}:checked_inc" "$LOG_V4"; then
  echo "FAIL [cert-v4]: expected verified cert log for checked_inc, got:" >&2
  cat "$LOG_V4" >&2
  exit 1
fi
V4_OUT="$("$OUT_V4/k6_cert" overflow)"
echo "PASS [cert-v4]: accepted cert and elided check on certified fn (output: $V4_OUT)"

echo "=== ALL K6 & CERT-V4 REGRESSION TESTS PASSED ==="
