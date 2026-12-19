"""RGB (index or single finger), BRG (middle in dual mode)."""
import json
import math
import time


def degrees(result):
    if not result:
        return None
    a,b,c = result['cm']
    if not all(len(p)==3 and p[2]>0 and all(map(math.isfinite,p)) for p in (a,b,c)):
        return None
    u = [y-x for x,y in zip(a,b)]
    v = [y-x for x,y in zip(b,c)]
    lengths = [math.sqrt(sum(x*x for x in side)) for side in (u,v)]
    if min(lengths)<0.8:
        return None
    cosine = sum(x*y for x,y in zip(u,v))/(lengths[0]*lengths[1])
    return math.degrees(math.acos(max(-1,min(1,cosine))))


class JointDetector:
    def __init__(self, mode, retry=False):
        self.retry = retry
        from sticker_track import Tracker
        from dual_track import DualTracker
        self.mode = mode
        self.tracker = DualTracker() if mode=='dual' else Tracker()

    def __call__(self, hw, token, meter):
        now = time.monotonic()
        if self.mode=='dual':
            raw = []
            for eye in 'RL':
                rows,info = hw.eye(token,eye)
                raw.append((rows,info['errors']))
            results,status = self.tracker.read(raw,meter,now)
            pairs = zip(('index','middle'),results)
        else:
            _,result,status = self.tracker.read(hw,token,meter,now)
            if self.retry and result is None and not status.startswith('hardware_2'):
                from sticker_track import rescue
                local = self.tracker.last is not None and now-self.tracker.time < .3
                _,result,status = rescue(hw.snapshot(token),meter,self.tracker,now,local)
                if result:
                    status = 'rescue'
            pairs = [(self.mode,result)]
        angles = {name:degrees(row) for name,row in pairs}
        return dict(source_frame_id=token['frame_id'], capture_boundary_timestamp_us=token['timestamp_us'],
                    monotonic=now, status=status,
                    degrees={k:v for k,v in angles.items() if v is not None})


def blend_angles(strain, angles):
    """HAND v2 preview scale. The IMU and unobserved fingers stay independent."""
    values = list(strain)
    for i,name in enumerate(('index','middle'),1):
        angle = angles.get(name)
        if type(angle) in (int,float) and 0 <= angle <= 180:
            values[i] = round(4095*min(1,angle/110.0))
    return tuple(values)


def merge_angles(strain, path, now):
    try:
        doc = json.loads(path.read_text())
        if not 0 <= now-doc['monotonic'] <= .05:
            return strain
        return blend_angles(strain, doc['degrees'])
    except (OSError,KeyError,ValueError,TypeError,AttributeError):
        return strain
