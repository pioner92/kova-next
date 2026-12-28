#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KPROVE="${KPROVE:-$ROOT/kprove/kova-out/release/kprove}"
CORPUS="${CORPUS:-$ROOT/corpus/stage2}"
EXTRA_ARGS=("$@")

if [[ ! -x "$KPROVE" ]]; then
  echo "ERROR: kprove binary not found or not executable at $KPROVE" >&2
  exit 1
fi

good_files=("$CORPUS"/good/*.kova)
bad_files=("$CORPUS"/bad/*.kova)
unsup_files=("$CORPUS"/unsupported/*.kova)
err_files=("$CORPUS"/error/*.kova)

if [[ ${#good_files[@]} -eq 0 || ${#bad_files[@]} -eq 0 || ${#unsup_files[@]} -eq 0 || ${#err_files[@]} -eq 0 ]]; then
  echo "ERROR: missing expected fixture bucket in $CORPUS" >&2
  exit 1
fi

good_pass=0
good_fail=0
bad_caught=0
bad_proved=0
bad_other=0
unsup_ok=0
unsup_fail=0
err_ok=0
err_fail=0

echo "=== stage2/good (must exit 0 = PROVED) ==="
for f in "${good_files[@]}"; do
  if out=$("$KPROVE" "${EXTRA_ARGS[@]}" "$f" 2>&1); then
    good_pass=$((good_pass + 1))
    echo "PASS [good] $(basename "$f")"
    echo "$out" | sed 's/^/  /'
  else
    rc=$?
    good_fail=$((good_fail + 1))
    echo "FAIL [good] $(basename "$f") (rc=$rc):"
    echo "$out" | sed 's/^/  /'
  fi
done

echo ""
echo "=== stage2/bad (MUST exit 1 = REFUTED; NEVER exit 0!) ==="
for f in "${bad_files[@]}"; do
  set +e
  out=$("$KPROVE" "${EXTRA_ARGS[@]}" "$f" 2>&1)
  rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    bad_proved=$((bad_proved + 1))
    echo "CRITICAL SOUNDNESS BUG [bad got PROVED!] $(basename "$f"):"
    echo "$out" | sed 's/^/  /'
  elif [[ "$rc" -eq 1 ]]; then
    bad_caught=$((bad_caught + 1))
    echo "OK [bad refuted] $(basename "$f"): $(echo "$out" | grep -m1 '^REFUTED' || true)"
  else
    bad_other=$((bad_other + 1))
    echo "UNEXPECTED RC=$rc [bad] $(basename "$f"):"
    echo "$out" | sed 's/^/  /'
  fi
done

echo ""
echo "=== stage2/unsupported (must exit 3 = UNSUPPORTED) ==="
for f in "${unsup_files[@]}"; do
  set +e
  out=$("$KPROVE" "${EXTRA_ARGS[@]}" "$f" 2>&1)
  rc=$?
  set -e
  if [[ "$rc" -eq 3 ]]; then
    unsup_ok=$((unsup_ok + 1))
  else
    unsup_fail=$((unsup_fail + 1))
    echo "FAIL [unsupported rc=$rc] $(basename "$f"):"
    echo "$out" | sed 's/^/  /'
  fi
done

echo ""
echo "=== stage2/error (must exit 4 = ERROR) ==="
for f in "${err_files[@]}"; do
  set +e
  out=$("$KPROVE" "${EXTRA_ARGS[@]}" "$f" 2>&1)
  rc=$?
  set -e
  if [[ "$rc" -eq 4 ]]; then
    err_ok=$((err_ok + 1))
  else
    err_fail=$((err_fail + 1))
    echo "FAIL [error rc=$rc] $(basename "$f"):"
    echo "$out" | sed 's/^/  /'
  fi
done

echo ""
echo "=== STAGE 2 SUMMARY ==="
echo "good        : $good_pass passed, $good_fail failed"
echo "bad         : $bad_caught refuted (rc=1), $bad_proved FALSELY PROVED (rc=0), $bad_other other"
echo "unsupported : $unsup_ok ok (rc=3), $unsup_fail wrong"
echo "error       : $err_ok ok (rc=4), $err_fail wrong"

if [[ "$bad_proved" -gt 0 || "$good_fail" -gt 0 || "$bad_other" -gt 0 || "$unsup_fail" -gt 0 || "$err_fail" -gt 0 ]]; then
  exit 1
fi
