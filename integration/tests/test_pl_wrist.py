import sys
import tempfile
import unittest
from pathlib import Path
import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'software/ps'))
from pl_wrist import ROOT, BoardMeter, run
from vision_latest import LatestVision
from wrist_ring import RingCalibration, RingMarker, WristRingTracker


class FakePL:
    def start_capture(self, base):
        self.base = base

    def acquire_pair(self):
        return dict(base=self.base, frame_id=42, timestamp_us=1000)

    def release_pair(self):
        pass

    def eye(self, token, eye):
        return self.rows[eye], dict(errors=0)


class Integration(unittest.TestCase):
    def test_wrist(self):
        path = ROOT/'handoff/calibration/stereo_38pairs_25mm.npz'
        meter = BoardMeter(path)
        hw = FakePL()
        hw.rows = {}
        colors = ('red','green','blue')
        xyz = np.array([[-25.,0.,500.],[0.,20.,500.],[25.,0.,500.]])
        xyz[:,0] += 100.0
        with np.load(str(path)) as data:
            for i, eye in enumerate(('R','L')):
                k,d,_,_ = meter.views[i]
                r,t = (data['R'],data['T']) if i else (np.eye(3),np.zeros(3))
                uv = cv2.projectPoints(xyz,r,t,k,d)[0].reshape(-1,2)
                hw.rows[eye] = [dict(color=c,u=x,v=y,bbox=[x-5,y-5,10,10],area_px=80)
                                for c,(x,y) in zip(colors,uv)]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)/'latest.json'
            run(hw,[1,2],meter,out,1)
            reader = LatestVision(out)
            sample = reader.poll()
            markers = [RingMarker(c,c,((x-100)/1000,y/1000,0)) for c,(x,y,z) in zip(colors,xyz)]
            tracker = WristRingTracker(RingCalibration(np.eye(3),markers))
            estimate = tracker.update(sample.markers,(1,0,0,0))
            self.assertEqual(estimate.used_markers,3)
            np.testing.assert_allclose(estimate.xyz_camera_m,[.1,0,.5],atol=.001)
            hw.rows['L'].pop()
            run(hw,[1,2],meter,out,1)
            self.assertIsNone(LatestVision(out).poll())
