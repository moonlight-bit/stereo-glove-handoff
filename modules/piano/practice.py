"""Paced 64 Hz synthetic joints or same-board read-only source, 60 Hz software surface."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import time

from display565 import Screen, snapshot
from observe import SOURCE, fresh
from orange import decode,prepare
from piano import BASE, Engine, Lesson, NAMES, load
from tracking import Motion
from repertoire import keys,read_score,steps


class Practice:
    """One attack per step, including overlapping two-finger contacts."""
    def __init__(self,cal,score,follow_paper=False):
        self.engine=Engine(cal)
        self.motion=Motion()
        self.lesson=Lesson(score)
        self.base_cal=cal
        self.follow_paper=follow_paper
        self.paper_rev=0
        self.paper_paused=follow_paper
        self.restart()

    def restart(self):
        """Reset the exercise, never the still-live tracker or its frame clock."""
        self.lesson.pos=0
        self.lesson.pending.clear()
        self.prompt=self.lesson.target
        self.code='paper' if self.paper_paused else 'untracked'
        self.hit={}
        self.blocked=True
        self.answers=[]
        self.cue=None

    def _plane(self,pose):
        if type(pose) is int:
            return self.paper_rev>0 and pose==self.paper_rev
        if not isinstance(pose,dict):
            return False
        rev=pose.get('rev')
        if type(rev) is not int or rev<1 or rev<self.paper_rev:
            return False
        if rev==self.paper_rev:
            return True
        try:
            if pose['rings'] not in (4,5,6) or not 0<=pose['residual']<=2.5:
                return False
            cal=dict(self.base_cal,axes=pose['axes'],origin_mm=pose['origin_mm'])
            eng=Engine(cal)
        except (KeyError,ValueError,TypeError,OverflowError):
            return False
        # No contact, held pose or downward velocity crosses a plane change.
        # Keep lesson progress, calibration offsets and source-frame identity.
        eng.last,eng.first_us,eng.count=self.engine.last,self.engine.first_us,self.engine.count
        self.engine=eng
        self.paper_rev=rev
        self.lesson.pending.clear()
        self.motion=Motion()
        self.blocked=True
        self.hit={}
        return True

    def advance(self,row,wall=None):
        if self.follow_paper:
            self.paper_paused=not self._plane(row.get('paper'))
            if self.paper_paused:
                row=dict(row,status='paper',degrees={})
        eng=self.engine
        old=eng.count
        ev=eng.step(row,wall)
        if old==eng.count:
            return False
        self.motion.update(eng,wall)
        if self.paper_paused:
            self.lesson.pending.clear()
            self.cue=None
            self.code,self.hit,self.blocked='paper',{},True
            return True
        hits=[v for v in ev if v['kind']=='on']
        if len(eng.seen)<2 or any(v['kind']=='lost' for v in ev):
            self.lesson.pending.clear()
            self.blocked=True
        if self.blocked:
            self.cue=None
            # After a gap, require both fingers to be visibly above their release bands.
            if len(eng.seen)<2 or eng.pressed or any(eng.seen[k][2]<eng.cfg[k][4] for k in NAMES):
                self.code,self.hit='untracked',{}
                return True
            self.blocked=False
        if not eng.pressed:
            if self.lesson.pending:
                # The first finger lifted before its partner arrived.
                # A tracking gap clears pending above without a penalty.
                self.answers.append('together')
            self.lesson.pending.clear()
            self.hit={}
            self.prompt=self.lesson.target or self.lesson.notes[-1]
            if self.code!='ready':
                self.cue=eng.last[2]
            self.code='ready' if self.lesson.target else 'done'
        elif self.lesson.pending and not self.lesson.pending.keys()<=eng.pressed.keys():
            self.lesson.pending.clear()
            self.hit={'retry':True}
            self.code='together'
            self.answers.append(self.code)
        elif self.lesson.pending and (eng.last[2]-eng.first_us)*1e-6-min(self.lesson.pending.values())>.095:
            self.lesson.pending.clear()
            self.hit={'retry':True}
            self.code='together'
            self.answers.append(self.code)
        elif hits and self.lesson.target and not self.hit and len(keys(self.lesson.target))==2:
            self.prompt=self.lesson.target
            for event in hits:
                self.code=self.lesson.judge(event)
                if not self.lesson.pending:
                    self.hit=event
                    self.answers.append(self.code)
                    break
        elif hits and len(eng.pressed)==1 and self.lesson.target and not self.hit:
            self.hit=hits[0]
            self.prompt=self.lesson.target
            self.code=self.lesson.judge(self.hit)
            self.answers.append(self.code)
        elif hits:
            # Never accept the next attack while a key from the previous
            # judgement is still held, including repeated taps of its partner.
            if not self.hit:
                self.hit={'retry':True}
                self.code='release'
        return True

    def expire(self,now):
        self.engine.expire(now)
        self.motion.expire(now,self.engine.last_wall is not None)
        if self.engine.last_wall is None:
            self.lesson.pending.clear()
            self.code,self.hit,self.blocked='paper' if self.paper_paused else 'untracked',{},True

    def draw(self,view):
        eng=self.engine
        angles=[eng.angles.get(n) for n in NAMES]
        visible={i for i,k in enumerate(NAMES,2) if k in eng.seen}
        goal=self.prompt
        if self.code=='ready' and self.cue is not None:
            elapsed=eng.last[2]-self.cue
            if elapsed<120000:
                # Two extra cached poses per attack, driven by the PL clock.
                goal=dict(goal,pressure=0. if elapsed<60000 else .5)
        code=self.code
        if (code=='correct' and len(eng.pressed)==1 and
                len(keys(goal))==2):
            code='lift'+str(next(iter(eng.pressed)))
        state=code,goal,self.hit,angles,visible,self.lesson.pos
        return view.paint(state,{} if self.paper_paused else self.motion.points(eng.geometry))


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
                pt[1]+=20.  # Place the demo on the 30 mm strike lines.
        records.append(json.dumps(row,separators=(',',':')))
    return records


def distribution(seq):
    t=sorted(seq)
    if not t:
        return None
    return dict(mean=round(sum(t)/len(t),3),p95=round(t[math.ceil(.95*len(t))-1],3),
                maximum=round(t[-1],3))


def skip_slots(elapsed,frames,size):
    # Keep the most recent due slot, even when an input or a flip finished
    # a millisecond late. Drop older deadlines rather than burst-replaying.
    return min(size-frames,max(0,int(elapsed*60-.5)-frames))


def lesson_report(lesson,cycles,feedback):
    # The last entry may be a partial round. Never count a pause as a miss.
    return dict(rounds=cycles.count(len(lesson.notes)),hits=feedback['correct'],
                wrong_notes=feedback['wrong_key'],wrong_digits=feedback['wrong_finger'],
                unsynced=feedback['together'],chords=len(lesson.chord_ms),
                spread=round(sum(lesson.chord_ms)/len(lesson.chord_ms),2) if lesson.chord_ms else None)


def preview(score,save=None,display=None):
    """Park a reproducible, explicitly simulated scene without starting the cameras."""
    import hashlib
    view=Screen(score)
    tips={2:(2.55,.22,14.,30.,32,True),3:(3.43,.3,22.,24.,32,True)}
    view.paint(('ready',steps(score)[0],{},[30.,24.],{2,3},0),tips)
    if save:
        snapshot(view.pixels).save(str(save))
    if display is not None:
        display.present(view)
        display.finish(1.)
    return dict(source='synthetic',rgb565_sha256=hashlib.sha256(view.pixels.tobytes()).hexdigest())


def run(cal,score,cycles=4,live_seconds=None,save=None,display=None,follow_paper=False,guard=None,view=None):
    """Only the simulation supplies source timestamps. All software deadlines use one CPU clock."""
    live=live_seconds is not None
    if live and cal.get('source')!='measured':
        raise ValueError('A measured calibration is required for the live source')
    records=None if live else synthetic()
    duration=live_seconds if live else cycles*len(records)/64.
    if view is None:
        view=Screen(score,'LIVE JOINTS' if live else 'SYNTHETIC INPUT')
    size=round(duration*60)
    session=Practice(cal,score,follow_paper)
    if live and session.engine.orange:
        prepare()
    counts=Counter()
    draws,late,cost=[],[],[]
    frames=reads=0
    feed=getattr(guard,'feed',None) if live else None
    input_age=[]
    batch=0
    prev_source=None
    last_update=0
    restart_at=None
    feedback=Counter()
    events=Counter()
    prev_seq=None
    heights={k:[float('inf'),-float('inf')] for k in NAMES}
    cycle_scores=[]
    # First display deadline halfway through the first period. Source and paint
    # have independent clocks. Catch up inputs in order but never replay old display slots.
    if guard:
        guard.begin()
    if feed:
        feed.discard_startup()
    start=time.perf_counter()
    while frames<size:
        render_at=(frames+.5)/60.
        if feed:
            # Drain fresh packets in order before composing a frame. At most
            # four 64 Hz samples fit in the 50 ms freshness window.
            wait=start+render_at-time.perf_counter()
            packet=feed.receive(wait) if batch<4 or wait>0 else None
            acquire=packet is not None
            if not acquire:
                now=time.monotonic()
                session.expire(now)
                guard.check(now)
        else:
            acquire_at=reads/(500. if live else 64.)
            wait=start+min(acquire_at,render_at)-time.perf_counter()
            if wait>0:
                time.sleep(wait)
            acquire=acquire_at<=render_at
        if acquire:
            t=time.perf_counter()
            if live:
                if feed:
                    batch+=1
                try:row=json.loads(packet) if feed else load(SOURCE)
                except (OSError,ValueError):row=None
                now=time.monotonic()
                session.expire(now)
                before=len(session.answers)
                ok=False
                valid=fresh(row,now)
                if valid and row['seq']!=prev_seq:
                    if display is not None and restart_at is not None and now>=restart_at:
                        cycle_scores.append(session.lesson.pos)
                        session.restart()
                        before=0
                        restart_at=None
                    prev_seq=row['seq']
                    if session.engine.orange and not (feed and 'pad_xyz_mm' in row):
                        decode(row)
                    pressed=set(session.engine.pressed)
                    ok=session.advance(row,now)
                    if ok:
                        input_age.append((now-row['monotonic'])*1000)
                        source=row['source_frame_id']
                        if prev_source is not None:
                            counts['source_gaps']+=((source-prev_source)&0xffffffff)-1
                        prev_source=source
                    for k,p in session.engine.seen.items():
                        bounds=heights[k]
                        bounds[0]=min(bounds[0],p[2])
                        bounds[1]=max(bounds[1],p[2])
                    for f,n in session.engine.pressed.items():
                        if f not in pressed:events[str(f)+'/'+n]+=1
                if len(session.answers)>before:
                    feedback[session.answers[-1]]+=1
                if guard:
                    guard.check(now,ok)
                if feed and not valid:
                    counts['stale']+=1
                if session.code=='done' and restart_at is None:
                    restart_at=now+2.
                if not feed:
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
                counts['paper_paused']+=int(session.paper_paused)
                counts['both']+=int(len(session.engine.seen)==2)
                cost.append((time.perf_counter()-t)*1000)
            continue
        batch=0
        t=time.perf_counter()
        session.draw(view)
        if display is not None:
            display.present(view)
        end=time.perf_counter()
        draws.append((end-t)*1000)
        late.append((end-start-render_at)*1000)
        counts['late']+=int(end-start>render_at+1./60)
        counts['new_source_renders']+=int(counts['observations']!=last_update)
        last_update=counts['observations']
        frames+=1
        skip=skip_slots(end-start,frames,size)
        frames+=skip
        counts['skipped']+=skip
    elapsed=time.perf_counter()-start
    if elapsed<duration:
        time.sleep(duration-elapsed)
    elapsed=time.perf_counter()-start
    cycle_scores.append(session.lesson.pos)
    if save:
        snapshot(view.pixels).save(str(save))
    result=dict(source='live' if live else 'synthetic',wall_s=round(elapsed,4),
                updates=counts['observations'],both=counts['both'],
                update_hz=round(counts['observations']/elapsed,3),paint_hz=round(len(draws)/elapsed,3),
                slots=size,painted=len(draws),new_source_renders=counts['new_source_renders'],
                skipped=counts['skipped'],late=counts['late'],completed=cycle_scores,
                decode_step_ms=distribution(cost),paint_ms=distribution(draws),
                schedule_to_ready_ms=distribution(late))
    if live:
        result['input']=dict(transport='socketpair' if feed else 'latest_file',
                             source_gaps=counts['source_gaps'],stale_packets=counts['stale'],
                             both_hz=round(counts['both']/elapsed,3),age_ms=distribution(input_age))
    if display is not None:
        result['j6']=display.finish(elapsed)
        if live:
            if follow_paper:
                result['paper']=dict(revision=session.paper_rev,paused_samples=counts['paper_paused'])
            result['feedback']=dict(feedback)
            result['lesson']=lesson_report(session.lesson,cycle_scores,feedback)
            result['key_down']=dict(events)
            result['height_mm']={k:v for k,v in heights.items() if math.isfinite(v[0])}
            # The transmitter scans the last page indefinitely. Make the
            # timeout visible without counting this page in the play rate.
            view.summary(result['lesson'])
            display.present(view)
            display.finish(1.)
    return result


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cycles',type=int,default=4,help='3.75 s per synthetic cycle')
    ap.add_argument('--live-seconds',type=int)
    ap.add_argument('--j6',action='store_true',help='output to the combined PCLK/J6 overlay')
    ap.add_argument('--still',action='store_true',help='park a simulated concert scene')
    ap.add_argument('--ab30-preview',action='store_true',help='synthetic only, already parked AB30')
    ap.add_argument('--calibration',type=Path)
    ap.add_argument('--score',type=Path,help='annotated CSV or JSON for live practice or still')
    ap.add_argument('--save-last',type=Path,help='PNG after timing ends')
    args=ap.parse_args()
    if args.score and not args.still and args.live_seconds is None:
        ap.error('For timed playback use perform.py. Synthetic cycles have a fixed test sequence.')
    score=read_score(args.score or BASE/'exercise.json',live=not args.still)
    if args.still:
        if args.live_seconds is not None or args.calibration or args.ab30_preview:
            ap.error('--still is only available on the local or J6 simulated display')
        if args.j6:
            from j6 import display
            with display() as sink:
                result=preview(score,args.save_last,sink)
        else:
            result=preview(score,args.save_last)
        print(json.dumps(result))
        raise SystemExit()
    if args.ab30_preview and (args.j6 or args.live_seconds is not None):
        ap.error('AB30 can only preview synthetic lessons')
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
    inputs=(calibration,score,args.cycles,args.live_seconds,args.save_last)
    if args.j6 or args.ab30_preview:
        from j6 import display
        with display(args.ab30_preview) as sink:
            result=run(*inputs,display=sink)
    else:
        result=run(*inputs)
    print(json.dumps(result,indent=2))
