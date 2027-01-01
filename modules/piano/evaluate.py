"""Evaluate raw NOTE_ON events against an independent timing and finger annotation."""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path

from piano import Engine,load,unpack
from key_layout import NOTES


def match_times(reference,prediction,tolerance):
    """Ordered one-to-one match. Maximize count, then minimize total absolute time error.
    Input timestamps and tolerance are integer microseconds. Labels never affect assignments.
    """
    n,m=len(reference),len(prediction)
    actions=[bytearray(m+1) for _ in range(n+1)]
    prev=[(0,0)]*(m+1)
    for i,a in enumerate(reference,1):
        curr=[(0,0)]
        for j,b in enumerate(prediction,1):
            best,op=prev[j],1
            if curr[-1]>best:best,op=curr[-1],2
            delta=abs(a-b)
            if delta<=tolerance:
                count,cost=prev[j-1]
                alt=(count+1,cost-delta)
                if alt>best:best,op=alt,3
            actions[i][j]=op
            curr.append(best)
        prev=curr
    matched=[]
    while n and m:
        op=actions[n][m]
        if op==3:matched.append((n-1,m-1))
        if op in (1,3):n-=1
        if op in (2,3):m-=1
    return matched[::-1]


def compare(truth,hits,tolerance_ms,offset_ms=0):
    if not math.isfinite(tolerance_ms) or tolerance_ms<0 or not math.isfinite(offset_ms):
        raise ValueError('Specify a finite, nonnegative tolerance and a finite time offset')
    def times(events,offset):
        t=[]
        for e in events:
            if e['note'] not in NOTES or str(e['finger']) not in ('2','3'):
                raise ValueError('Expected note C4..B4 and finger 2 or 3')
            t.append(round(1000*(float(e['time_ms'])+offset)))
        if t!=sorted(t):raise ValueError('Events must be in chronological order')
        return t
    a,b=times(truth,offset_ms),times(hits,0)
    ia,ib=Counter(a),Counter(b)
    pairs=match_times(a,b,round(tolerance_ms*1000))
    labels=Counter()
    details=[]
    for i,j in pairs:
        wrong_key=truth[i]['note']!=hits[j]['note']
        wrong_finger=int(truth[i]['finger'])!=int(hits[j]['finger'])
        result=(('exact','finger_only'),('key_only','both_wrong'))[wrong_key][wrong_finger]
        labels[result]+=1
        details.append(dict(truth_index=i,hit_index=j,error_ms=(b[j]-a[i])/1000.,result=result,
                            simultaneous=ia[a[i]]>1 or ib[b[j]]>1))
    x,y={i for i,j in pairs},{j for i,j in pairs}
    def ratio(num,den):return round(num/den,6) if den else None
    k=len(pairs)
    return dict(truth_count=len(a),onsets=len(b),tolerance_ms=tolerance_ms,offset_ms=offset_ms,
                matched=k,missed=len(a)-k,extra=len(b)-k,exact=labels['exact'],
                wrong_key_only=labels['key_only'],wrong_finger_only=labels['finger_only'],
                wrong_both=labels['both_wrong'],time_precision=ratio(k,len(b)),
                time_recall=ratio(k,len(a)),strict_precision=ratio(labels['exact'],len(b)),
                strict_recall=ratio(labels['exact'],len(a)),
                finger_accuracy_on_matches=ratio(labels['exact']+labels['key_only'],k),
                mean_abs_ms=ratio(sum(abs(p['error_ms']) for p in details),k),
                simultaneous_pairs=sum(p['simultaneous'] for p in details),
                missed_indices=sorted(set(range(len(a)))-x),extra_indices=sorted(set(range(len(b)))-y),
                pairs=details)


def evaluate(rows,cal,truth,tolerance_ms,offset_ms=0):
    eng=Engine(cal)
    hits=[]
    gaps=ignored=both=lost=0
    for row in rows:
        before=eng.last
        events=eng.step(row)
        if eng.last==before:
            ignored+=1
            continue
        if before is not None:
            gaps+=((eng.last[1]-before[1])&0xffffffff)-1
        both+=int(len(eng.seen)==2)
        for event in events:
            if event['kind']=='lost':lost+=1
            if event['kind']=='on':
                hits.append(dict(time_ms=round(event['t']*1000,3),note=event['note'],finger=event['finger']))
    if not eng.count:raise ValueError('No valid source messages')
    report=compare(truth,hits,tolerance_ms,offset_ms)
    report.update(calibration_source=cal['source'],fresh=eng.count,ignored=ignored,source_gaps=gaps,
                  both=both,both_fraction=both/(eng.count+gaps),lost_while_pressed=lost,
                  span_ms=(eng.last[2]-eng.first_us)/1000.,hits=hits,truth=truth)
    return report


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('recording',type=Path)
    ap.add_argument('calibration',type=Path)
    ap.add_argument('truth',type=Path,help='ordered CSV with time_ms,note,finger')
    ap.add_argument('--tolerance-ms',required=True,type=float)
    ap.add_argument('--offset-ms',default=0.,type=float,help='add to reference times before matching')
    args=ap.parse_args()
    with args.truth.open(encoding='utf-8-sig',newline='') as f:
        truth=list(csv.DictReader(f))
    with args.recording.open(encoding='utf8') as f:
        report=evaluate((unpack(json.loads(s)) for s in f),load(args.calibration),
                        truth,args.tolerance_ms,args.offset_ms)
    print(json.dumps(report,indent=2,allow_nan=False))
