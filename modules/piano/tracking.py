"""Presentation only. Never feed a retained pose back to the contact or lesson state."""
import math
from piano import NAMES


class Finger:
    def __init__(self):
        self.sample=None
        self.t=None
        self.candidate=None
        self.pose=None

    def update(self,t,point,angle):
        v=tuple(point)+(angle,)
        if not all(math.isfinite(f) for f in v):
            return
        dt=t-self.t if self.t is not None else 1.
        if self.sample is None or dt>=.18 or dt<=0.:
            self.sample=v
        else:
            old=self.sample
            distance=math.hypot(v[0]-old[0],v[1]-old[1])
            # Confirm a large isolated lateral jump before moving the entire wrist.
            if distance>12+640*dt and (self.candidate is None or
                    math.hypot(v[0]-self.candidate[0],v[1]-self.candidate[1])>12.):
                self.candidate=v
                return
            # Slow hands absorb sub-mm stereo jitter. Fast movement must still
            # reach an adjacent key in one or two measured frames.
            cutoff=3.0+min(30.,max(0.,distance-.65)*3.4)
            a=1.-math.exp(-math.tau*dt*cutoff)
            z=1.-math.exp(-math.tau*dt*(4.+min(24.,2.*abs(v[2]-old[2]))))
            f=1.-math.exp(-math.tau*dt*6.)
            self.sample=tuple(x+(y-x)*k for x,y,k in zip(old,v,(a,a,z,f)))
        self.t=t
        self.candidate=None
        # Avoid a one-step change of projected finger length every time an
        # angle hovers at the midpoint between adjacent rendered poses.
        a=self.sample[3]
        if self.pose is None or abs(a-self.pose)>6.:
            self.pose=min(81,round(a/9)*9)


class Motion:
    def __init__(self):
        self.fingers=[Finger(),Finger()]
        self.now=0.
        self.latest=set()

    def update(self,engine,wall):
        t=wall if wall is not None else (engine.last[2]-engine.first_us)*1e-6
        self.now=t
        self.latest.clear()
        for i,name in enumerate(NAMES):
            if name in engine.seen:
                finger=self.fingers[i]
                finger.update(t,engine.seen[name],engine.angles[name])
                if finger.t==t:
                    self.latest.add(i+2)

    def expire(self,now,active):
        self.now=now
        if not active:
            self.latest.clear()

    def points(self,geometry):
        out={}
        for n,f in enumerate(self.fingers,2):
            if f.sample is None:
                continue
            age=max(0.,self.now-f.t)
            if age>=.18:
                continue
            live=n in self.latest and age<.055
            # A grey badge explicitly marks retained, non-measured fingertips.
            alpha=32 if live else min(22,max(1,round(22*(.18-age)/.11)))
            x,y,z,_=f.sample
            out[n]=(x/geometry[0],y/geometry[1],z,f.pose,alpha,live)
        return out
