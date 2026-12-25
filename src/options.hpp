#pragma once
#include "scene.hpp"
#include <charconv>
#include <set>
#include <cstdlib>

namespace mfr {
constexpr char usage[] = R"(Metal Frame Renderer
  mfr [options] SCENE OUTPUT FRAME...
  mfr --check [options] SCENE FRAME...

FRAME is an index or a half-open range START:STOP[:STEP].
Put options first. Use -- before SCENE for paths starting with a dash.
  --size WxH           Output pixels, default 1280x720
  --samples N          Rays per pixel per pass (1..128, default 16)
  --exposures N        Shutter passes (1..16, default 1)
  --shutter F          Shutter duration in frames (0..1, default 0.25)
  --cut N              Start a new shot at frame N (repeatable)
  --gate X,Y,S         Sensor offset right/down and width (default 0,0,1)
  --lighting MODE      studio (default) or night: emissive objects light the scene
  --resume             Skip valid matching PNGs, stop on damage or wrong size
  --check              Validate all requested inputs without a GPU
  --help               Print this message
)";
struct Options {
    fs::path scene, output;
    std::vector<int> frames;
    std::set<int> cuts;
    uint32_t width = 1280, height = 720, samples = 16, exposures = 1;
    float shutter = .25f;
    Vec gate = {0, 0, 1, 0};
    bool check = false, resume = false, help = false, night = false;
};

inline std::vector<std::string> split(const std::string &s, char sep) {
    std::vector<std::string> out;
    size_t first = 0;
    for (;;) {
        auto next = s.find(sep, first);
        out.push_back(s.substr(first, next - first));
        if (next == std::string::npos)
            return out;
        first = next + 1;
    }
}
inline int number(const std::string &s, int lo, int hi) {
    int value = 0;
    auto r = std::from_chars(s.data(), s.data() + s.size(), value);
    if (r.ec != std::errc() || r.ptr != s.data() + s.size() || value < lo || value > hi)
        throw Error("invalid integer: " + s);
    return value;
}
inline float real(const std::string &s, float lo, float hi) {
    char *end = nullptr;
    errno = 0;
    float f = std::strtof(s.c_str(), &end);
    if (s.empty() || *end || errno == ERANGE || !std::isfinite(f) || f < lo || f > hi)
        throw Error("invalid number: " + s);
    return f;
}
inline Options parse(int argc, char **argv) {
    Options opt;
    int i = 1;
    bool literal_paths = false;
    while (i < argc && argv[i][0] == '-') {
        std::string flag = argv[i++];
        auto value = [&]() -> std::string {
            if (i == argc)
                throw Error("missing value for " + flag);
            return argv[i++];
        };
        if (flag == "--help") {
            opt.help = true;
            return opt;
        } else if (flag == "--check")
            opt.check = true;
        else if (flag == "--resume")
            opt.resume = true;
        else if (flag == "--size") {
            auto v = split(value(), 'x');
            if (v.size() != 2)
                throw Error("expected WIDTHxHEIGHT");
            opt.width = number(v[0], 1, 8192);
            opt.height = number(v[1], 1, 8192);
            if (opt.width * opt.height > 16777216)
                throw Error("too many pixels");
        } else if (flag == "--samples")
            opt.samples = number(value(), 1, 128);
        else if (flag == "--exposures")
            opt.exposures = number(value(), 1, 16);
        else if (flag == "--cut")
            opt.cuts.insert(number(value(), 0, 999999));
        else if (flag == "--shutter")
            opt.shutter = real(value(), 0, 1);
        else if (flag == "--gate") {
            auto v = split(value(), ',');
            if (v.size() != 3)
                throw Error("expected X,Y,S");
            opt.gate = {real(v[0], -16, 16), real(v[1], -16, 16), real(v[2], .001f, 16), 0};
        } else if (flag == "--lighting") {
            auto mode = value();
            if (mode != "studio" && mode != "night")
                throw Error("invalid lighting: " + mode);
            opt.night = mode == "night";
        } else if (flag == "--") {
            literal_paths = true;
            break;
        } else
            throw Error("unknown option: " + flag);
    }
    if (opt.resume && opt.check)
        throw Error("cannot combine --resume and --check");
    if (argc - i < (opt.check ? 2 : 3))
        throw Error(usage);
    auto path = [&]() -> fs::path {
        std::string name = argv[i++];
        if (name.empty())
            throw Error("empty path");
        if (!literal_paths && name[0] == '-')
            throw Error("put options before SCENE or use -- before paths");
        return name;
    };
    opt.scene = path();
    if (!opt.check)
        opt.output = path();
    std::set<int> seen;
    while (i < argc) {
        auto v = split(argv[i++], ':');
        if (v.size() > 3)
            throw Error("expected START:STOP[:STEP]");
        int start = number(v[0], 0, 999999);
        int stop = v.size() > 1 ? number(v[1], 1, 1000000) : start + 1;
        int step = v.size() > 2 ? number(v[2], 1, 1000000) : 1;
        if (start >= stop)
            throw Error("range must be increasing");
        for (int f = start; f < stop; f += step) {
            if (!seen.insert(f).second)
                throw Error("duplicate frame " + stem(f));
            opt.frames.push_back(f);
        }
    }
    return opt;
}

struct Neighbors {
    std::optional<Frame> before, after;
    Neighbors(const Options &opt, int index, const Frame &frame) {
        if (opt.exposures < 2 || opt.shutter == 0)
            return;
        auto load = [&](int n) {
            auto other = read_frame(opt.scene, n, true);
            if (other && (other->key != frame.key || other->objects.size() != frame.objects.size()))
                other.reset();
            return other;
        };
        if (index > 0 && !opt.cuts.count(index))
            before = load(index - 1);
        if (index < 999999 && !opt.cuts.count(index + 1))
            after = load(index + 1);
    }
};
} // namespace mfr
