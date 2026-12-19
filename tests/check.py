"""Black-box checks for the scene reader, camera and file publication."""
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
sys.path.insert(0, str(ROOT / "examples"))
from scene import Scene, look_at, material, pose

GPU = "--gpu" in sys.argv
if GPU:
    sys.argv.remove("--gpu")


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


class Inputs(Fixture):
    def test_selection(self):
        self.assertIn("START:STOP", self.invoke("--help"))
        result = self.check("0:3:2", 1, options=("--exposures", 3))
        self.assertEqual([s.split()[1] for s in result.splitlines()], ["0000", "0002", "0001"])
        self.assertFalse(self.output.exists())
        self.check(0, "0:3", error="duplicate")
        self.check("3:1", error="increasing")
        self.check("0:3:0", error="integer")
        self.check(3, error="cannot open")

    def test_options(self):
        for args, message in [
            (("--resume",), "cannot combine"), (("--unknown",), "unknown option"),
            (("--size", "8192x8192"), "too many pixels"), (("--samples", "0"), "integer"),
            (("--shutter", "nan"), "number"), (("--exposures", "17"), "integer"),
            (("--gate", "1,0,0"), "number"), (("--gate", "1:0"), "expected"),
        ]:
            with self.subTest(args=args):
                self.check(0, options=args, error=message)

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

    def test_geometry(self):
        data = self.mesh.read_bytes()
        for value in (-1, .5, 1, 100):
            self.mesh.write_bytes(data[:12] + struct.pack("<f", value) + data[16:])
            self.check(0, error="object index")
        self.mesh.write_bytes(data[:16] + bytes(12) + data[28:])
        self.check(0, error="normal")
        self.mesh.write_bytes(data[:-32])
        self.check(0, error="size")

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

    def test_export_and_links(self):
        self.scene.save(self.path, camera, count=3)
        other = self.path / "other"
        self.mesh.rename(other)
        self.mesh.symlink_to(other)
        self.check(0, error="cannot open")
        with self.assertRaises(ValueError):
            self.scene.save(self.path, camera)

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

    def test_concurrent_resume(self):
        args = ("--resume", "--size", "320x180", self.path, self.output, 0)
        with ThreadPoolExecutor(max_workers=2) as workers:
            jobs = [workers.submit(self.invoke, *args) for _ in range(2)]
            results = [job.result() for job in jobs]
        self.assertEqual(results.count("skip 0000\n"), 1)
        self.assertEqual(list(self.output.iterdir()), [self.output / "0000.png"])
        self.assertEqual(self.invoke(*args), "skip 0000\n")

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
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Rendering if GPU else Inputs)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
