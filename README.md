# Metal Frame Renderer

Render animated triangle meshes to numbered PNGs on macOS. One command-line
program handles landscape, portrait and off-center shots. It runs a Metal
compute ray tracer with soft shadows, glossy reflections, depth of field and
optional motion blur.

[日本語の使い方](README.ja.md) · [日本語仕様書](docs/specification.ja.md) · [Scene format](docs/scene-format.md) · [MIT license](LICENSE)

![A brass and teal orrery with eight satellites on tilted tracks, rendered by mfr](docs/orrery.png)

## Render the first frame

Use a Mac with Xcode Command Line Tools, a Metal device that supports ray
tracing in compute kernels, libpng 1.6 with its simplified API, and
`pkg-config`. The examples and tests use Python 3.9+ with the standard library.
If you use Homebrew, install the two build dependencies with
`brew install libpng pkgconf`.

From the repository root, run

```sh
make demo
open build/frames/0000.png
```

This builds `build/mfr`, writes the example scene and renders a 1280×720 image.
The preview above uses the same scene at 960×540 with 96 samples.
The executable embeds the Metal source and compiles it on the selected device.
Keep libpng installed if you move the executable.

## Render a sequence

The orrery completes a cycle in 180 frames at 30 fps. The first command writes
the geometry once and produces a small state file for each frame. Check the
scene before committing GPU time.

```sh
python3 examples/orrery.py build/orbit --frames 180
build/mfr --check --exposures 3 build/orbit 0:180
build/mfr --size 1280x720 --samples 12 --exposures 3 --shutter 0.35 \
    --resume build/orbit build/movie 0:180
```

If you have FFmpeg with libx264, you can assemble the frames into a movie.

```sh
ffmpeg -n -framerate 30 -i build/movie/%04d.png -frames:v 180 \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart build/orbit.mp4
```

To render a portrait close-up and 12 evenly spaced previews, run

```sh
build/mfr --size 1080x1920 --gate 0,0,0.46 build/orbit build/portrait 0
build/mfr --size 480x270 --samples 4 build/orbit build/previews 0:180:15
```

## Command line

```text
mfr [options] SCENE OUTPUT FRAME...
mfr --check [options] SCENE FRAME...
```

Put options before `SCENE`. Insert `--` before `SCENE` if either directory name
starts with a dash. Use `mfr --help` to list the available options.

Frame indices run from 0 to 999999. Combine individual numbers with half-open
ranges such as `0:10 15 20:31:5`. Each index can appear once. Output names use
at least four digits, starting with `0000.png` for frame zero.

| Option | Default | Effect |
| --- | --- | --- |
| `--size WxH` | `1280x720` | Up to 8192 pixels per axis and 16,777,216 pixels total |
| `--samples N` | `16` | 1–128 camera samples per pixel per shutter pass |
| `--exposures N` | `1` | 1–16 passes per frame. Use at least two for motion blur |
| `--shutter F` | `0.25` | Shutter duration in frames, from 0 to 1 |
| `--cut N` | none | Start a shot at N. Repeat to mark more cuts |
| `--gate X,Y,S` | `0,0,1` | Shift the view right/down by X/Y and set its width to S, all in sensor widths |
| `--resume` | off | Skip existing decodable PNGs of the requested dimensions |
| `--check` | off | Validate requested inputs and required neighbors without starting Metal or writing images |

A smaller gate width zooms in. X and Y are in the range −16 to 16 and S is
0.001 to 16. Positive X moves the view right, so objects move left in the
picture. Changing the aspect ratio preserves the horizontal field of view.

**Use a fresh output directory when changing the scene or settings.** Resume
checks image data and size only. It cannot tell which scene or settings produced
an image. A damaged image or a size mismatch stops the run. Move the affected
file aside before resuming. Without `--resume`, any collision stops the run.

Output requires a filesystem that supports hard links, such as APFS. Each PNG
uses the process's file creation mask (umask). If two workers publish the same
frame, the first file stays in place. With `--resume`, the other worker checks
it before skipping. Assign disjoint ranges to avoid duplicate work. A forced
exit may leave a `*.png.part.*` file. Remove it only once all writers have stopped.

## Make a scene

Start with the [minimal triangle](docs/scene-format.md#one-triangle) or edit
[the Python orrery](examples/orrery.py). Supply local positions and normals
once, then animate object transforms, materials and the camera. Use a new
mesh key for topology changes. The renderer uses a fixed studio lighting rig,
opaque surfaces and a single glossy bounce. It has no texture loader, skeletal
animation or CPU rendering backend.

## Test

```sh
make test       # parser, scene files, collision handling and camera math
make test-gpu   # real Metal renders, pixel positions, resume and shutter cuts
```

See the [camera decision record](docs/adr/README.md) for the projection checks.

## License

The source, examples and preview are available under the [MIT License](LICENSE).
[libpng](https://www.libpng.org/pub/png/src/libpng-LICENSE.txt) is linked from
the local installation. The repository includes no third-party binaries.
