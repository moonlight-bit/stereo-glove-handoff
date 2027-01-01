import sys,types,unittest
from unittest.mock import patch
from display_model import Model
from doublebuffer_display import CoherentDisplay,DISPLAY_BUFFERS
from display_control import encode_result

class Candidate(unittest.TestCase):
 def setUp(self):
  self.model=Model()
  self.hw=types.SimpleNamespace(token=dict(base=0x1e000000,frame_id=1),wait=self.model.wait)
  self.patch=patch.dict(sys.modules,{'pynq':types.SimpleNamespace(MMIO=self.model.mmio)})
  self.patch.start();self.display=CoherentDisplay(self.hw)
  self.result=dict(snapshot_sequence=0,selected={'L':[],'R':[]},matches=[])
 def tearDown(self):self.patch.stop()
 def advance(self,n=20):
  for _ in range(n):self.model.tick();self.display.poll_scanout()
 def test_repeated_frames_retirement_and_no_scanout_reset(self):
  for i in range(12):
   r=self.display.update(self.hw.token,self.result)
   self.assertFalse(r.get('skipped'));self.advance()
  self.assertEqual(len(DISPLAY_BUFFERS),4)
  resets=[e for e in self.model.events if e==(0x43010000,0,4)]
  self.assertEqual(len(resets),1)
  self.assertTrue(self.model.output)
  self.assertEqual(self.display.presented_count,12)
  self.display.poll_scanout();self.assertEqual(self.display.presented_count,12)
 def test_pending_switch_skips_without_reading_source(self):
  self.display.update(self.hw.token,self.result)
  self.advance()
  self.display.update(self.hw.token,self.result)
  # No frame tick yet, so pending front cannot be overwritten.
  before=len(self.model.events)
  r=self.display.update(self.hw.token,self.result)
  self.assertTrue(r['skipped'])
  self.assertFalse(any(b==0x43020000 for b,o,v in self.model.events[before:]))
 def test_writer_error_does_not_publish(self):
  self.display.update(self.hw.token,self.result);self.advance()
  target=self.model.target;self.model.fail_write=True
  with self.assertRaises(RuntimeError):self.display.update(self.hw.token,self.result)
  self.assertEqual(self.model.target,target)
 def test_unretired_front_excluded(self):
  self.display.update(self.hw.token,self.result);self.advance()
  old=self.display.front
  self.display.update(self.hw.token,self.result)
  while self.display.pending is not None:self.model.tick();self.display.poll_scanout()
  self.assertIn(old,self.display.retiring)
  r=self.display.update(self.hw.token,self.result)
  self.assertNotEqual(r.get('bank'),old)
 def test_vga_box_bounds(self):
  p=dict(bbox=[630,470,10,10],u=639,v=479,color='red')
  self.result['selected']['L']=[p];encode_result(self.result)
  p['bbox']=[630,471,10,10]
  with self.assertRaises(ValueError):encode_result(self.result)
 def test_no_lease(self):
  with self.assertRaises(RuntimeError):self.display.update({},self.result)
  self.hw.token=None
  with self.assertRaises(RuntimeError):self.display.update(None,self.result)
 def test_tail_runs_after_source_retirement_without_early_publication(self):
  original_read=self.display.overlay.read
  with patch.object(self.display.overlay,'read',side_effect=lambda offset:0 if offset==0 else original_read(offset)):
   result=self.display.update(self.hw.token,self.result)
   self.assertTrue(result['source_retired'])
   self.assertFalse(self.model.running)
   self.assertIsNotNone(self.display.rendering)
   self.hw.token=None
   self.assertFalse(self.display.poll_render())
   self.hw.token=dict(base=0x1e200000,frame_id=2)
   self.assertEqual(self.display.update(self.hw.token,self.result)['reason'],'render_tail_pending')
  self.assertTrue(self.display.poll_render())
  self.assertTrue(self.model.running)
if __name__=='__main__':unittest.main()
