"""Generate on PC and replay on either CPU. No camera, hardware, HDMI, or live calibration."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path

import cv2
import numpy as np

from mat_eval import LAYOUTS, Rig, plane
from paper_follow import PaperWatch, world


def scenes(kind):
    return {
        'home': (plane(kind),{}),
        'partial': (plane(kind),dict(hide=(0,3))),
        'covered': (plane(kind),dict(hide=tuple(range(6)))),
        'slide': (plane(kind,dx=20),{}),
        'slide4': (plane(kind,dx=20),dict(hide=(0,3))),
        'slide3': (plane(kind,dx=20),dict(hide=(0,1,4))),
        'drift': (plane(kind,dx=2),{}),
        'rotate': (plane(kind,angle=6),{}),
    }


def generate(directory):
    rig = Rig()
    directory.mkdir(parents=True,exist_ok=False)
    for kind in LAYOUTS:
        for i,(name,(cal,opt)) in enumerate(scenes(kind).items()):
            if kind=='stock':
                opt.update(stickers=np.zeros((6,2)))
            im = rig.sensor(kind,cal,seed=100+i,**opt)
            (directory/(kind+'-'+name+'.png')).write_bytes(cv2.imencode('.png',im)[1].tobytes())


def timeline(kind,images,name,hand,truth=None):
    # Static rendered pairs at fixed locations, clocked at synthetic 64 Hz.
    # Reuse identical pairs to test state transitions, not jitter or latency.
    watch = PaperWatch(plane(kind))
    def stream(key,t0,n,is_playing):
        paused = False
        for i in range(n):
            now = t0+i/64.
            if is_playing:
                watch.hand(now)
            watch.process(images[key],now)
            paused |= not watch.locked
        return paused
    stream('home',1,320,False)
    if not watch.locked or watch.rev!=1:
        raise ValueError('Synthetic start could not lock')
    paused = stream(name,6,384,hand)
    if truth is None:
        truth = scenes(kind)[name][0]
    error = float(np.linalg.norm(world(watch.cal)-world(truth),axis=1).max())
    record = dict(locked=watch.locked,paused=paused,rev=watch.rev,error_mm=round(error,3))
    if name in ('covered','slide3'):
        stream('home' if name=='covered' else 'slide',12,320,False)
        record['recovered'] = bool(watch.locked and
                   np.max(np.linalg.norm(world(watch.cal)-world(truth),axis=1))<4.)
    return record


def sweep():
    """Vary direction and size, including changes below the hold threshold."""
    rig = Rig()
    results = {}
    for kind in LAYOUTS:
        def frame(cal,seed):
            extra = dict(stickers=np.zeros((6,2))) if kind=='stock' else {}
            im = rig.sensor(kind,cal,seed=seed,**extra)
            return cv2.cvtColor(im,cv2.COLOR_GRAY2BGR565).view('<u2').reshape(480,1280)
        images = dict(home=frame(plane(kind),100))
        rows = {}
        for axis,steps in [('dx',(2,5,10,15,20,25,30)),('dy',(2,5,10,15,20)),
                           ('angle',(2,3,4,5,6,7,8))]:
            for step in steps:
                for sign in (-1,1):
                    key = '%s.%+d'%(axis,sign*step)
                    cal = plane(kind,**{axis:sign*step})
                    images['test'] = frame(cal,len(rows)+200)
                    with redirect_stdout(io.StringIO()):
                        rows[key] = timeline(kind,images,'test',True,cal)
        results[kind] = rows
    return results


def run(directory):
    rig = Rig(render=False)
    result = {}
    for kind in LAYOUTS:
        images = {}
        for name in scenes(kind):
            buf = (directory/(kind+'-'+name+'.png')).read_bytes()
            gray = cv2.imdecode(np.frombuffer(buf,np.uint8),cv2.IMREAD_GRAYSCALE)
            if gray.shape!=(480,1280):
                raise ValueError('Invalid synthetic sample')
            if name=='home':
                result[kind+'/setup'] = rig.check(kind,plane(kind),image=gray)
            images[name] = cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR565).view('<u2').reshape(480,1280)
        with redirect_stdout(io.StringIO()):
            for name in scenes(kind):
                result[kind+'/'+name] = timeline(kind,images,name,True)
            result[kind+'/idle_slide'] = timeline(kind,images,'slide',False)
    return result


if __name__=='__main__':
    cv2.setNumThreads(1)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('samples',type=Path)
    p.add_argument('--generate',action='store_true')
    p.add_argument('--sweep',action='store_true',help='also render a PC-only pose sweep')
    p.add_argument('--out',type=Path,required=True)
    args = p.parse_args()
    if args.generate:
        generate(args.samples)
    stats = run(args.samples)
    if args.sweep:
        stats['sweep'] = sweep()
    with args.out.open('x',encoding='utf8') as out:
        json.dump(stats,out,indent=2,sort_keys=True,allow_nan=False)
    for name,r in sorted(stats.items()):
        if name!='sweep':
            print(name,r)
