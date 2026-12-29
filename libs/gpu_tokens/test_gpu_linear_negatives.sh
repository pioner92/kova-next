#!/usr/bin/env bash
set -euo pipefail

PKG_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$PKG_DIR/../.." && pwd)"

if [ -n "${KPROVE:-}" ]; then
    if [ ! -f "$KPROVE" ] || [ ! -x "$KPROVE" ]; then
        echo "FAIL: explicit KPROVE override does not exist or is not executable: $KPROVE" >&2
        exit 1
    fi
else
    KPROVE="$ROOT/kprove/kova-out/release/kprove"
    if [ ! -f "$KPROVE" ] || [ ! -x "$KPROVE" ]; then
        echo "FAIL: default kprove binary not found or not executable at $KPROVE" >&2
        exit 1
    fi
fi

KPROVE_RESOLVED="$(cd "$(dirname "$KPROVE")" && pwd)/$(basename "$KPROVE")"
KPROVE_SHA256="$(shasum -a 256 "$KPROVE_RESOLVED" | awk '{print $1}')"
echo "INFO: kprove=$KPROVE_RESOLVED sha256=$KPROVE_SHA256"

# Self-check (R4-09): an invalid explicit KPROVE override MUST fail fast non-zero (never fall back).
if [ "${_GPU_NEG_SELFCHECK:-0}" != "1" ]; then
    sc_out=""
    sc_rc=0
    sc_out="$(_GPU_NEG_SELFCHECK=1 KPROVE="/nonexistent/kprove" bash "$0" 2>&1)" || sc_rc=$?
    if [ "$sc_rc" -eq 0 ]; then
        echo "FAIL [00_invalid_kprove_override]: invalid KPROVE=/nonexistent/kprove exited 0!" >&2
        exit 1
    fi
    if ! printf '%s\n' "$sc_out" | grep -Fq "explicit KPROVE override"; then
        echo "FAIL [00_invalid_kprove_override]: unexpected error message: $sc_out" >&2
        exit 1
    fi
    echo "PASS [00_invalid_kprove_override]: invalid explicit KPROVE fails fast (rc=$sc_rc)"
fi

TMP_ROOT="$(mktemp -d)"
trap 'rm -rf "$TMP_ROOT"' EXIT

run_negative_case() {
    local case_name="$1"
    local expected_substr="$2"
    local snippet_code="$3"

    local case_dir="$TMP_ROOT/$case_name"
    mkdir -p "$case_dir/src" "$case_dir/c"
    cp "$PKG_DIR/kova.toml" "$case_dir/kova.toml"
    cp "$PKG_DIR/c.h" "$case_dir/c.h"
    cp "$PKG_DIR/c/gpu_domain_id.c" "$case_dir/c/gpu_domain_id.c"
    cp "$PKG_DIR/src/domain_id.kova" "$case_dir/src/domain_id.kova"
    cp "$PKG_DIR/src/frame_ring.kova" "$case_dir/src/frame_ring.kova"
    cp "$PKG_DIR/src/gpu_tokens.kova" "$case_dir/src/gpu_tokens.kova"
    printf '%s\n' "$snippet_code" > "$case_dir/src/neg_case.kova"

    if ! (cd "$case_dir" && kova check >/dev/null 2>&1); then
        echo "FAIL [$case_name]: negative snippet failed kova check (must be valid Kova):" >&2
        (cd "$case_dir" && kova check) || true
        exit 1
    fi

    local out=""
    local rc=0
    out="$("$KPROVE" --package --solver=z3 --no-cache --summary "$case_dir" 2>&1)" || rc=$?

    if [ "$rc" -eq 0 ]; then
        echo "FAIL [$case_name]: expected kprove to REJECT, but it exited 0!" >&2
        echo "$out" >&2
        exit 1
    fi
    if ! printf '%s\n' "$out" | grep -q 'REFUTED.*\[must-consume\]'; then
        echo "FAIL [$case_name]: expected REFUTED [must-consume], got:" >&2
        echo "$out" >&2
        exit 1
    fi
    if ! printf '%s\n' "$out" | grep -Fq "$expected_substr"; then
        echo "FAIL [$case_name]: missing expected diagnostic substring: $expected_substr" >&2
        echo "$out" >&2
        exit 1
    fi
    if printf '%s\n' "$out" | grep -q 'error=[1-9]'; then
        echo "FAIL [$case_name]: unexpected kprove error count:" >&2
        echo "$out" >&2
        exit 1
    fi

    echo "PASS [$case_name]: kprove rejected with [must-consume] ($expected_substr)"
}

