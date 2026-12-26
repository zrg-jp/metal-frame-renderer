#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#include "options.hpp"
#include "image.hpp"
#include <chrono>
#include <iostream>
#include <memory>

namespace mfr {
// Compile the reviewed kernel into the executable. A scene supplies data only.
static const char shader[] =
#include "embedded.inc"
    ;

using Buffer = id<MTLBuffer>;
using Pipe = id<MTLComputePipelineState>;

static void require(bool ok, const std::string &message, NSError *error = nil) {
    if (!ok) {
        if (error)
            throw Error(message + ": " + error.localizedDescription.UTF8String);
        throw Error(message);
    }
}
// Night bloom (renderer.metal, `Bloom`). Level k averages blocks of 2^(k+1) pixels of a 960-pixel
// wide frame, scaled with the width, and is blurred by a Gaussian of a fixed size in its own pixels.
constexpr int bloom_levels = 5;
constexpr float bloom_weights[bloom_levels] = {.40f, .30f, .24f, .19f, .13f};
struct BloomParams {
    uint32_t size[4];
    uint32_t dim[bloom_levels][4];
    float level[bloom_levels][4];
    float blur[4];
};
class Renderer {
    id<MTLDevice> device;
    id<MTLCommandQueue> queue;
    Pipe pose, trace, finish, bloom_down, bloom_blur, bloom_sum;
    Buffer source, vertices, scratch, color, guides, output;
    Buffer glow, scratch_level, dummy, levels[bloom_levels];
    BloomParams bloom{};
    MTLPrimitiveAccelerationStructureDescriptor *descriptor;
    id<MTLAccelerationStructure> accel;
    size_t vertex_count = 0;
    std::vector<Vec> bounds;
    const Options &options;

    Buffer allocate(size_t size, MTLResourceOptions mode = MTLResourceStorageModePrivate) {
        auto b = [device newBufferWithLength:size options:mode];
        require(b != nil, "GPU buffer allocation failed");
        return b;
    }
    Buffer upload(const void *data, size_t size) {
        auto b = [device newBufferWithBytes:data length:size options:MTLResourceStorageModeShared];
        require(b != nil, "GPU upload failed");
        return b;
    }
    void dispatch(id<MTLComputeCommandEncoder> pass) {
        [pass dispatchThreads:MTLSizeMake(options.width, options.height, 1)
            threadsPerThreadgroup:MTLSizeMake(8, 8, 1)];
        [pass endEncoding];
    }
    void bloom_pass(id<MTLCommandBuffer> cmd, Pipe pipe, int k, float axis, Buffer in, Buffer out) {
        bloom.size[3] = k;
        bloom.blur[0] = bloom.level[k][2];
        bloom.blur[1] = axis;
        auto pass = [cmd computeCommandEncoder];
        require(pass != nil, "could not encode bloom");
        [pass setComputePipelineState:pipe];
        [pass setBuffer:in offset:0 atIndex:0];
        [pass setBuffer:out offset:0 atIndex:1];
        [pass setBytes:&bloom length:sizeof(bloom) atIndex:2];
        [pass dispatchThreads:MTLSizeMake(bloom.dim[k][0], bloom.dim[k][1], 1)
            threadsPerThreadgroup:MTLSizeMake(8, 8, 1)];
        [pass endEncoding];
    }
    // The halo of the night lamps. It reads the accumulated HDR image and writes `glow`.
    void encode_bloom(id<MTLCommandBuffer> cmd) {
        for (int k = 0; k < bloom_levels; ++k) {
            bloom_pass(cmd, bloom_down, k, 0, color, levels[k]);
            bloom_pass(cmd, bloom_blur, k, 0, levels[k], scratch_level);
            bloom_pass(cmd, bloom_blur, k, 1, scratch_level, levels[k]);
        }
        auto pass = [cmd computeCommandEncoder];
        require(pass != nil, "could not encode bloom");
        [pass setComputePipelineState:bloom_sum];
        for (int k = 0; k < bloom_levels; ++k)
            [pass setBuffer:levels[k] offset:0 atIndex:k];
        [pass setBuffer:glow offset:0 atIndex:5];
        [pass setBytes:&bloom length:sizeof(bloom) atIndex:6];
        dispatch(pass);
    }
    void sample(id<MTLCommandBuffer> cmd, const Frame &frame, Camera &camera) {
        camera.lens = frame.lens;
        auto state = upload(frame.objects.data(), frame.objects.size() * sizeof(Object));
        auto transform = [cmd computeCommandEncoder];
        require(transform != nil, "could not encode transforms");
        [transform setComputePipelineState:pose];
        [transform setBuffer:source offset:0 atIndex:0];
        [transform setBuffer:state offset:0 atIndex:1];
        [transform setBuffer:vertices offset:0 atIndex:2];
        [transform dispatchThreads:MTLSizeMake(vertex_count, 1, 1)
             threadsPerThreadgroup:MTLSizeMake(128, 1, 1)];
        [transform endEncoding];

        // Transformed vertices feed the acceleration structure on the same queue.
        auto build = [cmd accelerationStructureCommandEncoder];
        require(build != nil, "could not encode ray tracing geometry");
        [build buildAccelerationStructure:accel
                               descriptor:descriptor
                            scratchBuffer:scratch
                      scratchBufferOffset:0];
        [build endEncoding];

        auto pass = [cmd computeCommandEncoder];
        require(pass != nil, "could not encode ray tracing pass");
        [pass setComputePipelineState:trace];
        [pass setAccelerationStructure:accel atBufferIndex:0];
        [pass setBuffer:state offset:0 atIndex:1];
        [pass setBuffer:vertices offset:0 atIndex:2];
        [pass setBytes:&camera length:sizeof(camera) atIndex:3];
        [pass setBuffer:color offset:0 atIndex:4];
        [pass setBuffer:guides offset:0 atIndex:5];
        auto lights = find_lights(frame, bounds, options.night);
        [pass setBytes:&lights length:sizeof(lights) atIndex:6];
        // ADR-20261226-0042. The grid depth spans the samples of one
        // pixel. Only use a full SIMD group when each lane can trace
        // at least two samples and all lanes have equal work.
        if (trace.threadExecutionWidth == 32 && options.samples >= 64 && options.samples % 32 == 0) {
            [pass dispatchThreads:MTLSizeMake(options.width, options.height, 32)
                threadsPerThreadgroup:MTLSizeMake(1, 1, 32)];
            [pass endEncoding];
        } else {
            dispatch(pass);
        }
    }

