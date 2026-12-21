"""PC-only ray test of a stickered octave in a wider, repeating keyboard print."""
import argparse
import json
from pathlib import Path
import struct

import cv2
import numpy as np

from coach import paper
from mat_eval import Rig, LAYOUTS
from paper_follow import find_sheet, anchored, templates
from wide_range import layout, PITCH


def target(plane,z,span=1):
    # The seven reference keys start at C4. The visual centre of C3..C5 is
    # the middle of C4, three whites LEFT of the centre of those references.
    c,axes = layout(plane,z)
    origin = c-np.array([PITCH*(.5+7*(span-1)),56,0])@axes
    return dict(key_mm=PITCH*span,depth_mm=112.,origin_mm=origin.tolist(),
                axes=axes.tolist(),sensor_flip_y=True,far_rings=True)


def deviations(plane,fit,span):
    # Evaluate all 15 white-key centres and both extremes. The 10 mm
    # plane offset represents dorsal pad height during contact.
    xyz = np.array([[(i+.5-7*(2-span))*PITCH,y,10.] for i in range(15) for y in (28.,84.)])
    observed = xyz@plane['axes']+plane['origin_mm']
    projected = (observed-fit['origin_mm'])@np.asarray(fit['axes']).T
    return np.max(abs(projected-xyz),axis=0).round(3).tolist()


def check(rig,cal,seed,offsets,span):
    opt = dict(bare=True) if offsets is None else dict(stickers=offsets)
    gray = rig.sensor('stock',cal,seed=seed,sticker_span=span,**opt)
    frame = cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR565).view('<u2').reshape(480,1280)
    raw = struct.pack('<4sIIQ',b'VGA6',5,1,15600)+frame.tobytes()
    result = {}
    # Keep the two stages independent to expose problems in either one.
    try:
        w,h = LAYOUTS['stock'][:2]
        fitted = paper(raw,w*span,h,flip_y=True,far=True)['plane']
        result['initial_mm'] = deviations(cal,fitted,span)
    except ValueError as exc:
        result['initial_error'] = str(exc)
    try:
        found,uv = find_sheet(frame,cal,rig.geo)
        refs = templates(frame,uv)
        if len(refs)>=4 and anchored(frame,refs):
            result['follow_mm'] = deviations(cal,found,span)
    except ValueError as exc:
        result['follow_error'] = str(exc)
    return result


def simulate(ref,count,span):
    rig = Rig()
    rng = np.random.RandomState(7015)
    placements = [rng.uniform(-1,1,(6,2)) for i in range(count)]
    results = []
    for z in (720,760,790,815):
        cal = target(ref,z,span)
        for mm in (None,0.,.5,1.):
            rows = [check(rig,cal,700+i,None if mm is None else placement*mm,span)
                    for i,placement in enumerate(placements)]
            valid = [r for r in rows if 'initial_mm' in r and 'follow_mm' in r]
            err = [r['follow_mm'] for r in valid]
            report = dict(z_mm=z,span_octaves=span,sticker_error_mm=mm,trials=len(rows),
                          initial=sum('initial_mm' in r for r in rows),
                          follow=sum('follow_mm' in r for r in rows),both=len(valid),
                          max_follow_mm=np.max(err,0).tolist() if err else None)
            print(report,flush=True)
            results.append(dict(report=report,rows=rows))
    return results


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('sheet',type=Path)
    ap.add_argument('--count',default=10,type=int)
    ap.add_argument('--span',type=int,choices=(1,2),default=1,help='Width of the six-ring reference in octaves')
    ap.add_argument('--out',required=True,type=Path)
    args = ap.parse_args()
    if not 1<=args.count<=100:
        ap.error('use 1 to 100 trials per setting')
    cv2.setNumThreads(1)
    result = simulate(json.loads(args.sheet.read_text(encoding='utf8'))['plane'],args.count,args.span)
    with args.out.open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,allow_nan=False)
