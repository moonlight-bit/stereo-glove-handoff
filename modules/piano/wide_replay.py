"""Independent range/identity stress test with the measured A4 pose and saved R/L traces."""
from pathlib import Path
import argparse
import json

import numpy as np

from four_lesson import HOME
from four_track import FourTracker, IDS
from key_layout import WHITE
from mat_markers import positions, project
from wide_range import PITCH, center, stereo, key_count, project as project_uv


def shifts(src,new,n,dx):
    source = src['plane']
    delta = np.zeros((4,3))
    for j,(k,i) in enumerate(zip(IDS,[0,1,n-2,n-1])):
        delta[j,0] = (new['key_mm']*3.5+dx+(i+.5-n/2.)*PITCH-
                      (WHITE.index(HOME[k])+.5)*source['key_mm'])
        delta[j,1] = new['depth_mm']/2.-28.-source['depth_mm']/4.
    return delta


def suggest_offset(frames,src,plane,n=15):
    """Maximise the lower 5th percentile of the worst marker clearance.

    This is a pre-trial choice from unrelated recorded poses, never a correction
    to a live measured fingertip or a function of the desired key in a lesson.
    """
    d = stereo()
    hands = np.asarray([x for _,x in frames[::max(1,len(frames)//100)]])
    hands += shifts(src,plane,n,0)[:,None,:]
    axes = np.asarray(plane['axes'])
    xyz = hands.reshape(-1,3)@axes+plane['origin_mm']
    def margin(dx):
        pts = xyz+dx*axes[0]
        edges = np.array([np.minimum(uv,[640,480]-uv).min(axis=1)
                          for uv in project_uv(pts,d)])
        clearance = edges.min(axis=0).reshape(-1,16).min(axis=1)
        return float(np.percentile(clearance,5))
    return max(range(-60,61),key=lambda dx:(margin(dx),-abs(dx)))


def evaluate(frames,src,plane,n,z,dx=0.,jitter=.15):
    d = stereo()
    new = dict(plane)
    c = center(new)
    shift = c*(z/c[2]-1)
    new['origin_mm'] = (np.array(new['origin_mm'])+shift).tolist()
    tracker = FourTracker(dict(plane=new))
    delta = shifts(src,new,n,dx)
    errors,counts = [],dict.fromkeys(IDS,0)
    complete = offscreen = conflict = wrong_side = area_lost = clipped = 0
    rng = np.random.RandomState(7015)
    for stamp,local in frames:
        hand = local+delta[:,None,:]
        xyz = hand.reshape(-1,3)@new['axes']+new['origin_mm']
        raw,cut,merged = project(xyz,d,rng,jitter,8.)
        clipped += int(np.any(xyz[:,2]>=850))
        offscreen += int(cut)
        conflict += int(merged)
        area_lost += int(any(p['area_px']<56 for eye,_ in raw for p in eye))
        eyes = [([p for p in eye if p['area_px']>=56],err) for eye,err in raw]
        hits = tracker.process(eyes,stamp)
        complete += int(len(hits)==4)
        for name,hit in hits.items():
            i = IDS.index(name)
            counts[name] += 1
            error = np.array(hit['pad'])-hand[:,3]
            wrong_side += int(np.argmin(np.linalg.norm(error,axis=1))!=i)
            errors.append(np.abs(error[i]))
    return dict(z_mm=round(float(z),2),whites=n,notes=key_count(n),offset_mm=dx,jitter_px=jitter,
                complete=complete,frames=len(frames),per_digit=counts,offscreen=offscreen,
                z_out=clipped,area_loss=area_lost,pad_overlap=conflict,closer_to_other=wrong_side,
                abs_xyz_p95_mm=np.percentile(errors,95,axis=0).round(3).tolist() if errors else None)


def run(trace,src,plane,fit_only=False):
    poses = list(positions(trace,src))
    frames = [p for p in poses if p is not None]
    if not frames:
        raise ValueError('No complete poses')
    results = []
    current = center(plane)[2]
    if fit_only:
        offset = suggest_offset(frames,src,plane)
        cases = [(15,current,0),(15,current,offset),(14,current,offset),(13,current,offset)]
    else:
        cases = [(15,602,0),(14,current,0),(15,current,0),(15,current,5),(15,current,11),
                 (16,current,0),(15,760,5),(16,790,7),(18,815,8),
                 (22,975,10),(29,1260,10),(38,1620,10)]
    for n,z,dx in cases:
        data = evaluate(frames,src,plane,n,z,dx)
        results.append(data)
        print(data['notes'],data['z_mm'],dx,data['complete'],data['offscreen'],
              data['z_out'],data['area_loss'],data['abs_xyz_p95_mm'],flush=True)
    return dict(source=len(poses),usable=len(frames),results=results)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace',type=Path)
    p.add_argument('--source-sheet',type=Path,required=True)
    p.add_argument('--target-sheet',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--fit-only',action='store_true',help='Fit horizontal position for this measured pose')
    args = p.parse_args()
    source = json.loads(args.source_sheet.read_text(encoding='utf8'))
    dest = json.loads(args.target_sheet.read_text(encoding='utf8'))
    data = run(args.trace,source,dest['plane'],args.fit_only)
    with args.out.open('x',encoding='utf8') as out:
        json.dump(data,out,indent=2,allow_nan=False)
