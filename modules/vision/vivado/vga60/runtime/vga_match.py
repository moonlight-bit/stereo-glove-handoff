"""Sparse VGA stereo. Input order is DDR first half (R) then second half (L).

Python 3.6. No frame copies or full-image transforms. Angles are unsigned
between adjacent links, in degrees, with a straight finger at zero.
"""
import math
from pathlib import Path
import sys

import cv2
import numpy as np

_LEGACY = Path(__file__).resolve().parents[2] / 'optimized_xyz/software/marker_ingress_v2'
if str(_LEGACY) not in sys.path:
    sys.path.insert(0, str(_LEGACY))
from dual_track import chains, match
from sticker_track import candidates, COLORS


class SparseGeometry:
    """Horizontal cv2.stereoRectify projections, translated in millimetres."""

    def __init__(self, npz_path):
        with np.load(str(npz_path), allow_pickle=False) as d:
            if tuple(d['image_size']) != (640, 480) or float(d['square_mm']) != 25.0:
                raise ValueError('Expected VGA calibration with 25 mm squares')
            if 'eye_order' in d and tuple(d['eye_order']) != ('R', 'L'):
                raise ValueError('Expected DDR eye order R, L')
            self.views = [tuple(np.ascontiguousarray(d[key+i], dtype=np.float64)
                                for key in ('K', 'D', 'R', 'P')) for i in ('1', '2')]
            rotation, baseline = d['R'], d['T'].reshape(3)
        for k, dist, r, p in self.views:
            if (k.shape != (3, 3) or r.shape != (3, 3) or p.shape != (3, 4)
                    or dist.size not in (4, 5, 8, 12, 14)
                    or min(k[0,0], k[1,1], p[0,0], p[1,1]) <= 0
                    or not all(np.isfinite(x).all() for x in (k, dist, r, p))):
                raise ValueError('Invalid calibration matrices')
        r1, p1 = self.views[0][2:]
        r2, p2 = self.views[1][2:]
        # Rectified x2 - x1 = (cx2 - cx1) + P2[0,3]/Z. In this rig
        # camera 1 is hardware R, so positive Z requires positive disparity.
        expected = np.array([[p1[0,0], 0., p1[0,2], 0.],
                             [0., p1[1,1], p1[1,2], 0.],
                             [0., 0., 1., 0.]])
        if not np.allclose(p1, expected):
            raise ValueError('Unsupported camera 1 projection')
        expected[0,2] = p2[0,2]
        expected[0,3] = p2[0,3]
        if (not np.allclose(p2, expected) or p2[0,3] <= 0 or baseline[0] <= 0
                or not np.allclose(r2.dot(rotation), r1, atol=1e-5)
                or not np.allclose(r2.dot(baseline), [p2[0,3]/p2[0,0], 0., 0.],
                                   atol=1e-4)):
            raise ValueError('Expected rectified horizontal R,L stereo in mm')
        self.fx, self.fy = float(p1[0,0]), float(p1[1,1])
        self.cx, self.cy = float(p1[0,2]), float(p1[1,2])
        self.delta_cx, self.fb = float(p2[0,2]-p1[0,2]), float(p2[0,3])
        self.unrotate = r1.T.tolist()
        # Estimate expected sticker area in raw, not rectified, pixels.
        k1, k2 = self.views[0][0], self.views[1][0]
        self.area_scale = math.pi * 16.0 * math.sqrt(k1[0,0]*k1[1,1]*k2[0,0]*k2[1,1])

    def rectify(self, side, groups):
        k, dist, r, p = self.views[side]
        xy = np.asarray([a[1:3] for g in groups for a in g], dtype=np.float64)
        uv = cv2.undistortPoints(xy.reshape(-1, 1, 2), k, dist, R=r, P=p)
        points = uv.reshape(-1, 2).tolist()
        i, j = len(groups[0]), len(groups[0])+len(groups[1])
        return points[:i], points[i:j], points[j:]

    def xyz(self, u, v):
        disparity = v[0] - u[0] - self.delta_cx
        if not disparity > 1e-6:
            return None
        z = self.fb / disparity
        x = (u[0] - self.cx)*z / self.fx
        y = (0.5*(u[1]+v[1]) - self.cy)*z / self.fy
        # Transform rectified rays back to the first optical frame.
        a, b, c = self.unrotate
        depth = c[0]*x + c[1]*y + c[2]*z
        if not 140. < depth < 850.:
            return None
        return [a[0]*x + a[1]*y + a[2]*z, b[0]*x + b[1]*y + b[2]*z, depth]


def _visible(rows, glare=False):
    # The reused 720-line candidate selector checks shape and area as well.
    for row in rows:
        x, y, w, h = row['bbox']
        if (0 < x and 0 < y and x+w < 640 and y+h < 480
                and x <= row['u'] < x+w and y <= row['v'] < y+h
                and 28 <= row['area_px'] <= min(2000, w*h)):
            if glare:
                # Under AEC a red, green or blue disc can have a nearly white
                # centre. Use the measured rim only if it is close to round,
                # centred and complete in this eye. Preserve PL area for
                # cross-eye checks and never alter the input trace.
                fill = row['area_px'] / (w*h)
                cx, cy = x + .5*(w-1), y + .5*(h-1)
                if (row['color'] in ('red', 'green', 'blue') and .18 <= fill < .57
                        and min(w, h) >= 10 and min(w, h) > .70*max(w, h)
                        and abs(row['u']-cx) < .20*w and abs(row['v']-cy) < .20*h):
                    yield dict(row, u=cx, v=cy)
                    continue
                if fill < .36:
                    continue
            yield row


