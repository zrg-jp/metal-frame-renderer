<h1 align="center">Metal Frame Renderer</h1>

<!-- ADR-20261220-2329 -->

<p align="center">
  Render animated triangle meshes to numbered PNGs on macOS<br>
  with a Metal compute ray tracer.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-macOS-lightgrey.svg" alt="Platform: macOS">
  <img src="https://img.shields.io/badge/GPU-Metal%20ray%20tracing-8a63d2.svg" alt="GPU: Metal ray tracing">
</p>

<p align="center">
  <a href="#features">Features</a> •
  <a href="#quick-start">Quick start</a> •
  <a href="#command-line">Command line</a> •
  <a href="#make-a-scene">Scenes</a> •
  <a href="#documentation">Documentation</a><br>
  [English]
  [<a href="README.ja.md">日本語</a>]
</p>

![A brass and teal orrery with eight satellites on tilted tracks, rendered by mfr](docs/orrery.png)

## Features

- **One program for every framing.** `mfr` handles landscape, portrait and
  off-center shots. Changing the aspect ratio preserves the horizontal field
  of view.
- **Ray traced on the GPU.** A Metal compute kernel renders soft shadows,
  glossy reflections, depth of field and optional motion blur.
- **Built for sequences.** Select frames with ranges such as `0:180:15`,
  validate inputs with `--check` before committing GPU time, and continue an
  interrupted run with `--resume`. Existing images are never overwritten.
- **Day and night lighting.** The default studio rig suits bright scenes.
  `--lighting night` turns emissive objects into the lamps of a dark scene.
- **A plain scene format.** Scenes are flat binary files. The renderer never
  loads scene-provided code. Write them with the bundled
  [Python writer](examples/scene.py) or from another language.
- **A small build.** One `make` produces one executable with the Metal source
  embedded. The only library to install is libpng.

## Quick start

| Requirement | Notes |
| --- | --- |
| A Mac with a Metal device that supports ray tracing in compute kernels | There is no CPU rendering backend |
| Xcode Command Line Tools | |
| libpng 1.6 with its simplified API, and `pkg-config` | With Homebrew: `brew install libpng pkgconf` |
| Python 3.9+ | For the examples and tests. Standard library only |

From the repository root, run

```sh
make demo
open out/frames/0000.png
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
python3 examples/orrery.py out/orbit --frames 180
build/mfr --check --exposures 3 out/orbit 0:180
build/mfr --size 1280x720 --samples 12 --exposures 3 --shutter 0.35 \
    --resume out/orbit out/movie 0:180
```

If you have FFmpeg with libx264, you can assemble the frames into a movie.

```sh
ffmpeg -n -framerate 30 -i out/movie/%04d.png -frames:v 180 \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart out/orbit.mp4
```

To render a portrait close-up and 12 evenly spaced previews, run

```sh
build/mfr --size 1080x1920 --gate 0,0,0.46 out/orbit out/portrait 0
build/mfr --size 480x270 --samples 4 out/orbit out/previews 0:180:15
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
| `--lighting MODE` | `studio` | `studio` is the fixed rig. `night` lights the scene with its emissive objects. See [Night lighting](#night-lighting) |
| `--resume` | off | Skip existing decodable PNGs of the requested dimensions |
| `--check` | off | Validate requested inputs and required neighbors without starting Metal or writing images |

A smaller gate width zooms in. X and Y are in the range −16 to 16 and S is
0.001 to 16. Positive X moves the view right, so objects move left in the
picture. Changing the aspect ratio preserves the horizontal field of view.

### Output and resume

**Use a fresh output directory when changing the scene or settings.** Resume
checks image data and size only. It cannot tell which scene or settings produced
an image. A damaged image or a size mismatch stops the run. Move the affected
file aside before resuming. Without `--resume`, any collision stops the run.

The examples write scenes, frames and movies to `out/`, apart from the
executable in `build/`. `mfr` never deletes frames, so they stay available for
resuming and re-encoding. Remove a directory such as `out/movie` once you no
longer need it.

Output requires a filesystem that supports hard links, such as APFS. Each PNG
uses the process's file creation mask (umask). If two workers publish the same
frame, the first file stays in place. With `--resume`, the other worker checks
it before skipping. Assign disjoint ranges to avoid duplicate work. A forced
exit may leave a `*.png.part.*` file. Remove it only once all writers have stopped.

### Night lighting

`--lighting night` replaces the studio rig with a dark sky and the objects of
the scene itself. Every object whose emission strength is at least 0.5 is a
lamp. The renderer fits a sphere around its geometry and lights the scene from
that sphere with soft shadows. The lamp's color is its linear albedo times its
emission strength. Up to four lamps are allowed per frame, and a fifth stops
the run (also under `--check`). Objects with a smaller emission glow in their
own color without lighting others. Lamps follow their transforms, so moving
lamps work with motion blur. A lamp looks incandescent: its limb keeps the warm
material color and its center heats up toward cream, and a soft bloom spreads
the bright parts of the image into the surrounding dark. The bloom scales with
the image width, adds tens of milliseconds at 960×540 and runs only in night mode.
Without the option, emission only brightens an object, and the output is the
same as before.

The orrery has a night variant. Its central sphere is the lamp, and the camera
and geometry are the same as by day.

```sh
python3 examples/orrery.py --night out/orbit-night
build/mfr --lighting night --size 960x540 --samples 96 out/orbit-night out/night 0
```

Choose scene materials for the dark: night scenes usually want a ground that
reflects the lamp but little else (the orrery's is mid-gray, lit only by the lamp)
and no self-glow other than the lamps. A lamp of a different shape than a
sphere still lights the scene as a sphere of its bounding size.

## Make a scene

Start with the [minimal triangle](docs/scene-format.md#one-triangle) or edit
[the Python orrery](examples/orrery.py). Supply local positions and normals
once, then animate object transforms, materials and the camera. Use a new
mesh key for topology changes.

## Limitations

- The lighting is a fixed studio rig, or with `--lighting night` the dark
  sky and up to four spherical emissive lamps. Scenes define no other lights.
- Surfaces are opaque, with a single glossy bounce.
- There is no texture loader and no skeletal animation.
- There is no CPU rendering backend. A Metal device with ray tracing support
  is required.

## Documentation

| Document | Contents |
| --- | --- |
| [Scene format](docs/scene-format.md) | The minimal triangle, the binary layout, timing and geometry reuse |
| [仕様書](docs/specification.ja.md) (Japanese) | Run modes, input checks, exposure and cuts, camera, resume rules and exit status |
| [Decision records](docs/adr/README.md) | Design choices for the camera, scene format, specification and CI |
| [日本語の使い方](README.ja.md) | This page in Japanese |

## Test

```sh
make test-core  # C++ settings and motion, Python scene writer, binary layout
make test       # core tests, macOS CLI, PNG resume checks and camera math
make test-gpu   # real Metal renders, pixel positions, resume and shutter cuts
```

[GitHub Actions](.github/workflows/ci.yml) runs `make test` on macOS for pushes
and pull requests. It builds the executable and checks the full 180-frame
orrery sequence without rendering. Run `make test-gpu` on a ray-tracing Mac
to compile the embedded shader and check the rendered images.

The core tests need only a C++17 compiler, Make and Python 3.9+ on macOS or
Linux. With GCC, run `make test-core CXX=g++`.

## License

The source, examples and preview are available under the [MIT License](LICENSE).
[libpng](https://www.libpng.org/pub/png/src/libpng-LICENSE.txt) is linked from
the local installation. The repository includes no third-party binaries.
