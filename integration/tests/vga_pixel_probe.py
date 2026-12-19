"""Board-only RGB565 test target. Not a live wrist or camera calibration.

Replace two small rectangles in each *owned* DDR test frame, after capture and
before PL scans it, with known stereo circles. The rest is live background.
No writes to other frame stores, live joint files, or normal streaming ports.
"""
import argparse
import ipaddress
import json
import math
from pathlib import Path
import sys
import tempfile

import cv2
import numpy as np
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'integration/software/ps'))
from vga_joints import Matcher, Output, config, open_hardware, run
from vga_driver import BASE, STRIDE, SLOTS

# Test-only pinhole model. Depth 375 mm, focal 600 px, baseline 35 mm, d=56 px.
def pinhole():
    k = np.array([[600.,0,320],[0,600.,240],[0,0,1.]])
    r = np.eye(3)
    t = np.array([[35.],[0.],[0.]])
    p = np.column_stack((k, np.zeros(3)))
    return dict(image_size=[640,480], square_mm=25., eye_order=['R','L'],
                K1=k, K2=k, D1=np.zeros(5), D2=np.zeros(5), R=r, T=t,
                R1=r, R2=r, P1=p, P2=np.column_stack((k,k.dot(t))))


def fixture(j):
    # Equal displacements in each eye; compare to actual pixel-quantized angles.
    im = np.zeros((92, 112), dtype='<u2')
    truth = {}
    r,g,b = 0xf800,0x07e0,0x001f
    for name,y,colors,angle in [('index',15,(r,g,b),35+35*math.sin(j*math.pi/32)),
                                ('middle',57,(b,r,g),35+35*math.cos(j*math.pi/32))]:
        a = math.radians(angle)
        dx,dy = int(round(28*math.cos(a))), int(round(28*math.sin(a)))
        for center,color in zip(((88,y),(56,y),(56-dx,y+dy)), colors):
            cv2.circle(im,center,6,color,-1)
        truth[name]=math.degrees(math.atan2(dy,dx))
    # Same ROI for both eyes, at different offsets in the concatenated frame.
    return [(y*STRIDE+2*x, row.tobytes()) for y,row in enumerate(im,184)
            for x in (232, 232+640+56)],truth


class TestFrame:
    def __init__(self, hw):
        self.hw = hw
        self.start_capture = hw.start_capture
        self.acquire_pair = hw.acquire_pair
        self.release_pair = hw.release_pair
        self.targets = [fixture(j) for j in range(64)]
        self.index = 0
        self.truth = None

    def eyes(self, token):
        return self.inject(token, lambda hw, tag: hw.eyes(tag))

    def inject(self, token, reader):
        hw = self.hw
        base = token['base']
        if (base not in SLOTS or token != hw.token or hw.pending == base or
                hw.check() & 0x801 != 0x800 or hw.control.read(0x28) != base):
            raise RuntimeError('test requires exclusive ownership of an idle, leased frame')
        pixels,self.truth = self.targets[self.index % len(self.targets)]
        self.index += 1
        for offset,data in pixels:
            start = base - BASE + offset
            hw.mem[start:start+len(data)] = data
        return reader(hw, token)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frames',type=int,default=120)
    parser.add_argument('--test-host',type=ipaddress.IPv4Address)
    args=parser.parse_args()
    if not 2 <= args.frames <= 6000:
        parser.error('use 2 to 6000 frames')
    cv2.setNumThreads(1)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        path=Path(tmp)/'pinhole.npz'
        np.savez(str(path),**pinhole())
        detector=Matcher(path,'dual')
        host=str(args.test_host) if args.test_host else None
        out=Output(Path(tmp)/'dry.json',host,47910,47911 if host else None)
        errors=[]
        def publish(doc):
            doc['synthetic_rgb565']=True
            if len(doc['degrees'])==2:
                errors.append(max(abs(doc['degrees'][k]-frames.truth[k]) for k in frames.truth))
            out(doc)
        hw=open_hardware(config())
        try:
            frames=TestFrame(hw)
            report=run(frames,'dual',detector,publish,args.frames,lambda:False)
        finally:
            hw.close()
            out.close()
    print(json.dumps(dict(synthetic_before_pl=True, load_probe=report,
                          max_angle_error_deg=max(errors) if errors else None)))
