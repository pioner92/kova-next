#!/usr/bin/env bash
set -euo pipefail

PKG_DIR="$(cd "$(dirname "$0")" && pwd)"
KPROVE="${KPROVE:-/Users/alex/Documents/lang/kprove/kova-out/release/kprove}"

if [ ! -x "$KPROVE" ]; then
    echo "FAIL: kprove binary not found or not executable at $KPROVE" >&2
    exit 1
fi

TMP_ROOT="$(mktemp -d)"
trap 'rm -rf "$TMP_ROOT"' EXIT

run_negative_case() {
    local case_name="$1"
    local expected_substr="$2"
    local snippet_code="$3"

    local case_dir="$TMP_ROOT/$case_name"
    mkdir -p "$case_dir/src"
    cp "$PKG_DIR/kova.toml" "$case_dir/kova.toml"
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

# 1. Leaking RenderPassToken (forgetting end_render_pass before return)
run_negative_case \
    "01_leak_render_pass" \
    "drops unconsumed \`//@ must_consume\` resource \`pass\` of type \`RenderPassToken\`" \
'pub fn (ring: mut FrameRingState)->neg_leak_render_pass() u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass->record_draw(3)
    return cmd.commit_command_buffer()
}'

# 2. Leaking CommandBufferToken on early `if err { return ... }` branch (forgetting abort_command_buffer)
run_negative_case \
    "02_leak_cmd_early_return" \
    "drops unconsumed \`//@ must_consume\` resource \`cmd\` of type \`CommandBufferToken\`" \
'pub fn (ring: mut FrameRingState)->neg_leak_cmd_early_return(err: bool) u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    var pass: RenderPassToken = cmd.begin_render_pass()
    pass->record_draw(3)
    pass.end_render_pass()
    if err {
        return GpuError.EncodingFailed
    }
    return cmd.commit_command_buffer()
}'

# 3. Double-consuming CommandBufferToken (`commit_command_buffer` called twice)
run_negative_case \
    "03_double_consume_cmd" \
    "\`cmd: CommandBufferToken\` cannot be consumed twice" \
'pub fn (ring: mut FrameRingState)->neg_double_consume_cmd() u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    let id1: u64 = cmd.commit_command_buffer()
    let id2: u64 = cmd.commit_command_buffer()
    if id1 == id2 {
        return id1
    }
    return id2
}'

# 4. Discarding the return value of `begin_render_pass`
run_negative_case \
    "04_discard_begin_render_pass" \
    "discarded return value of \`//@ must_consume\` type \`RenderPassToken\`" \
'pub fn (ring: mut FrameRingState)->neg_discard_begin_render_pass() u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    cmd.begin_render_pass()
    return cmd.commit_command_buffer()
}'

# 5. Leaking CommandBufferToken across a `try` error exit
run_negative_case \
    "05_leak_cmd_on_try_exit" \
    "\`try\` error exit drops unconsumed \`//@ must_consume\` resource \`cmd\` of type \`CommandBufferToken\`" \
'pub fn (ring: mut FrameRingState)->neg_leak_cmd_on_try_exit(req_bytes: usize) u64!GpuError {
    let cmd: CommandBufferToken = try ring->begin_command_buffer()
    let buf: GpuBufferHandle = try GpuBufferHandle.new(cmd.id, req_bytes)
    if buf.is_active() {
        return cmd.commit_command_buffer()
    }
    return cmd.commit_command_buffer()
}'

echo "ALL 5 GPU LINEAR NEGATIVE CHECKS PASSED"
