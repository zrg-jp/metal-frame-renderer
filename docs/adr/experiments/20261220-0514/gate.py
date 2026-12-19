"""Compare projected points on a unit sensor with the requested camera window."""
from struct import pack, unpack


def single(value):
    return unpack("<f", pack("<f", value))[0]


def compare(width, height, gate):
    x, y, span = gate
    half = span / 2
    rise = half * height / width
    expected = [(x, y), (x-half, y-rise), (x+half, y-rise),
                (x-half, y+rise), (x+half, y+rise)]
    fixed_height = width * 9 // 16

    def error(explicit):
        # Compare the center and four outer edges, without sample jitter.
        h = height if explicit else fixed_height
        dx, dy, scale = gate if explicit else (0, 0, 1)
        points = [(width/2, h/2), (0, 0), (width, 0), (0, h), (width, h)]
        observed = [(single(single((u-width/2)/width) * single(scale) + single(dx)),
                     single(single((v-h/2)/width) * single(scale) + single(dy)))
                    for u, v in points]
        return max(abs(a-b) for p, q in zip(observed, expected) for a, b in zip(p, q))

    return error(False), error(True)


if __name__ == "__main__":
    for w, h, request in [(640, 360, (0, 0, 1)), (360, 640, (.12, -.07, .78))]:
        baseline, candidate = compare(w, h, request)
        print(f"{w}x{h}   fixed={baseline:.9g}   explicit={candidate:.9g}")
        if candidate > 1e-6 or (w > h and baseline > 1e-6):
            raise SystemExit("gate error exceeds tolerance")
