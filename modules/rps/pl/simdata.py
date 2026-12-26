"""Golden raw stereomasks. Use --take for the last three entry trials, locally."""

import argparse
from pathlib import Path

import cv2
import numpy as np


def reference(buf):
    pair = cv2.cvtColor(buf.view(np.uint8).reshape(120, 320, 2), cv2.COLOR_BGR5652BGR)

    def mask(img):
        small = cv2.resize(img, (80, 60), interpolation=cv2.INTER_AREA)
        ycc = cv2.cvtColor(
            cv2.blur(small, (3, 3), borderType=cv2.BORDER_REPLICATE),
            cv2.COLOR_BGR2YCrCb,
        )
        raw = cv2.inRange(ycc, (40, 133, 75), (254, 168, 131))
        raw[48:][ycc[48:, :, 1] < 136] = 0
        return raw != 0

    out = np.hstack([mask(pair[:, :160]), mask(pair[:, 160:])])
    counts = int(out[:, :80].sum()) | (int(out[:, 80:].sum()) << 16)
    words = np.packbits(out.ravel(), bitorder="little").view("<u4")
    return np.asarray([counts, *words], dtype=np.uint32)


def generate(out, take=None):
    rng = np.random.default_rng(565)
    pairs = rng.integers(0, 65536, (4, 120, 320), dtype=np.uint16)
    # A pure channel transition directly on the mid-line tests seam clamping.
    pairs[0, :, 150:160] = 0xAC30
    pairs[0, :, 160:170] = 0x001F
    if take:
        with np.load(take, allow_pickle=False) as z:
            if not bool(z["entry"]):
                raise ValueError("requires --entry calibration")
            rows = z["rows"]
            ids = [
                int(np.argmin(abs(rows[:, 2] - (4.1 + j * 3.6 + 1.45))))
                for j in (9, 10, 11)
            ]
            if not np.all(rows[ids, 3] == [9, 10, 11]):
                raise ValueError("incomplete capture")
            pairs[1:] = z["pixels"][ids]
    else:
        pairs[1, :, :160] = 0
        pairs[1, :, 160:] = 0xAC30
        pairs[2, :, :160] = 0xAC30
        pairs[2, :, 160:] = 0xFFFF
        pairs[3] = np.repeat(np.repeat(pairs[3, :20, :40], 6, 0), 8, 1)
    raw = np.full((4, 240, 640), 0xF81F, dtype=np.uint16)
    raw[:, ::2, ::2] = pairs
    target = np.stack([reference(pair) for pair in pairs])
    np.savetxt(out / "test565.mem", raw.ravel(), "%04x")
    np.savetxt(out / "target.mem", target.ravel(), "%08x")
    print("4 pairs right/left", [(int(c) & 65535, int(c) >> 16) for c in target[:, 0]])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--take", type=Path)
    args = p.parse_args()
    generate(args.out, args.take)
