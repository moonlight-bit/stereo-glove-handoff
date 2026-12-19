"""Board-only throughput probe. No hand needed; NEVER publishes to live paths.

PL processes both live images. Replace the region tables *after* both DMA
completions with artificial stereo projections to exercise PS worst-case work
in an empty scene. This is not a calibration or a valid live motion benchmark.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import tempfile
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'integration/software/ps'))
from vga_joints import Matcher, Output, config, open_hardware, run
from test_match import synthetic, markers


class Fixture:
    def __init__(self, folder, mode):
        path = Path(folder)/'fixture.npz'
        cal = synthetic()
        np.savez(str(path), **cal)
        self.matcher = Matcher(path, mode)
        self.frames = []
        self.step = 0
        for j in range(64):
            a = 2*math.pi*j/64.
            angles = [48+42*math.sin(a), 45+40*math.cos(a)]
            self.frames.append(markers(cal, angles if mode=='dual' else angles[:1], noise=True)[0])

    def process(self, live, now):
        if any(err for _,err in live):
            return dict(status='hardware', degrees={})
        rows = self.frames[self.step % len(self.frames)]
        self.step += 1
        doc = self.matcher.process(rows, now)
        doc['synthetic'] = True
        return doc


if __name__ == '__main__':
    import ipaddress
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('index','dual'), required=True)
    parser.add_argument('--frames', type=int, default=600)
    parser.add_argument('--test-host', type=ipaddress.IPv4Address)
    args = parser.parse_args()
    if not 2 <= args.frames <= 6000:
        parser.error('use 2 to 6000 frames')
    cv2.setNumThreads(1)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        matcher = Fixture(tmp, args.mode)
        host = str(args.test_host) if args.test_host else None
        out = Output(Path(tmp)/'dry.json', host, 47910, 47911 if host else None)
        hw = open_hardware(config())
        try:
            summary = run(hw, args.mode, matcher, out, args.frames, lambda:False)
        finally:
            hw.close()
            out.close()
    print(json.dumps(dict(synthetic_after_pl=True, load_probe=summary)))
