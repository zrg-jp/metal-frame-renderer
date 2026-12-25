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
class Renderer {
    id<MTLDevice> device;
    id<MTLCommandQueue> queue;
    Pipe pose, trace, finish;
    Buffer source, vertices, scratch, color, guides, output;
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
        dispatch(pass);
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
        trace = pipeline(@"trace");
        finish = pipeline(@"finish");
        size_t pixels = size_t(opt.width) * opt.height;
        color = allocate(pixels * 16);
        guides = allocate(pixels * 16);
        output = allocate(pixels * 4, MTLResourceStorageModeShared);
    }
    // Reuse the triangle stream, acceleration structure and scratch space for a shot.
    void set_mesh(const Mesh &mesh) {
        vertex_count = mesh.vertices.size();
        bounds = mesh.bounds;
        size_t bytes = vertex_count * sizeof(Vertex);
        source = upload(mesh.vertices.data(), bytes);
        vertices = allocate(bytes);
        auto geometry = [MTLAccelerationStructureTriangleGeometryDescriptor descriptor];
        geometry.vertexBuffer = vertices;
        geometry.vertexStride = sizeof(Vertex);
        geometry.vertexFormat = MTLAttributeFormatFloat3;
        geometry.triangleCount = vertex_count / 3;
        geometry.opaque = YES;
        descriptor = [MTLPrimitiveAccelerationStructureDescriptor descriptor];
        descriptor.geometryDescriptors = @[ geometry ];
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
        auto post = [cmd computeCommandEncoder];
        require(post != nil, "could not encode reconstruction");
        [post setComputePipelineState:finish];
        [post setBuffer:color offset:0 atIndex:0];
        [post setBuffer:guides offset:0 atIndex:1];
        [post setBuffer:output offset:0 atIndex:2];
        [post setBytes:&camera length:sizeof(camera) atIndex:3];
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
