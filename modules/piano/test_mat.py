"""Geometry, score import, state transitions and non-leaking replay controls."""
from pathlib import Path
import unittest

from four_lesson import HOME, IDS, Trial
from key_layout import WHITE
from mat_replay import LAYOUT, evaluate, key_test, replay, sheet, shift
from paper_follow import rotating
from repertoire import read_score, steps


class Mat(unittest.TestCase):
    def test_geometry(self):
        for name in LAYOUT:
            g = key_test(name)
            self.assertEqual((g['centres'],g['seam_rejected']),(12,8))
        self.assertLess(key_test('stock')['black_margin'],3)
        self.assertEqual(key_test('overlay')['white_margin'],10)

    def test_recenter_preserves_error_and_pad_height(self):
        a,b = LAYOUT['overlay'],LAYOUT['stock']
        for name in IDS:
            i = WHITE.index(HOME[name])+.5
            x,y,z = shift(name,(a[0]*i+1.5,32.,7.),a,b)
            self.assertAlmostEqual(x,b[0]*i+1.5)
            self.assertEqual((y,z),(30.,7.))
        x1,x2 = [shift(k,(i*24.,30.,10.),a,b,fixed_span=True)[0]
                 for i,k in zip((.5,1.5),IDS)]
        self.assertAlmostEqual(x2-x1,24.)

    def test_rotation_needs_distance_and_tangential_motion(self):
        self.assertTrue(rotating((100,100),(400,100),(0,-16),(0,16)))
        self.assertFalse(rotating((100,100),(400,100),(-16,0),(16,0)))
        self.assertFalse(rotating((100,100),(115,100),(0,-1),(0,1)))
        self.assertFalse(rotating((100,100),(400,100),(0,-1),(0,1)))

    def test_csv_matches_fixed_lesson(self):
        score = read_score(Path(__file__).parent/'scores/four-check.csv',two_hands=True)
        s = sheet(24.,120.)
        self.assertEqual(Trial(s,score).program,Trial(s).program)
        with self.assertRaises(ValueError):
            steps(score)
        for change in (dict(hand='X'),dict(finger=1),dict(note='A#5')):
            with self.assertRaises(ValueError):
                steps(dict(notes=[dict(score['notes'][0],**change)]),two_hands=True)

    def test_setup_bias_never_uses_the_next_key(self):
        rows = []
        for i in range(1,61):
            # All four more than 2 mm to the right during setup. Later the
            # left middle finger plays the wrong key, which must stay wrong.
            obs = {}
            for k in IDS:
                x = (WHITE.index(HOME[k])+.5)*24 + 3
                if k=='L3' and i>54:
                    x = 36
                down = i<=22 or (k=='L3' and i>54)
                obs[k] = [x,30.,10. if down else 30.]
            rows.append([i,15600*i,'touch' if i<=20 else 'play',obs,0.])
        src = LAYOUT['overlay']
        t = replay(dict(rows=rows),src,src,center=True)
        self.assertEqual(t.test_offset,-2.)
        self.assertEqual(t.pos,0)
        self.assertEqual(t.events[0][-1],'D4')
        self.assertEqual(t.attempts[0]['status'],'wrong')
        with self.assertRaises(ValueError):
            evaluate(sheet(*src),[dict(rows=rows,report=dict(events=[]))])


if __name__=='__main__':
    unittest.main()
