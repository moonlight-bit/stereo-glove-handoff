"""Synthetic region tables test the offline diagnostic, not real finger tracking."""
import json
import unittest

import cv2
import numpy as np

from trace_capacity import ROOT, analyze, disjoint


def sample(n, seq=0, error=0, omit=None):
    xyz = np.array([(60. + i*25, -40. + j*25, 600.)
                    for i in range(n) for j in range(4)])
    colors = ('red', 'green', 'blue', 'yellow')
    raw = []
    with np.load(str(ROOT / 'handoff/calibration/stereo_vga5.npz')) as d:
        for eye in '12':
            pts = xyz if eye == '1' else xyz @ d['R'].T + d['T'].reshape(1, 3)
            uv = cv2.projectPoints(pts, np.zeros(3), np.zeros(3),
                                   d['K'+eye], d['D'+eye])[0][:, 0]
            rows = [dict(color=colors[i % 4], u=u, v=v, area_px=190,
                         bbox=[int(u)-8, int(v)-8, 17, 17])
                    for i, (u, v) in enumerate(uv.tolist()) if (eye, i) != omit]
            raw.append([rows, error])
    return json.dumps([dict(source_frame_id=seq), raw])


class Capacity(unittest.TestCase):
    def test_four_and_five(self):
        self.assertEqual(analyze([sample(4)], 4)['counts']['stereo_rgb_with_2d_pads'], 1)
        counts = analyze([sample(5)], 5)['counts']
        self.assertEqual((counts['raw_all'], counts['filtered_rgb'], counts['filtered_orange']),
                         (1, 0, 1))

    def test_missing_and_extra_pads(self):
        result = analyze([sample(2, omit=('2', 3)), sample(7, 1)], 2)
        self.assertEqual(result['raw_short_frames']['L']['yellow'], 1)
        self.assertEqual(result['counts']['filtered_orange'], 0)
        self.assertEqual(result['percent']['raw_all'], 50)

    def test_shared_matches(self):
        self.assertFalse(disjoint([(0, 0, 1, 3), (0, 0, 2, 3)], 2))
        self.assertFalse(disjoint([(0, 0, 1, 3), (0, 0, 1, 4)], 2))
        self.assertTrue(disjoint([(0, 0, 1, 3), (0, 0, 1, 4), (0, 0, 2, 3)], 2))

    def test_counter_wrap_and_error_frames(self):
        first = sample(2, 0xffffffff)
        result = analyze([first, first, sample(2, 1, error=1)], 2)
        self.assertEqual([result['counts'][k] for k in
                          ('frames', 'duplicates', 'source_gaps', 'hardware_errors')], [2, 1, 1, 1])
        self.assertEqual(result['percent']['stereo_rgb_with_2d_pads'], 50)

    def test_bad_input(self):
        for rows in ([], ['{}'], [sample(2, 12), sample(2, 11)]):
            with self.assertRaises(ValueError):
                analyze(rows, 2)