run_type_negative_case() {
    local case_name="$1"
    local expected_substr="$2"
    local snippet_code="$3"

    local case_dir="$TMP_ROOT/$case_name"
    mkdir -p "$case_dir/src" "$case_dir/c"
    cp "$PKG_DIR/kova.toml" "$case_dir/kova.toml"
    cp "$PKG_DIR/c.h" "$case_dir/c.h"
    cp "$PKG_DIR/c/gpu_domain_id.c" "$case_dir/c/gpu_domain_id.c"
    cp "$PKG_DIR/src/domain_id.kova" "$case_dir/src/domain_id.kova"
    cp "$PKG_DIR/src/frame_ring.kova" "$case_dir/src/frame_ring.kova"
    cp "$PKG_DIR/src/gpu_tokens.kova" "$case_dir/src/gpu_tokens.kova"
    printf '%s\n' "$snippet_code" > "$case_dir/src/neg_type_case.kova"

    local out=""
    local rc=0
    out="$(cd "$case_dir" && kova check --release 2>&1)" || rc=$?

    if [ "$rc" -eq 0 ]; then
        echo "FAIL [$case_name]: expected kova check --release to REJECT ill-typed transition, but it exited 0!" >&2
        echo "$out" >&2
        exit 1
    fi
    if ! printf '%s\n' "$out" | grep -Fq "$expected_substr"; then
        echo "FAIL [$case_name]: missing expected type error substring: $expected_substr" >&2
        echo "$out" >&2
        exit 1
    fi
    echo "PASS [$case_name]: kova type checker rejected invalid typestate call ($expected_substr)"
}

# 1. Leaking RenderPassToken (forgetting end_render_pass before return)
run_negative_case \
    "01_leak_render_pass" \
    "drops unconsumed \`//@ must_consume\` resource \`pass\` of type \`RenderPassToken\`" \
'pub fn (ring: mut FrameRingState)->neg_leak_render_pass() u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass = pass.draw(3)
    return pass.cmd_id
}'

# 2. Leaking CommandBufferToken on early `if err { return ... }` branch (forgetting abort_frame)
run_negative_case \
    "02_leak_cmd_early_return" \
    "drops unconsumed \`//@ must_consume\` resource \`cmd2\` of type \`CommandBufferToken\`" \
'pub fn (ring: mut FrameRingState)->neg_leak_cmd_early_return(err: bool) FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass = pass.draw(3)
    let cmd2: CommandBufferToken = pass.end_render_pass()
    if err {
        return GpuError.EncodingFailed
    }
    return cmd2.commit_command_buffer()
}'

# 3. Double-consuming CommandBufferToken (`commit_command_buffer` called twice)
run_negative_case \
    "03_double_consume_cmd" \
    "\`cmd: CommandBufferToken\` cannot be consumed twice" \
'pub fn (ring: mut FrameRingState)->neg_double_consume_cmd() u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    let r1: FrameCompletionReceipt = cmd.commit_command_buffer()
    let r2: FrameCompletionReceipt = cmd.commit_command_buffer()
    if r1.frame_seq == r2.frame_seq {
        return r1.frame_seq
    }
    return r2.frame_seq
}'

# 4. Discarding the return value of `begin_render_pass`
run_negative_case \
    "04_discard_begin_render_pass" \
    "discarded return value of \`//@ must_consume\` type \`RenderPassToken\`" \
'pub fn (ring: mut FrameRingState)->neg_discard_begin_render_pass() u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    cmd.begin_render_pass()
    return 0
}'

# 5. Leaking CommandBufferToken across a `try` error exit
run_negative_case \
    "05_leak_cmd_on_try_exit" \
    "\`try\` error exit drops unconsumed \`//@ must_consume\` resource \`cmd\` of type \`CommandBufferToken\`" \
'pub fn (ring: mut FrameRingState)->neg_leak_cmd_on_try_exit(req_bytes: usize) FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    let buf: GpuBufferHandle = try GpuBufferHandle.new(cmd.id, req_bytes)
    if buf.is_active() {
        return cmd.commit_command_buffer()
    }
    return cmd.commit_command_buffer()
}'

# 6. R1-26: Committing CommandBufferToken while RenderPassToken is still active
run_negative_case \
    "06_commit_while_pass_active" \
    "\`cmd: CommandBufferToken\` cannot be consumed twice" \
'pub fn (ring: mut FrameRingState)->neg_commit_while_pass_active() FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass = pass.draw(3)
    let rec: FrameCompletionReceipt = cmd.commit_command_buffer()
    let cmd2: CommandBufferToken = pass.end_render_pass()
    let rem: ?CommandBufferToken = cmd2.abort_frame(mut ring)
    if rem != null {
        rem.commit_command_buffer()
    }
    return rec
}'

# 7. R1-26: Drawing on RenderPassToken after end_render_pass + commit_command_buffer
run_negative_case \
    "07_draw_after_commit" \
    "\`pass: RenderPassToken\` cannot be consumed twice" \
