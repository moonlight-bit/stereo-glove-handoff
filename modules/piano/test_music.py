import tempfile
from pathlib import Path
import unittest

import numpy as np

from calibrate import fit
from fixtures import row,samples
from piano import BASE
from practice import Practice
from perform import Performance
from repertoire import read_score,steps
from display565 import Screen
from j6 import Pages
from posture import player,project_digits


class Music(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.duet=read_score(BASE/'scores/joy-duet.csv',True)
        cls.five=read_score(BASE/'scores/joy-five.csv')
        cls.cal=fit(samples())

    def test_legacy_and_real_pieces(self):
        self.assertEqual(len(steps(read_score(BASE/'exercise.json',True))),3)
        self.assertEqual(len(steps(self.duet)),31)
        self.assertEqual(steps(self.five)[-1]['keys'],(('C4',1),('E4',3),('G4',5)))
        with self.assertRaises(ValueError):steps(self.five,True)

    def test_bad_input(self):
        first=dict(note='C4',finger=2,time_ms=0,duration_ms=100)
        for spec in [dict(note='C5'),dict(finger=0),dict(finger=True),dict(time_ms=-1),
                     dict(duration_ms=0),dict(note='E4',finger=2),dict(note='B4',finger=3),
                     dict(note='D4',finger=1),dict(note='F4',time_ms=50)]:
            with self.assertRaises(ValueError):steps(dict(notes=[first,dict(first,**spec)]))
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'exercise.json'
            path.write_text('{"notes":[{"note":"E4","finger":3}]}')
            with self.assertRaises(ValueError):read_score(path)

    def test_simultaneous_and_staggered(self):
        for delay,correct in [(0,True),(2,True),(6,True),(7,False)]:
            p=Practice(self.cal,self.duet)
            p.advance(row(0))
            if delay:p.advance(row(1,(12,0),(60,16)))
            for i in range(2,delay+1):p.advance(row(i,(12,0),(60,16)))
            p.advance(row(1+delay,(12,0),(60,0)))
            self.assertEqual(p.lesson.pos,int(correct))
            self.assertEqual(p.code,'correct' if correct else 'together')
            p.advance(row(2+delay,(12,0),(60,0)))
            self.assertEqual(len(p.answers),1)

    def test_separated_or_missing_never_forms_chord(self):
        for action in [row(2,None,(60,0)),row(2,(12,16),(60,0)),row(2)]:
            p=Practice(self.cal,self.duet)
            for r in (row(0),row(1,(12,0),(60,16)),action,row(3,(12,16),(60,0))):
                p.advance(r)
            self.assertEqual(p.lesson.pos,0)
            p.advance(row(4))
            p.advance(row(5,(12,0),(60,0)))
            self.assertEqual(p.lesson.pos,1)

    def test_live_whole_piece(self):
        p=Practice(self.cal,self.duet)
        for j,g in enumerate(steps(self.duet)):
            pos=[(12,16),(60,16)]
            p.advance(row(j*2,*pos))
            for n,f in g['keys']:
                pos[f-2]=(12+24*'CDEFG'.index(n[0]),0)
            p.advance(row(j*2+1,*pos))
        p.advance(row(62))
        self.assertEqual(p.code,'done')
        self.assertEqual(p.answers,['correct']*31)

    def test_failed_chord_wrong_finger(self):
        p=Practice(self.cal,self.duet)
        p.advance(row(0))
        p.advance(row(1,(60,0),(80,16)))
        self.assertEqual(p.code,'wrong_finger')
        self.assertEqual(p.lesson.pos,0)

    def test_end_report_uses_only_accepted_chords_and_reaches_all_pages(self):
        from collections import Counter
        from practice import lesson_report
        score=dict(notes=self.duet['notes'][:2])
        p=Practice(self.cal,score)
        for r in (row(0),row(1,(12,0),(60,16)),row(2),row(3,(12,0),(60,16)),
                  row(4,(12,0),(60,0)),row(5)):
            p.advance(r)
        self.assertEqual(p.answers,['together','correct'])
        p.restart()
        p.advance(row(6))
        p.advance(row(7,None,(60,0)))
        report=lesson_report(p.lesson,[1,0],Counter(correct=1,together=1))
        self.assertEqual(report,dict(rounds=1,hits=1,wrong_notes=0,wrong_digits=0,
                                     unsynced=1,chords=1,spread=15.62))
        v=Screen(score,'LIVE JOINTS')
        pages=Pages([np.zeros_like(v.pixels) for _ in range(4)])
        for i in range(4):
            v.paint(('ready',v.steps[0],{},None,None,0),{2:(.5,.3,0.,15.,32,True)})
            pages.paint(i,v)
        final=v.summary(report)
        self.assertFalse(v.tips)
        for i in range(4):
            pages.paint(i,v)
            self.assertTrue(np.array_equal(final,pages.buffers[i]))
        self.assertIsNone(lesson_report(Practice(self.cal,score).lesson,[0],Counter())['spread'])

    def test_timeline_and_legato(self):
        a=dict(note='C4',finger=1,time_ms=0,duration_ms=800)
        b=dict(note='E4',finger=3,time_ms=400,duration_ms=500)
        perf=Performance(dict(notes=[a,b]))
        self.assertEqual(perf.pose(-10)[2],())
        self.assertEqual(perf.pose(399)[2],(('C4',1),))
        self.assertEqual(perf.pose(400)[2],(('C4',1),('E4',3)))
        self.assertEqual(perf.pose(800)[2],(('E4',3),))
        self.assertEqual(perf.pose(900)[2],())
        self.assertLess(perf.pose(-120)[4][1][1],perf.pose(0)[4][1][1])

    def test_single_track_never_removes_a_digit(self):
        view=Screen(self.five)
        for f in (2,3):
            wrist,parts=player({f:(0,0,0,15,32,True)},{f:(345,319)},{})
            self.assertEqual(set(parts),{2,3})
            self.assertEqual(parts[f][:2],(345,319))
            digits=list(project_digits(view.tiles,'blue',wrist,parts))
            self.assertEqual(len(digits),2)
            self.assertLess(digits[0][1]+digits[0][3],digits[1][1]+digits[1][3])
            self.assertTrue(all(d[-1]==32 for d in digits))

    def test_player_numbers_are_last_and_centred_on_measured_pads(self):
        from unittest.mock import patch
        v=Screen(self.duet,'LIVE JOINTS')
        pts={2:(.5,.25,3.,23.,32,True),3:(2.5,.35,1.,40.,32,True)}
        with patch.object(v,'blit',wraps=v.blit) as draw:
            v.paint(('ready',v.steps[0],{},None,None,0),pts)
        for n,call in zip((2,3),draw.call_args_list[-2:]):
            name,x,y=call[0]
            self.assertEqual(name,'contact'+str(n))
            self.assertEqual((x+v.tiles[name]['w']//2,y),v.tips[n])

    def test_page_history_and_geometry(self):
        view=Screen(self.five)
        perf=Performance(self.five)
        pages=Pages([np.zeros_like(view.pixels) for _ in range(4)])
        for i,t in enumerate([-400,0,525,640,1430,1860,19999,20500,21800]):
            pixels=view.demonstrate(perf.pose(t))
            pages.paint(i%4,view)
            self.assertTrue(np.array_equal(pages.buffers[i%4],pixels))
        tips={2:(680,440),3:(200,300)}
        wrist,digits=player({f:(0,0,0,30,32,True) for f in tips},tips,{})
        rendered=list(project_digits(view.tiles,'blue',wrist,digits))
        self.assertEqual(len(rendered),2)
        self.assertTrue(all(dy<0 and abs(dx)<=158 for _,_,_,dx,dy,_ in rendered))

    def test_cached_rotations_match_fresh_including_clipped_rows(self):
        view=Screen(self.five)
        fresh=Screen(self.five)
        perf=Performance(self.five)
        pages=Pages([np.zeros_like(view.pixels) for _ in range(4)])
        for i,t in enumerate([0,0,0,0,0,100,510,600,615,660,21800]):
            pose=perf.pose(t)
            fresh.last_demo=None
            for c in fresh.joints.values():c[2]=None
            out=view.demonstrate(pose)
            self.assertTrue(np.array_equal(out,fresh.demonstrate(pose)))
            pages.paint(i%4,view)
            self.assertTrue(np.array_equal(pages.buffers[i%4],out))
        state=('ready',steps(self.duet)[0],{},[],set(),0)
        for i,(u,v) in enumerate([(-.4,0.),(3.,.7),(7.,.7),(3.,.7),(3.,0.)]):
            pts={f:(u+f-2,v,0,18,32,True) for f in (2,3)}
            for c in fresh.joints.values():c[2]=None
            out=view.paint(state,pts)
            self.assertTrue(np.array_equal(out,fresh.paint(state,pts)))
            pages.paint(i%4,view)
            self.assertTrue(np.array_equal(pages.buffers[i%4],out))


if __name__=='__main__':unittest.main()
