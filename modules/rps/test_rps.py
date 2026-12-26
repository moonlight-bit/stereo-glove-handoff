"""Run from modules/rps. No board or recorded hands needed."""

import os
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from duel import COUNTER, PAPER, ROCK, SCISSORS, Duel, outcome
from enroll import phase
from learn import frames
from vision import Model, Segment, bgr, features


class RuleTests(unittest.TestCase):
    def roll(self, gesture, initial=0, final=None, confidence=0.95):
        g = Duel()
        self.assertFalse(g.start())
        g.update(0, 1000000, initial, confidence)
        self.assertTrue(g.start())
        self.assertFalse(g.start())
        locks = set()
        for i in range(1, 310):
            t = i * 15625
            v = initial if t < g.GO else gesture
            if t >= g.FINAL and final is not None:
                v = final
            g.update(i, 1000000 + t, v, confidence)
            if g.choice is not None:
                locks.add((g.choice, g.lock_seq))
        self.assertLessEqual(len(locks), 1)
        self.assertEqual(sum(g.scores.values()), 1)
        result = g.last_result
        self.assertTrue(g.start())
        self.assertEqual(g.round, 2)
        self.assertIsNone(g.choice)
        return result

    def test_all_counters(self):
        for j, v in enumerate((PAPER, ROCK, SCISSORS)):
            self.assertEqual(COUNTER[j], v)
            self.assertEqual(outcome(v, j), "machine")
            self.assertEqual(outcome(j, v), "human")
            self.assertEqual(outcome(j, j), "draw")
            r = self.roll(j)
            self.assertEqual(r["winner"], "machine")
            self.assertLess(r["lock_ms"], 1120)
            self.assertGreaterEqual(r["lock_ms"], 850 if j == ROCK else 90)

    def test_cannot_change_after_lock(self):
        r = self.roll(PAPER, final=ROCK)
        self.assertEqual(
            (r["predicted"], r["machine"], r["human"], r["winner"]),
            (PAPER, SCISSORS, ROCK, "human"),
        )
        self.assertEqual(self.roll(SCISSORS, final=ROCK)["winner"], "draw")

    def test_no_guess_when_missing(self):
        self.assertEqual(self.roll(-1, final=PAPER)["reason"], "late")
        self.assertEqual(self.roll(PAPER, initial=-1)["reason"], "ready")
        self.assertEqual(self.roll(PAPER, final=-1)["reason"], "unclear")
        self.assertEqual(self.roll(PAPER, confidence=0.3)["reason"], "ready")
        self.assertEqual(outcome(None, 2), "void")

    def test_skip_breaks_run(self):
        g = Duel()
        g.update(0, 1000000, 0, 1)
        g.start()
        for i in range(1, 202):
            g.update(i, 1000000 + i * 15625, PAPER if i >= 199 else ROCK, 1)
        self.assertIsNone(g.choice)
        g.update(203, 1000000 + 203 * 15625, PAPER, 1)
        self.assertIsNone(g.choice)
        for i in range(204, 207):
            g.update(i, 1000000 + i * 15625, PAPER, 1)
        self.assertEqual(g.lock_seq, 206)
        self.assertEqual(g.gaps, 1)

    def test_sequence_and_clock(self):
        g = Duel()
        g.update(0xFFFFFFFF, 1, 0, 1)
        g.update(0, 2, 0, 1)
        self.assertEqual(g.gaps, 0)
        with self.assertRaises(ValueError):
            g.update(0, 3, 0, 1)
        with self.assertRaises(ValueError):
            g.update(1, 2, 0, 1)


class ImageTests(unittest.TestCase):
    def test_cue_clock(self):
        rows = []
        for time in np.arange(0, 34.7, 0.01):
            turn, label, *_ = phase(time)
            rows.append([0, 0, time, turn, label])
        rows = np.asarray(rows)
        chosen = rows[frames(rows)]
        self.assertEqual(set(chosen[:, 3]), set(range(12)))
        for team in (chosen[chosen[:, 3] < 9], chosen[chosen[:, 3] >= 9]):
            self.assertEqual(set(team[:, 4]), {0, 1, 2})

    def test_no_cross_eye_bleed(self):
        img = np.zeros((120, 320, 3), np.uint8)
        img[:, 160:] = (111, 130, 165)
        (_, right), out = features(img)
        self.assertIsNone(right)  # fills image, outside allowed hand area
        self.assertFalse(np.any(out[:, :80]))
        self.assertTrue(np.all(out[:, 80:]))

    def test_one_eye_unknown_and_disagreement(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = Path(tmp) / "toy.npz"
            samples = np.broadcast_to(
                np.arange(3, dtype="f")[None, :, None, None] * 10, (2, 3, 3, 2)
            )
            np.savez(name, examples=samples, radius=np.array([12] * 3), bhn=False)
            m = Model(name)

            def v(n):
                return (np.full(2, n, dtype="f"), (10, 10, 40, 40))

            self.assertEqual(m.classify([None, None], None)[0], -1)
            self.assertEqual(m.classify([v(10), v(0)], None)[0], -1)
            self.assertEqual(m.classify([v(0), None], None)[0], ROCK)
            self.assertEqual(m.classify([v(20), v(20)], None)[0], PAPER)
            self.assertEqual(m.classify([v(80), v(80)], None)[0], -1)

    @unittest.skipUnless(
        os.getenv("RPS_NATIVE"), "set RPS_NATIVE to the compiled library"
    )
    def test_native_matches_reference(self):
        segment = Segment(os.environ["RPS_NATIVE"])
        rng = np.random.RandomState(5832)
        for shape in ((120, 320), (24, 64), (6, 16)):
            for _ in range(4):
                x = cv2.resize(
                    rng.randint(0, 65536, shape).astype(np.uint16),
                    (320, 120),
                    interpolation=cv2.INTER_NEAREST,
                )
                np.testing.assert_array_equal(segment(x), features(bgr(x))[1])
        with self.assertRaises(ValueError):
            segment(x[:, ::2])


if __name__ == "__main__":
    unittest.main()
