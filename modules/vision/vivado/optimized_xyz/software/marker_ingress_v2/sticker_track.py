"""Sparse stereo association for a single RGB triplet, Python 3.6."""
import math
from itertools import product
from glove_roi import regions_near
import cv2
import numpy as np
from sticker_meter import triangulate

COLORS = ('red','green','blue')


def candidates(regions, previous, min_fill=.36):
    groups = [[] for _ in COLORS]
    for r in regions:
        if r['color'] not in COLORS:
            continue
        i = COLORS.index(r['color'])
        x,y,w,h = r['bbox']
        a = r['area_px']
        if min(x,y)<=0 or x+w>=640 or y+h>=720 or min(w,h)<.36*max(w,h):
            continue
        fill = a/(w*h)
        if fill<min_fill or a<28:
            continue
        u,v = r['u'],r['v']
        score = .5*math.log(a)+min(.8,fill)+.45*min(w,h)/max(w,h)
        if previous is not None:
            distance = math.hypot(u-previous[i,0],v-previous[i,1])
            score += 3.0*max(0,1-distance/72)
        groups[i].append((score,u,v,a))
    return [sorted(group,reverse=True)[:4] for group in groups]


class Tracker:
    def __init__(self):
        self.last = None
        self.time = -1
        self.segments = None

    def read(self, hardware, token, meter, now, cached=None):
        self.raw = []
        views = []
        for side,eye in enumerate(('R','L')):
            if cached is None:
                regions, info = hardware.eye(token,eye)
                errors = info['errors']
            else:
                regions,errors = cached[side]
            self.raw.append((regions,errors))
            if errors:
                return None,None,'hardware_%d'%errors
            prev = self.last[side] if now-self.time<.22 and self.last is not None else None
            groups = candidates(regions,prev)
            for i,g in enumerate(groups):
                if not g:
                    return None,None,'missing_{}_{}'.format(side,COLORS[i])
            views.append(groups)
        points,result,reason = associate(views,meter,self.segments if now-self.time<.22 else None)
        if result is not None:
            lengths = result['mm'][::2]
            if self.segments and now-self.time<.22 and max(self.segments)<35 and any(
                    abs(a-b)>max(4.,b*.24) for a,b in zip(lengths,self.segments)):
                return None,None,'stereo'
            self.segments = lengths
            self.last,self.time = points,now
        return points,result,reason


def choose_triplet(groups,meter,segments):
    # Triangulate only a bounded set of close contenders; never guess a tied identity.
    if any(len(g)>3 for g in groups):
        return None
    ranked=[]
    for triple in product(*groups):
        pts=[np.asarray([pair[side][1:3] for pair in triple],dtype=float) for side in (1,2)]
        result=triangulate(pts,meter,2.5)
        if not result:
            continue
        a,c,b=result['mm']
        if not (7<=min(a,c,b) and max(a,c,b)<=135):
            continue
        score=sum(pair[0] for pair in triple)
        if segments and max(segments)<35:
            penalties=[abs(x-y)/max(4.,.24*y) for x,y in zip((a,b),segments)]
            if max(penalties)>1:
                continue
            score-=sum(penalties)
        elif not (a<=40 and b<=40 and c<=75 or
                  abs(a-59)<12 and abs(b-75)<15 and abs(c-74)<15):
            continue
        ranked.append((score,pts,result))
    ranked.sort(key=lambda x:x[0],reverse=True)
    if not ranked or (len(ranked)>1 and ranked[0][0]-ranked[1][0]<.45):
        return None
    return ranked[0][1],ranked[0][2],'ok'


