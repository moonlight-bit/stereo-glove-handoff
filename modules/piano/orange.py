"""Optional dual RGB chains plus two stereo pad markers, using the fourth PL HSV channel."""
import math
from pathlib import Path
import sys
import time


def pad_config(config):
    # This glove's orange discs measure H=8..14 (R), 13..17 (L).
    for eye in ('R','L'):
        split = 5 if eye=='R' else 7
        config[eye]['red']['h_max'] = split-1
        config[eye]['yellow'] = dict(h_min=split,h_max=23,s_min=100,v_min=85)
    return config


def pixels(raw):
    sides = []
    for rows,err in raw:
        if err:
            return []
        spots = []
        for r in rows:
            if r['color']!='yellow':
                continue
            x,y,w,h = r['bbox']
            a = r['area_px']
            if (x>0 and y>0 and x+w<640 and y+h<480 and min(w,h)>.38*max(w,h)
                    and 60<=a<=1100 and a>.36*w*h):
                spots.append((a,r['u'],r['v']))
        if not 1<=len(spots)<=6:
            return []
        sides.append(spots)
    return sides


def locate_pads(geo,spots_by_eye,doc,allow_single=False):
    if doc.get('status') not in ('both','partial') or len(spots_by_eye)!=2:
        return {}
    sides = []
    for side,spots in enumerate(spots_by_eye):
        uv = geo.rectify(side,(spots,[],[]))[0]
        sides.append(list(zip(uv,spots)))
    options = [[],[]]
    for i,(a,r) in enumerate(sides[0]):
        for j,(b,l) in enumerate(sides[1]):
            dy = abs(a[1]-b[1])
            if dy>2.5 or not .4<r[0]/l[0]<2.5:
                continue
            point = geo.xyz(a,b)
            if point is None:
                continue
            for k,name in enumerate(('index','middle')):
                if name not in doc['xyz_mm']:
                    continue
                _,joint,end = doc['xyz_mm'][name]
                link = [e-m for e,m in zip(end,joint)]
                tail = [p-e for p,e in zip(point,end)]
                dist = math.sqrt(sum(t*t for t in tail))
                if not 18<=dist<=49:
                    continue
                length = math.sqrt(sum(x*x for x in link))
                if length<8:
                    continue
                cosine = sum(x*y for x,y in zip(link,tail))/(dist*length)
                if cosine < .2:
                    continue
                cost = abs(dist-35.)/6. + 4*(1-cosine) + .3*dy
                options[k].append((cost,i,j,point))
    # Both eyes must support a unique, disjoint assignment. Never sort by keyboard X.
    pairs = sorted((u[0]+v[0],u[3],v[3]) for u in options[0] for v in options[1]
                   if u[1]!=v[1] and u[2]!=v[2])
    if not pairs and allow_single:
        # Still render a surviving fingertip if stereo and the original RGB
        # chain agree on one assignment. Never complete a pair by inference.
        singles=sorted((m[0],name,m) for name,opts in zip(('index','middle'),options) for m in opts)
        if singles:
            cost,name,m=singles[0]
            # One surviving disc can lie in both finger cones. Require
            # double the normal assignment margin for this display-only case.
            unique=len(singles)==1 and cost<3.5
            distinct=(len(singles)==2 and singles[1][2][1:3]==m[1:3] and
                      cost<1.1 and singles[1][0]-cost>=1.1)
            if unique or distinct:
                return {name:m[3]}
    if not pairs or (len(pairs)>1 and pairs[1][0]-pairs[0][0]<.55):
        return {}
    return dict(index=pairs[0][1],middle=pairs[0][2])


class PadMatcher:
    def __init__(self,matcher,watch=None):
        self.matcher = matcher
        self.watch = watch

    def process(self,raw,now):
        doc = self.matcher.process(raw,now)
        # The teaching process on the other core triangulates this same-frame payload.
        doc['pad_uv'] = pixels(raw) if doc.get('status') in ('both','partial') else []
        if self.watch is not None:
            stamp=time.monotonic()
            if doc.get('status') in ('both','partial'):
                self.watch.hand(stamp)
            doc['paper'] = self.watch.current(stamp)
        return doc


def prepare():
    if not hasattr(decode,'geo'):
        from locate import SparseGeometry,DEFAULT
        decode.geo=SparseGeometry(DEFAULT)


def decode(doc):
    if 'pad_uv' not in doc or doc.get('status') not in ('both','partial'):
        return
    prepare()
    try:
        doc['pad_xyz_mm']=locate_pads(decode.geo,doc['pad_uv'],doc,allow_single=True)
    except (IndexError,KeyError,TypeError,ValueError,OverflowError):
        doc['pad_xyz_mm']={}


def main():
    import argparse
    import cv2
    import json
    import signal
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(root/'integration/software/ps'))
    import vga_joints as v
    parser = argparse.ArgumentParser()
    parser.add_argument('--frames',type=int,default=0)
    parser.add_argument('--trace',type=Path)
    parser.add_argument('--follow-paper',type=Path,metavar='KEYS')
    args = parser.parse_args()
    if args.frames<0 or (not args.frames and args.trace):
        parser.error('trace requires a positive frame count')
    cv2.setNumThreads(1)
    base = root/'handoff/calibration'
    v.checked_calibration(base/'stereo_vga5.npz')
    watch=None
    if args.follow_paper:
        from paper_follow import PaperWatch, WatchedCapture
        watch=PaperWatch(json.loads(args.follow_paper.read_text()))
    matcher = PadMatcher(v.Matcher(base/'stereo_vga5.npz','dual',glare=True),watch)
    output = v.Output(Path('/dev/shm/joints.json'))
    stop = [False]
    def request_stop(*unused):
        stop[0] = True
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,request_stop)
    trace = args.trace.open('x') if args.trace else None
    hw = None
    try:
        hw = v.open_hardware(pad_config(v.config(base/'glove_pclk5.json')),pclk=True)
        if hw.control.read(0x58)!=10:
            raise RuntimeError('Expected profile 5')
        stream=WatchedCapture(hw,watch) if watch else hw
        result = v.run(stream,'dual',matcher,output,args.frames,v.stop_check(stop,not args.frames),trace)
        if watch:
            result['paper']=dict(scans=watch.scans,probes=watch.probes,locks=watch.rev)
    finally:
        if hw is not None:
            hw.close()
        if trace:
            trace.close()
        output.close()
    print(json.dumps(result),flush=True)


if __name__=='__main__':
    main()
