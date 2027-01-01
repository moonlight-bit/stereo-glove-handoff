"""Build user-specific shape templates. Hold out complete throws 10-12."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from vision import Model, bgr, features, shape


def load(path):
    with np.load(path) as z:
        rows = z["rows"]
        pixels = z["pixels"]
        bhn = bool(z["bhn"]) if "bhn" in z.files else False
        masks = (
            np.unpackbits(z["masks"], axis=1, bitorder="little").reshape(-1, 60, 160)
            if bhn
            else None
        )
    if not (np.diff(rows[:, 1]) > 0).all():
        raise ValueError("out-of-order samples")
    return rows, pixels, masks


def entry_take(path):
    with np.load(path) as z:
        return "entry" in z.files and bool(z["entry"])


def frames(rows, entry=False):
    if entry:
        dt = rows[:, 2] - 4.1 - rows[:, 3] * 3.6
        return (rows[:, 4] >= 0) & (dt > 1.04) & (dt < 1.91)
    # The first second allows for the cue and human response.
    return (
        (rows[:, 4] >= 0)
        & ((rows[:, 2] - 3.5 - rows[:, 3] * 2.6) >= 1.93)
        & ((rows[:, 2] - 3.5 - rows[:, 3] * 2.6) < 2.52)
    )


ANGLES = (0, -16, 16, -32, 32)


def variants(tile):
    # Preserve normalised contour descriptors while varying wrist angle.
    canvas = cv2.copyMakeBorder(tile, 40, 40, 40, 40, cv2.BORDER_CONSTANT)
    out = []
    for angle in ANGLES:
        if not angle:
            item = shape(tile, 2)
        else:
            m = cv2.getRotationMatrix2D((80, 70), angle, 1.0)
            rotated = cv2.warpAffine(canvas, m, (160, 140), flags=cv2.INTER_NEAREST)
            item = shape(rotated, 2)
        if item is None:
            if not out:
                return None
            out.append(out[0])
        else:
            out.append(item[0])
    return out


def train(rows, pixels, masks, dest, skip=(), entry=False, prior=None):
    demos = [[[] for j in range(3)] for k in range(2)]
    sizes = [[], [], []]
    for index in range(9):
        if index in skip:
            continue
        ids = np.flatnonzero(frames(rows, entry) & (rows[:, 3] == index))
        if len(ids) < 8:
            raise ValueError("missing gesture " + str(index + 1))
        label = int(rows[ids[0], 4])
        fs = [
            features(bgr(pixels[i]), None if masks is None else masks[i])[1]
            for i in ids
        ]
        sizes[label].extend(cv2.countNonZero(f) for f in fs)
        for side in (0, 1):
            vals = [variants(eye[:, side * 80 : side * 80 + 80]) for eye in fs]
            vals = [v for v in vals if v is not None]
            if len(vals) < len(ids) * 0.6:
                raise ValueError(f"no hand in training throw {index + 1} eye {side}")
            mid = np.median(vals, axis=0)
            demos[side][label].append(mid)
    for demo in demos:
        for cls in demo:
            if len(cls) < 2:
                raise ValueError("require at least two gestures per class")
            while len(cls) < 3:
                cls.append(cls[-1])
    examples = np.asarray(demos, dtype="f").reshape(2, 3, -1, 325)
    if prior:
        base = Model(prior)
        if base.version != 2 or base.bhn != (masks is not None):
            raise ValueError("different template version")
        examples = np.concatenate([examples, base.examples], axis=2)
    # Use only this camera placement's training throws. Reject ordinary
    # scissors and only use the cue above the typical spread-hand size.
    spread = max(1.10 * np.percentile(sizes[1], 90), 1.03 * np.median(sizes[2]))
    print("Stereo area tie-break at", round(float(spread), 1))
    np.savez(
        dest,
        examples=examples,
        radius=np.array([74.0, 96.0, 101.0]),
        bhn=masks is not None,
        version=2,
        spread=float(spread),
    )


def evaluate(rows, pixels, masks, file, entry=False):
    net = Model(file)
    result = []
    for i, buf in enumerate(pixels):
        result.append(net.describe(bgr(buf), None if masks is None else masks[i])[:2])
    labels, conf = np.asarray(result).T
    for t in range(-1, 12):
        ix = rows[:, 3] == t
        if t >= 0:
            ix &= frames(rows, entry)
        hist = np.bincount((labels[ix] + 1).astype(int), minlength=4)
        print(
            t + 1,
            "target",
            int(rows[ix][0, 4]),
            "counts -/R/S/P",
            hist,
            "score",
            round(float(np.mean(conf[ix])), 3),
        )
    val = frames(rows, entry) & (rows[:, 3] >= 9)
    print("held-out correct", int((labels[val] == rows[val, 4]).sum()), int(val.sum()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("take", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument(
        "--skip",
        type=int,
        nargs="*",
        default=[],
        choices=range(1, 10),
        help="one-based cue numbers to exclude from calibration",
    )
    p.add_argument(
        "--prior",
        type=Path,
        help="optional earlier v2 templates, never use held-out gestures",
    )
    a = p.parse_args()
    entry = entry_take(a.take)
    data = load(a.take)
    train(*data, a.out, [v - 1 for v in a.skip], entry, a.prior)
    evaluate(*data, a.out, entry)
