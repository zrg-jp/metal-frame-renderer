"""A clockwork solar system made entirely of surfaces of revolution.

By default the scene is lit for daylight. With --night the central sphere becomes a lamp:
render with `mfr --lighting night` so that it lights the instrument."""
import argparse
from math import sin, cos, pi, tau
from scene import Scene, dot, look_at, material, pose


def revolve(profile, segments=80):
    """Spin (radius, height, radial normal, vertical normal) samples around Z."""
    def column(a):
        x, y = cos(a), sin(a)
        return [((r*x, r*y, z), (nx*x, nx*y, nz)) for r, z, nx, nz in profile]

    left = column(0)
    for k in range(1, segments + 1):
        right = column(k * tau / segments)
        for i in range(len(profile)-1):
            if profile[i][0] > 1e-8:
                yield from (left[i], right[i], left[i+1])
            if profile[i+1][0] > 1e-8:
                yield from (right[i], right[i+1], left[i+1])
        left = right


def sphere(radius, steps=24):
    angles = [i*pi/steps - pi/2 for i in range(steps+1)]
    return revolve([(radius*cos(a), radius*sin(a), cos(a), sin(a)) for a in angles], steps*2)


def ring(radius, tube):
    angles = [i*tau/12 for i in range(13)]
    return revolve([(radius + tube*cos(a), tube*sin(a), cos(a), sin(a)) for a in angles], 128)


def disk(radius, height, bevel):
    profile = [(0, 0, 0, -1)]
    for end in (0, 1):
        z = height - bevel if end else bevel
        for j in range(7):
            a = (end-1+j/6) * pi/2
            profile.append((radius-bevel + bevel*cos(a), z+bevel*sin(a), cos(a), sin(a)))
    return revolve(profile + [(0, height, 0, 1)], 112)


def tilt(x, y):
    return ((cos(y), sin(y)*sin(x), sin(y)*cos(x)),
            (0, cos(x), -sin(x)),
            (-sin(y), cos(y)*sin(x), cos(y)*cos(x)))


def fixed(*p):
    return lambda t: pose(p)


def orbit(radius, rotation, start, rate):
    def motion(t):
        angle = start + t*rate
        point = (radius*cos(angle), radius*sin(angle), 0)
        x, y, z = (dot(row, point) for row in rotation)
        return pose((x, y, z+1.70), rotation)
    return motion


def build(night=False):
    scene = Scene("orrery-night" if night else "orrery")
    porcelain = material("F5F1DF", .23, .03, .32)
    ink = material("132C43", .24, .38, .4)
    teal = material("008D92", .22, .25, .42)
    gold = material("FFB74F", .22, .66, .24)
    fire = material("FF6024", .19, .13, .5, .09)
    sky = material("CEE1E9", .61, emission=.15)
    if night:
        # Only the central sphere emits. Emission of at least 0.5 makes it a lamp. The lamp is amber
        # and its light is bright enough to leave a warm pool on a mid-gray ground.
        fire = material("FF6024", .19, .13, .5)
        sky = material("B4AEA6", .95, 0, 0)
    blue = material("3453DF", .18, .18, .32)

    scene.add(disk(58, .1, .01), sky, fixed(0, 0, -.1))
    scene.add(disk(1.46, .21, .068), ink)
    scene.add(disk(1.38, .17, .06), teal, fixed(0, 0, .145))
    scene.add(disk(1.26, .071, .032), porcelain, fixed(0, 0, .265))
    scene.add(ring(1.392, .025), gold, fixed(0, 0, .212))
    scene.add(ring(1.11, .013), gold, fixed(0, 0, .339))
    scene.add(disk(.36, .12, .048), ink, fixed(0, 0, .33))
    scene.add(disk(.068, 1.02, .024), gold, fixed(0, 0, .44))
    lamp = material("FFD27A", .3, 0, 0, emission=1.25) if night else fire
    scene.add(sphere(.603, 48), lamp, fixed(0, 0, 1.70))
    for i in range(24):
        a = i*tau/24
        scene.add(sphere(.024 if i%3 else .043, 6), gold if i%3 else ink,
                  fixed(.946*cos(a), .946*sin(a), .338))

    # The orbits have fixed inclinations. Satellites return to their start after 6 seconds.
    tracks = [
        (.824, tilt(.42, -.44), gold, [(1.69, 2, .137, porcelain), (3.34, 2, .085, ink)]),
        (1.31, tilt(-.70, .32), ink, [(2.93, -1, .217, blue), (5.4, -1, .127, gold)]),
        (1.92, tilt(.21, -.36), gold, [(.125, 1, .284, teal), (3.38, 1, .184, porcelain)]),
        (2.43, tilt(.085, .14), teal, [(3.84, -1, .137, fire), (1.49, -1, .106, gold)]),
    ]
    for r, rotation, color, satellites in tracks:
        scene.add(ring(r, .018), color, orbit(0, rotation, 0, 0))
        for a, turns, size, finish in satellites:
            motion = orbit(r, rotation, a, turns*tau/6)
            scene.add(sphere(size, 24), finish, motion)
            if size > .2:
                scene.add(ring(size*1.29, .019), gold, motion)
    return scene


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    parser.add_argument("--frames", type=int, default=1)
    parser.add_argument("--night", action="store_true", help="make the central sphere a lamp")
    args = parser.parse_args()
    if not 1 <= args.frames <= 10000:
        parser.error("use 1 to 10000 frames")
    def camera(t):
        return look_at((.1, -9.4, 4.88), (0, 0, 1.09), 53.5, 36, 4)

    build(args.night).save(args.directory, camera, args.frames)
