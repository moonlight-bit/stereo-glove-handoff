"""Timed right-hand demonstration. Uses the same 720p RGB565 surface as live lessons."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path
import time

from display565 import Screen
from posture import teacher
from repertoire import read_score,steps


class Performance:
    def __init__(self,score):
        self.groups=steps(score)
        self.times=[g['time_ms'] for g in self.groups]
        self.end=max(n['time_ms']+n['duration_ms'] for n in score['notes'])
        # Sustain each digit independently across later attacks.
        self.frames=[]
        held={}
        for n in score['notes']:
            t=n['time_ms']
            if not self.frames or self.frames[-1][0]!=t:
                held={f:v for f,v in held.items() if v[1]>t}
                self.frames.append((t,held))
            held[n['finger']]=(n['note'],t+n['duration_ms'])
        self.poses=[]
        for t,fingers in self.frames:
            chord=tuple((n,f) for f,(n,end) in sorted(fingers.items()))
            self.poses.append(teacher(chord,1.))

    def pose(self,ms):
        i=max(0,bisect_right(self.times,ms)-1)
        t,fingers=self.frames[i]
        j=min(i+1,len(self.frames)-1)
        next_t=self.times[j] if j!=i else self.end+1000
        def smooth(u):
            u=min(1.,max(0.,u))
            return u*u*(3-2*u)
        def mix(a,b,u):
            return tuple(round(x+(y-x)*u) for x,y in zip(a,b))
        # Begin transferring the wrist before a position change. A held
        # finger remains planted until its own release time.
        lead=min(190.,(next_t-t)*.45)
        p=smooth((ms-next_t+lead)/lead)
        (a,old),(b,new)=self.poses[i],self.poses[j]
        wrist=mix(a,b,p)
        held=[]
        parts={}
        for f in range(1,6):
            x,y,bend,alpha=old[f]
            if f in fingers:
                n,end=fingers[f]
                if t<=ms<end:
                    held.append((n,f))
                    parts[f]=old[f]
                    continue
                if ms<t:
                    lift=smooth((t-ms)/130.)
                else:
                    lift=smooth((ms-end)/max(1.,min(95.,(next_t-end)*.48)))
                y-=round(27*lift)
                bend-=round(lift)
                if ms>=end:
                    transfer=max(end,next_t-lead)
                    u=smooth((ms-transfer)/max(1.,next_t-transfer))
                else:u=0.
            else:u=p
            parts[f]=mix((x,y,bend,alpha),new[f],u)
        return i,self.groups[i]['keys'],tuple(held),wrist,parts


def play(score,sink=None,video=None,speed=1.):
    perf=Performance(score)
    view=Screen(score)
    for g in perf.groups[:10]:
        view.background(g['keys'],None,False,None)
    start=time.monotonic()
    total=(perf.end+900)/1000./speed
    frames=0
    while True:
        elapsed=frames/30. if video is not None else time.monotonic()-start
        if elapsed>=total:break
        pixels=view.demonstrate(perf.pose(elapsed*1000*speed-650))
        if sink is not None:sink.present(view)
        if video is not None:
            import cv2
            video.write(cv2.cvtColor(pixels.view('uint8').reshape(720,1280,2),cv2.COLOR_BGR5652BGR))
        frames+=1
        if video is None:
            delay=start+(int(elapsed*60)+1)/60.-time.monotonic()
            if delay>0:time.sleep(delay)
    result=dict(steps=len(perf.groups),frames=frames,seconds=total)
    if sink is not None:result['j6']=sink.finish(time.monotonic()-start)
    return result


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('score',type=Path)
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--j6',action='store_true')
    mode.add_argument('--video',type=Path)
    ap.add_argument('--speed',type=float,default=1.)
    args=ap.parse_args()
    if not .25<=args.speed<=2:ap.error('Choose 0.25 to 2 times speed')
    score=read_score(args.score)
    if args.j6:
        from j6 import display
        with display() as sink:
            print(json.dumps(play(score,sink=sink,speed=args.speed)))
    else:
        from preview_audio import encoder
        if args.video.exists():ap.error('Choose a new video file')
        with encoder(args.video,score,args.speed) as writer:
            print(play(score,video=writer,speed=args.speed))
