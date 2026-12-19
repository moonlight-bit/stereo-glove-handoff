import io
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'software/pc'))
from vga_monitor import JointStats, receive


def packet(seq, angles=None, frame=None, mode='dual'):
    return dict(kind='vga60.joints.v1', seq=seq, mode=mode, status='test',
                source_frame_id=seq if frame is None else frame,
                capture_boundary_timestamp_us=seq*15588, degrees=angles or {})


class MonitorTest(unittest.TestCase):
    def test_cadence(self):
        stats = JointStats()
        for i in range(65):
            stats.add(packet(i, {'index': 12, 'middle': 18}), 35+i/64.)
        r = stats.report()
        for key in ('arrival_hz', 'fresh_hz', 'complete_hz'):
            self.assertEqual(r[key], 64.)
        self.assertEqual(r['complete_max_gap_ms'], 15.625)
        self.assertEqual(r['per_finger']['middle']['std_deg'], 0.)
        self.assertEqual(r['per_finger']['index']['valid_hz'], 64.)

    def test_missing_and_partial(self):
        s = JointStats('dual')
        s.add(packet(0), 0.)
        s.add(packet(1, {'index': 10}), .1)
        s.add(packet(3, {'index': 12, 'middle': 30}, frame=4), .3)
        r = s.report(1.)
        self.assertEqual((r['seq_missing'], r['source_missing']), (1, 2))
        self.assertEqual(r['complete_hz'], 1.)
        self.assertEqual(r['complete_max_gap_ms'], 700.)
        self.assertEqual(r['per_finger']['index']['valid_hz'], 2.)
        self.assertEqual(r['per_finger']['index']['std_deg'], 1.)
        self.assertIsNone(r['per_finger']['middle']['std_deg'])

    def test_reordering_and_repeated_frame(self):
        s = JointStats('index')
        for i, (seq, frame) in enumerate([(10, 0xffffffff), (12, 1), (11, 0), (12, 1), (13, 1)]):
            s.add(packet(seq, {'index': 0.}, frame, mode='index'), i/4.)
        r = s.report()
        self.assertEqual((r['seq_missing'], r['source_missing']), (0, 0))
        self.assertEqual((r['seq_late'], r['seq_duplicates'], r['source_duplicates']), (1, 1, 2))
        self.assertEqual((r['packets'], r['fresh'], r['complete']), (5, 2, 2))
        self.assertEqual(r['complete_hz'], 1.)

    def test_malformed_and_mode(self):
        s = JointStats('middle')
        good = packet(1, {'middle': 0}, mode='middle')
        for invalid in (b'{', b'\xff', packet(1), dict(good, seq=-2),
                        dict(good, degrees={'middle': float('nan')}),
                        dict(good, degrees={'index': 2}), dict(good, degrees={'middle': True})):
            self.assertIsNone(s.add(invalid, 1.))
        s.add(good, 1.)
        self.assertEqual(s.report()['invalid'], 7)
        self.assertEqual(s.report()['arrival_hz'], 0.)
        self.assertRaises(ValueError, s.report, .5)

    def test_socket_log_and_silence(self):
        class Source:
            timeout = None
            now = 0.
            stream = [(1., 'other', packet(0)), (1.5, 'board', packet(10)),
                      (1.6, 'board', packet(11, {'middle': 45}))]

            def gettimeout(self):
                return self.timeout

            def settimeout(self, value):
                self.timeout = value

            def recvfrom(self, size):
                if self.stream and self.stream[0][0] <= self.now+self.timeout:
                    self.now, sender, row = self.stream.pop(0)
                    return json.dumps(row).encode(), (sender, 1)
                self.now += self.timeout
                raise socket.timeout()

        sock, out = Source(), io.StringIO()
        with patch('vga_monitor.time.perf_counter', lambda: sock.now):
            r = receive(sock, seconds=1., wait=2., sender='board', output=out)
            self.assertIsNone(sock.timeout)
            self.assertEqual((r['packets'], r['elapsed_s']), (2, 1.))
            self.assertEqual(r['complete_max_gap_ms'], 1000.)
            self.assertAlmostEqual(r['per_finger']['middle']['max_gap_ms'], 900.)
            rows = list(map(json.loads, out.getvalue().splitlines()))
            self.assertAlmostEqual(rows[-1]['pc_elapsed_s'], .1)
            self.assertEqual([r['seq'] for r in rows], [10, 11])
            self.assertRaises(TimeoutError, receive, sock, 1., .3)


if __name__ == '__main__':
    unittest.main()
