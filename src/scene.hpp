#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>
#include <cerrno>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace mfr {
namespace fs = std::filesystem;
using Error = std::runtime_error;
using Vec = std::array<float, 4>;

// The layout also serves as the Metal buffer ABI. Avoid packed float3 or bool.
struct Vertex {
    Vec p, n;
};
struct Object {
    std::array<Vec, 3> transform, normal;
    Vec albedo, surface;
};
struct Lens {
    Vec position, right, up, back;
};
struct Camera {
    Lens lens;
    uint32_t width, height, samples, pass;
    Vec gate;
};
// Night lighting. The layout matches `Lights` in renderer.metal.
constexpr size_t max_lamps = 4;
constexpr float lamp_emission = .5f;
struct Lights {
    std::array<Vec, max_lamps> position, color;
    std::array<uint32_t, 4> info;
};
static_assert(sizeof(Vertex) == 32 && sizeof(Object) == 128 && sizeof(Lens) == 64);
static_assert(sizeof(Camera) == 96 && offsetof(Camera, gate) == 80);
static_assert(sizeof(Lights) == 144);
struct Frame {
    std::string key;
    Lens lens;
    std::vector<Object> objects;
};
struct Mesh {
    std::vector<Vertex> vertices;
    // Local bounding sphere per object index: center XYZ, radius. Radius -1 marks no geometry.
    std::vector<Vec> bounds;
    size_t required_objects = 0;
};

inline std::string stem(int frame) {
    auto s = std::to_string(frame);
    return std::string(s.size() < 4 ? 4 - s.size() : 0, '0') + s;
}

// Resolve only regular files within the chosen scene. Bound the size before
// allocating, and use the same descriptor for the size check and the read.
class Input {
    int fd_;
    fs::path path_;

