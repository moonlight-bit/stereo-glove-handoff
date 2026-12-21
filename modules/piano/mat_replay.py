"""Offline sensitivity tests for four_live logs. Never opens a device or writes calibration."""
import argparse
from collections import Counter, deque
import json
from pathlib import Path

from four_lesson import HOME, IDS, Trial, lib
from statistics import median
from key_layout import WHITE, BLACK, black_geometry

LAYOUT = {'stock': (136/7.,112.), 'overlay': (24.,120.)}


def sheet(pitch,depth):
    return {'plane':dict(key_mm=pitch,depth_mm=depth)}


def shift(k,pad,src,dst,dx=0.,dy=0.,fixed_span=False):
    # Translate each finger's route to its nominal home key. Preserve errors
    # in mm, missing observations and PL timing. Only valid for the HOME drill.
    i = WHITE.index(HOME[k])+.5
    if fixed_span:
        i = 1 if k[0]=='L' else 5
    x,y,z = pad[:3]
    return x+i*(dst[0]-src[0])+dx, y+.25*(dst[1]-src[1])+dy, z


def replay(data,src,dst,score=None,dz=0.,center=False,**kw):
    trial = Trial(sheet(*dst),score)
    # Optional sensitivity experiment. Learn only from the 20 setup samples.
    # Never align individual fingers to the score or look at future events.
    trial.test_offset = None
    offsets = deque(maxlen=20)
    locked = False
    for seq,stamp,phase,obs,_ in data['rows']:
        if phase=='paper':
            if locked:
                trial.paper_moved()
            locked = False
            continue
        locked = True
        hits = {}
        for k,p in obs.items():
            x,y,z = shift(k,p,src,dst,**kw)
            # Residual step in contact level after setup, e.g. changed loading.
            if phase in ('play','release','done'):
                z += dz
            hits[k] = dict(pad=(x+(trial.test_offset or 0.),y,z))
        calibrating = center and trial.phase=='touch'
        if calibrating and len(hits)==4:
            offsets.append([hits[k]['pad'][0]-(WHITE.index(HOME[k])+.5)*dst[0] for k in IDS])
        trial.step(seq,stamp,hits)
        if calibrating and trial.phase=='lift':
            assert len(offsets)==20
            bias = median(median(col) for col in zip(*offsets))
            trial.test_offset = max(-2.,min(2.,-bias))
    return trial


def describe(t):
    events = Counter(e[2] for e in t.events)
    return dict(steps=t.pos,phase=t.phase,on=events['on'],off=events['off'],lost=events['lost'],
                wrong=sum(e[2]=='on' and e[3]!=HOME[e[1]] for e in t.events),
                attempts=dict(Counter(a['status'] for a in t.attempts)))


class Probe:
    """Query the unmodified C++ latch with one synthetic lift and descent at a time."""
    def __init__(self,dst):
        self.trial = t = Trial(sheet(*dst))
        t.phase = 'lift'
        t.level = dict.fromkeys(IDS,10.)
        up = {k:dict(pad=(0,0,30)) for k in IDS}
        t.setup(1,up)
        t.setup(350001,up)
        assert t.phase=='play'

    def strike(self,x,y):
        t,k = self.trial, IDS[0]
        lib.init_contact(t.states[k])
        t.events.clear()
        t.held.clear()
        t.together.clear()
        t.marker(k,1000000,(x,y,30.),False)
        t.marker(k,1015600,(x,y,10.),False)
        return t.events[-1][-1] if t.events else None


def logged_points(log):
    frames = {r[1]:r[3] for r in log['rows']}
    for stamp,k,op,note in log['report']['events']:
        if op=='on':
            if HOME[k]!=note:
                raise ValueError('Use a successful fixed C/D/G/A home-position trial')
            yield k,frames[stamp][k]


def classify(points,src,dst,**kw):
    probe = Probe(dst)
    counts = Counter()
    rejected = Counter()
    for k,p in points:
        x,y,_ = shift(k,p,src,dst,**kw)
        n = probe.strike(x,y)
        if n==HOME[k]:
            counts['hit'] += 1
        else:
            rejected[k] += 1
            counts['edge' if n is None else 'other'] += 1
    return dict(hit=counts['hit'],edge=counts['edge'],other=counts['other'],rejected=dict(rejected))


def key_test(kind):
    w,h = dst = LAYOUT[kind]
    front,half,*centres = black_geometry(w,h)
    bx = [w*i for i in (1,2,4,5,6)] if kind=='stock' else centres
    black_front = 43 if kind=='stock' else front
    probe = Probe(dst)
    marks = [(note,(i+.5)*w,h/4) for i,note in enumerate(WHITE)]
    marks += [(note,x,(h+black_front)/2) for note,x in zip(BLACK,bx)]
    return dict(centres=sum(probe.strike(x,y)==name for name,x,y in marks),
                seam_rejected=sum(probe.strike(w*i,h/4) is None for i in range(8)),
                white_margin=round(w/2-2,3),
                black_margin=round(half-2-max(abs(x-y) for x,y in zip(centres,bx)),3),
                black_front_error=round(front-black_front,3),
                black_offset_mm={str(dx):sum(probe.strike(x+dx,y)==n for n,x,y in marks[7:])
                                 for dx in (-4,-3,-2,0,2,3,4)})


def evaluate(doc,logs,score=None):
    src = doc['plane']['key_mm'],doc['plane']['depth_mm']
    points = []
    result = {'source':src,'baseline':[]}
    for data in logs:
        base = replay(data,src,src,score)
        if ([list(r) for r in base.events]!=data['report']['events'] or base.phase!='done'
                or base.pos!=11 or len(base.program)!=11):
            raise ValueError('Baseline did not reproduce. Check log, sheet, score and C++ build.')
        result['baseline'].append(describe(base))
        points.extend(logged_points(data))
    result['points'] = len(points)
    result['pitch'] = {('%g'%p):classify(points,src,(p,112.)) for p in (18,19,136/7.,20,21,22,23,24)}
    for name,dst in LAYOUT.items():
        groups = {}
        for tag,kw in [('nominal',{}),('fixed_span',dict(fixed_span=True))]:
            groups[tag] = dict(single=classify(points,src,dst,**kw),
                               sequence=[describe(replay(log,src,dst,score,**kw)) for log in logs])
        groups['x_mm'] = {str(dx):classify(points,src,dst,dx=dx) for dx in (-3,-2,-1,0,1,2,3)}
        groups['z_mm'] = {str(z):[describe(replay(log,src,dst,score,dz=z)) for log in logs]
                          for z in (-3,-2,-1,0,1,2,3)}
        groups['geometry'] = key_test(name)
        groups['setup_correction'] = []
        for log in logs:
            t = replay(log,src,dst,score,center=True)
            correction = t.test_offset
            record = dict(sequence=describe(t))
            if correction is not None:
                record.update(offset_mm=round(correction,3),
                              single=classify(logged_points(log),src,dst,dx=correction))
            groups['setup_correction'].append(record)
        result[name] = groups
    return result


def load(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sheet',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--score',type=Path,help='optional CSV/JSON equivalent of the home drill')
    parser.add_argument('logs',type=Path,nargs='+')
    args = parser.parse_args()
    score = None
    if args.score:
        from repertoire import read_score
        score = read_score(args.score,two_hands=True)
    result = evaluate(load(args.sheet),[load(p) for p in args.logs],score)
    with args.out.open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,sort_keys=True,allow_nan=False)
    for name in LAYOUT:
        print(name,result[name]['nominal'],result[name]['geometry'])
