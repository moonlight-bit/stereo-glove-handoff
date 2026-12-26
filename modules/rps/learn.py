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


def frames(rows):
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
            item = shape(tile)
        else:
            m = cv2.getRotationMatrix2D((80, 70), angle, 1.0)
            rotated = cv2.warpAffine(canvas, m, (160, 140), flags=cv2.INTER_NEAREST)
            item = shape(rotated)
        if item is None:
            if not out:
                return None
            out.append(out[0])
        else:
            out.append(item[0])
    return out


def train(rows, pixels, masks, dest, skip=()):
    demos = [[[] for j in range(3)] for k in range(2)]
    for index in range(9):
        if index in skip:
            continue
        ids = np.flatnonzero(frames(rows) & (rows[:, 3] == index))
        if len(ids) < 8:
            raise ValueError("missing gesture " + str(index + 1))
        label = int(rows[ids[0], 4])
        fs = [
            features(bgr(pixels[i]), None if masks is None else masks[i])[1]
            for i in ids
        ]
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
    np.savez(
        dest,
        examples=np.asarray(demos, dtype="f").reshape(2, 3, -1, 325),
        radius=np.array([62.0, 91.0, 94.0]),
        bhn=masks is not None,
    )


def evaluate(rows, pixels, masks, file):
    net = Model(file)
    result = []
    for i, buf in enumerate(pixels):
        result.append(net.describe(bgr(buf), None if masks is None else masks[i])[:2])
    labels, conf = np.asarray(result).T
    for t in range(-1, 12):
        ix = rows[:, 3] == t
        if t >= 0:
            ix &= frames(rows)
        hist = np.bincount((labels[ix] + 1).astype(int), minlength=4)
        print(
            "initial" if t < 0 else t + 1,
            "target",
            int(rows[ix][0, 4]),
            "counts -/R/S/P",
            hist,
            "score",
            round(float(np.mean(conf[ix])), 3),
        )
    val = frames(rows) & (rows[:, 3] >= 9)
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
    a = p.parse_args()
    data = load(a.take)
    train(*data, a.out, [v - 1 for v in a.skip])
    evaluate(*data, a.out)
