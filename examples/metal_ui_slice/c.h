#ifndef METAL_UI_SLICE_C_H
#define METAL_UI_SLICE_C_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct MetalHost MetalHost;

/* Initializes a headless Metal device, embedded MSL quad pipeline, offscreen BGRA8Unorm
 * render target (width x height), and a triple-buffered 256B-aligned MTLBuffer ring. */
MetalHost *metal_host_init(uint32_t width, uint32_t height, size_t slot_capacity);

/* Waits for all in-flight GPU work and releases all Metal/Objective-C ARC resources. */
void metal_host_destroy(MetalHost *host);

/* Writes the Metal GPU device name (UTF-8, NUL-terminated) into out_buf and reports
 * recommendedMaxWorkingSetSize. Returns 1 on success, 0 on failure. */
int32_t metal_host_device_name(
    const MetalHost *host,
    uint8_t *out_buf,
    size_t out_cap,
    uint64_t *out_max_working_set
);

/* Uploads Kova FrameArena staged bytes into triple-buffer ring slot_index (0..2),
 * encodes an instanced UI quad render pass on the offscreen BGRA8Unorm texture,
 * and commits the MTLCommandBuffer. Returns 1 on success, 0 on failure. */
int32_t metal_host_render_frame(
    MetalHost *host,
    uint32_t slot_index,
    const uint8_t *arena_bytes,
    size_t arena_len,
    size_t used_bytes,
    size_t uniform_offset,
    size_t quad_offset,
    uint32_t quad_count,
    int32_t wait_for_completion
);

/* Blocks until any in-flight MTLCommandBuffer bound to ring slot_index completes.
 * Returns 1 if completed cleanly (or idle), 0 on error. */
int32_t metal_host_wait_slot(MetalHost *host, uint32_t slot_index);

/* Blocks until all triple-buffer ring slots complete. Returns 1 on success, 0 on error. */
int32_t metal_host_wait_all(MetalHost *host);

/* Synchronizes pending GPU work and reads back one pixel at (x, y) as packed RGBA8
 * (R | (G << 8) | (B << 16) | (A << 24)). Returns 1 on success, 0 on error. */
int32_t metal_host_read_pixel_rgba(
    MetalHost *host,
    uint32_t x,
    uint32_t y,
    uint32_t *out_rgba
);

/* Synchronizes pending GPU work and computes a deterministic FNV-1a checksum over a
 * 16x16 grid sampled across the offscreen Metal render target. */
uint64_t metal_host_sample_checksum(MetalHost *host);

/* Optional interactive AppKit NSWindow + CAMetalLayer presentation demo.
 * NEVER called during default headless runs or automated tests; invoked only on --window.
 * Returns presented frame count (> 0) on success, or -1 on encoding/drawable/GPU failure. */
int32_t metal_host_run_window_demo(
    MetalHost *host,
    const uint8_t *arena_bytes,
    size_t arena_len,
    size_t used_bytes,
    size_t uniform_offset,
    size_t quad_offset,
    uint32_t quad_count,
    int32_t frames
);

/* High-resolution monotonic timestamp in nanoseconds (CLOCK_UPTIME_RAW). */
uint64_t metal_host_monotonic_ns(void);

/* Process peak resident set size in bytes (macOS getrusage ru_maxrss). */
uint64_t metal_host_peak_rss_bytes(void);

#endif /* METAL_UI_SLICE_C_H */