  public:
    explicit Renderer(const Options &opt) : options(opt) {
        device = MTLCreateSystemDefaultDevice();
        require(device && device.supportsRaytracing, "a Metal device with compute ray tracing is "
                                                     "required (use --check for input validation)");
        queue = [device newCommandQueue];
        require(queue != nil, "could not create command queue");
        NSError *err = nil;
        auto library = [device newLibraryWithSource:[NSString stringWithUTF8String:shader]
                                            options:nil
                                              error:&err];
        require(library != nil, "could not compile Metal shader", err);
        auto pipeline = [&](NSString *name) {
            auto fn = [library newFunctionWithName:name];
            require(fn != nil, "Metal entry point unavailable");
            NSError *error = nil;
            auto p = [device newComputePipelineStateWithFunction:fn error:&error];
            require(p != nil, "could not create Metal pipeline", error);
            return p;
        };
        pose = pipeline(@"pose");
        bloom_down = pipeline(@"bloomDown");
        bloom_blur = pipeline(@"bloomBlur");
        bloom_sum = pipeline(@"bloomSum");
        trace = pipeline(@"trace");
        finish = pipeline(@"finish");
        size_t pixels = size_t(opt.width) * opt.height;
        color = allocate(pixels * 16);
        guides = allocate(pixels * 16);
        output = allocate(pixels * 4, MTLResourceStorageModeShared);
        // Studio lighting binds a dummy buffer for the bloom slots that `finish` never reads.
        dummy = allocate(16);
        bloom.size[0] = opt.width;
        bloom.size[1] = opt.height;
        if (opt.night) {
            bloom.size[2] = 1;
            glow = allocate(pixels * 16);
            float unit = opt.width / 960.f;
            size_t largest = 0;
            for (int k = 0; k < bloom_levels; ++k) {
                float raw = float(2 << k) * unit, block = std::max(raw, 1.f);
                uint32_t w = uint32_t(std::ceil(opt.width / block));
                uint32_t h = uint32_t(std::ceil(opt.height / block));
                bloom.dim[k][0] = w;
                bloom.dim[k][1] = h;
                bloom.level[k][0] = block;
                bloom.level[k][1] = bloom_weights[k];
                // A block narrower than a pixel cannot shrink further, so blur less instead.
                bloom.level[k][2] = std::max(2.f * raw / block, .2f);
                levels[k] = allocate(size_t(w) * h * 16);
                largest = std::max(largest, size_t(w) * h * 16);
            }
            scratch_level = allocate(largest);
        } else {
            glow = dummy;
        }
    }
    // Reuse the triangle stream, acceleration structure and scratch space for a shot.
    void set_mesh(const Mesh &mesh) {
        // Splitting long triangles only helps ray traversal. Lamp bounds come from the original.
        auto triangles = refine_long_triangles(mesh.vertices, long_triangle_limit(mesh.vertices));
        vertex_count = triangles.size();
        bounds = mesh.bounds;
        size_t bytes = vertex_count * sizeof(Vertex);
        source = upload(triangles.data(), bytes);
        vertices = allocate(bytes);
        auto geometry = [MTLAccelerationStructureTriangleGeometryDescriptor descriptor];
        geometry.vertexBuffer = vertices;
        geometry.vertexStride = sizeof(Vertex);
        geometry.vertexFormat = MTLAttributeFormatFloat3;
        geometry.triangleCount = vertex_count / 3;
        geometry.opaque = YES;
        descriptor = [MTLPrimitiveAccelerationStructureDescriptor descriptor];
        descriptor.geometryDescriptors = @[ geometry ];
#if defined(__MAC_26_0)
        if (@available(macOS 26.0, *))
            descriptor.usage = MTLAccelerationStructureUsagePreferFastIntersection;
#endif
        auto sizes = [device accelerationStructureSizesWithDescriptor:descriptor];
        scratch = allocate(std::max<NSUInteger>(sizes.buildScratchBufferSize, 1));
        accel = [device newAccelerationStructureWithSize:sizes.accelerationStructureSize];
        require(accel != nil, "could not allocate acceleration structure");
    }
    bool render(const Frame &frame, const Neighbors &neighbors, const fs::path &dest) {
        Camera camera{frame.lens, options.width, options.height, options.samples, 0, options.gate};
        auto cmd = [queue commandBuffer];
        require(cmd != nil, "could not create command buffer");
        for (uint32_t i = 0; i < options.exposures; ++i) {
            float t = options.shutter * ((i + .5f) / options.exposures - .5f);
            const auto &other = t < 0 ? neighbors.before : neighbors.after;
            camera.pass = i;
            if (other && t != 0)
                sample(cmd, interpolate(frame, *other, std::abs(t)), camera);
            else
                sample(cmd, frame, camera);
        }
        if (options.night)
            encode_bloom(cmd);
        auto post = [cmd computeCommandEncoder];
        require(post != nil, "could not encode reconstruction");
        [post setComputePipelineState:finish];
        [post setBuffer:color offset:0 atIndex:0];
        [post setBuffer:guides offset:0 atIndex:1];
        [post setBuffer:output offset:0 atIndex:2];
        [post setBytes:&camera length:sizeof(camera) atIndex:3];
        [post setBuffer:glow offset:0 atIndex:4];
        [post setBytes:&bloom length:sizeof(bloom) atIndex:5];
        dispatch(post);
        [cmd commit];
        [cmd waitUntilCompleted];
        require(cmd.status == MTLCommandBufferStatusCompleted, "Metal command failed", cmd.error);
        return save_png(dest, options.width, options.height, output.contents, options.resume);
    }
};

void run(const Options &opt) {
    std::unique_ptr<Renderer> gpu;
    std::string key;
    size_t required = 0;
    std::vector<Vec> bounds;
    for (int i : opt.frames)
        @autoreleasepool {
            const auto name = stem(i);
            const auto dest = opt.output / (name + ".png");
            if (!opt.check && skip_output(dest, opt.width, opt.height, opt.resume)) {
                std::cout << "skip " << name << std::endl;
                continue;
            }
            auto start = std::chrono::steady_clock::now();
            Frame frame = read_frame(opt.scene, i).value();
            std::optional<Mesh> mesh;
            if (frame.key != key) {
                mesh = read_mesh(opt.scene, frame);
                required = mesh->required_objects;
                bounds = mesh->bounds;
            }
            require(frame.objects.size() >= required, "too few objects for mesh " + frame.key);
            // Lamps are checked on every frame, and before the GPU starts.
            find_lights(frame, bounds, opt.night);
            if (mesh) {
                key = frame.key;
                if (!opt.check) {
                    if (!gpu) {
                        gpu = std::make_unique<Renderer>(opt);
                        fs::create_directories(opt.output);
                    }
                    gpu->set_mesh(*mesh);
                }
            }
            Neighbors neighbors(opt, i, frame);
            if (opt.check) {
                std::cout << "valid " << name << " " << key << " (" << frame.objects.size()
                          << " objects)\n";
                continue;
            }
            if (!gpu->render(frame, neighbors, dest)) {
                std::cout << "skip " << name << std::endl;
                continue;
            }
            double seconds =
                std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
            std::cout << dest.string() << " " << seconds << " s" << std::endl;
        }
}
} // namespace mfr
int main(int argc, char **argv) {
    @autoreleasepool {
        try {
            auto options = mfr::parse(argc, argv);
            if (options.help) {
                std::cout << mfr::usage;
                return 0;
            }
            mfr::run(options);
            return 0;
        } catch (const std::exception &e) {
            std::cerr << "mfr: " << e.what() << '\n';
            return 1;
        }
    }
}
