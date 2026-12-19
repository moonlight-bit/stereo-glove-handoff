"""Capture one stereo calibration pair per Enter press on PYNQ."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from capture_stereo_preview import save_rgb565
from run_direct_board import DirectMarkerHardware, SLOTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('thresholds', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    indices = [
        int(path.name[5:]) for path in args.output.glob('pair_*')
        if path.is_dir() and path.name[5:].isdigit()
    ]
    index = max(indices, default=0) + 1
    hardware = None
    print('Board: 9 x 6 inner corners. Keep the entire board visible in both eyes.')
    while True:
        try:
            command = input('Enter: capture pair %03d   q: finish > ' % index)
        except (EOFError, KeyboardInterrupt):
            break
        if command.strip().lower() == 'q':
            break
        if command.strip():
            continue
        if hardware is None:
            hardware = DirectMarkerHardware(json.loads(args.thresholds.read_text()))
        hardware.start_capture(SLOTS[0])
        token = hardware.acquire_pair()
        try:
            pixels = hardware.snapshot(token)
        finally:
            hardware.release_pair()

        destination = args.output / ('pair_%03d' % index)
        with TemporaryDirectory(prefix='.capture_', dir=str(args.output)) as staging:
            pair = Path(staging) / 'pair'
            pair.mkdir()
            for eye, image in zip(('left', 'right'), np.hsplit(pixels, 2)):
                save_rgb565(pair / (eye + '.png'), image)
            metadata = dict(pair=index, frame_id=token['frame_id'],
                            timestamp_us=token['timestamp_us'])
            (pair / 'capture.json').write_text(json.dumps(metadata, indent=2) + '\n')
            pair.rename(destination)
        print('Saved %s (frame %d)' % (destination, token['frame_id']), flush=True)
        index += 1
    print('\nPairs saved in %s' % args.output)


if __name__ == '__main__':
    main()
