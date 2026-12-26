#include "options.hpp"
#include <iostream>

using namespace mfr;

static void expect(bool condition, const char *message) {
    if (!condition)
        throw Error(message);
}

static Options options(std::vector<std::string> args) {
    std::vector<char *> argv;
    for (auto &arg : args)
        argv.push_back(arg.data());
    argv.push_back(nullptr);
    return parse(int(args.size()), argv.data());
}

// --check accepts valid values but cannot show which setting received each one.
static void settings() {
    auto defaults = options({"mfr", "scene", "out", "0"});
    expect(defaults.width == 1280 && defaults.height == 720 && defaults.samples == 16 &&
               defaults.exposures == 1 && defaults.shutter == .25f,
           "default image and shutter settings");
    expect(!defaults.night, "studio lighting is the default");
    expect(defaults.gate[0] == 0 && defaults.gate[1] == 0 && defaults.gate[2] == 1 &&
               defaults.cuts.empty() && !defaults.resume && !defaults.check,
           "default gate, cuts and mode");

    auto opt = options(
        {"mfr",       "--size",   "360x640", "--samples",     "11",    "--exposures", "3",
         "--shutter", ".5",       "--gate",  ".25,-.125,.75", "--cut", "2",           "--cut",
         "8",         "--resume", "--",      "-scene",        "-out",  "9",           "0:8:3"});
    expect(opt.width == 360 && opt.height == 640 && opt.samples == 11 && opt.exposures == 3 &&
               opt.shutter == .5f,
           "portrait image and shutter settings");
    expect(opt.gate[0] == .25f && opt.gate[1] == -.125f && opt.gate[2] == .75f,
           "gate offset and width");
    expect(opt.scene == "-scene" && opt.output == "-out" && opt.resume && !opt.check,
           "literal directories and resume mode");
    expect(opt.cuts == std::set<int>{2, 8} && opt.frames == std::vector<int>{9, 0, 3, 6},
           "cut and frame selection");
}

static void lighting() {
    expect(!options({"mfr", "--lighting", "studio", "s", "o", "0"}).night, "studio lighting");
    expect(options({"mfr", "--lighting", "night", "s", "o", "0"}).night, "night lighting");
    // The last --lighting wins.
    expect(!options({"mfr", "--lighting", "night", "--lighting", "studio", "s", "o", "0"}).night,
           "a later studio overrides night");
    expect(options({"mfr", "--lighting", "studio", "--lighting", "night", "s", "o", "0"}).night,
           "a later night overrides studio");
    for (const char *bad : {"Night", "", "day", "night,studio"}) {
        bool rejected = false;
        try {
            options({"mfr", "--lighting", bad, "s", "o", "0"});
        } catch (const Error &) {
            rejected = true;
        }
        expect(rejected, "unknown lighting mode");
    }
}

static Frame card() {
    Object obj{};
    obj.transform = {Vec{1, 0, 0, 0}, Vec{0, 1, 0, 4}, Vec{0, 0, 1, 8}};
    obj.normal = {Vec{1, 0, 0, 0}, Vec{0, 1, 0, 0}, Vec{0, 0, 1, 0}};
    obj.albedo = {1, 0, 0, .5f};
    obj.surface = {.25f, 1, 2, 1};
    return {"card", {{0, -4, 0, 36}, {1, 0, 0, 32}, {0, 0, 1, 4}, {0, -1, 0, 2}}, {obj}};
}

