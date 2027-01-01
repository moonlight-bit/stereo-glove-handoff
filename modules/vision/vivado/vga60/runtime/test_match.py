"""Offline sparse matching checks. Does not require PYNQ or a board."""
import json
import math
from pathlib import Path
import random
import sys
import tempfile
import time
import unittest

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vga_match import Matcher, _visible


ROOT = Path(__file__).resolve().parents[5]


def synthetic():
    # A small camera rotation plus nonzero radial and tangential distortion.
    k = np.array([[570., 0., 313.], [0., 565., 235.], [0., 0., 1.]])
    d = np.array([.14, -.03, .0004, .0008, .01])
    k2 = k.copy()
    k2[0, 2] += 11.
    r = cv2.Rodrigues(np.array([.006, -.008, .012]))[0]
    t = np.array([[35.2], [.2], [.6]])
    r1, r2, p1, p2 = cv2.stereoRectify(k, d, k2, d, (640, 480), r, t, flags=0)[:4]
    return dict(K1=k, K2=k2, D1=d, D2=d, R=r, T=t, P1=p1, P2=p2, R1=r1, R2=r2,
                image_size=[640, 480], square_mm=25, eye_order=['R', 'L'])


def markers(cal, angles, hidden=(), noise=False):
    pts = []
    for i, angle in enumerate(angles):
        x, y, z = -25., 25.*i - 10., 350.
        a = math.radians(angle)
        pts.extend([[x, y, z], [x-21, y, z], [x-21-18*math.cos(a), y, z+18*math.sin(a)]])
    xyz = np.asarray(pts)
    raw = []
    for side in ('1', '2'):
        coords = xyz if side == '1' else xyz.dot(cal['R'].T) + cal['T'].reshape(1, 3)
        uv = cv2.projectPoints(coords, np.zeros(3), np.zeros(3),
                               cal['K'+side], cal['D'+side])[0].reshape(-1, 2)
        rows = []
        colors = ['red','green','blue','blue','red','green']
        for j, (u, v) in enumerate(uv.tolist()):
            if j not in hidden:
                rows.append(dict(color=colors[j], u=u, v=v, area_px=124,
                                 bbox=[int(u)-6, int(v)-6, 13, 13]))
        if noise:
            rows.append(dict(color='green', u=590., v=25., area_px=59, bbox=[585,20,10,10]))
            random.Random(27+int(side)).shuffle(rows)
        raw.append((rows, 0))
    return raw, xyz


