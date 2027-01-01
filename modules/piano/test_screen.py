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

    def test_short_gap_confirmation(self):
        def frame(i,x=12,z=0):
            r=row(i,(x,z))
            r['pad_xyz_mm']={k:pts[-1] for k,pts in r['xyz_mm'].items()}
            return r
        for after,hit in [(frame(3),1),(frame(3,36),0),(frame(3,12,16),0),
                          (frame(4),0),(row(3,None),0)]:
            p=Practice(dict(self.cal,forward_source='orange'),self.score)
            p.advance(frame(0,12,16))
            p.advance(frame(2))
            self.assertFalse(p.engine.pressed)
            p.advance(after)
            self.assertEqual(p.lesson.pos,hit)
        p=Practice(dict(self.cal,forward_source='orange'),self.score)
        for r in [frame(0,12,16),frame(3),frame(4)]:
            p.advance(r)
        self.assertEqual(p.lesson.pos,0)

    def test_orange_lift_below_saved_up_line_and_bounce(self):
        from piano import Engine
        cal=dict(self.cal,forward_source='orange',fingers={
            k:dict(v,down_mm=3.3,up_mm=9.8) for k,v in self.cal['fingers'].items()})
        def transitions(heights):
            e=Engine(cal)
            events=[]
            for i,z in enumerate(heights):
                obs=row(i,middle=(36,z) if z is not None else None)
                obs['pad_xyz_mm']={k:v[-1] for k,v in obs['xyz_mm'].items()}
                events.extend((i,t['kind']) for t in e.step(obs))
            return events
        self.assertEqual(transitions([15,-4,-4,7,7,7,2.6,5.5,-2,-4]),
                         [(1,'on'),(5,'off'),(9,'on')])
        for heights in ([15,-4,-4,7,7,2,2], [15,2,-4,7,7,7],
                        [15,-4,-4,7,7,None,7], [15,-4,-4,4,4,4,4]):
            self.assertEqual(transitions(heights),[(1,'on')])
        self.assertEqual(transitions([15,0,10,0]),[(1,'on'),(2,'off'),(3,'on')])

    def test_pipeline_only_publishes_once_and_expires(self):
        from orange import PipelineOutput
        docs=[]
        out=PipelineOutput(docs.append)
        out(dict(row(0),monotonic=1.))
        with patch('orange.time.monotonic',return_value=1.06):
            out.flush()
            out.flush()
        self.assertEqual([r['status'] for r in docs],['expired'])
        self.assertEqual(docs[0]['degrees'],{})

    def test_local_queue_delivers_in_order_and_never_replays_startup(self):
        import json, socket
        from observe import FrameQueue
        from orange import PipelineOutput
        if not hasattr(socket,'AF_UNIX') or not hasattr(socket,'SOCK_DGRAM'):
            self.skipTest('Unix datagrams required')
        try:
            rx,tx=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
        except (AttributeError,OSError,ValueError):
            self.skipTest('No Unix datagram socketpair on this host')
        with rx,tx:
            feed=FrameQueue(rx)
            sender=FrameQueue(tx)
            pub=PipelineOutput(lambda doc:json.dumps(doc).encode(),sender)
            with patch('orange.time.monotonic',return_value=1.):
                for i in range(3):
                    pub(dict(row(i),monotonic=1.))
                    pub.flush()
                    if i==0:feed.discard_startup()
            for i in (1,2):
                self.assertEqual(json.loads(feed.receive(.05))['seq'],row(i)['seq'])
            self.assertIsNone(feed.receive())
            for _ in range(1000):sender.send(b'x'*2048)
            self.assertGreater(sender.dropped,0)

    def test_live_slot_deadlines(self):
        from practice import skip_slots
        # First deadline is 8.33 ms. At 26 ms the second is still worth drawing.
        self.assertEqual(skip_slots(.026,1,60),0)
        self.assertEqual(skip_slots(.043,1,60),1)
        self.assertEqual(skip_slots(2.,59,60),1)

    def test_solid_palm_matches_full_blend_when_clipped(self):
        from display565 import lib
        screen=Screen(self.score)
        d=screen.tiles['bluepalm']
        for x,y in ((410,430),(-30,660),(1300,333),(226,-56)):
            screen.pixels[:]=screen.base
            screen.rows.fill(0)
            screen.blit('bluepalm',x,y,live=True)
            ref=screen.base.copy()
            rows=np.zeros_like(screen.rows)
            ox,oy=d['offset']
            lib.tile565(ref.ctypes.data,d['ptr'],d['w'],d['h'],x+ox,y+oy,32,
                        d['limits'],rows.ctypes.data)
            self.assertTrue(np.array_equal(screen.pixels,ref))
            self.assertTrue(np.array_equal(screen.rows,rows))

    def test_live_guard(self):
        with self.assertRaises(ValueError):
            run(self.cal,self.score,live_seconds=1)

    def test_capture_guard_rejects_dead_and_stale_producer(self):
        from observe import CaptureGuard,CaptureFault
        proc=Mock()
        proc.poll.return_value=None
        guard=CaptureGuard(proc)
        guard.check(100.,True)
        guard.check(102.)
        with self.assertRaises(CaptureFault):
            guard.check(102.51)
        guard.check(105.,True)
        proc.poll.return_value=1
        with self.assertRaises(CaptureFault):
            guard.check(105.1,True)
        view=Screen(self.score,'LIVE JOINTS')
        view.paint(('fault',self.score['notes'][0],{},[None,None],set(),0),{})
        self.assertEqual(view.header[0],'fault')
        self.assertFalse(view.tips)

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
        from paper_follow import templates
        frame=np.random.RandomState(42).randint(0,65536,(480,1280)).astype(np.uint16)
        w.refs=templates(frame,{i:[(100+100*i,200)]*2 for i in range(4)})
        w.locked,w.rev=True,1
        w.pose=dict(self.cal,rev=1,rings=4,residual=.4)
        p=Practice(self.cal,self.score,follow_paper=True)
        matcher=Mock()
        matcher.process.return_value={'status':'partial'}
        source=PadMatcher(matcher,w)
        # The RGB chains remain in view while every paper ring is hidden.
        with patch('orange.time.monotonic',return_value=2.0):
            pose=source.process([],2.)['paper']
        blocked=np.zeros_like(frame)
        for i in range(8):
            w.process(blocked,2.05+i*.055)
        p.advance(dict(row(0),paper=pose))
        p.advance(dict(row(1,(12,0)),paper=w.current(2.2)))
        self.assertEqual(p.answers,['correct'])
        self.assertEqual((w.probes,w.scans,w.rev),(0,0,1))
        self.assertGreater(w.searches,0)
        self.assertFalse(p._plane(2))
        self.assertFalse(p._plane(True))
        with patch('paper_follow.anchored',side_effect=[False,True]):
            w.process(None,2.7)
            w.process(None,3.)
        self.assertTrue(w.locked)
        self.assertEqual((w.probes,w.scans,w.rev),(2,0,1))

    def test_two_displaced_rings_prompt_stereo_recheck_during_play(self):
        from paper_follow import PaperWatch,templates,probe
        a=np.random.RandomState(21).randint(0,65536,(480,1280)).astype(np.uint16)
        moved=np.roll(a,(18,46),axis=(0,1))
        w=PaperWatch(self.cal,geo=object())
        w.refs=templates(a,{i:[(110+130*i,180)]*2 for i in range(4)})
        w.locked,w.rev=True,1
        self.assertEqual(probe(moved,w.refs[0][0],96),(46,18))
        # The left half of the keyboard is covered but the other two
        # targets remain at their confirmed position.
        partial=a.copy()
        partial[:,:320]=0
        for i in range(18):
            w.hand(i*.06)
            w.process(partial,i*.06)
        self.assertEqual((w.rev,w.scans,w.searches),(1,0,0))
        self.assertTrue(w.locked)
        for i in range(10):
            w.hand(2.+i*.06)
            w.process(moved,2.+i*.06)
            if not w.locked:break
        self.assertFalse(w.locked)
        self.assertIsNone(w.current(3.))
        self.assertEqual(w.rev,1)
        self.assertGreaterEqual(w.searches,2)

    def test_bounded_ring_search_covers_full_range_with_two_hidden(self):
        from paper_follow import PaperWatch,templates,TILES,probe
        a=np.random.RandomState(68).randint(0,65536,(480,1280)).astype(np.uint16)
        for dx,dy in ((-96,-96),(96,96),(0,-71),(-48,0),(46,18),(11,-7)):
            w=PaperWatch(self.cal,geo=object())
            w.refs=templates(a,{i:[(120+120*i,180)]*2 for i in range(4)})
            w.locked,w.rev=True,1
            moved=np.roll(a,(dy,dx),axis=(0,1))
            moved[:,:300+dx]=0
            with patch('paper_follow.probe',wraps=probe) as checked:
                for i in range(12+4*len(TILES)):
                    w.hand(i*.016)
                    w.process(moved,i*.016)
                    if not w.locked:break
                self.assertFalse(w.locked,(dx,dy))
                self.assertLessEqual(max(c[0][2] for c in checked.call_args_list),24)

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