static void motion() {
    Frame center = card();
    center.objects.push_back(center.objects.front());
    const auto &a = center.objects[1];
    Frame next = center;
    next.lens = {{4, 0, 8, 52}, {0, 1, 0, 48}, {0, 0, 1, 8}, {1, 0, 0, 6}};
    auto &b = next.objects[1];
    b.transform = {Vec{0, -1, 0, 4}, Vec{1, 0, 0, -4}, Vec{0, 0, 1, 0}};
    b.normal = {Vec{0, -1, 0, 0}, Vec{1, 0, 0, 0}, Vec{0, 0, 1, 0}};
    b.albedo = {0, 0, 1, 1};
    b.surface = {1, 0, 0, 1};

    // The second midpoint of a one-frame shutter with two exposures is +1/4.
    auto sample = interpolate(center, next, .25f);
    const auto &lens = sample.lens;
    expect(lens.position == Vec{1, -3, 2, 40} && lens.right == Vec{.75f, .25f, 0, 36} &&
               lens.up == Vec{0, 0, 1, 5} && lens.back == Vec{.25f, -.75f, 0, 3},
           "camera rows must interpolate toward the neighbor");
    const auto &obj = sample.objects.at(1);
    expect(sample.objects.at(0).transform == center.objects[0].transform,
           "motion must stay with its object");
    expect(obj.transform[0] == Vec{.75f, -.25f, 0, 1} &&
               obj.transform[1] == Vec{.25f, .75f, 0, 2} && obj.transform[2] == Vec{0, 0, 1, 6},
           "local-to-world rows and translations");
    expect(obj.normal[0] == Vec{.75f, -.25f, 0, 0} && obj.normal[1] == Vec{.25f, .75f, 0, 0} &&
               obj.normal[2] == Vec{0, 0, 1, 0},
           "normal rows without translation");
    expect(obj.albedo == a.albedo && obj.surface == a.surface, "center material must be retained");
    next.lens.back[3] = 0;
    expect(interpolate(center, next, .25f).lens.back[3] == 2 &&
               interpolate(next, center, .25f).lens.back[3] == 0,
           "a switch between lens and pinhole must keep the center aperture");
}

// --check reads adjacent states but does not expose which ones will be blended.
static void neighbors(const std::string &dir) {
    auto opt = options({"mfr", "--check", "--exposures", "2", dir, "1"});
    auto center = read_frame(opt.scene, 1).value();
    auto pair = Neighbors(opt, 1, center);
    // The fixture moves 15 units/s at 30 fps. Both neighbors are outside the selection.
    expect(pair.before && pair.after && pair.before->objects.at(0).transform[0][3] == 0 &&
               pair.after->objects.at(0).transform[0][3] == 1,
           "expected the previous and next poses in temporal order");
    auto changed = center;
    changed.key += "-new";
    auto keys = Neighbors(opt, 1, changed);
    expect(!keys.before && !keys.after, "a different mesh key must hold the center pose");
    center.objects.push_back(center.objects.front());
    auto counts = Neighbors(opt, 1, center);
    expect(!counts.before && !counts.after, "a different object count must hold the center pose");
}

