"""Paced 64 Hz synthetic joints or same-board read-only source, 60 Hz software surface."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import time

from display565 import Screen, snapshot
from observe import SOURCE, fresh
from piano import BASE, Engine, Lesson, NAMES, load


class Practice:
    """One-note exercise. Sensor events are preserved even when scoring is paused."""
    def __init__(self,cal,score):
        self.engine=Engine(cal)
        self.lesson=Lesson(score)
        self.prompt=self.lesson.target
        self.code='untracked'
        self.hit={}
        self.blocked=True
        self.answers=[]

    def advance(self,row,wall=None):
        eng=self.engine
        old=eng.count
        ev=eng.step(row,wall)
        if old==eng.count:
            return False
        hits=[v for v in ev if v['kind']=='on']
        if len(eng.seen)<2 or any(v['kind']=='lost' for v in ev):
            self.blocked=True
        if self.blocked:
            # After a gap, require both fingers to be visibly above their release bands.
            if len(eng.seen)<2 or eng.pressed or any(eng.seen[k][2]<eng.cfg[k][4] for k in NAMES):
                self.code,self.hit='untracked',{}
                return True
            self.blocked=False
        if not eng.pressed:
            self.hit={}
            self.prompt=self.lesson.target or self.lesson.notes[-1]
            self.code='ready' if self.lesson.target else 'done'
        elif hits and len(eng.pressed)==1 and self.lesson.target and not self.hit:
            self.hit=hits[0]
            self.prompt=self.lesson.target
            self.code=self.lesson.judge(self.hit)
            self.answers.append(self.code)
        elif hits:
            # A chord must not consume two consecutive targets on a single frame.
            self.hit={}
            self.code='release'
        return True

    def expire(self,now):
        self.engine.expire(now)
        if self.engine.last_wall is None:
            self.code,self.hit,self.blocked='untracked',{},True

    def draw(self,view):
        eng=self.engine
        angles=[eng.angles.get(n) for n in NAMES]
        visible={i for i,k in enumerate(NAMES,2) if k in eng.seen}
        finger=self.hit.get('finger',self.prompt['finger'])
        pt=eng.seen.get(NAMES[finger-2])
        anchor=None if pt is None else (pt[0]/eng.geometry[0],pt[1]/eng.geometry[1])
        state=self.code,self.prompt,self.hit,angles,visible,self.lesson.pos
        return view.paint(state,anchor)


def synthetic():
    from fixtures import demo
    records=[]
    for i,row in enumerate(demo()):
        # Exercise every dirty region with changing poses, including a missing finger.
        for k in row['degrees']:
            row['degrees'][k]=row['filtered_degrees'][k]=(
                row['degrees'][k]+6+5*math.sin(i*.25+(k=='index')))
            for pt in row['xyz_mm'][k]:
                pt[0]+=2.5*math.sin(i*.16)
        records.append(json.dumps(row,separators=(',',':')))
    return records


def distribution(seq):
    t=sorted(seq)
    if not t:
        return None
    return dict(mean=round(sum(t)/len(t),3),p95=round(t[math.ceil(.95*len(t))-1],3),
                maximum=round(t[-1],3))


def run(cal,score,cycles=4,live_seconds=None,save=None):
    """Only the simulation supplies source timestamps. All software deadlines use one CPU clock."""
    live=live_seconds is not None
    if live and cal.get('source')!='measured':
        raise ValueError('A measured calibration is required for the live source')
    records=None if live else synthetic()
    duration=live_seconds if live else cycles*len(records)/64.
    view=Screen(score,'LIVE JOINTS' if live else 'SYNTHETIC INPUT')
    size=round(duration*60)
    session=Practice(cal,score)
    counts=Counter()
    draws,late,cost=[],[],[]
    frames=reads=0
    last_update=0
    cycle_scores=[]
    # First display deadline halfway through the first period. Source and paint
    # have independent clocks. Catch up inputs in order but never replay old display slots.
    start=time.perf_counter()
    while frames<size:
        render_at=(frames+.5)/60.
        acquire_at=reads/(500. if live else 64.)
        wait=start+min(acquire_at,render_at)-time.perf_counter()
        if wait>0:
            time.sleep(wait)
        if acquire_at<=render_at:
            t=time.perf_counter()
            if live:
                try:row=load(SOURCE)
                except (OSError,ValueError):row=None
                now=time.monotonic()
                session.expire(now)
                ok=fresh(row,now) and session.advance(row,now)
                reads=max(reads+1,int((time.perf_counter()-start)*500))
            else:
                i=reads%len(records)
                if i==0 and reads:
                    cycle_scores.append(session.lesson.pos)
                    session=Practice(cal,score)
                row=json.loads(records[i])
                ok=session.advance(row)
                reads+=1
            if ok:
                counts['observations']+=1
                counts['both']+=int(len(session.engine.seen)==2)
                cost.append((time.perf_counter()-t)*1000)
            continue
        t=time.perf_counter()
        session.draw(view)
        end=time.perf_counter()
        draws.append((end-t)*1000)
        late.append((end-start-render_at)*1000)
        counts['late']+=int(end-start>render_at+1./60)
        counts['new_source_renders']+=int(counts['observations']!=last_update)
        last_update=counts['observations']
        frames+=1
        skip=min(size-frames,max(0,int((end-start)*60-.5)-frames+1))
        frames+=skip
        counts['skipped']+=skip
    elapsed=time.perf_counter()-start
    if elapsed<duration:
        time.sleep(duration-elapsed)
    elapsed=time.perf_counter()-start
    cycle_scores.append(session.lesson.pos)
    if save:
        snapshot(view.pixels).save(str(save))
    return dict(source='live' if live else 'synthetic',wall_s=round(elapsed,4),
                updates=counts['observations'],both=counts['both'],
                update_hz=round(counts['observations']/elapsed,3),paint_hz=round(len(draws)/elapsed,3),
                slots=size,painted=len(draws),new_source_renders=counts['new_source_renders'],
                skipped=counts['skipped'],late=counts['late'],completed=cycle_scores,
                decode_step_ms=distribution(cost),paint_ms=distribution(draws),
                schedule_to_ready_ms=distribution(late))


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cycles',type=int,default=4,help='3.75 s per synthetic cycle')
    ap.add_argument('--live-seconds',type=int)
    ap.add_argument('--calibration',type=Path)
    ap.add_argument('--save-last',type=Path,help='PNG after timing ends')
    args=ap.parse_args()
    if args.live_seconds is not None:
        if args.live_seconds<=0 or args.calibration is None:
            ap.error('live mode needs positive duration and --calibration')
        calibration=load(args.calibration)
    else:
        if args.cycles<=0 or args.calibration:
            ap.error('synthetic mode uses a positive cycle count and its own calibration')
        from calibrate import fit
        from fixtures import samples
        calibration=fit(samples())
    print(json.dumps(run(calibration,load(BASE/'exercise.json'),args.cycles,
                         args.live_seconds,args.save_last),indent=2))
