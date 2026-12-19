"""Synthetic rectified pairs only. Run with Python 3.6+."""
import sys
import unittest
import random
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from marker_stereo import match_markers
from marker_tracks import MarkerTracks


def detect(left,right):
    return match_markers(left,right,dict(right_y_shift_px=0.,max_vertical_error_px=2.),
                         coordinate_space='rectified')['pairs']


def point(x,y,c='red'):
    return dict(color=c,u=x,v=y,area_px=81)


class Tracking(unittest.TestCase):
    def test_reordering_and_dropouts(self):
        tracker = MarkerTracks()
        rng = random.Random(17)
        identities = {}
        for frame in range(120):
            left,right = [],[]
            for i in range(9):
                if i==3 and frame in (30,31,32):
                    continue
                x,y = 175+i*30+frame*.6,180+i*17
                c = ('red','green','blue')[i%3]
                left.append(point(x,y,c))
                right.append(point(x-75,y+rng.uniform(-.4,.4),c))
            rng.shuffle(left)
            rng.shuffle(right)
            tracked = tracker.update(detect(left,right),frame/18.)
            self.assertEqual(len(tracked),len(left))
            for item in tracked:
                y = item['left_uv'][1]
                self.assertIsNotNone(item['track_id'])
                self.assertEqual(identities.setdefault(y,item['track_id']),item['track_id'])
        self.assertEqual(len(set(identities.values())),9)

    def test_stereo_tie(self):
        self.assertEqual(detect([point(220,100)],[point(110,100),point(150,100)]),[])

    def test_track_tie_and_expiry(self):
        tracker = MarkerTracks()
        def pair(x):
            return detect([point(x,100)],[point(x-60,100)])[0]
        tracker.update([pair(200),pair(220)],0.)
        self.assertIsNone(tracker.update([pair(210)],.06)[0]['track_id'])
        self.assertEqual(tracker.update([pair(200)],.4)[0]['track_id'],3)
        with self.assertRaises(ValueError):
            tracker.update([], .4)


if __name__=='__main__':
    unittest.main()
