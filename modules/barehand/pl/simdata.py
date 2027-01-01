"""Generate deterministic RTL vectors. Optional source file never leaves the PC."""

import argparse
import json
from pathlib import Path

import numpy as np
from net import patches, predict


def make(out, recording):
    out.mkdir(exist_ok=True, parents=True)
    p = Path(__file__).with_name("weights.json")
    params = [np.array(v, dtype=np.int32) for v in json.loads(p.read_text())]
    frames = np.random.default_rng(3517).integers(
        0, 65536, (2, 240, 640), dtype=np.uint16
    )
    if recording:
        with recording.open("rb") as f:
            f.seek(512 * 307220)
            magic = f.read(20)
            assert magic[:4] == b"BH01" and magic[-4:] == b"\x02\0\0\0"
            frames[1] = np.fromfile(f, dtype="<u2", count=153600).reshape(240, 640)
    gold = []
    for frame in frames:
        mask = predict(patches(frame), params)
        counts = int(mask[:, :80].sum()) + (int(mask[:, 80:].sum()) << 16)
        gold.append(counts)
        gold.extend(np.packbits(mask.ravel(), bitorder="little").view("<u4").tolist())
    np.savetxt(out / "target.mem", gold, fmt="%08x")
    np.savetxt(out / "test565.mem", frames.ravel(), fmt="%04x")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--recording", type=Path)
    a = p.parse_args()
    make(a.out, a.recording)
