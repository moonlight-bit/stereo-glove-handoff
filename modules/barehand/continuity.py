"""Visual-only short gap estimates. Raw XYZ always retains missing points as NaN."""

import cv2
import numpy as np

TIPS = [4, 8, 12, 16, 20]


class TipPreview:
    def __init__(self, K, D):
        self.K, self.D = K, D
        self.history = {}

    def step(self, us, uv, xyz, names):
        shown = xyz[:, TIPS].copy()
        for i, hand in enumerate(xyz):
            key = names[i]
            if not key or list(names).count(key) != 1:
                continue
            good = np.isfinite(hand[:, 2])
            if good.sum() < 8:
                continue
            depth = np.nanmedian(hand[:, 2])
            tip = uv[i, TIPS]
            measured = good[TIPS]
            if key not in self.history:
                self.history[key] = (
                    np.full(5, -1000000, dtype=np.int64),
                    np.zeros((5, 2)),
                    np.zeros(5),
                    np.zeros(5),
                )
            ts, xy, prevz, base = self.history[key]
            age = us - ts
            # At 64 Hz, 50 ms covers at most three previous source intervals.
            use = (~measured) & (age > 0) & (age <= 50000) & (np.abs(depth - base) < 40)
            use &= np.all((tip >= 0) & (tip < [640, 480]), axis=1)
            use &= np.linalg.norm(tip - xy, axis=1) < 36
            if use.any():
                rays = cv2.undistortPoints(tip[use, None, :], self.K, self.D).reshape(
                    -1, 2
                )
                z = prevz[use] + depth - base[use]
                shown[i, use] = np.column_stack((rays * z[:, None], z))
            ts[measured] = us
            xy[measured] = tip[measured]
            prevz[measured] = hand[TIPS, 2][measured]
            base[measured] = depth
        return shown
