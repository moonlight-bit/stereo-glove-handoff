"""Timing harness for the actual ARM path and deterministic replay."""

import argparse
import time
from pathlib import Path

import numpy as np
from vision import Model


def replay(path):
    with np.load(str(path)) as f:
        pixels = f["pixels"]
        rows = f["rows"]
    if len(rows) != len(pixels):
        raise ValueError("pair count mismatch")
    for i, buf in enumerate(pixels):
        seq, us = rows[i, :2]
        yield int(seq), int(us), buf, None


def bench(gen, net, frames):
    last = first = None
    samples = []
    gaps = 0
    hits = [0, 0, 0, 0]
    start = time.monotonic()
    for seq, us, buf, mask in gen:
        t = time.monotonic()
        label, _score, _, _ = net.detect(buf, mask)
        samples.append((time.monotonic() - t) * 1000)
        hits[label + 1] += 1
        if first is None:
            first = us
        if last is not None:
            jump = (seq - last) & 0xFFFFFFFF
            if not 0 < jump < 2**31:
                raise ValueError("wrong order")
            gaps += jump - 1
        last = seq
        if len(samples) >= frames:
            break
    dt = time.monotonic() - start
    print(
        "frames",
        len(samples),
        "gaps",
        gaps,
        "source_hz",
        round((len(samples) - 1) * 1e6 / (us - first), 3),
        "processing_hz",
        round(len(samples) / dt, 3),
        "ms_p50_p95",
        np.percentile(samples, [50, 95]).tolist(),
        "counts",
        hits,
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model", type=Path, default=Path(__file__).with_name("model.npz"))
    p.add_argument("--frames", type=int, default=400)
    p.add_argument("--take", type=Path)
    a = p.parse_args()
    net = Model(a.model, native=not a.take)
    if a.take:
        bench(replay(a.take), net, a.frames)
    else:
        from camera import camera

        with camera(net.bhn) as pairs:
            bench(pairs, net, a.frames)
