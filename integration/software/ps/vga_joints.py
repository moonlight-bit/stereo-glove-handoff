"""ACZ7015 native VGA60: double-buffered PL marker tables to HAND v2 joints."""
import argparse
from collections import Counter, deque
import gc
import ipaddress
import json
import os
from pathlib import Path
import select
import signal
import socket
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
VISION = ROOT/'modules/vision/vivado'
SOFT = VISION/'optimized_xyz/software'
sys.path.insert(0, str(VISION/'vga60/runtime'))
from vga_driver import SLOTS, open_hardware
from vga_match import Matcher
from angle_filter import AngleFilter
from sticker_meter import configure_stickers
from joint_input import blend_angles


def config(path=None):
    default = configure_stickers(json.loads((SOFT/'glove_color_thresholds.json').read_text()))
    return default if path is None else json.loads(path.read_text())


class Stats:
    def __init__(self, mode):
        self.mode = mode
        self.required = ('index', 'middle') if mode == 'dual' else (mode,)
        self.total = self.gaps = self.duplicates = self.complete = 0
        self.hits, self.status = Counter(), Counter()
        self.history = deque(maxlen=6000)
        self.last = self.first = None
        self.start = time.perf_counter()

    def add(self, seq, doc, timings):
        self.total += 1
        self.first = seq if self.first is None else self.first
        if self.last is not None:
            self.gaps += ((seq - self.last) & 0xffffffff) - 1
        self.last = seq
        self.history.append(timings)
        self.status[doc['status']] += 1
        self.hits.update(doc['degrees'].keys())
        self.complete += int(all(name in doc['degrees'] for name in self.required))

    def report(self, detailed=True):
        dt = time.perf_counter() - self.start
        if dt <= 0 or not self.total:
            return dict(frames=self.total, duplicates=self.duplicates)
        out = dict(frames=self.total, mode=self.mode, elapsed_s=round(dt, 4),
                   unique_hz=round(self.total/dt, 3), gaps=self.gaps, duplicates=self.duplicates,
                   first=self.first, last=self.last, status=dict(self.status))
        if self.mode != 'regions':
            out.update(complete=self.complete, complete_hz=round(self.complete/dt, 3),
                       finger_hz={k:round(self.hits[k]/dt, 3) for k in self.required})
        if not detailed:
            return out
        q = np.percentile(np.asarray(self.history), [50,95,99], axis=0).T
        out['ms_p50_p95_p99'] = {k:v.round(3).tolist() for k,v in zip(
            ('arm_and_PL', 'match', 'publish', 'lease_to_output'), q)}
        return out


class Output:
    def __init__(self, path, host=None, port=47001, hand_port=None):
        self.path = str(path) if path else None
        self.temp = self.path + '.{}.tmp'.format(os.getpid()) if path else None
        self.encode = json.JSONEncoder(allow_nan=False, separators=(',', ':')).encode
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM) if host else None
        self.target = host, port
        self.hand = (host, hand_port) if hand_port else None
        if self.hand:
            from board_stream import packet
            self.packet = packet

    def __call__(self, doc):
        data = self.encode(doc).encode('utf-8')
        if self.path:
            with open(self.temp, 'wb') as target:
                target.write(data)
            os.replace(self.temp, self.path)
        if self.sock:
            self.sock.sendto(data, self.target)
        if self.hand:
            # Explicit vision-only preview. Missing channels are neutral, and
            # neither wrist position nor orientation is marked measured.
            bend = blend_angles((0,)*5, doc.get('filtered_degrees', doc['degrees']))
            payload = self.packet(doc['seq'], doc['capture_boundary_timestamp_us'],
                                  (1,0,0,0), bend, (0,0,0), reset=doc['seq']==0,
                                  camera_valid=False, imu_valid=False)
            self.sock.sendto(payload, self.hand)
        # A same-board consumer may also queue this exact, already encoded
        # frame. The file and existing network payloads remain unchanged.
        return data

    def close(self):
        if self.sock:
            self.sock.close()


def run(hw, mode, matcher, publish, count, stopping, trace=None, sparse=None, trace_step=1):
    # Reclaim import-time garbage before arming. The loop uses bounded history,
    # no persistent cycles, and reference-counted buffers. Restore GC on exit.
    auto = gc.isenabled()
    if auto:
        gc.collect()
        gc.disable()
    try:
        return _stream(hw, mode, matcher, publish, count, stopping, trace, sparse, trace_step)
    finally:
        if auto:
            gc.enable()


def _stream(hw, mode, matcher, publish, count, stopping, trace, sparse, trace_step):
    stats = Stats(mode)
    angles = AngleFilter()
    attempt = 0
    hw.start_capture(SLOTS[0])
    while True:
        token = hw.acquire_pair()
        acquired = time.monotonic()
        attempt += 1
        end = stopping() or (count and attempt >= count)
        seq = token['frame_id']
        if not end:
            hw.start_capture(SLOTS[attempt % len(SLOTS)])
        delta = 1 if stats.last is None else (seq - stats.last) & 0xffffffff
        if delta >= 0x80000000:
            raise RuntimeError('source sequence went backwards')
        if delta:
            eyes = hw.eyes(token) if sparse is None else sparse.eyes(hw, token)
            hw.release_pair()
            raw = [(eyes[s][0], eyes[s][1]['errors']) for s in 'RL']
            ready = time.monotonic()
            if matcher is None:
                doc = dict(degrees={}, status='hardware' if any(e for _,e in raw) else 'regions')
            else:
                doc = matcher.process(raw, acquired)
            doc.update(kind='vga60.joints.v1' if matcher else 'vga60.regions.v1',
                       seq=stats.total, source_frame_id=seq, mode=mode,
                       capture_boundary_timestamp_us=token['timestamp_us'], monotonic=acquired)
            if matcher:
                doc['filtered_degrees'] = angles.update(doc)
                doc['detector'] = 'pl_r_sparse_l' if sparse else 'pl_rl'
            matched = time.monotonic()
            if matched-acquired > .05:
                doc.update(degrees={}, filtered_degrees={}, status='expired', xyz_mm={}, uv={})
            if publish is not None:
                publish(doc)
            if trace is not None and stats.total % trace_step == 0:
                trace.write(json.dumps([doc, raw], separators=(',', ':'))+'\n')
            done = time.monotonic()
            stats.add(seq, doc, ((ready-acquired)*1e3, (matched-ready)*1e3,
                                 (done-matched)*1e3, (done-acquired)*1e3))
        else:
            hw.release_pair()
            stats.duplicates += 1
        if end:
            return stats.report()
        if not count and attempt % 600 == 0:
            print(json.dumps(stats.report(detailed=False)), flush=True)


