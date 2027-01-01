import sys,unittest,mmap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from display_double_buffer import DoubleBufferedDisplay,FRAME_BYTES,DISPLAY_BASE,BANK_STRIDE

class Registers:
    def __init__(self):
        self.values={0:4,24:0};self.array=np.zeros(4096,dtype=np.uint32);self.writes=[]
    def read(self,key):return self.values.get(key,0)
    def write(self,key,value):self.values[key]=value;self.writes.append((key,value))

class TestBanks(unittest.TestCase):
    def test_copy_modes_match_for_mapped_memory_and_release_exported_views(self):
        layout=dict(boxes=0x400,text=0x1000,frames=0x10,commit=0x1c,acknowledged=0x24)
        token=dict(base=0x1e200000,frame_id=9)
        pattern=(bytes(range(256))*(FRAME_BYTES//256+1))[:FRAME_BYTES]
        for mode in ('slice','view'):
            with self.subTest(mode=mode),mmap.mmap(-1,0x1000000) as mem:
                hardware=SimpleNamespace(mem=mem,token=token)
                ip=Registers();display=DoubleBufferedDisplay(hardware,layout,ip,copy_mode=mode)
                display.initialize();mem[0x200000:0x200000+FRAME_BYTES]=pattern
                with patch('display_double_buffer.encode_result',return_value=(np.arange(128,dtype=np.uint32),np.arange(320,dtype=np.uint32))):
                    result=display.update(token,{})
                self.assertEqual(mem[0xa00000:0xa00000+FRAME_BYTES],pattern)
                self.assertEqual(mem[0x800000:0x800010],bytes(16))
                self.assertEqual(ip.writes[-1],(layout['commit'],result['commit']))
                self.assertGreaterEqual(result['copy_submit_ms'],result['copy_ms'])
                self.assertEqual(result['intermediate_read_ms'] is None,mode=='view')
            # Closing the mmap above also checks that no exported memoryview survives.
    def test_attach_requires_running_acknowledged_display_and_preserves_buffers(self):
        hardware=SimpleNamespace(mem=bytearray(16),token=None)
        ip=Registers();layout=dict(boxes=0x400,text=0x1000,frames=0x10,commit=0x1c,acknowledged=0x24)
        display=DoubleBufferedDisplay(hardware,layout,ip)
        ip.values.update({0:0x81,0x10:DISPLAY_BASE,0x14:0,0x1c:167,0x24:167})
        display.attach_existing()
        self.assertEqual(display.last_commit,167);self.assertEqual(display.sequence,41)
        self.assertEqual(ip.writes,[])
        ip.values[0x24]=163
        with self.assertRaises(RuntimeError):display.attach_existing()
    def test_pending_switch_blocks_overwrite_and_ack_releases_old_bank(self):
        token=dict(base=0x1e000000,frame_id=7)
        hardware=SimpleNamespace(token=token,mem=bytearray(0x1000000))
        hardware.mem[:FRAME_BYTES]=b'\x34'*FRAME_BYTES
        ip=Registers();layout=dict(boxes=0x400,text=0x1000,frames=0x20,commit=0x10,acknowledged=24)
        display=DoubleBufferedDisplay(hardware,layout,ip);display.initialize()
        with patch('display_double_buffer.encode_result',return_value=(np.zeros(128,dtype=np.uint32),np.zeros(320,dtype=np.uint32))):
            first=display.update(token,{})
            self.assertTrue(first['updated']);self.assertEqual(first['bank'],1)
            saved=bytes(hardware.mem[0x800000:0xc00000])
            self.assertFalse(display.update(token,{})['updated'])
            self.assertEqual(bytes(hardware.mem[0x800000:0xc00000]),saved)
            ip.values[24]=first['commit']
            hardware.mem[:FRAME_BYTES]=b'\x56'*FRAME_BYTES
            second=display.update(token,{})
            self.assertEqual(second['bank'],0)
            self.assertEqual(hardware.mem[0xa00000],0x34)
            self.assertEqual(hardware.mem[0x800000],0x56)
        with self.assertRaises(RuntimeError):display.update(dict(base=0,frame_id=0),{})

if __name__=='__main__':unittest.main()
