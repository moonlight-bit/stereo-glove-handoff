import importlib.util,json,re,unittest
from pathlib import Path
import numpy as np
p=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('display_control',p/'display_control.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def result():
    point=dict(color='red',bbox=[10,20,11,13],u=15.,v=26.)
    return dict(snapshot_sequence=3,selected=dict(L=[dict(point)],R=[dict(point)]),matches=[dict(left=0,right=0,id=12,xyz_valid=True,xyz_mm=[1.,-2.,500.])],metric_coordinates_available=True,capture_fps=30,recognition_fps=20)
class Fake:
    def __init__(self):self.array=np.zeros(16384,dtype=np.uint32);self.reg={16:0,24:0};self.writes=[]
    def read(self,a):return self.reg.get(a,0)
    def write(self,a,v):self.reg[a]=v;self.writes.append((a,v))
class Test(unittest.TestCase):
    def test_existing_schema_and_physical_eye_order(self):
        boxes,text=m.encode_result(result())
        self.assertEqual(len(boxes),128);self.assertEqual(len(text),320)
        self.assertEqual(int(boxes[0]),10|(20<<16));self.assertEqual(int(boxes[4]),650|(20<<16))
        self.assertEqual(int(boxes[3]),0x800cf800);self.assertIn(b'Z 500.0 MM',text.tobytes())
    def test_ack_prevents_mutating_bank_in_use(self):
        mm=Fake();d=m.DisplayPublisher(mm);self.assertTrue(d.try_publish(result()))
        before=mm.array.copy();self.assertFalse(d.try_publish(result()))
        np.testing.assert_array_equal(mm.array,before)
        mm.reg[24]=d.commit;self.assertTrue(d.try_publish(result(),False));self.assertEqual(d.commit&3,0)
    def test_reject_width_outside_hardware_bound(self):
        r=result();r['selected']['L'][0]['bbox'][2]=129
        with self.assertRaises(ValueError):m.encode_result(r)
    def test_reject_invalid_pair_and_nonfinite_xyz(self):
        r=result();r['matches'][0]['left']=4
        with self.assertRaises(ValueError):m.encode_result(r)
        r=result();r['matches'][0]['xyz_mm'][0]=float('nan')
        with self.assertRaises(ValueError):m.encode_result(r)
    def test_font_matches_original(self):
        old=[int(h,16) for h in re.findall(r'0x([0-9a-fA-F]+)ULL',(p.parent/'hls_display/font_data.hpp').read_text())]
        new=[int(n) for n in re.findall(r'^([0-9]+),?$',(p/'font_rows.hpp').read_text(),re.M)]
        self.assertEqual(new,[(g>>(8*i))&255 for g in old for i in range(8)])
if __name__=='__main__':unittest.main()
