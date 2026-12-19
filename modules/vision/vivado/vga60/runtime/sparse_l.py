"""Optional low-light L search constrained by PL detections in R (profile 5)."""
import ctypes as ct
import math
from pathlib import Path

from vga_driver import BASE, HEIGHT, STRIDE, SLOTS
from vga_match import _visible, candidates, COLORS


class SparseL:
    def __init__(self):
        self.scan = ct.CDLL(str(Path(__file__).with_name('libglove_l.so'))).scan_l
        self.scan.restype = ct.c_int
        ptr = ct.POINTER(ct.c_int)
        self.scan.argtypes = [ct.c_void_p, ptr, ct.c_int, ptr]
        self.seeds = (ct.c_int * (4*12))()
        self.out = (ct.c_int * (7*12))()

    def detect(self, memory, offset, primary):
        if offset < 0 or offset % 2 or len(memory) < offset + HEIGHT*STRIDE:
            raise ValueError('invalid stereo pair buffer')
        groups = candidates(_visible(primary), None)
        if not all(groups):
            return []
        # A broken primary component may contain just a sliver of the dot.
        # Use the other observed dot sizes to bound search width. This never
        # supplies a missing colour or an image coordinate.
        areas = sorted((a for g in groups for _,_,_,a in g[:2] if a >= 80), reverse=True)
        typical = round(math.sqrt(areas[2]/math.pi)) if len(areas)>=3 else 0
        n = 0
        for color, group in enumerate(groups):
            for _, x, y, area in group:
                if area < max(40,typical*typical*.24):
                    continue
                j = n * 4
                self.seeds[j] = color
                self.seeds[j+1] = round(x)
                self.seeds[j+2] = round(y)
                self.seeds[j+3] = min(26, max(5, typical-1, round(math.sqrt(area/math.pi))))
                n += 1
        start = ct.c_uint16.from_buffer(memory, offset)
        if self.scan(ct.addressof(start), self.seeds, n, self.out):
            raise ValueError('invalid sparse L input')
        rows = []
        for k in range(n):
            if not self.out[k*7]:
                continue
            area, sx, sy, x, y, xmax, ymax = self.out[k*7:k*7+7]
            rows.append(dict(color=COLORS[self.seeds[k*4]], area_px=area,
                             u=sx/area, v=sy/area, bbox=[x,y,xmax-x+1,ymax-y+1]))
        # Several overlapping search bands may have found the same patch.
        distinct = []
        for r in sorted(rows, key=lambda a: -a['area_px']):
            if any(s['color']==r['color'] and
                   (s['u']-r['u'])**2 + (s['v']-r['v'])**2 <
                   (max(s['bbox'][2:])*.72)**2 for s in distinct):
                continue
            distinct.append(r)
        return distinct

    def eyes(self, hw, token):
        rows, info = hw.eye(token, 'R')
        if token != hw.token or token['base'] not in SLOTS or hw.fault or hw.closed:
            raise ValueError('invalid or stale lease')
        left = [] if info['errors'] else self.detect(hw.mem, token['base']-BASE, rows)
        return {'R': (rows,info), 'L': (left,{'errors':0})}
