# ADR-20261225-1845 — Night lighting from emissive scene objects

- Date: 2026-12-25
- Status: accepted
- Level: 3
- Deciders: AI coding assistant

## Context

The renderer has one fixed studio rig. A night shot, such as the orrery with
its central sphere glowing, cannot be made by changing materials alone. The
emission strength only brightens an object, so nothing else in the scene is lit
by it. A scene must stay data only, and the default output must not change.

## Acceptance criteria

- Without the new option every output is byte-identical to the previous
  version, on the same machine and settings.
- With the option, a dark sky replaces the background, emissive objects light
  their surroundings with soft shadows and warm tinted light, and the image
  has no new noise beyond the existing grain.
- `--check` rejects scenes the night mode cannot light, before any GPU work.
- The scene format, the Metal buffer ABI of the existing buffers and the
  command line `mfr [options] SCENE OUTPUT FRAME...` do not change.

## Considered options

1. Make lamps a new record in the scene format. This is the most general,
   but it breaks the fixed 128-byte object layout and every existing writer.
2. Add a `--lighting night` mode in which existing emissive objects are the
   lamps. The scene format and writers stay as they are, and a scene opts in
   through a materials choice (emission of at least 0.5).
3. Keep the night shader out of the repository and swap it in for a build. This
   leaves the documented command unable to reproduce the image.

## Decision

Option 2. `--lighting studio|night` (default `studio`) selects the mode. In
night mode each object with emission of at least 0.5 and some geometry is a
spherical lamp: the bounding sphere of its vertices, posed by its transform,
radiating its linear albedo times its emission. At most four lamps are allowed
per frame, because each costs one shadow ray per sample. A fifth lamp is an
error, also under `--check`. The studio code path is untouched. A separate
uniform buffer carries the lamps, and `info.x` selects the path.

The bounding sphere is an approximation for non-spherical emitters. Treating
only strong emitters as lamps keeps weak glows (such as the studio orrery's
0.09 satellite) from lighting the scene.

## Verification

On an Apple M3, `make test` (2 core tests and 24 input tests) and
`make test-gpu` (7 rendering tests, including a night frame with no lamp, a hollow ring lamp and rejection of a fifth lamp before any GPU work) pass. Studio output of the orrery was
compared byte for byte with a build of the commit before this change in three
configurations: 960×540 at 96 samples, 320×180 with three exposures and a full
shutter, and 180×320 with a shifted gate. All were identical, with and without
an explicit `--lighting studio`. Two renders of the night frame at 960×540 and
96 samples have the same SHA-256 `8703cc6a…9c61a7` (511,825 bytes). The night image shows a dark
blue sky, a warm lamp and a warm lit dial, from the same camera as the day
image. A ring-shaped lamp, whose bounding sphere contains the surfaces it lights,
renders without black or non-finite pixels. This is one scene family on one GPU
and says nothing about other hardware.

Two rounds of independent review passed; the findings of the first round were fixed and the second raised only this status and verification-figure update.
