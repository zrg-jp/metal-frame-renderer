"""Minimal writer for rigid objects, with a right-handed Z-up camera."""
import math
import re
import struct
from pathlib import Path

IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])


def unit(v):
    length = math.sqrt(dot(v, v))
    if length == 0:
        raise ValueError("expected a nonzero direction")
    return tuple(c / length for c in v)


def look_at(eye, target, focal=50, sensor=36, fstop=0):
    back = unit(tuple(a-b for a, b in zip(eye, target)))
    right = unit(cross((0, 0, 1), back))
    up = cross(back, right)
    return (*eye, focal, *right, sensor, *up, math.dist(eye, target), *back, fstop)


def pose(position=(0, 0, 0), rotation=IDENTITY):
    """Rows of a rotation matrix followed by translation in world units."""
    return position, rotation


def material(hex_rgb, roughness=.3, metal=0, coat=.2, emission=0):
    if not re.fullmatch("[0-9A-Fa-f]{6}", hex_rgb):
        raise ValueError("expected a six-digit RGB color")

    def linear(x):
        x /= 255
        return x / 12.92 if x <= .04045 else ((x+.055) / 1.055)**2.4
    rgb = tuple(map(linear, bytes.fromhex(hex_rgb)))
    return (*rgb, roughness, metal, coat, emission, 1)


def write_once(path, data):
    # Repeating an identical export is fine. Do not replace unrelated scene files.
    if path.is_symlink():
        raise ValueError(f"refusing symlink {path}")
    try:
        with path.open("xb") as out:
            out.write(data)
    except FileExistsError:
        if not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
            raise FileExistsError(f"use a new scene directory for changed data: {path}") from None


class Scene:
    """Each object supplies triangles and a function of time returning a pose."""

    def __init__(self, key):
        if not re.fullmatch("[A-Za-z0-9_-]{1,31}", key):
            raise ValueError("invalid mesh key")
        self.key = key
        self.mesh = bytearray()
        self.objects = []

    def add(self, vertices, finish, motion=lambda t: pose()):
        if len(finish) != 8:
            raise ValueError("expected eight material values")
        # Commit a new object only once the complete triangle list is available.
        chunk = bytearray()
        for point, normal in vertices:
            if len(point) != 3 or len(normal) != 3:
                raise ValueError("expected a 3D point and normal")
            chunk.extend(struct.pack("<8f", *point, len(self.objects), *normal, 0))
        if not chunk or len(chunk) % 96:
            raise ValueError("expected complete triangles")
        self.mesh.extend(chunk)
        self.objects.append((motion, finish))

    def save(self, directory, camera, count=1, fps=30):
        if not self.objects or not 1 <= count <= 1_000_000 or not math.isfinite(fps) or fps <= 0:
            raise ValueError("provide geometry, a valid frame count and a positive frame rate")
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        write_once(directory / f"{self.key}.mesh", self.mesh)
        for n in range(count):
            t = n / fps
            data = bytearray(struct.pack("<32s16f", self.key.encode("ascii"), *camera(t)))
            for motion, finish in self.objects:
                pos, rot = motion(t)
                if len(pos) != 3 or len(rot) != 3 or any(len(row) != 3 for row in rot):
                    raise ValueError("expected a position and three rotation rows")
                for row, shift in zip(rot, pos):
                    data.extend(struct.pack("<4f", *row, shift))
                # For a rigid rotation the inverse transpose is the rotation itself.
                for row in rot:
                    data.extend(struct.pack("<4f", *row, 0))
                data.extend(struct.pack("<8f", *finish))
            write_once(directory / f"{n:04d}.state", data)
