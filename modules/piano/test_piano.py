import json
import unittest
import math
import numpy as np
from piano import BASE,Engine,Lesson,fk,load
from fixtures import row,demo,samples
from calibrate import fit
from observe import fresh,newer
from key_layout import NOTES, aim, BLACK_CENTERS


class Piano(unittest.TestCase):
    def setUp(self):
        self.c=fit(samples())
        self.e=Engine(self.c)

    def feed(self,*rows):
        return [(p['kind'],p['finger'],p['note']) for r in rows for p in self.e.step(r)]

    @staticmethod
    def at(i,x,y,height=0):
        obs=row(i,(x,height))
        for p in obs['xyz_mm']['index']:
            p[1]+=50-y
        return obs

    def test_all_printed_notes(self):
        score=Lesson({'notes':[{'note':n,'finger':2} for n in NOTES]})
        for i,note in enumerate(NOTES):
            x,y=aim(note)
            self.e.step(row(2*i))
            events=self.e.step(self.at(2*i+1,x,y))
            self.assertEqual(len(events),1)
            self.assertEqual(events[0]['note'],note)
            self.assertEqual(score.judge(events[0]),'correct')
        self.assertIsNone(score.target)

    def test_black_edges_consume_stroke(self):
        # Black sides, front edge and the white seam below the short key.
        for i,(x,y) in enumerate([(17,80),(31,80),(23,48),(23,50),(24,28)]):
            t=3*i
            self.assertFalse(self.feed(row(t),self.at(t+1,x,y),self.at(t+2,36,30)))
        self.assertEqual(self.feed(row(15),self.at(16,23,80),self.at(17,12,30),row(18)),
                         [('on',2,'C#4'),('off',2,'C#4')])

    def test_white_tails_and_front(self):
        for i,(x,y,note) in enumerate([(19,30,'C4'),(19,80,'C#4'),(29,30,'D4'),
                                      (36,90,'D4'),(69,80,'E4'),(75,80,'F4')]):
            events=self.feed(row(2*i),self.at(2*i+1,x,y))
            self.assertEqual(events[-1],('on',2,note))

    def test_measured_scale(self):
        self.e=Engine(dict(self.c,key_mm=21.6,depth_mm=132.))
        for i,x in enumerate(BLACK_CENTERS):
            self.assertEqual(self.feed(row(2*i),self.at(2*i+1,.9*x,85))[-1],
                             ('on',2,NOTES[7+i]))
        self.assertEqual(self.feed(row(10),self.at(11,20,52)),[('off',2,'A#4')])

    def test_reference(self):
        mm=px=0.
        refs=(BASE/'build'/'refs.jsonl').read_text(encoding='ascii').splitlines()
        self.assertEqual(len(refs),128)
        for line in refs:
            ref=json.loads(line)
            local,view=fk(ref['bend'],ref['angle'],ref['rot'],ref['shift'])
            mm=max(mm,float(np.max(np.linalg.norm(np.asarray(local)-ref['p'],axis=1))))
            px=max(px,float(np.max(np.linalg.norm(np.asarray(view)[:,:2]-ref['projected'],axis=1))))
        print('FK 128 x 21 max mm %.9g, projection %.9g'%(mm,px))
        self.assertLess(mm,1e-6)
        self.assertLess(px,1e-6)

    def test_separate_hands(self):
        b=[.4]*5
        one=fk(b,(0,None))[0]
        two=fk(b,(None,0))[0]
        self.assertEqual(one[8][2],0)
        self.assertGreater(two[8][2],0)
        self.assertEqual(two[12][2],0)

    def test_script(self):
        lesson=Lesson(load(BASE/'exercise.json'))
        answers=[lesson.judge(e) for r in demo() for e in self.e.step(r) if e['kind']=='on']
        self.assertEqual(answers,['correct','wrong_finger','wrong_key','correct','correct'])
        self.assertIsNone(lesson.target)
        self.assertEqual(self.e.pressed,{})

    def test_chord_hold_and_slide(self):
        self.assertEqual(self.feed(row(1),row(2,(12,0),(36,0)),row(3,(36,0),(36,0)),
            row(4,(60,6),(36,16)),row(5,(60,0),(36,0)),row(6)),
            [('on',2,'C4'),('on',3,'D4'),('off',3,'D4'),('on',3,'D4'),('off',2,'C4'),('off',3,'D4')])

    def test_lost_rearm(self):
        self.assertEqual(self.feed(row(0),row(1,(12,0)),*(row(j,None) for j in range(2,12))),
                         [('on',2,'C4'),('lost',2,'C4')])
        self.assertFalse(self.feed(row(12,(12,0)),row(13,(12,0))))
        self.assertEqual(self.feed(row(14),row(15,(12,0))),[('on',2,'C4')])

    def test_bad_packet(self):
        self.e.step(row(1))
        bad=row(2,(12,0))
        bad['xyz_mm']['index'][1][2]=float('nan')
        self.assertFalse(self.e.step(bad))
        self.assertNotIn('index',self.e.seen)
        self.assertFalse(self.e.step(row(3,(12,0))))
        self.assertEqual(self.e.count,3)
        self.assertEqual(self.e.angles['middle'],0)

    def test_time_and_wrap(self):
        r=row(0)
        r['seq']=r['source_frame_id']=0xffffffff
        s=row(1,(12,0))
        s['seq']=s['source_frame_id']=0
        self.assertEqual(self.feed(r,r,s,s,r),[('on',2,'C4')])
        self.assertEqual(self.e.count,2)

    def test_read_only_probe(self):
        a=dict(row(3),monotonic=4.)
        self.assertTrue(fresh(a,4.01))
        self.assertFalse(fresh(a,4.06))
        self.assertFalse(fresh(a,3.99))
        self.assertFalse(fresh(dict(a,detector='different'),4.01))
        self.assertFalse(fresh(dict(a,source_frame_id=None),4.01))
        self.assertFalse(newer(a,a))
        self.assertTrue(newer(row(4),a))
        self.assertFalse(newer(dict(row(4),source_frame_id=3),a))
        self.assertFalse(newer(row(1),a))

    def test_seam_outside_hover(self):
        bad=row(3,(36,0))
        for p in bad['xyz_mm']['index']:p[1]=250
        self.assertFalse(self.feed(row(0),row(1,(24,0)),row(2,(35,0)),bad,row(4),
            row(5,(-1,0)),row(6),row(7,(169,0)),row(8),row(9,(35,8))))

    def test_gap_no_attack(self):
        self.assertFalse(self.feed(row(1),row(3,(12,0)),row(4),row(5,None),row(6,(12,0))))

    def test_stopped_writer(self):
        self.e.step(row(1),50)
        self.e.step(row(2,(12,0)),50.016)
        self.assertFalse(self.e.expire(50.04))
        self.assertEqual(self.e.expire(50.11)[0]['kind'],'lost')
        self.assertFalse(self.e.expire(51.))
        self.assertFalse(self.feed(row(3,(12,0))))

    def test_coordinates(self):
        self.e.step(row(0))
        np.testing.assert_allclose(self.e.seen['index'],[12,50,16],atol=.001)
        self.e.step(row(1,(60,0)))
        np.testing.assert_allclose(self.e.seen['index'],[60,50,0],atol=.001)

    def test_reject_calibration(self):
        x=samples()
        x['check_camera_mm'][0][0]+=9
        with self.assertRaises(ValueError):fit(x)
        x=samples()
        x['fingers']['middle']['hover']=x['fingers']['middle']['touch']
        with self.assertRaises(ValueError):fit(x)

if __name__=='__main__':
    unittest.main()
