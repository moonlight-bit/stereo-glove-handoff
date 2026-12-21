"""Offline candidate counts for orange.py --trace. Does not assign hands or score notes."""
import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import sys

from orange import pixels

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'modules/vision/vivado/vga60/runtime'))
import vga_match as vga


def disjoint(pairs, n):
    """Each retained stereo match must consume a different spot in each eye."""
    return any(len({p[2] for p in group}) == len({p[3] for p in group}) == n
               for group in combinations(pairs, n))


def analyze(lines, fingers):
    if not 1 <= fingers <= 10:
        raise ValueError('expected 1 to 10 marked fingers')
    geo = vga.SparseGeometry(ROOT / 'handoff/calibration/stereo_vga5.npz')
    counts = Counter()
    stages = ('raw_all', 'filtered_all', 'stereo_rgb_with_2d_pads')
    colors = vga.COLORS + ('yellow',)
    short = {eye: Counter({color: 0 for color in colors}) for eye in 'RL'}
    last = None
    for number, line in enumerate(lines, 1):
        try:
            doc, raw = json.loads(line)
            seq = doc['source_frame_id']
            if type(seq) is not int or not 0 <= seq < 2**32 or len(raw) != 2:
                raise ValueError('expected uint32 frame ID and R,L region tables')
            delta = 1 if last is None else (seq - last) & 0xffffffff
            if not delta:
                counts['duplicates'] += 1
                continue
            if delta >= 2**31:
                raise ValueError('source sequence went backwards, use one recording')
            last = seq
            counts['source_gaps'] += delta - 1
            counts['frames'] += 1
            if any(errors for _, errors in raw):
                counts['hardware_errors'] += 1
                continue
            enough = True
            groups = []
            for eye, (rows, _) in zip('RL', raw):
                totals = Counter(row['color'] for row in rows)
                for color in colors:
                    if totals[color] < fingers:
                        short[eye][color] += 1
                        enough = False
                groups.append(vga.candidates(vga._visible(rows, glare=True), None, .18))
            counts['raw_all'] += enough
            rgb = all(len(g) >= fingers for side in groups for g in side)
            pads = pixels(raw)
            orange = len(pads) == 2 and all(len(p) >= fingers for p in pads)
            counts['filtered_rgb'] += rgb
            counts['filtered_orange'] += orange
            if rgb and orange:
                counts['filtered_all'] += 1
                bins = vga._pairs(groups, geo, single=False)
                counts['stereo_rgb_with_2d_pads'] += all(disjoint(b, fingers) for b in bins)
        except (KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError('line {}: {}'.format(number, exc)) from exc
    if not counts['frames']:
        raise ValueError('empty trace')
    fields = ('frames', 'source_gaps', 'duplicates', 'hardware_errors',
              'filtered_rgb', 'filtered_orange') + stages
    return dict(fingers=fingers, counts={key: counts[key] for key in fields},
                percent={key: round(100 * counts[key] / counts['frames'], 2) for key in stages},
                raw_short_frames=short)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--fingers', required=True, type=int, help='total marked fingers in both eyes')
    args = parser.parse_args()
    try:
        with args.trace.open(encoding='utf-8') as src:
            print(json.dumps(analyze(src, args.fingers), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
