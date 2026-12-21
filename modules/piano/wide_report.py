"""Summarise a four_live or wide_live session without filling in missing observations."""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from four_live import summary
from four_lesson import IDS


def analyze(data):
    report,rows = data['report'],data['rows']
    start = next((i for i,r in enumerate(rows) if r[2]=='play'),len(rows))
    play = rows[start:]
    steps = [a for a in report['attempts'] if a['status']=='ok']
    counts = Counter(a['status'] for a in report['attempts'])
    events = Counter(e[2] for e in report['events'])
    result = dict(phase=report['phase'],steps=report['steps'],attempts=dict(counts),
                  events=dict(events),exercise=summary(play),by_step=[],
                  j6=report['j6'],expired=report['expired'],errors=report['errors'])
    if not play:
        return result
    # Compare the same prefix even if a session timed out, or the hands
    # were removed after the last note. Include all retries and waits.
    for a in steps:
        clip = [r for r in play if r[1]<=a['stamp']]
        result['by_step'].append(dict(through=a['step'],span_us=a['spread_us'],
                                      cumulative=summary(clip)))
    by_digit = {}
    for k in IDS:
        obs = [r[1] for r in play if k in r[3]]
        times = [play[0][1]]+obs+[play[-1][1]]
        by_digit[k] = dict(measured_frames=len(obs),
                           max_observation_interval_ms=round(max(np.diff(times))*.001,2))
    result['tracking'] = by_digit
    if 'wide' in report:
        x = report['wide']['target_x_mm']
        pitch = report['wide']['pitch']
        # One snapshot counts only when all four pads were visible at once.
        # No key/contact is inferred from span or from an observed neighbour.
        complete = [r[3] for r in play if all(k in r[3] for k in IDS)]
        spans = [h['R3'][0]-h['L3'][0] for h in complete]
        gaps = {side:[abs(h[side+'2'][0]-h[side+'3'][0]) for h in complete] for side in 'LR'}
        result['coverage'] = dict(target_span_mm=round(x['R3']-x['L3'],2),
            widest_complete_mm=round(max(spans),2) if spans else None,
            four_in_target_x=sum(all(abs(h[k][0]-x[k])<pitch/2-2 for k in IDS) for h in complete),
            median_spacing_mm={k:round(float(np.median(v)),2) if v else None for k,v in gaps.items()})
    return result


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace',type=Path)
    p.add_argument('--out',type=Path)
    args = p.parse_args()
    stats = analyze(json.loads(args.trace.read_text(encoding='utf8')))
    brief = {k:v for k,v in stats.items() if k!='by_step'}
    print(json.dumps(brief,indent=2,allow_nan=False))
    for step in stats['by_step']:
        c = step['cumulative']
        print(step['through'],step['span_us']/1000,c['frames'],c.get('all_four_hz'))
    if args.out:
        with args.out.open('x',encoding='utf8') as out:
            json.dump(stats,out,indent=2,allow_nan=False)
