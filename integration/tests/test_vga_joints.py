"""End-to-end offline checks of lease order, output freshness and HAND flags."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'integration/software/ps'))
from vga_joints import Matcher, Output, checked_calibration, run, stop_check
from board_stream import HAND
from joint_input import merge_angles
from test_match import synthetic, markers
from vga_pixel_probe import fixture


class Fake:
    def __init__(self, ids, raw):
        self.ids = iter(ids)
        self.raw = raw
        self.lease = self.pending = None
        self.releases = 0

    def start_capture(self, base):
        assert base != self.lease and not self.pending
        self.pending = base

    def acquire_pair(self):
        assert self.pending and not self.lease
        self.lease, self.pending = self.pending, None
        return dict(base=self.lease, frame_id=next(self.ids), timestamp_us=(1<<32)+17)

    def eyes(self, token):
        assert token['base'] == self.lease
        return {eye:(row, {'errors':err}) for eye,(row,err) in zip('RL', self.raw)}

    def release_pair(self):
        assert self.lease
        self.lease = None
        self.releases += 1


class Pipeline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'test.npz'
        self.cal = synthetic()
        np.savez(str(self.path), **self.cal)
        self.raw, _ = markers(self.cal, [45.,55.])
        self.matcher = Matcher(self.path, 'dual')

    def test_sequence(self):
        docs = []
        hw = Fake([0xfffffffe,0xffffffff,0xffffffff,0,2], self.raw)
        s = run(hw, 'dual', self.matcher, docs.append, 5, lambda:False)
        self.assertEqual((s['frames'],s['gaps'],s['duplicates'],s['complete']), (4,1,1,4))
        self.assertEqual(hw.releases,5)
        self.assertIsNone(hw.pending)
        self.assertEqual([d['seq'] for d in docs], [0,1,2,3])
        self.assertAlmostEqual(docs[-1]['degrees']['index'],45., places=4)

    def test_stop_and_partial(self):
        events = []
        hw = Fake([1], [(rows,2) for rows,_ in self.raw])
        s = run(hw, 'dual', self.matcher, events.append, 0, lambda:True)
        self.assertIsNone(hw.pending)
        self.assertEqual(events[0]['degrees'],{})
        self.assertEqual(s['complete'],0)

    def test_control_pipe_drains_captures(self):
        stop = [False]
        with patch('vga_joints.sys.stdin') as stdin, patch('vga_joints.select.select') as ready:
            stdin.fileno.return_value = 0
            ready.return_value = ([0], [], [])
            self.assertFalse(stop_check(stop, False)())
            hw = Fake(range(10), self.raw)
            s = run(hw, 'dual', self.matcher, None, 0, stop_check(stop, True))
            self.assertEqual(s['frames'], 8)
            self.assertIsNone(hw.pending)
            self.assertIsNone(hw.lease)
            stop[0] = True
            self.assertTrue(stop_check(stop, True)())
            ready.assert_called_once()

    def test_local_frame_reuses_the_published_bytes(self):
        path=self.path.with_name('joint-sample.json')
        output=Output(path)
        self.addCleanup(output.close)
        self.assertEqual(output(dict(seq=17,status='waiting')),path.read_bytes())

    def test_packet_and_fallback(self):
        def receiver():
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(s.close)
            s.bind(('127.0.0.1',0))
            s.settimeout(1)
            return s
        a,b = receiver(),receiver()
        path = self.path.with_name('latest.json')
        send = Output(path,'127.0.0.1',a.getsockname()[1],b.getsockname()[1])
        self.addCleanup(send.close)
        run(Fake([91], self.raw), 'dual', self.matcher, send, 1, lambda:False)
        doc = json.loads(a.recv(4096))
        self.assertEqual(doc,json.loads(path.read_bytes()))
        packet = HAND.unpack(b.recv(4096))
        self.assertEqual(packet[3:9],(0,17,1,0,0,0))
        self.assertEqual(packet[22:27],(0,1675,2048,0,0))
        strain = (1,2,3,4,5)
        self.assertEqual(merge_angles(strain,path,doc['monotonic']+.01),(1,1675,2048,4,5))
        self.assertEqual(merge_angles(strain,path,doc['monotonic']+.06),strain)

    def test_bad_calibration(self):
        self.path.with_suffix('.json').write_text('{"passed":false}')
        with self.assertRaises(ValueError):
            checked_calibration(self.path)

    def test_testpattern_bounds(self):
        for j in range(64):
            pixels,_ = fixture(j)
            for start,values in pixels:
                self.assertTrue(0 <= start and start+len(values) <= 1280*480*2)
                self.assertEqual(start//1280,(start+len(values)-1)//1280)


if __name__ == '__main__':
    unittest.main()
