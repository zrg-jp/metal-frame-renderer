# ADR-20261226-0042 — Parallel sample accumulation for large exposures

- Date: 2026-12-26
- Status: accepted
- Level: 3

## Criteria

Reduce median GPU frame time on the orrery at 960×540 with 96 samples
(studio and night) without a measurable regression at 1920×1080 with 32.
Keep all samples and lighting work. Against fc275c7, require MAE at most
0.5/255, PSNR at least 45 dB and no increase in black or outlier pixels.
Check the full test suite and compare one exposure with multiple exposures
at zero shutter using the same sample sequence.

## Options

One thread per pixel preserves accumulation order. Rotating the first
sample to align AO rays gave less than 1% on all three workloads.
Sharing each pixel across eight lanes needs subgroup shuffles. A whole
SIMD group can reduce the pixel directly, but a single batch of 32
samples did not amortize the extra dispatch and reduction work.
Try full SIMD groups only for at least two complete batches.

## Decision

Use the depth of the dispatch grid as a sample stride. At 64, 96 or 128
samples on a 32-wide pipeline, one 1×1×32 group handles one pixel. The
lanes reduce color, normal and depth together. Only the thread at z=0
updates the exposure history. At other sample counts and execution widths,
the grid has depth one and each thread keeps the original sample order.
The scene format, buffer layout and exposure boundaries stay unchanged.
Parallel addition can change rounding.

## Measurements

On one Apple M3, interleave the two builds against 1481a1b, discard a
warm-up and take the median of five GPU command-buffer durations for the
second frame of a two-frame orrery render. Studio at 960×540 went from
262.5 to 251.9 ms (251.8–251.9), night from 243.4 to 231.1 ms
(230.9–233.1). At 1920×1080, 32 samples, the change from 350.0 to
350.1 ms was within the observed spread (349.6–360.1).
Additional studio checks at 960×540 (three runs) gave 177.7 to 172.0 ms
at 64 samples and 347.8 to 335.5 ms at 128. These observations are
limited to this scene family and device.

For both frames at the three main settings, MAE stayed below 0.0001/255
and PSNR above 91 dB against fc275c7. A diagnostic build found no
non-finite color, normal or depth pixels. Independent review (web Gemini, round 2) found no blocking issues.
