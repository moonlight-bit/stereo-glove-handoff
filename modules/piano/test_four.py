"""Synthetic stereo and contact tests for the isolated two-glove protocol."""
import unittest

import cv2
import numpy as np

from four_track import DEFAULT, IDS, CODES, FourTracker, assign
from four_lesson import Trial, STEPS, HOME
from key_layout import aim

SHEET = dict(plane=dict(axes=[[1.,0.,0.],[0.,1.,0.],[0.,0.,-1.]],
                        origin_mm=[40.,0.,620.], key_mm=24., depth_mm=120.))


def frame(skip=(), reversed_hands=False):
    colors = dict(R='red',G='green',B='blue',O='yellow')
    xyz, labels = [],[]
    for k in IDS:
        x = aim(HOME[k])[0]
        if reversed_hands:
            x = 168.-x
        for i, c in enumerate(CODES[k]+'O'):
            if (k,c) not in skip:
                xyz.append((40.+x,[-34.,-17.,0.,30.][i],590.+6*i))
                labels.append(colors[c])
    points = np.array(xyz)
    raw = []
    with np.load(str(DEFAULT)) as cal:
        for side in '12':
            p = points if side=='1' else points@cal['R'].T + cal['T'].reshape(1,3)
            uv = cv2.projectPoints(p,np.zeros(3),np.zeros(3),cal['K'+side],cal['D'+side])[0][:,0]
            rows = [dict(u=x,v=y,color=c,area_px=190,bbox=[int(x)-8,int(y)-8,17,17])
                    for c,(x,y) in zip(labels,uv.tolist())]
            raw.append((rows if side=='1' else rows[::-1],0))
    return raw


class Stereo(unittest.TestCase):
    def test_colours_not_keyboard_order(self):
        for reverse in (True,False):
            t = FourTracker(SHEET)
            r = frame(reversed_hands=reverse)
            t.prepare_right(*r[0])
            obs = t.process(r,100000)
            self.assertEqual(set(obs),set(IDS))
            for k,h in obs.items():
                x = aim(HOME[k])[0]
                self.assertAlmostEqual(h['pad'][0],168.-x if reverse else x,delta=.15)
                self.assertAlmostEqual(h['pad'][2],12.,delta=.15)
                self.assertIn('filtered_degrees',h)

    def test_no_stale_finger(self):
        t = FourTracker(SHEET)
        self.assertEqual(len(t.process(frame(),1)),4)
        for n,k in enumerate(IDS):
            self.assertEqual(set(t.process(frame([(k,'O')]),(n+1)*16000)),set(IDS)-{k})
        self.assertEqual(t.process([([],1),([],0)],100000),{})
        with self.assertRaises(ValueError):
            t.process(frame(),100000)

    def test_disjoint_and_ambiguous(self):
        a,b,c = (1.,1), (1.5,1), (2.,4)
        self.assertEqual(assign({'L2':[a],'R3':[b],'L3':[c]}),{'L3':c})
        self.assertEqual(assign({'L2':[a],'R3':[b,(2.,2)]}),{'L2':a,'R3':(2.,2)})


class Lesson(unittest.TestCase):
    def setUp(self):
        self.trial = Trial(SHEET)
        self.seq = 0

    def samples(self, down, count, missing=(), key=None):
        for i in range(count):
            self.seq += 1
            hits = {k:dict(pad=(*aim(key if key and k in down else HOME[k]),10 if k in down else 30))
                    for k in IDS if k not in missing}
            self.trial.step(self.seq,self.seq*15600,hits)

    def test_full_lesson(self):
        self.samples(IDS,24)
        self.assertEqual(self.trial.phase,'lift')
        self.samples(IDS,25)
        self.assertEqual(self.trial.phase,'lift')
        self.samples((),28)
        self.assertEqual(self.trial.phase,'play')
        for chord in STEPS:
            self.samples(chord,8)
            self.assertEqual(self.trial.phase,'release')
            self.samples((),9)
        self.assertEqual(self.trial.phase,'done')
        self.assertEqual(len(self.trial.events),32)

    def test_missing_then_press(self):
        self.samples(IDS,22)
        self.samples((),25)
        self.samples((),8,missing=['L3'])
        self.samples(['L3'],5)
        self.assertEqual(self.trial.pos,0)
        self.samples((),10)
        self.samples(['L3'],4,key='E4')
        self.assertEqual(self.trial.attempts[-1]['status'],'wrong')
        self.assertEqual(self.trial.pos,0)

    def test_four_notes_and_two_short_gaps(self):
        self.samples(IDS,24)
        self.samples((),25)
        self.trial.pos = len(STEPS)-1
        self.samples(('L3','L2'),1)
        self.seq += 1
        self.samples(IDS,1)
        self.assertEqual(self.trial.held, {'L3':'C4','L2':'D4'})
        self.seq += 1
        self.samples(IDS,1)
        self.assertEqual(self.trial.phase, 'release')
        self.assertEqual(self.trial.attempts[-1]['spread_us'],62400)
        self.assertEqual(self.trial.pos, len(STEPS))

    def test_gap_requires_same_key(self):
        self.samples(IDS,22)
        self.samples((),25)
        self.seq += 1
        self.samples(['L3'],1)
        self.seq += 1
        self.samples(['L3'],1,key='D4')
        self.assertFalse(self.trial.events)

    def test_move_cancels_chord_until_release(self):
        self.samples(IDS,24)
        self.samples((),25)
        self.trial.pos = 8
        self.samples(['L2'],1)
        self.trial.paper_moved()
        self.samples(['L2','R2'],10)
        self.assertEqual((self.trial.pos,self.trial.phase),(8,'release'))
        self.assertEqual(self.trial.attempts,[])
        self.samples((),10)
        self.samples(['L2','R2'],2)
        self.assertEqual(self.trial.pos,9)
