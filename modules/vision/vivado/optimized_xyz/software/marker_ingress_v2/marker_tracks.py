"""Offline association after rectification. Track IDs are not anatomical labels."""
import math


def distance(a, b):
    return math.sqrt(sum((x-y)**2 for x,y in zip(a,b)))


def best(options, margin):
    options.sort()
    if not options or (len(options)>1 and options[1][0]-options[0][0]<margin):
        return None
    return options[0][1]


class MarkerTracks:
    """Constant velocity in rectified (u,v,disparity), using monotonic seconds."""

    def __init__(self, ttl=.28, speed=320., margin=4.):
        self.ttl, self.speed, self.margin = ttl, speed, margin
        self.tracks = {}
        self.next_id = 1
        self.previous = None

    def update(self, pairs, time_s):
        if not math.isfinite(time_s) or (self.previous is not None and time_s<=self.previous):
            raise ValueError('Expected strictly increasing monotonic time')
        self.previous = time_s
        self.tracks = {k:v for k,v in self.tracks.items() if time_s-v[1]<=self.ttl}
        positions = [tuple(p['left_uv'])+(p['disparity_px'],) for p in pairs]
        rows = [[] for p in pairs]
        cols = {k:[] for k in self.tracks}
        for k,(color,then,pos,vel) in self.tracks.items():
            dt = time_s-then
            prediction = [x+dt*v for x,v in zip(pos,vel)]
            for i,p in enumerate(pairs):
                if p['color'] != color:
                    continue
                error = distance(prediction,positions[i])
                if error<=4+self.speed*dt:
                    rows[i].append((error,k))
                    cols[k].append((error,i))
        assigned = []
        for i,p in enumerate(pairs):
            key = best(rows[i],self.margin)
            if key is not None and best(cols[key],self.margin)==i:
                _,then,old,vel = self.tracks[key]
                vel = tuple(.4*v+.6*(x-y)/(time_s-then)
                            for x,y,v in zip(positions[i],old,vel))
            elif rows[i]:
                assigned.append(dict(p,track_id=None))
                continue
            else:
                key,self.next_id = self.next_id,self.next_id+1
                vel = (0.,0.,0.)
            self.tracks[key] = (p['color'],time_s,positions[i],vel)
            assigned.append(dict(p,track_id=key))
        return assigned