def _pairs(groups, geo, single, sparse_l=False, right=None):
    rect = (right if right is not None else geo.rectify(0,groups[0]), geo.rectify(1,groups[1]))
    bins = []
    for color in range(3):
        paired = []
        for i, a in enumerate(groups[0][color]):
            u = rect[0][color][i]
            for j, b in enumerate(groups[1][color]):
                v = rect[1][color][j]
                dy = abs(u[1]-v[1])
                if not dy <= 2.5:
                    continue
                ratio = abs(math.log(a[3]/b[3]))
                if ratio >= (1.65 if sparse_l else 1.5 if single else 1.1):
                    continue
                xyz = geo.xyz(u, v)
                if xyz is None:
                    continue
                fill = math.sqrt(a[3]*b[3]) * xyz[2]**2 / geo.area_scale
                if not .16 < fill < 2.5:
                    continue
                cost = .35*dy + .6*ratio + .55*abs(math.log(fill))
                if single:
                    cost -= .5*(a[0] + b[0])
                paired.append((cost, xyz, (color, i), (color, j), a[1:3], b[1:3]))
        bins.append(sorted(paired, key=lambda pair: pair[0])[:5])
    return bins


def _angle(pts):
    a, b, c = pts
    x, y, z = (b[i]-a[i] for i in range(3))
    u, v, w = (c[i]-b[i] for i in range(3))
    # atan2 is well conditioned for almost straight links.
    cross = math.sqrt((y*w-z*v)**2 + (z*u-x*w)**2 + (x*v-y*u)**2)
    return math.degrees(math.atan2(cross, x*u+y*v+z*w))


class Matcher:
    """One stateful matcher per stream. Never returns previously seen points."""

    def __init__(self, npz_path, mode, sparse_l=False, glare=False, allow_gbr=False):
        if glare and sparse_l:
            raise ValueError('Glare mode requires two PL region tables')
        self.glare = glare
        self.allow_gbr = allow_gbr
        if mode not in ('index', 'middle', 'dual'):
            raise ValueError('Unsupported joint mode')
        self.geo = SparseGeometry(npz_path)
        self.sparse_l = sparse_l
        self.single = mode != 'dual'
        self.names = (mode,) if self.single else ('index', 'middle')
        self.prev = (None, None)
        self.uv = None
        self.locked = None
        self.prepared = None

    def prepare_right(self, rows, errors):
        """Process the validated right table while PL scans the left image."""
        self.prepared = None
        if not errors and not self.single:
            bins = candidates(_visible(rows,self.glare), None, .18 if self.glare else .36)
            uv = self.geo.rectify(0,bins) if all(bins) else None
            self.prepared = rows,bins,uv

    def process(self, raw, now):
        prepared,self.prepared = self.prepared,None
        right = None
        out = dict(degrees={}, status='hardware', xyz_mm={}, uv={})
        if len(raw) != 2 or any(errors for _, errors in raw):
            return out
        fresh = self.locked is not None and 0 <= now-self.locked < (.22 if self.single else .32)
        prev = self.prev if fresh else (None, None)
        groups = []
        for eye, (rows, _) in enumerate(raw):
            last = self.uv[eye] if self.single and fresh else None
            # Sparse L counts votes within a local patch. Black dropouts are
            # possible inside the box, unlike a single connected component.
            if eye == 0 and prepared and prepared[0] is rows:
                _,bins,right = prepared
            else:
                bins = candidates(_visible(rows, self.glare), last,
                                  .18 if self.glare or (eye and self.sparse_l) else .36)
            for color, group in zip(COLORS, bins):
                if not group:
                    out['status'] = 'missing_{}_{}'.format(eye, color)
                    return out
            groups.append(bins)
        paired = _pairs(groups, self.geo, self.single, self.sparse_l, right)
        if self.single:
            # A single marked finger always carries RGB. Dual mode uses
            # RGB for index and BRG for middle and forbids shared blobs.
            options = chains(paired, (0, 1, 2), prev[0])
            if not options or (len(options) > 1 and options[1][0]-options[0][0] < .45):
                out['status'] = 'ambiguous' if options else 'stereo'
                return out
            selected, status = [options[0]], 'ok'
        else:
            selected, status = match(paired, prev, allow_gbr=self.allow_gbr)
        out['status'] = status
        for name, item in zip(self.names, selected):
            if item is not None:
                out['degrees'][name] = _angle(item[1])
                out['xyz_mm'][name] = item[1]
                out['uv'][name] = [[pair[s] for pair in item[4]] for s in (4, 5)]
        if status in ('ok', 'both'):
            self.prev = tuple(item[1] for item in selected)
            self.locked = now
            if self.single:
                self.uv = np.asarray(out['uv'][self.names[0]])
        return out
