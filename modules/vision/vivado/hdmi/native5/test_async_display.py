import sys,time,unittest,ast
from pathlib import Path
from collections import deque
import numpy as np
BOARD=Path(__file__).resolve().parents[2]/'vga60/board'
from doublebuffer_display import CoherentDisplay

class IP:
 def __init__(self,values=None):self.values=values or {};self.array=np.zeros(16384,dtype='<u4')
 def read(self,offset):return self.values.get(offset,0)
 def write(self,offset,value):
  if offset in (4,0x34):self.values[offset]=self.values.get(offset,0)&~value
  elif value==4 and offset in (0,0x30):self.values[offset]=0
  else:self.values[offset]=value

def display():
 d=CoherentDisplay.__new__(CoherentDisplay)
 class Hardware:
  token=dict(base=0x1e000000,frame_id=5)
  def wait(self,condition,name):assert condition(),name
 d.hardware=Hardware();d.vdma=IP({0:1,4:0,0x28:0,0x30:0});d.reader=IP({4:1})
 d.overlay=IP({0:4});d.diagnostics=IP({8:0x80000000})
 d.sequence=0;d.front=None;d.pending=None;d.retiring={};d.rendering=None;d.held_sources=set()
 d.frame_sources={};d.presented_count=0;d.first_presented=None;d.last_presented=None;d.presentation_events=deque()
 return d

class AsyncDisplayTests(unittest.TestCase):
 def test_source_stays_owned_until_reader_retires(self):
  d=display();token=d.hardware.token
  result=d.update(token,dict(selected={'L':[],'R':[]},snapshot_sequence=1))
  self.assertFalse(result['source_retired']);self.assertEqual(d.held_source_bases,{token['base']})
  d.reader.values[4]=0x1001
  self.assertFalse(d.poll_render())
  self.assertEqual(d.held_source_bases,set())
  self.assertIsNotNone(d.rendering) # Padding/writer may still be active.
 def test_pending_scanout_bank_is_not_rendered_into(self):
  d=display();d.front=0;d.pending=1;d.retiring={2:0};d.frame_sources[1]=4
  d.vdma.values[0x28]=1 # Requested bank 1, current scanout still bank 0.
  result=d.update(d.hardware.token,dict(selected={'L':[],'R':[]},snapshot_sequence=1))
  self.assertEqual(result['bank'],3)
 def test_fifth_buffer_preserves_two_retired_banks(self):
  d=display();d.front=0;d.pending=1;d.retiring={2:0,3:1};d.frame_sources[1]=4
  d.vdma.values[0x28]=1
  result=d.update(d.hardware.token,dict(selected={'L':[],'R':[]},snapshot_sequence=1))
  self.assertEqual(result['bank'],4);self.assertEqual(result['buffer'],0x1e400000)
 def test_ack_event_retires_older_bank_but_not_newly_retired_bank(self):
  d=display();d.front=1;d.pending=2;d.retiring={0:1};d.frame_sources[2]=10
  d.vdma.values.update({4:0x1000,0x28:2<<16|2})
  d.poll_scanout()
  self.assertNotIn(0,d.retiring);self.assertEqual(d.retiring[1],0)
  self.assertEqual(d.front,2);self.assertIsNone(d.pending)

class NativeMemoryTests(unittest.TestCase):
 def test_active_memory_regions_do_not_overlap(self):
  from doublebuffer_display import DISPLAY_BUFFERS
  base=BOARD
  def constant(path,name):
   for node in ast.parse(path.read_text()).body:
    if isinstance(node,ast.Assign) and any(isinstance(x,ast.Name) and x.id==name for x in node.targets):return ast.literal_eval(node.value)
   raise AssertionError(name)
  slots=constant(base/'run_direct_board.py','SLOTS')
  output=constant(base/'run_markers_board.py','OUTPUT')+0x1e000000
  regions=[(x,x+1280*480*2,'capture') for x in slots]
  regions += [(x,x+1280*720*2,'display') for x in DISPLAY_BUFFERS]
  regions.append((output,output+2048*40,'result'))
  for a in regions:
   self.assertTrue(0x1e000000<=a[0]<a[1]<=0x1f000000)
   for b in regions:
    if a is not b:self.assertTrue(a[1]<=b[0] or b[1]<=a[0],(a,b))
 def test_frame_counter_ignores_debug_bits_and_extends_wrap(self):
  path=BOARD/'run_direct_board.py'
  node=next(x for x in ast.parse(path.read_text()).body if isinstance(x,ast.ClassDef) and x.name=='NativeCamera')
  namespace={};exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),namespace)
  class Raw:
   value=0xaafffffe
   def read(self,offset):return 0xc0000000 if offset==0 else self.value
  raw=Raw();camera=namespace['NativeCamera'](raw)
  self.assertEqual(camera.read(8),65534);raw.value=0x55000002
  self.assertEqual(camera.read(8),65538)

if __name__=='__main__':unittest.main()
