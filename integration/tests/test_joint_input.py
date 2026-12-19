import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'software/ps'))
from pl_wrist import ROOT, BoardMeter
from joint_input import degrees, merge_angles
from joint_input import JointDetector
from unittest.mock import patch
import numpy as np
from board_stream import packet
from test_board_stream import decode_packet


class JointTest(unittest.TestCase):
    def test_angles(self):
        self.assertEqual(degrees(dict(cm=[[0,0,10],[1,0,10],[1,1,10]])),90)
        self.assertIsNone(degrees(dict(cm=[[0,0,10],[.1,0,10],[1,1,10]])))
        strain=(10,20,30,40,50)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'j.json'
            path.write_text(json.dumps(dict(monotonic=5,degrees=dict(index=55))))
            bend=merge_angles(strain,path,5.01)
            decoded=decode_packet(packet(0,1,(1,0,0,0),bend,(0,0,0)))
            self.assertEqual(tuple(decoded.sensor.flex_raw),(10,2048,30,40,50))
            self.assertEqual(merge_angles(strain,path,5.06),strain)

    def test_real_regions(self):
        meter=BoardMeter(ROOT/'handoff/calibration/stereo_38pairs_25mm.npz')
        valid=total=recovered=0
        for folder in sorted((ROOT/'glove_analysis').glob('glove_*')):
            detectors=[JointDetector('index',flag) for flag in (False,True)]
            for path in sorted(folder.glob('pair*.json')):
                t,_,_,raw=json.loads(path.read_text())[:4]
                class Recorded:
                    def eye(self,token,eye):
                        i='RL'.index(eye)
                        rows,err=raw[i] if i<len(raw) else ([],0)
                        return rows,dict(errors=err)
                    def snapshot(self,token):
                        return np.fromfile(path.with_suffix('.raw'),'<u2').reshape(720,1280)
                with patch('joint_input.time.monotonic',return_value=t):
                    docs=[d(Recorded(),dict(frame_id=total,timestamp_us=0),meter) for d in detectors]
                valid+=bool(docs[0]['degrees'])
                recovered+=bool(docs[1]['degrees'])
                total+=1
        print('recorded regions: {}/{}'.format(valid,total))
        print('image retry: {}/{}'.format(recovered,total))
        self.assertGreaterEqual(recovered,110)
        self.assertEqual(total,144)
        self.assertGreaterEqual(valid,90)
