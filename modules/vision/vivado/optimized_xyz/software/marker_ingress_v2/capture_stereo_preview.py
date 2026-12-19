"""Capture a finite set of raw stereo pairs using the V2 frame lease."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from run_direct_board import DirectMarkerHardware, SLOTS


def save_rgb565(path, pixels):
    red = (pixels >> 11) & 31
    green = (pixels >> 5) & 63
    blue = pixels & 31
    rgb = np.stack((red * 255 // 31, green * 255 // 63,
                    blue * 255 // 31), axis=-1).astype(np.uint8)
    Image.fromarray(rgb, mode='RGB').save(str(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('thresholds', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    hardware = DirectMarkerHardware(json.loads(args.thresholds.read_text()))
    for index in range(3):
        hardware.start_capture(SLOTS[0])
        token = hardware.acquire_pair()
        try:
            pixels = hardware.snapshot(token)
        finally:
            hardware.release_pair()
        for eye, image in zip(('left', 'right'), np.hsplit(pixels, 2)):
            save_rgb565(args.output / ('%02d_%s.png' % (index + 1, eye)), image)
        print('saved pair %d from frame %d' % (index + 1, token['frame_id']), flush=True)


if __name__ == '__main__':
    main()
