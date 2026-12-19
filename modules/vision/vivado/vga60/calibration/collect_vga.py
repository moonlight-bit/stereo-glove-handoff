"""Collect stationary VGA60 chessboard pairs over one noninteractive SSH session."""
import argparse
import json
from pathlib import Path
import shlex
import signal
import struct
import subprocess
import tempfile
import time

import cv2
import numpy as np

from vga_calibrate import _record, check_pair, detect


HEADER = struct.Struct('<4sIIQ')
FRAME_BYTES = 480 * 1280 * 2


def read_exact(stream, size):
    chunks = []
    while size:
        part = stream.read(size)
        if not part:
            raise RuntimeError('short VGA6 frame or closed SSH stream')
        chunks.append(part)
        size -= len(part)
    return b''.join(chunks)


def grab(command, stream):
    command.write(b'grab\n')
    command.flush()
    magic, mode, seq, stamp = HEADER.unpack(read_exact(stream, HEADER.size))
    if magic != b'VGA6':
        raise RuntimeError('bad VGA6 header. Check for extra text on SSH stdout')
    raw = read_exact(stream, FRAME_BYTES)
    if mode != 5:
        raise RuntimeError(f'expected VGA60 profile 5, got {mode}')
    pixels = np.frombuffer(raw, np.uint8).reshape(480, 1280, 2)
    frame = cv2.cvtColor(pixels, cv2.COLOR_BGR5652BGR)
    return frame, dict(profile=mode, frame_id=seq, timestamp_us=stamp)


def stationary(last, current):
    """Check both full grids, allowing either orientation from the detector."""
    if last is None:
        return False
    for a, b in zip(last, current):
        travel = np.minimum.reduce([
            np.percentile(np.linalg.norm(a - q, axis=-1), 95)
            for q in (b, b[::-1])])
        if not np.isfinite(travel) or travel > 3.0:
            return False
    return True


def save_pair(root, index, images, metadata, descriptor):
    destination = root / f'pair_{index:03d}'
    with tempfile.TemporaryDirectory(dir=str(root), prefix='.staging_') as folder:
        pair = Path(folder) / 'pair'
        pair.mkdir()
        for name, image in zip(('first.png', 'second.png'), images):
            ok, encoded = cv2.imencode('.png', image)
            if not ok:
                raise RuntimeError('PNG encoding failed')
            (pair / name).write_bytes(encoded.tobytes())
        doc = dict(metadata, descriptor=descriptor.tolist())
        (pair / 'capture.json').write_text(json.dumps(doc) + '\n', encoding='utf-8')
        if destination.exists():
            raise FileExistsError(destination)
        pair.rename(destination)


def resume(root):
    descriptors, index, previous = [], 0, None
    folders = [d for d in root.glob('pair_*') if d.is_dir() and d.name[5:].isdigit()]
    for folder in sorted(folders, key=lambda d: int(d.name[5:])):
        meta = _record(folder)
        if not meta or 'descriptor' not in meta or not all(
                (folder / fn).is_file() for fn in ('first.png', 'second.png')):
            raise ValueError(f'cannot resume {folder}, use a new capture directory')
        descriptors.append(np.asarray(meta['descriptor']))
        index = int(folder.name[5:])
        previous = meta
    return descriptors, index, previous


def collect(command, stream, args, stop):
    root = args.directory
    root.mkdir(parents=True, exist_ok=True)
    previous, index, old = resume(root)
    start = time.monotonic()
    last_log = start - 3
    last = None
    while not stop() and len(previous) < args.target and time.monotonic()-start < args.duration:
        frame, meta = grab(command, stream)
        if old and (meta['timestamp_us'] <= old['timestamp_us'] or not
                    0 < ((meta['frame_id'] - old['frame_id']) & 0xffffffff) < 0x80000000):
            raise RuntimeError('stale frame or changed clock, check capture and start a new directory')
        old = meta
        if args.preview:
            temp = root / 'latest.jpg.tmp'
            temp.write_bytes(cv2.imencode('.jpg', frame)[1].tobytes())
            try:
                temp.replace(root / 'latest.jpg')
            except PermissionError:
                # A Windows preview reader may still hold the previous JPEG.
                # Never let a dropped preview discard the calibration pair.
                if not (root / 'latest.jpg').is_file():
                    raise
        images = np.hsplit(frame, 2)
        points = tuple(detect(eye, fast=True) for eye in images)
        reason, desc = check_pair(*points, previous)
        if reason:
            last = None
        elif not stationary(last, points):
            last = points
            reason = 'hold_still'
        else:
            index += 1
            save_pair(root, index, images, meta, desc)
            previous.append(desc)
            last = None
            reason = 'move_to_new_pose'
            print(f"saved {index} frame {meta['frame_id']} center {desc[0].mean(axis=0).round(1)}",
                  flush=True)
        now = time.monotonic()
        if now - last_log >= 3:
            print(f'{now-start:.1f}s  pairs {len(previous)}/{args.target}  {reason}', flush=True)
            last_log = now
        time.sleep(.12)
    print(f'{len(previous)} pairs in {root}', flush=True)


def ssh_command(args, *, preview=False):
    if not args.host or args.host.startswith('-') or any(c.isspace() for c in args.host):
        raise ValueError('expected a single SSH destination')
    remote = 'cd ' + shlex.quote(args.remote) + ' && '
    if args.sudo:
        remote += 'sudo -n '
    remote += 'python3 calibration/grab_preview.py' if preview else 'python3 calibration/grab.py'
    return ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=5',
            '-o', 'ServerAliveCountMax=3', args.host, remote]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', help='SSH destination with existing key and verified host key')
    parser.add_argument('remote', help='VGA60 directory on board containing board/ and calibration/')
    parser.add_argument('directory', type=Path, help='local dataset root')
    parser.add_argument('--sudo', action='store_true', help='use noninteractive sudo on board')
    parser.add_argument('--duration', type=int, default=150, help='maximum seconds')
    parser.add_argument('--target', type=int, default=40, help='total pairs including existing pairs')
    parser.add_argument('--preview', action='store_true', help='update latest.jpg, without opening a GUI')
    args = parser.parse_args()
    if args.duration <= 0 or args.target <= 0:
        parser.error('duration and target must be positive')
    cv2.setNumThreads(2)
    stopping = False

    def request_stop(*_):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, request_stop)
    # Keep the SSH client alive on Ctrl+C until the current frame has drained.
    with subprocess.Popen(ssh_command(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)) as proc:
        try:
            collect(proc.stdin, proc.stdout, args, lambda: stopping)
        finally:
            try:
                proc.communicate(b'stop\n', timeout=35)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.communicate()
                raise RuntimeError('SSH shutdown timed out. Inspect DMA before retrying')
        if proc.returncode:
            raise SystemExit(f'SSH or grab.py exited with code {proc.returncode}')


if __name__ == '__main__':
    main()
