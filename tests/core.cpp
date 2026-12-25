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

int main(int argc, char **argv) {
    try {
        expect(argc == 2, "expected a scene directory from the test fixture");
        settings();
        lighting();
        lamps();
        motion();
        neighbors(argv[1]);
    } catch (const std::exception &error) {
        std::cerr << "Core test failed: " << error.what() << '\n';
        return 1;
    }
}
