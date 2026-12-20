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

int main(int argc, char **argv) {
    try {
        expect(argc == 2, "expected a scene directory from the test fixture");
        settings();
        motion();
        neighbors(argv[1]);
    } catch (const std::exception &error) {
        std::cerr << "Core test failed: " << error.what() << '\n';
        return 1;
    }
}