// Lamps are objects with emission of at least 0.5. The bounding sphere follows the object pose.
static void lamps() {
    Frame frame = card();
    // Two vertices of a unit-radius sphere centered at local (1, 0, 0).
    std::vector<Vertex> corners = {{{0, 0, 0, 0}, {1, 0, 0, 0}}, {{2, 0, 0, 0}, {1, 0, 0, 0}},
                                   {{1, 1, 0, 0}, {1, 0, 0, 0}}, {{1, -1, 0, 0}, {1, 0, 0, 0}}};
    auto bounds = bounding_spheres(corners, 2);
    expect(bounds[0] == Vec{1, 0, 0, 1} && bounds[1][3] < 0, "bounds of used and unused objects");

    auto &obj = frame.objects[0];
    obj.albedo = {1, .5f, .25f, .3f};
    obj.surface = {0, 0, .49f, 1};
    expect(find_lights(frame, bounds, true).info[1] == 0, "dim emission is not a lamp");
    obj.surface[2] = .5f;
    expect(find_lights(frame, bounds, true).info[1] == 1, "emission of exactly 0.5 is a lamp");
    obj.surface[2] = 2;
    expect(find_lights(frame, bounds, false).info == std::array<uint32_t, 4>{},
           "studio lighting has no lamps");
    obj.transform = {Vec{0, -2, 0, 1}, Vec{2, 0, 0, 2}, Vec{0, 0, 2, 3}};
    auto lights = find_lights(frame, bounds, true);
    expect(lights.info[0] == 1 && lights.info[1] == 1, "one lamp");
    // Local (1, 0, 0) maps to (1, 2 + 2, 3). The largest column scale is 2.
    expect(lights.position[0] == Vec{1, 4, 3, 2}, "lamp center and radius follow the pose");
    expect(lights.color[0] == Vec{2, 1, .5f, 0}, "lamp color is albedo times emission");

    // Columns of length 1, 3 and 2 in any order: the radius grows by the longest one.
    obj.transform = {Vec{1, 0, 0, 0}, Vec{0, 3, 0, 0}, Vec{0, 0, 2, 0}};
    expect(find_lights(frame, bounds, true).position[0] == Vec{1, 0, 0, 3},
           "radius follows the longest column of a non-uniform scale");
    obj.transform = {Vec{0, 0, 2, 0}, Vec{3, 0, 0, 0}, Vec{0, 1, 0, 0}};
    expect(find_lights(frame, bounds, true).position[0] == Vec{0, 3, 0, 3},
           "a scale that is not on the diagonal is measured per column");

    for (int i = 0; i < 3; ++i)
        frame.objects.push_back(frame.objects[0]);
    bounds.assign(4, Vec{0, 0, 0, 1});
    expect(find_lights(frame, bounds, true).info[1] == 4, "four lamps are allowed");
    // An emitter without triangles is not a lamp and does not count toward the limit.
    frame.objects.push_back(frame.objects[0]);
    bounds.push_back(Vec{0, 0, 0, -1});
    expect(find_lights(frame, bounds, true).info[1] == 4, "an emitter without geometry is skipped");
    bounds.back() = Vec{0, 0, 0, 1};
    bool rejected = false;
    try {
        find_lights(frame, bounds, true);
    } catch (const Error &) {
        rejected = true;
    }
    expect(rejected, "five lamps are rejected");
    expect(find_lights(frame, bounds, false).info[1] == 0, "studio lighting ignores emission");
}

