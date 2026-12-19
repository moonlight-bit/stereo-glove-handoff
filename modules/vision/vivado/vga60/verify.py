from pathlib import Path
import hashlib,json,sys
if not __debug__:sys.exit("Run without -O")
base=Path(__file__).resolve().parent
files=json.loads((base/'board/verified.json').read_text())['files']
for name,sha in files.items():
    path=base/'board'/name

    assert hashlib.sha256(path.read_bytes()).hexdigest()==sha,name
for n in [600,1200,1800,6000]:
    doc=json.loads((base/'results'/('trace_4300e758_%s.json'%n)).read_text())
    expected=files['pl_stereo_native60.bit']
    assert doc['summary']['profile']==(3 if n==600 else 5)
    rows=doc['rows']
    assert len(rows)==n and doc['summary']['bit_sha256']==expected
    for j,mask in ((1,0xffffffff),(3,16383),(4,16383),(5,65535)):
        assert sum((b[j]-a[j])&mask for a,b in zip(rows,rows[1:]))==n-1
    assert all(b[0]>a[0] and b[2]>a[2] and b[1]==a[1]+1 for a,b in zip(rows,rows[1:]))
    assert all(r[8]==12 for r in rows)
    assert all(len({r[j] for r in rows})==n for j in (6,7))
    assert all(v['nonconstant_rows']==480 for v in doc['summary']['eye_stats'])
    hz=(n-1)/(rows[-1][0]-rows[0][0])
    assert hz>=59.5 and abs(hz-doc['summary']['ddr_hz'])<1e-6
    pl=(n-1)*1e6/(rows[-1][2]-rows[0][2])
    assert abs(pl-hz)<0.01
    print(n,hz,'PASS')
