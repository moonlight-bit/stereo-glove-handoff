"""Run from modules/rps. No board or recorded hands needed."""

import os
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from arena import Feed
from camera import MaskDecoder, read_checked, rps_reader, unpack_rps
from duel import COUNTER, PAPER, ROCK, SCISSORS, Duel, outcome
from enroll import phase
from learn import frames
from vision import MaskComparator, Model, Segment, bgr, features, shape_hint, spread_cue


class ViewTests(unittest.TestCase):
    def test_only_first_matching_receipt_counts(self):
        from unittest.mock import patch

        feed = Feed("RPS1")
        with patch("arena.time.monotonic", side_effect=[1.082, 1.096]):
            self.assertFalse(feed.acknowledge("/view/1/0"))
            feed.await_view(1, 0, 1.0)
            self.assertFalse(feed.acknowledge("/view/1/1"))
            self.assertFalse(feed.acknowledge("/view/2/0"))
            self.assertTrue(feed.acknowledge("/view/1/0"))
            self.assertFalse(feed.acknowledge("/view/1/0"))
            self.assertEqual(feed.finish_view(), (82.0, 96.0))
            self.assertEqual(feed.finish_view(), (None, None))

    def test_background_tab_is_not_zero_latency(self):
        feed = Feed("RPS1")
        feed.await_view(1, 100, 1.0)
        self.assertIsNone(feed.finish_view()[1])
        self.assertFalse(feed.acknowledge("/view/1/100"))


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


class AdaptiveLockTests(unittest.TestCase):
    box = ((14, 30, 96, 68), (34, 30, 92, 74))

    def ready(self, fast=True):
        g = Duel(fast=fast)
        g.update(0, 0, -1, 0)
        g.start()
        for i in range(1, 192):
            g.update(i, i * 15625, -1, 0)
        self.assertTrue(g.ready)
        return g

    def feed(self, g, i, y=SCISSORS, q=0.85, area=2600, boxes=None):
        return g.update(
            i + 192,
            g.GO + i * 15625,
            y,
            q,
            y >= 0,
            True,
            area,
            self.box if boxes is None else boxes,
        )

    def test_quick_lock_is_immutable_and_scoring_is_independent(self):
        for label in (SCISSORS, PAPER, ROCK):
            g = self.ready()
            for i in range(5):
                self.feed(g, i, label)
            self.assertTrue(g.fast_lock)
            self.assertEqual(
                g.lock_us - g.first_seen_us, 46875 if label == SCISSORS else 62500
            )
            seq = g.lock_seq
            for i in range(5, 45):
                self.feed(g, i, COUNTER[COUNTER[label]])
            self.assertEqual(g.lock_seq, seq)
            self.assertEqual(g.last_result["winner"], "human")
            self.assertTrue(g.last_result["fast_lock"])
            self.assertGreater(g.last_result["final_ms"], g.last_result["lock_ms"])

    def test_partial_or_ambiguous_hands_wait(self):
        for k in (
            "partial",
            "flicker",
            "conflict",
            "low",
            "single",
            "area",
            "width",
            "slow",
        ):
            g = self.ready(fast=k != "slow")
            for i in range(5):
                label = PAPER if i == 2 and k == "conflict" else ROCK
                if i == 2 and k == "flicker":
                    label = -1
                q = 0.69 if k == "low" else 0.9
                boxes = self.box
                if k == "single":
                    boxes = [None, self.box[1]]
                if k == "partial" or (k == "width" and i == 3):
                    boxes = [(0, 0, 32, 70), self.box[1]]
                self.feed(
                    g, i, label, q, 1600 if k == "area" and i == 3 else 2600, boxes
                )
            self.assertIsNone(g.choice, k)

    def test_gap_does_not_restart_latency_clock(self):
        g = self.ready()
        for i in (0, 1, 2, 4, 5, 6, 7):  # skip before the earliest V lock
            self.feed(g, i)
        self.assertIsNone(g.choice)
        for i in range(8, 48):
            self.feed(g, i)
        self.assertEqual(g.last_result["gaps"], 1)
        self.assertEqual(g.last_result["entry_ms"], 0)
        self.assertGreater(g.last_result["reaction_ms"], 100)

    def test_cue_grace_retains_negative_timestamp_and_needs_clear(self):
        for advance in (1, 2, 3):
            g = Duel()
            g.update(0, 0, -1, 0)
            g.start()
            for i in range(1, 235):
                seen = i >= 192 - advance
                phase = g.update(
                    i,
                    i * 15625,
                    SCISSORS if seen else -1,
                    0.92 if seen else 0.0,
                    seen,
                    seen,
                    2500 if seen else 0,
                    self.box if seen else None,
                )
                if i < 192:
                    self.assertIsNone(g.choice)
                if phase == "result":
                    break
            r = g.last_result
            if advance <= 2:
                self.assertEqual(r["entry_ms"], round(-15.625 * advance, 1))
                self.assertAlmostEqual(
                    r["reaction_ms"], r["lock_ms"] - r["entry_ms"], delta=0.11
                )
                self.assertEqual(r["winner"], "machine")
            else:
                self.assertEqual(r["reason"], "ready")

    def test_receding_span_does_not_lock_a_transient_palm(self):
        g = self.ready()
        for i, w in enumerate((114, 112, 112, 102, 96)):
            self.feed(g, i, PAPER, 0.87, 3000, ((0, 0, w, 80), (30, 0, w, 80)))
        self.assertIsNone(g.choice)
        for i in range(5, 50):
            self.feed(g, i, SCISSORS)
        self.assertEqual(g.last_result["predicted"], SCISSORS)

    def test_gap_at_cue_invalidates_empty_preparation(self):
        g = self.ready()
        for i in range(1, 12):
            self.feed(g, i)
        self.assertEqual(g.last_result["reason"], "ready")

    def test_fast_palm_needs_support_without_conflict(self):
        b = ((0, 14, 120, 92), (12, 6, 142, 94))
        for prev in (-1, SCISSORS, ROCK):
            g = self.ready()
            for i in range(5):
                label = prev if i < 3 else PAPER
                g.update(
                    i + 192,
                    g.GO + i * 15625,
                    label,
                    0.9 if label >= 0 else 0.0,
                    True,
                    True,
                    2200,
                    b,
                )
            self.assertEqual(g.choice is not None, prev == -1)

    def test_truncated_fist_requires_four_strong_pairs(self):
        b = ((0, 12, 44, 82), (0, 10, 88, 88))
        for q in (0.65, 0.88):
            g = self.ready()
            for i in range(5):
                self.feed(g, i, ROCK, q, 2050, b)
            self.assertEqual(g.choice is not None, q > 0.75)


