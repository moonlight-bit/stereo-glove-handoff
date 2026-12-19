import json
import itertools
import random
from pathlib import Path
import tempfile
import unittest

from calibrate import fit,from_takes
from evaluate import compare,evaluate,match_times
from fixtures import demo,row,samples
from piano import NAMES


def note(t,n='C4',f=2):
    return dict(time_ms=t,note=n,finger=f)


class Paper(unittest.TestCase):
    def test_from_separate_takes(self):
        template=samples()
        del template['fingers']
        files={}
        with tempfile.TemporaryDirectory() as folder:
            for k in NAMES:
                for phase in ('touch','hover'):
                    p=Path(folder)/(k+'_'+phase+'.jsonl')
                    files[k,phase]=p
                    h=0 if phase=='touch' else 14
                    with p.open('w') as f:
                        for i in range(14):
                            sample=row(i,(12,h),(36,h))
                            f.write((json.dumps(sample)+'\n')*2)
            out=from_takes(template,files,[8,8])
            self.assertEqual(out['source'],'synthetic')
            self.assertEqual(out['sample_counts']['middle']['touch'],14)
            self.assertAlmostEqual(out['fingers']['index']['pad_mm'],9)
            self.assertAlmostEqual(out['fingers']['middle']['pad_mm'],10)
            files['middle','hover']=files['middle','touch']
            with self.assertRaises(ValueError):from_takes(template,files,[8,8])

    def test_match_cardinality_then_error(self):
        # Greedy nearest would consume 104 for 100 and leave 110 unmatched.
        self.assertEqual(match_times([100,110],[94,104],6),[(0,0),(1,1)])
        self.assertEqual(match_times([100],[93,98,109],10),[(0,1)])
        self.assertEqual(match_times([100,102],[101],4),[(0,0)])

    def test_error_accounting(self):
        gold=[note(i) for i in (0,100,200,300,400)]
        hits=[note(8),note(110,'D4'),note(211,'C4',3),note(310,'D4',3),note(500)]
        result=compare(gold,hits,4,10)
        for key in ('exact','wrong_key_only','wrong_finger_only','wrong_both','missed','extra'):
            self.assertEqual(result[key],1)
        self.assertEqual(result['strict_precision'],.2)
        self.assertEqual(result['time_recall'],.8)
        self.assertEqual(result['finger_accuracy_on_matches'],.5)
        self.assertEqual(result['mean_abs_ms'],.75)

    def test_alignment_against_exhaustive_search(self):
        rng=random.Random(120)
        for _ in range(100):
            a,b=[sorted(rng.randrange(16) for i in range(rng.randint(1,5))) for j in range(2)]
            expected=(0,0)
            for k in range(1,min(len(a),len(b))+1):
                for x in itertools.combinations(a,k):
                    for y in itertools.combinations(b,k):
                        errors=[abs(u-v) for u,v in zip(x,y)]
                        if max(errors)<=4:expected=max(expected,(k,-sum(errors)))
            pairs=match_times(a,b,4)
            self.assertEqual(expected,(len(pairs),-sum(abs(a[i]-b[j]) for i,j in pairs)))

    def test_empty_chord_and_order(self):
        self.assertIsNone(compare([],[],50)['strict_recall'])
        self.assertEqual(compare([],[note(7)],50)['extra'],1)
        self.assertEqual(compare([note(1),note(1)],[note(2),note(3)],50)['simultaneous_pairs'],2)
        with self.assertRaises(ValueError):compare([note(50),note(1)],[],10)

    def test_evaluation_counts_physical_hits_not_goals(self):
        gold=[note(281),note(938,'D4'),note(1875,'E4',3),note(2391,'D4',3),note(3063)]
        report=evaluate(demo(),fit(samples()),gold,1)
        self.assertEqual((report['fresh'],report['both'],report['exact']),(240,225,5))
        self.assertEqual(report['extra'],0)
        self.assertEqual(report['calibration_source'],'synthetic')

    def test_missed_frames_and_invalid_truth(self):
        report=evaluate([row(0),row(0),row(2,(12,0))],fit(samples()),[note(31)],20)
        self.assertEqual((report['ignored'],report['source_gaps'],report['missed']),(1,1,1))
        self.assertAlmostEqual(report['both_fraction'],2/3)
        with self.assertRaises(ValueError):compare([note(0,'C5')],[],1)
        with self.assertRaises(ValueError):compare([note(0)],[],float('inf'))


if __name__=='__main__':unittest.main()
