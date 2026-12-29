#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>

#include <stdint.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>

#include "../c.h"

#if !__has_feature(objc_arc)
#error "Expected Objective-C ARC (-fobjc-arc) to be enabled"
#endif

static const uint32_t kRingSlots = 3;
static const size_t kMetalAlign = 256;
static const size_t kUniformHeaderBytes = 256;
static const size_t kQuadStrideBytes = 32;

static NSString *const kUiQuadShaderSource =
    @"#include <metal_stdlib>\n"
    @"using namespace metal;\n"
    @"\n"
    @"struct FrameUniforms {\n"
    @"    uint viewport_w;\n"
    @"    uint viewport_h;\n"
    @"    uint subpx_scale;\n"
    @"    uint quad_count;\n"
    @"    uint frame_seq;\n"
    @"    uint clear_rgba;\n"
    @"    uint viewport_w_subpx;\n"
    @"    uint viewport_h_subpx;\n"
    @"};\n"
    @"\n"
    @"struct UiQuadInstance {\n"
    @"    int x_subpx;\n"
    @"    int y_subpx;\n"
    @"    int w_subpx;\n"
    @"    int h_subpx;\n"
    @"    uint rgba8;\n"
    @"    uint flags;\n"
    @"    uint widget_id;\n"
    @"    uint alpha_q16;\n"
    @"};\n"
    @"\n"
    @"struct VertexOut {\n"
    @"    float4 position [[position]];\n"
    @"    float4 color;\n"
    @"};\n"
    @"\n"
    @"vertex VertexOut ui_quad_vertex(\n"
    @"    uint vertex_id [[vertex_id]],\n"
    @"    uint instance_id [[instance_id]],\n"
    @"    constant FrameUniforms &u [[buffer(0)]],\n"
    @"    device const UiQuadInstance *quads [[buffer(1)]]\n"
    @") {\n"
    @"    const float2 corners[6] = {\n"
    @"        float2(0.0, 0.0),\n"
    @"        float2(1.0, 0.0),\n"
    @"        float2(0.0, 1.0),\n"
    @"        float2(0.0, 1.0),\n"
    @"        float2(1.0, 0.0),\n"
    @"        float2(1.0, 1.0),\n"
    @"    };\n"
    @"    UiQuadInstance q = quads[instance_id];\n"
    @"    float scale = float(max(u.subpx_scale, 1u));\n"
    @"    float vw_subpx = (u.viewport_w_subpx > 0u) ? float(u.viewport_w_subpx) : (float(max(u.viewport_w, 1u)) * scale);\n"
    @"    float vh_subpx = (u.viewport_h_subpx > 0u) ? float(u.viewport_h_subpx) : (float(max(u.viewport_h, 1u)) * scale);\n"
    @"\n"
    @"    float2 origin_subpx = float2(float(q.x_subpx), float(q.y_subpx));\n"
    @"    float2 size_subpx = float2(float(q.w_subpx), float(q.h_subpx));\n"
    @"    float2 pos_subpx = origin_subpx + corners[vertex_id % 6u] * size_subpx;\n"
    @"\n"
    @"    float ndc_x = (pos_subpx.x / vw_subpx) * 2.0 - 1.0;\n"
    @"    float ndc_y = 1.0 - (pos_subpx.y / vh_subpx) * 2.0;\n"
    @"\n"
    @"    float r = float(q.rgba8 & 0xFFu) / 255.0;\n"
    @"    float g = float((q.rgba8 >> 8u) & 0xFFu) / 255.0;\n"
    @"    float b = float((q.rgba8 >> 16u) & 0xFFu) / 255.0;\n"
    @"    float a = (float((q.rgba8 >> 24u) & 0xFFu) / 255.0) * (float(q.alpha_q16) / 65535.0);\n"
    @"\n"
    @"    VertexOut out;\n"
    @"    out.position = float4(ndc_x, ndc_y, 0.0, 1.0);\n"
    @"    out.color = float4(r, g, b, a);\n"
    @"    return out;\n"
    @"}\n"
    @"\n"
    @"fragment float4 ui_quad_fragment(VertexOut in [[stage_in]]) {\n"
    @"    return in.color;\n"
    @"}\n";

