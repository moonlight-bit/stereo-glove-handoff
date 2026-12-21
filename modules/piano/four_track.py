"""Two-glove experiment. Decode three ordered dorsal markers plus one orange pad per finger."""
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'modules/vision/vivado/vga60/runtime'))
import vga_match as vga

# Read from the base towards the orange pad. The order of fingers on screen is irrelevant.
CODES = {'L3': 'GRB', 'L2': 'RBG', 'R2': 'RGB', 'R3': 'GBR'}
IDS = ('L3', 'L2', 'R2', 'R3')
DEFAULT = ROOT/'handoff/calibration/stereo_vga5.npz'

from angle_filter import AngleFilter

COLORS = {'red':'R', 'green':'G', 'blue':'B', 'yellow':'O'}


def distance(a, b):
    x, y, z = a[0]-b[0], a[1]-b[1], a[2]-b[2]
    return math.sqrt(x*x + y*y + z*z)


def select(rows):
    """No global top-four truncation. Reject saturated tables before pair expansion."""
    spots = []
    counts = dict.fromkeys(COLORS, 0)
    for row in vga._visible(rows, glare=True):
        color = row['color']
        if color not in COLORS:
            continue
        w, h = row['bbox'][2:]
        a = row['area_px']
        if a < 48 or a > 1100 or min(w,h) < .36*max(w,h):
            continue
        counts[color] += 1
        if counts[color] > 8:
            return []
        spots.append((a, row['u'], row['v'], COLORS[color]))
    return spots


def options(groups, code, old):
    # Piano pose: the last pad is beyond the dorsal chain in keyboard Y.
    # RBG and GBR are reversals. Never identify them by colour order alone.
    a, b, c = (groups[k] for k in code)
    out = []
    for first in a:
        p = first[0]
        for joint in b:
            q = joint[0]
            if q[1]-p[1] < 3:
                continue
            u = distance(p,q)
            if not 9 <= u <= 30:
                continue
            for end in c:
                r = end[0]
                if r[1]-q[1] < 2 or r[1]-p[1] < 13:
                    continue
                v = distance(q,r)
                if not 8 <= v <= 29:
                    continue
                # Adjacent stickers on a different finger make sideways zigzags.
                dx, dy = r[0]-p[0], r[1]-p[1]
                if abs(dx) > 1.2*dy or abs((q[0]-p[0])*dy-(q[1]-p[1])*dx) > 8*dy:
                    continue
                for pad in groups['O']:
                    s = pad[0]
                    if s[1]-r[1] < 5 or not -6 < s[2] < 105:
                        continue
                    w = distance(r,s)
                    if not 16 <= w <= 49:
                        continue
                    side = abs((s[0]-r[0]) - (s[1]-r[1])*dx/dy)
                    if side > 17:
                        continue
                    score = (first[2]+joint[2]+end[2]+pad[2]+abs(u-18)/6+abs(v-17)/6+
                             abs(w-32)/9+side/5)
                    pts = (p,q,r,s)
                    if old:
                        score += min(6., sum(distance(x,y) for x,y in zip(pts,old))/42.)
                    out.append((score, first[1]|joint[1]|end[1]|pad[1], pts,
                                (first[3],joint[3],end[3])))
    out.sort(key=lambda x:x[0])
    return out


def assign(choices):
    """Maximize measured fingers, then minimize cost. Remove disputed identities."""
    # At most 5^4 assignments. A cluttered code is unobserved, never guessed.
    active = [(k,opts) for k,opts in choices.items() if 0 < len(opts) <= 4]
    best = [-1, math.inf]
    solutions = []
    picked = {}

    def visit(i, used, score):
        if len(picked)+len(active)-i < best[0]:
            return
        if i == len(active):
            if len(picked) > best[0]:
                solutions.clear()
                best[:] = len(picked), score
            best[1] = min(best[1], score)
            if score-best[1] < .8:
                solutions.append((score, picked.copy()))
            return
        name, candidates = active[i]
        for item in candidates:
            if not item[1] & used:
                picked[name] = item
                visit(i+1, used | item[1], score+item[0])
                del picked[name]
        visit(i+1, used, score)
    visit(0, 0, 0.)
    # The local recursion would otherwise retain candidate lists in a closure
    # cycle on every frame until a full garbage collection on the A9.
    del visit
    near = [v for s,v in solutions if s-best[1] < .8]
    return {k:item for k,item in near[0].items() if all(v.get(k) is item for v in near[1:])}


