"""Measure profile 5 over the VGA6 preview protocol without storing frames."""
import argparse
import json
import subprocess

import cv2
import numpy as np
from collect_vga import grab, ssh_command


def statistics(eye, previous):
    b, g, r = cv2.split(eye.astype(np.int16))
    # Median residuals on signed colour differences, before JPEG encoding.
    rg, bg = r - g, b - g
    residual = np.maximum(np.abs(rg - cv2.medianBlur(rg, 3)),
                          np.abs(bg - cv2.medianBlur(bg, 3)))
    change = cv2.absdiff(eye, previous).max(axis=2)
    return {
        'Y': cv2.cvtColor(eye, cv2.COLOR_BGR2GRAY).mean(),
        'chroma_outlier48_pct': 100 * np.mean(residual >= 48),
        'chroma_outlier100_pct': 100 * np.mean(residual >= 100),
        'p99_chroma_residual': np.percentile(residual, 99),
        'large_changes_pct': 100 * np.mean(change >= 64),
    }


def measure(command, stream, count):
    if count < 2:
        raise ValueError('Need at least two samples')
    rows = [[], []]
    previous = None
    for _ in range(count):
        frame, meta = grab(command, stream)
        eyes = np.hsplit(frame, 2)
        if previous is None:
            first = meta
        else:
            if meta['timestamp_us'] <= last['timestamp_us']:
                raise RuntimeError('Duplicate or reordered pair')
            for samples, eye, old in zip(rows, eyes, previous):
                samples.append(statistics(eye, old))
        previous, last = eyes, meta
    ticks = last['timestamp_us'] - first['timestamp_us']
    delta = (last['frame_id'] - first['frame_id']) & 0xffffffff
    return dict(mode=5, frames=count, source_hz=delta * 1e6 / ticks,
                eyes=[{k: round(float(np.median([r[k] for r in samples])), 4)
                       for k in samples[0]} for samples in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', help='SSH destination with known host key')
    parser.add_argument('remote', help='Staged AEC/PCLK directory on the board')
    parser.add_argument('--sudo', action='store_true', help='Use non-interactive sudo')
    parser.add_argument('--frames', type=int, default=20)
    args = parser.parse_args()
    cv2.setNumThreads(2)
    with subprocess.Popen(ssh_command(args, preview=True), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        try:
            result = measure(proc.stdin, proc.stdout, args.frames)
        finally:
            proc.stdin.close()
        if proc.wait():
            raise RuntimeError('Preview failed')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