'pub fn (ring: mut FrameRingState)->neg_draw_after_commit() FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass = pass.draw(3)
    let cmd2: CommandBufferToken = pass.end_render_pass()
    let rec: FrameCompletionReceipt = cmd2.commit_command_buffer()
    let pass_bad: RenderPassToken = pass.draw(6)
    let cmd3: CommandBufferToken = pass_bad.end_render_pass()
    let rem: ?CommandBufferToken = cmd3.abort_frame(mut ring)
    if rem != null {
        rem.commit_command_buffer()
    }
    return rec
}'

# 8. R1-26: Opening a new render pass on a CommandBufferToken after commit_command_buffer
run_negative_case \
    "08_begin_pass_after_commit" \
    "\`cmd2: CommandBufferToken\` cannot be consumed twice" \
'pub fn (ring: mut FrameRingState)->neg_begin_pass_after_commit() FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass = pass.draw(3)
    let cmd2: CommandBufferToken = pass.end_render_pass()
    let rec: FrameCompletionReceipt = cmd2.commit_command_buffer()
    let pass2: RenderPassToken = cmd2.begin_render_pass()
    let cmd3: CommandBufferToken = pass2.end_render_pass()
    let rem: ?CommandBufferToken = cmd3.abort_frame(mut ring)
    if rem != null {
        rem.commit_command_buffer()
    }
    return rec
}'

# 9. R1-26: Aborting CommandBufferToken while RenderPassToken is still active
run_negative_case \
    "09_abort_while_pass_active" \
    "\`cmd: CommandBufferToken\` cannot be consumed twice" \
'pub fn (ring: mut FrameRingState)->neg_abort_while_pass_active() !GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass = pass.draw(3)
    let rem1: ?CommandBufferToken = cmd.abort_frame(mut ring)
    if rem1 != null {
        rem1.commit_command_buffer()
    }
    let cmd2: CommandBufferToken = pass.end_render_pass()
    let rem2: ?CommandBufferToken = cmd2.abort_frame(mut ring)
    if rem2 != null {
        rem2.commit_command_buffer()
    }
}'

# 10. R1-26 Type-system check: cannot call `draw` directly on CommandBufferToken
run_type_negative_case \
    "10_type_draw_on_cmd" \
    "\`CommandBufferToken\` has no function \`draw\`" \
'pub fn (ring: mut FrameRingState)->neg_type_draw_on_cmd() FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    let _bad = cmd.draw(3)
    return cmd.commit_command_buffer()
}'

# 11. R1-26 Type-system check: cannot call `commit_command_buffer` directly on RenderPassToken
run_type_negative_case \
    "11_type_commit_on_pass" \
    "\`RenderPassToken\` has no function \`commit_command_buffer\`" \
'pub fn (ring: mut FrameRingState)->neg_type_commit_on_pass() FrameCompletionReceipt!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    let pass: RenderPassToken = cmd.begin_render_pass()
    return pass.commit_command_buffer()
}'

# 12. R3-05: Discarding the ?CommandBufferToken returned by abort_frame MUST be rejected
run_negative_case \
    "12_discard_abort_frame_result" \
    "discarded return value of \`//@ must_consume\` type \`CommandBufferToken\`" \
'pub fn (ring_a: mut FrameRingState)->neg_discard_abort_frame_result(ring_b: mut FrameRingState) !GpuError {
    let cmd: CommandBufferToken = try ring_a->begin_command_buffer()
    cmd.abort_frame(mut ring_b)
}'

# 13. R3-05: Returning without checking/consuming ?CommandBufferToken returned by abort_frame
run_negative_case \
    "13_leak_abort_returned_token" \
    "drops unconsumed \`//@ must_consume\` resource \`rem\` of type \`CommandBufferToken\`" \
'pub fn (ring_a: mut FrameRingState)->neg_leak_abort_returned_token(ring_b: mut FrameRingState) !GpuError {
    let cmd: CommandBufferToken = try ring_a->begin_command_buffer()
    let rem: ?CommandBufferToken = cmd.abort_frame(mut ring_b)
    if ring_b.in_flight_count() > 0 {
        return GpuError.InvalidToken
    }
    return GpuError.InvalidToken
}'

# 14. R3-05: Returning inside `if rem != null` without consuming the returned token
run_negative_case \
    "14_leak_abort_token_on_mismatch_branch" \
    "drops unconsumed \`//@ must_consume\` resource \`rem\` of type \`CommandBufferToken\`" \
'pub fn (ring_a: mut FrameRingState)->neg_leak_abort_token_on_mismatch_branch(ring_b: mut FrameRingState) !GpuError {
    let cmd: CommandBufferToken = try ring_a->begin_command_buffer()
    let rem: ?CommandBufferToken = cmd.abort_frame(mut ring_b)
    if rem != null {
        return GpuError.InvalidToken
    }
}'

echo "ALL 14 GPU LINEAR & TYPESTATE NEGATIVE CHECKS PASSED (+ R4-09 self-check)"