class FourTracker:
    """One instance per camera run. Results never contain a previous frame's points."""
    def __init__(self, sheet, calibration=DEFAULT):
        self.geo = vga.SparseGeometry(calibration)
        plane = sheet['plane']
        self.axes = plane['axes']
        self.origin = plane['origin_mm']
        self.previous = {}
        self.filters = {side:AngleFilter() for side in 'LR'}
        self.last = self.ready = None

    def eye(self, side, rows):
        spots = select(rows)
        groups = {c:[] for c in 'RGBO'}
        if spots:
            uv = self.geo.rectify(side, (spots, [], []))[0]
            for i, (spot, xy) in enumerate(zip(spots,uv)):
                groups[spot[3]].append((xy, spot[0], 1 << (side*32+i)))
        return groups

    def prepare_right(self, rows, errors):
        self.ready = None if errors else (rows, self.eye(0, rows))

    def pairs(self, right, left):
        groups = {c:[] for c in 'RGBO'}
        x0, y0, z0 = self.origin
        a,b,c = self.axes
        for color, opts in groups.items():
            for u, area, mask in right[color]:
                for v, size, other in left[color]:
                    dy = abs(u[1]-v[1])
                    if dy > 2.5 or not .36 < area/size < 2.8:
                        continue
                    pos = self.geo.xyz(u,v)
                    if pos is None:
                        continue
                    x,y,z = pos[0]-x0,pos[1]-y0,pos[2]-z0
                    h = c[0]*x + c[1]*y + c[2]*z
                    if not -8 < h < 140:
                        continue
                    xyh = (a[0]*x+a[1]*y+a[2]*z, b[0]*x+b[1]*y+b[2]*z, h)
                    opts.append((xyh, mask|other, .35*dy+.6*abs(math.log(area/size)), pos))
            if len(opts) > 12:
                return {c:[] for c in 'RGBO'}
        return groups

    def process(self, raw, stamp):
        ready, self.ready = self.ready, None
        if self.last is not None and stamp <= self.last:
            raise ValueError('non-increasing PL timestamp')
        self.last = stamp
        if len(raw) != 2 or any(error for _,error in raw):
            self.previous.clear()
            return {}
        right = ready[1] if ready and ready[0] is raw[0][0] else self.eye(0,raw[0][0])
        groups = self.pairs(right, self.eye(1,raw[1][0]))
        choices = {}
        for name in IDS:
            then, old = self.previous.get(name,(0,None))
            choices[name] = options(groups, CODES[name], old if stamp-then < 150000 else None)
        hits = assign(choices)
        result = {}
        for name, (_,_,pts,xyz) in hits.items():
            self.previous[name] = stamp, pts
            result[name] = dict(pad=pts[3], xyz_mm=xyz, degrees=vga._angle(xyz))
        for side in 'LR':
            names = {'index':side+'2','middle':side+'3'}
            record = {s:result[k] for s,k in names.items() if k in result}
            smooth = self.filters[side].update(dict(mode='dual', status='partial',
                capture_boundary_timestamp_us=stamp, degrees={s:x['degrees'] for s,x in record.items()},
                xyz_mm={s:x['xyz_mm'] for s,x in record.items()}))
            for s,val in smooth.items():
                result[names[s]]['filtered_degrees'] = val
        return result


def replay(trace, sheet):
    tracker = FourTracker(sheet)
    last = None
    with trace.open(encoding='utf8') as src:
        for line in src:
            doc, raw = json.loads(line)
            seq = doc['source_frame_id']
            if seq == last:
                continue
            if last is not None and (seq-last) & 0xffffffff >= 2**31:
                raise ValueError('non-increasing frame IDs')
            last = seq
            yield doc, tracker.process(raw, doc['capture_boundary_timestamp_us'])


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--sheet', type=Path, required=True)
    args = parser.parse_args()
    sheet = json.loads(args.sheet.read_text())
    start = time.perf_counter()
    frames = list(replay(args.trace, sheet))
    print(len(frames), 'frames in %.3fs' % (time.perf_counter()-start))
    for phase in sorted(set(d.get('phase','all') for d,h in frames)):
        series = [h for d,h in frames if d.get('phase','all')==phase]
        print(phase, len(series), 'all four', sum(len(h)==4 for h in series))
        for name in IDS:
            obs = [h[name] for h in series if name in h]
            if obs:
                pads = np.asarray([o['pad'] for o in obs])
                print(name, len(obs), 'median', np.median(pads,axis=0).round(1), 'range',
                      pads.min(axis=0).round(1), pads.max(axis=0).round(1))
