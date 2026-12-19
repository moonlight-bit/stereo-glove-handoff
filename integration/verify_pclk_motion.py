"""Recompute PC-timed metrics without images, networking or third-party modules."""
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'software' / 'pc'))
from vga_live import _Window


class PclkEvidence(unittest.TestCase):
    def test_timed_windows(self):
        doc = json.loads((HERE/'vga60_pclk_results.json').read_text(encoding='utf-8'))
        trace = HERE/'vga60_pclk_windows.csv'
        self.assertEqual(sha256(trace.read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
                         doc['timed_csv_sha256'])
        with trace.open(encoding='ascii', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(set(r['trial'] for r in rows), set(doc['sessions']))
        for key, record in doc['sessions'].items():
            trial = [r for r in rows if r['trial'] == key]
            windows = dict(still=_Window(0.,6.), motion=_Window(6.,10.), total=_Window(0.,16.))
            self.assertEqual(dict(Counter(r['status'] for r in trial)), record['timed_status'])
            self.assertEqual([int(r['seq']) for r in trial if not r['index_deg']],
                             record['timed_missing_index_seq'])
            skips = 0
            for a, b in zip(trial,trial[1:]):
                self.assertEqual(int(b['seq'])-int(a['seq']), 1)
                self.assertGreaterEqual(float(b['pc_s']), float(a['pc_s']))
                step = int(b['source_frame_id'])-int(a['source_frame_id'])
                self.assertGreater(step, 0)
                skips += step-1
                dt = int(b['pl_us']) - int(a['pl_us'])
                self.assertGreater(dt, 0)
                if key == 'b':
                    self.assertEqual(step, 1)
                    self.assertIn(dt, (15587, 15588))
            self.assertEqual(skips, record['timed_source_skips'])
            for r in trial:
                frame = {}
                for field, suffix in [('degrees','_deg'),('filtered_degrees','_filtered_deg')]:
                    frame[field] = {n:float(r[n+suffix]) for n in ('index','middle') if r[n+suffix]}
                self.assertEqual(set(frame['degrees']),set(frame['filtered_degrees']))
                self.assertEqual(len(frame['degrees'])==2, r['status']=='both')
                for w in windows.values():
                    w.add(frame, float(r['pc_s']), True)
            for name, w in windows.items():
                measured, reported = w.report(), record['timed'][name]
                for metric in ('fresh', 'complete', 'complete_hz', 'complete_max_gap_ms'):
                    self.assertAlmostEqual(measured[metric], reported[metric], delta=2e-6)
                for group in ('raw','filtered'):
                    for finger in ('index','middle'):
                        for metric in ('valid', 'mean_deg', 'std_deg'):
                            self.assertAlmostEqual(measured[group][finger][metric],
                                                   reported[group][finger][metric], delta=1e-6)
            total = windows['total'].report()
            counts = Counter(int(float(r['pc_s'])) for r in trial if r['status']=='both')
            print('complete per second', [counts[n] for n in range(16)])
            print(key, '%d/%d  %.4f Hz  longest %.3f ms  source skips %d' %
                  (total['complete'],total['fresh'],total['complete_hz'],total['complete_max_gap_ms'],skips))


if __name__ == '__main__':
    unittest.main()