static uint32_t read_u32_le_bytes(const uint8_t *p) {
    return (uint32_t)p[0]
        | ((uint32_t)p[1] << 8u)
        | ((uint32_t)p[2] << 16u)
        | ((uint32_t)p[3] << 24u);
}

static size_t align_up_256(size_t n) {
    size_t rem = n % kMetalAlign;
    if (rem == 0) {
        return n;
    }
    if (n > SIZE_MAX - (kMetalAlign - rem)) {
        return 0;
    }
    return n + (kMetalAlign - rem);
}

@interface AQMetalHostImpl : NSObject
@property (nonatomic, strong) id<MTLDevice> device;
@property (nonatomic, strong) id<MTLCommandQueue> queue;
@property (nonatomic, strong) id<MTLRenderPipelineState> pipeline;
@property (nonatomic, strong) id<MTLTexture> colorTarget;
@property (nonatomic, strong) NSMutableArray<id<MTLBuffer>> *ringBuffers;
@property (nonatomic, strong) NSMutableArray<id> *slotInflight;
@property (nonatomic, assign) uint32_t width;
@property (nonatomic, assign) uint32_t height;
@property (nonatomic, assign) size_t slotCap;
@property (nonatomic, assign) BOOL unifiedMemory;
@end

@implementation AQMetalHostImpl
@end

static int32_t wait_slot_impl(AQMetalHostImpl *impl, uint32_t slot_index) {
    if (impl == nil || slot_index >= kRingSlots) {
        return 0;
    }
    id entry = impl.slotInflight[slot_index];
    if (entry != [NSNull null]) {
        id<MTLCommandBuffer> cb = (id<MTLCommandBuffer>)entry;
        [cb waitUntilCompleted];
        impl.slotInflight[slot_index] = [NSNull null];
        if ([cb status] == MTLCommandBufferStatusError || [cb status] != MTLCommandBufferStatusCompleted) {
            return 0;
        }
    }
    return 1;
}

static int32_t wait_all_impl(AQMetalHostImpl *impl) {
    if (impl == nil) {
        return 0;
    }
    int32_t ok = 1;
    for (uint32_t i = 0; i < kRingSlots; i++) {
        if (!wait_slot_impl(impl, i)) {
            ok = 0;
        }
    }
    return ok;
}

static int32_t sync_target_for_readback(AQMetalHostImpl *impl) {
    if (!wait_all_impl(impl)) {
        return 0;
    }
    if (impl.unifiedMemory) {
        return 1;
    }
    @autoreleasepool {
        id<MTLCommandBuffer> cb = [impl.queue commandBuffer];
        if (cb == nil) {
            return 0;
        }
        id<MTLBlitCommandEncoder> blit = [cb blitCommandEncoder];
        if (blit == nil) {
            return 0;
        }
        [blit synchronizeResource:impl.colorTarget];
        [blit endEncoding];
        [cb commit];
        [cb waitUntilCompleted];
        return ([cb status] == MTLCommandBufferStatusCompleted) ? 1 : 0;
    }
}

