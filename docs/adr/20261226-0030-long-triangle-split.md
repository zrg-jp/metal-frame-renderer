# ADR-20261226-0030 — Splitting long triangles before building the acceleration structure

- Date: 2026-12-26
- Status: accepted
- Level: 3
- Deciders: AI coding assistant

## Context

Ray tracing dominates GPU time. In the orrery, the primary ray alone costs
about half of a frame. The mesh holds 224 triangles that span more than five
units, the fan of the 58-unit ground disk, and all of them share the disk's
center. Their axis-aligned boxes overlap each other and the orrery, so every
ray that passes near the center has to test many of them.

## Acceptance criteria

- No change to the scene format, the command line or the Metal buffer ABI.
- No image-quality shortcut: same samples, shadows, reflections and
  reconstruction. Per pixel, output may differ from before only by rounding
  (MAE at most 0.5/255, PSNR at least 45 dB, no new black or outlier pixels).
- Shared edges stay closed. Splitting must not open cracks that let rays through.

## Considered options

1. Leave the mesh alone and tune the shader or dispatch. Dispatch shape,
   `force_opacity`, a function constant for the lighting mode and a packed
   position buffer were all measured and changed nothing beyond noise.
2. Ask scene writers to tessellate large surfaces. This pushes a renderer
   concern into every writer and does not help existing scenes.
3. Split long triangles in the renderer when a mesh is loaded.

## Decision

Option 3. `refine_long_triangles()` splits any triangle whose longest edge is
over a limit at that edge's midpoint, repeatedly. The limit is the larger of
1/160 of the mesh diagonal and 16 times the median longest edge, so a mesh of
evenly sized triangles is not touched. Only an edge's length decides whether
it is split, and midpoints are symmetric in their endpoints, so two triangles
that share an edge split it at the same point. Positions and normals
interpolate linearly; the pose kernel normalizes normals as before. If the
result would be more than eight times larger, the original mesh is used.
Lamp bounds still come from the original mesh.

## Verification

Apple M3, GPU time of the second frame (pose, acceleration structure build,
trace and reconstruction), median of 5 runs interleaved with a build of the
original commit (fc275c7). Together with the
earlier `PreferFastIntersection` change (about 7 %), the orrery at 960×540 and 96
samples went from 547 ms to 262 ms (day) and from 518 ms to 244 ms (night), and
1920×1080 at 32 samples from 732 ms to 348 ms. Against the original output
the largest per-pixel difference is 6/255, MAE is below 0.0001 and PSNR is above 91 dB.
`make test`, `make test-gpu` and the new `refinement` core test pass. This is one
scene family on one GPU. A scene with long, strongly curved triangles would shade them
slightly differently, because normals are normalized at the midpoints.

Threshold tuning (Relay round 3): the first cut used 1/64 and 32 times. Sweeping the
diagonal divisor on the orrery (day 960, n=7, interleaved against the 1/64 build) gave
1/128 -6 %, 1/144 -10 %, 1/152 to 1/168 -11 %, 1/192 -7 % in GPU time. The extra gain
at 1/144 and finer comes from the 672 triangles with a longest edge of about 1.2; the
limit is flat across 1/152 to 1/168, so 1/160 was chosen. Beyond that the triangle count
grows (293k at 1/160, 358k at 1/176) and the time rises again. With 1/160 the orrery
runs at 224 ms (day 960), 206 ms (night 960) and 310 ms (day 1080), 11 % to 12 % under
the 1/64 build, with the same image gate. The best divisor depends on the scene, so this is
an empirical value for the orrery family only.

Independent review (web Gemini, round 2) found no blocking issues; the two minor findings (an unused variable and the 8x bound not counting unprocessed input triangles) were fixed.
