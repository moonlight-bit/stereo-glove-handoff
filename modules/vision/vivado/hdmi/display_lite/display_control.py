"""Button-free publisher for the existing selected/matches point-table schema.
This writes drawing commands only; the caller still owns the image frame buffer.
"""
import math,time
import numpy as np
RGB=dict(red=0xf800,yellow=0xffe0,green=0x07e0,blue=0x001f)
def encode_result(result):
    selected=result['selected'];matches=result.get('matches',[])
    ids={eye:{} for eye in ('L','R')}
    for pair in matches:
        for eye,key in [('L','left'),('R','right')]:
            index=pair[key]
            if not isinstance(index,int) or not 0<=index<len(selected[eye]):raise ValueError('invalid match index')
            if not isinstance(pair['id'],int) or not 1<=pair['id']<=255:raise ValueError('invalid pair ID')
            ids[eye][index]=pair['id']
    boxes=np.zeros(128,dtype='<u4');index=0
    for eye in ('R','L'):
        offset=640 if eye=='L' else 0
        for i,point in enumerate(selected[eye][:16]):
            x,y,w,h=point['bbox'];u,v=point['u'],point['v']
            if any(not isinstance(n,int) for n in (x,y,w,h)) or not (0<=x<640 and 0<=y<480 and 1<=w<=128 and h>=1 and x+w<=640 and y+h<=480):raise ValueError('display bbox outside 640x480 / width limit 128')
            if not all(math.isfinite(n) for n in (u,v)) or not (0<=u<640 and 0<=v<480):raise ValueError('display center outside image')
            cx=min(639,round(u))+offset;cy=min(479,round(v))
            if point['color'] not in RGB:raise ValueError('unknown marker color')
            boxes[index*4:index*4+4]=[x+offset|(y<<16),x+offset+w-1|((y+h-1)<<16),cx|(cy<<16),0x80000000|(ids[eye].get(i,0)<<16)|RGB[point['color']]]
            index+=1
    calibrated=result.get('metric_coordinates_available',False)
    rows=['FRAME %d  CAP %.1f HZ  DET %.1f HZ  %s'%(result['snapshot_sequence'],result.get('capture_fps',0),result.get('recognition_fps',0),'XYZ EXPERIMENTAL MM' if calibrated else 'XYZ UNCALIBRATED'),
          'PAIRS %d  CANDIDATES L=%d R=%d  IDS ARE FRAME LOCAL'%(len(matches),len(selected['L']),len(selected['R']))]
    if result.get('frame_errors',0):rows[1]='FRAME ERROR %d  CAPACITY OVERFLOW - XYZ DISCARDED'%result['frame_errors']
    entries=[]
    for pair in matches:
        if calibrated and pair.get('xyz_valid'):
            xyz=pair['xyz_mm']
            if len(xyz)!=3 or not all(math.isfinite(n) for n in xyz):raise ValueError('invalid XYZ')
            entries.append('P%02d X %+.1f Y %+.1f Z %.1f MM'%(pair['id'],*xyz))
        else:entries.append('P%02d XYZ UNCALIBRATED'%pair['id'])
    for i in range(6):rows.append((entries[i] if i<len(entries) else '')[:80].ljust(80)+(entries[i+6] if i+6<len(entries) else '')[:80].ljust(80))
    text=''.join(row[:160].ljust(160) for row in rows).encode('ascii','replace')
    return boxes,np.frombuffer(text,dtype='<u4')
class DisplayPublisher:
    def __init__(self,mmio=None):
        if mmio is None:
            from pynq import MMIO
            mmio=MMIO(0x43c30000,0x10000)
        self.mmio=mmio;self.commit=self.mmio.read(0x10);self.sequence=self.commit>>2
        self.mmio.write(0,0x81)
    def try_publish(self,result,page=True):
        if self.mmio.read(0x18)!=self.commit:return False
        boxes,text=encode_result(result);bank=1-(self.commit&1)
        self.mmio.array[0x400//4+bank*128:0x400//4+(bank+1)*128]=boxes
        self.mmio.array[0x1000//4+bank*320:0x1000//4+(bank+1)*320]=text
        self.sequence+=1;self.commit=(self.sequence<<2)|(int(page)<<1)|bank
        self.mmio.write(0x10,self.commit)
        return True
