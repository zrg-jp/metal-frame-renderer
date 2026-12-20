# ADR-20261220-1837 — Measuring offline frame renderers

- Date: 2026-12-20
- Status: accepted
- Level: 3
- Deciders: AI coding assistant

## Context

A numbered PNG can come from a stand-alone tracer, a path tracer or a
rasterizer. Their definitions of a sample, lighting and reconstruction differ.
The question is which jobs suit this renderer on one Mac.

## Decision drivers

Compare completed jobs and separate startup cost from sustained work. Make the
shared scene, differences in appearance and uncertainty auditable. Keep tools
used for measurement optional and independent of the renderer build.

## Acceptance criteria

Use the orrery, identical triangles, rigid poses, projection, frame IDs and
PNG dimensions. Check projection on a separate known target. Decode every timed
output and verify counts, dimensions, opacity and motion. Report:

- total elapsed seconds including startup, scene load, PNG writing and exit;
  measure a single frame and a batch at 640×360, 8 samples, plus a 1280×720
  batch at 16 on the GPU paths. Also inspect peak process memory and output bytes.
- For the main comparison warm up once and repeat 12 paired blocks, rotating
  execution order. Report medians, paired differences and ratios with
  distribution-free median intervals (order statistics 3 and 10, approximately
  96.1% under independent, identically distributed continuous block results).
- Inspect each engine's own convergence to 128 samples on fixed frames using
  RGB byte RMSE. Check the cost of motion blur and the handling of old PNGs.
  Keep CPU-only comparisons separate. Record unavailable modes and any failures.

### Additional checks planned before the respective runs

The first scene has mostly unique geometry. Add a separate 240-sphere camera
pan at two triangulations (12 and 48 latitude steps) to examine input bytes
and time when a mesh can be shared. Use the same 12-block estimator for MFR,
EEVEE and Cycles. Contrast Cycles with denoising off and with one bounce.
For motion blur, compare three passes of 12 against both 12 and 36 samples
in one pass. Test illumination on a matte patch next to an emissive panel and
inspect a single full 180-frame preview per engine. These checks supplement
the main timing conditions without replacing any of them.

## Considered options

1. Use time to the first image alone.
2. Time batches too, with native inputs prepared ahead of time, and examine
   convergence separately. Use a portable scene adapter only where needed.

## Comparison

[Protocol and data](experiments/20261220-1837/) on one Apple M3. The time
ratios below use paired observations, with MFR as the denominator. The
single image is frame zero of the 12-frame job.

| Method | 640×360, one PNG | 640×360, twelve PNGs |
| --- | ---: | ---: |
| MFR, median seconds | 0.094 | 0.520 |
| EEVEE / MFR | 11.16 | 4.97 |
| Cycles / MFR | 19.23 | 10.17 |
| Mitsuba / MFR | 5.22 | 3.53 |

The ratios changed with batch size. At 1280×720 with 16 samples and six
frames, EEVEE took less time than Mitsuba in the median. Their order was
reversed at 640×360 with eight samples. The four engines placed the test
card within one pixel of both expected centers. All timed jobs passed the
PNG checks. The wall beside an emissive panel changed in two of the four
setups, demonstrating a material difference in the work performed.

## Decision

Report both single-image and batch times, together with the separate
within-engine image comparisons. Retain the raw paired observations.
The single-image result alone overstated the relative gap on a sequence.

## Trade-offs

One image is cheap to test and measures the wait for a preview. It includes
process startup and only one scene evaluation. Batches amortize startup and
expose frame-to-frame work but require correct animation transfer, additional
checks and substantial temporary storage. Neither comparison establishes
which engine reaches a particular artistic target first.

## Consequences

Keep this benchmark optional. Report the scene, backend, image processing
and uncertainty with the times. Revisit with new scenes, hardware, renderer
settings or a change to the lighting model.

## Related decisions

ADR-20261220-0514
