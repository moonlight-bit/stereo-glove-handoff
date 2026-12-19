import sys; sys.path.insert(0,'../modules/vision/vivado/optimized_xyz/software/marker_ingress_v2')
from pathlib import Path
import cv2,numpy as np,json,collections,time
from board_meter import BoardMeter
from sticker_track import Tracker,rescue
meter=BoardMeter('stereo_38pairs_25mm.npz')
files=sorted(Path('.').glob('glove_*/pair*.json'))
records=[json.loads(p.read_text()) for p in files]
class Fake:
 def __init__(self,raw):self.raw=raw
 def eye(self,token,eye):
  i='RL'.index(eye)
  if i>=len(self.raw):return [],dict(errors=0)
  return self.raw[i][0],dict(errors=self.raw[i][1])
def score(data):
 print(collections.Counter(x[0] for x in data))
 mm=np.array([x[1]['mm'] for x in data if x[1]])
 if len(mm):
  print(len(mm),np.round(np.percentile(mm,[5,50,95],axis=0),1))
  print('plausible',sum(abs(a-20.3)<4.7 and abs(b-16.8)<4 and c<39.6 for a,c,b in mm))
def replay():
 tr=Tracker();out=[]
 for i,(t,reason,old,raw) in enumerate(records):
  points,res,why=tr.read(Fake(raw),None,meter,t)
  if res is None and not why.startswith('hardware_2'):
   pixels=np.fromfile(files[i].with_suffix('.raw'),'<u2').reshape(720,1280)
   local=tr.last is not None and t-tr.time<.3
   points,res,why=rescue(pixels,meter,tr,t,local)
   if res:why='rescue'
  out.append((why,res,points))
 return out
score([(r[1],r[2]) for r in records])
out=replay(); score(out)
