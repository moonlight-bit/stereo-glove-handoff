"""Headless PL region reader -> calibrated wrist markers -> board_stream."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
V = ROOT / 'modules/vision/vivado/optimized_xyz/software/marker_ingress_v2'
sys.path.insert(0, str(V))
from board_meter import BoardMeter
from sticker_meter import configure_stickers, hardware_points, triangulate


def observe(hw, token, meter):
    # Calibration view 1 is the first half of DDR (hardware R).
    points = hardware_points(hw, token)
    result = triangulate(points, meter) if points is not None else None
    matches = []
    if result:
        for i, (color, cm) in enumerate(zip(('red','green','blue'), result['cm'])):
            matches.append(dict(left=i, color=color, xyz_valid=True,
                                xyz_mm=[x*10 for x in cm]))
    return dict(source_frame_id=token['frame_id'], snapshot_sequence=token['frame_id'],
                capture_boundary_timestamp_us=token['timestamp_us'],
                metric_coordinates_available=bool(matches), matches=matches,
                frame_errors=int(not matches))


def run(hw, slots, meter, output, count, process=observe):
    temp = output.with_suffix('.tmp')
    start = time.perf_counter()
    previous = None
    fresh = valid = gaps = total = 0
    hw.start_capture(slots[0])
    while not count or total < count:
        token = hw.acquire_pair()
        total += 1
        if total != count:
            hw.start_capture(slots[1] if token['base'] == slots[0] else slots[0])
        doc = process(hw, token, meter)
        hw.release_pair()
        seq = token['frame_id']
        delta = 1 if previous is None else (seq-previous) & 0xffffffff
        if delta >= 0x80000000:
            raise RuntimeError('camera sequence went backwards')
        if delta:
            previous = seq
            gaps += delta-1
            fresh += 1
            valid += int(bool(doc.get('matches') or doc.get('degrees')))
            temp.write_text(json.dumps(doc))
            os.replace(str(temp), str(output))
        if total % 120 == 0 or total == count:
            elapsed = time.perf_counter()-start
            if elapsed <= 0:
                continue
            print('frames={} unique_hz={:.2f} valid_hz={:.2f} gaps={} duplicates={}'.format(
                total, fresh/elapsed, valid/elapsed, gaps, total-fresh), flush=True)


if __name__ == '__main__':
    from joint_input import JointDetector
    import cv2
    cv2.setNumThreads(1)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frames', type=int, default=600)
    parser.add_argument('--rescue', action='store_true', help='single-finger image retry')
    parser.add_argument('--mode', choices=['index','middle','dual','wrist'], default='wrist')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.rescue and args.mode not in ('index','middle'):
        parser.error('rescue requires index or middle')
    if args.frames < 0:
        parser.error('negative frame count')
    from run_direct_board import DirectMarkerHardware, SLOTS, WIDTH, HEIGHT
    path = ROOT / 'handoff/calibration/stereo_38pairs_25mm.npz'
    with np.load(str(path)) as data:
        if tuple(data['image_size']) != (WIDTH, HEIGHT):
            parser.error('camera/calibration resolution mismatch')
    meter = BoardMeter(path)
    config = json.loads((V.parent/'glove_color_thresholds.json').read_text())
    hardware = DirectMarkerHardware(configure_stickers(config))
    try:
        process = observe if args.mode == 'wrist' else JointDetector(args.mode, args.rescue)
        output = args.output or Path('/dev/shm/wrist.json' if args.mode == 'wrist' else '/dev/shm/joints.json')
        run(hardware, SLOTS, meter, output, args.frames, process)
    finally:
        hardware.close()
