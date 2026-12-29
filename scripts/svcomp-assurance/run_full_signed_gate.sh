#!/usr/bin/env bash
set -euo pipefail
# Create fresh paths for each run. run.py intentionally returns 1 for the one
# conservative unsupported cast; final strict gate decides after target profile.
base="${1:-run-signed-$(date +%Y%m%d-%H%M%S)}"
set +e
python3 run.py --out "${base}-overflow"
rc=$?
set -e
if [[ "$rc" != 1 ]]; then echo "Expected conservative 14/15 stage to finish with rc=1; got $rc" >&2; exit 1; fi
python3 run_narrowing_profile.py --out "${base}-narrowing"
python3 check_full_signed_category.py "${base}-overflow" "${base}-narrowing"
