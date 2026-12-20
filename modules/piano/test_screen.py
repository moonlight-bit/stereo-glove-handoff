import unittest
from unittest.mock import Mock, patch

import numpy as np
from calibrate import fit
from display565 import Screen
from fixtures import demo, row, samples
from piano import BASE, load
from key_layout import NOTES, WHITE, aim, DEPTH, PITCH
from teaching_view import key_target, KEY_W, KEY_TOP, KEY_H, keybed, GOLD
from practice import Practice, run
from j6 import BANKS, Pages, Scanout
from coach import contact, guide, pad_calibration
from orange import locate_pads,pad_config,pixels
from fixtures import xyz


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

    def test_vertical_sensor_mirror(self):
        src=samples()
        def reflect(points):
            for point in points:
                point[1]*=-1
        for k in ('corners_camera_mm','check_camera_mm'):
            reflect(src[k])
        for spec in src['fingers'].values():
            for phase in ('touch','hover'):
                for pts in spec[phase]:
                    reflect(pts)
        with self.assertRaises(ValueError):
            fit(src)
        src['sensor_flip_y']=True
        p=Practice(fit(src),self.score)
        for sample in demo():
            for pts in sample['xyz_mm'].values():
                reflect(pts)
            p.advance(sample)
        self.assertEqual(p.answers,['correct','wrong_finger','wrong_key','correct','correct'])

    def test_j6_touch_fit(self):
        samples_by_phase={p:{k:[xyz(x,h,y=30) for _ in range(20)]
                              for k,x in zip(('index','middle'),(12,36))}
                          for p,h in [('touch',0),('hover',20)]}
        fitted=contact(samples(),samples_by_phase)
        self.assertEqual(fitted['source'],'synthetic')
        self.assertAlmostEqual(fitted['fingers']['index']['forward_mm'],8)
        self.assertLess(fitted['fingers']['middle']['down_mm'],fitted['fingers']['middle']['up_mm'])
        samples_by_phase['touch']['index']=[xyz(36,0,y=30)]*20
        with self.assertRaises(ValueError):
            contact(samples(),samples_by_phase)

    def test_guided_screen_and_sampling(self):
        def stream(height):
            for i in range(20):
                obs=row(i)
                obs['xyz_mm']={'index':xyz(12,height,y=30),'middle':xyz(36,height,y=30)}
                yield obs
        sink=Mock()
        with patch('coach.observations',side_effect=[stream(0),stream(0),stream(20)]), \
                patch('coach.time.sleep'):
            cfg=guide(sink,samples(),None)
        self.assertEqual(cfg['source'],'synthetic')
        self.assertEqual(cfg['counts']['touch']['middle'],20)
        self.assertEqual(sink.present.call_count,16)

    def test_orange_observation_required(self):
        def points(h):
            return {'index':[12,130,690-h],'middle':[36,130,690-h]}
        bands={phase:{k:[v]*20 for k,v in points(h).items()}
               for phase,h in [('touch',0),('hover',20)]}
        cfg=pad_calibration(samples(),bands)
        p=Practice(cfg,self.score)
        p.advance(dict(row(0),pad_xyz_mm=points(20)))
        p.advance(row(1,(12,0)))
        self.assertFalse(p.answers)
        self.assertTrue(p.blocked)
        p.advance(dict(row(2),pad_xyz_mm=points(20)))
        p.advance(dict(row(3),pad_xyz_mm=dict(points(20),index=points(0)['index'])))
        self.assertEqual(p.answers,['correct'])

    def test_orange_stereo_assignment(self):
        geo=Mock()
        geo.rectify.side_effect=lambda side,g:([p[1:] for p in g[0]],[],[])
        geo.xyz.side_effect=lambda a,b:[a[0],a[1],600] if b[0]-a[0]==70 else None
        def spot(x):
            return dict(color='yellow',bbox=[x-8,147,16,16],area_px=192,u=x,v=155)
        raw=[([spot(112),spot(60)],0),([spot(130),spot(182)],0)]
        doc=dict(status='both',xyz_mm={k:[[x,y,600] for y in [100,120,135]]
                                      for k,x in [('index',112),('middle',60)]})
        self.assertEqual(locate_pads(geo,pixels(raw),doc)['index'],[112,155,600])
        raw[0][0].pop()
        self.assertFalse(locate_pads(geo,pixels(raw),doc))
        self.assertEqual(locate_pads(geo,pixels(raw),doc,allow_single=True),
                         {'index':[112,155,600]})
        # Identical chains are ambiguous, even when a single pair of orange
        # pixels has excellent stereo agreement.
        doc['xyz_mm']['middle']=doc['xyz_mm']['index']
        self.assertFalse(locate_pads(geo,pixels(raw),doc,allow_single=True))
        # With only one visible pad, it can be in both cones yet align clearly
        # with one chain. Check that the other index is never manufactured.
        doc['xyz_mm']={'index':[[112,y,600] for y in (80,100,120)],
                       'middle':[[137,y,600] for y in (85,105,125)]}
        self.assertEqual(locate_pads(geo,pixels(raw),doc,allow_single=True),
                         {'index':[112,155,600]})
        doc['xyz_mm']['middle']=[[116,y,600] for y in (80,100,120)]
        self.assertFalse(locate_pads(geo,pixels(raw),doc,allow_single=True))
        for eye in pad_config({'R':{'red':{}},'L':{'red':{}}}).values():
            self.assertLess(eye['red']['h_max'],eye['yellow']['h_min'])

    def test_j6_park_and_reuse(self):
        class Registers(dict):
            def read(self,addr):
                return self[addr]

            def write(self,addr,val):
                if addr==4:
                    self[addr]&=~val
                elif addr==0x28:
                    self[addr]=(self[addr]&0xffff0000)|val
                else:
                    raise AssertionError(addr)

        v=Registers({0:0x10001,4:0,0x28:0,0x50:720,0x54:2560,0x58:2560})
        v.update({0x5c+4*i:a for i,a in enumerate(BANKS)})
        gpio=Registers({0:0,8:0x80000000})
        view=Screen(self.score)
        pages=[np.zeros_like(view.pixels) for _ in range(4)]
        display=Scanout(v,gpio,Pages(pages),lambda:None)
        p=Practice(self.cal,self.score)
        for i,sample in enumerate(demo()):
            p.advance(sample)
            if i%5==2:
                continue
            p.draw(view)
            front=v[0x28]>>16
            display.present(view)
            back=v[0x28]&31
            self.assertNotEqual(front,back)
            self.assertNotIn(back,display.retiring)
            self.assertTrue(np.array_equal(pages[back],view.pixels))
            display.present(view)
            self.assertEqual(v[0x28]&31,back)
            v[0x28]=back<<16|back
            v[4]|=0x1000
        stats=display.finish(4)
        self.assertEqual(stats['acknowledged'],stats['busy'])
        self.assertGreater(stats['acknowledged'],100)
        v[4]=0x10
        with self.assertRaises(RuntimeError):
            display.present(view)
        v[0x5c]=0x1e000000
        with self.assertRaises(RuntimeError):
            Scanout(v,gpio,Pages(pages),lambda:None)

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

    def test_motion_independent_of_prompt_and_missing_does_not_score(self):
        p=Practice(self.cal,self.score)
        screen=Screen(self.score,'LIVE JOINTS')
        p.advance(row(0),1.)
        p.draw(screen)
        initial=screen.tips.copy()
        p.prompt=self.score['notes'][1]
        p.draw(screen)
        self.assertEqual(screen.tips,initial)
        p.advance(row(1,(12,0),None),1.016)
        p.draw(screen)
        self.assertIn(3,screen.tips)
        self.assertNotIn('middle',p.engine.seen)
        self.assertFalse(p.motion.points(p.engine.geometry)[3][-1])
        self.assertFalse(p.answers)
        for i in range(2,17):
            p.advance(row(i,(12,0),None),1.+i/64.)
        p.draw(screen)
        self.assertEqual(set(screen.tips),{2})
        self.assertTrue(p.blocked)
        p.expire(1.55)
        p.draw(screen)
        self.assertEqual(screen.tips,{})
        self.assertFalse(p.answers)

    def test_restart_keeps_motion_and_requires_a_new_stroke(self):
        p=Practice(self.cal,self.score)
        view=Screen(self.score,'LIVE JOINTS')
        end=list(demo())
        for i,item in enumerate(end):
            p.advance(item,i/64.)
        self.assertEqual(p.code,'done')
        p.draw(view)
        tips=view.tips.copy()
        self.assertEqual(set(tips),{2,3})
        frame=len(end)
        p.restart()
        p.expire((frame-.5)/64.)
        p.draw(view)
        self.assertEqual(view.tips,tips)
        self.assertEqual(p.lesson.pos,0)
        self.assertFalse(p.advance(end[-1],frame/64.))
        p.advance(row(frame,(12,0)),frame/64.)
        self.assertFalse(p.answers)
        p.advance(row(frame+1),(frame+1)/64.)
        p.advance(row(frame+2,(12,0)),(frame+2)/64.)
        self.assertEqual(p.answers,['correct'])

    def test_hold_jitter_outlier_and_moving_one_key(self):
        p=Practice(self.cal,self.score)
        smooth=[]
        for i in range(65):
            p.advance(row(i,(12+.6*(-1)**i,16)))
            smooth.append(p.motion.fingers[0].sample[0])
        self.assertLess(np.std(smooth[8:]),.2)
        p.advance(row(65,(119,16)))
        self.assertLess(abs(p.motion.fingers[0].sample[0]-12.),.5)
        self.assertAlmostEqual(p.engine.seen['index'][0],119.)
        p.advance(row(66,(12,16)))
        p.advance(row(67,(36,16)))
        p.advance(row(68,(36,16)))
        self.assertLess(abs(p.motion.fingers[0].sample[0]-36.),1.2)

    def test_scene_projection_and_key_ids(self):
        from concert import target,fingertip
        s=Screen(self.score)
        for i,n in enumerate(NOTES,1):
            x,y=target(n)
            self.assertEqual(s.ids[y,x],i,n)
            a,b=aim(n)
            self.assertEqual(fingertip(a/PITCH,b/DEPTH,0.),(x,y))
        s.paint(('ready',self.score['notes'][0],{},[],set(),0),{})
        self.assertFalse(s.tips)
        self.assertFalse(np.array_equal(s.pixels,s.base))

    def test_paper_move_preserves_lesson_and_rearms(self):
        p=Practice(self.cal,self.score,follow_paper=True)
        saved=self.cal['origin_mm'][:]
        def plane(rev,x):
            return dict(rev=rev,axes=self.cal['axes'],origin_mm=[x]+saved[1:],rings=4,residual=.4)
        p.advance(row(0))
        self.assertEqual(p.code,'paper')
        p.advance(dict(row(1),paper=plane(1,0)))
        p.advance(dict(row(2,(12,0)),paper=plane(1,0)))
        self.assertEqual(p.answers,['correct'])
        p.advance(dict(row(3),paper=None))
        self.assertTrue(p.blocked)
        self.assertEqual(p.code,'paper')
        p.advance(dict(row(4,(36,14),(60,0)),paper=plane(2,24)))
        self.assertEqual(p.answers,['correct'])
        self.assertTrue(p.blocked)
        p.advance(dict(row(5,(36,14),(60,14)),paper=plane(2,24)))
        p.advance(dict(row(6,(36,14),(60,0)),paper=plane(2,24)))
        self.assertEqual(p.answers,['correct','correct'])
        self.assertEqual(self.cal['origin_mm'],saved)
        p.advance(dict(row(7),paper=plane(1,0)))
        self.assertEqual(p.code,'paper')
        self.assertEqual(p.paper_rev,2)

    def test_paper_glove_occlusion_does_not_cancel_a_stroke(self):
        from orange import PadMatcher
        from paper_follow import PaperWatch
        w=PaperWatch(self.cal,geo=object())
        w.locked,w.rev,w.refs=True,1,{0:object()}
        w.pose=dict(self.cal,rev=1,rings=4,residual=.4)
        p=Practice(self.cal,self.score,follow_paper=True)
        matcher=Mock()
        matcher.process.return_value={'status':'partial'}
        source=PadMatcher(matcher,w)
        # The RGB chains remain in view while every paper ring is hidden.
        with patch('orange.time.monotonic',return_value=2.0):
            pose=source.process([],2.)['paper']
        w.process(None,2.1)
        p.advance(dict(row(0),paper=pose))
        p.advance(dict(row(1,(12,0)),paper=w.current(2.2)))
        self.assertEqual(p.answers,['correct'])
        self.assertEqual((w.probes,w.scans,w.rev),(0,0,1))
        self.assertFalse(p._plane(2))
        self.assertFalse(p._plane(True))
        with patch('paper_follow.anchored',side_effect=[False,True]):
            w.process(None,2.7)
            w.process(None,3.)
        self.assertTrue(w.locked)
        self.assertEqual((w.probes,w.scans,w.rev),(2,0,1))

    def test_paper_subset_rejects_inconsistent_geometry(self):
        from paper_follow import world,fit_visible
        points=world(self.cal)+[18,26,-3]
        visible={i:points[i] for i in (0,1,4,5)}
        plane=fit_visible(self.cal,visible)
        np.testing.assert_allclose(plane['origin_mm'],np.array(self.cal['origin_mm'])+[18,26,-3],atol=1e-5)
        with self.assertRaises(ValueError):
            fit_visible(self.cal,{j:points[j] for j in (0,1,4)})
        visible[4]=points[4]+[60.,0.,0.]
        with self.assertRaises(ValueError):
            fit_visible(self.cal,visible)

    def test_black_groups(self):
        bed=keybed()
        seams=[i for i in range(1,len(WHITE)) if bed.getpixel((KEY_W*i+6,KEY_H//3))[0]<100]
        self.assertEqual(seams,[1,2,4,5,6])

if __name__=='__main__':
    unittest.main()
