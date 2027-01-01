import numpy as np
from doublebuffer_display import DISPLAY_BUFFERS

class Model:
 def __init__(self):
  self.devices={};self.events=[];self.time=0;self.target=0;self.current=0
  self.running=False;self.render_ticks=0;self.images={};self.output=[];self.fail_write=False
 def mmio(self,base,size):
  ip=Registers(self,base,size);self.devices[base]=ip;return ip
 def tick(self):
  self.time+=1
  if self.render_ticks:
   self.render_ticks-=1
   if not self.render_ticks:
    v=self.devices[0x43010000];r=self.devices[0x43020000];o=self.devices[0x43c30000]
    destination=int(v.array[0xac//4]);source=int(r.array[0x5c//4]);commit=int(o.array[0x10//4])
    if self.running:assert destination!=DISPLAY_BUFFERS[self.current],'Writing visible buffer'
    self.images[destination]=(source,commit)
    v.array[0x34//4]=0x1010 if self.fail_write else 0x1001
    r.array[4//4]=0x1001;o.array[0]=4
  if self.running and self.time%5==0:
   self.current=self.target
   assert DISPLAY_BUFFERS[self.current] in self.images,'Switched before render completion'
   self.output.append(self.images[DISPLAY_BUFFERS[self.current]])
   self.devices[0x43010000].array[1]|=0x1000
 def wait(self,check,name):
  for _ in range(100):
   if check():return
   self.tick()
  raise RuntimeError(name+' timeout')

class Registers:
 def __init__(self,model,base,size):
  self.model=model;self.base=base;self.array=np.zeros(size//4,dtype='<u4')
  if base==0x43c30000:self.array[0]=4
  if base in (0x43010000,0x43020000):self.array[1]=1;self.array[0x34//4]=1
 def read(self,offset):
  if self.base==0x43010000 and offset==0x28:return self.model.current<<16|self.model.target
  if self.base==0x43c30000 and offset==0x18:return int(self.array[0x10//4])
  return int(self.array[offset//4])
 def write(self,offset,value):
  m=self.model;m.events.append((self.base,offset,value))
  if self.base in (0x43010000,0x43020000) and offset in (4,0x34):
   self.array[offset//4]&=~np.uint32(value);return
  if self.base in (0x43010000,0x43020000) and offset in (0,0x30) and value==4:
   if self.base==0x43010000 and offset==0 and m.running:raise AssertionError('Reset active scanout')
   self.array[offset//4]=0;self.array[(offset+4)//4]=1;return
  self.array[offset//4]=value
  if self.base==0x43010000 and offset==0x30 and not value&1:self.array[0x34//4]|=1
  if self.base==0x43010000 and offset==0x28:m.target=value&31
  if self.base==0x43010000 and offset==0x50:m.running=True
  if self.base==0x43010000 and offset==0xa0:self.array[0x34//4]=0
  if self.base==0x43020000 and offset==0x50:
   self.array[1]=0;m.render_ticks=3
