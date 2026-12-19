"""Native L tests. Compile libglove_l.so beside sparse_l.py before discovery."""
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np
from sparse_l import SparseL
from vga_driver import SLOTS


@unittest.skipUnless(Path(__file__).with_name('libglove_l.so').exists(), 'build libglove_l.so first')
class SparseTests(unittest.TestCase):
    def setUp(self):
        self.detector = SparseL()
        self.rows = [dict(color=c,area_px=314,u=150.,v=float(y),bbox=[140,y-10,21,21])
                     for c,y in zip(('red','green','blue'),(90,170,320))]
        self.image = np.zeros((480,1280),'<u2')

    def read(self):
        return self.detector.detect(bytearray(self.image),0,self.rows)

    def test_no_cloning_or_stale_data(self):
        self.image[:,:640]=65535
        self.assertEqual(self.read(),[])
        self.image[:,640:] = 0xf800
        self.assertEqual(self.read(),[])
        self.image.fill(0)
        y,x=np.ogrid[:480,:1280]
        for center,color in [(94,0xf800),(175,0x07e0),(326,0x001f)]:
            mask = (x-890)**2+(y-center)**2<=100
            self.image[mask & ((x+y)%4!=0)] = color
        self.rows.append(dict(self.rows[0],u=152.0))
        dots = self.read()
        self.assertEqual(sorted(d['color'] for d in dots),['blue','green','red'])
        for d in dots:
            self.assertLess(abs(d['u']-250),.4)
            self.assertLess(abs(d['v']-dict(red=94,green=175,blue=326)[d['color']]),.4)
        self.image.fill(0)
        self.assertEqual(self.read(),[])

    def test_refuse_bad_input(self):
        with self.assertRaises(ValueError):
            self.detector.detect(bytearray(11),0,self.rows)
        with self.assertRaises(ValueError):
            self.detector.detect(bytearray(self.image),1,self.rows)
        hw=SimpleNamespace(eye=lambda t,e:([],{'errors':0}),token=None)
        with self.assertRaises(ValueError):
            self.detector.eyes(hw,dict(base=SLOTS[0]))

    def test_search_limits(self):
        self.image[:,640:]=0x7e0
        for x in [5,40,418,519,603,639]:
            for y in [1,31,428,479]:
                for r in [4,7,17,25]:
                    for d in self.rows:
                        d.update(u=x,v=y,area_px=int(3.14*r*r),bbox=[x-r,y-r,2*r+1,2*r+1])
                    self.assertFalse(self.read())


if __name__=='__main__':
    unittest.main()
