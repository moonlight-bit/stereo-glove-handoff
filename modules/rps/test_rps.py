"""Run from modules/rps. No board or recorded hands needed."""

import os
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from camera import read_checked, rps_reader, unpack_rps
from duel import COUNTER, PAPER, ROCK, SCISSORS, Duel, outcome
from enroll import phase
from learn import frames
from vision import Model, Segment, bgr, features, spread_cue


class RuleTests(unittest.TestCase):
    def roll(self, gesture, initial=0, final=None, confidence=0.95):
        g = Duel(entry=False)
        self.assertFalse(g.start())
        g.update(0, 1000000, initial, confidence)
        self.assertTrue(g.start())
        self.assertFalse(g.start())
        locks = set()
        for i in range(1, 310):
            t = i * 15625
            v = initial if t < g.GO else gesture
            if t >= g.final and final is not None:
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
        g = Duel(entry=False)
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
        g = Duel(entry=False)
        g.update(0xFFFFFFFF, 1, 0, 1)
        g.update(0, 2, 0, 1)
        self.assertEqual(g.gaps, 0)
        with self.assertRaises(ValueError):
            g.update(0, 3, 0, 1)
        with self.assertRaises(ValueError):
            g.update(1, 2, 0, 1)


class EntryTests(unittest.TestCase):
    def play(self, gesture=ROCK, early=False, late=None, moving=False, unknown=False):
        g = Duel()
        g.update(0, 0, -1, 0)
        g.start()
        for i in range(1, 390):
            t = i * 15625 - g.GO
            label = gesture if early or t >= 450000 else -1
            present = label >= 0 or unknown
            if late is not None and t >= 700000:
                label = late
            if moving and 450000 <= t < 610000:
                label = ROCK
            area = (
                int(450 + (t - 450000) / 100)
                if moving and 450000 <= t < 610000
                else 2200
            )
            if g.update(i, i * 15625, label, 1, present, True, area) == "result":
                return g.last_result
        self.fail("round did not finish")

    def test_from_empty(self):
        for label in (ROCK, SCISSORS, PAPER):
            r = self.play(label)
            self.assertEqual(r["winner"], "machine")
            self.assertGreaterEqual(r["entry_ms"], 450)
            self.assertLess(r["reaction_ms"], 250)
            self.assertGreater(r["final_ms"], r["lock_ms"])

    def test_preheld_and_absent(self):
        self.assertEqual(self.play(ROCK, early=True)["reason"], "ready")
        self.assertEqual(self.play(-1, unknown=True)["reason"], "ready")
        self.assertEqual(self.play(-1)["reason"], "empty")

    def test_entering_palm_not_a_fist(self):
        self.assertEqual(self.play(PAPER, moving=True)["predicted"], PAPER)

    def test_wrong_choice_can_lose(self):
        self.assertEqual(self.play(PAPER, late=ROCK)["winner"], "human")


class RPS1Tests(unittest.TestCase):
    def test_mask_lease_and_endianness(self):
        words = np.zeros(300, np.uint32)

        class Control:
            signature = 0x52505331
            token = 71
            index = 0

            def read(self, addr):
                return {
                    0x80: self.signature,
                    0x84: self.token,
                    0x88: 0x10002,
                    0x90: {0: 1, 2: 0x18000}.get(self.index, 0),
                }[addr]

            def write(self, addr, i):
                if addr != 0x8C or not 0 <= i < 300:
                    raise AssertionError()
                self.index = i

        control = Control()
        read = rps_reader(control)
        count = read_checked(control, 71, read, words)
        mask = unpack_rps(words, count)
        self.assertEqual(np.flatnonzero(mask).tolist(), [0, 79, 80])
        with self.assertRaises(RuntimeError):
            unpack_rps(words, count + 1)
        with self.assertRaises(RuntimeError):
            read_checked(control, 72, read, words)

        def overwrite(_):
            control.token += 1

        with self.assertRaises(RuntimeError):
            read_checked(control, 71, overwrite, words)
        with self.assertRaises(ValueError):
            read_checked(control, 72, read, words[:299])
        control.signature = 0x42484E31
        with self.assertRaises(RuntimeError):
            rps_reader(control)

    def test_rps_mask_postprocessing(self):
        # Check both the seam and the pulse noise rejected by morphology.
        raw = np.zeros((60, 160), bool)
        raw[12:38, 30:80] = True
        raw[22, 80] = True
        raw[25:40, 81:109] = True
        expected = raw.astype(np.uint8) * 255
        expected[22, 80] = 0
        # Closing also fills the one-pixel gap to the replicated border.
        expected[25:40, 80] = 255
        net = Model.__new__(Model)
        net.version = 2
        net.bhn = False
        net.native = None
        net.classify = lambda feats, mask: mask
        np.testing.assert_array_equal(net.from_pl(raw), expected)
        if os.getenv("RPS_NATIVE"):
            net.native = Segment(os.environ["RPS_NATIVE"])
            np.testing.assert_array_equal(net.from_pl(raw), expected)


class ImageTests(unittest.TestCase):
    def test_size_is_not_a_classifier(self):
        b = [(0, 10, 132, 60)] * 2

        def cue(d, area=4000, boxes=b):
            return spread_cue(d, boxes, area, 3500, [74, 96, 101], 255)

        self.assertTrue(cue([150, 64, 80]))
        self.assertTrue(cue([128, 64, 62], 3020, [(0, 10, 116, 84), (0, 12, 154, 84)]))
        self.assertFalse(cue([82, 53, 77], 3720, [(0, 20, 128, 120), (0, 30, 98, 106)]))
        self.assertFalse(cue([150, 64, 80], 3000))
        self.assertFalse(cue([150, 64, 80], boxes=[b[0], None]))
        self.assertFalse(cue([150, 18, 80]))
        self.assertFalse(cue([44, 64, 80]))
        self.assertFalse(cue([150, 120, 135]))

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
