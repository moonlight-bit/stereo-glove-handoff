import sys; sys.path.insert(0,'../modules/vision/vivado/optimized_xyz/software/marker_ingress_v2')
from pathlib import Path
import cv2,numpy as np,json,collections
files=sorted(Path('.').glob('glove_*/pair*.json'))
records=[json.loads(p.read_text()) for p in files]
def rgb(i):
 p=files[i]
 return cv2.cvtColor(np.fromfile(p.with_suffix('.raw'),np.uint8).reshape(720,1280,2),cv2.COLOR_BGR5652RGB)
print(len(records),collections.Counter(r[1] for r in records))
if records:
 indices=np.linspace(0,len(records)-1,8).astype(int)
 sheet=np.vstack([cv2.resize(rgb(i),(480,270)) for i in indices])
 cv2.imwrite('sheet.jpg',sheet[:,:,::-1])
 for i in indices:
  t,reason,result,raw=records[i];print(i,reason,result and result['mm'],[collections.Counter(r['color'] for r in view[0]) for view in raw])
