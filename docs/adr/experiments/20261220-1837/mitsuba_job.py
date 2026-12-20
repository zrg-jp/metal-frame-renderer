"""Render one sequence with one scene on the Mitsuba Metal backend."""
import json
from math import atan, degrees
from pathlib import Path
import sys

import mitsuba as mi
import numpy as np

args = sys.argv[1:]
fixed_seed = args[-1:] == ['--fixed-seed']
if fixed_seed:
    args.pop()
source, dest, w, h, samples, start, stop, step = args
mi.set_variant("metal_ad_rgb")
print("DEVICE mitsuba", mi.variant(), mi.__version__, flush=True)
folder = Path(source)
meta = json.loads((folder / "scene.json").read_text())
eye, right, up, back = meta['camera']
T = mi.ScalarTransform4f
sensor = dict(type="perspective", fov=degrees(2*atan(right[3]/(2*eye[3]))), fov_axis="x",
              to_world=T.look_at(origin=eye[:3], target=np.subtract(eye[:3], back[:3]),
                                 up=up[:3]),
              film=dict(type="hdrfilm", width=int(w), height=int(h), rfilter=dict(type="box")),
              sampler=dict(type="independent", sample_count=int(samples)))
if back[3] > 0:
    sensor.update(type="thinlens", aperture_radius=.0005*eye[3]/back[3], focus_distance=up[3])


def rgb(values):
    return dict(type="rgb", value=values)


description = dict(type="scene", sensor=sensor, integrator=dict(type="path", max_depth=6),
                   world=dict(type="constant", radiance=rgb(meta["world"])))
for i, light in enumerate(meta['lights']):
    location = T.look_at(origin=light["position"], target=[0, 0, 0], up=[0, 0, 1])
    description[f"disk{i}"] = dict(type="disk", to_world=location @ T.scale(light["radius"]),
                                   emitter=dict(type="area", radiance=rgb(light["rgb"])))

for name, entry in meta["objects"].items():
    m = entry["mat"]
    material = dict(type="principled", base_color=rgb(m[:3]), roughness=m[3],
                    metallic=m[4], clearcoat=m[5])
    shape = dict(type="ply", filename=str((folder / (name + ".ply")).resolve()), bsdf=material)
    if m[6]:
        shape["emitter"] = dict(type="area", radiance=rgb([v*m[6] for v in m[:3]]))
    description[name] = shape

# Keep the object IDs and their individual translations across frames.
scene = mi.load_dict(description, optimize=False)
params = mi.traverse(scene)
moving = {}
for name, entry in meta['objects'].items():
    if entry["moves"]:
        key = name + ".vertex_positions"
        # All rotations are fixed. Upload the small subset of meshes that translate.
        initial = np.array(params[key], dtype=np.float32, copy=True).reshape(-1, 3)
        moving[key] = (initial, np.asarray(entry["moves"], dtype=np.float32))

for frame in range(int(start), int(stop), int(step)):
    for key, (points, offsets) in moving.items():
        if frame:
            params[key] = (points + offsets[frame]).ravel()
    if frame:
        params.update()
    result = mi.render(scene, spp=int(samples), seed=0 if fixed_seed else frame)
    path = Path(dest) / f"{frame:04d}.png"
    if path.exists():
        raise FileExistsError(path)
    bitmap = mi.Bitmap(result).convert(mi.Bitmap.PixelFormat.RGBA, mi.Struct.Type.UInt8, True)
    bitmap.write(str(path))
    print("Saved", path.name, flush=True)