  public:
    Input(const fs::path &path, bool missing_ok = false) : fd_(-1), path_(path) {
        fd_ = open(path.c_str(), O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
        if (fd_ < 0 && !(missing_ok && errno == ENOENT))
            throw Error("cannot open " + path.string());
    }
    Input(const Input &) = delete;
    Input &operator=(const Input &) = delete;
    ~Input() {
        if (fd_ >= 0)
            close(fd_);
    }
    bool present() const { return fd_ >= 0; }
    size_t count(size_t header, size_t stride, size_t limit) const {
        struct stat s{};
        if (fstat(fd_, &s) || !S_ISREG(s.st_mode) || s.st_size <= off_t(header) ||
            uint64_t(s.st_size) > limit || (size_t(s.st_size) - header) % stride)
            throw Error("invalid size or file type: " + path_.string());
        return (size_t(s.st_size) - header) / stride;
    }
    void read_all(void *ptr, size_t n) const {
        auto p = static_cast<char *>(ptr);
        while (n) {
            ssize_t got = read(fd_, p, n);
            if (got < 0 && errno == EINTR)
                continue;
            if (got <= 0)
                throw Error("short read: " + path_.string());
            p += got;
            n -= size_t(got);
        }
    }
};

inline void validate(const Vec &v) {
    for (float f : v)
        if (!std::isfinite(f) || std::abs(f) > 1e7f)
            throw Error("non-finite or out-of-range scene value");
}
inline float length2(const Vec &v) {
    return v[0] * v[0] + v[1] * v[1] + v[2] * v[2];
}
inline std::optional<Frame> read_frame(const fs::path &dir, int index, bool optional = false) {
    Input in(dir / (stem(index) + ".state"), optional);
    if (!in.present())
        return std::nullopt;
    size_t count = in.count(96, sizeof(Object), 16u << 20);
    char key[32];
    in.read_all(key, sizeof key);
    size_t length = strnlen(key, sizeof key);
    if (length == 0 || length == sizeof key)
        throw Error("expected a terminated mesh name");
    Frame f;
    f.key.assign(key, length);
    for (char c : f.key)
        if (!(('a' <= c && c <= 'z') || ('A' <= c && c <= 'Z') || ('0' <= c && c <= '9') ||
              c == '_' || c == '-'))
            throw Error("invalid mesh name");
    in.read_all(&f.lens, sizeof(Lens));
    const auto &l = f.lens;
    for (auto &v : {l.position, l.right, l.up, l.back})
        validate(v);
    if (l.position[3] <= 1e-5f || l.right[3] <= 1e-5f || l.up[3] <= 1e-5f ||
        (l.back[3] != 0 && l.back[3] <= 1e-5f))
        throw Error("invalid lens");
    for (const auto &v : {l.right, l.up, l.back})
        if (std::abs(length2(v) - 1) > 0.01f)
            throw Error("invalid camera axes");
    for (int i = 0; i < 3; ++i) {
        int j = (i + 1) % 3, k = (i + 2) % 3;
        if (std::abs(l.right[j] * l.up[k] - l.right[k] * l.up[j] - l.back[i]) > .01f)
            throw Error("expected a right-handed camera basis");
    }
    f.objects.resize(count);
    in.read_all(f.objects.data(), count * sizeof(Object));
    for (auto &obj : f.objects) {
        for (const auto &v : obj.transform)
            validate(v);
        for (const auto &v : obj.normal)
            validate(v);
        validate(obj.albedo);
        validate(obj.surface);
        auto unit = [](float x) { return x >= 0 && x <= 1; };
        if (!unit(obj.albedo[3]) || !unit(obj.surface[0]) || !unit(obj.surface[1]) ||
            obj.surface[2] < 0)
            throw Error("invalid material");
    }
    return f;
}

inline std::vector<Vec> bounding_spheres(const std::vector<Vertex> &vertices, size_t objects) {
    constexpr float big = std::numeric_limits<float>::infinity();
    std::vector<Vec> lo(objects, {big, big, big, 0}), hi(objects, {-big, -big, -big, 0});
    for (const auto &v : vertices)
        for (int k = 0; k < 3; ++k) {
            auto id = size_t(v.p[3]);
            lo[id][k] = std::min(lo[id][k], v.p[k]);
            hi[id][k] = std::max(hi[id][k], v.p[k]);
        }
    std::vector<Vec> spheres(objects, {0, 0, 0, -1});
    for (size_t i = 0; i < objects; ++i)
        if (lo[i][0] <= hi[i][0])
            for (int k = 0; k < 3; ++k)
                spheres[i][k] = lo[i][k] * .5f + hi[i][k] * .5f;
    for (const auto &v : vertices) {
        auto &s = spheres[size_t(v.p[3])];
        float d2 = 0;
        for (int k = 0; k < 3; ++k)
            d2 += (v.p[k] - s[k]) * (v.p[k] - s[k]);
        s[3] = std::max(s[3], std::sqrt(d2));
    }
    return spheres;
}

inline Mesh read_mesh(const fs::path &dir, const Frame &frame) {
    Input in(dir / (frame.key + ".mesh"));
    size_t triangles = in.count(0, 3 * sizeof(Vertex), 512u << 20);
    Mesh mesh;
    mesh.vertices.resize(3 * triangles);
    in.read_all(mesh.vertices.data(), mesh.vertices.size() * sizeof(Vertex));
    for (size_t i = 0; i < mesh.vertices.size(); ++i) {
        const auto &v = mesh.vertices[i];
        validate(v.p);
        validate(v.n);
        const float id = v.p[3];
        // This is used as a buffer index in both the pose and shading kernels.
        if (id < 0 || id >= frame.objects.size() || id != std::trunc(id) ||
            id != mesh.vertices[i - i % 3].p[3])
            throw Error("bad triangle object index");
        if (length2(v.n) < 1e-12f)
            throw Error("zero vertex normal");
        mesh.required_objects = std::max(mesh.required_objects, size_t(id) + 1);
    }
    mesh.bounds = bounding_spheres(mesh.vertices, mesh.required_objects);
    return mesh;
}

// Every object with emission of at least `lamp_emission` and geometry is a spherical lamp.
// The radiance is its linear albedo times the emission strength.
inline Lights find_lights(const Frame &frame, const std::vector<Vec> &bounds, bool night) {
    Lights lights{};
    lights.info[0] = night;
    if (!night)
        return lights;
    for (size_t i = 0; i < std::min(frame.objects.size(), bounds.size()); ++i) {
        const auto &obj = frame.objects[i];
        const auto &s = bounds[i];
        if (obj.surface[2] < lamp_emission || s[3] < 0)
            continue;
        if (lights.info[1] == max_lamps)
            throw Error("night lighting supports at most 4 lamps (objects with emission >= 0.5)");
        auto &at = lights.position[lights.info[1]];
        float scale = 0;
        for (int row = 0; row < 3; ++row) {
            at[row] = obj.transform[row][0] * s[0] + obj.transform[row][1] * s[1] +
                      obj.transform[row][2] * s[2] + obj.transform[row][3];
            float column = 0;
            for (int k = 0; k < 3; ++k)
                column += obj.transform[k][row] * obj.transform[k][row];
            scale = std::max(scale, column);
        }
        at[3] = s[3] * std::sqrt(scale);
        for (int k = 0; k < 3; ++k)
            lights.color[lights.info[1]][k] = obj.albedo[k] * obj.surface[2];
        ++lights.info[1];
    }
    return lights;
}

inline Vec mix(const Vec &a, const Vec &b, float f) {
    Vec v;
    for (int i = 0; i < 4; ++i)
        v[i] = a[i] * (1 - f) + b[i] * f;
    return v;
}
inline Frame interpolate(const Frame &a, const Frame &b, float t) {
    // Neighbors excludes cuts and topology changes. Materials and discrete
    // aperture changes (pinhole vs. lens) belong to the center frame.
    Frame out = a;
    out.lens = {mix(a.lens.position, b.lens.position, t), mix(a.lens.right, b.lens.right, t),
                mix(a.lens.up, b.lens.up, t), mix(a.lens.back, b.lens.back, t)};
    if (a.lens.back[3] == 0 || b.lens.back[3] == 0)
        out.lens.back[3] = a.lens.back[3];
    for (size_t i = 0; i < a.objects.size(); ++i) {
        const auto &x = a.objects[i];
        const auto &y = b.objects[i];
        for (int j = 0; j < 3; ++j) {
            out.objects[i].transform[j] = mix(x.transform[j], y.transform[j], t);
            out.objects[i].normal[j] = mix(x.normal[j], y.normal[j], t);
        }
    }
    return out;
}

// Splitting limit for refine_long_triangles(): a 160th of the mesh diagonal, but never below 16
// times the median longest edge, so that a mesh of uniformly sized triangles is left alone.
// The 1/160 was chosen by measurement (see ADR-20261226-0030): ray traversal time over the
// orrery scene is flat from 1/152 to 1/168 and about 5 % slower at 1/128 and 1/192.
inline float long_triangle_limit(const std::vector<Vertex> &vertices) {
    auto edge = [](const Vertex &a, const Vertex &b) {
        float d2 = 0;
        for (int k = 0; k < 3; ++k)
            d2 += (a.p[k] - b.p[k]) * (a.p[k] - b.p[k]);
        return std::sqrt(d2);
    };
    constexpr float big = std::numeric_limits<float>::infinity();
    std::array<float, 3> lo{big, big, big}, hi{-big, -big, -big};
    std::vector<float> longest;
    for (size_t i = 0; i + 2 < vertices.size(); i += 3) {
        longest.push_back(std::max({edge(vertices[i], vertices[i + 1]),
                                    edge(vertices[i + 1], vertices[i + 2]),
                                    edge(vertices[i + 2], vertices[i])}));
        for (size_t j = i; j < i + 3; ++j)
            for (int k = 0; k < 3; ++k) {
                lo[k] = std::min(lo[k], vertices[j].p[k]);
                hi[k] = std::max(hi[k], vertices[j].p[k]);
            }
    }
    if (longest.empty())
        return big;
    std::nth_element(longest.begin(), longest.begin() + longest.size() / 2, longest.end());
    float diagonal = std::sqrt((hi[0] - lo[0]) * (hi[0] - lo[0]) + (hi[1] - lo[1]) * (hi[1] - lo[1]) +
                               (hi[2] - lo[2]) * (hi[2] - lo[2]));
    return std::max(diagonal / 160, 16 * longest[longest.size() / 2]);
}

// Long thin triangles, such as the fan of a large disk, have bounding boxes that cover most of
// the scene and make the acceleration structure slow to traverse. Split every triangle whose
// longest edge exceeds `limit` at the midpoint of that edge, repeatedly. The surface is
// unchanged. Only an edge's length decides whether it is split, and midpoints are computed
// symmetrically, so triangles that share an edge split it at the same point (no T-junctions).
// Positions and normals interpolate linearly. The result is the input if it would grow past
// eight times its size, or if `limit` is not a positive finite number.
inline std::vector<Vertex> refine_long_triangles(const std::vector<Vertex> &in, float limit) {
    if (!(limit > 0) || !std::isfinite(limit))
        return in;
    auto edge = [](const Vertex &a, const Vertex &b) {
        float d2 = 0;
        for (int k = 0; k < 3; ++k)
            d2 += (a.p[k] - b.p[k]) * (a.p[k] - b.p[k]);
        return std::sqrt(d2);
    };
    auto midpoint = [](const Vertex &a, const Vertex &b) {
        Vertex m = a;
        for (int k = 0; k < 3; ++k) {
            m.p[k] = (a.p[k] + b.p[k]) * .5f;
            m.n[k] = (a.n[k] + b.n[k]) * .5f;
        }
        // Opposite normals cancel out; keep one so that the result is never a zero vector.
        if (m.n[0] * m.n[0] + m.n[1] * m.n[1] + m.n[2] * m.n[2] < 1e-12f)
            m.n = a.n;
        return m;
    };
    std::vector<Vertex> out;
    out.reserve(in.size());
    std::vector<std::array<Vertex, 3>> pending;
    for (size_t i = 0; i + 2 < in.size(); i += 3) {
        pending.push_back({in[i], in[i + 1], in[i + 2]});
        while (!pending.empty()) {
            auto [a, b, c] = pending.back();
            pending.pop_back();
            float ab = edge(a, b), bc = edge(b, c), ca = edge(c, a);
            float longest = std::max({ab, bc, ca});
            if (!(longest > limit)) {
                out.insert(out.end(), {a, b, c});
                continue;
            }
            // Splitting turns one triangle into two. Give up before the mesh passes 8x, counting
            // the triangles still unprocessed in `in` as well.
            if (out.size() + 3 * (pending.size() + 2) + (in.size() - i - 3) > 8 * in.size())
                return in;
            // The split edge is (p, q).
            Vertex p = a, q = b;
            if (longest != ab) {
                if (longest == bc)
                    p = b, q = c;
                else
                    p = c, q = a;
            }
            auto m = midpoint(p, q);
            // If rounding stops the halves from getting shorter, splitting never ends.
            if (edge(p, m) >= longest || edge(m, q) >= longest) {
                out.insert(out.end(), {a, b, c});
                continue;
            }
            if (longest == ab) {
                pending.push_back({m, b, c});
                pending.push_back({a, m, c});
            } else if (longest == bc) {
                pending.push_back({a, m, c});
                pending.push_back({a, b, m});
            } else {
                pending.push_back({m, b, c});
                pending.push_back({a, b, m});
            }
        }
    }
    return out;
}
} // namespace mfr
