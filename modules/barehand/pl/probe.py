"""PC-side BN01 test. No image recording. Cross-check every Nth live pair."""

import argparse
import json
import socket
import sys
import time
from pathlib import Path

import numpy as np
from net import patches, predict

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from wire import receive


def probe(sock, frames, stride):
    params = [
        np.asarray(x, np.int32) for x in json.loads((HERE / "weights.json").read_text())
    ]
    received = []
    checked = gaps = positive = 0
    for i in range(frames):
        (seq, stamp, step, pixels), mask = receive(sock, cnn=True)
        now = time.perf_counter()
        if i:
            delta = (seq - received[-1][0]) & 0xFFFFFFFF
            if delta == 0 or delta >= 2**31 or stamp <= received[-1][1]:
                raise ValueError("non-monotonic stream")
            gaps += delta - 1
        nr, nl = int(mask[:, :80].sum()), int(mask[:, 80:].sum())
        received.append((seq, stamp, now, nr, nl))
        if not i % stride:
            pix = pixels.view("<u2").reshape(pixels.shape[:2])
            sample = pix[:: 2 // step, :: 2 // step]
            ref = predict(patches(sample), params)
            wrong = int(np.count_nonzero(ref != mask))
            if wrong:
                raise ValueError(f"frame {seq} has {wrong} wrong neural bits")
            checked += mask.size
            positive += nr + nl
    data = np.asarray(received)
    return {
        "frames": frames,
        "gaps": gaps,
        "verify_bits": checked,
        "verify_positive": positive,
        "board_hz": (frames - 1) * 1e6 / (received[-1][1] - received[0][1]),
        "rx_hz": (frames - 1) / (received[-1][2] - received[0][2]),
        "R_L_cells_p05_p50_p95": np.percentile(
            data[:, 3:], [5, 50, 95], axis=0
        ).tolist(),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="192.168.137.99")
    p.add_argument("--frames", type=int, default=640)
    p.add_argument("--every", type=int, default=16)
    a = p.parse_args()
    if a.frames < 2 or a.every < 1:
        p.error("invalid frame count or stride")
    with socket.create_connection((a.host, 47128), timeout=15) as sock:
        print(json.dumps(probe(sock, a.frames, a.every)))
