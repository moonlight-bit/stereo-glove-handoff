"""Train an 8-pixel stride hand region classifier from local MP pseudo-labels."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from net import CHANNELS, patches, predict, write_rtl


def label(uv):
    """Rasterise only the visible support of a predicted palm and five fingers."""
    mask = np.zeros((240, 320), np.uint8)
    for u in uv:
        if not np.isfinite(u).all():
            continue
        p = np.rint(u * 0.5).astype(np.int32)
        span = np.linalg.norm(p[9] - p[0])
        if span < 20:
            continue
        cv2.fillConvexPoly(mask, cv2.convexHull(p[[0, 1, 2, 5, 9, 13, 17]]), 1)
        radius = int(np.clip(span * 0.13, 5, 15))
        for j in [1, 5, 9, 13, 17]:
            cv2.polylines(mask, [p[j : j + 4]], False, 1, 2 * radius)
        cv2.polylines(mask, [p[[0, 1, 2, 5, 9, 13, 17]]], True, 1, radius * 2)
    return mask.reshape(60, 4, 80, 4).mean(axis=(1, 3)) >= 0.5


def get_data(raw, track):
    with np.load(track) as d:
        rows = d["rows"]
        uv = d["uv"]
    fmt = np.dtype(
        [
            ("magic", "S4"),
            ("frame", "<u4"),
            ("us", "<u8"),
            ("step", "<u4"),
            ("image", "<u2", (240, 640)),
        ]
    )
    data = np.memmap(raw, mode="r", dtype=fmt)
    if (
        len(data) != len(uv)
        or not np.all(data["frame"] == rows[:, 0])
        or not np.all(data["us"] == rows[:, 1])
        or not np.all(data["step"] == 2)
        or not np.all(data["magic"] == b"BH01")
    ):
        raise ValueError("expected identical unskipped BH01 recording and tracks")
    for i in range(0, len(data), 6):
        tags = np.concatenate([label(u) for u in uv[i]], axis=1)
        yield i, patches(data[i]["image"]), tags


def train(data):
    rng = np.random.default_rng(713)
    xx, yy = [], []
    for i, x, y in data:
        if i >= 640:
            continue
        x = x.reshape(-1, 48)
        y = y.reshape(-1)
        for value in [0, 1]:
            select = np.flatnonzero(y == value)
            if select.size < 32:
                continue
            ix = rng.choice(select, 256)
            xx.append(x[ix])
            yy.append(y[ix])
    x = np.concatenate(xx).astype("f") / 32
    y = np.concatenate(yy).astype("f")[:, None]
    weights = [
        rng.normal(0, 0.16, (48, CHANNELS)).astype("f"),
        np.zeros(CHANNELS, "f"),
        rng.normal(0, 0.3, (CHANNELS, 1)).astype("f"),
        np.zeros(1, "f"),
    ]
    m = [0] * 4
    v = [0] * 4
    for step in range(1, 1801):
        j = rng.integers(len(x), size=512)
        inputs = x[j]
        h = np.maximum(0, inputs @ weights[0] + weights[1])
        p = h @ weights[2] + weights[3]
        e = (1 / (1 + np.exp(-np.clip(p, -40, 40))) - y[j]) / len(j)
        dh = (e @ weights[2].T) * (h > 0)
        grads = [inputs.T @ dh, dh.sum(axis=0), h.T @ e, e.sum(axis=0)]
        for k, grad in enumerate(grads):
            m[k] = m[k] * 0.9 + 0.1 * grad
            v[k] = v[k] * 0.999 + 0.001 * grad**2
            weights[k] -= (
                (0.008 if step < 1400 else 0.002)
                * m[k]
                / (1 - 0.9**step)
                / (np.sqrt(v[k] / (1 - 0.999**step)) + 1e-7)
            )
    a, b, c, d = weights
    s = 126 / abs(a).max()
    t = 126 / abs(c).max()
    # Four fractional bits removed between layers, larger logit threshold for rare positives.
    params = [
        np.rint(a * s),
        np.rint(b * s * 32),
        np.rint(c * t).reshape(-1),
        np.rint((d - 1.35) * s * 32 * t / 16),
    ]
    return [par.astype(np.int32) for par in params]


def score(dataset, params, holdout):
    tp = fp = fn = tn = frames = 0
    for i, x, y in dataset:
        if (i >= 640) != holdout:
            continue
        p = predict(x, params)
        frames += 1
        tp += int((p & y).sum())
        fp += int((p & ~y).sum())
        fn += int((~p & y).sum())
        tn += int((~p & ~y).sum())
    return {
        "frames": frames,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "iou": tp / max(1, tp + fp + fn),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("recording")
    p.add_argument("track")
    p.add_argument("out", type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    data = list(get_data(a.recording, a.track))
    params = train(data)
    for holdout in (False, True):
        print("holdout", holdout, score(data, params, holdout), flush=True)
    (a.out / "weights.json").write_text(
        json.dumps([z.tolist() for z in params], separators=(",", ":")) + "\n"
    )
    write_rtl(params, a.out / "bh_weights.vh")
