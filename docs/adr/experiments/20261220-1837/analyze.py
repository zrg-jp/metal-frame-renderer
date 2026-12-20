"""Recompute paired estimates from CSV, or create quality metrics from PNGs."""
import argparse
import csv
from pathlib import Path
from statistics import median
import sys


def read(table):
    with table.open(newline='') as f:
        return list(csv.DictReader(f))


def interval(values):
    # The central order statistics exclude the lowest/highest two blocks.
    assert len(values) == 12
    ordered = sorted(values)
    return [round(x, 6) for x in (median(ordered), ordered[2], ordered[9])]


def summarize(folder, output):
    def times(name, engine, col='wall_s'):
        rows = [row for row in data if row['case'] == name and row['engine'] == engine
                and int(row['block']) > 0]
        rows.sort(key=lambda row: int(row['block']))
        assert [int(r['block']) for r in rows] == list(range(1, 13))
        assert all(int(r['frames']) == int(r['unique']) for r in rows)
        return [float(row[col]) for row in rows]

    data = read(folder / 'main.csv') + read(folder / 'controls.csv') + read(folder / 'grid.csv')
    cases = {}
    for row in data:
        if row['case'] != 'marker':
            cases.setdefault(row['case'], set()).add(row['engine'])
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(['case', 'engine', 'baseline', 'median_s', 'lo_s', 'hi_s',
                     'diff_s', 'diff_lo', 'diff_hi', 'ratio', 'ratio_lo', 'ratio_hi',
                     'peak_mib', 'rss_mib', 'png_kib_per_frame'])
    for case, engines in cases.items():
        for engine in sorted(engines):
            base = {'s36': 's12', 'blur': 's12'}.get(case, case)
            vals = times(case, engine)
            ref = times(base, 'mfr')
            diffs = [a-b for a, b in zip(vals, ref)]
            ratios = [a/b for a, b in zip(vals, ref)]
            memory = [round(median(times(case, engine, key))/2**20, 2)
                      for key in ('peak_bytes', 'rss_bytes')]
            size = median(times(case, engine, 'png_bytes'))/1024/median(times(case, engine, 'frames'))
            writer.writerow([case, engine, base + '-mfr', *interval(vals), *interval(diffs),
                             *interval(ratios), *memory, round(size, 2)])
    for engine in sorted(cases['batch']):
        extra = [(a-b)/11 for a, b in zip(times('batch', engine), times('one', engine))]
        writer.writerow(['extra_frame', engine, '', *interval(extra), *['']*9])
    equal = [a/b for a, b in zip(times('blur', 'mfr'), times('s36', 'mfr'))]
    diffs = [a-b for a, b in zip(times('blur', 'mfr'), times('s36', 'mfr'))]
    writer.writerow(['equal_budget', 'blur', 's36-mfr', *['']*3, *interval(diffs),
                     *interval(equal), *['']*3])
    for engine in sorted(cases['grid12']):
        pairs = list(zip(times('grid48', engine), times('grid12', engine)))
        writer.writerow(['denser', engine, 'grid12-' + engine, *['']*3,
                         *interval([a-b for a, b in pairs]), *interval([a/b for a, b in pairs]),
                         *['']*3])
    for engine in ('raw', 'short'):
        pairs = list(zip(times('control', engine), times('control', 'cycles')))
        writer.writerow(['cycles_setting', engine, 'control-cycles', *['']*3,
                         *interval([a-b for a, b in pairs]), *interval([a/b for a, b in pairs]),
                         *['']*3])


def motion(folder, output):
    """Check the blue satellite in a fixed window across the first measured batch."""
    from measure import ENGINES, png
    import numpy as np

    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(['engine', 'frame', 'blue_pixels', 'x', 'y'])
    for engine in ENGINES:
        for frame in (0, 5, 11):
            im = png(folder / f'batch-01-{engine}' / f'{frame:04d}.png', 640, 360)
            r, g, b = im[45:165, 140:260].astype(np.int16).transpose(2, 0, 1)
            y, x = np.where((b-r > 65) & (b-g > 45))
            writer.writerow([engine, frame, len(x), x.mean()+140.5, y.mean()+45.5])


def background(folder, output):
    """Measure adjacent-frame changes in two lower corners of the fixed-camera shot."""
    from measure import ENGINES, png
    import numpy as np

    paths = {e: folder / f'long-01-{e}' for e in ENGINES}
    paths['mitsuba_fixed'] = folder / 'fixed-seed'
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(['frame', *paths])
    previous = {}
    for frame in range(180):
        changes = []
        for key, path in paths.items():
            rgb = png(path / f'{frame:04d}.png', 640, 360)
            # Use signed values so darkening and brightening have the same weight.
            patches = np.stack([rgb[312:344, x:x+32] for x in (16, 592)]).astype(np.int16)
            if frame:
                changes.append(np.abs(patches - previous[key]).mean())
            previous[key] = patches
        if frame:
            writer.writerow([frame, *changes])


def quality(folder, output):
    from measure import ENGINES, png
    import numpy as np

    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(['engine', 'frame', 'samples', 'rgb_rmse', 'mae', 'saturated_fraction'])
    for engine in ENGINES:
        for frame in (0, 60, 120):
            def pixels(s):
                path = folder / f'q{s}-01-{engine}' / f'{frame:04d}.png'
                return png(path, 640, 360).astype(np.float64)

            ref = pixels(128)
            for samples in (1, 4, 8, 16, 32, 128):
                img = pixels(samples)
                delta = img - ref
                writer.writerow([engine, frame, samples, np.sqrt(np.mean(delta**2)),
                                 np.mean(np.abs(delta)), np.mean(img == 255)])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--quality', action='store_true')
    group.add_argument('--motion', action='store_true')
    group.add_argument('--background', action='store_true')
    args = parser.parse_args()
    if not __debug__:
        parser.error('run without Python -O')
    if args.motion:
        motion(args.folder, sys.stdout)
    elif args.background:
        background(args.folder, sys.stdout)
    elif args.quality:
        quality(args.folder, sys.stdout)
    else:
        summarize(args.folder, sys.stdout)