def checked_calibration(path):
    report = json.loads(path.with_suffix('.json').read_text())
    if (report.get('passed') is not True or report.get('image_size') != [640,480]
            or report.get('eye_order') != ['R','L'] or report.get('square_mm') != 25):
        raise ValueError('VGA calibration not validated')
    with np.load(str(path), allow_pickle=False) as data:
        if (tuple(data['eye_order']) != ('R', 'L') or
                data['ids'].tolist() != report['train_ids'] or
                data['holdout_ids'].tolist() != report['holdout_ids'] or
                not np.allclose(data['T'].ravel(), report['T_mm'])):
            raise ValueError('VGA report does not match NPZ')


def stop_check(stop, watch_stdin):
    """A supervising SSH client can request a normal drain by closing stdin."""
    if not watch_stdin:
        return lambda: stop[0]
    fd = sys.stdin.fileno()
    count = 0
    def requested():
        nonlocal count
        count += 1
        if stop[0]:
            return True
        # A readable pipe means either control input or EOF. Both request stop.
        return count % 8 == 0 and bool(select.select([fd], [], [], 0)[0])
    return requested


def main():
    import cv2
    cv2.setNumThreads(1)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=['index','middle','dual','regions'], required=True)
    p.add_argument('--frames', type=int, default=600, help='zero for continuous operation')
    p.add_argument('--stop-on-stdin', action='store_true',
                   help='Linux: drain and exit on control input or EOF from supervisor')
    p.add_argument('--calibration', type=Path)
    p.add_argument('--thresholds', type=Path)
    p.add_argument('--pclk', action='store_true',
                   help='Use the PCLK/AEC release, PL in both eyes and green/blue rim centres')
    p.add_argument('--free-running', action='store_true',
                   help='J6: never hold camera SOF during VDMA rearm')
    p.add_argument('--sparse-l', action='store_true',
                   help='low light: PL R + sparse native L search on the same frame')
    p.add_argument('--output', type=Path, default=Path('/dev/shm/joints.json'))
    p.add_argument('--host', type=ipaddress.IPv4Address)
    p.add_argument('--port', type=int, default=47001, help='diagnostic JSON')
    p.add_argument('--preview-hand-port', type=int, help='exclusive HAND v2 preview without IMU')
    p.add_argument('--trace', type=Path, help='new short diagnostic JSONL file, adds overhead')
    p.add_argument('--trace-step', type=int, default=1, help='trace every Nth source observation')
    args = p.parse_args()
    if args.pclk:
        if args.sparse_l:
            p.error('--pclk uses the PL for both eyes; omit --sparse-l')
        if args.thresholds is None:
            args.thresholds = ROOT/'handoff/calibration/glove_pclk5.json'
        if args.calibration is None and args.mode != 'regions':
            args.calibration = ROOT/'handoff/calibration/stereo_vga5.npz'
    if args.trace_step < 1 or args.frames < 0 or (not args.frames and args.trace):
        p.error('trace requires a positive frame count; zero runs without trace')
    if not 0 < args.port < 65536 or (args.preview_hand_port is not None and
            (not args.host or not 0 < args.preview_hand_port < 65536 or args.preview_hand_port == args.port)):
        p.error('preview needs --host and a valid, distinct port')
    sparse = matcher = None
    if args.sparse_l:
        if args.mode == 'regions':
            p.error('--sparse-l requires joint mode')
        from sparse_l import SparseL
        sparse = SparseL()
    output = None
    if args.mode != 'regions':
        if not args.calibration:
            p.error('provide a new VGA60 --calibration with its validation report')
        checked_calibration(args.calibration)
        matcher = Matcher(args.calibration, args.mode, args.sparse_l, glare=args.pclk)
        output = Output(args.output, str(args.host) if args.host else None,
                        args.port, args.preview_hand_port)
    elif args.host or args.preview_hand_port:
        p.error('regions mode cannot emit motion packets')
    stop = [False]
    def request_stop(*unused):
        stop[0] = True
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, request_stop)
    hw = trace = None
    try:
        if args.trace:
            trace = args.trace.open('x')
        hw = open_hardware(config(args.thresholds), pclk=args.pclk, hold_sof=not args.free_running)
        if hw.control.read(0x58) != 10:
            raise RuntimeError('expected profile 5; do not mix camera modes')
        result = run(hw, args.mode, matcher, output, args.frames,
                     stop_check(stop, args.stop_on_stdin), trace, sparse, args.trace_step)
    finally:
        if hw is not None:
            hw.close()
        if trace:
            trace.close()
        if output:
            output.close()
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
