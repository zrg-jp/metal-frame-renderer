# Writing a scene

A scene directory contains one or more mesh files and numbered state files.
The renderer reads flat binary data. It never loads scene-provided code.
You can use the small [Python writer](../examples/scene.py) or implement the
layout below in another language.

## One triangle

Run this from the repository root after `make`. The three points share a normal
facing the camera. The default pose leaves the triangle at the origin.

```sh
PYTHONPATH=examples python3 - <<'PY'
from scene import Scene, look_at, material

scene = Scene("flag")
points = [(-1, 0, -.6), (1, 0, -.6), (0, 0, .6)]
scene.add([(p, (0, -1, 0)) for p in points], material("FC5422"))
scene.save("out/triangle", lambda t: look_at((0, -4, 0), (0, 0, 0)))
PY
build/mfr --check out/triangle 0
build/mfr out/triangle out/triangle-out 0
```

For animation, pass a function of time in seconds as the third argument to
`scene.add`. For instance, `lambda t: pose((t, 0, 0))` moves one unit per
second along X. Import `pose` from `scene` and set `count` and `fps` in
`scene.save`. Its camera callback receives the same time. The writer accepts
identical repeat exports and refuses to overwrite changed files.

## Binary layout

All numeric fields use little-endian IEEE 754 binary32. Each row is four floats
(16 bytes). Use a right-handed coordinate system with Z up. One world unit
represents a meter for the aperture calculation. All components must be finite
with absolute value at most 10,000,000. Use regular files, with no symlinks for
the mesh or state files.

### Geometry · `<key>.mesh`

Store consecutive triples of vertices, without a header or an index buffer.
Each triangle occupies 96 bytes. A mesh holds at least one complete triangle
and at most 512 MiB of data.

| Vertex offset | Row |
| --- | --- |
| 0 | Local X, Y, Z, zero-based object index encoded as an exact float |
| 16 | Local normal X, Y, Z, zero |

All three vertices must reference the same object. The squared length of
each normal's XYZ vector must be at least `1e-12`.
The renderer shades both sides and flips the interpolated normal toward the ray.

### Frame · `0000.state` and up

Pad the decimal frame index to at least four digits. A state file contains
a 96-byte header and at least one 128-byte object record, up to 16 MiB total.

| Header offset | Contents |
| --- | --- |
| 0 | 32 bytes. ASCII mesh key matching `[A-Za-z0-9_-]{1,31}` followed by NUL padding |
| 32 | Camera position X, Y, Z, focal length in millimeters |
| 48 | Right axis X, Y, Z, sensor width in millimeters |
| 64 | Up axis X, Y, Z, focus distance in world units |
| 80 | Back axis X, Y, Z, f-number (0 for a pinhole) |

The camera looks along negative back. Supply orthonormal axes with
`right × up = back`. The Python `look_at` helper uses world Z to determine
up, so choose a viewing direction other than straight up or down.
Focal length, sensor width, focus distance and a nonzero f-number must each
exceed 0.00001.

| Object offset | Contents |
| --- | --- |
| 0, 16, 32 | Three rows of the local-to-world 3×4 matrix, translation in the fourth column |
| 48, 64, 80 | Three rows of its inverse-transpose linear transform for normals, padded with zero |
| 96 | Linear RGB reflectance and roughness |
| 112 | Metallic weight, coat weight, emission strength, reserved (write 1) |

Use roughness, metallic and coat values between 0 and 1 and a nonnegative
emission strength. Studio lighting only brightens an object by its emission.
With `--lighting night`, an object whose emission strength is at least 0.5
is also a lamp, up to four per frame (see
[Night lighting](../README.md#night-lighting)). The Python writer converts six-digit sRGB colors to linear
RGB. Its pose helper assumes a rigid rotation, so it can reuse that rotation
for normals. For nonuniform scaling supply the correct normal matrix in a
custom writer.

## Timing and geometry reuse

Keep an object's index stable for the lifetime of the mesh. The renderer
reuses geometry while the key stays the same. Change keys when vertex data,
topology or object assignments change. Keep scene files unchanged during a run.

Multiple exposures sample evenly spaced midpoints in a shutter interval
centered on the frame. A single exposure or a zero shutter duration uses
only the center state. Otherwise, camera and transform rows interpolate
linearly toward the adjacent numbered states, including those outside the
requested output range. If either state uses a pinhole, the center frame's
f-number is retained. Materials always come from the center frame.
A missing neighbor, changed key, changed object count or explicit cut holds
the center pose on that side. A malformed neighbor stops the run if read,
even if its key differs. Use `--cut` for jumps and visibility changes.

Linear interpolation can shrink a rapidly rotating object. Use closer keyframes
or a shorter shutter for fast motion. The studio lighting, the night sky and the 155-unit
primary ray limit suit scenes a few units across, like the example.

[Back to the command line](../README.md#command-line)
