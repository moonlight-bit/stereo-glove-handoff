"""Offline tests for per-finger smoothing. No camera, network or OpenCV."""
import copy
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from angle_filter import AngleFilter


def frame(n, a=None, b=None, offset=0.):
    doc = dict(mode='dual', capture_boundary_timestamp_us=n*15588,
               degrees={}, xyz_mm={}, status='both' if a is not None and b is not None else 'partial')
    for name, angle in (('index', a), ('middle', b)):
        if angle is None:
            continue
        r = math.radians(angle)
        z = 400.+offset
        doc['degrees'][name] = abs(angle)
        doc['xyz_mm'][name] = [[0., 0., z], [20., 0., z],
                               [20.+16.*math.cos(r), 0., z+16.*math.sin(r)]]
    return doc


class AngleFilterTests(unittest.TestCase):
    def test_preserves_input_and_static_angles(self):
        filt = AngleFilter()
        for i in range(12):
            sample = frame(i, 0., 85., i*3)
            before = copy.deepcopy(sample)
            out = filt.update(sample)
            self.assertEqual(sample, before)
            self.assertAlmostEqual(out['index'], 0.)
            self.assertAlmostEqual(out['middle'], 85.)

    def test_directions_before_absolute_angle(self):
        # Both signs yield the same raw 10-degree magnitude. A scalar EMA
        # can never return towards zero when depth errors alternate this way.
        filt = AngleFilter()
        angles = [filt.update(frame(i, 10. if i%2 else -10.))['index'] for i in range(30)]
        self.assertLess(max(angles[12:]), 3.)

    def test_fast_bend_then_release(self):
        f = AngleFilter()
        f.update(frame(0, 0.))
        step = [f.update(frame(i, 60.))['index'] for i in range(1, 9)]
        self.assertTrue(35 < step[0] < 60)
        self.assertGreater(step[1], 54)
        self.assertTrue(all(0 < t <= 60 for t in step))
        f.update(frame(9, 0.))
        self.assertLess(f.update(frame(10, 0.))['index'], 9.)

    def test_per_finger_visibility_and_expiration(self):
        f = AngleFilter()
        f.update(frame(1, 15., 20.))
        for i in range(2, 8):
            self.assertEqual(set(f.update(frame(i, 12.))), {'index'})
        out = f.update(frame(8, 24., 80.))
        self.assertAlmostEqual(out['middle'], 80.)
        self.assertLess(out['index'], 24.)
        self.assertEqual(f.update(frame(9)), {})
        self.assertAlmostEqual(f.update(frame(40, 10.))['index'], 10.)

    def test_bad_timestamps_and_mode_change_reset(self):
        f = AngleFilter()
        f.update(frame(20, 10.))
        self.assertAlmostEqual(f.update(frame(20, 40.))['index'], 40.)
        self.assertAlmostEqual(f.update(frame(1, 30.))['index'], 30.)
        s = dict(frame(2, 50.), mode='index', status='ok')
        self.assertAlmostEqual(f.update(s)['index'], 50.)
        for stamp in (None, -1, True, float('nan'), 1 << 64):
            self.assertEqual(f.update(dict(s, capture_boundary_timestamp_us=stamp)), {})

    def test_rejects_invalid_finger_or_hardware_error(self):
        f = AngleFilter()
        for status in ('hardware', 'expired', 'ambiguous', 'waiting'):
            self.assertEqual(f.update(dict(frame(1, 15., 10.), status=status)), {})
        for bad in (None, [], [[1, 2, 3]]*3, [[1, 2, -1], [0, 0, 10], [2, 1, 10]],
                    [[0, 1, 2], [0, 0, 5], [float('nan'), 6, 7]]):
            s = frame(2, 15., 10.)
            s['xyz_mm']['middle'] = bad
            self.assertEqual(set(f.update(s)), {'index'})
        for bad in (True, None, float('inf'), float('nan'), -1., 181.):
            self.assertEqual(f.update(dict(frame(3, 10.), degrees={'index': bad})), {})


if __name__ == '__main__':
    unittest.main()
