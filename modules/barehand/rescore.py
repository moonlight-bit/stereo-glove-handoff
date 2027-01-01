"""Re-evaluate nested detections and display estimates on a saved timed trial.

No video decoding. All rates use the original measurement clock.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from bare import Stereo, metrics, reject_nested
from continuity import TIPS, TipPreview


def rescore(path):
    previous = json.loads((path / "report.json").read_text())
    if "trial_begin" not in previous:
        raise ValueError("expected a completed --view trial")
    with np.load(path / "track.npz") as data:
        uv, xyz, names, li, rows = (
            data[k] for k in ("uv", "xyz", "labels", "left_index", "rows")
        )
    stereo = Stereo()
    preview = TipPreview(*stereo.views[0][:2])
    elapsed = rows[:, 2] - previous["trial_begin"]
    result = []
    for old, q, h, labels, index in zip(rows, uv, xyz, names, li, strict=True):
        pairs = [
            (j, index[j], points, np.isfinite(points[:, 2]), None)
            for j, points in enumerate(h)
            if np.isfinite(points[:, 2]).any()
        ]
        eyes = [[(u, None, 0.0) for u in side] for side in q]
        keep = reject_nested(pairs, eyes)
        if len(keep) < len(pairs):
            h[1 - keep[0][0]] = np.nan
        ok = np.isfinite(h[:, :, 2])
        est = preview.step(int(old[1]), q[0], h, labels[0])
        tips = ok[:, TIPS]
        shown = np.isfinite(est[:, :, 2])
        result.append(
            [
                *old[:7],
                len(keep),
                ok.sum(),
                tips.sum(),
                int(old[10] and len(keep) == 2),
                int(tips.all(axis=1).any()),
                int(shown.all(axis=1).any()),
                int(shown.all()),
            ]
        )
    new = np.asarray(result)

    def part(x, y):
        return metrics(new[(elapsed >= x) & (elapsed < y)])

    return {
        "clock": "original, no new inference",
        "trial": part(0, 16),
        "stages": [part(0, 5), part(5, 10), part(10, 16)],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    print(json.dumps(rescore(p.parse_args().path), indent=2))
