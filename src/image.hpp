#pragma once
#include "scene.hpp"
#include <png.h>
#include <stdlib.h>

namespace mfr {
struct Png {
    png_image data{};
    Png() { data.version = PNG_IMAGE_VERSION; }
    ~Png() { png_image_free(&data); }
    Png(const Png &) = delete;
    Png &operator=(const Png &) = delete;
};
inline bool skip_output(const fs::path &file, unsigned width, unsigned height, bool resume) {
    auto status = fs::symlink_status(file);
    if (!fs::exists(status))
        return false;
    if (!resume || !fs::is_regular_file(status))
        throw Error("refusing to replace " + file.string());
    Png png;
    auto &im = png.data;
    if (!png_image_begin_read_from_file(&im, file.c_str()) || im.width != width ||
        im.height != height)
        throw Error("cannot resume: invalid image or dimensions: " + file.string());
    im.format = PNG_FORMAT_RGBA;
    std::vector<unsigned char> pixels(PNG_IMAGE_SIZE(im));
    if (!png_image_finish_read(&im, nullptr, pixels.data(), 0, nullptr))
        throw Error("cannot resume: damaged image: " + file.string());
    return true;
}

// False means that another writer published a matching frame first.
inline bool save_png(const fs::path &file, unsigned width, unsigned height, const void *pixels,
                     bool resume) {
    Png png;
    auto &im = png.data;
    im.width = width;
    im.height = height;
    im.format = PNG_FORMAT_RGBA;
    im.flags |= PNG_IMAGE_FLAG_FAST;
    // Exclusive creation applies the caller's umask without changing it for
    // Metal's worker threads. Keep the temporary name on the same filesystem.
    std::string tmp;
    int fd = -1;
    for (int attempt = 0; attempt < 8; ++attempt) {
        uint64_t nonce;
        arc4random_buf(&nonce, sizeof nonce);
        tmp = file.string() + ".part." + std::to_string(nonce);
        fd = open(tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0666);
        if (fd >= 0 || errno != EEXIST)
            break;
    }
    if (fd < 0)
        throw Error("cannot create temporary output for " + file.string());
    FILE *out = fdopen(fd, "wb");
    if (!out) {
        close(fd);
        unlink(tmp.c_str());
        throw Error("cannot open temporary PNG");
    }
    bool ok = png_image_write_to_stdio(&im, out, 0, pixels, 0, nullptr) != 0;
    if (fclose(out) != 0)
        ok = false;
    // The no-replace link closes the race after the initial resume check.
    int failure = 0;
    if (ok && link(tmp.c_str(), file.c_str()) != 0)
        failure = errno;
    if (unlink(tmp.c_str()) != 0)
        throw Error("cannot remove temporary output " + tmp);
    if (!ok)
        throw Error("cannot write PNG for " + file.string());
    if (failure == EEXIST && skip_output(file, width, height, resume))
        return false;
    if (failure)
        throw Error("cannot publish " + file.string() + ": " + std::strerror(failure));
    return true;
}
} // namespace mfr
