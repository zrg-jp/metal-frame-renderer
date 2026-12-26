"""Checks for the scene format, command line, camera and file publication."""
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "build/mfr"
CORE_PROGRAM = ROOT / "build/test-core"
sys.path.insert(0, str(ROOT / "examples"))
from scene import Scene, look_at, material, pose
from orrery import ring, sphere


def card():
    # A red square at the origin, facing a camera on the negative Y axis.
    points = [(-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1)]
    return [((x * .2, 0, z * .2), (0, -1, 0)) for x, z in points]


def camera(t):
    return look_at((0, -4, 0), (0, 0, 0), 36, 36)


class Fixture(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "tmp"
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.output = self.path / "frames"
        self.scene = Scene("card")
        self.scene.add(card(), material("F71008", .7), lambda t: pose((t * 15, 0, 0)))
        self.scene.save(self.path, camera, count=3)
        self.first = self.path / "0000.state"
        self.mesh = self.path / "card.mesh"

    def invoke(self, *args, error=None, mask=-1):
        process = subprocess.run([PROGRAM, *map(str, args)], text=True,
                                 capture_output=True, timeout=60, cwd=self.path, umask=mask)
        self.assertEqual(process.returncode, 1 if error else 0, process.stderr)
        if error:
            self.assertIn(error, process.stderr)
        return process.stdout

    def check(self, *frames, options=(), error=None):
        return self.invoke("--check", *options, self.path, *frames, error=error)


class Core(Fixture):
    def test_settings_motion_and_neighbors(self):
        result = subprocess.run([CORE_PROGRAM, self.path], text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_writer_layout(self):
        # Check the published rows independently of the C++ reader.
        scene = Scene("Flag_2-A")
        points = [(0, 0, 0), (1, 0, 0), (0, 0, 1)]
        vertices = [(p, (0, -1, 0)) for p in points]
        rotation = ((0, -1, 0), (1, 0, 0), (0, 0, 1))
        scene.add(vertices, material("FF0000", .5, .25, .75, 2),
                  lambda t: pose((t, 2, 3), rotation))
        scene.add(vertices, material("0000FF", 1, 0, 0), lambda t: pose((-t, 0, 0)))
        scene.save(self.path / "flag", lambda t: look_at((t, -4, 0), (t, 0, 0), 40, 32, 2),
                   count=2, fps=2)
        mesh = (self.path / "flag/Flag_2-A.mesh").read_bytes()
        self.assertEqual(mesh, b"".join(struct.pack("<8f", *p, index, 0, -1, 0, 0)
                                        for index in (0, 1) for p in points))
        state = (self.path / "flag/0001.state").read_bytes()
        self.assertEqual(len(state), 96 + 2 * 128)
        self.assertEqual(state[:32], b"Flag_2-A".ljust(32, b"\0"))
        self.assertEqual(struct.unpack("<16f", state[32:96]),
                         (.5, -4, 0, 40, 1, 0, 0, 32, 0, 0, 1, 4, 0, -1, 0, 2))
        self.assertEqual(struct.unpack("<12f", state[96:144]),
                         (0, -1, 0, .5, 1, 0, 0, 2, 0, 0, 1, 3))
        self.assertEqual(struct.unpack("<12f", state[144:192]),
                         (0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0))
        self.assertEqual(struct.unpack("<8f", state[192:224]), (1, 0, 0, .5, .25, .75, 2, 1))
        self.assertEqual(struct.unpack("<4f", state[224:240]), (1, 0, 0, -.5))
        self.assertEqual(struct.unpack("<8f", state[320:]), (0, 0, 1, 1, 0, 0, 0, 1))


class Inputs(Fixture):
    def test_orrery_sequence(self):
        scene = self.path / "orbit"
        subprocess.run([sys.executable, ROOT / "examples/orrery.py", scene, "--frames", "180"],
                       check=True, timeout=60)
        result = self.invoke("--check", "--exposures", 3, scene, "0:180")
        self.assertEqual(len(list(scene.glob("*.mesh"))), 1)
        self.assertEqual(len(list(scene.glob("*.state"))), 180)
        self.assertEqual([line.split()[:2] for line in result.splitlines()],
                         [["valid", f"{n:04d}"] for n in range(180)])
        self.assertFalse(list(self.path.rglob("*.png")))

    def test_night_orrery(self):
        scene = self.path / "night"
        subprocess.run([sys.executable, ROOT / "examples/orrery.py", "--night", scene, "--frames", "180"],
                       check=True, timeout=60)
        result = self.invoke("--check", "--lighting", "night", "--exposures", 3, scene, "0:180")
        self.assertEqual(len(result.splitlines()), 180)

    def test_selection(self):
        self.assertIn("START:STOP", self.invoke("--help"))
        result = self.check("0:3:2", 1, options=("--exposures", 3))
        self.assertEqual([s.split()[1] for s in result.splitlines()], ["0000", "0002", "0001"])
        self.assertFalse(self.output.exists())
        self.check(0, "0:3", error="duplicate")
        self.check("3:1", error="increasing")
        self.check("0:3:0", error="integer")
        self.check(3, error="cannot open")

    def test_frame_ranges(self):
        # Place the stop just before, on and just after a stride boundary.
        # Python range supplies the half-open reference at both frame limits.
        data = self.first.read_bytes()
        for base in (0, 999991):
            for n in range(base, base + 9):
                (self.path / f"{n:04d}.state").write_bytes(data)
            for step in (1, 2, 3, 4):
                for delta in (-1, 0, 1):
                    stop = base + 2 * step + delta
                    with self.subTest(base=base, stop=stop, step=step):
                        result = self.check(f"{base}:{stop}:{step}")
                        self.assertEqual([s.split()[1] for s in result.splitlines()],
                                         [f"{n:04d}" for n in range(base, stop, step)])
        self.check(999998, 999999)
        self.check(-1, error="integer")
        self.check(1000000, error="integer")
        self.check("999999:1000001", error="integer")
        self.check("0:6:2", "1:5:3", error="duplicate")

    def test_option_limits(self):
        for flag, pattern, low, high, step in [
            ("--samples", "{}", 1, 128, 1),
            ("--exposures", "{}", 1, 16, 1),
            ("--cut", "{}", 0, 999999, 1),
            ("--size", "{}x1", 1, 8192, 1),
            ("--size", "1x{}", 1, 8192, 1),
            ("--shutter", "{}", 0, 1, .001),
            ("--gate", "{},0,1", -16, 16, .001),
            ("--gate", "0,{},1", -16, 16, .001),
            ("--gate", "0,0,{}", .001, 16, .0001),
        ]:
            for bound in (low, high):
                for value in (bound - step, bound, bound + step):
                    args = (flag, pattern.format(value))
                    with self.subTest(args=args):
                        self.check(0, options=args, error=None if low <= value <= high else "invalid")
        for height in (4095, 4096, 4097):
            with self.subTest(height=height):
                self.check(0, options=("--size", f"4096x{height}"),
                           error="too many pixels" if height > 4096 else None)

    def test_options(self):
        for args, message in [
            (("--resume",), "cannot combine"), (("--unknown",), "unknown option"),
            (("--size", "8192x8192"), "too many pixels"), (("--samples", "0"), "integer"),
            (("--shutter", "nan"), "number"), (("--exposures", "17"), "integer"),
            (("--gate", "1,0,0"), "number"), (("--gate", "1:0"), "expected"),
        ]:
            with self.subTest(args=args):
                self.check(0, options=args, error=message)

    def test_lighting_option(self):
        self.check(0, options=("--lighting", "studio"))
        self.check(0, options=("--lighting", "night"))
        for mode in ("Night", "", "day"):
            with self.subTest(mode=mode):
                self.check(0, options=("--lighting", mode), error="invalid lighting")
        self.invoke("--check", "--lighting", error="missing value")
        self.assertIn("--lighting", self.invoke("--help"))

    def test_night_lamp_limit(self):
        # Emission of at least 0.5 makes an object a lamp. Studio lighting ignores it.
        for count, valid in ((4, True), (5, False)):
            scene = Scene("lamps")
            for i in range(count):
                scene.add(card(), material("FFC080", .3, 0, 0, 1), lambda t, i=i: pose((i, 0, 0)))
            path = self.path / f"lamps{count}"
            scene.save(path, camera)
            for night in (True, False):
                with self.subTest(count=count, night=night):
                    args = ["--check", *(("--lighting", "night") if night else ()), path, 0]
                    process = subprocess.run([PROGRAM, *map(str, args)], text=True,
                                             capture_output=True, timeout=60)
                    ok = valid or not night
                    self.assertEqual(process.returncode, 0 if ok else 1, process.stderr)
                    if not ok:
                        self.assertIn("at most 4 lamps", process.stderr)
            if not valid:
                # A real render rejects the scene before it starts the GPU or makes the output.
                out = self.path / f"lamps{count}-out"
                process = subprocess.run([PROGRAM, "--lighting", "night", path, out, "0"],
                                         text=True, capture_output=True, timeout=60)
                self.assertEqual(process.returncode, 1, process.stderr)
                self.assertIn("at most 4 lamps", process.stderr)
                self.assertFalse(out.exists())

    def test_option_order_and_literal_paths(self):
        self.assertIn("START:STOP", self.invoke("--size", "80x60", "--help", "scene"))
        self.invoke(self.path, "--check", 0, error="options before")
        self.assertFalse((self.path / "--check").exists())
        self.invoke(self.path, "", 0, error="empty path")
        self.scene.save(self.path / "-scene", camera)
        self.assertIn("valid 0000", self.invoke("--check", "--", "-scene", 0))

    def test_state_fields(self):
        data = self.first.read_bytes()
        for offset, change, message in [
            (0, b"../x", "mesh name"), (0, b"x"*32, "terminated"),
            (44, bytes(4), "lens"), (48, bytes(12), "camera axes"),
            (80, struct.pack("<3f", 0, 1, 0), "camera basis"),
            (96, struct.pack("<f", float("inf")), "non-finite"),
            (204, struct.pack("<f", 2), "material"),
        ]:
            with self.subTest(offset=offset):
                self.first.write_bytes(data[:offset] + change + data[offset+len(change):])
                self.check(0, error=message)
        self.first.write_bytes(data[:-1])
        self.check(0, error="size")

    def test_lens_limits(self):
        # The file stores binary32. Step one representable value either side.
        threshold, = struct.unpack("<I", struct.pack("<f", .00001))
        data = self.first.read_bytes()
        for offset in (44, 60, 76, 92):
            for delta in (-1, 0, 1):
                with self.subTest(offset=offset, delta=delta):
                    changed = bytearray(data)
                    struct.pack_into("<I", changed, offset, threshold + delta)
                    self.first.write_bytes(changed)
                    self.check(0, error="lens" if delta <= 0 else None)
        self.first.write_bytes(data)
        self.check(0)  # Zero is a valid pinhole f-number.

    def test_scene_value_limits(self):
        data = bytearray(self.first.read_bytes())
        # The translation can have either sign. Binary32 spacing here is one.
        for sign in (-1, 1):
            for magnitude in (9999999, 10000000, 10000001):
                with self.subTest(translation=sign * magnitude):
                    struct.pack_into("<f", data, 96 + 12, sign * magnitude)
                    self.first.write_bytes(data)
                    self.check(0, error="out-of-range" if magnitude > 10000000 else None)

    def test_material_limits(self):
        original = self.first.read_bytes()
        for field, offset in [("roughness", 108), ("metal", 112), ("coat", 116), ("emission", 120)]:
            for value in (-.01, 0, .01, .99, 1, 1.01):
                with self.subTest(field=field, value=value):
                    data = bytearray(original)
                    struct.pack_into("<f", data, 96 + offset, value)
                    self.first.write_bytes(data)
                    valid = value >= 0 and (field == "emission" or value <= 1)
                    self.check(0, error=None if valid else "material")

    def test_record_sizes(self):
        for path, header, size in [(self.mesh, 0, 96), (self.first, 96, 96 + 128)]:
            data = path.read_bytes()
            for length in (header, size - 1, size, size + 1):
                with self.subTest(file=path.name, length=length):
                    path.write_bytes((data + b"\0")[:length])
                    self.check(0, error=None if length == size else "size")
            path.write_bytes(data)

    def test_geometry(self):
        data = self.mesh.read_bytes()
        for value in (-1, .5, 1, 100):
            self.mesh.write_bytes(data[:12] + struct.pack("<f", value) + data[16:])
            self.check(0, error="object index")
        self.mesh.write_bytes(data[:16] + bytes(12) + data[28:])
        self.check(0, error="normal")
        self.mesh.write_bytes(data[:-32])
        self.check(0, error="size")

    def test_mesh_key_change(self):
        state = self.path / "0001.state"
        body = state.read_bytes()[32:]
        for length in (0, 1, 2, 30, 31, 32):
            with self.subTest(length=length):
                key = "B" * length
                state.write_bytes(key.encode("ascii").ljust(32, b"\0") + body)
                if length in (0, 32):
                    self.check(0, 1, error="terminated")
                    continue
                # A previous frame's cached mesh cannot satisfy a new key.
                self.check(0, 1, error="cannot open")
                (self.path / f"{key}.mesh").write_bytes(self.mesh.read_bytes())
                result = self.check("0:3")
                self.assertEqual([s.split()[2] for s in result.splitlines()], ["card", key, "card"])

    def test_cached_geometry_requires_enough_objects(self):
        # The same mesh can be reused across many states. Check each table length.
        state = self.first.read_bytes()
        self.first.write_bytes(state + state[96:])
        data = bytearray(self.mesh.read_bytes())
        for i in range(12, len(data), 32):
            struct.pack_into("<f", data, i, 1)
        self.mesh.write_bytes(data)
        self.check(0, 1, error="too few objects")
        struct.pack_into("<f", data, 12, 0)
        self.mesh.write_bytes(data)
        self.check(0, error="object index")

    def test_cut_stops_neighbor_reads(self):
        (self.path / "0001.state").write_bytes(b"short")
        self.check(0, options=("--exposures", 2), error="size")
        self.check(0, 2, options=("--exposures", 2, "--cut", 1, "--cut", 2))
        self.check(0, options=("--exposures", 2, "--shutter", 0))

    def test_neighbor_on_each_side_of_cut(self):
        # Each cut protects just one side of frame 1, even when it is the
        # only requested frame. A missing state is distinct from a bad one.
        for neighbor, cut, opposite in [(0, 1, 2), (2, 2, 1)]:
            path = self.path / f"{neighbor:04d}.state"
            original = path.read_bytes()
            with self.subTest(neighbor=neighbor):
                path.unlink()
                self.check(1, options=("--exposures", 2))
                path.write_bytes(b"short")
                self.check(1, options=("--exposures", 1))
                self.check(1, options=("--exposures", 2, "--cut", cut))
                self.check(1, options=("--exposures", 2, "--cut", opposite), error="size")
            path.write_bytes(original)

    def test_export_and_links(self):
        self.scene.save(self.path, camera, count=3)
        other = self.path / "other"
        self.mesh.rename(other)
        self.mesh.symlink_to(other)
        self.check(0, error="cannot open")
        with self.assertRaises(ValueError):
            self.scene.save(self.path, camera)

    def test_state_symlink_is_not_a_missing_neighbor(self):
        other = self.first.rename(self.path / "real.state")
        self.first.symlink_to(other)
        self.check(0, error="cannot open")
        self.check(1, options=("--exposures", 2), error="cannot open")
        self.check(1, options=("--exposures", 2, "--cut", 1))

    def test_incomplete_object_leaves_export_intact(self):
        with self.assertRaises(ValueError):
            self.scene.add(card()[:2], material("10D0FF"))
        self.scene.save(self.path, camera)
        with self.assertRaises(FileExistsError):
            self.scene.save(self.path, lambda t: look_at((1, -4, 0), (0, 0, 0)))
        self.check(0)

    def test_collision(self):
        self.output.mkdir()
        dest = self.output / "0000.png"
        dest.write_bytes(b"keep me")
        self.invoke(self.path, self.output, 0, error="refusing")
        self.invoke("--resume", self.path, self.output, 0, error="invalid image")
        self.assertEqual(dest.read_bytes(), b"keep me")
        (self.output / "0001.png").symlink_to(dest)
        self.invoke("--resume", self.path, self.output, 1, error="refusing")

    def test_resume_decodes_existing_pixels(self):
        # Build a 2x1 RGBA PNG independently of the renderer and libpng.
        def chunk(kind, data):
            return (struct.pack(">I", len(data)) + kind + data +
                    struct.pack(">I", zlib.crc32(kind + data)))

        header = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0))
        end = chunk(b"IEND", b"")
        png = header + chunk(b"IDAT", zlib.compress(b"\0" + b"\xff" * 8)) + end
        self.output.mkdir()
        dest = self.output / "0000.png"
        dest.write_bytes(png)
        args = (self.path, self.output, 0)
        self.assertEqual(self.invoke("--resume", "--size", "2x1", *args), "skip 0000\n")
        self.invoke("--size", "2x1", *args, error="refusing")
        for size in ("1x1", "2x2"):
            self.invoke("--resume", "--size", size, *args, error="dimensions")
        self.assertEqual(dest.read_bytes(), png)

        damaged = header + chunk(b"IDAT", b"broken stream") + end
        dest.write_bytes(damaged)
        self.invoke("--resume", "--size", "2x1", *args, error="damaged image")
        self.assertEqual(dest.read_bytes(), damaged)
        self.assertEqual(list(self.output.iterdir()), [dest])


