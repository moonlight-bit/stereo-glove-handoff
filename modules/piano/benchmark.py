"""CPU microbenchmarks, synthetic samples in memory. No PNG, camera, display or pacing."""
import math
import time
from teaching_view import Preview
from display565 import Screen,snapshot
from piano import BASE, Engine, Lesson, NAMES, fk, load
from fixtures import demo, samples
from calibrate import fit


def stats(name,ticks):
    p95=sorted(ticks)[math.ceil(len(ticks)*.95)-1]
    print(name,len(ticks),'samples; mean/p95/max ms',
          *[round(n,3) for n in (sum(ticks)/len(ticks),p95,max(ticks))])


def main():
    events={}
    ts=[]
    cal=fit(samples())
    score=load(BASE/'exercise.json')
    for run in range(6):
        eng=Engine(cal)
        lesson=Lesson(score)
        for row in demo():
            t=time.perf_counter()
            ev=eng.step(row)
            a=[eng.angles.get(k) for k in NAMES]
            vis={j for j,k in enumerate(NAMES,2) if k in eng.seen}
            if len(vis)<2 and lesson.target:
                events['untracked']=('untracked',lesson.target,{},a,vis,lesson.pos)
            for e in ev:
                goal=lesson.target
                code=lesson.judge(e)
                if e['kind']=='on':
                    events[code]=(code,goal,e,a,vis,lesson.pos)
            fk([.015,.22,.23,.31,.32],a)
            if run:
                ts.append((time.perf_counter()-t)*1000)
    stats('step + judge + single FK',ts)
    seq=list(events.values())
    assert len(seq)==4
    t=time.perf_counter()
    native=Screen(score)
    print('RGB565 setup ms',round((time.perf_counter()-t)*1000,2))
    for name,view in [('Pillow',Preview()),('RGB565',native)]:
        for switch in (False,True):
            ts=[]
            for i in range(184):
                a=[26+12*math.sin(i*.13),12+8*math.cos(i*.09)]
                s=seq[i%4] if switch else events['wrong_finger']
                state=s[:3]+(a,)+s[4:]
                t=time.perf_counter()
                view.paint(state)
                if i>=4:ts.append(1000*(time.perf_counter()-t))
            stats(name+(' switching' if switch else ' motion'),ts)
    for code,state in events.items():
        snapshot(native.paint(state)).save(str(BASE/'build'/(code+'.png')))


if __name__=='__main__':main()
