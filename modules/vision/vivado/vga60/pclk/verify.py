"""Offline checks on the PCLK release, sensor reports and paired DDR traces."""
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if not __debug__:
    raise RuntimeError('Run without -O')


def read(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))


def check_trace(digest, count):
    doc = read('trace_%s_%d.json' % (digest[:8], count))
    s, rows = doc['summary'], doc['rows']
    assert s['bit_sha256'] == digest and s['profile'] == 5
    assert len(rows) == count == s['frames']
    assert s['missing'] == s['duplicates'] == s['bad_flags'] == 0
    assert all(r[8] == 12 for r in rows)
    assert all(b[0] > a[0] and b[1] == a[1]+1 and b[2]-a[2] in (15587,15588)
               for a, b in zip(rows, rows[1:]))
    for j, mask in [(3,16383),(4,16383),(5,65535)]:
        assert sum((b[j]-a[j]) & mask for a, b in zip(rows, rows[1:])) == count-1
    assert all(len({r[j] for r in rows}) == count for j in (6,7))
    assert all(v['nonconstant_rows'] == 480 for v in s['eye_stats'])
    for name, col, scale in [('ddr_hz',0,1.), ('pl_hz',2,1e6)]:
        hz = (count-1)*scale / (rows[-1][col]-rows[0][col])
        assert abs(hz - s[name]) < 1e-6 and abs(hz-64.154) < 0.01
    print(count, 'pairs DDR %.5f PL %.5f' % (s['ddr_hz'], s['pl_hz']))


def main():
    files = read('verified.json')['files']
    for name, expected in files.items():
        directory = ROOT if name.endswith(('.bit','.hwh')) else ROOT.parent / 'board'
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == expected, name
    digest = files['pl_stereo_native60.bit']
    with (ROOT / 'input_timing.csv').open(encoding='ascii') as f:
        lines = list(csv.DictReader(f))
    pins = {(f'camera{eye}_{signal}', check) for eye in (1,2)
            for signal in ['href'] + [f'data[{i}]' for i in range(8)]
            for check in ['min','max']}
    assert len(lines)==36 and {(r['signal'],r['check']) for r in lines} == pins
    assert all(r['site'].startswith('ILOGIC') and float(r['slack_ns'])>=0 for r in lines)
    assert len({r['site'] for r in lines}) == 18
    resets = read('resets_%s.json' % digest[:8])
    assert resets[0]['bit'] == digest
    trials = [r for r in resets[1:] if r['profile'] == 5]
    assert len(trials) == 6
    for r in trials:
        assert r['inputs_ok'] and not (r['bad_flags'] or r['poll_gaps'] or any(r['bad_polls']))
        assert all(x == [[[1868352,614400,480],r['polls']]] for x in r['frequent'])
    for count in (6000, 1200):
        check_trace(digest, count)
    print('PCLK release checks passed')


if __name__=='__main__':
    main()
