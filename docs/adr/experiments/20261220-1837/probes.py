"""Functional probes using disposable fixtures. Run after measure.py main."""
import argparse
import csv
from pathlib import Path
import subprocess

import numpy as np

from measure import CASES, ENGINES, MFR, command, png


def illumination(inputs, out):
    with (out / 'light.csv').open('x', newline='') as data:
        table = csv.writer(data, lineterminator='\n')
        table.writerow(['engine', 'emission', 'mean_r', 'mean_g', 'mean_b', 'changed_pixels'])
        for engine in ENGINES:
            for key in ('off', 'on'):
                dest = out / f'{engine}-{key}'
                dest.mkdir()
                cmd = command(engine, inputs / key, dest, (320, 180, 64, 1, 1, 1), range(1))
                with dest.with_suffix('.log').open('xb') as log:
                    subprocess.run(cmd, check=True, stdout=log, stderr=subprocess.STDOUT)
                # No lamp pixels enter this patch even with one pixel of filter spread.
                patch = png(dest / '0000.png', 320, 180)[74:106, 160:192]
                if key == 'off':
                    reference = patch
                different = np.any(patch != reference, axis=2).sum()
                table.writerow([engine, 0 if key == 'off' else 12,
                                *patch.mean(axis=(0, 1)), different])


def collisions(inputs, main, out):
    # Compare the documented MFR resume path and Blender's non-overwrite mode.
    # A collision in the Mitsuba script is our wrapper policy, not engine behavior.
    with (out / 'resume.csv').open('x', newline='') as data:
        table = csv.writer(data, lineterminator='\n')
        table.writerow(['engine', 'fixture', 'exit', 'same_bytes', 'action'])
        for engine in ('mfr', 'eevee'):
            full = (main / f'one-01-{engine}' / '0000.png').read_bytes()
            wrong = (main / f'hd-01-{engine}' / '0000.png').read_bytes()
            other = (main / f'marker-00-{engine}' / '0000.png').read_bytes()
            for name, buf in [('valid', full), ('different_scene', other),
                              ('different_size', wrong), ('truncated', full[:len(full)//2])]:
                dest = out / f'{engine}-{name}'
                dest.mkdir()
                target = dest / '0000.png'
                target.write_bytes(buf)
                cmd = command(engine, inputs / 'orrery', dest, CASES['one'], range(1))
                if engine == 'mfr':
                    cmd.insert(1, '--resume')
                result = subprocess.run(cmd, capture_output=True)
                report = result.stdout + result.stderr
                dest.with_suffix('.log').write_bytes(report)
                same = target.read_bytes() == buf
                if result.returncode:
                    assert b'cannot resume' in report, dest
                    action = 'reject'
                elif same:
                    action = 'keep'
                else:
                    action = 'replace'
                table.writerow([engine, name, result.returncode, int(same), action])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', type=Path)
    parser.add_argument('main', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('run without Python -O')
    args.output.mkdir(parents=True, exist_ok=False)
    checked = subprocess.check_output([MFR, '--check', '--exposures', '3',
                                       args.inputs / 'orrery', '0:180'])
    assert checked.count(b'valid ') == 180
    illumination(args.inputs, args.output)
    collisions(args.inputs, args.main, args.output)
