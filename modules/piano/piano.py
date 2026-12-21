"""Python 3.6+ host for the ARM C++ PianoMotion core. No PYNQ or MMIO imports."""
import argparse
import ctypes as ct
import json
import math
import os
from pathlib import Path
import sys
import time
from observe import SOURCE, fresh, later
from key_layout import NOTES, WHITE as KEYS, black_geometry
from repertoire import steps,keys,read_score

BASE = Path(__file__).resolve().parent
NAMES = ('index', 'middle')
IDENTITY = ((1,0,0),(0,1,0),(0,0,1))
D, I = ct.c_double, ct.c_int
P = ct.POINTER(D)
lib = ct.CDLL(str(BASE/'build'/('piano.dll' if os.name=='nt' else 'libpiano.so')))
lib.hand_fk.argtypes = [P]*6
lib.hand_fk.restype = None
lib.pad_point.argtypes = [P,P,P,D,D,P]
lib.init_contact.argtypes = [ct.c_void_p]
lib.init_contact.restype = None
lib.contact_sample12.argtypes = [ct.c_void_p,D,P,P,ct.POINTER(I),I]
lib.contact_orange12.argtypes = lib.contact_sample12.argtypes


def load(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def array(vals,n):
    if len(vals)!=n or not all(map(finite,vals)):
        raise ValueError('Expected %s finite values'%n)
    return (D*n)(*vals)


def flat(points):
    if len(points)!=3 or any(len(v)!=3 for v in points):
        raise ValueError('Expected 3 x 3')
    return array([x for v in points for x in v],9)


def fk(bend, angle=(None,None), rot=IDENTITY, shift=(0,0,0)):
    if len(angle)!=2 or not all(x is None or finite(x) and 0<=x<=180 for x in angle):
        raise ValueError('Bad angles')
    measured=(D*2)(*(float('nan') if x is None else x for x in angle))
    points,screen=(D*63)(),(D*63)()
    lib.hand_fk(array(bend,5),measured,flat(rot),array(shift,3),points,screen)
    return tuple([v[i:i+3] for i in range(0,63,3)] for v in (points,screen))


class Engine:
    def __init__(self,cal):
        self.rotation=flat(cal['axes'])
        self.orange=cal.get('forward_source')=='orange'
        self.sample_contact=lib.contact_orange12 if self.orange else lib.contact_sample12
        self.origin=array(cal['origin_mm'],3)
        self.geometry=array([cal[k] for k in ('key_mm','depth_mm','margin_mm')],3)
        w,d,m=self.geometry
        black=black_geometry(w,d)
        if not (0<=m<black[1] and d>0):
            raise ValueError('Invalid keyboard dimensions')
        a,b,c=cal['axes']
        if any(abs(sum(x*y for x,y in zip(v,u))-float(i==j))>1e-5
               for i,v in enumerate((a,b,c)) for j,u in enumerate((a,b,c))):
            raise ValueError('Non-orthogonal axes')
        parity=-1 if cal.get('sensor_flip_y') is True else 1
        if parity*sum(c[i]*(a[i-2]*b[i-1]-a[i-1]*b[i-2]) for i in range(3))<.999:
            raise ValueError('Invalid handedness')
        self.cfg={}
        self.offset={}
        for k in NAMES:
            f=cal['fingers'][k]
            self.offset[k]=array([f['forward_mm'],f['pad_mm']],2)
            self.cfg[k]=array([w,d,m,f['down_mm'],f['up_mm'],cal['timeout_ms']*.001]+black,13)
            if f['down_mm']>=f['up_mm'] or not 0<cal['timeout_ms']<=1000:
                raise ValueError('Invalid hysteresis or timeout')
        self.states={k:ct.create_string_buffer(lib.contact_bytes()) for k in NAMES}
        self.last=None
        self.count=0
        self.pressed={}
        self.seen={}
        self.angles={}
        self.last_wall=None
        self.first_us=None
        self.reset(0.)

    def reset(self,stamp):
        out=[dict(kind='lost',note=note,finger=i,t=stamp) for i,note in self.pressed.items()]
        self.pressed.clear()
        self.angles.clear()
        self.seen.clear()
        self.last_wall=None
        for s in self.states.values():
            lib.init_contact(s)
        return out

    def expire(self,wall):
        # The writer can stall with a perfectly valid last file. Never synthesize a new stroke.
        if self.last_wall is not None and wall-self.last_wall>self.cfg['index'][5]:
            return self.reset((self.last[2]-self.first_us)*1e-6+(wall-self.last_wall))
        return []

    def step(self,row,wall=None):
        """One fresh source. Keep scoring time in PL seconds relative to the first packet."""
        if not isinstance(row,dict) or (row.get('kind'),row.get('mode'),row.get('detector'))!=(
                'vga60.joints.v1','dual','pl_rl'):
            return []
        seq,source,us=[row.get(k) for k in ('seq','source_frame_id','capture_boundary_timestamp_us')]
        if not all(type(x)==int and 0<=x<2**bits for x,bits in ((seq,32),(source,32),(us,64))):
            return []
        if self.last is not None and (not later(seq,self.last[0]) or
            not later(source,self.last[1]) or us<=self.last[2]):
            return []
        if self.first_us is None:self.first_us=us
        t=(us-self.first_us)*1e-6
        events=[]
        delta=((source-self.last[1])&0xffffffff) if self.last else 1
        short_gap=(self.orange and delta==2 and 26000<=us-self.last[2]<=36000
                   and len(self.seen)==2 and row.get('status')=='both')
        if delta!=1 and not short_gap:
            # A skipped sample must not manufacture a downward crossing.
            for name in NAMES:
                self._transition(name,t,None,events)
        self.last=(seq,source,us)
        self.last_wall=wall
        self.count+=1
        self.seen.clear()
        self.angles.clear()
        degrees=row.get('degrees')
        status=row.get('status')
        if not isinstance(degrees,dict) or (status,len(degrees)) not in (('both',2),('partial',1)):
            degrees={}
        filtered=row.get('filtered_degrees')
        for name in NAMES:
            pt=None
            a=degrees.get(name)
            if finite(a) and 0<=a<=180:
                try:
                    xyz=flat(row['xyz_mm'][name])
                    dst=(D*3)()
                    if self.orange:
                        spot=array(row['pad_xyz_mm'][name],3)
                        if spot[2]<=0:raise ValueError('Invalid pad depth')
                        for i in range(3):
                            dst[i]=sum(self.rotation[3*i+j]*(spot[j]-self.origin[j]) for j in range(3))
                        dst[2]-=self.offset[name][1]
                    if self.orange or lib.pad_point(xyz,self.rotation,self.origin,*self.offset[name],dst):
                        pt=dst
                        self.seen[name]=list(dst)
                        f=filtered.get(name) if isinstance(filtered,dict) else None
                        self.angles[name]=f if finite(f) and 0<=f<=180 else a
                except (TypeError,KeyError,ValueError,OverflowError):
                    pass
            self._transition(name,t,pt,events,short_gap)
        return events

    def _transition(self,name,t,pt,events,skipped=False):
        idx=I()
        op=self.sample_contact(self.states[name],t,pt,self.cfg[name],ct.byref(idx),skipped)
        if not op:return
        finger=NAMES.index(name)+2
        note=NOTES[idx.value]
        if op==1:self.pressed[finger]=note
        else:self.pressed.pop(finger,None)
        events.append(dict(kind=['','on','off','lost'][op],finger=finger,note=note,t=t))


class Lesson:
    """Self-paced lesson. The chord window is in PL seconds, not display frames."""
    def __init__(self,score):
        self.notes=steps(score,live=True)
        self.pos=0
        self.pending={}
        self.chord_ms=[]

    @property
    def target(self):
        return self.notes[self.pos] if self.pos<len(self.notes) else None

    def judge(self,event):
        if event['kind']!='on':
            self.pending.clear()
            return 'untracked' if event['kind']=='lost' else 'release'
        n=self.target
        if not n:return 'done'
        expected=dict(keys(n))
        error=None
        if event['note'] not in expected:error='wrong_key'
        elif event['finger']!=expected[event['note']]:error='wrong_finger'
        elif len(expected)>1:
            t=event['t']
            if self.pending and not 0<=t-min(self.pending.values())<=.095:
                error='together'
            else:
                self.pending[event['finger']]=t
                if len(self.pending)<len(expected):return 'together'
                self.chord_ms.append(1000*(max(self.pending.values())-min(self.pending.values())))
        self.pending.clear()
        if error:return error
        self.pos+=1
        return 'correct'


def unpack(row):
    return row[1] if isinstance(row,list) and len(row)==2 else row


def main():
    p=argparse.ArgumentParser()
    src=p.add_mutually_exclusive_group(required=True)
    src.add_argument('--replay',type=Path)
    src.add_argument('--live',action='store_true',help='read /dev/shm/joints.json without opening camera')
    p.add_argument('--calibration',type=Path,required=True)
    p.add_argument('--score',type=Path,default=BASE/'exercise.json')
    p.add_argument('--seconds',type=float,default=60.)
    args=p.parse_args()
    cal=load(args.calibration)
    if args.live and cal.get('source')!='measured':
        p.error('Live scoring needs measured keyboard and fingertip calibration')
    eng=Engine(cal)
    lesson=Lesson(read_score(args.score,live=True))
    def emit(events):
        for evt in events:
            print(json.dumps(dict(evt,feedback=lesson.judge(evt),progress=lesson.pos,
                                  next=lesson.target)),flush=True)
    try:
        if args.replay:
            with args.replay.open(encoding='utf8') as f:
                for line in f:
                    emit(eng.step(unpack(json.loads(line))))
        else:
            path=SOURCE
            deadline=time.monotonic()+args.seconds
            while time.monotonic()<deadline:
                try:doc=load(path)
                except (OSError,ValueError):doc=None
                now=time.monotonic()
                emit(eng.expire(now))
                if fresh(doc,now):
                    emit(eng.step(doc,now))
                time.sleep(.002)
    except KeyboardInterrupt:
        pass
    finally:
        t=0 if eng.last is None else (eng.last[2]-eng.first_us)*1e-6
        emit(eng.reset(t))
        print('fresh=%d completed=%d/%d'%(eng.count,lesson.pos,len(lesson.notes)),file=sys.stderr)


if __name__=='__main__':
    main()
