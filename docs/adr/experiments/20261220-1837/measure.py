"""Run serial comparisons. New input/output directories are required per run."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
MFR = HERE.parents[3] / 'build' / 'mfr'
BLENDER = ['blender', '-b', '--factory-startup', '--disable-autoexec']
ENGINES = ('mfr', 'eevee', 'cycles', 'mitsuba')
# width, height, spp per pass, exclusive end, step, exposures
CASES = {'one': (640, 360, 8, 1, 1, 1), 'batch': (640, 360, 8, 12, 1, 1),
         'hd': (1280, 720, 16, 6, 1, 1)}
FIELDS = ('case block order engine width height spp passes frames started_utc wall_s '
          'peak_bytes rss_bytes png_bytes unique decoded_sha256').split()


def command(engine, src, dest, size, frames):
    w, h, samples, _, _, passes = size
    if engine == 'mfr':
        return [MFR, '--size', f'{w}x{h}', '--samples', str(samples),
                '--exposures', str(passes), '--shutter', '0.35', src, dest,
                f'{frames.start}:{frames.stop}:{frames.step}']
    args = [dest, *map(str, (w, h, samples, frames.start, frames.stop, frames.step))]
    if engine == 'mitsuba':
        return [sys.executable, HERE / 'mitsuba_job.py', src, *args]
    return [*BLENDER, src / 'scene.blend', '--python-exit-code', '1',
            '-P', HERE / 'blender_job.py', '--', engine, *args]


def png(path, w, h):
    with Image.open(path) as image:
        assert image.format == 'PNG' and image.size == (w, h) and image.mode == 'RGBA', path
        image.verify()
    with Image.open(path) as image:
        a = np.asarray(image)
    assert a.dtype == np.uint8 and a[:, :, 3].min() == 255, path
    return a[:, :, :3]


def timed(src, out, name, block, order, engine, size, writer, centers):
    w, h, spp, end, step, passes = size
    frames = range(0, end, step)
    dest = out / f'{name}-{block:02}-{engine}'
    dest.mkdir()
    cmd = command(engine, src, dest, size, frames)
    # Keep timing and image validation separate. One attached child per trial.
    log = dest.with_suffix('.log')
    with log.open('xb') as output:
        now = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
        start = time.perf_counter_ns()
        result = subprocess.run(['/usr/bin/time', '-l', *cmd], stdout=output,
                                stderr=subprocess.STDOUT, check=False)
        wall = (time.perf_counter_ns() - start) / 1e9
    info = log.read_text(errors='replace')
    if result.returncode:
        raise RuntimeError(f"child exit {result.returncode}, see {log}")
    if engine != 'mfr':
        backend = 'metal_ad_rgb' if engine == 'mitsuba' else 'METAL'
        assert f'DEVICE {engine} {backend}' in info, log
    peak = int(re.search(r'(\d+)\s+peak memory footprint', info)[1])
    rss = int(re.search(r'(\d+)\s+maximum resident set size', info)[1])
    files = [dest / f'{f:04d}.png' for f in frames]
    assert sorted(dest.iterdir()) == files, dest
    hashes = []
    for i, file in enumerate(files):
        rgb = png(file, w, h)
        r, g, b = rgb.astype('int16').transpose(2, 0, 1)
        red = (r > g + 70) & (r > b + 70)
        assert red.sum() > .01 * w * h, file
        if name == 'marker':
            y, x = np.where(red)
            measured = (x.mean() + .5, y.mean() + .5)
            expected = ((240, 140), (400, 220))[i]
            assert max(abs(a-b) for a, b in zip(measured, expected)) <= 1, file
            centers.writerow([engine, i, *expected, *measured, len(x)])
        hashes.append(hashlib.sha256(rgb.tobytes()).digest())
    assert len(set(hashes)) == len(files), dest
    digest = hashlib.sha256(b''.join(hashes)).hexdigest()
    writer.writerow([name, block, order, engine, w, h, spp, passes, len(files), now,
                     f'{wall:.9f}', peak, rss, sum(f.stat().st_size for f in files),
                     len(set(hashes)), digest])
    print(name, block, order, engine, f'{wall:.3f}s', flush=True)


def schedule(group):
    if group == 'main':
        for i, engine in enumerate(ENGINES):
            yield 'marker', 0, i, engine, (640, 360, 8, 2, 1, 1)
        # ADR-20261220-1837. Block 0 is warm-up. A Williams square balances
        # positions and first-order carryover across the twelve measured blocks.
        for block in range(13):
            for j in range(3):
                name = list(CASES)[(j + block) % 3]
                for i, offset in enumerate((0, 1, 3, 2)):
                    yield name, block, i, ENGINES[(offset + block) % 4], CASES[name]
    elif group == 'quality':
        for spp in (1, 4, 8, 16, 32, 128):
            for i, engine in enumerate(ENGINES):
                yield f'q{spp}', 1, i, engine, (640, 360, spp, 180, 60, 1)
    elif group == 'controls':
        for block in range(13):
            for i in range(4):
                engine = ('mfr', 'cycles', 'raw', 'short')[(block + i) % 4]
                yield 'control', block, i, engine, CASES['batch']
            for i in range(3):
                name, spp, passes = [('s12', 12, 1), ('s36', 36, 1),
                                     ('blur', 12, 3)][(block + i) % 3]
                yield name, block, i, 'mfr', (1280, 720, spp, 6, 1, passes)
    elif group == 'long':
        for i, engine in enumerate(ENGINES):
            yield 'long', 1, i, engine, (640, 360, 4, 180, 1, 1)
    elif group == 'grid':
        for block in range(13):
            for j in range(2):
                name = ('grid12', 'grid48')[(block+j) % 2]
                for i in range(3):
                    engine = ('mfr', 'eevee', 'cycles')[(i+block) % 3]
                    yield name, block, i, engine, (640, 360, 4, 12, 1, 1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("group", choices=('main', 'quality', 'controls', 'long', 'grid'))
    a = parser.parse_args()
    if not __debug__:
        parser.error('run without Python -O')
    a.output.mkdir(parents=True, exist_ok=False)
    with (a.output / (a.group + '.csv')).open('x', newline='') as f, \
         (a.output / 'centers.csv').open('x', newline='') as checks:
        table = csv.writer(f, lineterminator='\n')
        table.writerow(FIELDS)
        centers = csv.writer(checks, lineterminator='\n')
        centers.writerow('engine frame expected_x expected_y measured_x measured_y pixels'.split())
        for job in schedule(a.group):
            src = a.inputs / (job[0] if job[0] == 'marker' or a.group == 'grid' else 'orrery')
            timed(src, a.output, *job, table, centers)
            f.flush()
            checks.flush()
