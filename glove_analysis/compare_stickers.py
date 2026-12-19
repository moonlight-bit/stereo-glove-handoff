from replay import *
from sticker_meter import configure_stickers
cv2.setNumThreads(1)
def lut(settings):
 x=np.arange(65536,dtype=np.int32)
 r,g,b=x//2048*8,(x>>5&63)*4,(x&31)*8
 v=np.maximum.reduce([r,g,b]);d=v-np.minimum.reduce([r,g,b])
 h=np.where(v==r,30*(g-b),np.where(v==g,30*(b-r)+60*d,30*(r-g)+120*d))
 h=((h+d//2)//np.maximum(d,1))%180
 s=(255*d+v//2)//np.maximum(v,1)
 table=np.zeros(65536,np.uint8)
 for i,(lo,hi,sm,vm) in enumerate(settings):
  a,b=h>=lo,h<=hi
  table[(a&b if lo<=hi else a|b)&(s>=sm)&(v>=vm)]=i+1
 return table
def detect(pix,table):
 img=table[pix]; regions=[]
 for i,color in enumerate(['red','green','blue']):
  n,_,stats,centers=cv2.connectedComponentsWithStats((img==i+1).astype('uint8'),connectivity=8)
  for j in np.where((stats[:,4]>=28)&(stats[:,4]<=2000))[0]:
   if not j:continue
   regions.append(dict(color=color,bbox=stats[j,:4].tolist(),u=float(centers[j,0]),v=float(centers[j,1]),area_px=int(stats[j,4])))
 return (regions,0)
def run(settings):
 tables=list(map(lut,settings));tr=Tracker();rows=[];counts=[]
 for i,p in enumerate(files):
  pix=np.fromfile(p.with_suffix('.raw'),'<u2').reshape(720,1280)
  raw=[detect(eye,L) for eye,L in zip(np.hsplit(pix,2),tables)]
  counts.append([len(a[0]) for a in raw])
  t=records[i][0]
  pts,result,why=tr.read(Fake(raw),None,meter,t)
  if result is None and tr.last is not None and t-tr.time<.24:
   pts,result,why=rescue(pix,meter,tr,t,True)
   if result:why='retry_ok'
  rows.append((why,result,pts))
 print('mean candidates',np.mean(counts,axis=0));score(rows)
 print('failures',[i for i,x in enumerate(rows) if not x[1]])
 return rows
old=[[(168,12,126,42),(31,79,s,42),(98,134,s,33)] for s in [96,110]]
cfg=configure_stickers({'R':{},'L':{}})
new=[[tuple(cfg[e][c][k] for k in ('h_min','h_max','s_min','v_min')) for c in ['red','green','blue']] for e in ['R','L']]
a=run(old);b=run(new)
hsv=[];history=[]
for i,(_,res,pts) in enumerate(b):
 if res is None:continue
 pix=np.fromfile(files[i].with_suffix('.raw'),'<u2').reshape(720,1280)
 samples=[]
 for side,eye in enumerate(np.hsplit(pix,2)):
  for x,y in pts[side]:
   u,v=round(x),round(y)
   patch=np.ascontiguousarray(eye[v-5:v+6,u-5:u+6])
   rgb=cv2.cvtColor(patch.view(np.uint8).reshape(*patch.shape,2),cv2.COLOR_BGR5652RGB)
   samples.append(np.median(cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV),axis=(0,1)))
 hsv.append(samples);history.append(res['mm'])
print('HSV median',np.median(hsv,axis=0))
print('min/max lengths',np.min(history,axis=0),np.max(history,axis=0))
print('segment gate',sum(abs(x-20.3)<=20.3*.23 and abs(y-16.8)<=4 and z<=39.6 for x,z,y in history))
print('time span',records[-1][0]-records[0][0])
Path('replayed.json').write_text(json.dumps([[records[i][0],res] for i,(_,res,pts) in enumerate(b)]))