MetalHost *metal_host_init(uint32_t width, uint32_t height, size_t slot_capacity) {
    @autoreleasepool {
        if (width == 0 || height == 0 || width > 4096 || height > 4096) {
            return NULL;
        }
        size_t aligned_cap = align_up_256(slot_capacity < kUniformHeaderBytes ? kUniformHeaderBytes : slot_capacity);
        if (aligned_cap == 0) {
            return NULL;
        }

        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (device == nil) {
            return NULL;
        }
        id<MTLCommandQueue> queue = [device newCommandQueue];
        if (queue == nil) {
            return NULL;
        }

        NSError *err = nil;
        MTLCompileOptions *opts = [[MTLCompileOptions alloc] init];
        id<MTLLibrary> lib = [device newLibraryWithSource:kUiQuadShaderSource options:opts error:&err];
        if (lib == nil) {
            return NULL;
        }

        id<MTLFunction> vfn = [lib newFunctionWithName:@"ui_quad_vertex"];
        id<MTLFunction> ffn = [lib newFunctionWithName:@"ui_quad_fragment"];
        if (vfn == nil || ffn == nil) {
            return NULL;
        }

        MTLRenderPipelineDescriptor *pdesc = [[MTLRenderPipelineDescriptor alloc] init];
        pdesc.vertexFunction = vfn;
        pdesc.fragmentFunction = ffn;
        MTLRenderPipelineColorAttachmentDescriptor *att = pdesc.colorAttachments[0];
        att.pixelFormat = MTLPixelFormatBGRA8Unorm;
        att.blendingEnabled = YES;
        att.rgbBlendOperation = MTLBlendOperationAdd;
        att.alphaBlendOperation = MTLBlendOperationAdd;
        att.sourceRGBBlendFactor = MTLBlendFactorSourceAlpha;
        att.sourceAlphaBlendFactor = MTLBlendFactorOne;
        att.destinationRGBBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
        att.destinationAlphaBlendFactor = MTLBlendFactorOneMinusSourceAlpha;

        id<MTLRenderPipelineState> pipeline = [device newRenderPipelineStateWithDescriptor:pdesc error:&err];
        if (pipeline == nil) {
            return NULL;
        }

        BOOL unified = [device hasUnifiedMemory];
        MTLTextureDescriptor *tdesc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                                                         width:width
                                                                                        height:height
                                                                                     mipmapped:NO];
        tdesc.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
        tdesc.storageMode = unified ? MTLStorageModeShared : MTLStorageModeManaged;
        id<MTLTexture> target = [device newTextureWithDescriptor:tdesc];
        if (target == nil) {
            return NULL;
        }

        NSMutableArray<id<MTLBuffer>> *buffers = [NSMutableArray arrayWithCapacity:kRingSlots];
        NSMutableArray<id> *inflight = [NSMutableArray arrayWithCapacity:kRingSlots];
        for (uint32_t i = 0; i < kRingSlots; i++) {
            id<MTLBuffer> buf = [device newBufferWithLength:aligned_cap options:MTLResourceStorageModeShared];
            if (buf == nil) {
                return NULL;
            }
            [buffers addObject:buf];
            [inflight addObject:[NSNull null]];
        }

        AQMetalHostImpl *impl = [[AQMetalHostImpl alloc] init];
        impl.device = device;
        impl.queue = queue;
        impl.pipeline = pipeline;
        impl.colorTarget = target;
        impl.ringBuffers = buffers;
        impl.slotInflight = inflight;
        impl.width = width;
        impl.height = height;
        impl.slotCap = aligned_cap;
        impl.unifiedMemory = unified;

        return (MetalHost *)(__bridge_retained void *)impl;
    }
}

void metal_host_destroy(MetalHost *host) {
    if (host == NULL) {
        return;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge_transfer AQMetalHostImpl *)(void *)host;
        (void)wait_all_impl(impl);
        impl.slotInflight = nil;
        impl.ringBuffers = nil;
        impl.colorTarget = nil;
        impl.pipeline = nil;
        impl.queue = nil;
        impl.device = nil;
    }
}

int32_t metal_host_device_name(
    const MetalHost *host,
    uint8_t *out_buf,
    size_t out_cap,
    uint64_t *out_max_working_set
) {
    if (out_max_working_set != NULL) {
        *out_max_working_set = 0;
    }
    if (host == NULL) {
        return 0;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(const void *)host;
        if (impl.device == nil) {
            return 0;
        }
        if (out_max_working_set != NULL) {
            *out_max_working_set = (uint64_t)[impl.device recommendedMaxWorkingSetSize];
        }
        NSString *name = [impl.device name];
        const char *utf8 = (name != nil) ? [name UTF8String] : "UNKNOWN_GPU";
        if (utf8 == NULL) {
            utf8 = "UNKNOWN_GPU";
        }
        if (out_buf != NULL && out_cap > 0) {
            size_t len = strlen(utf8);
            if (len >= out_cap) {
                len = out_cap - 1;
            }
            if (len > 0) {
                memcpy(out_buf, utf8, len);
            }
            out_buf[len] = 0;
        }
        return 1;
    }
}

