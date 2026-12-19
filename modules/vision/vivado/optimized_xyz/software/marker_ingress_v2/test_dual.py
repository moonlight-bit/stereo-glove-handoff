"""Replay synthetic 3D stickers through real board calibration, plus saved negatives."""
import math,random,sys,json
from pathlib import Path
import numpy as np
import cv2
from board_meter import BoardMeter
from dual_track import DualTracker

name=sys.argv[1]
meter=BoardMeter(name)
data=np.load(name)
rng=random.Random(17)
def generate(t,a,b,hide=(),spacing=24):
    pts=[]
    for i,deg in enumerate((a,b)):
        x,y,z=93+8*math.sin(t),i*spacing-12,350+5*math.cos(t)
        angle=math.radians(deg)
        pts.extend([[x,y,z],[x-21,y,z],[x-21-18*math.cos(angle),y,z+18*math.sin(angle)]])
    pts=np.asarray(pts)
    raw=[]
    for side,(k,d,r,p) in enumerate(meter.views):
        xyz=pts if not side else pts.dot(data['R'].T)+data['T'].reshape(1,3)
        uv=cv2.projectPoints(xyz,np.zeros(3),np.zeros(3),k,d)[0].reshape(-1,2)
        regs=[]
        for j,col in enumerate(['red','green','blue','blue','red','green']):
            if j in hide:continue
            x,y=uv[j]
            regs.append(dict(color=col,u=float(x),v=float(y),area_px=540,bbox=[int(x)-13,int(y)-13,26,26]))
        regs.append(dict(color='green',u=555.,v=25.,area_px=59,bbox=[550,20,10,10]))
        rng.shuffle(regs)
        raw.append((regs,0))
    return raw,pts

tr=DualTracker()
for i in range(120):
    raw,pts=generate(i*.06,50+48*math.sin(i*.1),48+45*math.cos(i*.14))
    pair,status=tr.read(raw,meter,i*.06)
    assert status=='both',(i,status)
    assert np.max(np.abs(np.array([p['cm'] for p in pair]).reshape(6,3)*10-pts))<.5
raw,_=generate(7.2,35,20,hide=[5])
pair,status=tr.read(raw,meter,7.2)
assert status=='partial' and pair[0] and not pair[1],status
assert tr.read(raw,meter,8)[1]=='waiting'
raw,_=generate(8,20,10)
assert tr.read(raw,meter,8.1)[1]=='both'
assert tr.read([([],4)],meter,8.2)[1]=='hardware'
print('120 paired frames, dropout, expiry and reacquisition passed')
for dirname in sys.argv[2:]:
    tr=DualTracker()
    files=sorted(Path(dirname).glob('pair*.json'))
    wrong=0
    for fn in files:
        t,_,_,raw=json.loads(fn.read_text())[:4]
        if tr.read(raw,meter,t)[1]=='both':wrong+=1
    print(dirname,len(files),'single finger samples, false pairs',wrong)
    assert files and not wrong
