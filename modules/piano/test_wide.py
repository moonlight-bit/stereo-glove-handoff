"""Range-only checks. No camera or HDMI access."""
import unittest

import numpy as np

from four_lesson import IDS, HOME
from key_layout import aim
from piano import lib
from wide_keys import WideTrial
from wide_range import key_count, notes, PITCH, SEAMS, layout, row, stereo
from wide_replay import suggest_offset
from wide_live import RangeView, ROOT
from wide_report import analyze

SHEET = dict(plane=dict(key_mm=24.,depth_mm=120.))


def ready(n=15):
    t = WideTrial(SHEET,n)
    for i in range(1,56):
        d = {k:dict(pad=(*aim(v),10 if i<26 else 30)) for k,v in HOME.items()}
        t.step(i,i*15600,d)
    assert t.phase=='play'
    return t


def strike(t,x,y):
    k = 'L2'
    lib.init_contact(t.states[k])
    t.events.clear()
    t.held.clear()
    t.together.clear()
    for i,z in enumerate((28.,10.,28.)):
        t.marker(k,2000000+i*15600,(x+t.x0,y+t.y0,z),False)
    return [(op,note) for _,_,op,note in t.events]


class Range(unittest.TestCase):
    def test_mat_uses_measured_octave_not_paper_centre(self):
        with self.assertRaises(ValueError):
            WideTrial.for_mat(SHEET)
        mat = dict(size_source='ruler',plane=dict(key_mm=19.7,depth_mm=114.))
        t = WideTrial.for_mat(mat)
        self.assertEqual(t.info()['surface'],'mat')
        self.assertEqual(t.contact[1],114.)
        self.assertAlmostEqual(t.info()['target_x_mm']['L3'],-6.5*19.7)
        self.assertAlmostEqual(t.info()['target_x_mm']['R3'],7.5*19.7)
        for i in range(1,56):
            d = {k:dict(pad=(aim(v)[0]*19.7/24,28.5,10 if i<26 else 30))
                 for k,v in HOME.items()}
            t.step(i,i*15600,d)
        self.assertEqual(t.phase,'play')
        for i,name in enumerate(notes(15)):
            x,y = (((i//12)*7+'CDEFGAB'.index(name[0])+(.5 if '#' not in name else 1))*19.7,
                   84 if '#' in name else 28)
            self.assertEqual(strike(t,x,y),[('on',name),('off',name)])

    def test_mat_two_octaves_have_one_reference_frame(self):
        mat = dict(size_source='ruler',plane=dict(key_mm=2*PITCH,depth_mm=112.))
        t = WideTrial.for_mat(mat)
        self.assertEqual(t.x0,0.)
        for k in IDS:
            self.assertTrue(t.at_home(k,((7+aim(HOME[k])[0]/24)*PITCH,28.,10.)))
            self.assertFalse(t.at_home(k,(aim(HOME[k])[0]/24*PITCH,28.,10.)))
        self.assertAlmostEqual(t.info()['target_x_mm']['R3'],14.5*PITCH)
        self.assertAlmostEqual(t.info()['target_x_mm']['L3'],.5*PITCH)
        with self.assertRaises(ValueError):
            WideTrial.for_mat(dict(mat,plane=dict(key_mm=29.,depth_mm=112.)))

    def test_shift_tracks_paper_and_respects_depth_limit(self):
        p = dict(SHEET['plane'],origin_mm=[61.,-10.,730.],
                 axes=[[1.,0.,0.],[0.,1.,0.],[0.,0.,-1.]])
        v = np.array([[aim(HOME[k])[0],30.,10.] for k in IDS])
        samples = [(0,np.repeat(v[:,None,:],4,axis=1))]
        dx = suggest_offset(samples,SHEET,p)
        moved = dict(p,origin_mm=[74.,-10.,730.])
        self.assertEqual(suggest_offset(samples,SHEET,moved),dx-13)
        self.assertGreater(row(stereo(),layout(p))['plane_mm'],280.)
        distant = row(stereo(),layout(p,1000.))
        self.assertGreater(distant['optical_mm'],350.)
        self.assertEqual(distant['plane_mm'],0.)

    def test_shift_preserves_start_and_physical_span(self):
        a = WideTrial(SHEET)
        b = WideTrial(SHEET,offset_mm=-15)
        for k in IDS:
            self.assertTrue(b.at_home(k,(*aim(HOME[k]),10)))
            x = a.info()['target_x_mm'][k]
            self.assertAlmostEqual(b.info()['target_x_mm'][k],x-15)
        for dx in (-61,61,float('nan')):
            with self.assertRaises(ValueError):
                WideTrial(SHEET,offset_mm=dx)

    def test_report_does_not_bridge_missing_markers(self):
        w = WideTrial(SHEET).info()
        full = {k:[x,30,10] for k,x in w['target_x_mm'].items()}
        rows = [[i,i*15600,'play' if i else 'lift',
                 {k:p for k,p in full.items() if k!=omit},21.]
                for i,omit in enumerate((None,'L3','R3',None,'L2'))]
        report = dict(phase='play',steps=1,wide=w,attempts=[dict(status='ok',stamp=46800,
                      step=1,spread_us=0)],events=[],expired=0,errors=0,j6={})
        result = analyze(dict(report=report,rows=rows))
        self.assertEqual(result['exercise']['frames'],4)
        self.assertEqual(result['by_step'][0]['cumulative']['frames'],3)
        self.assertEqual(result['coverage']['four_in_target_x'],1)
        self.assertAlmostEqual(result['coverage']['widest_complete_mm'],272.)
        self.assertEqual(result['tracking']['R3']['max_observation_interval_ms'],31.2)

    def test_count_and_pitch(self):
        self.assertEqual([key_count(n) for n in (7,14,15,21,22,38)],[12,24,25,36,37,65])
        self.assertEqual(notes(15)[::12],['C3','C4','C5'])
        for n in (0,39):
            with self.assertRaises(ValueError):
                WideTrial(SHEET,n)
        for p in (0,27,float('nan')):
            with self.assertRaises(ValueError):
                WideTrial(SHEET,15,p)

    def test_centres_and_edges(self):
        for n in (7,14,15,22,38):
            t = ready(n)
            played = []
            for i in range(n):
                if i%7 in SEAMS:
                    events = strike(t,i*PITCH,80)
                    self.assertEqual([e[0] for e in events],['on','off'])
                    self.assertEqual(events[0][1],events[1][1])
                    played.append(events[0][1])
                    self.assertFalse(strike(t,i*PITCH+4.8,80))
                    self.assertFalse(strike(t,i*PITCH,43))
                events = strike(t,(i+.5)*PITCH,30)
                self.assertEqual([e[0] for e in events],['on','off'])
                self.assertEqual(events[0][1],events[1][1])
                played.append(events[0][1])
                self.assertFalse(strike(t,i*PITCH,30))
            self.assertFalse(strike(t,n*PITCH,30))
            self.assertFalse(strike(t,n*PITCH+1,80))
            self.assertFalse(strike(t,-1,0))
            self.assertEqual(played,notes(n))

    def test_no_cross_octave_confirmation(self):
        t = ready()
        k = 'L2'
        x = t.x0+.5*PITCH
        t.marker(k,2000000,(x,30.,28.),False)
        t.marker(k,2031200,(x,30.,10.),True)
        t.marker(k,2046800,(x+7*PITCH,30.,10.),False)
        self.assertEqual(t.events,[])

    def test_full_range_and_screen(self):
        t = ready()
        x = t.info()['target_x_mm']
        self.assertAlmostEqual(x['R3']-x['L3'],272.)
        view = RangeView(ROOT/'wide_hud.png')
        page = np.zeros((720,1280),np.uint16)
        old = None
        for i in range(56,200):
            hits = {k:dict(pad=(v,30,10 if k in t.target else 30)) for k,v in x.items()}
            t.step(i,i*15600,hits)
            if view.update(t,hits):
                old = view.copy_page(page,old)
                fresh = np.zeros_like(page)
                view.copy_page(fresh,None)
                np.testing.assert_array_equal(page,fresh)
            if t.phase=='done':
                break
        self.assertEqual(t.phase,'done')
        self.assertEqual(t.pos,7)
        self.assertEqual(len(t.events),24)
        self.assertEqual(t.attempts[-1]['actual'],{'L3':'C3','L2':'D3','R2':'B4','R3':'C5'})

    def test_display_uses_only_whole_rows(self):
        class Device:
            def __setitem__(self,index,data):
                # The first C3 highlight begins at odd x=93. No direct
                # scalar stores or arbitrary X slices to the J6 mapping.
                if not isinstance(index,slice) or data.shape[1]!=1280 or not data.flags.c_contiguous:
                    raise AssertionError(index)
        t = ready()
        view = RangeView(ROOT/'wide_hud.png')
        old = None
        for i in range(7):
            t.pos = i
            hits = {k:dict(pad=(x,30,16.)) for k,x in t.info()['target_x_mm'].items()}
            view.update(t,hits)
            old = view.copy_page(Device(),old)


if __name__=='__main__':
    unittest.main()
