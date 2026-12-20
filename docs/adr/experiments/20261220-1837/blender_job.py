"""Render the prebuilt .blend in one background session."""
from pathlib import Path
import sys

import bpy

engine, dest, w, h, samples, start, stop, step = sys.argv[sys.argv.index('--')+1:]
s = bpy.context.scene
r = s.render
s.frame_start, s.frame_end, s.frame_step = int(start), int(stop)-1, int(step)
r.resolution_x, r.resolution_y, r.resolution_percentage = int(w), int(h), 100
r.image_settings.file_format = 'PNG'
r.image_settings.color_depth, r.image_settings.color_mode = '8', 'RGBA'
r.image_settings.compression = 15
r.filepath = str(Path(dest).resolve() / "####")
r.use_overwrite, r.use_placeholder = False, False
r.use_motion_blur = False
r.film_transparent = False
s.view_settings.view_transform = 'Standard'

if engine == 'eevee':
    import gpu
    gpu.init()
    assert gpu.platform.backend_type_get() == 'METAL'
    r.engine = 'BLENDER_EEVEE'
    s.eevee.taa_render_samples = int(samples)
    s.eevee.use_raytracing = False
    print("DEVICE eevee METAL", s.eevee.taa_render_samples, flush=True)
else:
    assert engine in ('cycles', 'raw', 'short')
    r.engine = 'CYCLES'
    r.use_persistent_data = True
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'METAL'
    prefs.refresh_devices()
    for device in prefs.devices:
        device.use = device.type == 'METAL'
    enabled = [x.name for x in prefs.devices if x.use]
    assert enabled
    prefs.metalrt = 'ON'
    c = s.cycles
    c.device = 'GPU'
    c.use_adaptive_sampling = False
    c.samples = int(samples)
    c.max_bounces = 1 if engine == 'short' else 4
    c.use_denoising = engine == 'cycles'
    c.denoiser = 'OPENIMAGEDENOISE'
    c.denoising_use_gpu = True
    print("DEVICE", engine, "METAL", enabled, prefs.metalrt, c.samples, c.max_bounces,
          c.use_denoising, flush=True)

if bpy.ops.render.render(animation=True) != {'FINISHED'}:
    raise RuntimeError("Blender render cancelled")