// Splitting long triangles must keep the surface and leave no T-junctions.
static void refinement() {
    auto vertex = [](float x, float y, float z, float id = 0) {
        return Vertex{{x, y, z, id}, {0, 0, 1, 0}};
    };
    // Two long wedges that share the edge from (0, 0) to (8, 1), and a small triangle.
    std::vector<Vertex> mesh = {vertex(0, 0, 0), vertex(8, 1, 0), vertex(8, 0, 0),
                                vertex(0, 0, 0), vertex(8, 2, 0), vertex(8, 1, 0),
                                vertex(0, 0, 1, 3), vertex(.1f, 0, 1, 3), vertex(0, .1f, 1, 3)};
    auto area = [](const std::vector<Vertex> &v, size_t from, size_t to) {
        double sum = 0;
        for (size_t i = from; i + 2 < to; i += 3) {
            double ux = v[i + 1].p[0] - v[i].p[0], uy = v[i + 1].p[1] - v[i].p[1];
            double wx = v[i + 2].p[0] - v[i].p[0], wy = v[i + 2].p[1] - v[i].p[1];
            sum += std::abs(ux * wy - uy * wx) / 2;
        }
        return sum;
    };
    auto out = refine_long_triangles(mesh, 4.f);
    expect(out.size() > mesh.size() && out.size() % 3 == 0, "long triangles are split");
    // The small triangle is passed through untouched and comes last of its own pieces.
    expect(std::equal(out.end() - 3, out.end(), mesh.end() - 3,
                      [](const Vertex &a, const Vertex &b) { return a.p == b.p && a.n == b.n; }),
           "a short triangle is not split");
    expect(std::abs(area(out, 0, out.size() - 3) - 8) < 1e-4, "the split keeps the area");
    for (size_t i = 0; i + 2 < out.size() - 3; i += 3) {
        for (size_t k = 0; k < 3; ++k) {
            const auto &a = out[i + k], &b = out[i + (k + 1) % 3];
            float d2 = 0;
            for (int j = 0; j < 3; ++j)
                d2 += (a.p[j] - b.p[j]) * (a.p[j] - b.p[j]);
            expect(d2 <= 16.0016f, "every edge is within the limit");
        }
        expect(out[i].p[3] == 0 && out[i].n == Vec{0, 0, 1, 0}, "object index and normal survive");
    }
    // No vertex lies strictly inside the edge of another triangle.
    for (size_t i = 0; i + 2 < out.size(); i += 3)
        for (size_t k = 0; k < 3; ++k) {
            const auto &a = out[i + k], &b = out[i + (k + 1) % 3];
            double ex = b.p[0] - a.p[0], ey = b.p[1] - a.p[1], ez = b.p[2] - a.p[2];
            double len2 = ex * ex + ey * ey + ez * ez;
            for (const auto &w : out) {
                double wx = w.p[0] - a.p[0], wy = w.p[1] - a.p[1], wz = w.p[2] - a.p[2];
                double t = (wx * ex + wy * ey + wz * ez) / len2;
                double dx = wx - t * ex, dy = wy - t * ey, dz = wz - t * ez;
                bool inside = t > 1e-4 && t < 1 - 1e-4 && dx * dx + dy * dy + dz * dz < 1e-10;
                expect(!inside, "a split edge is split on both sides");
            }
        }
    // Uniform triangles are not split by the default limit. A single large one among
    // small triangles is.
    std::vector<Vertex> fine;
    for (int i = 0; i < 64; ++i)
        fine.insert(fine.end(), {vertex(i * .1f, 0, 0), vertex(i * .1f + .1f, 0, 0), vertex(i * .1f, .1f, 0)});
    const auto uniform = fine;
    for (int i = 0; i < 4; ++i)
        fine.insert(fine.end(), uniform.begin(), uniform.end());
    expect(refine_long_triangles(fine, long_triangle_limit(fine)).size() == fine.size(),
           "uniform meshes are unchanged");
    fine.insert(fine.end(), {vertex(0, 0, 0), vertex(30, 0, 0), vertex(0, 30, 0)});
    expect(refine_long_triangles(fine, long_triangle_limit(fine)).size() > fine.size(),
           "a very large triangle is split");

    // Inputs that cannot be refined come back unchanged.
    const std::vector<Vertex> none;
    expect(refine_long_triangles(none, 1.f).empty(), "an empty mesh stays empty");
    const float inf = std::numeric_limits<float>::infinity();
    for (float bad : {0.f, -1.f, std::numeric_limits<float>::quiet_NaN(), inf})
        expect(refine_long_triangles(mesh, bad).size() == mesh.size(), "a bad limit leaves the mesh alone");
    // A tiny limit would need far more than 8x the triangles: the original comes back.
    auto same = refine_long_triangles(mesh, 1e-3f);
    expect(same.size() == mesh.size() && std::equal(same.begin(), same.end(), mesh.begin(),
                                                    [](const Vertex &a, const Vertex &b) {
                                                        return a.p == b.p && a.n == b.n;
                                                    }),
           "past 8x the mesh is returned as it was");

    // Opposite normals at the ends of an edge must not produce a zero normal.
    std::vector<Vertex> flip = {vertex(0, 0, 0), vertex(8, 0, 0), vertex(0, 1, 0)};
    flip[1].n = {0, 0, -1, 0};
    for (const auto &v : refine_long_triangles(flip, 4.f)) {
        float n2 = v.n[0] * v.n[0] + v.n[1] * v.n[1] + v.n[2] * v.n[2];
        expect(n2 > .5f, "a midpoint normal is never zero");
    }
}

int main(int argc, char **argv) {
    try {
        expect(argc == 2, "expected a scene directory from the test fixture");
        settings();
        lighting();
        lamps();
        motion();
        refinement();
        neighbors(argv[1]);
    } catch (const std::exception &error) {
        std::cerr << "Core test failed: " << error.what() << '\n';
        return 1;
    }
}