class RPS1Tests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("RPS_NATIVE"), "requires desktop shared library")
    def test_native_unpack_including_eye_seam(self):
        words = np.zeros(300, np.uint32)
        decoder = MaskDecoder(words, os.environ["RPS_NATIVE"])
        for fill in (0, 0xFFFFFFFF, 0x5555AAAA):
            words.fill(fill)
            counts = 0 if fill == 0 else (4800 if fill == 0xFFFFFFFF else 2400) * 65537
            self.assertTrue(np.array_equal(decoder(counts), unpack_rps(words, counts)))
        words.fill(0)
        words[2] = 1 << 16
        self.assertTrue(decoder(1 << 16)[0, 80])
        with self.assertRaises(RuntimeError):
            decoder(1)
        words[2] = 1 << 15
        self.assertTrue(decoder(1)[0, 79])
        with self.assertRaises(ValueError):
            MaskDecoder(words[1:], os.environ["RPS_NATIVE"])

    @unittest.skipUnless(os.getenv("RPS_NATIVE"), "requires desktop shared library")
    def test_locked_frame_raw_equivalence(self):
        checker = MaskComparator(os.environ["RPS_NATIVE"])
        image = np.zeros((120, 320), np.uint16)
        image[:, 160:] = 0xAC30
        mask = np.zeros((60, 160), bool)
        mask[:, 80:] = True
        checker.verify(image, mask)
        mask[22, 56] = True
        with self.assertRaises(RuntimeError):
            checker.verify(image, mask)
        with self.assertRaises(ValueError):
            checker.verify(image[:, ::2], mask)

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
    def test_near_camera_shape_hint(self):
        self.assertTrue(shape_hint([98, 62, 70], 3550, 3500, 0.85, 0.77))
        self.assertFalse(shape_hint([98, 62, 70], 3550, 3500, 0.72, 0.77))
        self.assertFalse(shape_hint([98, 62, 42], 3550, 3500, 0.85, 0.77))
        self.assertFalse(shape_hint([98, 62, 70], 3550, 3500, 0.85, None))
        self.assertFalse(shape_hint([98, 62, 70], 4300, 3500, 0.85, 0.77))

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
        clipped = [(16, 0, 144, 120), (50, 0, 110, 120)]
        self.assertTrue(cue([94, 62, 77], 4450, clipped))
        self.assertFalse(cue([94, 62, 77], 3500, clipped))
        self.assertFalse(cue([94, 62, 77], 4450, [(0, 0, 144, 120), (0, 0, 110, 120)]))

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
