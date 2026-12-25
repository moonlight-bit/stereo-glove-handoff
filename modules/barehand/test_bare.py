"""Offline geometry, stream framing and counting tests. No board or model needed."""

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from bare import CAL, TIPS, Stereo, metrics, read, reject_nested
from continuity import TipPreview
from wire import HEADER, receive


class Chunked:
    def __init__(self, data):
        self.data = memoryview(data)

    def recv_into(self, view):
        n = min(len(view), len(self.data), 4093)
        view[:n] = self.data[:n]
        self.data = self.data[n:]
        return n


class TestStereo(unittest.TestCase):
    def setUp(self):
        self.s = Stereo()

    def synth(self, x, y):
        t = np.arange(21, dtype=np.float64)
        xyz = np.stack([x + 3 * (t % 5), y + 3 * (t // 5), 550 + t], axis=1)
        hands = []
        with np.load(CAL) as d:
            for i in ["1", "2"]:
                r = np.eye(3) if i == "1" else d["R"]
                v = np.zeros(3) if i == "1" else d["T"]
                points = cv2.projectPoints(xyz, r, v, d["K" + i], d["D" + i])[
                    0
                ].reshape(-1, 2)
                hands.append((points, "Right", 0.95))
        return xyz, hands

    def test_positions_and_order(self):
        a, u = self.synth(50, -35)
        b, v = self.synth(142, 20)
        pairs = self.s.pair([[u[0], v[0]], [v[1], u[1]]])
        self.assertEqual([(i, j) for i, j, *_ in pairs], [(0, 1), (1, 0)])
        for i, j, xyz, ok, dy in pairs:
            self.assertTrue(ok.all())
            np.testing.assert_allclose(xyz, [a, b][i], atol=0.025)

    def test_bad_correspondence(self):
        _xyz, p = self.synth(80, 0)
        self.assertFalse(self.s.pair([[], [p[1]]]))
        self.assertFalse(self.s.pair([[p[1]], [p[0]]]))
        p[1][0][:, 1] += 20
        self.assertFalse(self.s.pair([[p[0]], [p[1]]]))

    def test_no_filled_tips(self):
        _, p = self.synth(68, 15)
        p[1][0][TIPS[0], 1] += 7
        p[0][0][TIPS[1], 0] = -8
        pairs = self.s.pair([[p[0]], [p[1]]])
        self.assertEqual(pairs[0][3].sum(), 19)
        self.assertFalse(pairs[0][3][TIPS[:2]].any())

    def test_nested_hand(self):
        uv = np.array([[120.0 + 8 * i, 100.0 + 2 * i] for i in range(21)])
        u = uv * 0.25 + uv[12] * 0.75
        pts = np.zeros((21, 3))
        pts[:, 2] = 600
        pairs = [(i, i, pts.copy(), np.ones(21, bool), None) for i in range(2)]
        eyes = [[(uv, "Right", 0.9), (u, "Left", 0.9)]] * 2
        self.assertEqual(len(reject_nested(pairs, eyes)), 1)
        pairs[1][2][:, 2] = 350
        self.assertEqual(len(reject_nested(pairs, eyes)), 2)

    def test_gap_age_and_separation(self):
        preview = TipPreview(*self.s.views[0][:2])
        h, p = self.synth(90, -20)
        xyz = np.stack([h, h])
        uv = np.stack([p[0][0], p[0][0]])
        names = ["Right", "Left"]
        preview.step(1000, uv, xyz, names)
        xyz[0, 8] = np.nan
        short = preview.step(47000, uv, xyz, names)
        self.assertTrue(np.isfinite(short[0, 1]).all())
        self.assertTrue(np.isnan(xyz[0, 8]).all())
        self.assertTrue(np.isnan(preview.step(54000, uv, xyz, names)[0, 1]).all())
        self.assertTrue(np.isfinite(short[1, 1]).all())

    def test_flow_consistency(self):
        # Equal texture shifted 40 half-res pixels horizontally.
        rng = np.random.default_rng(42)
        a = rng.integers(30, 220, (240, 320), dtype=np.uint8)
        stereo = np.hstack([a, np.roll(a, 40, axis=1)])
        buf = cv2.cvtColor(stereo, cv2.COLOR_GRAY2BGR565)
        r = np.array(
            [[[160.0 + 12 * (i % 5), 100.0 + 10 * (i // 5)] for i in range(21)]]
        )
        q, ok = self.s.refine(buf, 2, r, r + [80.0, 1.0])
        self.assertTrue(ok.all())
        np.testing.assert_allclose(q, r + [80.0, 0.0], atol=0.3)


class TestInput(unittest.TestCase):
    def test_read(self):
        for k in (1, 2):
            b = HEADER.pack(b"BH01", 17, 205000, k) + bytes(1280 * 480 * 2 // k**2)
            seq, us, step, frame = receive(Chunked(b))
            self.assertEqual(
                (seq, us, step, frame.shape), (17, 205000, k, (480 // k, 1280 // k, 2))
            )
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "test.raw"
                path.write_bytes(b)
                np.testing.assert_equal(next(iter(read(path)))[-1], frame)
            with self.assertRaises(EOFError):
                receive(Chunked(b[:-1]))
            with self.assertRaises(ValueError):
                receive(Chunked(b"BAD!" + b[4:]))

    def test_gaps_and_no_detection(self):
        rows = [
            [seq, 20000 * i, 10 + i / 50, 17, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
            for i, seq in enumerate([0xFFFFFFFE, 0xFFFFFFFF, 1])
        ]
        m = metrics(rows)
        self.assertEqual(
            (m["hz"], m["paired1_hz"], m["full_tips_hz"], m["input_gaps"]),
            (50, 0, 0, 1),
        )


if __name__ == "__main__":
    unittest.main()
