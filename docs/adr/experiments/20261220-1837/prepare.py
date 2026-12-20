"""Build native inputs once, outside the timed processes. Run in Blender."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'examples'))
import orrery
from scene import Scene, look_at, material, pose


def marker():
    # Known projection with both horizontal and vertical displacement.
    model = Scene("marker")
    p = [(-.24, 0, -.24), (.24, 0, -.24), (.24, 0, .24), (-.24, 0, .24)]
    model.add([(p[i], (0, -1, 0)) for i in (0, 1, 2, 0, 2, 3)],
              material("E6110C", .7, emission=.35),
              lambda t: pose((-.4 + t * 24, 0, .2 - t * 12)))
    model.save(base / "marker", lambda t: look_at((0, -4, 0), (0, 0, 0), 45), 2)


def lamp(key, strength):
    # The lamp is left of the measured patch and faces the matte wall.
    def quad(left, right, y, z, sign):
        corners = [(left, y, -z), (right, y, -z), (right, y, z), (left, y, z)]
        order = (0, 1, 2, 0, 2, 3) if sign < 0 else (0, 2, 1, 0, 3, 2)
        return [(corners[i], (0, sign, 0)) for i in order]

    model = Scene(key)
    model.add(quad(-2, 2, 0, 1.2, -1), material("737373", .85, coat=0))
    model.add(quad(-.85, -.25, -.6, .4, 1), material("FF4E20", .85, coat=0, emission=strength))
    model.save(base / key, lambda t: look_at((0, -4, 0), (0, 0, 0), 45))


def grid(steps):
    # The same 240 rigid spheres share one Blender mesh. The MFR stream needs
    # individual copies because each vertex carries a single object index.
    key = f'grid{steps}'
    model = Scene(key)
    paint = material('DA4026', .35)
    model.add(orrery.sphere(.064, steps), paint)
    unit = np.frombuffer(model.mesh, '<f4').reshape(-1, 8)
    positions = [((x - 9.5)*.147, 0, (z - 5.5)*.14) for z in range(12) for x in range(20)]
    copies = np.tile(unit[None, :, :], (len(positions), 1, 1))
    copies[:, :, 3] = np.arange(len(positions))[:, None]
    model.mesh = copies.tobytes()
    model.objects = [(orrery.fixed(*p), paint) for p in positions]

    def pan(t):
        x = (t*30 - 5.5)*.007
        return look_at((x, -4, 0), (x, 0, 0), 45)

    model.save(base / key, pan, 12)


def ply(file, vertices):
    # Unindexed triangles, one normal per corner. Winding is unchanged.
    n = len(vertices)
    header = ["ply", "format binary_little_endian 1.0", f"element vertex {n}"]
    header += ["property float " + a for a in "x y z nx ny nz".split()]
    header += [f"element face {n//3}", "property list uchar int vertex_indices", "end_header", ""]
    faces = np.empty(n//3, dtype=[('n', 'u1'), ('v', '<i4', 3)])
    faces['n'] = 3
    faces['v'] = np.arange(n).reshape(-1, 3)
    with file.open("xb") as out:
        out.write("\n".join(header).encode())
        out.write(vertices.astype('<f4').tobytes())
        out.write(faces.tobytes())


def attach(name, data):
    ob = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def convert(key, shared=False):
    folder = base / key
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    raw = np.fromfile(folder / (key + ".mesh"), '<f4').reshape(-1, 8)
    states = np.stack([np.fromfile(f, '<f4', offset=32) for f in sorted(folder.glob("*.state"))])
    cam = states[0, :16].reshape(4, 4)
    obj = states[:, 16:].reshape(len(states), -1, 8, 4)
    # This adapter is intentionally restricted to these translation-only shots.
    assert np.all(states[:, 3:16] == states[0, 3:16])
    if not shared:
        assert np.all(states[:, :3] == states[0, :3])
    assert np.all(obj[:, :, :3, :3] == obj[0, :, :3, :3])
    assert np.all(obj[:, :, 3:] == obj[0, :, 3:])
    meta = dict(camera=cam.tolist(), lights=[], objects={}, world=[.24, .27, .32])
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.node_tree.nodes.get("Background").inputs[0].default_value = (*meta["world"], 1)
    camera = attach("Camera", bpy.data.cameras.new("Camera"))
    scene.camera = camera
    axes = np.eye(4)
    axes[:3, :3] = cam[1:, :3].T
    axes[:3, 3] = cam[0, :3]
    # Use a row-major Matrix. Assigning nested lists to RNA transposes them.
    camera.matrix_world = Matrix(axes.tolist())
    if shared:
        for frame, state in enumerate(states):
            camera.location = state[:3]
            camera.keyframe_insert(data_path='location', frame=frame)
    c = camera.data
    c.sensor_fit, c.lens, c.sensor_width = 'HORIZONTAL', cam[0, 3], cam[1, 3]
    c.dof.use_dof = bool(cam[3, 3] > 0)
    c.dof.focus_distance = cam[2, 3]
    if c.dof.use_dof:
        c.dof.aperture_fstop = cam[3, 3]

    # Same directions as the shader at the origin. Disk sizes and radiometry
    # approximate a studio, not a reimplementation of its shading functions.
    for i, (direction, falloff, spread, color) in enumerate([
            ((-.59, -.55, .84), .041, .405, (.738, .658, .542)),
            ((.77, -.45, .4), .032, .53, (.243, .293, .41)),
            ((.25, .78, .84), .069, .30, (.39, .37, .377))]):
        position = Vector(direction) / falloff
        radius = spread * position.length
        value = [v * (1 + spread**2) / spread**2 for v in color]
        meta["lights"].append(dict(position=list(position), radius=radius, rgb=value))
        lamp = bpy.data.lights.new(f"Disk{i}", 'AREA')
        lamp.shape, lamp.size = 'DISK', 2 * radius
        lamp.energy = math.pi ** 2 * radius**2 * max(value)
        lamp.color = [v / max(value) for v in value]
        light = attach(lamp.name, lamp)
        light.location = position
        light.rotation_euler = (-position).to_track_quat('-Z', 'Y').to_euler()

    mats = {}
    for i, first in enumerate(obj[0]):
        name = f"o{i:02}"
        if shared:
            data = raw.reshape(len(obj[0]), -1, 8)[i]
            assert np.all(data[:, 3] == i)
            if i:
                assert np.array_equal(data[:, :3], raw[:len(data), :3])
                assert np.array_equal(data[:, 4:], raw[:len(data), 4:])
                attach(name, mesh).location = first[:3, 3] - obj[0, 0, :3, 3]
                continue
        else:
            data = raw[raw[:, 3] == i]
        xyz = data[:, :3] @ first[:3, :3].T + first[:3, 3]
        normals = data[:, 4:7] @ first[3:6, :3].T
        if not shared:
            ply(folder / (name + ".ply"), np.column_stack([xyz, normals]))
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(xyz.tolist(), [], np.arange(len(xyz)).reshape(-1, 3).tolist(),
                         shade_flat=False)
        mesh.normals_split_custom_set_from_vertices(normals.tolist())
        mesh.update()
        ob = attach(name, mesh)
        surface = tuple(first[6:].flatten().tolist())
        if surface not in mats:
            mat = bpy.data.materials.new(name)
            opts = mat.node_tree.nodes.get('Principled BSDF').inputs
            opts['Base Color'].default_value = (*surface[:3], 1)
            opts['Roughness'].default_value = surface[3]
            opts['Metallic'].default_value = surface[4]
            opts['Coat Weight'].default_value = surface[5]
            opts['Emission Color'].default_value = (*surface[:3], 1)
            opts['Emission Strength'].default_value = surface[6]
            mats[surface] = mat
        mesh.materials.append(mats[surface])
        offsets = obj[:, i, :3, 3] - first[:3, 3]
        moves = offsets.tolist() if np.any(offsets) else []
        meta["objects"][name] = dict(mat=surface, moves=moves)
        for frame, offset in enumerate(moves):
            ob.location = offset
            ob.keyframe_insert(data_path="location", frame=frame)
    scene.frame_start, scene.frame_end = 0, len(states)-1
    scene.render.fps = 30
    scene.frame_set(0)
    assert np.allclose(np.array(camera.matrix_world), axes, atol=1e-6)
    triangles = sum(len(o.data.polygons) for o in scene.objects if o.type == 'MESH')
    assert triangles == len(raw)//3
    print("INPUT", key, len(states), len(obj[0]), triangles, flush=True)
    if not shared:
        (folder / "scene.json").write_text(json.dumps(meta))
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "scene.blend"), compress=False)


base = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
base.mkdir(parents=True, exist_ok=False)
orrery.build().save(base / "orrery", lambda t: look_at((.1, -9.4, 4.88),
                    (0, 0, 1.09), 53.5, 36, 4), 180)
marker()
lamp('off', 0)
lamp('on', 12)
for key in ("orrery", "marker", "off", "on"):
    convert(key)
for steps in (12, 48):
    grid(steps)
    convert(f'grid{steps}', shared=True)
