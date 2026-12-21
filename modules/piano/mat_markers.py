"""Reproject previously reconstructed four-finger poses into a new tabletop layout.
This estimates visibility and association only, not the colour extractor or real recall.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from four_track import CODES, DEFAULT, IDS, FourTracker, replay
from mat_replay import LAYOUT, load, shift
from mat_eval import plane

COLORS = dict(R='red',G='green',B='blue',O='yellow')
LABELS = [COLORS[c] for k in IDS for c in CODES[k]+'O']


def positions(trace,source):
    a = np.asarray(source['plane']['axes'])
    o = np.asarray(source['plane']['origin_mm'])
    for doc,hits in replay(trace,source):
        if len(hits)!=4:
            yield None
            continue
        points = []
        for k in IDS:
            bones = (np.array(hits[k]['xyz_mm'])-o)@a.T
            points.append(np.vstack((bones,hits[k]['pad'])))
        yield doc['capture_boundary_timestamp_us'],np.array(points)


def project(points,stereo,rng,jitter,diameter):
    raw = []
    lost = merged = False
    for eye in '12':
        xyz = points if eye=='1' else points@stereo['R'].T+stereo['T'].reshape(1,3)
        K = stereo['K'+eye]
        uv = cv2.projectPoints(xyz,np.zeros(3),np.zeros(3),K,stereo['D'+eye])[0][:,0]
        radii = .5*diameter*K[0,0]/xyz[:,2]
        seen = np.all((uv>=radii[:,None])&(uv<[640,480]-radii[:,None]),axis=1)
        lost |= bool(not seen.all())
        # Conservative disc-overlap proxy. No material or exposure model.
        pads = uv[3::4]
        dist = np.linalg.norm(pads[:,None]-pads[None,:],axis=2)
        close = (dist<radii[3::4,None]+radii[None,3::4])&~np.eye(4,dtype=bool)
        merged |= bool(close.any())
        seen[3::4] &= ~close.any(axis=1)
        rows = []
        noise = rng.normal(0,jitter,uv.shape)
        for i,(u,v) in enumerate((uv+noise).tolist()):
            if seen[i]:
                r = int(round(radii[i]))
                rows.append(dict(u=u,v=v,color=LABELS[i],area_px=round(np.pi*r*r),
                                 bbox=[int(u)-r,int(v)-r,2*r+1,2*r+1]))
        raw.append((rows if eye=='1' else rows[::-1],0))
    return raw,lost,merged


def evaluate(frames,source,kind,jitter,diameter=8.):
    with np.load(str(DEFAULT)) as a:
        stereo = dict(a)
    cal = plane(kind)
    tracker = FourTracker(dict(plane=cal))
    rng = np.random.RandomState(7015)
    src = source['plane']['key_mm'],source['plane']['depth_mm']
    delta = np.array([shift(k,[0,0,0],src,LAYOUT[kind]) for k in IDS])
    full = out = collisions = swapped = 0
    errors = []
    for stamp,local in frames:
        target = local+delta[:,None,:]
        xyz = target.reshape(-1,3)@cal['axes']+cal['origin_mm']
        raw,cut,merged = project(xyz,stereo,rng,jitter,diameter)
        out += int(cut)
        collisions += int(merged)
        hits = tracker.process(raw,stamp)
        full += int(len(hits)==4)
        for name,hit in hits.items():
            pad = np.array(hit['pad'])
            i = IDS.index(name)
            swapped += int(np.argmin(np.linalg.norm(target[:,3]-pad,axis=1))!=i)
            errors.append(np.abs(pad-target[i,3]))
    return dict(frames=len(frames),full=full,offscreen=out,pad_overlap=collisions,
                observed=len(errors),closer_to_another_pad=swapped,
                abs_xyz_p95_mm=np.round(np.percentile(errors,95,axis=0),3).tolist() if errors else None)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace',type=Path)
    p.add_argument('--sheet',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    args = p.parse_args()
    source = load(args.sheet)
    rows = list(positions(args.trace,source))
    frames = [r for r in rows if r is not None]
    if not frames:
        p.error('No full four-finger observations')
    print(len(frames),'of',len(rows),'source frames')
    result = dict(source_frames=len(rows),usable=len(frames))
    for kind in LAYOUT:
        for jitter in (0.,.15,.3):
            name = '%s_sigma%.2f'%(kind,jitter)
            result[name] = evaluate(frames,source,kind,jitter)
            print(name,result[name])
    with args.out.open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,sort_keys=True,allow_nan=False)
