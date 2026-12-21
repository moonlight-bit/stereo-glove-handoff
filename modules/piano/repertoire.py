"""Annotated pieces. One row per pitch, equal onsets form a chord."""
import argparse
import csv
import json
from pathlib import Path

from key_layout import NOTES, PITCH, aim


def keys(step):
    return step.get('keys') or ((step['note'],step['finger']),)


def steps(score,live=False,two_hands=False):
    notes=score['notes']
    if not notes:
        raise ValueError('Empty score')
    groups=[]
    busy={}
    for i,n in enumerate(notes):
        pitch,f=n['note'],n['finger']
        t,d=n.get('time_ms',i*750),n.get('duration_ms',500)
        if (pitch not in NOTES or type(f)!=int or f not in range(1,6) or
            type(t)!=int or type(d)!=int or not 0<=t<t+d<=3600000):
            raise ValueError('Bad note at row %d'%(i+1))
        hand=n.get('hand','R')
        if hand not in ('L','R'):
            raise ValueError('Expected hand L or R at row %d'%(i+1))
        if not two_hands and hand!='R':
            raise ValueError('Left-hand notes require the two-hand reader (--two-hands)')
        if (live or two_hands) and f not in (2,3):
            raise ValueError('Live scoring requires fingers 2 and 3. Use --perform for five fingers.')
        finger=hand+str(f) if two_hands else f
        if groups and t<groups[-1]['time_ms']:
            raise ValueError('Sort notes by onset')
        if t<busy.get(finger,0) or t<busy.get(pitch,0):
            raise ValueError('Overlapping finger or pitch at %d ms'%t)
        if not groups or t!=groups[-1]['time_ms']:
            if (live or two_hands) and groups and max(busy.values())>t:
                raise ValueError('Release all keys before the next live exercise step')
            groups.append(dict(time_ms=t,duration_ms=d,keys=[]))
        busy[finger]=busy[pitch]=t+d
        g=groups[-1]
        g['duration_ms']=max(d,g['duration_ms'])
        g['keys'].append((pitch,finger))
    for g in groups:
        if two_hands:
            order=('L3','L2','R2','R3')
            chord=tuple(sorted(g['keys'],key=lambda k:order.index(k[1])))
        else:
            chord=tuple(sorted(g['keys'],key=lambda k:k[1]))
        for (n,a),(m,b) in zip(chord,chord[1:]):
            gap=(aim(m)[0]-aim(n)[0])/PITCH
            if two_hands:
                if gap<=0 or (a[0]==b[0] and gap>2.05):
                    raise ValueError('Check hand order or chord span at %d ms'%g['time_ms'])
                continue
            if not 0<gap<=b-a+1.05:
                raise ValueError('Unreachable right-hand chord at %d ms'%g['time_ms'])
        g.update(note=chord[0][0],finger=chord[0][1],keys=chord)
    return groups


def read_score(path,live=False,two_hands=False):
    path=Path(path)
    if path.suffix.lower()=='.csv':
        with path.open(encoding='utf-8-sig',newline='') as stream:
            notes=[]
            for r in csv.DictReader(stream):
                if None in r or None in r.values():
                    raise ValueError('Inconsistent CSV column count')
                n=dict(time_ms=int(r['time_ms']),duration_ms=int(r['duration_ms']),
                       note=r['note'].strip(),finger=int(r['finger']))
                if 'hand' in r:
                    n['hand']=r['hand'].strip()
                notes.append(n)
        score=dict(title=path.stem,notes=notes)
    else:
        score=json.loads(path.read_text(encoding='utf-8-sig'))
        for n in score['notes']:
            if 'time_ms' not in n or 'duration_ms' not in n:
                raise ValueError('Every imported note needs time_ms and duration_ms')
    steps(score,live,two_hands)
    return score


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--two-hands',action='store_true',help='validate L2, L3, R2, R3 for two-hand replay')
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    score=read_score(args.source,args.live,args.two_hands)
    if args.out:
        with args.out.open('x',encoding='utf8') as f:
            json.dump(score,f,ensure_ascii=False,indent=2)
    print(score.get('title',''),len(steps(score,args.live,args.two_hands)),'attacks,',len(score['notes']),'notes')