static int32_t validate_staged_frame(
    AQMetalHostImpl *impl,
    const uint8_t *arena_bytes,
    size_t arena_len,
    size_t used_bytes,
    size_t uniform_offset,
    size_t quad_offset,
    uint32_t quad_count
) {
    if (impl == nil || arena_bytes == NULL) {
        return 0;
    }
    if (used_bytes > arena_len || used_bytes > impl.slotCap) {
        return 0;
    }
    if ((uniform_offset % kMetalAlign) != 0 || (quad_offset % kMetalAlign) != 0) {
        return 0;
    }
    if (uniform_offset > used_bytes || kUniformHeaderBytes > used_bytes - uniform_offset) {
        return 0;
    }
    size_t quad_bytes = (size_t)quad_count * kQuadStrideBytes;
    if (quad_offset > used_bytes || quad_bytes > used_bytes - quad_offset) {
        return 0;
    }
    uint32_t vw = read_u32_le_bytes(arena_bytes + uniform_offset + 0);
    uint32_t vh = read_u32_le_bytes(arena_bytes + uniform_offset + 4);
    uint32_t subpx_scale = read_u32_le_bytes(arena_bytes + uniform_offset + 8);
    uint32_t vw_subpx = read_u32_le_bytes(arena_bytes + uniform_offset + 24);
    uint32_t vh_subpx = read_u32_le_bytes(arena_bytes + uniform_offset + 28);
    if (vw == 0 || vh == 0 || subpx_scale == 0) {
        return 0;
    }
    if ((uint64_t)vw * (uint64_t)subpx_scale != (uint64_t)vw_subpx
        || (uint64_t)vh * (uint64_t)subpx_scale != (uint64_t)vh_subpx) {
        return 0;
    }
    return 1;
}

static MTLClearColor decode_clear_color(const uint8_t *arena_bytes, size_t uniform_offset) {
    uint32_t clear_rgba = read_u32_le_bytes(arena_bytes + uniform_offset + 20);
    double r = (double)(clear_rgba & 0xFFu) / 255.0;
    double g = (double)((clear_rgba >> 8u) & 0xFFu) / 255.0;
    double b = (double)((clear_rgba >> 16u) & 0xFFu) / 255.0;
    double a = (double)((clear_rgba >> 24u) & 0xFFu) / 255.0;
    return MTLClearColorMake(r, g, b, a);
}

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
) {
    if (host == NULL || slot_index >= kRingSlots) {
        return 0;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(void *)host;
        if (!validate_staged_frame(
                impl,
                arena_bytes,
                arena_len,
                used_bytes,
                uniform_offset,
                quad_offset,
                quad_count)) {
            return 0;
        }
        if (!wait_slot_impl(impl, slot_index)) {
            return 0;
        }

        id<MTLBuffer> gpuBuf = impl.ringBuffers[slot_index];
        void *dst = [gpuBuf contents];
        if (dst == NULL) {
            return 0;
        }
        memcpy(dst, arena_bytes, used_bytes);

        id<MTLCommandBuffer> cb = [impl.queue commandBuffer];
        if (cb == nil) {
            return 0;
        }

        MTLRenderPassDescriptor *rpd = [MTLRenderPassDescriptor renderPassDescriptor];
        MTLRenderPassColorAttachmentDescriptor *colorAtt = rpd.colorAttachments[0];
        colorAtt.texture = impl.colorTarget;
        colorAtt.loadAction = MTLLoadActionClear;
        colorAtt.storeAction = MTLStoreActionStore;
        colorAtt.clearColor = decode_clear_color(arena_bytes, uniform_offset);

        id<MTLRenderCommandEncoder> enc = [cb renderCommandEncoderWithDescriptor:rpd];
        if (enc == nil) {
            return 0;
        }
        [enc setRenderPipelineState:impl.pipeline];
        [enc setVertexBuffer:gpuBuf offset:uniform_offset atIndex:0];
        if (quad_count > 0) {
            [enc setVertexBuffer:gpuBuf offset:quad_offset atIndex:1];
            [enc drawPrimitives:MTLPrimitiveTypeTriangle
                    vertexStart:0
                    vertexCount:6
                  instanceCount:quad_count];
        }
        [enc endEncoding];
        [cb commit];

        if (wait_for_completion != 0) {
            [cb waitUntilCompleted];
            impl.slotInflight[slot_index] = [NSNull null];
            MTLCommandBufferStatus st = [cb status];
            if (st == MTLCommandBufferStatusError || st != MTLCommandBufferStatusCompleted) {
                return 0;
            }
            return 1;
        }

        impl.slotInflight[slot_index] = cb;
        return 1;
    }
}

