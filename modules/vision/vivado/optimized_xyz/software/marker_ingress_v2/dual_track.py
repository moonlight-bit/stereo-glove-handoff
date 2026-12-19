"""Two disjoint dorsal sticker chains. Coordinates are in camera 1 mm."""
import math
from itertools import product
import cv2
import numpy as np
from sticker_track import candidates

# Proximal, joint, distal. Bin order is R,G,B.
ORDER = ((0,1,2),(2,0,1))


def dist(a,b):
    return math.sqrt(sum((x-y)**2 for x,y in zip(a,b)))


def cosine(a,b,c,d):
    return sum((y-x)*(v-u) for x,y,u,v in zip(a,b,c,d))/(dist(a,b)*dist(c,d))


def pair_candidates(raw,meter):
    groups = [candidates(regions,None) for regions,flags in raw]
    if any(not g for eye in groups for g in eye):
        return [[],[],[]]
    coords=[]
    for eye,(k,d,r,p) in zip(groups,meter.views):
        xy=np.array([row[1:3] for g in eye for row in g],dtype=np.float64)
        uv=cv2.undistortPoints(xy.reshape(-1,1,2),k,d,R=r,P=p).reshape(-1,2)
        coords.append(np.split(uv,np.cumsum([len(g) for g in eye])[:-1]))
    options=[]
    for color in range(3):
        for i,a in enumerate(groups[0][color]):
            for j,b in enumerate(groups[1][color]):
                u,v=coords[0][color][i],coords[1][color][j]
                dy=abs(u[1]-v[1])
                ratio=abs(math.log(a[3]/b[3]))
                if dy<=2.5 and ratio<1.1:
                    options.append((color,i,j,u,v,dy*.35+ratio*.6,a,b))
    result=[[],[],[]]
    if not options:
        return result
    uv1,uv2=[np.array([row[i] for row in options]).T.copy() for i in (3,4)]
    cloud=cv2.triangulatePoints(meter.views[0][3],meter.views[1][3],uv1,uv2)
    xyz=meter.views[0][2].T.dot(cloud[:3])
    for n,(c,i,j,u,v,cost,a,b) in enumerate(options):
        if abs(cloud[3,n])<1e-9:
            continue
        p=(xyz[:,n]/cloud[3,n]).tolist()
        if not all(math.isfinite(x) for x in p) or not 140<p[2]<850:
            continue
        # Pixel diameter should roughly agree with an 8 mm sticker at this depth.
        diameter=8*abs(meter.views[0][3][0,0])/p[2]
        fill=math.sqrt(a[3]*b[3])/(.785*diameter**2)
        if not .16<fill<2.5:
            continue
        result[c].append((cost+.55*abs(math.log(fill)),p,(c,i),(c,j),a[1:3],b[1:3]))
    return [sorted(g,key=lambda x:x[0])[:5] for g in result]


def chains(groups,order,prev):
    found=[]
    for trip in product(*(groups[c] for c in order)):
        pts=[e[1] for e in trip]
        a,b,c=pts
        l,r=dist(a,b),dist(b,c)
        if not (12<=l<=33 and 10<=r<=29 and dist(a,c)>=12):
            continue
        if cosine(a,b,b,c)<-.57:
            continue
        score=sum(e[0] for e in trip)+abs(l-21)/6+abs(r-18)/6
        if prev:
            drift=sum(dist(x,y) for x,y in zip(prev,pts))/3
            score+=min(drift/14,5)
        found.append((score,pts,{e[2] for e in trip},{e[3] for e in trip},trip))
    return sorted(found,key=lambda x:x[0])[:10]


def match(groups,prev):
    choices=[chains(groups,order,p) for order,p in zip(ORDER,prev)]
    ranked=[]
    for f,g in product(*choices):
        if f[2]&g[2] or f[3]&g[3]:
            continue
        a,b,_=f[1]
        d,e,_=g[1]
        spacing=dist(a,d)
        if not 12<spacing<70:
            continue
        parallel=cosine(a,b,d,e)
        if parallel<.35 or abs(cosine(a,b,a,d))>.88:
            continue
        score=f[0]+g[0]+2*(1-parallel)+abs(spacing-27)/25
        ranked.append((score,f,g))
    ranked.sort(key=lambda x:x[0])
    if ranked:
        if len(ranked)>1 and ranked[1][0]-ranked[0][0]<.45:
            return [None,None],'ambiguous'
        return list(ranked[0][1:]),'both'
    # A single surviving chain may only continue a previously locked identity.
    partial=[]
    for old,opts in zip(prev,choices):
        if not old or not opts or (len(opts)>1 and opts[1][0]-opts[0][0]<.45):
            partial.append(None)
        else:
            partial.append(opts[0] if max(dist(x,y) for x,y in zip(old,opts[0][1]))<22 else None)
    if sum(x is not None for x in partial)==1:
        return partial,'partial'
    return [None,None],'waiting'


class DualTracker:
    def __init__(self):
        self.last=None
        self.locked=-1

    def read(self,raw,meter,t):
        if len(raw)!=2 or any(err for regs,err in raw):
            return [None,None],'hardware'
        prev=self.last if t-self.locked<.32 and self.last else (None,None)
        matches,status=match(pair_candidates(raw,meter),prev)
        if status=='both':
            self.last=[x[1] for x in matches]
            self.locked=t
        return [dict(cm=[[x/10 for x in p] for p in item[1]],
                     uv=[[e[side] for e in item[4]] for side in (4,5)]) if item else None
                for item in matches],status
