import unittest

import numpy as np
from calibrate import fit
from display565 import Screen
from fixtures import demo, row, samples
from piano import BASE, load
from key_layout import NOTES, WHITE, aim, DEPTH, PITCH
from teaching_view import key_target, KEY_W, KEY_TOP, KEY_H, keybed, GOLD
from practice import Practice, run


class Teaching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.score=load(BASE/'exercise.json')
        cls.cal=fit(samples())

    def test_lesson(self):
        p=Practice(self.cal,self.score)
        codes=set()
        for sample in demo():
            self.assertTrue(p.advance(sample))
            codes.add(p.code)
        self.assertEqual(p.answers,['correct','wrong_finger','wrong_key','correct','correct'])
        self.assertEqual(p.code,'done')
        self.assertEqual(codes,{'ready','correct','wrong_finger','wrong_key','untracked','done'})

    def test_chord_does_not_consume_notes(self):
        p=Practice(self.cal,self.score)
        p.advance(row(0))
        p.advance(row(1,(12,0),(36,0)))
        self.assertEqual(p.code,'release')
        self.assertEqual(p.lesson.pos,0)
        p.advance(row(2))
        p.advance(row(3,(12,0)))
        self.assertEqual(p.lesson.pos,1)
        p.advance(row(4,(12,0),(36,0)))
        self.assertEqual(p.lesson.pos,1)

    def test_loss_and_recovery(self):
        p=Practice(self.cal,self.score)
        p.advance(row(0),1.)
        p.advance(row(1,(12,0),None),1.01)
        self.assertEqual(p.code,'untracked')
        p.advance(row(2,(12,0)),1.02)
        self.assertEqual(p.lesson.pos,0)
        p.advance(row(3),1.03)
        p.advance(row(4,(12,0)),1.04)
        self.assertEqual(p.lesson.pos,1)
        p.expire(1.5)
        self.assertEqual(p.code,'untracked')
        self.assertFalse(p.engine.pressed)
        self.assertFalse(p.advance(row(4,(12,0)),1.51))

    def test_live_guard(self):
        with self.assertRaises(ValueError):
            run(self.cal,self.score,live_seconds=1)

    def test_incremental_matches_full(self):
        screen=Screen(self.score)
        full=Screen(self.score)
        clean=full.bg.copy()
        self.assertEqual(screen.pixels.dtype,np.dtype('uint16'))
        self.assertEqual(screen.pixels.shape,(720,1280))
        cases=[]
        for i,k in enumerate(NOTES):
            f=2+i%2
            goal={'note':k,'finger':f}
            hit={'note':NOTES[-1-i],'finger':5-f}
            for status in ['correct','wrong_finger','wrong_key','ready','untracked','done']:
                t=hit if status.startswith('wrong') else goal if status=='correct' else {}
                state=(status,goal,t,[i*15.,180.-i*15],{2,3},i%4)
                cases.append((state,(i*.75,1.-i*.125)))
        for state,pt in cases:
            full.layers.clear()
            full.damage.clear()
            full.pixels[:]=clean
            full.bg[:]=clean
            incremental=screen.paint(state,pt)
            reference=full.paint(state,pt)
            self.assertTrue(np.array_equal(incremental,reference),repr(state))

    def test_fingertip_on_highlight_and_physical_anchor(self):
        screen=Screen(self.score)
        for note in NOTES:
            u,v=key_target(note)
            color=keybed(note,GOLD).getpixel((u,v-KEY_TOP-6))
            self.assertEqual(color,(255,203,100),note)
            goal=dict(note=note,finger=2)
            state=('correct',goal,goal,[25.,10.],{2,3},0)
            ref=screen.paint(state).copy()
            x,y=aim(note)
            self.assertTrue(np.array_equal(ref,screen.paint(state,(x/PITCH,y/DEPTH))),note)

    def test_black_groups(self):
        bed=keybed()
        seams=[i for i in range(1,len(WHITE)) if bed.getpixel((KEY_W*i+6,KEY_H//3))[0]<100]
        self.assertEqual(seams,[1,2,4,5,6])

if __name__=='__main__':
    unittest.main()
