"""Offline regression only. Fixture images are never written as VGA60 calibration."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'optimized_xyz/software/marker_ingress_v2'))
import vga_calibrate as c
from board_meter import BoardMeter
from sticker_meter import triangulate


def synthetic(count=30):
    """Known translated optical centres, small pose skew, 0.12 px localization noise."""
    rng = np.random.default_rng(1032)
    k = np.array([[840., 0., 12.], [0., 839., 240.], [0., 0., 1.]])
    d = np.array([.12, -.26, .0005, .001, .09])
    r = cv2.Rodrigues(np.array([-.001, .005, .012]))[0]
    t = np.array([35.25, .3, .6])
    views, descriptors = {}, []
    for i in range(500):
        rot = cv2.Rodrigues(rng.uniform([-.48, -.48, -.4], [.48, .48, .4]))[0]
        z = rng.uniform(520., 930.)
        center = rng.uniform([170, 118], [395, 365])
        tv = np.r_[(center-k[:2, 2])*z/k[0, 0], z] - rot @ c.TARGET.mean(axis=0)
        pair = []
        for rotation, offset in ((rot, tv), (r @ rot, r @ tv + t)):
            points = cv2.projectPoints(c.TARGET, rotation, offset, k, d)[0]
            pair.append(points + rng.normal(0, .12, points.shape))
        reason, desc = c.check_pair(*pair, descriptors)
        if not reason:
            descriptors.append(desc)
            views[str(i)] = c._aligned(*pair)
        if len(views) == count:
            return views
    raise AssertionError('synthetic coverage insufficient')


class CalibrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = synthetic()

    def test_order_duplicate_and_missing(self):
        a, b = next(iter(self.pairs.values()))
        self.assertTrue(c.check_pair(None, b)[0])
        self.assertTrue(c.check_pair(a, None)[0])
        _, d = c.check_pair(a, b[::-1])
        np.testing.assert_equal(c._aligned(a, b[::-1])[1], b)
        self.assertEqual(c.check_pair(a[::-1], b[::-1], [d])[0], 'similar')

    def test_sparse_cli_no_export(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            out = root / 'vga.npz'
            with patch.object(sys, 'argv', ['calibrate', temp, str(out)]):
                with self.assertRaisesRegex(SystemExit, 'distinct'):
                    c.main()
            self.assertFalse(out.exists())
            self.assertTrue(out.with_suffix('.json').exists())

    def test_metadata(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertIsNone(c._record(root))
            record = root / 'capture.json'
            record.write_text(json.dumps(dict(profile=3, frame_id=1, timestamp_us=1000)))
            with self.assertRaisesRegex(ValueError, 'profile'):
                c._record(root)
            record.write_text(json.dumps(dict(profile=5, frame_id=1, timestamp_us=-1)))
            with self.assertRaisesRegex(ValueError, 'frame counters'):
                c._record(root)

    def test_fit_export_and_triangulate(self):
        with TemporaryDirectory() as temp:
            out = Path(temp) / 'vga.npz'
            with patch.object(c, 'collect', return_value=(self.pairs, {})), \
                    patch.object(sys, 'argv', ['calibrate', temp, str(out)]):
                c.main()
            with np.load(out, allow_pickle=False) as m:
                self.assertEqual(tuple(m['image_size']), (640, 480))
                self.assertEqual(tuple(m['eye_order']), ('R', 'L'))
                self.assertAlmostEqual(np.linalg.norm(m['T']), 35.25, delta=.5)
                self.assertFalse(set(m['ids']) & set(m['holdout_ids']))
                self.assertEqual(len(m['holdout_ids']), 6)
                a, b = self.pairs[m['holdout_ids'][0]]
            meter = BoardMeter(out)
            self.assertEqual(meter.pitch, 25.)
            result = triangulate([p[[0, 8, 53]] for p in (a, b)], meter)
            np.testing.assert_allclose(result['mm'], [200, np.hypot(200, 125), 125], atol=5.)

    def test_holdout_mismatch_fails_without_removing_bad_pair(self):
        views = self.pairs.copy()
        name = list(views)[4]
        first, second = views[name]
        views[name] = first, second + np.array([0., 8.], np.float32)
        report = {}
        with self.assertRaisesRegex(ValueError, 'epipolar'):
            c.calibrate(views, report)
        self.assertIn(name, report['holdout_ids'])
        self.assertNotIn(name, report['train_ids'])

    def test_training_outlier_filtered(self):
        views = self.pairs.copy()
        name = next(iter(views))
        first, second = views[name]
        views[name] = first, second + np.array([1., 8.], np.float32)
        report = {}
        model = c.calibrate(views, report)
        self.assertIn(name, report['rejected_train_rms_px'])
        self.assertNotIn(name, model['ids'])

    def test_swap_rejected(self):
        with self.assertRaisesRegex(ValueError, 'eye order'):
            c.calibrate({k: (b, a) for k, (a, b) in self.pairs.items()}, {})

    def test_historical_camera(self):
        # Old left.png was actually the *first DDR half*. Check names and units
        # against those old intrinsics only. No VGA calibration is produced here.
        folder = ROOT / 'handoff/calibration'
        images = [cv2.imdecode(np.fromfile(folder / 'pair_003' / (eye + '.png'), np.uint8), 0)
                  for eye in ('left', 'right')]
        self.assertEqual(images[0].shape, (720, 640))
        with self.assertRaisesRegex(ValueError, '640x480'):
            c.detect(images[0])
        # The synthetic crops only exercise the VGA-size detector. Restore the
        # original coordinates before checking the previous mode's reprojection.
        points = [c.detect(im[80:560]) for im in images]
        self.assertFalse(c.check_pair(*points)[0])
        with TemporaryDirectory() as root:
            for i in (1, 2):
                dest = Path(root) / ('pair_%03d' % i)
                dest.mkdir()
                for name, im in zip(('first.png', 'second.png'), images):
                    cv2.imencode('.png', im[80:560])[1].tofile(dest / name)
            views, rejected = c.collect(root)
            self.assertEqual(list(views), ['pair_001'])
            self.assertEqual(rejected, {'pair_002': 'similar'})
            _, desc = c.check_pair(*points)
            metadata = dict(profile=5, timestamp_us=1001, frame_id=10, descriptor=desc.tolist())
            capture = Path(root) / 'pair_001' / 'capture.json'
            capture.write_text(json.dumps(metadata))
            report = {}
            c.collect(root, report)
            self.assertFalse(report['missing_metadata'])
            metadata['descriptor'] = desc[::-1].tolist()
            capture.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(ValueError, 'disagree'):
                c.collect(root)
        original = c._aligned(*[p + [0., 80.] for p in points])
        with np.load(folder / 'stereo_38pairs_25mm.npz') as old:
            quality = c._validate(original, old)
        self.assertLess(quality['vertical_p95_px'], 1.5)
        self.assertLess(quality['span_error_p95'], .10)


if __name__ == '__main__':
    unittest.main()
