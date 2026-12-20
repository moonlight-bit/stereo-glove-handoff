import unittest
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from display_zero_copy import ZeroCopyDisplay,BASE,SLOTS,BLANK

LAYOUT=dict(frames=0x10,source_offsets=0x20,commit=0x28,acknowledged=0x30,boxes=0x400,text=0x1000)
class NoPixels:
    def __getitem__(self,key):raise AssertionError('CPU read image')
    def __setitem__(self,key,value):raise AssertionError('CPU wrote image')
class Registers:
    def __init__(self):self.values={0:0x81,0x10:BASE,0x14:0,0x20:(BLANK-BASE)//8,0x24:(BLANK-BASE)//8};self.array=np.zeros(4096,dtype=np.uint32);self.writes=[]
    def read(self,key):return self.values.get(key,0)
    def write(self,key,value):self.values[key]=value;self.writes.append((key,value))

class TestZeroCopy(unittest.TestCase):
    def setUp(self):
        self.hw=SimpleNamespace(mem=NoPixels(),token=dict(base=SLOTS[0],frame_id=9))
        self.ip=Registers();self.display=ZeroCopyDisplay(self.hw,LAYOUT,self.ip);self.display.attach_existing()
        self.encode=patch('display_zero_copy.encode_result',return_value=(np.arange(128,dtype=np.uint32),np.arange(320,dtype=np.uint32)))
        self.encode.start();self.addCleanup(self.encode.stop)
    def test_no_image_copy_and_address_config_precedes_commit(self):
        result=self.display.update(self.hw.token,{})
        self.assertEqual(result['cpu_frame_copy_bytes'],0)
        self.assertEqual(self.ip.writes[0],(0x24,0))
        self.assertEqual(self.ip.writes[-1],(0x28,result['commit']))
        self.assertEqual(self.display.held_slots,{SLOTS[0]})
        self.assertEqual(self.display.next_capture_slot(SLOTS[1]),SLOTS[2])
    def test_old_and_new_sources_held_until_ack(self):
        first=self.display.update(self.hw.token,{})
        self.ip.values[0x30]=first['commit'];self.assertEqual(self.display.held_slots,{SLOTS[0]})
        self.hw.token=dict(base=SLOTS[1],frame_id=10)
        second=self.display.update(self.hw.token,{})
        self.assertEqual(self.display.held_slots,{SLOTS[0],SLOTS[1]})
        writes=list(self.ip.writes)
        self.hw.token=dict(base=SLOTS[2],frame_id=11)
        self.assertFalse(self.display.update(self.hw.token,{})['updated'])
        self.assertEqual(self.ip.writes,writes)
        with patch('display_zero_copy.time.monotonic',side_effect=[0,3]):
            with self.assertRaises(RuntimeError):self.display.next_capture_slot(SLOTS[2])
        self.assertEqual(self.display.held_slots,{SLOTS[0],SLOTS[1]})
        self.ip.values[0x30]=second['commit'];self.assertEqual(self.display.held_slots,{SLOTS[1]})
        self.assertEqual(self.display.next_capture_slot(SLOTS[2]),SLOTS[0])
    def test_attach_protects_current_source_and_rejects_unknown_abi_state(self):
        self.ip.values.update({0x28:7,0x30:7,0x24:(SLOTS[2]-BASE)//8})
        self.display.attach_existing();self.assertEqual(self.display.held_slots,{SLOTS[2]})
        self.ip.values[0x30]=3
        with self.assertRaises(RuntimeError):self.display.attach_existing()
        self.ip.values[0x30]=7;self.ip.values[0x24]=1
        with self.assertRaises(RuntimeError):self.display.attach_existing()
    def test_rejects_unleased_or_currently_displayed_source(self):
        with self.assertRaises(RuntimeError):self.display.update(dict(base=SLOTS[1],frame_id=9),{})
        first=self.display.update(self.hw.token,{})
        self.ip.values[0x30]=first['commit']
        with self.assertRaises(RuntimeError):self.display.update(self.hw.token,{})
        self.hw.token=dict(base=BASE+0x400000,frame_id=10)
        with self.assertRaises(RuntimeError):self.display.update(self.hw.token,{})

if __name__=='__main__':unittest.main()