def associate(views,meter,segments=None):
    if all(len(group)==1 for view in views for group in view):
        points = [np.array([g[0][1:3] for g in view],dtype=float) for view in views]
    else:
        rect = []
        for view,(k,d,r,p) in zip(views,meter.views):
            xy = np.array([c[1:3] for g in view for c in g],dtype=float)
            y = cv2.undistortPoints(xy.reshape(-1,1,2),k,d,R=r,P=p).reshape(-1,2)[:,1]
            rect.append(np.split(y,np.cumsum([len(g) for g in view])[:-1]))
        points = [[],[]]
        shortlist=[]
        ambiguous=None
        for i,color in enumerate(COLORS):
            options = []
            for j,a in enumerate(views[0][i]):
                for k,b in enumerate(views[1][i]):
                    error = abs(rect[0][i][j]-rect[1][i][k])
                    ratio = abs(math.log(a[3]/b[3]))
                    if error<=2.5 and ratio<1.5:
                        options.append((a[0]+b[0]-.55*error-.6*ratio,a,b))
            options.sort(reverse=True)
            if not options:
                return None,None,'ambiguous_'+color
            if len(options)>1 and options[0][0]-options[1][0]<.35:
                ambiguous=color
            shortlist.append([v for v in options if options[0][0]-v[0]<.45])
            for side in range(2):
                points[side].append(options[0][1+side][1:3])
        if ambiguous:
            return choose_triplet(shortlist,meter,segments) or (None,None,'ambiguous_'+ambiguous)
        points = [np.asarray(p,dtype=float) for p in points]
    result = triangulate(points,meter,2.5)
    if result is None:
        return None,None,'stereo'
    if min(result['mm'])<7 or max(result['mm'])>135:
        return None,None,'geometry'
    return points,result,'ok'

def rescue(pixels, meter, tracker, now, local=False):
    # Re-detect on this exact frame. Never substitute coordinates from prior frames.
    if local:
        views = []
        for side in range(2):
            prev = tracker.last[side]
            groups = candidates(regions_near(pixels,side,prev),prev)
            for i,g in enumerate(groups):
                if not g:
                    return None,None,'missing_{}_{}'.format(side,COLORS[i])
            views.append(groups)
        points,result,reason = associate(views,meter,tracker.segments)
        if result is not None:
            tracker.last,tracker.time = points,now
            tracker.segments = result['mm'][::2]
        return points,result,reason
    small = cv2.resize(pixels,(640,360),interpolation=cv2.INTER_NEAREST)
    rgb = cv2.cvtColor(small.view(np.uint8).reshape(360,640,2),cv2.COLOR_BGR5652RGB)
    hsv = cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
    views = []
    for side in range(2):
        eye = hsv[:,side*320:side*320+320]
        regions = []
        for color,lo,hi,s in [('red',0,11,116),('green',32,85,66),('blue',96,135,85)]:
            ox = oy = 0
            crop = eye
            if local:
                x0,y0 = tracker.last[side][COLORS.index(color)]/2
                ox,oy = max(0,int(x0)-32),max(0,int(y0)-32)
                crop = eye[oy:int(y0)+33,ox:int(x0)+33]
            mask = cv2.inRange(crop,(lo,s,28),(hi,255,255))
            if color=='red':
                mask |= cv2.inRange(crop,(165,s,28),(179,255,255))
            mask = cv2.medianBlur(mask,3)
            for cnt in cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[-2]:
                area = cv2.contourArea(cnt)
                if not 8<=area<=500:
                    continue
                x,y,w,h = cv2.boundingRect(cnt)
                if local and (min(x,y)==0 or x+w>=crop.shape[1] or y+h>=crop.shape[0]):
                    continue
                x,y = x+ox,y+oy
                m = cv2.moments(cnt)
                regions.append(dict(color=color,bbox=(2*x,2*y,2*w,2*h),
                                    u=2*(ox+m['m10']/area),v=2*(oy+m['m01']/area),area_px=4*area))
        previous = tracker.last[side] if tracker.last is not None and now-tracker.time<.22 else None
        groups = candidates(regions,previous)
        for i,g in enumerate(groups):
            if not g:
                return None,None,'missing_{}_{}'.format(side,COLORS[i])
        views.append(groups)
    points,result,reason = associate(views,meter)
    if result is not None:
        tracker.last,tracker.time = points,now
    return points,result,reason