def pixels(path, width, height):
    """Independently decode the small non-interlaced RGBA8 fixtures."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("bad PNG signature")
    pos = 8
    packed = bytearray()
    while pos < len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        if kind == b"IHDR":
            header = struct.unpack_from(">IIBBBBB", data, pos+8)
            if header != (width, height, 8, 6, 0, 0, 0):
                raise ValueError("unexpected PNG header")
        if kind == b"IDAT":
            packed.extend(data[pos+8:pos+8+size])
        pos += size + 12
    data = zlib.decompress(packed)
    stride = 4 * width + 1
    if len(data) != height * stride:
        raise ValueError("wrong row count")
    prev = bytes(stride-1)
    for i in range(0, len(data), stride):
        mode, row = data[i], bytearray(data[i+1:i+stride])
        if mode:
            # Left, up, average and Paeth filters operate on bytes.
            for k, up in enumerate(prev):
                left = row[k-4] if k >= 4 else 0
                corner = prev[k-4] if k >= 4 else 0
                p = left + up - corner
                paeth = min((left, up, corner), key=lambda c: abs(c - p))
                delta = (0, left, up, (left+up)//2, paeth)[mode]
                row[k] = (row[k] + delta) & 255
        yield from struct.iter_unpack("4B", row)
        prev = row


class Rendering(Fixture):
    def centroid(self, name, width, height):
        points = []
        for i, (r, g, b, a) in enumerate(pixels(self.output / name, width, height)):
            self.assertEqual(a, 255)
            if r > g + 80 and r > b + 80:
                points.append((i % width + .5, i // width + .5))
        self.assertGreater(len(points), 20)
        return tuple(sum(values) / len(points) for values in zip(*points))

    def test_projection_and_resume(self):
        args = ("--size", "160x90", "--samples", 8, self.path, self.output, "0:2")
        self.invoke(*args, mask=0o027)
        self.assertEqual((self.output / "0000.png").stat().st_mode & 0o777, 0o640)
        for i, expected in enumerate((80, 100)):
            x, y = self.centroid(f"{i:04d}.png", 160, 90)
            self.assertAlmostEqual(x, expected, delta=1)
            self.assertAlmostEqual(y, 45, delta=1)
        self.assertEqual(self.invoke("--resume", *args), "skip 0000\nskip 0001\n")
        self.invoke("--resume", "--size", "20x20", self.path, self.output, 0,
                    error="dimensions")
        dest = self.output / "0000.png"
        damaged = dest.read_bytes()[:dest.stat().st_size // 2]
        dest.write_bytes(damaged)
        self.invoke("--resume", *args, error="damaged image")
        self.assertEqual(dest.read_bytes(), damaged)
        self.assertFalse(list(self.output.glob("*.part.*")))

    def test_shifted_portrait(self):
        self.invoke("--size", "90x160", "--gate", "0.12,-0.07,0.78", "--samples", 12,
                    self.path, self.output, 0)
        x, y = self.centroid("0000.png", 90, 160)
        self.assertAlmostEqual(x, 45 - .12 * 90 / .78, delta=1)
        self.assertAlmostEqual(y, 80 + .07 * 90 / .78, delta=1)

    def test_night_lighting(self):
        # The orrery is the same scene by day and by night. Only materials differ.
        for name, flag in (("day", ()), ("night", ("--night",))):
            subprocess.run([sys.executable, ROOT / "examples/orrery.py", *flag, self.path / name],
                           check=True, timeout=60)
        size = ("--size", "192x108", "--samples", 24)
        self.invoke(*size, self.path / "day", self.path / "default", 0)
        self.invoke(*size, "--lighting", "studio", self.path / "day", self.path / "studio", 0)
        self.invoke(*size, "--lighting", "night", self.path / "night", self.path / "dark", 0)
        default, studio = [(self.path / d / "0000.png").read_bytes() for d in ("default", "studio")]
        self.assertEqual(default, studio)  # Studio lighting is the unchanged default.

        def image(name):
            return list(pixels(self.path / name / "0000.png", 192, 108))

        def mean(rows, x0, x1, y0, y1):
            points = [rows[y * 192 + x][:3] for y in range(y0, y1) for x in range(x0, x1)]
            return tuple(sum(c) / len(points) for c in zip(*points))

        day, night = image("default"), image("dark")
        # Sky: bright by day, dark blue by night.
        sky_day, sky_night = mean(day, 0, 30, 0, 20), mean(night, 0, 30, 0, 20)
        self.assertGreater(min(sky_day), 150)
        self.assertLess(max(sky_night), 80)
        self.assertGreater(sky_night[2], sky_night[0])
        # The central lamp is bright and warm. Its center is a hot cream, while its limb keeps the
        # more saturated orange of the material. The dial it lights is warm as well.
        lamp, limb = mean(night, 88, 104, 28, 48), mean(night, 80, 84, 34, 42)
        self.assertGreater(lamp[0], 200)
        self.assertGreater(min(lamp), 150)
        self.assertGreater(lamp[0], lamp[2] + 30)
        self.assertGreater(limb[0], limb[1] + 25)
        self.assertGreater(limb[0] - limb[2], lamp[0] - lamp[2] + 30)
        dial = mean(night, 80, 112, 74, 84)
        self.assertGreater(dial[0], dial[2] + 15)
        # Away from the lamp, the ground stays darker than the dial.
        self.assertLess(sum(mean(night, 20, 60, 90, 104)), sum(dial))

    def test_night_bloom(self):
        # A lamp glows into the empty sky around it. The same scene with a non-emitting sphere
        # shows no such halo, and the far corner is the same with or without the lamp.
        def render(name, emission):
            scene = Scene(name)
            scene.add(sphere(.5, 24), material("FF9A4D", .3, 0, 0, emission), lambda t: pose())
            scene.save(self.path / name, lambda t: look_at((0, -4, 0), (0, 0, 0), 36, 36))
            self.invoke("--size", "128x128", "--samples", 32, "--lighting", "night",
                        self.path / name, self.path / (name + "-out"), 0)
            rows = list(pixels(self.path / (name + "-out") / "0000.png", 128, 128))
            self.assertTrue(all(p[3] == 255 for p in rows))
            return rows

        lamp, dark = render("lamp", 1.5), render("dark", 0)
        # The sphere covers about 16 pixels around the center. Read the sky 6 pixels past its edge.
        near_lamp, near_dark = lamp[64 * 128 + 86], dark[64 * 128 + 86]
        self.assertGreater(near_lamp[0], near_dark[0] + 25)
        self.assertGreater(near_lamp[0], near_lamp[2])  # warm, where the sky is blue
        self.assertGreater(near_dark[2], near_dark[0])
        self.assertLess(max(near_dark[:3]), 80)
        # The halo fades smoothly with distance, and the far corner is untouched.
        halo = [lamp[64 * 128 + x][0] for x in range(84, 124, 4)]
        self.assertTrue(all(a >= b - 1 for a, b in zip(halo, halo[1:])), halo)
        for c in range(3):
            self.assertAlmostEqual(lamp[3 * 128 + 3][c], dark[3 * 128 + 3][c], delta=4)

    def test_night_without_lamps(self):
        # With no emissive object, night lighting still draws the sky and the dim ambient scene.
        self.invoke("--size", "96x96", "--samples", 16, "--lighting", "night",
                    self.path, self.output, 0)
        rows = list(pixels(self.output / "0000.png", 96, 96))
        self.assertTrue(all(p[3] == 255 for p in rows))
        sky, card = rows[93 * 96 + 93], rows[48 * 96 + 48]
        self.assertLess(max(sky[:3]), 80)
        self.assertGreater(sky[2], sky[0])
        # The red card is visible against the sky but stays dark.
        self.assertGreater(card[0], card[1] + 3)
        self.assertLess(max(card[:3]), 100)

    def test_night_lamp_with_hollow_center(self):
        # A ring is a non-convex lamp whose bounding-sphere center lies in its hole. A surface
        # through that center must not turn the lamp's falloff into NaN or speckle.
        quad = [(-3, -3), (3, -3), (3, 3), (-3, -3), (3, 3), (-3, 3)]
        scene = Scene("hollow")
        scene.add([((x, y, 0), (0, 0, 1)) for x, y in quad], material("D0D0D0", .8, 0, 0),
                  lambda t: pose())
        scene.add(ring(1, .08), material("FFC080", .3, 0, 0, 3), lambda t: pose())
        scene.save(self.path / "hollow", lambda t: look_at((0, -3, 3), (0, 0, 0), 50, 36))
        self.invoke("--size", "96x96", "--samples", 32, "--lighting", "night",
                    self.path / "hollow", self.output, 0)
        rows = list(pixels(self.output / "0000.png", 96, 96))
        self.assertTrue(all(p[3] == 255 for p in rows))
        # No black or white speckle anywhere.
        self.assertGreater(min(sum(p[:3]) for p in rows), 100)
        # The floor under the lamp shades smoothly, so compare each pixel with its neighbors rather
        # than with the mean. A NaN or a 0 * inf falloff would stand out by far more than this.
        grid = [[sum(rows[y * 96 + x][:3]) for x in range(44, 52)] for y in range(44, 52)]
        mean = sum(map(sum, grid)) / 64
        steps = [abs(grid[y][x] - grid[y + dy][x + dx]) for y in range(7) for x in range(7)
                 for dx, dy in ((1, 0), (0, 1))]
        self.assertLess(max(steps), .1 * mean)

    def test_concurrent_resume(self):
        args = ("--resume", "--size", "320x180", self.path, self.output, 0)
        with ThreadPoolExecutor(max_workers=2) as workers:
            jobs = [workers.submit(self.invoke, *args) for _ in range(2)]
            results = [job.result() for job in jobs]
        self.assertEqual(results.count("skip 0000\n"), 1)
        self.assertEqual(list(self.output.iterdir()), [self.output / "0000.png"])
        self.assertEqual(self.invoke(*args), "skip 0000\n")

    def test_sample_batches(self):
        # Each case renders the same total number of samples two ways. Zero shutter
        # keeps the scene fixed, so only the order of floating-point additions may differ.
        # 64, 96 and 128 per exposure take the parallel path; 70 is 64 or more but not
        # a multiple of 32, so it keeps the serial path.
        args = ("--size", "123x69", "--shutter", 0)
        cases = (((32, 4), (64, 2)), ((32, 4), (128, 1)), ((32, 3), (96, 1)), ((35, 2), (70, 1)))
        for (rs, re), (samples, exposures) in cases:
            with self.subTest(samples=samples, exposures=exposures):
                ref = self.path / f"ref{samples}x{exposures}"
                out = self.path / f"out{samples}x{exposures}"
                self.invoke(*args, "--samples", rs, "--exposures", re, self.path, ref, 0)
                self.invoke(*args, "--samples", samples, "--exposures", exposures, self.path, out, 0)
                reference = list(pixels(ref / "0000.png", 123, 69))
                result = pixels(out / "0000.png", 123, 69)
                diff = (abs(x - y) for p, q in zip(reference, result) for x, y in zip(p, q))
                self.assertLessEqual(max(diff), 1)

    def test_shutter_cut(self):
        args = ("--size", "160x90", "--samples", 8, "--exposures", 2, self.path)
        self.invoke("--shutter", 1, *args, self.output, 0)
        self.invoke("--shutter", 1, "--cut", 1, *args, self.path / "cut", 0)
        self.invoke("--shutter", 0, *args, self.path / "still", 0)
        moving, cut, still = [(self.path / d / "0000.png").read_bytes()
                              for d in ("frames", "cut", "still")]
        self.assertEqual(cut, still)
        self.assertNotEqual(moving, still)


if __name__ == "__main__":
    default = "Inputs"
    if "--gpu" in sys.argv:
        sys.argv.remove("--gpu")
        default = "Rendering"
    unittest.main(defaultTest=default, verbosity=2)
