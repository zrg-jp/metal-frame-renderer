# Gate experiment

Run `make test` and `make test-gpu` at the repository root. The final step of
`make test` runs [gate.py](gate.py), which contains all projection inputs.
It compares a fixed 16:9 view and an explicit window with the requested
center and four corners, in sensor-width units. It approximates single
precision with round trips through a binary32 value. This part tests a
numerical model. The GPU tests measure a rendered red square's position
in the resulting images, with a one-pixel tolerance.

The reference run used macOS 27.3 on Apple silicon, Apple Clang 21,
Python 3.15 and libpng 1.6.59. To check the full output dimensions on
the supplied scene, start with fresh output directories and run

```sh
python3 examples/orrery.py build/scene
build/mfr --size 640x360 --samples 1 --gate 0,0,1 build/scene build/wide 0
build/mfr --size 360x640 --samples 1 --gate 0.12,-0.07,0.78 build/scene build/tall 0
file build/wide/0000.png build/tall/0000.png
```

For the compatibility check, use the example sequence in the main README.
The development run also checked an existing animation stream. Its source
assets are outside this distribution.
