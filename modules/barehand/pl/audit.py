"""Audit a single BH01 take and its BM01 PL maps. Optional MP tracks are weak labels."""

import argparse
import json
from pathlib import Path

import numpy as np
from net import patches, predict

COMMON = [("magic", "S4"), ("seq", "<u4"), ("us", "<u8"), ("step", "<u4")]


def load_pair(raw):
    data = np.memmap(
        raw, dtype=np.dtype(COMMON + [("image", "<u2", (240, 640))]), mode="r"
    )
    maps = np.memmap(
        raw.with_suffix(".bhn"),
        dtype=np.dtype(COMMON + [("bits", "u1", (1200,))]),
        mode="r",
    )
    if (
        len(data) != len(maps)
        or len(data) < 2
        or not np.all(data["magic"] == b"BH01")
        or not np.all(maps["magic"] == b"BM01")
        or not np.all(data["step"] == 2)
        or any(not np.array_equal(data[k], maps[k]) for k in ("seq", "us", "step"))
    ):
        raise ValueError("mismatched files or wrong sampling step")
    return data, np.unpackbits(maps["bits"], axis=1, bitorder="little").reshape(
        -1, 60, 160
    ).astype(bool)


def run(raw, track, margin=0):
    data, masks = load_pair(raw)
    jumps = np.diff(data["seq"])
    if not ((jumps > 0) & (jumps < 2**31)).all() or not np.all(
        data["us"][1:] > data["us"][:-1]
    ):
        raise ValueError("non-monotonic stream")
    weights = [
        np.asarray(x, np.int32)
        for x in json.loads(Path(__file__).with_name("weights.json").read_text())
    ]
    for i, (img, m) in enumerate(zip(data["image"], masks, strict=True)):
        errors = int(np.count_nonzero(predict(patches(img), weights) != m))
        if errors:
            raise ValueError(f"PL differs by {errors} cells in pair {i}")
    n = len(data)
    result = {
        "frames": n,
        "wrong_bits": 0,
        "verify_bits": masks.size,
        "positive": int(masks.sum()),
        "gaps": int((jumps - 1).sum()),
        "source_hz": (n - 1) * 1e6 / int(data["us"][-1] - data["us"][0]),
        "R_L_median": np.median(
            masks.reshape(n, 60, 2, 80).sum(axis=(1, 3)), axis=0
        ).tolist(),
    }
    if track:
        import cv2
        from train import label

        kernel = np.ones((2 * margin + 1, 2 * margin + 1), np.uint8)

        with np.load(track) as src:
            rows = src["rows"]
            uv = src["uv"]
        if (
            len(uv) != n
            or not np.array_equal(data["seq"], rows[:, 0])
            or not np.array_equal(data["us"], rows[:, 1])
        ):
            raise ValueError("teacher frames do not match PL frames")
        tp = fp = fn = eyes = 0
        tip_count = np.zeros(3, np.int64)
        for mask, pts in zip(masks, uv, strict=True):
            for m, eye in zip(np.hsplit(mask, 2), pts, strict=True):
                target = label(eye)
                if not target.any():
                    continue
                if margin:
                    # Expand each eye separately. Never leak candidates across the stereo seam.
                    m = cv2.dilate(m.astype(np.uint8), kernel).astype(bool)
                eyes += 1
                tp += int(np.sum(m & target))
                fn += int(np.sum(~m & target))
                fp += int(np.sum(m & ~target))
                for x, y in eye[:, [4, 8, 12, 16, 20]].reshape(-1, 2):
                    if 0 <= x < 640 and 0 <= y < 480:
                        a, b = int(y // 8), int(x // 8)
                        tip_count += [
                            1,
                            int(m[a, b]),
                            int(m[max(0, a - 1) : a + 2, max(0, b - 1) : b + 2].any()),
                        ]
        result["weak_labels_on_detected_eyes"] = {
            "eye_frames": eyes,
            "pc_margin_cells": margin,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "iou": tp / (tp + fn + fp) if eyes else None,
            "tips_total_exact_near": tip_count.tolist(),
        }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("recording", type=Path)
    p.add_argument("--track", type=Path)
    p.add_argument(
        "--margin",
        type=int,
        choices=range(4),
        default=0,
        help="extra cells on each side in PC evaluation only",
    )
    opt = p.parse_args()
    print(json.dumps(run(opt.recording, opt.track, opt.margin), indent=2))