class MatchTests(unittest.TestCase):
    def test_prepared_right_is_exact_and_one_use(self):
        a,b=Matcher(self.path,'dual'),Matcher(self.path,'dual')
        raw,_=markers(self.cal,[30.,45.])
        a.prepare_right(*raw[0])
        self.assertEqual(a.process(raw,1.),b.process(raw,1.))
        a.prepare_right(*raw[0])
        other,_=markers(self.cal,[40.,50.],hidden=(0,3))
        self.assertEqual(a.process(other,1.02),b.process(other,1.02))
        self.assertIsNone(a.prepared)

    def test_glare_requires_round_visible_rim(self):
        point = dict(color='green', u=121.5, v=97.5, bbox=[105,80,36,34], area_px=330)
        adjusted, = _visible([point], True)
        self.assertEqual((adjusted['u'], adjusted['v']), (122.5, 96.5))
        self.assertEqual(adjusted['area_px'], point['area_px'])
        self.assertEqual(point['u'], 121.5)
        self.assertEqual(list(_visible([point]))[0], point)
        # Right eye, blue fingertip under a specular reflection.
        blue = dict(color='blue', u=157.77, v=220.82, bbox=[148,212,23,28], area_px=220)
        fixed, = _visible([blue], True)
        self.assertEqual((fixed['u'], fixed['v']), (159.0, 225.5))
        self.assertEqual(fixed['area_px'], 220)
        self.assertEqual(blue['v'], 220.82)
        self.assertFalse(list(_visible([dict(blue, v=219.)], True)))
        for change in [dict(area_px=30),dict(u=110),dict(color='red'),
                       dict(bbox=[0,80,36,34]),dict(bbox=[105,80,61,34])]:
            self.assertFalse(list(_visible([dict(point, **change)], True)))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'fixture.npz'
        self.cal = synthetic()
        np.savez(str(self.path), **self.cal)

    def test_single(self):
        for name in ('middle', 'index'):
            detector = Matcher(self.path, name)
            for i, angle in enumerate((0, 5, 55, 90, 110)):
                raw, xyz = markers(self.cal, [angle], noise=True)
                doc = detector.process(raw, i/64.)
                json.dumps(doc, allow_nan=False)
                self.assertEqual(doc['status'], 'ok')
                self.assertAlmostEqual(doc['degrees'][name], angle, places=4)
                np.testing.assert_allclose(doc['xyz_mm'][name], xyz, atol=.001)

    def test_dual(self):
        detector = Matcher(self.path, 'dual')
        for i in range(120):
            angles = [50+48*math.sin(i*.10), 48+45*math.cos(i*.14)]
            raw, xyz = markers(self.cal, angles, noise=True)
            doc = detector.process(raw, i/64.)
            self.assertEqual(doc['status'], 'both')
            for j, name in enumerate(('index', 'middle')):
                self.assertAlmostEqual(doc['degrees'][name], angles[j], places=4)
                np.testing.assert_allclose(doc['xyz_mm'][name], xyz[j*3:j*3+3], atol=.001)
        raw, _ = markers(self.cal, [35, 20], hidden=[5])
        doc = detector.process(raw, 120/64.)
        self.assertEqual(doc['status'], 'partial')
        self.assertEqual(list(doc['degrees']), ['index'])
        self.assertEqual(detector.process(raw, 2.3)['degrees'], {})
        full, _ = markers(self.cal, [40, 20])
        self.assertEqual(detector.process(full, 2.4)['status'], 'both')

    def test_optional_green_blue_red_middle(self):
        for colors in (('blue','red','green'),('green','blue','red')):
            raw,xyz=markers(self.cal,[31,16])
            for rows,_ in raw:
                for r,color in zip(rows[3:],colors):
                    r['color']=color
            if colors[0]=='green':
                self.assertFalse(Matcher(self.path,'dual').process(raw,0)['degrees'])
            m=Matcher(self.path,'dual',allow_gbr=True)
            doc=m.process(raw,0)
            self.assertEqual(doc['status'],'both')
            np.testing.assert_allclose(doc['xyz_mm']['middle'],xyz[3:],atol=.001)
            for rows,_ in raw:rows.pop(3)
            self.assertNotIn('middle',m.process(raw,.01)['degrees'])

    def test_invalid(self):
        detector = Matcher(self.path, 'index')
        raw, _ = markers(self.cal, [35])
        self.assertFalse(detector.process(raw[::-1], 0)['degrees'])
        self.assertFalse(detector.process([(raw[0][0], 4), raw[1]], 0)['degrees'])
        raw[1][0][-1]['v'] += 4.
        self.assertFalse(detector.process(raw, .01)['degrees'])
        raw, _ = markers(self.cal, [35])
        raw[0][0][0]['v'] = 475.
        raw[0][0][0]['bbox'][1] = 467
        self.assertEqual(detector.process(raw, .02)['status'], 'missing_0_red')
        raw, _ = markers(self.cal, [35])
        raw[0][0].append(raw[0][0][0])
        self.assertEqual(detector.process(raw, .03)['status'], 'ambiguous')

    def test_calibration_guard(self):
        for key, value in [('eye_order', ['L','R']), ('image_size', [640, 720]),
                           ('square_mm', .025), ('T', -self.cal['T'])]:
            bad = dict(self.cal)
            bad[key] = value
            np.savez(str(self.path), **bad)
            with self.assertRaises(ValueError):
                Matcher(self.path, 'index')

    def test_recorded_projection_fixture(self):
        # A synthetic centre crop of historical 720-line PL regions, strictly
        # for regression. This is NOT calibration for the VGA sensor mode.
        source = ROOT / 'handoff/calibration/stereo_38pairs_25mm.npz'
        folders = sorted((ROOT / 'glove_analysis').glob('glove_*'))
        if not source.exists() or not folders:
            self.skipTest('legacy recording fixture not installed')
        with np.load(str(source)) as old:
            fixture = {k: old[k] for k in old.files if k != 'ids'}
        fixture['image_size'] = [640, 480]
        for key in ('K1', 'K2', 'P1', 'P2'):
            fixture[key][1,2] -= 120
        np.savez(str(self.path), **fixture)
        elapsed, successes = [], []
        for folder in folders:
            detector = Matcher(self.path, 'index')
            dual = Matcher(self.path, 'dual')
            count = 0
            for path in sorted(folder.glob('pair*.json')):
                t, _, _, raw = json.loads(path.read_text())[:4]
                for rows, _ in raw:
                    for row in rows:
                        row['v'] -= 120
                        row['bbox'][1] -= 120
                start = time.perf_counter()
                doc = detector.process(raw, t)
                elapsed.append((time.perf_counter()-start)*1000)
                count += bool(doc['degrees'])
                self.assertFalse(dual.process(raw, t)['degrees'])
            successes.append(count)
        print('Simulated crop counts', successes, 'of', len(elapsed),
              'host ms p50/p95', np.percentile(elapsed, [50,95]))
        self.assertEqual(len(elapsed), 144)
        self.assertGreaterEqual(sum(successes), 90)


if __name__ == '__main__':
    unittest.main()
