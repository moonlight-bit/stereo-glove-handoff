"""Render image and annotations together, then park continuous HDMI on that frame.

Only the back buffer is writable. Frame-store acknowledgement and two subsequent
scanout frame interrupts retire the previous front before it can be reused.
"""
import time
from collections import deque
from display_lite.display_control import encode_result
DISPLAY_BUFFERS=(0x1e800000,0x1ea00000,0x1ec00000,0x1ee00000,0x1e400000)
FRAME_BYTES=1280*720*2

class CoherentDisplay:
 def __init__(self,hardware):
  from pynq import MMIO
  self.hardware=hardware
  self.vdma=MMIO(0x43010000,4096);self.reader=MMIO(0x43020000,4096)
  self.overlay=MMIO(0x43c30000,0x10000);self.diagnostics=MMIO(0x41210000,4096)
  self.sequence=0;self.front=None;self.pending=None;self.retiring={};self.rendering=None
  self.held_sources=set();self.frame_sources={};self.presented_count=0;self.first_presented=None;self.last_presented=None;self.presentation_events=deque(maxlen=600)
  if not self.overlay.read(0)&4:raise RuntimeError('Another renderer may own annotation')
  self.reset(self.vdma,0);self.reset(self.vdma,0x30);self.reset(self.reader,0)
 def reset(self,ip,offset):
  ip.write(offset,4)
  self.hardware.wait(lambda:not ip.read(offset)&4,'display DMA reset')
 def check(self,ip,offset,name):
  status=ip.read(offset)
  if status&0x8ff0:raise RuntimeError('%s error %08x'%(name,status))
  return status
 def statistics(self):
  status=self.diagnostics.read(8)
  return dict(underflows=self.diagnostics.read(0),format_errors=status&0x7fffffff,locked=bool(status>>31))
 @property
 def held_source_bases(self):return set(self.held_sources)
 def poll_scanout(self):
  if self.front is None and self.pending is None:return
  current=(self.vdma.read(0x28)>>16)&31
  if self.check(self.vdma,4,'HDMI scanout')&0x1000:
   self.vdma.write(4,0x1000)
   for bank in list(self.retiring):
    self.retiring[bank]+=1
    if self.retiring[bank]>=2:del self.retiring[bank]
  if self.pending is not None and current==self.pending:
   old=self.front;self.front=self.pending;self.pending=None
   now=time.monotonic();self.presented_count+=1;self.last_presented=now
   if self.first_presented is None:self.first_presented=now
   self.presentation_events.append(dict(monotonic=now,source_frame_id=self.frame_sources[current],bank=current))
   if old is not None:self.retiring[old]=0
 def poll_render(self):
  state=self.rendering
  if state is None:return True
  if time.monotonic()-state['started']>3:raise RuntimeError('asynchronous renderer timed out')
  if not state['input_drained']:
   if self.check(self.reader,4,'render reader')&0x1001!=0x1001:return False
   state['input_drained']=True;self.held_sources.remove(state['source_base'])
  self.check(self.vdma,0x34,'render writer')
  if not self.overlay.read(0)&4:return False
  if not state['stopping']:
   self.vdma.write(0x30,self.vdma.read(0x30)&~1);state['stopping']=True
  if not self.check(self.vdma,0x34,'render writer')&1:return False
  if self.overlay.read(0x18)!=state['commit']:raise RuntimeError('Annotation commit mismatch')
  self.poll_scanout()
  if self.pending is not None:return False
  back=state['back'];self.frame_sources[back]=state['source_frame_id']
  if self.front is None:
   self.vdma.write(4,0x7770)
   for index,address in enumerate(DISPLAY_BUFFERS):self.vdma.write(0x5c+4*index,address)
   self.vdma.write(0x28,back);self.vdma.write(0x58,2560);self.vdma.write(0x54,2560)
   self.vdma.write(0,0x10001);self.vdma.write(0x50,720)
  else:self.vdma.write(0x28,back)
  self.pending=back;self.rendering=None;self.poll_scanout();return True
 def update(self,token,result):
  if token is None or token!=self.hardware.token:raise RuntimeError('Rendering requires active capture lease')
  boxes,text=encode_result(result)
  if not self.poll_render():return dict(skipped=True,reason='render_tail_pending')
  self.poll_scanout()
  free=[i for i in range(len(DISPLAY_BUFFERS)) if i!=self.front and i!=self.pending and i not in self.retiring]
  if not free:return dict(skipped=True,reason='all_buffers_owned')
  started=time.monotonic();back=free[0]
  if self.front is not None:assert ((self.vdma.read(0x28)>>16)&31) in (self.front,self.pending),'Scanout front not acknowledged'
  assert DISPLAY_BUFFERS[back]!=token['base']
  self.reset(self.reader,0);self.reset(self.vdma,0x30)
  if self.front is not None:
   assert self.vdma.read(0)&1 and self.vdma.read(0x28)&31==(self.pending if self.pending is not None else self.front),'Scanout ownership changed during render setup'
  bank=(self.sequence+1)&1
  self.overlay.array[0x400//4+bank*128:0x400//4+(bank+1)*128]=boxes
  self.overlay.array[0x1000//4+bank*320:0x1000//4+(bank+1)*320]=text
  self.sequence+=1;commit=(self.sequence<<2)|2|bank
  self.overlay.write(0x10,commit)
  self.vdma.write(0x34,0x7770)
  for i in range(len(DISPLAY_BUFFERS)):self.vdma.write(0xac+4*i,DISPLAY_BUFFERS[back])
  self.vdma.write(0xa8,2560);self.vdma.write(0xa4,2560)
  self.vdma.write(0x30,0x10011);self.vdma.write(0xa0,720)
  self.overlay.write(0,1)
  self.reader.write(4,0x7770);self.reader.write(0x5c,token['base'])
  self.reader.write(0x58,2560);self.reader.write(0x54,2560)
  self.reader.write(0,0x10011);self.reader.write(0x50,480)
  self.held_sources.add(token['base'])
  self.rendering=dict(started=started,back=back,commit=commit,stopping=False,
   input_drained=False,source_base=token['base'],source_frame_id=token['frame_id'])
  self.poll_render()
  return dict(source_frame_id=token['frame_id'],commit=commit,buffer=DISPLAY_BUFFERS[back],bank=back,
   source_retired=token['base'] not in self.held_sources,render_pending=self.rendering is not None,
   update_ms=(time.monotonic()-started)*1000,diagnostics=self.statistics(),coherent=True)
