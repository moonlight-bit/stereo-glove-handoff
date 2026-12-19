"""CPU microbenchmarks, synthetic samples in memory. No PNG, camera, display or pacing."""
import math
import time
from teaching_view import Preview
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
    view=Preview()
    seq=list(events.values())
    assert len(seq)==4
    ts=[]
    for i in range(36):
        t=time.perf_counter()
        view.paint(seq[i%4])
        if i>=4:
            ts.append(1000*(time.perf_counter()-t))
    stats('rebuild cache',ts)


if __name__=='__main__':main()
