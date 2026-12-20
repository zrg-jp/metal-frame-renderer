# Reproducing the offline rendering comparison

[Findings in Japanese](../../../benchmark.ja.md) · [Measurement decision](../../20261220-1837-render-comparison.md)

This is an optional macOS experiment. Nothing here is needed to build or use
MFR. The target is the completed PNG job on one Mac. These adapters are for
the supplied fixtures only. They do not import arbitrary scenes.

## Environment

- Apple M3, 10 GPU cores, 8 CPU cores, 16 GiB unified memory, AC power.
- macOS 27.3 (26C62), arm64, Apple clang 21.0.0, `make` with `-O3`, libpng 1.6.59.
- MFR `95b3389fcef51642a4731ea1a70341876bbd3e1a`, Blender 5.3.1
  (`6dba84d904e6`), CPython 3.13.5. Install the benchmark packages in
  a disposable environment. Blender uses its bundled Python and NumPy.
- The host lacked the LLVM shared library for Mitsuba's CPU JIT. The warning
  appeared during import. The selected variant was `metal_ad_rgb` in every
  Mitsuba job. The runner checks this and Blender's Metal selection in the log.
  No LLVM timings were collected.

## Run from the repository root

Use a new directory under `tmp/`. The scripts require the binaries `blender`
and `/usr/bin/time` (Darwin). Keep Python assertions enabled. Expect hundreds
of fresh processes and several GiB of temporary files. Run one group at a time.

```sh
set -e
d=docs/adr/experiments/20261220-1837
r=tmp/render-comparison
mkdir -p tmp
mkdir "$r" "$r/scratch"
export TMPDIR="$PWD/$r/scratch"
make
make test
make test-gpu
python3 -m venv "$r/venv"
py="$r/venv/bin/python"
"$py" -m pip install --only-binary=:all: mitsuba==3.9.1 drjit==1.5.0 numpy==2.5.5 pillow==13.0.0
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P "$d/prepare.py" -- "$r/input"
for group in main quality controls grid long; do
    "$py" "$d/measure.py" "$r/input" "$r/$group" "$group"
    cp "$r/$group/$group.csv" "$r/"
done
"$py" "$d/probes.py" "$r/input" "$r/main" "$r/probes"
"$py" "$d/analyze.py" --quality "$r/quality" > "$r/errors.csv"
"$py" "$d/analyze.py" --motion "$r/main" > "$r/motion.csv"
"$py" "$d/analyze.py" "$r" > "$r/summary.csv"
mkdir "$r/long/fixed-seed"
"$py" "$d/mitsuba_job.py" "$r/input/orrery" "$r/long/fixed-seed" 640 360 4 0 180 1 --fixed-seed
"$py" "$d/analyze.py" --background "$r/long" > "$r/background.csv"
```

To verify the published statistics from the recorded job times, only the
Python standard library is needed.

```sh
d=docs/adr/experiments/20261220-1837
python3 "$d/analyze.py" "$d/data" | diff -u "$d/data/summary.csv" -
```

## Input contract

The supplied [orrery](../../../../examples/orrery.py) is exported once at 30 fps.
The unindexed stream has 72,960 triangles, 47 objects and 180 states. The
7,004,160-byte mesh and 180 × 6,112-byte states are read directly to build
the other inputs. [inputs.csv](data/inputs.csv) gives the file counts and
total bytes for each representation. Blender receives an uncompressed scene, per-corner normals
and integer frame keys. Mitsuba loads PLYs and JSON with object merging off
to retain the moving geometry. It updates the translated vertex buffers from
the initial positions. Its Python setup and updates are inside the timer.
The camera is static, 53.5 mm on a 36 mm horizontal sensor, f/4. All main
jobs use the same camera poses, no shutter integration and opaque RGBA8 PNG.

Material parameters are mapped to the closest Principled inputs. Blender
and Mitsuba use three disks directed towards the origin, based on the
directions of MFR's three studio lights, and a constant environment.
The illumination, lobe response, tone mapping, sampling sequence, filtering,
denoising and PNG compression are deliberately disclosed differences.
This setup cannot establish equal appearance or equal cost per sample.

| Engine | Settings |
| --- | --- |
| MFR | Metal, one exposure unless specified, built-in lighting, reflection approximation and reconstruction |
| EEVEE | Metal, render TAA samples, optional ray tracing off, Standard view |
| Cycles | Metal GPU only, MetalRT on, four bounces, fixed samples, GPU denoising requested (OpenImageDenoise), persistent data, Standard view |
| Mitsuba | Metal RGB, path integrator with max depth 6, independent sampler, seed = frame, box filter, sRGB conversion, no denoiser |