int32_t metal_host_wait_slot(MetalHost *host, uint32_t slot_index) {
    if (host == NULL) {
        return 0;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(void *)host;
        return wait_slot_impl(impl, slot_index);
    }
}

int32_t metal_host_wait_all(MetalHost *host) {
    if (host == NULL) {
        return 0;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(void *)host;
        return wait_all_impl(impl);
    }
}

int32_t metal_host_read_pixel_rgba(
    MetalHost *host,
    uint32_t x,
    uint32_t y,
    uint32_t *out_rgba
) {
    if (out_rgba != NULL) {
        *out_rgba = 0;
    }
    if (host == NULL || out_rgba == NULL) {
        return 0;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(void *)host;
        if (x >= impl.width || y >= impl.height) {
            return 0;
        }
        if (!sync_target_for_readback(impl)) {
            return 0;
        }
        uint8_t bgra[4] = {0, 0, 0, 0};
        MTLRegion region = MTLRegionMake2D(x, y, 1, 1);
        [impl.colorTarget getBytes:bgra bytesPerRow:4 fromRegion:region mipmapLevel:0];
        uint32_t rgba = (uint32_t)bgra[2]
            | ((uint32_t)bgra[1] << 8u)
            | ((uint32_t)bgra[0] << 16u)
            | ((uint32_t)bgra[3] << 24u);
        *out_rgba = rgba;
        return 1;
    }
}

uint64_t metal_host_sample_checksum(MetalHost *host) {
    if (host == NULL) {
        return 0;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(void *)host;
        if (!sync_target_for_readback(impl)) {
            return 0;
        }
        uint64_t hash = 14695981039346656037ULL;
        const uint64_t prime = 1099511628211ULL;
        uint8_t bgra[4] = {0, 0, 0, 0};
        uint32_t step_x = impl.width >= 16 ? impl.width / 16 : 1;
        uint32_t step_y = impl.height >= 16 ? impl.height / 16 : 1;
        for (uint32_t gy = 0; gy < 16; gy++) {
            uint32_t py = gy * step_y + (step_y / 2);
            if (py >= impl.height) py = impl.height - 1;
            for (uint32_t gx = 0; gx < 16; gx++) {
                uint32_t px = gx * step_x + (step_x / 2);
                if (px >= impl.width) px = impl.width - 1;
                [impl.colorTarget getBytes:bgra
                               bytesPerRow:4
                                fromRegion:MTLRegionMake2D(px, py, 1, 1)
                               mipmapLevel:0];
                for (int c = 0; c < 4; c++) {
                    hash ^= (uint64_t)bgra[c];
                    hash *= prime;
                }
            }
        }
        return hash;
    }
}

