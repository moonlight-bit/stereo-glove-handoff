"""Deterministic PC-only regression. No camera, UDP listener or browser required."""
import json
from pathlib import Path
import sys
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'software/pc'))
from vga_live import LiveTest, WEB, web_server


def frame(i, names=('index','middle'), **updates):
    row = dict(kind='vga60.joints.v1', mode='dual', seq=i, source_frame_id=i,
               capture_boundary_timestamp_us=i*15587,
               degrees={k: float(10+i%2) for k in names},
               filtered_degrees={'index': 10.5, 'middle': 10.5},
               uv={k: [[[10,20],[30,40],[50,60]], [[12,20],[32,40],[52,60]]]
                   for k in ('index', 'middle')})
    row.update(updates)
    return json.dumps(row).encode()


class LiveTestCase(unittest.TestCase):
    def test_continuous_live_and_expiry(self):
        session = LiveTest(continuous=True)
        for i in range(22*64):
            session.add(frame(i), i/64.)
        view = session.view(22.-1/64.)
        self.assertEqual((view['phase'], view['fresh_hz'], view['complete_hz']), ('live',64,64))
        self.assertEqual(view['source'], 22*64-1)
        self.assertIsNone(session.locked)
        self.assertEqual(session.windows, {})
        self.assertFalse(session.done(200.))
        session.add(frame(22*64, ('middle',)), 22.)
        self.assertEqual(session.view(22.)['angles'], {'middle': 10.5})
        expired = session.view(22.13)
        self.assertEqual((expired['angles'], expired['points'], expired['source']), ({}, [[],[]], None))
        self.assertEqual(session.view(23.)['fresh_hz'], 0)

    def test_stream_and_guarded_stop(self):
        session = LiveTest(continuous=True)
        stop = threading.Event()
        with patch('vga_live.WEB', ('127.0.0.1',0)):
            server = web_server(session, threading.Lock(), stop)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with patch('vga_live.WEB', server.server_address):
            http = HTTPConnection(*server.server_address, timeout=2)
            self.addCleanup(http.close)
            http.request('GET', '/events')
            response = http.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.readline()[6:])['phase'], 'live')
            response.close()
            http.request('POST', '/stop')
            self.assertEqual(http.getresponse().status, 403)
            self.assertFalse(stop.is_set())
            http.request('POST', '/stop', headers={'Origin':'http://%s:%d'%server.server_address,
                                                   'X-VGA-Control':'stop'})
            self.assertEqual(http.getresponse().status, 202)
            self.assertTrue(stop.wait(1.))

    def test_gate_and_repeats(self):
        session = LiveTest()
        self.assertEqual(WEB, ('127.0.0.1', 18765))
        for i in range(16):
            session.add(frame(i, ('index',) if i%2 == 0 else ('index','middle')), i/64.)
        session.add(frame(15), .26)
        session.add(frame(16, source_frame_id=15), .27)
        self.assertEqual(session.view(.27)['phase'], 'wait')
        session.add(frame(17), .28)
        self.assertEqual(session.view(.28)['phase'], 'ready')
        self.assertEqual(session.view(.28)['locked_frames'], 9)

    def test_stale_lock_and_invalid_packet(self):
        session = LiveTest()
        for i in range(8):
            session.add(frame(i), i/64.)
        self.assertIsNone(session.add(b'{', .25))
        self.assertIsNone(session.add(frame(8, mode='index'), .28))
        session.add(frame(9), .75)
        self.assertIsNone(session.locked)
        self.assertEqual(session.view(.75)['locked_frames'], 1)

    def test_missing_uv_cannot_show_old_points_or_held_angles(self):
        session = LiveTest()
        session.add(frame(0), 1.)
        view = session.view(1.)
        self.assertEqual(view['angles']['index'], 10.5)
        self.assertEqual(''.join(p[1] for p in view['points'][0]), 'rgbbrg')
        session.add(frame(1, ('index',), filtered_degrees={'middle': 44.},
                          uv={'index': [[[5, 7], None, [640,480]], []]}), 1.02)
        view = session.view(1.02)
        self.assertEqual(view['angles'], {'index': 11.})
        self.assertEqual(view['points'], [[['index', 'r', 5, 7]], []])
        self.assertEqual(session.view(1.2)['angles'], {})
        self.assertEqual(session.view(1.2)['points'], [[], []])
        session.add(frame(2, ()), 1.3)
        self.assertEqual(session.view(1.3)['points'], [[], []])

    def test_phase_windows(self):
        session = LiveTest()
        phases = {}
        # The ninth good measurement (i=8) starts the two-second preparation.
        for i in range(8+18*64):
            session.add(frame(i), i/64.)
            if i in (0, 8, 136, 520):
                phases[i] = session.view(i/64.)['phase']
        self.assertEqual(phases, {0:'wait', 8:'ready', 136:'still', 520:'motion'})
        end = session.view(18.125)
        self.assertEqual(end['phase'], 'done')
        result = end['result']
        self.assertEqual(result['still']['complete'], 384)
        self.assertEqual(result['motion']['complete'], 640)
        self.assertEqual(result['total']['complete_hz'], 64.)
        self.assertAlmostEqual(result['still']['raw']['index']['std_deg'], .5)
        self.assertAlmostEqual(result['still']['filtered']['index']['std_deg'], 0.)
        self.assertIsNone(session.add(frame(1160), 18.125))
        self.assertEqual(result, session.report(30.))

    def test_no_input_after_lock(self):
        session = LiveTest()
        for i in range(9):
            session.add(frame(i), i/64.)
        self.assertRaises(ValueError, session.report, 2.)
        result = session.report(20.)
        self.assertEqual(result['total']['complete_hz'], 0.)
        self.assertEqual(result['motion']['complete_max_gap_ms'], 10000.)
        self.assertIsNone(result['still']['raw']['index']['std_deg'])


if __name__ == '__main__':
    unittest.main()