## Tables and checks

- [main.csv](data/main.csv) records one 640×360 frame and twelve at 8 samples,
  and six 1280×720 frames at 16. Each range starts at 0. The runner also
  renders a two-frame calibration card. [centers.csv](data/centers.csv)
  reports the center of pixels with R more than 70 above both G and B.
  [motion.csv](data/motion.csv) is an additional check of the blue satellite
  in frames 0, 5 and 11 of block 1. In the fixed window [140, 260) × [45, 165),
  count pixels with B − R > 65 and B − G > 45 and average their centers.
- [controls.csv](data/controls.csv) repeats the 12-frame job with Cycles
  denoising off (`raw`), then with one bounce and denoising off (`short`).
  The three MFR jobs use six HD frames with 12×1, 36×1 and 12×3 samples
  respectively. The shutter is 0.35 frames. At frame zero no preceding
  state is available.
- [grid.csv](data/grid.csv) uses 240 identical red spheres and a panning
  camera for 12 frames at 640×360 and 4 samples. Each sphere is built
  at 12 or 48 latitude steps. Blender objects share one mesh. MFR stores
  one copy per object. This supplementary test has no Mitsuba adapter.
- [quality.csv](data/quality.csv) and [errors.csv](data/errors.csv) cover
  frames 0, 60 and 120 at 640×360. RGB byte errors are per frame relative
  to the same engine at 128. Saturation is the fraction of RGB channel
  values equal to 255. A finite reference can contain noise and bias.
- [long.csv](data/long.csv) is one 180-frame preview per engine at 640×360
  and 4 samples. Both this and the quality sweep are single observations.
- [background.csv](data/background.csv) measures the mean absolute RGB byte
  difference from the preceding frame in two 32×32 windows at (16, 312) and
  (592, 312), measured from the top left, before video compression. The last
  column uses a separate, untimed Mitsuba run with seed 0 for every frame.
  The report shows the median and linearly interpolated 10th and 90th
  percentiles of 179 dependent frame pairs per sequence. The metric includes
  lighting changes and does not capture noise that stays fixed on the screen.
- [light.csv](data/light.csv) compares a 32×32 patch (x = 160…191, y = 74…105)
  on a matte wall with an adjacent lamp off and on. The camera and objects
  are fixed, 320×180 at 64 samples. [resume.csv](data/resume.csv) exercises
  old files in disposable directories. The Blender test uses EEVEE
  animation output with overwrite and placeholders off. The Mitsuba
  adapter's collision policy belongs to this script and is excluded.

The clock surrounds `/usr/bin/time -l` and its child, including startup,
scene load, render, PNG writes and teardown. Export and subsequent checks
are outside the clock. The measurements use the peak memory footprint and
maximum RSS counters in bytes as reported by Darwin. Neither counter is an
isolated GPU allocation measurement. Each output must decode, match its
requested dimensions, be opaque and contain red foreground pixels. Each
sequence must contain distinct decoded RGB images. `decoded_sha256` is the
SHA-256 of the concatenated binary SHA-256 digests of those RGB arrays in
frame order. It excludes incidental metadata.

[summary.csv](data/summary.csv) excludes block 0 (warm-up and calibration).
The 12 measured blocks rotate the engine order. The median of the paired
differences is in seconds and the median of the paired ratios divides the
engine time by the indicated baseline, within each block. The third and
tenth sorted observations bound each interval. Coverage for the median is
1 − 2 × (1 + 12 + 66) / 4096 = 96.14% under independent, identically
distributed continuous block results. Timing drift, caching, other processes
and heat can break those assumptions. Intervals describe this session only
and are not simultaneous. `extra_frame` uses (batch − one) / 11 within each
block. It is a marginal estimate that includes writing the PNG. `equal_budget`
compares 12×3 with 36×1. `denser` compares the two grid tessellations.
`cycles_setting` compares each reduced Cycles setting to the four-bounce
denoised setting from the same control block.

The first run used the orrery and calibration exports before the additional
light and grid fixtures were added. A second export matched the original
MFR and Mitsuba inputs byte for byte. Native Blender scene files can contain
metadata, so their serialized bytes were not compared. The [samples](samples/)
retain the measured pixels from the first single-frame block and the light
probes. Text and EXIF chunks containing local file information were removed.
