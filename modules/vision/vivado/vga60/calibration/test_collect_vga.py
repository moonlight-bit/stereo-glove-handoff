"""Exercise the VGA6 wire format and two-frame capture without SSH or board access."""
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect_vga as session
from measure_noise import measure
from vga_calibrate import collect, detect


def packet(data, frame=1, profile=5):
    return session.HEADER.pack(b'VGA6', profile, frame, 15600*frame) + data


class ShortReader(io.BytesIO):
    def read(self, n):
        return super().read(min(n, 4095))


class GrabTest(unittest.TestCase):
    def test_raw_noise_is_measured_per_eye_before_jpeg(self):
        frame = np.zeros((480, 1280), dtype='<u2')
        blank = packet(frame.tobytes(), 1)
        frame[1::3, 641::3] = 0xf800
        changed = packet(frame.tobytes(), 2)
        result = measure(io.BytesIO(), ShortReader(blank + changed), 2)
        r, l = result['eyes']
        self.assertEqual(r['chroma_outlier48_pct'], 0)
        self.assertEqual(l['chroma_outlier48_pct'], 11.0938)
        self.assertEqual(l['large_changes_pct'], 11.0938)
        with self.assertRaisesRegex(RuntimeError, 'Duplicate'):
            measure(io.BytesIO(), ShortReader(blank + blank), 2)

    def test_rgb_and_header(self):
        pixels = np.empty((480, 1280), '<u2')
        pixels[:, :640] = 0xf800
        pixels[:, 640:] = 0x001f
        data = pixels.tobytes()
        command = io.BytesIO()
        img, meta = session.grab(command, ShortReader(packet(data, 123)))
        self.assertEqual(command.getvalue(), b'grab\n')
        self.assertEqual(meta, dict(frame_id=123, timestamp_us=123*15600, profile=5))
        np.testing.assert_array_equal(img[0, 0], [0, 0, 248])
        np.testing.assert_array_equal(img[0, 640], [248, 0, 0])
        with self.assertRaisesRegex(RuntimeError, 'profile'):
            session.grab(command, io.BytesIO(packet(data, profile=3)))
        with self.assertRaisesRegex(RuntimeError, 'short'):
            session.grab(command, io.BytesIO(packet(data[:10])))
        with self.assertRaisesRegex(RuntimeError, 'header'):
            session.grab(command, io.BytesIO(b'unexpected stdout...'))

    def test_motion_both_eyes(self):
        grid = np.arange(108, dtype=np.float32).reshape(54, 1, 2)
        self.assertFalse(session.stationary(None, (grid, grid)))
        self.assertFalse(session.stationary((grid, grid), (grid, grid+5)))
        self.assertTrue(session.stationary((grid, grid), (grid[::-1], grid+1)))

    def test_dark_capture(self):
        # Exercise the PNG and metadata round trip with two identical dimmed,
        # cropped legacy frames. The temporary directory is discarded.
        folder = HERE.parents[4] / 'handoff/calibration/pair_003'
        images = [cv2.imdecode(np.fromfile(folder / (eye+'.png'), np.uint8), 0)[80:560] // 6
                  for eye in ('left', 'right')]
        self.assertTrue(all(detect(image, fast=True) is not None for image in images))
        bgr = cv2.cvtColor(np.hstack(images), cv2.COLOR_GRAY2BGR)
        packed = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGR565).tobytes()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(directory=root, target=1, duration=10, preview=True)
            command = io.BytesIO()
            stream = io.BytesIO(packet(packed, 7) + packet(packed, 12))
            session.collect(command, stream, args, lambda: False)
            self.assertEqual(command.getvalue(), b'grab\ngrab\n')
            self.assertTrue((root / 'latest.jpg').exists())
            metadata = json.loads((root / 'pair_001/capture.json').read_text())
            self.assertEqual(metadata['frame_id'], 12)
            previous, index, last = session.resume(root)
            self.assertEqual((len(previous), index, last['frame_id']), (1, 1, 12))
            views, rejected = collect(root)
            self.assertEqual(list(views), ['pair_001'])
            self.assertFalse(rejected)
            args.target = 2
            with self.assertRaisesRegex(RuntimeError, 'stale'):
                session.collect(command, io.BytesIO(packet(packed, 12)), args, lambda: False)

    def test_ssh(self):
        args = SimpleNamespace(host='board', remote='/home/user/path with space', sudo=True)
        cmd = session.ssh_command(args)
        self.assertIn('BatchMode=yes', cmd)
        self.assertIn('StrictHostKeyChecking=yes', cmd)
        self.assertEqual(cmd[-1], "cd '/home/user/path with space' && sudo -n python3 calibration/grab.py")
        args.host = '-invalid'
        with self.assertRaises(ValueError):
            session.ssh_command(args)


if __name__ == '__main__':
    unittest.main()