int32_t metal_host_run_window_demo(
    MetalHost *host,
    const uint8_t *arena_bytes,
    size_t arena_len,
    size_t used_bytes,
    size_t uniform_offset,
    size_t quad_offset,
    uint32_t quad_count,
    int32_t frames
) {
    if (host == NULL || frames <= 0) {
        return -1;
    }
    if (frames > 600) {
        frames = 600;
    }
    @autoreleasepool {
        AQMetalHostImpl *impl = (__bridge AQMetalHostImpl *)(void *)host;
        if (!validate_staged_frame(
                impl,
                arena_bytes,
                arena_len,
                used_bytes,
                uniform_offset,
                quad_offset,
                quad_count)) {
            return -1;
        }
        if (!wait_all_impl(impl)) {
            return -1;
        }

        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];

        NSRect rect = NSMakeRect(120.0, 120.0, (CGFloat)impl.width, (CGFloat)impl.height);
        NSWindowStyleMask style = NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable;
        NSWindow *window = [[NSWindow alloc] initWithContentRect:rect
                                                       styleMask:style
                                                         backing:NSBackingStoreBuffered
                                                           defer:NO];
        if (window == nil) {
            return -1;
        }
        [window setTitle:@"Kova Next Metal UI Slice"];
        [window setReleasedWhenClosed:NO];

        NSView *view = [[NSView alloc] initWithFrame:NSMakeRect(0.0, 0.0, (CGFloat)impl.width, (CGFloat)impl.height)];
        CAMetalLayer *layer = [CAMetalLayer layer];
        if (view == nil || layer == nil) {
            [window close];
            return -1;
        }
        [view setWantsLayer:YES];
        layer.device = impl.device;
        layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
        layer.framebufferOnly = YES;
        layer.drawableSize = CGSizeMake((CGFloat)impl.width, (CGFloat)impl.height);
        [view setLayer:layer];
        [window setContentView:view];
        [window makeKeyAndOrderFront:nil];
        [NSApp activateIgnoringOtherApps:YES];

        id<MTLBuffer> gpuBuf = impl.ringBuffers[0];
        void *dst = (gpuBuf != nil) ? [gpuBuf contents] : NULL;
        if (dst == NULL) {
            [window orderOut:nil];
            [window close];
            return -1;
        }
        memcpy(dst, arena_bytes, used_bytes);
        MTLClearColor clear = decode_clear_color(arena_bytes, uniform_offset);

        int32_t presented = 0;
        int32_t failed = 0;
        for (int32_t i = 0; i < frames; i++) {
            @autoreleasepool {
                NSEvent *ev = [NSApp nextEventMatchingMask:NSEventMaskAny
                                                 untilDate:[NSDate dateWithTimeIntervalSinceNow:0.008]
                                                    inMode:NSDefaultRunLoopMode
                                                   dequeue:YES];
                if (ev != nil) {
                    [NSApp sendEvent:ev];
                }
                if (![window isVisible]) {
                    break;
                }
                id<CAMetalDrawable> drawable = [layer nextDrawable];
                if (drawable == nil || drawable.texture == nil) {
                    failed = 1;
                    break;
                }
                id<MTLCommandBuffer> cb = [impl.queue commandBuffer];
                if (cb == nil) {
                    failed = 1;
                    break;
                }
                MTLRenderPassDescriptor *rpd = [MTLRenderPassDescriptor renderPassDescriptor];
                MTLRenderPassColorAttachmentDescriptor *colorAtt = rpd.colorAttachments[0];
                colorAtt.texture = drawable.texture;
                colorAtt.loadAction = MTLLoadActionClear;
                colorAtt.storeAction = MTLStoreActionStore;
                colorAtt.clearColor = clear;

                id<MTLRenderCommandEncoder> enc = [cb renderCommandEncoderWithDescriptor:rpd];
                if (enc == nil) {
                    failed = 1;
                    break;
                }
                [enc setRenderPipelineState:impl.pipeline];
                [enc setVertexBuffer:gpuBuf offset:uniform_offset atIndex:0];
                if (quad_count > 0) {
                    [enc setVertexBuffer:gpuBuf offset:quad_offset atIndex:1];
                    [enc drawPrimitives:MTLPrimitiveTypeTriangle
                            vertexStart:0
                            vertexCount:6
                          instanceCount:quad_count];
                }
                [enc endEncoding];
                [cb presentDrawable:drawable];
                [cb commit];
                [cb waitUntilCompleted];

                MTLCommandBufferStatus st = [cb status];
                if (st == MTLCommandBufferStatusError || st != MTLCommandBufferStatusCompleted) {
                    failed = 1;
                    break;
                }
                presented += 1;
            }
        }

        [window orderOut:nil];
        [window close];
        if (failed != 0 || presented <= 0) {
            return -1;
        }
        return presented;
    }
}

uint64_t metal_host_monotonic_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_UPTIME_RAW, &ts) != 0) {
        return 0;
    }
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

uint64_t metal_host_peak_rss_bytes(void) {
    struct rusage ru;
    if (getrusage(RUSAGE_SELF, &ru) != 0) {
        return 0;
    }
    return (uint64_t)ru.ru_maxrss;
}
